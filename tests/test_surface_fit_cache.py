"""Identity-cache safety and bit-exact parity for the surface-fit fast path.

The fit ladder asks every family to resolve the same immutable face group,
so ``_group_triangles``, ``_unique_points`` and ``_plane_geometry`` keep a
one-entry identity-keyed cache.  These tests pin the hit/miss contract, the
identity isolation between equal-but-distinct inputs, and the fact that no
caller of the cached lists mutates them in place.  Every analytic family
(plane, cylinder, cone, sphere, torus, revolution and B-spline) is fitted
cold and then warm, and the two surfaces must compare bit-exactly.
"""

from __future__ import annotations

import copy
import math

import pytest

from catpart.brep import surface_fit
from catpart.brep.surface_fit import (
    FaceGroup,
    _group_triangles,
    _plane_geometry,
    _unique_points,
    fit_bspline_surface_group,
    fit_cone_group,
    fit_cylinder_group,
    fit_plane_group,
    fit_revolution_group,
    fit_sphere_group,
    fit_torus_group,
)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


@pytest.fixture(autouse=True)
def _empty_caches():
    """Every test starts and ends with the one-entry caches empty."""

    for name in (
        "_GROUP_TRIANGLES_CACHE",
        "_UNIQUE_POINTS_CACHE",
        "_PLANE_GEOMETRY_CACHE",
    ):
        setattr(surface_fit, name, None)
    yield
    for name in (
        "_GROUP_TRIANGLES_CACHE",
        "_UNIQUE_POINTS_CACHE",
        "_PLANE_GEOMETRY_CACHE",
    ):
        setattr(surface_fit, name, None)


# ---------------------------------------------------------------- meshes


def _plane_mesh(*, size: float = 10.0, steps: int = 4) -> tuple[list[Point], list[Triangle]]:
    vertices = [
        (size * i / steps, size * j / steps, 0.0)
        for i in range(steps + 1)
        for j in range(steps + 1)
    ]
    triangles: list[Triangle] = []
    for i in range(steps):
        for j in range(steps):
            a = i * (steps + 1) + j
            b = a + 1
            c = a + steps + 2
            d = a + steps + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _cylinder_mesh(
    *, radius: float = 8.0, height: float = 30.0, segments: int = 48
) -> tuple[list[Point], list[Triangle]]:
    vertices: list[Point] = []
    for z in (0.0, height):
        for j in range(segments):
            angle = 2.0 * math.pi * j / segments
            vertices.append((radius * math.cos(angle), radius * math.sin(angle), z))
    triangles: list[Triangle] = []
    for j in range(segments):
        following = (j + 1) % segments
        triangles.append((j, following, segments + following))
        triangles.append((j, segments + following, segments + j))
    return vertices, triangles


def _cone_band_mesh(
    *,
    semi_angle_deg: float = 30.0,
    r0: float = 10.0,
    height: float = 40.0,
    segments: int = 32,
    axial: int = 4,
    shift: Point = (3.0, -2.0, 5.0),
) -> tuple[list[Point], list[Triangle]]:
    semi_angle = math.radians(semi_angle_deg)
    vertices: list[Point] = []
    for i in range(axial + 1):
        h = height * i / axial
        radius = r0 + h * math.tan(semi_angle)
        for j in range(segments):
            angle = 2.0 * math.pi * j / segments
            vertices.append(
                (
                    shift[0] + radius * math.cos(angle),
                    shift[1] + radius * math.sin(angle),
                    shift[2] + h,
                )
            )
    triangles: list[Triangle] = []
    for i in range(axial):
        for j in range(segments):
            following = (j + 1) % segments
            a = i * segments + j
            b = i * segments + following
            c = (i + 1) * segments + following
            d = (i + 1) * segments + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _dot(a: Point, b: Point) -> float:
    return sum(a[i] * b[i] for i in range(3))


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _orient(
    vertices: list[Point], triangles: list[Triangle], outward
) -> list[Triangle]:
    oriented: list[Triangle] = []
    for a, b, c in triangles:
        normal = _cross(_sub(vertices[b], vertices[a]), _sub(vertices[c], vertices[a]))
        centroid = tuple(
            (vertices[a][i] + vertices[b][i] + vertices[c][i]) / 3.0
            for i in range(3)
        )
        oriented.append((a, b, c) if _dot(normal, outward(centroid)) >= 0.0 else (a, c, b))
    return oriented


