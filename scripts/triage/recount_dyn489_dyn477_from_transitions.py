#!/usr/bin/env python3
"""dyn-489: independent recount of dyn-477 from committed transitions only.

Each cohort row is turned into an ``id -> (was_exact, is_exact)`` map
built purely from its before/after status pair.  Won/lost/kept/stuck
pools are then filtered out of that map, and an anchored gain is an
after-exact id outside the dyn-125 exact set.  Source flag columns
(outcome, gained_*, movement, retained) never build a pool; they are
only confronted with the filtered pools.  The figures dyn-477
published (124 checks, baseline 530/1381, causal 6/23/2/2, anchored
10/34/3/2, interval [563, 579]) sit on the expected side of join
checks only.  This script reads no dyn-477 artefact at runtime,
reuses none of its aggregates as an input, reads no STEP/JSONL
payload, opens no held-out v2 and claims no rerun rate.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-489-dyn477-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
EXACT = "exact_ok"

BASELINE_OK_CLAIMED = 530
PARTS_CLAIMED = 1381
POP_NO_CLOSED_CLAIMED = 311
POP_EDGE_CLAIMED = 134
POP_UNFITTED_CLAIMED = 298
CAUSAL_126 = 6
CAUSAL_128 = 23
CAUSAL_131 = 2
CAUSAL_134 = 2
ANCHORED_126 = 10
ANCHORED_128 = 34
ANCHORED_131 = 3
ANCHORED_134 = 2
REST_126 = 211
REST_134 = 199
REG126_LOST = 0
BEFORE_EDGE_134 = 3
BAND_NO_CLOSED_134 = 1
LOW_CLAIMED = 563
HIGH_CLAIMED = 579


def load_rows(name):
    with (DATA / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_kv(name):
    return {row["metric"]: row["value"] for row in load_rows(name)}


def transition_map(rows, id_col, before_col, after_col):
    """Map part id to its (was_exact, is_exact) pair from status columns."""
    return {
        row[id_col]: (row[before_col] == EXACT, row[after_col] == EXACT)
        for row in rows
    }


def pools_of(pairs):
    won = {pid for pid, (was, now) in pairs.items() if now and not was}
    lost = {pid for pid, (was, now) in pairs.items() if was and not now}
    kept = {pid for pid, (was, now) in pairs.items() if was and now}
    stuck = {pid for pid, (was, now) in pairs.items() if not was and not now}
    return won, lost, kept, stuck


def anchored_of(rows, id_col, anchor_ok):
    return {row[id_col] for row in rows if row["after_status"] == EXACT} - anchor_ok


class Checks:
    def __init__(self):
        self.rows = []

    def add(self, category, source, description, expected, observed):
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:03d}",
                "category": category,
                "source": source,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )


def core_checks(out, tag, src, summary, names, pools, anchored, claimed_causal,
                claimed_anchored, flagged, ids, anchor_ok, anchor_status):
    won, lost, kept, _stuck = pools
    n_name, before_name, after_name, gained_name, lost_name = names
    out.add(f"dyn{tag}_summary_join", src, "measured rows (summary)", summary[n_name], len(ids))
    out.add(f"dyn{tag}_summary_join", src, "before exact_ok from status columns (summary)",
            summary[before_name], len(lost) + len(kept))
    out.add(f"dyn{tag}_summary_join", src, "after exact_ok from status columns (summary)",
            summary[after_name], len(won) + len(kept))
    out.add(f"dyn{tag}_summary_join", src, "causal gained set size (summary)", summary[gained_name], len(won))
    out.add(f"dyn{tag}_summary_join", src, "causal lost set size (summary)", summary[lost_name], len(lost))
    out.add(f"dyn{tag}_flag_join", src,
            "causal gained set equals flagged set (symmetric difference)", 0, len(won ^ flagged))
    out.add(f"dyn{tag}_join_dyn477", src, "causal gained (dyn-477 claimed)", claimed_causal, len(won))
    out.add(f"dyn{tag}_join_dyn477", src, "anchored gained (dyn-477 claimed)", claimed_anchored, len(anchored))
    out.add(f"dyn{tag}_join_dyn477", src,
            "anchored minus causal (intervening retained, dyn-477 claimed)",
            claimed_anchored - claimed_causal, len(anchored) - len(won))
    out.add(f"dyn{tag}_anchor", "dyn-125-dev-parts.csv",
            "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(won & anchor_ok))
    out.add(f"dyn{tag}_anchor", src,
            "cohort ids absent from dyn-125 parts file (must be 0)", 0,
            sum(1 for pid in ids if pid not in anchor_status))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="verify --out instead of writing it")
    args = parser.parse_args()
    out = Checks()

    anchor_rows = load_rows("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_ok = {pid for pid, status in anchor_status.items() if status == EXACT}
    head125 = next(r for r in load_rows("dyn-125-dev-summary.csv") if r["row"] == "all_dev_parts")
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    out.add("baseline", src125, "denominator (summary)", head125["denominator"], len(anchor_rows))
    out.add("baseline", src125, "exact_ok count from status column (summary)",
            head125["exact_ok"], len(anchor_ok))
    out.add("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count",
            len(anchor_rows), len(anchor_status))
    out.add("baseline_join_dyn477", "dyn-125-dev-parts.csv",
            "baseline exact_ok (dyn-477 claimed)", BASELINE_OK_CLAIMED, len(anchor_ok))
    out.add("baseline_join_dyn477", "dyn-125-dev-parts.csv",
            "total parts (dyn-477 claimed)", PARTS_CLAIMED, len(anchor_rows))
    pop_no_closed = sum(1 for r in anchor_rows
                         if r["status"] == "emitter_refused" and r["primary_cause"] == "no-closed-shell")
    pop_edge = sum(1 for r in anchor_rows
                   if r["status"] == "emitter_refused" and r["primary_cause"] == "edge-spline-exceeded")
    pop_unfitted = sum(1 for r in anchor_rows
                       if r["status"] == "emitter_refused" and r["primary_cause"] == "unfitted-faces")
    out.add("dyn125_population_join_dyn477", "dyn-125-dev-parts.csv",
            "dyn-125 emitter_refused population no-closed-shell (dyn-477 claimed)",
            POP_NO_CLOSED_CLAIMED, pop_no_closed)
    out.add("dyn125_population_join_dyn477", "dyn-125-dev-parts.csv",
            "dyn-125 emitter_refused population edge-spline-exceeded (dyn-477 claimed)",
            POP_EDGE_CLAIMED, pop_edge)
    out.add("dyn125_population_join_dyn477", "dyn-125-dev-parts.csv",
            "dyn-125 emitter_refused population unfitted-faces (dyn-477 claimed)",
            POP_UNFITTED_CLAIMED, pop_unfitted)

    sum126_rows = {row["population"]: row for row in load_rows("dyn-126-summary.csv")}
    sum128 = load_kv("dyn-128-phase2-summary.csv")
    sum131 = load_kv("dyn-131-phase2-summary.csv")
    sum134 = load_kv("dyn-134-phase2-summary.csv")

    all126 = load_rows("dyn-126-sample-parts.csv")
    rows126 = [r for r in all126 if r["population"] == "cohort_no_closed_shell"]
    rows128 = load_rows("dyn-128-phase2-cohort.csv")
    rows131 = load_rows("dyn-131-phase2-parts.csv")
    rows134 = load_rows("dyn-134-phase2-cohort.csv")

    pools126 = pools_of(transition_map(rows126, "sha256", "before_status", "after_status"))
    pools128 = pools_of(transition_map(rows128, "sha256", "same_base_before_status", "after_status"))
    pools131 = pools_of(transition_map(rows131, "sha256", "same_base_before_status", "after_status"))
    pools134 = pools_of(transition_map(rows134, "part_id", "before_status", "after_status"))

    anchored126 = anchored_of(rows126, "sha256", anchor_ok)
    anchored128 = anchored_of(rows128, "sha256", anchor_ok)
    anchored131 = anchored_of(rows131, "sha256", anchor_ok)
    anchored134 = anchored_of(rows134, "part_id", anchor_ok)

    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    core_checks(
        out, "126", src126, sum126_rows["cohort_no_closed_shell"],
        ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        pools126, anchored126, CAUSAL_126, ANCHORED_126,
        {r["sha256"] for r in rows126 if r["outcome"] == "gained_exact"},
        [r["sha256"] for r in rows126], anchor_ok, anchor_status,
    )
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    core_checks(
        out, "128p2", src128, sum128,
        ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok",
         "gained_vs_same_base", "lost_vs_same_base"),
        pools128, anchored128, CAUSAL_128, ANCHORED_128,
        {r["sha256"] for r in rows128 if r["gained_vs_same_base"] == "1"},
        [r["sha256"] for r in rows128], anchor_ok, anchor_status,
    )
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    core_checks(
        out, "131p2", src131, sum131,
        ("target_parts", "same_base_before_exact_ok", "after_exact_ok",
         "gained_vs_same_base", "lost_vs_same_base"),
        pools131, anchored131, CAUSAL_131, ANCHORED_131,
        {r["sha256"] for r in rows131 if r["gained_vs_same_base"] == "1"},
        [r["sha256"] for r in rows131], anchor_ok, anchor_status,
    )
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    core_checks(
        out, "134p2", src134, sum134,
        ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact",
         "cohort_gained_exact", "cohort_lost_exact"),
        pools134, anchored134, CAUSAL_134, ANCHORED_134,
        {r["part_id"] for r in rows134 if r["movement"] == "gained"},
        [r["part_id"] for r in rows134], anchor_ok, anchor_status,
    )

    coh126 = sum126_rows["cohort_no_closed_shell"]
    out.add("dyn126_summary_join", src126, "retained exact from status columns (summary)",
            coh126["retained_exact"], len(pools126[2]))
    out.add("dyn126_summary_join", src126, "still failing from after_status (summary)",
            coh126["still_failing"], len(pools126[3]))
    out.add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
            "cohort anchor primary_cause mismatches (must be 0)", 0,
            sum(1 for r in rows126 if anchor_cause[r["sha256"]] != "no-closed-shell"))
    reg126_rows = [r for r in all126 if r["population"] == "regression_exact_ok"]
    reg126_pools = pools_of(transition_map(reg126_rows, "sha256", "before_status", "after_status"))
    reg126_sum = sum126_rows["regression_exact_ok"]
    out.add("dyn126_regression", src126, "regression measured rows (summary)",
            reg126_sum["sample_size"], len(reg126_rows))
    out.add("dyn126_regression", src126, "regression lost set size (summary)",
            reg126_sum["lost_exact"], len(reg126_pools[1]))
    out.add("dyn126_regression_join_dyn477", "dyn-126-sample-parts.csv",
            "regression lost (dyn-477 claimed)", REG126_LOST, len(reg126_pools[1]))
    out.add("dyn126_remainder_join_dyn477", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
            "unmeasured remainder of no-closed-shell population (dyn-477 claimed)",
            REST_126, pop_no_closed - len(rows126))

    def retained_regression(tag, summary_file, reg_file, tab):
        rows = load_rows(reg_file)
        src = f"{summary_file};{reg_file}"
        out.add(f"dyn{tag}_regression", src, "regression measured rows (summary)",
                tab["regression_sample_parts"], len(rows))
        out.add(f"dyn{tag}_regression", src, "regression lost from after_status (summary)",
                tab["regression_lost"], sum(1 for r in rows if r["after_status"] != EXACT))
        out.add(f"dyn{tag}_regression", src, "regression retained flag count (summary)",
                tab["regression_retained"], sum(1 for r in rows if r["retained"] == "1"))
        out.add(f"dyn{tag}_regression", reg_file,
                "regression retained-flag mismatches vs after_status (must be 0)", 0,
                sum(1 for r in rows if (r["retained"] == "1") != (r["after_status"] == EXACT)))

    out.add("dyn128p2_summary_join", src128, "anchored gained set size (summary)",
            sum128["gained_vs_dyn125"], len(anchored128))
    out.add("dyn128p2_summary_join", src128,
            "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
            len(anchored128 ^ {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}))
    out.add("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)",
            sum128["dyn125_before_exact_ok"], sum(1 for r in rows128 if r["sha256"] in anchor_ok))
    out.add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv",
            "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
            sum(1 for r in rows128 if r["dyn125_status"] != anchor_status[r["sha256"]]))
    out.add("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)",
            sum128["d1_only_exact_ok"], sum(1 for r in rows128 if r["d1_only_status"] == EXACT))
    out.add("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)",
            sum128["gained_d1_vs_same_base"],
            sum(1 for r in rows128 if r["same_base_before_status"] != EXACT and r["d1_only_status"] == EXACT))
    out.add("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)",
            sum128["gained_d2_over_d1"],
            sum(1 for r in rows128 if r["d1_only_status"] != EXACT and r["after_status"] == EXACT))
    out.add("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)",
            sum128["lost_d1_vs_same_base"],
            sum(1 for r in rows128 if r["same_base_before_status"] == EXACT and r["d1_only_status"] != EXACT))
    out.add("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)",
            sum128["lost_d2_over_d1"],
            sum(1 for r in rows128 if r["d1_only_status"] == EXACT and r["after_status"] != EXACT))
    retained_regression("128p2", "dyn-128-phase2-summary.csv", "dyn-128-phase2-regression.csv", sum128)

    out.add("dyn131p2_summary_join", src131, "anchored gained set size (summary)",
            sum131["gained_vs_dyn125"], len(anchored131))
    out.add("dyn131p2_summary_join", src131,
            "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
            len(anchored131 ^ {r["sha256"] for r in rows131 if r["gained_vs_dyn125"] == "1"}))
    out.add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
            "targets whose anchor status is validation_failed (derived)", len(rows131),
            sum(1 for r in rows131 if anchor_status[r["sha256"]] == "validation_failed"))
    out.add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
            "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
            sum(1 for r in rows131 if r["dyn125_status"] != anchor_status[r["sha256"]]))
    out.add("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)",
            sum131["target_kernel_invalid"],
            sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid"))
    out.add("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)",
            sum131["target_open_shell"],
            sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges"))
    out.add("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)",
            sum131["gained_kernel_invalid"],
            sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid" and r["sha256"] in pools131[0]))
    out.add("dyn131p2_summary_join", src131, "open-shell causal gains (summary)",
            sum131["gained_open_shell"],
            sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges" and r["sha256"] in pools131[0]))
    retained_regression("131p2", "dyn-131-phase2-summary.csv", "dyn-131-phase2-regression.csv", sum131)

    out.add("dyn134p2_summary_join", src134, "retained exact from status columns (summary)",
            sum134["cohort_retained_exact"], len(pools134[2]))
    out.add("dyn134p2_summary_join", src134, "still refused from after_status (summary)",
            sum134["cohort_still_refused"], len(pools134[3]))
    out.add("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)",
            sum134["cohort_fit_complete"], sum(1 for r in rows134 if r["fit_complete"] == "1"))
    out.add("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)",
            sum134["cohort_after_unfitted_faces"],
            sum(1 for r in rows134 if r["after_cause"] == "unfitted-faces"))
    out.add("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)",
            sum134["cohort_after_timeouts"],
            sum(1 for r in rows134 if r["after_cause"].startswith("timeout")))
    out.add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
            "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0,
            sum(1 for r in rows134 if r["dyn125_cause"] != anchor_cause[r["part_id"]]))
    out.add("dyn134p2_anchor_join_dyn477", "dyn-134-phase2-cohort.csv",
            "cohort rows with before_cause edge-spline-exceeded (dyn-477 claimed)",
            BEFORE_EDGE_134, sum(1 for r in rows134 if r["before_cause"] == "edge-spline-exceeded"))
    out.add("dyn134p2_anchor_join_dyn477", "dyn-134-phase2-cohort.csv",
            "causal gains with census_band no_closed_shell (dyn-477 claimed)",
            BAND_NO_CLOSED_134,
            sum(1 for r in rows134 if r["census_band"] == "no_closed_shell" and r["part_id"] in pools134[0]))
    reg134_rows = load_rows("dyn-134-phase2-regression.csv")
    reg134_pools = pools_of(transition_map(reg134_rows, "part_id", "before_status", "after_status"))
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    out.add("dyn134p2_regression", src134r, "regression measured rows (summary)",
            sum134["regression_sample_parts"], len(reg134_rows))
    out.add("dyn134p2_regression", src134r, "regression lost set size (summary)",
            sum134["regression_lost"], len(reg134_pools[1]))
    out.add("dyn134p2_regression", src134r, "regression before exact_ok (summary)",
            sum134["regression_before_exact"], len(reg134_pools[1]) + len(reg134_pools[2]))
    out.add("dyn134p2_regression", src134r, "regression after exact_ok (summary)",
            sum134["regression_after_exact"], len(reg134_pools[2]) + len(reg134_pools[0]))
    out.add("dyn134p2_regression", src134r, "regression retained set size (summary)",
            sum134["regression_retained"], len(reg134_pools[2]))
    out.add("dyn134p2_remainder_join_dyn477", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
            "unmeasured remainder of unfitted-faces population (dyn-477 claimed)",
            REST_134, pop_unfitted - len(rows134))

    tags = ("126", "128p2", "131p2", "134p2")
    won_pools = {"126": pools126[0], "128p2": pools128[0], "131p2": pools131[0], "134p2": pools134[0]}
    anchored_pools = {"126": anchored126, "128p2": anchored128, "131p2": anchored131, "134p2": anchored134}
    cohort_pools = {
        "126": {r["sha256"] for r in rows126},
        "128p2": {r["sha256"] for r in rows128},
        "131p2": {r["sha256"] for r in rows131},
        "134p2": {r["part_id"] for r in rows134},
    }
    overlap_src = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for pool_name, pools in (("causal", won_pools), ("anchored", anchored_pools), ("cohort", cohort_pools)):
        for first, second in combinations(tags, 2):
            out.add(f"overlap_{pool_name}", overlap_src,
                    f"{pool_name} overlap dyn{first} x dyn{second} (dyn-477 claimed)",
                    0, len(pools[first] & pools[second]))

    won_union = set().union(*won_pools.values())
    anchored_union = set().union(*anchored_pools.values())
    low = len(anchor_ok) + len(won_union)
    high = len(anchor_ok) + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    out.add("total_join_dyn477", total_src, "causal union size equals sum of causal gains",
            sum(len(won_pools[t]) for t in tags), len(won_union))
    out.add("total_join_dyn477", total_src, "anchored union size equals sum of anchored gains",
            sum(len(anchored_pools[t]) for t in tags), len(anchored_union))
    out.add("total_join_dyn477", total_src, "causal total baseline plus gains (dyn-477 claimed)",
            LOW_CLAIMED, low)
    out.add("total_join_dyn477", total_src, "anchored total baseline plus gains (dyn-477 claimed)",
            HIGH_CLAIMED, high)
    out.add("total_join_dyn477", total_src,
            "intervening between anchors (anchored minus causal, dyn-477 claimed)",
            HIGH_CLAIMED - LOW_CLAIMED, high - low)
    out.add("total_join_dyn477", total_src, "reconciliation interval (dyn-477 claimed)",
            f"[{LOW_CLAIMED}, {HIGH_CLAIMED}]", f"[{low}, {high}]")
    out.add("total", total_src, "causal gains already exact in anchor (must be 0)",
            0, len(won_union & anchor_ok))
    out.add("total", total_src, "anchored gains already exact in anchor (must be 0)",
            0, len(anchored_union & anchor_ok))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as fh:
            committed = list(csv.DictReader(fh))
        if committed != out.rows:
            print(f"checks CSV differs from {args.out}; regenerate without --check", file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(out.rows)

    matched = sum(1 for row in out.rows if row["result"] == "MATCH")
    print(f"checks={len(out.rows)} matches={matched} mismatches={len(out.rows) - matched}")
    print(f"baseline {len(anchor_ok)}/{len(anchor_rows)}; causal {[len(won_pools[t]) for t in tags]} sum {low}; "
          f"anchored {[len(anchored_pools[t]) for t in tags]} sum {high}; interval [{low}, {high}] (accounting spread, not a rerun)")
    return 0 if matched == len(out.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
