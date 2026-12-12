#!/usr/bin/env python3
"""Independent recount audit of the dyn-151 store-probe CSVs.

Recomputes every dyn-151 headline from the committed block CSV, the part CSV
and the dyn-129 census, without importing the dyn-151 builder or reusing any
committed aggregate as input.  The block CSV is the authoritative source for
the 439-block / 23-located block census; the part CSV carries the per-part
**union of candidate spans**, so the audit also checks that every union total
is at least the union of the located block spans and that the spans the block
CSV does not serialize (self-named tails, outer wrapper) are attributed
explicitly instead of being silently folded in.

Read-only: no dyn-151 artifact is modified.  Exit 1 when any check does not
reproduce (the checks CSV records the observation either way).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

PARTS = DATA / "dyn-151-store-probes.csv"
BLOCKS = DATA / "dyn-151-store-probes-blocks.csv"
SUMMARY = DATA / "dyn-151-store-probes-summary.csv"
CENSUS = DATA / "dyn-129-census.csv"
OUT = DATA / "dyn-179-dyn151-recount-checks.csv"

# Pinned inputs: the audit is only meaningful against these exact artifacts.
PARTS_SHA256 = "824436236521e7713ced84789c040f9e93793723c820264edf665ce3b599f277"
BLOCKS_SHA256 = "5ee6893d55efa787acbc51f99b99d73535ecac1b3d5c9309e1f3581cf44bc0ac"
SUMMARY_SHA256 = "8a19872aba55a796893a64b15e8b354ec636e822550842d8d8c65fe764231098"
CENSUS_SHA256 = "5ce6ddbabc5102fd3891123af3b9fe76f97beb4f6f42436a2be83251748c1309"

FRAME_DISPOSITIONS = ("store-ausente", "no-e5-geometry")
RECOVERABLE = "store-recuperable-con-evidencia"
PROBED_EMPTY = "probado-sin-geometria"

EVIDENCE_KEYS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")

DETECTOR_LIMITS = {
    RECOVERABLE: (
        "whether the located pool is decodable into a mesh by the shipped "
        "exporter: the probe measures pool/vertex primitives, never decodes "
        "or writes geometry"
    ),
    PROBED_EMPTY: (
        "whether geometry lives in a container no committed locator bounds: "
        "every valid block was probed with the shipped law, the self-named-"
        "tail law and the outer-wrapper law; no validated span with payload "
        "is not proof that the part has no shape"
    ),
}

CONTAINER_FAMILY = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}

SUMMARY_COLUMNS = ["section", "key", "count", "note"]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        check_id = "C%03d" % (len(self.checks) + 1)
        match = str(expected) == str(observed)
        self.checks.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if match else "MISMATCH",
            }
        )

    def add_uniform(self, category: str, description: str, offenders: list[str]) -> None:
        observed = "0 offenders" if not offenders else (
            "%d offenders: %s" % (len(offenders), "; ".join(offenders[:3]))
        )
        self.add(category, description, "0 offenders", observed)

    @property
    def failures(self) -> list[dict[str, str]]:
        return [check for check in self.checks if check["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "check_id",
                    "category",
                    "description",
                    "expected",
                    "observed",
                    "result",
                ],
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(self.checks)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def part_has_evidence(part: dict[str, str]) -> bool:
    return any(int(part[key]) > 0 for key in EVIDENCE_KEYS)


def part_evidence_class(part: dict[str, str]) -> str:
    if int(part["pool_groups"]) > 0:
        return "pool"
    if int(part["vrec_hits"]) > 0:
        return "vertex-records"
    if int(part["node_records"]) > 0:
        return "topology"
    if int(part["bag_tokens"]) > 0:
        return "bag-rep"
    if int(part["point_run"]) >= 3:
        return "point-run"
    return "none"


def part_evidence_sources(part: dict[str, str]) -> str:
    sources = []
    if int(part["pool_groups"]) > 0:
        sources.append("pool")
    if int(part["vrec_hits"]) > 0:
        sources.append("vrec")
    if int(part["point_run"]) >= 3:
        sources.append("points")
    if int(part["node_records"]) > 0:
        sources.append("nodes")
    if int(part["bag_tokens"]) > 0:
        sources.append("bag")
    return ";".join(sources)


def block_evidence_text(block: dict[str, str]) -> str:
    parts = []
    if int(block["pool_groups"]):
        parts.append("pool:%s" % block["pool_groups"])
    if int(block["vrec_hits"]):
        parts.append("vrec:%s" % block["vrec_hits"])
    if int(block["point_run"]) >= 3:
        parts.append("points:%s" % block["point_run"])
    if int(block["node_records"]):
        parts.append("nodes:%s" % block["node_records"])
    if int(block["bag_tokens"]):
        parts.append("bag:%s" % block["bag_tokens"])
    return ";".join(parts)


def build_summary(parts: list[dict[str, str]], blocks: list[dict[str, str]]):
    """Rebuild the committed summary independently from parts + blocks."""
    rows: list[dict[str, str]] = []

    def add(section: str, key: str, count: Any, note: str = "") -> None:
        rows.append(
            {"section": section, "key": str(key), "count": str(count), "note": note}
        )

    add(
        "frame",
        "parts",
        len(parts),
        "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)",
    )
    for name, count in sorted(Counter(p["disposition"] for p in parts).items()):
        add("frame_disposition", name, count)
    for name, count in sorted(Counter(p["verdict"] for p in parts).items()):
        add("verdict", name, count)
    by_pair = Counter((p["disposition"], p["verdict"]) for p in parts)
    for (disposition, verdict), count in sorted(by_pair.items()):
        add("disposition_verdict", "%s|%s" % (disposition, verdict), count)

    sources: Counter[str] = Counter()
    for part in parts:
        for source in filter(None, part["evidence_sources"].split(";")):
            sources[source] += 1
    for name, count in sorted(sources.items()):
        add("evidence_parts", name, count, "parts with this primitive")
    for name, count in sorted(Counter(p["evidence_class"] for p in parts).items()):
        add("evidence_class", name, count, "strongest evidence per part")

    for name, count in sorted(Counter(b["outcome"] for b in blocks).items()):
        add("block_outcome", name, count)
    for name, count in sorted(
        Counter(
            b["container_family"] for b in blocks if b["outcome"] == "located"
        ).items()
    ):
        add("located_container", name, count)
    add("block_total", "probed", len(blocks))
    add("evidence_total", "pool_groups", sum(int(p["pool_groups"]) for p in parts))
    add("evidence_total", "vrec_hits", sum(int(p["vrec_hits"]) for p in parts))
    add("evidence_total", "node_records", sum(int(p["node_records"]) for p in parts))
    add("evidence_total", "bag_tokens", sum(int(p["bag_tokens"]) for p in parts))
    add(
        "evidence_total",
        "point_run_max",
        max((int(p["point_run"]) for p in parts), default=0),
    )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--blocks", type=Path, default=BLOCKS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--census", type=Path, default=CENSUS)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    parts = read_csv(args.parts)
    blocks = read_csv(args.blocks)
    summary = read_csv(args.summary)
    census = read_csv(args.census)

    audit = Audit()

    # --- pinned inputs -------------------------------------------------
    audit.add("file_hash", "dyn-151 parts csv sha256", PARTS_SHA256,
              file_sha256(args.parts))
    audit.add("file_hash", "dyn-151 blocks csv sha256", BLOCKS_SHA256,
              file_sha256(args.blocks))
    audit.add("file_hash", "dyn-151 summary csv sha256", SUMMARY_SHA256,
              file_sha256(args.summary))
    audit.add("file_hash", "dyn-129 census csv sha256", CENSUS_SHA256,
              file_sha256(args.census))

    # --- frame and census cross-check ---------------------------------
    frame = [row for row in census if row["disposition"] in FRAME_DISPOSITIONS]
    audit.add("frame", "frame parts", 46, len(frame))
    audit.add("frame", "frame store-ausente", 25,
              sum(1 for row in frame if row["disposition"] == "store-ausente"))
    audit.add("frame", "frame no-e5-geometry", 21,
              sum(1 for row in frame if row["disposition"] == "no-e5-geometry"))
    audit.add("frame", "frame >= 30-part minimum", True, len(frame) >= 30)
    audit.add("frame", "frame unique sha256", len(frame),
              len({row["sha256"] for row in frame}))
    audit.add("frame", "frame is exactly the parts CSV population", True,
              {row["sha256"] for row in frame} == {p["sha256"] for p in parts})
    audit.add("frame", "frame sha256 sorted", True,
              [row["sha256"] for row in frame]
              == sorted(row["sha256"] for row in frame))
    audit.add("frame", "parts sha256 sorted (sample_rank order)", True,
              [p["sha256"] for p in parts] == sorted(p["sha256"] for p in parts))
    audit.add("frame", "sample_rank is 0..45", True,
              [int(p["sample_rank"]) for p in parts] == list(range(len(parts))))
    audit.add("frame", "frame rows split dev", len(frame),
              sum(1 for row in frame if row["split"] == "dev"))

    field_offenders = []
    census_by_sha = {row["sha256"]: row for row in census}
    for part in parts:
        census_row = census_by_sha.get(part["sha256"])
        if census_row is None:
            field_offenders.append(part["path"])
            continue
        for field in ("path", "disposition", "error_class", "kind", "split"):
            if part[field] != census_row[field]:
                field_offenders.append("%s:%s" % (part["path"], field))
    audit.add_uniform("frame", "part path/disposition/error/kind/split match census",
                      field_offenders)

    # The dyn-151 note says 9 of the 25 store-ausente rows carry E5 records
    # with no linked body.  The committed census says 5; keep the mismatch.
    store_ausente = [row for row in frame if row["disposition"] == "store-ausente"]
    audit.add(
        "note_prose",
        "store-ausente rows with E5 records and no linked body (note: 9)",
        9,
        sum(
            1
            for row in store_ausente
            if int(row["e5_records"]) > 0 and int(row["e5_linked_bodies"]) == 0
        ),
    )
    audit.add("frame", "store-ausente rows with a linked E5 body", 0,
              sum(1 for row in store_ausente if int(row["e5_linked_bodies"]) > 0))
    audit.add("frame", "no-e5-geometry rows with zero E5 records", 21,
              sum(
                  1
                  for row in frame
                  if row["disposition"] == "no-e5-geometry"
                  and int(row["e5_records"]) == 0
              ))

    # --- verdicts and evidence classes --------------------------------
    verdicts = Counter(p["verdict"] for p in parts)
    audit.add("verdict", "store-recuperable-con-evidencia parts", 30,
              verdicts.get(RECOVERABLE, 0))
    audit.add("verdict", "probado-sin-geometria parts", 16,
              verdicts.get(PROBED_EMPTY, 0))
    audit.add("verdict", "verdict labels", 2, len(verdicts))

    pairs = Counter((p["disposition"], p["verdict"]) for p in parts)
    audit.add("verdict", "no-e5-geometry recoverable", 18,
              pairs.get(("no-e5-geometry", RECOVERABLE), 0))
    audit.add("verdict", "no-e5-geometry probado", 3,
              pairs.get(("no-e5-geometry", PROBED_EMPTY), 0))
    audit.add("verdict", "store-ausente recoverable", 12,
              pairs.get(("store-ausente", RECOVERABLE), 0))
    audit.add("verdict", "store-ausente probado", 13,
              pairs.get(("store-ausente", PROBED_EMPTY), 0))

    verdict_offenders = []
    class_offenders = []
    sources_offenders = []
    limits_offenders = []
    for part in parts:
        expected_verdict = RECOVERABLE if part_has_evidence(part) else PROBED_EMPTY
        if part["verdict"] != expected_verdict:
            verdict_offenders.append(part["path"])
        if part["evidence_class"] != part_evidence_class(part):
            class_offenders.append(part["path"])
        if part["evidence_sources"] != part_evidence_sources(part):
            sources_offenders.append(part["path"])
        if part["detector_does_not_discriminate"] != DETECTOR_LIMITS[part["verdict"]]:
            limits_offenders.append(part["path"])
    audit.add_uniform("verdict", "part verdict recomputed from part totals",
                      verdict_offenders)
    audit.add_uniform("evidence_class", "evidence_class recomputed from part totals",
                      class_offenders)
    audit.add_uniform("evidence_class", "evidence_sources recomputed from part totals",
                      sources_offenders)
    audit.add_uniform("verdict", "detector limit text matches verdict",
                      limits_offenders)

    classes = Counter(p["evidence_class"] for p in parts)
    audit.add("evidence_class", "strongest class pool", 1, classes.get("pool", 0))
    audit.add("evidence_class", "strongest class vertex-records", 7,
              classes.get("vertex-records", 0))
    audit.add("evidence_class", "strongest class topology", 20,
              classes.get("topology", 0))
    audit.add("evidence_class", "strongest class bag-rep", 2,
              classes.get("bag-rep", 0))
    audit.add("evidence_class", "strongest class point-run", 5,
              classes.get("point-run", 0))
    audit.add("evidence_class", "strongest class none", 11, classes.get("none", 0))
    audit.add("evidence_class", "evidence classes sum to frame", 46, sum(classes.values()))

    primitive_parts: Counter[str] = Counter()
    for part in parts:
        for source in filter(None, part["evidence_sources"].split(";")):
            primitive_parts[source] += 1
    audit.add("evidence_total", "parts with pool primitive", 1,
              primitive_parts.get("pool", 0))
    audit.add("evidence_total", "parts with vertex-record primitive", 8,
              primitive_parts.get("vrec", 0))
    audit.add("evidence_total", "parts with node-record primitive", 28,
              primitive_parts.get("nodes", 0))
    audit.add("evidence_total", "parts with point-run primitive", 22,
              primitive_parts.get("points", 0))
    audit.add("evidence_total", "parts with bag-rep primitive", 3,
              primitive_parts.get("bag", 0))

    totals = {key: sum(int(p[key]) for p in parts) for key in EVIDENCE_KEYS}
    audit.add("evidence_total", "pool_groups total", 3, totals["pool_groups"])
    audit.add("evidence_total", "vrec_hits union total", 98744, totals["vrec_hits"])
    audit.add("evidence_total", "node_records union total", 1077, totals["node_records"])
    audit.add("evidence_total", "bag_tokens union total", 72, totals["bag_tokens"])
    audit.add("evidence_total", "point_run max", 9305,
              max(int(p["point_run"]) for p in parts))

    # --- block census --------------------------------------------------
    outcomes = Counter(b["outcome"] for b in blocks)
    located = [b for b in blocks if b["outcome"] == "located"]
    audit.add("block", "block rows", 439, len(blocks))
    audit.add("block", "located blocks", 23, len(located))
    audit.add("block", "blocks without a store", 416, outcomes.get("none", 0))
    audit.add("block", "malformed block headers", 0, outcomes.get("malformed", 0))
    audit.add("block", "part spans_malformed sum", 0,
              sum(int(p["spans_malformed"]) for p in parts))
    audit.add("block", "parts with a non-CATIA header family", 0,
              sum(1 for p in parts if p["header_family"] == "non-catia"))
    audit.add("block", "header families", 2,
              len({p["header_family"] for p in parts}))
    audit.add("block", "located CATStdCont", 22,
              sum(1 for b in located if b["block_name"] == "CATStdCont"))
    audit.add("block", "located CATBRepModeContainer", 1,
              sum(1 for b in located if b["block_name"] == "CATBRepModeContainer"))
    audit.add("block", "located CATStdCont shipped", 21,
              sum(1 for b in located
                  if b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped"))
    audit.add("block", "located CATStdCont padded", 1,
              sum(1 for b in located
                  if b["block_name"] == "CATStdCont" and b["tail_law"] == "padded"))
    audit.add("block", "located CATBRepModeContainer padded", 1,
              sum(1 for b in located
                  if b["block_name"] == "CATBRepModeContainer"
                  and b["tail_law"] == "padded"))

    seebody_parts = {b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}
    xdoc_parts = {b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}
    audit.add("block", "parts with CATSeeBodyCont block", 43, len(seebody_parts))
    audit.add("block", "parts with CATXDocLinkCont block", 3, len(xdoc_parts))
    audit.add("block", "CATSeeBodyCont located stores", 0,
              sum(1 for b in located if b["block_name"] == "CATSeeBodyCont"))
    audit.add("block", "CATXDocLinkCont located stores", 0,
              sum(1 for b in located if b["block_name"] == "CATXDocLinkCont"))

    blocks_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    located_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for block in blocks:
        blocks_by_part[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_by_part[block["sha256"]].append(block)

    count_offenders = []
    name_offenders = []
    family_offenders = []
    bounds_offenders = []
    evidence_text_offenders = []
    body_size_offenders = []
    for part in parts:
        part_blocks = blocks_by_part.get(part["sha256"], [])
        if (
            len(part_blocks) != int(part["n_blocks"])
            or len(part_blocks) != int(part["blocks_probed"])
        ):
            count_offenders.append(part["path"])
            continue
        if Counter(b["block_name"] for b in part_blocks) != Counter(
            part["block_names"].split(";")
        ):
            name_offenders.append(part["path"])
        for block in part_blocks:
            expected_family = CONTAINER_FAMILY.get(block["block_name"], "other-container")
            if block["container_family"] != expected_family:
                family_offenders.append("%s:%s" % (part["path"], block["block_start"]))
            if block["outcome"] == "located":
                start = int(block["block_start"])
                end = start + int(block["region_bytes"])
                lo = int(block["body_lo"])
                hi = int(block["body_hi"])
                if not start <= lo < hi <= end:
                    bounds_offenders.append("%s:%s" % (part["path"], block["block_start"]))
            if block_evidence_text(block) != block["evidence"]:
                evidence_text_offenders.append(
                    "%s:%s" % (part["path"], block["block_start"])
                )
            if block["outcome"] == "located":
                if int(block["body_bytes"]) != int(block["body_hi"]) - int(block["body_lo"]):
                    body_size_offenders.append(
                        "%s:%s" % (part["path"], block["block_start"])
                    )
    audit.add_uniform("cross_consistency", "part block count == block CSV rows",
                      count_offenders)
    audit.add_uniform("cross_consistency", "part block_names == block CSV block names",
                      name_offenders)
    audit.add_uniform("cross_consistency", "block container_family mapping",
                      family_offenders)
    audit.add_uniform("cross_consistency", "located body interval inside its block region",
                      bounds_offenders)
    audit.add_uniform("cross_consistency", "block evidence text == numeric columns",
                      evidence_text_offenders)
    audit.add_uniform("cross_consistency", "block body_bytes == body_hi - body_lo",
                      body_size_offenders)

    audit.add("cross_consistency", "block rows belong to parts", True,
              {b["sha256"] for b in blocks} <= {p["sha256"] for p in parts})
    block_keys = [(b["sha256"], b["block_start"]) for b in blocks]
    audit.add("cross_consistency", "duplicate (sha256, block_start) keys", 0,
              len(block_keys) - len(set(block_keys)))

    spans_offenders = []
    for part in parts:
        expected_spans = (
            len(located_by_part.get(part["sha256"], []))
            + int(part["self_named_spans"])
            + int(part["outer_tail_shipped"])
            + int(part["outer_tail_trimmed"])
        )
        if expected_spans != int(part["spans_located"]):
            spans_offenders.append(part["path"])
    audit.add_uniform("cross_consistency",
                      "spans_located == located blocks + self-named + outer",
                      spans_offenders)

    # --- span union ----------------------------------------------------
    # Located block spans are the only intervals serialized per span in the
    # block CSV.  Merge them independently and check that the part-level
    # union (which also folds in self-named and outer spans) never falls
    # below that lower bound.
    overlap_offenders = []
    union_offenders = []
    for part in parts:
        spans = located_by_part.get(part["sha256"], [])
        ordered = sorted((int(b["body_lo"]), int(b["body_hi"])) for b in spans)
        for previous, current in zip(ordered, ordered[1:]):
            if previous[1] > current[0]:
                overlap_offenders.append(part["path"])
                break
        for key in EVIDENCE_KEYS:
            block_total = sum(int(b[key]) for b in spans)
            if int(part[key]) < block_total:
                union_offenders.append("%s:%s" % (part["path"], key))
        block_point_max = max((int(b["point_run"]) for b in spans), default=0)
        if int(part["point_run"]) < block_point_max:
            union_offenders.append("%s:point_run" % part["path"])
    audit.add_uniform("union", "located block spans are disjoint per part",
                      overlap_offenders)
    audit.add_uniform("union", "part union totals >= union of located block spans",
                      union_offenders)

    parts_with_located = {b["sha256"] for b in located}
    recoverable_no_located = [
        p for p in parts
        if p["sha256"] not in parts_with_located and p["verdict"] == RECOVERABLE
    ]
    probado_no_located = [
        p for p in parts
        if p["sha256"] not in parts_with_located and p["verdict"] == PROBED_EMPTY
    ]
    audit.add("union", "parts with a located block", 23, len(parts_with_located))
    audit.add("union", "parts with more than one located block", 0,
              sum(1 for spans in located_by_part.values() if len(spans) > 1))
    audit.add("union", "recoverable parts without a located block", 7,
              len(recoverable_no_located))
    audit.add("union", "probado parts without a located block", 16,
              len(probado_no_located))
    audit.add_uniform(
        "union",
        "recoverable parts without a located block are outer:trimmed",
        [
            p["path"] for p in recoverable_no_located
            if p["located_sources"] != "outer:trimmed" or int(p["outer_tail_trimmed"]) != 1
        ],
    )
    none_parts = [p for p in parts if p["evidence_class"] == "none"]
    audit.add_uniform(
        "note_prose",
        "11 no-evidence parts are outer:trimmed only",
        [
            p["path"] for p in none_parts
            if p["located_sources"] != "outer:trimmed"
            or p["evidence_sources"]
            or int(p["spans_located"]) != 1
        ],
    )
    audit.add("note_prose", "no-evidence parts", 11, len(none_parts))

    # --- PalmDown5motors2 lead ----------------------------------------
    palm = next((p for p in parts if p["path"] == "model/PalmDown5motors2.CATPart"), None)
    audit.add("palmdown", "PalmDown5motors2 is in the frame", True, palm is not None)
    if palm is not None:
        palm_blocks = located_by_part.get(palm["sha256"], [])
        palm_block = next(
            (b for b in palm_blocks if b["block_name"] == "CATStdCont"), None
        )
        census_palm = census_by_sha[palm["sha256"]]
        audit.add("palmdown", "PalmDown5motors2 sha256",
                  "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0",
                  palm["sha256"])
        audit.add("palmdown", "PalmDown5motors2 disposition", "no-e5-geometry",
                  palm["disposition"])
        audit.add("palmdown", "PalmDown5motors2 census failed check", "empty-mesh",
                  census_palm["failed_check"])
        audit.add("palmdown", "PalmDown5motors2 census E5 records", 0,
                  int(census_palm["e5_records"]))
        audit.add("palmdown", "PalmDown5motors2 verdict", RECOVERABLE, palm["verdict"])
        audit.add("palmdown", "PalmDown5motors2 located CATStdCont store", True,
                  palm_block is not None)
        if palm_block is not None:
            audit.add("palmdown", "PalmDown5motors2 store law", "shipped",
                      palm_block["tail_law"])
            audit.add("palmdown", "PalmDown5motors2 block pool_groups", 3,
                      int(palm_block["pool_groups"]))
            audit.add("palmdown", "PalmDown5motors2 block vrec_hits", 93530,
                      int(palm_block["vrec_hits"]))
            audit.add("palmdown", "PalmDown5motors2 block node_records", 33,
                      int(palm_block["node_records"]))
            audit.add("palmdown", "PalmDown5motors2 block point_run", 9305,
                      int(palm_block["point_run"]))
        audit.add("palmdown", "PalmDown5motors2 union pool_groups", 3,
                  int(palm["pool_groups"]))
        audit.add("palmdown", "PalmDown5motors2 union vrec_hits", 98648,
                  int(palm["vrec_hits"]))
        audit.add("palmdown", "PalmDown5motors2 union node_records", 33,
                  int(palm["node_records"]))
        audit.add("palmdown", "PalmDown5motors2 union point_run", 9305,
                  int(palm["point_run"]))
        if palm_block is not None:
            audit.add("palmdown", "PalmDown5motors2 block-to-union vrec delta", 5118,
                      int(palm["vrec_hits"]) - int(palm_block["vrec_hits"]))

    # --- prose claims --------------------------------------------------
    point_only = [p for p in parts if p["evidence_class"] == "point-run"]
    audit.add("note_prose", "point-run-only parts stay probado", 5,
              sum(1 for p in point_only if p["verdict"] == PROBED_EMPTY))
    point_max = max(point_only, key=lambda p: int(p["point_run"]))
    audit.add("note_prose", "point-run-only max point run", 93,
              int(point_max["point_run"]))
    audit.add("note_prose", "point-run-only max part is CAAMaiUdfForMfgHoleInstance",
              True, "CAAMaiUdfForMfgHoleInstance" in point_max["path"])

    bag_parts = [p for p in parts if p["evidence_class"] == "bag-rep"]
    audit.add("note_prose", "bag-rep-only parts", 2, len(bag_parts))
    audit.add(
        "note_prose",
        "bag-rep-only parts are CAAGsiCreateJoinSurface and Cube",
        True,
        sorted(p["path"].split("/")[-1] for p in bag_parts)
        == ["CAAGsiCreateJoinSurface.CATPart", "Cube.CATPart"],
    )

    wt_parts = [
        p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]
    ]
    audit.add("note_prose", "WT15x54/WT18x179.5 parts", 5, len(wt_parts))
    audit.add_uniform(
        "note_prose",
        "WT family carries vertex records, 13 node records and no pool",
        [
            p["path"] for p in wt_parts
            if int(p["vrec_hits"]) == 0
            or int(p["node_records"]) != 13
            or int(p["pool_groups"]) != 0
        ],
    )

    brep_part = next(
        (
            p for p in parts
            if p["disposition"] == "store-ausente"
            and any(
                b["block_name"] == "CATBRepModeContainer"
                for b in located_by_part.get(p["sha256"], [])
            )
        ),
        None,
    )
    audit.add("note_prose", "one padded CATBRepModeContainer store-ausente recovery",
              1,
              sum(
                  1
                  for p in parts
                  if p["disposition"] == "store-ausente"
                  and any(
                      b["block_name"] == "CATBRepModeContainer"
                      for b in located_by_part.get(p["sha256"], [])
                  )
              ))
    if brep_part is not None:
        brep_block = next(
            b for b in located_by_part[brep_part["sha256"]]
            if b["block_name"] == "CATBRepModeContainer"
        )
        audit.add("note_prose", "padded CATBRepModeContainer part",
                  "sample/CAAProductStructure.edu/CNext/resources/graphic/"
                  "CAAPstPrdProperties_Part.CATPart",
                  brep_part["path"])
        audit.add("note_prose", "padded CATBRepModeContainer tail law", "padded",
                  brep_block["tail_law"])
        audit.add("note_prose", "padded CATBRepModeContainer node records", 8,
                  int(brep_block["node_records"]))
        audit.add("note_prose", "padded CATBRepModeContainer pool/vertex records", True,
                  int(brep_block["pool_groups"]) == 0
                  and int(brep_block["vrec_hits"]) == 0)
        audit.add("note_prose", "padded CATBRepModeContainer strongest class",
                  "topology", brep_part["evidence_class"])

    non_std = [b for b in located if b["block_name"] != "CATStdCont"]
    audit.add("note_prose", "non-CATStdCont recoveries", 1, len(non_std))
    if non_std:
        audit.add("note_prose", "only non-CATStdCont recovery path",
                  "sample/CAAProductStructure.edu/CNext/resources/graphic/"
                  "CAAPstPrdProperties_Part.CATPart",
                  non_std[0]["path"])

    # --- summary reproduction -----------------------------------------
    audit.add("summary", "committed summary rows", 30, len(summary))
    audit.add("summary", "summary columns", True,
              list(summary[0].keys()) == SUMMARY_COLUMNS if summary else False)
    rebuilt = build_summary(parts, blocks)
    audit.add("summary", "rebuilt summary rows", len(summary), len(rebuilt))
    summary_mismatches = 0
    for index, expected_row in enumerate(summary):
        observed_row = rebuilt[index] if index < len(rebuilt) else {}
        expected_text = "%s|%s" % (expected_row["count"], expected_row["note"])
        observed_text = "%s|%s" % (
            observed_row.get("count", "<missing>"),
            observed_row.get("note", "<missing>"),
        )
        audit.add(
            "summary",
            "summary row %s|%s" % (expected_row["section"], expected_row["key"]),
            expected_text,
            observed_text,
        )
        if expected_text != observed_text:
            summary_mismatches += 1
    audit.add("summary", "summary rows reproduce from parts+blocks", 0,
              summary_mismatches)

    # --- write and report ---------------------------------------------
    audit.write(args.out)
    print(
        "dyn-151 recount audit: %d parts, %d blocks, %d checks, %d mismatches"
        % (len(parts), len(blocks), len(audit.checks), len(audit.failures))
    )
    print("output: %s" % args.out)
    if audit.failures:
        print("MISMATCHES:")
        for check in audit.failures:
            print(
                "  %s %s: %s expected=%s observed=%s"
                % (
                    check["check_id"],
                    check["category"],
                    check["description"],
                    check["expected"],
                    check["observed"],
                )
            )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
