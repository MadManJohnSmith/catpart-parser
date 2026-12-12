"""CI-safe pins for the dyn-279 no-rerun exact-count reconciliation.

Regenerates the estimate into a tmp file and compares byte-for-byte
with the committed CSV, then pins the two accounting anchors and the
zero-overlap finding. All inputs are committed CSVs; no corpus payload
is read and no corpus run is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "estimate_dyn279_exact_refresh.py"
ESTIMATE = ROOT / "docs" / "evidence" / "data" / "dyn-279-exact-estimate.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_regeneration_matches_committed_csv(tmp_path: Path) -> None:
    out = tmp_path / "estimate.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out.read_text(encoding="utf-8") == ESTIMATE.read_text(encoding="utf-8")


def test_headline_anchors_and_interval() -> None:
    rows = {row["row_id"]: row for row in _rows(ESTIMATE)}
    assert rows["baseline_dyn125"]["notes"].startswith("530/1381 = 38.3780%")
    assert rows["causal_same_base_sum"]["notes"].startswith("563/1381 = 40.7676%")
    assert rows["dyn125_anchored_sum"]["notes"].startswith("579/1381 = 41.9261%")
    interval = rows["reconciliation_interval"]["notes"]
    assert interval.startswith("[563, 579] of 1381")
    assert "NOT a confidence interval and NOT bounds on a rerun" in interval


def test_ticket_gains_and_zero_overlaps() -> None:
    rows = {row["row_id"]: row for row in _rows(ESTIMATE)}
    assert [rows[k]["gained_vs_same_base"] for k in ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2")] == [
        "6",
        "23",
        "2",
        "2",
    ]
    assert all(rows[k]["lost_vs_same_base_measured"] == "0" for k in ("dyn126", "dyn128p2", "dyn131p2", "dyn134p2"))
    overlaps = rows["gained_set_overlaps"]["notes"]
    assert "=1" not in overlaps
    assert overlaps.count("=0") == 12
