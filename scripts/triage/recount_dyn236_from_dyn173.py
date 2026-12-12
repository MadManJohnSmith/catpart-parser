#!/usr/bin/env python3
"""Independent recount of dyn-229, re-derived from the raw dyn-173 CSVs.

dyn-229 (PR #295, still on ``origin/fleet/dyn-229-dyn223-recount``) claimed
1,547 checks with 0 mismatches over dyn-173's residual-86 partition and
confirmed dyn-207 (324/324), dyn-218 (1,234/1,234) and dyn-223
(1,523/1,523). This script takes no dyn-229 aggregate as an input: it
reapplies dyn-173's documented per-edge cause predicates to the committed
dyn-173 edge CSV, rebuilds the per-part, cause, class, mapping, partition
and summary tables from those derived labels, and only then compares --
read-only -- against dyn-173's published tables and the dyn-207, dyn-218,
dyn-223 and dyn-229 checks CSVs. No dyn-173, dyn-207, dyn-218, dyn-223 or
dyn-229 artifact is edited, and no corpus payload, STEP file, runtime
JSONL or held-out v2 data is read. The only write is
``docs/evidence/data/dyn-236-dyn229-recount-checks.csv``.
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
OUT = DATA / "dyn-236-dyn229-recount-checks.csv"

DYN173_FILES = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")
DYN218_REFS = ("origin/fleet/dyn-218-dyn207-recount",)
DYN223_REFS = ("origin/fleet/dyn-223-dyn218-recount", "origin/main", "main")
# dyn-229's PR #295 has not merged; its branch is read from origin when it
# exists. The local fleet branch was pruned mid-run by a concurrent task, so
# its last commit is kept as a fallback (the object still resolves).
DYN229_REFS = (
    "origin/fleet/dyn-229-dyn223-recount",
    "fleet/dyn-229-dyn223-recount",
    "f87acba1fd303e1bf180c21c4311edd7f1f0deda",
)

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
TIE_ORDER = {cause: rank for rank, cause in enumerate(CAUSES)}

# dyn-173 documented predicates: search failures -> busqueda; stagnation ->
# branch-bridge; a refinement failure on a tight-only pair (single spline
# attempt) or on a rejected conic candidate -> acondicionamiento; any other
# refinement failure -> branch-bridge.
SEARCH_FAILURES = {"newton-stalled", "spline-not-reached", "interpolation-singular"}
TIGHT_ONLY_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}
CONIC_BRANCHES = {"conic:ELLIPSE", "conic:LINE"}


def parse_csv(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def git_text(ref: str, rel: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True
    )
    return proc.stdout if proc.returncode == 0 else None


def read_dyn173(name: str) -> list[dict[str, str]]:
    local = DATA / DYN173_FILES[name]
    if local.exists():
        return parse_csv(local.read_text(encoding="utf-8"))
    rel = f"docs/evidence/data/{DYN173_FILES[name]}"
    for ref in DYN173_REFS:
        text = git_text(ref, rel)
        if text is not None:
            return parse_csv(text)
    raise SystemExit(f"cannot read {rel} locally or from {DYN173_REFS}")


def read_checks(rel: str, refs: tuple[str, ...] = ()) -> list[dict[str, str]]:
    local = ROOT / rel
    if local.exists():
        return parse_csv(local.read_text(encoding="utf-8"))
    for ref in refs:
        text = git_text(ref, rel)
        if text is not None:
            return parse_csv(text)
    raise SystemExit(f"cannot read {rel} locally or from {refs}")


def derive_cause(row: dict[str, str]) -> str:
    failure = row["failure_class"]
    if failure in SEARCH_FAILURES:
        return "busqueda"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    if failure == "refinement-not-converged":
        if row["spline_attempts"] == "1" and row["entity_pair"] in TIGHT_ONLY_PAIRS:
            return "acondicionamiento"
        if row["analytic_branch"] in CONIC_BRANCHES:
            return "acondicionamiento"
        return "branch-bridge"
    return "otro"


def primary_of(counts: Counter[str]) -> str:
    top = max(counts.values())
    tied = [cause for cause, n in counts.items() if n == top]
    return min(tied, key=lambda c: TIE_ORDER.get(c, len(CAUSES)))


def cause_aggregates(
    derived: dict[tuple[str, str], str],
) -> tuple[Counter[str], dict[str, set[str]], Counter[str], int]:
    totals: Counter[str] = Counter(derived.values())
    by_cause: dict[str, set[str]] = defaultdict(set)
    for (sha, _), cause in derived.items():
        by_cause[cause].add(sha)
    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _), cause in derived.items():
        per_part[sha][cause] += 1
    primaries: Counter[str] = Counter(primary_of(c) for c in per_part.values())
    multi = sum(1 for c in per_part.values() if sum(n > 0 for n in c.values()) > 1)
    return totals, by_cause, primaries, multi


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
    dyn207 = read_checks("docs/evidence/data/dyn-207-dyn173-recount-checks.csv")
    dyn218 = read_checks("docs/evidence/data/dyn-218-dyn207-recount-checks.csv", DYN218_REFS)
    dyn223 = read_checks("docs/evidence/data/dyn-223-dyn218-recount-checks.csv", DYN223_REFS)
    dyn229 = read_checks("docs/evidence/data/dyn-229-dyn223-recount-checks.csv", DYN229_REFS)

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

    # ---- derivation from the raw dyn-173 edge rows ------------------------
    published = {(r["sha256"], r["edge_index"]): r["proximate_cause"] for r in edges}
    derived = {(r["sha256"], r["edge_index"]): derive_cause(r) for r in edges}
    failure_of = {(r["sha256"], r["edge_index"]): r["failure_class"] for r in edges}
    edges_of_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in edges:
        edges_of_part[row["sha256"]].append(row)
    counts_of_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _), cause in derived.items():
        counts_of_part[sha][cause] += 1
    part_hashes = {r["sha256"] for r in parts}

    check("population", "dyn-173 per-edge rows", 1027, len(edges))
    check("population", "unique per-edge (sha256, edge_index) keys", len(edges), len(derived))
    check("population", "dyn-173 per-part rows", 86, len(parts))
    check("population", "unique per-part hashes", len(parts), len(part_hashes))
    check(
        "population",
        "edges whose part is in the residual part table",
        len(edges),
        sum(r["sha256"] in part_hashes for r in edges),
    )
    check(
        "population",
        "residual parts carrying at least one edge",
        len(part_hashes),
        sum(sha in edges_of_part for sha in part_hashes),
    )

    for key in sorted(derived):
        check("edge", f"{key[0]} edge {key[1]} cause", published[key], derived[key])

    for row in parts:
        sha = row["sha256"]
        counts = counts_of_part[sha]
        observed_counts = [counts.get(c, 0) for c in CAUSES]
        published_counts = [
            int(row["cause_branch_bridge_edges"]),
            int(row["cause_acondicionamiento_edges"]),
            int(row["cause_busqueda_edges"]),
            int(row["cause_otro_edges"]),
        ]
        check(
            "part",
            f"{sha} cause edge counts",
            "/".join(map(str, published_counts)),
            "/".join(map(str, observed_counts)),
        )
        check("part", f"{sha} primary cause", row["primary_cause"], primary_of(counts))
        check("part", f"{sha} phase-1 failing edges", row["phase1_fail_edges"], len(edges_of_part[sha]))
        check("part", f"{sha} cause counts sum to phase-1 edges", row["phase1_fail_edges"], sum(published_counts))
        check(
            "part",
            f"{sha} published primary is a max-count cause",
            True,
            row["primary_cause"] in {c for c, n in zip(CAUSES, published_counts) if n == max(published_counts)},
        )

    cause_totals, cause_parts, primaries, multi_cause = cause_aggregates(derived)

    published_causes = {r["proximate_cause"]: r for r in cause_table}
    for cause in CAUSES:
        # dyn-173 publishes rows for the three real causes; ``otro`` is
        # unpublished and must stay at zero.
        row = published_causes.get(cause, {"edges": 0, "parts_with_cause": 0, "parts_primary": 0})
        check("cause", f"{cause} edge total", row.get("edges", 0), cause_totals.get(cause, 0))
        check("cause", f"{cause} parts with cause", row.get("parts_with_cause", 0), len(cause_parts.get(cause, ())))
        check("cause", f"{cause} parts where primary", row.get("parts_primary", 0), primaries.get(cause, 0))

    class_totals = Counter(failure_of.values())
    class_parts: dict[str, set[str]] = defaultdict(set)
    for (sha, _), failure in failure_of.items():
        class_parts[failure].add(sha)
    for row in class_table:
        failure = row["failure_class"]
        check("class", f"{failure} edge total", row["edges"], class_totals.get(failure, 0))
        check("class", f"{failure} part count", row["parts"], len(class_parts.get(failure, ())))
        allowed = {c for c in CAUSES if c in row["cause_mapping"]}
        check(
            "mapping",
            f"{failure} edges outside published cause mapping",
            0,
            sum(1 for k, c in derived.items() if failure_of[k] == failure and c not in allowed),
        )

    check(
        "partition",
        "cause edge total is the phase-1 residual total",
        summary.get("phase1_edges_residual_parts", "missing"),
        sum(cause_totals.values()),
    )
    check("partition", "unclassified edges", 0, cause_totals.get("otro", 0))
    check("partition", "part union over causes", len(part_hashes), len(set().union(*cause_parts.values())))
    check(
        "partition",
        "parts carrying more than one cause",
        summary.get("parts_with_multiple_causes", "missing"),
        multi_cause,
    )
    check("partition", "parts with a primary cause", len(part_hashes), sum(primaries.values()))

    summary_bindings = [
        ("residual_edge_spline_parts", len(part_hashes)),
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
        ("parts_with_multiple_causes", multi_cause),
        ("overlap_residual_dyn134_far_parts", sum(r["overlap_dyn134_far_part"] == "1" for r in parts)),
    ]
    for metric, observed in summary_bindings:
        check("summary", f"dyn-173 summary {metric}", summary.get(metric, "missing"), observed)

    base_expected = dict(base_observed)

    # ---- dyn-207 reference (read-only) ------------------------------------
    dyn207_match = sum(r["result"] == "MATCH" for r in dyn207)
    check("dyn-207", "published checks rows", 324, len(dyn207))
    check("dyn-207", "published matching rows", 324, dyn207_match)
    check("dyn-207", "published mismatching rows", 0, len(dyn207) - dyn207_match)

    # ---- dyn-218 reference (read-only) ------------------------------------
    dyn218_match = sum(r["result"] == "MATCH" for r in dyn218)
    check("dyn-218", "published checks rows", 1234, len(dyn218))
    check("dyn-218", "published matching rows", 1234, dyn218_match)
    check("dyn-218", "published mismatching rows", 0, len(dyn218) - dyn218_match)
    check("dyn-218", "published per-edge checks", len(derived), sum(r["category"] == "edge" for r in dyn218))
    check("dyn-218", "published per-part checks", 2 * len(part_hashes), sum(r["category"] == "part" for r in dyn218))
    dyn218_expected = {r["description"]: r["expected"] for r in dyn218}
    dyn223_dyn218_expected = {r["description"]: r["expected"] for r in dyn223 if r["category"] == "dyn-218"}
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in (
            ("edge count", cause_totals.get(cause, 0)),
            ("part incidence", len(cause_parts.get(cause, ()))),
            ("primary part count", primaries.get(cause, 0)),
        ):
            check("dyn-218", f"published {cause} {label}", dyn218_expected.get(f"{cause} {label}", "missing"), observed)

    # ---- dyn-223 reference (read-only) ------------------------------------
    census_before = Counter(r["category"] for r in checks)
    dyn223_match = sum(r["result"] == "MATCH" for r in dyn223)
    dyn223_census = Counter(r["category"] for r in dyn223)
    check("dyn-223", "published checks rows", 1523, len(dyn223))
    check("dyn-223", "published matching rows", 1523, dyn223_match)
    check("dyn-223", "published mismatching rows", 0, len(dyn223) - dyn223_match)
    for category in sorted(census_before):
        check("dyn-223", f"published {category} checks", census_before[category], dyn223_census.get(category, 0))
    aligned223 = [r for r in dyn223 if r["description"] in base_expected]
    check("dyn-223", "published rows aligned by description with this recount", len(base_expected), len(aligned223))
    check(
        "dyn-223",
        "published aligned rows whose expected/observed differ from derived",
        0,
        sum(1 for r in aligned223 if r["expected"] != base_expected[r["description"]] or r["observed"] != base_expected[r["description"]]),
    )
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in (
            ("edge count", cause_totals.get(cause, 0)),
            ("part incidence", len(cause_parts.get(cause, ()))),
            ("primary part count", primaries.get(cause, 0)),
        ):
            check("dyn-223", f"published {cause} {label}", dyn223_dyn218_expected.get(f"published {cause} {label}", "missing"), observed)

    # ---- dyn-229 reference (read-only, the target of this recount) --------
    census_before229 = Counter(r["category"] for r in checks)
    dyn229_match = sum(r["result"] == "MATCH" for r in dyn229)
    dyn229_census = Counter(r["category"] for r in dyn229)
    check("dyn-229", "published checks rows", 1547, len(dyn229))
    check("dyn-229", "published matching rows", 1547, dyn229_match)
    check("dyn-229", "published mismatching rows", 0, len(dyn229) - dyn229_match)
    for category in sorted(census_before229):
        check("dyn-229", f"published {category} checks", census_before229[category], dyn229_census.get(category, 0))
    aligned229 = [r for r in dyn229 if r["description"] in base_expected]
    check("dyn-229", "published rows aligned by description with this recount", len(base_expected), len(aligned229))
    check(
        "dyn-229",
        "published aligned rows whose expected/observed differ from derived",
        0,
        sum(1 for r in aligned229 if r["expected"] != base_expected[r["description"]] or r["observed"] != base_expected[r["description"]]),
    )
    dyn229_expected = {r["description"]: r["expected"] for r in dyn229 if r["category"] == "dyn-223"}
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in (
            ("edge count", cause_totals.get(cause, 0)),
            ("part incidence", len(cause_parts.get(cause, ()))),
            ("primary part count", primaries.get(cause, 0)),
        ):
            check("dyn-229", f"published {cause} {label}", dyn229_expected.get(f"published {cause} {label}", "missing"), observed)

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
        f"dyn-229 recount: {len(checks)} checks, {len(failures)} mismatches; "
        f"{edge_matches} per-edge matches; dyn-207 {dyn207_match}/{len(dyn207)} MATCH; "
        f"dyn-218 {dyn218_match}/{len(dyn218)} MATCH; dyn-223 {dyn223_match}/{len(dyn223)} MATCH; "
        f"dyn-229 {dyn229_match}/{len(dyn229)} MATCH"
    )
    for r in failures:
        print(f"{r['check_id']} {r['description']}: expected {r['expected']}, observed {r['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
