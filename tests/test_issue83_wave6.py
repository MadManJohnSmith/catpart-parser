"""dyn-51: Issue #83 wave-6 comparison CSVs, CI-safe (no corpus)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
DATA = ROOT / "docs" / "evidence" / "data"
CHECKER = TRIAGE / "check_issue83_wave6_csvs.py"
BUILDER = TRIAGE / "build_issue83_wave6_csvs.py"
PER_STEP = DATA / "issue83-wave6-per-step.csv"
SUMMARY = DATA / "issue83-wave6-summary.csv"
VS = DATA / "issue83-wave6-vs-dyn26.csv"

sys.path.insert(0, str(TRIAGE))

_MODULES: dict[str, object] = {}


def _load(name: str, path: Path):
    if name not in _MODULES:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        _MODULES[name] = module
    return _MODULES[name]


def _builder():
    return _load("build_issue83_wave6_under_test", BUILDER)


def _run(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(path), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_checker_selftest():
    proc = _run(CHECKER, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_builder_selftest():
    proc = _run(BUILDER, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker():
    assert PER_STEP.exists() and SUMMARY.exists() and VS.exists()
    proc = _run(CHECKER)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "internally consistent" in proc.stdout


def test_summary_mode_prints_every_table():
    proc = _run(CHECKER, "--summary")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for section in ("per-step (wave6 vs dyn-26)",
                    "summary (section/key: wave6 vs dyn-26, delta)",
                    "vs-dyn26 (scope/key/metric: wave6 vs dyn-26, delta)"):
        assert section in proc.stdout


def test_per_step_covers_the_dyn26_steps():
    with PER_STEP.open(newline="") as handle:
        wave6 = {row["step_file"] for row in csv.DictReader(handle)}
    with (DATA / "issue83-verdict-per-step.csv").open(newline="") as handle:
        dyn26 = {row["step_file"] for row in csv.DictReader(handle)}
    assert wave6 == dyn26


def test_movement_follows_the_sign():
    b = _builder()
    assert b.movement(3) == "improved"
    assert b.movement(0) == "unchanged"
    assert b.movement(-4) == "regressed"


def test_summary_union_keeps_dyn26_only_keys():
    b = _builder()
    wave6 = [{"section": "part_failure", "key": "no-closed-shell", "count": "2",
              "fraction": ""}]
    dyn26 = [{"section": "part_failure", "key": "no-closed-shell", "count": "5",
              "fraction": ""},
             {"section": "part_failure", "key": "retired-cause", "count": "1",
              "fraction": ""}]
    rows = {(row["section"], row["key"]): row
            for row in b.summary_rows(wave6, dyn26)}
    assert rows[("part_failure", "no-closed-shell")]["delta_count"] == -3
    retired = rows[("part_failure", "retired-cause")]
    assert retired["wave6_count"] == 0
    assert retired["wave6_fraction"] == ""
    assert retired["delta_count"] == -1


def test_vs_total_is_the_row_sum():
    b = _builder()
    wave6 = [
        {"step_file": "A", "oracle_faces_total": 100,
         "faces_matched_strict": 10, "faces_matched_halfcyl": 12,
         "pct_faces_halfcyl": 12.0, "solids_paired": 1, "parts_exported": 1,
         "parts_failed": 0},
    ]
    dyn26 = [
        {"step_file": "A", "oracle_faces_total": 100,
         "faces_matched_strict": 8, "faces_matched_halfcyl": 9,
         "pct_faces_halfcyl": 9.0, "solids_paired": 1, "parts_exported": 1,
         "parts_failed": 0},
    ]
    rows = {(row["scope"], row["key"], row["metric"]): row
            for row in b.build_vs_rows(wave6, dyn26, {}, {})}
    total = rows[("TOTAL", "all_steps", "faces_matched_halfcyl")]
    assert int(total["wave6"]) == 12
    assert int(total["dyn26"]) == 9
    assert int(total["delta"]) == 3
    pct = rows[("TOTAL", "all_steps", "pct_faces_halfcyl")]
    assert float(pct["wave6"]) == 12.0
    assert float(pct["delta"]) == 3.0
