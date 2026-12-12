#!/usr/bin/env python3
"""dyn-731: independent recount of dyn-719's recount of dyn-705.

Re-derives dyn-173's proximate-cause partition from the five committed
dyn-173 CSVs -- every edge label, every per-part row, every cause and class
row and the summary metrics that follow from them -- and aborts if any
published label, row or metric disagrees with the derived predicate. It then
rebuilds the nested dyn-369 -> dyn-345 -> dyn-309 -> dyn-295 audit block from
the committed checks CSVs, one level at a time, without reading any dyn-719
aggregate as an input.

dyn-719's checks CSV supplies only the claims (descriptions and observed
values) compared with these derivations. No dyn-719 or dyn-731 artifact is
edited, and no corpus payload, STEP file, runtime JSONL or held-out v2 data
is read.

Usage:
    python3 scripts/triage/recount_dyn731_dyn719_from_dyn173.py --build
    python3 scripts/triage/recount_dyn731_dyn719_from_dyn173.py --check
    python3 scripts/triage/recount_dyn731_dyn719_from_dyn173.py --selftest
"""

import collections
import csv
import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-731-dyn719-recount-checks.csv"

DYN173_EDGES = "dyn-173-dyn128-residual-edges.csv"
DYN173_PARTS = "dyn-173-dyn128-residual-parts.csv"
DYN173_CAUSES = "dyn-173-dyn128-residual-causes.csv"
DYN173_CLASSES = "dyn-173-dyn128-residual-classes.csv"
DYN173_SUMMARY = "dyn-173-dyn128-residual-summary.csv"

DYN719_CHECKS = "docs/evidence/data/dyn-719-dyn705-recount-checks.csv"
DYN719_REFS = ("origin/fleet/dyn-719-dyn705-recount", "main")
CHAIN = (
    "dyn-369-dyn345-recount-checks.csv",
    "dyn-345-dyn309-recount-checks.csv",
    "dyn-309-dyn295-recount-checks.csv",
    "dyn-295-dyn270-recount-checks.csv",
)
MAX_LEVEL = 3
AUDIT_CATEGORY = "dyn-369"

CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
PRIMARY_CAUSES = ("branch-bridge", "acondicionamiento", "busqueda")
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
REJECTED_CONICS = ("conic:ELLIPSE", "conic:LINE")


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_claim_source(rel, refs=()):
    """Read the working tree copy, else the first git ref that has it."""
    path = ROOT / rel
    if path.exists():
        return read_csv(path)
    for ref in refs:
        shown = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"{ref}:{rel}"],
            capture_output=True,
            text=True,
        )
        if shown.returncode == 0:
            return list(csv.DictReader(io.StringIO(shown.stdout)))
    raise SystemExit(f"missing {rel} in the working tree and in refs {refs}")


def cause_of(edge):
    """dyn-173's documented operational proxy for one failing edge."""
    failure = edge["failure_class"]
    if failure in SEARCH_CLASSES:
        return "busqueda"
    if failure == "refinement-not-converged":
        tight_only = (
            int(edge["spline_attempts"]) == 1
            and edge["entity_pair"] in TIGHT_ONLY_PAIRS
        )
        if tight_only or edge["analytic_branch"] in REJECTED_CONICS:
            return "acondicionamiento"
        return "branch-bridge"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    return "otro"


def primary_cause(counter):
    """Most frequent cause, ties broken branch-bridge > acondicionamiento > busqueda."""
    top = max(counter[cause] for cause in PRIMARY_CAUSES)
    if top == 0:
        return ""
    return next(cause for cause in PRIMARY_CAUSES if counter[cause] == top)


