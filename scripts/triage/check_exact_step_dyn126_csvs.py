#!/usr/bin/env python3
"""Mechanical checker for the committed dyn-126 rescue evidence family.

The family has two CSV files:

* ``dyn-126-sample-parts.csv`` -- per-part before/after movement.
* ``dyn-126-summary.csv`` -- population counts recomputed from the parts.

The checker is stdlib-only and fail-closed: it validates headers, sample
sizes, population membership, outcome arithmetic, the OCCT Rule 1/2/3
cells on every ``exact_ok`` row, the zero-loss regression requirement and
the rescue metadata on every gain.  ``--selftest`` proves the checks by
mutating a synthetic in-memory family.
"""

from __future__ import annotations

import argparse
import csv
import math
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / "docs" / "evidence" / "data"
PARTS_NAME = "dyn-126-sample-parts.csv"
SUMMARY_NAME = "dyn-126-summary.csv"
CAUSES_NAME = "dyn-126-causes.csv"

POPULATIONS = ("cohort_no_closed_shell", "regression_exact_ok")
MIN_COHORT = 60
MIN_REGRESSION = 150
STATUSES = {"exact_ok", "emitter_refused", "validation_failed", "error"}
OUTCOMES = {"gained_exact", "retained_exact", "lost_exact", "still_failing"}
FLAGS = {"yes", "no", ""}

PART_COLUMNS = (
    "population",
    "sha256",
    "rel_path",
    "before_status",
    "before_primary_cause",
    "before_refusal",
    "after_status",
    "after_primary_cause",
    "after_refusal",
    "before_rule1_ok",
    "before_rule2_ok",
    "before_rule3_ok",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_n_solids",
    "after_rel_volume_err",
    "after_max_vertex_dist_mm",
    "after_volume_tol_rel",
    "outcome",
    "rescue_no_closed_shell",
    "rescue_planar_caps",
    "rescue_vertex_count",
    "rescue_triangle_count",
    "rescue_group_count",
    "rescue_closure_steps",
    "rescue_initial_detail",
)

CAUSE_COLUMNS = (
    "population",
    "phase",
    "status",
    "primary_cause",
    "count",
)

SUMMARY_COLUMNS = (
    "population",
    "sample_size",
    "before_exact",
    "after_exact",
    "gained_exact",
    "retained_exact",
    "lost_exact",
    "still_failing",
)


def _read_csv(path: Path, columns: tuple[str, ...]) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != columns:
            raise ValueError(
                f"{path.name}: header drift: {reader.fieldnames!r} != {list(columns)!r}"
            )
        rows = list(reader)
    for line_number, row in enumerate(rows, 2):
        if None in row:
            raise ValueError(f"{path.name}:{line_number}: extra columns")
    return rows


def _finite_positive(text: str) -> bool:
    try:
        value = float(text)
    except ValueError:
        return False
    return math.isfinite(value) and value > 0.0


def _finite_non_negative(text: str) -> bool:
    try:
        value = float(text)
    except ValueError:
        return False
    return math.isfinite(value) and value >= 0.0


def _check_exact_row(row: dict[str, str], label: str, errors: list[str]) -> None:
    if row["after_status"] != "exact_ok":
        return
    for flag in ("rule1_ok", "rule2_ok", "rule3_ok"):
        if row[f"after_{flag}"] != "yes":
            errors.append(f"{label}: exact row has after_{flag}={row[f'after_{flag}']!r}")
    if not _finite_positive(row["after_n_solids"]):
        errors.append(f"{label}: exact row lacks a positive solid count")
    if not _finite_non_negative(row["after_rel_volume_err"]):
        errors.append(f"{label}: exact row lacks a finite relative volume error")
    if not _finite_positive(row["after_volume_tol_rel"]):
        errors.append(f"{label}: exact row lacks a positive volume tolerance")
    elif _finite_non_negative(row["after_rel_volume_err"]):
        if float(row["after_rel_volume_err"]) > float(row["after_volume_tol_rel"]) + 1e-12:
            errors.append(f"{label}: exact row exceeds its volume tolerance")
    if not _finite_non_negative(row["after_max_vertex_dist_mm"]):
        errors.append(f"{label}: exact row lacks a finite vertex distance")
    elif float(row["after_max_vertex_dist_mm"]) > 1e-3:
        errors.append(f"{label}: exact row exceeds the 1e-3 mm vertex gate")


