#!/usr/bin/env python3
"""dyn-341: fresh recount of dyn-328 from per-part before/after CSVs.

Each part in dyn-126, dyn-128 phase 2, dyn-131 phase 2 and dyn-134
phase 2 is reclassified from its own before/after status columns
(gained, lost, retained, or neither) and, for the anchored view,
from its status in dyn-125-dev-parts.csv.  Ticket summary CSVs and
the figures dyn-328 published are only the expected side of checks;
they never build a set.  Per-part flag columns are compared against
the reclassified sets, never trusted as the derivation.

This is a CSV-only recount: no corpus run, no payload, STEP or JSONL
read, no held-out v2 access, and no rerun percentage is claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUTPUT = DATA / "dyn-341-dyn328-recount-checks.csv"
COLUMNS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
OK = "exact_ok"
ORDER = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")

# Figures dyn-328 published; expected side of the join checks only.
PUBLISHED_BASELINE = 530
PUBLISHED_TOTAL_PARTS = 1381
PUBLISHED_CAUSAL = {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2}
PUBLISHED_ANCHORED = {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2}
PUBLISHED_RETAINED_ONLY = {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0}
PUBLISHED_POPULATIONS = {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298}
PUBLISHED_LOW_END = 563
PUBLISHED_HIGH_END = 579
PUBLISHED_REMAINDER = {"dyn126": 211, "dyn134p2": 199}


@dataclass(frozen=True)
class Spec:
    ticket: str
    cohort_file: str
    summary_file: str
    id_column: str
    before_column: str
    after_column: str
    population_value: str | None


SPECS = {
    "dyn126": Spec("dyn126", "dyn-126-sample-parts.csv", "dyn-126-summary.csv", "sha256", "before_status", "after_status", "cohort_no_closed_shell"),
    "dyn128p2": Spec("dyn128p2", "dyn-128-phase2-cohort.csv", "dyn-128-phase2-summary.csv", "sha256", "same_base_before_status", "after_status", None),
    "dyn131p2": Spec("dyn131p2", "dyn-131-phase2-parts.csv", "dyn-131-phase2-summary.csv", "sha256", "same_base_before_status", "after_status", None),
    "dyn134p2": Spec("dyn134p2", "dyn-134-phase2-cohort.csv", "dyn-134-phase2-summary.csv", "part_id", "before_status", "after_status", None),
}


def load_rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in load_rows(name)}


def classify(before: str, after: str) -> str:
    if before != OK and after == OK:
        return "gained"
    if before == OK and after != OK:
        return "lost"
    if before == OK and after == OK:
        return "retained"
    return "neither"


def members(rows: list[dict[str, str]], spec: Spec, kind: str) -> set[str]:
    found: set[str] = set()
    for row in rows:
        if classify(row[spec.before_column], row[spec.after_column]) == kind:
            found.add(row[spec.id_column])
    return found


def flag_members(ticket: str, rows: list[dict[str, str]], spec: Spec) -> set[str]:
    if ticket == "dyn126":
        return {row[spec.id_column] for row in rows if row["outcome"] == "gained_exact"}
    if ticket == "dyn134p2":
        return {row[spec.id_column] for row in rows if row["movement"] == "gained"}
    return {row[spec.id_column] for row in rows if row["gained_vs_same_base"] == "1"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="compare --out instead of writing")
    args = parser.parse_args()

    checks: list[dict[str, str]] = []

    def expect(category: str, source: str, description: str, expected: object, seen: object) -> None:
        checks.append({
            "check_id": f"C{len(checks) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(seen),
            "result": "MATCH" if str(expected) == str(seen) else "MISMATCH",
        })

    # Baseline derived solely from the dyn-125 parts file.
    anchor_rows = load_rows("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    summary125 = {row["row"]: row for row in load_rows("dyn-125-dev-summary.csv")}["all_dev_parts"]
    baseline_src = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    baseline_exact = sum(row["status"] == OK for row in anchor_rows)
    expect("baseline", baseline_src, "denominator (summary)", summary125["denominator"], len(anchor_rows))
    expect("baseline", baseline_src, "exact_ok count from status column (summary)", summary125["exact_ok"], baseline_exact)
    expect("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor_rows), len(anchor_status))
    expect("baseline_join_dyn328", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-328 claimed)", PUBLISHED_BASELINE, baseline_exact)
    expect("baseline_join_dyn328", "dyn-125-dev-parts.csv", "total parts (dyn-328 claimed)", PUBLISHED_TOTAL_PARTS, len(anchor_rows))

    populations: dict[str, int] = {}
    for cause, claimed in PUBLISHED_POPULATIONS.items():
        populations[cause] = sum(row["status"] == "emitter_refused" and row["primary_cause"] == cause for row in anchor_rows)
        expect("dyn125_population_join_dyn328", "dyn-125-dev-parts.csv", f"dyn-125 emitter_refused population {cause} (dyn-328 claimed)", claimed, populations[cause])

    # Summary expectations per ticket, read once only as the expected side.
    rows126_by_pop = {row["population"]: row for row in load_rows("dyn-126-summary.csv")}
    metrics = {t: metric_map(SPECS[t].summary_file) for t in ORDER if t != "dyn126"}
    summary_expectation = {
        "dyn126": (rows126_by_pop["cohort_no_closed_shell"]["sample_size"], rows126_by_pop["cohort_no_closed_shell"]["before_exact"], rows126_by_pop["cohort_no_closed_shell"]["after_exact"], rows126_by_pop["cohort_no_closed_shell"]["gained_exact"], rows126_by_pop["cohort_no_closed_shell"]["lost_exact"]),
        "dyn128p2": (metrics["dyn128p2"]["cohort_parts"], metrics["dyn128p2"]["same_base_before_exact_ok"], metrics["dyn128p2"]["after_exact_ok"], metrics["dyn128p2"]["gained_vs_same_base"], metrics["dyn128p2"]["lost_vs_same_base"]),
        "dyn131p2": (metrics["dyn131p2"]["target_parts"], metrics["dyn131p2"]["same_base_before_exact_ok"], metrics["dyn131p2"]["after_exact_ok"], metrics["dyn131p2"]["gained_vs_same_base"], metrics["dyn131p2"]["lost_vs_same_base"]),
        "dyn134p2": (metrics["dyn134p2"]["cohort_sample_parts"], metrics["dyn134p2"]["cohort_before_exact"], metrics["dyn134p2"]["cohort_after_exact"], metrics["dyn134p2"]["cohort_gained_exact"], metrics["dyn134p2"]["cohort_lost_exact"]),
    }

    cohort_rows: dict[str, list[dict[str, str]]] = {}
    gained: dict[str, set[str]] = {}
    anchored: dict[str, set[str]] = {}
    cohort_ids: dict[str, set[str]] = {}

    for ticket in ORDER:
        spec = SPECS[ticket]
        rows = load_rows(spec.cohort_file)
        if spec.population_value is not None:
            rows = [row for row in rows if row["population"] == spec.population_value]
        cohort_rows[ticket] = rows
        before_set = {row[spec.id_column] for row in rows if row[spec.before_column] == OK}
        after_set = {row[spec.id_column] for row in rows if row[spec.after_column] == OK}
        gained_set = members(rows, spec, "gained")
        lost_set = members(rows, spec, "lost")
        anchored_set = {pid for pid in after_set if anchor_status[pid] != OK}
        gained[ticket] = gained_set
        anchored[ticket] = anchored_set
        cohort_ids[ticket] = {row[spec.id_column] for row in rows}
        source = f"{spec.summary_file};{spec.cohort_file}"
        measured, before_n, after_n, gained_n, lost_n = summary_expectation[ticket]
        expect(f"{ticket}_summary_join", source, "measured rows (summary)", measured, len(rows))
        expect(f"{ticket}_summary_join", source, "before exact_ok from status columns (summary)", before_n, len(before_set))
        expect(f"{ticket}_summary_join", source, "after exact_ok from status columns (summary)", after_n, len(after_set))
        expect(f"{ticket}_summary_join", source, "causal gained set size (summary)", gained_n, len(gained_set))
        expect(f"{ticket}_summary_join", source, "causal lost set size (summary)", lost_n, len(lost_set))
        flag_name = "outcome=gained_exact flag" if ticket == "dyn126" else ("movement=gained flag" if ticket == "dyn134p2" else "gained_vs_same_base flag")
        expect(f"{ticket}_flag_join", source, f"causal gained set equals {flag_name} set (symmetric difference)", 0, len(gained_set ^ flag_members(ticket, rows, spec)))
        expect(f"{ticket}_join_dyn328", source, "causal gained (dyn-328 claimed)", PUBLISHED_CAUSAL[ticket], len(gained_set))
        expect(f"{ticket}_join_dyn328", source, "anchored gained (dyn-328 claimed)", PUBLISHED_ANCHORED[ticket], len(anchored_set))
        expect(f"{ticket}_join_dyn328", source, "anchored minus causal (intervening retained, dyn-328 claimed)", PUBLISHED_RETAINED_ONLY[ticket], len(anchored_set) - len(gained_set))
        expect(f"{ticket}_anchor", "dyn-125-dev-parts.csv", "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, sum(anchor_status[pid] == OK for pid in gained_set))
        expect(f"{ticket}_anchor", source, "cohort ids absent from dyn-125 parts file (must be 0)", 0, sum(row[spec.id_column] not in anchor_status for row in rows))

    # dyn-126: retained, still failing, anchor cause, regression, remainder.
    spec126 = SPECS["dyn126"]
    rows126 = cohort_rows["dyn126"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    cohort126 = rows126_by_pop["cohort_no_closed_shell"]
    reg126_summary = rows126_by_pop["regression_exact_ok"]
    expect("dyn126_summary_join", src126, "retained exact from status columns (summary)", cohort126["retained_exact"], len(members(rows126, spec126, "retained")))
    expect("dyn126_summary_join", src126, "still failing from after_status (summary)", cohort126["still_failing"], sum(row["after_status"] != OK for row in rows126))
    expect("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv", "cohort anchor primary_cause mismatches (must be 0)", 0, sum(anchor_cause[row["sha256"]] != "no-closed-shell" for row in rows126))
    reg126 = [row for row in load_rows("dyn-126-sample-parts.csv") if row["population"] == "regression_exact_ok"]
    lost126 = members(reg126, spec126, "lost")
    expect("dyn126_regression", src126, "regression measured rows (summary)", reg126_summary["sample_size"], len(reg126))
    expect("dyn126_regression", src126, "regression lost set size (summary)", reg126_summary["lost_exact"], len(lost126))
    expect("dyn126_regression_join_dyn328", "dyn-126-sample-parts.csv", "regression lost (dyn-328 claimed)", 0, len(lost126))
    expect("dyn126_remainder_join_dyn328", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv", "unmeasured remainder of no-closed-shell population (dyn-328 claimed)", PUBLISHED_REMAINDER["dyn126"], populations["no-closed-shell"] - len(rows126))

    # dyn-128p2: D1/D2 arms, anchored flag, anchor count, regression.
    rows128 = cohort_rows["dyn128p2"]
    m128 = metrics["dyn128p2"]
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    expect("dyn128p2_summary_join", src128, "anchored gained set size (summary)", m128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    expect("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn128p2"] ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    expect("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", m128["dyn125_before_exact_ok"], sum(anchor_status[row["sha256"]] == OK for row in rows128))
    expect("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows128))
    expect("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", m128["d1_only_exact_ok"], sum(row["d1_only_status"] == OK for row in rows128))
    expect("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", m128["gained_d1_vs_same_base"], sum(row["same_base_before_status"] != OK and row["d1_only_status"] == OK for row in rows128))
    expect("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", m128["gained_d2_over_d1"], sum(row["d1_only_status"] != OK and row["after_status"] == OK for row in rows128))
    expect("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", m128["lost_d1_vs_same_base"], sum(row["same_base_before_status"] == OK and row["d1_only_status"] != OK for row in rows128))
    expect("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", m128["lost_d2_over_d1"], sum(row["d1_only_status"] == OK and row["after_status"] != OK for row in rows128))
    reg128 = load_rows("dyn-128-phase2-regression.csv")
    src128r = "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv"
    expect("dyn128p2_regression", src128r, "regression measured rows (summary)", m128["regression_sample_parts"], len(reg128))
    expect("dyn128p2_regression", src128r, "regression lost from after_status (summary)", m128["regression_lost"], sum(row["after_status"] != OK for row in reg128))
    expect("dyn128p2_regression", src128r, "regression retained flag count (summary)", m128["regression_retained"], sum(row["retained"] == "1" for row in reg128))
    expect("dyn128p2_regression", "dyn-128-phase2-regression.csv", "regression retained-flag mismatches vs after_status (must be 0)", 0, sum((row["retained"] == "1") != (row["after_status"] == OK) for row in reg128))

    # dyn-131p2: anchored flag, anchor status, subclusters, regression.
    rows131 = cohort_rows["dyn131p2"]
    m131 = metrics["dyn131p2"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    expect("dyn131p2_summary_join", src131, "anchored gained set size (summary)", m131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    expect("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn131p2"] ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    expect("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "targets whose anchor status is validation_failed (derived)", len(rows131), sum(anchor_status[row["sha256"]] == "validation_failed" for row in rows131))
    expect("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows131))
    expect("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", m131["target_kernel_invalid"], sum(row["subcluster"] == "rule3-valid-kernel-invalid" for row in rows131))
    expect("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", m131["target_open_shell"], sum(row["subcluster"] == "open-shell-3-free-edges" for row in rows131))
    expect("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", m131["gained_kernel_invalid"], sum(row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in gained["dyn131p2"] for row in rows131))
    expect("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", m131["gained_open_shell"], sum(row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in gained["dyn131p2"] for row in rows131))
    reg131 = load_rows("dyn-131-phase2-regression.csv")
    src131r = "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv"
    expect("dyn131p2_regression", src131r, "regression measured rows (summary)", m131["regression_sample_parts"], len(reg131))
    expect("dyn131p2_regression", src131r, "regression lost from after_status (summary)", m131["regression_lost"], sum(row["after_status"] != OK for row in reg131))
    expect("dyn131p2_regression", src131r, "regression retained flag count (summary)", m131["regression_retained"], sum(row["retained"] == "1" for row in reg131))
    expect("dyn131p2_regression", "dyn-131-phase2-regression.csv", "regression retained-flag mismatches vs after_status (must be 0)", 0, sum((row["retained"] == "1") != (row["after_status"] == OK) for row in reg131))

    # dyn-134p2: retained, still refused, fit details, anchor cause, regression.
    spec134 = SPECS["dyn134p2"]
    rows134 = cohort_rows["dyn134p2"]
    m134 = metrics["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    expect("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", m134["cohort_retained_exact"], len(members(rows134, spec134, "retained")))
    expect("dyn134p2_summary_join", src134, "still refused from after_status (summary)", m134["cohort_still_refused"], sum(row["after_status"] != OK for row in rows134))
    expect("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", m134["cohort_fit_complete"], sum(row["fit_complete"] == "1" for row in rows134))
    expect("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", m134["cohort_after_unfitted_faces"], sum(row["after_cause"] == "unfitted-faces" for row in rows134))
    expect("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", m134["cohort_after_timeouts"], sum(row["after_cause"].startswith("timeout") for row in rows134))
    expect("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_cause"] != anchor_cause[row["part_id"]] for row in rows134))
    expect("dyn134p2_anchor_join_dyn328", "dyn-134-phase2-cohort.csv", "cohort rows with before_cause edge-spline-exceeded (dyn-328 claimed)", 3, sum(row["before_cause"] == "edge-spline-exceeded" for row in rows134))
    expect("dyn134p2_anchor_join_dyn328", "dyn-134-phase2-cohort.csv", "causal gains with census_band no_closed_shell (dyn-328 claimed)", 1, sum(row["census_band"] == "no_closed_shell" for row in rows134 if row["part_id"] in gained["dyn134p2"]))
    reg134 = load_rows("dyn-134-phase2-regression.csv")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    expect("dyn134p2_regression", src134r, "regression measured rows (summary)", m134["regression_sample_parts"], len(reg134))
    expect("dyn134p2_regression", src134r, "regression lost set size (summary)", m134["regression_lost"], len(members(reg134, spec134, "lost")))
    expect("dyn134p2_regression", src134r, "regression before exact_ok (summary)", m134["regression_before_exact"], sum(row["before_status"] == OK for row in reg134))
    expect("dyn134p2_regression", src134r, "regression after exact_ok (summary)", m134["regression_after_exact"], sum(row["after_status"] == OK for row in reg134))
    expect("dyn134p2_regression", src134r, "regression retained set size (summary)", m134["regression_retained"], len(members(reg134, spec134, "retained")))
    expect("dyn134p2_remainder_join_dyn328", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "unmeasured remainder of unfitted-faces population (dyn-328 claimed)", PUBLISHED_REMAINDER["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    # Pairwise intersections of the rebuilt sets, then the two totals.
    overlap_src = "rebuilt per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for label, pools in (("causal", gained), ("anchored", anchored), ("cohort", cohort_ids)):
        for first, second in combinations(ORDER, 2):
            expect(f"overlap_{label}", overlap_src, f"{label} overlap {first} x {second} (dyn-328 claimed)", 0, len(pools[first] & pools[second]))

    causal_union: set[str] = set()
    anchored_union: set[str] = set()
    for ticket in ORDER:
        causal_union |= gained[ticket]
        anchored_union |= anchored[ticket]
    low = baseline_exact + len(causal_union)
    high = baseline_exact + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;rebuilt gain sets of the four tickets"
    expect("total_join_dyn328", total_src, "causal union size equals sum of causal gains", sum(len(gained[t]) for t in ORDER), len(causal_union))
    expect("total_join_dyn328", total_src, "anchored union size equals sum of anchored gains", sum(len(anchored[t]) for t in ORDER), len(anchored_union))
    expect("total_join_dyn328", total_src, "causal total baseline plus gains (dyn-328 claimed)", PUBLISHED_LOW_END, low)
    expect("total_join_dyn328", total_src, "anchored total baseline plus gains (dyn-328 claimed)", PUBLISHED_HIGH_END, high)
    expect("total_join_dyn328", total_src, "intervening between anchors (anchored minus causal, dyn-328 claimed)", 16, high - low)
    expect("total_join_dyn328", total_src, "reconciliation interval (dyn-328 claimed)", f"[{PUBLISHED_LOW_END}, {PUBLISHED_HIGH_END}]", f"[{low}, {high}]")
    expect("total", total_src, "causal gains already exact in anchor (must be 0)", 0, sum(anchor_status[pid] == OK for pid in causal_union))
    expect("total", total_src, "anchored gains already exact in anchor (must be 0)", 0, sum(anchor_status[pid] == OK for pid in anchored_union))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != checks:
            print(f"checks CSV differs from {args.out}; regenerate without --check", file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks)

    tally = Counter(row["result"] for row in checks)
    print(f"checks={len(checks)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(f"baseline {baseline_exact}/{len(anchor_rows)}; causal {[len(gained[t]) for t in ORDER]} sum {low}; anchored {[len(anchored[t]) for t in ORDER]} sum {high}; interval [{low}, {high}] (accounting spread, not a rerun)")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())