#!/usr/bin/env python3
"""Evaluate assembly file resolution, placement attribution and TR-1700 poses.

Three measurements of ``catpart.assembly`` (one product at a time, bounded
memory, deterministic manifest order):

1. **Missing-file classification** (``--dev``): every ``missing-file`` record
   of the pre-dyn-46 walk (reproduced with ``resolution="exact"``) is labelled
   by the normalisation ladder of :mod:`catpart.assembly.resolve`
   (``exact``/``normalised``/``ambiguous``/``absent``, with the rule that
   decided), and the post-change graph is counted on the same products.

2. **Placement attribution** (``--dev``): every ``undecodable-placement``
   record is attributed to the document-level cause measured from the bytes
   (name-table record/own-child counts, shared connector bodies, identity
   frames, positional count mismatches, legacy 129-byte layer), with a
   hexdump excerpt (<= 64 bytes) of the record shape.

3. **TR-1700 before/after** (``--tr1700``): the nine CATIA reference
   assemblies are rebuilt and paired with the reference STEP solids exactly
   as dyn-36 did (the matcher helpers of ``eval_assembly_graph`` are reused
   read-only); the committed dyn-36 summary is the "before" side.

Outputs (``docs/evidence/data/``):

- ``assembly-resolution-missing-file.csv`` -- class counts + samples;
- ``assembly-resolution-placements.csv`` -- class counts + hexdump samples;
- ``assembly-resolution-tr1700-before-after.csv`` -- per assembly.

Chunking: ``--offset``/``--limit`` run a window of the dev rows and append to
the first two CSVs (the dispatch policy: <= 40 products per chunk, no corpus
lock).  Every prose number in ``docs/evidence/2026-12-07-assembly-resolution.md``
is a row of these CSVs.

Run::

    ulimit -Sv 4000000
    .venv/bin/python -I scripts/triage/eval_assembly_resolution.py --dev --offset 0 --limit 40
    .venv/bin/python -I scripts/triage/eval_assembly_resolution.py --tr1700
"""

from __future__ import annotations

import argparse
import collections
import csv
import math
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import catpart.fixtures_assembly as fa  # noqa: E402
import eval_assembly_graph as eag  # noqa: E402
import p32_w9_step_oracle_join as p32  # noqa: E402
import step_oracle_fidelity as sof  # noqa: E402
from catpart.assembly import build_assembly_graph, flatten  # noqa: E402
from catpart.assembly.resolve import (  # noqa: E402
    ABSENT,
    AMBIGUOUS,
    EXACT,
    NORMALISED,
    Resolver,
)

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")
DEFAULT_W9 = eag.DEFAULT_W9
DEFAULT_ORACLE = eag.DEFAULT_ORACLE
DEFAULT_JOIN = eag.DEFAULT_JOIN

MAX_CHUNK = 40
HEXDUMP_BYTES = 64
#: Record shapes checked explicitly, so a measured absence is a CSV row (0).
SHAPE_NEGATIVES = (
    "8d81-explicit-rejected-run-length",
    "8d81-explicit-rejected-rotation",
    "8d81-explicit-rejected-translation",
    "8d81-identity-rejected-run-length",
    "8d81-identity-rejected-rotation",
    "8d81-identity-rejected-translation",
    "129b-b51327-zero-quaternion",
    "129b-b50327-zero-quaternion",
    "129b-b51327-bad-separator",
    "129b-b50327-bad-separator",
)

MISSING_CSV = "assembly-resolution-missing-file.csv"
PLACEMENT_CSV = "assembly-resolution-placements.csv"
TR1700_CSV = "assembly-resolution-tr1700-before-after.csv"
BEFORE_SUMMARY = "assembly-graph-summary.csv"

MISSING_HEADER = ["label", "rule", "count", "documents", "sample"]
PLACEMENT_HEADER = [
    "class", "count", "documents", "position_records", "own_children",
    "explicit", "identity", "shared", "records_129b", "pool_position",
    "hexdump", "detail", "sample",
]
TR1700_HEADER = [
    "assembly", "before_leaves", "before_with_pose", "before_paired",
    "before_within_1mm", "before_within_5mm", "after_leaves",
    "after_with_pose", "after_paired", "after_within_1mm",
    "after_within_5mm", "after_no_pose", "after_no_oracle_solid",
    "after_unpaired", "delta_leaves", "delta_1mm", "delta_5mm", "note",
]

