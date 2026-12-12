#!/usr/bin/env python3
"""dyn-444: independent recount of dyn-421's recount of dyn-399.

dyn-421 (``docs/evidence/2026-12-13-dyn-421-dyn399-recount.md``) publishes
1,527 checks with 0 mismatches: 1,506 core checks over dyn-173's residual-86
proximate-cause partition and 21 audit checks over dyn-369's checks CSV.

This script re-derives the partition from the five committed dyn-173 CSVs
alone, reapplying the per-edge predicates documented in
``docs/evidence/2026-12-12-dyn-173-dyn128-residual.md`` section 2, and only
then reads dyn-421's CSV to compare one row at a time.  No dyn-421 aggregate
is an input to the derivation.  The 21 dyn-369 audit rows are recomputed
from dyn-369's checks CSV, whose nested dyn-345 block is recomputed from
dyn-345's checks CSV and dyn-309's checks CSV.

No dyn-421, dyn-399, dyn-382, dyn-369, dyn-345, dyn-309 or dyn-173 artifact
is edited, and no corpus payload, STEP file, runtime JSONL or held-out v2
data is read.  The only write is
``docs/evidence/data/dyn-444-dyn421-recount-checks.csv``.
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
OUT = DATA / "dyn-444-dyn421-recount-checks.csv"

MAIN_REFS = ("main", "origin/main")

DYN173 = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}

CHECKS = {
    "dyn-421": (
        "docs/evidence/data/dyn-421-dyn399-recount-checks.csv",
        ("origin/fleet/dyn-421-dyn399-recount", "fleet/dyn-421-dyn399-recount") + MAIN_REFS,
    ),
    "dyn-369": (
        "docs/evidence/data/dyn-369-dyn345-recount-checks.csv",
        ("origin/fleet/dyn-369-dyn345-recount", "fleet/dyn-369-dyn345-recount") + MAIN_REFS,
    ),
    "dyn-345": (
        "docs/evidence/data/dyn-345-dyn309-recount-checks.csv",
        ("origin/fleet/dyn-345-dyn309-recount", "fleet/dyn-345-dyn309-recount") + MAIN_REFS,
    ),
    "dyn-309": (
        "docs/evidence/data/dyn-309-dyn295-recount-checks.csv",
        ("origin/fleet/dyn-309-dyn295-recount", "fleet/dyn-309-dyn295-recount") + MAIN_REFS,
    ),
}

FIELDS = ("check_id", "category", "description", "expected", "observed", "result")
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
RANK = {cause: index for index, cause in enumerate(CAUSES)}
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


def parse_rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def git_show(ref: str, rel: str) -> str | None:
    proc = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else None


def load(rel: str, refs: tuple[str, ...]) -> list[dict[str, str]]:
    local = ROOT / rel
    if local.exists():
        return parse_rows(local.read_text(encoding="utf-8"))
    for ref in refs:
        text = git_show(ref, rel)
        if text is not None:
            return parse_rows(text)
    raise SystemExit(f"cannot read {rel} locally or from {list(refs)}")


def dyn173(name: str) -> list[dict[str, str]]:
    return load(f"docs/evidence/data/{DYN173[name]}", MAIN_REFS)


def checks(name: str) -> list[dict[str, str]]:
    rel, refs = CHECKS[name]
    return load(rel, refs)


def cause_of(edge: dict[str, str]) -> str:
    """Apply dyn-173's documented proximate-cause predicates to one edge."""
    failure = edge["failure_class"]
    if failure in SEARCH_FAILURES:
        return "busqueda"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    if failure != "refinement-not-converged":
        return "otro"
    if edge["spline_attempts"] == "1" and edge["entity_pair"] in TIGHT_ONLY_PAIRS:
        return "acondicionamiento"
    if edge["analytic_branch"] in REJECTED_CONICS:
        return "acondicionamiento"
    return "branch-bridge"


def leading_cause(counts: Counter[str]) -> str:
    if not counts:
        return ""
    top = max(counts.values())
    return min(
        (cause for cause, n in counts.items() if n == top),
        key=lambda cause: RANK.get(cause, len(CAUSES)),
    )


