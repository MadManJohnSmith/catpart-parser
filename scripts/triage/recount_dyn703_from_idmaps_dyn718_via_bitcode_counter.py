#!/usr/bin/env python3
"""dyn-718: independent recount of dyn-703 from committed id transition maps.

CSV-only, no corpus run, no held-out v2, and no STEP or JSONL payload
is opened. For dyn-125 (anchor), dyn-126, dyn-128 phase 2, dyn-131
phase 2 and dyn-134 phase 2, every per-part row is encoded as a
two-bit transition code (before exact, after exact) and tallied with
``Counter``; gained, lost, retained and still-failing id pools are
the code classes of that encoding. A ticket anchored gain is its
exact-after pool minus the dyn-125 exact pool. Flag columns are only
cross-checked against derived pools, and each ticket summary is
joined against counts re-derived from its per-part rows.

The figures dyn-703 published (124 checks, all MATCH, baseline
530/1381, causal 6/23/2/2, anchored 10/34/3/2, interval [563, 579],
zero overlap in 18 id-pool pairs) live in ``CLAIMED_703`` and are
used solely as the expected side of joins. No dyn-703 aggregate
feeds any derivation, no dyn-703 artifact is read at runtime, and
no rerun percentage is claimed: [563, 579] is the spread between
two accountings of the same committed evidence.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_AREA = ROOT / "docs" / "evidence" / "data"
OUTPUT_DEFAULT = DATA_AREA / "dyn-718-dyn703-recount-checks.csv"
COLUMNS = [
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

CLAIMED_703 = {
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


def load_rows(name: str) -> list[dict[str, str]]:
    with (DATA_AREA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_metric_map(name: str) -> dict[str, str]:
    pairs = ((row["metric"], row["value"]) for row in load_rows(name))
    return dict(pairs)


@dataclass
class Pool:
    universe: frozenset[str]
    before: frozenset[str]
    after: frozenset[str]
    gained: frozenset[str]
    lost: frozenset[str]
    retained: frozenset[str]
    stuck: frozenset[str]
    tally: Counter[int] = field(default_factory=Counter)


def pool_from_rows(
    rows: list[dict[str, str]], id_column: str, before_column: str, after_column: str
) -> Pool:
    # Code = 2*before_exact + after_exact, so 0=stuck, 1=gained,
    # 2=lost, 3=retained. Pools are the id classes of each code.
    classes: dict[int, list[str]] = defaultdict(list)
    for row in rows:
        code = 2 * int(row[before_column] == EXACT) + int(row[after_column] == EXACT)
        classes[code].append(row[id_column])
    tally: Counter[int] = Counter()
    for code, ids in classes.items():
        tally[code] = len(ids)
    stuck = frozenset(classes.get(0, ()))
    gained = frozenset(classes.get(1, ()))
    lost = frozenset(classes.get(2, ()))
    retained = frozenset(classes.get(3, ()))
    return Pool(
        universe=stuck | gained | lost | retained,
        before=lost | retained,
        after=gained | retained,
        gained=gained,
        lost=lost,
        retained=retained,
        stuck=stuck,
        tally=tally,
    )


def discordant(flags: Iterable[bool]) -> int:
    return Counter(flags)[True]


class Ledger:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str, str, object, object]] = []

    def register(
        self,
        category: str,
        source: str,
        description: str,
        expected: object,
        observed: object,
    ) -> None:
        self.entries.append((category, source, description, expected, observed))

    def render(self) -> list[dict[str, str]]:
        rows = []
        for position, entry in enumerate(self.entries, start=1):
            category, source, description, expected, observed = entry
            rows.append(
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
        return rows


def register_core_ticket(
    ledger: Ledger,
    *,
    tag: str,
    source: str,
    rows: list[dict[str, str]],
    id_column: str,
    before_column: str,
    after_column: str,
    summary: dict[str, str],
    summary_keys: tuple[str, ...],
    flagged_gained: set[str],
    anchor_exact: frozenset[str],
    anchor_ids: frozenset[str],
) -> tuple[Pool, frozenset[str]]:
    prefix = f"dyn{tag}"
    joined = f"{prefix}_join_dyn703"
    pool = pool_from_rows(rows, id_column, before_column, after_column)
    tally = pool.tally
    core = (
        (
            f"{prefix}_summary_join",
            "measured rows (summary)",
            summary[summary_keys[0]],
            sum(tally.values()),
        ),
        (
            f"{prefix}_summary_join",
            "before exact_ok from status columns (summary)",
            summary[summary_keys[1]],
            tally[2] + tally[3],
        ),
        (
            f"{prefix}_summary_join",
            "after exact_ok from status columns (summary)",
            summary[summary_keys[2]],
            tally[1] + tally[3],
        ),
        (
            f"{prefix}_summary_join",
            "causal gained set size (summary)",
            summary[summary_keys[3]],
            tally[1],
        ),
        (
            f"{prefix}_summary_join",
            "causal lost set size (summary)",
            summary[summary_keys[4]],
            tally[2],
        ),
    )
    for category, description, expected, observed in core:
        ledger.register(category, source, description, expected, observed)
    ledger.register(
        f"{prefix}_flag_join",
        source,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        len(pool.gained.symmetric_difference(flagged_gained)),
    )
    anchored = pool.after.difference(anchor_exact)
    ledger.register(
        joined,
        source,
        "causal gained (dyn-703 claimed)",
        CLAIMED_703["causal"][tag],
        tally[1],
    )
    ledger.register(
        joined,
        source,
        "anchored gained (dyn-703 claimed)",
        CLAIMED_703["anchored"][tag],
        len(anchored),
    )
    ledger.register(
        joined,
        source,
        "anchored minus causal (intervening retained, dyn-703 claimed)",
        CLAIMED_703["anchored"][tag] - CLAIMED_703["causal"][tag],
        len(anchored) - tally[1],
    )
    ledger.register(
        f"{prefix}_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(pool.gained.intersection(anchor_exact)),
    )
    ledger.register(
        f"{prefix}_anchor",
        source,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        len(pool.universe.difference(anchor_ids)),
    )
    return pool, anchored


def register_regression_flags(
    ledger: Ledger,
    tag: str,
    stem: str,
    summary: dict[str, str],
    rows: list[dict[str, str]],
) -> None:
    source = f"{stem}-summary.csv;{stem}-regression.csv"
    category = f"dyn{tag}_regression"
    after_tally = Counter(row["after_status"] for row in rows)
    flag_pairs = Counter(
        (row["retained"] == "1", row["after_status"] == EXACT) for row in rows
    )
    retained_flag_count = Counter(row["retained"] for row in rows)["1"]
    flag_mismatches = flag_pairs[(True, False)] + flag_pairs[(False, True)]
    ledger.register(
        category,
        source,
        "regression measured rows (summary)",
        summary["regression_sample_parts"],
        len(rows),
    )
    ledger.register(
        category,
        source,
        "regression lost from after_status (summary)",
        summary["regression_lost"],
        len(rows) - after_tally[EXACT],
    )
    ledger.register(
        category,
        source,
        "regression retained flag count (summary)",
        summary["regression_retained"],
        retained_flag_count,
    )
    ledger.register(
        category,
        f"{stem}-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        flag_mismatches,
    )


def derive_all_checks() -> tuple[
    list[dict[str, str]], dict[str, Pool], dict[str, frozenset[str]], int, int
]:
    ledger = Ledger()
    anchor_rows = load_rows("dyn-125-dev-parts.csv")
    status_by_id = {row["sha256"]: row["status"] for row in anchor_rows}
    cause_by_id = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = frozenset(
        pid for pid, status in status_by_id.items() if status == EXACT
    )
    anchor_ids = frozenset(status_by_id)
    headline_by_row = {row["row"]: row for row in load_rows("dyn-125-dev-summary.csv")}
    headline = headline_by_row["all_dev_parts"]
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    anchor_status_tally: Counter[tuple[str, str]] = Counter(
        (row["status"], row["primary_cause"]) for row in anchor_rows
    )
    ledger.register(
        "baseline",
        src125,
        "denominator (summary)",
        headline["denominator"],
        len(anchor_rows),
    )
    ledger.register(
        "baseline",
        src125,
        "exact_ok count from status column (summary)",
        headline["exact_ok"],
        len(anchor_exact),
    )
    ledger.register(
        "baseline",
        "dyn-125-dev-parts.csv",
        "unique part ids equal row count",
        len(anchor_rows),
        len(status_by_id),
    )
    ledger.register(
        "baseline_join_dyn703",
        "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-703 claimed)",
        CLAIMED_703["baseline_exact"],
        len(anchor_exact),
    )
    ledger.register(
        "baseline_join_dyn703",
        "dyn-125-dev-parts.csv",
        "total parts (dyn-703 claimed)",
        CLAIMED_703["baseline_total"],
        len(anchor_rows),
    )
    population_sizes: dict[str, int] = {}
    for cause_name in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces"):
        size = anchor_status_tally[("emitter_refused", cause_name)]
        population_sizes[cause_name] = size
        ledger.register(
            "dyn125_population_join_dyn703",
            "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause_name} (dyn-703 claimed)",
            CLAIMED_703["populations"][cause_name],
            size,
        )

    sample126 = load_rows("dyn-126-sample-parts.csv")
    cohort126 = [r for r in sample126 if r["population"] == "cohort_no_closed_shell"]
    slice126 = [r for r in sample126 if r["population"] == "regression_exact_ok"]
    summ126_by_pop = {
        row["population"]: row for row in load_rows("dyn-126-summary.csv")
    }
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    pool126, _anch126 = register_core_ticket(
        ledger,
        tag="126",
        source=src126,
        rows=cohort126,
        id_column="sha256",
        before_column="before_status",
        after_column="after_status",
        summary=dict(summ126_by_pop["cohort_no_closed_shell"]),
        summary_keys=(
            "sample_size",
            "before_exact",
            "after_exact",
            "gained_exact",
            "lost_exact",
        ),
        flagged_gained={
            r["sha256"] for r in cohort126 if r["outcome"] == "gained_exact"
        },
        anchor_exact=anchor_exact,
        anchor_ids=anchor_ids,
    )
    pool126_reg = pool_from_rows(slice126, "sha256", "before_status", "after_status")
    cohort126_summary = summ126_by_pop["cohort_no_closed_shell"]
    ledger.register(
        "dyn126_summary_join",
        src126,
        "retained exact from status columns (summary)",
        cohort126_summary["retained_exact"],
        pool126.tally[3],
    )
    ledger.register(
        "dyn126_summary_join",
        src126,
        "still failing from after_status (summary)",
        cohort126_summary["still_failing"],
        pool126.tally[0],
    )
    ledger.register(
        "dyn126_anchor",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)",
        0,
        discordant(cause_by_id[r["sha256"]] != "no-closed-shell" for r in cohort126),
    )
    ledger.register(
        "dyn126_regression",
        src126,
        "regression measured rows (summary)",
        summ126_by_pop["regression_exact_ok"]["sample_size"],
        len(slice126),
    )
    ledger.register(
        "dyn126_regression",
        src126,
        "regression lost set size (summary)",
        summ126_by_pop["regression_exact_ok"]["lost_exact"],
        pool126_reg.tally[2],
    )
    ledger.register(
        "dyn126_regression_join_dyn703",
        "dyn-126-sample-parts.csv",
        "regression lost (dyn-703 claimed)",
        0,
        pool126_reg.tally[2],
    )
    ledger.register(
        "dyn126_remainder_join_dyn703",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-703 claimed)",
        CLAIMED_703["remainder_126"],
        population_sizes["no-closed-shell"] - len(cohort126),
    )

    rows128 = load_rows("dyn-128-phase2-cohort.csv")
    summ128 = load_metric_map("dyn-128-phase2-summary.csv")
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    pool128, anchored128 = register_core_ticket(
        ledger,
        tag="128p2",
        source=src128,
        rows=rows128,
        id_column="sha256",
        before_column="same_base_before_status",
        after_column="after_status",
        summary=summ128,
        summary_keys=(
            "cohort_parts",
            "same_base_before_exact_ok",
            "after_exact_ok",
            "gained_vs_same_base",
            "lost_vs_same_base",
        ),
        flagged_gained={
            r["sha256"] for r in rows128 if r["gained_vs_same_base"] == "1"
        },
        anchor_exact=anchor_exact,
        anchor_ids=anchor_ids,
    )
    flag128 = {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}
    d1_tally: Counter[tuple[bool, bool, bool]] = Counter(
        (
            r["same_base_before_status"] == EXACT,
            r["d1_only_status"] == EXACT,
            r["after_status"] == EXACT,
        )
        for r in rows128
    )
    ledger.register(
        "dyn128p2_summary_join",
        src128,
        "anchored gained set size (summary)",
        summ128["gained_vs_dyn125"],
        len(anchored128),
    )
    ledger.register(
        "dyn128p2_summary_join",
        src128,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(anchored128.symmetric_difference(flag128)),
    )
    ledger.register(
        "dyn128p2_summary_join",
        src128,
        "anchor exact_ok rows in cohort (summary)",
        summ128["dyn125_before_exact_ok"],
        len([r for r in rows128 if r["sha256"] in anchor_exact]),
    )
    ledger.register(
        "dyn128p2_summary_join",
        "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        discordant(r["dyn125_status"] != status_by_id[r["sha256"]] for r in rows128),
    )
    d1_detail = (
        (
            "D1-only exact_ok from d1_only_status (summary)",
            "d1_only_exact_ok",
            sum(c for (_b, d1, _a), c in d1_tally.items() if d1),
        ),
        (
            "D1 causal gained from status columns (summary)",
            "gained_d1_vs_same_base",
            sum(c for (b, d1, _a), c in d1_tally.items() if not b and d1),
        ),
        (
            "D2 gained over D1 from status columns (summary)",
            "gained_d2_over_d1",
            sum(c for (_b, d1, a), c in d1_tally.items() if not d1 and a),
        ),
        (
            "D1 lost from status columns (summary)",
            "lost_d1_vs_same_base",
            sum(c for (b, d1, _a), c in d1_tally.items() if b and not d1),
        ),
        (
            "D2 lost from status columns (summary)",
            "lost_d2_over_d1",
            sum(c for (_b, d1, a), c in d1_tally.items() if d1 and not a),
        ),
    )
    for description, metric, observed in d1_detail:
        ledger.register(
            "dyn128p2_summary_join", src128, description, summ128[metric], observed
        )
    register_regression_flags(
        ledger,
        "128p2",
        "dyn-128-phase2",
        summ128,
        load_rows("dyn-128-phase2-regression.csv"),
    )

    rows131 = load_rows("dyn-131-phase2-parts.csv")
    summ131 = load_metric_map("dyn-131-phase2-summary.csv")
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    pool131, anchored131 = register_core_ticket(
        ledger,
        tag="131p2",
        source=src131,
        rows=rows131,
        id_column="sha256",
        before_column="same_base_before_status",
        after_column="after_status",
        summary=summ131,
        summary_keys=(
            "target_parts",
            "same_base_before_exact_ok",
            "after_exact_ok",
            "gained_vs_same_base",
            "lost_vs_same_base",
        ),
        flagged_gained={
            r["sha256"] for r in rows131 if r["gained_vs_same_base"] == "1"
        },
        anchor_exact=anchor_exact,
        anchor_ids=anchor_ids,
    )
    subcluster_tally = Counter(r["subcluster"] for r in rows131)
    gain_by_subcluster = Counter(
        r["subcluster"] for r in rows131 if r["sha256"] in pool131.gained
    )
    ledger.register(
        "dyn131p2_summary_join",
        src131,
        "anchored gained set size (summary)",
        summ131["gained_vs_dyn125"],
        len(anchored131),
    )
    ledger.register(
        "dyn131p2_summary_join",
        src131,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored131.symmetric_difference(
                {r["sha256"] for r in rows131 if r["gained_vs_dyn125"] == "1"}
            )
        ),
    )
    ledger.register(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)",
        len(rows131),
        Counter(status_by_id[r["sha256"]] for r in rows131)["validation_failed"],
    )
    ledger.register(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        discordant(r["dyn125_status"] != status_by_id[r["sha256"]] for r in rows131),
    )
    sub_detail = (
        (
            "kernel-invalid targets from subcluster (summary)",
            "target_kernel_invalid",
            subcluster_tally["rule3-valid-kernel-invalid"],
        ),
        (
            "open-shell targets from subcluster (summary)",
            "target_open_shell",
            subcluster_tally["open-shell-3-free-edges"],
        ),
        (
            "kernel-invalid causal gains (summary)",
            "gained_kernel_invalid",
            gain_by_subcluster["rule3-valid-kernel-invalid"],
        ),
        (
            "open-shell causal gains (summary)",
            "gained_open_shell",
            gain_by_subcluster["open-shell-3-free-edges"],
        ),
    )
    for description, metric, observed in sub_detail:
        ledger.register(
            "dyn131p2_summary_join", src131, description, summ131[metric], observed
        )
    register_regression_flags(
        ledger,
        "131p2",
        "dyn-131-phase2",
        summ131,
        load_rows("dyn-131-phase2-regression.csv"),
    )

    rows134 = load_rows("dyn-134-phase2-cohort.csv")
    reg134 = load_rows("dyn-134-phase2-regression.csv")
    summ134 = load_metric_map("dyn-134-phase2-summary.csv")
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    pool134, _anch134 = register_core_ticket(
        ledger,
        tag="134p2",
        source=src134,
        rows=rows134,
        id_column="part_id",
        before_column="before_status",
        after_column="after_status",
        summary=summ134,
        summary_keys=(
            "cohort_sample_parts",
            "cohort_before_exact",
            "cohort_after_exact",
            "cohort_gained_exact",
            "cohort_lost_exact",
        ),
        flagged_gained={r["part_id"] for r in rows134 if r["movement"] == "gained"},
        anchor_exact=anchor_exact,
        anchor_ids=anchor_ids,
    )
    pool134_reg = pool_from_rows(reg134, "part_id", "before_status", "after_status")
    after_cause_tally = Counter(r["after_cause"] for r in rows134)
    extra134 = (
        (
            "dyn134p2_summary_join",
            "retained exact from status columns (summary)",
            summ134["cohort_retained_exact"],
            pool134.tally[3],
        ),
        (
            "dyn134p2_summary_join",
            "still refused from after_status (summary)",
            summ134["cohort_still_refused"],
            pool134.tally[0],
        ),
        (
            "dyn134p2_summary_join",
            "fit-complete rows from fit_complete column (summary)",
            summ134["cohort_fit_complete"],
            Counter(r["fit_complete"] for r in rows134)["1"],
        ),
        (
            "dyn134p2_summary_join",
            "after rows still at unfitted-faces (summary)",
            summ134["cohort_after_unfitted_faces"],
            after_cause_tally["unfitted-faces"],
        ),
        (
            "dyn134p2_summary_join",
            "after timeout rows from after_cause (summary)",
            summ134["cohort_after_timeouts"],
            sum(
                c
                for cause, c in after_cause_tally.items()
                if cause.startswith("timeout")
            ),
        ),
        (
            "dyn134p2_anchor",
            "cohort dyn125_cause mismatches vs anchor file (must be 0)",
            0,
            discordant(r["dyn125_cause"] != cause_by_id[r["part_id"]] for r in rows134),
        ),
    )
    for category, description, expected, observed in extra134:
        source = (
            "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv"
            if category == "dyn134p2_anchor"
            else src134
        )
        ledger.register(category, source, description, expected, observed)
    ledger.register(
        "dyn134p2_anchor_join_dyn703",
        "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-703 claimed)",
        CLAIMED_703["edge_cause_in_134"],
        Counter(r["before_cause"] for r in rows134)["edge-spline-exceeded"],
    )
    ledger.register(
        "dyn134p2_anchor_join_dyn703",
        "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-703 claimed)",
        CLAIMED_703["band_gain_134"],
        len(
            {
                r["part_id"] for r in rows134 if r["census_band"] == "no_closed_shell"
            }.intersection(pool134.gained)
        ),
    )
    src134_reg = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    reg134_detail = (
        ("regression measured rows (summary)", "regression_sample_parts", len(reg134)),
        ("regression lost set size (summary)", "regression_lost", pool134_reg.tally[2]),
        (
            "regression before exact_ok (summary)",
            "regression_before_exact",
            pool134_reg.tally[2] + pool134_reg.tally[3],
        ),
        (
            "regression after exact_ok (summary)",
            "regression_after_exact",
            pool134_reg.tally[1] + pool134_reg.tally[3],
        ),
        (
            "regression retained set size (summary)",
            "regression_retained",
            pool134_reg.tally[3],
        ),
    )
    for description, metric, observed in reg134_detail:
        ledger.register(
            "dyn134p2_regression", src134_reg, description, summ134[metric], observed
        )
    ledger.register(
        "dyn134p2_remainder_join_dyn703",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-703 claimed)",
        CLAIMED_703["remainder_134"],
        population_sizes["unfitted-faces"] - len(rows134),
    )

    pools = {"126": pool126, "128p2": pool128, "131p2": pool131, "134p2": pool134}
    anchored_pools = {tag: pools[tag].after.difference(anchor_exact) for tag in ORDER}
    overlap_source = (
        "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    )
    for label, pick in (
        ("causal", lambda p: p.gained),
        ("anchored", None),
    ):
        for first, second in combinations(ORDER, 2):
            if pick is None:
                left, right = anchored_pools[first], anchored_pools[second]
            else:
                left, right = pick(pools[first]), pick(pools[second])
            ledger.register(
                f"overlap_{label}",
                overlap_source,
                f"{label} overlap dyn{first} x dyn{second} (dyn-703 claimed)",
                0,
                0 if left.isdisjoint(right) else len(left.intersection(right)),
            )
    for first, second in combinations(ORDER, 2):
        ledger.register(
            "overlap_cohort",
            overlap_source,
            f"cohort overlap dyn{first} x dyn{second} (dyn-703 claimed)",
            0,
            0
            if pools[first].universe.isdisjoint(pools[second].universe)
            else len(pools[first].universe.intersection(pools[second].universe)),
        )
    won_union = frozenset().union(*(pools[tag].gained for tag in ORDER))
    anchored_union = frozenset().union(*(anchored_pools[tag] for tag in ORDER))
    low = len(anchor_exact) + len(won_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    total_detail = (
        (
            "total_join_dyn703",
            "causal union size equals sum of causal gains",
            sum(pools[tag].tally[1] for tag in ORDER),
            len(won_union),
        ),
        (
            "total_join_dyn703",
            "anchored union size equals sum of anchored gains",
            sum(len(anchored_pools[tag]) for tag in ORDER),
            len(anchored_union),
        ),
        (
            "total_join_dyn703",
            "causal total baseline plus gains (dyn-703 claimed)",
            CLAIMED_703["low"],
            low,
        ),
        (
            "total_join_dyn703",
            "anchored total baseline plus gains (dyn-703 claimed)",
            CLAIMED_703["high"],
            high,
        ),
        (
            "total_join_dyn703",
            "intervening between anchors (anchored minus causal, dyn-703 claimed)",
            CLAIMED_703["high"] - CLAIMED_703["low"],
            high - low,
        ),
        (
            "total_join_dyn703",
            "reconciliation interval (dyn-703 claimed)",
            f"[{CLAIMED_703['low']}, {CLAIMED_703['high']}]",
            f"[{low}, {high}]",
        ),
        (
            "total",
            "causal gains already exact in anchor (must be 0)",
            0,
            len(won_union.intersection(anchor_exact)),
        ),
        (
            "total",
            "anchored gains already exact in anchor (must be 0)",
            0,
            len(anchored_union.intersection(anchor_exact)),
        ),
    )
    for category, description, expected, observed in total_detail:
        ledger.register(category, total_source, description, expected, observed)
    return ledger.render(), pools, anchored_pools, len(anchor_exact), len(anchor_rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT_DEFAULT)
    parser.add_argument(
        "--check", action="store_true", help="verify --out instead of writing it"
    )
    args = parser.parse_args()
    records, pools, anchored_pools, anchor_size, anchor_total = derive_all_checks()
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
    causal_sizes = [pools[tag].tally[1] for tag in ORDER]
    anchored_sizes = [len(anchored_pools[tag]) for tag in ORDER]
    print(
        f"checks={len(records)} matches={matched} mismatches={len(records) - matched}"
    )
    print(
        f"baseline {anchor_size}/{anchor_total}; causal {causal_sizes} sum "
        f"{anchor_size + sum(causal_sizes)}; anchored {anchored_sizes} sum "
        f"{anchor_size + sum(anchored_sizes)}; interval "
        f"[{anchor_size + sum(causal_sizes)}, {anchor_size + sum(anchored_sizes)}] "
        f"(accounting spread, not a rerun)"
    )
    return 0 if matched == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
