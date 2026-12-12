#!/usr/bin/env python3
"""Probe the 46 store-ausente / no-e5 parts of the dyn-129 census (dyn-151).

The dyn-129 census left 25 ``store-ausente`` and 21 ``no-e5-geometry`` rows
with one explicit limit: the census only inspects the *located* store body, so
it cannot decide whether the geometry lives in another container.  This probe
answers that per part, read-only, with the locator laws already committed in
the repository:

- **shipped block law**: :func:`catpart.geometry.store.locate_store` over every
  valid storage block (``CATStdCont``, ``CATXDocLinkCont``,
  ``CATSeeBodyCont`` and every other block name, the stage-12
  ``other-container`` family), with the shipped / overshoot / padded tail laws.
- **self-named-tail law**: a ``CATIA_V5 CB0001`` catalog whose tail ends at
  its own ``CB__END`` and satisfies the N6 trailer laws on its own length
  (the extended-header / dual-catalog generation, measured by
  ``missing_store_census_probe.py``).
- **outer-wrapper law**: the offset-0 ``V5_CFV2`` header's dword8/dword12
  window as a store span (shipped or trimmed to its ``CB__END``).

For every located span the probe measures the body's decodable-unit evidence:
``01 06`` pool groups, ``05 08 01`` vertex records, ``04 04 fd ff`` node
records, 12-byte-stride point runs and ``CAT3DBagRep``/``CATSurfacicRep``
tokens.  A part is:

- ``store-recuperable-con-evidencia`` when at least one located span's body
  carries a pool group, a vertex record or a >=3 point run;
- ``probado-sin-geometria`` otherwise (no span validates, or every validated
  span's body is empty of those primitives).

The second label is not proof of an empty part: it is the honest result of
the committed locators.  ``bag_tokens``/``node_records`` are reported so a
payload that exists without a decodable unit stays visible.

Deterministic: the frame is the dyn-129 rows sorted by sha256 (all 46, a
superset of the required >=30 sample), shards are ``index % shards``, and no
timestamp or float reaches the CSVs.

Run from the repository root::

    # one shard (VM, foreground)
    .venv/bin/python scripts/triage/build_dyn151_store_probes.py \
        --corpus-root "$HOME/dev/catpart-corpus" --shard 0 --shards 4 \
        --out-dir .runtime/vm-run

    # merge the shards into the committed CSVs
    .venv/bin/python scripts/triage/build_dyn151_store_probes.py \
        --merge .runtime/vm-run --out-dir docs/evidence/data

    # CI-safe structural check of the committed CSVs (no corpus)
    .venv/bin/python scripts/triage/build_dyn151_store_probes.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import glob
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import pool, store  # noqa: E402

CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT_DIR = ROOT / "docs/evidence/data"

PARTS_NAME = "dyn-151-store-probes.csv"
BLOCKS_NAME = "dyn-151-store-probes-blocks.csv"
SUMMARY_NAME = "dyn-151-store-probes-summary.csv"

FRAME_DISPOSITIONS = ("store-ausente", "no-e5-geometry")

VERDICT_RECOVERABLE = "store-recuperable-con-evidencia"
VERDICT_PROBED_EMPTY = "probado-sin-geometria"

DETECTOR_LIMITS = {
    VERDICT_RECOVERABLE: (
        "whether the located pool is decodable into a mesh by the shipped "
        "exporter: the probe measures pool/vertex primitives, never decodes "
        "or writes geometry"
    ),
    VERDICT_PROBED_EMPTY: (
        "whether geometry lives in a container no committed locator bounds: "
        "every valid block was probed with the shipped law, the self-named-"
        "tail law and the outer-wrapper law; no validated span with payload "
        "is not proof that the part has no shape"
    ),
}

PARTS_COLUMNS = (
    "sha256",
    "sample_rank",
    "split",
    "path",
    "kind",
    "disposition",
    "error_class",
    "size_bytes",
    "header_family",
    "n_blocks",
    "block_names",
    "blocks_probed",
    "spans_located",
    "spans_malformed",
    "located_sources",
    "self_named_spans",
    "outer_tail_shipped",
    "outer_tail_trimmed",
    "pool_groups",
    "vrec_hits",
    "node_records",
    "point_run",
    "bag_tokens",
    "evidence_sources",
    "evidence_class",
    "verdict",
    "detector_does_not_discriminate",
)

BLOCKS_COLUMNS = (
    "sha256",
    "path",
    "disposition",
    "block_start",
    "block_name",
    "container_family",
    "region_bytes",
    "outcome",
    "tail_law",
    "origin",
    "body_lo",
    "body_hi",
    "body_bytes",
    "pool_groups",
    "vrec_hits",
    "node_records",
    "point_run",
    "bag_tokens",
    "evidence",
)

SUMMARY_COLUMNS = ("section", "key", "count", "note")

BAG_TOKENS = (b"CAT3DBagRep", b"CATSurfacicRep")
NODE_RECORD = b"\x04\x04\xfd\xff"
PAYLOAD_BLOCKS = (
    "CATStdCont",
    "CATSeeBodyCont",
    "CATBRepModeContainer",
    "CGMGeom",
    "CATCGRCont",
)


def container_family(name: str) -> str:
    return {
        "CATStdCont": store.CONTAINER_STDCONT,
        "CATXDocLinkCont": store.CONTAINER_XDOCLINK,
        "CATSeeBodyCont": store.CONTAINER_SEEBODY,
    }.get(name, store.CONTAINER_OTHER)


def header_family(data: bytes) -> str:
    if len(data) < 32 or data[:8] != store.V5_CFV2:
        return "non-catia"
    if data[16:24] == b"\xff" * 8:
        return "ff8"
    d16 = int.from_bytes(data[16:20], "big")
    d20 = int.from_bytes(data[20:24], "big")
    if d16 and d20:
        return "dual-catalog"
    return "v5-other"


def _is_point(data: bytes, o: int) -> bool:
    x, y, z = struct.unpack_from("<3f", data, o)
    return (
        math.isfinite(x)
        and math.isfinite(y)
        and math.isfinite(z)
        and 1e-2 < abs(x) < 1e5
        and 1e-2 < abs(y) < 1e5
        and 1e-2 < abs(z) < 1e5
    )


def point_run(data: bytes, lo: int, hi: int) -> int:
    """Longest 12-byte-stride finite-point run inside ``data[lo:hi]``."""
    best = 0
    for o in range(lo, hi - 11):
        if not _is_point(data, o):
            continue
        if o - 12 >= lo and _is_point(data, o - 12):
            continue  # not the start of a run
        k = 1
        q = o + 12
        while q + 12 <= hi and _is_point(data, q):
            k += 1
            q += 12
        best = max(best, k)
    return best


def body_evidence(data: bytes, lo: int, hi: int) -> dict[str, int]:
    lo = max(0, lo)
    hi = min(len(data), hi)
    if hi <= lo:
        return {
            "pool_groups": 0,
            "vrec_hits": 0,
            "node_records": 0,
            "point_run": 0,
            "bag_tokens": 0,
        }
    seg = data[lo:hi]
    pool_groups = 0
    for w in store.find_all(seg, pool.FULL_WRAP, 0, len(seg)):
        if bytes(seg[w + 8 : w + 10]) == pool.POOL_SUBKIND:
            pool_groups += 1
    return {
        "pool_groups": pool_groups,
        "vrec_hits": len(store.find_all(seg, pool.VREC, 0, len(seg))),
        "node_records": len(store.find_all(seg, NODE_RECORD, 0, len(seg))),
        "point_run": point_run(data, lo, hi),
        "bag_tokens": sum(seg.count(t) for t in BAG_TOKENS),
    }


def has_evidence(ev: dict[str, int]) -> bool:
    """Payload evidence: a decodable unit, BRep nodes or a bag-rep token.

    A lone 12-byte point run is a presence heuristic (float triples occur by
    chance in catalogs), so it is reported but never decides the verdict.
    """
    return (
        ev["pool_groups"] > 0
        or ev["vrec_hits"] > 0
        or ev["node_records"] > 0
        or ev["bag_tokens"] > 0
    )


def evidence_class(evs: list[dict[str, int]]) -> str:
    """Strongest evidence across spans, weakest last."""
    if any(ev["pool_groups"] for ev in evs):
        return "pool"
    if any(ev["vrec_hits"] for ev in evs):
        return "vertex-records"
    if any(ev["node_records"] for ev in evs):
        return "topology"
    if any(ev["bag_tokens"] for ev in evs):
        return "bag-rep"
    if any(ev["point_run"] >= 3 for ev in evs):
        return "point-run"
    return "none"


def evidence_text(ev: dict[str, int]) -> str:
    parts = []
    if ev["pool_groups"]:
        parts.append(f"pool:{ev['pool_groups']}")
    if ev["vrec_hits"]:
        parts.append(f"vrec:{ev['vrec_hits']}")
    if ev["point_run"] >= 3:
        parts.append(f"points:{ev['point_run']}")
    if ev["node_records"]:
        parts.append(f"nodes:{ev['node_records']}")
    if ev["bag_tokens"]:
        parts.append(f"bag:{ev['bag_tokens']}")
    return ";".join(parts)


def self_named_spans(data: bytes, blocks, d8: int) -> list[dict[str, object]]:
    """CB0001 catalogs whose own tail validates, with their body intervals."""
    out = []
    for cb in store.find_all(data, store.CB0001, 0, len(data)):
        end = data.find(store.CB_END, cb)
        if end < 0:
            continue
        tail = bytes(data[cb : end + 8])
        if not store.validate_catalog_tail(tail):
            continue
        owner = None
        for blk, name in blocks:
            if blk <= cb < store.probe_region(data, blk, blocks, d8):
                owner = (blk, name)
                break
        if owner is None:
            continue
        rend = store.probe_region(data, owner[0], blocks, d8)
        out.append(
            {
                "owner": owner[1],
                "owner_start": owner[0],
                "catalog": cb,
                "intervals": [(owner[0] + 64, cb), (end + 8, rend)],
            }
        )
    return out


def outer_wrapper(data: bytes, d8: int, d12: int) -> dict[str, object] | None:
    """The offset-0 header window as a store span (shipped or CB__END-trimmed)."""
    size = len(data)
    if d8 < 64 or d8 + d12 > size:
        return None
    shipped = store.validate_catalog_tail(bytes(data[d8 : d8 + d12]))
    trimmed = False
    if not shipped:
        end = data.find(store.CB_END, d8, d8 + d12)
        if end >= 0 and store.validate_catalog_tail(bytes(data[d8 : end + 8])):
            trimmed = True
    if not (shipped or trimmed):
        return None
    return {
        "interval": (64, d8),
        "shipped": shipped,
        "trimmed": trimmed,
    }


def merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Union of half-open byte intervals (candidate spans overlap)."""
    ordered = sorted((max(0, lo), hi) for lo, hi in intervals if hi > lo)
    merged: list[tuple[int, int]] = []
    for lo, hi in ordered:
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def measure(meta: dict[str, str], census_row: dict[str, str], rank: int):
    data = Path(meta["local"]).read_bytes()
    size = len(data)
    d = [int.from_bytes(data[k : k + 4], "big") for k in range(0, 32, 4)]
    d8 = d[2] if size >= 12 else 0
    blocks = store.valid_blocks(data)

    block_rows = []
    located = []
    malformed = 0
    for blk, name in blocks:
        rend = store.probe_region(data, blk, blocks, d8)
        family = container_family(name)
        try:
            span = store.locate_store(
                data, blk, blocks, d8, container=store.CONTAINER_OTHER
            )
            outcome = "located" if span is not None else "none"
        except Exception:  # ExportError is a classification, not a crash
            span = None
            outcome = "malformed"
            malformed += 1
        ev = (
            body_evidence(data, span.body_lo, span.body_hi)
            if span is not None
            else {
                "pool_groups": 0,
                "vrec_hits": 0,
                "node_records": 0,
                "point_run": 0,
                "bag_tokens": 0,
            }
        )
        if span is not None:
            located.append((family, span, ev))
        block_rows.append(
            {
                "sha256": meta["sha256"],
                "path": census_row["path"],
                "disposition": census_row["disposition"],
                "block_start": blk,
                "block_name": name,
                "container_family": family,
                "region_bytes": rend - blk,
                "outcome": outcome,
                "tail_law": span.tail_law if span is not None else "",
                "origin": span.origin if span is not None else "",
                "body_lo": span.body_lo if span is not None else "",
                "body_hi": span.body_hi if span is not None else "",
                "body_bytes": (span.body_hi - span.body_lo) if span is not None else 0,
                **ev,
                "evidence": evidence_text(ev),
            }
        )

    self_named = self_named_spans(data, blocks, d8)
    outer = outer_wrapper(data, d8, d[3] if size >= 16 else 0)

    # Candidate spans overlap (a self-named body can be the shipped body);
    # measure the union so a primitive is counted once.
    intervals = [(span.body_lo, span.body_hi) for _, span, _ in located]
    for span in self_named:
        intervals.extend(span["intervals"])
    if outer is not None:
        intervals.append(outer["interval"])
    all_evidence = [body_evidence(data, lo, hi) for lo, hi in merge_intervals(intervals)]
    totals = {
        key: sum(ev[key] for ev in all_evidence)
        for key in ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
    }
    totals["point_run"] = max((ev["point_run"] for ev in all_evidence), default=0)
    sources = []
    if any(ev["pool_groups"] for ev in all_evidence):
        sources.append("pool")
    if any(ev["vrec_hits"] for ev in all_evidence):
        sources.append("vrec")
    if any(ev["point_run"] >= 3 for ev in all_evidence):
        sources.append("points")
    if any(ev["node_records"] for ev in all_evidence):
        sources.append("nodes")
    if any(ev["bag_tokens"] for ev in all_evidence):
        sources.append("bag")
    klass = evidence_class(all_evidence)
    verdict = (
        VERDICT_RECOVERABLE
        if any(has_evidence(ev) for ev in all_evidence)
        else VERDICT_PROBED_EMPTY
    )

    located_sources = ";".join(
        f"{family}:{span.block_start}:{span.tail_law}" for family, span, _ in located
    )
    if self_named:
        located_sources = ";".join(
            filter(
                None,
                [
                    located_sources,
                    ";".join(
                        f"self-named:{s['owner']}@{s['catalog']}" for s in self_named
                    ),
                ],
            )
        )
    if outer is not None:
        law = "shipped" if outer["shipped"] else "trimmed"
        located_sources = ";".join(
            filter(None, [located_sources, f"outer:{law}"])
        )

    part_row = {
        "sha256": meta["sha256"],
        "sample_rank": rank,
        "split": meta["split"],
        "path": census_row["path"],
        "kind": census_row["kind"],
        "disposition": census_row["disposition"],
        "error_class": census_row["error_class"],
        "size_bytes": size,
        "header_family": header_family(data),
        "n_blocks": len(blocks),
        "block_names": ";".join(name for _, name in blocks),
        "blocks_probed": len(blocks),
        "spans_located": len(located) + len(self_named) + (1 if outer else 0),
        "spans_malformed": malformed,
        "located_sources": located_sources,
        "self_named_spans": len(self_named),
        "outer_tail_shipped": int(bool(outer and outer["shipped"])),
        "outer_tail_trimmed": int(bool(outer and outer["trimmed"])),
        **totals,
        "evidence_sources": ";".join(sources),
        "evidence_class": klass,
        "verdict": verdict,
        "detector_does_not_discriminate": DETECTOR_LIMITS[verdict],
    }
    return part_row, block_rows


