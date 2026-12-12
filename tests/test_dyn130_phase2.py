"""dyn-130 phase 2: Issue #83 re-run CSV family, CI-safe."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "evidence" / "data"
BUILDER = ROOT / "scripts" / "triage" / "build_dyn130_phase2_csvs.py"
PER_STEP = DATA / "dyn-130-phase2-per-step.csv"
SUMMARY = DATA / "dyn-130-phase2-summary.csv"
GATES = DATA / "dyn-130-phase2-gates.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _summary() -> dict[tuple[str, str], dict[str, str]]:
    return {(row["section"], row["key"]): row for row in _rows(SUMMARY)}


def _gates() -> dict[tuple[str, str], dict[str, str]]:
    return {(row["gate"], row["key"]): row for row in _rows(GATES)}


def test_builder_selftest():
    proc = subprocess.run(
        [sys.executable, str(BUILDER), "--selftest"],
        cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_family_covers_nine_steps_and_summary_totals_agree():
    per_step = _rows(PER_STEP)
    assert len(per_step) == 9
    summary = _summary()
    assert sum(int(row["faces_matched_halfcyl"]) for row in per_step) == int(
        summary[("faces", "matched_halfcyl")]["phase2_count"])
    assert sum(int(row["oracle_faces_total"]) for row in per_step) == int(
        summary[("faces", "oracle_total")]["phase2_count"])


def test_unmatched_reason_taxonomy_sums_to_unmatched_total():
    summary = _summary()
    reasons = sum(int(row["phase2_count"]) for (section, _key), row
                  in summary.items() if section == "unmatched_reason")
    assert reasons == int(summary[("faces", "unmatched_total")]["phase2_count"])


def test_gate_values_are_read_from_the_tables():
    summary = _summary()
    gates = _gates()
    offset = int(summary[("unmatched_reason",
                          "offset_or_radius_mismatch")]["phase2_count"])
    angle = int(summary[("unmatched_reason", "angle_mismatch")]["phase2_count"])
    assert int(gates[("gate2", "offset_plus_angle")]["measured"]) == (
        offset + angle)
    assert int(gates[("gate1", "frame_unaligned")]["measured"]) == int(
        summary[("unmatched_reason", "frame_unaligned")]["phase2_count"])
    assert int(gates[("gate3", "steps_over_50_halfcyl")]["measured"]) == int(
        summary[("verdict", "steps_over_50_halfcyl")]["phase2_count"])


def test_no_step_loses_matched_faces_against_wave6():
    gates = _gates()
    assert int(gates[("gate1", "steps_losing_matched_faces")]["measured"]) == 0
    assert int(gates[("gate1", "steps_losing_matched_faces")]["passed"]) == 1
    for row in _rows(PER_STEP):
        assert int(row["delta_vs_wave6"]) >= 0, row["step_file"]
        assert int(row["faces_matched_halfcyl"]) == (
            int(row["wave6_faces_matched_halfcyl"])
            + int(row["delta_vs_wave6"]))
