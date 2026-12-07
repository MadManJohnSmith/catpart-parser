"""Synthetic, corpus-free tests for the spec-tree value oracle (dyn-21)."""

from __future__ import annotations

import math
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRIAGE = os.path.join(ROOT, "scripts", "triage")
sys.path.insert(0, TRIAGE)

import spec_tree_value_oracle as oracle  # noqa: E402


def _measures(dx, dy, dz, volume=0.0, area=0.0):
    return {
        **oracle.extents_of([0.0, 0.0, 0.0], [dx, dy, dz]),
        "volume": volume,
        "area": area,
    }


# --------------------------------------------------------------------------
# name -> relation


def test_relations_derived_from_names():
    assert oracle.dimensional_relation("EdgeFillet_Radius")[1] == "radius"
    assert oracle.dimensional_relation("Hole_Diameter")[1] == "diameter"
    assert oracle.dimensional_relation("Hole_DiameterThread")[1] == "diameter"
    assert oracle.dimensional_relation("Prism_EndLimit_Length")[1] == "extent"
    assert oracle.dimensional_relation("Hole_Depth")[1] == "extent"
    assert oracle.dimensional_relation("Chamfer_Angle")[1] == "angle"
    assert oracle.dimensional_relation("LineAngle")[1] == "angle"


def test_non_dimensional_names_are_explicit():
    for name in ("HasDiameter", "Degree", "CenterMath", "Version"):
        family, relation, reason = oracle.dimensional_relation(name)
        assert relation == "none", name
        assert reason
    assert oracle.dimensional_relation("focus")[1] == "none"
    assert oracle.dimensional_relation("zoom")[1] == "none"


# --------------------------------------------------------------------------
# bbox checks


def test_extents_of():
    ext = oracle.extents_of([-1.0, 0.0, 2.0], [3.0, 4.0, 2.0])
    assert ext["dx"] == 4.0
    assert ext["dy"] == 4.0
    assert ext["dz"] == 0.0
    assert ext["max_extent"] == 4.0
    assert ext["min_extent"] == 0.0
    assert ext["min_half_extent"] == 0.0
    assert math.isclose(ext["diagonal"], math.sqrt(32.0))


def test_radius_fits_min_half_extent():
    box = oracle.extents_of([0.0, 0.0, 0.0], [10.0, 6.0, 4.0])
    ok = oracle.check_value("EdgeFillet_Radius", 2.0, box)
    assert ok["relation"] == "radius"
    assert ok["bound"] == 2.0
    assert ok["bbox_ok"] == "yes"  # equality is a fit
    bad = oracle.check_value("EdgeFillet_Radius", 2.5, box)
    assert bad["bbox_ok"] == "no"
    assert bad["margin"] < 0


def test_diameter_uses_max_extent_with_an_advisory_half_bound():
    box = oracle.extents_of([0.0, 0.0, 0.0], [20.0, 6.0, 4.0])
    ok = oracle.check_value("Hole_Diameter", 4.0, box)
    assert ok["bbox_ok"] == "yes"
    assert ok["secondary_ok"] == "yes"  # radius 2 == min half-extent
    thin = oracle.check_value("Hole_Diameter", 6.0, box)
    assert thin["bbox_ok"] == "yes"  # a hole lies in a face, not across thickness
    assert thin["secondary_ok"] == "no"
    over = oracle.check_value("Hole_Diameter", 25.0, box)
    assert over["bbox_ok"] == "no"


def test_strict_rule_is_the_naive_control():
    box = oracle.extents_of([0.0, 0.0, 0.0], [20.0, 6.0, 4.0])
    # a 6 mm hole is fine against the max extent but not against min half
    bound, verdict = oracle.strict_check("Hole_Diameter", 6.0, box)
    assert bound == 2.0
    assert verdict == "no"
    assert oracle.strict_check("Hole_Diameter", 6.0, None) == ("", "")
    assert oracle.strict_check("focus", 6.0, box) == ("", "")


def test_construction_geometry_has_no_bbox_relation():
    for name in (
        "GSMCircle2PointsRadRadius",
        "GSMCircleCtrRadRadius",
        "GSMSweepCircleRadius",
        "Elec_Bend_Radius",
        "PipeLength",
        "Elec_LengthOUT",
    ):
        family, relation, reason = oracle.dimensional_relation(name)
        assert relation == "none", name
        assert family == "other"
        assert reason


def test_length_uses_max_extent_and_diagonal_secondary():
    box = oracle.extents_of([0.0, 0.0, 0.0], [3.0, 4.0, 0.0])
    ok = oracle.check_value("Prism_EndLimit_Length", 3.0, box)
    assert ok["bbox_ok"] == "yes"
    assert ok["secondary_ok"] == "yes"
    edge = oracle.check_value("Prism_EndLimit_Length", 4.5, box)
    assert edge["bbox_ok"] == "no"  # beyond the max extent
    assert edge["secondary_ok"] == "yes"  # but inside the diagonal (5)
    over = oracle.check_value("Prism_EndLimit_Length", 5.5, box)
    assert over["bbox_ok"] == "no"
    assert over["secondary_ok"] == "no"


def test_no_mesh_is_na_not_a_violation():
    row = oracle.check_value("EdgeFillet_Radius", 2.0, None)
    assert row["bbox_ok"] == "na"
    row = oracle.check_value("focus", 2.0, _measures(10, 10, 10))
    assert row["bbox_ok"] == "na"


