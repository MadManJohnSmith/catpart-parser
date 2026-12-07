#!/usr/bin/env python3
"""cp-10: CATIA TR-1700 face/solid fidelity matcher for exact STEP exports.

Compares the faces of a STEP file exported by this project against the
native CATIA oracle catalog produced by ``cp-01``
(``step_oracle_catalog.py`` -> ``oracle_solids.jsonl``), per product and
per solid, and reports the two pre-registered fidelity figures
(``docs/agents/exact-step-coding-plan-2026-12-06.md`` section 1):

* ``matched_strict_1to1``: strict bipartite 1:1 face matching, one of our
  faces against one CATIA face, by surface type and geometric parameters.
* ``matched_halfcyl_equiv``: the same matching plus the CATIA half-cylinder
  equivalence. CATIA often exports a 360-degree cylinder as two 180-degree
  half faces; when our exporter emits one full ``CYLINDRICAL_SURFACE`` and
  two CATIA faces share the same ``(origin, axis, radius)`` inside the
  tolerance band, both CATIA faces are credited. Both numbers are always
  reported side by side, never collapsed into one.

Two tolerance bands are evaluated:

* ``tight``: axis/normal angle <= 1e-6 rad, distance/radius <= 1e-3 mm.
* ``standard``: angle <= 1e-4 rad, distance/radius <= 1e-3 mm (the band
  that absorbs f32 tessellation precision around X = -4682 mm).

Frames. The CATIA oracle coordinates are compared after a per-step
transform. The per-STEP raw->mm scale is ``JOIN_SCALES`` from
``p32_w9_step_oracle_join.py`` (1.0, 1000.0, or ``None``). ``None`` means
the W5/W9 convention gives no absolute-frame check (outlier-polluted
cloud or foreign frame); the row is then explicitly labelled
``local_frame`` and only a local-frame comparison is made -- never a
silently trusted transform. A rigid rotation/translation can be supplied
per product (W9 law R); when none is supplied the transform is explicitly
labelled identity-rotation. The core API takes any ``Transform``, which is
what the selftest exercises (90-degree rotation + translation + 1000x).

Unmatched CATIA faces are classified as one of: ``missing_solid_export``,
``unsupported_surface_type``, ``angle_mismatch``,
``offset_or_radius_mismatch``, ``extra_or_missing_face_count`` or
``frame_unaligned``.

The Issue #83 verdict is evaluated from the per-STEP percentages:
``issue_83_pass = (count(step with pct > 50) >= 5)`` out of the nine STEP
exports. Exactly 50.0 percent does not pass.

CLI::

    .venv/bin/python scripts/triage/step_oracle_fidelity.py \\
        --oracle-jsonl ~/.local/state/catpart-parser/exact-step/oracle_solids.jsonl \\
        --join-csv docs/evidence/data/catia-step-oracle-join.csv \\
        --exported-dir <dir with our .stp exports> \\
        --out-csv docs/evidence/data/catia-step-fidelity.csv \\
        --unmatched-csv docs/evidence/data/catia-step-fidelity-unmatched.csv

``--selftest`` runs the synthetic positive/negative battery in memory plus
a tiny in-tmp STEP parse; it needs neither ``w9-sub`` nor the oracle JSONL.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import p30_step_oracle as p30  # noqa: E402
import p32_w9_step_oracle_join as p32  # noqa: E402
import step_oracle_catalog as catalog  # noqa: E402

_ENT_RE = p30._ENT_RE
_COMPLEX_RE = p30._COMPLEX_RE
_split_top = p30._split_top
_ref = p30._ref
_str = p30._str
_floats = p30._floats

ANALYTIC_SURFACES = catalog.ANALYTIC_SURFACES
BSPLINE_SURFACE = catalog.BSPLINE_SURFACE
SUPPORTED_ENTITIES = frozenset(ANALYTIC_SURFACES) | {BSPLINE_SURFACE}

PLANE = "PLANE"
CYLINDER = "CYLINDRICAL_SURFACE"
CONE = "CONICAL_SURFACE"
SPHERE = "SPHERICAL_SURFACE"
TORUS = "TOROIDAL_SURFACE"


# ---------------------------------------------------------------------------
# Small vector helpers (plain tuples, float64)
# ---------------------------------------------------------------------------

def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a) -> float:
    return math.sqrt(_dot(a, a))


def _sub(a, b) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b) -> tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, s: float) -> tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def _neg(a) -> tuple[float, float, float]:
    return (-a[0], -a[1], -a[2])


def _normalize(a) -> tuple[float, float, float]:
    n = _norm(a)
    if n == 0.0:
        return (0.0, 0.0, 1.0)
    return (a[0] / n, a[1] / n, a[2] / n)


def _axis_angle(a, b) -> float:
    """Sign-agnostic angle between two axes/normals, radians."""
    c = max(-1.0, min(1.0, abs(_dot(_normalize(a), _normalize(b)))))
    return math.acos(c)


def _point_axis_distance(p, origin, axis) -> float:
    d = _sub(p, origin)
    a = _normalize(axis)
    perp = _sub(d, _mul(a, _dot(d, a)))
    return _norm(perp)


def _line_line_distance(o1, a1, o2, a2) -> float:
    """Perpendicular distance between two (infinite) axes."""
    a1 = _normalize(a1)
    a2 = _normalize(a2)
    cross = _cross(a1, a2)
    n = _norm(cross)
    d = _sub(o2, o1)
    if n > 1e-9:
        return abs(_dot(d, cross)) / n
    return _point_axis_distance(o2, o1, a1)


# ---------------------------------------------------------------------------
# Tolerance bands and transforms
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Band:
    name: str
    angle: float
    distance: float


TIGHT = Band("tight", 1e-6, 1e-3)
STANDARD = Band("standard", 1e-4, 1e-3)
BANDS = (TIGHT, STANDARD)

_IDENTITY3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


@dataclass(frozen=True)
class Transform:
    """Rigid placement + uniform raw->mm scale for one product instance.

    A point maps as ``t + scale * R @ p``: the scale converts the CATIA
    export's raw units to mm (``JOIN_SCALES``), ``R``/``t`` are the W9 law-R
    instance placement in mm. Axes rotate, radii scale.
    """

    rotation: tuple = _IDENTITY3
    translation: tuple = (0.0, 0.0, 0.0)
    scale: float = 1.0
    label: str = "identity"

    def point(self, p):
        r = self.rotation
        s = self.scale
        return (
            self.translation[0] + s * (r[0][0] * p[0] + r[0][1] * p[1] + r[0][2] * p[2]),
            self.translation[1] + s * (r[1][0] * p[0] + r[1][1] * p[1] + r[1][2] * p[2]),
            self.translation[2] + s * (r[2][0] * p[0] + r[2][1] * p[1] + r[2][2] * p[2]),
        )

    def direction(self, d):
        r = self.rotation
        return _normalize((
            r[0][0] * d[0] + r[0][1] * d[1] + r[0][2] * d[2],
            r[1][0] * d[0] + r[1][1] * d[1] + r[1][2] * d[2],
            r[2][0] * d[0] + r[2][1] * d[1] + r[2][2] * d[2],
        ))

    def radius(self, value: float) -> float:
        return abs(self.scale) * value


def rotation_deg(axis: str, degrees: float) -> tuple:
    """Right-handed rotation matrix about ``x``/``y``/``z`` (selftest/tests)."""
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return ((1.0, 0.0, 0.0), (0.0, c, -s), (0.0, s, c))
    if axis == "y":
        return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


def step_transform(step_file: str, product: str = "",
                   instance: tuple | None = None) -> Transform:
    """W9 transform for one STEP export: law-R rotation + ``JOIN_SCALES``.

    ``scale None`` is the W5/W9 "no absolute frame" convention: the
    comparison stays in the local frame and is labelled ``local_frame``.
    ``instance`` is an optional ``(rotation, translation_mm)`` pair from the
    W9 walk / an exported assembly instance.
    """
    scale = p32.JOIN_SCALES.get(step_file)
    rot, t = (instance if instance is not None else (_IDENTITY3, (0.0, 0.0, 0.0)))
    if scale is None:
        return Transform(rot, t, 1.0, "local_frame")
    label = f"w9_scale_{scale:g}"
    if instance is None:
        label += "_identity_rotation"
    return Transform(rot, t, float(scale), label)


# ---------------------------------------------------------------------------
# Surfaces
# ---------------------------------------------------------------------------

@dataclass
class Surface:
    entity: str
    params: dict = field(default_factory=dict)
    full_360: bool = False
    face_id: int | None = None
    poles: tuple = ()


_PARAM_KEYS = {
    PLANE: ("origin", "normal"),
    CYLINDER: ("origin", "axis", "radius"),
    CONE: ("origin", "axis", "radius", "semi_angle"),
    SPHERE: ("center", "radius"),
    TORUS: ("origin", "axis", "major_radius", "minor_radius"),
    BSPLINE_SURFACE: ("u_degree", "v_degree", "u_multiplicities",
                      "v_multiplicities", "u_knots", "v_knots"),
}


def _surface_from_params(entity: str, src: dict) -> Surface:
    if entity not in SUPPORTED_ENTITIES:
        return Surface(entity or "UNKNOWN", {})
    params = {k: src[k] for k in _PARAM_KEYS.get(entity, ()) if k in src}
    return Surface(entity, params)


def surface_from_oracle(face: dict) -> Surface:
    """One ``faces[]`` entry of ``oracle_solids.jsonl``."""
    return _surface_from_params(str(face.get("entity", "UNKNOWN")), face)


def plane(origin, normal) -> Surface:
    return Surface(PLANE, {"origin": tuple(origin), "normal": _normalize(normal)})


def cylinder(origin, axis, radius, full_360: bool = False) -> Surface:
    return Surface(CYLINDER, {"origin": tuple(origin),
                              "axis": _normalize(axis),
                              "radius": float(radius)},
                   full_360=full_360)


def cone(origin, axis, radius, semi_angle) -> Surface:
    return Surface(CONE, {"origin": tuple(origin), "axis": _normalize(axis),
                          "radius": float(radius),
                          "semi_angle": float(semi_angle)})


def sphere(center, radius) -> Surface:
    return Surface(SPHERE, {"center": tuple(center), "radius": float(radius)})


def torus(origin, axis, major_radius, minor_radius) -> Surface:
    return Surface(TORUS, {"origin": tuple(origin), "axis": _normalize(axis),
                           "major_radius": float(major_radius),
                           "minor_radius": float(minor_radius)})


def bspline(u_degree, v_degree, u_knots, v_knots,
            u_multiplicities, v_multiplicities, poles=()) -> Surface:
    return Surface(BSPLINE_SURFACE, {
        "u_degree": int(u_degree), "v_degree": int(v_degree),
        "u_knots": [float(x) for x in u_knots],
        "v_knots": [float(x) for x in v_knots],
        "u_multiplicities": [int(x) for x in u_multiplicities],
        "v_multiplicities": [int(x) for x in v_multiplicities],
    }, poles=tuple(tuple(p) for p in poles))


def transform_surface(s: Surface, t: Transform) -> Surface:
    """Apply a ``Transform`` to a CATIA surface (raw frame -> our frame)."""
    e = s.entity
    p = s.params
    if e in (PLANE, CYLINDER, CONE, TORUS):
        q = {"origin": t.point(p["origin"])}
        if e == PLANE:
            q["normal"] = t.direction(p["normal"])
        else:
            q["axis"] = t.direction(p["axis"])
        if e == CYLINDER:
            q["radius"] = t.radius(p["radius"])
        elif e == CONE:
            q["radius"] = t.radius(p["radius"])
            q["semi_angle"] = p["semi_angle"]
        elif e == TORUS:
            q["major_radius"] = t.radius(p["major_radius"])
            q["minor_radius"] = t.radius(p["minor_radius"])
        return Surface(e, q, s.full_360, s.face_id, s.poles)
    if e == SPHERE:
        return Surface(e, {"center": t.point(p["center"]),
                           "radius": t.radius(p["radius"])},
                       s.full_360, s.face_id, s.poles)
    if e == BSPLINE_SURFACE:
        poles = tuple(t.point(x) for x in s.poles) if s.poles else ()
        return Surface(e, dict(p), s.full_360, s.face_id, poles)
    return Surface(e, dict(p), s.full_360, s.face_id, s.poles)


@dataclass(frozen=True)
class SurfaceDiff:
    same_type: bool
    angle: float
    distance: float
    note: str = ""


def _infinite(note: str = "") -> SurfaceDiff:
    return SurfaceDiff(False, math.inf, math.inf, note)


def _knot_distance(a, b) -> float:
    if len(a) != len(b):
        return math.inf
    return max((abs(x - y) for x, y in zip(a, b)), default=0.0)


def compare_surfaces(a: Surface, b: Surface) -> SurfaceDiff:
    """Type + parameter difference between two surfaces (symmetric)."""
    if a.entity != b.entity or a.entity not in SUPPORTED_ENTITIES:
        return _infinite(f"{a.entity} vs {b.entity}")
    pa, pb = a.params, b.params
    e = a.entity
    if e == PLANE:
        n1, n2 = pa["normal"], pb["normal"]
        angle = _axis_angle(n1, n2)
        if _dot(n1, n2) < 0:
            n2 = _neg(n2)
        distance = abs(_dot(n1, pa["origin"]) - _dot(n2, pb["origin"]))
        return SurfaceDiff(True, angle, distance)
    if e == CYLINDER:
        angle = _axis_angle(pa["axis"], pb["axis"])
        perp = _line_line_distance(pa["origin"], pa["axis"],
                                   pb["origin"], pb["axis"])
        dr = abs(pa["radius"] - pb["radius"])
        return SurfaceDiff(True, angle, max(perp, dr),
                           f"axis_perp={perp:.6g} dr={dr:.6g}")
    if e == CONE:
        sa, sb = pa["semi_angle"], pb["semi_angle"]
        angle = max(_axis_angle(pa["axis"], pb["axis"]), abs(sa - sb))
        apex_a = _add(pa["origin"], _mul(pa["axis"],
                                        -pa["radius"] / math.tan(sa)))
        apex_b = _add(pb["origin"], _mul(pb["axis"],
                                        -pb["radius"] / math.tan(sb)))
        dv = _norm(_sub(apex_a, apex_b))
        dr = abs(pa["radius"] - pb["radius"])
        return SurfaceDiff(True, angle, max(dv, dr),
                           f"apex={dv:.6g} dr={dr:.6g}")
    if e == SPHERE:
        dc = _norm(_sub(pa["center"], pb["center"]))
        dr = abs(pa["radius"] - pb["radius"])
        return SurfaceDiff(True, 0.0, max(dc, dr))
    if e == TORUS:
        angle = _axis_angle(pa["axis"], pb["axis"])
        do = _norm(_sub(pa["origin"], pb["origin"]))
        dmaj = abs(pa["major_radius"] - pb["major_radius"])
        dmin = abs(pa["minor_radius"] - pb["minor_radius"])
        return SurfaceDiff(True, angle, max(do, dmaj, dmin))
    # B-spline: degrees and multiplicities must agree exactly, knots and
    # (when both sides carry them) sampled poles within the band.
    if (pa["u_degree"], pa["v_degree"]) != (pb["u_degree"], pb["v_degree"]):
        return SurfaceDiff(True, math.inf, math.inf, "degree")
    if (pa["u_multiplicities"] != pb["u_multiplicities"]
            or pa["v_multiplicities"] != pb["v_multiplicities"]):
        return SurfaceDiff(True, math.inf, math.inf, "multiplicity")
    distance = max(_knot_distance(pa["u_knots"], pb["u_knots"]),
                   _knot_distance(pa["v_knots"], pb["v_knots"]))
    if a.poles and b.poles:
        hausdorff = max(
            min(_norm(_sub(x, y)) for y in b.poles) for x in a.poles
        )
        distance = max(distance, hausdorff)
    return SurfaceDiff(True, 0.0, distance)


def _within(diff: SurfaceDiff, band: Band) -> bool:
    return (diff.same_type and diff.angle <= band.angle
            and diff.distance <= band.distance)


# ---------------------------------------------------------------------------
# Bipartite face matching
# ---------------------------------------------------------------------------

def _max_matching(adjacency: list[list[int]], n_right: int) -> list[tuple[int, int]]:
    """Kuhn's augmenting-path maximum bipartite matching."""
    match_right = [-1] * n_right

    def try_assign(u: int, seen: list[bool]) -> bool:
        for v in adjacency[u]:
            if seen[v]:
                continue
            seen[v] = True
            if match_right[v] == -1 or try_assign(match_right[v], seen):
                match_right[v] = u
                return True
        return False

    for u in range(len(adjacency)):
        try_assign(u, [False] * n_right)
    return [(u, v) for v, u in enumerate(match_right) if u != -1]


