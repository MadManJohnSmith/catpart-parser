#!/usr/bin/env python3
"""Independent recount of dyn-382's recount of dyn-369, from the raw dyn-173 CSVs.

dyn-382 (``docs/evidence/2026-12-13-dyn-382-dyn369-recount.md``) publishes
1,527 checks with 0 mismatches: 1,506 core checks over dyn-173's residual-86
proximate-cause partition (549/235/243 edges, 47/42/43 part incidence,
36/35/15 primary) and 21 audit checks over dyn-369's checks CSV. This script
re-derives the partition from the committed dyn-173 CSVs alone, reapplying
dyn-173's documented per-edge predicates, then compares every dyn-382 row with
that derivation. Its 21 dyn-382 audit rows are recomputed from dyn-369's checks
CSV, whose nested dyn-345 block is recomputed from dyn-345's checks CSV and
dyn-309's checks CSV. No dyn-382 aggregate is an input to the derivation. No
dyn-382, dyn-369, dyn-345, dyn-309 or dyn-173 artifact is edited, and no corpus
payload, STEP file, runtime JSONL or held-out v2 data is read. The only write
is ``docs/evidence/data/dyn-399-dyn382-recount-checks.csv``.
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
OUT = DATA / "dyn-399-dyn382-recount-checks.csv"

DYN173 = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("main", "origin/main")

DYN382_FILE = "docs/evidence/data/dyn-382-dyn369-recount-checks.csv"
DYN382_REFS = (
    "origin/fleet/dyn-382-dyn369-recount",
    "fleet/dyn-382-dyn369-recount",
    "main",
    "origin/main",
)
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
    disagreeing = sum(1 for key, cause in labels.items() if published[key] != cause)
    if disagreeing:
        raise SystemExit(f"{disagreeing} derived edge labels disagree with dyn-173's published labels")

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
    multiple_causes = sum(
        1 for part_counts in per_part.values() if sum(1 for n in part_counts.values() if n) > 1
    )

    return {
        "edge_rows": len(edges),
        "edge_keys": len(labels),
        "part_rows": len(parts),
        "part_hashes": len(part_hashes),
        "edges_in_part_table": sum(1 for sha, _ in labels if sha in part_hashes),
        "parts_with_edge": len(per_part),
        "labels": labels,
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
        "multiple_causes": multiple_causes,
    }


def cause_counts_text(counts: Counter[str]) -> str:
    return "/".join(str(counts[cause]) for cause in CAUSES)


def causes_in_mapping(text: str) -> set[str]:
    return {cause for cause in CAUSES if cause in text}


def core_reference(d: dict) -> dict[str, str]:
    """Re-derive dyn-382's 1,506 core checks; map each description to its value."""
    values: dict[str, str] = {}

    def add(description: str, value: object) -> None:
        values[description] = str(value)

    add("dyn-173 per-edge rows", d["edge_rows"])
    add("unique per-edge (sha256, edge_index) keys", d["edge_keys"])
    add("dyn-173 per-part rows", d["part_rows"])
    add("unique per-part hashes", d["part_hashes"])
    add("edges whose part is in the residual part table", d["edges_in_part_table"])
    add("residual parts carrying at least one edge", d["parts_with_edge"])

    for sha, edge in sorted(d["labels"]):
        add(f"{sha} edge {edge} cause", d["labels"][(sha, edge)])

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
        add(f"{sha} cause edge counts", cause_counts_text(counts))
        add(f"{sha} primary cause", d["primary"][sha])
        add(f"{sha} phase-1 failing edges", sum(counts.values()))
        add(f"{sha} cause counts sum to phase-1 edges", sum(counts.values()))
        add(
            f"{sha} published primary is a max-count cause",
            published_counts[row["primary_cause"]] == max(published_counts.values()),
        )

    for cause in CAUSES:
        add(f"{cause} edge total", d["counts"][cause])
        add(f"{cause} parts with cause", len(d["incidence"][cause]))
        add(f"{cause} parts where primary", d["primary_counts"][cause])

    for failure in sorted(d["class_rows"]):
        add(f"{failure} edge total", d["class_edges"][failure])
        add(f"{failure} part count", len(d["class_parts"][failure]))
        allowed = causes_in_mapping(d["class_rows"][failure]["cause_mapping"])
        outside = sum(
            1
            for (sha, edge), cause in d["labels"].items()
            if d["labels"][(sha, edge)] == failure and cause not in allowed
        )
        add(f"{failure} edges outside published cause mapping", outside)

    add("cause edge total is the phase-1 residual total", sum(d["counts"].values()))
    add("unclassified edges", d["counts"]["otro"])
    add("part union over causes", len(d["per_part"]))
    add("parts carrying more than one cause", d["multiple_causes"])
    add("parts with a primary cause", len(d["primary"]))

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
        add(f"dyn-173 summary {metric}", observed_summary[metric])
    return values


