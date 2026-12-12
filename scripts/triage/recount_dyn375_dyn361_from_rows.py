#!/usr/bin/env python3
"""dyn-375: second-order recount of dyn-361, re-derived from source rows.

Ticket ``dyn-375-dyn361-recount``. Every figure dyn-361 claimed for
dyn-347 / dyn-151 (151 checks, 30/46 recoverable, 16 probed, 439 blocks,
23 located, 0 malformed) is recomputed here by counting and summing rows
in ``dyn-129-census.csv`` and in the dyn-151 part/block CSVs. No dyn-361
aggregate feeds any ``observed`` value: the dyn-361 checks CSV (read from
``origin/fleet/dyn-361-dyn347-recount`` because that PR had not merged;
its sha256 ``bb1be79c...`` is byte-identical to the dyn-347 checks CSV
already on ``main``, which this script falls back to until dyn-361
merges) supplies only the ``expected`` side of each check. The dyn-151
summary is rebuilt from part/block rows -- verdicts, evidence classes
and primitive tallies all re-applied from the numeric columns -- and
compared afterwards; the builder script is never imported.

Only committed CSVs under ``docs/evidence/data`` are read: no corpus
payload, STEP, runtime JSONL or held-out v2 data. The single output is
``docs/evidence/data/dyn-375-dyn361-recount-checks.csv`` (build by
default, ``--check`` verifies it in memory).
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
OUT = DATA / "dyn-375-dyn361-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]

# dyn-361's published checks-CSV digest; used only to anchor the expected side.
REFERENCE_SHA256 = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
REFERENCE_CANDIDATES = (
    DATA / "dyn-361-dyn347-recount-checks.csv",
    DATA / "dyn-347-dyn151-recount-checks.csv",
)
FRAME_DISPOSITIONS = frozenset({"store-ausente", "no-e5-geometry"})
RECOVERABLE = "store-recuperable-con-evidencia"
PROBED = "probado-sin-geometria"
DECIDING_FIELDS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
CONTAINER_FAMILY = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
PALM_PATH = "model/PalmDown5motors2.CATPart"
BREP_PATH = (
    "sample/CAAProductStructure.edu/CNext/resources/graphic/"
    "CAAPstPrdProperties_Part.CATPart"
)


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def integer(row: dict[str, str], column: str) -> int:
    return int(row[column])


def classify_part(part: dict[str, str]) -> str:
    if integer(part, "pool_groups") > 0:
        return "pool"
    if integer(part, "vrec_hits") > 0:
        return "vertex-records"
    if integer(part, "node_records") > 0:
        return "topology"
    if integer(part, "bag_tokens") > 0:
        return "bag-rep"
    if integer(part, "point_run") >= 3:
        return "point-run"
    return "none"


def primitive_tokens(part: dict[str, str]) -> list[str]:
    tokens = []
    if integer(part, "pool_groups") > 0:
        tokens.append("pool")
    if integer(part, "vrec_hits") > 0:
        tokens.append("vrec")
    if integer(part, "point_run") >= 3:
        tokens.append("points")
    if integer(part, "node_records") > 0:
        tokens.append("nodes")
    if integer(part, "bag_tokens") > 0:
        tokens.append("bag")
    return tokens


def block_evidence_text(block: dict[str, str]) -> str:
    parts = []
    if integer(block, "pool_groups"):
        parts.append(f"pool:{block['pool_groups']}")
    if integer(block, "vrec_hits"):
        parts.append(f"vrec:{block['vrec_hits']}")
    if integer(block, "point_run") >= 3:
        parts.append(f"points:{block['point_run']}")
    if integer(block, "node_records"):
        parts.append(f"nodes:{block['node_records']}")
    if integer(block, "bag_tokens"):
        parts.append(f"bag:{block['bag_tokens']}")
    return ";".join(parts)


def load_reference() -> list[dict[str, str]]:
    for candidate in REFERENCE_CANDIDATES:
        if candidate.exists():
            if file_sha256(candidate) != REFERENCE_SHA256:
                raise SystemExit(f"reference checks CSV sha256 mismatch: {candidate}")
            return load_rows(candidate)
    raise SystemExit("no dyn-361/dyn-347 reference checks CSV found")


def compute_observed() -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    census = load_rows(CENSUS)
    parts = load_rows(PARTS)
    blocks = load_rows(BLOCKS)
    summary = load_rows(SUMMARY)
    observed: dict[tuple[str, str], str] = {}

    def put(category: str, description: str, value: object) -> None:
        observed[(category, description)] = str(value)

    def put_uniform(category: str, description: str, offenders: list[str]) -> None:
        text = (
            "0 offenders"
            if not offenders
            else f"{len(offenders)} offenders: {'; '.join(offenders[:3])}"
        )
        put(category, description, text)

    for label, path in (
        ("dyn-129 census csv", CENSUS),
        ("dyn-151 parts csv", PARTS),
        ("dyn-151 blocks csv", BLOCKS),
        ("dyn-151 summary csv", SUMMARY),
    ):
        put("file_hash", f"{label} sha256", file_sha256(path))

    frame = [r for r in census if r["disposition"] in FRAME_DISPOSITIONS]
    frame_sha = [r["sha256"] for r in frame]
    part_sha = [p["sha256"] for p in parts]
    put("frame", "frame parts", len(frame))
    put("frame", "frame no-e5-geometry",
        sum(1 for r in frame if r["disposition"] == "no-e5-geometry"))
    put("frame", "frame store-ausente",
        sum(1 for r in frame if r["disposition"] == "store-ausente"))
    put("frame", "frame unique sha256", len(set(frame_sha)))
    put("frame", "frame sha256 ascending", "yes" if frame_sha == sorted(frame_sha) else "no")
    put("frame", "parts sha256 equals frame set",
        "yes" if set(part_sha) == set(frame_sha) else "no")
    put("frame", "parts sha256 ascending in file order",
        "yes" if part_sha == sorted(part_sha) else "no")
    put("frame", "sample_rank sequence",
        "0..45" if [integer(p, "sample_rank") for p in parts] == list(range(46)) else "other")
    put("frame", "frame rows with split dev",
        sum(1 for r in frame if r["split"] == "dev"))

    census_by_sha = {r["sha256"]: r for r in census}
    field_offenders = []
    for part in parts:
        crow = census_by_sha.get(part["sha256"])
        if crow is None:
            field_offenders.append(part["path"])
            continue
        for field in ("path", "disposition", "error_class", "kind", "split"):
            if part[field] != crow[field]:
                field_offenders.append(f"{part['path']}:{field}")
    put_uniform("frame", "part fields match census row", field_offenders)

    absent = [r for r in frame if r["disposition"] == "store-ausente"]
    put("frame", "store-ausente with E5 records and no linked body (corrected note)",
        sum(1 for r in absent
            if integer(r, "e5_records") > 0 and integer(r, "e5_linked_bodies") == 0))
    put("frame", "store-ausente with a linked E5 body",
        sum(1 for r in absent if integer(r, "e5_linked_bodies") > 0))
    put("frame", "no-e5-geometry rows with zero E5 records",
        sum(1 for r in frame
            if r["disposition"] == "no-e5-geometry" and integer(r, "e5_records") == 0))

    verdict_tally = Counter(p["verdict"] for p in parts)
    pair_tally = Counter((p["disposition"], p["verdict"]) for p in parts)
    put("verdict", "store-recuperable-con-evidencia parts", verdict_tally[RECOVERABLE])
    put("verdict", "probado-sin-geometria parts", verdict_tally[PROBED])
    put("verdict", "verdict labels present", len(verdict_tally))
    put("verdict", "no-e5-geometry recoverable", pair_tally[("no-e5-geometry", RECOVERABLE)])
    put("verdict", "no-e5-geometry probado", pair_tally[("no-e5-geometry", PROBED)])
    put("verdict", "store-ausente recoverable", pair_tally[("store-ausente", RECOVERABLE)])
    put("verdict", "store-ausente probado", pair_tally[("store-ausente", PROBED)])

    recomputed_verdict: dict[str, str] = {}
    recomputed_class: dict[str, str] = {}
    verdict_offenders: list[str] = []
    class_offenders: list[str] = []
    source_offenders: list[str] = []
    for part in parts:
        verdict = (
            RECOVERABLE
            if any(integer(part, k) > 0 for k in DECIDING_FIELDS)
            else PROBED
        )
        recomputed_verdict[part["sha256"]] = verdict
        recomputed_class[part["sha256"]] = classify_part(part)
        if part["verdict"] != verdict:
            verdict_offenders.append(part["path"])
        if part["evidence_class"] != recomputed_class[part["sha256"]]:
            class_offenders.append(part["path"])
        if part["evidence_sources"] != ";".join(primitive_tokens(part)):
            source_offenders.append(part["path"])
    put_uniform("verdict", "verdict recomputed from deciding primitives", verdict_offenders)
    put_uniform("evidence_class", "evidence_class recomputed from part totals", class_offenders)
    put_uniform("evidence_class", "evidence_sources recomputed from part totals", source_offenders)

    class_tally = Counter(recomputed_class[p["sha256"]] for p in parts)
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        put("evidence_class", f"strongest class {label}", class_tally[label])
    put("evidence_class", "evidence classes sum to frame", sum(class_tally.values()))

    def parts_with(column: str, minimum: int = 1) -> int:
        return sum(1 for p in parts if integer(p, column) >= minimum)

    put("evidence_total", "parts with pool primitive", parts_with("pool_groups"))
    put("evidence_total", "parts with vertex-record primitive", parts_with("vrec_hits"))
    put("evidence_total", "parts with node-record primitive", parts_with("node_records"))
    put("evidence_total", "parts with point-run primitive (>=3)", parts_with("point_run", 3))
    put("evidence_total", "parts with bag-rep primitive", parts_with("bag_tokens"))
    for column in DECIDING_FIELDS:
        put("evidence_total", f"{column} part-union total",
            sum(integer(p, column) for p in parts))
    put("evidence_total", "point_run max over parts",
        max(integer(p, "point_run") for p in parts))

    outcome_tally = Counter(b["outcome"] for b in blocks)
    located = [b for b in blocks if b["outcome"] == "located"]
    put("block", "block rows", len(blocks))
    put("block", "located blocks", len(located))
    put("block", "blocks without a store (none)", outcome_tally["none"])
    put("block", "malformed blocks", outcome_tally["malformed"])
    put("block", "part spans_malformed sum",
        sum(integer(p, "spans_malformed") for p in parts))
    put("block", "located CATStdCont",
        sum(1 for b in located if b["block_name"] == "CATStdCont"))
    put("block", "located CATBRepModeContainer",
        sum(1 for b in located if b["block_name"] == "CATBRepModeContainer"))
    put("block", "located CATStdCont shipped",
        sum(1 for b in located
            if b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped"))
    put("block", "located CATStdCont padded",
        sum(1 for b in located
            if b["block_name"] == "CATStdCont" and b["tail_law"] == "padded"))
    put("block", "located CATBRepModeContainer padded",
        sum(1 for b in located
            if b["block_name"] == "CATBRepModeContainer" and b["tail_law"] == "padded"))
    put("block", "parts with a CATSeeBodyCont block",
        len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
    put("block", "parts with a CATXDocLinkCont block",
        len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
    put("block", "located CATSeeBodyCont stores",
        sum(1 for b in located if b["block_name"] == "CATSeeBodyCont"))
    put("block", "located CATXDocLinkCont stores",
        sum(1 for b in located if b["block_name"] == "CATXDocLinkCont"))
    put("block", "located blocks elsewhere (other names)",
        sum(1 for b in located
            if b["block_name"] not in ("CATStdCont", "CATBRepModeContainer")))

    blocks_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    located_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for block in blocks:
        blocks_by_part[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_by_part[block["sha256"]].append(block)

    count_offenders: list[str] = []
    names_offenders: list[str] = []
    family_offenders: list[str] = []
    bounds_offenders: list[str] = []
    text_offenders: list[str] = []
    size_offenders: list[str] = []
    for part in parts:
        mine = blocks_by_part.get(part["sha256"], [])
        if len(mine) != integer(part, "n_blocks") or len(mine) != integer(part, "blocks_probed"):
            count_offenders.append(part["path"])
            continue
        if Counter(b["block_name"] for b in mine) != Counter(part["block_names"].split(";")):
            names_offenders.append(part["path"])
        for block in mine:
            tag = f"{part['path']}:{block['block_start']}"
            expected_family = CONTAINER_FAMILY.get(block["block_name"], "other-container")
            if block["container_family"] != expected_family:
                family_offenders.append(tag)
            if block_evidence_text(block) != block["evidence"]:
                text_offenders.append(tag)
            if block["outcome"] == "located":
                lo, hi = integer(block, "body_lo"), integer(block, "body_hi")
                start = integer(block, "block_start")
                if not start <= lo < hi <= start + integer(block, "region_bytes"):
                    bounds_offenders.append(tag)
                if integer(block, "body_bytes") != hi - lo:
                    size_offenders.append(tag)
    put_uniform("cross_consistency", "part block count equals block rows", count_offenders)
    put_uniform("cross_consistency", "part block_names equals block rows", names_offenders)
    put_uniform("cross_consistency", "block container_family mapping", family_offenders)
    put_uniform("cross_consistency", "located body interval inside block region", bounds_offenders)
    put_uniform("cross_consistency", "block evidence text from numeric cells", text_offenders)
    put_uniform("cross_consistency", "block body_bytes equals body_hi-body_lo", size_offenders)
    put("cross_consistency", "block sha256 keys outside parts",
        len({b["sha256"] for b in blocks} - set(part_sha)))
    block_keys = [(b["sha256"], b["block_start"]) for b in blocks]
    put("cross_consistency", "duplicate (sha256, block_start) block keys",
        len(block_keys) - len(set(block_keys)))

    span_offenders = []
    for part in parts:
        expected_spans = (
            len(located_by_part.get(part["sha256"], []))
            + integer(part, "self_named_spans")
            + integer(part, "outer_tail_shipped")
            + integer(part, "outer_tail_trimmed")
        )
        if expected_spans != integer(part, "spans_located"):
            span_offenders.append(part["path"])
    put_uniform("cross_consistency", "spans_located equals located+self-named+outer", span_offenders)
    put("span", "parts carrying a self-named span",
        sum(1 for p in parts if integer(p, "self_named_spans") > 0))
    put("span", "self-named spans total", sum(integer(p, "self_named_spans") for p in parts))
    put("span", "outer wrapper shipped parts", sum(integer(p, "outer_tail_shipped") for p in parts))
    put("span", "outer wrapper trimmed parts", sum(integer(p, "outer_tail_trimmed") for p in parts))
    put("span", "spans_located total over parts", sum(integer(p, "spans_located") for p in parts))

    overlap_offenders: list[str] = []
    below_offenders: list[str] = []
    for part in parts:
        mine_located = located_by_part.get(part["sha256"], [])
        spans = sorted((integer(b, "body_lo"), integer(b, "body_hi")) for b in mine_located)
        if any(prev[1] > cur[0] for prev, cur in zip(spans, spans[1:])):
            overlap_offenders.append(part["path"])
        for column in DECIDING_FIELDS:
            if integer(part, column) < sum(integer(b, column) for b in mine_located):
                below_offenders.append(f"{part['path']}:{column}")
        peak = max((integer(b, "point_run") for b in mine_located), default=0)
        if integer(part, "point_run") < peak:
            below_offenders.append(f"{part['path']}:point_run")
    put_uniform("union", "located block spans disjoint per part", overlap_offenders)
    put_uniform("union", "part union totals at least located-block sums", below_offenders)

    located_shas = {b["sha256"] for b in located}
    put("union", "parts with a located block", len(located_shas))
    put("union", "parts with more than one located block",
        sum(1 for rows in located_by_part.values() if len(rows) > 1))
    put("union", "recoverable parts without a located block",
        sum(1 for p in parts
            if p["sha256"] not in located_shas and recomputed_verdict[p["sha256"]] == RECOVERABLE))
    put("union", "probado parts without a located block",
        sum(1 for p in parts
            if p["sha256"] not in located_shas and recomputed_verdict[p["sha256"]] == PROBED))
    put_uniform(
        "union",
        "recoverable parts without located block are outer:trimmed only",
        [p["path"] for p in parts
         if p["sha256"] not in located_shas
         and recomputed_verdict[p["sha256"]] == RECOVERABLE
         and p["located_sources"] != "outer:trimmed"],
    )
    none_parts = [p for p in parts if recomputed_class[p["sha256"]] == "none"]
    put("union", "no-evidence (none) parts", len(none_parts))
    put_uniform(
        "union",
        "no-evidence parts are outer:trimmed only",
        [p["path"] for p in none_parts
         if p["located_sources"] != "outer:trimmed" or integer(p, "spans_located") != 1],
    )
    for column in DECIDING_FIELDS:
        put("union", f"located-block sum {column}",
            sum(integer(b, column) for b in located))
    put("union", "located-block point_run max",
        max((integer(b, "point_run") for b in located), default=0))

    palm = next((p for p in parts if p["path"] == PALM_PATH), None)
    put("palmdown", "PalmDown5motors2 in frame", "yes" if palm else "no")
    if palm is not None:
        palm_block = next(
            (b for b in located_by_part.get(palm["sha256"], [])
             if b["block_name"] == "CATStdCont"),
            None,
        )
        put("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        put("palmdown", "PalmDown5motors2 census failed_check",
            census_by_sha[palm["sha256"]]["failed_check"])
        put("palmdown", "PalmDown5motors2 census e5_records",
            integer(census_by_sha[palm["sha256"]], "e5_records"))
        put("palmdown", "PalmDown5motors2 verdict", palm["verdict"])
        put("palmdown", "PalmDown5motors2 has located CATStdCont",
            "yes" if palm_block else "no")
        if palm_block is not None:
            put("palmdown", "PalmDown5motors2 tail law", palm_block["tail_law"])
            put("palmdown", "PalmDown5motors2 block pool_groups", integer(palm_block, "pool_groups"))
            put("palmdown", "PalmDown5motors2 block vrec_hits", integer(palm_block, "vrec_hits"))
            put("palmdown", "PalmDown5motors2 block node_records", integer(palm_block, "node_records"))
            put("palmdown", "PalmDown5motors2 block point_run", integer(palm_block, "point_run"))
            put("palmdown", "PalmDown5motors2 block-to-union vrec delta",
                integer(palm, "vrec_hits") - integer(palm_block, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union pool_groups", integer(palm, "pool_groups"))
        put("palmdown", "PalmDown5motors2 union vrec_hits", integer(palm, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union node_records", integer(palm, "node_records"))
        put("palmdown", "PalmDown5motors2 union point_run", integer(palm, "point_run"))

    point_only = [p for p in parts if recomputed_class[p["sha256"]] == "point-run"]
    put("note_prose", "point-run-only parts", len(point_only))
    put("note_prose", "point-run-only parts stay probado",
        sum(1 for p in point_only if recomputed_verdict[p["sha256"]] == PROBED))
    if point_only:
        peak_part = max(point_only, key=lambda p: integer(p, "point_run"))
        put("note_prose", "point-run-only max run", integer(peak_part, "point_run"))
        put("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
            "yes" if "CAAMaiUdfForMfgHoleInstance" in peak_part["path"] else "no")
    bag_only = [p for p in parts if recomputed_class[p["sha256"]] == "bag-rep"]
    put("note_prose", "bag-rep-only parts", len(bag_only))
    put("note_prose", "bag-rep-only basenames",
        ",".join(sorted(p["path"].split("/")[-1] for p in bag_only)))
    wt_parts = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    put("note_prose", "WT15x54/WT18x179.5 parts", len(wt_parts))
    put_uniform(
        "note_prose",
        "WT family: vrec>0, node_records=13, pool=0",
        [p["path"] for p in wt_parts
         if integer(p, "vrec_hits") == 0 or integer(p, "node_records") != 13
         or integer(p, "pool_groups") != 0],
    )
    non_std = [b for b in located if b["block_name"] != "CATStdCont"]
    put("note_prose", "non-CATStdCont located blocks", len(non_std))
    if non_std:
        only = non_std[0]
        put("note_prose", "non-CATStdCont block name", only["block_name"])
        put("note_prose", "non-CATStdCont part path", only["path"])
        put("note_prose", "non-CATStdCont tail law", only["tail_law"])
        put("note_prose", "non-CATStdCont node_records", integer(only, "node_records"))
        put("note_prose", "non-CATStdCont pool and vrec both zero",
            "yes" if integer(only, "pool_groups") == 0
            and integer(only, "vrec_hits") == 0 else "no")

    rebuilt: dict[tuple[str, str], tuple[str, str]] = {}

    def rebuilt_add(section: str, key: str, count: int, note: str = "") -> None:
        rebuilt[(section, key)] = (str(count), note)

    rebuilt_add(
        "frame", "parts", len(parts),
        "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)",
    )
    for key, count in sorted(Counter(p["disposition"] for p in parts).items()):
        rebuilt_add("frame_disposition", key, count)
    for key, count in sorted(
        Counter(recomputed_verdict[p["sha256"]] for p in parts).items()
    ):
        rebuilt_add("verdict", key, count)
    for (disp, verdict), count in sorted(
        Counter((p["disposition"], recomputed_verdict[p["sha256"]]) for p in parts).items()
    ):
        rebuilt_add("disposition_verdict", f"{disp}|{verdict}", count)
    primitive_tally: Counter[str] = Counter()
    for part in parts:
        primitive_tally.update(primitive_tokens(part))
    for key, count in sorted(primitive_tally.items()):
        rebuilt_add("evidence_parts", key, count, "parts with this primitive")
    for key, count in sorted(class_tally.items()):
        rebuilt_add("evidence_class", key, count, "strongest evidence per part")
    for key, count in sorted(outcome_tally.items()):
        rebuilt_add("block_outcome", key, count)
    located_family_tally = Counter(
        b["container_family"] for b in located
    )
    for key, count in sorted(located_family_tally.items()):
        rebuilt_add("located_container", key, count)
    rebuilt_add("block_total", "probed", len(blocks))
    for column in DECIDING_FIELDS:
        rebuilt_add("evidence_total", column, sum(integer(p, column) for p in parts))
    rebuilt_add(
        "evidence_total", "point_run_max",
        max((integer(p, "point_run") for p in parts), default=0),
    )

    put("summary", "committed summary rows", len(summary))
    put("summary", "summary header",
        ",".join(summary[0].keys()) if summary else "")
    put("summary", "rebuilt summary rows", len(rebuilt))
    not_reproduced = 0
    for row in summary:
        rebuilt_row = rebuilt.get((row["section"], row["key"]), ("<missing>", "<missing>"))
        rebuilt_text = f"{rebuilt_row[0]}|{rebuilt_row[1]}"
        put("summary", f"summary row {row['section']}|{row['key']}", rebuilt_text)
        not_reproduced += rebuilt_text != f"{row['count']}|{row['note']}"
    put("summary", "summary rows not reproduced", not_reproduced)

    totals = {
        "parts": len(parts),
        "recoverable": verdict_tally[RECOVERABLE],
        "probado": verdict_tally[PROBED],
        "blocks": len(blocks),
        "located": len(located),
    }
    return observed, totals


def build_records() -> tuple[list[dict[str, str]], dict[str, int]]:
    reference = load_reference()
    observed_map, totals = compute_observed()
    records = []
    for row in reference:
        observed = observed_map.get(
            (row["category"], row["description"]), "<missing>"
        )
        records.append(
            {
                "check_id": row["check_id"],
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": observed,
                "result": "MATCH" if observed == row["expected"] else "MISMATCH",
            }
        )
    return records, totals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check", action="store_true",
        help="recompute in memory and compare with committed --out",
    )
    args = parser.parse_args()

    records, totals = build_records()
    mismatches = [r for r in records if r["result"] != "MATCH"]
    if args.check:
        if load_rows(args.out) != records:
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
        print(
            f"MISMATCH {row['check_id']} {row['category']}: {row['description']} "
            f"expected={row['expected']} observed={row['observed']}",
            file=sys.stderr,
        )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
