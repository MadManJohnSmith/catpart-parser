"""The dyn-77 record-set evidence CSVs stay self-consistent."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "check_dyn77_csvs", ROOT / "scripts/triage/check_dyn77_csvs.py"
)
_CHECKER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_CHECKER)


def test_committed_csvs_pass_the_checker():
    rows, headers = _CHECKER._load()
    _CHECKER._check(rows, headers)


def test_checker_detects_a_tampered_fidelity_row():
    rows, headers = _CHECKER._load()
    tampered = dict(rows)
    tampered["fidelity"] = [dict(r) for r in rows["fidelity"]]
    tampered["fidelity"][0]["after"] = "999999"
    tampered["fidelity"][0]["changed"] = "1"
    try:
        _CHECKER._check(tampered, headers)
    except _CHECKER.CheckError:
        return
    raise AssertionError("tamper not detected")


def _copy_rows():
    rows, headers = _CHECKER._load()
    return {key: [dict(row) for row in value] for key, value in rows.items()}, headers


def test_checker_detects_tampered_lattice_dimensions():
    rows, headers = _copy_rows()
    rows["summary"][0]["lattice_dims"] = "1;8;5"
    with pytest.raises(_CHECKER.CheckError):
        _CHECKER._check(rows, headers)


def test_checker_detects_tampered_lattice_full_flag():
    rows, headers = _copy_rows()
    rows["summary"][0]["lattice_full"] = "0"
    with pytest.raises(_CHECKER.CheckError):
        _CHECKER._check(rows, headers)


def test_checker_recomputes_lattice_from_component_centroids():
    rows, headers = _copy_rows()
    rows["components"][0]["centroid_x_mm"] = "9999.0000"
    with pytest.raises(_CHECKER.CheckError):
        _CHECKER._check(rows, headers)


def test_checker_cross_checks_cohort_source_hash():
    rows, headers = _copy_rows()
    rows["cohort"][0]["source_id"] = "sha256:" + "0" * 64
    with pytest.raises(_CHECKER.CheckError):
        _CHECKER._check(rows, headers)
