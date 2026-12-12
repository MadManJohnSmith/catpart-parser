#!/usr/bin/env python3
"""dyn-314: independent recount of dyn-308 (itself a recount of dyn-294).

Every set below is rebuilt part by part from the committed before/after
status columns of dyn-125 (anchor), dyn-126, dyn-128 phase 2, dyn-131
phase 2 and dyn-134 phase 2 under ``docs/evidence/data/``. A causal
gain is a part that was not ``exact_ok`` in its ticket's same-base
before arm and is ``exact_ok`` in the after arm; the dyn-125-anchored
gain additionally requires the part not to be ``exact_ok`` in
``dyn-125-dev-parts.csv``. Flag columns (``outcome``,
``gained_vs_same_base``, ``movement``) are only cross-checked against
the derived sets, never used to build them.

No aggregate published by dyn-308 feeds any derivation: the
``DYN308_*`` constants (115/115 MATCH, interval [563, 579], zero
overlaps in 18 pairs) are the expected side of join checks only, and
this script reads no dyn-308 or dyn-294 artifact at runtime.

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
OUT = DATA / "dyn-314-dyn308-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
ORDER = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")
EXACT = "exact_ok"

DYN308_BASELINE = 530
DYN308_TOTAL = 1381
DYN308_CAUSAL = {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2}
DYN308_ANCHORED = {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2}
DYN308_INTERVENING = {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0}
DYN308_POPULATIONS = {
    "no-closed-shell": 311,
    "edge-spline-exceeded": 134,
    "unfitted-faces": 298,
}
DYN308_CAUSAL_TOTAL = 563
DYN308_ANCHORED_TOTAL = 579
DYN308_REMAINDER = {"dyn126": 211, "dyn134p2": 199}


def load(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in load(name)}


def exact_ids(rows, key, column):
    return {row[key] for row in rows if row[column] == EXACT}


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
    anchor = {row["sha256"]: row for row in anchor_rows}
    anchor_summary = {row["row"]: row for row in load("dyn-125-dev-summary.csv")}["all_dev_parts"]
    baseline_exact = sum(row["status"] == EXACT for row in anchor_rows)
    base_src = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    add("baseline_dyn125", base_src, "denominator (summary)",
        anchor_summary["denominator"], len(anchor_rows))
    add("baseline_dyn125", base_src, "exact_ok derived from status column (summary)",
        anchor_summary["exact_ok"], baseline_exact)
    add("baseline_dyn125", "dyn-125-dev-parts.csv",
        "unique sha256 rows equal row count", len(anchor_rows), len(anchor))
    add("baseline_dyn125_join_dyn308", "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-308 claimed)", DYN308_BASELINE, baseline_exact)
    add("baseline_dyn125_join_dyn308", "dyn-125-dev-parts.csv",
        "total parts (dyn-308 claimed)", DYN308_TOTAL, len(anchor_rows))
    populations = {}
    for cause, claimed in DYN308_POPULATIONS.items():
        populations[cause] = sum(
            row["status"] == "emitter_refused" and row["primary_cause"] == cause
            for row in anchor_rows
        )
        add("dyn125_population_join_dyn308", "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-308 claimed)",
            claimed, populations[cause])

    layouts = {
        "dyn126": (
            "dyn-126-sample-parts.csv",
            "dyn-126-summary.csv;dyn-126-sample-parts.csv",
            "sha256", "before_status", "after_status", "outcome=gained_exact",
        ),
        "dyn128p2": (
            "dyn-128-phase2-cohort.csv",
            "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv",
            "sha256", "same_base_before_status", "after_status",
            "gained_vs_same_base flag",
        ),
        "dyn131p2": (
            "dyn-131-phase2-parts.csv",
            "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv",
            "sha256", "same_base_before_status", "after_status",
            "gained_vs_same_base flag",
        ),
        "dyn134p2": (
            "dyn-134-phase2-cohort.csv",
            "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv",
            "part_id", "before_status", "after_status", "movement=gained",
        ),
    }
    summary126 = {row["population"]: row for row in load("dyn-126-summary.csv")}
    sum126 = summary126["cohort_no_closed_shell"]
    reg126_meta = summary126["regression_exact_ok"]
    sum128 = metric_map("dyn-128-phase2-summary.csv")
    sum131 = metric_map("dyn-131-phase2-summary.csv")
    sum134 = metric_map("dyn-134-phase2-summary.csv")
    summaries = {
        "dyn126": {
            "measured": sum126["sample_size"], "before": sum126["before_exact"],
            "after": sum126["after_exact"], "gained": sum126["gained_exact"],
            "lost": sum126["lost_exact"],
        },
        "dyn128p2": {
            "measured": sum128["cohort_parts"],
            "before": sum128["same_base_before_exact_ok"],
            "after": sum128["after_exact_ok"],
            "gained": sum128["gained_vs_same_base"],
            "lost": sum128["lost_vs_same_base"],
        },
        "dyn131p2": {
            "measured": sum131["target_parts"],
            "before": sum131["same_base_before_exact_ok"],
            "after": sum131["after_exact_ok"],
            "gained": sum131["gained_vs_same_base"],
            "lost": sum131["lost_vs_same_base"],
        },
        "dyn134p2": {
            "measured": sum134["cohort_sample_parts"],
            "before": sum134["cohort_before_exact"],
            "after": sum134["cohort_after_exact"],
            "gained": sum134["cohort_gained_exact"],
            "lost": sum134["cohort_lost_exact"],
        },
    }
    flag_sets = {
        "dyn126": lambda rows: {r["sha256"] for r in rows if r["outcome"] == "gained_exact"},
        "dyn128p2": lambda rows: {r["sha256"] for r in rows if r["gained_vs_same_base"] == "1"},
        "dyn131p2": lambda rows: {r["sha256"] for r in rows if r["gained_vs_same_base"] == "1"},
        "dyn134p2": lambda rows: {r["part_id"] for r in rows if r["movement"] == "gained"},
    }

    gains: dict[str, set[str]] = {}
    anchored: dict[str, set[str]] = {}
    cohorts: dict[str, set[str]] = {}
    cohort_rows: dict[str, list[dict[str, str]]] = {}

    for name in ORDER:
        filename, source, key, before_col, after_col, flag_label = layouts[name]
        rows = load(filename)
        if name == "dyn126":
            rows = [row for row in rows if row["population"] == "cohort_no_closed_shell"]
        cohort_rows[name] = rows
        before_exact = exact_ids(rows, key, before_col)
        after_exact = exact_ids(rows, key, after_col)
        gained_set = after_exact - before_exact
        lost_set = before_exact - after_exact
        anchored_set = {
            part_id for part_id in after_exact
            if anchor[part_id]["status"] != EXACT
        }
        gains[name] = gained_set
        anchored[name] = anchored_set
        cohorts[name] = {row[key] for row in rows}
        sm = summaries[name]
        add(f"{name}_summary_join", source, "cohort measured (summary)",
            sm["measured"], len(rows))
        add(f"{name}_summary_join", source,
            "before exact_ok derived from statuses (summary)", sm["before"], len(before_exact))
        add(f"{name}_summary_join", source,
            "after exact_ok derived from statuses (summary)", sm["after"], len(after_exact))
        add(f"{name}_summary_join", source,
            "gained vs same-base derived from statuses (summary)", sm["gained"], len(gained_set))
        add(f"{name}_summary_join", source,
            "lost vs same-base derived from statuses (summary)", sm["lost"], len(lost_set))
        add(f"{name}_flag_join", source, f"gained set equals {flag_label} set (mismatches)",
            0, len(gained_set ^ flag_sets[name](rows)))
        add(f"{name}_join_dyn308", source, "gained vs same-base (dyn-308 claimed)",
            DYN308_CAUSAL[name], len(gained_set))
        add(f"{name}_join_dyn308", source, "gained vs dyn-125 anchored (dyn-308 claimed)",
            DYN308_ANCHORED[name], len(anchored_set))
        add(f"{name}_join_dyn308", source,
            "intervening retained (anchored minus causal, dyn-308 claimed)",
            DYN308_INTERVENING[name], len(anchored_set) - len(gained_set))
        add(f"{name}_anchor", "dyn-125-dev-parts.csv",
            "causal gains already exact_ok in dyn-125 (must be 0)",
            0, sum(anchor[part_id]["status"] == EXACT for part_id in gained_set))
        add(f"{name}_anchor", source,
            "cohort parts missing from dyn-125 parts file (must be 0)",
            0, sum(row[key] not in anchor for row in rows))

    rows126 = cohort_rows["dyn126"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    retained126 = exact_ids(rows126, "sha256", "before_status") & exact_ids(
        rows126, "sha256", "after_status")
    add("dyn126_summary_join", src126, "retained exact derived from statuses (summary)",
        sum126["retained_exact"], len(retained126))
    add("dyn126_summary_join", src126, "still_failing derived from statuses (summary)",
        sum126["still_failing"],
        sum(row["after_status"] != EXACT for row in rows126))
    add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort dyn-125 primary_cause mismatches vs dyn-125 parts file (must be 0)",
        0, sum(anchor[row["sha256"]]["primary_cause"] != "no-closed-shell" for row in rows126))
    regress126 = [row for row in load("dyn-126-sample-parts.csv")
                  if row["population"] == "regression_exact_ok"]
    lost126 = exact_ids(regress126, "sha256", "before_status") - exact_ids(
        regress126, "sha256", "after_status")
    add("dyn126_regression", src126, "regression measured (summary)",
        reg126_meta["sample_size"], len(regress126))
    add("dyn126_regression", src126, "regression lost derived from statuses (summary)",
        reg126_meta["lost_exact"], len(lost126))
    add("dyn126_regression_join_dyn308", "dyn-126-sample-parts.csv",
        "regression lost (dyn-308 claimed)", 0, len(lost126))
    add("dyn126_remainder_join_dyn308", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder population minus measured (dyn-308 claimed)",
        DYN308_REMAINDER["dyn126"], populations["no-closed-shell"] - len(rows126))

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
        sum(anchor[row["sha256"]]["status"] == EXACT for row in rows128))
    add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs dyn-125 parts file (must be 0)",
        0, sum(row["dyn125_status"] != anchor[row["sha256"]]["status"] for row in rows128))
    add("dyn128p2_summary_join", src128, "D1-only exact_ok derived from d1_only_status (summary)",
        sum128["d1_only_exact_ok"], sum(row["d1_only_status"] == EXACT for row in rows128))
    add("dyn128p2_summary_join", src128,
        "gained D1 vs same-base derived from statuses (summary)",
        sum128["gained_d1_vs_same_base"],
        sum(row["same_base_before_status"] != EXACT and row["d1_only_status"] == EXACT
            for row in rows128))
    add("dyn128p2_summary_join", src128, "gained D2 over D1 derived from statuses (summary)",
        sum128["gained_d2_over_d1"],
        sum(row["d1_only_status"] != EXACT and row["after_status"] == EXACT for row in rows128))
    regress128 = load("dyn-128-phase2-regression.csv")
    src128r = "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv"
    add("dyn128p2_regression", src128r, "regression measured (summary)",
        sum128["regression_sample_parts"], len(regress128))
    add("dyn128p2_regression", src128r, "regression lost derived from after_status (summary)",
        sum128["regression_lost"], sum(row["after_status"] != EXACT for row in regress128))
    add("dyn128p2_regression", "dyn-128-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0, sum((row["retained"] == "1") != (row["after_status"] == EXACT) for row in regress128))

    rows131 = cohort_rows["dyn131p2"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    add("dyn131p2_summary_join", src131,
        "gained vs dyn-125 derived via dyn-125 parts file (summary)",
        sum131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets with dyn-125 status validation_failed (derived count)",
        len(rows131),
        sum(anchor[row["sha256"]]["status"] == "validation_failed" for row in rows131))
    add("dyn131p2_summary_join", src131, "kernel-invalid targets derived from subcluster (summary)",
        sum131["target_kernel_invalid"],
        sum(row["subcluster"] == "rule3-valid-kernel-invalid" for row in rows131))
    add("dyn131p2_summary_join", src131, "open-shell targets derived from subcluster (summary)",
        sum131["target_open_shell"],
        sum(row["subcluster"] == "open-shell-3-free-edges" for row in rows131))
    add("dyn131p2_summary_join", src131,
        "gained kernel-invalid derived from statuses by subcluster (summary)",
        sum131["gained_kernel_invalid"],
        sum(row["subcluster"] == "rule3-valid-kernel-invalid"
            and row["sha256"] in gains["dyn131p2"] for row in rows131))
    add("dyn131p2_summary_join", src131,
        "gained open-shell derived from statuses by subcluster (summary)",
        sum131["gained_open_shell"],
        sum(row["subcluster"] == "open-shell-3-free-edges"
            and row["sha256"] in gains["dyn131p2"] for row in rows131))
    regress131 = load("dyn-131-phase2-regression.csv")
    src131r = "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv"
    add("dyn131p2_regression", src131r, "regression measured (summary)",
        sum131["regression_sample_parts"], len(regress131))
    add("dyn131p2_regression", src131r, "regression lost derived from after_status (summary)",
        sum131["regression_lost"], sum(row["after_status"] != EXACT for row in regress131))

    rows134 = cohort_rows["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    retained134 = exact_ids(rows134, "part_id", "before_status") & exact_ids(
        rows134, "part_id", "after_status")
    add("dyn134p2_summary_join", src134, "retained exact derived from statuses (summary)",
        sum134["cohort_retained_exact"], len(retained134))
    add("dyn134p2_summary_join", src134, "still refused derived from after_status (summary)",
        sum134["cohort_still_refused"],
        sum(row["after_status"] != EXACT for row in rows134))
    add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs dyn-125 parts file (must be 0)",
        0, sum(row["dyn125_cause"] != anchor[row["part_id"]]["primary_cause"] for row in rows134))
    add("dyn134p2_anchor_join_dyn308", "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-308 claimed)",
        3, sum(row["before_cause"] == "edge-spline-exceeded" for row in rows134))
    add("dyn134p2_anchor_join_dyn308", "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-308 claimed)",
        1, sum(row["census_band"] == "no_closed_shell"
               for row in rows134 if row["part_id"] in gains["dyn134p2"]))
    regress134 = load("dyn-134-phase2-regression.csv")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    lost134 = exact_ids(regress134, "part_id", "before_status") - exact_ids(
        regress134, "part_id", "after_status")
    add("dyn134p2_regression", src134r, "regression measured (summary)",
        sum134["regression_sample_parts"], len(regress134))
    add("dyn134p2_regression", src134r, "regression lost derived from statuses (summary)",
        sum134["regression_lost"], len(lost134))
    add("dyn134p2_regression", src134r, "regression before exact_ok derived from statuses (summary)",
        sum134["regression_before_exact"],
        sum(row["before_status"] == EXACT for row in regress134))
    add("dyn134p2_regression", src134r, "regression after exact_ok derived from statuses (summary)",
        sum134["regression_after_exact"],
        sum(row["after_status"] == EXACT for row in regress134))
    add("dyn134p2_remainder_join_dyn308", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder population minus measured (dyn-308 claimed)",
        DYN308_REMAINDER["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    for label, pool in (("gained", gains), ("anchored", anchored), ("cohort", cohorts)):
        for first, second in combinations(ORDER, 2):
            add(f"overlap_{label}",
                "per-part CSVs of dyn126/dyn128p2/dyn131p2/dyn134p2",
                f"{label} overlap {first} x {second} (dyn-308 claimed)",
                0, len(pool[first] & pool[second]))

    union_causal = set().union(*gains.values())
    union_anchored = set().union(*anchored.values())
    causal_total = baseline_exact + len(union_causal)
    anchored_total = baseline_exact + len(union_anchored)
    total_src = "dyn-125-dev-parts.csv;per-part CSVs of the four tickets"
    add("total_join_dyn308", total_src,
        "causal union size equals sum of per-ticket gains (disjointness)",
        sum(len(gains[t]) for t in ORDER), len(union_causal))
    add("total_join_dyn308", total_src,
        "anchored union size equals sum of per-ticket anchored gains (disjointness)",
        sum(len(anchored[t]) for t in ORDER), len(union_anchored))
    add("total_join_dyn308", total_src, "causal sum baseline + gains (dyn-308 claimed)",
        DYN308_CAUSAL_TOTAL, causal_total)
    add("total_join_dyn308", total_src, "causal components (dyn-308 claimed)",
        "530 + 6 + 23 + 2 + 2",
        " + ".join(str(v) for v in [baseline_exact] + [len(gains[t]) for t in ORDER]))
    add("total_join_dyn308", total_src, "anchored sum baseline + anchored gains (dyn-308 claimed)",
        DYN308_ANCHORED_TOTAL, anchored_total)
    add("total_join_dyn308", total_src, "anchored components (dyn-308 claimed)",
        "530 + 10 + 34 + 3 + 2",
        " + ".join(str(v) for v in [baseline_exact] + [len(anchored[t]) for t in ORDER]))
    add("total_join_dyn308", total_src,
        "intervening components anchored minus causal (dyn-308 claimed)",
        "16 = 4 + 11 + 1 + 0",
        f"{anchored_total - causal_total} = "
        + " + ".join(str(len(anchored[t]) - len(gains[t])) for t in ORDER))
    add("total_join_dyn308", total_src, "reconciliation interval (dyn-308 claimed)",
        f"[{DYN308_CAUSAL_TOTAL}, {DYN308_ANCHORED_TOTAL}]",
        f"[{causal_total}, {anchored_total}]")
    add("total", total_src, "causal gains that were exact_ok in dyn-125 (must be 0)",
        0, sum(anchor[part_id]["status"] == EXACT for part_id in union_causal))
    add("total", total_src, "anchored gains that were exact_ok in dyn-125 (must be 0)",
        0, sum(anchor[part_id]["status"] == EXACT for part_id in union_anchored))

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
    print(f"baseline {baseline_exact}/{len(anchor_rows)}; "
          f"causal {[len(gains[t]) for t in ORDER]} sum {causal_total}; "
          f"anchored {[len(anchored[t]) for t in ORDER]} sum {anchored_total}; "
          f"interval [{causal_total}, {anchored_total}] (accounting spread, not a rerun)")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