def _sphere_mesh(
    *, radius: float = 25.0, rows: int = 16, columns: int = 48
) -> tuple[list[Point], list[Triangle]]:
    shift: Point = (-4682.0, 1234.0, -980.25)
    vertices: list[Point] = []
    for i in range(rows + 1):
        latitude = math.pi * i / rows
        for j in range(columns):
            longitude = 2.0 * math.pi * j / columns
            vertices.append(
                (
                    shift[0] + radius * math.sin(latitude) * math.cos(longitude),
                    shift[1] + radius * math.sin(latitude) * math.sin(longitude),
                    shift[2] + radius * math.cos(latitude),
                )
            )
    triangles: list[Triangle] = []
    for i in range(rows):
        for j in range(columns):
            a = i * columns + j
            b = i * columns + (j + 1) % columns
            c = (i + 1) * columns + (j + 1) % columns
            d = (i + 1) * columns + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, _orient(vertices, triangles, lambda point: _sub(point, shift))


def _torus_mesh(
    *,
    major: float = 40.0,
    minor: float = 8.0,
    longitude_steps: int = 48,
    tube_steps: int = 32,
) -> tuple[list[Point], list[Triangle]]:
    shift: Point = (-4682.0, 1234.0, -980.25)
    vertices: list[Point] = []
    for i in range(longitude_steps):
        angle = 2.0 * math.pi * i / longitude_steps
        for j in range(tube_steps):
            tube_angle = 2.0 * math.pi * j / tube_steps
            ring = major + minor * math.cos(tube_angle)
            vertices.append(
                (
                    shift[0] + ring * math.cos(angle),
                    shift[1] + ring * math.sin(angle),
                    shift[2] + minor * math.sin(tube_angle),
                )
            )
    triangles: list[Triangle] = []
    for i in range(longitude_steps):
        next_i = (i + 1) % longitude_steps
        for j in range(tube_steps):
            next_j = (j + 1) % tube_steps
            a = i * tube_steps + j
            b = i * tube_steps + next_j
            c = next_i * tube_steps + next_j
            d = next_i * tube_steps + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))

    def outward(point: Point) -> Point:
        angle = math.atan2(point[1] - shift[1], point[0] - shift[0])
        centre = (
            shift[0] + major * math.cos(angle),
            shift[1] + major * math.sin(angle),
            shift[2],
        )
        return _sub(point, centre)

    return vertices, _orient(vertices, triangles, outward)


def _revolution_mesh() -> tuple[list[Point], list[Triangle]]:
    # Smooth vase profile from the cp-08c revolution suite.
    count = 41
    profile = [
        (
            9.0 * index / (count - 1),
            10.0
            + 1.2 * math.sin(2.0 * math.pi * index / (count - 1))
            + 0.4 * math.sin(4.0 * math.pi * index / (count - 1)),
        )
        for index in range(count)
    ]
    segments = 48
    shift: Point = (3.0, -2.0, 5.0)
    vertices: list[Point] = []
    for height, radius in profile:
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append(
                (
                    shift[0] + radius * math.cos(angle),
                    shift[1] + radius * math.sin(angle),
                    shift[2] + height,
                )
            )
    triangles: list[Triangle] = []
    for ring in range(len(profile) - 1):
        for index in range(segments):
            following = (index + 1) % segments
            a = ring * segments + index
            b = ring * segments + following
            c = (ring + 1) * segments + following
            d = (ring + 1) * segments + index
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _bspline_patch() -> tuple[list[Point], list[Triangle]]:
    nx, ny = 16, 14
    vertices: list[Point] = []
    for j in range(ny + 1):
        y = 8.0 * j / ny
        for i in range(nx + 1):
            x = 10.0 * i / nx
            z = 2.0 * math.sin(math.pi * x / 10.0) * math.sin(math.pi * y / 8.0)
            vertices.append((x, y, z))
    triangles: list[Triangle] = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            b = a + 1
            c = a + nx + 2
            d = a + nx + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


# ------------------------------------------------------- cache contracts


def test_group_triangles_cache_hits_and_isolates_identity() -> None:
    vertices, triangles = _plane_mesh()
    group = _group(triangles)
    first_positions, first_refs = _group_triangles(vertices, group)
    second_positions, second_refs = _group_triangles(vertices, group)

    assert second_positions is first_positions
    assert second_refs is first_refs
    assert surface_fit._GROUP_TRIANGLES_CACHE == (
        group,
        vertices,
        first_positions,
        first_refs,
    )

    other = _group(triangles, face_id=1)
    third_positions, third_refs = _group_triangles(vertices, other)
    assert third_positions is not first_positions
    assert third_refs is not first_refs
    assert third_positions == first_positions
    assert third_refs == first_refs
    # The one-entry cache now holds the newer group, not both.
    assert surface_fit._GROUP_TRIANGLES_CACHE[0] is other


