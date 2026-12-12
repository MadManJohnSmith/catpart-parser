#!/usr/bin/env python3
"""dyn-390: independent recount of dyn-370 from before/after transitions.

Every gain/loss/retained set below is rebuilt from the before/after
status columns of the committed per-part CSVs of dyn-125, dyn-126,
dyn-128 phase 2, dyn-131 phase 2 and dyn-134 phase 2, joined only
against those tickets' own summary CSVs.  Figures dyn-370 published
(124 checks, baseline 530/1381, causal 6/23/2/2, anchored 10/34/3/2,
interval [563, 579], zero overlaps in 18 pairs) appear solely as the
expected side of join checks; no dyn-370 aggregate enters a derivation
and no dyn-370/dyn-353 artefact is read at runtime.

CSV-only: no corpus run, no payload/STEP/JSONL read, no held-out v2,
and no rerun percentage is claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUTPUT = DATA / "dyn-390-dyn370-recount-checks.csv"
HEADER = ["check_id", "category", "source", "description", "expected", "observed", "result"]
OK = "exact_ok"
TICKETS = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")

CLAIMED_BASELINE = 530
CLAIMED_TOTAL = 1381
CLAIMED_CAUSAL = {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2}
CLAIMED_ANCHORED = {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2}
CLAIMED_RETAINED_ONLY = {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0}
CLAIMED_POPULATIONS = {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298}
CLAIMED_REMAINDER = {"dyn126": 211, "dyn134p2": 199}
CLAIMED_LOW, CLAIMED_HIGH = 563, 579

# ticket -> (per-part file, summary file, id column, before column,
#            after column, flag column, flag value, row filter)
SPECS = {
    "dyn126": (
        "dyn-126-sample-parts.csv", "dyn-126-summary.csv", "sha256",
        "before_status", "after_status", "outcome", "gained_exact",
        ("population", "cohort_no_closed_shell"),
    ),
    "dyn128p2": (
        "dyn-128-phase2-cohort.csv", "dyn-128-phase2-summary.csv", "sha256",
        "same_base_before_status", "after_status", "gained_vs_same_base", "1", None,
    ),
    "dyn131p2": (
        "dyn-131-phase2-parts.csv", "dyn-131-phase2-summary.csv", "sha256",
        "same_base_before_status", "after_status", "gained_vs_same_base", "1", None,
    ),
    "dyn134p2": (
        "dyn-134-phase2-cohort.csv", "dyn-134-phase2-summary.csv", "part_id",
        "before_status", "after_status", "movement", "gained", None,
    ),
}


def load(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in load(name)}


def exact_ids(rows: list[dict[str, str]], id_col: str, status_col: str) -> set[str]:
    return {row[id_col] for row in rows if row[status_col] == OK}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="compare --out instead of writing")
    args = parser.parse_args()

    checks: list[dict[str, str]] = []

    def check(category: str, source: str, description: str, expected: object, observed: object) -> None:
        checks.append({
            "check_id": f"C{len(checks) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    # Baseline anchor: dyn-125 per-part statuses and its own summary row.
    anchor_rows = load("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in anchor_status.items() if status == OK}
    summary125 = next(row for row in load("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts")
    base_src = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    check("baseline", base_src, "denominator (summary)", summary125["denominator"], len(anchor_rows))
    check("baseline", base_src, "exact_ok count from status column (summary)", summary125["exact_ok"], len(anchor_exact))
    check("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor_rows), len(anchor_status))
    check("baseline_join_dyn370", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-370 claimed)", CLAIMED_BASELINE, len(anchor_exact))
    check("baseline_join_dyn370", "dyn-125-dev-parts.csv", "total parts (dyn-370 claimed)", CLAIMED_TOTAL, len(anchor_rows))

    populations: dict[str, int] = {}
    for cause, claimed in CLAIMED_POPULATIONS.items():
        populations[cause] = sum(
            row["status"] == "emitter_refused" and row["primary_cause"] == cause
            for row in anchor_rows
        )
        check(
            "dyn125_population_join_dyn370", "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-370 claimed)",
            claimed, populations[cause],
        )

    # Per-ticket reclassification from before/after status columns only.
    summary126 = {row["population"]: row for row in load("dyn-126-summary.csv")}
    metrics = {ticket: metric_map(SPECS[ticket][1]) for ticket in TICKETS if ticket != "dyn126"}
    summary_row = {
        "dyn126": tuple(summary126["cohort_no_closed_shell"][key] for key in (
            "sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact")),
        "dyn128p2": tuple(metrics["dyn128p2"][key] for key in (
            "cohort_parts", "same_base_before_exact_ok", "after_exact_ok",
            "gained_vs_same_base", "lost_vs_same_base")),
        "dyn131p2": tuple(metrics["dyn131p2"][key] for key in (
            "target_parts", "same_base_before_exact_ok", "after_exact_ok",
            "gained_vs_same_base", "lost_vs_same_base")),
        "dyn134p2": tuple(metrics["dyn134p2"][key] for key in (
            "cohort_sample_parts", "cohort_before_exact", "cohort_after_exact",
            "cohort_gained_exact", "cohort_lost_exact")),
    }

    cohort_rows: dict[str, list[dict[str, str]]] = {}
    before_sets: dict[str, set[str]] = {}
    after_sets: dict[str, set[str]] = {}
    causal: dict[str, set[str]] = {}
    anchored: dict[str, set[str]] = {}
    cohort_ids: dict[str, set[str]] = {}

    for ticket in TICKETS:
        evidence, summary, id_col, before_col, after_col, flag_col, flag_val, row_filter = SPECS[ticket]
        rows = load(evidence)
        if row_filter is not None:
            rows = [row for row in rows if row[row_filter[0]] == row_filter[1]]
        cohort_rows[ticket] = rows
        before = exact_ids(rows, id_col, before_col)
        after = exact_ids(rows, id_col, after_col)
        before_sets[ticket] = before
        after_sets[ticket] = after
        causal[ticket] = after - before
        anchored[ticket] = after - anchor_exact
        cohort_ids[ticket] = {row[id_col] for row in rows}
        source = f"{summary};{evidence}"
        measured, before_n, after_n, gained_n, lost_n = summary_row[ticket]
        check(f"{ticket}_summary_join", source, "measured rows (summary)", measured, len(rows))
        check(f"{ticket}_summary_join", source, "before exact_ok from status columns (summary)", before_n, len(before))
        check(f"{ticket}_summary_join", source, "after exact_ok from status columns (summary)", after_n, len(after))
        check(f"{ticket}_summary_join", source, "causal gained set size (summary)", gained_n, len(causal[ticket]))
        check(f"{ticket}_summary_join", source, "causal lost set size (summary)", lost_n, len(before - after))
        flag_name = {
            "dyn126": "outcome=gained_exact flag",
            "dyn134p2": "movement=gained flag",
        }.get(ticket, "gained_vs_same_base flag")
        flag_set = {row[id_col] for row in rows if row[flag_col] == flag_val}
        check(
            f"{ticket}_flag_join", source,
            f"causal gained set equals {flag_name} set (symmetric difference)",
            0, len(causal[ticket] ^ flag_set),
        )
        check(f"{ticket}_join_dyn370", source, "causal gained (dyn-370 claimed)", CLAIMED_CAUSAL[ticket], len(causal[ticket]))
        check(f"{ticket}_join_dyn370", source, "anchored gained (dyn-370 claimed)", CLAIMED_ANCHORED[ticket], len(anchored[ticket]))
        check(
            f"{ticket}_join_dyn370", source,
            "anchored minus causal (intervening retained, dyn-370 claimed)",
            CLAIMED_RETAINED_ONLY[ticket], len(anchored[ticket]) - len(causal[ticket]),
        )
        check(
            f"{ticket}_anchor", "dyn-125-dev-parts.csv",
            "causal gains already exact_ok in dyn-125 anchor (must be 0)",
            0, len(causal[ticket] & anchor_exact),
        )
        check(
            f"{ticket}_anchor", source,
            "cohort ids absent from dyn-125 parts file (must be 0)",
            0, sum(row[id_col] not in anchor_status for row in rows),
        )

    # dyn-126 extras: retained/still-failing, anchor cause, regression, remainder.
    rows126 = cohort_rows["dyn126"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    cohort126 = summary126["cohort_no_closed_shell"]
    check("dyn126_summary_join", src126, "retained exact from status columns (summary)", cohort126["retained_exact"], len(before_sets["dyn126"] & after_sets["dyn126"]))
    check("dyn126_summary_join", src126, "still failing from after_status (summary)", cohort126["still_failing"], sum(row["after_status"] != OK for row in rows126))
    check(
        "dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)", 0,
        sum(anchor_cause[row["sha256"]] != "no-closed-shell" for row in rows126),
    )
    reg126_rows = [row for row in load("dyn-126-sample-parts.csv") if row["population"] == "regression_exact_ok"]
    reg126 = summary126["regression_exact_ok"]
    reg126_lost = exact_ids(reg126_rows, "sha256", "before_status") - exact_ids(reg126_rows, "sha256", "after_status")
    check("dyn126_regression", src126, "regression measured rows (summary)", reg126["sample_size"], len(reg126_rows))
    check("dyn126_regression", src126, "regression lost set size (summary)", reg126["lost_exact"], len(reg126_lost))
    check("dyn126_regression_join_dyn370", "dyn-126-sample-parts.csv", "regression lost (dyn-370 claimed)", 0, len(reg126_lost))
    check(
        "dyn126_remainder_join_dyn370", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-370 claimed)",
        CLAIMED_REMAINDER["dyn126"], populations["no-closed-shell"] - len(rows126),
    )

    # dyn-128p2 extras: anchored flag, D1/D2 split, regression flags.
    rows128 = cohort_rows["dyn128p2"]
    m128 = metrics["dyn128p2"]
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    check("dyn128p2_summary_join", src128, "anchored gained set size (summary)", m128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    check("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn128p2"] ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    check("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", m128["dyn125_before_exact_ok"], sum(row["sha256"] in anchor_exact for row in rows128))
    check("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows128))
    check("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", m128["d1_only_exact_ok"], sum(row["d1_only_status"] == OK for row in rows128))
    check("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", m128["gained_d1_vs_same_base"], sum(row["same_base_before_status"] != OK and row["d1_only_status"] == OK for row in rows128))
    check("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", m128["gained_d2_over_d1"], sum(row["d1_only_status"] != OK and row["after_status"] == OK for row in rows128))
    check("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", m128["lost_d1_vs_same_base"], sum(row["same_base_before_status"] == OK and row["d1_only_status"] != OK for row in rows128))
    check("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", m128["lost_d2_over_d1"], sum(row["d1_only_status"] == OK and row["after_status"] != OK for row in rows128))
    reg128 = load("dyn-128-phase2-regression.csv")
    src128r = "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv"
    check("dyn128p2_regression", src128r, "regression measured rows (summary)", m128["regression_sample_parts"], len(reg128))
    check("dyn128p2_regression", src128r, "regression lost from after_status (summary)", m128["regression_lost"], sum(row["after_status"] != OK for row in reg128))
    check("dyn128p2_regression", src128r, "regression retained flag count (summary)", m128["regression_retained"], sum(row["retained"] == "1" for row in reg128))
    check("dyn128p2_regression", "dyn-128-phase2-regression.csv", "regression retained-flag mismatches vs after_status (must be 0)", 0, sum((row["retained"] == "1") != (row["after_status"] == OK) for row in reg128))

    # dyn-131p2 extras: anchored flag, subclusters, anchor cause, regression.
    rows131 = cohort_rows["dyn131p2"]
    m131 = metrics["dyn131p2"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    check("dyn131p2_summary_join", src131, "anchored gained set size (summary)", m131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    check("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn131p2"] ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    check("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "targets whose anchor status is validation_failed (derived)", len(rows131), sum(anchor_status[row["sha256"]] == "validation_failed" for row in rows131))
    check("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows131))
    check("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", m131["target_kernel_invalid"], sum(row["subcluster"] == "rule3-valid-kernel-invalid" for row in rows131))
    check("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", m131["target_open_shell"], sum(row["subcluster"] == "open-shell-3-free-edges" for row in rows131))
    check("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", m131["gained_kernel_invalid"], sum(row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in causal["dyn131p2"] for row in rows131))
    check("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", m131["gained_open_shell"], sum(row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in causal["dyn131p2"] for row in rows131))
    reg131 = load("dyn-131-phase2-regression.csv")
    src131r = "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv"
    check("dyn131p2_regression", src131r, "regression measured rows (summary)", m131["regression_sample_parts"], len(reg131))
    check("dyn131p2_regression", src131r, "regression lost from after_status (summary)", m131["regression_lost"], sum(row["after_status"] != OK for row in reg131))
    check("dyn131p2_regression", src131r, "regression retained flag count (summary)", m131["regression_retained"], sum(row["retained"] == "1" for row in reg131))
    check("dyn131p2_regression", "dyn-131-phase2-regression.csv", "regression retained-flag mismatches vs after_status (must be 0)", 0, sum((row["retained"] == "1") != (row["after_status"] == OK) for row in reg131))

    # dyn-134p2 extras: retained/still-refused, fit columns, anchor cause, regression.
    rows134 = cohort_rows["dyn134p2"]
    m134 = metrics["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    check("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", m134["cohort_retained_exact"], len(before_sets["dyn134p2"] & after_sets["dyn134p2"]))
    check("dyn134p2_summary_join", src134, "still refused from after_status (summary)", m134["cohort_still_refused"], sum(row["after_status"] != OK for row in rows134))
    check("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", m134["cohort_fit_complete"], sum(row["fit_complete"] == "1" for row in rows134))
    check("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", m134["cohort_after_unfitted_faces"], sum(row["after_cause"] == "unfitted-faces" for row in rows134))
    check("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", m134["cohort_after_timeouts"], sum(row["after_cause"].startswith("timeout") for row in rows134))
    check("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_cause"] != anchor_cause[row["part_id"]] for row in rows134))
    check("dyn134p2_anchor_join_dyn370", "dyn-134-phase2-cohort.csv", "cohort rows with before_cause edge-spline-exceeded (dyn-370 claimed)", 3, sum(row["before_cause"] == "edge-spline-exceeded" for row in rows134))
    check("dyn134p2_anchor_join_dyn370", "dyn-134-phase2-cohort.csv", "causal gains with census_band no_closed_shell (dyn-370 claimed)", 1, sum(row["census_band"] == "no_closed_shell" for row in rows134 if row["part_id"] in causal["dyn134p2"]))
    reg134 = load("dyn-134-phase2-regression.csv")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    reg134_before = exact_ids(reg134, "part_id", "before_status")
    reg134_after = exact_ids(reg134, "part_id", "after_status")
    check("dyn134p2_regression", src134r, "regression measured rows (summary)", m134["regression_sample_parts"], len(reg134))
    check("dyn134p2_regression", src134r, "regression lost set size (summary)", m134["regression_lost"], len(reg134_before - reg134_after))
    check("dyn134p2_regression", src134r, "regression before exact_ok (summary)", m134["regression_before_exact"], len(reg134_before))
    check("dyn134p2_regression", src134r, "regression after exact_ok (summary)", m134["regression_after_exact"], len(reg134_after))
    check("dyn134p2_regression", src134r, "regression retained set size (summary)", m134["regression_retained"], len(reg134_before & reg134_after))
    check("dyn134p2_remainder_join_dyn370", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "unmeasured remainder of unfitted-faces population (dyn-370 claimed)", CLAIMED_REMAINDER["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    # Pairwise disjointness and the two accounting totals.
    overlap_src = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for label, pools in (("causal", causal), ("anchored", anchored), ("cohort", cohort_ids)):
        for first, second in combinations(TICKETS, 2):
            check(
                f"overlap_{label}", overlap_src,
                f"{label} overlap {first} x {second} (dyn-370 claimed)",
                0, len(pools[first] & pools[second]),
            )

    causal_union = set().union(*causal.values())
    anchored_union = set().union(*anchored.values())
    low = len(anchor_exact) + len(causal_union)
    high = len(anchor_exact) + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    check("total_join_dyn370", total_src, "causal union size equals sum of causal gains", sum(len(causal[t]) for t in TICKETS), len(causal_union))
    check("total_join_dyn370", total_src, "anchored union size equals sum of anchored gains", sum(len(anchored[t]) for t in TICKETS), len(anchored_union))
    check("total_join_dyn370", total_src, "causal total baseline plus gains (dyn-370 claimed)", CLAIMED_LOW, low)
    check("total_join_dyn370", total_src, "anchored total baseline plus gains (dyn-370 claimed)", CLAIMED_HIGH, high)
    check("total_join_dyn370", total_src, "intervening between anchors (anchored minus causal, dyn-370 claimed)", CLAIMED_HIGH - CLAIMED_LOW, high - low)
    check("total_join_dyn370", total_src, "reconciliation interval (dyn-370 claimed)", f"[{CLAIMED_LOW}, {CLAIMED_HIGH}]", f"[{low}, {high}]")
    check("total", total_src, "causal gains already exact in anchor (must be 0)", 0, len(causal_union & anchor_exact))
    check("total", total_src, "anchored gains already exact in anchor (must be 0)", 0, len(anchored_union & anchor_exact))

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
            writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks)

    matches = sum(row["result"] == "MATCH" for row in checks)
    print(f"checks={len(checks)} matches={matches} mismatches={len(checks) - matches}")
    print(f"baseline {len(anchor_exact)}/{len(anchor_rows)}; causal {[len(causal[t]) for t in TICKETS]} sum {low}; anchored {[len(anchored[t]) for t in TICKETS]} sum {high}; interval [{low}, {high}] (accounting spread, not a rerun)")
    return 0 if matches == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
