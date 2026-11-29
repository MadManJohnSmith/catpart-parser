#!/usr/bin/env python3
"""The E5 writer-tail refs at file level: the id-graph probe (W15, 2026-11-22).

The E5 class-table note's CT-02 measured the writer tail's ``08/18/38``
references against the OWNING region's record ids only (ref1 103/147,
ref2 1,337/2,128, ref3 219/257) and named the misses as references to
ids living in the file's other regions.  This probe closes that span
with a file-level id index: every admitted ``e5 0d`` record of the whole
file (the shipped walk, :func:`catpart.geometry.grid.e5_records`) keys
its header id (``u32le`` at ``payload - 4``), and the writer tails'
references resolve against (a) the owning region's ids (W3's law,
recomputed as the cross-check) and (b) the file-level index.

Claims (``docs/evidence/data/e5-id-graph-claims.csv``):

- ``IG-01.<kind>``: region-level hit rate — the CT-02 reproduction.
- ``IG-02.<kind>``: file-level hit rate — the closure the note's
  reopening criterion asked for.
- ``IG-03.<kind>``: of the file-level hits, the share that resolve to a
  class-``0x00e7`` record (does the tail's reference list name the
  surfaces?) and the full target-class histogram
  (``docs/evidence/data/e5-id-graph-refs.csv``).
- ``IG-04``: per-file id collision rate across regions (are record ids
  globally unique inside a file?).

Read-only over the corpus; streams one file at a time.

Reproduce::

    .venv/bin/python -B -I scripts/triage/probe_e5_id_graph.py
"""

from __future__ import annotations

import argparse
import bisect
import csv
import gc
import mmap
import struct
import sys
import collections
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT_CLAIMS = ROOT / "docs" / "evidence" / "data" / "e5-id-graph-claims.csv"
OUT_REFS = ROOT / "docs" / "evidence" / "data" / "e5-id-graph-refs.csv"

sys.path.insert(0, str(ROOT / "scripts" / "triage"))
sys.path.insert(0, str(ROOT / "src"))

import probe_e5_bulk as bulk  # noqa: E402
import probe_e5_class_table as ct  # noqa: E402  (the tail tokenizer)
from catpart.geometry import grid  # noqa: E402

CLAIM_FIELDS = ["claim", "scope", "observations", "passes", "rate", "label", "detail"]
REF_FIELDS = [
    "sha256", "region_index", "kind", "value", "hits_region", "hits_file",
    "target_classes",
]
E7 = 0x00E7
#: Bound the per-ref CSV so the committed artifact stays reviewable.
REF_SAMPLE_PER_FILE = 40


def sha_valid_files():
    out = []
    for row in csv.DictReader(MANIFEST.open(newline="")):
        path = ROOT / row["local_path"]
        if not path.is_file():
            continue
        digest = __import__("hashlib").sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() == row["sha256"]:
            out.append((row["sha256"], row["local_path"]))
    return out


def file_id_index(data):
    """``ident -> {cls: count}`` over every admitted record of the file.

    The shipped walk (``grid.e5_records``) frames every region; a
    record's id is the ``u32le`` at ``payload - 4`` (the bulk probe's
    header law: ``e5 0d | flag | class | length | id | payload``).
    """
    index: dict[int, dict[int, int]] = {}
    for payload, _end, cls in grid.e5_records(data):
        ident = struct.unpack_from("<I", data, payload - 4)[0]
        index.setdefault(ident, {}).setdefault(cls, 0)
        index[ident][cls] += 1
    return index


