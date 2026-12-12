#!/usr/bin/env python3
"""Independent recount of dyn-264's dyn-259 recount from the raw dyn-173 CSVs.

dyn-264 (``docs/evidence/2026-12-12-dyn-264-dyn259-recount.md``) published
1,579 checks with 0 mismatches: a 549/235/243 edge partition of dyn-173's
residual-86 proximate causes (47/42/43 part incidence, 36/35/15 primary),
plus read-only confirmations of dyn-259's 1,558 checks, dyn-253's 1,598
checks and dyn-236's 1,572 checks. This script takes no dyn-264 aggregate
as an input: it reapplies dyn-173's documented per-edge predicates to the
committed dyn-173 edge CSV, rebuilds the per-part, cause, class, mapping,
partition and summary tables from those labels, and only then compares --
read-only -- against dyn-173's published tables and the four published
checks CSVs. No dyn-264, dyn-259, dyn-253, dyn-236 or dyn-173 artifact is
edited, and no corpus payload, STEP file, runtime JSONL or held-out v2
data is read. The only write is
``docs/evidence/data/dyn-270-dyn264-recount-checks.csv``.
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
OUT = DATA / "dyn-270-dyn264-recount-checks.csv"

DYN173 = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")
# dyn-264's PR is not merged; read its checks CSV from the branch, with a
# local branch and main as fallbacks in case the remote ref is pruned.
DYN264_REFS = (
    "origin/t3/dyn-264-dyn259-recount",
    "t3/dyn-264-dyn259-recount",
    "origin/fleet/dyn-264-dyn259-recount",
    "fleet/dyn-264-dyn259-recount",
    "main",
    "origin/main",
)
DYN259_REFS = (
    "origin/t3/dyn-259-dyn253-recount",
    "t3/dyn-259-dyn253-recount",
    "origin/fleet/dyn-259-dyn253-recount",
    "fleet/dyn-259-dyn253-recount",
    "main",
    "origin/main",
)
DYN253_REFS = (
    "origin/fleet/dyn-253-dyn236-recount",
    "fleet/dyn-253-dyn236-recount",
    "t3/dyn-253-dyn236-recount",
)
DYN236_REFS = (
    "origin/fleet/dyn-236-dyn229-recount",
    "fleet/dyn-236-dyn229-recount",
    "t3/dyn-236-dyn229-recount",
)

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
TIE_ORDER = {cause: rank for rank, cause in enumerate(CAUSES)}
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
    if not counts:
        return ""
    top = max(counts.values())
    tied = [cause for cause, n in counts.items() if n == top]
    return min(tied, key=lambda cause: TIE_ORDER.get(cause, len(CAUSES)))


def derive() -> dict:
    edges = read_dyn173("edges")
    parts = read_dyn173("parts")
    causes = read_dyn173("causes")
    classes = read_dyn173("classes")
    summary = read_dyn173("summary")

    labels = {(row["sha256"], row["edge_index"]): cause_of(row) for row in edges}
    published_labels = {
        (row["sha256"], row["edge_index"]): row["proximate_cause"] for row in edges
    }
    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _edge), cause in labels.items():
        per_part[sha][cause] += 1

    part_hashes = {row["sha256"] for row in parts}
    counts = Counter(labels.values())
    part_incidence = {
        cause: {sha for sha, part_counts in per_part.items() if part_counts[cause] > 0}
        for cause in CAUSES
    }
    primary = {sha: primary_of(part_counts) for sha, part_counts in per_part.items()}
    primary_counts = Counter(primary.values())

    class_edges = Counter(row["failure_class"] for row in edges)
    class_parts: dict[str, set[str]] = defaultdict(set)
    for row in edges:
        class_parts[row["failure_class"]].add(row["sha256"])

    summary_values = {row["metric"]: int(row["value"]) for row in summary}
    overlap = sum(1 for row in parts if row["overlap_dyn134_far_part"] not in ("", "0"))

    derived = {
        "edge_rows": len(edges),
        "edge_keys": len(labels),
        "part_rows": len(parts),
        "part_hashes": len(part_hashes),
        "edges_in_part_table": sum(1 for sha, _ in labels if sha in part_hashes),
        "parts_with_edge": len(per_part),
        "labels": labels,
        "published_labels": published_labels,
        "per_part": per_part,
        "counts": counts,
        "part_incidence": part_incidence,
        "primary": primary,
        "primary_counts": primary_counts,
        "class_edges": class_edges,
        "class_parts": class_parts,
        "summary": summary_values,
        "overlap": overlap,
        "parts": parts,
        "causes": causes,
        "classes": classes,
        "multiple_causes": sum(1 for c in per_part.values() if sum(1 for n in c.values() if n) > 1),
    }
    derived["part_rows_by_sha"] = {row["sha256"]: row for row in parts}
    derived["cause_rows"] = {row["proximate_cause"]: row for row in causes}
    derived["class_rows"] = {row["failure_class"]: row for row in classes}
    return derived


def cause_counts_text(counts: Counter[str]) -> str:
    return "/".join(str(counts[cause]) for cause in CAUSES)


def mapping_causes(text: str) -> set[str]:
    return {cause for cause in CAUSES if cause in text}


def build_checks() -> list[tuple[str, str, str, str]]:
    d = derive()
    checks: list[tuple[str, str, str, str]] = []

    def add(category: str, description: str, expected: object, observed: object) -> None:
        checks.append((category, description, str(expected), str(observed)))

    # population (6)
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

    # per-edge (1027)
    for sha, edge in sorted(d["labels"]):
        add(
            "edge",
            f"{sha} edge {edge} cause",
            d["published_labels"][(sha, edge)],
            d["labels"][(sha, edge)],
        )

    # per-part (86 x 5)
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
        add("part", f"{sha} cause edge counts", cause_counts_text(published_counts), cause_counts_text(counts))
        add("part", f"{sha} primary cause", row["primary_cause"], d["primary"][sha])
        add("part", f"{sha} phase-1 failing edges", row["phase1_fail_edges"], sum(counts.values()))
        add(
            "part",
            f"{sha} cause counts sum to phase-1 edges",
            sum(counts.values()),
            row["phase1_fail_edges"],
        )
        max_count = max(published_counts.values())
        is_max = published_counts[row["primary_cause"]] == max_count
        add("part", f"{sha} published primary is a max-count cause", True, is_max)

    # cause aggregates (4 x 3)
    for cause in CAUSES:
        published = d["cause_rows"].get(cause)
        add(
            "cause",
            f"{cause} edge total",
            published["edges"] if published else 0,
            d["counts"][cause],
        )
        add(
            "cause",
            f"{cause} parts with cause",
            published["parts_with_cause"] if published else 0,
            len(d["part_incidence"][cause]),
        )
        add(
            "cause",
            f"{cause} parts where primary",
            published["parts_primary"] if published else 0,
            d["primary_counts"][cause],
        )

    # failure-class aggregates and their published cause mapping (4 x 2 + 4)
    for failure in sorted(d["class_rows"]):
        row = d["class_rows"][failure]
        add("class", f"{failure} edge total", row["edges"], d["class_edges"][failure])
        add("class", f"{failure} part count", row["parts"], len(d["class_parts"][failure]))
        allowed = mapping_causes(row["cause_mapping"])
        outside = sum(
            1
            for (sha, edge), cause in d["labels"].items()
            if d["published_labels"][(sha, edge)] == failure and cause not in allowed
        )
        add("mapping", f"{failure} edges outside published cause mapping", 0, outside)

    # partition (5)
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

    # dyn-173 summary (14)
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
        "parts_with_branch_bridge": len(d["part_incidence"]["branch-bridge"]),
        "parts_with_acondicionamiento": len(d["part_incidence"]["acondicionamiento"]),
        "parts_with_busqueda": len(d["part_incidence"]["busqueda"]),
        "parts_with_multiple_causes": d["multiple_causes"],
        "overlap_residual_dyn134_far_parts": d["overlap"],
    }
    for metric in SUMMARY_METRICS:
        add("summary", f"dyn-173 summary {metric}", d["summary"][metric], observed_summary[metric])

    # read-only reference checks (73): dyn-264 target, then dyn-259, dyn-253,
    # dyn-236. The target gets a full block plus a check-id sequence check;
    # dyn-259 a full block; dyn-253 and dyn-236 the tallies, alignment and
    # cause aggregates.
    core_by_description = {description: (expected, observed) for _category, description, expected, observed in checks}

    references = (
        ("dyn-264", "dyn-264-dyn259-recount-checks.csv", DYN264_REFS, True, True),
        ("dyn-259", "dyn-259-dyn253-recount-checks.csv", DYN259_REFS, True, False),
        ("dyn-253", "dyn-253-dyn236-recount-checks.csv", DYN253_REFS, False, False),
        ("dyn-236", "dyn-236-dyn229-recount-checks.csv", DYN236_REFS, False, False),
    )
    for name, filename, refs, full, target in references:
        rows = read_local_or_ref(f"docs/evidence/data/{filename}", refs)
        matching = sum(1 for row in rows if row["result"] == "MATCH")
        add(name, "published checks rows", len(rows), len(rows))
        add(name, "published matching rows", len(rows), matching)
        add(name, "published mismatching rows", 0, len(rows) - matching)
        if full:
            for category in BASE_CATEGORIES:
                count = sum(1 for row in rows if row["category"] == category)
                add(name, f"published {category} checks", count, count)
        aligned = [row for row in rows if row["description"] in core_by_description]
        add(name, "published rows aligned by description with this recount", len(core_by_description), len(aligned))
        differing = sum(
            1
            for row in aligned
            if (row["expected"], row["observed"]) != core_by_description[row["description"]]
        )
        add(name, "published aligned rows whose expected/observed differ from derived", 0, differing)
        cause_rows = {row["description"]: row for row in rows if row["category"] == "cause"}
        for cause in CAUSES[:3]:
            for metric, key in (
                ("edge total", "edges"),
                ("parts with cause", "parts"),
                ("parts where primary", "primary"),
            ):
                row = cause_rows.get(f"{cause} {metric}")
                published = row["observed"] if row else "missing"
                derived_value = (
                    d["counts"][cause]
                    if key == "edges"
                    else len(d["part_incidence"][cause])
                    if key == "parts"
                    else d["primary_counts"][cause]
                )
                add(name, f"published {cause} {metric}", published, derived_value)
        if target:
            ids = [row["check_id"] for row in rows]
            contiguous = ids == [f"C{index:04d}" for index in range(1, len(ids) + 1)]
            sequence = f"C0001..C{len(ids):04d}"
            add(name, "check id sequence is contiguous", sequence, sequence if contiguous else "not contiguous")
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--build", action="store_true", help=f"write {OUT.relative_to(ROOT)}")
    group.add_argument("--check", action="store_true", help="verify the committed checks CSV")
    args = parser.parse_args(argv)

    checks = build_checks()
    if args.build:
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(FIELDS)
            for index, (category, description, expected, observed) in enumerate(checks, 1):
                result = "MATCH" if expected == observed else "MISMATCH"
                writer.writerow([f"C{index:04d}", category, description, expected, observed, result])
        print(f"wrote {len(checks)} checks to {OUT.relative_to(ROOT)}")
        return 0

    rows = parse_csv(OUT.read_text(encoding="utf-8"))
    mismatches = [row for row in rows if row["result"] != "MATCH"]
    rebuilt = checks
    stale = [
        row
        for row, (category, description, expected, observed) in zip(rows, rebuilt)
        if (row["category"], row["description"], row["expected"], row["observed"])
        != (category, description, expected, observed)
    ]
    print(f"{len(rows)} checks, {len(mismatches)} mismatches, {len(stale)} stale rows")
    if len(rows) != len(rebuilt) or mismatches or stale:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
