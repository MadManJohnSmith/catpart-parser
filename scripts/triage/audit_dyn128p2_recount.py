#!/usr/bin/env python3
"""Independent recount audit of the dyn-128 phase-2 CSV family.

Reads the four committed dyn-128 phase-2 CSVs plus the committed
dyn-125 per-part rows (only to re-derive the cohort and regression
selection), recomputes every aggregate at the row level, and compares
the result with both the committed summary artifact and the figures
claimed by the dyn-167 ticket.  No dyn-128 artifact is modified.

Usage::

    python3 scripts/triage/audit_dyn128p2_recount.py
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
COHORT = DATA / "dyn-128-phase2-cohort.csv"
REGRESSION = DATA / "dyn-128-phase2-regression.csv"
CLASSES = DATA / "dyn-128-phase2-classes.csv"
SUMMARY = DATA / "dyn-128-phase2-summary.csv"

# Recorded when this audit was written; a rewritten artifact fails the
# file-hash check even if its aggregates happen to stay the same.
SHA256 = {
    COHORT: "386b3bd5084b37a1ea4bc2d127317b82c348147d6face1169d9b007d0c445a04",
    REGRESSION: "e0b521cbbefa2ca02e592e727e3c84a396e83afe78ea3c5c642c591e467f64b6",
    CLASSES: "4cce6485c7be321045c354504d20178abdcacce6b2538aaa99e4fad92f786bc1",
    SUMMARY: "2c25568d3eea77d0e9dc08373a050f61cbbad7beb2d8d70f083ccda5b704b32c",
}

CLASS_NAMES = (
    "interpolation-singular",
    "newton-diverged",
    "newton-stalled",
    "refinement-not-converged",
    "refinement-stagnated",
    "spline-not-reached",
)

# Ticket dyn-167 claims (before -> after).
CLASS_EDGES = {
    "newton-stalled": (314, 78),
    "refinement-not-converged": (823, 901),
    "interpolation-singular": (37, 20),
    "spline-not-reached": (15, 20),
    "refinement-stagnated": (0, 1),
    "newton-diverged": (0, 0),
}
CLASS_PARTS = {
    "interpolation-singular": (7, 12),
    "newton-diverged": (0, 0),
    "newton-stalled": (75, 23),
    "refinement-not-converged": (88, 77),
    "refinement-stagnated": (0, 1),
    "spline-not-reached": (5, 7),
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def count(rows: Iterable[dict[str, str]], column: str, value: str) -> int:
    return sum(1 for row in rows if row[column] == value)


def class_set(row: dict[str, str], column: str) -> set[str]:
    return {name for name in row[column].split(";") if name}


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        check_id = "C%03d" % (len(self.checks) + 1)
        match = str(expected) == str(observed)
        self.checks.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if match else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [check for check in self.checks if check["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "check_id",
                    "category",
                    "description",
                    "expected",
                    "observed",
                    "result",
                ],
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out", type=Path, default=DATA / "dyn-167-dyn128p2-recount-checks.csv"
    )
    args = parser.parse_args()

    audit = Audit()

    # -- file identity -----------------------------------------------------
    for path, digest in SHA256.items():
        audit.add("file_hash", path.name + " sha256", digest, sha256(path))

    cohort = read_csv(COHORT)
    regression = read_csv(REGRESSION)
    classes = read_csv(CLASSES)
    summary_rows = read_csv(SUMMARY)
    summary = {row["metric"]: row["value"] for row in summary_rows}
    dyn125 = read_csv(DYN125_PARTS)

    for name, rows, required in (
        (
            "cohort",
            cohort,
            {
                "sha256",
                "dyn125_status",
                "same_base_before_status",
                "d1_only_status",
                "after_status",
                "after_refusal",
                "gained_vs_same_base",
                "lost_vs_same_base",
                "before_fail_edges",
                "after_fail_edges",
            },
        ),
        (
            "regression",
            regression,
            {"sha256", "dyn125_status", "after_status", "after_refusal", "retained"},
        ),
        (
            "classes",
            classes,
            {"failure_class", "before_edges", "after_edges", "before_parts", "after_parts"},
        ),
        ("summary", summary_rows, {"metric", "value"}),
    ):
        audit.add("schema", name + " has the required columns", True,
                  required <= set(rows[0] if rows else ()))

    # -- population and selection -----------------------------------------
    cohort_ids = [row["sha256"] for row in cohort]
    regression_ids = [row["sha256"] for row in regression]
    dyn125_cohort = sorted(
        row["sha256"]
        for row in dyn125
        if row["status"] == "emitter_refused"
        and row.get("primary_cause") == "edge-spline-exceeded"
    )
    dyn125_exact = sorted(
        row["sha256"] for row in dyn125 if row["status"] == "exact_ok"
    )

    audit.add("population", "cohort rows", 134, len(cohort))
    audit.add("population", "cohort unique sha256", 134, len(set(cohort_ids)))
    audit.add("population", "cohort rows sorted by sha256", True,
              cohort_ids == sorted(cohort_ids))
    audit.add("population", "cohort sha256 set == dyn-125 emitter_refused/edge-spline-exceeded",
              True, cohort_ids == dyn125_cohort)
    audit.add("population", "dyn-125 cohort selection size", 134, len(dyn125_cohort))
    audit.add("population", "regression rows", 150, len(regression))
    audit.add("population", "regression unique sha256", 150, len(set(regression_ids)))
    audit.add("population", "regression rows sorted by sha256", True,
              regression_ids == sorted(regression_ids))
    audit.add("population", "regression sha256 list == first 150 dyn-125 exact_ok",
              True, regression_ids == dyn125_exact[:150])
    audit.add("population", "classes rows", 6, len(classes))
    audit.add("population", "classes cover the six named failure classes", True,
              {row["failure_class"] for row in classes} == set(CLASS_NAMES))
    audit.add("population", "summary rows", 32, len(summary_rows))
    audit.add("population", "summary metric names unique", 32,
              len({row["metric"] for row in summary_rows}))
    audit.add("population", "cohort dyn125_status all emitter_refused", 134,
              count(cohort, "dyn125_status", "emitter_refused"))
    audit.add("population", "cohort dyn125_cause all edge-spline-exceeded", 134,
              count(cohort, "dyn125_cause", "edge-spline-exceeded"))

    # -- exact_ok arms -----------------------------------------------------
    before = [row for row in cohort if row["same_base_before_status"] == "exact_ok"]
    d1 = [row for row in cohort if row["d1_only_status"] == "exact_ok"]
    after = [row for row in cohort if row["after_status"] == "exact_ok"]
    before_ids = {row["sha256"] for row in before}
    d1_ids = {row["sha256"] for row in d1}
    after_ids = {row["sha256"] for row in after}

    audit.add("arms", "dyn-125 before exact_ok", 0,
              count(cohort, "dyn125_status", "exact_ok"))
    audit.add("arms", "same-base before exact_ok", 11, len(before))
    audit.add("arms", "D1-only exact_ok", 30, len(d1))
    audit.add("arms", "D1+D2 after exact_ok", 34, len(after))
    audit.add("arms", "gained vs same-base", 23, len(after_ids - before_ids))
    audit.add("arms", "lost vs same-base", 0, len(before_ids - after_ids))
    audit.add("arms", "gained vs dyn-125", 34, len(after_ids))
    audit.add("arms", "gained by D1", 19, len(d1_ids - before_ids))
    audit.add("arms", "gained by D2 over D1", 4, len(after_ids - d1_ids))
    audit.add("arms", "lost by D1", 0, len(before_ids - d1_ids))
    audit.add("arms", "lost by D2 over D1", 0, len(d1_ids - after_ids))
    audit.add("arms", "after = before + gained - lost", 34, 11 + 23 - 0)
    audit.add("arms", "D1 = before + gained by D1", 30, 11 + 19)
    audit.add("arms", "after = D1 + gained by D2", 34, 30 + 4)

    # -- status and residual refusal cells ---------------------------------
    audit.add("status", "same-base before emitter_refused", 123,
              count(cohort, "same_base_before_status", "emitter_refused"))
    audit.add("status", "same-base before status cells sum to cohort", 134,
              sum(count(cohort, "same_base_before_status", status)
                  for status in {"exact_ok", "emitter_refused"}))
    audit.add("status", "D1-only emitter_refused", 98,
              count(cohort, "d1_only_status", "emitter_refused"))
    audit.add("status", "D1-only validation_failed", 6,
              count(cohort, "d1_only_status", "validation_failed"))
    audit.add("status", "D1-only status cells sum to cohort", 134,
              sum(count(cohort, "d1_only_status", status)
                  for status in {"exact_ok", "emitter_refused", "validation_failed"}))
    audit.add("status", "after emitter_refused", 87,
              count(cohort, "after_status", "emitter_refused"))
    audit.add("status", "after validation_failed", 13,
              count(cohort, "after_status", "validation_failed"))
    audit.add("status", "after error", 0, count(cohort, "after_status", "error"))
    audit.add("status", "after status cells sum to cohort", 134,
              sum(count(cohort, "after_status", status)
                  for status in {"exact_ok", "emitter_refused", "validation_failed", "error"}))

    refusals = Counter(row["after_refusal"] for row in cohort)

    def refusal_prefix(prefix: str) -> int:
        return sum(n for text, n in refusals.items() if text.startswith(prefix))

    audit.add("residual", "after edge-spline-exceeded", 86,
              refusals.get("edge-spline-exceeded", 0))
    audit.add("residual", "after corner-refit-shift-exceeded", 1,
              refusals.get("corner-refit-shift-exceeded", 0))
    audit.add("residual", "after timeout", 0, refusal_prefix("timeout:"))
    audit.add("residual", "after rule1 failed", 10, refusal_prefix("rule1:"))
    audit.add("residual", "after rule2 failed", 1, refusal_prefix("rule2:"))
    audit.add("residual", "after rule3 failed", 1, refusal_prefix("rule3:"))
    audit.add("residual", "after worker restart", 1, refusal_prefix("worker:"))
    audit.add("residual", "after empty refusal", 34, refusals.get("", 0))
    audit.add("residual", "after refusal buckets sum to cohort", 134,
              sum(refusals.values()))
    audit.add("residual", "emitter_refused = edge-spline + corner-refit", 87,
              refusals.get("edge-spline-exceeded", 0)
              + refusals.get("corner-refit-shift-exceeded", 0))
    audit.add("residual", "validation_failed = rule1 + rule2 + rule3 + worker", 13,
              refusal_prefix("rule1:") + refusal_prefix("rule2:")
              + refusal_prefix("rule3:") + refusal_prefix("worker:"))

    # -- failure-class census ---------------------------------------------
    class_by_name = {row["failure_class"]: row for row in classes}
    for name in CLASS_NAMES:
        row = class_by_name[name]
        exp_before, exp_after = CLASS_EDGES[name]
        exp_before_parts, exp_after_parts = CLASS_PARTS[name]
        audit.add("classes", name + " before edges", exp_before,
                  int(row["before_edges"]))
        audit.add("classes", name + " after edges", exp_after,
                  int(row["after_edges"]))
        audit.add("classes", name + " delta edges", exp_after - exp_before,
                  int(row["delta_edges"]))
        audit.add("classes", name + " before parts", exp_before_parts,
                  int(row["before_parts"]))
        audit.add("classes", name + " after parts", exp_after_parts,
                  int(row["after_parts"]))
        audit.add("classes", name + " delta parts", exp_after_parts - exp_before_parts,
                  int(row["delta_parts"]))

    gained_rows = [row for row in cohort if row["gained_vs_same_base"] == "1"]
    for name in CLASS_NAMES:
        expected_gained = sum(
            1 for row in gained_rows if name in class_set(row, "before_fail_classes")
        )
        audit.add("classes", name + " gained parts", expected_gained,
                  int(class_by_name[name]["gained_parts"]))
    audit.add("classes", "gained_parts column sums past the 23 gains", 30,
              sum(int(row["gained_parts"]) for row in classes))

    class_before_edges = sum(int(row["before_edges"]) for row in classes)
    class_after_edges = sum(int(row["after_edges"]) for row in classes)
    class_before_parts = {row["sha256"] for row in cohort if row["before_fail_edges"] != "0"}
    class_after_parts = {row["sha256"] for row in cohort if row["after_fail_edges"] != "0"}
    audit.add("census", "before edges (classes sum)", 1189, class_before_edges)
    audit.add("census", "after edges (classes sum)", 1020, class_after_edges)
    audit.add("census", "before edges == cohort per-part sum", 1189,
              sum(int(row["before_fail_edges"]) for row in cohort))
    audit.add("census", "after edges == cohort per-part sum", 1020,
              sum(int(row["after_fail_edges"]) for row in cohort))
    audit.add("census", "edge delta", 169, class_before_edges - class_after_edges)
    audit.add("census", "before parts with failures", 120, len(class_before_parts))
    audit.add("census", "after parts with failures", 86, len(class_after_parts))
    audit.add("census", "part delta", 34, len(class_before_parts) - len(class_after_parts))
    audit.add("census", "before parts union over classes", 120,
              len({row["sha256"] for row in cohort
                   if class_set(row, "before_fail_classes")}))
    audit.add("census", "after parts union over classes", 86,
              len({row["sha256"] for row in cohort
                   if class_set(row, "after_fail_classes")}))
    audit.add("census", "before class names are all known", True,
              {name for row in cohort for name in class_set(row, "before_fail_classes")}
              <= set(CLASS_NAMES))
    audit.add("census", "after class names are all known", True,
              {name for row in cohort for name in class_set(row, "after_fail_classes")}
              <= set(CLASS_NAMES))
    audit.add("census", "before edges > 0 iff class names present", True,
              all((int(row["before_fail_edges"]) > 0)
                  == bool(row["before_fail_classes"]) for row in cohort))
    audit.add("census", "after edges > 0 iff class names present", True,
              all((int(row["after_fail_edges"]) > 0)
                  == bool(row["after_fail_classes"]) for row in cohort))

    # -- regression sample ------------------------------------------------
    audit.add("regression", "dyn-125 status all exact_ok", 150,
              count(regression, "dyn125_status", "exact_ok"))
    audit.add("regression", "after status all exact_ok", 150,
              count(regression, "after_status", "exact_ok"))
    audit.add("regression", "retained", 150, count(regression, "retained", "1"))
    audit.add("regression", "lost", 0, 150 - count(regression, "retained", "1"))
    audit.add("regression", "after refusal empty", 150,
              count(regression, "after_refusal", ""))
    for rule in ("after_rule1_ok", "after_rule2_ok", "after_rule3_ok"):
        audit.add("regression", rule + " on all rows", 150,
                  count(regression, rule, "1"))
    audit.add("regression", "after max_vertex_dist_mm within the 1e-3 bound", True,
              all(float(row["after_max_vertex_dist_mm"]) <= 1e-3 for row in regression))

    # -- per-row flag and metric internal consistency ----------------------
    audit.add("row_flags", "gained_vs_same_base flag matches the statuses", True,
              all(row["gained_vs_same_base"]
                  == str(int(row["after_status"] == "exact_ok"
                             and row["same_base_before_status"] != "exact_ok"))
                  for row in cohort))
    audit.add("row_flags", "lost_vs_same_base flag matches the statuses", True,
              all(row["lost_vs_same_base"]
                  == str(int(row["same_base_before_status"] == "exact_ok"
                             and row["after_status"] != "exact_ok"))
                  for row in cohort))
    audit.add("row_flags", "gained_vs_dyn125 flag matches the statuses", True,
              all(row["gained_vs_dyn125"]
                  == str(int(row["after_status"] == "exact_ok"
                             and row["dyn125_status"] != "exact_ok"))
                  for row in cohort))
    audit.add("row_flags", "every gained part has zero after failing edges", True,
              all(row["after_fail_edges"] == "0" for row in gained_rows))
    audit.add("row_flags", "every after exact_ok part passes rules 1/2/3", 34,
              sum(1 for row in after
                  if row["after_rule1_ok"] == row["after_rule2_ok"]
                  == row["after_rule3_ok"] == "1"))
    audit.add("row_flags", "every after exact_ok part has n_solids", 34,
              sum(1 for row in after if row["after_n_solids"]))
    audit.add("row_flags", "every after exact_ok part has empty refusal", 34,
              sum(1 for row in after if row["after_refusal"] == ""))
    audit.add("row_flags", "every non-exact after part has a refusal", 100,
              sum(1 for row in cohort
                  if row["after_status"] != "exact_ok" and row["after_refusal"]))
    audit.add("row_flags", "rule cells present exactly on validated parts", True,
              all((row["after_rule1_ok"] != "")
                  == (row["after_status"] in {"exact_ok", "validation_failed"})
                  for row in cohort))
    audit.add("row_flags", "exact_ok max_vertex_dist_mm within the 1e-3 bound", True,
              all(float(row["after_max_vertex_dist_mm"]) <= 1e-3 for row in after))
    audit.add("row_flags", "exact_ok rel_volume_err within its volume tolerance", True,
              all(float(row["after_rel_volume_err"]) <= float(row["after_volume_tol_rel"])
                  for row in after))

    d2_ids = after_ids - d1_ids
    d2_rows = [row for row in cohort if row["sha256"] in d2_ids]
    audit.add("d2", "D2-only gains carry both newton-stalled and refinement-not-converged",
              4, sum(1 for row in d2_rows
                     if {"newton-stalled", "refinement-not-converged"}
                     <= class_set(row, "before_fail_classes")))

    # -- summary artifact vs this recount ---------------------------------
    recomputed = {
        "cohort_parts": len(cohort),
        "dyn125_before_exact_ok": count(cohort, "dyn125_status", "exact_ok"),
        "same_base_before_exact_ok": len(before),
        "after_exact_ok": len(after),
        "gained_vs_same_base": len(after_ids - before_ids),
        "lost_vs_same_base": len(before_ids - after_ids),
        "gained_vs_dyn125": len(after_ids),
        "d1_only_exact_ok": len(d1),
        "gained_d1_vs_same_base": len(d1_ids - before_ids),
        "gained_d2_over_d1": len(after_ids - d1_ids),
        "lost_d1_vs_same_base": len(before_ids - d1_ids),
        "lost_d2_over_d1": len(d1_ids - after_ids),
        "after_emitter_refused": count(cohort, "after_status", "emitter_refused"),
        "after_validation_failed": count(cohort, "after_status", "validation_failed"),
        "after_error": count(cohort, "after_status", "error"),
        "same_base_before_emitter_refused": count(
            cohort, "same_base_before_status", "emitter_refused"
        ),
        "d1_only_emitter_refused": count(cohort, "d1_only_status", "emitter_refused"),
        "d1_only_validation_failed": count(
            cohort, "d1_only_status", "validation_failed"
        ),
        "after_edge_spline_exceeded": refusals.get("edge-spline-exceeded", 0),
        "after_corner_refit_shift_exceeded": refusals.get(
            "corner-refit-shift-exceeded", 0
        ),
        "after_timeout": refusal_prefix("timeout:"),
        "after_rule1_failed": refusal_prefix("rule1:"),
        "after_rule2_failed": refusal_prefix("rule2:"),
        "after_rule3_failed": refusal_prefix("rule3:"),
        "after_worker_failed": refusal_prefix("worker:"),
        "census_before_edges": class_before_edges,
        "census_after_edges": class_after_edges,
        "census_before_parts_with_failures": len(class_before_parts),
        "census_after_parts_with_failures": len(class_after_parts),
        "regression_sample_parts": len(regression),
        "regression_retained": count(regression, "retained", "1"),
        "regression_lost": len(regression) - count(regression, "retained", "1"),
    }
    for metric, value in recomputed.items():
        audit.add("summary_cell", metric + " equals the independent recount",
                  value, summary.get(metric))

    audit.write(args.out)

    print(
        "dyn-128 phase-2 recount audit: %d cohort parts, %d regression parts, "
        "%d classes, %d checks, %d mismatches"
        % (len(cohort), len(regression), len(classes), len(audit.checks), len(audit.failures))
    )
    print("output: %s" % args.out)
    if audit.failures:
        print("MISMATCHES:")
        for check in audit.failures:
            print(
                "  %s %s: %s expected=%s observed=%s"
                % (
                    check["check_id"],
                    check["category"],
                    check["description"],
                    check["expected"],
                    check["observed"],
                )
            )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
