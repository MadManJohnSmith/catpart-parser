"""CI-safe pins for the dyn-328 independent recount of dyn-314.

Regenerates the checks CSV into a tmp file and compares it
byte-for-byte with the committed CSV, then pins every check MATCH,
the [563, 579] interval, causal gains 6/23/2/2 and zero overlaps in
18 pairs.  Inputs are committed CSVs only; no corpus payload is read
and no corpus run is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "recount_dyn328_dyn314_from_raw_statuses.py"
CHECKS = ROOT / "docs" / "evidence" / "data" / "dyn-328-dyn314-recount-checks.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_regeneration_matches_committed_csv(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out.read_text(encoding="utf-8") == CHECKS.read_text(encoding="utf-8")


def test_all_checks_match_and_key_figures_are_pinned() -> None:
    rows = _rows(CHECKS)
    assert len(rows) == 124
    assert {row["result"] for row in rows} == {"MATCH"}
    by_description = {row["description"]: row for row in rows}
    interval = by_description["reconciliation interval (dyn-314 claimed)"]
    assert interval["expected"] == "[563, 579]"
    assert interval["observed"] == "[563, 579]"
    assert by_description["causal total baseline plus gains (dyn-314 claimed)"]["observed"] == "563"
    assert by_description["anchored total baseline plus gains (dyn-314 claimed)"]["observed"] == "579"
    assert by_description["baseline exact_ok (dyn-314 claimed)"]["observed"] == "530"


def test_ticket_gains_and_zero_overlaps() -> None:
    rows = _rows(CHECKS)
    for ticket, causal, anchored in (
        ("dyn126", "6", "10"),
        ("dyn128p2", "23", "34"),
        ("dyn131p2", "2", "3"),
        ("dyn134p2", "2", "2"),
    ):
        causal_rows = [
            row for row in rows
            if row["category"] == f"{ticket}_join_dyn314"
            and row["description"] == "causal gained (dyn-314 claimed)"
        ]
        assert len(causal_rows) == 1
        assert causal_rows[0]["observed"] == causal
        anchored_rows = [
            row for row in rows
            if row["category"] == f"{ticket}_join_dyn314"
            and row["description"] == "anchored gained (dyn-314 claimed)"
        ]
        assert len(anchored_rows) == 1
        assert anchored_rows[0]["observed"] == anchored
    overlaps = [row for row in rows if row["category"].startswith("overlap_")]
    assert len(overlaps) == 18
    assert all(row["observed"] == "0" for row in overlaps)
