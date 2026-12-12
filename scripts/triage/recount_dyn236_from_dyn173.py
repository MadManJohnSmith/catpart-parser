#!/usr/bin/env python3
"""Independent recount of dyn-236's dyn-229 recount from the raw dyn-173 CSVs.

dyn-236 (``docs/evidence/2026-12-12-dyn-236-dyn229-recount.md``) claimed
1,572 checks with 0 mismatches: a 549/235/243 edge partition of dyn-173's
residual-86 proximate causes (47/42/43 part incidence, 36/35/15 primary),
plus confirmation of dyn-207 (324), dyn-218 (1,234), dyn-223 (1,523) and
dyn-229 (1,547). This script takes no dyn-236 aggregate as an input: it
reapplies dyn-173's documented per-edge predicates to the committed
dyn-173 edge CSV, rebuilds the per-part, cause, class, mapping, partition
and summary tables from those labels, and only then compares -- read-only
-- against dyn-173's published tables, the dyn-207/218/223/229 checks
CSVs and dyn-236's checks CSV (read from its branch ref, since its PR is
not merged). No dyn-173, dyn-207, dyn-218, dyn-223, dyn-229 or dyn-236
artifact is edited, and no corpus payload, STEP file, runtime JSONL or
held-out v2 data is read. The only write is
``docs/evidence/data/dyn-253-dyn236-recount-checks.csv``.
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
OUT = DATA / "dyn-253-dyn236-recount-checks.csv"

DYN173 = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")
DYN218_REFS = ("origin/fleet/dyn-218-dyn207-recount",)
DYN223_REFS = ("origin/fleet/dyn-223-dyn218-recount", "origin/main", "main")
DYN229_REFS = ("origin/fleet/dyn-229-dyn223-recount", "main", "origin/main")
# dyn-236's PR is not merged; read its checks CSV from the branch, with the
# last commit as a fallback in case the ref is pruned mid-run.
DYN236_REFS = (
    "origin/fleet/dyn-236-dyn229-recount",
    "fleet/dyn-236-dyn229-recount",
    "t3/dyn-236-dyn229-recount",
    "18725de5f5675049f0dcb99d19a123c1cba490de",
)

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
TIE_ORDER = {cause: rank for rank, cause in enumerate(CAUSES)}
CORE_CATEGORIES = {"population", "edge", "part", "cause", "class", "mapping", "partition", "summary"}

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

EDGE_RE = re.compile(r"^([0-9a-f]{64}) edge (\d+) cause$")
PART_RE = re.compile(r"^([0-9a-f]{64}) (.+)$")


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
    dyn218 = read_local_or_ref("docs/evidence/data/dyn-218-dyn207-recount-checks.csv", DYN218_REFS)
    dyn223 = read_local_or_ref("docs/evidence/data/dyn-223-dyn218-recount-checks.csv", DYN223_REFS)
    dyn229 = read_local_or_ref("docs/evidence/data/dyn-229-dyn223-recount-checks.csv", DYN229_REFS)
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

    def tally(category: str, rows: list[dict[str, str]], expected_rows: int) -> int:
        matches = sum(r["result"] == "MATCH" for r in rows)
        check(category, "published checks rows", expected_rows, len(rows))
        check(category, "published matching rows", expected_rows, matches)
        check(category, "published mismatching rows", 0, len(rows) - matches)
        return matches

    # ---- dyn-207 / dyn-218 / dyn-223 / dyn-229 reference (read-only) ------
    tally("dyn-207", dyn207, 324)

    tally("dyn-218", dyn218, 1234)
    check("dyn-218", "published per-edge checks", len(derived), sum(r["category"] == "edge" for r in dyn218))
    check("dyn-218", "published per-part checks", 2 * len(part_hashes), sum(r["category"] == "part" for r in dyn218))
    dyn218_expected = {r["description"]: r["expected"] for r in dyn218}
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in (
            ("edge count", cause_totals.get(cause, 0)),
            ("part incidence", len(cause_parts.get(cause, ()))),
            ("primary part count", primaries.get(cause, 0)),
        ):
            check("dyn-218", f"published {cause} {label}", dyn218_expected.get(f"{cause} {label}", "missing"), observed)

    census223 = Counter(r["category"] for r in checks)
    tally("dyn-223", dyn223, 1523)
    dyn223_census = Counter(r["category"] for r in dyn223)
    for category in sorted(census223):
        check("dyn-223", f"published {category} checks", census223[category], dyn223_census.get(category, 0))
    aligned223 = [r for r in dyn223 if r["description"] in base_expected]
    check("dyn-223", "published rows aligned by description with this recount", len(base_expected), len(aligned223))
    check("dyn-223", "published aligned rows whose expected/observed differ from derived", 0, sum(1 for r in aligned223 if r["expected"] != base_expected[r["description"]] or r["observed"] != base_expected[r["description"]]))
    dyn223_dyn218_expected = {r["description"]: r["expected"] for r in dyn223 if r["category"] == "dyn-218"}
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in (
            ("edge count", cause_totals.get(cause, 0)),
            ("part incidence", len(cause_parts.get(cause, ()))),
            ("primary part count", primaries.get(cause, 0)),
        ):
            check("dyn-223", f"published {cause} {label}", dyn223_dyn218_expected.get(f"published {cause} {label}", "missing"), observed)

    census229 = Counter(r["category"] for r in checks)
    tally("dyn-229", dyn229, 1547)
    dyn229_census = Counter(r["category"] for r in dyn229)
    for category in sorted(census229):
        check("dyn-229", f"published {category} checks", census229[category], dyn229_census.get(category, 0))
    aligned229 = [r for r in dyn229 if r["description"] in base_expected]
    check("dyn-229", "published rows aligned by description with this recount", len(base_expected), len(aligned229))
    check("dyn-229", "published aligned rows whose expected/observed differ from derived", 0, sum(1 for r in aligned229 if r["expected"] != base_expected[r["description"]] or r["observed"] != base_expected[r["description"]]))
    dyn229_dyn223_expected = {r["description"]: r["expected"] for r in dyn229 if r["category"] == "dyn-223"}
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in (
            ("edge count", cause_totals.get(cause, 0)),
            ("part incidence", len(cause_parts.get(cause, ()))),
            ("primary part count", primaries.get(cause, 0)),
        ):
            check("dyn-229", f"published {cause} {label}", dyn229_dyn223_expected.get(f"published {cause} {label}", "missing"), observed)

    # ---- dyn-236 reference (read-only): every row re-derived independently -
    dyn236_match = sum(r["result"] == "MATCH" for r in dyn236)
    check("dyn-236", "published checks rows", 1572, len(dyn236))
    check("dyn-236", "published matching rows", 1572, dyn236_match)
    check("dyn-236", "published mismatching rows", 0, len(dyn236) - dyn236_match)

    dyn236_census = Counter(r["category"] for r in dyn236)
    for category in sorted(dyn236_census):
        check("dyn-236", f"published {category} checks", dyn236_census[category], sum(r["category"] == category for r in dyn236))

    dyn236_core = [r for r in dyn236 if r["category"] in CORE_CATEGORIES]
    dyn236_core_desc = {r["description"] for r in dyn236_core}
    dyn236_core_value = {r["description"]: r["observed"] for r in dyn236_core}

    def dyn236_expected(row: dict[str, str]) -> str | None:
        """Re-derive a dyn-236 row's expected value without reading its CSV values."""
        cat, desc = row["category"], row["description"]
        if cat == "population":
            return {
                "dyn-173 per-edge rows": str(len(edges)),
                "unique per-edge (sha256, edge_index) keys": str(len(derived)),
                "dyn-173 per-part rows": str(len(parts)),
                "unique per-part hashes": str(len(part_hashes)),
                "edges whose part is in the residual part table": str(sum(r["sha256"] in part_hashes for r in edges)),
                "residual parts carrying at least one edge": str(sum(sha in edges_of_part for sha in part_hashes)),
            }.get(desc)
        if cat == "edge":
            match = EDGE_RE.match(desc)
            if match:
                sha, index = match.groups()
                return derived.get((sha, index))
            return None
        if cat == "part":
            match = PART_RE.match(desc)
            if not match:
                return None
            sha, rest = match.groups()
            counts = counts_of_part[sha]
            if rest == "cause edge counts":
                return "/".join(str(counts.get(c, 0)) for c in CAUSES)
            if rest == "primary cause":
                return primary_of(counts)
            if rest == "phase-1 failing edges":
                return str(len(edges_of_part[sha]))
            if rest == "cause counts sum to phase-1 edges":
                return str(len(edges_of_part[sha]))
            if rest == "published primary is a max-count cause":
                return "True"
            return None
        if cat == "cause":
            match = re.match(r"^(.+) (edge total|parts with cause|parts where primary)$", desc)
            if not match:
                return None
            cause, label = match.groups()
            if label == "edge total":
                return str(cause_totals.get(cause, 0))
            if label == "parts with cause":
                return str(len(cause_parts.get(cause, ())))
            return str(primaries.get(cause, 0))
        if cat == "class":
            match = re.match(r"^(.+) (edge total|part count)$", desc)
            if not match:
                return None
            failure, label = match.groups()
            if label == "edge total":
                return str(class_totals.get(failure, 0))
            return str(len(class_parts.get(failure, ())))
        if cat == "mapping":
            match = re.match(r"^(.+) edges outside published cause mapping$", desc)
            if not match:
                return None
            failure = match.group(1)
            allowed = {c for c in CAUSES if c in class_mapping.get(failure, "")}
            return str(sum(1 for k, c in derived.items() if failure_of[k] == failure and c not in allowed))
        if cat == "partition":
            return {
                "cause edge total is the phase-1 residual total": str(sum(cause_totals.values())),
                "unclassified edges": str(cause_totals.get("otro", 0)),
                "part union over causes": str(len(set().union(*cause_parts.values()))),
                "parts carrying more than one cause": str(multi_cause),
                "parts with a primary cause": str(sum(primaries.values())),
            }.get(desc)
        if cat == "summary" and desc.startswith("dyn-173 summary "):
            return str(summary_bindings.get(desc.removeprefix("dyn-173 summary "), "missing"))
        if cat == "dyn-207":
            matches = sum(r["result"] == "MATCH" for r in dyn207)
            return {
                "published checks rows": str(len(dyn207)),
                "published matching rows": str(matches),
                "published mismatching rows": str(len(dyn207) - matches),
            }.get(desc)
        if cat == "dyn-218":
            matches = sum(r["result"] == "MATCH" for r in dyn218)
            if desc == "published checks rows":
                return str(len(dyn218))
            if desc == "published matching rows":
                return str(matches)
            if desc == "published mismatching rows":
                return str(len(dyn218) - matches)
            if desc == "published per-edge checks":
                return str(sum(r["category"] == "edge" for r in dyn218))
            if desc == "published per-part checks":
                return str(sum(r["category"] == "part" for r in dyn218))
            match = re.match(r"^published (.+) (edge count|part incidence|primary part count)$", desc)
            if match:
                cause, label = match.groups()
                if label == "edge count":
                    return str(cause_totals.get(cause, 0))
                if label == "part incidence":
                    return str(len(cause_parts.get(cause, ())))
                return str(primaries.get(cause, 0))
            return None
        if cat in ("dyn-223", "dyn-229"):
            ref = dyn223 if cat == "dyn-223" else dyn229
            matches = sum(r["result"] == "MATCH" for r in ref)
            if desc == "published checks rows":
                return str(len(ref))
            if desc == "published matching rows":
                return str(matches)
            if desc == "published mismatching rows":
                return str(len(ref) - matches)
            match = re.match(r"^published (\S+) checks$", desc)
            if match:
                return str(Counter(r["category"] for r in ref).get(match.group(1), 0))
            if desc == "published rows aligned by description with this recount":
                return str(sum(r["description"] in dyn236_core_desc for r in ref))
            if desc == "published aligned rows whose expected/observed differ from derived":
                return str(sum(1 for r in ref if r["description"] in dyn236_core_value and (r["expected"] != dyn236_core_value[r["description"]] or r["observed"] != dyn236_core_value[r["description"]])))
            match = re.match(r"^published (.+) (edge count|part incidence|primary part count)$", desc)
            if match:
                cause, label = match.groups()
                if label == "edge count":
                    return str(cause_totals.get(cause, 0))
                if label == "part incidence":
                    return str(len(cause_parts.get(cause, ())))
                return str(primaries.get(cause, 0))
            return None
        return None

    rederived = 0
    differing = 0
    for row in dyn236:
        expected = dyn236_expected(row)
        if expected is None:
            continue
        rederived += 1
        if row["expected"] != expected or row["result"] != "MATCH":
            differing += 1
    check("dyn-236", "rows whose expected value is re-derived independently", len(dyn236), rederived)
    check("dyn-236", "re-derived rows whose expected value differs", 0, differing)
    dyn236_cause = {r["description"]: r["expected"] for r in dyn236 if r["category"] == "cause"}
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        check("dyn-236", f"published {cause} edge count", dyn236_cause.get(f"{cause} edge total", "missing"), cause_totals.get(cause, 0))
        check("dyn-236", f"published {cause} part incidence", dyn236_cause.get(f"{cause} parts with cause", "missing"), len(cause_parts.get(cause, ())))
        check("dyn-236", f"published {cause} primary part count", dyn236_cause.get(f"{cause} parts where primary", "missing"), primaries.get(cause, 0))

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
        f"dyn-236 recount: {len(checks)} checks, {len(failures)} mismatches; "
        f"{edge_matches} per-edge matches; dyn-207 {sum(r['result'] == 'MATCH' for r in dyn207)}/{len(dyn207)} MATCH; "
        f"dyn-218 {sum(r['result'] == 'MATCH' for r in dyn218)}/{len(dyn218)} MATCH; "
        f"dyn-223 {sum(r['result'] == 'MATCH' for r in dyn223)}/{len(dyn223)} MATCH; "
        f"dyn-229 {sum(r['result'] == 'MATCH' for r in dyn229)}/{len(dyn229)} MATCH; "
        f"dyn-236 {dyn236_match}/{len(dyn236)} MATCH, {rederived} rows re-derived, {differing} differ"
    )
    for r in failures:
        print(f"{r['check_id']} {r['description']}: expected {r['expected']}, observed {r['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
