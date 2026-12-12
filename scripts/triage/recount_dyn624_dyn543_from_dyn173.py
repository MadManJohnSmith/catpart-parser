#!/usr/bin/env python3
"""dyn-624: independent recount of dyn-543's dyn-173 derivation.

Rebuilds dyn-173's proximate-cause partition edge by edge and part by part
from the five committed dyn-173 CSVs, aborting if any published edge label,
part row, cause row, class row or summary metric disagrees with the derived
predicate. Then the nested audit block of dyn-543's checks CSV is recomputed
from the committed dyn-369, dyn-345, dyn-309 and dyn-295 checks CSVs: the
dyn-369 block from dyn-369 itself, its dyn-345 block from dyn-345, its
dyn-309 block from dyn-309 and, one level deeper than dyn-543, dyn-309's
dyn-295 block from dyn-295. dyn-543's rows are only the claims compared
with the values derived here; none of its aggregates is an input.

Usage:
    python3 scripts/triage/recount_dyn624_dyn543_from_dyn173.py --build
    python3 scripts/triage/recount_dyn624_dyn543_from_dyn173.py --check
    python3 scripts/triage/recount_dyn624_dyn543_from_dyn173.py --selftest
"""

import collections
import csv
import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-624-dyn543-recount-checks.csv"

DYN173_EDGES = "dyn-173-dyn128-residual-edges.csv"
DYN173_PARTS = "dyn-173-dyn128-residual-parts.csv"
DYN173_CAUSES = "dyn-173-dyn128-residual-causes.csv"
DYN173_CLASSES = "dyn-173-dyn128-residual-classes.csv"
DYN173_SUMMARY = "dyn-173-dyn128-residual-summary.csv"

DYN543_CHECKS = "docs/evidence/data/dyn-543-dyn512-recount-checks.csv"
DYN543_REFS = ("origin/main", "main", "origin/fleet/dyn-543-dyn512-recount")
AUDIT_CHAIN = (
    "dyn-369-dyn345-recount-checks.csv",
    "dyn-345-dyn309-recount-checks.csv",
    "dyn-309-dyn295-recount-checks.csv",
    "dyn-295-dyn270-recount-checks.csv",
)
MAX_DEPTH = 3

CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
PRIMARY_PRIORITY = ("branch-bridge", "acondicionamiento", "busqueda")
CORE_CATEGORIES = (
    "population",
    "edge",
    "part",
    "cause",
    "class",
    "mapping",
    "partition",
    "summary",
)
SEARCH_CLASSES = ("newton-stalled", "spline-not-reached", "interpolation-singular")
TIGHT_ONLY_PAIRS = (
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
)
CONIC_BRANCHES = ("conic:ELLIPSE", "conic:LINE")


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_source(rel, refs=()):
    path = ROOT / rel
    if path.exists():
        return read_csv(path)
    for ref in refs:
        done = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"{ref}:{rel}"],
            capture_output=True,
            text=True,
        )
        if done.returncode == 0:
            return list(csv.DictReader(io.StringIO(done.stdout)))
    raise SystemExit(f"missing {rel} in the working tree and in refs {refs}")


def cause_of(edge):
    """dyn-173's documented operational proxy for one failing edge."""
    failure = edge["failure_class"]
    if failure in SEARCH_CLASSES:
        return "busqueda"
    if failure == "refinement-not-converged":
        if int(edge["spline_attempts"]) == 1 and edge["entity_pair"] in TIGHT_ONLY_PAIRS:
            return "acondicionamiento"
        if edge["analytic_branch"] in CONIC_BRANCHES:
            return "acondicionamiento"
        return "branch-bridge"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    return "otro"


def primary_cause(counter):
    top = max(counter[c] for c in PRIMARY_PRIORITY)
    if top == 0:
        return ""
    return next(c for c in PRIMARY_PRIORITY if counter[c] == top)


