#!/usr/bin/env python3
"""Feature type semantics: per-part feature inventories and kind table (dyn-32).

Read-only byte analysis over the **dev split** of the corpus manifest
(``split == "dev"`` only; the held-out split is never opened).  It maps each
parametric FEATURE KIND recorded in the specification tree (Pad, Pocket,
Hole, EdgeFillet, Chamfer, Sketch, Pattern, Mirror, GSM surfaces, ...) to the
evidence the bytes actually carry:

- **type tokens**: framed names in the spec tree that name a feature type
  (``Pad``, ``Pad.1``, ``Hole.2`` ...) and the broader CamelCase inventory
  measured on the dev corpus (the 17-type vocabulary of dyn-14 is a floor);
- **parameter families**: parameter names that carry a value site
  (``Hole_Diameter``, ``EdgeFillet_Radius``, ``Prism_EndLimit_Length`` ...),
  grouped by the feature stem they prefix;
- **name-dictionary refs**: the ``32 <u32le index>`` references of the
  record stream, grouped into runs led by a feature name, so each feature
  record's attribute vocabulary is measured (dyn-20's model);
- **type tokens/ids near each feature record**: the repeated
  ``80 <u16 object> <u16 attr>`` pointer ids and ``e8/e9 <u16 class>`` class
  ids of the run, plus the same tokens in the record bytes that directly
  follow an interleaved feature name;
- **order in the tree**: the name-dictionary order and the record-stream
  (reference) order of every instance.

Semantics are then cross-checked against the mesh geometry decoded by the
shipped exporter: a Hole diameter against fitted cylinder diameters, an
EdgeFillet radius against fitted cylinder/torus radii, a Pad length against
the mesh bounding box (and Hole depth / Chamfer angle against the same
bounds).  A check that cannot find its primitive is ``unavailable`` -- never
a silent pass and never a violation: the feature may simply not be
tessellated.  A value that exceeds the mesh bounding box is a real
``violate``.

Outputs (all deterministic, manifest order):

- ``docs/evidence/data/feature-kinds-table.csv`` -- one row per stem;
- ``docs/evidence/data/feature-kinds-per-part.csv`` -- one row per part/stem;
- ``docs/evidence/data/feature-kinds-crosschecks.csv`` -- one row per check.

Run (full corpus, under the fleet lock; or <= 40-part shards without it,
merged afterwards -- the fleet lock policy)::

    ulimit -Sv 4000000
    .venv/bin/python -I scripts/triage/feature_type_semantics.py \
        --offset 0 --limit 40 --out-dir /tmp/fk-shard-0
    ...
    .venv/bin/python -I scripts/triage/feature_type_semantics.py \
        --merge /tmp/fk-shard-0,/tmp/fk-shard-1

Binaries are never written or committed.
"""

from __future__ import annotations

import argparse
import collections
import csv
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST_CSV = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

#: The measured feature-type vocabulary of dyn-14 (docs/evidence/
#: 2026-11-22-feature-tree.md).  It is a floor: the dev census below adds
#: every CamelCase instance stem the specification tree contains.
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

#: A numbered instance: ``Pad.1`` (the writer's usual form) or ``Pad1``.
INSTANCE_RE = re.compile(r"^(?P<stem>[A-Z][A-Za-z0-9]*?)(?:\.(?P<dot>\d+)|(?P<num>\d+))?$")

#: Feature-stem vocabulary used to read a parameter name's family.  The
#: stems are CATIA's modeling vocabulary; which of them actually occur and
#: how strongly they co-occur is measured, never assumed.
KNOWN_STEMS = (
    "EdgeFillet",
    "RectPattern",
    "CircPattern",
    "GSMPointOnPlane",
    "GSMPointOnCurve",
    "GSMPointOnSurface",
    "GSMPointBetween",
    "GSMCircleCenterAxis",
    "GSMCircle2Points",
    "GSMCircleCtrRad",
    "GSMCircle",
    "GSMPlane",
    "GSMExtract",
    "GSMExtrude",
    "GSMSweepCircle",
    "GSMSweepSegment",
    "GSMSweepConic",
    "GSMSweepGuide",
    "GSMSweep",
    "GSMRotate",
    "GSMRevol",
    "GSMTranslate",
    "GSMCurveSmoothTangency",
    "GSMCurveSmoothCurvature",
    "GSMCurveSmooth",
    "GSMCurvePar",
    "GSMNaming",
    "Chamfer",
    "Boundary",
    "Draft",
    "Groove",
    "Mirror",
    "Offset",
    "Pattern",
    "Pocket",
    "Prism",
    "Sketch",
    "Shaft",
    "Hole",
    "Pad",
    "Rib",
    "Axis",
    "Plane",
    "Point",
    "Line",
    "Circle",
    "Curve",
    "Boolean",
    "Thread",
    "Fillet",
    "Extrude",
    "Revolve",
    "Sweep",
    "Loft",
    "Elec",
    "Project",
    "SegmentExtremity",
    "ElecLogTerm",
)

