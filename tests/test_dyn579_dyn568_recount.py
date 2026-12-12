"""dyn-579: recount dyn-568's 91-check verdict from the dyn-168 CSV.

Regenerates the checks CSV into a tmp file and compares it byte-for-byte
with the committed one; the corpus binary is never reopened.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (
    ROOT / "scripts" / "triage" / "recount_dyn579_dyn568_palmdown_shadow.py"
)
CHECKS = ROOT / "docs" / "evidence" / "data" / "dyn-579-dyn568-recount-checks.csv"


def _rows() -> list[dict[str, str]]:
    with CHECKS.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_dyn579_recount_reproduces_dyn568_91_of_91(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "91/91 checks MATCH"
    assert out.read_text(encoding="utf-8") == CHECKS.read_text(encoding="utf-8")


def test_every_check_matches_and_anchors_are_pinned() -> None:
    rows = _rows()
    assert len(rows) == 91
    assert [row["check_id"] for row in rows] == [f"R{i:03d}" for i in range(1, 92)]
    assert Counter(row["result"] for row in rows) == {"MATCH": 91}
    assert all(row["observed"] == row["dyn568_claimed"] for row in rows)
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
    assert by_id["R004"] == "3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183"
    assert by_id["R009"] == "93522"
    assert by_id["R012"] == "93518"
    assert by_id["R035"] == "1"
    assert by_id["R048"] == "(1, 93518)"
    assert by_id["R058"] == "[64404]"
    assert by_id["R060"] == "2.15"
    assert by_id["R083"] == "187197"
