#!/usr/bin/env python3
"""dyn-421: independent recount of dyn-399's recount of dyn-382.

dyn-399 (``docs/evidence/2026-12-13-dyn-399-dyn382-recount.md``) publishes
1,527 checks with 0 mismatches: 1,506 core checks over dyn-173's residual-86
proximate-cause partition and 21 audit checks over dyn-369's checks CSV.

This script re-derives the partition from the five committed dyn-173 CSVs
alone, reapplying the per-edge predicates documented in
``docs/evidence/2026-12-12-dyn-173-dyn128-residual.md`` section 2, and then
compares every dyn-399 row against that derivation.  No dyn-399 aggregate is
an input to the derivation: dyn-399's CSV is only read at the comparison
step.  The 21 dyn-369 audit rows are recomputed from dyn-369's checks CSV,
whose nested dyn-345 block is recomputed from dyn-345's checks CSV and
dyn-309's checks CSV.

No dyn-399, dyn-382, dyn-369, dyn-345, dyn-309 or dyn-173 artifact is
edited, and no corpus payload, STEP file, runtime JSONL or held-out v2 data
is read.  The only write is
``docs/evidence/data/dyn-421-dyn399-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-421-dyn399-recount-checks.csv"

DYN173 = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
MAIN_REFS = ("main", "origin/main")

DYN399_FILE = "docs/evidence/data/dyn-399-dyn382-recount-checks.csv"
DYN399_REFS = ("origin/fleet/dyn-399-dyn382-recount", "fleet/dyn-399-dyn382-recount") + MAIN_REFS
DYN369_FILE = "docs/evidence/data/dyn-369-dyn345-recount-checks.csv"
DYN369_REFS = ("origin/fleet/dyn-369-dyn345-recount", "fleet/dyn-369-dyn345-recount") + MAIN_REFS
DYN345_FILE = "docs/evidence/data/dyn-345-dyn309-recount-checks.csv"
DYN345_REFS = ("origin/fleet/dyn-345-dyn309-recount", "fleet/dyn-345-dyn309-recount") + MAIN_REFS
DYN309_FILE = "docs/evidence/data/dyn-309-dyn295-recount-checks.csv"
DYN309_REFS = ("origin/fleet/dyn-309-dyn295-recount", "fleet/dyn-309-dyn295-recount") + MAIN_REFS

FIELDS = ("check_id", "category", "description", "expected", "observed", "result")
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

# dyn-173 note section 2, verbatim predicates.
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
    return read_csv(f"docs/evidence/data/{DYN173[name]}", MAIN_REFS)


def classify_edge(row: dict[str, str]) -> str:
    """Apply dyn-173's documented proximate-cause predicates to one edge."""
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


def primary_cause(part_counts: Counter[str]) -> str:
    if not part_counts:
        return ""
    top = max(part_counts.values())
    tied = [cause for cause, n in part_counts.items() if n == top]
    return min(tied, key=lambda cause: CAUSE_RANK.get(cause, len(CAUSES)))


def cause_counts_text(part_counts: Counter[str]) -> str:
    return "/".join(str(part_counts[cause]) for cause in CAUSES)


def causes_in_mapping(text: str) -> set[str]:
    return {cause for cause in CAUSES if cause in text}


