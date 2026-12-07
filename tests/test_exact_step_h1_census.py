"""cp-03: H1 census + ceiling CSVs, CI-safe (no corpus, no w9-sub)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CENSUS = ROOT / "scripts" / "triage" / "exact_step_h1_census.py"
CHECKER = ROOT / "scripts" / "triage" / "check_exact_step_h1_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
BY_MARKER = DATA / "exact-step-h1-by-marker.csv"
CEILING = DATA / "exact-step-h1-ceiling.csv"
RATIO = DATA / "exact-step-h1-tr1700-ratio.csv"


def _run(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=ROOT, capture_output=True, text=True,
    )


def _rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_census_selftest():
    proc = _run(CENSUS, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_checker_selftest():
    proc = _run(CHECKER, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker():
    assert BY_MARKER.exists() and CEILING.exists() and RATIO.exists()
    proc = _run(CHECKER)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_by_marker_total_is_the_exact_sum_of_the_buckets():
    rows = _rows(BY_MARKER)
    assert rows[-1]["bucket"] == "TOTAL"
    buckets = rows[:-1]
    total = rows[-1]
    for column in ("parts", "groups", "triangles", "plane", "cylinder",
                   "unfit", "stored_normal", "decoded"):
        expected = sum(int(row[column]) for row in buckets)
        assert int(total[column]) == expected, (column, total[column], expected)


def test_ceiling_rows_are_internally_consistent():
    rows = {row["row"]: row for row in _rows(CEILING)}
    assert {"dev_parts_scanned", "dev_export_errors", "dev_closed",
            "dev_open_rescued_components", "dev_total"} <= set(rows)
    for name in ("dev_closed", "dev_open_rescued_components", "dev_total"):
        row = rows[name]
        breakdown = sum(int(row[column]) for column in (
            "planar_only", "planar_cyl", "unfit_with_bspline_bytes", "unfit_other"))
        assert int(row["parts_with_closed_shell"]) == breakdown, name
        assert int(row["parts"]) == int(row["parts_with_closed_shell"]), name
    # dev_total is the exact sum of the closed and rescued rows
    for column in ("parts", "parts_with_closed_shell", "planar_only",
                   "planar_cyl", "unfit_with_bspline_bytes", "unfit_other",
                   "unfit_with_a5_03_34", "unfit_with_e5_e7",
                   "unfit_with_33_37", "closed_shells"):
        expected = int(rows["dev_closed"][column]) + int(
            rows["dev_open_rescued_components"][column])
        assert int(rows["dev_total"][column]) == expected, column
    scanned = int(rows["dev_parts_scanned"]["parts"])
    errors = int(rows["dev_export_errors"]["parts"])
    assert scanned == 1381
    assert errors <= scanned


def test_ratio_rows_are_well_formed():
    rows = _rows(RATIO)
    assert rows
    statuses = {row["status"] for row in rows}
    assert statuses <= {"ok", "partial", "missing", "decode-failed"}
    for row in rows:
        if row["status"] in ("ok", "partial"):
            oracle = int(row["n_faces_oracle"])
            measured = int(row["n_facegroups_record"])
            ratio = float(row["ratio"])
            assert ratio == round(measured / oracle, 6), row
            expected = "1" if abs(ratio - 1.0) <= 0.10 else "0"
            assert row["within_10pct"] == expected, row
        else:
            assert row["ratio"] == "" and row["within_10pct"] == "", row
