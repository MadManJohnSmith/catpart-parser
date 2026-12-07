#!/usr/bin/env python3
"""cp-01: streaming CATIA STEP oracle catalog + W9 join.

Read-only, one ``.stp`` at a time. For every ``MANIFOLD_SOLID_BREP`` and
``BREP_WITH_VOIDS`` in the nine TR-1700 CATIA STEP exports it records the
owning product (via ``ADVANCED_BREP_SHAPE_REPRESENTATION`` ->
``SHAPE_REPRESENTATION`` -> ``SHAPE_DEFINITION_REPRESENTATION`` ->
``PRODUCT_DEFINITION_SHAPE`` -> ``PRODUCT_DEFINITION`` ->
``PRODUCT_DEFINITION_FORMATION`` -> ``PRODUCT``), the file unit clause and
``UNCERTAINTY_MEASURE_WITH_UNIT`` value, the exact per-surface face counts
and parameters, the CATIA 360-degree cylinder convention, a cumulative
ceiling band per solid, and (optionally) an OCCT volume.

Run mode writes the runtime JSONL (never committed) plus the two
committed evidence CSVs. ``--selftest`` pins the parser and the 360-degree
detector on a synthetic fixture.

Reproduce (gallifrey)::

    systemd-run --user --scope -p MemoryMax=8G -p MemorySwapMax=0 \\
      .venv/bin/python scripts/triage/step_oracle_catalog.py \\
      --steps-dir ~/.local/state/catpart-parser/w9-sub/<snapshot> \\
      --w9-dir    ~/.local/state/catpart-parser/w9-sub/<snapshot> \\
      --out-jsonl ~/.local/state/catpart-parser/exact-step/oracle_solids.jsonl \\
      --summary-csv docs/evidence/data/catia-step-oracle-summary.csv \\
      --join-csv    docs/evidence/data/catia-step-oracle-join.csv
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import p30_step_oracle as p30  # noqa: E402
import p32_w9_step_oracle_join as p32  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"

_ENT_RE = p30._ENT_RE
_COMPLEX_RE = p30._COMPLEX_RE
_split_top = p30._split_top
_ref = p30._ref
_str = p30._str
_floats = p30._floats

#: Surface entities counted by name; everything else is ``other_surface``.
ANALYTIC_SURFACES = (
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
)
BSPLINE_SURFACE = "B_SPLINE_SURFACE_WITH_KNOTS"
SURFACE_CATEGORY = {
    "PLANE": "plane",
    "CYLINDRICAL_SURFACE": "cylindrical",
    "CONICAL_SURFACE": "conical",
    "SPHERICAL_SURFACE": "spherical",
    "TOROIDAL_SURFACE": "toroidal",
    BSPLINE_SURFACE: "bspline",
}

#: Signals handled by the streaming reader. Everything else is discarded
#: unparsed, which is what keeps the 314 MB export inside MemoryMax=8G.
_OF_INTEREST = {
    "CARTESIAN_POINT",
    "DIRECTION",
    "AXIS2_PLACEMENT_3D",
    "ADVANCED_FACE",
    "FACE_OUTER_BOUND",
    "FACE_BOUND",
    "EDGE_LOOP",
    "ORIENTED_EDGE",
    "EDGE_CURVE",
    "CIRCLE",
    "VERTEX_POINT",
    "CLOSED_SHELL",
    "OPEN_SHELL",
    "MANIFOLD_SOLID_BREP",
    "BREP_WITH_VOIDS",
    "ADVANCED_BREP_SHAPE_REPRESENTATION",
    "SHAPE_REPRESENTATION",
    "SHAPE_DEFINITION_REPRESENTATION",
    "PRODUCT_DEFINITION_SHAPE",
    "PRODUCT_DEFINITION",
    "PRODUCT_DEFINITION_FORMATION",
    "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE",
    "PRODUCT",
    "NEXT_ASSEMBLY_USAGE_OCCURRENCE",
    "SI_UNIT",
    "UNCERTAINTY_MEASURE_WITH_UNIT",
    "SHAPE_REPRESENTATION_RELATIONSHIP",
    "REPRESENTATION_RELATIONSHIP",
} | set(ANALYTIC_SURFACES) | {BSPLINE_SURFACE}

_CEILING_ORDER = (
    "planar_only",
    "planar_cyl",
    "five_analytic",
    "analytic_plus_bspline",
    "other_surface",
)


# ---------------------------------------------------------------------------
# Streaming STEP reader
# ---------------------------------------------------------------------------

def iter_records(path: Path):
    """Yield one complete ISO 10303-21 record (bytes) at a time.

    Records may span lines: a line is buffered until the pending record
    ends with ``;``. Lines before ``DATA`` (HEADER, FILE_NAME strings with
    embedded semicolons) never start with ``#`` and are skipped.
    """
    buf = b""
    with open(path, "rb") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            if buf:
                buf = buf + b" " + line
            else:
                if not line.startswith(b"#"):
                    continue
                buf = line
            if not buf.endswith(b";"):
                continue
            rec, buf = buf, b""
            yield rec


def _split_subblocks(inner: bytes) -> list[tuple[str, bytes]]:
    """Split a complex-entity body into ``(TYPE, args)`` sub-blocks."""
    out: list[tuple[str, bytes]] = []
    i, n = 0, len(inner)
    while i < n:
        while i < n and not (65 <= inner[i] <= 90 or inner[i] == 95):
            i += 1
        start = i
        while i < n and (65 <= inner[i] <= 90 or inner[i] == 95 or 48 <= inner[i] <= 57):
            i += 1
        etype = inner[start:i].decode()
        while i < n and inner[i] != 0x28:
            i += 1
        if i >= n:
            break
        depth, j = 0, i
        while j < n:
            if inner[j] == 0x28:
                depth += 1
            elif inner[j] == 0x29:
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append((etype, inner[i + 1:j]))
        i = j + 1
    return out


def _num(arg: bytes) -> float | None:
    try:
        return float(arg.strip())
    except ValueError:
        return None


def _vec(arg: bytes) -> list[float] | None:
    try:
        vals = _floats(arg)
    except ValueError:
        return None
    return vals


# ---------------------------------------------------------------------------
# One-file catalog
# ---------------------------------------------------------------------------

def catalog_step(path: Path) -> dict:
    """Stream one STEP file and return its catalog (skeleton of the JSONL)."""
    points: dict[int, tuple] = {}
    directions: dict[int, tuple] = {}
    placements: dict[int, tuple] = {}
    surfaces: dict[int, tuple] = {}          # sid -> (type, placement, values)
    bsplines: dict[int, dict] = {}
    faces: dict[int, tuple] = {}             # fid -> (surface, [bounds])
    bounds: dict[int, int] = {}
    loops: dict[int, list] = {}
    oriented: dict[int, tuple] = {}          # oe -> (edge, orientation)
    edge_curves: dict[int, tuple] = {}       # ec -> (v1, v2, curve, same_sense)
    circles: dict[int, int] = {}             # circle -> placement ref
    vertices: dict[int, int] = {}            # vertex -> point ref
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
    unit_clauses: Counter = Counter()
    uncertainties: Counter = Counter()

    for rec in iter_records(path):
        m = _ENT_RE.match(rec)
        if m is not None:
            eid = int(m.group(1))
            etype = m.group(2).decode()
            if etype not in _OF_INTEREST:
                continue
            args = _split_top(m.group(3))
            if etype == "CARTESIAN_POINT":
                v = _vec(args[1])
                if v is not None:
                    points[eid] = (v[0], v[1], v[2])
            elif etype == "DIRECTION":
                v = _vec(args[1])
                if v is not None:
                    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
                    directions[eid] = (v[0] / n, v[1] / n, v[2] / n)
            elif etype == "AXIS2_PLACEMENT_3D":
                placements[eid] = (
                    _ref(args[1]) if len(args) > 1 else None,
                    _ref(args[2]) if len(args) > 2 else None,
                    _ref(args[3]) if len(args) > 3 else None,
                )
            elif etype in ANALYTIC_SURFACES:
                vals = tuple(_num(a) for a in args[2:])
                surfaces[eid] = (etype, _ref(args[1]), vals)
            elif etype == BSPLINE_SURFACE:
                surfaces[eid] = (etype, None, ())
                bsplines[eid] = {
                    "u_degree": int(_num(args[1]) or 0),
                    "v_degree": int(_num(args[2]) or 0),
                    "u_multiplicities": [int(_num(x) or 0)
                                         for x in _split_top(args[8].strip(b"() "))],
                    "v_multiplicities": [int(_num(x) or 0)
                                         for x in _split_top(args[9].strip(b"() "))],
                    "u_knots": [_num(x) for x in _split_top(args[10].strip(b"() "))],
                    "v_knots": [_num(x) for x in _split_top(args[11].strip(b"() "))],
                }
            elif etype == "ADVANCED_FACE":
                face_bounds = [r for r in (_ref(x) for x in args[1].strip(b"() ").split(b","))
                               if r is not None]
                faces[eid] = (_ref(args[2]), face_bounds)
            elif etype in ("FACE_OUTER_BOUND", "FACE_BOUND"):
                bounds[eid] = _ref(args[1])
            elif etype == "EDGE_LOOP":
                loops[eid] = [r for r in (_ref(x) for x in args[1].strip(b"() ").split(b","))
                              if r is not None]
            elif etype == "ORIENTED_EDGE":
                oriented[eid] = (_ref(args[3]),
                                 len(args) > 4 and args[4].strip() == b".T.")
            elif etype == "EDGE_CURVE":
                edge_curves[eid] = (_ref(args[1]), _ref(args[2]), _ref(args[3]),
                                    len(args) > 4 and args[4].strip() == b".T.")
            elif etype == "CIRCLE":
                circles[eid] = _ref(args[1])
            elif etype == "VERTEX_POINT":
                vertices[eid] = _ref(args[1])
            elif etype in ("CLOSED_SHELL", "OPEN_SHELL"):
                shells[eid] = [r for r in (_ref(x) for x in args[1].strip(b"() ").split(b","))
                               if r is not None]
            elif etype == "MANIFOLD_SOLID_BREP":
                solids[eid] = {"type": etype, "name": _str(args[0]),
                               "shells": [_ref(args[1])]}
            elif etype == "BREP_WITH_VOIDS":
                voids = [r for r in (_ref(x) for x in args[2].strip(b"() ").split(b","))
                         if r is not None]
                solids[eid] = {"type": etype, "name": _str(args[0]),
                               "shells": [_ref(args[1])] + voids}
            elif etype in ("ADVANCED_BREP_SHAPE_REPRESENTATION",
                           "SHAPE_REPRESENTATION"):
                items = [r for r in (_ref(x) for x in args[1].strip(b"() ").split(b","))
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
            elif etype == "SI_UNIT":
                if len(args) >= 2 and args[1].strip() == b".METRE.":
                    unit_clauses[f"SI_UNIT({args[0].strip().decode()},.METRE.)"] += 1
            elif etype == "UNCERTAINTY_MEASURE_WITH_UNIT":
                mm = re.search(rb"LENGTH_MEASURE\(([^)]*)\)", args[0])
                if mm:
                    uncertainties[mm.group(1).decode().strip()] += 1
            elif etype in ("SHAPE_REPRESENTATION_RELATIONSHIP",
                           "REPRESENTATION_RELATIONSHIP"):
                if len(args) >= 4:
                    repr_rel[eid] = (_ref(args[2]), _ref(args[3]))
        else:
            cm = _COMPLEX_RE.match(rec)
            if cm is None:
                continue
            for etype, inner in _split_subblocks(cm.group(2)):
                if etype == "REPRESENTATION_RELATIONSHIP":
                    args = _split_top(inner)
                    if len(args) >= 4:
                        repr_rel[int(cm.group(1))] = (_ref(args[2]), _ref(args[3]))
                elif etype == "SI_UNIT":
                    args = _split_top(inner)
                    if len(args) >= 2 and args[1].strip() == b".METRE.":
                        prefix = args[0].strip().decode()
                        unit_clauses[f"SI_UNIT({prefix},.METRE.)"] += 1
                elif etype == "UNCERTAINTY_MEASURE_WITH_UNIT":
                    args = _split_top(inner)
                    mm = re.search(rb"LENGTH_MEASURE\(([^)]*)\)", args[0])
                    if mm:
                        uncertainties[mm.group(1).decode().strip()] += 1

    # --- resolve placements -------------------------------------------------
    def origin_axis(pid):
        # AXIS2_PLACEMENT_3D(name, location, axis, ref_direction)
        loc_ref, axis_ref, ref_ref = placements.get(pid, (None, None, None))
        origin = points.get(loc_ref, (0.0, 0.0, 0.0))
        axis = directions.get(axis_ref, (0.0, 0.0, 1.0))
        return origin, axis

    # --- product ownership --------------------------------------------------
    def product_of_pd(pd: int | None) -> str | None:
        if pd is not None and pd in nauos:
            pd = nauos[pd][2]  # PDS may define the instance, not the product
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
    # propagate across REPRESENTATION_RELATIONSHIP pairs (ABSR <-> SR)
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

    # --- per-face surface parameters ---------------------------------------
    def surface_params(sid: int) -> dict:
        ent = surfaces.get(sid)
        if ent is None:
            return {"entity": "UNKNOWN"}
        etype, pid, vals = ent
        out: dict = {"entity": etype}
        if etype == BSPLINE_SURFACE:
            out.update(bsplines[sid])
            return out
        origin, axis = origin_axis(pid)
        if etype == "PLANE":
            out["origin"] = list(origin)
            out["normal"] = list(axis)
        elif etype == "CYLINDRICAL_SURFACE":
            out["origin"] = list(origin)
            out["axis"] = list(axis)
            out["radius"] = vals[0]
        elif etype == "CONICAL_SURFACE":
            out["origin"] = list(origin)
            out["axis"] = list(axis)
            out["radius"] = vals[0]
            out["semi_angle"] = vals[1]
        elif etype == "SPHERICAL_SURFACE":
            out["center"] = list(origin)
            out["radius"] = vals[0]
        elif etype == "TOROIDAL_SURFACE":
            out["origin"] = list(origin)
            out["axis"] = list(axis)
            out["major_radius"] = vals[0]
            out["minor_radius"] = vals[1]
        return out

    def category(sid: int) -> str:
        ent = surfaces.get(sid)
        if ent is None:
            return "other_surface"
        return SURFACE_CATEGORY.get(ent[0], "other_surface")

    def face_is_full_cylinder(fid: int) -> bool:
        """360-degree test: one closed circle edge, or two circle edges
        whose union closes on the same vertex pair."""
        circle_edges = []
        for b in faces[fid][1]:
            for oe in loops.get(bounds.get(b), ()):
                ec = edge_curves.get(oriented.get(oe, (None, None))[0])
                if ec is not None and ec[2] in circles:
                    circle_edges.append((ec[0], ec[1]))
        if any(v1 == v2 for v1, v2 in circle_edges):
            return True
        pair_counts = Counter(frozenset((v1, v2)) for v1, v2 in circle_edges)
        return any(n >= 2 for n in pair_counts.values())

    # --- assemble solids ----------------------------------------------------
    solid_rows = []
    file_counts: Counter = Counter()
    file_faces = 0
    for eid, solid in solids.items():
        face_ids = []
        for sh in solid["shells"]:
            face_ids.extend(shells.get(sh, ()))
        counts: Counter = Counter()
        cyl_groups: dict[tuple, list[tuple[int, bool]]] = defaultdict(list)
        params_faces = []
        for fid in face_ids:
            face = faces.get(fid)
            sid = face[0] if face else None
            cat = category(sid) if sid is not None else "other_surface"
            counts[cat] += 1
            prm = surface_params(sid) if sid is not None else {"entity": "UNKNOWN"}
            if cat == "cylindrical":
                axial, angular = cylinder_face_extent(
                    fid, prm["origin"], prm["axis"],
                    faces=faces, bounds=bounds, loops=loops,
                    oriented=oriented, edge_curves=edge_curves,
                    circles=circles, placements=placements, points=points,
                    directions=directions, vertices=vertices)
                if axial is not None:
                    prm["axial_range"] = list(axial)
                if angular is not None:
                    prm["angular_range"] = list(angular)
            params_faces.append(prm)
            if cat == "cylindrical":
                key = (
                    tuple(round(x, 6) for x in prm["origin"]),
                    tuple(round(x, 6) for x in prm["axis"]),
                    round(prm["radius"], 6),
                )
                cyl_groups[key].append((fid, face_is_full_cylinder(fid)))
        n_faces = sum(counts.values())
        full_faces = sum(1 for faces_ in cyl_groups.values()
                         for _fid, full in faces_ if full)
        paired_groups = sum(
            1 for group in cyl_groups.values()
            if len(group) == 2 and not any(full for _fid, full in group)
        )
        band = ceiling_band(counts, n_faces)
        row = {
            "step_file": path.stem,
            "solid_eid": eid,
            "solid_type": solid["type"],
            "solid_name": solid["name"],
            "product_name": solid_product.get(eid, ""),
            "unit_clause": ";".join(sorted(unit_clauses)),
            "uncertainty_value": ";".join(sorted(uncertainties)),
            "n_faces": n_faces,
            "counts": dict(counts),
            "ceiling_class": band,
            "cyl_single_360_faces": full_faces,
            "cyl_paired_180_groups": paired_groups,
            "faces": params_faces,
        }
        solid_rows.append(row)
        file_faces += n_faces
        file_counts.update(counts)
        file_counts["solids"] += 1
        file_counts["brep_with_voids"] += solid["type"] == "BREP_WITH_VOIDS"
        file_counts[f"band_{band}"] += 1
        file_counts["cyl_single_360_faces"] += full_faces
        file_counts["cyl_paired_180_groups"] += paired_groups

    instances = []
    for _eid, (name, parent_pd, _child_pd) in nauos.items():
        instances.append({"name": name,
                          "parent_product": product_of_pd(parent_pd) or ""})
    return {
        "step_file": path.stem,
        "unit_clauses": sorted(unit_clauses),
        "uncertainties": sorted(uncertainties),
        "counts": file_counts,
        "n_faces": file_faces,
        "solid_rows": solid_rows,
        "instances": instances,
    }


# ---------------------------------------------------------------------------
# Cylindrical face extents (axial range + angular interval)
# ---------------------------------------------------------------------------

def _dot3(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross3(a, b) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _norm3(a) -> float:
    return math.sqrt(_dot3(a, a))


def _normalize3(a) -> tuple[float, float, float]:
    n = _norm3(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n else (0.0, 0.0, 1.0)


def canonical_basis(axis) -> tuple[tuple, tuple]:
    """Deterministic perpendicular basis for an axis (stable across files)."""
    a = _normalize3(axis)
    helper = (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0)
    e1 = _normalize3(_cross3(helper, a))
    e2 = _cross3(a, e1)
    return e1, e2


def _angle_deg(point, center, e1, e2) -> float:
    v = (point[0] - center[0], point[1] - center[1], point[2] - center[2])
    return math.degrees(math.atan2(_dot3(v, e2), _dot3(v, e1))) % 360.0


def cylinder_face_extent(
    fid: int, origin, axis, *,
    faces: dict, bounds: dict, loops: dict, oriented: dict,
    edge_curves: dict, circles: dict, placements: dict,
    points: dict, directions: dict, vertices: dict,
) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
    """``(axial_range, angular_interval)`` of one cylindrical face.

    ``axial_range`` is relative to ``origin`` along ``axis`` (projection of
    every boundary vertex). ``angular_interval`` is ``(start_deg, span_deg)``
    in ``canonical_basis(axis)``, taken from the widest circular boundary arc
    in its true traversal direction (EDGE_CURVE.same_sense XOR
    ORIENTED_EDGE.orientation, relative to the circle's own axis): the top
    and bottom arcs of one cylindrical face bound the same interval traversed
    in opposite directions, so the widest arc is the face's interval.
    """
    a = _normalize3(axis)
    e1, e2 = canonical_basis(a)
    axial: list[float] = []
    arcs: list[tuple[float, float]] = []
    for b in faces[fid][1]:
        for oe in loops.get(bounds.get(b), ()):
            edge_ref, orient = oriented.get(oe, (None, None))
            ec = edge_curves.get(edge_ref)
            if ec is None:
                continue
            v1, v2, curve, same = ec
            for v in (v1, v2):
                pid = vertices.get(v)
                if pid in points:
                    axial.append(_dot3(points[pid], a))
            if curve not in circles:
                continue
            p1, p2 = points.get(vertices.get(v1)), points.get(vertices.get(v2))
            if p1 is None or p2 is None:
                continue
            circ = placements.get(circles[curve], (None, None, None))
            center = points.get(circ[0])
            caxis = directions.get(circ[1])
            xref = directions.get(circ[2])
            if center is None or caxis is None or xref is None:
                continue
            if v1 == v2:
                arcs.append((_angle_deg(p1, center, e1, e2), 360.0))
                continue
            yref = _cross3(caxis, xref)
            a1 = math.degrees(math.atan2(
                _dot3((p1[0] - center[0], p1[1] - center[1], p1[2] - center[2]), yref),
                _dot3((p1[0] - center[0], p1[1] - center[1], p1[2] - center[2]), xref)))
            a2 = math.degrees(math.atan2(
                _dot3((p2[0] - center[0], p2[1] - center[1], p2[2] - center[2]), yref),
                _dot3((p2[0] - center[0], p2[1] - center[1], p2[2] - center[2]), xref)))
            ccw = bool(orient) == bool(same)
            # the oriented edge starts at v1 only when orientation is true
            a_start, a_end = (a1, a2) if orient else (a2, a1)
            if ccw:
                span = (a_end - a_start) % 360.0
            else:
                span = (a_start - a_end) % 360.0
            start = _angle_deg(p1 if orient else p2, origin, e1, e2)
            if _dot3(caxis, a) < 0:
                ccw = not ccw
            arcs.append((start if ccw else start - span, span))
    axial_range = ((min(axial) - _dot3(origin, a),
                    max(axial) - _dot3(origin, a)) if axial else None)
    angular = None
    if arcs:
        start, span = max(arcs, key=lambda arc: arc[1])
        angular = (start % 360.0, span)
    return axial_range, angular


def ceiling_band(counts: Counter, n_faces: int) -> str:
    """Cumulative ceiling band: exactly one band per solid."""
    if n_faces == 0:
        return "other_surface"
    if counts.get("other_surface"):
        return "other_surface"
    if counts.get("bspline"):
        return "analytic_plus_bspline"
    if counts.get("conical") or counts.get("spherical") or counts.get("toroidal"):
        return "five_analytic"
    if counts.get("cylindrical"):
        return "planar_cyl"
    return "planar_only"


# ---------------------------------------------------------------------------
# W9 walk (same walk as p31._walk_counts, caches shared across roots)
# ---------------------------------------------------------------------------

def walk_roots(docs: dict[str, bytes], roots: list[str]) -> dict[str, list[dict]]:
    import catpart.fixtures_assembly as fa

    records_cache: dict[str, list] = {}
    table_cache: dict[str, dict | None] = {}

    def records_for(name: str):
        if name not in records_cache:
            data = docs.get(name)
            records_cache[name] = fa.parse_position_matrix_records(data) if data else []
        return records_cache[name]

    def table_for(name: str):
        if name not in table_cache:
            data = docs.get(name)
            pool = fa.scan_structure_pool(data) if data else None
            table_cache[name] = fa.read_product_name_table(pool[2]) if pool else None
        return table_cache[name]

    body_docs: dict[bytes, set[str]] = defaultdict(set)
    for name in docs:
        for rec in records_for(name):
            body_docs[rec["matrix"]].add(name)
    shared = {b for b, d in body_docs.items() if len(d) >= 2}

    out: dict[str, list[dict]] = {}
    for root in roots:
        rows: list[dict] = []
        visiting: set[str] = set()

        def visit(name: str, depth: int):
            table = table_for(name)
            if table is None or name not in docs or name in visiting:
                return
            child_tables = {
                child: ct["names"]
                for child in table["names"]
                if (ct := table_for(child)) is not None
            }
            own = fa.own_instance_names(table["names"], child_tables)
            placement = fa._name_table_placement(
                records_for(name), n_own=len(own), shared_bodies=shared
            )
            visiting.add(name)
            try:
                for child in own:
                    row = {"name": child, "depth": depth, "placing_doc": name}
                    row.update(placement)
                    rows.append(row)
                    if child in docs:
                        visit(child, depth + 1)
            finally:
                visiting.remove(name)

        visit(root, 0)
        out[root] = rows
    return out


# ---------------------------------------------------------------------------
# OCCT volume (opportunistic, never blocks the catalog)
# ---------------------------------------------------------------------------

_OCC_SCRIPT = r"""
import sys
from OCP.STEPControl import STEPControl_Reader
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
r = STEPControl_Reader()
if r.ReadFile(sys.argv[1]) != 1:
    print("read-fail"); raise SystemExit(0)
r.TransferRoots()
props = GProp_GProps()
for shape in r.OneShape().Solids():
    BRepGProp.VolumeProperties_s(shape, props)
print(repr(props.Mass()))
"""


def occt_volume(path: Path, occt_python: Path, timeout: int, max_bytes: int) -> tuple[str, str]:
    if not occt_python.exists():
        return "occt_unavailable", ""
    if path.stat().st_size > max_bytes:
        return "skipped_size", ""
    try:
        proc = subprocess.run(
            [str(occt_python), "-c", _OCC_SCRIPT, str(path)],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return "timeout", ""
    except OSError:
        return "occt_unavailable", ""
    if proc.returncode != 0:
        return "occt_unavailable", ""
    value = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    return ("ok", value) if value and value != "read-fail" else ("occt_unavailable", "")


# ---------------------------------------------------------------------------
# Summary / join writers
# ---------------------------------------------------------------------------

SUMMARY_HEADER = [
    "step_file", "walk_root", "join_scale", "unit_clause", "uncertainty_value",
    "n_solids", "n_brep_with_voids", "n_faces", "n_plane", "n_cylindrical",
    "n_conical", "n_spherical", "n_toroidal", "n_bspline", "n_other_surface",
    "solids_planar_only", "solids_planar_cyl", "solids_five_analytic",
    "solids_analytic_bspline", "solids_other", "cyl_single_360_faces",
    "cyl_paired_180_groups", "occt_volume_status",
]

JOIN_HEADER = [
    "step_file", "product_name", "catpart_stem", "catpart_found",
    "walk_instances", "n_solids", "n_faces", "n_plane", "n_cylindrical",
    "n_conical", "n_spherical", "n_toroidal", "n_bspline", "n_other_surface",
    "ceiling_class",
]


def summary_row(cat: dict, occt_status: str) -> list:
    c = cat["counts"]
    return [
        cat["step_file"], p32.JOIN_ROOTS.get(cat["step_file"], ""),
        p32.JOIN_SCALES.get(cat["step_file"], ""),
        ";".join(cat["unit_clauses"]) or "none",
        ";".join(cat["uncertainties"]) or "none",
        c["solids"], c["brep_with_voids"], cat["n_faces"],
        c["plane"], c["cylindrical"], c["conical"], c["spherical"],
        c["toroidal"], c["bspline"], c["other_surface"],
        c["band_planar_only"], c["band_planar_cyl"], c["band_five_analytic"],
        c["band_analytic_plus_bspline"], c["band_other_surface"],
        c["cyl_single_360_faces"], c["cyl_paired_180_groups"], occt_status,
    ]


def total_row(cats: list[dict], occt_statuses: list[str]) -> list:
    rows = [summary_row(c, "") for c in cats]
    total = ["TOTAL", "nine-step-exports", "mixed", "mixed", "mixed"]
    for col in range(5, len(SUMMARY_HEADER) - 1):
        total.append(sum(int(r[col] or 0) for r in rows))
    distinct = sorted({s for s in occt_statuses if s})
    total.append(";".join(distinct) if distinct else "occt_unavailable")
    return total


def write_join_rows(cats: list[dict], walk: dict[str, list[dict]],
                    catpart_stems: set[str]) -> list[list]:
    sorted_stems = sorted(catpart_stems)
    rows = []
    for cat in cats:
        root = p32.JOIN_ROOTS.get(cat["step_file"], "")
        walk_rows = walk.get(root, [])
        by_product: dict[str, list[dict]] = defaultdict(list)
        for solid in cat["solid_rows"]:
            by_product[solid["product_name"]].append(solid)
        for product in sorted(by_product):
            solids = by_product[product]
            counts: Counter = Counter()
            n_faces = 0
            for solid in solids:
                counts.update(solid["counts"])
                n_faces += solid["n_faces"]
            # CATIA part files carry suffixes the STEP product name lacks
            # (-YL/-YR/-G...): exact stem first, else separator-delimited
            # prefix. Several matches are kept semicolon-joined.
            matches = []
            if product:
                if product in catpart_stems:
                    matches = [product]
                else:
                    matches = [
                        s for s in sorted_stems
                        if s.startswith(product + "-") or s.startswith(product + "_")
                    ]
            rows.append([
                cat["step_file"], product, ";".join(matches), 1 if matches else 0,
                sum(1 for r in walk_rows if r["name"] == product),
                len(solids), n_faces, counts["plane"], counts["cylindrical"],
                counts["conical"], counts["spherical"], counts["toroidal"],
                counts["bspline"], counts["other_surface"],
                ceiling_band(counts, n_faces),
            ])
    return rows


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------

def _selftest_step() -> str:
    return """ISO-10303-21;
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
#9=ADVANCED_BREP_SHAPE_REPRESENTATION('',(#100,#200,#300,#400),#30);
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
#52=CYLINDRICAL_SURFACE('',#43,5.0);
#53=CIRCLE('',#43,5.0);
#54=LINE('',#40,#42);
#60=VERTEX_POINT('',#40);
#61=VERTEX_POINT('',#44);
#62=EDGE_CURVE('',#60,#61,#53,.T.);
#63=EDGE_CURVE('',#61,#60,#53,.T.);
#64=EDGE_CURVE('',#60,#61,#54,.T.);
#65=ORIENTED_EDGE('',*,*,#62,.T.);
#66=ORIENTED_EDGE('',*,*,#63,.T.);
#67=ORIENTED_EDGE('',*,*,#64,.T.);
#70=EDGE_LOOP('',(#65,#66));
#71=EDGE_LOOP('',(#65));
#72=EDGE_LOOP('',(#67));
#73=FACE_OUTER_BOUND('',#70,.T.);
#74=FACE_OUTER_BOUND('',#71,.T.);
#75=FACE_OUTER_BOUND('',#72,.T.);
#100=MANIFOLD_SOLID_BREP('planar',#101);
#101=CLOSED_SHELL('',(#102,#103));
#102=ADVANCED_FACE('',(#73),#50,.T.);
#103=ADVANCED_FACE('',(#73),#51,.T.);
#200=MANIFOLD_SOLID_BREP('full-360',#201);
#201=CLOSED_SHELL('',(#202));
#202=ADVANCED_FACE('',(#73),#52,.T.);
#300=MANIFOLD_SOLID_BREP('paired-180',#301);
#301=CLOSED_SHELL('',(#302,#303));
#302=ADVANCED_FACE('',(#74),#52,.T.);
#303=ADVANCED_FACE('',(#74),#52,.F.);
#400=MANIFOLD_SOLID_BREP('negative-half',#401);
#401=CLOSED_SHELL('',(#402));
#402=ADVANCED_FACE('',(#74),#52,.T.);
ENDSEC;
END-ISO-10303-21;
"""


def selftest() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "selftest.stp"
        path.write_text(_selftest_step(), encoding="utf-8")
        cat = catalog_step(path)
    by_name = {s["solid_name"]: s for s in cat["solid_rows"]}
    assert set(by_name) == {"planar", "full-360", "paired-180", "negative-half"}, by_name
    assert by_name["planar"]["ceiling_class"] == "planar_only", by_name["planar"]
    assert by_name["planar"]["product_name"] == "Widget", by_name["planar"]
    # AXIS2_PLACEMENT_3D is (name, location, axis, ref): a swapped parse
    # would read the origin from the DIRECTION and the normal from the point.
    assert [(tuple(f["origin"]), tuple(f["normal"]))
            for f in by_name["planar"]["faces"]] == [
        ((3.0, -2.0, 5.0), (0.0, 1.0, 0.0)),
        ((10.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    ], by_name["planar"]["faces"]
    assert by_name["full-360"]["cyl_single_360_faces"] == 1, by_name["full-360"]
    assert by_name["full-360"]["cyl_paired_180_groups"] == 0
    assert by_name["paired-180"]["cyl_single_360_faces"] == 0, by_name["paired-180"]
    assert by_name["paired-180"]["cyl_paired_180_groups"] == 1, by_name["paired-180"]
    # negative fixture: a lone half cylinder is neither 360 nor a pair
    assert by_name["negative-half"]["cyl_single_360_faces"] == 0
    assert by_name["negative-half"]["cyl_paired_180_groups"] == 0
    assert cat["unit_clauses"] == ["SI_UNIT(.MILLI.,.METRE.)"], cat["unit_clauses"]
    assert cat["uncertainties"] == ["1.0E-05"], cat["uncertainties"]
    assert cat["counts"]["solids"] == 4, cat["counts"]
    print("selftest ok: product chain, unit/uncertainty, 360 vs 2x180 vs lone half")
    return 0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run(steps_dir: Path, w9_dir: Path, out_jsonl: Path,
        summary_csv: Path, join_csv: Path, occt_python: Path,
        occt_timeout: int, occt_max_bytes: int) -> int:
    step_paths = sorted(steps_dir.glob("*.stp"))
    if not step_paths:
        print(f"no .stp files under {steps_dir}", file=sys.stderr)
        return 1
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    cats = []
    occt_statuses = []
    with out_jsonl.open("w", encoding="utf-8") as jf:
        for path in step_paths:
            print(f"reading {path.name} ({path.stat().st_size / 1e6:.1f} MB)")
            cat = catalog_step(path)
            status, value = occt_volume(path, occt_python, occt_timeout, occt_max_bytes)
            occt_statuses.append(status)
            cat["occt_volume_status"] = status
            cat["occt_volume"] = value
            for solid in cat["solid_rows"]:
                import json
                jf.write(json.dumps({
                    "step_file": solid["step_file"],
                    "solid_eid": solid["solid_eid"],
                    "solid_type": solid["solid_type"],
                    "solid_name": solid["solid_name"],
                    "product_name": solid["product_name"],
                    "unit_clause": solid["unit_clause"],
                    "uncertainty_value": solid["uncertainty_value"],
                    "occt_volume_status": status,
                    "occt_volume": value,
                    "n_faces": solid["n_faces"],
                    "surface_counts": solid["counts"],
                    "ceiling_class": solid["ceiling_class"],
                    "cyl_single_360_faces": solid["cyl_single_360_faces"],
                    "cyl_paired_180_groups": solid["cyl_paired_180_groups"],
                    "faces": solid["faces"],
                }) + "\n")
            cats.append(cat)

    summary_csv.parent.mkdir(parents=True, exist_ok=True)
    with summary_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(SUMMARY_HEADER)
        for cat, status in zip(cats, occt_statuses):
            w.writerow(summary_row(cat, status))
        w.writerow(total_row(cats, occt_statuses))

    catpart_stems = {p.stem for p in w9_dir.rglob("*.CATPart")}
    docs = {p.stem: p.read_bytes() for p in sorted(w9_dir.rglob("*.CATProduct"))}
    roots = sorted({p32.JOIN_ROOTS[c["step_file"]]
                    for c in cats if c["step_file"] in p32.JOIN_ROOTS})
    walk = walk_roots(docs, roots)
    join_rows = write_join_rows(cats, walk, catpart_stems)
    join_csv.parent.mkdir(parents=True, exist_ok=True)
    with join_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(JOIN_HEADER)
        w.writerows(join_rows)

    total_solids = sum(c["counts"]["solids"] for c in cats)
    total_faces = sum(c["n_faces"] for c in cats)
    print(f"catalog: {len(cats)} STEP, {total_solids} solids, {total_faces} faces")
    print(f"  {out_jsonl}")
    for path in (summary_csv, join_csv):
        try:
            shown = path.relative_to(ROOT)
        except ValueError:
            shown = path
        print(f"  {shown}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--steps-dir", type=Path)
    ap.add_argument("--w9-dir", type=Path)
    ap.add_argument("--out-jsonl", type=Path)
    ap.add_argument("--summary-csv", type=Path, default=DATA / "catia-step-oracle-summary.csv")
    ap.add_argument("--join-csv", type=Path, default=DATA / "catia-step-oracle-join.csv")
    ap.add_argument("--occt-python", type=Path,
                    default=Path.home() / ".local/share/catpart-occ/bin/python")
    ap.add_argument("--occt-timeout", type=int, default=120)
    ap.add_argument("--occt-max-bytes", type=int, default=200_000_000)
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not (args.steps_dir and args.w9_dir and args.out_jsonl):
        ap.error("--steps-dir, --w9-dir and --out-jsonl are required (or use --selftest)")
    return run(args.steps_dir, args.w9_dir, args.out_jsonl,
               args.summary_csv, args.join_csv, args.occt_python,
               args.occt_timeout, args.occt_max_bytes)


if __name__ == "__main__":
    sys.exit(main())
