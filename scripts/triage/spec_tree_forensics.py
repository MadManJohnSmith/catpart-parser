#!/usr/bin/env python3
"""Spec-tree forensics: the CATIA parametric records behind the framed names.

Read-only byte analysis over the **dev split** of the corpus manifest
(``split == "dev"`` only; the held-out split is never opened).  It builds on
the pinned feature-name framing of ``docs/evidence/2026-11-22-feature-tree.md``
(a length byte ``L`` followed by exactly ``L - 1`` name characters, the
writer's ``len = strlen + 1`` layout) and measures what sits around every
framed name:

- **record envelope**: byte histograms of the +/-256 context per category
  (each pinned feature type, parameter-name items, attribute names, class
  names), aligned by name start for the prefix side and by name end for the
  suffix side; invariant prefix/suffix bytes, modal record skeletons and
  candidate id / length slots are derived from them;
- **parameter values**: the ``e6 <f64le>`` value tag family after a
  parameter name (``EdgeFillet_Radius``, ``Prism_EndLimit_Length``,
  ``Hole_Diameter`` ...), with a plausibility verdict per site and a
  differential check on same-name/same-repo file groups (natural revisions);
- **links**: the ``e8``/``e9 <u16>`` object-id tokens and their
  co-reference groups, plus instance-suffix ordering and feature adjacency
  against a deterministic rotation null;
- **products**: the same framing scan on dev ``.CATProduct`` files for the
  instance/constraint vocabulary.

Every aggregate the evidence note cites is written to
``docs/evidence/data/spec-tree-*.csv`` by this script; three consecutive
runs are byte-identical (manifest order, no randomness).

Run::

    .venv/bin/python -I scripts/triage/spec_tree_forensics.py
    .venv/bin/python -I scripts/triage/spec_tree_forensics.py --limit 20
    .venv/bin/python -I scripts/triage/spec_tree_forensics.py --anchor <sha16>

The full run reads one corpus file at a time (the dispatcher wraps it in a
4 GB memory scope); binaries are never written or committed.
"""

from __future__ import annotations

import argparse
import collections
import csv
import math
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

#: The measured feature-type vocabulary (docs/evidence/2026-11-22-feature-tree.md).
FEATURE_TYPES = (
    "Axis",
    "Boundary",
    "Chamfer",
    "Circle",
    "Curve",
    "EdgeFillet",
    "Hole",
    "Line",
    "Mirror",
    "Offset",
    "Pad",
    "Pattern",
    "Plane",
    "Point",
    "Pocket",
    "Rib",
    "Sketch",
)
_FEATURE_FULL_RE = re.compile(
    r"^(?:" + "|".join(FEATURE_TYPES) + r")(?:\.\d+|\d+)?$"
)

#: The name charset of the framing law: identifiers (feature types, parameter
#: names, attribute names, class names).  The pinned length bound is 4..40,
#: so a length byte (0x04..0x28) is never itself a name character and the
#: maximal run is unambiguous.  Hyphen covers measured names like
#: ``xy-plane``; spaces/parentheses belong to string values, not names.
NAME_CHARS = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
NAME_RE = re.compile(b"[" + NAME_CHARS + b"]{2,64}")
MIN_LEN = 4
MAX_LEN = 40

#: The value tag family: ``e6`` followed by a little-endian float64 was the
#: only tag whose payload is a plausible model value (measured in the note).
VALUE_TAG = 0xE6
VALUE_WINDOW = 32
#: Plausible model value envelope: finite, non-zero, below 10 m / 10e6 deg.
VALUE_FLOOR = 1e-9
VALUE_CEIL = 1e7

#: The +/- byte window aligned around each name.
CONTEXT_RADIUS = 256
#: Context CSV row filter: every offset in this inner window is emitted,
#: outside it only offsets whose modal byte holds at >= INVARIANT_RATE.
INNER = (-4, 16)
INVARIANT_RATE = 0.98
#: Aggregate context rows are emitted for at most this many offsets per side.
CONTEXT_RATE = 0.90
#: Context alignment is capped per category per file: the histograms are a
#: measured sample, deterministic (first occurrences in byte order), and the
#: cap keeps the full-corpus pass inside a few minutes of pure-Python work.
ALIGN_CAP = 8


# --------------------------------------------------------------------------
# manifest


