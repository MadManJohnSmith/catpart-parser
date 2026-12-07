"""Unit tests for the cp-05 quadric / decoded B-spline fitter.

Synthetic tessellations only, every positional fixture shifted to
``X = -4682 mm`` (TR-1700 scale) so each fit also proves the
centroid-centered ``float64`` design.  The suite pins:

- cone exterior/interior (axis toward increasing radius, non-negative
  origin radius, ``same_sense`` from the winding);
- sphere exterior/interior;
- torus and a 60 degree toroidal fillet, with and without neighbour
  axes;
- a decoded bicubic B-spline, non-rational (compact ``a5 03 34``) and
  rational (E5 ``0x00e7``), through ``decode_exact_surfaces`` and
  ``match_decoded_bspline_group`` (``provenance="decoded"`` and winding
  derived ``same_sense``);
- the fail-closed decoder and the anti-false-positive discriminations:
  a cylinder is never a cone or a torus, a sphere is never a torus, a
  random surface never matches a decoded B-spline, and ``fit_all_faces``
  keeps a mixed plane/cylinder/cone/sphere/torus solid on the Occam
  ladder.

Every returned surface is checked against the closed-key
``validate_surface_params`` contract of ``exact_types``.
"""

from __future__ import annotations

import math
import struct

import pytest

from catpart.brep.surface_fit import (
    FaceGroup,
    fit_all_faces,
    fit_cone_group,
    fit_cylinder_group,
    fit_sphere_group,
    fit_torus_group,
    match_decoded_bspline_group,
    validate_surface_params,
)
from catpart.geometry import surface

import fixtures_gen

TOL = 1e-3
SHIFT = (-4682.0, 1234.0, -980.25)

ENTITY_KEYS = {
    "PLANE": {"origin", "normal"},
    "CYLINDRICAL_SURFACE": {"origin", "axis", "radius"},
    "CONICAL_SURFACE": {"origin", "axis", "radius", "semi_angle"},
    "SPHERICAL_SURFACE": {"center", "radius"},
    "TOROIDAL_SURFACE": {"origin", "axis", "major_radius", "minor_radius"},
    "B_SPLINE_SURFACE_WITH_KNOTS": {
        "u_degree",
        "v_degree",
        "control_points",
        "u_multiplicities",
        "v_multiplicities",
        "u_knots",
        "v_knots",
        "weights",
        "u_closed",
        "v_closed",
        "surface_form",
    },
}


# ---------------------------------------------------------------- helpers


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _norm(a):
    return math.sqrt(_dot(a, a))


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _group(triangles, face_id=0):
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _assert_contract(surface_fit, entity):
    assert surface_fit is not None
    assert surface_fit.entity == entity
    validate_surface_params(entity, surface_fit.params)
    required = ENTITY_KEYS[entity]
    assert set(surface_fit.params) <= required
    for key in ("origin", "center", "axis", "normal"):
        if key in surface_fit.params:
            assert all(
                math.isfinite(component) for component in surface_fit.params[key]
            )
    assert math.isfinite(surface_fit.rms_mm) and surface_fit.rms_mm >= 0.0
    assert math.isfinite(surface_fit.max_mm) and surface_fit.max_mm >= 0.0
    return surface_fit


def _orient(triangles, vertices, outward):
    """Wind every triangle so its cross agrees with ``outward(centroid)``."""

    oriented = []
    for triangle in triangles:
        a, b, c = (vertices[index] for index in triangle)
        cross = _cross(_sub(b, a), _sub(c, a))
        centroid = tuple((a[k] + b[k] + c[k]) / 3.0 for k in range(3))
        if _dot(cross, outward(centroid)) < 0.0:
            oriented.append((triangle[0], triangle[2], triangle[1]))
        else:
            oriented.append(triangle)
    return oriented


