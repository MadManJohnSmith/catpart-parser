"""dyn-39: cap rule-3 / crack-weld CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_cap_crack_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
CAP = DATA / "cap-rule3-diag.csv"
CAP_CLASSES = DATA / "cap-rule3-classes.csv"
CRACK = DATA / "crack-weld-diag.csv"
BEFORE_AFTER = DATA / "cap-crack-before-after.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_cap_crack_csvs_under_test", CHECKER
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
    assert CAP.exists() and CAP_CLASSES.exists() and CRACK.exists()
    assert BEFORE_AFTER.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_cap_classes_and_gate() -> None:
    checker = _load_checker()
    failures, summary = checker.check_cap_diag(CAP)
    assert failures == []
    assert summary["rows"] == 99
    assert summary["by_outcome"] == {
        "emitter_refused": 15,
        "exact_ok": 6,
        "validation_failed": 78,
    }
    assert summary["by_class"]["cap-opens-remain"] == 77
    assert summary["gate_admitted"] == 12


def test_crack_classes() -> None:
    checker = _load_checker()
    failures, summary = checker.check_crack(CRACK)
    assert failures == []
    assert summary["rows"] == 56
    assert summary["classes"]["gap-beyond-safety-cap"] == 25
    assert summary["classes"]["weld-noop-pinch"] == 12
    assert summary["classes"]["weld-noop-manifold"] == 8


def test_before_after_has_regression_sample_and_no_regressions() -> None:
    checker = _load_checker()
    failures, summary = checker.check_before_after(BEFORE_AFTER)
    assert failures == []
    assert summary["regression_sample"] == 60
    assert summary["regressed"] == 0
    assert summary["before_exact"] == summary["after_exact"] == 60
