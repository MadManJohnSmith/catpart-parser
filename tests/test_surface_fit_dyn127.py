"""dyn-127: widened seed search and denser B-spline nets (fail-closed).

The dyn-125 ``emitter_refused,unfitted-faces`` cohort left 298 Dev parts
without an exact solid.  Two searches were gate-coupled rather than
contract-coupled, and this suite pins the two additive widenings that
close them:

* the cone/cylinder seed shortlist only refines the best
  ``KASA_PREFILTER_TOP`` seeds (plus those inside
  ``KASA_PREFILTER_TOL_FACTOR * tol_mm``); when that shortlist accepts
  nothing, every scored seed now reaches the LM, still inside the
  unchanged ``1e-3 mm`` gate;
* the generic B-spline graph net grew at most to 14x14 poles; the ladder
  now grows to 20x20 while the group has more unique vertices than poles.

Every assertion is fail-closed in the same direction as the pre-existing
contract: the widening only runs after the strict pass rejected the
group, acceptance still requires ``max_mm <= TOL_MM`` and the cp-04/cp-05
guards, and a patch beyond the denser net is still refused.
"""

from __future__ import annotations

import math

from catpart.brep.exact_types import FaceGroup, validate_surface_params
from catpart.brep.surface_fit import (
    TOL_MM,
    _seed_search_attempts,
    fit_bspline_surface_group,
    fit_cone_group,
    fit_cylinder_group,
)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]
#: TR-1700-scale offset: every fit also proves the centered float64 design.
SHIFT = (-4682.0, 1234.0, -980.25)


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _shifted(vertices: list[Point]) -> list[Point]:
    return [
        (x + SHIFT[0], y + SHIFT[1], z + SHIFT[2]) for x, y, z in vertices
    ]


def _graph_patch(
    *,
    nx: int,
    ny: int,
    amplitude: float,
    cycles_x: float,
    cycles_y: float,
) -> tuple[list[Point], list[Triangle]]:
    vertices: list[Point] = []
    for j in range(ny + 1):
        y = 8.0 * j / ny
        for i in range(nx + 1):
            x = 10.0 * i / nx
            z = amplitude * math.sin(
                cycles_x * math.pi * x / 10.0
            ) * math.sin(cycles_y * math.pi * y / 8.0)
            vertices.append((x + SHIFT[0], y + SHIFT[1], z + SHIFT[2]))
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


def _cone_band(
    *, semi_angle_deg: float = 20.0, r0: float = 10.0, height: float = 24.0
) -> tuple[list[Point], list[Triangle]]:
    semi = math.radians(semi_angle_deg)
    segments, axial = 18, 5
    vertices: list[Point] = []
    for i in range(axial + 1):
        h = height * i / axial
        radius = r0 + h * math.tan(semi)
        for j in range(segments + 1):
            angle = 2.0 * math.pi * j / segments
            vertices.append(
                (
                    radius * math.cos(angle) + SHIFT[0],
                    radius * math.sin(angle) + SHIFT[1],
                    h + SHIFT[2],
                )
            )
    triangles: list[Triangle] = []
    for i in range(axial):
        for j in range(segments):
            a = i * (segments + 1) + j
            b = a + 1
            c = a + segments + 2
            d = a + segments + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _cylinder_band(
    *, radius: float = 6.0, height: float = 12.0
) -> tuple[list[Point], list[Triangle]]:
    segments, axial = 18, 5
    vertices: list[Point] = []
    for i in range(axial + 1):
        z = height * i / axial
        for j in range(segments + 1):
            angle = 2.0 * math.pi * j / segments
            vertices.append(
                (
                    radius * math.cos(angle) + SHIFT[0],
                    radius * math.sin(angle) + SHIFT[1],
                    z + SHIFT[2],
                )
            )
    triangles: list[Triangle] = []
    for i in range(axial):
        for j in range(segments):
            a = i * (segments + 1) + j
            b = a + 1
            c = a + segments + 2
            d = a + segments + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _strict_only(monkeypatch) -> None:
    """Simulate the pre-dyn-127 shortlist: no second seed attempt."""

    import catpart.brep.surface_fit as fitter

    monkeypatch.setattr(
        fitter,
        "_seed_search_attempts",
        lambda selected, scored: [list(selected)],
    )


def _empty_shortlist(monkeypatch) -> None:
    """Cripple the cheap prefilter so the strict pass selects no seed."""

    import catpart.brep.surface_fit as fitter

    monkeypatch.setattr(fitter, "KASA_PREFILTER_TOP", 0)
    monkeypatch.setattr(fitter, "KASA_PREFILTER_TOL_FACTOR", -1.0)


