"""dyn-55: open-shell residue CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_open_shell_residue_csvs.py"
DIAG = ROOT / "scripts" / "triage" / "diag_open_shell_residue.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "open-shell-residue-parts.csv"
SUMMARY = DATA / "open-shell-residue-summary.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_open_shell_residue_csvs_under_test", CHECKER
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _CHECKER_MODULE = module
    return _CHECKER_MODULE


def _run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_checker_selftest() -> None:
    proc = _run(CHECKER, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_diag_selftest() -> None:
    proc = _run(DIAG, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker() -> None:
    assert PARTS.exists() and SUMMARY.exists()
    proc = _run(CHECKER, "--summary")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_selection_is_exactly_50_31_29() -> None:
    checker = _load_checker()
    selection = checker.expected_selection()
    counts: dict[str, int] = {}
    for bucket in selection.values():
        counts[bucket] = counts.get(bucket, 0) + 1
    assert counts == {"weldable-crack": 50, "newly-exposed-unfitted": 31, "export-failed": 29}
    assert len(selection) == 110


def test_parts_csv_matches_the_selection() -> None:
    checker = _load_checker()
    rows = _rows(PARTS)
    assert len(rows) == 110
    assert {row["sha256"]: row["bucket"] for row in rows} == checker.expected_selection()


def test_summary_pins_the_headline_counts() -> None:
    metrics = {(row["bucket"], row["metric"]): row["value"] for row in _rows(SUMMARY)}
    assert metrics[("all", "n_parts")] == "110"
    for bucket, count in (
        ("weldable-crack", "50"),
        ("newly-exposed-unfitted", "31"),
        ("export-failed", "29"),
    ):
        assert metrics[(bucket, "n_parts")] == count
