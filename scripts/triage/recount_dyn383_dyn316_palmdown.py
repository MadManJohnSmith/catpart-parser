#!/usr/bin/env python3
"""Independent recount of dyn-316's 91-check verdict on dyn-303.

Every observed value is derived here from the committed dyn-168 CSV
with a fresh DictReader-based parser.  The claimed column below is a
transcription of dyn-316's checks CSV (the claim under recount); no
dyn-316 script, aggregate or test is read or reused.
"""

import csv
import hashlib
import re
import sys
from pathlib import Path

SOURCE = Path("docs/evidence/data/dyn-168-palmdown-downstream.csv")
OUTPUT = Path("docs/evidence/data/dyn-383-dyn316-recount-checks.csv")

CLAIMS = [
    ("R001", "source", "data rows", 42),
    ("R002", "source", "keys unique (rows == keys)", True),
    ("R003", "source", "stages present", 11),
    ("R004", "source", "source CSV sha256", "3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183"),
    ("R005", "source", "corpus file sha256 cell", "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0"),
    ("R006", "pool", "declared pool_groups value", 3),
    ("R007", "pool", "parsed group count", 3),
    ("R008", "pool", "group counts", [64539, 14490, 14493]),
    ("R009", "pool", "walked vertices (sum of counts)", 93522),
    ("R010", "pool", "walked equals pool_vertices cell", 93522),
    ("R011", "pool", "group starts strictly ascending", True),
    ("R012", "pool", "global distinct", 93518),
    ("R013", "pool", "flat (with duplicates) equals walked", 93522),
    ("R014", "pool", "walked - distinct (duplicate slots)", 4),
    ("R015", "rep", "rep0 group start equals pool group 0", 219163446),
    ("R016", "rep", "rep0 distinct equals group count", 64539),
    ("R017", "rep", "rep0 distinct - elem equals missing", 1),
    ("R018", "rep", "rep0 pts equals elem", 64538),
    ("R019", "rep", "rep0 law", "flat"),
    ("R020", "rep", "rep0 region_end - node - 4*writes", 48),
    ("R021", "rep", "rep1 group start equals pool group 1", 231423721),
    ("R022", "rep", "rep1 distinct equals group count", 14490),
    ("R023", "rep", "rep1 distinct - elem equals missing", 0),
    ("R024", "rep", "rep1 pts equals elem", 14490),
    ("R025", "rep", "rep1 law", "flat"),
    ("R026", "rep", "rep1 region_end - node - 4*writes", 48),
    ("R027", "rep", "rep2 group start equals pool group 2", 235316307),
    ("R028", "rep", "rep2 distinct equals group count", 14493),
    ("R029", "rep", "rep2 distinct - elem equals missing", 0),
    ("R030", "rep", "rep2 pts equals elem", 14493),
    ("R031", "rep", "rep2 law", "flat"),
    ("R032", "rep", "rep2 region_end - node - 4*writes", 48),
    ("R033", "rep", "missing per rep", [1, 0, 0]),
    ("R034", "rep", "elem per rep", [64538, 14490, 14493]),
    ("R035", "rep", "total missing", 1),
    ("R036", "rep", "sum of per-rep distinct - global distinct", 4),
    ("R037", "rep", "nodes strictly ascending", True),
    ("R038", "rep", "token node offsets", [213136390, 213136540, 213136690]),
    ("R039", "rep", "token_nodes value", 6),
    ("R040", "rep", "token node rows all undecoded", 3),
    ("R041", "span", "body_bytes = body_hi - body_lo", 24685851),
    ("R042", "span", "body_bytes value", 24685851),
    ("R043", "span", "territory starts equal rep region_end", [213911908, 230209445, 234100969]),
    ("R044", "span", "territory ends (rep0, rep1 at next node; rep2 at body_hi)", [230035517, 233927005, 237822102]),
    ("R045", "span", "pool starts inside body", True),
    ("R046", "span", "territories total", 23562302),
    ("R047", "span", "(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes", 347892),
    ("R048", "raise", "store-export N of M", (1, 93518)),
    ("R049", "raise", "composite-decode N of M", (1, 93518)),
    ("R050", "raise", "store/composite raise texts identical", True),
    ("R051", "raise", "N of M agree with global distinct and missing", (1, 93518)),
    ("R052", "raise", "reps decoded / pool groups in text", (3, 3)),
    ("R053", "raise", "error_class values", ("undecoded-variant", "undecoded-variant")),
    ("R054", "raise", "store-export verdict", "raised"),
    ("R055", "raise", "table walk fails at element/words-left/declared", (109, 4, 194)),
    ("R056", "raise", "raw-array law multiplier / selected / candidates", (64538, 0, 9)),
    ("R057", "raise", "multiplier equals rep0 elem", 64538),
    ("R058", "vertex", "missing walk indices", [64404]),
    ("R059", "vertex", "index below rep0 group count", True),
    ("R060", "vertex", "tolerance multiple of NOISE_REL (2 dp)", 2.15),
    ("R061", "vertex", "tolerance above NOISE_REL", True),
    ("R062", "vertex", "occurrences in body / file", (1, 1)),
    ("R063", "vertex", "hits in decoded reps", 0),
    ("R064", "vertex", "hits in other pool groups", []),
    ("R065", "vertex", "record offset inside body", True),
    ("R066", "vertex", "record offset - group0 start", 966075),
    ("R067", "vertex", "(offset - start) mod 15", 0),
    ("R068", "vertex", "(offset - start) / 15 equals walk index + 1", 64405),
    ("R069", "vertex", "vertex records in body - walked", 8),
    ("R070", "shadow", "rep0 max_ref = elem - 1", 64537),
    ("R071", "shadow", "rep0 distinct_refs = elem", 64538),
    ("R072", "shadow", "rep0 alignment walk/pts/missing", (64539, 64538, 1)),
    ("R073", "shadow", "rep0 pts == walk - missing flag", False),
    ("R074", "shadow", "rep1 max_ref = elem - 1", 14489),
    ("R075", "shadow", "rep1 distinct_refs = elem", 14490),
    ("R076", "shadow", "rep1 alignment walk/pts/missing", (14490, 14490, 0)),
    ("R077", "shadow", "rep1 pts == walk - missing flag", False),
    ("R078", "shadow", "rep2 max_ref = elem - 1", 14492),
    ("R079", "shadow", "rep2 distinct_refs = elem", 14493),
    ("R080", "shadow", "rep2 alignment walk/pts/missing", (14493, 14493, 0)),
    ("R081", "shadow", "rep2 pts == walk - missing flag", False),
    ("R082", "shadow", "triangles per rep", [129208, 28992, 28997]),
    ("R083", "shadow", "triangles total", 187197),
    ("R084", "shadow", "degenerate per rep", [1, 0, 0]),
    ("R085", "shadow", "manifold per rep", [False, True, True]),
    ("R086", "shadow", "closed per rep", [False, True, False]),
    ("R087", "shadow", "boundary edges per rep", [0, 0, 3]),
    ("R088", "tail", "mesh vertex / triangle counts", (0, 0)),
    ("R089", "tail", "l2 status / failed check", ("fail", "empty-mesh")),
    ("R090", "tail", "full-export verdict", "exported"),
    ("R091", "tail", "fallback census numeric fields all zero", True),
]