def derive_dyn173(edges, parts, cause_rows, class_rows, summary_rows):
    """Recompute the partition from the raw dyn-173 CSVs, validating each layer."""
    edge_labels = {}
    for edge in edges:
        key = (edge["sha256"], edge["edge_index"])
        require(key not in edge_labels, f"dyn-173 per-edge key repeats: {key}")
        edge_labels[key] = cause_of(edge)
    published_labels = {
        (edge["sha256"], edge["edge_index"]): edge["proximate_cause"] for edge in edges
    }
    disagreeing = sum(
        1 for key, cause in edge_labels.items() if published_labels[key] != cause
    )
    require(
        disagreeing == 0,
        f"dyn-173 edge labels disagree with the derived predicate: {disagreeing} rows",
    )

    part_hashes = [part["sha256"] for part in parts]
    require(
        len(set(part_hashes)) == len(part_hashes),
        "dyn-173 per-part hashes are not unique",
    )
    per_part = collections.defaultdict(collections.Counter)
    for edge in edges:
        per_part[edge["sha256"]][edge_labels[(edge["sha256"], edge["edge_index"])]] += 1
    primary = {sha: primary_cause(per_part[sha]) for sha in part_hashes}

    for part in parts:
        sha = part["sha256"]
        counter = per_part[sha]
        for cause in CAUSES:
            column = f"cause_{cause.replace('-', '_')}_edges"
            require(
                int(part[column]) == counter[cause],
                f"dyn-173 part cause count disagrees for {sha}: {cause}",
            )
        require(
            primary[sha] == part["primary_cause"],
            f"dyn-173 primary cause disagrees for {sha}",
        )
        require(
            sum(counter.values()) == int(part["phase1_fail_edges"]),
            f"dyn-173 phase-1 edge total disagrees for {sha}",
        )

    cause_edges = collections.Counter(edge_labels.values())
    cause_parts = {
        cause: sum(1 for sha in part_hashes if per_part[sha][cause]) for cause in CAUSES
    }
    cause_primary = {
        cause: sum(1 for sha in part_hashes if primary[sha] == cause) for cause in CAUSES
    }
    for row in cause_rows:
        cause = row["proximate_cause"]
        require(
            int(row["edges"]) == cause_edges[cause],
            f"dyn-173 cause edges disagree for {cause}",
        )
        require(
            int(row["parts_with_cause"]) == cause_parts[cause],
            f"dyn-173 cause parts disagree for {cause}",
        )
        require(
            int(row["parts_primary"]) == cause_primary[cause],
            f"dyn-173 cause primary disagree for {cause}",
        )

    class_edges = collections.Counter(edge["failure_class"] for edge in edges)
    class_parts = {
        failure: len({edge["sha256"] for edge in edges if edge["failure_class"] == failure})
        for failure in class_edges
    }
    for row in class_rows:
        failure = row["failure_class"]
        require(
            int(row["edges"]) == class_edges[failure],
            f"dyn-173 class edges disagree for {failure}",
        )
        require(
            int(row["parts"]) == class_parts[failure],
            f"dyn-173 class parts disagree for {failure}",
        )

    multiple = sum(
        1
        for sha in part_hashes
        if sum(1 for cause in PRIMARY_CAUSES if per_part[sha][cause]) > 1
    )
    overlap = sum(
        1 for part in parts if part["overlap_dyn134_far_part"] not in ("0", "", "False")
    )
    summary = {
        "residual_edge_spline_parts": len(parts),
        "phase1_edges_residual_parts": len(edges),
        "cause_branch_bridge_edges": cause_edges["branch-bridge"],
        "cause_acondicionamiento_edges": cause_edges["acondicionamiento"],
        "cause_busqueda_edges": cause_edges["busqueda"],
        "cause_otro_edges": cause_edges["otro"],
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
        require(
            published_summary.get(metric) == value,
            f"dyn-173 summary disagrees for {metric}",
        )

    core = {
        "dyn-173 per-edge rows": len(edges),
        "unique per-edge (sha256, edge_index) keys": len(edge_labels),
        "dyn-173 per-part rows": len(parts),
        "unique per-part hashes": len(set(part_hashes)),
        "edges whose part is in the residual part table": sum(
            1 for edge in edges if edge["sha256"] in set(part_hashes)
        ),
        "residual parts carrying at least one edge": sum(
            1 for sha in part_hashes if per_part[sha]
        ),
    }
    for edge in edges:
        key = (edge["sha256"], edge["edge_index"])
        core[f"{key[0]} edge {key[1]} cause"] = edge_labels[key]
    for sha in part_hashes:
        counter = per_part[sha]
        total = sum(counter[cause] for cause in CAUSES)
        core[f"{sha} cause edge counts"] = "/".join(
            str(counter[cause]) for cause in CAUSES
        )
        core[f"{sha} primary cause"] = primary[sha]
        core[f"{sha} phase-1 failing edges"] = total
        core[f"{sha} cause counts sum to phase-1 edges"] = total
        core[f"{sha} published primary is a max-count cause"] = (
            str(counter[primary[sha]] == max(counter[cause] for cause in PRIMARY_CAUSES))
            if primary[sha]
            else "False"
        )
    for cause in CAUSES:
        core[f"{cause} edge total"] = cause_edges[cause]
        core[f"{cause} parts with cause"] = cause_parts[cause]
        core[f"{cause} parts where primary"] = cause_primary[cause]
    for row in class_rows:
        failure = row["failure_class"]
        allowed = {cause for cause in CAUSES if cause in row["cause_mapping"]}
        core[f"{failure} edge total"] = class_edges[failure]
        core[f"{failure} part count"] = class_parts[failure]
        core[f"{failure} edges outside published cause mapping"] = sum(
            1
            for edge in edges
            if edge["failure_class"] == failure
            and edge_labels[(edge["sha256"], edge["edge_index"])] not in allowed
        )
    core["cause edge total is the phase-1 residual total"] = sum(cause_edges.values())
    core["unclassified edges"] = cause_edges["otro"]
    core["part union over causes"] = sum(
        1
        for sha in part_hashes
        if any(per_part[sha][cause] for cause in PRIMARY_CAUSES)
    )
    core["parts carrying more than one cause"] = multiple
    core["parts with a primary cause"] = sum(1 for sha in part_hashes if primary[sha])
    for metric, value in summary.items():
        core[f"dyn-173 summary {metric}"] = value
    return core


def audit_child(filename):
    """The immediate audit child a checks CSV describes, e.g. dyn-295 for dyn-309."""
    target = Path(filename).stem.split("-")[2]
    return f"dyn-{target[3:]}"


def check_block(rows, filename, level, core, chain):
    """Summarize one checks CSV, recursing into its audit child while possible."""
    require(rows, f"{filename}: empty checks CSV")
    ids = [row["check_id"] for row in rows]
    numbers = [int(check_id[1:]) for check_id in ids]
    require(
        len({check_id[0] for check_id in ids}) == 1
        and numbers == list(range(numbers[0], numbers[0] + len(ids))),
        f"{filename}: check ids are not contiguous",
    )
    stats = {
        "checks rows": len(rows),
        "matching rows": sum(1 for row in rows if row["result"] == "MATCH"),
        "mismatching rows": sum(1 for row in rows if row["result"] != "MATCH"),
        "rows whose expected equals observed": sum(
            1 for row in rows if row["expected"] == row["observed"]
        ),
        "check id sequence is contiguous": f"{ids[0]}..{ids[-1]}",
        "core rows aligned by description with this recount": sum(
            1
            for row in rows
            if row["category"] in CORE_CATEGORIES and row["description"] in core
        ),
        "core rows whose expected/observed differ from derived": sum(
            1
            for row in rows
            if row["category"] in CORE_CATEGORIES
            and row["description"] in core
            and row["expected"] != str(core[row["description"]])
        ),
        "partition branch-bridge edges": core["branch-bridge edge total"],
        "partition acondicionamiento edges": core["acondicionamiento edge total"],
        "partition busqueda edges": core["busqueda edge total"],
    }
    categories = collections.Counter(row["category"] for row in rows)
    for category in CORE_CATEGORIES:
        stats[f"{category} checks"] = categories[category]
    audit = audit_child(filename)
    for label in sorted(set(categories) - set(CORE_CATEGORIES)):
        stats[f"{label} checks"] = categories[label]
        label_rows = [row for row in rows if row["category"] == label]
        if level >= MAX_LEVEL:
            differ = sum(1 for row in label_rows if row["expected"] != row["observed"])
            aligned = len(label_rows) - differ
        else:
            require(
                label == audit,
                f"{filename}: unexpected nested category {label}",
            )
            child = check_block(chain[level + 1], CHAIN[level + 1], level + 1, core, chain)
            aligned = sum(1 for row in label_rows if row["description"] in child)
            differ = sum(
                1
                for row in label_rows
                if row["description"] in child
                and row["expected"] != str(child[row["description"]])
            )
        kind = "audit" if label == audit else "reference"
        stats[f"{label} {kind} rows aligned"] = aligned
        stats[f"{label} {kind} rows whose expected/observed differ"] = differ
    return stats


def build_checks():
    core = derive_dyn173(
        read_csv(DATA / DYN173_EDGES),
        read_csv(DATA / DYN173_PARTS),
        read_csv(DATA / DYN173_CAUSES),
        read_csv(DATA / DYN173_CLASSES),
        read_csv(DATA / DYN173_SUMMARY),
    )
    chain = [read_csv(DATA / name) for name in CHAIN]
    nested = check_block(chain[0], CHAIN[0], 0, core, chain)
    dyn719 = read_claim_source(DYN719_CHECKS, DYN719_REFS)
    checks = []
    for index, row in enumerate(dyn719, 1):
        derived = nested if row["category"] == AUDIT_CATEGORY else core
        require(
            row["description"] in derived,
            f"no derivation for {row['check_id']}: {row['description']}",
        )
        expected = str(derived[row["description"]])
        result = (
            "MATCH"
            if expected == row["observed"] and expected == row["expected"]
            else "MISMATCH"
        )
        checks.append(
            {
                "check_id": f"R{index:04d}",
                "category": row["category"],
                "description": row["description"],
                "expected": expected,
                "observed": row["observed"],
                "result": result,
            }
        )
    return checks


def compare_rows(committed_rows, expected_rows):
    failures = []
    if len(committed_rows) != len(expected_rows):
        failures.append(f"row count {len(committed_rows)} != {len(expected_rows)}")
    for committed, fresh in zip(committed_rows, expected_rows):
        if committed != fresh:
            failures.append(
                f"{committed.get('check_id', '?')} differs from a fresh derivation"
            )
    mismatches = sum(1 for row in expected_rows if row["result"] != "MATCH")
    if mismatches:
        failures.append(f"{mismatches} rows disagree with dyn-719")
    return failures


def write_checks(checks):
    with open(OUT, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "check_id",
                "category",
                "description",
                "expected",
                "observed",
                "result",
            ],
        )
        writer.writeheader()
        writer.writerows(checks)
    mismatches = sum(1 for check in checks if check["result"] != "MATCH")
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
        (edge("refinement-not-converged", pair="PLANE|CYLINDRICAL_SURFACE"), "acondicionamiento"),
        (
            edge("refinement-not-converged", pair="CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE"),
            "acondicionamiento",
        ),
        (
            edge("refinement-not-converged", attempts="2", pair="CYLINDRICAL_SURFACE|PLANE"),
            "branch-bridge",
        ),
        (edge("refinement-not-converged", branch="conic:ELLIPSE", attempts="2"), "acondicionamiento"),
        (edge("refinement-not-converged", branch="conic:LINE", attempts="3"), "acondicionamiento"),
        (edge("refinement-not-converged"), "branch-bridge"),
        (edge("refinement-stagnated"), "branch-bridge"),
        (edge("unexpected-class"), "otro"),
    ]
    for case, wanted in cases:
        got = cause_of(case)
        if got != wanted:
            print(f"FAIL: {case} -> {got}, wanted {wanted}")
            return 1
    ties = collections.Counter({"branch-bridge": 2, "acondicionamiento": 2, "busqueda": 1})
    if primary_cause(ties) != "branch-bridge":
        print("FAIL: tie-break priority")
        return 1
    if primary_cause(collections.Counter({"busqueda": 2, "acondicionamiento": 2})) != "acondicionamiento":
        print("FAIL: second tie-break priority")
        return 1
    good = [{"check_id": "R0001", "result": "MATCH"}]
    corrupted = [dict(good[0], result="MISMATCH")]
    if compare_rows(good, good) or not compare_rows(good, corrupted):
        print("FAIL: corrupted row is not detected")
        return 1
    print(f"OK: {len(cases) + 3} selftest cases")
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
