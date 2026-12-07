"""Corpus-free tests for the constraint-targets probe and its CSV checker.

The probe (``scripts/triage/constraint_targets.py``) decodes the operand
candidates of assembly constraints.  These tests pin the parts the evidence
note rests on, from synthetic data only (no corpus access):

- the ``[A-P]`` nibble decoder and the ``MZ<doc>.S.<shape>.<version>``
  geometry-reference parser;
- the operand path form (with its trailing ``!``);
- the dev-split manifest filter (held-out rows are rejected before any path
  is built);
- every rule of ``check_constraint_targets_csvs.py`` on synthetic rows:
  headers, arithmetic, vocabularies, uniqueness, dev-split shas and the
  per-constraint <-> offset join.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import check_constraint_targets_csvs as checker  # noqa: E402
import constraint_targets as probe  # noqa: E402


def _nibbles(raw: bytes) -> str:
    """Encode bytes as a ``[A-P]`` nibble string (A=0 .. P=15)."""
    return "".join(chr(65 + (byte >> 4)) + chr(65 + (byte & 15)) for byte in raw)


def _mz_id(body: str, lead: int = 241) -> str:
    return _nibbles(lead.to_bytes(4, "little") + body.encode("latin-1"))


# --------------------------------------------------------------------------
# operand decoding


def test_decode_nibbles():
    assert probe.decode_nibbles("AB") == b"\x01"
    assert probe.decode_nibbles("BA") == b"\x10"
    assert probe.decode_nibbles("ABCD") == b"\x01\x23"
    # an odd trailing nibble is ignored, never a crash
    assert probe.decode_nibbles("ABC") == b"\x01"


def test_parse_mz():
    body = "MZ10G44074A11.S.25.2(E,EB(E,119,0(E,133,3)))0."
    mz = probe.parse_mz(_mz_id(body))
    assert mz is not None
    assert mz["lead"] == 241
    assert mz["doc"] == "10G44074A11"
    assert mz["shape"] == 25
    assert mz["version"] == 2
    assert probe.parse_mz(_mz_id("not-an-mz-body"))["doc"] == ""
    assert probe.parse_mz("AB") is None


def test_path_form():
    mz = _mz_id("MZ10G44074A11.S.9.1(E,5C,0)")
    text = (
        "CtorToProd:Product!ProdToRep:Shape 1!RepToShape:Shape!"
        f"Geometry:{mz}!"
    )
    parsed = probe.path_mz(text)
    assert parsed is not None
    components, mz_value = parsed
    assert components == ("Product", "Shape 1", "Shape")
    assert mz_value["doc"] == "10G44074A11"
    assert mz_value["shape"] == 9
    # the trailing '!' is optional
    assert probe.path_mz(text[:-1]) is not None
    assert probe.path_mz("not a path") is None


# --------------------------------------------------------------------------
# manifest scope


def test_select_dev_products_rejects_held_out():
    rows = [
        {"split": "dev", "kind": "product", "sha256": "a" * 64},
        {"split": "heldout-v1", "kind": "product", "sha256": "b" * 64},
        {"split": "heldout-v2", "kind": "product", "sha256": "c" * 64},
        {"split": "dev", "kind": "part", "sha256": "d" * 64},
    ]
    kept = probe.select_dev_products(rows)
    assert [row["sha256"][:1] for row in kept] == ["a"]


# --------------------------------------------------------------------------
# checker fixtures


DEV_SHA = "0123456789abcdef"
HELD_SHA = "fedcba9876543210"


def _manifest(tmp_path):
    path = tmp_path / "manifest.csv"
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["sha256", "kind", "split"])
        writer.writerow([DEV_SHA + "0" * 48, "product", "dev"])
        writer.writerow([HELD_SHA + "0" * 48, "product", "heldout-v1"])
    return path


def _per_constraint_row(**overrides):
    row = {field: "" for field in checker.PER_CONSTRAINT_FIELDS}
    row.update({
        "sha16": DEV_SHA,
        "path": "model/Product1.CATProduct",
        "constraint_name": "Coincidence.2",
        "constraint_type": "coincidence",
        "pool_index": "7",
        "pool_items": "40",
        "paths_before": "2",
        "operand1_id": "3",
        "operand1_doc": "DOC1",
        "operand1_shape": "10",
        "operand1_lead": "241",
        "operand2_id": "4",
        "operand2_doc": "DOC2",
        "operand2_shape": "11",
        "operand2_lead": "477",
        "operands_same_doc": "no",
        "record_refs": "1",
        "geom_refs": "1",
        "geom_names": "Mating Face",
        "instance_refs": "0",
        "instance_names": "",
        "e8_ids": "0x0012",
        "e9_ids": "",
        "ap_windows": "2",
        "e6_value": "",
        "placement_distances": "0",
        "distinct_translations": "1",
        "distinct_rotations": "1",
        "resolution": "geometry-only",
    })
    row.update(overrides)
    return row


def _offset_row(**overrides):
    row = {field: "" for field in checker.OFFSET_FIELDS}
    row.update({
        "sha16": DEV_SHA,
        "path": "model/Product1.CATProduct",
        "offset_name": "Offset.3",
        "pool_index": "9",
        "record_refs": "0",
        "paths_before": "0",
        "operand1_doc": "",
        "operand1_shape": "",
        "operand2_doc": "",
        "operand2_shape": "",
        "e6_value": "",
        "n_placement_distances": "0",
        "nearest_distance": "",
        "rel_error": "",
        "verdict": "no-distance-signal",
        "diagnosis": "identity-placements",
    })
    row.update(overrides)
    return row


def _hypothesis_rows():
    rows = []
    for name in sorted(checker.HYPOTHESIS_NAMES):
        rows.append({
            "hypothesis": name,
            "tested": "10",
            "hits": "3",
            "control_tested": "10",
            "control_hits": "1",
            "control_kind": "synthetic",
            "rate": f"{3 / 10:.6f}",
            "control_rate": f"{1 / 10:.6f}",
            "label": "candidate",
        })
    return rows


def _write(path, fields, rows):
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, restval="", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_dir(tmp_path, per_constraint=None, hypotheses=None, offsets=None):
    if per_constraint is None:
        per_constraint = [
            _per_constraint_row(),
            _per_constraint_row(
                constraint_name="Offset.3", constraint_type="offset", pool_index="9"
            ),
        ]
    hypotheses = _hypothesis_rows() if hypotheses is None else hypotheses
    offsets = [_offset_row()] if offsets is None else offsets
    _write(tmp_path / checker.PER_CONSTRAINT, checker.PER_CONSTRAINT_FIELDS, per_constraint)
    _write(tmp_path / checker.HYPOTHESES, checker.HYPOTHESIS_FIELDS, hypotheses)
    _write(tmp_path / checker.OFFSET, checker.OFFSET_FIELDS, offsets)
    return tmp_path


def test_checker_accepts_synthetic_fixture(tmp_path):
    manifest = _manifest(tmp_path)
    data_dir = _write_dir(tmp_path)
    assert checker.check_dir(data_dir, manifest) == []


def test_checker_rejects_held_out_sha(tmp_path):
    manifest = _manifest(tmp_path)
    data_dir = _write_dir(
        tmp_path, per_constraint=[_per_constraint_row(sha16=HELD_SHA)], offsets=[]
    )
    errors = checker.check_dir(data_dir, manifest)
    assert any("not a dev-split" in error for error in errors)


def test_checker_rejects_bad_headers(tmp_path):
    manifest = _manifest(tmp_path)
    data_dir = _write_dir(tmp_path)
    path = data_dir / checker.PER_CONSTRAINT
    fields, rows = checker.read_csv(path)
    _write(path, fields[:-1] + ["extra"], rows)
    errors = checker.check_dir(data_dir, manifest)
    assert any("header mismatch" in error for error in errors)


def test_checker_rejects_bad_arithmetic(tmp_path):
    manifest = _manifest(tmp_path)
    hypotheses = _hypothesis_rows()
    hypotheses[0]["rate"] = "0.999"
    data_dir = _write_dir(tmp_path, hypotheses=hypotheses)
    errors = checker.check_dir(data_dir, manifest)
    assert any("rate" in error for error in errors)


def test_checker_rejects_hits_above_tested(tmp_path):
    manifest = _manifest(tmp_path)
    hypotheses = _hypothesis_rows()
    hypotheses[0]["hits"] = "11"
    data_dir = _write_dir(tmp_path, hypotheses=hypotheses)
    errors = checker.check_dir(data_dir, manifest)
    assert any("exceed tested" in error for error in errors)


def test_checker_rejects_missing_hypothesis(tmp_path):
    manifest = _manifest(tmp_path)
    data_dir = _write_dir(tmp_path, hypotheses=_hypothesis_rows()[:-1])
    errors = checker.check_dir(data_dir, manifest)
    assert any("missing hypotheses" in error for error in errors)


def test_checker_rejects_duplicate_and_bad_vocabulary(tmp_path):
    manifest = _manifest(tmp_path)
    rows = [
        _per_constraint_row(),
        _per_constraint_row(resolution="invented"),
    ]
    data_dir = _write_dir(tmp_path, per_constraint=rows, offsets=[])
    errors = checker.check_dir(data_dir, manifest)
    assert any("duplicate" in error for error in errors)
    assert any("resolution" in error for error in errors)


def test_checker_rejects_operand_inconsistency(tmp_path):
    manifest = _manifest(tmp_path)
    row = _per_constraint_row(operands_same_doc="yes")
    data_dir = _write_dir(tmp_path, per_constraint=[row], offsets=[])
    errors = checker.check_dir(data_dir, manifest)
    assert any("same_doc=yes" in error for error in errors)


def test_checker_accepts_single_operand_without_verdict(tmp_path):
    manifest = _manifest(tmp_path)
    row = _per_constraint_row(
        paths_before="1", operand2_id="", operand2_doc="", operand2_shape="",
        operand2_lead="", operands_same_doc="",
    )
    data_dir = _write_dir(tmp_path, per_constraint=[row], offsets=[])
    assert checker.check_dir(data_dir, manifest) == []


def test_checker_accepts_undecodable_operand_document(tmp_path):
    manifest = _manifest(tmp_path)
    row = _per_constraint_row(
        paths_before="1", operand1_doc="", operand1_shape="", operand1_lead="",
        operand2_id="", operand2_doc="", operand2_shape="", operand2_lead="",
        operands_same_doc="",
    )
    data_dir = _write_dir(tmp_path, per_constraint=[row], offsets=[])
    assert checker.check_dir(data_dir, manifest) == []


def test_checker_rejects_verdict_without_two_documents(tmp_path):
    manifest = _manifest(tmp_path)
    row = _per_constraint_row(
        paths_before="1", operand2_id="", operand2_doc="", operand2_shape="",
        operand2_lead="", operands_same_doc="yes",
    )
    data_dir = _write_dir(tmp_path, per_constraint=[row], offsets=[])
    errors = checker.check_dir(data_dir, manifest)
    assert any("verdict without two operand documents" in error for error in errors)


def test_checker_rejects_missing_offset_row(tmp_path):
    manifest = _manifest(tmp_path)
    per_constraint = [
        _per_constraint_row(),
        _per_constraint_row(
            constraint_name="Offset.3", constraint_type="offset", pool_index="9"
        ),
    ]
    data_dir = _write_dir(tmp_path, per_constraint=per_constraint, offsets=[])
    errors = checker.check_dir(data_dir, manifest)
    assert any("missing Offset rows" in error for error in errors)


def test_checker_rejects_offset_count_mismatch(tmp_path):
    manifest = _manifest(tmp_path)
    per_constraint = [
        _per_constraint_row(
            constraint_name="Offset.3", constraint_type="offset", pool_index="9",
            placement_distances="2",
        ),
    ]
    data_dir = _write_dir(
        tmp_path, per_constraint=per_constraint,
        offsets=[_offset_row(n_placement_distances="0")],
    )
    errors = checker.check_dir(data_dir, manifest)
    assert any("placement-distance count" in error for error in errors)