def derive() -> dict:
    """Re-derive the dyn-173 residual partition from its five raw CSVs."""
    edges = read_dyn173("edges")
    parts = read_dyn173("parts")
    causes = read_dyn173("causes")
    classes = read_dyn173("classes")
    summary = read_dyn173("summary")

    labels = {(row["sha256"], row["edge_index"]): classify_edge(row) for row in edges}
    published = {(row["sha256"], row["edge_index"]): row["proximate_cause"] for row in edges}
    disagreeing = sorted(key for key in labels if labels[key] != published[key])
    if disagreeing:
        raise SystemExit(f"derived labels disagree with dyn-173 on {len(disagreeing)} edges")

    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _edge), cause in labels.items():
        per_part[sha][cause] += 1

    part_rows = {row["sha256"]: row for row in parts}
    if set(part_rows) != set(per_part):
        raise SystemExit(
            f"part table and edge table disagree: {len(set(part_rows) ^ set(per_part))} hashes"
        )

    counts = Counter(labels.values())
    incidence = {
        cause: {sha for sha, part_counts in per_part.items() if part_counts[cause] > 0}
        for cause in CAUSES
    }
    primary = {sha: primary_cause(part_counts) for sha, part_counts in per_part.items()}
    primary_counts = Counter(primary.values())
    multiple_causes = sum(
        1 for part_counts in per_part.values() if sum(1 for n in part_counts.values() if n) > 1
    )

    for row in causes:
        cause = row["proximate_cause"]
        if (
            int(row["edges"]) != counts[cause]
            or int(row["parts_with_cause"]) != len(incidence[cause])
            or int(row["parts_primary"]) != primary_counts[cause]
        ):
            raise SystemExit(f"dyn-173 cause row {cause} disagrees with the raw edges")

    class_edges = Counter(row["failure_class"] for row in edges)
    class_parts: dict[str, set[str]] = defaultdict(set)
    for row in edges:
        class_parts[row["failure_class"]].add(row["sha256"])
    class_rows = {row["failure_class"]: row for row in classes}
    for failure, row in class_rows.items():
        if int(row["edges"]) != class_edges[failure] or int(row["parts"]) != len(class_parts[failure]):
            raise SystemExit(f"dyn-173 class row {failure} disagrees with the raw edges")

    outside_mapping = Counter()
    for row in edges:
        cause = labels[(row["sha256"], row["edge_index"])]
        if cause not in causes_in_mapping(class_rows[row["failure_class"]]["cause_mapping"]):
            outside_mapping[row["failure_class"]] += 1

    overlap = sum(1 for row in parts if row["overlap_dyn134_far_part"] not in ("", "0"))
    summary_values = {row["metric"]: int(row["value"]) for row in summary}
    metrics = {
        "residual_edge_spline_parts": len(parts),
        "phase1_edges_residual_parts": len(edges),
        "cause_branch_bridge_edges": counts["branch-bridge"],
        "cause_acondicionamiento_edges": counts["acondicionamiento"],
        "cause_busqueda_edges": counts["busqueda"],
        "cause_otro_edges": counts["otro"],
        "parts_primary_branch_bridge": primary_counts["branch-bridge"],
        "parts_primary_acondicionamiento": primary_counts["acondicionamiento"],
        "parts_primary_busqueda": primary_counts["busqueda"],
        "parts_with_branch_bridge": len(incidence["branch-bridge"]),
        "parts_with_acondicionamiento": len(incidence["acondicionamiento"]),
        "parts_with_busqueda": len(incidence["busqueda"]),
        "parts_with_multiple_causes": multiple_causes,
        "overlap_residual_dyn134_far_parts": overlap,
    }
    for metric in SUMMARY_METRICS:
        if summary_values[metric] != metrics[metric]:
            raise SystemExit(f"dyn-173 summary {metric} disagrees with the derivation")

    return {
        "edge_rows": len(edges),
        "edge_keys": len(labels),
        "part_rows": len(parts),
        "part_hashes": len(part_rows),
        "edges_in_part_table": sum(1 for sha, _edge in labels if sha in part_rows),
        "parts_with_edge": len(per_part),
        "labels": labels,
        "per_part": per_part,
        "counts": counts,
        "incidence": incidence,
        "primary": primary,
        "primary_counts": primary_counts,
        "class_edges": class_edges,
        "class_parts": class_parts,
        "class_rows": class_rows,
        "outside_mapping": outside_mapping,
        "summary": metrics,
        "multiple_causes": multiple_causes,
        "part_rows_by_sha": part_rows,
    }


