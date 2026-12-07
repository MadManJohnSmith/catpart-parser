"""dyn-45: sliver absorption, CI-safe synthetic geometry (no corpus, no OCCT)."""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.sliver_absorb import (
    LABEL_ABSORBED,
    LABEL_UNABSORBABLE,
    absorb_slivers,
    sliver_metrics,
)


# ---------------------------------------------------------------------------
# Synthetic geometry helpers
# ---------------------------------------------------------------------------


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(vector):
    length = math.sqrt(_dot(vector, vector))
    return tuple(component / length for component in vector)


class _Mesh:
    """Indexed vertices plus winding-correct fan triangulation."""

    def __init__(self) -> None:
        self.vertices: list[tuple[float, float, float]] = []
        self._index: dict[tuple[float, float, float], int] = {}

    def vertex(self, point) -> int:
        point = (float(point[0]), float(point[1]), float(point[2]))
        if point not in self._index:
            self._index[point] = len(self.vertices)
            self.vertices.append(point)
        return self._index[point]

    def polygon(self, points, normal) -> tuple[tuple[int, int, int], ...]:
        indices = [self.vertex(point) for point in points]
        triangles = []
        for i in range(1, len(indices) - 1):
            triangle = (indices[0], indices[i], indices[i + 1])
            a, b, c = (self.vertices[index] for index in triangle)
            if _dot(_cross(_sub(b, a), _sub(c, a)), normal) < 0.0:
                triangle = (triangle[0], triangle[2], triangle[1])
            triangles.append(triangle)
        return tuple(triangles)


