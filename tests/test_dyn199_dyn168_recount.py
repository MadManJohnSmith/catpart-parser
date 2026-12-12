"""CI-safe pin for the dyn-199 independent recount of dyn-168.

Regenerates the recount checks into a tmp file and compares
byte-for-byte with the committed checks CSV. Every dyn-168 headline
figure must MATCH; the recount reads only the committed dyn-168 CSV,
the corpus manifest and the shipped ``NOISE_REL`` constant.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "audit_dyn168_recount.py"
DATA = ROOT / "docs" / "evidence" / "data"
CHECKS = DATA / "dyn-199-dyn168-recount-checks.csv"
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
    assert out.read_text(encoding="utf-8") == CHECKS.read_text(encoding="utf-8")


def test_every_check_matches() -> None:
    rows = _rows(CHECKS)
    assert len(rows) == 109
    assert all(r["result"] == "MATCH" for r in rows)


def test_dyn168_headline_figures_recounted() -> None:
    rows = _rows(DYN168)
    assert len(rows) == 42
    by = {(r["stage"], r["metric"]): r["value"] for r in rows}
    # Locator body and pool walk.
    assert "body_bytes=24685851" in rows[5]["detail"]
    assert by[("pool-decoder", "pool_vertices")] == "93522"
    assert by[("pool-decoder", "pool_groups")] == "3"
    # Absorption: global distinct vs flat walked, gap of 4 duplicates.
    assert by[("mixedwrite-absorption", "distinct_pool_vertices")] == "93518"
    assert "missing=1" in by[("mixedwrite-absorption", "rep0")]
    assert "elem=64538" in by[("mixedwrite-absorption", "rep0")]
    assert "distinct=64539" in by[("mixedwrite-absorption", "rep0")]
    # Shadow rep0 triangulation and the empty-mesh tail.
    assert "triangles=129208" in by[("shadow-waiver", "rep0_triangulation")]
    assert "manifold=False" in by[("shadow-waiver", "rep0_triangulation")]
    assert "degenerate=1" in by[("shadow-waiver", "rep0_triangulation")]
    assert by[("mesh", "l2_failed_check")] == "empty-mesh"
