#!/usr/bin/env python3
"""dyn-404: independent recount of dyn-389, re-derived from source rows.

Every figure dyn-389 published for dyn-375/dyn-361/dyn-347/dyn-151
(151 checks, 30/46 recoverable, 16 probed without geometry, 439 blocks,
23 located, 0 malformed) is recomputed here from the committed dyn-129
census rows and the dyn-151 part/block rows. No dyn-389 aggregate feeds
an observed value: verdict, strongest evidence class and primitive
tokens are re-applied from the numeric part columns (the committed
``verdict``/``evidence_class``/``evidence_sources`` columns are only
validated as their own checks), block evidence text is rebuilt from
numeric block cells, and the dyn-151 summary is rebuilt from part/block
rows and compared only afterwards. The dyn-389 checks CSV supplies
only the expected side, after its sha256 is verified against the
published anchor ``bb1be79c...eeb6e8``.

Only committed CSVs under docs/evidence/data are read: no corpus
payload, no STEP, no runtime JSONL, no held-out v2. The single output
is docs/evidence/data/dyn-404-dyn389-recount-checks.csv (written by
default; --check recomputes in memory and compares with it).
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
OUTPUT = DATA / "dyn-404-dyn389-recount-checks.csv"
HEADER = ["check_id", "category", "description", "expected", "observed", "result"]
ANCHOR_SHA256 = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
ANCHOR_CANDIDATES = (
    DATA / "dyn-389-dyn375-recount-checks.csv",
    DATA / "dyn-375-dyn361-recount-checks.csv",
    DATA / "dyn-361-dyn347-recount-checks.csv",
    DATA / "dyn-347-dyn151-recount-checks.csv",
)
FRAME_KINDS = {"store-ausente", "no-e5-geometry"}
REC = "store-recuperable-con-evidencia"
PROB = "probado-sin-geometria"
DECIDERS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
FAMILY_OF = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
PALM = "model/PalmDown5motors2.CATPart"


def rows_of(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def digest_of(path):
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        hasher.update(handle.read())
    return hasher.hexdigest()


def integer(row, column):
    return int(row[column])


def derived_verdict(part):
    if any(integer(part, column) > 0 for column in DECIDERS):
        return REC
    return PROB


def derived_class(part):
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


def derived_tokens(part):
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


def block_evidence(block):
    pieces = []
    if integer(block, "pool_groups"):
        pieces.append(f"pool:{block['pool_groups']}")
    if integer(block, "vrec_hits"):
        pieces.append(f"vrec:{block['vrec_hits']}")
    if integer(block, "point_run") >= 3:
        pieces.append(f"points:{block['point_run']}")
    if integer(block, "node_records"):
        pieces.append(f"nodes:{block['node_records']}")
    if integer(block, "bag_tokens"):
        pieces.append(f"bag:{block['bag_tokens']}")
    return ";".join(pieces)


def load_anchor():
    for candidate in ANCHOR_CANDIDATES:
        if candidate.exists():
            if digest_of(candidate) != ANCHOR_SHA256:
                raise SystemExit(f"anchor sha256 mismatch: {candidate}")
            return rows_of(candidate)
    raise SystemExit("no dyn-389/dyn-375/dyn-361/dyn-347 anchor checks CSV found")


def compute_observed():
    census = rows_of(CENSUS)
    parts = rows_of(PARTS)
    blocks = rows_of(BLOCKS)
    summary = rows_of(SUMMARY)
    found = {}

    def put(category, description, value):
        found[(category, description)] = str(value)

    def put_clean(category, description, offenders):
        text = "0 offenders" if not offenders else f"{len(offenders)} offenders: {'; '.join(offenders[:3])}"
        put(category, description, text)

    for label, path in (
        ("dyn-129 census csv", CENSUS),
        ("dyn-151 parts csv", PARTS),
        ("dyn-151 blocks csv", BLOCKS),
        ("dyn-151 summary csv", SUMMARY),
    ):
        put("file_hash", f"{label} sha256", digest_of(path))

    frame = [row for row in census if row["disposition"] in FRAME_KINDS]
    frame_hashes = [row["sha256"] for row in frame]
    part_hashes = [part["sha256"] for part in parts]
    put("frame", "frame parts", len(frame))
    put("frame", "frame no-e5-geometry", sum(1 for row in frame if row["disposition"] == "no-e5-geometry"))
    put("frame", "frame store-ausente", sum(1 for row in frame if row["disposition"] == "store-ausente"))
    put("frame", "frame unique sha256", len(set(frame_hashes)))
    put("frame", "frame sha256 ascending", "yes" if frame_hashes == sorted(frame_hashes) else "no")
    put("frame", "parts sha256 equals frame set", "yes" if set(part_hashes) == set(frame_hashes) else "no")
    put("frame", "parts sha256 ascending in file order", "yes" if part_hashes == sorted(part_hashes) else "no")
    put("frame", "sample_rank sequence", "0..45" if [integer(part, "sample_rank") for part in parts] == list(range(46)) else "other")
    put("frame", "frame rows with split dev", sum(1 for row in frame if row["split"] == "dev"))

    census_by_hash = {row["sha256"]: row for row in census}
    field_offenders = []
    for part in parts:
        source = census_by_hash.get(part["sha256"])
        if source is None:
            field_offenders.append(part["path"])
            continue
        for column in ("path", "disposition", "error_class", "kind", "split"):
            if part[column] != source[column]:
                field_offenders.append(f"{part['path']}:{column}")
    put_clean("frame", "part fields match census row", field_offenders)

    absent = [row for row in frame if row["disposition"] == "store-ausente"]
    put("frame", "store-ausente with E5 records and no linked body (corrected note)", sum(1 for row in absent if integer(row, "e5_records") > 0 and integer(row, "e5_linked_bodies") == 0))
    put("frame", "store-ausente with a linked E5 body", sum(1 for row in absent if integer(row, "e5_linked_bodies") > 0))
    put("frame", "no-e5-geometry rows with zero E5 records", sum(1 for row in frame if row["disposition"] == "no-e5-geometry" and integer(row, "e5_records") == 0))

    verdict_by_hash = {}
    class_by_hash = {}
    verdict_offenders = []
    class_offenders = []
    source_offenders = []
    for part in parts:
        verdict = derived_verdict(part)
        strongest = derived_class(part)
        verdict_by_hash[part["sha256"]] = verdict
        class_by_hash[part["sha256"]] = strongest
        if part["verdict"] != verdict:
            verdict_offenders.append(part["path"])
        if part["evidence_class"] != strongest:
            class_offenders.append(part["path"])
        if part["evidence_sources"] != ";".join(derived_tokens(part)):
            source_offenders.append(part["path"])

    verdict_tally = Counter(verdict_by_hash.values())
    pair_tally = Counter((part["disposition"], verdict_by_hash[part["sha256"]]) for part in parts)
    put("verdict", "store-recuperable-con-evidencia parts", verdict_tally[REC])
    put("verdict", "probado-sin-geometria parts", verdict_tally[PROB])
    put("verdict", "verdict labels present", len(verdict_tally))
    put("verdict", "no-e5-geometry recoverable", pair_tally[("no-e5-geometry", REC)])
    put("verdict", "no-e5-geometry probado", pair_tally[("no-e5-geometry", PROB)])
    put("verdict", "store-ausente recoverable", pair_tally[("store-ausente", REC)])
    put("verdict", "store-ausente probado", pair_tally[("store-ausente", PROB)])
    put_clean("verdict", "verdict recomputed from deciding primitives", verdict_offenders)
    put_clean("evidence_class", "evidence_class recomputed from part totals", class_offenders)
    put_clean("evidence_class", "evidence_sources recomputed from part totals", source_offenders)

    class_tally = Counter(class_by_hash.values())
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        put("evidence_class", f"strongest class {label}", class_tally[label])
    put("evidence_class", "evidence classes sum to frame", sum(class_tally.values()))

    def parts_with(column, floor=1):
        return sum(1 for part in parts if integer(part, column) >= floor)

    put("evidence_total", "parts with pool primitive", parts_with("pool_groups"))
    put("evidence_total", "parts with vertex-record primitive", parts_with("vrec_hits"))
    put("evidence_total", "parts with node-record primitive", parts_with("node_records"))
    put("evidence_total", "parts with point-run primitive (>=3)", parts_with("point_run", 3))
    put("evidence_total", "parts with bag-rep primitive", parts_with("bag_tokens"))
    for column in DECIDERS:
        put("evidence_total", f"{column} part-union total", sum(integer(part, column) for part in parts))
    put("evidence_total", "point_run max over parts", max(integer(part, "point_run") for part in parts))

    outcome_tally = Counter(block["outcome"] for block in blocks)
    located = [block for block in blocks if block["outcome"] == "located"]
    put("block", "block rows", len(blocks))
    put("block", "located blocks", len(located))
    put("block", "blocks without a store (none)", outcome_tally["none"])
    put("block", "malformed blocks", outcome_tally["malformed"])
    put("block", "part spans_malformed sum", sum(integer(part, "spans_malformed") for part in parts))
    put("block", "located CATStdCont", sum(1 for block in located if block["block_name"] == "CATStdCont"))
    put("block", "located CATBRepModeContainer", sum(1 for block in located if block["block_name"] == "CATBRepModeContainer"))
    put("block", "located CATStdCont shipped", sum(1 for block in located if block["block_name"] == "CATStdCont" and block["tail_law"] == "shipped"))
    put("block", "located CATStdCont padded", sum(1 for block in located if block["block_name"] == "CATStdCont" and block["tail_law"] == "padded"))
    put("block", "located CATBRepModeContainer padded", sum(1 for block in located if block["block_name"] == "CATBRepModeContainer" and block["tail_law"] == "padded"))
    put("block", "parts with a CATSeeBodyCont block", len({block["sha256"] for block in blocks if block["block_name"] == "CATSeeBodyCont"}))
    put("block", "parts with a CATXDocLinkCont block", len({block["sha256"] for block in blocks if block["block_name"] == "CATXDocLinkCont"}))
    put("block", "located CATSeeBodyCont stores", sum(1 for block in located if block["block_name"] == "CATSeeBodyCont"))
    put("block", "located CATXDocLinkCont stores", sum(1 for block in located if block["block_name"] == "CATXDocLinkCont"))
    put("block", "located blocks elsewhere (other names)", sum(1 for block in located if block["block_name"] not in ("CATStdCont", "CATBRepModeContainer")))

    blocks_by_part = defaultdict(list)
    located_by_part = defaultdict(list)
    for block in blocks:
        blocks_by_part[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_by_part[block["sha256"]].append(block)

    count_offenders = []
    name_offenders = []
    family_offenders = []
    interval_offenders = []
    text_offenders = []
    size_offenders = []
    for part in parts:
        own = blocks_by_part.get(part["sha256"], [])
        if len(own) != integer(part, "n_blocks") or len(own) != integer(part, "blocks_probed"):
            count_offenders.append(part["path"])
            continue
        if Counter(block["block_name"] for block in own) != Counter(part["block_names"].split(";")):
            name_offenders.append(part["path"])
        for block in own:
            tag = f"{part['path']}:{block['block_start']}"
            if block["container_family"] != FAMILY_OF.get(block["block_name"], "other-container"):
                family_offenders.append(tag)
            if block_evidence(block) != block["evidence"]:
                text_offenders.append(tag)
            if block["outcome"] == "located":
                start = integer(block, "block_start")
                lo = integer(block, "body_lo")
                hi = integer(block, "body_hi")
                if not start <= lo < hi <= start + integer(block, "region_bytes"):
                    interval_offenders.append(tag)
                if integer(block, "body_bytes") != hi - lo:
                    size_offenders.append(tag)
    put_clean("cross_consistency", "part block count equals block rows", count_offenders)
    put_clean("cross_consistency", "part block_names equals block rows", name_offenders)
    put_clean("cross_consistency", "block container_family mapping", family_offenders)
    put_clean("cross_consistency", "located body interval inside block region", interval_offenders)
    put_clean("cross_consistency", "block evidence text from numeric cells", text_offenders)
    put_clean("cross_consistency", "block body_bytes equals body_hi-body_lo", size_offenders)
    put("cross_consistency", "block sha256 keys outside parts", len({block["sha256"] for block in blocks} - set(part_hashes)))
    all_keys = [(block["sha256"], block["block_start"]) for block in blocks]
    put("cross_consistency", "duplicate (sha256, block_start) block keys", len(all_keys) - len(set(all_keys)))

    span_offenders = []
    for part in parts:
        accounted = len(located_by_part.get(part["sha256"], [])) + integer(part, "self_named_spans") + integer(part, "outer_tail_shipped") + integer(part, "outer_tail_trimmed")
        if accounted != integer(part, "spans_located"):
            span_offenders.append(part["path"])
    put_clean("cross_consistency", "spans_located equals located+self-named+outer", span_offenders)
    put("span", "parts carrying a self-named span", sum(1 for part in parts if integer(part, "self_named_spans") > 0))
    put("span", "self-named spans total", sum(integer(part, "self_named_spans") for part in parts))
    put("span", "outer wrapper shipped parts", sum(integer(part, "outer_tail_shipped") for part in parts))
    put("span", "outer wrapper trimmed parts", sum(integer(part, "outer_tail_trimmed") for part in parts))
    put("span", "spans_located total over parts", sum(integer(part, "spans_located") for part in parts))

    overlap_offenders = []
    below_offenders = []
    for part in parts:
        own_located = located_by_part.get(part["sha256"], [])
        intervals = sorted((integer(block, "body_lo"), integer(block, "body_hi")) for block in own_located)
        if any(intervals[index][1] > intervals[index + 1][0] for index in range(len(intervals) - 1)):
            overlap_offenders.append(part["path"])
        for column in DECIDERS:
            if integer(part, column) < sum(integer(block, column) for block in own_located):
                below_offenders.append(f"{part['path']}:{column}")
        if integer(part, "point_run") < max((integer(block, "point_run") for block in own_located), default=0):
            below_offenders.append(f"{part['path']}:point_run")
    put_clean("union", "located block spans disjoint per part", overlap_offenders)
    put_clean("union", "part union totals at least located-block sums", below_offenders)

    located_hashes = {block["sha256"] for block in located}
    put("union", "parts with a located block", len(located_hashes))
    put("union", "parts with more than one located block", sum(1 for rows in located_by_part.values() if len(rows) > 1))
    put("union", "recoverable parts without a located block", sum(1 for part in parts if part["sha256"] not in located_hashes and verdict_by_hash[part["sha256"]] == REC))
    put("union", "probado parts without a located block", sum(1 for part in parts if part["sha256"] not in located_hashes and verdict_by_hash[part["sha256"]] == PROB))
    put_clean("union", "recoverable parts without located block are outer:trimmed only", [part["path"] for part in parts if part["sha256"] not in located_hashes and verdict_by_hash[part["sha256"]] == REC and part["located_sources"] != "outer:trimmed"])
    none_parts = [part for part in parts if class_by_hash[part["sha256"]] == "none"]
    put("union", "no-evidence (none) parts", len(none_parts))
    put_clean("union", "no-evidence parts are outer:trimmed only", [part["path"] for part in none_parts if part["located_sources"] != "outer:trimmed" or integer(part, "spans_located") != 1])
    for column in DECIDERS:
        put("union", f"located-block sum {column}", sum(integer(block, column) for block in located))
    put("union", "located-block point_run max", max((integer(block, "point_run") for block in located), default=0))

    palm = next((part for part in parts if part["path"] == PALM), None)
    put("palmdown", "PalmDown5motors2 in frame", "yes" if palm else "no")
    if palm is not None:
        palm_block = next((block for block in located_by_part.get(palm["sha256"], []) if block["block_name"] == "CATStdCont"), None)
        put("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        put("palmdown", "PalmDown5motors2 census failed_check", census_by_hash[palm["sha256"]]["failed_check"])
        put("palmdown", "PalmDown5motors2 census e5_records", integer(census_by_hash[palm["sha256"]], "e5_records"))
        put("palmdown", "PalmDown5motors2 verdict", verdict_by_hash[palm["sha256"]])
        put("palmdown", "PalmDown5motors2 has located CATStdCont", "yes" if palm_block else "no")
        if palm_block is not None:
            put("palmdown", "PalmDown5motors2 tail law", palm_block["tail_law"])
            put("palmdown", "PalmDown5motors2 block pool_groups", integer(palm_block, "pool_groups"))
            put("palmdown", "PalmDown5motors2 block vrec_hits", integer(palm_block, "vrec_hits"))
            put("palmdown", "PalmDown5motors2 block node_records", integer(palm_block, "node_records"))
            put("palmdown", "PalmDown5motors2 block point_run", integer(palm_block, "point_run"))
            put("palmdown", "PalmDown5motors2 block-to-union vrec delta", integer(palm, "vrec_hits") - integer(palm_block, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union pool_groups", integer(palm, "pool_groups"))
        put("palmdown", "PalmDown5motors2 union vrec_hits", integer(palm, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union node_records", integer(palm, "node_records"))
        put("palmdown", "PalmDown5motors2 union point_run", integer(palm, "point_run"))

    points_only = [part for part in parts if class_by_hash[part["sha256"]] == "point-run"]
    put("note_prose", "point-run-only parts", len(points_only))
    put("note_prose", "point-run-only parts stay probado", sum(1 for part in points_only if verdict_by_hash[part["sha256"]] == PROB))
    if points_only:
        peak = max(points_only, key=lambda part: integer(part, "point_run"))
        put("note_prose", "point-run-only max run", integer(peak, "point_run"))
        put("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance", "yes" if "CAAMaiUdfForMfgHoleInstance" in peak["path"] else "no")
    bag_only = [part for part in parts if class_by_hash[part["sha256"]] == "bag-rep"]
    put("note_prose", "bag-rep-only parts", len(bag_only))
    put("note_prose", "bag-rep-only basenames", ",".join(sorted(part["path"].split("/")[-1] for part in bag_only)))
    wt_parts = [part for part in parts if "WT15x54" in part["path"] or "WT18x179.5" in part["path"]]
    put("note_prose", "WT15x54/WT18x179.5 parts", len(wt_parts))
    put_clean("note_prose", "WT family: vrec>0, node_records=13, pool=0", [part["path"] for part in wt_parts if integer(part, "vrec_hits") == 0 or integer(part, "node_records") != 13 or integer(part, "pool_groups") != 0])
    non_std = [block for block in located if block["block_name"] != "CATStdCont"]
    put("note_prose", "non-CATStdCont located blocks", len(non_std))
    if non_std:
        sole = non_std[0]
        put("note_prose", "non-CATStdCont block name", sole["block_name"])
        put("note_prose", "non-CATStdCont part path", sole["path"])
        put("note_prose", "non-CATStdCont tail law", sole["tail_law"])
        put("note_prose", "non-CATStdCont node_records", integer(sole, "node_records"))
        put("note_prose", "non-CATStdCont pool and vrec both zero", "yes" if integer(sole, "pool_groups") == 0 and integer(sole, "vrec_hits") == 0 else "no")

    rebuilt = {}

    def emit(section, key, count, note=""):
        rebuilt[(section, key)] = (str(count), note)

    emit("frame", "parts", len(parts), "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
    for key, count in sorted(Counter(part["disposition"] for part in parts).items()):
        emit("frame_disposition", key, count)
    for key, count in sorted(verdict_tally.items()):
        emit("verdict", key, count)
    for (disposition, verdict), count in sorted(pair_tally.items()):
        emit("disposition_verdict", f"{disposition}|{verdict}", count)
    token_tally = Counter()
    for part in parts:
        token_tally.update(derived_tokens(part))
    for key, count in sorted(token_tally.items()):
        emit("evidence_parts", key, count, "parts with this primitive")
    for key, count in sorted(class_tally.items()):
        emit("evidence_class", key, count, "strongest evidence per part")
    for key, count in sorted(outcome_tally.items()):
        emit("block_outcome", key, count)
    family_tally = Counter(FAMILY_OF.get(block["block_name"], "other-container") for block in located)
    for key, count in sorted(family_tally.items()):
        emit("located_container", key, count)
    emit("block_total", "probed", len(blocks))
    for column in DECIDERS:
        emit("evidence_total", column, sum(integer(part, column) for part in parts))
    emit("evidence_total", "point_run_max", max((integer(part, "point_run") for part in parts), default=0))

    put("summary", "committed summary rows", len(summary))
    put("summary", "summary header", ",".join(summary[0].keys()) if summary else "")
    put("summary", "rebuilt summary rows", len(rebuilt))
    misses = 0
    for summary_row in summary:
        got = rebuilt.get((summary_row["section"], summary_row["key"]), ("<missing>", "<missing>"))
        joined = f"{got[0]}|{got[1]}"
        put("summary", f"summary row {summary_row['section']}|{summary_row['key']}", joined)
        misses += joined != f"{summary_row['count']}|{summary_row['note']}"
    put("summary", "summary rows not reproduced", misses)

    totals = {
        "parts": len(parts),
        "recoverable": verdict_tally[REC],
        "probado": verdict_tally[PROB],
        "blocks": len(blocks),
        "located": len(located),
    }
    return found, totals


def build_records():
    anchor = load_anchor()
    observed_map, totals = compute_observed()
    records = []
    for anchor_row in anchor:
        observed = observed_map.get((anchor_row["category"], anchor_row["description"]), "<missing>")
        records.append({
            "check_id": anchor_row["check_id"],
            "category": anchor_row["category"],
            "description": anchor_row["description"],
            "expected": anchor_row["expected"],
            "observed": observed,
            "result": "MATCH" if observed == anchor_row["expected"] else "MISMATCH",
        })
    return records, totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="recompute in memory and compare with committed --out")
    args = parser.parse_args()
    records, totals = build_records()
    failures = [record for record in records if record["result"] != "MATCH"]
    if args.check:
        if rows_of(args.out) != records:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"checks={len(records)} matches={len(records) - len(failures)} mismatches={len(failures)}")
    print(f"parts={totals['parts']} recoverable={totals['recoverable']} probado={totals['probado']} blocks={totals['blocks']} located={totals['located']}")
    for record in failures:
        print(f"MISMATCH {record['check_id']} {record['category']}: {record['description']} expected={record['expected']} observed={record['observed']}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