def core_reference(d: dict) -> dict[str, str]:
    """The 1,506 core values dyn-399 asserts about the dyn-173 partition."""
    values: dict[str, str] = {}

    def add(description: str, value: object) -> None:
        if description in values:
            raise SystemExit(f"duplicate check description: {description}")
        values[description] = str(value)

    # Population.
    add("dyn-173 per-edge rows", d["edge_rows"])
    add("unique per-edge (sha256, edge_index) keys", d["edge_keys"])
    add("dyn-173 per-part rows", d["part_rows"])
    add("unique per-part hashes", d["part_hashes"])
    add("edges whose part is in the residual part table", d["edges_in_part_table"])
    add("residual parts carrying at least one edge", d["parts_with_edge"])

    # One row per edge.
    for sha, edge in sorted(d["labels"]):
        add(f"{sha} edge {edge} cause", d["labels"][(sha, edge)])

    # Five rows per part.
    for sha in sorted(d["per_part"]):
        row = d["part_rows_by_sha"][sha]
        part_counts = d["per_part"][sha]
        published_counts = Counter(
            {
                "branch-bridge": int(row["cause_branch_bridge_edges"]),
                "acondicionamiento": int(row["cause_acondicionamiento_edges"]),
                "busqueda": int(row["cause_busqueda_edges"]),
                "otro": int(row["cause_otro_edges"]),
            }
        )
        add(f"{sha} cause edge counts", cause_counts_text(part_counts))
        add(f"{sha} primary cause", d["primary"][sha])
        add(f"{sha} phase-1 failing edges", sum(part_counts.values()))
        add(f"{sha} cause counts sum to phase-1 edges", sum(part_counts.values()))
        add(
            f"{sha} published primary is a max-count cause",
            published_counts[row["primary_cause"]] == max(published_counts.values()),
        )

    # Three rows per cause.
    for cause in CAUSES:
        add(f"{cause} edge total", d["counts"][cause])
        add(f"{cause} parts with cause", len(d["incidence"][cause]))
        add(f"{cause} parts where primary", d["primary_counts"][cause])

    # Two class rows plus one mapping row per failure class.
    for failure in sorted(d["class_rows"]):
        add(f"{failure} edge total", d["class_edges"][failure])
        add(f"{failure} part count", len(d["class_parts"][failure]))
        add(f"{failure} edges outside published cause mapping", d["outside_mapping"][failure])

    # Partition.
    add("cause edge total is the phase-1 residual total", sum(d["counts"].values()))
    add("unclassified edges", d["counts"]["otro"])
    add("part union over causes", len(d["per_part"]))
    add("parts carrying more than one cause", d["multiple_causes"])
    add("parts with a primary cause", len(d["primary"]))

    # Summary.
    for metric in SUMMARY_METRICS:
        add(f"dyn-173 summary {metric}", d["summary"][metric])
    return values