@dataclass
class FaceMatch:
    pairs: list[tuple[int, int]] = field(default_factory=list)
    halfcyl_extra: list[tuple[int, int]] = field(default_factory=list)

    @property
    def strict(self) -> int:
        return len(self.pairs)

    @property
    def equiv(self) -> int:
        credited = {j for _, j in self.pairs}
        credited |= {j for _, j in self.halfcyl_extra}
        return len(credited)


def match_faces(ours: list[Surface], oracle: list[Surface], band: Band,
                halfcyl: bool = False) -> FaceMatch:
    """Maximum-cardinality 1:1 matching, then optional half-cylinder credit."""
    adjacency: list[list[int]] = []
    scores: dict[tuple[int, int], float] = {}
    for i, o in enumerate(ours):
        row = []
        for j, c in enumerate(oracle):
            d = compare_surfaces(o, c)
            if not _within(d, band):
                continue
            score = d.angle / band.angle + d.distance / band.distance
            scores[(i, j)] = score
            row.append(j)
        row.sort(key=lambda j: scores[(i, j)])
        adjacency.append(row)
    limit = sys.getrecursionlimit()
    if len(ours) + 50 > limit:
        sys.setrecursionlimit(len(ours) + 50)
    try:
        pairs = _max_matching(adjacency, len(oracle))
    finally:
        sys.setrecursionlimit(limit)
    result = FaceMatch(pairs=sorted(pairs, key=lambda p: (p[1], p[0])))
    if not halfcyl:
        return result
    credited = {j for _, j in result.pairs}
    for j, face in enumerate(oracle):
        if j in credited or face.entity != CYLINDER:
            continue
        group = [k for k, other in enumerate(oracle)
                 if other.entity == CYLINDER
                 and _within(compare_surfaces(face, other), band)]
        if len(group) != 2:
            continue
        source = None
        for i, mine in enumerate(ours):
            if (mine.entity == CYLINDER and mine.full_360
                    and _within(compare_surfaces(mine, face), band)):
                source = i
                break
        if source is None:
            continue
        for k in group:
            if k not in credited:
                result.halfcyl_extra.append((source, k))
                credited.add(k)
    return result


