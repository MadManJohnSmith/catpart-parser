#!/usr/bin/env python3
"""dyn-522: independent recount of dyn-509 from committed transitions only.

For every ticket an explicit ``id -> (exact_before, exact_after)`` map is
built from that ticket's before/after status columns; gained, lost, kept
and stuck sets come from set arithmetic on that map, and anchored gains
are after-exact ids absent from the dyn-125 exact set.  Flag columns in
the per-part files are only confronted with derived sets, never used to
build them.  Figures dyn-509 published (124 checks, baseline 530/1381,
causal 6/23/2/2, anchored 10/34/3/2, interval [563, 579]) appear solely
on the expected side of join checks; no dyn-509 aggregate is read at
runtime, no STEP/JSONL payload is touched, held-out v2 is never opened
and no rerun rate is claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-522-dyn509-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
OK = "exact_ok"
TAGS = ("126", "128p2", "131p2", "134p2")

BASELINE_OK_509 = 530
PARTS_509 = 1381
POP_509 = {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298}
CAUSAL_509 = {"126": 6, "128p2": 23, "131p2": 2, "134p2": 2}
ANCHORED_509 = {"126": 10, "128p2": 34, "131p2": 3, "134p2": 2}
LOW_509 = 563
HIGH_509 = 579


def rows_of(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def kv_of(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in rows_of(name)}


def transition_map(
    rows: list[dict[str, str]], id_col: str, before_col: str, after_col: str
) -> dict[str, tuple[bool, bool]]:
    return {
        row[id_col]: (row[before_col] == OK, row[after_col] == OK) for row in rows
    }


def exact_before(tmap: dict[str, tuple[bool, bool]]) -> set[str]:
    return {pid for pid, pair in tmap.items() if pair[0]}


def exact_after(tmap: dict[str, tuple[bool, bool]]) -> set[str]:
    return {pid for pid, pair in tmap.items() if pair[1]}


def gained(tmap: dict[str, tuple[bool, bool]]) -> set[str]:
    return exact_after(tmap) - exact_before(tmap)


def lost(tmap: dict[str, tuple[bool, bool]]) -> set[str]:
    return exact_before(tmap) - exact_after(tmap)


def kept(tmap: dict[str, tuple[bool, bool]]) -> set[str]:
    return exact_before(tmap) & exact_after(tmap)


def stuck(tmap: dict[str, tuple[bool, bool]]) -> set[str]:
    return set(tmap) - exact_before(tmap) - exact_after(tmap)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="verify --out instead of writing it")
    args = parser.parse_args()

    ledger: list[dict[str, str]] = []

    def add(category: str, source: str, description: str, expected, observed) -> None:
        ledger.append({
            "check_id": f"C{len(ledger) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    anchor_rows = rows_of("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in anchor_status.items() if status == OK}
    head125 = next(row for row in rows_of("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts")
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    add("baseline", src125, "denominator (summary)", head125["denominator"], len(anchor_rows))
    add("baseline", src125, "exact_ok count from status column (summary)", head125["exact_ok"], len(anchor_exact))
    add("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor_rows), len(anchor_status))
    add("baseline_join_dyn509", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-509 claimed)", BASELINE_OK_509, len(anchor_exact))
    add("baseline_join_dyn509", "dyn-125-dev-parts.csv", "total parts (dyn-509 claimed)", PARTS_509, len(anchor_rows))
    populations = {}
    for cause in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces"):
        count = sum(1 for row in anchor_rows if row["status"] == "emitter_refused" and row["primary_cause"] == cause)
        populations[cause] = count
        add("dyn125_population_join_dyn509", "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-509 claimed)", POP_509[cause], count)

    summary126 = {row["population"]: row for row in rows_of("dyn-126-summary.csv")}
    summary128 = kv_of("dyn-128-phase2-summary.csv")
    summary131 = kv_of("dyn-131-phase2-summary.csv")
    summary134 = kv_of("dyn-134-phase2-summary.csv")
    sample126 = rows_of("dyn-126-sample-parts.csv")
    rows126 = [row for row in sample126 if row["population"] == "cohort_no_closed_shell"]
    rows128 = rows_of("dyn-128-phase2-cohort.csv")
    rows131 = rows_of("dyn-131-phase2-parts.csv")
    rows134 = rows_of("dyn-134-phase2-cohort.csv")
    map126 = transition_map(rows126, "sha256", "before_status", "after_status")
    map128 = transition_map(rows128, "sha256", "same_base_before_status", "after_status")
    map131 = transition_map(rows131, "sha256", "same_base_before_status", "after_status")
    map134 = transition_map(rows134, "part_id", "before_status", "after_status")
    maps = {"126": map126, "128p2": map128, "131p2": map131, "134p2": map134}

    def core(tag, source, tmap, summary, keys, flagged) -> None:
        anchored = exact_after(tmap) - anchor_exact
        add(f"dyn{tag}_summary_join", source, "measured rows (summary)", summary[keys[0]], len(tmap))
        add(f"dyn{tag}_summary_join", source, "before exact_ok from status columns (summary)", summary[keys[1]], len(exact_before(tmap)))
        add(f"dyn{tag}_summary_join", source, "after exact_ok from status columns (summary)", summary[keys[2]], len(exact_after(tmap)))
        add(f"dyn{tag}_summary_join", source, "causal gained set size (summary)", summary[keys[3]], len(gained(tmap)))
        add(f"dyn{tag}_summary_join", source, "causal lost set size (summary)", summary[keys[4]], len(lost(tmap)))
        add(f"dyn{tag}_flag_join", source, "causal gained set equals flagged set (symmetric difference)", 0, len(gained(tmap) ^ flagged))
        add(f"dyn{tag}_join_dyn509", source, "causal gained (dyn-509 claimed)", CAUSAL_509[tag], len(gained(tmap)))
        add(f"dyn{tag}_join_dyn509", source, "anchored gained (dyn-509 claimed)", ANCHORED_509[tag], len(anchored))
        add(f"dyn{tag}_join_dyn509", source, "anchored minus causal (intervening retained, dyn-509 claimed)",
            ANCHORED_509[tag] - CAUSAL_509[tag], len(anchored) - len(gained(tmap)))
        add(f"dyn{tag}_anchor", "dyn-125-dev-parts.csv", "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(gained(tmap) & anchor_exact))
        add(f"dyn{tag}_anchor", source, "cohort ids absent from dyn-125 parts file (must be 0)", 0, sum(1 for pid in tmap if pid not in anchor_status))

    core("126", "dyn-126-summary.csv;dyn-126-sample-parts.csv", map126, summary126["cohort_no_closed_shell"],
         ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
         {row["sha256"] for row in rows126 if row["outcome"] == "gained_exact"})
    core("128p2", "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv", map128, summary128,
         ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok", "gained_vs_same_base", "lost_vs_same_base"),
         {row["sha256"] for row in rows128 if row["gained_vs_same_base"] == "1"})
    core("131p2", "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv", map131, summary131,
         ("target_parts", "same_base_before_exact_ok", "after_exact_ok", "gained_vs_same_base", "lost_vs_same_base"),
         {row["sha256"] for row in rows131 if row["gained_vs_same_base"] == "1"})
    core("134p2", "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv", map134, summary134,
         ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact", "cohort_gained_exact", "cohort_lost_exact"),
         {row["part_id"] for row in rows134 if row["movement"] == "gained"})

    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    cohort126 = summary126["cohort_no_closed_shell"]
    add("dyn126_summary_join", src126, "retained exact from status columns (summary)", cohort126["retained_exact"], len(kept(map126)))
    add("dyn126_summary_join", src126, "still failing from after_status (summary)", cohort126["still_failing"], len(stuck(map126)))
    add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)", 0,
        sum(1 for row in rows126 if anchor_cause[row["sha256"]] != "no-closed-shell"))
    reg126_rows = [row for row in sample126 if row["population"] == "regression_exact_ok"]
    map_reg126 = transition_map(reg126_rows, "sha256", "before_status", "after_status")
    reg126_summary = summary126["regression_exact_ok"]
    add("dyn126_regression", src126, "regression measured rows (summary)", reg126_summary["sample_size"], len(reg126_rows))
    add("dyn126_regression", src126, "regression lost set size (summary)", reg126_summary["lost_exact"], len(lost(map_reg126)))
    add("dyn126_regression_join_dyn509", "dyn-126-sample-parts.csv", "regression lost (dyn-509 claimed)", 0, len(lost(map_reg126)))
    add("dyn126_remainder_join_dyn509", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-509 claimed)", 211,
        populations["no-closed-shell"] - len(rows126))

    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    anchored128 = exact_after(map128) - anchor_exact
    add("dyn128p2_summary_join", src128, "anchored gained set size (summary)", summary128["gained_vs_dyn125"], len(anchored128))
    add("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
        len(anchored128 ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    add("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", summary128["dyn125_before_exact_ok"],
        sum(1 for row in rows128 if row["sha256"] in anchor_exact))
    add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
        sum(1 for row in rows128 if row["dyn125_status"] != anchor_status[row["sha256"]]))
    add("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", summary128["d1_only_exact_ok"],
        sum(1 for row in rows128 if row["d1_only_status"] == OK))
    add("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", summary128["gained_d1_vs_same_base"],
        sum(1 for row in rows128 if row["same_base_before_status"] != OK and row["d1_only_status"] == OK))
    add("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", summary128["gained_d2_over_d1"],
        sum(1 for row in rows128 if row["d1_only_status"] != OK and row["after_status"] == OK))
    add("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", summary128["lost_d1_vs_same_base"],
        sum(1 for row in rows128 if row["same_base_before_status"] == OK and row["d1_only_status"] != OK))
    add("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", summary128["lost_d2_over_d1"],
        sum(1 for row in rows128 if row["d1_only_status"] == OK and row["after_status"] != OK))

    def retained_flag(tag, summary_file, reg_file, summary) -> None:
        rows = rows_of(reg_file)
        source = f"{summary_file};{reg_file}"
        add(f"dyn{tag}_regression", source, "regression measured rows (summary)", summary["regression_sample_parts"], len(rows))
        add(f"dyn{tag}_regression", source, "regression lost from after_status (summary)", summary["regression_lost"],
            sum(1 for row in rows if row["after_status"] != OK))
        add(f"dyn{tag}_regression", source, "regression retained flag count (summary)", summary["regression_retained"],
            sum(1 for row in rows if row["retained"] == "1"))
        add(f"dyn{tag}_regression", reg_file, "regression retained-flag mismatches vs after_status (must be 0)", 0,
            sum(1 for row in rows if (row["retained"] == "1") != (row["after_status"] == OK)))

    retained_flag("128p2", "dyn-128-phase2-summary.csv", "dyn-128-phase2-regression.csv", summary128)

    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    anchored131 = exact_after(map131) - anchor_exact
    add("dyn131p2_summary_join", src131, "anchored gained set size (summary)", summary131["gained_vs_dyn125"], len(anchored131))
    add("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
        len(anchored131 ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)", len(rows131),
        sum(1 for row in rows131 if anchor_status[row["sha256"]] == "validation_failed"))
    add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
        sum(1 for row in rows131 if row["dyn125_status"] != anchor_status[row["sha256"]]))
    add("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", summary131["target_kernel_invalid"],
        sum(1 for row in rows131 if row["subcluster"] == "rule3-valid-kernel-invalid"))
    add("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", summary131["target_open_shell"],
        sum(1 for row in rows131 if row["subcluster"] == "open-shell-3-free-edges"))
    add("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", summary131["gained_kernel_invalid"],
        sum(1 for row in rows131 if row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in gained(map131)))
    add("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", summary131["gained_open_shell"],
        sum(1 for row in rows131 if row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in gained(map131)))
    retained_flag("131p2", "dyn-131-phase2-summary.csv", "dyn-131-phase2-regression.csv", summary131)

    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    add("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", summary134["cohort_retained_exact"], len(kept(map134)))
    add("dyn134p2_summary_join", src134, "still refused from after_status (summary)", summary134["cohort_still_refused"], len(stuck(map134)))
    add("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", summary134["cohort_fit_complete"],
        sum(1 for row in rows134 if row["fit_complete"] == "1"))
    add("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", summary134["cohort_after_unfitted_faces"],
        sum(1 for row in rows134 if row["after_cause"] == "unfitted-faces"))
    add("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", summary134["cohort_after_timeouts"],
        sum(1 for row in rows134 if row["after_cause"].startswith("timeout")))
    add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0,
        sum(1 for row in rows134 if row["dyn125_cause"] != anchor_cause[row["part_id"]]))
    add("dyn134p2_anchor_join_dyn509", "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-509 claimed)", 3,
        sum(1 for row in rows134 if row["before_cause"] == "edge-spline-exceeded"))
    add("dyn134p2_anchor_join_dyn509", "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-509 claimed)", 1,
        sum(1 for row in rows134 if row["census_band"] == "no_closed_shell" and row["part_id"] in gained(map134)))
    reg134_rows = rows_of("dyn-134-phase2-regression.csv")
    map_reg134 = transition_map(reg134_rows, "part_id", "before_status", "after_status")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    add("dyn134p2_regression", src134r, "regression measured rows (summary)", summary134["regression_sample_parts"], len(reg134_rows))
    add("dyn134p2_regression", src134r, "regression lost set size (summary)", summary134["regression_lost"], len(lost(map_reg134)))
    add("dyn134p2_regression", src134r, "regression before exact_ok (summary)", summary134["regression_before_exact"], len(exact_before(map_reg134)))
    add("dyn134p2_regression", src134r, "regression after exact_ok (summary)", summary134["regression_after_exact"], len(exact_after(map_reg134)))
    add("dyn134p2_regression", src134r, "regression retained set size (summary)", summary134["regression_retained"], len(kept(map_reg134)))
    add("dyn134p2_remainder_join_dyn509", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-509 claimed)", 199,
        populations["unfitted-faces"] - len(rows134))

    gained_sets = {tag: gained(maps[tag]) for tag in TAGS}
    anchored_sets = {tag: exact_after(maps[tag]) - anchor_exact for tag in TAGS}
    overlap_source = "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    pools = (
        ("causal", gained_sets),
        ("anchored", anchored_sets),
        ("cohort", {tag: set(maps[tag]) for tag in TAGS}),
    )
    for label, pool in pools:
        for first, second in combinations(TAGS, 2):
            add(f"overlap_{label}", overlap_source, f"{label} overlap dyn{first} x dyn{second} (dyn-509 claimed)",
                0, len(pool[first] & pool[second]))

    gained_union = set().union(*gained_sets.values())
    anchored_union = set().union(*anchored_sets.values())
    low = len(anchor_exact) + len(gained_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    add("total_join_dyn509", total_source, "causal union size equals sum of causal gains",
        sum(len(gained_sets[tag]) for tag in TAGS), len(gained_union))
    add("total_join_dyn509", total_source, "anchored union size equals sum of anchored gains",
        sum(len(anchored_sets[tag]) for tag in TAGS), len(anchored_union))
    add("total_join_dyn509", total_source, "causal total baseline plus gains (dyn-509 claimed)", LOW_509, low)
    add("total_join_dyn509", total_source, "anchored total baseline plus gains (dyn-509 claimed)", HIGH_509, high)
    add("total_join_dyn509", total_source, "intervening between anchors (anchored minus causal, dyn-509 claimed)",
        HIGH_509 - LOW_509, high - low)
    add("total_join_dyn509", total_source, "reconciliation interval (dyn-509 claimed)", f"[{LOW_509}, {HIGH_509}]", f"[{low}, {high}]")
    add("total", total_source, "causal gains already exact in anchor (must be 0)", 0, len(gained_union & anchor_exact))
    add("total", total_source, "anchored gains already exact in anchor (must be 0)", 0, len(anchored_union & anchor_exact))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != ledger:
            print(f"checks CSV differs from {args.out}; regenerate without --check", file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(ledger)

    matched = sum(1 for row in ledger if row["result"] == "MATCH")
    print(f"checks={len(ledger)} matches={matched} mismatches={len(ledger) - matched}")
    print(f"baseline {len(anchor_exact)}/{len(anchor_rows)}; "
          f"causal {[len(gained_sets[tag]) for tag in TAGS]} sum {low}; "
          f"anchored {[len(anchored_sets[tag]) for tag in TAGS]} sum {high}; "
          f"interval [{low}, {high}] (accounting spread, not a rerun)")
    return 0 if matched == len(ledger) else 1


if __name__ == "__main__":
    raise SystemExit(main())
