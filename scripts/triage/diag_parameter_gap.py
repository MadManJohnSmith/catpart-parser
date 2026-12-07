#!/usr/bin/env python3
"""Parameter-coverage gap diagnosis (dyn-43).

The describe evaluation (``docs/evidence/2026-12-07-describe-api.md``) shows
that 26.30% of the seeded dev files populate the ``parameters`` section while
75.54% populate ``features``.  This probe answers the follow-up question over
the **whole dev split** (the held-out split is filtered out before any path is
built and is never opened):

    of the dev parts that carry a spec tree / feature records but no decoded
    parameter values, why?

Every dev part is read once, in manifest order, under the factory limits
(``ulimit -Sv 4000000``, one file at a time, 120 s wall cap per part, no
lock).  For each part it re-measures, with the dyn-14 framing law reused
verbatim (never forked):

- the framed-name census (features, attributes, classes, other),
- the ``fe``-marked parameter-name sites and the value sites the committed
  decoder (``scan_spec_tree``) accepts,
- how many of the dyn-14 parameter-vocabulary names occur as framed names
  and how many of those are ``fe``-marked,
- for every ``fe``-marked name without a value, a bounded grammar probe of
  the record between it and the next framed name: a plausible ``e6`` f64
  beyond the 32-byte decoder window, an ``e6`` payload that reads as f32 /
  integer / zero / non-finite / out-of-envelope, another tag followed by a
  plausible f64, a payload blob (the name is followed by opaque data, not a
  record), or no tag at all,
- a fixed-sample file entropy and the segment entropies (compressed/opaque
  data control),
- the container names present (the "another stream family" hypothesis),
- the detected release marker (the CNEXTINFOS law) and the manifest's
  recorded version (the version x has-parameters matrix),
- the mesh-export status of the dyn-21 oracle file (an independent "the
  part really has geometry" signal).

The classification of one part is the first honest bucket:

- ``has-parameters`` -- the decoder finds at least one value site;
- ``no-feature-records`` -- no feature-instance name at all;
- ``fe-no-value-<variant>`` -- ``fe``-marked parameter names exist but no
  value decodes; ``<variant>`` is the dominant site outcome
  (``beyond-window``, ``encoding-variant``, ``other-tag``, ``blob``,
  ``no-record``);
- ``names-no-inline-record`` -- parameter-vocabulary names are framed but
  never carry the ``fe`` marker (the record family is not inline);
- ``no-parameter-names`` -- neither the marker nor the vocabulary occurs.

Outputs (``docs/evidence/data`` by default): ``parameter-gap-per-part.csv``,
``parameter-gap-classes.csv`` and ``parameter-gap-version-matrix.csv``.
``scripts/triage/check_parameter_gap_csvs.py`` is the gate and
``docs/evidence/2026-12-07-parameter-gap.md`` cites only rows of these files.

Run::

    ulimit -Sv 4000000
    .venv/bin/python -I scripts/triage/diag_parameter_gap.py
    .venv/bin/python -I scripts/triage/diag_parameter_gap.py --limit 40
    .venv/bin/python -I scripts/triage/diag_parameter_gap.py --resume
"""

from __future__ import annotations

import argparse
import collections
import csv
import importlib.util
import math
import os
import signal
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")
VOCAB_CSV = os.path.join(DATA_DIR, "spec-tree-parameter-vocabulary.csv")
ORACLE_FILES_CSV = os.path.join(DATA_DIR, "spec-tree-oracle-files.csv")
PER_PART_NAME = "parameter-gap-per-part.csv"
CLASSES_NAME = "parameter-gap-classes.csv"
VERSION_MATRIX_NAME = "parameter-gap-version-matrix.csv"

DEFAULT_CORPUS = os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus")

#: Wall-clock cap per part (the corpus-run convention).
PART_TIME_CAP = 120.0
#: A name followed by more bytes than this before the next framed name is
#: followed by opaque payload, not by a record (measured: decoded value
#: records have a <= 16-byte prefix before the tag).
BLOB_CAP = 512
#: The committed decoder's value window (``spec_tree.VALUE_WINDOW``).
VALUE_WINDOW = 32
#: How far after the next framed name an ``e6`` value is still looked for
#: (the "the value belongs to a later record" control; attribution is not
#: claimed, only counted).
AFTER_WINDOW = 256
#: Fixed entropy sample: the first MiB, or 16 evenly spaced 64 KiB chunks.
ENTROPY_SAMPLE = 1 << 20
ENTROPY_CHUNK = 1 << 16
#: The value plausibility envelope of the committed decoder.
VALUE_FLOOR = 1e-9
VALUE_CEIL = 1e7
#: Feature types that only a solid-modelling history produces (hypothesis
#: "the part is a dumb/imported solid with no parametric content").
SOLID_DESIGN_TYPES = frozenset(
    {"Pad", "Pocket", "Sketch", "Hole", "EdgeFillet", "Chamfer", "Rib", "Mirror", "Pattern"}
)

