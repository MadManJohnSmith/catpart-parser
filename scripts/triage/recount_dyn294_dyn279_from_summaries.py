#!/usr/bin/env python3
"""dyn-294: independent recount of the dyn-279 no-rerun exact estimate.

Every gain is re-derived per part from the committed CSVs of dyn-125
(baseline and anchor), dyn-126, dyn-128 phase 2, dyn-131 phase 2 and
dyn-134 phase 2 under ``docs/evidence/data/``: gained means the
same-base before status was not ``exact_ok`` and the after status is
``exact_ok``; the dyn-125-anchored gain additionally requires the part
not to be ``exact_ok`` in ``dyn-125-dev-parts.csv``. The flag/movement
columns shipped in the per-part files are never used to derive a gain;
they are only cross-checked against the derived sets. No aggregate
from dyn-279 is an input to any derivation: the ``CLAIMED_*`` constants
below are the figures dyn-279 published (read from
``origin/fleet/dyn-279-exact-estimate-refresh`` at commit 4a053b5,
unmerged when this recount was written) and serve only as the
expected side of join checks. Dyn-279 artifacts are never read by
this script and never written.

This is a recount of committed evidence, not a corpus rerun: no
corpus payload, STEP file, runtime JSONL or held-out v2 data is read,
and no rerun percentage is claimed anywhere. The only write is the
checks CSV given by ``--out``.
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
OUT = DATA / "dyn-294-dyn279-recount-checks.csv"

FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]

# Figures published by dyn-279 (commit 4a053b5 on its unmerged branch).
# Expected side only; derivations below never read these values.
CLAIMED_BASELINE = 530
CLAIMED_TOTAL = 1381
CLAIMED_CAUSAL = {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2}
CLAIMED_ANCHORED = {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2}
CLAIMED_INTERVENING = {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0}
CLAIMED_POPULATION = {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298}
CLAIMED_CAUSAL_TOTAL = 563
CLAIMED_ANCHORED_TOTAL = 579
CLAIMED_REMAINDER = {"dyn126": 211, "dyn134p2": 199}

TICKETS = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def summary_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_csv(name)}


def gained(rows: list[dict[str, str]], key: str, before: str, after: str) -> set[str]:
    return {r[key] for r in rows if r[before] != "exact_ok" and r[after] == "exact_ok"}


def lost(rows: list[dict[str, str]], key: str, before: str, after: str) -> set[str]:
    return {r[key] for r in rows if r[before] == "exact_ok" and r[after] != "exact_ok"}


def retained(rows: list[dict[str, str]], key: str, before: str, after: str) -> set[str]:
    return {r[key] for r in rows if r[before] == "exact_ok" and r[after] == "exact_ok"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="verify --out instead of writing")
    args = parser.parse_args()

    rows: list[dict[str, str]] = []

    def add(category: str, source: str, description: str, expected: object, observed: object) -> None:
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    # Baseline dyn-125, derived from its per-part file and joined to its summary.
    parts125 = read_csv("dyn-125-dev-parts.csv")
    by_sha = {row["sha256"]: row for row in parts125}
    summary125 = {r["row"]: r for r in read_csv("dyn-125-dev-summary.csv")}["all_dev_parts"]
    baseline = sum(r["status"] == "exact_ok" for r in parts125)
    add("baseline_dyn125", "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv",
        "denominator (summary)", summary125["denominator"], len(parts125))
    add("baseline_dyn125", "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv",
        "exact_ok derived from status column (summary)", summary125["exact_ok"], baseline)
    add("baseline_dyn125", "dyn-125-dev-parts.csv",
        "unique sha256 rows equal row count", len(parts125), len(by_sha))
    add("baseline_dyn125_join_dyn279", "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-279 claimed)", CLAIMED_BASELINE, baseline)
    add("baseline_dyn125_join_dyn279", "dyn-125-dev-parts.csv",
        "total parts (dyn-279 claimed)", CLAIMED_TOTAL, len(parts125))

    population = {
        cause: sum(r["status"] == "emitter_refused" and r["primary_cause"] == cause for r in parts125)
        for cause in CLAIMED_POPULATION
    }
    for cause, claimed in CLAIMED_POPULATION.items():
        add("dyn125_population_join_dyn279", "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-279 claimed)", claimed, population[cause])

    gains: dict[str, set[str]] = {}
    anchored: dict[str, set[str]] = {}
    cohorts: dict[str, set[str]] = {}

    def anchored_set(cohort: list[dict[str, str]], key: str, after: str) -> set[str]:
        return {r[key] for r in cohort if r[after] == "exact_ok" and by_sha[r[key]]["status"] != "exact_ok"}

    def finish_ticket(
        name: str,
        source: str,
        cohort: list[dict[str, str]],
        key: str,
        before: str,
        after: str,
        summary: dict[str, str],
        gain_metric: str,
        before_metric: str,
        after_metric: str,
        lost_metric: str,
        flag_ids: set[str],
        flag_label: str,
    ) -> None:
        g = gained(cohort, key, before, after)
        anch = anchored_set(cohort, key, after)
        gains[name] = g
        anchored[name] = anch
        cohorts[name] = {r[key] for r in cohort}
        add(f"{name}_summary_join", source, f"cohort measured (summary {gain_metric} ticket)",
            summary[gain_metric + "_measured"] if gain_metric + "_measured" in summary else len(cohort),
            len(cohort))
        add(f"{name}_summary_join", source, "before exact_ok derived from statuses (summary)",
            summary[before_metric], sum(r[before] == "exact_ok" for r in cohort))
        add(f"{name}_summary_join", source, "after exact_ok derived from statuses (summary)",
            summary[after_metric], sum(r[after] == "exact_ok" for r in cohort))
        add(f"{name}_summary_join", source, "gained vs same-base derived from statuses (summary)",
            summary[gain_metric], len(g))
        add(f"{name}_summary_join", source, "lost vs same-base derived from statuses (summary)",
            summary[lost_metric], len(lost(cohort, key, before, after)))
        add(f"{name}_flag_join", source, f"gained set equals {flag_label} set (mismatches)",
            0, len(g ^ flag_ids))
        add(f"{name}_join_dyn279", source, "gained vs same-base (dyn-279 claimed)",
            CLAIMED_CAUSAL[name], len(g))
        add(f"{name}_join_dyn279", source, "gained vs dyn-125 anchored (dyn-279 claimed)",
            CLAIMED_ANCHORED[name], len(anch))
        add(f"{name}_join_dyn279", source,
            "intervening retained (anchored minus causal, dyn-279 claimed)",
            CLAIMED_INTERVENING[name], len(anch) - len(g))
        add(f"{name}_anchor", "dyn-125-dev-parts.csv",
            "causal gains already exact_ok in dyn-125 (must be 0)",
            0, sum(by_sha[s]["status"] == "exact_ok" for s in g))
        add(f"{name}_anchor", source, "cohort parts missing from dyn-125 parts file (must be 0)",
            0, sum(r[key] not in by_sha for r in cohort))

    # dyn-126: 100-part sample of the 311 dyn-125 no-closed-shell cohort.
    rows126 = read_csv("dyn-126-sample-parts.csv")
    cohort126 = [r for r in rows126 if r["population"] == "cohort_no_closed_shell"]
    regress126 = [r for r in rows126 if r["population"] == "regression_exact_ok"]
    sum126 = {r["population"]: r for r in read_csv("dyn-126-summary.csv")}["cohort_no_closed_shell"]
    regsum126 = {r["population"]: r for r in read_csv("dyn-126-summary.csv")}["regression_exact_ok"]
    sum126_by_metric = {
        "gained_measured": sum126["sample_size"],
        "before_exact": sum126["before_exact"],
        "after_exact": sum126["after_exact"],
        "gained_exact": sum126["gained_exact"],
        "lost_exact": sum126["lost_exact"],
    }
    finish_ticket(
        "dyn126", "dyn-126-summary.csv;dyn-126-sample-parts.csv", cohort126, "sha256",
        "before_status", "after_status", sum126_by_metric,
        "gained_exact", "before_exact", "after_exact", "lost_exact",
        {r["sha256"] for r in cohort126 if r["outcome"] == "gained_exact"},
        "outcome=gained_exact",
    )
    add("dyn126_summary_join", "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "retained exact derived from statuses (summary)",
        sum126["retained_exact"], len(retained(cohort126, "sha256", "before_status", "after_status")))
    add("dyn126_summary_join", "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "still_failing derived from statuses (summary)",
        sum126["still_failing"], sum(r["after_status"] != "exact_ok" for r in cohort126))
    add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort dyn-125 primary_cause mismatches vs dyn-125 parts file (must be 0)",
        0, sum(by_sha[r["sha256"]]["primary_cause"] != "no-closed-shell" for r in cohort126))
    add("dyn126_regression", "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "regression measured (summary)", regsum126["sample_size"], len(regress126))
    add("dyn126_regression", "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "regression lost derived from statuses (summary)",
        regsum126["lost_exact"], len(lost(regress126, "sha256", "before_status", "after_status")))
    add("dyn126_regression_join_dyn279", "dyn-126-sample-parts.csv",
        "regression lost (dyn-279 claimed)", 0,
        len(lost(regress126, "sha256", "before_status", "after_status")))
    add("dyn126_remainder_join_dyn279", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder population minus measured (dyn-279 claimed)",
        CLAIMED_REMAINDER["dyn126"], population["no-closed-shell"] - len(cohort126))

    # dyn-128 phase 2: full 134-part edge-spline-exceeded cohort.
    cohort128 = read_csv("dyn-128-phase2-cohort.csv")
    sum128 = summary_map("dyn-128-phase2-summary.csv")
    sum128_by_metric = dict(sum128, gained_vs_same_base_measured=sum128["cohort_parts"])
    finish_ticket(
        "dyn128p2", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv", cohort128, "sha256",
        "same_base_before_status", "after_status", sum128_by_metric,
        "gained_vs_same_base", "same_base_before_exact_ok", "after_exact_ok", "lost_vs_same_base",
        {r["sha256"] for r in cohort128 if r["gained_vs_same_base"] == "1"},
        "gained_vs_same_base flag",
    )
    add("dyn128p2_summary_join", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
        "gained vs dyn-125 derived via dyn-125 parts file (summary)",
        sum128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    add("dyn128p2_summary_join", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
        "gained flag set equals dyn-125-anchored derived set (mismatches)",
        0, len(anchored["dyn128p2"] ^ {r["sha256"] for r in cohort128 if r["gained_vs_dyn125"] == "1"}))
    add("dyn128p2_summary_join", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
        "dyn125_before_exact_ok derived via dyn-125 parts file (summary)",
        sum128["dyn125_before_exact_ok"],
        sum(by_sha[r["sha256"]]["status"] == "exact_ok" for r in cohort128))
    add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs dyn-125 parts file (must be 0)",
        0, sum(r["dyn125_status"] != by_sha[r["sha256"]]["status"] for r in cohort128))
    add("dyn128p2_summary_join", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
        "D1-only exact_ok derived from d1_only_status (summary)",
        sum128["d1_only_exact_ok"], sum(r["d1_only_status"] == "exact_ok" for r in cohort128))
    add("dyn128p2_summary_join", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
        "gained D1 vs same-base derived from statuses (summary)",
        sum128["gained_d1_vs_same_base"],
        sum(r["same_base_before_status"] != "exact_ok" and r["d1_only_status"] == "exact_ok"
            for r in cohort128))
    add("dyn128p2_summary_join", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
        "gained D2 over D1 derived from statuses (summary)",
        sum128["gained_d2_over_d1"],
        sum(r["d1_only_status"] != "exact_ok" and r["after_status"] == "exact_ok" for r in cohort128))
    regress128 = read_csv("dyn-128-phase2-regression.csv")
    add("dyn128p2_regression", "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv",
        "regression measured (summary)", sum128["regression_sample_parts"], len(regress128))
    add("dyn128p2_regression", "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv",
        "regression lost derived from after_status (summary)",
        sum128["regression_lost"], sum(r["after_status"] != "exact_ok" for r in regress128))
    add("dyn128p2_regression", "dyn-128-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0, sum((r["retained"] == "1") != (r["after_status"] == "exact_ok") for r in regress128))

    # dyn-131 phase 2: 13 designed targets, all validation_failed in dyn-125.
    cohort131 = read_csv("dyn-131-phase2-parts.csv")
    sum131 = summary_map("dyn-131-phase2-summary.csv")
    sum131_by_metric = dict(sum131, gained_vs_same_base_measured=sum131["target_parts"])
    finish_ticket(
        "dyn131p2", "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv", cohort131, "sha256",
        "same_base_before_status", "after_status", sum131_by_metric,
        "gained_vs_same_base", "same_base_before_exact_ok", "after_exact_ok", "lost_vs_same_base",
        {r["sha256"] for r in cohort131 if r["gained_vs_same_base"] == "1"},
        "gained_vs_same_base flag",
    )
    add("dyn131p2_summary_join", "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv",
        "gained vs dyn-125 derived via dyn-125 parts file (summary)",
        sum131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets with dyn-125 status validation_failed (derived count)",
        len(cohort131), sum(by_sha[r["sha256"]]["status"] == "validation_failed" for r in cohort131))
    add("dyn131p2_summary_join", "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv",
        "kernel-invalid targets derived from subcluster (summary)",
        sum131["target_kernel_invalid"],
        sum(r["subcluster"] == "rule3-valid-kernel-invalid" for r in cohort131))
    add("dyn131p2_summary_join", "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv",
        "open-shell targets derived from subcluster (summary)",
        sum131["target_open_shell"],
        sum(r["subcluster"] == "open-shell-3-free-edges" for r in cohort131))
    add("dyn131p2_summary_join", "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv",
        "gained kernel-invalid derived from statuses by subcluster (summary)",
        sum131["gained_kernel_invalid"],
        sum(r["subcluster"] == "rule3-valid-kernel-invalid"
            and r["sha256"] in gains["dyn131p2"] for r in cohort131))
    add("dyn131p2_summary_join", "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv",
        "gained open-shell derived from statuses by subcluster (summary)",
        sum131["gained_open_shell"],
        sum(r["subcluster"] == "open-shell-3-free-edges"
            and r["sha256"] in gains["dyn131p2"] for r in cohort131))
    regress131 = read_csv("dyn-131-phase2-regression.csv")
    add("dyn131p2_regression", "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv",
        "regression measured (summary)", sum131["regression_sample_parts"], len(regress131))
    add("dyn131p2_regression", "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv",
        "regression lost derived from after_status (summary)",
        sum131["regression_lost"], sum(r["after_status"] != "exact_ok" for r in regress131))

    # dyn-134 phase 2: 99-part sample of the 298 dyn-125 unfitted-faces cohort.
    cohort134 = read_csv("dyn-134-phase2-cohort.csv")
    sum134 = summary_map("dyn-134-phase2-summary.csv")
    sum134_by_metric = dict(
        sum134,
        cohort_gained_exact_measured=sum134["cohort_sample_parts"],
    )
    finish_ticket(
        "dyn134p2", "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv", cohort134, "part_id",
        "before_status", "after_status", sum134_by_metric,
        "cohort_gained_exact", "cohort_before_exact", "cohort_after_exact", "cohort_lost_exact",
        {r["part_id"] for r in cohort134 if r["movement"] == "gained"},
        "movement=gained",
    )
    add("dyn134p2_summary_join", "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv",
        "retained exact derived from statuses (summary)",
        sum134["cohort_retained_exact"],
        len(retained(cohort134, "part_id", "before_status", "after_status")))
    add("dyn134p2_summary_join", "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv",
        "still refused derived from after_status (summary)",
        sum134["cohort_still_refused"], sum(r["after_status"] != "exact_ok" for r in cohort134))
    add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs dyn-125 parts file (must be 0)",
        0, sum(r["dyn125_cause"] != by_sha[r["part_id"]]["primary_cause"] for r in cohort134))
    add("dyn134p2_anchor_join_dyn279", "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-279 claimed)",
        3, sum(r["before_cause"] == "edge-spline-exceeded" for r in cohort134))
    add("dyn134p2_anchor_join_dyn279", "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-279 claimed)",
        1, sum(r["census_band"] == "no_closed_shell" for r in cohort134
               if r["part_id"] in gains["dyn134p2"]))
    regress134 = read_csv("dyn-134-phase2-regression.csv")
    add("dyn134p2_regression", "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv",
        "regression measured (summary)", sum134["regression_sample_parts"], len(regress134))
    add("dyn134p2_regression", "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv",
        "regression lost derived from statuses (summary)",
        sum134["regression_lost"],
        len(lost(regress134, "part_id", "before_status", "after_status")))
    add("dyn134p2_regression", "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv",
        "regression before exact_ok derived from statuses (summary)",
        sum134["regression_before_exact"], sum(r["before_status"] == "exact_ok" for r in regress134))
    add("dyn134p2_regression", "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv",
        "regression after exact_ok derived from statuses (summary)",
        sum134["regression_after_exact"], sum(r["after_status"] == "exact_ok" for r in regress134))
    add("dyn134p2_remainder_join_dyn279", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder population minus measured (dyn-279 claimed)",
        CLAIMED_REMAINDER["dyn134p2"], population["unfitted-faces"] - len(cohort134))

    # Sha256 overlaps between gained sets, anchored sets and measured cohorts.
    for label, pool in (("gained", gains), ("anchored", anchored), ("cohort", cohorts)):
        for a, b in combinations(TICKETS, 2):
            add(f"overlap_{label}", "per-part CSVs of dyn126/dyn128p2/dyn131p2/dyn134p2",
                f"{label} overlap {a} x {b} (dyn-279 claimed)", 0, len(pool[a] & pool[b]))

    # Totals: derived unions and component sums, joined to the dyn-279 claims.
    union_causal = set().union(*gains.values())
    union_anchored = set().union(*anchored.values())
    causal_total = baseline + len(union_causal)
    anchored_total = baseline + len(union_anchored)
    add("total_join_dyn279", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "causal union size equals sum of per-ticket gains (disjointness)",
        sum(len(gains[t]) for t in TICKETS), len(union_causal))
    add("total_join_dyn279", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "anchored union size equals sum of per-ticket anchored gains (disjointness)",
        sum(len(anchored[t]) for t in TICKETS), len(union_anchored))
    add("total_join_dyn279", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "causal sum baseline + gains (dyn-279 claimed)", CLAIMED_CAUSAL_TOTAL, causal_total)
    add("total_join_dyn279", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "causal components (dyn-279 claimed)",
        "530 + 6 + 23 + 2 + 2",
        " + ".join(str(x) for x in [baseline] + [len(gains[t]) for t in TICKETS]))
    add("total_join_dyn279", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "anchored sum baseline + anchored gains (dyn-279 claimed)",
        CLAIMED_ANCHORED_TOTAL, anchored_total)
    add("total_join_dyn279", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "anchored components (dyn-279 claimed)",
        "530 + 10 + 34 + 3 + 2",
        " + ".join(str(x) for x in [baseline] + [len(anchored[t]) for t in TICKETS]))
    add("total_join_dyn279", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "intervening components anchored minus causal (dyn-279 claimed)",
        "16 = 4 + 11 + 1 + 0",
        f"{anchored_total - causal_total} = "
        + " + ".join(str(len(anchored[t]) - len(gains[t])) for t in TICKETS))
    add("total_join_dyn279", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "reconciliation interval (dyn-279 claimed)",
        f"[{CLAIMED_CAUSAL_TOTAL}, {CLAIMED_ANCHORED_TOTAL}]",
        f"[{causal_total}, {anchored_total}]")
    add("total", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "causal gains that were exact_ok in dyn-125 (must be 0)",
        0, sum(by_sha[s]["status"] == "exact_ok" for s in union_causal))
    add("total", "dyn-125-dev-parts.csv;per-part CSVs of the four tickets",
        "anchored gains that were exact_ok in dyn-125 (must be 0)",
        0, sum(by_sha[s]["status"] == "exact_ok" for s in union_anchored))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != rows:
            print(f"checks CSV differs from {args.out}; regenerate without --check",
                  file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

    counts = Counter(row["result"] for row in rows)
    print(f"checks={len(rows)} matches={counts['MATCH']} mismatches={counts['MISMATCH']}")
    print(f"baseline {baseline}/{len(parts125)}; "
          f"causal {[len(gains[t]) for t in TICKETS]} sum {causal_total}; "
          f"anchored {[len(anchored[t]) for t in TICKETS]} sum {anchored_total}; "
          f"interval [{causal_total}, {anchored_total}] (accounting spread, not a rerun)")
    return 1 if counts["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
