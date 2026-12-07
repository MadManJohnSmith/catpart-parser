"""dyn-29: empty-mesh triage CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_empty_mesh_csvs.py"
DIAG = ROOT / "scripts" / "triage" / "diag_empty_mesh_parts.py"

_CHECKER_MODULE = None
_DIAG_MODULE = None


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        _CHECKER_MODULE = _load(CHECKER, "check_empty_mesh_csvs_under_test")
    return _CHECKER_MODULE


def _diag():
    global _DIAG_MODULE
    if _DIAG_MODULE is None:
        _DIAG_MODULE = _load(DIAG, "diag_empty_mesh_parts_under_test")
    return _DIAG_MODULE


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_checker_selftest():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr + result.stdout


def test_committed_csvs_pass():
    result = _run()
    assert result.returncode == 0, result.stderr + result.stdout


def test_committed_population_counts():
    checker = _checker()
    data = checker.check_all()
    assert len(data["parts"]) == 104
    classes = {row["structural_class"]: int(row["count"]) for row in data["classes"]}
    assert classes == {
        "curves-only": 25,
        "no-geometry-markers": 25,
        "see-body-records-unanchored": 25,
        "spec-tree-only": 19,
        "mesh-records-undecoded": 7,
        "placement-or-external-only": 3,
    }
    assert sum(classes.values()) == 104
    assert sum(1 for row in data["parts"] if row["gap_suspect"] == "gap") == 32
    sources = {row["source"] for row in data["parts"]}
    assert sources <= {"dev", "tr1700"}


def test_sheet_sample_aggregate():
    checker = _checker()
    rows = checker.check_all()["sheet"]
    assert len(rows) == 40
    assert {row["source"] for row in rows} <= {"dev", "tr1700"}
    assert sum(1 for row in rows if row["source"] == "dev") == 24
    assert sum(1 for row in rows if row["sheet_class"] == checker.SHEET_OPEN) == 34
    assert sum(1 for row in rows if row["sheet_class"] == checker.SHEET_CAP_CANDIDATE) == 6
    assert sum(1 for row in rows if row["sheet_class"] == checker.SHEET_SOLID_OPEN) == 0
    assert sum(int(row["closed_components_before"]) for row in rows) == 0


def test_checker_constants_match_diag():
    checker = _checker()
    diag = _diag()
    assert checker.PART_COLUMNS == diag.PART_COLUMNS
    assert checker.CLASS_COLUMNS == diag.CLASS_COLUMNS
    assert checker.SHEET_COLUMNS == diag.SHEET_COLUMNS
    assert checker.CLASS_ORDER == diag.CLASS_ORDER
    assert checker.GAP_SUSPECT == diag.GAP_SUSPECT
    assert checker.ENTROPY_WINDOW == diag.ENTROPY_WINDOW
    assert checker.SHEET_SAMPLE_SIZE == diag.SHEET_SAMPLE_SIZE
    assert checker.SHEET_SAMPLE_SEED == diag.SHEET_SAMPLE_SEED
