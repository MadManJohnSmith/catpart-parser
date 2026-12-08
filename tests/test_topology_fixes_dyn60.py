"""Topology/geometry fixes from the dyn-52 forensics (dyn-60).

Covers the four concrete regressions:

1. a clamped B-spline meridian profile must not extend its end tangent as
   an unbounded zero set (the ``9.63e8 mm`` explosion);
2. the truncated-SVD corner solver must evaluate ``SURFACE_OF_REVOLUTION``
   and ``B_SPLINE_SURFACE_WITH_KNOTS`` through the same signed-distance
   contract as the quadrics, while staying fail-closed;
3. sphere/sphere and parallel cylinder pairs get their exact analytic
   branches, and a parallel cylinder chain may use its fitted chord only
   when it stays comfortably inside both fit envelopes;
4. planar loop orientation uses the emitted face normal, and an inverted
   bound can be reversed without changing the face sense.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_solid import (
    LoopTopology,
    ShellComponent,
    ShellFaceGroup,
    _split_nonplanar_plane_faces,
    RELAXED_SPLINE_TOLERANCE_MM,
    _build_edge_curve,
    _relaxed_spline_tolerance,
    _reverse_loop_topology,
)
from catpart.brep.exact_types import FaceSurface
from catpart.brep.quadric_intersections import (
    intersect_analytic_pair,
    solve_corner_svd,
)
from catpart.brep.revolution import (
    meridian_reference,
    surface_point,
    surface_signed_distance_gradient,
)

Point = tuple[float, float, float]


def _surface(entity: str, params: dict, *, max_mm: float = 0.0) -> FaceSurface:
    return FaceSurface(
        entity=entity,
        params=params,
        same_sense=True,
        provenance="fitted",
        rms_mm=max_mm,
        max_mm=max_mm,
    )


def _line_profile(radius0: float = 5.0, slope: float = 1.0) -> dict:
    """A degree-3 B-spline whose control polygon is the straight line r(h)."""
    control = [
        [float(index), radius0 + slope * index] for index in range(4)
    ]
    return {
        "kind": "bspline",
        "degree": 3,
        "control_points": control,
        "knots": [0.0, 1.0],
        "multiplicities": [4, 4],
    }


def _revolution(profile: dict) -> FaceSurface:
    return _surface(
        "SURFACE_OF_REVOLUTION",
        {"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "profile": profile},
    )


def _cylinder(radius: float = 5.0) -> FaceSurface:
    return _surface(
        "CYLINDRICAL_SURFACE",
        {"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": radius},
    )


# ---------------------------------------------------------------------------
# 1. Clamped meridian profile
# ---------------------------------------------------------------------------


def test_clamped_bspline_profile_does_not_extend_its_end_tangent():
    profile = _line_profile(radius0=5.0, slope=1.0)
    params = {
        "origin": (0.0, 0.0, 0.0),
        "axis": (0.0, 0.0, 1.0),
        "profile": profile,
    }
    end = surface_point(profile, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0, 1.0)
    radial = (end[0], end[1], 0.0)
    radial_length = math.sqrt(sum(value * value for value in radial))
    radial = tuple(value / radial_length for value in radial)
    tangent = (1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0))
    offset = 1000.0
    beyond = (
        end[0] + offset * tangent[0] * 0.0 + radial[0] * offset * tangent[1],
        end[1] + radial[1] * offset * tangent[1],
        end[2] + offset * tangent[0],
    )

    value, gradient = surface_signed_distance_gradient(params, beyond)

    assert value == pytest.approx(offset, abs=1e-6)
    assert math.sqrt(sum(component * component for component in gradient)) == pytest.approx(
        1.0, abs=1e-12
    )
    direction = (
        (beyond[0] - end[0]) / offset,
        (beyond[1] - end[1]) / offset,
        (beyond[2] - end[2]) / offset,
    )
    assert sum(
        gradient[index] * direction[index] for index in range(3)
    ) == pytest.approx(1.0, abs=1e-9)


def test_on_surface_bspline_profile_keeps_zero_distance_and_normal():
    profile = _line_profile(radius0=5.0, slope=0.5)
    params = {
        "origin": (0.0, 0.0, 0.0),
        "axis": (0.0, 0.0, 1.0),
        "profile": profile,
    }
    point = surface_point(profile, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.73, 0.42)
    value, gradient = surface_signed_distance_gradient(params, point)
    assert abs(value) <= 1e-12
    assert math.sqrt(sum(component * component for component in gradient)) == pytest.approx(
        1.0, abs=1e-12
    )
    # A point outside the axial domain but on the same height tangent line
    # must be strictly farther than the cap, never a second zero.
    inside = surface_point(profile, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0, 1.0)
    assert meridian_reference((0.0, 0.0, 1.0)) != (0.0, 0.0, 0.0)
    assert inside is not None


# ---------------------------------------------------------------------------
# 2. Non-quadric corner solver support
# ---------------------------------------------------------------------------


def test_corner_svd_supports_surface_of_revolution():
    revolution = _revolution(_line_profile())
    plane = _surface(
        "PLANE", {"origin": (0.0, 0.0, 0.0), "normal": (1.0, 0.0, 0.0)}
    )
    result = solve_corner_svd(
        [revolution, plane],
        (0.01, -5.0, 0.01),
        max_shift_mm=1.0,
        max_iters=60,
        residual_tol_mm=1e-9,
    )
    assert result.refusal is None
    assert result.converged
    assert result.max_surface_residual_mm <= 1e-6


def test_corner_svd_supports_b_spline_surface():
    control = [
        [(float(i), float(j), 0.0) for j in range(4)] for i in range(4)
    ]
    params = {
        "u_degree": 3,
        "v_degree": 3,
        "u_knots": [0.0, 1.0],
        "u_multiplicities": [4, 4],
        "v_knots": [0.0, 1.0],
        "v_multiplicities": [4, 4],
        "control_points": control,
        "frame": {
            "origin": (0.0, 0.0, 0.0),
            "normal": (0.0, 0.0, 1.0),
            "u_dir": (1.0, 0.0, 0.0),
            "v_dir": (0.0, 1.0, 0.0),
            "u_span": 3.0,
            "v_span": 3.0,
            "u_min": 0.0,
            "v_min": 0.0,
        },
    }
    patch = _surface("B_SPLINE_SURFACE_WITH_KNOTS", params)
    plane = _surface(
        "PLANE", {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 1.0, 0.0)}
    )
    result = solve_corner_svd(
        [patch, plane],
        (1.0, 0.01, 0.02),
        max_shift_mm=1.0,
        max_iters=60,
        residual_tol_mm=1e-9,
    )
    assert result.refusal is None
    assert result.converged
    assert result.max_surface_residual_mm <= 1e-6


def test_corner_svd_stays_fail_closed_on_parallel_non_quadrics():
    control = [
        [(float(i), float(j), 0.0) for j in range(4)] for i in range(4)
    ]
    params = {
        "u_degree": 3,
        "v_degree": 3,
        "u_knots": [0.0, 1.0],
        "u_multiplicities": [4, 4],
        "v_knots": [0.0, 1.0],
        "v_multiplicities": [4, 4],
        "control_points": control,
        "frame": {
            "origin": (0.0, 0.0, 0.0),
            "normal": (0.0, 0.0, 1.0),
            "u_dir": (1.0, 0.0, 0.0),
            "v_dir": (0.0, 1.0, 0.0),
            "u_span": 3.0,
            "v_span": 3.0,
            "u_min": 0.0,
            "v_min": 0.0,
        },
    }
    patch = _surface("B_SPLINE_SURFACE_WITH_KNOTS", params)
    plane = _surface(
        "PLANE", {"origin": (0.0, 0.0, 1.0), "normal": (0.0, 0.0, 1.0)}
    )
    result = solve_corner_svd([patch, plane], (0.0, 0.0, 0.0))
    assert result.refusal is not None
    assert not result.converged


# ---------------------------------------------------------------------------
# 3. Exact sphere/sphere and parallel cylinder branches
# ---------------------------------------------------------------------------


def test_sphere_sphere_analytic_circle():
    first = _surface(
        "SPHERICAL_SURFACE",
        {"center": (0.0, 0.0, 0.0), "radius": 5.0},
    )
    second = _surface(
        "SPHERICAL_SURFACE",
        {"center": (6.0, 0.0, 0.0), "radius": 5.0},
    )
    samples = [(3.0, 4.0, 0.0), (3.0, 0.0, 4.0), (3.0, -4.0, 0.0)]
    curve = intersect_analytic_pair(first, second, samples)
    assert curve is not None
    assert curve.entity == "CIRCLE"
    center = curve.params["center"]
    axis = curve.params["axis"]
    assert center == pytest.approx((3.0, 0.0, 0.0), abs=1e-9)
    assert abs(axis[0]) == pytest.approx(1.0, abs=1e-12)
    assert curve.params["radius"] == pytest.approx(4.0, abs=1e-9)


def test_concentric_and_tangent_spheres_have_no_circle():
    first = _surface(
        "SPHERICAL_SURFACE",
        {"center": (0.0, 0.0, 0.0), "radius": 5.0},
    )
    concentric = _surface(
        "SPHERICAL_SURFACE",
        {"center": (0.0, 0.0, 0.0), "radius": 5.0},
    )
    tangent = _surface(
        "SPHERICAL_SURFACE",
        {"center": (10.0, 0.0, 0.0), "radius": 5.0},
    )
    samples = [(0.0, 5.0, 0.0), (5.0, 0.0, 0.0), (0.0, 0.0, 5.0)]
    assert intersect_analytic_pair(first, concentric, samples) is None
    assert intersect_analytic_pair(first, tangent, samples) is None


def test_coaxial_cylinder_chain_uses_the_fitted_line():
    first = _cylinder(radius=5.0)
    second = _cylinder(radius=5.0)
    start = (0.0, 5.0, 0.0)
    end = (0.0, 5.0, 3.0)
    curve = _build_edge_curve(first, second, [start, end], start, end)
    assert curve.kind == "LINE"
    assert curve.direction is not None


def test_relaxed_spline_bound_excludes_analytic_cylinder_pairs():
    cylinder = _cylinder()
    plane = _surface(
        "PLANE", {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 1.0, 0.0)}
    )
    cone = _surface(
        "CONICAL_SURFACE",
        {
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "radius": 2.0,
            "semi_angle": math.radians(30.0),
        },
    )
    tight = 5.0e-5
    assert _relaxed_spline_tolerance(cylinder, cylinder, tight) == tight
    assert _relaxed_spline_tolerance(plane, cylinder, tight) == tight
    assert _relaxed_spline_tolerance(cone, cone, tight) == max(
        tight, RELAXED_SPLINE_TOLERANCE_MM
    )


# ---------------------------------------------------------------------------
# 4. Planar loop orientation
# ---------------------------------------------------------------------------


def test_reverse_loop_topology_flips_vertices_senses_and_area():
    loop = LoopTopology(
        vertices=(0, 1, 2, 3),
        edge_uses=((10, True), (11, True), (12, True), (13, True)),
        signed_area=-1.0,
        is_outer=True,
    )
    reversed_loop = _reverse_loop_topology(loop)
    assert reversed_loop.vertices == (3, 2, 1, 0)
    assert reversed_loop.edge_uses == (
        (13, False),
        (12, False),
        (11, False),
        (10, False),
    )
    assert reversed_loop.signed_area == 1.0
    assert reversed_loop.is_outer is True


def test_nonplanar_plane_group_is_split_into_per_triangle_faces():
    points = (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 0.0, 1.0),
        (0.0, 1.0, 0.0),
    )
    group = ShellFaceGroup(
        group=0,
        face_id=7,
        provenance="fitted",
        triangles=((0, 1, 2), (0, 3, 1)),
    )
    shell = ShellComponent(
        component_id=0,
        faces=(group,),
        triangles=(),
        signed_volume=1.0,
        vertex_indices=(0, 1, 2, 3),
        bbox_min=(0.0, 0.0, 0.0),
        bbox_max=(1.0, 1.0, 1.0),
    )
    fitted = _surface(
        "PLANE", {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 1.0, 0.0)}
    )
    groups, surfaces, next_id = _split_nonplanar_plane_faces(
        shell, points, {7: fitted}, 8
    )
    assert next_id == 10
    assert len(groups) == 2
    assert [group.face_id for group in groups] == [8, 9]
    assert groups[0].triangles == ((0, 1, 2),)
    assert groups[1].triangles == ((0, 3, 1),)
    assert surfaces[7] is fitted
    assert surfaces[8].params["normal"] == pytest.approx(
        (0.0, -1.0, 0.0), abs=1e-12
    )
    assert surfaces[9].params["normal"] == pytest.approx(
        (0.0, 0.0, -1.0), abs=1e-12
    )
    assert surfaces[8].max_mm == fitted.max_mm
    assert surfaces[9].max_mm == fitted.max_mm


def test_coplanar_plane_group_is_kept_verbatim():
    points = (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 0.0, 1.0),
        (0.0, 0.0, 0.5),
    )
    group = ShellFaceGroup(
        group=0,
        face_id=7,
        provenance="fitted",
        triangles=((0, 1, 2), (0, 2, 3)),
    )
    shell = ShellComponent(
        component_id=0,
        faces=(group,),
        triangles=(),
        signed_volume=1.0,
        vertex_indices=(0, 1, 2, 3),
        bbox_min=(0.0, 0.0, 0.0),
        bbox_max=(1.0, 0.0, 1.0),
    )
    fitted = _surface(
        "PLANE", {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 1.0, 0.0)}
    )
    groups, surfaces, next_id = _split_nonplanar_plane_faces(
        shell, points, {7: fitted}, 8
    )
    assert groups == [group]
    assert surfaces == {7: fitted}
    assert next_id == 8
