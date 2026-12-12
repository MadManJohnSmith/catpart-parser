#!/usr/bin/env python3
"""dyn-681: independent recount of dyn-665, re-derived from source rows.

All 151 figures published by dyn-665 (`dyn-665-dyn653-recount`, itself a
recount of dyn-653) are recomputed here from the committed dyn-129 census
rows and the dyn-151 part/block rows. The verdict rule, the strongest
evidence class ladder, the primitive tokens, the block evidence text and
the container families are re-applied from the numeric cells and block
names of each source row; the 30 dyn-151 summary rows are rebuilt from
parts and blocks and compared at the end. No published aggregate feeds an
observed value: the dyn-665 checks CSV is loaded only as the expected
side, after every observed value is computed, and only once its sha256
has been verified against the anchor bb1be79c...eeb6e8 (dyn-665 is
byte-identical to dyn-653/dyn-637 under that anchor, so the script also
accepts those committed copies when the dyn-665 branch has not merged).

Reads only committed CSVs under docs/evidence/data: no corpus payload, no
STEP, no runtime JSONL, no held-out v2. Default mode writes the single
output CSV; --check recomputes in memory and compares without writing.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
DATA_DIR = REPO / "docs" / "evidence" / "data"
CENSUS_PATH = DATA_DIR / "dyn-129-census.csv"
PARTS_PATH = DATA_DIR / "dyn-151-store-probes.csv"
BLOCKS_PATH = DATA_DIR / "dyn-151-store-probes-blocks.csv"
SUMMARY_PATH = DATA_DIR / "dyn-151-store-probes-summary.csv"
OUT_PATH = DATA_DIR / "dyn-681-dyn665-recount-checks.csv"
COLUMNS = ["check_id", "category", "description", "expected", "observed", "result"]
ANCHOR = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
EXPECTED_SOURCES = (
    DATA_DIR / "dyn-665-dyn653-recount-checks.csv",
    DATA_DIR / "dyn-653-dyn637-recount-checks.csv",
    DATA_DIR / "dyn-637-dyn626-recount-checks.csv",
    DATA_DIR / "dyn-626-dyn611-recount-checks.csv",
    DATA_DIR / "dyn-611-dyn599-recount-checks.csv",
)
FRAME_KINDS = {"store-ausente", "no-e5-geometry"}
DECIDERS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
RECOVERED = "store-recuperable-con-evidencia"
UNPROBED = "probado-sin-geometria"
FAMILY_OF = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
LADDER = (
    ("pool_groups", "pool"),
    ("vrec_hits", "vertex-records"),
    ("node_records", "topology"),
    ("bag_tokens", "bag-rep"),
)


def read_rows(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def intval(row, name):
    return int(row[name])


def verdict_from(part):
    return RECOVERED if any(intval(part, c) > 0 for c in DECIDERS) else UNPROBED


def strongest_from(part):
    for column, label in LADDER:
        if intval(part, column) > 0:
            return label
    return "point-run" if intval(part, "point_run") >= 3 else "none"


def tokens_from(part):
    found = []
    if intval(part, "pool_groups") > 0:
        found.append("pool")
    if intval(part, "vrec_hits") > 0:
        found.append("vrec")
    if intval(part, "point_run") >= 3:
        found.append("points")
    if intval(part, "node_records") > 0:
        found.append("nodes")
    if intval(part, "bag_tokens") > 0:
        found.append("bag")
    return found


def evidence_text(block):
    chunks = []
    if intval(block, "pool_groups") > 0:
        chunks.append(f"pool:{block['pool_groups']}")
    if intval(block, "vrec_hits") > 0:
        chunks.append(f"vrec:{block['vrec_hits']}")
    if intval(block, "point_run") >= 3:
        chunks.append(f"points:{block['point_run']}")
    if intval(block, "node_records") > 0:
        chunks.append(f"nodes:{block['node_records']}")
    if intval(block, "bag_tokens") > 0:
        chunks.append(f"bag:{block['bag_tokens']}")
    return ";".join(chunks)


def expected_rows():
    for candidate in EXPECTED_SOURCES:
        if candidate.exists():
            if sha256_of(candidate) != ANCHOR:
                raise SystemExit(f"anchor sha256 mismatch, refusing: {candidate}")
            return read_rows(candidate)
    raise SystemExit("no anchored dyn-665/dyn-653/dyn-637/dyn-626/dyn-611 checks CSV found")


def compute_observed():
    census = read_rows(CENSUS_PATH)
    parts = read_rows(PARTS_PATH)
    blocks = read_rows(BLOCKS_PATH)
    summary = read_rows(SUMMARY_PATH)
    seen = {}

    def record(category, description, value):
        seen[(category, description)] = str(value)

    def record_clean(category, description, bad):
        if bad:
            record(category, description, f"{len(bad)} offenders: {'; '.join(bad[:3])}")
        else:
            record(category, description, "0 offenders")

    for label, path in (
        ("dyn-129 census csv", CENSUS_PATH),
        ("dyn-151 parts csv", PARTS_PATH),
        ("dyn-151 blocks csv", BLOCKS_PATH),
        ("dyn-151 summary csv", SUMMARY_PATH),
    ):
        record("file_hash", label + " sha256", sha256_of(path))

    frame = [r for r in census if r["disposition"] in FRAME_KINDS]
    frame_hashes = [r["sha256"] for r in frame]
    part_hashes = [p["sha256"] for p in parts]
    record("frame", "frame parts", len(frame))
    record("frame", "frame no-e5-geometry", sum(r["disposition"] == "no-e5-geometry" for r in frame))
    record("frame", "frame store-ausente", sum(r["disposition"] == "store-ausente" for r in frame))
    record("frame", "frame unique sha256", len(set(frame_hashes)))
    record("frame", "frame sha256 ascending", "yes" if frame_hashes == sorted(frame_hashes) else "no")
    record("frame", "parts sha256 equals frame set", "yes" if set(part_hashes) == set(frame_hashes) else "no")
    record("frame", "parts sha256 ascending in file order", "yes" if part_hashes == sorted(part_hashes) else "no")
    record("frame", "sample_rank sequence", "0..45" if [intval(p, "sample_rank") for p in parts] == list(range(len(parts))) else "other")
    record("frame", "frame rows with split dev", sum(r["split"] == "dev" for r in frame))

    census_by_hash = {r["sha256"]: r for r in census}
    field_bad = []
    for part in parts:
        src = census_by_hash.get(part["sha256"])
        if src is None:
            field_bad.append(part["path"])
            continue
        for column in ("path", "disposition", "error_class", "kind", "split"):
            if part[column] != src[column]:
                field_bad.append(part["path"] + ":" + column)
    record_clean("frame", "part fields match census row", field_bad)

    absent = [r for r in frame if r["disposition"] == "store-ausente"]
    record("frame", "store-ausente with E5 records and no linked body (corrected note)",
           sum(intval(r, "e5_records") > 0 and intval(r, "e5_linked_bodies") == 0 for r in absent))
    record("frame", "store-ausente with a linked E5 body",
           sum(intval(r, "e5_linked_bodies") > 0 for r in absent))
    record("frame", "no-e5-geometry rows with zero E5 records",
           sum(r["disposition"] == "no-e5-geometry" and intval(r, "e5_records") == 0 for r in frame))

    moved = {}
    strongest = {}
    verdict_bad, class_bad, token_bad = [], [], []
    for part in parts:
        verdict = verdict_from(part)
        klass = strongest_from(part)
        moved[part["sha256"]] = verdict
        strongest[part["sha256"]] = klass
        if part["verdict"] != verdict:
            verdict_bad.append(part["path"])
        if part["evidence_class"] != klass:
            class_bad.append(part["path"])
        if part["evidence_sources"] != ";".join(tokens_from(part)):
            token_bad.append(part["path"])

    verdict_counts = Counter(moved.values())
    pair_counts = Counter((p["disposition"], moved[p["sha256"]]) for p in parts)
    record("verdict", "store-recuperable-con-evidencia parts", verdict_counts[RECOVERED])
    record("verdict", "probado-sin-geometria parts", verdict_counts[UNPROBED])
    record("verdict", "verdict labels present", len(verdict_counts))
    record("verdict", "no-e5-geometry recoverable", pair_counts[("no-e5-geometry", RECOVERED)])
    record("verdict", "no-e5-geometry probado", pair_counts[("no-e5-geometry", UNPROBED)])
    record("verdict", "store-ausente recoverable", pair_counts[("store-ausente", RECOVERED)])
    record("verdict", "store-ausente probado", pair_counts[("store-ausente", UNPROBED)])
    record_clean("verdict", "verdict recomputed from deciding primitives", verdict_bad)
    record_clean("evidence_class", "evidence_class recomputed from part totals", class_bad)
    record_clean("evidence_class", "evidence_sources recomputed from part totals", token_bad)

    class_counts = Counter(strongest.values())
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        record("evidence_class", "strongest class " + label, class_counts[label])
    record("evidence_class", "evidence classes sum to frame", sum(class_counts.values()))

    record("evidence_total", "parts with pool primitive", sum(intval(p, "pool_groups") >= 1 for p in parts))
    record("evidence_total", "parts with vertex-record primitive", sum(intval(p, "vrec_hits") >= 1 for p in parts))
    record("evidence_total", "parts with node-record primitive", sum(intval(p, "node_records") >= 1 for p in parts))
    record("evidence_total", "parts with point-run primitive (>=3)", sum(intval(p, "point_run") >= 3 for p in parts))
    record("evidence_total", "parts with bag-rep primitive", sum(intval(p, "bag_tokens") >= 1 for p in parts))
    for column in DECIDERS:
        record("evidence_total", column + " part-union total", sum(intval(p, column) for p in parts))
    record("evidence_total", "point_run max over parts", max(intval(p, "point_run") for p in parts))

    outcome_counts = Counter(b["outcome"] for b in blocks)
    hit_blocks = [b for b in blocks if b["outcome"] == "located"]
    record("block", "block rows", len(blocks))
    record("block", "located blocks", len(hit_blocks))
    record("block", "blocks without a store (none)", outcome_counts["none"])
    record("block", "malformed blocks", outcome_counts["malformed"])
    record("block", "part spans_malformed sum", sum(intval(p, "spans_malformed") for p in parts))
    record("block", "located CATStdCont", sum(b["block_name"] == "CATStdCont" for b in hit_blocks))
    record("block", "located CATBRepModeContainer",
           sum(b["block_name"] == "CATBRepModeContainer" for b in hit_blocks))
    record("block", "located CATStdCont shipped",
           sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped" for b in hit_blocks))
    record("block", "located CATStdCont padded",
           sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "padded" for b in hit_blocks))
    record("block", "located CATBRepModeContainer padded",
           sum(b["block_name"] == "CATBRepModeContainer" and b["tail_law"] == "padded" for b in hit_blocks))
    record("block", "parts with a CATSeeBodyCont block",
           len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
    record("block", "parts with a CATXDocLinkCont block",
           len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
    record("block", "located CATSeeBodyCont stores",
           sum(b["block_name"] == "CATSeeBodyCont" for b in hit_blocks))
    record("block", "located CATXDocLinkCont stores",
           sum(b["block_name"] == "CATXDocLinkCont" for b in hit_blocks))
    record("block", "located blocks elsewhere (other names)",
           sum(b["block_name"] not in ("CATStdCont", "CATBRepModeContainer") for b in hit_blocks))

    blocks_by_part = defaultdict(list)
    hits_by_part = defaultdict(list)
    for block in blocks:
        blocks_by_part[block["sha256"]].append(block)
        if block["outcome"] == "located":
            hits_by_part[block["sha256"]].append(block)

    bad_count, bad_names, bad_family = [], [], []
    bad_interval, bad_text, bad_size = [], [], []
    for part in parts:
        own = blocks_by_part.get(part["sha256"], [])
        if len(own) != intval(part, "n_blocks") or len(own) != intval(part, "blocks_probed"):
            bad_count.append(part["path"])
        if Counter(b["block_name"] for b in own) != Counter(part["block_names"].split(";")):
            bad_names.append(part["path"])
        for block in own:
            tag = part["path"] + ":" + block["block_start"]
            if block["container_family"] != FAMILY_OF.get(block["block_name"], "other-container"):
                bad_family.append(tag)
            if evidence_text(block) != block["evidence"]:
                bad_text.append(tag)
            if block["outcome"] == "located":
                lo, hi = intval(block, "body_lo"), intval(block, "body_hi")
                start = intval(block, "block_start")
                if not start <= lo < hi <= start + intval(block, "region_bytes"):
                    bad_interval.append(tag)
                if intval(block, "body_bytes") != hi - lo:
                    bad_size.append(tag)
    record_clean("cross_consistency", "part block count equals block rows", bad_count)
    record_clean("cross_consistency", "part block_names equals block rows", bad_names)
    record_clean("cross_consistency", "block container_family mapping", bad_family)
    record_clean("cross_consistency", "located body interval inside block region", bad_interval)
    record_clean("cross_consistency", "block evidence text from numeric cells", bad_text)
    record_clean("cross_consistency", "block body_bytes equals body_hi-body_lo", bad_size)
    record("cross_consistency", "block sha256 keys outside parts",
           len({b["sha256"] for b in blocks} - set(part_hashes)))
    block_keys = [(b["sha256"], b["block_start"]) for b in blocks]
    record("cross_consistency", "duplicate (sha256, block_start) block keys",
           len(block_keys) - len(set(block_keys)))

    bad_spans = []
    for part in parts:
        recomputed = (len(hits_by_part.get(part["sha256"], [])) + intval(part, "self_named_spans")
                      + intval(part, "outer_tail_shipped") + intval(part, "outer_tail_trimmed"))
        if recomputed != intval(part, "spans_located"):
            bad_spans.append(part["path"])
    record_clean("cross_consistency", "spans_located equals located+self-named+outer", bad_spans)
    record("span", "parts carrying a self-named span",
           sum(intval(p, "self_named_spans") > 0 for p in parts))
    record("span", "self-named spans total", sum(intval(p, "self_named_spans") for p in parts))
    record("span", "outer wrapper shipped parts", sum(intval(p, "outer_tail_shipped") for p in parts))
    record("span", "outer wrapper trimmed parts", sum(intval(p, "outer_tail_trimmed") for p in parts))
    record("span", "spans_located total over parts", sum(intval(p, "spans_located") for p in parts))

    bad_overlap, bad_below = [], []
    for part in parts:
        own_hits = hits_by_part.get(part["sha256"], [])
        spans = sorted((intval(b, "body_lo"), intval(b, "body_hi")) for b in own_hits)
        if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
            bad_overlap.append(part["path"])
        for column in DECIDERS:
            if intval(part, column) < sum(intval(b, column) for b in own_hits):
                bad_below.append(part["path"] + ":" + column)
        if intval(part, "point_run") < max((intval(b, "point_run") for b in own_hits), default=0):
            bad_below.append(part["path"] + ":point_run")
    record_clean("union", "located block spans disjoint per part", bad_overlap)
    record_clean("union", "part union totals at least located-block sums", bad_below)

    hit_hashes = {b["sha256"] for b in hit_blocks}
    record("union", "parts with a located block", len(hit_hashes))
    record("union", "parts with more than one located block",
           sum(len(found) > 1 for found in hits_by_part.values()))
    record("union", "recoverable parts without a located block",
           sum(p["sha256"] not in hit_hashes and moved[p["sha256"]] == RECOVERED for p in parts))
    record("union", "probado parts without a located block",
           sum(p["sha256"] not in hit_hashes and moved[p["sha256"]] == UNPROBED for p in parts))
    record_clean("union", "recoverable parts without located block are outer:trimmed only",
                 [p["path"] for p in parts if p["sha256"] not in hit_hashes
                  and moved[p["sha256"]] == RECOVERED and p["located_sources"] != "outer:trimmed"])
    bare = [p for p in parts if strongest[p["sha256"]] == "none"]
    record("union", "no-evidence (none) parts", len(bare))
    record_clean("union", "no-evidence parts are outer:trimmed only",
                 [p["path"] for p in bare
                  if p["located_sources"] != "outer:trimmed" or intval(p, "spans_located") != 1])
    for column in DECIDERS:
        record("union", "located-block sum " + column, sum(intval(b, column) for b in hit_blocks))
    record("union", "located-block point_run max",
           max((intval(b, "point_run") for b in hit_blocks), default=0))

    palm = next((p for p in parts if p["path"] == "model/PalmDown5motors2.CATPart"), None)
    record("palmdown", "PalmDown5motors2 in frame", "yes" if palm else "no")
    if palm is not None:
        palm_hits = [b for b in hits_by_part.get(palm["sha256"], []) if b["block_name"] == "CATStdCont"]
        palm_block = palm_hits[0] if palm_hits else None
        palm_census = census_by_hash[palm["sha256"]]
        record("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        record("palmdown", "PalmDown5motors2 census failed_check", palm_census["failed_check"])
        record("palmdown", "PalmDown5motors2 census e5_records", intval(palm_census, "e5_records"))
        record("palmdown", "PalmDown5motors2 verdict", moved[palm["sha256"]])
        record("palmdown", "PalmDown5motors2 has located CATStdCont", "yes" if palm_block else "no")
        if palm_block is not None:
            record("palmdown", "PalmDown5motors2 tail law", palm_block["tail_law"])
            record("palmdown", "PalmDown5motors2 block pool_groups", intval(palm_block, "pool_groups"))
            record("palmdown", "PalmDown5motors2 block vrec_hits", intval(palm_block, "vrec_hits"))
            record("palmdown", "PalmDown5motors2 block node_records", intval(palm_block, "node_records"))
            record("palmdown", "PalmDown5motors2 block point_run", intval(palm_block, "point_run"))
            record("palmdown", "PalmDown5motors2 block-to-union vrec delta",
                   intval(palm, "vrec_hits") - intval(palm_block, "vrec_hits"))
        record("palmdown", "PalmDown5motors2 union pool_groups", intval(palm, "pool_groups"))
        record("palmdown", "PalmDown5motors2 union vrec_hits", intval(palm, "vrec_hits"))
        record("palmdown", "PalmDown5motors2 union node_records", intval(palm, "node_records"))
        record("palmdown", "PalmDown5motors2 union point_run", intval(palm, "point_run"))

    points_only = [p for p in parts if strongest[p["sha256"]] == "point-run"]
    record("note_prose", "point-run-only parts", len(points_only))
    record("note_prose", "point-run-only parts stay probado",
           sum(moved[p["sha256"]] == UNPROBED for p in points_only))
    if points_only:
        peak = max(points_only, key=lambda p: intval(p, "point_run"))
        record("note_prose", "point-run-only max run", intval(peak, "point_run"))
        record("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
               "yes" if "CAAMaiUdfForMfgHoleInstance" in peak["path"] else "no")
    bag_only = [p for p in parts if strongest[p["sha256"]] == "bag-rep"]
    record("note_prose", "bag-rep-only parts", len(bag_only))
    record("note_prose", "bag-rep-only basenames",
           ",".join(sorted(p["path"].split("/")[-1] for p in bag_only)))
    wt_parts = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    record("note_prose", "WT15x54/WT18x179.5 parts", len(wt_parts))
    record_clean("note_prose", "WT family: vrec>0, node_records=13, pool=0",
                 [p["path"] for p in wt_parts if intval(p, "vrec_hits") == 0
                  or intval(p, "node_records") != 13 or intval(p, "pool_groups") != 0])
    non_std = [b for b in hit_blocks if b["block_name"] != "CATStdCont"]
    record("note_prose", "non-CATStdCont located blocks", len(non_std))
    if non_std:
        sole = non_std[0]
        record("note_prose", "non-CATStdCont block name", sole["block_name"])
        record("note_prose", "non-CATStdCont part path", sole["path"])
        record("note_prose", "non-CATStdCont tail law", sole["tail_law"])
        record("note_prose", "non-CATStdCont node_records", intval(sole, "node_records"))
        record("note_prose", "non-CATStdCont pool and vrec both zero",
               "yes" if intval(sole, "pool_groups") == 0 and intval(sole, "vrec_hits") == 0 else "no")

    rebuilt = {}

    def emit(section, key, count, note=""):
        rebuilt[(section, key)] = (str(count), note)

    emit("frame", "parts", len(parts),
         "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
    for key, qty in sorted(Counter(p["disposition"] for p in parts).items()):
        emit("frame_disposition", key, qty)
    for key, qty in sorted(verdict_counts.items()):
        emit("verdict", key, qty)
    for (disp, verd), qty in sorted(pair_counts.items()):
        emit("disposition_verdict", disp + "|" + verd, qty)
    token_counts = Counter()
    for part in parts:
        token_counts.update(tokens_from(part))
    for key, qty in sorted(token_counts.items()):
        emit("evidence_parts", key, qty, "parts with this primitive")
    for key, qty in sorted(class_counts.items()):
        emit("evidence_class", key, qty, "strongest evidence per part")
    for key, qty in sorted(outcome_counts.items()):
        emit("block_outcome", key, qty)
    family_counts = Counter(FAMILY_OF.get(b["block_name"], "other-container") for b in hit_blocks)
    for key, qty in sorted(family_counts.items()):
        emit("located_container", key, qty)
    emit("block_total", "probed", len(blocks))
    for column in DECIDERS:
        emit("evidence_total", column, sum(intval(p, column) for p in parts))
    emit("evidence_total", "point_run_max", max((intval(p, "point_run") for p in parts), default=0))

    record("summary", "committed summary rows", len(summary))
    with SUMMARY_PATH.open(newline="", encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    record("summary", "summary header", ",".join(header))
    record("summary", "rebuilt summary rows", len(rebuilt))
    misses = 0
    for row in summary:
        qty, note = rebuilt.get((row["section"], row["key"]), ("<missing>", "<missing>"))
        text = qty + "|" + note
        record("summary", "summary row " + row["section"] + "|" + row["key"], text)
        if text != row["count"] + "|" + row["note"]:
            misses += 1
    record("summary", "summary rows not reproduced", misses)

    headcounts = (len(parts), verdict_counts[RECOVERED], verdict_counts[UNPROBED],
                  len(blocks), len(hit_blocks))
    return seen, headcounts


def build_records():
    observed, headcounts = compute_observed()
    rows = []
    for row in expected_rows():
        got = observed.get((row["category"], row["description"]), "<missing>")
        rows.append({
            "check_id": row["check_id"],
            "category": row["category"],
            "description": row["description"],
            "expected": row["expected"],
            "observed": got,
            "result": "MATCH" if got == row["expected"] else "MISMATCH",
        })
    return rows, headcounts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--check", action="store_true",
                        help="recompute in memory and compare against the committed --out")
    args = parser.parse_args(argv)
    rows, (n_parts, n_rec, n_probed, n_blocks, n_hit) = build_records()
    bad = [r for r in rows if r["result"] != "MATCH"]
    if args.check:
        if read_rows(args.out) != rows:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print(f"checks={len(rows)} matches={len(rows) - len(bad)} mismatches={len(bad)}")
    print(f"parts={n_parts} recoverable={n_rec} probado={n_probed} blocks={n_blocks} located={n_hit}")
    for row in bad:
        print(f"MISMATCH {row['check_id']} {row['category']}: {row['description']} "
              f"expected={row['expected']} observed={row['observed']}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