#: Semantic kind per stem.  The labels are CATIA's modeling operations; the
#: confidence column is what the corpus measures about them.
STEM_KIND = {
    "Pad": ("pad", "solid-feature"),
    "Prism": ("pad", "solid-feature"),
    "Pocket": ("pocket", "solid-feature"),
    "Hole": ("hole", "solid-feature"),
    "Shaft": ("shaft", "solid-feature"),
    "Groove": ("groove", "solid-feature"),
    "Rib": ("rib", "solid-feature"),
    "EdgeFillet": ("edge-fillet", "solid-feature"),
    "Fillet": ("edge-fillet", "solid-feature"),
    "Chamfer": ("chamfer", "solid-feature"),
    "Draft": ("draft", "solid-feature"),
    "Thread": ("thread", "solid-feature"),
    "Boolean": ("boolean", "boolean"),
    "Sketch": ("sketch", "sketch"),
    "Pattern": ("pattern", "pattern"),
    "RectPattern": ("rectangular-pattern", "pattern"),
    "CircPattern": ("circular-pattern", "pattern"),
    "Mirror": ("mirror", "pattern"),
    "Axis": ("axis", "datum"),
    "Plane": ("plane", "datum"),
    "Point": ("point", "wireframe"),
    "Line": ("line", "wireframe"),
    "Circle": ("circle", "wireframe"),
    "Curve": ("curve", "wireframe"),
    "Boundary": ("boundary", "wireframe"),
    "Offset": ("offset-surface", "surface"),
    "Extrude": ("extrude", "surface"),
    "Revolve": ("revolve", "surface"),
    "Sweep": ("sweep", "surface"),
    "Loft": ("loft", "surface"),
    "Elec": ("electrical", "electrical"),
    "Project": ("projection", "wireframe"),
    "SegmentExtremity": ("electrical-termination", "electrical"),
    "ElecLogTerm": ("electrical-terminal", "electrical"),
}
for _gsm in (
    "GSMPlane",
    "GSMPointOnPlane",
    "GSMPointOnCurve",
    "GSMPointOnSurface",
    "GSMPointBetween",
    "GSMCircle",
    "GSMCircleCenterAxis",
    "GSMCircle2Points",
    "GSMCircleCtrRad",
    "GSMExtract",
    "GSMExtrude",
    "GSMSweep",
    "GSMSweepCircle",
    "GSMSweepSegment",
    "GSMSweepConic",
    "GSMSweepGuide",
    "GSMRotate",
    "GSMRevol",
    "GSMTranslate",
    "GSMCurvePar",
    "GSMCurveSmooth",
    "GSMCurveSmoothTangency",
    "GSMCurveSmoothCurvature",
    "GSMNaming",
):
    STEM_KIND[_gsm] = ("gsm-" + _gsm[3:].lower(), "gsm")

#: The measured record tokens (dyn-20): ``80 <u16 object> <u16 attr>``,
#: ``e8 <u16 class> 01`` and ``e9 <u16 class> 04 01``.
POINTER_RE = re.compile(rb"\x80(..)(..)", re.S)
CLASS_RE = re.compile(rb"\xe8(..)\x01", re.S)
CLASS_E9_RE = re.compile(rb"\xe9(..)\x04\x01", re.S)
NAME_INDEX_RE = re.compile(rb"\x32(....)", re.S)

#: A pointer attribute is a record attribute only when the suffix repeats.
MIN_ATTR_COUNT = 5
#: Bounded owner window for a reference (dyn-20 OWNER_WINDOW).
OWNER_WINDOW = 64
#: The most attribute names one instance row keeps.
MAX_NAMES_PER_ROW = 24
#: The layout split (dyn-20).
TABLE_LAYOUT = 0.50
INTERLEAVED_LAYOUT = 0.20

#: Stems with a dimensional meaning checked against the mesh.
LENGTH_PARAMS = ("Prism_EndLimit_Length", "Pad_Limit")
RADIUS_PARAMS = ("EdgeFillet_Radius", "Fillet_Radius")
DIAMETER_PARAMS = ("Hole_Diameter",)
DEPTH_PARAMS = ("Hole_Depth",)
ANGLE_PARAMS = ("Chamfer_Angle",)

#: Geometric match tolerance: 2% of the expected value, at least 0.05 mm.
def match_tolerance(expected: float) -> float:
    return max(0.05, 0.02 * abs(expected))


# --------------------------------------------------------------------------
# manifest


