#!/usr/bin/env python3
"""dyn-450: independent recount of dyn-432 from before/after transitions.

Every measured part in dyn-126, dyn-128 phase 2, dyn-131 phase 2 and
dyn-134 phase 2 is reclassified here from its own before/after status
pair in the committed per-part CSVs (gained: after exact_ok only;
lost: before exact_ok only; kept: both; still: neither).  Anchored
gains are the after-exact ids minus the dyn-125 exact set.  Nothing
published by dyn-432 enters those set constructions: its figures
(124 checks, baseline 530/1381, [563, 579], zero overlaps) appear
only as the expected side of join checks, and own-ticket summary
CSVs are joined the same way.  Flag columns in the per-part files
are cross-checked against the reclassified sets, never used to
build them.  No dyn-432 or dyn-415 artefact is read at runtime.

CSV-only, lightweight and local: no corpus run, no STEP/JSONL or
payload read, no held-out v2, and no rerun percentage is claimed.
"""

from __future__ import annotations

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_OUT = DATA_DIR / "dyn-450-dyn432-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]
OK = "exact_ok"
ORDER = ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")

# Figures dyn-432 published: join expectations only, never inputs.
CLAIMED = {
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


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA_DIR / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def metrics_of(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_csv(name)}


def classify(rows: list[dict[str, str]], id_col: str, before: str, after: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {"gained": set(), "lost": set(), "kept": set(), "still": set()}
    for row in rows:
        was = row[before] == OK
        now = row[after] == OK
        if now and not was:
            out["gained"].add(row[id_col])
        elif was and not now:
            out["lost"].add(row[id_col])
        elif was:
            out["kept"].add(row[id_col])
        else:
            out["still"].add(row[id_col])
    return out


class Ledger:
    def __init__(self) -> None:
        self.entries: list[dict[str, str]] = []

    def push(self, category: str, source: str, label: str, expected: object, observed: object) -> None:
        self.entries.append(
            {
                "check_id": f"C{len(self.entries) + 1:03d}",
                "category": category,
                "source": source,
                "description": label,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )


# Cohort layout per ticket: (file, summary file, id, before col, after col,
# marker col, marker value, marker label, summary metric names).
SPECS = (
    (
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
    (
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
    (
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
    (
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true", help="compare against --out instead of writing")
    args = parser.parse_args()
    book = Ledger()

    # Anchor: dyn-125 population, exact set and per-part lookups.
    dev = read_csv("dyn-125-dev-parts.csv")
    status_by_id = {r["sha256"]: r["status"] for r in dev}
    cause_by_id = {r["sha256"]: r["primary_cause"] for r in dev}
    exact125 = {pid for pid, st in status_by_id.items() if st == OK}
    summary125 = next(r for r in read_csv("dyn-125-dev-summary.csv") if r["row"] == "all_dev_parts")
    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    book.push("baseline", src125, "denominator (summary)", summary125["denominator"], len(dev))
    book.push("baseline", src125, "exact_ok count from status column (summary)", summary125["exact_ok"], len(exact125))
    book.push("baseline", "dyn-125-dev-parts.csv", "unique part ids equal row count", len(dev), len(status_by_id))
    book.push("baseline_join_dyn432", "dyn-125-dev-parts.csv", "baseline exact_ok (dyn-432 claimed)", CLAIMED["baseline_exact"], len(exact125))
    book.push("baseline_join_dyn432", "dyn-125-dev-parts.csv", "total parts (dyn-432 claimed)", CLAIMED["baseline_total"], len(dev))
    pop_counts: dict[str, int] = {}
    for cause, claimed_n in CLAIMED["population"].items():
        pop_counts[cause] = sum(1 for r in dev if r["status"] == "emitter_refused" and r["primary_cause"] == cause)
        book.push(
            "dyn125_population_join_dyn432",
            "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {cause} (dyn-432 claimed)",
            claimed_n,
            pop_counts[cause],
        )

    # Own-ticket summary readers.
    by_pop126 = {r["population"]: r for r in read_csv("dyn-126-summary.csv")}
    tables = {key: metrics_of(spec[2]) for spec in SPECS for key in (spec[0],) if key != "dyn126"}

    def own_value(key: str, metric: str) -> str:
        if key == "dyn126":
            return by_pop126["cohort_no_closed_shell"][metric]
        return tables[key][metric]

    # Reclassify each cohort from status pairs only.
    cohort_rows: dict[str, list[dict[str, str]]] = {}
    moves: dict[str, dict[str, set[str]]] = {}
    anchored: dict[str, set[str]] = {}
    for key, parts_file, _summary_file, id_col, before_col, after_col, _mc, _mv, _ml, _metrics in SPECS:
        rows = read_csv(parts_file)
        if key == "dyn126":
            rows = [r for r in rows if r["population"] == "cohort_no_closed_shell"]
        cohort_rows[key] = rows
        moves[key] = classify(rows, id_col, before_col, after_col)
        anchored[key] = {r[id_col] for r in rows if r[after_col] == OK} - exact125

    # Per-ticket joins: own summary, marker flags, dyn-432 claims, anchor.
    for key, parts_file, summary_file, id_col, _bc, _ac, marker_col, marker_val, marker_label, metrics in SPECS:
        rows = cohort_rows[key]
        mv = moves[key]
        src = f"{summary_file};{parts_file}"
        m_meas, m_before, m_after, m_gained, m_lost = metrics
        book.push(f"{key}_summary_join", src, "measured rows (summary)", own_value(key, m_meas), len(rows))
        book.push(f"{key}_summary_join", src, "before exact_ok from status columns (summary)", own_value(key, m_before), len(mv["lost"]) + len(mv["kept"]))
        book.push(f"{key}_summary_join", src, "after exact_ok from status columns (summary)", own_value(key, m_after), len(mv["gained"]) + len(mv["kept"]))
        book.push(f"{key}_summary_join", src, "causal gained set size (summary)", own_value(key, m_gained), len(mv["gained"]))
        book.push(f"{key}_summary_join", src, "causal lost set size (summary)", own_value(key, m_lost), len(mv["lost"]))
        marked = {r[id_col] for r in rows if r[marker_col] == marker_val}
        book.push(f"{key}_flag_join", src, f"causal gained set equals {marker_label} set (symmetric difference)", 0, len(mv["gained"] ^ marked))
        book.push(f"{key}_join_dyn432", src, "causal gained (dyn-432 claimed)", CLAIMED["causal"][key], len(mv["gained"]))
        book.push(f"{key}_join_dyn432", src, "anchored gained (dyn-432 claimed)", CLAIMED["anchored"][key], len(anchored[key]))
        book.push(f"{key}_join_dyn432", src, "anchored minus causal (intervening retained, dyn-432 claimed)", CLAIMED["gap"][key], len(anchored[key]) - len(mv["gained"]))
        book.push(f"{key}_anchor", "dyn-125-dev-parts.csv", "causal gains already exact_ok in dyn-125 anchor (must be 0)", 0, len(mv["gained"] & exact125))
        book.push(f"{key}_anchor", src, "cohort ids absent from dyn-125 parts file (must be 0)", 0, sum(1 for r in rows if r[id_col] not in status_by_id))

    # dyn-126 detail.
    rows126 = cohort_rows["dyn126"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    sum126 = by_pop126["cohort_no_closed_shell"]
    book.push("dyn126_summary_join", src126, "retained exact from status columns (summary)", sum126["retained_exact"], len(moves["dyn126"]["kept"]))
    book.push("dyn126_summary_join", src126, "still failing from after_status (summary)", sum126["still_failing"], len(moves["dyn126"]["still"]))
    book.push("dyn126_anchor", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv", "cohort anchor primary_cause mismatches (must be 0)", 0, sum(1 for r in rows126 if cause_by_id[r["sha256"]] != "no-closed-shell"))
    reg126_rows = [r for r in read_csv("dyn-126-sample-parts.csv") if r["population"] == "regression_exact_ok"]
    reg126 = classify(reg126_rows, "sha256", "before_status", "after_status")
    reg126_sum = by_pop126["regression_exact_ok"]
    book.push("dyn126_regression", src126, "regression measured rows (summary)", reg126_sum["sample_size"], len(reg126_rows))
    book.push("dyn126_regression", src126, "regression lost set size (summary)", reg126_sum["lost_exact"], len(reg126["lost"]))
    book.push("dyn126_regression_join_dyn432", "dyn-126-sample-parts.csv", "regression lost (dyn-432 claimed)", CLAIMED["dyn126_reg_lost"], len(reg126["lost"]))
    book.push("dyn126_remainder_join_dyn432", "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv", "unmeasured remainder of no-closed-shell population (dyn-432 claimed)", CLAIMED["rest"]["dyn126"], pop_counts["no-closed-shell"] - len(rows126))

    def retained_regression(prefix: str, summary_file: str, reg_file: str, table: dict[str, str]) -> None:
        rows = read_csv(reg_file)
        src = f"{summary_file};{reg_file}"
        book.push(f"{prefix}_regression", src, "regression measured rows (summary)", table["regression_sample_parts"], len(rows))
        book.push(f"{prefix}_regression", src, "regression lost from after_status (summary)", table["regression_lost"], sum(1 for r in rows if r["after_status"] != OK))
        book.push(f"{prefix}_regression", src, "regression retained flag count (summary)", table["regression_retained"], sum(1 for r in rows if r["retained"] == "1"))
        book.push(f"{prefix}_regression", reg_file, "regression retained-flag mismatches vs after_status (must be 0)", 0, sum(1 for r in rows if (r["retained"] == "1") != (r["after_status"] == OK)))

    # dyn-128 phase 2 detail: anchored flag, anchor agreement, D1/D2, regression.
    rows128 = cohort_rows["dyn128p2"]
    tab128 = tables["dyn128p2"]
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    book.push("dyn128p2_summary_join", src128, "anchored gained set size (summary)", tab128["gained_vs_dyn125"], len(anchored["dyn128p2"]))
    book.push("dyn128p2_summary_join", src128, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn128p2"] ^ {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}))
    book.push("dyn128p2_summary_join", src128, "anchor exact_ok rows in cohort (summary)", tab128["dyn125_before_exact_ok"], sum(1 for r in rows128 if r["sha256"] in exact125))
    book.push("dyn128p2_summary_join", "dyn-128-phase2-cohort.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(1 for r in rows128 if r["dyn125_status"] != status_by_id[r["sha256"]]))
    book.push("dyn128p2_summary_join", src128, "D1-only exact_ok from d1_only_status (summary)", tab128["d1_only_exact_ok"], sum(1 for r in rows128 if r["d1_only_status"] == OK))
    book.push("dyn128p2_summary_join", src128, "D1 causal gained from status columns (summary)", tab128["gained_d1_vs_same_base"], sum(1 for r in rows128 if r["same_base_before_status"] != OK and r["d1_only_status"] == OK))
    book.push("dyn128p2_summary_join", src128, "D2 gained over D1 from status columns (summary)", tab128["gained_d2_over_d1"], sum(1 for r in rows128 if r["d1_only_status"] != OK and r["after_status"] == OK))
    book.push("dyn128p2_summary_join", src128, "D1 lost from status columns (summary)", tab128["lost_d1_vs_same_base"], sum(1 for r in rows128 if r["same_base_before_status"] == OK and r["d1_only_status"] != OK))
    book.push("dyn128p2_summary_join", src128, "D2 lost from status columns (summary)", tab128["lost_d2_over_d1"], sum(1 for r in rows128 if r["d1_only_status"] == OK and r["after_status"] != OK))
    retained_regression("dyn128p2", "dyn-128-phase2-summary.csv", "dyn-128-phase2-regression.csv", tab128)

    # dyn-131 phase 2 detail: anchored flag, anchor agreement, subclusters, regression.
    rows131 = cohort_rows["dyn131p2"]
    tab131 = tables["dyn131p2"]
    gained131 = moves["dyn131p2"]["gained"]
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    book.push("dyn131p2_summary_join", src131, "anchored gained set size (summary)", tab131["gained_vs_dyn125"], len(anchored["dyn131p2"]))
    book.push("dyn131p2_summary_join", src131, "anchored set equals gained_vs_dyn125 flag set (symmetric difference)", 0, len(anchored["dyn131p2"] ^ {r["sha256"] for r in rows131 if r["gained_vs_dyn125"] == "1"}))
    book.push("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "targets whose anchor status is validation_failed (derived)", len(rows131), sum(1 for r in rows131 if status_by_id[r["sha256"]] == "validation_failed"))
    book.push("dyn131p2_anchor", "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv", "cohort dyn125_status mismatches vs anchor file (must be 0)", 0, sum(1 for r in rows131 if r["dyn125_status"] != status_by_id[r["sha256"]]))
    book.push("dyn131p2_summary_join", src131, "kernel-invalid targets from subcluster (summary)", tab131["target_kernel_invalid"], sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid"))
    book.push("dyn131p2_summary_join", src131, "open-shell targets from subcluster (summary)", tab131["target_open_shell"], sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges"))
    book.push("dyn131p2_summary_join", src131, "kernel-invalid causal gains (summary)", tab131["gained_kernel_invalid"], sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid" and r["sha256"] in gained131))
    book.push("dyn131p2_summary_join", src131, "open-shell causal gains (summary)", tab131["gained_open_shell"], sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges" and r["sha256"] in gained131))
    retained_regression("dyn131p2", "dyn-131-phase2-summary.csv", "dyn-131-phase2-regression.csv", tab131)

    # dyn-134 phase 2 detail: fit/cause columns, anchor causes, regression, remainder.
    rows134 = cohort_rows["dyn134p2"]
    tab134 = tables["dyn134p2"]
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    book.push("dyn134p2_summary_join", src134, "retained exact from status columns (summary)", tab134["cohort_retained_exact"], len(moves["dyn134p2"]["kept"]))
    book.push("dyn134p2_summary_join", src134, "still refused from after_status (summary)", tab134["cohort_still_refused"], len(moves["dyn134p2"]["still"]))
    book.push("dyn134p2_summary_join", src134, "fit-complete rows from fit_complete column (summary)", tab134["cohort_fit_complete"], sum(1 for r in rows134 if r["fit_complete"] == "1"))
    book.push("dyn134p2_summary_join", src134, "after rows still at unfitted-faces (summary)", tab134["cohort_after_unfitted_faces"], sum(1 for r in rows134 if r["after_cause"] == "unfitted-faces"))
    book.push("dyn134p2_summary_join", src134, "after timeout rows from after_cause (summary)", tab134["cohort_after_timeouts"], sum(1 for r in rows134 if r["after_cause"].startswith("timeout")))
    book.push("dyn134p2_anchor", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "cohort dyn125_cause mismatches vs anchor file (must be 0)", 0, sum(1 for r in rows134 if r["dyn125_cause"] != cause_by_id[r["part_id"]]))
    book.push("dyn134p2_anchor_join_dyn432", "dyn-134-phase2-cohort.csv", "cohort rows with before_cause edge-spline-exceeded (dyn-432 claimed)", CLAIMED["dyn134_before_edge_spline"], sum(1 for r in rows134 if r["before_cause"] == "edge-spline-exceeded"))
    book.push("dyn134p2_anchor_join_dyn432", "dyn-134-phase2-cohort.csv", "causal gains with census_band no_closed_shell (dyn-432 claimed)", CLAIMED["dyn134_gain_no_closed_band"], sum(1 for r in rows134 if r["census_band"] == "no_closed_shell" and r["part_id"] in moves["dyn134p2"]["gained"]))
    reg134_rows = read_csv("dyn-134-phase2-regression.csv")
    reg134 = classify(reg134_rows, "part_id", "before_status", "after_status")
    src134r = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    book.push("dyn134p2_regression", src134r, "regression measured rows (summary)", tab134["regression_sample_parts"], len(reg134_rows))
    book.push("dyn134p2_regression", src134r, "regression lost set size (summary)", tab134["regression_lost"], len(reg134["lost"]))
    book.push("dyn134p2_regression", src134r, "regression before exact_ok (summary)", tab134["regression_before_exact"], len(reg134["lost"]) + len(reg134["kept"]))
    book.push("dyn134p2_regression", src134r, "regression after exact_ok (summary)", tab134["regression_after_exact"], len(reg134["kept"]) + len(reg134["gained"]))
    book.push("dyn134p2_regression", src134r, "regression retained set size (summary)", tab134["regression_retained"], len(reg134["kept"]))
    book.push("dyn134p2_remainder_join_dyn432", "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv", "unmeasured remainder of unfitted-faces population (dyn-432 claimed)", CLAIMED["rest"]["dyn134p2"], pop_counts["unfitted-faces"] - len(rows134))

    # Pairwise overlaps of reclassified pools, then totals and interval.
    causal = {key: moves[key]["gained"] for key in ORDER}
    id_col_of = {spec[0]: spec[3] for spec in SPECS}
    cohorts = {key: {r[id_col_of[key]] for r in cohort_rows[key]} for key in ORDER}
    overlap_src = "reclassified per-part sets from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    for pool_name, pools in (("causal", causal), ("anchored", anchored), ("cohort", cohorts)):
        for first, second in combinations(ORDER, 2):
            book.push(f"overlap_{pool_name}", overlap_src, f"{pool_name} overlap {first} x {second} (dyn-432 claimed)", 0, len(pools[first] & pools[second]))
    causal_union = set().union(*causal.values())
    anchored_union = set().union(*anchored.values())
    lo_total = len(exact125) + len(causal_union)
    hi_total = len(exact125) + len(anchored_union)
    total_src = "dyn-125-dev-parts.csv;reclassified gain sets of the four tickets"
    book.push("total_join_dyn432", total_src, "causal union size equals sum of causal gains", sum(len(causal[k]) for k in ORDER), len(causal_union))
    book.push("total_join_dyn432", total_src, "anchored union size equals sum of anchored gains", sum(len(anchored[k]) for k in ORDER), len(anchored_union))
    book.push("total_join_dyn432", total_src, "causal total baseline plus gains (dyn-432 claimed)", CLAIMED["lo"], lo_total)
    book.push("total_join_dyn432", total_src, "anchored total baseline plus gains (dyn-432 claimed)", CLAIMED["hi"], hi_total)
    book.push("total_join_dyn432", total_src, "intervening between anchors (anchored minus causal, dyn-432 claimed)", CLAIMED["hi"] - CLAIMED["lo"], hi_total - lo_total)
    book.push("total_join_dyn432", total_src, "reconciliation interval (dyn-432 claimed)", f"[{CLAIMED['lo']}, {CLAIMED['hi']}]", f"[{lo_total}, {hi_total}]")
    book.push("total", total_src, "causal gains already exact in anchor (must be 0)", 0, len(causal_union & exact125))
    book.push("total", total_src, "anchored gains already exact in anchor (must be 0)", 0, len(anchored_union & exact125))

    if args.check:
        if not args.out.exists():
            print(f"missing checks CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != book.entries:
            print(f"checks CSV differs from {args.out}; regenerate without --check", file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(book.entries)

    matched = sum(1 for r in book.entries if r["result"] == "MATCH")
    print(f"checks={len(book.entries)} matches={matched} mismatches={len(book.entries) - matched}")
    print(
        f"baseline {len(exact125)}/{len(dev)}; causal {[len(causal[k]) for k in ORDER]} sum {lo_total}; "
        f"anchored {[len(anchored[k]) for k in ORDER]} sum {hi_total}; interval [{lo_total}, {hi_total}] "
        f"(accounting spread, not a rerun)"
    )
    return 0 if matched == len(book.entries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
