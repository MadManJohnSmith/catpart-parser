"""Surface-of-revolution fitting (cp-08c).

The synthetic fixtures are exact revolved meshes: a smooth vase and bottle
whose analytic family is not a plane, cylinder, cone, sphere or torus, and
partial patches.  A cylinder/cone built from the same generator must stay
in its simpler family, which is what keeps the Occam ladder byte-stable.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_solid import _surface_distance
from catpart.brep.surface_fit import (
    TOL_MM,
    FaceGroup,
    _fit_meridian_profile,
    fit_cone_group,
    fit_cylinder_group,
    fit_revolution_group,
    refine_face_groups,
)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]
Axis = tuple[float, float, float]


def _unit(value: Axis) -> Axis:
    length = math.sqrt(sum(component * component for component in value))
    return tuple(component / length for component in value)  # type: ignore[return-value]


def _basis(axis: Axis) -> tuple[Axis, Axis]:
    axis = _unit(axis)
    reference = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    first = _unit(
        (
            axis[1] * reference[2] - axis[2] * reference[1],
            axis[2] * reference[0] - axis[0] * reference[2],
            axis[0] * reference[1] - axis[1] * reference[0],
        )
    )
    second = (
        axis[1] * first[2] - axis[2] * first[1],
        axis[2] * first[0] - axis[0] * first[2],
        axis[0] * first[1] - axis[1] * first[0],
    )
    return first, second


def _revolved(
    profile: list[tuple[float, float]],
    *,
    segments: int = 48,
    phi: tuple[float, float] = (0.0, 2.0 * math.pi),
    axis: Axis = (0.0, 0.0, 1.0),
    shift: Point = (3.0, -2.0, 5.0),
) -> tuple[list[Point], list[Triangle]]:
    axis = _unit(axis)
    first, second = _basis(axis)
    closed = abs((phi[1] - phi[0]) - 2.0 * math.pi) < 1e-9
    count = segments if closed else segments + 1
    vertices: list[Point] = []
    for height, radius in profile:
        for index in range(count):
            angle = phi[0] + (phi[1] - phi[0]) * index / segments
            radial = (
                math.cos(angle) * first[0] + math.sin(angle) * second[0],
                math.cos(angle) * first[1] + math.sin(angle) * second[1],
                math.cos(angle) * first[2] + math.sin(angle) * second[2],
            )
            vertices.append(
                (
                    shift[0] + height * axis[0] + radius * radial[0],
                    shift[1] + height * axis[1] + radius * radial[1],
                    shift[2] + height * axis[2] + radius * radial[2],
                )
            )
    triangles: list[Triangle] = []
    for ring in range(len(profile) - 1):
        for index in range(segments):
            following = (index + 1) % count if closed else index + 1
            a = ring * count + index
            b = ring * count + following
            c = (ring + 1) * count + following
            d = (ring + 1) * count + index
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _smooth_profile(count: int = 41) -> list[tuple[float, float]]:
    return [
        (
            9.0 * index / (count - 1),
            10.0
            + 1.2 * math.sin(2.0 * math.pi * index / (count - 1))
            + 0.4 * math.sin(4.0 * math.pi * index / (count - 1)),
        )
        for index in range(count)
    ]


def _assert_revolution(
    surface,
    *,
    shift: Point = (3.0, -2.0, 5.0),
    axis: Axis = (0.0, 0.0, 1.0),
) -> None:
    assert surface is not None
    assert surface.entity == "SURFACE_OF_REVOLUTION"
    assert surface.provenance == "fitted"
    assert surface.max_mm <= TOL_MM
    assert abs(
        sum(surface.params["axis"][index] * axis[index] for index in range(3))
    ) == pytest.approx(1.0, abs=1e-5)
    origin = surface.params["origin"]
    axis = surface.params["axis"]
    delta = [origin[index] - shift[index] for index in range(3)]
    axial = sum(delta[index] * axis[index] for index in range(3))
    perpendicular = [
        delta[index] - axial * axis[index] for index in range(3)
    ]
    assert math.sqrt(sum(value * value for value in perpendicular)) <= 2e-3


def test_smooth_vase_fits_surface_of_revolution():
    vertices, triangles = _revolved(_smooth_profile())
    surface = fit_revolution_group(vertices, _group(triangles))
    _assert_revolution(surface)
    assert surface.params["profile"]["kind"] in {"bspline"}
    assert surface.max_mm <= 0.5 * TOL_MM
    assert surface.same_sense is True
    worst = max(abs(_surface_distance(point, surface)) for point in vertices)
    assert worst <= 1.1 * surface.max_mm + 1e-9


def test_bottle_with_tilted_axis_and_partial_patch():
    axis = _unit((0.22, -0.11, 0.97))
    profile = []
    for index in range(33):
        height = 12.0 * index / 32.0
        radius = 7.0 + 1.4 * math.sin(math.pi * height / 12.0) + 0.35 * height / 12.0
        profile.append((height, radius))
    vertices, triangles = _revolved(
        profile,
        segments=36,
        phi=(0.35, 0.35 + math.pi),
        axis=axis,
        shift=(-4.0, 2.5, -1.0),
    )
    surface = fit_revolution_group(vertices, _group(triangles))
    _assert_revolution(surface, shift=(-4.0, 2.5, -1.0), axis=axis)


def test_cylinder_and_cone_stay_in_their_simpler_families():
    cylinder_profile = [(0.0, 8.0), (20.0, 8.0)]
    vertices, triangles = _revolved(cylinder_profile, segments=32)
    group = _group(triangles)
    assert fit_cylinder_group(vertices, group) is not None
    assert fit_revolution_group(vertices, group) is None

    cone_profile = [(0.0, 5.0), (20.0, 15.0)]
    vertices, triangles = _revolved(cone_profile, segments=32)
    group = _group(triangles)
    assert fit_cone_group(vertices, group) is not None
    assert fit_revolution_group(vertices, group) is None


def test_refine_ladder_keeps_analytic_classification():
    cylinder_vertices, cylinder_triangles = _revolved(
        [(0.0, 8.0), (20.0, 8.0)], segments=32
    )
    vase_vertices, vase_triangles = _revolved(_smooth_profile(), segments=32)
    offset = len(cylinder_vertices)
    vertices = list(cylinder_vertices) + list(vase_vertices)
    groups = [
        _group(cylinder_triangles, face_id=0),
        _group(
            [(a + offset, b + offset, c + offset) for a, b, c in vase_triangles],
            face_id=1,
        ),
    ]
    refined, fitted = refine_face_groups(vertices, groups)
    assert len(refined) == 2
    entities = {
        (group.face_id, group.component_id): fitted[
            (group.face_id, group.component_id)
        ].entity
        for group in refined
    }
    assert entities[(0, 0)] == "CYLINDRICAL_SURFACE"
    assert entities[(1, 0)] == "SURFACE_OF_REVOLUTION"


def test_meridian_profile_occam_order():
    line_heights = [0.0, 1.0, 2.0, 3.0, 4.0]
    line_radii = [5.0 + 0.5 * value for value in line_heights]
    line, maximum, _rms = _fit_meridian_profile(line_heights, line_radii, TOL_MM)
    assert line["kind"] == "line"
    assert maximum <= TOL_MM

    circle_heights = []
    circle_radii = []
    for index in range(33):
        angle = -1.2 + 2.4 * index / 32.0
        circle_heights.append(4.0 + 5.0 * math.cos(angle))
        circle_radii.append(20.0 + 5.0 * math.sin(angle))
    circle, maximum, _rms = _fit_meridian_profile(
        circle_heights, circle_radii, TOL_MM
    )
    assert circle["kind"] == "circle"
    assert maximum <= TOL_MM

    crossing = _fit_meridian_profile(
        [4.0 + 5.0 * math.cos(index / 32.0 * math.pi) for index in range(33)],
        [5.0 * math.sin(index / 32.0 * math.pi) for index in range(33)],
        TOL_MM,
    )
    assert crossing is None or crossing[0]["kind"] != "circle"


def test_revolution_requires_enough_evidence():
    vertices, triangles = _revolved(_smooth_profile(), segments=8)
    assert fit_revolution_group(vertices, _group(triangles[:2])) is None
