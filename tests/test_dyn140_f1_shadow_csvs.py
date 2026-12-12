"""CI-safe checks for the dyn-140 0xf1 shadow census CSV family."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/dyn140_f1_shadow_census.py"
CHECKER = ROOT / "scripts/triage/check_dyn140_csvs.py"
DATA = ROOT / "docs/evidence/data"
FILE_CSV = DATA / "dyn-140-f1-shadow-files.csv"
SEAM_CSV = DATA / "dyn-140-f1-shadow-seams.csv"


def _run(*arguments):
    return subprocess.run(
        [sys.executable, *map(str, arguments)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_checker_accepts_committed_csvs():
    result = _run(CHECKER)
    assert result.returncode == 0, result.stderr


def test_committed_family_shapes():
    with FILE_CSV.open(newline="", encoding="utf-8") as handle:
        files = list(csv.DictReader(handle))
    with SEAM_CSV.open(newline="", encoding="utf-8") as handle:
        seams = list(csv.DictReader(handle))
    assert len(files) == 84
    assert len(seams) == 3272
    # kind-1 identity: all evaluable kind-1 seams are exact
    k1_eval = [r for r in seams if r["f1_kind"] == "1" and r["evaluable"] == "1"]
    assert len(k1_eval) > 0
    assert all(r["exact"] == "1" for r in k1_eval)