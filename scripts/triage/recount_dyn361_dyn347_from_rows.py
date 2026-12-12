#!/usr/bin/env python3
"""Independent recount of dyn-347 from the committed dyn-129/dyn-151 rows.

Ticket ``dyn-361-dyn347-recount``. Every figure dyn-347 claimed for
dyn-151 (151/151 MATCH, 30/46 recoverable, 16 probed, 439 blocks, 23
located, 0 malformed) is re-derived here by counting and summing rows in
``dyn-129-census.csv`` and in the dyn-151 part/block CSVs. No aggregate
from dyn-347 (nor from dyn-151's summary) feeds a derivation: dyn-347's
claimed values appear only as the ``expected`` side of each check, and
the dyn-151 summary is rebuilt from part/block rows and compared
afterwards. Nothing from dyn-347 or dyn-151 is imported or rewritten.

Only committed CSVs under ``docs/evidence/data`` are read. The single
output is ``docs/evidence/data/dyn-361-dyn347-recount-checks.csv``
(build by default, ``--check`` verifies it in memory).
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
CENSUS_PATH = DATA / "dyn-129-census.csv"
PARTS_PATH = DATA / "dyn-151-store-probes.csv"
BLOCKS_PATH = DATA / "dyn-151-store-probes-blocks.csv"
SUMMARY_PATH = DATA / "dyn-151-store-probes-summary.csv"
OUT_PATH = DATA / "dyn-361-dyn347-recount-checks.csv"
HEADER = ["check_id", "category", "description", "expected", "observed", "result"]

# dyn-347's claimed source-file digests, used only as expected values.
CLAIMED_DIGESTS = (
    ("dyn-129 census csv", CENSUS_PATH,
     "5ce6ddbabc5102fd3891123af3b9fe76f97beb4f6f42436a2be83251748c1309"),
    ("dyn-151 parts csv", PARTS_PATH,
     "824436236521e7713ced84789c040f9e93793723c820264edf665ce3b599f277"),
    ("dyn-151 blocks csv", BLOCKS_PATH,
     "5ee6893d55efa787acbc51f99b99d73535ecac1b3d5c9309e1f3581cf44bc0ac"),
    ("dyn-151 summary csv", SUMMARY_PATH,
     "8a19872aba55a796893a64b15e8b354ec636e822550842d8d8c65fe764231098"),
)
FRAME_DISPOSITIONS = frozenset({"store-ausente", "no-e5-geometry"})
RECOVERABLE = "store-recuperable-con-evidencia"
PROBED = "probado-sin-geometria"
DECIDING_FIELDS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
FAMILY_BY_NAME = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
PALM_PATH = "model/PalmDown5motors2.CATPart"
BREP_PATH = (
    "sample/CAAProductStructure.edu/CNext/resources/graphic/"
    "CAAPstPrdProperties_Part.CATPart"
)


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def file_digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        hasher.update(handle.read())
    return hasher.hexdigest()


def as_int(row: dict[str, str], field: str) -> int:
    return int(row[field])


def strongest_class(part: dict[str, str]) -> str:
    if as_int(part, "pool_groups"):
        return "pool"
    if as_int(part, "vrec_hits"):
        return "vertex-records"
    if as_int(part, "node_records"):
        return "topology"
    if as_int(part, "bag_tokens"):
        return "bag-rep"
    if as_int(part, "point_run") >= 3:
        return "point-run"
    return "none"


def primitive_tokens(part: dict[str, str]) -> list[str]:
    tokens = []
    if as_int(part, "pool_groups"):
        tokens.append("pool")
    if as_int(part, "vrec_hits"):
        tokens.append("vrec")
    if as_int(part, "point_run") >= 3:
        tokens.append("points")
    if as_int(part, "node_records"):
        tokens.append("nodes")
    if as_int(part, "bag_tokens"):
        tokens.append("bag")
    return tokens


def block_evidence_text(block: dict[str, str]) -> str:
    pieces = []
    for field, label in (("pool_groups", "pool"), ("vrec_hits", "vrec")):
        if as_int(block, field):
            pieces.append(f"{label}:{block[field]}")
    if as_int(block, "point_run") >= 3:
        pieces.append(f"points:{block['point_run']}")
    for field, label in (("node_records", "nodes"), ("bag_tokens", "bag")):
        if as_int(block, field):
            pieces.append(f"{label}:{block[field]}")
    return ";".join(pieces)


def rebuilt_summary_rows(
    parts: list[dict[str, str]], blocks: list[dict[str, str]]
) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []

    def emit(section: str, key: str, count: int, note: str = "") -> None:
        rows.append((section, key, str(count), note))

    emit("frame", "parts", len(parts),
         "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
    for key, count in sorted(Counter(p["disposition"] for p in parts).items()):
        emit("frame_disposition", key, count)
    for key, count in sorted(Counter(p["verdict"] for p in parts).items()):
        emit("verdict", key, count)
    pair_counts = Counter((p["disposition"], p["verdict"]) for p in parts)
    for (disp, verdict), count in sorted(pair_counts.items()):
        emit("disposition_verdict", f"{disp}|{verdict}", count)
    primitive_counts: Counter[str] = Counter()
    for part in parts:
        primitive_counts.update(primitive_tokens(part))
    for key, count in sorted(primitive_counts.items()):
        emit("evidence_parts", key, count, "parts with this primitive")
    for key, count in sorted(Counter(strongest_class(p) for p in parts).items()):
        emit("evidence_class", key, count, "strongest evidence per part")
    for key, count in sorted(Counter(b["outcome"] for b in blocks).items()):
        emit("block_outcome", key, count)
    located_families = Counter(
        b["container_family"] for b in blocks if b["outcome"] == "located"
    )
    for key, count in sorted(located_families.items()):
        emit("located_container", key, count)
    emit("block_total", "probed", len(blocks))
    for field in DECIDING_FIELDS:
        emit("evidence_total", field, sum(as_int(p, field) for p in parts))
    emit("evidence_total", "point_run_max",
         max((as_int(p, "point_run") for p in parts), default=0))
    return rows


class CheckLog:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: object,
            observed: object) -> None:
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:04d}",
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    def flag_offenders(self, category: str, description: str,
                       offenders: list[str]) -> None:
        observed = ("0 offenders" if not offenders else
                    f"{len(offenders)} offenders: {'; '.join(offenders[:3])}")
        self.add(category, description, "0 offenders", observed)


def compute_checks() -> tuple[list[dict[str, str]], dict[str, int]]:
    census = load_csv(CENSUS_PATH)
    parts = load_csv(PARTS_PATH)
    blocks = load_csv(BLOCKS_PATH)
    summary = load_csv(SUMMARY_PATH)
    log = CheckLog()

    for label, path, claimed in CLAIMED_DIGESTS:
        log.add("file_hash", f"{label} sha256", claimed, file_digest(path))

    frame = [r for r in census if r["disposition"] in FRAME_DISPOSITIONS]
    disposition_counts = Counter(r["disposition"] for r in frame)
    log.add("frame", "frame parts", 46, len(frame))
    log.add("frame", "frame no-e5-geometry", 21, disposition_counts["no-e5-geometry"])
    log.add("frame", "frame store-ausente", 25, disposition_counts["store-ausente"])
    log.add("frame", "frame unique sha256", len(frame),
            len({r["sha256"] for r in frame}))
    frame_keys = [r["sha256"] for r in frame]
    log.add("frame", "frame sha256 ascending", "yes",
            "yes" if frame_keys == sorted(frame_keys) else "no")
    log.add("frame", "parts sha256 equals frame set", "yes",
            "yes" if {p["sha256"] for p in parts} == set(frame_keys) else "no")
    part_keys = [p["sha256"] for p in parts]
    log.add("frame", "parts sha256 ascending in file order", "yes",
            "yes" if part_keys == sorted(part_keys) else "no")
    log.add("frame", "sample_rank sequence", "0..45",
            "0..45" if [as_int(p, "sample_rank") for p in parts]
            == list(range(len(parts))) else "other")
    log.add("frame", "frame rows with split dev", len(frame),
            sum(1 for r in frame if r["split"] == "dev"))

    census_by_key = {r["sha256"]: r for r in census}
    mismatched_fields: list[str] = []
    for part in parts:
        source = census_by_key.get(part["sha256"])
        if source is None:
            mismatched_fields.append(part["path"])
            continue
        for field in ("path", "disposition", "error_class", "kind", "split"):
            if part[field] != source[field]:
                mismatched_fields.append(f"{part['path']}:{field}")
    log.flag_offenders("frame", "part fields match census row", mismatched_fields)

    absent = [r for r in frame if r["disposition"] == "store-ausente"]
    log.add("frame", "store-ausente with E5 records and no linked body (corrected note)",
            5, sum(1 for r in absent
                   if as_int(r, "e5_records") > 0 and as_int(r, "e5_linked_bodies") == 0))
    log.add("frame", "store-ausente with a linked E5 body", 0,
            sum(1 for r in absent if as_int(r, "e5_linked_bodies") > 0))
    log.add("frame", "no-e5-geometry rows with zero E5 records", 21,
            sum(1 for r in frame if r["disposition"] == "no-e5-geometry"
                and as_int(r, "e5_records") == 0))

    verdict_counts = Counter(p["verdict"] for p in parts)
    log.add("verdict", "store-recuperable-con-evidencia parts", 30,
            verdict_counts[RECOVERABLE])
    log.add("verdict", "probado-sin-geometria parts", 16, verdict_counts[PROBED])
    log.add("verdict", "verdict labels present", 2, len(verdict_counts))
    pair_counts = Counter((p["disposition"], p["verdict"]) for p in parts)
    log.add("verdict", "no-e5-geometry recoverable", 18,
            pair_counts[("no-e5-geometry", RECOVERABLE)])
    log.add("verdict", "no-e5-geometry probado", 3,
            pair_counts[("no-e5-geometry", PROBED)])
    log.add("verdict", "store-ausente recoverable", 12,
            pair_counts[("store-ausente", RECOVERABLE)])
    log.add("verdict", "store-ausente probado", 13,
            pair_counts[("store-ausente", PROBED)])

    verdict_offenders: list[str] = []
    class_offenders: list[str] = []
    source_offenders: list[str] = []
    for part in parts:
        derived = (RECOVERABLE
                   if any(as_int(part, f) > 0 for f in DECIDING_FIELDS) else PROBED)
        if part["verdict"] != derived:
            verdict_offenders.append(part["path"])
        if part["evidence_class"] != strongest_class(part):
            class_offenders.append(part["path"])
        if part["evidence_sources"] != ";".join(primitive_tokens(part)):
            source_offenders.append(part["path"])
    log.flag_offenders("verdict", "verdict recomputed from deciding primitives",
                       verdict_offenders)
    log.flag_offenders("evidence_class", "evidence_class recomputed from part totals",
                       class_offenders)
    log.flag_offenders("evidence_class",
                       "evidence_sources recomputed from part totals", source_offenders)

    class_counts = Counter(strongest_class(p) for p in parts)
    for label, claimed in (("pool", 1), ("vertex-records", 7), ("topology", 20),
                           ("bag-rep", 2), ("point-run", 5), ("none", 11)):
        log.add("evidence_class", f"strongest class {label}", claimed, class_counts[label])
    log.add("evidence_class", "evidence classes sum to frame", 46,
            sum(class_counts.values()))

    def parts_with(field: str, minimum: int = 1) -> int:
        return sum(1 for p in parts if as_int(p, field) >= minimum)

    log.add("evidence_total", "parts with pool primitive", 1, parts_with("pool_groups"))
    log.add("evidence_total", "parts with vertex-record primitive", 8,
            parts_with("vrec_hits"))
    log.add("evidence_total", "parts with node-record primitive", 28,
            parts_with("node_records"))
    log.add("evidence_total", "parts with point-run primitive (>=3)", 22,
            parts_with("point_run", 3))
    log.add("evidence_total", "parts with bag-rep primitive", 3,
            parts_with("bag_tokens"))
    for field, claimed in (("pool_groups", 3), ("vrec_hits", 98744),
                           ("node_records", 1077), ("bag_tokens", 72)):
        log.add("evidence_total", f"{field} part-union total", claimed,
                sum(as_int(p, field) for p in parts))
    log.add("evidence_total", "point_run max over parts", 9305,
            max(as_int(p, "point_run") for p in parts))

    outcome_counts = Counter(b["outcome"] for b in blocks)
    located = [b for b in blocks if b["outcome"] == "located"]
    log.add("block", "block rows", 439, len(blocks))
    log.add("block", "located blocks", 23, len(located))
    log.add("block", "blocks without a store (none)", 416, outcome_counts["none"])
    log.add("block", "malformed blocks", 0, outcome_counts["malformed"])
    log.add("block", "part spans_malformed sum", 0,
            sum(as_int(p, "spans_malformed") for p in parts))
    log.add("block", "located CATStdCont", 22,
            sum(1 for b in located if b["block_name"] == "CATStdCont"))
    log.add("block", "located CATBRepModeContainer", 1,
            sum(1 for b in located if b["block_name"] == "CATBRepModeContainer"))
    log.add("block", "located CATStdCont shipped", 21,
            sum(1 for b in located if b["block_name"] == "CATStdCont"
                and b["tail_law"] == "shipped"))
    log.add("block", "located CATStdCont padded", 1,
            sum(1 for b in located if b["block_name"] == "CATStdCont"
                and b["tail_law"] == "padded"))
    log.add("block", "located CATBRepModeContainer padded", 1,
            sum(1 for b in located if b["block_name"] == "CATBRepModeContainer"
                and b["tail_law"] == "padded"))
    log.add("block", "parts with a CATSeeBodyCont block", 43,
            len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
    log.add("block", "parts with a CATXDocLinkCont block", 3,
            len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
    log.add("block", "located CATSeeBodyCont stores", 0,
            sum(1 for b in located if b["block_name"] == "CATSeeBodyCont"))
    log.add("block", "located CATXDocLinkCont stores", 0,
            sum(1 for b in located if b["block_name"] == "CATXDocLinkCont"))
    log.add("block", "located blocks elsewhere (other names)", 0,
            sum(1 for b in located if b["block_name"] not in
                ("CATStdCont", "CATBRepModeContainer")))

    blocks_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    located_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for block in blocks:
        blocks_by_part[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_by_part[block["sha256"]].append(block)

    count_offenders: list[str] = []
    name_offenders: list[str] = []
    family_offenders: list[str] = []
    interval_offenders: list[str] = []
    text_offenders: list[str] = []
    size_offenders: list[str] = []
    for part in parts:
        own = blocks_by_part.get(part["sha256"], [])
        if len(own) != as_int(part, "n_blocks") or len(own) != as_int(part, "blocks_probed"):
            count_offenders.append(part["path"])
            continue
        if Counter(b["block_name"] for b in own) != Counter(
                part["block_names"].split(";")):
            name_offenders.append(part["path"])
        for block in own:
            tag = f"{part['path']}:{block['block_start']}"
            wanted_family = FAMILY_BY_NAME.get(block["block_name"], "other-container")
            if block["container_family"] != wanted_family:
                family_offenders.append(tag)
            if block_evidence_text(block) != block["evidence"]:
                text_offenders.append(tag)
            if block["outcome"] == "located":
                start = as_int(block, "block_start")
                lo, hi = as_int(block, "body_lo"), as_int(block, "body_hi")
                if not start <= lo < hi <= start + as_int(block, "region_bytes"):
                    interval_offenders.append(tag)
                if as_int(block, "body_bytes") != hi - lo:
                    size_offenders.append(tag)
    log.flag_offenders("cross_consistency", "part block count equals block rows",
                       count_offenders)
    log.flag_offenders("cross_consistency", "part block_names equals block rows",
                       name_offenders)
    log.flag_offenders("cross_consistency", "block container_family mapping",
                       family_offenders)
    log.flag_offenders("cross_consistency", "located body interval inside block region",
                       interval_offenders)
    log.flag_offenders("cross_consistency", "block evidence text from numeric cells",
                       text_offenders)
    log.flag_offenders("cross_consistency", "block body_bytes equals body_hi-body_lo",
                       size_offenders)
    log.add("cross_consistency", "block sha256 keys outside parts", 0,
            len({b["sha256"] for b in blocks} - {p["sha256"] for p in parts}))
    block_keys = [(b["sha256"], b["block_start"]) for b in blocks]
    log.add("cross_consistency", "duplicate (sha256, block_start) block keys", 0,
            len(block_keys) - len(set(block_keys)))

    span_offenders = []
    for part in parts:
        accounted = (len(located_by_part.get(part["sha256"], []))
                     + as_int(part, "self_named_spans")
                     + as_int(part, "outer_tail_shipped")
                     + as_int(part, "outer_tail_trimmed"))
        if accounted != as_int(part, "spans_located"):
            span_offenders.append(part["path"])
    log.flag_offenders("cross_consistency",
                       "spans_located equals located+self-named+outer", span_offenders)
    log.add("span", "parts carrying a self-named span", 25,
            sum(1 for p in parts if as_int(p, "self_named_spans") > 0))
    log.add("span", "self-named spans total", 26,
            sum(as_int(p, "self_named_spans") for p in parts))
    log.add("span", "outer wrapper shipped parts", 22,
            sum(as_int(p, "outer_tail_shipped") for p in parts))
    log.add("span", "outer wrapper trimmed parts", 24,
            sum(as_int(p, "outer_tail_trimmed") for p in parts))
    log.add("span", "spans_located total over parts", 95,
            sum(as_int(p, "spans_located") for p in parts))

    overlap_offenders: list[str] = []
    below_offenders: list[str] = []
    for part in parts:
        own_located = located_by_part.get(part["sha256"], [])
        spans = sorted((as_int(b, "body_lo"), as_int(b, "body_hi")) for b in own_located)
        if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
            overlap_offenders.append(part["path"])
        for field in DECIDING_FIELDS:
            if as_int(part, field) < sum(as_int(b, field) for b in own_located):
                below_offenders.append(f"{part['path']}:{field}")
        if as_int(part, "point_run") < max(
                (as_int(b, "point_run") for b in own_located), default=0):
            below_offenders.append(f"{part['path']}:point_run")
    log.flag_offenders("union", "located block spans disjoint per part", overlap_offenders)
    log.flag_offenders("union", "part union totals at least located-block sums",
                       below_offenders)

    located_keys = {b["sha256"] for b in located}
    log.add("union", "parts with a located block", 23, len(located_keys))
    log.add("union", "parts with more than one located block", 0,
            sum(1 for group in located_by_part.values() if len(group) > 1))
    log.add("union", "recoverable parts without a located block", 7,
            sum(1 for p in parts if p["sha256"] not in located_keys
                and p["verdict"] == RECOVERABLE))
    log.add("union", "probado parts without a located block", 16,
            sum(1 for p in parts if p["sha256"] not in located_keys
                and p["verdict"] == PROBED))
    log.flag_offenders(
        "union", "recoverable parts without located block are outer:trimmed only",
        [p["path"] for p in parts if p["sha256"] not in located_keys
         and p["verdict"] == RECOVERABLE and p["located_sources"] != "outer:trimmed"])
    none_parts = [p for p in parts if strongest_class(p) == "none"]
    log.add("union", "no-evidence (none) parts", 11, len(none_parts))
    log.flag_offenders(
        "union", "no-evidence parts are outer:trimmed only",
        [p["path"] for p in none_parts if p["located_sources"] != "outer:trimmed"
         or as_int(p, "spans_located") != 1])
    for field, claimed in (("pool_groups", 3), ("vrec_hits", 93594),
                           ("node_records", 1027), ("bag_tokens", 0)):
        log.add("union", f"located-block sum {field}", claimed,
                sum(as_int(b, field) for b in located))
    log.add("union", "located-block point_run max", 9305,
            max((as_int(b, "point_run") for b in located), default=0))

    palm = next((p for p in parts if p["path"] == PALM_PATH), None)
    log.add("palmdown", "PalmDown5motors2 in frame", "yes", "yes" if palm else "no")
    if palm is not None:
        palm_census = census_by_key[palm["sha256"]]
        palm_block = next(
            (b for b in located_by_part.get(palm["sha256"], [])
             if b["block_name"] == "CATStdCont"), None)
        log.add("palmdown", "PalmDown5motors2 disposition", "no-e5-geometry",
                palm["disposition"])
        log.add("palmdown", "PalmDown5motors2 census failed_check", "empty-mesh",
                palm_census["failed_check"])
        log.add("palmdown", "PalmDown5motors2 census e5_records", 0,
                as_int(palm_census, "e5_records"))
        log.add("palmdown", "PalmDown5motors2 verdict", RECOVERABLE, palm["verdict"])
        log.add("palmdown", "PalmDown5motors2 has located CATStdCont", "yes",
                "yes" if palm_block else "no")
        if palm_block is not None:
            log.add("palmdown", "PalmDown5motors2 tail law", "shipped",
                    palm_block["tail_law"])
            log.add("palmdown", "PalmDown5motors2 block pool_groups", 3,
                    as_int(palm_block, "pool_groups"))
            log.add("palmdown", "PalmDown5motors2 block vrec_hits", 93530,
                    as_int(palm_block, "vrec_hits"))
            log.add("palmdown", "PalmDown5motors2 block node_records", 33,
                    as_int(palm_block, "node_records"))
            log.add("palmdown", "PalmDown5motors2 block point_run", 9305,
                    as_int(palm_block, "point_run"))
        log.add("palmdown", "PalmDown5motors2 union pool_groups", 3,
                as_int(palm, "pool_groups"))
        log.add("palmdown", "PalmDown5motors2 union vrec_hits", 98648,
                as_int(palm, "vrec_hits"))
        log.add("palmdown", "PalmDown5motors2 union node_records", 33,
                as_int(palm, "node_records"))
        log.add("palmdown", "PalmDown5motors2 union point_run", 9305,
                as_int(palm, "point_run"))
        if palm_block is not None:
            log.add("palmdown", "PalmDown5motors2 block-to-union vrec delta", 5118,
                    as_int(palm, "vrec_hits") - as_int(palm_block, "vrec_hits"))

    point_only = [p for p in parts if strongest_class(p) == "point-run"]
    log.add("note_prose", "point-run-only parts", 5, len(point_only))
    log.add("note_prose", "point-run-only parts stay probado", 5,
            sum(1 for p in point_only if p["verdict"] == PROBED))
    peak_part = max(point_only, key=lambda p: as_int(p, "point_run"))
    log.add("note_prose", "point-run-only max run", 93, as_int(peak_part, "point_run"))
    log.add("note_prose",
            "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance", "yes",
            "yes" if "CAAMaiUdfForMfgHoleInstance" in peak_part["path"] else "no")
    bag_only = [p for p in parts if strongest_class(p) == "bag-rep"]
    log.add("note_prose", "bag-rep-only parts", 2, len(bag_only))
    log.add("note_prose", "bag-rep-only basenames",
            "CAAGsiCreateJoinSurface.CATPart,Cube.CATPart",
            ",".join(sorted(p["path"].rsplit("/", 1)[-1] for p in bag_only)))
    wt_family = [p for p in parts
                 if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    log.add("note_prose", "WT15x54/WT18x179.5 parts", 5, len(wt_family))
    log.flag_offenders(
        "note_prose", "WT family: vrec>0, node_records=13, pool=0",
        [p["path"] for p in wt_family if as_int(p, "vrec_hits") == 0
         or as_int(p, "node_records") != 13 or as_int(p, "pool_groups") != 0])
    non_std = [b for b in located if b["block_name"] != "CATStdCont"]
    log.add("note_prose", "non-CATStdCont located blocks", 1, len(non_std))
    if non_std:
        only = non_std[0]
        log.add("note_prose", "non-CATStdCont block name", "CATBRepModeContainer",
                only["block_name"])
        log.add("note_prose", "non-CATStdCont part path", BREP_PATH, only["path"])
        log.add("note_prose", "non-CATStdCont tail law", "padded", only["tail_law"])
        log.add("note_prose", "non-CATStdCont node_records", 8,
                as_int(only, "node_records"))
        log.add("note_prose", "non-CATStdCont pool and vrec both zero", "yes",
                "yes" if as_int(only, "pool_groups") == 0
                and as_int(only, "vrec_hits") == 0 else "no")

    log.add("summary", "committed summary rows", 30, len(summary))
    summary_header = ",".join(read_header(SUMMARY_PATH))
    log.add("summary", "summary header", "section,key,count,note", summary_header)
    rebuilt = rebuilt_summary_rows(parts, blocks)
    log.add("summary", "rebuilt summary rows", len(summary), len(rebuilt))
    mismatches = 0
    for index, committed in enumerate(summary):
        mine = rebuilt[index] if index < len(rebuilt) else ("<missing>",) * 4
        wanted = f"{committed['count']}|{committed['note']}"
        observed = f"{mine[2]}|{mine[3]}"
        log.add("summary", f"summary row {committed['section']}|{committed['key']}",
                wanted, observed)
        mismatches += wanted != observed
    log.add("summary", "summary rows not reproduced", 0, mismatches)

    totals = {
        "parts": len(parts),
        "recoverable": verdict_counts[RECOVERABLE],
        "probado": verdict_counts[PROBED],
        "blocks": len(blocks),
        "located": len(located),
    }
    return log.rows, totals


def read_header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as handle:
        return next(csv.reader(handle))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--check", action="store_true",
                        help="recompute in memory and compare with committed --out")
    args = parser.parse_args()

    records, totals = compute_checks()
    failures = [r for r in records if r["result"] != "MATCH"]
    if args.check:
        if load_csv(args.out) != records:
            print(f"check: committed {args.out} differs from recomputation",
                  file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"checks={len(records)} matches={len(records) - len(failures)} "
          f"mismatches={len(failures)}")
    print(f"parts={totals['parts']} recoverable={totals['recoverable']} "
          f"probado={totals['probado']} blocks={totals['blocks']} "
          f"located={totals['located']}")
    for row in failures:
        print(f"MISMATCH {row['check_id']} {row['category']}: {row['description']} "
              f"expected={row['expected']} observed={row['observed']}",
              file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
