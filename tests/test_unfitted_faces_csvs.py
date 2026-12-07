"""dyn-27: unfitted-face taxonomy CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_unfitted_faces_csvs.py"
DIAG = ROOT / "scripts" / "triage" / "diag_unfitted_faces.py"
DATA = ROOT / "docs" / "evidence" / "data"
PER_PART = DATA / "unfitted-faces-per-part.csv"
FAMILIES = DATA / "unfitted-faces-families.csv"
GREEDY = DATA / "unfitted-faces-greedy-curve.csv"
WAVE4_PARTS = DATA / "exact-step-wave4-dev-parts.csv"

_CHECKER_MODULE = None
_DIAG_MODULE = None


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        _CHECKER_MODULE = _load(CHECKER, "check_unfitted_faces_csvs_under_test")
    return _CHECKER_MODULE


def _load_diag():
    global _DIAG_MODULE
    if _DIAG_MODULE is None:
        _DIAG_MODULE = _load(DIAG, "diag_unfitted_faces_under_test")
    return _DIAG_MODULE


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_checker_selftest():
    proc = _run("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker():
    assert PER_PART.exists() and FAMILIES.exists() and GREEDY.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_population_is_every_unfit_closed_shell_part():
    checker = _load_checker()
    parts = _rows(PER_PART)
    population = checker.wave4_population(WAVE4_PARTS)
    assert len(parts) == len(population) == 515
    assert {row["sha256"] for row in parts} == set(population)
    bands = {}
    for row in parts:
        bands[row["ceiling_class"]] = bands.get(row["ceiling_class"], 0) + 1
    assert bands == {"unfit_with_bspline_bytes": 206, "unfit_other": 309}
    assert checker.check_per_part(parts, population) == []


def test_families_and_greedy_are_exact_recomputations():
    checker = _load_checker()
    parts = _rows(PER_PART)
    families = _rows(FAMILIES)
    greedy = _rows(GREEDY)
    assert families == checker.families_from_parts(parts)
    denominators = checker.wave4_denominators(WAVE4_PARTS)
    assert greedy == checker.greedy_from_parts(parts, denominators)
    assert checker.check_families(families, parts) == []
    assert checker.check_greedy(greedy, parts, denominators) == []
    # The curve starts at the already-supported baseline and never loses parts.
    counts = [int(row["parts_surface_unlocked"]) for row in greedy]
    assert counts == sorted(counts)
    assert counts[0] == checker.baseline_unlocked(parts)
    assert greedy[0]["capability"] == "baseline"
    assert greedy[-1]["upper_bound_exact_valid"] == str(
        denominators["exact"]
        + int(greedy[-1]["parts_surface_unlocked"])
        - counts[0]
    )


def test_family_rows_cover_the_vocabulary():
    checker = _load_checker()
    families = _rows(FAMILIES)
    assert [row["family"] for row in families] == list(checker.FAMILIES)
    by_name = {row["family"]: row for row in families}
    for name in ("plane", "cylinder", "cone", "sphere", "torus"):
        assert by_name[name]["class"] in ("baseline", "analytic")
    assert by_name["revolution"]["class"] == "bspline-class"
    assert by_name["bspline"]["class"] == "bspline-class"
    assert by_name["none"]["class"] == "unclassified"
    assert by_name["none"]["parts_unlocked_alone"] == "0"
    assert by_name["none"]["marginal_unlocked"] == "0"


def test_diag_fitter_selftest_discriminates_synthetic_families():
    diag = _load_diag()
    assert diag.selftest() == []
    # The selftest is not vacuous: each case names a distinct expected family.
    expected = {name: family for name, _tri, family in diag._selftest_cases()}
    assert expected == {
        "plane": "plane",
        "cylinder": "cylinder",
        "cone": "cone",
        "sphere": "sphere",
        "torus": "torus",
        "revolution": "revolution",
        "freeform": "bspline",
    }