def _cone_mesh(*, semi_angle_deg=20.0, r0=10.0, height=40.0, segments=24, axial=6):
    """Cone about +X at SHIFT, wound outward (``same_sense=True``)."""

    semi_angle = math.radians(semi_angle_deg)
    vertices = []
    for i in range(axial + 1):
        h = height * i / axial
        rho = r0 + h * math.tan(semi_angle)
        for j in range(segments):
            phi = 2.0 * math.pi * j / segments
            vertices.append(
                (
                    SHIFT[0] + h,
                    SHIFT[1] + rho * math.cos(phi),
                    SHIFT[2] + rho * math.sin(phi),
                )
            )
    triangles = []
    for i in range(axial):
        for j in range(segments):
            following = (j + 1) % segments
            a = i * segments + j
            d = i * segments + following
            b = (i + 1) * segments + j
            c = (i + 1) * segments + following
            triangles.append((a, d, c))
            triangles.append((a, c, b))
    return vertices, triangles, semi_angle, r0


def _sphere_mesh(*, radius=25.0, theta=(0.25, 1.1), phi=(0.4, 2.2), rows=7, columns=9):
    """A two-coordinate sphere sector at SHIFT, wound outward."""

    vertices = []
    for i in range(rows + 1):
        angle = theta[0] + (theta[1] - theta[0]) * i / rows
        for j in range(columns + 1):
            longitude = phi[0] + (phi[1] - phi[0]) * j / columns
            vertices.append(
                (
                    SHIFT[0] + radius * math.sin(angle) * math.cos(longitude),
                    SHIFT[1] + radius * math.sin(angle) * math.sin(longitude),
                    SHIFT[2] + radius * math.cos(angle),
                )
            )
    triangles = []
    stride = columns + 1
    for i in range(rows):
        for j in range(columns):
            a = i * stride + j
            b = a + 1
            c = a + stride + 1
            d = a + stride
            triangles.append((a, b, c))
            triangles.append((a, c, d))

    def outward(point):
        return _sub(point, SHIFT)

    return vertices, _orient(triangles, vertices, outward)


def _torus_mesh(
    *,
    major=40.0,
    minor=8.0,
    phi=(0.0, 2.0 * math.pi),
    theta=(0.0, 2.0 * math.pi),
    phi_steps=16,
    theta_steps=12,
):
    """A torus about +Z at SHIFT, wound outward from the tube centre."""

    vertices = []
    for i in range(phi_steps + 1):
        longitude = phi[0] + (phi[1] - phi[0]) * i / phi_steps
        for j in range(theta_steps + 1):
            tube_angle = theta[0] + (theta[1] - theta[0]) * j / theta_steps
            ring = major + minor * math.cos(tube_angle)
            vertices.append(
                (
                    SHIFT[0] + ring * math.cos(longitude),
                    SHIFT[1] + ring * math.sin(longitude),
                    SHIFT[2] + minor * math.sin(tube_angle),
                )
            )
    triangles = []
    stride = theta_steps + 1
    for i in range(phi_steps):
        for j in range(theta_steps):
            a = i * stride + j
            b = a + 1
            c = a + stride + 1
            d = a + stride
            triangles.append((a, b, c))
            triangles.append((a, c, d))

    def outward(point):
        longitude = math.atan2(point[1] - SHIFT[1], point[0] - SHIFT[0])
        tube_center = (
            SHIFT[0] + major * math.cos(longitude),
            SHIFT[1] + major * math.sin(longitude),
            SHIFT[2],
        )
        return _sub(point, tube_center)

    return vertices, _orient(triangles, vertices, outward)


def _cylinder_mesh(*, radius=8.0, height=20.0, segments=24):
    vertices = []
    for i in range(2):
        axial = i * height
        for j in range(segments):
            phi = 2.0 * math.pi * j / segments
            vertices.append(
                (
                    SHIFT[0] + axial,
                    SHIFT[1] + radius * math.cos(phi),
                    SHIFT[2] + radius * math.sin(phi),
                )
            )
    triangles = []
    for j in range(segments):
        following = (j + 1) % segments
        triangles.append((j, following, segments + following))
        triangles.append((j, segments + following, segments + j))
    return vertices, triangles


def _plane_mesh(*, size=40.0):
    vertices = [
        (SHIFT[0] - size, SHIFT[1] - size, SHIFT[2]),
        (SHIFT[0] - size, SHIFT[1] + size, SHIFT[2]),
        (SHIFT[0] + size, SHIFT[1] + size, SHIFT[2]),
        (SHIFT[0] + size, SHIFT[1] - size, SHIFT[2]),
    ]
    return vertices, [(0, 1, 2), (0, 2, 3)]


