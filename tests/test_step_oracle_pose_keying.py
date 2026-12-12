"""Per-occurrence oracle pose keying in the STEP fidelity matcher.

The W9 walk carries one row per assembly occurrence, but ``walk_poses``
keys them by ``instance_name`` and keeps the first. These tests pin the
occurrence-aware view: duplicate names stay distinct by path, a product
with exactly as many occurrences as oracle solids gets one placement per
solid, and anything that cannot be resolved stays fail-closed.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
sys.path.insert(0, str(TRIAGE))

import step_oracle_fidelity as sof  # noqa: E402


def _quat_z(degrees: float) -> tuple[float, float, float, float]:
    half = math.radians(degrees) / 2.0
    return (math.cos(half), 0.0, 0.0, math.sin(half))


def _quat_x(degrees: float) -> tuple[float, float, float, float]:
    half = math.radians(degrees) / 2.0
    return (math.cos(half), math.sin(half), 0.0, 0.0)


def _row(name: str, transform: list[float], parent: int | None) -> dict:
    return {"instance_name": name, "transform": transform,
            "parent_index": parent}


def _tree(instances: list[dict]) -> dict:
    return {"instances": instances}


def _walk(tmp_path: Path, monkeypatch, instances: list[dict]) -> None:
    (tmp_path / "Root.CATProduct").write_bytes(b"x")
    monkeypatch.setitem(sof.p32.JOIN_ROOTS, "STEP-X", "Root")
    monkeypatch.setattr("catpart.fixtures_assembly.resolve_owned_assembly",
                        lambda root, docs: _tree(instances))


def _solid(product: str, faces: list, name: str = "body") -> sof.Solid:
    return sof.Solid("S", 0, name, product, faces)


def _placed(pose: tuple, faces: list) -> list:
    return [sof.transform_surface(f, sof.Transform(pose[0], pose[1]))
            for f in faces]


def test_duplicate_instance_names_stay_distinct_by_path(tmp_path, monkeypatch):
    pose_a = (sof._IDENTITY3, (10.0, 20.0, 30.0))
    pose_b = (sof.rotation_deg("z", 90.0), (99.0, 0.0, 0.0))
    _walk(tmp_path, monkeypatch, [
        _row("Root", [0, 0, 0, 1, 0, 0, 0], None),
        _row("MountA", [0, 0, 0, 1, 0, 0, 0], 0),
        _row("Arm.1", [10, 20, 30, 1, 0, 0, 0], 1),
        _row("MountB", [0, 0, 0, 1, 0, 0, 0], 0),
        _row("Arm.1", [99, 0, 0, *_quat_z(90.0)], 3),
    ])
    poses = sof.walk_poses(tmp_path, ["STEP-X"])
    occurrences = sof.walk_occurrences(tmp_path, ["STEP-X"])["STEP-X"]
    # the name-keyed view keeps the first row, as before
    assert poses["STEP-X"]["Arm.1"] == pose_a
    # the path-keyed view keeps both, in walk order
    assert [o["instance_name"] for o in occurrences] == ["Root", "MountA",
                                                         "Arm.1", "MountB",
                                                         "Arm.1"]
    assert occurrences[2]["path"] == "Root/MountA/Arm.1"
    assert occurrences[4]["path"] == "Root/MountB/Arm.1"
    assert occurrences[2]["pose"] == pose_a
    # quaternion -> matrix round trip is exact only up to float noise
    assert tuple(x for row in occurrences[4]["pose"][0] for x in row) == \
        pytest.approx(tuple(x for row in pose_b[0] for x in row))
    assert occurrences[4]["pose"][1] == pose_b[1]


def test_two_occurrences_get_one_exact_transform_per_solid(tmp_path,
                                                           monkeypatch):
    pose_a = (sof.rotation_deg("z", 90.0), (100.0, -250.0, 30.0))
    pose_b = (sof.rotation_deg("x", 90.0), (-400.0, 12.0, 700.0))
    _walk(tmp_path, monkeypatch, [
        _row("PART.1", [100, -250, 30, *_quat_z(90.0)], None),
        _row("PART.2", [-400, 12, 700, *_quat_x(90.0)], None),
    ])
    local = sof._cube_faces((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    oracle = [
        _solid("PART", _placed(pose_a, local), "PART.1"),
        _solid("PART", _placed(pose_b, local), "PART.2"),
    ]
    mine = [_solid("PART", list(local)), _solid("PART", list(local))]
    poses = sof.walk_poses(tmp_path, ["STEP-X"])
    occurrences = sof.walk_occurrences(tmp_path, ["STEP-X"])
    transform = sof._step_transforms("STEP-X", oracle, poses, occurrences)
    assert isinstance(transform["PART"], list)
    assert len(transform["PART"]) == 2
    # exact inverse placements: each oracle solid maps back onto the local cube
    for occurrence, source in enumerate((pose_a, pose_b)):
        back = [sof.transform_surface(f, transform["PART"][occurrence])
                for f in _placed(source, local)]
        assert sof.match_faces(local, back, sof.STANDARD).strict == 6
    result, unmatched = sof.evaluate_step("STEP-X", oracle, mine, transform)
    assert result.matched_strict_1to1 == 12
    assert result.n_solids_complete_strict == 2
    assert unmatched == []


def test_occurrence_count_mismatch_never_guesses_a_pose(tmp_path, monkeypatch):
    _walk(tmp_path, monkeypatch, [
        _row("PART.1", [10, 0, 0, 1, 0, 0, 0], None),
        _row("PART.2", [20, 0, 0, 1, 0, 0, 0], None),
    ])
    # no face anchors: placement cannot be measured, so nothing is assigned
    solids = [_solid("PART", []) for _ in range(3)]
    transform = sof._step_transforms(
        "STEP-X", solids,
        sof.walk_poses(tmp_path, ["STEP-X"]),
        sof.walk_occurrences(tmp_path, ["STEP-X"]))
    # three solids cannot be matched to two occurrences by count: each solid
    # is resolved by placement instead, and with no centroid all stay identity
    assert isinstance(transform["PART"], list)
    assert len(transform["PART"]) == 3
    assert [t.translation for t in transform["PART"]] == [(0.0, 0.0, 0.0)] * 3
    assert all(t.label.endswith("_no_pose") for t in transform["PART"])


def test_ambiguous_occurrences_assign_by_placement_not_order(tmp_path,
                                                            monkeypatch):
    _walk(tmp_path, monkeypatch, [
        _row("PART.1", [10, 0, 0, 1, 0, 0, 0], None),
        _row("PART.2", [20, 0, 0, 1, 0, 0, 0], None),
    ])
    # solid order is the reverse of occurrence order: index zip would be wrong
    solids = [
        _solid("PART", [sof.plane((20.0, 0.0, 0.0), (0.0, 0.0, 1.0))]),
        _solid("PART", [sof.plane((10.0, 0.0, 0.0), (0.0, 0.0, 1.0))]),
        _solid("PART", [sof.plane((500.0, 0.0, 0.0), (0.0, 0.0, 1.0))]),
    ]
    transform = sof._step_transforms(
        "STEP-X", solids,
        sof.walk_poses(tmp_path, ["STEP-X"]),
        sof.walk_occurrences(tmp_path, ["STEP-X"]))
    assigned = transform["PART"]
    assert [t.translation for t in assigned[:2]] == [
        (-20.0, 0.0, 0.0), (-10.0, 0.0, 0.0)]
    # 500 mm from every occurrence: labelled identity, never a borrowed pose
    assert assigned[2].translation == (0.0, 0.0, 0.0)
    assert assigned[2].label.endswith("_no_pose")


def test_occurrence_beyond_one_mm_is_rejected(tmp_path, monkeypatch):
    _walk(tmp_path, monkeypatch, [
        _row("PART.1", [10, 0, 0, 1, 0, 0, 0], None),
        _row("PART.2", [14, 0, 0, 1, 0, 0, 0], None),
    ])
    solids = [
        _solid("PART", [sof.plane((10.0, 0.0, 0.0), (0.0, 0.0, 1.0))]),
        # 2 mm from PART.2 and 4 mm from PART.1: both pairs exceed the bound
        _solid("PART", [sof.plane((12.0, 0.0, 0.0), (0.0, 0.0, 1.0))]),
        _solid("PART", [sof.plane((500.0, 0.0, 0.0), (0.0, 0.0, 1.0))]),
    ]
    transform = sof._step_transforms(
        "STEP-X", solids,
        sof.walk_poses(tmp_path, ["STEP-X"]),
        sof.walk_occurrences(tmp_path, ["STEP-X"]))
    assert transform["PART"][0].translation == (-10.0, 0.0, 0.0)
    for unresolved in transform["PART"][1:]:
        assert unresolved.translation == (0.0, 0.0, 0.0)
        assert unresolved.label.endswith("_no_pose")


def test_unrelated_suffix_is_not_grouped(tmp_path, monkeypatch):
    _walk(tmp_path, monkeypatch, [
        _row("PART", [10, 0, 0, 1, 0, 0, 0], None),
        _row("PARTX.1", [20, 0, 0, 1, 0, 0, 0], None),
    ])
    occurrences = sof.walk_occurrences(tmp_path, ["STEP-X"])["STEP-X"]
    groups = sof._occurrences_by_product(occurrences, {"PART"})
    assert [o["instance_name"] for o in groups["PART"]] == ["PART"]


def test_single_occurrence_keeps_the_product_pose(tmp_path, monkeypatch):
    _walk(tmp_path, monkeypatch, [
        _row("PART", [10, 20, 30, 1, 0, 0, 0], None),
    ])
    solids = [_solid("PART", []) for _ in range(4)]
    transform = sof._step_transforms(
        "STEP-X", solids,
        sof.walk_poses(tmp_path, ["STEP-X"]),
        sof.walk_occurrences(tmp_path, ["STEP-X"]))
    # one placement is unambiguous for every solid of the product
    assert isinstance(transform["PART"], sof.Transform)
    assert transform["PART"].translation == pytest.approx((-10.0, -20.0, -30.0))
