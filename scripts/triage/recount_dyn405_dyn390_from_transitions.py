#!/usr/bin/env python3
"""dyn-405: independent recount of dyn-390 from before/after transitions.

Each part is reclassified row by row from the before/after status
columns committed by dyn-125, dyn-126, dyn-128 phase 2, dyn-131 phase 2
and dyn-134 phase 2: a row gains when its after status is exact_ok and
its before status is not, loses in the opposite case, and is retained
when both are exact_ok.  Figures dyn-390 published (124 checks,
baseline 530/1381, causal 6/23/2/2, anchored 10/34/3/2, interval
[563, 579], zero overlaps in 18 pairs) appear only as the expected side
of join checks; no dyn-390 aggregate enters a derivation and no
dyn-390/dyn-370 artefact is read at runtime.

CSV-only: no corpus run, no payload/STEP/JSONL read, no held-out v2,
and no rerun percentage is claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUTPUT = DATA / "dyn-405-dyn390-recount-checks.csv"
HEADER = ["check_id", "category", "source", "description", "expected", "observed", "result"]
EXACT = "exact_ok"


@dataclass(frozen=True)
class Ticket:
    key: str
    evidence: str
    summary: str
    id_col: str
    before_col: str
    after_col: str
    flag_col: str
    flag_value: str
    filter_col: str | None = None
    filter_value: str | None = None


TICKETS = (
    Ticket("dyn126", "dyn-126-sample-parts.csv", "dyn-126-summary.csv", "sha256",
           "before_status", "after_status", "outcome", "gained_exact",
           "population", "cohort_no_closed_shell"),
    Ticket("dyn128p2", "dyn-128-phase2-cohort.csv", "dyn-128-phase2-summary.csv", "sha256",
           "same_base_before_status", "after_status", "gained_vs_same_base", "1"),
    Ticket("dyn131p2", "dyn-131-phase2-parts.csv", "dyn-131-phase2-summary.csv", "sha256",
           "same_base_before_status", "after_status", "gained_vs_same_base", "1"),
    Ticket("dyn134p2", "dyn-134-phase2-cohort.csv", "dyn-134-phase2-summary.csv", "part_id",
           "before_status", "after_status", "movement", "gained"),
)

# Expected side only: figures dyn-390 published, never derivation inputs.
CLAIMED_BASELINE = 530
CLAIMED_TOTAL = 1381
CLAIMED_CAUSAL = {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2}
CLAIMED_ANCHORED = {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2}
CLAIMED_SPREAD = {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0}
CLAIMED_POPULATION = {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298}
CLAIMED_REMAINDER = {"dyn126": 211, "dyn134p2": 199}
CLAIMED_LOW = 563
CLAIMED_HIGH = 579


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_values(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_csv(name)}


def classify(before: str, after: str) -> str:
    if after == EXACT and before != EXACT:
        return "gained"
    if before == EXACT and after != EXACT:
        return "lost"
    if before == EXACT and after == EXACT:
        return "retained"
    return "still_failing"


def partition(rows: list[dict[str, str]], ticket: Ticket) -> dict[str, set[str]]:
    groups: dict[str, set[str]] = {"gained": set(), "lost": set(), "retained": set(), "still_failing": set()}
    for row in rows:
        groups[classify(row[ticket.before_col], row[ticket.after_col])].add(row[ticket.id_col])
    return groups


def exact_after(rows: list[dict[str, str]], ticket: Ticket) -> set[str]:
    return {row[ticket.id_col] for row in rows if row[ticket.after_col] == EXACT}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="compare --out instead of writing")
    args = parser.parse_args()

    rows_out: list[dict[str, str]] = []

    def check(category: str, source: str, description: str, expected: object, observed: object) -> None:
        rows_out.append({
            "check_id": f"C{len(rows_out) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    # Anchor population from dyn-125 statuses alone.
    anchor = read_csv("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor}
    anchor_exact = {pid for pid, status in anchor_status.items() if status == EXACT}
    summary125 = next(row for row in read_csv("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts")
    base_src = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    check("baseline", base_src, "denominator (summary)", summary125["denominator"], len(anchor))
    check("baseline", base_src, "exact_ok count from status column (summary)", summary125["exact_ok"], len(anchor_exact))
    check("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor), len(anchor_status))
    check("baseline_join_dyn390", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-390 claimed)", CLAIMED_BASELINE, len(anchor_exact))
    check("baseline_join_dyn390", "dyn-125-dev-parts.csv", "total parts (dyn-390 claimed)", CLAIMED_TOTAL, len(anchor))

    populations: dict[str, int] = {}
    for cause, claimed in CLAIMED_POPULATION.items():
        populations[cause] = sum(
            row["status"] == "emitter_refused" and row["primary_cause"] == cause for row in anchor
        )
        check("dyn125_population_join_dyn390", "dyn-125-dev-parts.csv",
              f"dyn-125 emitter_refused population {cause} (dyn-390 claimed)", claimed, populations[cause])

    # Expected summary values per ticket, from each ticket's own summary CSV.
    pop126 = {row["population"]: row for row in read_csv("dyn-126-summary.csv")}
    metrics = {t.key: metric_values(t.summary) for t in TICKETS if t.key != "dyn126"}
    expected126 = pop126["cohort_no_closed_shell"]

    def summary_value(ticket: Ticket, metric: str) -> str:
        if ticket.key == "dyn126":
            return expected126[metric]
        return metrics[ticket.key][metric]

    spec_metric = {
        "dyn126": ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        "dyn128p2": ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok",
                     "gained_vs_same_base", "lost_vs_same_base"),
        "dyn131p2": ("target_parts", "same_base_before_exact_ok", "after_exact_ok",
                     "gained_vs_same_base", "lost_vs_same_base"),
        "dyn134p2": ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact",
                     "cohort_gained_exact", "cohort_lost_exact"),
    }

    parts: dict[str, dict[str, set[str]]] = {}
    anchored: dict[str, set[str]] = {}
    cohorts: dict[str, set[str]] = {}
    cohort_rows: dict[str, list[dict[str, str]]] = {}

    for ticket in TICKETS:
        rows = read_csv(ticket.evidence)
        if ticket.filter_col is not None:
            rows = [row for row in rows if row[ticket.filter_col] == ticket.filter_value]
        cohort_rows[ticket.key] = rows
        groups = partition(rows, ticket)
        parts[ticket.key] = groups
        cohorts[ticket.key] = {row[ticket.id_col] for row in rows}
        anchored[ticket.key] = exact_after(rows, ticket) - anchor_exact
        source = f"{ticket.summary};{ticket.evidence}"
        keys = spec_metric[ticket.key]
        before_n = len(groups["lost"]) + len(groups["retained"])
        after_n = len(groups["gained"]) + len(groups["retained"])
        check(f"{ticket.key}_summary_join", source, "measured rows (summary)", summary_value(ticket, keys[0]), len(rows))
        check(f"{ticket.key}_summary_join", source, "before exact_ok from status columns (summary)", summary_value(ticket, keys[1]), before_n)
        check(f"{ticket.key}_summary_join", source, "after exact_ok from status columns (summary)", summary_value(ticket, keys[2]), after_n)
        check(f"{ticket.key}_summary_join", source, "causal gained set size (summary)", summary_value(ticket, keys[3]), len(groups["gained"]))
        check(f"{ticket.key}_summary_join", source, "causal lost set size (summary)", summary_value(ticket, keys[4]), len(groups["lost"]))
        flag_label = {"dyn126": "outcome=gained_exact flag", "dyn134p2": "movement=gained flag"}.get(
            ticket.key, "gained_vs_same_base flag")
        flag_set = {row[ticket.id_col] for row in rows if row[ticket.flag_col] == ticket.flag_value}
        check(f"{ticket.key}_flag_join", source,
              f"causal gained set equals {flag_label} set (symmetric difference)", 0, len(groups["gained"] ^ flag_set))
        check(f"{ticket.key}_join_dyn390", source, "causal gained (dyn-390 claimed)", CLAIMED_CAUSAL[ticket.key], len(groups["gained"]))
        check(f"{ticket.key}_join_dyn390", source, "anchored gained (dyn-390 claimed)", CLAIMED_ANCHORED[ticket.key], len(anchored[ticket.key]))
        check(f"{ticket.key}_join_dyn390", source,
              "anchored minus causal (intervening retained, dyn-390 claimed)",
              CLAIMED_SPREAD[ticket.key], len(anchored[ticket.key]) - len(groups["gained"]))
        check(f"{ticket.key}_anchor", "dyn-125-dev-parts.csv",
              "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(groups["gained"] & anchor_exact))
        check(f"{ticket.key}_anchor", source, "cohort ids absent from dyn-125 parts file (must be 0)", 0,
              sum(row[ticket.id_col] not in anchor_status for row in rows))

    # dyn-126 detail rows.
    rows126 = cohort_rows["dyn126"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    check("dyn126_summary_join", src126, "retained exact from status columns (summary)",
          expected126["retained_exact"], len(parts["dyn126"]["retained"]))
    check("dyn126_summary_join", src126, "still failing from after_status (summary)",
          expected126["still_failing"], len(parts["dyn126"]["still_failing"]))
    check("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
          "cohort anchor primary_cause mismatches (must be 0)", 0,
          sum(anchor_cause[row["sha256"]] != "no-closed-shell" for row in rows126))
    reg126_rows = [row for row in read_csv("dyn-126-sample-parts.csv") if row["population"] == "regression_exact_ok"]
    reg126_ticket = Ticket("reg126", "", "", "sha256", "before_status", "after_status", "", "")
    reg126_groups = partition(reg126_rows, reg126_ticket)
    reg126 = pop126["regression_exact_ok"]
    check("dyn126_regression", src126, "regression measured rows (summary)", reg126["sample_size"], len(reg126_rows))
    check("dyn126_regression", src126, "regression lost set size (summary)", reg126["lost_exact"], len(reg126_groups["lost"]))
    check("dyn126_regression_join_dyn390", "dyn-126-sample-parts.csv", "regression lost (dyn-390 claimed)", 0, len(reg126_groups["lost"]))
    check("dyn126_remainder_join_dyn390", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
          "unmeasured remainder of no-closed-shell population (dyn-390 claimed)",
          CLAIMED_REMAINDER["dyn126"], populations["no-closed-shell"] - len(rows126))

    # dyn-128 phase 2 detail rows: anchored flag, D1/D2 split, regression.
    rows128 = cohort_rows["dyn128p2"]
    m128 = metrics["dyn128p2"]
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    check("dyn128p2_summary_join", src128, "anchored gained set size (summary)", m128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    check("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
          len(anchored["dyn128p2"] ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    check("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", m128["dyn125_before_exact_ok"],
          sum(row["sha256"] in anchor_exact for row in rows128))
    check("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
          sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows128))
    check("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", m128["d1_only_exact_ok"],
          sum(row["d1_only_status"] == EXACT for row in rows128))
    check("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", m128["gained_d1_vs_same_base"],
          sum(row["same_base_before_status"] != EXACT and row["d1_only_status"] == EXACT for row in rows128))
    check("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", m128["gained_d2_over_d1"],
          sum(row["d1_only_status"] != EXACT and row["after_status"] == EXACT for row in rows128))
    check("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", m128["lost_d1_vs_same_base"],
          sum(row["same_base_before_status"] == EXACT and row["d1_only_status"] != EXACT for row in rows128))
    check("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", m128["lost_d2_over_d1"],
          sum(row["d1_only_status"] == EXACT and row["after_status"] != EXACT for row in rows128))
    reg128 = read_csv("dyn-128-phase2-regression.csv")
    src128r = "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv"
    check("dyn128p2_regression", src128r, "regression measured rows (summary)", m128["regression_sample_parts"], len(reg128))
    check("dyn128p2_regression", src128r, "regression lost from after_status (summary)", m128["regression_lost"],
          sum(row["after_status"] != EXACT for row in reg128))
    check("dyn128p2_regression", src128r, "regression retained flag count (summary)", m128["regression_retained"],
          sum(row["retained"] == "1" for row in reg128))
    check("dyn128p2_regression", "dyn-128-phase2-regression.csv", "regression retained-flag mismatches vs after_status (must be 0)", 0,
          sum((row["retained"] == "1") != (row["after_status"] == EXACT) for row in reg128))

    # dyn-131 phase 2 detail rows: anchored flag, subclusters, regression.
    rows131 = cohort_rows["dyn131p2"]
    m131 = metrics["dyn131p2"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    check("dyn131p2_summary_join", src131, "anchored gained set size (summary)", m131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    check("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
          len(anchored["dyn131p2"] ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    check("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
          "targets whose anchor status is validation_failed (derived)", len(rows131),
          sum(anchor_status[row["sha256"]] == "validation_failed" for row in rows131))
    check("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
          "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
          sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows131))
    check("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", m131["target_kernel_invalid"],
          sum(row["subcluster"] == "rule3-valid-kernel-invalid" for row in rows131))
    check("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", m131["target_open_shell"],
          sum(row["subcluster"] == "open-shell-3-free-edges" for row in rows131))
    check("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", m131["gained_kernel_invalid"],
          sum(row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in parts["dyn131p2"]["gained"] for row in rows131))
    check("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", m131["gained_open_shell"],
          sum(row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in parts["dyn131p2"]["gained"] for row in rows131))
    reg131 = read_csv("dyn-131-phase2-regression.csv")
    src131r = "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv"
    check("dyn131p2_regression", src131r, "regression measured rows (summary)", m131["regression_sample_parts"], len(reg131))
    check("dyn131p2_regression", src131r, "regression lost from after_status (summary)", m131["regression_lost"],
          sum(row["after_status"] != EXACT for row in reg131))
    check("dyn131p2_regression", src131r, "regression retained flag count (summary)", m131["regression_retained"],
          sum(row["retained"] == "1" for row in reg131))
    check("dyn131p2_regression", "dyn-131-phase2-regression.csv", "regression retained-flag mismatches vs after_status (must be 0)", 0,
          sum((row["retained"] == "1") != (row["after_status"] == EXACT) for row in reg131))

    # dyn-134 phase 2 detail rows: fit columns, anchor causes, regression.
    rows134 = cohort_rows["dyn134p2"]
    m134 = metrics["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    check("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", m134["cohort_retained_exact"],
          len(parts["dyn134p2"]["retained"]))
    check("dyn134p2_summary_join", src134, "still refused from after_status (summary)", m134["cohort_still_refused"],
          len(parts["dyn134p2"]["still_failing"]))
    check("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", m134["cohort_fit_complete"],
          sum(row["fit_complete"] == "1" for row in rows134))
    check("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", m134["cohort_after_unfitted_faces"],
          sum(row["after_cause"] == "unfitted-faces" for row in rows134))
    check("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", m134["cohort_after_timeouts"],
          sum(row["after_cause"].startswith("timeout") for row in rows134))
    check("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
          "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0,
          sum(row["dyn125_cause"] != anchor_cause[row["part_id"]] for row in rows134))
    check("dyn134p2_anchor_join_dyn390", "dyn-134-phase2-cohort.csv",
          "cohort rows with before_cause edge-spline-exceeded (dyn-390 claimed)", 3,
          sum(row["before_cause"] == "edge-spline-exceeded" for row in rows134))
    check("dyn134p2_anchor_join_dyn390", "dyn-134-phase2-cohort.csv",
          "causal gains with census_band no_closed_shell (dyn-390 claimed)", 1,
          sum(row["census_band"] == "no_closed_shell" and row["part_id"] in parts["dyn134p2"]["gained"] for row in rows134))
    reg134 = read_csv("dyn-134-phase2-regression.csv")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    reg134_ticket = Ticket("reg134", "", "", "part_id", "before_status", "after_status", "", "")
    reg134_groups = partition(reg134, reg134_ticket)
    reg134_before = len(reg134_groups["lost"]) + len(reg134_groups["retained"])
    reg134_after = len(reg134_groups["retained"]) + len(reg134_groups["gained"])
    check("dyn134p2_regression", src134r, "regression measured rows (summary)", m134["regression_sample_parts"], len(reg134))
    check("dyn134p2_regression", src134r, "regression lost set size (summary)", m134["regression_lost"], len(reg134_groups["lost"]))
    check("dyn134p2_regression", src134r, "regression before exact_ok (summary)", m134["regression_before_exact"], reg134_before)
    check("dyn134p2_regression", src134r, "regression after exact_ok (summary)", m134["regression_after_exact"], reg134_after)
    check("dyn134p2_regression", src134r, "regression retained set size (summary)", m134["regression_retained"], len(reg134_groups["retained"]))
    check("dyn134p2_remainder_join_dyn390", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
          "unmeasured remainder of unfitted-faces population (dyn-390 claimed)",
          CLAIMED_REMAINDER["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    # Disjointness of the reclassified sets and the two accounting totals.
    gained = {key: parts[key]["gained"] for key in parts}
    overlap_src = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for label, pools in (("causal", gained), ("anchored", anchored), ("cohort", cohorts)):
        for first, second in combinations((t.key for t in TICKETS), 2):
            check(f"overlap_{label}", overlap_src,
                  f"{label} overlap {first} x {second} (dyn-390 claimed)", 0, len(pools[first] & pools[second]))

    causal_union: set[str] = set()
    for group in gained.values():
        causal_union |= group
    anchored_union: set[str] = set()
    for group in anchored.values():
        anchored_union |= group
    low = len(anchor_exact) + len(causal_union)
    high = len(anchor_exact) + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    check("total_join_dyn390", total_src, "causal union size equals sum of causal gains",
          sum(len(gained[t.key]) for t in TICKETS), len(causal_union))
    check("total_join_dyn390", total_src, "anchored union size equals sum of anchored gains",
          sum(len(anchored[t.key]) for t in TICKETS), len(anchored_union))
    check("total_join_dyn390", total_src, "causal total baseline plus gains (dyn-390 claimed)", CLAIMED_LOW, low)
    check("total_join_dyn390", total_src, "anchored total baseline plus gains (dyn-390 claimed)", CLAIMED_HIGH, high)
    check("total_join_dyn390", total_src, "intervening between anchors (anchored minus causal, dyn-390 claimed)",
          CLAIMED_HIGH - CLAIMED_LOW, high - low)
    check("total_join_dyn390", total_src, "reconciliation interval (dyn-390 claimed)",
          f"[{CLAIMED_LOW}, {CLAIMED_HIGH}]", f"[{low}, {high}]")
    check("total", total_src, "causal gains already exact in anchor (must be 0)", 0, len(causal_union & anchor_exact))
    check("total", total_src, "anchored gains already exact in anchor (must be 0)", 0, len(anchored_union & anchor_exact))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != rows_out:
            print(f"checks CSV differs from {args.out}; regenerate without --check", file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows_out)

    matches = sum(row["result"] == "MATCH" for row in rows_out)
    causal_counts = [len(gained[t.key]) for t in TICKETS]
    anchored_counts = [len(anchored[t.key]) for t in TICKETS]
    print(f"checks={len(rows_out)} matches={matches} mismatches={len(rows_out) - matches}")
    print(f"baseline {len(anchor_exact)}/{len(anchor)}; causal {causal_counts} sum {low}; "
          f"anchored {anchored_counts} sum {high}; interval [{low}, {high}] (accounting spread, not a rerun)")
    return 0 if matches == len(rows_out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
