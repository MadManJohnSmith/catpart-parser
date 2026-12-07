#!/usr/bin/env python3
"""Spec-tree value oracle: full-population bbox, dimensions, units, drivers.

Read-only follow-up to ``spec_tree_forensics.py`` (dyn-14).  It answers the
three open questions the forensics note left:

- **bbox on the full population**: every dev part of the corpus manifest is
  exported through the parser's own summary (``export_mesh_with_faces``),
  one file at a time and with a per-part wall-clock cap, not only the
  ``<= 2 MB`` sample;
- **dimensional consistency**: each parameter name gets an explicit
  expected relation derived from the name (a radius fits the narrowest
  half-extent, a length/limit fits the largest extent, a hole diameter is
  a diameter ...), and every value is checked against its part's mesh box;
- **angle unit**: every angle-named value is read both as degrees and as
  radians and classified (a value above 2*pi cannot be radians; an integer
  degree value below 360 is the degree reading ...);
- **revision-pair drivers**: for the natural (``version-pairs.csv``) and
  git (``revision-manifest.csv``) pairs, a shared parameter whose value
  changed between the two revisions is joined with the two meshes: if the
  mesh box/volume changed too, the value is a real driver; if the mesh is
  bit-identical, the value is not a shape driver.

Every aggregate is written to ``docs/evidence/data/spec-tree-oracle-*.csv``;
the evidence note cites only rows from those files.  Dev split only, one
corpus file at a time, no randomness, no binary committed.

Run::

    .venv/bin/python -I scripts/triage/spec_tree_value_oracle.py
    .venv/bin/python -I scripts/triage/spec_tree_value_oracle.py --limit 20
    .venv/bin/python -I scripts/triage/spec_tree_value_oracle.py --no-revisions
"""

from __future__ import annotations

import argparse
import collections
import csv
import importlib.util
import math
import os
import signal
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
REVISION_MANIFEST = os.path.join(ROOT, "manifests", "revision-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")
VERSION_PAIRS = os.path.join(DATA_DIR, "version-pairs.csv")
DYN14_VOCAB = os.path.join(DATA_DIR, "spec-tree-parameter-vocabulary.csv")

DEFAULT_CORPUS = os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus")

#: Relative tolerance on every bbox bound (a value on the box face is a fit).
TOL = 1e-6
#: Wall-clock cap per exported part (a pathological file never stalls the run).
EXPORT_TIME_CAP = 120.0
#: The revision-pair value tolerance (the writer's f64 noise, dyn-14 §4.4).
PAIR_VALUE_TOL = 1e-5
#: A mesh measure counts as changed above this relative tolerance.
MESH_CHANGE_TOL = 1e-6
#: A full turn: the largest degree reading, and 2*pi the largest radian one.
FULL_TURN_DEG = 360.0
FULL_TURN_RAD = 2.0 * math.pi


# --------------------------------------------------------------------------
# the dyn-14 scanner (reused, never re-implemented: same framing law)


