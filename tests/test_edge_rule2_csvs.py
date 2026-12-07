"""dyn-23: edge-spline / rule-2 diagnosis CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_edge_rule2_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
DIAG = DATA / "edge-rule2-diag.csv"
BEFORE_AFTER = DATA / "edge-rule2-before-after.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_edge_rule2_csvs_under_test", CHECKER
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


def test_diag_covers_both_committed_cohorts() -> None:
    checker = _load_checker()
    failures, summary = checker.check_diag(DIAG)
    assert failures == []
    assert summary["cohorts"] == {
        "edge": 56,
        "rule2": 32,
        "wave4-extra": 23,
        "wave4-regression": 1,
    }
    assert summary["rows"] == 112


def test_diag_records_the_measured_root_cause_classes() -> None:
    checker = _load_checker()
    _failures, summary = checker.check_diag(DIAG)
    classes = summary["classes"]
    # The edge cohort separates the fixed tangent-cylinder family from
    # the two honest negatives (branch-splicing and near-parallel
    # quartic chords), and the rule-2 cohort records the conic frame /
    # sense families plus the remaining OCCT negatives.
    assert classes["parallel-cylinder-tangent"] == 13
    assert classes["plane-cylinder-line-branches"] == 10
    assert classes["nonparallel-cylinder-tangent"] == 4
    assert classes["conic-arc-sense"] == 7
    assert classes["ellipse-placement-frame"] == 20
    assert classes["unorientable-shape"] == 5
    assert classes["rule3-open-component"] == 3
    assert classes["checkfail-topology"] == 3
    assert classes["parallel-cylinder-lines"] == 1
    assert classes["other"] == 1
    assert classes["not-reproduced"] == 45


def test_before_after_covers_the_cohorts_and_the_regression_sample() -> None:
    checker = _load_checker()
    failures, summary = checker.check_before_after(BEFORE_AFTER)
    assert failures == []
    assert summary["cohorts"] == {
        "edge": 56,
        "rule2": 32,
        "regression": 60,
        "wave4-extra": 23,
        "wave4-regression": 1,
    }
    assert summary["exact_before"] == {
        "edge": 32,
        "rule2": 13,
        "regression": 59,
    }
    assert summary["exact_after"] == {
        "edge": 39,
        "rule2": 21,
        "regression": 60,
        "wave4-extra": 17,
        "wave4-regression": 1,
    }
    assert summary["recovered"] == 34
    assert summary["regressions"] == 0
    assert summary["pilot_after"] == 423


def test_before_after_flags_match_the_status_cells() -> None:
    checker = _load_checker()
    rows = checker._read_csv(BEFORE_AFTER)
    for row in rows:
        recovered = int(row["recovered"])
        regression = int(row["regression"])
        assert recovered == int(
            row["before_status"] != "exact_ok"
            and row["after_status"] == "exact_ok"
        )
        assert regression == int(
            row["before_status"] == "exact_ok"
            and row["after_status"] != "exact_ok"
        )