# ------------------------------------------------------------ B-spline bytes


def _f64(*values):
    return b"".join(struct.pack("<d", value) for value in values)


def _compact_lane(degree, knots, multiplicities):
    return (
        bytes(
            [
                (degree << 2) | 1,
                (len(knots) << 2) | 1,
                surface.COMPACT_KNOTS_EXPLICIT,
            ]
        )
        + _f64(*knots)
        + bytes([(count << 2) | 1 for count in multiplicities])
    )


def _bicubic_control_points():
    return [
        [
            (SHIFT[0] + 10.0 * j, SHIFT[1] + 8.0 * i, SHIFT[2] + 0.5 * i * i + 0.1 * i * j)
            for j in range(4)
        ]
        for i in range(4)
    ]


def _compact_payload(control_points):
    blob = (
        _compact_lane(3, (0.0, 1.0), (4, 4))
        + _compact_lane(3, (0.0, 1.0), (4, 4))
        + b"\x01"
    )
    blob += b"".join(_f64(*point) for row in control_points for point in row)
    return blob + bytes(141)


def _a5_part(blob):
    frame = (
        surface.SURFACE_MARKER
        + struct.pack("<I", len(blob))
        + b"\x0f"
        + blob
    )
    block = fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + frame


def _e5_lane(degree, knots, multiplicities):
    return (
        b"".join(struct.pack("<I", value) for value in (degree, 0, 0, len(knots), 0))
        + _f64(*knots)
        + b"".join(struct.pack("<I", count) for count in multiplicities)
    )


def _e5_record(payload, *, cls=surface.E5_SURFACE_CLASS, ident=7):
    return (
        b"\xe5\x0d\x03"
        + struct.pack("<H", cls)
        + struct.pack("<I", len(payload))
        + struct.pack("<I", ident)
        + payload
    )


def _e5_part(surface_payload):
    """A chained E5 run (a lone record is not admitted by the walk)."""

    filler = _e5_record(b"\x00" * 8, cls=0x000E, ident=1)
    filler_tail = _e5_record(b"\x00" * 8, cls=0x000D, ident=3)
    block = fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    return (
        block
        + b"\x00" * 64
        + filler
        + _e5_record(surface_payload, ident=2)
        + filler_tail
    )


def _rational_payload(control_points):
    weights = [
        [1.0 + 0.05 * (i + j) for j in range(4)] for i in range(4)
    ]
    net = [control_points[i][j] for j in range(4) for i in range(4)]
    weight_net = [weights[i][j] for j in range(4) for i in range(4)]
    return (
        b"\x80"
        + _e5_lane(3, (0.0, 1.0), (4, 4))
        + _e5_lane(3, (0.0, 1.0), (4, 4))
        + b"\x01\x00"
        + b"".join(_f64(*point) for point in net)
        + b"".join(_f64(weight) for weight in weight_net)
        + bytes(148)
    )


def _sampled_grid(decoded, steps=7):
    u0, u1 = decoded.u_domain
    v0, v1 = decoded.v_domain
    poles, knots_u, knots_v = (
        decoded.control_points,
        decoded.u_knot_vector,
        decoded.v_knot_vector,
    )
    points = []
    for i in range(steps):
        u = u0 + (u1 - u0) * i / (steps - 1)
        for j in range(steps):
            v = v0 + (v1 - v0) * j / (steps - 1)
            points.append(
                surface.evaluate(
                    poles,
                    knots_u,
                    knots_v,
                    u,
                    v,
                    decoded.u_degree,
                    decoded.v_degree,
                    decoded.weights,
                )
            )
    triangles = []
    for i in range(steps - 1):
        for j in range(steps - 1):
            a = i * steps + j
            b = a + 1
            c = a + steps + 1
            d = a + steps
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return points, triangles


def _decoded_compact():
    payload = _compact_payload(_bicubic_control_points())
    decoded = surface.decode_exact_surfaces(_a5_part(payload))
    assert len(decoded) == 1
    return decoded


