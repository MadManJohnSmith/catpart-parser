#!/usr/bin/env python3
"""Root-cause diagnosis for the dyn-23 edge-spline and OCCT rule-2 failures.

The dyn-18 note (``docs/evidence/2026-12-07-corner-refit-root-cause.md``)
left 56 ``edge-spline-exceeded`` and 32 OCCT rule-2 failures in the
477-part ``dev`` pilot.  This script reproduces every one of those parts
with the *pre-fix* tree, records the failing edge (two surface entities,
geometry class, chain shape, coordinate magnitude vs the float32 ULP,
metric/rule facts) and classifies the root cause of each part:

``parallel-cylinder-tangent``
    Two parallel cylinders, externally or internally tangent within the
    fitted radii.  The generic Gauss-Newton projection across the
    coincident gradients stalls; the exact intersection is one line.
``parallel-cylinder-lines``
    Two parallel cylinders that intersect in one or two exact lines;
    the projection may converge slowly, but the edge is analytic.
``nonparallel-cylinder-tangent``
    Nearly tangent cylinders with a small axis angle; the exact
    intersection is a quartic.  A chord through the two vertices lies
    inside the fit envelopes, but rule 3 measured 0.01 mm vertex losses,
    so this family is an honest negative (still refused).
``plane-cylinder-line-branches``
    Plane parallel to the cylinder axis: the exact intersection is one
    or two lines.  When a decoded chain alternates between the two
    branches (a sliver), no single line carries its vertices and the
    measured rule-3 loss is 0.004-1.2 mm; the emitter keeps refusing.
``conic-arc-sense``
    A well-conditioned CIRCLE/ELLIPSE whose wrapped ``atan2`` span
    selected the long way round (or mis-oriented the EDGE_CURVE).  The
    fix uses the eccentric anomaly for ellipses and unwrapped
    consecutive parameters, so the short arc keeps its sense.
``plane-cylinder-degenerate-ellipse``
    Plane almost parallel to the cylinder axis: the exact ellipse has a
    ``10^3-10^6`` mm major axis, far outside the part, and a chain
    vertex can sit past its tip.  The curve is the tangent line plus a
    hairpin inside the fit envelope.
``plane-cylinder-conic``
    A well-conditioned circle/ellipse/generatrix intersection whose
    chain is still refused (measurement kept for the record).
``fit-envelope-anchored``
    The projected spline is anchored to corner vertices that the dyn-18
    policy kept inside the declared fit envelope; grading the spline
    against the fixed 5e-5 mm bound asks the edge to beat its anchors.
``other``
    No measured class matches.

Rule-2 rows carry the exact OCCT status, the validator's volume/free
edge/vertex-distance facts, and the STEP entity facts measured here:
ellipse count and largest semi-major axis, off-conic vertices, and the
conic placement-frame mismatch the pre-fix emitter introduced (it used
an arbitrary placement X axis for ELLIPSE, so the emitted conic was a
rotated copy and whole solids were inflated).

Usage::

    # Reproduce the pre-fix failures (source snapshot of the base commit).
    git archive <base> src/catpart | tar -x -C /tmp/base-src --strip-components=1
    python scripts/triage/diag_edge_rule2.py --src-root /tmp/base-src \
        --run-jsonl <base-run>.jsonl --after-jsonl <fixed-run>.jsonl \
        --out docs/evidence/data/edge-rule2-diag.csv

    # Join two corpus runs into the committed before/after CSV.
    python scripts/triage/diag_edge_rule2.py --build-before-after \
        --before-jsonl <base-run>.jsonl --after-jsonl <fixed-run>.jsonl \
        --regression-ids <sample-ids.txt> \
        --out docs/evidence/data/edge-rule2-before-after.csv

    python scripts/triage/diag_edge_rule2.py --summary
    python scripts/triage/diag_edge_rule2.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TRIAGE_DIR = Path(__file__).resolve().parent


def _early_src_root(argv: Sequence[str]) -> None:
    """Honor ``--src-root`` before ``catpart`` is imported.

    The committed diagnosis must reproduce the pre-fix tree; prepending
    its ``src`` directory makes ``import catpart`` resolve there.
    """
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--src-root", type=Path, default=None)
    known, _unknown = parser.parse_known_args(list(argv))
    if known.src_root is not None:
        sys.path.insert(0, str(Path(known.src_root).resolve()))


_early_src_root(sys.argv[1:])
sys.path.insert(0, str(_TRIAGE_DIR))

from exact_step_emitter import _reindex_face_keys  # noqa: E402

from catpart.brep import exact_solid as exact_solid  # noqa: E402
from catpart.brep.surface_fit import refine_face_groups  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

Point = tuple[float, float, float]

DEFAULT_PARTS = _REPO_ROOT / "docs/evidence/data/corner-refit-before-after.csv"
DEFAULT_DIAG = _REPO_ROOT / "docs/evidence/data/edge-rule2-diag.csv"
DEFAULT_BEFORE_AFTER = (
    _REPO_ROOT / "docs/evidence/data/edge-rule2-before-after.csv"
)
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")

EDGE_CAUSE = "edge-spline-exceeded"
RULE2_CAUSES = (
    "BRepCheck_CheckFail",
    "BRepCheck_UnorientableShape",
    "BRepCheck_FreeEdge",
)

EDGE_ROOT_CAUSES = (
    "parallel-cylinder-tangent",
    "parallel-cylinder-lines",
    "nonparallel-cylinder-tangent",
    "plane-cylinder-line-branches",
    "plane-cylinder-degenerate-ellipse",
    "plane-cylinder-conic",
    "fit-envelope-anchored",
    "other",
)
RULE2_ROOT_CAUSES = (
    "ellipse-placement-frame",
    "conic-arc-sense",
    "ellipse-vertex-off-conic",
    "unorientable-shape",
    "open-shell",
    "checkfail-volume",
    "checkfail-topology",
    "rule3-open-component",
    "rule3-wrong-solid",
    "exact-ok",
    "not-reproduced",
    "other",
)

DIAG_COLUMNS = [
    "sha256",
    "ceiling_class",
    "local_path",
    "family",
    "cohort",
    "committed_status",
    "committed_cause",
    "after_status",
    "measured_status",
    "measured_cause",
    "measured_refusal",
    "failure_stage",
    "edge_index",
    "entities",
    "geometry_class",
    "failure_mechanism",
    "n_chain",
    "closed",
    "chain_len_mm",
    "segment_min_mm",
    "segment_max_mm",
    "coordinate_magnitude_mm",
    "f32_ulp_mm",
    "chain_shift_over_ulp",
    "surface_a_entity",
    "surface_b_entity",
    "surface_max_mm_a",
    "surface_max_mm_b",
    "plane_cylinder_abs_cos",
    "cylinder_axis_angle_rad",
    "cylinder_axis_distance_mm",
    "cylinder_radius_ratio",
    "cylinder_tangency_gap_mm",
    "chain_line_deviation_mm",
    "n_faces",
    "n_planes",
    "n_cylinders",
    "ellipse_edges",
    "ellipse_max_semi_axis_mm",
    "off_conic_vertices",
    "legacy_conic_placement_mismatch",
    "conic_sense_mismatches",
    "degenerate_ellipse_edges",
    "tangent_cylinder_edges",
    "occt_statuses",
    "is_valid",
    "free_edges",
    "n_solids",
    "volume_mm3",
    "mesh_volume_mm3",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "rule2_ok",
    "rule3_ok",
    "root_cause_class",
    "note",
]

BEFORE_AFTER_COLUMNS = [
    "sha256",
    "ceiling_class",
    "local_path",
    "cohort",
    "family",
    "committed_status",
    "committed_cause",
    "before_status",
    "before_cause",
    "before_refusal",
    "after_status",
    "after_cause",
    "after_refusal",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_max_vertex_dist_mm",
    "after_rel_volume_err",
    "recovered",
    "regression",
]


# ---------------------------------------------------------------------------
# Numeric helpers (kept independent of the tree under diagnosis)
# ---------------------------------------------------------------------------


def _f32_ulp(magnitude: float) -> float:
    magnitude = abs(magnitude)
    if magnitude == 0.0:
        return 2.0**-149
    return math.ldexp(1.0, math.frexp(magnitude)[1] - 24)


def _norm(vector: Sequence[float]) -> float:
    return math.sqrt(sum(component * component for component in vector))


def _sub(a: Sequence[float], b: Sequence[float]) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Sequence[float], b: Sequence[float]) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(vector: Sequence[float]) -> Point | None:
    length = _norm(vector)
    if length == 0.0 or not math.isfinite(length):
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _line_deviation(
    point: Sequence[float], origin: Sequence[float], direction: Sequence[float]
) -> float:
    offset = _sub(point, origin)
    along = _dot(offset, direction)
    return _norm(_sub(offset, (direction[0] * along, direction[1] * along, direction[2] * along)))


# ---------------------------------------------------------------------------
# Geometry classification
# ---------------------------------------------------------------------------


def _surface_params(surface: Any) -> dict[str, Any]:
    """The typed params of a ``FaceSurface`` (works on the fallback dataclass)."""
    return dict(getattr(surface, "params", {}) or {})


def _cylinder(surface: Any) -> tuple[Point, Point, float] | None:
    params = _surface_params(surface)
    axis_value = params.get("axis")
    origin_value = params.get("origin") or params.get("axis_point") or params.get("point")
    radius_value = params.get("radius")
    if axis_value is None or origin_value is None or radius_value is None:
        return None
    axis = _unit([float(component) for component in axis_value])
    if axis is None:
        return None
    return (
        tuple(float(component) for component in origin_value),
        axis,
        float(radius_value),
    )


def _plane_normal(surface: Any) -> Point | None:
    params = _surface_params(surface)
    value = params.get("normal") or params.get("axis")
    if value is None:
        return None
    return _unit([float(component) for component in value])


def classify_edge_geometry(
    surface_a: Any, surface_b: Any, chain_points: Sequence[Point]
) -> dict[str, Any]:
    """Measured geometry of one chain: entities, parallelism, tangency.

    Pure function over the two surfaces and the chain, so the selftest
    can pin every class without a corpus part.
    """
    result: dict[str, Any] = {
        "entities": (
            getattr(surface_a, "entity", "?"),
            getattr(surface_b, "entity", "?"),
        ),
        "surface_max_mm_a": float(getattr(surface_a, "max_mm", 0.0) or 0.0),
        "surface_max_mm_b": float(getattr(surface_b, "max_mm", 0.0) or 0.0),
        "geometry_class": "other",
        "plane_cylinder_abs_cos": None,
        "cylinder_axis_angle_rad": None,
        "cylinder_axis_distance_mm": None,
        "cylinder_radius_ratio": None,
        "cylinder_tangency_gap_mm": None,
    }
    entities = set(result["entities"])
    closed = _norm(_sub(chain_points[-1], chain_points[0])) <= 1e-9
    result["closed"] = closed
    result["n_chain"] = len(chain_points)
    if len(chain_points) >= 2:
        segments = [
            _norm(_sub(b, a)) for a, b in zip(chain_points, chain_points[1:])
        ]
        result["chain_len_mm"] = sum(segments)
        result["segment_min_mm"] = min(segments)
        result["segment_max_mm"] = max(segments)
        result["coordinate_magnitude_mm"] = max(
            abs(component) for point in chain_points for component in point
        )
        result["f32_ulp_mm"] = _f32_ulp(result["coordinate_magnitude_mm"])
        if not closed:
            direction = _unit(_sub(chain_points[-1], chain_points[0]))
            if direction is not None:
                result["chain_line_deviation_mm"] = max(
                    _line_deviation(point, chain_points[0], direction)
                    for point in chain_points
                )
    if entities == {"PLANE", "CYLINDRICAL_SURFACE"}:
        plane = surface_a if getattr(surface_a, "entity", "") == "PLANE" else surface_b
        cylinder = surface_b if plane is surface_a else surface_a
        normal = _plane_normal(plane)
        values = _cylinder(cylinder)
        if normal is not None and values is not None:
            origin, axis, radius = values
            cosine = abs(_dot(normal, axis))
            result["plane_cylinder_abs_cos"] = cosine
            if cosine < 1e-6:
                result["geometry_class"] = "plane-cylinder-line-branches"
            elif radius > 0.0 and radius / max(cosine, 1e-30) > 1e3:
                result["geometry_class"] = "plane-cylinder-degenerate-ellipse"
            else:
                result["geometry_class"] = "plane-cylinder-conic"
    elif entities == {"CYLINDRICAL_SURFACE"}:
        first = _cylinder(surface_a)
        second = _cylinder(surface_b)
        if first is not None and second is not None:
            origin_a, axis_a, radius_a = first
            origin_b, axis_b, radius_b = second
            sine = _norm(_cross(axis_a, axis_b))
            result["cylinder_axis_angle_rad"] = math.asin(min(1.0, sine))
            result["cylinder_radius_ratio"] = max(radius_a, radius_b) / max(
                min(radius_a, radius_b), 1e-30
            )
            delta = _sub(origin_b, origin_a)
            radial = _sub(delta, tuple(axis_a[i] * _dot(delta, axis_a) for i in range(3)))
            distance = _norm(radial)
            result["cylinder_axis_distance_mm"] = distance
            external = abs(distance - (radius_a + radius_b))
            internal = abs(distance - abs(radius_a - radius_b))
            result["cylinder_tangency_gap_mm"] = min(external, internal)
            if sine <= 1e-3:
                allowance = 1e-3 + 2.0 * max(
                    getattr(surface_a, "max_mm", 0.0),
                    getattr(surface_b, "max_mm", 0.0),
                )
                if result["cylinder_tangency_gap_mm"] <= allowance:
                    result["geometry_class"] = "parallel-cylinder-tangent"
                else:
                    result["geometry_class"] = "parallel-cylinder-lines"
            elif result["cylinder_tangency_gap_mm"] <= 1e-2:
                result["geometry_class"] = "nonparallel-cylinder-tangent"
    return result


def classify_edge_failure(detail: str) -> str:
    """The measured failure mechanism of one ``ExactSolidError`` detail."""
    text = detail.lower()
    if text.startswith("newton projection"):
        return "projection-stall"
    if "refinement did not converge" in text:
        return "refinement-loop"
    if "refinement stagnated" in text:
        return "refinement-stagnated"
    if "cannot reach" in text:
        return "spline-tolerance"
    if "interpolation system is singular" in text:
        return "interpolation-singular"
    if "fewer than" in text or "zero or non-finite chord" in text:
        return "degenerate-chain"
    if "does not contain" in text:
        return "surface-fit-mismatch"
    return "other"


def edge_root_cause(
    geometry: dict[str, Any],
    mechanism: str,
    endpoint_deviation_mm: float | None,
) -> str:
    """Map measured geometry + mechanism onto a documented root-cause class.

    ``endpoint_deviation_mm`` is the largest distance of the two
    EDGE_CURVE endpoints to both fitted surfaces (the anchor residual);
    when it is above the fixed 5e-5 mm spline bound and the geometry is
    otherwise a generic pair, the dyn-18 fit-consistent corner policy is
    the reason the spline cannot converge.
    """
    geometry_class = geometry.get("geometry_class")
    if geometry_class in (
        "parallel-cylinder-tangent",
        "parallel-cylinder-lines",
        "nonparallel-cylinder-tangent",
        "plane-cylinder-line-branches",
        "plane-cylinder-degenerate-ellipse",
        "plane-cylinder-conic",
    ):
        return str(geometry_class)
    if (
        mechanism in ("spline-tolerance", "refinement-loop")
        and endpoint_deviation_mm is not None
        and endpoint_deviation_mm > 5.0e-5
    ):
        return "fit-envelope-anchored"
    return "other"


# ---------------------------------------------------------------------------
# STEP conic facts (pure Python)
# ---------------------------------------------------------------------------


def step_conic_facts(text: str) -> dict[str, Any]:
    """Count ellipses and measure whether their vertices lie on them.

    This is the entity-level check for the pre-fix placement bug: an
    ELLIPSE emitted with an arbitrary placement X axis is a rotated
    copy, so ``(u/a)^2 + (v/b)^2`` differs from 1 at its own vertices.
    """
    entities: dict[int, str] = {}
    for line in text.splitlines():
        match = re.match(r"#(\d+)=(.+);$", line)
        if match:
            entities[int(match.group(1))] = match.group(2)

    def refs(body: str) -> list[int]:
        return [int(value) for value in re.findall(r"#(\d+)", body)]

    def cartesian(identifier: int) -> Point | None:
        match = re.search(
            r"CARTESIAN_POINT\('',\(([^)]*)\)\)", entities.get(identifier, "")
        )
        if not match:
            return None
        return tuple(float(value) for value in match.group(1).split(","))

    def direction(identifier: int) -> Point | None:
        match = re.search(
            r"DIRECTION\('',\(([^)]*)\)\)", entities.get(identifier, "")
        )
        if not match:
            return None
        return tuple(float(value) for value in match.group(1).split(","))

    ellipse_count = 0
    max_semi = 0.0
    off_conic = 0
    for identifier, body in entities.items():
        if not body.startswith("ELLIPSE"):
            continue
        match = re.match(
            r"ELLIPSE\('',#(\d+),([0-9.eE+.-]+),([0-9.eE+.-]+)\)", body
        )
        if not match:
            continue
        ellipse_count += 1
        semi_a = float(match.group(2))
        semi_b = float(match.group(3))
        max_semi = max(max_semi, semi_a)
        placement_refs = refs(entities[int(match.group(1))])
        if len(placement_refs) < 3:
            continue
        center = cartesian(placement_refs[0])
        axis = direction(placement_refs[1])
        reference = direction(placement_refs[2])
        if center is None or axis is None or reference is None:
            continue
        second = _cross(axis, reference)
        for edge_body in entities.values():
            if not edge_body.startswith("EDGE_CURVE"):
                continue
            edge_refs = refs(edge_body)
            if len(edge_refs) < 3 or edge_refs[2] != identifier:
                continue
            for vertex in edge_refs[:2]:
                vertex_refs = refs(entities[vertex])
                vertex_point = (
                    cartesian(vertex_refs[0]) if vertex_refs else None
                )
                if vertex_point is None:
                    continue
                delta = _sub(vertex_point, center)
                u = _dot(delta, reference)
                v = _dot(delta, second)
                value = (u / semi_a) ** 2 + (v / semi_b) ** 2
                if abs(value - 1.0) > 1e-6:
                    off_conic += 1
    return {
        "ellipse_edges": ellipse_count,
        "ellipse_max_semi_axis_mm": max_semi,
        "off_conic_vertices": off_conic,
    }


def step_topology_facts(text: str) -> dict[str, Any]:
    """Edge-use and face-loop counts from the emitted STEP text."""
    entities: dict[int, str] = {}
    for line in text.splitlines():
        match = re.match(r"#(\d+)=(.+);$", line)
        if match:
            entities[int(match.group(1))] = match.group(2)

    def refs(body: str) -> list[int]:
        return [int(value) for value in re.findall(r"#(\d+)", body)]

    face_loops: Counter[int] = Counter()
    loop_edges: dict[int, list[tuple[int, bool]]] = {}
    for identifier, body in entities.items():
        if not body.startswith("EDGE_LOOP"):
            continue
        uses: list[tuple[int, bool]] = []
        for inner in refs(body):
            match = re.search(
                r"ORIENTED_EDGE\('',\*,\*,#(\d+),\.(T|F)\.\)",
                entities.get(inner, ""),
            )
            if match:
                uses.append((int(match.group(1)), match.group(2) == "T"))
        loop_edges[identifier] = uses
    bound_loop: dict[int, int] = {}
    for identifier, body in entities.items():
        if body.startswith(("FACE_OUTER_BOUND", "FACE_BOUND")):
            bound_loop[identifier] = refs(body)[0]
    max_loops = 0
    edge_uses: Counter[int] = Counter()
    for identifier, body in entities.items():
        if not body.startswith("ADVANCED_FACE"):
            continue
        match = re.match(
            r"ADVANCED_FACE\('([^']*)',\(([^)]*)\),#(\d+),\.(T|F)\.\)", body
        )
        if not match:
            continue
        bounds = [int(value) for value in re.findall(r"#(\d+)", match.group(2))]
        max_loops = max(max_loops, len(bounds))
        for bound in bounds:
            loop = bound_loop.get(bound)
            if loop is None:
                continue
            for edge, _forward in loop_edges.get(loop, []):
                edge_uses[edge] += 1
    return {
        "max_face_loops": max_loops,
        "bad_edge_use": sum(1 for count in edge_uses.values() if count != 2),
    }


# ---------------------------------------------------------------------------
# Instrumented per-part diagnosis
# ---------------------------------------------------------------------------


def _conic_parameter(
    point: Point,
    center: Point,
    axis: Point,
    reference: Point,
    semi_a: float,
    semi_b: float,
) -> float:
    """Circle angle or ellipse eccentric anomaly of ``point``."""
    delta = _sub(point, center)
    second = _cross(axis, reference)
    u = _dot(delta, reference)
    v = _dot(delta, second)
    if semi_a > 0.0 and semi_b > 0.0:
        return math.atan2(v / semi_b, u / semi_a)
    return math.atan2(v, u)


def _correct_conic_sense(curve: Any, chain_points: Sequence[Point]) -> bool:
    """The open-chain sense the unwrapped conic parameters imply.

    Reproduces the fixed emitter's rule independently of the tree under
    diagnosis: consecutive differences are taken in ``(-pi, pi]`` so a
    chain that crosses the conic reference direction keeps its true
    short span instead of wrapping to ``~2 pi``.
    """
    if getattr(curve, "closed", False):
        return True
    if getattr(curve, "center", None) is None:
        return True
    angles = [
        _conic_parameter(
            point,
            curve.center,
            curve.axis,
            curve.reference,
            curve.semi_axis_1 or 0.0,
            curve.semi_axis_2 or 0.0,
        )
        for point in chain_points
    ]
    if len(angles) < 2:
        return True
    unwrapped = [angles[0]]
    for angle in angles[1:]:
        unwrapped.append(
            unwrapped[-1]
            + math.remainder(angle - unwrapped[-1], 2.0 * math.pi)
        )
    return unwrapped[-1] - unwrapped[0] >= 0.0


@dataclasses.dataclass
class _EdgeFailure:
    index: int
    entities: tuple[str, str]
    detail: str
    chain_points: list[Point]
    surfaces: tuple[Any, Any]
    v_start: Point
    v_end: Point


class _EdgeProbe:
    """Monkeypatch the edge builder to capture the first failure.

    ``_emit_curve_geometry`` is wrapped too: the pre-fix emitter passed
    only ``(axis)`` to ``_emit_placement``, so an ELLIPSE was emitted
    with an arbitrary placement X axis.  The recorded mismatch is the
    measured frame error of that path (zero for a CIRCLE, where any
    in-plane reference is valid).
    """

    def __init__(self) -> None:
        self.failures: list[_EdgeFailure] = []
        self.inspected = 0
        self.conic_placement_mismatch = 0.0
        self.conic_placement_mismatches = 0
        self.conic_sense_mismatches = 0
        self.degenerate_ellipse_edges = 0
        self.tangent_cylinder_edges = 0
        self._original = exact_solid._build_edge_curve
        self._original_curve = exact_solid._emit_curve_geometry

    def __enter__(self) -> "_EdgeProbe":
        def curve_patch(writer, curve):
            if (
                getattr(curve, "kind", "") == "ELLIPSE"
                and getattr(curve, "axis", None) is not None
                and getattr(curve, "reference", None) is not None
            ):
                reference = exact_solid._ref_direction(curve.axis)
                mismatch = 1.0 - abs(
                    exact_solid._dot(reference, curve.reference)
                )
                self.conic_placement_mismatch = max(
                    self.conic_placement_mismatch, mismatch
                )
                self.conic_placement_mismatches += 1
            return self._original_curve(writer, curve)

        def patched(surface_a, surface_b, chain_points, v_start, v_end):
            self.inspected += 1
            try:
                curve = self._original(
                    surface_a, surface_b, chain_points, v_start, v_end
                )
            except exact_solid.ExactSolidError as error:
                self.failures.append(
                    _EdgeFailure(
                        index=self.inspected - 1,
                        entities=(
                            getattr(surface_a, "entity", "?"),
                            getattr(surface_b, "entity", "?"),
                        ),
                        detail=error.detail,
                        chain_points=[tuple(point) for point in chain_points],
                        surfaces=(surface_a, surface_b),
                        v_start=tuple(v_start),
                        v_end=tuple(v_end),
                    )
                )
                raise
            if getattr(curve, "kind", "") in ("CIRCLE", "ELLIPSE"):
                if (
                    getattr(curve, "semi_axis_1", None)
                    and getattr(curve, "semi_axis_2", None)
                    and curve.semi_axis_1 >= 1.0e3 * (curve.semi_axis_2 or 1.0)
                    and curve.semi_axis_1 >= 1.0e3
                ):
                    self.degenerate_ellipse_edges += 1
                if (
                    getattr(curve, "same_sense", True)
                    != _correct_conic_sense(curve, chain_points)
                ):
                    self.conic_sense_mismatches += 1
            if (
                getattr(surface_a, "entity", "") == "CYLINDRICAL_SURFACE"
                and getattr(surface_b, "entity", "") == "CYLINDRICAL_SURFACE"
                and getattr(curve, "kind", "") != "LINE"
                and classify_edge_geometry(
                    surface_a, surface_b, chain_points
                )["geometry_class"]
                == "parallel-cylinder-tangent"
            ):
                self.tangent_cylinder_edges += 1
            return curve

        exact_solid._build_edge_curve = patched
        exact_solid._emit_curve_geometry = curve_patch
        return self

    def __exit__(self, *_exc: object) -> None:
        exact_solid._build_edge_curve = self._original
        exact_solid._emit_curve_geometry = self._original_curve


def _run_part(
    sha: str, local_path: str, corpus_root: Path
) -> dict[str, Any]:
    """Refine, extract and render one part with the edge probe installed."""
    result: dict[str, Any] = {"sha256": sha, "local_path": local_path}
    probe = _EdgeProbe()
    with probe:
        try:
            with open(corpus_root / local_path, "rb") as handle:
                import mmap

                data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
            refined, fitted = refine_face_groups(
                vertices, groups, tol_mm=1e-3, merge_cosurface=True
            )
            rewritten, surfaces, _stats = _reindex_face_keys(refined, fitted)
            extraction = exact_solid.extract_closed_components(vertices, rewritten)
            result["n_solids_mesh"] = len(extraction.solids)
            result["open_components"] = sum(
                1 for item in extraction.excluded if item.reason == "open"
            )
            export = exact_solid.render_exact_solid_step(
                vertices, rewritten, surfaces, part_name="diag"
            )
            result["refusal"] = export.refusal
            result["detail"] = (
                export.metadata.get("detail")
                or "; ".join(export.metadata.get("annotations", ()))[-400:]
            )
            result["step_text"] = export.step_text
            emitted = list(getattr(export, "faces", ()) or ())
            result["faces"] = emitted
            planes = sum(
                1 for face in emitted if getattr(face, "entity", "") == "PLANE"
            )
            result["n_planes"] = planes
            result["n_cylinders"] = len(emitted) - planes
            result["n_faces"] = len(emitted)
        except Exception as error:  # noqa: BLE001 - every defect is a refusal row
            result.setdefault("refusal", f"error:{type(error).__name__}")
            result["detail"] = f"{type(error).__name__}: {error}"
            result.setdefault("step_text", "")
    result["probe_failures"] = list(probe.failures)
    result["edges_inspected"] = probe.inspected
    result["conic_placement_mismatch"] = probe.conic_placement_mismatch
    result["conic_placement_mismatches"] = probe.conic_placement_mismatches
    result["conic_sense_mismatches"] = probe.conic_sense_mismatches
    result["degenerate_ellipse_edges"] = probe.degenerate_ellipse_edges
    result["tangent_cylinder_edges"] = probe.tangent_cylinder_edges
    return result


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _format(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return f"{value:.9g}"
    return value


def _edge_row(
    base: dict[str, Any],
    committed: dict[str, Any],
    run_row: dict[str, Any] | None,
    after_row: dict[str, Any] | None,
    failure: _EdgeFailure,
) -> dict[str, Any]:
    geometry = classify_edge_geometry(
        failure.surfaces[0], failure.surfaces[1], failure.chain_points
    )
    mechanism = classify_edge_failure(failure.detail)
    endpoint = None
    try:
        endpoint = max(
            abs(exact_solid._signed_distance_gradient(surface, point)[0])
            for surface in failure.surfaces
            for point in (failure.v_start, failure.v_end)
        )
    except Exception:  # noqa: BLE001 - measurement only
        endpoint = None
    root = edge_root_cause(geometry, mechanism, endpoint)
    row = _base_identity(base, committed, run_row, after_row)
    row.update(geometry)
    if (run_row or {}).get("status") == "exact_ok":
        root = "not-reproduced"
    row.update(
        {
            "failure_stage": "edge",
            "legacy_conic_placement_mismatch": base.get(
                "conic_placement_mismatch", ""
            ),
            "edge_index": failure.index,
            "entities": ";".join(failure.entities),
            "failure_mechanism": mechanism,
            "chain_shift_over_ulp": _format(
                (geometry.get("chain_line_deviation_mm") or 0.0)
                / max(geometry.get("f32_ulp_mm") or 0.0, 1e-30)
            ),
            "chain_line_deviation_mm": geometry.get("chain_line_deviation_mm"),
            "root_cause_class": root,
            "note": f"first failing edge after {base.get('edges_inspected', 0)}"
            f" inspected; endpoint residual {endpoint!r} mm; "
            f"after status {(after_row or {}).get('status', 'missing')}",
        }
    )
    return row


def _base_identity(
    base: dict[str, Any],
    committed: dict[str, Any],
    run_row: dict[str, Any] | None,
    after_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row = {column: "" for column in DIAG_COLUMNS}
    row.update(
        {
            "sha256": base["sha256"],
            "ceiling_class": committed.get("ceiling_class", ""),
            "local_path": base["local_path"],
            "family": base["local_path"].split("/")[1]
            if base["local_path"].startswith("corpus/")
            else "",
            "committed_status": committed.get("after_status", ""),
            "committed_cause": committed.get("after_primary_cause", ""),
            "after_status": (after_row or {}).get("status", ""),
        }
    )
    if run_row is not None:
        row.update(
            {
                "measured_status": run_row.get("status", ""),
                "measured_cause": _cause(run_row),
                "measured_refusal": run_row.get("refusal") or "",
            }
        )
    return row


def _cause(row: dict[str, Any]) -> str:
    status = str(row.get("status") or "")
    if status in ("exact_ok", "emitter_refused"):
        return "exact_ok" if status == "exact_ok" else str(
            row.get("refusal") or "refused"
        )
    statuses = row.get("occt_statuses") or []
    if statuses:
        return str(statuses[0])
    refusal = str(row.get("refusal") or "")
    for prefix in ("rule1", "rule2", "rule3", "worker"):
        if refusal.startswith(prefix):
            return prefix
    return "error" if status == "error" else status or "unknown"


def _rule2_row(
    base: dict[str, Any],
    committed: dict[str, Any],
    run_row: dict[str, Any] | None,
    after_row: dict[str, Any] | None,
    result: dict[str, Any],
) -> dict[str, Any]:
    row = _base_identity(base, committed, run_row, after_row)
    step_text = result.get("step_text") or ""
    conic = step_conic_facts(step_text)
    topology = step_topology_facts(step_text)
    statuses = tuple((run_row or {}).get("occt_statuses") or ())
    stage = (
        "rule3"
        if (run_row or {}).get("rule2_ok") is True
        and (run_row or {}).get("rule3_ok") is False
        else "rule2"
    )
    cause = "other"
    note = ""
    after_exact = (after_row or {}).get("status") == "exact_ok"
    if (run_row or {}).get("status") == "exact_ok":
        cause = "not-reproduced"
        note = "committed failure passes on this tree"
    elif after_exact:
        # The part is exact-valid on the fixed tree: name the measured
        # pre-fix signature that the shipped changes addressed.
        if (
            result.get("conic_placement_mismatch", 0.0) > 0.5
            or conic["ellipse_max_semi_axis_mm"] > 1e3
        ):
            cause = "ellipse-placement-frame"
        elif result.get("conic_sense_mismatches", 0):
            cause = "conic-arc-sense"
            note = (
                f"{result['conic_sense_mismatches']} conic edges had the "
                "wrapped-span sense"
            )
        elif result.get("tangent_cylinder_edges", 0):
            cause = "parallel-cylinder-tangent"
            note = f"{result['tangent_cylinder_edges']} tangent-cylinder B-splines"
        elif conic["off_conic_vertices"]:
            cause = "ellipse-vertex-off-conic"
        else:
            cause = "other"
            note = "exact after the fix without a single measured signature"
    elif not step_text:
        if result.get("refusal") == EDGE_CAUSE:
            cause = "not-reproduced"
        else:
            cause = "not-reproduced"
    elif "BRepCheck_UnorientableShape" in statuses:
        cause = "unorientable-shape"
        note = f"max face loops {topology['max_face_loops']}"
    elif (run_row or {}).get("free_edges"):
        cause = "open-shell"
    elif stage == "rule3":
        cause = (
            "rule3-open-component"
            if result.get("open_components")
            else "rule3-wrong-solid"
        )
    elif result.get("conic_placement_mismatch", 0.0) > 0.5:
        cause = "ellipse-placement-frame"
        note = (
            "pre-fix ELLIPSE placement X is "
            f"{result['conic_placement_mismatch']:.3g} off the conic major axis"
        )
    elif conic["ellipse_max_semi_axis_mm"] > 1e3:
        cause = "ellipse-placement-frame"
    elif conic["off_conic_vertices"]:
        cause = "ellipse-vertex-off-conic"
    elif (run_row or {}).get("rule2_ok") is False:
        cause = "checkfail-topology"
        note = (
            "closed shell, volume within a fraction of a percent of the "
            "mesh, no conic signature; OCCT reports invalid"
        )
    if not after_exact and cause != "not-reproduced":
        note = (note + "; " if note else "") + (
            "still fails after the fix: "
            f"{(after_row or {}).get('status', 'missing')}"
        )
    if result.get("refusal") == EDGE_CAUSE:
        mechanism = classify_edge_failure(result.get("detail", ""))
        row.update({"failure_stage": "edge", "failure_mechanism": mechanism})
        if any(
            "face[" in result.get("detail", "") for _ in (0,)
        ):
            cause = "not-reproduced"
    volume = _float_or_none((run_row or {}).get("volume_mm3"))
    mesh_volume = _float_or_none((run_row or {}).get("mesh_volume_mm3"))
    rel = None
    if volume is not None and mesh_volume:
        rel = abs(volume - mesh_volume) / mesh_volume
    row.update(
        {
            "measured_status": (run_row or {}).get("status", row.get("measured_status")),
            "measured_cause": _cause(run_row or {}),
            "measured_refusal": (run_row or {}).get("refusal") or "",
            "failure_stage": row.get("failure_stage")
            or (stage if step_text else "none"),
            "n_faces": result.get("n_faces", ""),
            "n_planes": result.get("n_planes", ""),
            "n_cylinders": result.get("n_cylinders", ""),
            "ellipse_edges": conic["ellipse_edges"],
            "ellipse_max_semi_axis_mm": conic["ellipse_max_semi_axis_mm"],
            "off_conic_vertices": conic["off_conic_vertices"],
            "legacy_conic_placement_mismatch": result.get(
                "conic_placement_mismatch", ""
            ),
            "conic_sense_mismatches": result.get("conic_sense_mismatches", 0),
            "degenerate_ellipse_edges": result.get(
                "degenerate_ellipse_edges", 0
            ),
            "tangent_cylinder_edges": result.get("tangent_cylinder_edges", 0),
            "occt_statuses": ",".join(statuses),
            "is_valid": (run_row or {}).get("is_valid"),
            "free_edges": (run_row or {}).get("free_edges"),
            "n_solids": (run_row or {}).get("n_solids"),
            "volume_mm3": volume,
            "mesh_volume_mm3": mesh_volume,
            "rel_volume_err": rel,
            "max_vertex_dist_mm": (run_row or {}).get("max_vertex_dist_mm"),
            "rule2_ok": (run_row or {}).get("rule2_ok"),
            "rule3_ok": (run_row or {}).get("rule3_ok"),
            "root_cause_class": cause,
            "note": note,
        }
    )
    return row


# ---------------------------------------------------------------------------
# Before/after join
# ---------------------------------------------------------------------------


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _run_index(path: Path) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            index[str(row["part_id"])] = row
    return index


def _cohort_ids(parts_csv: Path) -> dict[str, dict[str, Any]]:
    with parts_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return {row["sha256"]: row for row in rows}


def build_before_after(
    parts_csv: Path,
    before_jsonl: Path,
    after_jsonl: Path,
    out_csv: Path,
    regression_ids: Sequence[str] = (),
    extra_parts: Path | None = None,
) -> int:
    """Join the base and fixed corpus runs for the committed CSVs."""
    committed = _cohort_ids(parts_csv)
    before = _run_index(before_jsonl)
    after = _run_index(after_jsonl)
    regression = set(regression_ids)
    rows = []
    extra: list[dict[str, str]] = []
    if extra_parts is not None:
        extra = _read_rows(extra_parts)
    for sha, part in committed.items():
        if sha in regression:
            cohort = "regression"
        elif part["after_primary_cause"] == EDGE_CAUSE:
            cohort = "edge"
        elif part["after_primary_cause"] in RULE2_CAUSES:
            cohort = "rule2"
        else:
            continue
        before_row = before.get(sha, {})
        after_row = after.get(sha, {})
        before_status = str(before_row.get("status") or "missing")
        after_status = str(after_row.get("status") or "missing")
        recovered = int(
            before_status != "exact_ok" and after_status == "exact_ok"
        )
        regression_flag = int(
            before_status == "exact_ok" and after_status != "exact_ok"
        )
        rows.append(
            {
                "sha256": sha,
                "ceiling_class": part["ceiling_class"],
                "local_path": part["local_path"],
                "cohort": cohort,
                "family": part["local_path"].split("/")[1]
                if part["local_path"].startswith("corpus/")
                else "",
                "committed_status": part["after_status"],
                "committed_cause": part["after_primary_cause"],
                "before_status": before_status,
                "before_cause": _cause(before_row) if before_row else "missing",
                "before_refusal": before_row.get("refusal") or "",
                "after_status": after_status,
                "after_cause": _cause(after_row) if after_row else "missing",
                "after_refusal": after_row.get("refusal") or "",
                "after_rule2_ok": _format(after_row.get("rule2_ok")),
                "after_rule3_ok": _format(after_row.get("rule3_ok")),
                "after_max_vertex_dist_mm": _format(
                    after_row.get("max_vertex_dist_mm")
                ),
                "after_rel_volume_err": _format(
                    after_row.get("rel_volume_err")
                ),
                "recovered": recovered,
                "regression": regression_flag,
            }
        )
    for part in extra:
        sha = part["sha256"]
        before_row = before.get(sha, {})
        after_row = after.get(sha, {})
        before_status = str(before_row.get("status") or "missing")
        after_status = str(after_row.get("status") or "missing")
        rows.append(
            {
                "sha256": sha,
                "ceiling_class": part.get("ceiling_class", ""),
                "local_path": part["local_path"],
                "cohort": part.get("cohort", "wave4-extra"),
                "family": part["local_path"].split("/")[1]
                if part["local_path"].startswith("corpus/")
                else "",
                "committed_status": part.get("wave4_status", ""),
                "committed_cause": part.get("committed_cause", ""),
                "before_status": before_status,
                "before_cause": _cause(before_row) if before_row else "missing",
                "before_refusal": before_row.get("refusal") or "",
                "after_status": after_status,
                "after_cause": _cause(after_row) if after_row else "missing",
                "after_refusal": after_row.get("refusal") or "",
                "after_rule2_ok": _format(after_row.get("rule2_ok")),
                "after_rule3_ok": _format(after_row.get("rule3_ok")),
                "after_max_vertex_dist_mm": _format(
                    after_row.get("max_vertex_dist_mm")
                ),
                "after_rel_volume_err": _format(
                    after_row.get("rel_volume_err")
                ),
                "recovered": int(
                    before_status != "exact_ok" and after_status == "exact_ok"
                ),
                "regression": int(
                    before_status == "exact_ok" and after_status != "exact_ok"
                ),
            }
        )
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=BEFORE_AFTER_COLUMNS, lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _format(row.get(key)) for key in BEFORE_AFTER_COLUMNS})
    print(
        f"wrote {len(rows)} rows to {out_csv} "
        f"({sum(row['recovered'] for row in rows)} recovered, "
        f"{sum(row['regression'] for row in rows)} regressions)",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Summary + selftest
# ---------------------------------------------------------------------------


def summarize(diag_csv: Path, before_after_csv: Path) -> int:
    with diag_csv.open(newline="", encoding="utf-8") as handle:
        diag = list(csv.DictReader(handle))
    with before_after_csv.open(newline="", encoding="utf-8") as handle:
        pairs = list(csv.DictReader(handle))
    print(f"diag rows: {len(diag)}")
    for cohort in ("edge", "rule2"):
        counts = Counter(
            row["root_cause_class"] for row in diag if row["cohort"] == cohort
        )
        print(f"  {cohort}: {sum(counts.values())} parts")
        for name, count in sorted(counts.items()):
            print(f"    {name}: {count}")
    print(f"before/after rows: {len(pairs)}")
    for cohort in ("edge", "rule2", "regression"):
        selected = [row for row in pairs if row["cohort"] == cohort]
        before_ok = sum(row["before_status"] == "exact_ok" for row in selected)
        after_ok = sum(row["after_status"] == "exact_ok" for row in selected)
        print(
            f"  {cohort}: {len(selected)} parts, before exact {before_ok}, "
            f"after exact {after_ok}, recovered {sum(int(row['recovered']) for row in selected)}, "
            f"regressions {sum(int(row['regression']) for row in selected)}"
        )
    exact_after = sum(row["after_status"] == "exact_ok" for row in pairs)
    print(f"population exact-valid after: {exact_after}/{len(pairs)}")
    return 0


def _selftest() -> int:
    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    def surface(entity: str, **params: Any) -> Any:
        return exact_solid.FaceSurface(
            entity=entity,
            params=params,
            same_sense=True,
            provenance="fitted",
            rms_mm=0.0,
            max_mm=0.0,
        )

    plane = surface("PLANE", normal=(0.0, 0.0, 1.0), origin=(0.0, 0.0, 0.0))
    cylinder = surface(
        "CYLINDRICAL_SURFACE",
        origin=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        radius=5.0,
    )
    wide = surface(
        "CYLINDRICAL_SURFACE",
        origin=(0.0, 9.9999, 0.0),
        axis=(0.0, 0.0, 1.0),
        radius=5.0,
    )
    geometry = classify_edge_geometry(wide, cylinder, [(5.0, 4.99, 0.0), (5.0, 4.99, 2.0)])
    check(
        geometry["geometry_class"] == "parallel-cylinder-tangent",
        f"tangent cylinders: {geometry['geometry_class']}",
    )
    geometry = classify_edge_geometry(plane, cylinder, [(5.0, 0.0, 0.0), (5.0, 0.0, 2.0)])
    check(
        geometry["geometry_class"] == "plane-cylinder-conic",
        f"plane/cylinder: {geometry['geometry_class']}",
    )
    check(
        classify_edge_failure(
            "Newton projection to the surface intersection stalled at (1, 2) mm"
        )
        == "projection-stall",
        "projection detail",
    )
    check(
        edge_root_cause(
            {"geometry_class": "parallel-cylinder-tangent"},
            "projection-stall",
            None,
        )
        == "parallel-cylinder-tangent",
        "root cause passthrough",
    )
    check(
        edge_root_cause({"geometry_class": "other"}, "spline-tolerance", 3.0e-4)
        == "fit-envelope-anchored",
        "fit-envelope root cause",
    )
    text = "\n".join(
        [
            "ISO-10303-21;",
            "DATA;",
            "#1=CARTESIAN_POINT('',(0.,0.,0.));",
            "#2=DIRECTION('',(0.,0.,1.));",
            "#3=DIRECTION('',(1.,0.,0.));",
            "#4=AXIS2_PLACEMENT_3D('',#1,#2,#3);",
            "#5=ELLIPSE('',#4,10.,2.);",
            "#6=CARTESIAN_POINT('',(10.,0.,0.));",
            "#7=CARTESIAN_POINT('',(0.,2.5,0.));",
            "#8=VERTEX_POINT('',#6);",
            "#9=VERTEX_POINT('',#7);",
            "#10=EDGE_CURVE('',#8,#9,#5,.T.);",
            "#15=ORIENTED_EDGE('',*,*,#10,.T.);",
            "#11=EDGE_LOOP('',(#15));",
            "#12=FACE_OUTER_BOUND('',#11,.T.);",
            "#13=PLANE('',#4);",
            "#14=ADVANCED_FACE('face[0] decoded rms=0 max=0',(#12),#13,.T.);",
            "ENDSEC;",
        ]
    )
    facts = step_conic_facts(text)
    check(facts["ellipse_edges"] == 1, "ellipse count")
    check(facts["off_conic_vertices"] == 1, "off-conic vertex detection")
    topology = step_topology_facts(text)
    check(topology["bad_edge_use"] == 1, "edge use census")
    if failures:
        for message in failures:
            print(f"SELFTEST FAILED: {message}", file=sys.stderr)
        return 1
    print("selftest ok")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--src-root", type=Path, default=None)
    parser.add_argument("--run-jsonl", type=Path, default=None)
    parser.add_argument("--after-jsonl", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_DIAG)
    parser.add_argument("--build-before-after", action="store_true")
    parser.add_argument("--before-jsonl", type=Path, default=None)
    parser.add_argument("--regression-ids", type=Path, default=None)
    parser.add_argument("--extra-parts", type=Path, default=None)
    parser.add_argument("--cohort", choices=("edge", "rule2", "both"), default="both")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return _selftest()
    if args.summary:
        return summarize(args.out, DEFAULT_BEFORE_AFTER)
    if args.build_before_after:
        if args.before_jsonl is None or args.after_jsonl is None:
            parser.error("--build-before-after needs --before-jsonl and --after-jsonl")
        regression: list[str] = []
        if args.regression_ids is not None:
            regression = [
                line.split()[0]
                for line in args.regression_ids.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        return build_before_after(
            args.parts_csv,
            args.before_jsonl,
            args.after_jsonl,
            args.out,
            regression,
            args.extra_parts,
        )

    committed = _cohort_ids(args.parts_csv)
    run_rows = _run_index(args.run_jsonl) if args.run_jsonl else {}
    after_rows = _run_index(args.after_jsonl) if args.after_jsonl else {}
    selected = []
    for sha, row in committed.items():
        cause = row["after_primary_cause"]
        if cause == EDGE_CAUSE and args.cohort in ("edge", "both"):
            selected.append(("edge", sha, row))
        elif cause in RULE2_CAUSES and args.cohort in ("rule2", "both"):
            selected.append(("rule2", sha, row))
    selected.sort(key=lambda item: (item[0], item[1]))
    if args.limit is not None:
        selected = selected[: args.limit]
    rows: list[dict[str, Any]] = []
    for cohort, sha, part in selected:
        result = _run_part(sha, part["local_path"], args.corpus_root)
        run_row = run_rows.get(sha)
        after_row = after_rows.get(sha)
        failures = result.get("probe_failures") or []
        if failures:
            row = _edge_row(
                {
                    "sha256": sha,
                    "local_path": part["local_path"],
                    "edges_inspected": result.get("edges_inspected", 0),
                    "conic_placement_mismatch": result.get(
                        "conic_placement_mismatch", ""
                    ),
                },
                part,
                run_row,
                after_row,
                failures[0],
            )
            row["cohort"] = cohort
            rows.append(row)
        else:
            row = _rule2_row(
                {"sha256": sha, "local_path": part["local_path"]},
                part,
                run_row,
                after_row,
                result,
            )
            row["cohort"] = cohort
            rows.append(row)
    if args.extra_parts is not None:
        for part in _read_rows(args.extra_parts):
            sha = part["sha256"]
            cohort = part.get("cohort", "wave4-extra")
            committed = {
                "ceiling_class": part.get("ceiling_class", ""),
                "after_status": part.get("wave4_status", ""),
                "after_primary_cause": part.get("committed_cause", ""),
            }
            result = _run_part(sha, part["local_path"], args.corpus_root)
            run_row = run_rows.get(sha)
            after_row = after_rows.get(sha)
            failures = result.get("probe_failures") or []
            if failures:
                row = _edge_row(
                    {
                        "sha256": sha,
                        "local_path": part["local_path"],
                        "edges_inspected": result.get("edges_inspected", 0),
                        "conic_placement_mismatch": result.get(
                            "conic_placement_mismatch", ""
                        ),
                    },
                    committed,
                    run_row,
                    after_row,
                    failures[0],
                )
            else:
                row = _rule2_row(
                    {"sha256": sha, "local_path": part["local_path"]},
                    committed,
                    run_row,
                    after_row,
                    result,
                )
            row["cohort"] = cohort
            rows.append(row)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=DIAG_COLUMNS, lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _format(row.get(key)) for key in DIAG_COLUMNS})
    print(f"wrote {len(rows)} diagnosis rows to {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
