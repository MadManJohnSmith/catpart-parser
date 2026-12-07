"""Exact, planar B-Rep topology and ISO 10303-21 (AP214) emission.

This module is the topology half of the exact-STEP pipeline (ticket
``cp-06``): it turns a decoded triangle soup plus per-face analytic
surfaces into a kernel-checkable B-Rep.  It is deliberately independent
from :mod:`catpart.brep.step_export` (which keeps the legacy facet/exact
modes) and from the shared contract module ``exact_types``: the four
contract records are imported when that module exists and otherwise the
identical frozen dataclasses are declared here, so this ticket can land
in parallel with ``cp-00``.

The pipeline is:

``extract_closed_components``
    Split the triangle set into edge-connected components, keep only the
    closed, oriented, edge-manifold ones, and group them into solids
    (one outer shell plus optional cavity shells).  Open and
    non-manifold components are reported and dropped; closed components
    inside the same mesh survive independently.

``extract_face_boundary_loops``
    Recover the boundary cycles of one face group.  The walk pivots
    around the destination vertex through the local triangle fan
    instead of a ``vertex -> next vertex`` dictionary: two disconnected
    lobes that share one vertex index yield distinct cycles, and a
    genuine face pinch yields its deterministic figure-eight boundary
    instead of an arbitrary ``v -> next_v`` branch.

``build_shell_topology``
    Build the canonical edge table shared by adjacent faces, merge
    collinear chains between corners, refit every corner to the
    intersection of its incident analytic planes (3x3 exact or normal
    equations for more), and classify each loop as ``FACE_OUTER_BOUND``
    or ``FACE_BOUND`` from its signed area in the face frame.

``render_exact_solid_step``
    Emit a complete AP214 file (product structure, three units,
    uncertainty, ``MANIFOLD_SOLID_BREP``/``BREP_WITH_VOIDS``) whose
    ``ADVANCED_FACE`` names carry the provenance required by the
    pre-registered metric.  Refusals are fail-closed and never produce
    partial STEP text.

Only ``PLANE`` faces are emitted today; the surface/edge emitters are
kept as separate functions so ``cp-07a`` (cylinders, circles, ellipses,
B-splines) and ``cp-08`` (cones, spheres, tori, B-spline surfaces) add
branches without touching the topology.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
from collections import defaultdict
from typing import Any, Mapping, Sequence

try:  # pragma: no cover - exercised by the merged tree, not in isolation
    from catpart.brep.exact_types import (  # type: ignore[import-not-found]
        ALLOWED_ENTITIES,
        ExactStepExport,
        FaceGroup,
        FaceSurface,
    )
except ImportError:  # pragma: no cover - the fallback is the isolated path
    ALLOWED_ENTITIES = frozenset(
        {
            "PLANE",
            "CYLINDRICAL_SURFACE",
            "CONICAL_SURFACE",
            "SPHERICAL_SURFACE",
            "TOROIDAL_SURFACE",
            "B_SPLINE_SURFACE_WITH_KNOTS",
        }
    )

    @dataclasses.dataclass(frozen=True)
    class FaceGroup:
        """One decoded CATIA face; contract ``exact_types.FaceGroup``."""

        face_id: int
        component_id: int
        triangles: tuple[tuple[int, int, int], ...]
        provenance: str
        stored_normal: tuple[float, float, float] | None = None
        source_marker: int | None = None
        source_offset: int | None = None
        rgb: tuple[int, int, int] | None = None

    @dataclasses.dataclass(frozen=True)
    class FaceSurface:
        """One analytic surface; contract ``exact_types.FaceSurface``."""

        entity: str
        params: Mapping[str, Any]
        same_sense: bool
        provenance: str
        rms_mm: float
        max_mm: float
        curve_confirmed: bool = False

    @dataclasses.dataclass(frozen=True)
    class ExactStepExport:
        """Emitter result; contract ``exact_types.ExactStepExport``."""

        step_text: str
        faces: tuple[FaceSurface, ...] = ()
        shell_count: int = 0
        chord_vol_tol_rel: float = 1e-6
        refusal: str | None = None
        metadata: dict[str, Any] = dataclasses.field(default_factory=dict)


Point = tuple[float, float, float]
Triangle = tuple[int, int, int]

#: CSG callers of :func:`render_exact_solid_step` must pass the measured
#: unit explicitly.  The corpus has no model unit (U2 0/108), so a
#: default would silently invent one.
DEFAULT_LENGTH_UNIT = "MM"

#: Corner refit tolerance from the cp-06 contract.  A refit that moves a
#: mesh corner farther than this is refused instead of emitting a solid
#: that no longer contains the decoded vertices.
CORNER_REFIT_TOLERANCE_MM = 2.0e-3

#: A planar solid is emitted only when every chain vertex stays this
#: close to the canonical edge line (same tolerance family as the
#: corner refit; exact meshes are orders of magnitude below it).
EDGE_REFIT_TOLERANCE_MM = 2.0e-3

_UNIT_MM = "MM"

_SUPPORTED_ENTITIES = frozenset({"PLANE"})

_RAY_DIRECTIONS: tuple[Point, ...] = (
    (0.7351, 0.2137, 0.6413),
    (-0.4117, 0.8831, 0.2219),
    (0.1173, -0.3337, 0.9355),
)


class ExactSolidError(Exception):
    """A fail-closed topology refusal (``refusal`` is the metric class)."""

    def __init__(self, refusal: str, detail: str) -> None:
        super().__init__(f"{refusal}: {detail}")
        self.refusal = refusal
        self.detail = detail


# ---------------------------------------------------------------------------
# Small vector helpers (stdlib only; the package core stays dependency free)
# ---------------------------------------------------------------------------


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Sequence[float], b: Sequence[float]) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a: Sequence[float], b: Sequence[float]) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(vector: Sequence[float], factor: float) -> Point:
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def _norm(vector: Sequence[float]) -> float:
    return math.sqrt(_dot(vector, vector))


def _unit(vector: Sequence[float]) -> Point | None:
    length = _norm(vector)
    if length == 0.0 or not math.isfinite(length):
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _point(vertex: Sequence[float]) -> Point:
    return (float(vertex[0]), float(vertex[1]), float(vertex[2]))


def _real(value: float, digits: int = 15) -> str:
    """A deterministic STEP real (no ``-0`` and always a decimal point)."""
    if value == 0.0:
        return "0."
    text = f"{value:.{digits}g}"
    mantissa, separator, exponent = text.partition("e")
    if "." not in mantissa:
        mantissa += "."
    if separator:
        return f"{mantissa}E{int(exponent)}"
    return mantissa


def _step_string(value: str) -> str:
    return value.replace("'", "''")


def _ref_direction(normal: Point) -> Point:
    """A deterministic placement X axis perpendicular to ``normal``."""
    axes: tuple[Point, ...] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    candidate = min(
        axes,
        key=lambda axis: (abs(_dot(normal, axis)), axis),
    )
    reference = _unit(_cross(candidate, normal))
    return reference if reference is not None else (1.0, 0.0, 0.0)


def _solve_3x3(rows: Sequence[Sequence[float]], rhs: Sequence[float]) -> Point | None:
    """Solve a 3x3 system in float64 with partial pivoting.

    Returns ``None`` when the matrix is singular to working precision.
    """
    matrix = [[float(rows[i][j]) for j in range(3)] + [float(rhs[i])] for i in range(3)]
    scale = max((abs(value) for row in matrix for value in row[:3]), default=0.0)
    if scale == 0.0:
        return None
    pivot_tolerance = 1e-12 * scale
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(matrix[row][column]))
        if abs(matrix[pivot][column]) <= pivot_tolerance:
            return None
        if pivot != column:
            matrix[column], matrix[pivot] = matrix[pivot], matrix[column]
        divisor = matrix[column][column]
        for row in range(column + 1, 3):
            factor = matrix[row][column] / divisor
            if factor == 0.0:
                continue
            for k in range(column, 4):
                matrix[row][k] -= factor * matrix[column][k]
    solution = [0.0, 0.0, 0.0]
    for row in range(2, -1, -1):
        value = matrix[row][3]
        for column in range(row + 1, 3):
            value -= matrix[row][column] * solution[column]
        solution[row] = value / matrix[row][row]
    return (solution[0], solution[1], solution[2])


def _least_squares_planes(
    rows: Sequence[Sequence[float]], rhs: Sequence[float]
) -> Point | None:
    """Solve ``A^T A x = A^T b`` for one or more (overdetermined) planes."""
    if len(rows) == 3:
        direct = _solve_3x3(rows, rhs)
        if direct is not None:
            return direct
    normal = [[0.0] * 3 for _ in range(3)]
    target = [0.0, 0.0, 0.0]
    for row, value in zip(rows, rhs):
        for i in range(3):
            target[i] += row[i] * value
            for j in range(3):
                normal[i][j] += row[i] * row[j]
    return _solve_3x3(normal, target)


# ---------------------------------------------------------------------------
# Components
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class TriangleUse:
    """A triangle plus the index of the face group that owns it."""

    group: int
    corners: Triangle


@dataclasses.dataclass(frozen=True)
class ShellFaceGroup:
    """The subset of one :class:`FaceGroup` that belongs to one component."""

    group: int
    face_id: int
    provenance: str
    triangles: tuple[Triangle, ...]
    stored_normal: tuple[float, float, float] | None = None


@dataclasses.dataclass(frozen=True)
class ShellComponent:
    """One edge-connected, closed, oriented, edge-manifold component."""

    component_id: int
    faces: tuple[ShellFaceGroup, ...]
    triangles: tuple[TriangleUse, ...]
    signed_volume: float
    vertex_indices: tuple[int, ...]
    bbox_min: Point
    bbox_max: Point

    @property
    def face_ids(self) -> tuple[int, ...]:
        return tuple(face.face_id for face in self.faces)


@dataclasses.dataclass(frozen=True)
class ExcludedComponent:
    """A component that was dropped, with the measured reason."""

    component_id: int
    reason: str
    detail: str
    triangle_count: int


@dataclasses.dataclass(frozen=True)
class SolidComponent:
    """One solid: an outer shell and zero or more cavity shells."""

    outer: ShellComponent
    voids: tuple[ShellComponent, ...] = ()


@dataclasses.dataclass(frozen=True)
class ComponentExtraction:
    """Result of :func:`extract_closed_components`."""

    solids: tuple[SolidComponent, ...]
    excluded: tuple[ExcludedComponent, ...]

    @property
    def closed_count(self) -> int:
        return len(self.solids)


class _DisjointSet:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))
        self._rank = [0] * size

    def find(self, item: int) -> int:
        parent = self._parent
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        if self._rank[left_root] < self._rank[right_root]:
            left_root, right_root = right_root, left_root
        self._parent[right_root] = left_root
        if self._rank[left_root] == self._rank[right_root]:
            self._rank[left_root] += 1


def _signed_volume(vertices: Sequence[Point], triangles: Sequence[Triangle]) -> float:
    total = 0.0
    for a, b, c in triangles:
        total += _dot(vertices[a], _cross(vertices[b], vertices[c]))
    return total / 6.0


def _bbox(vertices: Sequence[Point], indices: Sequence[int]) -> tuple[Point, Point]:
    xs = [vertices[index][0] for index in indices]
    ys = [vertices[index][1] for index in indices]
    zs = [vertices[index][2] for index in indices]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _ray_triangle_distance(
    origin: Point, direction: Point, a: Point, b: Point, c: Point
) -> float | None:
    """Möller-Trumbore: ray parameter of a front/back-facing hit, or None."""
    edge1 = _sub(b, a)
    edge2 = _sub(c, a)
    h = _cross(direction, edge2)
    determinant = _dot(edge1, h)
    if abs(determinant) < 1e-14:
        return None
    inverse = 1.0 / determinant
    s = _sub(origin, a)
    u = _dot(s, h) * inverse
    if u < -1e-9 or u > 1.0 + 1e-9:
        return None
    q = _cross(s, edge1)
    v = _dot(direction, q) * inverse
    if v < -1e-9 or u + v > 1.0 + 1e-9:
        return None
    t = _dot(edge2, q) * inverse
    return t if t > 1e-9 else None


def _point_inside_shell(
    point: Point,
    vertices: Sequence[Point],
    triangles: Sequence[Triangle],
) -> bool:
    votes = 0
    for direction in _RAY_DIRECTIONS:
        direction_unit = _unit(direction)
        assert direction_unit is not None
        hits: list[float] = []
        for a, b, c in triangles:
            t = _ray_triangle_distance(
                point, direction_unit, vertices[a], vertices[b], vertices[c]
            )
            if t is not None:
                hits.append(t)
        hits.sort()
        unique = 0
        previous = None
        for value in hits:
            if previous is None or abs(value - previous) > 1e-7 * max(1.0, abs(value)):
                unique += 1
                previous = value
        if unique % 2 == 1:
            votes += 1
    return votes >= 2


def _interior_probe(
    vertices: Sequence[Point], triangles: Sequence[Triangle], volume: float
) -> Point:
    """A point just inside the closed shell, used for cavity containment."""
    for a, b, c in triangles:
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        normal = _cross(_sub(pb, pa), _sub(pc, pa))
        length = _norm(normal)
        if length == 0.0:
            continue
        normal = _scale(normal, 1.0 / length)
        centroid = (
            (pa[0] + pb[0] + pc[0]) / 3.0,
            (pa[1] + pb[1] + pc[1]) / 3.0,
            (pa[2] + pb[2] + pc[2]) / 3.0,
        )
        # Triangle winding follows the shell orientation: the solid is on
        # the opposite side of the face normal.
        inward = -1.0 if volume >= 0.0 else 1.0
        scale = max(math.sqrt(length), 1e-3)
        return (
            centroid[0] + normal[0] * inward * 1e-4 * scale,
            centroid[1] + normal[1] * inward * 1e-4 * scale,
            centroid[2] + normal[2] * inward * 1e-4 * scale,
        )
    return vertices[triangles[0][0]]


def _contains(outer: ShellComponent, inner: ShellComponent, vertices: Sequence[Point]) -> bool:
    for axis in range(3):
        if inner.bbox_min[axis] <= outer.bbox_min[axis]:
            return False
        if inner.bbox_max[axis] >= outer.bbox_max[axis]:
            return False
    probe = _interior_probe(vertices, [use.corners for use in inner.triangles], inner.signed_volume)
    return _point_inside_shell(
        probe, vertices, [use.corners for use in outer.triangles]
    )


def _reverse_component(component: ShellComponent) -> ShellComponent:
    faces = tuple(
        dataclasses.replace(
            face,
            triangles=tuple((a, c, b) for a, b, c in face.triangles),
        )
        for face in component.faces
    )
    triangles = tuple(
        TriangleUse(use.group, (use.corners[0], use.corners[2], use.corners[1]))
        for use in component.triangles
    )
    return dataclasses.replace(
        component,
        faces=faces,
        triangles=triangles,
        signed_volume=-component.signed_volume,
    )


def _component_manifold_refusal(
    uses: Mapping[tuple[int, int], Sequence[int]],
) -> tuple[str, str] | None:
    """Return ``(reason, detail)`` when the edge-use table is not closed.

    ``uses`` maps an undirected edge to the orientation signs of its
    triangle half-edges.  A closed, consistently oriented, edge-manifold
    component has exactly two uses with opposite signs.
    """
    for edge, signs in uses.items():
        if len(signs) == 1:
            return (
                "open",
                f"edge {edge} has 1 triangle use (boundary of an open sheet)",
            )
        if len(signs) != 2:
            return (
                "non-manifold",
                f"edge {edge} has {len(signs)} triangle uses (expected 2)",
            )
        if signs[0] == signs[1]:
            return (
                "not-oriented",
                f"edge {edge} has two uses with the same direction",
            )
    return None


def extract_closed_components(
    vertices: Sequence[Sequence[float]],
    face_groups: Sequence[FaceGroup],
) -> ComponentExtraction:
    """Split a triangle soup into closed manifold components and solids.

    Components are connected through shared undirected edges only, so a
    sheet attached at a vertex never drags a closed body down with it.
    Open, non-manifold and inconsistently oriented components are
    reported in ``excluded`` and never emitted.

    Cavity grouping follows the contract: a negative-volume component
    inside a positive one, or any strictly contained component, becomes
    a void shell of the smallest containing positive shell.  Disjoint
    positive shells stay independent ``MANIFOLD_SOLID_BREP`` solids.
    """
    points = tuple(_point(vertex) for vertex in vertices)
    groups = tuple(face_groups)
    records: list[TriangleUse] = []
    for group_index, group in enumerate(groups):
        for triangle in group.triangles:
            corners = (int(triangle[0]), int(triangle[1]), int(triangle[2]))
            if len(set(corners)) != 3:
                raise ExactSolidError(
                    "face-degenerate-triangle",
                    f"face[{group.face_id}] has a triangle with repeated corners",
                )
            for corner in corners:
                if corner < 0 or corner >= len(points):
                    raise ExactSolidError(
                        "index-space-unplaceable",
                        f"face[{group.face_id}] triangle corner {corner} is "
                        f"outside the {len(points)}-vertex pool",
                    )
            records.append(TriangleUse(group_index, corners))
    if not records:
        return ComponentExtraction((), ())

    edge_uses: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for triangle_index, record in enumerate(records):
        a, b, c = record.corners
        for start, end in ((a, b), (b, c), (c, a)):
            sign = 1 if start < end else -1
            edge_uses[(min(start, end), max(start, end))].append((triangle_index, sign))

    disjoint = _DisjointSet(len(records))
    for uses in edge_uses.values():
        first = uses[0][0]
        for triangle_index, _ in uses[1:]:
            disjoint.union(first, triangle_index)

    members: dict[int, list[int]] = defaultdict(list)
    for triangle_index in range(len(records)):
        members[disjoint.find(triangle_index)].append(triangle_index)

    closed: list[ShellComponent] = []
    excluded: list[ExcludedComponent] = []
    for component_id, root in enumerate(sorted(members)):
        indices = sorted(members[root])
        component_edges: dict[tuple[int, int], list[int]] = {}
        for triangle_index in indices:
            a, b, c = records[triangle_index].corners
            for start, end in ((a, b), (b, c), (c, a)):
                key = (min(start, end), max(start, end))
                component_edges.setdefault(key, []).append(1 if start < end else -1)
        refusal = _component_manifold_refusal(component_edges)
        if refusal is not None:
            reason, detail = refusal
            excluded.append(
                ExcludedComponent(component_id, reason, detail, len(indices))
            )
            continue
        group_indices = sorted({records[index].group for index in indices})
        faces: list[ShellFaceGroup] = []
        for group_index in group_indices:
            group = groups[group_index]
            faces.append(
                ShellFaceGroup(
                    group=group_index,
                    face_id=int(group.face_id),
                    provenance=str(group.provenance),
                    triangles=tuple(
                        records[index].corners
                        for index in indices
                        if records[index].group == group_index
                    ),
                    stored_normal=(
                        tuple(group.stored_normal) if group.stored_normal else None
                    ),
                )
            )
        component_triangles = tuple(records[index] for index in indices)
        vertex_indices = tuple(
            sorted(
                {
                    corner
                    for use in component_triangles
                    for corner in use.corners
                }
            )
        )
        bbox_min, bbox_max = _bbox(points, vertex_indices)
        signed_volume = _signed_volume(
            points, [use.corners for use in component_triangles]
        )
        component = ShellComponent(
            component_id=component_id,
            faces=tuple(faces),
            triangles=component_triangles,
            signed_volume=signed_volume,
            vertex_indices=vertex_indices,
            bbox_min=bbox_min,
            bbox_max=bbox_max,
        )
        if abs(signed_volume) <= 1e-12:
            excluded.append(
                ExcludedComponent(
                    component_id,
                    "degenerate",
                    "closed component has zero signed volume",
                    len(indices),
                )
            )
            continue
        closed.append(component)

    solids, orphans = _group_solids(closed, points)
    for component in orphans:
        excluded.append(
            ExcludedComponent(
                component.component_id,
                "void-without-outer",
                "negative-volume component is not contained in a positive shell",
                len(component.triangles),
            )
        )
    return ComponentExtraction(solids=tuple(solids), excluded=tuple(excluded))


def _group_solids(
    closed: Sequence[ShellComponent], vertices: Sequence[Point]
) -> tuple[list[SolidComponent], list[ShellComponent]]:
    """Attach void shells to their smallest containing positive shell.

    Returns the solids and the negative shells that no positive shell
    contains (reported by the caller as ``void-without-outer``).
    """
    if not closed:
        return [], []
    ordered = sorted(closed, key=lambda component: (component.bbox_min, component.component_id))
    positives = [component for component in ordered if component.signed_volume > 0.0]
    if not positives:
        return [], [component for component in ordered if component.signed_volume < 0.0]
    containers: dict[int, int | None] = {}
    for component in ordered:
        if component.signed_volume < 0.0:
            candidates = [
                outer
                for outer in positives
                if _contains(outer, component, vertices)
            ]
            containers[component.component_id] = (
                min(candidates, key=lambda item: abs(item.signed_volume)).component_id
                if candidates
                else None
            )
            continue
        candidates = [
            outer
            for outer in positives
            if outer.component_id != component.component_id
            and _contains(outer, component, vertices)
        ]
        containers[component.component_id] = (
            min(candidates, key=lambda item: abs(item.signed_volume)).component_id
            if candidates
            else None
        )

    outer_components = [
        component
        for component in positives
        if containers.get(component.component_id) is None
    ]
    voids: dict[int, list[ShellComponent]] = defaultdict(list)
    for component in ordered:
        container = containers.get(component.component_id)
        if container is None:
            continue
        void = component if component.signed_volume < 0.0 else _reverse_component(component)
        if abs(void.signed_volume) > 1e-12:
            voids[container].append(void)

    solids: list[SolidComponent] = []
    for outer in sorted(
        outer_components, key=lambda component: (component.bbox_min, component.component_id)
    ):
        cavity_shells = tuple(
            sorted(
                voids.get(outer.component_id, []),
                key=lambda component: (component.bbox_min, component.component_id),
            )
        )
        solids.append(SolidComponent(outer=outer, voids=cavity_shells))
    orphans = [
        component
        for component in ordered
        if component.signed_volume < 0.0 and containers.get(component.component_id) is None
    ]
    return solids, orphans


# ---------------------------------------------------------------------------
# Face boundary loops (pinch-safe fan walk)
# ---------------------------------------------------------------------------


def _third_vertex(triangle: Triangle, edge: tuple[int, int]) -> int:
    a, b, c = triangle
    for candidate in ((a, b, c), (b, c, a), (c, a, b)):
        if candidate[0] == edge[0] and candidate[1] == edge[1]:
            return candidate[2]
    raise ExactSolidError(
        "face-loop-unclosed",
        f"half-edge {edge} is not a directed edge of triangle {triangle}",
    )


def extract_face_boundary_loops(
    triangles: Sequence[Triangle],
) -> tuple[tuple[int, ...], ...]:
    """Return the boundary cycles of one face group as vertex tuples.

    Boundary half-edges are those present in exactly one triangle of the
    group.  The successor of ``(u, v)`` is found by pivoting around
    ``v`` through the local triangle fan until the fan reaches its
    outgoing boundary half-edge.  A ``vertex -> next vertex`` map has no
    unique successor at a pinch; the fan walk follows the actual
    material sector, so disconnected lobes stay separate cycles and a
    true face pinch is the deterministic figure-eight loop.
    """
    tris = tuple(
        (int(triangle[0]), int(triangle[1]), int(triangle[2]))
        for triangle in triangles
    )
    directed: dict[tuple[int, int], int] = {}
    for triangle_index, triangle in enumerate(tris):
        if len(set(triangle)) != 3:
            raise ExactSolidError(
                "face-degenerate-triangle",
                f"triangle {triangle} has repeated corners",
            )
        a, b, c = triangle
        for edge in ((a, b), (b, c), (c, a)):
            if edge in directed:
                raise ExactSolidError(
                    "face-non-manifold",
                    f"half-edge {edge} appears in triangles "
                    f"{directed[edge]} and {triangle_index}",
                )
            directed[edge] = triangle_index

    boundary = [edge for edge in directed if (edge[1], edge[0]) not in directed]
    if not boundary:
        return ()

    successor: dict[tuple[int, int], tuple[int, int]] = {}
    for start in boundary:
        edge = start
        triangle_index = directed[edge]
        for _ in range(len(tris) + 1):
            triangle = tris[triangle_index]
            third = _third_vertex(triangle, edge)
            candidate = (edge[1], third)
            neighbor = directed.get((third, edge[1]))
            if neighbor is None:
                successor[start] = candidate
                break
            edge = (third, edge[1])
            triangle_index = neighbor
        else:
            raise ExactSolidError(
                "face-loop-unclosed",
                f"fan walk from boundary half-edge {start} did not terminate",
            )

    loops: list[tuple[int, ...]] = []
    visited: set[tuple[int, int]] = set()
    for start in boundary:
        if start in visited:
            continue
        loop: list[int] = []
        edge = start
        while edge not in visited:
            visited.add(edge)
            loop.append(edge[0])
            edge = successor[edge]
            if edge not in successor:
                raise ExactSolidError(
                    "face-loop-unclosed",
                    f"boundary walk left the successor table at {edge}",
                )
        if edge != start:
            raise ExactSolidError(
                "face-loop-unclosed",
                f"boundary walk from {start} closed on {edge}",
            )
        loops.append(tuple(loop))
    if len(visited) != len(boundary):
        raise ExactSolidError(
            "face-loop-unclosed",
            f"walk covered {len(visited)} of {len(boundary)} boundary half-edges",
        )
    return tuple(loops)


# ---------------------------------------------------------------------------
# Shell topology
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class EdgeTopology:
    """A canonical B-Rep edge: one mesh chain between two refit corners."""

    index: int
    vertices: tuple[int, ...]
    start: int
    end: int
    line_start: Point
    line_end: Point
    faces: tuple[int, int]


@dataclasses.dataclass(frozen=True)
class LoopTopology:
    """One boundary loop of a face in canonical-edge form."""

    vertices: tuple[int, ...]
    edge_uses: tuple[tuple[int, bool], ...]
    signed_area: float
    is_outer: bool


@dataclasses.dataclass(frozen=True)
class FaceTopology:
    """One planar face with its classified loops and emitted sense."""

    group: int
    face_id: int
    surface: FaceSurface
    same_sense: bool
    loops: tuple[LoopTopology, ...]
    mesh_normal: Point


@dataclasses.dataclass(frozen=True)
class ShellTopology:
    """Canonical topology of one closed shell."""

    faces: tuple[FaceTopology, ...]
    edges: tuple[EdgeTopology, ...]
    positions: Mapping[int, Point]
    corners: tuple[int, ...]
    max_refit_mm: float
    max_edge_deviation_mm: float
    signed_volume: float


@dataclasses.dataclass(frozen=True)
class _FaceInput:
    group: int
    face_id: int
    provenance: str
    triangles: tuple[Triangle, ...]
    surface: FaceSurface


def _as_face_inputs(
    shell_groups: Any, surfaces: Any
) -> tuple[_FaceInput, ...]:
    """Normalize ``FaceGroup``/``(index, triangles)``/component inputs."""
    surface_map = _surface_lookup(surfaces)
    groups: list[Any]
    if isinstance(shell_groups, ShellComponent):
        groups = list(shell_groups.faces)
    else:
        groups = list(shell_groups)
    inputs: list[_FaceInput] = []
    for position, group in enumerate(groups):
        if isinstance(group, ShellFaceGroup):
            group_index = group.group
            face_id = group.face_id
            triangles = group.triangles
            provenance = group.provenance
        elif isinstance(group, FaceGroup):
            group_index = position
            face_id = int(group.face_id)
            triangles = tuple(
                (int(triangle[0]), int(triangle[1]), int(triangle[2]))
                for triangle in group.triangles
            )
            provenance = str(group.provenance)
        elif isinstance(group, tuple) and len(group) == 2:
            group_index = int(group[0])
            triangles = tuple(
                (int(triangle[0]), int(triangle[1]), int(triangle[2]))
                for triangle in group[1]
            )
            face_id = group_index
            provenance = "record"
        else:
            raise ExactSolidError(
                "unsupported-surface",
                f"cannot interpret shell group {group!r}",
            )
        surface = surface_map.get(face_id)
        if surface is None:
            raise ExactSolidError(
                "unsupported-surface",
                f"face[{face_id}] has no FaceSurface entry",
            )
        inputs.append(
            _FaceInput(
                group=group_index,
                face_id=face_id,
                provenance=provenance,
                triangles=triangles,
                surface=surface,
            )
        )
    return tuple(inputs)


def _surface_lookup(surfaces: Any) -> dict[int, FaceSurface]:
    if isinstance(surfaces, Mapping):
        return {int(key): value for key, value in surfaces.items()}
    lookup: dict[int, FaceSurface] = {}
    for position, surface in enumerate(surfaces):
        if not isinstance(surface, FaceSurface):
            raise ExactSolidError(
                "unsupported-surface",
                f"surface {position} is not a FaceSurface",
            )
        face_id = getattr(surface, "face_id", position)
        lookup[int(face_id)] = surface
    return lookup


def _plane_equation(surface: FaceSurface) -> tuple[Point, float]:
    params = surface.params
    normal_value = params.get("normal") or params.get("axis")
    normal = _unit(tuple(float(component) for component in normal_value)) if normal_value else None
    if normal is None:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has no usable normal",
        )
    origin_value = params.get("origin") or params.get("point")
    if origin_value is not None:
        origin = tuple(float(component) for component in origin_value)
        return normal, _dot(normal, origin)
    offset = params.get("offset")
    if offset is not None:
        return normal, float(offset)
    raise ExactSolidError(
        "unsupported-surface",
        f"face surface {surface.entity!r} has neither origin nor offset",
    )


def _mesh_normal(
    vertices: Sequence[Point], triangles: Sequence[Triangle]
) -> Point:
    total = (0.0, 0.0, 0.0)
    for a, b, c in triangles:
        contribution = _cross(
            _sub(vertices[b], vertices[a]), _sub(vertices[c], vertices[a])
        )
        total = (
            total[0] + contribution[0],
            total[1] + contribution[1],
            total[2] + contribution[2],
        )
    normal = _unit(total)
    if normal is None:
        raise ExactSolidError(
            "face-degenerate-triangle",
            "face group has zero total area",
        )
    return normal


def _projected_area(
    vertices: Sequence[Point], loop: Sequence[int], normal: Point
) -> float:
    reference = _ref_direction(normal)
    frame_v = _cross(normal, reference)
    area = 0.0
    for position in range(len(loop)):
        current = vertices[loop[position]]
        following = vertices[loop[(position + 1) % len(loop)]]
        area += (
            _dot(current, reference) * _dot(following, frame_v)
            - _dot(following, reference) * _dot(current, frame_v)
        )
    return area / 2.0


def build_shell_topology(
    vertices: Sequence[Sequence[float]],
    shell_groups: Any,
    surfaces: Any,
) -> ShellTopology:
    """Build the canonical edge/vertex/loop topology of one closed shell.

    ``shell_groups`` is a :class:`ShellComponent`, a sequence of
    :class:`FaceGroup`, or a sequence of ``(group_index, triangles)``
    pairs.  ``surfaces`` maps ``face_id`` to :class:`FaceSurface` or is
    a sequence aligned with ``shell_groups``.

    Raises :class:`ExactSolidError` with a metric refusal class instead
    of returning a partially valid topology.
    """
    points = tuple(_point(vertex) for vertex in vertices)
    faces = _as_face_inputs(shell_groups, surfaces)
    if not faces:
        raise ExactSolidError("no-closed-shell", "shell has no face groups")

    face_loops: list[tuple[tuple[int, ...], ...]] = []
    owner: dict[tuple[int, int], int] = {}
    for face_index, face in enumerate(faces):
        loops = extract_face_boundary_loops(face.triangles)
        if not loops:
            raise ExactSolidError(
                "face-loop-unclosed",
                f"face[{face.face_id}] has no boundary loop",
            )
        for loop in loops:
            for position, start in enumerate(loop):
                end = loop[(position + 1) % len(loop)]
                owner[(start, end)] = face_index
        face_loops.append(loops)

    edge_faces: dict[tuple[int, int], tuple[int, int]] = {}
    for face_index, loops in enumerate(face_loops):
        for loop in loops:
            for position, start in enumerate(loop):
                end = loop[(position + 1) % len(loop)]
                reverse = (end, start)
                neighbor = owner.get(reverse)
                if neighbor is None:
                    raise ExactSolidError(
                        "shell-open",
                        f"face[{faces[face_index].face_id}] edge {start}->{end} "
                        "has no opposite face use",
                    )
                if neighbor == face_index:
                    raise ExactSolidError(
                        "shell-non-manifold",
                        f"face[{faces[face_index].face_id}] edge {start}->{end} "
                        "is used twice by the same face group",
                    )
                key = (min(start, end), max(start, end))
                pair = tuple(sorted((face_index, neighbor)))
                previous = edge_faces.get(key)
                if previous is not None and previous != pair:
                    raise ExactSolidError(
                        "shell-non-manifold",
                        f"edge {key} is shared by faces {previous} and {pair}",
                    )
                edge_faces[key] = pair  # type: ignore[assignment]

    vertex_faces: dict[int, set[int]] = defaultdict(set)
    for (start, end), pair in edge_faces.items():
        vertex_faces[start].update(pair)
        vertex_faces[end].update(pair)

    # Merge collinear consecutive mesh edges of a face loop between
    # vertices where exactly the same two faces meet.  A direction change
    # or a third face is a corner and ends the chain.
    chain_uses: dict[tuple[tuple[int, ...], tuple[int, int]], int] = {}
    loop_chains: list[list[list[tuple[int, ...]]]] = []
    for face_index, loops in enumerate(face_loops):
        face_chains: list[list[tuple[int, ...]]] = []
        for loop in loops:
            count = len(loop)
            if count < 3:
                raise ExactSolidError(
                    "face-loop-unclosed",
                    f"face[{faces[face_index].face_id}] loop has {count} vertices",
                )
            merge: list[bool] = []
            for position in range(count):
                previous = loop[(position - 1) % count]
                current = loop[position]
                following = loop[(position + 1) % count]
                previous_key = (min(previous, current), max(previous, current))
                following_key = (min(current, following), max(current, following))
                previous_faces = edge_faces[previous_key]
                following_faces = edge_faces[following_key]
                same_faces = (
                    previous_faces == following_faces
                    and vertex_faces[current] == set(previous_faces)
                )
                collinear = False
                if same_faces:
                    direction_a = _sub(points[current], points[previous])
                    direction_b = _sub(points[following], points[current])
                    cross = _cross(direction_a, direction_b)
                    collinear = _norm(cross) <= 1e-9 * max(
                        1.0, _norm(direction_a) * _norm(direction_b)
                    )
                merge.append(same_faces and collinear)
            if all(merge):
                raise ExactSolidError(
                    "loop-role-undecided",
                    f"face[{faces[face_index].face_id}] boundary has no corner",
                )
            start_position = next(
                position for position in range(count) if not merge[position]
            )
            chains: list[tuple[int, ...]] = []
            positions = [
                loop[(start_position + offset) % count] for offset in range(count + 1)
            ]
            chain = [positions[0]]
            for position in range(1, count + 1):
                vertex = positions[position]
                chain.append(vertex)
                merge_at = merge[(start_position + position) % count]
                if not merge_at:
                    chains.append(tuple(chain))
                    chain = [vertex]
            face_chains.append(chains)
            face_index_for_chain = face_index
            for chain_vertices in chains:
                if chain_vertices[0] == chain_vertices[-1]:
                    raise ExactSolidError(
                        "loop-role-undecided",
                        f"face[{faces[face_index].face_id}] has a closed edge chain",
                    )
                first_key = (
                    min(chain_vertices[0], chain_vertices[1]),
                    max(chain_vertices[0], chain_vertices[1]),
                )
                neighbor = edge_faces[first_key]
                pair = tuple(
                    sorted(
                        (
                            face_index_for_chain,
                            neighbor[0]
                            if neighbor[0] != face_index_for_chain
                            else neighbor[1],
                        )
                    )
                )
                canonical = (
                    tuple(chain_vertices)
                    if chain_vertices[0] <= chain_vertices[-1]
                    else tuple(reversed(chain_vertices))
                )
                key = (canonical, pair)
                chain_uses[key] = chain_uses.get(key, 0) + 1
        loop_chains.append(face_chains)

    for key, count in chain_uses.items():
        if count != 2:
            raise ExactSolidError(
                "shell-non-manifold",
                f"canonical edge {key[0]} is used by {count} face chains",
            )
    canonical_edges = sorted(chain_uses)
    edge_index = {key: index for index, key in enumerate(canonical_edges)}
    edges: list[EdgeTopology] = []
    for index, (chain, pair) in enumerate(canonical_edges):
        edges.append(
            EdgeTopology(
                index=index,
                vertices=chain,
                start=chain[0],
                end=chain[-1],
                line_start=points[chain[0]],
                line_end=points[chain[-1]],
                faces=pair,
            )
        )

    # Which faces meet at every canonical edge endpoint?
    incident: dict[int, set[int]] = defaultdict(set)
    for chain, pair in chain_uses:
        for endpoint in (chain[0], chain[-1]):
            incident[endpoint].update(pair)

    # Refit corners to the analytic intersection of their incident planes.
    positions: dict[int, Point] = {
        index: point for index, point in enumerate(points)
    }
    corners = sorted(incident)
    max_refit = 0.0
    for corner in corners:
        face_indices = sorted(incident[corner])
        if len(face_indices) < 3:
            continue
        rows: list[Point] = []
        rhs: list[float] = []
        for face_index in face_indices:
            surface = faces[face_index].surface
            if surface.entity not in _SUPPORTED_ENTITIES:
                raise ExactSolidError(
                    "unsupported-surface",
                    f"face[{faces[face_index].face_id}] is {surface.entity!r}; "
                    "cp-06 emits PLANE only",
                )
            normal, offset = _plane_equation(surface)
            if any(abs(_dot(normal, row) - 1.0) < 1e-12 for row in rows):
                continue
            rows.append(normal)
            rhs.append(offset)
        if len(rows) < 3:
            continue
        solution = _least_squares_planes(rows, rhs)
        if solution is None:
            raise ExactSolidError(
                "corner-refit-exceeded",
                f"vertex {corner}: incident planes are singular",
            )
        displacement = _norm(_sub(solution, points[corner]))
        if not math.isfinite(displacement):
            raise ExactSolidError(
                "corner-refit-exceeded",
                f"vertex {corner}: refit is not finite",
            )
        if displacement > CORNER_REFIT_TOLERANCE_MM:
            raise ExactSolidError(
                "corner-refit-exceeded",
                f"vertex {corner}: refit moved {displacement:.6g} mm "
                f"(limit {CORNER_REFIT_TOLERANCE_MM:g} mm)",
            )
        positions[corner] = solution
        max_refit = max(max_refit, displacement)

    max_edge_deviation = 0.0
    refit_edges: list[EdgeTopology] = []
    for edge in edges:
        line_start = positions[edge.start]
        line_end = positions[edge.end]
        direction = _sub(line_end, line_start)
        length = _norm(direction)
        if length == 0.0:
            raise ExactSolidError(
                "corner-refit-exceeded",
                f"edge {edge.index} collapsed to zero length after refit",
            )
        for vertex in edge.vertices[1:-1]:
            point = positions[vertex]
            offset = _sub(point, line_start)
            parallel = _scale(direction, _dot(offset, direction) / (length * length))
            deviation = _norm(_sub(offset, parallel))
            max_edge_deviation = max(max_edge_deviation, deviation)
            if deviation > EDGE_REFIT_TOLERANCE_MM:
                raise ExactSolidError(
                    "corner-refit-exceeded",
                    f"edge {edge.index} vertex {vertex} is {deviation:.6g} mm "
                    f"off the refit line (limit {EDGE_REFIT_TOLERANCE_MM:g} mm)",
                )
        refit_edges.append(
            dataclasses.replace(
                edge,
                line_start=line_start,
                line_end=line_end,
            )
        )

    # Loop classification.  The mesh winding is the solid's outward
    # orientation; the face frame is built with u x v = that normal, so
    # the outer boundary has positive signed area and holes negative.
    built_faces: list[FaceTopology] = []
    for face_index, face in enumerate(faces):
        mesh_normal = _mesh_normal(points, face.triangles)
        surface_normal = _unit(
            tuple(
                float(component)
                for component in (
                    face.surface.params.get("normal")
                    or face.surface.params.get("axis")
                    or (0.0, 0.0, 1.0)
                )
            )
        )
        same_sense = surface_normal is not None and _dot(surface_normal, mesh_normal) >= 0.0
        loop_topologies: list[LoopTopology] = []
        for chain_list in loop_chains[face_index]:
            first_chain = chain_list[0]
            loop_vertices = [first_chain[0]]
            for chain_vertices in chain_list:
                loop_vertices.extend(chain_vertices[1:])
            if loop_vertices[-1] == loop_vertices[0]:
                loop_vertices.pop()
            signed_area = _projected_area(points, loop_vertices, mesh_normal)
            edge_uses: list[tuple[int, bool]] = []
            for chain_vertices in chain_list:
                first_key = (
                    min(chain_vertices[0], chain_vertices[1]),
                    max(chain_vertices[0], chain_vertices[1]),
                )
                neighbor = edge_faces[first_key]
                pair = tuple(
                    sorted(
                        (
                            face_index,
                            neighbor[0] if neighbor[0] != face_index else neighbor[1],
                        )
                    )
                )
                canonical = (
                    tuple(chain_vertices)
                    if chain_vertices[0] <= chain_vertices[-1]
                    else tuple(reversed(chain_vertices))
                )
                key = (canonical, pair)
                edge_uses.append(
                    (edge_index[key], tuple(chain_vertices) == canonical)
                )
            loop_topologies.append(
                LoopTopology(
                    vertices=tuple(loop_vertices),
                    edge_uses=tuple(edge_uses),
                    signed_area=signed_area,
                    is_outer=False,
                )
            )
        if not loop_topologies:
            raise ExactSolidError(
                "loop-role-undecided",
                f"face[{face.face_id}] has no loop",
            )
        positive = [loop for loop in loop_topologies if loop.signed_area > 0.0]
        if not positive:
            raise ExactSolidError(
                "loop-role-undecided",
                f"face[{face.face_id}] has no positively oriented outer loop",
            )
        outer = max(positive, key=lambda loop: loop.signed_area)
        if len(positive) > 1:
            # Coplanar islands inside a hole need a second FACE_OUTER_BOUND
            # on the same face; the planar writer refuses rather than
            # emitting an invalid face.
            raise ExactSolidError(
                "loop-role-undecided",
                f"face[{face.face_id}] has {len(positive)} positive loops",
            )
        classified: list[LoopTopology] = []
        for loop in loop_topologies:
            if loop is outer:
                classified.append(dataclasses.replace(loop, is_outer=True))
            elif loop.signed_area < 0.0:
                classified.append(loop)
            else:
                raise ExactSolidError(
                    "loop-role-undecided",
                    f"face[{face.face_id}] has a non-negative inner loop",
                )
        classified.sort(key=lambda loop: (not loop.is_outer, -abs(loop.signed_area)))
        built_faces.append(
            FaceTopology(
                group=face.group,
                face_id=face.face_id,
                surface=face.surface,
                same_sense=same_sense,
                loops=tuple(classified),
                mesh_normal=mesh_normal,
            )
        )

    faces_sorted = tuple(sorted(built_faces, key=lambda face: face.face_id))
    volume = _signed_volume(
        points,
        [triangle for face in faces for triangle in face.triangles],
    )
    return ShellTopology(
        faces=faces_sorted,
        edges=tuple(refit_edges),
        positions=positions,
        corners=tuple(corners),
        max_refit_mm=max_refit,
        max_edge_deviation_mm=max_edge_deviation,
        signed_volume=volume,
    )


# ---------------------------------------------------------------------------
# STEP writer
# ---------------------------------------------------------------------------


class _Writer:
    """Deterministic instance numbering in emission order."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.counts: dict[str, int] = defaultdict(int)
        self._next = 1

    def add(self, entity_type: str, body: str) -> str:
        reference = f"#{self._next}"
        self._next += 1
        self.lines.append(f"{reference}={body};")
        self.counts[entity_type] += 1
        return reference


