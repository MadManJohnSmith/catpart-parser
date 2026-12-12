#!/usr/bin/env python3
"""Independent recount of dyn-151 from its committed source rows.

Ticket ``dyn-347-dyn151-recount-retry`` (retry of dyn-283, which produced
no work). Every dyn-151 headline is re-derived by counting and summing
rows in ``dyn-129-census.csv``, ``dyn-151-store-probes.csv`` (part rows)
and ``dyn-151-store-probes-blocks.csv`` (block rows). No aggregate from
dyn-151 feeds the derivation: the committed summary CSV is read only
afterwards, as the comparison target for its 30 rows, and the builder
``build_dyn151_store_probes.py`` is never imported.

The verdict rule is re-applied from the part numeric columns (pool,
vertex, node or bag evidence decides; a lone point run does not), as are
the strongest-evidence class and the per-block evidence text. Only
committed CSVs are read: no corpus payload, STEP, runtime JSONL or
held-out v2 data is opened, and no dyn-151 artifact is written. The
single output is ``docs/evidence/data/dyn-347-dyn151-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CENSUS = DATA / "dyn-129-census.csv"
PARTS = DATA / "dyn-151-store-probes.csv"
BLOCKS = DATA / "dyn-151-store-probes-blocks.csv"
SUMMARY = DATA / "dyn-151-store-probes-summary.csv"
OUT = DATA / "dyn-347-dyn151-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]

PINNED_SHA256 = {
    "dyn-129 census csv": "5ce6ddbabc5102fd3891123af3b9fe76f97beb4f6f42436a2be83251748c1309",
    "dyn-151 parts csv": "824436236521e7713ced84789c040f9e93793723c820264edf665ce3b599f277",
    "dyn-151 blocks csv": "5ee6893d55efa787acbc51f99b99d73535ecac1b3d5c9309e1f3581cf44bc0ac",
    "dyn-151 summary csv": "8a19872aba55a796893a64b15e8b354ec636e822550842d8d8c65fe764231098",
}
FRAME_DISPOSITIONS = ("no-e5-geometry", "store-ausente")
RECOVERABLE = "store-recuperable-con-evidencia"
PROBED = "probado-sin-geometria"
DECIDING = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
FAMILY = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
PALM_PATH = "model/PalmDown5motors2.CATPart"
BREP_PATH = (
    "sample/CAAProductStructure.edu/CNext/resources/graphic/"
    "CAAPstPrdProperties_Part.CATPart"
)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def num(row: dict[str, str], key: str) -> int:
    return int(row[key])


def strongest(part: dict[str, str]) -> str:
    if num(part, "pool_groups") > 0:
        return "pool"
    if num(part, "vrec_hits") > 0:
        return "vertex-records"
    if num(part, "node_records") > 0:
        return "topology"
    if num(part, "bag_tokens") > 0:
        return "bag-rep"
    if num(part, "point_run") >= 3:
        return "point-run"
    return "none"


def sources_of(part: dict[str, str]) -> str:
    found = []
    if num(part, "pool_groups") > 0:
        found.append("pool")
    if num(part, "vrec_hits") > 0:
        found.append("vrec")
    if num(part, "point_run") >= 3:
        found.append("points")
    if num(part, "node_records") > 0:
        found.append("nodes")
    if num(part, "bag_tokens") > 0:
        found.append("bag")
    return ";".join(found)


def block_text(block: dict[str, str]) -> str:
    found = []
    if num(block, "pool_groups"):
        found.append(f"pool:{block['pool_groups']}")
    if num(block, "vrec_hits"):
        found.append(f"vrec:{block['vrec_hits']}")
    if num(block, "point_run") >= 3:
        found.append(f"points:{block['point_run']}")
    if num(block, "node_records"):
        found.append(f"nodes:{block['node_records']}")
    if num(block, "bag_tokens"):
        found.append(f"bag:{block['bag_tokens']}")
    return ";".join(found)


def rebuilt_summary(
    parts: list[dict[str, str]], blocks: list[dict[str, str]]
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []

    def add(section: str, key: str, count: int, note: str = "") -> None:
        rows.append(
            {"section": section, "key": key, "count": str(count), "note": note}
        )

    add(
        "frame",
        "parts",
        len(parts),
        "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)",
    )
    for key, count in sorted(Counter(p["disposition"] for p in parts).items()):
        add("frame_disposition", key, count)
    for key, count in sorted(Counter(p["verdict"] for p in parts).items()):
        add("verdict", key, count)
    pairs = Counter((p["disposition"], p["verdict"]) for p in parts)
    for (disp, verdict), count in sorted(pairs.items()):
        add("disposition_verdict", f"{disp}|{verdict}", count)
    prim: Counter[str] = Counter()
    for part in parts:
        for tok in filter(None, part["evidence_sources"].split(";")):
            prim[tok] += 1
    for key, count in sorted(prim.items()):
        add("evidence_parts", key, count, "parts with this primitive")
    for key, count in sorted(Counter(p["evidence_class"] for p in parts).items()):
        add("evidence_class", key, count, "strongest evidence per part")
    for key, count in sorted(Counter(b["outcome"] for b in blocks).items()):
        add("block_outcome", key, count)
    located_family = Counter(
        b["container_family"] for b in blocks if b["outcome"] == "located"
    )
    for key, count in sorted(located_family.items()):
        add("located_container", key, count)
    add("block_total", "probed", len(blocks))
    for key in DECIDING:
        add("evidence_total", key, sum(num(p, key) for p in parts))
    add(
        "evidence_total",
        "point_run_max",
        max((num(p, "point_run") for p in parts), default=0),
    )
    return rows


def derive_checks() -> tuple[list[dict[str, str]], dict[str, int]]:
    census = read_rows(CENSUS)
    parts = read_rows(PARTS)
    blocks = read_rows(BLOCKS)
    summary = read_rows(SUMMARY)
    checks: list[dict[str, str]] = []

    def add(category: str, description: str, expected: object, observed: object) -> None:
        checks.append(
            {
                "check_id": f"C{len(checks) + 1:04d}",
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    def uniform(category: str, description: str, offenders: list[str]) -> None:
        observed = (
            "0 offenders"
            if not offenders
            else f"{len(offenders)} offenders: {'; '.join(offenders[:3])}"
        )
        add(category, description, "0 offenders", observed)

    paths = {
        "dyn-129 census csv": CENSUS,
        "dyn-151 parts csv": PARTS,
        "dyn-151 blocks csv": BLOCKS,
        "dyn-151 summary csv": SUMMARY,
    }
    for label, pinned in PINNED_SHA256.items():
        add("file_hash", f"{label} sha256", pinned, digest(paths[label]))

    frame = [r for r in census if r["disposition"] in FRAME_DISPOSITIONS]
    add("frame", "frame parts", 46, len(frame))
    add("frame", "frame no-e5-geometry", 21,
        sum(1 for r in frame if r["disposition"] == "no-e5-geometry"))
    add("frame", "frame store-ausente", 25,
        sum(1 for r in frame if r["disposition"] == "store-ausente"))
    add("frame", "frame unique sha256", len(frame), len({r["sha256"] for r in frame}))
    add("frame", "frame sha256 ascending", "yes",
        "yes" if [r["sha256"] for r in frame] == sorted(r["sha256"] for r in frame) else "no")
    add("frame", "parts sha256 equals frame set", "yes",
        "yes" if {p["sha256"] for p in parts} == {r["sha256"] for r in frame} else "no")
    add("frame", "parts sha256 ascending in file order", "yes",
        "yes" if [p["sha256"] for p in parts] == sorted(p["sha256"] for p in parts) else "no")
    add("frame", "sample_rank sequence", "0..45",
        "0..45" if [num(p, "sample_rank") for p in parts] == list(range(46)) else "other")
    add("frame", "frame rows with split dev", len(frame),
        sum(1 for r in frame if r["split"] == "dev"))

    by_sha = {r["sha256"]: r for r in census}
    field_bad = []
    for part in parts:
        crow = by_sha.get(part["sha256"])
        if crow is None:
            field_bad.append(part["path"])
            continue
        for field in ("path", "disposition", "error_class", "kind", "split"):
            if part[field] != crow[field]:
                field_bad.append(f"{part['path']}:{field}")
    uniform("frame", "part fields match census row", field_bad)

    sa = [r for r in frame if r["disposition"] == "store-ausente"]
    add("frame", "store-ausente with E5 records and no linked body (corrected note)", 5,
        sum(1 for r in sa if num(r, "e5_records") > 0 and num(r, "e5_linked_bodies") == 0))
    add("frame", "store-ausente with a linked E5 body", 0,
        sum(1 for r in sa if num(r, "e5_linked_bodies") > 0))
    add("frame", "no-e5-geometry rows with zero E5 records", 21,
        sum(1 for r in frame
            if r["disposition"] == "no-e5-geometry" and num(r, "e5_records") == 0))

    verdicts = Counter(p["verdict"] for p in parts)
    add("verdict", "store-recuperable-con-evidencia parts", 30, verdicts[RECOVERABLE])
    add("verdict", "probado-sin-geometria parts", 16, verdicts[PROBED])
    add("verdict", "verdict labels present", 2, len(verdicts))
    pairs = Counter((p["disposition"], p["verdict"]) for p in parts)
    add("verdict", "no-e5-geometry recoverable", 18, pairs[("no-e5-geometry", RECOVERABLE)])
    add("verdict", "no-e5-geometry probado", 3, pairs[("no-e5-geometry", PROBED)])
    add("verdict", "store-ausente recoverable", 12, pairs[("store-ausente", RECOVERABLE)])
    add("verdict", "store-ausente probado", 13, pairs[("store-ausente", PROBED)])

    verdict_bad, class_bad, source_bad = [], [], []
    for part in parts:
        derived_verdict = (
            RECOVERABLE if any(num(part, k) > 0 for k in DECIDING) else PROBED
        )
        if part["verdict"] != derived_verdict:
            verdict_bad.append(part["path"])
        if part["evidence_class"] != strongest(part):
            class_bad.append(part["path"])
        if part["evidence_sources"] != sources_of(part):
            source_bad.append(part["path"])
    uniform("verdict", "verdict recomputed from deciding primitives", verdict_bad)
    uniform("evidence_class", "evidence_class recomputed from part totals", class_bad)
    uniform("evidence_class", "evidence_sources recomputed from part totals", source_bad)

    classes = Counter(p["evidence_class"] for p in parts)
    for label, expected in (
        ("pool", 1), ("vertex-records", 7), ("topology", 20),
        ("bag-rep", 2), ("point-run", 5), ("none", 11),
    ):
        add("evidence_class", f"strongest class {label}", expected, classes[label])
    add("evidence_class", "evidence classes sum to frame", 46, sum(classes.values()))

    def parts_with(key: str, minimum: int = 1) -> int:
        return sum(1 for p in parts if num(p, key) >= minimum)

    add("evidence_total", "parts with pool primitive", 1, parts_with("pool_groups"))
    add("evidence_total", "parts with vertex-record primitive", 8, parts_with("vrec_hits"))
    add("evidence_total", "parts with node-record primitive", 28, parts_with("node_records"))
    add("evidence_total", "parts with point-run primitive (>=3)", 22, parts_with("point_run", 3))
    add("evidence_total", "parts with bag-rep primitive", 3, parts_with("bag_tokens"))
    for key, expected in (
        ("pool_groups", 3), ("vrec_hits", 98744),
        ("node_records", 1077), ("bag_tokens", 72),
    ):
        add("evidence_total", f"{key} part-union total", expected,
            sum(num(p, key) for p in parts))
    add("evidence_total", "point_run max over parts", 9305,
        max(num(p, "point_run") for p in parts))

    outcomes = Counter(b["outcome"] for b in blocks)
    located = [b for b in blocks if b["outcome"] == "located"]
    add("block", "block rows", 439, len(blocks))
    add("block", "located blocks", 23, len(located))
    add("block", "blocks without a store (none)", 416, outcomes["none"])
    add("block", "malformed blocks", 0, outcomes["malformed"])
    add("block", "part spans_malformed sum", 0, sum(num(p, "spans_malformed") for p in parts))
    add("block", "located CATStdCont", 22,
        sum(1 for b in located if b["block_name"] == "CATStdCont"))
    add("block", "located CATBRepModeContainer", 1,
        sum(1 for b in located if b["block_name"] == "CATBRepModeContainer"))
    add("block", "located CATStdCont shipped", 21,
        sum(1 for b in located
            if b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped"))
    add("block", "located CATStdCont padded", 1,
        sum(1 for b in located
            if b["block_name"] == "CATStdCont" and b["tail_law"] == "padded"))
    add("block", "located CATBRepModeContainer padded", 1,
        sum(1 for b in located
            if b["block_name"] == "CATBRepModeContainer" and b["tail_law"] == "padded"))
    add("block", "parts with a CATSeeBodyCont block", 43,
        len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
    add("block", "parts with a CATXDocLinkCont block", 3,
        len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
    add("block", "located CATSeeBodyCont stores", 0,
        sum(1 for b in located if b["block_name"] == "CATSeeBodyCont"))
    add("block", "located CATXDocLinkCont stores", 0,
        sum(1 for b in located if b["block_name"] == "CATXDocLinkCont"))
    add("block", "located blocks elsewhere (other names)", 0,
        sum(1 for b in located
            if b["block_name"] not in ("CATStdCont", "CATBRepModeContainer")))

    blocks_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    located_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for block in blocks:
        blocks_by_part[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_by_part[block["sha256"]].append(block)

    count_bad, names_bad, family_bad = [], [], []
    bounds_bad, text_bad, bodysize_bad = [], [], []
    for part in parts:
        mine = blocks_by_part.get(part["sha256"], [])
        if len(mine) != num(part, "n_blocks") or len(mine) != num(part, "blocks_probed"):
            count_bad.append(part["path"])
            continue
        if Counter(b["block_name"] for b in mine) != Counter(part["block_names"].split(";")):
            names_bad.append(part["path"])
        for block in mine:
            tag = f"{part['path']}:{block['block_start']}"
            if block["container_family"] != FAMILY.get(
                block["block_name"], "other-container"
            ):
                family_bad.append(tag)
            if block_text(block) != block["evidence"]:
                text_bad.append(tag)
            if block["outcome"] == "located":
                lo, hi = num(block, "body_lo"), num(block, "body_hi")
                start = num(block, "block_start")
                if not start <= lo < hi <= start + num(block, "region_bytes"):
                    bounds_bad.append(tag)
                if num(block, "body_bytes") != hi - lo:
                    bodysize_bad.append(tag)
    uniform("cross_consistency", "part block count equals block rows", count_bad)
    uniform("cross_consistency", "part block_names equals block rows", names_bad)
    uniform("cross_consistency", "block container_family mapping", family_bad)
    uniform("cross_consistency", "located body interval inside block region", bounds_bad)
    uniform("cross_consistency", "block evidence text from numeric cells", text_bad)
    uniform("cross_consistency", "block body_bytes equals body_hi-body_lo", bodysize_bad)
    add("cross_consistency", "block sha256 keys outside parts", 0,
        len({b["sha256"] for b in blocks} - {p["sha256"] for p in parts}))
    keys = [(b["sha256"], b["block_start"]) for b in blocks]
    add("cross_consistency", "duplicate (sha256, block_start) block keys", 0,
        len(keys) - len(set(keys)))

    span_bad = []
    for part in parts:
        expected_spans = (
            len(located_by_part.get(part["sha256"], []))
            + num(part, "self_named_spans")
            + num(part, "outer_tail_shipped")
            + num(part, "outer_tail_trimmed")
        )
        if expected_spans != num(part, "spans_located"):
            span_bad.append(part["path"])
    uniform("cross_consistency", "spans_located equals located+self-named+outer", span_bad)
    add("span", "parts carrying a self-named span", 25,
        sum(1 for p in parts if num(p, "self_named_spans") > 0))
    add("span", "self-named spans total", 26,
        sum(num(p, "self_named_spans") for p in parts))
    add("span", "outer wrapper shipped parts", 22,
        sum(num(p, "outer_tail_shipped") for p in parts))
    add("span", "outer wrapper trimmed parts", 24,
        sum(num(p, "outer_tail_trimmed") for p in parts))
    add("span", "spans_located total over parts", 95,
        sum(num(p, "spans_located") for p in parts))

    overlap_bad, below_bad = [], []
    for part in parts:
        spans = sorted(
            (num(b, "body_lo"), num(b, "body_hi"))
            for b in located_by_part.get(part["sha256"], [])
        )
        if any(prev[1] > cur[0] for prev, cur in zip(spans, spans[1:])):
            overlap_bad.append(part["path"])
        for key in DECIDING:
            block_sum = sum(num(b, key) for b in located_by_part.get(part["sha256"], []))
            if num(part, key) < block_sum:
                below_bad.append(f"{part['path']}:{key}")
        block_peak = max(
            (num(b, "point_run") for b in located_by_part.get(part["sha256"], [])),
            default=0,
        )
        if num(part, "point_run") < block_peak:
            below_bad.append(f"{part['path']}:point_run")
    uniform("union", "located block spans disjoint per part", overlap_bad)
    uniform("union", "part union totals at least located-block sums", below_bad)

    with_located = {b["sha256"] for b in located}
    add("union", "parts with a located block", 23, len(with_located))
    add("union", "parts with more than one located block", 0,
        sum(1 for v in located_by_part.values() if len(v) > 1))
    add("union", "recoverable parts without a located block", 7,
        sum(1 for p in parts
            if p["sha256"] not in with_located and p["verdict"] == RECOVERABLE))
    add("union", "probado parts without a located block", 16,
        sum(1 for p in parts
            if p["sha256"] not in with_located and p["verdict"] == PROBED))
    uniform(
        "union",
        "recoverable parts without located block are outer:trimmed only",
        [p["path"] for p in parts
         if p["sha256"] not in with_located and p["verdict"] == RECOVERABLE
         and p["located_sources"] != "outer:trimmed"],
    )
    none_parts = [p for p in parts if p["evidence_class"] == "none"]
    add("union", "no-evidence (none) parts", 11, len(none_parts))
    uniform(
        "union",
        "no-evidence parts are outer:trimmed only",
        [p["path"] for p in none_parts
         if p["located_sources"] != "outer:trimmed" or num(p, "spans_located") != 1],
    )
    for key, expected in (
        ("pool_groups", 3), ("vrec_hits", 93594),
        ("node_records", 1027), ("bag_tokens", 0),
    ):
        add("union", f"located-block sum {key}", expected,
            sum(num(b, key) for b in located))
    add("union", "located-block point_run max", 9305,
        max((num(b, "point_run") for b in blocks), default=0))

    palm = next((p for p in parts if p["path"] == PALM_PATH), None)
    add("palmdown", "PalmDown5motors2 in frame", "yes", "yes" if palm else "no")
    if palm is not None:
        palm_block = next(
            (b for b in located_by_part.get(palm["sha256"], [])
             if b["block_name"] == "CATStdCont"),
            None,
        )
        add("palmdown", "PalmDown5motors2 disposition", "no-e5-geometry", palm["disposition"])
        add("palmdown", "PalmDown5motors2 census failed_check", "empty-mesh",
            by_sha[palm["sha256"]]["failed_check"])
        add("palmdown", "PalmDown5motors2 census e5_records", 0,
            num(by_sha[palm["sha256"]], "e5_records"))
        add("palmdown", "PalmDown5motors2 verdict", RECOVERABLE, palm["verdict"])
        add("palmdown", "PalmDown5motors2 has located CATStdCont", "yes",
            "yes" if palm_block else "no")
        if palm_block is not None:
            add("palmdown", "PalmDown5motors2 tail law", "shipped", palm_block["tail_law"])
            add("palmdown", "PalmDown5motors2 block pool_groups", 3, num(palm_block, "pool_groups"))
            add("palmdown", "PalmDown5motors2 block vrec_hits", 93530, num(palm_block, "vrec_hits"))
            add("palmdown", "PalmDown5motors2 block node_records", 33, num(palm_block, "node_records"))
            add("palmdown", "PalmDown5motors2 block point_run", 9305, num(palm_block, "point_run"))
        add("palmdown", "PalmDown5motors2 union pool_groups", 3, num(palm, "pool_groups"))
        add("palmdown", "PalmDown5motors2 union vrec_hits", 98648, num(palm, "vrec_hits"))
        add("palmdown", "PalmDown5motors2 union node_records", 33, num(palm, "node_records"))
        add("palmdown", "PalmDown5motors2 union point_run", 9305, num(palm, "point_run"))
        if palm_block is not None:
            add("palmdown", "PalmDown5motors2 block-to-union vrec delta", 5118,
                num(palm, "vrec_hits") - num(palm_block, "vrec_hits"))

    point_only = [p for p in parts if p["evidence_class"] == "point-run"]
    add("note_prose", "point-run-only parts", 5, len(point_only))
    add("note_prose", "point-run-only parts stay probado", 5,
        sum(1 for p in point_only if p["verdict"] == PROBED))
    peak = max(point_only, key=lambda p: num(p, "point_run"))
    add("note_prose", "point-run-only max run", 93, num(peak, "point_run"))
    add("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
        "yes", "yes" if "CAAMaiUdfForMfgHoleInstance" in peak["path"] else "no")

    bag_only = [p for p in parts if p["evidence_class"] == "bag-rep"]
    add("note_prose", "bag-rep-only parts", 2, len(bag_only))
    add("note_prose", "bag-rep-only basenames", "CAAGsiCreateJoinSurface.CATPart,Cube.CATPart",
        ",".join(sorted(p["path"].split("/")[-1] for p in bag_only)))

    wt = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    add("note_prose", "WT15x54/WT18x179.5 parts", 5, len(wt))
    uniform(
        "note_prose",
        "WT family: vrec>0, node_records=13, pool=0",
        [p["path"] for p in wt
         if num(p, "vrec_hits") == 0 or num(p, "node_records") != 13
         or num(p, "pool_groups") != 0],
    )

    non_std = [b for b in located if b["block_name"] != "CATStdCont"]
    add("note_prose", "non-CATStdCont located blocks", 1, len(non_std))
    if non_std:
        add("note_prose", "non-CATStdCont block name", "CATBRepModeContainer",
            non_std[0]["block_name"])
        add("note_prose", "non-CATStdCont part path", BREP_PATH, non_std[0]["path"])
        add("note_prose", "non-CATStdCont tail law", "padded", non_std[0]["tail_law"])
        add("note_prose", "non-CATStdCont node_records", 8, num(non_std[0], "node_records"))
        add("note_prose", "non-CATStdCont pool and vrec both zero", "yes",
            "yes" if num(non_std[0], "pool_groups") == 0
            and num(non_std[0], "vrec_hits") == 0 else "no")

    add("summary", "committed summary rows", 30, len(summary))
    add("summary", "summary header", "section,key,count,note",
        ",".join(summary[0].keys()) if summary else "")
    rebuilt = rebuilt_summary(parts, blocks)
    add("summary", "rebuilt summary rows", len(summary), len(rebuilt))
    mismatched = 0
    for index, row in enumerate(summary):
        other = rebuilt[index] if index < len(rebuilt) else {}
        expected_text = f"{row['count']}|{row['note']}"
        observed_text = f"{other.get('count', '<missing>')}|{other.get('note', '<missing>')}"
        add("summary", f"summary row {row['section']}|{row['key']}",
            expected_text, observed_text)
        mismatched += expected_text != observed_text
    add("summary", "summary rows not reproduced", 0, mismatched)

    totals = {
        "parts": len(parts),
        "recoverable": verdicts[RECOVERABLE],
        "probado": verdicts[PROBED],
        "blocks": len(blocks),
        "located": len(located),
    }
    return checks, totals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="recompute in memory and compare with committed --out")
    args = parser.parse_args()

    records, totals = derive_checks()
    mismatches = [r for r in records if r["result"] != "MATCH"]
    if args.check:
        committed = read_rows(args.out)
        if committed != records:
            print(f"check: committed {args.out} differs from recomputation",
                  file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(
        f"checks={len(records)} matches={len(records) - len(mismatches)} "
        f"mismatches={len(mismatches)}"
    )
    print(
        f"parts={totals['parts']} recoverable={totals['recoverable']} "
        f"probado={totals['probado']} blocks={totals['blocks']} "
        f"located={totals['located']}"
    )
    for row in mismatches:
        print(f"MISMATCH {row['check_id']} {row['category']}: "
              f"{row['description']} expected={row['expected']} "
              f"observed={row['observed']}", file=sys.stderr)
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
