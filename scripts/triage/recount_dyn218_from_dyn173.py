#!/usr/bin/env python3
"""Independent recount of dyn-218's confirmation of dyn-207, from dyn-173 CSVs.

Every aggregate is re-derived edge by edge and part by part from the
committed dyn-173 CSVs. dyn-173's published tables, dyn-207's checks CSV and
dyn-218's checks CSV are then compared read-only; none of them is edited and
none of their aggregates is reused as an input to the derivation. No corpus
payload, STEP file, runtime JSONL or held-out data is read.
"""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
OUT = DATA / "dyn-223-dyn218-recount-checks.csv"
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")
DYN218_REF = "origin/fleet/dyn-218-dyn207-recount"
DYN218_CHECKS = "docs/evidence/data/dyn-218-dyn207-recount-checks.csv"
DYN207_CHECKS = DATA / "dyn-207-dyn173-recount-checks.csv"
DYN173_CSVS = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
TIE_ORDER = {cause: rank for rank, cause in enumerate(CAUSES)}
TIGHT_ONLY_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}
SEARCH_FAILURES = {"newton-stalled", "spline-not-reached", "interpolation-singular"}
CONIC_BRANCHES = {"conic:ELLIPSE", "conic:LINE"}


def parse_csv(text: str) -> list[dict[str, str]]:
    return [dict(row) for row in csv.DictReader(io.StringIO(text))]


def git_file(ref: str, rel: str) -> str | None:
    proc = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    return proc.stdout if proc.returncode == 0 else None


def read_dyn173(name: str) -> list[dict[str, str]]:
    path = DATA / DYN173_CSVS[name]
    if path.exists():
        return parse_csv(path.read_text(encoding="utf-8"))
    rel = f"docs/evidence/data/{DYN173_CSVS[name]}"
    for ref in DYN173_REFS:
        text = git_file(ref, rel)
        if text is not None:
            return parse_csv(text)
    raise SystemExit(f"cannot read {rel} locally, from {DYN173_REFS}")


def read_checks(local: Path, ref: str | None = None, rel: str | None = None) -> list[dict[str, str]]:
    if local.exists():
        return parse_csv(local.read_text(encoding="utf-8"))
    if ref is None or rel is None:
        raise SystemExit(f"missing checks CSV {local}")
    text = git_file(ref, rel)
    if text is None:
        raise SystemExit(f"cannot read {rel} from {ref}")
    return parse_csv(text)


def derive_cause(edge: dict[str, str]) -> str:
    """Reapply dyn-173's documented operational predicates to one edge row."""
    failure = edge["failure_class"]
    if failure in SEARCH_FAILURES:
        return "busqueda"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    if failure == "refinement-not-converged":
        if edge["spline_attempts"] == "1" and edge["entity_pair"] in TIGHT_ONLY_PAIRS:
            return "acondicionamiento"
        if edge["analytic_branch"] in CONIC_BRANCHES:
            return "acondicionamiento"
        return "branch-bridge"
    return "otro"


