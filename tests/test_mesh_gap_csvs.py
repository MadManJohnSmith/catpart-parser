"""dyn-30: mesh-gap before/after CSVs, CI-safe (no corpus)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_mesh_gap_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "mesh-gap-parts.csv"
BEFORE_AFTER = DATA / "mesh-gap-before-after.csv"
REGRESSION = DATA / "mesh-gap-regression-sample.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_mesh_gap_csvs_under_test", CHECKER
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _CHECKER_MODULE = module
    return _CHECKER_MODULE


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_checker_selftest() -> None:
    proc = _run("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker() -> None:
    assert PARTS.exists() and BEFORE_AFTER.exists() and REGRESSION.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_population_is_the_dyn29_gap_classes() -> None:
    checker = _load_checker()
    failures, summary = checker.check_parts(PARTS)
    assert failures == []
    assert summary["rows"] == 32
    assert summary["counts"] == {
        "mesh-records-undecoded": 7,
        "see-body-records-unanchored": 25,
    }


def test_before_after_fixes_the_measured_classes() -> None:
    checker = _load_checker()
    failures, summary = checker.check_before_after(BEFORE_AFTER, PARTS)
    assert failures == []
    # the dyn-30 measurement: 6/7 mesh-records (the 237.9 MB part stays
    # open) and 9/25 see-body (the count-first token form).
    assert summary["fixed"] == {
        "mesh-records-undecoded": 6,
        "see-body-records-unanchored": 9,
    }
    assert summary["fixed_total"] == 15
    assert summary["open_total"] == 17


def test_regression_sample_is_identical() -> None:
    checker = _load_checker()
    failures, summary = checker.check_regression(REGRESSION)
    assert failures == []
    assert summary["rows"] == 40
    assert summary["identical"] == 40