def derive_core(edges, parts, cause_rows, class_rows, summary_rows):
    """Rebuild every core check value from the five dyn-173 CSVs."""
    edge_cause = {(e["sha256"], e["edge_index"]): cause_of(e) for e in edges}
    published = {(e["sha256"], e["edge_index"]): e["proximate_cause"] for e in edges}
    if len(edge_cause) != len(edges):
        raise SystemExit("dyn-173 per-edge (sha256, edge_index) keys are not unique")
    bad = [key for key, cause in edge_cause.items() if published[key] != cause]
    if bad:
        raise SystemExit(
            f"dyn-173 edge labels disagree with the derived predicate: {len(bad)} rows"
        )

    by_part = collections.defaultdict(collections.Counter)
    for edge in edges:
        by_part[edge["sha256"]][edge_cause[(edge["sha256"], edge["edge_index"])]] += 1
    part_hashes = [p["sha256"] for p in parts]
    if len(set(part_hashes)) != len(part_hashes):
        raise SystemExit("dyn-173 per-part hashes are not unique")
    primary = {sha: primary_cause(by_part[sha]) for sha in part_hashes}

    cause_totals = collections.Counter(edge_cause.values())
    cause_parts = {c: sum(1 for sha in part_hashes if by_part[sha][c]) for c in CAUSES}
    cause_primary = {c: sum(1 for sha in part_hashes if primary[sha] == c) for c in CAUSES}
    class_edges = collections.Counter(e["failure_class"] for e in edges)
    class_parts = {
        fc: len({e["sha256"] for e in edges if e["failure_class"] == fc})
        for fc in class_edges
    }
    multiple = sum(
        1 for sha in part_hashes if sum(1 for c in PRIMARY_PRIORITY if by_part[sha][c]) > 1
    )
    overlap = sum(
        1 for p in parts if p["overlap_dyn134_far_part"] not in ("0", "", "False")
    )

    for part in parts:
        sha = part["sha256"]
        counter = by_part[sha]
        counts = [counter[c] for c in CAUSES]
        if counts != [int(part[f"cause_{c.replace('-', '_')}_edges"]) for c in CAUSES]:
            raise SystemExit(f"dyn-173 part cause counts disagree for {sha}")
        if primary[sha] != part["primary_cause"]:
            raise SystemExit(f"dyn-173 primary cause disagrees for {sha}")
        if sum(counts) != int(part["phase1_fail_edges"]):
            raise SystemExit(f"dyn-173 phase-1 edge total disagrees for {sha}")
    for row in cause_rows:
        cause = row["proximate_cause"]
        if int(row["edges"]) != cause_totals[cause]:
            raise SystemExit(f"dyn-173 cause edges disagree for {cause}")
        if int(row["parts_with_cause"]) != cause_parts[cause]:
            raise SystemExit(f"dyn-173 cause parts disagree for {cause}")
        if int(row["parts_primary"]) != cause_primary[cause]:
            raise SystemExit(f"dyn-173 cause primary disagree for {cause}")
    for row in class_rows:
        failure = row["failure_class"]
        if int(row["edges"]) != class_edges[failure]:
            raise SystemExit(f"dyn-173 class edges disagree for {failure}")
        if int(row["parts"]) != class_parts[failure]:
            raise SystemExit(f"dyn-173 class parts disagree for {failure}")

    summary = {
        "residual_edge_spline_parts": len(parts),
        "phase1_edges_residual_parts": len(edges),
        "cause_branch_bridge_edges": cause_totals["branch-bridge"],
        "cause_acondicionamiento_edges": cause_totals["acondicionamiento"],
        "cause_busqueda_edges": cause_totals["busqueda"],
        "cause_otro_edges": cause_totals["otro"],
        "parts_primary_branch_bridge": cause_primary["branch-bridge"],
        "parts_primary_acondicionamiento": cause_primary["acondicionamiento"],
        "parts_primary_busqueda": cause_primary["busqueda"],
        "parts_with_branch_bridge": cause_parts["branch-bridge"],
        "parts_with_acondicionamiento": cause_parts["acondicionamiento"],
        "parts_with_busqueda": cause_parts["busqueda"],
        "parts_with_multiple_causes": multiple,
        "overlap_residual_dyn134_far_parts": overlap,
    }
    published_summary = {row["metric"]: int(row["value"]) for row in summary_rows}
    for metric, value in summary.items():
        if published_summary.get(metric) != value:
            raise SystemExit(f"dyn-173 summary disagrees for {metric}")

    core = {
        "dyn-173 per-edge rows": len(edges),
        "unique per-edge (sha256, edge_index) keys": len(edge_cause),
        "dyn-173 per-part rows": len(parts),
        "unique per-part hashes": len(set(part_hashes)),
        "edges whose part is in the residual part table": sum(
            1 for e in edges if e["sha256"] in set(part_hashes)
        ),
        "residual parts carrying at least one edge": sum(
            1 for sha in part_hashes if by_part[sha]
        ),
    }
    for edge in edges:
        key = (edge["sha256"], edge["edge_index"])
        core[f"{key[0]} edge {key[1]} cause"] = edge_cause[key]
    for sha in part_hashes:
        counter = by_part[sha]
        total = sum(counter[c] for c in CAUSES)
        core[f"{sha} cause edge counts"] = "/".join(str(counter[c]) for c in CAUSES)
        core[f"{sha} primary cause"] = primary[sha]
        core[f"{sha} phase-1 failing edges"] = total
        core[f"{sha} cause counts sum to phase-1 edges"] = total
        core[f"{sha} published primary is a max-count cause"] = (
            str(counter[primary[sha]] == max(counter[c] for c in PRIMARY_PRIORITY))
            if primary[sha]
            else "False"
        )
    for cause in CAUSES:
        core[f"{cause} edge total"] = cause_totals[cause]
        core[f"{cause} parts with cause"] = cause_parts[cause]
        core[f"{cause} parts where primary"] = cause_primary[cause]
    for row in class_rows:
        failure = row["failure_class"]
        allowed = {c for c in CAUSES if c in row["cause_mapping"]}
        core[f"{failure} edge total"] = class_edges[failure]
        core[f"{failure} part count"] = class_parts[failure]
        core[f"{failure} edges outside published cause mapping"] = sum(
            1
            for e in edges
            if e["failure_class"] == failure
            and edge_cause[(e["sha256"], e["edge_index"])] not in allowed
        )
    core["cause edge total is the phase-1 residual total"] = sum(cause_totals.values())
    core["unclassified edges"] = cause_totals["otro"]
    core["part union over causes"] = sum(
        1 for sha in part_hashes if any(by_part[sha][c] for c in PRIMARY_PRIORITY)
    )
    core["parts carrying more than one cause"] = multiple
    core["parts with a primary cause"] = sum(1 for sha in part_hashes if primary[sha])
    for metric, value in summary.items():
        core[f"dyn-173 summary {metric}"] = value
    return core


