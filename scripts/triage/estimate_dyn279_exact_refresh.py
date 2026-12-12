#!/usr/bin/env python3
"""dyn-279: honest exact-count estimate without a corpus rerun.

Reconciles the dyn-125 full-dev baseline (530/1381) with the measured
same-base gains of dyn-126 (+6), dyn-128 phase 2 (+23), dyn-131 phase 2
(+2) and dyn-134 phase 2 (+2), reading only committed CSVs under
``docs/evidence/data/``. Every per-part count is re-derived from the
per-part CSVs and cross-checked against the ticket's summary CSV; a
mismatch exits non-zero. Sha256 intersections between the gained sets
and between the measured cohorts are computed, not asserted.

The output is an accounting reconciliation, not a rerun: each gain was
measured against its own branch-base before-arm at a different HEAD,
the mechanisms were never all enabled together on the full corpus, and
parts/remainders outside the measured samples are unobserved. The
``[563, 579]`` spread is the distance between two accounting anchors
(same-base causal gains vs. dyn-125-anchored after-exact counts); it is
not a confidence interval and not a bound on what a rerun would find.
No corpus payload, STEP file, runtime JSONL or held-out v2 data is read.
The only write is the CSV given by ``--out``.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
OUT = DATA / "dyn-279-exact-estimate.csv"

FIELDS = [
    "row_id",
    "section",
    "ticket",
    "dyn125_cause",
    "cohort_population_dyn125",
    "cohort_measured",
    "before_exact_measured",
    "after_exact_measured",
    "gained_vs_same_base",
    "gained_vs_dyn125",
    "lost_vs_same_base_measured",
    "regression_measured",
    "regression_lost_measured",
    "source_csvs",
    "notes",
]


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def summary_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_csv(name)}


def check(label: str, expected: object, observed: object) -> None:
    if str(expected) != str(observed):
        raise SystemExit(f"mismatch {label}: summary={expected} derived={observed}")


def pct(part: int, whole: int) -> str:
    return f"{part / whole * 100:.4f}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="verify --out instead of writing")
    args = parser.parse_args()

    parts125 = read_csv("dyn-125-dev-parts.csv")
    by_sha = {row["sha256"]: row for row in parts125}
    check("dyn-125 parts rows", len(parts125), len(by_sha))
    baseline = sum(row["status"] == "exact_ok" for row in parts125)
    total = len(parts125)
    summary125 = [r for r in read_csv("dyn-125-dev-summary.csv") if r["row"] == "all_dev_parts"]
    check("dyn-125 summary rows", 1, len(summary125))
    check("dyn-125 exact_ok", summary125[0]["exact_ok"], baseline)
    check("dyn-125 denominator", summary125[0]["denominator"], total)
    pop125 = {
        cause: sum(
            row["status"] == "emitter_refused" and row["primary_cause"] == cause for row in parts125
        )
        for cause in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces")
    }

    gains: dict[str, set[str]] = {}
    gains125: dict[str, set[str]] = {}
    cohorts: dict[str, set[str]] = {}
    rows: list[dict[str, str]] = []

    def add(row_id: str, **kw: str) -> None:
        row = {field: "" for field in FIELDS}
        row.update(row_id=row_id, section="ticket", **kw)
        rows.append(row)

    # dyn-126: 100-part sample of the 311 dyn-125 no-closed-shell cohort.
    rows126 = read_csv("dyn-126-sample-parts.csv")
    cohort126 = [r for r in rows126 if r["population"] == "cohort_no_closed_shell"]
    regress126 = [r for r in rows126 if r["population"] == "regression_exact_ok"]
    sum126 = {r["population"]: r for r in read_csv("dyn-126-summary.csv")}["cohort_no_closed_shell"]
    g126 = {r["sha256"] for r in cohort126 if r["outcome"] == "gained_exact"}
    before126 = sum(r["before_status"] == "exact_ok" for r in cohort126)
    after126 = sum(r["after_status"] == "exact_ok" for r in cohort126)
    check("dyn-126 gained", sum126["gained_exact"], len(g126))
    check("dyn-126 before", sum126["before_exact"], before126)
    check("dyn-126 after", sum126["after_exact"], after126)
    check("dyn-126 lost", sum126["lost_exact"],
          sum(r["before_status"] == "exact_ok" and r["after_status"] != "exact_ok" for r in cohort126))
    check("dyn-126 regression lost", 0,
          sum(r["before_status"] == "exact_ok" and r["after_status"] != "exact_ok" for r in regress126))
    gains["dyn-126"] = g126
    gains125["dyn-126"] = {sha for sha in g126 if by_sha[sha]["status"] != "exact_ok"}
    retained125_126 = {
        r["sha256"] for r in cohort126
        if r["outcome"] == "retained_exact" and by_sha[r["sha256"]]["status"] != "exact_ok"
    }
    cohorts["dyn-126"] = {r["sha256"] for r in cohort126}
    add("dyn126",
        ticket="dyn-126", dyn125_cause="no-closed-shell",
        cohort_population_dyn125=str(pop125["no-closed-shell"]),
        cohort_measured=str(len(cohort126)),
        before_exact_measured=str(before126), after_exact_measured=str(after126),
        gained_vs_same_base=str(len(g126)),
        gained_vs_dyn125=str(len(gains125["dyn-126"] | retained125_126)),
        lost_vs_same_base_measured="0",
        regression_measured=str(len(regress126)), regression_lost_measured="0",
        source_csvs="dyn-126-summary.csv;dyn-126-sample-parts.csv;dyn-125-dev-parts.csv",
        notes="sample 100/311; the 4 retained cohort parts were already exact at the "
              "dyn-126 before-arm but not in dyn-125 (intervening merges, not the rescue)")

    # dyn-128 phase 2: full 134-part edge-spline-exceeded cohort.
    rows128 = read_csv("dyn-128-phase2-cohort.csv")
    sum128 = summary_map("dyn-128-phase2-summary.csv")
    g128 = {r["sha256"] for r in rows128 if r["gained_vs_same_base"] == "1"}
    g128_125 = {r["sha256"] for r in rows128 if r["gained_vs_dyn125"] == "1"}
    check("dyn-128 gained_vs_same_base", sum128["gained_vs_same_base"], len(g128))
    check("dyn-128 gained_vs_dyn125", sum128["gained_vs_dyn125"], len(g128_125))
    check("dyn-128 lost", sum128["lost_vs_same_base"],
          sum(r["lost_vs_same_base"] == "1" for r in rows128))
    check("dyn-128 regression lost", sum128["regression_lost"],
          sum(r["after_status"] != "exact_ok" for r in read_csv("dyn-128-phase2-regression.csv")))
    gains["dyn-128p2"] = g128
    gains125["dyn-128p2"] = g128_125
    cohorts["dyn-128p2"] = {r["sha256"] for r in rows128}
    add("dyn128p2",
        ticket="dyn-128p2", dyn125_cause="edge-spline-exceeded",
        cohort_population_dyn125=str(pop125["edge-spline-exceeded"]),
        cohort_measured=str(len(rows128)),
        before_exact_measured=sum128["same_base_before_exact_ok"],
        after_exact_measured=sum128["after_exact_ok"],
        gained_vs_same_base=str(len(g128)), gained_vs_dyn125=str(len(g128_125)),
        lost_vs_same_base_measured=sum128["lost_vs_same_base"],
        regression_measured=sum128["regression_sample_parts"],
        regression_lost_measured=sum128["regression_lost"],
        source_csvs="dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv;dyn-128-phase2-regression.csv",
        notes="full cohort; 11 of the 34 dyn-125-anchored gains were already exact at "
              "the same-base before-arm (intervening merges, not D1/D2)")

    # dyn-131 phase 2: 13 designed targets, all validation_failed in dyn-125.
    rows131 = read_csv("dyn-131-phase2-parts.csv")
    sum131 = summary_map("dyn-131-phase2-summary.csv")
    g131 = {r["sha256"] for r in rows131 if r["gained_vs_same_base"] == "1"}
    g131_125 = {r["sha256"] for r in rows131 if r["gained_vs_dyn125"] == "1"}
    check("dyn-131 gained_vs_same_base", sum131["gained_vs_same_base"], len(g131))
    check("dyn-131 gained_vs_dyn125", sum131["gained_vs_dyn125"], len(g131_125))
    check("dyn-131 lost", sum131["lost_vs_same_base"],
          sum(r["lost_vs_same_base"] == "1" for r in rows131))
    check("dyn-131 regression lost", sum131["regression_lost"],
          sum(r["after_status"] != "exact_ok" for r in read_csv("dyn-131-phase2-regression.csv")))
    gains["dyn-131p2"] = g131
    gains125["dyn-131p2"] = g131_125
    cohorts["dyn-131p2"] = {r["sha256"] for r in rows131}
    add("dyn131p2",
        ticket="dyn-131p2", dyn125_cause="validation_failed (BRepCheck_CheckFail)",
        cohort_population_dyn125="13 designed targets (11 kernel-invalid + 2 open-shell)",
        cohort_measured=str(len(rows131)),
        before_exact_measured=sum131["same_base_before_exact_ok"],
        after_exact_measured=sum131["after_exact_ok"],
        gained_vs_same_base=str(len(g131)), gained_vs_dyn125=str(len(g131_125)),
        lost_vs_same_base_measured=sum131["lost_vs_same_base"],
        regression_measured=sum131["regression_sample_parts"],
        regression_lost_measured=sum131["regression_lost"],
        source_csvs="dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv;dyn-131-phase2-regression.csv",
        notes="1 of the 3 dyn-125-anchored gains was already exact at the same-base "
              "before-arm (intervening merge, not dyn-131p2)")

    # dyn-134 phase 2: 99-part sample of the 298 dyn-125 unfitted-faces cohort.
    rows134 = read_csv("dyn-134-phase2-cohort.csv")
    sum134 = summary_map("dyn-134-phase2-summary.csv")
    g134 = {r["part_id"] for r in rows134 if r["movement"] == "gained"}
    check("dyn-134 gained", sum134["cohort_gained_exact"], len(g134))
    check("dyn-134 before", sum134["cohort_before_exact"],
          sum(r["before_status"] == "exact_ok" for r in rows134))
    check("dyn-134 after", sum134["cohort_after_exact"],
          sum(r["after_status"] == "exact_ok" for r in rows134))
    check("dyn-134 lost", sum134["cohort_lost_exact"],
          sum(r["before_status"] == "exact_ok" and r["after_status"] != "exact_ok" for r in rows134))
    check("dyn-134 regression lost", sum134["regression_lost"],
          sum(r["after_status"] != "exact_ok" for r in read_csv("dyn-134-phase2-regression.csv")))
    gains["dyn-134p2"] = g134
    gains125["dyn-134p2"] = {sha for sha in g134 if by_sha[sha]["status"] != "exact_ok"}
    cohorts["dyn-134p2"] = {r["part_id"] for r in rows134}
    add("dyn134p2",
        ticket="dyn-134p2", dyn125_cause="unfitted-faces",
        cohort_population_dyn125=str(pop125["unfitted-faces"]),
        cohort_measured=str(len(rows134)),
        before_exact_measured=str(sum(r["before_status"] == "exact_ok" for r in rows134)),
        after_exact_measured=str(sum(r["after_status"] == "exact_ok" for r in rows134)),
        gained_vs_same_base=str(len(g134)), gained_vs_dyn125=str(len(gains125["dyn-134p2"])),
        lost_vs_same_base_measured="0",
        regression_measured=sum134["regression_sample_parts"],
        regression_lost_measured=sum134["regression_lost"],
        source_csvs="dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv;dyn-134-phase2-regression.csv",
        notes="sample 99/298; disjoint by dyn-125 primary_cause even though one gain "
              "carries census_band no_closed_shell and 3 cohort rows refuse as "
              "edge-spline-exceeded at the dyn-134 before-arm")

    names = list(gains)
    overlaps = {
        f"{a}x{b}": len(gains[a] & gains[b])
        for i, a in enumerate(names) for b in names[i + 1:]
    }
    cohort_overlaps = {
        f"{a}x{b}": len(cohorts[a] & cohorts[b])
        for i, a in enumerate(names) for b in names[i + 1:]
    }
    union_causal = set().union(*gains.values())
    gains125["dyn-126"] |= retained125_126
    union_125 = set().union(*gains125.values())
    check("causal union is the disjoint sum", sum(len(v) for v in gains.values()), len(union_causal))
    check("dyn125-anchored union is the disjoint sum",
          sum(len(v) for v in gains125.values()), len(union_125))
    check("no causal gain was exact in dyn-125", 0,
          sum(by_sha[sha]["status"] == "exact_ok" for sha in union_causal))
    check("no anchored gain was exact in dyn-125", 0,
          sum(by_sha[sha]["status"] == "exact_ok" for sha in union_125))

    causal_total = baseline + len(union_causal)
    anchored_total = baseline + len(union_125)

    def total_row(row_id: str, value: int, notes: str) -> None:
        rows.append({
            "row_id": row_id, "section": "total", "ticket": "dyn-279",
            "dyn125_cause": "", "cohort_population_dyn125": "",
            "cohort_measured": "", "before_exact_measured": "",
            "after_exact_measured": "", "gained_vs_same_base": "",
            "gained_vs_dyn125": "", "lost_vs_same_base_measured": "",
            "regression_measured": "", "regression_lost_measured": "",
            "source_csvs": "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv",
            "notes": f"{value}/{total} = {pct(value, total)}%; {notes}",
        })

    rows.append({
        "row_id": "baseline_dyn125", "section": "total", "ticket": "dyn-125",
        "dyn125_cause": "", "cohort_population_dyn125": "",
        "cohort_measured": "", "before_exact_measured": "",
        "after_exact_measured": "", "gained_vs_same_base": "",
        "gained_vs_dyn125": "", "lost_vs_same_base_measured": "",
        "regression_measured": "", "regression_lost_measured": "",
        "source_csvs": "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv",
        "notes": f"{baseline}/{total} = {pct(baseline, total)}%; historical full-dev run, "
                 "not re-executed here",
    })
    total_row("causal_same_base_sum", causal_total,
              "530 + 6 + 23 + 2 + 2 (disjoint by sha256); same-base gains only")
    total_row("dyn125_anchored_sum", anchored_total,
              "530 + 10 + 34 + 3 + 2 (disjoint by sha256); counts parts already exact "
              "at a branch same-base before-arm but not in dyn-125 (4 + 11 + 1 = 16)")
    rows.append({
        "row_id": "reconciliation_interval", "section": "total", "ticket": "dyn-279",
        "dyn125_cause": "", "cohort_population_dyn125": "",
        "cohort_measured": "", "before_exact_measured": "",
        "after_exact_measured": "", "gained_vs_same_base": "",
        "gained_vs_dyn125": "", "lost_vs_same_base_measured": "",
        "regression_measured": "", "regression_lost_measured": "",
        "source_csvs": "all ticket rows above",
        "notes": f"[{causal_total}, {anchored_total}] of {total} "
                 f"({pct(causal_total, total)}%..{pct(anchored_total, total)}%): spread "
                 "between two accounting anchors, NOT a confidence interval and NOT "
                 "bounds on a rerun; unmeasured remainders (dyn-126: 211 of 311, "
                 "dyn-134: 199 of 298) and unmeasured losses outside the regression "
                 "samples can move a true rerun outside this spread",
    })
    rows.append({
        "row_id": "gained_set_overlaps", "section": "overlap", "ticket": "dyn-279",
        "dyn125_cause": "", "cohort_population_dyn125": "",
        "cohort_measured": "", "before_exact_measured": "",
        "after_exact_measured": "", "gained_vs_same_base": "",
        "gained_vs_dyn125": "", "lost_vs_same_base_measured": "",
        "regression_measured": "", "regression_lost_measured": "",
        "source_csvs": "per-part CSVs of dyn-126, dyn-128p2, dyn-131p2, dyn-134p2",
        "notes": "; ".join(f"{k}={v}" for k, v in overlaps.items())
                 + "; cohort overlaps: "
                 + "; ".join(f"{k}={v}" for k, v in cohort_overlaps.items()),
    })

    if args.check:
        if not args.out.exists():
            print(f"missing estimate CSV: {args.out}", file=sys.stderr)
            return 1
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != rows:
            print(f"estimate CSV differs from {args.out}; regenerate without --check",
                  file=sys.stderr)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

    print(f"dyn-279 estimate (no rerun): baseline {baseline}/{total} ({pct(baseline, total)}%); "
          f"causal same-base sum {causal_total}/{total} ({pct(causal_total, total)}%); "
          f"dyn125-anchored sum {anchored_total}/{total} ({pct(anchored_total, total)}%); "
          f"interval [{causal_total}, {anchored_total}]; gained-set overlaps "
          f"{overlaps}; cohort overlaps {cohort_overlaps}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
