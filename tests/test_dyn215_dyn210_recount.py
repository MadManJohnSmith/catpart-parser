"""CI-safe pin for the dyn-215 independent recount of dyn-210.

Regenerates the dyn-215 checks into a tmp file and compares
byte-for-byte with the committed checks CSV.  The first 122 dyn-215
rows reproduce dyn-210's checks exactly (expected from dyn-210,
observed recomputed from the committed dyn-168 CSV, the corpus
manifest and the shipped ``NOISE_REL`` constant); the remaining
rows pin the dyn-210 artefact itself.  No corpus payload is read.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "audit_dyn210_recount.py"
DATA = ROOT / "docs" / "evidence" / "data"
CHECKS215 = DATA / "dyn-215-dyn210-recount-checks.csv"
CHECKS210 = DATA / "dyn-210-dyn199-recount-checks.csv"
CHECKS199 = DATA / "dyn-199-dyn168-recount-checks.csv"
DYN168 = DATA / "dyn-168-palmdown-downstream.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_regeneration_matches_committed_checks(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out.read_text(encoding="utf-8") == CHECKS215.read_text(encoding="utf-8")


def test_every_check_matches() -> None:
    rows = _rows(CHECKS215)
    assert len(rows) == 136
    assert all(r["result"] == "MATCH" for r in rows)


def test_first_122_rows_reproduce_dyn210_checks() -> None:
    rows215 = _rows(CHECKS215)
    rows210 = _rows(CHECKS210)
    rows199 = _rows(CHECKS199)
    assert len(rows210) == 122
    assert len(rows199) == 109
    assert rows215[:122] == rows210
    assert rows210[:109] == rows199


def test_dyn168_headline_figures_recounted() -> None:
    rows = _rows(DYN168)
    assert len(rows) == 42
    by = {(r["stage"], r["metric"]): r["value"] for r in rows}
    assert "body_bytes=24685851" in rows[5]["detail"]
    assert by[("pool-decoder", "pool_vertices")] == "93522"
    assert by[("mixedwrite-absorption", "distinct_pool_vertices")] == "93518"
    # 93,522 walked - 93,518 distinct = 4 cross-group duplicates,
    # and sum(per-rep distinct) - global distinct = 4 as well.
    assert 93522 - 93518 == 4
    assert 64539 + 14490 + 14493 - 93518 == 4
    assert "elem=64538" in by[("mixedwrite-absorption", "rep0")]
    assert "distinct=64539" in by[("mixedwrite-absorption", "rep0")]
    assert "missing=1" in by[("mixedwrite-absorption", "rep0")]
    assert "triangles=129208" in by[("shadow-waiver", "rep0_triangulation")]
    assert "degenerate=1" in by[("shadow-waiver", "rep0_triangulation")]
    assert "manifold=False" in by[("shadow-waiver", "rep0_triangulation")]
    assert by[("mesh", "l2_failed_check")] == "empty-mesh"