def audit_label(filename):
    """The immediate audit child named by a checks CSV, e.g. dyn-295 for dyn-309."""
    target = Path(filename).stem.split("-")[2]
    return f"dyn-{target[3:]}"


def block_stats(rows, filename, depth, core, chain):
    """Recompute the block that describes one checks CSV, one level at a time."""
    stats = {
        "checks rows": len(rows),
        "matching rows": sum(1 for r in rows if r["result"] == "MATCH"),
        "mismatching rows": sum(1 for r in rows if r["result"] != "MATCH"),
        "rows whose expected equals observed": sum(
            1 for r in rows if r["expected"] == r["observed"]
        ),
    }
    categories = collections.Counter(r["category"] for r in rows)
    for category in CORE_CATEGORIES:
        stats[f"{category} checks"] = categories[category]
    nested = sorted(set(categories) - set(CORE_CATEGORIES))
    stats["check id sequence is contiguous"] = f"{rows[0]['check_id']}..{rows[-1]['check_id']}"
    stats["core rows aligned by description with this recount"] = sum(
        1 for r in rows if r["category"] in CORE_CATEGORIES and r["description"] in core
    )
    stats["core rows whose expected/observed differ from derived"] = sum(
        1
        for r in rows
        if r["category"] in CORE_CATEGORIES
        and r["description"] in core
        and r["expected"] != str(core[r["description"]])
    )
    stats["partition branch-bridge edges"] = core["branch-bridge edge total"]
    stats["partition acondicionamiento edges"] = core["acondicionamiento edge total"]
    stats["partition busqueda edges"] = core["busqueda edge total"]
    audit = audit_label(filename)
    for label in nested:
        stats[f"{label} checks"] = categories[label]
        label_rows = [r for r in rows if r["category"] == label]
        if depth >= MAX_DEPTH:
            aligned = len(label_rows)
            differ = sum(1 for r in label_rows if r["expected"] != r["observed"])
        else:
            if label != audit:
                raise SystemExit(f"{filename}: unexpected nested category {label}")
            child = block_stats(chain[depth + 1], AUDIT_CHAIN[depth + 1], depth + 1, core, chain)
            aligned = sum(1 for r in label_rows if r["description"] in child)
            differ = sum(
                1
                for r in label_rows
                if r["description"] in child
                and r["expected"] != str(child[r["description"]])
            )
        kind = "audit" if label == audit else "reference"
        stats[f"{label} {kind} rows aligned"] = aligned
        stats[f"{label} {kind} rows whose expected/observed differ"] = differ
    return stats