def tokens(text):
    return dict(re.findall(r"([A-Za-z0-9_]+)=([^\s;()\[\],]+)", text))


def bracket_ints(text, marker):
    match = re.search(marker + r"=\[([^\]]*)\]", text)
    if match is None:
        raise ValueError(f"missing bracket list for {marker}")
    return [int(part) for part in match.group(1).split(",") if part.strip()]


def gated(value, expected):
    return value if value == expected else ("UNMET", value, expected)


def as_bool(text):
    return {"True": True, "False": False}[text]


def derive():
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        if row.get(None):
            row["detail"] = ",".join([row["detail"], *row[None]])
    by_key = {}
    for row in rows:
        by_key[(row["stage"], row["metric"])] = row

    def cell(stage, metric):
        return by_key[(stage, metric)]

    span = tokens(cell("locator", "stdcont_0_span")["detail"])
    body_lo = int(span["body_lo"])
    body_hi = int(span["body_hi"])

    group_pairs = re.findall(
        r"@(\d+):count=(\d+)", cell("pool-decoder", "pool_groups")["detail"]
    )
    starts = [int(start) for start, _count in group_pairs]
    counts = [int(count) for _start, count in group_pairs]
    walked = sum(counts)

    distinct_row = cell("mixedwrite-absorption", "distinct_pool_vertices")
    global_distinct = int(distinct_row["value"])
    flat = int(re.search(r"flat pool vertices (\d+)", distinct_row["detail"]).group(1))

    reps = []
    for index in range(3):
        row = cell("mixedwrite-absorption", f"rep{index}")
        values = tokens(row["value"])
        detail = tokens(row["detail"])
        reps.append(
            {
                "law": values["law"],
                "elem": int(values["elem"]),
                "pts": int(values["pts"]),
                "distinct": int(values["distinct"]),
                "missing": int(values["missing"]),
                "group": int(re.search(r"group@(\d+)", row["detail"]).group(1)),
                "node": int(detail["node"]),
                "region_end": int(detail["region_end"]),
                "writes": int(detail["write_count"]),
            }
        )

    missing_row = cell("mixedwrite-absorption", "rep0_missing_vertex")
    missing_detail = missing_row["value"] + " " + missing_row["detail"]
    missing_tokens = tokens(missing_detail)
    walk_indices = bracket_ints(missing_detail, "pool_walk_indices")
    walk_index = walk_indices[0]
    tol_best = float(missing_tokens["tol_best_rel"])
    noise_rel = float(missing_tokens["NOISE_REL"])
    occ_offsets = bracket_ints(missing_detail, "occ_offsets")
    offset = occ_offsets[0]

    alignments = []
    refs = []
    triangulations = []
    territories = []
    for index in range(3):
        align_row = cell("shadow-waiver", f"rep{index}_alignment")
        align_detail = tokens(align_row["detail"])
        alignments.append(
            {
                "flag": as_bool(tokens(align_row["value"])["pts_eq_pool_minus_missing"]),
                "walk": int(align_detail["walk"]),
                "pts": int(align_detail["pts"]),
                "missing": int(align_detail["missing"]),
            }
        )
        refs_row = cell("shadow-waiver", f"rep{index}_refs")
        refs_values = tokens(refs_row["value"])
        refs.append(
            {
                "max_ref": int(refs_values["max_ref"]),
                "elem": int(refs_values["elem"]),
                "distinct_refs": int(refs_values["distinct_refs"]),
            }
        )
        tri_values = tokens(cell("shadow-waiver", f"rep{index}_triangulation")["value"])
        triangulations.append(
            {
                "triangles": int(tri_values["triangles"]),
                "degenerate": int(tri_values["degenerate"]),
                "manifold": as_bool(tri_values["manifold"]),
                "closed": as_bool(tri_values["closed"]),
                "boundary_edges": int(tri_values["boundary_edges"]),
            }
        )
        terr = re.search(r"territory=\[(\d+), (\d+)\)", refs_row["detail"])
        territories.append((int(terr.group(1)), int(terr.group(2))))

    store_detail = cell("store-export", "error_class")["detail"]
    composite_detail = cell("composite-decode", "error_class")["detail"]

    def nom_pair(text):
        match = re.search(r"(\d+) of (\d+) pool vertices", text)
        return (int(match.group(1)), int(match.group(2)))

    store_nom = nom_pair(store_detail)
    fail_match = re.search(
        r"at element (\d+) \(shape \d+ needs \d+ f32 words, (\d+) left "
        r"of the declared (\d+)\)",
        store_detail,
    )
    table_fail = tuple(int(fail_match.group(i)) for i in (1, 2, 3))
    raw_match = re.search(
        r"payload\[start \+ 12\*(\d+)\] == 0xFF selects (\d+) of the (\d+) candidate",
        store_detail,
    )
    raw_array = tuple(int(raw_match.group(i)) for i in (1, 2, 3))
    reps_match = re.search(r"\((\d+) law-decoded reps for (\d+) pool groups", store_detail)
    reps_in_text = (int(reps_match.group(1)), int(reps_match.group(2)))

    token_rows = [
        row
        for row in rows
        if row["stage"] == "mixedwrite-absorption" and row["metric"].startswith("node@")
    ]
    token_offsets = [int(row["metric"].split("@", 1)[1]) for row in token_rows]

    territory_starts = [start for start, _end in territories]
    territory_ends = [end for _start, end in territories]
    expected_ends = [reps[1]["node"], reps[2]["node"], body_hi]
    territories_total = sum(end - start for start, end in territories)
    gap_lhs = (body_hi - reps[0]["region_end"]) - territories_total
    gap_rhs = (reps[1]["region_end"] - reps[1]["node"]) + (
        reps[2]["region_end"] - reps[2]["node"]
    )
    total_missing = sum(rep["missing"] for rep in reps)
    quotient = (offset - starts[0]) // 15
    fallback_values = tokens(cell("fallback", "surface_scan")["detail"])

    obs = {}
    obs["R001"] = len(rows)
    obs["R002"] = len(by_key) == len(rows)
    obs["R003"] = len({row["stage"] for row in rows})
    obs["R004"] = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    obs["R005"] = cell("file", "sha256")["value"]
    obs["R006"] = int(cell("pool-decoder", "pool_groups")["value"])
    obs["R007"] = len(group_pairs)
    obs["R008"] = counts
    obs["R009"] = walked
    obs["R010"] = gated(walked, int(cell("pool-decoder", "pool_vertices")["value"]))
    obs["R011"] = all(a < b for a, b in zip(starts, starts[1:]))
    obs["R012"] = global_distinct
    obs["R013"] = gated(flat, walked)
    obs["R014"] = walked - global_distinct

    for index, rep in enumerate(reps):
        base = 15 + 6 * index
        obs[f"R{base:03d}"] = gated(rep["group"], starts[index])
        obs[f"R{base + 1:03d}"] = gated(rep["distinct"], counts[index])
        obs[f"R{base + 2:03d}"] = gated(rep["distinct"] - rep["elem"], rep["missing"])
        obs[f"R{base + 3:03d}"] = gated(rep["pts"], rep["elem"])
        obs[f"R{base + 4:03d}"] = rep["law"]
        obs[f"R{base + 5:03d}"] = rep["region_end"] - rep["node"] - 4 * rep["writes"]

    obs["R033"] = [rep["missing"] for rep in reps]
    obs["R034"] = [rep["elem"] for rep in reps]
    obs["R035"] = total_missing
    obs["R036"] = sum(rep["distinct"] for rep in reps) - global_distinct
    rep_nodes = [rep["node"] for rep in reps]
    obs["R037"] = all(a < b for a, b in zip(rep_nodes, rep_nodes[1:]))
    obs["R038"] = token_offsets
    obs["R039"] = int(cell("mixedwrite-absorption", "token_nodes")["value"])
    obs["R040"] = sum(1 for row in token_rows if row["value"] == "undecoded")
    obs["R041"] = gated(body_hi - body_lo, int(span["body_bytes"]))
    obs["R042"] = int(span["body_bytes"])
    obs["R043"] = gated(territory_starts, [rep["region_end"] for rep in reps])
    obs["R044"] = gated(territory_ends, expected_ends)
    obs["R045"] = all(body_lo <= start < body_hi for start in starts)
    obs["R046"] = territories_total
    obs["R047"] = gated(gap_lhs, gap_rhs)
    obs["R048"] = store_nom
    obs["R049"] = nom_pair(composite_detail)
    obs["R050"] = store_detail == composite_detail
    obs["R051"] = gated((total_missing, global_distinct), store_nom)
    obs["R052"] = gated(reps_in_text, (len(reps), len(group_pairs)))
    obs["R053"] = (
        cell("store-export", "error_class")["value"],
        cell("composite-decode", "error_class")["value"],
    )
    obs["R054"] = cell("store-export", "verdict")["value"]
    obs["R055"] = table_fail
    obs["R056"] = raw_array
    obs["R057"] = gated(raw_array[0], reps[0]["elem"])
    obs["R058"] = walk_indices
    obs["R059"] = walk_index < counts[0]
    obs["R060"] = round(tol_best / noise_rel, 2)
    obs["R061"] = tol_best > noise_rel
    obs["R062"] = (
        int(missing_tokens["vrec_occurrences_in_body"]),
        int(missing_tokens["vrec_occurrences_in_file"]),
    )
    obs["R063"] = int(missing_tokens["in_decoded_reps"])
    obs["R064"] = bracket_ints(missing_detail, "in_other_pool_groups")
    obs["R065"] = body_lo <= offset < body_hi
    obs["R066"] = offset - starts[0]
    obs["R067"] = (offset - starts[0]) % 15
    obs["R068"] = gated(quotient, walk_index + 1)
    obs["R069"] = int(cell("pool-decoder", "vertex_records_in_body")["value"]) - walked

    for index in range(3):
        base = 70 + 4 * index
        obs[f"R{base:03d}"] = gated(refs[index]["max_ref"], refs[index]["elem"] - 1)
        obs[f"R{base + 1:03d}"] = gated(refs[index]["distinct_refs"], refs[index]["elem"])
        align = alignments[index]
        obs[f"R{base + 2:03d}"] = (align["walk"], align["pts"], align["missing"])
        obs[f"R{base + 3:03d}"] = align["flag"]

    obs["R082"] = [tri["triangles"] for tri in triangulations]
    obs["R083"] = sum(tri["triangles"] for tri in triangulations)
    obs["R084"] = [tri["degenerate"] for tri in triangulations]
    obs["R085"] = [tri["manifold"] for tri in triangulations]
    obs["R086"] = [tri["closed"] for tri in triangulations]
    obs["R087"] = [tri["boundary_edges"] for tri in triangulations]
    obs["R088"] = (
        int(cell("mesh", "vertex_count")["value"]),
        int(cell("mesh", "triangle_count")["value"]),
    )
    obs["R089"] = (
        cell("mesh", "l2_status")["value"],
        cell("mesh", "l2_failed_check")["value"],
    )
    obs["R090"] = cell("full-export", "verdict")["value"]
    obs["R091"] = all(int(value) == 0 for value in fallback_values.values())
    return obs


def render(value):
    return value if isinstance(value, str) else repr(value)


def main():
    observed = derive()
    matched = 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["check_id", "category", "description", "dyn316_claimed", "observed", "result"])
        for check_id, category, description, claimed in CLAIMS:
            value = observed[check_id]
            result = "MATCH" if repr(claimed) == repr(value) else "MISMATCH"
            matched += result == "MATCH"
            writer.writerow([check_id, category, description, render(claimed), render(value), result])
    print(f"{matched}/{len(CLAIMS)} checks MATCH")
    return 0 if matched == len(CLAIMS) else 1


if __name__ == "__main__":
    sys.exit(main())
