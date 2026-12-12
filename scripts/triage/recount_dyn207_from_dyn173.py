#!/usr/bin/env python3
"""Independently recount dyn-207's dyn-173 classification from committed CSVs.

The source of truth is dyn-173's published per-edge and per-part CSVs. The
dyn-207 note/check CSV are read-only comparison artifacts. No corpus payload,
STEP, JSONL, or held-out data is used.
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
OUT = DATA / "dyn-218-dyn207-recount-checks.csv"
DYN173_REF = "origin/fleet/dyn-173-dyn128-residual86"
DYN207_REF = "origin/fleet/dyn-207-dyn173-recount"
DYN173_FILES = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN207_CHECKS = "docs/evidence/data/dyn-207-dyn173-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
PRIORITY = {cause: i for i, cause in enumerate(CAUSES)}
TIGHT_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}


def read_csv_text(text: str) -> tuple[list[str], list[dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(text))
    return list(reader.fieldnames or []), [dict(row) for row in reader]


def read_source(name: str) -> tuple[list[str], list[dict[str, str]]]:
    filename = DYN173_FILES[name]
    path = DATA / filename
    if path.exists():
        return read_csv_text(path.read_text(encoding="utf-8"))
    rel = f"docs/evidence/data/{filename}"
    proc = subprocess.run(["git", "show", f"{DYN173_REF}:{rel}"], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    if proc.returncode:
        raise SystemExit(f"cannot read {rel} locally or from {DYN173_REF}: {proc.stderr.strip()}")
    return read_csv_text(proc.stdout)


def read_dyn207_checks() -> list[dict[str, str]]:
    path = DATA / "dyn-207-dyn173-recount-checks.csv"
    if path.exists():
        return read_csv_text(path.read_text(encoding="utf-8"))[1]
    proc = subprocess.run(["git", "show", f"{DYN207_REF}:{DYN207_CHECKS}"], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    if proc.returncode:
        raise SystemExit(f"cannot read {DYN207_CHECKS} locally or from {DYN207_REF}")
    return read_csv_text(proc.stdout)[1]


def classify(edge: dict[str, str]) -> str:
    failure = edge["failure_class"]
    if failure in {"newton-stalled", "spline-not-reached", "interpolation-singular"}:
        return "busqueda"
    if failure == "refinement-not-converged":
        if edge["spline_attempts"] == "1" and edge["entity_pair"] in TIGHT_PAIRS:
            return "acondicionamiento"
        if edge["analytic_branch"] in {"conic:ELLIPSE", "conic:LINE"}:
            return "acondicionamiento"
        return "branch-bridge"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    return "otro"


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true", help="write the checks CSV")
    mode.add_argument("--check", action="store_true", help="compare with committed checks CSV")
    args = parser.parse_args()

    source = {key: read_source(key)[1] for key in DYN173_FILES}
    edges = source["edges"]
    parts = source["parts"]
    causes = source["causes"]
    classes = source["classes"]
    summary = {r["metric"]: r["value"] for r in source["summary"]}
    old_checks = read_dyn207_checks()

    checks: list[dict[str, str]] = []

    def add(category: str, description: str, expected: object, observed: object) -> None:
        expected, observed = str(expected), str(observed)
        checks.append({"check_id": f"C{len(checks) + 1:04d}", "category": category,
                       "description": description, "expected": expected, "observed": observed,
                       "result": "MATCH" if expected == observed else "MISMATCH"})

    edge_keys = [(r["sha256"], r["edge_index"]) for r in edges]
    part_ids = [r["sha256"] for r in parts]
    derived = {(r["sha256"], r["edge_index"]): classify(r) for r in edges}
    published = {(r["sha256"], r["edge_index"]): r["proximate_cause"] for r in edges}
    add("population", "dyn-173 per-edge rows", 1027, len(edges))
    add("population", "unique dyn-173 edge keys", len(edge_keys), len(set(edge_keys)))
    add("population", "dyn-173 per-part rows", 86, len(parts))
    add("population", "unique dyn-173 part hashes", len(part_ids), len(set(part_ids)))

    for key in sorted(derived):
        add("edge", f"{key[0]} edge {key[1]} classified cause", published[key], derived[key])

    cause_counts = Counter(derived.values())
    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _edge_index), cause in derived.items():
        per_part[sha][cause] += 1
    primary = {
        sha: min((cause for cause, n in counts.items() if n == max(counts.values())),
                 key=lambda c: PRIORITY[c])
        for sha, counts in per_part.items()
    }
    pub_parts = {r["sha256"]: r for r in parts}
    for cause in CAUSES:
        published_cause = next((r for r in causes if r["proximate_cause"] == cause), {})
        cause_parts = {sha for sha, counts in per_part.items() if counts.get(cause, 0)}
        primary_count = sum(label == cause for label in primary.values())
        add("cause", f"{cause} edge count", published_cause.get("edges", 0), cause_counts[cause])
        add("cause", f"{cause} part incidence", published_cause.get("parts_with_cause", 0), len(cause_parts))
        add("cause", f"{cause} primary part count", published_cause.get("parts_primary", 0), primary_count)
    for sha in sorted(pub_parts):
        row = pub_parts[sha]
        actual = "/".join(str(per_part[sha].get(c, 0)) for c in CAUSES)
        expected = "/".join(
            row[f"cause_{c.replace('-', '_')}_edges"] if c != "otro" else row["cause_otro_edges"]
            for c in CAUSES
        )
        add("part", f"{sha} cause edge counts", expected, actual)
        add("part", f"{sha} primary cause", row["primary_cause"], primary.get(sha, ""))
    overlap_count = sum(row["overlap_dyn134_far_part"] == "1" for row in parts)
    add("overlap", "dyn-173 parts marked in dyn-134 far cohort", 0, overlap_count)

    class_counts = Counter(r["failure_class"] for r in edges)
    class_parts: dict[str, set[str]] = defaultdict(set)
    for r in edges:
        class_parts[r["failure_class"]].add(r["sha256"])
    pub_classes = {r["failure_class"]: r for r in classes}
    for failure in sorted(set(class_counts) | set(pub_classes)):
        row = pub_classes.get(failure, {})
        add("class", f"{failure} edge count", row.get("edges", "missing"), class_counts[failure])
        add("class", f"{failure} part count", row.get("parts", "missing"), len(class_parts[failure]))

    old_match = sum(r["result"] == "MATCH" for r in old_checks)
    old_mismatch = sum(r["result"] != "MATCH" for r in old_checks)
    add("dyn-207", "published dyn-207 checks rows", 324, len(old_checks))
    add("dyn-207", "published dyn-207 matching checks", 324, old_match)
    add("dyn-207", "published dyn-207 mismatches", 0, old_mismatch)
    add("summary", "dyn-173 residual edge total", 1027, sum(cause_counts.values()))
    add("summary", "dyn-173 residual part total", 86, len(primary))
    for cause in CAUSES:
        key = f"cause_{cause.replace('-', '_')}_edges"
        add("summary", f"dyn-173 summary {key}", summary.get(key, "missing"), cause_counts[cause])
    add("summary", "dyn-173 summary overlap_residual_dyn134_far_parts",
        summary.get("overlap_residual_dyn134_far_parts", "missing"), overlap_count)

    if args.check:
        if not OUT.exists():
            print(f"missing checks CSV: {OUT}", file=sys.stderr)
            return 1
        committed = read_csv_text(OUT.read_text(encoding="utf-8"))[1]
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
    edge_matches = sum(r["category"] == "edge" and r["result"] == "MATCH" for r in checks)
    print(f"dyn-207 recount: {len(checks)} checks, {len(failures)} mismatches; "
          f"{edge_matches} per-edge matches; dyn-207 source {old_match}/{len(old_checks)} MATCH")
    for row in failures:
        print(f"{row['check_id']} {row['description']}: expected {row['expected']}, observed {row['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
