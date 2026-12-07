"""Corpus-free tests for the feature-kind semantics CSV checker (dyn-32).

The checker (``scripts/triage/check_feature_kinds_csvs.py``) is the
mechanical gate over the three committed evidence-data files.  These tests
build a minimal consistent trio in ``tmp_path`` and then corrupt one cell at
a time: every corruption the checker is meant to catch must come back as an
error naming the file, while the untouched trio stays clean (no corpus
access).
"""

from __future__ import annotations

import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import check_feature_kinds_csvs as checker  # noqa: E402


def _table_row(**overrides):
    row = {
        "type_token": "Hole",
        "feature_kind": "hole",
        "kind_class": "solid-feature",
        "source": "both",
        "instance_names": "Hole.1",
        "parameter_names": "Hole_Diameter",
        "parameter_families": "diameter",
        "parts_with_token": "2",
        "parts_with_params": "2",
        "parts_both": "2",
        "token_param_purity": "1.0000",
        "param_token_purity": "1.0000",
        "max_instances_in_part": "1",
        "leader_refs": "2",
        "name_refs": "4",
        "ref_attribute_names": "_Diameter",
        "top_parameter_stems": "",
        "top_token_stems": "",
        "param_ref_target_sites": "0",
        "param_id_link_sites": "0",
        "crosscheck_families": "hole-diameter-vs-cylinder",
        "crosscheck_pass": "1",
        "crosscheck_violate": "0",
        "crosscheck_unavailable": "1",
        "confidence": "confirmed",
    }
    row.update(overrides)
    return row


def _part_row(**overrides):
    row = {
        "sha16": "0123456789abcdef",
        "path": "corpus/example/Part1.CATPart",
        "repo": "example",
        "detected_version": "V5R21SP0HF0",
        "layout": "table",
        "adjacency": "0.9000",
        "type_token": "Hole",
        "feature_kind": "hole",
        "kind_class": "solid-feature",
        "source": "both",
        "instance_names": "Hole.1",
        "instance_count": "1",
        "first_name_index": "5",
        "first_ref_index": "3",
        "param_names": "Hole_Diameter",
        "param_values": "Hole_Diameter=10",
        "param_count": "1",
        "leader_refs": "1",
        "name_refs": "2",
        "ref_attribute_names": "_Diameter",
        "pointer_ids": "0x1234/0x0001",
        "class_ids": "e8:0x0002",
    }
    row.update(overrides)
    return row


def _cross_row(**overrides):
    row = {
        "sha16": "0123456789abcdef",
        "path": "corpus/example/Part1.CATPart",
        "type_token": "Hole",
        "feature_kind": "hole",
        "parameter_name": "Hole_Diameter",
        "parameter_value": "10",
        "check": "hole-diameter-vs-cylinder",
        "measured": "10",
        "relation": "2*r_cylinder == Hole_Diameter",
        "tolerance": "0.2",
        "verdict": "pass",
        "detail": "",
    }
    row.update(overrides)
    return row


def _write(data_dir, table, parts, cross):
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, columns, rows in (
        (checker.TABLE, checker.TABLE_COLUMNS, table),
        (checker.PER_PART, checker.PER_PART_COLUMNS, parts),
        (checker.CROSSCHECKS, checker.CROSSCHECK_COLUMNS, cross),
    ):
        with (data_dir / name).open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)


def _valid(tmp_path):
    _write(
        tmp_path,
        [_table_row()],
        [_part_row()],
        [_cross_row(), _cross_row(verdict="unavailable", measured="")],
    )
    return tmp_path


def test_valid_trio_is_clean(tmp_path):
    assert checker.check_features(_valid(tmp_path)) == []


def test_missing_file_is_reported(tmp_path):
    _valid(tmp_path)
    (tmp_path / checker.CROSSCHECKS).unlink()
    errors = checker.check_features(tmp_path)
    assert any(checker.CROSSCHECKS in error and "missing" in error for error in errors)


def test_bad_confidence(tmp_path):
    _write(
        tmp_path,
        [_table_row(confidence="probably")],
        [_part_row()],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    assert any("bad confidence" in error for error in checker.check_features(tmp_path))


def test_parts_both_cannot_exceed_the_margins(tmp_path):
    _write(
        tmp_path,
        [_table_row(parts_both="3")],
        [_part_row()],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    errors = checker.check_features(tmp_path)
    assert any("parts_both > parts_with_token" in error for error in errors)
    assert any("parts_both > parts_with_params" in error for error in errors)


def test_purity_must_reproduce_from_counts(tmp_path):
    _write(
        tmp_path,
        [_table_row(token_param_purity="0.5000")],
        [_part_row()],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    assert any("does not reproduce" in error for error in checker.check_features(tmp_path))


def test_part_token_must_exist_in_the_table(tmp_path):
    _write(
        tmp_path,
        [_table_row()],
        [_part_row(type_token="Pocket")],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    assert any("not in the table" in error for error in checker.check_features(tmp_path))


def test_part_param_values_must_parse(tmp_path):
    _write(
        tmp_path,
        [_table_row()],
        [_part_row(param_values="Hole_Diameter=not-a-number")],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    assert any("bad param_values" in error for error in checker.check_features(tmp_path))


def test_bad_verdict(tmp_path):
    _write(
        tmp_path,
        [_table_row()],
        [_part_row()],
        [_cross_row(verdict="maybe"), _cross_row(verdict="unavailable")],
    )
    assert any("bad verdict" in error for error in checker.check_features(tmp_path))


def test_crosscheck_counter_must_match_the_rows(tmp_path):
    _write(
        tmp_path,
        [_table_row(crosscheck_pass="2")],
        [_part_row()],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    assert any(
        "crosscheck_pass=2 != 1" in error for error in checker.check_features(tmp_path)
    )


def test_crosscheck_family_set_must_match(tmp_path):
    _write(
        tmp_path,
        [_table_row(crosscheck_families="")],
        [_part_row()],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    assert any(
        "crosscheck_families" in error for error in checker.check_features(tmp_path)
    )


def test_crosscheck_pair_must_appear_in_the_per_part_row(tmp_path):
    _write(
        tmp_path,
        [_table_row()],
        [_part_row(param_values="Hole_Diameter=11")],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    assert any(
        "not in the per-part param_values" in error
        for error in checker.check_features(tmp_path)
    )


def test_cli_returns_one_on_errors(tmp_path, capsys):
    _write(
        tmp_path,
        [_table_row(confidence="probably")],
        [_part_row()],
        [_cross_row(), _cross_row(verdict="unavailable")],
    )
    assert checker.main(["--data-dir", str(tmp_path)]) == 1
    assert "FAIL" in capsys.readouterr().err
