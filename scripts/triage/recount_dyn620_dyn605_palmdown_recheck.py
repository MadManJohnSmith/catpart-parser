#!/usr/bin/env python3
"""dyn-620: independent recount of dyn-605's 91-check PalmDown verdict.

Every observed value is derived by parsing the committed dyn-168
downstream CSV from scratch. The dyn-605 script was not read, imported
or reused; the only dyn-605 input transcribed is its ``expected``
column (the dyn579_claimed chain), used solely as comparison target.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-620-dyn605-recount-checks.csv"
UNMET = "UNMET:"

# (check_id, category, description, expected) -- expected transcribed
# from dyn-605's expected column only; nothing observed is copied.
EXPECTED = [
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


def tokens(text: str) -> dict[str, str]:
    return dict(re.findall(r"(\w+)=([^\s]+)", text))


def bracket_ints(text: str, key: str) -> list[int]:
    match = re.search(rf"{re.escape(key)}=\[([0-9,\s]*)\]", text)
    if match is None:
        raise ValueError(f"missing bracket list for {key} in {text!r}")
    inner = match.group(1).strip()
    return [int(part) for part in inner.split(",")] if inner else []


def guarded(value: object, ok: bool, label: str) -> str:
    return str(value) if ok else f"{UNMET}{label}"


def derive() -> dict[str, str]:
    with SOURCE_CSV.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    index = {(row["stage"], row["metric"]): row for row in rows}

    def cell(stage: str, metric: str) -> str:
        return index[(stage, metric)]["value"]

    def detail(stage: str, metric: str) -> str:
        return index[(stage, metric)]["detail"]

    pool_detail = detail("pool-decoder", "pool_groups")
    pairs = re.findall(r"@(\d+):count=(\d+)", pool_detail)
    group_starts = [int(start) for start, _ in pairs]
    group_counts = [int(count) for _, count in pairs]
    walked = sum(group_counts)
    distinct_global = int(cell("mixedwrite-absorption", "distinct_pool_vertices"))
    flat_match = re.search(r"flat pool vertices (\d+)", detail("mixedwrite-absorption", "distinct_pool_vertices"))
    flat = int(flat_match.group(1)) if flat_match else -1

    span_tok = tokens(detail("locator", "stdcont_0_span"))
    body_lo = int(span_tok["body_lo"])
    body_hi = int(span_tok["body_hi"])
    body_bytes = int(span_tok["body_bytes"])

    reps = []
    for i in range(3):
        value_tok = tokens(cell("mixedwrite-absorption", f"rep{i}"))
        detail_text = detail("mixedwrite-absorption", f"rep{i}")
        group_match = re.search(r"group@(\d+)", detail_text)
        detail_tok = tokens(detail_text)
        reps.append(
            {
                "law": value_tok["law"],
                "elem": int(value_tok["elem"]),
                "pts": int(value_tok["pts"]),
                "distinct": int(value_tok["distinct"]),
                "missing": int(value_tok["missing"]),
                "group": int(group_match.group(1)) if group_match else -1,
                "node": int(detail_tok["node"]),
                "region_end": int(detail_tok["region_end"]),
                "write_count": int(detail_tok["write_count"]),
            }
        )

    token_nodes = sorted(
        int(metric.split("@", 1)[1])
        for (stage, metric) in index
        if stage == "mixedwrite-absorption" and metric.startswith("node@")
    )
    token_undecoded = sum(
        1
        for (stage, metric), row in index.items()
        if stage == "mixedwrite-absorption" and metric.startswith("node@") and row["value"] == "undecoded"
    )

    territories = []
    shadows = []
    for i in range(3):
        align_value = tokens(cell("shadow-waiver", f"rep{i}_alignment"))
        align_detail = tokens(detail("shadow-waiver", f"rep{i}_alignment"))
        refs_value = tokens(cell("shadow-waiver", f"rep{i}_refs"))
        terr_match = re.search(r"territory=\[(\d+),\s*(\d+)\)", detail("shadow-waiver", f"rep{i}_refs"))
        tri_value = tokens(cell("shadow-waiver", f"rep{i}_triangulation"))
        territory = (int(terr_match.group(1)), int(terr_match.group(2)))
        territories.append(territory)
        shadows.append(
            {
                "flag": align_value["pts_eq_pool_minus_missing"],
                "walk": int(align_detail["walk"]),
                "align_pts": int(align_detail["pts"]),
                "align_missing": int(align_detail["missing"]),
                "max_ref": int(refs_value["max_ref"]),
                "refs_elem": int(refs_value["elem"]),
                "distinct_refs": int(refs_value["distinct_refs"]),
                "triangles": int(tri_value["triangles"]),
                "degenerate": int(tri_value["degenerate"]),
                "manifold": tri_value["manifold"] == "True",
                "closed": tri_value["closed"] == "True",
                "boundary_edges": int(tri_value["boundary_edges"]),
            }
        )

    store_text = detail("store-export", "error_class")
    comp_text = detail("composite-decode", "error_class")

    def nofm(text: str) -> tuple[int, int]:
        match = re.search(r"(\d+) of (\d+) pool vertices", text)
        return (int(match.group(1)), int(match.group(2))) if match else (-1, -1)

    def reps_groups(text: str) -> tuple[int, int]:
        match = re.search(r"\((\d+) law-decoded reps for (\d+) pool groups", text)
        return (int(match.group(1)), int(match.group(2))) if match else (-1, -1)

    def walk_fail(text: str) -> tuple[int, int, int]:
        match = re.search(r"at element (\d+).*?(\d+) left of the declared (\d+)", text)
        return tuple(int(match.group(j)) for j in (1, 2, 3)) if match else (-1, -1, -1)

    def raw_array(text: str) -> tuple[int, int, int]:
        match = re.search(r"payload\[start \+ 12\*(\d+)\].*?selects (\d+) of the (\d+) candidate", text)
        return tuple(int(match.group(j)) for j in (1, 2, 3)) if match else (-1, -1, -1)

    store_nofm = nofm(store_text)
    multiplier = raw_array(store_text)[0]

    vertex_text = detail("mixedwrite-absorption", "rep0_missing_vertex")
    vertex_tok = tokens(vertex_text)
    walk_indices = bracket_ints(cell("mixedwrite-absorption", "rep0_missing_vertex"), "pool_walk_indices")
    occ_offsets = bracket_ints(vertex_text, "occ_offsets")
    other_groups = bracket_ints(vertex_text, "in_other_pool_groups")
    tol_rel = float(vertex_tok["tol_best_rel"])
    noise_match = re.search(r"NOISE_REL=([0-9.eE+-]+)", vertex_text)
    noise_rel = float(noise_match.group(1)) if noise_match else -1.0
    offset0 = occ_offsets[0] if occ_offsets else -1
    delta0 = offset0 - group_starts[0] if group_starts else -1

    terr_starts = [start for start, _ in territories]
    terr_ends = [end for _, end in territories]
    terr_total = sum(end - start for start, end in territories)
    expected_ends = [reps[1]["node"], reps[2]["node"], body_hi]
    lhs47 = (body_hi - reps[0]["region_end"]) - terr_total
    rhs47 = (reps[1]["region_end"] - reps[1]["node"]) + (reps[2]["region_end"] - reps[2]["node"])
    fallback_tok = tokens(cell("fallback", "surface_scan"))
    triangles = [shadow["triangles"] for shadow in shadows]

    out: dict[str, str] = {}
    out["R001"] = str(len(rows))
    out["R002"] = str(len(rows) == len(index))
    out["R003"] = str(len({row["stage"] for row in rows}))
    out["R004"] = hashlib.sha256(SOURCE_CSV.read_bytes()).hexdigest()
    out["R005"] = cell("file", "sha256")
    out["R006"] = cell("pool-decoder", "pool_groups")
    out["R007"] = str(len(group_counts))
    out["R008"] = str(group_counts)
    out["R009"] = str(walked)
    out["R010"] = guarded(walked, walked == int(cell("pool-decoder", "pool_vertices")), "R010")
    out["R011"] = str(group_starts == sorted(group_starts) and len(set(group_starts)) == len(group_starts))
    out["R012"] = str(distinct_global)
    out["R013"] = guarded(flat, flat == walked, "R013")
    out["R014"] = str(walked - distinct_global)
    for i in range(3):
        base = 15 + i * 6
        rep = reps[i]
        out[f"R{base:03d}"] = guarded(rep["group"], rep["group"] == group_starts[i], f"R{base:03d}")
        out[f"R{base + 1:03d}"] = guarded(rep["distinct"], rep["distinct"] == group_counts[i], f"R{base + 1:03d}")
        out[f"R{base + 2:03d}"] = guarded(
            rep["distinct"] - rep["elem"], rep["distinct"] - rep["elem"] == rep["missing"], f"R{base + 2:03d}"
        )
        out[f"R{base + 3:03d}"] = guarded(rep["pts"], rep["pts"] == rep["elem"], f"R{base + 3:03d}")
        out[f"R{base + 4:03d}"] = rep["law"]
        out[f"R{base + 5:03d}"] = str(rep["region_end"] - rep["node"] - 4 * rep["write_count"])
    out["R033"] = str([rep["missing"] for rep in reps])
    out["R034"] = str([rep["elem"] for rep in reps])
    out["R035"] = str(sum(rep["missing"] for rep in reps))
    out["R036"] = str(sum(rep["distinct"] for rep in reps) - distinct_global)
    nodes = [rep["node"] for rep in reps]
    out["R037"] = str(nodes == sorted(nodes) and len(set(nodes)) == len(nodes))
    out["R038"] = str(token_nodes)
    out["R039"] = cell("mixedwrite-absorption", "token_nodes")
    out["R040"] = guarded(token_undecoded, token_undecoded == len(token_nodes), "R040")
    out["R041"] = guarded(body_bytes, body_bytes == body_hi - body_lo, "R041")
    out["R042"] = str(body_bytes)
    out["R043"] = guarded(terr_starts, terr_starts == [rep["region_end"] for rep in reps], "R043")
    out["R044"] = guarded(terr_ends, terr_ends == expected_ends, "R044")
    out["R045"] = str(all(body_lo <= start < body_hi for start in group_starts))
    out["R046"] = str(terr_total)
    out["R047"] = guarded(lhs47, lhs47 == rhs47, "R047")
    out["R048"] = str(store_nofm)
    out["R049"] = str(nofm(comp_text))
    out["R050"] = str(store_text == comp_text)
    out["R051"] = guarded(
        store_nofm,
        store_nofm == (sum(rep["missing"] for rep in reps), distinct_global),
        "R051",
    )
    out["R052"] = str(reps_groups(store_text))
    out["R053"] = str((cell("store-export", "error_class"), cell("composite-decode", "error_class")))
    out["R054"] = cell("store-export", "verdict")
    out["R055"] = str(walk_fail(store_text))
    out["R056"] = str(raw_array(store_text))
    out["R057"] = guarded(multiplier, multiplier == reps[0]["elem"], "R057")
    out["R058"] = str(walk_indices)
    out["R059"] = str(bool(walk_indices) and walk_indices[0] < group_counts[0])
    out["R060"] = str(round(tol_rel / noise_rel, 2)) if noise_rel > 0 else f"{UNMET}R060"
    out["R061"] = str(tol_rel > noise_rel)
    out["R062"] = str((int(vertex_tok["vrec_occurrences_in_body"]), int(vertex_tok["vrec_occurrences_in_file"])))
    out["R063"] = vertex_tok["in_decoded_reps"]
    out["R064"] = str(other_groups)
    out["R065"] = str(body_lo <= offset0 < body_hi)
    out["R066"] = str(delta0)
    out["R067"] = str(delta0 % 15)
    quotient = delta0 // 15
    out["R068"] = guarded(quotient, bool(walk_indices) and quotient == walk_indices[0] + 1, "R068")
    out["R069"] = str(int(cell("pool-decoder", "vertex_records_in_body")) - walked)
    for i in range(3):
        base = 70 + i * 4
        shadow = shadows[i]
        out[f"R{base:03d}"] = guarded(shadow["max_ref"], shadow["max_ref"] == shadow["refs_elem"] - 1, f"R{base:03d}")
        out[f"R{base + 1:03d}"] = guarded(
            shadow["distinct_refs"], shadow["distinct_refs"] == shadow["refs_elem"], f"R{base + 1:03d}"
        )
        out[f"R{base + 2:03d}"] = str((shadow["walk"], shadow["align_pts"], shadow["align_missing"]))
        out[f"R{base + 3:03d}"] = shadow["flag"]
    out["R082"] = str(triangles)
    out["R083"] = str(sum(triangles))
    out["R084"] = str([shadow["degenerate"] for shadow in shadows])
    out["R085"] = str([shadow["manifold"] for shadow in shadows])
    out["R086"] = str([shadow["closed"] for shadow in shadows])
    out["R087"] = str([shadow["boundary_edges"] for shadow in shadows])
    out["R088"] = str((int(cell("mesh", "vertex_count")), int(cell("mesh", "triangle_count"))))
    out["R089"] = str((cell("mesh", "l2_status"), cell("mesh", "l2_failed_check")))
    out["R090"] = cell("full-export", "verdict")
    out["R091"] = str(all(value == "0" for value in fallback_tok.values()))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="dyn-620 recount of dyn-605 (91 checks)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    observed = derive()
    matched = 0
    rows = []
    for check_id, category, description, expected in EXPECTED:
        value = observed.get(check_id, f"{UNMET}{check_id}")
        result = "MATCH" if value == expected else "MISMATCH"
        matched += result == "MATCH"
        rows.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "expected": expected,
                "observed": value,
                "result": result,
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["check_id", "category", "description", "expected", "observed", "result"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"{matched}/{len(EXPECTED)} checks MATCH")
    return 0 if matched == len(EXPECTED) else 1


if __name__ == "__main__":
    sys.exit(main())
