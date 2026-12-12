#!/usr/bin/env python3
"""Independent recount audit of the dyn-127 exact-unfitted-faces measurement.

Every class, movement and coverage cell of the committed dyn-127 CSVs is
recomputed from the per-row files themselves (census, cohort and regression
results), without reusing the committed aggregates as input, and compared
against the figures claimed by the 2026-12-11 dyn-127 note and by
``dyn-127-run-summary.csv``. Read-only: no dyn-127 artifact is modified.
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

CENSUS = DATA / "dyn-127-unfitted-face-census.csv"
COHORT = DATA / "dyn-127-cohort-results.csv"
REGRESSION = DATA / "dyn-127-regression-results.csv"
RUN_SUMMARY = DATA / "dyn-127-run-summary.csv"
DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"

TARGET_CLASSES = ("far-above-tolerance", "near-miss", "probe-gate-exceeded")


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def groups_by_part(census: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in census:
        grouped[row["part_id"]].append(row)
    return grouped


def carriers(grouped: dict[str, list[dict[str, str]]], cls: str) -> int:
    return sum(1 for rows in grouped.values() if any(r["cls"] == cls for r in rows))


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        match = str(expected) == str(observed)
        self.checks.append(
            {
                "check_id": "C%03d" % self.n,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if match else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] != "MATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
            )
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--census", type=Path, default=CENSUS)
    parser.add_argument("--cohort", type=Path, default=COHORT)
    parser.add_argument("--regression", type=Path, default=REGRESSION)
    parser.add_argument("--run-summary", type=Path, default=RUN_SUMMARY)
    parser.add_argument("--dyn125-parts", type=Path, default=DYN125_PARTS)
    parser.add_argument("--out", type=Path, default=DATA / "dyn-163-dyn127-recount-checks.csv")
    args = parser.parse_args()

    audit = Audit()

    _h, census = read_csv(args.census)
    _h, cohort = read_csv(args.cohort)
    _h, regression = read_csv(args.regression)
    _h, run_summary = read_csv(args.run_summary)
    _h, dyn125 = read_csv(args.dyn125_parts)
    grouped = groups_by_part(census)

    # --- population -------------------------------------------------------
    audit.add("population", "census group rows", 2450, len(census))
    audit.add("population", "census unique part ids", 99, len(grouped))
    audit.add("population", "cohort rows", 99, len(cohort))
    audit.add("population", "cohort unique part ids", 99, len({r["part_id"] for r in cohort}))
    audit.add("population", "regression rows", 160, len(regression))
    audit.add("population", "regression unique part ids", 160, len({r["part_id"] for r in regression}))
    audit.add(
        "population",
        "census part set equals cohort part set",
        True,
        set(grouped) == {r["part_id"] for r in cohort},
    )
    audit.add(
        "population",
        "sum of cohort n_unfitted_groups equals census rows",
        2450,
        sum(int(r["n_unfitted_groups"]) for r in cohort),
    )
    audit.add(
        "population",
        "sum of cohort n_unfitted_in_solids equals census in-solid rows",
        1516,
        sum(int(r["n_unfitted_in_solids"]) for r in cohort),
    )
    audit.add(
        "population",
        "census in-solid rows",
        1516,
        sum(1 for r in census if r["in_solid"] == "1"),
    )
    join_group_mismatches = sum(
        1 for r in cohort if len(grouped[r["part_id"]]) != int(r["n_unfitted_groups"])
    )
    join_solid_mismatches = sum(
        1
        for r in cohort
        if sum(1 for g in grouped[r["part_id"]] if g["in_solid"] == "1")
        != int(r["n_unfitted_in_solids"])
    )
    audit.add("population", "per-part census group count join mismatches", 0, join_group_mismatches)
    audit.add("population", "per-part census in-solid count join mismatches", 0, join_solid_mismatches)

    # --- census classes (the headline sums) --------------------------------
    class_counts = Counter(r["cls"] for r in census)
    for cls, expected in (
        ("far-above-tolerance", 1882),
        ("near-miss", 380),
        ("search-miss", 132),
        ("probe-gate-exceeded", 52),
        ("bspline-control-cap", 4),
        ("disjoint-components", 0),
    ):
        audit.add("class_count", "groups classed " + cls, expected, class_counts.get(cls, 0))
    audit.add("class_count", "class counts sum to group rows", 2450, sum(class_counts.values()))
    for cls, expected in (
        ("far-above-tolerance", "76.8163"),
        ("near-miss", "15.5102"),
        ("search-miss", "5.3878"),
        ("probe-gate-exceeded", "2.1224"),
        ("bspline-control-cap", "0.1633"),
        ("disjoint-components", "0.0000"),
    ):
        audit.add(
            "class_share",
            "note share of groups " + cls + " (%)",
            expected,
            "%0.4f" % (class_counts.get(cls, 0) / len(census) * 100.0),
        )
    audit.add(
        "class_share",
        "note share of groups inside a closed solid (%)",
        "61.9",
        "%0.1f" % (sum(1 for r in census if r["in_solid"] == "1") / len(census) * 100.0),
    )

    # --- per-part class carriers (run-summary rows) -----------------------
    for cls, expected in (
        ("search-miss", 24),
        ("bspline-control-cap", 2),
        ("disjoint-components", 0),
        ("near-miss", 41),
        ("far-above-tolerance", 82),
        ("probe-gate-exceeded", 14),
    ):
        audit.add("class_carriers", "parts carrying >= 1 group of " + cls, expected, carriers(grouped, cls))
    for column, cls in (
        ("n_class_search_miss", "search-miss"),
        ("n_class_bspline_control_cap", "bspline-control-cap"),
        ("n_class_disjoint_components", "disjoint-components"),
        ("n_class_near_miss", "near-miss"),
        ("n_class_far_above_tolerance", "far-above-tolerance"),
        ("n_class_probe_gate_exceeded", "probe-gate-exceeded"),
    ):
        audit.add(
            "class_carriers",
            "cohort %s per-part sum equals census class count" % column,
            class_counts.get(cls, 0),
            sum(int(r[column]) for r in cohort),
        )

    # --- best family (note §3 probe landscape) ----------------------------
    family_counts = Counter(r["best_family"] for r in census)
    for family, expected in (
        ("cylinder", 836),
        ("torus", 545),
        ("cone", 537),
        ("bspline", 355),
        ("revolution", 81),
        ("sphere", 44),
        ("plane", 0),
    ):
        audit.add("best_family", "note best-family count " + family, expected, family_counts.get(family, 0))
    audit.add(
        "best_family",
        "rows with no best family (probe-gate lower bound, not listed in note)",
        52,
        family_counts.get("", 0),
    )
    audit.add(
        "best_family",
        "listed families + no-family rows == group rows",
        2450,
        sum(family_counts.get(f, 0) for f in ("cylinder", "torus", "cone", "bspline", "revolution", "sphere", "plane"))
        + family_counts.get("", 0),
    )

    # --- far rows and the extended net ------------------------------------
    far_rows = [r for r in census if r["cls"] == "far-above-tolerance"]
    audit.add(
        "far_ext_net",
        "far rows whose ext_bspline_max_mm is empty or above 1e-3 mm",
        len(far_rows),
        sum(1 for r in far_rows if r["ext_bspline_max_mm"] == "" or float(r["ext_bspline_max_mm"]) > 1e-3),
    )

    # --- in-solid near misses and tiny groups (note §5) -------------------
    solid = [r for r in census if r["in_solid"] == "1"]
    solid_near = [r for r in solid if r["cls"] == "near-miss"]
    audit.add("in_solid", "in-solid near-miss groups", 277, len(solid_near))
    audit.add(
        "in_solid",
        "parts with an in-solid near-miss group",
        39,
        len({r["part_id"] for r in solid_near}),
    )
    tiny = [r for r in solid if r["n_points"] and int(r["n_points"]) <= 11]
    audit.add("in_solid", "in-solid groups with <= 11 unique vertices", 884, len(tiny))
    audit.add("in_solid", "min unique vertices of those groups", 4, min(int(r["n_points"]) for r in tiny))
    audit.add("in_solid", "max unique vertices of those groups", 11, max(int(r["n_points"]) for r in tiny))
    audit.add(
        "in_solid",
        "median bbox diagonal of those groups (mm)",
        5.388,
        round(statistics.median(float(r["bbox_diag_mm"]) for r in tiny), 3),
    )

    # --- cohort movement --------------------------------------------------
    cohort_status = Counter(r["dyn127_status"] for r in cohort)
    cohort_movement = Counter(r["movement"] for r in cohort)
    cohort_refusal = Counter(r["refusal"] for r in cohort)
    audit.add(
        "cohort",
        "dyn125 status emitter_refused",
        99,
        sum(1 for r in cohort if r["dyn125_status"] == "emitter_refused"),
    )
    audit.add(
        "cohort",
        "dyn125 cause unfitted-faces",
        99,
        sum(1 for r in cohort if r["dyn125_cause"] == "unfitted-faces"),
    )
    audit.add("cohort", "dyn127 status emitter_refused", 99, cohort_status.get("emitter_refused", 0))
    audit.add("cohort", "movement still_refused", 99, cohort_movement.get("still_refused", 0))
    audit.add("cohort", "gained exact_ok", 0, cohort_status.get("exact_ok", 0))
    audit.add("cohort", "fit_complete", 4, sum(1 for r in cohort if r["fit_complete"] == "1"))
    audit.add("cohort", "refusal unfitted-faces", 95, cohort_refusal.get("unfitted-faces", 0))
    audit.add("cohort", "refusal edge-spline-exceeded", 3, cohort_refusal.get("edge-spline-exceeded", 0))
    audit.add(
        "cohort",
        "refusal corner-refit-residual-exceeded",
        1,
        cohort_refusal.get("corner-refit-residual-exceeded", 0),
    )
    audit.add(
        "cohort",
        "parts with >= 1 in-solid unfitted group",
        98,
        sum(1 for r in cohort if int(r["n_unfitted_in_solids"]) > 0),
    )
    fit_fixable = {
        part
        for part, rows in grouped.items()
        if any(r["in_solid"] == "1" for r in rows)
        and all(
            r["cls"] in ("search-miss", "bspline-control-cap", "disjoint-components")
            for r in rows
            if r["in_solid"] == "1"
        )
    }
    fit_complete = {r["part_id"] for r in cohort if r["fit_complete"] == "1"}
    audit.add("cohort", "fit-fixable parts (every in-solid group search-miss/bspline)", 4, len(fit_fixable))
    audit.add("cohort", "fit_complete part set equals fit-fixable part set", True, fit_complete == fit_fixable)
    audit.add(
        "cohort",
        "parts carrying an in-solid far/near/probe-gate group (note §3: 94)",
        94,
        sum(
            1
            for rows in grouped.values()
            if any(r["in_solid"] == "1" and r["cls"] in TARGET_CLASSES for r in rows)
        ),
    )
    audit.add(
        "note_prose",
        "note §6: the other 95 cohort parts carry an in-solid far/near/probe group",
        95,
        sum(
            1
            for rows in grouped.values()
            if any(r["in_solid"] == "1" and r["cls"] in TARGET_CLASSES for r in rows)
        ),
    )
    no_solid = [r for r in cohort if r["n_solids"] == "0"]
    audit.add("cohort", "cohort parts with no closed solid", 1, len(no_solid))
    audit.add(
        "cohort",
        "no-solid part f4a5df2a has 862 groups",
        862,
        int(no_solid[0]["n_unfitted_groups"]) if no_solid else 0,
    )

    # --- regression sample ------------------------------------------------
    reg_status = Counter(r["dyn127_status"] for r in regression)
    reg_movement = Counter(r["movement"] for r in regression)
    audit.add(
        "regression",
        "dyn125 status exact_ok",
        160,
        sum(1 for r in regression if r["dyn125_status"] == "exact_ok"),
    )
    audit.add("regression", "dyn127 status exact_ok", 160, reg_status.get("exact_ok", 0))
    audit.add("regression", "movement retained", 160, reg_movement.get("retained", 0))
    audit.add(
        "regression",
        "movement lost (dyn125 exact, dyn127 not exact)",
        0,
        sum(1 for r in regression if r["dyn125_status"] == "exact_ok" and r["dyn127_status"] != "exact_ok"),
    )
    audit.add("regression", "fit_complete", 160, sum(1 for r in regression if r["fit_complete"] == "1"))
    audit.add(
        "regression",
        "rows declaring n_other_surfaces == 0",
        160,
        sum(1 for r in regression if r["n_other_surfaces"] == "0"),
    )
    exact125 = {r["sha256"] for r in dyn125 if r["status"] == "exact_ok"}
    reg_ids = {r["part_id"] for r in regression}
    audit.add("cross_table", "dyn-125 exact_ok population", 530, len(exact125))
    audit.add("cross_table", "regression ids missing from the dyn-125 exact_ok set", 0, len(reg_ids - exact125))
    audit.add(
        "cross_table",
        "dyn-125 exact_ok rows declaring a non-zero other surface",
        0,
        sum(1 for r in dyn125 if r["status"] == "exact_ok" and r["n_other_surfaces"] not in ("0", "")),
    )

    # --- run-summary rows, recomputed from the three per-row files --------
    solid_parts = {r["part_id"] for r in cohort if int(r["n_unfitted_in_solids"]) > 0}
    recomputed = {
        "cohort_sample_parts": len(cohort),
        "cohort_requested": len(cohort),
        "cohort_gained_exact": sum(1 for r in cohort if r["dyn127_status"] == "exact_ok"),
        "cohort_still_refused": sum(1 for r in cohort if r["dyn127_status"] != "exact_ok"),
        "cohort_missing": sum(1 for r in cohort if not r["dyn127_status"]),
        "cohort_in_solid_groups_parts": len(solid_parts),
        "cohort_in_solid_groups_gained": sum(
            1 for r in cohort if r["part_id"] in solid_parts and r["dyn127_status"] == "exact_ok"
        ),
        "cohort_fit_complete": sum(1 for r in cohort if r["fit_complete"] == "1"),
        "regression_sample_parts": len(regression),
        "regression_requested": len(regression),
        "regression_retained": sum(1 for r in regression if r["dyn127_status"] == "exact_ok"),
        "regression_lost": sum(
            1 for r in regression if r["dyn125_status"] == "exact_ok" and r["dyn127_status"] != "exact_ok"
        ),
        "regression_missing": sum(1 for r in regression if not r["dyn127_status"]),
        "dyn125_exact_ok_population": len(exact125),
        "cohort_n_class_search_miss": carriers(grouped, "search-miss"),
        "cohort_n_class_bspline_control_cap": carriers(grouped, "bspline-control-cap"),
        "cohort_n_class_disjoint_components": carriers(grouped, "disjoint-components"),
        "cohort_n_class_near_miss": carriers(grouped, "near-miss"),
        "cohort_n_class_far_above_tolerance": carriers(grouped, "far-above-tolerance"),
        "cohort_n_class_probe_gate_exceeded": carriers(grouped, "probe-gate-exceeded"),
    }
    summary = {r["metric"]: r["value"] for r in run_summary}
    audit.add("run_summary", "run-summary rows", 20, len(run_summary))
    audit.add("run_summary", "run-summary metrics are unique", True, len(summary) == len(run_summary))
    audit.add("run_summary", "run-summary metric set matches the recount", True, set(summary) == set(recomputed))
    for metric, value in recomputed.items():
        audit.add("run_summary", "run-summary " + metric, value, summary.get(metric, "<missing>"))
    audit.add(
        "run_summary",
        "run-summary cohort gained + still refused == sample",
        len(cohort),
        int(summary.get("cohort_gained_exact", 0)) + int(summary.get("cohort_still_refused", 0)),
    )
    audit.add(
        "run_summary",
        "run-summary regression retained + lost == sample",
        len(regression),
        int(summary.get("regression_retained", 0)) + int(summary.get("regression_lost", 0)),
    )

    audit.write(args.out)

    print(
        "dyn-127 recount audit: %d census rows, %d cohort rows, %d regression rows, "
        "%d checks, %d mismatches"
        % (len(census), len(cohort), len(regression), len(audit.checks), len(audit.failures))
    )
    print("output: %s" % args.out)
    if audit.failures:
        print("MISMATCHES:")
        for c in audit.failures:
            print(
                "  %s %s: %s expected=%s observed=%s"
                % (c["check_id"], c["category"], c["description"], c["expected"], c["observed"])
            )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
