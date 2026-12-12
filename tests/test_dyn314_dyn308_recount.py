"""CI-safe pins for the dyn-314 independent recount of dyn-308.

Regenerates the checks CSV into a tmp file and compares it
byte-for-byte with the committed CSV, then pins every check MATCH,
the [563, 579] interval, causal gains 6/23/2/2 and zero sha256
overlaps in 18 pairs. Inputs are committed CSVs only; no corpus
payload is read and no corpus run is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "recount_dyn314_dyn308_from_summaries.py"
CHECKS = ROOT / "docs" / "evidence" / "data" / "dyn-314-dyn308-recount-checks.csv"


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


def test_all_checks_match_and_interval_is_pinned() -> None:
    rows = _rows(CHECKS)
    assert len(rows) == 115
    assert {row["result"] for row in rows} == {"MATCH"}
    by_description = {row["description"]: row for row in rows}
    interval = by_description["reconciliation interval (dyn-308 claimed)"]
    assert interval["expected"] == "[563, 579]"
    assert interval["observed"] == "[563, 579]"
    assert by_description["causal components (dyn-308 claimed)"]["observed"] == (
        "530 + 6 + 23 + 2 + 2"
    )
    assert by_description["anchored components (dyn-308 claimed)"]["observed"] == (
        "530 + 10 + 34 + 3 + 2"
    )


def test_ticket_gains_and_zero_overlaps() -> None:
    rows = _rows(CHECKS)
    for ticket, causal in (("dyn126", "6"), ("dyn128p2", "23"),
                            ("dyn131p2", "2"), ("dyn134p2", "2")):
        gain_rows = [
            row for row in rows
            if row["category"] == f"{ticket}_join_dyn308"
            and row["description"] == "gained vs same-base (dyn-308 claimed)"
        ]
        assert len(gain_rows) == 1
        assert gain_rows[0]["observed"] == causal
    overlaps = [row for row in rows if row["category"].startswith("overlap_")]
    assert len(overlaps) == 18
    assert all(row["observed"] == "0" for row in overlaps)