def build_checks():
    edges = read_csv(DATA / DYN173_EDGES)
    parts = read_csv(DATA / DYN173_PARTS)
    core = derive_core(
        edges,
        parts,
        read_csv(DATA / DYN173_CAUSES),
        read_csv(DATA / DYN173_CLASSES),
        read_csv(DATA / DYN173_SUMMARY),
    )
    dyn543 = read_source(DYN543_CHECKS, DYN543_REFS)
    chain = [read_source(f"docs/evidence/data/{name}", ("main",)) for name in AUDIT_CHAIN]
    audit = block_stats(chain[0], AUDIT_CHAIN[0], 0, core, chain)
    checks = []
    for index, row in enumerate(dyn543, 1):
        derived = audit if row["category"] == "dyn-369" else core
        expected = derived.get(row["description"])
        if expected is None:
            raise SystemExit(f"no derivation for {row['check_id']}: {row['description']}")
        expected = str(expected)
        checks.append(
            {
                "check_id": f"R{index:04d}",
                "category": row["category"],
                "description": row["description"],
                "expected": expected,
                "observed": row["observed"],
                "result": "MATCH" if expected == row["observed"] else "MISMATCH",
            }
        )
    return checks


def compare_rows(committed_rows, expected_rows):
    failures = []
    if len(committed_rows) != len(expected_rows):
        failures.append(f"row count {len(committed_rows)} != {len(expected_rows)}")
    for committed, fresh in zip(committed_rows, expected_rows):
        if committed != fresh:
            failures.append(f"{committed.get('check_id', '?')} differs from a fresh derivation")
    mismatches = sum(1 for row in expected_rows if row["result"] != "MATCH")
    if mismatches:
        failures.append(f"{mismatches} rows do not match dyn-543")
    return failures


def write_checks(checks):
    with open(OUT, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
        )
        writer.writeheader()
        writer.writerows(checks)
    mismatches = sum(1 for c in checks if c["result"] != "MATCH")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(checks)} checks, {mismatches} mismatches")


def check_checks():
    expected_rows = build_checks()
    failures = compare_rows(read_csv(OUT), expected_rows)
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(f"OK: {len(expected_rows)} checks, 0 mismatches, {OUT.relative_to(ROOT)} agrees")
    return 0


def selftest():
    def edge(failure, attempts="1", pair="PLANE|PLANE", branch="none"):
        return {
            "failure_class": failure,
            "spline_attempts": attempts,
            "entity_pair": pair,
            "analytic_branch": branch,
        }

    cases = [
        (edge("newton-stalled"), "busqueda"),
        (edge("spline-not-reached"), "busqueda"),
        (edge("interpolation-singular"), "busqueda"),
        (edge("refinement-not-converged", pair="CYLINDRICAL_SURFACE|PLANE"), "acondicionamiento"),
        (
            edge("refinement-not-converged", pair="CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE"),
            "acondicionamiento",
        ),
        (
            edge("refinement-not-converged", attempts="2", pair="CYLINDRICAL_SURFACE|PLANE"),
            "branch-bridge",
        ),
        (edge("refinement-not-converged", branch="conic:ELLIPSE"), "acondicionamiento"),
        (edge("refinement-not-converged", branch="conic:LINE", attempts="2"), "acondicionamiento"),
        (edge("refinement-not-converged"), "branch-bridge"),
        (edge("refinement-stagnated"), "branch-bridge"),
        (edge("unexpected-class"), "otro"),
    ]
    for case, wanted in cases:
        got = cause_of(case)
        if got != wanted:
            print(f"FAIL: {case} -> {got}, wanted {wanted}")
            return 1
    counter = collections.Counter({"branch-bridge": 2, "acondicionamiento": 2, "busqueda": 1})
    if primary_cause(counter) != "branch-bridge":
        print("FAIL: tie-break priority")
        return 1
    good = [{"check_id": "R0001", "result": "MATCH"}]
    corrupted = [dict(good[0], result="MISMATCH")]
    if compare_rows(good, good) or not compare_rows(good, corrupted):
        print("FAIL: corrupted row is not detected")
        return 1
    print(f"OK: {len(cases) + 2} selftest cases")
    return 0


def main(argv):
    if len(argv) != 2 or argv[1] not in ("--build", "--check", "--selftest"):
        print(__doc__.strip())
        return 2
    if argv[1] == "--build":
        write_checks(build_checks())
        return 0
    if argv[1] == "--check":
        return check_checks()
    return selftest()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
