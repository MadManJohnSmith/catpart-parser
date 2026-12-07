#!/usr/bin/env python3
"""Name-run value grammar diagnosis (dyn-44).

The dyn-43 parameter-gap census (``docs/evidence/2026-12-07-parameter-gap.md``)
found 671 dev parts whose parameter names sit inside serialized **name runs**
(the modern writer) with no inline ``fe``-marked value record.  This probe
asks the next question:

    is there a byte grammar beside those names that binds a numeric value
    to a parameter name, and does it survive an independent oracle?

Every dev part is read once, in manifest order, under the factory limits
(``ulimit -Sv 4000000``, one file at a time, 120 s wall cap per part, no
lock).  For each part it measures:

- the length-prefixed **string tables**: a table is a maximal chain of
  ``<u8 L> <L-1 bytes>`` entries (``0x00`` escapes to ``<u32 L>``), anchored
  at a ``CATCatalogManager`` entry; the longest table is the part's main
  name pool.  This is the dyn-20 "framed-name dictionary" the ``32 <u32>``
  token references;
- the baseline decoder (``catpart.parametric.scan_spec_tree`` unchanged):
  parameter value sites and non-camera value sites;
- the exact candidate value records around a name reference or a name id,
  each with its independent oracle verdict:

  ``ref-87-e6``            ``32 <u32 idx> 87 e6 <f64>``
  ``ref-d4-e8c00737-e6``   ``32 <u32 idx> d4 <u8> e8 c0 07 37 e6 <f64>``
  ``ref-ea-u32-80``        ``32 <u32 idx> ea <u32> 80 <u16> <u16>`` (a link)
  ``ref-any-e6-window``    ``32 <u32 idx>`` then ``e6 <f64>`` within 24 B,
                           no intervening in-range ``32`` reference
  ``fe-id-e8c00737-e6``    ``fe <u8 id> <u8> e8 <u16> 37 e6 <f64>`` with
                           ``name = main_table[id - 0x35]`` (base anchored by
                           the camera block, see the note)
  ``fe-id-...-base34/36``  the same with a shifted base (control)
  ``width-sweep``          after the last vocabulary name of a run, decode
                           u8/u16/u32/f32/f64 little- and big-endian at
                           offsets 0..8 and test the same oracle

The oracle is the dyn-21 bbox relation for the name family (radius <=
narrowest half extent, diameter/length/thickness <= largest extent, angle
in (0, 360]) -- a necessary condition, never a sufficiency claim.  The
control is a deterministic name shuffle (splitmix64 of the site offset):
the same value tested against a pseudo-random table name.

Outputs (``docs/evidence/data`` by default):
``name-run-values-per-part.csv``, ``name-run-values-candidates.csv`` and
``name-run-values-before-after.csv``.  The checker
``scripts/triage/check_name_run_values_csvs.py`` is the gate and the note
``docs/evidence/2026-12-07-name-run-values.md`` cites only rows of these
files.

Run::

    ulimit -Sv 4000000
    .venv/bin/python -I scripts/triage/diag_name_run_values.py --limit 40
    .venv/bin/python -I scripts/triage/diag_name_run_values.py --resume
    .venv/bin/python -I scripts/triage/diag_name_run_values.py --detail
"""

from __future__ import annotations

import argparse
import collections
import csv
import math
import os
import re
import signal
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")
VOCAB_CSV = os.path.join(DATA_DIR, "spec-tree-parameter-vocabulary.csv")
ORACLE_FILES_CSV = os.path.join(DATA_DIR, "spec-tree-oracle-files.csv")
ORACLE_NAMES_CSV = os.path.join(DATA_DIR, "spec-tree-oracle-names.csv")
PER_PART_NAME = "name-run-values-per-part.csv"
CANDIDATES_NAME = "name-run-values-candidates.csv"
BEFORE_AFTER_NAME = "name-run-values-before-after.csv"

DEFAULT_CORPUS = os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus")