# ---------------------------------------------------------------- B-spline cap


def test_bspline_net_grows_past_fourteen_poles():
    """A 3-cycle saddle needs 20x20 poles; 14x14 cannot reach the gate."""

    import catpart.brep.surface_fit as fitter

    vertices, triangles = _graph_patch(
        nx=30, ny=24, amplitude=4.0, cycles_x=3.0, cycles_y=3.0
    )
    group = _group(triangles)
    surface = fit_bspline_surface_group(vertices, group)
    assert surface is not None
    assert surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert surface.max_mm <= TOL_MM
    assert len(surface.params["control_points"]) == 20
    validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", surface.params)

    original = fitter.BSPLINE_SURFACE_MAX_CONTROLS
    fitter.BSPLINE_SURFACE_MAX_CONTROLS = 14
    try:
        assert fit_bspline_surface_group(vertices, group) is None
    finally:
        fitter.BSPLINE_SURFACE_MAX_CONTROLS = original


def test_bspline_patch_beyond_the_denser_net_is_still_refused():
    """Raising the cap does not approximate a patch it cannot reproduce."""

    vertices, triangles = _graph_patch(
        nx=36, ny=30, amplitude=4.0, cycles_x=3.0, cycles_y=3.0
    )
    assert fit_bspline_surface_group(vertices, _group(triangles)) is None


# ------------------------------------------------------------- seed widening


def test_seed_search_attempts_append_every_scored_seed():
    seeds = [("seed", index) for index in range(7)]
    scored = [(float(index), seed) for index, seed in enumerate(seeds)]
    attempts = _seed_search_attempts([seeds[0], seeds[1]], scored)
    assert attempts[0] == [seeds[0], seeds[1]]
    assert attempts[1] == seeds
    assert len(attempts) == 2


def test_seed_search_attempts_skip_a_redundant_deep_pass():
    seeds = [("seed", index) for index in range(3)]
    scored = [(float(index), seed) for index, seed in enumerate(seeds)]
    assert _seed_search_attempts(list(seeds), scored) == [seeds]


def test_cylinder_deep_seed_pass_runs_only_after_an_empty_shortlist(monkeypatch):
    vertices, triangles = _cylinder_band()
    group = _group(triangles)
    _empty_shortlist(monkeypatch)
    _strict_only(monkeypatch)
    assert fit_cylinder_group(vertices, group) is None

    monkeypatch.undo()
    _empty_shortlist(monkeypatch)
    surface = fit_cylinder_group(vertices, group)
    assert surface is not None
    assert surface.entity == "CYLINDRICAL_SURFACE"
    assert surface.max_mm <= TOL_MM


def test_cone_deep_seed_pass_runs_only_after_an_empty_shortlist(monkeypatch):
    vertices, triangles = _cone_band()
    group = _group(triangles)
    _empty_shortlist(monkeypatch)
    _strict_only(monkeypatch)
    assert fit_cone_group(vertices, group) is None

    monkeypatch.undo()
    _empty_shortlist(monkeypatch)
    surface = fit_cone_group(vertices, group)
    assert surface is not None
    assert surface.entity == "CONICAL_SURFACE"
    assert surface.max_mm <= TOL_MM


def test_deep_search_never_manufactures_a_quadric_from_a_freeform_patch():
    """The wider search keeps every cp-04/cp-05 false-positive guard."""

    vertices, triangles = _graph_patch(
        nx=14, ny=12, amplitude=3.0, cycles_x=1.0, cycles_y=1.0
    )
    group = _group(triangles)
    assert fit_cone_group(vertices, group) is None
    assert fit_cylinder_group(vertices, group) is None


def test_deep_search_leaves_an_accepted_cylinder_byte_identical(monkeypatch):
    """The fallback never replaces a surface the strict pass accepted."""

    vertices, triangles = _cylinder_band()
    group = _group(triangles)
    reference = fit_cylinder_group(vertices, group)
    assert reference is not None
    _strict_only(monkeypatch)
    strict_only = fit_cylinder_group(vertices, group)
    assert strict_only is not None
    assert strict_only.params == reference.params
    assert strict_only.same_sense == reference.same_sense
    assert strict_only.rms_mm == reference.rms_mm
    assert strict_only.max_mm == reference.max_mm
    assert strict_only.provenance == reference.provenance
