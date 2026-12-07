"""Corpus-free tests for the product-side spec-tree vocabulary probe (dyn-22).

The probe (``scripts/triage/spec_tree_product_vocab.py``) joins the framed
``.CATProduct`` names to the committed instance walk.  These tests pin the
parts the evidence note rests on, from synthetic bytes only (no corpus
access):

- the constraint-type vocabulary (canonical prefixes, not substrings);
- the name-family classifier;
- the dev-split manifest filter (held-out rows are rejected before any path
  is built);
- the candidate id-token extraction (``e8``/``e9`` refined forms and the
  ``[A-P]`` nibble ids);
- the offset-distance plausibility helpers;
- one end-to-end ``scan_product`` on a synthetic product with two placed
  instances, a constraint and an ``Offset`` carrying an ``e6`` f64 equal to
  the instance distance.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import catpart.fixtures_assembly as fa  # noqa: E402
import spec_tree_product_vocab as probe  # noqa: E402


def _framed(text: str) -> bytes:
    raw = text.encode("ascii")
    return bytes([len(raw) + 1]) + raw


# --------------------------------------------------------------------------
# families and manifest scope


def test_constraint_type():
    assert probe.constraint_type("Coincidence.2") == "coincidence"
    assert probe.constraint_type("Cx_Coincidence.6") == "coincidence"
    assert probe.constraint_type("Offset.103") == "offset"
    assert probe.constraint_type("Offset") == "offset"
    assert probe.constraint_type("Fix.75") == "fix"
    assert probe.constraint_type("Fixe.1") == "fix"
    assert probe.constraint_type("Surface contact.1") == "contact"
    assert probe.constraint_type("Cx_CATAsmSurfContactType.68") == "contact"
    assert probe.constraint_type("Angle.3") == "angle"
    # a substring of a parameter name is not a constraint prefix
    assert probe.constraint_type("viewAngle") == ""
    assert probe.constraint_type("AnnAngle") == ""
    assert probe.constraint_type("matrix") == ""


def test_name_family():
    assert probe.name_family("_InstanceName") == "instance-token"
    assert probe.name_family("_PartNumber") == "instance-token"
    assert probe.name_family("_Position") == "transform"
    assert probe.name_family("matrix") == "transform"
    assert probe.name_family("Coincidence.2") == "constraint:coincidence"
    assert probe.name_family("CATCatalogManager") == "class"
    assert probe.name_family("_Connectors") == "attribute"
    assert probe.name_family("whatever") == "other"


def test_select_dev_products_filters_split_and_kind():
    rows = [
        {"split": "dev", "kind": "product", "path": "a"},
        {"split": "heldout-v2", "kind": "product", "path": "b"},
        {"split": "dev", "kind": "part", "path": "c"},
    ]
    assert probe.select_dev_products(rows) == [rows[0]]


def test_classify_declared():
    walk = {"Widget.1"}
    assert probe.classify_declared("Widget.1", walk) == "resolved"
    assert probe.classify_declared("Coincidence.3", walk) == "unresolved:constraint-name"
    assert probe.classify_declared("_Position", walk) == "unresolved:token-value"
    assert probe.classify_declared("11", walk) == "unresolved:token-value"
    assert probe.classify_declared("ac2_1", walk) == "unresolved:not-enumerated"


# --------------------------------------------------------------------------
# ids and distances


def test_extract_ids():
    data = b"\xe8\x34\x12\x01" b"\xe9\x56\x34\x04\x01" b"ABCDEFGHIJKLMNOPABCD"
    ids = probe.extract_ids(data)
    assert [kind for kind, _value, _pos in ids] == ["e8", "e9", "ap"]
    assert ids[0][1] == "0x1234"
    assert ids[1][1] == "0x3456"
    assert ids[2][1] == "ABCDEFGHIJKLMNOPABCD"
    assert ids[0][2] == 0


def test_nearest_name_bounded():
    names = [(10, 7, "Alpha"), (100, 7, "Beta")]
    assert probe.nearest_name(names, 12) == "Alpha"
    assert probe.nearest_name(names, 40) == "Alpha"
    assert probe.nearest_name(names, 60) == "Beta"
    assert probe.nearest_name(names, 90) == "Beta"
    assert probe.nearest_name(names, 10_000) is None


def test_pairwise_distances_and_match():
    transforms = [
        [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
        [3.0, 4.0, 0.0, 1.0, 0.0, 0.0, 0.0],
        [3.0, 4.0, 0.0, 1.0, 0.0, 0.0, 0.0],
    ]
    distances = probe.pairwise_distances(transforms)
    assert distances == [5.0]
    assert probe.match_distance(5.0, distances) == (5.0, 0.0)
    assert probe.match_distance(-5.0, distances)[0] == 5.0
    assert probe.match_distance(6.0, distances) is None
    assert probe.pairwise_distances(
        [[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]] * 2
    ) == []


# --------------------------------------------------------------------------
# end-to-end scan of a synthetic product


def _synthetic_product() -> bytes:
    pool_items = [
        "ASMPRODUCT",
        "Asm",
        "_Component",
        "Widget",
        "_InstanceName",
        "Widget.1",
        "_Position",
        "_Component",
        "Bracket",
        "_InstanceName",
        "Bracket.1",
        "_Position",
        "Fix.2",
        "IsRoot",
    ]
    payload = fa.encode_structure_pool_record(
        b"".join(fa.encode_short_item(item) for item in pool_items)
    )
    # two 129-byte transform records -> sequential_1to1, distance 5.0
    payload += fa.encode_129b_transform_record(
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), object_id=1
    )
    payload += fa.encode_129b_transform_record(
        (3.0, 4.0, 0.0), (1.0, 0.0, 0.0, 0.0), object_id=2
    )
    # a shared e8 id owned by an instance name and by a constraint name
    payload += _framed("Widget.1") + b"\xe8\x34\x12\x01"
    payload += _framed("Coincidence.1") + b"\xe8\x34\x12\x01"
    payload += b"\xe9\x56\x34\x04\x01"
    payload += b"ABCDEFGHIJKLMNOPABCD" + _framed("Offset")
    payload += b"\xe6" + struct.pack("<d", 5.0)
    return fa.build_catfile(payload=payload, identity_name2="Asm")


def test_scan_product_end_to_end():
    data = _synthetic_product()
    row = {
        "sha16": "0123456789abcdef",
        "path": "synthetic/Asm.CATProduct",
        "repo": "synthetic",
        "detected_version": "V5R26",
    }
    summary, instances, constraints, ids, offsets = probe.scan_product(data, row)

    assert summary["pool_form"] == "framed"
    assert summary["walk_total"] == 2
    assert summary["placed"] == 2
    assert summary["declared_instance_names"] == 2
    assert summary["resolved_instance_names"] == 2
    assert summary["unresolved_instance_names"] == 0
    assert summary["instance_resolution"] == "all-resolved"
    assert "fix:1" in summary["constraint_counts"]

    verdicts = {r["instance_name"]: r["classification"] for r in instances}
    assert verdicts["Widget.1"] == "resolved"
    assert verdicts["Bracket.1"] == "resolved"

    assert any(r["constraint_name"] == "Coincidence.1" for r in constraints)
    assert any(r["constraint_name"] == "Offset" for r in constraints)

    shared = [r for r in ids if r["shared_instance_constraint"] == "yes"]
    assert any(
        r["id_kind"] == "e8" and r["id_value"] == "0x1234" for r in shared
    )

    offset = [r for r in offsets if r["offset_name"] == "Offset"][0]
    assert offset["n_placement_distances"] == 1
    assert float(offset["e6_value"]) == 5.0
    assert offset["verdict"] == "e6-matches-distance"
