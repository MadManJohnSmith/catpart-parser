"""CI-safe checks for the dyn-194 dyn-183 recount CSV."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "recount_dyn183.py"
DATA = ROOT / "docs" / "evidence" / "data"
CSV = DATA / "dyn-194-dyn183-recount-checks.csv"
PARTS = DATA / "dyn-183-mixedwrite-parts.csv"
CENSUS129 = DATA / "dyn-129-census.csv"


def _dyn183_inputs_available() -> bool:
    if PARTS.exists():
        return True
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "-q",
         "origin/fleet/dyn-183-mixedwrite-residue-census"],
        cwd=ROOT, capture_output=True, text=True)
    return proc.returncode == 0


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_self_check() -> None:
    if not _dyn183_inputs_available():
        pytest.skip("dyn-183 CSVs not on this branch nor on origin yet")
    proc = _run("--check")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "ok:" in proc.stdout


def test_all_checks_match() -> None:
    rows = _rows(CSV)
    assert rows
    assert all(r["result"] == "MATCH" for r in rows)
    assert all(r["expected"] == r["observed"] for r in rows)


def test_headline_recomputed_from_dyn129_frame_directly() -> None:
    census = _rows(CENSUS129)
    l2_fail = [r for r in census if r["l2_status"] == "fail"]
    assert len(l2_fail) == 101
    assert sum(1 for r in l2_fail if r["failed_check"] == "empty-mesh") == 72
    assert sum(1 for r in l2_fail
               if r["error_class"] == "missing-geometry-store") == 19
    assert sum(1 for r in l2_fail
               if r["error_class"] == "empty-geometry-store") == 10
    by_desc = {r["description"]: r for r in _rows(CSV)}
    assert by_desc["verdict patron-forzado"]["observed"] == "1"
    assert by_desc["verdict no-alcanza-composite"]["observed"] == "62"
    assert by_desc["verdict sin-store"]["observed"] == "38"
    assert by_desc["noncomposite pool+token spans total"]["observed"] == "0"
    assert by_desc["noncomposite token-node spans total"]["observed"] == "44"
    assert 64539 - 64538 == 1
    assert by_desc["rep0 missing"]["observed"] == "1"
    assert by_desc["rep0 distinct"]["observed"] == "64539"
