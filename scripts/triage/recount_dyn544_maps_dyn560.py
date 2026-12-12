#!/usr/bin/env python3
"""dyn-560: independent recount of dyn-544 from committed transition maps.

For every source ticket the part ids are loaded into a map
``id -> (exact_before, exact_after)`` read only from its before/after
status columns.  Gained, lost, kept and stuck sets are comprehension
results over that map; the anchored gain of a ticket is its exact-after
set minus the dyn-125 exact set.  Flag columns (``outcome``,
``gained_vs_same_base``, ``movement``, ``retained``, ...) are only
confronted with the derived sets.  The figures dyn-544 published
(124 checks, baseline 530/1381, causal 6/23/2/2, anchored 10/34/3/2,
interval [563, 579], zero overlaps in 18 pairs) appear solely as the
expected side of join checks and never feed a derivation.  No dyn-544
artifact is read at runtime and none is edited.  Only committed CSVs
under ``docs/evidence/data/`` are opened: no corpus payload, STEP,
runtime JSONL or held-out v2 data, and no rerun rate is claimed.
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
DEFAULT_OUT = DATA_DIR / "dyn-560-dyn544-recount-checks.csv"
HEADER = [
    "check_id",
    "category",
    "source",
    "description",
    "expected",
    "observed",
    "result",
]
EXACT_OK = "exact_ok"
TICKETS = ("126", "128p2", "131p2", "134p2")

PUBLISHED = {
    "baseline_exact": 530,
    "baseline_total": 1381,
    "pop_no_closed_shell": 311,
    "pop_edge_spline": 134,
    "pop_unfitted": 298,
    "causal": {"126": 6, "128p2": 23, "131p2": 2, "134p2": 2},
    "anchored": {"126": 10, "128p2": 34, "131p2": 3, "134p2": 2},
    "remainder_126": 211,
    "remainder_134": 199,
    "edge_cause_in_134_cohort": 3,
    "no_closed_shell_band_gain_134": 1,
    "low": 563,
    "high": 579,
}


@dataclass(frozen=True)
class TransitionSets:
    cohort: frozenset[str]
    before: frozenset[str]
    after: frozenset[str]
    gained: frozenset[str]
    lost: frozenset[str]
    kept: frozenset[str]
    stuck: frozenset[str]


def read_rows(filename: str) -> list[dict[str, str]]:
    with (DATA_DIR / filename).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_values(filename: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_rows(filename)}


def build_map(
    rows: list[dict[str, str]], id_key: str, before_key: str, after_key: str
) -> dict[str, tuple[bool, bool]]:
    return {
        row[id_key]: (row[before_key] == EXACT_OK, row[after_key] == EXACT_OK)
        for row in rows
    }


def sets_of(tmap: dict[str, tuple[bool, bool]]) -> TransitionSets:
    before = frozenset(pid for pid, (was, _) in tmap.items() if was)
    after = frozenset(pid for pid, (_, now) in tmap.items() if now)
    cohort = frozenset(tmap)
    return TransitionSets(
        cohort=cohort,
        before=before,
        after=after,
        gained=after - before,
        lost=before - after,
        kept=before & after,
        stuck=cohort - after,
    )


class Checker:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str, object, object]] = []

    def add(
        self,
        category: str,
        source: str,
        description: str,
        expected: object,
        observed: object,
    ) -> None:
        self.rows.append((category, source, description, expected, observed))

    def records(self) -> list[dict[str, str]]:
        return [
            {
                "check_id": f"C{i:03d}",
                "category": cat,
                "source": src,
                "description": desc,
                "expected": str(exp),
                "observed": str(obs),
                "result": "MATCH" if str(exp) == str(obs) else "MISMATCH",
            }
            for i, (cat, src, desc, exp, obs) in enumerate(self.rows, start=1)
        ]


def common_checks(
    chk: Checker,
    tag: str,
    source: str,
    sets: TransitionSets,
    summary_row: dict[str, str],
    keys: tuple[str, str, str, str, str],
    flagged_gained: set[str],
    anchor_exact: frozenset[str],
    anchor_status: dict[str, str],
) -> frozenset[str]:
    anchored = sets.after - anchor_exact
    prefix = f"dyn{tag}"
    chk.add(
        f"{prefix}_summary_join",
        source,
        "measured rows (summary)",
        summary_row[keys[0]],
        len(sets.cohort),
    )
    chk.add(
        f"{prefix}_summary_join",
        source,
        "before exact_ok from status columns (summary)",
        summary_row[keys[1]],
        len(sets.before),
    )
    chk.add(
        f"{prefix}_summary_join",
        source,
        "after exact_ok from status columns (summary)",
        summary_row[keys[2]],
        len(sets.after),
    )
    chk.add(
        f"{prefix}_summary_join",
        source,
        "causal gained set size (summary)",
        summary_row[keys[3]],
        len(sets.gained),
    )
    chk.add(
        f"{prefix}_summary_join",
        source,
        "causal lost set size (summary)",
        summary_row[keys[4]],
        len(sets.lost),
    )
    chk.add(
        f"{prefix}_flag_join",
        source,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        len(sets.gained ^ flagged_gained),
    )
    chk.add(
        f"{prefix}_join_dyn544",
        source,
        "causal gained (dyn-544 claimed)",
        PUBLISHED["causal"][tag],
        len(sets.gained),
    )
    chk.add(
        f"{prefix}_join_dyn544",
        source,
        "anchored gained (dyn-544 claimed)",
        PUBLISHED["anchored"][tag],
        len(anchored),
    )
    chk.add(
        f"{prefix}_join_dyn544",
        source,
        "anchored minus causal (intervening retained, dyn-544 claimed)",
        PUBLISHED["anchored"][tag] - PUBLISHED["causal"][tag],
        len(anchored) - len(sets.gained),
    )
    chk.add(
        f"{prefix}_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(sets.gained & anchor_exact),
    )
    chk.add(
        f"{prefix}_anchor",
        source,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        sum(1 for pid in sets.cohort if pid not in anchor_status),
    )
    return anchored


def retained_regression_checks(
    chk: Checker, tag: str, summary: dict[str, str], rows: list[dict[str, str]]
) -> None:
    stem = {"128p2": "dyn-128-phase2", "131p2": "dyn-131-phase2"}[tag]
    src = f"{stem}-summary.csv;{stem}-regression.csv"
    prefix = f"dyn{tag}_regression"
    chk.add(
        prefix,
        src,
        "regression measured rows (summary)",
        summary["regression_sample_parts"],
        len(rows),
    )
    chk.add(
        prefix,
        src,
        "regression lost from after_status (summary)",
        summary["regression_lost"],
        sum(1 for r in rows if r["after_status"] != EXACT_OK),
    )
    chk.add(
        prefix,
        src,
        "regression retained flag count (summary)",
        summary["regression_retained"],
        sum(1 for r in rows if r["retained"] == "1"),
    )
    chk.add(
        prefix,
        f"{stem}-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        sum(
            1 for r in rows if (r["retained"] == "1") != (r["after_status"] == EXACT_OK)
        ),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--check", action="store_true", help="verify --out instead of writing it"
    )
    args = parser.parse_args()

    chk = Checker()

    # Anchor: dyn-125 baseline, rebuilt from its per-part status column.
    anchor_rows = read_rows("dyn-125-dev-parts.csv")
    anchor_status = {r["sha256"]: r["status"] for r in anchor_rows}
    anchor_cause = {r["sha256"]: r["primary_cause"] for r in anchor_rows}
    anchor_exact = frozenset(
        pid for pid, status in anchor_status.items() if status == EXACT_OK
    )
    head125 = next(
        r for r in read_rows("dyn-125-dev-summary.csv") if r["row"] == "all_dev_parts"
    )
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    chk.add(
        "baseline",
        src125,
        "denominator (summary)",
        head125["denominator"],
        len(anchor_rows),
    )
    chk.add(
        "baseline",
        src125,
        "exact_ok count from status column (summary)",
        head125["exact_ok"],
        len(anchor_exact),
    )
    chk.add(
        "baseline",
        "dyn-125-dev-parts.csv",
        "unique part ids equal row count",
        len(anchor_rows),
        len(anchor_status),
    )
    chk.add(
        "baseline_join_dyn544",
        "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-544 claimed)",
        PUBLISHED["baseline_exact"],
        len(anchor_exact),
    )
    chk.add(
        "baseline_join_dyn544",
        "dyn-125-dev-parts.csv",
        "total parts (dyn-544 claimed)",
        PUBLISHED["baseline_total"],
        len(anchor_rows),
    )

    populations: dict[str, int] = {}
    for cause, published_key in (
        ("no-closed-shell", "pop_no_closed_shell"),
        ("edge-spline-exceeded", "pop_edge_spline"),
        ("unfitted-faces", "pop_unfitted"),
    ):
        populations[cause] = sum(
            1
            for r in anchor_rows
            if r["status"] == "emitter_refused" and r["primary_cause"] == cause
        )
        chk.add(
            "dyn125_population_join_dyn544",
            "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-544 claimed)",
            PUBLISHED[published_key],
            populations[cause],
        )

    # dyn-126: cohort and regression populations share the sample file.
    sample126 = read_rows("dyn-126-sample-parts.csv")
    cohort126 = [r for r in sample126 if r["population"] == "cohort_no_closed_shell"]
    reg126_rows = [r for r in sample126 if r["population"] == "regression_exact_ok"]
    summ126 = {r["population"]: r for r in read_rows("dyn-126-summary.csv")}
    sets126 = sets_of(build_map(cohort126, "sha256", "before_status", "after_status"))
    reg126 = sets_of(build_map(reg126_rows, "sha256", "before_status", "after_status"))
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    common_checks(
        chk,
        "126",
        src126,
        sets126,
        summ126["cohort_no_closed_shell"],
        ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        {r["sha256"] for r in cohort126 if r["outcome"] == "gained_exact"},
        anchor_exact,
        anchor_status,
    )
    chk.add(
        "dyn126_summary_join",
        src126,
        "retained exact from status columns (summary)",
        summ126["cohort_no_closed_shell"]["retained_exact"],
        len(sets126.kept),
    )
    chk.add(
        "dyn126_summary_join",
        src126,
        "still failing from after_status (summary)",
        summ126["cohort_no_closed_shell"]["still_failing"],
        len(sets126.stuck),
    )
    chk.add(
        "dyn126_anchor",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)",
        0,
        sum(1 for r in cohort126 if anchor_cause[r["sha256"]] != "no-closed-shell"),
    )
    chk.add(
        "dyn126_regression",
        src126,
        "regression measured rows (summary)",
        summ126["regression_exact_ok"]["sample_size"],
        len(reg126_rows),
    )
    chk.add(
        "dyn126_regression",
        src126,
        "regression lost set size (summary)",
        summ126["regression_exact_ok"]["lost_exact"],
        len(reg126.lost),
    )
    chk.add(
        "dyn126_regression_join_dyn544",
        "dyn-126-sample-parts.csv",
        "regression lost (dyn-544 claimed)",
        0,
        len(reg126.lost),
    )
    chk.add(
        "dyn126_remainder_join_dyn544",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-544 claimed)",
        PUBLISHED["remainder_126"],
        populations["no-closed-shell"] - len(cohort126),
    )

    # dyn-128 phase 2: same-base before, D1-only midpoint, after.
    rows128 = read_rows("dyn-128-phase2-cohort.csv")
    summ128 = metric_values("dyn-128-phase2-summary.csv")
    sets128 = sets_of(
        build_map(rows128, "sha256", "same_base_before_status", "after_status")
    )
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    anchored128 = common_checks(
        chk,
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
        anchor_status,
    )
    chk.add(
        "dyn128p2_summary_join",
        src128,
        "anchored gained set size (summary)",
        summ128["gained_vs_dyn125"],
        len(anchored128),
    )
    chk.add(
        "dyn128p2_summary_join",
        src128,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored128 ^ {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}
        ),
    )
    chk.add(
        "dyn128p2_summary_join",
        src128,
        "anchor exact_ok rows in cohort (summary)",
        summ128["dyn125_before_exact_ok"],
        sum(1 for r in rows128 if r["sha256"] in anchor_exact),
    )
    chk.add(
        "dyn128p2_summary_join",
        "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(1 for r in rows128 if r["dyn125_status"] != anchor_status[r["sha256"]]),
    )
    chk.add(
        "dyn128p2_summary_join",
        src128,
        "D1-only exact_ok from d1_only_status (summary)",
        summ128["d1_only_exact_ok"],
        sum(1 for r in rows128 if r["d1_only_status"] == EXACT_OK),
    )
    chk.add(
        "dyn128p2_summary_join",
        src128,
        "D1 causal gained from status columns (summary)",
        summ128["gained_d1_vs_same_base"],
        sum(
            1
            for r in rows128
            if r["same_base_before_status"] != EXACT_OK
            and r["d1_only_status"] == EXACT_OK
        ),
    )
    chk.add(
        "dyn128p2_summary_join",
        src128,
        "D2 gained over D1 from status columns (summary)",
        summ128["gained_d2_over_d1"],
        sum(
            1
            for r in rows128
            if r["d1_only_status"] != EXACT_OK and r["after_status"] == EXACT_OK
        ),
    )
    chk.add(
        "dyn128p2_summary_join",
        src128,
        "D1 lost from status columns (summary)",
        summ128["lost_d1_vs_same_base"],
        sum(
            1
            for r in rows128
            if r["same_base_before_status"] == EXACT_OK
            and r["d1_only_status"] != EXACT_OK
        ),
    )
    chk.add(
        "dyn128p2_summary_join",
        src128,
        "D2 lost from status columns (summary)",
        summ128["lost_d2_over_d1"],
        sum(
            1
            for r in rows128
            if r["d1_only_status"] == EXACT_OK and r["after_status"] != EXACT_OK
        ),
    )
    retained_regression_checks(
        chk, "128p2", summ128, read_rows("dyn-128-phase2-regression.csv")
    )

    # dyn-131 phase 2: designed targets, split by subcluster.
    rows131 = read_rows("dyn-131-phase2-parts.csv")
    summ131 = metric_values("dyn-131-phase2-summary.csv")
    sets131 = sets_of(
        build_map(rows131, "sha256", "same_base_before_status", "after_status")
    )
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    anchored131 = common_checks(
        chk,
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
        anchor_status,
    )
    chk.add(
        "dyn131p2_summary_join",
        src131,
        "anchored gained set size (summary)",
        summ131["gained_vs_dyn125"],
        len(anchored131),
    )
    chk.add(
        "dyn131p2_summary_join",
        src131,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(
            anchored131 ^ {r["sha256"] for r in rows131 if r["gained_vs_dyn125"] == "1"}
        ),
    )
    chk.add(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)",
        len(rows131),
        sum(1 for r in rows131 if anchor_status[r["sha256"]] == "validation_failed"),
    )
    chk.add(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(1 for r in rows131 if r["dyn125_status"] != anchor_status[r["sha256"]]),
    )
    chk.add(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid targets from subcluster (summary)",
        summ131["target_kernel_invalid"],
        sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid"),
    )
    chk.add(
        "dyn131p2_summary_join",
        src131,
        "open-shell targets from subcluster (summary)",
        summ131["target_open_shell"],
        sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges"),
    )
    chk.add(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid causal gains (summary)",
        summ131["gained_kernel_invalid"],
        sum(
            1
            for r in rows131
            if r["subcluster"] == "rule3-valid-kernel-invalid"
            and r["sha256"] in sets131.gained
        ),
    )
    chk.add(
        "dyn131p2_summary_join",
        src131,
        "open-shell causal gains (summary)",
        summ131["gained_open_shell"],
        sum(
            1
            for r in rows131
            if r["subcluster"] == "open-shell-3-free-edges"
            and r["sha256"] in sets131.gained
        ),
    )
    retained_regression_checks(
        chk, "131p2", summ131, read_rows("dyn-131-phase2-regression.csv")
    )

    # dyn-134 phase 2: part ids live in the part_id column.
    rows134 = read_rows("dyn-134-phase2-cohort.csv")
    reg134_rows = read_rows("dyn-134-phase2-regression.csv")
    summ134 = metric_values("dyn-134-phase2-summary.csv")
    sets134 = sets_of(build_map(rows134, "part_id", "before_status", "after_status"))
    reg134 = sets_of(build_map(reg134_rows, "part_id", "before_status", "after_status"))
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    common_checks(
        chk,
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
        anchor_status,
    )
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    chk.add(
        "dyn134p2_summary_join",
        src134,
        "retained exact from status columns (summary)",
        summ134["cohort_retained_exact"],
        len(sets134.kept),
    )
    chk.add(
        "dyn134p2_summary_join",
        src134,
        "still refused from after_status (summary)",
        summ134["cohort_still_refused"],
        len(sets134.stuck),
    )
    chk.add(
        "dyn134p2_summary_join",
        src134,
        "fit-complete rows from fit_complete column (summary)",
        summ134["cohort_fit_complete"],
        sum(1 for r in rows134 if r["fit_complete"] == "1"),
    )
    chk.add(
        "dyn134p2_summary_join",
        src134,
        "after rows still at unfitted-faces (summary)",
        summ134["cohort_after_unfitted_faces"],
        sum(1 for r in rows134 if r["after_cause"] == "unfitted-faces"),
    )
    chk.add(
        "dyn134p2_summary_join",
        src134,
        "after timeout rows from after_cause (summary)",
        summ134["cohort_after_timeouts"],
        sum(1 for r in rows134 if r["after_cause"].startswith("timeout")),
    )
    chk.add(
        "dyn134p2_anchor",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs anchor file (must be 0)",
        0,
        sum(1 for r in rows134 if r["dyn125_cause"] != anchor_cause[r["part_id"]]),
    )
    chk.add(
        "dyn134p2_anchor_join_dyn544",
        "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-544 claimed)",
        PUBLISHED["edge_cause_in_134_cohort"],
        sum(1 for r in rows134 if r["before_cause"] == "edge-spline-exceeded"),
    )
    chk.add(
        "dyn134p2_anchor_join_dyn544",
        "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-544 claimed)",
        PUBLISHED["no_closed_shell_band_gain_134"],
        sum(
            1
            for r in rows134
            if r["census_band"] == "no_closed_shell" and r["part_id"] in sets134.gained
        ),
    )
    chk.add(
        "dyn134p2_regression",
        src134r,
        "regression measured rows (summary)",
        summ134["regression_sample_parts"],
        len(reg134_rows),
    )
    chk.add(
        "dyn134p2_regression",
        src134r,
        "regression lost set size (summary)",
        summ134["regression_lost"],
        len(reg134.lost),
    )
    chk.add(
        "dyn134p2_regression",
        src134r,
        "regression before exact_ok (summary)",
        summ134["regression_before_exact"],
        len(reg134.before),
    )
    chk.add(
        "dyn134p2_regression",
        src134r,
        "regression after exact_ok (summary)",
        summ134["regression_after_exact"],
        len(reg134.after),
    )
    chk.add(
        "dyn134p2_regression",
        src134r,
        "regression retained set size (summary)",
        summ134["regression_retained"],
        len(reg134.kept),
    )
    chk.add(
        "dyn134p2_remainder_join_dyn544",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-544 claimed)",
        PUBLISHED["remainder_134"],
        populations["unfitted-faces"] - len(rows134),
    )

    # Pairwise disjointness and the two accounting totals.
    pools = {"126": sets126, "128p2": sets128, "131p2": sets131, "134p2": sets134}
    overlap_source = (
        "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    )
    for label in ("causal", "anchored", "cohort"):
        for first, second in combinations(TICKETS, 2):
            if label == "causal":
                left, right = pools[first].gained, pools[second].gained
            elif label == "anchored":
                left = pools[first].after - anchor_exact
                right = pools[second].after - anchor_exact
            else:
                left, right = pools[first].cohort, pools[second].cohort
            chk.add(
                f"overlap_{label}",
                overlap_source,
                f"{label} overlap dyn{first} x dyn{second} (dyn-544 claimed)",
                0,
                len(left & right),
            )

    causal_union = frozenset().union(*(pools[t].gained for t in TICKETS))
    anchored_union = frozenset().union(
        *(pools[t].after - anchor_exact for t in TICKETS)
    )
    low = len(anchor_exact) + len(causal_union)
    high = len(anchor_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    chk.add(
        "total_join_dyn544",
        total_source,
        "causal union size equals sum of causal gains",
        sum(len(pools[t].gained) for t in TICKETS),
        len(causal_union),
    )
    chk.add(
        "total_join_dyn544",
        total_source,
        "anchored union size equals sum of anchored gains",
        sum(len(pools[t].after - anchor_exact) for t in TICKETS),
        len(anchored_union),
    )
    chk.add(
        "total_join_dyn544",
        total_source,
        "causal total baseline plus gains (dyn-544 claimed)",
        PUBLISHED["low"],
        low,
    )
    chk.add(
        "total_join_dyn544",
        total_source,
        "anchored total baseline plus gains (dyn-544 claimed)",
        PUBLISHED["high"],
        high,
    )
    chk.add(
        "total_join_dyn544",
        total_source,
        "intervening between anchors (anchored minus causal, dyn-544 claimed)",
        PUBLISHED["high"] - PUBLISHED["low"],
        high - low,
    )
    chk.add(
        "total_join_dyn544",
        total_source,
        "reconciliation interval (dyn-544 claimed)",
        f"[{PUBLISHED['low']}, {PUBLISHED['high']}]",
        f"[{low}, {high}]",
    )
    chk.add(
        "total",
        total_source,
        "causal gains already exact in anchor (must be 0)",
        0,
        len(causal_union & anchor_exact),
    )
    chk.add(
        "total",
        total_source,
        "anchored gains already exact in anchor (must be 0)",
        0,
        len(anchored_union & anchor_exact),
    )

    records = chk.records()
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

    matched = sum(1 for r in records if r["result"] == "MATCH")
    print(
        f"checks={len(records)} matches={matched} mismatches={len(records) - matched}"
    )
    print(
        f"baseline {len(anchor_exact)}/{len(anchor_rows)}; "
        f"causal {[len(pools[t].gained) for t in TICKETS]} sum {low}; "
        f"anchored {[len(pools[t].after - anchor_exact) for t in TICKETS]} "
        f"sum {high}; interval [{low}, {high}] "
        f"(accounting spread, not a rerun)"
    )
    return 0 if matched == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
