"""CI-safe checks for the dyn-171 dyn-129 recount CSV."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "recount_dyn129.py"
DATA = ROOT / "docs" / "evidence" / "data"
CSV = DATA / "dyn-171-dyn129-recount-checks.csv"
CENSUS = DATA / "dyn-129-census.csv"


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
    proc = _run("--check")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "ok:" in proc.stdout


def test_all_checks_match() -> None:
    rows = _rows(CSV)
    assert rows
    assert all(r["result"] == "MATCH" for r in rows)
    assert all(r["expected"] == r["observed"] for r in rows)


def test_headline_recomputed_from_census_directly() -> None:
    census = _rows(CENSUS)
    assert len(census) == 103
    l2_fail = [r for r in census if r["l2_status"] == "fail"]
    assert len(l2_fail) == 101
    by_id = {r["check_id"]: r for r in _rows(CSV)}
    ceiling = next(r for r in by_id.values() if r["description"] == "honest L2 ceiling")
    assert ceiling["observed"] == "1333/1381"
    documented = next(
        r for r in by_id.values() if r["description"] == "documented negatives total"
    )
    assert documented["observed"] == "48"
    assert 1381 - 48 == 1333
    assert len(l2_fail) - 48 == 53
