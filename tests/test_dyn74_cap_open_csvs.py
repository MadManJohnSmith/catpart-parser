"""dyn-74: cap-opens before/after CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_dyn74_cap_open_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
BEFORE_AFTER = DATA / "dyn-74-cap-opens-before-after.csv"
SUMMARY = DATA / "dyn-74-cap-opens-summary.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_dyn74_cap_open_csvs_under_test", CHECKER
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
    assert BEFORE_AFTER.exists() and SUMMARY.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_committed_cohort_and_metric() -> None:
    checker = _load_checker()
    failures, summary = checker.check_summary(SUMMARY, BEFORE_AFTER)
    assert failures == []
    assert summary["cohort_parts"] == 51
    assert summary["exact_before"] == 3
    assert summary["exact_after"] == 15
    assert summary["gained"] == 12
    assert summary["regressed"] == 0
    assert summary["validation_failed_after"] == 1
    assert summary["exact_after_by_class"] == {
        "closed-not-oriented": 0,
        "open-nonplanar": 9,
        "planar-cap-hole": 6,
        "t-junction": 0,
        "weldable-crack": 0,
    }


def test_every_gained_row_is_exact_after() -> None:
    checker = _load_checker()
    failures, summary = checker.check_before_after(BEFORE_AFTER)
    assert failures == []
    assert summary["changed"] == 13
    assert summary["exact_after"] == summary["exact_before"] + summary["gained"]


def test_held_out_populations_are_not_in_the_cohort() -> None:
    with BEFORE_AFTER.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert all(row["source"] == "dev" for row in rows)
    assert not any("held-out" in row["rel_path"] for row in rows)
    assert not any("heldout" in row["rel_path"].lower() for row in rows)