# ---------------------------------------------------------------- cone


@pytest.mark.parametrize(
    "hole,same_sense",
    [(False, True), (True, False)],
    ids=["boss", "hole"],
)
def test_cone_shifted_axis_and_winding(hole, same_sense):
    vertices, triangles, semi_angle, r0 = _cone_mesh()
    if hole:
        triangles = [(a, c, b) for a, b, c in triangles]
    fitted = _assert_contract(
        fit_cone_group(vertices, _group(triangles)), "CONICAL_SURFACE"
    )
    assert fitted.provenance == "fitted"
    assert fitted.same_sense is same_sense
    assert fitted.max_mm <= 1e-9
    assert fitted.rms_mm <= 1e-9
    assert fitted.params["axis"] == pytest.approx((1.0, 0.0, 0.0), abs=1e-12)
    assert fitted.params["semi_angle"] == pytest.approx(semi_angle, abs=1e-9)
    assert fitted.params["radius"] >= 0.0

    origin = fitted.params["origin"]
    axis = fitted.params["axis"]
    angle = fitted.params["semi_angle"]
    radius = fitted.params["radius"]
    for point in vertices:
        delta = _sub(point, origin)
        height = _dot(delta, axis)
        radial = _norm(_sub(delta, tuple(height * component for component in axis)))
        # The axis points toward increasing radius: positive tangent slope.
        assert radius + height * math.tan(angle) == pytest.approx(
            radial, abs=1e-9
        )
        assert (radial - radius) * math.cos(angle) - height * math.sin(
            angle
        ) == pytest.approx(0.0, abs=1e-9)


def test_cone_rejects_a_cylinder():
    vertices, triangles = _cylinder_mesh()
    group = _group(triangles)
    assert fit_cylinder_group(vertices, group) is not None
    assert fit_cone_group(vertices, group) is None


# ---------------------------------------------------------------- sphere


@pytest.mark.parametrize(
    "hole,same_sense",
    [(False, True), (True, False)],
    ids=["boss", "hole"],
)
def test_sphere_shifted_center_and_winding(hole, same_sense):
    vertices, triangles = _sphere_mesh()
    if hole:
        triangles = [(a, c, b) for a, b, c in triangles]
    fitted = _assert_contract(
        fit_sphere_group(vertices, _group(triangles)), "SPHERICAL_SURFACE"
    )
    assert fitted.provenance == "fitted"
    assert fitted.same_sense is same_sense
    assert fitted.max_mm <= 1e-9
    assert fitted.params["radius"] == pytest.approx(25.0, abs=1e-9)
    assert _norm(_sub(fitted.params["center"], SHIFT)) <= 1e-9


def test_sphere_rejects_a_torus():
    vertices, triangles = _torus_mesh()
    assert fit_torus_group(vertices, _group(triangles)) is not None
    assert fit_sphere_group(vertices, _group(triangles)) is None


# ---------------------------------------------------------------- torus


def test_torus_shifted_full_ring():
    vertices, triangles = _torus_mesh()
    fitted = _assert_contract(
        fit_torus_group(vertices, _group(triangles)), "TOROIDAL_SURFACE"
    )
    assert fitted.provenance == "fitted"
    assert fitted.same_sense is True
    assert fitted.max_mm <= 1e-9
    assert fitted.params["major_radius"] == pytest.approx(40.0, abs=1e-9)
    assert fitted.params["minor_radius"] == pytest.approx(8.0, abs=1e-9)
    assert abs(_dot(fitted.params["axis"], (0.0, 0.0, 1.0))) == pytest.approx(
        1.0, abs=1e-12
    )
    assert _norm(_sub(fitted.params["origin"], SHIFT)) <= 1e-9


