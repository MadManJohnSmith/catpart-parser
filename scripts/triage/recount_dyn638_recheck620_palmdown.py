"""dyn-638: independent recount of dyn-620 from the dyn-168 CSV alone.

Parses docs/evidence/data/dyn-168-palmdown-downstream.csv from scratch
and compares each of the 91 derived observations against the expected
column transcribed from dyn-620's checks CSV (the only dyn-620 input).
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
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-638-dyn620-recount-checks.csv"

EXPECTED: list[tuple[str, str, str, str]] = [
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


def kv(text: str) -> dict[str, str]:
    return dict(re.findall(r"(\w+)=([^\s]+)", text))


def bracket_ints(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"-?\d+", text)]


def unmet(value: object, target: object) -> str:
    return f"UNMET:{value}!={target}"


def derive(source: Path) -> list[str]:
    raw = source.read_bytes()
    rows = list(csv.DictReader(raw.decode("utf-8").splitlines()))
    index = {(r["stage"], r["metric"]): r for r in rows}
    obs: list[str] = []

    def row(stage: str, metric: str) -> dict[str, str]:
        return index[(stage, metric)]

    # source R001-R005
    obs.append(str(len(rows)))
    obs.append(str(len(rows) == len(index)))
    obs.append(str(len({r["stage"] for r in rows})))
    obs.append(hashlib.sha256(raw).hexdigest())
    obs.append(row("file", "sha256")["value"])

    # pool R006-R014
    groups_text = row("pool-decoder", "pool_groups")["detail"]
    groups = [
        (int(m.group(1)), int(m.group(2)))
        for m in re.finditer(r"@(\d+):count=(\d+)", groups_text)
    ]
    starts = [g[0] for g in groups]
    counts = [g[1] for g in groups]
    walked = sum(counts)
    global_distinct = int(row("mixedwrite-absorption", "distinct_pool_vertices")["value"])
    obs.append(str(int(row("pool-decoder", "pool_groups")["value"])))
    obs.append(str(len(groups)))
    obs.append(repr(counts))
    obs.append(str(walked))
    pool_vertices = int(row("pool-decoder", "pool_vertices")["value"])
    obs.append(str(walked) if walked == pool_vertices else unmet(walked, pool_vertices))
    obs.append(str(all(a < b for a, b in zip(starts, starts[1:]))))
    obs.append(str(global_distinct))
    flat_match = re.search(r"flat pool vertices (\d+)", row("mixedwrite-absorption", "distinct_pool_vertices")["detail"])
    flat = int(flat_match.group(1)) if flat_match else -1
    obs.append(str(flat) if flat == walked else unmet(flat, walked))
    obs.append(str(walked - global_distinct))

    # reps R015-R040
    reps = []
    for i in range(3):
        r = row("mixedwrite-absorption", f"rep{i}")
        v = kv(r["value"])
        d = kv(r["detail"])
        g = re.search(r"group@(\d+)", r["detail"])
        reps.append(
            {
                "law": v["law"],
                "elem": int(v["elem"]),
                "pts": int(v["pts"]),
                "distinct": int(v["distinct"]),
                "missing": int(v["missing"]),
                "group": int(g.group(1)) if g else -1,
                "node": int(d["node"]),
                "region_end": int(d["region_end"]),
                "writes": int(d["write_count"]),
            }
        )
    for i, rep in enumerate(reps):
        obs.append(str(rep["group"]) if rep["group"] == starts[i] else unmet(rep["group"], starts[i]))
        obs.append(str(rep["distinct"]) if rep["distinct"] == counts[i] else unmet(rep["distinct"], counts[i]))
        diff = rep["distinct"] - rep["elem"]
        obs.append(str(diff) if diff == rep["missing"] else unmet(diff, rep["missing"]))
        obs.append(str(rep["pts"]) if rep["pts"] == rep["elem"] else unmet(rep["pts"], rep["elem"]))
        obs.append(rep["law"])
        obs.append(str(rep["region_end"] - rep["node"] - 4 * rep["writes"]))
    missing_per_rep = [r["missing"] for r in reps]
    obs.append(repr(missing_per_rep))
    obs.append(repr([r["elem"] for r in reps]))
    obs.append(str(sum(missing_per_rep)))
    agg = sum(r["distinct"] for r in reps) - global_distinct
    obs.append(str(agg) if agg == walked - global_distinct else unmet(agg, walked - global_distinct))
    nodes = [r["node"] for r in reps]
    obs.append(str(all(a < b for a, b in zip(nodes, nodes[1:]))))
    token_nodes = [
        int(r["metric"].split("@", 1)[1])
        for r in rows
        if r["stage"] == "mixedwrite-absorption" and r["metric"].startswith("node@")
    ]
    obs.append(repr(token_nodes))
    obs.append(row("mixedwrite-absorption", "token_nodes")["value"])
    obs.append(str(sum(1 for r in rows if r["metric"].startswith("node@") and r["value"] == "undecoded")))

    # spans R041-R047
    span = kv(row("locator", "stdcont_0_span")["detail"])
    body_lo = int(span["body_lo"])
    body_hi = int(span["body_hi"])
    obs.append(str(body_hi - body_lo))
    obs.append(span["body_bytes"])
    territories = []
    for i in range(3):
        detail = row("shadow-waiver", f"rep{i}_refs")["detail"]
        nums = bracket_ints(detail)
        territories.append((nums[0], nums[1]))
    terr_starts = [t[0] for t in territories]
    region_ends = [r["region_end"] for r in reps]
    obs.append(repr(terr_starts) if terr_starts == region_ends else unmet(terr_starts, region_ends))
    terr_ends = [t[1] for t in territories]
    expected_ends = [reps[1]["node"], reps[2]["node"], body_hi]
    obs.append(repr(terr_ends) if terr_ends == expected_ends else unmet(terr_ends, expected_ends))
    obs.append(str(all(body_lo <= s < body_hi for s in starts)))
    terr_total = sum(b - a for a, b in territories)
    obs.append(str(terr_total))
    lhs = (body_hi - reps[0]["region_end"]) - terr_total
    rhs = (reps[1]["region_end"] - reps[1]["node"]) + (reps[2]["region_end"] - reps[2]["node"])
    obs.append(str(lhs) if lhs == rhs else unmet(lhs, rhs))

    # raises R048-R057
    store_text = row("store-export", "error_class")["detail"]
    comp_text = row("composite-decode", "error_class")["detail"]

    def nm(text: str) -> tuple[int, int]:
        m = re.search(r"(\d+) of (\d+) pool vertices", text)
        return (int(m.group(1)), int(m.group(2))) if m else (-1, -1)

    store_nm = nm(store_text)
    comp_nm = nm(comp_text)
    obs.append(repr(store_nm))
    obs.append(repr(comp_nm))
    obs.append(str(store_text == comp_text))
    want_nm = (sum(missing_per_rep), global_distinct)
    obs.append(repr(store_nm) if store_nm == comp_nm == want_nm else unmet(store_nm, want_nm))
    m = re.search(r"(\d+) law-decoded reps for (\d+) pool groups", store_text)
    obs.append(repr((int(m.group(1)), int(m.group(2)))) if m else "UNMET:no-rep-groups")
    obs.append(repr((row("store-export", "error_class")["value"], row("composite-decode", "error_class")["value"])))
    obs.append(row("store-export", "verdict")["value"])
    m = re.search(r"at element (\d+) \(shape 0 needs 3 f32 words, (\d+) left of the declared (\d+)\)", store_text)
    obs.append(repr(tuple(int(x) for x in m.groups())) if m else "UNMET:no-table-walk")
    m = re.search(r"payload\[start \+ 12\*(\d+)\] == 0xFF selects (\d+) of the (\d+) candidate", store_text)
    raw_tuple = tuple(int(x) for x in m.groups()) if m else (-1, -1, -1)
    obs.append(repr(raw_tuple))
    obs.append(str(raw_tuple[0]) if raw_tuple[0] == reps[0]["elem"] else unmet(raw_tuple[0], reps[0]["elem"]))

    # vertex R058-R069
    miss_row = row("mixedwrite-absorption", "rep0_missing_vertex")
    walk_indices = bracket_ints(miss_row["value"].split("=", 1)[1])
    mv = kv(miss_row["detail"])
    obs.append(repr(walk_indices))
    obs.append(str(all(i < counts[0] for i in walk_indices)))
    noise = float(re.search(r"NOISE_REL=([0-9eE.\-]+)", miss_row["detail"]).group(1))
    tol = float(mv["tol_best_rel"])
    obs.append(f"{tol / noise:.2f}")
    obs.append(str(tol > noise))
    obs.append(repr((int(mv["vrec_occurrences_in_body"]), int(mv["vrec_occurrences_in_file"]))))
    obs.append(mv["in_decoded_reps"])
    obs.append(repr(bracket_ints(mv["in_other_pool_groups"])))
    offsets = bracket_ints(mv["occ_offsets"])
    offset = offsets[0] if offsets else -1
    obs.append(str(body_lo <= offset < body_hi))
    delta = offset - starts[0]
    obs.append(str(delta))
    obs.append(str(delta % 15))
    quotient = delta // 15 if delta % 15 == 0 else -1
    want_q = walk_indices[0] + 1 if walk_indices else -1
    obs.append(str(quotient) if quotient == want_q else unmet(quotient, want_q))
    obs.append(str(int(row("pool-decoder", "vertex_records_in_body")["value"]) - walked))

    # shadow R070-R087
    for i in range(3):
        refs = kv(row("shadow-waiver", f"rep{i}_refs")["value"])
        align_v = kv(row("shadow-waiver", f"rep{i}_alignment")["value"])
        align_d = kv(row("shadow-waiver", f"rep{i}_alignment")["detail"])
        max_ref = int(refs["max_ref"])
        elem = int(refs["elem"])
        obs.append(str(max_ref) if max_ref == elem - 1 else unmet(max_ref, elem - 1))
        distinct_refs = int(refs["distinct_refs"])
        obs.append(str(distinct_refs) if distinct_refs == elem else unmet(distinct_refs, elem))
        obs.append(repr((int(align_d["walk"]), int(align_d["pts"]), int(align_d["missing"]))))
        obs.append(align_v["pts_eq_pool_minus_missing"])
    tri = []
    degen = []
    manifold = []
    closed = []
    boundary = []
    for i in range(3):
        t = kv(row("shadow-waiver", f"rep{i}_triangulation")["value"])
        tri.append(int(t["triangles"]))
        degen.append(int(t["degenerate"]))
        manifold.append(t["manifold"] == "True")
        closed.append(t["closed"] == "True")
        boundary.append(int(t["boundary_edges"]))
    obs.append(repr(tri))
    obs.append(str(sum(tri)))
    obs.append(repr(degen))
    obs.append(repr(manifold))
    obs.append(repr(closed))
    obs.append(repr(boundary))

    # tail R088-R091
    obs.append(repr((int(row("mesh", "vertex_count")["value"]), int(row("mesh", "triangle_count")["value"]))))
    obs.append(repr((row("mesh", "l2_status")["value"], row("mesh", "l2_failed_check")["value"])))
    obs.append(row("full-export", "verdict")["value"])
    fb = kv(row("fallback", "surface_scan")["value"])
    obs.append(str(all(int(v) == 0 for v in fb.values())))

    if len(obs) != 91:
        raise ValueError(f"derived {len(obs)} observations, expected 91")
    return obs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--source", type=Path, default=SOURCE)
    args = parser.parse_args()
    observed = derive(args.source)
    matches = 0
    rows_out = []
    for (check_id, category, description, expected), got in zip(EXPECTED, observed, strict=True):
        result = "MATCH" if got == expected else "MISMATCH"
        matches += result == "MATCH"
        rows_out.append([check_id, category, description, expected, got, result])
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["check_id", "category", "description", "expected", "observed", "result"])
        writer.writerows(rows_out)
    print(f"{matches}/91 checks MATCH")
    return 0 if matches == 91 else 1


if __name__ == "__main__":
    sys.exit(main())
