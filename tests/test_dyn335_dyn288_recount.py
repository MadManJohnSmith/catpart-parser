"""CI-safe pins for the dyn-335 independent recount of dyn-288.

Regenerates the checks CSV into a tmp file and compares byte-for-byte with
the committed CSV, then pins that every check is MATCH and that the derived
anchors are the honest L2 ceiling 1333/1381, 48 documented negatives and 53
remaining open failures. All inputs are committed CSVs under
``docs/evidence/data`` and ``manifests``; no corpus payload is read and no
corpus run is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "audit_dyn335_dyn288_recount.py"
CHECKS = ROOT / "docs" / "evidence" / "data" / "dyn-335-dyn288-recount-checks.csv"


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


def test_all_checks_match_and_ceiling_is_pinned() -> None:
    rows = _rows(CHECKS)
    assert len(rows) == 94
    assert {row["result"] for row in rows} == {"MATCH"}
    by_description = {row["description"]: row for row in rows}
    ceiling = by_description["honest L2 ceiling"]
    assert ceiling["expected"] == "1333/1381"
    assert ceiling["observed"] == "1333/1381"
    negatives = by_description["documented negatives"]
    assert negatives["observed"] == "48"
    remaining = by_description["remaining open"]
    assert remaining["observed"] == "53"


def test_dispositions_and_causes_are_pinned() -> None:
    rows = _rows(CHECKS)
    by_description = {row["description"]: row for row in rows}
    assert by_description["dispositions"]["observed"] == "39+25+21+10+2+6"
    assert by_description["L2 causes"]["observed"] == "72+19+10"
    assert by_description["joined reference dispositions"]["observed"] == "39+5"
