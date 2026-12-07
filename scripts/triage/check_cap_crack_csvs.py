#!/usr/bin/env python3
"""Hygiene and arithmetic check for the dyn-39 cap/crack CSVs.

Validates the four committed artifacts:

* ``docs/evidence/data/cap-rule3-diag.csv`` -- one row per measured cap
  part (6 exact, 78 rule-3 failures, 15 unfitted);
* ``docs/evidence/data/cap-rule3-classes.csv`` -- class counts and the
  gate-admitted fraction, derived from the per-part CSV;
* ``docs/evidence/data/crack-weld-diag.csv`` -- one row per weldable crack
  that the default weld cannot close;
* ``docs/evidence/data/cap-crack-before-after.csv`` -- the fresh re-run
  before/after exact-STEP status for the cap, crack and regression arms.

Every number printed by ``--summary`` is a cell or arithmetic over the
committed CSVs; the evidence note quotes the same numbers.

Usage::

    python scripts/triage/check_cap_crack_csvs.py --selftest
    python scripts/triage/check_cap_crack_csvs.py
    python scripts/triage/check_cap_crack_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Iterable

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_CAP = _REPO_ROOT / "docs/evidence/data/cap-rule3-diag.csv"
_DEFAULT_CAP_CLASSES = _REPO_ROOT / "docs/evidence/data/cap-rule3-classes.csv"
_DEFAULT_CRACK = _REPO_ROOT / "docs/evidence/data/crack-weld-diag.csv"
_DEFAULT_BEFORE_AFTER = _REPO_ROOT / "docs/evidence/data/cap-crack-before-after.csv"

CAP_CLASSES = (
    "exact",
    "unfitted-faces",
    "no-cap-applied",
    "cap-opens-remain",
    "cap-nonplanar",
    "cap-thin-sheet",
    "cap-through-geometry",
    "near-miss-volume",
    "wrong-volume",
    "distance-mismatch",
)
CRACK_CLASSES = (
    "closed-by-default",
    "no-boundary-pair",
    "gap-within-safety-cap",
    "gap-beyond-safety-cap",
    "exact-duplicates-remain",
    "weld-noop-manifold",
    "weld-noop-pinch",
)
OUTCOMES = frozenset({"exact_ok", "emitter_refused", "validation_failed"})
STATUSES = frozenset({"exact_ok", "emitter_refused", "validation_failed", "error"})
REGRESSION_SAMPLE = 60
WELD_DEFAULT_MM = 1e-4
WELD_SAFETY_CAP_MM = 1e-2
PLANARITY_REL_TOL = 4.0 * 2.0**-23

CAP_COLUMNS = (
    "source", "part_id", "rel_path", "outcome", "n_vertices", "n_triangles",
    "n_groups", "n_components", "open_components_before", "open_components_after",
    "n_caps", "candidate_loops", "candidate_cap_area_mm2",
    "candidate_component_area_mm2", "cap_loop_vertices", "cap_triangles",
    "cap_area_mm2", "capped_component_area_mm2", "cap_area_share",
    "capped_volume_before_mm3", "capped_volume_after_mm3",
    "cap_induced_volume_mm3", "cap_thickness_mm", "cap_volume_ratio",
    "max_planarity_residual_mm", "max_planarity_residual_rel",
    "cap_through_vertices", "mesh_volume_mm3", "occt_volume_mm3",
    "rel_volume_err", "max_vertex_dist_mm", "n_faces", "by_surface",
    "gate_all_closed", "gate_planar", "gate_volume", "gate_through",
    "gate_admitted", "root_cause_class",
)
CAP_CLASS_COLUMNS = (
    "root_cause_class", "count", "dev_count", "tr1700_count",
    "fraction_of_population", "outcome_exact_ok", "outcome_validation_failed",
    "outcome_emitter_refused", "gate_admitted", "gate_admitted_fraction",
)
CRACK_COLUMNS = (
    "source", "part_id", "rel_path", "n_vertices", "n_triangles", "n_groups",
    "n_components", "boundary_edges", "boundary_length_mm", "boundary_loops",
    "planar_loops", "nonplanar_loops", "duplicate_boundary_vertices_exact",
    "duplicate_boundary_vertices_tol", "t_junctions_tol1e4",
    "max_abs_coordinate_mm", "float32_ulp_mm", "weld_merged_exact",
    "weld_merged_tol", "weld_boundary_before", "weld_boundary_after",
    "weld_rescued_components", "weld_reverted_components",
    "residual_boundary_edges", "residual_gap_min_mm", "residual_gap_median_mm",
    "residual_gap_max_mm", "t_junction_probe_min_mm", "t_junction_within_1e4",
    "t_junction_within_1e3", "t_junction_within_1e2",
    "forced_nonmanifold_edges", "forced_pinch_vertices", "safety_cap_mm",
    "minimal_weld_needed_mm", "weld_retry_tol_mm", "weld_retry_closed",
    "root_cause_class",
)
BEFORE_AFTER_COLUMNS = (
    "cohort", "arm", "source", "part_id", "rel_path", "before_status",
    "before_refusal", "after_status", "after_refusal", "rel_volume_err_before",
    "rel_volume_err_after", "max_vertex_dist_mm_before",
    "max_vertex_dist_mm_after", "changed", "gained", "regressed",
)


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        return list(reader.fieldnames or ()), rows


def _number(value: str, label: str, failures: list[str], *, optional: bool = False):
    if value == "":
        if optional:
            return None
        failures.append(f"{label}: empty number")
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: not a number: {value!r}")
        return None
    if not math.isfinite(parsed):
        failures.append(f"{label}: non-finite: {value!r}")
        return None
    return parsed


def _integer(value: str, label: str, failures: list[str]) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: not an integer: {value!r}")
        return None


def check_cap_diag(path: Path = _DEFAULT_CAP) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(CAP_COLUMNS):
        failures.append(f"cap diag header mismatch: {header}")
        return failures, {}
    if not rows:
        failures.append("cap diag has no rows")
        return failures, {}
    seen: set[tuple[str, str]] = set()
    by_class: Counter[str] = Counter()
    by_outcome: Counter[str] = Counter()
    admitted: Counter[str] = Counter()
    for index, row in enumerate(rows, start=2):
        label = f"cap diag line {index}"
        source = row["source"]
        if source not in ("dev", "tr1700"):
            failures.append(f"{label}: bad source {source!r}")
        if (source, row["part_id"]) in seen:
            failures.append(f"{label}: duplicate part {row['part_id']}")
        seen.add((source, row["part_id"]))
        outcome = row["outcome"]
        if outcome not in OUTCOMES:
            failures.append(f"{label}: bad outcome {outcome!r}")
        by_outcome[outcome] += 1
        class_name = row["root_cause_class"]
        if class_name not in CAP_CLASSES:
            failures.append(f"{label}: unknown class {class_name!r}")
        by_class[class_name] += 1
        for field in (
            "n_vertices", "n_triangles", "n_groups", "n_components",
            "open_components_before", "open_components_after", "n_caps",
            "candidate_loops", "cap_loop_vertices", "cap_triangles",
            "cap_through_vertices",
        ):
            value = _integer(row[field], f"{label}.{field}", failures)
            if value is not None and value < 0:
                failures.append(f"{label}.{field}: negative ({value})")
        for field in (
            "candidate_cap_area_mm2", "candidate_component_area_mm2",
            "cap_area_mm2", "capped_component_area_mm2", "cap_area_share",
            "cap_thickness_mm", "cap_volume_ratio",
            "max_planarity_residual_mm", "max_planarity_residual_rel",
        ):
            value = _number(row[field], f"{label}.{field}", failures)
            if value is not None and value < 0:
                failures.append(f"{label}.{field}: negative ({value})")
        # Signed volumes: a component before capping can be inward-wound.
        for field in (
            "capped_volume_before_mm3", "capped_volume_after_mm3",
            "cap_induced_volume_mm3",
        ):
            _number(row[field], f"{label}.{field}", failures)
        for field in (
            "mesh_volume_mm3", "occt_volume_mm3", "rel_volume_err",
            "max_vertex_dist_mm",
        ):
            _number(row[field], f"{label}.{field}", failures, optional=True)
        gates = {}
        for field in ("gate_all_closed", "gate_planar", "gate_volume", "gate_through", "gate_admitted"):
            value = _integer(row[field], f"{label}.{field}", failures)
            if value not in (None, 0, 1):
                failures.append(f"{label}.{field}: expected 0/1")
            gates[field] = value
        if gates["gate_admitted"] == 1 and not all(
            gates[field] == 1
            for field in ("gate_all_closed", "gate_planar", "gate_volume", "gate_through")
        ):
            failures.append(f"{label}: gate_admitted without every gate")
        if (
            row["n_caps"] != "0"
            and all(
                gates[field] == 1
                for field in ("gate_all_closed", "gate_planar", "gate_volume", "gate_through")
            )
            and gates["gate_admitted"] != 1
        ):
            failures.append(f"{label}: every gate passed but gate_admitted=0")
        if gates["gate_admitted"] == 1:
            admitted[class_name] += 1
        if row["cap_area_mm2"] != "0" and row["cap_volume_ratio"] != "0":
            ratio = float(row["cap_volume_ratio"])
            if gates["gate_volume"] == 1 and ratio < 1e-6:
                failures.append(f"{label}: gate_volume=1 with ratio {ratio}")
        if row["max_planarity_residual_rel"] != "":
            rel = float(row["max_planarity_residual_rel"])
            if gates["gate_planar"] == 1 and rel > PLANARITY_REL_TOL:
                failures.append(f"{label}: gate_planar=1 with residual_rel {rel}")
    summary = {
        "rows": len(rows),
        "by_outcome": dict(sorted(by_outcome.items())),
        "by_class": dict(sorted(by_class.items())),
        "admitted_by_class": dict(sorted(admitted.items())),
        "gate_admitted": sum(admitted.values()),
    }
    return failures, summary


def check_cap_classes(
    path: Path = _DEFAULT_CAP_CLASSES,
    diag_rows: list[dict[str, str]] | None = None,
) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(CAP_CLASS_COLUMNS):
        failures.append(f"cap classes header mismatch: {header}")
        return failures, {}
    if diag_rows is None:
        _, diag_rows = _read(_DEFAULT_CAP)
    total = len(diag_rows)
    expected = Counter(row["root_cause_class"] for row in diag_rows)
    expected_dev = Counter(
        row["root_cause_class"] for row in diag_rows if row["source"] == "dev"
    )
    expected_tr = Counter(
        row["root_cause_class"] for row in diag_rows if row["source"] == "tr1700"
    )
    expected_outcome = {
        outcome: Counter(
            row["root_cause_class"] for row in diag_rows if row["outcome"] == outcome
        )
        for outcome in OUTCOMES
    }
    expected_admitted = Counter(
        row["root_cause_class"] for row in diag_rows if row["gate_admitted"] == "1"
    )
    found: Counter[str] = Counter()
    for index, row in enumerate(rows, start=2):
        label = f"cap classes line {index}"
        name = row["root_cause_class"]
        if name not in CAP_CLASSES:
            failures.append(f"{label}: unknown class {name!r}")
        count = _integer(row["count"], f"{label}.count", failures)
        dev = _integer(row["dev_count"], f"{label}.dev_count", failures)
        tr = _integer(row["tr1700_count"], f"{label}.tr1700_count", failures)
        if None not in (count, dev, tr) and dev + tr != count:
            failures.append(f"{label}: dev + tr != count")
        if count is not None:
            found[name] = count
            if count != expected.get(name, 0):
                failures.append(f"{label}: count != cap diag ({expected.get(name, 0)})")
        if dev is not None and dev != expected_dev.get(name, 0):
            failures.append(f"{label}: dev_count mismatch")
        if tr is not None and tr != expected_tr.get(name, 0):
            failures.append(f"{label}: tr1700_count mismatch")
        fraction = _number(row["fraction_of_population"], f"{label}.fraction", failures)
        if fraction is not None and total and count is not None:
            if abs(fraction - count / total) > 1e-6:
                failures.append(f"{label}: population fraction mismatch")
        for outcome, field in (
            ("exact_ok", "outcome_exact_ok"),
            ("validation_failed", "outcome_validation_failed"),
            ("emitter_refused", "outcome_emitter_refused"),
        ):
            value = _integer(row[field], f"{label}.{field}", failures)
            if value is not None and value != expected_outcome[outcome].get(name, 0):
                failures.append(f"{label}.{field}: mismatch")
        admitted = _integer(row["gate_admitted"], f"{label}.gate_admitted", failures)
        if admitted is not None and admitted != expected_admitted.get(name, 0):
            failures.append(f"{label}: gate_admitted mismatch")
        admitted_fraction = _number(
            row["gate_admitted_fraction"], f"{label}.gate_admitted_fraction", failures
        )
        if (
            admitted_fraction is not None
            and admitted is not None
            and count
            and abs(admitted_fraction - admitted / count) > 1e-6
        ):
            failures.append(f"{label}: gate_admitted_fraction mismatch")
    for name, count in expected.items():
        if found.get(name, 0) != count:
            failures.append(f"cap classes: missing/mismatched class {name!r}")
    return failures, {
        "classes": len(rows),
        "rows": total,
        "counts": dict(sorted(found.items())),
        "gate_admitted": sum(expected_admitted.values()),
    }


def check_crack(path: Path = _DEFAULT_CRACK) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(CRACK_COLUMNS):
        failures.append(f"crack header mismatch: {header}")
        return failures, {}
    if not rows:
        failures.append("crack CSV has no rows")
        return failures, {}
    seen: set[tuple[str, str]] = set()
    by_class: Counter[str] = Counter()
    for index, row in enumerate(rows, start=2):
        label = f"crack line {index}"
        source = row["source"]
        if source not in ("dev", "tr1700"):
            failures.append(f"{label}: bad source {source!r}")
        if (source, row["part_id"]) in seen:
            failures.append(f"{label}: duplicate part {row['part_id']}")
        seen.add((source, row["part_id"]))
        class_name = row["root_cause_class"]
        if class_name not in CRACK_CLASSES:
            failures.append(f"{label}: unknown class {class_name!r}")
        by_class[class_name] += 1
        for field in (
            "n_vertices", "n_triangles", "n_groups", "n_components",
            "boundary_edges", "boundary_loops", "planar_loops", "nonplanar_loops",
            "duplicate_boundary_vertices_exact", "duplicate_boundary_vertices_tol",
            "t_junctions_tol1e4", "weld_merged_exact", "weld_merged_tol",
            "weld_boundary_before", "weld_boundary_after", "weld_rescued_components",
            "weld_reverted_components", "residual_boundary_edges",
            "t_junction_within_1e4", "t_junction_within_1e3", "t_junction_within_1e2",
            "forced_nonmanifold_edges", "forced_pinch_vertices",
        ):
            value = _integer(row[field], f"{label}.{field}", failures)
            if value is not None and value < 0:
                failures.append(f"{label}.{field}: negative ({value})")
        for field in (
            "boundary_length_mm", "max_abs_coordinate_mm", "float32_ulp_mm",
            "safety_cap_mm", "minimal_weld_needed_mm",
        ):
            value = _number(row[field], f"{label}.{field}", failures)
            if value is not None and value < 0:
                failures.append(f"{label}.{field}: negative ({value})")
        for field in (
            "residual_gap_min_mm", "residual_gap_median_mm", "residual_gap_max_mm",
            "t_junction_probe_min_mm", "weld_retry_tol_mm",
        ):
            _number(row[field], f"{label}.{field}", failures, optional=True)
        if int(row["weld_boundary_after"]) > int(row["weld_boundary_before"]):
            failures.append(f"{label}: weld increased the boundary")
        minimum = row["residual_gap_min_mm"]
        median = row["residual_gap_median_mm"]
        maximum = row["residual_gap_max_mm"]
        if minimum and median and maximum:
            if not float(minimum) <= float(median) <= float(maximum):
                failures.append(f"{label}: residual gaps not ordered")
            if row["minimal_weld_needed_mm"] != "" and abs(
                float(row["minimal_weld_needed_mm"]) - float(minimum)
            ) > 1e-12:
                failures.append(f"{label}: minimal_weld_needed != residual gap min")
        cap = float(row["safety_cap_mm"])
        if not (0.0 < cap <= WELD_SAFETY_CAP_MM + 1e-12):
            failures.append(f"{label}: safety cap {cap} outside (0, {WELD_SAFETY_CAP_MM}]")
        if class_name == "gap-beyond-safety-cap" and minimum:
            if float(minimum) <= cap:
                failures.append(f"{label}: gap-beyond class with gap inside cap")
        if class_name == "gap-within-safety-cap" and minimum:
            if not (WELD_DEFAULT_MM < float(minimum) <= cap):
                failures.append(f"{label}: gap-within class with gap outside (tol, cap]")
        if class_name.startswith("weld-noop") and minimum:
            if float(minimum) > WELD_DEFAULT_MM:
                failures.append(f"{label}: weld-noop class with gap above default tol")
    return failures, {"rows": len(rows), "classes": dict(sorted(by_class.items()))}


def check_before_after(
    path: Path = _DEFAULT_BEFORE_AFTER,
) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(BEFORE_AFTER_COLUMNS):
        failures.append(f"before/after header mismatch: {header}")
        return failures, {}
    if not rows:
        failures.append("before/after has no rows")
        return failures, {}
    seen: set[str] = set()
    before_counts: Counter[str] = Counter()
    after_counts: Counter[str] = Counter()
    gained = 0
    regressed = 0
    regressions: list[str] = []
    sample = 0
    for index, row in enumerate(rows, start=2):
        label = f"before/after line {index}"
        part_id = row["part_id"]
        if part_id in seen:
            failures.append(f"{label}: duplicate part {part_id}")
        seen.add(part_id)
        if row["source"] not in ("dev", "tr1700"):
            failures.append(f"{label}: bad source {row['source']!r}")
        if row["cohort"] not in ("planar-cap-hole", "weldable-crack", "previously-exact"):
            failures.append(f"{label}: bad cohort {row['cohort']!r}")
        if row["arm"] not in ("cap-arm", "production"):
            failures.append(f"{label}: bad arm {row['arm']!r}")
        for side in ("before", "after"):
            status = row[f"{side}_status"]
            if status not in STATUSES:
                failures.append(f"{label}: bad {side}_status {status!r}")
            before_counts[status] += 1 if side == "before" else 0
            after_counts[status] += 1 if side == "after" else 0
        expected_changed = int(row["before_status"] != row["after_status"])
        expected_gained = int(
            row["before_status"] != "exact_ok" and row["after_status"] == "exact_ok"
        )
        expected_regressed = int(
            row["before_status"] == "exact_ok" and row["after_status"] != "exact_ok"
        )
        for field, expected in (
            ("changed", expected_changed),
            ("gained", expected_gained),
            ("regressed", expected_regressed),
        ):
            if row[field] and int(row[field]) != expected:
                failures.append(f"{label}.{field}: inconsistent with statuses")
        gained += expected_gained
        regressed += expected_regressed
        if expected_regressed:
            regressions.append(part_id)
        if row["cohort"] == "previously-exact":
            sample += 1
            if row["after_status"] != "exact_ok":
                failures.append(f"{label}: regression sample row is not exact")
    if sample != REGRESSION_SAMPLE:
        failures.append(f"regression sample: got {sample} rows, want {REGRESSION_SAMPLE}")
    if regressed:
        failures.append(f"{regressed} regressions (must be 0): {regressions[:5]}")
    return failures, {
        "rows": len(rows),
        "before": dict(sorted(before_counts.items())),
        "after": dict(sorted(after_counts.items())),
        "gained": gained,
        "regressed": regressed,
        "regression_sample": sample,
        "before_exact": before_counts.get("exact_ok", 0),
        "after_exact": after_counts.get("exact_ok", 0),
    }


def check_all(
    cap: Path = _DEFAULT_CAP,
    cap_classes: Path = _DEFAULT_CAP_CLASSES,
    crack: Path = _DEFAULT_CRACK,
    before_after: Path = _DEFAULT_BEFORE_AFTER,
) -> tuple[list[str], dict[str, object]]:
    failures, cap_summary = check_cap_diag(cap)
    _, cap_rows = _read(cap)
    class_failures, class_summary = check_cap_classes(cap_classes, cap_rows)
    crack_failures, crack_summary = check_crack(crack)
    before_failures, before_summary = check_before_after(before_after)
    failures.extend(class_failures + crack_failures + before_failures)
    return failures, {
        "cap": cap_summary,
        "cap_classes": class_summary,
        "crack": crack_summary,
        "before_after": before_summary,
    }


# ---------------------------------------------------------------------------
# Selftest: valid fixtures, then one defect at a time
# ---------------------------------------------------------------------------


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row.get(column, "") for column in columns])


def _fixtures() -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    cap = [
        {
            "source": "dev", "part_id": "a" * 64, "rel_path": "corpus/a.CATPart",
            "outcome": "validation_failed", "n_vertices": "8", "n_triangles": "10",
            "n_groups": "1", "n_components": "1", "open_components_before": "1",
            "open_components_after": "1", "n_caps": "1", "candidate_loops": "1",
            "candidate_cap_area_mm2": "1.0", "candidate_component_area_mm2": "5.0",
            "cap_loop_vertices": "4", "cap_triangles": "2", "cap_area_mm2": "1.0",
            "capped_component_area_mm2": "5.0", "cap_area_share": "0.166666667",
            "capped_volume_before_mm3": "0.6", "capped_volume_after_mm3": "1.0",
            "cap_induced_volume_mm3": "0.4", "cap_thickness_mm": "1.0",
            "cap_volume_ratio": "1.0", "max_planarity_residual_mm": "0.0",
            "max_planarity_residual_rel": "0.0", "cap_through_vertices": "0",
            "mesh_volume_mm3": "1.0", "occt_volume_mm3": "0.7",
            "rel_volume_err": "0.3", "max_vertex_dist_mm": "0.001", "n_faces": "6",
            "by_surface": "PLANE:6", "gate_all_closed": "0", "gate_planar": "1",
            "gate_volume": "1", "gate_through": "1", "gate_admitted": "0",
            "root_cause_class": "cap-opens-remain",
        },
        {
            "source": "tr1700", "part_id": "b" * 64, "rel_path": "tr1700/b.CATPart",
            "outcome": "exact_ok", "n_vertices": "8", "n_triangles": "12",
            "n_groups": "1", "n_components": "1", "open_components_before": "1",
            "open_components_after": "0", "n_caps": "1", "candidate_loops": "1",
            "candidate_cap_area_mm2": "1.0", "candidate_component_area_mm2": "5.0",
            "cap_loop_vertices": "4", "cap_triangles": "2", "cap_area_mm2": "1.0",
            "capped_component_area_mm2": "5.0", "cap_area_share": "0.166666667",
            "capped_volume_before_mm3": "0.6", "capped_volume_after_mm3": "1.0",
            "cap_induced_volume_mm3": "0.4", "cap_thickness_mm": "1.0",
            "cap_volume_ratio": "1.0", "max_planarity_residual_mm": "0.0",
            "max_planarity_residual_rel": "0.0", "cap_through_vertices": "0",
            "mesh_volume_mm3": "1.0", "occt_volume_mm3": "1.0",
            "rel_volume_err": "0.0", "max_vertex_dist_mm": "0.0", "n_faces": "6",
            "by_surface": "PLANE:6", "gate_all_closed": "1", "gate_planar": "1",
            "gate_volume": "1", "gate_through": "1", "gate_admitted": "1",
            "root_cause_class": "exact",
        },
    ]
    classes = [
        {
            "root_cause_class": "cap-opens-remain", "count": "1", "dev_count": "1",
            "tr1700_count": "0", "fraction_of_population": "0.500000",
            "outcome_exact_ok": "0", "outcome_validation_failed": "1",
            "outcome_emitter_refused": "0", "gate_admitted": "0",
            "gate_admitted_fraction": "0.000000",
        },
        {
            "root_cause_class": "exact", "count": "1", "dev_count": "0",
            "tr1700_count": "1", "fraction_of_population": "0.500000",
            "outcome_exact_ok": "1", "outcome_validation_failed": "0",
            "outcome_emitter_refused": "0", "gate_admitted": "1",
            "gate_admitted_fraction": "1.000000",
        },
    ]
    crack = [
        {
            "source": "dev", "part_id": "c" * 64, "rel_path": "corpus/c.CATPart",
            "n_vertices": "8", "n_triangles": "10", "n_groups": "1",
            "n_components": "1", "boundary_edges": "4", "boundary_length_mm": "1.0",
            "boundary_loops": "1", "planar_loops": "0", "nonplanar_loops": "1",
            "duplicate_boundary_vertices_exact": "2",
            "duplicate_boundary_vertices_tol": "2", "t_junctions_tol1e4": "0",
            "max_abs_coordinate_mm": "100.0", "float32_ulp_mm": "1.1920929e-05",
            "weld_merged_exact": "0", "weld_merged_tol": "0",
            "weld_boundary_before": "4", "weld_boundary_after": "4",
            "weld_rescued_components": "0", "weld_reverted_components": "1",
            "residual_boundary_edges": "4", "residual_gap_min_mm": "0.0",
            "residual_gap_median_mm": "0.0", "residual_gap_max_mm": "2.0",
            "t_junction_probe_min_mm": "0.5", "t_junction_within_1e4": "0",
            "t_junction_within_1e3": "0", "t_junction_within_1e2": "0",
            "forced_nonmanifold_edges": "1", "forced_pinch_vertices": "0",
            "safety_cap_mm": "0.01", "minimal_weld_needed_mm": "0.0",
            "weld_retry_tol_mm": "", "weld_retry_closed": "",
            "root_cause_class": "weld-noop-manifold",
        }
    ]
    before_after: list[dict[str, str]] = []
    for index in range(REGRESSION_SAMPLE):
        before_after.append(
            {
                "cohort": "previously-exact", "arm": "production", "source": "dev",
                "part_id": f"{index:064x}", "rel_path": f"corpus/exact{index}.CATPart",
                "before_status": "exact_ok", "before_refusal": "",
                "after_status": "exact_ok", "after_refusal": "",
                "rel_volume_err_before": "", "rel_volume_err_after": "",
                "max_vertex_dist_mm_before": "", "max_vertex_dist_mm_after": "",
                "changed": "0", "gained": "0", "regressed": "0",
            }
        )
    before_after.extend(
        [
            {
                "cohort": "planar-cap-hole", "arm": "cap-arm", "source": "dev",
                "part_id": "a" * 64, "rel_path": "corpus/a.CATPart",
                "before_status": "validation_failed", "before_refusal": "rule3",
                "after_status": "emitter_refused", "after_refusal": "no-closed-shell",
                "rel_volume_err_before": "0.3", "rel_volume_err_after": "",
                "max_vertex_dist_mm_before": "0.001", "max_vertex_dist_mm_after": "",
                "changed": "1", "gained": "0", "regressed": "0",
            },
            {
                "cohort": "weldable-crack", "arm": "production", "source": "tr1700",
                "part_id": "c" * 64, "rel_path": "tr1700/c.CATPart",
                "before_status": "emitter_refused", "before_refusal": "no-closed-shell",
                "after_status": "emitter_refused", "after_refusal": "no-closed-shell",
                "rel_volume_err_before": "", "rel_volume_err_after": "",
                "max_vertex_dist_mm_before": "", "max_vertex_dist_mm_after": "",
                "changed": "0", "gained": "0", "regressed": "0",
            },
        ]
    )
    return cap, classes, crack, before_after


def _selftest() -> int:
    with tempfile.TemporaryDirectory(prefix="cap-crack-selftest-") as tmp:
        root = Path(tmp)
        cap_rows, class_rows, crack_rows, before_rows = _fixtures()

        def write(name: str, columns: tuple[str, ...], rows: list[dict[str, str]]) -> Path:
            path = root / name
            _write_csv(path, columns, rows)
            return path

        cap = write("cap.csv", CAP_COLUMNS, cap_rows)
        classes = write("classes.csv", CAP_CLASS_COLUMNS, class_rows)
        crack = write("crack.csv", CRACK_COLUMNS, crack_rows)
        before = write("before.csv", BEFORE_AFTER_COLUMNS, before_rows)
        failures, _ = check_all(cap, classes, crack, before)
        assert failures == [], failures

        bad = [dict(row) for row in cap_rows]
        bad.append(dict(cap_rows[0]))
        failures, _ = check_cap_diag(write("dup-cap.csv", CAP_COLUMNS, bad))
        assert failures, "duplicate cap part not caught"

        bad = [dict(row) for row in cap_rows]
        bad[0]["root_cause_class"] = "made-up"
        failures, _ = check_cap_diag(write("class-cap.csv", CAP_COLUMNS, bad))
        assert failures, "unknown cap class not caught"

        bad = [dict(row) for row in cap_rows]
        bad[0]["gate_admitted"] = "1"
        failures, _ = check_cap_diag(write("gate-cap.csv", CAP_COLUMNS, bad))
        assert failures, "gate_admitted without every gate not caught"

        bad = [dict(row) for row in class_rows]
        bad[0]["count"] = "2"
        failures, _ = check_cap_classes(
            write("count-classes.csv", CAP_CLASS_COLUMNS, bad), cap_rows
        )
        assert failures, "cap class count mismatch not caught"

        bad = [dict(row) for row in crack_rows]
        bad[0]["weld_boundary_after"] = "9"
        failures, _ = check_crack(write("boundary-crack.csv", CRACK_COLUMNS, bad))
        assert failures, "weld boundary increase not caught"

        bad = [dict(row) for row in crack_rows]
        bad[0]["residual_gap_min_mm"] = "5.0"
        failures, _ = check_crack(write("gap-crack.csv", CRACK_COLUMNS, bad))
        assert failures, "weld-noop class with a large gap not caught"

        bad = [dict(row) for row in before_rows]
        bad[0]["after_status"] = "validation_failed"
        bad[0]["changed"] = "1"
        bad[0]["regressed"] = "1"
        failures, summary = check_before_after(
            write("regressed-before.csv", BEFORE_AFTER_COLUMNS, bad)
        )
        assert failures and summary["regressed"] == 1, "regression not caught"

        bad = [dict(row) for row in before_rows if row["cohort"] != "previously-exact"]
        failures, _ = check_before_after(
            write("sample-before.csv", BEFORE_AFTER_COLUMNS, bad)
        )
        assert failures, "incomplete regression sample not caught"

        print("selftest ok")
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--cap", type=Path, default=_DEFAULT_CAP)
    parser.add_argument("--cap-classes", type=Path, default=_DEFAULT_CAP_CLASSES)
    parser.add_argument("--crack", type=Path, default=_DEFAULT_CRACK)
    parser.add_argument("--before-after", type=Path, default=_DEFAULT_BEFORE_AFTER)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.selftest:
        return _selftest()
    failures, summary = check_all(args.cap, args.cap_classes, args.crack, args.before_after)
    if args.summary:
        print(json.dumps(summary, indent=2, sort_keys=True))
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    before = summary["before_after"]
    print(
        f"cap/crack CSVs ok: caps={summary['cap']['rows']} "
        f"crack={summary['crack']['rows']} "
        f"re-run exact {before['before_exact']} -> {before['after_exact']} "
        f"gained={before['gained']} regressed={before['regressed']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