def _emit_point(writer: _Writer, position: Point) -> str:
    coordinates = ",".join(_real(component) for component in position)
    return writer.add("CARTESIAN_POINT", f"CARTESIAN_POINT('',({coordinates}))")


def _emit_direction(writer: _Writer, vector: Point) -> str:
    unit = _unit(vector)
    if unit is None:
        raise ExactSolidError("corner-refit-exceeded", "zero-length STEP direction")
    coordinates = ",".join(_real(component) for component in unit)
    return writer.add("DIRECTION", f"DIRECTION('',({coordinates}))")


def _emit_placement(
    writer: _Writer, origin: Point, axis: Point
) -> str:
    point_ref = _emit_point(writer, origin)
    axis_ref = _emit_direction(writer, axis)
    reference_ref = _emit_direction(writer, _ref_direction(axis))
    return writer.add(
        "AXIS2_PLACEMENT_3D",
        f"AXIS2_PLACEMENT_3D('',{point_ref},{axis_ref},{reference_ref})",
    )


def _emit_surface(writer: _Writer, surface: FaceSurface) -> str:
    """Emit the surface of one ``ADVANCED_FACE``.

    Extension point for ``cp-07a``/``cp-08``: add each entity branch here
    and keep the placement helpers shared.
    """
    if surface.entity == "PLANE":
        normal, offset = _plane_equation(surface)
        # STEP's PLANE passes through the AXIS2_PLACEMENT_3D location;
        # ``n . x = offset`` gives ``offset * n`` as that point.  Using
        # ``-offset * n`` (the convention for ``n . x + d = 0``) would
        # move every face by twice its signed distance from the origin.
        origin = _scale(normal, offset)
        placement = _emit_placement(writer, origin, normal)
        return writer.add("PLANE", f"PLANE('',{placement})")
    raise ExactSolidError(
        "unsupported-surface",
        f"{surface.entity!r}: cp-06 emits PLANE only",
    )


