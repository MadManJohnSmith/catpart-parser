"""dyn-53: free-form-fit CSVs, CI-safe (no corpus, no OCCT).

The two committed CSVs are generated from the runtime JSONL under
``~/.local/state/catpart-parser/coding-plan/runs/dyn-53/`` by
``scripts/triage/eval_freeform_fit.py --build``.  These tests pin the
hygiene/arithmetic contract, the dev population join, and the fitter's
half-tolerance acceptance gate.
"""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_freeform_fit_csvs.py"
EVAL = ROOT / "scripts" / "triage" / "eval_freeform_fit.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "freeform-fit-parts.csv"
SUMMARY = DATA / "freeform-fit-summary.csv"
NONE_PARTS = DATA / "none-faces-per-part.csv"

_CHECKER_MODULE = None
_EVAL_MODULE = None


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        _CHECKER_MODULE = _load(CHECKER, "check_freeform_fit_csvs_under_test")
    return _CHECKER_MODULE


def _load_eval():
    global _EVAL_MODULE
    if _EVAL_MODULE is None:
        _EVAL_MODULE = _load(EVAL, "eval_freeform_fit_under_test")
    return _EVAL_MODULE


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


def test_checker_selftest():
    proc = _run(CHECKER, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_eval_selftest():
    proc = _run(EVAL, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_the_checker():
    assert PARTS.exists() and SUMMARY.exists()
    proc = _run(CHECKER)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_summary_is_an_exact_recomputation():
    checker = _load_checker()
    parts = _rows(PARTS)
    summary = _rows(SUMMARY)
    assert checker.check_parts(parts) == []
    assert checker.check_summary(parts, summary) == []
    expected = checker.summary_from_parts(parts)
    assert [row["class"] for row in summary] == [
        row["class"] for row in expected
    ]
    for actual, wanted in zip(summary, expected):
        assert actual["description"]
        for key in checker.SUMMARY_HEADER:
            if key == "description":
                continue
            assert actual[key] == wanted[key]


def test_sample_is_a_dev_subset_of_the_target_population():
    eval_module = _load_eval()
    target_classes = set(eval_module.TARGET_CLASSES)
    population = _rows(NONE_PARTS)
    target = {
        row["sha256"]
        for row in population
        if set(row["classes"].split(";")) & target_classes
    }
    parts = _rows(PARTS)
    assert parts
    assert len({row["sha256"] for row in parts}) == len(parts)
    for row in parts:
        assert row["sha256"] in target
        classes = {value for value in row["classes"].split(";") if value}
        assert classes & target_classes
        assert classes <= set(eval_module.ALL_CLASSES)
    present: set[str] = set()
    for row in parts:
        present |= {
            value for value in row["classes"].split(";") if value
        }
    assert target_classes <= present


def test_every_accepted_fit_is_inside_half_tolerance():
    checker = _load_checker()
    for row in _rows(PARTS):
        maxima = checker._decode_map(
            row["class_fit_max_mm"], numeric=float
        )
        for value in maxima.values():
            assert 0.0 <= value <= 5e-4 + 1e-12
        if row["all_fitted"] == "yes":
            assert int(row["n_fitted_all"]) == int(row["n_none_faces"])


def test_summary_subprocess_prints_the_class_table():
    proc = _run(CHECKER, "--summary")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for name in ("c_fillet_blend", "d_freeform", "unexplained", "all"):
        assert name in proc.stdout