#: Site outcomes in classification-priority order (the first present one
#: names an ``fe-no-value`` part; the count order is written to the CSV).
SITE_VARIANTS = (
    "beyond-window",
    "encoding-variant",
    "other-tag",
    "blob",
    "no-record",
)
#: The concrete site kinds that collapse into each variant.
ENCODING_KINDS = frozenset(
    {"f32", "int32", "int64", "zero", "nonfinite", "large", "tiny", "garbage", "short"}
)

#: The camera/view-state parameter names (dyn-14 §4.2/§4.4): a value from
#: this family is a saved view, not a modelling parameter.
CAMERA_NAMES = frozenset({"viewAngle", "focus", "zoom", "CenterMath"})

GAP_CLASSES = (
    "has-parameters",
    "no-feature-records",
    "fe-no-value-walk-exact-beyond-window",
    "fe-no-value-walk-exact-encoding-variant",
    "fe-no-value-walk-exact-other-tag",
    "fe-no-value-blob",
    "fe-no-value-no-record",
    "fe-no-value-mixed",
    "names-no-inline-record",
    "no-parameter-names",
    "timeout",
)

PER_PART_HEADER = (
    "split",
    "sha16",
    "path",
    "repo",
    "size",
    "detected_version",
    "version_window",
    "manifest_version",
    "framed_names",
    "feature_names",
    "attribute_names",
    "class_names",
    "other_names",
    "fe_name_sites",
    "param_value_sites",
    "non_camera_value_sites",
    "vocab_name_hits",
    "vocab_fe_hits",
    "name_runs",
    "max_name_run",
    "vocab_run_hits",
    "gap_class",
    "site_outcomes",
    "example_site",
    "blob_sites",
    "beyond_window_sites",
    "e6_implausible_sites",
    "other_tag_sites",
    "after_next_name_sites",
    "solid_design_features",
    "feature_types",
    "containers",
    "container_count",
    "mesh_export_status",
    "file_entropy",
    "fe_seg_entropy_median",
    "value_prefix_entropy_median",
    "runtime_s",
)

CLASSES_HEADER = (
    "dimension",
    "key",
    "n_parts",
    "n_sites",
    "n_compare_parts",
    "sha16",
    "path",
    "detail",
)

VERSION_MATRIX_HEADER = (
    "detected_version",
    "parts",
    "parts_with_framed_names",
    "parts_with_features",
    "parts_with_parameters",
    "parts_with_non_camera_values",
    "parts_with_features_no_parameters",
    "parameter_part_rate",
    "feature_part_rate",
    "gap_names_no_inline",
    "gap_fe_no_value",
    "gap_no_parameter_names",
)


class PartTimeout(Exception):
    """The per-part wall cap expired."""


def _alarm(_signum, _frame):
    raise PartTimeout()


