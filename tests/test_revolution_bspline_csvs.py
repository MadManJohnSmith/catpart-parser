"""cp-08c revolution/B-spline CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_revolution_bspline_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
BEFORE_AFTER = DATA / "revolution-bspline-before-after.csv"
CLASSES = DATA / "revolution-bspline-failure-classes.csv"
REGRESSION = DATA / "revolution-bspline-regression-sample.csv"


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
    assert "selftest OK" in proc.stdout


def test_committed_csvs_pass_checker() -> None:
    assert BEFORE_AFTER.exists() and CLASSES.exists() and REGRESSION.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_summary_reports_the_population() -> None:
    proc = _run("--summary")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "revolution subset:" in proc.stdout
    assert "bspline subset:" in proc.stdout
    assert "regression sample: 80 parts" in proc.stdout
    assert "regressions" in proc.stdout