def load_manifest(corpus_root):
    """Dev-split rows only, keyed by manifest path.

    The held-out split is filtered out before any path is built, so no
    held-out file can be opened by this script.
    """
    out = {}
    with open(MANIFEST, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev":
                continue
            out[row["path"]] = {
                "sha256": row["sha256"],
                "sha16": row["sha256"][:16],
                "kind": row["kind"],
                "repo": row["repo"],
                "path": row["path"],
                "basename": os.path.basename(row["path"]),
                "size": int(row["size_bytes"]),
                "detected_version": row["detected_version"],
                "local": os.path.join(corpus_root, row["local_path"]),
            }
    return out


# --------------------------------------------------------------------------
# the framing law


def framed_names(data, lo=0, hi=None):
    """Yield ``(offset, length_byte, name_bytes)`` for every framed name.

    The measured law: a length byte ``L`` (4..40) immediately followed by
    exactly ``L - 1`` name-charset bytes, and the run is maximal in the name
    charset (a run continuing past the length byte's promise rejects).
    ``offset`` is the first name byte (the length byte is at ``offset - 1``).
    """
    if hi is None:
        hi = len(data)
    for match in NAME_RE.finditer(data, lo, hi):
        run = match.group()
        start = match.start()
        length = len(run) + 1
        if not MIN_LEN <= length <= MAX_LEN:
            continue
        if start < 1 or data[start - 1] != length:
            continue
        yield start, length, run


def classify_name(name):
    """The name family: ``feature:<Type>``, ``attribute``, ``class``, ``other``.

    Parameter-ness is not a property of the text alone (it is the value site
    that follows), so the parameter classification happens in the scan.
    """
    text = name.decode("ascii", "replace")
    if _FEATURE_FULL_RE.match(text):
        typ = text.split(".")[0].rstrip("0123456789")
        return "feature:" + typ
    if text.startswith("_"):
        return "attribute"
    if text[:1].isupper() and re.match(r"^[A-Za-z][A-Za-z0-9]*$", text):
        return "class"
    return "other"


# --------------------------------------------------------------------------
# value sites


def _plausible(value):
    return math.isfinite(value) and VALUE_FLOOR < abs(value) < VALUE_CEIL


def find_value(data, start, limit=None, window=VALUE_WINDOW):
    """The first ``e6 <f64le>`` plausible value after ``start``.

    The search never crosses ``limit`` (the next framed name): a value
    belongs to the nearest preceding name only when no other name
    intervenes.  Returns ``(tag_offset, delta, value)`` or ``None``.  The
    float64 is little-endian only: the big-endian control is measured in
    the note and is the plausibility separator.
    """
    end = min(len(data), start + window)
    if limit is not None:
        end = min(end, limit)
    pos = data.find(bytes((VALUE_TAG,)), start, end)
    while pos >= 0:
        chunk = data[pos + 1 : pos + 9]
        if len(chunk) == 8:
            value = struct.unpack("<d", chunk)[0]
            if _plausible(value):
                return pos, pos - start, value
        pos = data.find(bytes((VALUE_TAG,)), pos + 1, end)
    return None


# --------------------------------------------------------------------------
# context alignment


class Align:
    """Byte histogram at every relative offset around an anchor.

    ``add(data, anchor)`` counts ``data[anchor + rel]`` for every ``rel`` in
    ``[lo, hi)``; occurrences too close to a file edge are skipped so every
    offset has the same denominator.
    """

    def __init__(self, lo, hi):
        self.lo = lo
        self.hi = hi
        self.n = 0
        self.hist = {}

    def add(self, data, anchor):
        if anchor + self.lo < 0 or anchor + self.hi > len(data):
            return False
        self.n += 1
        hist = self.hist
        for rel in range(self.lo, self.hi):
            arr = hist.get(rel)
            if arr is None:
                arr = hist[rel] = [0] * 256
            arr[data[anchor + rel]] += 1
        return True

    def modal(self, rel):
        arr = self.hist.get(rel)
        if not arr or not self.n:
            return None, 0.0
        best = max(range(256), key=arr.__getitem__)
        return best, arr[best] / self.n

    def invariant_prefix(self):
        """Contiguous modal bytes walking back from -2 (rate >= 0.98).

        The length byte at -1 is the framing law itself (it varies with the
        name length), not a record-header byte, so the walk starts behind
        it.
        """
        out = []
        rel = -2
        while rel >= self.lo:
            byte, rate = self.modal(rel)
            if byte is None or rate < INVARIANT_RATE:
                break
            out.append(byte)
            rel -= 1
        return bytes(reversed(out))

    def invariant_suffix(self):
        """Contiguous modal bytes walking forward from 0 (rate >= 0.98)."""
        out = []
        rel = 0
        while rel < self.hi:
            byte, rate = self.modal(rel)
            if byte is None or rate < INVARIANT_RATE:
                break
            out.append(byte)
            rel += 1
        return bytes(out)

    def rows(self, category, side):
        """Bounded CSV rows: inner window always, outer only at high rate."""
        out = []
        for rel in sorted(self.hist):
            byte, rate = self.modal(rel)
            if byte is None:
                continue
            if not (INNER[0] <= rel <= INNER[1]) and rate < CONTEXT_RATE:
                continue
            out.append(
                {
                    "category": category,
                    "side": side,
                    "rel_offset": rel,
                    "modal_byte_hex": f"{byte:02x}",
                    "modal_rate": f"{rate:.4f}",
                    "occurrences": self.n,
                }
            )
        return out


class SlotCensus:
    """Candidate id / length slots at every relative offset around an anchor.

    For each ``(rel, width)`` it keeps capped value counters; ``distinct``
    is the fraction of occurrences with a unique value (an id-like slot),
    ``small`` the fraction below 2**16 (a counter-like id).
    """

    CAP = 64

    def __init__(self, lo, hi, widths=(2, 4)):
        self.lo = lo
        self.hi = hi
        self.widths = widths
        self.values = collections.defaultdict(collections.Counter)
        self.n = 0

    def add(self, data, anchor):
        if anchor + self.lo < 0 or anchor + self.hi + 4 > len(data):
            return
        self.n += 1
        for rel in range(self.lo, self.hi):
            for width in self.widths:
                raw = data[anchor + rel : anchor + rel + width]
                value = int.from_bytes(raw, "little")
                counter = self.values[(rel, width)]
                if len(counter) < self.CAP or value in counter:
                    counter[value] += 1

    def summary(self, top=3):
        rows = []
        for (rel, width), counter in self.values.items():
            total = sum(counter.values())
            if not total:
                continue
            distinct = len(counter) / total if len(counter) < self.CAP else 1.0
            small = (
                sum(c for v, c in counter.items() if v < 0x10000) / total
            )
            rows.append((distinct, small, rel, width, len(counter), total))
        rows.sort(key=lambda r: (-r[0], -r[1], r[2], r[3]))
        return rows[:top]


# --------------------------------------------------------------------------
# per-file scan


class FileScan:
    """The bounded per-file measurements (no context bytes are retained)."""

    def __init__(self, row):
        self.row = row
        self.names = 0
        self.features = 0
        self.attributes = 0
        self.classes = 0
        self.params = 0
        self.param_values = 0
        self.other = 0
        self.values = []  # (offset, name, tag, delta, prefix_hex, value)
        self.id_occurrences = 0
        self.id_distinct = set()
        self.feature_seq = []  # (offset, name)
        self.feature_u32 = []  # (offset, name, u32le at rels -8..4)
        self.param_by_name = collections.defaultdict(list)


def scan_part(data, row, contexts, param_aligns, feature_slots):
    """Scan one part: framing census, contexts, value sites.

    Returns ``(scan, names)`` where ``names`` is the framed-name list the
    id census reuses (one regex pass per file, not two).
    """
    scan = FileScan(row)
    names = list(framed_names(data))
    scan.names = len(names)
    aligned = collections.Counter()
    for index, (offset, _length, run) in enumerate(names):
        next_offset = names[index + 1][0] if index + 1 < len(names) else len(data)
        name = run.decode("ascii", "replace")
        family = classify_name(run)
        if family.startswith("feature:"):
            scan.features += 1
            scan.feature_seq.append((offset, name))
            if offset >= 8 and offset + 8 <= len(data):
                scan.feature_u32.append(
                    (
                        offset,
                        name,
                        tuple(
                            int.from_bytes(
                                data[offset + rel : offset + rel + 4], "little"
                            )
                            for rel in range(-8, 5)
                        ),
                    )
                )
            slots = feature_slots.get(family)
            if slots is not None:
                slots.add(data, offset)
            if aligned[family] < ALIGN_CAP:
                aligned[family] += 1
                contexts.get(family).start.add(data, offset)
                contexts.get(family).end.add(data, offset + len(run))
            continue
        if family == "attribute":
            scan.attributes += 1
            if aligned["attribute"] < ALIGN_CAP:
                aligned["attribute"] += 1
                contexts.get("attribute").start.add(data, offset)
                contexts.get("attribute").end.add(data, offset + len(run))
            continue
        # A parameter-name item: the fe-tagged identifier the writer frames
        # before an attribute value.  The value search stops at the next name.
        site = None
        if (
            offset >= 2
            and data[offset - 2] == 0xFE
            and len(run) >= 4
            and run[:1].isalpha()
        ):
            site = find_value(data, offset + len(run), limit=next_offset)
        if site is not None:
            tag_offset, delta, value = site
            scan.params += 1
            scan.param_values += 1
            scan.param_by_name[name].append(value)
            prefix = data[offset + len(run) : tag_offset]
            raw = data[tag_offset + 1 : tag_offset + 9]
            scan.values.append(
                (
                    offset,
                    name,
                    VALUE_TAG,
                    delta,
                    prefix.hex(),
                    value,
                    struct.unpack(">d", raw)[0],
                )
            )
            param_aligns[min(len(prefix), 16)].add(data, tag_offset)
            if aligned["param"] < ALIGN_CAP * 4:
                aligned["param"] += 1
                contexts.get("param").start.add(data, offset)
                contexts.get("param").end.add(data, offset + len(run))
            continue
        if family == "class":
            scan.classes += 1
            if aligned["class"] < ALIGN_CAP:
                aligned["class"] += 1
                contexts.get("class").start.add(data, offset)
                contexts.get("class").end.add(data, offset + len(run))
        else:
            scan.other += 1
    return scan, names


#: The refined id-token forms measured in the record stream: an ``e8`` tag
#: with a u16 id closed by ``01``, an ``e9`` tag with a u16 id closed by
#: ``04 01`` (raw ``e8``/``e9`` bytes alone are far too common in binary
#: payload to be id tokens).
ID_E8_RE = re.compile(rb"\xe8(..)\x01", re.S)
ID_E9_RE = re.compile(rb"\xe9(..)\x04\x01", re.S)
ID_WINDOW = 64


def id_groups(data, names):
    """Per-file id groups: ``id -> [(tag, owner_name), ...]``.

    A token counts only in the 64-byte window after a framed name and
    before the next one: the owner is that name.  The two refined forms
    are the ones whose u16 payload repeats across records (the note's
    collision measurement); a bare ``e8`` byte is not an id.
    """
    groups = collections.defaultdict(list)
    for index, (offset, length, run) in enumerate(names):
        end = offset + length - 1
        limit = names[index + 1][0] if index + 1 < len(names) else len(data)
        window = data[end : min(limit, end + ID_WINDOW)]
        owner = run.decode("ascii", "replace")
        if b"\xe8" in window:
            for match in ID_E8_RE.finditer(window):
                groups[int.from_bytes(match.group(1), "little")].append(
                    ("e8", owner)
                )
        if b"\xe9" in window:
            for match in ID_E9_RE.finditer(window):
                groups[int.from_bytes(match.group(1), "little")].append(
                    ("e9", owner)
                )
    return groups


# --------------------------------------------------------------------------
# aggregation


class Ctx:
    """The two alignments of one category: by name start and by name end."""

    __slots__ = ("start", "end")

    def __init__(self):
        self.start = Align(-CONTEXT_RADIUS, 0)
        self.end = Align(0, CONTEXT_RADIUS)


class Contexts:
    def __init__(self):
        self.by_category = {}

    def get(self, category):
        item = self.by_category.get(category)
        if item is None:
            item = self.by_category[category] = Ctx()
        return item


def birthday_expected(occurrences, space=65536):
    """Expected number of colliding pairs under uniform random ids."""
    return occurrences * (occurrences - 1) / (2 * space)


#: The bbox cross-check sample: dev parts at most this large (the export path
#: is bounded to small files under the 4 GB corpus scope).
BBOX_MAX_SIZE = 2 * 1024 * 1024


def bbox_extents(data):
    """The exported mesh's max bbox extent, or ``(None, reason)``.

    The optional plausibility cross-check for parameter values: a decoded
    Pad length or fillet radius cannot exceed the part's own bounding box.
    The export is the parser's own summary (mesh, or the display fallback
    when the store is undecoded), never a reconstruction.
    """
    sys.path.insert(0, os.path.join(ROOT, "src"))
    try:
        from catpart.geometry.export import export_mesh_with_faces
    except Exception as exc:  # noqa: BLE001 - optional check, never fatal
        return None, f"import-error:{type(exc).__name__}"
    try:
        summary, _vertices, _triangles, _groups = export_mesh_with_faces(data)
    except Exception as exc:  # noqa: BLE001 - a classified export failure
        kind = getattr(exc, "kind", type(exc).__name__)
        return None, f"error:{kind}"
    box = summary.get("bounding_box") or {}
    low, high = box.get("min"), box.get("max")
    if not low or not high:
        return None, "no-bbox"
    return max(h - l for l, h in zip(low, high)), "ok"


def bbox_verdict(name, value, extent):
    """Does the parameter value fit the part's bbox (a plausibility bound)?"""
    if extent is None:
        return ""
    family = _param_family(name)
    if family in (
        "radius",
        "diameter",
        "height",
        "width",
        "thickness",
        "depth",
        "length",
        "offset",
        "distance",
    ):
        return "yes" if abs(value) <= extent * 1.01 else "no"
    if family == "angle":
        return "yes" if abs(value) <= 360.0 else "no"
    return ""


def csv_write(path, rows, fieldnames=None):
    if not rows:
        return
    if fieldnames is None:
        fieldnames = []
        for row in rows:
            for key in row:
                if key not in fieldnames:
                    fieldnames.append(key)
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, restval="")
        writer.writeheader()
        writer.writerows(rows)