def derive() -> dict:
    """Re-derive dyn-173's residual-86 partition from its five raw CSVs."""
    edges = dyn173("edges")
    parts = dyn173("parts")
    causes = dyn173("causes")
    classes = dyn173("classes")
    summary = dyn173("summary")

    labels: dict[tuple[str, str], str] = {}
    for edge in edges:
        key = (edge["sha256"], edge["edge_index"])
        if key in labels:
            raise SystemExit(f"duplicate edge key {key}")
        labels[key] = cause_of(edge)
        if edge["proximate_cause"] != labels[key]:
            raise SystemExit(f"derived cause differs from dyn-173 on {key}")

    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _edge), cause in labels.items():
        per_part[sha][cause] += 1

    part_table = {row["sha256"]: row for row in parts}
    if set(part_table) != set(per_part):
        raise SystemExit(
            f"part table and edge table cover different parts: {len(set(part_table) ^ set(per_part))}"
        )

    totals = Counter(labels.values())
    carrying = {cause: {sha for sha, counts in per_part.items() if counts[cause]} for cause in CAUSES}
    primary = {sha: leading_cause(counts) for sha, counts in per_part.items()}
    primary_totals = Counter(primary.values())
    multi = sum(1 for counts in per_part.values() if sum(1 for n in counts.values() if n) > 1)

    for row in causes:
        cause = row["proximate_cause"]
        published = (int(row["edges"]), int(row["parts_with_cause"]), int(row["parts_primary"]))
        rebuilt = (totals[cause], len(carrying[cause]), primary_totals[cause])
        if published != rebuilt:
            raise SystemExit(f"dyn-173 cause row {cause}: {published} != {rebuilt}")

    class_edges = Counter(row["failure_class"] for row in edges)
    class_parts: dict[str, set[str]] = defaultdict(set)
    for row in edges:
        class_parts[row["failure_class"]].add(row["sha256"])
    class_table = {row["failure_class"]: row for row in classes}
    for failure, row in class_table.items():
        if int(row["edges"]) != class_edges[failure] or int(row["parts"]) != len(class_parts[failure]):
            raise SystemExit(f"dyn-173 class row {failure} disagrees with the raw edges")

    unmapped = Counter()
    for row in edges:
        cause = labels[(row["sha256"], row["edge_index"])]
        mapping = class_table[row["failure_class"]]["cause_mapping"]
        if cause not in {name for name in CAUSES if name in mapping}:
            unmapped[row["failure_class"]] += 1

    overlap = sum(1 for row in parts if row["overlap_dyn134_far_part"].strip() not in ("", "0"))
    summary_table = {row["metric"]: int(row["value"]) for row in summary}
    metrics = {
        "residual_edge_spline_parts": len(parts),
        "phase1_edges_residual_parts": len(edges),
        "cause_branch_bridge_edges": totals["branch-bridge"],
        "cause_acondicionamiento_edges": totals["acondicionamiento"],
        "cause_busqueda_edges": totals["busqueda"],
        "cause_otro_edges": totals["otro"],
        "parts_primary_branch_bridge": primary_totals["branch-bridge"],
        "parts_primary_acondicionamiento": primary_totals["acondicionamiento"],
        "parts_primary_busqueda": primary_totals["busqueda"],
        "parts_with_branch_bridge": len(carrying["branch-bridge"]),
        "parts_with_acondicionamiento": len(carrying["acondicionamiento"]),
        "parts_with_busqueda": len(carrying["busqueda"]),
        "parts_with_multiple_causes": multi,
        "overlap_residual_dyn134_far_parts": overlap,
    }
    for metric in SUMMARY_METRICS:
        if summary_table[metric] != metrics[metric]:
            raise SystemExit(f"dyn-173 summary {metric} disagrees with the derivation")

    return {
        "edges": edges,
        "parts": parts,
        "labels": labels,
        "per_part": per_part,
        "part_table": part_table,
        "totals": totals,
        "carrying": carrying,
        "primary": primary,
        "primary_totals": primary_totals,
        "multi": multi,
        "class_edges": class_edges,
        "class_parts": class_parts,
        "class_table": class_table,
        "unmapped": unmapped,
        "summary": metrics,
    }