@pytest.mark.parametrize("neighbor_axes", [(), ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0))])
def test_torus_sixty_degree_fillet(neighbor_axes):
    vertices, triangles = _torus_mesh(
        major=20.0,
        minor=5.0,
        phi=(0.25, 0.25 + math.pi / 3.0),
        theta=(-0.9, 0.9),
        phi_steps=10,
        theta_steps=8,
    )
    fitted = _assert_contract(
        fit_torus_group(
            vertices, _group(triangles), neighbor_axes=neighbor_axes
        ),
        "TOROIDAL_SURFACE",
    )
    assert fitted.max_mm <= 1e-9
    assert fitted.params["major_radius"] == pytest.approx(20.0, abs=1e-6)
    assert fitted.params["minor_radius"] == pytest.approx(5.0, abs=1e-6)
    assert abs(_dot(fitted.params["axis"], (0.0, 0.0, 1.0))) == pytest.approx(
        1.0, abs=1e-9
    )


def test_torus_rejects_a_cylinder():
    vertices, triangles = _cylinder_mesh()
    assert fit_torus_group(vertices, _group(triangles)) is None


# ---------------------------------------------------------------- B-spline


def test_decode_exact_surfaces_compact_bicubic():
    control_points = _bicubic_control_points()
    decoded = _decoded_compact()[0]
    assert decoded.source_family == "a5-03-34"
    assert decoded.u_degree == decoded.v_degree == 3
    assert decoded.u_knots == (0.0, 1.0)
    assert decoded.v_knots == (0.0, 1.0)
    assert decoded.u_multiplicities == (4, 4)
    assert decoded.v_multiplicities == (4, 4)
    assert decoded.weights is None
    assert len(decoded.control_points) == 4
    assert all(len(row) == 4 for row in decoded.control_points)
    assert decoded.control_points[0][1] == pytest.approx(control_points[0][1])
    assert decoded.bbox == pytest.approx(
        (SHIFT[0], SHIFT[0] + 30.0, SHIFT[1], SHIFT[1] + 24.0, SHIFT[2], SHIFT[2] + 5.4)
    )
    assert sum(decoded.u_multiplicities) == len(decoded.control_points) + 4
    assert sum(decoded.v_multiplicities) == len(decoded.control_points[0]) + 4


def test_match_decoded_bicubic_same_sense_both_windings():
    decoded = _decoded_compact()
    vertices, triangles = _sampled_grid(decoded[0])
    forward = _assert_contract(
        match_decoded_bspline_group(vertices, _group(triangles), decoded),
        "B_SPLINE_SURFACE_WITH_KNOTS",
    )
    assert forward.provenance == "decoded"
    assert forward.same_sense is False
    assert forward.max_mm <= 1e-9
    assert tuple(
        point for row in forward.params["control_points"] for point in row
    ) == tuple(point for row in decoded[0].control_points for point in row)
    assert "weights" not in forward.params

    reversed_triangles = [(a, c, b) for a, b, c in triangles]
    reversed_fit = _assert_contract(
        match_decoded_bspline_group(
            vertices, _group(reversed_triangles), decoded
        ),
        "B_SPLINE_SURFACE_WITH_KNOTS",
    )
    assert reversed_fit.same_sense is True
    assert reversed_fit.provenance == "decoded"


def test_decode_exact_surfaces_rational_e5_and_match():
    control_points = _bicubic_control_points()
    decoded = surface.decode_exact_surfaces(_e5_part(_rational_payload(control_points)))
    assert len(decoded) == 1
    surface_record = decoded[0]
    assert surface_record.source_family == "e5-0xe7"
    assert surface_record.weights is not None
    assert surface_record.weights[0][1] == pytest.approx(1.05)
    assert surface_record.weights[3][3] == pytest.approx(1.30)

    vertices, triangles = _sampled_grid(surface_record)
    fitted = _assert_contract(
        match_decoded_bspline_group(vertices, _group(triangles), decoded),
        "B_SPLINE_SURFACE_WITH_KNOTS",
    )
    assert fitted.provenance == "decoded"
    assert fitted.max_mm <= 1e-9
    assert tuple(
        weight for row in fitted.params["weights"] for weight in row
    ) == tuple(weight for row in surface_record.weights for weight in row)


