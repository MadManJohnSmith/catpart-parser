"""CI-safe pins for the dyn-698 recount of dyn-683's recount of dyn-654.

The checks CSV is regenerated into a tmp file and compared byte-for-byte
with the committed one, then the derived anchors are pinned: all 109 of
dyn-683's checks MATCH, the honest L2 ceiling is 1333/1381, with 48
documented negatives and 53 remaining open failures. Only committed CSVs
under ``docs/evidence/data`` and ``manifests`` are read; no corpus payload
is opened and no corpus run is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts" / "triage"
          / "recount_dyn698_dyn683_from_census_manifest.py")
CHECKS = (ROOT / "docs" / "evidence" / "data"
          / "dyn-698-dyn683-recount-checks.csv")


def _rows() -> list[dict[str, str]]:
    with CHECKS.open(newline="", encoding="utf-8") as handle:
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


def test_every_check_matches_and_ceiling_is_pinned() -> None:
    rows = _rows()
    assert len(rows) == 109
    assert {row["result"] for row in rows} == {"MATCH"}
    by_description = {row["description"]: row for row in rows}
    assert by_description["honest L2 ceiling"]["recomputed"] == "1333/1381"
    assert by_description["honest L2 ceiling percent"]["recomputed"] == "96.5"
    assert by_description["documented negatives"]["recomputed"] == "48"
    assert by_description["remaining open"]["recomputed"] == "53"


def test_dispositions_causes_and_reference_join_are_pinned() -> None:
    rows = _rows()
    by_description = {row["description"]: row for row in rows}
    assert by_description["dispositions"]["recomputed"] == "39+25+21+10+2+6"
    assert by_description["L2 causes"]["recomputed"] == "72+19+10"
    assert by_description["joined reference dispositions"][
        "recomputed"] == "39+5"


def test_dyn589_join_category_is_present() -> None:
    rows = _rows()
    joined = [row for row in rows if row["category"] == "dyn589_join"]
    assert len(joined) == 29
    assert {row["result"] for row in joined} == {"MATCH"}
