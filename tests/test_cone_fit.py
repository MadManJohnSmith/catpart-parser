"""Cone fitting: robust apex seed, Occam gates and refine integration (cp-08a).

The synthetic meshes are exact cones/cylinders, so the fitter must reach
the float64 floor; the partial-patch case is the one the centroid seed of
cp-05 could not fit (its radius changes by millimetres over a narrow
patch and the centroid-axis regression sees a cylinder).
"""

from __future__ import annotations

import math
import random

import pytest

from catpart.brep.surface_fit import (
    TOL_MM,
    FaceGroup,
    fit_cone_group,
    fit_cylinder_group,
    fit_plane_group,
    refine_face_groups,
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


def _band_mesh(
    *,
    semi_angle_deg: float = 30.0,
    r0: float = 10.0,
    height: float = 40.0,
    segments: int = 32,
    axial: int = 4,
    phi: tuple[float, float] = (0.0, 2.0 * math.pi),
    shift: Point = (3.0, -2.0, 5.0),
    closed: bool = True,
) -> tuple[list[Point], list[Triangle]]:
    """A cone band about +Z (optionally a partial angular patch)."""
    semi_angle = math.radians(semi_angle_deg)
    count = segments if closed else segments + 1
    vertices: list[Point] = []
    for i in range(axial + 1):
        h = height * i / axial
        radius = r0 + h * math.tan(semi_angle)
        for j in range(count):
            angle = phi[0] + (phi[1] - phi[0]) * j / segments
            vertices.append(
                (
                    shift[0] + radius * math.cos(angle),
                    shift[1] + radius * math.sin(angle),
                    shift[2] + h,
                )
            )
    triangles: list[Triangle] = []
    span = segments if closed else segments
    for i in range(axial):
        for j in range(span):
            following = (j + 1) % count if closed else j + 1
            a = i * count + j
            b = i * count + following
            c = (i + 1) * count + following
            d = (i + 1) * count + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _apex_mesh(
    *,
    semi_angle_deg: float = 25.0,
    height: float = 20.0,
    segments: int = 32,
    shift: Point = (0.0, 0.0, 0.0),
) -> tuple[list[Point], list[Triangle]]:
    """A full cone from its apex to a base ring, wound outward."""
    semi_angle = math.radians(semi_angle_deg)
    radius = height * math.tan(semi_angle)
    vertices: list[Point] = [shift]
    for j in range(segments):
        angle = 2.0 * math.pi * j / segments
        vertices.append(
            (
                shift[0] + radius * math.cos(angle),
                shift[1] + radius * math.sin(angle),
                shift[2] + height,
            )
        )
    triangles = [
        (0, 1 + (j + 1) % segments, 1 + j) for j in range(segments)
    ]
    return vertices, triangles


def _cylinder_mesh(
    *, radius: float = 8.0, height: float = 30.0, segments: int = 32
) -> tuple[list[Point], list[Triangle]]:
    vertices: list[Point] = []
    for z in (0.0, height):
        for j in range(segments):
            angle = 2.0 * math.pi * j / segments
            vertices.append((radius * math.cos(angle), radius * math.sin(angle), z))
    triangles = []
    for j in range(segments):
        following = (j + 1) % segments
        a, b = j, following
        c, d = segments + following, segments + j
        triangles.append((a, b, c))
        triangles.append((a, c, d))
    return vertices, triangles


def _plane_mesh(*, size: float = 10.0, steps: int = 4) -> tuple[list[Point], list[Triangle]]:
    vertices = [
        (size * i / steps, size * j / steps, 0.0)
        for i in range(steps + 1)
        for j in range(steps + 1)
    ]
    triangles = []
    for i in range(steps):
        for j in range(steps):
            a = i * (steps + 1) + j
            b = a + 1
            c = a + steps + 2
            d = a + steps + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _assert_cone(
    surface,
    *,
    axis: Point,
    semi_angle: float,
    apex: Point,
    tolerance: float,
) -> None:
    assert surface is not None
    assert surface.entity == "CONICAL_SURFACE"
    fitted_axis = tuple(float(component) for component in surface.params["axis"])
    assert abs(_dot(fitted_axis, axis)) == pytest.approx(1.0, abs=1e-9)
    assert float(surface.params["semi_angle"]) == pytest.approx(
        semi_angle, abs=1e-7
    )
    fitted_origin = tuple(float(component) for component in surface.params["origin"])
    fitted_radius = float(surface.params["radius"])
    fitted_apex = tuple(
        fitted_origin[i]
        - fitted_axis[i] * fitted_radius / math.tan(semi_angle)
        for i in range(3)
    )
    assert math.dist(fitted_apex, apex) <= tolerance
    assert surface.max_mm <= TOL_MM


def _dot(a: Point, b: Point) -> float:
    return sum(a[i] * b[i] for i in range(3))


def test_fit_cone_band_shifted_axis() -> None:
    vertices, triangles = _band_mesh()
    fitted = fit_cone_group(vertices, _group(triangles))
    _assert_cone(
        fitted,
        axis=(0.0, 0.0, 1.0),
        semi_angle=math.radians(30.0),
        apex=(3.0, -2.0, 5.0 - 10.0 / math.tan(math.radians(30.0))),
        tolerance=1e-6,
    )
    assert fitted.same_sense is True


def test_fit_cone_partial_patch_uses_normal_apex_seed() -> None:
    # 45 degrees of a tall, narrow cone: the patch's centroid is far from
    # the axis and its radius changes by only a few millimetres.
    vertices, triangles = _band_mesh(
        semi_angle_deg=4.0,
        r0=40.0,
        height=12.0,
        segments=12,
        axial=3,
        phi=(0.2, 0.2 + math.pi / 4.0),
        shift=(0.0, 0.0, 0.0),
        closed=False,
    )
    fitted = fit_cone_group(vertices, _group(triangles))
    _assert_cone(
        fitted,
        axis=(0.0, 0.0, 1.0),
        semi_angle=math.radians(4.0),
        apex=(0.0, 0.0, -40.0 / math.tan(math.radians(4.0))),
        tolerance=1e-5,
    )


def test_fit_cone_from_apex() -> None:
    vertices, triangles = _apex_mesh()
    fitted = fit_cone_group(vertices, _group(triangles))
    _assert_cone(
        fitted,
        axis=(0.0, 0.0, 1.0),
        semi_angle=math.radians(25.0),
        apex=(0.0, 0.0, 0.0),
        tolerance=1e-6,
    )
    assert float(fitted.params["radius"]) >= 0.0


def test_fit_cone_with_decode_noise() -> None:
    vertices, triangles = _band_mesh(segments=40, axial=4)
    rng = random.Random(7)
    noisy = [
        tuple(component + rng.uniform(-2e-5, 2e-5) for component in point)
        for point in vertices
    ]
    fitted = fit_cone_group(noisy, _group(triangles))
    assert fitted is not None
    assert fitted.entity == "CONICAL_SURFACE"
    assert fitted.max_mm <= TOL_MM
    assert float(fitted.params["semi_angle"]) == pytest.approx(
        math.radians(30.0), abs=1e-5
    )


def test_cone_fit_rejects_a_cylinder() -> None:
    vertices, triangles = _cylinder_mesh()
    group = _group(triangles)
    assert fit_cylinder_group(vertices, group) is not None
    assert fit_cone_group(vertices, group) is None


def test_cone_fit_rejects_a_plane() -> None:
    vertices, triangles = _plane_mesh()
    group = _group(triangles)
    assert fit_plane_group(vertices, group) is not None
    assert fit_cone_group(vertices, group) is None


def test_cone_fit_needs_enough_points() -> None:
    vertices, triangles = _apex_mesh(segments=3)
    assert fit_cone_group(vertices, _group(triangles)) is None


def test_refine_face_groups_claims_a_cone() -> None:
    vertices, triangles = _band_mesh()
    refined, surfaces = refine_face_groups(vertices, [_group(triangles)])
    assert len(refined) == 1
    surface = surfaces[(refined[0].face_id, refined[0].component_id)]
    assert surface is not None
    assert surface.entity == "CONICAL_SURFACE"
    assert surface.provenance == "fitted"
