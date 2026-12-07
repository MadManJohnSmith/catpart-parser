"""Corpus-free tests for the name-run value CSV checker (dyn-44).

The checker (``scripts/triage/check_name_run_values_csvs.py``) is the
mechanical gate over the three committed evidence-data files.  These tests
build a minimal consistent trio and a two-row fake manifest in ``tmp_path``
and then corrupt one property at a time: every corruption the checker is
meant to catch must come back as an error, while the untouched trio stays
clean (no corpus access).
"""

from __future__ import annotations

import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import check_name_run_values_csvs as checker  # noqa: E402

DEV = "0123456789abcdef"
HELD_OUT = "fedcba9876543210"


def _part_row(**overrides):
    row = {
        "sha16": DEV,
        "path": "corpus/example/Part1.CATPart",
        "repo": "example",
        "size": "1000",
        "detected_version": "V5R21SP0HF0",
        "tables": "3",
        "table_entries": "500",
        "framed_names": "700",
        "vocab_run_hits": "40",
        "baseline_param_sites": "1",
        "baseline_non_camera_sites": "1",
        "baseline_has_params": "1",
        "ref_87_e6_sites": "1",
        "ref_87_e6_named": "1",
        "ref_87_e6_dimensional": "1",
        "ref_87_e6_hits": "1",
        "ref_87_e6_violates": "0",
        "ref_d4_sites": "0",
        "ref_d4_named": "0",
        "ref_d4_dimensional": "0",
        "ref_d4_hits": "0",
        "ref_d4_violates": "0",
        "ref_ea_sites": "3",
        "ref_any_e6_window_tested": "0",
        "ref_any_e6_window_hits": "0",
        "fe_b35_sites": "2",
        "fe_b35_named": "2",
        "fe_b35_dimensional": "1",
        "fe_b35_hits": "1",
        "fe_b35_violates": "0",
        "fe_b34_dimensional": "1",
        "fe_b34_hits": "1",
        "fe_b36_dimensional": "0",
        "fe_b36_hits": "0",
        "camera_sites": "2",
        "camera_hits": "2",
        "control_tested": "2",
        "control_dimensional": "1",
        "control_hits": "0",
        "width_sweep_sites": "10",
        "width_sweep_dimensional": "4",
        "width_sweep_hits": "3",
        "runtime_s": "0.100000",
    }
    row.update(overrides)
    return row


def _candidate_rows():
    rows = [
        {
            "hypothesis": "ref-87-e6",
            "width": "",
            "offset": "",
            "name_rule": "rule",
            "sites": "1",
            "named": "1",
            "dimensional": "1",
            "hits": "1",
            "violates": "0",
        },
        {
            "hypothesis": "ref-d4-e8c00737-e6",
            "width": "",
            "offset": "",
            "name_rule": "rule",
            "sites": "0",
            "named": "0",
            "dimensional": "0",
            "hits": "0",
            "violates": "0",
        },
        {
            "hypothesis": "fe-id-e8c00737-e6",
            "width": "",
            "offset": "",
            "name_rule": "rule",
            "sites": "2",
            "named": "2",
            "dimensional": "1",
            "hits": "1",
            "violates": "0",
            "camera_sites": "2",
            "camera_hits": "2",
            "control_tested": "2",
            "control_dimensional": "1",
            "control_hits": "0",
        },
        {
            "hypothesis": "ref-ea-u32-80",
            "width": "",
            "offset": "",
            "name_rule": "rule",
            "sites": "3",
            "named": "3",
        },
        {
            "hypothesis": "camera-fe-id-e6",
            "width": "",
            "offset": "",
            "name_rule": "rule",
            "sites": "2",
            "named": "2",
            "dimensional": "2",
            "hits": "2",
            "violates": "0",
        },
        {
            "hypothesis": "ref-any-e6-window",
            "width": "",
            "offset": "",
            "name_rule": "rule",
            "sites": "0",
            "named": "0",
            "dimensional": "0",
            "hits": "0",
            "violates": "0",
        },
        {
            "hypothesis": "fe-id-e8c00737-e6-base34",
            "width": "",
            "offset": "",
            "name_rule": "rule",
            "sites": "2",
            "named": "2",
            "hits": "1",
        },
        {
            "hypothesis": "fe-id-e8c00737-e6-base36",
            "width": "",
            "offset": "",
            "name_rule": "rule",
            "sites": "2",
            "named": "2",
            "hits": "0",
        },
        {
            "hypothesis": "width-sweep",
            "width": "all",
            "offset": "0-8",
            "name_rule": "rule",
            "sites": "10",
            "named": "10",
            "dimensional": "4",
            "hits": "3",
            "violates": "1",
        },
    ]
    for row in rows:
        for column in checker.CANDIDATE_COLUMNS:
            row.setdefault(column, "")
    return rows


def _before_row(**overrides):
    row = {
        "sha16": DEV,
        "before_param_sites": "1",
        "before_non_camera_sites": "1",
        "before_has_params": "1",
        "fe_b35_sites": "2",
        "fe_b35_hits": "1",
        "ref_87_e6_sites": "1",
        "ref_87_e6_hits": "1",
        "ref_d4_sites": "0",
        "ref_d4_hits": "0",
        "candidate_hits": "2",
        "after_param_sites": "1",
        "after_has_params": "1",
        "adopted": "0",
    }
    row.update(overrides)
    return row


