#!/usr/bin/env python3
"""Independent recount of dyn-253's dyn-236 recount from the raw dyn-173 CSVs.

dyn-253 (``docs/evidence/2026-12-12-dyn-253-dyn236-recount.md``) published
1,598 checks with 0 mismatches: a 549/235/243 edge partition of dyn-173's
residual-86 proximate causes (47/42/43 part incidence, 36/35/15 primary),
plus a read-only confirmation of dyn-236's 1,572 checks. This script takes
no dyn-253 aggregate as an input: it reapplies dyn-173's documented
per-edge predicates to the committed dyn-173 edge CSV, rebuilds the
per-part, cause, class, mapping, partition and summary tables from those
labels, and only then compares -- read-only -- against dyn-173's published
tables, dyn-253's checks CSV (read from its branch ref, since its PR is not
merged) and dyn-236's checks CSV. No dyn-173, dyn-236 or dyn-253 artifact
is edited, and no corpus payload, STEP file, runtime JSONL or held-out v2
data is read. The only write is
``docs/evidence/data/dyn-259-dyn253-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
OUT = DATA / "dyn-259-dyn253-recount-checks.csv"

DYN173 = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")
# dyn-253's PR is not merged; read its checks CSV from the branch, with the
# last commit as a fallback in case the ref is pruned mid-run.
DYN253_REFS = (
    "origin/fleet/dyn-253-dyn236-recount",
    "fleet/dyn-253-dyn236-recount",
    "t3/dyn-253-dyn236-recount",
    "f601308",
)
DYN236_REFS = (
    "origin/fleet/dyn-236-dyn229-recount",
    "fleet/dyn-236-dyn229-recount",
    "t3/dyn-236-dyn229-recount",
)

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
TIE_ORDER = {cause: rank for rank, cause in enumerate(CAUSES)}
BASE_CATEGORIES = ("population", "edge", "part", "cause", "class", "mapping", "partition", "summary")
REFERENCE_CATEGORIES = ("dyn-207", "dyn-218", "dyn-223", "dyn-229", "dyn-236")

# dyn-173's documented predicates (note section 2): projection/interpolation
# failures are search; a tight-only pair tried once, or a rejected conic
# candidate, is surface-fit conditioning; any other refinement failure and
# stagnation are branch-bridge.
SEARCH_FAILURES = {"newton-stalled", "spline-not-reached", "interpolation-singular"}
TIGHT_ONLY_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}
REJECTED_CONICS = {"conic:ELLIPSE", "conic:LINE"}


def parse_csv(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def git_show(ref: str, rel: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True
    )
    return proc.stdout if proc.returncode == 0 else None


def read_local_or_ref(rel: str, refs: tuple[str, ...]) -> list[dict[str, str]]:
    local = ROOT / rel
    if local.exists():
        return parse_csv(local.read_text(encoding="utf-8"))
    for ref in refs:
        text = git_show(ref, rel)
        if text is not None:
            return parse_csv(text)
    raise SystemExit(f"cannot read {rel} locally or from {refs}")


def read_dyn173(name: str) -> list[dict[str, str]]:
    return read_local_or_ref(f"docs/evidence/data/{DYN173[name]}", DYN173_REFS)


def cause_of(row: dict[str, str]) -> str:
    failure = row["failure_class"]
    if failure in SEARCH_FAILURES:
        return "busqueda"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    if failure == "refinement-not-converged":
        if row["spline_attempts"] == "1" and row["entity_pair"] in TIGHT_ONLY_PAIRS:
            return "acondicionamiento"
        if row["analytic_branch"] in REJECTED_CONICS:
            return "acondicionamiento"
        return "branch-bridge"
    return "otro"


def primary_of(counts: Counter[str]) -> str:
    top = max(counts.values())
    tied = [cause for cause, n in counts.items() if n == top]
    return min(tied, key=lambda c: TIE_ORDER.get(c, len(CAUSES)))


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()

    edges = read_dyn173("edges")
    parts = read_dyn173("parts")
    cause_table = read_dyn173("causes")
    class_table = read_dyn173("classes")
    summary = {r["metric"]: r["value"] for r in read_dyn173("summary")}
    dyn207 = read_local_or_ref("docs/evidence/data/dyn-207-dyn173-recount-checks.csv", ())
    dyn253 = read_local_or_ref("docs/evidence/data/dyn-253-dyn236-recount-checks.csv", DYN253_REFS)
    dyn236 = read_local_or_ref("docs/evidence/data/dyn-236-dyn229-recount-checks.csv", DYN236_REFS)

    checks: list[dict[str, str]] = []
    base_observed: dict[str, str] = {}

    def check(category: str, description: str, expected: object, observed: object) -> None:
        exp, obs = str(expected), str(observed)
        checks.append(
            {
                "check_id": f"C{len(checks) + 1:04d}",
                "category": category,
                "description": description,
                "expected": exp,
                "observed": obs,
                "result": "MATCH" if exp == obs else "MISMATCH",
            }
        )
        base_observed.setdefault(description, obs)

    # ---- independent derivation from the raw dyn-173 edge rows -----------
    published = {(r["sha256"], r["edge_index"]): r["proximate_cause"] for r in edges}
    derived = {(r["sha256"], r["edge_index"]): cause_of(r) for r in edges}
    failure_of = {(r["sha256"], r["edge_index"]): r["failure_class"] for r in edges}
    edges_of_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in edges:
        edges_of_part[row["sha256"]].append(row)
    counts_of_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _), cause in derived.items():
        counts_of_part[sha][cause] += 1
    part_hashes = {r["sha256"] for r in parts}

    cause_totals: Counter[str] = Counter(derived.values())
    cause_parts: dict[str, set[str]] = defaultdict(set)
    for (sha, _), cause in derived.items():
        cause_parts[cause].add(sha)
    primaries: Counter[str] = Counter(primary_of(c) for c in counts_of_part.values())
    multi_cause = sum(1 for c in counts_of_part.values() if sum(n > 0 for n in c.values()) > 1)

    class_totals = Counter(failure_of.values())
    class_parts: dict[str, set[str]] = defaultdict(set)
    for (sha, _), failure in failure_of.items():
        class_parts[failure].add(sha)
    class_mapping = {r["failure_class"]: r["cause_mapping"] for r in class_table}

    check("population", "dyn-173 per-edge rows", 1027, len(edges))
    check("population", "unique per-edge (sha256, edge_index) keys", len(edges), len(derived))
    check("population", "dyn-173 per-part rows", 86, len(parts))
    check("population", "unique per-part hashes", len(parts), len(part_hashes))
    check("population", "edges whose part is in the residual part table", len(edges), sum(r["sha256"] in part_hashes for r in edges))
    check("population", "residual parts carrying at least one edge", len(part_hashes), sum(sha in edges_of_part for sha in part_hashes))

    for key in sorted(derived):
        check("edge", f"{key[0]} edge {key[1]} cause", published[key], derived[key])

    for row in parts:
        sha = row["sha256"]
        counts = counts_of_part[sha]
        mine = [counts.get(c, 0) for c in CAUSES]
        theirs = [
            int(row["cause_branch_bridge_edges"]),
            int(row["cause_acondicionamiento_edges"]),
            int(row["cause_busqueda_edges"]),
            int(row["cause_otro_edges"]),
        ]
        check("part", f"{sha} cause edge counts", "/".join(map(str, theirs)), "/".join(map(str, mine)))
        check("part", f"{sha} primary cause", row["primary_cause"], primary_of(counts))
        check("part", f"{sha} phase-1 failing edges", row["phase1_fail_edges"], len(edges_of_part[sha]))
        check("part", f"{sha} cause counts sum to phase-1 edges", row["phase1_fail_edges"], sum(theirs))
        check("part", f"{sha} published primary is a max-count cause", True, row["primary_cause"] in {c for c, n in zip(CAUSES, theirs) if n == max(theirs)})

    published_causes = {r["proximate_cause"]: r for r in cause_table}
    for cause in CAUSES:
        row = published_causes.get(cause, {"edges": 0, "parts_with_cause": 0, "parts_primary": 0})
        check("cause", f"{cause} edge total", row.get("edges", 0), cause_totals.get(cause, 0))
        check("cause", f"{cause} parts with cause", row.get("parts_with_cause", 0), len(cause_parts.get(cause, ())))
        check("cause", f"{cause} parts where primary", row.get("parts_primary", 0), primaries.get(cause, 0))

    for row in class_table:
        failure = row["failure_class"]
        check("class", f"{failure} edge total", row["edges"], class_totals.get(failure, 0))
        check("class", f"{failure} part count", row["parts"], len(class_parts.get(failure, ())))
        allowed = {c for c in CAUSES if c in row["cause_mapping"]}
        outside = sum(1 for k, c in derived.items() if failure_of[k] == failure and c not in allowed)
        check("mapping", f"{failure} edges outside published cause mapping", 0, outside)

    check("partition", "cause edge total is the phase-1 residual total", summary.get("phase1_edges_residual_parts", "missing"), sum(cause_totals.values()))
    check("partition", "unclassified edges", 0, cause_totals.get("otro", 0))
    check("partition", "part union over causes", len(part_hashes), len(set().union(*cause_parts.values())))
    check("partition", "parts carrying more than one cause", summary.get("parts_with_multiple_causes", "missing"), multi_cause)
    check("partition", "parts with a primary cause", len(part_hashes), sum(primaries.values()))

    summary_bindings = {
        "residual_edge_spline_parts": len(part_hashes),
        "phase1_edges_residual_parts": len(edges),
        "cause_branch_bridge_edges": cause_totals.get("branch-bridge", 0),
        "cause_acondicionamiento_edges": cause_totals.get("acondicionamiento", 0),
        "cause_busqueda_edges": cause_totals.get("busqueda", 0),
        "cause_otro_edges": cause_totals.get("otro", 0),
        "parts_primary_branch_bridge": primaries.get("branch-bridge", 0),
        "parts_primary_acondicionamiento": primaries.get("acondicionamiento", 0),
        "parts_primary_busqueda": primaries.get("busqueda", 0),
        "parts_with_branch_bridge": len(cause_parts.get("branch-bridge", ())),
        "parts_with_acondicionamiento": len(cause_parts.get("acondicionamiento", ())),
        "parts_with_busqueda": len(cause_parts.get("busqueda", ())),
        "parts_with_multiple_causes": multi_cause,
        "overlap_residual_dyn134_far_parts": sum(r["overlap_dyn134_far_part"] == "1" for r in parts),
    }
    for metric, observed in summary_bindings.items():
        check("summary", f"dyn-173 summary {metric}", summary.get(metric, "missing"), observed)

    base_expected = dict(base_observed)
    base_census = Counter(r["category"] for r in checks)

    def tally(category: str, rows: list[dict[str, str]], expected_rows: int) -> int:
        matches = sum(r["result"] == "MATCH" for r in rows)
        check(category, "published checks rows", expected_rows, len(rows))
        check(category, "published matching rows", expected_rows, matches)
        check(category, "published mismatching rows", 0, len(rows) - matches)
        return matches

    def cause_aggregates(category: str, rows: list[dict[str, str]]) -> None:
        published_values = {r["description"]: r["expected"] for r in rows if r["category"] == "cause"}
        for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
            for label, observed in (
                ("edge total", cause_totals.get(cause, 0)),
                ("parts with cause", len(cause_parts.get(cause, ()))),
                ("parts where primary", primaries.get(cause, 0)),
            ):
                check(category, f"published {cause} {label}", published_values.get(f"{cause} {label}", "missing"), observed)

    # ---- dyn-253 reference (read-only): no aggregate is used as input -----
    dyn253_match = sum(r["result"] == "MATCH" for r in dyn253)
    check("dyn-253", "published checks rows", 1598, len(dyn253))
    check("dyn-253", "published matching rows", 1598, dyn253_match)
    check("dyn-253", "published mismatching rows", 0, len(dyn253) - dyn253_match)

    dyn253_census = Counter(r["category"] for r in dyn253)
    for category in BASE_CATEGORIES:
        check("dyn-253", f"published {category} checks", base_census[category], dyn253_census.get(category, 0))
    dyn236_census = Counter(r["category"] for r in dyn236)
    for category in ("dyn-207", "dyn-218", "dyn-223", "dyn-229"):
        check("dyn-253", f"published {category} checks match dyn-236's", dyn236_census.get(category, 0), dyn253_census.get(category, 0))
    check("dyn-253", "published dyn-236 checks", 26, dyn253_census.get("dyn-236", 0))

    aligned253 = [r for r in dyn253 if r["description"] in base_expected]
    check("dyn-253", "published rows aligned by description with this recount", len(base_expected), len(aligned253))
    check("dyn-253", "published aligned rows whose expected/observed differ from derived", 0, sum(1 for r in aligned253 if r["expected"] != base_expected[r["description"]] or r["observed"] != base_expected[r["description"]]))
    cause_aggregates("dyn-253", dyn253)

    # ---- dyn-236 reference (read-only): 1,572/1,572 MATCH -----------------
    dyn236_match = sum(r["result"] == "MATCH" for r in dyn236)
    check("dyn-236", "published checks rows", 1572, len(dyn236))
    check("dyn-236", "published matching rows", 1572, dyn236_match)
    check("dyn-236", "published mismatching rows", 0, len(dyn236) - dyn236_match)

    for category in BASE_CATEGORIES:
        check("dyn-236", f"published {category} checks", base_census[category], dyn236_census.get(category, 0))

    aligned236 = [r for r in dyn236 if r["description"] in base_expected]
    check("dyn-236", "published rows aligned by description with this recount", len(base_expected), len(aligned236))
    check("dyn-236", "published aligned rows whose expected/observed differ from derived", 0, sum(1 for r in aligned236 if r["expected"] != base_expected[r["description"]] or r["observed"] != base_expected[r["description"]]))
    dyn207_match = sum(r["result"] == "MATCH" for r in dyn207)
    dyn236_dyn207 = {r["description"]: r["expected"] for r in dyn236 if r["category"] == "dyn-207"}
    for label, observed in (
        ("published checks rows", len(dyn207)),
        ("published matching rows", dyn207_match),
        ("published mismatching rows", len(dyn207) - dyn207_match),
    ):
        check("dyn-236", f"dyn-207 {label}", dyn236_dyn207.get(label, "missing"), observed)
    cause_aggregates("dyn-236", dyn236)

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

    failures = [r for r in checks if r["result"] != "MATCH"]
    edge_matches = sum(r["category"] == "edge" and r["result"] == "MATCH" for r in checks)
    print(
        f"dyn-253 recount: {len(checks)} checks, {len(failures)} mismatches; "
        f"{edge_matches} per-edge matches; partition "
        f"{cause_totals.get('branch-bridge', 0)}/{cause_totals.get('acondicionamiento', 0)}/{cause_totals.get('busqueda', 0)}; "
        f"dyn-253 {dyn253_match}/{len(dyn253)} MATCH; dyn-236 {dyn236_match}/{len(dyn236)} MATCH, "
        f"{len(aligned236)} core rows aligned, "
        f"{sum(1 for r in aligned236 if r['expected'] != base_expected[r['description']] or r['observed'] != base_expected[r['description']])} differ"
    )
    for r in failures:
        print(f"{r['check_id']} {r['description']}: expected {r['expected']}, observed {r['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
