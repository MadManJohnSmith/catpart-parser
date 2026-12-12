#!/usr/bin/env python3
"""dyn-353: independent recount of dyn-341 by reclassification.

Every part of dyn-126, dyn-128 phase 2, dyn-131 phase 2 and dyn-134
phase 2 is relabelled from its own before/after status columns:
gained (before not exact, after exact), lost (before exact, after
not), retained (both exact) or neither.  The anchored view derives
from dyn-125-dev-parts.csv: exact after, with the anchor status not
exact.  Sets are built only from those status columns and the
anchor file; ticket summaries and the figures dyn-341 published
(124 checks, interval [563, 579], zero overlaps in 18 pairs) appear
only as the expected side of a check.  Per-part flag columns are
cross-checked against the relabelled sets, never used to build one.

CSV-only: no corpus run, no payload/STEP/JSONL read, no held-out
v2, and no rerun percentage is claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUTPUT = DATA / "dyn-353-dyn341-recount-checks.csv"
HEADERS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
EXACT = "exact_ok"
ORDER = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")
TRANSITION = {
    (True, True): "retained",
    (True, False): "lost",
    (False, True): "gained",
    (False, False): "neither",
}

# Figures dyn-341 published; expected side only, never a derivation input.
PUB_BASELINE, PUB_TOTAL = 530, 1381
PUB_CAUSAL = {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2}
PUB_ANCHORED = {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2}
PUB_RETAINED_ONLY = {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0}
PUB_POPULATIONS = {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298}
PUB_REMAINDER = {"dyn126": 211, "dyn134p2": 199}
PUB_LOW, PUB_HIGH = 563, 579

# key -> (ticket evidence file, summary file, id, before, after, flag col, flag val, population filter)
TICKETS = {
    "dyn126": ("dyn-126-sample-parts.csv", "dyn-126-summary.csv", "sha256", "before_status", "after_status", "outcome", "gained_exact", ("population", "cohort_no_closed_shell")),
    "dyn128p2": ("dyn-128-phase2-cohort.csv", "dyn-128-phase2-summary.csv", "sha256", "same_base_before_status", "after_status", "gained_vs_same_base", "1", None),
    "dyn131p2": ("dyn-131-phase2-parts.csv", "dyn-131-phase2-summary.csv", "sha256", "same_base_before_status", "after_status", "gained_vs_same_base", "1", None),
    "dyn134p2": ("dyn-134-phase2-cohort.csv", "dyn-134-phase2-summary.csv", "part_id", "before_status", "after_status", "movement", "gained", None),
}


def read(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metrics_of(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read(name)}


def relabel(rows: list[dict[str, str]], id_col: str, before_col: str, after_col: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    for row in rows:
        was_exact = row[before_col] == EXACT
        is_exact = row[after_col] == EXACT
        labels[row[id_col]] = TRANSITION[(was_exact, is_exact)]
    return labels


def with_label(labels: dict[str, str], label: str) -> set[str]:
    return {part for part, seen in labels.items() if seen == label}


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

    # Anchor/base from dyn-125 alone.
    anchor_rows = read("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in anchor_status.items() if status == EXACT}
    summary125 = {row["row"]: row for row in read("dyn-125-dev-summary.csv")}["all_dev_parts"]
    base_src = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    add("baseline", base_src, "denominator (summary)", summary125["denominator"], len(anchor_rows))
    add("baseline", base_src, "exact_ok count from status column (summary)", summary125["exact_ok"], len(anchor_exact))
    add("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor_rows), len(anchor_status))
    add("baseline_join_dyn341", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-341 claimed)", PUB_BASELINE, len(anchor_exact))
    add("baseline_join_dyn341", "dyn-125-dev-parts.csv", "total parts (dyn-341 claimed)", PUB_TOTAL, len(anchor_rows))

    populations: dict[str, int] = {}
    for cause, claimed in PUB_POPULATIONS.items():
        populations[cause] = sum(
            row["status"] == "emitter_refused" and row["primary_cause"] == cause for row in anchor_rows
        )
        add("dyn125_population_join_dyn341", "dyn-125-dev-parts.csv", f"dyn-125 emitter_refused population {cause} (dyn-341 claimed)", claimed, populations[cause])

    # Expected-side summary figures, read once per ticket.
    rows126_by_pop = {row["population"]: row for row in read("dyn-126-summary.csv")}
    mets = {t: metrics_of(TICKETS[t][1]) for t in ORDER if t != "dyn126"}
    summary_expectation = {
        "dyn126": tuple(rows126_by_pop["cohort_no_closed_shell"][k] for k in ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact")),
        "dyn128p2": tuple(mets["dyn128p2"][k] for k in ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok", "gained_vs_same_base", "lost_vs_same_base")),
        "dyn131p2": tuple(mets["dyn131p2"][k] for k in ("target_parts", "same_base_before_exact_ok", "after_exact_ok", "gained_vs_same_base", "lost_vs_same_base")),
        "dyn134p2": tuple(mets["dyn134p2"][k] for k in ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact", "cohort_gained_exact", "cohort_lost_exact")),
    }

    cohort_rows: dict[str, list[dict[str, str]]] = {}
    labels_by: dict[str, dict[str, str]] = {}
    causal: dict[str, set[str]] = {}
    anchored: dict[str, set[str]] = {}
    cohort_ids: dict[str, set[str]] = {}

    for ticket in ORDER:
        evidence, summary, id_col, before_col, after_col, flag_col, flag_val, pop_filter = TICKETS[ticket]
        rows = read(evidence)
        if pop_filter is not None:
            rows = [row for row in rows if row[pop_filter[0]] == pop_filter[1]]
        cohort_rows[ticket] = rows
        labels = relabel(rows, id_col, before_col, after_col)
        labels_by[ticket] = labels
        gained_set = with_label(labels, "gained")
        after_set = {row[id_col] for row in rows if row[after_col] == EXACT}
        anchored_set = after_set - anchor_exact
        causal[ticket] = gained_set
        anchored[ticket] = anchored_set
        cohort_ids[ticket] = {row[id_col] for row in rows}
        source = f"{summary};{evidence}"
        measured, before_n, after_n, gained_n, lost_n = summary_expectation[ticket]
        add(f"{ticket}_summary_join", source, "measured rows (summary)", measured, len(rows))
        add(f"{ticket}_summary_join", source, "before exact_ok from status columns (summary)", before_n, sum(1 for row in rows if row[before_col] == EXACT))
        add(f"{ticket}_summary_join", source, "after exact_ok from status columns (summary)", after_n, len(after_set))
        add(f"{ticket}_summary_join", source, "causal gained set size (summary)", gained_n, len(gained_set))
        add(f"{ticket}_summary_join", source, "causal lost set size (summary)", lost_n, len(with_label(labels, "lost")))
        flag_name = {"dyn126": "outcome=gained_exact flag", "dyn134p2": "movement=gained flag"}.get(ticket, "gained_vs_same_base flag")
        flag_set = {row[id_col] for row in rows if row[flag_col] == flag_val}
        add(f"{ticket}_flag_join", source, f"causal gained set equals {flag_name} set (symmetric difference)", 0, len(gained_set ^ flag_set))
        add(f"{ticket}_join_dyn341", source, "causal gained (dyn-341 claimed)", PUB_CAUSAL[ticket], len(gained_set))
        add(f"{ticket}_join_dyn341", source, "anchored gained (dyn-341 claimed)", PUB_ANCHORED[ticket], len(anchored_set))
        add(f"{ticket}_join_dyn341", source, "anchored minus causal (intervening retained, dyn-341 claimed)", PUB_RETAINED_ONLY[ticket], len(anchored_set) - len(gained_set))
        add(f"{ticket}_anchor", "dyn-125-dev-parts.csv", "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(gained_set & anchor_exact))
        add(f"{ticket}_anchor", source, "cohort ids absent from dyn-125 parts file (must be 0)", 0, sum(row[id_col] not in anchor_status for row in rows))

    # dyn-126 details.
    rows126 = cohort_rows["dyn126"]
    labels126 = labels_by["dyn126"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    cohort126 = rows126_by_pop["cohort_no_closed_shell"]
    reg126_summary = rows126_by_pop["regression_exact_ok"]
    add("dyn126_summary_join", src126, "retained exact from status columns (summary)", cohort126["retained_exact"], len(with_label(labels126, "retained")))
    add("dyn126_summary_join", src126, "still failing from after_status (summary)", cohort126["still_failing"], sum(row["after_status"] != EXACT for row in rows126))
    add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv", "cohort anchor primary_cause mismatches (must be 0)", 0, sum(anchor_cause[row["sha256"]] != "no-closed-shell" for row in rows126))
    reg126 = [row for row in read("dyn-126-sample-parts.csv") if row["population"] == "regression_exact_ok"]
    reg126_labels = relabel(reg126, "sha256", "before_status", "after_status")
    add("dyn126_regression", src126, "regression measured rows (summary)", reg126_summary["sample_size"], len(reg126))
    add("dyn126_regression", src126, "regression lost set size (summary)", reg126_summary["lost_exact"], len(with_label(reg126_labels, "lost")))
    add("dyn126_regression_join_dyn341", "dyn-126-sample-parts.csv", "regression lost (dyn-341 claimed)", 0, len(with_label(reg126_labels, "lost")))
    add("dyn126_remainder_join_dyn341", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv", "unmeasured remainder of no-closed-shell population (dyn-341 claimed)", PUB_REMAINDER["dyn126"], populations["no-closed-shell"] - len(rows126))

    # dyn-128p2 details: D1/D2 arms, anchored flag, regression.
    rows128 = cohort_rows["dyn128p2"]
    m128 = mets["dyn128p2"]
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    add("dyn128p2_summary_join", src128, "anchored gained set size (summary)", m128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    add("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn128p2"] ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    add("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", m128["dyn125_before_exact_ok"], sum(row["sha256"] in anchor_exact for row in rows128))
    add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows128))
    add("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", m128["d1_only_exact_ok"], sum(row["d1_only_status"] == EXACT for row in rows128))
    add("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", m128["gained_d1_vs_same_base"], sum(row["same_base_before_status"] != EXACT and row["d1_only_status"] == EXACT for row in rows128))
    add("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", m128["gained_d2_over_d1"], sum(row["d1_only_status"] != EXACT and row["after_status"] == EXACT for row in rows128))
    add("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", m128["lost_d1_vs_same_base"], sum(row["same_base_before_status"] == EXACT and row["d1_only_status"] != EXACT for row in rows128))
    add("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", m128["lost_d2_over_d1"], sum(row["d1_only_status"] == EXACT and row["after_status"] != EXACT for row in rows128))
    reg128 = read("dyn-128-phase2-regression.csv")
    src128r = "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv"
    add("dyn128p2_regression", src128r, "regression measured rows (summary)", m128["regression_sample_parts"], len(reg128))
    add("dyn128p2_regression", src128r, "regression lost from after_status (summary)", m128["regression_lost"], sum(row["after_status"] != EXACT for row in reg128))
    add("dyn128p2_regression", src128r, "regression retained flag count (summary)", m128["regression_retained"], sum(row["retained"] == "1" for row in reg128))
    add("dyn128p2_regression", "dyn-128-phase2-regression.csv", "regression retained-flag mismatches vs after_status (must be 0)", 0, sum((row["retained"] == "1") != (row["after_status"] == EXACT) for row in reg128))

    # dyn-131p2 details: anchored flag, subclusters, regression.
    rows131 = cohort_rows["dyn131p2"]
    m131 = mets["dyn131p2"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    add("dyn131p2_summary_join", src131, "anchored gained set size (summary)", m131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    add("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn131p2"] ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "targets whose anchor status is validation_failed (derived)", len(rows131), sum(anchor_status[row["sha256"]] == "validation_failed" for row in rows131))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_status"] != anchor_status[row["sha256"]] for row in rows131))
    add("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", m131["target_kernel_invalid"], sum(row["subcluster"] == "rule3-valid-kernel-invalid" for row in rows131))
    add("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", m131["target_open_shell"], sum(row["subcluster"] == "open-shell-3-free-edges" for row in rows131))
    add("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", m131["gained_kernel_invalid"], sum(row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in causal["dyn131p2"] for row in rows131))
    add("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", m131["gained_open_shell"], sum(row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in causal["dyn131p2"] for row in rows131))
    reg131 = read("dyn-131-phase2-regression.csv")
    src131r = "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv"
    add("dyn131p2_regression", src131r, "regression measured rows (summary)", m131["regression_sample_parts"], len(reg131))
    add("dyn131p2_regression", src131r, "regression lost from after_status (summary)", m131["regression_lost"], sum(row["after_status"] != EXACT for row in reg131))
    add("dyn131p2_regression", src131r, "regression retained flag count (summary)", m131["regression_retained"], sum(row["retained"] == "1" for row in reg131))
    add("dyn131p2_regression", "dyn-131-phase2-regression.csv", "regression retained-flag mismatches vs after_status (must be 0)", 0, sum((row["retained"] == "1") != (row["after_status"] == EXACT) for row in reg131))

    # dyn-134p2 details.
    rows134 = cohort_rows["dyn134p2"]
    labels134 = labels_by["dyn134p2"]
    m134 = mets["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    add("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", m134["cohort_retained_exact"], len(with_label(labels134, "retained")))
    add("dyn134p2_summary_join", src134, "still refused from after_status (summary)", m134["cohort_still_refused"], sum(row["after_status"] != EXACT for row in rows134))
    add("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", m134["cohort_fit_complete"], sum(row["fit_complete"] == "1" for row in rows134))
    add("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", m134["cohort_after_unfitted_faces"], sum(row["after_cause"] == "unfitted-faces" for row in rows134))
    add("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", m134["cohort_after_timeouts"], sum(row["after_cause"].startswith("timeout") for row in rows134))
    add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0, sum(row["dyn125_cause"] != anchor_cause[row["part_id"]] for row in rows134))
    add("dyn134p2_anchor_join_dyn341", "dyn-134-phase2-cohort.csv", "cohort rows with before_cause edge-spline-exceeded (dyn-341 claimed)", 3, sum(row["before_cause"] == "edge-spline-exceeded" for row in rows134))
    add("dyn134p2_anchor_join_dyn341", "dyn-134-phase2-cohort.csv", "causal gains with census_band no_closed_shell (dyn-341 claimed)", 1, sum(row["census_band"] == "no_closed_shell" for row in rows134 if row["part_id"] in causal["dyn134p2"]))
    reg134 = read("dyn-134-phase2-regression.csv")
    reg134_labels = relabel(reg134, "part_id", "before_status", "after_status")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    add("dyn134p2_regression", src134r, "regression measured rows (summary)", m134["regression_sample_parts"], len(reg134))
    add("dyn134p2_regression", src134r, "regression lost set size (summary)", m134["regression_lost"], len(with_label(reg134_labels, "lost")))
    add("dyn134p2_regression", src134r, "regression before exact_ok (summary)", m134["regression_before_exact"], sum(row["before_status"] == EXACT for row in reg134))
    add("dyn134p2_regression", src134r, "regression after exact_ok (summary)", m134["regression_after_exact"], sum(row["after_status"] == EXACT for row in reg134))
    add("dyn134p2_regression", src134r, "regression retained set size (summary)", m134["regression_retained"], len(with_label(reg134_labels, "retained")))
    add("dyn134p2_remainder_join_dyn341", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "unmeasured remainder of unfitted-faces population (dyn-341 claimed)", PUB_REMAINDER["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    # Overlaps across the relabelled sets, then the two totals.
    overlap_src = "relabelled per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for label, pools in (("causal", causal), ("anchored", anchored), ("cohort", cohort_ids)):
        for first, second in combinations(ORDER, 2):
            add(f"overlap_{label}", overlap_src, f"{label} overlap {first} x {second} (dyn-341 claimed)", 0, len(pools[first] & pools[second]))

    causal_union = set().union(*causal.values())
    anchored_union = set().union(*anchored.values())
    low = len(anchor_exact) + len(causal_union)
    high = len(anchor_exact) + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;relabelled gain sets of the four tickets"
    add("total_join_dyn341", total_src, "causal union size equals sum of causal gains", sum(len(causal[t]) for t in ORDER), len(causal_union))
    add("total_join_dyn341", total_src, "anchored union size equals sum of anchored gains", sum(len(anchored[t]) for t in ORDER), len(anchored_union))
    add("total_join_dyn341", total_src, "causal total baseline plus gains (dyn-341 claimed)", PUB_LOW, low)
    add("total_join_dyn341", total_src, "anchored total baseline plus gains (dyn-341 claimed)", PUB_HIGH, high)
    add("total_join_dyn341", total_src, "intervening between anchors (anchored minus causal, dyn-341 claimed)", PUB_HIGH - PUB_LOW, high - low)
    add("total_join_dyn341", total_src, "reconciliation interval (dyn-341 claimed)", f"[{PUB_LOW}, {PUB_HIGH}]", f"[{low}, {high}]")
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
            writer = csv.DictWriter(handle, fieldnames=HEADERS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks)

    tally = Counter(row["result"] for row in checks)
    print(f"checks={len(checks)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(f"baseline {len(anchor_exact)}/{len(anchor_rows)}; causal {[len(causal[t]) for t in ORDER]} sum {low}; anchored {[len(anchored[t]) for t in ORDER]} sum {high}; interval [{low}, {high}] (accounting spread, not a rerun)")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
