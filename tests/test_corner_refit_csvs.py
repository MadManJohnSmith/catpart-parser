"""dyn-18: corner-refit diagnosis CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_corner_refit_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
DIAG = DATA / "corner-refit-diag.csv"
BEFORE_AFTER = DATA / "corner-refit-before-after.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_corner_refit_csvs_under_test", CHECKER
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
    assert DIAG.exists() and BEFORE_AFTER.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_diag_covers_the_pilot_corner_refit_parts() -> None:
    checker = _load_checker()
    failures, summary = checker.check_diag(DIAG)
    assert failures == []
    assert summary["parts"] == 185
    assert summary["rows"] == 5164
    assert summary["part_classes"] == {
        "degenerate-tangent": 182,
        "precision-floor": 1,
        "real-geometry-mismatch": 2,
    }
    assert summary["legacy_gates"] == {"residual": 163, "shift": 22}


def test_before_after_joins_all_pilot_parts() -> None:
    checker = _load_checker()
    failures, summary = checker.check_before_after(BEFORE_AFTER)
    assert failures == []
    assert summary["rows"] == 477
    assert summary["before_exact"] == 266
    assert summary["after_exact"] == 363
    assert summary["recovered"] == 97
    assert summary["cohorts"]["corner-refit-exceeded"] == 185
