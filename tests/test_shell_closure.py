"""Shell closure: cracks, T-junctions, winding, caps, sheets and refusals.

Every fixture is synthetic and CI-safe (no corpus, no OCCT).  The tests
pin the module's two promises: a step is applied only when it closes or
strictly improves the shell, and a fail-closed abort returns the input
bit-for-bit.
"""

from __future__ import annotations

import math

from catpart.brep.exact_solid import extract_closed_components
from catpart.brep.exact_types import FaceGroup
from catpart.brep.shell_closure import PlanarCap, ShellClosureResult, close_shells

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _cube(origin: Point = (0.0, 0.0, 0.0)) -> tuple[list[Point], list[Triangle]]:
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + 1.0, y0 + 1.0, z0 + 1.0
    vertices: list[Point] = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),  # bottom, -z
        (4, 5, 6), (4, 6, 7),  # top, +z
        (0, 1, 5), (0, 5, 4),  # front, -y
        (3, 7, 6), (3, 6, 2),  # back, +y
        (0, 4, 7), (0, 7, 3),  # left, -x
        (1, 2, 6), (1, 6, 5),  # right, +x
    ]
    return vertices, triangles


def _box_groups(triangles: list[Triangle]) -> tuple[FaceGroup, ...]:
    """One group per quad (six groups), matching the decoded side channel."""
    return tuple(
        _group(triangles[start : start + 2], face_id=index)
        for index, start in enumerate(range(0, 12, 2))
    )


def _closed_count(vertices: list[Point], groups: tuple[FaceGroup, ...]) -> int:
    return extract_closed_components(vertices, groups).closed_count


def _all_triangles(groups: tuple[FaceGroup, ...]) -> list[Triangle]:
    return [triangle for group in groups for triangle in group.triangles]


def test_closed_cube_is_noop() -> None:
    vertices, triangles = _cube()
    groups = (_group(triangles),)
    result = close_shells(vertices, groups)
    assert isinstance(result, ShellClosureResult)
    assert result.steps == ()
    assert result.refused is None
    assert result.boundary_edges_before == 0
    assert result.boundary_edges_after == 0
    assert result.closed_components_before == 1
    assert result.closed_components_after == 1
    assert result.face_groups == groups


def test_cracked_cube_welds_exact_duplicate_seam() -> None:
    vertices, triangles = _cube()
    # Replace the top face with a detached, bit-identical lid (new vertices).
    body = [triangle for triangle in triangles if triangle not in ((4, 5, 6), (4, 6, 7))]
    lid = [4, 5, 6, 7]
    base = list(vertices)
    base.extend(vertices[index] for index in lid)
    new_lid = list(range(len(vertices), len(vertices) + 4))
    body.extend(((new_lid[0], new_lid[1], new_lid[2]), (new_lid[0], new_lid[2], new_lid[3])))
    groups = (_group(body),)
    assert _closed_count(base, groups) == 0
    result = close_shells(base, groups)
    assert result.steps == ("weld",)
    assert result.welded_vertices == 4
    assert result.boundary_edges_after < result.boundary_edges_before
    assert _closed_count(list(result.vertices), result.face_groups) == 1
    assert len(result.vertices) == len(base)  # pool never reordered/removed


def test_flipped_triangle_is_reoriented() -> None:
    vertices, triangles = _cube()
    broken = list(triangles)
    broken[4] = (broken[4][0], broken[4][2], broken[4][1])  # flip one face
    groups = (_group(broken),)
    assert _closed_count(vertices, groups) == 0
    result = close_shells(vertices, groups)
    assert result.steps == ("orient",)
    assert result.orientation_flips >= 1
    assert _closed_count(list(result.vertices), result.face_groups) == 1


def test_inward_wound_cube_is_flipped_outward() -> None:
    vertices, triangles = _cube()
    inward = [(a, c, b) for a, b, c in triangles]  # every face reversed
    result = close_shells(vertices, (_group(inward),))
    assert result.steps == ("orient",)
    assert _closed_count(list(result.vertices), result.face_groups) == 1
    extraction = extract_closed_components(result.vertices, result.face_groups)
    assert extraction.solids[0].outer.signed_volume > 0.0


