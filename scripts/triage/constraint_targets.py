#!/usr/bin/env python3
"""Constraint targets: what each assembly constraint references.

Read-only byte analysis over the **dev split only** of the corpus manifest
(``split == "dev"`` and ``kind == "product"``; the held-out split is filtered
out before any path is built and is never opened).  It continues dyn-22
(``docs/evidence/2026-12-07-spec-tree-product-vocab.md``): constraints exist
but their operands are unresolved.  This probe enumerates every byte-level
operand candidate and tests each hypothesis against a control.

Populations
-----------
Constraint occurrences are the constraint-typed items of the structure pool
(the chain framed by ``fe 7c 02`` / ``walk_chain``).  The pool carries names
with SPACES (``Surface contact.1``), which the spec-tree name framing law
(``[A-Za-z0-9_.-]``) cannot see; the pool chain length framing can.  Every
dev product with a decodable structure pool is scanned, one file at a time.

Operand candidates
------------------
For each constraint the probe collects, from the whole file:

- ``e8 <u16> 01`` / ``e9 <u16> 04 01`` ids and 20-nibble ``[A-P]`` windows
  within +-256 B of the constraint name or of a ``32 <u32>`` record
  reference to it;
- ``32 <u32>`` name-dictionary references within +-400 B of a record
  reference, resolved to the pool name they target (instance, constraint,
  geometry element ``Mating Face``/``Axis``, geometry path, attribute);
- ``CtorToProd:...!Geometry:<id>!`` path strings immediately before the
  constraint in the pool, decoded as CATIA ``MZ`` references
  (``MZ<doc>.S.<shape>.<version>(<expression>)`` after a leading u32);
- the ``e6`` float64 value site after the name (the dyn-14 value tag).

Hypotheses (all with a deterministic control)
---------------------------------------------
- operand paths are the two path items immediately before a constraint
  (control: random pool positions);
- a constraint record references a named geometry element (``Mating
  Face``/``Axis``) of a part (control: random file offsets, same radius);
- a constraint record references two distinct instance names (same control);
- an ``e8``/``e9`` u16 is a pool-name index that resolves to an instance
  (control: random pool indexes);
- a geometry path names an instance (control: uniform dictionary null);
- the 20-nibble AP token is a window of the longer MZ id (control: uniform
  over ``[A-P]`` characters);
- the two operand paths share a document id (control: random path pairs).

The assembly geometry oracle (W9 poses + exported meshes) is also measured:
how many constrained products have two distinct instance poses at all.  With
a single pose every pair touches trivially, so the oracle cannot discriminate.
The mesh comparison is not run when no operand resolves to an instance pair:
it would compare arbitrary pairs, not constrained ones.

Outputs (``docs/evidence/data/``):
``constraint-targets-per-constraint.csv``,
``constraint-targets-hypotheses.csv``,
``constraint-targets-offset-diagnosis.csv``.
Every number in the evidence note is a row there, a sum of rows, or
arithmetic on rows.

Run::

    .venv/bin/python -I scripts/triage/constraint_targets.py
    .venv/bin/python -I scripts/triage/constraint_targets.py --limit 20
    .venv/bin/python -I scripts/triage/constraint_targets.py --anchor <sha16>

One corpus file is read at a time (the dispatcher wraps the run in a 4 GB
memory scope); binaries are never written or committed.  Deterministic:
manifest order, seeded per-product controls, no wall-clock or PID input.
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import itertools
import math
import os
import random
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "scripts", "triage"))

import catpart.fixtures_assembly as fa  # noqa: E402
import spec_tree_forensics as st  # noqa: E402
import spec_tree_product_vocab as pv  # noqa: E402

#: Radius around a constraint record reference for the name-reference census.
REF_RADIUS = 400
#: Radius around the constraint name / record reference for id tokens.
ID_RADIUS = 256

#: The operand path form observed in the structure pool.  The trailing ``!``
#: is part of the pool item; the id is a maximal ``[A-P]`` run.
PATH_RE = re.compile(
    r"^CtorToProd:([^!]+)!ProdToRep:([^!]+)!RepToShape:([^!]+)!Geometry:([A-P]+)!?$"
)
#: The decoded MZ reference inside a geometry path: ``MZ<doc>.S.<n>.<m>...``.
MZ_RE = re.compile(r"MZ([0-9A-Z]+)\.S\.(\d+)\.(\d+)")
#: Every 20-nibble window of a ``[A-P]`` run (the dyn-22 AP token form).
AP_WINDOW_RE = re.compile(r"(?=([A-P]{20}))")

#: Pool names that are geometry-element publications of a part.
GEOMETRY_NAMES = frozenset({
    "Mating Face",
    "Axis",
    "Plane",
    "Point",
    "Line",
    "Circle",
    "Curve",
    "Surface",
    "Direction",
    "Origin",
})

RESOLUTIONS = ("instance-pair", "geometry-only", "none")
VERDICTS = (
    "e6-matches-distance",
    "f64-matches-distance",
    "no-match",
    "no-distance-signal",
    "no-numeric-payload",
)
DIAGNOSES = (
    "value-confirmed",
    "value-not-a-distance",
    "identity-placements",
    "operand-unresolved",
    "no-numeric-payload",
)


# --------------------------------------------------------------------------
# manifest


def select_dev_products(rows):
    """Keep only dev-split product rows; the held-out split is never opened."""
    return [row for row in rows if row["split"] == "dev" and row["kind"] == "product"]


def load_products(corpus_root):
    out = []
    with open(MANIFEST, newline="") as fh:
        for row in select_dev_products(csv.DictReader(fh)):
            out.append({
                "sha16": row["sha256"][:16],
                "sha256": row["sha256"],
                "repo": row["repo"],
                "path": row["path"],
                "basename": os.path.basename(row["path"]),
                "size": int(row["size_bytes"]),
                "detected_version": row["detected_version"],
                "local": os.path.join(corpus_root, row["local_path"]),
            })
    return out


# --------------------------------------------------------------------------
# structure pool with absolute offsets


def pool_items(data):
    """The structure-pool chain as ``[(item_offset, total_len, text), ...]``.

    The same candidate law as ``fixtures_assembly.scan_structure_pool``
    (max vocabulary-token count, then max item count), kept with the absolute
    item offsets the name census needs.  ``item_offset`` is the length byte;
    the text starts at ``item_offset + 1`` for short items and after the
    5-byte ``00 <u32>`` header for long items.
    """
    best = None
    i = 0
    limit = len(data) - 7
    while i < limit:
        if data[i:i + 2] == fa.FRAME_MARK and data[i + 2] == fa.FRAME_TAG_POOL:
            ln = struct.unpack_from("<I", data, i + 3)[0]
            for tb in (0, 1, 2):
                start = i + 7 + tb
                end = i + 1 + ln
                if int(ln) != 6 + tb + (end - start) or end > len(data):
                    continue
                chain = fa.walk_chain(data, start, end)
                if not chain:
                    continue
                texts = [payload.decode("utf-8", "replace") for _, payload in chain]
                tokens = sum(1 for text in texts if text in fa.POOL_TOKENS)
                if tokens >= 2 and (
                    best is None or (tokens, len(texts)) > (best[0], best[1])
                ):
                    items = []
                    offset = start
                    for kind, payload in chain:
                        total = 5 + len(payload) if kind == "L" else 1 + len(payload)
                        items.append((offset, total, payload.decode("utf-8", "replace")))
                        offset += total
                    best = (tokens, len(texts), items)
        i += 1
    return [] if best is None else best[2]


# --------------------------------------------------------------------------
# operand decoding


def decode_nibbles(text):
    """Decode a ``[A-P]`` run as packed nibbles (``A``=0 .. ``P``=15)."""
    return bytes(
        (ord(text[k]) - 65) << 4 | (ord(text[k + 1]) - 65)
        for k in range(0, len(text) - 1, 2)
    )


def parse_mz(id_text):
    """Decode one geometry id: ``{lead, doc, shape, version, body}`` or ``None``.

    The measured form is a 4-byte little-endian leading value followed by an
    ASCII CATIA reference ``MZ<doc>.S.<shape>.<version>(<expression>)``.
    """
    raw = decode_nibbles(id_text)
    if len(raw) < 5:
        return None
    lead = int.from_bytes(raw[:4], "little")
    body = raw[4:].decode("latin-1")
    match = MZ_RE.match(body)
    if not match:
        return {"lead": lead, "doc": "", "shape": "", "version": "", "body": body}
    return {
        "lead": lead,
        "doc": match.group(1),
        "shape": int(match.group(2)),
        "version": int(match.group(3)),
        "body": body,
    }


def path_mz(text):
    """``(path_components, mz)`` for a geometry path item, else ``None``."""
    match = PATH_RE.match(text)
    if not match:
        return None
    return match.groups()[:3], parse_mz(match.group(4))


# --------------------------------------------------------------------------
# byte scans


def u32_name_refs(data, n_items):
    """Every ``32 <u32le>`` whose value is a valid pool index: ``[(off, idx)]``."""
    out = []
    marker = b"\x32"
    position = data.find(marker)
    while position != -1:
        if position + 5 <= len(data):
            value = struct.unpack_from("<I", data, position + 1)[0]
            if value < n_items:
                out.append((position, value))
        position = data.find(marker, position + 1)
    return out


def id_tokens(data, lo, hi):
    """``[(kind, value, offset)]`` in ``data[lo:hi]`` (e8/e9/AP forms)."""
    if hi <= lo:
        return []
    window = data[lo:hi]
    out = []
    for match in st.ID_E8_RE.finditer(window):
        value = int.from_bytes(match.group(1), "little")
        out.append(("e8", f"0x{value:04x}", lo + match.start()))
    for match in st.ID_E9_RE.finditer(window):
        value = int.from_bytes(match.group(1), "little")
        out.append(("e9", f"0x{value:04x}", lo + match.start()))
    for match in pv.AP_TOKEN_RE.finditer(window):
        out.append(("ap", match.group().decode("ascii"), lo + match.start()))
    return out


def nearest_offset(sorted_offsets, offset):
    """Distance from ``offset`` to the nearest value in a sorted list, or None."""
    if not sorted_offsets:
        return None
    pos = bisect.bisect_left(sorted_offsets, offset)
    best = None
    for k in (pos - 1, pos):
        if 0 <= k < len(sorted_offsets):
            distance = abs(sorted_offsets[k] - offset)
            if best is None or distance < best:
                best = distance
    return best


# --------------------------------------------------------------------------
# poses


def quaternion_angle(a, b):
    """Rotation angle in degrees between two ``[qw, qx, qy, qz]`` quaternions."""
    dot = abs(sum(x * y for x, y in zip(a, b)))
    dot = min(1.0, max(-1.0, dot))
    return math.degrees(2.0 * math.acos(dot))


def pose_summary(walk):
    """Distinct poses and pairwise placement distances of one product."""
    placed = [inst for inst in walk if inst.get("transform")]
    translations = {tuple(inst["transform"][:3]) for inst in placed}
    rotations = {tuple(inst["transform"][3:]) for inst in placed}
    distances = []
    angles = []
    if len(placed) <= 64:
        for a, b in itertools.combinations(placed, 2):
            distance = math.dist(a["transform"][:3], b["transform"][:3])
            if distance > 1e-9 and distance not in distances:
                distances.append(distance)
            angle = quaternion_angle(a["transform"][3:], b["transform"][3:])
            if angle > 1e-6 and all(abs(angle - x) > 1e-6 for x in angles):
                angles.append(angle)
    return {
        "instances": len(walk),
        "placed": len(placed),
        "distinct_translations": len(translations),
        "distinct_rotations": len(rotations),
        "distances": distances,
        "angles": angles,
    }


def match_distance(value, distances, rel_tol=1e-6):
    """``(distance, relative_error)`` of the closest match, or ``None``."""
    best = None
    for distance in distances:
        error = abs(abs(value) - distance) / max(distance, 1e-12)
        if error <= rel_tol and (best is None or error < best[1]):
            best = (distance, error)
    return best


# --------------------------------------------------------------------------
# hypothesis accumulator


class Hypotheses:
    """Named (tested, hits, control_tested, control_hits) counters."""

    def __init__(self):
        self.rows = collections.OrderedDict()

    def add(self, name, tested=0, hits=0, control_tested=0, control_hits=0):
        row = self.rows.setdefault(
            name, {"tested": 0, "hits": 0, "control_tested": 0, "control_hits": 0}
        )
        row["tested"] += tested
        row["hits"] += hits
        row["control_tested"] += control_tested
        row["control_hits"] += control_hits

    def rows_with_labels(self, controls, labels):
        out = []
        for name in controls:
            row = self.rows.get(
                name,
                {"tested": 0, "hits": 0, "control_tested": 0, "control_hits": 0},
            )
            tested = row["tested"]
            control_tested = row["control_tested"]
            out.append({
                "hypothesis": name,
                "tested": tested,
                "hits": row["hits"],
                "control_tested": control_tested,
                "control_hits": row["control_hits"],
                "control_kind": controls.get(name, ""),
                "rate": f"{row['hits'] / tested:.6f}" if tested else "",
                "control_rate": (
                    f"{row['control_hits'] / control_tested:.6f}"
                    if control_tested
                    else ""
                ),
                "label": labels.get(name, ""),
            })
        return out


#: Hypothesis -> (control description, label).  Labels: confirmed = measured
#: law at the ticket bar (>= 30 constraints, >= 5 products, hits well above
#: control); candidate = measured lift below the bar; negative = no lift.
HYPOTHESES = collections.OrderedDict([
    (
        "operand-paths-precede-constraint",
        ("random pool position, same product", "candidate"),
    ),
    (
        "constraint-record-references-geometry-element",
        ("random file offset, same radius", "negative"),
    ),
    (
        "constraint-record-references-two-instances",
        ("random file offset, same radius", "candidate"),
    ),
    (
        "geometry-element-refs-near-constraint-refs",
        ("random file offset, same radius", "confirmed"),
    ),
    (
        "e8-e9-u16-is-pool-index",
        ("uniform u16 null", "candidate"),
    ),
    (
        "e8-e9-u16-is-instance-name-index",
        ("random pool index, same product", "negative"),
    ),
    (
        "geometry-path-names-instance",
        ("uniform dictionary null", "negative"),
    ),
    (
        "ap-window-lies-inside-mz-id",
        ("uniform over [A-P] characters", "confirmed"),
    ),
    (
        "operand-paths-share-document",
        ("random adjacent path pair, same product", "negative"),
    ),
])


# --------------------------------------------------------------------------
# per-product scan


def scan_product(data, row):
    """All measurements of one dev product (bounded, no context retained)."""
    sha16 = row["sha16"]
    items = pool_items(data)
    if not items:
        return [], None
    texts = [text for _o, _l, text in items]
    n_items = len(texts)
    item_offsets = [offset for offset, _l, _t in items]
    try:
        walk = fa.read_product_structure(data)["instances"]
    except Exception:  # noqa: BLE001 - a corpus file may be malformed
        walk = []
    instance_names = {inst["instance_name"] for inst in walk}
    families = []
    for text in texts:
        if pv.constraint_type(text):
            families.append("constraint")
        elif text in instance_names:
            families.append("instance")
        elif PATH_RE.match(text):
            families.append("path")
        elif text in GEOMETRY_NAMES:
            families.append("geometry")
        else:
            families.append("other")
    path_mz_cache = {}
    for index, text in enumerate(texts):
        if families[index] == "path":
            path_mz_cache[index] = path_mz(text)

    refs = u32_name_refs(data, n_items)
    refs_by_target = collections.defaultdict(list)
    for offset, target in refs:
        refs_by_target[target].append(offset)
    constraint_ref_offsets = sorted(
        offset for offset, target in refs if families[target] == "constraint"
    )
    geometry_ref_offsets = sorted(
        offset for offset, target in refs if families[target] == "geometry"
    )
    instance_ref_offsets = sorted(
        offset for offset, target in refs if families[target] == "instance"
    )
    path_ref_offsets = sorted(
        offset for offset, target in refs if families[target] == "path"
    )

    poses = pose_summary(walk)
    rng = random.Random(f"{sha16}:constraint-targets")
    hyp = Hypotheses()

    # ---- operand paths in the pool: constraint vs random position ---------
    constraint_indexes = [
        index for index, family in enumerate(families) if family == "constraint"
    ]
    for index in constraint_indexes:
        k = 0
        cursor = index - 1
        while cursor >= 0 and families[cursor] == "path":
            k += 1
            cursor -= 1
        hyp.add(
            "operand-paths-precede-constraint",
            tested=1,
            hits=1 if k == 2 else 0,
        )
    for _ in constraint_indexes:
        position = rng.randrange(n_items)
        k = 0
        cursor = position - 1
        while cursor >= 0 and families[cursor] == "path":
            k += 1
            cursor -= 1
        hyp.add(
            "operand-paths-precede-constraint",
            control_tested=1,
            control_hits=1 if k == 2 else 0,
        )

    # target offset -> pool index (one ref offset may repeat; map first)
    refs_by_target_index = {}
    for offset, target in refs:
        refs_by_target_index.setdefault(offset, target)

    per_constraint = []
    for index in constraint_indexes:
        name = texts[index]
        kind = pv.constraint_type(name)
        record_refs = sorted(refs_by_target.get(index, []))
        windows = [("ref", offset) for offset in record_refs]
        if item_offsets:
            windows.append(("name", item_offsets[index]))
        geom_names = set()
        instance_ref_names = set()
        for offset in record_refs:
            for target_offset in geometry_ref_offsets:
                if abs(target_offset - offset) <= REF_RADIUS:
                    geom_names.add(texts[refs_by_target_index[target_offset]])
            for target_offset in instance_ref_offsets:
                if abs(target_offset - offset) <= REF_RADIUS:
                    instance_ref_names.add(texts[refs_by_target_index[target_offset]])
        if record_refs:
            offset = rng.randrange(len(data))
            random_geom = {
                texts[refs_by_target_index[target_offset]]
                for target_offset in geometry_ref_offsets
                if abs(target_offset - offset) <= REF_RADIUS
            }
            random_instances = {
                texts[refs_by_target_index[target_offset]]
                for target_offset in instance_ref_offsets
                if abs(target_offset - offset) <= REF_RADIUS
            }
            hyp.add(
                "constraint-record-references-geometry-element",
                tested=1,
                hits=1 if geom_names else 0,
                control_tested=1,
                control_hits=1 if random_geom else 0,
            )
            hyp.add(
                "constraint-record-references-two-instances",
                tested=1,
                hits=1 if len(instance_ref_names) >= 2 else 0,
                control_tested=1,
                control_hits=1 if len(random_instances) >= 2 else 0,
            )
        # operand paths: the two consecutive path items before the constraint
        operand_indexes = []
        cursor = index - 1
        while cursor >= 0 and families[cursor] == "path" and len(operand_indexes) < 2:
            operand_indexes.append(cursor)
            cursor -= 1
        def operand_mz(position):
            """The decoded MZ of a path item, or None when it has no document."""
            parsed = path_mz_cache.get(position)
            if not parsed or not parsed[1] or not parsed[1]["doc"]:
                return None
            return parsed[1]

        operand1 = operand_mz(operand_indexes[0]) if operand_indexes else None
        operand2 = operand_mz(operand_indexes[1]) if len(operand_indexes) > 1 else None
        same_doc = (
            "yes"
            if operand1 and operand2 and operand1["doc"] == operand2["doc"]
            else "no"
            if operand1 and operand2
            else ""
        )
        if operand1 and operand2:
            hyp.add(
                "operand-paths-share-document",
                tested=1,
                hits=1 if same_doc == "yes" else 0,
            )
            adjacent = [
                position
                for position in range(len(families) - 1)
                if families[position] == "path" and families[position + 1] == "path"
            ]
            if adjacent:
                position = rng.choice(adjacent)
                a = path_mz_cache[position][1]
                b = path_mz_cache[position + 1][1]
                if a and b and a["doc"] and b["doc"]:
                    hyp.add(
                        "operand-paths-share-document",
                        control_tested=1,
                        control_hits=1 if a["doc"] == b["doc"] else 0,
                    )

        # id tokens in the name and record windows
        id_hits = []
        for window_kind, offset in windows:
            if window_kind == "ref":
                lo = max(0, offset - ID_RADIUS)
                hi = min(len(data), offset + ID_RADIUS)
            else:
                start = offset + 1
                lo = max(0, start - ID_RADIUS)
                hi = min(len(data), start + len(name) + ID_RADIUS)
            id_hits.extend(id_tokens(data, lo, hi))
        unique_ids = sorted({(kind, value) for kind, value, _pos in id_hits})
        e8_ids = sorted({value for kind, value in unique_ids if kind == "e8"})
        e9_ids = sorted({value for kind, value in unique_ids if kind == "e9"})
        ap_windows = sorted({value for kind, value in unique_ids if kind == "ap"})

        e6_value = None
        if item_offsets:
            end = item_offsets[index] + 1 + len(name)
            site = st.find_value(data, end, window=ID_RADIUS)
            if site:
                e6_value = site[2]

        resolution = "none"
        if len(instance_ref_names) >= 2:
            resolution = "instance-pair"
        elif geom_names:
            resolution = "geometry-only"

        per_constraint.append({
            "sha16": sha16,
            "path": row["path"],
            "constraint_name": name,
            "constraint_type": kind,
            "pool_index": index,
            "pool_items": n_items,
            "paths_before": len(operand_indexes),
            "operand1_id": operand_indexes[0] if operand_indexes else "",
            "operand1_doc": operand1["doc"] if operand1 else "",
            "operand1_shape": operand1["shape"] if operand1 else "",
            "operand1_lead": operand1["lead"] if operand1 else "",
            "operand2_id": operand_indexes[1] if len(operand_indexes) > 1 else "",
            "operand2_doc": operand2["doc"] if operand2 else "",
            "operand2_shape": operand2["shape"] if operand2 else "",
            "operand2_lead": operand2["lead"] if operand2 else "",
            "operands_same_doc": same_doc,
            "record_refs": len(record_refs),
            "geom_refs": len(geom_names),
            "geom_names": ";".join(sorted(geom_names)),
            "instance_refs": len(instance_ref_names),
            "instance_names": ";".join(sorted(instance_ref_names)),
            "e8_ids": ",".join(e8_ids),
            "e9_ids": ",".join(e9_ids),
            "ap_windows": len(ap_windows),
            "e6_value": "" if e6_value is None else f"{e6_value:.12g}",
            "placement_distances": len(poses["distances"]),
            "distinct_translations": poses["distinct_translations"],
            "distinct_rotations": poses["distinct_rotations"],
            "resolution": resolution,
        })

    # ---- geometry-element refs near constraint refs (count level) --------
    # Unlike the per-constraint binary test above, this measures the whole
    # population of geometry-name references: how many sit within
    # REF_RADIUS of any constraint record reference, against the same
    # count of random offsets.
    if geometry_ref_offsets:
        hits = 0
        for offset in geometry_ref_offsets:
            distance = nearest_offset(constraint_ref_offsets, offset)
            if distance is not None and distance <= REF_RADIUS:
                hits += 1
        control_hits = 0
        for _offset in geometry_ref_offsets:
            random_offset = rng.randrange(len(data))
            distance = nearest_offset(constraint_ref_offsets, random_offset)
            if distance is not None and distance <= REF_RADIUS:
                control_hits += 1
        hyp.add(
            "geometry-element-refs-near-constraint-refs",
            tested=len(geometry_ref_offsets),
            hits=hits,
            control_tested=len(geometry_ref_offsets),
            control_hits=control_hits,
        )

    # ---- e8/e9 as pool indexes -------------------------------------------
    e8e9 = [
        (kind, int(value, 16))
        for kind, value, _pos in id_tokens(data, 0, len(data))
        if kind in ("e8", "e9")
    ]
    for _kind, value in e8e9:
        hyp.add(
            "e8-e9-u16-is-pool-index",
            tested=1,
            hits=1 if value < n_items else 0,
            control_tested=1,
            control_hits=1 if rng.randrange(65536) < n_items else 0,
        )
        if value >= n_items:
            continue
        target = texts[value]
        hyp.add(
            "e8-e9-u16-is-instance-name-index",
            tested=1,
            hits=1 if target in instance_names else 0,
        )
        random_target = texts[rng.randrange(n_items)]
        hyp.add(
            "e8-e9-u16-is-instance-name-index",
            control_tested=1,
            control_hits=1 if random_target in instance_names else 0,
        )

    # ---- geometry path names an instance ---------------------------------
    path_indexes = [index for index, family in enumerate(families) if family == "path"]
    for index in path_indexes:
        components, mz = path_mz_cache[index]
        representation = components[1]
        hyp.add(
            "geometry-path-names-instance",
            tested=1,
            hits=1 if representation in instance_names else 0,
        )
        hyp.add(
            "geometry-path-names-instance",
            control_tested=1,
            control_hits=1 if texts[rng.randrange(n_items)] in instance_names else 0,
        )

    # ---- AP window inside MZ id ------------------------------------------
    # Every 20-nibble window of the pool texts is classified by whether its
    # text is a geometry path.  The control is the uniform-position null over
    # the whole file: a random [A-P] byte lands inside a path id with
    # probability (path id bytes) / ([A-P] bytes in the file).
    ap_total = 0
    ap_in_mz = 0
    path_id_bytes = 0
    for index, text in enumerate(texts):
        windows = AP_WINDOW_RE.findall(text)
        if not windows:
            continue
        ap_total += len(windows)
        if families[index] == "path":
            ap_in_mz += len(windows)
    for index in path_indexes:
        match = PATH_RE.match(texts[index])
        if match:
            path_id_bytes += len(match.group(4))
    ap_bytes_file = len(data) - len(data.translate(None, bytes(range(65, 81))))
    share = path_id_bytes / ap_bytes_file if ap_bytes_file else 0.0
    if ap_total:
        hyp.add(
            "ap-window-lies-inside-mz-id",
            tested=ap_total,
            hits=ap_in_mz,
            control_tested=ap_total,
            control_hits=round(ap_total * share),
        )

    # ---- offset diagnosis rows -------------------------------------------
    offset_rows = []
    for entry in per_constraint:
        if entry["constraint_type"] != "offset":
            continue
        e6_value = float(entry["e6_value"]) if entry["e6_value"] else None
        distances = poses["distances"]
        match = match_distance(e6_value, distances) if e6_value is not None else None
        if not distances:
            verdict = "no-distance-signal"
        elif e6_value is None:
            verdict = "no-numeric-payload"
        elif match:
            verdict = "e6-matches-distance"
        else:
            verdict = "no-match"
        if verdict == "e6-matches-distance":
            diagnosis = "value-confirmed"
        elif verdict == "no-match":
            diagnosis = "value-not-a-distance"
        elif verdict == "no-distance-signal":
            diagnosis = "identity-placements"
        else:
            diagnosis = "no-numeric-payload"
        offset_rows.append({
            "sha16": sha16,
            "path": row["path"],
            "offset_name": entry["constraint_name"],
            "pool_index": entry["pool_index"],
            "record_refs": entry["record_refs"],
            "paths_before": entry["paths_before"],
            "operand1_doc": entry["operand1_doc"],
            "operand1_shape": entry["operand1_shape"],
            "operand2_doc": entry["operand2_doc"],
            "operand2_shape": entry["operand2_shape"],
            "e6_value": entry["e6_value"],
            "n_placement_distances": len(distances),
            "nearest_distance": "" if match is None else f"{match[0]:.12g}",
            "rel_error": "" if match is None else f"{match[1]:.3e}",
            "verdict": verdict,
            "diagnosis": diagnosis,
        })

    return per_constraint, (hyp, offset_rows, poses)


# --------------------------------------------------------------------------
# csv output


def csv_write(path, rows, fieldnames):
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, restval="")
        writer.writeheader()
        writer.writerows(rows)


PER_CONSTRAINT_FIELDS = (
    "sha16", "path", "constraint_name", "constraint_type", "pool_index",
    "pool_items", "paths_before", "operand1_id", "operand1_doc",
    "operand1_shape", "operand1_lead", "operand2_id", "operand2_doc",
    "operand2_shape", "operand2_lead", "operands_same_doc", "record_refs",
    "geom_refs", "geom_names", "instance_refs", "instance_names", "e8_ids",
    "e9_ids", "ap_windows", "e6_value", "placement_distances",
    "distinct_translations", "distinct_rotations", "resolution",
)
HYPOTHESIS_FIELDS = (
    "hypothesis", "tested", "hits", "control_tested", "control_hits",
    "control_kind", "rate", "control_rate", "label",
)
OFFSET_FIELDS = (
    "sha16", "path", "offset_name", "pool_index", "record_refs",
    "paths_before", "operand1_doc", "operand1_shape", "operand2_doc",
    "operand2_shape", "e6_value", "n_placement_distances", "nearest_distance",
    "rel_error", "verdict", "diagnosis",
)


# --------------------------------------------------------------------------
# main


def run(args):
    products = load_products(args.corpus_root)
    if args.anchor:
        products = [p for p in products if p["sha16"] == args.anchor]
        if not products:
            print(f"anchor {args.anchor} not in the dev product manifest", file=sys.stderr)
            return 1
    if args.limit:
        products = products[: args.limit]

    per_constraint = []
    hypotheses = Hypotheses()
    offset_rows = []
    products_with_constraints = 0
    products_with_pose_oracle = 0
    missing = 0
    scanned = 0
    for number, product in enumerate(products, 1):
        if not os.path.exists(product["local"]):
            missing += 1
            continue
        with open(product["local"], "rb") as fh:
            data = fh.read()
        rows, extra = scan_product(data, product)
        scanned += 1
        if rows:
            products_with_constraints += 1
            per_constraint.extend(rows)
            hyp, offsets, poses = extra
            offset_rows.extend(offsets)
            if poses["distinct_translations"] > 1 or poses["distinct_rotations"] > 1:
                products_with_pose_oracle += 1
            for name in HYPOTHESES:
                if name in hyp.rows:
                    hypotheses.add(
                        name,
                        tested=hyp.rows[name]["tested"],
                        hits=hyp.rows[name]["hits"],
                        control_tested=hyp.rows[name]["control_tested"],
                        control_hits=hyp.rows[name]["control_hits"],
                    )
        if number % 50 == 0:
            print(f"  scanned {number}/{len(products)} products", file=sys.stderr)

    os.makedirs(args.out_dir, exist_ok=True)
    prefix = os.path.join(args.out_dir, "constraint-targets-")
    csv_write(prefix + "per-constraint.csv", per_constraint, PER_CONSTRAINT_FIELDS)
    hypothesis_rows = hypotheses.rows_with_labels(
        {name: value[0] for name, value in HYPOTHESES.items()},
        {name: value[1] for name, value in HYPOTHESES.items()},
    )
    csv_write(prefix + "hypotheses.csv", hypothesis_rows, HYPOTHESIS_FIELDS)
    csv_write(prefix + "offset-diagnosis.csv", offset_rows, OFFSET_FIELDS)

    resolutions = collections.Counter(row["resolution"] for row in per_constraint)
    types = collections.Counter(row["constraint_type"] for row in per_constraint)
    print(f"dev products scanned: {scanned} (missing {missing})")
    print(f"products with constraints: {products_with_constraints}")
    print(f"constraint occurrences: {len(per_constraint)}  types: {dict(sorted(types.items()))}")
    print(f"resolutions: {dict(sorted(resolutions.items()))}")
    print(f"products with a pose oracle (>= 2 distinct poses): {products_with_pose_oracle}")
    print(f"offset constraints: {len(offset_rows)}")
    for row in hypothesis_rows:
        print(
            f"  {row['hypothesis']}: {row['hits']}/{row['tested']} vs control "
            f"{row['control_hits']}/{row['control_tested']} [{row['label']}]"
        )
    print(f"data: {args.out_dir}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--corpus-root",
        default=os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus"),
    )
    ap.add_argument("--out-dir", default=DATA_DIR)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--anchor", default=None, help="sha16 of one dev product")
    args = ap.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
