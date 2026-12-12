"""dyn-141: TR-1700 export-gap CSV family, CI-safe."""

from __future__ import annotations

import csv
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "evidence" / "data"
BUILDER = ROOT / "scripts" / "triage" / "build_dyn141_export_gap.py"
PER_STEP = DATA / "dyn-141-per-step.csv"
PER_STEP_CAUSE = DATA / "dyn-141-per-step-cause.csv"
RANKING = DATA / "dyn-141-cause-ranking.csv"
DEV_COMPARE = DATA / "dyn-141-dev-compare.csv"
WAVE6_PER_STEP = DATA / "issue83-wave6-per-step.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def test_builder_selftest_and_check():
    for args in (["--selftest"], ["--check"]):
        proc = subprocess.run(
            [sys.executable, str(BUILDER), *args],
            cwd=ROOT, capture_output=True, text=True)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "ok" in proc.stdout


def test_per_step_reconciles_with_wave6_and_join():
    per_step = _rows(PER_STEP)
    wave6 = {row["step_file"]: row for row in _rows(WAVE6_PER_STEP)}
    assert len(per_step) == 9
    assert sum(int(r["assignments_join_expanded"]) for r in per_step) == 710
    assert sum(int(r["parts_exported"]) for r in per_step) == 203
    assert sum(int(r["parts_failed"]) for r in per_step) == 507
    assert sum(int(r["oracle_faces_join"]) for r in per_step) == 442668
    for row in per_step:
        source = wave6[row["step_file"]]
        assert int(row["assignments_join_expanded"]) == int(
            source["parts_total"])
        assert int(row["oracle_faces_join"]) == int(
            source["oracle_faces_total"])
        assert int(row["found_oracle_faces"]) + int(
            row["notfound_oracle_faces"]) == int(row["oracle_faces_join"])


def test_per_step_cause_sums_to_failed_per_step_and_ranking():
    per_step_cause = _rows(PER_STEP_CAUSE)
    failed_by_step = Counter()
    faces_by_cause: Counter[str] = Counter()
    for row in per_step_cause:
        failed_by_step[row["step_file"]] += int(row["failed_assignments"])
        faces_by_cause[row["cause"]] += float(
            row["estimated_oracle_faces_behind_cause"])
    for row in _rows(PER_STEP):
        assert failed_by_step[row["step_file"]] == int(row["parts_failed"])
    ranking = _rows(RANKING)
    assert sum(int(r["failed_assignments"]) for r in ranking) == 507
    assert [r["cause"] for r in ranking[:3]] == [
        "no-closed-shell", "unfitted-faces", "edge-spline-exceeded"]
    for row in ranking:
        assert abs(float(row["estimated_oracle_faces_behind_cause"])
                   - faces_by_cause[row["cause"]]) < 0.01
    top = ranking[0]
    assert float(top["measured_recovery_fraction"]) == 0.06
    assert abs(float(top["estimated_faces_at_measured_rate"])
               - 0.06 * float(top["estimated_oracle_faces_behind_cause"])
               ) < 0.01


def test_dev_compare_shares_and_no_exact_ok_row():
    dev = _rows(DEV_COMPARE)
    assert all(row["cause"] != "exact_ok" for row in dev)
    by_cause = {row["cause"]: row for row in dev}
    assert int(by_cause["no-closed-shell"]["dev_count"]) == 311
    assert int(by_cause["unfitted-faces"]["dev_count"]) == 298
    assert int(by_cause["edge-spline-exceeded"]["dev_count"]) == 134
    # Share of failures: TR-1700 no-closed-shell is heavier than dev.
    assert float(by_cause["no-closed-shell"]["share_delta_pp"]) > 18.0
    assert float(by_cause["unfitted-faces"]["share_delta_pp"]) < -9.0
    assert sum(int(r["tr_failed_assignments"]) for r in dev) == 507