def _write(data_dir, parts=None, candidates=None, before=None):
    data_dir.mkdir(parents=True, exist_ok=True)
    manifest = data_dir / "corpus-manifest.csv"
    with manifest.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["sha256", "kind", "split"])
        writer.writerow([DEV + "0" * 48, "part", "dev"])
        writer.writerow([HELD_OUT + "0" * 48, "part", "heldout-v1"])
    for name, columns, rows in (
        (
            checker.PER_PART,
            checker.PER_PART_COLUMNS,
            parts if parts is not None else [_part_row()],
        ),
        (
            checker.CANDIDATES,
            checker.CANDIDATE_COLUMNS,
            candidates if candidates is not None else _candidate_rows(),
        ),
        (
            checker.BEFORE_AFTER,
            checker.BEFORE_AFTER_COLUMNS,
            before if before is not None else [_before_row()],
        ),
    ):
        with (data_dir / name).open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
    return data_dir, manifest


def _valid(tmp_path):
    return _write(tmp_path)


def _errors(tmp_path, **kwargs):
    data_dir, manifest = _valid(tmp_path)
    if kwargs:
        _write(data_dir, **kwargs)
    return checker.check_name_run_values(data_dir, manifest)


def test_valid_trio_is_clean(tmp_path):
    assert _errors(tmp_path) == []


def test_missing_file_is_reported(tmp_path):
    data_dir, manifest = _valid(tmp_path)
    (data_dir / checker.CANDIDATES).unlink()
    errors = checker.check_name_run_values(data_dir, manifest)
    assert any(checker.CANDIDATES in error and "missing" in error for error in errors)


def test_held_out_sha16_is_rejected(tmp_path):
    errors = _errors(tmp_path, parts=[_part_row(sha16=HELD_OUT)])
    assert any(HELD_OUT in error and "dev-split" in error for error in errors)


def test_duplicate_part_is_rejected(tmp_path):
    errors = _errors(tmp_path, parts=[_part_row(), _part_row()])
    assert any("duplicate" in error for error in errors)


def test_bad_integer_is_rejected(tmp_path):
    errors = _errors(tmp_path, parts=[_part_row(fe_b35_sites="many")])
    assert any("not an integer" in error for error in errors)


def test_has_params_must_reproduce(tmp_path):
    errors = _errors(tmp_path, parts=[_part_row(baseline_has_params="0")])
    assert any("baseline_has_params" in error for error in errors)


def test_non_camera_cannot_exceed_parameters(tmp_path):
    errors = _errors(tmp_path, parts=[_part_row(baseline_non_camera_sites="2")])
    assert any("non-camera" in error for error in errors)


def test_family_counters_must_nest(tmp_path):
    errors = _errors(tmp_path, parts=[_part_row(fe_b35_hits="3")])
    assert any("not nested" in error for error in errors)


def test_control_counters_must_nest(tmp_path):
    errors = _errors(tmp_path, parts=[_part_row(control_hits="3")])
    assert any("control counters" in error for error in errors)


def test_width_sweep_counters_must_nest(tmp_path):
    errors = _errors(tmp_path, parts=[_part_row(width_sweep_hits="5")])
    assert any("width-sweep" in error for error in errors)


def test_candidate_aggregate_must_reproduce(tmp_path):
    rows = _candidate_rows()
    rows[0]["hits"] = "2"
    errors = _errors(tmp_path, candidates=rows)
    assert any("from the per-part rows" in error for error in errors)


def test_missing_hypothesis_is_reported(tmp_path):
    rows = [row for row in _candidate_rows() if row["hypothesis"] != "ref-ea-u32-80"]
    errors = _errors(tmp_path, candidates=rows)
    assert any("missing hypothesis" in error for error in errors)


def test_adopted_must_be_zero(tmp_path):
    errors = _errors(tmp_path, before=[_before_row(adopted="1")])
    assert any("adopted" in error for error in errors)


def test_after_must_equal_before_without_adoption(tmp_path):
    errors = _errors(tmp_path, before=[_before_row(after_param_sites="2")])
    assert any("after != before" in error for error in errors)


def test_candidate_hits_must_be_the_family_sum(tmp_path):
    errors = _errors(tmp_path, before=[_before_row(candidate_hits="3")])
    assert any("candidate_hits" in error for error in errors)


def test_before_has_params_must_reproduce(tmp_path):
    errors = _errors(tmp_path, before=[_before_row(before_has_params="0")])
    assert any("before_has_params" in error for error in errors)


def test_before_after_set_must_match_per_part(tmp_path):
    errors = _errors(tmp_path, before=[_before_row(sha16="1111111111111111")])
    assert any("sha16 set differs" in error for error in errors)


def test_cli_returns_one_on_errors(tmp_path, capsys):
    data_dir, _manifest = _valid(tmp_path)
    _write(data_dir, parts=[_part_row(baseline_has_params="0")])
    assert checker.main(["--data-dir", str(data_dir)]) == 1
    assert "FAIL" in capsys.readouterr().err