def _emit_edge_curve(
    writer: _Writer,
    edge: EdgeTopology,
    vertex_refs: Mapping[int, str],
    point_refs: Mapping[int, str],
) -> str:
    direction = _sub(edge.line_end, edge.line_start)
    length = _norm(direction)
    direction_ref = _emit_direction(writer, direction)
    vector_ref = writer.add(
        "VECTOR", f"VECTOR('',{direction_ref},{_real(length)})"
    )
    line_ref = writer.add(
        "LINE", f"LINE('',{point_refs[edge.start]},{vector_ref})"
    )
    return writer.add(
        "EDGE_CURVE",
        f"EDGE_CURVE('',{vertex_refs[edge.start]},{vertex_refs[edge.end]},"
        f"{line_ref},.T.)",
    )


def _emit_shell(
    writer: _Writer,
    topology: ShellTopology,
) -> str:
    vertex_refs: dict[int, str] = {}
    point_refs: dict[int, str] = {}
    for corner in sorted(topology.positions):
        if corner not in topology.corners:
            continue
        point_ref = _emit_point(writer, topology.positions[corner])
        point_refs[corner] = point_ref
        vertex_refs[corner] = writer.add(
            "VERTEX_POINT", f"VERTEX_POINT('',{point_ref})"
        )
    edge_refs: list[str] = []
    for edge in topology.edges:
        edge_refs.append(_emit_edge_curve(writer, edge, vertex_refs, point_refs))

    face_refs: list[str] = []
    for face in topology.faces:
        surface_ref = _emit_surface(writer, face.surface)
        bounds: list[str] = []
        for loop in face.loops:
            oriented_refs: list[str] = []
            for edge_index, forward in loop.edge_uses:
                sense = ".T." if forward else ".F."
                oriented_refs.append(
                    writer.add(
                        "ORIENTED_EDGE",
                        f"ORIENTED_EDGE('',*,*,{edge_refs[edge_index]},{sense})",
                    )
                )
            loop_ref = writer.add(
                "EDGE_LOOP", f"EDGE_LOOP('',({','.join(oriented_refs)}))"
            )
            bound_kind = "FACE_OUTER_BOUND" if loop.is_outer else "FACE_BOUND"
            bounds.append(
                writer.add(
                    bound_kind,
                    f"{bound_kind}('',{loop_ref},.T.)",
                )
            )
        provenance = face.surface.provenance
        name = (
            f"face[{face.face_id}] {provenance} "
            f"rms={face.surface.rms_mm:.6g} max={face.surface.max_mm:.6g}"
        )
        sense = ".T." if face.same_sense else ".F."
        face_refs.append(
            writer.add(
                "ADVANCED_FACE",
                f"ADVANCED_FACE('{_step_string(name)}',"
                f"({','.join(bounds)}),{surface_ref},{sense})",
            )
        )
    return writer.add(
        "CLOSED_SHELL", f"CLOSED_SHELL('',({','.join(face_refs)}))"
    )


