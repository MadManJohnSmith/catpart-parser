"""CI-safe pin for the dyn-291 recount of the dyn-168 PalmDown absorption claim.

Regenerates the checks into a tmp file and compares byte-for-byte with the
committed checks CSV; every check must MATCH.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "recount_dyn291_palmdown_unabsorbed.py"
CHECKS = ROOT / "docs" / "evidence" / "data" / "dyn-291-dyn274-recount-checks.csv"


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
    assert len(rows) == 88
    assert {r["result"] for r in rows} == {"MATCH"}