def nested_block(
    nested: list[dict[str, str]],
    prefix: str,
    inner_name: str,
    deeper: dict[str, tuple[str, str]] | None,
    counts: Counter[str],
    core: dict[str, str],
) -> dict[str, tuple[str, str]]:
    """The 21 assertions a checks CSV makes about ``nested``, recomputed.

    ``nested`` is the audited CSV and ``inner_name`` the category of its own
    audit block.  ``deeper`` is that block recomputed from its source; when it
    is None (deepest level) the block is only checked for internal
    consistency.
    """
    pairs: dict[str, tuple[str, str]] = {}

    def add(description: str, expected: object, observed: object) -> None:
        pairs[description] = (str(expected), str(observed))

    matching = sum(1 for row in nested if row["result"] == "MATCH")
    add("checks rows", len(nested), len(nested))
    add("matching rows", len(nested), matching)
    add("mismatching rows", 0, len(nested) - matching)
    add(
        "rows whose expected equals observed",
        len(nested),
        sum(1 for row in nested if row["expected"] == row["observed"]),
    )
    for category in BASE_CATEGORIES + (inner_name,):
        count = sum(1 for row in nested if row["category"] == category)
        add(f"{category} checks", count, count)

    ids = [row["check_id"] for row in nested]
    contiguous = ids == [f"{prefix}{index:04d}" for index in range(1, len(ids) + 1)]
    span = f"{prefix}0001..{prefix}{len(ids):04d}"
    add("check id sequence is contiguous", span, span if contiguous else "not contiguous")

    core_rows = [row for row in nested if row["category"] in BASE_CATEGORIES]
    aligned = [row for row in core_rows if row["description"] in core]
    add("core rows aligned by description with this recount", len(core), len(aligned))
    add(
        "core rows whose expected/observed differ from derived",
        0,
        sum(1 for row in aligned if row["observed"] != core[row["description"]]),
    )

    cause_rows = {row["description"]: row for row in nested if row["category"] == "cause"}
    for cause in CAUSES[:3]:
        row = cause_rows.get(f"{cause} edge total")
        add(f"partition {cause} edges", counts[cause], row["observed"] if row else "missing")

    audit_rows = {row["description"]: row for row in nested if row["category"] == inner_name}
    if deeper is None:
        add(f"{inner_name} audit rows aligned", len(audit_rows), len(audit_rows))
        add(
            f"{inner_name} audit rows whose expected/observed differ",
            0,
            sum(1 for row in audit_rows.values() if row["expected"] != row["observed"]),
        )
    else:
        aligned_desc = [description for description in deeper if description in audit_rows]
        add(f"{inner_name} audit rows aligned", len(deeper), len(aligned_desc))
        add(
            f"{inner_name} audit rows whose expected/observed differ",
            0,
            sum(
                1
                for description in aligned_desc
                if (audit_rows[description]["expected"], audit_rows[description]["observed"])
                != deeper[description]
            ),
        )
    return pairs


def dyn369_audit_reference(d: dict, core: dict[str, str]) -> dict[str, str]:
    """The 21 dyn-369 audit values dyn-399 asserts, recomputed from source CSVs."""
    rows = read_csv(DYN369_FILE, DYN369_REFS)
    dyn345 = read_csv(DYN345_FILE, DYN345_REFS)
    dyn309 = read_csv(DYN309_FILE, DYN309_REFS)
    dyn309_block = nested_block(dyn309, "E", "dyn-295", None, d["counts"], core)
    dyn345_pairs = nested_block(dyn345, "F", "dyn-309", dyn309_block, d["counts"], core)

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
    add("check id sequence is contiguous", f"F0001..F{len(ids):04d}" if contiguous else "not contiguous")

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
    aligned_pairs = [description for description in dyn345_pairs if description in audit_rows]
    add("dyn-345 audit rows aligned", len(aligned_pairs))
    add(
        "dyn-345 audit rows whose expected/observed differ",
        sum(
            1
            for description in aligned_pairs
            if (audit_rows[description]["expected"], audit_rows[description]["observed"])
            != dyn345_pairs[description]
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


def dyn399_rows() -> list[dict[str, str]]:
    return read_csv(DYN399_FILE, DYN399_REFS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--build", action="store_true", help=f"write {OUT.relative_to(ROOT)}")
    group.add_argument("--check", action="store_true", help="verify the committed checks CSV")
    args = parser.parse_args(argv)

    ref = reference()
    rows = dyn399_rows()
    missing = [row["description"] for row in rows if row["description"] not in ref]
    extra = sorted(set(ref) - {row["description"] for row in rows})
    if missing or extra:
        raise SystemExit(
            f"description mismatch: {len(missing)} missing, {len(extra)} extra {extra[:3]}"
        )

    if args.build:
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(FIELDS)
            for index, row in enumerate(rows, 1):
                expected = ref[row["description"]]
                observed = row["observed"]
                result = "MATCH" if expected == observed else "MISMATCH"
                writer.writerow(
                    [f"R{index:04d}", row["category"], row["description"], expected, observed, result]
                )
        print(f"wrote {len(rows)} checks to {OUT.relative_to(ROOT)}")
        return 0

    committed = parse_csv(OUT.read_text(encoding="utf-8"))
    if len(committed) != len(rows):
        print(f"row count {len(committed)} != dyn-399 rows {len(rows)}")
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
        f"{len(source_bad)} non-MATCH dyn-399 rows"
    )
    if mismatches or stale or source_bad:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