def load_frame() -> list[dict[str, str]]:
    with CENSUS.open(newline="", encoding="utf-8") as handle:
        rows = [
            row
            for row in csv.DictReader(handle)
            if row["disposition"] in FRAME_DISPOSITIONS
        ]
    rows.sort(key=lambda row: row["sha256"])
    return rows


def load_manifest() -> dict[str, dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return {row["sha256"]: row for row in csv.DictReader(handle)}


def write_csv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build_summary(parts, blocks) -> list[dict[str, str]]:
    rows = []

    def add(section, key, count, note=""):
        rows.append(
            {"section": section, "key": key, "count": str(count), "note": note}
        )

    add(
        "frame",
        "parts",
        len(parts),
        "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)",
    )
    dispositions = collections.Counter(p["disposition"] for p in parts)
    for name, count in sorted(dispositions.items()):
        add("frame_disposition", name, count)
    verdicts = collections.Counter(p["verdict"] for p in parts)
    for name, count in sorted(verdicts.items()):
        add("verdict", name, count)
    by_pair = collections.Counter((p["disposition"], p["verdict"]) for p in parts)
    for (disposition, verdict), count in sorted(by_pair.items()):
        add("disposition_verdict", f"{disposition}|{verdict}", count)
    sources = collections.Counter()
    for p in parts:
        for source in filter(None, p["evidence_sources"].split(";")):
            sources[source] += 1
    for name, count in sorted(sources.items()):
        add("evidence_parts", name, count, "parts with this primitive")
    classes = collections.Counter(p["evidence_class"] for p in parts)
    for name, count in sorted(classes.items()):
        add("evidence_class", name, count, "strongest evidence per part")
    outcomes = collections.Counter(b["outcome"] for b in blocks)
    for name, count in sorted(outcomes.items()):
        add("block_outcome", name, count)
    families = collections.Counter(
        b["container_family"] for b in blocks if b["outcome"] == "located"
    )
    for name, count in sorted(families.items()):
        add("located_container", name, count)
    add("block_total", "probed", len(blocks))
    add(
        "evidence_total",
        "pool_groups",
        sum(int(p["pool_groups"]) for p in parts),
    )
    add("evidence_total", "vrec_hits", sum(int(p["vrec_hits"]) for p in parts))
    add("evidence_total", "node_records", sum(int(p["node_records"]) for p in parts))
    add("evidence_total", "bag_tokens", sum(int(p["bag_tokens"]) for p in parts))
    add(
        "evidence_total",
        "point_run_max",
        max((int(p["point_run"]) for p in parts), default=0),
    )
    return rows


def cmd_shard(args) -> int:
    frame = load_frame()
    manifest = load_manifest()
    corpus = Path(args.corpus_root)
    parts = []
    blocks = []
    for rank, row in enumerate(frame):
        if rank % args.shards != args.shard:
            continue
        meta = dict(manifest[row["sha256"]])
        meta["local"] = str(corpus / meta["local_path"])
        part, block_rows = measure(meta, row, rank)
        parts.append(part)
        blocks.extend(block_rows)
    suffix = f".shard{args.shard}-of-{args.shards}.csv"
    out_dir = Path(args.out_dir)
    write_csv(out_dir / (PARTS_NAME.replace(".csv", suffix)), PARTS_COLUMNS, parts)
    write_csv(out_dir / (BLOCKS_NAME.replace(".csv", suffix)), BLOCKS_COLUMNS, blocks)
    print(f"shard {args.shard}/{args.shards}: {len(parts)} parts, {len(blocks)} blocks")
    return 0


def cmd_merge(args) -> int:
    src = Path(args.merge)
    parts = []
    blocks = []
    for path in sorted(glob.glob(str(src / (PARTS_NAME.replace(".csv", ".shard*.csv"))))):
        parts.extend(read_csv(Path(path)))
    for path in sorted(glob.glob(str(src / (BLOCKS_NAME.replace(".csv", ".shard*.csv"))))):
        blocks.extend(read_csv(Path(path)))
    if not parts:
        raise SystemExit(f"no shard fragments under {src}")
    parts.sort(key=lambda row: row["sha256"])
    blocks.sort(
        key=lambda row: (
            row["sha256"],
            int(row["block_start"]),
        )
    )
    for rank, row in enumerate(parts):
        row["sample_rank"] = rank
    out_dir = Path(args.out_dir)
    write_csv(out_dir / PARTS_NAME, PARTS_COLUMNS, parts)
    write_csv(out_dir / BLOCKS_NAME, BLOCKS_COLUMNS, blocks)
    write_csv(out_dir / SUMMARY_NAME, SUMMARY_COLUMNS, build_summary(parts, blocks))
    print(f"merged {len(parts)} parts, {len(blocks)} blocks -> {out_dir}")
    return 0


def cmd_check(args) -> int:
    out_dir = Path(args.out_dir)
    parts = read_csv(out_dir / PARTS_NAME)
    blocks = read_csv(out_dir / BLOCKS_NAME)
    summary = read_csv(out_dir / SUMMARY_NAME)
    errors = []
    if not parts or tuple(parts[0].keys()) != PARTS_COLUMNS:
        errors.append("parts header mismatch")
    if not blocks or tuple(blocks[0].keys()) != BLOCKS_COLUMNS:
        errors.append("blocks header mismatch")
    if not summary or tuple(summary[0].keys()) != SUMMARY_COLUMNS:
        errors.append("summary header mismatch")
    shas = [row["sha256"] for row in parts]
    if shas != sorted(shas) or len(shas) != len(set(shas)):
        errors.append("parts not sha256-sorted/unique")
    if len(parts) < 30:
        errors.append(f"frame {len(parts)} < 30")
    for row in parts:
        if row["verdict"] not in DETECTOR_LIMITS:
            errors.append(f"unknown verdict {row['verdict']}")
        if row["detector_does_not_discriminate"] != DETECTOR_LIMITS[row["verdict"]]:
            errors.append(f"detector limit mismatch for {row['sha256']}")
        if not row["blocks_probed"]:
            errors.append(f"no blocks probed for {row['sha256']}")
    part_ids = set(shas)
    for row in blocks:
        if row["sha256"] not in part_ids:
            errors.append(f"block row for unknown part {row['sha256']}")
    expected = build_summary(parts, blocks)
    if summary != expected:
        errors.append("summary does not reproduce from parts+blocks")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"ok: {len(parts)} parts, {len(blocks)} blocks, {len(summary)} summary rows")
    return 0