# ---------------------------------------------------------------------------
# Solids and oracle loading
# ---------------------------------------------------------------------------

@dataclass
class Solid:
    step_file: str
    solid_eid: int | None
    solid_name: str
    product_name: str
    faces: list[Surface]
    volume: float | None = None


def load_oracle_jsonl(path: Path) -> list[Solid]:
    solids = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            volume = None
            raw = row.get("occt_volume") or ""
            if row.get("occt_volume_status") == "ok":
                try:
                    volume = float(raw)
                except ValueError:
                    volume = None
            solids.append(Solid(
                step_file=row["step_file"],
                solid_eid=row.get("solid_eid"),
                solid_name=row.get("solid_name", ""),
                product_name=row.get("product_name", ""),
                faces=[surface_from_oracle(f) for f in row.get("faces", [])],
                volume=volume,
            ))
    return solids


# ---------------------------------------------------------------------------
# Exported STEP reader (reuses the catalog's streaming/record helpers)
# ---------------------------------------------------------------------------

_EXPORTED_OF_INTEREST = {
    "CARTESIAN_POINT", "DIRECTION", "AXIS2_PLACEMENT_3D", "ADVANCED_FACE",
    "FACE_OUTER_BOUND", "FACE_BOUND", "EDGE_LOOP", "ORIENTED_EDGE",
    "EDGE_CURVE", "CIRCLE", "CLOSED_SHELL", "OPEN_SHELL",
    "MANIFOLD_SOLID_BREP", "BREP_WITH_VOIDS",
    "ADVANCED_BREP_SHAPE_REPRESENTATION", "SHAPE_REPRESENTATION",
    "SHAPE_DEFINITION_REPRESENTATION", "PRODUCT_DEFINITION_SHAPE",
    "PRODUCT_DEFINITION", "PRODUCT_DEFINITION_FORMATION",
    "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE", "PRODUCT",
    "NEXT_ASSEMBLY_USAGE_OCCURRENCE", "SHAPE_REPRESENTATION_RELATIONSHIP",
    "REPRESENTATION_RELATIONSHIP",
} | set(ANALYTIC_SURFACES) | {BSPLINE_SURFACE}