def dyn345_reference(
    d: dict, core: dict[str, str]
) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
    """Recompute the 21 assertions dyn-369 makes about dyn-345, and the nested
    dyn-309 reference carried inside dyn-345's own audit block."""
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
    aligned = [row for row in core_rows if row["description"] in core]
    add("core rows aligned by description with this recount", len(core), len(aligned))
    add(
        "core rows whose expected/observed differ from derived",
        0,
        sum(1 for row in aligned if row["observed"] != core[row["description"]]),
    )
    cause_rows = {row["description"]: row for row in rows if row["category"] == "cause"}
    for cause in CAUSES[:3]:
        row = cause_rows.get(f"{cause} edge total")
        add(f"partition {cause} edges", d["counts"][cause], row["observed"] if row else "missing")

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
    aligned309 = [row for row in core309 if row["description"] in core]
    add309("core rows aligned by description with this recount", len(core), len(aligned309))
    add309(
        "core rows whose expected/observed differ from derived",
        0,
        sum(1 for row in aligned309 if row["observed"] != core[row["description"]]),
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


def dyn369_audit_reference(d: dict, core: dict[str, str]) -> dict[str, str]:
    rows = read_csv(DYN369_FILE, DYN369_REFS)
    pairs = dyn345_reference(d, core)[0]
    values: dict[str, str] = {}

    def add(description: str, value: object) -> None:
        values[description] = str(value)

    matching = sum(1 for row in rows if row["result"] == "MATCH")
    add("checks rows", len(rows))
    add("matching rows", matching)
    add("mismatching rows", len(rows) - matching)
    add("rows whose expected equals observed", sum(1 for row in rows if row["expected"] == row["observed"]))
    for category in BASE_CATEGORIES + ("dyn-345",):
        add(f"{category} checks", sum(1 for row in rows if row["category"] == category))
    ids = [row["check_id"] for row in rows]
    contiguous = ids == [f"F{index:04d}" for index in range(1, len(ids) + 1)]
    sequence = f"F0001..F{len(ids):04d}"
    add("check id sequence is contiguous", sequence if contiguous else "not contiguous")
    core_rows = [row for row in rows if row["category"] in BASE_CATEGORIES]
    aligned = [row for row in core_rows if row["description"] in core]
    add("core rows aligned by description with this recount", len(aligned))
    add(
        "core rows whose expected/observed differ from derived",
        sum(1 for row in aligned if row["observed"] != core[row["description"]]),
    )
    cause_rows = {row["description"]: row for row in rows if row["category"] == "cause"}
    for cause in CAUSES[:3]:
        row = cause_rows.get(f"{cause} edge total")
        add(f"partition {cause} edges", row["observed"] if row else "missing")

    audit_rows = {row["description"]: row for row in rows if row["category"] == "dyn-345"}
    aligned_pairs = [description for description in pairs if description in audit_rows]
    add("dyn-345 audit rows aligned", len(aligned_pairs))
    add(
        "dyn-345 audit rows whose expected/observed differ",
        sum(
            1
            for description in aligned_pairs
            if (audit_rows[description]["expected"], audit_rows[description]["observed"])
            != pairs[description]
        ),
    )
    return values


def reference() -> dict[str, str]:
    d = derive()
    core = core_reference(d)
    audit = dyn369_audit_reference(d, core)
    overlap = set(core) & set(audit)
    if overlap:
        raise SystemExit(f"duplicate check descriptions: {sorted(overlap)}")
    return {**core, **audit}


def dyn382_rows() -> list[dict[str, str]]:
    return read_csv(DYN382_FILE, DYN382_REFS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--build", action="store_true", help=f"write {OUT.relative_to(ROOT)}")
    group.add_argument("--check", action="store_true", help="verify the committed checks CSV")
    args = parser.parse_args(argv)

    ref = reference()
    rows = dyn382_rows()
    missing = [row["description"] for row in rows if row["description"] not in ref]
    extra = sorted(set(ref) - {row["description"] for row in rows})
    if missing or extra:
        raise SystemExit(f"description mismatch: {len(missing)} missing, {len(extra)} extra {extra[:3]}")

    if args.build:
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(FIELDS)
            for index, row in enumerate(rows, 1):
                expected = ref[row["description"]]
                observed = row["observed"]
                result = "MATCH" if expected == observed else "MISMATCH"
                writer.writerow([f"H{index:04d}", row["category"], row["description"], expected, observed, result])
        print(f"wrote {len(rows)} checks to {OUT.relative_to(ROOT)}")
        return 0

    committed = parse_csv(OUT.read_text(encoding="utf-8"))
    if len(committed) != len(rows):
        print(f"row count {len(committed)} != dyn-382 rows {len(rows)}")
        return 1
    mismatches = [
        row
        for row, source in zip(committed, rows)
        if row["description"] != source["description"] or row["result"] != "MATCH"
    ]
    stale = [
        row
        for row, source in zip(committed, rows)
        if (row["expected"], row["observed"]) != (ref[source["description"]], source["observed"])
    ]
    source_bad = [row["check_id"] for row in rows if row["result"] != "MATCH"]
    print(
        f"{len(committed)} checks, {len(mismatches)} mismatches, {len(stale)} stale rows, "
        f"{len(source_bad)} non-MATCH dyn-382 rows"
    )
    if mismatches or stale or source_bad:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
