#!/usr/bin/env python3
"""Hygiene checks for the dyn-52 topology-refusal evidence CSVs.

Two committed artifacts are checked:

* ``docs/evidence/data/topology-refusals-parts.csv`` -- one row per
  selected ``dev`` part refused after surface fitting (edge, corner,
  topology, OCCT or fidelity), with the fresh refusal, the measured
  sub-mechanism and the unblock experiments;
* ``docs/evidence/data/topology-refusals-summary.csv`` -- the same rows
  aggregated by engineering fix class, ranked by exact recoveries.

The checks are structural (exact header, constant width, parseable
numbers/booleans), semantic (controlled vocabularies, split hygiene,
cross-field consistency between experiments and ``recovered_by`` /
``recovery_upper_bound``) and arithmetic (per-class summary counts,
shares and rank order recomputed from the parts CSV).  ``--summary``
prints the figures the evidence note quotes.

Usage::

    python scripts/triage/check_topology_refusals_csvs.py
    python scripts/triage/check_topology_refusals_csvs.py --summary
    python scripts/triage/check_topology_refusals_csvs.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "topology-refusals-parts.csv"
SUMMARY = DATA / "topology-refusals-summary.csv"

#: Kept in sync with ``diag_topology_refusals.py``.
PART_COLUMNS = [
    "sha256",
    "local_path",
    "source",
    "family",
    "wave5_status",
    "wave5_cause",
    "status",
    "refusal_class",
    "refusal_detail",
    "stage",
    "sub_mechanism",
    "surface_mix",
    "n_faces",
    "n_planes",
    "n_cylinders",
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_revolutions",
    "n_bsplines",
    "n_other_surfaces",
    "failing_surface_pair",
    "failing_surface_triple",
    "n_edge_curve_failures",
    "n_projection_failures",
    "n_corner_solves",
    "n_corner_failures",
    "jacobian_rank",
    "jacobian_condition",
    "tangent_angle_deg",
    "corner_shift_mm",
    "corner_residual_mm",
    "shift_limit_mm",
    "residual_limit_mm",
    "spline_worst_mm",
    "spline_tolerance_mm",
    "spline_control_points",
    "occt_statuses",
    "is_valid",
    "free_edges",
    "n_solids",
    "volume_mm3",
    "mesh_volume_mm3",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "rule2_ok",
    "rule3_ok",
    "deep_face_surfaces",
    "deep_seam_edges",
    "deep_degenerate_edges",
    "deep_free_edges",
    "deep_nonmanifold_edges",
    "deep_bad_wires",
    "deep_bad_shells",
    "deep_worst_face",
    "experiment_spline_points",
    "experiment_spline_tolerance",
    "experiment_corner_rank",
    "experiment_corner_shift",
    "experiment_corner_generic",
    "experiment_analytic_edge",
    "recovered_by",
    "fix_class",
    "recovery_upper_bound",
    "root_cause",
    "note",
]

SUMMARY_COLUMNS = [
    "fix_class",
    "rank",
    "parts",
    "share_pct",
    "exact_recoveries",
    "emits_invalid",
    "recovered_by_experiment",
    "surface_pairs",
    "root_causes",
    "notes",
]

EXPERIMENT_COLUMNS = [
    "experiment_spline_points",
    "experiment_spline_tolerance",
    "experiment_corner_rank",
    "experiment_corner_shift",
    "experiment_corner_generic",
    "experiment_analytic_edge",
]

STATUSES = {"exact_ok", "emitter_refused", "validation_failed", "error"}
RECOVERY_VALUES = {"exact", "emits-invalid", "none"}
SOURCE_VALUES = {"wave5", "revolution-bspline", "wave5+revolution-bspline"}
STAGES = {
    "exact",
    "edge-curve",
    "corner-refit",
    "topology",
    "surface-topology",
    "occt",
    "fidelity",
    "worker",
    "other",
}
SURFACE_NAMES = {
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "SURFACE_OF_REVOLUTION",
    "B_SPLINE_SURFACE_WITH_KNOTS",
}
INT_COLUMNS = [
    "n_faces",
    "n_planes",
    "n_cylinders",
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_revolutions",
    "n_bsplines",
    "n_other_surfaces",
    "n_edge_curve_failures",
    "n_projection_failures",
    "n_corner_solves",
    "n_corner_failures",
    "jacobian_rank",
    "spline_control_points",
    "free_edges",
    "n_solids",
    "deep_seam_edges",
    "deep_degenerate_edges",
    "deep_free_edges",
    "deep_nonmanifold_edges",
    "deep_bad_wires",
    "deep_bad_shells",
]
NUMERIC_COLUMNS = [
    "jacobian_condition",
    "tangent_angle_deg",
    "corner_shift_mm",
    "corner_residual_mm",
    "shift_limit_mm",
    "residual_limit_mm",
    "spline_worst_mm",
    "spline_tolerance_mm",
    "volume_mm3",
    "mesh_volume_mm3",
    "rel_volume_err",
    "max_vertex_dist_mm",
]
BOOL_COLUMNS = ["is_valid", "rule2_ok", "rule3_ok"]
HEX64 = re.compile(r"^[0-9a-f]{64}$")
TOKEN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _read_table(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        table = list(csv.reader(handle))
    if not table:
        raise ValueError(f"{path}: empty file")
    return table[0], table[1:]


def _is_number(text: str) -> bool:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return False
    return math.isfinite(value)


def _is_int(text: str) -> bool:
    try:
        int(text)
    except (TypeError, ValueError):
        return False
    return True


def _is_bool(text: str) -> bool:
    return text in {"true", "false"}


def _experiment_ok(text: str) -> bool:
    return (
        text == ""
        or text in {"exact", "emits-invalid", "refused"}
        or text.startswith("crashed:")
    )


def check_parts(path: Path = PARTS) -> tuple[list[str], dict[str, Any]]:
    """Validate the parts CSV; return failures and the recomputed summary."""
    failures: list[str] = []
    header, rows = _read_table(path)
    if header != PART_COLUMNS:
        failures.append(
            f"{path.name}: header drift: extra={sorted(set(header) - set(PART_COLUMNS))} "
            f"missing={sorted(set(PART_COLUMNS) - set(header))}"
        )
        return failures, {}
    records: list[dict[str, str]] = []
    seen: set[str] = set()
    for line_number, row in enumerate(rows, start=2):
        where = f"{path.name}:{line_number}"
        if len(row) != len(header):
            failures.append(f"{where}: width {len(row)} != {len(header)}")
            continue
        record = dict(zip(header, row))
        records.append(record)
        sha = record["sha256"]
        if not HEX64.match(sha):
            failures.append(f"{where}: sha256 {sha!r} is not 64 lowercase hex")
        elif sha in seen:
            failures.append(f"{where}: duplicate sha256 {sha}")
        seen.add(sha)
        local_path = record["local_path"]
        if not local_path:
            failures.append(f"{where}: empty local_path")
        if "heldout" in local_path.lower():
            failures.append(f"{where}: held-out path leaked: {local_path}")
        if record["source"] not in SOURCE_VALUES:
            failures.append(f"{where}: source {record['source']!r}")
        if record["status"] not in STATUSES:
            failures.append(f"{where}: status {record['status']!r}")
        if record["stage"] not in STAGES:
            failures.append(f"{where}: stage {record['stage']!r}")
        if not TOKEN.match(record["sub_mechanism"] or ""):
            failures.append(
                f"{where}: sub_mechanism {record['sub_mechanism']!r}"
            )
        if not TOKEN.match(record["fix_class"] or ""):
            failures.append(f"{where}: fix_class {record['fix_class']!r}")
        if not TOKEN.match(record["root_cause"] or ""):
            failures.append(f"{where}: root_cause {record['root_cause']!r}")
        if record["recovery_upper_bound"] not in RECOVERY_VALUES:
            failures.append(
                f"{where}: recovery_upper_bound "
                f"{record['recovery_upper_bound']!r}"
            )
        for column in INT_COLUMNS:
            if record[column] and not _is_int(record[column]):
                failures.append(f"{where}: {column}={record[column]!r} not int")
        for column in NUMERIC_COLUMNS:
            if not record[column]:
                continue
            if column == "jacobian_condition" and record[column] in {"inf", "-inf"}:
                continue
            if not _is_number(record[column]):
                failures.append(f"{where}: {column}={record[column]!r} not numeric")
        for column in BOOL_COLUMNS:
            if record[column] and not _is_bool(record[column]):
                failures.append(f"{where}: {column}={record[column]!r} not bool")
        for column in EXPERIMENT_COLUMNS:
            if not _experiment_ok(record[column]):
                failures.append(f"{where}: {column}={record[column]!r}")
        surface_total = sum(
            int(record[column])
            for column in (
                "n_planes",
                "n_cylinders",
                "n_cones",
                "n_spheres",
                "n_tori",
                "n_revolutions",
                "n_bsplines",
                "n_other_surfaces",
            )
        )
        if surface_total != int(record["n_faces"] or 0):
            failures.append(
                f"{where}: surface counts {surface_total} != n_faces "
                f"{record['n_faces']}"
            )
        exact_experiments = [
            column
            for column in EXPERIMENT_COLUMNS
            if record[column] == "exact"
        ]
        if exact_experiments:
            if record["recovery_upper_bound"] != "exact":
                failures.append(
                    f"{where}: {exact_experiments} exact but recovery "
                    f"{record['recovery_upper_bound']!r}"
                )
            if not record["recovered_by"]:
                failures.append(f"{where}: exact experiment but empty recovered_by")
        if record["recovered_by"] and record["recovery_upper_bound"] != "exact":
            failures.append(
                f"{where}: recovered_by {record['recovered_by']!r} but recovery "
                f"{record['recovery_upper_bound']!r}"
            )
        if record["status"] == "exact_ok" and record["recovery_upper_bound"] != "exact":
            failures.append(f"{where}: exact_ok row is not recovery=exact")
        if record["status"] == "emitter_refused" and not record["refusal_class"]:
            failures.append(f"{where}: emitter_refused row without refusal_class")
        if record["occt_statuses"]:
            for status in record["occt_statuses"].split(";"):
                if not status.startswith("BRepCheck_"):
                    failures.append(f"{where}: occt status {status!r}")
        if record["refusal_class"].startswith("rule3") and not (
            record["rel_volume_err"] or record["max_vertex_dist_mm"]
        ):
            failures.append(f"{where}: rule3 row without a measured error")
        for pair in filter(None, record["failing_surface_pair"].split("/")):
            if pair not in SURFACE_NAMES:
                failures.append(f"{where}: surface pair token {pair!r}")
        for triple in filter(None, record["failing_surface_triple"].split("/")):
            if triple not in SURFACE_NAMES:
                failures.append(f"{where}: surface triple token {triple!r}")
    summary = _recompute(records)
    summary["failures"] = failures
    return failures, summary


def _recompute(records: list[dict[str, str]]) -> dict[str, Any]:
    total = len(records)
    by_status = Counter(record["status"] for record in records)
    by_recovery = Counter(record["recovery_upper_bound"] for record in records)
    by_fix = Counter(record["fix_class"] for record in records)
    by_mechanism = Counter(record["sub_mechanism"] for record in records)
    pairs: Counter[str] = Counter()
    occt: Counter[str] = Counter()
    for record in records:
        if record["failing_surface_pair"]:
            pairs[record["failing_surface_pair"]] += 1
        for status in filter(None, record["occt_statuses"].split(";")):
            occt[status] += 1
    conditions = [
        float(record["jacobian_condition"])
        for record in records
        if record["jacobian_condition"]
        and _is_number(record["jacobian_condition"])
    ]
    return {
        "parts": total,
        "by_status": dict(sorted(by_status.items())),
        "by_recovery": dict(sorted(by_recovery.items())),
        "by_fix_class": dict(sorted(by_fix.items())),
        "by_mechanism": dict(sorted(by_mechanism.items())),
        "surface_pairs": dict(pairs.most_common(10)),
        "occt_statuses": dict(sorted(occt.items())),
        "max_jacobian_condition": max(conditions) if conditions else None,
    }


def _expected_summary_rows(records: list[dict[str, str]]) -> list[dict[str, Any]]:
    total = len(records)
    by_class: dict[str, list[dict[str, str]]] = {}
    for record in records:
        by_class.setdefault(record["fix_class"], []).append(record)
    expected: list[dict[str, Any]] = []
    for fix_class, items in by_class.items():
        expected.append(
            {
                "fix_class": fix_class,
                "parts": len(items),
                "share_pct": len(items) / total * 100.0,
                "exact_recoveries": sum(
                    1
                    for item in items
                    if item["recovery_upper_bound"] == "exact"
                ),
                "emits_invalid": sum(
                    1
                    for item in items
                    if item["recovery_upper_bound"] == "emits-invalid"
                ),
                "recovered_by_experiment": ";".join(
                    sorted(
                        {
                            column.removeprefix("experiment_")
                            for item in items
                            for column in EXPERIMENT_COLUMNS
                            if item[column] == "exact"
                        }
                    )
                ),
            }
        )
    expected.sort(
        key=lambda item: (
            -int(item["exact_recoveries"]),
            -int(item["parts"]),
            item["fix_class"],
        )
    )
    for rank, item in enumerate(expected, start=1):
        item["rank"] = rank
    return expected


def check_summary(
    path: Path = SUMMARY, records: list[dict[str, str]] | None = None
) -> tuple[list[str], dict[str, Any]]:
    """Validate the summary CSV against the parts rows it aggregates."""
    failures: list[str] = []
    header, rows = _read_table(path)
    if header != SUMMARY_COLUMNS:
        failures.append(
            f"{path.name}: header drift: extra={sorted(set(header) - set(SUMMARY_COLUMNS))} "
            f"missing={sorted(set(SUMMARY_COLUMNS) - set(header))}"
        )
        return failures, {}
    if records is None:
        _parts_header, parts_rows = _read_table(PARTS)
        records = [dict(zip(PART_COLUMNS, row)) for row in parts_rows]
    expected = _expected_summary_rows(records)
    actual: list[dict[str, str]] = []
    for line_number, row in enumerate(rows, start=2):
        where = f"{path.name}:{line_number}"
        if len(row) != len(header):
            failures.append(f"{where}: width {len(row)} != {len(header)}")
            continue
        actual.append(dict(zip(header, row)))
    if len(actual) != len(expected):
        failures.append(
            f"{path.name}: {len(actual)} summary rows, expected {len(expected)}"
        )
    expected_by_class = {item["fix_class"]: item for item in expected}
    seen: set[str] = set()
    for record in actual:
        where = f"{path.name}:{record['fix_class']}"
        fix_class = record["fix_class"]
        if fix_class in seen:
            failures.append(f"{where}: duplicate fix_class")
        seen.add(fix_class)
        want = expected_by_class.get(fix_class)
        if want is None:
            failures.append(f"{where}: unexpected fix_class")
            continue
        if not _is_int(record["rank"]) or int(record["rank"]) != want["rank"]:
            failures.append(
                f"{where}: rank {record['rank']!r} != {want['rank']}"
            )
        if not _is_int(record["parts"]) or int(record["parts"]) != want["parts"]:
            failures.append(
                f"{where}: parts {record['parts']!r} != {want['parts']}"
            )
        if not _is_number(record["share_pct"]) or abs(
            float(record["share_pct"]) - want["share_pct"]
        ) > 0.01:
            failures.append(
                f"{where}: share_pct {record['share_pct']!r} != "
                f"{want['share_pct']:.4f}"
            )
        for column in ("exact_recoveries", "emits_invalid"):
            if not _is_int(record[column]) or int(record[column]) != want[column]:
                failures.append(
                    f"{where}: {column} {record[column]!r} != {want[column]}"
                )
        if record["recovered_by_experiment"] != want["recovered_by_experiment"]:
            failures.append(
                f"{where}: recovered_by_experiment "
                f"{record['recovered_by_experiment']!r} != "
                f"{want['recovered_by_experiment']!r}"
            )
    total_parts = sum(int(record["parts"]) for record in actual if _is_int(record["parts"]))
    if records and total_parts != len(records):
        failures.append(
            f"{path.name}: summary parts sum {total_parts} != parts rows {len(records)}"
        )
    return failures, {
        "summary_rows": len(actual),
        "parts_sum": total_parts,
        "exact_recoveries": sum(
            int(record["exact_recoveries"])
            for record in actual
            if _is_int(record["exact_recoveries"])
        ),
    }


def print_summary(path: Path = PARTS) -> int:
    failures, summary = check_parts(path)
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    print(f"parts: {summary['parts']}")
    print("status: " + " ".join(f"{k}={v}" for k, v in summary["by_status"].items()))
    print("recovery: " + " ".join(f"{k}={v}" for k, v in summary["by_recovery"].items()))
    print("occt: " + " ".join(f"{k}={v}" for k, v in summary["occt_statuses"].items()))
    print("surface pairs:")
    for pair, count in summary["surface_pairs"].items():
        print(f"  {count:>3} {pair}")
    print("fix classes:")
    for fix_class, count in summary["by_fix_class"].items():
        print(f"  {count:>3} {fix_class}")
    if summary["max_jacobian_condition"] is not None:
        print(f"max jacobian condition: {summary['max_jacobian_condition']:.6g}")
    return 0


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _good_part(sha: str, **overrides: str) -> dict[str, str]:
    row = {column: "" for column in PART_COLUMNS}
    row.update(
        {
            "sha256": sha,
            "local_path": "corpus/sample/part.CATPart",
            "source": "wave5",
            "family": "planar_cyl",
            "wave5_status": "emitter_refused",
            "wave5_cause": "edge-spline-exceeded",
            "status": "emitter_refused",
            "refusal_class": "edge-spline-exceeded",
            "refusal_detail": "projected B-spline cannot reach 5e-05 mm",
            "stage": "edge-curve",
            "sub_mechanism": "edge-spline-accuracy",
            "surface_mix": "PLANE:2;CYLINDRICAL_SURFACE:1",
            "n_faces": "3",
            "n_planes": "2",
            "n_cylinders": "1",
            "n_cones": "0",
            "n_spheres": "0",
            "n_tori": "0",
            "n_revolutions": "0",
            "n_bsplines": "0",
            "n_other_surfaces": "0",
            "failing_surface_pair": "CYLINDRICAL_SURFACE/PLANE",
            "n_edge_curve_failures": "1",
            "n_projection_failures": "0",
            "n_corner_solves": "4",
            "n_corner_failures": "0",
            "experiment_spline_points": "exact",
            "recovered_by": "spline_points",
            "fix_class": "spline-knot-increase",
            "recovery_upper_bound": "exact",
            "root_cause": "spline-refinement",
            "note": "unblocked by experiment_spline_points",
        }
    )
    row.update(overrides)
    return row


def _write_parts(path: Path, rows: Iterable[dict[str, str]]) -> None:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=PART_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    path.write_text(buffer.getvalue(), encoding="utf-8")


def _write_summary(path: Path, records: list[dict[str, str]]) -> None:
    rows = []
    for item in _expected_summary_rows(records):
        rows.append(
            {
                "fix_class": item["fix_class"],
                "rank": str(item["rank"]),
                "parts": str(item["parts"]),
                "share_pct": f"{item['share_pct']:.4f}",
                "exact_recoveries": str(item["exact_recoveries"]),
                "emits_invalid": str(item["emits_invalid"]),
                "recovered_by_experiment": item["recovered_by_experiment"],
                "surface_pairs": "",
                "root_causes": "",
                "notes": "",
            }
        )
    _write_summary_rows(path, rows)


def _write_summary_rows(path: Path, rows: Iterable[dict[str, str]]) -> None:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=SUMMARY_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    path.write_text(buffer.getvalue(), encoding="utf-8")


def _selftest() -> int:
    failures: list[str] = []

    def expect_ok(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    with tempfile.TemporaryDirectory(prefix="dyn52-check-") as directory:
        root = Path(directory)
        good = [
            _good_part("a" * 64),
            _good_part(
                "b" * 64,
                status="validation_failed",
                refusal_class="rule3",
                stage="fidelity",
                sub_mechanism="rule3-volume",
                fix_class="fidelity-honest-negative",
                recovery_upper_bound="none",
                root_cause="rule3-volume",
                experiment_spline_points="",
                recovered_by="",
                rel_volume_err="0.01",
                occt_statuses="",
            ),
            _good_part(
                "c" * 64,
                status="validation_failed",
                refusal_class="BRepCheck_CheckFail",
                stage="occt",
                sub_mechanism="occt-checkfail",
                fix_class="occt-checkfail",
                recovery_upper_bound="none",
                root_cause="occt-kernel-invalid",
                experiment_spline_points="",
                recovered_by="",
                occt_statuses="BRepCheck_CheckFail",
                is_valid="false",
            ),
        ]
        parts = root / "parts.csv"
        summary = root / "summary.csv"
        _write_parts(parts, good)
        _write_summary(summary, good)
        part_failures, part_summary = check_parts(parts)
        expect_ok(not part_failures, f"good parts rejected: {part_failures}")
        expect_ok(part_summary.get("parts") == 3, "good parts count")
        summary_failures, summary_info = check_summary(summary, good)
        expect_ok(not summary_failures, f"good summary rejected: {summary_failures}")
        expect_ok(summary_info.get("exact_recoveries") == 1, "summary exact count")

        def expect_part_failure(needle: str, rows: list[dict[str, str]]) -> None:
            candidate = root / "candidate.csv"
            _write_parts(candidate, rows)
            found, _summary = check_parts(candidate)
            expect_ok(
                any(needle in failure for failure in found),
                f"expected {needle!r}, got {found}",
            )

        expect_part_failure(
            "duplicate sha256",
            [_good_part("a" * 64), _good_part("a" * 64)],
        )
        expect_part_failure(
            "held-out path leaked",
            [_good_part("a" * 64, local_path="heldout-v2/part.CATPart")],
        )
        expect_part_failure(
            "not numeric",
            [_good_part("a" * 64, jacobian_condition="not-a-number")],
        )
        expect_part_failure(
            "!= n_faces",
            [_good_part("a" * 64, n_faces="4")],
        )
        expect_part_failure(
            "exact but recovery",
            [_good_part("a" * 64, recovery_upper_bound="none")],
        )
        expect_part_failure(
            "empty recovered_by",
            [_good_part("a" * 64, recovered_by="")],
        )
        expect_part_failure(
            "experiment_spline_points='maybe'",
            [_good_part("a" * 64, experiment_spline_points="maybe")],
        )
        expect_part_failure(
            "occt status",
            [_good_part("a" * 64, occt_statuses="Weird_Status")],
        )
        expect_part_failure(
            "surface pair token",
            [_good_part("a" * 64, failing_surface_pair="MAGIC_SURFACE/PLANE")],
        )

        # Summary drift: one count moved.
        drifted = [_good_part("a" * 64)]
        _write_summary(summary, drifted)
        summary_rows = list(csv.DictReader(io.StringIO(summary.read_text(encoding="utf-8"))))
        summary_rows[0]["parts"] = str(int(summary_rows[0]["parts"]) + 1)
        _write_summary_rows(summary, summary_rows)
        found, _info = check_summary(summary, drifted)
        expect_ok(
            any("parts" in failure for failure in found),
            f"expected summary count drift, got {found}",
        )

        # Rank drift: the rank cell no longer matches the measured ordering.
        two = [
            _good_part("a" * 64),
            _good_part(
                "b" * 64,
                fix_class="other-class",
                experiment_spline_points="",
                recovered_by="",
                recovery_upper_bound="none",
                status="emitter_refused",
            ),
        ]
        _write_summary(summary, two)
        summary_rows = list(csv.DictReader(io.StringIO(summary.read_text(encoding="utf-8"))))
        summary_rows[1]["rank"] = "1"
        _write_summary_rows(summary, summary_rows)
        found, _info = check_summary(summary, two)
        expect_ok(
            any("rank" in failure for failure in found),
            f"expected rank drift, got {found}",
        )

        # Header drift.
        parts.write_text(
            parts.read_text(encoding="utf-8").replace("sha256,", "id,", 1),
            encoding="utf-8",
        )
        found, _summary = check_parts(parts)
        expect_ok(any("header drift" in failure for failure in found), "header drift")

    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    print("selftest ok: parts schema/vocabularies/cross-field, summary "
          "counts/ranks, drift detection")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the dyn-52 topology-refusal evidence CSVs."
    )
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.summary:
        return print_summary()
    failures, _summary = check_parts()
    if not failures:
        failures, _summary_info = check_summary()
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    print("ok: topology-refusals parts and summary CSVs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
