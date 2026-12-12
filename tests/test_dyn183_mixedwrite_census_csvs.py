"""dyn-183: mixed-write absorption-residue CSVs, CI-safe (no corpus)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "triage" / "build_dyn183_mixedwrite_census.py"
DATA = ROOT / "docs/evidence/data"
PARTS = DATA / "dyn-183-mixedwrite-parts.csv"
REPS = DATA / "dyn-183-mixedwrite-reps.csv"
SUMMARY = DATA / "dyn-183-mixedwrite-summary.csv"
CENSUS = DATA / "dyn-129-census.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_committed_csvs_pass_check():
    result = subprocess.run(
        [sys.executable, str(BUILDER), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def test_frame_is_the_dyn129_l2_failures():
    frame = {
        row["sha256"] for row in _rows(CENSUS) if row["l2_status"] == "fail"
    }
    parts = _rows(PARTS)
    assert {row["sha256"] for row in parts} == frame
    assert len(parts) == 101


def test_verdict_population_and_forced_pattern():
    parts = _rows(PARTS)
    verdicts: dict[str, int] = {}
    for row in parts:
        verdicts[row["verdict"]] = verdicts.get(row["verdict"], 0) + 1
    assert verdicts == {
        "sin-store": 38,
        "no-alcanza-composite": 62,
        "patron-forzado": 1,
    }

    reps = _rows(REPS)
    assert len(reps) == 3
    forced = [rep for rep in reps if rep["rep_class"] == "patron-forzado"]
    assert len(forced) == 1
    rep0 = forced[0]
    assert "PalmDown5motors2" in rep0["path"]
    assert rep0["distinct"] == "64539"
    assert rep0["elem"] == "64538"
    assert rep0["missing"] == "1"
    assert rep0["surplus_distinct_minus_elem"] == "1"
    assert rep0["pts"] == rep0["elem"] == "64538"

    summary = {row["metric"]: row["value"] for row in _rows(SUMMARY)}
    assert summary["frame_parts"] == "101"
    assert summary["forced_parts_died_at_absorption"] == "1"
    assert summary["noncomposite_pool_token_spans_total"] == "0"
    assert summary["palmdown_verdict"] == "patron-forzado"
