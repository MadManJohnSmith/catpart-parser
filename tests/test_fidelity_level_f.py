"""The re-measurable Level-F fidelity oracle (debt #3) and the E5-exact
<-> mesh crossing F_x: synthetic positive AND negative checks.

Every discriminating edge carries its negative fixture (the
dispatch-recipes rule): snap matching that must reject a 0.1 mm
displacement, the validity gate that must reject the Dodge shape, the
closed-mesh volume that must refuse an open sheet, and an F_x crossing
that must catch a mesh covering only half its exact surface.
"""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent

_spec = importlib.util.spec_from_file_location(
    "fidelity_level_f", ROOT / "scripts" / "triage" / "fidelity_level_f.py"
)
fidelity = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("fidelity_level_f", fidelity)
_spec.loader.exec_module(fidelity)

_spec_gen = importlib.util.spec_from_file_location(
    "fixtures_gen_for_fidelity", ROOT / "tests" / "fixtures_gen.py"
)
fixtures_gen = importlib.util.module_from_spec(_spec_gen)
sys.modules.setdefault("fixtures_gen_for_fidelity", fixtures_gen)
_spec_gen.loader.exec_module(fixtures_gen)


# ---------------------------------------------------------------------------
# point-triangle distance
# ---------------------------------------------------------------------------


def test_point_triangle_distance_interior_vertex_edge():
    # Interior projection of (1, 1, 5) onto the z=0 triangle.
    d = fidelity.point_triangle_distance(1, 1, 5, 0, 0, 0, 10, 0, 0, 0, 10, 0)
    assert abs(d - 5.0) < 1e-12
    # Nearest feature is the vertex at the origin.
    d = fidelity.point_triangle_distance(-1, 0, 0, 0, 0, 0, 10, 0, 0, 0, 10, 0)
    assert abs(d - 1.0) < 1e-12
    # Nearest feature is the y=0 edge.
    d = fidelity.point_triangle_distance(5, -2, 0, 0, 0, 0, 10, 0, 0, 0, 10, 0)
    assert abs(d - 2.0) < 1e-12


