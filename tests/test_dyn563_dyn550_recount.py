"""CI-safe pins for the dyn-563 recount of dyn-550's recount of dyn-525.

The checks CSV is regenerated into a tmp file and compared byte-for-byte with
the committed one, then the derived anchors are pinned: every check MATCH,
the honest L2 ceiling 1333/1381, 48 documented negatives and 53 remaining open
failures. Only committed CSVs under ``docs/evidence/data`` and ``manifests``
are read; no corpus payload is opened and no corpus run is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts" / "triage"
          / "recount_dyn563_dyn550_from_census_manifest.py")
CHECKS = (ROOT / "docs" / "evidence" / "data"
          / "dyn-563-dyn550-recount-checks.csv")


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
    assert len(rows) == 110
    assert {row["result"] for row in rows} == {"MATCH"}
    by_description = {row["description"]: row for row in rows}
    assert by_description["honest L2 ceiling"]["observed"] == "1333/1381"
    assert by_description["documented negatives"]["observed"] == "48"
    assert by_description["remaining open"]["observed"] == "53"


def test_dispositions_causes_and_reference_join_are_pinned() -> None:
    rows = _rows()
    by_description = {row["description"]: row for row in rows}
    assert by_description["dispositions"]["observed"] == "39+25+21+10+2+6"
    assert by_description["L2 causes"]["observed"] == "72+19+10"
    assert by_description["joined reference dispositions"]["observed"] == "39+5"


def test_dyn550_join_category_is_present() -> None:
    rows = _rows()
    joined = [row for row in rows if row["category"] == "dyn550_join"]
    assert len(joined) == 29
    assert {row["result"] for row in joined} == {"MATCH"}
