"""Corpus-free tests for the spec-tree graph probe (dyn-20).

The probe (``scripts/triage/spec_tree_graph.py``) resolves the CATIA
parametric record tokens into definition/reference roles and measures the
feature dependency graph.  These tests pin the parts the evidence note
rests on, from synthetic bytes only (no corpus access):

- the framing law and the layout classifier (dictionary vs interleaved);
- the ``80 <u16 object> <u16 attr>`` pointer token, the repeated-attribute
  filter and the ``e8 <u16 class> 01`` class token;
- the definition/reference split (first occurrence at a name end defines,
  later occurrences reference) and the owner-attribution window;
- the ``32 <u32>`` name-dictionary reference;
- the graph metrics (one parent, multi-parent, cycle), the instance-suffix
  order and the literal acceptance test.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import check_spec_tree_csvs as checker  # noqa: E402
import spec_tree_graph as probe  # noqa: E402


def _names(data):
    return list(probe.framed_names(data))


# --------------------------------------------------------------------------
# framing and layout


def test_framing_anchors():
    data = (
        b"\x00\x07Sketch"
        b"\x05Pad1"
        b"\x09Sketch.1"
        b"\x0bEdgeFillet"
    )
    names = [text for _offset, _length, text in _names(data)]
    assert names == ["Sketch", "Pad1", "Sketch.1", "EdgeFillet"]


def test_framing_rejects_run_past_the_promise():
    # The length byte promises 6 bytes but the run continues: rejected.
    data = b"\x07SketchX"
    assert _names(data) == []


def test_layout_class():
    table = b"\x07Sketch\x06Pad.1\x09Sketch.1"
    assert probe.layout_class(probe.adjacency_fraction(_names(table))) == "table"
    interleaved = b"\x07Sketch" + b"\x00" * 40 + b"\x06Pad.1"
    fraction = probe.adjacency_fraction(_names(interleaved))
    assert probe.layout_class(fraction) == "interleaved"
    assert probe.layout_class(0.35) == "mixed"


# --------------------------------------------------------------------------
# tokens


def test_pointer_occurrences_and_class_records():
    data = bytes.fromhex("80 34 30 00 00 e8 e0 07 01 80 d1 4a 83 7c")
    assert probe.pointer_occurrences(data) == [
        (0, 0x3034, 0x0000),
        (9, 0x4AD1, 0x7C83),
    ]
    assert probe.class_records(data) == [(5, 0x07E0)]


def test_frequent_attrs_keeps_repeated_suffixes():
    data = bytes.fromhex(
        "80 01 00 07 7c 80 02 00 07 7c 80 03 00 07 7c 80 04 00 99 99"
    )
    attrs = probe.frequent_attrs(probe.pointer_occurrences(data), min_count=3)
    assert attrs == {0x7C07}


def test_name_index_refs_bounded_by_name_count():
    data = bytes.fromhex("32 05 00 00 00 32 63 00 00 00")
    assert probe.name_index_refs(data, 10) == [(0, 5)]
    assert probe.name_index_refs(data, 200) == [(0, 5), (5, 99)]


# --------------------------------------------------------------------------
# definition / reference roles


def _pointer_bytes(object_id, attr):
    return (
        b"\x80"
        + object_id.to_bytes(2, "little")
        + attr.to_bytes(2, "little")
    )


def test_resolve_roles_definition_then_reference():
    attr = 0x7C83
    data = (
        b"\x07Sketch"
        + _pointer_bytes(0x4AD1, attr)  # definition at the name end
        + b"\x09Element1"  # a later name
        + _pointer_bytes(0x4AD1, attr)  # reference
    )
    names = _names(data)
    pointers = probe.pointer_occurrences(data)
    defs, refs = probe.resolve_roles(pointers, names, {attr})
    assert defs == {0x4AD1: ("Sketch", 7)}
    assert [(offset, oid, a) for offset, oid, a in refs] == [(21, 0x4AD1, attr)]


def test_resolve_roles_ignores_one_off_suffix():
    data = b"\x07Sketch" + _pointer_bytes(0x1234, 0xBEEF)
    names = _names(data)
    defs, refs = probe.resolve_roles(
        probe.pointer_occurrences(data), names, {0x7C83}
    )
    assert defs == {}
    assert refs == []


def test_owner_index_window():
    names = _names(b"\x07Sketch" + b"\x00" * 100 + b"\x06Pad.1")
    ends = probe.name_ends(names)
    assert probe.owner_index(9, ends, window=64) == 0
    assert probe.owner_index(90, ends, window=64) == -1


def test_build_edges_attributes_referrer():
    attr = 0x7C83
    data = (
        b"\x07Sketch"
        + _pointer_bytes(0x4AD1, attr)
        + b"\x09Element1"
        + _pointer_bytes(0x4AD1, attr)
    )
    names = _names(data)
    pointers = probe.pointer_occurrences(data)
    defs, refs = probe.resolve_roles(pointers, names, {attr})
    assert probe.build_edges(refs, defs, names) == [("Element1", "Sketch", attr)]


# --------------------------------------------------------------------------
# graph metrics and order


def test_graph_metrics_chain_one_parent():
    edges = [("Sketch.1", "Pad.1", 1), ("Pad.1", "Pocket.1", 1)]
    metrics = probe.graph_metrics(
        edges, ["Sketch.1", "Pad.1", "Pocket.1"]
    )
    assert metrics["feature_edges"] == 2
    assert metrics["nodes_with_parent"] == 2
    assert metrics["nodes_one_parent"] == 2
    assert metrics["nodes_multi_parent"] == 0
    assert metrics["cyclic"] is False


def test_graph_metrics_multi_parent_and_cycle():
    edges = [
        ("Sketch.1", "Pad.1", 1),
        ("Sketch.2", "Pad.1", 1),  # two parents for Pad.1
        ("Pad.1", "Sketch.1", 1),  # closes a cycle
    ]
    metrics = probe.graph_metrics(edges, ["Sketch.1", "Sketch.2", "Pad.1"])
    assert metrics["nodes_multi_parent"] == 1
    assert metrics["cyclic"] is True


def test_suffix_order_and_match():
    names = _names(b"\x06Pad.2\x09Sketch.1\x06Pad.1")
    sequences = probe.suffix_order(names)
    assert sequences == {"Pad": [2, 1]}
    # the old no-dot instance form counts in the same sequence
    assert probe.suffix_order(_names(b"\x05Pad1\x06Pad.2")) == {"Pad": [1, 2]}
    comparable, matching = probe.order_match(sequences)
    assert (comparable, matching) == (1, 0)
    good = probe.suffix_order(_names(b"\x06Pad.1\x06Pad.2"))
    assert probe.order_match(good) == (1, 1)


def test_definition_order():
    names = _names(b"\x06Pad.1\x09Sketch.1")
    defs = {0x20: ("Sketch.1", 7), 0x10: ("Pad.1", 0)}
    assert probe.definition_order(names, defs) == ["Pad.1", "Sketch.1"]


def test_acceptance_is_literal():
    ok = {
        "cyclic": False,
        "nodes_multi_parent": 0,
        "nodes_one_parent": 3,
    }
    assert probe.acceptance(ok, 3, 1, 1) is True
    # one instance without a parent: the literal test fails
    assert probe.acceptance(ok, 4, 1, 1) is False
    # a comparable sequence in the wrong order fails
    assert probe.acceptance(ok, 3, 1, 0) is False
    # a cycle fails
    assert (
        probe.acceptance({**ok, "cyclic": True}, 3, 1, 1) is False
    )


# --------------------------------------------------------------------------
# CSV family check


def test_graph_csvs_parse_at_header_width():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "spec-tree-graph-files.csv"
        path.write_text("a,b\n1,2\n", encoding="utf-8")
        assert checker.check_file(path) is None
        path.write_text("a,b\n1,2,3\n", encoding="utf-8")
        assert checker.check_file(path) == 2