def primary_of(counts: Counter[str]) -> str:
    top = max(counts.values())
    return min((cause for cause, n in counts.items() if n == top),
               key=lambda cause: TIE_ORDER.get(cause, len(CAUSES)))


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true", help="write the checks CSV")
    mode.add_argument("--check", action="store_true", help="compare against the committed checks CSV")
    args = parser.parse_args()

    edges = read_dyn173("edges")
    parts = read_dyn173("parts")
    cause_table = read_dyn173("causes")
    class_table = read_dyn173("classes")
    summary = {row["metric"]: row["value"] for row in read_dyn173("summary")}
    dyn207 = read_checks(DYN207_CHECKS)
    dyn218 = read_checks(DATA / "dyn-218-dyn207-recount-checks.csv", DYN218_REF, DYN218_CHECKS)

    checks: list[dict[str, str]] = []

    def check(category: str, description: str, expected: object, observed: object) -> None:
        expected, observed = str(expected), str(observed)
        checks.append({"check_id": f"C{len(checks) + 1:04d}", "category": category,
                       "description": description, "expected": expected,
                       "observed": observed,
                       "result": "MATCH" if expected == observed else "MISMATCH"})

    # Derivation from the raw dyn-173 edge rows.
    published_cause = {(row["sha256"], row["edge_index"]): row["proximate_cause"]
                       for row in edges}
    derived_cause = {(row["sha256"], row["edge_index"]): derive_cause(row)
                     for row in edges}
    class_by_edge = {(row["sha256"], row["edge_index"]): row["failure_class"]
                     for row in edges}
    edges_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in edges:
        edges_by_part[row["sha256"]].append(row)
    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _edge), cause in derived_cause.items():
        per_part[sha][cause] += 1
    part_ids = [row["sha256"] for row in parts]
    part_set = set(part_ids)

    check("population", "dyn-173 per-edge rows", 1027, len(edges))
    check("population", "unique per-edge (sha256, edge_index) keys", len(edges), len(derived_cause))
    check("population", "dyn-173 per-part rows", 86, len(parts))
    check("population", "unique per-part hashes", len(parts), len(part_set))
    check("population", "edges whose part is in the residual part table", len(edges),
          sum(row["sha256"] in part_set for row in edges))
    check("population", "residual parts carrying at least one edge", len(part_set),
          sum(sha in edges_by_part for sha in part_set))

    for key in sorted(derived_cause):
        check("edge", f"{key[0]} edge {key[1]} cause", published_cause[key], derived_cause[key])

    published_parts = {row["sha256"]: row for row in parts}
    for sha in sorted(published_parts):
        row = published_parts[sha]
        counts = per_part[sha]
        derived_counts = [counts.get(cause, 0) for cause in CAUSES]
        published_counts = [int(row["cause_branch_bridge_edges"]),
                            int(row["cause_acondicionamiento_edges"]),
                            int(row["cause_busqueda_edges"]),
                            int(row["cause_otro_edges"])]
        check("part", f"{sha} cause edge counts",
              "/".join(map(str, published_counts)), "/".join(map(str, derived_counts)))
        check("part", f"{sha} primary cause", row["primary_cause"], primary_of(counts))
        check("part", f"{sha} phase-1 failing edges", row["phase1_fail_edges"],
              len(edges_by_part[sha]))
        check("part", f"{sha} cause counts sum to phase-1 edges", row["phase1_fail_edges"],
              sum(published_counts))
        check("part", f"{sha} published primary is a max-count cause", True,
              row["primary_cause"] in {cause for cause, n in zip(CAUSES, published_counts)
                                       if n == max(published_counts)})

    cause_totals = Counter(derived_cause.values())
    cause_parts: dict[str, set[str]] = defaultdict(set)
    for (sha, _edge), cause in derived_cause.items():
        cause_parts[cause].add(sha)
    primaries = Counter(primary_of(counts) for counts in per_part.values())
    multi_cause_parts = sum(1 for counts in per_part.values()
                            if sum(n > 0 for n in counts.values()) > 1)
    published_causes = {row["proximate_cause"]: row for row in cause_table}
    for cause in CAUSES:
        row = published_causes.get(cause, {})
        check("cause", f"{cause} edge total", row.get("edges", 0), cause_totals.get(cause, 0))
        check("cause", f"{cause} parts with cause", row.get("parts_with_cause", 0),
              len(cause_parts.get(cause, ())))
        check("cause", f"{cause} parts where primary", row.get("parts_primary", 0),
              primaries.get(cause, 0))

    class_totals = Counter(class_by_edge.values())
    class_parts: dict[str, set[str]] = defaultdict(set)
    for (sha, _edge), failure in class_by_edge.items():
        class_parts[failure].add(sha)
    for row in class_table:
        failure = row["failure_class"]
        check("class", f"{failure} edge total", row["edges"], class_totals.get(failure, 0))
        check("class", f"{failure} part count", row["parts"], len(class_parts.get(failure, ())))
        allowed = {cause for cause in CAUSES if cause in row["cause_mapping"]}
        violations = sum(1 for key, cause in derived_cause.items()
                         if class_by_edge[key] == failure and cause not in allowed)
        check("mapping", f"{failure} edges outside published cause mapping", 0, violations)

    check("partition", "cause edge total is the phase-1 residual total",
          summary.get("phase1_edges_residual_parts", "missing"), sum(cause_totals.values()))
    check("partition", "unclassified edges", 0, cause_totals.get("otro", 0))
    check("partition", "part union over causes", len(part_set),
          len(set().union(*cause_parts.values())))
    check("partition", "parts carrying more than one cause",
          summary.get("parts_with_multiple_causes", "missing"), multi_cause_parts)
    check("partition", "parts with a primary cause", len(part_set), sum(primaries.values()))

    summary_bindings = [
        ("residual_edge_spline_parts", len(part_set)),
        ("phase1_edges_residual_parts", len(edges)),
        ("cause_branch_bridge_edges", cause_totals.get("branch-bridge", 0)),
        ("cause_acondicionamiento_edges", cause_totals.get("acondicionamiento", 0)),
        ("cause_busqueda_edges", cause_totals.get("busqueda", 0)),
        ("cause_otro_edges", cause_totals.get("otro", 0)),
        ("parts_primary_branch_bridge", primaries.get("branch-bridge", 0)),
        ("parts_primary_acondicionamiento", primaries.get("acondicionamiento", 0)),
        ("parts_primary_busqueda", primaries.get("busqueda", 0)),
        ("parts_with_branch_bridge", len(cause_parts.get("branch-bridge", ()))),
        ("parts_with_acondicionamiento", len(cause_parts.get("acondicionamiento", ()))),
        ("parts_with_busqueda", len(cause_parts.get("busqueda", ()))),
        ("parts_with_multiple_causes", multi_cause_parts),
        ("overlap_residual_dyn134_far_parts",
         sum(row["overlap_dyn134_far_part"] == "1" for row in parts)),
    ]
    for metric, observed in summary_bindings:
        check("summary", f"dyn-173 summary {metric}", summary.get(metric, "missing"), observed)

    dyn207_match = sum(row["result"] == "MATCH" for row in dyn207)
    check("dyn-207", "published checks rows", 324, len(dyn207))
    check("dyn-207", "published matching rows", 324, dyn207_match)
    check("dyn-207", "published mismatching rows", 0, len(dyn207) - dyn207_match)

    dyn218_match = sum(row["result"] == "MATCH" for row in dyn218)
    check("dyn-218", "published checks rows", 1234, len(dyn218))
    check("dyn-218", "published matching rows", 1234, dyn218_match)
    check("dyn-218", "published mismatching rows", 0, len(dyn218) - dyn218_match)
    check("dyn-218", "published per-edge checks", len(derived_cause),
          sum(row["category"] == "edge" for row in dyn218))
    check("dyn-218", "published per-part checks", 2 * len(part_set),
          sum(row["category"] == "part" for row in dyn218))
    dyn218_expected = {row["description"]: row["expected"] for row in dyn218}
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in (
            ("edge count", cause_totals.get(cause, 0)),
            ("part incidence", len(cause_parts.get(cause, ()))),
            ("primary part count", primaries.get(cause, 0)),
        ):
            description = f"{cause} {label}"
            check("dyn-218", f"published {description}",
                  dyn218_expected.get(description, "missing"), observed)

    if args.check:
        if not OUT.exists():
            print(f"missing checks CSV: {OUT}", file=sys.stderr)
            return 1
        if parse_csv(OUT.read_text(encoding="utf-8")) != checks:
            print(f"checks differ from {OUT}; run with --build to refresh", file=sys.stderr)
            return 1
    else:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks)

    failures = [row for row in checks if row["result"] != "MATCH"]
    edge_matches = sum(row["category"] == "edge" and row["result"] == "MATCH" for row in checks)
    print(f"dyn-218 recount: {len(checks)} checks, {len(failures)} mismatches; "
          f"{edge_matches} per-edge matches; dyn-207 {dyn207_match}/{len(dyn207)} MATCH; "
          f"dyn-218 {dyn218_match}/{len(dyn218)} MATCH")
    for row in failures:
        print(f"{row['check_id']} {row['description']}: expected {row['expected']}, "
              f"observed {row['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
