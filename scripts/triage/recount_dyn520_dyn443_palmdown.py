"""dyn-520: independent recount of dyn-443's 91-check verdict on dyn-383.

Re-derives every observation from the committed dyn-168 downstream CSV
with a parser written for this recount. The only dyn-443 input is the
transcription of its claimed column (dyn383_claimed, the values dyn-383
claimed from dyn-316), used solely as the comparison target. No dyn-443
script, aggregate, or observed value is reused. The corpus binary is
never reopened.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-520-dyn443-recount-checks.csv"

# (check_id, category, description, dyn443_claimed)
META = [('R001', 'source', 'data rows', 42), ('R002', 'source', 'keys unique (rows == keys)', True), ('R003', 'source', 'stages present', 11), ('R004', 'source', 'source CSV sha256', '3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183'), ('R005', 'source', 'corpus file sha256 cell', 'bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0'), ('R006', 'pool', 'declared pool_groups value', 3), ('R007', 'pool', 'parsed group count', 3), ('R008', 'pool', 'group counts', [64539, 14490, 14493]), ('R009', 'pool', 'walked vertices (sum of counts)', 93522), ('R010', 'pool', 'walked equals pool_vertices cell', 93522), ('R011', 'pool', 'group starts strictly ascending', True), ('R012', 'pool', 'global distinct', 93518), ('R013', 'pool', 'flat (with duplicates) equals walked', 93522), ('R014', 'pool', 'walked - distinct (duplicate slots)', 4), ('R015', 'rep', 'rep0 group start equals pool group 0', 219163446), ('R016', 'rep', 'rep0 distinct equals group count', 64539), ('R017', 'rep', 'rep0 distinct - elem equals missing', 1), ('R018', 'rep', 'rep0 pts equals elem', 64538), ('R019', 'rep', 'rep0 law', 'flat'), ('R020', 'rep', 'rep0 region_end - node - 4*writes', 48), ('R021', 'rep', 'rep1 group start equals pool group 1', 231423721), ('R022', 'rep', 'rep1 distinct equals group count', 14490), ('R023', 'rep', 'rep1 distinct - elem equals missing', 0), ('R024', 'rep', 'rep1 pts equals elem', 14490), ('R025', 'rep', 'rep1 law', 'flat'), ('R026', 'rep', 'rep1 region_end - node - 4*writes', 48), ('R027', 'rep', 'rep2 group start equals pool group 2', 235316307), ('R028', 'rep', 'rep2 distinct equals group count', 14493), ('R029', 'rep', 'rep2 distinct - elem equals missing', 0), ('R030', 'rep', 'rep2 pts equals elem', 14493), ('R031', 'rep', 'rep2 law', 'flat'), ('R032', 'rep', 'rep2 region_end - node - 4*writes', 48), ('R033', 'rep', 'missing per rep', [1, 0, 0]), ('R034', 'rep', 'elem per rep', [64538, 14490, 14493]), ('R035', 'rep', 'total missing', 1), ('R036', 'rep', 'sum of per-rep distinct - global distinct', 4), ('R037', 'rep', 'nodes strictly ascending', True), ('R038', 'rep', 'token node offsets', [213136390, 213136540, 213136690]), ('R039', 'rep', 'token_nodes value', 6), ('R040', 'rep', 'token node rows all undecoded', 3), ('R041', 'span', 'body_bytes = body_hi - body_lo', 24685851), ('R042', 'span', 'body_bytes value', 24685851), ('R043', 'span', 'territory starts equal rep region_end', [213911908, 230209445, 234100969]), ('R044', 'span', 'territory ends (rep0, rep1 at next node; rep2 at body_hi)', [230035517, 233927005, 237822102]), ('R045', 'span', 'pool starts inside body', True), ('R046', 'span', 'territories total', 23562302), ('R047', 'span', '(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes', 347892), ('R048', 'raise', 'store-export N of M', (1, 93518)), ('R049', 'raise', 'composite-decode N of M', (1, 93518)), ('R050', 'raise', 'store/composite raise texts identical', True), ('R051', 'raise', 'N of M agree with global distinct and missing', (1, 93518)), ('R052', 'raise', 'reps decoded / pool groups in text', (3, 3)), ('R053', 'raise', 'error_class values', ('undecoded-variant', 'undecoded-variant')), ('R054', 'raise', 'store-export verdict', 'raised'), ('R055', 'raise', 'table walk fails at element/words-left/declared', (109, 4, 194)), ('R056', 'raise', 'raw-array law multiplier / selected / candidates', (64538, 0, 9)), ('R057', 'raise', 'multiplier equals rep0 elem', 64538), ('R058', 'vertex', 'missing walk indices', [64404]), ('R059', 'vertex', 'index below rep0 group count', True), ('R060', 'vertex', 'tolerance multiple of NOISE_REL (2 dp)', 2.15), ('R061', 'vertex', 'tolerance above NOISE_REL', True), ('R062', 'vertex', 'occurrences in body / file', (1, 1)), ('R063', 'vertex', 'hits in decoded reps', 0), ('R064', 'vertex', 'hits in other pool groups', []), ('R065', 'vertex', 'record offset inside body', True), ('R066', 'vertex', 'record offset - group0 start', 966075), ('R067', 'vertex', '(offset - start) mod 15', 0), ('R068', 'vertex', '(offset - start) / 15 equals walk index + 1', 64405), ('R069', 'vertex', 'vertex records in body - walked', 8), ('R070', 'shadow', 'rep0 max_ref = elem - 1', 64537), ('R071', 'shadow', 'rep0 distinct_refs = elem', 64538), ('R072', 'shadow', 'rep0 alignment walk/pts/missing', (64539, 64538, 1)), ('R073', 'shadow', 'rep0 pts == walk - missing flag', False), ('R074', 'shadow', 'rep1 max_ref = elem - 1', 14489), ('R075', 'shadow', 'rep1 distinct_refs = elem', 14490), ('R076', 'shadow', 'rep1 alignment walk/pts/missing', (14490, 14490, 0)), ('R077', 'shadow', 'rep1 pts == walk - missing flag', False), ('R078', 'shadow', 'rep2 max_ref = elem - 1', 14492), ('R079', 'shadow', 'rep2 distinct_refs = elem', 14493), ('R080', 'shadow', 'rep2 alignment walk/pts/missing', (14493, 14493, 0)), ('R081', 'shadow', 'rep2 pts == walk - missing flag', False), ('R082', 'shadow', 'triangles per rep', [129208, 28992, 28997]), ('R083', 'shadow', 'triangles total', 187197), ('R084', 'shadow', 'degenerate per rep', [1, 0, 0]), ('R085', 'shadow', 'manifold per rep', [False, True, True]), ('R086', 'shadow', 'closed per rep', [False, True, False]), ('R087', 'shadow', 'boundary edges per rep', [0, 0, 3]), ('R088', 'tail', 'mesh vertex / triangle counts', (0, 0)), ('R089', 'tail', 'l2 status / failed check', ('fail', 'empty-mesh')), ('R090', 'tail', 'full-export verdict', 'exported'), ('R091', 'tail', 'fallback census numeric fields all zero', True)]


def fmt(value):
    return value if isinstance(value, str) else repr(value)


def checked(value, expected):
    return value if value == expected else ("UNMET", value, expected)


def tokens(text):
    return dict(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)=([^\s,;]+)", text))


def as_bool(text):
    return text == "True"


def bracket_ints(text, key):
    match = re.search(re.escape(key) + r"=\[([^\]]*)\]", text)
    if match is None:
        raise ValueError(f"missing bracket list {key}")
    inner = match.group(1).strip()
    if not inner:
        return []
    return [int(part.strip()) for part in inner.split(",")]


def derive():
    raw = SOURCE.read_bytes()
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    by_key = {(row["stage"], row["metric"]): row for row in rows}

    def cell(stage, metric):
        return by_key[(stage, metric)]["value"]

    def detail(stage, metric):
        return by_key[(stage, metric)]["detail"]

    pool_detail = detail("pool-decoder", "pool_groups")
    pool_pairs = re.findall(r"@(\d+):count=(\d+)", pool_detail)
    pool_starts = [int(start) for start, _count in pool_pairs]
    pool_counts = [int(count) for _start, count in pool_pairs]
    walked = sum(pool_counts)
    pool_vertices_cell = int(cell("pool-decoder", "pool_vertices"))
    global_distinct = int(cell("mixedwrite-absorption", "distinct_pool_vertices"))
    flat_match = re.search(r"flat pool vertices (\d+)", detail(
        "mixedwrite-absorption", "distinct_pool_vertices"))
    flat_with_dups = int(flat_match.group(1))

    reps = []
    for name in ("rep0", "rep1", "rep2"):
        values = tokens(cell("mixedwrite-absorption", name))
        position = tokens(detail("mixedwrite-absorption", name))
        group_match = re.search(r"group@(\d+)", detail(
            "mixedwrite-absorption", name))
        reps.append({
            "elem": int(values["elem"]),
            "pts": int(values["pts"]),
            "distinct": int(values["distinct"]),
            "missing": int(values["missing"]),
            "law": values["law"],
            "group_start": int(group_match.group(1)),
            "node": int(position["node"]),
            "region_end": int(position["region_end"]),
            "writes": int(position["write_count"]),
        })

    token_node_rows = [row for row in rows
                       if row["stage"] == "mixedwrite-absorption"
                       and row["metric"].startswith("node@")]
    token_offsets = [int(row["metric"].split("@", 1)[1]) for row in token_node_rows]

    span = tokens(detail("locator", "stdcont_0_span"))
    body_lo = int(span["body_lo"])
    body_hi = int(span["body_hi"])
    body_bytes_cell = int(span["body_bytes"])

    territories = []
    for name in ("rep0", "rep1", "rep2"):
        match = re.search(r"territory=\[(\d+),\s*(\d+)[\]\)]",
                          detail("shadow-waiver", f"{name}_refs"))
        territories.append((int(match.group(1)), int(match.group(2))))
    territories_total = sum(end - start for start, end in territories)

    store_text = detail("store-export", "error_class")
    composite_text = detail("composite-decode", "error_class")

    def nm_pair(text):
        match = re.search(r"(\d+) of (\d+) pool vertices", text)
        return (int(match.group(1)), int(match.group(2)))

    store_nm = nm_pair(store_text)
    composite_nm = nm_pair(composite_text)
    reps_match = re.search(r"(\d+) law-decoded reps for (\d+) pool groups",
                           store_text)
    reps_pair = (int(reps_match.group(1)), int(reps_match.group(2)))
    walk_match = re.search(
        r"at element (\d+).*?(\d+) left of the declared (\d+)", store_text)
    walk_triple = tuple(int(part) for part in walk_match.groups())
    raw_match = re.search(
        r"payload\[start \+ 12\*(\d+)\].*?selects (\d+) of the (\d+) candidate",
        store_text)
    raw_triple = tuple(int(part) for part in raw_match.groups())

    missing_value = cell("mixedwrite-absorption", "rep0_missing_vertex")
    missing_detail = detail("mixedwrite-absorption", "rep0_missing_vertex")
    walk_indices = bracket_ints(missing_value, "pool_walk_indices")
    missing_tokens = tokens(missing_detail)
    tol_best = float(missing_tokens["tol_best_rel"])
    noise_match = re.search(r"NOISE_REL=([0-9.eE+-]+)", missing_detail)
    noise_rel = float(noise_match.group(1))
    occ_offsets = bracket_ints(missing_detail, "occ_offsets")
    record_offset = occ_offsets[0]
    offset_from_group = record_offset - pool_starts[0]

    shadow = []
    for name in ("rep0", "rep1", "rep2"):
        refs = tokens(cell("shadow-waiver", f"{name}_refs"))
        alignment = tokens(detail("shadow-waiver", f"{name}_alignment"))
        flag = tokens(cell("shadow-waiver", f"{name}_alignment"))[
            "pts_eq_pool_minus_missing"]
        triangulation = tokens(cell("shadow-waiver", f"{name}_triangulation"))
        shadow.append({
            "max_ref": int(refs["max_ref"]),
            "elem": int(refs["elem"]),
            "distinct_refs": int(refs["distinct_refs"]),
            "walk": int(alignment["walk"]),
            "pts": int(alignment["pts"]),
            "missing": int(alignment["missing"]),
            "flag": as_bool(flag),
            "triangles": int(triangulation["triangles"]),
            "degenerate": int(triangulation["degenerate"]),
            "manifold": as_bool(triangulation["manifold"]),
            "closed": as_bool(triangulation["closed"]),
            "boundary_edges": int(triangulation["boundary_edges"]),
        })

    fallback_values = tokens(cell("fallback", "surface_scan"))
    fallback_all_zero = all(int(value) == 0 for value in fallback_values.values())
    total_missing = sum(rep["missing"] for rep in reps)
    nodes = [rep["node"] for rep in reps]
    region_ends = [rep["region_end"] for rep in reps]

    observed = {}
    observed["R001"] = len(rows)
    observed["R002"] = len(by_key) == len(rows)
    observed["R003"] = len({row["stage"] for row in rows})
    observed["R004"] = hashlib.sha256(raw).hexdigest()
    observed["R005"] = cell("file", "sha256")
    observed["R006"] = int(cell("pool-decoder", "pool_groups"))
    observed["R007"] = len(pool_pairs)
    observed["R008"] = pool_counts
    observed["R009"] = walked
    observed["R010"] = checked(walked, pool_vertices_cell)
    observed["R011"] = all(a < b for a, b in zip(pool_starts, pool_starts[1:]))
    observed["R012"] = global_distinct
    observed["R013"] = checked(flat_with_dups, walked)
    observed["R014"] = walked - global_distinct

    for index, rep in enumerate(reps):
        base = 15 + index * 6
        observed[f"R{base:03d}"] = checked(rep["group_start"], pool_starts[index])
        observed[f"R{base + 1:03d}"] = checked(rep["distinct"], pool_counts[index])
        observed[f"R{base + 2:03d}"] = checked(
            rep["distinct"] - rep["elem"], rep["missing"])
        observed[f"R{base + 3:03d}"] = checked(rep["pts"], rep["elem"])
        observed[f"R{base + 4:03d}"] = rep["law"]
        observed[f"R{base + 5:03d}"] = (
            rep["region_end"] - rep["node"] - 4 * rep["writes"])

    observed["R033"] = [rep["missing"] for rep in reps]
    observed["R034"] = [rep["elem"] for rep in reps]
    observed["R035"] = total_missing
    observed["R036"] = sum(rep["distinct"] for rep in reps) - global_distinct
    observed["R037"] = all(a < b for a, b in zip(nodes, nodes[1:]))
    observed["R038"] = token_offsets
    observed["R039"] = int(cell("mixedwrite-absorption", "token_nodes"))
    observed["R040"] = sum(1 for row in token_node_rows
                             if row["value"] == "undecoded")

    observed["R041"] = checked(body_hi - body_lo, body_bytes_cell)
    observed["R042"] = body_bytes_cell
    observed["R043"] = checked([start for start, _end in territories], region_ends)
    expected_ends = [nodes[1], nodes[2], body_hi]
    observed["R044"] = checked([end for _start, end in territories], expected_ends)
    observed["R045"] = all(body_lo <= start < body_hi for start in pool_starts)
    observed["R046"] = territories_total
    lhs_span = (body_hi - region_ends[0]) - territories_total
    rhs_span = sum(rep["region_end"] - rep["node"] for rep in reps[1:])
    observed["R047"] = checked(lhs_span, rhs_span)

    observed["R048"] = store_nm
    observed["R049"] = composite_nm
    observed["R050"] = store_text == composite_text
    observed["R051"] = checked(store_nm, (total_missing, global_distinct))
    observed["R052"] = reps_pair
    observed["R053"] = (cell("store-export", "error_class"),
                         cell("composite-decode", "error_class"))
    observed["R054"] = cell("store-export", "verdict")
    observed["R055"] = walk_triple
    observed["R056"] = raw_triple
    observed["R057"] = checked(raw_triple[0], reps[0]["elem"])

    observed["R058"] = walk_indices
    observed["R059"] = all(index < pool_counts[0] for index in walk_indices)
    observed["R060"] = round(tol_best / noise_rel, 2)
    observed["R061"] = tol_best > noise_rel
    observed["R062"] = (int(missing_tokens["vrec_occurrences_in_body"]),
                         int(missing_tokens["vrec_occurrences_in_file"]))
    observed["R063"] = int(missing_tokens["in_decoded_reps"])
    observed["R064"] = bracket_ints(missing_detail, "in_other_pool_groups")
    observed["R065"] = all(body_lo <= offset < body_hi for offset in occ_offsets)
    observed["R066"] = offset_from_group
    observed["R067"] = offset_from_group % 15
    quotient = offset_from_group // 15
    observed["R068"] = checked(quotient, walk_indices[0] + 1)
    observed["R069"] = int(cell("pool-decoder", "vertex_records_in_body")) - walked

    for index, entry in enumerate(shadow):
        base = 70 + index * 4
        observed[f"R{base:03d}"] = checked(
            entry["max_ref"], entry["elem"] - 1)
        observed[f"R{base + 1:03d}"] = checked(
            entry["distinct_refs"], entry["elem"])
        observed[f"R{base + 2:03d}"] = (
            entry["walk"], entry["pts"], entry["missing"])
        observed[f"R{base + 3:03d}"] = entry["flag"]

    observed["R082"] = [entry["triangles"] for entry in shadow]
    observed["R083"] = sum(entry["triangles"] for entry in shadow)
    observed["R084"] = [entry["degenerate"] for entry in shadow]
    observed["R085"] = [entry["manifold"] for entry in shadow]
    observed["R086"] = [entry["closed"] for entry in shadow]
    observed["R087"] = [entry["boundary_edges"] for entry in shadow]

    observed["R088"] = (int(cell("mesh", "vertex_count")),
                         int(cell("mesh", "triangle_count")))
    observed["R089"] = (cell("mesh", "l2_status"),
                         cell("mesh", "l2_failed_check"))
    observed["R090"] = cell("full-export", "verdict")
    observed["R091"] = fallback_all_zero
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    observed = derive()
    matches = 0
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["check_id", "category", "description",
                         "dyn443_claimed", "observed", "result"])
        for check_id, category, description, claimed in META:
            value = observed[check_id]
            result = "MATCH" if fmt(value) == fmt(claimed) and type(value) is type(claimed) else "MISMATCH"
            if result == "MATCH":
                matches += 1
            writer.writerow([check_id, category, description,
                             fmt(claimed), fmt(value), result])
    print(f"{matches}/91 checks MATCH")
    return 0 if matches == 91 else 1


if __name__ == "__main__":
    raise SystemExit(main())
