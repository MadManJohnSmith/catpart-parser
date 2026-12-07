"""Corpus-free tests for the spec-tree forensics probe (dyn-14).

The probe (``scripts/triage/spec_tree_forensics.py``) measures the records
around the length-framed CATIA parametric names.  These tests pin the parts
the evidence note rests on, from synthetic bytes only (no corpus access):

- the framing law ``L = strlen + 1`` with the maximal-run rejection and the
  pinned anchors (``00 07 SKETCH``-style, ``05 Pad1``, ``0b EdgeFillet``,
  ``fe 12 EdgeFillet_Radius``);
- the name-family classifier;
- the ``e6 <f64le>`` value site: accepted little-endian, rejected as
  big-endian, bounded by the next name;
- context alignment: invariant prefix extraction and the file-edge skip;
- the id-token collision baseline and the refined ``e8 <u16> 01`` /
  ``e9 <u16> 04 01`` co-reference grouping;
- CSV union-header writing and the bbox plausibility verdict.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import spec_tree_forensics as probe  # noqa: E402
import check_spec_tree_csvs as checker  # noqa: E402


# --------------------------------------------------------------------------
# framing


def test_framing_anchors():
    data = (
        b"\x00\x07Sketch"
        b"\x05Pad1"
        b"\x09Sketch.1"
        b"\x0bEdgeFillet"
        b"\xfe\x12EdgeFillet_Radius"
    )
    found = [(offset, length, run) for offset, length, run in probe.framed_names(data)]
    assert [run for _o, _l, run in found] == [
        b"Sketch",
        b"Pad1",
        b"Sketch.1",
        b"EdgeFillet",
        b"EdgeFillet_Radius",
    ]
    assert [length for _o, length, _r in found] == [7, 5, 9, 11, 18]


def test_framing_rejects_run_past_promise():
    # L = 7 promises 6 bytes but the maximal run is 7 ("SketchX"): reject.
    assert list(probe.framed_names(b"\x07SketchX")) == []
    # A run that stops at a non-charset byte is accepted.
    assert [r for _o, _l, r in probe.framed_names(b"\x07Sketch!")] == [b"Sketch"]


def test_framing_length_bounds():
    assert list(probe.framed_names(b"\x03abc")) == []
    long_name = b"A" * 41
    assert list(probe.framed_names(bytes((42,)) + long_name)) == []
    ok_name = b"A" * 39
    assert [r for _o, _l, r in probe.framed_names(bytes((40,)) + ok_name)] == [
        ok_name
    ]


def test_framing_charset():
    # '-' and '.' are measured name characters (xy-plane, Sketch.1).
    assert [r for _o, _l, r in probe.framed_names(b"\x09xy-plane")] == [b"xy-plane"]
    # A space is not: the run ends, so the promise fails.
    assert list(probe.framed_names(b"\x09xy plane")) == []


# --------------------------------------------------------------------------
# classification


def test_classify_name():
    assert probe.classify_name(b"Pad.1") == "feature:Pad"
    assert probe.classify_name(b"Sketch") == "feature:Sketch"
    assert probe.classify_name(b"EdgeFillet7") == "feature:EdgeFillet"
    assert probe.classify_name(b"_Connectors") == "attribute"
    assert probe.classify_name(b"CATCatalogManager") == "class"
    assert probe.classify_name(b"EdgeFillet_Radius") == "other"
    assert probe.classify_name(b"viewAngle") == "other"


# --------------------------------------------------------------------------
# value sites


def _value_blob(value: float, endian: str = "<") -> bytes:
    return b"\x80\x34\x12\x00\x00\xe8\x56\x07\x01\xe6" + struct.pack(
        endian + "d", value
    )


def test_find_value_little_endian():
    blob = _value_blob(2.5)
    tag, delta, value = probe.find_value(blob, 0)
    assert tag == 9
    assert delta == 9
    assert value == 2.5


def test_find_value_rejects_big_endian():
    blob = _value_blob(2.5, endian=">")
    assert probe.find_value(blob, 0) is None


def test_find_value_respects_next_name_limit():
    blob = _value_blob(2.5)
    assert probe.find_value(blob, 0, limit=9) is None
    assert probe.find_value(blob, 0, limit=10) is not None


def test_find_value_skips_implausible_tag():
    # first e6 payload is tiny (not plausible), the second is 4.0
    blob = (
        b"\xe6"
        + struct.pack("<d", 1e-320)
        + b"\x00\x00\xe6"
        + struct.pack("<d", 4.0)
    )
    tag, _delta, value = probe.find_value(blob, 0)
    assert tag == 11
    assert value == 4.0


# --------------------------------------------------------------------------
# context alignment


def test_align_invariant_prefix():
    align = probe.Align(-8, 0)
    pad = b"\x00" * 8
    for index in range(50):
        data = pad + b"AB" + bytes((index,)) + b"CDEF" + b"!"
        # anchor = position of '!', prefix bytes at -4..-1 are C D E F;
        # the walk skips the framing byte at -1 (F) and returns C D E
        align.add(data, len(data) - 1)
    assert align.n == 50
    assert align.invariant_prefix() == b"CDE"
    assert align.modal(-1) == (ord("F"), 1.0)
    assert align.modal(-5)[1] < 0.1


def test_align_skips_file_edges():
    align = probe.Align(-8, 0)
    assert align.add(b"\x00" * 4, 4) is False
    assert align.n == 0
    assert align.invariant_prefix() == b""


# --------------------------------------------------------------------------
# ids


def test_birthday_expected():
    assert probe.birthday_expected(1) == 0
    assert probe.birthday_expected(2) == 1 / 65536
    expected = 107 * 106 / (2 * 65536)
    assert abs(probe.birthday_expected(107) - expected) < 1e-12


def test_id_groups_refined_tokens():
    data = (
        b"\x0bFeatureOne"
        b"\xe8\x34\x12\x01\xe9\x34\x12\x04\x01"
        b"\x0bFeatureTwo"
        b"\xe8\x34\x12\x01\xe8\x78\x56\x01"
    )
    names = list(probe.framed_names(data))
    groups = probe.id_groups(data, names)
    assert groups[0x1234] == [("e8", "FeatureOne"), ("e9", "FeatureOne"), ("e8", "FeatureTwo")]
    assert groups[0x5678] == [("e8", "FeatureTwo")]


def test_id_groups_window_bounded():
    # the id token sits after a second name: it belongs to the second name
    data = b"\x0bFeatureOne\x0bFeatureTwo" + b"\xe8\x34\x12\x01"
    names = list(probe.framed_names(data))
    groups = probe.id_groups(data, names)
    assert groups[0x1234] == [("e8", "FeatureTwo")]


# --------------------------------------------------------------------------
# output helpers


def test_csv_write_unions_headers(tmp_path):
    path = tmp_path / "rows.csv"
    probe.csv_write(
        str(path),
        [{"a": 1, "b": 2}, {"a": 3, "c": 4}],
    )
    text = path.read_text()
    assert text.splitlines()[0] == "a,b,c"
    assert text.splitlines()[1] == "1,2,"
    assert text.splitlines()[2] == "3,,4"


def test_bbox_verdict():
    assert probe.bbox_verdict("Pad_Length", 12.0, 50.0) == "yes"
    assert probe.bbox_verdict("Pad_Length", 60.0, 50.0) == "no"
    assert probe.bbox_verdict("EdgeFillet_Radius", 0.5, 50.0) == "yes"
    assert probe.bbox_verdict("EdgeFillet_Radius", 500.0, 50.0) == "no"
    assert probe.bbox_verdict("Chamfer_Angle", 45.0, 50.0) == "yes"
    assert probe.bbox_verdict("Chamfer_Angle", 400.0, 50.0) == "no"
    assert probe.bbox_verdict("matrix", 1.0, 50.0) == ""
    assert probe.bbox_verdict("Pad_Length", 1.0, None) == ""


def test_prefix_family():
    assert probe._prefix_family(bytes.fromhex("8055700000e8c00701")) == "80"
    assert probe._prefix_family(bytes.fromhex("81e9f407040184")) == "81e9"
    assert probe._prefix_family(bytes.fromhex("deadbeef")) == "other"


def test_same_values_tolerance():
    assert probe._same_values((13.499994, 2.0), (13.500005, 2.0))
    assert not probe._same_values((13.5,), (14.5,))
    assert not probe._same_values((1.0, 2.0), (1.0,))
    assert probe._same_values((2.0, 1.0), (1.0, 2.0))


def test_csv_checker_detects_width_shift(tmp_path):
    good = tmp_path / "spec-tree-good.csv"
    good.write_text("a,b\n1,2\n")
    bad = tmp_path / "spec-tree-bad.csv"
    bad.write_text("a,b\n1,2,3\n")
    assert checker.check_file(str(good)) is None
    assert checker.check_file(str(bad)) == 2
    assert checker.main(["--dir", str(tmp_path)]) == 1
    bad.unlink()
    assert checker.main(["--dir", str(tmp_path)]) == 0