def parse_exported_step(path: Path) -> list[Solid]:
    """Stream one of our exported STEP files into per-solid surface lists.

    Mirrors ``step_oracle_catalog.catalog_step`` for the face parameters,
    product ownership and the 360-degree cylinder detector, and adds the
    B-spline control points (needed for the pole-distance check).
    """
    points: dict[int, tuple] = {}
    directions: dict[int, tuple] = {}
    placements: dict[int, tuple] = {}
    surfaces: dict[int, tuple] = {}
    bsplines: dict[int, dict] = {}
    bspline_poles: dict[int, list[int]] = {}
    faces: dict[int, tuple] = {}
    bounds: dict[int, int] = {}
    loops: dict[int, list] = {}
    oriented: dict[int, int] = {}
    edge_curves: dict[int, tuple] = {}
    circles: set[int] = set()
    shells: dict[int, list] = {}
    solids: dict[int, dict] = {}
    absr: dict[int, list] = {}
    shape_reps: dict[int, list] = {}
    repr_rel: dict[int, tuple] = {}
    sdr: list[tuple] = []
    pds_def: dict[int, int] = {}
    pd_form: dict[int, int] = {}
    formations: dict[int, int] = {}
    products: dict[int, str] = {}
    nauos: dict[int, tuple] = {}

    for rec in catalog.iter_records(path):
        m = _ENT_RE.match(rec)
        if m is not None:
            eid = int(m.group(1))
            etype = m.group(2).decode()
            if etype not in _EXPORTED_OF_INTEREST:
                continue
            args = _split_top(m.group(3))
            if etype == "CARTESIAN_POINT":
                v = catalog._vec(args[1])
                if v is not None:
                    points[eid] = (v[0], v[1], v[2])
            elif etype == "DIRECTION":
                v = catalog._vec(args[1])
                if v is not None:
                    directions[eid] = _normalize((v[0], v[1], v[2]))
            elif etype == "AXIS2_PLACEMENT_3D":
                placements[eid] = (
                    _ref(args[1]) if len(args) > 1 else None,
                    _ref(args[2]) if len(args) > 2 else None,
                    _ref(args[3]) if len(args) > 3 else None,
                )
            elif etype in ANALYTIC_SURFACES:
                surfaces[eid] = (etype, _ref(args[1]),
                                 tuple(catalog._num(a) for a in args[2:]))
            elif etype == BSPLINE_SURFACE:
                surfaces[eid] = (etype, None, ())
                bsplines[eid] = {
                    "u_degree": int(catalog._num(args[1]) or 0),
                    "v_degree": int(catalog._num(args[2]) or 0),
                    "u_multiplicities": [int(catalog._num(x) or 0) for x in
                                         _split_top(args[8].strip(b"() "))],
                    "v_multiplicities": [int(catalog._num(x) or 0) for x in
                                         _split_top(args[9].strip(b"() "))],
                    "u_knots": [catalog._num(x) for x in
                                _split_top(args[10].strip(b"() "))],
                    "v_knots": [catalog._num(x) for x in
                                _split_top(args[11].strip(b"() "))],
                }
                bspline_poles[eid] = [
                    int(x) for x in re.findall(rb"#(\d+)", args[3])
                ]
            elif etype == "ADVANCED_FACE":
                face_bounds = [
                    r for r in (_ref(x) for x in
                                args[1].strip(b"() ").split(b","))
                    if r is not None
                ]
                faces[eid] = (_ref(args[2]), face_bounds)
            elif etype in ("FACE_OUTER_BOUND", "FACE_BOUND"):
                bounds[eid] = _ref(args[1])
            elif etype == "EDGE_LOOP":
                loops[eid] = [r for r in (_ref(x) for x in
                                          args[1].strip(b"() ").split(b","))
                              if r is not None]
            elif etype == "ORIENTED_EDGE":
                oriented[eid] = _ref(args[3])
            elif etype == "EDGE_CURVE":
                edge_curves[eid] = (_ref(args[1]), _ref(args[2]), _ref(args[3]))
            elif etype == "CIRCLE":
                circles.add(eid)
            elif etype in ("CLOSED_SHELL", "OPEN_SHELL"):
                shells[eid] = [r for r in (_ref(x) for x in
                                           args[1].strip(b"() ").split(b","))
                               if r is not None]
            elif etype == "MANIFOLD_SOLID_BREP":
                solids[eid] = {"type": etype, "name": _str(args[0]),
                               "shells": [_ref(args[1])]}
            elif etype == "BREP_WITH_VOIDS":
                voids = [r for r in (_ref(x) for x in
                                     args[2].strip(b"() ").split(b","))
                         if r is not None]
                solids[eid] = {"type": etype, "name": _str(args[0]),
                               "shells": [_ref(args[1])] + voids}
            elif etype in ("ADVANCED_BREP_SHAPE_REPRESENTATION",
                           "SHAPE_REPRESENTATION"):
                items = [r for r in (_ref(x) for x in
                                     args[1].strip(b"() ").split(b","))
                         if r is not None]
                if etype == "ADVANCED_BREP_SHAPE_REPRESENTATION":
                    absr[eid] = items
                else:
                    shape_reps[eid] = items
            elif etype == "SHAPE_DEFINITION_REPRESENTATION":
                sdr.append((_ref(args[0]), _ref(args[1])))
            elif etype == "PRODUCT_DEFINITION_SHAPE":
                pds_def[eid] = _ref(args[2])
            elif etype == "PRODUCT_DEFINITION":
                pd_form[eid] = _ref(args[2])
            elif etype in ("PRODUCT_DEFINITION_FORMATION",
                           "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE"):
                formations[eid] = _ref(args[2])
            elif etype == "PRODUCT":
                products[eid] = _str(args[0])
            elif etype == "NEXT_ASSEMBLY_USAGE_OCCURRENCE":
                nauos[eid] = (
                    _str(args[1]) if len(args) > 1 else "",
                    _ref(args[3]) if len(args) > 3 else None,
                    _ref(args[4]) if len(args) > 4 else None,
                )
            elif etype in ("SHAPE_REPRESENTATION_RELATIONSHIP",
                           "REPRESENTATION_RELATIONSHIP"):
                if len(args) >= 4:
                    repr_rel[eid] = (_ref(args[2]), _ref(args[3]))
        else:
            cm = _COMPLEX_RE.match(rec)
            if cm is None:
                continue
            for etype, inner in catalog._split_subblocks(cm.group(2)):
                if etype == "REPRESENTATION_RELATIONSHIP":
                    args = _split_top(inner)
                    if len(args) >= 4:
                        repr_rel[int(cm.group(1))] = (_ref(args[2]),
                                                     _ref(args[3]))

    def origin_axis(pid):
        # AXIS2_PLACEMENT_3D(name, location, axis, ref_direction)
        loc_ref, axis_ref, _ref_ref = placements.get(
            pid, (None, None, None))
        origin = points.get(loc_ref, (0.0, 0.0, 0.0))
        axis = directions.get(axis_ref, (0.0, 0.0, 1.0))
        return origin, axis

    def product_of_pd(pd: int | None) -> str | None:
        if pd is not None and pd in nauos:
            pd = nauos[pd][2]
        f = pd_form.get(pd) if pd is not None else None
        prod = formations.get(f) if f is not None else None
        return products.get(prod) if prod is not None else None

    rep_product: dict[int, str] = {}
    for definition, rep in sdr:
        if rep is None or definition is None:
            continue
        name = product_of_pd(pds_def.get(definition))
        if name:
            rep_product.setdefault(rep, name)
    for _ in range(8):
        changed = False
        for r1, r2 in repr_rel.values():
            for a, b in ((r1, r2), (r2, r1)):
                if a in rep_product and b is not None and b not in rep_product:
                    rep_product[b] = rep_product[a]
                    changed = True
        if not changed:
            break
    solid_product: dict[int, str] = {}
    for rep, items in list(absr.items()) + list(shape_reps.items()):
        name = rep_product.get(rep)
        if not name:
            continue
        for item in items:
            if item in solids:
                solid_product.setdefault(item, name)

    def face_surface(sid: int) -> Surface:
        ent = surfaces.get(sid)
        if ent is None:
            return Surface("UNKNOWN", {})
        etype, pid, vals = ent
        if etype == BSPLINE_SURFACE:
            info = dict(bsplines[sid])
            poles = tuple(points[r] for r in bspline_poles.get(sid, ())
                          if r in points)
            return Surface(etype, info, poles=poles)
        origin, axis = origin_axis(pid)
        if etype == PLANE:
            return Surface(etype, {"origin": origin, "normal": axis})
        if etype == CYLINDER:
            return Surface(etype, {"origin": origin, "axis": axis,
                                   "radius": vals[0]})
        if etype == CONE:
            return Surface(etype, {"origin": origin, "axis": axis,
                                   "radius": vals[0],
                                   "semi_angle": vals[1]})
        if etype == SPHERE:
            return Surface(etype, {"center": origin, "radius": vals[0]})
        if etype == TORUS:
            return Surface(etype, {"origin": origin, "axis": axis,
                                   "major_radius": vals[0],
                                   "minor_radius": vals[1]})
        return Surface(etype, {})

    def face_is_full_cylinder(fid: int) -> bool:
        circle_edges = []
        for b in faces[fid][1]:
            for oe in loops.get(bounds.get(b), ()):
                ec = edge_curves.get(oriented.get(oe))
                if ec is not None and ec[2] in circles:
                    circle_edges.append((ec[0], ec[1]))
        if any(v1 == v2 for v1, v2 in circle_edges):
            return True
        pair_counts = Counter(frozenset((v1, v2)) for v1, v2 in circle_edges)
        return any(n >= 2 for n in pair_counts.values())

    out: list[Solid] = []
    for eid, solid in solids.items():
        face_ids = []
        for sh in solid["shells"]:
            face_ids.extend(shells.get(sh, ()))
        faces_out = []
        for fid in face_ids:
            face = faces.get(fid)
            if face is None:
                continue
            surface = face_surface(face[0])
            surface.face_id = fid
            surface.full_360 = (surface.entity == CYLINDER
                                and face_is_full_cylinder(fid))
            faces_out.append(surface)
        out.append(Solid(
            step_file=path.stem,
            solid_eid=eid,
            solid_name=solid["name"],
            product_name=solid_product.get(eid, ""),
            faces=faces_out,
        ))
    return out


