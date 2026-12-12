#!/usr/bin/env python3
"""dyn-432: independent recount of dyn-415 from before/after transitions.

Each measured part in dyn-126, dyn-128 phase 2, dyn-131 phase 2 and
dyn-134 phase 2 is reclassified solely from its before/after status
pair committed in those tickets' per-part CSVs: after ``exact_ok``
and before not means gained, the reverse means lost, both sides
exact means retained, neither means still failing.  Subtracting the
dyn-125 exact set from each ticket's after-exact set gives the
anchored gains; pairwise intersections of the reclassified sets
give the overlaps.  Every derived count is joined against the
issuing ticket's own summary CSV and against the figures dyn-415
published (124 MATCH checks, baseline 530/1381, causal 6/23/2/2,
anchored 10/34/3/2, interval [563, 579], zero overlaps in 18
pairs), which serve only as the expected side of join checks.
No dyn-415 aggregate enters a derivation and no dyn-415 artefact
is read at runtime; per-part flag columns are only cross-checked
against sets built from the status columns.

CSV-only: no corpus run, no payload/STEP/JSONL read, no held-out
v2, and no rerun percentage is claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUTPUT = DATA / "dyn-432-dyn415-recount-checks.csv"
HEADER = ["check_id", "category", "source", "description", "expected", "observed", "result"]
EXACT_OK = "exact_ok"
TICKET_KEYS = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")

# dyn-415 published figures: expected side of joins only, never inputs.
PUBLISHED = {
    "baseline_exact": 530,
    "baseline_total": 1381,
    "causal": {"dyn126": 6, "dyn128p2": 23, "dyn131p2": 2, "dyn134p2": 2},
    "anchored": {"dyn126": 10, "dyn128p2": 34, "dyn131p2": 3, "dyn134p2": 2},
    "anchored_minus_causal": {"dyn126": 4, "dyn128p2": 11, "dyn131p2": 1, "dyn134p2": 0},
    "population": {"no-closed-shell": 311, "edge-spline-exceeded": 134, "unfitted-faces": 298},
    "unmeasured": {"dyn126": 211, "dyn134p2": 199},
    "dyn126_regression_lost": 0,
    "dyn134_pre_cause_edge_spline": 3,
    "dyn134_gain_census_no_closed_shell": 1,
    "low": 563,
    "high": 579,
}

# Per-ticket layout of the committed per-part and summary CSVs.
# summary_metrics: (measured, before_exact, after_exact, gained, lost)
TICKETS = {
    "dyn126": {
        "parts": "dyn-126-sample-parts.csv",
        "summary": "dyn-126-summary.csv",
        "id": "sha256",
        "before": "before_status",
        "after": "after_status",
        "flag_col": "outcome",
        "flag_value": "gained_exact",
        "flag_label": "outcome=gained_exact flag",
        "summary_metrics": ("sample_size", "before_exact", "after_exact", "gained_exact", "lost_exact"),
        "row_filter": ("population", "cohort_no_closed_shell"),
    },
    "dyn128p2": {
        "parts": "dyn-128-phase2-cohort.csv",
        "summary": "dyn-128-phase2-summary.csv",
        "id": "sha256",
        "before": "same_base_before_status",
        "after": "after_status",
        "flag_col": "gained_vs_same_base",
        "flag_value": "1",
        "flag_label": "gained_vs_same_base flag",
        "summary_metrics": ("cohort_parts", "same_base_before_exact_ok", "after_exact_ok",
                            "gained_vs_same_base", "lost_vs_same_base"),
        "row_filter": None,
    },
    "dyn131p2": {
        "parts": "dyn-131-phase2-parts.csv",
        "summary": "dyn-131-phase2-summary.csv",
        "id": "sha256",
        "before": "same_base_before_status",
        "after": "after_status",
        "flag_col": "gained_vs_same_base",
        "flag_value": "1",
        "flag_label": "gained_vs_same_base flag",
        "summary_metrics": ("target_parts", "same_base_before_exact_ok", "after_exact_ok",
                            "gained_vs_same_base", "lost_vs_same_base"),
        "row_filter": None,
    },
    "dyn134p2": {
        "parts": "dyn-134-phase2-cohort.csv",
        "summary": "dyn-134-phase2-summary.csv",
        "id": "part_id",
        "before": "before_status",
        "after": "after_status",
        "flag_col": "movement",
        "flag_value": "gained",
        "flag_label": "movement=gained flag",
        "summary_metrics": ("cohort_sample_parts", "cohort_before_exact", "cohort_after_exact",
                            "cohort_gained_exact", "cohort_lost_exact"),
        "row_filter": None,
    },
}


def load(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def summary_as_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in load(name)}


def transition_sets(rows: list[dict[str, str]], id_col: str, before_col: str,
                    after_col: str) -> dict[str, set[str]]:
    """Reclassify every row from its own before/after status pair."""
    buckets: dict[str, set[str]] = {"gained": set(), "lost": set(), "retained": set(), "failing": set()}
    for row in rows:
        was_exact = row[before_col] == EXACT_OK
        is_exact = row[after_col] == EXACT_OK
        if is_exact and not was_exact:
            buckets["gained"].add(row[id_col])
        elif was_exact and not is_exact:
            buckets["lost"].add(row[id_col])
        elif was_exact:
            buckets["retained"].add(row[id_col])
        else:
            buckets["failing"].add(row[id_col])
    return buckets


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, source: str, description: str, expected: object, observed: object) -> None:
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="compare --out instead of writing")
    args = parser.parse_args()
    checks = Checks()

    # dyn-125 baseline, populations and anchor sets from its own columns.
    dev_rows = load("dyn-125-dev-parts.csv")
    dev_status = {row["sha256"]: row["status"] for row in dev_rows}
    dev_cause = {row["sha256"]: row["primary_cause"] for row in dev_rows}
    dev_exact = {pid for pid, status in dev_status.items() if status == EXACT_OK}
    dev_summary = next(row for row in load("dyn-125-dev-summary.csv") if row["row"] == "all_dev_parts")
    base_source = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    checks.add("baseline", base_source, "denominator (summary)", dev_summary["denominator"], len(dev_rows))
    checks.add("baseline", base_source, "exact_ok count from status column (summary)",
               dev_summary["exact_ok"], len(dev_exact))
    checks.add("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(dev_rows), len(dev_status))
    checks.add("baseline_join_dyn415", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-415 claimed)",
               PUBLISHED["baseline_exact"], len(dev_exact))
    checks.add("baseline_join_dyn415", "dyn-125-dev-parts.csv", "total parts (dyn-415 claimed)",
               PUBLISHED["baseline_total"], len(dev_rows))
    populations: dict[str, int] = {}
    for cause, claimed in PUBLISHED["population"].items():
        populations[cause] = sum(
            row["status"] == "emitter_refused" and row["primary_cause"] == cause for row in dev_rows
        )
        checks.add("dyn125_population_join_dyn415", "dyn-125-dev-parts.csv",
                   f"dyn-125 emitter_refused population {cause} (dyn-415 claimed)", claimed, populations[cause])

    # Summary lookups: dyn-126 is keyed by population, the rest by metric.
    rows126_summary = {row["population"]: row for row in load("dyn-126-summary.csv")}
    metric_tables = {key: summary_as_map(TICKETS[key]["summary"]) for key in TICKET_KEYS if key != "dyn126"}

    def summary_value(key: str, metric: str) -> str:
        if key == "dyn126":
            return rows126_summary["cohort_no_closed_shell"][metric]
        return metric_tables[key][metric]

    # Reclassify each ticket cohort from its before/after columns.
    cohorts: dict[str, list[dict[str, str]]] = {}
    transitions: dict[str, dict[str, set[str]]] = {}
    anchored_sets: dict[str, set[str]] = {}
    for key in TICKET_KEYS:
        spec = TICKETS[key]
        rows = load(spec["parts"])
        if spec["row_filter"] is not None:
            filter_col, filter_value = spec["row_filter"]
            rows = [row for row in rows if row[filter_col] == filter_value]
        cohorts[key] = rows
        transitions[key] = transition_sets(rows, spec["id"], spec["before"], spec["after"])
        anchored_sets[key] = {row[spec["id"]] for row in rows if row[spec["after"]] == EXACT_OK} - dev_exact

    # Generic per-ticket joins: own summary, flag column, dyn-415, anchor.
    for key in TICKET_KEYS:
        spec = TICKETS[key]
        rows = cohorts[key]
        groups = transitions[key]
        source = f'{spec["summary"]};{spec["parts"]}'
        measured_m, before_m, after_m, gained_m, lost_m = spec["summary_metrics"]
        checks.add(f"{key}_summary_join", source, "measured rows (summary)", summary_value(key, measured_m), len(rows))
        checks.add(f"{key}_summary_join", source, "before exact_ok from status columns (summary)",
                   summary_value(key, before_m), len(groups["lost"]) + len(groups["retained"]))
        checks.add(f"{key}_summary_join", source, "after exact_ok from status columns (summary)",
                   summary_value(key, after_m), len(groups["gained"]) + len(groups["retained"]))
        checks.add(f"{key}_summary_join", source, "causal gained set size (summary)",
                   summary_value(key, gained_m), len(groups["gained"]))
        checks.add(f"{key}_summary_join", source, "causal lost set size (summary)",
                   summary_value(key, lost_m), len(groups["lost"]))
        flagged = {row[spec["id"]] for row in rows if row[spec["flag_col"]] == spec["flag_value"]}
        checks.add(f"{key}_flag_join", source,
                   f'causal gained set equals {spec["flag_label"]} set (symmetric difference)', 0,
                   len(groups["gained"] ^ flagged))
        checks.add(f"{key}_join_dyn415", source, "causal gained (dyn-415 claimed)",
                   PUBLISHED["causal"][key], len(groups["gained"]))
        checks.add(f"{key}_join_dyn415", source, "anchored gained (dyn-415 claimed)",
                   PUBLISHED["anchored"][key], len(anchored_sets[key]))
        checks.add(f"{key}_join_dyn415", source,
                   "anchored minus causal (intervening retained, dyn-415 claimed)",
                   PUBLISHED["anchored_minus_causal"][key], len(anchored_sets[key]) - len(groups["gained"]))
        checks.add(f"{key}_anchor", "dyn-125-dev-parts.csv",
                   "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0,
                   len(groups["gained"] & dev_exact))
        checks.add(f"{key}_anchor", source, "cohort ids absent from dyn-125 parts file (must be 0)", 0,
                   sum(row[spec["id"]] not in dev_status for row in rows))

    def retained_flag_regression(key: str, source: str, rows: list[dict[str, str]], table: dict[str, str]) -> None:
        checks.add(f"{key}_regression", source, "regression measured rows (summary)",
                   table["regression_sample_parts"], len(rows))
        checks.add(f"{key}_regression", source, "regression lost from after_status (summary)",
                   table["regression_lost"], sum(row["after_status"] != EXACT_OK for row in rows))
        checks.add(f"{key}_regression", source, "regression retained flag count (summary)",
                   table["regression_retained"], sum(row["retained"] == "1" for row in rows))
        checks.add(f"{key}_regression", source.split(";")[-1],
                   "regression retained-flag mismatches vs after_status (must be 0)", 0,
                   sum((row["retained"] == "1") != (row["after_status"] == EXACT_OK) for row in rows))

    # dyn-126 detail: retained/failing splits, anchor causes, regression, remainder.
    rows126 = cohorts["dyn126"]
    groups126 = transitions["dyn126"]
    source126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    cohort126_summary = rows126_summary["cohort_no_closed_shell"]
    checks.add("dyn126_summary_join", source126, "retained exact from status columns (summary)",
               cohort126_summary["retained_exact"], len(groups126["retained"]))
    checks.add("dyn126_summary_join", source126, "still failing from after_status (summary)",
               cohort126_summary["still_failing"], len(groups126["failing"]))
    checks.add("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
               "cohort anchor primary_cause mismatches (must be 0)", 0,
               sum(dev_cause[row["sha256"]] != "no-closed-shell" for row in rows126))
    regression126_rows = [row for row in load("dyn-126-sample-parts.csv") if row["population"] == "regression_exact_ok"]
    regression126 = transition_sets(regression126_rows, "sha256", "before_status", "after_status")
    regression126_summary = rows126_summary["regression_exact_ok"]
    checks.add("dyn126_regression", source126, "regression measured rows (summary)",
               regression126_summary["sample_size"], len(regression126_rows))
    checks.add("dyn126_regression", source126, "regression lost set size (summary)",
               regression126_summary["lost_exact"], len(regression126["lost"]))
    checks.add("dyn126_regression_join_dyn415", "dyn-126-sample-parts.csv",
               "regression lost (dyn-415 claimed)", PUBLISHED["dyn126_regression_lost"], len(regression126["lost"]))
    checks.add("dyn126_remainder_join_dyn415", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
               "unmeasured remainder of no-closed-shell population (dyn-415 claimed)",
               PUBLISHED["unmeasured"]["dyn126"], populations["no-closed-shell"] - len(rows126))

    # dyn-128 phase 2 detail: anchored flag, anchor agreement, D1/D2, regression.
    rows128 = cohorts["dyn128p2"]
    table128 = metric_tables["dyn128p2"]
    source128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    checks.add("dyn128p2_summary_join", source128, "anchored gained set size (summary)",
               table128["gained_vs_dyn125"], len(anchored_sets["dyn128p2"]))
    checks.add("dyn128p2_summary_join", source128,
               "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
               len(anchored_sets["dyn128p2"] ^ {row["sha256"] for row in rows128 if row["gained_vs_dyn125"] == "1"}))
    checks.add("dyn128p2_summary_join", source128, "anchor exact_ok rows in cohort (summary)",
               table128["dyn125_before_exact_ok"], sum(row["sha256"] in dev_exact for row in rows128))
    checks.add("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv",
               "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
               sum(row["dyn125_status"] != dev_status[row["sha256"]] for row in rows128))
    checks.add("dyn128p2_summary_join", source128, "D1-only exact_ok from d1_only_status (summary)",
               table128["d1_only_exact_ok"], sum(row["d1_only_status"] == EXACT_OK for row in rows128))
    checks.add("dyn128p2_summary_join", source128, "D1 causal gained from status columns (summary)",
               table128["gained_d1_vs_same_base"],
               sum(row["same_base_before_status"] != EXACT_OK and row["d1_only_status"] == EXACT_OK for row in rows128))
    checks.add("dyn128p2_summary_join", source128, "D2 gained over D1 from status columns (summary)",
               table128["gained_d2_over_d1"],
               sum(row["d1_only_status"] != EXACT_OK and row["after_status"] == EXACT_OK for row in rows128))
    checks.add("dyn128p2_summary_join", source128, "D1 lost from status columns (summary)",
               table128["lost_d1_vs_same_base"],
               sum(row["same_base_before_status"] == EXACT_OK and row["d1_only_status"] != EXACT_OK for row in rows128))
    checks.add("dyn128p2_summary_join", source128, "D2 lost from status columns (summary)",
               table128["lost_d2_over_d1"],
               sum(row["d1_only_status"] == EXACT_OK and row["after_status"] != EXACT_OK for row in rows128))
    retained_flag_regression("dyn128p2", "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv",
                             load("dyn-128-phase2-regression.csv"), table128)

    # dyn-131 phase 2 detail: anchored flag, anchor agreement, subclusters, regression.
    rows131 = cohorts["dyn131p2"]
    table131 = metric_tables["dyn131p2"]
    gained131 = transitions["dyn131p2"]["gained"]
    source131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    checks.add("dyn131p2_summary_join", source131, "anchored gained set size (summary)",
               table131["gained_vs_dyn125"], len(anchored_sets["dyn131p2"]))
    checks.add("dyn131p2_summary_join", source131,
               "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0,
               len(anchored_sets["dyn131p2"] ^ {row["sha256"] for row in rows131 if row["gained_vs_dyn125"] == "1"}))
    checks.add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
               "targets whose anchor status is validation_failed (derived)", len(rows131),
               sum(dev_status[row["sha256"]] == "validation_failed" for row in rows131))
    checks.add("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
               "cohort dyn125_status mismatches vs anchor file (must be 0)", 0,
               sum(row["dyn125_status"] != dev_status[row["sha256"]] for row in rows131))
    checks.add("dyn131p2_summary_join", source131, "kernel-invalid targets from subcluster (summary)",
               table131["target_kernel_invalid"],
               sum(row["subcluster"] == "rule3-valid-kernel-invalid" for row in rows131))
    checks.add("dyn131p2_summary_join", source131, "open-shell targets from subcluster (summary)",
               table131["target_open_shell"],
               sum(row["subcluster"] == "open-shell-3-free-edges" for row in rows131))
    checks.add("dyn131p2_summary_join", source131, "kernel-invalid causal gains (summary)",
               table131["gained_kernel_invalid"],
               sum(row["subcluster"] == "rule3-valid-kernel-invalid" and row["sha256"] in gained131 for row in rows131))
    checks.add("dyn131p2_summary_join", source131, "open-shell causal gains (summary)",
               table131["gained_open_shell"],
               sum(row["subcluster"] == "open-shell-3-free-edges" and row["sha256"] in gained131 for row in rows131))
    retained_flag_regression("dyn131p2", "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv",
                             load("dyn-131-phase2-regression.csv"), table131)

    # dyn-134 phase 2 detail: fit/cause columns, anchor causes, regression, remainder.
    rows134 = cohorts["dyn134p2"]
    groups134 = transitions["dyn134p2"]
    table134 = metric_tables["dyn134p2"]
    source134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    checks.add("dyn134p2_summary_join", source134, "retained exact from status columns (summary)",
               table134["cohort_retained_exact"], len(groups134["retained"]))
    checks.add("dyn134p2_summary_join", source134, "still refused from after_status (summary)",
               table134["cohort_still_refused"], len(groups134["failing"]))
    checks.add("dyn134p2_summary_join", source134, "fit-complete rows from fit_complete column (summary)",
               table134["cohort_fit_complete"], sum(row["fit_complete"] == "1" for row in rows134))
    checks.add("dyn134p2_summary_join", source134, "after rows still at unfitted-faces (summary)",
               table134["cohort_after_unfitted_faces"],
               sum(row["after_cause"] == "unfitted-faces" for row in rows134))
    checks.add("dyn134p2_summary_join", source134, "after timeout rows from after_cause (summary)",
               table134["cohort_after_timeouts"], sum(row["after_cause"].startswith("timeout") for row in rows134))
    checks.add("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
               "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0,
               sum(row["dyn125_cause"] != dev_cause[row["part_id"]] for row in rows134))
    checks.add("dyn134p2_anchor_join_dyn415", "dyn-134-phase2-cohort.csv",
               "cohort rows with before_cause edge-spline-exceeded (dyn-415 claimed)",
               PUBLISHED["dyn134_pre_cause_edge_spline"],
               sum(row["before_cause"] == "edge-spline-exceeded" for row in rows134))
    checks.add("dyn134p2_anchor_join_dyn415", "dyn-134-phase2-cohort.csv",
               "causal gains with census_band no_closed_shell (dyn-415 claimed)",
               PUBLISHED["dyn134_gain_census_no_closed_shell"],
               sum(row["census_band"] == "no_closed_shell" and row["part_id"] in groups134["gained"] for row in rows134))
    regression134_rows = load("dyn-134-phase2-regression.csv")
    regression134 = transition_sets(regression134_rows, "part_id", "before_status", "after_status")
    source134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    checks.add("dyn134p2_regression", source134r, "regression measured rows (summary)",
               table134["regression_sample_parts"], len(regression134_rows))
    checks.add("dyn134p2_regression", source134r, "regression lost set size (summary)",
               table134["regression_lost"], len(regression134["lost"]))
    checks.add("dyn134p2_regression", source134r, "regression before exact_ok (summary)",
               table134["regression_before_exact"], len(regression134["lost"]) + len(regression134["retained"]))
    checks.add("dyn134p2_regression", source134r, "regression after exact_ok (summary)",
               table134["regression_after_exact"], len(regression134["retained"]) + len(regression134["gained"]))
    checks.add("dyn134p2_regression", source134r, "regression retained set size (summary)",
               table134["regression_retained"], len(regression134["retained"]))
    checks.add("dyn134p2_remainder_join_dyn415", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
               "unmeasured remainder of unfitted-faces population (dyn-415 claimed)",
               PUBLISHED["unmeasured"]["dyn134p2"], populations["unfitted-faces"] - len(rows134))

    # Pairwise disjointness of causal, anchored and cohort pools, then totals.
    causal_sets = {key: transitions[key]["gained"] for key in TICKET_KEYS}
    cohort_sets = {key: {row[TICKETS[key]["id"]] for row in cohorts[key]} for key in TICKET_KEYS}
    overlap_source = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for label, pools in (("causal", causal_sets), ("anchored", anchored_sets), ("cohort", cohort_sets)):
        for first, second in combinations(TICKET_KEYS, 2):
            checks.add(f"overlap_{label}", overlap_source,
                       f"{label} overlap {first} x {second} (dyn-415 claimed)", 0, len(pools[first] & pools[second]))

    causal_union = set().union(*causal_sets.values())
    anchored_union = set().union(*anchored_sets.values())
    low_total = len(dev_exact) + len(causal_union)
    high_total = len(dev_exact) + len(anchored_union)
    total_source = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    checks.add("total_join_dyn415", total_source, "causal union size equals sum of causal gains",
               sum(len(causal_sets[key]) for key in TICKET_KEYS), len(causal_union))
    checks.add("total_join_dyn415", total_source, "anchored union size equals sum of anchored gains",
               sum(len(anchored_sets[key]) for key in TICKET_KEYS), len(anchored_union))
    checks.add("total_join_dyn415", total_source, "causal total baseline plus gains (dyn-415 claimed)",
               PUBLISHED["low"], low_total)
    checks.add("total_join_dyn415", total_source, "anchored total baseline plus gains (dyn-415 claimed)",
               PUBLISHED["high"], high_total)
    checks.add("total_join_dyn415", total_source,
               "intervening between anchors (anchored minus causal, dyn-415 claimed)",
               PUBLISHED["high"] - PUBLISHED["low"], high_total - low_total)
    checks.add("total_join_dyn415", total_source, "reconciliation interval (dyn-415 claimed)",
               f"[{PUBLISHED['low']}, {PUBLISHED['high']}]", f"[{low_total}, {high_total}]")
    checks.add("total", total_source, "causal gains already exact in anchor (must be 0)", 0,
               len(causal_union & dev_exact))
    checks.add("total", total_source, "anchored gains already exact in anchor (must be 0)", 0,
               len(anchored_union & dev_exact))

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
            writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks.rows)

    matched = sum(row["result"] == "MATCH" for row in checks.rows)
    causal_counts = [len(causal_sets[key]) for key in TICKET_KEYS]
    anchored_counts = [len(anchored_sets[key]) for key in TICKET_KEYS]
    print(f"checks={len(checks.rows)} matches={matched} mismatches={len(checks.rows) - matched}")
    print(f"baseline {len(dev_exact)}/{len(dev_rows)}; causal {causal_counts} sum {low_total}; "
          f"anchored {anchored_counts} sum {high_total}; interval [{low_total}, {high_total}] "
          f"(accounting spread, not a rerun)")
    return 0 if matched == len(checks.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