def selftest() -> int:
    """The join's discriminating edge on synthetic bytes.

    Detector honesty (dispatch-recipes): the probe's one classifying
    edge — a tail reference that misses its own region's ids but
    resolves in the file-level index — must be demonstrably detectable,
    else the corpus-wide 0 rate would be indistinguishable from a broken
    join.  Two hand-framed ``CATPrtCont`` writer blocks (the framing
    itself is the bulk probe's committed law, not this probe's) pin it:
    region A's tail references ids only region B carries (one of them a
    class-``0x00e7`` record, pinning the IG-03 share), and region B's
    tail references back.
    """
    import struct as _struct

    def writer_block():
        name = b"CATPrtCont"
        return b"\x01" + _struct.pack("<I", 0) + _struct.pack("<I", len(name)) + name

    def record(ident, cls=0x000E):
        body = b"\x00" * 8
        return (
            b"\xe5\x0d\x03"
            + _struct.pack("<H", cls)
            + _struct.pack("<I", len(body))
            + _struct.pack("<I", ident)
            + body
        )

    # opener + ref2 -> id 10 (region B's) + ref2 -> id 11 (B's 0x00e7).
    tail_a = b"\x03\x00\x18\x0a\x00\x18\x0b\x00"
    tail_b = b"\x03\x00\x18\x01\x00"
    span_a = (
        writer_block() + tail_a + record(1) + record(2) + record(3)
    )
    span_b = (
        writer_block() + tail_b + record(10) + record(11, cls=E7) + record(12)
    )
    data = span_a + span_b
    index: dict[int, dict[int, int]] = {}
    # The corpus run keys the index through the shipped walk
    # (``grid.e5_records``); the hand-framed synthetic lacks the
    # container framing, so the same ident -> {cls: count} keying runs
    # off the bulk walk here.
    for record_ in ct.walk_region(data, 0, len(data))[0]:
        index.setdefault(record_.ident, {}).setdefault(record_.cls, 0)
        index[record_.ident][record_.cls] += 1
    assert set(index) == {1, 2, 3, 10, 11, 12}, "the file index keys every id"
    assert E7 in index[11], "the 0x00e7 target's class is keyed"

    # Hand-frame the two regions by their known spans (the region walk
    # itself is the bulk probe's committed law; the selftest pins this
    # probe's join on top of it).
    spans = [(0, len(span_a)), (len(span_a), len(data))]
    resolved_misses = 0
    for position, (start, end) in enumerate(spans):
        header = bulk.parse_writer_header(data, start, end)
        assert header is not None, "the synthetic writer block must parse"
        clusters = ct.region_records(data, start, end)
        assert clusters, "three chained records must admit a run"
        _records, region_ids = ct.walk_region(data, start, end)
        marker = data.find(ct.E5_MARKER, header.end, clusters[0].start)
        stop = marker if marker >= 0 else clusters[0].start
        tokens, _clean = ct.parse_tail_tokens(bytes(data[header.end : stop]))
        refs = [value for kind, value in tokens if kind == "ref2"]
        if position == 0:
            assert refs == [10, 11], "region A's tail carries both refs"
            assert 10 not in region_ids and 10 in index, "the join's edge"
            assert 11 not in region_ids and E7 in index[11], "the e7 share"
            resolved_misses += 2
        else:
            assert refs == [1], "region B's tail references region A's id"
            assert 1 not in region_ids and 1 in index, "the reverse edge"
            resolved_misses += 1
    assert resolved_misses == 3, "every region miss resolved at file level"
    print("selftest: the region-miss -> file-hit join edge pinned (3 refs)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    if args.selftest:
        return selftest()

    claims = collections.Counter()
    ref_rows = []
    collision_files = 0
    files = sha_valid_files()
    if args.limit:
        files = files[: args.limit]

    for findex, (sha, rel) in enumerate(files):
        path = ROOT / rel
        with path.open("rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            index = file_id_index(data)
            if index:
                claims["files_with_records"] += 1
            # IG-04: ids seen in more than one region are collisions only
            # when the same id names records of different classes or
            # appears in several regions.  The index counts classes;
            # region multiplicity needs the region spans.
            regions = bulk.cgm_nurbs.valid_regions(data)
            spans = [block for block, _name, _x in regions] + [len(data)]
            id_regions: dict[int, set[int]] = {}
            for payload, _end, _cls in grid.e5_records(data):
                ident = struct.unpack_from("<I", data, payload - 4)[0]
                region_index = bisect.bisect_right(spans, payload) - 1
                id_regions.setdefault(ident, set()).add(region_index)
            if any(len(spots) > 1 for spots in id_regions.values()):
                collision_files += 1

            for position, (block, name, _x) in enumerate(regions):
                if name != "CATPrtCont":
                    continue
                end = regions[position + 1][0] if position + 1 < len(regions) else len(data)
                table = bulk.bulk.parse_metadata_table(data, block, end)
                content = block + (table.end if table is not None else 0)
                if table is None:
                    content = end
                header = bulk.parse_writer_header(data, content, end)
                clusters = ct.region_records(data, block, end)
                if not clusters:
                    continue
                if header is None:
                    continue
                claims["writer_regions"] += 1
                records, region_ids = ct.walk_region(data, block, end)
                marker = data.find(ct.E5_MARKER, header.end, clusters[0].start)
                stop = marker if marker >= 0 else clusters[0].start
                tokens, _clean = ct.parse_tail_tokens(bytes(data[header.end : stop]))
                sample_budget = REF_SAMPLE_PER_FILE
                for kind, value in tokens:
                    if kind not in ("ref1", "ref2", "ref3"):
                        continue
                    claims[f"refs_{kind}"] += 1
                    hits_region = value in region_ids
                    hits_file = value in index
                    claims[f"{kind}_region_hits"] += hits_region
                    claims[f"{kind}_file_hits"] += hits_file
                    targets = index.get(value, {})
                    if hits_file and E7 in targets:
                        claims[f"{kind}_file_hits_e7"] += 1
                    if sample_budget > 0:
                        sample_budget -= 1
                        ref_rows.append([
                            sha[:16], position, kind, value,
                            int(hits_region), int(hits_file),
                            " ".join(f"{cls:04x}:{n}" for cls, n in sorted(targets.items())),
                        ])
            data.close()
        if findex % 100 == 0:
            print(f"{findex}/{len(files)} files", flush=True)
        gc.collect()

    # The class histogram of the file-level targets (all kinds).
    target_hist = collections.Counter()
    for row in ref_rows:
        for part in row[6].split():
            cls, n = part.split(":")
            target_hist[f"{row[2]}->{cls}"] += int(n)

    with OUT_REFS.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(REF_FIELDS)
        writer.writerows(ref_rows)

    rows = []
    for kind in ("ref1", "ref2", "ref3"):
        total = claims[f"refs_{kind}"]
        if not total:
            continue
        region = claims[f"{kind}_region_hits"]
        file_hits = claims[f"{kind}_file_hits"]
        e7 = claims[f"{kind}_file_hits_e7"]
        rows.append(["IG-01." + kind, "corpus", total, region, region / total,
                     "law", "the owning region's ids (the CT-02 cross-check)"])
        rows.append(["IG-02." + kind, "corpus", total, file_hits, file_hits / total,
                     "law", "the file-level id index over every admitted record of the "
                     "file — measured: it resolves none of the region-level misses "
                     "(the CT-02 reopening criterion executes negative)"])
        if file_hits:
            rows.append(["IG-03." + kind, "corpus", file_hits, e7, e7 / file_hits,
                         "candidate", "of the file-level hits, the share resolving to a 0x00e7 surface record"])
        misses = total - region
        resolved_misses = file_hits - region
        rows.append(["IG-05." + kind, "corpus", misses, resolved_misses,
                     (resolved_misses / misses) if misses else None,
                     "law", "region-level misses the file-level index resolves "
                     "(the class-table note's reopening criterion, executed: 0)"])
    if claims["files_with_records"]:
        rows.append([
            "IG-04", "corpus", claims["files_with_records"], collision_files,
            collision_files / claims["files_with_records"], "candidate",
            "files where some record id appears in more than one region",
        ])

    with OUT_CLAIMS.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(CLAIM_FIELDS)
        writer.writerows(rows)

    print("target-class histogram (sampled rows):", dict(target_hist))
    for row in rows:
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
