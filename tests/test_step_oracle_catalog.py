"""cp-01: CATIA STEP oracle catalog + join, CI-safe (no w9-sub needed)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "scripts" / "triage" / "step_oracle_catalog.py"
CHECKER = ROOT / "scripts" / "triage" / "check_catia_step_oracle_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
SUMMARY = DATA / "catia-step-oracle-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"


def _run(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=ROOT, capture_output=True, text=True,
    )


def test_catalog_selftest():
    proc = _run(CATALOG, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_checker_selftest():
    proc = _run(CHECKER, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker():
    assert SUMMARY.exists() and JOIN.exists()
    proc = _run(CHECKER)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_total_row_is_the_exact_sum_of_the_nine_rows():
    with SUMMARY.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 10, rows
    total = rows[-1]
    assert total["step_file"] == "TOTAL"
    parts = rows[:-1]
    assert len(parts) == 9
    assert len({r["step_file"] for r in parts}) == 9
    # every integer column of TOTAL must equal the sum of the nine rows
    for column in total:
        if column in ("step_file", "walk_root", "join_scale", "unit_clause",
                      "uncertainty_value", "occt_volume_status"):
            continue
        expected = sum(int(r[column] or 0) for r in parts)
        assert int(total[column]) == expected, (column, total[column], expected)


def test_join_rows_are_per_step_product():
    with JOIN.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows
    keys = [(r["step_file"], r["product_name"]) for r in rows]
    assert len(keys) == len(set(keys))
    for row in rows:
        assert row["ceiling_class"] in {
            "planar_only", "planar_cyl", "five_analytic",
            "analytic_plus_bspline", "other_surface",
        }
        assert int(row["catpart_found"]) in (0, 1)
