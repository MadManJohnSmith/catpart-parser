"""cp-10: CATIA TR-1700 fidelity matcher, CI-safe.

No ``w9-sub`` snapshot and no ``oracle_solids.jsonl`` are needed: the
positive/negative battery is synthetic, and the CLI round trip uses a
tiny in-tmp oracle JSONL + exported STEP + join CSV.
"""

from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
sys.path.insert(0, str(TRIAGE))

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


def test_selftest():
    assert sof.selftest() == 0


@pytest.mark.parametrize("a,b,label", [
    (sof.plane((1, 2, 3), (0, 0, 1)), sof.plane((1, 2, 3), (0, 0, 1)),
     "plane"),
    (sof.cylinder((1, 2, 3), (0, 0, 1), 4.0),
     sof.cylinder((1, 2, 3), (0, 0, 1), 4.0), "cylinder"),
    (sof.cone((1, 2, 3), (0, 0, 1), 4.0, 0.5),
     sof.cone((1, 2, 3), (0, 0, 1), 4.0, 0.5), "cone"),
    (sof.sphere((1, 2, 3), 7.0), sof.sphere((1, 2, 3), 7.0), "sphere"),
    (sof.torus((1, 2, 3), (0, 1, 0), 10.0, 2.0),
     sof.torus((1, 2, 3), (0, 1, 0), 10.0, 2.0), "torus"),
    (sof.bspline(2, 2, [0, 0, 1, 1], [0, 0, 1, 1], [3, 1], [3, 1],
                 [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)]),
     sof.bspline(2, 2, [0, 0, 1, 1], [0, 0, 1, 1], [3, 1], [3, 1],
                 [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)]), "bspline"),
])
def test_positive_surface_types(a, b, label):
    diff = sof.compare_surfaces(a, b)
    assert diff.same_type, label
    assert diff.angle <= sof.STANDARD.angle, (label, diff)
    assert diff.distance <= sof.STANDARD.distance, (label, diff)
    assert sof.match_faces([b], [a], sof.STANDARD).strict == 1, label


def test_rigid_transform_plus_scale_1000():
    t = sof.Transform(sof.rotation_deg("z", 90.0), (100.0, -250.0, 30.0),
                      1000.0, "selftest")
    raw_cube = sof._cube_faces((0.0, 0.0, 0.0), (0.002, 0.002, 0.002))
    our_cube = sof._cube_faces((98.0, -250.0, 30.0),
                               (100.0, -248.0, 32.0))
    placed = [sof.transform_surface(f, t) for f in raw_cube]
    assert sof.match_faces(our_cube, placed, sof.STANDARD).strict == 6
    # without the transform the same faces do not match: it is doing the work
    assert sof.match_faces(our_cube, raw_cube, sof.STANDARD).strict == 0


def test_half_cylinder_equivalence_differs_from_strict():
    full = sof.cylinder((0, 0, 0), (0, 0, 1), 5.0, full_360=True)
    half_a = sof.cylinder((0, 0, 0), (0, 0, 1), 5.0)
    half_b = sof.cylinder((0, 0, 0), (0, 0, 1), 5.0)
    fm = sof.match_faces([full], [half_a, half_b], sof.STANDARD,
                         halfcyl=True)
    assert fm.strict == 1
    assert fm.equiv == 2
    assert fm.equiv - fm.strict == 1
    # a non-co-cylindrical pair earns no extra credit
    other = sof.cylinder((0, 0, 0), (0, 0, 1), 6.0)
    fm_bad = sof.match_faces([full], [half_a, other], sof.STANDARD,
                             halfcyl=True)
    assert fm_bad.equiv == fm_bad.strict == 1


@pytest.mark.parametrize("a,b,field", [
    (sof.plane((0, 0, 0), (math.sin(1e-2), math.cos(1e-2), 0.0)),
     sof.plane((0, 0, 0), (0, 1, 0)), "angle"),
    (sof.cylinder((0, 0, 0), (0, 0, 1), 5.05),
     sof.cylinder((0, 0, 0), (0, 0, 1), 5.0), "distance"),
    (sof.plane((0, 0, 0), (0, 0, 1)),
     sof.cylinder((0, 0, 0), (0, 0, 1), 5.0), "type"),
])
def test_negative_discriminants(a, b, field):
    diff = sof.compare_surfaces(a, b)
    if field == "type":
        assert not diff.same_type
    elif field == "angle":
        assert diff.angle > sof.STANDARD.angle
    else:
        assert diff.distance > sof.STANDARD.distance
    assert not sof._within(diff, sof.STANDARD)
    assert sof.match_faces([b], [a], sof.STANDARD).strict == 0


@pytest.mark.parametrize("pcts,expected", [
    ([51.0] * 4 + [0.0] * 5, False),
    ([51.0] * 5 + [0.0] * 4, True),
    ([50.0] * 5 + [51.0] * 4, False),
    ([50.0] * 9, False),
    ([50.1] * 5 + [0.0] * 4, True),
    ([80.0, 70.0, 60.0, 55.0, 51.0, 10.0, 0.0, 0.0, 0.0], True),
])
def test_issue_83_verdict(pcts, expected):
    assert sof.issue_83_verdict(pcts) is expected


def test_step_transform_scales_and_local_frame():
    scaled = sof.step_transform("MD-swbd-panel-0A1w")
    assert scaled.scale == 1000.0
    assert scaled.label.startswith("w9_scale_1000")
    unit = sof.step_transform("VM-vela-Mast")
    assert unit.scale == 1.0
    local = sof.step_transform("BW-section-bow")
    assert local.scale == 1.0
    assert local.label == "local_frame"


