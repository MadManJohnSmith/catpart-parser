"""dyn-658: independent recount of dyn-638's 91 PalmDown checks.

Parses the committed dyn-168 downstream CSV from scratch (stdlib only)
and derives every observed value from that file. The dyn-638 recount
script was not read, imported or reused. The only dyn-638 input
transcribed here is the expected column of its checks CSV (plus the
check ids, categories and descriptions), used solely as the target of
the final comparison.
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
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-658-dyn638-recount-checks.csv"

EXPECTED = [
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
]

UNMET = "UNMET:"


def kv(text: str) -> dict[str, str]:
    """Collect key=value tokens from a value/detail field."""
    found: dict[str, str] = {}
    for key, val in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)=([^\s;,)\]]+)", text):
        found[key] = val
    return found


def bracket_list(text: str, key: str) -> list[str]:
    match = re.search(rf"{re.escape(key)}=\[([^\]]*)\]", text)
    if match is None:
        raise KeyError(key)
    inner = match.group(1).strip()
    return [part.strip() for part in inner.split(",")] if inner else []


def as_bool(token: str) -> bool:
    return token == "True"


def derive() -> dict[str, str]:
    raw = SOURCE.read_bytes()
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    index = {(row["stage"], row["metric"]): row for row in rows}

    def value(stage: str, metric: str) -> str:
        return index[(stage, metric)]["value"]

    def detail(stage: str, metric: str) -> str:
        return index[(stage, metric)]["detail"]

    def tokens(stage: str, metric: str, field: str = "value") -> dict[str, str]:
        return kv(index[(stage, metric)][field])

    out: dict[str, str] = {}

    # source
    out["R001"] = str(len(rows))
    out["R002"] = str(len(rows) == len(index))
    out["R003"] = str(len({row["stage"] for row in rows}))
    out["R004"] = hashlib.sha256(raw).hexdigest()
    out["R005"] = value("file", "sha256")

    # pool groups from the pool_groups detail cell: @start:count=n;...
    groups = [
        (int(start), int(count))
        for start, count in re.findall(
            r"@(\d+):count=(\d+)", detail("pool-decoder", "pool_groups")
        )
    ]
    starts = [start for start, _ in groups]
    counts = [count for _, count in groups]
    walked = sum(counts)
    global_distinct = int(value("mixedwrite-absorption", "distinct_pool_vertices"))
    out["R006"] = value("pool-decoder", "pool_groups")
    out["R007"] = str(len(groups))
    out["R008"] = str(counts)
    out["R009"] = str(walked)
    out["R010"] = (
        str(walked)
        if walked == int(value("pool-decoder", "pool_vertices"))
        else UNMET + "pool_vertices"
    )
    out["R011"] = str(all(a < b for a, b in zip(starts, starts[1:])))
    out["R012"] = str(global_distinct)
    flat_match = re.search(
        r"flat pool vertices (\d+)",
        detail("mixedwrite-absorption", "distinct_pool_vertices"),
    )
    flat = int(flat_match.group(1)) if flat_match else -1
    out["R013"] = str(walked) if flat == walked else UNMET + "flat"
    out["R014"] = str(walked - global_distinct)

    # per-rep rows (mixedwrite-absorption)
    reps = []
    for i in range(3):
        vals = tokens("mixedwrite-absorption", f"rep{i}")
        det = tokens("mixedwrite-absorption", f"rep{i}", "detail")
        group_match = re.search(
            r"group@(\d+)", detail("mixedwrite-absorption", f"rep{i}")
        )
        reps.append(
            {
                "law": vals["law"],
                "elem": int(vals["elem"]),
                "pts": int(vals["pts"]),
                "distinct": int(vals["distinct"]),
                "missing": int(vals["missing"]),
                "group": int(group_match.group(1)),
                "node": int(det["node"]),
                "region_end": int(det["region_end"]),
                "write_count": int(det["write_count"]),
            }
        )

    slots = ["R015", "R021", "R027"]
    for i, slot in enumerate(slots):
        base = 15 + 6 * i
        rep = reps[i]
        out[f"R{base:03d}"] = (
            str(rep["group"]) if rep["group"] == starts[i] else UNMET + "group"
        )
        out[f"R{base + 1:03d}"] = (
            str(rep["distinct"]) if rep["distinct"] == counts[i] else UNMET + "distinct"
        )
        diff = rep["distinct"] - rep["elem"]
        out[f"R{base + 2:03d}"] = (
            str(diff) if diff == rep["missing"] else UNMET + "missing"
        )
        out[f"R{base + 3:03d}"] = (
            str(rep["pts"]) if rep["pts"] == rep["elem"] else UNMET + "pts"
        )
        out[f"R{base + 4:03d}"] = rep["law"]
        out[f"R{base + 5:03d}"] = str(
            rep["region_end"] - rep["node"] - 4 * rep["write_count"]
        )

    out["R033"] = str([rep["missing"] for rep in reps])
    out["R034"] = str([rep["elem"] for rep in reps])
    out["R035"] = str(sum(rep["missing"] for rep in reps))
    out["R036"] = str(sum(rep["distinct"] for rep in reps) - global_distinct)
    nodes = [rep["node"] for rep in reps]
    out["R037"] = str(all(a < b for a, b in zip(nodes, nodes[1:])))
    token_offsets = [
        int(metric.split("@", 1)[1])
        for (stage, metric) in index
        if stage == "mixedwrite-absorption" and metric.startswith("node@")
    ]
    out["R038"] = str(token_offsets)
    out["R039"] = value("mixedwrite-absorption", "token_nodes")
    out["R040"] = str(
        sum(
            1
            for (stage, metric), row in index.items()
            if stage == "mixedwrite-absorption"
            and metric.startswith("node@")
            and row["value"] == "undecoded"
        )
    )

    # spans
    span = tokens("locator", "stdcont_0_span", "detail")
    body_lo = int(span["body_lo"])
    body_hi = int(span["body_hi"])
    body_bytes_cell = int(span["body_bytes"])
    calc_body = body_hi - body_lo
    out["R041"] = (
        str(calc_body) if calc_body == body_bytes_cell else UNMET + "body_bytes"
    )
    out["R042"] = str(body_bytes_cell)
    territories = []
    for i in range(3):
        terr_match = re.search(
            r"territory=\[(\d+),\s*(\d+)\)", detail("shadow-waiver", f"rep{i}_refs")
        )
        territories.append((int(terr_match.group(1)), int(terr_match.group(2))))
    terr_starts = [a for a, _ in territories]
    terr_ends = [b for _, b in territories]
    region_ends = [rep["region_end"] for rep in reps]
    out["R043"] = (
        str(terr_starts) if terr_starts == region_ends else UNMET + "territory_starts"
    )
    expected_ends = [nodes[1], nodes[2], body_hi]
    out["R044"] = (
        str(terr_ends) if terr_ends == expected_ends else UNMET + "territory_ends"
    )
    out["R045"] = str(all(body_lo <= start < body_hi for start in starts))
    terr_total = sum(b - a for a, b in territories)
    out["R046"] = str(terr_total)
    lhs = (body_hi - reps[0]["region_end"]) - terr_total
    rhs = sum(rep["region_end"] - rep["node"] for rep in reps[1:])
    out["R047"] = str(lhs) if lhs == rhs else UNMET + "span_residual"

    # raise texts
    store_text = detail("store-export", "error_class")
    comp_text = detail("composite-decode", "error_class")

    def n_of_m(text: str) -> tuple[int, int] | None:
        match = re.search(r"(\d+) of (\d+) pool vertices", text)
        return (int(match.group(1)), int(match.group(2))) if match else None

    store_nm = n_of_m(store_text)
    comp_nm = n_of_m(comp_text)
    total_missing = sum(rep["missing"] for rep in reps)
    out["R048"] = str(store_nm)
    out["R049"] = str(comp_nm)
    out["R050"] = str(store_text == comp_text)
    out["R051"] = (
        str(store_nm)
        if store_nm == (total_missing, global_distinct)
        else UNMET + "n_of_m"
    )
    reps_match = re.search(r"(\d+) law-decoded reps for (\d+) pool groups", store_text)
    out["R052"] = (
        str((int(reps_match.group(1)), int(reps_match.group(2))))
        if reps_match
        else UNMET + "reps_groups"
    )
    out["R053"] = str(
        (value("store-export", "error_class"), value("composite-decode", "error_class"))
    )
    out["R054"] = value("store-export", "verdict")
    walk_match = re.search(
        r"at element (\d+) \(shape 0 needs 3 f32 words, (\d+) left of the declared (\d+)\)",
        store_text,
    )
    out["R055"] = (
        str(tuple(int(walk_match.group(k)) for k in (1, 2, 3)))
        if walk_match
        else UNMET + "walk"
    )
    raw_match = re.search(
        r"payload\[start \+ 12\*(\d+)\].*?selects (\d+) of the (\d+) candidate",
        store_text,
    )
    raw_tuple = tuple(int(raw_match.group(k)) for k in (1, 2, 3)) if raw_match else None
    out["R056"] = str(raw_tuple)
    out["R057"] = (
        str(raw_tuple[0])
        if raw_tuple and raw_tuple[0] == reps[0]["elem"]
        else UNMET + "multiplier"
    )

    # missing vertex
    miss_detail = (
        value("mixedwrite-absorption", "rep0_missing_vertex")
        + " "
        + detail("mixedwrite-absorption", "rep0_missing_vertex")
    )
    miss = kv(miss_detail)
    walk_indices = [
        int(part) for part in bracket_list(miss_detail, "pool_walk_indices")
    ]
    out["R058"] = str(walk_indices)
    out["R059"] = str(all(idx < counts[0] for idx in walk_indices))
    tol_best = float(miss["tol_best_rel"])
    noise_match = re.search(r"NOISE_REL=([0-9.eE+-]+)", miss_detail)
    noise_rel = float(noise_match.group(1)) if noise_match else -1.0
    out["R060"] = (
        str(round(tol_best / noise_rel, 2)) if noise_rel > 0 else UNMET + "tolerance"
    )
    out["R061"] = str(tol_best > noise_rel)
    out["R062"] = str(
        (int(miss["vrec_occurrences_in_body"]), int(miss["vrec_occurrences_in_file"]))
    )
    out["R063"] = miss["in_decoded_reps"]
    out["R064"] = str(bracket_list(miss_detail, "in_other_pool_groups"))
    offsets = [int(part) for part in bracket_list(miss_detail, "occ_offsets")]
    offset = offsets[0] if offsets else -1
    out["R065"] = str(body_lo <= offset < body_hi)
    out["R066"] = str(offset - starts[0])
    out["R067"] = str((offset - starts[0]) % 15)
    quotient = (offset - starts[0]) // 15
    out["R068"] = (
        str(quotient)
        if walk_indices and quotient == walk_indices[0] + 1
        else UNMET + "quotient"
    )
    out["R069"] = str(int(value("pool-decoder", "vertex_records_in_body")) - walked)

    # shadow rows
    shadow_slots = {"R070": 0, "R074": 1, "R078": 2}
    for slot, i in shadow_slots.items():
        base = int(slot[1:])
        refs = tokens("shadow-waiver", f"rep{i}_refs")
        align_vals = tokens("shadow-waiver", f"rep{i}_alignment")
        align_det = tokens("shadow-waiver", f"rep{i}_alignment", "detail")
        elem = int(refs["elem"])
        max_ref = int(refs["max_ref"])
        distinct_refs = int(refs["distinct_refs"])
        out[slot] = str(max_ref) if max_ref == elem - 1 else UNMET + "max_ref"
        out[f"R{base + 1:03d}"] = (
            str(distinct_refs) if distinct_refs == elem else UNMET + "distinct_refs"
        )
        out[f"R{base + 2:03d}"] = str(
            (int(align_det["walk"]), int(align_det["pts"]), int(align_det["missing"]))
        )
        out[f"R{base + 3:03d}"] = str(as_bool(align_vals["pts_eq_pool_minus_missing"]))

    triang = [tokens("shadow-waiver", f"rep{i}_triangulation") for i in range(3)]
    out["R082"] = str([int(t["triangles"]) for t in triang])
    out["R083"] = str(sum(int(t["triangles"]) for t in triang))
    out["R084"] = str([int(t["degenerate"]) for t in triang])
    out["R085"] = str([as_bool(t["manifold"]) for t in triang])
    out["R086"] = str([as_bool(t["closed"]) for t in triang])
    out["R087"] = str([int(t["boundary_edges"]) for t in triang])

    # tail
    out["R088"] = str(
        (int(value("mesh", "vertex_count")), int(value("mesh", "triangle_count")))
    )
    out["R089"] = str((value("mesh", "l2_status"), value("mesh", "l2_failed_check")))
    out["R090"] = value("full-export", "verdict")
    census = tokens("fallback", "surface_scan")
    out["R091"] = str(all(int(v) == 0 for v in census.values()))

    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    observed = derive()
    mismatches = 0
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["check_id", "category", "description", "expected", "observed", "result"]
        )
        for check_id, category, description, expected in EXPECTED:
            got = observed.get(check_id, UNMET + "missing")
            result = "MATCH" if got == expected else "MISMATCH"
            if result != "MATCH":
                mismatches += 1
            writer.writerow([check_id, category, description, expected, got, result])

    total = len(EXPECTED)
    print(f"{total - mismatches}/{total} checks MATCH")
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
