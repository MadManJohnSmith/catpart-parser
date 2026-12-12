"""dyn-605: independent recount of dyn-592's 91 PalmDown checks.

Every observed value is re-derived by parsing the committed dyn-168
downstream CSV (docs/evidence/data/dyn-168-palmdown-downstream.csv)
with a parser written for this recount. The only input transcribed
from dyn-592 is its checks table metadata and its claimed column
(dyn579_claimed there, the end of the dyn520 -> dyn579 chain), kept
here as ``expected`` purely as the target of the final comparison.
The dyn-592 script was not read, imported or reused.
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
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-605-dyn592-recount-checks.csv"

# (check_id, category, description, expected) transcribed from the
# dyn-592 checks CSV: its dyn579_claimed column becomes expected here.
SPEC: list[tuple[str, str, str, str]] = [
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


@dataclass(frozen=True)
class RepInfo:
    group_start: int
    node: int
    region_end: int
    writes: int
    law: str
    elem: int
    pts: int
    distinct: int
    missing: int


@dataclass(frozen=True)
class ShadowInfo:
    walk: int
    pts: int
    missing: int
    flag_token: str
    max_ref: int
    distinct_refs: int
    territory: tuple[int, int]
    triangles: int
    degenerate: int
    manifold: bool
    closed: bool
    boundary_edges: int


def parse_kv(text: str) -> dict[str, str]:
    """Parse space-separated key=value tokens (values carry no spaces)."""
    out: dict[str, str] = {}
    for token in text.split():
        if "=" in token:
            key, _, val = token.partition("=")
            out[key] = val
    return out


def bracket_ints(text: str) -> list[int]:
    match = re.search(r"\[\s*([0-9,\s]*)\s*[\)\]]", text)
    if match is None:
        raise ValueError(f"no bracket list in: {text!r}")
    body = match.group(1).strip()
    return [int(part) for part in body.split(",")] if body else []


def gated(value: object, condition: bool) -> str:
    """Return value only if the cross-check holds, else a loud sentinel."""
    return str(value) if condition else f"UNMET:{value!r}"


def load_rows() -> tuple[list[dict[str, str]], dict[tuple[str, str], dict[str, str]]]:
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    index = {(row["stage"], row["metric"]): row for row in rows}
    return rows, index


def cell(index: dict[tuple[str, str], dict[str, str]], stage: str, metric: str) -> dict[str, str]:
    return index[(stage, metric)]


def parse_groups(detail: str) -> list[tuple[int, int]]:
    found = re.findall(r"@(\d+):count=(\d+)", detail)
    return [(int(start), int(count)) for start, count in found]


def parse_rep(index: dict[tuple[str, str], dict[str, str]], name: str) -> RepInfo:
    row = cell(index, "mixedwrite-absorption", name)
    vals = parse_kv(row["value"])
    det = parse_kv(row["detail"])
    group_match = re.search(r"group@(\d+)", row["detail"])
    if group_match is None:
        raise ValueError(f"{name}: no group@ token in detail")
    return RepInfo(
        group_start=int(group_match.group(1)),
        node=int(det["node"]),
        region_end=int(det["region_end"]),
        writes=int(det["write_count"]),
        law=vals["law"],
        elem=int(vals["elem"]),
        pts=int(vals["pts"]),
        distinct=int(vals["distinct"]),
        missing=int(vals["missing"]),
    )


def parse_bool(text: str) -> bool:
    if text not in ("True", "False"):
        raise ValueError(f"not a boolean token: {text!r}")
    return text == "True"


def parse_shadow(index: dict[tuple[str, str], dict[str, str]], name: str) -> ShadowInfo:
    align = cell(index, "shadow-waiver", f"{name}_alignment")
    refs = cell(index, "shadow-waiver", f"{name}_refs")
    tri = cell(index, "shadow-waiver", f"{name}_triangulation")
    avals = parse_kv(align["value"])
    adet = parse_kv(align["detail"])
    rvals = parse_kv(refs["value"])
    tvals = parse_kv(tri["value"])
    terr = bracket_ints(refs["detail"])
    return ShadowInfo(
        walk=int(adet["walk"]),
        pts=int(adet["pts"]),
        missing=int(adet["missing"]),
        flag_token=avals["pts_eq_pool_minus_missing"],
        max_ref=int(rvals["max_ref"]),
        distinct_refs=int(rvals["distinct_refs"]),
        territory=(terr[0], terr[1]),
        triangles=int(tvals["triangles"]),
        degenerate=int(tvals["degenerate"]),
        manifold=parse_bool(tvals["manifold"]),
        closed=parse_bool(tvals["closed"]),
        boundary_edges=int(tvals["boundary_edges"]),
    )


def derive() -> dict[str, str]:
    rows, index = load_rows()
    obs: dict[str, str] = {}

    # --- source ---
    obs["R001"] = str(len(rows))
    obs["R002"] = str(len(index) == len(rows))
    obs["R003"] = str(len({row["stage"] for row in rows}))
    obs["R004"] = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    obs["R005"] = cell(index, "file", "sha256")["value"]

    # --- pool ---
    groups = parse_groups(cell(index, "pool-decoder", "pool_groups")["detail"])
    starts = [start for start, _count in groups]
    counts = [count for _start, count in groups]
    walked = sum(counts)
    global_distinct = int(cell(index, "mixedwrite-absorption", "distinct_pool_vertices")["value"])
    flat_match = re.search(r"flat pool vertices (\d+)", cell(index, "mixedwrite-absorption", "distinct_pool_vertices")["detail"])
    flat_with_dupes = int(flat_match.group(1)) if flat_match else -1
    obs["R006"] = cell(index, "pool-decoder", "pool_groups")["value"]
    obs["R007"] = str(len(groups))
    obs["R008"] = str(counts)
    obs["R009"] = str(walked)
    obs["R010"] = gated(walked, walked == int(cell(index, "pool-decoder", "pool_vertices")["value"]))
    obs["R011"] = str(all(b > a for a, b in zip(starts, starts[1:])))
    obs["R012"] = str(global_distinct)
    obs["R013"] = gated(flat_with_dupes, flat_with_dupes == walked)
    obs["R014"] = str(walked - global_distinct)

    # --- reps ---
    reps = [parse_rep(index, f"rep{i}") for i in range(3)]
    base = 15
    for i, rep in enumerate(reps):
        r = base + 6 * i
        obs[f"R{r:03d}"] = gated(rep.group_start, rep.group_start == starts[i])
        obs[f"R{r + 1:03d}"] = gated(rep.distinct, rep.distinct == counts[i])
        gap = rep.distinct - rep.elem
        obs[f"R{r + 2:03d}"] = gated(gap, gap == rep.missing)
        obs[f"R{r + 3:03d}"] = gated(rep.pts, rep.pts == rep.elem)
        obs[f"R{r + 4:03d}"] = rep.law
        obs[f"R{r + 5:03d}"] = str(rep.region_end - rep.node - 4 * rep.writes)
    obs["R033"] = str([rep.missing for rep in reps])
    obs["R034"] = str([rep.elem for rep in reps])
    obs["R035"] = str(sum(rep.missing for rep in reps))
    obs["R036"] = str(sum(rep.distinct for rep in reps) - global_distinct)
    obs["R037"] = str(all(b.node > a.node for a, b in zip(reps, reps[1:])))
    token_nodes = [
        int(row["metric"].split("@", 1)[1])
        for row in rows
        if row["stage"] == "mixedwrite-absorption" and row["metric"].startswith("node@")
    ]
    obs["R038"] = str(token_nodes)
    obs["R039"] = cell(index, "mixedwrite-absorption", "token_nodes")["value"]
    obs["R040"] = str(
        sum(
            1
            for row in rows
            if row["stage"] == "mixedwrite-absorption"
            and row["metric"].startswith("node@")
            and row["value"] == "undecoded"
        )
    )

    # --- spans ---
    span = parse_kv(cell(index, "locator", "stdcont_0_span")["detail"])
    body_lo = int(span["body_lo"])
    body_hi = int(span["body_hi"])
    shadows = [parse_shadow(index, f"rep{i}") for i in range(3)]
    terr_starts = [sh.territory[0] for sh in shadows]
    terr_ends = [sh.territory[1] for sh in shadows]
    terr_total = sum(hi - lo for lo, hi in (sh.territory for sh in shadows))
    obs["R041"] = str(body_hi - body_lo)
    obs["R042"] = span["body_bytes"]
    obs["R043"] = gated(terr_starts, terr_starts == [rep.region_end for rep in reps])
    expected_ends = [reps[1].node, reps[2].node, body_hi]
    obs["R044"] = gated(terr_ends, terr_ends == expected_ends)
    obs["R045"] = str(all(body_lo <= start < body_hi for start in starts))
    obs["R046"] = str(terr_total)
    tail_regions = sum(rep.region_end - rep.node for rep in reps[1:])
    lhs = (body_hi - reps[0].region_end) - terr_total
    obs["R047"] = gated(lhs, lhs == tail_regions)

    # --- raise texts ---
    store_text = cell(index, "store-export", "error_class")["detail"]
    comp_text = cell(index, "composite-decode", "error_class")["detail"]
    nm_pattern = r"(\d+) of (\d+) pool vertices"
    store_nm = re.search(nm_pattern, store_text)
    comp_nm = re.search(nm_pattern, comp_text)
    store_pair = (int(store_nm.group(1)), int(store_nm.group(2))) if store_nm else (0, 0)
    comp_pair = (int(comp_nm.group(1)), int(comp_nm.group(2))) if comp_nm else (0, 0)
    obs["R048"] = str(store_pair)
    obs["R049"] = str(comp_pair)
    obs["R050"] = str(store_text == comp_text)
    total_missing = sum(rep.missing for rep in reps)
    obs["R051"] = gated(store_pair, store_pair == (total_missing, global_distinct) and comp_pair == store_pair)
    reps_match = re.search(r"(\d+) law-decoded reps for (\d+) pool groups", store_text)
    reps_pair = (int(reps_match.group(1)), int(reps_match.group(2))) if reps_match else (0, 0)
    obs["R052"] = gated(reps_pair, reps_pair == (len(reps), len(groups)))
    obs["R053"] = str((cell(index, "store-export", "error_class")["value"], cell(index, "composite-decode", "error_class")["value"]))
    obs["R054"] = cell(index, "store-export", "verdict")["value"]
    walk_match = re.search(r"at element (\d+) \(shape 0 needs \d+ f32 words, (\d+) left of the declared (\d+)\)", store_text)
    obs["R055"] = str((int(walk_match.group(1)), int(walk_match.group(2)), int(walk_match.group(3)))) if walk_match else "UNMET:no-table-walk"
    raw_match = re.search(r"12\*(\d+)\] == 0xFF selects (\d+) of the (\d+) candidate", store_text)
    raw_triple = (int(raw_match.group(1)), int(raw_match.group(2)), int(raw_match.group(3))) if raw_match else (0, 0, 0)
    obs["R056"] = str(raw_triple)
    obs["R057"] = gated(raw_triple[0], raw_triple[0] == reps[0].elem)

    # --- missing vertex ---
    miss_row = cell(index, "mixedwrite-absorption", "rep0_missing_vertex")
    miss_indices = bracket_ints(miss_row["value"])
    miss_det = parse_kv(miss_row["detail"])
    noise_match = re.search(r"NOISE_REL=([0-9.eE+-]+)", miss_row["detail"])
    noise_rel = float(noise_match.group(1)) if noise_match else 0.0
    tol_best = float(miss_det["tol_best_rel"])
    in_body = bracket_ints(miss_det["occ_offsets"])
    obs["R058"] = str(miss_indices)
    obs["R059"] = str(all(idx < counts[0] for idx in miss_indices))
    obs["R060"] = str(round(tol_best / noise_rel, 2)) if noise_rel else "UNMET:no-noise"
    obs["R061"] = str(tol_best > noise_rel)
    obs["R062"] = str((int(miss_det["vrec_occurrences_in_body"]), int(miss_det["vrec_occurrences_in_file"])))
    obs["R063"] = miss_det["in_decoded_reps"]
    obs["R064"] = str(bracket_ints(miss_det["in_other_pool_groups"]))
    offset = in_body[0] if in_body else -1
    obs["R065"] = str(body_lo <= offset < body_hi)
    obs["R066"] = str(offset - starts[0])
    obs["R067"] = str((offset - starts[0]) % 15)
    quotient = (offset - starts[0]) // 15
    obs["R068"] = gated(quotient, bool(miss_indices) and quotient == miss_indices[0] + 1)
    obs["R069"] = str(int(cell(index, "pool-decoder", "vertex_records_in_body")["value"]) - walked)

    # --- shadow waiver ---
    for i, (rep, sh) in enumerate(zip(reps, shadows)):
        r = 70 + 4 * i
        obs[f"R{r:03d}"] = gated(sh.max_ref, sh.max_ref == rep.elem - 1)
        obs[f"R{r + 1:03d}"] = gated(sh.distinct_refs, sh.distinct_refs == rep.elem)
        aligned = (sh.walk, sh.pts, sh.missing) == (rep.distinct, rep.pts, rep.missing)
        obs[f"R{r + 2:03d}"] = gated((sh.walk, sh.pts, sh.missing), aligned)
        obs[f"R{r + 3:03d}"] = sh.flag_token
    obs["R082"] = str([sh.triangles for sh in shadows])
    obs["R083"] = str(sum(sh.triangles for sh in shadows))
    obs["R084"] = str([sh.degenerate for sh in shadows])
    obs["R085"] = str([sh.manifold for sh in shadows])
    obs["R086"] = str([sh.closed for sh in shadows])
    obs["R087"] = str([sh.boundary_edges for sh in shadows])

    # --- tail ---
    obs["R088"] = str((int(cell(index, "mesh", "vertex_count")["value"]), int(cell(index, "mesh", "triangle_count")["value"])))
    obs["R089"] = str((cell(index, "mesh", "l2_status")["value"], cell(index, "mesh", "l2_failed_check")["value"]))
    obs["R090"] = cell(index, "full-export", "verdict")["value"]
    census = parse_kv(cell(index, "fallback", "surface_scan")["value"])
    obs["R091"] = str(bool(census) and all(int(val) == 0 for val in census.values()))

    return obs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    observed = derive()
    matched = 0
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["check_id", "category", "description", "expected", "observed", "result"])
        for check_id, category, description, expected in SPEC:
            got = observed[check_id]
            result = "MATCH" if got == expected else "MISMATCH"
            matched += result == "MATCH"
            writer.writerow([check_id, category, description, expected, got, result])
    print(f"{matched}/{len(SPEC)} checks MATCH")
    return 0 if matched == len(SPEC) else 1


if __name__ == "__main__":
    sys.exit(main())
