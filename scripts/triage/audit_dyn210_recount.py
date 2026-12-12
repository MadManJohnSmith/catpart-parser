#!/usr/bin/env python3
"""Independent recount of dyn-210 (the recount of dyn-199, of dyn-168).

Every figure dyn-210 claims is re-derived here from the committed
dyn-168 CSV (``docs/evidence/data/dyn-168-palmdown-downstream.csv``,
42 stage rows), the corpus manifest row for the PalmDown file and
the shipped ``NOISE_REL`` constant in
``src/catpart/geometry/composite.py``.  The ``expected`` column of
the first 122 checks is taken from dyn-210's own checks CSV (by
description), so a drift in either dyn-168 or dyn-210 breaks a
check; the ``observed`` column is always recomputed from dyn-168
inputs (or, for the dyn-199 meta-descriptions, from the dyn-199
artefact itself), never copied from dyn-210 aggregates.  A further
meta block checks the dyn-210 artefact itself (122 rows,
sequential ids, all MATCH, first 109 rows byte-identical to
dyn-199's checks, headline figures present in its note) and that
dyn-210's script still regenerates its checks byte-for-byte.

Key cross-stage relation, re-derived two ways: walked pool
vertices 93,522 minus distinct pool vertices 93,518 = 4, and
sum(per-rep distinct) minus global distinct = 4.

Reads no corpus payload.  Exit code is 1 while any check fails.
"""

from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN168_CSV = DATA / "dyn-168-palmdown-downstream.csv"
DYN168_MD = ROOT / "docs" / "evidence" / "2026-12-12-dyn-168-palmdown-downstream.md"
DYN199_CSV = DATA / "dyn-199-dyn168-recount-checks.csv"
DYN199_MD = ROOT / "docs" / "evidence" / "2026-12-12-dyn-199-dyn168-recount.md"
DYN199_SCRIPT = ROOT / "scripts" / "triage" / "audit_dyn168_recount.py"
DYN210_CSV = DATA / "dyn-210-dyn199-recount-checks.csv"
DYN210_MD = ROOT / "docs" / "evidence" / "2026-12-12-dyn-210-dyn199-recount.md"
DYN210_SCRIPT = ROOT / "scripts" / "triage" / "audit_dyn199_recount.py"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
COMPOSITE_PY = ROOT / "src" / "catpart" / "geometry" / "composite.py"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def read_header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle).fieldnames or [])


def pairs(text: str) -> dict[str, str]:
    return dict(re.findall(r"([A-Za-z_]\w*)=([^\s;]+)", text))


def single(pattern: str, text: str) -> str:
    match = re.search(pattern, text)
    if match is None:
        raise ValueError(f"pattern not found: {pattern}")
    return match.group(1)