_PART_NUMBER = re.compile(r"^no file (?:named|at relative path) '(.*)'$")


# ---------------------------------------------------------------------------
# helpers


def select_dev_products(rows):
    return eag.select_dev_products(rows)


def part_number(detail: str) -> str:
    """The part number a missing-file detail names ('' when not a reference)."""
    match = _PART_NUMBER.match(detail or "")
    return match.group(1) if match else ""


def file_paths(search_root: Path) -> list[str]:
    """Every CATPart/CATProduct under ``search_root``, relative POSIX paths."""
    out: list[str] = []
    for path in sorted(search_root.rglob("*")):
        if path.is_file() and path.suffix.lower() in (".catpart", ".catproduct"):
            out.append(path.relative_to(search_root).as_posix())
    return out


def _hexdump(data: bytes) -> str:
    """Lower-case hex of at most :data:`HEXDUMP_BYTES` bytes."""
    return data[:HEXDUMP_BYTES].hex()


def _sample(values: list[str], limit: int = 3) -> str:
    seen: list[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
        if len(seen) >= limit:
            break
    return "; ".join(seen)


def scan_record_shapes(data: bytes, shapes: collections.Counter,
                       dumps: dict[str, str]) -> None:
    """Tally the placement record shapes of one product document.

    Two record encodings appear in the corpus: the ``_Position`` 8d81
    run-length layer (a 3x3 rotation matrix + translation, values tagged
    ``e8``/``e7``/``e9`` for 0/1/-1 and ``e6`` for a little-endian f64) and the
    129-byte legacy layer (15 f64: translation, quaternion, 8 more).  A shape
    is counted by outcome, so ``rejected-*`` rows are the documented variants
    that do not decode; ``dumps`` keeps the first 64-byte excerpt of each.
    """
    index = 0
    while True:
        pos = data.find(b"\x8d\x81", index)
        if pos < 0:
            break
        index = pos + 2
        pre = data[max(0, pos - 8):pos]
        if pre.endswith(fa.POSITION_IDENTITY_HEADER):
            kind = "identity"
        elif pre.endswith(fa.POSITION_EXPLICIT_HEADER):
            kind = "explicit"
        else:
            shapes["8d81-header-other"] += 1
            dumps.setdefault("8d81-header-other", _hexdump(data[pos:]))
            continue
        shapes[f"8d81-{kind}-marker"] += 1
        dumps.setdefault(f"8d81-{kind}-marker", _hexdump(data[pos:]))
        parsed = fa._parse_run_length_floats(data[pos + 2:], 12)
        if parsed is None:
            shapes[f"8d81-{kind}-rejected-run-length"] += 1
            dumps.setdefault(f"8d81-{kind}-rejected-run-length", _hexdump(data[pos:]))
            continue
        values, _consumed = parsed
        rotation = [values[0:3], values[3:6], values[6:9]]
        if not fa._is_proper_rotation(rotation):
            shapes[f"8d81-{kind}-rejected-rotation"] += 1
            dumps.setdefault(f"8d81-{kind}-rejected-rotation", _hexdump(data[pos:]))
        elif any(abs(value) > 1e7 for value in values[9:12]):
            shapes[f"8d81-{kind}-rejected-translation"] += 1
            dumps.setdefault(f"8d81-{kind}-rejected-translation", _hexdump(data[pos:]))
        else:
            shapes[f"8d81-{kind}-decoded"] += 1
    index = 0
    while index <= len(data) - 129:
        if data[index:index + 2] in (b"\xb5\x13", b"\xb5\x03") and data[index + 2] == 0x27:
            marker = data[index:index + 3].hex()
            shapes[f"129b-{marker}-marker"] += 1
            dumps.setdefault(f"129b-{marker}-marker", _hexdump(data[index:]))
            if data[index + 8] != fa.SEPARATOR_BYTE:
                shapes[f"129b-{marker}-bad-separator"] += 1
                index += 1
                continue
            doubles = struct.unpack_from("<15d", data, index + 9)
            if not all(math.isfinite(value) for value in doubles):
                shapes[f"129b-{marker}-nonfinite"] += 1
            else:
                norm2 = sum(value * value for value in doubles[3:7])
                if abs(norm2 - 1.0) <= 1e-9:
                    shapes[f"129b-{marker}-decoded"] += 1
                elif norm2 < 1e-12:
                    shapes[f"129b-{marker}-zero-quaternion"] += 1
                elif abs(norm2 - 1.0) < 0.01:
                    shapes[f"129b-{marker}-nearunit-quaternion"] += 1
                    dumps.setdefault(
                        f"129b-{marker}-nearunit-quaternion", _hexdump(data[index:])
                    )
                else:
                    shapes[f"129b-{marker}-nonunit-quaternion"] += 1
                    dumps.setdefault(
                        f"129b-{marker}-nonunit-quaternion", _hexdump(data[index:])
                    )
            index += 129
        else:
            index += 1


def _write_csv(path: Path, header: list[str], rows: list[dict], *, append: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append and path.exists() else "w"
    with path.open(mode, newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        if mode == "w":
            writer.writeheader()
        writer.writerows(rows)


def _merge_csv(path: Path, rows: list[dict], key: tuple[str, ...],
               sums: tuple[str, ...], joins: tuple[str, ...]) -> list[dict]:
    """Merge a chunk's class rows into the existing CSV family (append run).

    Count columns add up (chunks cover disjoint products); sample columns keep
    the first three distinct entries.  Returns the merged rows in key order.
    """
    merged: dict[tuple, dict] = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                merged[tuple(row[k] for k in key)] = dict(row)
    for row in rows:
        row_key = tuple(row[k] for k in key)
        old = merged.get(row_key)
        if old is None:
            merged[row_key] = dict(row)
            continue
        for field in sums:
            old[field] = str(int(old.get(field) or 0) + int(row.get(field) or 0))
        for field in joins:
            values = [
                value
                for value in (old.get(field, "").split("; ")
                              + row.get(field, "").split("; "))
                if value
            ]
            old[field] = "; ".join(list(dict.fromkeys(values))[:3])
    return [merged[k] for k in sorted(merged)]


# ---------------------------------------------------------------------------
# dev: missing-file classification + placement attribution


def _position_records(data: bytes) -> list[dict]:
    return fa.parse_position_matrix_records(data)


def _shared_bodies(docs: dict[str, bytes]) -> set[bytes]:
    body_docs: dict[bytes, set[str]] = {}
    for stem, data in docs.items():
        for record in _position_records(data):
            body_docs.setdefault(record["matrix"], set()).add(stem)
    return {body for body, stems in body_docs.items() if len(stems) >= 2}


def _own_rows(stem: str, docs: dict[str, bytes]) -> list[dict]:
    try:
        result = fa.resolve_owned_assembly(stem, docs)
    except Exception:  # noqa: BLE001 - a malformed product has no own rows
        return []
    return [row for row in result["instances"] if row.get("parent_index") is None]


def classify_placement(stem: str, docs: dict[str, bytes],
                       shared: set[bytes]) -> tuple[str, dict]:
    """Document-level cause of its undecodable placements, from the bytes.

    The class is read from the walker's own reason string
    (``classification_detail`` of the undecodable rows), never guessed: the
    name-table branch is attributed with the ownership-aware walk
    (``resolve_owned_assembly``) and the marker branch with the single
    document read (``read_product_structure``).
    """
    data = docs.get(stem)
    if data is None:
        return "not-in-document-set", {}
    pool = fa.scan_structure_pool(data)
    texts = pool[2] if pool is not None else []
    table = fa.read_product_name_table(texts) if pool is not None else None
    records = _position_records(data)
    records_129b = fa.parse_129b_transform_records(data)
    if table is not None:
        rows = _own_rows(stem, docs)
        n_own = len(rows)
        undecodable = [r for r in rows if r.get("placement_status") == "undecodable"]
        detail = next(
            (r.get("classification_detail") or "" for r in undecodable), ""
        )
        if "rotation-witness refusal" in detail:
            klass = "name-table-rotation-witness"
        elif "connector-frame refusal" in detail:
            klass = "name-table-refusal-blocks-binding"
        elif "cannot be attributed" in detail:
            klass = (
                "name-table-count-mismatch"
                if n_own != len(records)
                else "name-table-distinct-bodies"
            )
        else:
            klass = "name-table-unattributed"
    else:
        document = fa.read_product_structure(data)
        undecodable = [
            row for row in document["instances"]
            if row.get("placement_status") == "undecodable"
        ]
        detail = next(
            (row.get("classification_detail") or "" for row in undecodable), ""
        )
        if "identity 8d81 frame" in detail:
            klass = "position-identity-slot"
        elif "position layer exhausted" in detail:
            klass = "position-layer-exhausted"
        elif "position layer count mismatch" in detail:
            klass = "position-count-mismatch"
        elif "constraint mesh override" in detail:
            klass = "legacy-129b-count-mismatch"
        elif "root assembly reference excluded" in detail:
            klass = "position-root-ref-excluded"
        elif "no _Position attribute" in detail:
            klass = "no-position-attribute"
        elif "no _Position transform records" in detail:
            klass = "no-position-records"
        elif not undecodable:
            # The marker instances keep status "placed" but carry no transform:
            # the 8d81 layer exists yet `_bind_framed_instances` never binds it
            # without a 129-byte layer to gate the ordinal law.
            klass = "position-unbound-8d81"
            detail = (
                "_Position records present but unbound: no 129-byte layer "
                "gated the 8d81 ordinal binding"
            )
        else:
            klass = "position-unattributed"
    return klass, {
        "position_records": len(records),
        "own_children": n_own if table is not None else len(
            fa.read_product_structure(data)["instances"]
        ),
        "explicit": sum(1 for r in records if r["kind"] == "explicit"),
        "identity": sum(1 for r in records if r["kind"] == "identity"),
        "shared": sum(1 for r in records if r["matrix"] in shared),
        "records_129b": len(records_129b),
        "pool_position": int("_Position" in texts),
        "name_table": int(table is not None),
        "hexdump": (
            _hexdump(data[records[0]["offset"]:])
            if records
            else _hexdump(data[records_129b[0]["offset"]:])
            if records_129b
            else ""
        ),
        "detail": (detail or "")[:200],
    }


def _variant_flips(stem: str, docs: dict[str, bytes],
                   shared: set[bytes]) -> tuple[int, int]:
    """Placements two pre-registered variants would decode, without changing code.

    - ``ungated-8d81``: ordinal binding of the ``_Position`` 8d81 layer when no
      129-byte layer exists to gate it (marker-enumerated documents);
    - ``name-table-usable``: the name-table placed law applied after removing
      the known non-placement frames (shared connector bodies + identity
      frames) from the record count.

    Returns ``(ungated_8d81, name_table_usable)`` decoded-instance counts.
    """
    data = docs.get(stem)
    if data is None:
        return 0, 0
    pool = fa.scan_structure_pool(data)
    texts = pool[2] if pool is not None else []
    table = fa.read_product_name_table(texts) if pool is not None else None
    records = _position_records(data)
    if table is not None:
        own = _own_rows(stem, docs)
        refused = [r for r in records if r["kind"] == "explicit" and r["matrix"] in shared]
        clause3 = [r for r in records if r["kind"] == "identity"]
        usable = [r for r in records if r not in refused and r not in clause3]
        if own and len(usable) == len(own) and len({r["matrix"] for r in usable}) == 1:
            return 0, len(own)
        return 0, 0
    if fa.parse_129b_transform_records(data) or not records:
        return 0, 0
    document = fa.read_product_structure(data)
    instances = [dict(row) for row in document["instances"]]
    if fa._bind_position_layer(instances, records) is None:
        return 0, 0
    return sum(1 for row in instances if row.get("transform") is not None), 0


def run_experiments(args) -> int:
    """Measure the two candidate placement variants on dev and TR-1700.

    Neither variant is implemented: the oracle gate (>= 30 leaves across
    >= 3 assemblies) decides, and the TR-1700 column is what the gate reads.
    """
    dev_ungated = dev_name_table = 0
    rows = select_dev_products(list(csv.DictReader(MANIFEST.open(newline=""))))
    for row in rows:
        path = args.corpus_root / row["local_path"]
        graph = build_assembly_graph(path, resolve_parts=False, resolution="exact")
        docs = _graph_document_set(path.parent)
        shared = _shared_bodies(docs)
        cache: dict[str, tuple[int, int]] = {}
        for edge in graph.edges:
            if edge["transform"] is not None:
                continue
            stem = Path(edge["parent"].split(":", 1)[1]).stem
            if stem in cache:
                continue  # one placement verdict per document
            cache[stem] = _variant_flips(stem, docs, shared)
            ungated, usable = cache[stem]
            dev_ungated += ungated
            dev_name_table += usable
    tr_ungated = tr_name_table = 0
    by_stem = {p.stem: p for p in sorted(args.w9_dir.rglob("*.CATProduct"))}
    for step in sorted(p32.JOIN_ROOTS):
        path = by_stem.get(p32.JOIN_ROOTS[step])
        if path is None:
            continue
        graph = build_assembly_graph(path, resolve_parts=False)
        docs = _graph_document_set(path.parent)
        shared = _shared_bodies(docs)
        cache = {}
        for edge in graph.edges:
            if edge["transform"] is not None:
                continue
            stem = Path(edge["parent"].split(":", 1)[1]).stem
            if stem in cache:
                continue  # one placement verdict per document
            cache[stem] = _variant_flips(stem, docs, shared)
            ungated, usable = cache[stem]
            tr_ungated += ungated
            tr_name_table += usable
    experiment_rows = [
        {
            "class": "experiment:ungated-8d81-ordinal-dev-instances",
            "count": dev_ungated, "documents": "",
            "position_records": "", "own_children": "", "explicit": "",
            "identity": "", "shared": "", "records_129b": "",
            "pool_position": "", "hexdump": "",
            "detail": "ordinal binding of the unbound 8d81 layer: NOT implemented "
                      "(the TR-1700 oracle cannot validate it)",
            "sample": "",
        },
        {
            "class": "experiment:name-table-usable-dev-instances",
            "count": dev_name_table, "documents": "",
            "position_records": "", "own_children": "", "explicit": "",
            "identity": "", "shared": "", "records_129b": "",
            "pool_position": "", "hexdump": "",
            "detail": "name-table placed law on the usable (non-connector) frames: "
                      "NOT implemented (the TR-1700 oracle cannot validate it)",
            "sample": "",
        },
        {
            "class": "experiment:ungated-8d81-ordinal-tr1700-edges",
            "count": tr_ungated, "documents": "",
            "position_records": "", "own_children": "", "explicit": "",
            "identity": "", "shared": "", "records_129b": "",
            "pool_position": "", "hexdump": "",
            "detail": "same variant on the nine TR-1700 assemblies (the gate "
                      "needs >= 30 leaves across >= 3 assemblies)",
            "sample": "",
        },
        {
            "class": "experiment:name-table-usable-tr1700-instances",
            "count": tr_name_table, "documents": "",
            "position_records": "", "own_children": "", "explicit": "",
            "identity": "", "shared": "", "records_129b": "",
            "pool_position": "", "hexdump": "",
            "detail": "same variant on the nine TR-1700 assemblies",
            "sample": "",
        },
    ]
    path = DATA_DIR / PLACEMENT_CSV
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            kept = [
                row for row in csv.DictReader(fh)
                if not row["class"].startswith("experiment:")
            ]
        _write_csv(path, PLACEMENT_HEADER, kept, append=False)
    merged = _merge_csv(
        path, experiment_rows, ("class",),
        ("count",), (),
    )
    _write_csv(path, PLACEMENT_HEADER, merged, append=False)
    print(
        f"experiments: ungated-8d81 dev {dev_ungated} / tr1700 {tr_ungated}; "
        f"name-table-usable dev {dev_name_table} / tr1700 {tr_name_table}"
    )
    return 0


def _graph_document_set(root_dir: Path) -> dict[str, bytes]:
    """The CATProduct bytes keyed by stem, exactly as the graph walk indexes."""
    by_stem: dict[str, list[Path]] = collections.defaultdict(list)
    for path in sorted(root_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in (".catproduct", ".catpart"):
            by_stem[path.stem].append(path)
    docs: dict[str, bytes] = {}
    for _stem, candidates in sorted(by_stem.items()):
        if len(candidates) != 1 or candidates[0].suffix.lower() != ".catproduct":
            continue
        try:
            docs[candidates[0].stem] = candidates[0].read_bytes()
        except OSError:
            continue
    return docs


def run_dev(args) -> int:
    rows = select_dev_products(list(csv.DictReader(MANIFEST.open(newline=""))))
    window = rows[args.offset: args.offset + args.limit]
    if not window:
        print(f"dev: no rows in window offset {args.offset} limit {args.limit}")
        return 1
    missing: collections.Counter = collections.Counter()
    missing_docs: collections.Counter = collections.Counter()
    missing_samples: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    placement: collections.Counter = collections.Counter()
    placement_docs: collections.Counter = collections.Counter()
    placement_info: dict[str, dict] = {}
    placement_samples: dict[str, list[str]] = collections.defaultdict(list)
    after: collections.Counter = collections.Counter()
    shapes: collections.Counter = collections.Counter()
    shape_dumps: dict[str, str] = {}
    for index, row in enumerate(window):
        path = args.corpus_root / row["local_path"]
        scan_record_shapes(path.read_bytes(), shapes, shape_dumps)
        before = build_assembly_graph(path, resolve_parts=False, resolution="exact")
        after_graph = build_assembly_graph(path, resolve_parts=False)
        after.update(
            collections.Counter(record["kind"] for record in after_graph.unresolved)
        )
        resolver = Resolver(file_paths(path.parent))
        for record in before.unresolved:
            if record["kind"] != "missing-file":
                continue
            reference = part_number(record["detail"]) or record["reference"]
            resolution = resolver.resolve(reference)
            label = resolution.status if resolution.status != EXACT else "exact"
            rule = resolution.rule or "none"
            if resolution.candidate is not None:
                kind = (
                    "CATProduct"
                    if resolution.candidate.lower().endswith(".catproduct")
                    else "CATPart"
                )
                rule = f"{rule}/{kind}"
                example = f"{row['path']}::{reference} -> {resolution.candidate}"
            elif label == ABSENT and "/" in reference:
                rule = "path"
                example = f"{row['path']}::{reference}"
            else:
                example = f"{row['path']}::{reference}"
            missing[(label, rule)] += 1
            missing_docs[(label, rule, row["path"])] += 1
            missing_samples[(label, rule)].append(example)
        # placement attribution of this product's undecodable records
        docs = _graph_document_set(path.parent)
        shared = _shared_bodies(docs)
        undecodable = collections.Counter()
        for edge in before.edges:
            if edge["transform"] is None:
                undecodable[edge["parent"]] += 1
        cache: dict[str, tuple[str, dict]] = {}
        for parent, count in undecodable.items():
            rel = parent.split(":", 1)[1]
            stem = Path(rel).stem
            if stem not in cache:
                cache[stem] = classify_placement(stem, docs, shared)
            klass, info = cache[stem]
            placement[klass] += count
            placement_docs[klass] += 1
            aggregate = placement_info.setdefault(klass, collections.Counter())
            for field in (
                "position_records", "own_children", "explicit", "identity",
                "shared", "records_129b", "pool_position", "name_table",
            ):
                aggregate[field] += info.get(field, 0)
            if not aggregate.get("hexdump") and info.get("hexdump"):
                aggregate["hexdump"] = info["hexdump"]
            if not aggregate.get("detail") and info.get("detail"):
                aggregate["detail"] = info["detail"]
            placement_samples[klass].append(f"{row['path']}::{rel}")
        if (index + 1) % 10 == 0:
            print(f"  [{index + 1}/{len(window)}] {row['sha256'][:16]}", flush=True)
    for name in SHAPE_NEGATIVES:
        shapes.setdefault(name, 0)
    missing_rows = [
        {
            "label": label,
            "rule": rule,
            "count": count,            "documents": sum(
                1 for (l, r, _path) in missing_docs if (l, r) == (label, rule)
            ),
            "sample": _sample(missing_samples[(label, rule)]),
        }
        for (label, rule), count in sorted(missing.items())
    ]
    for kind, count in sorted(after.items()):
        # Post-change graph totals: how many unresolved records of each kind
        # the 370 products produce after the ladder resolves more references
        # (newly reached child products bring their own references).
        missing_rows.append({
            "label": "after-graph",
            "rule": kind,
            "count": count,
            "documents": "",
            "sample": "",
        })
    placement_rows = []
    for klass, count in sorted(placement.items()):
        info = placement_info.get(klass, {})
        placement_rows.append({
            "class": klass,
            "count": count,
            "documents": placement_docs[klass],
            "position_records": info.get("position_records", 0),
            "own_children": info.get("own_children", 0),
            "explicit": info.get("explicit", 0),
            "identity": info.get("identity", 0),
            "shared": info.get("shared", 0),
            "records_129b": info.get("records_129b", 0),
            "pool_position": info.get("pool_position", 0),
            "hexdump": info.get("hexdump", ""),
            "detail": info.get("detail", ""),
            "sample": _sample(placement_samples[klass]),
        })
    for name, count in sorted(shapes.items()):
        placement_rows.append({
            "class": f"record-shape:{name}",
            "count": count,            "documents": "",
            "position_records": "",
            "own_children": "",
            "explicit": "",
            "identity": "",
            "shared": "",
            "records_129b": "",
            "pool_position": "",
            "hexdump": shape_dumps.get(name, ""),
            "detail": "record shape census over the dev product documents",
            "sample": "",
        })
    missing_rows = _merge_csv(
        DATA_DIR / MISSING_CSV, missing_rows, ("label", "rule"),
        ("count", "documents"), ("sample",),
    )
    placement_rows = _merge_csv(
        DATA_DIR / PLACEMENT_CSV, placement_rows, ("class",),
        ("count", "documents"), ("sample",),
    )
    _write_csv(DATA_DIR / MISSING_CSV, MISSING_HEADER, missing_rows, append=False)
    _write_csv(DATA_DIR / PLACEMENT_CSV, PLACEMENT_HEADER, placement_rows,
               append=False)
    total_missing = sum(missing.values())
    resolved = sum(c for (label, _), c in missing.items() if label == NORMALISED)
    ambiguous = sum(c for (label, _), c in missing.items() if label == AMBIGUOUS)
    absent = sum(c for (label, _), c in missing.items() if label == ABSENT)
    exact = sum(c for (label, _), c in missing.items() if label == EXACT)
    print(
        f"dev: missing-file {total_missing} -> exact {exact}, normalised {resolved}, "
        f"ambiguous {ambiguous}, absent {absent}; "
        f"after unresolved {dict(sorted(after.items()))}"
    )
    print(
        "dev: placement classes "
        + "; ".join(f"{k}:{v}" for k, v in sorted(placement.items()))
    )
    return 0


# ---------------------------------------------------------------------------
# TR-1700 before/after


def _before_rows() -> dict[str, dict]:
    path = DATA_DIR / BEFORE_SUMMARY
    return {row["assembly"]: row for row in csv.DictReader(path.open(newline=""))}


def run_tr1700(args) -> int:
    solids_all = sof.load_oracle_jsonl(args.oracle)
    join_rows = list(csv.DictReader(args.join.open(newline="")))
    before = _before_rows()
    snapshots = sorted(args.w9_dir.rglob("*.CATProduct"))
    by_stem = {path.stem: path for path in snapshots}
    steps = [args.assembly] if args.assembly else sorted(p32.JOIN_ROOTS)
    out_rows: list[dict] = []
    for step in steps:
        if step not in p32.JOIN_ROOTS:
            raise SystemExit(f"unknown TR-1700 assembly {step!r}")
        root = p32.JOIN_ROOTS[step]
        note = ""
        after = {
            "after_leaves": 0, "after_with_pose": 0, "after_paired": 0,
            "after_within_1mm": 0, "after_within_5mm": 0, "after_no_pose": 0,
            "after_no_oracle_solid": 0, "after_unpaired": 0,
        }
        if root not in by_stem:
            note = f"root product {root!r} not found"
        else:
            try:
                with eag.deadline(args.timeout):
                    graph = build_assembly_graph(by_stem[root])
                    leaves = flatten(graph)
            except eag._Timeout:
                note = f"timeout after {args.timeout:g} s"
                leaves = None
            except Exception as exc:  # noqa: BLE001 - one bad assembly is a row
                note = f"{type(exc).__name__}: {exc}"[:200]
                leaves = None
            if leaves is not None:
                step_solids = [s for s in solids_all if s.step_file == step]
                scale, _frame = eag.assembly_frame(step, step_solids)
                groups = eag.oracle_groups(solids_all, step)
                stems = eag.join_stems(join_rows, step)
                records = eag.pair_leaves(leaves, groups, stems, scale)
                statuses = collections.Counter(record["status"] for record in records)
                after.update({
                    "after_leaves": len(leaves),
                    "after_with_pose": sum(
                        1 for leaf in leaves if leaf["world_transform"] is not None
                    ),
                    "after_paired": statuses.get("paired", 0),
                    "after_within_1mm": sum(
                        1 for record in records
                        if record["distance"] is not None and record["distance"] <= 1.0
                    ),
                    "after_within_5mm": sum(
                        1 for record in records
                        if record["distance"] is not None and record["distance"] <= 5.0
                    ),
                    "after_no_pose": statuses.get("no-pose", 0),
                    "after_no_oracle_solid": statuses.get("no-oracle-solid", 0),
                    "after_unpaired": statuses.get("unpaired", 0),
                })
        old = before.get(step, {})
        row = {
            "assembly": step,
            "before_leaves": int(old.get("graph_leaves") or 0),
            "before_with_pose": int(old.get("leaves_with_pose") or 0),
            "before_paired": int(old.get("paired") or 0),
            "before_within_1mm": int(old.get("within_1mm") or 0),
            "before_within_5mm": int(old.get("within_5mm") or 0),
            **after,
            "delta_leaves": after["after_leaves"] - int(old.get("graph_leaves") or 0),
            "delta_1mm": after["after_within_1mm"] - int(old.get("within_1mm") or 0),
            "delta_5mm": after["after_within_5mm"] - int(old.get("within_5mm") or 0),
            "note": note,
        }
        out_rows.append(row)
        print(
            f"  {step}: leaves {row['before_leaves']} -> {after['after_leaves']}, "
            f"1 mm {row['before_within_1mm']} -> {after['after_within_1mm']}, "
            f"5 mm {row['before_within_5mm']} -> {after['after_within_5mm']}",
            flush=True,
        )
    if args.append and (DATA_DIR / TR1700_CSV).exists():
        # Re-measure of a subset: replace the rows of the assemblies just run.
        rerun = {row["assembly"] for row in out_rows}
        with (DATA_DIR / TR1700_CSV).open(newline="", encoding="utf-8") as fh:
            kept = [
                row for row in csv.DictReader(fh)
                if row["assembly"] not in rerun
            ]
        out_rows = kept + out_rows
        out_rows.sort(key=lambda row: row["assembly"])
    _write_csv(DATA_DIR / TR1700_CSV, TR1700_HEADER, out_rows, append=False)
    total_before = sum(int(row["before_within_1mm"]) for row in out_rows)
    total_after = sum(int(row["after_within_1mm"]) for row in out_rows)
    print(f"tr1700: within 1 mm {total_before} -> {total_after}")
    return 0


# ---------------------------------------------------------------------------
# CLI


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Classify assembly missing-file and undecodable-placement records, "
            "and re-measure the nine TR-1700 assemblies before/after."
        )
    )
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--tr1700", action="store_true")
    parser.add_argument("--experiments", action="store_true",
                        help="measure the candidate placement variants (not implemented)")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=MAX_CHUNK)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--w9-dir", type=Path, default=DEFAULT_W9)
    parser.add_argument("--oracle", type=Path, default=DEFAULT_ORACLE)
    parser.add_argument("--join", type=Path, default=DEFAULT_JOIN)
    parser.add_argument("--assembly", default="")
    parser.add_argument("--append", action="store_true")
    args = parser.parse_args(argv)
    if args.limit > MAX_CHUNK:
        parser.error(f"--limit {args.limit} exceeds the {MAX_CHUNK}-product chunk policy")
    if not args.dev and not args.tr1700 and not args.experiments:
        args.dev = args.tr1700 = True
    status = 0
    if args.experiments:
        status |= run_experiments(args)
    if args.dev:
        status |= run_dev(args)
    if args.tr1700:
        status |= run_tr1700(args)
    return status


if __name__ == "__main__":
    sys.exit(main())
