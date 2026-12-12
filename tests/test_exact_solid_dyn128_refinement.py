"""dyn-128 phase 2: D2 adaptive refinement.

The positive case is a real analytic ``PLANE cap CYLINDRICAL_SURFACE``
circle (the pair whose exact conic branch the census found rejected and
whose spline path is the tight-only family).  The negative case is the
committed branch-bridge edge: it must stay refused, never be accepted
above the tolerance.
"""

from __future__ import annotations

import math

from catpart.brep.exact_solid import (
    FaceSurface,
    _adaptive_projected_spline,
    _evaluate_spline,
    _signed_distance_gradient,
    _surface_distance,
)

Point = tuple[float, float, float]


def _plane(normal: Point, origin: Point) -> FaceSurface:
    return FaceSurface(
        entity="PLANE",
        params={"normal": normal, "origin": origin},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _cylinder(origin: Point, axis: Point, radius: float) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": origin, "axis": axis, "radius": radius},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def test_adaptive_refinement_reaches_tight_tolerance() -> None:
    plane = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 3.0))
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    points = tuple(
        (5.0 * math.cos(angle), 5.0 * math.sin(angle), 3.0)
        for angle in (0.0, 0.55, 1.1, 1.65, 2.2)
    )
    fitted = _adaptive_projected_spline(plane, cylinder, points, 1e-4)
    assert fitted is not None
    control, knots, worst = fitted
    assert worst <= 1e-4
    assert len(control) >= 4
    for index in range(len(knots) - 1):
        if knots[index + 1] - knots[index] <= 1e-15:
            continue
        for fraction in (0.2, 0.4, 0.6, 0.8):
            parameter = knots[index] + fraction * (
                knots[index + 1] - knots[index]
            )
            sample = _evaluate_spline(control, 3, knots, parameter)
            assert _surface_distance(sample, plane) <= 1e-4
            assert _surface_distance(sample, cylinder) <= 1e-4


def test_adaptive_refinement_fails_closed_on_branch_bridge() -> None:
    plane = _plane(
        (-0.0, -1.0, -0.0),
        (-8.74343729019165, -15.0, -3.2363795042037964),
    )
    torus = FaceSurface(
        entity="TOROIDAL_SURFACE",
        params={
            "origin": (-8.743424648688343, -15.468806346156763, -4.185631897846377),
            "axis": (4.647587378345533e-05, 0.3795172213888955, -0.925184671570625),
            "major_radius": 1.6565085848400045,
            "minor_radius": 0.9616402787172835,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0006463187922097768,
    )
    points = (
        (-9.138625893958503, -15.000273266668847, -3.671866350072796),
        (-9.139068, -15.0, -3.60663),
        (-9.146825, -15.0, -3.553844),
        (-8.348251880047025, -15.0002786789133, -3.6718664228572635),
    )
    assert _adaptive_projected_spline(plane, torus, points, 1e-3) is None
    for point in points:
        value, _ = _signed_distance_gradient(torus, point)
        assert math.isfinite(value)