def load_forensics():
    """Load the sibling ``spec_tree_forensics`` module by path.

    The framing law and the value-site rule are dyn-14's; importing the
    script keeps the oracle's site population byte-identical to the
    committed ``spec-tree-parameter-values.csv`` instead of forking the
    scanner.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spec_tree_forensics.py")
    spec = importlib.util.spec_from_file_location("spec_tree_forensics", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def scan_values(stf, data):
    """Every ``fe <name> ... e6 <f64le>`` value site of one file.

    Exactly dyn-14's rule: an ``fe``-marked framed identifier starting with
    a letter, whose first plausible ``e6`` value comes before the next
    framed name, and which is not itself a feature-instance or attribute
    name (those are the tree's names, never parameter items).  Returns
    ``[(offset, name, value), ...]`` in byte order.
    """
    names = list(stf.framed_names(data))
    out = []
    for index, (offset, _length, run) in enumerate(names):
        next_offset = names[index + 1][0] if index + 1 < len(names) else len(data)
        family = stf.classify_name(run)
        if family.startswith("feature:") or family == "attribute":
            continue
        if offset < 2 or data[offset - 2] != 0xFE or len(run) < 4 or not run[:1].isalpha():
            continue
        site = stf.find_value(data, offset + len(run), limit=next_offset)
        if site is not None:
            out.append((offset, run.decode("ascii", "replace"), site[2]))
    return out


# --------------------------------------------------------------------------
# name -> expected dimensional relation


#: Explicit exceptions: a name that looks dimensional by suffix but is not a
#: geometric dimension.  The reason is written into the per-name CSV.
NOT_DIMENSIONAL = {
    "HasDiameter": "boolean/flag value (-42.23, negative): a 'has' flag, not a diameter",
    "Degree": "a degree count (108..730), not an angle-valued parameter",
    "CenterMath": "camera/centre value, not a part dimension",
    "Version": "a version number, not a dimension",
}

#: Construction geometry: a curve, wire path or sketch circle is not material,
#: so its radius or path length is not bounded by the part's material bbox
#: (a sweep circle can be larger than the solid it helps build, a wire path
#: is longer than any straight extent).  These names keep no bbox relation.
CONSTRUCTION_NAMES = {
    "GSMCircle2PointsRadRadius": "a construction circle radius, not material",
    "GSMCircleCtrRadRadius": "a construction circle radius, not material",
    "GSMCircleCenterAxisRadius": "a construction circle radius, not material",
    "GSMSweepCircleRadius": "a sweep-section radius, not the solid's extent",
    "GSMSweepSegmentLength": "a path segment length, not a straight extent",
    "Elec_Bend_Radius": "a wire bend radius, not material",
    "Elec_Bend_Radius_Delta": "a wire bend-radius delta, not material",
    "Elec_LengthOUT": "a wire path length, not a straight extent",
    "Elec_Length": "a wire path length, not a straight extent",
    "PipeLength": "a pipe path length, not a straight extent",
}

#: Suffix rules, most specific first.  Each maps a name to
#: ``(family, relation, reason)`` where relation is the measured bound:
#: ``radius`` (value <= min half-extent), ``diameter`` (value/2 <= min
#: half-extent and value <= max extent), ``extent`` (value <= max extent),
#: ``angle`` (unit-only, no bbox reading) or ``none``.
_SUFFIX_RULES = (
    ("radius", "radius", "radius", "a material radius fits the narrowest half-extent"),
    ("diameter", "diameter", "diameter", "a hole diameter fits the largest extent (the hole lies in a face)"),
    ("_diameterthread", "diameter", "diameter", "a thread diameter is a diameter"),
    ("length", "length", "extent", "a length/limit fits the largest extent"),
    ("depth", "depth", "extent", "a depth fits the largest extent"),
    ("height", "height", "extent", "a height fits the largest extent"),
    ("width", "width", "extent", "a width fits the largest extent"),
    ("thickness", "thickness", "extent", "a thickness fits the largest extent"),
    ("limit", "length", "extent", "a limit is a length along some direction"),
    ("angle", "angle", "angle", "angle: unit check only, no bbox bound"),
)


def dimensional_relation(name):
    """``(family, relation, reason)`` for one parameter name.

    Derived from the name alone, most specific suffix first, with the
    explicit exceptions above.  ``relation == "none"`` means the name has
    no defensible bbox reading (a datum offset may sit outside the part, a
    construction circle is not material).
    """
    if name in NOT_DIMENSIONAL:
        return "other", "none", NOT_DIMENSIONAL[name]
    if name in CONSTRUCTION_NAMES:
        return "other", "none", CONSTRUCTION_NAMES[name]
    lowered = name.lower()
    for suffix, family, relation, reason in _SUFFIX_RULES:
        if lowered.endswith(suffix):
            return family, relation, reason
    if lowered == "angle":
        return "angle", "angle", "angle: unit check only"
    return "other", "none", "no dimensional reading derived from the name"


def strict_check(name, value, extents):
    """The naive suffix rule (the dyn-14 ``bbox_verdict``) as a control.

    ``radius -> <= min half-extent``, ``diameter -> /2 <= min half-extent``,
    ``length/depth/height/width/thickness/limit -> <= max extent``.  It is
    the relation the task proposed before the name semantics were derived;
    the oracle's primary verdict is :func:`check_value`.  Returns
    ``(bound, verdict)`` or ``("", "")`` when the name has no naive rule or
    no mesh.
    """
    if extents is None:
        return "", ""
    lowered = name.lower()
    magnitude = abs(value)
    if lowered.endswith("radius"):
        bound = extents["min_half_extent"]
        return bound, "yes" if magnitude <= bound * (1 + TOL) + 1e-9 else "no"
    if "diameter" in lowered:
        bound = extents["min_half_extent"]
        return bound, "yes" if magnitude / 2.0 <= bound * (1 + TOL) + 1e-9 else "no"
    if any(
        lowered.endswith(suffix)
        for suffix in ("length", "depth", "height", "width", "thickness", "limit")
    ):
        bound = extents["max_extent"]
        return bound, "yes" if magnitude <= bound * (1 + TOL) + 1e-9 else "no"
    return "", ""


def extents_of(low, high):
    """The mesh box measures used by every check."""
    dx, dy, dz = (h - l for l, h in zip(low, high))
    extents = (dx, dy, dz)
    longest = max(extents)
    shortest = min(extents)
    return {
        "dx": dx,
        "dy": dy,
        "dz": dz,
        "max_extent": longest,
        "min_extent": shortest,
        "min_half_extent": shortest / 2.0,
        "diagonal": math.sqrt(dx * dx + dy * dy + dz * dz),
    }


def check_value(name, value, extents):
    """Check one value against its name's relation on one mesh box.

    Returns a dict with the relation, the bound, the measured magnitude,
    the signed margin (bound - measured) and the verdict ``yes``/``no``/
    ``na`` (``na``: no bbox reading or no mesh).  A radius uses the
    narrowest half-extent; a hole diameter uses the largest extent (a hole
    lies in a face, not across the thickness, with half the narrowest
    half-extent as the advisory second bound); a length/limit uses the
    largest extent.  The tolerance is relative (``TOL``) so a value on the
    face is a fit.
    """
    family, relation, _reason = dimensional_relation(name)
    magnitude = abs(value)
    if relation == "angle":
        deg_ok = magnitude <= FULL_TURN_DEG * (1 + TOL)
        rad_ok = magnitude <= FULL_TURN_RAD * (1 + TOL)
        return {
            "family": family,
            "relation": relation,
            "bound": FULL_TURN_DEG,
            "measured": magnitude,
            "margin": FULL_TURN_DEG - magnitude,
            "bbox_ok": "yes" if deg_ok else "no",
            "secondary_bound": "",
            "secondary_ok": "yes" if rad_ok else "no",
            "reason": "degrees feasible" if deg_ok else "beyond a full turn",
        }
    if relation == "none" or extents is None:
        return {
            "family": family,
            "relation": relation,
            "bound": "",
            "measured": magnitude,
            "margin": "",
            "bbox_ok": "na",
            "secondary_bound": "",
            "secondary_ok": "",
            "reason": _reason_or_missing(relation),
        }
    if relation == "radius":
        bound = extents["min_half_extent"]
        ok = magnitude <= bound * (1 + TOL) + 1e-9
        return {
            "family": family,
            "relation": relation,
            "bound": bound,
            "measured": magnitude,
            "margin": bound - magnitude,
            "bbox_ok": "yes" if ok else "no",
            "secondary_bound": extents["max_extent"],
            "secondary_ok": "yes" if magnitude <= extents["max_extent"] * (1 + TOL) else "no",
            "reason": "radius <= min half-extent",
        }
    if relation == "diameter":
        bound = extents["max_extent"]
        ok = magnitude <= bound * (1 + TOL) + 1e-9
        ok2 = magnitude / 2.0 <= extents["min_half_extent"] * (1 + TOL) + 1e-9
        return {
            "family": family,
            "relation": relation,
            "bound": bound,
            "measured": magnitude,
            "margin": bound - magnitude,
            "bbox_ok": "yes" if ok else "no",
            "secondary_bound": extents["min_half_extent"],
            "secondary_ok": "yes" if ok2 else "no",
            "reason": "a hole diameter fits the largest extent",
        }
    # extent: length, depth, height, width, thickness, limit
    bound = extents["max_extent"]
    ok = magnitude <= bound * (1 + TOL) + 1e-9
    return {
        "family": family,
        "relation": relation,
        "bound": bound,
        "measured": magnitude,
        "margin": bound - magnitude,
        "bbox_ok": "yes" if ok else "no",
        "secondary_bound": extents["diagonal"],
        "secondary_ok": "yes" if magnitude <= extents["diagonal"] * (1 + TOL) else "no",
        "reason": "value <= max extent",
    }


def _reason_or_missing(relation):
    if relation == "none":
        return "no bbox reading derived from the name"
    return "no exported mesh for this part"


# --------------------------------------------------------------------------
# angle readings


def _is_pi_fraction(value):
    """Is ``value`` a common radian fraction (k*pi/12, k integer)?"""
    if value <= 0:
        return False
    steps = value / (math.pi / 12.0)
    return abs(steps - round(steps)) < 1e-6


def angle_reading(values):
    """Classify angle-named values as ``deg``, ``rad``, ``ambiguous`` ...

    A value above a full turn cannot be radians and one above 2*pi cannot
    be a degree reading only when ... the two envelopes decide first:

    - only degrees feasible (some |v| > 2*pi) -> ``deg``;
    - only radians feasible (all |v| <= 2*pi but not ... ) -> ``rad``;
    - both feasible -> integer-degree values are ``deg``, k*pi/12 values
      are ``rad``, otherwise ``ambiguous``;
    - neither (a negative-only or empty set) -> ``no-values``.
    """
    vals = [abs(v) for v in values if v]
    if not vals:
        return "no-values"
    deg_ok = all(v <= FULL_TURN_DEG * (1 + TOL) for v in vals)
    rad_ok = all(v <= FULL_TURN_RAD * (1 + TOL) for v in vals)
    if deg_ok and not rad_ok:
        return "deg"
    if rad_ok and not deg_ok:
        return "rad"
    if deg_ok and rad_ok:
        if all(abs(v - round(v)) < 1e-6 for v in vals):
            return "deg"
        if all(_is_pi_fraction(v) for v in vals):
            return "rad"
        return "ambiguous"
    return "over-turn"


# --------------------------------------------------------------------------
# mesh export with a time cap


class _Timeout(Exception):
    pass


def _on_alarm(_signum, _frame):
    raise _Timeout()


def export_measures(data, cap=EXPORT_TIME_CAP):
    """Export ``data`` and return ``(status, summary, measures)``.

    ``status`` is ``ok``, ``error:<kind>``, ``timeout``, ``no-bbox`` or
    ``import-error``.  The mesh is the parser's own summary plus the box,
    area and signed volume measured over the returned vertices/triangles
    (never a reconstruction).  The wall-clock cap is a real-time signal;
    a timed-out export is classified, never fatal.
    """
    try:
        from catpart.geometry.export import export_mesh_with_faces
    except Exception as exc:  # noqa: BLE001 - optional check, never fatal
        return f"import-error:{type(exc).__name__}", None, None
    old_handler = signal.signal(signal.SIGALRM, _on_alarm)
    signal.setitimer(signal.ITIMER_REAL, cap)
    try:
        summary, vertices, triangles, _groups = export_mesh_with_faces(data)
    except _Timeout:
        return "timeout", None, None
    except Exception as exc:  # noqa: BLE001 - a classified export failure
        kind = getattr(exc, "kind", type(exc).__name__)
        return f"error:{kind}", None, None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)
    box = summary.get("bounding_box") or {}
    low, high = box.get("min"), box.get("max")
    if not low or not high:
        return "no-bbox", summary, None
    measures = extents_of(low, high)
    measures["area"] = mesh_area(triangles, vertices)
    measures["volume"] = mesh_volume(triangles, vertices)
    measures["vertex_count"] = len(vertices)
    measures["triangle_count"] = len(triangles)
    return "ok", summary, measures


def mesh_volume(triangles, points):
    """Signed volume of a triangle soup (the divergence/tetra sum).

    Only closed, oriented meshes have a meaningful value; the mesh census
    records closure separately, so an open shell's volume is reported but
    never treated as a hard measurement.
    """
    total = 0.0
    for tri in triangles:
        a, b, c = points[tri[0]], points[tri[1]], points[tri[2]]
        total += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            + a[1] * (b[2] * c[0] - b[0] * c[2])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
    return total / 6.0


def mesh_area(triangles, points):
    """Surface area of a triangle soup."""
    total = 0.0
    for tri in triangles:
        a, b, c = points[tri[0]], points[tri[1]], points[tri[2]]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        cx = uy * vz - uz * vy
        cy = uz * vx - ux * vz
        cz = ux * vy - uy * vx
        total += 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)
    return total


# --------------------------------------------------------------------------
# manifest


def load_dev_parts(corpus_root):
    """Dev-split part rows only (the held-out split is filtered out first)."""
    out = []
    with open(MANIFEST, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev" or row["kind"] != "part":
                continue
            out.append(
                {
                    "sha256": row["sha256"],
                    "sha16": row["sha256"][:16],
                    "repo": row["repo"],
                    "path": row["path"],
                    "basename": os.path.basename(row["path"]),
                    "size": int(row["size_bytes"]),
                    "local": os.path.join(corpus_root, row["local_path"]),
                }
            )
    return sorted(out, key=lambda r: r["path"])


def load_manifest_index():
    """``sha256 -> row`` over every corpus-manifest row (dev paths only)."""
    index = {}
    with open(MANIFEST, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev":
                continue
            index[row["sha256"]] = row
    return index


# --------------------------------------------------------------------------
# CSV output


def csv_write(path, rows):
    if not rows:
        return
    fieldnames = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, restval="")
        writer.writeheader()
        writer.writerows(rows)


def fmt(value, digits=9):
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return f"{value:.{digits}g}"
    return str(value)


# --------------------------------------------------------------------------
# the bbox pass over every dev part


def bbox_pass(parts, stf, cap, limit=0):
    """Export every dev part once; return per-file rows and value records.

    One file is read at a time and dropped after its export (the mesh
    measures are the only retained state).  Files sharing a sha are
    exported once.
    """
    by_sha = {}
    file_rows = []
    values_by_sha = {}
    for index, row in enumerate(parts, start=1):
        if not os.path.exists(row["local"]):
            file_rows.append(_file_row(row, "missing", None))
            continue
        with open(row["local"], "rb") as fh:
            data = fh.read()
        sites = scan_values(stf, data)
        values_by_sha[row["sha16"]] = sites
        cached = by_sha.get(row["sha16"])
        if cached is None:
            status, summary, measures = export_measures(data, cap)
            by_sha[row["sha16"]] = (status, summary, measures)
        else:
            status, summary, measures = cached
        file_rows.append(_file_row(row, status, measures))
        del data
        if limit and index >= limit:
            break
    return file_rows, by_sha, values_by_sha


def _file_row(row, status, measures):
    out = {
        "sha16": row["sha16"],
        "path": row["path"],
        "repo": row["repo"],
        "size": row["size"],
        "export_status": status,
    }
    if measures:
        for key in (
            "dx",
            "dy",
            "dz",
            "max_extent",
            "min_extent",
            "min_half_extent",
            "diagonal",
            "volume",
            "area",
            "vertex_count",
            "triangle_count",
        ):
            out[key] = fmt(measures.get(key))
    return out


# --------------------------------------------------------------------------
# revision pairs


def natural_pairs(corpus_root, index):
    """``same-design-revision`` part rows of version-pairs.csv as path pairs."""
    pairs = []
    if not os.path.exists(VERSION_PAIRS):
        return pairs
    with open(VERSION_PAIRS, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["class"] != "same-design-revision":
                continue
            a = index.get(row["sha_a"])
            b = index.get(row["sha_b"])
            if not a or not b or a["kind"] != "part" or b["kind"] != "part":
                continue
            pairs.append(
                {
                    "source": "natural",
                    "pair_id": row["pair_id"],
                    "repo": row["repo_a"],
                    "basename": os.path.basename(a["path"]),
                    "sha_a": row["sha_a"],
                    "sha_b": row["sha_b"],
                    "local_a": os.path.join(corpus_root, a["local_path"]),
                    "local_b": os.path.join(corpus_root, b["local_path"]),
                }
            )
    return pairs


def manifest_group_pairs(parts):
    """Consecutive same-``(repo, basename)`` dev revisions (dyn-14's groups).

    The dyn-14 differential pairs used exactly these groups; the pairs are
    kept so a value delta found there can be joined with its meshes.  A
    group is a basename match, not a proven revision (the version-pair
    census classifies them separately), so the source column says so.
    """
    groups = collections.defaultdict(list)
    for row in parts:
        groups[(row["repo"], row["basename"])].append(row)
    pairs = []
    for (repo, basename), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        members.sort(key=lambda r: r["sha16"])
        for i in range(len(members) - 1):
            a, b = members[i], members[i + 1]
            pairs.append(
                {
                    "source": "manifest-group",
                    "pair_id": f"{repo}:{basename}:{a['sha16']}-{b['sha16']}",
                    "repo": repo,
                    "basename": basename,
                    "sha_a": a["sha256"],
                    "sha_b": b["sha256"],
                    "local_a": a["local"],
                    "local_b": b["local"],
                }
            )
    return pairs


def git_pairs(corpus_root):
    """Adjacent revisions of one ``(repo, path)`` in the revision manifest."""
    if not os.path.exists(REVISION_MANIFEST):
        return []
    groups = collections.defaultdict(list)
    with open(REVISION_MANIFEST, newline="") as fh:
        for row in csv.DictReader(fh):
            # The source path carries the kind; local_path may end in @hash.
            if not row["path"].lower().endswith(".catpart"):
                continue
            groups[(row["repo"], row["path"])].append(row)
    pairs = []
    for (repo, path), members in sorted(groups.items()):
        members.sort(key=lambda r: (r["commit_date"], r["commit"]))
        for i in range(len(members) - 1):
            a, b = members[i], members[i + 1]
            pairs.append(
                {
                    "source": "git",
                    "pair_id": f"{repo}:{path}:{a['commit'][:12]}-{b['commit'][:12]}",
                    "repo": repo,
                    "basename": os.path.basename(path),
                    "sha_a": a["blob_sha256"],
                    "sha_b": b["blob_sha256"],
                    "local_a": os.path.join(corpus_root, a["local_path"]),
                    "local_b": os.path.join(corpus_root, b["local_path"]),
                }
            )
    return pairs


def _same_values(xs, ys, rel_tol=PAIR_VALUE_TOL):
    """Multiset equality under the writer's f64 noise tolerance."""
    if len(xs) != len(ys):
        return False
    return all(
        math.isclose(a, b, rel_tol=rel_tol, abs_tol=1e-9)
        for a, b in zip(sorted(xs), sorted(ys))
    )


def _load_sites(stf, path, cache):
    """Parameter values of one file, cached by path (the bytes are not)."""
    if path in cache:
        return cache[path]
    if not os.path.exists(path):
        cache[path] = None
        return None
    with open(path, "rb") as fh:
        data = fh.read()
    vals = collections.defaultdict(list)
    for _offset, name, value in scan_values(stf, data):
        vals[name].append(value)
    cache[path] = dict(vals)
    return cache[path]


def _measure_cached(path, cap, cache):
    if path in cache:
        return cache[path]
    if not os.path.exists(path):
        cache[path] = ("missing", None)
        return cache[path]
    with open(path, "rb") as fh:
        data = fh.read()
    status, _summary, measures = export_measures(data, cap)
    cache[path] = (status, measures)
    return cache[path]


def revision_rows(pairs, stf, cap, pair_limit=0):
    """Join every shared, changed parameter with the two revision meshes.

    A shared name whose value differs between the revisions is a candidate
    driver.  The two meshes decide: ``driver`` when the box or the volume
    changed too, ``inert`` when the mesh is unchanged (the value is camera
    state or an unused attribute), ``not-dimensional`` for a name with no
    shape reading, ``mesh-unavailable`` when an export failed.
    """
    sites_cache = {}
    mesh_cache = {}
    rows = []
    for index, pair in enumerate(pairs, start=1):
        if pair_limit and index > pair_limit:
            break
        va = _load_sites(stf, pair["local_a"], sites_cache)
        vb = _load_sites(stf, pair["local_b"], sites_cache)
        if va is None or vb is None:
            continue
        shared = sorted(set(va) & set(vb))
        differing = [name for name in shared if not _same_values(va[name], vb[name])]
        if not differing:
            continue
        # Every changed shared name is joined with the two meshes: a material
        # parameter is a driver candidate, a construction value is advisory,
        # and a camera/view value is the negative control (its mesh should
        # not change).  The two bytes are read one at a time.
        mesh_a = _measure_cached(pair["local_a"], cap, mesh_cache)
        mesh_b = _measure_cached(pair["local_b"], cap, mesh_cache)
        for name in differing:
            value_a = min(va[name])
            value_b = min(vb[name])
            family, relation, _reason = dimensional_relation(name)
            row = {
                "source": pair["source"],
                "pair_id": pair["pair_id"],
                "repo": pair["repo"],
                "basename": pair["basename"],
                "sha16_a": pair["sha_a"][:16],
                "sha16_b": pair["sha_b"][:16],
                "name": name,
                "family": family,
                "relation": relation,
                "value_a": fmt(value_a),
                "value_b": fmt(value_b),
                "rel_delta": fmt((value_b - value_a) / max(abs(value_a), 1e-12)),
            }
            row.update(_pair_verdict(name, relation, value_a, value_b, mesh_a, mesh_b))
            rows.append(row)
    return rows


def _pair_verdict(name, relation, value_a, value_b, mesh_a, mesh_b):
    """The mesh consistency of one changed parameter between revisions.

    ``material`` names (radius/diameter/extent) are driver candidates;
    construction geometry is ``advisory``; everything else (camera, colours,
    matrix values) is the negative ``control``, where an unchanged mesh is
    the expected outcome.
    """
    if relation in ("radius", "diameter", "extent"):
        role = "material"
    elif name in CONSTRUCTION_NAMES:
        role = "advisory"
    else:
        role = "control"
    out = {
        "role": role,
        "mesh_status_a": mesh_a[0],
        "mesh_status_b": mesh_b[0],
        "max_extent_a": "",
        "max_extent_b": "",
        "volume_a": "",
        "volume_b": "",
        "bbox_changed": "",
        "volume_changed": "",
        "verdict": "",
        "detail": "",
    }
    if mesh_a[0] != "ok" or mesh_b[0] != "ok":
        out["verdict"] = "mesh-unavailable"
        out["detail"] = f"{mesh_a[0]}/{mesh_b[0]}"
        return out
    ma, mb = mesh_a[1], mesh_b[1]
    out["max_extent_a"] = fmt(ma["max_extent"])
    out["max_extent_b"] = fmt(mb["max_extent"])
    out["volume_a"] = fmt(ma["volume"])
    out["volume_b"] = fmt(mb["volume"])
    extents_changed = any(
        abs(mb[k] - ma[k]) > MESH_CHANGE_TOL * max(1.0, abs(ma[k]), abs(mb[k]))
        for k in ("dx", "dy", "dz")
    )
    volume_changed = abs(mb["volume"] - ma["volume"]) > MESH_CHANGE_TOL * max(
        1.0, abs(ma["volume"]), abs(mb["volume"])
    )
    out["bbox_changed"] = "yes" if extents_changed else "no"
    out["volume_changed"] = "yes" if volume_changed else "no"
    changed = extents_changed or volume_changed
    if role == "control":
        out["verdict"] = "control-changed" if changed else "control-inert"
        out["detail"] = (
            "non-dimensional value changed and the mesh changed too "
            "(attribution is confounded by the other edits of the revision)"
            if changed
            else "non-dimensional value changed, mesh unchanged (expected)"
        )
        return out
    if not changed:
        out["verdict"] = "inert" if role == "material" else "advisory-inert"
        out["detail"] = "mesh box and volume unchanged: not a shape driver"
        return out
    out["verdict"] = "driver" if role == "material" else "advisory-driver"
    if relation == "extent":
        grew = mb["max_extent"] > ma["max_extent"]
        same_sign = (value_b > value_a) == grew
        out["detail"] = (
            "length-like value and max extent move together"
            if same_sign
            else "length-like value and max extent move in opposite directions"
        )
    else:
        out["detail"] = "mesh changed with the value"
    return out


# --------------------------------------------------------------------------
# aggregation


def value_rows(file_rows, measures_by_sha, values_by_sha):
    """One row per value site with its part box and relation verdict."""
    path_by_sha = {row["sha16"]: row["path"] for row in file_rows}
    repo_by_sha = {row["sha16"]: row["repo"] for row in file_rows}
    rows = []
    for sha16 in sorted(values_by_sha):
        status, _summary, measures = measures_by_sha.get(sha16, ("not-exported", None, None))
        extents = measures if status == "ok" else None
        for offset, name, value in values_by_sha[sha16]:
            check = check_value(name, value, extents)
            strict_bound, strict_ok = strict_check(name, value, extents)
            rows.append(
                {
                    "sha16": sha16,
                    "path": path_by_sha.get(sha16, ""),
                    "repo": repo_by_sha.get(sha16, ""),
                    "name_offset": offset,
                    "name": name,
                    "family": check["family"],
                    "relation": check["relation"],
                    "value": fmt(value, 12),
                    "abs_value": fmt(check["measured"], 12),
                    "bound": fmt(check["bound"]),
                    "margin": fmt(check["margin"]),
                    "bbox_ok": check["bbox_ok"],
                    "secondary_bound": fmt(check["secondary_bound"]),
                    "secondary_ok": check["secondary_ok"],
                    "strict_bound": fmt(strict_bound),
                    "strict_ok": strict_ok,
                    "export_status": status,
                    "max_extent": fmt(extents["max_extent"]) if extents else "",
                    "min_half_extent": fmt(extents["min_half_extent"]) if extents else "",
                    "diagonal": fmt(extents["diagonal"]) if extents else "",
                    "reason": check["reason"],
                }
            )
    return rows


def name_rows(values):
    """Per-name summary: occurrences, bbox fits/violations and angle reading."""
    by_name = collections.defaultdict(list)
    for row in values:
        by_name[row["name"]].append(row)
    rows = []
    for name in sorted(by_name):
        items = by_name[name]
        checked = [r for r in items if r["bbox_ok"] in ("yes", "no")]
        fit = sum(1 for r in checked if r["bbox_ok"] == "yes")
        violate = sum(1 for r in checked if r["bbox_ok"] == "no")
        strict = [r for r in items if r["strict_ok"] in ("yes", "no")]
        family, relation, reason = dimensional_relation(name)
        numeric = [float(r["value"]) for r in items]
        row = {
            "name": name,
            "family": family,
            "relation": relation,
            "reason": reason,
            "occurrences": len(items),
            "files": len({r["sha16"] for r in items}),
            "bbox_checked": len(checked),
            "bbox_fit": fit,
            "bbox_violate": violate,
            "bbox_rate": fmt(fit / len(checked)) if checked else "",
            "strict_checked": len(strict),
            "strict_violate": sum(1 for r in strict if r["strict_ok"] == "no"),
            "value_min": fmt(min(numeric)) if numeric else "",
            "value_max": fmt(max(numeric)) if numeric else "",
            "angle_reading": angle_reading(numeric) if relation == "angle" else "",
        }
        if relation == "angle" and numeric:
            row["angle_max_abs"] = fmt(max(abs(v) for v in numeric))
            row["deg_feasible"] = "yes" if all(
                abs(v) <= FULL_TURN_DEG * (1 + TOL) for v in numeric
            ) else "no"
            row["rad_feasible"] = "yes" if all(
                abs(v) <= FULL_TURN_RAD * (1 + TOL) for v in numeric
            ) else "no"
        rows.append(row)
    return rows


def angle_rows(names):
    """The angle-unit tally: one row per angle-named parameter."""
    rows = []
    for row in names:
        if row["relation"] != "angle":
            continue
        rows.append(
            {
                "name": row["name"],
                "occurrences": row["occurrences"],
                "value_min": row["value_min"],
                "value_max": row["value_max"],
                "max_abs": row.get("angle_max_abs", ""),
                "deg_feasible": row.get("deg_feasible", ""),
                "rad_feasible": row.get("rad_feasible", ""),
                "reading": row["angle_reading"],
            }
        )
    return rows


def summary_rows(values, names, files, revisions, angle):
    """The headline aggregates, one metric per row (derivable from CSVs)."""

    def count(predicate, rows):
        return sum(1 for row in rows if predicate(row))

    dimensional = [r for r in values if r["relation"] in ("radius", "diameter", "extent")]
    checked = [r for r in dimensional if r["bbox_ok"] in ("yes", "no")]
    fit = count(lambda r: r["bbox_ok"] == "yes", checked)
    length_radius = [
        r for r in values if r["relation"] in ("radius", "diameter", "extent")
        and r["family"] in ("radius", "length", "diameter", "depth", "thickness",
                            "width", "height")
    ]
    lr_checked = [r for r in length_radius if r["bbox_ok"] in ("yes", "no")]
    lr_fit = count(lambda r: r["bbox_ok"] == "yes", lr_checked)
    readings = collections.Counter(row["reading"] for row in angle)
    drivers = count(lambda r: r["verdict"] == "driver", revisions)
    strict_rows = [r for r in values if r["strict_ok"] in ("yes", "no")]
    rows = [
        {"metric": "parts_processed", "value": len(files)},
        {"metric": "parts_exported", "value": count(lambda r: r["export_status"] == "ok", files)},
        {"metric": "parts_export_error", "value": count(lambda r: str(r["export_status"]).startswith("error:") or r["export_status"] in ("timeout", "no-bbox", "missing"), files)},
        {"metric": "value_sites", "value": len(values)},
        {"metric": "dimensional_values", "value": len(dimensional)},
        {"metric": "dimensional_checked", "value": len(checked)},
        {"metric": "dimensional_fit", "value": fit},
        {"metric": "dimensional_violate", "value": len(checked) - fit},
        {"metric": "length_radius_values", "value": len(length_radius)},
        {"metric": "length_radius_checked", "value": len(lr_checked)},
        {"metric": "length_radius_fit", "value": lr_fit},
        {"metric": "length_radius_fit_pct", "value": fmt(100.0 * lr_fit / len(lr_checked)) if lr_checked else ""},
        {"metric": "material_values_unchecked", "value": len(length_radius) - len(lr_checked)},
        {"metric": "construction_values", "value": count(lambda r: r["name"] in CONSTRUCTION_NAMES, values)},
        {"metric": "strict_rule_values", "value": len(strict_rows)},
        {"metric": "strict_rule_violate", "value": count(lambda r: r["strict_ok"] == "no", strict_rows)},
        {"metric": "angle_names", "value": len(angle)},
        {"metric": "angle_reading_deg", "value": readings.get("deg", 0)},
        {"metric": "angle_reading_rad", "value": readings.get("rad", 0)},
        {"metric": "angle_reading_ambiguous", "value": readings.get("ambiguous", 0)},
        {"metric": "revision_rows", "value": len(revisions)},
        {"metric": "revision_drivers", "value": drivers},
        {"metric": "revision_advisory_drivers", "value": count(lambda r: r["verdict"] == "advisory-driver", revisions)},
        {"metric": "revision_inert", "value": count(lambda r: r["verdict"] in ("inert", "advisory-inert"), revisions)},
        {"metric": "revision_control_inert", "value": count(lambda r: r["verdict"] == "control-inert", revisions)},
        {"metric": "revision_control_changed", "value": count(lambda r: r["verdict"] == "control-changed", revisions)},
        {"metric": "revision_mesh_unavailable", "value": count(lambda r: r["verdict"] == "mesh-unavailable", revisions)},
        {"metric": "parameter_names", "value": len(names)},
    ]
    return rows


# --------------------------------------------------------------------------
# main


def run(args):
    stf = load_forensics()
    corpus_root = args.corpus_root
    parts = load_dev_parts(corpus_root)
    if args.limit:
        parts = parts[: args.limit]
    file_rows, measures_by_sha, values_by_sha = bbox_pass(
        parts, stf, args.time_cap, args.limit
    )
    values = value_rows(file_rows, measures_by_sha, values_by_sha)
    names = name_rows(values)
    angle = angle_rows(names)
    revisions = []
    if not args.no_revisions:
        pairs = []
        if not args.no_natural:
            pairs.extend(natural_pairs(corpus_root, load_manifest_index()))
            pairs.extend(manifest_group_pairs(parts))
        if not args.no_git:
            pairs.extend(git_pairs(corpus_root))
        print(f"revision pairs: {len(pairs)}", file=sys.stderr)
        revisions = revision_rows(pairs, stf, args.time_cap, args.pair_limit)
    summary = summary_rows(values, names, file_rows, revisions, angle)
    os.makedirs(args.out_dir, exist_ok=True)
    csv_write(os.path.join(args.out_dir, "spec-tree-oracle-files.csv"), file_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-oracle-values.csv"), values)
    csv_write(os.path.join(args.out_dir, "spec-tree-oracle-names.csv"), names)
    csv_write(os.path.join(args.out_dir, "spec-tree-oracle-angles.csv"), angle)
    csv_write(os.path.join(args.out_dir, "spec-tree-oracle-revisions.csv"), revisions)
    csv_write(os.path.join(args.out_dir, "spec-tree-oracle-summary.csv"), summary)
    print(f"parts: {len(file_rows)}  values: {len(values)}  names: {len(names)}")
    for row in summary:
        print(f"  {row['metric']:34} {row['value']}")
    print(f"data: {args.out_dir}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", default=DEFAULT_CORPUS)
    ap.add_argument("--out-dir", default=DATA_DIR)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--pair-limit", type=int, default=0)
    ap.add_argument("--time-cap", type=float, default=EXPORT_TIME_CAP)
    ap.add_argument("--no-revisions", action="store_true")
    ap.add_argument("--no-natural", action="store_true")
    ap.add_argument("--no-git", action="store_true")
    args = ap.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
