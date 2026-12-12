"""dyn-383: recount dyn-316's 91-check verdict on dyn-303 from the dyn-168 CSV.

Runs the dyn-383 recount script and pins its checks CSV; the corpus
binary is never reopened.
"""

import csv
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/recount_dyn383_dyn316_palmdown.py"
CHECKS = ROOT / "docs/evidence/data/dyn-383-dyn316-recount-checks.csv"


def test_dyn383_recount_reproduces_dyn316_91_of_91():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=ROOT, capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "91/91 checks MATCH"
    with CHECKS.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 91
    assert [row["check_id"] for row in rows] == [f"R{i:03d}" for i in range(1, 92)]
    assert Counter(row["result"] for row in rows) == {"MATCH": 91}
    assert all(row["observed"] == row["dyn316_claimed"] for row in rows)
    assert Counter(row["category"] for row in rows) == {
        "source": 5,
        "pool": 9,
        "rep": 26,
        "span": 7,
        "raise": 10,
        "vertex": 12,
        "shadow": 18,
        "tail": 4,
    }
    by_id = {row["check_id"]: row["observed"] for row in rows}
    assert by_id["R009"] == "93522"
    assert by_id["R012"] == "93518"
    assert by_id["R035"] == "1"
    assert by_id["R048"] == "(1, 93518)"
    assert by_id["R060"] == "2.15"
    assert by_id["R083"] == "187197"
