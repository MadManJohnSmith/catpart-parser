#!/usr/bin/env python3
"""dyn-389: third-order recount of dyn-375, re-derived from source rows.

Every figure published by dyn-375 for dyn-361/dyn-347/dyn-151 (151 checks,
30/46 recoverable, 16 probed without geometry, 439 blocks, 23 located,
0 malformed) is recomputed here from the committed dyn-129 census rows
and the dyn-151 part/block rows. No dyn-375 aggregate feeds an observed
value: the reference checks CSV supplies only the expected side, after
its sha256 is verified against the published anchor. The dyn-151 summary
rows are rebuilt from the part/block rows and compared only afterwards.

Only committed CSVs under docs/evidence/data are read: no corpus payload,
no STEP, no runtime JSONL, no held-out v2. The single output is
docs/evidence/data/dyn-389-dyn375-recount-checks.csv (written by default;
--check recomputes in memory and compares with the committed file).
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
OUTPUT_PATH = DATA / "dyn-389-dyn375-recount-checks.csv"
HEADER = ["check_id", "category", "description", "expected", "observed", "result"]
ANCHOR_SHA256 = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
ANCHOR_CANDIDATES = (
    DATA / "dyn-375-dyn361-recount-checks.csv",
    DATA / "dyn-361-dyn347-recount-checks.csv",
    DATA / "dyn-347-dyn151-recount-checks.csv",
)
FRAME_DISPOSITIONS = {"store-ausente", "no-e5-geometry"}
REC = "store-recuperable-con-evidencia"
PROB = "probado-sin-geometria"
DECIDERS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
FAMILY_OF = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
PALM = "model/PalmDown5motors2.CATPart"


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def sha_of(path):
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def num(row, col):
    return int(row[col])


def strongest(part):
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


def tokens_of(part):
    out = []
    if num(part, "pool_groups") > 0:
        out.append("pool")
    if num(part, "vrec_hits") > 0:
        out.append("vrec")
    if num(part, "point_run") >= 3:
        out.append("points")
    if num(part, "node_records") > 0:
        out.append("nodes")
    if num(part, "bag_tokens") > 0:
        out.append("bag")
    return out


def evidence_of(block):
    bits = []
    if num(block, "pool_groups"):
        bits.append(f"pool:{block['pool_groups']}")
    if num(block, "vrec_hits"):
        bits.append(f"vrec:{block['vrec_hits']}")
    if num(block, "point_run") >= 3:
        bits.append(f"points:{block['point_run']}")
    if num(block, "node_records"):
        bits.append(f"nodes:{block['node_records']}")
    if num(block, "bag_tokens"):
        bits.append(f"bag:{block['bag_tokens']}")
    return ";".join(bits)


def verdict_of(part):
    return REC if any(num(part, c) > 0 for c in DECIDERS) else PROB


def load_anchor():
    for cand in ANCHOR_CANDIDATES:
        if cand.exists():
            if sha_of(cand) != ANCHOR_SHA256:
                raise SystemExit(f"anchor sha256 mismatch: {cand}")
            return read_csv(cand)
    raise SystemExit("no dyn-375/dyn-361/dyn-347 anchor checks CSV found")


def compute_all():
    census = read_csv(CENSUS_PATH)
    parts = read_csv(PARTS_PATH)
    blocks = read_csv(BLOCKS_PATH)
    summary = read_csv(SUMMARY_PATH)
    found = {}

    def record(cat, desc, val):
        found[(cat, desc)] = str(val)

    def record_clean(cat, desc, bad):
        txt = "0 offenders" if not bad else f"{len(bad)} offenders: {'; '.join(bad[:3])}"
        record(cat, desc, txt)

    for label, path in (
        ("dyn-129 census csv", CENSUS_PATH),
        ("dyn-151 parts csv", PARTS_PATH),
        ("dyn-151 blocks csv", BLOCKS_PATH),
        ("dyn-151 summary csv", SUMMARY_PATH),
    ):
        record("file_hash", f"{label} sha256", sha_of(path))

    frame = [r for r in census if r["disposition"] in FRAME_DISPOSITIONS]
    frame_hashes = [r["sha256"] for r in frame]
    part_hashes = [p["sha256"] for p in parts]
    record("frame", "frame parts", len(frame))
    record("frame", "frame no-e5-geometry", sum(1 for r in frame if r["disposition"] == "no-e5-geometry"))
    record("frame", "frame store-ausente", sum(1 for r in frame if r["disposition"] == "store-ausente"))
    record("frame", "frame unique sha256", len(set(frame_hashes)))
    record("frame", "frame sha256 ascending", "yes" if frame_hashes == sorted(frame_hashes) else "no")
    record("frame", "parts sha256 equals frame set", "yes" if set(part_hashes) == set(frame_hashes) else "no")
    record("frame", "parts sha256 ascending in file order", "yes" if part_hashes == sorted(part_hashes) else "no")
    record("frame", "sample_rank sequence", "0..45" if [num(p, "sample_rank") for p in parts] == list(range(46)) else "other")
    record("frame", "frame rows with split dev", sum(1 for r in frame if r["split"] == "dev"))

    census_by_hash = {r["sha256"]: r for r in census}
    mismatched_fields = []
    for part in parts:
        crow = census_by_hash.get(part["sha256"])
        if crow is None:
            mismatched_fields.append(part["path"])
            continue
        for col in ("path", "disposition", "error_class", "kind", "split"):
            if part[col] != crow[col]:
                mismatched_fields.append(f"{part['path']}:{col}")
    record_clean("frame", "part fields match census row", mismatched_fields)

    absent = [r for r in frame if r["disposition"] == "store-ausente"]
    record("frame", "store-ausente with E5 records and no linked body (corrected note)", sum(1 for r in absent if num(r, "e5_records") > 0 and num(r, "e5_linked_bodies") == 0))
    record("frame", "store-ausente with a linked E5 body", sum(1 for r in absent if num(r, "e5_linked_bodies") > 0))
    record("frame", "no-e5-geometry rows with zero E5 records", sum(1 for r in frame if r["disposition"] == "no-e5-geometry" and num(r, "e5_records") == 0))

    derived_verdict = {}
    derived_class = {}
    bad_verdict, bad_class, bad_sources = [], [], []
    for part in parts:
        v = verdict_of(part)
        c = strongest(part)
        derived_verdict[part["sha256"]] = v
        derived_class[part["sha256"]] = c
        if part["verdict"] != v:
            bad_verdict.append(part["path"])
        if part["evidence_class"] != c:
            bad_class.append(part["path"])
        if part["evidence_sources"] != ";".join(tokens_of(part)):
            bad_sources.append(part["path"])

    tally_verdict = Counter(p["verdict"] for p in parts)
    tally_pair = Counter((p["disposition"], p["verdict"]) for p in parts)
    record("verdict", "store-recuperable-con-evidencia parts", tally_verdict[REC])
    record("verdict", "probado-sin-geometria parts", tally_verdict[PROB])
    record("verdict", "verdict labels present", len(tally_verdict))
    record("verdict", "no-e5-geometry recoverable", tally_pair[("no-e5-geometry", REC)])
    record("verdict", "no-e5-geometry probado", tally_pair[("no-e5-geometry", PROB)])
    record("verdict", "store-ausente recoverable", tally_pair[("store-ausente", REC)])
    record("verdict", "store-ausente probado", tally_pair[("store-ausente", PROB)])
    record_clean("verdict", "verdict recomputed from deciding primitives", bad_verdict)
    record_clean("evidence_class", "evidence_class recomputed from part totals", bad_class)
    record_clean("evidence_class", "evidence_sources recomputed from part totals", bad_sources)

    tally_class = Counter(derived_class[p["sha256"]] for p in parts)
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        record("evidence_class", f"strongest class {label}", tally_class[label])
    record("evidence_class", "evidence classes sum to frame", sum(tally_class.values()))

    def with_min(col, floor=1):
        return sum(1 for p in parts if num(p, col) >= floor)

    record("evidence_total", "parts with pool primitive", with_min("pool_groups"))
    record("evidence_total", "parts with vertex-record primitive", with_min("vrec_hits"))
    record("evidence_total", "parts with node-record primitive", with_min("node_records"))
    record("evidence_total", "parts with point-run primitive (>=3)", with_min("point_run", 3))
    record("evidence_total", "parts with bag-rep primitive", with_min("bag_tokens"))
    for col in DECIDERS:
        record("evidence_total", f"{col} part-union total", sum(num(p, col) for p in parts))
    record("evidence_total", "point_run max over parts", max(num(p, "point_run") for p in parts))

    tally_outcome = Counter(b["outcome"] for b in blocks)
    located_blocks = [b for b in blocks if b["outcome"] == "located"]
    record("block", "block rows", len(blocks))
    record("block", "located blocks", len(located_blocks))
    record("block", "blocks without a store (none)", tally_outcome["none"])
    record("block", "malformed blocks", tally_outcome["malformed"])
    record("block", "part spans_malformed sum", sum(num(p, "spans_malformed") for p in parts))
    record("block", "located CATStdCont", sum(1 for b in located_blocks if b["block_name"] == "CATStdCont"))
    record("block", "located CATBRepModeContainer", sum(1 for b in located_blocks if b["block_name"] == "CATBRepModeContainer"))
    record("block", "located CATStdCont shipped", sum(1 for b in located_blocks if b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped"))
    record("block", "located CATStdCont padded", sum(1 for b in located_blocks if b["block_name"] == "CATStdCont" and b["tail_law"] == "padded"))
    record("block", "located CATBRepModeContainer padded", sum(1 for b in located_blocks if b["block_name"] == "CATBRepModeContainer" and b["tail_law"] == "padded"))
    record("block", "parts with a CATSeeBodyCont block", len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
    record("block", "parts with a CATXDocLinkCont block", len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
    record("block", "located CATSeeBodyCont stores", sum(1 for b in located_blocks if b["block_name"] == "CATSeeBodyCont"))
    record("block", "located CATXDocLinkCont stores", sum(1 for b in located_blocks if b["block_name"] == "CATXDocLinkCont"))
    record("block", "located blocks elsewhere (other names)", sum(1 for b in located_blocks if b["block_name"] not in ("CATStdCont", "CATBRepModeContainer")))

    blocks_of = defaultdict(list)
    located_of = defaultdict(list)
    for blk in blocks:
        blocks_of[blk["sha256"]].append(blk)
        if blk["outcome"] == "located":
            located_of[blk["sha256"]].append(blk)

    bad_count, bad_names, bad_family, bad_span_inside, bad_text, bad_size = [], [], [], [], [], []
    for part in parts:
        mine = blocks_of.get(part["sha256"], [])
        if len(mine) != num(part, "n_blocks") or len(mine) != num(part, "blocks_probed"):
            bad_count.append(part["path"])
            continue
        if Counter(b["block_name"] for b in mine) != Counter(part["block_names"].split(";")):
            bad_names.append(part["path"])
        for blk in mine:
            tag = f"{part['path']}:{blk['block_start']}"
            if blk["container_family"] != FAMILY_OF.get(blk["block_name"], "other-container"):
                bad_family.append(tag)
            if evidence_of(blk) != blk["evidence"]:
                bad_text.append(tag)
            if blk["outcome"] == "located":
                lo, hi, start = num(blk, "body_lo"), num(blk, "body_hi"), num(blk, "block_start")
                if not start <= lo < hi <= start + num(blk, "region_bytes"):
                    bad_span_inside.append(tag)
                if num(blk, "body_bytes") != hi - lo:
                    bad_size.append(tag)
    record_clean("cross_consistency", "part block count equals block rows", bad_count)
    record_clean("cross_consistency", "part block_names equals block rows", bad_names)
    record_clean("cross_consistency", "block container_family mapping", bad_family)
    record_clean("cross_consistency", "located body interval inside block region", bad_span_inside)
    record_clean("cross_consistency", "block evidence text from numeric cells", bad_text)
    record_clean("cross_consistency", "block body_bytes equals body_hi-body_lo", bad_size)
    record("cross_consistency", "block sha256 keys outside parts", len({b["sha256"] for b in blocks} - set(part_hashes)))
    all_keys = [(b["sha256"], b["block_start"]) for b in blocks]
    record("cross_consistency", "duplicate (sha256, block_start) block keys", len(all_keys) - len(set(all_keys)))

    bad_spans = []
    for part in parts:
        want = len(located_of.get(part["sha256"], [])) + num(part, "self_named_spans") + num(part, "outer_tail_shipped") + num(part, "outer_tail_trimmed")
        if want != num(part, "spans_located"):
            bad_spans.append(part["path"])
    record_clean("cross_consistency", "spans_located equals located+self-named+outer", bad_spans)
    record("span", "parts carrying a self-named span", sum(1 for p in parts if num(p, "self_named_spans") > 0))
    record("span", "self-named spans total", sum(num(p, "self_named_spans") for p in parts))
    record("span", "outer wrapper shipped parts", sum(num(p, "outer_tail_shipped") for p in parts))
    record("span", "outer wrapper trimmed parts", sum(num(p, "outer_tail_trimmed") for p in parts))
    record("span", "spans_located total over parts", sum(num(p, "spans_located") for p in parts))

    bad_overlap, bad_below = [], []
    for part in parts:
        mine_loc = located_of.get(part["sha256"], [])
        intervals = sorted((num(b, "body_lo"), num(b, "body_hi")) for b in mine_loc)
        if any(a[1] > b[0] for a, b in zip(intervals, intervals[1:])):
            bad_overlap.append(part["path"])
        for col in DECIDERS:
            if num(part, col) < sum(num(b, col) for b in mine_loc):
                bad_below.append(f"{part['path']}:{col}")
        if num(part, "point_run") < max((num(b, "point_run") for b in mine_loc), default=0):
            bad_below.append(f"{part['path']}:point_run")
    record_clean("union", "located block spans disjoint per part", bad_overlap)
    record_clean("union", "part union totals at least located-block sums", bad_below)

    hashes_located = {b["sha256"] for b in located_blocks}
    record("union", "parts with a located block", len(hashes_located))
    record("union", "parts with more than one located block", sum(1 for rows in located_of.values() if len(rows) > 1))
    record("union", "recoverable parts without a located block", sum(1 for p in parts if p["sha256"] not in hashes_located and derived_verdict[p["sha256"]] == REC))
    record("union", "probado parts without a located block", sum(1 for p in parts if p["sha256"] not in hashes_located and derived_verdict[p["sha256"]] == PROB))
    record_clean("union", "recoverable parts without located block are outer:trimmed only", [p["path"] for p in parts if p["sha256"] not in hashes_located and derived_verdict[p["sha256"]] == REC and p["located_sources"] != "outer:trimmed"])
    none_parts = [p for p in parts if derived_class[p["sha256"]] == "none"]
    record("union", "no-evidence (none) parts", len(none_parts))
    record_clean("union", "no-evidence parts are outer:trimmed only", [p["path"] for p in none_parts if p["located_sources"] != "outer:trimmed" or num(p, "spans_located") != 1])
    for col in DECIDERS:
        record("union", f"located-block sum {col}", sum(num(b, col) for b in located_blocks))
    record("union", "located-block point_run max", max((num(b, "point_run") for b in located_blocks), default=0))

    palm_part = next((p for p in parts if p["path"] == PALM), None)
    record("palmdown", "PalmDown5motors2 in frame", "yes" if palm_part else "no")
    if palm_part is not None:
        palm_blk = next((b for b in located_of.get(palm_part["sha256"], []) if b["block_name"] == "CATStdCont"), None)
        record("palmdown", "PalmDown5motors2 disposition", palm_part["disposition"])
        record("palmdown", "PalmDown5motors2 census failed_check", census_by_hash[palm_part["sha256"]]["failed_check"])
        record("palmdown", "PalmDown5motors2 census e5_records", num(census_by_hash[palm_part["sha256"]], "e5_records"))
        record("palmdown", "PalmDown5motors2 verdict", palm_part["verdict"])
        record("palmdown", "PalmDown5motors2 has located CATStdCont", "yes" if palm_blk else "no")
        if palm_blk is not None:
            record("palmdown", "PalmDown5motors2 tail law", palm_blk["tail_law"])
            record("palmdown", "PalmDown5motors2 block pool_groups", num(palm_blk, "pool_groups"))
            record("palmdown", "PalmDown5motors2 block vrec_hits", num(palm_blk, "vrec_hits"))
            record("palmdown", "PalmDown5motors2 block node_records", num(palm_blk, "node_records"))
            record("palmdown", "PalmDown5motors2 block point_run", num(palm_blk, "point_run"))
            record("palmdown", "PalmDown5motors2 block-to-union vrec delta", num(palm_part, "vrec_hits") - num(palm_blk, "vrec_hits"))
        record("palmdown", "PalmDown5motors2 union pool_groups", num(palm_part, "pool_groups"))
        record("palmdown", "PalmDown5motors2 union vrec_hits", num(palm_part, "vrec_hits"))
        record("palmdown", "PalmDown5motors2 union node_records", num(palm_part, "node_records"))
        record("palmdown", "PalmDown5motors2 union point_run", num(palm_part, "point_run"))

    only_points = [p for p in parts if derived_class[p["sha256"]] == "point-run"]
    record("note_prose", "point-run-only parts", len(only_points))
    record("note_prose", "point-run-only parts stay probado", sum(1 for p in only_points if derived_verdict[p["sha256"]] == PROB))
    if only_points:
        peak = max(only_points, key=lambda p: num(p, "point_run"))
        record("note_prose", "point-run-only max run", num(peak, "point_run"))
        record("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance", "yes" if "CAAMaiUdfForMfgHoleInstance" in peak["path"] else "no")
    only_bag = [p for p in parts if derived_class[p["sha256"]] == "bag-rep"]
    record("note_prose", "bag-rep-only parts", len(only_bag))
    record("note_prose", "bag-rep-only basenames", ",".join(sorted(p["path"].split("/")[-1] for p in only_bag)))
    wt = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    record("note_prose", "WT15x54/WT18x179.5 parts", len(wt))
    record_clean("note_prose", "WT family: vrec>0, node_records=13, pool=0", [p["path"] for p in wt if num(p, "vrec_hits") == 0 or num(p, "node_records") != 13 or num(p, "pool_groups") != 0])
    non_std = [b for b in located_blocks if b["block_name"] != "CATStdCont"]
    record("note_prose", "non-CATStdCont located blocks", len(non_std))
    if non_std:
        sole = non_std[0]
        record("note_prose", "non-CATStdCont block name", sole["block_name"])
        record("note_prose", "non-CATStdCont part path", sole["path"])
        record("note_prose", "non-CATStdCont tail law", sole["tail_law"])
        record("note_prose", "non-CATStdCont node_records", num(sole, "node_records"))
        record("note_prose", "non-CATStdCont pool and vrec both zero", "yes" if num(sole, "pool_groups") == 0 and num(sole, "vrec_hits") == 0 else "no")

    rebuilt = {}

    def add_rebuilt(section, key, count, note=""):
        rebuilt[(section, key)] = (str(count), note)

    add_rebuilt("frame", "parts", len(parts), "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
    for key, cnt in sorted(Counter(p["disposition"] for p in parts).items()):
        add_rebuilt("frame_disposition", key, cnt)
    for key, cnt in sorted(Counter(derived_verdict[p["sha256"]] for p in parts).items()):
        add_rebuilt("verdict", key, cnt)
    for (disp, verd), cnt in sorted(Counter((p["disposition"], derived_verdict[p["sha256"]]) for p in parts).items()):
        add_rebuilt("disposition_verdict", f"{disp}|{verd}", cnt)
    prim_tally = Counter()
    for part in parts:
        prim_tally.update(tokens_of(part))
    for key, cnt in sorted(prim_tally.items()):
        add_rebuilt("evidence_parts", key, cnt, "parts with this primitive")
    for key, cnt in sorted(tally_class.items()):
        add_rebuilt("evidence_class", key, cnt, "strongest evidence per part")
    for key, cnt in sorted(tally_outcome.items()):
        add_rebuilt("block_outcome", key, cnt)
    for key, cnt in sorted(Counter(b["container_family"] for b in located_blocks).items()):
        add_rebuilt("located_container", key, cnt)
    add_rebuilt("block_total", "probed", len(blocks))
    for col in DECIDERS:
        add_rebuilt("evidence_total", col, sum(num(p, col) for p in parts))
    add_rebuilt("evidence_total", "point_run_max", max((num(p, "point_run") for p in parts), default=0))

    record("summary", "committed summary rows", len(summary))
    record("summary", "summary header", ",".join(summary[0].keys()) if summary else "")
    record("summary", "rebuilt summary rows", len(rebuilt))
    misses = 0
    for srow in summary:
        got = rebuilt.get((srow["section"], srow["key"]), ("<missing>", "<missing>"))
        joined = f"{got[0]}|{got[1]}"
        record("summary", f"summary row {srow['section']}|{srow['key']}", joined)
        misses += joined != f"{srow['count']}|{srow['note']}"
    record("summary", "summary rows not reproduced", misses)

    totals = {"parts": len(parts), "recoverable": tally_verdict[REC], "probado": tally_verdict[PROB], "blocks": len(blocks), "located": len(located_blocks)}
    return found, totals


def build_records():
    anchor = load_anchor()
    observed_map, totals = compute_all()
    out_rows = []
    for arow in anchor:
        obs = observed_map.get((arow["category"], arow["description"]), "<missing>")
        out_rows.append({"check_id": arow["check_id"], "category": arow["category"], "description": arow["description"], "expected": arow["expected"], "observed": obs, "result": "MATCH" if obs == arow["expected"] else "MISMATCH"})
    return out_rows, totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT_PATH)
    parser.add_argument("--check", action="store_true", help="recompute in memory and compare with committed --out")
    args = parser.parse_args()
    rows, totals = build_records()
    bad = [r for r in rows if r["result"] != "MATCH"]
    if args.check:
        if read_csv(args.out) != rows:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print(f"checks={len(rows)} matches={len(rows) - len(bad)} mismatches={len(bad)}")
    print(f"parts={totals['parts']} recoverable={totals['recoverable']} probado={totals['probado']} blocks={totals['blocks']} located={totals['located']}")
    for row in bad:
        print(f"MISMATCH {row['check_id']} {row['category']}: {row['description']} expected={row['expected']} observed={row['observed']}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