class Recorder:
    """Collects checks; the first block expects dyn-210's numbers."""

    def __init__(self, prior_expected: dict[str, str]) -> None:
        self.prior = prior_expected
        self.rows: list[dict[str, str]] = []

    def prior_check(self, category: str, description: str, observed: Any) -> None:
        self._add(category, description, self.prior[description], observed)

    def check(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self._add(category, description, expected, observed)

    def _add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        exp, obs = str(expected), str(observed)
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:03d}",
                "category": category,
                "description": description,
                "expected": exp,
                "observed": obs,
                "result": "MATCH" if exp == obs else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [row for row in self.rows if row["result"] == "MISMATCH"]

    def write(self, out: Path) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="checks CSV output path")
    args = parser.parse_args()

    prior_rows = read_rows(DYN210_CSV)
    prior_expected = {row["description"]: row["expected"] for row in prior_rows}
    rec = Recorder(prior_expected)
    add = rec.prior_check

    stages = read_rows(DYN168_CSV)
    by_key = {(row["stage"], row["metric"]): row for row in stages}

    def value(stage: str, metric: str) -> str:
        return by_key[(stage, metric)]["value"]

    def detail(stage: str, metric: str) -> str:
        return by_key[(stage, metric)]["detail"]

    # Population of the dyn-168 stage table.
    add("population", "dyn-168 rows", len(stages))
    add("population", "unique (stage,metric) pairs", len(by_key))
    per_stage = Counter(row["stage"] for row in stages)
    for stage in sorted(per_stage):
        add("population", f"rows in stage {stage}", per_stage[stage])
    add("population", "per-stage counts sum to total", sum(per_stage.values()))

    # File identity, joined against the corpus manifest.
    file_bytes = int(value("file", "bytes"))
    sha = value("file", "sha256")
    add("file", "sha256", sha)
    add("file", "path basename", Path(detail("file", "bytes")).name)
    manifest_hits = [row for row in read_rows(MANIFEST) if row["sha256"] == sha]
    add("file", "manifest rows with dyn-168 sha256", len(manifest_hits))
    if manifest_hits:
        hit = manifest_hits[0]
        add("file", "manifest size_bytes == CSV bytes", hit["size_bytes"])
        add("file", "manifest path", hit["path"])
        add("file", "CSV path ends with manifest local_path", detail("file", "bytes").endswith(hit["local_path"]))
        add("file", "manifest split", hit["split"])

    # Locator span arithmetic.
    block_kinds = {}
    for item in detail("locator", "valid_blocks").split(";"):
        kind, _, count = item.rpartition(":")
        block_kinds[kind] = int(count)
    span = pairs(detail("locator", "stdcont_0_span"))
    body_lo, body_hi = int(span["body_lo"]), int(span["body_hi"])
    add("locator", "valid_blocks detail sums to value", sum(block_kinds.values()))
    add("locator", "valid block kinds", len(block_kinds))
    add("locator", "CATStdCont blocks", block_kinds.get("CATStdCont", ""))
    add("locator", "catstdcont_blocks value", value("locator", "catstdcont_blocks"))
    add("locator", "body_bytes == body_hi-body_lo", body_hi - body_lo)
    add("locator", "body_bytes (ticket figure)", span["body_bytes"])
    add("locator", "block_start == catstdcont detail offset", span["block_start"])
    add(
        "locator",
        "block_start < origin < body_lo < body_hi <= file bytes",
        int(span["block_start"]) < int(span["origin"]) < body_lo < body_hi <= file_bytes,
    )
    add("locator", "d8_outer < file bytes", int(value("locator", "d8_outer")) < file_bytes)
    add(
        "locator",
        "span located under shipped law",
        f"{value('locator', 'stdcont_0_span')}/{span['tail_law']}",
    )

    # Pool decoder groups and wrappers.
    group_pairs = re.findall(r"@(\d+):count=(\d+)", detail("pool-decoder", "pool_groups"))
    offsets = [int(off) for off, _ in group_pairs]
    counts = [int(cnt) for _, cnt in group_pairs]
    walked = sum(counts)
    add("pool", "pool_groups value == parsed groups", len(group_pairs))
    add("pool", "sum of group counts == pool_vertices", walked)
    add("pool", "pool_vertices (ticket figure)", value("pool-decoder", "pool_vertices"))
    add("pool", "group offsets strictly increasing", offsets == sorted(offsets) and len(set(offsets)) == len(offsets))
    add("pool", "group offsets inside located body", all(body_lo <= off < body_hi for off in offsets))
    wrappers = {}
    for item in detail("pool-decoder", "wrapper_kinds").split(";"):
        kind, _, count = item.rpartition(":")
        wrappers[kind] = int(count)
    add("pool", "wrapper kinds sum to value", sum(wrappers.values()))
    add("pool", "0106 wrappers == pool groups", wrappers.get("0106", ""))
    add("pool", "has_composite_space", value("pool-decoder", "has_composite_space"))
    add(
        "pool",
        "vertex_records_in_body - pool_vertices (records outside groups)",
        int(value("pool-decoder", "vertex_records_in_body")) - walked,
    )
    add("facet", "clean facet scan skipped", value("facet-scan", "skipped"))

    # Mixed-write absorption and the 93,522 vs 93,518 gap.
    distinct_total = int(value("mixedwrite-absorption", "distinct_pool_vertices"))
    flat_walked = int(single(r"flat pool vertices (\d+)", detail("mixedwrite-absorption", "distinct_pool_vertices")))
    add("absorption", "flat pool vertices == pool_vertices walked", flat_walked)
    add("absorption", "distinct_pool_vertices (ticket figure)", distinct_total)
    add("absorption", "walked - distinct gap", flat_walked - distinct_total)

    absorb_values: list[dict[str, str]] = []
    for rep in range(3):
        vals = pairs(value("mixedwrite-absorption", f"rep{rep}"))
        absorb_values.append(vals)
        add("absorption", f"rep{rep} distinct == group walk count (no within-group dups)", vals["distinct"])
        add(
            "absorption",
            f"rep{rep} group offset matches pool group",
            int(single(r"group@(\d+)", detail("mixedwrite-absorption", f"rep{rep}"))),
        )
        add("absorption", f"rep{rep} pts == elem", vals["pts"])
        add("absorption", f"rep{rep} distinct-elem == missing", int(vals["distinct"]) - int(vals["elem"]))
        add("absorption", f"rep{rep} write_count == 3*elem", 3 * int(vals["elem"]))
    add("absorption", "sum(per-rep distinct) == flat walked", sum(int(v["distinct"]) for v in absorb_values))
    add(
        "absorption",
        "sum(per-rep distinct) - global distinct (cross-group dups)",
        sum(int(v["distinct"]) for v in absorb_values) - distinct_total,
    )
    add("absorption", "total missing across reps", sum(int(v["missing"]) for v in absorb_values))
    add(
        "absorption",
        "rep0 elem/distinct/missing (ticket figures)",
        "/".join(absorb_values[0][key] for key in ("elem", "distinct", "missing")),
    )
    add("absorption", "token_nodes", value("mixedwrite-absorption", "token_nodes"))
    node_rows = [row for row in stages if row["metric"].startswith("node@")]
    add("absorption", "undecoded token-node rows", len(node_rows))
    add("absorption", "undecoded rows all table-law failures", sum(row["value"] == "undecoded" for row in node_rows))
    add(
        "absorption",
        "error text names 1 of 93518 absent",
        f"1 of {distinct_total} pool vertices are absent" in detail("store-export", "error_class"),
    )
    add("errors", "store-export and composite-decode error_class agree", value("store-export", "error_class"))
    add(
        "errors",
        "store-export and composite-decode details identical",
        detail("store-export", "error_class") == detail("composite-decode", "error_class"),
    )
    add(
        "errors",
        "store-export verdict raised / full-export exported",
        f"{value('store-export', 'verdict')}/{value('full-export', 'verdict')}",
    )

    # The single uncovered rep0 vertex.
    missing_detail = detail("mixedwrite-absorption", "rep0_missing_vertex")
    walk_index = int(single(r"pool_walk_indices=\[(\d+)\]", value("mixedwrite-absorption", "rep0_missing_vertex")))
    add("missing_vertex", "walk index inside rep0 group", 0 <= walk_index < counts[0])
    tol_best = float(single(r"tol_best_rel=([0-9.eE+-]+)", missing_detail))
    noise_in_csv = float(single(r"NOISE_REL=([0-9.eE+-]+)", missing_detail))
    noise_in_src = float(single(r"(?m)^NOISE_REL = ([0-9.eE+-]+)", COMPOSITE_PY.read_text(encoding="utf-8")))
    add("missing_vertex", "CSV NOISE_REL == composite.py NOISE_REL", noise_in_src)
    add("missing_vertex", "best tol > NOISE_REL", tol_best > noise_in_csv)
    add("missing_vertex", "tol_best_rel rounds to dyn-168 headline 2.15e-05", f"{tol_best:.2e}")
    add(
        "missing_vertex",
        "vrec occurrences body/file",
        "/".join(
            single(pattern, missing_detail)
            for pattern in (r"vrec_occurrences_in_body=(\d+)", r"vrec_occurrences_in_file=(\d+)")
        ),
    )
    occ_offsets = [int(x) for x in single(r"occ_offsets=\[([0-9, ]*)\]", missing_detail).split(",") if x.strip()]
    add(
        "missing_vertex",
        "occ_offsets lists the single occurrence inside body",
        len(occ_offsets) == 1 and body_lo <= occ_offsets[0] < body_hi,
    )
    in_reps = single(r"in_decoded_reps=(\d+)", missing_detail)
    in_groups = single(r"in_other_pool_groups=(\S+)", missing_detail)
    add(
        "missing_vertex",
        "absent from decoded reps / other groups",
        f"{in_reps}/{in_groups}",
    )

    # Per-rep waiver shadow: alignment, refs, territory, triangulation.
    triangle_total = 0
    for rep in range(3):
        alignment = pairs(detail("shadow-waiver", f"rep{rep}_alignment"))
        add(
            "shadow",
            f"rep{rep} alignment walk/pts/missing == absorption row",
            "/".join(alignment[key] for key in ("walk", "pts", "missing")),
        )
        add(
            "shadow",
            f"rep{rep} walk == pts+missing (count equality)",
            int(alignment["walk"]) == int(alignment["pts"]) + int(alignment["missing"]),
        )
        add(
            "shadow",
            f"rep{rep} order-preserving alignment recorded False",
            value("shadow-waiver", f"rep{rep}_alignment").split("=")[-1],
        )
        refs = pairs(value("shadow-waiver", f"rep{rep}_refs"))
        terr_match = re.search(r"\[(\d+),\s*(\d+)\)", detail("shadow-waiver", f"rep{rep}_refs"))
        if terr_match is None:
            terr_start, terr_end = "", ""
        else:
            terr_start, terr_end = terr_match.groups()
        add(
            "shadow",
            f"rep{rep} territory == [region_end, next node/body_hi)",
            f"{terr_start}/{terr_end}",
        )
        add("shadow", f"rep{rep} max_ref == elem-1", refs["max_ref"])
        add("shadow", f"rep{rep} distinct_refs == elem (every slot referenced)", refs["distinct_refs"])
        tri = pairs(value("shadow-waiver", f"rep{rep}_triangulation"))
        triangle_total += int(tri["triangles"])
        if rep == 0:
            add(
                "shadow",
                "rep0 triangulation (ticket figures)",
                "/".join(tri[key] for key in ("triangles", "degenerate", "manifold")),
            )
        else:
            add(
                "shadow",
                f"rep{rep} triangulation degenerate/manifold",
                f"{tri['degenerate']}/{tri['manifold']}",
            )
    add("shadow", "rep triangles sum", triangle_total)

    # Fallback / mesh tail and dyn-168 note headlines.
    fallback = pairs(value("fallback", "surface_scan"))
    add("fallback", "surface_scan all-zero counters", sum(int(v) for v in fallback.values()))
    add(
        "mesh",
        "mesh counts all zero",
        "/".join(value("mesh", name) for name in ("vertex_count", "triangle_count", "len_vertices", "len_triangles")),
    )
    add(
        "mesh",
        "warnings / l2_status / failed_check",
        "/".join(value("mesh", name) for name in ("warnings", "l2_status", "l2_failed_check")),
    )
    dyn168_note = DYN168_MD.read_text(encoding="utf-8")
    for label, needle in [
        ("42 stage rows", "42 stage rows"),
        ("body bytes", "24,685,851"),
        ("pool vertices walked", "93,522"),
        ("distinct pool vertices", "93,518"),
        ("vertex records in body", "93,530"),
        ("rep0 shadow triangles", "129,208 triangles"),
        ("tol headline", "2.15e-05"),
    ]:
        add("note", f"note states {label}", needle in dyn168_note)

    # Meta-checks on the dyn-199 artefact itself (dyn-210 C110-C122),
    # re-derived here from the dyn-199 files, not from dyn-210.
    rows199 = read_rows(DYN199_CSV)
    add("dyn199_file", "dyn199 checks rows", len(rows199))
    sequential199 = [row["check_id"] for row in rows199] == [f"C{i:03d}" for i in range(1, 110)]
    add("dyn199_file", "dyn199 check_ids sequential C001..C109", sequential199)
    add("dyn199_file", "dyn199 results all MATCH", sum(row["result"] == "MATCH" for row in rows199))
    add(
        "dyn199_file",
        "dyn199 expected == observed on every row",
        sum(row["expected"] == row["observed"] for row in rows199),
    )
    add(
        "dyn199_file",
        "dyn199 checks header fields",
        ",".join(read_header(DYN199_CSV)),
    )
    dyn199_note = DYN199_MD.read_text(encoding="utf-8")
    for label, needle in [
        ("109 of 109 verdict", "109 of 109"),
        ("body bytes", "24,685,851"),
        ("pool vertices walked", "93,522"),
        ("distinct pool vertices", "93,518"),
        ("shadow rep0 triangles", "129,208 triangles"),
        ("full-precision tol", "2.152953761515491e-05"),
        ("cross-group gap explanation", "cross-group"),
    ]:
        add("dyn199_note", f"dyn199 note states {label}", needle in dyn199_note)
    with tempfile.TemporaryDirectory() as tmp:
        regenerated = Path(tmp) / "dyn199-checks.csv"
        proc = subprocess.run(
            [sys.executable, str(DYN199_SCRIPT), "--out", str(regenerated)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        same199 = (
            proc.returncode == 0
            and regenerated.exists()
            and regenerated.read_bytes() == DYN199_CSV.read_bytes()
        )
    add("dyn199_script", "dyn199 script regenerates its checks byte-for-byte", same199)

    # Meta-checks on the dyn-210 artefact itself.
    rec.check("dyn210_file", "dyn210 checks rows", 122, len(prior_rows))
    sequential210 = [row["check_id"] for row in prior_rows] == [f"C{i:03d}" for i in range(1, 123)]
    rec.check("dyn210_file", "dyn210 check_ids sequential C001..C122", True, sequential210)
    rec.check("dyn210_file", "dyn210 results all MATCH", 122, sum(row["result"] == "MATCH" for row in prior_rows))
    rec.check(
        "dyn210_file",
        "dyn210 expected == observed on every row",
        122,
        sum(row["expected"] == row["observed"] for row in prior_rows),
    )
    rec.check(
        "dyn210_file",
        "dyn210 checks header fields",
        ",".join(FIELDS),
        ",".join(read_header(DYN210_CSV)),
    )
    rec.check(
        "dyn210_file",
        "dyn210 first 109 rows byte-identical to dyn199 checks",
        True,
        prior_rows[:109] == rows199,
    )
    dyn210_note = DYN210_MD.read_text(encoding="utf-8")
    for label, needle in [
        ("122 of 122 verdict", "122 of 122"),
        ("body bytes", "24,685,851"),
        ("pool vertices walked", "93,522"),
        ("distinct pool vertices", "93,518"),
        ("shadow rep0 triangles", "129,208 triangles"),
        ("full-precision tol", "2.152953761515491e-05"),
        ("cross-group gap explanation", "cross-group"),
    ]:
        rec.check("dyn210_note", f"dyn210 note states {label}", True, needle in dyn210_note)
    with tempfile.TemporaryDirectory() as tmp:
        regenerated = Path(tmp) / "dyn210-checks.csv"
        proc = subprocess.run(
            [sys.executable, str(DYN210_SCRIPT), "--out", str(regenerated)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        same210 = (
            proc.returncode == 0
            and regenerated.exists()
            and regenerated.read_bytes() == DYN210_CSV.read_bytes()
        )
    rec.check("dyn210_script", "dyn210 script regenerates its checks byte-for-byte", True, same210)

    rec.write(Path(args.out))
    for row in rec.rows:
        print(f"{row['check_id']} {row['category']:<14} {row['result']:<8} {row['description']}")
    print(f"\n{len(rec.rows) - len(rec.failures)}/{len(rec.rows)} checks MATCH")
    for row in rec.failures:
        print(
            f"MISMATCH {row['check_id']} [{row['category']}] {row['description']}: "
            f"expected={row['expected']!r} observed={row['observed']!r}"
        )
    return 1 if rec.failures else 0


if __name__ == "__main__":
    sys.exit(main())
