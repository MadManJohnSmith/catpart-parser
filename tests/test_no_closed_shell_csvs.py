"""dyn-28: no-closed-shell diagnosis CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_no_closed_shell_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
DIAG = DATA / "no-closed-shell-diag.csv"
CLASSES = DATA / "no-closed-shell-classes.csv"
BEFORE_AFTER = DATA / "no-closed-shell-before-after.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_no_closed_shell_csvs_under_test", CHECKER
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
    assert DIAG.exists() and CLASSES.exists() and BEFORE_AFTER.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_diag_population_and_classes() -> None:
    checker = _load_checker()
    failures, summary = checker.check_diag(DIAG)
    assert failures == []
    assert summary["by_source"] == {"dev": 389, "tr1700": 186}
    assert summary["rows"] == 575
    class_failures, class_summary = checker.check_classes(CLASSES)
    assert class_failures == []
    assert class_summary["counts"]["sheet-body-not-solid"] >= 1


def test_before_after_has_regression_sample_and_no_regressions() -> None:
    checker = _load_checker()
    failures, summary = checker.check_before_after(BEFORE_AFTER)
    assert failures == []
    assert summary["regression_sample"] == 60
    assert summary["regressed"] == 0
    assert summary["after_exact"] >= summary["before_exact"]
