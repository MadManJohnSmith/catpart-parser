"""CI-safe checks for the dyn-142 L1-failure deep-dive CSV."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "build_dyn142_l1_fails.py"
DATA = ROOT / "docs" / "evidence" / "data"
CSV = DATA / "dyn-142-l1-fails.csv"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _rows() -> list[dict[str, str]]:
    with CSV.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_self_check() -> None:
    proc = _run("--check")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "ok:" in proc.stdout


def test_shape_and_count() -> None:
    rows = _rows()
    assert len(rows) == 6
    assert {r["classification"] for r in rows} == {"crash", "missing-invariant"}
    assert sum(1 for r in rows if r["classification"] == "crash") == 1
    assert sum(1 for r in rows if r["classification"] == "missing-invariant") == 5
    assert all(r["magic_ok"] == "no" for r in rows)
    assert all(r["disposition"] == "honest-limit" for r in rows)
    assert all(r["root_cause"] == "non-catia-container (magic != V5_CFV2)" for r in rows)


def test_sorted_by_sha() -> None:
    rows = _rows()
    assert [r["sha256"] for r in rows] == sorted(r["sha256"] for r in rows)