def _make_export(
    *,
    text: str,
    entity_counts: Mapping[str, int],
    annotations: Sequence[str],
    refusal: str | None,
    faces: Sequence[FaceSurface] = (),
    shell_count: int = 0,
) -> ExactStepExport:
    return ExactStepExport(
        step_text=text,
        faces=() if refusal is not None else tuple(faces),
        shell_count=0 if refusal is not None else shell_count,
        chord_vol_tol_rel=1e-6,
        refusal=refusal,
        metadata={
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "entity_counts": dict(entity_counts),
            "annotations": tuple(annotations),
        },
    )


def _refused(
    refusal: str,
    detail: str,
    annotations: Sequence[str] = (),
) -> ExactStepExport:
    return _make_export(
        text="",
        entity_counts={},
        annotations=tuple(annotations) + (detail,),
        refusal=refusal,
    )


def _render_data(
    solids: Sequence[SolidComponent],
    vertices: Sequence[Sequence[float]],
    face_groups: Sequence[FaceGroup],
    surfaces: Any,
    *,
    length_unit: str,
    uncertainty_mm: float,
    part_name: str,
) -> ExactStepExport:
    points = tuple(_point(vertex) for vertex in vertices)
    surface_map = _surface_lookup(surfaces)
    writer = _Writer()
    annotations: list[str] = [
        f"units: caller-supplied {length_unit} (U2 0/108)",
        "uncertainty: "
        f"{uncertainty_mm:g} {length_unit} (caller-supplied accuracy)",
        "topology: canonical shared edges; fan-walk boundary loops; "
        f"corner refit tolerance {CORNER_REFIT_TOLERANCE_MM:g} {length_unit}",
    ]

    # Product structure, always emitted even for the fallback contract.
    application_context = writer.add(
        "APPLICATION_CONTEXT", "APPLICATION_CONTEXT('automotive design')"
    )
    writer.add(
        "APPLICATION_PROTOCOL_DEFINITION",
        "APPLICATION_PROTOCOL_DEFINITION('international standard',"
        f"'automotive_design',2000,{application_context})",
    )
    product_context = writer.add(
        "PRODUCT_CONTEXT",
        f"PRODUCT_CONTEXT('',{application_context},'mechanical')",
    )
    product = writer.add(
        "PRODUCT",
        f"PRODUCT('{_step_string(part_name)}','{_step_string(part_name)}','',"
        f"({product_context}))",
    )
    formation = writer.add(
        "PRODUCT_DEFINITION_FORMATION",
        f"PRODUCT_DEFINITION_FORMATION('','',{product})",
    )
    definition_context = writer.add(
        "PRODUCT_DEFINITION_CONTEXT",
        f"PRODUCT_DEFINITION_CONTEXT('part definition',{application_context},'design')",
    )
    definition = writer.add(
        "PRODUCT_DEFINITION",
        f"PRODUCT_DEFINITION('design','',{formation},{definition_context})",
    )
    definition_shape = writer.add(
        "PRODUCT_DEFINITION_SHAPE",
        f"PRODUCT_DEFINITION_SHAPE('','',{definition})",
    )

    length_unit_ref = writer.add(
        "LENGTH_UNIT",
        "(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))",
    )
    angle_unit_ref = writer.add(
        "PLANE_ANGLE_UNIT",
        "(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))",
    )
    solid_angle_unit_ref = writer.add(
        "SOLID_ANGLE_UNIT",
        "(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())",
    )
    uncertainty_ref = writer.add(
        "UNCERTAINTY_MEASURE_WITH_UNIT",
        "UNCERTAINTY_MEASURE_WITH_UNIT("
        f"LENGTH_MEASURE({_real(uncertainty_mm, 6)}),{length_unit_ref},"
        "'distance_accuracy_value','confusion accuracy')",
    )
    representation_context = writer.add(
        "GEOMETRIC_REPRESENTATION_CONTEXT",
        "(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
        f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({uncertainty_ref}))"
        f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({length_unit_ref},{angle_unit_ref},"
        f"{solid_angle_unit_ref}))REPRESENTATION_CONTEXT('',''))",
    )

    emitted_faces: list[FaceSurface] = []
    shell_count = 0
    solid_refs: list[str] = []
    for solid_index, solid in enumerate(solids):
        outer_topology = build_shell_topology(points, solid.outer, surface_map)
        emitted_faces.extend(face.surface for face in outer_topology.faces)
        shell_refs = [_emit_shell(writer, outer_topology)]
        shell_count += 1
        for void in solid.voids:
            void_topology = build_shell_topology(points, void, surface_map)
            emitted_faces.extend(face.surface for face in void_topology.faces)
            shell_refs.append(_emit_shell(writer, void_topology))
            shell_count += 1
        if solid.voids:
            oriented = [
                writer.add(
                    "ORIENTED_CLOSED_SHELL",
                    f"ORIENTED_CLOSED_SHELL('',*,{shell_ref},.F.)",
                )
                for shell_ref in shell_refs[1:]
            ]
            solid_refs.append(
                writer.add(
                    "BREP_WITH_VOIDS",
                    f"BREP_WITH_VOIDS('',{shell_refs[0]},({','.join(oriented)}))",
                )
            )
        else:
            solid_refs.append(
                writer.add(
                    "MANIFOLD_SOLID_BREP",
                    f"MANIFOLD_SOLID_BREP('',{shell_refs[0]})",
                )
            )
        annotations.append(
            f"solid[{solid_index}]: outer={solid.outer.component_id} "
            f"voids={len(solid.voids)} "
            f"volume={outer_topology.signed_volume:.9g}"
        )
        annotations.append(
            f"solid[{solid_index}] refit max={outer_topology.max_refit_mm:.6g} mm "
            f"edge max={outer_topology.max_edge_deviation_mm:.6g} mm"
        )

    axis_ref = _emit_placement(writer, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    representation = writer.add(
        "ADVANCED_BREP_SHAPE_REPRESENTATION",
        "ADVANCED_BREP_SHAPE_REPRESENTATION('',"
        f"({','.join([*solid_refs, axis_ref])}),{representation_context})",
    )
    writer.add(
        "SHAPE_DEFINITION_REPRESENTATION",
        f"SHAPE_DEFINITION_REPRESENTATION({definition_shape},{representation})",
    )

    description = (
        f"catpart exact solid; length_unit={length_unit} is caller-supplied "
        "(U2 0/108); PLANE-only B-Rep emitted by cp-06"
    )
    lines = [
        "ISO-10303-21;",
        "HEADER;",
        f"FILE_DESCRIPTION(('{_step_string(description)}'),'2;1');",
        "FILE_NAME("
        f"'{_step_string(part_name)}.stp','',('catpart'),('catpart'),"
        "'catpart exact solid','catpart-parser','');",
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));",
        "ENDSEC;",
        "DATA;",
        *writer.lines,
        "ENDSEC;",
        "END-ISO-10303-21;",
    ]
    text = "\n".join(lines) + "\n"
    annotations.append(
        f"faces={sum(len(solid.outer.faces) for solid in solids)} "
        f"solids={len(solids)}"
    )
    return _make_export(
        text=text,
        entity_counts=dict(writer.counts),
        annotations=tuple(annotations),
        refusal=None,
        faces=tuple(emitted_faces),
        shell_count=shell_count,
    )