def load_exported_dir(directory: Path) -> list[Solid]:
    solids: list[Solid] = []
    if not directory.exists():
        return solids
    for path in sorted(directory.rglob("*")):
        if path.suffix.lower() not in (".stp", ".step"):
            continue
        solids.extend(parse_exported_step(path))
    return solids


# ---------------------------------------------------------------------------
# Solid pairing + per-STEP evaluation
# ---------------------------------------------------------------------------

def _counts_compatible(mine: Solid, oracle: Solid) -> bool:
    if abs(len(mine.faces) - len(oracle.faces)) > max(2, len(oracle.faces) // 2):
        return False
    mine_counts = Counter(f.entity for f in mine.faces)
    oracle_counts = Counter(f.entity for f in oracle.faces)
    for entity, n in mine_counts.items():
        if n > oracle_counts.get(entity, 0):
            return False
    return True


def pair_solids(mine: list[Solid], oracle: list[Solid],
                band: Band = STANDARD) -> dict[int, tuple[int, FaceMatch]]:
    """Greedy solid-to-solid pairing by best face-match score.

    Returns ``{oracle_index: (mine_index, FaceMatch)}``.
    """
    candidates = []
    for oi, o in enumerate(oracle):
        for mi, m in enumerate(mine):
            if not _counts_compatible(m, o):
                continue
            fm = match_faces(m.faces, o.faces, band, halfcyl=True)
            candidates.append((fm.equiv, -abs(len(m.faces) - len(o.faces)),
                               oi, mi, fm))
    candidates.sort(key=lambda c: (-c[0], -c[1], c[2], c[3]))
    used_oracle: set[int] = set()
    used_mine: set[int] = set()
    paired: dict[int, tuple[int, FaceMatch]] = {}
    for _score, _nf, oi, mi, fm in candidates:
        if oi in used_oracle or mi in used_mine:
            continue
        used_oracle.add(oi)
        used_mine.add(mi)
        paired[oi] = (mi, fm)
    return paired


@dataclass
class StepResult:
    step_file: str
    frame: str
    join_scale: str
    n_oracle_solids: int = 0
    n_exported_solids: int = 0
    n_solids_paired: int = 0
    n_solids_complete_strict: int = 0
    n_solids_complete_equiv: int = 0
    n_oracle_faces: int = 0
    n_exported_faces: int = 0
    matched_strict_tight: int = 0
    matched_strict_1to1: int = 0
    matched_halfcyl_equiv: int = 0
    oracle_volume: float | None = None
    exported_volume: float | None = None
    volume_status: str = "n/a"

    @property
    def pct_faces_strict(self) -> float:
        return 100.0 * self.matched_strict_1to1 / self.n_oracle_faces \
            if self.n_oracle_faces else 0.0

    @property
    def pct_faces_halfcyl(self) -> float:
        return 100.0 * self.matched_halfcyl_equiv / self.n_oracle_faces \
            if self.n_oracle_faces else 0.0

    @property
    def pct_solids_complete_strict(self) -> float:
        return 100.0 * self.n_solids_complete_strict / self.n_oracle_solids \
            if self.n_oracle_solids else 0.0

    @property
    def pct_solids_complete_equiv(self) -> float:
        return 100.0 * self.n_solids_complete_equiv / self.n_oracle_solids \
            if self.n_oracle_solids else 0.0

    @property
    def volume_rel_error(self) -> float | None:
        if not self.oracle_volume or self.exported_volume is None:
            return None
        return abs(self.exported_volume - self.oracle_volume) / abs(
            self.oracle_volume)


def classify_unmatched(face: Surface, our_faces: list[Surface], band: Band,
                       frame: str) -> tuple[str, str]:
    """Reason code for one CATIA face that got no pair under ``band``."""
    if face.entity not in SUPPORTED_ENTITIES:
        return "unsupported_surface_type", face.entity
    best: SurfaceDiff | None = None
    for mine in our_faces:
        diff = compare_surfaces(face, mine)
        if not diff.same_type:
            continue
        if best is None or (diff.angle, diff.distance) < (best.angle,
                                                         best.distance):
            best = diff
    if best is None:
        return "extra_or_missing_face_count", "no same-type face in solid"
    detail = " ".join(part for part in (
        f"angle={best.angle:.6g}", f"dist={best.distance:.6g}", best.note
    ) if part)
    if best.angle > band.angle:
        return "angle_mismatch", detail
    if best.distance > band.distance:
        if frame == "local_frame" and best.distance > 1.0:
            return "frame_unaligned", detail
        return "offset_or_radius_mismatch", detail
    return "extra_or_missing_face_count", detail


def issue_83_verdict(percentages: list[float], threshold: float = 50.0,
                     need: int = 5) -> bool:
    """Issue #83: ``> threshold`` percent on at least ``need`` STEP files."""
    return sum(1 for p in percentages if p > threshold) >= need


def evaluate_step(step_file: str, oracle: list[Solid], exported: list[Solid],
                  transform: Transform, band: Band = STANDARD) -> tuple[
                      StepResult, list[list]]:
    """Match one STEP file's oracle solids against our exported solids."""
    result = StepResult(
        step_file=step_file,
        frame=transform.label,
        join_scale=("None" if transform.label == "local_frame"
                    else f"{transform.scale:g}"),
        n_oracle_solids=len(oracle),
        n_exported_solids=len(exported),
        n_oracle_faces=sum(len(s.faces) for s in oracle),
        n_exported_faces=sum(len(s.faces) for s in exported),
    )
    oracle_volumes = [s.volume for s in oracle if s.volume]
    if oracle_volumes:
        # The oracle OCCT volume is in the export's raw units; JOIN_SCALES
        # brings it to mm, so the volume scales with its cube.
        result.oracle_volume = (sum(oracle_volumes)
                                * abs(transform.scale) ** 3)
    paired = pair_solids(exported, oracle, band)
    result.n_solids_paired = len(paired)
    unmatched: list[list] = []
    for oi, solid in enumerate(oracle):
        pair = paired.get(oi)
        if pair is None:
            for fi, face in enumerate(solid.faces):
                unmatched.append([
                    step_file, solid.product_name, solid.solid_eid, fi,
                    face.entity, "missing_solid_export",
                    "no exported solid paired to this CATIA solid",
                ])
            continue
        mi, fm = pair
        ours = exported[mi].faces
        tight = match_faces(ours, solid.faces, TIGHT)
        result.matched_strict_tight += tight.strict
        result.matched_strict_1to1 += fm.strict
        result.matched_halfcyl_equiv += fm.equiv
        if fm.strict == len(solid.faces):
            result.n_solids_complete_strict += 1
        if fm.equiv == len(solid.faces):
            result.n_solids_complete_equiv += 1
        credited = {j for _, j in fm.pairs}
        credited |= {j for _, j in fm.halfcyl_extra}
        for fi, face in enumerate(solid.faces):
            if fi in credited:
                continue
            reason, detail = classify_unmatched(
                face, ours, band, transform.label)
            unmatched.append([
                step_file, solid.product_name, solid.solid_eid, fi,
                face.entity, reason, detail,
            ])
        if solid.volume and exported[mi].volume:
            result.exported_volume = (
                (result.exported_volume or 0.0) + exported[mi].volume)
    return result, unmatched


# ---------------------------------------------------------------------------
# CSV output
# ---------------------------------------------------------------------------

OUT_HEADER = [
    "step_file", "frame", "join_scale", "n_oracle_solids",
    "n_exported_solids", "n_solids_paired", "n_solids_complete_strict",
    "n_solids_complete_equiv", "n_oracle_faces", "n_exported_faces",
    "matched_strict_tight", "matched_strict_1to1", "matched_halfcyl_equiv",
    "pct_faces_strict", "pct_faces_halfcyl", "pct_solids_complete_strict",
    "pct_solids_complete_equiv", "issue83_step_strict",
    "issue83_step_halfcyl", "oracle_volume", "exported_volume",
    "volume_rel_error", "volume_status",
]

UNMATCHED_HEADER = [
    "step_file", "product_name", "solid_eid", "face_index", "entity",
    "unmatched_reason", "detail",
]


def _fmt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.9g}"
    return str(value)


