"""Generic bicubic B-spline surface fitting (cp-08c).

The fixtures are single-patch graph faces: a smooth saddle, a noisy
saddle inside the fit budget, a planar patch (which must stay PLANE) and
a folded patch (which must be refused, not approximated).  A disconnected
two-patch group is refused as multi-patch ambiguity.
"""

from __future__ import annotations

import math

from catpart.brep.exact_types import FaceGroup, validate_surface_params
from catpart.brep.surface_fit import (
    TOL_MM,
    fit_bspline_surface_group,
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


def _patch(
    *,
    nx: int = 16,
    ny: int = 14,
    amplitude: float = 2.0,
    noise: float = 0.0,
    fold: bool = False,
) -> tuple[list[Point], list[Triangle]]:
    vertices: list[Point] = []
    for j in range(ny + 1):
        y = 8.0 * j / ny
        for i in range(nx + 1):
            x = 10.0 * i / nx
            z = amplitude * math.sin(math.pi * x / 10.0) * math.sin(
                math.pi * y / 8.0
            )
            if noise:
                z += noise * math.sin(1.7 * i + 2.3 * j)
            if fold and i > nx // 2:
                z += 3.0 * (x - 5.0)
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


def _assert_patch(surface, *, tol: float = TOL_MM) -> None:
    assert surface is not None
    assert surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert surface.provenance == "fitted"
    assert surface.max_mm <= tol
    params = surface.params
    validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", params)
    assert params["u_degree"] == params["v_degree"] == 3
    assert "frame" in params
    assert len(params["control_points"]) >= 4
    assert len(params["control_points"][0]) >= 4


def test_saddle_fits_one_bicubic_patch():
    vertices, triangles = _patch()
    surface = fit_bspline_surface_group(vertices, _group(triangles))
    _assert_patch(surface)
    assert len(surface.params["control_points"]) >= 8
    assert surface.max_mm <= 0.5 * TOL_MM


def test_noisy_patch_within_the_fit_budget():
    vertices, triangles = _patch(noise=2e-4)
    surface = fit_bspline_surface_group(vertices, _group(triangles))
    _assert_patch(surface)
    assert surface.max_mm <= TOL_MM


def test_planar_patch_stays_in_the_simpler_family():
    vertices, triangles = _patch(amplitude=0.0)
    group = _group(triangles)
    assert fit_plane_group(vertices, group) is not None
    assert fit_bspline_surface_group(vertices, group) is None


def test_folded_patch_is_refused():
    vertices, triangles = _patch(fold=True)
    assert fit_bspline_surface_group(vertices, _group(triangles)) is None


def test_disconnected_two_patch_group_is_refused():
    first_vertices, first_triangles = _patch(nx=10, ny=8)
    second_vertices, second_triangles = _patch(
        nx=10,
        ny=8,
        fold=True,
    )
    offset = len(first_vertices)
    vertices = list(first_vertices) + [
        (x + 20.0, y, z) for x, y, z in second_vertices
    ]
    triangles = list(first_triangles) + [
        (a + offset, b + offset, c + offset)
        for a, b, c in second_triangles
    ]
    assert fit_bspline_surface_group(vertices, _group(triangles)) is None


def test_control_net_cap_is_honest(monkeypatch):
    import catpart.brep.surface_fit as fitter

    monkeypatch.setattr(fitter, "BSPLINE_SURFACE_MAX_CONTROLS", 4)
    vertices, triangles = _patch()
    assert fit_bspline_surface_group(vertices, _group(triangles)) is None


def test_patch_evaluation_matches_the_mesh():
    from catpart.brep.spline_geometry import surface_evaluate

    vertices, triangles = _patch()
    surface = fit_bspline_surface_group(vertices, _group(triangles))
    _assert_patch(surface)
    frame = surface.params["frame"]
    origin = frame["origin"]
    u_dir = frame["u_dir"]
    v_dir = frame["v_dir"]
    worst = 0.0
    for point in vertices:
        u = (
            sum((point[index] - origin[index]) * u_dir[index] for index in range(3))
            - frame["u_min"]
        ) / frame["u_span"]
        v = (
            sum((point[index] - origin[index]) * v_dir[index] for index in range(3))
            - frame["v_min"]
        ) / frame["v_span"]
        sample = surface_evaluate(surface.params, u, v)
        distance = math.sqrt(
            sum((sample[index] - point[index]) ** 2 for index in range(3))
        )
        worst = max(worst, distance)
    assert worst <= TOL_MM


def test_refine_ladder_keeps_planar_and_fits_freeform():
    planar_vertices, planar_triangles = _patch(amplitude=0.0, nx=4, ny=4)
    saddle_vertices, saddle_triangles = _patch()
    offset = len(planar_vertices)
    vertices = list(planar_vertices) + list(saddle_vertices)
    groups = [_group(planar_triangles, 0), _group(
        [(a + offset, b + offset, c + offset) for a, b, c in saddle_triangles],
        1,
    )]
    refined, fitted = refine_face_groups(vertices, groups)
    entities = {
        (group.face_id, group.component_id): fitted[
            (group.face_id, group.component_id)
        ].entity
        for group in refined
    }
    assert entities[(0, 0)] == "PLANE"
    assert entities[(1, 0)] == "B_SPLINE_SURFACE_WITH_KNOTS"
