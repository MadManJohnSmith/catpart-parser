#!/usr/bin/env python3
"""dyn-477: fresh recount of dyn-465 from dyn-125/126/128p2/131p2/134p2.

Every gain/loss below is rebuilt row by row from a single before/after
status pair: exact_ok on the after side only means gained, on the
before side only means lost, on both means kept, on neither means
still failing.  A gain anchored to dyn-125 is an after-exact id that
is absent from the dyn-125 exact set.  Flag columns in the source
files (outcome, gained_*, movement) are never used to build a set;
they are only compared against the rebuilt sets.  The numbers dyn-465
published (124 checks, baseline 530/1381, causal 6/23/2/2, anchored
10/34/3/2, interval [563, 579]) appear here solely as the expected
side of join checks.  This script reads no dyn-465/dyn-450 artefact
at runtime, reuses none of their aggregates as an input, reads no
STEP/JSONL payload, opens no held-out v2 and claims no rerun rate.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-477-dyn465-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
OK = "exact_ok"

# dyn-465 headline claims, expected side only.
CLAIM = {
    "baseline_ok": 530,
    "parts": 1381,
    "populations": {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298},
    "causal": {"126": 6, "128p2": 23, "131p2": 2, "134p2": 2},
    "anchored": {"126": 10, "128p2": 34, "131p2": 3, "134p2": 2},
    "gap": {"126": 4, "128p2": 11, "131p2": 1, "134p2": 0},
    "rest126": 211,
    "rest134": 199,
    "reg126_lost": 0,
    "before_edge134": 3,
    "band_no_closed134": 1,
    "low": 563,
    "high": 579,
}
ORDER = ("126", "128p2", "131p2", "134p2")


def read(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def kpis(name: str) -> dict[str, str]:
    return {r["metric"]: r["value"] for r in read(name)}


def split_pair(rows, id_col, before_col, after_col):
    """Four disjoint id sets from the before/after status pair alone."""
    gained, lost, kept, failing = set(), set(), set(), set()
    for r in rows:
        was = r[before_col] == OK
        now = r[after_col] == OK
        ident = r[id_col]
        if now and not was:
            gained.add(ident)
        elif was and not now:
            lost.add(ident)
        elif was:
            kept.add(ident)
        else:
            failing.add(ident)
    return {"gained": gained, "lost": lost, "kept": kept, "failing": failing}


class Ledger:
    def __init__(self):
        self.rows = []

    def put(self, cat, src, what, expected, observed):
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:03d}",
            "category": cat,
            "source": src,
            "description": what,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--check", action="store_true", help="verify --out instead of writing it")
    args = ap.parse_args()
    L = Ledger()

    # --- dyn-125 anchor, rebuilt from its per-part status/cause columns.
    anchor = read("dyn-125-dev-parts.csv")
    anchor_status = {r["sha256"]: r["status"] for r in anchor}
    anchor_cause = {r["sha256"]: r["primary_cause"] for r in anchor}
    anchor_ok = {pid for pid, st in anchor_status.items() if st == OK}
    head125 = next(r for r in read("dyn-125-dev-summary.csv") if r["row"] == "all_dev_parts")
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    L.put("baseline", src125, "denominator (summary)", head125["denominator"], len(anchor))
    L.put("baseline", src125, "exact_ok count from status column (summary)", head125["exact_ok"], len(anchor_ok))
    L.put("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor), len(anchor_status))
    L.put("baseline_join_dyn465", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-465 claimed)", CLAIM["baseline_ok"], len(anchor_ok))
    L.put("baseline_join_dyn465", "dyn-125-dev-parts.csv", "total parts (dyn-465 claimed)", CLAIM["parts"], len(anchor))
    pop = {}
    for cause, want in CLAIM["populations"].items():
        pop[cause] = sum(1 for r in anchor if r["status"] == "emitter_refused" and r["primary_cause"] == cause)
        L.put("dyn125_population_join_dyn465", "dyn-125-dev-parts.csv",
              f"dyn-125 emitter_refused population {cause} (dyn-465 claimed)", want, pop[cause])

    # --- source summaries, read once.
    sum126 = {r["population"]: r for r in read("dyn-126-summary.csv")}
    sum128 = kpis("dyn-128-phase2-summary.csv")
    sum131 = kpis("dyn-131-phase2-summary.csv")
    sum134 = kpis("dyn-134-phase2-summary.csv")

    # --- cohorts and their rebuilt transitions.
    rows126_all = read("dyn-126-sample-parts.csv")
    rows126 = [r for r in rows126_all if r["population"] == "cohort_no_closed_shell"]
    rows128 = read("dyn-128-phase2-cohort.csv")
    rows131 = read("dyn-131-phase2-parts.csv")
    rows134 = read("dyn-134-phase2-cohort.csv")

    tr126 = split_pair(rows126, "sha256", "before_status", "after_status")
    tr128 = split_pair(rows128, "sha256", "same_base_before_status", "after_status")
    tr131 = split_pair(rows131, "sha256", "same_base_before_status", "after_status")
    tr134 = split_pair(rows134, "part_id", "before_status", "after_status")
    moves = {"126": tr126, "128p2": tr128, "131p2": tr131, "134p2": tr134}
    rows_of = {"126": rows126, "128p2": rows128, "131p2": rows131, "134p2": rows134}
    id_of = {"126": "sha256", "128p2": "sha256", "131p2": "sha256", "134p2": "part_id"}
    files_of = {
        "126": ("dyn-126-summary.csv", "dyn-126-sample-parts.csv"),
        "128p2": ("dyn-128-phase2-summary.csv", "dyn-128-phase2-cohort.csv"),
        "131p2": ("dyn-131-phase2-summary.csv", "dyn-131-phase2-parts.csv"),
        "134p2": ("dyn-134-phase2-summary.csv", "dyn-134-phase2-cohort.csv"),
    }
    # Anchored gains: after-exact ids outside the dyn-125 exact set.
    anchored = {}
    for key in ORDER:
        anchored[key] = {r[id_of[key]] for r in rows_of[key] if r["after_status"] == OK} - anchor_ok

    # Summary metric names per ticket: (measured, before, after, gained, lost).
    metric_names = {
        "126": ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        "128p2": ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok", "gained_vs_same_base", "lost_vs_same_base"),
        "131p2": ("target_parts", "same_base_before_exact_ok", "after_exact_ok", "gained_vs_same_base", "lost_vs_same_base"),
        "134p2": ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact", "cohort_gained_exact", "cohort_lost_exact"),
    }
    summaries = {"126": sum126["cohort_no_closed_shell"], "128p2": sum128, "131p2": sum131, "134p2": sum134}
    flag_spec = {
        "126": ("outcome", "gained_exact", "outcome=gained_exact flag"),
        "128p2": ("gained_vs_same_base", "1", "gained_vs_same_base flag"),
        "131p2": ("gained_vs_same_base", "1", "gained_vs_same_base flag"),
        "134p2": ("movement", "gained", "movement=gained flag"),
    }

    for key in ORDER:
        rows, mv, tab = rows_of[key], moves[key], summaries[key]
        sfile, pfile = files_of[key]
        src = f"{sfile};{pfile}"
        m_n, m_bef, m_aft, m_gain, m_lost = metric_names[key]
        L.put(f"dyn{key}_summary_join", src, "measured rows (summary)", tab[m_n], len(rows))
        L.put(f"dyn{key}_summary_join", src, "before exact_ok from status columns (summary)", tab[m_bef], len(mv["lost"]) + len(mv["kept"]))
        L.put(f"dyn{key}_summary_join", src, "after exact_ok from status columns (summary)", tab[m_aft], len(mv["gained"]) + len(mv["kept"]))
        L.put(f"dyn{key}_summary_join", src, "causal gained set size (summary)", tab[m_gain], len(mv["gained"]))
        L.put(f"dyn{key}_summary_join", src, "causal lost set size (summary)", tab[m_lost], len(mv["lost"]))
        fcol, fval, flabel = flag_spec[key]
        flagged = {r[id_of[key]] for r in rows if r[fcol] == fval}
        L.put(f"dyn{key}_flag_join", src, f"causal gained set equals {flabel} set (symmetric difference)", 0, len(mv["gained"] ^ flagged))
        L.put(f"dyn{key}_join_dyn465", src, "causal gained (dyn-465 claimed)", CLAIM["causal"][key], len(mv["gained"]))
        L.put(f"dyn{key}_join_dyn465", src, "anchored gained (dyn-465 claimed)", CLAIM["anchored"][key], len(anchored[key]))
        L.put(f"dyn{key}_join_dyn465", src, "anchored minus causal (intervening retained, dyn-465 claimed)", CLAIM["gap"][key], len(anchored[key]) - len(mv["gained"]))
        L.put(f"dyn{key}_anchor", "dyn-125-dev-parts.csv", "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(mv["gained"] & anchor_ok))
        L.put(f"dyn{key}_anchor", src, "cohort ids absent from dyn-125 parts file (must be 0)", 0,
              sum(1 for r in rows if r[id_of[key]] not in anchor_status))

    # --- dyn-126 remainder: kept/failing, anchor cause, regression sample.
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    coh126 = sum126["cohort_no_closed_shell"]
    L.put("dyn126_summary_join", src126, "retained exact from status columns (summary)", coh126["retained_exact"], len(tr126["kept"]))
    L.put("dyn126_summary_join", src126, "still failing from after_status (summary)", coh126["still_failing"], len(tr126["failing"]))
    L.put("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
          "cohort anchor primary_cause mismatches (must be 0)", 0,
          sum(1 for r in rows126 if anchor_cause[r["sha256"]] != "no-closed-shell"))
    reg126_rows = [r for r in rows126_all if r["population"] == "regression_exact_ok"]
    reg126 = split_pair(reg126_rows, "sha256", "before_status", "after_status")
    reg126_sum = sum126["regression_exact_ok"]
    L.put("dyn126_regression", src126, "regression measured rows (summary)", reg126_sum["sample_size"], len(reg126_rows))
    L.put("dyn126_regression", src126, "regression lost set size (summary)", reg126_sum["lost_exact"], len(reg126["lost"]))
    L.put("dyn126_regression_join_dyn465", "dyn-126-sample-parts.csv", "regression lost (dyn-465 claimed)", CLAIM["reg126_lost"], len(reg126["lost"]))
    L.put("dyn126_remainder_join_dyn465", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
          "unmeasured remainder of no-closed-shell population (dyn-465 claimed)", CLAIM["rest126"],
          pop["no-closed-shell"] - len(rows126))

    def reg_retained(key, sfile, rfile, tab):
        rows = read(rfile)
        src = f"{sfile};{rfile}"
        L.put(f"dyn{key}_regression", src, "regression measured rows (summary)", tab["regression_sample_parts"], len(rows))
        L.put(f"dyn{key}_regression", src, "regression lost from after_status (summary)", tab["regression_lost"],
              sum(1 for r in rows if r["after_status"] != OK))
        L.put(f"dyn{key}_regression", src, "regression retained flag count (summary)", tab["regression_retained"],
              sum(1 for r in rows if r["retained"] == "1"))
        L.put(f"dyn{key}_regression", rfile, "regression retained-flag mismatches vs after_status (must be 0)", 0,
              sum(1 for r in rows if (r["retained"] == "1") != (r["after_status"] == OK)))

    # --- dyn-128p2: anchor flags, dyn125_status agreement, D1 then D2 stages.
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    L.put("dyn128p2_summary_join", src128, "anchored gained set size (summary)", sum128["gained_vs_dyn125"], len(anchored["128p2"]))
    L.put("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
          len(anchored["128p2"] ^ {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}))
    L.put("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", sum128["dyn125_before_exact_ok"],
          sum(1 for r in rows128 if r["sha256"] in anchor_ok))
    L.put("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
          sum(1 for r in rows128 if r["dyn125_status"] != anchor_status[r["sha256"]]))
    L.put("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", sum128["d1_only_exact_ok"],
          sum(1 for r in rows128 if r["d1_only_status"] == OK))
    L.put("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", sum128["gained_d1_vs_same_base"],
          sum(1 for r in rows128 if r["same_base_before_status"] != OK and r["d1_only_status"] == OK))
    L.put("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", sum128["gained_d2_over_d1"],
          sum(1 for r in rows128 if r["d1_only_status"] != OK and r["after_status"] == OK))
    L.put("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", sum128["lost_d1_vs_same_base"],
          sum(1 for r in rows128 if r["same_base_before_status"] == OK and r["d1_only_status"] != OK))
    L.put("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", sum128["lost_d2_over_d1"],
          sum(1 for r in rows128 if r["d1_only_status"] == OK and r["after_status"] != OK))
    reg_retained("128p2", "dyn-128-phase2-summary.csv", "dyn-128-phase2-regression.csv", sum128)

    # --- dyn-131p2: anchor flags, validation_failed origin, subclusters.
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    L.put("dyn131p2_summary_join", src131, "anchored gained set size (summary)", sum131["gained_vs_dyn125"], len(anchored["131p2"]))
    L.put("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
          len(anchored["131p2"] ^ {r["sha256"] for r in rows131 if r["gained_vs_dyn125"] == "1"}))
    L.put("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
          "targets whose anchor status is validation_failed (derived)", len(rows131),
          sum(1 for r in rows131 if anchor_status[r["sha256"]] == "validation_failed"))
    L.put("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
          "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
          sum(1 for r in rows131 if r["dyn125_status"] != anchor_status[r["sha256"]]))
    L.put("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", sum131["target_kernel_invalid"],
          sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid"))
    L.put("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", sum131["target_open_shell"],
          sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges"))
    L.put("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", sum131["gained_kernel_invalid"],
          sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid" and r["sha256"] in tr131["gained"]))
    L.put("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", sum131["gained_open_shell"],
          sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges" and r["sha256"] in tr131["gained"]))
    reg_retained("131p2", "dyn-131-phase2-summary.csv", "dyn-131-phase2-regression.csv", sum131)

    # --- dyn-134p2: fit/cause columns, anchor causes, regression transitions.
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    L.put("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", sum134["cohort_retained_exact"], len(tr134["kept"]))
    L.put("dyn134p2_summary_join", src134, "still refused from after_status (summary)", sum134["cohort_still_refused"], len(tr134["failing"]))
    L.put("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", sum134["cohort_fit_complete"],
          sum(1 for r in rows134 if r["fit_complete"] == "1"))
    L.put("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", sum134["cohort_after_unfitted_faces"],
          sum(1 for r in rows134 if r["after_cause"] == "unfitted-faces"))
    L.put("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", sum134["cohort_after_timeouts"],
          sum(1 for r in rows134 if r["after_cause"].startswith("timeout")))
    L.put("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
          "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0,
          sum(1 for r in rows134 if r["dyn125_cause"] != anchor_cause[r["part_id"]]))
    L.put("dyn134p2_anchor_join_dyn465", "dyn-134-phase2-cohort.csv",
          "cohort rows with before_cause edge-spline-exceeded (dyn-465 claimed)", CLAIM["before_edge134"],
          sum(1 for r in rows134 if r["before_cause"] == "edge-spline-exceeded"))
    L.put("dyn134p2_anchor_join_dyn465", "dyn-134-phase2-cohort.csv",
          "causal gains with census_band no_closed_shell (dyn-465 claimed)", CLAIM["band_no_closed134"],
          sum(1 for r in rows134 if r["census_band"] == "no_closed_shell" and r["part_id"] in tr134["gained"]))
    reg134_rows = read("dyn-134-phase2-regression.csv")
    reg134 = split_pair(reg134_rows, "part_id", "before_status", "after_status")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    L.put("dyn134p2_regression", src134r, "regression measured rows (summary)", sum134["regression_sample_parts"], len(reg134_rows))
    L.put("dyn134p2_regression", src134r, "regression lost set size (summary)", sum134["regression_lost"], len(reg134["lost"]))
    L.put("dyn134p2_regression", src134r, "regression before exact_ok (summary)", sum134["regression_before_exact"],
          len(reg134["lost"]) + len(reg134["kept"]))
    L.put("dyn134p2_regression", src134r, "regression after exact_ok (summary)", sum134["regression_after_exact"],
          len(reg134["kept"]) + len(reg134["gained"]))
    L.put("dyn134p2_regression", src134r, "regression retained set size (summary)", sum134["regression_retained"], len(reg134["kept"]))
    L.put("dyn134p2_remainder_join_dyn465", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
          "unmeasured remainder of unfitted-faces population (dyn-465 claimed)", CLAIM["rest134"],
          pop["unfitted-faces"] - len(rows134))

    # --- pairwise overlaps of the rebuilt pools, then the totals.
    causal_pool = {k: moves[k]["gained"] for k in ORDER}
    cohort_pool = {k: {r[id_of[k]] for r in rows_of[k]} for k in ORDER}
    overlap_src = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for pool_name, pools in (("causal", causal_pool), ("anchored", anchored), ("cohort", cohort_pool)):
        for a, b in combinations(ORDER, 2):
            L.put(f"overlap_{pool_name}", overlap_src, f"{pool_name} overlap dyn{a} x dyn{b} (dyn-465 claimed)", 0,
                  len(pools[a] & pools[b]))
    causal_union = set().union(*causal_pool.values())
    anchored_union = set().union(*anchored.values())
    low = len(anchor_ok) + len(causal_union)
    high = len(anchor_ok) + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    L.put("total_join_dyn465", total_src, "causal union size equals sum of causal gains",
          sum(len(causal_pool[k]) for k in ORDER), len(causal_union))
    L.put("total_join_dyn465", total_src, "anchored union size equals sum of anchored gains",
          sum(len(anchored[k]) for k in ORDER), len(anchored_union))
    L.put("total_join_dyn465", total_src, "causal total baseline plus gains (dyn-465 claimed)", CLAIM["low"], low)
    L.put("total_join_dyn465", total_src, "anchored total baseline plus gains (dyn-465 claimed)", CLAIM["high"], high)
    L.put("total_join_dyn465", total_src, "intervening between anchors (anchored minus causal, dyn-465 claimed)",
          CLAIM["high"] - CLAIM["low"], high - low)
    L.put("total_join_dyn465", total_src, "reconciliation interval (dyn-465 claimed)",
          f"[{CLAIM['low']}, {CLAIM['high']}]", f"[{low}, {high}]")
    L.put("total", total_src, "causal gains already exact in anchor (must be 0)", 0, len(causal_union & anchor_ok))
    L.put("total", total_src, "anchored gains already exact in anchor (must be 0)", 0, len(anchored_union & anchor_ok))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as fh:
            committed = list(csv.DictReader(fh))
        if committed != L.rows:
            print(f"checks CSV differs from {args.out}; regenerate without --check", file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(L.rows)

    matched = sum(1 for r in L.rows if r["result"] == "MATCH")
    print(f"checks={len(L.rows)} matches={matched} mismatches={len(L.rows) - matched}")
    print(f"baseline {len(anchor_ok)}/{len(anchor)}; causal {[len(causal_pool[k]) for k in ORDER]} sum {low}; "
          f"anchored {[len(anchored[k]) for k in ORDER]} sum {high}; interval [{low}, {high}] (accounting spread, not a rerun)")
    return 0 if matched == len(L.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
