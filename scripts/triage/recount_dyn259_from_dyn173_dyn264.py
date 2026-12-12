#!/usr/bin/env python3
"""Independent recount of dyn-259, re-derived from the raw dyn-173 CSVs.

dyn-259 (``origin/fleet/dyn-259-dyn253-recount``) claimed 1,558 checks with
0 mismatches over dyn-173's residual-86 partition and confirmed dyn-253
(1,598/1,598) and dyn-236 (1,572/1,572) with 0 diverging rows. This script
takes no dyn-259 aggregate as an input: it reapplies dyn-173's documented
per-edge cause predicates to the committed dyn-173 edge CSV, rebuilds the
per-part, cause, class, mapping, partition and summary tables from those
derived labels, and only then compares -- read-only -- against dyn-173's
published tables and the dyn-253, dyn-236 and dyn-259 checks CSVs. No
dyn-173, dyn-236, dyn-253 or dyn-259 artifact is edited, and no corpus
payload, STEP file, runtime JSONL or held-out v2 data is read. The only
write is ``docs/evidence/data/dyn-264-dyn259-recount-checks.csv``.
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
OUT = DATA / "dyn-264-dyn259-recount-checks.csv"

DYN173_FILES = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")
DYN207_CHECKS = "docs/evidence/data/dyn-207-dyn173-recount-checks.csv"
DYN236_CHECKS = "docs/evidence/data/dyn-236-dyn229-recount-checks.csv"
DYN253_CHECKS = "docs/evidence/data/dyn-253-dyn236-recount-checks.csv"
DYN259_CHECKS = "docs/evidence/data/dyn-259-dyn253-recount-checks.csv"
# dyn-253's and dyn-259's PRs have not merged, so their checks CSVs are read
# from their branch refs. Concurrent fetches prune those remote refs, so the
# local branch and the last commit are kept as fallbacks (objects still
# resolve).
DYN253_REFS = ("origin/fleet/dyn-253-dyn236-recount", "t3/dyn-253-dyn236-recount", "f601308")
DYN259_REFS = ("origin/fleet/dyn-259-dyn253-recount", "t3/dyn-259-dyn253-recount", "6eb5697")
DYN236_REFS = ("origin/main", "main")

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
    dyn207 = read_checks(DYN207_CHECKS)
    dyn236 = read_checks(DYN236_CHECKS, DYN236_REFS)
    dyn253 = read_checks(DYN253_CHECKS, DYN253_REFS)
    dyn259 = read_checks(DYN259_CHECKS, DYN259_REFS)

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
    base_census = Counter(r["category"] for r in checks)

    def reference(label: str, rows: list[dict[str, str]], expected_rows: int) -> int:
        """Compare a published checks CSV read-only against this recount."""
        matched = sum(r["result"] == "MATCH" for r in rows)
        census = Counter(r["category"] for r in rows)
        expected = {r["description"]: r["expected"] for r in rows}
        check(label, "published checks rows", expected_rows, len(rows))
        check(label, "published matching rows", expected_rows, matched)
        check(label, "published mismatching rows", 0, len(rows) - matched)
        for category in sorted(base_census):
            check(label, f"published {category} checks", base_census[category], census.get(category, 0))
        aligned = [r for r in rows if r["description"] in base_expected]
        check(label, "published rows aligned by description with this recount", len(base_expected), len(aligned))
        check(
            label,
            "published aligned rows whose expected/observed differ from derived",
            0,
            sum(
                1
                for r in aligned
                if r["expected"] != base_expected[r["description"]]
                or r["observed"] != base_expected[r["description"]]
            ),
        )
        for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
            for metric, observed in (
                ("edge total", cause_totals.get(cause, 0)),
                ("parts with cause", len(cause_parts.get(cause, ()))),
                ("parts where primary", primaries.get(cause, 0)),
            ):
                published_value = expected.get(
                    f"published {cause} {metric}", expected.get(f"{cause} {metric}", "missing")
                )
                check(label, f"published {cause} {metric}", published_value, observed)
        return matched

    # ---- dyn-253 reference (read-only) ------------------------------------
    reference("dyn-253", dyn253, 1598)

    # ---- dyn-236 reference (read-only) ------------------------------------
    reference("dyn-236", dyn236, 1572)
    dyn207_match = sum(r["result"] == "MATCH" for r in dyn207)
    check("dyn-236", "dyn-207 published checks rows", 324, len(dyn207))
    check("dyn-236", "dyn-207 published matching rows", 324, dyn207_match)
    check("dyn-236", "dyn-207 published mismatching rows", 0, len(dyn207) - dyn207_match)

    # ---- dyn-259 reference (read-only, the target of this recount) -------
    dyn259_match = reference("dyn-259", dyn259, 1558)
    dyn253_match = sum(r["result"] == "MATCH" for r in dyn253)
    dyn236_match = sum(r["result"] == "MATCH" for r in dyn236)
    claims = {(r["category"], r["description"]): r for r in dyn259}
    for label, rows, matched in (
        ("dyn-253", dyn253, dyn253_match),
        ("dyn-236", dyn236, dyn236_match),
    ):
        check(
            "dyn-259",
            f"dyn-259 claimed {label} checks rows",
            len(rows),
            int(claims[(label, "published checks rows")]["expected"]),
        )
        check(
            "dyn-259",
            f"dyn-259 claimed {label} matching rows",
            matched,
            int(claims[(label, "published matching rows")]["expected"]),
        )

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
        f"dyn-259 recount: {len(checks)} checks, {len(failures)} mismatches; "
        f"{edge_matches} per-edge matches; dyn-253 {dyn253_match}/{len(dyn253)} MATCH; "
        f"dyn-236 {dyn236_match}/{len(dyn236)} MATCH; dyn-259 {dyn259_match}/{len(dyn259)} MATCH"
    )
    for r in failures:
        print(f"{r['check_id']} {r['description']}: expected {r['expected']}, observed {r['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
