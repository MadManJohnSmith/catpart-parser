#!/usr/bin/env python3
"""dyn-303: independent recount of the dyn-291 verdict on dyn-168 (PalmDown).

dyn-291 claims 88/88 MATCH for "1 of 93,518 pool vertices unabsorbed" in
PalmDown5motors2, computed from docs/evidence/data/dyn-168-palmdown-downstream.csv.
This script re-derives the figures from that CSV with its own parser (csv
module, positional rows, named-group regexes) and compares them with the
figures printed in the dyn-291 note (hard-coded below as CLAIMS). The dyn-291
script, checks CSV and aggregates are neither read nor imported.

Stdlib only; reads the committed CSV only (no corpus payload).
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
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-303-dyn291-recount-checks.csv"
HEADER = ["check_id", "category", "description", "claimed", "observed", "result"]
NOISE_REL = 1e-05


def load(path: Path) -> dict[tuple[str, str], tuple[str, str]]:
    table: dict[tuple[str, str], tuple[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        next(reader)
        for stage, metric, value, detail in reader:
            table[(stage, metric)] = (value, detail)
    return table


def ints(text: str) -> list[int]:
    return [int(token) for token in re.findall(r"-?\d+", text)]


def kv(text: str) -> dict[str, str]:
    return dict(re.findall(r"(\w+)=(\S+)", text))


def raise_ratio(text: str) -> tuple[int, int]:
    found = re.search(r"(\d+) of (\d+) pool vertices are absent", text)
    assert found is not None, "raise text lost its N of M clause"
    return int(found.group(1)), int(found.group(2))


def build(
    table: dict[tuple[str, str], tuple[str, str]], raw: bytes, n_rows: int
) -> list[tuple]:
    out: list[tuple] = []

    def add(category: str, description: str, claimed: object, observed: object) -> None:
        out.append((category, description, claimed, observed))

    value = lambda stage, metric: table[(stage, metric)][0]  # noqa: E731
    detail = lambda stage, metric: table[(stage, metric)][1]  # noqa: E731

    # source integrity
    add("source", "data rows", 42, n_rows)
    add("source", "keys unique (rows == keys)", True, n_rows == len(table))
    add("source", "stages present", 11, len({stage for stage, _ in table}))
    add(
        "source",
        "source CSV sha256",
        "3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183",
        hashlib.sha256(raw).hexdigest(),
    )
    add(
        "source",
        "corpus file sha256 cell",
        "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0",
        value("file", "sha256"),
    )

    # pool groups
    groups = [
        (int(a), int(b))
        for a, b in re.findall(
            r"@(\d+):count=(\d+)", detail("pool-decoder", "pool_groups")
        )
    ]
    starts = [a for a, _ in groups]
    counts = [b for _, b in groups]
    add(
        "pool",
        "declared pool_groups value",
        3,
        int(value("pool-decoder", "pool_groups")),
    )
    add("pool", "parsed group count", 3, len(groups))
    add("pool", "group counts", [64539, 14490, 14493], counts)
    add("pool", "walked vertices (sum of counts)", 93522, sum(counts))
    add(
        "pool",
        "walked equals pool_vertices cell",
        93522,
        int(value("pool-decoder", "pool_vertices")),
    )
    add("pool", "group starts strictly ascending", True, starts == sorted(set(starts)))
    distinct = int(value("mixedwrite-absorption", "distinct_pool_vertices"))
    flat = int(
        re.search(
            r"flat pool vertices (\d+)",
            detail("mixedwrite-absorption", "distinct_pool_vertices"),
        ).group(1)
    )
    add("pool", "global distinct", 93518, distinct)
    add("pool", "flat (with duplicates) equals walked", 93522, flat)
    add("pool", "walked - distinct (duplicate slots)", 4, sum(counts) - distinct)

    # per-rep decode
    reps = []
    for index in range(3):
        head, tail = table[("mixedwrite-absorption", f"rep{index}")]
        fields = kv(head)
        extra = kv(tail)
        reps.append(
            {
                "law": fields["law"],
                "elem": int(fields["elem"]),
                "pts": int(fields["pts"]),
                "distinct": int(fields["distinct"]),
                "missing": int(fields["missing"]),
                "group": int(re.search(r"group@(\d+)", tail).group(1)),
                "node": int(extra["node"]),
                "region_end": int(extra["region_end"]),
                "writes": int(extra["write_count"]),
            }
        )
    for index, rep in enumerate(reps):
        add(
            "rep",
            f"rep{index} group start equals pool group {index}",
            starts[index],
            rep["group"],
        )
        add(
            "rep",
            f"rep{index} distinct equals group count",
            counts[index],
            rep["distinct"],
        )
        add(
            "rep",
            f"rep{index} distinct - elem equals missing",
            rep["missing"],
            rep["distinct"] - rep["elem"],
        )
        add("rep", f"rep{index} pts equals elem", rep["elem"], rep["pts"])
        add("rep", f"rep{index} law", "flat", rep["law"])
        add(
            "rep",
            f"rep{index} region_end - node - 4*writes",
            48,
            rep["region_end"] - rep["node"] - 4 * rep["writes"],
        )
    add("rep", "missing per rep", [1, 0, 0], [rep["missing"] for rep in reps])
    add("rep", "elem per rep", [64538, 14490, 14493], [rep["elem"] for rep in reps])
    add("rep", "total missing", 1, sum(rep["missing"] for rep in reps))
    add(
        "rep",
        "sum of per-rep distinct - global distinct",
        4,
        sum(rep["distinct"] for rep in reps) - distinct,
    )
    add(
        "rep",
        "nodes strictly ascending",
        True,
        [rep["node"] for rep in reps] == sorted({rep["node"] for rep in reps}),
    )
    token_rows = sorted(
        metric
        for stage, metric in table
        if stage == "mixedwrite-absorption" and metric.startswith("node@")
    )
    add(
        "rep",
        "token node offsets",
        [213136390, 213136540, 213136690],
        [int(m.split("@")[1]) for m in token_rows],
    )
    add(
        "rep",
        "token_nodes value",
        6,
        int(value("mixedwrite-absorption", "token_nodes")),
    )
    add(
        "rep",
        "token node rows all undecoded",
        3,
        sum(table[("mixedwrite-absorption", m)][0] == "undecoded" for m in token_rows),
    )

    # spans and territories
    span = kv(detail("locator", "stdcont_0_span"))
    body_lo, body_hi = int(span["body_lo"]), int(span["body_hi"])
    add(
        "span",
        "body_bytes = body_hi - body_lo",
        int(span["body_bytes"]),
        body_hi - body_lo,
    )
    add("span", "body_bytes value", 24685851, body_hi - body_lo)
    territories = {}
    for index in range(3):
        refs = detail("shadow-waiver", f"rep{index}_refs")
        lo, hi = ints(re.search(r"territory=\[([^)]*)\)", refs).group(1))
        territories[index] = (lo, hi)
    add(
        "span",
        "territory starts equal rep region_end",
        [rep["region_end"] for rep in reps],
        [territories[i][0] for i in range(3)],
    )
    add(
        "span",
        "territory ends (rep0, rep1 at next node; rep2 at body_hi)",
        [reps[1]["node"], reps[2]["node"], body_hi],
        [territories[i][1] for i in range(3)],
    )
    add(
        "span",
        "pool starts inside body",
        True,
        all(body_lo <= s < body_hi for s in starts),
    )
    gaps = (reps[1]["region_end"] - reps[1]["node"]) + (
        reps[2]["region_end"] - reps[2]["node"]
    )
    covered = sum(hi - lo for lo, hi in territories.values())
    add("span", "territories total", 23562302, covered)
    add(
        "span",
        "(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes",
        gaps,
        (body_hi - reps[0]["region_end"]) - covered,
    )

    # fail-closed raise text
    store, composite = (
        detail("store-export", "error_class"),
        detail("composite-decode", "error_class"),
    )
    add("raise", "store-export N of M", (1, 93518), raise_ratio(store))
    add("raise", "composite-decode N of M", (1, 93518), raise_ratio(composite))
    add("raise", "store/composite raise texts identical", True, store == composite)
    add(
        "raise",
        "N of M agree with global distinct and missing",
        (sum(r["missing"] for r in reps), distinct),
        raise_ratio(store),
    )
    add(
        "raise",
        "reps decoded / pool groups in text",
        (3, 3),
        tuple(
            int(x)
            for x in re.search(
                r"\((\d+) law-decoded reps for (\d+) pool groups", store
            ).groups()
        ),
    )
    add(
        "raise",
        "error_class values",
        ("undecoded-variant", "undecoded-variant"),
        (
            value("store-export", "error_class"),
            value("composite-decode", "error_class"),
        ),
    )
    add("raise", "store-export verdict", "raised", value("store-export", "verdict"))
    walk = re.search(
        r"element (\d+) \(shape \d+ needs \d+ f32 words, (\d+) left of the declared (\d+)\)",
        store,
    )
    add(
        "raise",
        "table walk fails at element/words-left/declared",
        (109, 4, 194),
        tuple(int(x) for x in walk.groups()),
    )
    raw_law = re.search(
        r"12\*(\d+)\] == 0xFF selects (\d+) of the (\d+) candidate", store
    )
    add(
        "raise",
        "raw-array law multiplier / selected / candidates",
        (64538, 0, 9),
        tuple(int(x) for x in raw_law.groups()),
    )
    add("raise", "multiplier equals rep0 elem", reps[0]["elem"], int(raw_law.group(1)))

    # the missing vertex
    miss_fields = kv(detail("mixedwrite-absorption", "rep0_missing_vertex"))
    idx = ints(value("mixedwrite-absorption", "rep0_missing_vertex"))
    tol = float(miss_fields["tol_best_rel"])
    occ = ints(miss_fields["occ_offsets"])
    add("vertex", "missing walk indices", [64404], idx)
    add("vertex", "index below rep0 group count", True, 0 <= idx[0] < counts[0])
    add(
        "vertex",
        "tolerance multiple of NOISE_REL (2 dp)",
        2.15,
        round(tol / NOISE_REL, 2),
    )
    add("vertex", "tolerance above NOISE_REL", True, tol > NOISE_REL)
    add(
        "vertex",
        "occurrences in body / file",
        (1, 1),
        (
            int(miss_fields["vrec_occurrences_in_body"]),
            int(miss_fields["vrec_occurrences_in_file"]),
        ),
    )
    add("vertex", "hits in decoded reps", 0, int(miss_fields["in_decoded_reps"]))
    add(
        "vertex", "hits in other pool groups", "[]", miss_fields["in_other_pool_groups"]
    )
    add(
        "vertex",
        "record offset inside body",
        True,
        len(occ) == 1 and body_lo <= occ[0] < body_hi,
    )
    add("vertex", "record offset - group0 start", 966075, occ[0] - starts[0])
    add("vertex", "(offset - start) mod 15", 0, (occ[0] - starts[0]) % 15)
    add(
        "vertex",
        "(offset - start) / 15 equals walk index + 1",
        idx[0] + 1,
        (occ[0] - starts[0]) // 15,
    )
    add(
        "vertex",
        "vertex records in body - walked",
        8,
        int(value("pool-decoder", "vertex_records_in_body")) - sum(counts),
    )

    # shadow-waiver triangulation
    shadow = []
    for index in range(3):
        refs = kv(value("shadow-waiver", f"rep{index}_refs"))
        tri = kv(value("shadow-waiver", f"rep{index}_triangulation"))
        align = kv(
            value("shadow-waiver", f"rep{index}_alignment")
            + " "
            + detail("shadow-waiver", f"rep{index}_alignment")
        )
        shadow.append((refs, tri, align))
    for index, (refs, tri, align) in enumerate(shadow):
        add(
            "shadow",
            f"rep{index} max_ref = elem - 1",
            reps[index]["elem"] - 1,
            int(refs["max_ref"]),
        )
        add(
            "shadow",
            f"rep{index} distinct_refs = elem",
            reps[index]["elem"],
            int(refs["distinct_refs"]),
        )
        add(
            "shadow",
            f"rep{index} alignment walk/pts/missing",
            (counts[index], reps[index]["pts"], reps[index]["missing"]),
            (int(align["walk"]), int(align["pts"]), int(align["missing"])),
        )
        add(
            "shadow",
            f"rep{index} pts == walk - missing flag",
            False,
            align["pts_eq_pool_minus_missing"] == "True",
        )
    tri_per_rep = [int(tri["triangles"]) for _, tri, _ in shadow]
    add("shadow", "triangles per rep", [129208, 28992, 28997], tri_per_rep)
    add("shadow", "triangles total", 187197, sum(tri_per_rep))
    add(
        "shadow",
        "degenerate per rep",
        [1, 0, 0],
        [int(tri["degenerate"]) for _, tri, _ in shadow],
    )
    add(
        "shadow",
        "manifold per rep",
        [False, True, True],
        [tri["manifold"] == "True" for _, tri, _ in shadow],
    )
    add(
        "shadow",
        "closed per rep",
        [False, True, False],
        [tri["closed"] == "True" for _, tri, _ in shadow],
    )
    add(
        "shadow",
        "boundary edges per rep",
        [0, 0, 3],
        [int(tri["boundary_edges"]) for _, tri, _ in shadow],
    )

    # tail
    add(
        "tail",
        "mesh vertex / triangle counts",
        (0, 0),
        (int(value("mesh", "vertex_count")), int(value("mesh", "triangle_count"))),
    )
    add(
        "tail",
        "l2 status / failed check",
        ("fail", "empty-mesh"),
        (value("mesh", "l2_status"), value("mesh", "l2_failed_check")),
    )
    add("tail", "full-export verdict", "exported", value("full-export", "verdict"))
    add(
        "tail",
        "fallback census numeric fields all zero",
        True,
        all(int(v) == 0 for v in kv(value("fallback", "surface_scan")).values()),
    )
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    raw = SOURCE.read_bytes()
    table = load(SOURCE)
    n_rows = len(raw.decode("utf-8").splitlines()) - 1
    checks = build(table, raw, n_rows)
    rows = []
    for number, (category, description, claimed, observed) in enumerate(
        checks, start=1
    ):
        result = "MATCH" if claimed == observed else "MISMATCH"
        rows.append(
            [f"R{number:03d}", category, description, claimed, observed, result]
        )
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)
    matched = sum(row[-1] == "MATCH" for row in rows)
    print(f"{matched}/{len(rows)} checks MATCH")
    return 0 if matched == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
