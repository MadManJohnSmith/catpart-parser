"""cp-10b: adversarial suite for the CATIA TR-1700 fidelity matcher.

CI-safe by construction: no ``w9-sub`` snapshot, no ``oracle_solids.jsonl``
and no CATIA corpus. Every fixture is synthetic, and the CLI round trip
uses a tiny in-tmp oracle JSONL + exported STEP + join CSV, then validates
the generated CSVs with the mechanical checker.

Coverage:

* maximum bipartite matching (multi-face and multi-solid),
* ``tight`` vs ``standard`` tolerance band edges (just inside / outside),
* ``1x360`` vs ``2x180`` half-cylinder equivalence, strict and equiv side
  by side with no double counting,
* ``local_frame`` rows (``JOIN_SCALES is None``) labelled without a global
  transform,
* the six unmatched-face reason classes,
* Issue #83 exact boundaries (``50.0%`` and ``4/9`` do not pass),
* CLI end-to-end: generate CSVs, validate them, corrupt, re-validate.
"""

from __future__ import annotations

import csv
import io
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
sys.path.insert(0, str(TRIAGE))

import check_step_oracle_fidelity_csvs as chk  # noqa: E402
import step_oracle_fidelity as sof  # noqa: E402

CUBE_STEP = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('selftest'),'1');
FILE_NAME('selftest.stp','2026-12-06',(' '),(' '),' ',' ',' ');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));
ENDSEC;
DATA;
#1=PRODUCT('Widget','Widget','',());
#2=PRODUCT_DEFINITION_FORMATION('','',#1);
#3=PRODUCT_DEFINITION('Widget','Widget',#2,#4);
#4=PRODUCT_DEFINITION_CONTEXT('',#5,'design');
#5=APPLICATION_CONTEXT('');
#6=PRODUCT_DEFINITION_SHAPE('NONE','NONE',#3);
#7=SHAPE_DEFINITION_REPRESENTATION(#6,#8);
#8=SHAPE_REPRESENTATION('Widget',(#9),#30);
#9=ADVANCED_BREP_SHAPE_REPRESENTATION('',(#100),#30);
#10=(REPRESENTATION_RELATIONSHIP('','',#8,#9)SHAPE_REPRESENTATION_RELATIONSHIP());
#30=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#31))GLOBAL_UNIT_ASSIGNED_CONTEXT((#32))REPRESENTATION_CONTEXT('NONE','WORKSPACE'));
#31=UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.0E-05),#32,'','');
#32=(NAMED_UNIT(#33)LENGTH_UNIT()SI_UNIT(.MILLI.,.METRE.));
#33=DIMENSIONAL_EXPONENTS(1.0,0.0,0.0,0.0,0.0,0.0,0.0);
#40=CARTESIAN_POINT('',(3.0,-2.0,5.0));
#41=DIRECTION('',(0.0,1.0,0.0));
#42=DIRECTION('',(1.0,0.0,0.0));
#43=AXIS2_PLACEMENT_3D('',#40,#41,#42);
#44=CARTESIAN_POINT('',(10.0,0.0,0.0));
#45=AXIS2_PLACEMENT_3D('',#44,#41,#42);
#50=PLANE('',#43);
#51=PLANE('',#45);
#70=EDGE_LOOP('',());
#71=FACE_OUTER_BOUND('',#70,.T.);
#100=MANIFOLD_SOLID_BREP('box',#101);
#101=CLOSED_SHELL('',(#102,#103));
#102=ADVANCED_FACE('',(#71),#50,.T.);
#103=ADVANCED_FACE('',(#71),#51,.T.);
ENDSEC;
END-ISO-10303-21;
"""


# ---------------------------------------------------------------------------
# Tolerance band edges
# ---------------------------------------------------------------------------

def _plane_at_angle(angle: float) -> sof.Surface:
    return sof.plane((0.0, 0.0, 0.0),
                     (math.sin(angle), math.cos(angle), 0.0))


@pytest.mark.parametrize("band", [sof.TIGHT, sof.STANDARD],
                         ids=["tight", "standard"])
def test_band_angle_boundaries(band):
    reference = sof.plane((0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    inside = sof.compare_surfaces(_plane_at_angle(band.angle * 0.9),
                                  reference)
    outside = sof.compare_surfaces(_plane_at_angle(band.angle * 1.1),
                                   reference)
    assert sof._within(inside, band), inside
    assert not sof._within(outside, band), outside


@pytest.mark.parametrize("band", [sof.TIGHT, sof.STANDARD],
                         ids=["tight", "standard"])
def test_band_distance_boundaries(band):
    base = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    inside = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0),
                          5.0 + band.distance * 0.9)
    outside = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0),
                           5.0 + band.distance * 1.1)
    assert sof._within(sof.compare_surfaces(base, inside), band)
    assert not sof._within(sof.compare_surfaces(base, outside), band)


def test_coaxial_disjoint_patches_do_not_match():
    a = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, axial=(0.0, 10.0))
    disjoint = sof.cylinder((0.0, 0.0, 20.0), (0.0, 0.0, 1.0), 5.0,
                            axial=(0.0, 10.0))
    overlapping = sof.cylinder((0.0, 0.0, 5.0), (0.0, 0.0, 1.0), 5.0,
                               axial=(0.0, 30.0))
    assert not sof._within(sof.compare_surfaces(a, disjoint), sof.STANDARD)
    assert sof._within(sof.compare_surfaces(a, overlapping), sof.STANDARD)
    # reversed axis direction is still the same absolute interval
    reversed_axis = sof.cylinder((0.0, 0.0, 10.0), (0.0, 0.0, -1.0), 5.0,
                                 axial=(0.0, 10.0))
    assert sof._within(sof.compare_surfaces(a, reversed_axis), sof.STANDARD)
    # no extent evidence on one side keeps the old (optimistic) behaviour
    no_extent = sof.cylinder((0.0, 0.0, 20.0), (0.0, 0.0, 1.0), 5.0)
    assert sof._within(sof.compare_surfaces(a, no_extent), sof.STANDARD)


def test_tight_is_stricter_than_standard_in_angle():
    # 5e-6 rad: inside standard (1e-4) but outside tight (1e-6).
    diff = sof.compare_surfaces(_plane_at_angle(5e-6),
                                sof.plane((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)))
    assert sof._within(diff, sof.STANDARD)
    assert not sof._within(diff, sof.TIGHT)


# ---------------------------------------------------------------------------
# Bipartite matching
# ---------------------------------------------------------------------------

def test_bipartite_max_matching_beats_greedy():
    oracle = [
        sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        sof.plane((0.0, 0.0, 0.0),
                  (math.sin(1.5e-4), 0.0, math.cos(1.5e-4))),
    ]
    # ours[0] is within band of BOTH oracle faces; ours[1] only of oracle[0].
    ours = [
        sof.plane((0.0, 0.0, 0.0),
                  (math.sin(0.75e-4), 0.0, math.cos(0.75e-4))),
        sof.plane((0.0, 0.0, 0.0),
                  (-math.sin(0.6e-4), 0.0, math.cos(0.6e-4))),
    ]
    fm = sof.match_faces(ours, oracle, sof.STANDARD)
    assert fm.strict == 2
    # a greedy pass would have taken ours[0] -> oracle[0] and left ours[1]
    assert set(fm.pairs) == {(0, 1), (1, 0)}


def test_pair_solids_assigns_distinct_solids():
    plane = sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    ball = sof.sphere((0.0, 0.0, 0.0), 5.0)
    oracle = [
        sof.Solid("S", 0, "plate", "P", [plane]),
        sof.Solid("S", 1, "ball", "Q", [ball]),
    ]
    mine = [
        sof.Solid("S", 0, "ball", "Q", [ball]),
        sof.Solid("S", 1, "plate", "P", [plane]),
    ]
    paired = sof.pair_solids(mine, oracle, sof.STANDARD)
    assert paired[0][0] == 1
    assert paired[1][0] == 0


# ---------------------------------------------------------------------------
# 1x360 vs 2x180 half-cylinder equivalence
# ---------------------------------------------------------------------------

def test_half_cylinder_equivalence_side_by_side_no_double_count():
    full = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, full_360=True,
                        axial=(0.0, 10.0))
    half_a = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0,
                          axial=(0.0, 10.0), angular=(0.0, 180.0))
    half_b = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0,
                          axial=(0.0, 10.0), angular=(180.0, 180.0))
    fm = sof.match_faces([full], [half_a, half_b], sof.STANDARD, halfcyl=True)
    assert fm.strict == 1
    assert fm.equiv == 2
    credited = [j for _, j in fm.pairs] + [j for _, j in fm.halfcyl_extra]
    assert len(credited) == len(set(credited)) == 2
    assert {j for _, j in fm.halfcyl_extra}.isdisjoint(
        {j for _, j in fm.pairs})


def test_half_cylinder_needs_a_pair_and_a_full_360_source():
    full = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, full_360=True,
                        axial=(0.0, 10.0))
    half = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0,
                        axial=(0.0, 10.0), angular=(0.0, 180.0))
    # a lone 180 face is not a pair: no extra credit
    fm = sof.match_faces([full], [half], sof.STANDARD, halfcyl=True)
    assert fm.strict == fm.equiv == 1
    assert fm.halfcyl_extra == []
    # a non-360 source earns no equivalence credit even against two halves
    not_full = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0,
                            axial=(0.0, 10.0), angular=(0.0, 180.0))
    other = sof.cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0,
                         axial=(0.0, 10.0), angular=(180.0, 180.0))
    fm2 = sof.match_faces([not_full], [half, other], sof.STANDARD,
                          halfcyl=True)
    assert fm2.strict == 1
    assert fm2.equiv == 1


# ---------------------------------------------------------------------------
# local_frame rows
# ---------------------------------------------------------------------------

def test_local_frame_is_labelled_and_not_transformed(monkeypatch):
    monkeypatch.setitem(sof.p32.JOIN_SCALES, "LOCAL-step", None)
    transform = sof.step_transform("LOCAL-step")
    assert transform.label == "local_frame_unit_undeclared"
    assert transform.scale == 1.0  # no declared unit -> no unit guess
    assert transform.rotation == sof._IDENTITY3
    assert transform.translation == (0.0, 0.0, 0.0)
    # no global-frame transform is silently applied
    assert transform.point((1.0, 2.0, 3.0)) == (1.0, 2.0, 3.0)
    oracle = [sof.Solid("LOCAL-step", 1, "s", "P",
                        [sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))])]
    mine = [sof.Solid("LOCAL-step", 1, "s", "P",
                      [sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))])]
    result, unmatched = sof.evaluate_step("LOCAL-step", oracle, mine,
                                          transform)
    assert result.frame == "local_frame_unit_undeclared"
    assert result.join_scale == "1"
    assert result.matched_strict_1to1 == 1
    assert unmatched == []


def test_local_frame_offset_classified_frame_unaligned():
    ours = [sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))]
    far = sof.plane((0.0, 0.0, 5.0), (0.0, 0.0, 1.0))
    reason, _ = sof.classify_unmatched(far, ours, sof.STANDARD, "local_frame")
    assert reason == "frame_unaligned"
    # a sub-millimetre offset stays an ordinary offset mismatch
    near = sof.plane((0.0, 0.0, 0.5), (0.0, 0.0, 1.0))
    reason_near, _ = sof.classify_unmatched(
        near, ours, sof.STANDARD, "local_frame")
    assert reason_near == "offset_or_radius_mismatch"


# ---------------------------------------------------------------------------
# The six unmatched classes
# ---------------------------------------------------------------------------

def test_classify_unmatched_five_face_level_reasons():
    band = sof.STANDARD
    ours = [sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))]
    assert sof.classify_unmatched(
        sof.Surface("WEIRD", {}), ours, band, "w9")[0] == \
        "unsupported_surface_type"
    skew = sof.plane((0.0, 0.0, 0.0),
                     (math.sin(1e-2), math.cos(1e-2), 0.0))
    assert sof.classify_unmatched(skew, ours, band, "w9")[0] == \
        "angle_mismatch"
    offset = sof.plane((0.0, 0.0, 2.0), (0.0, 0.0, 1.0))
    assert sof.classify_unmatched(offset, ours, band, "w9")[0] == \
        "offset_or_radius_mismatch"
    assert sof.classify_unmatched(
        offset, ours, band, "local_frame")[0] == "frame_unaligned"
    # no same-type face at all
    assert sof.classify_unmatched(
        sof.sphere((0.0, 0.0, 0.0), 1.0), ours, band, "w9")[0] == \
        "extra_or_missing_face_count"
    # same type, within band, yet left uncredited -> face-count class
    assert sof.classify_unmatched(
        sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), ours, band, "w9")[0] == \
        "extra_or_missing_face_count"


def test_missing_solid_export_reason():
    oracle = [sof.Solid("S", 7, "s", "P",
                        [sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))])]
    result, unmatched = sof.evaluate_step("S", oracle, [], sof.Transform())
    assert result.n_solids_paired == 0
    assert [u[5] for u in unmatched] == ["missing_solid_export"]
    assert unmatched[0][2] == 7


# ---------------------------------------------------------------------------
# Issue #83 exact boundaries
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("pcts,expected", [
    ([50.0] * 5 + [0.0] * 4, False),   # exactly 50.0 does not pass
    ([50.01] * 5 + [0.0] * 4, True),
    ([90.0] * 4 + [0.0] * 5, False),   # 4/9 does not pass
    ([90.0] * 5 + [0.0] * 4, True),    # 5/9 passes
    ([50.0] * 9, False),
    ([50.0] * 4 + [50.01] * 5, True),
])
def test_issue_83_exact_boundaries(pcts, expected):
    assert sof.issue_83_verdict(pcts) is expected


# ---------------------------------------------------------------------------
# CLI end-to-end round trip
# ---------------------------------------------------------------------------

def _cli_fixture(tmp_path: Path) -> tuple[Path, Path]:
    step = "MD-swbd-panel-0A1w"  # JOIN_SCALES -> 1000.0
    exported = tmp_path / "exported"
    exported.mkdir()
    (exported / f"{step}.stp").write_text(CUBE_STEP, encoding="utf-8")
    oracle = tmp_path / "oracle.jsonl"
    rows = [
        {
            "step_file": step, "solid_eid": 1,
            "solid_type": "MANIFOLD_SOLID_BREP", "solid_name": "box",
            "product_name": "Widget", "unit_clause": "",
            "uncertainty_value": "", "occt_volume_status": "occt_unavailable",
            "occt_volume": "", "n_faces": 2,
            "surface_counts": {"plane": 2}, "ceiling_class": "planar_only",
            "cyl_single_360_faces": 0, "cyl_paired_180_groups": 0,
            # raw export units (metres): JOIN_SCALES 1000 brings them to
            # the exported STEP's millimetres.
            "faces": [
                {"entity": "PLANE", "origin": [0.003, -0.002, 0.005],
                 "normal": [0.0, 1.0, 0.0]},
                {"entity": "PLANE", "origin": [0.01, 0.0, 0.0],
                 "normal": [0.0, 1.0, 0.0]},
            ],
        },
        {
            "step_file": step, "solid_eid": 2,
            "solid_type": "MANIFOLD_SOLID_BREP", "solid_name": "ball",
            "product_name": "Widget", "unit_clause": "",
            "uncertainty_value": "", "occt_volume_status": "occt_unavailable",
            "occt_volume": "", "n_faces": 1,
            "surface_counts": {"spherical": 1},
            "ceiling_class": "five_analytic",
            "cyl_single_360_faces": 0, "cyl_paired_180_groups": 0,
            "faces": [
                {"entity": "SPHERICAL_SURFACE", "center": [0.0, 0.0, 0.0],
                 "radius": 0.001},
            ],
        },
    ]
    oracle.write_text("".join(json.dumps(r) + "\n" for r in rows),
                      encoding="utf-8")
    join = tmp_path / "join.csv"
    with join.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["step_file", "product_name", "catpart_stem",
                    "catpart_found", "walk_instances", "n_solids", "n_faces"])
        w.writerow([step, "Widget", "", 0, 1, 2, 3])
    out_csv = tmp_path / "out.csv"
    unmatched_csv = tmp_path / "unmatched.csv"
    assert sof.main([
        "--oracle-jsonl", str(oracle),
        "--join-csv", str(join),
        "--exported-dir", str(exported),
        "--out-csv", str(out_csv),
        "--unmatched-csv", str(unmatched_csv),
    ]) == 0
    return out_csv, unmatched_csv


def _read(path: Path) -> list[list[str]]:
    return list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))


def _write(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)


def test_cli_round_trip_validates(tmp_path):
    out, unmatched = _cli_fixture(tmp_path)
    assert chk.main(["--fidelity-csv", str(out),
                     "--unmatched-csv", str(unmatched)]) == 0


def test_cli_round_trip_corrupt_fidelity_fails(tmp_path):
    out, unmatched = _cli_fixture(tmp_path)
    rows = _read(out)
    equiv = chk.OUT_HEADER.index("matched_halfcyl_equiv")
    strict = chk.OUT_HEADER.index("matched_strict_1to1")
    rows[1][equiv] = str(int(rows[1][strict]) - 1)  # equiv < strict
    _write(out, rows)
    assert chk.main(["--fidelity-csv", str(out),
                     "--unmatched-csv", str(unmatched)]) == 1


def test_cli_round_trip_corrupt_unmatched_fails(tmp_path):
    out, unmatched = _cli_fixture(tmp_path)
    rows = _read(unmatched)
    _write(unmatched, rows[:-1])  # one cause missing
    assert chk.main(["--fidelity-csv", str(out),
                     "--unmatched-csv", str(unmatched)]) == 1


def test_note_audit_against_cli_output(tmp_path):
    out, unmatched = _cli_fixture(tmp_path)
    good = tmp_path / "good.md"
    good.write_text("66.7% de caras emparejadas.\n", encoding="utf-8")
    assert chk.main(["--fidelity-csv", str(out),
                     "--unmatched-csv", str(unmatched),
                     "--note", str(good)]) == 0
    bad = tmp_path / "bad.md"
    bad.write_text("99.9% de caras emparejadas.\n", encoding="utf-8")
    assert chk.main(["--fidelity-csv", str(out),
                     "--unmatched-csv", str(unmatched),
                     "--note", str(bad)]) == 1


def test_checker_selftest_passes():
    assert chk.run_selftest() == []