# --------------------------------------------------------------------------
# main


def run(args):
    corpus_root = args.corpus_root
    manifest = load_manifest(corpus_root)
    rows = sorted(manifest.values(), key=lambda r: r["path"])
    if args.anchor:
        rows = [r for r in rows if r["sha16"] == args.anchor]
        if not rows:
            print(f"anchor {args.anchor} not in the dev manifest", file=sys.stderr)
            return 1
    if args.limit:
        rows = rows[: args.limit]
    parts = [r for r in rows if r["kind"] == "part"]
    products = [r for r in rows if r["kind"] == "product"]
    contexts = Contexts()
    param_aligns = collections.defaultdict(lambda: Align(-16, 1))
    feature_slots = {
        "feature:" + typ: SlotCensus(-8, 32) for typ in FEATURE_TYPES
    }
    scans = []
    pair_values = {}
    product_vocab = collections.Counter()
    product_files = collections.Counter()
    id_collision = collections.Counter()
    id_pairs = collections.Counter()
    id_examples = collections.defaultdict(list)
    order_consistent = collections.Counter()
    order_inconsistent = collections.Counter()
    order_examples = collections.defaultdict(list)
    slot_files = collections.Counter()
    slot_monotone = collections.Counter()
    slot_distinct = collections.Counter()
    slot_chance = collections.Counter()
    adjacent = collections.Counter()
    adjacent_null = collections.Counter()
    total_id_occ = 0
    total_id_distinct = 0
    expected_collisions = 0.0
    missing = 0
    for row in parts:
        if not os.path.exists(row["local"]):
            missing += 1
            continue
        with open(row["local"], "rb") as fh:
            data = fh.read()
        scan, names = scan_part(data, row, contexts, param_aligns, feature_slots)
        scans.append(scan)
        pair_values[row["sha16"]] = {
            name: tuple(values) for name, values in scan.param_by_name.items()
        }
        groups = id_groups(data, names)
        id_occ = sum(len(v) for v in groups.values())
        scan.id_occurrences = id_occ
        scan.id_distinct = set(groups)
        total_id_occ += id_occ
        total_id_distinct += len(groups)
        expected_collisions += birthday_expected(id_occ)
        for token_id, occurrences in groups.items():
            owners = collections.defaultdict(set)
            for _index, owner in occurrences:
                owners[owner].add(_index)
            if len(owners) >= 2:
                id_collision[len(owners)] += 1
                key = tuple(sorted(owners))
                id_pairs[key] += 1
                if len(id_examples[key]) < 3:
                    id_examples[key].append(f"0x{token_id:04x}")
        seq = [name for _o, name in scan.feature_seq]
        by_type = collections.defaultdict(list)
        for offset, name, vals in scan.feature_u32:
            typ = name.split(".")[0].rstrip("0123456789")
            by_type[typ].append((offset, name, vals))
        for typ, occ in by_type.items():
            if len(occ) < 3:
                continue
            occ.sort()
            slot_files[typ] += 1
            # chance of a random slot being strictly increasing: 1/n!;
            # beyond 8 values it is < 1/40320 and counted as 0.
            inv = 0.0 if len(occ) > 8 else 1 / math.factorial(len(occ))
            for slot in range(13):
                values = [item[2][slot] for item in occ]
                key = (typ, slot - 8)
                slot_chance[key] += inv
                if len(set(values)) == len(values):
                    slot_distinct[key] += 1
                if all(a < b for a, b in zip(values, values[1:])):
                    slot_monotone[key] += 1
        for typ in FEATURE_TYPES:
            inst = collections.OrderedDict()
            for name in seq:
                if name == typ or name.startswith(typ + ".") or (
                    name.startswith(typ) and name[len(typ) :].isdigit()
                ):
                    suffix = name[len(typ) :]
                    number = int(suffix.lstrip(".")) if suffix.strip(".") else 0
                    inst.setdefault(number, name)
            nums = [n for n in inst if n > 0]
            if len(nums) >= 2:
                if nums == sorted(nums):
                    order_consistent[typ] += 1
                else:
                    order_inconsistent[typ] += 1
                    if len(order_examples[typ]) < 3:
                        order_examples[typ].append(
                            ",".join(inst[n] for n in nums)
                        )
        for index in range(len(seq) - 1):
            for step in (1, 2, 3):
                if index + step < len(seq):
                    adjacent[(seq[index], seq[index + step])] += 1
        if len(seq) > 2:
            half = len(seq) // 2
            rotated = seq[half:] + seq[:half]
            for index in range(len(rotated) - 1):
                for step in (1, 2, 3):
                    if index + step < len(rotated):
                        adjacent_null[(rotated[index], rotated[index + step])] += 1
    for row in products:
        if not os.path.exists(row["local"]):
            missing += 1
            continue
        with open(row["local"], "rb") as fh:
            data = fh.read()
        for _offset, _length, run in framed_names(data):
            name = run.decode("ascii", "replace")
            product_vocab[name] += 1
            product_files[name] += 1
    files_rows = []
    bbox_by_sha = {}
    if args.bbox_sample:
        picked = [
            scan
            for scan in scans
            if scan.param_values and scan.row["size"] <= BBOX_MAX_SIZE
        ][: args.bbox_sample]
        for scan in picked:
            with open(scan.row["local"], "rb") as fh:
                bbox_by_sha[scan.row["sha16"]] = bbox_extents(fh.read())
    for scan in scans:
        row = scan.row
        extent, status = bbox_by_sha.get(row["sha16"], (None, "not-sampled"))
        files_rows.append(
            {
                "sha16": row["sha16"],
                "path": row["path"],
                "repo": row["repo"],
                "detected_version": row["detected_version"],
                "size": row["size"],
                "framed_names": scan.names,
                "feature_names": scan.features,
                "attribute_names": scan.attributes,
                "class_names": scan.classes,
                "parameter_names": scan.params,
                "parameter_values": scan.param_values,
                "other_names": scan.other,
                "id_occurrences": scan.id_occurrences,
                "id_distinct": len(scan.id_distinct),
                "bbox_max_extent": "" if extent is None else f"{extent:.4f}",
                "bbox_status": status if args.bbox_sample else "",
            }
        )
    context_rows = []
    for category in sorted(contexts.by_category):
        item = contexts.by_category[category]
        context_rows.extend(item.start.rows(category, "prefix"))
        context_rows.extend(item.end.rows(category, "suffix"))
    headers = []
    for category in sorted(contexts.by_category):
        item = contexts.by_category[category]
        prefix = item.start.invariant_prefix()
        suffix = item.end.invariant_suffix()
        headers.append(
            {
                "category": category,
                "occurrences": item.start.n,
                "inv_prefix_len": len(prefix),
                "inv_prefix_hex": prefix.hex(" "),
                "inv_suffix_len": len(suffix),
                "inv_suffix_hex": suffix.hex(" "),
                "id_slots": ";".join(
                    f"{rel}:{width}:distinct={distinct:.2f},small={small:.2f}"
                    for distinct, small, rel, width, _n, _t in feature_slots[
                        category
                    ].summary()
                )
                if category in feature_slots
                else "",
            }
        )
    # the e6-aligned value skeleton: positions -k..-1 of a prefix of length k
    dominant_len = max(param_aligns, key=lambda k: param_aligns[k].n)
    param_align = param_aligns[dominant_len]
    context_rows.extend(param_align.rows("value-site", "e6"))
    modal = {rel: param_align.modal(rel) for rel in range(param_align.lo, 1)}
    strongest = []
    rel = -1
    while rel >= param_align.lo:
        byte, rate = modal[rel]
        if byte is None or rate < 0.90:
            break
        strongest.append(byte)
        rel -= 1
    shape = " ".join(
        f"{modal[rel][0]:02x}" if modal[rel][1] >= 0.90 else "??"
        for rel in range(param_align.lo, 1)
        if modal[rel][0] is not None
    )
    matched = 0
    total_sites = sum(scan.param_values for scan in scans)
    for scan in scans:
        for _o, _n, _t, _d, prefix_hex, _v, _be in scan.values:
            prefix = bytes.fromhex(prefix_hex)
            if len(prefix) != dominant_len or dominant_len > -param_align.lo:
                continue
            if all(
                modal[i - dominant_len][1] < 0.90
                or prefix[i] == modal[i - dominant_len][0]
                for i in range(dominant_len)
            ):
                matched += 1
    headers.append(
        {
            "category": "value-site(e6-aligned)",
            "occurrences": param_align.n,
            "inv_prefix_len": len(strongest),
            "inv_prefix_hex": " ".join(f"{b:02x}" for b in reversed(strongest)),
            "inv_suffix_len": 0,
            "inv_suffix_hex": "",
            "skeleton_hex": shape,
            "skeleton_matches": matched,
            "skeleton_sites": total_sites,
            "prefix_lengths": ";".join(
                f"{k}:{param_aligns[k].n}" for k in sorted(param_aligns)
            ),
        }
    )
    vocab = collections.Counter()
    vocab_files = collections.Counter()
    vocab_values = collections.defaultdict(list)
    for scan in scans:
        for name, values in scan.param_by_name.items():
            vocab[name] += len(values)
            vocab_files[name] += 1
            vocab_values[name].extend(values)
    vocab_rows = []
    for name, count in vocab.most_common():
        values = vocab_values[name]
        distinct = sorted(set(round(v, 6) for v in values))
        vocab_rows.append(
            {
                "name": name,
                "occurrences": count,
                "files": vocab_files[name],
                "distinct_values": len(distinct),
                "value_min": f"{min(values):.9g}",
                "value_max": f"{max(values):.9g}",
                "top_values": ";".join(f"{v:.9g}" for v in distinct[:8]),
                "family": _param_family(name),
            }
        )
    value_rows = []
    for scan in scans:
        extent = bbox_by_sha.get(scan.row["sha16"], (None, ""))[0]
        for offset, name, tag, delta, prefix_hex, value, value_be in scan.values:
            prefix = bytes.fromhex(prefix_hex)
            value_rows.append(
                {
                    "sha16": scan.row["sha16"],
                    "path": scan.row["path"],
                    "name_offset": offset,
                    "name": name,
                    "value_tag_hex": f"{tag:02x}",
                    "value_delta": delta,
                    "prefix_len": len(prefix),
                    "prefix_family": _prefix_family(prefix),
                    "prefix_hex": prefix_hex,
                    "value": f"{value:.12g}",
                    "value_be": f"{value_be:.12g}",
                    "be_plausible": "yes" if _plausible(value_be) else "no",
                    "verdict": "plausible",
                    "bbox_max_extent": ""
                    if extent is None
                    else f"{extent:.4f}",
                    "bbox_ok": bbox_verdict(name, value, extent),
                }
            )
    # differential pairs: same repo + basename, distinct sha, both dev
    groups = collections.defaultdict(list)
    for row in parts:
        groups[(row["repo"], row["basename"])].append(row)
    diff_rows = []
    for (repo, basename), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        members = sorted(members, key=lambda r: r["sha16"])
        a, b = members[0], members[1]
        va = pair_values.get(a["sha16"], {})
        vb = pair_values.get(b["sha16"], {})
        shared = sorted(set(va) & set(vb))
        same = sum(1 for n in shared if _same_values(va[n], vb[n]))
        differ = sum(1 for n in shared if not _same_values(va[n], vb[n]))
        examples = [
            f"{n}:{min(va[n]):.6g}!={min(vb[n]):.6g}"
            for n in shared
            if not _same_values(va[n], vb[n])
        ][:5]
        diff_rows.append(
            {
                "repo": repo,
                "basename": basename,
                "sha16_a": a["sha16"],
                "sha16_b": b["sha16"],
                "size_a": a["size"],
                "size_b": b["size"],
                "shared_parameter_names": len(shared),
                "same_values": same,
                "different_values": differ,
                "examples": ";".join(examples),
            }
        )
    product_rows = [
        {
            "name": name,
            "occurrences": count,
            "files": product_files[name],
            "family": _product_family(name),
        }
        for name, count in product_vocab.most_common()
    ]
    link_rows = []
    for typ in FEATURE_TYPES:
        if order_consistent[typ] or order_inconsistent[typ]:
            link_rows.append(
                {
                    "test": "instance-ordering",
                    "subject": typ,
                    "observations": order_consistent[typ] + order_inconsistent[typ],
                    "matches": order_consistent[typ],
                    "baseline": "",
                    "verdict": "confirmed"
                    if order_inconsistent[typ] == 0
                    else "candidate",
                    "detail": ";".join(order_examples[typ]),
                }
            )
    for typ in FEATURE_TYPES:
        if not slot_files[typ]:
            continue
        best = max(
            range(-8, 5),
            key=lambda rel: (slot_monotone[(typ, rel)], slot_distinct[(typ, rel)]),
        )
        monotone = slot_monotone[(typ, best)]
        chance = slot_chance[(typ, best)]
        if slot_files[typ] < 3:
            verdict = "weak-sample"
        elif monotone == slot_files[typ]:
            verdict = "confirmed"
        elif monotone >= 0.5 * slot_files[typ]:
            verdict = "candidate"
        else:
            verdict = "negative"
        link_rows.append(
            {
                "test": "u32-counter-slot",
                "subject": typ,
                "observations": slot_files[typ],
                "matches": monotone,
                "baseline": f"{chance:.3f}",
                "verdict": verdict,
                "detail": f"best rel {best:+d}: strictly increasing across "
                f"instance order in {monotone}/{slot_files[typ]} files "
                f"(chance {chance:.3f}); distinct values "
                f"{slot_distinct[(typ, best)]}/{slot_files[typ]}",
            }
        )
    for (a, b), count in adjacent.most_common(40):
        expected = adjacent_null.get((a, b), 0)
        if count < 5:
            continue
        link_rows.append(
            {
                "test": "feature-adjacency",
                "subject": f"{a}->{b}",
                "observations": count,
                "matches": count,
                "baseline": expected,
                "verdict": "candidate" if expected and count >= 2 * expected else "weak",
                "detail": "observed vs rotation-null within the next 3 feature names",
            }
        )
    for key, count in id_pairs.most_common(40):
        link_rows.append(
            {
                "test": "id-coreference",
                "subject": "|".join(key)[:160],
                "observations": count,
                "matches": count,
                "baseline": "",
                "verdict": "candidate",
                "detail": "ids: " + ",".join(id_examples[key]),
            }
        )
    link_rows.append(
        {
            "test": "id-collision",
            "subject": "e8/e9 u16 ids",
            "observations": total_id_occ,
            "matches": total_id_distinct,
            "baseline": f"{expected_collisions:.2f}",
            "verdict": "confirmed (structured)"
            if total_id_occ and sum(id_collision.values()) > 3 * expected_collisions
            else "candidate",
            "detail": f"multi-owner ids: {sum(id_collision.values())} "
            f"(groups sizes {dict(sorted(id_collision.items()))}) vs "
            f"birthday-expected collisions {expected_collisions:.2f}",
        }
    )
    os.makedirs(args.out_dir, exist_ok=True)
    csv_write(os.path.join(args.out_dir, "spec-tree-files.csv"), files_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-contexts.csv"), context_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-record-headers.csv"), headers)
    csv_write(os.path.join(args.out_dir, "spec-tree-parameter-vocabulary.csv"), vocab_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-parameter-values.csv"), value_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-links.csv"), link_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-product-vocabulary.csv"), product_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-differential-pairs.csv"), diff_rows)
    print(f"parts scanned: {len(scans)} (missing {missing})")
    print(f"products scanned: {len(products)}")
    print(f"parameter names: {len(vocab)}  value sites: {total_sites}")
    print(f"e6-aligned skeleton: {shape}  matches {matched}/{total_sites}")
    print(f"e8/e9 id occurrences: {total_id_occ}  distinct: {total_id_distinct}")
    print(f"data: {args.out_dir}")
    for row in vocab_rows[:10]:
        print(f"  {row['name']:30} {row['occurrences']:4}  {row['top_values']}")
    return 0


