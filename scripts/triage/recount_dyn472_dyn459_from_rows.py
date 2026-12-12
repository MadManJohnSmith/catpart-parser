#!/usr/bin/env python3
"""dyn-472: independent recount of dyn-459, re-derived from source rows.

Every figure dyn-459 published for dyn-449/dyn-427/dyn-418/dyn-404/dyn-389/
dyn-375/dyn-361/dyn-347/dyn-151 (151 checks, 30/46 recoverable, 16
probed without geometry, 439 blocks, 23 located, 0 malformed) is
recomputed here from the committed dyn-129 census rows and the dyn-151
part and block rows. No dyn-459 aggregate feeds an observed value:
verdict, strongest evidence class and primitive tokens are re-applied
from the numeric part columns (the committed verdict/evidence_class/
evidence_sources columns are only validated as their own checks),
block evidence text is rebuilt from numeric block cells, container
family is rebuilt from block_name, and the dyn-151 summary is rebuilt
from part/block rows and compared only afterwards. The dyn-459 checks
CSV supplies only the expected side, after its sha256 is verified
against the published anchor bb1be79c...eeb6e8; until dyn-459 merges,
the byte-identical dyn-449/dyn-427/dyn-418/dyn-404/dyn-389/dyn-375/
dyn-361/dyn-347 checks CSVs serve as the same anchor (dyn-449 read
from origin/fleet/dyn-459-dyn449-recount lineage, dyn-427 onward on main).

Only committed CSVs under docs/evidence/data are read: no corpus
payload, no STEP, no runtime JSONL, no held-out v2. The single output
is docs/evidence/data/dyn-472-dyn459-recount-checks.csv (written by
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
OUTPUT = DATA / "dyn-472-dyn459-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
ANCHOR_SHA = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
ANCHORS = (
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
FRAME = ("store-ausente", "no-e5-geometry")
DECIDERS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
RECUP = "store-recuperable-con-evidencia"
PROB = "probado-sin-geometria"


def rows(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def n(row, col):
    return int(row[col])


def derive_verdict(part):
    return RECUP if any(n(part, c) > 0 for c in DECIDERS) else PROB


def derive_class(part):
    if n(part, "pool_groups") > 0:
        return "pool"
    if n(part, "vrec_hits") > 0:
        return "vertex-records"
    if n(part, "node_records") > 0:
        return "topology"
    if n(part, "bag_tokens") > 0:
        return "bag-rep"
    if n(part, "point_run") >= 3:
        return "point-run"
    return "none"


def derive_tokens(part):
    out = []
    if n(part, "pool_groups") > 0:
        out.append("pool")
    if n(part, "vrec_hits") > 0:
        out.append("vrec")
    if n(part, "point_run") >= 3:
        out.append("points")
    if n(part, "node_records") > 0:
        out.append("nodes")
    if n(part, "bag_tokens") > 0:
        out.append("bag")
    return out


def derive_block_text(block):
    parts = []
    if n(block, "pool_groups"):
        parts.append(f"pool:{block['pool_groups']}")
    if n(block, "vrec_hits"):
        parts.append(f"vrec:{block['vrec_hits']}")
    if n(block, "point_run") >= 3:
        parts.append(f"points:{block['point_run']}")
    if n(block, "node_records"):
        parts.append(f"nodes:{block['node_records']}")
    if n(block, "bag_tokens"):
        parts.append(f"bag:{block['bag_tokens']}")
    return ";".join(parts)


def family_of(block_name):
    return {
        "CATStdCont": "stdcont",
        "CATXDocLinkCont": "xdoclink",
        "CATSeeBodyCont": "seebody",
    }.get(block_name, "other-container")


def anchor_rows():
    for path in ANCHORS:
        if path.exists():
            if digest(path) != ANCHOR_SHA:
                raise SystemExit(f"anchor sha256 mismatch: {path}")
            return rows(path)
    raise SystemExit("no dyn-459/dyn-449/dyn-427/dyn-418/dyn-404/dyn-389/dyn-375/dyn-361/dyn-347 anchor found")


def compute():
    census = rows(CENSUS)
    parts = rows(PARTS)
    blocks = rows(BLOCKS)
    summary = rows(SUMMARY)
    obs = {}

    def put(cat, desc, val):
        obs[(cat, desc)] = str(val)

    def put_clean(cat, desc, bad):
        put(cat, desc, "0 offenders" if not bad else f"{len(bad)} offenders: {'; '.join(bad[:3])}")

    for label, path in (
        ("dyn-129 census csv", CENSUS),
        ("dyn-151 parts csv", PARTS),
        ("dyn-151 blocks csv", BLOCKS),
        ("dyn-151 summary csv", SUMMARY),
    ):
        put("file_hash", f"{label} sha256", digest(path))

    frame_rows = [r for r in census if r["disposition"] in FRAME]
    frame_hashes = [r["sha256"] for r in frame_rows]
    part_hashes = [p["sha256"] for p in parts]
    put("frame", "frame parts", len(frame_rows))
    put("frame", "frame no-e5-geometry", sum(r["disposition"] == "no-e5-geometry" for r in frame_rows))
    put("frame", "frame store-ausente", sum(r["disposition"] == "store-ausente" for r in frame_rows))
    put("frame", "frame unique sha256", len(set(frame_hashes)))
    put("frame", "frame sha256 ascending", "yes" if frame_hashes == sorted(frame_hashes) else "no")
    put("frame", "parts sha256 equals frame set", "yes" if set(part_hashes) == set(frame_hashes) else "no")
    put("frame", "parts sha256 ascending in file order", "yes" if part_hashes == sorted(part_hashes) else "no")
    put("frame", "sample_rank sequence", "0..45" if [n(p, "sample_rank") for p in parts] == list(range(46)) else "other")
    put("frame", "frame rows with split dev", sum(r["split"] == "dev" for r in frame_rows))

    by_hash = {r["sha256"]: r for r in census}
    bad = []
    for p in parts:
        src = by_hash.get(p["sha256"])
        if src is None:
            bad.append(p["path"])
            continue
        bad.extend(f"{p['path']}:{c}" for c in ("path", "disposition", "error_class", "kind", "split") if p[c] != src[c])
    put_clean("frame", "part fields match census row", bad)

    absent = [r for r in frame_rows if r["disposition"] == "store-ausente"]
    put("frame", "store-ausente with E5 records and no linked body (corrected note)",
        sum(n(r, "e5_records") > 0 and n(r, "e5_linked_bodies") == 0 for r in absent))
    put("frame", "store-ausente with a linked E5 body", sum(n(r, "e5_linked_bodies") > 0 for r in absent))
    put("frame", "no-e5-geometry rows with zero E5 records",
        sum(r["disposition"] == "no-e5-geometry" and n(r, "e5_records") == 0 for r in frame_rows))

    verdict_of = {}
    class_of = {}
    v_bad, c_bad, s_bad = [], [], []
    for p in parts:
        v = derive_verdict(p)
        k = derive_class(p)
        verdict_of[p["sha256"]] = v
        class_of[p["sha256"]] = k
        if p["verdict"] != v:
            v_bad.append(p["path"])
        if p["evidence_class"] != k:
            c_bad.append(p["path"])
        if p["evidence_sources"] != ";".join(derive_tokens(p)):
            s_bad.append(p["path"])

    v_tally = Counter(verdict_of.values())
    pair = Counter((p["disposition"], verdict_of[p["sha256"]]) for p in parts)
    put("verdict", "store-recuperable-con-evidencia parts", v_tally[RECUP])
    put("verdict", "probado-sin-geometria parts", v_tally[PROB])
    put("verdict", "verdict labels present", len(v_tally))
    put("verdict", "no-e5-geometry recoverable", pair[("no-e5-geometry", RECUP)])
    put("verdict", "no-e5-geometry probado", pair[("no-e5-geometry", PROB)])
    put("verdict", "store-ausente recoverable", pair[("store-ausente", RECUP)])
    put("verdict", "store-ausente probado", pair[("store-ausente", PROB)])
    put_clean("verdict", "verdict recomputed from deciding primitives", v_bad)
    put_clean("evidence_class", "evidence_class recomputed from part totals", c_bad)
    put_clean("evidence_class", "evidence_sources recomputed from part totals", s_bad)

    k_tally = Counter(class_of.values())
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        put("evidence_class", f"strongest class {label}", k_tally[label])
    put("evidence_class", "evidence classes sum to frame", sum(k_tally.values()))

    def count_parts(col, floor=1):
        return sum(n(p, col) >= floor for p in parts)

    put("evidence_total", "parts with pool primitive", count_parts("pool_groups"))
    put("evidence_total", "parts with vertex-record primitive", count_parts("vrec_hits"))
    put("evidence_total", "parts with node-record primitive", count_parts("node_records"))
    put("evidence_total", "parts with point-run primitive (>=3)", count_parts("point_run", 3))
    put("evidence_total", "parts with bag-rep primitive", count_parts("bag_tokens"))
    for col in DECIDERS:
        put("evidence_total", f"{col} part-union total", sum(n(p, col) for p in parts))
    put("evidence_total", "point_run max over parts", max(n(p, "point_run") for p in parts))

    outcomes = Counter(b["outcome"] for b in blocks)
    located = [b for b in blocks if b["outcome"] == "located"]
    put("block", "block rows", len(blocks))
    put("block", "located blocks", len(located))
    put("block", "blocks without a store (none)", outcomes["none"])
    put("block", "malformed blocks", outcomes["malformed"])
    put("block", "part spans_malformed sum", sum(n(p, "spans_malformed") for p in parts))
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
    for b in blocks:
        blocks_of[b["sha256"]].append(b)
        if b["outcome"] == "located":
            located_of[b["sha256"]].append(b)

    cnt_bad, name_bad, fam_bad, int_bad, txt_bad, size_bad = [], [], [], [], [], []
    for p in parts:
        own = blocks_of.get(p["sha256"], [])
        if len(own) != n(p, "n_blocks") or len(own) != n(p, "blocks_probed"):
            cnt_bad.append(p["path"])
            continue
        if Counter(b["block_name"] for b in own) != Counter(p["block_names"].split(";")):
            name_bad.append(p["path"])
        for b in own:
            tag = f"{p['path']}:{b['block_start']}"
            if b["container_family"] != family_of(b["block_name"]):
                fam_bad.append(tag)
            if derive_block_text(b) != b["evidence"]:
                txt_bad.append(tag)
            if b["outcome"] == "located":
                lo, hi = n(b, "body_lo"), n(b, "body_hi")
                if not n(b, "block_start") <= lo < hi <= n(b, "block_start") + n(b, "region_bytes"):
                    int_bad.append(tag)
                if n(b, "body_bytes") != hi - lo:
                    size_bad.append(tag)
    put_clean("cross_consistency", "part block count equals block rows", cnt_bad)
    put_clean("cross_consistency", "part block_names equals block rows", name_bad)
    put_clean("cross_consistency", "block container_family mapping", fam_bad)
    put_clean("cross_consistency", "located body interval inside block region", int_bad)
    put_clean("cross_consistency", "block evidence text from numeric cells", txt_bad)
    put_clean("cross_consistency", "block body_bytes equals body_hi-body_lo", size_bad)
    put("cross_consistency", "block sha256 keys outside parts", len({b["sha256"] for b in blocks} - set(part_hashes)))
    keys = [(b["sha256"], b["block_start"]) for b in blocks]
    put("cross_consistency", "duplicate (sha256, block_start) block keys", len(keys) - len(set(keys)))

    span_bad = []
    for p in parts:
        got = len(located_of.get(p["sha256"], [])) + n(p, "self_named_spans") + n(p, "outer_tail_shipped") + n(p, "outer_tail_trimmed")
        if got != n(p, "spans_located"):
            span_bad.append(p["path"])
    put_clean("cross_consistency", "spans_located equals located+self-named+outer", span_bad)
    put("span", "parts carrying a self-named span", sum(n(p, "self_named_spans") > 0 for p in parts))
    put("span", "self-named spans total", sum(n(p, "self_named_spans") for p in parts))
    put("span", "outer wrapper shipped parts", sum(n(p, "outer_tail_shipped") for p in parts))
    put("span", "outer wrapper trimmed parts", sum(n(p, "outer_tail_trimmed") for p in parts))
    put("span", "spans_located total over parts", sum(n(p, "spans_located") for p in parts))

    overlap_bad, below_bad = [], []
    for p in parts:
        own = located_of.get(p["sha256"], [])
        spans = sorted((n(b, "body_lo"), n(b, "body_hi")) for b in own)
        if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
            overlap_bad.append(p["path"])
        below_bad.extend(
            f"{p['path']}:{c}" for c in DECIDERS if n(p, c) < sum(n(b, c) for b in own)
        )
        if n(p, "point_run") < max((n(b, "point_run") for b in own), default=0):
            below_bad.append(f"{p['path']}:point_run")
    put_clean("union", "located block spans disjoint per part", overlap_bad)
    put_clean("union", "part union totals at least located-block sums", below_bad)

    located_hashes = {b["sha256"] for b in located}
    put("union", "parts with a located block", len(located_hashes))
    put("union", "parts with more than one located block",
        sum(len(v) > 1 for v in located_of.values()))
    put("union", "recoverable parts without a located block",
        sum(p["sha256"] not in located_hashes and verdict_of[p["sha256"]] == RECUP for p in parts))
    put("union", "probado parts without a located block",
        sum(p["sha256"] not in located_hashes and verdict_of[p["sha256"]] == PROB for p in parts))
    put_clean("union", "recoverable parts without located block are outer:trimmed only",
              [p["path"] for p in parts
               if p["sha256"] not in located_hashes
               and verdict_of[p["sha256"]] == RECUP
               and p["located_sources"] != "outer:trimmed"])
    none_parts = [p for p in parts if class_of[p["sha256"]] == "none"]
    put("union", "no-evidence (none) parts", len(none_parts))
    put_clean("union", "no-evidence parts are outer:trimmed only",
              [p["path"] for p in none_parts
               if p["located_sources"] != "outer:trimmed" or n(p, "spans_located") != 1])
    for col in DECIDERS:
        put("union", f"located-block sum {col}", sum(n(b, col) for b in located))
    put("union", "located-block point_run max", max((n(b, "point_run") for b in located), default=0))

    palm = next((p for p in parts if p["path"] == "model/PalmDown5motors2.CATPart"), None)
    put("palmdown", "PalmDown5motors2 in frame", "yes" if palm else "no")
    if palm is not None:
        pblock = next((b for b in located_of.get(palm["sha256"], []) if b["block_name"] == "CATStdCont"), None)
        crow = by_hash[palm["sha256"]]
        put("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        put("palmdown", "PalmDown5motors2 census failed_check", crow["failed_check"])
        put("palmdown", "PalmDown5motors2 census e5_records", n(crow, "e5_records"))
        put("palmdown", "PalmDown5motors2 verdict", verdict_of[palm["sha256"]])
        put("palmdown", "PalmDown5motors2 has located CATStdCont", "yes" if pblock else "no")
        if pblock is not None:
            put("palmdown", "PalmDown5motors2 tail law", pblock["tail_law"])
            put("palmdown", "PalmDown5motors2 block pool_groups", n(pblock, "pool_groups"))
            put("palmdown", "PalmDown5motors2 block vrec_hits", n(pblock, "vrec_hits"))
            put("palmdown", "PalmDown5motors2 block node_records", n(pblock, "node_records"))
            put("palmdown", "PalmDown5motors2 block point_run", n(pblock, "point_run"))
            put("palmdown", "PalmDown5motors2 block-to-union vrec delta",
                n(palm, "vrec_hits") - n(pblock, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union pool_groups", n(palm, "pool_groups"))
        put("palmdown", "PalmDown5motors2 union vrec_hits", n(palm, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union node_records", n(palm, "node_records"))
        put("palmdown", "PalmDown5motors2 union point_run", n(palm, "point_run"))

    points_only = [p for p in parts if class_of[p["sha256"]] == "point-run"]
    put("note_prose", "point-run-only parts", len(points_only))
    put("note_prose", "point-run-only parts stay probado",
        sum(verdict_of[p["sha256"]] == PROB for p in points_only))
    if points_only:
        peak = max(points_only, key=lambda p: n(p, "point_run"))
        put("note_prose", "point-run-only max run", n(peak, "point_run"))
        put("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
            "yes" if "CAAMaiUdfForMfgHoleInstance" in peak["path"] else "no")
    bag_only = [p for p in parts if class_of[p["sha256"]] == "bag-rep"]
    put("note_prose", "bag-rep-only parts", len(bag_only))
    put("note_prose", "bag-rep-only basenames", ",".join(sorted(p["path"].split("/")[-1] for p in bag_only)))
    wt = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    put("note_prose", "WT15x54/WT18x179.5 parts", len(wt))
    put_clean("note_prose", "WT family: vrec>0, node_records=13, pool=0",
              [p["path"] for p in wt if n(p, "vrec_hits") == 0 or n(p, "node_records") != 13 or n(p, "pool_groups") != 0])
    non_std = [b for b in located if b["block_name"] != "CATStdCont"]
    put("note_prose", "non-CATStdCont located blocks", len(non_std))
    if non_std:
        sole = non_std[0]
        put("note_prose", "non-CATStdCont block name", sole["block_name"])
        put("note_prose", "non-CATStdCont part path", sole["path"])
        put("note_prose", "non-CATStdCont tail law", sole["tail_law"])
        put("note_prose", "non-CATStdCont node_records", n(sole, "node_records"))
        put("note_prose", "non-CATStdCont pool and vrec both zero",
            "yes" if n(sole, "pool_groups") == 0 and n(sole, "vrec_hits") == 0 else "no")

    rebuilt = {}

    def emit(section, key, count, note=""):
        rebuilt[(section, key)] = (str(count), note)

    emit("frame", "parts", len(parts), "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
    for key, count in sorted(Counter(p["disposition"] for p in parts).items()):
        emit("frame_disposition", key, count)
    for key, count in sorted(v_tally.items()):
        emit("verdict", key, count)
    for (disp, verd), count in sorted(pair.items()):
        emit("disposition_verdict", f"{disp}|{verd}", count)
    token_tally = Counter()
    for p in parts:
        token_tally.update(derive_tokens(p))
    for key, count in sorted(token_tally.items()):
        emit("evidence_parts", key, count, "parts with this primitive")
    for key, count in sorted(k_tally.items()):
        emit("evidence_class", key, count, "strongest evidence per part")
    for key, count in sorted(outcomes.items()):
        emit("block_outcome", key, count)
    for key, count in sorted(Counter(family_of(b["block_name"]) for b in located).items()):
        emit("located_container", key, count)
    emit("block_total", "probed", len(blocks))
    for col in DECIDERS:
        emit("evidence_total", col, sum(n(p, col) for p in parts))
    emit("evidence_total", "point_run_max", max((n(p, "point_run") for p in parts), default=0))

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

    totals = (len(parts), v_tally[RECUP], v_tally[PROB], len(blocks), len(located))
    return obs, totals


def build():
    anchor = anchor_rows()
    observed, totals = compute()
    records = []
    for row in anchor:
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
    records, totals = build()
    fails = [r for r in records if r["result"] != "MATCH"]
    if args.check:
        if rows(args.out) != records:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"checks={len(records)} matches={len(records) - len(fails)} mismatches={len(fails)}")
    print(f"parts={totals[0]} recoverable={totals[1]} probado={totals[2]} blocks={totals[3]} located={totals[4]}")
    for r in fails:
        print(f"MISMATCH {r['check_id']} {r['category']}: {r['description']} expected={r['expected']} observed={r['observed']}", file=sys.stderr)
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
