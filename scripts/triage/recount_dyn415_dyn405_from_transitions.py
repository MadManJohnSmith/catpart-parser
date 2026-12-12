#!/usr/bin/env python3
"""dyn-415: independent recount of dyn-405 from before/after transitions.

Every measured part is reclassified from its own before/after status
pair in the CSVs committed by dyn-125, dyn-126, dyn-128 phase 2,
dyn-131 phase 2 and dyn-134 phase 2 (exact_ok after and not before
means gained; the reverse means lost; exact_ok on both sides means
retained).  Set differences against the dyn-125 exact set give the
anchored gains, and pairwise intersections give the overlaps.  The
figures dyn-405 published (124 MATCH checks, baseline 530/1381,
causal 6/23/2/2, anchored 10/34/3/2, interval [563, 579], zero
overlaps in 18 pairs) are used only as the expected side of join
checks: no dyn-405 aggregate enters a derivation and no dyn-405
artefact is read at runtime.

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
OUTPUT = DATA / "dyn-415-dyn405-recount-checks.csv"
HEADER = ["check_id", "category", "source", "description", "expected", "observed", "result"]
EXACT = "exact_ok"
KEYS = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")

# Expected side only: figures dyn-405 published, never derivation inputs.
CLAIMED = {
    "baseline": 530,
    "total": 1381,
    "causal": {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2},
    "anchored": {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2},
    "spread": {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0},
    "population": {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298},
    "remainder": {"dyn126": 211, "dyn134p2": 199},
    "dyn126_regression_lost": 0,
    "dyn134_edge_before": 3,
    "dyn134_census_gain": 1,
    "low": 563,
    "high": 579,
}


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
    flag_label: str
    metric_keys: tuple[str, str, str, str, str]
    cohort_filter: tuple[str, str] | None = None


TICKETS = (
    Ticket(
        "dyn126", "dyn-126-sample-parts.csv", "dyn-126-summary.csv", "sha256",
        "before_status", "after_status", "outcome", "gained_exact",
        "outcome=gained_exact flag",
        ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        ("population", "cohort_no_closed_shell"),
    ),
    Ticket(
        "dyn128p2", "dyn-128-phase2-cohort.csv", "dyn-128-phase2-summary.csv", "sha256",
        "same_base_before_status", "after_status", "gained_vs_same_base", "1",
        "gained_vs_same_base flag",
        ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok",
         "gained_vs_same_base", "lost_vs_same_base"),
    ),
    Ticket(
        "dyn131p2", "dyn-131-phase2-parts.csv", "dyn-131-phase2-summary.csv", "sha256",
        "same_base_before_status", "after_status", "gained_vs_same_base", "1",
        "gained_vs_same_base flag",
        ("target_parts", "same_base_before_exact_ok", "after_exact_ok",
         "gained_vs_same_base", "lost_vs_same_base"),
    ),
    Ticket(
        "dyn134p2", "dyn-134-phase2-cohort.csv", "dyn-134-phase2-summary.csv", "part_id",
        "before_status", "after_status", "movement", "gained",
        "movement=gained flag",
        ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact",
         "cohort_gained_exact", "cohort_lost_exact"),
    ),
)


def read_rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_rows(name)}


def classify(rows: list[dict[str, str]], id_col: str, before_col: str, after_col: str) -> dict[str, set[str]]:
    groups: dict[str, set[str]] = {"gained": set(), "lost": set(), "retained": set(), "still_failing": set()}
    for row in rows:
        before_exact = row[before_col] == EXACT
        after_exact = row[after_col] == EXACT
        if after_exact and not before_exact:
            label = "gained"
        elif before_exact and not after_exact:
            label = "lost"
        elif before_exact:
            label = "retained"
        else:
            label = "still_failing"
        groups[label].add(row[id_col])
    return groups


def exact_after(rows: list[dict[str, str]], id_col: str, after_col: str) -> set[str]:
    return {row[id_col] for row in rows if row[after_col] == EXACT}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="compare --out instead of writing")
    args = parser.parse_args()

    checks: list[dict[str, str]] = []

    def add(category: str, source: str, description: str, expected: object, observed: object) -> None:
        checks.append({
            "check_id": f"C{len(checks) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    # Baseline and anchor sets, from dyn-125 status/cause columns alone.
    anchor = read_rows("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor}
    anchor_exact = {pid for pid, status in anchor_status.items() if status == EXACT}
    summary125 = next(row for row in read_rows("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts")
    base_src = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    add("baseline", base_src, "denominator (summary)", summary125["denominator"], len(anchor))
    add("baseline", base_src, "exact_ok count from status column (summary)", summary125["exact_ok"], len(anchor_exact))
    add("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor), len(anchor_status))
    add("baseline_join_dyn405", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-405 claimed)", CLAIMED["baseline"], len(anchor_exact))
    add("baseline_join_dyn405", "dyn-125-dev-parts.csv", "total parts (dyn-405 claimed)", CLAIMED["total"], len(anchor))

    populations: dict[str, int] = {}
    for cause, claimed in CLAIMED["population"].items():
        populations[cause] = sum(
            row["status"] == "emitter_refused" and row["primary_cause"] == cause for row in anchor
        )
        add("dyn125_population_join_dyn405", "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-405 claimed)", claimed, populations[cause])

    # Per-ticket summary values, each taken from that ticket's own summary CSV.
    pop126 = {row["population"]: row for row in read_rows("dyn-126-summary.csv")}
    metrics = {t.key: metric_map(t.summary) for t in TICKETS if t.key != "dyn126"}

    def summary_value(ticket: Ticket, metric: str) -> str:
        return pop126["cohort_no_closed_shell"][metric] if ticket.key == "dyn126" else metrics[ticket.key][metric]

    groups_by_ticket: dict[str, dict[str, set[str]]] = {}
    anchored: dict[str, set[str]] = {}
    cohorts: dict[str, set[str]] = {}
    rows_by_ticket: dict[str, list[dict[str, str]]] = {}

    for ticket in TICKETS:
        rows = read_rows(ticket.evidence)
        if ticket.cohort_filter is not None:
            col, value = ticket.cohort_filter
            rows = [row for row in rows if row[col] == value]
        rows_by_ticket[ticket.key] = rows
        groups = classify(rows, ticket.id_col, ticket.before_col, ticket.after_col)
        groups_by_ticket[ticket.key] = groups
        cohorts[ticket.key] = {row[ticket.id_col] for row in rows}
        anchored[ticket.key] = exact_after(rows, ticket.id_col, ticket.after_col) - anchor_exact
        source = f"{ticket.summary};{ticket.evidence}"
        measured_key, before_key, after_key, gained_key, lost_key = ticket.metric_keys
        add(f"{ticket.key}_summary_join", source, "measured rows (summary)", summary_value(ticket, measured_key), len(rows))
        add(f"{ticket.key}_summary_join", source, "before exact_ok from status columns (summary)",
            summary_value(ticket, before_key), len(groups["lost"]) + len(groups["retained"]))
        add(f"{ticket.key}_summary_join", source, "after exact_ok from status columns (summary)",
            summary_value(ticket, after_key), len(groups["gained"]) + len(groups["retained"]))
        add(f"{ticket.key}_summary_join", source, "causal gained set size (summary)", summary_value(ticket, gained_key), len(groups["gained"]))
        add(f"{ticket.key}_summary_join", source, "causal lost set size (summary)", summary_value(ticket, lost_key), len(groups["lost"]))
        flag_set = {row[ticket.id_col] for row in rows if row[ticket.flag_col] == ticket.flag_value}
        add(f"{ticket.key}_flag_join", source,
            f"causal gained set equals {ticket.flag_label} set (symmetric difference)", 0, len(groups["gained"] ^ flag_set))
        add(f"{ticket.key}_join_dyn405", source, "causal gained (dyn-405 claimed)", CLAIMED["causal"][ticket.key], len(groups["gained"]))
        add(f"{ticket.key}_join_dyn405", source, "anchored gained (dyn-405 claimed)", CLAIMED["anchored"][ticket.key], len(anchored[ticket.key]))
        add(f"{ticket.key}_join_dyn405", source, "anchored minus causal (intervening retained, dyn-405 claimed)",
            CLAIMED["spread"][ticket.key], len(anchored[ticket.key]) - len(groups["gained"]))
        add(f"{ticket.key}_anchor", "dyn-125-dev-parts.csv",
            "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(groups["gained"] & anchor_exact))
        add(f"{ticket.key}_anchor", source, "cohort ids absent from dyn-125 parts file (must be 0)", 0,
            sum(row[ticket.id_col] not in anchor_status for row in rows))

    def regression_after_checks(key: str, source: str, rows: list[dict[str, str]], summary: dict[str, str]) -> None:
        add(f"{key}_regression", source, "regression measured rows (summary)", summary["regression_sample_parts"], len(rows))
        add(f"{key}_regression", source, "regression lost from after_status (summary)", summary["regression_lost"],
            sum(row["after_status"] != EXACT for row in rows))
        add(f"{key}_regression", source, "regression retained flag count (summary)", summary["regression_retained"],
            sum(row["retained"] == "1" for row in rows))
        add(f"{key}_regression", f"{source.split(';')[-1]}", "regression retained-flag mismatches vs after_status (must be 0)", 0,
            sum((row["retained"] == "1") != (row["after_status"] == EXACT) for row in rows))

    # dyn-126 detail: retained/still-failing, anchor causes, regression sample, remainder.
    rows126 = rows_by_ticket["dyn126"]
    groups126 = groups_by_ticket["dyn126"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    add("dyn126_summary_join", src126, "retained exact from status columns (summary)",
        pop126["cohort_no_closed_shell"]["retained_exact"], len(groups126["retained"]))
    add("dyn126_summary_join", src126, "still failing from after_status (summary)",
        pop126["cohort_no_closed_shell"]["still_failing"], len(groups126["still_failing"]))
    add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)", 0,
        sum(anchor_cause[row["sha256"]] != "no-closed-shell" for row in rows126))
    reg126_rows = [row for row in read_rows("dyn-126-sample-parts.csv") if row["population"] == "regression_exact_ok"]
    reg126_groups = classify(reg126_rows, "sha256", "before_status", "after_status")
    reg126 = pop126["regression_exact_ok"]
    add("dyn126_regression", src126, "regression measured rows (summary)", reg126["sample_size"], len(reg126_rows))
    add("dyn126_regression", src126, "regression lost set size (summary)", reg126["lost_exact"], len(reg126_groups["lost"]))
    add("dyn126_regression_join_dyn405", "dyn-126-sample-parts.csv", "regression lost (dyn-405 claimed)",
        CLAIMED["dyn126_regression_lost"], len(reg126_groups["lost"]))
    add("dyn126_remainder_join_dyn405", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-405 claimed)",
        CLAIMED["remainder"]["dyn126"], populations["no-closed-shell"] - len(rows126))

    # dyn-128 phase 2 detail: anchored flag, anchor join, D1/D2 split, regression.
    rows128 = rows_by_ticket["dyn128p2"]
    m128 = metrics["dyn128p2"]
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    add("dyn128p2_summary_join", src128, "anchored gained set size (summary)", m128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    add("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
        len(anchored["dyn128p2"] ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    add("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", m128["dyn125_before_exact_ok"],
        sum(row["sha256"] in anchor_exact for row in rows128))
    add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
        sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows128))
    add("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", m128["d1_only_exact_ok"],
        sum(row["d1_only_status"] == EXACT for row in rows128))
    add("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", m128["gained_d1_vs_same_base"],
        sum(row["same_base_before_status"] != EXACT and row["d1_only_status"] == EXACT for row in rows128))
    add("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", m128["gained_d2_over_d1"],
        sum(row["d1_only_status"] != EXACT and row["after_status"] == EXACT for row in rows128))
    add("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", m128["lost_d1_vs_same_base"],
        sum(row["same_base_before_status"] == EXACT and row["d1_only_status"] != EXACT for row in rows128))
    add("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", m128["lost_d2_over_d1"],
        sum(row["d1_only_status"] == EXACT and row["after_status"] != EXACT for row in rows128))
    regression_after_checks("dyn128p2", "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv",
                            read_rows("dyn-128-phase2-regression.csv"), m128)

    # dyn-131 phase 2 detail: anchored flag, anchor join, subclusters, regression.
    rows131 = rows_by_ticket["dyn131p2"]
    m131 = metrics["dyn131p2"]
    gained131 = groups_by_ticket["dyn131p2"]["gained"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    add("dyn131p2_summary_join", src131, "anchored gained set size (summary)", m131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    add("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
        len(anchored["dyn131p2"] ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)", len(rows131),
        sum(anchor_status[row["sha256"]] == "validation_failed" for row in rows131))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
        sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows131))
    add("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", m131["target_kernel_invalid"],
        sum(row["subcluster"] == "rule3-valid-kernel-invalid" for row in rows131))
    add("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", m131["target_open_shell"],
        sum(row["subcluster"] == "open-shell-3-free-edges" for row in rows131))
    add("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", m131["gained_kernel_invalid"],
        sum(row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in gained131 for row in rows131))
    add("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", m131["gained_open_shell"],
        sum(row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in gained131 for row in rows131))
    regression_after_checks("dyn131p2", "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv",
                            read_rows("dyn-131-phase2-regression.csv"), m131)

    # dyn-134 phase 2 detail: fit/cause columns, anchor causes, regression, remainder.
    rows134 = rows_by_ticket["dyn134p2"]
    groups134 = groups_by_ticket["dyn134p2"]
    m134 = metrics["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    add("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", m134["cohort_retained_exact"],
        len(groups134["retained"]))
    add("dyn134p2_summary_join", src134, "still refused from after_status (summary)", m134["cohort_still_refused"],
        len(groups134["still_failing"]))
    add("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", m134["cohort_fit_complete"],
        sum(row["fit_complete"] == "1" for row in rows134))
    add("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", m134["cohort_after_unfitted_faces"],
        sum(row["after_cause"] == "unfitted-faces" for row in rows134))
    add("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", m134["cohort_after_timeouts"],
        sum(row["after_cause"].startswith("timeout") for row in rows134))
    add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0,
        sum(row["dyn125_cause"] != anchor_cause[row["part_id"]] for row in rows134))
    add("dyn134p2_anchor_join_dyn405", "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-405 claimed)", CLAIMED["dyn134_edge_before"],
        sum(row["before_cause"] == "edge-spline-exceeded" for row in rows134))
    add("dyn134p2_anchor_join_dyn405", "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-405 claimed)", CLAIMED["dyn134_census_gain"],
        sum(row["census_band"] == "no_closed_shell" and row["part_id"] in groups134["gained"] for row in rows134))
    reg134_rows = read_rows("dyn-134-phase2-regression.csv")
    reg134_groups = classify(reg134_rows, "part_id", "before_status", "after_status")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    add("dyn134p2_regression", src134r, "regression measured rows (summary)", m134["regression_sample_parts"], len(reg134_rows))
    add("dyn134p2_regression", src134r, "regression lost set size (summary)", m134["regression_lost"], len(reg134_groups["lost"]))
    add("dyn134p2_regression", src134r, "regression before exact_ok (summary)", m134["regression_before_exact"],
        len(reg134_groups["lost"]) + len(reg134_groups["retained"]))
    add("dyn134p2_regression", src134r, "regression after exact_ok (summary)", m134["regression_after_exact"],
        len(reg134_groups["retained"]) + len(reg134_groups["gained"]))
    add("dyn134p2_regression", src134r, "regression retained set size (summary)", m134["regression_retained"],
        len(reg134_groups["retained"]))
    add("dyn134p2_remainder_join_dyn405", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-405 claimed)",
        CLAIMED["remainder"]["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    # Pairwise disjointness of every reclassified pool, then the two totals.
    gained = {key: groups_by_ticket[key]["gained"] for key in KEYS}
    overlap_src = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for label, pools in (("causal", gained), ("anchored", anchored), ("cohort", cohorts)):
        for first, second in combinations(KEYS, 2):
            add(f"overlap_{label}", overlap_src, f"{label} overlap {first} x {second} (dyn-405 claimed)",
                0, len(pools[first] & pools[second]))

    causal_union: set[str] = set().union(*gained.values())
    anchored_union: set[str] = set().union(*anchored.values())
    low = len(anchor_exact) + len(causal_union)
    high = len(anchor_exact) + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    add("total_join_dyn405", total_src, "causal union size equals sum of causal gains",
        sum(len(gained[key]) for key in KEYS), len(causal_union))
    add("total_join_dyn405", total_src, "anchored union size equals sum of anchored gains",
        sum(len(anchored[key]) for key in KEYS), len(anchored_union))
    add("total_join_dyn405", total_src, "causal total baseline plus gains (dyn-405 claimed)", CLAIMED["low"], low)
    add("total_join_dyn405", total_src, "anchored total baseline plus gains (dyn-405 claimed)", CLAIMED["high"], high)
    add("total_join_dyn405", total_src, "intervening between anchors (anchored minus causal, dyn-405 claimed)",
        CLAIMED["high"] - CLAIMED["low"], high - low)
    add("total_join_dyn405", total_src, "reconciliation interval (dyn-405 claimed)",
        f"[{CLAIMED['low']}, {CLAIMED['high']}]", f"[{low}, {high}]")
    add("total", total_src, "causal gains already exact in anchor (must be 0)", 0, len(causal_union & anchor_exact))
    add("total", total_src, "anchored gains already exact in anchor (must be 0)", 0, len(anchored_union & anchor_exact))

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
    causal_counts = [len(gained[key]) for key in KEYS]
    anchored_counts = [len(anchored[key]) for key in KEYS]
    print(f"checks={len(checks)} matches={matches} mismatches={len(checks) - matches}")
    print(f"baseline {len(anchor_exact)}/{len(anchor)}; causal {causal_counts} sum {low}; "
          f"anchored {anchored_counts} sum {high}; interval [{low}, {high}] (accounting spread, not a rerun)")
    return 0 if matches == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