def test_angle_value_is_unit_only():
    box = _measures(10, 10, 10)
    deg = oracle.check_value("LineAngle", 90.0, box)
    assert deg["bbox_ok"] == "yes"
    assert deg["secondary_ok"] == "no"  # 90 cannot be radians
    rad = oracle.check_value("LineAngle", 1.571, box)
    assert rad["bbox_ok"] == "yes"
    assert rad["secondary_ok"] == "yes"
    over = oracle.check_value("LineAngle", 400.0, box)
    assert over["bbox_ok"] == "no"


# --------------------------------------------------------------------------
# angle unit


def test_is_pi_fraction():
    assert oracle._is_pi_fraction(math.pi / 2)
    assert oracle._is_pi_fraction(math.pi / 4)
    assert not oracle._is_pi_fraction(0.5)


def test_angle_reading_degrees_are_unanimous_where_decidable():
    assert oracle.angle_reading([45.0, 90.0]) == "deg"
    assert oracle.angle_reading([180.0, 360.0]) == "deg"
    assert oracle.angle_reading([13.5]) == "deg"  # above 2*pi: cannot be radians
    assert oracle.angle_reading([30.0, 45.0, 60.0, 135.0]) == "deg"


def test_angle_reading_radians_and_ambiguity():
    assert oracle.angle_reading([math.pi / 4, math.pi / 2]) == "rad"
    assert oracle.angle_reading([0.5, 2.0]) == "ambiguous"
    assert oracle.angle_reading([]) == "no-values"


# --------------------------------------------------------------------------
# mesh measures


TETRA_POINTS = [
    (0.0, 0.0, 0.0),
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.0, 0.0, 1.0),
]
TETRA_TRIS = [
    (0, 2, 1),
    (0, 1, 3),
    (0, 3, 2),
    (1, 2, 3),
]


def test_mesh_volume_and_area():
    assert math.isclose(oracle.mesh_volume(TETRA_TRIS, TETRA_POINTS), 1.0 / 6.0)
    assert math.isclose(
        oracle.mesh_area(TETRA_TRIS, TETRA_POINTS),
        1.5 + math.sqrt(3.0) / 2.0,
    )


# --------------------------------------------------------------------------
# value-site scan (the dyn-14 framing reuse)


def test_scan_values_reads_a_synthetic_record():
    stf = oracle.load_forensics()
    name = b"RadiusX"
    record = (
        b"\xfe"
        + bytes([len(name) + 1])
        + name
        + b"\x80\x00\x00\x00\x00\xe8\x00\x00\x07\x01\xe6"
        + struct.pack("<d", 5.0)
        + b"\x00"
    )
    sites = oracle.scan_values(stf, record)
    assert len(sites) == 1
    offset, scanned_name, value = sites[0]
    assert scanned_name == "RadiusX"
    assert value == 5.0
    assert offset == 2


def test_scan_values_ignores_an_unmarked_name():
    stf = oracle.load_forensics()
    name = b"RadiusY"
    record = (
        bytes([len(name) + 1])
        + name
        + b"\xe6"
        + struct.pack("<d", 5.0)
        + b"\x00"
    )
    assert oracle.scan_values(stf, record) == []


# --------------------------------------------------------------------------
# revision-pair verdicts


def test_pair_verdict_driver_for_a_length_change():
    a = ("ok", _measures(10.0, 4.0, 4.0, volume=100.0))
    b = ("ok", _measures(20.0, 4.0, 4.0, volume=200.0))
    row = oracle._pair_verdict("Prism_EndLimit_Length", "extent", 5.0, 10.0, a, b)
    assert row["verdict"] == "driver"
    assert row["bbox_changed"] == "yes"
    assert "together" in row["detail"]


def test_pair_verdict_inert_when_the_mesh_is_unchanged():
    a = ("ok", _measures(10.0, 4.0, 4.0, volume=100.0))
    b = ("ok", _measures(10.0, 4.0, 4.0, volume=100.0))
    row = oracle._pair_verdict("EdgeFillet_Radius", "radius", 2.0, 3.0, a, b)
    assert row["verdict"] == "inert"
    assert row["bbox_changed"] == "no"


def test_pair_verdict_control_and_unavailable():
    a = ("ok", _measures(10.0, 4.0, 4.0, volume=100.0))
    b = ("ok", _measures(10.0, 4.0, 4.0, volume=100.0))
    row = oracle._pair_verdict("focus", "none", 1.0, 2.0, a, b)
    assert row["role"] == "control"
    assert row["verdict"] == "control-inert"
    row = oracle._pair_verdict("Hole_Diameter", "diameter", 2.0, 3.0, ("error:x", None), b)
    assert row["verdict"] == "mesh-unavailable"


def test_pair_verdict_advisory_for_construction_geometry():
    a = ("ok", _measures(10.0, 4.0, 4.0, volume=100.0))
    b = ("ok", _measures(12.0, 4.0, 4.0, volume=120.0))
    row = oracle._pair_verdict("Elec_Bend_Radius", "none", 2.0, 3.0, a, b)
    assert row["role"] == "advisory"
    assert row["verdict"] == "advisory-driver"


# --------------------------------------------------------------------------
# small helpers


def test_same_values_uses_the_writer_tolerance():
    assert oracle._same_values([13.499994], [13.500005])
    assert not oracle._same_values([45.0], [90.0])
    assert not oracle._same_values([1.0], [1.0, 2.0])


def test_fmt_is_stable():
    assert oracle.fmt(None) == ""
    assert oracle.fmt(float("nan")) == ""
    assert oracle.fmt(1.5) == "1.5"
    assert oracle.fmt(2) == "2"
