"""dyn-40: emitter-timeout CSVs and helper logic, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_emitter_timeouts_csvs.py"
PROFILER = ROOT / "scripts" / "triage" / "profile_emitter_timeouts.py"
DATA = ROOT / "docs" / "evidence" / "data"
STAGE_TIMES = DATA / "emitter-timeouts-stage-times.csv"
HOTSPOTS = DATA / "emitter-timeouts-hotspots.csv"
EQUIVALENCE = DATA / "emitter-timeouts-equivalence.csv"
WAVE5_PARTS = DATA / "exact-step-wave5-dev-parts.csv"

_CHECKER_MODULE = None
_PROFILER_MODULE = None


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        _CHECKER_MODULE = _load(CHECKER, "check_emitter_timeouts_csvs_under_test")
    return _CHECKER_MODULE


def _profiler():
    global _PROFILER_MODULE
    if _PROFILER_MODULE is None:
        _PROFILER_MODULE = _load(PROFILER, "profile_emitter_timeouts_under_test")
    return _PROFILER_MODULE


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_checker_selftest():
    proc = _run("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker():
    assert STAGE_TIMES.exists() and HOTSPOTS.exists() and EQUIVALENCE.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_wave5_p95_matches_the_committed_note():
    profiler = _profiler()
    rows = profiler._read_parts(WAVE5_PARTS)
    emits = [
        value
        for value in (profiler._float_cell(row, "emit_ms") for row in rows)
        if value is not None
    ]
    assert len(emits) == 1381
    assert f"{profiler.nearest_rank_p95(emits):.3f}" == "16586.353"


def test_selections_are_deterministic_seeded_and_disjoint_in_kind():
    profiler = _profiler()
    rows = profiler._read_parts(WAVE5_PARTS)
    first = profiler.select_parts(rows, "slow-sample", seed=20261207)
    again = profiler.select_parts(rows, "slow-sample", seed=20261207)
    other = profiler.select_parts(rows, "slow-sample", seed=7)
    assert [row["sha256"] for row in first] == [row["sha256"] for row in again]
    assert [row["sha256"] for row in first] != [row["sha256"] for row in other]
    assert len(first) == profiler.SLOW_SAMPLE_SIZE == 25
    equivalence = profiler.select_parts(rows, "equivalence-sample", seed=20261207)
    assert len(equivalence) == profiler.EQUIVALENCE_SAMPLE_SIZE == 60
    assert all(profiler._is_passing_row(row) for row in equivalence)
    timeouts = profiler.select_parts(rows, "timeouts")
    assert len(timeouts) == 7
    assert {row["primary_cause"] for row in timeouts} == {"timeout", "worker"}


def test_stage_times_cover_the_seven_wave5_timeout_parts():
    rows = _rows(STAGE_TIMES)
    seen = {row["part_id"] for row in rows}
    wave5 = _rows(WAVE5_PARTS)
    timeouts = {
        row["sha256"] for row in wave5 if row["primary_cause"] in {"timeout", "worker"}
    }
    assert len(timeouts) == 7
    assert timeouts <= seen


def test_hotspot_stage_rows_equal_the_stage_times_sum():
    checker = _checker()
    _header, stage_rows = checker.read_rows(STAGE_TIMES)
    _header, hotspot_rows = checker.read_rows(HOTSPOTS)
    assert checker.check_hotspots(hotspot_rows, stage_rows) == []
    sums = checker._stage_sums(stage_rows)
    by_stage = {
        row["stage"]: float(row["inclusive_s"])
        for row in hotspot_rows
        if row["kind"] == "stage"
    }
    assert set(by_stage) == set(sums)
    for stage, (value, _parts) in sums.items():
        assert abs(by_stage[stage] - value) < 1e-3


def test_equivalence_csv_is_all_identical_with_hashes_where_emitted():
    _header, rows = _checker().read_rows(EQUIVALENCE)
    assert len(rows) == 60
    assert len({row["part_id"] for row in rows}) == 60
    assert all(row["identical"] == "1" for row in rows)
    for row in rows:
        assert row["status_before"] == row["status_after"]
        assert row["faces_before"] == row["faces_after"]
        assert row["step_sha256_before"] == row["step_sha256_after"]
        if row["status_before"] == "exact_ok":
            assert len(row["step_sha256_before"]) == 64
        else:
            assert row["step_sha256_before"] == ""


def test_checker_rejects_stage_and_hotspot_drift():
    checker = _checker()
    stage_rows, hotspot_rows, equivalence_rows = checker._fixture()
    assert checker.check_stage_times(stage_rows) == []
    assert checker.check_hotspots(hotspot_rows, stage_rows) == []
    assert checker.check_equivalence(equivalence_rows, expected_rows=2) == []

    bad_stage = [dict(row) for row in stage_rows]
    bad_stage[0]["stage"] = "made-up-stage"
    assert any(
        "unknown stage" in failure for failure in checker.check_stage_times(bad_stage)
    )

    bad_sum = [dict(row) for row in hotspot_rows]
    bad_sum[0]["inclusive_s"] = "0.0"
    assert any(
        "inclusive_s" in failure
        for failure in checker.check_hotspots(bad_sum, stage_rows)
    )

    bad_equivalence = [dict(row) for row in equivalence_rows]
    bad_equivalence[0]["faces_after"] = "99"
    assert any(
        "identical" in failure
        for failure in checker.check_equivalence(bad_equivalence, expected_rows=2)
    )
