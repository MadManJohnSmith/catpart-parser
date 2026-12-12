#!/usr/bin/env python3
"""dyn-575: independent recount of dyn-560 from committed id transition maps.

This is not a corpus rerun: no corpus was executed, no held-out v2 was
opened and no STEP or runtime JSONL was read. For dyn-125/126/128p2/
131p2/134p2 the part ids are rebuilt into ``id -> (exact_before,
exact_after)`` maps using only before/after status columns of the
committed CSVs under ``docs/evidence/data/``. Gained, lost, kept and
still-failing sets are set comprehensions over those maps; the
anchored gain of a ticket is its exact-after set minus the dyn-125
exact set. Flag columns are only cross-checked against derived sets,
never used to build them. dyn-560's published figures (124 checks,
530/1381 baseline, causal 6/23/2/2, anchored 10/34/3/2, interval
[563, 579], zero overlaps in 18 pairs) appear only as the expected
side of join checks; no dyn-560 aggregate feeds a derivation, no
dyn-560/dyn-575 artifact is edited at runtime and no rerun rate is
claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT_DEFAULT = DATA / "dyn-575-dyn560-recount-checks.csv"
FIELDS = [
    "check_id",
    "category",
    "source",
    "description",
    "expected",
    "observed",
    "result",
]
OK = "exact_ok"
TICKETS = ("126", "128p2", "131p2", "134p2")

# dyn-560 published figures: expected side only, never inputs.
CLAIMED = {
    "baseline_exact": 530,
    "baseline_total": 1381,
    "populations": {
        "no-closed-shell": 311,
        "edge-spline-exceeded": 134,
        "unfitted-faces": 298,
    },
    "causal": {"126": 6, "128p2": 23, "131p2": 2, "134p2": 2},
    "anchored": {"126": 10, "128p2": 34, "131p2": 3, "134p2": 2},
    "remainder_126": 211,
    "remainder_134": 199,
    "edge_cause_in_134": 3,
    "band_gain_134": 1,
    "low": 563,
    "high": 579,
}


def load(name):
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metrics(name):
    return {row["metric"]: row["value"] for row in load(name)}


def transition_map(rows, id_col, before_col, after_col):
    result = {}
    for row in rows:
        result[row[id_col]] = (row[before_col] == OK, row[after_col] == OK)
    return result


def split_sets(tmap):
    cohort = set(tmap)
    before = {pid for pid, pair in tmap.items() if pair[0]}
    after = {pid for pid, pair in tmap.items() if pair[1]}
    return {
        "cohort": cohort,
        "before": before,
        "after": after,
        "gained": after - before,
        "lost": before - after,
        "kept": before & after,
        "stuck": cohort - after,
    }


class Recorder:
    def __init__(self):
        self.items = []

    def check(self, category, source, description, expected, observed):
        self.items.append((category, source, description, expected, observed))

    def as_rows(self):
        rows = []
        for index, (cat, src, desc, exp, obs) in enumerate(self.items, start=1):
            rows.append(
                {
                    "check_id": f"C{index:03d}",
                    "category": cat,
                    "source": src,
                    "description": desc,
                    "expected": str(exp),
                    "observed": str(obs),
                    "result": "MATCH" if str(exp) == str(obs) else "MISMATCH",
                }
            )
        return rows


def common_ticket_checks(
    rec, tag, source, sets, summary, keys, flagged, anchor_exact, anchor_ids
):
    anchored = sets["after"] - anchor_exact
    prefix = f"dyn{tag}"
    rec.check(
        f"{prefix}_summary_join",
        source,
        "measured rows (summary)",
        summary[keys[0]],
        len(sets["cohort"]),
    )
    rec.check(
        f"{prefix}_summary_join",
        source,
        "before exact_ok from status columns (summary)",
        summary[keys[1]],
        len(sets["before"]),
    )
    rec.check(
        f"{prefix}_summary_join",
        source,
        "after exact_ok from status columns (summary)",
        summary[keys[2]],
        len(sets["after"]),
    )
    rec.check(
        f"{prefix}_summary_join",
        source,
        "causal gained set size (summary)",
        summary[keys[3]],
        len(sets["gained"]),
    )
    rec.check(
        f"{prefix}_summary_join",
        source,
        "causal lost set size (summary)",
        summary[keys[4]],
        len(sets["lost"]),
    )
    rec.check(
        f"{prefix}_flag_join",
        source,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        len(sets["gained"] ^ flagged),
    )
    rec.check(
        f"{prefix}_join_dyn560",
        source,
        "causal gained (dyn-560 claimed)",
        CLAIMED["causal"][tag],
        len(sets["gained"]),
    )
    rec.check(
        f"{prefix}_join_dyn560",
        source,
        "anchored gained (dyn-560 claimed)",
        CLAIMED["anchored"][tag],
        len(anchored),
    )
    rec.check(
        f"{prefix}_join_dyn560",
        source,
        "anchored minus causal (intervening retained, dyn-560 claimed)",
        CLAIMED["anchored"][tag] - CLAIMED["causal"][tag],
        len(anchored) - len(sets["gained"]),
    )
    rec.check(
        f"{prefix}_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(sets["gained"] & anchor_exact),
    )
    rec.check(
        f"{prefix}_anchor",
        source,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        sum(1 for pid in sets["cohort"] if pid not in anchor_ids),
    )
    return anchored


def retained_regression_checks(rec, tag, summary, rows):
    stem = {"128p2": "dyn-128-phase2", "131p2": "dyn-131-phase2"}[tag]
    src = f"{stem}-summary.csv;{stem}-regression.csv"
    cat = f"dyn{tag}_regression"
    rec.check(
        cat,
        src,
        "regression measured rows (summary)",
        summary["regression_sample_parts"],
        len(rows),
    )
    rec.check(
        cat,
        src,
        "regression lost from after_status (summary)",
        summary["regression_lost"],
        sum(1 for r in rows if r["after_status"] != OK),
    )
    rec.check(
        cat,
        src,
        "regression retained flag count (summary)",
        summary["regression_retained"],
        sum(1 for r in rows if r["retained"] == "1"),
    )
    rec.check(
        cat,
        f"{stem}-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        sum(1 for r in rows if (r["retained"] == "1") != (r["after_status"] == OK)),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    parser.add_argument(
        "--check", action="store_true", help="verify --out instead of writing it"
    )
    args = parser.parse_args()
    rec = Recorder()

    anchor_rows = load("dyn-125-dev-parts.csv")
    anchor_status_by_id = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause_by_id = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in anchor_status_by_id.items() if status == OK}
    head125 = next(
        row for row in load("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts"
    )
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    rec.check(
        "baseline",
        src125,
        "denominator (summary)",
        head125["denominator"],
        len(anchor_rows),
    )
    rec.check(
        "baseline",
        src125,
        "exact_ok count from status column (summary)",
        head125["exact_ok"],
        len(anchor_exact),
    )
    rec.check(
        "baseline",
        "dyn-125-dev-parts.csv",
        "unique part ids equal row count",
        len(anchor_rows),
        len(anchor_status_by_id),
    )
    rec.check(
        "baseline_join_dyn560",
        "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-560 claimed)",
        CLAIMED["baseline_exact"],
        len(anchor_exact),
    )
    rec.check(
        "baseline_join_dyn560",
        "dyn-125-dev-parts.csv",
        "total parts (dyn-560 claimed)",
        CLAIMED["baseline_total"],
        len(anchor_rows),
    )
    populations = {}
    for cause in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces"):
        populations[cause] = sum(
            1
            for r in anchor_rows
            if r["status"] == "emitter_refused" and r["primary_cause"] == cause
        )
        rec.check(
            "dyn125_population_join_dyn560",
            "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-560 claimed)",
            CLAIMED["populations"][cause],
            populations[cause],
        )

    sample126 = load("dyn-126-sample-parts.csv")
    cohort126_rows = [
        r for r in sample126 if r["population"] == "cohort_no_closed_shell"
    ]
    reg126_rows = [r for r in sample126 if r["population"] == "regression_exact_ok"]
    summ126 = {row["population"]: row for row in load("dyn-126-summary.csv")}
    sets126 = split_sets(
        transition_map(cohort126_rows, "sha256", "before_status", "after_status")
    )
    sets126_reg = split_sets(
        transition_map(reg126_rows, "sha256", "before_status", "after_status")
    )
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    common_ticket_checks(
        rec,
        "126",
        src126,
        sets126,
        summ126["cohort_no_closed_shell"],
        ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        {r["sha256"] for r in cohort126_rows if r["outcome"] == "gained_exact"},
        anchor_exact,
        anchor_status_by_id,
    )
    rec.check(
        "dyn126_summary_join",
        src126,
        "retained exact from status columns (summary)",
        summ126["cohort_no_closed_shell"]["retained_exact"],
        len(sets126["kept"]),
    )
    rec.check(
        "dyn126_summary_join",
        src126,
        "still failing from after_status (summary)",
        summ126["cohort_no_closed_shell"]["still_failing"],
        len(sets126["stuck"]),
    )
    rec.check(
        "dyn126_anchor",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)",
        0,
        sum(
            1
            for r in cohort126_rows
            if anchor_cause_by_id[r["sha256"]] != "no-closed-shell"
        ),
    )
    rec.check(
        "dyn126_regression",
        src126,
        "regression measured rows (summary)",
        summ126["regression_exact_ok"]["sample_size"],
        len(reg126_rows),
    )
    rec.check(
        "dyn126_regression",
        src126,
        "regression lost set size (summary)",
        summ126["regression_exact_ok"]["lost_exact"],
        len(sets126_reg["lost"]),
    )
    rec.check(
        "dyn126_regression_join_dyn560",
        "dyn-126-sample-parts.csv",
        "regression lost (dyn-560 claimed)",
        0,
        len(sets126_reg["lost"]),
    )
    rec.check(
        "dyn126_remainder_join_dyn560",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-560 claimed)",
        CLAIMED["remainder_126"],
        populations["no-closed-shell"] - len(cohort126_rows),
    )

    rows128 = load("dyn-128-phase2-cohort.csv")
    summ128 = metrics("dyn-128-phase2-summary.csv")
    sets128 = split_sets(
        transition_map(rows128, "sha256", "same_base_before_status", "after_status")
    )
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    anchored128 = common_ticket_checks(
        rec,
        "128p2",
        src128,
        sets128,
        summ128,
        (
            "cohort_parts",
            "same_base_before_exact_ok",
            "after_exact_ok",
            "gained_vs_same_base",
            "lost_vs_same_base",
        ),
        {r["sha256"] for r in rows128 if r["gained_vs_same_base"] == "1"},
        anchor_exact,
        anchor_status_by_id,
    )
    rec.check(
        "dyn128p2_summary_join",
        src128,
        "anchored gained set size (summary)",
        summ128["gained_vs_dyn125"],
        len(anchored128),
    )
    rec.check(
        "dyn128p2_summary_join",
        src128,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored128 ^ {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}
        ),
    )
    rec.check(
        "dyn128p2_summary_join",
        src128,
        "anchor exact_ok rows in cohort (summary)",
        summ128["dyn125_before_exact_ok"],
        sum(1 for r in rows128 if r["sha256"] in anchor_exact),
    )
    rec.check(
        "dyn128p2_summary_join",
        "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(
            1 for r in rows128 if r["dyn125_status"] != anchor_status_by_id[r["sha256"]]
        ),
    )
    rec.check(
        "dyn128p2_summary_join",
        src128,
        "D1-only exact_ok from d1_only_status (summary)",
        summ128["d1_only_exact_ok"],
        sum(1 for r in rows128 if r["d1_only_status"] == OK),
    )
    rec.check(
        "dyn128p2_summary_join",
        src128,
        "D1 causal gained from status columns (summary)",
        summ128["gained_d1_vs_same_base"],
        sum(
            1
            for r in rows128
            if r["same_base_before_status"] != OK and r["d1_only_status"] == OK
        ),
    )
    rec.check(
        "dyn128p2_summary_join",
        src128,
        "D2 gained over D1 from status columns (summary)",
        summ128["gained_d2_over_d1"],
        sum(
            1 for r in rows128 if r["d1_only_status"] != OK and r["after_status"] == OK
        ),
    )
    rec.check(
        "dyn128p2_summary_join",
        src128,
        "D1 lost from status columns (summary)",
        summ128["lost_d1_vs_same_base"],
        sum(
            1
            for r in rows128
            if r["same_base_before_status"] == OK and r["d1_only_status"] != OK
        ),
    )
    rec.check(
        "dyn128p2_summary_join",
        src128,
        "D2 lost from status columns (summary)",
        summ128["lost_d2_over_d1"],
        sum(
            1 for r in rows128 if r["d1_only_status"] == OK and r["after_status"] != OK
        ),
    )
    retained_regression_checks(
        rec, "128p2", summ128, load("dyn-128-phase2-regression.csv")
    )

    rows131 = load("dyn-131-phase2-parts.csv")
    summ131 = metrics("dyn-131-phase2-summary.csv")
    sets131 = split_sets(
        transition_map(rows131, "sha256", "same_base_before_status", "after_status")
    )
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    anchored131 = common_ticket_checks(
        rec,
        "131p2",
        src131,
        sets131,
        summ131,
        (
            "target_parts",
            "same_base_before_exact_ok",
            "after_exact_ok",
            "gained_vs_same_base",
            "lost_vs_same_base",
        ),
        {r["sha256"] for r in rows131 if r["gained_vs_same_base"] == "1"},
        anchor_exact,
        anchor_status_by_id,
    )
    rec.check(
        "dyn131p2_summary_join",
        src131,
        "anchored gained set size (summary)",
        summ131["gained_vs_dyn125"],
        len(anchored131),
    )
    rec.check(
        "dyn131p2_summary_join",
        src131,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored131 ^ {r["sha256"] for r in rows131 if r["gained_vs_dyn125"] == "1"}
        ),
    )
    rec.check(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)",
        len(rows131),
        sum(
            1
            for r in rows131
            if anchor_status_by_id[r["sha256"]] == "validation_failed"
        ),
    )
    rec.check(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(
            1 for r in rows131 if r["dyn125_status"] != anchor_status_by_id[r["sha256"]]
        ),
    )
    rec.check(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid targets from subcluster (summary)",
        summ131["target_kernel_invalid"],
        sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid"),
    )
    rec.check(
        "dyn131p2_summary_join",
        src131,
        "open-shell targets from subcluster (summary)",
        summ131["target_open_shell"],
        sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges"),
    )
    rec.check(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid causal gains (summary)",
        summ131["gained_kernel_invalid"],
        sum(
            1
            for r in rows131
            if r["subcluster"] == "rule3-valid-kernel-invalid"
            and r["sha256"] in sets131["gained"]
        ),
    )
    rec.check(
        "dyn131p2_summary_join",
        src131,
        "open-shell causal gains (summary)",
        summ131["gained_open_shell"],
        sum(
            1
            for r in rows131
            if r["subcluster"] == "open-shell-3-free-edges"
            and r["sha256"] in sets131["gained"]
        ),
    )
    retained_regression_checks(
        rec, "131p2", summ131, load("dyn-131-phase2-regression.csv")
    )

    rows134 = load("dyn-134-phase2-cohort.csv")
    reg134_rows = load("dyn-134-phase2-regression.csv")
    summ134 = metrics("dyn-134-phase2-summary.csv")
    sets134 = split_sets(
        transition_map(rows134, "part_id", "before_status", "after_status")
    )
    sets134_reg = split_sets(
        transition_map(reg134_rows, "part_id", "before_status", "after_status")
    )
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    common_ticket_checks(
        rec,
        "134p2",
        src134,
        sets134,
        summ134,
        (
            "cohort_sample_parts",
            "cohort_before_exact",
            "cohort_after_exact",
            "cohort_gained_exact",
            "cohort_lost_exact",
        ),
        {r["part_id"] for r in rows134 if r["movement"] == "gained"},
        anchor_exact,
        anchor_status_by_id,
    )
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    rec.check(
        "dyn134p2_summary_join",
        src134,
        "retained exact from status columns (summary)",
        summ134["cohort_retained_exact"],
        len(sets134["kept"]),
    )
    rec.check(
        "dyn134p2_summary_join",
        src134,
        "still refused from after_status (summary)",
        summ134["cohort_still_refused"],
        len(sets134["stuck"]),
    )
    rec.check(
        "dyn134p2_summary_join",
        src134,
        "fit-complete rows from fit_complete column (summary)",
        summ134["cohort_fit_complete"],
        sum(1 for r in rows134 if r["fit_complete"] == "1"),
    )
    rec.check(
        "dyn134p2_summary_join",
        src134,
        "after rows still at unfitted-faces (summary)",
        summ134["cohort_after_unfitted_faces"],
        sum(1 for r in rows134 if r["after_cause"] == "unfitted-faces"),
    )
    rec.check(
        "dyn134p2_summary_join",
        src134,
        "after timeout rows from after_cause (summary)",
        summ134["cohort_after_timeouts"],
        sum(1 for r in rows134 if r["after_cause"].startswith("timeout")),
    )
    rec.check(
        "dyn134p2_anchor",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs anchor file (must be 0)",
        0,
        sum(
            1 for r in rows134 if r["dyn125_cause"] != anchor_cause_by_id[r["part_id"]]
        ),
    )
    rec.check(
        "dyn134p2_anchor_join_dyn560",
        "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-560 claimed)",
        CLAIMED["edge_cause_in_134"],
        sum(1 for r in rows134 if r["before_cause"] == "edge-spline-exceeded"),
    )
    rec.check(
        "dyn134p2_anchor_join_dyn560",
        "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-560 claimed)",
        CLAIMED["band_gain_134"],
        sum(
            1
            for r in rows134
            if r["census_band"] == "no_closed_shell"
            and r["part_id"] in sets134["gained"]
        ),
    )
    rec.check(
        "dyn134p2_regression",
        src134r,
        "regression measured rows (summary)",
        summ134["regression_sample_parts"],
        len(reg134_rows),
    )
    rec.check(
        "dyn134p2_regression",
        src134r,
        "regression lost set size (summary)",
        summ134["regression_lost"],
        len(sets134_reg["lost"]),
    )
    rec.check(
        "dyn134p2_regression",
        src134r,
        "regression before exact_ok (summary)",
        summ134["regression_before_exact"],
        len(sets134_reg["before"]),
    )
    rec.check(
        "dyn134p2_regression",
        src134r,
        "regression after exact_ok (summary)",
        summ134["regression_after_exact"],
        len(sets134_reg["after"]),
    )
    rec.check(
        "dyn134p2_regression",
        src134r,
        "regression retained set size (summary)",
        summ134["regression_retained"],
        len(sets134_reg["kept"]),
    )
    rec.check(
        "dyn134p2_remainder_join_dyn560",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-560 claimed)",
        CLAIMED["remainder_134"],
        populations["unfitted-faces"] - len(rows134),
    )

    pools = {"126": sets126, "128p2": sets128, "131p2": sets131, "134p2": sets134}
    anchored_by_ticket = {tag: pools[tag]["after"] - anchor_exact for tag in TICKETS}
    overlap_source = (
        "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    )
    for label, pool_key in (
        ("causal", "gained"),
        ("anchored", None),
        ("cohort", "cohort"),
    ):
        for first, second in combinations(TICKETS, 2):
            if pool_key is None:
                left, right = anchored_by_ticket[first], anchored_by_ticket[second]
            else:
                left, right = pools[first][pool_key], pools[second][pool_key]
            rec.check(
                f"overlap_{label}",
                overlap_source,
                f"{label} overlap dyn{first} x dyn{second} (dyn-560 claimed)",
                0,
                len(left & right),
            )

    causal_union = set().union(*(pools[tag]["gained"] for tag in TICKETS))
    anchored_union = set().union(*(anchored_by_ticket[tag] for tag in TICKETS))
    low = len(anchor_exact) + len(causal_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    rec.check(
        "total_join_dyn560",
        total_source,
        "causal union size equals sum of causal gains",
        sum(len(pools[tag]["gained"]) for tag in TICKETS),
        len(causal_union),
    )
    rec.check(
        "total_join_dyn560",
        total_source,
        "anchored union size equals sum of anchored gains",
        sum(len(anchored_by_ticket[tag]) for tag in TICKETS),
        len(anchored_union),
    )
    rec.check(
        "total_join_dyn560",
        total_source,
        "causal total baseline plus gains (dyn-560 claimed)",
        CLAIMED["low"],
        low,
    )
    rec.check(
        "total_join_dyn560",
        total_source,
        "anchored total baseline plus gains (dyn-560 claimed)",
        CLAIMED["high"],
        high,
    )
    rec.check(
        "total_join_dyn560",
        total_source,
        "intervening between anchors (anchored minus causal, dyn-560 claimed)",
        CLAIMED["high"] - CLAIMED["low"],
        high - low,
    )
    rec.check(
        "total_join_dyn560",
        total_source,
        "reconciliation interval (dyn-560 claimed)",
        f"[{CLAIMED['low']}, {CLAIMED['high']}]",
        f"[{low}, {high}]",
    )
    rec.check(
        "total",
        total_source,
        "causal gains already exact in anchor (must be 0)",
        0,
        len(causal_union & anchor_exact),
    )
    rec.check(
        "total",
        total_source,
        "anchored gains already exact in anchor (must be 0)",
        0,
        len(anchored_union & anchor_exact),
    )

    records = rec.as_rows()
    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != records:
            print(
                f"checks CSV differs from {args.out}; regenerate without --check",
                file=sys.stderr,
            )
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    matched = sum(1 for row in records if row["result"] == "MATCH")
    print(
        f"checks={len(records)} matches={matched} mismatches={len(records) - matched}"
    )
    print(
        f"baseline {len(anchor_exact)}/{len(anchor_rows)}; causal {[len(pools[tag]['gained']) for tag in TICKETS]} sum {low}; anchored {[len(anchored_by_ticket[tag]) for tag in TICKETS]} sum {high}; interval [{low}, {high}] (accounting spread, not a rerun)"
    )
    return 0 if matched == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