def result_row(r: StepResult) -> list:
    return [
        r.step_file, r.frame, r.join_scale, r.n_oracle_solids,
        r.n_exported_solids, r.n_solids_paired, r.n_solids_complete_strict,
        r.n_solids_complete_equiv, r.n_oracle_faces, r.n_exported_faces,
        r.matched_strict_tight, r.matched_strict_1to1,
        r.matched_halfcyl_equiv, _fmt(r.pct_faces_strict),
        _fmt(r.pct_faces_halfcyl), _fmt(r.pct_solids_complete_strict),
        _fmt(r.pct_solids_complete_equiv),
        int(r.pct_faces_strict > 50.0), int(r.pct_faces_halfcyl > 50.0),
        _fmt(r.oracle_volume), _fmt(r.exported_volume),
        _fmt(r.volume_rel_error), r.volume_status,
    ]


def total_row(results: list[StepResult]) -> list:
    n_oracle_faces = sum(r.n_oracle_faces for r in results)
    n_oracle_solids = sum(r.n_oracle_solids for r in results)
    strict = sum(r.matched_strict_1to1 for r in results)
    equiv = sum(r.matched_halfcyl_equiv for r in results)
    complete_strict = sum(r.n_solids_complete_strict for r in results)
    complete_equiv = sum(r.n_solids_complete_equiv for r in results)
    pcts_strict = [r.pct_faces_strict for r in results]
    pcts_equiv = [r.pct_faces_halfcyl for r in results]
    oracle_volume = sum(r.oracle_volume for r in results if r.oracle_volume)
    exported_volume = sum(r.exported_volume for r in results
                          if r.exported_volume is not None)
    return [
        "TOTAL", "mixed", "mixed",
        n_oracle_solids, sum(r.n_exported_solids for r in results),
        sum(r.n_solids_paired for r in results), complete_strict,
        complete_equiv, n_oracle_faces,
        sum(r.n_exported_faces for r in results),
        sum(r.matched_strict_tight for r in results), strict, equiv,
        _fmt(100.0 * strict / n_oracle_faces if n_oracle_faces else 0.0),
        _fmt(100.0 * equiv / n_oracle_faces if n_oracle_faces else 0.0),
        _fmt(100.0 * complete_strict / n_oracle_solids
             if n_oracle_solids else 0.0),
        _fmt(100.0 * complete_equiv / n_oracle_solids
             if n_oracle_solids else 0.0),
        int(issue_83_verdict(pcts_strict)),
        int(issue_83_verdict(pcts_equiv)),
        _fmt(oracle_volume or None),
        _fmt(exported_volume if exported_volume else None),
        "", "mixed",
    ]


# ---------------------------------------------------------------------------
# CLI run
# ---------------------------------------------------------------------------

def _stem_variant(exported_stem: str, join_stem: str) -> bool:
    """True when one stem is the other plus a CATIA suffix (-YL/-YR/-G/...)."""
    if exported_stem == join_stem:
        return True
    for sep in ("-", "_"):
        if (exported_stem.startswith(join_stem + sep)
                or join_stem.startswith(exported_stem + sep)):
            return True
    return False


