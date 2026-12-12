"""dyn-443: independent recount of dyn-383's 91-check verdict on dyn-316.

Every observed value is re-derived here from the committed dyn-168
PalmDown downstream CSV with parsers written for this script. The dyn-383
script and its aggregates are not read or reused; the only dyn-383 input
is the transcription below of its checks CSV claimed column (dyn316_claimed,
whose values are dyn-303's claims as carried through dyn-316), used solely
as the target each re-derived observation is compared against.
"""

import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-443-dyn383-recount-checks.csv"

CLAIMS = [
    ('R001', 'source', 'data rows', 42),
    ('R002', 'source', 'keys unique (rows == keys)', True),
    ('R003', 'source', 'stages present', 11),
    ('R004', 'source', 'source CSV sha256', '3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183'),
    ('R005', 'source', 'corpus file sha256 cell', 'bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0'),
    ('R006', 'pool', 'declared pool_groups value', 3),
    ('R007', 'pool', 'parsed group count', 3),
    ('R008', 'pool', 'group counts', [64539, 14490, 14493]),
    ('R009', 'pool', 'walked vertices (sum of counts)', 93522),
    ('R010', 'pool', 'walked equals pool_vertices cell', 93522),
    ('R011', 'pool', 'group starts strictly ascending', True),
    ('R012', 'pool', 'global distinct', 93518),
    ('R013', 'pool', 'flat (with duplicates) equals walked', 93522),
    ('R014', 'pool', 'walked - distinct (duplicate slots)', 4),
    ('R015', 'rep', 'rep0 group start equals pool group 0', 219163446),
    ('R016', 'rep', 'rep0 distinct equals group count', 64539),
    ('R017', 'rep', 'rep0 distinct - elem equals missing', 1),
    ('R018', 'rep', 'rep0 pts equals elem', 64538),
    ('R019', 'rep', 'rep0 law', 'flat'),
    ('R020', 'rep', 'rep0 region_end - node - 4*writes', 48),
    ('R021', 'rep', 'rep1 group start equals pool group 1', 231423721),
    ('R022', 'rep', 'rep1 distinct equals group count', 14490),
    ('R023', 'rep', 'rep1 distinct - elem equals missing', 0),
    ('R024', 'rep', 'rep1 pts equals elem', 14490),
    ('R025', 'rep', 'rep1 law', 'flat'),
    ('R026', 'rep', 'rep1 region_end - node - 4*writes', 48),
    ('R027', 'rep', 'rep2 group start equals pool group 2', 235316307),
    ('R028', 'rep', 'rep2 distinct equals group count', 14493),
    ('R029', 'rep', 'rep2 distinct - elem equals missing', 0),
    ('R030', 'rep', 'rep2 pts equals elem', 14493),
    ('R031', 'rep', 'rep2 law', 'flat'),
    ('R032', 'rep', 'rep2 region_end - node - 4*writes', 48),
    ('R033', 'rep', 'missing per rep', [1, 0, 0]),
    ('R034', 'rep', 'elem per rep', [64538, 14490, 14493]),
    ('R035', 'rep', 'total missing', 1),
    ('R036', 'rep', 'sum of per-rep distinct - global distinct', 4),
    ('R037', 'rep', 'nodes strictly ascending', True),
    ('R038', 'rep', 'token node offsets', [213136390, 213136540, 213136690]),
    ('R039', 'rep', 'token_nodes value', 6),
    ('R040', 'rep', 'token node rows all undecoded', 3),
    ('R041', 'span', 'body_bytes = body_hi - body_lo', 24685851),
    ('R042', 'span', 'body_bytes value', 24685851),
    ('R043', 'span', 'territory starts equal rep region_end', [213911908, 230209445, 234100969]),
    ('R044', 'span', 'territory ends (rep0, rep1 at next node; rep2 at body_hi)', [230035517, 233927005, 237822102]),
    ('R045', 'span', 'pool starts inside body', True),
    ('R046', 'span', 'territories total', 23562302),
    ('R047', 'span', '(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes', 347892),
    ('R048', 'raise', 'store-export N of M', (1, 93518)),
    ('R049', 'raise', 'composite-decode N of M', (1, 93518)),
    ('R050', 'raise', 'store/composite raise texts identical', True),
    ('R051', 'raise', 'N of M agree with global distinct and missing', (1, 93518)),
    ('R052', 'raise', 'reps decoded / pool groups in text', (3, 3)),
    ('R053', 'raise', 'error_class values', ('undecoded-variant', 'undecoded-variant')),
    ('R054', 'raise', 'store-export verdict', 'raised'),
    ('R055', 'raise', 'table walk fails at element/words-left/declared', (109, 4, 194)),
    ('R056', 'raise', 'raw-array law multiplier / selected / candidates', (64538, 0, 9)),
    ('R057', 'raise', 'multiplier equals rep0 elem', 64538),
    ('R058', 'vertex', 'missing walk indices', [64404]),
    ('R059', 'vertex', 'index below rep0 group count', True),
    ('R060', 'vertex', 'tolerance multiple of NOISE_REL (2 dp)', 2.15),
    ('R061', 'vertex', 'tolerance above NOISE_REL', True),
    ('R062', 'vertex', 'occurrences in body / file', (1, 1)),
    ('R063', 'vertex', 'hits in decoded reps', 0),
    ('R064', 'vertex', 'hits in other pool groups', []),
    ('R065', 'vertex', 'record offset inside body', True),
    ('R066', 'vertex', 'record offset - group0 start', 966075),
    ('R067', 'vertex', '(offset - start) mod 15', 0),
    ('R068', 'vertex', '(offset - start) / 15 equals walk index + 1', 64405),
    ('R069', 'vertex', 'vertex records in body - walked', 8),
    ('R070', 'shadow', 'rep0 max_ref = elem - 1', 64537),
    ('R071', 'shadow', 'rep0 distinct_refs = elem', 64538),
    ('R072', 'shadow', 'rep0 alignment walk/pts/missing', (64539, 64538, 1)),
    ('R073', 'shadow', 'rep0 pts == walk - missing flag', False),
    ('R074', 'shadow', 'rep1 max_ref = elem - 1', 14489),
    ('R075', 'shadow', 'rep1 distinct_refs = elem', 14490),
    ('R076', 'shadow', 'rep1 alignment walk/pts/missing', (14490, 14490, 0)),
    ('R077', 'shadow', 'rep1 pts == walk - missing flag', False),
    ('R078', 'shadow', 'rep2 max_ref = elem - 1', 14492),
    ('R079', 'shadow', 'rep2 distinct_refs = elem', 14493),
    ('R080', 'shadow', 'rep2 alignment walk/pts/missing', (14493, 14493, 0)),
    ('R081', 'shadow', 'rep2 pts == walk - missing flag', False),
    ('R082', 'shadow', 'triangles per rep', [129208, 28992, 28997]),
    ('R083', 'shadow', 'triangles total', 187197),
    ('R084', 'shadow', 'degenerate per rep', [1, 0, 0]),
    ('R085', 'shadow', 'manifold per rep', [False, True, True]),
    ('R086', 'shadow', 'closed per rep', [False, True, False]),
    ('R087', 'shadow', 'boundary edges per rep', [0, 0, 3]),
    ('R088', 'tail', 'mesh vertex / triangle counts', (0, 0)),
    ('R089', 'tail', 'l2 status / failed check', ('fail', 'empty-mesh')),
    ('R090', 'tail', 'full-export verdict', 'exported'),
    ('R091', 'tail', 'fallback census numeric fields all zero', True),
]


