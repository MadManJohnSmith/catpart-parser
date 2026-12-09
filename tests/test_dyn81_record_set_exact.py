"""dyn-81: the record-set exact probe adapter and its CSV checkers.

CI-safe: no corpus file, no OCCT.  The adapter is exercised on synthetic
shell sets; the committed CSVs are checked for shape, arithmetic and the
summary recomputation.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT / "scripts" / "triage"))
DYN81 = _load("dyn81_record_set_exact", ROOT / "scripts/triage/dyn81_record_set_exact.py")
CHECKER = _load("check_dyn81_csvs", ROOT / "scripts/triage/check_dyn81_csvs.py")
EMITTER = DYN81.emitter


def _rows():
    header, rows, summary_header, summary = CHECKER._load()
    return header, rows, summary_header, summary


def test_selftest() -> None:
    assert DYN81._run_selftest() == 0


def test_checker_selftest() -> None:
    assert CHECKER.selftest() == 0


def test_component_adapter_emits_one_solid_per_box() -> None:
    vertices, triangles, groups = EMITTER._box_geometry()
    component = SimpleNamespace(
        component_id=0,
        points=tuple(vertices),
        triangles=tuple(triangles),
        face_groups=tuple(groups),
    )
    export, _verts, _tris = DYN81._component_export(component)
    assert export.refusal is None
    assert len(export.faces) == 6


def test_cavity_shells_stay_with_their_outer_in_one_call() -> None:
    from catpart.brep.exact_solid import extract_closed_components

    points, groups = DYN81._cavity_parts()
    extraction = extract_closed_components(points, groups)
    assert len(extraction.solids) == 1
    solid = extraction.solids[0]
    assert len(solid.voids) == 1
    assert solid.outer.signed_volume > 0.0
    assert solid.voids[0].signed_volume < 0.0


def test_face_id_mapping_is_identity_without_collisions() -> None:
    from catpart.brep.exact_types import FaceSurface

    vertices, _triangles, groups = EMITTER._box_geometry()
    del vertices
    fitted = {
        (group.face_id, group.component_id): FaceSurface(
            entity="PLANE",
            params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
            same_sense=True,
            provenance="fitted",
            rms_mm=0.0,
            max_mm=0.0,
        )
        for group in groups
    }
    rewritten, surfaces, stats = EMITTER._reindex_face_keys(groups, fitted)
    assert [group.face_id for group in rewritten] == [group.face_id for group in groups]
    assert sorted(surfaces) == sorted(group.face_id for group in groups)
    assert stats["face_id_collisions"] == 0
    assert stats["reindexed_faces"] == 0


def test_local_identity_guard_refuses_split_face_ids() -> None:
    vertices, triangles, groups = EMITTER._box_geometry()
    split = tuple(groups) + (
        EMITTER.FaceGroup(
            face_id=groups[0].face_id,
            component_id=1,
            triangles=groups[0].triangles,
            provenance="record",
        ),
    )
    component = SimpleNamespace(face_groups=split)
    with pytest.raises(RuntimeError, match="mapping would be renumbered"):
        DYN81._assert_local_identity(component, vertices, triangles)


def test_local_identity_guard_refuses_out_of_pool_index() -> None:
    _vertices, _triangles, groups = EMITTER._box_geometry()
    component = SimpleNamespace(face_groups=groups)
    with pytest.raises(RuntimeError, match="leaves the"):
        DYN81._assert_local_identity(
            component, [(0.0, 0.0, 0.0)], [(0, 1, 2)]
        )


def _shell(component_id: int, minimum, maximum):
    return SimpleNamespace(
        component_id=component_id, bbox_min=minimum, bbox_max=maximum
    )


def test_cross_set_containment_guard_refuses_nested_shells() -> None:
    outer = _shell(0, (0.0, 0.0, 0.0), (10.0, 10.0, 10.0))
    inner = _shell(1, (4.0, 4.0, 4.0), (6.0, 6.0, 6.0))
    with pytest.raises(RuntimeError, match="adapter gap"):
        DYN81._assert_no_cross_set_containment("part", [outer, inner])


def test_cross_set_containment_guard_accepts_disjoint_shells() -> None:
    first = _shell(0, (0.0, 0.0, 0.0), (10.0, 10.0, 10.0))
    second = _shell(1, (20.0, 0.0, 0.0), (30.0, 10.0, 10.0))
    DYN81._assert_no_cross_set_containment("part", [first, second])


def test_committed_csvs_pass_the_checker() -> None:
    header, rows, summary_header, summary = _rows()
    CHECKER._check(rows, header, summary, summary_header)


def test_checker_detects_a_tampered_volume_delta() -> None:
    header, rows, summary_header, summary = _rows()
    tampered = [dict(row) for row in rows]
    tampered[0]["volume_minus_mesh_mm3"] = "999.0"
    with pytest.raises(CHECKER.CheckError):
        CHECKER._check(tampered, header, summary, summary_header)


def test_checker_rejects_a_heldout_scope() -> None:
    header, rows, summary_header, summary = _rows()
    tampered = [dict(row) for row in rows]
    tampered[0]["source_scope"] = "heldout-v1"
    with pytest.raises(CHECKER.CheckError):
        CHECKER._check(tampered, header, summary, summary_header)


def test_checker_rejects_a_broken_gate_conjunction() -> None:
    header, rows, summary_header, summary = _rows()
    tampered = [dict(row) for row in rows]
    target = next(row for row in tampered if row["exact_ok"] == "1")
    target["rule3_ok"] = "0"
    with pytest.raises(CHECKER.CheckError):
        CHECKER._check(tampered, header, summary, summary_header)


def test_checker_recomputes_summary_counts() -> None:
    header, rows, summary_header, summary = _rows()
    tampered = [dict(row) for row in summary]
    tampered[0]["face_count"] = str(int(tampered[0]["face_count"]) + 1)
    with pytest.raises(CHECKER.CheckError):
        CHECKER._check(rows, header, tampered, summary_header)