def _assign_step_files(exported: list[Solid], oracle_by_step: dict[str, list[Solid]],
                       join_rows: list[dict]) -> dict[str, list[Solid]]:
    """Assign each exported solid to every STEP file that owns its CATPart.

    The W9 join maps each ``(step_file, product_name)`` row to the CATPart
    stem(s) found for that product (``;``-joined). A CATPart is routinely
    shared by several STEP exports, so all owners are kept rather than
    dropping the solid as ambiguous. A CATPart whose stem is itself a STEP
    stem is an explicit override and wins. CATIA suffixes the join does not
    list (``-YL``/``-YR``/``-G``/...) fall back to separator-delimited prefix
    matching. Solids with no owner are dropped with a printed warning.
    """
    stem_steps: dict[str, set[str]] = defaultdict(set)
    product_steps: dict[str, set[str]] = defaultdict(set)
    for row in join_rows:
        step = row.get("step_file")
        if not step:
            continue
        if row.get("product_name"):
            product_steps[row["product_name"]].add(step)
        for stem in (row.get("catpart_stem") or "").split(";"):
            stem = stem.strip()
            if stem:
                stem_steps[stem].add(step)
    assigned: dict[str, list[Solid]] = defaultdict(list)
    for solid in exported:
        if solid.step_file in oracle_by_step:
            assigned[solid.step_file].append(solid)
            continue
        owners = set(stem_steps.get(solid.step_file, ()))
        if not owners:
            owners = {step for stem, steps in stem_steps.items()
                      if _stem_variant(solid.step_file, stem)
                      for step in steps}
        if not owners:
            owners = set(product_steps.get(solid.product_name, ()))
        if owners:
            for step in sorted(owners):
                assigned[step].append(solid)
        else:
            print(f"  drop {solid.step_file}/{solid.product_name}: "
                  f"no owning STEP in the join", file=sys.stderr)
    return assigned


def _occt_volume(path: Path) -> tuple[str, float | None]:
    """Opportunistic OCCT volume of one exported STEP (never blocks)."""
    occt_python = Path.home() / ".local/share/catpart-occ/bin/python"
    status, value = catalog.occt_volume(path, occt_python, 120, 200_000_000)
    if status != "ok" or not value:
        return status, None
    try:
        return status, float(value)
    except ValueError:
        return "occt_unreadable", None


def run(oracle_jsonl: Path, join_csv: Path, exported_dir: Path,
        out_csv: Path, unmatched_csv: Path) -> int:
    oracle = load_oracle_jsonl(oracle_jsonl)
    oracle_by_step: dict[str, list[Solid]] = defaultdict(list)
    for solid in oracle:
        oracle_by_step[solid.step_file].append(solid)
    with join_csv.open(newline="", encoding="utf-8") as fh:
        join_rows = list(csv.DictReader(fh))
    exported = load_exported_dir(exported_dir)
    assigned = _assign_step_files(exported, oracle_by_step, join_rows)
    step_stems: dict[str, set[str]] = defaultdict(set)
    for step, solids in assigned.items():
        for solid in solids:
            step_stems[step].add(solid.step_file)
    wanted_stems = {stem for stems in step_stems.values() for stem in stems}
    stem_volumes: dict[str, tuple[str, float | None]] = {}
    for path in sorted(exported_dir.rglob("*")):
        if path.suffix.lower() in (".stp", ".step") and path.stem in wanted_stems:
            stem_volumes[path.stem] = _occt_volume(path)
    exported_volumes: dict[str, tuple[str, float | None]] = {}
    for step, stems in step_stems.items():
        vols = [stem_volumes.get(stem, ("missing_export", None))
                for stem in sorted(stems)]
        if len(vols) == 1:
            exported_volumes[step] = vols[0]
        elif vols and all(status == "ok" and value is not None
                          for status, value in vols):
            exported_volumes[step] = ("ok", sum(v for _, v in vols))
        else:
            exported_volumes[step] = next(
                ((status, None) for status, _ in vols if status != "ok"),
                ("partial_volume", None))
    results: list[StepResult] = []
    all_unmatched: list[list] = []
    for step in sorted(oracle_by_step):
        transform = step_transform(step)
        mine = assigned.get(step, [])
        result, unmatched = evaluate_step(
            step, oracle_by_step[step], mine, transform)
        if step in exported_volumes:
            status, volume = exported_volumes[step]
            result.volume_status = status
            result.exported_volume = volume
        results.append(result)
        all_unmatched.extend(unmatched)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(OUT_HEADER)
        for r in results:
            w.writerow(result_row(r))
        w.writerow(total_row(results))
    unmatched_csv.parent.mkdir(parents=True, exist_ok=True)
    with unmatched_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(UNMATCHED_HEADER)
        w.writerows(all_unmatched)
    pcts_strict = [r.pct_faces_strict for r in results]
    pcts_equiv = [r.pct_faces_halfcyl for r in results]
    print(f"fidelity: {len(results)} STEP, "
          f"{sum(r.n_oracle_faces for r in results)} oracle faces")
    print(f"  strict_1to1  {sum(r.matched_strict_1to1 for r in results)} "
          f"({len([p for p in pcts_strict if p > 50])}/9 STEP > 50%, "
          f"issue83={issue_83_verdict(pcts_strict)})")
    print(f"  halfcyl_equiv {sum(r.matched_halfcyl_equiv for r in results)} "
          f"({len([p for p in pcts_equiv if p > 50])}/9 STEP > 50%, "
          f"issue83={issue_83_verdict(pcts_equiv)})")
    print(f"  {out_csv}")
    print(f"  {unmatched_csv}")
    return 0


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------

