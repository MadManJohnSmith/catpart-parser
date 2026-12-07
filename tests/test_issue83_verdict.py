"""dyn-26: Issue #83 verdict CSVs and aggregation, CI-safe (no corpus)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_issue83_verdict_csvs.py"
VERDICT = ROOT / "scripts" / "triage" / "issue83_verdict.py"
DATA = ROOT / "docs" / "evidence" / "data"
PER_STEP = DATA / "issue83-verdict-per-step.csv"
SUMMARY = DATA / "issue83-verdict-summary.csv"

_MODULES: dict[str, object] = {}


def _load(name: str, path: Path):
    if name not in _MODULES:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        _MODULES[name] = module
    return _MODULES[name]


def _verdict():
    return _load("issue83_verdict_under_test", VERDICT)


def _run_checker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_checker_selftest():
    proc = _run_checker("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker():
    assert PER_STEP.exists() and SUMMARY.exists()
    proc = _run_checker()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_verdict_script_selftest():
    proc = subprocess.run(
        [sys.executable, str(VERDICT), "--selftest"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_cause_label_is_groupable():
    v = _verdict()
    assert v.cause_label("unsupported-surface:CONICAL_SURFACE") == (
        "unsupported-surface:CONICAL_SURFACE")
    # measured values after the class are dropped; separators are folded
    assert v.cause_label("rule3: max=1, dist=0.5") == "rule3"
    assert v.cause_label("export-failed:ValueError: bad, data; x") == (
        "export-failed:ValueError")
    assert v.cause_label(None, "error") == "error"


def test_cause_cell_round_trip():
    v = _verdict()
    counts = Counter({"no-closed-shell": 3, "unfitted-faces": 1})
    cell = v.format_cause_cell(counts)
    assert cell == "no-closed-shell:3;unfitted-faces:1"
    assert v.parse_cause_cell(cell) == counts
    assert v.parse_cause_cell("") == Counter()


def test_summary_upper_bound_from_taxonomy_only():
    v = _verdict()
    rows, unmatched = v._selftest_rows()
    summary = {(section, key): (count, fraction)
               for section, key, count, fraction in v.build_summary(rows,
                                                                    unmatched)}
    assert summary[("verdict", "steps_evaluated")][0] == 9
    assert summary[("verdict", "steps_over_50_halfcyl")][0] == 5
    assert summary[("verdict", "issue83_halfcyl")][0] == 1
    # 5 rows at 60% (40 unmatched) + 4 at 40% (60 unmatched): a quarter of
    # the unmatched faces rotate through the surface families.
    assert summary[("upper_bound", "unmatched_bspline_faces")][0] == 110
    assert summary[("upper_bound", "unmatched_conic_faces")][0] == 110
    # every row crosses 50% if its B-spline faces were all matched
    assert summary[("upper_bound", "steps_over_50_if_bspline_supported")][0] == 9
    assert summary[("faces", "unmatched_total")][0] == 440
