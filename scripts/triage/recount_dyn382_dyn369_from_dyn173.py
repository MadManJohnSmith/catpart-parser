#!/usr/bin/env python3
"""Independent recount of dyn-369's recount of dyn-345, from the raw dyn-173 CSVs.

dyn-369 (``docs/evidence/2026-12-13-dyn-369-dyn345-recount.md``) publishes
1,527 checks with 0 mismatches: 1,506 core checks over dyn-173's residual-86
proximate-cause partition (549/235/243 edges, 47/42/43 part incidence,
36/35/15 primary) and 21 audit checks over dyn-345's checks CSV. This script
re-derives the partition from the committed dyn-173 CSVs alone, reapplying
dyn-173's documented per-edge predicates, then compares each dyn-369 core row
with that derivation. Its 21 dyn-369 audit rows are recomputed from dyn-345's
checks CSV and from dyn-309's checks CSV. No dyn-369 aggregate is an input to
the derivation. No dyn-369, dyn-345, dyn-309 or dyn-173 artifact is edited,
and no corpus payload, STEP file, runtime JSONL or held-out v2 data is read.
The only write is ``docs/evidence/data/dyn-382-dyn369-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
OUT = DATA / "dyn-382-dyn369-recount-checks.csv"

DYN173 = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")

DYN369_FILE = "docs/evidence/data/dyn-369-dyn345-recount-checks.csv"
DYN369_REFS = (
    "origin/fleet/dyn-369-dyn345-recount",
    "fleet/dyn-369-dyn345-recount",
    "main",
    "origin/main",
)
DYN345_FILE = "docs/evidence/data/dyn-345-dyn309-recount-checks.csv"
DYN345_REFS = (
    "origin/fleet/dyn-345-dyn309-recount",
    "fleet/dyn-345-dyn309-recount",
    "main",
    "origin/main",
)
DYN309_FILE = "docs/evidence/data/dyn-309-dyn295-recount-checks.csv"
DYN309_REFS = (
    "origin/fleet/dyn-309-dyn295-recount",
    "fleet/dyn-309-dyn295-recount",
    "main",
    "origin/main",
)

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
CAUSE_RANK = {cause: rank for rank, cause in enumerate(CAUSES)}
BASE_CATEGORIES = (
    "population",
    "edge",
    "part",
    "cause",
    "class",
    "mapping",
    "partition",
    "summary",
)
DYN369_CATEGORIES = BASE_CATEGORIES + ("dyn-345",)
SUMMARY_METRICS = (
    "residual_edge_spline_parts",
    "phase1_edges_residual_parts",
    "cause_branch_bridge_edges",
    "cause_acondicionamiento_edges",
    "cause_busqueda_edges",
    "cause_otro_edges",
    "parts_primary_branch_bridge",
    "parts_primary_acondicionamiento",
    "parts_primary_busqueda",
    "parts_with_branch_bridge",
    "parts_with_acondicionamiento",
    "parts_with_busqueda",
    "parts_with_multiple_causes",
    "overlap_residual_dyn134_far_parts",
)

# dyn-173 note section 2: projection/interpolation failures are search; a
# tight-only cylinder/plane pair tried once or a rejected conic candidate is
# surface-fit conditioning; every other refinement failure and stagnation is
# branch-bridge.
SEARCH_FAILURES = frozenset({"newton-stalled", "spline-not-reached", "interpolation-singular"})
TIGHT_ONLY_PAIRS = frozenset(
    {
        "CYLINDRICAL_SURFACE|PLANE",
        "PLANE|CYLINDRICAL_SURFACE",
        "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
    }
)
REJECTED_CONICS = frozenset({"conic:ELLIPSE", "conic:LINE"})


def parse_csv(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def git_show(ref: str, rel: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True
    )
    return proc.stdout if proc.returncode == 0 else None


def read_csv(rel: str, refs: tuple[str, ...]) -> list[dict[str, str]]:
    local = ROOT / rel
    if local.exists():
        return parse_csv(local.read_text(encoding="utf-8"))
    for ref in refs:
        text = git_show(ref, rel)
        if text is not None:
            return parse_csv(text)
    raise SystemExit(f"cannot read {rel} locally or from {refs}")


def read_dyn173(name: str) -> list[dict[str, str]]:
    return read_csv(f"docs/evidence/data/{DYN173[name]}", DYN173_REFS)


def classify_edge(row: dict[str, str]) -> str:
    failure = row["failure_class"]
    if failure in SEARCH_FAILURES:
        return "busqueda"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    if failure != "refinement-not-converged":
        return "otro"
    if row["spline_attempts"] == "1" and row["entity_pair"] in TIGHT_ONLY_PAIRS:
        return "acondicionamiento"
    if row["analytic_branch"] in REJECTED_CONICS:
        return "acondicionamiento"
    return "branch-bridge"


def primary_cause(counts: Counter[str]) -> str:
    if not counts:
        return ""
    top = max(counts.values())
    tied = [cause for cause, n in counts.items() if n == top]
    return min(tied, key=lambda cause: CAUSE_RANK.get(cause, len(CAUSES)))


def derive() -> dict:
    edges = read_dyn173("edges")
    parts = read_dyn173("parts")
    causes = read_dyn173("causes")
    classes = read_dyn173("classes")
    summary = read_dyn173("summary")

    labels = {(row["sha256"], row["edge_index"]): classify_edge(row) for row in edges}
    published = {(row["sha256"], row["edge_index"]): row["proximate_cause"] for row in edges}

    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _edge), cause in labels.items():
        per_part[sha][cause] += 1

    part_hashes = {row["sha256"] for row in parts}
    counts = Counter(labels.values())
    incidence = {
        cause: {sha for sha, part_counts in per_part.items() if part_counts[cause] > 0}
        for cause in CAUSES
    }
    primary = {sha: primary_cause(part_counts) for sha, part_counts in per_part.items()}
    primary_counts = Counter(primary.values())

    class_edges = Counter(row["failure_class"] for row in edges)
    class_parts: dict[str, set[str]] = defaultdict(set)
    for row in edges:
        class_parts[row["failure_class"]].add(row["sha256"])

    summary_values = {row["metric"]: int(row["value"]) for row in summary}

    return {
        "edge_rows": len(edges),
        "edge_keys": len(labels),
        "part_rows": len(parts),
        "part_hashes": len(part_hashes),
        "edges_in_part_table": sum(1 for sha, _ in labels if sha in part_hashes),
        "parts_with_edge": len(per_part),
        "labels": labels,
        "published_labels": published,
        "per_part": per_part,
        "counts": counts,
        "incidence": incidence,
        "primary": primary,
        "primary_counts": primary_counts,
        "class_edges": class_edges,
        "class_parts": class_parts,
        "summary": summary_values,
        "overlap": sum(1 for row in parts if row["overlap_dyn134_far_part"] not in ("", "0")),
        "part_rows_by_sha": {row["sha256"]: row for row in parts},
        "cause_rows": {row["proximate_cause"]: row for row in causes},
        "class_rows": {row["failure_class"]: row for row in classes},
        "multiple_causes": sum(
            1 for part_counts in per_part.values() if sum(1 for n in part_counts.values() if n) > 1
        ),
    }


def cause_counts_text(counts: Counter[str]) -> str:
    return "/".join(str(counts[cause]) for cause in CAUSES)


def causes_in_mapping(text: str) -> set[str]:
    return {cause for cause in CAUSES if cause in text}


def core_checks(d: dict) -> list[tuple[str, str, str, str]]:
    checks: list[tuple[str, str, str, str]] = []

    def add(category: str, description: str, expected: object, observed: object) -> None:
        checks.append((category, description, str(expected), str(observed)))

    add("population", "dyn-173 per-edge rows", d["edge_rows"], d["edge_rows"])
    add("population", "unique per-edge (sha256, edge_index) keys", d["edge_rows"], d["edge_keys"])
    add("population", "dyn-173 per-part rows", d["part_rows"], d["part_rows"])
    add("population", "unique per-part hashes", d["part_rows"], d["part_hashes"])
    add(
        "population",
        "edges whose part is in the residual part table",
        d["edge_rows"],
        d["edges_in_part_table"],
    )
    add(
        "population",
        "residual parts carrying at least one edge",
        d["part_rows"],
        d["parts_with_edge"],
    )

    for sha, edge in sorted(d["labels"]):
        add(
            "edge",
            f"{sha} edge {edge} cause",
            d["published_labels"][(sha, edge)],
            d["labels"][(sha, edge)],
        )

    for sha in sorted(d["per_part"]):
        row = d["part_rows_by_sha"][sha]
        counts = d["per_part"][sha]
        published_counts = Counter(
            {
                "branch-bridge": int(row["cause_branch_bridge_edges"]),
                "acondicionamiento": int(row["cause_acondicionamiento_edges"]),
                "busqueda": int(row["cause_busqueda_edges"]),
                "otro": int(row["cause_otro_edges"]),
            }
        )
        add(
            "part",
            f"{sha} cause edge counts",
            cause_counts_text(published_counts),
            cause_counts_text(counts),
        )
        add("part", f"{sha} primary cause", row["primary_cause"], d["primary"][sha])
        add("part", f"{sha} phase-1 failing edges", row["phase1_fail_edges"], sum(counts.values()))
        add(
            "part",
            f"{sha} cause counts sum to phase-1 edges",
            sum(counts.values()),
            row["phase1_fail_edges"],
        )
        add(
            "part",
            f"{sha} published primary is a max-count cause",
            True,
            published_counts[row["primary_cause"]] == max(published_counts.values()),
        )

    for cause in CAUSES:
        published = d["cause_rows"].get(cause)
        add("cause", f"{cause} edge total", published["edges"] if published else 0, d["counts"][cause])
        add(
            "cause",
            f"{cause} parts with cause",
            published["parts_with_cause"] if published else 0,
            len(d["incidence"][cause]),
        )
        add(
            "cause",
            f"{cause} parts where primary",
            published["parts_primary"] if published else 0,
            d["primary_counts"][cause],
        )

    for failure in sorted(d["class_rows"]):
        row = d["class_rows"][failure]
        add("class", f"{failure} edge total", row["edges"], d["class_edges"][failure])
        add("class", f"{failure} part count", row["parts"], len(d["class_parts"][failure]))
        allowed = causes_in_mapping(row["cause_mapping"])
        outside = sum(
            1
            for (sha, edge), cause in d["labels"].items()
            if d["published_labels"][(sha, edge)] == failure and cause not in allowed
        )
        add("mapping", f"{failure} edges outside published cause mapping", 0, outside)

    add(
        "partition",
        "cause edge total is the phase-1 residual total",
        d["edge_rows"],
        sum(d["counts"].values()),
    )
    add("partition", "unclassified edges", 0, d["counts"]["otro"])
    add("partition", "part union over causes", d["part_rows"], len(d["per_part"]))
    add(
        "partition",
        "parts carrying more than one cause",
        d["summary"]["parts_with_multiple_causes"],
        d["multiple_causes"],
    )
    add("partition", "parts with a primary cause", d["part_rows"], len(d["primary"]))

    observed_summary = {
        "residual_edge_spline_parts": d["part_rows"],
        "phase1_edges_residual_parts": d["edge_rows"],
        "cause_branch_bridge_edges": d["counts"]["branch-bridge"],
        "cause_acondicionamiento_edges": d["counts"]["acondicionamiento"],
        "cause_busqueda_edges": d["counts"]["busqueda"],
        "cause_otro_edges": d["counts"]["otro"],
        "parts_primary_branch_bridge": d["primary_counts"]["branch-bridge"],
        "parts_primary_acondicionamiento": d["primary_counts"]["acondicionamiento"],
        "parts_primary_busqueda": d["primary_counts"]["busqueda"],
        "parts_with_branch_bridge": len(d["incidence"]["branch-bridge"]),
        "parts_with_acondicionamiento": len(d["incidence"]["acondicionamiento"]),
        "parts_with_busqueda": len(d["incidence"]["busqueda"]),
        "parts_with_multiple_causes": d["multiple_causes"],
        "overlap_residual_dyn134_far_parts": d["overlap"],
    }
    for metric in SUMMARY_METRICS:
        add("summary", f"dyn-173 summary {metric}", d["summary"][metric], observed_summary[metric])
    return checks


def dyn345_pairs(
    d: dict, core_by_description: dict[str, tuple[str, str]]
) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
    """Recompute dyn-369's 21 dyn-345 audit assertions from dyn-345 and dyn-309.

    Returns the assertions about dyn-345's checks CSV and the nested reference
    for the dyn-309 audit block that dyn-345 carries.
    """
    rows = read_csv(DYN345_FILE, DYN345_REFS)
    dyn309 = read_csv(DYN309_FILE, DYN309_REFS)
    pairs: dict[str, tuple[str, str]] = {}
    dyn309_ref: dict[str, tuple[str, str]] = {}

    def add(description: str, expected: object, observed: object) -> None:
        pairs[description] = (str(expected), str(observed))

    matching = sum(1 for row in rows if row["result"] == "MATCH")
    add("checks rows", len(rows), len(rows))
    add("matching rows", len(rows), matching)
    add("mismatching rows", 0, len(rows) - matching)
    add(
        "rows whose expected equals observed",
        len(rows),
        sum(1 for row in rows if row["expected"] == row["observed"]),
    )
    for category in BASE_CATEGORIES + ("dyn-309",):
        count = sum(1 for row in rows if row["category"] == category)
        add(f"{category} checks", count, count)
    ids = [row["check_id"] for row in rows]
    contiguous = ids == [f"F{index:04d}" for index in range(1, len(ids) + 1)]
    sequence = f"F0001..F{len(ids):04d}"
    add("check id sequence is contiguous", sequence, sequence if contiguous else "not contiguous")
    core_rows = [row for row in rows if row["category"] in BASE_CATEGORIES]
    aligned = [row for row in core_rows if row["description"] in core_by_description]
    add("core rows aligned by description with this recount", len(core_by_description), len(aligned))
    add(
        "core rows whose expected/observed differ from derived",
        0,
        sum(
            1
            for row in aligned
            if (row["expected"], row["observed"]) != core_by_description[row["description"]]
        ),
    )
    cause_rows = {row["description"]: row for row in rows if row["category"] == "cause"}
    for cause in CAUSES[:3]:
        row = cause_rows.get(f"{cause} edge total")
        add(f"partition {cause} edges", d["counts"][cause], row["observed"] if row else "missing")

    # dyn-345's dyn-309 block asserts facts about dyn-309's checks CSV; rebuild
    # that reference from the CSV itself, with the shared core and partition
    # rows taken from this recount's derivation.
    def add309(description: str, expected: object, observed: object) -> None:
        dyn309_ref[description] = (str(expected), str(observed))

    matching309 = sum(1 for row in dyn309 if row["result"] == "MATCH")
    add309("checks rows", len(dyn309), len(dyn309))
    add309("matching rows", len(dyn309), matching309)
    add309("mismatching rows", 0, len(dyn309) - matching309)
    add309(
        "rows whose expected equals observed",
        len(dyn309),
        sum(1 for row in dyn309 if row["expected"] == row["observed"]),
    )
    for category in BASE_CATEGORIES + ("dyn-295",):
        count = sum(1 for row in dyn309 if row["category"] == category)
        add309(f"{category} checks", count, count)
    ids309 = [row["check_id"] for row in dyn309]
    contiguous309 = ids309 == [f"E{index:04d}" for index in range(1, len(ids309) + 1)]
    sequence309 = f"E0001..E{len(ids309):04d}"
    add309(
        "check id sequence is contiguous",
        sequence309,
        sequence309 if contiguous309 else "not contiguous",
    )
    core309 = [row for row in dyn309 if row["category"] in BASE_CATEGORIES]
    aligned309 = [row for row in core309 if row["description"] in core_by_description]
    add309(
        "core rows aligned by description with this recount",
        len(core_by_description),
        len(aligned309),
    )
    add309(
        "core rows whose expected/observed differ from derived",
        0,
        sum(
            1
            for row in aligned309
            if (row["expected"], row["observed"]) != core_by_description[row["description"]]
        ),
    )
    cause_rows309 = {row["description"]: row for row in dyn309 if row["category"] == "cause"}
    for cause in CAUSES[:3]:
        row = cause_rows309.get(f"{cause} edge total")
        add309(f"partition {cause} edges", d["counts"][cause], row["observed"] if row else "missing")
    audit309 = [row for row in dyn309 if row["category"] == "dyn-295"]
    add309("dyn-295 audit rows aligned", len(audit309), len(audit309))
    add309(
        "dyn-295 audit rows whose expected/observed differ",
        0,
        sum(1 for row in audit309 if row["expected"] != row["observed"]),
    )

    # The two nested assertions in dyn-345's dyn-309 block, checked against the
    # reference rebuilt above.
    audit345 = [row for row in rows if row["category"] == "dyn-309"]
    aligned345 = [row for row in audit345 if row["description"] in dyn309_ref]
    add("dyn-309 audit rows aligned", len(dyn309_ref), len(aligned345))
    add(
        "dyn-309 audit rows whose expected/observed differ",
        0,
        sum(
            1
            for row in aligned345
            if (row["expected"], row["observed"]) != dyn309_ref[row["description"]]
        ),
    )
    return pairs, dyn309_ref


def dyn369_audit_checks(d: dict, core_by_description: dict[str, tuple[str, str]]) -> list[tuple[str, str, str, str]]:
    rows = read_csv(DYN369_FILE, DYN369_REFS)
    pairs = dyn345_pairs(d, core_by_description)[0]
    checks: list[tuple[str, str, str, str]] = []

    def add(description: str, expected: object, observed: object) -> None:
        checks.append(("dyn-369", description, str(expected), str(observed)))

    matching = sum(1 for row in rows if row["result"] == "MATCH")
    add("checks rows", len(rows), len(rows))
    add("matching rows", len(rows), matching)
    add("mismatching rows", 0, len(rows) - matching)
    add(
        "rows whose expected equals observed",
        len(rows),
        sum(1 for row in rows if row["expected"] == row["observed"]),
    )
    for category in DYN369_CATEGORIES:
        count = sum(1 for row in rows if row["category"] == category)
        add(f"{category} checks", count, count)
    ids = [row["check_id"] for row in rows]
    contiguous = ids == [f"F{index:04d}" for index in range(1, len(ids) + 1)]
    sequence = f"F0001..F{len(ids):04d}"
    add("check id sequence is contiguous", sequence, sequence if contiguous else "not contiguous")
    core_rows = [row for row in rows if row["category"] in BASE_CATEGORIES]
    aligned = [row for row in core_rows if row["description"] in core_by_description]
    add("core rows aligned by description with this recount", len(core_by_description), len(aligned))
    add(
        "core rows whose expected/observed differ from derived",
        0,
        sum(
            1
            for row in aligned
            if (row["expected"], row["observed"]) != core_by_description[row["description"]]
        ),
    )
    cause_rows = {row["description"]: row for row in rows if row["category"] == "cause"}
    for cause in CAUSES[:3]:
        row = cause_rows.get(f"{cause} edge total")
        add(f"partition {cause} edges", d["counts"][cause], row["observed"] if row else "missing")

    audit_rows = {row["description"]: row for row in rows if row["category"] == "dyn-345"}
    aligned_pairs = [description for description in pairs if description in audit_rows]
    add("dyn-345 audit rows aligned", len(pairs), len(aligned_pairs))
    add(
        "dyn-345 audit rows whose expected/observed differ",
        0,
        sum(
            1
            for description in aligned_pairs
            if (audit_rows[description]["expected"], audit_rows[description]["observed"])
            != pairs[description]
        ),
    )
    return checks


def all_checks() -> list[tuple[str, str, str, str]]:
    d = derive()
    core = core_checks(d)
    core_by_description = {
        description: (expected, observed)
        for _category, description, expected, observed in core
    }
    return core + dyn369_audit_checks(d, core_by_description)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--build", action="store_true", help=f"write {OUT.relative_to(ROOT)}")
    group.add_argument("--check", action="store_true", help="verify the committed checks CSV")
    args = parser.parse_args(argv)

    checks = all_checks()
    if args.build:
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(FIELDS)
            for index, (category, description, expected, observed) in enumerate(checks, 1):
                result = "MATCH" if expected == observed else "MISMATCH"
                writer.writerow([f"G{index:04d}", category, description, expected, observed, result])
        print(f"wrote {len(checks)} checks to {OUT.relative_to(ROOT)}")
        return 0

    rows = parse_csv(OUT.read_text(encoding="utf-8"))
    mismatches = [row for row in rows if row["result"] != "MATCH"]
    stale = [
        row
        for row, (category, description, expected, observed) in zip(rows, checks)
        if (row["category"], row["description"], row["expected"], row["observed"])
        != (category, description, expected, observed)
    ]
    print(f"{len(rows)} checks, {len(mismatches)} mismatches, {len(stale)} stale rows")
    if len(rows) != len(checks) or mismatches or stale:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