def test_parse_exported_step(tmp_path):
    path = tmp_path / "Widget.stp"
    path.write_text(CUBE_STEP, encoding="utf-8")
    solids = sof.parse_exported_step(path)
    assert len(solids) == 1
    assert solids[0].product_name == "Widget"
    assert {f.entity for f in solids[0].faces} == {"PLANE"}
    assert len(solids[0].faces) == 2
    # AXIS2_PLACEMENT_3D is (name, location, axis, ref): a swapped parse
    # would read the origin from the DIRECTION and the normal from the point.
    got = {(tuple(f.params["origin"]), tuple(f.params["normal"]))
           for f in solids[0].faces}
    assert got == {
        ((3.0, -2.0, 5.0), (0.0, 1.0, 0.0)),
        ((10.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    }, got


def test_parse_exported_step_axis2_standard_order(tmp_path):
    """Verbatim real-style sequence: the point comes before the directions."""
    step = """ISO-10303-21;
HEADER;
ENDSEC;
DATA;
#12=CARTESIAN_POINT('',(12.5,-3.25,7.75));
#13=DIRECTION('',(0.0,1.0,0.0));
#14=DIRECTION('',(1.0,0.0,0.0));
#15=AXIS2_PLACEMENT_3D('',#12,#13,#14);
#16=PLANE('',#15);
#20=EDGE_LOOP('',());
#21=FACE_OUTER_BOUND('',#20,.T.);
#30=MANIFOLD_SOLID_BREP('real-style',#31);
#31=CLOSED_SHELL('',(#32));
#32=ADVANCED_FACE('',(#21),#16,.T.);
ENDSEC;
END-ISO-10303-21;
"""
    path = tmp_path / "real-style.stp"
    path.write_text(step, encoding="utf-8")
    solids = sof.parse_exported_step(path)
    assert len(solids) == 1, solids
    face = solids[0].faces[0]
    assert face.entity == "PLANE"
    assert tuple(face.params["origin"]) == (12.5, -3.25, 7.75)
    assert tuple(face.params["normal"]) == (0.0, 1.0, 0.0)


# ---------------------------------------------------------------------------
# CATPart -> STEP assignment
# ---------------------------------------------------------------------------

def _solid(stem: str, product: str = "") -> sof.Solid:
    return sof.Solid(stem, 1, "s", product, [])


def test_assign_shared_products_to_all_owning_steps():
    oracle_by_step = {
        "STEP-A": [_solid("STEP-A", "SharedProd")],
        "STEP-B": [_solid("STEP-B", "SharedProd")],
        "STEP-C": [_solid("STEP-C", "SharedProd")],
    }
    join_rows = [
        {"step_file": "STEP-A", "product_name": "SharedProd",
         "catpart_stem": "Shared-YL;Shared-YR"},
        {"step_file": "STEP-B", "product_name": "SharedProd",
         "catpart_stem": "Shared-YL;Shared-YR"},
        {"step_file": "STEP-C", "product_name": "SharedProd",
         "catpart_stem": "Shared-YL;Shared-YR"},
        {"step_file": "STEP-A", "product_name": "SoloProd",
         "catpart_stem": "Solo"},
        {"step_file": "STEP-B", "product_name": "SuffixProd",
         "catpart_stem": "Suffix"},
        {"step_file": "STEP-C", "product_name": "OtherProd",
         "catpart_stem": "Base-YL"},
    ]
    exported = [
        _solid("Shared-YL", "SharedProd"),
        _solid("Shared-YR", "SharedProd"),
        _solid("Solo", "SoloProd"),
        _solid("Suffix-G", "SuffixProd"),   # CATIA suffix absent from the join
        _solid("Base", "OtherProd"),        # join carries the -YL suffix
        _solid("STEP-B", "whatever"),       # explicit stem override
        _solid("Orphan", "NoSuchProduct"),
    ]
    assigned = sof._assign_step_files(exported, oracle_by_step, join_rows)
    names = {step: [s.step_file for s in solids]
             for step, solids in assigned.items()}
    assert names["STEP-A"] == ["Shared-YL", "Shared-YR", "Solo"]
    assert names["STEP-B"] == ["Shared-YL", "Shared-YR", "Suffix-G", "STEP-B"]
    assert names["STEP-C"] == ["Shared-YL", "Shared-YR", "Base"]
    assert "Orphan" not in {n for names_ in names.values() for n in names_}


def test_cli_end_to_end(tmp_path):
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
            # same frame as the exported STEP: the matcher compares in the
            # export frame, the JOIN_SCALES 1000 only labels the row
            "faces": [
                {"entity": "PLANE", "origin": [3.0, -2.0, 5.0],
                 "normal": [0.0, 1.0, 0.0]},
                {"entity": "PLANE", "origin": [10.0, 0.0, 0.0],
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
                 "radius": 1.0},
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
    with out_csv.open(newline="", encoding="utf-8") as fh:
        out = list(csv.DictReader(fh))
    assert len(out) == 2
    row, total = out[0], out[1]
    assert row["step_file"] == step
    assert row["frame"].startswith("w9_scale_1000")
    assert int(row["matched_strict_1to1"]) == 2
    assert int(row["matched_halfcyl_equiv"]) == 2
    assert int(row["n_solids_paired"]) == 1
    assert int(row["n_solids_complete_strict"]) == 1
    assert float(row["pct_faces_strict"]) == pytest.approx(2 / 3 * 100)
    assert total["step_file"] == "TOTAL"
    assert int(total["matched_strict_1to1"]) == 2
    with unmatched_csv.open(newline="", encoding="utf-8") as fh:
        unmatched = list(csv.DictReader(fh))
    assert [u["unmatched_reason"] for u in unmatched] == [
        "missing_solid_export"
    ]
    assert unmatched[0]["solid_eid"] == "2"
