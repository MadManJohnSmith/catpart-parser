#!/usr/bin/env python3
"""dyn-274: second independent recount of dyn-168 (PalmDown5motors2).

Re-derives the one-vertex absorption gap (1 of 93,518 distinct pool
vertices unabsorbed; rep 0: 64,539 distinct vs 64,538 elements) from the
committed dyn-168 stage CSV only. Nothing from the dyn-199 recount is
read or reused; no corpus payload is touched; dyn-168 files are read-only.

Every figure is parsed from the raw ``detail``/``value`` text of the
source rows, then checked against (a) the ticket figures and (b)
structural identities between rows that were not stated in dyn-168.

Exit code 1 if any check fails.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-274-dyn168-recount-checks.csv"

SHA = "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0"
NOISE_REL = 1e-5  # composite.py NOISE_REL, per the dyn-168 detail text


def load(path: Path) -> dict[tuple[str, str], tuple[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    table: dict[tuple[str, str], tuple[str, str]] = {}
    for stage, metric, value, detail in rows[1:]:
        key = (stage, metric)
        if key in table:
            raise SystemExit(f"duplicate source key {key}")
        table[key] = (value, detail)
    return table


def ints(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"-?\d+", text)]


def fields(text: str) -> dict[str, str]:
    return dict(re.findall(r"(\w+)=(\S+)", text))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    t = load(SOURCE)
    checks: list[tuple[str, str, object, object]] = []

    def check(category: str, what: str, expected: object, observed: object) -> None:
        checks.append((category, what, expected, observed))

    def v(stage: str, metric: str) -> str:
        return t[(stage, metric)][0]

    def d(stage: str, metric: str) -> str:
        return t[(stage, metric)][1]

    check("source", "source rows (excluding header)", 42, len(t))
    check("source", "sha256", SHA, v("file", "sha256"))

    # --- pool groups: parsed from the group list, not from the totals row
    groups = [
        (int(off), int(cnt))
        for off, cnt in re.findall(
            r"@(\d+):count=(\d+)",
            v("pool-decoder", "pool_groups") + d("pool-decoder", "pool_groups"),
        )
    ]
    check("pool", "groups parsed", 3, len(groups))
    check("pool", "walked vertices (sum of counts)", 93522, sum(c for _, c in groups))
    check(
        "pool",
        "walked vertices equals pool_vertices row",
        int(v("pool-decoder", "pool_vertices")),
        sum(c for _, c in groups),
    )
    check(
        "pool",
        "body vertex records minus walked",
        8,
        int(v("pool-decoder", "vertex_records_in_body")) - sum(c for _, c in groups),
    )

    # --- per-rep rows parsed independently
    reps = []
    for i in range(3):
        merged = {
            **fields(v("mixedwrite-absorption", f"rep{i}")),
            **fields(d("mixedwrite-absorption", f"rep{i}")),
        }
        rep = {k: int(x) for k, x in merged.items() if x.isdigit()}
        rep["group"] = int(
            re.search(r"group@(\d+)", d("mixedwrite-absorption", f"rep{i}")).group(1)
        )
        reps.append(rep)
    for i, rep in enumerate(reps):
        check(
            "rep",
            f"rep{i} group offset equals pool group {i}",
            groups[i][0],
            rep["group"],
        )
        check(
            "rep",
            f"rep{i} distinct equals group walk count",
            groups[i][1],
            rep["distinct"],
        )
        check("rep", f"rep{i} written pts equals elem", rep["elem"], rep["pts"])
        check(
            "rep",
            f"rep{i} missing equals distinct minus elem",
            rep["distinct"] - rep["elem"],
            rep["missing"],
        )
        check(
            "rep",
            f"rep{i} write_count is 3 words per element",
            3 * rep["elem"],
            rep["write_count"],
        )

    # --- the headline: surplus arithmetic
    missing_total = sum(r["missing"] for r in reps)
    check("headline", "rep0 distinct (ticket)", 64539, reps[0]["distinct"])
    check("headline", "rep0 elements (ticket)", 64538, reps[0]["elem"])
    check("headline", "total missing across reps", 1, missing_total)
    check(
        "headline",
        "reps with zero missing",
        2,
        sum(1 for r in reps if r["missing"] == 0),
    )
    check(
        "headline",
        "surplus equals pigeonhole bound on rep0",
        reps[0]["distinct"] - reps[0]["elem"],
        reps[0]["missing"],
    )
    check(
        "headline",
        "reps 1+2 distinct equal elem exactly",
        True,
        all(r["distinct"] == r["elem"] for r in reps[1:]),
    )

    # --- global distinct vs per-rep sum
    distinct_global = int(v("mixedwrite-absorption", "distinct_pool_vertices"))
    walked_flat = ints(d("mixedwrite-absorption", "distinct_pool_vertices"))[0]
    check("headline", "global distinct pool vertices (ticket)", 93518, distinct_global)
    check(
        "headline",
        "flat walked text equals pool walk sum",
        sum(c for _, c in groups),
        walked_flat,
    )
    check(
        "cross",
        "cross-group duplicates (sum distinct minus global)",
        4,
        sum(r["distinct"] for r in reps) - distinct_global,
    )
    raised = re.search(
        r"(\d+) of (\d+) pool vertices are absent", d("store-export", "error_class")
    )
    check(
        "cross",
        "raise text 'N of M' equals missing / global distinct",
        (missing_total, distinct_global),
        (int(raised.group(1)), int(raised.group(2))),
    )
    check(
        "cross",
        "composite-decode raise text equals store-export",
        d("store-export", "error_class"),
        d("composite-decode", "error_class"),
    )

    # --- the one missing vertex
    mv = d("mixedwrite-absorption", "rep0_missing_vertex")
    mf = fields(mv)
    walk_idx = ints(v("mixedwrite-absorption", "rep0_missing_vertex"))
    check("vertex", "missing vertex walk indices", [64404], walk_idx)
    check(
        "vertex", "walk index inside rep0 group", True, 0 <= walk_idx[0] < groups[0][1]
    )
    tol = float(mf["tol_best_rel"])
    check("vertex", "best tolerance exceeds NOISE_REL", True, tol > NOISE_REL)
    check(
        "vertex",
        "tolerance ratio to NOISE_REL (rounded 2dp)",
        2.15,
        round(tol / NOISE_REL, 2),
    )
    check("vertex", "occurrences in body", 1, int(mf["vrec_occurrences_in_body"]))
    check("vertex", "occurrences in whole file", 1, int(mf["vrec_occurrences_in_file"]))
    check("vertex", "decoded-rep hits", 0, int(mf["in_decoded_reps"]))
    check("vertex", "other-pool-group hits", "[]", mf["in_other_pool_groups"])
    occ = ints(mf["occ_offsets"])
    check("vertex", "single occurrence offset", [220129521], occ)
    check(
        "vertex",
        "occurrence lies between group0 and group1 starts",
        True,
        groups[0][0] < occ[0] < groups[1][0],
    )
    gap = occ[0] - groups[0][0]
    check(
        "vertex", "(offset - group0) divisible by 15 (observed, one point)", 0, gap % 15
    )
    check(
        "vertex",
        "(offset - group0) / 15 minus (walk index + 1)",
        0,
        gap // 15 - (walk_idx[0] + 1),
    )

    # --- region geometry identities (new, not stated in dyn-168)
    node_region = []
    for i in range(3):
        g = d("mixedwrite-absorption", f"rep{i}")
        node = int(re.search(r"node=(\d+)", g).group(1))
        end = int(re.search(r"region_end=(\d+)", g).group(1))
        node_region.append((node, end))
    for i, ((node, end), rep) in enumerate(zip(node_region, reps)):
        check(
            "region",
            f"rep{i} region bytes minus 4*write_count",
            48,
            (end - node) - 4 * rep["write_count"],
        )
    terr = []
    for i in range(3):
        m = re.search(r"territory=\[(\d+), (\d+)\)", d("shadow-waiver", f"rep{i}_refs"))
        terr.append((int(m.group(1)), int(m.group(2))))
    body_hi = int(re.search(r"body_hi=(\d+)", d("locator", "stdcont_0_span")).group(1))
    for i in range(3):
        check(
            "region",
            f"rep{i} territory starts at region_end",
            node_region[i][1],
            terr[i][0],
        )
    check("region", "rep0 territory ends at rep1 node", node_region[1][0], terr[0][1])
    check("region", "rep1 territory ends at rep2 node", node_region[2][0], terr[1][1])
    check("region", "rep2 territory ends at body_hi", body_hi, terr[2][1])
    check(
        "region",
        "territories tile with the rep nodes (no overlap)",
        True,
        all(node_region[i][1] <= terr[i][0] < terr[i][1] for i in range(3)),
    )

    # --- shadow refs: every element slot referenced
    for i, rep in enumerate(reps):
        r = fields(v("shadow-waiver", f"rep{i}_refs"))
        check(
            "shadow",
            f"rep{i} max_ref equals elem minus 1",
            rep["elem"] - 1,
            int(r["max_ref"]),
        )
        check(
            "shadow",
            f"rep{i} distinct_refs equals elem",
            rep["elem"],
            int(r["distinct_refs"]),
        )
    tri = [fields(v("shadow-waiver", f"rep{i}_triangulation")) for i in range(3)]
    check("shadow", "rep0 triangles", 129208, int(tri[0]["triangles"]))
    check("shadow", "rep0 degenerate", 1, int(tri[0]["degenerate"]))
    check(
        "shadow",
        "manifold flags rep0/1/2",
        ["False", "True", "True"],
        [x["manifold"] for x in tri],
    )
    check(
        "shadow",
        "reps with degenerate triangles",
        1,
        sum(1 for x in tri if int(x["degenerate"]) > 0),
    )
    check(
        "shadow",
        "total shadow triangles",
        187197,
        sum(int(x["triangles"]) for x in tri),
    )

    # --- tail: nothing exported
    check("tail", "mesh vertex_count", 0, int(v("mesh", "vertex_count")))
    check("tail", "mesh triangle_count", 0, int(v("mesh", "triangle_count")))
    check("tail", "l2 failed check", "empty-mesh", v("mesh", "l2_failed_check"))
    check(
        "tail",
        "surface census all zero",
        0,
        sum(int(x) for x in re.findall(r"=(\d+)", v("fallback", "surface_scan"))),
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    failed = 0
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ["check_id", "category", "description", "expected", "observed", "result"]
        )
        for n, (category, what, expected, observed) in enumerate(checks, 1):
            ok = expected == observed
            failed += not ok
            writer.writerow(
                [
                    f"R{n:03d}",
                    category,
                    what,
                    expected,
                    observed,
                    "MATCH" if ok else "MISMATCH",
                ]
            )
    print(f"{len(checks) - failed}/{len(checks)} checks MATCH -> {args.out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
