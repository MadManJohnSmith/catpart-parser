#!/usr/bin/env python3
"""dyn-173: diagnosis of the dyn-128 phase-2 residual (no src/ changes)."""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

PHASE2_COHORT = DATA / "dyn-128-phase2-cohort.csv"
PHASE1_EDGES = DATA / "dyn-128-edge-spline-edges.csv"
DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
DYN134_FAR_PARTS = DATA / "dyn-134-far-parts.csv"
DYN134_FAR_GROUPS = DATA / "dyn-134-far-groups.csv"

PARTS_NAME = "dyn-173-dyn128-residual-parts.csv"
EDGES_NAME = "dyn-173-dyn128-residual-edges.csv"
CAUSES_NAME = "dyn-173-dyn128-residual-causes.csv"
CLASSES_NAME = "dyn-173-dyn128-residual-classes.csv"
SUMMARY_NAME = "dyn-173-dyn128-residual-summary.csv"

RESIDUAL_REFUSAL = "edge-spline-exceeded"
CAUSE_PRIORITY = {"branch-bridge": 0, "acondicionamiento": 1, "busqueda": 2, "otro": 3}

CAUSE_DESCRIPTIONS = {
    "branch-bridge": "refinement-not-converged edges whose endpoints sit on distinct connected components of the fitted pair intersection (phase-2 note sec.4); not fixable by search",
    "acondicionamiento": "tight-only CYLINDRICAL|PLANE / CYLINDRICAL|CYLINDRICAL pairs and rejected conic (ELLIPSE/LINE) candidates: surface-fit conditioning, near-tangent; D4 analytic lever",
    "busqueda": "newton-stalled, spline-not-reached and interpolation-singular edges: projection/interpolation search failures; D1/D2b/D3 levers",
    "otro": "unclassified residual cause",
}