def test_unique_points_cache_hits_and_isolates_identity() -> None:
    vertices, raw = _plane_mesh()
    triangles, _refs = _group_triangles(vertices, _group(raw))

    first = _unique_points(triangles)
    second = _unique_points(triangles)
    assert second is first

    equal_but_distinct = list(triangles)
    third = _unique_points(equal_but_distinct)
    assert third is not first
    assert third == first
    assert surface_fit._UNIQUE_POINTS_CACHE[0] is equal_but_distinct


def test_plane_geometry_cache_hits_and_isolates_identity() -> None:
    vertices, raw = _plane_mesh()
    triangles, _refs = _group_triangles(vertices, _group(raw))
    points = _unique_points(triangles)

    first = _plane_geometry(points, triangles)
    second = _plane_geometry(points, triangles)
    assert first is not None
    assert second is first

    equal_points = list(points)
    third = _plane_geometry(equal_points, triangles)
    assert third == first
    assert third is not first
    assert surface_fit._PLANE_GEOMETRY_CACHE[0] is equal_points


def test_plane_geometry_does_not_cache_a_refusal() -> None:
    vertices, raw = _plane_mesh()
    triangles, _refs = _group_triangles(vertices, _group(raw))
    points = _unique_points(triangles)

    assert _plane_geometry(points[:2], triangles) is None
    assert surface_fit._PLANE_GEOMETRY_CACHE is None


def test_cached_lists_are_not_mutated_by_the_fit_ladder() -> None:
    vertices, raw = _torus_mesh(longitude_steps=36, tube_steps=24)
    group = _group(raw)
    triangles, refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    geometry = _plane_geometry(points, triangles)
    assert geometry is not None

    snapshot_triangles = copy.deepcopy(triangles)
    snapshot_refs = copy.deepcopy(refs)
    snapshot_points = copy.deepcopy(points)
    snapshot_geometry = copy.deepcopy(geometry)

    assert fit_torus_group(vertices, group) is not None

    assert triangles == snapshot_triangles
    assert refs == snapshot_refs
    assert points == snapshot_points
    assert geometry == snapshot_geometry
    # Identity is preserved: the fit read the same cached objects.
    assert surface_fit._GROUP_TRIANGLES_CACHE[2] is triangles
    assert surface_fit._GROUP_TRIANGLES_CACHE[3] is refs
    assert surface_fit._UNIQUE_POINTS_CACHE[1] is points
    assert surface_fit._PLANE_GEOMETRY_CACHE[2] is geometry


# ------------------------------------------------------- warm parity


def _plane_case():
    vertices, triangles = _plane_mesh()
    return vertices, _group(triangles), fit_plane_group, "PLANE"


def _cylinder_case():
    vertices, triangles = _cylinder_mesh()
    return vertices, _group(triangles), fit_cylinder_group, "CYLINDRICAL_SURFACE"


def _cone_case():
    vertices, triangles = _cone_band_mesh()
    return vertices, _group(triangles), fit_cone_group, "CONICAL_SURFACE"


def _sphere_case():
    vertices, triangles = _sphere_mesh()
    return vertices, _group(triangles), fit_sphere_group, "SPHERICAL_SURFACE"


def _torus_case():
    vertices, triangles = _torus_mesh(longitude_steps=36, tube_steps=24)
    return vertices, _group(triangles), fit_torus_group, "TOROIDAL_SURFACE"


def _revolution_case():
    vertices, triangles = _revolution_mesh()
    return vertices, _group(triangles), fit_revolution_group, "SURFACE_OF_REVOLUTION"


def _bspline_case():
    vertices, triangles = _bspline_patch()
    return (
        vertices,
        _group(triangles),
        fit_bspline_surface_group,
        "B_SPLINE_SURFACE_WITH_KNOTS",
    )


@pytest.mark.parametrize(
    "build",
    [
        _plane_case,
        _cylinder_case,
        _cone_case,
        _sphere_case,
        _torus_case,
        _revolution_case,
        _bspline_case,
    ],
    ids=["plane", "cylinder", "cone", "sphere", "torus", "revolution", "bspline"],
)
def test_warm_cache_is_bit_exact(build) -> None:
    vertices, group, fit, entity = build()

    cold = fit(vertices, group)
    assert cold is not None
    assert cold.entity == entity
    cached = (
        surface_fit._GROUP_TRIANGLES_CACHE,
        surface_fit._UNIQUE_POINTS_CACHE,
        surface_fit._PLANE_GEOMETRY_CACHE,
    )
    assert all(entry is not None for entry in cached)

    warm = fit(vertices, group)
    assert warm == cold
    # A hit never replaces the entry, so the cached objects are the same.
    assert surface_fit._GROUP_TRIANGLES_CACHE is cached[0]
    assert surface_fit._UNIQUE_POINTS_CACHE is cached[1]
    assert surface_fit._PLANE_GEOMETRY_CACHE is cached[2]