def test_point_triangle_distance_degenerate_is_finite():
    # A fully collapsed triangle must not produce NaN (the vectorized
    # phase-4 original relied on numpy error suppression; the scalar
    # port guards the zero denominators).
    d = fidelity.point_triangle_distance(1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    assert math.isfinite(d)
    assert abs(d - math.sqrt(3)) < 1e-12


# ---------------------------------------------------------------------------
# TriangleGrid exactness (the Hausdorff primitive)
# ---------------------------------------------------------------------------


def test_triangle_grid_matches_brute_force():
    # Two disjoint triangles (one big, one far) and five queries,
    # including queries far outside both (ring expansion beyond ring 0).
    verts = [0, 0, 0, 10, 0, 0, 0, 10, 0, 50, 50, 5, 60, 50, 5, 50, 60, 5]
    tris = [0, 1, 2, 3, 4, 5]
    grid = fidelity.TriangleGrid(verts, tris, 4.0)
    for qx, qy, qz in [(2, 2, 3), (12, 4, 1), (5, 5, 0.5), (100, 100, 0), (-5, -5, 7)]:
        brute = math.inf
        for i in range(0, len(tris), 3):
            ja, jb, jc = tris[i] * 3, tris[i + 1] * 3, tris[i + 2] * 3
            brute = min(brute, fidelity.point_triangle_distance(
                qx, qy, qz,
                verts[ja], verts[ja + 1], verts[ja + 2],
                verts[jb], verts[jb + 1], verts[jb + 2],
                verts[jc], verts[jc + 1], verts[jc + 2],
            ))
        assert abs(grid.nearest(qx, qy, qz) - brute) < 1e-9


def test_triangle_grid_budget_is_named():
    # A cell so small that one triangle's AABB spans more cells than the
    # budget allows must raise the named error, never degrade silently.
    verts = [0, 0, 0, 1000, 0, 0, 0, 1000, 0]
    tris = [0, 1, 2]
    saved = fidelity.TRI_INDEX_BUDGET
    try:
        fidelity.TRI_INDEX_BUDGET = 4
        import pytest

        with pytest.raises(fidelity.TriangleIndexBudgetExceeded):
            fidelity.TriangleGrid(verts, tris, 1.0)
    finally:
        fidelity.TRI_INDEX_BUDGET = saved


def test_triangle_grid_without_triangles_returns_inf():
    # Review R8 objection A: an index with vertices but no triangles used
    # to loop forever in ``nearest`` (best stays inf, the ring cutoff is
    # never met). It must answer at once.
    grid = fidelity.TriangleGrid([0, 0, 0, 1, 0, 0, 0, 1, 0], [], 0.5)
    assert grid.nearest(5.0, 5.0, 5.0) == math.inf


def test_f_x_budget_breach_is_a_named_outcome(monkeypatch, tmp_path: Path):
    # Review R8 objection B: a TriangleIndexBudgetExceeded inside F_x must
    # become a named row, not a traceback that loses every measured row.
    class Mesh:
        vertex_count = 3
        vertices = [0, 0, 0, 1000, 0, 0, 0, 1000, 0]
        triangles = [0, 1, 2]

    class Harness:
        @staticmethod
        def _read_binary_le_ply(path):
            return Mesh()

    part = tmp_path / "p.CATPart"
    part.write_bytes(b"x")
    monkeypatch.setattr(fidelity, "exact_surface_samples",
                        lambda data, budget: (["patch"], {}, "ok"))
    monkeypatch.setattr(fidelity, "build_export", lambda src, dst: {"warnings": []})

    def boom(*args, **kwargs):
        raise fidelity.TriangleIndexBudgetExceeded("triangle-index-budget-exceeded: test")

    monkeypatch.setattr(fidelity, "f_x_from_patches", boom)
    row = fidelity.measure_f_x(Harness(), part)
    assert row["outcome"] == "triangle-index-budget-exceeded"
    assert "test" in row["error_detail"]


def test_f_x_vertices_without_triangles_is_empty_mesh(monkeypatch, tmp_path: Path):
    class Mesh:
        vertex_count = 3
        vertices = [0, 0, 0, 1, 0, 0, 0, 1, 0]
        triangles = []

    class Harness:
        @staticmethod
        def _read_binary_le_ply(path):
            return Mesh()

    part = tmp_path / "p.CATPart"
    part.write_bytes(b"x")
    monkeypatch.setattr(fidelity, "exact_surface_samples",
                        lambda data, budget: (["patch"], {}, "ok"))
    monkeypatch.setattr(fidelity, "build_export", lambda src, dst: {"warnings": []})
    row = fidelity.measure_f_x(Harness(), part)
    assert row["outcome"] == "empty-mesh"


# ---------------------------------------------------------------------------
# Snap identity matching (the phase-4 correction of W12's µm grid)
# ---------------------------------------------------------------------------


def test_snap_matching_positive_and_negative():
    ref_v = [0, 0, 0, 10, 0, 0, 0, 10, 0]
    ref_t = [0, 1, 2]
    ref_keys = fidelity._triangle_keys(ref_t)
    ref_grid = fidelity.VertexGridIdx(ref_v, fidelity.SNAP_MM)
    # 1e-4 mm shift: below SNAP_MM, the triangle must match.
    near = fidelity.snap_match_side([0.0001, 0, 0, 10, 0, 0, 0, 10, 0], ref_t, ref_keys, ref_grid)
    assert near["matched_frac"] == 1.0
    assert near["area_matched"] == near["area_total"]
    # 0.1 mm shift (50x SNAP_MM): the negative fixture, it must not.
    far = fidelity.snap_match_side([0.1, 0, 0, 10, 0, 0, 0, 10, 0], ref_t, ref_keys, ref_grid)
    assert far["matched_frac"] == 0.0
    assert far["vertices_snapped"] == 2
    # Conservation identity holds exactly by partition.
    assert near["area_matched"] + near["area_unmatched"] == near["area_total"]


def test_winding_independent_keys():
    keys = fidelity._triangle_keys([0, 2, 1])
    assert (0, 1, 2) in keys


# ---------------------------------------------------------------------------
# The audit §2.1 validity gate
# ---------------------------------------------------------------------------


def test_validity_gate_dodge_and_audi_shapes():
    # Dodge: 0 matched, bbox ratio 10.16 -> invalid-oracle, never a score.
    assert fidelity.pair_status(0.0, 10.16) == "invalid-oracle"
    # A high match fraction rescues a slightly-off bbox, and vice versa:
    # the gate fires only when BOTH conditions hold (audit §2.1).
    assert fidelity.pair_status(0.99, 10.16) == "valid"
    assert fidelity.pair_status(0.1, 1.0) == "valid"
    # Audi: full match, bbox agreement 1.4e-7 of the diagonal.
    assert fidelity.pair_status(1.0, 1.0 + 1.4e-7) == "valid"


# ---------------------------------------------------------------------------
# Inventory: components, boundary edges, closed flag, signed volume
# ---------------------------------------------------------------------------


def test_unit_cube_closed_volume_one():
    cube_v = []
    for x in (0, 1):
        for y in (0, 1):
            for z in (0, 1):
                cube_v.extend((x, y, z))
    cube_t = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1,
              2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    inv = fidelity.mesh_inventory(cube_v, cube_t)
    assert inv["closed"] is True
    assert inv["boundary_edges"] == 0
    assert inv["components"] == 1
    assert abs(inv["signed_volume"] - 1.0) < 1e-9


def test_two_cubes_two_components():
    def cube_at(dx, dy, dz):
        v = []
        for x in (0, 1):
            for y in (0, 1):
                for z in (0, 1):
                    v.extend((x + dx, y + dy, z + dz))
        return v

    cube_t = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1,
              2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    v1 = cube_at(0, 0, 0)
    v2 = cube_at(10, 0, 0)
    verts = v1 + v2
    tris = list(cube_t) + [i + 8 for i in cube_t]
    inv = fidelity.mesh_inventory(verts, tris)
    assert inv["components"] == 2


def test_open_triangle_not_closed_no_volume():
    inv = fidelity.mesh_inventory([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2])
    assert inv["closed"] is False
    assert inv["boundary_edges"] == 3
    assert inv["signed_volume"] is None


# ---------------------------------------------------------------------------
# F_x: exact-surface <-> mesh crossing on a synthetic degree-5 plane
# ---------------------------------------------------------------------------


def _plane_patch(z: float):
    """A degree-5 tensor surface whose poles reproduce the plane z=z0
    exactly (Bernstein identity: sum B_i,5(u) * i/5 == u)."""
    head = fidelity.surface_mod.SurfaceHead(
        start=0, end=0, n_u=2, n_v=2,
        knots_u=(0.0, 1.0), knots_v=(0.0, 1.0), mode_u=0, mode_v=0, grid=0,
    )
    poles = [[(i / 5.0, j / 5.0, z) for j in range(6)] for i in range(6)]
    patch = fidelity.surface_mod.tessellate(head, poles)
    assert patch is not None
    return patch


def test_f_x_coincident_plane_is_zero():
    patch = _plane_patch(0.0)
    # Perimeter vertex order (0,0) (1,0) (1,1) (0,1): the quad's two
    # triangles share the diagonal and cover the whole square.
    ours_v = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]
    ours_t = [0, 1, 2, 0, 2, 3]
    fx = fidelity.f_x_from_patches([patch], ours_v, ours_t)
    assert fx["exact_to_mesh"]["max_mm"] < 1e-9
    assert fx["exact_to_mesh"]["p95_mm"] < 1e-9