#: Wall-clock cap per part (the corpus-run convention).
PART_TIME_CAP = 120.0
#: A table must have at least this many entries to be a name pool.
MIN_TABLE = 20
#: The attribute-id base of the ``fe <u8 id>`` family: id 0x3d is
#: ``viewAngle`` at table position 8 in every probe part's camera pool
#: (0x3d - 8 = 0x35).  The shifted bases are the controls.
ID_BASE = 0x35
CONTROL_BASES = (0x34, 0x36)
#: The camera semantic control: the camera pool lists type, viewAngle,
#: focus, zoom back to back and the value records carry the consecutive ids
#: 0x3d, 0x3e, 0x3f.  The ranges are the dyn-14 vocabulary's measured ones.
CAMERA_IDS = {0x3D: "viewAngle", 0x3E: "focus", 0x3F: "zoom"}
#: Window of the loose reference-value family, and the value envelope.
REF_WINDOW = 24
VALUE_FLOOR = 1e-9
VALUE_CEIL = 1e7
#: The five probe parts (the smallest ``names-no-inline-record`` dev parts
#: with the richest vocabulary from the dyn-43 per-part CSV).
PROBE_SHAS = (
    "dcf614b9433472e4",
    "e0e519a79021ed43",
    "b739dc0097872c32",
    "81cbaef95eb85c2f",
    "b5924a125fc8a5d3",
)

_ANCHOR = b"\x12CATCatalogManager"
_REF32 = re.compile(rb"\x32(....)", re.DOTALL)
_REF_87_E6 = re.compile(rb"\x32(....)\x87\xe6(........)", re.DOTALL)
_REF_D4_E6 = re.compile(rb"\x32(....)\xd4.\xe8\xc0\x07\x37\xe6(........)", re.DOTALL)
_REF_EA_80 = re.compile(rb"\x32(....)\xea(....)\x80(..)(..)", re.DOTALL)
_FE_ID_E6 = re.compile(rb"\xfe(.)(.)\xe8(..)7\xe6(........)", re.DOTALL)
_E6_F64 = re.compile(rb"\xe6(........)", re.DOTALL)

HYPOTHESES = (
    "ref-87-e6",
    "ref-d4-e8c00737-e6",
    "ref-ea-u32-80",
    "ref-any-e6-window",
    "fe-id-e8c00737-e6",
)
CONTROL_HYPOTHESES = ("fe-id-e8c00737-e6-base34", "fe-id-e8c00737-e6-base36")
WIDTHS = ("u8", "u16le", "u32le", "f32le", "f32be", "f64le", "f64be")
WIDTH_OFFSETS = tuple(range(0, 9))

PER_PART_COLUMNS = [
    "sha16",
    "path",
    "repo",
    "size",
    "detected_version",
    "tables",
    "table_entries",
    "framed_names",
    "vocab_run_hits",
    "baseline_param_sites",
    "baseline_non_camera_sites",
    "baseline_has_params",
    "ref_87_e6_sites",
    "ref_87_e6_named",
    "ref_87_e6_dimensional",
    "ref_87_e6_hits",
    "ref_87_e6_violates",
    "ref_d4_sites",
    "ref_d4_named",
    "ref_d4_dimensional",
    "ref_d4_hits",
    "ref_d4_violates",
    "ref_ea_sites",
    "ref_any_e6_window_tested",
    "ref_any_e6_window_hits",
    "fe_b35_sites",
    "fe_b35_named",
    "fe_b35_dimensional",
    "fe_b35_hits",
    "fe_b35_violates",
    "fe_b34_dimensional",
    "fe_b34_hits",
    "fe_b36_dimensional",
    "fe_b36_hits",
    "camera_sites",
    "camera_hits",
    "control_tested",
    "control_dimensional",
    "control_hits",
    "width_sweep_sites",
    "width_sweep_dimensional",
    "width_sweep_hits",
    "runtime_s",
]
CANDIDATE_COLUMNS = [
    "hypothesis",
    "width",
    "offset",
    "name_rule",
    "sites",
    "named",
    "dimensional",
    "hits",
    "violates",
    "no_bbox",
    "camera_sites",
    "camera_hits",
    "control_tested",
    "control_dimensional",
    "control_hits",
]
BEFORE_AFTER_COLUMNS = [
    "sha16",
    "before_param_sites",
    "before_non_camera_sites",
    "before_has_params",
    "fe_b35_sites",
    "fe_b35_hits",
    "ref_87_e6_sites",
    "ref_87_e6_hits",
    "ref_d4_sites",
    "ref_d4_hits",
    "candidate_hits",
    "after_param_sites",
    "after_has_params",
    "adopted",
]