def core_values(d: dict) -> dict[str, str]:
    """The 1,506 values dyn-421 asserts about the dyn-173 partition."""
    values: dict[str, str] = {}

    def put(description: str, value: object) -> None:
        if description in values:
            raise SystemExit(f"duplicate check description: {description}")
        values[description] = str(value)

    put("dyn-173 per-edge rows", len(d["edges"]))
    put("unique per-edge (sha256, edge_index) keys", len(d["labels"]))
    put("dyn-173 per-part rows", len(d["parts"]))
    put("unique per-part hashes", len(d["part_table"]))
    put("edges whose part is in the residual part table", sum(1 for sha, _ in d["labels"] if sha in d["part_table"]))
    put("residual parts carrying at least one edge", len(d["per_part"]))

    for sha, edge in sorted(d["labels"]):
        put(f"{sha} edge {edge} cause", d["labels"][(sha, edge)])

    for sha in sorted(d["per_part"]):
        row = d["part_table"][sha]
        counts = d["per_part"][sha]
        published = Counter(
            {
                "branch-bridge": int(row["cause_branch_bridge_edges"]),
                "acondicionamiento": int(row["cause_acondicionamiento_edges"]),
                "busqueda": int(row["cause_busqueda_edges"]),
                "otro": int(row["cause_otro_edges"]),
            }
        )
        put(f"{sha} cause edge counts", "/".join(str(counts[cause]) for cause in CAUSES))
        put(f"{sha} primary cause", d["primary"][sha])
        put(f"{sha} phase-1 failing edges", sum(counts.values()))
        put(f"{sha} cause counts sum to phase-1 edges", sum(counts.values()))
        put(f"{sha} published primary is a max-count cause", published[row["primary_cause"]] == max(published.values()))

    for cause in CAUSES:
        put(f"{cause} edge total", d["totals"][cause])
        put(f"{cause} parts with cause", len(d["carrying"][cause]))
        put(f"{cause} parts where primary", d["primary_totals"][cause])

    for failure in sorted(d["class_table"]):
        put(f"{failure} edge total", d["class_edges"][failure])
        put(f"{failure} part count", len(d["class_parts"][failure]))
        put(f"{failure} edges outside published cause mapping", d["unmapped"][failure])

    put("cause edge total is the phase-1 residual total", sum(d["totals"].values()))
    put("unclassified edges", d["totals"]["otro"])
    put("part union over causes", len(d["per_part"]))
    put("parts carrying more than one cause", d["multi"])
    put("parts with a primary cause", len(d["primary"]))

    for metric in SUMMARY_METRICS:
        put(f"dyn-173 summary {metric}", d["summary"][metric])
    return values


def block(
    rows: list[dict[str, str]],
    prefix: str,
    inner_category: str,
    inner_reference: dict[str, tuple[str, str]] | None,
    core: dict[str, str],
    cause_totals: Counter[str],
) -> dict[str, tuple[str, str]]:
    """The 21 assertions a checks CSV makes about itself and its audit block.

    ``inner_reference`` is the audit block recomputed from its own source
    CSVs; at the deepest level it is ``None`` and the block is only checked
    for internal consistency (expected equals observed).
    """
    pairs: dict[str, tuple[str, str]] = {}

    def put(description: str, expected: object, observed: object) -> None:
        pairs[description] = (str(expected), str(observed))

    matching = sum(1 for row in rows if row["result"] == "MATCH")
    put("checks rows", len(rows), len(rows))
    put("matching rows", len(rows), matching)
    put("mismatching rows", 0, len(rows) - matching)
    put("rows whose expected equals observed", len(rows), sum(1 for row in rows if row["expected"] == row["observed"]))
    for category in BASE_CATEGORIES + (inner_category,):
        count = sum(1 for row in rows if row["category"] == category)
        put(f"{category} checks", count, count)

    ids = [row["check_id"] for row in rows]
    span = f"{prefix}0001..{prefix}{len(ids):04d}"
    contiguous = ids == [f"{prefix}{index:04d}" for index in range(1, len(ids) + 1)]
    put("check id sequence is contiguous", span, span if contiguous else "not contiguous")

    core_rows = [row for row in rows if row["category"] in BASE_CATEGORIES]
    aligned = [row for row in core_rows if row["description"] in core]
    put("core rows aligned by description with this recount", len(core), len(aligned))
    put(
        "core rows whose expected/observed differ from derived",
        0,
        sum(1 for row in aligned if row["observed"] != core[row["description"]]),
    )

    cause_rows = {row["description"]: row for row in rows if row["category"] == "cause"}
    for cause in CAUSES[:3]:
        row = cause_rows.get(f"{cause} edge total")
        put(f"partition {cause} edges", cause_totals[cause], row["observed"] if row else "missing")

    audit_rows = {row["description"]: row for row in rows if row["category"] == inner_category}
    if inner_reference is None:
        put(f"{inner_category} audit rows aligned", len(audit_rows), len(audit_rows))
        put(
            f"{inner_category} audit rows whose expected/observed differ",
            0,
            sum(1 for row in audit_rows.values() if row["expected"] != row["observed"]),
        )
    else:
        shared = [description for description in inner_reference if description in audit_rows]
        put(f"{inner_category} audit rows aligned", len(inner_reference), len(shared))
        put(
            f"{inner_category} audit rows whose expected/observed differ",
            0,
            sum(
                1
                for description in shared
                if (audit_rows[description]["expected"], audit_rows[description]["observed"])
                != inner_reference[description]
            ),
        )
    return pairs