def test_f_x_offset_plane_measures_the_offset():
    patch = _plane_patch(0.0)
    ours_v = [0, 0, 0.5, 1, 0, 0.5, 1, 1, 0.5, 0, 1, 0.5]
    ours_t = [0, 1, 2, 0, 2, 3]
    fx = fidelity.f_x_from_patches([patch], ours_v, ours_t)
    # The exact surface sits 0.5 mm above the mesh: p95 AND max report it.
    assert abs(fx["exact_to_mesh"]["p95_mm"] - 0.5) < 1e-9
    assert abs(fx["exact_to_mesh"]["max_mm"] - 0.5) < 1e-9
    # The index cell is a performance knob only: a different cell must
    # give the SAME distance (the ring cutoff is exact for any cell).
    fx_coarse = fidelity.f_x_from_patches([patch], ours_v, ours_t, cell=0.2)
    assert fx_coarse["exact_to_mesh"]["p95_mm"] == fx["exact_to_mesh"]["p95_mm"]
    assert fx_coarse["exact_to_mesh"]["max_mm"] == fx["exact_to_mesh"]["max_mm"]


def test_f_x_catches_under_coverage():
    patch = _plane_patch(0.0)
    # The mesh covers only the lower quarter of the surface's extent
    # (perimeter order (0,0) (0.5,0) (0.5,0.5) (0,0.5)):
    # the negative fixture for the crossing (missing mesh = distance).
    ours_v = [0, 0, 0, 0.5, 0, 0, 0.5, 0.5, 0, 0, 0.5, 0]
    ours_t = [0, 1, 2, 0, 2, 3]
    fx = fidelity.f_x_from_patches([patch], ours_v, ours_t)
    assert fx["exact_to_mesh"]["p95_mm"] > 0.1


