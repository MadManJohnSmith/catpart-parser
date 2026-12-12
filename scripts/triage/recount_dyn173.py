#!/usr/bin/env python3
"""Independent CSV-only recount of dyn-173's residual edge classification.

Reads dyn-173's source census CSVs from this checkout and, when its output
CSVs are not merged yet, reads those committed artifacts from its origin ref.
Writes only the dyn-207 checks CSV.
"""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-207-dyn173-recount-checks.csv"
NOTE = ROOT / "docs/evidence/2026-12-12-dyn-173-dyn128-residual.md"
DYN173_REF = "origin/fleet/dyn-173-dyn128-residual86"

COHORT = DATA / "dyn-128-phase2-cohort.csv"
EDGES = DATA / "dyn-128-edge-spline-edges.csv"
DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
DYN134_PARTS = DATA / "dyn-134-far-parts.csv"
DYN134_GROUPS = DATA / "dyn-134-far-groups.csv"

SOURCE_OUTPUTS = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda")
PRIORITY = {cause: i for i, cause in enumerate((*CAUSES, "otro"))}
TIGHT_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def read_dyn173(name: str) -> tuple[list[str], list[dict[str, str]]]:
    rel = f"docs/evidence/data/{SOURCE_OUTPUTS[name]}"
    path = DATA / SOURCE_OUTPUTS[name]
    if path.exists():
        return read_csv(path)
    proc = subprocess.run(
        ["git", "show", f"{DYN173_REF}:{rel}"], cwd=ROOT,
        capture_output=True, text=True, check=False,
    )
    if proc.returncode:
        raise SystemExit(f"cannot read {rel} locally or from {DYN173_REF}: {proc.stderr.strip()}")
    reader = csv.DictReader(io.StringIO(proc.stdout))
    return list(reader.fieldnames or []), [dict(row) for row in reader]


