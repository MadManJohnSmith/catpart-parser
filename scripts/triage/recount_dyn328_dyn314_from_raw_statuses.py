#!/usr/bin/env python3
"""dyn-328: independent recount of dyn-314 (itself a recount of dyn-308).

Every gain set is rebuilt part by part from the committed before/after
status columns of dyn-125 (anchor), dyn-126, dyn-128 phase 2, dyn-131
phase 2 and dyn-134 phase 2 under ``docs/evidence/data/``.  A causal
gain is exact-after but not exact-before inside its own ticket; the
dyn-125-anchored gain additionally requires not exact in
``dyn-125-dev-parts.csv``.  Per-part flag columns are only cross-checked
against the rebuilt sets, never used to build them, and each ticket's
own committed summary CSV is only the expected side of its joins.

No aggregate published by dyn-314 feeds a derivation.  The ``CLAIMED_*``
constants below are the figures dyn-314 published (115/115 MATCH,
interval [563, 579], zero overlaps in 18 pairs) and serve solely as the
expected side of join checks; this script reads no dyn-314, dyn-308 or
dyn-294 artifact at runtime.

CSV-only recount, not a corpus rerun: no payload, STEP, runtime JSONL
or held-out v2 data is read, and no rerun percentage is claimed.  The
only write is the checks CSV selected by ``--out``.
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
DEFAULT_OUT = DATA / "dyn-328-dyn314-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
EXACT = "exact_ok"
TICKETS = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")

CLAIMED_BASELINE = 530
CLAIMED_TOTAL = 1381
CLAIMED_CAUSAL = {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2}
CLAIMED_ANCHORED = {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2}
CLAIMED_INTERVENING = {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0}
CLAIMED_POPULATIONS = {
    "no-closed-shell": 311,
    "edge-spline-exceeded": 134,
    "unfitted-faces": 298,
}
CLAIMED_CAUSAL_TOTAL = 563
CLAIMED_ANCHORED_TOTAL = 579
CLAIMED_REMAINDER = {"dyn126": 211, "dyn134p2": 199}


def read_rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_values(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_rows(name)}


def exact_set(rows: list[dict[str, str]], id_column: str, status_column: str) -> set[str]:
    return {row[id_column] for row in rows if row[status_column] == EXACT}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true", help="verify --out instead of writing")
    args = parser.parse_args()

    checks: list[dict[str, str]] = []

    def add(category: str, source: str, description: str, expected: object, observed: object) -> None:
        checks.append(
            {
                "check_id": f"C{len(checks) + 1:03d}",
                "category": category,
                "source": source,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    # --- dyn-125 baseline and cause populations, from the parts file.
    anchor_rows = read_rows("dyn-125-dev-parts.csv")
    anchor_by_id = {row["sha256"]: row for row in anchor_rows}
    anchor_summary = {row["row"]: row for row in read_rows("dyn-125-dev-summary.csv")}["all_dev_parts"]
    baseline_exact = sum(row["status"] == EXACT for row in anchor_rows)
    base_source = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    add("baseline", base_source, "denominator (summary)",
        anchor_summary["denominator"], len(anchor_rows))
    add("baseline", base_source, "exact_ok count from status column (summary)",
        anchor_summary["exact_ok"], baseline_exact)
    add("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count",
        len(anchor_rows), len(anchor_by_id))
    add("baseline_join_dyn314", "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-314 claimed)", CLAIMED_BASELINE, baseline_exact)
    add("baseline_join_dyn314", "dyn-125-dev-parts.csv",
        "total parts (dyn-314 claimed)", CLAIMED_TOTAL, len(anchor_rows))

    populations: dict[str, int] = {}
    for cause, claimed in CLAIMED_POPULATIONS.items():
        populations[cause] = sum(
            row["status"] == "emitter_refused" and row["primary_cause"] == cause
            for row in anchor_rows
        )
        add("dyn125_population_join_dyn314", "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-314 claimed)",
            claimed, populations[cause])

    # --- Per-ticket layouts: file, id column, before/after status columns.
    layouts = {
        "dyn126": ("dyn-126-sample-parts.csv", "sha256", "before_status", "after_status"),
        "dyn128p2": ("dyn-128-phase2-cohort.csv", "sha256", "same_base_before_status", "after_status"),
        "dyn131p2": ("dyn-131-phase2-parts.csv", "sha256", "same_base_before_status", "after_status"),
        "dyn134p2": ("dyn-134-phase2-cohort.csv", "part_id", "before_status", "after_status"),
    }
    source_labels = {
        "dyn126": "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "dyn128p2": "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
        "dyn131p2": "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv",
        "dyn134p2": "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv",
    }

    summary126 = {row["population"]: row for row in read_rows("dyn-126-summary.csv")}
    cohort126_summary = summary126["cohort_no_closed_shell"]
    regression126_summary = summary126["regression_exact_ok"]
    metrics128 = metric_values("dyn-128-phase2-summary.csv")
    metrics131 = metric_values("dyn-131-phase2-summary.csv")
    metrics134 = metric_values("dyn-134-phase2-summary.csv")
    summaries = {
        "dyn126": {
            "measured": cohort126_summary["sample_size"],
            "before": cohort126_summary["before_exact"],
            "after": cohort126_summary["after_exact"],
            "gained": cohort126_summary["gained_exact"],
            "lost": cohort126_summary["lost_exact"],
        },
        "dyn128p2": {
            "measured": metrics128["cohort_parts"],
            "before": metrics128["same_base_before_exact_ok"],
            "after": metrics128["after_exact_ok"],
            "gained": metrics128["gained_vs_same_base"],
            "lost": metrics128["lost_vs_same_base"],
        },
        "dyn131p2": {
            "measured": metrics131["target_parts"],
            "before": metrics131["same_base_before_exact_ok"],
            "after": metrics131["after_exact_ok"],
            "gained": metrics131["gained_vs_same_base"],
            "lost": metrics131["lost_vs_same_base"],
        },
        "dyn134p2": {
            "measured": metrics134["cohort_sample_parts"],
            "before": metrics134["cohort_before_exact"],
            "after": metrics134["cohort_after_exact"],
            "gained": metrics134["cohort_gained_exact"],
            "lost": metrics134["cohort_lost_exact"],
        },
    }

    def flag_gain_set(ticket: str, rows: list[dict[str, str]]) -> set[str]:
        if ticket == "dyn126":
            return {r["sha256"] for r in rows if r["outcome"] == "gained_exact"}
        if ticket == "dyn134p2":
            return {r["part_id"] for r in rows if r["movement"] == "gained"}
        return {r["sha256"] for r in rows if r["gained_vs_same_base"] == "1"}

    def flag_label(ticket: str) -> str:
        if ticket == "dyn126":
            return "outcome=gained_exact flag"
        if ticket == "dyn134p2":
            return "movement=gained flag"
        return "gained_vs_same_base flag"

    causal_sets: dict[str, set[str]] = {}
    anchored_sets: dict[str, set[str]] = {}
    cohort_id_sets: dict[str, set[str]] = {}
    cohort_rows_by_ticket: dict[str, list[dict[str, str]]] = {}

    for ticket in TICKETS:
        filename, id_column, before_column, after_column = layouts[ticket]
        rows = read_rows(filename)
        if ticket == "dyn126":
            rows = [r for r in rows if r["population"] == "cohort_no_closed_shell"]
        cohort_rows_by_ticket[ticket] = rows
        before_ids = exact_set(rows, id_column, before_column)
        after_ids = exact_set(rows, id_column, after_column)
        gained_ids = after_ids - before_ids
        lost_ids = before_ids - after_ids
        anchored_ids = {pid for pid in after_ids if anchor_by_id[pid]["status"] != EXACT}
        causal_sets[ticket] = gained_ids
        anchored_sets[ticket] = anchored_ids
        cohort_id_sets[ticket] = {row[id_column] for row in rows}
        source = source_labels[ticket]
        expected = summaries[ticket]
        add(f"{ticket}_summary_join", source, "measured rows (summary)",
            expected["measured"], len(rows))
        add(f"{ticket}_summary_join", source, "before exact_ok from status columns (summary)",
            expected["before"], len(before_ids))
        add(f"{ticket}_summary_join", source, "after exact_ok from status columns (summary)",
            expected["after"], len(after_ids))
        add(f"{ticket}_summary_join", source, "causal gained set size (summary)",
            expected["gained"], len(gained_ids))
        add(f"{ticket}_summary_join", source, "causal lost set size (summary)",
            expected["lost"], len(lost_ids))
        add(f"{ticket}_flag_join", source,
            f"causal gained set equals {flag_label(ticket)} set (symmetric difference)",
            0, len(gained_ids ^ flag_gain_set(ticket, rows)))
        add(f"{ticket}_join_dyn314", source, "causal gained (dyn-314 claimed)",
            CLAIMED_CAUSAL[ticket], len(gained_ids))
        add(f"{ticket}_join_dyn314", source, "anchored gained (dyn-314 claimed)",
            CLAIMED_ANCHORED[ticket], len(anchored_ids))
        add(f"{ticket}_join_dyn314", source,
            "anchored minus causal (intervening retained, dyn-314 claimed)",
            CLAIMED_INTERVENING[ticket], len(anchored_ids) - len(gained_ids))
        add(f"{ticket}_anchor", "dyn-125-dev-parts.csv",
            "causal gains already exact_ok in dyn-125 anchor (must be 0)",
            0, sum(anchor_by_id[pid]["status"] == EXACT for pid in gained_ids))
        add(f"{ticket}_anchor", source,
            "cohort ids absent from dyn-125 parts file (must be 0)",
            0, sum(row[id_column] not in anchor_by_id for row in rows))

    # --- dyn-126 extras: retained/still-failing, regression arm, remainder.
    rows126 = cohort_rows_by_ticket["dyn126"]
    source126 = source_labels["dyn126"]
    retained126 = exact_set(rows126, "sha256", "before_status") & exact_set(
        rows126, "sha256", "after_status")
    add("dyn126_summary_join", source126, "retained exact from status columns (summary)",
        cohort126_summary["retained_exact"], len(retained126))
    add("dyn126_summary_join", source126, "still failing from after_status (summary)",
        cohort126_summary["still_failing"],
        sum(r["after_status"] != EXACT for r in rows126))
    add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)",
        0, sum(anchor_by_id[r["sha256"]]["primary_cause"] != "no-closed-shell" for r in rows126))
    regression126 = [r for r in read_rows("dyn-126-sample-parts.csv")
                     if r["population"] == "regression_exact_ok"]
    lost126 = exact_set(regression126, "sha256", "before_status") - exact_set(
        regression126, "sha256", "after_status")
    add("dyn126_regression", source126, "regression measured rows (summary)",
        regression126_summary["sample_size"], len(regression126))
    add("dyn126_regression", source126, "regression lost set size (summary)",
        regression126_summary["lost_exact"], len(lost126))
    add("dyn126_regression_join_dyn314", "dyn-126-sample-parts.csv",
        "regression lost (dyn-314 claimed)", 0, len(lost126))
    add("dyn126_remainder_join_dyn314", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-314 claimed)",
        CLAIMED_REMAINDER["dyn126"], populations["no-closed-shell"] - len(rows126))

    # --- dyn-128p2 extras: D1/D2 split, anchored flag, regression arm.
    rows128 = cohort_rows_by_ticket["dyn128p2"]
    source128 = source_labels["dyn128p2"]
    add("dyn128p2_summary_join", source128, "anchored gained set size (summary)",
        metrics128["gained_vs_dyn125"], len(anchored_sets["dyn128p2"]))
    add("dyn128p2_summary_join", source128,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0, len(anchored_sets["dyn128p2"]
               ^ {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}))
    add("dyn128p2_summary_join", source128, "anchor exact_ok rows in cohort (summary)",
        metrics128["dyn125_before_exact_ok"],
        sum(anchor_by_id[r["sha256"]]["status"] == EXACT for r in rows128))
    add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0, sum(r["dyn125_status"] != anchor_by_id[r["sha256"]]["status"] for r in rows128))
    add("dyn128p2_summary_join", source128, "D1-only exact_ok from d1_only_status (summary)",
        metrics128["d1_only_exact_ok"], sum(r["d1_only_status"] == EXACT for r in rows128))
    add("dyn128p2_summary_join", source128, "D1 causal gained from status columns (summary)",
        metrics128["gained_d1_vs_same_base"],
        sum(r["same_base_before_status"] != EXACT and r["d1_only_status"] == EXACT for r in rows128))
    add("dyn128p2_summary_join", source128, "D2 gained over D1 from status columns (summary)",
        metrics128["gained_d2_over_d1"],
        sum(r["d1_only_status"] != EXACT and r["after_status"] == EXACT for r in rows128))
    add("dyn128p2_summary_join", source128, "D1 lost from status columns (summary)",
        metrics128["lost_d1_vs_same_base"],
        sum(r["same_base_before_status"] == EXACT and r["d1_only_status"] != EXACT for r in rows128))
    add("dyn128p2_summary_join", source128, "D2 lost from status columns (summary)",
        metrics128["lost_d2_over_d1"],
        sum(r["d1_only_status"] == EXACT and r["after_status"] != EXACT for r in rows128))
    regression128 = read_rows("dyn-128-phase2-regression.csv")
    source128r = "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv"
    add("dyn128p2_regression", source128r, "regression measured rows (summary)",
        metrics128["regression_sample_parts"], len(regression128))
    add("dyn128p2_regression", source128r, "regression lost from after_status (summary)",
        metrics128["regression_lost"], sum(r["after_status"] != EXACT for r in regression128))
    add("dyn128p2_regression", source128r, "regression retained flag count (summary)",
        metrics128["regression_retained"], sum(r["retained"] == "1" for r in regression128))
    add("dyn128p2_regression", "dyn-128-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0, sum((r["retained"] == "1") != (r["after_status"] == EXACT) for r in regression128))

    # --- dyn-131p2 extras: anchored flag, subclusters, regression arm.
    rows131 = cohort_rows_by_ticket["dyn131p2"]
    source131 = source_labels["dyn131p2"]
    add("dyn131p2_summary_join", source131, "anchored gained set size (summary)",
        metrics131["gained_vs_dyn125"], len(anchored_sets["dyn131p2"]))
    add("dyn131p2_summary_join", source131,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0, len(anchored_sets["dyn131p2"]
               ^ {r["sha256"] for r in rows131 if r["gained_vs_dyn125"] == "1"}))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)",
        len(rows131),
        sum(anchor_by_id[r["sha256"]]["status"] == "validation_failed" for r in rows131))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0, sum(r["dyn125_status"] != anchor_by_id[r["sha256"]]["status"] for r in rows131))
    add("dyn131p2_summary_join", source131, "kernel-invalid targets from subcluster (summary)",
        metrics131["target_kernel_invalid"],
        sum(r["subcluster"] == "rule3-valid-kernel-invalid" for r in rows131))
    add("dyn131p2_summary_join", source131, "open-shell targets from subcluster (summary)",
        metrics131["target_open_shell"],
        sum(r["subcluster"] == "open-shell-3-free-edges" for r in rows131))
    add("dyn131p2_summary_join", source131, "kernel-invalid causal gains (summary)",
        metrics131["gained_kernel_invalid"],
        sum(r["subcluster"] == "rule3-valid-kernel-invalid" and r["sha256"] in causal_sets["dyn131p2"]
            for r in rows131))
    add("dyn131p2_summary_join", source131, "open-shell causal gains (summary)",
        metrics131["gained_open_shell"],
        sum(r["subcluster"] == "open-shell-3-free-edges" and r["sha256"] in causal_sets["dyn131p2"]
            for r in rows131))
    regression131 = read_rows("dyn-131-phase2-regression.csv")
    source131r = "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv"
    add("dyn131p2_regression", source131r, "regression measured rows (summary)",
        metrics131["regression_sample_parts"], len(regression131))
    add("dyn131p2_regression", source131r, "regression lost from after_status (summary)",
        metrics131["regression_lost"], sum(r["after_status"] != EXACT for r in regression131))
    add("dyn131p2_regression", source131r, "regression retained flag count (summary)",
        metrics131["regression_retained"], sum(r["retained"] == "1" for r in regression131))
    add("dyn131p2_regression", "dyn-131-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0, sum((r["retained"] == "1") != (r["after_status"] == EXACT) for r in regression131))

    # --- dyn-134p2 extras: retained/still-refused, cause nuances, regression.
    rows134 = cohort_rows_by_ticket["dyn134p2"]
    source134 = source_labels["dyn134p2"]
    retained134 = exact_set(rows134, "part_id", "before_status") & exact_set(
        rows134, "part_id", "after_status")
    add("dyn134p2_summary_join", source134, "retained exact from status columns (summary)",
        metrics134["cohort_retained_exact"], len(retained134))
    add("dyn134p2_summary_join", source134, "still refused from after_status (summary)",
        metrics134["cohort_still_refused"], sum(r["after_status"] != EXACT for r in rows134))
    add("dyn134p2_summary_join", source134, "fit-complete rows from fit_complete column (summary)",
        metrics134["cohort_fit_complete"], sum(r["fit_complete"] == "1" for r in rows134))
    add("dyn134p2_summary_join", source134, "after rows still at unfitted-faces (summary)",
        metrics134["cohort_after_unfitted_faces"],
        sum(r["after_cause"] == "unfitted-faces" for r in rows134))
    add("dyn134p2_summary_join", source134, "after timeout rows from after_cause (summary)",
        metrics134["cohort_after_timeouts"],
        sum(r["after_cause"].startswith("timeout") for r in rows134))
    add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs anchor file (must be 0)",
        0, sum(r["dyn125_cause"] != anchor_by_id[r["part_id"]]["primary_cause"] for r in rows134))
    add("dyn134p2_anchor_join_dyn314", "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-314 claimed)",
        3, sum(r["before_cause"] == "edge-spline-exceeded" for r in rows134))
    add("dyn134p2_anchor_join_dyn314", "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-314 claimed)",
        1, sum(r["census_band"] == "no_closed_shell"
               for r in rows134 if r["part_id"] in causal_sets["dyn134p2"]))
    regression134 = read_rows("dyn-134-phase2-regression.csv")
    source134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    lost134 = exact_set(regression134, "part_id", "before_status") - exact_set(
        regression134, "part_id", "after_status")
    retained134_reg = exact_set(regression134, "part_id", "before_status") & exact_set(
        regression134, "part_id", "after_status")
    add("dyn134p2_regression", source134r, "regression measured rows (summary)",
        metrics134["regression_sample_parts"], len(regression134))
    add("dyn134p2_regression", source134r, "regression lost set size (summary)",
        metrics134["regression_lost"], len(lost134))
    add("dyn134p2_regression", source134r, "regression before exact_ok (summary)",
        metrics134["regression_before_exact"],
        sum(r["before_status"] == EXACT for r in regression134))
    add("dyn134p2_regression", source134r, "regression after exact_ok (summary)",
        metrics134["regression_after_exact"],
        sum(r["after_status"] == EXACT for r in regression134))
    add("dyn134p2_regression", source134r, "regression retained set size (summary)",
        metrics134["regression_retained"], len(retained134_reg))
    add("dyn134p2_remainder_join_dyn314", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-314 claimed)",
        CLAIMED_REMAINDER["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    # --- Overlaps between rebuilt sets, and the reconciled totals.
    overlap_source = "rebuilt per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for label, pools in (("causal", causal_sets), ("anchored", anchored_sets), ("cohort", cohort_id_sets)):
        for first, second in combinations(TICKETS, 2):
            add(f"overlap_{label}", overlap_source,
                f"{label} overlap {first} x {second} (dyn-314 claimed)",
                0, len(pools[first] & pools[second]))

    union_causal = set().union(*causal_sets.values())
    union_anchored = set().union(*anchored_sets.values())
    causal_total = baseline_exact + len(union_causal)
    anchored_total = baseline_exact + len(union_anchored)
    total_source = "dyn-125-dev-parts.csv;rebuilt gain sets of the four tickets"
    add("total_join_dyn314", total_source, "causal union size equals sum of causal gains",
        sum(len(causal_sets[t]) for t in TICKETS), len(union_causal))
    add("total_join_dyn314", total_source, "anchored union size equals sum of anchored gains",
        sum(len(anchored_sets[t]) for t in TICKETS), len(union_anchored))
    add("total_join_dyn314", total_source, "causal total baseline plus gains (dyn-314 claimed)",
        CLAIMED_CAUSAL_TOTAL, causal_total)
    add("total_join_dyn314", total_source, "anchored total baseline plus gains (dyn-314 claimed)",
        CLAIMED_ANCHORED_TOTAL, anchored_total)
    add("total_join_dyn314", total_source,
        "intervening between anchors (anchored minus causal, dyn-314 claimed)",
        16, anchored_total - causal_total)
    add("total_join_dyn314", total_source, "reconciliation interval (dyn-314 claimed)",
        f"[{CLAIMED_CAUSAL_TOTAL}, {CLAIMED_ANCHORED_TOTAL}]",
        f"[{causal_total}, {anchored_total}]")
    add("total", total_source, "causal gains already exact in anchor (must be 0)",
        0, sum(anchor_by_id[pid]["status"] == EXACT for pid in union_causal))
    add("total", total_source, "anchored gains already exact in anchor (must be 0)",
        0, sum(anchor_by_id[pid]["status"] == EXACT for pid in union_anchored))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != checks:
            print(f"checks CSV differs from {args.out}; regenerate without --check",
                  file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks)

    tally = Counter(row["result"] for row in checks)
    print(f"checks={len(checks)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(
        f"baseline {baseline_exact}/{len(anchor_rows)}; "
        f"causal {[len(causal_sets[t]) for t in TICKETS]} sum {causal_total}; "
        f"anchored {[len(anchored_sets[t]) for t in TICKETS]} sum {anchored_total}; "
        f"interval [{causal_total}, {anchored_total}] (accounting spread, not a rerun)"
    )
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
