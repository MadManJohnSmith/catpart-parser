#!/usr/bin/env python3
"""dyn-665: independent recount of dyn-653, re-derived from source rows.

Every figure published by dyn-653 (151 checks, 46 parts, 30 recoverable,
16 probed without geometry, 439 blocks, 23 located, 0 malformed) is
recomputed here from the committed dyn-129 census rows and the dyn-151
part/block rows. Verdicts, strongest evidence classes, primitive tokens,
block evidence text and container families are all re-applied from the
numeric cells and block names of each source row; the 30 dyn-151 summary
rows are rebuilt from parts and blocks and compared afterwards. No
aggregate published by dyn-653 (or dyn-637/dyn-626/dyn-611 before it)
feeds an observed value: the dyn-653 checks CSV is read only as the
expected side, after every observed value is computed and only if its
sha256 matches the anchor bb1be79c...eeb6e8. dyn-653 had not merged to
main when this ticket ran, so its CSV was read from
origin/fleet/dyn-653-dyn637-recount for verification; at runtime the
script prefers that file when present and otherwise falls back to the
byte-identical dyn-637 CSV already on main, under the same anchor sha.

Reads only committed CSVs under docs/evidence/data: no corpus payload,
no STEP, no runtime JSONL, no held-out v2. Default mode writes the
single output CSV; --check recomputes and compares without writing.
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
CENSUS_CSV = DATA / "dyn-129-census.csv"
PARTS_CSV = DATA / "dyn-151-store-probes.csv"
BLOCKS_CSV = DATA / "dyn-151-store-probes-blocks.csv"
SUMMARY_CSV = DATA / "dyn-151-store-probes-summary.csv"
OUTPUT_CSV = DATA / "dyn-665-dyn653-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
ANCHOR_SHA256 = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
EXPECTED_CANDIDATES = (
    DATA / "dyn-653-dyn637-recount-checks.csv",
    DATA / "dyn-637-dyn626-recount-checks.csv",
    DATA / "dyn-626-dyn611-recount-checks.csv",
    DATA / "dyn-611-dyn599-recount-checks.csv",
)
FRAME_DISPOSITIONS = ("store-ausente", "no-e5-geometry")
DECIDING_COLUMNS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
REC_LABEL = "store-recuperable-con-evidencia"
PROBED_LABEL = "probado-sin-geometria"
FAMILY_BY_BLOCK_NAME = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
CLASS_LADDER = (
    ("pool_groups", "pool"),
    ("vrec_hits", "vertex-records"),
    ("node_records", "topology"),
    ("bag_tokens", "bag-rep"),
)


def load_rows(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def num(row, column):
    return int(row[column])


def derived_verdict(part):
    if any(num(part, column) > 0 for column in DECIDING_COLUMNS):
        return REC_LABEL
    return PROBED_LABEL


def derived_class(part):
    for column, label in CLASS_LADDER:
        if num(part, column) > 0:
            return label
    return "point-run" if num(part, "point_run") >= 3 else "none"


def derived_tokens(part):
    tokens = []
    if num(part, "pool_groups") > 0:
        tokens.append("pool")
    if num(part, "vrec_hits") > 0:
        tokens.append("vrec")
    if num(part, "point_run") >= 3:
        tokens.append("points")
    if num(part, "node_records") > 0:
        tokens.append("nodes")
    if num(part, "bag_tokens") > 0:
        tokens.append("bag")
    return tokens


def block_evidence_text(block):
    pieces = []
    if num(block, "pool_groups") > 0:
        pieces.append("pool:" + block["pool_groups"])
    if num(block, "vrec_hits") > 0:
        pieces.append("vrec:" + block["vrec_hits"])
    if num(block, "point_run") >= 3:
        pieces.append("points:" + block["point_run"])
    if num(block, "node_records") > 0:
        pieces.append("nodes:" + block["node_records"])
    if num(block, "bag_tokens") > 0:
        pieces.append("bag:" + block["bag_tokens"])
    return ";".join(pieces)


def load_expected_rows():
    for candidate in EXPECTED_CANDIDATES:
        if candidate.exists():
            if file_sha256(candidate) != ANCHOR_SHA256:
                raise SystemExit(f"anchor sha256 mismatch, refusing candidate: {candidate}")
            return load_rows(candidate)
    raise SystemExit("no anchored dyn-653/dyn-637/dyn-626/dyn-611 checks CSV found")


def compute_observed():
    census = load_rows(CENSUS_CSV)
    parts = load_rows(PARTS_CSV)
    blocks = load_rows(BLOCKS_CSV)
    summary = load_rows(SUMMARY_CSV)
    observed = {}

    def put(category, description, value):
        observed[(category, description)] = str(value)

    def put_clean(category, description, offenders):
        if offenders:
            put(category, description, f"{len(offenders)} offenders: {'; '.join(offenders[:3])}")
        else:
            put(category, description, "0 offenders")

    for label, path in (
        ("dyn-129 census csv", CENSUS_CSV),
        ("dyn-151 parts csv", PARTS_CSV),
        ("dyn-151 blocks csv", BLOCKS_CSV),
        ("dyn-151 summary csv", SUMMARY_CSV),
    ):
        put("file_hash", label + " sha256", file_sha256(path))

    frame = [row for row in census if row["disposition"] in FRAME_DISPOSITIONS]
    frame_hashes = [row["sha256"] for row in frame]
    part_hashes = [part["sha256"] for part in parts]
    put("frame", "frame parts", len(frame))
    put("frame", "frame no-e5-geometry", sum(row["disposition"] == "no-e5-geometry" for row in frame))
    put("frame", "frame store-ausente", sum(row["disposition"] == "store-ausente" for row in frame))
    put("frame", "frame unique sha256", len(set(frame_hashes)))
    put("frame", "frame sha256 ascending", "yes" if frame_hashes == sorted(frame_hashes) else "no")
    put("frame", "parts sha256 equals frame set", "yes" if set(part_hashes) == set(frame_hashes) else "no")
    put("frame", "parts sha256 ascending in file order", "yes" if part_hashes == sorted(part_hashes) else "no")
    ranks = [num(part, "sample_rank") for part in parts]
    put("frame", "sample_rank sequence", "0..45" if ranks == list(range(len(parts))) else "other")
    put("frame", "frame rows with split dev", sum(row["split"] == "dev" for row in frame))

    census_by_hash = {row["sha256"]: row for row in census}
    field_offenders = []
    for part in parts:
        source = census_by_hash.get(part["sha256"])
        if source is None:
            field_offenders.append(part["path"])
            continue
        for column in ("path", "disposition", "error_class", "kind", "split"):
            if part[column] != source[column]:
                field_offenders.append(part["path"] + ":" + column)
    put_clean("frame", "part fields match census row", field_offenders)

    absent = [row for row in frame if row["disposition"] == "store-ausente"]
    put("frame", "store-ausente with E5 records and no linked body (corrected note)",
        sum(num(row, "e5_records") > 0 and num(row, "e5_linked_bodies") == 0 for row in absent))
    put("frame", "store-ausente with a linked E5 body",
        sum(num(row, "e5_linked_bodies") > 0 for row in absent))
    put("frame", "no-e5-geometry rows with zero E5 records",
        sum(row["disposition"] == "no-e5-geometry" and num(row, "e5_records") == 0 for row in frame))

    verdict_of = {}
    class_of = {}
    verdict_offenders = []
    class_offenders = []
    source_offenders = []
    for part in parts:
        verdict = derived_verdict(part)
        klass = derived_class(part)
        verdict_of[part["sha256"]] = verdict
        class_of[part["sha256"]] = klass
        if part["verdict"] != verdict:
            verdict_offenders.append(part["path"])
        if part["evidence_class"] != klass:
            class_offenders.append(part["path"])
        if part["evidence_sources"] != ";".join(derived_tokens(part)):
            source_offenders.append(part["path"])

    verdict_tally = Counter(verdict_of.values())
    pair_tally = Counter((part["disposition"], verdict_of[part["sha256"]]) for part in parts)
    put("verdict", "store-recuperable-con-evidencia parts", verdict_tally[REC_LABEL])
    put("verdict", "probado-sin-geometria parts", verdict_tally[PROBED_LABEL])
    put("verdict", "verdict labels present", len(verdict_tally))
    put("verdict", "no-e5-geometry recoverable", pair_tally[("no-e5-geometry", REC_LABEL)])
    put("verdict", "no-e5-geometry probado", pair_tally[("no-e5-geometry", PROBED_LABEL)])
    put("verdict", "store-ausente recoverable", pair_tally[("store-ausente", REC_LABEL)])
    put("verdict", "store-ausente probado", pair_tally[("store-ausente", PROBED_LABEL)])
    put_clean("verdict", "verdict recomputed from deciding primitives", verdict_offenders)
    put_clean("evidence_class", "evidence_class recomputed from part totals", class_offenders)
    put_clean("evidence_class", "evidence_sources recomputed from part totals", source_offenders)

    class_tally = Counter(class_of.values())
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        put("evidence_class", "strongest class " + label, class_tally[label])
    put("evidence_class", "evidence classes sum to frame", sum(class_tally.values()))

    put("evidence_total", "parts with pool primitive", sum(num(part, "pool_groups") >= 1 for part in parts))
    put("evidence_total", "parts with vertex-record primitive", sum(num(part, "vrec_hits") >= 1 for part in parts))
    put("evidence_total", "parts with node-record primitive", sum(num(part, "node_records") >= 1 for part in parts))
    put("evidence_total", "parts with point-run primitive (>=3)", sum(num(part, "point_run") >= 3 for part in parts))
    put("evidence_total", "parts with bag-rep primitive", sum(num(part, "bag_tokens") >= 1 for part in parts))
    for column in DECIDING_COLUMNS:
        put("evidence_total", column + " part-union total", sum(num(part, column) for part in parts))
    put("evidence_total", "point_run max over parts", max(num(part, "point_run") for part in parts))

    outcomes = Counter(block["outcome"] for block in blocks)
    located = [block for block in blocks if block["outcome"] == "located"]
    put("block", "block rows", len(blocks))
    put("block", "located blocks", len(located))
    put("block", "blocks without a store (none)", outcomes["none"])
    put("block", "malformed blocks", outcomes["malformed"])
    put("block", "part spans_malformed sum", sum(num(part, "spans_malformed") for part in parts))
    put("block", "located CATStdCont", sum(block["block_name"] == "CATStdCont" for block in located))
    put("block", "located CATBRepModeContainer",
        sum(block["block_name"] == "CATBRepModeContainer" for block in located))
    put("block", "located CATStdCont shipped",
        sum(block["block_name"] == "CATStdCont" and block["tail_law"] == "shipped" for block in located))
    put("block", "located CATStdCont padded",
        sum(block["block_name"] == "CATStdCont" and block["tail_law"] == "padded" for block in located))
    put("block", "located CATBRepModeContainer padded",
        sum(block["block_name"] == "CATBRepModeContainer" and block["tail_law"] == "padded" for block in located))
    put("block", "parts with a CATSeeBodyCont block",
        len({block["sha256"] for block in blocks if block["block_name"] == "CATSeeBodyCont"}))
    put("block", "parts with a CATXDocLinkCont block",
        len({block["sha256"] for block in blocks if block["block_name"] == "CATXDocLinkCont"}))
    put("block", "located CATSeeBodyCont stores",
        sum(block["block_name"] == "CATSeeBodyCont" for block in located))
    put("block", "located CATXDocLinkCont stores",
        sum(block["block_name"] == "CATXDocLinkCont" for block in located))
    put("block", "located blocks elsewhere (other names)",
        sum(block["block_name"] not in ("CATStdCont", "CATBRepModeContainer") for block in located))

    blocks_of = defaultdict(list)
    located_of = defaultdict(list)
    for block in blocks:
        blocks_of[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_of[block["sha256"]].append(block)

    count_offenders = []
    names_offenders = []
    family_offenders = []
    interval_offenders = []
    text_offenders = []
    size_offenders = []
    for part in parts:
        own_blocks = blocks_of.get(part["sha256"], [])
        if len(own_blocks) != num(part, "n_blocks") or len(own_blocks) != num(part, "blocks_probed"):
            count_offenders.append(part["path"])
        if Counter(block["block_name"] for block in own_blocks) != Counter(part["block_names"].split(";")):
            names_offenders.append(part["path"])
        for block in own_blocks:
            tag = part["path"] + ":" + block["block_start"]
            expected_family = FAMILY_BY_BLOCK_NAME.get(block["block_name"], "other-container")
            if block["container_family"] != expected_family:
                family_offenders.append(tag)
            if block_evidence_text(block) != block["evidence"]:
                text_offenders.append(tag)
            if block["outcome"] == "located":
                lo = num(block, "body_lo")
                hi = num(block, "body_hi")
                start = num(block, "block_start")
                if not start <= lo < hi <= start + num(block, "region_bytes"):
                    interval_offenders.append(tag)
                if num(block, "body_bytes") != hi - lo:
                    size_offenders.append(tag)
    put_clean("cross_consistency", "part block count equals block rows", count_offenders)
    put_clean("cross_consistency", "part block_names equals block rows", names_offenders)
    put_clean("cross_consistency", "block container_family mapping", family_offenders)
    put_clean("cross_consistency", "located body interval inside block region", interval_offenders)
    put_clean("cross_consistency", "block evidence text from numeric cells", text_offenders)
    put_clean("cross_consistency", "block body_bytes equals body_hi-body_lo", size_offenders)
    put("cross_consistency", "block sha256 keys outside parts",
        len({block["sha256"] for block in blocks} - set(part_hashes)))
    block_keys = [(block["sha256"], block["block_start"]) for block in blocks]
    put("cross_consistency", "duplicate (sha256, block_start) block keys",
        len(block_keys) - len(set(block_keys)))

    span_offenders = []
    for part in parts:
        expected_spans = (
            len(located_of.get(part["sha256"], []))
            + num(part, "self_named_spans")
            + num(part, "outer_tail_shipped")
            + num(part, "outer_tail_trimmed")
        )
        if expected_spans != num(part, "spans_located"):
            span_offenders.append(part["path"])
    put_clean("cross_consistency", "spans_located equals located+self-named+outer", span_offenders)
    put("span", "parts carrying a self-named span",
        sum(num(part, "self_named_spans") > 0 for part in parts))
    put("span", "self-named spans total", sum(num(part, "self_named_spans") for part in parts))
    put("span", "outer wrapper shipped parts", sum(num(part, "outer_tail_shipped") for part in parts))
    put("span", "outer wrapper trimmed parts", sum(num(part, "outer_tail_trimmed") for part in parts))
    put("span", "spans_located total over parts", sum(num(part, "spans_located") for part in parts))

    overlap_offenders = []
    below_offenders = []
    for part in parts:
        own_located = located_of.get(part["sha256"], [])
        spans = sorted((num(block, "body_lo"), num(block, "body_hi")) for block in own_located)
        if any(spans[index][1] > spans[index + 1][0] for index in range(len(spans) - 1)):
            overlap_offenders.append(part["path"])
        for column in DECIDING_COLUMNS:
            if num(part, column) < sum(num(block, column) for block in own_located):
                below_offenders.append(part["path"] + ":" + column)
        if num(part, "point_run") < max((num(block, "point_run") for block in own_located), default=0):
            below_offenders.append(part["path"] + ":point_run")
    put_clean("union", "located block spans disjoint per part", overlap_offenders)
    put_clean("union", "part union totals at least located-block sums", below_offenders)

    located_hashes = {block["sha256"] for block in located}
    put("union", "parts with a located block", len(located_hashes))
    put("union", "parts with more than one located block",
        sum(len(found) > 1 for found in located_of.values()))
    put("union", "recoverable parts without a located block",
        sum(part["sha256"] not in located_hashes and verdict_of[part["sha256"]] == REC_LABEL for part in parts))
    put("union", "probado parts without a located block",
        sum(part["sha256"] not in located_hashes and verdict_of[part["sha256"]] == PROBED_LABEL for part in parts))
    put_clean("union", "recoverable parts without located block are outer:trimmed only",
              [part["path"] for part in parts
               if part["sha256"] not in located_hashes
               and verdict_of[part["sha256"]] == REC_LABEL
               and part["located_sources"] != "outer:trimmed"])
    none_parts = [part for part in parts if class_of[part["sha256"]] == "none"]
    put("union", "no-evidence (none) parts", len(none_parts))
    put_clean("union", "no-evidence parts are outer:trimmed only",
              [part["path"] for part in none_parts
               if part["located_sources"] != "outer:trimmed" or num(part, "spans_located") != 1])
    for column in DECIDING_COLUMNS:
        put("union", "located-block sum " + column, sum(num(block, column) for block in located))
    put("union", "located-block point_run max",
        max((num(block, "point_run") for block in located), default=0))

    palm = next((part for part in parts if part["path"] == "model/PalmDown5motors2.CATPart"), None)
    put("palmdown", "PalmDown5motors2 in frame", "yes" if palm else "no")
    if palm is not None:
        palm_located = [block for block in located_of.get(palm["sha256"], [])
                        if block["block_name"] == "CATStdCont"]
        palm_block = palm_located[0] if palm_located else None
        palm_census = census_by_hash[palm["sha256"]]
        put("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        put("palmdown", "PalmDown5motors2 census failed_check", palm_census["failed_check"])
        put("palmdown", "PalmDown5motors2 census e5_records", num(palm_census, "e5_records"))
        put("palmdown", "PalmDown5motors2 verdict", verdict_of[palm["sha256"]])
        put("palmdown", "PalmDown5motors2 has located CATStdCont", "yes" if palm_block else "no")
        if palm_block is not None:
            put("palmdown", "PalmDown5motors2 tail law", palm_block["tail_law"])
            put("palmdown", "PalmDown5motors2 block pool_groups", num(palm_block, "pool_groups"))
            put("palmdown", "PalmDown5motors2 block vrec_hits", num(palm_block, "vrec_hits"))
            put("palmdown", "PalmDown5motors2 block node_records", num(palm_block, "node_records"))
            put("palmdown", "PalmDown5motors2 block point_run", num(palm_block, "point_run"))
            put("palmdown", "PalmDown5motors2 block-to-union vrec delta",
                num(palm, "vrec_hits") - num(palm_block, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union pool_groups", num(palm, "pool_groups"))
        put("palmdown", "PalmDown5motors2 union vrec_hits", num(palm, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union node_records", num(palm, "node_records"))
        put("palmdown", "PalmDown5motors2 union point_run", num(palm, "point_run"))

    points_only = [part for part in parts if class_of[part["sha256"]] == "point-run"]
    put("note_prose", "point-run-only parts", len(points_only))
    put("note_prose", "point-run-only parts stay probado",
        sum(verdict_of[part["sha256"]] == PROBED_LABEL for part in points_only))
    if points_only:
        peak_part = max(points_only, key=lambda part: num(part, "point_run"))
        put("note_prose", "point-run-only max run", num(peak_part, "point_run"))
        put("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
            "yes" if "CAAMaiUdfForMfgHoleInstance" in peak_part["path"] else "no")
    bag_only = [part for part in parts if class_of[part["sha256"]] == "bag-rep"]
    put("note_prose", "bag-rep-only parts", len(bag_only))
    put("note_prose", "bag-rep-only basenames",
        ",".join(sorted(part["path"].split("/")[-1] for part in bag_only)))
    wt_parts = [part for part in parts if "WT15x54" in part["path"] or "WT18x179.5" in part["path"]]
    put("note_prose", "WT15x54/WT18x179.5 parts", len(wt_parts))
    put_clean("note_prose", "WT family: vrec>0, node_records=13, pool=0",
              [part["path"] for part in wt_parts
               if num(part, "vrec_hits") == 0 or num(part, "node_records") != 13
               or num(part, "pool_groups") != 0])
    non_std_located = [block for block in located if block["block_name"] != "CATStdCont"]
    put("note_prose", "non-CATStdCont located blocks", len(non_std_located))
    if non_std_located:
        sole_non_std = non_std_located[0]
        put("note_prose", "non-CATStdCont block name", sole_non_std["block_name"])
        put("note_prose", "non-CATStdCont part path", sole_non_std["path"])
        put("note_prose", "non-CATStdCont tail law", sole_non_std["tail_law"])
        put("note_prose", "non-CATStdCont node_records", num(sole_non_std, "node_records"))
        put("note_prose", "non-CATStdCont pool and vrec both zero",
            "yes" if num(sole_non_std, "pool_groups") == 0 and num(sole_non_std, "vrec_hits") == 0 else "no")

    rebuilt_summary = {}

    def emit(section, key, count, note=""):
        rebuilt_summary[(section, key)] = (str(count), note)

    emit("frame", "parts", len(parts),
         "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
    for key, count in sorted(Counter(part["disposition"] for part in parts).items()):
        emit("frame_disposition", key, count)
    for key, count in sorted(verdict_tally.items()):
        emit("verdict", key, count)
    for (disposition, verdict), count in sorted(pair_tally.items()):
        emit("disposition_verdict", disposition + "|" + verdict, count)
    token_tally = Counter()
    for part in parts:
        token_tally.update(derived_tokens(part))
    for key, count in sorted(token_tally.items()):
        emit("evidence_parts", key, count, "parts with this primitive")
    for key, count in sorted(class_tally.items()):
        emit("evidence_class", key, count, "strongest evidence per part")
    for key, count in sorted(outcomes.items()):
        emit("block_outcome", key, count)
    located_families = Counter(
        FAMILY_BY_BLOCK_NAME.get(block["block_name"], "other-container") for block in located)
    for key, count in sorted(located_families.items()):
        emit("located_container", key, count)
    emit("block_total", "probed", len(blocks))
    for column in DECIDING_COLUMNS:
        emit("evidence_total", column, sum(num(part, column) for part in parts))
    emit("evidence_total", "point_run_max", max((num(part, "point_run") for part in parts), default=0))

    put("summary", "committed summary rows", len(summary))
    with SUMMARY_CSV.open(newline="", encoding="utf-8") as handle:
        header = next(csv.reader(handle))
    put("summary", "summary header", ",".join(header))
    put("summary", "rebuilt summary rows", len(rebuilt_summary))
    summary_misses = 0
    for row in summary:
        rebuilt_count, rebuilt_note = rebuilt_summary.get((row["section"], row["key"]), ("<missing>", "<missing>"))
        rebuilt_text = rebuilt_count + "|" + rebuilt_note
        put("summary", "summary row " + row["section"] + "|" + row["key"], rebuilt_text)
        if rebuilt_text != row["count"] + "|" + row["note"]:
            summary_misses += 1
    put("summary", "summary rows not reproduced", summary_misses)

    totals = (len(parts), verdict_tally[REC_LABEL], verdict_tally[PROBED_LABEL], len(blocks), len(located))
    return observed, totals


def assemble_records():
    observed, totals = compute_observed()
    expected_rows = load_expected_rows()
    records = []
    for row in expected_rows:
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
    parser.add_argument("--out", type=Path, default=OUTPUT_CSV)
    parser.add_argument("--check", action="store_true",
                        help="recompute in memory and compare with committed --out")
    args = parser.parse_args()
    records, totals = assemble_records()
    failures = [record for record in records if record["result"] != "MATCH"]
    if args.check:
        if load_rows(args.out) != records:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"checks={len(records)} matches={len(records) - len(failures)} mismatches={len(failures)}")
    print(f"parts={totals[0]} recoverable={totals[1]} probado={totals[2]} blocks={totals[3]} located={totals[4]}")
    for record in failures:
        print(f"MISMATCH {record['check_id']} {record['category']}: {record['description']} "
              f"expected={record['expected']} observed={record['observed']}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