def render_exact_solid_step(
    vertices: Sequence[Sequence[float]],
    face_groups: Sequence[FaceGroup],
    surfaces: Any,
    *,
    length_unit: str | None = DEFAULT_LENGTH_UNIT,
    uncertainty_mm: float = 1e-5,
    part_name: str = "catpart_exact_solid",
) -> ExactStepExport:
    """Render the closed components as one AP214 STEP text.

    Fail-closed: ``length_unit=None`` refuses ``unit-undetermined``; a
    non-MM unit is not converted; any non-PLANE surface refuses
    ``unsupported-surface``; a mesh with no closed manifold component
    refuses ``no-closed-shell``; topology/refit failures refuse with
    their specific class.  A refused call never returns partial STEP.
    """
    if length_unit is None:
        return _refused(
            "unit-undetermined",
            "no model length unit is decoded (U2 0/108); pass "
            "length_unit='MM' explicitly",
        )
    if length_unit.upper() != _UNIT_MM:
        return _refused(
            "unit-undetermined",
            f"unit {length_unit!r} is not emitted; pass 'MM' "
            "(no unit conversion is decoded)",
        )
    if not math.isfinite(uncertainty_mm) or uncertainty_mm <= 0.0:
        return _refused(
            "unit-undetermined",
            f"uncertainty {uncertainty_mm!r} is not a positive finite length",
        )

    try:
        extraction = extract_closed_components(vertices, face_groups)
    except ExactSolidError as error:
        return _refused(error.refusal, error.detail)
    if not extraction.solids:
        details = "; ".join(
            f"component {item.component_id}: {item.reason} ({item.detail})"
            for item in extraction.excluded
        )
        return _refused(
            "no-closed-shell",
            "no closed manifold component"
            + (f": {details}" if details else " in the triangle set"),
        )
    surface_map = _surface_lookup(surfaces)
    for solid in extraction.solids:
        for shell in (solid.outer, *solid.voids):
            for face in shell.faces:
                surface = surface_map.get(int(face.face_id))
                if surface is None or surface.entity not in ALLOWED_ENTITIES:
                    return _refused(
                        "unsupported-surface",
                        f"face[{face.face_id}] has no allowed analytic surface",
                    )
                if surface.entity not in _SUPPORTED_ENTITIES:
                    return _refused(
                        "unsupported-surface",
                        f"face[{face.face_id}] is {surface.entity!r}; "
                        "cp-06 emits PLANE only",
                    )
    try:
        return _render_data(
            extraction.solids,
            vertices,
            face_groups,
            surfaces,
            length_unit=_UNIT_MM,
            uncertainty_mm=uncertainty_mm,
            part_name=part_name,
        )
    except ExactSolidError as error:
        return _refused(error.refusal, error.detail)


__all__ = [
    "ALLOWED_ENTITIES",
    "CORNER_REFIT_TOLERANCE_MM",
    "ComponentExtraction",
    "EdgeTopology",
    "ExactSolidError",
    "ExactStepExport",
    "ExcludedComponent",
    "FaceGroup",
    "FaceSurface",
    "FaceTopology",
    "LoopTopology",
    "ShellComponent",
    "ShellFaceGroup",
    "ShellTopology",
    "SolidComponent",
    "TriangleUse",
    "build_shell_topology",
    "extract_closed_components",
    "extract_face_boundary_loops",
    "render_exact_solid_step",
]