def test_decode_exact_surfaces_fails_closed():
    # Zero rational weights are not a surface weight matrix.
    payload = bytearray(_rational_payload(_bicubic_control_points()))
    weights_at = len(payload) - 148 - 16 * 8
    payload[weights_at : weights_at + 16 * 8] = b"\x00" * (16 * 8)
    assert surface.decode_exact_surfaces(_e5_part(bytes(payload))) == ()

    # A non-monotone knot lane never reaches the pole net.
    bad_lane = _e5_lane(3, (1.0, 0.0), (4, 4))
    bad_payload = (
        b"\x80"
        + bad_lane
        + _e5_lane(3, (0.0, 1.0), (4, 4))
        + b"\x00\x00"
        + bytes(16 * 24 + 148)
    )
    assert surface.decode_exact_surfaces(_e5_part(bad_payload)) == ()

    # A truncated net is refused by the head's own closure arithmetic.
    payload = _compact_payload(_bicubic_control_points())
    assert surface.decode_exact_surfaces(_a5_part(payload[:-200])) == ()


def test_bspline_rejects_random_surface_and_outside_bbox():
    decoded = _decoded_compact()
    vertices, triangles = _sampled_grid(decoded[0])
    group = _group(triangles)
    random_points = []
    for i in range(7):
        for j in range(7):
            x = SHIFT[0] + 5.0 * j
            y = SHIFT[1] + 4.0 * i
            z = SHIFT[2] + 1.2 + 0.8 * math.sin(
                0.6 * (x - SHIFT[0]) + 0.4 * (y - SHIFT[1])
            )
            random_points.append((x, y, z))
    assert match_decoded_bspline_group(random_points, group, decoded) is None
    outside = [(point[0] + 1000.0, point[1], point[2]) for point in vertices]
    assert match_decoded_bspline_group(outside, group, decoded) is None


def test_fit_all_faces_uses_the_decoded_bspline_last():
    decoded = _decoded_compact()
    vertices, triangles = _sampled_grid(decoded[0])
    refined, surfaces = fit_all_faces(
        vertices, (_group(triangles),), decoded_surfaces=decoded
    )
    assert len(refined) == 1
    fitted = surfaces[(refined[0].face_id, refined[0].component_id)]
    assert fitted is not None
    assert fitted.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert fitted.provenance == "decoded"


# ---------------------------------------------------------------- mixed solid


def test_fit_all_faces_mixed_solid_keeps_the_occam_ladder():
    plane_vertices, plane_triangles = _plane_mesh()
    cylinder_vertices, cylinder_triangles = _cylinder_mesh()
    cone_vertices, cone_triangles, _angle, _r0 = _cone_mesh()
    sphere_vertices, sphere_triangles = _sphere_mesh()
    torus_vertices, torus_triangles = _torus_mesh()

    vertices = []
    groups = []
    expected = []
    for triangles, entity in (
        (plane_triangles, "PLANE"),
        (cylinder_triangles, "CYLINDRICAL_SURFACE"),
        (cone_triangles, "CONICAL_SURFACE"),
        (sphere_triangles, "SPHERICAL_SURFACE"),
        (torus_triangles, "TOROIDAL_SURFACE"),
    ):
        base = len(vertices)
        if entity == "PLANE":
            vertices.extend(plane_vertices)
        elif entity == "CYLINDRICAL_SURFACE":
            vertices.extend(cylinder_vertices)
        elif entity == "CONICAL_SURFACE":
            vertices.extend(cone_vertices)
        elif entity == "SPHERICAL_SURFACE":
            vertices.extend(sphere_vertices)
        else:
            vertices.extend(torus_vertices)
        groups.append(
            FaceGroup(
                face_id=len(groups),
                component_id=0,
                triangles=tuple(
                    (a + base, b + base, c + base) for a, b, c in triangles
                ),
                provenance="record",
            )
        )
        expected.append(entity)

    refined, surfaces = fit_all_faces(vertices, groups)
    assert len(refined) == len(expected)
    for group, entity in zip(refined, expected):
        fitted = surfaces[(group.face_id, group.component_id)]
        _assert_contract(fitted, entity)
        assert fitted.max_mm <= TOL
        assert fitted.same_sense is True


# ---------------------------------------------------------------- contract