# --------------------------------------------------------------------------
# inputs


def load_manifest(corpus_root):
    """Dev-split part rows only, sorted by manifest path.

    The held-out split is filtered out before any path is built, so no
    held-out file can be opened by this script.
    """
    rows = []
    with open(MANIFEST, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev" or row["kind"] != "part":
                continue
            rows.append(
                {
                    "sha16": row["sha256"][:16],
                    "repo": row["repo"],
                    "path": row["path"],
                    "size": int(row["size_bytes"]),
                    "manifest_version": row["detected_version"],
                    "local": os.path.join(corpus_root, row["local_path"]),
                }
            )
    rows.sort(key=lambda row: row["path"])
    return rows


def load_vocabulary():
    """The dyn-14 parameter-name vocabulary (the measured names)."""
    names = set()
    if not os.path.exists(VOCAB_CSV):
        return names
    with open(VOCAB_CSV, newline="") as fh:
        for row in csv.DictReader(fh):
            names.add(row["name"])
    return names


def load_camera_ranges():
    """name -> (min, max) of the measured values (the camera semantic control)."""
    ranges = {}
    if not os.path.exists(VOCAB_CSV):
        return ranges
    with open(VOCAB_CSV, newline="") as fh:
        for row in csv.DictReader(fh):
            if (
                row["name"] in CAMERA_IDS.values()
                and row["value_min"]
                and row["value_max"]
            ):
                ranges[row["name"]] = (float(row["value_min"]), float(row["value_max"]))
    return ranges


def load_bboxes():
    """sha16 -> the dyn-21 bbox row (only exporting parts carry extents)."""
    boxes = {}
    if not os.path.exists(ORACLE_FILES_CSV):
        return boxes
    with open(ORACLE_FILES_CSV, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["export_status"] == "ok":
                boxes[row["sha16"]] = {
                    "max_extent": float(row["max_extent"]),
                    "min_half_extent": float(row["min_half_extent"]),
                }
    return boxes


def load_name_families():
    """name -> dyn-21 family (radius, diameter, length, angle, ...)."""
    families = {}
    if not os.path.exists(ORACLE_NAMES_CSV):
        return families
    with open(ORACLE_NAMES_CSV, newline="") as fh:
        for row in csv.DictReader(fh):
            families[row["name"]] = row["family"]
    return families


# --------------------------------------------------------------------------
# the string tables


def walk_table(data, start):
    """Walk the length-prefixed string table starting at ``start``.

    Entry = ``<u8 L> <L-1 bytes>``; ``L == 0`` escapes to
    ``<u32 L> <L bytes>``.  Stops at the first entry that is not printable
    text or at a bound violation.  Returns ``(entries, end_offset)``.
    """
    index = start
    entries = []
    while index < len(data):
        length = data[index]
        header = 1
        if length == 0:
            if index + 5 > len(data):
                break
            length = int.from_bytes(data[index + 1 : index + 5], "little")
            header = 5
        if length == 0 or length > 4096:
            break
        payload = data[
            index + header : index + header + (length - 1 if header == 1 else length)
        ]
        if any(byte < 9 or (13 < byte < 32) or byte > 126 for byte in payload):
            break
        entries.append(payload)
        index += length if header == 1 else 5 + length
    return entries, index


def find_tables(data, minimum=MIN_TABLE):
    """Every CATCatalogManager-anchored string table with >= ``minimum`` entries.

    Returns ``[(entries, start, end)]`` in byte order.  The anchor is an
    entry start (its length byte is the ``0x12`` before the text), so the
    walk has a defined index origin.
    """
    tables = []
    index = 0
    while True:
        hit = data.find(_ANCHOR, index)
        if hit < 0:
            break
        index = hit + 1
        entries, end = walk_table(data, hit)
        if len(entries) >= minimum:
            tables.append((entries, hit, end))
    return tables


def main_table(data):
    """The longest anchored table of a part (the main name pool) or None."""
    tables = find_tables(data)
    if not tables:
        return None
    return max(tables, key=lambda item: len(item[0]))


# --------------------------------------------------------------------------
# oracle and controls


def name_family(name, dyn21):
    """The dimensional family of ``name``: dyn-21's, else a measured suffix."""
    if name in dyn21:
        return dyn21[name]
    low = name.lower()
    for suffix, family in (
        ("radius", "radius"),
        ("diameter", "diameter"),
        ("length", "length"),
        ("thickness", "thickness"),
        ("width", "extent"),
        ("height", "extent"),
        ("angle", "angle"),
    ):
        if suffix in low:
            return family
    return "other"


def oracle(bbox, family, value):
    """``True``/``False`` for an oracle verdict, ``None`` when no relation applies.

    The bbox relations are dyn-21's: a material radius fits the narrowest
    half extent, a diameter/length/thickness fits the largest extent, an
    angle only admits the degree range.  ``None`` also covers a part with no
    exported mesh (no bbox to test against).
    """
    if family == "other":
        return None
    if not math.isfinite(value) or value <= 0:
        return False
    if family == "angle":
        return 0 < value <= 360
    if bbox is None:
        return None
    if family == "radius":
        return value <= bbox["min_half_extent"] * 1.000001
    if family == "diameter":
        return value <= bbox["max_extent"] * 1.000001
    if family in ("length", "extent", "thickness"):
        return value <= bbox["max_extent"] * 1.000001
    return None


def splitmix64(value):
    """A deterministic 64-bit mix (the name-shuffle control)."""
    value = (value + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
    value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return value ^ (value >> 31)


def f64(raw):
    return struct.unpack("<d", raw)[0]


def f32(raw):
    return struct.unpack("<f", raw[:4])[0]


# --------------------------------------------------------------------------
# one part


def _alarm(_signum, _frame):
    raise TimeoutError


def scan_part(row, data, bbox, dyn21, vocab, camera_ranges):
    """All measurements of one part (the per-part CSV row)."""
    result = collections.Counter()
    tables = find_tables(data)
    table = max(tables, key=lambda item: len(item[0])) if tables else ([], 0, 0)
    names = [entry.decode("latin-1") for entry in table[0]]
    count = len(names)

    # baseline: the committed decoder, unchanged.
    from catpart.parametric.spec_tree import framed_names, scan_spec_tree

    tree = scan_spec_tree(data)
    camera = {"viewAngle", "focus", "zoom"}
    result["baseline_param_sites"] = len(tree.parameters())
    result["baseline_non_camera_sites"] = sum(
        1 for item in tree.parameters() if item.name not in camera
    )
    result["baseline_has_params"] = 1 if result["baseline_param_sites"] else 0
    result["tables"] = len(tables)
    result["table_entries"] = count
    result["framed_names"] = sum(1 for _ in framed_names(data))

    # name runs: maximal back-to-back framed names (the dyn-43 definition).
    framed = list(framed_names(data))
    run_last = []
    index = 0
    while index < len(framed):
        start = index
        while index + 1 < len(framed):
            offset, _length, run = framed[index]
            if framed[index + 1][0] != offset + len(run) + 1:
                break
            index += 1
        group = framed[start : index + 1]
        if len(group) >= 2:
            for offset, _length, run in group:
                if run.decode("ascii", "replace") in vocab:
                    result["vocab_run_hits"] += 1
            if group[-1][2].decode("ascii", "replace") in vocab:
                run_last.append(
                    (group[0][0], group[-1][0] + len(group[-1][2]), group[-1][2])
                )
        index += 1

    def verdict(name, value):
        family = name_family(name, dyn21)
        outcome = oracle(bbox, family, value)
        if outcome is None:
            return "unverified", family
        return ("hit" if outcome else "violate"), family

    def control(name, value, offset):
        if not count:
            return None, "other"
        other = names[splitmix64(offset) % count]
        return verdict(other, value)[0], name_family(other, dyn21)

    # reference-anchored families.
    ref_offsets = set()
    for match in _REF32.finditer(data):
        index_value = int.from_bytes(match.group(1), "little")
        if index_value < count:
            ref_offsets.add(match.start())
    for match in _REF_87_E6.finditer(data):
        index_value = int.from_bytes(match.group(1), "little")
        if index_value >= count:
            continue
        name = names[index_value]
        value = f64(match.group(2))
        result["ref_87_e6_sites"] += 1
        result["ref_87_e6_named"] += 1
        outcome, _family = verdict(name, value)
        if outcome != "unverified":
            result["ref_87_e6_dimensional"] += 1
            result["ref_87_e6_" + ("hits" if outcome == "hit" else "violates")] += 1
    for match in _REF_D4_E6.finditer(data):
        index_value = int.from_bytes(match.group(1), "little")
        if index_value >= count:
            continue
        name = names[index_value]
        value = f64(match.group(2))
        result["ref_d4_sites"] += 1
        result["ref_d4_named"] += 1
        outcome, _family = verdict(name, value)
        if outcome != "unverified":
            result["ref_d4_dimensional"] += 1
            result["ref_d4_" + ("hits" if outcome == "hit" else "violates")] += 1
    for match in _REF_EA_80.finditer(data):
        index_value = int.from_bytes(match.group(1), "little")
        if index_value < count:
            result["ref_ea_sites"] += 1
    # loose window: ref then e6 f64, no intervening in-range ref.
    for match in _REF32.finditer(data):
        index_value = int.from_bytes(match.group(1), "little")
        if index_value >= count:
            continue
        start = match.start() + 5
        segment = data[start : start + REF_WINDOW]
        tag = segment.find(b"\xe6")
        if tag < 0 or tag + 9 > len(segment):
            continue
        if any((start + delta) in ref_offsets for delta in range(tag)):
            continue
        name = names[index_value]
        value = f64(segment[tag + 1 : tag + 9])
        outcome, _family = verdict(name, value)
        if outcome != "unverified":
            result["ref_any_e6_window_tested"] += 1
            if outcome == "hit":
                result["ref_any_e6_window_hits"] += 1

    # id-anchored family (and the base-shift controls).
    for match in _FE_ID_E6.finditer(data):
        id_byte = match.group(1)[0]
        value = f64(match.group(4))
        offset = match.start()
        camera_name = CAMERA_IDS.get(id_byte)
        if camera_name is not None:
            result["camera_sites"] += 1
            low, high = camera_ranges.get(camera_name, (0.0, 0.0))
            if low <= value <= high:
                result["camera_hits"] += 1
        for base, key in ((ID_BASE, "fe_b35"),) + tuple(
            (control_base, "fe_b" + format(control_base, "x"))
            for control_base in CONTROL_BASES
        ):
            position = id_byte - base
            if not 0 <= position < count:
                continue
            name = names[position]
            if key == "fe_b35":
                result["fe_b35_sites"] += 1
                result["fe_b35_named"] += 1
            outcome, _family = verdict(name, value)
            if outcome != "unverified":
                if key == "fe_b35":
                    result["fe_b35_dimensional"] += 1
                    result[
                        "fe_b35_" + ("hits" if outcome == "hit" else "violates")
                    ] += 1
                else:
                    result[key + "_dimensional"] += 1
                    if outcome == "hit":
                        result[key + "_hits"] += 1
            if key == "fe_b35":
                control_outcome, control_family = control(name, value, offset)
                if control_outcome is not None:
                    result["control_tested"] += 1
                    if control_family != "other":
                        result["control_dimensional"] += 1
                    if control_outcome == "hit":
                        result["control_hits"] += 1

    # width sweep after the last vocabulary name of a run.
    for _run_start, run_end, last_name in run_last:
        text = last_name.decode("ascii", "replace")
        for offset in WIDTH_OFFSETS:
            at = run_end + offset
            for width in WIDTHS:
                size = {
                    "u8": 1,
                    "u16le": 2,
                    "u32le": 4,
                    "f32le": 4,
                    "f32be": 4,
                    "f64le": 8,
                    "f64be": 8,
                }[width]
                raw = data[at : at + size]
                if len(raw) < size:
                    continue
                if width == "u8":
                    value = float(raw[0])
                elif width == "u16le":
                    value = float(int.from_bytes(raw, "little"))
                elif width == "u32le":
                    value = float(int.from_bytes(raw, "little"))
                elif width == "f32le":
                    value = f32(raw)
                elif width == "f32be":
                    value = struct.unpack(">f", raw)[0]
                elif width == "f64le":
                    value = f64(raw)
                else:
                    value = struct.unpack(">d", raw)[0]
                key = f"width:{width}:{offset}"
                result[key + ":sites"] += 1
                outcome, _family = verdict(text, value)
                if outcome != "unverified":
                    result[key + ":dimensional"] += 1
                    result[
                        key + ":" + ("hits" if outcome == "hit" else "violates")
                    ] += 1
    for key in list(result):
        if key.startswith("width:"):
            metric = key.rsplit(":", 1)[1]
            result["width_sweep_" + metric] += result[key]
    return result


def timeout_row(row):
    """A per-part row for a part that hit the wall cap (everything zero)."""
    result = collections.Counter()
    result["timeout"] = 1
    return result


# --------------------------------------------------------------------------
# CSV output and aggregation


def fmt(value):
    return f"{value:.6f}" if isinstance(value, float) else str(value)


def write_csv(path, columns, rows):
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: fmt(row.get(key, "")) for key in columns})


def read_per_part(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def per_part_row(row, result, runtime):
    """The wide per-part CSV row from a counter."""
    out = {
        "sha16": row["sha16"],
        "path": row["path"],
        "repo": row["repo"],
        "size": row["size"],
        "detected_version": row["manifest_version"],
        "tables": result["tables"],
        "table_entries": result["table_entries"],
        "framed_names": result["framed_names"],
        "vocab_run_hits": result["vocab_run_hits"],
        "baseline_param_sites": result["baseline_param_sites"],
        "baseline_non_camera_sites": result["baseline_non_camera_sites"],
        "baseline_has_params": result["baseline_has_params"],
        "ref_87_e6_sites": result["ref_87_e6_sites"],
        "ref_87_e6_named": result["ref_87_e6_named"],
        "ref_87_e6_dimensional": result["ref_87_e6_dimensional"],
        "ref_87_e6_hits": result["ref_87_e6_hits"],
        "ref_87_e6_violates": result["ref_87_e6_violates"],
        "ref_d4_sites": result["ref_d4_sites"],
        "ref_d4_named": result["ref_d4_named"],
        "ref_d4_dimensional": result["ref_d4_dimensional"],
        "ref_d4_hits": result["ref_d4_hits"],
        "ref_d4_violates": result["ref_d4_violates"],
        "ref_ea_sites": result["ref_ea_sites"],
        "ref_any_e6_window_tested": result["ref_any_e6_window_tested"],
        "ref_any_e6_window_hits": result["ref_any_e6_window_hits"],
        "fe_b35_sites": result["fe_b35_sites"],
        "fe_b35_named": result["fe_b35_named"],
        "fe_b35_dimensional": result["fe_b35_dimensional"],
        "fe_b35_hits": result["fe_b35_hits"],
        "fe_b35_violates": result["fe_b35_violates"],
        "fe_b34_dimensional": result["fe_b34_dimensional"],
        "fe_b34_hits": result["fe_b34_hits"],
        "fe_b36_dimensional": result["fe_b36_dimensional"],
        "fe_b36_hits": result["fe_b36_hits"],
        "camera_sites": result["camera_sites"],
        "camera_hits": result["camera_hits"],
        "control_tested": result["control_tested"],
        "control_dimensional": result["control_dimensional"],
        "control_hits": result["control_hits"],
        "width_sweep_sites": result["width_sweep_sites"],
        "width_sweep_dimensional": result["width_sweep_dimensional"],
        "width_sweep_hits": result["width_sweep_hits"],
        "runtime_s": f"{runtime:.6f}",
    }
    return out


def _sum(rows, key):
    return sum(int(row[key] or 0) for row in rows)


def build_candidates(rows):
    """The long candidate table: one row per hypothesis (and width/offset)."""
    out = []
    rules = {
        "ref-87-e6": "32 <u32 idx> 87 e6 <f64>",
        "ref-d4-e8c00737-e6": "32 <u32 idx> d4 <u8> e8 c0 07 37 e6 <f64>",
        "ref-ea-u32-80": "32 <u32 idx> ea <u32> 80 <u16> <u16> (link, no value)",
        "ref-any-e6-window": "32 <u32 idx> then e6 <f64> within 24 B, no ref between",
        "fe-id-e8c00737-e6": "fe <u8 id> <u8> e8 <u16> 37 e6 <f64>, name = table[id-0x35]",
        "fe-id-e8c00737-e6-base34": "fe-id family with base 0x34 (control)",
        "fe-id-e8c00737-e6-base36": "fe-id family with base 0x36 (control)",
    }
    for hypothesis in HYPOTHESES:
        if hypothesis == "ref-87-e6":
            row = {
                "sites": _sum(rows, "ref_87_e6_sites"),
                "named": _sum(rows, "ref_87_e6_named"),
                "dimensional": _sum(rows, "ref_87_e6_dimensional"),
                "hits": _sum(rows, "ref_87_e6_hits"),
                "violates": _sum(rows, "ref_87_e6_violates"),
            }
        elif hypothesis == "ref-d4-e8c00737-e6":
            row = {
                "sites": _sum(rows, "ref_d4_sites"),
                "named": _sum(rows, "ref_d4_named"),
                "dimensional": _sum(rows, "ref_d4_dimensional"),
                "hits": _sum(rows, "ref_d4_hits"),
                "violates": _sum(rows, "ref_d4_violates"),
            }
        elif hypothesis == "ref-ea-u32-80":
            row = {
                "sites": _sum(rows, "ref_ea_sites"),
                "named": _sum(rows, "ref_ea_sites"),
            }
        elif hypothesis == "ref-any-e6-window":
            row = {
                "sites": _sum(rows, "ref_any_e6_window_tested"),
                "named": _sum(rows, "ref_any_e6_window_tested"),
            }
        else:
            row = {
                "sites": _sum(rows, "fe_b35_sites"),
                "named": _sum(rows, "fe_b35_named"),
                "dimensional": _sum(rows, "fe_b35_dimensional"),
                "hits": _sum(rows, "fe_b35_hits"),
                "violates": _sum(rows, "fe_b35_violates"),
                "control_tested": _sum(rows, "control_tested"),
                "control_dimensional": _sum(rows, "control_dimensional"),
                "control_hits": _sum(rows, "control_hits"),
            }
        row.update(
            {
                "hypothesis": hypothesis,
                "width": "",
                "offset": "",
                "name_rule": rules[hypothesis],
            }
        )
        if hypothesis.startswith("fe-id") and hypothesis != "fe-id-e8c00737-e6":
            base = hypothesis.rsplit("-", 1)[1]
            row["hits"] = _sum(rows, "fe_b" + base[-2:] + "_hits")
            row["sites"] = _sum(rows, "fe_b35_sites")
            row["named"] = _sum(rows, "fe_b35_named")
            row["dimensional"] = ""
            row["violates"] = ""
        if hypothesis == "ref-any-e6-window":
            row["hits"] = _sum(rows, "ref_any_e6_window_hits")
            row["dimensional"] = _sum(rows, "ref_any_e6_window_tested")
            row["violates"] = row["dimensional"] - row["hits"]
        out.append(row)
    for hypothesis in CONTROL_HYPOTHESES:
        base = hypothesis.rsplit("-", 1)[1]
        hits = _sum(rows, "fe_b" + base[-2:] + "_hits")
        dimensional = _sum(rows, "fe_b" + base[-2:] + "_dimensional")
        out.append(
            {
                "hypothesis": hypothesis,
                "width": "",
                "offset": "",
                "name_rule": rules[hypothesis],
                "sites": _sum(rows, "fe_b35_sites"),
                "named": _sum(rows, "fe_b35_named"),
                "dimensional": dimensional,
                "hits": hits,
                "violates": dimensional - hits,
            }
        )
    out.append(
        {
            "hypothesis": "camera-fe-id-e6",
            "width": "",
            "offset": "",
            "name_rule": "fe <u8 3d|3e|3f> <u8> e8 c0 07 37 e6 <f64>; id order = viewAngle, focus, zoom",
            "sites": _sum(rows, "camera_sites"),
            "named": _sum(rows, "camera_sites"),
            "dimensional": _sum(rows, "camera_sites"),
            "hits": _sum(rows, "camera_hits"),
            "violates": _sum(rows, "camera_sites") - _sum(rows, "camera_hits"),
        }
    )
    sweep = {
        "hypothesis": "width-sweep",
        "width": "all",
        "offset": "0-8",
        "name_rule": "last vocabulary name of a run; u8/u16/u32/f32/f64 LE and f32/f64 BE",
        "sites": _sum(rows, "width_sweep_sites"),
        "named": _sum(rows, "width_sweep_sites"),
        "dimensional": _sum(rows, "width_sweep_dimensional"),
        "hits": _sum(rows, "width_sweep_hits"),
        "violates": _sum(rows, "width_sweep_dimensional")
        - _sum(rows, "width_sweep_hits"),
    }
    out.append(sweep)
    return out


def before_after(rows):
    """One row per part: the baseline and the measured (never adopted) candidates."""
    out = []
    for row in rows:
        before = int(row["baseline_param_sites"] or 0)
        candidate = (
            int(row["fe_b35_hits"] or 0)
            + int(row["ref_87_e6_hits"] or 0)
            + int(row["ref_d4_hits"] or 0)
        )
        out.append(
            {
                "sha16": row["sha16"],
                "before_param_sites": before,
                "before_non_camera_sites": int(row["baseline_non_camera_sites"] or 0),
                "before_has_params": int(row["baseline_has_params"] or 0),
                "fe_b35_sites": int(row["fe_b35_sites"] or 0),
                "fe_b35_hits": int(row["fe_b35_hits"] or 0),
                "ref_87_e6_sites": int(row["ref_87_e6_sites"] or 0),
                "ref_87_e6_hits": int(row["ref_87_e6_hits"] or 0),
                "ref_d4_sites": int(row["ref_d4_sites"] or 0),
                "ref_d4_hits": int(row["ref_d4_hits"] or 0),
                "candidate_hits": candidate,
                "after_param_sites": before,
                "after_has_params": int(row["baseline_has_params"] or 0),
                "adopted": 0,
            }
        )
    return out


# --------------------------------------------------------------------------
# main


def run(args):
    rows = load_manifest(args.corpus_root)
    if args.probe:
        wanted = set(PROBE_SHAS)
        rows = [row for row in rows if row["sha16"] in wanted]
    boxes = load_bboxes()
    dyn21 = load_name_families()
    vocab = load_vocabulary()
    camera_ranges = load_camera_ranges()
    per_part_path = os.path.join(args.data_dir, PER_PART_NAME)
    done = {}
    if args.resume:
        for row in read_per_part(per_part_path):
            done[row["sha16"]] = row
    pending = [row for row in rows if row["sha16"] not in done]
    if args.limit:
        pending = pending[: args.limit]
    rows = pending
    processed = dict(done)
    started = time.time()
    for row in rows:
        if row["sha16"] in processed:
            continue
        if not os.path.exists(row["local"]):
            continue
        with open(row["local"], "rb") as fh:
            data = fh.read()
        part_started = time.time()
        signal.signal(signal.SIGALRM, _alarm)
        signal.setitimer(signal.ITIMER_REAL, PART_TIME_CAP)
        try:
            result = scan_part(
                row, data, boxes.get(row["sha16"]), dyn21, vocab, camera_ranges
            )
        except TimeoutError:
            result = timeout_row(row)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        del data
        processed[row["sha16"]] = per_part_row(row, result, time.time() - part_started)
        if args.detail and row["sha16"] in PROBE_SHAS:
            print(
                f"== {row['sha16']} {row['path']} ({time.time() - part_started:.2f}s)"
            )
            for key in sorted(k for k in result if not k.startswith("width:")):
                print(f"   {key} = {result[key]}")
    ordered = [
        processed[row["sha16"]]
        for row in load_manifest(args.corpus_root)
        if row["sha16"] in processed
    ]
    os.makedirs(args.data_dir, exist_ok=True)
    write_csv(per_part_path, PER_PART_COLUMNS, ordered)
    total = len(load_manifest(args.corpus_root))
    if len(ordered) < total:
        print(
            f"partial: {len(ordered)}/{total} dev parts ({time.time() - started:.1f}s); rerun with --resume",
            file=sys.stderr,
        )
        return 0
    candidates = build_candidates(ordered)
    write_csv(
        os.path.join(args.data_dir, CANDIDATES_NAME), CANDIDATE_COLUMNS, candidates
    )
    write_csv(
        os.path.join(args.data_dir, BEFORE_AFTER_NAME),
        BEFORE_AFTER_COLUMNS,
        before_after(ordered),
    )
    print(f"complete: {len(ordered)} dev parts ({time.time() - started:.1f}s)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", default=DEFAULT_CORPUS)
    parser.add_argument("--data-dir", default=DATA_DIR)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--probe", action="store_true", help="only the five probe parts"
    )
    parser.add_argument(
        "--detail", action="store_true", help="print the probe counters"
    )
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