def _same_values(xs, ys, rel_tol=1e-5):
    """Multiset equality of two value tuples under a float tolerance.

    The writer stores the same parameter at slightly different f64 noise
    across saves (viewAngle 13.499994 vs 13.500005): exact tuple equality
    would call a revision "different" on the noise, so the differential
    pairs compare with a relative tolerance.
    """
    if len(xs) != len(ys):
        return False
    return all(
        math.isclose(a, b, rel_tol=rel_tol, abs_tol=1e-9)
        for a, b in zip(sorted(xs), sorted(ys))
    )


def _param_family(name):
    lowered = name.lower()
    for suffix in (
        "radius",
        "length",
        "angle",
        "diameter",
        "depth",
        "height",
        "width",
        "thickness",
        "offset",
        "distance",
        "ratio",
    ):
        if lowered.endswith(suffix):
            return suffix
    if lowered in ("firstlimit", "secondlimit", "angle"):
        return lowered
    return "other"


def _prefix_family(prefix):
    """The measured value-prefix family (a presentation grouping, not a law).

    ``80``: the ``80 <u16> 00 00 e8 <u16> 07 01`` form; ``81e9``: the
    ``81 e9 <u16> <u16> 04 01`` form; ``other`` otherwise.
    """
    if (
        len(prefix) >= 9
        and prefix[0] == 0x80
        and prefix[3:5] == b"\x00\x00"
        and prefix[5] == 0xE8
    ):
        return "80"
    if len(prefix) >= 6 and prefix[0] == 0x81 and prefix[1] == 0xE9:
        return "81e9"
    return "other"


def _product_family(name):
    text = name.decode("ascii", "replace") if isinstance(name, bytes) else name
    for token in (
        "Coincidence",
        "Contact",
        "Offset",
        "Fix",
        "Angle",
        "Surface",
        "Axis",
        "Instance",
        "Component",
        "Product",
    ):
        if token in text:
            return token
    return "other"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--corpus-root",
        default=os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus"),
    )
    ap.add_argument("--out-dir", default=DATA_DIR)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument(
        "--bbox-sample",
        type=int,
        default=0,
        help="cross-check values against the exported bbox on N small parts",
    )
    ap.add_argument("--anchor", default=None, help="sha16 of one dev file")
    args = ap.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