def check_parts(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for line_number, row in enumerate(rows, 2):
        label = f"parts:{line_number}"
        population = row["population"]
        if population not in POPULATIONS:
            errors.append(f"{label}: unknown population {population!r}")
            continue
        part_id = row["sha256"]
        if not part_id:
            errors.append(f"{label}: empty sha256")
        key = (population, part_id)
        if key in seen:
            errors.append(f"{label}: duplicate {key}")
        seen.add(key)
        if not row["rel_path"]:
            errors.append(f"{label}: empty rel_path")
        for field in ("before_status", "after_status"):
            if row[field] not in STATUSES:
                errors.append(f"{label}: bad {field}={row[field]!r}")
        for field in (
            "before_rule1_ok",
            "before_rule2_ok",
            "before_rule3_ok",
            "after_rule1_ok",
            "after_rule2_ok",
            "after_rule3_ok",
        ):
            if row[field] not in FLAGS:
                errors.append(f"{label}: bad {field}={row[field]!r}")
        if row["outcome"] not in OUTCOMES:
            errors.append(f"{label}: bad outcome={row['outcome']!r}")
        expected_outcome = _outcome(row["before_status"], row["after_status"])
        if row["outcome"] != expected_outcome:
            errors.append(
                f"{label}: outcome {row['outcome']!r} != {expected_outcome!r}"
            )
        _check_exact_row(row, label, errors)
        if row["outcome"] == "gained_exact":
            if row["rescue_no_closed_shell"] != "yes":
                errors.append(f"{label}: gain without rescue_no_closed_shell=yes")
            try:
                caps = int(row["rescue_planar_caps"])
            except ValueError:
                caps = 0
            if caps < 1:
                errors.append(f"{label}: gain without an accepted planar cap")

    cohort = [row for row in rows if row["population"] == POPULATIONS[0]]
    regression = [row for row in rows if row["population"] == POPULATIONS[1]]
    if len(cohort) < MIN_COHORT:
        errors.append(f"cohort sample {len(cohort)} < {MIN_COHORT}")
    if len(regression) < MIN_REGRESSION:
        errors.append(f"regression sample {len(regression)} < {MIN_REGRESSION}")
    if len(seen) != len(rows):
        errors.append("population/sha rows are not unique")
    cohort_ids = {row["sha256"] for row in cohort}
    regression_ids = {row["sha256"] for row in regression}
    if cohort_ids & regression_ids:
        errors.append("cohort and regression samples overlap")
    if sum(row["outcome"] == "gained_exact" for row in cohort) < 1:
        errors.append("cohort sample has no exact-validated gain")
    if any(row["outcome"] == "lost_exact" for row in regression):
        errors.append("regression sample has an exact loss")
    if any(row["before_status"] != "exact_ok" for row in regression):
        errors.append("regression sample contains a part that was not exact before")
    if any(row["after_status"] != "exact_ok" for row in regression):
        errors.append("regression sample contains a part that is not exact after")
    if any(
        row["outcome"] == "lost_exact"
        for row in rows
        if row["population"] == "cohort_no_closed_shell"
    ):
        errors.append("cohort sample lost an exact part")
    return errors


def _outcome(before: str, after: str) -> str:
    if before == "exact_ok" and after == "exact_ok":
        return "retained_exact"
    if before != "exact_ok" and after == "exact_ok":
        return "gained_exact"
    if before == "exact_ok" and after != "exact_ok":
        return "lost_exact"
    return "still_failing"


def _summary_from_parts(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    summary: list[dict[str, str]] = []
    for population in POPULATIONS:
        selected = [row for row in rows if row["population"] == population]
        summary.append(
            {
                "population": population,
                "sample_size": str(len(selected)),
                "before_exact": str(
                    sum(row["before_status"] == "exact_ok" for row in selected)
                ),
                "after_exact": str(
                    sum(row["after_status"] == "exact_ok" for row in selected)
                ),
                "gained_exact": str(
                    sum(row["outcome"] == "gained_exact" for row in selected)
                ),
                "retained_exact": str(
                    sum(row["outcome"] == "retained_exact" for row in selected)
                ),
                "lost_exact": str(
                    sum(row["outcome"] == "lost_exact" for row in selected)
                ),
                "still_failing": str(
                    sum(row["outcome"] == "still_failing" for row in selected)
                ),
            }
        )
    return summary


def check_summary(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> list[str]:
    errors: list[str] = []
    expected = _summary_from_parts(parts)
    if len(summary) != len(expected):
        return [
            f"summary has {len(summary)} rows, expected {len(expected)}"
        ]
    for index, (actual, wanted) in enumerate(zip(summary, expected), 1):
        if actual != wanted:
            errors.append(
                f"summary row {index} differs: actual={actual} expected={wanted}"
            )
    return errors


def check_causes(
    parts: list[dict[str, str]], causes: list[dict[str, str]]
) -> list[str]:
    errors: list[str] = []
    expected: list[dict[str, str]] = []
    for population in POPULATIONS:
        for phase in ("before", "after"):
            counts: dict[tuple[str, str], int] = {}
            for row in parts:
                if row["population"] != population:
                    continue
                key = (row[f"{phase}_status"], row[f"{phase}_primary_cause"])
                counts[key] = counts.get(key, 0) + 1
            for (status, cause), count in sorted(counts.items()):
                expected.append(
                    {
                        "population": population,
                        "phase": phase,
                        "status": status,
                        "primary_cause": cause,
                        "count": str(count),
                    }
                )
    if causes != expected:
        errors.append(
            f"causes CSV differs from the per-part rows ({len(causes)} vs "
            f"{len(expected)} rows)"
        )
    for index, row in enumerate(causes, 2):
        if not _finite_positive(row["count"]):
            errors.append(f"causes:{index}: non-positive count")
        if row["phase"] not in {"before", "after"}:
            errors.append(f"causes:{index}: bad phase {row['phase']!r}")
        if row["population"] not in POPULATIONS:
            errors.append(f"causes:{index}: bad population {row['population']!r}")
    return errors


def check_family(directory: Path = DEFAULT_DIR) -> list[str]:
    parts = _read_csv(directory / PARTS_NAME, PART_COLUMNS)
    summary = _read_csv(directory / SUMMARY_NAME, SUMMARY_COLUMNS)
    causes = _read_csv(directory / CAUSES_NAME, CAUSE_COLUMNS)
    return (
        check_parts(parts)
        + check_summary(parts, summary)
        + check_causes(parts, causes)
    )


def _selftest() -> int:
    base = {
        "rel_path": "corpus/dev/part.CATPart",
        "before_primary_cause": "no-closed-shell",
        "before_refusal": "no-closed-shell",
        "after_primary_cause": "exact_ok",
        "after_refusal": "",
        "before_rule1_ok": "",
        "before_rule2_ok": "",
        "before_rule3_ok": "",
        "after_rule1_ok": "yes",
        "after_rule2_ok": "yes",
        "after_rule3_ok": "yes",
        "after_n_solids": "1",
        "after_rel_volume_err": "1e-09",
        "after_max_vertex_dist_mm": "1e-09",
        "after_volume_tol_rel": "1e-06",
        "rescue_no_closed_shell": "yes",
        "rescue_planar_caps": "1",
        "rescue_vertex_count": "8",
        "rescue_triangle_count": "12",
        "rescue_group_count": "6",
        "rescue_closure_steps": "planar-cap",
        "rescue_initial_detail": "component 0: open",
    }
    cohort = [
        {
            **base,
            "population": "cohort_no_closed_shell",
            "sha256": f"c{index:02d}",
            "before_status": "emitter_refused",
            "after_status": "exact_ok",
            "outcome": "gained_exact",
        }
        for index in range(MIN_COHORT)
    ]
    regression = [
        {
            **base,
            "population": "regression_exact_ok",
            "sha256": f"r{index:03d}",
            "before_status": "exact_ok",
            "after_status": "exact_ok",
            "before_primary_cause": "exact_ok",
            "before_refusal": "",
            "before_rule1_ok": "yes",
            "before_rule2_ok": "yes",
            "before_rule3_ok": "yes",
            "outcome": "retained_exact",
            "rescue_no_closed_shell": "",
            "rescue_planar_caps": "",
            "rescue_vertex_count": "",
            "rescue_triangle_count": "",
            "rescue_group_count": "",
            "rescue_closure_steps": "",
            "rescue_initial_detail": "",
        }
        for index in range(MIN_REGRESSION)
    ]
    rows = cohort + regression
    if check_parts(rows):
        print("selftest failed: valid family rejected", check_parts(rows))
        return 1
    if check_summary(rows, _summary_from_parts(rows)):
        print("selftest failed: valid summary rejected")
        return 1
    causes = []
    for population in POPULATIONS:
        for phase in ("before", "after"):
            counts = {}
            for row in rows:
                if row["population"] != population:
                    continue
                key = (row[f"{phase}_status"], row[f"{phase}_primary_cause"])
                counts[key] = counts.get(key, 0) + 1
            for (status, cause), count in sorted(counts.items()):
                causes.append(
                    {
                        "population": population,
                        "phase": phase,
                        "status": status,
                        "primary_cause": cause,
                        "count": str(count),
                    }
                )
    if check_causes(rows, causes):
        print("selftest failed: valid causes rejected")
        return 1
    broken = [dict(row) for row in rows]
    broken[0]["rescue_planar_caps"] = "0"
    if not check_parts(broken):
        print("selftest failed: gain without a cap accepted")
        return 1
    broken = [dict(row) for row in rows]
    broken[-1]["outcome"] = "lost_exact"
    if not check_parts(broken):
        print("selftest failed: regression loss accepted")
        return 1
    broken_summary = _summary_from_parts(rows)
    broken_summary[0]["gained_exact"] = "0"
    if not check_summary(rows, broken_summary):
        print("selftest failed: summary arithmetic drift accepted")
        return 1
    with tempfile.TemporaryDirectory(prefix="dyn126-csv-selftest-") as directory:
        path = Path(directory)
        try:
            _read_csv(path / "missing.csv", PART_COLUMNS)
        except FileNotFoundError:
            pass
    print("selftest ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    errors = check_family(args.dir)
    if errors:
        for error in errors:
            print(f"ERROR {error}")
        return 1
    if args.summary:
        for row in _read_csv(args.dir / SUMMARY_NAME, SUMMARY_COLUMNS):
            print(
                f"{row['population']}: sample={row['sample_size']} "
                f"before={row['before_exact']} after={row['after_exact']} "
                f"gained={row['gained_exact']} retained={row['retained_exact']} "
                f"lost={row['lost_exact']} still_failing={row['still_failing']}"
            )
    print("dyn-126 CSV family ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
