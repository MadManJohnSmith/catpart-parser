#!/usr/bin/env python3
"""Independent recount of dyn-168 (PalmDown5motors2 downstream diagnosis).

Recomputes every headline figure of
``docs/evidence/2026-12-12-dyn-168-palmdown-downstream.md`` from the
committed ``docs/evidence/data/dyn-168-palmdown-downstream.csv``
(42 stage rows), joined against ``manifests/corpus-manifest.csv``
for the file row and against ``src/catpart/geometry/composite.py``
for the ``NOISE_REL`` constant. No corpus payload is read; no
dyn-168 artifact is modified.

Cross-stage totals are re-derived explicitly: pool vertices walked
(93,522) vs distinct pool vertices (93,518). The 4-vertex gap is
checked two ways -- flat-minus-distinct and
sum(per-rep distinct)-distinct -- and, because every rep's distinct
count equals its pool-group walk count (no within-group
duplicates), the gap is accounted for as cross-group duplicates.

Exit code is 1 while any check mismatches.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN168_CSV = DATA / "dyn-168-palmdown-downstream.csv"
DYN168_MD = ROOT / "docs" / "evidence" / "2026-12-12-dyn-168-palmdown-downstream.md"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
COMPOSITE_PY = ROOT / "src" / "catpart" / "geometry" / "composite.py"

SHA = "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0"


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(r) for r in reader]


def esc(value: Any) -> str:
    return str(value).replace("\r", "\\r").replace("\n", "\\n")


def kv(text: str) -> dict[str, str]:
    return dict(re.findall(r"(\w+)=([^\s;]+)", text))


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(
        self, category: str, description: str, expected: Any, observed: Any
    ) -> None:
        self.n += 1
        exp, obs = esc(expected), esc(observed)
        self.checks.append(
            {
                "check_id": "C%03d" % self.n,
                "category": category,
                "description": description,
                "expected": exp,
                "observed": obs,
                "result": "MATCH" if exp == obs else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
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
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="checks CSV output path")
    args = parser.parse_args()

    a = Audit()
    _, rows = read_csv(DYN168_CSV)
    by = {(r["stage"], r["metric"]): r for r in rows}

    def val(stage: str, metric: str) -> str:
        return by[(stage, metric)]["value"]

    def det(stage: str, metric: str) -> str:
        return by[(stage, metric)]["detail"]

    # --- population: 42 rows, per-stage counts sum to the total ---
    a.add("population", "dyn-168 rows", 42, len(rows))
    a.add("population", "unique (stage,metric) pairs", 42, len(by))
    stage_counts = Counter(r["stage"] for r in rows)
    for stage, count in sorted(stage_counts.items()):
        a.add("population", f"rows in stage {stage}", count, stage_counts[stage])
    a.add("population", "per-stage counts sum to total", 42, sum(stage_counts.values()))

    # --- file row joined against the manifest ---
    file_bytes = int(val("file", "bytes"))
    a.add("file", "sha256", SHA, val("file", "sha256"))
    a.add(
        "file",
        "path basename",
        "PalmDown5motors2.CATPart",
        Path(det("file", "bytes")).name,
    )
    _, man = read_csv(MANIFEST)
    palm = [r for r in man if r["sha256"] == SHA]
    a.add("file", "manifest rows with dyn-168 sha256", 1, len(palm))
    if palm:
        m = palm[0]
        a.add("file", "manifest size_bytes == CSV bytes", file_bytes, m["size_bytes"])
        a.add("file", "manifest path", "model/PalmDown5motors2.CATPart", m["path"])
        a.add(
            "file",
            "CSV path ends with manifest local_path",
            True,
            det("file", "bytes").endswith(str(m["local_path"])),
        )
        a.add("file", "manifest split", "dev", m["split"])

    # --- locator ---
    kinds = det("locator", "valid_blocks").split(";")
    kind_counts = {k.rsplit(":", 1)[0]: int(k.rsplit(":", 1)[1]) for k in kinds}
    a.add(
        "locator",
        "valid_blocks detail sums to value",
        val("locator", "valid_blocks"),
        sum(kind_counts.values()),
    )
    a.add("locator", "valid block kinds", 11, len(kind_counts))
    a.add("locator", "CATStdCont blocks", 1, kind_counts.get("CATStdCont"))
    a.add("locator", "catstdcont_blocks value", 1, val("locator", "catstdcont_blocks"))
    span = kv(det("locator", "stdcont_0_span"))
    body_lo, body_hi = int(span["body_lo"]), int(span["body_hi"])
    a.add(
        "locator",
        "body_bytes == body_hi-body_lo",
        span["body_bytes"],
        body_hi - body_lo,
    )
    a.add("locator", "body_bytes (ticket figure)", 24685851, span["body_bytes"])
    a.add(
        "locator",
        "block_start == catstdcont detail offset",
        det("locator", "catstdcont_blocks"),
        span["block_start"],
    )
    a.add(
        "locator",
        "block_start < origin < body_lo < body_hi <= file bytes",
        True,
        int(span["block_start"])
        < int(span["origin"])
        < body_lo
        < body_hi
        <= file_bytes,
    )
    a.add(
        "locator",
        "d8_outer < file bytes",
        True,
        int(val("locator", "d8_outer")) < file_bytes,
    )
    a.add(
        "locator",
        "span located under shipped law",
        "located/shipped",
        f"{val('locator', 'stdcont_0_span')}/{span['tail_law']}",
    )

    # --- pool decoder ---
    groups = re.findall(r"@(\d+):count=(\d+)", det("pool-decoder", "pool_groups"))
    goffs = [int(o) for o, _ in groups]
    gcounts = [int(c) for _, c in groups]
    a.add(
        "pool",
        "pool_groups value == parsed groups",
        val("pool-decoder", "pool_groups"),
        len(groups),
    )
    a.add(
        "pool",
        "sum of group counts == pool_vertices",
        val("pool-decoder", "pool_vertices"),
        sum(gcounts),
    )
    a.add(
        "pool",
        "pool_vertices (ticket figure)",
        93522,
        val("pool-decoder", "pool_vertices"),
    )
    a.add(
        "pool", "group offsets strictly increasing", True, goffs == sorted(set(goffs))
    )
    a.add(
        "pool",
        "group offsets inside located body",
        True,
        all(body_lo <= o < body_hi for o in goffs),
    )
    wrappers = {
        k.rsplit(":", 1)[0]: int(k.rsplit(":", 1)[1])
        for k in det("pool-decoder", "wrapper_kinds").split(";")
    }
    a.add(
        "pool",
        "wrapper kinds sum to value",
        val("pool-decoder", "wrapper_kinds"),
        sum(wrappers.values()),
    )
    a.add("pool", "0106 wrappers == pool groups", len(groups), wrappers.get("0106"))
    a.add(
        "pool",
        "has_composite_space",
        "True",
        val("pool-decoder", "has_composite_space"),
    )
    a.add(
        "pool",
        "vertex_records_in_body - pool_vertices (records outside groups)",
        8,
        int(val("pool-decoder", "vertex_records_in_body")) - sum(gcounts),
    )
    a.add(
        "facet",
        "clean facet scan skipped",
        "composite-space",
        val("facet-scan", "skipped"),
    )

    # --- mixed-write absorption ---
    dist_detail = det("mixedwrite-absorption", "distinct_pool_vertices")
    flat = int(re.search(r"flat pool vertices (\d+)", dist_detail).group(1))
    distinct_total = int(val("mixedwrite-absorption", "distinct_pool_vertices"))
    a.add(
        "absorption", "flat pool vertices == pool_vertices walked", sum(gcounts), flat
    )
    a.add("absorption", "distinct_pool_vertices (ticket figure)", 93518, distinct_total)
    a.add("absorption", "walked - distinct gap", 4, flat - distinct_total)

    reps = []
    for k in range(3):
        v = kv(val("mixedwrite-absorption", f"rep{k}"))
        d = kv(det("mixedwrite-absorption", f"rep{k}"))
        reps.append((v, d))
        a.add(
            "absorption",
            f"rep{k} distinct == group walk count (no within-group dups)",
            gcounts[k],
            v["distinct"],
        )
        a.add(
            "absorption",
            f"rep{k} group offset matches pool group",
            goffs[k],
            int(
                re.search(
                    r"group@(\d+)", det("mixedwrite-absorption", f"rep{k}")
                ).group(1)
            ),
        )
        a.add("absorption", f"rep{k} pts == elem", v["elem"], v["pts"])
        a.add(
            "absorption",
            f"rep{k} distinct-elem == missing",
            v["missing"],
            int(v["distinct"]) - int(v["elem"]),
        )
        a.add(
            "absorption",
            f"rep{k} write_count == 3*elem",
            d["write_count"],
            3 * int(v["elem"]),
        )
    sum_distinct = sum(int(v["distinct"]) for v, _ in reps)
    a.add("absorption", "sum(per-rep distinct) == flat walked", flat, sum_distinct)
    a.add(
        "absorption",
        "sum(per-rep distinct) - global distinct (cross-group dups)",
        flat - distinct_total,
        sum_distinct - distinct_total,
    )
    a.add(
        "absorption",
        "total missing across reps",
        1,
        sum(int(v["missing"]) for v, _ in reps),
    )
    a.add(
        "absorption",
        "rep0 elem/distinct/missing (ticket figures)",
        "64538/64539/1",
        f"{reps[0][0]['elem']}/{reps[0][0]['distinct']}/{reps[0][0]['missing']}",
    )
    a.add("absorption", "token_nodes", 6, val("mixedwrite-absorption", "token_nodes"))
    undecoded = [r for r in rows if r["metric"].startswith("node@")]
    a.add("absorption", "undecoded token-node rows", 3, len(undecoded))
    a.add(
        "absorption",
        "undecoded rows all table-law failures",
        3,
        sum(1 for r in undecoded if r["value"] == "undecoded"),
    )

    err = det("store-export", "error_class")
    a.add(
        "absorption",
        "error text names 1 of 93518 absent",
        True,
        "1 of 93518 pool vertices are absent" in err,
    )
    a.add(
        "errors",
        "store-export and composite-decode error_class agree",
        val("composite-decode", "error_class"),
        val("store-export", "error_class"),
    )
    a.add(
        "errors",
        "store-export and composite-decode details identical",
        True,
        det("store-export", "error_class") == det("composite-decode", "error_class"),
    )
    a.add(
        "errors",
        "store-export verdict raised / full-export exported",
        "raised/exported",
        f"{val('store-export', 'verdict')}/{val('full-export', 'verdict')}",
    )

    # --- the single uncovered vertex ---
    mv = det("mixedwrite-absorption", "rep0_missing_vertex")
    idx = int(
        re.search(
            r"pool_walk_indices=\[(\d+)\]",
            val("mixedwrite-absorption", "rep0_missing_vertex"),
        ).group(1)
    )
    a.add("missing_vertex", "walk index inside rep0 group", True, 0 <= idx < gcounts[0])
    tol = float(re.search(r"tol_best_rel=([0-9.eE+-]+)", mv).group(1))
    noise_csv = float(re.search(r"NOISE_REL=([0-9.eE+-]+)", mv).group(1))
    noise_src = float(
        re.search(
            r"^NOISE_REL = ([0-9.eE+-]+)",
            COMPOSITE_PY.read_text(encoding="utf-8"),
            re.MULTILINE,
        ).group(1)
    )
    a.add(
        "missing_vertex",
        "CSV NOISE_REL == composite.py NOISE_REL",
        noise_src,
        noise_csv,
    )
    a.add("missing_vertex", "best tol > NOISE_REL", True, tol > noise_csv)
    a.add(
        "missing_vertex",
        "tol_best_rel rounds to dyn-168 headline 2.15e-05",
        "2.15e-05",
        f"{tol:.2e}",
    )
    occ_body = re.search(r"vrec_occurrences_in_body=(\d+)", mv).group(1)
    occ_file = re.search(r"vrec_occurrences_in_file=(\d+)", mv).group(1)
    a.add(
        "missing_vertex", "vrec occurrences body/file", "1/1", f"{occ_body}/{occ_file}"
    )
    occ = [
        int(x)
        for x in re.search(r"occ_offsets=\[([0-9, ]*)\]", mv).group(1).split(",")
        if x.strip()
    ]
    a.add(
        "missing_vertex",
        "occ_offsets lists the single occurrence inside body",
        True,
        len(occ) == 1 and body_lo <= occ[0] < body_hi,
    )
    in_reps = re.search(r"in_decoded_reps=(\d+)", mv).group(1)
    in_groups = re.search(r"in_other_pool_groups=(\S+)", mv).group(1)
    a.add(
        "missing_vertex",
        "absent from decoded reps / other groups",
        "0/[]",
        f"{in_reps}/{in_groups}",
    )

    # --- waiver shadow ---
    tri_total = 0
    for k in range(3):
        v, d = reps[k]
        al = kv(det("shadow-waiver", f"rep{k}_alignment"))
        a.add(
            "shadow",
            f"rep{k} alignment walk/pts/missing == absorption row",
            f"{gcounts[k]}/{v['elem']}/{v['missing']}",
            f"{al['walk']}/{al['pts']}/{al['missing']}",
        )
        a.add(
            "shadow",
            f"rep{k} walk == pts+missing (count equality)",
            True,
            int(al["walk"]) == int(al["pts"]) + int(al["missing"]),
        )
        a.add(
            "shadow",
            f"rep{k} order-preserving alignment recorded False",
            "False",
            val("shadow-waiver", f"rep{k}_alignment").split("=")[-1],
        )
        refs = kv(val("shadow-waiver", f"rep{k}_refs"))
        terr = re.search(r"\[(\d+), (\d+)\)", det("shadow-waiver", f"rep{k}_refs"))
        exp_end = int(reps[k + 1][1]["node"]) if k < 2 else body_hi
        a.add(
            "shadow",
            f"rep{k} territory == [region_end, next node/body_hi)",
            f"{d['region_end']}/{exp_end}",
            f"{terr.group(1)}/{terr.group(2)}",
        )
        a.add(
            "shadow", f"rep{k} max_ref == elem-1", int(v["elem"]) - 1, refs["max_ref"]
        )
        a.add(
            "shadow",
            f"rep{k} distinct_refs == elem (every slot referenced)",
            v["elem"],
            refs["distinct_refs"],
        )
        tri = kv(val("shadow-waiver", f"rep{k}_triangulation"))
        tri_total += int(tri["triangles"])
        if k == 0:
            a.add(
                "shadow",
                "rep0 triangulation (ticket figures)",
                "129208/1/False",
                f"{tri['triangles']}/{tri['degenerate']}/{tri['manifold']}",
            )
        else:
            a.add(
                "shadow",
                f"rep{k} triangulation degenerate/manifold",
                f"0/True",
                f"{tri['degenerate']}/{tri['manifold']}",
            )
    a.add("shadow", "rep triangles sum", 187197, tri_total)

    # --- fallback and mesh tail ---
    fb = kv(val("fallback", "surface_scan"))
    a.add(
        "fallback",
        "surface_scan all-zero counters",
        0,
        sum(int(x) for x in fb.values()),
    )
    a.add(
        "mesh",
        "mesh counts all zero",
        "0/0/0/0",
        "/".join(
            val("mesh", m)
            for m in ("vertex_count", "triangle_count", "len_vertices", "len_triangles")
        ),
    )
    a.add(
        "mesh",
        "warnings / l2_status / failed_check",
        "no-surface-display/fail/empty-mesh",
        f"{val('mesh', 'warnings')}/{val('mesh', 'l2_status')}/{val('mesh', 'l2_failed_check')}",
    )

    # --- dyn-168 note headlines present verbatim (comma-formatted) ---
    note = DYN168_MD.read_text(encoding="utf-8")
    for label, needle in [
        ("42 stage rows", "42 stage rows"),
        ("body bytes", "24,685,851"),
        ("pool vertices walked", "93,522"),
        ("distinct pool vertices", "93,518"),
        ("vertex records in body", "93,530"),
        ("rep0 shadow triangles", "129,208 triangles"),
        ("tol headline", "2.15e-05"),
    ]:
        a.add("note", f"note states {label}", True, needle in note)

    a.write(Path(args.out))
    for c in a.checks:
        print(
            f"{c['check_id']} {c['category']:<12} {c['result']:<8} {c['description']}"
        )
    print(f"\n{len(a.checks) - len(a.failures)}/{len(a.checks)} checks MATCH")
    for c in a.failures:
        print(
            f"MISMATCH {c['check_id']} [{c['category']}] {c['description']}: "
            f"expected={c['expected']!r} observed={c['observed']!r}"
        )
    return 1 if a.failures else 0


if __name__ == "__main__":
    sys.exit(main())