def cmd_anchor(args) -> int:
    frame = {row["path"]: row for row in load_frame()}
    manifest = load_manifest()
    target = next(
        (row for row in frame.values() if row["path"] == args.anchor), None
    )
    if target is None:
        raise SystemExit(f"{args.anchor} is not in the dyn-129 store/no-e5 frame")
    meta = dict(manifest[target["sha256"]])
    meta["local"] = str(Path(args.corpus_root) / meta["local_path"])
    part, block_rows = measure(meta, target, 0)
    for key, value in part.items():
        print(f"{key} {value}")
    for row in block_rows:
        print(
            f"block {row['block_start']} {row['block_name']} "
            f"{row['outcome']} {row['tail_law']} {row['evidence']}"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--shard", type=int, default=None)
    parser.add_argument("--shards", type=int, default=None)
    parser.add_argument("--merge", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--anchor", default=None)
    args = parser.parse_args()
    if args.check:
        return cmd_check(args)
    if args.merge is not None:
        return cmd_merge(args)
    if args.anchor is not None:
        if args.corpus_root is None:
            parser.error("--corpus-root is required with --anchor")
        return cmd_anchor(args)
    if args.shard is not None or args.shards is not None:
        if args.shard is None or args.shards is None:
            parser.error("--shard and --shards go together")
        if not (0 <= args.shard < args.shards):
            parser.error("--shard must be in [0, --shards)")
        if args.corpus_root is None:
            parser.error("--corpus-root is required")
        return cmd_shard(args)
    parser.error("choose --shard/--shards, --merge, --check or --anchor")


if __name__ == "__main__":
    raise SystemExit(main())
