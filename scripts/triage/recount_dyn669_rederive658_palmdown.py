"""dyn-669: independent recount of dyn-658's PalmDown verdict.

Every observed value is re-derived from the committed dyn-168 CSV with a
parser written from scratch for this ticket. The only dyn-658 input is the
transcribed ``expected`` column (plus check ids/categories/descriptions as
the comparison scaffold); no observed value and no dyn-658 code is reused.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-669-dyn658-recount-checks.csv"

# Transcribed from dyn-658's checks CSV: (check_id, category, description, expected).
TEMPLATE: list[tuple[str, str, str, str]] = [
    ("R001", "source", "data rows", "42"),
    ("R002", "source", "keys unique (rows == keys)", "True"),
    ("R003", "source", "stages present", "11"),
    ("R004", "source", "source CSV sha256", "3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183"),
    ("R005", "source", "corpus file sha256 cell", "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0"),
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
    ("R043", "span", "territory starts equal rep region_end", "[213911908, 230209445, 234100969]"),
    ("R044", "span", "territory ends (rep0, rep1 at next node; rep2 at body_hi)", "[230035517, 233927005, 237822102]"),
    ("R045", "span", "pool starts inside body", "True"),
    ("R046", "span", "territories total", "23562302"),
    ("R047", "span", "(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes", "347892"),
    ("R048", "raise", "store-export N of M", "(1, 93518)"),
    ("R049", "raise", "composite-decode N of M", "(1, 93518)"),
    ("R050", "raise", "store/composite raise texts identical", "True"),
    ("R051", "raise", "N of M agree with global distinct and missing", "(1, 93518)"),
    ("R052", "raise", "reps decoded / pool groups in text", "(3, 3)"),
    ("R053", "raise", "error_class values", "('undecoded-variant', 'undecoded-variant')"),
    ("R054", "raise", "store-export verdict", "raised"),
    ("R055", "raise", "table walk fails at element/words-left/declared", "(109, 4, 194)"),
    ("R056", "raise", "raw-array law multiplier / selected / candidates", "(64538, 0, 9)"),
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
]

KV_RE = re.compile(r"([A-Za-z_][A-Za-z_0-9]*)=([^\s]+)")


def kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, raw in KV_RE.findall(text):
        out[key] = raw.rstrip("),;")
    return out


def as_int(text: str) -> int:
    return int(text)


def as_bool(text: str) -> bool:
    if text == "True":
        return True
    if text == "False":
        return False
    raise ValueError(f"not a bool token: {text!r}")


def bracket_ints(text: str, key: str) -> list[int]:
    match = re.search(rf"{re.escape(key)}=\[([^\]]*)\]", text)
    if match is None:
        raise ValueError(f"no bracket list for {key} in {text!r}")
    inner = match.group(1).strip()
    if not inner:
        return []
    return [int(part.strip()) for part in inner.split(",")]


def guarded(value: object, holds: bool) -> object:
    return value if holds else f"UNMET:{value!r}"


def derive(rows: list[dict[str, str]], source_bytes: bytes) -> dict[str, object]:
    index = {(row["stage"], row["metric"]): row for row in rows}

    def get(stage: str, metric: str) -> dict[str, str]:
        return index[(stage, metric)]

    span = kv(get("locator", "stdcont_0_span")["detail"])
    body_lo = as_int(span["body_lo"])
    body_hi = as_int(span["body_hi"])
    body_bytes_cell = as_int(span["body_bytes"])

    groups_text = get("pool-decoder", "pool_groups")["detail"]
    group_pairs = [(int(s), int(c)) for s, c in re.findall(r"@(\d+):count=(\d+)", groups_text)]
    group_starts = [s for s, _ in group_pairs]
    group_counts = [c for _, c in group_pairs]
    walked = sum(group_counts)
    pool_vertices_cell = as_int(get("pool-decoder", "pool_vertices")["value"])

    distinct_row = get("mixedwrite-absorption", "distinct_pool_vertices")
    global_distinct = as_int(distinct_row["value"])
    flat_match = re.search(r"flat pool vertices (\d+)", distinct_row["detail"])
    if flat_match is None:
        raise ValueError("flat pool vertices token missing")
    flat_with_dups = int(flat_match.group(1))

    reps: list[dict[str, object]] = []
    for rep in ("rep0", "rep1", "rep2"):
        row = get("mixedwrite-absorption", rep)
        vals = kv(row["value"])
        det = kv(row["detail"])
        gmatch = re.search(r"group@(\d+)", row["detail"])
        if gmatch is None:
            raise ValueError(f"group start missing for {rep}")
        reps.append(
            {
                "law": vals["law"],
                "elem": as_int(vals["elem"]),
                "pts": as_int(vals["pts"]),
                "distinct": as_int(vals["distinct"]),
                "missing": as_int(vals["missing"]),
                "group_start": int(gmatch.group(1)),
                "node": as_int(det["node"]),
                "region_end": as_int(det["region_end"]),
                "write_count": as_int(det["write_count"]),
            }
        )

    token_node_rows = [
        row
        for row in rows
        if row["stage"] == "mixedwrite-absorption" and row["metric"].startswith("node@")
    ]
    token_offsets = [int(row["metric"].split("@", 1)[1]) for row in token_node_rows]

    territories: list[tuple[int, int]] = []
    shadow_refs: list[dict[str, object]] = []
    shadow_align: list[dict[str, object]] = []
    shadow_tri: list[dict[str, object]] = []
    for rep in ("rep0", "rep1", "rep2"):
        refs = get("shadow-waiver", f"{rep}_refs")
        rvals = kv(refs["value"])
        tmatch = re.search(r"territory=\[(\d+),\s*(\d+)\)", refs["detail"])
        if tmatch is None:
            raise ValueError(f"territory missing for {rep}")
        territories.append((int(tmatch.group(1)), int(tmatch.group(2))))
        shadow_refs.append(
            {
                "max_ref": as_int(rvals["max_ref"]),
                "elem": as_int(rvals["elem"]),
                "distinct_refs": as_int(rvals["distinct_refs"]),
            }
        )
        align = get("shadow-waiver", f"{rep}_alignment")
        avals = kv(align["value"])
        adet = kv(align["detail"])
        shadow_align.append(
            {
                "flag": as_bool(avals["pts_eq_pool_minus_missing"]),
                "walk": as_int(adet["walk"]),
                "pts": as_int(adet["pts"]),
                "missing": as_int(adet["missing"]),
            }
        )
        tri = kv(get("shadow-waiver", f"{rep}_triangulation")["value"])
        shadow_tri.append(
            {
                "triangles": as_int(tri["triangles"]),
                "degenerate": as_int(tri["degenerate"]),
                "manifold": as_bool(tri["manifold"]),
                "closed": as_bool(tri["closed"]),
                "boundary_edges": as_int(tri["boundary_edges"]),
            }
        )

    store_detail = get("store-export", "error_class")["detail"]
    composite_detail = get("composite-decode", "error_class")["detail"]

    def nom_pair(text: str) -> tuple[int, int]:
        match = re.search(r"(\d+) of (\d+) pool vertices", text)
        if match is None:
            raise ValueError("N of M pattern missing")
        return (int(match.group(1)), int(match.group(2)))

    store_nom = nom_pair(store_detail)
    composite_nom = nom_pair(composite_detail)
    reps_match = re.search(r"\((\d+) law-decoded reps for (\d+) pool groups", store_detail)
    if reps_match is None:
        raise ValueError("reps/groups pattern missing")
    reps_pair = (int(reps_match.group(1)), int(reps_match.group(2)))
    walk_match = re.search(r"at element (\d+).*?(\d+) left of the declared (\d+)", store_detail)
    if walk_match is None:
        raise ValueError("table-walk pattern missing")
    walk_triple = (int(walk_match.group(1)), int(walk_match.group(2)), int(walk_match.group(3)))
    raw_match = re.search(
        r"payload\[start \+ 12\*(\d+)\].*?selects (\d+) of the (\d+) candidate", store_detail
    )
    if raw_match is None:
        raise ValueError("raw-array pattern missing")
    raw_triple = (int(raw_match.group(1)), int(raw_match.group(2)), int(raw_match.group(3)))

    missing_vertex = get("mixedwrite-absorption", "rep0_missing_vertex")
    walk_indices = bracket_ints(missing_vertex["value"], "pool_walk_indices")
    vdetail = kv(missing_vertex["detail"])
    tol_best = float(vdetail["tol_best_rel"])
    noise_match = re.search(r"NOISE_REL=([0-9][0-9.eE+-]*)\)", missing_vertex["detail"])
    if noise_match is None:
        raise ValueError("NOISE_REL token missing")
    noise_rel = float(noise_match.group(1))
    occ_offsets = bracket_ints(missing_vertex["detail"], "occ_offsets")
    record_offset = occ_offsets[0]
    offset_delta = record_offset - group_starts[0]

    territories_total = sum(end - start for start, end in territories)
    terr_starts = [s for s, _ in territories]
    terr_ends = [e for _, e in territories]
    region_ends = [int(r["region_end"]) for r in reps]  # type: ignore[arg-type]
    nodes = [int(r["node"]) for r in reps]  # type: ignore[arg-type]
    missing_list = [int(r["missing"]) for r in reps]  # type: ignore[arg-type]
    total_missing = sum(missing_list)
    lhs47 = (body_hi - region_ends[0]) - territories_total
    rhs47 = (region_ends[1] - nodes[1]) + (region_ends[2] - nodes[2])

    out: dict[str, object] = {}
    out["R001"] = len(rows)
    out["R002"] = len(rows) == len(index)
    out["R003"] = len({row["stage"] for row in rows})
    out["R004"] = hashlib.sha256(source_bytes).hexdigest()
    out["R005"] = get("file", "sha256")["value"]
    out["R006"] = as_int(get("pool-decoder", "pool_groups")["value"])
    out["R007"] = len(group_pairs)
    out["R008"] = group_counts
    out["R009"] = walked
    out["R010"] = guarded(walked, walked == pool_vertices_cell)
    out["R011"] = all(a < b for a, b in zip(group_starts, group_starts[1:], strict=False))
    out["R012"] = global_distinct
    out["R013"] = guarded(flat_with_dups, flat_with_dups == walked)
    out["R014"] = walked - global_distinct

    base = 15
    for i, rep_info in enumerate(reps):
        stem = f"R{base + 6 * i:03d}"
        out[stem] = guarded(rep_info["group_start"], rep_info["group_start"] == group_starts[i])
        out[f"R{base + 6 * i + 1:03d}"] = guarded(
            rep_info["distinct"], rep_info["distinct"] == group_counts[i]
        )
        diff = int(rep_info["distinct"]) - int(rep_info["elem"])  # type: ignore[arg-type]
        out[f"R{base + 6 * i + 2:03d}"] = guarded(diff, diff == rep_info["missing"])
        out[f"R{base + 6 * i + 3:03d}"] = guarded(
            rep_info["pts"], rep_info["pts"] == rep_info["elem"]
        )
        out[f"R{base + 6 * i + 4:03d}"] = rep_info["law"]
        out[f"R{base + 6 * i + 5:03d}"] = (
            int(rep_info["region_end"]) - int(rep_info["node"]) - 4 * int(rep_info["write_count"])  # type: ignore[arg-type]
        )

    out["R033"] = missing_list
    out["R034"] = [int(r["elem"]) for r in reps]  # type: ignore[arg-type]
    out["R035"] = total_missing
    out["R036"] = sum(int(r["distinct"]) for r in reps) - global_distinct  # type: ignore[arg-type]
    out["R037"] = all(a < b for a, b in zip(nodes, nodes[1:], strict=False))
    out["R038"] = token_offsets
    out["R039"] = as_int(get("mixedwrite-absorption", "token_nodes")["value"])
    out["R040"] = sum(1 for row in token_node_rows if row["value"] == "undecoded")
    out["R041"] = guarded(body_hi - body_lo, body_hi - body_lo == body_bytes_cell)
    out["R042"] = body_bytes_cell
    out["R043"] = guarded(terr_starts, terr_starts == region_ends)
    out["R044"] = guarded(
        terr_ends, terr_ends[0] == nodes[1] and terr_ends[1] == nodes[2] and terr_ends[2] == body_hi
    )
    out["R045"] = all(body_lo <= s < body_hi for s in group_starts)
    out["R046"] = territories_total
    out["R047"] = guarded(lhs47, lhs47 == rhs47)
    out["R048"] = store_nom
    out["R049"] = composite_nom
    out["R050"] = store_detail == composite_detail
    out["R051"] = guarded(store_nom, store_nom == (total_missing, global_distinct))
    out["R052"] = reps_pair
    out["R053"] = (
        get("store-export", "error_class")["value"],
        get("composite-decode", "error_class")["value"],
    )
    out["R054"] = get("store-export", "verdict")["value"]
    out["R055"] = walk_triple
    out["R056"] = raw_triple
    out["R057"] = guarded(raw_triple[0], raw_triple[0] == reps[0]["elem"])
    out["R058"] = walk_indices
    out["R059"] = all(idx < group_counts[0] for idx in walk_indices)
    out["R060"] = round(tol_best / noise_rel, 2)
    out["R061"] = tol_best > noise_rel
    out["R062"] = (
        as_int(vdetail["vrec_occurrences_in_body"]),
        as_int(vdetail["vrec_occurrences_in_file"]),
    )
    out["R063"] = as_int(vdetail["in_decoded_reps"])
    out["R064"] = bracket_ints(missing_vertex["detail"], "in_other_pool_groups")
    out["R065"] = body_lo <= record_offset < body_hi
    out["R066"] = offset_delta
    out["R067"] = offset_delta % 15
    quotient = offset_delta // 15
    out["R068"] = guarded(quotient, quotient == (walk_indices[0] + 1 if walk_indices else -1))
    out["R069"] = as_int(get("pool-decoder", "vertex_records_in_body")["value"]) - walked

    for i in range(3):
        stem = 70 + 4 * i
        refs = shadow_refs[i]
        align = shadow_align[i]
        out[f"R{stem:03d}"] = guarded(
            refs["max_ref"], refs["max_ref"] == int(refs["elem"]) - 1  # type: ignore[arg-type]
        )
        out[f"R{stem + 1:03d}"] = guarded(refs["distinct_refs"], refs["distinct_refs"] == refs["elem"])
        out[f"R{stem + 2:03d}"] = (align["walk"], align["pts"], align["missing"])
        out[f"R{stem + 3:03d}"] = align["flag"]

    out["R082"] = [t["triangles"] for t in shadow_tri]
    out["R083"] = sum(int(t["triangles"]) for t in shadow_tri)  # type: ignore[arg-type]
    out["R084"] = [t["degenerate"] for t in shadow_tri]
    out["R085"] = [t["manifold"] for t in shadow_tri]
    out["R086"] = [t["closed"] for t in shadow_tri]
    out["R087"] = [t["boundary_edges"] for t in shadow_tri]
    out["R088"] = (
        as_int(get("mesh", "vertex_count")["value"]),
        as_int(get("mesh", "triangle_count")["value"]),
    )
    out["R089"] = (get("mesh", "l2_status")["value"], get("mesh", "l2_failed_check")["value"])
    out["R090"] = get("full-export", "verdict")["value"]
    fallback_vals = kv(get("fallback", "surface_scan")["value"])
    out["R091"] = all(as_int(v) == 0 for v in fallback_vals.values())
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    source_bytes = args.source.read_bytes()
    with args.source.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    observed = derive(rows, source_bytes)

    out_rows: list[dict[str, str]] = []
    matched = 0
    for check_id, category, description, expected in TEMPLATE:
        obs = str(observed[check_id])
        result = "MATCH" if obs == expected else "MISMATCH"
        if result == "MATCH":
            matched += 1
        else:
            print(f"{check_id}: expected={expected} observed={obs}", file=sys.stderr)
        out_rows.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "expected": expected,
                "observed": obs,
                "result": result,
            }
        )

    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
        )
        writer.writeheader()
        writer.writerows(out_rows)

    print(f"{matched}/91 checks MATCH")
    return 0 if matched == 91 else 1


if __name__ == "__main__":
    raise SystemExit(main())
