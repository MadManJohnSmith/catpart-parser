#!/usr/bin/env python3
"""dyn-544: independent recount of dyn-533 from committed transition maps.

Every observed value is re-derived from before/after status columns:
each source ticket is loaded into a map ``part_id -> (exact_before,
exact_after)`` and the gained/lost/kept/stuck sets are built from that
map by comprehension.  Anchored gains subtract the dyn-125 exact set
(built from ``dyn-125-dev-parts.csv``) from the exact-after set.  Flag
columns are only confronted with the derived sets, never used to fill
them.  No aggregate published by dyn-533 feeds any derivation: its
headline figures (baseline 530/1381, causal 6/23/2/2, anchored
10/34/3/2, interval [563, 579]) appear solely as the expected side of
join checks.  Only committed CSVs are read; no corpus payload, STEP
file, runtime JSONL or held-out v2 data is opened, and no rerun rate
is claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-544-dyn533-recount-checks.csv"
FIELDS = [
    "check_id",
    "category",
    "source",
    "description",
    "expected",
    "observed",
    "result",
]
EXACT = "exact_ok"
ORDER = ("126", "128p2", "131p2", "134p2")

CLAIMED_BASE = 530
CLAIMED_PARTS = 1381
CLAIMED_POP = {
    "no-closed-shell": 311,
    "edge-spline-exceeded": 134,
    "unfitted-faces": 298,
}
CLAIMED_CAUSAL = {"126": 6, "128p2": 23, "131p2": 2, "134p2": 2}
CLAIMED_ANCHORED = {"126": 10, "128p2": 34, "131p2": 3, "134p2": 2}
CLAIMED_LOW = 563
CLAIMED_HIGH = 579

Check = tuple[str, str, str, object, object]


def rows_of(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def kv_of(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in rows_of(name)}


def transition_map(
    rows: list[dict[str, str]], id_col: str, before_col: str, after_col: str
) -> dict[str, tuple[bool, bool]]:
    return {
        row[id_col]: (row[before_col] == EXACT, row[after_col] == EXACT) for row in rows
    }


def sets_from(tmap: dict[str, tuple[bool, bool]]) -> dict[str, set[str]]:
    before = {pid for pid, (b, _) in tmap.items() if b}
    after = {pid for pid, (_, a) in tmap.items() if a}
    return {
        "cohort": set(tmap),
        "before": before,
        "after": after,
        "gained": after - before,
        "lost": before - after,
        "kept": before & after,
        "stuck": set(tmap) - after,
    }


def core(
    add: list[Check],
    tag: str,
    source: str,
    sets: dict[str, set[str]],
    summary: dict[str, str],
    keys: tuple[str, ...],
    flagged: set[str],
    anchor_exact: set[str],
    anchor_status: dict[str, str],
) -> set[str]:
    anchored = sets["after"] - anchor_exact
    add.extend(
        [
            (
                f"dyn{tag}_summary_join",
                source,
                "measured rows (summary)",
                summary[keys[0]],
                len(sets["cohort"]),
            ),
            (
                f"dyn{tag}_summary_join",
                source,
                "before exact_ok from status columns (summary)",
                summary[keys[1]],
                len(sets["before"]),
            ),
            (
                f"dyn{tag}_summary_join",
                source,
                "after exact_ok from status columns (summary)",
                summary[keys[2]],
                len(sets["after"]),
            ),
            (
                f"dyn{tag}_summary_join",
                source,
                "causal gained set size (summary)",
                summary[keys[3]],
                len(sets["gained"]),
            ),
            (
                f"dyn{tag}_summary_join",
                source,
                "causal lost set size (summary)",
                summary[keys[4]],
                len(sets["lost"]),
            ),
            (
                f"dyn{tag}_flag_join",
                source,
                "causal gained set equals flagged set (symmetric difference)",
                0,
                len(sets["gained"] ^ flagged),
            ),
            (
                f"dyn{tag}_join_dyn533",
                source,
                "causal gained (dyn-533 claimed)",
                CLAIMED_CAUSAL[tag],
                len(sets["gained"]),
            ),
            (
                f"dyn{tag}_join_dyn533",
                source,
                "anchored gained (dyn-533 claimed)",
                CLAIMED_ANCHORED[tag],
                len(anchored),
            ),
            (
                f"dyn{tag}_join_dyn533",
                source,
                "anchored minus causal (intervening retained, dyn-533 claimed)",
                CLAIMED_ANCHORED[tag] - CLAIMED_CAUSAL[tag],
                len(anchored) - len(sets["gained"]),
            ),
            (
                f"dyn{tag}_anchor",
                "dyn-125-dev-parts.csv",
                "causal gains already exact_ok in dyn-125 anchor (must be 0)",
                0,
                len(sets["gained"] & anchor_exact),
            ),
            (
                f"dyn{tag}_anchor",
                source,
                "cohort ids absent from dyn-125 parts file (must be 0)",
                0,
                sum(1 for pid in sets["cohort"] if pid not in anchor_status),
            ),
        ]
    )
    return anchored


def flag_regression(
    add: list[Check], tag: str, summary: dict[str, str], rows: list[dict[str, str]]
) -> None:
    stem = {"128p2": "dyn-128-phase2", "131p2": "dyn-131-phase2"}[tag]
    source = f"{stem}-summary.csv;{stem}-regression.csv"
    add.extend(
        [
            (
                f"dyn{tag}_regression",
                source,
                "regression measured rows (summary)",
                summary["regression_sample_parts"],
                len(rows),
            ),
            (
                f"dyn{tag}_regression",
                source,
                "regression lost from after_status (summary)",
                summary["regression_lost"],
                sum(1 for row in rows if row["after_status"] != EXACT),
            ),
            (
                f"dyn{tag}_regression",
                source,
                "regression retained flag count (summary)",
                summary["regression_retained"],
                sum(1 for row in rows if row["retained"] == "1"),
            ),
            (
                f"dyn{tag}_regression",
                f"{stem}-regression.csv",
                "regression retained-flag mismatches vs after_status (must be 0)",
                0,
                sum(
                    1
                    for row in rows
                    if (row["retained"] == "1") != (row["after_status"] == EXACT)
                ),
            ),
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check", action="store_true", help="verify --out instead of writing it"
    )
    args = parser.parse_args()

    checks: list[Check] = []

    anchor_rows = rows_of("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in anchor_status.items() if status == EXACT}
    head125 = next(
        row
        for row in rows_of("dyn-125-dev-summary.csv")
        if row["row"] == "all_dev_parts"
    )
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    checks.extend(
        [
            (
                "baseline",
                src125,
                "denominator (summary)",
                head125["denominator"],
                len(anchor_rows),
            ),
            (
                "baseline",
                src125,
                "exact_ok count from status column (summary)",
                head125["exact_ok"],
                len(anchor_exact),
            ),
            (
                "baseline",
                "dyn-125-dev-parts.csv",
                "unique part ids equal row count",
                len(anchor_rows),
                len(anchor_status),
            ),
            (
                "baseline_join_dyn533",
                "dyn-125-dev-parts.csv",
                "baseline exact_ok (dyn-533 claimed)",
                CLAIMED_BASE,
                len(anchor_exact),
            ),
            (
                "baseline_join_dyn533",
                "dyn-125-dev-parts.csv",
                "total parts (dyn-533 claimed)",
                CLAIMED_PARTS,
                len(anchor_rows),
            ),
        ]
    )
    populations: dict[str, int] = {}
    for cause_name in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces"):
        populations[cause_name] = sum(
            1
            for row in anchor_rows
            if row["status"] == "emitter_refused" and row["primary_cause"] == cause_name
        )
        checks.append(
            (
                "dyn125_population_join_dyn533",
                "dyn-125-dev-parts.csv",
                f"dyn-125 emitter_refused population {cause_name} (dyn-533 claimed)",
                CLAIMED_POP[cause_name],
                populations[cause_name],
            )
        )

    # dyn-126: sample file splits cohort / regression by population column.
    sample126 = rows_of("dyn-126-sample-parts.csv")
    cohort126 = [
        row for row in sample126 if row["population"] == "cohort_no_closed_shell"
    ]
    reg126_rows = [
        row for row in sample126 if row["population"] == "regression_exact_ok"
    ]
    summ126 = {row["population"]: row for row in rows_of("dyn-126-summary.csv")}
    sets126 = sets_from(
        transition_map(cohort126, "sha256", "before_status", "after_status")
    )
    reg126 = sets_from(
        transition_map(reg126_rows, "sha256", "before_status", "after_status")
    )
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    core(
        checks,
        "126",
        src126,
        sets126,
        summ126["cohort_no_closed_shell"],
        ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        {row["sha256"] for row in cohort126 if row["outcome"] == "gained_exact"},
        anchor_exact,
        anchor_status,
    )
    checks.extend(
        [
            (
                "dyn126_summary_join",
                src126,
                "retained exact from status columns (summary)",
                summ126["cohort_no_closed_shell"]["retained_exact"],
                len(sets126["kept"]),
            ),
            (
                "dyn126_summary_join",
                src126,
                "still failing from after_status (summary)",
                summ126["cohort_no_closed_shell"]["still_failing"],
                len(sets126["stuck"]),
            ),
            (
                "dyn126_anchor",
                "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
                "cohort anchor primary_cause mismatches (must be 0)",
                0,
                sum(
                    1
                    for row in cohort126
                    if anchor_cause[row["sha256"]] != "no-closed-shell"
                ),
            ),
            (
                "dyn126_regression",
                src126,
                "regression measured rows (summary)",
                summ126["regression_exact_ok"]["sample_size"],
                len(reg126_rows),
            ),
            (
                "dyn126_regression",
                src126,
                "regression lost set size (summary)",
                summ126["regression_exact_ok"]["lost_exact"],
                len(reg126["lost"]),
            ),
            (
                "dyn126_regression_join_dyn533",
                "dyn-126-sample-parts.csv",
                "regression lost (dyn-533 claimed)",
                0,
                len(reg126["lost"]),
            ),
            (
                "dyn126_remainder_join_dyn533",
                "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
                "unmeasured remainder of no-closed-shell population (dyn-533 claimed)",
                211,
                populations["no-closed-shell"] - len(cohort126),
            ),
        ]
    )

    # dyn-128 phase 2: same-base before, D1-only intermediate, after.
    rows128 = rows_of("dyn-128-phase2-cohort.csv")
    summ128 = kv_of("dyn-128-phase2-summary.csv")
    sets128 = sets_from(
        transition_map(rows128, "sha256", "same_base_before_status", "after_status")
    )
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    anchored128 = core(
        checks,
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
        {row["sha256"] for row in rows128 if row["gained_vs_same_base"] == "1"},
        anchor_exact,
        anchor_status,
    )
    checks.extend(
        [
            (
                "dyn128p2_summary_join",
                src128,
                "anchored gained set size (summary)",
                summ128["gained_vs_dyn125"],
                len(anchored128),
            ),
            (
                "dyn128p2_summary_join",
                src128,
                "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
                0,
                len(
                    anchored128
                    ^ {
                        row["sha256"]
                        for row in rows128
                        if row["gained_vs_dyn125"] == "1"
                    }
                ),
            ),
            (
                "dyn128p2_summary_join",
                src128,
                "anchor exact_ok rows in cohort (summary)",
                summ128["dyn125_before_exact_ok"],
                sum(1 for row in rows128 if row["sha256"] in anchor_exact),
            ),
            (
                "dyn128p2_summary_join",
                "dyn-128-phase2-cohort.csv",
                "cohort dyn125_status mismatches vs anchor file (must be 0)",
                0,
                sum(
                    1
                    for row in rows128
                    if row["dyn125_status"] != anchor_status[row["sha256"]]
                ),
            ),
            (
                "dyn128p2_summary_join",
                src128,
                "D1-only exact_ok from d1_only_status (summary)",
                summ128["d1_only_exact_ok"],
                sum(1 for row in rows128 if row["d1_only_status"] == EXACT),
            ),
            (
                "dyn128p2_summary_join",
                src128,
                "D1 causal gained from status columns (summary)",
                summ128["gained_d1_vs_same_base"],
                sum(
                    1
                    for row in rows128
                    if row["same_base_before_status"] != EXACT
                    and row["d1_only_status"] == EXACT
                ),
            ),
            (
                "dyn128p2_summary_join",
                src128,
                "D2 gained over D1 from status columns (summary)",
                summ128["gained_d2_over_d1"],
                sum(
                    1
                    for row in rows128
                    if row["d1_only_status"] != EXACT and row["after_status"] == EXACT
                ),
            ),
            (
                "dyn128p2_summary_join",
                src128,
                "D1 lost from status columns (summary)",
                summ128["lost_d1_vs_same_base"],
                sum(
                    1
                    for row in rows128
                    if row["same_base_before_status"] == EXACT
                    and row["d1_only_status"] != EXACT
                ),
            ),
            (
                "dyn128p2_summary_join",
                src128,
                "D2 lost from status columns (summary)",
                summ128["lost_d2_over_d1"],
                sum(
                    1
                    for row in rows128
                    if row["d1_only_status"] == EXACT and row["after_status"] != EXACT
                ),
            ),
        ]
    )
    flag_regression(checks, "128p2", summ128, rows_of("dyn-128-phase2-regression.csv"))

    # dyn-131 phase 2: designed targets split by subcluster.
    rows131 = rows_of("dyn-131-phase2-parts.csv")
    summ131 = kv_of("dyn-131-phase2-summary.csv")
    sets131 = sets_from(
        transition_map(rows131, "sha256", "same_base_before_status", "after_status")
    )
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    anchored131 = core(
        checks,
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
        {row["sha256"] for row in rows131 if row["gained_vs_same_base"] == "1"},
        anchor_exact,
        anchor_status,
    )
    checks.extend(
        [
            (
                "dyn131p2_summary_join",
                src131,
                "anchored gained set size (summary)",
                summ131["gained_vs_dyn125"],
                len(anchored131),
            ),
            (
                "dyn131p2_summary_join",
                src131,
                "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
                0,
                len(
                    anchored131
                    ^ {
                        row["sha256"]
                        for row in rows131
                        if row["gained_vs_dyn125"] == "1"
                    }
                ),
            ),
            (
                "dyn131p2_anchor",
                "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
                "targets whose anchor status is validation_failed (derived)",
                len(rows131),
                sum(
                    1
                    for row in rows131
                    if anchor_status[row["sha256"]] == "validation_failed"
                ),
            ),
            (
                "dyn131p2_anchor",
                "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
                "cohort dyn125_status mismatches vs anchor file (must be 0)",
                0,
                sum(
                    1
                    for row in rows131
                    if row["dyn125_status"] != anchor_status[row["sha256"]]
                ),
            ),
            (
                "dyn131p2_summary_join",
                src131,
                "kernel-invalid targets from subcluster (summary)",
                summ131["target_kernel_invalid"],
                sum(
                    1
                    for row in rows131
                    if row["subcluster"] == "rule3-valid-kernel-invalid"
                ),
            ),
            (
                "dyn131p2_summary_join",
                src131,
                "open-shell targets from subcluster (summary)",
                summ131["target_open_shell"],
                sum(
                    1
                    for row in rows131
                    if row["subcluster"] == "open-shell-3-free-edges"
                ),
            ),
            (
                "dyn131p2_summary_join",
                src131,
                "kernel-invalid causal gains (summary)",
                summ131["gained_kernel_invalid"],
                sum(
                    1
                    for row in rows131
                    if row["subcluster"] == "rule3-valid-kernel-invalid"
                    and row["sha256"] in sets131["gained"]
                ),
            ),
            (
                "dyn131p2_summary_join",
                src131,
                "open-shell causal gains (summary)",
                summ131["gained_open_shell"],
                sum(
                    1
                    for row in rows131
                    if row["subcluster"] == "open-shell-3-free-edges"
                    and row["sha256"] in sets131["gained"]
                ),
            ),
        ]
    )
    flag_regression(checks, "131p2", summ131, rows_of("dyn-131-phase2-regression.csv"))

    # dyn-134 phase 2: ids are sha256 in part_id column.
    rows134 = rows_of("dyn-134-phase2-cohort.csv")
    reg134_rows = rows_of("dyn-134-phase2-regression.csv")
    summ134 = kv_of("dyn-134-phase2-summary.csv")
    sets134 = sets_from(
        transition_map(rows134, "part_id", "before_status", "after_status")
    )
    reg134 = sets_from(
        transition_map(reg134_rows, "part_id", "before_status", "after_status")
    )
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    core(
        checks,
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
        {row["part_id"] for row in rows134 if row["movement"] == "gained"},
        anchor_exact,
        anchor_status,
    )
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    checks.extend(
        [
            (
                "dyn134p2_summary_join",
                src134,
                "retained exact from status columns (summary)",
                summ134["cohort_retained_exact"],
                len(sets134["kept"]),
            ),
            (
                "dyn134p2_summary_join",
                src134,
                "still refused from after_status (summary)",
                summ134["cohort_still_refused"],
                len(sets134["stuck"]),
            ),
            (
                "dyn134p2_summary_join",
                src134,
                "fit-complete rows from fit_complete column (summary)",
                summ134["cohort_fit_complete"],
                sum(1 for row in rows134 if row["fit_complete"] == "1"),
            ),
            (
                "dyn134p2_summary_join",
                src134,
                "after rows still at unfitted-faces (summary)",
                summ134["cohort_after_unfitted_faces"],
                sum(1 for row in rows134 if row["after_cause"] == "unfitted-faces"),
            ),
            (
                "dyn134p2_summary_join",
                src134,
                "after timeout rows from after_cause (summary)",
                summ134["cohort_after_timeouts"],
                sum(1 for row in rows134 if row["after_cause"].startswith("timeout")),
            ),
            (
                "dyn134p2_anchor",
                "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
                "cohort dyn125_cause mismatches vs anchor file (must be 0)",
                0,
                sum(
                    1
                    for row in rows134
                    if row["dyn125_cause"] != anchor_cause[row["part_id"]]
                ),
            ),
            (
                "dyn134p2_anchor_join_dyn533",
                "dyn-134-phase2-cohort.csv",
                "cohort rows with before_cause edge-spline-exceeded (dyn-533 claimed)",
                3,
                sum(
                    1
                    for row in rows134
                    if row["before_cause"] == "edge-spline-exceeded"
                ),
            ),
            (
                "dyn134p2_anchor_join_dyn533",
                "dyn-134-phase2-cohort.csv",
                "causal gains with census_band no_closed_shell (dyn-533 claimed)",
                1,
                sum(
                    1
                    for row in rows134
                    if row["census_band"] == "no_closed_shell"
                    and row["part_id"] in sets134["gained"]
                ),
            ),
            (
                "dyn134p2_regression",
                src134r,
                "regression measured rows (summary)",
                summ134["regression_sample_parts"],
                len(reg134_rows),
            ),
            (
                "dyn134p2_regression",
                src134r,
                "regression lost set size (summary)",
                summ134["regression_lost"],
                len(reg134["lost"]),
            ),
            (
                "dyn134p2_regression",
                src134r,
                "regression before exact_ok (summary)",
                summ134["regression_before_exact"],
                len(reg134["before"]),
            ),
            (
                "dyn134p2_regression",
                src134r,
                "regression after exact_ok (summary)",
                summ134["regression_after_exact"],
                len(reg134["after"]),
            ),
            (
                "dyn134p2_regression",
                src134r,
                "regression retained set size (summary)",
                summ134["regression_retained"],
                len(reg134["kept"]),
            ),
            (
                "dyn134p2_remainder_join_dyn533",
                "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
                "unmeasured remainder of unfitted-faces population (dyn-533 claimed)",
                199,
                populations["unfitted-faces"] - len(rows134),
            ),
        ]
    )

    pools = {
        "126": sets126,
        "128p2": sets128,
        "131p2": sets131,
        "134p2": sets134,
    }
    overlap_source = (
        "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    )
    for label, key in (("causal", "gained"), ("anchored", None), ("cohort", "cohort")):
        for first, second in combinations(ORDER, 2):
            left = (
                pools[first]["after"] - anchor_exact
                if key is None
                else pools[first][key]
            )
            right = (
                pools[second]["after"] - anchor_exact
                if key is None
                else pools[second][key]
            )
            checks.append(
                (
                    f"overlap_{label}",
                    overlap_source,
                    f"{label} overlap dyn{first} x dyn{second} (dyn-533 claimed)",
                    0,
                    len(left & right),
                )
            )

    gained_union = set().union(*(pools[tag]["gained"] for tag in ORDER))
    anchored_union = set().union(*(pools[tag]["after"] - anchor_exact for tag in ORDER))
    low = len(anchor_exact) + len(gained_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    checks.extend(
        [
            (
                "total_join_dyn533",
                total_source,
                "causal union size equals sum of causal gains",
                sum(len(pools[tag]["gained"]) for tag in ORDER),
                len(gained_union),
            ),
            (
                "total_join_dyn533",
                total_source,
                "anchored union size equals sum of anchored gains",
                sum(len(pools[tag]["after"] - anchor_exact) for tag in ORDER),
                len(anchored_union),
            ),
            (
                "total_join_dyn533",
                total_source,
                "causal total baseline plus gains (dyn-533 claimed)",
                CLAIMED_LOW,
                low,
            ),
            (
                "total_join_dyn533",
                total_source,
                "anchored total baseline plus gains (dyn-533 claimed)",
                CLAIMED_HIGH,
                high,
            ),
            (
                "total_join_dyn533",
                total_source,
                "intervening between anchors (anchored minus causal, dyn-533 claimed)",
                CLAIMED_HIGH - CLAIMED_LOW,
                high - low,
            ),
            (
                "total_join_dyn533",
                total_source,
                "reconciliation interval (dyn-533 claimed)",
                f"[{CLAIMED_LOW}, {CLAIMED_HIGH}]",
                f"[{low}, {high}]",
            ),
            (
                "total",
                total_source,
                "causal gains already exact in anchor (must be 0)",
                0,
                len(gained_union & anchor_exact),
            ),
            (
                "total",
                total_source,
                "anchored gains already exact in anchor (must be 0)",
                0,
                len(anchored_union & anchor_exact),
            ),
        ]
    )

    records = [
        {
            "check_id": f"C{index:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        }
        for index, (category, source, description, expected, observed) in enumerate(
            checks, start=1
        )
    ]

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
        f"baseline {len(anchor_exact)}/{len(anchor_rows)}; "
        f"causal {[len(pools[tag]['gained']) for tag in ORDER]} sum {low}; "
        f"anchored {[len(pools[tag]['after'] - anchor_exact) for tag in ORDER]} sum {high}; "
        f"interval [{low}, {high}] (accounting spread, not a rerun)"
    )
    return 0 if matched == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