def test_t_junction_is_split_and_closes() -> None:
    # Unit cube whose front face is split at the middle of the shared edge
    # (0,1): the bottom face uses edge (0,1) unsplit, the front face uses
    # (0,8) and (8,1).  A T-junction: vertex 8 lies on edge (0,1).
    vertices, _triangles = _cube()
    vertices = list(vertices) + [(0.5, 0.0, 0.0)]
    t = 8
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),  # bottom (edge 0-1 unsplit)
        (4, 5, 6), (4, 6, 7),  # top
        (0, t, 5), (0, 5, 4),  # front left of t
        (t, 1, 5),  # front right of t
        (3, 7, 6), (3, 6, 2),  # back
        (0, 4, 7), (0, 7, 3),  # left
        (1, 2, 6), (1, 6, 5),  # right
    ]
    groups = (_group(triangles),)
    assert _closed_count(vertices, groups) == 0
    result = close_shells(vertices, groups)
    assert result.t_junction_splits >= 1
    assert "t-junction" in result.steps
    assert _closed_count(list(result.vertices), result.face_groups) == 1


def test_thin_sheet_stays_open_even_with_caps() -> None:
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (2.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    triangles: list[Triangle] = [(0, 1, 2), (0, 2, 3)]
    groups = (_group(triangles),)
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.closed_components_after == 0
    assert _closed_count(list(result.vertices), result.face_groups) == 0
    assert _all_triangles(result.face_groups) == triangles


def test_planar_cap_closes_missing_face() -> None:
    vertices, triangles = _cube()
    open_triangles = [
        triangle for triangle in triangles if triangle not in ((4, 5, 6), (4, 6, 7))
    ]
    groups = (_group(open_triangles),)
    assert _closed_count(vertices, groups) == 0
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert len(result.planar_caps) == 1
    cap = result.planar_caps[0]
    assert isinstance(cap, PlanarCap)
    assert cap.loop_vertex_count == 4
    assert cap.triangle_count == 2
    assert cap.volume_mm3 > 0.0
    assert "planar-cap" in result.steps
    assert _closed_count(list(result.vertices), result.face_groups) == 1
    assert len(result.vertices) == len(vertices)  # caps use loop vertices only


def test_planar_cap_is_off_by_default() -> None:
    vertices, triangles = _cube()
    open_triangles = [
        triangle for triangle in triangles if triangle not in ((4, 5, 6), (4, 6, 7))
    ]
    groups = (_group(open_triangles),)
    result = close_shells(vertices, groups)
    assert result.planar_caps == ()
    assert result.closed_components_after == 0
    assert _closed_count(list(result.vertices), result.face_groups) == 0


def test_non_manifold_fin_stays_open() -> None:
    vertices, triangles = _cube()
    base = list(vertices)
    fin_tip = (2.0, 2.0, 2.0)
    base.append(fin_tip)
    fin_index = len(base) - 1
    # A fin hanging off edge (1, 6) gives that edge three triangle uses.
    broken = list(triangles) + [(1, 6, fin_index)]
    groups = (_group(broken),)
    result = close_shells(base, groups)
    assert result.closed_components_after == 0
    # The fail-closed contract: a non-improving repair returns the input.
    assert _all_triangles(result.face_groups) == broken
    assert result.steps == ()


def test_non_finite_vertices_fail_closed() -> None:
    vertices, triangles = _cube()
    bad = list(vertices)
    bad[3] = (math.nan, 0.0, 0.0)
    groups = (_group(triangles),)
    result = close_shells(bad, groups)
    assert result.refused == "non-finite-vertex"
    assert result.steps == ()
    assert result.vertices == tuple(bad)
    assert result.face_groups == groups


def test_empty_mesh_is_reported_not_crashing() -> None:
    result = close_shells([], ())
    assert result.refused == "empty-vertex-pool"
    assert result.face_groups == ()


def test_closure_is_idempotent_on_repaired_cube() -> None:
    vertices, triangles = _cube()
    broken = list(triangles)
    broken[4] = (broken[4][0], broken[4][2], broken[4][1])
    first = close_shells(vertices, (_group(broken),))
    second = close_shells(first.vertices, first.face_groups)
    assert second.steps == ()
    assert second.face_groups == first.face_groups