def audit_values(d: dict, core: dict[str, str]) -> dict[str, str]:
    """The 21 dyn-369 audit values dyn-421 asserts, rebuilt from source CSVs."""
    dyn369 = checks("dyn-369")
    dyn345 = checks("dyn-345")
    dyn309 = checks("dyn-309")
    block309 = block(dyn309, "E", "dyn-295", None, core, d["totals"])
    block345 = block(dyn345, "F", "dyn-309", block309, core, d["totals"])

    values: dict[str, str] = {}

    def put(description: str, value: object) -> None:
        if description in values:
            raise SystemExit(f"duplicate check description: {description}")
        values[description] = str(value)

    matching = sum(1 for row in dyn369 if row["result"] == "MATCH")
    put("checks rows", len(dyn369))
    put("matching rows", matching)
    put("mismatching rows", len(dyn369) - matching)
    put("rows whose expected equals observed", sum(1 for row in dyn369 if row["expected"] == row["observed"]))
    for category in BASE_CATEGORIES + ("dyn-345",):
        put(f"{category} checks", sum(1 for row in dyn369 if row["category"] == category))

    ids = [row["check_id"] for row in dyn369]
    contiguous = ids == [f"F{index:04d}" for index in range(1, len(ids) + 1)]
    put("check id sequence is contiguous", f"F0001..F{len(ids):04d}" if contiguous else "not contiguous")

    core_rows = [row for row in dyn369 if row["category"] in BASE_CATEGORIES]
    aligned = [row for row in core_rows if row["description"] in core]
    put("core rows aligned by description with this recount", len(aligned))
    put(
        "core rows whose expected/observed differ from derived",
        sum(1 for row in aligned if row["observed"] != core[row["description"]]),
    )

    cause_rows = {row["description"]: row for row in dyn369 if row["category"] == "cause"}
    for cause in CAUSES[:3]:
        row = cause_rows.get(f"{cause} edge total")
        put(f"partition {cause} edges", row["observed"] if row else "missing")

    audit_rows = {row["description"]: row for row in dyn369 if row["category"] == "dyn-345"}
    shared = [description for description in block345 if description in audit_rows]
    put("dyn-345 audit rows aligned", len(shared))
    put(
        "dyn-345 audit rows whose expected/observed differ",
        sum(
            1
            for description in shared
            if (audit_rows[description]["expected"], audit_rows[description]["observed"]) != block345[description]
        ),
    )
    return values


def reference() -> dict[str, str]:
    d = derive()
    core = core_values(d)
    audit = audit_values(d, core)
    overlap = set(core) & set(audit)
    if overlap:
        raise SystemExit(f"duplicate check descriptions: {sorted(overlap)}")
    return {**core, **audit}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--build", action="store_true", help=f"write {OUT.relative_to(ROOT)}")
    group.add_argument("--check", action="store_true", help="verify the committed checks CSV")
    args = parser.parse_args(argv)

    ref = reference()
    source = checks("dyn-421")
    missing = [row["description"] for row in source if row["description"] not in ref]
    extra = sorted(set(ref) - {row["description"] for row in source})
    if missing or extra:
        raise SystemExit(f"description mismatch: {len(missing)} missing, {len(extra)} extra {extra[:3]}")

    if args.build:
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(FIELDS)
            for index, row in enumerate(source, 1):
                expected = ref[row["description"]]
                observed = row["observed"]
                result = "MATCH" if expected == observed else "MISMATCH"
                writer.writerow([f"S{index:04d}", row["category"], row["description"], expected, observed, result])
        print(f"wrote {len(source)} checks to {OUT.relative_to(ROOT)}")
        return 0

    committed = parse_rows(OUT.read_text(encoding="utf-8"))
    source_ids = [row["check_id"] for row in source]
    source_contiguous = source_ids == [f"R{index:04d}" for index in range(1, len(source) + 1)]
    source_bad = [row["check_id"] for row in source if row["result"] != "MATCH"]
    core_rows = sum(1 for row in source if row["category"] in BASE_CATEGORIES)
    if len(committed) != len(source):
        print(f"row count {len(committed)} != dyn-421 rows {len(source)}")
        return 1
    mismatches = [
        row
        for row, origin in zip(committed, source)
        if row["description"] != origin["description"] or row["result"] != "MATCH"
    ]
    stale = [
        row
        for row, origin in zip(committed, source)
        if (row["expected"], row["observed"]) != (ref[origin["description"]], origin["observed"])
    ]
    print(
        f"{len(committed)} checks, {len(mismatches)} mismatches, {len(stale)} stale rows, "
        f"{len(source_bad)} non-MATCH dyn-421 rows, {core_rows} core rows, "
        f"{len(source) - core_rows} dyn-369 audit rows, ids contiguous {source_contiguous}"
    )
    if mismatches or stale or source_bad or not source_contiguous:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
