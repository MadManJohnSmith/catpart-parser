#!/usr/bin/env python3
"""Independent recount of dyn-303 (91 checks R001-R091 over dyn-168 PalmDown).

dyn-303 reported 91/91 MATCH re-deriving dyn-291's "1 of 93,518 pool vertices
unabsorbed" verdict from ``docs/evidence/data/dyn-168-palmdown-downstream.csv``.
This script re-derives every one of those 91 observations with its own parser
(``csv.reader`` positional cells, ``key=value`` token regexes, no shared helper)
and compares each against the dyn-303 claim. The claims below are a verbatim
transcription of the ``claimed`` column of the committed dyn-303 checks CSV;
the dyn-303 script, its test and its aggregates are neither imported nor read.
No corpus payload, STEP, JSONL or held-out v2 data is touched; stdlib only.
The only write is ``docs/evidence/data/dyn-316-dyn303-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-316-dyn303-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "dyn303_claimed", "observed", "result"]
KV = re.compile(r"([A-Za-z_@]+)=(\S+)")
BAD = "UNMET"

CLAIMS = (
    ("R001", "source", "data rows", "42"),
    ("R002", "source", "keys unique (rows == keys)", "True"),
    ("R003", "source", "stages present", "11"),
    (
        "R004",
        "source",
        "source CSV sha256",
        "3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183",
    ),
    (
        "R005",
        "source",
        "corpus file sha256 cell",
        "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0",
    ),
    ("R006", "pool", "declared pool_groups value", "3"),
    ("R007", "pool", "parsed group count", "3"),
    ("R008", "pool", "group counts", "[64539, 14490, 14493]"),
    ("R009", "pool", "walked vertices (sum of counts)", "93522"),
    ("R010", "pool", "walked equals pool_vertices cell", "93522"),
    ("R011", "pool", "group starts strictly ascending", "True"),
    ("R012", "pool", "global distinct", "93518"),
    ("R013", "pool", "flat (with duplicates) equals walked", "93522"),
    ("R014", "pool", "walked - distinct (duplicate slots)", "4"),
    ("R015", "rep", "rep0 group start equals pool group 0", "219163446"),
    ("R016", "rep", "rep0 distinct equals group count", "64539"),
    ("R017", "rep", "rep0 distinct - elem equals missing", "1"),
    ("R018", "rep", "rep0 pts equals elem", "64538"),
    ("R019", "rep", "rep0 law", "flat"),
    ("R020", "rep", "rep0 region_end - node - 4*writes", "48"),
    ("R021", "rep", "rep1 group start equals pool group 1", "231423721"),
    ("R022", "rep", "rep1 distinct equals group count", "14490"),
    ("R023", "rep", "rep1 distinct - elem equals missing", "0"),
    ("R024", "rep", "rep1 pts equals elem", "14490"),
    ("R025", "rep", "rep1 law", "flat"),
    ("R026", "rep", "rep1 region_end - node - 4*writes", "48"),
    ("R027", "rep", "rep2 group start equals pool group 2", "235316307"),
    ("R028", "rep", "rep2 distinct equals group count", "14493"),
    ("R029", "rep", "rep2 distinct - elem equals missing", "0"),
    ("R030", "rep", "rep2 pts equals elem", "14493"),
    ("R031", "rep", "rep2 law", "flat"),
    ("R032", "rep", "rep2 region_end - node - 4*writes", "48"),
    ("R033", "rep", "missing per rep", "[1, 0, 0]"),
    ("R034", "rep", "elem per rep", "[64538, 14490, 14493]"),
    ("R035", "rep", "total missing", "1"),
    ("R036", "rep", "sum of per-rep distinct - global distinct", "4"),
    ("R037", "rep", "nodes strictly ascending", "True"),
    ("R038", "rep", "token node offsets", "[213136390, 213136540, 213136690]"),
    ("R039", "rep", "token_nodes value", "6"),
    ("R040", "rep", "token node rows all undecoded", "3"),
    ("R041", "span", "body_bytes = body_hi - body_lo", "24685851"),
    ("R042", "span", "body_bytes value", "24685851"),
    (
        "R043",
        "span",
        "territory starts equal rep region_end",
        "[213911908, 230209445, 234100969]",
    ),
    (
        "R044",
        "span",
        "territory ends (rep0, rep1 at next node; rep2 at body_hi)",
        "[230035517, 233927005, 237822102]",
    ),
    ("R045", "span", "pool starts inside body", "True"),
    ("R046", "span", "territories total", "23562302"),
    (
        "R047",
        "span",
        "(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes",
        "347892",
    ),
    ("R048", "raise", "store-export N of M", "(1, 93518)"),
    ("R049", "raise", "composite-decode N of M", "(1, 93518)"),
    ("R050", "raise", "store/composite raise texts identical", "True"),
    ("R051", "raise", "N of M agree with global distinct and missing", "(1, 93518)"),
    ("R052", "raise", "reps decoded / pool groups in text", "(3, 3)"),
    (
        "R053",
        "raise",
        "error_class values",
        "('undecoded-variant', 'undecoded-variant')",
    ),
    ("R054", "raise", "store-export verdict", "raised"),
    (
        "R055",
        "raise",
        "table walk fails at element/words-left/declared",
        "(109, 4, 194)",
    ),
    (
        "R056",
        "raise",
        "raw-array law multiplier / selected / candidates",
        "(64538, 0, 9)",
    ),
    ("R057", "raise", "multiplier equals rep0 elem", "64538"),
    ("R058", "vertex", "missing walk indices", "[64404]"),
    ("R059", "vertex", "index below rep0 group count", "True"),
    ("R060", "vertex", "tolerance multiple of NOISE_REL (2 dp)", "2.15"),
    ("R061", "vertex", "tolerance above NOISE_REL", "True"),
    ("R062", "vertex", "occurrences in body / file", "(1, 1)"),
    ("R063", "vertex", "hits in decoded reps", "0"),
    ("R064", "vertex", "hits in other pool groups", "[]"),
    ("R065", "vertex", "record offset inside body", "True"),
    ("R066", "vertex", "record offset - group0 start", "966075"),
    ("R067", "vertex", "(offset - start) mod 15", "0"),
    ("R068", "vertex", "(offset - start) / 15 equals walk index + 1", "64405"),
    ("R069", "vertex", "vertex records in body - walked", "8"),
    ("R070", "shadow", "rep0 max_ref = elem - 1", "64537"),
    ("R071", "shadow", "rep0 distinct_refs = elem", "64538"),
    ("R072", "shadow", "rep0 alignment walk/pts/missing", "(64539, 64538, 1)"),
    ("R073", "shadow", "rep0 pts == walk - missing flag", "False"),
    ("R074", "shadow", "rep1 max_ref = elem - 1", "14489"),
    ("R075", "shadow", "rep1 distinct_refs = elem", "14490"),
    ("R076", "shadow", "rep1 alignment walk/pts/missing", "(14490, 14490, 0)"),
    ("R077", "shadow", "rep1 pts == walk - missing flag", "False"),
    ("R078", "shadow", "rep2 max_ref = elem - 1", "14492"),
    ("R079", "shadow", "rep2 distinct_refs = elem", "14493"),
    ("R080", "shadow", "rep2 alignment walk/pts/missing", "(14493, 14493, 0)"),
    ("R081", "shadow", "rep2 pts == walk - missing flag", "False"),
    ("R082", "shadow", "triangles per rep", "[129208, 28992, 28997]"),
    ("R083", "shadow", "triangles total", "187197"),
    ("R084", "shadow", "degenerate per rep", "[1, 0, 0]"),
    ("R085", "shadow", "manifold per rep", "[False, True, True]"),
    ("R086", "shadow", "closed per rep", "[False, True, False]"),
    ("R087", "shadow", "boundary edges per rep", "[0, 0, 3]"),
    ("R088", "tail", "mesh vertex / triangle counts", "(0, 0)"),
    ("R089", "tail", "l2 status / failed check", "('fail', 'empty-mesh')"),
    ("R090", "tail", "full-export verdict", "exported"),
    ("R091", "tail", "fallback census numeric fields all zero", "True"),
)


def read_rows() -> list[tuple[str, str, str, str]]:
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        cells = list(csv.reader(handle))
    out = []
    for cell in cells[1:]:
        if len(cell) != 4:
            raise SystemExit(f"malformed source row: {cell!r}")
        out.append((cell[0], cell[1], cell[2], cell[3]))
    return out


def toks(text: str) -> dict[str, str]:
    return dict(KV.findall(text))


def ints(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"-?\d+", text)]


def derive() -> dict[str, object]:
    rows = read_rows()
    by_key = {(r[0], r[1]): r for r in rows}

    def val(stage: str, metric: str) -> str:
        return by_key[(stage, metric)][2]

    def det(stage: str, metric: str) -> str:
        return by_key[(stage, metric)][3]

    o: dict[str, object] = {}
    o["R001"] = len(rows)
    o["R002"] = len(by_key) == len(rows)
    o["R003"] = len({r[0] for r in rows})
    o["R004"] = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    o["R005"] = val("file", "sha256")

    # pool
    groups = [
        (int(a), int(b))
        for a, b in re.findall(
            r"@(\d+):count=(\d+)", det("pool-decoder", "pool_groups")
        )
    ]
    starts = [g[0] for g in groups]
    counts = [g[1] for g in groups]
    walked = sum(counts)
    distinct = int(val("mixedwrite-absorption", "distinct_pool_vertices"))
    o["R006"] = int(val("pool-decoder", "pool_groups"))
    o["R007"] = len(groups)
    o["R008"] = counts
    o["R009"] = walked
    o["R010"] = walked if walked == int(val("pool-decoder", "pool_vertices")) else BAD
    o["R011"] = all(a < b for a, b in zip(starts, starts[1:]))
    o["R012"] = distinct
    flat = int(
        re.search(
            r"flat pool vertices (\d+)",
            det("mixedwrite-absorption", "distinct_pool_vertices"),
        ).group(1)
    )
    o["R013"] = flat if flat == walked else BAD
    o["R014"] = walked - distinct

    # reps
    reps = []
    for i in range(3):
        v = toks(val("mixedwrite-absorption", f"rep{i}"))
        d = det("mixedwrite-absorption", f"rep{i}")
        gstart = int(re.search(r"group@(\d+)", d).group(1))
        dt = toks(d)
        reps.append(
            {
                "law": v["law"],
                "elem": int(v["elem"]),
                "pts": int(v["pts"]),
                "distinct": int(v["distinct"]),
                "missing": int(v["missing"]),
                "group": gstart,
                "node": int(dt["node"]),
                "region_end": int(dt["region_end"]),
                "writes": int(dt["write_count"]),
            }
        )
    for i, rep in enumerate(reps):
        base = 15 + 6 * i
        o[f"R{base:03d}"] = rep["group"] if rep["group"] == starts[i] else BAD
        o[f"R{base + 1:03d}"] = rep["distinct"] if rep["distinct"] == counts[i] else BAD
        o[f"R{base + 2:03d}"] = (
            rep["distinct"] - rep["elem"]
            if rep["distinct"] - rep["elem"] == rep["missing"]
            else BAD
        )
        o[f"R{base + 3:03d}"] = rep["pts"] if rep["pts"] == rep["elem"] else BAD
        o[f"R{base + 4:03d}"] = rep["law"]
        o[f"R{base + 5:03d}"] = rep["region_end"] - rep["node"] - 4 * rep["writes"]
    o["R033"] = [r["missing"] for r in reps]
    o["R034"] = [r["elem"] for r in reps]
    o["R035"] = sum(r["missing"] for r in reps)
    o["R036"] = sum(r["distinct"] for r in reps) - distinct
    nodes = [r["node"] for r in reps]
    o["R037"] = all(a < b for a, b in zip(nodes, nodes[1:]))
    token_rows = [
        r for r in rows if r[0] == "mixedwrite-absorption" and r[1].startswith("node@")
    ]
    o["R038"] = [int(r[1][5:]) for r in token_rows]
    o["R039"] = int(val("mixedwrite-absorption", "token_nodes"))
    o["R040"] = sum(1 for r in token_rows if r[2] == "undecoded")

    # span
    span = toks(det("locator", "stdcont_0_span"))
    lo, hi = int(span["body_lo"]), int(span["body_hi"])
    o["R041"] = hi - lo if hi - lo == int(span["body_bytes"]) else BAD
    o["R042"] = int(span["body_bytes"])
    terr = []
    for i in range(3):
        a, b = ints(det("shadow-waiver", f"rep{i}_refs"))
        terr.append((a, b))
    t_starts = [t[0] for t in terr]
    t_ends = [t[1] for t in terr]
    o["R043"] = t_starts if t_starts == [r["region_end"] for r in reps] else BAD
    o["R044"] = t_ends if t_ends == [reps[1]["node"], reps[2]["node"], hi] else BAD
    o["R045"] = all(lo <= s < hi for s in starts)
    total = sum(b - a for a, b in terr)
    o["R046"] = total
    gap = (hi - reps[0]["region_end"]) - total
    sizes = (terr[1][0] - reps[1]["node"]) + (terr[2][0] - reps[2]["node"])
    o["R047"] = gap if gap == sizes else BAD

    # raise
    nm = re.compile(r"(\d+) of (\d+) pool vertices")
    store = det("store-export", "error_class")
    comp = det("composite-decode", "error_class")
    n_store = tuple(int(x) for x in nm.search(store).groups())
    n_comp = tuple(int(x) for x in nm.search(comp).groups())
    o["R048"] = n_store
    o["R049"] = n_comp
    o["R050"] = store == comp
    o["R051"] = n_store if n_store == (o["R035"], distinct) else BAD
    o["R052"] = tuple(
        int(x)
        for x in re.search(
            r"\((\d+) law-decoded reps for (\d+) pool groups", store
        ).groups()
    )
    o["R053"] = (
        val("store-export", "error_class"),
        val("composite-decode", "error_class"),
    )
    o["R054"] = val("store-export", "verdict")
    o["R055"] = tuple(
        int(x)
        for x in re.search(
            r"element (\d+) \(shape \d+ needs \d+ f32 words, (\d+) left of the declared (\d+)\)",
            store,
        ).groups()
    )
    mult = int(re.search(r"12\*(\d+)\]", store).group(1))
    sel = re.search(r"selects (\d+) of the (\d+) candidate", store).groups()
    o["R056"] = (mult, int(sel[0]), int(sel[1]))
    o["R057"] = mult if mult == reps[0]["elem"] else BAD

    # vertex
    mv = val("mixedwrite-absorption", "rep0_missing_vertex")
    md = det("mixedwrite-absorption", "rep0_missing_vertex")
    idx = ints(re.search(r"\[([^\]]*)\]", mv).group(1))
    o["R058"] = idx
    o["R059"] = idx[0] < counts[0]
    tol = float(re.search(r"tol_best_rel=(\S+)", md).group(1))
    noise = float(re.search(r"NOISE_REL=([^)]+)\)", md).group(1))
    o["R060"] = round(tol / noise, 2)
    o["R061"] = tol > noise
    in_body = int(re.search(r"vrec_occurrences_in_body=(\d+)", md).group(1))
    in_file = int(re.search(r"vrec_occurrences_in_file=(\d+)", md).group(1))
    o["R062"] = (in_body, in_file)
    o["R063"] = int(re.search(r"in_decoded_reps=(\d+)", md).group(1))
    o["R064"] = ints(re.search(r"in_other_pool_groups=\[([^\]]*)\]", md).group(1))
    offs = ints(re.search(r"occ_offsets=\[([^\]]*)\]", md).group(1))
    off = offs[0]
    o["R065"] = lo <= off < hi
    o["R066"] = off - starts[0]
    o["R067"] = (off - starts[0]) % 15
    q = (off - starts[0]) // 15
    o["R068"] = q if q == idx[0] + 1 else BAD
    o["R069"] = int(val("pool-decoder", "vertex_records_in_body")) - walked

    # shadow
    tri = []
    for i, base in enumerate((70, 74, 78)):
        refs = toks(val("shadow-waiver", f"rep{i}_refs"))
        elem = int(refs["elem"])
        o[f"R{base:03d}"] = (
            int(refs["max_ref"]) if int(refs["max_ref"]) == elem - 1 else BAD
        )
        o[f"R{base + 1:03d}"] = (
            int(refs["distinct_refs"]) if int(refs["distinct_refs"]) == elem else BAD
        )
        al = toks(det("shadow-waiver", f"rep{i}_alignment"))
        o[f"R{base + 2:03d}"] = (int(al["walk"]), int(al["pts"]), int(al["missing"]))
        flag = val("shadow-waiver", f"rep{i}_alignment").split("=")[1]
        o[f"R{base + 3:03d}"] = {"True": True, "False": False}[flag]
        tri.append(toks(val("shadow-waiver", f"rep{i}_triangulation")))
    o["R082"] = [int(t["triangles"]) for t in tri]
    o["R083"] = sum(o["R082"])
    o["R084"] = [int(t["degenerate"]) for t in tri]
    o["R085"] = [t["manifold"] == "True" for t in tri]
    o["R086"] = [t["closed"] == "True" for t in tri]
    o["R087"] = [int(t["boundary_edges"]) for t in tri]

    # tail
    o["R088"] = (int(val("mesh", "vertex_count")), int(val("mesh", "triangle_count")))
    o["R089"] = (val("mesh", "l2_status"), val("mesh", "l2_failed_check"))
    o["R090"] = val("full-export", "verdict")
    fb = toks(val("fallback", "surface_scan"))
    o["R091"] = len(fb) > 0 and all(int(v) == 0 for v in fb.values())
    return o


def parse_claim(text: str) -> object:
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return text


def build() -> list[dict[str, str]]:
    observed = derive()
    out = []
    for check_id, category, description, claimed in CLAIMS:
        got = observed[check_id]
        same = repr(parse_claim(claimed)) == repr(got)
        out.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "dyn303_claimed": claimed,
                "observed": str(got),
                "result": "MATCH" if same else "MISMATCH",
            }
        )
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    rows = build()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    matched = sum(1 for r in rows if r["result"] == "MATCH")
    print(f"{matched}/{len(rows)} checks MATCH")
    for r in rows:
        if r["result"] != "MATCH":
            print(
                f"  {r['check_id']} {r['description']}: claimed {r['dyn303_claimed']} observed {r['observed']}"
            )
    return 0 if matched == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
