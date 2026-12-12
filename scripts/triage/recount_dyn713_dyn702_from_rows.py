#!/usr/bin/env python3
"""dyn-713: independent recount of dyn-702, re-derived from source rows.

Every figure published by dyn-702 is recomputed from the committed
dyn-129 census rows and the dyn-151 part/block rows only. Per-part
verdicts, strongest evidence classes and primitive tokens are re-applied
from the numeric columns of each part row; block evidence text and
container families are rebuilt from numeric cells and block names; the
30 dyn-151 summary rows are rebuilt from parts and blocks and compared
last. No dyn-702 aggregate feeds an observed value: its checks CSV is
loaded only as the expected side, after all observed values are
computed, and only once its sha256 matches the anchor
bb1be79c...eeb6e8. That file is byte-identical to the dyn-691 and
dyn-681 checks CSVs under the same anchor, so those committed copies
are accepted while the dyn-702 branch has not merged.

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
CENSUS_CSV = DATA / "dyn-129-census.csv"
PARTS_CSV = DATA / "dyn-151-store-probes.csv"
BLOCKS_CSV = DATA / "dyn-151-store-probes-blocks.csv"
SUMMARY_CSV = DATA / "dyn-151-store-probes-summary.csv"
OUTPUT_CSV = DATA / "dyn-713-dyn702-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
ANCHOR_SHA256 = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
EXPECTED_CANDIDATES = (
    DATA / "dyn-702-dyn691-recount-checks.csv",
    DATA / "dyn-691-dyn681-recount-checks.csv",
    DATA / "dyn-681-dyn665-recount-checks.csv",
    DATA / "dyn-665-dyn653-recount-checks.csv",
)
FRAME_DISPOSITIONS = frozenset({"store-ausente", "no-e5-geometry"})
DECIDING_COLUMNS = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
RECOVERED = "store-recuperable-con-evidencia"
PROBED = "probado-sin-geometria"
FAMILY_BY_BLOCK_NAME = {
    "CATStdCont": "stdcont",
    "CATXDocLinkCont": "xdoclink",
    "CATSeeBodyCont": "seebody",
}
TOKEN_RULES = (
    ("pool_groups", "pool", 1),
    ("vrec_hits", "vrec", 1),
    ("point_run", "points", 3),
    ("node_records", "nodes", 1),
    ("bag_tokens", "bag", 1),
)
CLASS_LADDER = (
    ("pool_groups", "pool"),
    ("vrec_hits", "vertex-records"),
    ("node_records", "topology"),
    ("bag_tokens", "bag-rep"),
)


def rows_of(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def num(row: dict[str, str], column: str) -> int:
    return int(row[column])


def classify(part: dict[str, str]) -> dict[str, object]:
    tokens = [tok for col, tok, low in TOKEN_RULES if num(part, col) >= low]
    verdict = RECOVERED if any(num(part, c) > 0 for c in DECIDING_COLUMNS) else PROBED
    strongest = "point-run" if num(part, "point_run") >= 3 else "none"
    for col, label in CLASS_LADDER:
        if num(part, col) > 0:
            strongest = label
            break
    return {"verdict": verdict, "strongest": strongest, "tokens": tokens}


def block_evidence(block: dict[str, str]) -> str:
    parts = []
    for col, tok, low in TOKEN_RULES:
        if num(block, col) >= low:
            parts.append(f"{tok}:{block[col]}")
    return ";".join(parts)


def load_expected() -> list[dict[str, str]]:
    for candidate in EXPECTED_CANDIDATES:
        if not candidate.exists():
            continue
        if sha256_of(candidate) != ANCHOR_SHA256:
            raise SystemExit(f"anchor sha256 mismatch, refusing: {candidate}")
        return rows_of(candidate)
    raise SystemExit("no dyn-702/dyn-691/dyn-681/dyn-665 checks CSV under the anchor sha256")


def compute_observed() -> tuple[dict[tuple[str, str], str], tuple[int, ...]]:
    census = rows_of(CENSUS_CSV)
    parts = rows_of(PARTS_CSV)
    blocks = rows_of(BLOCKS_CSV)
    summary = rows_of(SUMMARY_CSV)
    found: dict[tuple[str, str], str] = {}

    def put(category: str, description: str, value: object) -> None:
        found[(category, description)] = str(value)

    def put_clean(category: str, description: str, offenders: list[str]) -> None:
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
        put("file_hash", label + " sha256", sha256_of(path))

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
    ranks = [num(p, "sample_rank") for p in parts]
    put("frame", "sample_rank sequence", "0..45" if ranks == list(range(len(parts))) else "other")
    put("frame", "frame rows with split dev", sum(r["split"] == "dev" for r in frame))

    census_by_hash = {r["sha256"]: r for r in census}
    field_offenders: list[str] = []
    for part in parts:
        source = census_by_hash.get(part["sha256"])
        if source is None:
            field_offenders.append(part["path"])
            continue
        for col in ("path", "disposition", "error_class", "kind", "split"):
            if part[col] != source[col]:
                field_offenders.append(part["path"] + ":" + col)
    put_clean("frame", "part fields match census row", field_offenders)

    absent = [r for r in frame if r["disposition"] == "store-ausente"]
    put(
        "frame",
        "store-ausente with E5 records and no linked body (corrected note)",
        sum(num(r, "e5_records") > 0 and num(r, "e5_linked_bodies") == 0 for r in absent),
    )
    put("frame", "store-ausente with a linked E5 body", sum(num(r, "e5_linked_bodies") > 0 for r in absent))
    put(
        "frame",
        "no-e5-geometry rows with zero E5 records",
        sum(r["disposition"] == "no-e5-geometry" and num(r, "e5_records") == 0 for r in frame),
    )

    derived = {p["sha256"]: classify(p) for p in parts}
    put_clean(
        "verdict",
        "verdict recomputed from deciding primitives",
        [p["path"] for p in parts if p["verdict"] != derived[p["sha256"]]["verdict"]],
    )
    put_clean(
        "evidence_class",
        "evidence_class recomputed from part totals",
        [p["path"] for p in parts if p["evidence_class"] != derived[p["sha256"]]["strongest"]],
    )
    put_clean(
        "evidence_class",
        "evidence_sources recomputed from part totals",
        [p["path"] for p in parts if p["evidence_sources"] != ";".join(derived[p["sha256"]]["tokens"])],
    )
    verdict_counts = Counter(derived[p["sha256"]]["verdict"] for p in parts)
    pair_counts = Counter((p["disposition"], derived[p["sha256"]]["verdict"]) for p in parts)
    put("verdict", "store-recuperable-con-evidencia parts", verdict_counts[RECOVERED])
    put("verdict", "probado-sin-geometria parts", verdict_counts[PROBED])
    put("verdict", "verdict labels present", len(verdict_counts))
    put("verdict", "no-e5-geometry recoverable", pair_counts[("no-e5-geometry", RECOVERED)])
    put("verdict", "no-e5-geometry probado", pair_counts[("no-e5-geometry", PROBED)])
    put("verdict", "store-ausente recoverable", pair_counts[("store-ausente", RECOVERED)])
    put("verdict", "store-ausente probado", pair_counts[("store-ausente", PROBED)])

    class_counts = Counter(item["strongest"] for item in derived.values())
    for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
        put("evidence_class", "strongest class " + label, class_counts[label])
    put("evidence_class", "evidence classes sum to frame", sum(class_counts.values()))

    for suffix, col, low in (
        ("pool primitive", "pool_groups", 1),
        ("vertex-record primitive", "vrec_hits", 1),
        ("node-record primitive", "node_records", 1),
        ("point-run primitive (>=3)", "point_run", 3),
        ("bag-rep primitive", "bag_tokens", 1),
    ):
        put("evidence_total", "parts with " + suffix, sum(num(p, col) >= low for p in parts))
    for col in DECIDING_COLUMNS:
        put("evidence_total", col + " part-union total", sum(num(p, col) for p in parts))
    put("evidence_total", "point_run max over parts", max(num(p, "point_run") for p in parts))

    located = [b for b in blocks if b["outcome"] == "located"]
    outcome_counts = Counter(b["outcome"] for b in blocks)
    put("block", "block rows", len(blocks))
    put("block", "located blocks", len(located))
    put("block", "blocks without a store (none)", outcome_counts["none"])
    put("block", "malformed blocks", outcome_counts["malformed"])
    put("block", "part spans_malformed sum", sum(num(p, "spans_malformed") for p in parts))
    put("block", "located CATStdCont", sum(b["block_name"] == "CATStdCont" for b in located))
    put("block", "located CATBRepModeContainer", sum(b["block_name"] == "CATBRepModeContainer" for b in located))
    put("block", "located CATStdCont shipped", sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped" for b in located))
    put("block", "located CATStdCont padded", sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "padded" for b in located))
    put("block", "located CATBRepModeContainer padded", sum(b["block_name"] == "CATBRepModeContainer" and b["tail_law"] == "padded" for b in located))
    put("block", "parts with a CATSeeBodyCont block", len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
    put("block", "parts with a CATXDocLinkCont block", len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
    put("block", "located CATSeeBodyCont stores", sum(b["block_name"] == "CATSeeBodyCont" for b in located))
    put("block", "located CATXDocLinkCont stores", sum(b["block_name"] == "CATXDocLinkCont" for b in located))
    put("block", "located blocks elsewhere (other names)", sum(b["block_name"] not in ("CATStdCont", "CATBRepModeContainer") for b in located))

    blocks_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    located_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for block in blocks:
        blocks_by_part[block["sha256"]].append(block)
        if block["outcome"] == "located":
            located_by_part[block["sha256"]].append(block)

    bad_count: list[str] = []
    bad_names: list[str] = []
    bad_family: list[str] = []
    bad_interval: list[str] = []
    bad_text: list[str] = []
    bad_size: list[str] = []
    for part in parts:
        own = blocks_by_part.get(part["sha256"], [])
        if len(own) != num(part, "n_blocks") or len(own) != num(part, "blocks_probed"):
            bad_count.append(part["path"])
        if Counter(b["block_name"] for b in own) != Counter(part["block_names"].split(";")):
            bad_names.append(part["path"])
        for block in own:
            tag = part["path"] + ":" + block["block_start"]
            if block["container_family"] != FAMILY_BY_BLOCK_NAME.get(block["block_name"], "other-container"):
                bad_family.append(tag)
            if block_evidence(block) != block["evidence"]:
                bad_text.append(tag)
            if block["outcome"] == "located":
                start = num(block, "block_start")
                lo = num(block, "body_lo")
                hi = num(block, "body_hi")
                if not start <= lo < hi <= start + num(block, "region_bytes"):
                    bad_interval.append(tag)
                if num(block, "body_bytes") != hi - lo:
                    bad_size.append(tag)
    put_clean("cross_consistency", "part block count equals block rows", bad_count)
    put_clean("cross_consistency", "part block_names equals block rows", bad_names)
    put_clean("cross_consistency", "block container_family mapping", bad_family)
    put_clean("cross_consistency", "located body interval inside block region", bad_interval)
    put_clean("cross_consistency", "block evidence text from numeric cells", bad_text)
    put_clean("cross_consistency", "block body_bytes equals body_hi-body_lo", bad_size)
    put("cross_consistency", "block sha256 keys outside parts", len({b["sha256"] for b in blocks} - set(part_hashes)))
    block_keys = [(b["sha256"], b["block_start"]) for b in blocks]
    put("cross_consistency", "duplicate (sha256, block_start) block keys", len(block_keys) - len(set(block_keys)))

    span_offenders: list[str] = []
    for part in parts:
        total = (
            len(located_by_part.get(part["sha256"], []))
            + num(part, "self_named_spans")
            + num(part, "outer_tail_shipped")
            + num(part, "outer_tail_trimmed")
        )
        if total != num(part, "spans_located"):
            span_offenders.append(part["path"])
    put_clean("cross_consistency", "spans_located equals located+self-named+outer", span_offenders)
    put("span", "parts carrying a self-named span", sum(num(p, "self_named_spans") > 0 for p in parts))
    put("span", "self-named spans total", sum(num(p, "self_named_spans") for p in parts))
    put("span", "outer wrapper shipped parts", sum(num(p, "outer_tail_shipped") for p in parts))
    put("span", "outer wrapper trimmed parts", sum(num(p, "outer_tail_trimmed") for p in parts))
    put("span", "spans_located total over parts", sum(num(p, "spans_located") for p in parts))

    overlapping: list[str] = []
    below_union: list[str] = []
    for part in parts:
        own_located = located_by_part.get(part["sha256"], [])
        intervals = sorted((num(b, "body_lo"), num(b, "body_hi")) for b in own_located)
        if any(intervals[i][1] > intervals[i + 1][0] for i in range(len(intervals) - 1)):
            overlapping.append(part["path"])
        for col in DECIDING_COLUMNS:
            if num(part, col) < sum(num(b, col) for b in own_located):
                below_union.append(part["path"] + ":" + col)
        if num(part, "point_run") < max((num(b, "point_run") for b in own_located), default=0):
            below_union.append(part["path"] + ":point_run")
    put_clean("union", "located block spans disjoint per part", overlapping)
    put_clean("union", "part union totals at least located-block sums", below_union)

    located_hashes = {b["sha256"] for b in located}
    put("union", "parts with a located block", len(located_hashes))
    put("union", "parts with more than one located block", sum(len(v) > 1 for v in located_by_part.values()))
    put(
        "union",
        "recoverable parts without a located block",
        sum(p["sha256"] not in located_hashes and derived[p["sha256"]]["verdict"] == RECOVERED for p in parts),
    )
    put(
        "union",
        "probado parts without a located block",
        sum(p["sha256"] not in located_hashes and derived[p["sha256"]]["verdict"] == PROBED for p in parts),
    )
    put_clean(
        "union",
        "recoverable parts without located block are outer:trimmed only",
        [
            p["path"]
            for p in parts
            if p["sha256"] not in located_hashes
            and derived[p["sha256"]]["verdict"] == RECOVERED
            and p["located_sources"] != "outer:trimmed"
        ],
    )
    bare_parts = [p for p in parts if derived[p["sha256"]]["strongest"] == "none"]
    put("union", "no-evidence (none) parts", len(bare_parts))
    put_clean(
        "union",
        "no-evidence parts are outer:trimmed only",
        [p["path"] for p in bare_parts if p["located_sources"] != "outer:trimmed" or num(p, "spans_located") != 1],
    )
    for col in DECIDING_COLUMNS:
        put("union", "located-block sum " + col, sum(num(b, col) for b in located))
    put("union", "located-block point_run max", max((num(b, "point_run") for b in located), default=0))

    palm = next((p for p in parts if p["path"] == "model/PalmDown5motors2.CATPart"), None)
    put("palmdown", "PalmDown5motors2 in frame", "yes" if palm else "no")
    if palm is not None:
        palm_std = [b for b in located_by_part.get(palm["sha256"], []) if b["block_name"] == "CATStdCont"]
        palm_block = palm_std[0] if palm_std else None
        palm_census = census_by_hash[palm["sha256"]]
        put("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        put("palmdown", "PalmDown5motors2 census failed_check", palm_census["failed_check"])
        put("palmdown", "PalmDown5motors2 census e5_records", num(palm_census, "e5_records"))
        put("palmdown", "PalmDown5motors2 verdict", derived[palm["sha256"]]["verdict"])
        put("palmdown", "PalmDown5motors2 has located CATStdCont", "yes" if palm_block else "no")
        if palm_block is not None:
            put("palmdown", "PalmDown5motors2 tail law", palm_block["tail_law"])
            put("palmdown", "PalmDown5motors2 block pool_groups", num(palm_block, "pool_groups"))
            put("palmdown", "PalmDown5motors2 block vrec_hits", num(palm_block, "vrec_hits"))
            put("palmdown", "PalmDown5motors2 block node_records", num(palm_block, "node_records"))
            put("palmdown", "PalmDown5motors2 block point_run", num(palm_block, "point_run"))
            put("palmdown", "PalmDown5motors2 block-to-union vrec delta", num(palm, "vrec_hits") - num(palm_block, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union pool_groups", num(palm, "pool_groups"))
        put("palmdown", "PalmDown5motors2 union vrec_hits", num(palm, "vrec_hits"))
        put("palmdown", "PalmDown5motors2 union node_records", num(palm, "node_records"))
        put("palmdown", "PalmDown5motors2 union point_run", num(palm, "point_run"))

    points_only = [p for p in parts if derived[p["sha256"]]["strongest"] == "point-run"]
    put("note_prose", "point-run-only parts", len(points_only))
    put("note_prose", "point-run-only parts stay probado", sum(derived[p["sha256"]]["verdict"] == PROBED for p in points_only))
    if points_only:
        peak_part = max(points_only, key=lambda p: num(p, "point_run"))
        put("note_prose", "point-run-only max run", num(peak_part, "point_run"))
        put(
            "note_prose",
            "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
            "yes" if "CAAMaiUdfForMfgHoleInstance" in peak_part["path"] else "no",
        )
    bag_only = [p for p in parts if derived[p["sha256"]]["strongest"] == "bag-rep"]
    put("note_prose", "bag-rep-only parts", len(bag_only))
    put("note_prose", "bag-rep-only basenames", ",".join(sorted(p["path"].split("/")[-1] for p in bag_only)))
    wt_parts = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
    put("note_prose", "WT15x54/WT18x179.5 parts", len(wt_parts))
    put_clean(
        "note_prose",
        "WT family: vrec>0, node_records=13, pool=0",
        [p["path"] for p in wt_parts if num(p, "vrec_hits") == 0 or num(p, "node_records") != 13 or num(p, "pool_groups") != 0],
    )
    non_std = [b for b in located if b["block_name"] != "CATStdCont"]
    put("note_prose", "non-CATStdCont located blocks", len(non_std))
    if non_std:
        sole = non_std[0]
        put("note_prose", "non-CATStdCont block name", sole["block_name"])
        put("note_prose", "non-CATStdCont part path", sole["path"])
        put("note_prose", "non-CATStdCont tail law", sole["tail_law"])
        put("note_prose", "non-CATStdCont node_records", num(sole, "node_records"))
        put(
            "note_prose",
            "non-CATStdCont pool and vrec both zero",
            "yes" if num(sole, "pool_groups") == 0 and num(sole, "vrec_hits") == 0 else "no",
        )

    rebuilt: dict[tuple[str, str], tuple[str, str]] = {}

    def emit(section: str, key: str, count: object, note: str = "") -> None:
        rebuilt[(section, key)] = (str(count), note)

    emit("frame", "parts", len(parts), "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
    for key, qty in sorted(Counter(p["disposition"] for p in parts).items()):
        emit("frame_disposition", key, qty)
    for key, qty in sorted(verdict_counts.items()):
        emit("verdict", key, qty)
    for (disposition, verdict), qty in sorted(pair_counts.items()):
        emit("disposition_verdict", disposition + "|" + verdict, qty)
    token_counts: Counter[str] = Counter()
    for part in parts:
        token_counts.update(derived[part["sha256"]]["tokens"])
    for key, qty in sorted(token_counts.items()):
        emit("evidence_parts", key, qty, "parts with this primitive")
    for key, qty in sorted(class_counts.items()):
        emit("evidence_class", key, qty, "strongest evidence per part")
    for key, qty in sorted(outcome_counts.items()):
        emit("block_outcome", key, qty)
    family_counts = Counter(FAMILY_BY_BLOCK_NAME.get(b["block_name"], "other-container") for b in located)
    for key, qty in sorted(family_counts.items()):
        emit("located_container", key, qty)
    emit("block_total", "probed", len(blocks))
    for col in DECIDING_COLUMNS:
        emit("evidence_total", col, sum(num(p, col) for p in parts))
    emit("evidence_total", "point_run_max", max((num(p, "point_run") for p in parts), default=0))

    put("summary", "committed summary rows", len(summary))
    with SUMMARY_CSV.open(newline="", encoding="utf-8") as handle:
        put("summary", "summary header", ",".join(next(csv.reader(handle))))
    put("summary", "rebuilt summary rows", len(rebuilt))
    misses = 0
    for row in summary:
        qty, note = rebuilt.get((row["section"], row["key"]), ("<missing>", "<missing>"))
        text = qty + "|" + note
        put("summary", "summary row " + row["section"] + "|" + row["key"], text)
        if text != row["count"] + "|" + row["note"]:
            misses += 1
    put("summary", "summary rows not reproduced", misses)

    headcounts = (len(parts), verdict_counts[RECOVERED], verdict_counts[PROBED], len(blocks), len(located))
    return found, headcounts


def build_records() -> tuple[list[dict[str, str]], tuple[int, ...]]:
    observed, headcounts = compute_observed()
    records = []
    for expected in load_expected():
        got = observed.get((expected["category"], expected["description"]), "<missing>")
        records.append(
            {
                "check_id": expected["check_id"],
                "category": expected["category"],
                "description": expected["description"],
                "expected": expected["expected"],
                "observed": got,
                "result": "MATCH" if got == expected["expected"] else "MISMATCH",
            }
        )
    return records, headcounts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT_CSV)
    parser.add_argument("--check", action="store_true", help="recompute in memory and compare against the committed --out")
    args = parser.parse_args(argv)
    records, (n_parts, n_recovered, n_probed, n_blocks, n_located) = build_records()
    mismatches = [r for r in records if r["result"] != "MATCH"]
    if args.check:
        if rows_of(args.out) != records:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"checks={len(records)} matches={len(records) - len(mismatches)} mismatches={len(mismatches)}")
    print(f"parts={n_parts} recoverable={n_recovered} probado={n_probed} blocks={n_blocks} located={n_located}")
    for record in mismatches:
        print(
            f"MISMATCH {record['check_id']} {record['category']}: {record['description']} "
            f"expected={record['expected']} observed={record['observed']}",
            file=sys.stderr,
        )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