def load_forensics():
    """Load the sibling ``spec_tree_forensics`` module by path.

    The framing law and the value-site rule are dyn-14's; importing the
    script keeps this probe's site population identical to the committed
    scanner instead of forking it.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spec_tree_forensics.py")
    spec = importlib.util.spec_from_file_location("spec_tree_forensics", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
                    "split": row["split"],
                    "local": os.path.join(corpus_root, row["local_path"]),
                }
            )
    rows.sort(key=lambda row: row["path"])
    return rows


def load_vocabulary():
    """The dyn-14 parameter-name vocabulary (the 151 measured names)."""
    names = set()
    if not os.path.exists(VOCAB_CSV):
        return names
    with open(VOCAB_CSV, newline="") as fh:
        for row in csv.DictReader(fh):
            names.add(row["name"])
    return names


def load_mesh_status():
    """sha16 -> dyn-21 mesh export status ('' when the CSV is absent)."""
    status = {}
    if not os.path.exists(ORACLE_FILES_CSV):
        return status
    with open(ORACLE_FILES_CSV, newline="") as fh:
        for row in csv.DictReader(fh):
            status[row["sha16"]] = row["export_status"]
    return status


def entropy(chunk):
    """Shannon entropy in bits/byte of ``chunk`` (0.0 for empty input)."""
    if not chunk:
        return 0.0
    counts = collections.Counter(chunk)
    total = len(chunk)
    return -sum((count / total) * math.log2(count / total) for count in counts.values())


def sampled_entropy(data):
    """Entropy of a fixed sample: the first MiB, or 16 spread 64 KiB chunks."""
    if len(data) <= ENTROPY_SAMPLE:
        return entropy(data)
    stride = max(1, len(data) // 16)
    sample = bytearray(data[:ENTROPY_CHUNK])
    for index in range(1, 16):
        start = index * stride
        sample += data[start : start + ENTROPY_CHUNK]
    return entropy(bytes(sample))


def _plausible(value):
    return math.isfinite(value) and VALUE_FLOOR < abs(value) < VALUE_CEIL


def _f64(raw):
    return struct.unpack("<d", raw)[0]


def _f32(raw):
    return struct.unpack("<f", raw[:4])[0]


def _int_reading(raw):
    """The first integer reading of ``raw`` inside the envelope, or None."""
    for width in (4, 8):
        if len(raw) < width:
            continue
        for signed in (True, False):
            value = int.from_bytes(raw[:width], "little", signed=signed)
            if 0 < abs(value) < int(VALUE_CEIL):
                return f"i{width * 8}"
    return None


def classify_site(data, name_end, next_name):
    """Bounded grammar probe of one ``fe`` name's record (no value decoded).

    Returns a dict with ``kind`` (one of the measured outcome names),
    ``seg_len``, ``delta`` (offset of the first ``e6`` in the segment, when
    one exists), ``hex`` (the first <= 48 bytes after the name, the
    non-identifying grammar excerpt) and ``after_next`` (an ``e6`` plausible
    f64 within :data:`AFTER_WINDOW` bytes after the next framed name).
    """
    seg = data[name_end:next_name]
    record = {
        "kind": "no-tag",
        "seg_len": len(seg),
        "delta": "",
        "hex": seg[:48].hex(),
        "after_next": False,
    }
    tail = data[next_name : next_name + AFTER_WINDOW]
    pos = tail.find(b"\xe6")
    while pos >= 0:
        raw = tail[pos + 1 : pos + 9]
        if len(raw) == 8 and _plausible(_f64(raw)):
            record["after_next"] = True
            break
        pos = tail.find(b"\xe6", pos + 1)
    if len(seg) > BLOB_CAP:
        record["kind"] = "blob"
        return record
    positions = []
    pos = seg.find(b"\xe6")
    while pos >= 0:
        positions.append(pos)
        pos = seg.find(b"\xe6", pos + 1)
    for pos in positions:
        raw = seg[pos + 1 : pos + 9]
        if len(raw) == 8 and _plausible(_f64(raw)) and pos >= VALUE_WINDOW:
            record.update(kind="beyond-window", delta=pos)
            return record
    if positions:
        pos = positions[0]
        record["delta"] = pos
        raw = seg[pos + 1 : pos + 9]
        if len(raw) < 8:
            record["kind"] = "short"
        else:
            value = _f64(raw)
            if _plausible(value):
                # A plausible value inside the window would be a decoder
                # value; the caller only probes sites the decoder rejected,
                # so this is a bookkeeping inconsistency, kept honest.
                record["kind"] = "value-in-window"
            elif _plausible(_f32(raw)):
                record["kind"] = "f32"
            elif value == 0.0:
                record["kind"] = "zero"
            elif not math.isfinite(value):
                record["kind"] = "nonfinite"
            elif abs(value) >= VALUE_CEIL:
                record["kind"] = "large"
            elif abs(value) <= VALUE_FLOOR:
                record["kind"] = "tiny"
            else:
                record["kind"] = _int_reading(raw) or "garbage"
        return record
    for pos in range(len(seg) - 8):
        if seg[pos] == 0xE6:
            continue
        value = _f64(seg[pos + 1 : pos + 9])
        if _plausible(value):
            record["kind"] = f"other-tag-{seg[pos]:02x}"
            record["delta"] = pos
            return record
    return record


def _site_variant(kind):
    """Collapse one measured site kind into a gap-class variant name."""
    if kind == "beyond-window":
        return "beyond-window"
    if kind in ENCODING_KINDS:
        return "encoding-variant"
    if kind.startswith("other-tag"):
        return "other-tag"
    if kind == "blob":
        return "blob"
    return "no-record"


def _median(values):
    if not values:
        return ""
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _name_runs(data, names, vocab):
    """Measure the serialized name runs of one part.

    A run is a maximal sequence of framed names written back to back (each
    name starts one byte after the previous one ends: the writer's
    ``<len+1> <name>`` chain).  Returns ``(run_count, max_names, vocab_hits,
    example)`` where ``run_count`` counts runs of at least two names,
    ``vocab_hits`` counts parameter-vocabulary names inside such runs and
    ``example`` is the first run carrying >= 2 parameter names as
    ``(before_hex, run_len, after_hex)`` -- the excerpt is deliberately
    non-identifying: the binary bytes before and after the run and the
    run's name count, never the names themselves.
    """
    run_count = 0
    max_names = 0
    vocab_hits = 0
    example = None
    index = 0
    while index < len(names):
        start = index
        while index + 1 < len(names):
            offset, _length, run = names[index]
            if names[index + 1][0] != offset + len(run) + 1:
                break
            index += 1
        run_names = names[start : index + 1]
        if len(run_names) >= 2:
            run_count += 1
            max_names = max(max_names, len(run_names))
            hits = sum(
                1 for _offset, _length, run in run_names if run.decode("ascii", "replace") in vocab
            )
            vocab_hits += hits
            if example is None and hits >= 2:
                run_start = run_names[0][0]
                run_end = run_names[-1][0] + len(run_names[-1][2])
                example = (
                    data[max(0, run_start - 16) : run_start].hex(),
                    len(run_names),
                    data[run_end : run_end + 32].hex(),
                )
        index += 1
    return run_count, max_names, vocab_hits, example


def scan_part(stf, data, row, vocab, mesh_status):
    """All per-part measurements of one part (the row of the per-part CSV)."""
    names = list(stf.framed_names(data))
    families = collections.Counter()
    feature_types = collections.Counter()
    fe_sites = 0
    value_sites = 0
    non_camera_sites = 0
    vocab_hits = 0
    vocab_fe = 0
    outcomes = collections.Counter()
    no_value_entropies = []
    value_prefix_entropies = []
    first_example = {}
    after_next = 0
    for index, (offset, _length, run) in enumerate(names):
        next_offset = names[index + 1][0] if index + 1 < len(names) else len(data)
        family = stf.classify_name(run)
        if family.startswith("feature:"):
            families["feature"] += 1
            feature_types[family.split(":", 1)[1]] += 1
            continue
        if family == "attribute":
            families["attribute"] += 1
            continue
        text = run.decode("ascii", "replace")
        marked = (
            offset >= 2
            and data[offset - 2] == 0xFE
            and len(run) >= 4
            and run[:1].isalpha()
        )
        if text in vocab:
            vocab_hits += 1
            if marked:
                vocab_fe += 1
        if marked:
            fe_sites += 1
            name_end = offset + len(run)
            site = stf.find_value(data, name_end, limit=next_offset)
            if site is not None:
                value_sites += 1
                if text not in CAMERA_NAMES:
                    non_camera_sites += 1
                tag_offset, _delta, _value = site
                value_prefix_entropies.append(entropy(data[name_end:tag_offset]))
            else:
                record = classify_site(data, name_end, next_offset)
                outcomes[record["kind"]] += 1
                if record["after_next"]:
                    after_next += 1
                no_value_entropies.append(entropy(data[name_end:next_offset]))
                first_example.setdefault(_site_variant(record["kind"]), record)
            continue
        if family == "class":
            families["class"] += 1
        else:
            families["other"] += 1

    containers = sorted({record.name for record in parse_container_table_guarded(data)})
    features = families["feature"]
    solid = sum(count for typ, count in feature_types.items() if typ in SOLID_DESIGN_TYPES)
    run_count, max_run, vocab_run_hits, run_example = _name_runs(data, names, vocab)

    if value_sites:
        gap_class = "has-parameters"
    elif not features:
        gap_class = "no-feature-records"
    elif fe_sites:
        # A walk-exact variant needs every fe-marked name of the part to land
        # in the same measured family; a mix is named as such, never averaged.
        variants = {_site_variant(kind) for kind in outcomes}
        if len(variants) == 1:
            variant = variants.pop()
            if variant in ("blob", "no-record"):
                gap_class = f"fe-no-value-{variant}"
            else:
                gap_class = f"fe-no-value-walk-exact-{variant}"
        else:
            gap_class = "fe-no-value-mixed"
    elif vocab_hits:
        gap_class = "names-no-inline-record"
    else:
        gap_class = "no-parameter-names"

    example_site = ""
    if gap_class.startswith("fe-no-value"):
        variant = gap_class[len("fe-no-value-") :].replace("walk-exact-", "")
        record = first_example.get(variant, {})
        example_site = (
            f"kind={record.get('kind', '')};"
            f"seg_len={record.get('seg_len', '')};"
            f"e6_delta={record.get('delta', '')};"
            f"after_name_hex={record.get('hex', '')}"
        )
    elif gap_class == "names-no-inline-record" and run_example is not None:
        before, run_len, after = run_example
        example_site = f"before_hex={before};run_len={run_len};after_hex={after}"

    return {
        "split": row["split"],
        "sha16": row["sha16"],
        "path": row["path"],
        "repo": row["repo"],
        "size": row["size"],
        "detected_version": detect_version(data),
        "version_window": detect_version_with_window(data)[1],
        "manifest_version": row["manifest_version"],
        "framed_names": len(names),
        "feature_names": features,
        "attribute_names": families["attribute"],
        "class_names": families["class"],
        "other_names": families["other"],
        "fe_name_sites": fe_sites,
        "param_value_sites": value_sites,
        "non_camera_value_sites": non_camera_sites,
        "vocab_name_hits": vocab_hits,
        "vocab_fe_hits": vocab_fe,
        "name_runs": run_count,
        "max_name_run": max_run,
        "vocab_run_hits": vocab_run_hits,
        "gap_class": gap_class,
        "site_outcomes": ";".join(
            f"{kind}:{count}" for kind, count in sorted(outcomes.items(), key=lambda kv: (-kv[1], kv[0]))
        ),
        "example_site": example_site,
        "blob_sites": sum(1 for kind in outcomes if kind == "blob"),
        "beyond_window_sites": sum(
            1 for kind in outcomes if kind.startswith("beyond-window")
        ),
        "e6_implausible_sites": sum(
            1 for kind in outcomes if kind in ENCODING_KINDS
        ),
        "other_tag_sites": sum(1 for kind in outcomes if kind.startswith("other-tag")),
        "after_next_name_sites": after_next,
        "solid_design_features": solid,
        "feature_types": ";".join(
            f"{typ}:{count}" for typ, count in sorted(feature_types.items())
        ),
        "containers": ";".join(containers),
        "container_count": len(containers),
        "mesh_export_status": mesh_status.get(row["sha16"], "missing"),
        "file_entropy": sampled_entropy(data),
        "fe_seg_entropy_median": _median(no_value_entropies),
        "value_prefix_entropy_median": _median(value_prefix_entropies),
    }


def parse_container_table_guarded(data):
    """The container records, or [] (a malformed table never kills a part)."""
    try:
        return parse_container_table(data)
    except Exception:  # noqa: BLE001 - the probe classifies, it never raises
        return []


def timeout_row(row):
    """The row kept for a part that hit the wall cap (honest, not partial)."""
    return {
        "split": row["split"],
        "sha16": row["sha16"],
        "path": row["path"],
        "repo": row["repo"],
        "size": row["size"],
        "detected_version": "",
        "version_window": "",
        "manifest_version": row["manifest_version"],
        "framed_names": 0,
        "feature_names": 0,
        "attribute_names": 0,
        "class_names": 0,
        "other_names": 0,
        "fe_name_sites": 0,
        "param_value_sites": 0,
        "non_camera_value_sites": 0,
        "vocab_name_hits": 0,
        "vocab_fe_hits": 0,
        "name_runs": 0,
        "max_name_run": 0,
        "vocab_run_hits": 0,
        "gap_class": "timeout",
        "site_outcomes": "",
        "blob_sites": 0,
        "beyond_window_sites": 0,
        "e6_implausible_sites": 0,
        "other_tag_sites": 0,
        "after_next_name_sites": 0,
        "solid_design_features": 0,
        "feature_types": "",
        "containers": "",
        "container_count": 0,
        "mesh_export_status": "",
        "file_entropy": "",
        "fe_seg_entropy_median": "",
        "value_prefix_entropy_median": "",
        "_first_example": {},
        "_has_value_entropy": False,
    }


def _format_row(row):
    """The serialisable subset of a scanned row (drops the private keys)."""
    out = {key: row.get(key, "") for key in PER_PART_HEADER}
    out["file_entropy"] = _fmt(row.get("file_entropy"))
    out["fe_seg_entropy_median"] = _fmt(row.get("fe_seg_entropy_median"))
    out["value_prefix_entropy_median"] = _fmt(row.get("value_prefix_entropy_median"))
    out["runtime_s"] = _fmt(row.get("runtime_s"))
    return out


def _fmt(value):
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def write_csv(path, header, rows):
    """Write a CSV atomically (tmp + replace) with LF line endings."""
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in header})
    os.replace(tmp, path)


def read_per_part(path):
    """The rows of a previous run, keyed by sha16 (for ``--resume``)."""
    if not os.path.exists(path):
        return {}
    with open(path, newline="") as fh:
        return {row["sha16"]: row for row in csv.DictReader(fh)}


def _num(row, key):
    value = row.get(key, "")
    if value == "":
        return 0
    try:
        return int(value)
    except ValueError:
        return float(value)


def _natural_version_key(version):
    """Sort key: release, service pack, hot fix; 'unknown' last."""
    import re

    if version == "unknown" or not version:
        return (999, 0, 0, version)
    match = re.match(r"V5R(\d+)(?:SP(\d+))?(?:HF(\d+))?", version)
    if match is None:
        return (998, 0, 0, version)
    return (int(match.group(1)), int(match.group(2) or 0), int(match.group(3) or 0), version)


def build_classes(rows):
    """The classes CSV rows, every aggregate recomputed from per-part rows."""
    out = []

    def representative(predicate):
        for row in rows:
            if predicate(row):
                return row
        return None

    # gap-class: one row per class, with a representative part and its
    # non-identifying grammar excerpt (bytes after the name, never the name).
    for gap_class in GAP_CLASSES:
        members = [row for row in rows if row["gap_class"] == gap_class]
        if not members:
            continue
        rep = members[0]
        detail = ""
        if gap_class.startswith("fe-no-value"):
            detail = str(rep.get("example_site", ""))
        elif gap_class == "names-no-inline-record":
            detail = (
                f"vocab_name_hits={rep['vocab_name_hits']};vocab_fe_hits={rep['vocab_fe_hits']};"
                f"{rep.get('example_site', '')}"
            )
        elif gap_class == "has-parameters":
            detail = f"param_value_sites={rep['param_value_sites']}"
        out.append(
            {
                "dimension": "gap-class",
                "key": gap_class,
                "n_parts": len(members),
                "n_sites": "",
                "n_compare_parts": "",
                "sha16": rep["sha16"],
                "path": rep["path"],
                "detail": detail,
            }
        )

    # the gap population is "features but no decoded parameter values".
    gap_rows = [
        row for row in rows if _num(row, "feature_names") > 0 and _num(row, "param_value_sites") == 0
    ]
    param_rows = [row for row in rows if _num(row, "param_value_sites") > 0]

    # site-outcome: every measured kind of a fe-marked name without a value.
    site_parts = collections.Counter()
    site_totals = collections.Counter()
    for row in rows:
        for item in filter(None, str(row["site_outcomes"]).split(";")):
            kind, _, count = item.rpartition(":")
            site_parts[kind] += 1
            site_totals[kind] += int(count)
    for kind in sorted(site_totals, key=lambda k: (-site_totals[k], k)):
        rep = representative(
            lambda row, k=kind: k in str(row["site_outcomes"])
            and _num(row, "param_value_sites") == 0
        ) or representative(lambda row, k=kind: k in str(row["site_outcomes"]))
        out.append(
            {
                "dimension": "site-outcome",
                "key": kind,
                "n_parts": site_parts[kind],
                "n_sites": site_totals[kind],
                "n_compare_parts": "",
                "sha16": rep["sha16"] if rep else "",
                "path": rep["path"] if rep else "",
                "detail": f"variant={_site_variant(kind)}",
            }
        )

    # site-variant split by group: the gap population against the parts that
    # already decode parameters (the same variant can be incidental noise).
    for group_name, group in (("gap", gap_rows), ("param", param_rows)):
        variant_parts = collections.Counter()
        variant_totals = collections.Counter()
        for row in group:
            seen = collections.Counter()
            for item in filter(None, str(row["site_outcomes"]).split(";")):
                kind, _, count = item.rpartition(":")
                seen[_site_variant(kind)] += int(count)
            for variant, count in seen.items():
                variant_parts[variant] += 1
                variant_totals[variant] += count
        for variant in sorted(variant_totals, key=lambda k: (-variant_totals[k], k)):
            out.append(
                {
                    "dimension": f"site-variant-{group_name}",
                    "key": variant,
                    "n_parts": variant_parts[variant],
                    "n_sites": variant_totals[variant],
                    "n_compare_parts": "",
                    "sha16": "",
                    "path": "",
                    "detail": f"group={group_name}",
                }
            )

    # container: distinct container names, gap parts against parameter parts.
    def count_names(group, column):
        counter = collections.Counter()
        for row in group:
            for name in filter(None, str(row[column]).split(";")):
                counter[name] += 1
        return counter

    gap_containers = count_names(gap_rows, "containers")
    param_containers = count_names(param_rows, "containers")
    for name in sorted(set(gap_containers) | set(param_containers)):
        out.append(
            {
                "dimension": "container",
                "key": name,
                "n_parts": gap_containers[name],
                "n_sites": "",
                "n_compare_parts": param_containers[name],
                "sha16": "",
                "path": "",
                "detail": (
                    f"gap_rate={gap_containers[name]}/{len(gap_rows)};"
                    f"param_rate={param_containers[name]}/{len(param_rows)}"
                ),
            }
        )

    # feature-type: distinct feature types, same two groups.
    gap_types = count_names(gap_rows, "feature_types")
    param_types = count_names(param_rows, "feature_types")
    for name in sorted(set(gap_types) | set(param_types)):
        out.append(
            {
                "dimension": "feature-type",
                "key": name,
                "n_parts": gap_types[name],
                "n_sites": "",
                "n_compare_parts": param_types[name],
                "sha16": "",
                "path": "",
                "detail": (
                    f"gap_rate={gap_types[name]}/{len(gap_rows)};"
                    f"param_rate={param_types[name]}/{len(param_rows)}"
                ),
            }
        )

    # mesh-export: the dyn-21 status of the same parts.
    def count_status(group):
        return collections.Counter(str(row["mesh_export_status"] or "missing") for row in group)

    gap_status = count_status(gap_rows)
    param_status = count_status(param_rows)
    for name in sorted(set(gap_status) | set(param_status)):
        out.append(
            {
                "dimension": "mesh-export",
                "key": name,
                "n_parts": gap_status[name],
                "n_sites": "",
                "n_compare_parts": param_status[name],
                "sha16": "",
                "path": "",
                "detail": f"gap_rate={gap_status[name]}/{len(gap_rows)};param_rate={param_status[name]}/{len(param_rows)}",
            }
        )

    # solid-design signals: does a gap part carry a real modelling history?
    for group_name, group in (("gap", gap_rows), ("parameters", param_rows)):
        solid = sum(1 for row in group if _num(row, "solid_design_features") > 0)
        out.append(
            {
                "dimension": "solid-design",
                "key": group_name,
                "n_parts": solid,
                "n_sites": "",
                "n_compare_parts": len(group),
                "sha16": "",
                "path": "",
                "detail": f"parts_with_solid_design_features={solid}/{len(group)}",
            }
        )

    # name runs: parameter-vocabulary names sitting inside serialized
    # `<len+1> name` chains (the modern writer's name graph).
    for group_name, group in (("gap", gap_rows), ("param", param_rows)):
        parts_with_runs = sum(1 for row in group if _num(row, "vocab_run_hits") > 0)
        hits = sum(_num(row, "vocab_run_hits") for row in group)
        out.append(
            {
                "dimension": "name-runs",
                "key": group_name,
                "n_parts": parts_with_runs,
                "n_sites": hits,
                "n_compare_parts": len(group),
                "sha16": "",
                "path": "",
                "detail": f"parts_with_vocab_in_runs={parts_with_runs}/{len(group)};hits={hits}",
            }
        )

    # value kind: a decoded value is a saved camera view or a modelling
    # parameter; the split qualifies the parameter rate (camera-only parts
    # do not carry a decoded modelling parameter).
    camera_only = sum(1 for row in param_rows if _num(row, "non_camera_value_sites") == 0)
    modelling = sum(1 for row in param_rows if _num(row, "non_camera_value_sites") > 0)
    out.append(
        {
            "dimension": "value-kind",
            "key": "camera-only",
            "n_parts": camera_only,
            "n_sites": "",
            "n_compare_parts": len(param_rows),
            "sha16": "",
            "path": "",
            "detail": f"parts_with_only_camera_values={camera_only}/{len(param_rows)}",
        }
    )
    out.append(
        {
            "dimension": "value-kind",
            "key": "has-non-camera",
            "n_parts": modelling,
            "n_sites": "",
            "n_compare_parts": len(param_rows),
            "sha16": "",
            "path": "",
            "detail": f"parts_with_a_non_camera_value={modelling}/{len(param_rows)}",
        }
    )

    # file entropy: the compression control of the gap against the
    # parameter population (a fixed MiB sample per part).
    for group_name, group in (("gap", gap_rows), ("param", param_rows)):
        values = [_num(row, "file_entropy") for row in group if str(row["file_entropy"]) != ""]
        out.append(
            {
                "dimension": "file-entropy",
                "key": group_name,
                "n_parts": len(values),
                "n_sites": "",
                "n_compare_parts": "",
                "sha16": "",
                "path": "",
                "detail": f"median={_fmt(_median(values))};n={len(values)}",
            }
        )

    # entropy: median of the per-part medians (documented aggregate).
    for key, column, predicate in (
        ("fe-seg-no-value", "fe_seg_entropy_median", lambda row: str(row["fe_seg_entropy_median"]) != ""),
        (
            "value-prefix",
            "value_prefix_entropy_median",
            lambda row: str(row["value_prefix_entropy_median"]) != "",
        ),
    ):
        values = [_num(row, column) for row in rows if predicate(row)]
        out.append(
            {
                "dimension": "entropy",
                "key": key,
                "n_parts": len(values),
                "n_sites": "",
                "n_compare_parts": "",
                "sha16": "",
                "path": "",
                "detail": f"median_of_part_medians={_fmt(_median(values))};n={len(values)}",
            }
        )
    return out


def build_version_matrix(rows):
    """detected_version x has-parameters, recomputed from per-part rows."""
    groups = collections.defaultdict(list)
    for row in rows:
        groups[row["detected_version"] or "unknown"].append(row)
    matrix = []
    for version in sorted(groups, key=_natural_version_key):
        members = groups[version]
        parts = len(members)
        with_features = sum(1 for row in members if _num(row, "feature_names") > 0)
        with_params = sum(1 for row in members if _num(row, "param_value_sites") > 0)
        gap = sum(
            1
            for row in members
            if _num(row, "feature_names") > 0 and _num(row, "param_value_sites") == 0
        )
        matrix.append(
            {
                "detected_version": version,
                "parts": parts,
                "parts_with_framed_names": sum(
                    1 for row in members if _num(row, "framed_names") > 0
                ),
                "parts_with_features": with_features,
                "parts_with_parameters": with_params,
                "parts_with_non_camera_values": sum(
                    1 for row in members if _num(row, "non_camera_value_sites") > 0
                ),
                "parts_with_features_no_parameters": gap,
                "parameter_part_rate": f"{with_params / parts:.6f}",
                "feature_part_rate": f"{with_features / parts:.6f}",
                "gap_names_no_inline": sum(
                    1 for row in members if row["gap_class"] == "names-no-inline-record"
                ),
                "gap_fe_no_value": sum(
                    1 for row in members if str(row["gap_class"]).startswith("fe-no-value")
                ),
                "gap_no_parameter_names": sum(
                    1 for row in members if row["gap_class"] == "no-parameter-names"
                ),
            }
        )
    return matrix


def run(args):
    stf = load_forensics()
    rows = load_manifest(args.corpus_root)
    if args.anchor:
        rows = [row for row in rows if row["sha16"] == args.anchor]
    if args.limit:
        rows = rows[: args.limit]
    vocab = load_vocabulary()
    mesh_status = load_mesh_status()
    per_part_path = os.path.join(args.out_dir, PER_PART_NAME)
    done = read_per_part(per_part_path) if args.resume else {}
    scanned = []
    missing = 0
    for start in range(0, len(rows), args.chunk):
        chunk = rows[start : start + args.chunk]
        for row in chunk:
            if row["sha16"] in done:
                continue
            if not os.path.exists(row["local"]):
                missing += 1
                continue
            started = time.monotonic()
            signal.signal(signal.SIGALRM, _alarm)
            signal.setitimer(signal.ITIMER_REAL, args.timeout)
            try:
                with open(row["local"], "rb") as fh:
                    data = fh.read()
                result = scan_part(stf, data, row, vocab, mesh_status)
                del data
            except PartTimeout:
                result = timeout_row(row)
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, signal.SIG_DFL)
            result["runtime_s"] = time.monotonic() - started
            scanned.append(result)
            done[row["sha16"]] = _format_row(result)
        # checkpoint per chunk: an interrupted long run keeps finished rows.
        ordered = sorted(done.values(), key=lambda row: row["path"])
        write_csv(per_part_path, PER_PART_HEADER, ordered)
        print(
            f"[{min(start + args.chunk, len(rows))}/{len(rows)}] "
            f"rows={len(done)} missing={missing}",
            file=sys.stderr,
            flush=True,
        )
    final = sorted(done.values(), key=lambda row: row["path"])
    write_csv(per_part_path, PER_PART_HEADER, final)
    restored = _restore_rows(final)
    classes = build_classes(restored)
    write_csv(os.path.join(args.out_dir, CLASSES_NAME), CLASSES_HEADER, classes)
    matrix = build_version_matrix(restored)
    write_csv(
        os.path.join(args.out_dir, VERSION_MATRIX_NAME),
        VERSION_MATRIX_HEADER,
        matrix,
    )
    print(
        f"wrote {PER_PART_NAME} ({len(final)} rows), {CLASSES_NAME} "
        f"({len(classes)} rows), {VERSION_MATRIX_NAME} ({len(matrix)} rows)",
        file=sys.stderr,
    )
    return 0


def _restore_rows(rows):
    """CSV rows back to the internal shape (numbers parsed, private keys empty)."""
    restored = []
    for row in rows:
        item = dict(row)
        for key in (
            "size",
            "framed_names",
            "feature_names",
            "attribute_names",
            "class_names",
            "other_names",
            "fe_name_sites",
            "param_value_sites",
            "non_camera_value_sites",
            "vocab_name_hits",
            "vocab_fe_hits",
            "name_runs",
            "max_name_run",
            "vocab_run_hits",
            "blob_sites",
            "beyond_window_sites",
            "e6_implausible_sites",
            "other_tag_sites",
            "after_next_name_sites",
            "solid_design_features",
            "container_count",
        ):
            item[key] = int(row[key]) if str(row.get(key, "")) != "" else 0
        restored.append(item)
    return restored


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", default=DEFAULT_CORPUS)
    parser.add_argument("--out-dir", default=DATA_DIR)
    parser.add_argument("--limit", type=int, default=0, help="first N dev parts only")
    parser.add_argument("--anchor", default=None, help="one dev part by sha16")
    parser.add_argument("--chunk", type=int, default=40, help="rows between checkpoints")
    parser.add_argument("--timeout", type=float, default=PART_TIME_CAP)
    parser.add_argument("--resume", action="store_true", help="keep finished rows")
    args = parser.parse_args(argv)
    os.makedirs(args.out_dir, exist_ok=True)
    return run(args)


def detect_version(data):
    from catpart.version import detect_version as _detect

    return _detect(data)


def detect_version_with_window(data):
    from catpart.version import detect_version_with_window as _detect

    return _detect(data)


def parse_container_table(data):
    from catpart.containers import parse_container_table as _parse

    return _parse(data)


if __name__ == "__main__":
    raise SystemExit(main())
