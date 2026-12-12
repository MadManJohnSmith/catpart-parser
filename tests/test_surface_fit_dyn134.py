"""dyn-134 phase 2: bounded dense-seed retry of the decoded B-spline matcher.

The shipped matcher scans an 8x8 seed grid.  A spiral-like pole net has
several parameter basins, so a vertex can land in a wrong local minimum
and the group is refused even though the exact surface reproduces it.
The phase-1 census measured 8 such groups (17.95 mm on the coarse scan,
6.3e-05 mm after a 24x24/48 retry).  The fixture below is a synthetic
degree-3 spiral with the same failure mode, so the retry is pinned
without a corpus binary: the coarse scan rejects, the dense scan
confirms, and the acceptance gate is unchanged.

The dense retry must never replace a coarse-accepted surface; it runs
only after every bbox-hit surface was rejected, and its result is
re-verified with the shipped evaluator.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep import surface_fit as sf
from catpart.brep.exact_types import FaceGroup
from catpart.geometry.surface import DecodedBSplineSurface

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]

TURNS = 1.5
POLES = 14
R0 = 10.0
DR = 25.0


def _spiral_surface() -> DecodedBSplineSurface:
    """A clamped cubic spiral (u) ruled over 5 mm (v), degree 1 in v."""

    poles: list[tuple[Point, Point]] = []
    for index in range(POLES):
        t = index / (POLES - 1)
        angle = 2.0 * math.pi * TURNS * t
        radius = R0 + DR * t
        point = (radius * math.cos(angle), radius * math.sin(angle), 0.0)
        poles.append((point, (point[0], point[1], 5.0)))
    knots = [0.0] * 4 + [index / (POLES - 3) for index in range(1, POLES - 3)]
    knots += [1.0] * 4
    values: list[float] = []
    multiplicities: list[int] = []
    for knot in knots:
        if values and values[-1] == knot:
            multiplicities[-1] += 1
        else:
            values.append(knot)
            multiplicities.append(1)
    flat = [point for row in poles for point in row]
    bbox = (
        min(point[0] for point in flat),
        max(point[0] for point in flat),
        min(point[1] for point in flat),
        max(point[1] for point in flat),
        min(point[2] for point in flat),
        max(point[2] for point in flat),
    )
    return DecodedBSplineSurface(
        u_degree=3,
        v_degree=1,
        control_points=tuple(poles),
        u_knots=tuple(values),
        v_knots=(0.0, 1.0),
        u_multiplicities=tuple(multiplicities),
        v_multiplicities=(2, 2),
        weights=None,
        bbox=bbox,
        source_family="a5-03-34",
        source_offset=0,
    )


def _samples(surface: DecodedBSplineSurface, count: int = 41) -> list[Point]:
    return [
        sf._decoded_evaluate(surface, index / (count - 1), 0.0)
        for index in range(count)
    ]


def _band_samples(surface: DecodedBSplineSurface, count: int = 41) -> list[Point]:
    """Sample the ruled band across both v edges so a plane cannot fit it."""

    return [
        sf._decoded_evaluate(
            surface, index / (count - 1), 0.0 if index % 2 == 0 else 1.0
        )
        for index in range(count)
    ]


def _group(points: list[Point]) -> FaceGroup:
    triangles: tuple[Triangle, ...] = tuple(
        (0, index, index + 1) for index in range(1, len(points) - 1)
    )
    return FaceGroup(
        face_id=0,
        component_id=0,
        triangles=triangles,
        provenance="record",
    )


def _coarse_distances(surface: DecodedBSplineSurface, points: list[Point]) -> list[float]:
    u_domain = surface.u_domain
    v_domain = surface.v_domain
    return [
        sf._bspline_project(
            surface,
            point,
            u_domain,
            v_domain,
            coarse_grid=sf.BSPLINE_COARSE_GRID,
            max_iterations=sf.BSPLINE_MAX_ITERATIONS,
            evaluate=sf._decoded_evaluate,
        )[0]
        for point in points
    ]


def _dense_distances(surface: DecodedBSplineSurface, points: list[Point]) -> list[float]:
    u_domain = surface.u_domain
    v_domain = surface.v_domain
    return [
        sf._bspline_project(
            surface,
            point,
            u_domain,
            v_domain,
            coarse_grid=sf.BSPLINE_DENSE_GRID,
            max_iterations=sf.BSPLINE_DENSE_MAX_ITERATIONS,
            evaluate=sf._dense_evaluate,
        )[0]
        for point in points
    ]


def _mixed_windows(
    surface: DecodedBSplineSurface, points: list[Point]
) -> list[list[Point]]:
    """Consecutive sample windows that contain at least one coarse miss."""

    coarse = _coarse_distances(surface, points)
    dense = _dense_distances(surface, points)
    windows: list[list[Point]] = []
    for index, distance in enumerate(coarse):
        if distance <= sf.TOL_MM or dense[index] > sf.TOL_MM:
            continue
        start = max(0, index - 3)
        end = min(len(points), index + 3)
        windows.append(points[start:end])
    return windows


def _mixed_pool(surface: DecodedBSplineSurface) -> list[list[Point]]:
    return _mixed_windows(surface, _samples(surface))


def test_decoded_view_keeps_the_coarse_projection_bit_identical() -> None:
    """The knot-vector cache must not move an already accepted surface."""

    surface = _spiral_surface()
    view = sf._DecodedView(surface)
    points = _samples(surface, 17)
    for point in points:
        raw = sf._bspline_project(
            surface,
            point,
            surface.u_domain,
            surface.v_domain,
            coarse_grid=sf.BSPLINE_COARSE_GRID,
            max_iterations=sf.BSPLINE_MAX_ITERATIONS,
            evaluate=sf._decoded_evaluate,
        )
        cached = sf._bspline_project(
            view,
            point,
            view.u_domain,
            view.v_domain,
            coarse_grid=sf.BSPLINE_COARSE_GRID,
            max_iterations=sf.BSPLINE_MAX_ITERATIONS,
            evaluate=sf._decoded_evaluate,
        )
        assert cached == raw


def test_dense_retry_confirms_where_coarse_rejects(monkeypatch) -> None:
    surface = _spiral_surface()
    windows = _mixed_pool(surface)
    assert windows, "fixture must contain a coarse-miss window"
    pool = windows[0]
    group = _group(pool)

    monkeypatch.setattr(sf, "BSPLINE_DENSE_RETRY_SURFACES", 0)
    assert sf.match_decoded_bspline_group(pool, group, (surface,)) is None

    monkeypatch.setattr(sf, "BSPLINE_DENSE_RETRY_SURFACES", 2)
    matched = sf.match_decoded_bspline_group(pool, group, (surface,))
    assert matched is not None
    assert matched.provenance == "decoded"
    assert matched.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert matched.max_mm <= sf.TOL_MM


def test_dense_retry_never_replaces_a_coarse_match(monkeypatch) -> None:
    surface = _spiral_surface()
    points = _samples(surface)
    coarse = _coarse_distances(surface, points)
    clean_start = None
    for index in range(len(points) - 8):
        if all(distance <= sf.TOL_MM for distance in coarse[index : index + 8]):
            clean_start = index
            break
    assert clean_start is not None
    pool = points[clean_start : clean_start + 8]
    group = _group(pool)

    def explode(*_args, **_kwargs):
        raise AssertionError("a coarse-accepted group must not enter the retry")

    monkeypatch.setattr(sf, "_dense_decoded_retry", explode)
    matched = sf.match_decoded_bspline_group(pool, group, (surface,))
    assert matched is not None
    assert matched.provenance == "decoded"


def test_dense_retry_keeps_the_gate(monkeypatch) -> None:
    surface = _spiral_surface()
    windows = _mixed_pool(surface)
    pool = list(windows[0])
    # Push one vertex 0.05 mm off the exact surface: the dense projection
    # still has to refuse, because the gate is the unchanged 1e-3 mm.
    pool[0] = (pool[0][0] + 0.05, pool[0][1], pool[0][2])
    group = _group(pool)
    calls: list[int] = []
    real = sf._dense_decoded_match

    def recording(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(sf, "_dense_decoded_match", recording)
    assert sf.match_decoded_bspline_group(pool, group, (surface,)) is None
    assert calls, "the dense path must run before the refusal"


def test_dense_retry_is_bounded_by_points_and_budget() -> None:
    surface = _spiral_surface()
    view = sf._DecodedView(surface)
    too_many = [(0.0, 0.0, 0.0)] * (sf.BSPLINE_DENSE_RETRY_MAX_POINTS + 1)
    assert sf._dense_decoded_retry([(1.0, view)], too_many, sf.TOL_MM, [8]) is None

    windows = _mixed_pool(surface)
    pool = windows[0]
    coarse = _coarse_distances(surface, pool)
    rejected = [(max(coarse), view)]
    assert sf._dense_decoded_retry(rejected, pool, sf.TOL_MM, [0]) is None
    match = sf._dense_decoded_retry(rejected, pool, sf.TOL_MM, [1])
    assert match is not None
    assert match[0] <= sf.TOL_MM


def test_dense_verification_uses_the_shipped_evaluator() -> None:
    surface = _spiral_surface()
    view = sf._DecodedView(surface)
    pool = _mixed_pool(surface)[0]
    match = sf._dense_decoded_match(view, pool, sf.TOL_MM)
    assert match is not None
    max_mm, rms_mm, positions = match
    shipped = [
        sf._norm(sf._sub(sf._decoded_evaluate(view, u, v), point))
        for point, (u, v) in positions.items()
    ]
    assert max(shipped) == pytest.approx(max_mm, abs=1e-12)
    assert math.sqrt(sum(value * value for value in shipped) / len(shipped)) == (
        pytest.approx(rms_mm, abs=1e-12)
    )


def test_fit_all_faces_shares_one_dense_budget_per_part(monkeypatch) -> None:
    surface = _spiral_surface()
    pool = _mixed_windows(surface, _band_samples(surface))[0]
    group = _group(pool)
    budgets: list[list[int]] = []
    real = sf._dense_decoded_retry

    def recording(rejected, points, tol_mm, budget):
        budgets.append(budget)
        return real(rejected, points, tol_mm, budget)

    monkeypatch.setattr(sf, "_dense_decoded_retry", recording)
    refined, surfaces = sf.fit_all_faces(
        pool, (group,), decoded_surfaces=(surface,)
    )
    fitted = surfaces[(refined[0].face_id, refined[0].component_id)]
    assert fitted is not None
    assert fitted.provenance == "decoded"
    assert budgets and all(budget is budgets[0] for budget in budgets)
    assert budgets[0][0] < sf.BSPLINE_DENSE_RETRY_BUDGET


def test_refine_decoded_pass_only_fills_unfitted_groups(monkeypatch) -> None:
    """The wiring keeps every historical decision and adds only None slots."""

    surface = _spiral_surface()
    samples = [
        sf._decoded_evaluate(surface, u, v)
        for u in (0.30, 0.32, 0.34)
        for v in (0.0, 1.0)
    ]
    band_triangles = ((0, 1, 3), (0, 3, 2), (2, 3, 5), (2, 5, 4))
    plane = [(20.0, 0.0, 0.0), (30.0, 0.0, 0.0), (30.0, 10.0, 0.0), (20.0, 10.0, 0.0)]
    vertices = plane + samples
    plane_group = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=((0, 1, 2), (0, 2, 3)),
        provenance="record",
    )
    band_group = FaceGroup(
        face_id=1,
        component_id=0,
        triangles=tuple((a + 4, b + 4, c + 4) for a, b, c in band_triangles),
        provenance="record",
    )

    # The H1 population is exactly a group every historical family refuses
    # (phase-1: ``production_fitted = 0`` in every far row).  Simulate that
    # refusal for the band group only; the planar group keeps its fit.
    for name in (
        "fit_plane_group",
        "fit_cylinder_group",
        "fit_cone_group",
        "fit_sphere_group",
        "fit_torus_group",
        "fit_revolution_group",
        "fit_bspline_surface_group",
    ):
        real = getattr(sf, name)

        def refuse_band(*args, _real=real, **kwargs):
            group = args[1] if len(args) > 1 else kwargs.get("group")
            if group is not None and getattr(group, "face_id", None) == 1:
                return None
            return _real(*args, **kwargs)

        monkeypatch.setattr(sf, name, refuse_band)

    refined, fitted = sf.refine_face_groups(
        vertices, (plane_group, band_group), decoded_surfaces=(surface,)
    )
    without_decoded, fitted_without = sf.refine_face_groups(
        vertices, (plane_group, band_group)
    )
    assert len(without_decoded) == len(refined)
    assert set(fitted) == set(fitted_without)
    assert fitted[(0, 0)] is not None
    assert fitted[(0, 0)].entity == "PLANE"
    changed = 0
    for key, base in fitted_without.items():
        if key[0] == 0:
            continue
        assert base is None
        assert fitted[key] is not None
        assert fitted[key].provenance == "decoded"
        assert fitted[key].max_mm <= sf.TOL_MM
        changed += 1
    assert changed, "the refused band must take the decoded pass"