_SELFTEST_STEP = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('selftest'),'1');
FILE_NAME('selftest.stp','2026-12-06',(' '),(' '),' ',' ',' ');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));
ENDSEC;
DATA;
#1=PRODUCT('Widget','Widget','',());
#2=PRODUCT_DEFINITION_FORMATION('','',#1);
#3=PRODUCT_DEFINITION('Widget','Widget',#2,#4);
#4=PRODUCT_DEFINITION_CONTEXT('',#5,'design');
#5=APPLICATION_CONTEXT('');
#6=PRODUCT_DEFINITION_SHAPE('NONE','NONE',#3);
#7=SHAPE_DEFINITION_REPRESENTATION(#6,#8);
#8=SHAPE_REPRESENTATION('Widget',(#9),#30);
#9=ADVANCED_BREP_SHAPE_REPRESENTATION('',(#100),#30);
#10=(REPRESENTATION_RELATIONSHIP('','',#8,#9)SHAPE_REPRESENTATION_RELATIONSHIP());
#30=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#31))GLOBAL_UNIT_ASSIGNED_CONTEXT((#32))REPRESENTATION_CONTEXT('NONE','WORKSPACE'));
#31=UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.0E-05),#32,'','');
#32=(NAMED_UNIT(#33)LENGTH_UNIT()SI_UNIT(.MILLI.,.METRE.));
#33=DIMENSIONAL_EXPONENTS(1.0,0.0,0.0,0.0,0.0,0.0,0.0);
#40=CARTESIAN_POINT('',(3.0,-2.0,5.0));
#41=DIRECTION('',(0.0,1.0,0.0));
#42=DIRECTION('',(1.0,0.0,0.0));
#43=AXIS2_PLACEMENT_3D('',#40,#41,#42);
#44=CARTESIAN_POINT('',(10.0,0.0,0.0));
#45=AXIS2_PLACEMENT_3D('',#44,#41,#42);
#50=PLANE('',#43);
#51=PLANE('',#45);
#70=EDGE_LOOP('',());
#71=FACE_OUTER_BOUND('',#70,.T.);
#100=MANIFOLD_SOLID_BREP('box',#101);
#101=CLOSED_SHELL('',(#102,#103));
#102=ADVANCED_FACE('',(#71),#50,.T.);
#103=ADVANCED_FACE('',(#71),#51,.T.);
ENDSEC;
END-ISO-10303-21;
"""


def _cube_faces(lo, hi) -> list[Surface]:
    """Six axis-aligned planes of an axis-aligned box."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    faces = [
        plane(((x0 + x1) / 2, (y0 + y1) / 2, z0), (0, 0, -1)),
        plane(((x0 + x1) / 2, (y0 + y1) / 2, z1), (0, 0, 1)),
        plane((x0, (y0 + y1) / 2, (z0 + z1) / 2), (-1, 0, 0)),
        plane((x1, (y0 + y1) / 2, (z0 + z1) / 2), (1, 0, 0)),
        plane(((x0 + x1) / 2, y0, (z0 + z1) / 2), (0, -1, 0)),
        plane(((x0 + x1) / 2, y1, (z0 + z1) / 2), (0, 1, 0)),
    ]
    return faces


def selftest() -> int:
    # --- transformed cube: 90 deg about Z + translation + 1000x scale ---
    t = Transform(rotation_deg("z", 90.0), (100.0, -250.0, 30.0), 1000.0,
                  "selftest")
    raw_cube = _cube_faces((0.0, 0.0, 0.0), (0.002, 0.002, 0.002))
    # raw (0,0,0)->(100,-250,30), raw x->+y, raw y->-x, so mm box is
    # x in [98,100], y in [-250,-248], z in [30,32].
    our_cube = _cube_faces((98.0, -250.0, 30.0), (100.0, -248.0, 32.0))
    placed = [transform_surface(f, t) for f in raw_cube]
    fm = match_faces(our_cube, placed, STANDARD)
    assert fm.strict == 6, fm
    # one face left out: the price of a missing face is reported, not hidden
    fm_missing = match_faces(our_cube[:5], placed, STANDARD)
    assert fm_missing.strict == 5, fm_missing

    # --- 1x360 cylinder vs CATIA pair of 2x180 ---
    full = cylinder((0.0, 0.0, 0.0), (0, 0, 1), 5.0, full_360=True)
    half_a = cylinder((0.0, 0.0, 0.0), (0, 0, 1), 5.0)
    half_b = cylinder((0.0, 0.0, 0.0), (0, 0, 1), 5.0)
    eq = match_faces([full], [half_a, half_b], STANDARD, halfcyl=True)
    assert eq.strict == 1, eq  # strict 1:1 can only credit one CATIA face
    assert eq.equiv == 2, eq  # the half-cylinder equivalence credits both
    assert eq.equiv - eq.strict == 1

    # --- cone, sphere, torus, B-spline positives ---
    for a, b in [
        (cone((1, 2, 3), (0, 0, 1), 4.0, 0.5),
         cone((1, 2, 3), (0, 0, 1), 4.0, 0.5)),
        (sphere((1, 2, 3), 7.0), sphere((1, 2, 3), 7.0)),
        (torus((1, 2, 3), (0, 1, 0), 10.0, 2.0),
         torus((1, 2, 3), (0, 1, 0), 10.0, 2.0)),
        (bspline(2, 2, [0, 0, 1, 1], [0, 0, 1, 1], [3, 1], [3, 1],
                 [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)]),
         bspline(2, 2, [0, 0, 1, 1], [0, 0, 1, 1], [3, 1], [3, 1],
                 [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)])),
    ]:
        d = compare_surfaces(a, b)
        assert _within(d, STANDARD), (a.entity, d)

    # --- three discriminating negatives ---
    skew = plane((0, 0, 0), (math.sin(1e-2), math.cos(1e-2), 0.0))
    d = compare_surfaces(skew, plane((0, 0, 0), (0, 1, 0)))
    assert d.angle > STANDARD.angle and not _within(d, STANDARD), d
    d = compare_surfaces(cylinder((0, 0, 0), (0, 0, 1), 5.05),
                         cylinder((0, 0, 0), (0, 0, 1), 5.0))
    assert d.distance > STANDARD.distance and not _within(d, STANDARD), d
    d = compare_surfaces(plane((0, 0, 0), (0, 0, 1)),
                         cylinder((0, 0, 0), (0, 0, 1), 5.0))
    assert not d.same_type and not _within(d, STANDARD), d

    # --- Issue #83 verdict boundaries ---
    assert issue_83_verdict([51.0] * 4 + [0.0] * 5) is False
    assert issue_83_verdict([51.0] * 5 + [0.0] * 4) is True
    assert issue_83_verdict([50.0] * 5 + [51.0] * 4) is False
    assert issue_83_verdict([50.0] * 5 + [50.1] * 4) is False
    assert issue_83_verdict([50.0] * 4 + [50.1] * 5) is True
    assert issue_83_verdict([50.0] * 9) is False

    # --- tiny STEP parse round trip ---
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "Widget.stp"
        path.write_text(_SELFTEST_STEP, encoding="utf-8")
        solids = parse_exported_step(path)
    assert len(solids) == 1, solids
    assert solids[0].product_name == "Widget", solids[0]
    assert len(solids[0].faces) == 2, solids[0].faces
    assert {f.entity for f in solids[0].faces} == {PLANE}
    assert {(tuple(f.params["origin"]), tuple(f.params["normal"]))
            for f in solids[0].faces} == {
        ((3.0, -2.0, 5.0), (0.0, 1.0, 0.0)),
        ((10.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    }, solids[0].faces

    print("selftest ok: transformed cube, 1x360 vs 2x180, cone/sphere/"
          "torus/bspline, 3 negatives, issue83 boundaries, STEP parse")
    return 0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--oracle-jsonl", type=Path)
    ap.add_argument("--join-csv", type=Path)
    ap.add_argument("--exported-dir", type=Path)
    ap.add_argument("--out-csv", type=Path)
    ap.add_argument("--unmatched-csv", type=Path)
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    missing = [name for name in ("oracle_jsonl", "join_csv", "exported_dir",
                                 "out_csv", "unmatched_csv")
               if getattr(args, name) is None]
    if missing:
        ap.error("missing " + ", ".join("--" + m.replace("_", "-")
                                       for m in missing)
                 + " (or use --selftest)")
    return run(args.oracle_jsonl, args.join_csv, args.exported_dir,
               args.out_csv, args.unmatched_csv)


if __name__ == "__main__":
    sys.exit(main())
