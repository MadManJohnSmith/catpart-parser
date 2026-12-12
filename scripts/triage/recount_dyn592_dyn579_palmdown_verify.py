"""dyn-592: independently recount dyn-579's 91 PalmDown checks.

Every observed value is re-derived from the committed dyn-168 CSV with
parsers written for this recount; the only dyn-579 input transcribed
here is its claimed column (its dyn568_claimed values), used solely as
the comparison target. Stdlib only; the corpus binary is never opened.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
OUT_DEFAULT = ROOT / "docs" / "evidence" / "data" / "dyn-592-dyn579-recount-checks.csv"

_TOKEN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=([^\s,;]+)")
_GROUP = re.compile(r"@(\d+):count=(\d+)")
_RAISE_NM = re.compile(r"(\d+) of (\d+) pool vertices are absent")
_RAISE_REPS = re.compile(r"\((\d+) law-decoded reps for (\d+) pool groups")
_TABLE_WALK = re.compile(
    r"at element (\d+) \(shape 0 needs 3 f32 words, (\d+) left of the declared (\d+)\)"
)
_RAW_ARRAY = re.compile(
    r"payload\[start \+ 12\*(\d+)\] == 0xFF selects (\d+) of the (\d+) candidate"
)
_TERRITORY = re.compile(r"territory=\[(\d+),\s*(\d+)\)")
_FLAT = re.compile(r"flat pool vertices (\d+)")


def _tokens(text: str) -> dict[str, str]:
    return {k: v.rstrip(")") for k, v in _TOKEN.findall(text)}


def _fmt(value: object) -> str:
    return str(value)


def _eq(value: object, expected: object) -> str:
    return _fmt(value) if value == expected else f"UNMET:{value!r}!={expected!r}"


@dataclass
class Rep:
    law: str
    elem: int
    pts: int
    distinct: int
    missing: int
    group_start: int
    node: int
    region_end: int
    write_count: int


@dataclass
class Shadow:
    max_ref: int
    elem: int
    distinct_refs: int
    walk: int
    align_pts: int
    align_missing: int
    flag: str
    territory: tuple[int, int]
    triangles: int
    degenerate: int
    manifold: bool
    closed: bool
    boundary_edges: int


def derive(source: Path) -> dict[str, str]:
    raw = source.read_bytes()
    with source.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    index = {(r["stage"], r["metric"]): r for r in rows}

    def row(stage: str, metric: str) -> dict[str, str]:
        return index[(stage, metric)]

    span_tok = _tokens(row("locator", "stdcont_0_span")["detail"])
    body_lo = int(span_tok["body_lo"])
    body_hi = int(span_tok["body_hi"])

    groups_detail = row("pool-decoder", "pool_groups")["detail"]
    starts = [int(s) for s, _ in _GROUP.findall(groups_detail)]
    counts = [int(c) for _, c in _GROUP.findall(groups_detail)]
    walked = sum(counts)
    global_distinct = int(row("mixedwrite-absorption", "distinct_pool_vertices")["value"])
    flat_match = _FLAT.search(row("mixedwrite-absorption", "distinct_pool_vertices")["detail"])
    flat = int(flat_match.group(1)) if flat_match else -1

    reps: list[Rep] = []
    for i in range(3):
        vtok = _tokens(row("mixedwrite-absorption", f"rep{i}")["value"])
        dtok = _tokens(row("mixedwrite-absorption", f"rep{i}")["detail"])
        gmatch = re.search(r"group@(\d+)", row("mixedwrite-absorption", f"rep{i}")["detail"])
        reps.append(
            Rep(
                law=vtok["law"],
                elem=int(vtok["elem"]),
                pts=int(vtok["pts"]),
                distinct=int(vtok["distinct"]),
                missing=int(vtok["missing"]),
                group_start=int(gmatch.group(1)) if gmatch else -1,
                node=int(dtok["node"]),
                region_end=int(dtok["region_end"]),
                write_count=int(dtok["write_count"]),
            )
        )

    shadows: list[Shadow] = []
    for i in range(3):
        stage = "shadow-waiver"
        rtok = _tokens(row(stage, f"rep{i}_refs")["value"])
        tmatch = _TERRITORY.search(row(stage, f"rep{i}_refs")["detail"])
        atok = _tokens(row(stage, f"rep{i}_alignment")["detail"])
        ttok = _tokens(row(stage, f"rep{i}_triangulation")["value"])
        shadows.append(
            Shadow(
                max_ref=int(rtok["max_ref"]),
                elem=int(rtok["elem"]),
                distinct_refs=int(rtok["distinct_refs"]),
                walk=int(atok["walk"]),
                align_pts=int(atok["pts"]),
                align_missing=int(atok["missing"]),
                flag=row(stage, f"rep{i}_alignment")["value"].split("=", 1)[1],
                territory=(int(tmatch.group(1)), int(tmatch.group(2))),
                triangles=int(ttok["triangles"]),
                degenerate=int(ttok["degenerate"]),
                manifold=ttok["manifold"] == "True",
                closed=ttok["closed"] == "True",
                boundary_edges=int(ttok["boundary_edges"]),
            )
        )

    terr_starts = [s.territory[0] for s in shadows]
    terr_ends = [s.territory[1] for s in shadows]
    territories_total = sum(s.territory[1] - s.territory[0] for s in shadows)
    region_ends = [r.region_end for r in reps]

    store_detail = row("store-export", "error_class")["detail"]
    comp_detail = row("composite-decode", "error_class")["detail"]

    def raise_nm(detail: str) -> tuple[int, int]:
        m = _RAISE_NM.search(detail)
        return (int(m.group(1)), int(m.group(2))) if m else (-1, -1)

    def raise_reps(detail: str) -> tuple[int, int]:
        m = _RAISE_REPS.search(detail)
        return (int(m.group(1)), int(m.group(2))) if m else (-1, -1)

    store_nm = raise_nm(store_detail)
    comp_nm = raise_nm(comp_detail)
    reps_text = raise_reps(store_detail)
    walk_match = _TABLE_WALK.search(store_detail)
    walk_tuple = (
        (int(walk_match.group(1)), int(walk_match.group(2)), int(walk_match.group(3)))
        if walk_match
        else (-1, -1, -1)
    )
    raw_match = _RAW_ARRAY.search(store_detail)
    raw_tuple = (
        (int(raw_match.group(1)), int(raw_match.group(2)), int(raw_match.group(3)))
        if raw_match
        else (-1, -1, -1)
    )

    miss_row = row("mixedwrite-absorption", "rep0_missing_vertex")
    miss_detail = f"{miss_row['value']} {miss_row['detail']}"
    miss_tok = _tokens(miss_detail)
    walk_indices = [int(x) for x in re.search(r"pool_walk_indices=\[([^\]]*)\]", miss_detail).group(1).split(",") if x.strip()]
    occ_offsets = [int(x) for x in re.search(r"occ_offsets=\[([^\]]*)\]", miss_detail).group(1).split(",") if x.strip()]
    other_groups = re.search(r"in_other_pool_groups=\[([^\]]*)\]", miss_detail).group(1).strip()
    tol_rel = float(miss_tok["tol_best_rel"])
    noise_rel = float(miss_tok["NOISE_REL"])
    offset = occ_offsets[0] if occ_offsets else -1

    token_node_metrics = [
        r["metric"] for r in rows
        if r["stage"] == "mixedwrite-absorption" and r["metric"].startswith("node@")
    ]
    token_offsets = [int(m.split("@", 1)[1]) for m in token_node_metrics]
    token_all_undecoded = all(
        row("mixedwrite-absorption", m)["value"] == "undecoded" for m in token_node_metrics
    )
    fallback_tok = _tokens(row("fallback", "surface_scan")["value"])
    fallback_all_zero = all(v == "0" for v in fallback_tok.values())

    body_bytes = body_hi - body_lo
    lhs47 = (body_hi - reps[0].region_end) - territories_total
    rhs47 = sum(r.region_end - r.node for r in reps[1:])
    expected_ends44 = [reps[1].node, reps[2].node, body_hi]
    ratio2dp = round(tol_rel / noise_rel, 2) if noise_rel else -1

    obs: dict[str, str] = {}
    obs["R001"] = _fmt(len(rows))
    obs["R002"] = _fmt(len(rows) == len(index))
    obs["R003"] = _fmt(len({r["stage"] for r in rows}))
    obs["R004"] = hashlib.sha256(raw).hexdigest()
    obs["R005"] = row("file", "sha256")["value"]
    obs["R006"] = row("pool-decoder", "pool_groups")["value"]
    obs["R007"] = _fmt(len(counts))
    obs["R008"] = _fmt(counts)
    obs["R009"] = _fmt(walked)
    obs["R010"] = _eq(walked, int(row("pool-decoder", "pool_vertices")["value"]))
    obs["R011"] = _fmt(all(a < b for a, b in zip(starts, starts[1:])))
    obs["R012"] = _fmt(global_distinct)
    obs["R013"] = _eq(flat, walked)
    obs["R014"] = _fmt(walked - global_distinct)
    for i, rep in enumerate(reps):
        base = 15 + i * 6
        obs[f"R{base:03d}"] = _eq(rep.group_start, starts[i])
        obs[f"R{base + 1:03d}"] = _eq(rep.distinct, counts[i])
        obs[f"R{base + 2:03d}"] = _eq(rep.distinct - rep.elem, rep.missing)
        obs[f"R{base + 3:03d}"] = _eq(rep.pts, rep.elem)
        obs[f"R{base + 4:03d}"] = rep.law
        obs[f"R{base + 5:03d}"] = _fmt(rep.region_end - rep.node - 4 * rep.write_count)
    obs["R033"] = _fmt([r.missing for r in reps])
    obs["R034"] = _fmt([r.elem for r in reps])
    obs["R035"] = _fmt(sum(r.missing for r in reps))
    obs["R036"] = _fmt(sum(r.distinct for r in reps) - global_distinct)
    nodes = [r.node for r in reps]
    obs["R037"] = _fmt(all(a < b for a, b in zip(nodes, nodes[1:])))
    obs["R038"] = _fmt(token_offsets)
    obs["R039"] = row("mixedwrite-absorption", "token_nodes")["value"]
    obs["R040"] = _fmt(len(token_offsets)) if token_all_undecoded else "UNMET:token-node-not-undecoded"
    obs["R041"] = _fmt(body_bytes)
    obs["R042"] = _fmt(int(span_tok["body_bytes"]))
    obs["R043"] = _eq(terr_starts, region_ends)
    obs["R044"] = _eq(terr_ends, expected_ends44)
    obs["R045"] = _fmt(all(body_lo <= s < body_hi for s in starts))
    obs["R046"] = _fmt(territories_total)
    obs["R047"] = _eq(lhs47, rhs47)
    obs["R048"] = _fmt(store_nm)
    obs["R049"] = _fmt(comp_nm)
    obs["R050"] = _fmt(store_detail == comp_detail)
    obs["R051"] = _eq(store_nm, (sum(r.missing for r in reps), global_distinct))
    obs["R052"] = _eq(reps_text, (len(reps), len(counts)))
    obs["R053"] = _fmt(
        (row("store-export", "error_class")["value"], row("composite-decode", "error_class")["value"])
    )
    obs["R054"] = row("store-export", "verdict")["value"]
    obs["R055"] = _fmt(walk_tuple)
    obs["R056"] = _fmt(raw_tuple)
    obs["R057"] = _eq(raw_tuple[0], reps[0].elem)
    obs["R058"] = _fmt(walk_indices)
    obs["R059"] = _fmt(all(idx < counts[0] for idx in walk_indices))
    obs["R060"] = _fmt(ratio2dp)
    obs["R061"] = _fmt(tol_rel > noise_rel)
    obs["R062"] = _fmt((int(miss_tok["vrec_occurrences_in_body"]), int(miss_tok["vrec_occurrences_in_file"])))
    obs["R063"] = _fmt(int(miss_tok["in_decoded_reps"]))
    obs["R064"] = _fmt([] if not other_groups else other_groups)
    obs["R065"] = _fmt(body_lo <= offset < body_hi)
    obs["R066"] = _fmt(offset - starts[0])
    obs["R067"] = _fmt((offset - starts[0]) % 15)
    obs["R068"] = _eq((offset - starts[0]) // 15, walk_indices[0] + 1 if walk_indices else -1)
    obs["R069"] = _fmt(int(row("pool-decoder", "vertex_records_in_body")["value"]) - walked)
    for i, sh in enumerate(shadows):
        base = 70 + i * 4
        obs[f"R{base:03d}"] = _eq(sh.max_ref, sh.elem - 1)
        obs[f"R{base + 1:03d}"] = _eq(sh.distinct_refs, sh.elem)
        obs[f"R{base + 2:03d}"] = _fmt((sh.walk, sh.align_pts, sh.align_missing))
        obs[f"R{base + 3:03d}"] = sh.flag
    obs["R082"] = _fmt([s.triangles for s in shadows])
    obs["R083"] = _fmt(sum(s.triangles for s in shadows))
    obs["R084"] = _fmt([s.degenerate for s in shadows])
    obs["R085"] = _fmt([s.manifold for s in shadows])
    obs["R086"] = _fmt([s.closed for s in shadows])
    obs["R087"] = _fmt([s.boundary_edges for s in shadows])
    obs["R088"] = _fmt((int(row("mesh", "vertex_count")["value"]), int(row("mesh", "triangle_count")["value"])))
    obs["R089"] = _fmt((row("mesh", "l2_status")["value"], row("mesh", "l2_failed_check")["value"]))
    obs["R090"] = row("full-export", "verdict")["value"]
    obs["R091"] = _fmt(fallback_all_zero)
    return obs


CHECKS: list[tuple[str, str, str, str]] = [
    ('R001', 'source', 'data rows', '42'),
    ('R002', 'source', 'keys unique (rows == keys)', 'True'),
    ('R003', 'source', 'stages present', '11'),
    ('R004', 'source', 'source CSV sha256', '3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183'),
    ('R005', 'source', 'corpus file sha256 cell', 'bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0'),
    ('R006', 'pool', 'declared pool_groups value', '3'),
    ('R007', 'pool', 'parsed group count', '3'),
    ('R008', 'pool', 'group counts', '[64539, 14490, 14493]'),
    ('R009', 'pool', 'walked vertices (sum of counts)', '93522'),
    ('R010', 'pool', 'walked equals pool_vertices cell', '93522'),
    ('R011', 'pool', 'group starts strictly ascending', 'True'),
    ('R012', 'pool', 'global distinct', '93518'),
    ('R013', 'pool', 'flat (with duplicates) equals walked', '93522'),
    ('R014', 'pool', 'walked - distinct (duplicate slots)', '4'),
    ('R015', 'rep', 'rep0 group start equals pool group 0', '219163446'),
    ('R016', 'rep', 'rep0 distinct equals group count', '64539'),
    ('R017', 'rep', 'rep0 distinct - elem equals missing', '1'),
    ('R018', 'rep', 'rep0 pts equals elem', '64538'),
    ('R019', 'rep', 'rep0 law', 'flat'),
    ('R020', 'rep', 'rep0 region_end - node - 4*writes', '48'),
    ('R021', 'rep', 'rep1 group start equals pool group 1', '231423721'),
    ('R022', 'rep', 'rep1 distinct equals group count', '14490'),
    ('R023', 'rep', 'rep1 distinct - elem equals missing', '0'),
    ('R024', 'rep', 'rep1 pts equals elem', '14490'),
    ('R025', 'rep', 'rep1 law', 'flat'),
    ('R026', 'rep', 'rep1 region_end - node - 4*writes', '48'),
    ('R027', 'rep', 'rep2 group start equals pool group 2', '235316307'),
    ('R028', 'rep', 'rep2 distinct equals group count', '14493'),
    ('R029', 'rep', 'rep2 distinct - elem equals missing', '0'),
    ('R030', 'rep', 'rep2 pts equals elem', '14493'),
    ('R031', 'rep', 'rep2 law', 'flat'),
    ('R032', 'rep', 'rep2 region_end - node - 4*writes', '48'),
    ('R033', 'rep', 'missing per rep', '[1, 0, 0]'),
    ('R034', 'rep', 'elem per rep', '[64538, 14490, 14493]'),
    ('R035', 'rep', 'total missing', '1'),
    ('R036', 'rep', 'sum of per-rep distinct - global distinct', '4'),
    ('R037', 'rep', 'nodes strictly ascending', 'True'),
    ('R038', 'rep', 'token node offsets', '[213136390, 213136540, 213136690]'),
    ('R039', 'rep', 'token_nodes value', '6'),
    ('R040', 'rep', 'token node rows all undecoded', '3'),
    ('R041', 'span', 'body_bytes = body_hi - body_lo', '24685851'),
    ('R042', 'span', 'body_bytes value', '24685851'),
    ('R043', 'span', 'territory starts equal rep region_end', '[213911908, 230209445, 234100969]'),
    ('R044', 'span', 'territory ends (rep0, rep1 at next node; rep2 at body_hi)', '[230035517, 233927005, 237822102]'),
    ('R045', 'span', 'pool starts inside body', 'True'),
    ('R046', 'span', 'territories total', '23562302'),
    ('R047', 'span', '(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes', '347892'),
    ('R048', 'raise', 'store-export N of M', '(1, 93518)'),
    ('R049', 'raise', 'composite-decode N of M', '(1, 93518)'),
    ('R050', 'raise', 'store/composite raise texts identical', 'True'),
    ('R051', 'raise', 'N of M agree with global distinct and missing', '(1, 93518)'),
    ('R052', 'raise', 'reps decoded / pool groups in text', '(3, 3)'),
    ('R053', 'raise', 'error_class values', "('undecoded-variant', 'undecoded-variant')"),
    ('R054', 'raise', 'store-export verdict', 'raised'),
    ('R055', 'raise', 'table walk fails at element/words-left/declared', '(109, 4, 194)'),
    ('R056', 'raise', 'raw-array law multiplier / selected / candidates', '(64538, 0, 9)'),
    ('R057', 'raise', 'multiplier equals rep0 elem', '64538'),
    ('R058', 'vertex', 'missing walk indices', '[64404]'),
    ('R059', 'vertex', 'index below rep0 group count', 'True'),
    ('R060', 'vertex', 'tolerance multiple of NOISE_REL (2 dp)', '2.15'),
    ('R061', 'vertex', 'tolerance above NOISE_REL', 'True'),
    ('R062', 'vertex', 'occurrences in body / file', '(1, 1)'),
    ('R063', 'vertex', 'hits in decoded reps', '0'),
    ('R064', 'vertex', 'hits in other pool groups', '[]'),
    ('R065', 'vertex', 'record offset inside body', 'True'),
    ('R066', 'vertex', 'record offset - group0 start', '966075'),
    ('R067', 'vertex', '(offset - start) mod 15', '0'),
    ('R068', 'vertex', '(offset - start) / 15 equals walk index + 1', '64405'),
    ('R069', 'vertex', 'vertex records in body - walked', '8'),
    ('R070', 'shadow', 'rep0 max_ref = elem - 1', '64537'),
    ('R071', 'shadow', 'rep0 distinct_refs = elem', '64538'),
    ('R072', 'shadow', 'rep0 alignment walk/pts/missing', '(64539, 64538, 1)'),
    ('R073', 'shadow', 'rep0 pts == walk - missing flag', 'False'),
    ('R074', 'shadow', 'rep1 max_ref = elem - 1', '14489'),
    ('R075', 'shadow', 'rep1 distinct_refs = elem', '14490'),
    ('R076', 'shadow', 'rep1 alignment walk/pts/missing', '(14490, 14490, 0)'),
    ('R077', 'shadow', 'rep1 pts == walk - missing flag', 'False'),
    ('R078', 'shadow', 'rep2 max_ref = elem - 1', '14492'),
    ('R079', 'shadow', 'rep2 distinct_refs = elem', '14493'),
    ('R080', 'shadow', 'rep2 alignment walk/pts/missing', '(14493, 14493, 0)'),
    ('R081', 'shadow', 'rep2 pts == walk - missing flag', 'False'),
    ('R082', 'shadow', 'triangles per rep', '[129208, 28992, 28997]'),
    ('R083', 'shadow', 'triangles total', '187197'),
    ('R084', 'shadow', 'degenerate per rep', '[1, 0, 0]'),
    ('R085', 'shadow', 'manifold per rep', '[False, True, True]'),
    ('R086', 'shadow', 'closed per rep', '[False, True, False]'),
    ('R087', 'shadow', 'boundary edges per rep', '[0, 0, 3]'),
    ('R088', 'tail', 'mesh vertex / triangle counts', '(0, 0)'),
    ('R089', 'tail', 'l2 status / failed check', "('fail', 'empty-mesh')"),
    ('R090', 'tail', 'full-export verdict', 'exported'),
    ('R091', 'tail', 'fallback census numeric fields all zero', 'True'),
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    args = parser.parse_args(argv)
    observed = derive(args.source)
    matches = 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["check_id", "category", "description", "dyn579_claimed", "observed", "result"])
        for check_id, category, description, claimed in CHECKS:
            got = observed.get(check_id, "UNMET:missing-check")
            result = "MATCH" if got == claimed else "MISMATCH"
            matches += result == "MATCH"
            writer.writerow([check_id, category, description, claimed, got, result])
    print(f"{matches}/{len(CHECKS)} checks MATCH")
    return 0 if matches == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
