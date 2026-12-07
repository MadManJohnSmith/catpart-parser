"""dyn-31: none-face diagnosis CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_none_faces_csvs.py"
DIAG = ROOT / "scripts" / "triage" / "diag_none_faces.py"
DATA = ROOT / "docs" / "evidence" / "data"
PER_FACE = DATA / "none-faces-per-face-sample.csv"
PER_PART = DATA / "none-faces-per-part.csv"
CLASSES = DATA / "none-faces-classes.csv"
GREEDY = DATA / "none-faces-greedy.csv"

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
        _CHECKER_MODULE = _load(CHECKER, "check_none_faces_csvs_under_test")
    return _CHECKER_MODULE


def _load_diag():
    global _DIAG_MODULE
    if _DIAG_MODULE is None:
        _DIAG_MODULE = _load(DIAG, "diag_none_faces_under_test")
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
    assert PER_FACE.exists() and PER_PART.exists() and CLASSES.exists() and GREEDY.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_classes_and_greedy_are_exact_recomputations():
    checker = _load_checker()
    parts = _rows(PER_PART)
    assert checker.check_per_part(parts) == []
    assert _rows(CLASSES) == checker.classes_from_parts(parts)
    assert _rows(GREEDY) == checker.greedy_from_parts(parts)


def test_sample_is_a_bounded_stratified_subset():
    checker = _load_checker()
    parts = _rows(PER_PART)
    sample = _rows(PER_FACE)
    assert len(sample) <= checker.SAMPLE_LIMIT
    assert checker.check_sample(sample, parts) == []
    counts: dict[str, int] = {}
    for row in sample:
        counts[row["face_class"]] = counts.get(row["face_class"], 0) + 1
    for class_row in _rows(CLASSES):
        name = class_row["class"]
        faces = int(class_row["n_faces"])
        if faces:
            assert counts.get(name, 0) >= min(checker.SAMPLE_FLOOR_PER_CLASS, faces)


def test_per_part_population_is_the_none_face_parts():
    parts = _rows(PER_PART)
    assert parts
    assert all(int(row["n_none_faces"]) > 0 for row in parts)
    assert len({row["sha256"] for row in parts}) == len(parts)


def test_diag_selftest_discriminates_synthetic_cases():
    diag = _load_diag()
    assert diag.selftest() == []
