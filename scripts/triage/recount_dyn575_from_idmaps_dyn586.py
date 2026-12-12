#!/usr/bin/env python3
"""dyn-586: independent recount of dyn-575 from committed id transition maps.

CSV-only and light: nothing here runs a corpus, opens held-out v2 or
reads a STEP/runtime JSONL payload. For each source ticket
(dyn-125 anchor, dyn-126, dyn-128 phase 2, dyn-131 phase 2 and
dyn-134 phase 2) the committed per-part CSV is folded into a map
``id -> (exact_before, exact_after)`` using only its before/after
status columns. Won/lost/held/stuck universes are set algebra over
that map; a ticket's anchored gain is its exact-after set minus the
dyn-125 exact set. Flag columns (outcome, gained_vs_*, movement,
retained, *_vs_dyn125, ...) are only cross-checked against the
derived sets, never used to build them, and each ticket's own
committed summary CSV is joined against counts re-derived from the
per-part rows.

The figures dyn-575 published (124 checks, all MATCH, baseline
530/1381, causal gains 6/23/2/2, anchored gains 10/34/3/2, interval
[563, 579], zero overlap in 18 id-set pairs) live in ``CLAIMED_575``
and are used solely as the expected side of join checks. No dyn-575
aggregate feeds any derivation, no dyn-575 artifact is read at
runtime, and no rerun percentage is claimed anywhere: [563, 579] is
the spread between two accountings of the same committed evidence.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_OUT = DATA_DIR / "dyn-586-dyn575-recount-checks.csv"
HEADER = [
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

# Published by dyn-575 (itself a recount of dyn-560): expected side only.
CLAIMED_575 = {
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


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA_DIR / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_values(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_csv(name)}


def build_map(
    rows: list[dict[str, str]], id_field: str, before_field: str, after_field: str
) -> dict[str, tuple[bool, bool]]:
    return {
        row[id_field]: (row[before_field] == EXACT, row[after_field] == EXACT)
        for row in rows
    }


@dataclass(frozen=True)
class Buckets:
    universe: set[str]
    was_exact: set[str]
    is_exact: set[str]
    won: set[str]
    dropped: set[str]
    held: set[str]
    stuck: set[str]


def bucketize(tmap: dict[str, tuple[bool, bool]]) -> Buckets:
    was = {pid for pid, pair in tmap.items() if pair[0]}
    now = {pid for pid, pair in tmap.items() if pair[1]}
    universe = set(tmap)
    return Buckets(
        universe=universe,
        was_exact=was,
        is_exact=now,
        won=now - was,
        dropped=was - now,
        held=was & now,
        stuck=universe - now,
    )


class Ledger:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str, str, object, object]] = []

    def add(
        self,
        category: str,
        source: str,
        description: str,
        expected: object,
        observed: object,
    ) -> None:
        self.entries.append((category, source, description, expected, observed))

    def rows(self) -> list[dict[str, str]]:
        rendered = []
        for position, (category, source, description, expected, observed) in enumerate(
            self.entries, start=1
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


@dataclass(frozen=True)
class TicketCase:
    tag: str
    source_label: str
    buckets: Buckets
    summary: dict[str, str]
    summary_keys: tuple[str, ...]
    flagged_won: set[str]


def shared_ticket_checks(
    ledger: Ledger,
    case: TicketCase,
    anchor_exact: set[str],
    anchor_ids: dict[str, str],
) -> set[str]:
    """Eleven checks every source ticket gets; returns its anchored gain set."""
    prefix = f"dyn{case.tag}"
    source = case.source_label
    found = case.buckets
    joined = f"{prefix}_join_dyn575"
    ledger.add(
        f"{prefix}_summary_join",
        source,
        "measured rows (summary)",
        case.summary[case.summary_keys[0]],
        len(found.universe),
    )
    ledger.add(
        f"{prefix}_summary_join",
        source,
        "before exact_ok from status columns (summary)",
        case.summary[case.summary_keys[1]],
        len(found.was_exact),
    )
    ledger.add(
        f"{prefix}_summary_join",
        source,
        "after exact_ok from status columns (summary)",
        case.summary[case.summary_keys[2]],
        len(found.is_exact),
    )
    ledger.add(
        f"{prefix}_summary_join",
        source,
        "causal gained set size (summary)",
        case.summary[case.summary_keys[3]],
        len(found.won),
    )
    ledger.add(
        f"{prefix}_summary_join",
        source,
        "causal lost set size (summary)",
        case.summary[case.summary_keys[4]],
        len(found.dropped),
    )
    ledger.add(
        f"{prefix}_flag_join",
        source,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        len(found.won ^ case.flagged_won),
    )
    ledger.add(
        joined,
        source,
        "causal gained (dyn-575 claimed)",
        CLAIMED_575["causal"][case.tag],
        len(found.won),
    )
    anchored = found.is_exact - anchor_exact
    ledger.add(
        joined,
        source,
        "anchored gained (dyn-575 claimed)",
        CLAIMED_575["anchored"][case.tag],
        len(anchored),
    )
    ledger.add(
        joined,
        source,
        "anchored minus causal (intervening retained, dyn-575 claimed)",
        CLAIMED_575["anchored"][case.tag] - CLAIMED_575["causal"][case.tag],
        len(anchored) - len(found.won),
    )
    ledger.add(
        f"{prefix}_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(found.won & anchor_exact),
    )
    ledger.add(
        f"{prefix}_anchor",
        source,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        len(found.universe - set(anchor_ids)),
    )
    return anchored


def retained_sample_checks(
    ledger: Ledger,
    tag: str,
    stem: str,
    summary: dict[str, str],
    regression_rows: list[dict[str, str]],
) -> None:
    source = f"{stem}-summary.csv;{stem}-regression.csv"
    category = f"dyn{tag}_regression"
    ledger.add(
        category,
        source,
        "regression measured rows (summary)",
        summary["regression_sample_parts"],
        len(regression_rows),
    )
    ledger.add(
        category,
        source,
        "regression lost from after_status (summary)",
        summary["regression_lost"],
        sum(1 for row in regression_rows if row["after_status"] != EXACT),
    )
    ledger.add(
        category,
        source,
        "regression retained flag count (summary)",
        summary["regression_retained"],
        sum(1 for row in regression_rows if row["retained"] == "1"),
    )
    ledger.add(
        category,
        f"{stem}-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        sum(
            1
            for row in regression_rows
            if (row["retained"] == "1") != (row["after_status"] == EXACT)
        ),
    )


def run() -> tuple[
    list[dict[str, str]], dict[str, Buckets], dict[str, set[str]], set[str], int
]:
    ledger = Ledger()

    anchor_rows = read_csv("dyn-125-dev-parts.csv")
    status_by_id = {row["sha256"]: row["status"] for row in anchor_rows}
    cause_by_id = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in status_by_id.items() if status == EXACT}
    headline_125 = next(
        row
        for row in read_csv("dyn-125-dev-summary.csv")
        if row["row"] == "all_dev_parts"
    )
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    ledger.add(
        "baseline",
        src125,
        "denominator (summary)",
        headline_125["denominator"],
        len(anchor_rows),
    )
    ledger.add(
        "baseline",
        src125,
        "exact_ok count from status column (summary)",
        headline_125["exact_ok"],
        len(anchor_exact),
    )
    ledger.add(
        "baseline",
        "dyn-125-dev-parts.csv",
        "unique part ids equal row count",
        len(anchor_rows),
        len(status_by_id),
    )
    ledger.add(
        "baseline_join_dyn575",
        "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-575 claimed)",
        CLAIMED_575["baseline_exact"],
        len(anchor_exact),
    )
    ledger.add(
        "baseline_join_dyn575",
        "dyn-125-dev-parts.csv",
        "total parts (dyn-575 claimed)",
        CLAIMED_575["baseline_total"],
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
        ledger.add(
            "dyn125_population_join_dyn575",
            "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause_name} (dyn-575 claimed)",
            CLAIMED_575["populations"][cause_name],
            size,
        )

    # dyn-126: sample file mixes the cohort and its regression slice.
    sample126 = read_csv("dyn-126-sample-parts.csv")
    cohort126 = [
        row for row in sample126 if row["population"] == "cohort_no_closed_shell"
    ]
    slice126 = [row for row in sample126 if row["population"] == "regression_exact_ok"]
    summ126_rows = {row["population"]: row for row in read_csv("dyn-126-summary.csv")}
    buckets126 = bucketize(
        build_map(cohort126, "sha256", "before_status", "after_status")
    )
    buckets126_reg = bucketize(
        build_map(slice126, "sha256", "before_status", "after_status")
    )
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    shared_ticket_checks(
        ledger,
        TicketCase(
            "126",
            src126,
            buckets126,
            dict(summ126_rows["cohort_no_closed_shell"]),
            (
                "sample_size",
                "before_exact",
                "after_exact",
                "gained_exact",
                "lost_exact",
            ),
            {row["sha256"] for row in cohort126 if row["outcome"] == "gained_exact"},
        ),
        anchor_exact,
        status_by_id,
    )
    ledger.add(
        "dyn126_summary_join",
        src126,
        "retained exact from status columns (summary)",
        summ126_rows["cohort_no_closed_shell"]["retained_exact"],
        len(buckets126.held),
    )
    ledger.add(
        "dyn126_summary_join",
        src126,
        "still failing from after_status (summary)",
        summ126_rows["cohort_no_closed_shell"]["still_failing"],
        len(buckets126.stuck),
    )
    ledger.add(
        "dyn126_anchor",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)",
        0,
        sum(1 for row in cohort126 if cause_by_id[row["sha256"]] != "no-closed-shell"),
    )
    ledger.add(
        "dyn126_regression",
        src126,
        "regression measured rows (summary)",
        summ126_rows["regression_exact_ok"]["sample_size"],
        len(slice126),
    )
    ledger.add(
        "dyn126_regression",
        src126,
        "regression lost set size (summary)",
        summ126_rows["regression_exact_ok"]["lost_exact"],
        len(buckets126_reg.dropped),
    )
    ledger.add(
        "dyn126_regression_join_dyn575",
        "dyn-126-sample-parts.csv",
        "regression lost (dyn-575 claimed)",
        0,
        len(buckets126_reg.dropped),
    )
    ledger.add(
        "dyn126_remainder_join_dyn575",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-575 claimed)",
        CLAIMED_575["remainder_126"],
        population_sizes["no-closed-shell"] - len(cohort126),
    )

    # dyn-128 phase 2: same-base arm plus a D1-only intermediate status.
    rows128 = read_csv("dyn-128-phase2-cohort.csv")
    summ128 = metric_values("dyn-128-phase2-summary.csv")
    buckets128 = bucketize(
        build_map(rows128, "sha256", "same_base_before_status", "after_status")
    )
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    anchored128 = shared_ticket_checks(
        ledger,
        TicketCase(
            "128p2",
            src128,
            buckets128,
            summ128,
            (
                "cohort_parts",
                "same_base_before_exact_ok",
                "after_exact_ok",
                "gained_vs_same_base",
                "lost_vs_same_base",
            ),
            {row["sha256"] for row in rows128 if row["gained_vs_same_base"] == "1"},
        ),
        anchor_exact,
        status_by_id,
    )
    ledger.add(
        "dyn128p2_summary_join",
        src128,
        "anchored gained set size (summary)",
        summ128["gained_vs_dyn125"],
        len(anchored128),
    )
    ledger.add(
        "dyn128p2_summary_join",
        src128,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored128
            ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}
        ),
    )
    ledger.add(
        "dyn128p2_summary_join",
        src128,
        "anchor exact_ok rows in cohort (summary)",
        summ128["dyn125_before_exact_ok"],
        sum(1 for row in rows128 if row["sha256"] in anchor_exact),
    )
    ledger.add(
        "dyn128p2_summary_join",
        "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(
            1 for row in rows128 if row["dyn125_status"] != status_by_id[row["sha256"]]
        ),
    )
    ledger.add(
        "dyn128p2_summary_join",
        src128,
        "D1-only exact_ok from d1_only_status (summary)",
        summ128["d1_only_exact_ok"],
        sum(1 for row in rows128 if row["d1_only_status"] == EXACT),
    )
    ledger.add(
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
    )
    ledger.add(
        "dyn128p2_summary_join",
        src128,
        "D2 gained over D1 from status columns (summary)",
        summ128["gained_d2_over_d1"],
        sum(
            1
            for row in rows128
            if row["d1_only_status"] != EXACT and row["after_status"] == EXACT
        ),
    )
    ledger.add(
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
    )
    ledger.add(
        "dyn128p2_summary_join",
        src128,
        "D2 lost from status columns (summary)",
        summ128["lost_d2_over_d1"],
        sum(
            1
            for row in rows128
            if row["d1_only_status"] == EXACT and row["after_status"] != EXACT
        ),
    )
    retained_sample_checks(
        ledger,
        "128p2",
        "dyn-128-phase2",
        summ128,
        read_csv("dyn-128-phase2-regression.csv"),
    )

    # dyn-131 phase 2: thirteen designed targets in two subclusters.
    rows131 = read_csv("dyn-131-phase2-parts.csv")
    summ131 = metric_values("dyn-131-phase2-summary.csv")
    buckets131 = bucketize(
        build_map(rows131, "sha256", "same_base_before_status", "after_status")
    )
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    anchored131 = shared_ticket_checks(
        ledger,
        TicketCase(
            "131p2",
            src131,
            buckets131,
            summ131,
            (
                "target_parts",
                "same_base_before_exact_ok",
                "after_exact_ok",
                "gained_vs_same_base",
                "lost_vs_same_base",
            ),
            {row["sha256"] for row in rows131 if row["gained_vs_same_base"] == "1"},
        ),
        anchor_exact,
        status_by_id,
    )
    ledger.add(
        "dyn131p2_summary_join",
        src131,
        "anchored gained set size (summary)",
        summ131["gained_vs_dyn125"],
        len(anchored131),
    )
    ledger.add(
        "dyn131p2_summary_join",
        src131,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored131
            ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}
        ),
    )
    ledger.add(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)",
        len(rows131),
        sum(1 for row in rows131 if status_by_id[row["sha256"]] == "validation_failed"),
    )
    ledger.add(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(
            1 for row in rows131 if row["dyn125_status"] != status_by_id[row["sha256"]]
        ),
    )
    ledger.add(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid targets from subcluster (summary)",
        summ131["target_kernel_invalid"],
        sum(1 for row in rows131 if row["subcluster"] == "rule3-valid-kernel-invalid"),
    )
    ledger.add(
        "dyn131p2_summary_join",
        src131,
        "open-shell targets from subcluster (summary)",
        summ131["target_open_shell"],
        sum(1 for row in rows131 if row["subcluster"] == "open-shell-3-free-edges"),
    )
    ledger.add(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid causal gains (summary)",
        summ131["gained_kernel_invalid"],
        sum(
            1
            for row in rows131
            if row["subcluster"] == "rule3-valid-kernel-invalid"
            and row["sha256"] in buckets131.won
        ),
    )
    ledger.add(
        "dyn131p2_summary_join",
        src131,
        "open-shell causal gains (summary)",
        summ131["gained_open_shell"],
        sum(
            1
            for row in rows131
            if row["subcluster"] == "open-shell-3-free-edges"
            and row["sha256"] in buckets131.won
        ),
    )
    retained_sample_checks(
        ledger,
        "131p2",
        "dyn-131-phase2",
        summ131,
        read_csv("dyn-131-phase2-regression.csv"),
    )

    # dyn-134 phase 2: ids are part_id here, before arm is before_status.
    rows134 = read_csv("dyn-134-phase2-cohort.csv")
    reg134 = read_csv("dyn-134-phase2-regression.csv")
    summ134 = metric_values("dyn-134-phase2-summary.csv")
    buckets134 = bucketize(
        build_map(rows134, "part_id", "before_status", "after_status")
    )
    buckets134_reg = bucketize(
        build_map(reg134, "part_id", "before_status", "after_status")
    )
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    shared_ticket_checks(
        ledger,
        TicketCase(
            "134p2",
            src134,
            buckets134,
            summ134,
            (
                "cohort_sample_parts",
                "cohort_before_exact",
                "cohort_after_exact",
                "cohort_gained_exact",
                "cohort_lost_exact",
            ),
            {row["part_id"] for row in rows134 if row["movement"] == "gained"},
        ),
        anchor_exact,
        status_by_id,
    )
    ledger.add(
        "dyn134p2_summary_join",
        src134,
        "retained exact from status columns (summary)",
        summ134["cohort_retained_exact"],
        len(buckets134.held),
    )
    ledger.add(
        "dyn134p2_summary_join",
        src134,
        "still refused from after_status (summary)",
        summ134["cohort_still_refused"],
        len(buckets134.stuck),
    )
    ledger.add(
        "dyn134p2_summary_join",
        src134,
        "fit-complete rows from fit_complete column (summary)",
        summ134["cohort_fit_complete"],
        sum(1 for row in rows134 if row["fit_complete"] == "1"),
    )
    ledger.add(
        "dyn134p2_summary_join",
        src134,
        "after rows still at unfitted-faces (summary)",
        summ134["cohort_after_unfitted_faces"],
        sum(1 for row in rows134 if row["after_cause"] == "unfitted-faces"),
    )
    ledger.add(
        "dyn134p2_summary_join",
        src134,
        "after timeout rows from after_cause (summary)",
        summ134["cohort_after_timeouts"],
        sum(1 for row in rows134 if row["after_cause"].startswith("timeout")),
    )
    ledger.add(
        "dyn134p2_anchor",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs anchor file (must be 0)",
        0,
        sum(1 for row in rows134 if row["dyn125_cause"] != cause_by_id[row["part_id"]]),
    )
    ledger.add(
        "dyn134p2_anchor_join_dyn575",
        "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-575 claimed)",
        CLAIMED_575["edge_cause_in_134"],
        sum(1 for row in rows134 if row["before_cause"] == "edge-spline-exceeded"),
    )
    ledger.add(
        "dyn134p2_anchor_join_dyn575",
        "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-575 claimed)",
        CLAIMED_575["band_gain_134"],
        sum(
            1
            for row in rows134
            if row["census_band"] == "no_closed_shell"
            and row["part_id"] in buckets134.won
        ),
    )
    src134_reg = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    ledger.add(
        "dyn134p2_regression",
        src134_reg,
        "regression measured rows (summary)",
        summ134["regression_sample_parts"],
        len(reg134),
    )
    ledger.add(
        "dyn134p2_regression",
        src134_reg,
        "regression lost set size (summary)",
        summ134["regression_lost"],
        len(buckets134_reg.dropped),
    )
    ledger.add(
        "dyn134p2_regression",
        src134_reg,
        "regression before exact_ok (summary)",
        summ134["regression_before_exact"],
        len(buckets134_reg.was_exact),
    )
    ledger.add(
        "dyn134p2_regression",
        src134_reg,
        "regression after exact_ok (summary)",
        summ134["regression_after_exact"],
        len(buckets134_reg.is_exact),
    )
    ledger.add(
        "dyn134p2_regression",
        src134_reg,
        "regression retained set size (summary)",
        summ134["regression_retained"],
        len(buckets134_reg.held),
    )
    ledger.add(
        "dyn134p2_remainder_join_dyn575",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-575 claimed)",
        CLAIMED_575["remainder_134"],
        population_sizes["unfitted-faces"] - len(rows134),
    )

    pools = {
        "126": buckets126,
        "128p2": buckets128,
        "131p2": buckets131,
        "134p2": buckets134,
    }
    anchored_pools = {tag: pools[tag].is_exact - anchor_exact for tag in ORDER}
    overlap_source = (
        "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    )
    for label, pick_won in (("causal", True), ("anchored", False)):
        for first, second in combinations(ORDER, 2):
            if pick_won:
                left, right = pools[first].won, pools[second].won
            else:
                left, right = anchored_pools[first], anchored_pools[second]
            ledger.add(
                f"overlap_{label}",
                overlap_source,
                f"{label} overlap dyn{first} x dyn{second} (dyn-575 claimed)",
                0,
                len(left & right),
            )
    for first, second in combinations(ORDER, 2):
        ledger.add(
            "overlap_cohort",
            overlap_source,
            f"cohort overlap dyn{first} x dyn{second} (dyn-575 claimed)",
            0,
            len(pools[first].universe & pools[second].universe),
        )

    won_union = set().union(*(pools[tag].won for tag in ORDER))
    anchored_union = set().union(*(anchored_pools[tag] for tag in ORDER))
    low = len(anchor_exact) + len(won_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    ledger.add(
        "total_join_dyn575",
        total_source,
        "causal union size equals sum of causal gains",
        sum(len(pools[tag].won) for tag in ORDER),
        len(won_union),
    )
    ledger.add(
        "total_join_dyn575",
        total_source,
        "anchored union size equals sum of anchored gains",
        sum(len(anchored_pools[tag]) for tag in ORDER),
        len(anchored_union),
    )
    ledger.add(
        "total_join_dyn575",
        total_source,
        "causal total baseline plus gains (dyn-575 claimed)",
        CLAIMED_575["low"],
        low,
    )
    ledger.add(
        "total_join_dyn575",
        total_source,
        "anchored total baseline plus gains (dyn-575 claimed)",
        CLAIMED_575["high"],
        high,
    )
    ledger.add(
        "total_join_dyn575",
        total_source,
        "intervening between anchors (anchored minus causal, dyn-575 claimed)",
        CLAIMED_575["high"] - CLAIMED_575["low"],
        high - low,
    )
    ledger.add(
        "total_join_dyn575",
        total_source,
        "reconciliation interval (dyn-575 claimed)",
        f"[{CLAIMED_575['low']}, {CLAIMED_575['high']}]",
        f"[{low}, {high}]",
    )
    ledger.add(
        "total",
        total_source,
        "causal gains already exact in anchor (must be 0)",
        0,
        len(won_union & anchor_exact),
    )
    ledger.add(
        "total",
        total_source,
        "anchored gains already exact in anchor (must be 0)",
        0,
        len(anchored_union & anchor_exact),
    )
    return ledger.rows(), pools, anchored_pools, anchor_exact, len(anchor_rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--check", action="store_true", help="verify --out instead of writing it"
    )
    args = parser.parse_args()
    records, pools, anchored_pools, anchor_exact, anchor_total = run()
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
            writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    matched = sum(1 for row in records if row["result"] == "MATCH")
    causal_sizes = [len(pools[tag].won) for tag in ORDER]
    anchored_sizes = [len(anchored_pools[tag]) for tag in ORDER]
    print(
        f"checks={len(records)} matches={matched} mismatches={len(records) - matched}"
    )
    print(
        f"baseline {len(anchor_exact)}/{anchor_total}; causal {causal_sizes} sum {len(anchor_exact) + sum(causal_sizes)}; "
        f"anchored {anchored_sizes} sum {len(anchor_exact) + sum(anchored_sizes)}; "
        f"interval [{len(anchor_exact) + sum(causal_sizes)}, {len(anchor_exact) + sum(anchored_sizes)}] (accounting spread, not a rerun)"
    )
    return 0 if matched == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