def test_validate_surface_params_rejects_malformed_quadrics():
    with pytest.raises(ValueError):
        validate_surface_params(
            "CONICAL_SURFACE",
            {
                "origin": SHIFT,
                "axis": (1.0, 0.0, 0.0),
                "radius": -1.0,
                "semi_angle": 0.3,
            },
        )
    with pytest.raises(ValueError):
        validate_surface_params(
            "SPHERICAL_SURFACE", {"center": SHIFT, "radius": 0.0}
        )
    with pytest.raises(ValueError):
        validate_surface_params(
            "TOROIDAL_SURFACE",
            {
                "origin": SHIFT,
                "axis": (0.0, 0.0, 1.0),
                "major_radius": 0.0,
                "minor_radius": 1.0,
            },
        )
    decoded = _decoded_compact()[0]
    bad = dict(
        u_degree=decoded.u_degree,
        v_degree=decoded.v_degree,
        control_points=decoded.control_points,
        u_knots=decoded.u_knots,
        v_knots=decoded.v_knots,
        u_multiplicities=(4, 3),
        v_multiplicities=(4, 4),
    )
    with pytest.raises(ValueError):
        validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", bad)


# ------------------------------------------------- fit_all_faces topology


def _mixed_plane_record():
    """Two perpendicular planar arms in one record (cp-04 fixture)."""

    vertices = [
        (0.0, 0.0, 0.0),
        (5.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (0.0, 10.0, 0.0),
        (5.0, 10.0, 0.0),
        (10.0, 10.0, 0.0),
        (10.0, 0.0, 5.0),
        (10.0, 10.0, 5.0),
        (10.0, 0.0, 10.0),
        (10.0, 10.0, 10.0),
    ]
    triangles = [
        (0, 1, 4),
        (0, 4, 3),
        (1, 2, 5),
        (1, 5, 4),
        (2, 6, 9),
        (2, 9, 5),
        (6, 8, 9),
        (6, 9, 7),
    ]
    return vertices, triangles


def test_fit_all_faces_record_subsplit_on_unfittable_group():
    vertices, triangles = _mixed_plane_record()
    refined, surfaces = fit_all_faces(vertices, (_group(triangles),))
    assert len(refined) == 2
    assert {group.provenance for group in refined} == {"record-subsplit"}
    for group in refined:
        fitted = surfaces[(group.face_id, group.component_id)]
        _assert_contract(fitted, "PLANE")
        assert fitted.max_mm <= 1e-10


def test_fit_all_faces_merges_coplanar_groups():
    vertices = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (20.0, 0.0, 0.0),
        (0.0, 10.0, 0.0),
        (10.0, 10.0, 0.0),
        (20.0, 10.0, 0.0),
    ]
    left = FaceGroup(
        face_id=3,
        component_id=0,
        triangles=((0, 1, 4), (0, 4, 3)),
        provenance="record",
    )
    right = FaceGroup(
        face_id=3,
        component_id=1,
        triangles=((1, 2, 5), (1, 5, 4)),
        provenance="record",
    )
    merged, surfaces = fit_all_faces(vertices, (left, right))
    assert len(merged) == 1
    assert merged[0].provenance == "record-merged"
    fitted = surfaces[(merged[0].face_id, merged[0].component_id)]
    _assert_contract(fitted, "PLANE")
    assert fitted.max_mm <= 1e-10


def test_fit_all_faces_merges_cosurface_torus_halves():
    vertices, triangles = _torus_mesh()
    half = len(triangles) // 2
    left = FaceGroup(
        face_id=4,
        component_id=0,
        triangles=tuple(triangles[:half]),
        provenance="record",
    )
    right = FaceGroup(
        face_id=4,
        component_id=1,
        triangles=tuple(triangles[half:]),
        provenance="record",
    )
    merged, surfaces = fit_all_faces(vertices, (left, right))
    assert len(merged) == 1
    assert merged[0].provenance == "record-merged"
    fitted = _assert_contract(
        surfaces[(merged[0].face_id, merged[0].component_id)], "TOROIDAL_SURFACE"
    )
    assert fitted.params["major_radius"] == pytest.approx(40.0, abs=1e-6)
    assert fitted.params["minor_radius"] == pytest.approx(8.0, abs=1e-6)