def read_dyn173_note() -> str:
    if NOTE.exists():
        return NOTE.read_text(encoding="utf-8")
    rel = "docs/evidence/2026-12-12-dyn-173-dyn128-residual.md"
    proc = subprocess.run(["git", "show", f"{DYN173_REF}:{rel}"], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    if proc.returncode:
        raise SystemExit(f"cannot read {rel} locally or from {DYN173_REF}")
    return proc.stdout


def cause(edge: dict[str, str]) -> str:
    cls = edge["failure_class"]
    if cls in {"newton-stalled", "spline-not-reached", "interpolation-singular"}:
        return "busqueda"
    if cls == "refinement-not-converged":
        if edge["spline_attempts"] == "1" and edge["entity_pair"] in TIGHT_PAIRS:
            return "acondicionamiento"
        if edge["analytic_branch"] in {"conic:ELLIPSE", "conic:LINE"}:
            return "acondicionamiento"
        return "branch-bridge"
    if cls == "refinement-stagnated":
        return "branch-bridge"
    return "otro"


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true", help="write the checks CSV")
    mode.add_argument("--check", action="store_true", help="compare with committed checks CSV")
    args = parser.parse_args()

    _cohort_header, cohort = read_csv(COHORT)
    _edge_header, all_edges = read_csv(EDGES)
    _dyn125_header, dyn125_rows = read_csv(DYN125_PARTS)
    _far_header, far_rows = read_csv(DYN134_PARTS)
    _groups_header, groups = read_csv(DYN134_GROUPS)
    source = {name: read_dyn173(name) for name in SOURCE_OUTPUTS}
    source_edges = source["edges"][1]
    source_parts = source["parts"][1]
    source_causes = source["causes"][1]
    source_classes = source["classes"][1]
    _summary_header, summary_rows = source["summary"]
    summary = {row["metric"]: row["value"] for row in summary_rows}
    note = read_dyn173_note()

    residual = [r for r in cohort if r["after_status"] == "emitter_refused"
                and r["after_refusal"] == "edge-spline-exceeded"]
    residual_ids = {r["sha256"] for r in residual}
    derived_edges = [dict(r, proximate_cause=cause(r)) for r in all_edges
                     if r["sha256"] in residual_ids]
    edge_counts = Counter(r["proximate_cause"] for r in derived_edges)
    class_counts = Counter(r["failure_class"] for r in derived_edges)
    cause_parts: dict[str, set[str]] = defaultdict(set)
    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    per_class_parts: dict[str, set[str]] = defaultdict(set)
    for row in derived_edges:
        cause_parts[row["proximate_cause"]].add(row["sha256"])
        per_part[row["sha256"]][row["proximate_cause"]] += 1
        per_class_parts[row["failure_class"]].add(row["sha256"])
    primary = {}
    for sha in sorted(residual_ids):
        counts = per_part[sha]
        primary[sha] = min((c for c, n in counts.items() if n == max(counts.values())),
                           key=lambda c: PRIORITY[c]) if counts else ""

    checks: list[dict[str, str]] = []

    def add(category: str, description: str, expected: Any, observed: Any) -> None:
        expected, observed = str(expected), str(observed)
        checks.append({"check_id": f"C{len(checks) + 1:03d}", "category": category,
                       "description": description, "expected": expected,
                       "observed": observed,
                       "result": "MATCH" if expected == observed else "MISMATCH"})

    add("population", "unique residual cohort parts", 86, len(residual_ids))
    add("population", "all residual part hashes unique", len(residual), len(residual_ids))
    add("population", "phase-1 source edge rows on residual parts", 1027, len(derived_edges))
    add("phase-2 cross-check", "before failed-edge total on residual parts", 1028,
        sum(int(r["before_fail_edges"]) for r in residual))
    add("phase-2 cross-check", "after failed-edge total on residual parts", 1020,
        sum(int(r["after_fail_edges"]) for r in residual))
    add("population", "unique residual edge keys (sha256, edge_index)", len(derived_edges),
        len({(r["sha256"], r["edge_index"]) for r in derived_edges}))
    add("partition", "cause edge total equals residual phase-1 edges", len(derived_edges), sum(edge_counts.values()))
    add("partition", "unclassified edges", 0, edge_counts.get("otro", 0))
    for c, edges, parts_n, primary_n in [
        ("branch-bridge", 549, 47, 36),
        ("acondicionamiento", 235, 42, 35),
        ("busqueda", 243, 43, 15),
    ]:
        add("cause", f"{c} edges", edges, edge_counts.get(c, 0))
        add("cause", f"{c} parts with cause", parts_n, len(cause_parts[c]))
        add("cause", f"{c} primary parts", primary_n, sum(v == c for v in primary.values()))
        published = next((r for r in source_causes if r["proximate_cause"] == c), {})
        add("published cause", f"dyn-173 {c} row agrees", f"{edges}/{parts_n}/{primary_n}",
            "/".join(published.get(k, "missing") for k in ("edges", "parts_with_cause", "parts_primary")))
    add("partition", "parts with multiple causes", 40,
        sum(sum(n > 0 for c, n in counts.items() if c in CAUSES) > 1 for counts in per_part.values()))
    add("partition", "primary cause labels cover residual cohort", 86, len(primary))

    failure_expectations = {
        "refinement-not-converged": (784, 78), "newton-stalled": (195, 42),
        "interpolation-singular": (35, 6), "spline-not-reached": (13, 4),
    }
    for cls, (n_edges, n_parts) in failure_expectations.items():
        add("failure class", f"{cls} edges", n_edges, class_counts.get(cls, 0))
        add("failure class", f"{cls} parts", n_parts, len(per_class_parts[cls]))
        published = next((r for r in source_classes if r["failure_class"] == cls), {})
        add("published class", f"dyn-173 {cls} row agrees", f"{n_edges}/{n_parts}",
            f"{published.get('edges', 'missing')}/{published.get('parts', 'missing')}")

    dyn125 = {r["sha256"]: r for r in dyn125_rows}
    published_parts = {r["sha256"]: r for r in source_parts}
    add("part join", "dyn-173 published residual part hashes match cohort", True,
        set(published_parts) == residual_ids)
    far_ids = {r["part_id"] for r in far_rows}
    overlap = len(residual_ids & far_ids)
    add("overlap", "residual and dyn-134 far cohort overlap", 0, overlap)
    add("overlap", "dyn-134 far part count", 82, len(far_ids))
    add("overlap", "dyn-134 far group rows", 1882, len(groups))
    after_classes = Counter(cls for r in residual for cls in r["after_fail_classes"].split(";") if cls)
    for cls, expected_n in {
        "refinement-not-converged": 77, "newton-stalled": 23,
        "interpolation-singular": 12, "spline-not-reached": 7,
        "refinement-stagnated": 1,
    }.items():
        add("phase-2 cross-check", f"after-census parts containing {cls}", expected_n,
            after_classes.get(cls, 0))
    band_counts = Counter(dyn125.get(sha, {}).get("census_band", "") for sha in residual_ids)
    for band, expected_n in {"unfit_other": 47, "unfit_with_bspline_bytes": 24,
                             "planar_cyl": 12, "no_closed_shell": 3}.items():
        add("part context", f"dyn-125 census band {band}", expected_n, band_counts.get(band, 0))
    for sha in sorted(residual_ids):
        p = published_parts.get(sha, {})
        add("part join", f"{sha} derived cause counts equal published", 
            f"{per_part[sha].get('branch-bridge', 0)}/{per_part[sha].get('acondicionamiento', 0)}/{per_part[sha].get('busqueda', 0)}/{per_part[sha].get('otro', 0)}",
            f"{p.get('cause_branch_bridge_edges', 'missing')}/{p.get('cause_acondicionamiento_edges', 'missing')}/{p.get('cause_busqueda_edges', 'missing')}/{p.get('cause_otro_edges', 'missing')}")
        add("part join", f"{sha} primary cause equals published", primary[sha], p.get("primary_cause", "missing"))
        add("part join", f"{sha} dyn-125 census band equals published", 
            dyn125.get(sha, {}).get("census_band", "missing"), p.get("census_band", "missing"))

    published_edge_index = {(r["sha256"], r["edge_index"]): r for r in source_edges}
    add("edge join", "dyn-173 published residual edge keys match derived", True,
        set(published_edge_index) == {(r["sha256"], r["edge_index"]) for r in derived_edges})
    mismatches = sum(1 for r in derived_edges
                     if published_edge_index.get((r["sha256"], r["edge_index"]), {}).get("proximate_cause") != r["proximate_cause"])
    add("edge join", "per-edge cause mismatches vs dyn-173 CSV", 0, mismatches)

    headline_metrics = {
        "residual_edge_spline_parts": 86, "phase1_edges_residual_parts": 1027,
        "phase2_before_fail_edges_residual_parts": 1028,
        "phase2_after_fail_edges_residual_parts": 1020,
        "cause_branch_bridge_edges": 549, "cause_acondicionamiento_edges": 235,
        "cause_busqueda_edges": 243, "cause_otro_edges": 0,
        "parts_primary_branch_bridge": 36, "parts_primary_acondicionamiento": 35,
        "parts_primary_busqueda": 15, "parts_with_multiple_causes": 40,
        "overlap_residual_dyn134_far_parts": 0,
        "dyn134_far_population_parts": 82, "dyn134_far_population_groups": 1882,
    }
    for metric, expected in headline_metrics.items():
        add("summary", f"dyn-173 summary {metric}", expected, summary.get(metric, "missing"))
    add("note", "headline states 1,027 phase-1 edges", True, "1,027 phase-1" in note)
    add("note", "note states zero dyn-134 overlap", True,
        "0 of the 86 residual parts" in note or "0 parts out of 86" in note)

    if args.check:
        if not OUT.exists():
            print(f"missing checks CSV: {OUT}", file=sys.stderr)
            return 1
        _header, committed = read_csv(OUT)
        if committed != checks:
            print(f"checks differ from {OUT}; run with --build to refresh", file=sys.stderr)
            return 1
    else:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks)

    failures = [r for r in checks if r["result"] != "MATCH"]
    print(f"dyn-173 recount: {len(checks)} checks, {len(failures)} mismatches; {OUT.relative_to(ROOT)}")
    for row in failures:
        print(f"{row['check_id']} {row['description']}: expected {row['expected']}, observed {row['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
