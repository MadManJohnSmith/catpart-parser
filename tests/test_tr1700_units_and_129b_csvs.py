"""Synthetic tests for the TR-1700 units / 129-byte forensics CSV checker (dyn-57).

The checker (``scripts/triage/check_tr1700_units_and_129b_csvs.py``) is the
mechanical gate of the ``docs/evidence/data/tr1700-units-and-129b-*.csv``
family.  These tests build a small valid family in a temp directory and corrupt
one cell at a time: header width, baseline cross-check, count ordering,
percentile ordering, the row-frame invariants, the quaternion-unit flag, the
hexdump rule and the dyn-46 marker totals must each fail closed.  No corpus
access.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "triage"))
sys.path.insert(0, str(ROOT / "src"))

import check_tr1700_units_and_129b_csvs as checker  # noqa: E402
import diag_tr1700_units_and_129b as diag  # noqa: E402


def _family(tmp_path: Path) -> Path:
    checker._selftest_family(tmp_path)
    return tmp_path


def _rewrite(path: Path, header, rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def _rows(path: Path):
    return list(csv.DictReader(path.open(newline="")))


def test_consistent_family_is_accepted(tmp_path):
    assert checker.check_dir(_family(tmp_path)) == []


def test_baseline_must_match_dyn46(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.ASSEMBLIES)
    rows[0]["paired"] = "3"
    _rewrite(directory / checker.ASSEMBLIES, checker.ASSEMBLIES_HEADER, rows)
    errors = checker.check_dir(directory)
    assert any("baseline" in error and "paired" in error for error in errors)


def test_count_ordering_is_enforced(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.ASSEMBLIES)
    rows[1]["within_5mm"] = "9"  # > paired
    _rewrite(directory / checker.ASSEMBLIES, checker.ASSEMBLIES_HEADER, rows)
    assert any("within_1mm <= within_5mm" in error
               for error in checker.check_dir(directory))


def test_percentiles_must_be_ordered(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.ASSEMBLIES)
    rows[0]["p10_mm"], rows[0]["p90_mm"] = "5", "0.1"
    _rewrite(directory / checker.ASSEMBLIES, checker.ASSEMBLIES_HEADER, rows)
    assert any("not ordered" in error for error in checker.check_dir(directory))


def test_missing_hypothesis_is_rejected(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.ASSEMBLIES)
    _rewrite(directory / checker.ASSEMBLIES, checker.ASSEMBLIES_HEADER, rows[:-1])
    assert any("misses" in error for error in checker.check_dir(directory))


def test_row_frame_invariant_is_enforced(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.RECORDS)
    rows[0]["ab_dot"] = "0.5"
    _rewrite(directory / checker.RECORDS, checker.RECORDS_HEADER, rows)
    assert any("A.B" in error for error in checker.check_dir(directory))


def test_quaternion_unit_flag_must_match_class(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.RECORDS)
    rows[1]["quaternion_unit"] = "1"
    _rewrite(directory / checker.RECORDS, checker.RECORDS_HEADER, rows)
    assert any("quaternion_unit" in error for error in checker.check_dir(directory))


def test_non_unit_requires_hexdump(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.RECORDS)
    rows[1]["hexdump64"] = ""
    _rewrite(directory / checker.RECORDS, checker.RECORDS_HEADER, rows)
    assert any("without a hexdump" in error for error in checker.check_dir(directory))


def test_hexdump_width_is_enforced(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.RECORDS)
    rows[1]["hexdump64"] = "00" * 65
    _rewrite(directory / checker.RECORDS, checker.RECORDS_HEADER, rows)
    assert any("hexdump" in error and "64" in error
               for error in checker.check_dir(directory))


def test_marker_total_must_match_dyn46(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.RECORDS)
    rows[2]["marker"] = "b51327"
    _rewrite(directory / checker.RECORDS, checker.RECORDS_HEADER, rows)
    assert any("marker count" in error for error in checker.check_dir(directory))


def test_duplicate_offsets_are_rejected(tmp_path):
    directory = _family(tmp_path)
    rows = _rows(directory / checker.RECORDS)
    rows[1]["offset"] = rows[0]["offset"]
    _rewrite(directory / checker.RECORDS, checker.RECORDS_HEADER, rows)
    assert any("duplicate offset" in error for error in checker.check_dir(directory))


def test_summary_is_derived_from_the_family(tmp_path):
    directory = _family(tmp_path)
    assert checker.summary(directory) == 0
    rows = {
        (row["section"], row["metric"]): row["value"]
        for row in csv.DictReader((directory / checker.SUMMARY).open(newline=""))
    }
    assert rows[("records", "total")] == "3"
    assert rows[("records", "unit")] == "2"
    assert rows[("records", "non-unit")] == "1"
    assert rows[("tr1700", "baseline_paired")] == "4"


def test_selftest_passes():
    assert checker.selftest() == 0


def test_encode_129b_unit_record_is_a_row_frame():
    import catpart.fixtures_assembly as fa

    # A=(0,0,1) from the quaternion's first three values, B=(0,1,0) from the
    # 4th value (0) plus the first two flags: the measured two-row frame.
    data = fa.encode_129b_transform_record(
        (1.0, 2.0, 3.0), (0.0, 0.0, 1.0, 0.0), object_id=9,
        flags=(1.0, 0.0, 0.0, 0.0),
    )
    records = diag.scan_129b(data, "P.CATProduct", [])
    assert len(records) == 1
    record = records[0]
    assert record["classification"] == "unit"
    assert record["row_frame"] == 1
    assert record["quaternion_unit"] == 1
    assert record["separator_ok"] == 1
    assert record["hexdump64"] == ""


def test_encode_129b_non_unit_record_keeps_the_row_frame():
    import struct

    import catpart.fixtures_assembly as fa

    data = bytearray(fa.encode_129b_transform_record(
        (0.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), object_id=9
    ))
    # Overwrite the 4th stored value (offset 9 + 6*8) with 1.0: the record is
    # no longer a unit quaternion, but A=(0,0,1) and B=(1,0,0) stay orthonormal.
    struct.pack_into("<d", data, 9 + 6 * 8, 1.0)
    records = diag.scan_129b(bytes(data), "P.CATProduct", [])
    assert len(records) == 1
    record = records[0]
    assert record["classification"] == "non-unit"
    assert record["row_frame"] == 1
    assert record["quaternion_unit"] == 0
    assert record["hexdump64"]


def test_scanner_keeps_the_invariant_separator():
    import struct

    import catpart.fixtures_assembly as fa

    data = bytearray(fa.encode_129b_transform_record(
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0)
    ))
    data[8] = 0x00
    records = diag.scan_129b(bytes(data), "P.CATProduct", [])
    assert len(records) == 1
    assert records[0]["separator_ok"] == 0
    assert struct.unpack_from("<I", bytes(data), 4)[0] == records[0]["oid"]