# ---------------------------------------------------------------------------
# Corpus path resolution
# ---------------------------------------------------------------------------


def test_corpus_path_resolution_both_layouts(tmp_path: Path):
    deep = tmp_path / "corpus" / "repo" / "a.CATPart"
    deep.parent.mkdir(parents=True)
    deep.write_bytes(b"x")
    assert fidelity._corpus_file_path(tmp_path, "corpus/repo/a.CATPart") == deep
    flat = tmp_path / "repo" / "b.CATPart"
    flat.parent.mkdir(parents=True)
    flat.write_bytes(b"x")
    assert fidelity._corpus_file_path(tmp_path, "corpus/repo/b.CATPart") == flat
    assert fidelity._corpus_file_path(tmp_path, "corpus/repo/missing.CATPart") is None


# ---------------------------------------------------------------------------
# Incremental JSONL streaming: rows hit disk as they are measured
# ---------------------------------------------------------------------------


def test_corpus_rows_are_flushed_incrementally(tmp_path: Path, monkeypatch):
    # The measured regression: a 31-minute corpus-wide run cut short left
    # ZERO rows because the JSONL was written only after the whole corpus.
    # Every row must land on disk (flushed) as soon as it is measured, so
    # a run that dies mid-corpus keeps the rows it already produced.
    corpus_root = tmp_path / "corpus_root"
    corpus_root.mkdir()
    for name in ("a.CATPart", "b.CATPart"):
        (corpus_root / name).write_bytes(b"x")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "kind,local_path,sha256,split\n"
        "part,corpus/a.CATPart,aa11,dev\n"
        "part,corpus/b.CATPart,bb22,dev\n",
        encoding="utf-8",
    )
    jsonl = tmp_path / "rows.jsonl"

    measured = []

    def fake_measure_f_x(harness, path, max_exact_samples):
        row = {"mode": "f_x", "part": f"part-{len(measured)}", "outcome": "measured"}
        measured.append(row)
        if len(measured) == 2:
            raise RuntimeError("cut mid-corpus")
        return row

    import pytest

    monkeypatch.setattr(fidelity, "measure_f_x", fake_measure_f_x)
    with pytest.raises(RuntimeError, match="cut mid-corpus"):
        fidelity.main([
            "--corpus-manifest", str(manifest),
            "--corpus-root", str(corpus_root),
            "--jsonl", str(jsonl),
        ])
    # The first row survived on disk even though the run died at the second.
    lines = jsonl.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["part"] == "part-0"


# ---------------------------------------------------------------------------
# CLI end-to-end over the synthetic fixtures (no corpus, no downloads)
# ---------------------------------------------------------------------------

_NAMED_OUTCOMES = {
    "measured",
    "invalid-oracle",
    "export-failure",
    "empty-mesh",
    "no-exact-surfaces",
    "exact-samples-capped",
    "missing-file",
}


def test_fixtures_mode_rows_are_named(tmp_path: Path, capsys):
    jsonl = tmp_path / "rows.jsonl"
    rc = fidelity.main(["--fixtures", "--jsonl", str(jsonl)])
    assert rc == 0
    lines = jsonl.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1 + len(fixtures_gen.VALID_VARIANTS)
    rows = [json.loads(line) for line in lines]
    for row in rows:
        assert row["outcome"] in _NAMED_OUTCOMES
        assert row["mode"] == "f_x"
    summary = json.loads(capsys.readouterr().out)
    assert summary["parts"] == len(rows)
    assert sum(summary["outcomes"].values()) == len(rows)


def test_selftest_passes(capsys):
    assert fidelity.main(["--selftest"]) == 0
    out = capsys.readouterr().out
    assert "selftest PASS" in out
    assert "selftest FAIL" not in out


def test_percentile_nearest_rank():
    vals = list(range(1, 101))
    assert fidelity.percentile_nearest_rank(vals, 0.95) == 95
    assert fidelity.percentile_nearest_rank(vals, 0.5) == 50
    assert fidelity.percentile_nearest_rank([], 0.5) is None