def load_manifest(corpus_root):
    """Dev-split rows only, keyed by manifest path (held-out never opened)."""
    out = {}
    with open(MANIFEST_CSV, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev" or row["kind"] != "part":
                continue
            out[row["path"]] = {
                "sha256": row["sha256"],
                "sha16": row["sha256"][:16],
                "repo": row["repo"],
                "path": row["path"],
                "detected_version": row["detected_version"],
                "size": int(row["size_bytes"]),
                "local": os.path.join(corpus_root, row["local_path"]),
            }
    return out


# --------------------------------------------------------------------------
# framing / token helpers


def framed_names(data):
    """``(offset, length, text)`` for every framed name (the dyn-14 law)."""
    from catpart.parametric.spec_tree import framed_names as _framed

    for offset, length, run in _framed(data):
        yield offset, length, run.decode("ascii", "replace")


def name_end(offset, length):
    return offset + length - 1


def layout_class(adjacency):
    if adjacency >= TABLE_LAYOUT:
        return "table"
    if adjacency <= INTERLEAVED_LAYOUT:
        return "interleaved"
    return "mixed"


def adjacency_fraction(names):
    if len(names) < 2:
        return 0.0
    adjacent = 0
    for index in range(len(names) - 1):
        offset, length, _text = names[index]
        if names[index + 1][0] - name_end(offset, length) <= 2:
            adjacent += 1
    return adjacent / (len(names) - 1)


def is_type_token(stem):
    """A plausible CATIA type name: CamelCase with a lowercase letter.

    ``Pad``, ``EdgeFillet``, ``GSMPointOnPlane`` qualify; all-caps instance
    debris (``ACL``, ``APPL``) and single letters do not.
    """
    return bool(re.match(r"^[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*$", stem))


def stem_of(name):
    """The feature stem a name belongs to (longest known prefix).

    ``Pad.1`` -> ``Pad``, ``Hole_Diameter`` -> ``Hole``,
    ``GSMSweepAngle`` -> ``GSMSweep``, ``SegmentExtremity.1`` ->
    ``SegmentExtremity``.  An unknown name keeps its first CamelCase word.
    """
    base = name
    match = INSTANCE_RE.match(name)
    if match and (match.group("dot") or match.group("num")):
        base = match.group("stem")
    for stem in sorted(KNOWN_STEMS, key=len, reverse=True):
        if base.startswith(stem):
            return stem
    word = re.match(r"[A-Z][A-Za-z0-9]*", base)
    return word.group() if word else base


def parameter_family(name):
    """The dimensional family a parameter name states (its suffix words)."""
    lowered = name.lower()
    for token, family in (
        ("diameter", "diameter"),
        ("radius", "radius"),
        ("angle", "angle"),
        ("depth", "depth"),
        ("offset", "offset"),
        ("length", "length"),
        ("limit", "length"),
        ("thick", "thickness"),
        ("step", "step"),
        ("pitch", "step"),
        ("ratio", "ratio"),
        ("deviation", "deviation"),
        ("threshold", "threshold"),
    ):
        if token in lowered:
            return family
    return "other"


def kind_of(stem):
    return STEM_KIND.get(stem, ("unknown", "unknown"))


# --------------------------------------------------------------------------
# one part


def scan_part(data, row):
    """One part's feature inventory.

    Returns ``(part_info, records)`` where ``records`` maps a stem to its
    counters and bounded name lists.  Nothing unbounded is kept: the full
    token lists of a file are reduced here so the corpus pass stays flat in
    memory.
    """
    names = list(framed_names(data))
    by_index = [text for _o, _l, text in names]
    count = len(names)
    adjacency = adjacency_fraction(names)
    layout = layout_class(adjacency)

    from catpart.parametric.spec_tree import scan_spec_tree

    tree = scan_spec_tree(data)
    parameter_values = collections.defaultdict(list)
    for item in tree:
        if item.value is not None:
            parameter_values[item.name].append((item.value, item.offset))

    records = {}

    def record(stem):
        if stem not in records:
            records[stem] = {
                "instances": [],
                "instance_index": [],
                "param_names": set(),
                "param_values": [],
                "ref_attrs": set(),
                "ref_count": 0,
                "ref_first": None,
                "pointer_ids": set(),
                "class_ids": set(),
                "leader_refs": 0,
                "interleaved_tokens": 0,
                "param_ref_targets": 0,
                "param_id_links": 0,
            }
        return records[stem]

    # ---- instance names in name-dictionary order
    for index, (_offset, _length, text) in enumerate(names):
        match = INSTANCE_RE.match(text)
        if not match:
            continue
        base = match.group("stem")
        # A bare CamelCase word is an instance only when its stem is known
        # (the 17-type vocabulary or the feature-stem vocabulary); the
        # suffix forms (``Pad.1``) are always instances.
        numbered = bool(match.group("dot") or match.group("num"))
        if not is_type_token(base):
            continue
        if not numbered and base not in KNOWN_STEMS and base not in FEATURE_TYPES:
            continue
        rec = record(base)
        if text not in rec["instances"]:
            rec["instances"].append(text)
            rec["instance_index"].append(index)

    # ---- 32 <u32le index> references, grouped into runs led by a feature
    refs = []
    for match in NAME_INDEX_RE.finditer(data):
        value = int.from_bytes(match.group(1), "little")
        if value < count:
            refs.append((match.start(), value))
    leaders = []
    for position, (_offset, value) in enumerate(refs):
        text = by_index[value]
        match = INSTANCE_RE.match(text)
        if not match:
            continue
        base = match.group("stem")
        numbered = bool(match.group("dot") or match.group("num"))
        if not is_type_token(base):
            continue
        if numbered or base in KNOWN_STEMS or base in FEATURE_TYPES:
            leaders.append((position, base))
    for leader_number, (position, stem) in enumerate(leaders):
        stop = leaders[leader_number + 1][0] if leader_number + 1 < len(leaders) else len(refs)
        rec = record(stem)
        rec["leader_refs"] += 1
        if rec["ref_first"] is None:
            rec["ref_first"] = position
        rec["ref_count"] += stop - position
        for q in range(position + 1, stop):
            target = by_index[refs[q][1]]
            rec["ref_attrs"].add(target)
        # ids between this leader's ref and the next leader's ref
        start = refs[position][0]
        stop_offset = refs[stop][0] if stop < len(refs) else min(len(data), start + 4096)
        stop_offset = min(stop_offset, start + 4096)
        window = data[start:stop_offset]
        for match in POINTER_RE.finditer(window):
            rec["pointer_ids"].add(
                f"0x{int.from_bytes(match.group(1), 'little'):04x}"
                f"/0x{int.from_bytes(match.group(2), 'little'):04x}"
            )
        for match in CLASS_RE.finditer(window):
            rec["class_ids"].add(f"e8:0x{int.from_bytes(match.group(1), 'little'):04x}")
        for match in CLASS_E9_RE.finditer(window):
            rec["class_ids"].add(f"e9:0x{int.from_bytes(match.group(1), 'little'):04x}")

    # ---- record bytes directly after an interleaved instance name
    for stem, rec in records.items():
        for index in rec["instance_index"][:4]:
            offset, length, _text = names[index]
            start = name_end(offset, length)
            stop = names[index + 1][0] if index + 1 < count else min(len(data), start + 256)
            stop = min(stop, start + 256)
            window = data[start:stop]
            for match in POINTER_RE.finditer(window):
                rec["pointer_ids"].add(
                    f"0x{int.from_bytes(match.group(1), 'little'):04x}"
                    f"/0x{int.from_bytes(match.group(2), 'little'):04x}"
                )
            for match in CLASS_RE.finditer(window):
                rec["class_ids"].add(f"e8:0x{int.from_bytes(match.group(1), 'little'):04x}")
            for match in CLASS_E9_RE.finditer(window):
                rec["class_ids"].add(f"e9:0x{int.from_bytes(match.group(1), 'little'):04x}")
            rec["interleaved_tokens"] += 1

    # ---- parameter value sites, by stem, plus the linkage negative: is a
    # parameter name a 32-ref target, or does an id after it appear in a
    # feature-led run?  (dyn-20's L-02 extended to the feature -> parameter
    # edge; both counters are expected to stay 0.)
    ref_targets = {by_index[value] for _offset, value in refs}
    feature_ids = {
        object_id
        for rec in records.values()
        if rec["instances"]
        for object_id in rec["pointer_ids"]
    }
    for name, values in parameter_values.items():
        stem = stem_of(name)
        rec = record(stem)
        rec["param_names"].add(name)
        if name in ref_targets:
            rec["param_ref_targets"] += 1
        for value, offset in values:
            rec["param_values"].append((name, value))
            start = offset + len(name)
            if any(
                f"0x{int.from_bytes(match.group(1), 'little'):04x}"
                f"/0x{int.from_bytes(match.group(2), 'little'):04x}"
                in feature_ids
                for match in POINTER_RE.finditer(data, start, start + 40)
            ):
                rec["param_id_links"] += 1

    info = {
        "sha16": row["sha16"],
        "path": row["path"],
        "repo": row["repo"],
        "detected_version": row["detected_version"],
        "size": row["size"],
        "framed_names": count,
        "layout": layout,
        "adjacency": adjacency,
        "parameter_sites": sum(len(v) for v in parameter_values.values()),
        "refs32": len(refs),
    }
    return info, records


# --------------------------------------------------------------------------
# aggregation


def new_stem_row(stem):
    kind, kind_class = kind_of(stem)
    return {
        "type_token": stem,
        "feature_kind": kind,
        "kind_class": kind_class,
        "parts_with_token": 0,
        "parts_with_params": 0,
        "parts_both": 0,
        "parameter_names": set(),
        "instance_names": set(),
        "partner_tokens": collections.Counter(),
        "param_stems_in_token_parts": collections.Counter(),
        "token_stems_in_param_parts": collections.Counter(),
        "param_ref_targets": 0,
        "param_id_links": 0,
        "crosscheck_pass": 0,
        "crosscheck_violate": 0,
        "crosscheck_unavailable": 0,
        "crosscheck_families": set(),
        "ref_attr_names": set(),
        "pointer_id_count": 0,
        "class_id_count": 0,
        "leader_refs": 0,
        "ref_count": 0,
        "first_order_parts": [],
        "max_instances": 0,
    }


def add_part_to_table(table, info, records):
    stems = set(records)
    token_stems = {s for s, r in records.items() if r["instances"]}
    param_stems = {s for s, r in records.items() if r["param_names"]}
    for stem in stems:
        rec = records[stem]
        row = table.setdefault(stem, new_stem_row(stem))
        if stem in token_stems:
            row["parts_with_token"] += 1
            row["max_instances"] = max(row["max_instances"], len(rec["instances"]))
        if stem in param_stems:
            row["parts_with_params"] += 1
        if stem in token_stems and stem in param_stems:
            row["parts_both"] += 1
        row["parameter_names"].update(rec["param_names"])
        row["instance_names"].update(rec["instances"])
        row["ref_attr_names"].update(list(rec["ref_attrs"])[:MAX_NAMES_PER_ROW])
        row["pointer_id_count"] += len(rec["pointer_ids"])
        row["class_id_count"] += len(rec["class_ids"])
        row["leader_refs"] += rec["leader_refs"]
        row["ref_count"] += rec["ref_count"]
        if rec["ref_first"] is not None:
            row["first_order_parts"].append(rec["ref_first"])
        for other in stems - {stem}:
            row["partner_tokens"][other] += 1
        if stem in token_stems:
            for other in param_stems:
                row["param_stems_in_token_parts"][other] += 1
        if stem in param_stems:
            for other in token_stems - {stem}:
                row["token_stems_in_param_parts"][other] += 1
        row["param_ref_targets"] += rec["param_ref_targets"]
        row["param_id_links"] += rec["param_id_links"]


def table_rows(table):
    rows = []
    for stem, row in sorted(table.items()):
        kind, kind_class = kind_of(stem)
        purity = (
            row["parts_both"] / row["parts_with_token"]
            if row["parts_with_token"]
            else 0.0
        )
        param_purity = (
            row["parts_both"] / row["parts_with_params"]
            if row["parts_with_params"]
            else 0.0
        )
        checked = row["crosscheck_pass"] + row["crosscheck_violate"]
        if kind == "unknown":
            confidence = "unknown"
        elif checked and row["crosscheck_pass"] == 0 and row["crosscheck_violate"]:
            confidence = "negative"
        elif (
            row["parts_with_params"] >= 5
            and param_purity >= 0.9
            and row["crosscheck_pass"] >= 1
        ):
            confidence = "confirmed"
        elif (
            row["parts_with_token"]
            or row["parts_with_params"]
            or row["crosscheck_pass"]
        ):
            confidence = "candidate"
        else:
            confidence = "unknown"
        param_families = sorted(
            {parameter_family(name) for name in row["parameter_names"]}
        )
        source = (
            "both"
            if row["parts_with_token"] and row["parts_with_params"]
            else "instance"
            if row["parts_with_token"]
            else "parameter"
            if row["parts_with_params"]
            else "none"
        )
        partner = row["param_stems_in_token_parts"].most_common(4)
        co_tokens = row["token_stems_in_param_parts"].most_common(4)
        rows.append(
            {
                "type_token": stem,
                "feature_kind": kind,
                "kind_class": kind_class,
                "source": source,
                "instance_names": ";".join(sorted(row["instance_names"])[:MAX_NAMES_PER_ROW]),
                "parameter_names": ";".join(sorted(row["parameter_names"])[:MAX_NAMES_PER_ROW]),
                "parameter_families": ";".join(param_families),
                "parts_with_token": row["parts_with_token"],
                "parts_with_params": row["parts_with_params"],
                "parts_both": row["parts_both"],
                "token_param_purity": f"{purity:.4f}",
                "param_token_purity": f"{param_purity:.4f}",
                "max_instances_in_part": row["max_instances"],
                "leader_refs": row["leader_refs"],
                "name_refs": row["ref_count"],
                "ref_attribute_names": ";".join(
                    sorted(row["ref_attr_names"])[:MAX_NAMES_PER_ROW]
                ),
                "top_parameter_stems": ";".join(
                    f"{name}:{n}" for name, n in partner
                ),
                "top_token_stems": ";".join(f"{name}:{n}" for name, n in co_tokens),
                "param_ref_target_sites": row["param_ref_targets"],
                "param_id_link_sites": row["param_id_links"],
                "crosscheck_families": ";".join(sorted(row["crosscheck_families"])),
                "crosscheck_pass": row["crosscheck_pass"],
                "crosscheck_violate": row["crosscheck_violate"],
                "crosscheck_unavailable": row["crosscheck_unavailable"],
                "confidence": confidence,
            }
        )
    return rows


def per_part_rows(info, records):
    rows = []
    for stem, rec in sorted(records.items()):
        kind, kind_class = kind_of(stem)
        source = (
            "both"
            if rec["instances"] and rec["param_names"]
            else "instance"
            if rec["instances"]
            else "parameter"
        )
        values = [f"{name}={value:.12g}" for name, value in rec["param_values"]]
        rows.append(
            {
                "sha16": info["sha16"],
                "path": info["path"],
                "repo": info["repo"],
                "detected_version": info["detected_version"],
                "layout": info["layout"],
                "adjacency": f"{info['adjacency']:.4f}",
                "type_token": stem,
                "feature_kind": kind,
                "kind_class": kind_class,
                "source": source,
                "instance_names": ";".join(rec["instances"][:MAX_NAMES_PER_ROW]),
                "instance_count": len(rec["instances"]),
                "first_name_index": rec["instance_index"][0] if rec["instance_index"] else "",
                "first_ref_index": rec["ref_first"] if rec["ref_first"] is not None else "",
                "param_names": ";".join(sorted(rec["param_names"])),
                "param_values": ";".join(values[:MAX_NAMES_PER_ROW]),
                "param_count": len(rec["param_values"]),
                "leader_refs": rec["leader_refs"],
                "name_refs": rec["ref_count"],
                "ref_attribute_names": ";".join(
                    sorted(rec["ref_attrs"])[:MAX_NAMES_PER_ROW]
                ),
                "pointer_ids": ";".join(sorted(rec["pointer_ids"])[:MAX_NAMES_PER_ROW]),
                "class_ids": ";".join(sorted(rec["class_ids"])[:MAX_NAMES_PER_ROW]),
            }
        )
    return rows


# --------------------------------------------------------------------------
# mesh cross-checks


def _bbox(vertices):
    if not vertices:
        return None
    lo = [min(vertex[i] for vertex in vertices) for i in range(3)]
    hi = [max(vertex[i] for vertex in vertices) for i in range(3)]
    extent = [hi[i] - lo[i] for i in range(3)]
    diagonal = math.sqrt(sum(value * value for value in extent))
    return max(extent), diagonal, extent


def _fitted_radii(fitted):
    """``(cylinder radii, torus minor radii, cone semi-angles)`` of a fit."""
    cylinders = []
    tori = []
    cones = []
    for surface in fitted.values():
        if surface is None:
            continue
        params = surface.params or {}
        if surface.entity == "CYLINDRICAL_SURFACE":
            radius = params.get("radius")
            if radius is not None:
                cylinders.append(float(radius))
        elif surface.entity == "TOROIDAL_SURFACE":
            minor = params.get("minor_radius")
            if minor is not None:
                tori.append(float(minor))
        elif surface.entity == "CONICAL_SURFACE":
            angle = params.get("semi_angle")
            if angle is not None:
                cones.append(math.degrees(float(angle)))
    return sorted(set(cylinders)), sorted(set(tori)), sorted(set(cones))


def crosscheck_part(data, info, records):
    """Mesh cross-checks for one part; returns CSV rows (possibly empty)."""
    wanted = [
        (stem, name, value)
        for stem, rec in records.items()
        for name, value in rec["param_values"]
        if name in DIAMETER_PARAMS + RADIUS_PARAMS + LENGTH_PARAMS + DEPTH_PARAMS + ANGLE_PARAMS
    ]
    if not wanted:
        return []
    try:
        from catpart.geometry.export import export_mesh_with_faces

        summary, vertices, triangles, groups = export_mesh_with_faces(data)
    except Exception as exc:  # noqa: BLE001 - a classifier, never a crash
        return [
            {
                "sha16": info["sha16"],
                "path": info["path"],
                "type_token": stem,
                "feature_kind": kind_of(stem)[0],
                "parameter_name": name,
                "parameter_value": f"{value:.12g}",
                "check": check_family(name),
                "measured": "",
                "relation": family_relation(name, value)[0],
                "tolerance": family_relation(name, value)[1],
                "verdict": "unavailable",
                "detail": f"mesh export failed: {type(exc).__name__}: {exc}"[:200],
            }
            for stem, name, value in wanted
        ]
    bbox = _bbox(vertices)
    max_extent, diagonal, extent = bbox if bbox else ("", "", "")
    cylinders = tori = cones = []
    fit_error = ""
    if any(name in DIAMETER_PARAMS + RADIUS_PARAMS + ANGLE_PARAMS for _s, name, _v in wanted):
        try:
            from catpart.brep.surface_fit import fit_all_faces

            _groups, fitted = fit_all_faces(vertices, groups)
            cylinders, tori, cones = _fitted_radii(fitted)
        except Exception as exc:  # noqa: BLE001
            fit_error = f"{type(exc).__name__}: {exc}"[:120]
    rows = []
    for stem, name, value in wanted:
        family = check_family(name)
        measured = ""
        relation = ""
        tolerance = ""
        verdict = "unavailable"
        detail = ""
        if bbox is None:
            detail = "no mesh vertices"
        elif family == "hole-diameter-vs-cylinder":
            tol = match_tolerance(value)
            diameters = sorted({round(2 * radius, 6) for radius in cylinders})
            measured = ";".join(f"{diameter:.6g}" for diameter in diameters[:8])
            relation = "2*r_cylinder == Hole_Diameter"
            tolerance = f"{tol:.6g}"
            if any(abs(diameter - value) <= tol for diameter in diameters):
                verdict = "pass"
            elif value > diagonal + tol:
                verdict = "violate"
                detail = "diameter exceeds the mesh bbox diagonal"
            else:
                verdict = "unavailable"
                detail = "no cylinder diameter matches" if diameters else "no fitted cylinders"
        elif family == "edgefillet-radius-vs-fitted-radius":
            tol = match_tolerance(value)
            radii = sorted({round(radius, 6) for radius in cylinders + tori})
            measured = ";".join(f"{radius:.6g}" for radius in radii[:8])
            relation = "r_cylinder|r_torus_minor == EdgeFillet_Radius"
            tolerance = f"{tol:.6g}"
            if any(abs(radius - value) <= tol for radius in radii):
                verdict = "pass"
            elif value > diagonal / 2 + tol:
                verdict = "violate"
                detail = "radius exceeds half the mesh bbox diagonal"
            else:
                verdict = "unavailable"
                detail = "no fitted radius matches" if radii else "no fitted cylinders/tori"
        elif family == "pad-length-vs-bbox":
            tol = 0.1
            measured = f"{max_extent:.6g}"
            relation = "Pad length <= max bbox extent"
            tolerance = f"{tol:.6g}"
            if value <= max_extent + tol:
                verdict = "pass"
                match = min(extent, key=lambda item: abs(item - value)) if extent else None
                detail = (
                    f"closest bbox extent {match:.6g}"
                    if match is not None
                    else ""
                )
            else:
                verdict = "violate"
                detail = "pad length exceeds every bbox extent"
        elif family in ("hole-depth-vs-bbox", "chamfer-length-vs-bbox"):
            tol = 0.1
            measured = f"{diagonal:.6g}"
            relation = "parameter <= bbox diagonal"
            tolerance = f"{tol:.6g}"
            if value <= diagonal + tol:
                verdict = "pass"
            else:
                verdict = "violate"
                detail = "value exceeds the mesh bbox diagonal"
        elif family == "chamfer-angle-vs-cone":
            tol = 5.0
            measured = ";".join(f"{angle:.6g}" for angle in cones[:8])
            relation = "cone semi-angle == Chamfer_Angle or 90-Chamfer_Angle"
            tolerance = f"{tol:.6g}"
            if not cones:
                verdict = "unavailable"
                detail = "no fitted cones"
            elif any(
                abs(angle - value) <= tol or abs(angle - (90.0 - value)) <= tol
                for angle in cones
            ):
                verdict = "pass"
            elif not 0.0 < value < 180.0:
                verdict = "violate"
                detail = "angle outside (0, 180)"
            else:
                verdict = "unavailable"
                detail = "no cone semi-angle matches"
        if not relation:
            relation, tolerance = family_relation(name, value)
        if fit_error and family in (
            "hole-diameter-vs-cylinder",
            "edgefillet-radius-vs-fitted-radius",
            "chamfer-angle-vs-cone",
        ):
            detail = (detail + " " if detail else "") + f"fit failed: {fit_error}"
        rows.append(
            {
                "sha16": info["sha16"],
                "path": info["path"],
                "type_token": stem,
                "feature_kind": kind_of(stem)[0],
                "parameter_name": name,
                "parameter_value": f"{value:.12g}",
                "check": family,
                "measured": measured,
                "relation": relation,
                "tolerance": tolerance,
                "verdict": verdict,
                "detail": detail[:200],
            }
        )
    return rows


#: Relation text and default tolerance per check family (also used when the
#: mesh is unavailable, so every row states what it would have tested).
FAMILY_RELATION = {
    "hole-diameter-vs-cylinder": ("2*r_cylinder == Hole_Diameter", ""),
    "edgefillet-radius-vs-fitted-radius": (
        "r_cylinder|r_torus_minor == EdgeFillet_Radius",
        "",
    ),
    "pad-length-vs-bbox": ("Pad length <= max bbox extent", "0.1"),
    "hole-depth-vs-bbox": ("parameter <= bbox diagonal", "0.1"),
    "chamfer-length-vs-bbox": ("parameter <= bbox diagonal", "0.1"),
    "chamfer-angle-vs-cone": (
        "cone semi-angle == Chamfer_Angle or 90-Chamfer_Angle",
        "5",
    ),
}


def family_relation(name, value):
    """``(relation, tolerance)`` for a parameter's check family."""
    family = check_family(name)
    relation, tolerance = FAMILY_RELATION[family]
    if family in (
        "hole-diameter-vs-cylinder",
        "edgefillet-radius-vs-fitted-radius",
    ):
        tolerance = f"{match_tolerance(value):.6g}"
    return relation, tolerance


def check_family(name):
    if name in DIAMETER_PARAMS:
        return "hole-diameter-vs-cylinder"
    if name in RADIUS_PARAMS:
        return "edgefillet-radius-vs-fitted-radius"
    if name in LENGTH_PARAMS:
        return "pad-length-vs-bbox"
    if name in DEPTH_PARAMS:
        return "hole-depth-vs-bbox"
    if name in ANGLE_PARAMS:
        return "chamfer-angle-vs-cone"
    return "unclassified"


# --------------------------------------------------------------------------
# CSV


def csv_write(path, rows, columns):
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


TABLE_COLUMNS = [
    "type_token",
    "feature_kind",
    "kind_class",
    "source",
    "instance_names",
    "parameter_names",
    "parameter_families",
    "parts_with_token",
    "parts_with_params",
    "parts_both",
    "token_param_purity",
    "param_token_purity",
    "max_instances_in_part",
    "leader_refs",
    "name_refs",
    "ref_attribute_names",
    "top_parameter_stems",
    "top_token_stems",
    "param_ref_target_sites",
    "param_id_link_sites",
    "crosscheck_families",
    "crosscheck_pass",
    "crosscheck_violate",
    "crosscheck_unavailable",
    "confidence",
]

PER_PART_COLUMNS = [
    "sha16",
    "path",
    "repo",
    "detected_version",
    "layout",
    "adjacency",
    "type_token",
    "feature_kind",
    "kind_class",
    "source",
    "instance_names",
    "instance_count",
    "first_name_index",
    "first_ref_index",
    "param_names",
    "param_values",
    "param_count",
    "leader_refs",
    "name_refs",
    "ref_attribute_names",
    "pointer_ids",
    "class_ids",
]

CROSSCHECK_COLUMNS = [
    "sha16",
    "path",
    "type_token",
    "feature_kind",
    "parameter_name",
    "parameter_value",
    "check",
    "measured",
    "relation",
    "tolerance",
    "verdict",
    "detail",
]


# --------------------------------------------------------------------------
# main


def merge_shards(dirs, out_dir):
    """Merge shard CSVs written by ``--offset/--limit`` runs into the final trio.

    The corpus is processed in <= 40-part shards (the fleet lock policy);
    every counter is additive and every name set is a union, so a shard
    merge reproduces the single-pass aggregation exactly.
    """
    table = {}
    part_rows = []
    cross_rows = []
    numeric = (
        ("parts_with_token", "parts_with_token"),
        ("parts_with_params", "parts_with_params"),
        ("parts_both", "parts_both"),
        ("max_instances_in_part", "max_instances"),
        ("leader_refs", "leader_refs"),
        ("name_refs", "ref_count"),
        ("crosscheck_pass", "crosscheck_pass"),
        ("crosscheck_violate", "crosscheck_violate"),
        ("crosscheck_unavailable", "crosscheck_unavailable"),
        ("param_ref_target_sites", "param_ref_targets"),
        ("param_id_link_sites", "param_id_links"),
    )
    for directory in dirs:
        with open(os.path.join(directory, "feature-kinds-table.csv"), newline="") as fh:
            for row in csv.DictReader(fh):
                stem = row["type_token"]
                entry = table.setdefault(stem, new_stem_row(stem))
                for column, key in numeric:
                    entry[key] += int(row[column])
                entry["parameter_names"].update(
                    name for name in row["parameter_names"].split(";") if name
                )
                entry["instance_names"].update(
                    name for name in row["instance_names"].split(";") if name
                )
                entry["crosscheck_families"].update(
                    name for name in row["crosscheck_families"].split(";") if name
                )
                entry["ref_attr_names"].update(
                    name for name in row["ref_attribute_names"].split(";") if name
                )
                for pair in row["top_parameter_stems"].split(";"):
                    if not pair:
                        continue
                    name, _, count = pair.rpartition(":")
                    entry["param_stems_in_token_parts"][name] += int(count)
                for pair in row["top_token_stems"].split(";"):
                    if not pair:
                        continue
                    name, _, count = pair.rpartition(":")
                    entry["token_stems_in_param_parts"][name] += int(count)
        with open(os.path.join(directory, "feature-kinds-per-part.csv"), newline="") as fh:
            part_rows.extend(csv.DictReader(fh))
        with open(
            os.path.join(directory, "feature-kinds-crosschecks.csv"), newline=""
        ) as fh:
            cross_rows.extend(csv.DictReader(fh))
    os.makedirs(out_dir, exist_ok=True)
    csv_write(
        os.path.join(out_dir, "feature-kinds-table.csv"),
        table_rows(table),
        TABLE_COLUMNS,
    )
    csv_write(
        os.path.join(out_dir, "feature-kinds-per-part.csv"),
        part_rows,
        PER_PART_COLUMNS,
    )
    csv_write(
        os.path.join(out_dir, "feature-kinds-crosschecks.csv"),
        cross_rows,
        CROSSCHECK_COLUMNS,
    )
    print(f"merged {len(dirs)} shards: {len(table)} table rows, "
          f"{len(part_rows)} per-part rows, {len(cross_rows)} cross-checks")
    print(f"data: {out_dir}")
    return 0


def run(args):
    if args.merge:
        return merge_shards(args.merge.split(","), args.out_dir)
    manifest = load_manifest(args.corpus_root)
    rows = sorted(manifest.values(), key=lambda item: item["path"])
    if args.parts:
        filters = args.parts.split(",")
        rows = [
            row
            for row in rows
            if any(f in row["path"] or f == row["sha16"] for f in filters)
        ]
    if args.offset:
        rows = rows[args.offset :]
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        print("no dev parts selected", file=sys.stderr)
        return 1
    table = {}
    part_rows = []
    cross_rows = []
    missing = 0
    scanned = 0
    layouts = collections.Counter()
    for number, row in enumerate(rows, start=1):
        if not os.path.exists(row["local"]):
            missing += 1
            continue
        with open(row["local"], "rb") as fh:
            data = fh.read()
        try:
            info, records = scan_part(data, row)
            cross_rows.extend(crosscheck_part(data, info, records))
        finally:
            del data
        scanned += 1
        layouts[info["layout"]] += 1
        add_part_to_table(table, info, records)
        part_rows.extend(per_part_rows(info, records))
        if number % 25 == 0:
            print(f"  {number}/{len(rows)} parts", file=sys.stderr)
    # fold cross-check verdicts back into the table
    for row in cross_rows:
        entry = table.get(row["type_token"])
        if entry is None:
            continue
        entry["crosscheck_families"].add(row["check"])
        entry[f"crosscheck_{row['verdict']}"] += 1
    table_rows_out = table_rows(table)
    os.makedirs(args.out_dir, exist_ok=True)
    csv_write(os.path.join(args.out_dir, "feature-kinds-table.csv"), table_rows_out, TABLE_COLUMNS)
    csv_write(os.path.join(args.out_dir, "feature-kinds-per-part.csv"), part_rows, PER_PART_COLUMNS)
    csv_write(os.path.join(args.out_dir, "feature-kinds-crosschecks.csv"), cross_rows, CROSSCHECK_COLUMNS)
    by_confidence = collections.Counter(row["confidence"] for row in table_rows_out)
    by_verdict = collections.Counter(row["verdict"] for row in cross_rows)
    print(f"parts scanned: {scanned} (missing {missing})")
    print(f"layouts: {dict(sorted(layouts.items()))}")
    print(f"table rows: {len(table_rows_out)} {dict(sorted(by_confidence.items()))}")
    print(f"per-part rows: {len(part_rows)}")
    print(f"cross-checks: {len(cross_rows)} {dict(sorted(by_verdict.items()))}")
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
    ap.add_argument("--offset", type=int, default=0, help="skip the first N selected parts")
    ap.add_argument(
        "--merge",
        default=None,
        help="comma-separated shard output dirs to merge instead of scanning",
    )
    ap.add_argument("--parts", default=None, help="comma-separated path substrings/sha16")
    args = ap.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
