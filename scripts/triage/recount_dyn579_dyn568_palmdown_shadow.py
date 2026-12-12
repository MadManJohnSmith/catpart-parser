"""dyn-579: independent recount of dyn-568's PalmDown verdict.

Every observed value is derived from the committed dyn-168 CSV with
parsers written for this recount. The only dyn-568 input is the
transcription below of its claimed column (``dyn520_claimed`` in its
checks CSV), renamed ``dyn568_claimed`` and used solely as the target
of the final comparison. No dyn-568 aggregate or script is reused.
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
DEFAULT_OUT = (
    ROOT / "docs" / "evidence" / "data" / "dyn-579-dyn568-recount-checks.csv"
)

# (check_id, category, description, dyn568_claimed) transcribed from
# the dyn520_claimed column of dyn-568's checks CSV.
CLAIMED: list[tuple[str, str, str, str]] = [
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
class Row:
    stage: str
    metric: str
    value: str
    detail: str


@dataclass(frozen=True)
class Rep:
    group_start: int
    node: int
    region_end: int
    write_count: int
    law: str
    elem: int
    pts: int
    distinct: int
    missing: int


@dataclass(frozen=True)
class Shadow:
    walk: int
    pts: int
    missing: int
    flag: str
    max_ref: int
    elem: int
    distinct_refs: int
    triangles: int
    degenerate: int
    manifold: bool
    closed: bool
    boundary_edges: int
    territory: tuple[int, int]


def key_values(text: str) -> dict[str, str]:
    pairs = re.findall(r"([A-Za-z_][A-Za-z0-9_]*)=([^\s]+)", text)
    return {key: value.rstrip(",") for key, value in pairs}


def bracket_ints(text: str, key: str) -> list[int]:
    match = re.search(rf"{re.escape(key)}=\[([^\]]*)\]", text)
    if match is None:
        raise ValueError(f"missing bracket list for {key}")
    body = match.group(1).strip()
    if not body:
        return []
    return [int(part) for part in body.split(",") if part.strip()]


def as_bool(text: str) -> bool:
    return text == "True"


def checked(left: object, right: object) -> object:
    return left if left == right else f"UNMET:{left!r}!={right!r}"


def fmt(value: object) -> str:
    return value if isinstance(value, str) else str(value)


def derive(rows: list[Row], source_path: Path) -> list[object]:
    index = {(row.stage, row.metric): row for row in rows}
    observed: list[object] = []

    observed.append(len(rows))
    observed.append(len(rows) == len(index))
    observed.append(len({row.stage for row in rows}))
    observed.append(hashlib.sha256(source_path.read_bytes()).hexdigest())
    observed.append(index[("file", "sha256")].value)

    group_specs = re.findall(
        r"@(\d+):count=(\d+)",
        index[("pool-decoder", "pool_groups")].detail,
    )
    starts = [int(start) for start, _count in group_specs]
    counts = [int(count) for _start, count in group_specs]
    walked = sum(counts)
    global_distinct = int(
        index[("mixedwrite-absorption", "distinct_pool_vertices")].value
    )
    flat_match = re.search(
        r"flat pool vertices (\d+)",
        index[("mixedwrite-absorption", "distinct_pool_vertices")].detail,
    )
    flat = int(flat_match.group(1)) if flat_match else -1

    observed.append(int(index[("pool-decoder", "pool_groups")].value))
    observed.append(len(counts))
    observed.append(counts)
    observed.append(walked)
    observed.append(checked(walked, int(index[("pool-decoder", "pool_vertices")].value)))
    observed.append(all(a < b for a, b in zip(starts, starts[1:])))
    observed.append(global_distinct)
    observed.append(checked(flat, walked))
    observed.append(walked - global_distinct)

    reps: list[Rep] = []
    for rep_index in range(3):
        rep_row = index[("mixedwrite-absorption", f"rep{rep_index}")]
        rep_values = key_values(rep_row.value)
        rep_detail = key_values(rep_row.detail)
        group_match = re.search(r"group@(\d+)", rep_row.detail)
        rep = Rep(
            group_start=int(group_match.group(1)) if group_match else -1,
            node=int(rep_detail["node"]),
            region_end=int(rep_detail["region_end"]),
            write_count=int(rep_detail["write_count"]),
            law=rep_values["law"],
            elem=int(rep_values["elem"]),
            pts=int(rep_values["pts"]),
            distinct=int(rep_values["distinct"]),
            missing=int(rep_values["missing"]),
        )
        reps.append(rep)
        observed.append(checked(rep.group_start, starts[rep_index]))
        observed.append(checked(rep.distinct, counts[rep_index]))
        observed.append(checked(rep.missing, rep.distinct - rep.elem))
        observed.append(checked(rep.pts, rep.elem))
        observed.append(rep.law)
        observed.append(rep.region_end - rep.node - 4 * rep.write_count)

    observed.append([rep.missing for rep in reps])
    observed.append([rep.elem for rep in reps])
    total_missing = sum(rep.missing for rep in reps)
    observed.append(total_missing)
    observed.append(sum(rep.distinct for rep in reps) - global_distinct)
    observed.append(all(a.node < b.node for a, b in zip(reps, reps[1:])))
    token_rows = [
        row
        for row in rows
        if row.stage == "mixedwrite-absorption" and row.metric.startswith("node@")
    ]
    observed.append([int(row.metric.split("@", 1)[1]) for row in token_rows])
    observed.append(int(index[("mixedwrite-absorption", "token_nodes")].value))
    undecoded = sum(1 for row in token_rows if row.value == "undecoded")
    observed.append(checked(undecoded, len(token_rows)))

    span_detail = key_values(index[("locator", "stdcont_0_span")].detail)
    body_lo = int(span_detail["body_lo"])
    body_hi = int(span_detail["body_hi"])
    body_bytes_cell = int(span_detail["body_bytes"])

    shadows: list[Shadow] = []
    for rep_index in range(3):
        align_row = index[("shadow-waiver", f"rep{rep_index}_alignment")]
        align = key_values(align_row.detail)
        refs_row = index[("shadow-waiver", f"rep{rep_index}_refs")]
        refs = key_values(refs_row.value)
        territory_match = re.search(
            r"territory=\[(\d+),\s*(\d+)\)", refs_row.detail
        )
        if territory_match is None:
            raise ValueError(f"missing territory for rep{rep_index}")
        territory = (
            int(territory_match.group(1)),
            int(territory_match.group(2)),
        )
        tri = key_values(
            index[("shadow-waiver", f"rep{rep_index}_triangulation")].value
        )
        shadows.append(
            Shadow(
                walk=int(align["walk"]),
                pts=int(align["pts"]),
                missing=int(align["missing"]),
                flag=key_values(align_row.value)["pts_eq_pool_minus_missing"],
                max_ref=int(refs["max_ref"]),
                elem=int(refs["elem"]),
                distinct_refs=int(refs["distinct_refs"]),
                triangles=int(tri["triangles"]),
                degenerate=int(tri["degenerate"]),
                manifold=as_bool(tri["manifold"]),
                closed=as_bool(tri["closed"]),
                boundary_edges=int(tri["boundary_edges"]),
                territory=territory,
            )
        )

    observed.append(checked(body_bytes_cell, body_hi - body_lo))
    observed.append(body_bytes_cell)
    territory_starts = [shadow.territory[0] for shadow in shadows]
    territory_ends = [shadow.territory[1] for shadow in shadows]
    observed.append(checked(territory_starts, [rep.region_end for rep in reps]))
    observed.append(
        checked(
            territory_ends,
            [reps[1].node, reps[2].node, body_hi],
        )
    )
    observed.append(all(body_lo <= start < body_hi for start in starts))
    territories_total = sum(end - start for start, end in (s.territory for s in shadows))
    observed.append(territories_total)
    leftover = (body_hi - reps[0].region_end) - territories_total
    later_regions = sum(rep.region_end - rep.node for rep in reps[1:])
    observed.append(checked(leftover, later_regions))

    store_text = index[("store-export", "error_class")].detail
    composite_text = index[("composite-decode", "error_class")].detail

    def n_of_m(text: str) -> tuple[int, int]:
        match = re.search(r"(\d+) of (\d+) pool vertices are absent", text)
        if match is None:
            raise ValueError("missing N of M in raise text")
        return (int(match.group(1)), int(match.group(2)))

    store_nm = n_of_m(store_text)
    observed.append(store_nm)
    observed.append(n_of_m(composite_text))
    observed.append(store_text == composite_text)
    observed.append(checked(store_nm, (total_missing, global_distinct)))
    reps_match = re.search(
        r"\((\d+) law-decoded reps for (\d+) pool groups;", store_text
    )
    if reps_match is None:
        raise ValueError("missing reps/groups counts in raise text")
    observed.append((int(reps_match.group(1)), int(reps_match.group(2))))
    observed.append(
        (
            index[("store-export", "error_class")].value,
            index[("composite-decode", "error_class")].value,
        )
    )
    observed.append(index[("store-export", "verdict")].value)
    walk_match = re.search(
        r"at element (\d+) \(shape \d+ needs \d+ f32 words, "
        r"(\d+) left of the declared (\d+)\)",
        store_text,
    )
    if walk_match is None:
        raise ValueError("missing table-walk failure numbers")
    observed.append(tuple(int(walk_match.group(i)) for i in (1, 2, 3)))
    mult_match = re.search(r"payload\[start \+ 12\*(\d+)\]", store_text)
    sel_match = re.search(r"selects (\d+) of the (\d+) candidate starts", store_text)
    if mult_match is None or sel_match is None:
        raise ValueError("missing raw-array law numbers")
    multiplier = int(mult_match.group(1))
    observed.append((multiplier, int(sel_match.group(1)), int(sel_match.group(2))))
    observed.append(checked(multiplier, reps[0].elem))

    vertex_row = index[("mixedwrite-absorption", "rep0_missing_vertex")]
    vertex_detail = vertex_row.detail
    vertex_values = key_values(vertex_detail)
    walk_indices = bracket_ints(vertex_row.value, "pool_walk_indices")
    tol_best = float(vertex_values["tol_best_rel"])
    noise_match = re.search(r"NOISE_REL=([0-9.eE+-]+)", vertex_detail)
    if noise_match is None:
        raise ValueError("missing NOISE_REL in vertex detail")
    noise_rel = float(noise_match.group(1))
    occ_offsets = bracket_ints(vertex_detail, "occ_offsets")
    offset = occ_offsets[0]

    observed.append(walk_indices)
    observed.append(all(idx < counts[0] for idx in walk_indices))
    observed.append(round(tol_best / noise_rel, 2))
    observed.append(tol_best > noise_rel)
    observed.append(
        (
            int(vertex_values["vrec_occurrences_in_body"]),
            int(vertex_values["vrec_occurrences_in_file"]),
        )
    )
    observed.append(int(vertex_values["in_decoded_reps"]))
    observed.append(bracket_ints(vertex_detail, "in_other_pool_groups"))
    observed.append(body_lo <= offset < body_hi)
    offset_span = offset - starts[0]
    observed.append(offset_span)
    observed.append(offset_span % 15)
    observed.append(checked(offset_span // 15, walk_indices[0] + 1))

    observed.append(
        int(index[("pool-decoder", "vertex_records_in_body")].value) - walked
    )
    for shadow in shadows:
        observed.append(checked(shadow.max_ref, shadow.elem - 1))
        observed.append(checked(shadow.distinct_refs, shadow.elem))
        observed.append((shadow.walk, shadow.pts, shadow.missing))
        observed.append(shadow.flag)
    observed.append([shadow.triangles for shadow in shadows])
    observed.append(sum(shadow.triangles for shadow in shadows))
    observed.append([shadow.degenerate for shadow in shadows])
    observed.append([shadow.manifold for shadow in shadows])
    observed.append([shadow.closed for shadow in shadows])
    observed.append([shadow.boundary_edges for shadow in shadows])

    observed.append(
        (
            int(index[("mesh", "vertex_count")].value),
            int(index[("mesh", "triangle_count")].value),
        )
    )
    observed.append(
        (
            index[("mesh", "l2_status")].value,
            index[("mesh", "l2_failed_check")].value,
        )
    )
    observed.append(index[("full-export", "verdict")].value)
    fallback = key_values(index[("fallback", "surface_scan")].value)
    observed.append(all(int(value) == 0 for value in fallback.values()))
    return observed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--source", type=Path, default=SOURCE)
    args = parser.parse_args(argv)

    with args.source.open(newline="", encoding="utf-8") as handle:
        rows = [
            Row(
                stage=record["stage"],
                metric=record["metric"],
                value=record["value"],
                detail=record["detail"],
            )
            for record in csv.DictReader(handle)
        ]
    observed = derive(rows, args.source)
    if len(observed) != len(CLAIMED):
        raise ValueError(f"derived {len(observed)} values for {len(CLAIMED)} checks")

    matches = 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ["check_id", "category", "description", "dyn568_claimed", "observed", "result"]
        )
        for (check_id, category, description, claimed), value in zip(
            CLAIMED, observed
        ):
            rendered = fmt(value)
            result = "MATCH" if rendered == claimed else "MISMATCH"
            matches += result == "MATCH"
            writer.writerow([check_id, category, description, claimed, rendered, result])
    print(f"{matches}/{len(CLAIMED)} checks MATCH")
    return 0 if matches == len(CLAIMED) else 1


if __name__ == "__main__":
    sys.exit(main())