CYL_TIGHT_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, header: Sequence[str], rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _int_or_zero(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def proximate_cause(edge: dict[str, str]) -> str:
    failure_class = edge["failure_class"]
    if failure_class in ("newton-stalled", "spline-not-reached", "interpolation-singular"):
        return "busqueda"
    if failure_class == "refinement-not-converged":
        pair = edge["entity_pair"]
        attempts = edge["spline_attempts"]
        branch = edge["analytic_branch"]
        if attempts == "1" and pair in CYL_TIGHT_PAIRS:
            return "acondicionamiento"
        if branch in ("conic:ELLIPSE", "conic:LINE"):
            return "acondicionamiento"
        return "branch-bridge"
    if failure_class == "refinement-stagnated":
        return "branch-bridge"
    return "otro"


def _residual_parts() -> list[dict[str, str]]:
    cohort = _read_csv(PHASE2_COHORT)
    return sorted(
        (
            row
            for row in cohort
            if row["after_status"] == "emitter_refused"
            and row["after_refusal"] == RESIDUAL_REFUSAL
        ),
        key=lambda row: row["sha256"],
    )


def _dyn125_index() -> dict[str, dict[str, str]]:
    return {row["sha256"]: row for row in _read_csv(DYN125_PARTS)}


def _phase1_edges_for(shas: set[str]) -> list[dict[str, str]]:
    edges = _read_csv(PHASE1_EDGES)
    return [dict(row) for row in edges if row["sha256"] in shas]


def _far_part_set() -> set[str]:
    if not DYN134_FAR_PARTS.exists():
        return set()
    return {row["part_id"] for row in _read_csv(DYN134_FAR_PARTS)}


def _far_group_count() -> tuple[int, int]:
    if not DYN134_FAR_GROUPS.exists():
        return 0, 0
    groups = _read_csv(DYN134_FAR_GROUPS)
    return len(groups), len({row["part_id"] for row in groups})


def build() -> None:
    residual = _residual_parts()
    residual_shas = {row["sha256"] for row in residual}
    dyn125 = _dyn125_index()
    far_parts = _far_part_set()
    phase1_edges = _phase1_edges_for(residual_shas)
    for edge in phase1_edges:
        edge["proximate_cause"] = proximate_cause(edge)

    phase1_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for edge in phase1_edges:
        phase1_by_part[edge["sha256"]].append(edge)

    part_rows: list[dict[str, str]] = []
    for cohort_row in residual:
        sha = cohort_row["sha256"]
        old = dyn125.get(sha, {})
        edges = phase1_by_part.get(sha, [])
        cause_counts = Counter(e["proximate_cause"] for e in edges)
        phase1_classes = sorted({e["failure_class"] for e in edges})
        if cause_counts:
            max_count = max(cause_counts.values())
            candidates = [c for c, n in cause_counts.items() if n == max_count]
            primary = min(candidates, key=lambda c: CAUSE_PRIORITY.get(c, 9))
        else:
            primary = ""
        part_rows.append(
            {
                "sha256": sha,
                "local_path": cohort_row.get("local_path", old.get("local_path", "")),
                "census_band": old.get("census_band", ""),
                "after_refusal": cohort_row["after_refusal"],
                "after_fail_classes": cohort_row.get("after_fail_classes", ""),
                "phase1_fail_edges": str(len(edges)),
                "phase1_fail_classes": ";".join(phase1_classes),
                "cause_branch_bridge_edges": str(cause_counts.get("branch-bridge", 0)),
                "cause_acondicionamiento_edges": str(cause_counts.get("acondicionamiento", 0)),
                "cause_busqueda_edges": str(cause_counts.get("busqueda", 0)),
                "cause_otro_edges": str(cause_counts.get("otro", 0)),
                "primary_cause": primary,
                "n_decoded": old.get("n_decoded", ""),
                "n_fitted": old.get("n_fitted", ""),
                "n_faces": old.get("n_faces", ""),
                "phase2_before_fail_edges": cohort_row.get("before_fail_edges", ""),
                "phase2_after_fail_edges": cohort_row.get("after_fail_edges", ""),
                "overlap_dyn134_far_part": "1" if sha in far_parts else "0",
            }
        )

    part_header = [
        "sha256", "local_path", "census_band", "after_refusal", "after_fail_classes",
        "phase1_fail_edges", "phase1_fail_classes",
        "cause_branch_bridge_edges", "cause_acondicionamiento_edges",
        "cause_busqueda_edges", "cause_otro_edges", "primary_cause",
        "n_decoded", "n_fitted", "n_faces",
        "phase2_before_fail_edges", "phase2_after_fail_edges",
        "overlap_dyn134_far_part",
    ]
    _write_csv(DATA / PARTS_NAME, part_header, part_rows)

    with PHASE1_EDGES.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        raw_header = next(reader)
    edge_header = list(raw_header) + ["proximate_cause"]
    edge_rows: list[dict[str, str]] = []
    for edge in sorted(phase1_edges, key=lambda e: (e["sha256"], int(e["edge_index"]))):
        row = {col: edge.get(col, "") for col in raw_header}
        row["proximate_cause"] = edge["proximate_cause"]
        edge_rows.append(row)
    _write_csv(DATA / EDGES_NAME, edge_header, edge_rows)

    cause_edge_counts = Counter(e["proximate_cause"] for e in phase1_edges)
    cause_part_sets: dict[str, set[str]] = defaultdict(set)
    for edge in phase1_edges:
        cause_part_sets[edge["proximate_cause"]].add(edge["sha256"])
    primary_counts = Counter(row["primary_cause"] for row in part_rows if row["primary_cause"])

    cause_rows: list[dict[str, str]] = []
    for cause in list(("branch-bridge", "acondicionamiento", "busqueda")) + (
        ["otro"] if cause_edge_counts.get("otro", 0) else []
    ):
        cause_rows.append(
            {
                "proximate_cause": cause,
                "edges": str(cause_edge_counts.get(cause, 0)),
                "parts_with_cause": str(len(cause_part_sets.get(cause, set()))),
                "parts_primary": str(primary_counts.get(cause, 0)),
                "description": CAUSE_DESCRIPTIONS.get(cause, ""),
            }
        )
    _write_csv(
        DATA / CAUSES_NAME,
        ["proximate_cause", "edges", "parts_with_cause", "parts_primary", "description"],
        cause_rows,
    )

    class_counts = Counter(e["failure_class"] for e in phase1_edges)
    class_parts: dict[str, set[str]] = defaultdict(set)
    for edge in phase1_edges:
        class_parts[edge["failure_class"]].add(edge["sha256"])
    class_cause_map = {
        "newton-stalled": "busqueda",
        "spline-not-reached": "busqueda",
        "interpolation-singular": "busqueda",
        "refinement-not-converged": "branch-bridge | acondicionamiento (split by tight pairs / conic branch)",
        "refinement-stagnated": "branch-bridge",
    }
    class_rows: list[dict[str, str]] = []
    for failure_class in sorted(class_counts):
        class_rows.append(
            {
                "failure_class": failure_class,
                "edges": str(class_counts[failure_class]),
                "parts": str(len(class_parts[failure_class])),
                "cause_mapping": class_cause_map.get(failure_class, "otro"),
            }
        )
    _write_csv(
        DATA / CLASSES_NAME,
        ["failure_class", "edges", "parts", "cause_mapping"],
        class_rows,
    )

    far_groups, far_parts_n = _far_group_count()
    after_class_parts: Counter[str] = Counter()
    for cohort_row in residual:
        for cls in cohort_row.get("after_fail_classes", "").split(";"):
            if cls:
                after_class_parts[cls] += 1
    band_counts = Counter(dyn125.get(row["sha256"], {}).get("census_band", "") for row in residual)
    validation_rows = [r for r in _read_csv(PHASE2_COHORT) if r["after_status"] == "validation_failed"]
    vf_rule1 = sum(1 for r in validation_rows if r["after_refusal"].startswith("rule1:"))
    vf_rule2 = sum(1 for r in validation_rows if r["after_refusal"].startswith("rule2:"))
    vf_rule3 = sum(1 for r in validation_rows if r["after_refusal"].startswith("rule3:"))
    vf_worker = sum(1 for r in validation_rows if r["after_refusal"].startswith("worker:"))

    multi = 0
    for part in part_rows:
        present = sum(
            1
            for col in ("cause_branch_bridge_edges", "cause_acondicionamiento_edges", "cause_busqueda_edges")
            if _int_or_zero(part.get(col)) > 0
        )
        if present > 1:
            multi += 1

    summary_cells: list[tuple[str, str]] = [
        ("residual_edge_spline_parts", str(len(residual))),
        ("residual_corner_refit_parts", "1"),
        ("residual_validation_failed_parts", str(len(validation_rows))),
        ("residual_validation_failed_rule1", str(vf_rule1)),
        ("residual_validation_failed_rule2", str(vf_rule2)),
        ("residual_validation_failed_rule3", str(vf_rule3)),
        ("residual_validation_failed_worker", str(vf_worker)),
        ("phase1_edges_residual_parts", str(len(phase1_edges))),
        ("phase2_before_fail_edges_residual_parts", str(sum(_int_or_zero(r.get("before_fail_edges")) for r in residual))),
        ("phase2_after_fail_edges_residual_parts", str(sum(_int_or_zero(r.get("after_fail_edges")) for r in residual))),
        ("cause_branch_bridge_edges", str(cause_edge_counts.get("branch-bridge", 0))),
        ("cause_acondicionamiento_edges", str(cause_edge_counts.get("acondicionamiento", 0))),
        ("cause_busqueda_edges", str(cause_edge_counts.get("busqueda", 0))),
        ("cause_otro_edges", str(cause_edge_counts.get("otro", 0))),
        ("parts_primary_branch_bridge", str(primary_counts.get("branch-bridge", 0))),
        ("parts_primary_acondicionamiento", str(primary_counts.get("acondicionamiento", 0))),
        ("parts_primary_busqueda", str(primary_counts.get("busqueda", 0))),
        ("parts_with_branch_bridge", str(len(cause_part_sets.get("branch-bridge", set())))),
        ("parts_with_acondicionamiento", str(len(cause_part_sets.get("acondicionamiento", set())))),
        ("parts_with_busqueda", str(len(cause_part_sets.get("busqueda", set())))),
        ("parts_with_multiple_causes", str(multi)),
        ("overlap_residual_dyn134_far_parts", str(sum(1 for row in part_rows if row["overlap_dyn134_far_part"] == "1"))),
        ("dyn134_far_population_groups", str(far_groups)),
        ("dyn134_far_population_parts", str(far_parts_n)),
        ("census_band_unfit_other", str(band_counts.get("unfit_other", 0))),
        ("census_band_unfit_with_bspline_bytes", str(band_counts.get("unfit_with_bspline_bytes", 0))),
        ("census_band_planar_cyl", str(band_counts.get("planar_cyl", 0))),
        ("census_band_no_closed_shell", str(band_counts.get("no_closed_shell", 0))),
        ("after_class_refinement_not_converged_parts", str(after_class_parts.get("refinement-not-converged", 0))),
        ("after_class_newton_stalled_parts", str(after_class_parts.get("newton-stalled", 0))),
        ("after_class_interpolation_singular_parts", str(after_class_parts.get("interpolation-singular", 0))),
        ("after_class_spline_not_reached_parts", str(after_class_parts.get("spline-not-reached", 0))),
        ("after_class_refinement_stagnated_parts", str(after_class_parts.get("refinement-stagnated", 0))),
    ]
    _write_csv(
        DATA / SUMMARY_NAME,
        ["metric", "value"],
        [{"metric": m, "value": v} for m, v in summary_cells],
    )


def check() -> list[str]:
    problems: list[str] = []
    try:
        parts = _read_csv(DATA / PARTS_NAME)
        edges = _read_csv(DATA / EDGES_NAME)
        causes = _read_csv(DATA / CAUSES_NAME)
        classes = _read_csv(DATA / CLASSES_NAME)
        summary = {row["metric"]: row["value"] for row in _read_csv(DATA / SUMMARY_NAME)}
    except FileNotFoundError as exc:
        return [f"missing CSV: {exc}"]

    residual = _residual_parts()
    residual_shas = {r["sha256"] for r in residual}

    if len(parts) != len(residual):
        problems.append(f"parts rows {len(parts)} != {len(residual)}")
    if [r["sha256"] for r in parts] != sorted(r["sha256"] for r in parts):
        problems.append("parts rows not sorted by sha256")
    if len({r["sha256"] for r in parts}) != len(parts):
        problems.append("parts rows not unique")
    if {r["sha256"] for r in parts} != residual_shas:
        problems.append("parts sha set != residual cohort sha set")

    phase1_edges = _phase1_edges_for(residual_shas)
    expected_edge_count = len(phase1_edges)
    if len(edges) != expected_edge_count:
        problems.append(f"edges rows {len(edges)} != {expected_edge_count}")
    edge_keys = [(r["sha256"], int(r["edge_index"])) for r in edges]
    if edge_keys != sorted(edge_keys):
        problems.append("edges rows not sorted by (sha256, edge_index)")
    for row in edges:
        if row.get("proximate_cause") not in ("branch-bridge", "acondicionamiento", "busqueda", "otro"):
            problems.append(f"invalid proximate_cause on {row['sha256']} edge {row['edge_index']}")
            break

    cause_by_part: dict[str, Counter[str]] = defaultdict(Counter)
    for row in edges:
        cause_by_part[row["sha256"]][row["proximate_cause"]] += 1
    for part in parts:
        sha = part["sha256"]
        cc = cause_by_part.get(sha, Counter())
        checks = {
            "cause_branch_bridge_edges": str(cc.get("branch-bridge", 0)),
            "cause_acondicionamiento_edges": str(cc.get("acondicionamiento", 0)),
            "cause_busqueda_edges": str(cc.get("busqueda", 0)),
            "cause_otro_edges": str(cc.get("otro", 0)),
        }
        for col, val in checks.items():
            if part.get(col) != val:
                problems.append(f"{sha}: {col} {part.get(col)!r} != recomputed {val!r}")
                break
        if cc:
            max_count = max(cc.values())
            candidates = [c for c, n in cc.items() if n == max_count]
            primary = min(candidates, key=lambda c: CAUSE_PRIORITY.get(c, 9))
        else:
            primary = ""
        if part["primary_cause"] != primary:
            problems.append(f"{sha}: primary_cause {part['primary_cause']!r} != recomputed {primary!r}")

    expected_causes = ["branch-bridge", "acondicionamiento", "busqueda"]
    if [r["proximate_cause"] for r in causes] != expected_causes:
        problems.append(f"causes order/content mismatch: {[r['proximate_cause'] for r in causes]}")
    cause_edge_counts = Counter(row["proximate_cause"] for row in edges)
    cause_part_sets: dict[str, set[str]] = defaultdict(set)
    for row in edges:
        cause_part_sets[row["proximate_cause"]].add(row["sha256"])
    primary_counts = Counter(row["primary_cause"] for row in parts if row["primary_cause"])
    for crow in causes:
        c = crow["proximate_cause"]
        if crow["edges"] != str(cause_edge_counts.get(c, 0)):
            problems.append(f"causes {c}: edges mismatch")
        if crow["parts_with_cause"] != str(len(cause_part_sets.get(c, set()))):
            problems.append(f"causes {c}: parts_with_cause mismatch")
        if crow["parts_primary"] != str(primary_counts.get(c, 0)):
            problems.append(f"causes {c}: parts_primary mismatch")

    input_class_counts = Counter(e["failure_class"] for e in phase1_edges)
    if len(classes) != len(input_class_counts):
        problems.append(f"classes rows {len(classes)} != {len(input_class_counts)}")
    for crow in classes:
        fc = crow["failure_class"]
        if crow["edges"] != str(input_class_counts.get(fc, 0)):
            problems.append(f"classes {fc}: edges mismatch")

    far_groups, far_parts_n = _far_group_count()
    far_part_set = _far_part_set()
    for part in parts:
        exp = "1" if part["sha256"] in far_part_set else "0"
        if part["overlap_dyn134_far_part"] != exp:
            problems.append(f"{part['sha256']}: overlap_dyn134_far_part mismatch")
            break

    after_class_parts: Counter[str] = Counter()
    for cohort_row in residual:
        for cls in cohort_row.get("after_fail_classes", "").split(";"):
            if cls:
                after_class_parts[cls] += 1
    dyn125 = _dyn125_index()
    band_counts = Counter(dyn125.get(r["sha256"], {}).get("census_band", "") for r in residual)
    validation_rows = [r for r in _read_csv(PHASE2_COHORT) if r["after_status"] == "validation_failed"]
    vf_rule1 = sum(1 for r in validation_rows if r["after_refusal"].startswith("rule1:"))
    vf_rule2 = sum(1 for r in validation_rows if r["after_refusal"].startswith("rule2:"))
    vf_rule3 = sum(1 for r in validation_rows if r["after_refusal"].startswith("rule3:"))
    vf_worker = sum(1 for r in validation_rows if r["after_refusal"].startswith("worker:"))

    multi = 0
    for part in parts:
        present = sum(
            1
            for col in ("cause_branch_bridge_edges", "cause_acondicionamiento_edges", "cause_busqueda_edges")
            if _int_or_zero(part.get(col)) > 0
        )
        if present > 1:
            multi += 1

    expected = {
        "residual_edge_spline_parts": str(len(residual)),
        "residual_corner_refit_parts": "1",
        "residual_validation_failed_parts": str(len(validation_rows)),
        "residual_validation_failed_rule1": str(vf_rule1),
        "residual_validation_failed_rule2": str(vf_rule2),
        "residual_validation_failed_rule3": str(vf_rule3),
        "residual_validation_failed_worker": str(vf_worker),
        "phase1_edges_residual_parts": str(len(phase1_edges)),
        "phase2_before_fail_edges_residual_parts": str(sum(_int_or_zero(r.get("before_fail_edges")) for r in residual)),
        "phase2_after_fail_edges_residual_parts": str(sum(_int_or_zero(r.get("after_fail_edges")) for r in residual)),
        "cause_branch_bridge_edges": str(cause_edge_counts.get("branch-bridge", 0)),
        "cause_acondicionamiento_edges": str(cause_edge_counts.get("acondicionamiento", 0)),
        "cause_busqueda_edges": str(cause_edge_counts.get("busqueda", 0)),
        "cause_otro_edges": str(cause_edge_counts.get("otro", 0)),
        "parts_primary_branch_bridge": str(primary_counts.get("branch-bridge", 0)),
        "parts_primary_acondicionamiento": str(primary_counts.get("acondicionamiento", 0)),
        "parts_primary_busqueda": str(primary_counts.get("busqueda", 0)),
        "parts_with_branch_bridge": str(len(cause_part_sets.get("branch-bridge", set()))),
        "parts_with_acondicionamiento": str(len(cause_part_sets.get("acondicionamiento", set()))),
        "parts_with_busqueda": str(len(cause_part_sets.get("busqueda", set()))),
        "parts_with_multiple_causes": str(multi),
        "overlap_residual_dyn134_far_parts": str(sum(1 for row in parts if row["overlap_dyn134_far_part"] == "1")),
        "dyn134_far_population_groups": str(far_groups),
        "dyn134_far_population_parts": str(far_parts_n),
        "census_band_unfit_other": str(band_counts.get("unfit_other", 0)),
        "census_band_unfit_with_bspline_bytes": str(band_counts.get("unfit_with_bspline_bytes", 0)),
        "census_band_planar_cyl": str(band_counts.get("planar_cyl", 0)),
        "census_band_no_closed_shell": str(band_counts.get("no_closed_shell", 0)),
        "after_class_refinement_not_converged_parts": str(after_class_parts.get("refinement-not-converged", 0)),
        "after_class_newton_stalled_parts": str(after_class_parts.get("newton-stalled", 0)),
        "after_class_interpolation_singular_parts": str(after_class_parts.get("interpolation-singular", 0)),
        "after_class_spline_not_reached_parts": str(after_class_parts.get("spline-not-reached", 0)),
        "after_class_refinement_stagnated_parts": str(after_class_parts.get("refinement-stagnated", 0)),
    }
    for metric, value in expected.items():
        if summary.get(metric) != value:
            problems.append(f"summary {metric}={summary.get(metric)!r} != recomputed {value!r}")

    return problems


def _selftest() -> int:
    edge_branch = {"failure_class": "refinement-not-converged", "entity_pair": "B_SPLINE_SURFACE_WITH_KNOTS|B_SPLINE_SURFACE_WITH_KNOTS", "spline_attempts": "2", "analytic_branch": "none"}
    edge_cond = {"failure_class": "refinement-not-converged", "entity_pair": "CYLINDRICAL_SURFACE|PLANE", "spline_attempts": "1", "analytic_branch": "none"}
    edge_conic = {"failure_class": "refinement-not-converged", "entity_pair": "CYLINDRICAL_SURFACE|PLANE", "spline_attempts": "2", "analytic_branch": "conic:ELLIPSE"}
    edge_search = {"failure_class": "newton-stalled", "entity_pair": "x", "spline_attempts": "1", "analytic_branch": "none"}
    assert proximate_cause(edge_branch) == "branch-bridge"
    assert proximate_cause(edge_cond) == "acondicionamiento"
    assert proximate_cause(edge_conic) == "acondicionamiento"
    assert proximate_cause(edge_search) == "busqueda"
    assert proximate_cause({"failure_class": "refinement-stagnated", "entity_pair": "x", "spline_attempts": "1", "analytic_branch": "none"}) == "branch-bridge"
    print("selftest ok: proximate cause classification")
    return 0


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="write the committed CSV family")
    parser.add_argument("--check", action="store_true", help="check the committed family")
    parser.add_argument("--selftest", action="store_true", help="pure in-memory selftest")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.build:
        build()
    if args.check:
        problems = check()
        if problems:
            for problem in problems:
                print(f"dyn-173 residual CSV check: {problem}", file=sys.stderr)
            return 1
        print("dyn-173 residual CSV check: ok")
    if not args.build and not args.check and not args.selftest:
        _parse_args(["--help"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
