"""Unit tests for the exact plane/cylinder fitter (cp-04).

Synthetic tessellations only.  The fixture set pins the two primitives
(plane / cylinder), the decoded-normal and decoded-circle promotions, the
narrow 30 degree fillet rescue, the anti-false-positive negatives, and the
``refine_face_groups`` sub-split / co-surface merge paths.  Shifted
fixtures sit at ``X = -4682 mm`` (TR-1700 scale) so every fit also proves
the centered-``float64`` design.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.curves import CircleArc
from catpart.brep.surface_fit import (
    FaceGroup,
    fit_cylinder_group,
    fit_plane_group,
    refine_face_groups,
)

TOL = 1e-3

# ---------------------------------------------------------------- helpers


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _norm(a):
    return math.sqrt(_dot(a, a))


def _quad_triangles(quad):
    return ((quad[0], quad[1], quad[2]), (quad[0], quad[2], quad[3]))


def _face_group(face_id, component_id, triangles, *, provenance="record", normal=None):
    return FaceGroup(
        face_id=face_id,
        component_id=component_id,
        triangles=tuple(triangles),
        provenance=provenance,
        stored_normal=normal,
    )


def _cube(size=10.0, offset=(0.0, 0.0, 0.0)):
    corners = [
        (0.0, 0.0, 0.0),
        (size, 0.0, 0.0),
        (size, size, 0.0),
        (0.0, size, 0.0),
        (0.0, 0.0, size),
        (size, 0.0, size),
        (size, size, size),
        (0.0, size, size),
    ]
    vertices = [tuple(c + o for c, o in zip(corner, offset)) for corner in corners]
    faces = [
        ((0, 3, 2, 1), (0.0, 0.0, -1.0)),
        ((4, 5, 6, 7), (0.0, 0.0, 1.0)),
        ((0, 1, 5, 4), (0.0, -1.0, 0.0)),
        ((1, 2, 6, 5), (1.0, 0.0, 0.0)),
        ((2, 3, 7, 6), (0.0, 1.0, 0.0)),
        ((3, 0, 4, 7), (-1.0, 0.0, 0.0)),
    ]
    return vertices, faces


def _cylinder_mesh(
    *,
    radius=8.0,
    height=20.0,
    center=(-4682.0, 1234.0, -980.25),
    segments=36,
    hole=False,
):
    """Open cylinder wall along +X with outward (boss) winding."""

    vertices = []
    for axial in (0.0, height):
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append(
                (
                    center[0] + axial,
                    center[1] + radius * math.cos(angle),
                    center[2] + radius * math.sin(angle),
                )
            )
    triangles = []
    for index in range(segments):
        following = (index + 1) % segments
        a = index
        b = segments + index
        c = segments + following
        d = following
        triangles.append((a, d, c))
        triangles.append((a, c, b))
    if hole:
        triangles = [(triangle[0], triangle[2], triangle[1]) for triangle in triangles]
    return vertices, triangles


def _fillet_mesh(
    *,
    radius=5.0,
    center=(-4682.0, 1234.0, -980.25),
    angles_deg=(0.0, 15.0, 30.0),
    axial=(0.0, 10.0),
):
    """A 30 degree, two-strip cylindrical fillet about +X."""

    vertices = []
    for axial_position in axial:
        for degrees in angles_deg:
            angle = math.radians(degrees)
            vertices.append(
                (
                    center[0] + axial_position,
                    center[1] + radius * math.cos(angle),
                    center[2] + radius * math.sin(angle),
                )
            )
    triangles = []
    stride = len(angles_deg)
    for strip in range(stride - 1):
        a = strip
        d = strip + 1
        b = stride + strip
        c = stride + strip + 1
        triangles.append((a, d, c))
        triangles.append((a, c, b))
    return vertices, triangles


def _grid_vertices(xs, ys, z_function):
    vertices = []
    for y in ys:
        for x in xs:
            vertices.append((x, y, z_function(x, y)))
    return vertices


def _grid_triangles(nx, ny):
    triangles = []
    for iy in range(ny):
        for ix in range(nx):
            a = iy * (nx + 1) + ix
            b = a + 1
            c = a + nx + 2
            d = a + nx + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return triangles


# ---------------------------------------------------------------- planes


@pytest.mark.parametrize(
    "offset",
    [(0.0, 0.0, 0.0), (-4682.5, 1234.0, -980.25)],
    ids=["origin", "shifted"],
)
def test_plane_cube_faces_decoded_and_fitted(offset):
    vertices, faces = _cube(offset=offset)
    for face_index, (quad, normal) in enumerate(faces):
        decoded = fit_plane_group(
            vertices,
            _face_group(face_index, 0, _quad_triangles(quad), normal=normal),
        )
        assert decoded is not None
        assert decoded.entity == "PLANE"
        assert decoded.provenance == "decoded"
        assert decoded.same_sense is True
        assert decoded.max_mm <= 1e-10
        assert decoded.rms_mm <= 1e-10
        fitted_normal = decoded.params["normal"]
        assert _dot(fitted_normal, normal) >= 1.0 - 1e-12

        expected_origin = tuple(
            sum(vertices[index][axis] for index in quad) / 4.0 for axis in range(3)
        )
        fitted_origin = decoded.params["origin"]
        assert _norm(_sub(fitted_origin, expected_origin)) <= 1e-10
        assert abs(_dot(_sub(fitted_origin, vertices[quad[0]]), fitted_normal)) <= 1e-10

        fitted = fit_plane_group(
            vertices, _face_group(face_index, 0, _quad_triangles(quad))
        )
        assert fitted is not None
        assert fitted.provenance == "fitted"
        assert fitted.max_mm <= 1e-10


def test_plane_stored_normal_mismatch_falls_back_to_fitted():
    vertices, faces = _cube()
    quad, normal = faces[3]
    group = _face_group(0, 0, _quad_triangles(quad), normal=normal)
    assert fit_plane_group(vertices, group).provenance == "decoded"

    wrong = _face_group(0, 0, _quad_triangles(quad), normal=(0.0, 0.0, 1.0))
    fitted = fit_plane_group(vertices, wrong)
    assert fitted is not None
    assert fitted.provenance == "fitted"
    assert _dot(fitted.params["normal"], normal) >= 1.0 - 1e-12


def test_plane_malformed_stored_normal_is_ignored():
    vertices, faces = _cube()
    quad, _normal = faces[0]
    group = _face_group(0, 0, _quad_triangles(quad), normal=(0.0, 0.0, 0.0))
    fitted = fit_plane_group(vertices, group)
    assert fitted is not None
    assert fitted.provenance == "fitted"


def test_plane_rejects_noise_above_tolerance():
    xs = [-2.0, -1.0, 0.0, 1.0, 2.0]
    vertices = _grid_vertices(
        xs, xs, lambda x, y: 0.01 if (int(x) + int(y)) % 2 == 0 else -0.01
    )
    group = _face_group(0, 0, _grid_triangles(4, 4))
    assert fit_plane_group(vertices, group) is None


# ---------------------------------------------------------------- cylinders


def test_cylinder_boss_and_hole_same_sense():
    vertices, triangles = _cylinder_mesh()
    boss = fit_cylinder_group(
        vertices, _face_group(0, 0, triangles, provenance="record")
    )
    assert boss is not None
    assert boss.entity == "CYLINDRICAL_SURFACE"
    assert boss.provenance == "fitted"
    assert boss.same_sense is True
    assert boss.max_mm <= 1e-9
    assert boss.params["radius"] == pytest.approx(8.0, abs=1e-9)
    axis = boss.params["axis"]
    assert abs(_dot(axis, (1.0, 0.0, 0.0))) >= 1.0 - 1e-12

    hole_vertices, hole_triangles = _cylinder_mesh(hole=True)
    hole = fit_cylinder_group(
        hole_vertices, _face_group(0, 0, hole_triangles, provenance="record")
    )
    assert hole is not None
    assert hole.same_sense is False
    assert hole.params["radius"] == pytest.approx(8.0, abs=1e-9)


def test_cylinder_shifted_float64_precision():
    center = (-4682.0, 1234.0, -980.25)
    vertices, triangles = _cylinder_mesh(center=center)
    surface = fit_cylinder_group(vertices, _face_group(0, 1, triangles))
    assert surface is not None
    assert surface.max_mm <= 1e-10
    assert surface.params["radius"] == pytest.approx(8.0, abs=1e-10)
    axis = surface.params["axis"]
    assert abs(_dot(axis, (1.0, 0.0, 0.0))) >= 1.0 - 1e-12
    origin = surface.params["origin"]
    assert _norm(_sub(origin, (center[0] + 10.0, center[1], center[2]))) <= 1e-9


def test_cylinder_circle_confirmation_promotes_decoded():
    center = (-4682.0, 1234.0, -980.25)
    vertices, triangles = _cylinder_mesh(center=center)
    group = _face_group(0, 0, triangles)
    assert fit_cylinder_group(vertices, group).provenance == "fitted"

    circle = CircleArc(center=(center[0] + 10.0, center[1], center[2]), radius=8.0)
    decoded = fit_cylinder_group(vertices, group, circles=(circle,))
    assert decoded is not None
    assert decoded.curve_confirmed is True
    assert decoded.provenance == "decoded"

    described = {
        "center": (center[0] + 10.0, center[1], center[2]),
        "normal": (1.0, 0.0, 0.0),
        "radius": 8.0,
    }
    decoded_dict = fit_cylinder_group(vertices, group, circles=(described,))
    assert decoded_dict is not None
    assert decoded_dict.curve_confirmed is True
    assert decoded_dict.provenance == "decoded"


def test_cylinder_circle_mismatch_keeps_fitted():
    center = (-4682.0, 1234.0, -980.25)
    vertices, triangles = _cylinder_mesh(center=center)
    group = _face_group(0, 0, triangles)
    wrong_radius = CircleArc(
        center=(center[0] + 10.0, center[1], center[2]), radius=8.5
    )
    surface = fit_cylinder_group(vertices, group, circles=(wrong_radius,))
    assert surface is not None
    assert surface.curve_confirmed is False
    assert surface.provenance == "fitted"

    wrong_axis = {
        "center": (center[0] + 10.0, center[1], center[2]),
        "axis": (0.0, 0.0, 1.0),
        "radius": 8.0,
    }
    surface = fit_cylinder_group(vertices, group, circles=(wrong_axis,))
    assert surface is not None
    assert surface.curve_confirmed is False
    assert surface.provenance == "fitted"


def test_cylinder_does_not_claim_a_plane():
    xs = [-2.0, -1.0, 0.0, 1.0, 2.0]
    vertices = _grid_vertices(
        xs, xs, lambda x, y: 1e-5 if (int(x) + int(y)) % 2 == 0 else -1e-5
    )
    group = _face_group(0, 0, _grid_triangles(4, 4))
    plane = fit_plane_group(vertices, group)
    assert plane is not None
    assert plane.entity == "PLANE"
    assert fit_cylinder_group(vertices, group) is None


def test_cylinder_thirty_degree_fillet_with_neighbor_axes():
    vertices, triangles = _fillet_mesh()
    group = _face_group(0, 0, triangles)
    assert fit_plane_group(vertices, group) is None

    surface = fit_cylinder_group(
        vertices,
        group,
        neighbor_axes=((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    )
    assert surface is not None
    assert surface.entity == "CYLINDRICAL_SURFACE"
    assert surface.provenance == "fitted"
    assert surface.max_mm <= 1e-9
    assert surface.params["radius"] == pytest.approx(5.0, abs=1e-6)
    assert abs(_dot(surface.params["axis"], (1.0, 0.0, 0.0))) >= 1.0 - 1e-9


def test_saddle_fits_neither_plane_nor_cylinder():
    xs = [-2.0, -1.0, 0.0, 1.0, 2.0]
    vertices = _grid_vertices(xs, xs, lambda x, y: x * y)
    group = _face_group(0, 0, _grid_triangles(4, 4))
    assert fit_plane_group(vertices, group) is None
    assert fit_cylinder_group(vertices, group) is None


# ---------------------------------------------------------------- refinement


def _mixed_plane_record():
    """Two perpendicular planar arms in one record, with collinear interior
    vertices so the union cannot masquerade as a cylinder patch."""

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


def test_refine_uses_neighbor_plane_axes_for_narrow_fillet():
    vertices, fillet_triangles = _fillet_mesh()
    base_x, base_y, base_z = vertices[0][0], vertices[0][1] - 5.0, vertices[0][2]
    vertices = list(vertices)
    vertices.extend(
        [
            (base_x, base_y + 5.0, base_z + 10.0),
            (base_x + 10.0, base_y + 5.0, base_z + 10.0),
            (base_x, base_y + 30.0, base_z),
            (base_x + 10.0, base_y + 30.0, base_z),
        ]
    )
    fillet = _face_group(0, 0, fillet_triangles)
    plane_y = _face_group(1, 0, _quad_triangles((0, 3, 7, 6)))
    plane_z = _face_group(2, 0, _quad_triangles((0, 3, 9, 8)))

    refined, surfaces = refine_face_groups(vertices, (fillet, plane_y, plane_z))
    assert len(refined) == 3
    by_key = {(group.face_id, group.component_id): group for group in refined}
    fillet_surface = surfaces[(by_key[(0, 0)].face_id, by_key[(0, 0)].component_id)]
    assert fillet_surface is not None
    assert fillet_surface.entity == "CYLINDRICAL_SURFACE"
    assert fillet_surface.params["radius"] == pytest.approx(5.0, abs=1e-6)
    assert abs(_dot(fillet_surface.params["axis"], (1.0, 0.0, 0.0))) >= 1.0 - 1e-9
    for face_id in (1, 2):
        plane_surface = surfaces[(face_id, 0)]
        assert plane_surface is not None
        assert plane_surface.entity == "PLANE"


def test_refine_subsplit_mixed_planes_record():
    vertices, triangles = _mixed_plane_record()
    group = _face_group(7, 3, triangles)
    assert fit_plane_group(vertices, group) is None
    assert fit_cylinder_group(vertices, group) is None

    refined, surfaces = refine_face_groups(vertices, (group,))
    assert len(refined) == 2
    assert len(surfaces) == 2
    assert {split.provenance for split in refined} == {"record-subsplit"}
    assert {split.face_id for split in refined} == {7}
    assert len({split.component_id for split in refined}) == 2
    assert sum(len(split.triangles) for split in refined) == len(triangles)

    normals = []
    for split in refined:
        surface = surfaces[(split.face_id, split.component_id)]
        assert surface is not None
        assert surface.entity == "PLANE"
        assert surface.max_mm <= 1e-10
        normals.append(surface.params["normal"])
    assert abs(_dot(normals[0], normals[1])) <= 1e-6


def _coplanar_quads():
    vertices = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (20.0, 0.0, 0.0),
        (0.0, 10.0, 0.0),
        (10.0, 10.0, 0.0),
        (20.0, 10.0, 0.0),
    ]
    left = _face_group(3, 0, ((0, 1, 4), (0, 4, 3)))
    right = _face_group(3, 1, ((1, 2, 5), (1, 5, 4)))
    return vertices, left, right


def test_refine_merges_coplanar_groups():
    vertices, left, right = _coplanar_quads()
    merged, surfaces = refine_face_groups(vertices, (left, right))
    assert len(merged) == 1
    assert merged[0].provenance == "record-merged"
    assert len(merged[0].triangles) == 4
    surface = surfaces[(merged[0].face_id, merged[0].component_id)]
    assert surface is not None
    assert surface.entity == "PLANE"
    assert surface.max_mm <= 1e-10

    separate, separate_surfaces = refine_face_groups(
        vertices, (left, right), merge_cosurface=False
    )
    assert len(separate) == 2
    assert {group.provenance for group in separate} == {"record"}
    assert len(separate_surfaces) == 2
    assert all(
        surface is not None and surface.entity == "PLANE"
        for surface in separate_surfaces.values()
    )


def test_refine_merges_cocylindrical_groups():
    vertices, triangles = _cylinder_mesh(segments=24)
    half = len(triangles) // 2
    left = _face_group(1, 0, triangles[:half])
    right = _face_group(1, 1, triangles[half:])

    merged, surfaces = refine_face_groups(vertices, (left, right))
    assert len(merged) == 1
    assert merged[0].provenance == "record-merged"
    assert len(merged[0].triangles) == len(triangles)
    surface = surfaces[(merged[0].face_id, merged[0].component_id)]
    assert surface is not None
    assert surface.entity == "CYLINDRICAL_SURFACE"
    assert surface.same_sense is True
    assert surface.max_mm <= 1e-9
    assert surface.params["radius"] == pytest.approx(8.0, abs=1e-9)

    separate, separate_surfaces = refine_face_groups(
        vertices, (left, right), merge_cosurface=False
    )
    assert len(separate) == 2
    assert len(separate_surfaces) == 2
    for group in separate:
        surface = separate_surfaces[(group.face_id, group.component_id)]
        assert surface is not None
        assert surface.entity == "CYLINDRICAL_SURFACE"
        assert surface.same_sense is True


def test_refine_keeps_unfittable_group_with_none_surface():
    # Fine saddle: smooth internal edges (below the 15 degree split gate) so
    # the group survives whole even though neither primitive fits it.
    steps = 20
    xs = [-2.0 + 4.0 * index / steps for index in range(steps + 1)]
    vertices = _grid_vertices(xs, xs, lambda x, y: x * y)
    group = _face_group(9, 0, _grid_triangles(steps, steps))
    assert fit_plane_group(vertices, group) is None
    assert fit_cylinder_group(vertices, group) is None
    refined, surfaces = refine_face_groups(vertices, (group,))
    assert refined == (group,)
    assert surfaces == {(9, 0): None}
