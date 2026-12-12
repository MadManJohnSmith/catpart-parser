#!/usr/bin/env python3
"""dyn-653: independent recount of dyn-637, re-derived from source rows.

Every published figure of dyn-637 (151 checks, 46 parts, 30 recoverable,
16 probed without geometry, 439 blocks, 23 located, 0 malformed) is
recomputed from the committed dyn-129 census rows and the dyn-151
part/block rows. Verdicts, strongest evidence classes and primitive
tokens are re-applied from the numeric part columns; block evidence
text and container families are rebuilt from the numeric block cells
and block_name; the dyn-151 summary is rebuilt from part/block rows
and compared afterwards. No aggregate published by dyn-637, dyn-626,
dyn-611 or any earlier recount feeds an observed value: the dyn-637
checks CSV is read only as the expected side, after every observed
value has been computed and after its sha256 matches the anchor
bb1be79c...eeb6e8. Until dyn-637 merges, the byte-identical dyn-626
CSV under the same anchor serves as that side.

Reads only committed CSVs under docs/evidence/data: no corpus
payload, no STEP, no runtime JSONL, no held-out v2. The single
output is dyn-653-dyn637-recount-checks.csv (written by default;
--check recomputes and compares).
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
OUTPUT = DATA / "dyn-653-dyn637-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
ANCHOR_SHA = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
EXPECTED_ANCHORS = (
    DATA / "dyn-637-dyn626-recount-checks.csv",
    DATA / "dyn-626-dyn611-recount-checks.csv",
    DATA / "dyn-611-dyn599-recount-checks.csv",
    DATA / "dyn-599-dyn585-recount-checks.csv",
    DATA / "dyn-585-dyn573-recount-checks.csv",
    DATA / "dyn-573-dyn564-recount-checks.csv",
    DATA / "dyn-564-dyn555-recount-checks.csv",
    DATA / "dyn-555-dyn541-recount-checks.csv",
    DATA / "dyn-541-dyn517-recount-checks.csv",
    DATA / "dyn-517-dyn500-recount-checks.csv",
    DATA / "dyn-500-dyn493-recount-checks.csv",
    DATA / "dyn-493-dyn479-recount-checks.csv",
    DATA / "dyn-479-dyn472-recount-checks.csv",
    DATA / "dyn-472-dyn459-recount-checks.csv",
    DATA / "dyn-459-dyn449-recount-checks.csv",
    DATA / "dyn-449-dyn427-recount-checks.csv",
    DATA / "dyn-427-dyn418-recount-checks.csv",
    DATA / "dyn-418-dyn404-recount-checks.csv",
    DATA / "dyn-404-dyn389-recount-checks.csv",
    DATA / "dyn-389-dyn375-recount-checks.csv",
    DATA / "dyn-375-dyn361-recount-checks.csv",
    DATA / "dyn-361-dyn347-recount-checks.csv",
    DATA / "dyn-347-dyn151-recount-checks.csv",
)
FRAME_DISPOSITIONS = ("store-ausente", "no-e5-geometry")
DECIDING_PRIMITIVES = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
RECOVERABLE_LABEL = "store-recuperable-con-evidencia"
PROBED_LABEL = "probado-sin-geometria"
CONTAINER_FAMILY_BY_BLOCK = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
EVIDENCE_LADDER = (
    ("pool_groups", "pool"),
    ("vrec_hits", "vertex-records"),
    ("node_records", "topology"),
    ("bag_tokens", "bag-rep"),
)
PRIMITIVE_RULES = (
    ("pool_groups", "pool", lambda v: v > 0),
    ("vrec_hits", "vrec", lambda v: v > 0),
    ("point_run", "points", lambda v: v >= 3),
    ("node_records", "nodes", lambda v: v > 0),
    ("bag_tokens", "bag", lambda v: v > 0),
)


def read_csv_rows(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cell_value(row, col):
    return int(row[col])


def verdict_from_part_cells(part):
    return RECOVERABLE_LABEL if any(cell_value(part, col) > 0 for col in DECIDING_PRIMITIVES) else PROBED_LABEL


def strongest_evidence_class(part):
    for col, label in EVIDENCE_LADDER:
        if cell_value(part, col) > 0:
            return label
    return "point-run" if cell_value(part, "point_run") >= 3 else "none"


def primitives_from_part(part):
    return [label for col, label, keep in PRIMITIVE_RULES if keep(cell_value(part, col))]


def evidence_text_rebuilt(block):
    pieces = []
    if cell_value(block, "pool_groups"):
        pieces.append(f"pool:{block['pool_groups']}")
    if cell_value(block, "vrec_hits"):
        pieces.append(f"vrec:{block['vrec_hits']}")
    if cell_value(block, "point_run") >= 3:
        pieces.append(f"points:{block['point_run']}")
    if cell_value(block, "node_records"):
        pieces.append(f"nodes:{block['node_records']}")
    if cell_value(block, "bag_tokens"):
        pieces.append(f"bag:{block['bag_tokens']}")
    return ";".join(pieces)


def expected_rows_anchored():
    for path in EXPECTED_ANCHORS:
        if path.exists():
            if sha256_of(path) != ANCHOR_SHA:
                raise SystemExit(f"anchor sha256 mismatch: {path}")
            return read_csv_rows(path)
    raise SystemExit("no anchored dyn-637/dyn-626/dyn-611 checks CSV found")


def recompute_observed():
    census = read_csv_rows(CENSUS)
    parts = read_csv_rows(PARTS)
    blocks = read_csv_rows(BLOCKS)
    summary = read_csv_rows(SUMMARY)
    obs = {}

    def put(category, description, value):
        obs[(category, description)] = str(value)

    def put_clean(category, description, offenders):
        text = "0 offenders" if not offenders else f"{len(offenders)} offenders: {'; '.join(offenders[:3])}"
        put(category, description, text)

    for label, path in (
        ("dyn-129 census csv", CENSUS),
        ("dyn-151 parts csv", PARTS),
        ("dyn-151 blocks csv", BLOCKS),
        ("dyn-151 summary csv", SUMMARY),
    ):
        put("file_hash", f"{label} sha256", sha256_of(path))

    frame = [r for r in census if r["disposition"] in FRAME_DISPOSITIONS]
    frame_hashes = [r["sha256"] for r in frame]
    part_hashes = [p["sha256"] for p in parts]
    put("frame", "frame parts", len(frame))
    put("frame", "frame no-e5-geometry", sum(r["disposition"] == "no-e5-geometry" for r in frame))
    put("frame", "frame store-ausente", sum(r["disposition"] == "store-ausente" for r in frame))
    put("frame", "frame unique sha256", len(set(frame_hashes)))
    put("frame", "frame sha256 ascending", "yes" if frame_hashes == sorted(frame_hashes) else "no")
    put("frame", "parts sha256 equals frame set", "yes" if set(part_hashes) == set(frame_hashes) else "no")
    put("frame", "parts sha256 ascending in file order", "yes" if part_hashes == sorted(part_hashes) else "no")
    ranks = [cell_value(p, "sample_rank") for p in parts]
    put("frame", "sample_rank sequence", "0..45" if ranks == list(range(46)) else "other")
    put("frame", "frame rows with split dev", sum(r["split"] == "dev" for r in frame))

    census_by_hash = {r["sha256"]: r for r in census}
    field_offenders = []
    for part in parts:
        source = census_by_hash.get(part["sha256"])
        if source is None:
            field_offenders.append(part["path"])
            continue
        for col in ("path", "disposition", "error_class", "kind", "split"):
            if part[col] != source[col]:
                field_offenders.append(f"{part['path']}:{col}")
    put_clean("frame", "part fields match census row", field_offenders)

    absent = [r for r in frame if r["disposition"] == "store-ausente"]
    put("frame", "store-ausente with E5 records and no linked body (corrected note)",
        sum(cell_value(r, "e5_records") > 0 and cell_value(r, "e5_linked_bodies") == 0 for r in absent))
    put("frame", "store-ausente with a linked E5 body", sum(cell_value(r, "e5_linked_bodies") > 0 for r in absent))
    put("frame", "no-e5-geometry rows with zero E5 records",
        sum(r["disposition"] == "no-e5-geometry" and cell_value(r, "e5_records") == 0 for r in frame))

    verdict_of = {}
    class_of = {}
    verdict_offenders, class_offenders, source_offenders = [], [], []
    for part in parts:
        verdict = verdict_from_part_cells(part)
        klass = strongest_evidence_class(part)
        verdict_of[part["sha256"]] = verdict
        class_of[part["sha256"]] = klass
        if part["verdict"] != verdict:
            verdict_offenders.append(part["path"])
        if part["evidence_class"] != klass:
            class_offenders.append(part["path"])
        if part["evidence_sources"] != ";".join(primitives_from_part(part)):
            source_offenders.append(part["path"])

    verdict_tally = Counter(verdict_of.values())
    pair_tally = Counter((p["disposition"], verdict_of[p["sha256"]]) for p in parts)
    put("verdict", "store-recuperable-con-evidencia parts", verdict_tally[RECOVERABLE_LABEL])
    put("verdict", "probado-sin-geometria parts", verdict_tally[PROBED_LABEL])
    put("verdict", "verdict labels present", len(verdict_tally))
    put("verdict", "no-e5-geometry recoverable", pair_tally[("no-e5-geometry", RECOVERABLE_LABEL)])
    put("verdict", "no-e5-geometry probado", pair_tally[("no-e5-geometry", PROBED_LABEL)])
    put("verdict", "store-ausente recoverable", pair_tally[("store-ausente", RECOVERABLE_LABEL)])
    put("verdict", "store-ausente probado", pair_tally[("store-ausente", PROBED_LABEL)])
    put_clean("verdict", "verdict recomputed from deciding primitives", verdict_offenders)
    put_clean("evidence_class", "evidence_class recomputed from part totals", class_offenders)
    put_clean("evidence_class", "evidence_sources recomputed from part totals", source_offenders)

    class_tally = Counter(class_of.values())
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        put("evidence_class", f"strongest class {label}", class_tally[label])
    put("evidence_class", "evidence classes sum to frame", sum(class_tally.values()))

    put("evidence_total", "parts with pool primitive", sum(cell_value(p, "pool_groups") >= 1 for p in parts))
    put("evidence_total", "parts with vertex-record primitive", sum(cell_value(p, "vrec_hits") >= 1 for p in parts))
    put("evidence_total", "parts with node-record primitive", sum(cell_value(p, "node_records") >= 1 for p in parts))
    put("evidence_total", "parts with point-run primitive (>=3)", sum(cell_value(p, "point_run") >= 3 for p in parts))
    put("evidence_total", "parts with bag-rep primitive", sum(cell_value(p, "bag_tokens") >= 1 for p in parts))
    for col in DECIDING_PRIMITIVES:
        put("evidence_total", f"{col} part-union total", sum(cell_value(p, col) for p in parts))
    put("evidence_total", "point_run max over parts", max(cell_value(p, "point_run") for p in parts))

    outcomes = Counter(b["outcome"] for b in blocks)
    located = [b for b in blocks if b["outcome"] == "located"]
    put("block", "block rows", len(blocks))
    put("block", "located blocks", len(located))
    put("block", "blocks without a store (none)", outcomes["none"])
    put("block", "malformed blocks", outcomes["malformed"])
    put("block", "part spans_malformed sum", sum(cell_value(p, "spans_malformed") for p in parts))
    put("block", "located CATStdCont", sum(b["block_name"] == "CATStdCont" for b in located))
    put("block", "located CATBRepModeContainer", sum(b["block_name"] == "CATBRepModeContainer" for b in located))
    put("block", "located CATStdCont shipped",
        sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped" for b in located))
    put("block", "located CATStdCont padded",
        sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "padded" for b in located))
    put("block", "located CATBRepModeContainer padded",
        sum(b["block_name"] == "CATBRepModeContainer" and b["tail_law"] == "padded" for b in located))
    put("block", "parts with a CATSeeBodyCont block", len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
    put("block", "parts with a CATXDocLinkCont block", len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
    put("block", "located CATSeeBodyCont stores", sum(b["block_name"] == "CATSeeBodyCont" for b in located))
    put("block", "located CATXDocLinkCont stores", sum(b["block_name"] == "CATXDocLinkCont" for b in located))
    put("block", "located blocks elsewhere (other names)",
        sum(b["block_name"] not in ("CATStdCont", "CATBRepModeContainer") for b in located))

    blocks_of = defaultdict(list)
    located_of = defaultdict(list)
    for block in blocks:
        blocks_of[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_of[block["sha256"]].append(block)

    count_off, names_off, family_off, interval_off, text_off, size_off = [], [], [], [], [], []
    for part in parts:
        own = blocks_of.get(part["sha256"], [])
        if len(own) != cell_value(part, "n_blocks") or len(own) != cell_value(part, "blocks_probed"):
            count_off.append(part["path"])
        if Counter(b["block_name"] for b in own) != Counter(part["block_names"].split(";")):
            names_off.append(part["path"])
        for block in own:
            tag = f"{part['path']}:{block['block_start']}"
            if block["container_family"] != CONTAINER_FAMILY_BY_BLOCK.get(block["block_name"], "other-container"):
                family_off.append(tag)
            if evidence_text_rebuilt(block) != block["evidence"]:
                text_off.append(tag)
            if block["outcome"] == "located":
                lo = cell_value(block, "body_lo")
                hi = cell_value(block, "body_hi")
                start = cell_value(block, "block_start")
                if not start <= lo < hi <= start + cell_value(block, "region_bytes"):
                    interval_off.append(tag)
                if cell_value(block, "body_bytes") != hi - lo:
                    size_off.append(tag)
    put_clean("cross_consistency", "part block count equals block rows", count_off)
    put_clean("cross_consistency", "part block_names equals block rows", names_off)
    put_clean("cross_consistency", "block container_family mapping", family_off)
    put_clean("cross_consistency", "located body interval inside block region", interval_off)
    put_clean("cross_consistency", "block evidence text from numeric cells", text_off)
    put_clean("cross_consistency", "block body_bytes equals body_hi-body_lo", size_off)
    put("cross_consistency", "block sha256 keys outside parts", len({b["sha256"] for b in blocks} - set(part_hashes)))
    keys = [(b["sha256"], b["block_start"]) for b in blocks]
    put("cross_consistency", "duplicate (sha256, block_start) block keys", len(keys) - len(set(keys)))

    span_offenders = []
    for part in parts:
        expected_spans = (
            len(located_of.get(part["sha256"], []))
            + cell_value(part, "self_named_spans")
            + cell_value(part, "outer_tail_shipped")
            + cell_value(part, "outer_tail_trimmed")
        )
        if expected_spans != cell_value(part, "spans_located"):
            span_offenders.append(part["path"])
    put_clean("cross_consistency", "spans_located equals located+self-named+outer", span_offenders)
    put("span", "parts carrying a self-named span", sum(cell_value(p, "self_named_spans") > 0 for p in parts))
    put("span", "self-named spans total", sum(cell_value(p, "self_named_spans") for p in parts))
    put("span", "outer wrapper shipped parts", sum(cell_value(p, "outer_tail_shipped") for p in parts))
    put("span", "outer wrapper trimmed parts", sum(cell_value(p, "outer_tail_trimmed") for p in parts))
    put("span", "spans_located total over parts", sum(cell_value(p, "spans_located") for p in parts))

    overlap_offenders, below_offenders = [], []
    for part in parts:
        own_located = located_of.get(part["sha256"], [])
        spans = sorted((cell_value(b, "body_lo"), cell_value(b, "body_hi")) for b in own_located)
        if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
            overlap_offenders.append(part["path"])
        for col in DECIDING_PRIMITIVES:
            if cell_value(part, col) < sum(cell_value(b, col) for b in own_located):
                below_offenders.append(f"{part['path']}:{col}")
        if cell_value(part, "point_run") < max((cell_value(b, "point_run") for b in own_located), default=0):
            below_offenders.append(f"{part['path']}:point_run")
    put_clean("union", "located block spans disjoint per part", overlap_offenders)
    put_clean("union", "part union totals at least located-block sums", below_offenders)

    located_hashes = {b["sha256"] for b in located}
    put("union", "parts with a located block", len(located_hashes))
    put("union", "parts with more than one located block", sum(len(v) > 1 for v in located_of.values()))
    put("union", "recoverable parts without a located block",
        sum(p["sha256"] not in located_hashes and verdict_of[p["sha256"]] == RECOVERABLE_LABEL for p in parts))
    put("union", "probado parts without a located block",
        sum(p["sha256"] not in located_hashes and verdict_of[p["sha256"]] == PROBED_LABEL for p in parts))
    put_clean("union", "recoverable parts without located block are outer:trimmed only",
              [p["path"] for p in parts
               if p["sha256"] not in located_hashes
               and verdict_of[p["sha256"]] == RECOVERABLE_LABEL
               and p["located_sources"] != "outer:trimmed"])
    none_parts = [p for p in parts if class_of[p["sha256"]] == "none"]
    put("union", "no-evidence (none) parts", len(none_parts))
    put_clean("union", "no-evidence parts are outer:trimmed only",
              [p["path"] for p in none_parts
               if p["located_sources"] != "outer:trimmed" or cell_value(p, "spans_located") != 1])
    for col in DECIDING_PRIMITIVES:
        put("union", f"located-block sum {col}", sum(cell_value(b, col) for b in located))
    put("union", "located-block point_run max", max((cell_value(b, "point_run") for b in located), default=0))

    palm = next((p for p in parts if p["path"] == "model/PalmDown5motors2.CATPart"), None)
    put("palmdown", "PalmDown5motors2 in frame", "yes" if palm else "no")
    if palm is not None:
        palm_blocks = [b for b in located_of.get(palm["sha256"], []) if b["block_name"] == "CATStdCont"]
        palm_block = palm_blocks[0] if palm_blocks else None
        palm_census = census_by_hash[palm["sha256"]]
        put("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        put("palmdown", "PalmDown5motors2 census failed_check", palm_census["failed_check"])
        put("palmdown", "PalmDown5motors2 census e5_records", cell_value(palm_census, "e5_records"))
        put("palmdown", "PalmDown5motors2 verdict", verdict_of[palm["sha256"]])
        put("palmdown", "PalmDown5motors2 has located CATStdCont", "yes" if palm_block else "no")
        if palm_block is not None:
            put("palmdown", "PalmDown5motors2 tail law", palm_block["tail_law"])
            put("palmdown", "PalmDown5motors2 block pool_groups", cell_value(palm_block, "pool_groups"))
            put("palmdown", "PalmDown5motors2 block vrec_hits", cell_value(palm_block, "vrec_hits"))
            put("palmdown", "PalmDown5motors2 block node_records", cell_value(palm_block, "node_records"))
            put("palmdown", "PalmDown5motors2 block point_run", cell_value(palm_block, "point_run"))
            put("palmdown", "PalmDown5motors2 block-to-union vrec delta",
                cell_value(palm, "vrec_hits") - cell_value(palm_block, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union pool_groups", cell_value(palm, "pool_groups"))
        put("palmdown", "PalmDown5motors2 union vrec_hits", cell_value(palm, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union node_records", cell_value(palm, "node_records"))
        put("palmdown", "PalmDown5motors2 union point_run", cell_value(palm, "point_run"))

    points_only = [p for p in parts if class_of[p["sha256"]] == "point-run"]
    put("note_prose", "point-run-only parts", len(points_only))
    put("note_prose", "point-run-only parts stay probado",
        sum(verdict_of[p["sha256"]] == PROBED_LABEL for p in points_only))
    if points_only:
        peak = max(points_only, key=lambda p: cell_value(p, "point_run"))
        put("note_prose", "point-run-only max run", cell_value(peak, "point_run"))
        put("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
            "yes" if "CAAMaiUdfForMfgHoleInstance" in peak["path"] else "no")
    bag_only = [p for p in parts if class_of[p["sha256"]] == "bag-rep"]
    put("note_prose", "bag-rep-only parts", len(bag_only))
    put("note_prose", "bag-rep-only basenames", ",".join(sorted(p["path"].split("/")[-1] for p in bag_only)))
    wt_parts = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    put("note_prose", "WT15x54/WT18x179.5 parts", len(wt_parts))
    put_clean("note_prose", "WT family: vrec>0, node_records=13, pool=0",
              [p["path"] for p in wt_parts
               if cell_value(p, "vrec_hits") == 0 or cell_value(p, "node_records") != 13 or cell_value(p, "pool_groups") != 0])
    non_std = [b for b in located if b["block_name"] != "CATStdCont"]
    put("note_prose", "non-CATStdCont located blocks", len(non_std))
    if non_std:
        sole = non_std[0]
        put("note_prose", "non-CATStdCont block name", sole["block_name"])
        put("note_prose", "non-CATStdCont part path", sole["path"])
        put("note_prose", "non-CATStdCont tail law", sole["tail_law"])
        put("note_prose", "non-CATStdCont node_records", cell_value(sole, "node_records"))
        put("note_prose", "non-CATStdCont pool and vrec both zero",
            "yes" if cell_value(sole, "pool_groups") == 0 and cell_value(sole, "vrec_hits") == 0 else "no")

    rebuilt = {}

    def emit(section, key, count, note=""):
        rebuilt[(section, key)] = (str(count), note)

    emit("frame", "parts", len(parts), "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
    for key, count in sorted(Counter(p["disposition"] for p in parts).items()):
        emit("frame_disposition", key, count)
    for key, count in sorted(verdict_tally.items()):
        emit("verdict", key, count)
    for (disp, verd), count in sorted(pair_tally.items()):
        emit("disposition_verdict", f"{disp}|{verd}", count)
    token_tally = Counter()
    for part in parts:
        token_tally.update(primitives_from_part(part))
    for key, count in sorted(token_tally.items()):
        emit("evidence_parts", key, count, "parts with this primitive")
    for key, count in sorted(class_tally.items()):
        emit("evidence_class", key, count, "strongest evidence per part")
    for key, count in sorted(outcomes.items()):
        emit("block_outcome", key, count)
    for key, count in sorted(Counter(CONTAINER_FAMILY_BY_BLOCK.get(b["block_name"], "other-container") for b in located).items()):
        emit("located_container", key, count)
    emit("block_total", "probed", len(blocks))
    for col in DECIDING_PRIMITIVES:
        emit("evidence_total", col, sum(cell_value(p, col) for p in parts))
    emit("evidence_total", "point_run_max", max((cell_value(p, "point_run") for p in parts), default=0))

    put("summary", "committed summary rows", len(summary))
    with SUMMARY.open(newline="", encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    put("summary", "summary header", ",".join(header))
    put("summary", "rebuilt summary rows", len(rebuilt))
    misses = 0
    for row in summary:
        got = rebuilt.get((row["section"], row["key"]), ("<missing>", "<missing>"))
        joined = f"{got[0]}|{got[1]}"
        put("summary", f"summary row {row['section']}|{row['key']}", joined)
        misses += joined != f"{row['count']}|{row['note']}"
    put("summary", "summary rows not reproduced", misses)

    totals = (len(parts), verdict_tally[RECOVERABLE_LABEL], verdict_tally[PROBED_LABEL], len(blocks), len(located))
    return obs, totals


def assemble_records():
    observed, totals = recompute_observed()
    expected = expected_rows_anchored()
    records = []
    for row in expected:
        seen = observed.get((row["category"], row["description"]), "<missing>")
        records.append({
            "check_id": row["check_id"],
            "category": row["category"],
            "description": row["description"],
            "expected": row["expected"],
            "observed": seen,
            "result": "MATCH" if seen == row["expected"] else "MISMATCH",
        })
    return records, totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="recompute in memory and compare with committed --out")
    args = parser.parse_args()
    records, totals = assemble_records()
    fails = [r for r in records if r["result"] != "MATCH"]
    if args.check:
        if read_csv_rows(args.out) != records:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"checks={len(records)} matches={len(records) - len(fails)} mismatches={len(fails)}")
    print(f"parts={totals[0]} recoverable={totals[1]} probado={totals[2]} blocks={totals[3]} located={totals[4]}")
    for row in fails:
        print(f"MISMATCH {row['check_id']} {row['category']}: {row['description']} expected={row['expected']} observed={row['observed']}", file=sys.stderr)
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
