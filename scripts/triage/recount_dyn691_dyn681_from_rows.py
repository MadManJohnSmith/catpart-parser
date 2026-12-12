#!/usr/bin/env python3
"""dyn-691: independent recount of dyn-681, re-derived from source rows.

Every figure published by dyn-681 is recomputed from the dyn-129 census
rows and the dyn-151 part/block rows only. Verdicts, strongest evidence
classes and primitive tokens are re-applied from the numeric columns of
each part; block evidence text and container families are rebuilt from
the numeric cells and block names; the dyn-151 summary rows are rebuilt
and compared last. The dyn-681 checks CSV is never an input to any
observed value: it is loaded only as the expected side, after all
observed values are computed, and only after its sha256 matches the
anchor bb1be79c...eeb6e8 (dyn-681 is byte-identical to dyn-665 under
that anchor, so the committed dyn-665 copy is accepted when the dyn-681
branch has not merged yet).

Committed CSVs only: no corpus payload, no STEP, no runtime JSONL, no
held-out v2. Default mode writes the output CSV; --check only verifies.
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
OUT = DATA / "dyn-691-dyn681-recount-checks.csv"
HEADER = ["check_id", "category", "description", "expected", "observed", "result"]
ANCHOR_SHA = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
EXPECTED_CANDIDATES = (
    DATA / "dyn-681-dyn665-recount-checks.csv",
    DATA / "dyn-665-dyn653-recount-checks.csv",
    DATA / "dyn-653-dyn637-recount-checks.csv",
)
FRAME_DISPOSITIONS = {"store-ausente", "no-e5-geometry"}
DECIDING = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
RECOVERED_LABEL = "store-recuperable-con-evidencia"
PROBED_LABEL = "probado-sin-geometria"
FAMILY_BY_BLOCK = {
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
TOKEN_RULES = (
    ("pool_groups", "pool", 1),
    ("vrec_hits", "vrec", 1),
    ("point_run", "points", 3),
    ("node_records", "nodes", 1),
    ("bag_tokens", "bag", 1),
)


def load(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def num(row, column):
    return int(row[column])


def derive_part(part):
    tokens = [label for column, label, floor in TOKEN_RULES if num(part, column) >= floor]
    verdict = RECOVERED_LABEL if any(num(part, c) > 0 for c in DECIDING) else PROBED_LABEL
    klass = "point-run" if num(part, "point_run") >= 3 else "none"
    for column, label in CLASS_LADDER:
        if num(part, column) > 0:
            klass = label
            break
    return {"verdict": verdict, "strongest": klass, "tokens": tokens}


def block_evidence(block):
    parts = []
    specs = (
        ("pool_groups", "pool", 1),
        ("vrec_hits", "vrec", 1),
        ("point_run", "points", 3),
        ("node_records", "nodes", 1),
        ("bag_tokens", "bag", 1),
    )
    for column, label, floor in specs:
        if num(block, column) >= floor:
            parts.append(f"{label}:{block[column]}")
    return ";".join(parts)


class Ledger:
    def __init__(self):
        self.values = {}

    def put(self, category, description, value):
        self.values[(category, description)] = str(value)

    def put_clean(self, category, description, offenders):
        if offenders:
            shown = "; ".join(offenders[:3])
            self.put(category, description, f"{len(offenders)} offenders: {shown}")
        else:
            self.put(category, description, "0 offenders")


def expected_rows():
    for candidate in EXPECTED_CANDIDATES:
        if candidate.exists():
            if digest(candidate) != ANCHOR_SHA:
                raise SystemExit(f"anchor sha256 mismatch, refusing: {candidate}")
            return load(candidate)
    raise SystemExit("no anchored dyn-681/dyn-665/dyn-653 checks CSV found")


def compute_observed():
    census, parts, blocks, summary = load(CENSUS), load(PARTS), load(BLOCKS), load(SUMMARY)
    ledger = Ledger()
    for label, path in (
        ("dyn-129 census csv", CENSUS),
        ("dyn-151 parts csv", PARTS),
        ("dyn-151 blocks csv", BLOCKS),
        ("dyn-151 summary csv", SUMMARY),
    ):
        ledger.put("file_hash", label + " sha256", digest(path))

    frame = [row for row in census if row["disposition"] in FRAME_DISPOSITIONS]
    frame_hashes = [row["sha256"] for row in frame]
    part_hashes = [part["sha256"] for part in parts]
    ledger.put("frame", "frame parts", len(frame))
    ledger.put("frame", "frame no-e5-geometry", sum(r["disposition"] == "no-e5-geometry" for r in frame))
    ledger.put("frame", "frame store-ausente", sum(r["disposition"] == "store-ausente" for r in frame))
    ledger.put("frame", "frame unique sha256", len(set(frame_hashes)))
    ledger.put("frame", "frame sha256 ascending", "yes" if frame_hashes == sorted(frame_hashes) else "no")
    ledger.put("frame", "parts sha256 equals frame set", "yes" if set(part_hashes) == set(frame_hashes) else "no")
    ledger.put("frame", "parts sha256 ascending in file order", "yes" if part_hashes == sorted(part_hashes) else "no")
    ranks = [num(part, "sample_rank") for part in parts]
    ledger.put("frame", "sample_rank sequence", "0..45" if ranks == list(range(len(parts))) else "other")
    ledger.put("frame", "frame rows with split dev", sum(r["split"] == "dev" for r in frame))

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
    ledger.put_clean("frame", "part fields match census row", field_offenders)

    absent = [r for r in frame if r["disposition"] == "store-ausente"]
    ledger.put("frame", "store-ausente with E5 records and no linked body (corrected note)",
               sum(num(r, "e5_records") > 0 and num(r, "e5_linked_bodies") == 0 for r in absent))
    ledger.put("frame", "store-ausente with a linked E5 body",
               sum(num(r, "e5_linked_bodies") > 0 for r in absent))
    ledger.put("frame", "no-e5-geometry rows with zero E5 records",
               sum(r["disposition"] == "no-e5-geometry" and num(r, "e5_records") == 0 for r in frame))

    derived = {part["sha256"]: derive_part(part) for part in parts}
    verdict_offenders = [p["path"] for p in parts if p["verdict"] != derived[p["sha256"]]["verdict"]]
    class_offenders = [p["path"] for p in parts if p["evidence_class"] != derived[p["sha256"]]["strongest"]]
    token_offenders = [p["path"] for p in parts
                        if p["evidence_sources"] != ";".join(derived[p["sha256"]]["tokens"])]
    verdict_counts = Counter(derived[p["sha256"]]["verdict"] for p in parts)
    pair_counts = Counter((p["disposition"], derived[p["sha256"]]["verdict"]) for p in parts)
    ledger.put("verdict", "store-recuperable-con-evidencia parts", verdict_counts[RECOVERED_LABEL])
    ledger.put("verdict", "probado-sin-geometria parts", verdict_counts[PROBED_LABEL])
    ledger.put("verdict", "verdict labels present", len(verdict_counts))
    ledger.put("verdict", "no-e5-geometry recoverable", pair_counts[("no-e5-geometry", RECOVERED_LABEL)])
    ledger.put("verdict", "no-e5-geometry probado", pair_counts[("no-e5-geometry", PROBED_LABEL)])
    ledger.put("verdict", "store-ausente recoverable", pair_counts[("store-ausente", RECOVERED_LABEL)])
    ledger.put("verdict", "store-ausente probado", pair_counts[("store-ausente", PROBED_LABEL)])
    ledger.put_clean("verdict", "verdict recomputed from deciding primitives", verdict_offenders)
    ledger.put_clean("evidence_class", "evidence_class recomputed from part totals", class_offenders)
    ledger.put_clean("evidence_class", "evidence_sources recomputed from part totals", token_offenders)

    class_counts = Counter(item["strongest"] for item in derived.values())
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        ledger.put("evidence_class", "strongest class " + label, class_counts[label])
    ledger.put("evidence_class", "evidence classes sum to frame", sum(class_counts.values()))

    multi = (("pool primitive", "pool_groups", 1), ("vertex-record primitive", "vrec_hits", 1),
             ("node-record primitive", "node_records", 1), ("point-run primitive (>=3)", "point_run", 3),
             ("bag-rep primitive", "bag_tokens", 1))
    for suffix, column, floor in multi:
        ledger.put("evidence_total", "parts with " + suffix,
                   sum(num(p, column) >= floor for p in parts))
    for column in DECIDING:
        ledger.put("evidence_total", column + " part-union total", sum(num(p, column) for p in parts))
    ledger.put("evidence_total", "point_run max over parts", max(num(p, "point_run") for p in parts))

    outcome_counts = Counter(block["outcome"] for block in blocks)
    located = [block for block in blocks if block["outcome"] == "located"]
    ledger.put("block", "block rows", len(blocks))
    ledger.put("block", "located blocks", len(located))
    ledger.put("block", "blocks without a store (none)", outcome_counts["none"])
    ledger.put("block", "malformed blocks", outcome_counts["malformed"])
    ledger.put("block", "part spans_malformed sum", sum(num(p, "spans_malformed") for p in parts))
    ledger.put("block", "located CATStdCont", sum(b["block_name"] == "CATStdCont" for b in located))
    ledger.put("block", "located CATBRepModeContainer",
               sum(b["block_name"] == "CATBRepModeContainer" for b in located))
    ledger.put("block", "located CATStdCont shipped",
               sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped" for b in located))
    ledger.put("block", "located CATStdCont padded",
               sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "padded" for b in located))
    ledger.put("block", "located CATBRepModeContainer padded",
               sum(b["block_name"] == "CATBRepModeContainer" and b["tail_law"] == "padded" for b in located))
    ledger.put("block", "parts with a CATSeeBodyCont block",
               len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
    ledger.put("block", "parts with a CATXDocLinkCont block",
               len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
    ledger.put("block", "located CATSeeBodyCont stores",
               sum(b["block_name"] == "CATSeeBodyCont" for b in located))
    ledger.put("block", "located CATXDocLinkCont stores",
               sum(b["block_name"] == "CATXDocLinkCont" for b in located))
    ledger.put("block", "located blocks elsewhere (other names)",
               sum(b["block_name"] not in ("CATStdCont", "CATBRepModeContainer") for b in located))

    blocks_by_part = defaultdict(list)
    located_by_part = defaultdict(list)
    for block in blocks:
        blocks_by_part[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_by_part[block["sha256"]].append(block)

    bad = defaultdict(list)
    for part in parts:
        own = blocks_by_part.get(part["sha256"], [])
        if len(own) != num(part, "n_blocks") or len(own) != num(part, "blocks_probed"):
            bad["count"].append(part["path"])
        if Counter(b["block_name"] for b in own) != Counter(part["block_names"].split(";")):
            bad["names"].append(part["path"])
        for block in own:
            tag = part["path"] + ":" + block["block_start"]
            if block["container_family"] != FAMILY_BY_BLOCK.get(block["block_name"], "other-container"):
                bad["family"].append(tag)
            if block_evidence(block) != block["evidence"]:
                bad["text"].append(tag)
            if block["outcome"] == "located":
                lo, hi, start = num(block, "body_lo"), num(block, "body_hi"), num(block, "block_start")
                if not start <= lo < hi <= start + num(block, "region_bytes"):
                    bad["interval"].append(tag)
                if num(block, "body_bytes") != hi - lo:
                    bad["size"].append(tag)
    ledger.put_clean("cross_consistency", "part block count equals block rows", bad["count"])
    ledger.put_clean("cross_consistency", "part block_names equals block rows", bad["names"])
    ledger.put_clean("cross_consistency", "block container_family mapping", bad["family"])
    ledger.put_clean("cross_consistency", "located body interval inside block region", bad["interval"])
    ledger.put_clean("cross_consistency", "block evidence text from numeric cells", bad["text"])
    ledger.put_clean("cross_consistency", "block body_bytes equals body_hi-body_lo", bad["size"])
    ledger.put("cross_consistency", "block sha256 keys outside parts",
               len({b["sha256"] for b in blocks} - set(part_hashes)))
    keys = [(b["sha256"], b["block_start"]) for b in blocks]
    ledger.put("cross_consistency", "duplicate (sha256, block_start) block keys", len(keys) - len(set(keys)))

    span_offenders = []
    for part in parts:
        total = (len(located_by_part.get(part["sha256"], [])) + num(part, "self_named_spans")
                 + num(part, "outer_tail_shipped") + num(part, "outer_tail_trimmed"))
        if total != num(part, "spans_located"):
            span_offenders.append(part["path"])
    ledger.put_clean("cross_consistency", "spans_located equals located+self-named+outer", span_offenders)
    ledger.put("span", "parts carrying a self-named span", sum(num(p, "self_named_spans") > 0 for p in parts))
    ledger.put("span", "self-named spans total", sum(num(p, "self_named_spans") for p in parts))
    ledger.put("span", "outer wrapper shipped parts", sum(num(p, "outer_tail_shipped") for p in parts))
    ledger.put("span", "outer wrapper trimmed parts", sum(num(p, "outer_tail_trimmed") for p in parts))
    ledger.put("span", "spans_located total over parts", sum(num(p, "spans_located") for p in parts))

    overlap_offenders, below_offenders = [], []
    for part in parts:
        own_located = located_by_part.get(part["sha256"], [])
        spans = sorted((num(b, "body_lo"), num(b, "body_hi")) for b in own_located)
        if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
            overlap_offenders.append(part["path"])
        for column in DECIDING:
            if num(part, column) < sum(num(b, column) for b in own_located):
                below_offenders.append(part["path"] + ":" + column)
        if num(part, "point_run") < max((num(b, "point_run") for b in own_located), default=0):
            below_offenders.append(part["path"] + ":point_run")
    ledger.put_clean("union", "located block spans disjoint per part", overlap_offenders)
    ledger.put_clean("union", "part union totals at least located-block sums", below_offenders)

    located_hashes = {b["sha256"] for b in located}
    ledger.put("union", "parts with a located block", len(located_hashes))
    ledger.put("union", "parts with more than one located block",
               sum(len(found) > 1 for found in located_by_part.values()))
    ledger.put("union", "recoverable parts without a located block",
               sum(p["sha256"] not in located_hashes and derived[p["sha256"]]["verdict"] == RECOVERED_LABEL
                   for p in parts))
    ledger.put("union", "probado parts without a located block",
               sum(p["sha256"] not in located_hashes and derived[p["sha256"]]["verdict"] == PROBED_LABEL
                   for p in parts))
    ledger.put_clean("union", "recoverable parts without located block are outer:trimmed only",
                     [p["path"] for p in parts if p["sha256"] not in located_hashes
                      and derived[p["sha256"]]["verdict"] == RECOVERED_LABEL
                      and p["located_sources"] != "outer:trimmed"])
    bare = [p for p in parts if derived[p["sha256"]]["strongest"] == "none"]
    ledger.put("union", "no-evidence (none) parts", len(bare))
    ledger.put_clean("union", "no-evidence parts are outer:trimmed only",
                     [p["path"] for p in bare
                      if p["located_sources"] != "outer:trimmed" or num(p, "spans_located") != 1])
    for column in DECIDING:
        ledger.put("union", "located-block sum " + column, sum(num(b, column) for b in located))
    ledger.put("union", "located-block point_run max",
               max((num(b, "point_run") for b in located), default=0))

    palm = next((p for p in parts if p["path"] == "model/PalmDown5motors2.CATPart"), None)
    ledger.put("palmdown", "PalmDown5motors2 in frame", "yes" if palm else "no")
    if palm is not None:
        palm_located = [b for b in located_by_part.get(palm["sha256"], []) if b["block_name"] == "CATStdCont"]
        palm_block = palm_located[0] if palm_located else None
        palm_census = census_by_hash[palm["sha256"]]
        ledger.put("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        ledger.put("palmdown", "PalmDown5motors2 census failed_check", palm_census["failed_check"])
        ledger.put("palmdown", "PalmDown5motors2 census e5_records", num(palm_census, "e5_records"))
        ledger.put("palmdown", "PalmDown5motors2 verdict", derived[palm["sha256"]]["verdict"])
        ledger.put("palmdown", "PalmDown5motors2 has located CATStdCont", "yes" if palm_block else "no")
        if palm_block is not None:
            ledger.put("palmdown", "PalmDown5motors2 tail law", palm_block["tail_law"])
            ledger.put("palmdown", "PalmDown5motors2 block pool_groups", num(palm_block, "pool_groups"))
            ledger.put("palmdown", "PalmDown5motors2 block vrec_hits", num(palm_block, "vrec_hits"))
            ledger.put("palmdown", "PalmDown5motors2 block node_records", num(palm_block, "node_records"))
            ledger.put("palmdown", "PalmDown5motors2 block point_run", num(palm_block, "point_run"))
            ledger.put("palmdown", "PalmDown5motors2 block-to-union vrec delta",
                       num(palm, "vrec_hits") - num(palm_block, "vrec_hits"))
        ledger.put("palmdown", "PalmDown5motors2 union pool_groups", num(palm, "pool_groups"))
        ledger.put("palmdown", "PalmDown5motors2 union vrec_hits", num(palm, "vrec_hits"))
        ledger.put("palmdown", "PalmDown5motors2 union node_records", num(palm, "node_records"))
        ledger.put("palmdown", "PalmDown5motors2 union point_run", num(palm, "point_run"))

    points_only = [p for p in parts if derived[p["sha256"]]["strongest"] == "point-run"]
    ledger.put("note_prose", "point-run-only parts", len(points_only))
    ledger.put("note_prose", "point-run-only parts stay probado",
               sum(derived[p["sha256"]]["verdict"] == PROBED_LABEL for p in points_only))
    if points_only:
        peak = max(points_only, key=lambda p: num(p, "point_run"))
        ledger.put("note_prose", "point-run-only max run", num(peak, "point_run"))
        ledger.put("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
                   "yes" if "CAAMaiUdfForMfgHoleInstance" in peak["path"] else "no")
    bag_only = [p for p in parts if derived[p["sha256"]]["strongest"] == "bag-rep"]
    ledger.put("note_prose", "bag-rep-only parts", len(bag_only))
    ledger.put("note_prose", "bag-rep-only basenames",
               ",".join(sorted(p["path"].split("/")[-1] for p in bag_only)))
    wt_parts = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    ledger.put("note_prose", "WT15x54/WT18x179.5 parts", len(wt_parts))
    ledger.put_clean("note_prose", "WT family: vrec>0, node_records=13, pool=0",
                     [p["path"] for p in wt_parts if num(p, "vrec_hits") == 0
                      or num(p, "node_records") != 13 or num(p, "pool_groups") != 0])
    non_std = [b for b in located if b["block_name"] != "CATStdCont"]
    ledger.put("note_prose", "non-CATStdCont located blocks", len(non_std))
    if non_std:
        sole = non_std[0]
        ledger.put("note_prose", "non-CATStdCont block name", sole["block_name"])
        ledger.put("note_prose", "non-CATStdCont part path", sole["path"])
        ledger.put("note_prose", "non-CATStdCont tail law", sole["tail_law"])
        ledger.put("note_prose", "non-CATStdCont node_records", num(sole, "node_records"))
        ledger.put("note_prose", "non-CATStdCont pool and vrec both zero",
                   "yes" if num(sole, "pool_groups") == 0 and num(sole, "vrec_hits") == 0 else "no")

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
        token_counts.update(derived[part["sha256"]]["tokens"])
    for key, qty in sorted(token_counts.items()):
        emit("evidence_parts", key, qty, "parts with this primitive")
    for key, qty in sorted(class_counts.items()):
        emit("evidence_class", key, qty, "strongest evidence per part")
    for key, qty in sorted(outcome_counts.items()):
        emit("block_outcome", key, qty)
    family_counts = Counter(FAMILY_BY_BLOCK.get(b["block_name"], "other-container") for b in located)
    for key, qty in sorted(family_counts.items()):
        emit("located_container", key, qty)
    emit("block_total", "probed", len(blocks))
    for column in DECIDING:
        emit("evidence_total", column, sum(num(p, column) for p in parts))
    emit("evidence_total", "point_run_max", max((num(p, "point_run") for p in parts), default=0))

    ledger.put("summary", "committed summary rows", len(summary))
    with SUMMARY.open(newline="", encoding="utf-8") as handle:
        ledger.put("summary", "summary header", ",".join(next(csv.reader(handle))))
    ledger.put("summary", "rebuilt summary rows", len(rebuilt))
    misses = 0
    for row in summary:
        qty, note = rebuilt.get((row["section"], row["key"]), ("<missing>", "<missing>"))
        text = qty + "|" + note
        ledger.put("summary", "summary row " + row["section"] + "|" + row["key"], text)
        if text != row["count"] + "|" + row["note"]:
            misses += 1
    ledger.put("summary", "summary rows not reproduced", misses)

    headcounts = (len(parts), verdict_counts[RECOVERED_LABEL], verdict_counts[PROBED_LABEL],
                  len(blocks), len(located))
    return ledger.values, headcounts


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
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="recompute in memory and compare against the committed --out")
    args = parser.parse_args(argv)
    rows, (n_parts, n_rec, n_probed, n_blocks, n_hit) = build_records()
    bad = [r for r in rows if r["result"] != "MATCH"]
    if args.check:
        if load(args.out) != rows:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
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
