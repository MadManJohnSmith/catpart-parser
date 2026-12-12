#!/usr/bin/env python3
"""Independent recount audit of the dyn-126 planar-cap rescue artifacts."""

from __future__ import annotations

import argparse
import csv
import importlib.util
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-126-sample-parts.csv"
SUMMARY = DATA / "dyn-126-summary.csv"
CAUSES = DATA / "dyn-126-causes.csv"
CHECKER = ROOT / "scripts" / "triage" / "check_exact_step_dyn126_csvs.py"
PINNED_TEST = ROOT / "tests" / "test_exact_step_dyn126_csvs.py"


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        cid = "C%03d" % self.n
        match = str(expected) == str(observed)
        self.checks.append(
            {
                "check_id": cid,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if match else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
            )
            writer.writeheader()
            writer.writerows(self.checks)


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_exact_step_dyn126_csvs", CHECKER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--causes", type=Path, default=CAUSES)
    parser.add_argument("--out", type=Path, default=DATA / "dyn-170-dyn126-recount-checks.csv")
    args = parser.parse_args()

    audit = Audit()

    _h, parts = read_csv(args.parts)
    _h, summary = read_csv(args.summary)
    _h, causes = read_csv(args.causes)

    # --- file shape ---
    audit.add("file_shape", "per-part rows", 300, len(parts))
    keys = [(r["population"], r["sha256"]) for r in parts]
    audit.add("file_shape", "unique (population, sha256)", 300, len(set(keys)))
    audit.add("file_shape", "duplicate (population, sha256)", 0, len(keys) - len(set(keys)))
    cohort = [r for r in parts if r["population"] == "cohort_no_closed_shell"]
    regression = [r for r in parts if r["population"] == "regression_exact_ok"]
    audit.add("file_shape", "cohort rows", 100, len(cohort))
    audit.add("file_shape", "regression rows", 200, len(regression))
    audit.add("file_shape", "cohort/regression disjoint sha256", True,
              set(r["sha256"] for r in cohort).isdisjoint(set(r["sha256"] for r in regression)))
    audit.add("file_shape", "cohort sorted by sha256", True,
              cohort == sorted(cohort, key=lambda r: r["sha256"]))
    audit.add("file_shape", "regression sorted by sha256", True,
              regression == sorted(regression, key=lambda r: r["sha256"]))
    audit.add("file_shape", "summary rows", 2, len(summary))
    audit.add("file_shape", "causes rows", 14, len(causes))

    # --- summary recomputed from parts ---
    def _summary_row(pop_rows):
        return {
            "sample_size": str(len(pop_rows)),
            "before_exact": str(sum(r["before_status"] == "exact_ok" for r in pop_rows)),
            "after_exact": str(sum(r["after_status"] == "exact_ok" for r in pop_rows)),
            "gained_exact": str(sum(r["outcome"] == "gained_exact" for r in pop_rows)),
            "retained_exact": str(sum(r["outcome"] == "retained_exact" for r in pop_rows)),
            "lost_exact": str(sum(r["outcome"] == "lost_exact" for r in pop_rows)),
            "still_failing": str(sum(r["outcome"] == "still_failing" for r in pop_rows)),
        }

    summary_by_pop = {r["population"]: r for r in summary}
    for pop, pop_rows in (("cohort_no_closed_shell", cohort), ("regression_exact_ok", regression)):
        expected = _summary_row(pop_rows)
        actual = {k: summary_by_pop[pop][k] for k in expected}
        for field in expected:
            audit.add("summary", f"{pop} {field}", expected[field], actual[field])

    # ticket headline claims
    audit.add("headline", "cohort before_exact (ticket 4)", 4,
              sum(r["before_status"] == "exact_ok" for r in cohort))
    audit.add("headline", "cohort after_exact (ticket 10)", 10,
              sum(r["after_status"] == "exact_ok" for r in cohort))
    audit.add("headline", "cohort gained_exact (ticket 6)", 6,
              sum(r["outcome"] == "gained_exact" for r in cohort))
    audit.add("headline", "cohort retained_exact (ticket 4)", 4,
              sum(r["outcome"] == "retained_exact" for r in cohort))
    audit.add("headline", "cohort lost_exact (ticket 0)", 0,
              sum(r["outcome"] == "lost_exact" for r in cohort))
    audit.add("headline", "cohort still_failing (ticket 90)", 90,
              sum(r["outcome"] == "still_failing" for r in cohort))
    audit.add("headline", "regression before_exact (ticket 200)", 200,
              sum(r["before_status"] == "exact_ok" for r in regression))
    audit.add("headline", "regression after_exact (ticket 200)", 200,
              sum(r["after_status"] == "exact_ok" for r in regression))
    audit.add("headline", "regression gained_exact (ticket 0)", 0,
              sum(r["outcome"] == "gained_exact" for r in regression))
    audit.add("headline", "regression retained_exact (ticket 200)", 200,
              sum(r["outcome"] == "retained_exact" for r in regression))
    audit.add("headline", "regression lost_exact (ticket 0)", 0,
              sum(r["outcome"] == "lost_exact" for r in regression))
    audit.add("headline", "regression still_failing (ticket 0)", 0,
              sum(r["outcome"] == "still_failing" for r in regression))

    # --- status counts ---
    cb = Counter(r["before_status"] for r in cohort)
    ca = Counter(r["after_status"] for r in cohort)
    audit.add("status_counts", "cohort before exact_ok", 4, cb.get("exact_ok", 0))
    audit.add("status_counts", "cohort before emitter_refused", 96, cb.get("emitter_refused", 0))
    audit.add("status_counts", "cohort after exact_ok", 10, ca.get("exact_ok", 0))
    audit.add("status_counts", "cohort after emitter_refused", 89, ca.get("emitter_refused", 0))
    audit.add("status_counts", "cohort after error", 1, ca.get("error", 0))
    audit.add("status_counts", "regression before all exact_ok", 200,
              sum(r["before_status"] == "exact_ok" for r in regression))
    audit.add("status_counts", "regression after all exact_ok", 200,
              sum(r["after_status"] == "exact_ok" for r in regression))

    # --- cause counts (specific cells) ---
    def _cell(pop_rows, phase, status, cause):
        return sum(r[f"{phase}_status"] == status and r[f"{phase}_primary_cause"] == cause for r in pop_rows)

    audit.add("cause_counts", "cohort before emitter_refused/no-closed-shell", 95,
              _cell(cohort, "before", "emitter_refused", "no-closed-shell"))
    audit.add("cause_counts", "cohort before emitter_refused/unsupported-surface", 1,
              _cell(cohort, "before", "emitter_refused", "unsupported-surface"))
    audit.add("cause_counts", "cohort before exact_ok/exact_ok", 4,
              _cell(cohort, "before", "exact_ok", "exact_ok"))
    audit.add("cause_counts", "cohort after exact_ok/exact_ok", 10,
              _cell(cohort, "after", "exact_ok", "exact_ok"))
    audit.add("cause_counts", "cohort after emitter_refused/no-closed-shell", 80,
              _cell(cohort, "after", "emitter_refused", "no-closed-shell"))
    audit.add("cause_counts", "cohort after emitter_refused/unfitted-faces", 4,
              _cell(cohort, "after", "emitter_refused", "unfitted-faces"))
    audit.add("cause_counts", "cohort after emitter_refused/edge-spline-exceeded", 1,
              _cell(cohort, "after", "emitter_refused", "edge-spline-exceeded"))
    audit.add("cause_counts", "cohort after emitter_refused/loop-role-undecided", 1,
              _cell(cohort, "after", "emitter_refused", "loop-role-undecided"))
    audit.add("cause_counts", "cohort after emitter_refused/corner-refit-residual-exceeded", 1,
              _cell(cohort, "after", "emitter_refused", "corner-refit-residual-exceeded"))
    audit.add("cause_counts", "cohort after emitter_refused/cone-apex-degenerate", 1,
              _cell(cohort, "after", "emitter_refused", "cone-apex-degenerate"))
    audit.add("cause_counts", "cohort after emitter_refused/unsupported-surface", 1,
              _cell(cohort, "after", "emitter_refused", "unsupported-surface"))
    audit.add("cause_counts", "cohort after error/timeout", 1,
              _cell(cohort, "after", "error", "timeout"))

    # causes CSV recomputed vs committed
    checker = _load_checker()
    checker_errors = checker.check_causes(parts, causes)
    audit.add("causes_csv", "committed causes CSV matches per-part rows", 0, len(checker_errors))

    # --- exact-row OCCT gates ---
    exact_rows = [r for r in parts if r["after_status"] == "exact_ok"]
    audit.add("exact_gates", "exact rows total", 210, len(exact_rows))
    audit.add("exact_gates", "exact rows all rule1/2/3 yes", True,
              all(r["after_rule1_ok"] == "yes" and r["after_rule2_ok"] == "yes" and r["after_rule3_ok"] == "yes"
                  for r in exact_rows))
    audit.add("exact_gates", "exact rows vol err <= tol", True,
              all(float(r["after_rel_volume_err"]) <= float(r["after_volume_tol_rel"]) + 1e-12 for r in exact_rows))
    audit.add("exact_gates", "exact rows vertex dist <= 1e-3 mm", True,
              all(float(r["after_max_vertex_dist_mm"]) <= 1e-3 for r in exact_rows))
    audit.add("exact_gates", "exact rows positive solids", True,
              all(float(r["after_n_solids"]) > 0 for r in exact_rows))

    # --- rescue fail-closed ---
    gains = [r for r in cohort if r["outcome"] == "gained_exact"]
    audit.add("rescue", "gained rows", 6, len(gains))
    audit.add("rescue", "gains all rescue_no_closed_shell=yes", True,
              all(r["rescue_no_closed_shell"] == "yes" for r in gains))
    audit.add("rescue", "gains all rescue_planar_caps>=1", True,
              all(int(r["rescue_planar_caps"]) >= 1 for r in gains))
    audit.add("rescue", "gains total accepted planar caps (ticket 31)", 31,
              sum(int(r["rescue_planar_caps"]) for r in gains))
    audit.add("rescue", "gains closure steps all planar-cap", True,
              all(r["rescue_closure_steps"] == "planar-cap" for r in gains))
    audit.add("rescue", "gains total solids", 20,
              sum(int(r["after_n_solids"]) for r in gains))
    cap_accepted_refused = [r for r in cohort if r["rescue_no_closed_shell"] == "yes"
                            and r["after_status"] != "exact_ok"
                            and int(r["rescue_planar_caps"] or 0) >= 1]
    audit.add("rescue", "cap-accepted but refused by later stage", 8, len(cap_accepted_refused))
    audit.add("rescue", "cap-accepted refused: 4 unfitted-faces", 4,
              sum(r["after_primary_cause"] == "unfitted-faces" for r in cap_accepted_refused))
    empty_mesh = [r for r in cohort if r["rescue_triangle_count"] == "0"]
    audit.add("rescue", "empty triangle pool rows (ticket 29)", 29, len(empty_mesh))
    timeout_rows = [r for r in cohort if r["after_status"] == "error"]
    audit.add("rescue", "timeout rows (ticket 1)", 1, len(timeout_rows))
    retained = [r for r in cohort if r["outcome"] == "retained_exact"]
    audit.add("rescue", "retained cohort rows took no rescue path", 4,
              sum(r["rescue_no_closed_shell"] == "" for r in retained))
    audit.add("rescue", "regression rows took no rescue path", 200,
              sum(r["rescue_no_closed_shell"] == "" for r in regression))

    # --- pinned tests describe merged CSVs ---
    audit.add("pinned_tests", "checker file exists", True, CHECKER.exists())
    audit.add("pinned_tests", "pinned test file exists", True, PINNED_TEST.exists())
    family_errors = checker.check_family(DATA)
    audit.add("pinned_tests", "checker.check_family(DATA) == []", 0, len(family_errors))
    audit.add("pinned_tests", "cohort sample >= MIN_COHORT(60)", True,
              len(cohort) >= checker.MIN_COHORT)
    audit.add("pinned_tests", "regression sample >= MIN_REGRESSION(150)", True,
              len(regression) >= checker.MIN_REGRESSION)
    audit.add("pinned_tests", "cohort has >=1 gain (pinned test)", True,
              sum(r["outcome"] == "gained_exact" for r in cohort) >= 1)
    audit.add("pinned_tests", "regression has 0 losses (pinned test)", True,
              not any(r["outcome"] == "lost_exact" for r in regression))

    audit.write(args.out)
    print(f"dyn-126 recount audit: {len(parts)} parts, {len(audit.checks)} checks, "
          f"{len(audit.failures)} mismatches")
    if audit.failures:
        for c in audit.failures:
            print(f"  MISMATCH {c['check_id']}: {c['description']} "
                  f"expected={c['expected']} observed={c['observed']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
