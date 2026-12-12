#!/usr/bin/env python3
"""Build and check the dyn-128 phase-2 before/after CSV family.

Inputs are the committed dyn-125 per-part rows, two runtime JSONL runs
(same-base pre-fix cohort and post-fix cohort), the post-fix regression
sample, and the two census edge families (same-base pre-fix and
post-fix).  Outputs are the four committed CSVs:

* ``dyn-128-phase2-cohort.csv`` -- one row per cohort part with the
  dyn-125 before cell, the same-base before cell, the after cell and
  the census failure classes on both sides;
* ``dyn-128-phase2-regression.csv`` -- one row per deterministic
  regression sample part (first 150 dyn-125 ``exact_ok`` by SHA);
* ``dyn-128-phase2-classes.csv`` -- edge and part counts per census
  failure class, before vs after, plus the exact gains by class;
* ``dyn-128-phase2-summary.csv`` -- the metric cells recomputed from
  the three per-row files.

Usage::

    .venv/bin/python scripts/triage/build_dyn128_phase2_csvs.py \
        --build --run-dir ~/.local/state/catpart-parser/coding-plan/runs/dyn-128-p2

    .venv/bin/python scripts/triage/build_dyn128_phase2_csvs.py --check
    .venv/bin/python scripts/triage/build_dyn128_phase2_csvs.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
DEFAULT_RUN_DIR = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-128-p2"
)

COHORT_NAME = "dyn-128-phase2-cohort.csv"
REGRESSION_NAME = "dyn-128-phase2-regression.csv"
CLASSES_NAME = "dyn-128-phase2-classes.csv"
SUMMARY_NAME = "dyn-128-phase2-summary.csv"

COHORT_STATUS = "emitter_refused"
COHORT_CAUSE = "edge-spline-exceeded"
REGRESSION_SAMPLE = 150
COHORT_SIZE = 134

COHORT_HEADER = [
    "sha256",
    "local_path",
    "dyn125_status",
    "dyn125_cause",
    "same_base_before_status",
    "same_base_before_refusal",
    "d1_only_status",
    "d1_only_refusal",
    "after_status",
    "after_refusal",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_n_solids",
    "after_max_vertex_dist_mm",
    "after_rel_volume_err",
    "after_volume_tol_rel",
    "gained_vs_same_base",
    "gained_vs_dyn125",
    "lost_vs_same_base",
    "before_fail_edges",
    "after_fail_edges",
    "before_fail_classes",
    "after_fail_classes",
]

REGRESSION_HEADER = [
    "sha256",
    "local_path",
    "dyn125_status",
    "after_status",
    "after_refusal",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_max_vertex_dist_mm",
    "after_rel_volume_err",
    "retained",
]

CLASSES_HEADER = [
    "failure_class",
    "before_edges",
    "after_edges",
    "delta_edges",
    "before_parts",
    "after_parts",
    "delta_parts",
    "gained_parts",
]

SUMMARY_HEADER = ["metric", "value"]

CLASSES = (
    "newton-stalled",
    "interpolation-singular",
    "refinement-not-converged",
    "refinement-stagnated",
    "spline-not-reached",
    "newton-diverged",
)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _read_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            part_id = str(row["part_id"])
            if part_id in rows:
                raise SystemExit(f"{path}: duplicate part_id {part_id}")
            rows[part_id] = row
    return rows


def _num(value: Any) -> str:
    return "" if value is None else repr(float(value))


def _flag(value: Any) -> str:
    if value is None:
        return ""
    return "1" if bool(value) else "0"


def _write_csv(path: Path, header: Sequence[str], rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _census_classes(directory: Path) -> tuple[dict[str, list[str]], list[dict[str, str]]]:
    edges = _read_csv(directory / "dyn-128-edge-spline-edges.csv")
    by_part: dict[str, list[str]] = {}
    for row in edges:
        by_part.setdefault(row["sha256"], []).append(row["failure_class"])
    return by_part, edges


def _cohort_rows(
    dyn125: dict[str, dict[str, str]],
    before: dict[str, dict[str, Any]],
    d1_only: dict[str, dict[str, Any]],
    after: dict[str, dict[str, Any]],
    before_classes: dict[str, list[str]],
    after_classes: dict[str, list[str]],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for part_id in sorted(dyn125):
        old = dyn125[part_id]
        before_row = before.get(part_id, {})
        d1_row = d1_only.get(part_id, {})
        after_row = after.get(part_id, {})
        before_status = str(before_row.get("status", ""))
        after_status = str(after_row.get("status", ""))
        gained_same_base = int(after_status == "exact_ok" and before_status != "exact_ok")
        gained_dyn125 = int(after_status == "exact_ok" and old["status"] != "exact_ok")
        lost = int(before_status == "exact_ok" and after_status != "exact_ok")
        rows.append(
            {
                "sha256": part_id,
                "local_path": old["local_path"],
                "dyn125_status": old["status"],
                "dyn125_cause": old.get("primary_cause", ""),
                "same_base_before_status": before_status,
                "same_base_before_refusal": str(before_row.get("refusal") or ""),
                "d1_only_status": str(d1_row.get("status", "")),
                "d1_only_refusal": str(d1_row.get("refusal") or ""),
                "after_status": after_status,
                "after_refusal": str(after_row.get("refusal") or ""),
                "after_rule1_ok": _flag(after_row.get("rule1_ok")),
                "after_rule2_ok": _flag(after_row.get("rule2_ok")),
                "after_rule3_ok": _flag(after_row.get("rule3_ok")),
                "after_n_solids": "" if after_row.get("n_solids") is None else str(after_row["n_solids"]),
                "after_max_vertex_dist_mm": _num(after_row.get("max_vertex_dist_mm")),
                "after_rel_volume_err": _num(after_row.get("rel_volume_err")),
                "after_volume_tol_rel": _num(after_row.get("volume_tol_rel")),
                "gained_vs_same_base": str(gained_same_base),
                "gained_vs_dyn125": str(gained_dyn125),
                "lost_vs_same_base": str(lost),
                "before_fail_edges": str(len(before_classes.get(part_id, []))),
                "after_fail_edges": str(len(after_classes.get(part_id, []))),
                "before_fail_classes": ";".join(sorted(set(before_classes.get(part_id, [])))),
                "after_fail_classes": ";".join(sorted(set(after_classes.get(part_id, [])))),
            }
        )
    return rows


def _regression_rows(
    dyn125_exact: Sequence[str],
    dyn125: dict[str, dict[str, str]],
    after: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for part_id in dyn125_exact:
        old = dyn125[part_id]
        after_row = after.get(part_id, {})
        after_status = str(after_row.get("status", ""))
        rows.append(
            {
                "sha256": part_id,
                "local_path": old["local_path"],
                "dyn125_status": old["status"],
                "after_status": after_status,
                "after_refusal": str(after_row.get("refusal") or ""),
                "after_rule1_ok": _flag(after_row.get("rule1_ok")),
                "after_rule2_ok": _flag(after_row.get("rule2_ok")),
                "after_rule3_ok": _flag(after_row.get("rule3_ok")),
                "after_max_vertex_dist_mm": _num(after_row.get("max_vertex_dist_mm")),
                "after_rel_volume_err": _num(after_row.get("rel_volume_err")),
                "retained": "1" if after_status == "exact_ok" else "0",
            }
        )
    return rows


def _classes_rows(
    cohort_rows: Sequence[dict[str, str]],
    before_edges: Sequence[dict[str, str]],
    after_edges: Sequence[dict[str, str]],
) -> list[dict[str, str]]:
    gained = [row for row in cohort_rows if row["gained_vs_same_base"] == "1"]
    before_counts = Counter(row["failure_class"] for row in before_edges)
    after_counts = Counter(row["failure_class"] for row in after_edges)
    before_parts: dict[str, set[str]] = {}
    after_parts: dict[str, set[str]] = {}
    for row in before_edges:
        before_parts.setdefault(row["failure_class"], set()).add(row["sha256"])
    for row in after_edges:
        after_parts.setdefault(row["failure_class"], set()).add(row["sha256"])
    rows: list[dict[str, str]] = []
    for failure_class in sorted(
        set(CLASSES)
        | set(before_counts)
        | set(after_counts)
    ):
        gained_parts = sum(
            1
            for row in gained
            if failure_class in row["before_fail_classes"].split(";")
        )
        before_count = before_counts.get(failure_class, 0)
        after_count = after_counts.get(failure_class, 0)
        before_part_count = len(before_parts.get(failure_class, set()))
        after_part_count = len(after_parts.get(failure_class, set()))
        rows.append(
            {
                "failure_class": failure_class,
                "before_edges": str(before_count),
                "after_edges": str(after_count),
                "delta_edges": str(after_count - before_count),
                "before_parts": str(before_part_count),
                "after_parts": str(after_part_count),
                "delta_parts": str(after_part_count - before_part_count),
                "gained_parts": str(gained_parts),
            }
        )
    return rows


def _summary_rows(
    cohort_rows: Sequence[dict[str, str]],
    regression_rows: Sequence[dict[str, str]],
    classes_rows: Sequence[dict[str, str]],
) -> list[dict[str, str]]:
    after_status = Counter(row["after_status"] for row in cohort_rows)
    before_status = Counter(row["same_base_before_status"] for row in cohort_rows)
    gained = sum(int(row["gained_vs_same_base"]) for row in cohort_rows)
    lost = sum(int(row["lost_vs_same_base"]) for row in cohort_rows)
    gained_dyn125 = sum(int(row["gained_vs_dyn125"]) for row in cohort_rows)
    regression_retained = sum(int(row["retained"]) for row in regression_rows)
    cells: list[tuple[str, str]] = [
        ("cohort_parts", str(len(cohort_rows))),
        ("dyn125_before_exact_ok", str(sum(1 for row in cohort_rows if row["dyn125_status"] == "exact_ok"))),
        ("same_base_before_exact_ok", str(before_status.get("exact_ok", 0))),
        ("after_exact_ok", str(after_status.get("exact_ok", 0))),
        ("gained_vs_same_base", str(gained)),
        ("lost_vs_same_base", str(lost)),
        ("gained_vs_dyn125", str(gained_dyn125)),
        ("d1_only_exact_ok", str(sum(1 for row in cohort_rows if row["d1_only_status"] == "exact_ok"))),
        ("gained_d1_vs_same_base", str(sum(1 for row in cohort_rows if row["d1_only_status"] == "exact_ok" and row["same_base_before_status"] != "exact_ok"))),
        ("gained_d2_over_d1", str(sum(1 for row in cohort_rows if row["after_status"] == "exact_ok" and row["d1_only_status"] != "exact_ok"))),
        ("lost_d1_vs_same_base", str(sum(1 for row in cohort_rows if row["same_base_before_status"] == "exact_ok" and row["d1_only_status"] != "exact_ok"))),
        ("lost_d2_over_d1", str(sum(1 for row in cohort_rows if row["d1_only_status"] == "exact_ok" and row["after_status"] != "exact_ok"))),
        ("after_emitter_refused", str(after_status.get("emitter_refused", 0))),
        ("after_validation_failed", str(after_status.get("validation_failed", 0))),
        ("after_error", str(after_status.get("error", 0))),
        ("same_base_before_emitter_refused", str(before_status.get("emitter_refused", 0))),
        ("d1_only_emitter_refused", str(sum(1 for row in cohort_rows if row["d1_only_status"] == "emitter_refused"))),
        ("d1_only_validation_failed", str(sum(1 for row in cohort_rows if row["d1_only_status"] == "validation_failed"))),
        ("after_edge_spline_exceeded", str(sum(1 for row in cohort_rows if row["after_refusal"] == "edge-spline-exceeded"))),
        ("after_corner_refit_shift_exceeded", str(sum(1 for row in cohort_rows if row["after_refusal"] == "corner-refit-shift-exceeded"))),
        ("after_timeout", str(sum(1 for row in cohort_rows if row["after_refusal"].startswith("timeout:")))),
        ("after_rule1_failed", str(sum(1 for row in cohort_rows if row["after_status"] == "validation_failed" and row["after_refusal"].startswith("rule1:")))),
        ("after_rule2_failed", str(sum(1 for row in cohort_rows if row["after_status"] == "validation_failed" and row["after_refusal"].startswith("rule2:")))),
        ("after_rule3_failed", str(sum(1 for row in cohort_rows if row["after_status"] == "validation_failed" and row["after_refusal"].startswith("rule3:")))),
        ("after_worker_failed", str(sum(1 for row in cohort_rows if row["after_status"] == "validation_failed" and row["after_refusal"].startswith("worker:")))),
        ("census_before_edges", str(sum(int(row["before_edges"]) for row in classes_rows))),
        ("census_after_edges", str(sum(int(row["after_edges"]) for row in classes_rows))),
        ("census_before_parts_with_failures", str(sum(1 for row in cohort_rows if row["before_fail_edges"] != "0"))),
        ("census_after_parts_with_failures", str(sum(1 for row in cohort_rows if row["after_fail_edges"] != "0"))),
        ("regression_sample_parts", str(len(regression_rows))),
        ("regression_retained", str(regression_retained)),
        ("regression_lost", str(len(regression_rows) - regression_retained)),
    ]
    return [{"metric": metric, "value": value} for metric, value in cells]


def build(run_dir: Path) -> None:
    dyn125_rows = _read_csv(DYN125_PARTS)
    dyn125 = {row["sha256"]: row for row in dyn125_rows}
    cohort_ids = sorted(
        row["sha256"]
        for row in dyn125_rows
        if row["status"] == COHORT_STATUS and row.get("primary_cause") == COHORT_CAUSE
    )
    if len(cohort_ids) != COHORT_SIZE:
        raise SystemExit(
            f"cohort is {len(cohort_ids)} parts, expected {COHORT_SIZE}"
        )
    dyn125_cohort = {part_id: dyn125[part_id] for part_id in cohort_ids}
    dyn125_exact = sorted(
        row["sha256"] for row in dyn125_rows if row["status"] == "exact_ok"
    )
    regression_ids = dyn125_exact[:REGRESSION_SAMPLE]

    before = _read_jsonl(run_dir / "before-parts.jsonl")
    d1_only = _read_jsonl(run_dir / "d1-only-parts.jsonl")
    after = _read_jsonl(run_dir / "cohort-after.jsonl")
    regression = _read_jsonl(run_dir / "regression-after.jsonl")
    missing_before = sorted(set(cohort_ids) - set(before))
    missing_d1 = sorted(set(cohort_ids) - set(d1_only))
    missing_after = sorted(set(cohort_ids) - set(after))
    missing_regression = sorted(set(regression_ids) - set(regression))
    if missing_before or missing_d1 or missing_after or missing_regression:
        raise SystemExit(
            "run directory is incomplete: "
            f"before={len(missing_before)} d1={len(missing_d1)} "
            f"after={len(missing_after)} regression={len(missing_regression)}"
        )

    before_classes, before_edges = _census_classes(run_dir / "census-before")
    after_classes, after_edges = _census_classes(run_dir / "census-after")
    cohort_rows = _cohort_rows(
        dyn125_cohort,
        before,
        d1_only,
        after,
        before_classes,
        after_classes,
    )
    regression_rows = _regression_rows(regression_ids, dyn125, regression)
    classes_rows = _classes_rows(cohort_rows, before_edges, after_edges)
    summary_rows = _summary_rows(cohort_rows, regression_rows, classes_rows)

    _write_csv(DATA / COHORT_NAME, COHORT_HEADER, cohort_rows)
    _write_csv(DATA / REGRESSION_NAME, REGRESSION_HEADER, regression_rows)
    _write_csv(DATA / CLASSES_NAME, CLASSES_HEADER, classes_rows)
    _write_csv(DATA / SUMMARY_NAME, SUMMARY_HEADER, summary_rows)
    print(
        f"wrote {COHORT_NAME} ({len(cohort_rows)} parts), "
        f"{REGRESSION_NAME} ({len(regression_rows)} parts), "
        f"{CLASSES_NAME} ({len(classes_rows)} classes), "
        f"{SUMMARY_NAME} ({len(summary_rows)} cells)"
    )


def check() -> list[str]:
    problems: list[str] = []
    cohort = _read_csv(DATA / COHORT_NAME)
    regression = _read_csv(DATA / REGRESSION_NAME)
    classes = _read_csv(DATA / CLASSES_NAME)
    summary = {row["metric"]: row["value"] for row in _read_csv(DATA / SUMMARY_NAME)}

    if len(cohort) != COHORT_SIZE:
        problems.append(f"cohort rows {len(cohort)} != {COHORT_SIZE}")
    if [row["sha256"] for row in cohort] != sorted(row["sha256"] for row in cohort):
        problems.append("cohort rows are not sorted by sha256")
    if len({row["sha256"] for row in cohort}) != len(cohort):
        problems.append("cohort rows are not unique")
    if len(regression) != REGRESSION_SAMPLE:
        problems.append(f"regression rows {len(regression)} != {REGRESSION_SAMPLE}")
    if [row["sha256"] for row in regression] != sorted(
        row["sha256"] for row in regression
    ):
        problems.append("regression rows are not sorted by sha256")
    if any(row["dyn125_status"] != "exact_ok" for row in regression):
        problems.append("a regression row was not exact_ok in dyn-125")

    after_status = Counter(row["after_status"] for row in cohort)
    before_status = Counter(row["same_base_before_status"] for row in cohort)
    gained = sum(int(row["gained_vs_same_base"]) for row in cohort)
    lost = sum(int(row["lost_vs_same_base"]) for row in cohort)
    gained_dyn125 = sum(int(row["gained_vs_dyn125"]) for row in cohort)
    d1_gained = sum(
        1
        for row in cohort
        if row["d1_only_status"] == "exact_ok"
        and row["same_base_before_status"] != "exact_ok"
    )
    d2_gained = sum(
        1
        for row in cohort
        if row["after_status"] == "exact_ok"
        and row["d1_only_status"] != "exact_ok"
    )
    d1_lost = sum(
        1
        for row in cohort
        if row["same_base_before_status"] == "exact_ok"
        and row["d1_only_status"] != "exact_ok"
    )
    d2_lost = sum(
        1
        for row in cohort
        if row["d1_only_status"] == "exact_ok"
        and row["after_status"] != "exact_ok"
    )
    retained = sum(int(row["retained"]) for row in regression)

    expected = {
        "cohort_parts": str(len(cohort)),
        "dyn125_before_exact_ok": str(
            sum(1 for row in cohort if row["dyn125_status"] == "exact_ok")
        ),
        "same_base_before_exact_ok": str(before_status.get("exact_ok", 0)),
        "after_exact_ok": str(after_status.get("exact_ok", 0)),
        "gained_vs_same_base": str(gained),
        "lost_vs_same_base": str(lost),
        "gained_vs_dyn125": str(gained_dyn125),
        "d1_only_exact_ok": str(
            sum(1 for row in cohort if row["d1_only_status"] == "exact_ok")
        ),
        "gained_d1_vs_same_base": str(d1_gained),
        "gained_d2_over_d1": str(d2_gained),
        "lost_d1_vs_same_base": str(d1_lost),
        "lost_d2_over_d1": str(d2_lost),
        "after_emitter_refused": str(after_status.get("emitter_refused", 0)),
        "after_validation_failed": str(after_status.get("validation_failed", 0)),
        "after_error": str(after_status.get("error", 0)),
        "same_base_before_emitter_refused": str(before_status.get("emitter_refused", 0)),
        "d1_only_emitter_refused": str(
            sum(1 for row in cohort if row["d1_only_status"] == "emitter_refused")
        ),
        "d1_only_validation_failed": str(
            sum(1 for row in cohort if row["d1_only_status"] == "validation_failed")
        ),
        "after_edge_spline_exceeded": str(
            sum(1 for row in cohort if row["after_refusal"] == "edge-spline-exceeded")
        ),
        "after_corner_refit_shift_exceeded": str(
            sum(
                1
                for row in cohort
                if row["after_refusal"] == "corner-refit-shift-exceeded"
            )
        ),
        "after_timeout": str(
            sum(1 for row in cohort if row["after_refusal"].startswith("timeout:"))
        ),
        "after_rule1_failed": str(
            sum(
                1
                for row in cohort
                if row["after_status"] == "validation_failed"
                and row["after_refusal"].startswith("rule1:")
            )
        ),
        "after_rule2_failed": str(
            sum(
                1
                for row in cohort
                if row["after_status"] == "validation_failed"
                and row["after_refusal"].startswith("rule2:")
            )
        ),
        "after_rule3_failed": str(
            sum(
                1
                for row in cohort
                if row["after_status"] == "validation_failed"
                and row["after_refusal"].startswith("rule3:")
            )
        ),
        "after_worker_failed": str(
            sum(
                1
                for row in cohort
                if row["after_status"] == "validation_failed"
                and row["after_refusal"].startswith("worker:")
            )
        ),
        "census_before_edges": str(sum(int(row["before_edges"]) for row in classes)),
        "census_after_edges": str(sum(int(row["after_edges"]) for row in classes)),
        "census_before_parts_with_failures": str(
            sum(1 for row in cohort if row["before_fail_edges"] != "0")
        ),
        "census_after_parts_with_failures": str(
            sum(1 for row in cohort if row["after_fail_edges"] != "0")
        ),
        "regression_sample_parts": str(len(regression)),
        "regression_retained": str(retained),
        "regression_lost": str(len(regression) - retained),
    }
    for metric, value in expected.items():
        if summary.get(metric) != value:
            problems.append(
                f"summary {metric}={summary.get(metric)!r} != recomputed {value!r}"
            )
    if summary.get("lost_vs_same_base") != "0":
        problems.append("same-base cohort lost a part")
    if summary.get("regression_lost") != "0":
        problems.append("regression sample lost a part")

    before_edges = sum(int(row["before_edges"]) for row in classes)
    after_edges = sum(int(row["after_edges"]) for row in classes)
    if before_edges != int(expected["census_before_edges"]):
        problems.append("class before edge total mismatch")
    if after_edges != int(expected["census_after_edges"]):
        problems.append("class after edge total mismatch")
    for row in classes:
        if int(row["delta_edges"]) != int(row["after_edges"]) - int(row["before_edges"]):
            problems.append(f"{row['failure_class']}: delta_edges mismatch")
        if int(row["delta_parts"]) != int(row["after_parts"]) - int(row["before_parts"]):
            problems.append(f"{row['failure_class']}: delta_parts mismatch")
    return problems


def _selftest() -> int:
    cohort = [
        {
            "sha256": "a",
            "dyn125_status": "emitter_refused",
            "same_base_before_status": "emitter_refused",
            "d1_only_status": "exact_ok",
            "after_status": "exact_ok",
            "after_refusal": "",
            "gained_vs_same_base": "1",
            "gained_vs_dyn125": "1",
            "lost_vs_same_base": "0",
            "before_fail_edges": "2",
            "after_fail_edges": "0",
            "before_fail_classes": "newton-stalled",
        },
        {
            "sha256": "b",
            "dyn125_status": "emitter_refused",
            "same_base_before_status": "exact_ok",
            "d1_only_status": "exact_ok",
            "after_status": "exact_ok",
            "after_refusal": "",
            "gained_vs_same_base": "0",
            "gained_vs_dyn125": "1",
            "lost_vs_same_base": "0",
            "before_fail_edges": "0",
            "after_fail_edges": "0",
            "before_fail_classes": "",
        },
    ]
    before_edges = [
        {"sha256": "a", "failure_class": "newton-stalled"},
        {"sha256": "a", "failure_class": "newton-stalled"},
    ]
    after_edges: list[dict[str, str]] = []
    classes = _classes_rows(cohort, before_edges, after_edges)
    newton = next(row for row in classes if row["failure_class"] == "newton-stalled")
    assert newton["before_edges"] == "2"
    assert newton["after_edges"] == "0"
    assert newton["delta_edges"] == "-2"
    assert newton["gained_parts"] == "1"
    regression = [{"retained": "1"}] * REGRESSION_SAMPLE
    summary = {row["metric"]: row["value"] for row in _summary_rows(cohort, regression, classes)}
    assert summary["gained_vs_same_base"] == "1"
    assert summary["lost_vs_same_base"] == "0"
    assert summary["regression_retained"] == str(REGRESSION_SAMPLE)
    assert summary["census_before_edges"] == "2"
    assert summary["census_after_edges"] == "0"
    print("selftest ok: gain/loss flags, class deltas and summary cells")
    return 0


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="write the committed CSV family")
    parser.add_argument("--check", action="store_true", help="check the committed family")
    parser.add_argument("--selftest", action="store_true", help="pure in-memory selftest")
    parser.add_argument(
        "--run-dir",
        type=Path,
        default=DEFAULT_RUN_DIR,
        help="directory holding the JSONL runs and census-before/census-after",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.build:
        build(args.run_dir.expanduser().resolve())
    if args.check:
        problems = check()
        if problems:
            for problem in problems:
                print(f"dyn-128 phase2 CSV check: {problem}", file=sys.stderr)
            return 1
        print("dyn-128 phase2 CSV check: ok")
    if not args.build and not args.check and not args.selftest:
        _parse_args(["--help"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
