"""The dyn-77 record-set evidence CSVs stay self-consistent."""

from __future__ import annotations

import importlib.util
from pathlib import Path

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
