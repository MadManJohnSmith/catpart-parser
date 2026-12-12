#!/usr/bin/env python3
"""dyn-308: independent recount of dyn-294 (itself a recount of dyn-279).

All values are re-derived per part from the committed before/after and
summary CSVs of dyn-125 (anchor), dyn-126, dyn-128 phase 2, dyn-131
phase 2 and dyn-134 phase 2 under ``docs/evidence/data/``. A causal gain
is a part whose same-base before status was not ``exact_ok`` and whose
after status is ``exact_ok``; the dyn-125-anchored gain also requires
the part not to be ``exact_ok`` in ``dyn-125-dev-parts.csv``. Flag
columns in the per-part files are cross-checks only, never derivations.

No aggregate from dyn-294 (or dyn-279) feeds any derivation: the
``DYN294_*`` constants are the figures dyn-294 published (115/115 MATCH,
interval [563, 579], zero overlaps in 18 pairs) and are used only as
the expected side of join checks. This script reads no dyn-294/dyn-279
artifact and writes none.

CSV-only recount, not a corpus rerun: no payload, STEP, runtime JSONL
or held-out v2 data is read, and no rerun percentage is claimed. The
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
OUT = DATA / "dyn-308-dyn294-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
ORDER = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")

DYN294_BASELINE = 530
DYN294_TOTAL = 1381
DYN294_CAUSAL = {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2}
DYN294_ANCHORED = {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2}
DYN294_INTERVENING = {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0}
DYN294_POPULATIONS = {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298}
DYN294_CAUSAL_TOTAL = 563
DYN294_ANCHORED_TOTAL = 579
DYN294_REMAINDER = {"dyn126": 211, "dyn134p2": 199}
EXACT = "exact_ok"


def load(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metrics(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in load(name)}


def transition(rows, key, before, after, want_before_exact, want_after_exact):
    return {
        r[key]
        for r in rows
        if (r[before] == EXACT) == want_before_exact
        and (r[after] == EXACT) == want_after_exact
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="verify --out instead of writing")
    args = parser.parse_args()

    checks: list[dict[str, str]] = []

    def add(category, source, description, expected, observed):
        checks.append({
            "check_id": f"C{len(checks) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    anchor_rows = load("dyn-125-dev-parts.csv")
    anchor = {r["sha256"]: r for r in anchor_rows}
    anchor_summary = {r["row"]: r for r in load("dyn-125-dev-summary.csv")}["all_dev_parts"]
    baseline_exact = sum(r["status"] == EXACT for r in anchor_rows)
    add("baseline_dyn125", "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv",
        "denominator (summary)", anchor_summary["denominator"], len(anchor_rows))
    add("baseline_dyn125", "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv",
        "exact_ok derived from status column (summary)", anchor_summary["exact_ok"], baseline_exact)
    add("baseline_dyn125", "dyn-125-dev-parts.csv",
        "unique sha256 rows equal row count", len(anchor_rows), len(anchor))
    add("baseline_dyn125_join_dyn294", "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-294 claimed)", DYN294_BASELINE, baseline_exact)
    add("baseline_dyn125_join_dyn294", "dyn-125-dev-parts.csv",
        "total parts (dyn-294 claimed)", DYN294_TOTAL, len(anchor_rows))
    populations = {}
    for cause, claimed in DYN294_POPULATIONS.items():
        populations[cause] = sum(
            r["status"] == "emitter_refused" and r["primary_cause"] == cause for r in anchor_rows
        )
        add("dyn125_population_join_dyn294", "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-294 claimed)",
            claimed, populations[cause])

    gains: dict[str, set[str]] = {}
    anchored: dict[str, set[str]] = {}
    cohorts: dict[str, set[str]] = {}
    cohort_rows: dict[str, list[dict[str, str]]] = {}

    # Per-ticket source layouts: (file, sources label, id column, before
    # column, after column, flag predicate label, measured metric).
    specs = {
        "dyn126": ("dyn-126-sample-parts.csv",
                   "dyn-126-summary.csv;dyn-126-sample-parts.csv",
                   "sha256", "before_status", "after_status", "outcome=gained_exact"),
        "dyn128p2": ("dyn-128-phase2-cohort.csv",
                     "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
                     "sha256", "same_base_before_status", "after_status",
                     "gained_vs_same_base flag"),
        "dyn131p2": ("dyn-131-phase2-parts.csv",
                     "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv",
                     "sha256", "same_base_before_status", "after_status",
                     "gained_vs_same_base flag"),
        "dyn134p2": ("dyn-134-phase2-cohort.csv",
                     "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv",
                     "part_id", "before_status", "after_status", "movement=gained"),
    }
    summary126_rows = {r["population"]: r for r in load("dyn-126-summary.csv")}
    sum126 = summary126_rows["cohort_no_closed_shell"]
    reg126_meta = summary126_rows["regression_exact_ok"]
    sum128 = metrics("dyn-128-phase2-summary.csv")
    sum131 = metrics("dyn-131-phase2-summary.csv")
    sum134 = metrics("dyn-134-phase2-summary.csv")
    summaries = {
        "dyn126": {"measured": sum126["sample_size"], "before": sum126["before_exact"],
                   "after": sum126["after_exact"], "gained": sum126["gained_exact"],
                   "lost": sum126["lost_exact"]},
        "dyn128p2": {"measured": sum128["cohort_parts"],
                     "before": sum128["same_base_before_exact_ok"],
                     "after": sum128["after_exact_ok"],
                     "gained": sum128["gained_vs_same_base"],
                     "lost": sum128["lost_vs_same_base"]},
        "dyn131p2": {"measured": sum131["target_parts"],
                     "before": sum131["same_base_before_exact_ok"],
                     "after": sum131["after_exact_ok"],
                     "gained": sum131["gained_vs_same_base"],
                     "lost": sum131["lost_vs_same_base"]},
        "dyn134p2": {"measured": sum134["cohort_sample_parts"],
                     "before": sum134["cohort_before_exact"],
                     "after": sum134["cohort_after_exact"],
                     "gained": sum134["cohort_gained_exact"],
                     "lost": sum134["cohort_lost_exact"]},
    }
    flag_sets = {
        "dyn126": lambda rows: {r["sha256"] for r in rows if r["outcome"] == "gained_exact"},
        "dyn128p2": lambda rows: {r["sha256"] for r in rows if r["gained_vs_same_base"] == "1"},
        "dyn131p2": lambda rows: {r["sha256"] for r in rows if r["gained_vs_same_base"] == "1"},
        "dyn134p2": lambda rows: {r["part_id"] for r in rows if r["movement"] == "gained"},
    }

    for name in ORDER:
        filename, source, key, before_col, after_col, flag_label = specs[name]
        rows = load(filename)
        if name == "dyn126":
            rows = [r for r in rows if r["population"] == "cohort_no_closed_shell"]
        cohort_rows[name] = rows
        gained_set = transition(rows, key, before_col, after_col, False, True)
        lost_set = transition(rows, key, before_col, after_col, True, False)
        anchored_set = {
            r[key] for r in rows
            if r[after_col] == EXACT and anchor[r[key]]["status"] != EXACT
        }
        gains[name] = gained_set
        anchored[name] = anchored_set
        cohorts[name] = {r[key] for r in rows}
        sm = summaries[name]
        add(f"{name}_summary_join", source, "cohort measured (summary)",
            sm["measured"], len(rows))
        add(f"{name}_summary_join", source, "before exact_ok derived from statuses (summary)",
            sm["before"], sum(r[before_col] == EXACT for r in rows))
        add(f"{name}_summary_join", source, "after exact_ok derived from statuses (summary)",
            sm["after"], sum(r[after_col] == EXACT for r in rows))
        add(f"{name}_summary_join", source, "gained vs same-base derived from statuses (summary)",
            sm["gained"], len(gained_set))
        add(f"{name}_summary_join", source, "lost vs same-base derived from statuses (summary)",
            sm["lost"], len(lost_set))
        add(f"{name}_flag_join", source, f"gained set equals {flag_label} set (mismatches)",
            0, len(gained_set ^ flag_sets[name](rows)))
        add(f"{name}_join_dyn294", source, "gained vs same-base (dyn-294 claimed)",
            DYN294_CAUSAL[name], len(gained_set))
        add(f"{name}_join_dyn294", source, "gained vs dyn-125 anchored (dyn-294 claimed)",
            DYN294_ANCHORED[name], len(anchored_set))
        add(f"{name}_join_dyn294", source,
            "intervening retained (anchored minus causal, dyn-294 claimed)",
            DYN294_INTERVENING[name], len(anchored_set) - len(gained_set))
        add(f"{name}_anchor", "dyn-125-dev-parts.csv",
            "causal gains already exact_ok in dyn-125 (must be 0)",
            0, sum(anchor[s]["status"] == EXACT for s in gained_set))
        add(f"{name}_anchor", source, "cohort parts missing from dyn-125 parts file (must be 0)",
            0, sum(r[key] not in anchor for r in rows))

    rows126 = cohort_rows["dyn126"]
    add("dyn126_summary_join", "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "retained exact derived from statuses (summary)", sum126["retained_exact"],
        len(transition(rows126, "sha256", "before_status", "after_status", True, True)))
    add("dyn126_summary_join", "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "still_failing derived from statuses (summary)", sum126["still_failing"],
        sum(r["after_status"] != EXACT for r in rows126))
    add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort dyn-125 primary_cause mismatches vs dyn-125 parts file (must be 0)",
        0, sum(anchor[r["sha256"]]["primary_cause"] != "no-closed-shell" for r in rows126))
    regress126 = [r for r in load("dyn-126-sample-parts.csv")
                  if r["population"] == "regression_exact_ok"]
    add("dyn126_regression", "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "regression measured (summary)", reg126_meta["sample_size"], len(regress126))
    add("dyn126_regression", "dyn-126-summary.csv;dyn-126-sample-parts.csv",
        "regression lost derived from statuses (summary)", reg126_meta["lost_exact"],
        len(transition(regress126, "sha256", "before_status", "after_status", True, False)))
    add("dyn126_regression_join_dyn294", "dyn-126-sample-parts.csv",
        "regression lost (dyn-294 claimed)", 0,
        len(transition(regress126, "sha256", "before_status", "after_status", True, False)))
    add("dyn126_remainder_join_dyn294", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder population minus measured (dyn-294 claimed)",
        DYN294_REMAINDER["dyn126"], populations["no-closed-shell"] - len(rows126))

    rows128 = cohort_rows["dyn128p2"]
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    add("dyn128p2_summary_join", src128,
        "gained vs dyn-125 derived via dyn-125 parts file (summary)",
        sum128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    add("dyn128p2_summary_join", src128,
        "gained flag set equals dyn-125-anchored derived set (mismatches)",
        0, len(anchored["dyn128p2"]
               ^ {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}))
    add("dyn128p2_summary_join", src128,
        "dyn125_before_exact_ok derived via dyn-125 parts file (summary)",
        sum128["dyn125_before_exact_ok"],
        sum(anchor[r["sha256"]]["status"] == EXACT for r in rows128))
    add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs dyn-125 parts file (must be 0)",
        0, sum(r["dyn125_status"] != anchor[r["sha256"]]["status"] for r in rows128))
    add("dyn128p2_summary_join", src128,
        "D1-only exact_ok derived from d1_only_status (summary)",
        sum128["d1_only_exact_ok"], sum(r["d1_only_status"] == EXACT for r in rows128))
    add("dyn128p2_summary_join", src128,
        "gained D1 vs same-base derived from statuses (summary)",
        sum128["gained_d1_vs_same_base"],
        sum(r["same_base_before_status"] != EXACT and r["d1_only_status"] == EXACT
            for r in rows128))
    add("dyn128p2_summary_join", src128,
        "gained D2 over D1 derived from statuses (summary)",
        sum128["gained_d2_over_d1"],
        sum(r["d1_only_status"] != EXACT and r["after_status"] == EXACT for r in rows128))
    regress128 = load("dyn-128-phase2-regression.csv")
    add("dyn128p2_regression", "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv",
        "regression measured (summary)", sum128["regression_sample_parts"], len(regress128))
    add("dyn128p2_regression", "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv",
        "regression lost derived from after_status (summary)",
        sum128["regression_lost"], sum(r["after_status"] != EXACT for r in regress128))
    add("dyn128p2_regression", "dyn-128-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0, sum((r["retained"] == "1") != (r["after_status"] == EXACT) for r in regress128))

    rows131 = cohort_rows["dyn131p2"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    add("dyn131p2_summary_join", src131,
        "gained vs dyn-125 derived via dyn-125 parts file (summary)",
        sum131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets with dyn-125 status validation_failed (derived count)",
        len(rows131), sum(anchor[r["sha256"]]["status"] == "validation_failed" for r in rows131))
    add("dyn131p2_summary_join", src131,
        "kernel-invalid targets derived from subcluster (summary)",
        sum131["target_kernel_invalid"],
        sum(r["subcluster"] == "rule3-valid-kernel-invalid" for r in rows131))
    add("dyn131p2_summary_join", src131,
        "open-shell targets derived from subcluster (summary)",
        sum131["target_open_shell"],
        sum(r["subcluster"] == "open-shell-3-free-edges" for r in rows131))
    add("dyn131p2_summary_join", src131,
        "gained kernel-invalid derived from statuses by subcluster (summary)",
        sum131["gained_kernel_invalid"],
        sum(r["subcluster"] == "rule3-valid-kernel-invalid"
            and r["sha256"] in gains["dyn131p2"] for r in rows131))
    add("dyn131p2_summary_join", src131,
        "gained open-shell derived from statuses by subcluster (summary)",
        sum131["gained_open_shell"],
        sum(r["subcluster"] == "open-shell-3-free-edges"
            and r["sha256"] in gains["dyn131p2"] for r in rows131))
    regress131 = load("dyn-131-phase2-regression.csv")
    add("dyn131p2_regression", "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv",
        "regression measured (summary)", sum131["regression_sample_parts"], len(regress131))
    add("dyn131p2_regression", "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv",
        "regression lost derived from after_status (summary)",
        sum131["regression_lost"], sum(r["after_status"] != EXACT for r in regress131))

    rows134 = cohort_rows["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    add("dyn134p2_summary_join", src134,
        "retained exact derived from statuses (summary)", sum134["cohort_retained_exact"],
        len(transition(rows134, "part_id", "before_status", "after_status", True, True)))
    add("dyn134p2_summary_join", src134,
        "still refused derived from after_status (summary)", sum134["cohort_still_refused"],
        sum(r["after_status"] != EXACT for r in rows134))
    add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs dyn-125 parts file (must be 0)",
        0, sum(r["dyn125_cause"] != anchor[r["part_id"]]["primary_cause"] for r in rows134))
    add("dyn134p2_anchor_join_dyn294", "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-294 claimed)",
        3, sum(r["before_cause"] == "edge-spline-exceeded" for r in rows134))
    add("dyn134p2_anchor_join_dyn294", "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-294 claimed)",
        1, sum(r["census_band"] == "no_closed_shell" for r in rows134
               if r["part_id"] in gains["dyn134p2"]))
    regress134 = load("dyn-134-phase2-regression.csv")
    add("dyn134p2_regression", "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv",
        "regression measured (summary)", sum134["regression_sample_parts"], len(regress134))
    add("dyn134p2_regression", "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv",
        "regression lost derived from statuses (summary)", sum134["regression_lost"],
        len(transition(regress134, "part_id", "before_status", "after_status", True, False)))
    add("dyn134p2_regression", "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv",
        "regression before exact_ok derived from statuses (summary)",
        sum134["regression_before_exact"],
        sum(r["before_status"] == EXACT for r in regress134))
    add("dyn134p2_regression", "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv",
        "regression after exact_ok derived from statuses (summary)",
        sum134["regression_after_exact"],
        sum(r["after_status"] == EXACT for r in regress134))
    add("dyn134p2_remainder_join_dyn294", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder population minus measured (dyn-294 claimed)",
        DYN294_REMAINDER["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    for label, pool in (("gained", gains), ("anchored", anchored), ("cohort", cohorts)):
        for first, second in combinations(ORDER, 2):
            add(f"overlap_{label}", "per-part CSVs of dyn126/dyn128p2/dyn131p2/dyn134p2",
                f"{label} overlap {first} x {second} (dyn-294 claimed)",
                0, len(pool[first] & pool[second]))

    union_causal = set().union(*gains.values())
    union_anchored = set().union(*anchored.values())
    causal_total = baseline_exact + len(union_causal)
    anchored_total = baseline_exact + len(union_anchored)
    total_src = "dyn-125-dev-parts.csv;per-part CSVs of the four tickets"
    add("total_join_dyn294", total_src,
        "causal union size equals sum of per-ticket gains (disjointness)",
        sum(len(gains[t]) for t in ORDER), len(union_causal))
    add("total_join_dyn294", total_src,
        "anchored union size equals sum of per-ticket anchored gains (disjointness)",
        sum(len(anchored[t]) for t in ORDER), len(union_anchored))
    add("total_join_dyn294", total_src,
        "causal sum baseline + gains (dyn-294 claimed)", DYN294_CAUSAL_TOTAL, causal_total)
    add("total_join_dyn294", total_src,
        "causal components (dyn-294 claimed)", "530 + 6 + 23 + 2 + 2",
        " + ".join(str(v) for v in [baseline_exact] + [len(gains[t]) for t in ORDER]))
    add("total_join_dyn294", total_src,
        "anchored sum baseline + anchored gains (dyn-294 claimed)",
        DYN294_ANCHORED_TOTAL, anchored_total)
    add("total_join_dyn294", total_src,
        "anchored components (dyn-294 claimed)", "530 + 10 + 34 + 3 + 2",
        " + ".join(str(v) for v in [baseline_exact] + [len(anchored[t]) for t in ORDER]))
    add("total_join_dyn294", total_src,
        "intervening components anchored minus causal (dyn-294 claimed)",
        "16 = 4 + 11 + 1 + 0",
        f"{anchored_total - causal_total} = "
        + " + ".join(str(len(anchored[t]) - len(gains[t])) for t in ORDER))
    add("total_join_dyn294", total_src,
        "reconciliation interval (dyn-294 claimed)",
        f"[{DYN294_CAUSAL_TOTAL}, {DYN294_ANCHORED_TOTAL}]",
        f"[{causal_total}, {anchored_total}]")
    add("total", total_src, "causal gains that were exact_ok in dyn-125 (must be 0)",
        0, sum(anchor[s]["status"] == EXACT for s in union_causal))
    add("total", total_src, "anchored gains that were exact_ok in dyn-125 (must be 0)",
        0, sum(anchor[s]["status"] == EXACT for s in union_anchored))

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

    tally = Counter(r["result"] for r in checks)
    print(f"checks={len(checks)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(f"baseline {baseline_exact}/{len(anchor_rows)}; "
          f"causal {[len(gains[t]) for t in ORDER]} sum {causal_total}; "
          f"anchored {[len(anchored[t]) for t in ORDER]} sum {anchored_total}; "
          f"interval [{causal_total}, {anchored_total}] (accounting spread, not a rerun)")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
