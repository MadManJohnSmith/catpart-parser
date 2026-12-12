"""dyn-568: independent recount of dyn-520's PalmDown verdict.

Every observed value is derived here from the committed dyn-168 downstream
CSV only. The dyn-520 checks CSV serves solely as the transcription target:
its ``dyn443_claimed`` column (the values dyn-443 affirmed) is embedded
below as ``dyn520_claimed`` and compared, string for string, against the
freshly observed rendering. No dyn-520 script, aggregate, or observed
value is reused. Stdlib only; the corpus binary is never reopened.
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
DEFAULT_OUT = (
    ROOT / "docs" / "evidence" / "data" / "dyn-568-dyn520-recount-checks.csv"
)

# (check_id, category, description, dyn520_claimed) transcribed from the
# dyn-520 checks CSV (origin/fleet/dyn-520-dyn443-recount), target only.
CLAIMED = [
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

UNMET = "UNMET"


def tokens(text: str) -> dict[str, str]:
    return dict(re.findall(r"([A-Za-z_][\w]*)=([^\s]+)", text))


def bracket_ints(text: str) -> list[int]:
    return [int(tok) for tok in re.findall(r"-?\d+", text)]


def guarded(value, expected):
    """Return value only when it independently equals expected."""
    return value if value == expected else (UNMET, value, expected)


def strictly_ascending(values: list[int]) -> bool:
    return all(a < b for a, b in zip(values, values[1:]))


def parse_source():
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    index = {(row["stage"], row["metric"]): row for row in rows}
    return rows, index


def derive(rows, index) -> list:
    def cell(stage: str, metric: str) -> str:
        return index[(stage, metric)]["value"]

    def detail(stage: str, metric: str) -> str:
        return index[(stage, metric)]["detail"]

    pool_detail = detail("pool-decoder", "pool_groups")
    groups = [
        (int(start), int(count))
        for start, count in re.findall(r"@(\d+):count=(\d+)", pool_detail)
    ]
    starts = [g[0] for g in groups]
    counts = [g[1] for g in groups]
    walked = sum(counts)
    global_distinct = int(cell("mixedwrite-absorption", "distinct_pool_vertices"))
    flat_pool = int(
        re.search(r"flat pool vertices (\d+)", detail("mixedwrite-absorption", "distinct_pool_vertices")).group(1)
    )

    reps = []
    for name in ("rep0", "rep1", "rep2"):
        val = tokens(cell("mixedwrite-absorption", name))
        det = tokens(detail("mixedwrite-absorption", name))
        group_at = int(re.search(r"group@(\d+)", detail("mixedwrite-absorption", name)).group(1))
        reps.append(
            {
                "law": val["law"],
                "elem": int(val["elem"]),
                "pts": int(val["pts"]),
                "distinct": int(val["distinct"]),
                "missing": int(val["missing"]),
                "group": group_at,
                "node": int(det["node"]),
                "region_end": int(det["region_end"]),
                "writes": int(det["write_count"]),
            }
        )

    span = tokens(detail("locator", "stdcont_0_span"))
    body_lo, body_hi = int(span["body_lo"]), int(span["body_hi"])
    body_bytes_cell = int(span["body_bytes"])

    territories = []
    for name in ("rep0", "rep1", "rep2"):
        text = detail("shadow-waiver", f"{name}_refs")
        match = re.search(r"territory=\[(\d+), (\d+)\)", text)
        territories.append((int(match.group(1)), int(match.group(2))))

    raise_texts = {
        stage: detail(stage, "error_class")
        for stage in ("store-export", "composite-decode")
    }
    pair_pattern = re.compile(r"(\d+) of (\d+) pool vertices")
    store_pair = tuple(int(x) for x in pair_pattern.search(raise_texts["store-export"]).groups())
    comp_pair = tuple(int(x) for x in pair_pattern.search(raise_texts["composite-decode"]).groups())
    multiplicity = tuple(
        int(x)
        for x in re.search(
            r"\((\d+) law-decoded reps for (\d+) pool groups[;)]", raise_texts["store-export"]
        ).groups()
    )
    walk_fail = tuple(
        int(x)
        for x in re.search(
            r"at element (\d+) \(shape 0 needs \d+ f32 words, (\d+) left of the declared (\d+)\)",
            raise_texts["store-export"],
        ).groups()
    )
    raw_array = tuple(
        int(x)
        for x in re.search(
            r"payload\[start \+ 12\*(\d+)\] == 0xFF selects (\d+) of the (\d+) candidate",
            raise_texts["store-export"],
        ).groups()
    )

    mv_value = cell("mixedwrite-absorption", "rep0_missing_vertex")
    mv_detail = detail("mixedwrite-absorption", "rep0_missing_vertex")
    mv_kv = tokens(mv_detail)
    walk_indices = bracket_ints(re.search(r"pool_walk_indices=\[([^\]]*)\]", mv_value).group(1))
    walk_index = walk_indices[0]
    tol_rel = float(mv_kv["tol_best_rel"])
    noise_rel = float(re.search(r"NOISE_REL=([0-9.eE+-]+)", mv_detail).group(1))
    occ_offsets = bracket_ints(mv_kv["occ_offsets"])
    occ_offset = occ_offsets[0]
    other_groups = bracket_ints(mv_kv["in_other_pool_groups"])

    shadow = []
    for name in ("rep0", "rep1", "rep2"):
        refs = tokens(cell("shadow-waiver", f"{name}_refs"))
        align = tokens(detail("shadow-waiver", f"{name}_alignment"))
        tri = tokens(cell("shadow-waiver", f"{name}_triangulation"))
        flag_text = cell("shadow-waiver", f"{name}_alignment").split("=", 1)[1]
        shadow.append(
            {
                "refs_elem": int(refs["elem"]),
                "max_ref": int(refs["max_ref"]),
                "distinct_refs": int(refs["distinct_refs"]),
                "align_walk": int(align["walk"]),
                "align_pts": int(align["pts"]),
                "align_missing": int(align["missing"]),
                "align_flag": flag_text == "True",
                "triangles": int(tri["triangles"]),
                "degenerate": int(tri["degenerate"]),
                "manifold": tri["manifold"] == "True",
                "closed": tri["closed"] == "True",
                "boundary": int(tri["boundary_edges"]),
            }
        )

    token_rows = [
        row
        for row in rows
        if row["stage"] == "mixedwrite-absorption" and row["metric"].startswith("node@")
    ]
    token_offsets = [int(row["metric"].split("@", 1)[1]) for row in token_rows]
    fallback_tokens = tokens(cell("fallback", "surface_scan"))
    territories_total = sum(hi - lo for lo, hi in territories)
    rep1_rep2_regions = (reps[1]["region_end"] - reps[1]["node"]) + (
        reps[2]["region_end"] - reps[2]["node"]
    )

    observed: list = [
        len(rows),
        len(index) == len(rows),
        len({row["stage"] for row in rows}),
        hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        cell("file", "sha256"),
        int(cell("pool-decoder", "pool_groups")),
        len(groups),
        counts,
        walked,
        guarded(walked, int(cell("pool-decoder", "pool_vertices"))),
        strictly_ascending(starts),
        global_distinct,
        guarded(flat_pool, walked),
        walked - global_distinct,
    ]
    for i, rep in enumerate(reps):
        observed += [
            guarded(rep["group"], starts[i]),
            guarded(rep["distinct"], counts[i]),
            guarded(rep["distinct"] - rep["elem"], rep["missing"]),
            guarded(rep["pts"], rep["elem"]),
            rep["law"],
            rep["region_end"] - rep["node"] - 4 * rep["writes"],
        ]
    observed += [
        [rep["missing"] for rep in reps],
        [rep["elem"] for rep in reps],
        sum(rep["missing"] for rep in reps),
        sum(rep["distinct"] for rep in reps) - global_distinct,
        strictly_ascending([rep["node"] for rep in reps]),
        token_offsets,
        int(cell("mixedwrite-absorption", "token_nodes")),
        sum(1 for row in token_rows if row["value"] == "undecoded"),
        body_hi - body_lo,
        guarded(body_bytes_cell, body_hi - body_lo),
        guarded([lo for lo, _ in territories], [rep["region_end"] for rep in reps]),
        guarded(
            [hi for _, hi in territories],
            [reps[1]["node"], reps[2]["node"], body_hi],
        ),
        all(body_lo <= start < body_hi for start in starts),
        territories_total,
        guarded(
            (body_hi - reps[0]["region_end"]) - territories_total,
            rep1_rep2_regions,
        ),
        store_pair,
        comp_pair,
        raise_texts["store-export"] == raise_texts["composite-decode"],
        guarded(store_pair, (sum(rep["missing"] for rep in reps), global_distinct)),
        multiplicity,
        (
            cell("store-export", "error_class"),
            cell("composite-decode", "error_class"),
        ),
        cell("store-export", "verdict"),
        walk_fail,
        raw_array,
        guarded(raw_array[0], reps[0]["elem"]),
        walk_indices,
        all(idx < counts[0] for idx in walk_indices),
        round(tol_rel / noise_rel, 2),
        tol_rel > noise_rel,
        (int(mv_kv["vrec_occurrences_in_body"]), int(mv_kv["vrec_occurrences_in_file"])),
        int(mv_kv["in_decoded_reps"]),
        other_groups,
        body_lo <= occ_offset < body_hi,
        occ_offset - starts[0],
        (occ_offset - starts[0]) % 15,
        guarded((occ_offset - starts[0]) // 15, walk_index + 1),
        int(cell("pool-decoder", "vertex_records_in_body")) - walked,
    ]
    for entry in shadow:
        observed += [
            guarded(entry["max_ref"], entry["refs_elem"] - 1),
            guarded(entry["distinct_refs"], entry["refs_elem"]),
            (entry["align_walk"], entry["align_pts"], entry["align_missing"]),
            entry["align_flag"],
        ]
    observed += [
        [entry["triangles"] for entry in shadow],
        sum(entry["triangles"] for entry in shadow),
        [entry["degenerate"] for entry in shadow],
        [entry["manifold"] for entry in shadow],
        [entry["closed"] for entry in shadow],
        [entry["boundary"] for entry in shadow],
        (
            int(cell("mesh", "vertex_count")),
            int(cell("mesh", "triangle_count")),
        ),
        (cell("mesh", "l2_status"), cell("mesh", "l2_failed_check")),
        cell("full-export", "verdict"),
        all(value == "0" for value in fallback_tokens.values()),
    ]
    return observed


def render(value) -> str:
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    rows, index = parse_source()
    observed = derive(rows, index)
    if len(observed) != len(CLAIMED):
        print(f"internal: {len(observed)} observed vs {len(CLAIMED)} claimed", file=sys.stderr)
        return 2
    matches = 0
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["check_id", "category", "description", "dyn520_claimed", "observed", "result"])
        for (check_id, category, description, claimed), value in zip(CLAIMED, observed):
            text = render(value)
            result = "MATCH" if text == claimed else "MISMATCH"
            matches += result == "MATCH"
            writer.writerow([check_id, category, description, claimed, text, result])
    print(f"{matches}/{len(CLAIMED)} checks MATCH")
    return 0 if matches == len(CLAIMED) else 1


if __name__ == "__main__":
    raise SystemExit(main())
