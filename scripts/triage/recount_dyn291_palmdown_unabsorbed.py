#!/usr/bin/env python3
"""dyn-291: third independent recount of the dyn-168 PalmDown absorption claim.

Reads only ``docs/evidence/data/dyn-168-palmdown-downstream.csv`` and
re-derives every figure from the raw ``value``/``detail`` cells with its own
parser. No aggregate of dyn-199 or dyn-274 is read. Writes the checks CSV and
exits 1 while any check mismatches.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-291-dyn274-recount-checks.csv"
FILE_SHA = "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0"
CSV_SHA = "3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183"
NOISE_REL = 1e-05
INT = r"(\d+)"


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def cell(rows: list[dict[str, str]], stage: str, metric: str) -> dict[str, str]:
    hits = [r for r in rows if r["stage"] == stage and r["metric"] == metric]
    if len(hits) != 1:
        raise SystemExit(f"{stage}/{metric}: expected 1 row, found {len(hits)}")
    return hits[0]


def kv(text: str) -> dict[str, str]:
    return dict(re.findall(r"(\w+)=(\S+)", text))


def derive(rows: list[dict[str, str]]) -> list[tuple[str, str, str, object, object]]:
    out: list[tuple[str, str, str, object, object]] = []

    def add(cat: str, desc: str, expected: object, observed: object) -> None:
        out.append((f"S{len(out) + 1:03d}", cat, desc, expected, observed))

    # source integrity
    add("source", "data rows", 42, len(rows))
    add(
        "source",
        "corpus file sha256 cell",
        FILE_SHA,
        cell(rows, "file", "sha256")["value"],
    )
    add(
        "source",
        "source CSV sha256 (integrity pin)",
        CSV_SHA,
        hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
    )
    add(
        "source",
        "distinct (stage,metric) keys",
        42,
        len({(r["stage"], r["metric"]) for r in rows}),
    )
    add("source", "stages present", 11, len({r["stage"] for r in rows}))

    # pool groups
    groups = re.findall(
        r"@(\d+):count=(\d+)", cell(rows, "pool-decoder", "pool_groups")["detail"]
    )
    starts = [int(a) for a, _ in groups]
    counts = [int(b) for _, b in groups]
    add("pool", "group count", 3, len(groups))
    add(
        "pool",
        "declared pool_groups value",
        3,
        int(cell(rows, "pool-decoder", "pool_groups")["value"]),
    )
    add("pool", "group counts", [64539, 14490, 14493], counts)
    walked = sum(counts)
    add("pool", "walked vertices (sum)", 93522, walked)
    add(
        "pool",
        "walked equals declared pool_vertices",
        int(cell(rows, "pool-decoder", "pool_vertices")["value"]),
        walked,
    )
    add("pool", "group starts strictly ascending", True, starts == sorted(set(starts)))
    distinct = int(
        cell(rows, "mixedwrite-absorption", "distinct_pool_vertices")["value"]
    )
    flat = int(
        re.search(
            INT,
            cell(rows, "mixedwrite-absorption", "distinct_pool_vertices")[
                "detail"
            ].split("vertices")[1],
        ).group(1)
    )
    add("pool", "global distinct", 93518, distinct)
    add("pool", "detail flat (with duplicates) equals walked", walked, flat)
    add("pool", "walked - distinct (duplicate slots)", 4, walked - distinct)

    # per-rep
    reps = []
    for i in range(3):
        r = cell(rows, "mixedwrite-absorption", f"rep{i}")
        f = kv(r["value"])
        g = re.search(
            r"group@(\d+) node=(\d+) region_end=(\d+) write_count=(\d+)", r["detail"]
        )
        reps.append(
            dict(
                elem=int(f["elem"]),
                pts=int(f["pts"]),
                distinct=int(f["distinct"]),
                missing=int(f["missing"]),
                law=f["law"],
                group=int(g.group(1)),
                node=int(g.group(2)),
                end=int(g.group(3)),
                words=int(g.group(4)),
            )
        )
    for i, rp in enumerate(reps):
        add("rep", f"rep{i} group start equals pool group {i}", starts[i], rp["group"])
        add(
            "rep", f"rep{i} distinct equals pool group count", counts[i], rp["distinct"]
        )
        add(
            "rep",
            f"rep{i} distinct - elem equals missing",
            rp["distinct"] - rp["elem"],
            rp["missing"],
        )
        add("rep", f"rep{i} pts equals elem", rp["elem"], rp["pts"])
        add("rep", f"rep{i} law", "flat", rp["law"])
        add(
            "rep",
            f"rep{i} region_end - node - 4*write_count (head bytes)",
            48,
            rp["end"] - rp["node"] - 4 * rp["words"],
        )
    add("rep", "missing per rep", [1, 0, 0], [rp["missing"] for rp in reps])
    add("rep", "elem per rep", [64538, 14490, 14493], [rp["elem"] for rp in reps])
    add("rep", "sum of per-rep distinct", 93522, sum(rp["distinct"] for rp in reps))
    add(
        "rep",
        "sum per-rep distinct - global distinct",
        4,
        sum(rp["distinct"] for rp in reps) - distinct,
    )
    add(
        "rep",
        "sum elem + total missing equals sum distinct",
        sum(rp["distinct"] for rp in reps),
        sum(rp["elem"] + rp["missing"] for rp in reps),
    )
    add(
        "rep",
        "nodes strictly ascending",
        True,
        all(reps[i]["node"] < reps[i + 1]["node"] for i in range(2)),
    )
    add(
        "rep",
        "token node offsets",
        [213136390, 213136540, 213136690],
        [
            int(m)
            for m in re.findall(
                r"node@(\d+)",
                " ".join(
                    r["metric"] for r in rows if r["stage"] == "mixedwrite-absorption"
                ),
            )
        ],
    )
    add(
        "rep",
        "token_nodes value",
        6,
        int(cell(rows, "mixedwrite-absorption", "token_nodes")["value"]),
    )
    add(
        "rep",
        "token node rows all undecoded",
        3,
        sum(
            1
            for r in rows
            if r["metric"].startswith("node@") and r["value"] == "undecoded"
        ),
    )

    # territories vs body span
    span = cell(rows, "locator", "stdcont_0_span")["detail"]
    body_lo = int(re.search(r"body_lo=(\d+)", span).group(1))
    body_hi = int(re.search(r"body_hi=(\d+)", span).group(1))
    body_bytes = int(re.search(r"body_bytes=(\d+)", span).group(1))
    add("span", "body_bytes = body_hi - body_lo", body_bytes, body_hi - body_lo)
    terr = []
    for i in range(3):
        d = cell(rows, "shadow-waiver", f"rep{i}_refs")["detail"]
        a, b = re.search(r"territory=\[(\d+), (\d+)\)", d).groups()
        terr.append((int(a), int(b)))
    add(
        "span",
        "territories start at each rep region_end",
        [rp["end"] for rp in reps],
        [t[0] for t in terr],
    )
    add(
        "span",
        "rep0/1 territory ends at next node",
        [reps[1]["node"], reps[2]["node"]],
        [terr[0][1], terr[1][1]],
    )
    add("span", "rep2 territory ends at body_hi", body_hi, terr[2][1])
    add(
        "span",
        "all pool group starts inside body",
        True,
        all(body_lo <= s < body_hi for s in starts),
    )
    gaps = sum(rp["end"] - rp["node"] for rp in reps[1:])
    add(
        "span",
        "territories = [rep0 end, body_hi) minus rep1/rep2 heads",
        body_hi - reps[0]["end"] - gaps,
        sum(b - a for a, b in terr),
    )

    # raise text
    pat = re.compile(
        r"(\d+) of (\d+) pool vertices are absent from every decoded rep region \((\d+) law-decoded reps for (\d+) pool groups"
    )
    for stage, metric in (
        ("store-export", "error_class"),
        ("composite-decode", "error_class"),
    ):
        m = pat.search(cell(rows, stage, metric)["detail"])
        add(
            "raise",
            f"{stage} N of M",
            (sum(rp["missing"] for rp in reps), distinct),
            (int(m.group(1)), int(m.group(2))),
        )
        add(
            "raise",
            f"{stage} decoded reps / pool groups",
            (3, 3),
            (int(m.group(3)), int(m.group(4))),
        )
    add(
        "raise",
        "store-export and composite-decode details identical",
        True,
        cell(rows, "store-export", "error_class")["detail"]
        == cell(rows, "composite-decode", "error_class")["detail"],
    )
    add(
        "raise",
        "error_class value",
        "undecoded-variant",
        cell(rows, "store-export", "error_class")["value"],
    )
    add(
        "raise",
        "store-export verdict",
        "raised",
        cell(rows, "store-export", "verdict")["value"],
    )
    add(
        "raise",
        "walk fails at element 109 with 4 of 194 words",
        (109, 4, 194),
        tuple(
            int(x)
            for x in re.search(
                r"element (\d+) \(shape 0 needs 3 f32 words, (\d+) left of the declared (\d+)\)",
                cell(rows, "store-export", "error_class")["detail"],
            ).groups()
        ),
    )
    ra = re.search(
        r"payload\[start \+ 12\*(\d+)\] == 0xFF selects (\d+) of the (\d+) candidate",
        cell(rows, "store-export", "error_class")["detail"],
    )
    add(
        "raise",
        "raw-array law: 12*elem0 multiplier, selects 0 of 9 starts",
        (reps[0]["elem"], 0, 9),
        (int(ra.group(1)), int(ra.group(2)), int(ra.group(3))),
    )

    # missing vertex
    mv = cell(rows, "mixedwrite-absorption", "rep0_missing_vertex")
    idx = [
        int(x)
        for x in re.search(r"pool_walk_indices=\[([\d, ]*)\]", mv["value"])
        .group(1)
        .split(",")
    ]
    det = mv["detail"]
    tol = float(re.search(r"tol_best_rel=([0-9.eE+-]+)", det).group(1))
    occ = int(re.search(r"occ_offsets=\[(\d+)\]", det).group(1))
    add("vertex", "missing walk indices", [64404], idx)
    add("vertex", "index inside rep0 group", True, 0 <= idx[0] < counts[0])
    add(
        "vertex",
        "tolerance multiple of NOISE_REL (2 dp)",
        2.15,
        round(tol / NOISE_REL, 2),
    )
    add("vertex", "tolerance above NOISE_REL (not noise-equal)", True, tol > NOISE_REL)
    add(
        "vertex",
        "occurrences body/file",
        (1, 1),
        tuple(
            int(x)
            for x in re.search(
                r"vrec_occurrences_in_body=(\d+) .*vrec_occurrences_in_file=(\d+)", det
            ).groups()
        ),
    )
    add(
        "vertex",
        "hits in decoded reps",
        0,
        int(re.search(r"in_decoded_reps=(\d+)", det).group(1)),
    )
    add(
        "vertex",
        "hits in other pool groups",
        "[]",
        re.search(r"in_other_pool_groups=(\[[^\]]*\])", det).group(1),
    )
    add(
        "vertex",
        "record offset inside body and group 0",
        True,
        body_lo <= occ < body_hi and occ >= starts[0],
    )
    add("vertex", "record offset - group0 start", 966075, occ - starts[0])
    add(
        "vertex",
        "(offset - start) / 15 = walk index + 1 (single point)",
        idx[0] + 1,
        (occ - starts[0]) // 15,
    )
    add("vertex", "(offset - start) divisible by 15", 0, (occ - starts[0]) % 15)
    add(
        "vertex",
        "vertex records in body vs walked",
        8,
        int(cell(rows, "pool-decoder", "vertex_records_in_body")["value"]) - walked,
    )

    # shadow
    tris = []
    for i, rp in enumerate(reps):
        ref = kv(cell(rows, "shadow-waiver", f"rep{i}_refs")["value"])
        add("shadow", f"rep{i} max_ref = elem-1", rp["elem"] - 1, int(ref["max_ref"]))
        add(
            "shadow",
            f"rep{i} distinct_refs = elem",
            rp["elem"],
            int(ref["distinct_refs"]),
        )
        al = cell(rows, "shadow-waiver", f"rep{i}_alignment")
        add(
            "shadow",
            f"rep{i} alignment walk/pts/missing",
            (counts[i], rp["pts"], rp["missing"]),
            tuple(int(x) for x in re.findall(r"=(\d+)", al["detail"])),
        )
        tri = kv(cell(rows, "shadow-waiver", f"rep{i}_triangulation")["value"])
        tris.append(tri)
    add(
        "shadow",
        "triangles per rep",
        [129208, 28992, 28997],
        [int(t["triangles"]) for t in tris],
    )
    add("shadow", "triangles total", 187197, sum(int(t["triangles"]) for t in tris))
    add("shadow", "degenerate per rep", [1, 0, 0], [int(t["degenerate"]) for t in tris])
    add(
        "shadow",
        "manifold per rep",
        ["False", "True", "True"],
        [t["manifold"] for t in tris],
    )
    add(
        "shadow",
        "closed per rep",
        ["False", "True", "False"],
        [t["closed"] for t in tris],
    )
    add(
        "shadow",
        "boundary edges per rep",
        [0, 0, 3],
        [int(t["boundary_edges"]) for t in tris],
    )
    add(
        "shadow",
        "pts == pool - missing is False for every rep",
        ["False"] * 3,
        [
            cell(rows, "shadow-waiver", f"rep{i}_alignment")["value"].split("=")[1]
            for i in range(3)
        ],
    )

    # tail
    add(
        "tail",
        "mesh vertex/triangle counts",
        (0, 0),
        (
            int(cell(rows, "mesh", "vertex_count")["value"]),
            int(cell(rows, "mesh", "triangle_count")["value"]),
        ),
    )
    add(
        "tail",
        "l2 status / failed check",
        ("fail", "empty-mesh"),
        (
            cell(rows, "mesh", "l2_status")["value"],
            cell(rows, "mesh", "l2_failed_check")["value"],
        ),
    )
    add(
        "tail",
        "full-export verdict",
        "exported",
        cell(rows, "full-export", "verdict")["value"],
    )
    add(
        "tail",
        "fallback census all zero",
        0,
        sum(
            int(x)
            for x in re.findall(
                r"=(\d+)", cell(rows, "fallback", "surface_scan")["value"]
            )
        ),
    )
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    checks = derive(load(SOURCE))
    bad = 0
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ["check_id", "category", "description", "expected", "observed", "result"]
        )
        for cid, cat, desc, exp, obs in checks:
            ok = exp == obs
            bad += not ok
            writer.writerow([cid, cat, desc, exp, obs, "MATCH" if ok else "MISMATCH"])
    print(f"{len(checks) - bad}/{len(checks)} checks MATCH")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