def load_rows():
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        raw = list(csv.reader(handle))
    rows = []
    for fields in raw[1:]:
        if len(fields) > 4:
            fields = fields[:3] + [",".join(fields[3:])]
        stage, metric, value, detail = fields
        rows.append(
            {"stage": stage, "metric": metric, "value": value, "detail": detail}
        )
    index = {(row["stage"], row["metric"]): row for row in rows}
    return rows, index


def tokens(text):
    return dict(re.findall(r"(\w+)=([^\s;]+)", text))


def as_bool(text):
    if text == "True":
        return True
    if text == "False":
        return False
    raise ValueError(f"not a bool token: {text!r}")


def bracket_ints(text):
    match = re.search(r"\[([^\]\)]*)[\]\)]", text)
    if match is None:
        raise ValueError(f"no bracket list in: {text!r}")
    inner = match.group(1).strip()
    if not inner:
        return []
    return [int(part) for part in inner.split(",") if part.strip()]


def check_eq(value, expected):
    return value if value == expected else ("UNMET", value, expected)


def derive(rows, index):
    obs = {}

    obs["R001"] = len(rows)
    obs["R002"] = len(rows) == len(index)
    obs["R003"] = len({row["stage"] for row in rows})
    obs["R004"] = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    obs["R005"] = index[("file", "sha256")]["value"]

    pool_row = index[("pool-decoder", "pool_groups")]
    groups = [
        (int(start), int(count))
        for start, count in re.findall(r"@(\d+):count=(\d+)", pool_row["detail"])
    ]
    starts = [start for start, _ in groups]
    counts = [count for _, count in groups]
    walked = sum(counts)
    global_distinct = int(
        index[("mixedwrite-absorption", "distinct_pool_vertices")]["value"]
    )
    flat_detail = index[("mixedwrite-absorption", "distinct_pool_vertices")]["detail"]
    flat_walked = int(re.search(r"(\d+)", flat_detail).group(1))

    obs["R006"] = int(pool_row["value"])
    obs["R007"] = len(groups)
    obs["R008"] = counts
    obs["R009"] = walked
    obs["R010"] = check_eq(
        walked, int(index[("pool-decoder", "pool_vertices")]["value"])
    )
    obs["R011"] = all(a < b for a, b in zip(starts, starts[1:]))
    obs["R012"] = global_distinct
    obs["R013"] = check_eq(flat_walked, walked)
    obs["R014"] = walked - global_distinct

    reps = []
    for i in range(3):
        row = index[("mixedwrite-absorption", f"rep{i}")]
        vals = tokens(row["value"])
        det = tokens(row["detail"])
        reps.append(
            {
                "law": vals["law"],
                "elem": int(vals["elem"]),
                "pts": int(vals["pts"]),
                "distinct": int(vals["distinct"]),
                "missing": int(vals["missing"]),
                "group": int(re.search(r"group@(\d+)", row["detail"]).group(1)),
                "node": int(det["node"]),
                "region_end": int(det["region_end"]),
                "writes": int(det["write_count"]),
            }
        )

    first_rep_id = 15
    for i, rep in enumerate(reps):
        base = first_rep_id + 6 * i
        obs[f"R{base:03d}"] = check_eq(rep["group"], starts[i])
        obs[f"R{base + 1:03d}"] = check_eq(rep["distinct"], counts[i])
        obs[f"R{base + 2:03d}"] = check_eq(
            rep["distinct"] - rep["elem"], rep["missing"]
        )
        obs[f"R{base + 3:03d}"] = check_eq(rep["pts"], rep["elem"])
        obs[f"R{base + 4:03d}"] = rep["law"]
        obs[f"R{base + 5:03d}"] = rep["region_end"] - rep["node"] - 4 * rep["writes"]

    obs["R033"] = [rep["missing"] for rep in reps]
    obs["R034"] = [rep["elem"] for rep in reps]
    obs["R035"] = sum(rep["missing"] for rep in reps)
    obs["R036"] = sum(rep["distinct"] for rep in reps) - global_distinct
    nodes = [rep["node"] for rep in reps]
    obs["R037"] = all(a < b for a, b in zip(nodes, nodes[1:]))

    token_rows = [
        row for row in rows if row["metric"].startswith("node@")
    ]
    obs["R038"] = [int(row["metric"].split("@", 1)[1]) for row in token_rows]
    obs["R039"] = int(index[("mixedwrite-absorption", "token_nodes")]["value"])
    obs["R040"] = sum(1 for row in token_rows if row["value"] == "undecoded")

    span = tokens(index[("locator", "stdcont_0_span")]["detail"])
    body_lo = int(span["body_lo"])
    body_hi = int(span["body_hi"])
    territories = []
    for i in range(3):
        detail = index[("shadow-waiver", f"rep{i}_refs")]["detail"]
        pair = bracket_ints(detail)
        territories.append((pair[0], pair[1]))
    territory_total = sum(end - start for start, end in territories)
    rep1_region = reps[1]["region_end"] - reps[1]["node"]
    rep2_region = reps[2]["region_end"] - reps[2]["node"]

    obs["R041"] = check_eq(body_hi - body_lo, int(span["body_bytes"]))
    obs["R042"] = int(span["body_bytes"])
    obs["R043"] = check_eq(
        [start for start, _ in territories],
        [rep["region_end"] for rep in reps],
    )
    obs["R044"] = check_eq(
        [end for _, end in territories],
        [nodes[1], nodes[2], body_hi],
    )
    obs["R045"] = all(body_lo <= start < body_hi for start in starts)
    obs["R046"] = territory_total
    obs["R047"] = check_eq(
        (body_hi - reps[0]["region_end"]) - territory_total,
        rep1_region + rep2_region,
    )

    store_detail = index[("store-export", "error_class")]["detail"]
    comp_detail = index[("composite-decode", "error_class")]["detail"]

    def n_of_m(text):
        num, den = re.search(r"(\d+) of (\d+) pool vertices", text).groups()
        return (int(num), int(den))

    obs["R048"] = n_of_m(store_detail)
    obs["R049"] = n_of_m(comp_detail)
    obs["R050"] = store_detail == comp_detail
    obs["R051"] = check_eq(n_of_m(store_detail), (obs["R035"], global_distinct))
    decoded, pool_groups = re.search(
        r"(\d+) law-decoded reps for (\d+) pool groups", store_detail
    ).groups()
    obs["R052"] = (int(decoded), int(pool_groups))
    obs["R053"] = (
        index[("store-export", "error_class")]["value"],
        index[("composite-decode", "error_class")]["value"],
    )
    obs["R054"] = index[("store-export", "verdict")]["value"]
    element, words_left, declared = re.search(
        r"element (\d+) \(shape 0 needs 3 f32 words, (\d+) left of the declared (\d+)\)",
        store_detail,
    ).groups()
    obs["R055"] = (int(element), int(words_left), int(declared))
    multiplier, selected, candidates = re.search(
        r"12\*(\d+)\].*?selects (\d+) of the (\d+) candidate", store_detail
    ).groups()
    obs["R056"] = (int(multiplier), int(selected), int(candidates))
    obs["R057"] = check_eq(int(multiplier), reps[0]["elem"])

    miss_row = index[("mixedwrite-absorption", "rep0_missing_vertex")]
    miss_detail = miss_row["detail"]
    miss_tokens = tokens(miss_detail)
    walk_indices = bracket_ints(miss_row["value"])
    offsets = bracket_ints(miss_tokens["occ_offsets"])
    tol = float(miss_tokens["tol_best_rel"])
    noise = float(re.search(r"NOISE_REL=([0-9.eE+-]+)", miss_detail).group(1))

    obs["R058"] = walk_indices
    obs["R059"] = all(idx < counts[0] for idx in walk_indices)
    obs["R060"] = round(tol / noise, 2)
    obs["R061"] = tol > noise
    obs["R062"] = (
        int(miss_tokens["vrec_occurrences_in_body"]),
        int(miss_tokens["vrec_occurrences_in_file"]),
    )
    obs["R063"] = int(miss_tokens["in_decoded_reps"])
    obs["R064"] = bracket_ints("x=" + miss_tokens["in_other_pool_groups"])
    obs["R065"] = all(body_lo <= off < body_hi for off in offsets)
    obs["R066"] = offsets[0] - starts[0]
    obs["R067"] = (offsets[0] - starts[0]) % 15
    obs["R068"] = check_eq((offsets[0] - starts[0]) // 15, walk_indices[0] + 1)
    obs["R069"] = (
        int(index[("pool-decoder", "vertex_records_in_body")]["value"]) - walked
    )

    triangles = []
    degenerate = []
    manifold = []
    closed = []
    boundary = []
    for i in range(3):
        refs = tokens(index[("shadow-waiver", f"rep{i}_refs")]["value"])
        align_row = index[("shadow-waiver", f"rep{i}_alignment")]
        align = tokens(align_row["detail"])
        tri = tokens(index[("shadow-waiver", f"rep{i}_triangulation")]["value"])
        triangles.append(int(tri["triangles"]))
        degenerate.append(int(tri["degenerate"]))
        manifold.append(as_bool(tri["manifold"]))
        closed.append(as_bool(tri["closed"]))
        boundary.append(int(tri["boundary_edges"]))
        base = 70 + 4 * i
        obs[f"R{base:03d}"] = check_eq(
            int(refs["max_ref"]), int(refs["elem"]) - 1
        )
        obs[f"R{base + 1:03d}"] = check_eq(
            int(refs["distinct_refs"]), int(refs["elem"])
        )
        obs[f"R{base + 2:03d}"] = (
            int(align["walk"]),
            int(align["pts"]),
            int(align["missing"]),
        )
        obs[f"R{base + 3:03d}"] = as_bool(
            tokens(align_row["value"])["pts_eq_pool_minus_missing"]
        )

    obs["R082"] = triangles
    obs["R083"] = sum(triangles)
    obs["R084"] = degenerate
    obs["R085"] = manifold
    obs["R086"] = closed
    obs["R087"] = boundary

    obs["R088"] = (
        int(index[("mesh", "vertex_count")]["value"]),
        int(index[("mesh", "triangle_count")]["value"]),
    )
    obs["R089"] = (
        index[("mesh", "l2_status")]["value"],
        index[("mesh", "l2_failed_check")]["value"],
    )
    obs["R090"] = index[("full-export", "verdict")]["value"]
    census = tokens(index[("fallback", "surface_scan")]["value"])
    obs["R091"] = all(int(value) == 0 for value in census.values())
    return obs


def render(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (list, tuple)):
        return repr(value)
    return str(value)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    rows, index = load_rows()
    observed_by_id = derive(rows, index)
    matches = 0
    out_rows = []
    for check_id, category, description, claimed in CLAIMS:
        observed = observed_by_id[check_id]
        result = "MATCH" if repr(claimed) == repr(observed) else "MISMATCH"
        if result == "MATCH":
            matches += 1
        out_rows.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "dyn383_claimed": render(claimed),
                "observed": render(observed),
                "result": result,
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "check_id",
                "category",
                "description",
                "dyn383_claimed",
                "observed",
                "result",
            ],
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(out_rows)
    print(f"{matches}/{len(CLAIMS)} checks MATCH")
    return 0 if matches == len(CLAIMS) else 1


if __name__ == "__main__":
    sys.exit(main())
