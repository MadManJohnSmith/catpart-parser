"""dyn-744: independent recount of dyn-669's 91-check verdict.

Re-derives every observed value by parsing the committed dyn-168 CSV
from scratch. The dyn-669 script was neither read nor reused; the only
dyn-669 material transcribed here is the ``expected`` column of its
checks CSV (plus ids/categories/descriptions labelling each check).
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
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-744-dyn669-recount-checks.csv"

SKELETON: list[tuple[str, str, str, str]] = [('R001', 'source', 'data rows', '42'), ('R002', 'source', 'keys unique (rows == keys)', 'True'), ('R003', 'source', 'stages present', '11'), ('R004', 'source', 'source CSV sha256', '3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183'), ('R005', 'source', 'corpus file sha256 cell', 'bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0'), ('R006', 'pool', 'declared pool_groups value', '3'), ('R007', 'pool', 'parsed group count', '3'), ('R008', 'pool', 'group counts', '[64539, 14490, 14493]'), ('R009', 'pool', 'walked vertices (sum of counts)', '93522'), ('R010', 'pool', 'walked equals pool_vertices cell', '93522'), ('R011', 'pool', 'group starts strictly ascending', 'True'), ('R012', 'pool', 'global distinct', '93518'), ('R013', 'pool', 'flat (with duplicates) equals walked', '93522'), ('R014', 'pool', 'walked - distinct (duplicate slots)', '4'), ('R015', 'rep', 'rep0 group start equals pool group 0', '219163446'), ('R016', 'rep', 'rep0 distinct equals group count', '64539'), ('R017', 'rep', 'rep0 distinct - elem equals missing', '1'), ('R018', 'rep', 'rep0 pts equals elem', '64538'), ('R019', 'rep', 'rep0 law', 'flat'), ('R020', 'rep', 'rep0 region_end - node - 4*writes', '48'), ('R021', 'rep', 'rep1 group start equals pool group 1', '231423721'), ('R022', 'rep', 'rep1 distinct equals group count', '14490'), ('R023', 'rep', 'rep1 distinct - elem equals missing', '0'), ('R024', 'rep', 'rep1 pts equals elem', '14490'), ('R025', 'rep', 'rep1 law', 'flat'), ('R026', 'rep', 'rep1 region_end - node - 4*writes', '48'), ('R027', 'rep', 'rep2 group start equals pool group 2', '235316307'), ('R028', 'rep', 'rep2 distinct equals group count', '14493'), ('R029', 'rep', 'rep2 distinct - elem equals missing', '0'), ('R030', 'rep', 'rep2 pts equals elem', '14493'), ('R031', 'rep', 'rep2 law', 'flat'), ('R032', 'rep', 'rep2 region_end - node - 4*writes', '48'), ('R033', 'rep', 'missing per rep', '[1, 0, 0]'), ('R034', 'rep', 'elem per rep', '[64538, 14490, 14493]'), ('R035', 'rep', 'total missing', '1'), ('R036', 'rep', 'sum of per-rep distinct - global distinct', '4'), ('R037', 'rep', 'nodes strictly ascending', 'True'), ('R038', 'rep', 'token node offsets', '[213136390, 213136540, 213136690]'), ('R039', 'rep', 'token_nodes value', '6'), ('R040', 'rep', 'token node rows all undecoded', '3'), ('R041', 'span', 'body_bytes = body_hi - body_lo', '24685851'), ('R042', 'span', 'body_bytes value', '24685851'), ('R043', 'span', 'territory starts equal rep region_end', '[213911908, 230209445, 234100969]'), ('R044', 'span', 'territory ends (rep0, rep1 at next node; rep2 at body_hi)', '[230035517, 233927005, 237822102]'), ('R045', 'span', 'pool starts inside body', 'True'), ('R046', 'span', 'territories total', '23562302'), ('R047', 'span', '(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes', '347892'), ('R048', 'raise', 'store-export N of M', '(1, 93518)'), ('R049', 'raise', 'composite-decode N of M', '(1, 93518)'), ('R050', 'raise', 'store/composite raise texts identical', 'True'), ('R051', 'raise', 'N of M agree with global distinct and missing', '(1, 93518)'), ('R052', 'raise', 'reps decoded / pool groups in text', '(3, 3)'), ('R053', 'raise', 'error_class values', "('undecoded-variant', 'undecoded-variant')"), ('R054', 'raise', 'store-export verdict', 'raised'), ('R055', 'raise', 'table walk fails at element/words-left/declared', '(109, 4, 194)'), ('R056', 'raise', 'raw-array law multiplier / selected / candidates', '(64538, 0, 9)'), ('R057', 'raise', 'multiplier equals rep0 elem', '64538'), ('R058', 'vertex', 'missing walk indices', '[64404]'), ('R059', 'vertex', 'index below rep0 group count', 'True'), ('R060', 'vertex', 'tolerance multiple of NOISE_REL (2 dp)', '2.15'), ('R061', 'vertex', 'tolerance above NOISE_REL', 'True'), ('R062', 'vertex', 'occurrences in body / file', '(1, 1)'), ('R063', 'vertex', 'hits in decoded reps', '0'), ('R064', 'vertex', 'hits in other pool groups', '[]'), ('R065', 'vertex', 'record offset inside body', 'True'), ('R066', 'vertex', 'record offset - group0 start', '966075'), ('R067', 'vertex', '(offset - start) mod 15', '0'), ('R068', 'vertex', '(offset - start) / 15 equals walk index + 1', '64405'), ('R069', 'vertex', 'vertex records in body - walked', '8'), ('R070', 'shadow', 'rep0 max_ref = elem - 1', '64537'), ('R071', 'shadow', 'rep0 distinct_refs = elem', '64538'), ('R072', 'shadow', 'rep0 alignment walk/pts/missing', '(64539, 64538, 1)'), ('R073', 'shadow', 'rep0 pts == walk - missing flag', 'False'), ('R074', 'shadow', 'rep1 max_ref = elem - 1', '14489'), ('R075', 'shadow', 'rep1 distinct_refs = elem', '14490'), ('R076', 'shadow', 'rep1 alignment walk/pts/missing', '(14490, 14490, 0)'), ('R077', 'shadow', 'rep1 pts == walk - missing flag', 'False'), ('R078', 'shadow', 'rep2 max_ref = elem - 1', '14492'), ('R079', 'shadow', 'rep2 distinct_refs = elem', '14493'), ('R080', 'shadow', 'rep2 alignment walk/pts/missing', '(14493, 14493, 0)'), ('R081', 'shadow', 'rep2 pts == walk - missing flag', 'False'), ('R082', 'shadow', 'triangles per rep', '[129208, 28992, 28997]'), ('R083', 'shadow', 'triangles total', '187197'), ('R084', 'shadow', 'degenerate per rep', '[1, 0, 0]'), ('R085', 'shadow', 'manifold per rep', '[False, True, True]'), ('R086', 'shadow', 'closed per rep', '[False, True, False]'), ('R087', 'shadow', 'boundary edges per rep', '[0, 0, 3]'), ('R088', 'tail', 'mesh vertex / triangle counts', '(0, 0)'), ('R089', 'tail', 'l2 status / failed check', "('fail', 'empty-mesh')"), ('R090', 'tail', 'full-export verdict', 'exported'), ('R091', 'tail', 'fallback census numeric fields all zero', 'True')]


def _kv(text: str) -> dict[str, str]:
    return dict(re.findall(r"([A-Za-z0-9_]+)=([^\s;()]+)", text))


def _bracket_ints(text: str) -> list[int]:
    match = re.search(r"\[([^\]\)]*)", text)
    if match is None:
        raise ValueError(f"no bracket list in {text!r}")
    body = match.group(1).strip()
    if not body:
        return []
    return [int(part) for part in body.split(",") if part.strip()]


def _req(pattern: str, text: str) -> re.Match[str]:
    match = re.search(pattern, text)
    if match is None:
        raise ValueError(f"pattern {pattern!r} not found in {text!r}")
    return match


def _guard(ok: bool, value: str) -> str:
    return value if ok else f"UNMET:{value}"


def _load(path: Path) -> dict:
    raw = path.read_bytes()
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    index = {(row["stage"], row["metric"]): row for row in rows}

    def cell(stage: str, metric: str) -> dict[str, str]:
        return index[(stage, metric)]

    group_rows = re.findall(
        r"@(\d+):count=(\d+)", cell("pool-decoder", "pool_groups")["detail"]
    )
    groups = [(int(start), int(count)) for start, count in group_rows]

    reps = []
    for i in range(3):
        value = _kv(cell("mixedwrite-absorption", f"rep{i}")["value"])
        detail = cell("mixedwrite-absorption", f"rep{i}")["detail"]
        group_start = int(_req(r"group@(\d+)", detail).group(1))
        dtok = _kv(detail)
        reps.append(
            {
                "law": value["law"],
                "elem": int(value["elem"]),
                "pts": int(value["pts"]),
                "distinct": int(value["distinct"]),
                "missing": int(value["missing"]),
                "group_start": group_start,
                "node": int(dtok["node"]),
                "region_end": int(dtok["region_end"]),
                "write_count": int(dtok["write_count"]),
            }
        )

    refs = []
    triang = []
    territories = []
    flags = []
    alignments = []
    for i in range(3):
        ref_row = cell("shadow-waiver", f"rep{i}_refs")
        rtok = _kv(ref_row["value"])
        refs.append(
            {
                "max_ref": int(rtok["max_ref"]),
                "elem": int(rtok["elem"]),
                "distinct_refs": int(rtok["distinct_refs"]),
            }
        )
        territories.append(_bracket_ints(ref_row["detail"]))
        ttok = _kv(cell("shadow-waiver", f"rep{i}_triangulation")["value"])
        triang.append(
            {
                "triangles": int(ttok["triangles"]),
                "degenerate": int(ttok["degenerate"]),
                "manifold": ttok["manifold"] == "True",
                "closed": ttok["closed"] == "True",
                "boundary_edges": int(ttok["boundary_edges"]),
            }
        )
        flags.append(
            _kv(cell("shadow-waiver", f"rep{i}_alignment")["value"])[
                "pts_eq_pool_minus_missing"
            ]
        )
        atok = _kv(cell("shadow-waiver", f"rep{i}_alignment")["detail"])
        alignments.append(
            (int(atok["walk"]), int(atok["pts"]), int(atok["missing"]))
        )

    span = _kv(cell("locator", "stdcont_0_span")["detail"])
    missing_row = cell("mixedwrite-absorption", "rep0_missing_vertex")
    mtok = _kv(missing_row["detail"])
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "rows": rows,
        "index": index,
        "cell": cell,
        "groups": groups,
        "reps": reps,
        "refs": refs,
        "triang": triang,
        "territories": territories,
        "flags": flags,
        "alignments": alignments,
        "body_lo": int(span["body_lo"]),
        "body_hi": int(span["body_hi"]),
        "body_bytes": int(span["body_bytes"]),
        "walk_indices": _bracket_ints(missing_row["value"]),
        "mtok": mtok,
        "store_text": cell("store-export", "error_class")["detail"],
        "comp_text": cell("composite-decode", "error_class")["detail"],
    }


def _raise_parts(text: str) -> dict:
    nom = _req(r"(\d+) of (\d+) pool vertices", text)
    reps_groups = _req(r"(\d+) law-decoded reps for (\d+) pool groups", text)
    walk = _req(
        r"at element (\d+) \(shape 0 needs 3 f32 words, (\d+) left "
        r"of the declared (\d+)\)",
        text,
    )
    raw = _req(
        r"payload\[start \+ 12\*(\d+)\] == 0xFF selects (\d+) of "
        r"the (\d+) candidate starts",
        text,
    )
    return {
        "nom": (int(nom.group(1)), int(nom.group(2))),
        "reps_groups": (int(reps_groups.group(1)), int(reps_groups.group(2))),
        "walk": (int(walk.group(1)), int(walk.group(2)), int(walk.group(3))),
        "raw": (int(raw.group(1)), int(raw.group(2)), int(raw.group(3))),
    }


def derive(data: dict) -> list[str]:
    out: list[str] = []
    rows = data["rows"]
    cell = data["cell"]
    groups = data["groups"]
    reps = data["reps"]
    walked = sum(count for _, count in groups)
    global_distinct = int(cell("mixedwrite-absorption", "distinct_pool_vertices")["value"])

    out.append(str(len(rows)))
    out.append(str(len(rows) == len(data["index"])))
    out.append(str(len({row["stage"] for row in rows})))
    out.append(data["sha256"])
    out.append(cell("file", "sha256")["value"])

    out.append(cell("pool-decoder", "pool_groups")["value"])
    out.append(str(len(groups)))
    out.append(str([count for _, count in groups]))
    out.append(str(walked))
    declared = int(cell("pool-decoder", "pool_vertices")["value"])
    out.append(_guard(walked == declared, str(walked)))
    out.append(str(all(a[0] < b[0] for a, b in zip(groups, groups[1:]))))
    out.append(str(global_distinct))
    flat = int(
        _req(
            r"flat pool vertices (\d+)",
            cell("mixedwrite-absorption", "distinct_pool_vertices")["detail"],
        ).group(1)
    )
    out.append(_guard(flat == walked, str(flat)))
    out.append(str(walked - global_distinct))

    for i, rep in enumerate(reps):
        start, count = groups[i]
        out.append(_guard(rep["group_start"] == start, str(rep["group_start"])))
        out.append(_guard(rep["distinct"] == count, str(rep["distinct"])))
        gap = rep["distinct"] - rep["elem"]
        out.append(_guard(gap == rep["missing"], str(gap)))
        out.append(_guard(rep["pts"] == rep["elem"], str(rep["pts"])))
        out.append(rep["law"])
        out.append(str(rep["region_end"] - rep["node"] - 4 * rep["write_count"]))

    out.append(str([rep["missing"] for rep in reps]))
    out.append(str([rep["elem"] for rep in reps]))
    total_missing = sum(rep["missing"] for rep in reps)
    out.append(str(total_missing))
    out.append(str(sum(rep["distinct"] for rep in reps) - global_distinct))
    out.append(str(all(a["node"] < b["node"] for a, b in zip(reps, reps[1:]))))
    token_offsets = [
        int(row["metric"].split("@", 1)[1])
        for row in rows
        if row["stage"] == "mixedwrite-absorption"
        and row["metric"].startswith("node@")
    ]
    out.append(str(token_offsets))
    out.append(cell("mixedwrite-absorption", "token_nodes")["value"])
    token_rows = [
        row
        for row in rows
        if row["stage"] == "mixedwrite-absorption"
        and row["metric"].startswith("node@")
    ]
    all_undecoded = all(row["value"] == "undecoded" for row in token_rows)
    out.append(_guard(all_undecoded, str(len(token_rows))))

    computed_span = data["body_hi"] - data["body_lo"]
    out.append(str(computed_span))
    out.append(_guard(data["body_bytes"] == computed_span, str(data["body_bytes"])))
    terr_starts = [terr[0] for terr in data["territories"]]
    terr_ends = [terr[1] for terr in data["territories"]]
    region_ends = [rep["region_end"] for rep in reps]
    out.append(_guard(terr_starts == region_ends, str(terr_starts)))
    expected_ends = [reps[1]["node"], reps[2]["node"], data["body_hi"]]
    out.append(_guard(terr_ends == expected_ends, str(terr_ends)))
    out.append(
        str(
            all(
                data["body_lo"] <= start < data["body_hi"] for start, _ in groups
            )
        )
    )
    terr_total = sum(end - start for start, end in data["territories"])
    out.append(str(terr_total))
    lhs = (data["body_hi"] - reps[0]["region_end"]) - terr_total
    rhs = sum(rep["region_end"] - rep["node"] for rep in reps[1:])
    out.append(_guard(lhs == rhs, str(lhs)))

    store = _raise_parts(data["store_text"])
    comp = _raise_parts(data["comp_text"])
    out.append(str(store["nom"]))
    out.append(str(comp["nom"]))
    out.append(str(data["store_text"] == data["comp_text"]))
    out.append(
        _guard(
            store["nom"] == (total_missing, global_distinct),
            str(store["nom"]),
        )
    )
    out.append(str(store["reps_groups"]))
    out.append(
        str(
            (
                cell("store-export", "error_class")["value"],
                cell("composite-decode", "error_class")["value"],
            )
        )
    )
    out.append(cell("store-export", "verdict")["value"])
    out.append(str(store["walk"]))
    out.append(str(store["raw"]))
    out.append(_guard(store["raw"][0] == reps[0]["elem"], str(store["raw"][0])))

    mtok = data["mtok"]
    walk_indices = data["walk_indices"]
    out.append(str(walk_indices))
    out.append(str(all(idx < groups[0][1] for idx in walk_indices)))
    tol = float(mtok["tol_best_rel"])
    noise = float(mtok["NOISE_REL"])
    out.append(f"{tol / noise:.2f}")
    out.append(str(tol > noise))
    out.append(
        str(
            (
                int(mtok["vrec_occurrences_in_body"]),
                int(mtok["vrec_occurrences_in_file"]),
            )
        )
    )
    out.append(mtok["in_decoded_reps"])
    out.append(str(_bracket_ints(mtok["in_other_pool_groups"])))
    offsets = _bracket_ints(mtok["occ_offsets"])
    out.append(str(data["body_lo"] <= offsets[0] < data["body_hi"]))
    delta = offsets[0] - groups[0][0]
    out.append(str(delta))
    out.append(str(delta % 15))
    quotient = delta // 15
    out.append(
        _guard(
            delta % 15 == 0 and quotient == walk_indices[0] + 1,
            str(quotient),
        )
    )
    records = int(cell("pool-decoder", "vertex_records_in_body")["value"])
    out.append(str(records - walked))

    for i, rep in enumerate(reps):
        ref = data["refs"][i]
        out.append(_guard(ref["max_ref"] == rep["elem"] - 1, str(ref["max_ref"])))
        out.append(
            _guard(ref["distinct_refs"] == rep["elem"], str(ref["distinct_refs"]))
        )
        alignment = data["alignments"][i]
        out.append(
            _guard(
                alignment == (rep["distinct"], rep["pts"], rep["missing"]),
                str(alignment),
            )
        )
        out.append(data["flags"][i])

    triangles = [entry["triangles"] for entry in data["triang"]]
    out.append(str(triangles))
    out.append(str(sum(triangles)))
    out.append(str([entry["degenerate"] for entry in data["triang"]]))
    out.append(str([entry["manifold"] for entry in data["triang"]]))
    out.append(str([entry["closed"] for entry in data["triang"]]))
    out.append(str([entry["boundary_edges"] for entry in data["triang"]]))

    out.append(
        str(
            (
                int(cell("mesh", "vertex_count")["value"]),
                int(cell("mesh", "triangle_count")["value"]),
            )
        )
    )
    out.append(
        str(
            (
                cell("mesh", "l2_status")["value"],
                cell("mesh", "l2_failed_check")["value"],
            )
        )
    )
    out.append(cell("full-export", "verdict")["value"])
    fallback = _kv(cell("fallback", "surface_scan")["value"])
    out.append(str(all(value == "0" for value in fallback.values())))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    observed = derive(_load(args.source))
    if len(observed) != len(SKELETON):
        print(f"derived {len(observed)} values, skeleton has {len(SKELETON)}")
        return 1
    matches = 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ["check_id", "category", "description", "expected", "observed", "result"]
        )
        for (check_id, category, description, expected), obs in zip(
            SKELETON, observed
        ):
            result = "MATCH" if obs == expected else "MISMATCH"
            matches += result == "MATCH"
            writer.writerow([check_id, category, description, expected, obs, result])
    print(f"{matches}/{len(SKELETON)} checks MATCH")
    return 0 if matches == len(SKELETON) else 1


if __name__ == "__main__":
    sys.exit(main())
