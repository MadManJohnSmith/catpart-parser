#!/usr/bin/env python3
"""dyn-509: independent recount of dyn-489 from committed transitions only.

For every ticket the script first builds an ``id -> (before, after)``
transition map from the before/after status columns of that ticket,
then derives before/after exact sets and, by set difference, the
causal gained/lost sets.  An anchored gain is an after-exact id that
is absent from the dyn-125 exact set.  Flag columns shipped inside
the per-part files (outcome, gained_*, movement, retained) never
build a set; they are only confronted with the derived sets.  The
figures dyn-489 published (124 checks, baseline 530/1381, causal
6/23/2/2, anchored 10/34/3/2, interval [563, 579]) appear solely on
the expected side of join checks.  No dyn-489 aggregate is read at
runtime, no STEP/JSONL payload is touched, held-out v2 is never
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
OUT = DATA / "dyn-509-dyn489-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
OK = "exact_ok"

BASELINE_OK_489 = 530
PARTS_489 = 1381
POP_NO_CLOSED_489 = 311
POP_EDGE_489 = 134
POP_UNFITTED_489 = 298
CAUSAL_489 = {"126": 6, "128p2": 23, "131p2": 2, "134p2": 2}
ANCHORED_489 = {"126": 10, "128p2": 34, "131p2": 3, "134p2": 2}
REST_126_489 = 211
REST_134_489 = 199
REG126_LOST_489 = 0
BEFORE_EDGE_134_489 = 3
BAND_NO_CLOSED_134_489 = 1
LOW_489 = 563
HIGH_489 = 579
TAGS = ("126", "128p2", "131p2", "134p2")


def read_rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_kv(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_rows(name)}


@dataclass
class Transitions:
    cohort: set[str]
    before_exact: set[str]
    after_exact: set[str]

    @property
    def gained(self) -> set[str]:
        return self.after_exact - self.before_exact

    @property
    def lost(self) -> set[str]:
        return self.before_exact - self.after_exact

    @property
    def kept(self) -> set[str]:
        return self.before_exact & self.after_exact

    @property
    def stuck(self) -> set[str]:
        return self.cohort - self.before_exact - self.after_exact

    def anchored(self, anchor_exact: set[str]) -> set[str]:
        return self.after_exact - anchor_exact


def build_transitions(
    rows: list[dict[str, str]], id_col: str, before_col: str, after_col: str
) -> Transitions:
    transitions = {
        row[id_col]: (row[before_col] == OK, row[after_col] == OK) for row in rows
    }
    return Transitions(
        cohort=set(transitions),
        before_exact={pid for pid, pair in transitions.items() if pair[0]},
        after_exact={pid for pid, pair in transitions.items() if pair[1]},
    )


class Ledger:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, source: str, description: str, expected, observed) -> None:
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


@dataclass
class TicketSpec:
    tag: str
    source: str
    rows: list[dict[str, str]]
    transitions: Transitions
    summary: dict[str, str]
    keys: tuple[str, str, str, str, str]
    flag_ids: set[str]


def core_section(ledger: Ledger, spec: TicketSpec, anchor_exact: set[str], anchor_status: dict) -> None:
    tag = spec.tag
    trans = spec.transitions
    measured_key, before_key, after_key, gained_key, lost_key = spec.keys
    anchored = trans.anchored(anchor_exact)
    ledger.add(f"dyn{tag}_summary_join", spec.source, "measured rows (summary)",
               spec.summary[measured_key], len(trans.cohort))
    ledger.add(f"dyn{tag}_summary_join", spec.source,
               "before exact_ok from status columns (summary)",
               spec.summary[before_key], len(trans.before_exact))
    ledger.add(f"dyn{tag}_summary_join", spec.source,
               "after exact_ok from status columns (summary)",
               spec.summary[after_key], len(trans.after_exact))
    ledger.add(f"dyn{tag}_summary_join", spec.source,
               "causal gained set size (summary)", spec.summary[gained_key], len(trans.gained))
    ledger.add(f"dyn{tag}_summary_join", spec.source,
               "causal lost set size (summary)", spec.summary[lost_key], len(trans.lost))
    ledger.add(f"dyn{tag}_flag_join", spec.source,
               "causal gained set equals flagged set (symmetric difference)",
               0, len(trans.gained ^ spec.flag_ids))
    ledger.add(f"dyn{tag}_join_dyn489", spec.source, "causal gained (dyn-489 claimed)",
               CAUSAL_489[tag], len(trans.gained))
    ledger.add(f"dyn{tag}_join_dyn489", spec.source, "anchored gained (dyn-489 claimed)",
               ANCHORED_489[tag], len(anchored))
    ledger.add(f"dyn{tag}_join_dyn489", spec.source,
               "anchored minus causal (intervening retained, dyn-489 claimed)",
               ANCHORED_489[tag] - CAUSAL_489[tag], len(anchored) - len(trans.gained))
    ledger.add(f"dyn{tag}_anchor", "dyn-125-dev-parts.csv",
               "causal gains already exact_ok in dyn-125 anchor (must be 0)",
               0, len(trans.gained & anchor_exact))
    ledger.add(f"dyn{tag}_anchor", spec.source,
               "cohort ids absent from dyn-125 parts file (must be 0)",
               0, sum(1 for pid in trans.cohort if pid not in anchor_status))


def retained_flag_section(ledger: Ledger, tag: str, summary_file: str, reg_file: str, summary: dict) -> None:
    rows = read_rows(reg_file)
    source = f"{summary_file};{reg_file}"
    ledger.add(f"dyn{tag}_regression", source, "regression measured rows (summary)",
               summary["regression_sample_parts"], len(rows))
    ledger.add(f"dyn{tag}_regression", source, "regression lost from after_status (summary)",
               summary["regression_lost"], sum(1 for row in rows if row["after_status"] != OK))
    ledger.add(f"dyn{tag}_regression", source, "regression retained flag count (summary)",
               summary["regression_retained"], sum(1 for row in rows if row["retained"] == "1"))
    ledger.add(f"dyn{tag}_regression", reg_file,
               "regression retained-flag mismatches vs after_status (must be 0)",
               0, sum(1 for row in rows if (row["retained"] == "1") != (row["after_status"] == OK)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="verify --out instead of writing it")
    args = parser.parse_args()
    ledger = Ledger()

    anchor_rows = read_rows("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in anchor_status.items() if status == OK}
    head125 = next(row for row in read_rows("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts")
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    ledger.add("baseline", src125, "denominator (summary)",
               head125["denominator"], len(anchor_rows))
    ledger.add("baseline", src125, "exact_ok count from status column (summary)",
               head125["exact_ok"], len(anchor_exact))
    ledger.add("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count",
               len(anchor_rows), len(anchor_status))
    ledger.add("baseline_join_dyn489", "dyn-125-dev-parts.csv",
               "baseline exact_ok (dyn-489 claimed)", BASELINE_OK_489, len(anchor_exact))
    ledger.add("baseline_join_dyn489", "dyn-125-dev-parts.csv",
               "total parts (dyn-489 claimed)", PARTS_489, len(anchor_rows))
    populations = {}
    for cause, claimed in (
        ("no-closed-shell", POP_NO_CLOSED_489),
        ("edge-spline-exceeded", POP_EDGE_489),
        ("unfitted-faces", POP_UNFITTED_489),
    ):
        count = sum(
            1 for row in anchor_rows
            if row["status"] == "emitter_refused" and row["primary_cause"] == cause
        )
        populations[cause] = count
        ledger.add("dyn125_population_join_dyn489", "dyn-125-dev-parts.csv",
                   f"dyn-125 emitter_refused population {cause} (dyn-489 claimed)",
                   claimed, count)

    summary126_rows = {row["population"]: row for row in read_rows("dyn-126-summary.csv")}
    summary128 = read_kv("dyn-128-phase2-summary.csv")
    summary131 = read_kv("dyn-131-phase2-summary.csv")
    summary134 = read_kv("dyn-134-phase2-summary.csv")

    sample126 = read_rows("dyn-126-sample-parts.csv")
    rows126 = [row for row in sample126 if row["population"] == "cohort_no_closed_shell"]
    rows128 = read_rows("dyn-128-phase2-cohort.csv")
    rows131 = read_rows("dyn-131-phase2-parts.csv")
    rows134 = read_rows("dyn-134-phase2-cohort.csv")

    specs = [
        TicketSpec(
            "126", "dyn-126-summary.csv;dyn-126-sample-parts.csv", rows126,
            build_transitions(rows126, "sha256", "before_status", "after_status"),
            summary126_rows["cohort_no_closed_shell"],
            ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
            {row["sha256"] for row in rows126 if row["outcome"] == "gained_exact"},
        ),
        TicketSpec(
            "128p2", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv", rows128,
            build_transitions(rows128, "sha256", "same_base_before_status", "after_status"),
            summary128,
            ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok",
             "gained_vs_same_base", "lost_vs_same_base"),
            {row["sha256"] for row in rows128 if row["gained_vs_same_base"] == "1"},
        ),
        TicketSpec(
            "131p2", "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv", rows131,
            build_transitions(rows131, "sha256", "same_base_before_status", "after_status"),
            summary131,
            ("target_parts", "same_base_before_exact_ok", "after_exact_ok",
             "gained_vs_same_base", "lost_vs_same_base"),
            {row["sha256"] for row in rows131 if row["gained_vs_same_base"] == "1"},
        ),
        TicketSpec(
            "134p2", "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv", rows134,
            build_transitions(rows134, "part_id", "before_status", "after_status"),
            summary134,
            ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact",
             "cohort_gained_exact", "cohort_lost_exact"),
            {row["part_id"] for row in rows134 if row["movement"] == "gained"},
        ),
    ]
    by_tag = {spec.tag: spec for spec in specs}
    for spec in specs:
        core_section(ledger, spec, anchor_exact, anchor_status)

    trans126 = by_tag["126"].transitions
    anchored128 = by_tag["128p2"].transitions.anchored(anchor_exact)
    anchored131 = by_tag["131p2"].transitions.anchored(anchor_exact)
    trans134 = by_tag["134p2"].transitions

    cohort126 = summary126_rows["cohort_no_closed_shell"]
    src126 = by_tag["126"].source
    ledger.add("dyn126_summary_join", src126, "retained exact from status columns (summary)",
               cohort126["retained_exact"], len(trans126.kept))
    ledger.add("dyn126_summary_join", src126, "still failing from after_status (summary)",
               cohort126["still_failing"], len(trans126.stuck))
    ledger.add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
               "cohort anchor primary_cause mismatches (must be 0)",
               0, sum(1 for row in rows126 if anchor_cause[row["sha256"]] != "no-closed-shell"))
    reg126_rows = [row for row in sample126 if row["population"] == "regression_exact_ok"]
    reg126 = build_transitions(reg126_rows, "sha256", "before_status", "after_status")
    reg126_summary = summary126_rows["regression_exact_ok"]
    ledger.add("dyn126_regression", src126, "regression measured rows (summary)",
               reg126_summary["sample_size"], len(reg126_rows))
    ledger.add("dyn126_regression", src126, "regression lost set size (summary)",
               reg126_summary["lost_exact"], len(reg126.lost))
    ledger.add("dyn126_regression_join_dyn489", "dyn-126-sample-parts.csv",
               "regression lost (dyn-489 claimed)", REG126_LOST_489, len(reg126.lost))
    ledger.add("dyn126_remainder_join_dyn489",
               "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
               "unmeasured remainder of no-closed-shell population (dyn-489 claimed)",
               REST_126_489, populations["no-closed-shell"] - len(rows126))

    src128 = by_tag["128p2"].source
    ledger.add("dyn128p2_summary_join", src128, "anchored gained set size (summary)",
               summary128["gained_vs_dyn125"], len(anchored128))
    ledger.add("dyn128p2_summary_join", src128,
               "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
               0, len(anchored128 ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    ledger.add("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)",
               summary128["dyn125_before_exact_ok"],
               sum(1 for row in rows128 if row["sha256"] in anchor_exact))
    ledger.add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv",
               "cohort dyn125_status mismatches vs anchor file (must be 0)",
               0, sum(1 for row in rows128 if row["dyn125_status"] != anchor_status[row["sha256"]]))
    ledger.add("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)",
               summary128["d1_only_exact_ok"],
               sum(1 for row in rows128 if row["d1_only_status"] == OK))
    ledger.add("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)",
               summary128["gained_d1_vs_same_base"],
               sum(1 for row in rows128
                   if row["same_base_before_status"] != OK and row["d1_only_status"] == OK))
    ledger.add("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)",
               summary128["gained_d2_over_d1"],
               sum(1 for row in rows128
                   if row["d1_only_status"] != OK and row["after_status"] == OK))
    ledger.add("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)",
               summary128["lost_d1_vs_same_base"],
               sum(1 for row in rows128
                   if row["same_base_before_status"] == OK and row["d1_only_status"] != OK))
    ledger.add("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)",
               summary128["lost_d2_over_d1"],
               sum(1 for row in rows128
                   if row["d1_only_status"] == OK and row["after_status"] != OK))
    retained_flag_section(ledger, "128p2", "dyn-128-phase2-summary.csv",
                          "dyn-128-phase2-regression.csv", summary128)

    trans131 = by_tag["131p2"].transitions
    src131 = by_tag["131p2"].source
    ledger.add("dyn131p2_summary_join", src131, "anchored gained set size (summary)",
               summary131["gained_vs_dyn125"], len(anchored131))
    ledger.add("dyn131p2_summary_join", src131,
               "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
               0, len(anchored131 ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    ledger.add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
               "targets whose anchor status is validation_failed (derived)",
               len(rows131),
               sum(1 for row in rows131 if anchor_status[row["sha256"]] == "validation_failed"))
    ledger.add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
               "cohort dyn125_status mismatches vs anchor file (must be 0)",
               0, sum(1 for row in rows131 if row["dyn125_status"] != anchor_status[row["sha256"]]))
    ledger.add("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)",
               summary131["target_kernel_invalid"],
               sum(1 for row in rows131 if row["subcluster"] == "rule3-valid-kernel-invalid"))
    ledger.add("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)",
               summary131["target_open_shell"],
               sum(1 for row in rows131 if row["subcluster"] == "open-shell-3-free-edges"))
    ledger.add("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)",
               summary131["gained_kernel_invalid"],
               sum(1 for row in rows131
                   if row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in trans131.gained))
    ledger.add("dyn131p2_summary_join", src131, "open-shell causal gains (summary)",
               summary131["gained_open_shell"],
               sum(1 for row in rows131
                   if row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in trans131.gained))
    retained_flag_section(ledger, "131p2", "dyn-131-phase2-summary.csv",
                          "dyn-131-phase2-regression.csv", summary131)

    src134 = by_tag["134p2"].source
    ledger.add("dyn134p2_summary_join", src134, "retained exact from status columns (summary)",
               summary134["cohort_retained_exact"], len(trans134.kept))
    ledger.add("dyn134p2_summary_join", src134, "still refused from after_status (summary)",
               summary134["cohort_still_refused"], len(trans134.stuck))
    ledger.add("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)",
               summary134["cohort_fit_complete"],
               sum(1 for row in rows134 if row["fit_complete"] == "1"))
    ledger.add("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)",
               summary134["cohort_after_unfitted_faces"],
               sum(1 for row in rows134 if row["after_cause"] == "unfitted-faces"))
    ledger.add("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)",
               summary134["cohort_after_timeouts"],
               sum(1 for row in rows134 if row["after_cause"].startswith("timeout")))
    ledger.add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
               "cohort dyn125_cause mismatches vs anchor file (must be 0)",
               0, sum(1 for row in rows134 if row["dyn125_cause"] != anchor_cause[row["part_id"]]))
    ledger.add("dyn134p2_anchor_join_dyn489", "dyn-134-phase2-cohort.csv",
               "cohort rows with before_cause edge-spline-exceeded (dyn-489 claimed)",
               BEFORE_EDGE_134_489,
               sum(1 for row in rows134 if row["before_cause"] == "edge-spline-exceeded"))
    ledger.add("dyn134p2_anchor_join_dyn489", "dyn-134-phase2-cohort.csv",
               "causal gains with census_band no_closed_shell (dyn-489 claimed)",
               BAND_NO_CLOSED_134_489,
               sum(1 for row in rows134
                   if row["census_band"] == "no_closed_shell" and row["part_id"] in trans134.gained))
    reg134_rows = read_rows("dyn-134-phase2-regression.csv")
    reg134 = build_transitions(reg134_rows, "part_id", "before_status", "after_status")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    ledger.add("dyn134p2_regression", src134r, "regression measured rows (summary)",
               summary134["regression_sample_parts"], len(reg134_rows))
    ledger.add("dyn134p2_regression", src134r, "regression lost set size (summary)",
               summary134["regression_lost"], len(reg134.lost))
    ledger.add("dyn134p2_regression", src134r, "regression before exact_ok (summary)",
               summary134["regression_before_exact"], len(reg134.before_exact))
    ledger.add("dyn134p2_regression", src134r, "regression after exact_ok (summary)",
               summary134["regression_after_exact"], len(reg134.after_exact))
    ledger.add("dyn134p2_regression", src134r, "regression retained set size (summary)",
               summary134["regression_retained"], len(reg134.kept))
    ledger.add("dyn134p2_remainder_join_dyn489",
               "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
               "unmeasured remainder of unfitted-faces population (dyn-489 claimed)",
               REST_134_489, populations["unfitted-faces"] - len(rows134))

    gained_sets = {tag: by_tag[tag].transitions.gained for tag in TAGS}
    anchored_sets = {tag: by_tag[tag].transitions.anchored(anchor_exact) for tag in TAGS}
    overlap_source = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for label, pool_map in (("causal", gained_sets), ("anchored", anchored_sets),
                            ("cohort", {tag: by_tag[tag].transitions.cohort for tag in TAGS})):
        for first, second in combinations(TAGS, 2):
            ledger.add(f"overlap_{label}", overlap_source,
                       f"{label} overlap dyn{first} x dyn{second} (dyn-489 claimed)",
                       0, len(pool_map[first] & pool_map[second]))

    gained_union = set().union(*gained_sets.values())
    anchored_union = set().union(*anchored_sets.values())
    low = len(anchor_exact) + len(gained_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    ledger.add("total_join_dyn489", total_source, "causal union size equals sum of causal gains",
               sum(len(gained_sets[tag]) for tag in TAGS), len(gained_union))
    ledger.add("total_join_dyn489", total_source, "anchored union size equals sum of anchored gains",
               sum(len(anchored_sets[tag]) for tag in TAGS), len(anchored_union))
    ledger.add("total_join_dyn489", total_source, "causal total baseline plus gains (dyn-489 claimed)",
               LOW_489, low)
    ledger.add("total_join_dyn489", total_source, "anchored total baseline plus gains (dyn-489 claimed)",
               HIGH_489, high)
    ledger.add("total_join_dyn489", total_source,
               "intervening between anchors (anchored minus causal, dyn-489 claimed)",
               HIGH_489 - LOW_489, high - low)
    ledger.add("total_join_dyn489", total_source, "reconciliation interval (dyn-489 claimed)",
               f"[{LOW_489}, {HIGH_489}]", f"[{low}, {high}]")
    ledger.add("total", total_source, "causal gains already exact in anchor (must be 0)",
               0, len(gained_union & anchor_exact))
    ledger.add("total", total_source, "anchored gains already exact in anchor (must be 0)",
               0, len(anchored_union & anchor_exact))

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
          f"causal {[len(gained_sets[tag]) for tag in TAGS]} sum {low}; "
          f"anchored {[len(anchored_sets[tag]) for tag in TAGS]} sum {high}; "
          f"interval [{low}, {high}] (accounting spread, not a rerun)")
    return 0 if matched == len(ledger.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
