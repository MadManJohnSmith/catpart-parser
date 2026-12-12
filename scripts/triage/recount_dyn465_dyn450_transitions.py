#!/usr/bin/env python3
"""dyn-465: independent recount of dyn-450 from before/after transitions.

Each measured row in dyn-126, dyn-128 phase 2, dyn-131 phase 2 and
dyn-134 phase 2 is classified here solely from its own before/after
status pair (exact_ok is the only success status): gained when only
the after side is exact, lost when only the before side is, kept when
both are and still-failing when neither is.  Anchored gains are the
after-exact ids outside the dyn-125 exact set.  The published figures
of dyn-450 (124 checks, baseline 530/1381, causal 6/23/2/2, anchored
10/34/3/2, interval [563, 579], zero overlaps) are used only as the
expected side of join checks; per-part flag columns are likewise only
cross-checked against the reclassified sets.  No dyn-450 artefact is
read at runtime, and none of its aggregates enters a derivation.

CSV-only and lightweight: no corpus run, no STEP/JSONL payload read,
no held-out v2, and no rerun percentage is claimed.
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
OUT_DEFAULT = DATA / "dyn-465-dyn450-recount-checks.csv"
COLUMNS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
EXACT = "exact_ok"
TICKETS = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")

# dyn-450 published figures, join expectations only.
PUBLISHED = {
    "baseline_exact": 530,
    "baseline_total": 1381,
    "causal": {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2},
    "anchored": {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2},
    "gap": {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0},
    "population": {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298},
    "rest": {"dyn126": 211, "dyn134p2": 199},
    "dyn126_reg_lost": 0,
    "dyn134_before_edge_spline": 3,
    "dyn134_gain_no_closed_band": 1,
    "lo": 563,
    "hi": 579,
}


@dataclass(frozen=True)
class Ticket:
    key: str
    parts_file: str
    summary_file: str
    id_col: str
    before_col: str
    after_col: str
    flag_col: str
    flag_value: str
    flag_label: str
    summary_metrics: tuple[str, str, str, str, str]


TICKET_SPECS = (
    Ticket(
        "dyn126",
        "dyn-126-sample-parts.csv",
        "dyn-126-summary.csv",
        "sha256",
        "before_status",
        "after_status",
        "outcome",
        "gained_exact",
        "outcome=gained_exact flag",
        ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
    ),
    Ticket(
        "dyn128p2",
        "dyn-128-phase2-cohort.csv",
        "dyn-128-phase2-summary.csv",
        "sha256",
        "same_base_before_status",
        "after_status",
        "gained_vs_same_base",
        "1",
        "gained_vs_same_base flag",
        ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok", "gained_vs_same_base", "lost_vs_same_base"),
    ),
    Ticket(
        "dyn131p2",
        "dyn-131-phase2-parts.csv",
        "dyn-131-phase2-summary.csv",
        "sha256",
        "same_base_before_status",
        "after_status",
        "gained_vs_same_base",
        "1",
        "gained_vs_same_base flag",
        ("target_parts", "same_base_before_exact_ok", "after_exact_ok", "gained_vs_same_base", "lost_vs_same_base"),
    ),
    Ticket(
        "dyn134p2",
        "dyn-134-phase2-cohort.csv",
        "dyn-134-phase2-summary.csv",
        "part_id",
        "before_status",
        "after_status",
        "movement",
        "gained",
        "movement=gained flag",
        ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact", "cohort_gained_exact", "cohort_lost_exact"),
    ),
)


def load(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metric_table(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in load(name)}


def transitions(rows: list[dict[str, str]], spec: Ticket) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {"gained": set(), "lost": set(), "kept": set(), "still": set()}
    for row in rows:
        before_exact = row[spec.before_col] == EXACT
        after_exact = row[spec.after_col] == EXACT
        if after_exact and not before_exact:
            result["gained"].add(row[spec.id_col])
        elif before_exact and not after_exact:
            result["lost"].add(row[spec.id_col])
        elif before_exact:
            result["kept"].add(row[spec.id_col])
        else:
            result["still"].add(row[spec.id_col])
    return result


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, source: str, label: str, expected: object, observed: object) -> None:
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:03d}",
                "category": category,
                "source": source,
                "description": label,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    parser.add_argument("--check", action="store_true", help="compare against --out instead of writing")
    args = parser.parse_args()
    checks = Checks()

    # dyn-125 anchor: population, exact set and per-part lookups.
    anchor_rows = load("dyn-125-dev-parts.csv")
    anchor_status = {row["sha256"]: row["status"] for row in anchor_rows}
    anchor_cause = {row["sha256"]: row["primary_cause"] for row in anchor_rows}
    anchor_exact = {pid for pid, status in anchor_status.items() if status == EXACT}
    anchor_summary = next(row for row in load("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts")
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    checks.add("baseline", src125, "denominator (summary)", anchor_summary["denominator"], len(anchor_rows))
    checks.add("baseline", src125, "exact_ok count from status column (summary)", anchor_summary["exact_ok"], len(anchor_exact))
    checks.add("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(anchor_rows), len(anchor_status))
    checks.add("baseline_join_dyn450", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-450 claimed)", PUBLISHED["baseline_exact"], len(anchor_exact))
    checks.add("baseline_join_dyn450", "dyn-125-dev-parts.csv", "total parts (dyn-450 claimed)", PUBLISHED["baseline_total"], len(anchor_rows))
    populations: dict[str, int] = {}
    for cause, claimed in PUBLISHED["population"].items():
        populations[cause] = sum(
            1 for row in anchor_rows if row["status"] == "emitter_refused" and row["primary_cause"] == cause
        )
        checks.add(
            "dyn125_population_join_dyn450",
            "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-450 claimed)",
            claimed,
            populations[cause],
        )

    # Own-ticket summary access (dyn-126 stores one row per population).
    by_population_126 = {row["population"]: row for row in load("dyn-126-summary.csv")}
    tables = {spec.key: metric_table(spec.summary_file) for spec in TICKET_SPECS if spec.key != "dyn126"}

    def own_metric(key: str, metric: str) -> str:
        if key == "dyn126":
            return by_population_126["cohort_no_closed_shell"][metric]
        return tables[key][metric]

    # Reclassification from status pairs only; flags never build a set.
    cohort: dict[str, list[dict[str, str]]] = {}
    moves: dict[str, dict[str, set[str]]] = {}
    anchored: dict[str, set[str]] = {}
    for spec in TICKET_SPECS:
        rows = load(spec.parts_file)
        if spec.key == "dyn126":
            rows = [row for row in rows if row["population"] == "cohort_no_closed_shell"]
        cohort[spec.key] = rows
        moves[spec.key] = transitions(rows, spec)
        anchored[spec.key] = {row[spec.id_col] for row in rows if row[spec.after_col] == EXACT} - anchor_exact

    # Generic per-ticket joins.
    for spec in TICKET_SPECS:
        rows = cohort[spec.key]
        mv = moves[spec.key]
        src = f"{spec.summary_file};{spec.parts_file}"
        m_rows, m_before, m_after, m_gained, m_lost = spec.summary_metrics
        checks.add(f"{spec.key}_summary_join", src, "measured rows (summary)", own_metric(spec.key, m_rows), len(rows))
        checks.add(f"{spec.key}_summary_join", src, "before exact_ok from status columns (summary)", own_metric(spec.key, m_before), len(mv["lost"]) + len(mv["kept"]))
        checks.add(f"{spec.key}_summary_join", src, "after exact_ok from status columns (summary)", own_metric(spec.key, m_after), len(mv["gained"]) + len(mv["kept"]))
        checks.add(f"{spec.key}_summary_join", src, "causal gained set size (summary)", own_metric(spec.key, m_gained), len(mv["gained"]))
        checks.add(f"{spec.key}_summary_join", src, "causal lost set size (summary)", own_metric(spec.key, m_lost), len(mv["lost"]))
        flagged = {row[spec.id_col] for row in rows if row[spec.flag_col] == spec.flag_value}
        checks.add(f"{spec.key}_flag_join", src, f"causal gained set equals {spec.flag_label} set (symmetric difference)", 0, len(mv["gained"] ^ flagged))
        checks.add(f"{spec.key}_join_dyn450", src, "causal gained (dyn-450 claimed)", PUBLISHED["causal"][spec.key], len(mv["gained"]))
        checks.add(f"{spec.key}_join_dyn450", src, "anchored gained (dyn-450 claimed)", PUBLISHED["anchored"][spec.key], len(anchored[spec.key]))
        checks.add(f"{spec.key}_join_dyn450", src, "anchored minus causal (intervening retained, dyn-450 claimed)", PUBLISHED["gap"][spec.key], len(anchored[spec.key]) - len(mv["gained"]))
        checks.add(f"{spec.key}_anchor", "dyn-125-dev-parts.csv", "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(mv["gained"] & anchor_exact))
        checks.add(f"{spec.key}_anchor", src, "cohort ids absent from dyn-125 parts file (must be 0)", 0, sum(1 for row in rows if row[spec.id_col] not in anchor_status))

    # dyn-126 detail: retained/still, anchor causes, regression, remainder.
    rows126 = cohort["dyn126"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    summary126 = by_population_126["cohort_no_closed_shell"]
    checks.add("dyn126_summary_join", src126, "retained exact from status columns (summary)", summary126["retained_exact"], len(moves["dyn126"]["kept"]))
    checks.add("dyn126_summary_join", src126, "still failing from after_status (summary)", summary126["still_failing"], len(moves["dyn126"]["still"]))
    checks.add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv", "cohort anchor primary_cause mismatches (must be 0)", 0, sum(1 for row in rows126 if anchor_cause[row["sha256"]] != "no-closed-shell"))
    reg126_rows = [row for row in load("dyn-126-sample-parts.csv") if row["population"] == "regression_exact_ok"]
    spec126 = TICKET_SPECS[0]
    reg126 = transitions(reg126_rows, spec126)
    reg126_summary = by_population_126["regression_exact_ok"]
    checks.add("dyn126_regression", src126, "regression measured rows (summary)", reg126_summary["sample_size"], len(reg126_rows))
    checks.add("dyn126_regression", src126, "regression lost set size (summary)", reg126_summary["lost_exact"], len(reg126["lost"]))
    checks.add("dyn126_regression_join_dyn450", "dyn-126-sample-parts.csv", "regression lost (dyn-450 claimed)", PUBLISHED["dyn126_reg_lost"], len(reg126["lost"]))
    checks.add("dyn126_remainder_join_dyn450", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv", "unmeasured remainder of no-closed-shell population (dyn-450 claimed)", PUBLISHED["rest"]["dyn126"], populations["no-closed-shell"] - len(rows126))

    def retained_regression(prefix: str, summary_file: str, reg_file: str, table: dict[str, str]) -> None:
        reg_rows = load(reg_file)
        src = f"{summary_file};{reg_file}"
        checks.add(f"{prefix}_regression", src, "regression measured rows (summary)", table["regression_sample_parts"], len(reg_rows))
        checks.add(f"{prefix}_regression", src, "regression lost from after_status (summary)", table["regression_lost"], sum(1 for row in reg_rows if row["after_status"] != EXACT))
        checks.add(f"{prefix}_regression", src, "regression retained flag count (summary)", table["regression_retained"], sum(1 for row in reg_rows if row["retained"] == "1"))
        checks.add(f"{prefix}_regression", reg_file, "regression retained-flag mismatches vs after_status (must be 0)", 0, sum(1 for row in reg_rows if (row["retained"] == "1") != (row["after_status"] == EXACT)))

    # dyn-128 phase 2 detail: anchored flag, anchor agreement, D1/D2 stages.
    rows128 = cohort["dyn128p2"]
    tab128 = tables["dyn128p2"]
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    checks.add("dyn128p2_summary_join", src128, "anchored gained set size (summary)", tab128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    checks.add("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn128p2"] ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    checks.add("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", tab128["dyn125_before_exact_ok"], sum(1 for row in rows128 if row["sha256"] in anchor_exact))
    checks.add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(1 for row in rows128 if row["dyn125_status"] != anchor_status[row["sha256"]]))
    checks.add("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", tab128["d1_only_exact_ok"], sum(1 for row in rows128 if row["d1_only_status"] == EXACT))
    checks.add("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", tab128["gained_d1_vs_same_base"], sum(1 for row in rows128 if row["same_base_before_status"] != EXACT and row["d1_only_status"] == EXACT))
    checks.add("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", tab128["gained_d2_over_d1"], sum(1 for row in rows128 if row["d1_only_status"] != EXACT and row["after_status"] == EXACT))
    checks.add("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", tab128["lost_d1_vs_same_base"], sum(1 for row in rows128 if row["same_base_before_status"] == EXACT and row["d1_only_status"] != EXACT))
    checks.add("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", tab128["lost_d2_over_d1"], sum(1 for row in rows128 if row["d1_only_status"] == EXACT and row["after_status"] != EXACT))
    retained_regression("dyn128p2", "dyn-128-phase2-summary.csv", "dyn-128-phase2-regression.csv", tab128)

    # dyn-131 phase 2 detail: anchored flag, anchor agreement, subclusters.
    rows131 = cohort["dyn131p2"]
    tab131 = tables["dyn131p2"]
    gained131 = moves["dyn131p2"]["gained"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    checks.add("dyn131p2_summary_join", src131, "anchored gained set size (summary)", tab131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    checks.add("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn131p2"] ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    checks.add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "targets whose anchor status is validation_failed (derived)", len(rows131), sum(1 for row in rows131 if anchor_status[row["sha256"]] == "validation_failed"))
    checks.add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(1 for row in rows131 if row["dyn125_status"] != anchor_status[row["sha256"]]))
    checks.add("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", tab131["target_kernel_invalid"], sum(1 for row in rows131 if row["subcluster"] == "rule3-valid-kernel-invalid"))
    checks.add("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", tab131["target_open_shell"], sum(1 for row in rows131 if row["subcluster"] == "open-shell-3-free-edges"))
    checks.add("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", tab131["gained_kernel_invalid"], sum(1 for row in rows131 if row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in gained131))
    checks.add("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", tab131["gained_open_shell"], sum(1 for row in rows131 if row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in gained131))
    retained_regression("dyn131p2", "dyn-131-phase2-summary.csv", "dyn-131-phase2-regression.csv", tab131)

    # dyn-134 phase 2 detail: fit/cause columns, anchor causes, regression.
    rows134 = cohort["dyn134p2"]
    tab134 = tables["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    checks.add("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", tab134["cohort_retained_exact"], len(moves["dyn134p2"]["kept"]))
    checks.add("dyn134p2_summary_join", src134, "still refused from after_status (summary)", tab134["cohort_still_refused"], len(moves["dyn134p2"]["still"]))
    checks.add("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", tab134["cohort_fit_complete"], sum(1 for row in rows134 if row["fit_complete"] == "1"))
    checks.add("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", tab134["cohort_after_unfitted_faces"], sum(1 for row in rows134 if row["after_cause"] == "unfitted-faces"))
    checks.add("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", tab134["cohort_after_timeouts"], sum(1 for row in rows134 if row["after_cause"].startswith("timeout")))
    checks.add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0, sum(1 for row in rows134 if row["dyn125_cause"] != anchor_cause[row["part_id"]]))
    checks.add("dyn134p2_anchor_join_dyn450", "dyn-134-phase2-cohort.csv", "cohort rows with before_cause edge-spline-exceeded (dyn-450 claimed)", PUBLISHED["dyn134_before_edge_spline"], sum(1 for row in rows134 if row["before_cause"] == "edge-spline-exceeded"))
    checks.add("dyn134p2_anchor_join_dyn450", "dyn-134-phase2-cohort.csv", "causal gains with census_band no_closed_shell (dyn-450 claimed)", PUBLISHED["dyn134_gain_no_closed_band"], sum(1 for row in rows134 if row["census_band"] == "no_closed_shell" and row["part_id"] in moves["dyn134p2"]["gained"]))
    spec134 = TICKET_SPECS[3]
    reg134_rows = load("dyn-134-phase2-regression.csv")
    reg134 = transitions(reg134_rows, spec134)
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    checks.add("dyn134p2_regression", src134r, "regression measured rows (summary)", tab134["regression_sample_parts"], len(reg134_rows))
    checks.add("dyn134p2_regression", src134r, "regression lost set size (summary)", tab134["regression_lost"], len(reg134["lost"]))
    checks.add("dyn134p2_regression", src134r, "regression before exact_ok (summary)", tab134["regression_before_exact"], len(reg134["lost"]) + len(reg134["kept"]))
    checks.add("dyn134p2_regression", src134r, "regression after exact_ok (summary)", tab134["regression_after_exact"], len(reg134["kept"]) + len(reg134["gained"]))
    checks.add("dyn134p2_regression", src134r, "regression retained set size (summary)", tab134["regression_retained"], len(reg134["kept"]))
    checks.add("dyn134p2_remainder_join_dyn450", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "unmeasured remainder of unfitted-faces population (dyn-450 claimed)", PUBLISHED["rest"]["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    # Pairwise overlaps between reclassified pools, then totals.
    causal = {key: moves[key]["gained"] for key in TICKETS}
    id_col_of = {spec.key: spec.id_col for spec in TICKET_SPECS}
    cohorts = {key: {row[id_col_of[key]] for row in cohort[key]} for key in TICKETS}
    overlap_src = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for pool_name, pools in (("causal", causal), ("anchored", anchored), ("cohort", cohorts)):
        for first, second in combinations(TICKETS, 2):
            checks.add(f"overlap_{pool_name}", overlap_src, f"{pool_name} overlap {first} x {second} (dyn-450 claimed)", 0, len(pools[first] & pools[second]))
    causal_union = set().union(*causal.values())
    anchored_union = set().union(*anchored.values())
    lo_total = len(anchor_exact) + len(causal_union)
    hi_total = len(anchor_exact) + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    checks.add("total_join_dyn450", total_src, "causal union size equals sum of causal gains", sum(len(causal[key]) for key in TICKETS), len(causal_union))
    checks.add("total_join_dyn450", total_src, "anchored union size equals sum of anchored gains", sum(len(anchored[key]) for key in TICKETS), len(anchored_union))
    checks.add("total_join_dyn450", total_src, "causal total baseline plus gains (dyn-450 claimed)", PUBLISHED["lo"], lo_total)
    checks.add("total_join_dyn450", total_src, "anchored total baseline plus gains (dyn-450 claimed)", PUBLISHED["hi"], hi_total)
    checks.add("total_join_dyn450", total_src, "intervening between anchors (anchored minus causal, dyn-450 claimed)", PUBLISHED["hi"] - PUBLISHED["lo"], hi_total - lo_total)
    checks.add("total_join_dyn450", total_src, "reconciliation interval (dyn-450 claimed)", f"[{PUBLISHED['lo']}, {PUBLISHED['hi']}]", f"[{lo_total}, {hi_total}]")
    checks.add("total", total_src, "causal gains already exact in anchor (must be 0)", 0, len(causal_union & anchor_exact))
    checks.add("total", total_src, "anchored gains already exact in anchor (must be 0)", 0, len(anchored_union & anchor_exact))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != checks.rows:
            print(f"checks CSV differs from {args.out}; regenerate without --check", file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks.rows)

    matched = sum(1 for row in checks.rows if row["result"] == "MATCH")
    print(f"checks={len(checks.rows)} matches={matched} mismatches={len(checks.rows) - matched}")
    print(
        f"baseline {len(anchor_exact)}/{len(anchor_rows)}; causal {[len(causal[key]) for key in TICKETS]} sum {lo_total}; "
        f"anchored {[len(anchored[key]) for key in TICKETS]} sum {hi_total}; interval [{lo_total}, {hi_total}] "
        f"(accounting spread, not a rerun)"
    )
    return 0 if matched == len(checks.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
