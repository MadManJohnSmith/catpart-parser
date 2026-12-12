#!/usr/bin/env python3
"""dyn-533: independent recount of dyn-522 from committed transition maps.

Each ticket is loaded by its own loader into a list of ``Step`` records
``(part_id, exact_before, exact_after)`` built solely from that ticket's
before/after status columns.  A single pass over the steps fills every
bucket (cohort, exact-before, exact-after, gained, lost, kept, stuck);
anchored gains are the exact-after bucket minus the dyn-125 exact set.
Flag columns are confronted with derived buckets, never used to fill
them.  The figures dyn-522 published (124 checks, baseline 530/1381,
causal 6/23/2/2, anchored 10/34/3/2, interval [563, 579]) appear only on
the expected side of join checks; no dyn-522 aggregate is read at
runtime, no corpus/STEP/JSONL payload is touched, held-out v2 is never
opened and no rerun rate is claimed.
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
OUT = DATA / "dyn-533-dyn522-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
EXACT = "exact_ok"
TICKETS = ("126", "128p2", "131p2", "134p2")

# Figures published by dyn-522, used only as the expected side of joins.
CLAIMED_BASELINE = 530
CLAIMED_TOTAL = 1381
CLAIMED_POPULATION = {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298}
CLAIMED_CAUSAL = {"126": 6, "128p2": 23, "131p2": 2, "134p2": 2}
CLAIMED_ANCHORED = {"126": 10, "128p2": 34, "131p2": 3, "134p2": 2}
CLAIMED_LOW = 563
CLAIMED_HIGH = 579


@dataclass(frozen=True)
class Step:
    part: str
    before_ok: bool
    after_ok: bool


def read_rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_kv(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_rows(name)}


def steps_from(rows, id_col, before_col, after_col) -> list[Step]:
    return [Step(row[id_col], row[before_col] == EXACT, row[after_col] == EXACT) for row in rows]


def bucketize(steps: list[Step]) -> dict[str, set[str]]:
    buckets = {name: set() for name in ("cohort", "before", "after", "gained", "lost", "kept", "stuck")}
    for step in steps:
        buckets["cohort"].add(step.part)
        if step.before_ok:
            buckets["before"].add(step.part)
        if step.after_ok:
            buckets["after"].add(step.part)
        if step.after_ok and not step.before_ok:
            buckets["gained"].add(step.part)
        elif step.before_ok and not step.after_ok:
            buckets["lost"].add(step.part)
        elif step.before_ok:
            buckets["kept"].add(step.part)
        else:
            buckets["stuck"].add(step.part)
    return buckets


class Ledger:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def check(self, category: str, source: str, description: str, expected, observed) -> None:
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })


def load_anchor():
    rows = read_rows("dyn-125-dev-parts.csv")
    status = {row["sha256"]: row["status"] for row in rows}
    cause = {row["sha256"]: row["primary_cause"] for row in rows}
    exact = {row["sha256"] for row in rows if row["status"] == EXACT}
    summary = next(row for row in read_rows("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts")
    return rows, status, cause, exact, summary


def load_126():
    sample = read_rows("dyn-126-sample-parts.csv")
    cohort = [row for row in sample if row["population"] == "cohort_no_closed_shell"]
    regression = [row for row in sample if row["population"] == "regression_exact_ok"]
    summaries = {row["population"]: row for row in read_rows("dyn-126-summary.csv")}
    return {
        "rows": cohort,
        "steps": steps_from(cohort, "sha256", "before_status", "after_status"),
        "reg_steps": steps_from(regression, "sha256", "before_status", "after_status"),
        "reg_rows": regression,
        "summary": summaries["cohort_no_closed_shell"],
        "reg_summary": summaries["regression_exact_ok"],
        "flagged": {row["sha256"] for row in cohort if row["outcome"] == "gained_exact"},
    }


def load_128():
    rows = read_rows("dyn-128-phase2-cohort.csv")
    return {
        "rows": rows,
        "steps": steps_from(rows, "sha256", "same_base_before_status", "after_status"),
        "summary": read_kv("dyn-128-phase2-summary.csv"),
        "flagged": {row["sha256"] for row in rows if row["gained_vs_same_base"] == "1"},
        "anchored_flagged": {row["sha256"] for row in rows if row["gained_vs_dyn125"] == "1"},
    }


def load_131():
    rows = read_rows("dyn-131-phase2-parts.csv")
    return {
        "rows": rows,
        "steps": steps_from(rows, "sha256", "same_base_before_status", "after_status"),
        "summary": read_kv("dyn-131-phase2-summary.csv"),
        "flagged": {row["sha256"] for row in rows if row["gained_vs_same_base"] == "1"},
        "anchored_flagged": {row["sha256"] for row in rows if row["gained_vs_dyn125"] == "1"},
    }


def load_134():
    rows = read_rows("dyn-134-phase2-cohort.csv")
    reg_rows = read_rows("dyn-134-phase2-regression.csv")
    return {
        "rows": rows,
        "steps": steps_from(rows, "part_id", "before_status", "after_status"),
        "reg_steps": steps_from(reg_rows, "part_id", "before_status", "after_status"),
        "reg_rows": reg_rows,
        "summary": read_kv("dyn-134-phase2-summary.csv"),
        "flagged": {row["part_id"] for row in rows if row["movement"] == "gained"},
    }


def core_checks(ledger, tag, source, buckets, summary, keys, flagged, anchor_exact, anchor_status):
    anchored = buckets["after"] - anchor_exact
    ledger.check(f"dyn{tag}_summary_join", source, "measured rows (summary)", summary[keys[0]], len(buckets["cohort"]))
    ledger.check(f"dyn{tag}_summary_join", source, "before exact_ok from status columns (summary)", summary[keys[1]], len(buckets["before"]))
    ledger.check(f"dyn{tag}_summary_join", source, "after exact_ok from status columns (summary)", summary[keys[2]], len(buckets["after"]))
    ledger.check(f"dyn{tag}_summary_join", source, "causal gained set size (summary)", summary[keys[3]], len(buckets["gained"]))
    ledger.check(f"dyn{tag}_summary_join", source, "causal lost set size (summary)", summary[keys[4]], len(buckets["lost"]))
    ledger.check(f"dyn{tag}_flag_join", source, "causal gained set equals flagged set (symmetric difference)", 0, len(buckets["gained"] ^ flagged))
    ledger.check(f"dyn{tag}_join_dyn522", source, "causal gained (dyn-522 claimed)", CLAIMED_CAUSAL[tag], len(buckets["gained"]))
    ledger.check(f"dyn{tag}_join_dyn522", source, "anchored gained (dyn-522 claimed)", CLAIMED_ANCHORED[tag], len(anchored))
    ledger.check(f"dyn{tag}_join_dyn522", source,
                 "anchored minus causal (intervening retained, dyn-522 claimed)",
                 CLAIMED_ANCHORED[tag] - CLAIMED_CAUSAL[tag], len(anchored) - len(buckets["gained"]))
    ledger.check(f"dyn{tag}_anchor", "dyn-125-dev-parts.csv",
                 "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(buckets["gained"] & anchor_exact))
    ledger.check(f"dyn{tag}_anchor", source, "cohort ids absent from dyn-125 parts file (must be 0)", 0,
                 sum(1 for pid in buckets["cohort"] if pid not in anchor_status))
    return anchored


def flag_regression_checks(ledger, tag, summary_file, reg_file, summary):
    rows = read_rows(reg_file)
    source = f"{summary_file};{reg_file}"
    ledger.check(f"dyn{tag}_regression", source, "regression measured rows (summary)",
                 summary["regression_sample_parts"], len(rows))
    ledger.check(f"dyn{tag}_regression", source, "regression lost from after_status (summary)",
                 summary["regression_lost"], sum(1 for row in rows if row["after_status"] != EXACT))
    ledger.check(f"dyn{tag}_regression", source, "regression retained flag count (summary)",
                 summary["regression_retained"], sum(1 for row in rows if row["retained"] == "1"))
    ledger.check(f"dyn{tag}_regression", reg_file,
                 "regression retained-flag mismatches vs after_status (must be 0)", 0,
                 sum(1 for row in rows if (row["retained"] == "1") != (row["after_status"] == EXACT)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="verify --out instead of writing it")
    args = parser.parse_args()

    ledger = Ledger()
    anchor_rows, anchor_status, anchor_cause, anchor_exact, head125 = load_anchor()
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    ledger.check("baseline", src125, "denominator (summary)", head125["denominator"], len(anchor_rows))
    ledger.check("baseline", src125, "exact_ok count from status column (summary)", head125["exact_ok"], len(anchor_exact))
    ledger.check("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor_rows), len(anchor_status))
    ledger.check("baseline_join_dyn522", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-522 claimed)", CLAIMED_BASELINE, len(anchor_exact))
    ledger.check("baseline_join_dyn522", "dyn-125-dev-parts.csv", "total parts (dyn-522 claimed)", CLAIMED_TOTAL, len(anchor_rows))
    populations = {}
    for cause_name in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces"):
        count = sum(1 for row in anchor_rows if row["status"] == "emitter_refused" and row["primary_cause"] == cause_name)
        populations[cause_name] = count
        ledger.check("dyn125_population_join_dyn522", "dyn-125-dev-parts.csv",
                     f"dyn-125 emitter_refused population {cause_name} (dyn-522 claimed)",
                     CLAIMED_POPULATION[cause_name], count)

    data126 = load_126()
    buckets126 = bucketize(data126["steps"])
    source126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    core_checks(ledger, "126", source126, buckets126, data126["summary"],
                ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
                data126["flagged"], anchor_exact, anchor_status)
    ledger.check("dyn126_summary_join", source126, "retained exact from status columns (summary)",
                 data126["summary"]["retained_exact"], len(buckets126["kept"]))
    ledger.check("dyn126_summary_join", source126, "still failing from after_status (summary)",
                 data126["summary"]["still_failing"], len(buckets126["stuck"]))
    ledger.check("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
                 "cohort anchor primary_cause mismatches (must be 0)", 0,
                 sum(1 for row in data126["rows"] if anchor_cause[row["sha256"]] != "no-closed-shell"))
    reg126 = bucketize(data126["reg_steps"])
    ledger.check("dyn126_regression", source126, "regression measured rows (summary)",
                 data126["reg_summary"]["sample_size"], len(data126["reg_rows"]))
    ledger.check("dyn126_regression", source126, "regression lost set size (summary)",
                 data126["reg_summary"]["lost_exact"], len(reg126["lost"]))
    ledger.check("dyn126_regression_join_dyn522", "dyn-126-sample-parts.csv",
                 "regression lost (dyn-522 claimed)", 0, len(reg126["lost"]))
    ledger.check("dyn126_remainder_join_dyn522", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
                 "unmeasured remainder of no-closed-shell population (dyn-522 claimed)", 211,
                 populations["no-closed-shell"] - len(data126["rows"]))

    data128 = load_128()
    buckets128 = bucketize(data128["steps"])
    source128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    anchored128 = core_checks(ledger, "128p2", source128, buckets128, data128["summary"],
                              ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok",
                               "gained_vs_same_base", "lost_vs_same_base"),
                              data128["flagged"], anchor_exact, anchor_status)
    ledger.check("dyn128p2_summary_join", source128, "anchored gained set size (summary)",
                 data128["summary"]["gained_vs_dyn125"], len(anchored128))
    ledger.check("dyn128p2_summary_join", source128,
                 "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
                 len(anchored128 ^ data128["anchored_flagged"]))
    ledger.check("dyn128p2_summary_join", source128, "anchor exact_ok rows in cohort (summary)",
                 data128["summary"]["dyn125_before_exact_ok"],
                 sum(1 for row in data128["rows"] if row["sha256"] in anchor_exact))
    ledger.check("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv",
                 "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
                 sum(1 for row in data128["rows"] if row["dyn125_status"] != anchor_status[row["sha256"]]))
    ledger.check("dyn128p2_summary_join", source128, "D1-only exact_ok from d1_only_status (summary)",
                 data128["summary"]["d1_only_exact_ok"],
                 sum(1 for row in data128["rows"] if row["d1_only_status"] == EXACT))
    ledger.check("dyn128p2_summary_join", source128, "D1 causal gained from status columns (summary)",
                 data128["summary"]["gained_d1_vs_same_base"],
                 sum(1 for row in data128["rows"] if row["same_base_before_status"] != EXACT and row["d1_only_status"] == EXACT))
    ledger.check("dyn128p2_summary_join", source128, "D2 gained over D1 from status columns (summary)",
                 data128["summary"]["gained_d2_over_d1"],
                 sum(1 for row in data128["rows"] if row["d1_only_status"] != EXACT and row["after_status"] == EXACT))
    ledger.check("dyn128p2_summary_join", source128, "D1 lost from status columns (summary)",
                 data128["summary"]["lost_d1_vs_same_base"],
                 sum(1 for row in data128["rows"] if row["same_base_before_status"] == EXACT and row["d1_only_status"] != EXACT))
    ledger.check("dyn128p2_summary_join", source128, "D2 lost from status columns (summary)",
                 data128["summary"]["lost_d2_over_d1"],
                 sum(1 for row in data128["rows"] if row["d1_only_status"] == EXACT and row["after_status"] != EXACT))
    flag_regression_checks(ledger, "128p2", "dyn-128-phase2-summary.csv", "dyn-128-phase2-regression.csv", data128["summary"])

    data131 = load_131()
    buckets131 = bucketize(data131["steps"])
    source131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    anchored131 = core_checks(ledger, "131p2", source131, buckets131, data131["summary"],
                              ("target_parts", "same_base_before_exact_ok", "after_exact_ok",
                               "gained_vs_same_base", "lost_vs_same_base"),
                              data131["flagged"], anchor_exact, anchor_status)
    ledger.check("dyn131p2_summary_join", source131, "anchored gained set size (summary)",
                 data131["summary"]["gained_vs_dyn125"], len(anchored131))
    ledger.check("dyn131p2_summary_join", source131,
                 "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
                 len(anchored131 ^ data131["anchored_flagged"]))
    ledger.check("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
                 "targets whose anchor status is validation_failed (derived)", len(data131["rows"]),
                 sum(1 for row in data131["rows"] if anchor_status[row["sha256"]] == "validation_failed"))
    ledger.check("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
                 "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
                 sum(1 for row in data131["rows"] if row["dyn125_status"] != anchor_status[row["sha256"]]))
    ledger.check("dyn131p2_summary_join", source131, "kernel-invalid targets from subcluster (summary)",
                 data131["summary"]["target_kernel_invalid"],
                 sum(1 for row in data131["rows"] if row["subcluster"] == "rule3-valid-kernel-invalid"))
    ledger.check("dyn131p2_summary_join", source131, "open-shell targets from subcluster (summary)",
                 data131["summary"]["target_open_shell"],
                 sum(1 for row in data131["rows"] if row["subcluster"] == "open-shell-3-free-edges"))
    ledger.check("dyn131p2_summary_join", source131, "kernel-invalid causal gains (summary)",
                 data131["summary"]["gained_kernel_invalid"],
                 sum(1 for row in data131["rows"] if row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in buckets131["gained"]))
    ledger.check("dyn131p2_summary_join", source131, "open-shell causal gains (summary)",
                 data131["summary"]["gained_open_shell"],
                 sum(1 for row in data131["rows"] if row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in buckets131["gained"]))
    flag_regression_checks(ledger, "131p2", "dyn-131-phase2-summary.csv", "dyn-131-phase2-regression.csv", data131["summary"])

    data134 = load_134()
    buckets134 = bucketize(data134["steps"])
    source134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    core_checks(ledger, "134p2", source134, buckets134, data134["summary"],
                ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact",
                 "cohort_gained_exact", "cohort_lost_exact"),
                data134["flagged"], anchor_exact, anchor_status)
    ledger.check("dyn134p2_summary_join", source134, "retained exact from status columns (summary)",
                 data134["summary"]["cohort_retained_exact"], len(buckets134["kept"]))
    ledger.check("dyn134p2_summary_join", source134, "still refused from after_status (summary)",
                 data134["summary"]["cohort_still_refused"], len(buckets134["stuck"]))
    ledger.check("dyn134p2_summary_join", source134, "fit-complete rows from fit_complete column (summary)",
                 data134["summary"]["cohort_fit_complete"],
                 sum(1 for row in data134["rows"] if row["fit_complete"] == "1"))
    ledger.check("dyn134p2_summary_join", source134, "after rows still at unfitted-faces (summary)",
                 data134["summary"]["cohort_after_unfitted_faces"],
                 sum(1 for row in data134["rows"] if row["after_cause"] == "unfitted-faces"))
    ledger.check("dyn134p2_summary_join", source134, "after timeout rows from after_cause (summary)",
                 data134["summary"]["cohort_after_timeouts"],
                 sum(1 for row in data134["rows"] if row["after_cause"].startswith("timeout")))
    ledger.check("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
                 "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0,
                 sum(1 for row in data134["rows"] if row["dyn125_cause"] != anchor_cause[row["part_id"]]))
    ledger.check("dyn134p2_anchor_join_dyn522", "dyn-134-phase2-cohort.csv",
                 "cohort rows with before_cause edge-spline-exceeded (dyn-522 claimed)", 3,
                 sum(1 for row in data134["rows"] if row["before_cause"] == "edge-spline-exceeded"))
    ledger.check("dyn134p2_anchor_join_dyn522", "dyn-134-phase2-cohort.csv",
                 "causal gains with census_band no_closed_shell (dyn-522 claimed)", 1,
                 sum(1 for row in data134["rows"] if row["census_band"] == "no_closed_shell" and row["part_id"] in buckets134["gained"]))
    reg134 = bucketize(data134["reg_steps"])
    source134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    ledger.check("dyn134p2_regression", source134r, "regression measured rows (summary)",
                 data134["summary"]["regression_sample_parts"], len(data134["reg_rows"]))
    ledger.check("dyn134p2_regression", source134r, "regression lost set size (summary)",
                 data134["summary"]["regression_lost"], len(reg134["lost"]))
    ledger.check("dyn134p2_regression", source134r, "regression before exact_ok (summary)",
                 data134["summary"]["regression_before_exact"], len(reg134["before"]))
    ledger.check("dyn134p2_regression", source134r, "regression after exact_ok (summary)",
                 data134["summary"]["regression_after_exact"], len(reg134["after"]))
    ledger.check("dyn134p2_regression", source134r, "regression retained set size (summary)",
                 data134["summary"]["regression_retained"], len(reg134["kept"]))
    ledger.check("dyn134p2_remainder_join_dyn522", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
                 "unmeasured remainder of unfitted-faces population (dyn-522 claimed)", 199,
                 populations["unfitted-faces"] - len(data134["rows"]))

    all_buckets = {"126": buckets126, "128p2": buckets128, "131p2": buckets131, "134p2": buckets134}
    gained_sets = {tag: all_buckets[tag]["gained"] for tag in TICKETS}
    anchored_sets = {tag: all_buckets[tag]["after"] - anchor_exact for tag in TICKETS}
    overlap_source = "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    pools = (
        ("causal", gained_sets),
        ("anchored", anchored_sets),
        ("cohort", {tag: all_buckets[tag]["cohort"] for tag in TICKETS}),
    )
    for label, pool in pools:
        for first, second in combinations(TICKETS, 2):
            ledger.check(f"overlap_{label}", overlap_source,
                         f"{label} overlap dyn{first} x dyn{second} (dyn-522 claimed)", 0,
                         len(pool[first] & pool[second]))

    gained_union = set().union(*gained_sets.values())
    anchored_union = set().union(*anchored_sets.values())
    low = len(anchor_exact) + len(gained_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    ledger.check("total_join_dyn522", total_source, "causal union size equals sum of causal gains",
                 sum(len(gained_sets[tag]) for tag in TICKETS), len(gained_union))
    ledger.check("total_join_dyn522", total_source, "anchored union size equals sum of anchored gains",
                 sum(len(anchored_sets[tag]) for tag in TICKETS), len(anchored_union))
    ledger.check("total_join_dyn522", total_source, "causal total baseline plus gains (dyn-522 claimed)", CLAIMED_LOW, low)
    ledger.check("total_join_dyn522", total_source, "anchored total baseline plus gains (dyn-522 claimed)", CLAIMED_HIGH, high)
    ledger.check("total_join_dyn522", total_source,
                 "intervening between anchors (anchored minus causal, dyn-522 claimed)",
                 CLAIMED_HIGH - CLAIMED_LOW, high - low)
    ledger.check("total_join_dyn522", total_source, "reconciliation interval (dyn-522 claimed)",
                 f"[{CLAIMED_LOW}, {CLAIMED_HIGH}]", f"[{low}, {high}]")
    ledger.check("total", total_source, "causal gains already exact in anchor (must be 0)", 0,
                 len(gained_union & anchor_exact))
    ledger.check("total", total_source, "anchored gains already exact in anchor (must be 0)", 0,
                 len(anchored_union & anchor_exact))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != ledger.rows:
            print(f"checks CSV differs from {args.out}; regenerate without --check", file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(ledger.rows)

    matched = sum(1 for row in ledger.rows if row["result"] == "MATCH")
    print(f"checks={len(ledger.rows)} matches={matched} mismatches={len(ledger.rows) - matched}")
    print(f"baseline {len(anchor_exact)}/{len(anchor_rows)}; "
          f"causal {[len(gained_sets[tag]) for tag in TICKETS]} sum {low}; "
          f"anchored {[len(anchored_sets[tag]) for tag in TICKETS]} sum {high}; "
          f"interval [{low}, {high}] (accounting spread, not a rerun)")
    return 0 if matched == len(ledger.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
