#!/usr/bin/env python3
"""dyn-703: independent recount of dyn-690 from committed id transition maps.

CSV-only, no corpus run, no held-out v2, and no STEP or JSONL payload
is opened. For dyn-125 (anchor), dyn-126, dyn-128 phase 2, dyn-131
phase 2 and dyn-134 phase 2, a map ``id -> (exact_before,
exact_after)`` is built solely from the before/after status columns
of the committed per-part CSVs. Gained, lost, retained and
still-failing sets are set algebra over that map; a ticket anchored
gain is its exact-after set minus the dyn-125 exact set. Flag columns
are only cross-checked against derived sets, and each ticket summary
is joined against counts re-derived from its per-part rows.

The figures dyn-690 published (124 checks, all MATCH, baseline
530/1381, causal 6/23/2/2, anchored 10/34/3/2, interval [563, 579],
zero overlap in 18 id-set pairs) live in ``CLAIMED_690`` and are used
solely as the expected side of joins. No dyn-690 aggregate feeds any
derivation, no dyn-690 artifact is read at runtime, and no rerun
percentage is claimed: [563, 579] is the spread between two
accountings of the same committed evidence.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_AREA = ROOT / "docs" / "evidence" / "data"
OUTPUT_DEFAULT = DATA_AREA / "dyn-703-dyn690-recount-checks.csv"
COLUMNS = [
    "check_id",
    "category",
    "source",
    "description",
    "expected",
    "observed",
    "result",
]
EXACT_OK = "exact_ok"
TICKET_ORDER = ("126", "128p2", "131p2", "134p2")

CLAIMED_690 = {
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


def read_csv_rows(name: str) -> list[dict[str, str]]:
    with (DATA_AREA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_summary_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_csv_rows(name)}


def build_transition_map(
    rows: list[dict[str, str]], id_column: str, before_column: str, after_column: str
) -> dict[str, tuple[bool, bool]]:
    return {
        row[id_column]: (row[before_column] == EXACT_OK, row[after_column] == EXACT_OK)
        for row in rows
    }


def split_transition_map(tmap: dict[str, tuple[bool, bool]]) -> dict[str, set[str]]:
    before = {pid for pid, pair in tmap.items() if pair[0]}
    after = {pid for pid, pair in tmap.items() if pair[1]}
    universe = set(tmap)
    return {
        "universe": universe,
        "before": before,
        "after": after,
        "gained": after - before,
        "lost": before - after,
        "retained": before & after,
        "stuck": universe - after,
    }


class CheckBook:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, str, object, object]] = []

    def record(
        self,
        category: str,
        source: str,
        description: str,
        expected: object,
        observed: object,
    ) -> None:
        self.items.append((category, source, description, expected, observed))

    def render(self) -> list[dict[str, str]]:
        rendered = []
        for position, (category, source, description, expected, observed) in enumerate(
            self.items, start=1
        ):
            rendered.append(
                {
                    "check_id": f"C{position:03d}",
                    "category": category,
                    "source": source,
                    "description": description,
                    "expected": str(expected),
                    "observed": str(observed),
                    "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
                }
            )
        return rendered


def shared_ticket_checks(
    log: CheckBook,
    tag: str,
    source: str,
    sets: dict[str, set[str]],
    summary: dict[str, str],
    keys: tuple[str, ...],
    flagged_gained: set[str],
    anchor_exact: set[str],
    anchor_ids: set[str],
) -> set[str]:
    prefix = f"dyn{tag}"
    joined = f"{prefix}_join_dyn690"
    log.record(
        f"{prefix}_summary_join",
        source,
        "measured rows (summary)",
        summary[keys[0]],
        len(sets["universe"]),
    )
    log.record(
        f"{prefix}_summary_join",
        source,
        "before exact_ok from status columns (summary)",
        summary[keys[1]],
        len(sets["before"]),
    )
    log.record(
        f"{prefix}_summary_join",
        source,
        "after exact_ok from status columns (summary)",
        summary[keys[2]],
        len(sets["after"]),
    )
    log.record(
        f"{prefix}_summary_join",
        source,
        "causal gained set size (summary)",
        summary[keys[3]],
        len(sets["gained"]),
    )
    log.record(
        f"{prefix}_summary_join",
        source,
        "causal lost set size (summary)",
        summary[keys[4]],
        len(sets["lost"]),
    )
    log.record(
        f"{prefix}_flag_join",
        source,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        len(sets["gained"] ^ flagged_gained),
    )
    log.record(
        joined,
        source,
        "causal gained (dyn-690 claimed)",
        CLAIMED_690["causal"][tag],
        len(sets["gained"]),
    )
    anchored = sets["after"] - anchor_exact
    log.record(
        joined,
        source,
        "anchored gained (dyn-690 claimed)",
        CLAIMED_690["anchored"][tag],
        len(anchored),
    )
    log.record(
        joined,
        source,
        "anchored minus causal (intervening retained, dyn-666 claimed)",
        CLAIMED_690["anchored"][tag] - CLAIMED_690["causal"][tag],
        len(anchored) - len(sets["gained"]),
    )
    log.record(
        f"{prefix}_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(sets["gained"] & anchor_exact),
    )
    log.record(
        f"{prefix}_anchor",
        source,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        len(sets["universe"] - anchor_ids),
    )
    return anchored


def regression_flag_checks(
    log: CheckBook,
    tag: str,
    stem: str,
    summary: dict[str, str],
    rows: list[dict[str, str]],
) -> None:
    source = f"{stem}-summary.csv;{stem}-regression.csv"
    category = f"dyn{tag}_regression"
    log.record(
        category,
        source,
        "regression measured rows (summary)",
        summary["regression_sample_parts"],
        len(rows),
    )
    log.record(
        category,
        source,
        "regression lost from after_status (summary)",
        summary["regression_lost"],
        sum(1 for row in rows if row["after_status"] != EXACT_OK),
    )
    log.record(
        category,
        source,
        "regression retained flag count (summary)",
        summary["regression_retained"],
        sum(1 for row in rows if row["retained"] == "1"),
    )
    log.record(
        category,
        f"{stem}-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        sum(
            1
            for row in rows
            if (row["retained"] == "1") != (row["after_status"] == EXACT_OK)
        ),
    )


def rebuild_all_checks() -> tuple[
    list[dict[str, str]],
    dict[str, dict[str, set[str]]],
    dict[str, set[str]],
    set[str],
    int,
]:
    log = CheckBook()
    anchor_rows = read_csv_rows("dyn-125-dev-parts.csv")
    status_by_id = {row["sha256"]: row["status"] for row in anchor_rows}
    cause_by_id = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in status_by_id.items() if status == EXACT_OK}
    headline = next(
        row
        for row in read_csv_rows("dyn-125-dev-summary.csv")
        if row["row"] == "all_dev_parts"
    )
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    log.record(
        "baseline",
        src125,
        "denominator (summary)",
        headline["denominator"],
        len(anchor_rows),
    )
    log.record(
        "baseline",
        src125,
        "exact_ok count from status column (summary)",
        headline["exact_ok"],
        len(anchor_exact),
    )
    log.record(
        "baseline",
        "dyn-125-dev-parts.csv",
        "unique part ids equal row count",
        len(anchor_rows),
        len(status_by_id),
    )
    log.record(
        "baseline_join_dyn690",
        "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-690 claimed)",
        CLAIMED_690["baseline_exact"],
        len(anchor_exact),
    )
    log.record(
        "baseline_join_dyn690",
        "dyn-125-dev-parts.csv",
        "total parts (dyn-690 claimed)",
        CLAIMED_690["baseline_total"],
        len(anchor_rows),
    )
    population_sizes: dict[str, int] = {}
    for cause_name in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces"):
        size = sum(
            1
            for row in anchor_rows
            if row["status"] == "emitter_refused" and row["primary_cause"] == cause_name
        )
        population_sizes[cause_name] = size
        log.record(
            "dyn125_population_join_dyn690",
            "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause_name} (dyn-690 claimed)",
            CLAIMED_690["populations"][cause_name],
            size,
        )
    sample126 = read_csv_rows("dyn-126-sample-parts.csv")
    cohort126 = [
        row for row in sample126 if row["population"] == "cohort_no_closed_shell"
    ]
    slice126 = [row for row in sample126 if row["population"] == "regression_exact_ok"]
    summ126_by_pop = {
        row["population"]: row for row in read_csv_rows("dyn-126-summary.csv")
    }
    sets126 = split_transition_map(
        build_transition_map(cohort126, "sha256", "before_status", "after_status")
    )
    sets126_reg = split_transition_map(
        build_transition_map(slice126, "sha256", "before_status", "after_status")
    )
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    shared_ticket_checks(
        log,
        "126",
        src126,
        sets126,
        dict(summ126_by_pop["cohort_no_closed_shell"]),
        ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        {row["sha256"] for row in cohort126 if row["outcome"] == "gained_exact"},
        anchor_exact,
        set(status_by_id),
    )
    log.record(
        "dyn126_summary_join",
        src126,
        "retained exact from status columns (summary)",
        summ126_by_pop["cohort_no_closed_shell"]["retained_exact"],
        len(sets126["retained"]),
    )
    log.record(
        "dyn126_summary_join",
        src126,
        "still failing from after_status (summary)",
        summ126_by_pop["cohort_no_closed_shell"]["still_failing"],
        len(sets126["stuck"]),
    )
    log.record(
        "dyn126_anchor",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)",
        0,
        sum(1 for row in cohort126 if cause_by_id[row["sha256"]] != "no-closed-shell"),
    )
    log.record(
        "dyn126_regression",
        src126,
        "regression measured rows (summary)",
        summ126_by_pop["regression_exact_ok"]["sample_size"],
        len(slice126),
    )
    log.record(
        "dyn126_regression",
        src126,
        "regression lost set size (summary)",
        summ126_by_pop["regression_exact_ok"]["lost_exact"],
        len(sets126_reg["lost"]),
    )
    log.record(
        "dyn126_regression_join_dyn690",
        "dyn-126-sample-parts.csv",
        "regression lost (dyn-690 claimed)",
        0,
        len(sets126_reg["lost"]),
    )
    log.record(
        "dyn126_remainder_join_dyn690",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-690 claimed)",
        CLAIMED_690["remainder_126"],
        population_sizes["no-closed-shell"] - len(cohort126),
    )
    rows128 = read_csv_rows("dyn-128-phase2-cohort.csv")
    summ128 = read_summary_map("dyn-128-phase2-summary.csv")
    sets128 = split_transition_map(
        build_transition_map(
            rows128, "sha256", "same_base_before_status", "after_status"
        )
    )
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    anchored128 = shared_ticket_checks(
        log,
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
        set(status_by_id),
    )
    log.record(
        "dyn128p2_summary_join",
        src128,
        "anchored gained set size (summary)",
        summ128["gained_vs_dyn125"],
        len(anchored128),
    )
    log.record(
        "dyn128p2_summary_join",
        src128,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored128
            ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}
        ),
    )
    log.record(
        "dyn128p2_summary_join",
        src128,
        "anchor exact_ok rows in cohort (summary)",
        summ128["dyn125_before_exact_ok"],
        sum(1 for row in rows128 if row["sha256"] in anchor_exact),
    )
    log.record(
        "dyn128p2_summary_join",
        "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(
            1 for row in rows128 if row["dyn125_status"] != status_by_id[row["sha256"]]
        ),
    )
    log.record(
        "dyn128p2_summary_join",
        src128,
        "D1-only exact_ok from d1_only_status (summary)",
        summ128["d1_only_exact_ok"],
        sum(1 for row in rows128 if row["d1_only_status"] == EXACT_OK),
    )
    log.record(
        "dyn128p2_summary_join",
        src128,
        "D1 causal gained from status columns (summary)",
        summ128["gained_d1_vs_same_base"],
        sum(
            1
            for row in rows128
            if row["same_base_before_status"] != EXACT_OK
            and row["d1_only_status"] == EXACT_OK
        ),
    )
    log.record(
        "dyn128p2_summary_join",
        src128,
        "D2 gained over D1 from status columns (summary)",
        summ128["gained_d2_over_d1"],
        sum(
            1
            for row in rows128
            if row["d1_only_status"] != EXACT_OK and row["after_status"] == EXACT_OK
        ),
    )
    log.record(
        "dyn128p2_summary_join",
        src128,
        "D1 lost from status columns (summary)",
        summ128["lost_d1_vs_same_base"],
        sum(
            1
            for row in rows128
            if row["same_base_before_status"] == EXACT_OK
            and row["d1_only_status"] != EXACT_OK
        ),
    )
    log.record(
        "dyn128p2_summary_join",
        src128,
        "D2 lost from status columns (summary)",
        summ128["lost_d2_over_d1"],
        sum(
            1
            for row in rows128
            if row["d1_only_status"] == EXACT_OK and row["after_status"] != EXACT_OK
        ),
    )
    regression_flag_checks(
        log,
        "128p2",
        "dyn-128-phase2",
        summ128,
        read_csv_rows("dyn-128-phase2-regression.csv"),
    )
    rows131 = read_csv_rows("dyn-131-phase2-parts.csv")
    summ131 = read_summary_map("dyn-131-phase2-summary.csv")
    sets131 = split_transition_map(
        build_transition_map(
            rows131, "sha256", "same_base_before_status", "after_status"
        )
    )
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    anchored131 = shared_ticket_checks(
        log,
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
        set(status_by_id),
    )
    log.record(
        "dyn131p2_summary_join",
        src131,
        "anchored gained set size (summary)",
        summ131["gained_vs_dyn125"],
        len(anchored131),
    )
    log.record(
        "dyn131p2_summary_join",
        src131,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored131
            ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}
        ),
    )
    log.record(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)",
        len(rows131),
        sum(1 for row in rows131 if status_by_id[row["sha256"]] == "validation_failed"),
    )
    log.record(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(
            1 for row in rows131 if row["dyn125_status"] != status_by_id[row["sha256"]]
        ),
    )
    log.record(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid targets from subcluster (summary)",
        summ131["target_kernel_invalid"],
        sum(1 for row in rows131 if row["subcluster"] == "rule3-valid-kernel-invalid"),
    )
    log.record(
        "dyn131p2_summary_join",
        src131,
        "open-shell targets from subcluster (summary)",
        summ131["target_open_shell"],
        sum(1 for row in rows131 if row["subcluster"] == "open-shell-3-free-edges"),
    )
    log.record(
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
    )
    log.record(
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
    )
    regression_flag_checks(
        log,
        "131p2",
        "dyn-131-phase2",
        summ131,
        read_csv_rows("dyn-131-phase2-regression.csv"),
    )
    rows134 = read_csv_rows("dyn-134-phase2-cohort.csv")
    reg134 = read_csv_rows("dyn-134-phase2-regression.csv")
    summ134 = read_summary_map("dyn-134-phase2-summary.csv")
    sets134 = split_transition_map(
        build_transition_map(rows134, "part_id", "before_status", "after_status")
    )
    sets134_reg = split_transition_map(
        build_transition_map(reg134, "part_id", "before_status", "after_status")
    )
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    shared_ticket_checks(
        log,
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
        set(status_by_id),
    )
    log.record(
        "dyn134p2_summary_join",
        src134,
        "retained exact from status columns (summary)",
        summ134["cohort_retained_exact"],
        len(sets134["retained"]),
    )
    log.record(
        "dyn134p2_summary_join",
        src134,
        "still refused from after_status (summary)",
        summ134["cohort_still_refused"],
        len(sets134["stuck"]),
    )
    log.record(
        "dyn134p2_summary_join",
        src134,
        "fit-complete rows from fit_complete column (summary)",
        summ134["cohort_fit_complete"],
        sum(1 for row in rows134 if row["fit_complete"] == "1"),
    )
    log.record(
        "dyn134p2_summary_join",
        src134,
        "after rows still at unfitted-faces (summary)",
        summ134["cohort_after_unfitted_faces"],
        sum(1 for row in rows134 if row["after_cause"] == "unfitted-faces"),
    )
    log.record(
        "dyn134p2_summary_join",
        src134,
        "after timeout rows from after_cause (summary)",
        summ134["cohort_after_timeouts"],
        sum(1 for row in rows134 if row["after_cause"].startswith("timeout")),
    )
    log.record(
        "dyn134p2_anchor",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs anchor file (must be 0)",
        0,
        sum(1 for row in rows134 if row["dyn125_cause"] != cause_by_id[row["part_id"]]),
    )
    log.record(
        "dyn134p2_anchor_join_dyn690",
        "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-690 claimed)",
        CLAIMED_690["edge_cause_in_134"],
        sum(1 for row in rows134 if row["before_cause"] == "edge-spline-exceeded"),
    )
    log.record(
        "dyn134p2_anchor_join_dyn690",
        "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-690 claimed)",
        CLAIMED_690["band_gain_134"],
        sum(
            1
            for row in rows134
            if row["census_band"] == "no_closed_shell"
            and row["part_id"] in sets134["gained"]
        ),
    )
    src134_reg = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    log.record(
        "dyn134p2_regression",
        src134_reg,
        "regression measured rows (summary)",
        summ134["regression_sample_parts"],
        len(reg134),
    )
    log.record(
        "dyn134p2_regression",
        src134_reg,
        "regression lost set size (summary)",
        summ134["regression_lost"],
        len(sets134_reg["lost"]),
    )
    log.record(
        "dyn134p2_regression",
        src134_reg,
        "regression before exact_ok (summary)",
        summ134["regression_before_exact"],
        len(sets134_reg["before"]),
    )
    log.record(
        "dyn134p2_regression",
        src134_reg,
        "regression after exact_ok (summary)",
        summ134["regression_after_exact"],
        len(sets134_reg["after"]),
    )
    log.record(
        "dyn134p2_regression",
        src134_reg,
        "regression retained set size (summary)",
        summ134["regression_retained"],
        len(sets134_reg["retained"]),
    )
    log.record(
        "dyn134p2_remainder_join_dyn690",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-690 claimed)",
        CLAIMED_690["remainder_134"],
        population_sizes["unfitted-faces"] - len(rows134),
    )
    pools = {"126": sets126, "128p2": sets128, "131p2": sets131, "134p2": sets134}
    anchored_pools = {tag: pools[tag]["after"] - anchor_exact for tag in TICKET_ORDER}
    overlap_source = (
        "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    )
    for label, use_causal in (("causal", True), ("anchored", False)):
        for first, second in combinations(TICKET_ORDER, 2):
            left = pools[first]["gained"] if use_causal else anchored_pools[first]
            right = pools[second]["gained"] if use_causal else anchored_pools[second]
            log.record(
                f"overlap_{label}",
                overlap_source,
                f"{label} overlap dyn{first} x dyn{second} (dyn-690 claimed)",
                0,
                len(left & right),
            )
    for first, second in combinations(TICKET_ORDER, 2):
        log.record(
            "overlap_cohort",
            overlap_source,
            f"cohort overlap dyn{first} x dyn{second} (dyn-690 claimed)",
            0,
            len(pools[first]["universe"] & pools[second]["universe"]),
        )
    won_union = set().union(*(pools[tag]["gained"] for tag in TICKET_ORDER))
    anchored_union = set().union(*(anchored_pools[tag] for tag in TICKET_ORDER))
    low = len(anchor_exact) + len(won_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    log.record(
        "total_join_dyn690",
        total_source,
        "causal union size equals sum of causal gains",
        sum(len(pools[tag]["gained"]) for tag in TICKET_ORDER),
        len(won_union),
    )
    log.record(
        "total_join_dyn690",
        total_source,
        "anchored union size equals sum of anchored gains",
        sum(len(anchored_pools[tag]) for tag in TICKET_ORDER),
        len(anchored_union),
    )
    log.record(
        "total_join_dyn690",
        total_source,
        "causal total baseline plus gains (dyn-690 claimed)",
        CLAIMED_690["low"],
        low,
    )
    log.record(
        "total_join_dyn690",
        total_source,
        "anchored total baseline plus gains (dyn-690 claimed)",
        CLAIMED_690["high"],
        high,
    )
    log.record(
        "total_join_dyn690",
        total_source,
        "intervening between anchors (anchored minus causal, dyn-666 claimed)",
        CLAIMED_690["high"] - CLAIMED_690["low"],
        high - low,
    )
    log.record(
        "total_join_dyn690",
        total_source,
        "reconciliation interval (dyn-690 claimed)",
        f"[{CLAIMED_690['low']}, {CLAIMED_690['high']}]",
        f"[{low}, {high}]",
    )
    log.record(
        "total",
        total_source,
        "causal gains already exact in anchor (must be 0)",
        0,
        len(won_union & anchor_exact),
    )
    log.record(
        "total",
        total_source,
        "anchored gains already exact in anchor (must be 0)",
        0,
        len(anchored_union & anchor_exact),
    )
    return log.render(), pools, anchored_pools, anchor_exact, len(anchor_rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT_DEFAULT)
    parser.add_argument(
        "--check", action="store_true", help="verify --out instead of writing it"
    )
    args = parser.parse_args()
    records, pools, anchored_pools, anchor_exact, anchor_total = rebuild_all_checks()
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
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    matched = sum(1 for row in records if row["result"] == "MATCH")
    causal_sizes = [len(pools[tag]["gained"]) for tag in TICKET_ORDER]
    anchored_sizes = [len(anchored_pools[tag]) for tag in TICKET_ORDER]
    print(
        f"checks={len(records)} matches={matched} mismatches={len(records) - matched}"
    )
    print(
        f"baseline {len(anchor_exact)}/{anchor_total}; causal {causal_sizes} sum {len(anchor_exact) + sum(causal_sizes)}; anchored {anchored_sizes} sum {len(anchor_exact) + sum(anchored_sizes)}; interval [{len(anchor_exact) + sum(causal_sizes)}, {len(anchor_exact) + sum(anchored_sizes)}] (accounting spread, not a rerun)"
    )
    return 0 if matched == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
