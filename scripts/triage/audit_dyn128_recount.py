#!/usr/bin/env python3
"""Independent recount audit of the dyn-128 edge-spline census."""

from __future__ import annotations

import argparse
import csv
import hashlib
import statistics
import sys
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-128-edge-spline-parts.csv"
EDGES = DATA / "dyn-128-edge-spline-edges.csv"

PARTS_SHA256 = "50eeafecc4550879acb990f7318fba1cb0b1f1d73e0c46ec6cb3582e99e1930e"
EDGES_SHA256 = "2402e2bf8c6aef872b153fd53c9f78b70b1010ce0be2c5caada78c55830c29ca"

CAUSES = [
    "refinement-not-converged",
    "newton-stalled",
    "interpolation-singular",
    "spline-not-reached",
]

RAISE_SITES = {
    "refinement-not-converged": ("_interpolating_curve_impl", "1454"),
    "newton-stalled": ("_project_to_intersection", "1104"),
    "interpolation-singular": ("_interpolate_spline", "1248"),
    "spline-not-reached": ("_interpolating_curve_impl", "1424"),
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def pct2(count: int, total: int) -> str:
    value = (Decimal(count * 100) / Decimal(total)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return str(value)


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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--edges", type=Path, default=EDGES)
    parser.add_argument("--out", type=Path, default=DATA / "dyn-164-dyn128-recount-checks.csv")
    args = parser.parse_args()

    audit = Audit()

    _header, parts = read_csv(args.parts)
    _header, edges = read_csv(args.edges)

    audit.add("file_hash", "dyn-128 parts csv sha256 (note)", PARTS_SHA256,
              hashlib.sha256(args.parts.read_bytes()).hexdigest())
    audit.add("file_hash", "dyn-128 edges csv sha256 (note)", EDGES_SHA256,
              hashlib.sha256(args.edges.read_bytes()).hexdigest())

    audit.add("population", "part rows", 134, len(parts))
    part_ids = [r["sha256"] for r in parts]
    audit.add("population", "unique part sha256", 134, len(set(part_ids)))
    audit.add("population", "parts sorted by sha256", True, parts == sorted(parts, key=lambda r: r["sha256"]))
    audit.add("population", "edge rows", 1248, len(edges))
    edge_part_ids = {r["sha256"] for r in edges}
    audit.add("population", "unique parts in edges", 132, len(edge_part_ids))
    audit.add("population", "edge sha256 subset of parts", True, edge_part_ids <= set(part_ids))
    edge_keys = [(r["sha256"], r["edge_index"]) for r in edges]
    audit.add("population", "duplicate (sha256, edge_index) keys", 0, len(edge_keys) - len(set(edge_keys)))
    audit.add("population", "status refused parts", 134, sum(1 for r in parts if r["status"] == "refused"))
    audit.add("population", "faithful_refusal edge-spline-exceeded", 134,
              sum(1 for r in parts if r["faithful_refusal"] == "edge-spline-exceeded"))
    audit.add("population", "swallow corner-refit-exceeded parts", 132,
              sum(1 for r in parts if r["swallow_export_refusal"] == "corner-refit-exceeded"))
    audit.add("population", "swallow edge-spline-exceeded parts", 2,
              sum(1 for r in parts if r["swallow_export_refusal"] == "edge-spline-exceeded"))
    audit.add("population", "parts with empty run_error", 134, sum(1 for r in parts if not r["run_error"]))
    audit.add("population", "refusal edge-spline-exceeded edges", 1248,
              sum(1 for r in edges if r["refusal"] == "edge-spline-exceeded"))

    pre_edge = [r for r in parts if r["pre_edge_failure"]]
    audit.add("pre_edge", "pre-edge failure parts", 2, len(pre_edge))
    audit.add("pre_edge", "pre-edge parts with no edge rows", 2,
              sum(1 for r in pre_edge if r["sha256"] not in edge_part_ids))
    audit.add("pre_edge", "pre-edge parts with n_failed_edges == 0", 2,
              sum(1 for r in pre_edge if int(r["n_failed_edges"] or 0) == 0))
    audit.add("pre_edge", "pre-edge records at _project_to_intersection:1104 newton-stalled", 2,
              sum(1 for r in pre_edge if r["pre_edge_failure"].startswith("_project_to_intersection:1104:newton-stalled:")))
    audit.add("population", "parts with at least one failing edge", 132,
              sum(1 for r in parts if r["sha256"] in edge_part_ids))
    audit.add("population", "sum of part n_failed_edges", 1248,
              sum(int(r["n_failed_edges"] or 0) for r in parts))

    cause_counts = Counter(r["failure_class"] for r in edges)
    expected_causes = {
        "refinement-not-converged": (887, "71.07"),
        "newton-stalled": (307, "24.60"),
        "interpolation-singular": (39, "3.13"),
        "spline-not-reached": (15, "1.20"),
    }
    for cause in CAUSES:
        exp_count, exp_pct = expected_causes[cause]
        audit.add("cause_count", cause + " edges", exp_count, cause_counts.get(cause, 0))
        audit.add("cause_count", cause + " share pct", exp_pct,
                  pct2(cause_counts.get(cause, 0), len(edges)) if edges else "0.00")
    audit.add("cause_count", "cause counts sum == edge rows", 1248, sum(cause_counts.values()))
    audit.add("cause_count", "distinct failure classes", 4, len(cause_counts))

    for cause in CAUSES:
        rows = [r for r in edges if r["failure_class"] == cause]
        fn, line = RAISE_SITES[cause]
        audit.add("raise_site", cause + " raise function:line", fn + ":" + line,
                  ",".join(sorted({r["raise_function"] + ":" + r["raise_line"] for r in rows})))
        audit.add("raise_site", cause + " edges at raise site", len(rows),
                  sum(1 for r in rows if (r["raise_function"], r["raise_line"]) == (fn, line)))

    by_part: dict[str, set[str]] = defaultdict(set)
    for r in edges:
        by_part[r["sha256"]].add(r["failure_class"])
    touched_expected = {
        "refinement-not-converged": (107, 56),
        "newton-stalled": (73, 19),
        "interpolation-singular": (8, 1),
        "spline-not-reached": (5, 1),
    }
    for cause in CAUSES:
        exp_touched, exp_only = touched_expected[cause]
        audit.add("cause_parts", cause + " parts touched", exp_touched,
                  sum(1 for classes in by_part.values() if cause in classes))
        audit.add("cause_parts", cause + " parts where only class", exp_only,
                  sum(1 for classes in by_part.values() if classes == {cause}))
    audit.add("cause_parts", "parts spanning more than one class", 55,
              sum(1 for classes in by_part.values() if len(classes) > 1))

    failed_per_part = [int(r["n_failed_edges"] or 0) for r in parts]
    audit.add("cohort_shape", "failing edges per part min", 0, min(failed_per_part) if failed_per_part else 0)
    audit.add("cohort_shape", "failing edges per part median", 5,
              int(statistics.median(failed_per_part)) if failed_per_part else 0)
    audit.add("cohort_shape", "failing edges per part mean (2dp)", "9.31",
              "%.2f" % (sum(failed_per_part) / len(failed_per_part)) if failed_per_part else "0.00")
    audit.add("cohort_shape", "failing edges per part max", 98, max(failed_per_part) if failed_per_part else 0)
    audit.add("cohort_shape", "parts with a single failing edge", 9,
              sum(1 for n in failed_per_part if n == 1))
    cps = [int(r["max_control_points"] or 0) for r in edges]
    audit.add("cohort_shape", "failing-edge control points min", 0, min(cps) if cps else 0)
    audit.add("cohort_shape", "failing-edge control points median", 57,
              int(statistics.median(cps)) if cps else 0)
    audit.add("cohort_shape", "failing-edge control points max", 390, max(cps) if cps else 0)

    pair_counts = Counter(r["entity_pair"] for r in edges)
    expected_pairs = {
        "CONICAL_SURFACE|CYLINDRICAL_SURFACE": (230, 220),
        "CYLINDRICAL_SURFACE|PLANE": (147, 124),
        "B_SPLINE_SURFACE_WITH_KNOTS|CYLINDRICAL_SURFACE": (145, 100),
        "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE": (113, 111),
        "B_SPLINE_SURFACE_WITH_KNOTS|B_SPLINE_SURFACE_WITH_KNOTS": (104, 69),
        "CYLINDRICAL_SURFACE|TOROIDAL_SURFACE": (79, 33),
        "PLANE|TOROIDAL_SURFACE": (72, 49),
        "B_SPLINE_SURFACE_WITH_KNOTS|PLANE": (68, 0),
        "PLANE|SURFACE_OF_REVOLUTION": (64, 0),
        "CONICAL_SURFACE|CONICAL_SURFACE": (60, 0),
        "SPHERICAL_SURFACE|SPHERICAL_SURFACE": (29, 29),
    }
    for pair, (exp_total, exp_refinement) in expected_pairs.items():
        audit.add("entity_pair", "whole-cohort " + pair, exp_total, pair_counts.get(pair, 0))
        if exp_refinement:
            audit.add("entity_pair", "refinement-not-converged " + pair, exp_refinement,
                      sum(1 for r in edges if r["entity_pair"] == pair
                          and r["failure_class"] == "refinement-not-converged"))
    audit.add("entity_pair", "distinct entity pairs", 23, len(pair_counts))

    per_class_pairs = {
        "newton-stalled": {
            "CYLINDRICAL_SURFACE|TOROIDAL_SURFACE": 46,
            "B_SPLINE_SURFACE_WITH_KNOTS|CYLINDRICAL_SURFACE": 42,
            "B_SPLINE_SURFACE_WITH_KNOTS|PLANE": 35,
            "PLANE|SURFACE_OF_REVOLUTION": 34,
            "B_SPLINE_SURFACE_WITH_KNOTS|B_SPLINE_SURFACE_WITH_KNOTS": 32,
            "PLANE|TOROIDAL_SURFACE": 23,
        },
        "interpolation-singular": {
            "CONICAL_SURFACE|CONICAL_SURFACE": 30,
            "B_SPLINE_SURFACE_WITH_KNOTS|PLANE": 5,
            "B_SPLINE_SURFACE_WITH_KNOTS|B_SPLINE_SURFACE_WITH_KNOTS": 3,
            "CYLINDRICAL_SURFACE|PLANE": 1,
        },
        "spline-not-reached": {
            "PLANE|SURFACE_OF_REVOLUTION": 9,
            "B_SPLINE_SURFACE_WITH_KNOTS|CYLINDRICAL_SURFACE": 3,
            "CONICAL_SURFACE|SURFACE_OF_REVOLUTION": 2,
            "B_SPLINE_SURFACE_WITH_KNOTS|TOROIDAL_SURFACE": 1,
        },
    }
    for cause, pairs in per_class_pairs.items():
        for pair, exp in pairs.items():
            audit.add("entity_pair", cause + " " + pair, exp,
                      sum(1 for r in edges if r["entity_pair"] == pair and r["failure_class"] == cause))

    branch_counts = Counter(r["analytic_branch"] for r in edges)
    for branch, exp in {
        "none": 537,
        "cone:none": 305,
        "periodic:none": 237,
        "conic:ELLIPSE": 84,
        "conic:LINE": 63,
        "cone:none;periodic:none": 22,
    }.items():
        audit.add("analytic_branch", branch, exp, branch_counts.get(branch, 0))

    attempt_counts = Counter(r["spline_attempts"] for r in edges)
    audit.add("attempts", "edges with two spline attempts", 988, attempt_counts.get("2", 0))
    audit.add("attempts", "edges with one spline attempt", 260, attempt_counts.get("1", 0))
    one_attempt = [r for r in edges if r["spline_attempts"] == "1"]
    audit.add("attempts", "one-attempt CYLINDRICAL_SURFACE|PLANE", 147,
              sum(1 for r in one_attempt if r["entity_pair"] == "CYLINDRICAL_SURFACE|PLANE"))
    audit.add("attempts", "one-attempt CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE", 113,
              sum(1 for r in one_attempt if r["entity_pair"] == "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE"))
    for cause, exp in {"refinement-not-converged": 235, "newton-stalled": 24,
                       "interpolation-singular": 1, "spline-not-reached": 0}.items():
        audit.add("attempts", "one-attempt " + cause, exp,
                  sum(1 for r in one_attempt if r["failure_class"] == cause))

    def sought(row: dict[str, str]) -> float:
        return float(row["tolerance_sought_mm"]) if row["tolerance_sought_mm"] else -1.0

    audit.add("tolerance", "edges sought tolerance 1e-3", 988,
              sum(1 for r in edges if sought(r) == 0.001))
    audit.add("tolerance", "edges sought tolerance exactly 5e-5", 227,
              sum(1 for r in edges if sought(r) == 0.00005))
    floor_rows = [r for r in edges if sought(r) not in (0.001, 0.00005, -1.0)]
    audit.add("tolerance", "edges sought measured endpoint floor (other)", 33, len(floor_rows))
    audit.add("tolerance", "endpoint-floor sought range (1dp exp)", "5.4e-05 to 5.1e-04",
              ("%.1e to %.1e" % (min(sought(r) for r in floor_rows), max(sought(r) for r in floor_rows)))
              if floor_rows else "none")
    audit.add("projection", "edges with at least one failed inner projection", 385,
              sum(1 for r in edges if int(r["projection_failures"] or 0) >= 1))

    edges_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in edges:
        edges_by_part[r["sha256"]].append(r)

    def all_parts_match(check) -> bool:
        return all(check(r, edges_by_part.get(r["sha256"], [])) for r in parts)

    audit.add("cross_consistency", "part n_failed_edges == edge rows per part (all parts)", True,
              all_parts_match(lambda r, es: int(r["n_failed_edges"] or 0) == len(es)))

    def first_fail_match(r: dict[str, str], es: list[dict[str, str]]) -> bool:
        if not es:
            # Pre-edge parts record class/pair from pre_edge_failure, no edge index.
            return r["first_fail_edge_index"] == ""
        first = min(es, key=lambda e: int(e["edge_index"] or 0))
        return (r["first_fail_edge_index"] == first["edge_index"]
                and r["first_fail_entity_pair"] == first["entity_pair"]
                and r["first_fail_class"] == first["failure_class"])

    audit.add("cross_consistency", "part first-fail fields == min edge_index row (all parts)", True,
              all_parts_match(first_fail_match))
    audit.add("cross_consistency", "part max_control_points == max edge value (parts with edges)", True,
              all_parts_match(lambda r, es: not es or int(r["max_control_points"] or 0) == max(int(e["max_control_points"] or 0) for e in es)))
    audit.add("cross_consistency", "part max_spline_iterations == max edge value (parts with edges)", True,
              all_parts_match(lambda r, es: not es or int(r["max_spline_iterations"] or 0) == max(int(e["spline_iterations"] or 0) for e in es)))
    audit.add("cross_consistency", "part max_projection_calls == max edge value (parts with edges)", True,
              all_parts_match(lambda r, es: not es or int(r["max_projection_calls"] or 0) == max(int(e["projection_calls"] or 0) for e in es)))
    audit.add("cross_consistency", "part min_tolerance_mm == min sought (parts with edges)", True,
              all_parts_match(lambda r, es: not es or (r["min_tolerance_mm"] != "" and abs(float(r["min_tolerance_mm"]) - min(sought(e) for e in es)) < 1e-15)))
    audit.add("cross_consistency", "part max_tolerance_mm == max sought (parts with edges)", True,
              all_parts_match(lambda r, es: not es or (r["max_tolerance_mm"] != "" and abs(float(r["max_tolerance_mm"]) - max(sought(e) for e in es)) < 1e-15)))

    def max_worst_match(r: dict[str, str], es: list[dict[str, str]]) -> bool:
        vals = [float(e["worst_mm"]) for e in es if e["worst_mm"]]
        if not vals:
            return r["max_worst_mm"] == ""
        return r["max_worst_mm"] != "" and abs(float(r["max_worst_mm"]) - max(vals)) <= 1e-9 * max(1.0, max(vals))

    audit.add("cross_consistency", "part max_worst_mm == max edge worst_mm (all parts)", True,
              all_parts_match(max_worst_match))
    audit.add("cross_consistency", "part n_edges == analytic + spline (all parts)", True,
              all_parts_match(lambda r, es: int(r["n_edges"] or 0) == int(r["n_analytic_edges"] or 0) + int(r["n_spline_edges"] or 0)))

    # Secondary prose figure in the dyn-128 note (spline-not-reached branch):
    # recorded here as an exact integer range so a mismatch stays visible.
    snr_cps = [int(r["max_control_points"] or 0) for r in edges if r["failure_class"] == "spline-not-reached"]
    audit.add("note_prose_range", "spline-not-reached control points range (note: 361-390)",
              "361-390", ("%d-%d" % (min(snr_cps), max(snr_cps))) if snr_cps else "none")
    snr_worst = [float(r["worst_mm"]) for r in edges
                 if r["failure_class"] == "spline-not-reached" and r["worst_mm"]]
    audit.add("note_prose_range", "spline-not-reached worst_mm range (note: 898 to 6808)",
              "898-6808", ("%d-%d" % (min(snr_worst), max(snr_worst))) if snr_worst else "none")

    audit.write(args.out)

    print("dyn-128 recount audit: %d parts, %d edges, %d checks, %d mismatches"
          % (len(parts), len(edges), len(audit.checks), len(audit.failures)))
    print("output: %s" % args.out)
    if audit.failures:
        print("MISMATCHES:")
        for c in audit.failures:
            print("  %s %s: %s expected=%s observed=%s" % (c["check_id"], c["category"], c["description"], c["expected"], c["observed"]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
