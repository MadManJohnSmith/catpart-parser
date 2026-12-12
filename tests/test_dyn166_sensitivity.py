"""dyn-166: sensitivity audit of the dyn-141 estimator, CI-safe."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
DATA = ROOT / "docs" / "evidence" / "data"
BUILDER = TRIAGE / "build_dyn166_dyn141_sensitivity.py"

sys.path.insert(0, str(TRIAGE))
_SPEC = importlib.util.spec_from_file_location(
    "build_dyn166_under_test", BUILDER)
_BUILDER = importlib.util.module_from_spec(_SPEC)
sys.modules["build_dyn166_under_test"] = _BUILDER
_SPEC.loader.exec_module(_BUILDER)

SCENARIOS = (
    "baseline_uniform", "step_rate_min", "step_rate_max",
    "cause_min_marginal", "cause_max_marginal",
    "rate_measured_dyn126", "rate_measured_min_bound",
    "rate_measured_max_bound", "rate_zero",
)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _scenario(name: str) -> list[dict[str, str]]:
    return [row for row in _rows(DATA / _BUILDER.OUT_SCENARIOS)
            if row["scenario"] == name]


def test_builder_reproduces_committed_csvs(tmp_path: Path):
    _BUILDER.write_tables(tmp_path)
    for name in (_BUILDER.OUT_SCENARIOS.name, _BUILDER.OUT_PER_STEP.name,
                 _BUILDER.OUT_PER_STEP_CAUSE.name,
                 _BUILDER.OUT_WITNESSES.name):
        assert (tmp_path / name).read_bytes() == (DATA / name).read_bytes(), name
    assert all("dyn-141" not in path.name
               for path in _BUILDER.build_tables())


def test_builder_check_and_selftest():
    for args in (["--selftest"], ["--check"]):
        proc = subprocess.run(
            [sys.executable, str(BUILDER), *args],
            cwd=ROOT, capture_output=True, text=True)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "ok" in proc.stdout


def test_scenarios_cover_every_cause_and_keep_the_failed_population():
    rows = _rows(DATA / _BUILDER.OUT_SCENARIOS)
    assert len(rows) == 72
    assert {row["scenario"] for row in rows} == set(SCENARIOS)
    assert len({row["cause"] for row in rows}) == 8
    for name in SCENARIOS:
        subset = _scenario(name)
        assert len(subset) == 8
        assert sum(int(row["failed_assignments"]) for row in subset) == 507


def test_baseline_reproduces_dyn141_and_bounds_sandwich_it():
    baseline = {row["cause"]: float(row["scenario_value"])
                for row in _scenario("baseline_uniform")}
    dyn141 = {
        row["cause"]: float(row["estimated_oracle_faces_behind_cause"])
        for row in _rows(DATA / "dyn-141-cause-ranking.csv")}
    assert set(baseline) == set(dyn141)
    for cause, value in dyn141.items():
        assert abs(baseline[cause] - value) < 0.01
    assert abs(sum(baseline.values()) - 288083.4795) < 0.01

    low = {row["cause"]: float(row["scenario_value"])
           for row in _scenario("cause_min_marginal")}
    high = {row["cause"]: float(row["scenario_value"])
            for row in _scenario("cause_max_marginal")}
    for cause in baseline:
        assert low[cause] <= baseline[cause] <= high[cause]
    assert sum(low.values()) == 20299.0
    assert sum(high.values()) == 900492.0
    assert [row["cause"] for row in _scenario("baseline_uniform")
            if int(row["rank"]) == 1] == ["no-closed-shell"]


def test_step_rate_scenarios_keep_the_top_three():
    baseline = _scenario("baseline_uniform")
    top3 = {row["cause"] for row in baseline if int(row["rank"]) <= 3}
    for name in ("step_rate_min", "step_rate_max"):
        subset = _scenario(name)
        assert {row["cause"] for row in subset if int(row["rank"]) <= 3} == top3


def test_per_step_bounds_reconcile_and_are_ordered():
    rows = _rows(DATA / _BUILDER.OUT_PER_STEP)
    assert len(rows) == 9
    assert sum(int(row["assignments"]) for row in rows) == 710
    assert sum(int(row["failed_assignments"]) for row in rows) == 507
    assert abs(sum(float(row["found_oracle_faces"]) for row in rows)
               - 433380.0) < 0.01
    assert abs(sum(float(row["uniform_failed_pool_faces"]) for row in rows)
               - 288083.4795) < 0.01
    assert sum(float(row["min_failed_pool_faces"]) for row in rows) == 49920.0
    assert sum(float(row["max_failed_pool_faces"]) for row in rows) == 424794.0
    assert sum(float(row["min_rate_failed_pool_faces"])
               for row in rows) == 6509.0
    assert sum(float(row["max_rate_failed_pool_faces"])
               for row in rows) == 2755248.0
    for row in rows:
        minimum = float(row["min_failed_pool_faces"])
        maximum = float(row["max_failed_pool_faces"])
        uniform = float(row["uniform_failed_pool_faces"])
        min_rate = float(row["min_rate_failed_pool_faces"])
        max_rate = float(row["max_rate_failed_pool_faces"])
        assert min_rate <= minimum <= uniform <= maximum <= max_rate


def test_per_step_cause_bounds_sandwich_baseline():
    rows = _rows(DATA / _BUILDER.OUT_PER_STEP_CAUSE)
    assert len(rows) == 29
    for row in rows:
        baseline = float(row["baseline_uniform_faces"])
        assert float(row["min_bound_faces"]) <= baseline
        assert baseline <= float(row["max_bound_faces"])


def test_measured_rate_scenario_is_one_cause_and_zero_rate_is_degenerate():
    measured = {row["cause"]: row for row in _scenario("rate_measured_dyn126")}
    assert abs(float(measured["no-closed-shell"]["scenario_value"])
               - 11240.0235) < 0.01
    assert int(measured["no-closed-shell"]["rank"]) == 1
    for cause, row in measured.items():
        if cause != "no-closed-shell":
            assert float(row["scenario_value"]) == 0.0
            assert int(row["rank"]) == 2
            assert int(row["rank_tied"]) == 7
    low = {row["cause"]: float(row["scenario_value"])
           for row in _scenario("rate_measured_min_bound")}
    high = {row["cause"]: float(row["scenario_value"])
            for row in _scenario("rate_measured_max_bound")}
    assert abs(low["no-closed-shell"] - 710.7) < 0.01
    assert abs(high["no-closed-shell"] - 23649.48) < 0.01
    assert all(low[cause] == 0.0 for cause in low
               if cause != "no-closed-shell")
    assert all(high[cause] == 0.0 for cause in high
               if cause != "no-closed-shell")
    zero = _scenario("rate_zero")
    assert all(float(row["scenario_value"]) == 0.0 for row in zero)
    assert all(int(row["rank"]) == 1 for row in zero)
    assert all(int(row["rank_tied"]) == 8 for row in zero)
    assert all(row["share_of_scenario_total"] == "" for row in zero)


def test_witnesses_are_feasible_rank_flips():
    rows = _rows(DATA / _BUILDER.OUT_WITNESSES)
    assert len(rows) == 24
    by_witness = {}
    for name in ("baseline_uniform", "swap_no_closed_vs_unfitted",
                 "loop_role_in_top3"):
        subset = [row for row in rows if row["witness"] == name]
        assert len(subset) == 8
        assert sum(int(row["failed_assignments"]) for row in subset) == 507
        by_witness[name] = {row["cause"]: float(row["faces"])
                            for row in subset}
    swap = by_witness["swap_no_closed_vs_unfitted"]
    assert swap["unfitted-faces"] == 228006.0
    assert swap["no-closed-shell"] == 11845.0
    assert swap["unfitted-faces"] > swap["no-closed-shell"]
    loop = by_witness["loop_role_in_top3"]
    assert loop["loop-role-undecided"] == 43264.0
    assert loop["edge-spline-exceeded"] == 3320.0
    assert loop["loop-role-undecided"] > loop["edge-spline-exceeded"]
