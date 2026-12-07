"""Revolution and B-spline exact solids (cp-08c).

The revolution fixture is a vase: a smooth meridian profile revolved
around +Z with planar caps.  Structural assertions run everywhere; the
pre-registered rules 1-3 are applied when the dedicated OCCT interpreter
exists.  Generic B-spline patches are covered by the follow-up
bspline-surface commit.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pytest

from catpart.brep.exact_solid import (
    FaceGroup,
    FaceSurface,
    render_exact_solid_step,
)
from catpart.brep.surface_fit import refine_face_groups

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"
_spec = importlib.util.spec_from_file_location("exact_step_validate", VALIDATOR_SCRIPT)
esv = importlib.util.module_from_spec(_spec)
sys.modules["exact_step_validate"] = esv
_spec.loader.exec_module(esv)


def _occ_available() -> bool:
    try:
        esv._resolve_occ_python(None)
    except RuntimeError:
        return False
    return True


OCC_AVAILABLE = _occ_available()
requires_occ = pytest.mark.skipif(
    not OCC_AVAILABLE,
    reason="independent OCCT interpreter not installed at ~/.local/share/catpart-occ",
)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _vase(rings: int = 33, segments: int = 40) -> tuple[list[Point], list[FaceGroup]]:
    height = 9.0
    profile: list[tuple[float, float]] = []
    for index in range(rings):
        parameter = index / (rings - 1)
        h = height * parameter
        radius = 10.0 + 1.0 * math.sin(2.0 * math.pi * parameter)
        profile.append((h, radius))
    vertices: list[Point] = []
    for h, radius in profile:
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append(
                (radius * math.cos(angle), radius * math.sin(angle), h)
            )
    bottom_center = len(vertices)
    vertices.append((0.0, 0.0, 0.0))
    top_center = len(vertices)
    vertices.append((0.0, 0.0, height))
    side: list[Triangle] = []
    for ring in range(rings - 1):
        for index in range(segments):
            following = (index + 1) % segments
            a = ring * segments + index
            b = ring * segments + following
            c = (ring + 1) * segments + following
            d = (ring + 1) * segments + index
            side.append((a, b, c))
            side.append((a, c, d))
    bottom = [
        (bottom_center, (index + 1) % segments, index)
        for index in range(segments)
    ]
    top = [
        (
            top_center,
            (rings - 1) * segments + index,
            (rings - 1) * segments + (index + 1) % segments,
        )
        for index in range(segments)
    ]
    groups = [
        FaceGroup(0, 0, tuple(side), "record"),
        FaceGroup(1, 0, tuple(bottom), "record"),
        FaceGroup(2, 0, tuple(top), "record"),
    ]
    return vertices, groups


def _int_keyed(refined, fitted):
    return {
        group.face_id: fitted[(group.face_id, group.component_id)]
        for group in refined
    }


def _validate(export, vertices, groups):
    path = Path("/tmp/cp08c_revolution.stp")
    path.write_text(export.step_text)
    validator = esv.PersistentOCCTValidator(
        occ_python=str(Path.home() / ".local/share/catpart-occ/bin/python")
    )
    try:
        return esv.validate_exact_step(
            validator,
            path,
            vertices=[list(vertex) for vertex in vertices],
            triangles=[triangle for group in groups for triangle in group.triangles],
            chord_tol=export.chord_vol_tol_rel,
        )
    finally:
        validator.close()


def test_vase_refines_to_surface_of_revolution():
    vertices, groups = _vase()
    refined, fitted = refine_face_groups(vertices, groups)
    surfaces = _int_keyed(refined, fitted)
    assert surfaces[0] is not None
    assert surfaces[0].entity == "SURFACE_OF_REVOLUTION"
    assert surfaces[1].entity == "PLANE"
    assert surfaces[2].entity == "PLANE"
    assert surfaces[0].max_mm <= 1e-3


def test_vase_emits_revolution_with_a_bspline_profile():
    vertices, groups = _vase()
    refined, fitted = refine_face_groups(vertices, groups)
    export = render_exact_solid_step(
        vertices, refined, _int_keyed(refined, fitted), part_name="cp08c_vase"
    )
    assert export.refusal is None, export.metadata
    counts = export.metadata["entity_counts"]
    assert counts["SURFACE_OF_REVOLUTION"] == 1
    assert counts["ADVANCED_FACE"] == 3
    assert "B_SPLINE_CURVE_WITH_KNOTS" in export.step_text
    assert "SURFACE_OF_REVOLUTION" in export.step_text
    assert export.chord_vol_tol_rel < 0.1


@requires_occ
def test_vase_passes_the_pre_registered_metric():
    vertices, groups = _vase()
    refined, fitted = refine_face_groups(vertices, groups)
    export = render_exact_solid_step(
        vertices, refined, _int_keyed(refined, fitted), part_name="cp08c_vase"
    )
    assert export.refusal is None, export.metadata
    result = _validate(export, vertices, refined)
    assert result.ok, result.refusal
    assert result.rule1_ok and result.rule2_ok and result.rule3_ok
    assert result.n_solids == 1
    assert result.by_surface["SURFACE_OF_REVOLUTION"] == 1


@requires_occ
def test_line_profile_revolution_emits_as_axis1_placement():
    """A cylinder written as SURFACE_OF_REVOLUTION still passes rules 1-3."""
    segments = 32
    radius = 8.0
    height = 20.0
    vertices: list[Point] = []
    for z in (0.0, height):
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append(
                (radius * math.cos(angle), radius * math.sin(angle), z)
            )
    bottom_center = len(vertices)
    vertices.append((0.0, 0.0, 0.0))
    top_center = len(vertices)
    vertices.append((0.0, 0.0, height))
    side: list[Triangle] = []
    bottom: list[Triangle] = []
    top: list[Triangle] = []
    for index in range(segments):
        following = (index + 1) % segments
        side.append((index, following, segments + following))
        side.append((index, segments + following, segments + index))
        bottom.append((bottom_center, following, index))
        top.append((top_center, segments + index, segments + following))
    groups = [
        FaceGroup(0, 0, tuple(side), "record"),
        FaceGroup(1, 0, tuple(bottom), "record"),
        FaceGroup(2, 0, tuple(top), "record"),
    ]
    surfaces = {
        0: FaceSurface(
            "SURFACE_OF_REVOLUTION",
            {
                "origin": (0.0, 0.0, 0.0),
                "axis": (0.0, 0.0, 1.0),
                "profile": {
                    "kind": "line",
                    "origin": [0.0, radius],
                    "direction": [1.0, 0.0],
                },
            },
            True,
            "fitted",
            0.0,
            0.0,
        ),
        1: FaceSurface(
            "PLANE",
            {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, -1.0)},
            True,
            "fitted",
            0.0,
            0.0,
        ),
        2: FaceSurface(
            "PLANE",
            {"origin": (0.0, 0.0, height), "normal": (0.0, 0.0, 1.0)},
            True,
            "fitted",
            0.0,
            0.0,
        ),
    }
    export = render_exact_solid_step(
        vertices, groups, surfaces, part_name="cp08c_cylinder_revolution"
    )
    assert export.refusal is None, export.metadata
    assert export.metadata["entity_counts"]["AXIS1_PLACEMENT"] == 1
    result = _validate(export, vertices, groups)
    assert result.ok, result.refusal

