"""CI-safe pin for the dyn-274 recount of dyn-168 (PalmDown absorption).

Regenerates the checks from the committed dyn-168 CSV and compares
byte-for-byte with the committed checks CSV; every check must MATCH.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "recount_dyn274_palmdown_absorption.py"
CHECKS = ROOT / "docs" / "evidence" / "data" / "dyn-274-dyn168-recount-checks.csv"


def test_regeneration_matches_committed_checks(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out.read_text(encoding="utf-8") == CHECKS.read_text(encoding="utf-8")


def test_every_check_matches() -> None:
    with CHECKS.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 69
    assert {row["result"] for row in rows} == {"MATCH"}