def _plane(origin, normal) -> FaceSurface:
    return FaceSurface(
        entity="PLANE",
        params={"origin": tuple(origin), "normal": _unit(normal)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _cylinder(origin, axis, radius) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": tuple(origin), "axis": _unit(axis), "radius": radius},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _group(face_id: int, triangles, component_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=component_id,
        triangles=tuple(triangles),
        provenance="record",
    )


def _key(group: FaceGroup) -> tuple[int, int]:
    return (group.face_id, group.component_id)


def _cube_with_sliver_strip(width: float = 5e-5, *, split_strip: bool = False):
    """A closed 10 mm cube whose bottom face is a big quad plus a thin strip."""
    mesh = _Mesh()
    # Bottom (z=0) is split along y=width: strip [0, width], big [width, 10].
    if split_strip:
        middle = 5.0
        strip_left = mesh.polygon(
            [(0, 0, 0), (middle, 0, 0), (middle, width, 0), (0, width, 0)],
            (0, 0, -1),
        )
        strip_right = mesh.polygon(
            [(middle, 0, 0), (10, 0, 0), (10, width, 0), (middle, width, 0)],
            (0, 0, -1),
        )
        bottom = mesh.polygon(
            [(0, width, 0), (middle, width, 0), (middle, 10, 0), (0, 10, 0)],
            (0, 0, -1),
        ) + mesh.polygon(
            [(middle, width, 0), (10, width, 0), (10, 10, 0), (middle, 10, 0)],
            (0, 0, -1),
        )
    else:
        strip = mesh.polygon(
            [(0, 0, 0), (10, 0, 0), (10, width, 0), (0, width, 0)], (0, 0, -1)
        )
        bottom = mesh.polygon(
            [(0, width, 0), (10, width, 0), (10, 10, 0), (0, 10, 0)], (0, 0, -1)
        )
    top = mesh.polygon(
        [(0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)], (0, 0, 1)
    )
    south = mesh.polygon(
        [(0, 0, 0), (10, 0, 0), (10, 0, 10), (0, 0, 10)], (0, -1, 0)
    )
    north = mesh.polygon(
        [(0, 10, 0), (0, 10, 10), (10, 10, 10), (10, 10, 0)], (0, 1, 0)
    )
    west = mesh.polygon(
        [(0, 0, 0), (0, 0, 10), (0, 10, 10), (0, 10, 0)], (-1, 0, 0)
    )
    east = mesh.polygon(
        [(10, 0, 0), (10, 10, 0), (10, 10, 10), (10, 0, 10)], (1, 0, 0)
    )
    groups = [
        _group(0, strip_left if split_strip else strip),
        _group(1, bottom),
        _group(2, top),
        _group(3, south),
        _group(4, north),
        _group(5, west),
        _group(6, east),
    ]
    if split_strip:
        groups.append(_group(7, strip_right))
    fitted = {
        _key(groups[0]): None,
        _key(groups[1]): _plane((0, 10, 0), (0, 0, -1)),
        _key(groups[2]): _plane((0, 0, 10), (0, 0, 1)),
        _key(groups[3]): _plane((0, 0, 0), (0, -1, 0)),
        _key(groups[4]): _plane((0, 10, 0), (0, 1, 0)),
        _key(groups[5]): _plane((0, 0, 0), (-1, 0, 0)),
        _key(groups[6]): _plane((10, 0, 0), (1, 0, 0)),
    }
    if split_strip:
        fitted[(7, 0)] = None
    return mesh.vertices, groups, fitted


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_sliver_metrics_flags_the_strip():
    vertices, groups, _fitted = _cube_with_sliver_strip()
    metrics = sliver_metrics(vertices, groups[0])
    assert metrics.is_sliver
    assert metrics.n_points == 4
    assert "few-points" in metrics.reasons
    assert "small-area" in metrics.reasons


def test_cube_sliver_strip_is_absorbed_into_the_coplanar_face():
    vertices, groups, fitted = _cube_with_sliver_strip()
    result = absorb_slivers(vertices, groups, fitted)
    assert result.absorbed == 1
    assert result.refused == 0
    assert len(result.groups) == len(groups) - 1
    assert len(result.fitted) == len(result.groups)
    label = result.labels[0]
    assert label.label == LABEL_ABSORBED
    assert (label.target_face_id, label.target_component_id) == (1, 0)
    assert label.max_residual_mm == pytest.approx(0.0, abs=1e-9)
    # The absorbed triangles now belong to the bottom face, whose surface
    # is the untouched fitted plane.
    bottom = next(group for group in result.groups if _key(group) == (1, 0))
    assert len(bottom.triangles) == len(groups[1].triangles) + len(groups[0].triangles)
    assert result.fitted[(1, 0)].entity == "PLANE"
    # The partition is preserved: every triangle of the input is in exactly
    # one output group.
    before = sorted(triangle for group in groups for triangle in group.triangles)
    after = sorted(triangle for group in result.groups for triangle in group.triangles)
    assert before == after


def test_sliver_between_incompatible_surfaces_stays_refused():
    mesh = _Mesh()
    strip = mesh.polygon(
        [(0, 0, 0.5), (10, 0, 0.5), (10, 0.01, 0.5), (0, 0.01, 0.5)],
        (0, 0, 1),
    )
    left = mesh.polygon(
        [(0, 0, 0), (0, 0.01, 0), (0, 0.01, 5), (0, 0, 5)], (1, 0, 0)
    )
    right = mesh.polygon(
        [(10, 0, 1), (10, 0.01, 1), (10, 0.01, 6), (10, 0, 6)], (-1, 0, 0)
    )
    groups = [_group(0, strip), _group(1, left), _group(2, right)]
    fitted = {
        (0, 0): None,
        (1, 0): _plane((0, 0, 0), (1, 0, 0)),
        (2, 0): _plane((10, 0, 1), (-1, 0, 0)),
    }
    result = absorb_slivers(mesh.vertices, groups, fitted)
    assert result.absorbed == 0
    assert result.refused == 1
    assert result.labels[0].label == LABEL_UNABSORBABLE
    assert result.groups == tuple(groups)
    assert result.fitted == fitted


def test_cylinder_sliver_strip_is_absorbed():
    mesh = _Mesh()
    radius = 5.0
    step = 0.1
    width = 0.0005
    heights = (0.0, 10.0)

    def ring(theta):
        return [
            (radius * math.cos(theta), radius * math.sin(theta), height)
            for height in heights
        ]

    big = []
    for theta in (0.0, step):
        big.extend(ring(theta))
    big_triangles = mesh.polygon(
        [big[0], big[1], big[3], big[2]], (-math.sin(step / 2), math.cos(step / 2), 0)
    )
    strip = []
    for theta in (step, step + width):
        strip.extend(ring(theta))
    strip_triangles = mesh.polygon(
        [strip[0], strip[1], strip[3], strip[2]],
        (-math.sin(step), math.cos(step), 0),
    )
    groups = [_group(0, strip_triangles), _group(1, big_triangles)]
    fitted = {
        (0, 0): None,
        (1, 0): _cylinder((0, 0, 0), (0, 0, 1), radius),
    }
    result = absorb_slivers(mesh.vertices, groups, fitted)
    assert result.absorbed == 1
    assert result.refused == 0
    assert result.labels[0].target_face_id == 1


def test_coplanar_but_opposite_winding_is_refused():
    vertices, groups, fitted = _cube_with_sliver_strip()
    reversed_strip = _group(0, tuple(triangle[::-1] for triangle in groups[0].triangles))
    groups = [reversed_strip, *groups[1:]]
    result = absorb_slivers(vertices, groups, fitted)
    assert result.absorbed == 0
    assert result.refused == 1
    assert result.labels[0].label == LABEL_UNABSORBABLE


def test_offset_sliver_is_refused():
    vertices, groups, fitted = _cube_with_sliver_strip()
    # Shift the strip 0.01 mm below the bottom plane: outside the 1e-3 budget.
    moved_vertices = list(vertices)
    strip_refs = {ref for triangle in groups[0].triangles for ref in triangle}
    for ref in strip_refs:
        x, y, z = moved_vertices[ref]
        moved_vertices[ref] = (x, y, z - 0.01)
    result = absorb_slivers(moved_vertices, groups, fitted)
    assert result.absorbed == 0
    assert result.refused == 1


def test_unsupported_neighbour_surface_is_refused():
    vertices, groups, fitted = _cube_with_sliver_strip()
    bspline = FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 1,
            "v_degree": 1,
            "control_points": [
                [(0.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
                [(1.0, 0.0, 0.0), (1.0, 1.0, 0.0)],
            ],
            "u_multiplicities": [2, 2],
            "v_multiplicities": [2, 2],
            "u_knots": [0.0, 1.0],
            "v_knots": [0.0, 1.0],
        },
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    fitted = dict(fitted)
    fitted[(1, 0)] = bspline
    result = absorb_slivers(vertices, groups, fitted)
    assert result.absorbed == 0
    assert result.refused == 1


def test_multiple_slivers_into_one_neighbour():
    vertices, groups, fitted = _cube_with_sliver_strip(split_strip=True)
    # Two thin strips share a lengthwise edge and both border the bottom face.
    result = absorb_slivers(vertices, groups, fitted)
    assert result.absorbed == 2
    assert result.refused == 0
    assert {label.target_face_id for label in result.labels} == {1}
    bottom = next(group for group in result.groups if _key(group) == (1, 0))
    assert len(bottom.triangles) == len(groups[1].triangles) + 4


def test_determinism_and_fitted_order_independence():
    vertices, groups, fitted = _cube_with_sliver_strip()
    first = absorb_slivers(vertices, groups, fitted)
    second = absorb_slivers(vertices, groups, fitted)
    assert first == second
    reversed_fitted = dict(reversed(list(fitted.items())))
    third = absorb_slivers(vertices, groups, reversed_fitted)
    assert third.groups == first.groups
    assert third.labels == first.labels
    # Reversing the group order still absorbs into the same face key.
    reversed_groups = list(reversed(groups))
    fourth = absorb_slivers(vertices, reversed_groups, fitted)
    assert fourth.absorbed == 1
    assert fourth.labels[0].target_face_id == 1


def test_noop_without_slivers():
    vertices, groups, fitted = _cube_with_sliver_strip()
    all_fitted = dict(fitted)
    all_fitted[(0, 0)] = _plane((0, 0, 0), (0, 0, -1))
    result = absorb_slivers(vertices, groups, all_fitted)
    assert result.groups == tuple(groups)
    assert result.fitted == all_fitted
    assert result.labels == ()
    assert result.absorbed == 0
    assert result.refused == 0


def test_duplicate_group_key_is_rejected():
    vertices, groups, fitted = _cube_with_sliver_strip()
    with pytest.raises(ValueError, match="duplicate face group key"):
        absorb_slivers(vertices, [groups[0], groups[0]], fitted)


def test_bad_tolerances_are_rejected():
    vertices, groups, fitted = _cube_with_sliver_strip()
    with pytest.raises(ValueError):
        absorb_slivers(vertices, groups, fitted, tol_mm=0.0)
    with pytest.raises(ValueError):
        absorb_slivers(vertices, groups, fitted, normal_tol_deg=0.0)
