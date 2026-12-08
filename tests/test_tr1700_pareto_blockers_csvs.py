"""dyn-67: TR-1700 Pareto blocker / mismatch CSVs, CI-safe (no corpus)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
CHECKER = TRIAGE / "check_tr1700_pareto_blockers_csvs.py"
DIAG = TRIAGE / "diag_tr1700_pareto_blockers.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "tr1700-pareto-blockers-parts.csv"
MISMATCHES = DATA / "tr1700-pareto-blockers-mismatches.csv"
SUMMARY = DATA / "tr1700-pareto-blockers-summary.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_tr1700_pareto_blockers_csvs_under_test", CHECKER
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


def test_checker_selftest() -> None:
    proc = _run(CHECKER, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_diag_selftest() -> None:
    proc = _run(DIAG, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker() -> None:
    assert PARTS.exists() and MISMATCHES.exists() and SUMMARY.exists()
    proc = _run(CHECKER)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_tables_are_width_clean_and_unique() -> None:
    checker = _load_checker()
    parts = checker.load_table(PARTS, checker.diag.PARTS_HEADER)
    mismatches = checker.load_table(MISMATCHES, checker.diag.MISMATCH_HEADER)
    summary = checker.load_table(SUMMARY, checker.diag.SUMMARY_HEADER)
    assert parts and mismatches and summary
    assert checker.check_parts(parts) == []
    assert checker.check_mismatches(mismatches) == []
    assert len({(r["step_file"], r["catpart_stem"]) for r in parts}) == len(parts)
    assert len({(r["step_file"], r["catpart_stem"], r["surface_type"],
                 r["unmatched_reason"], r["mechanism"], r["magnitude_band"])
                for r in mismatches}) == len(mismatches)


def test_every_aggregate_reproduces() -> None:
    checker = _load_checker()
    assert checker.check() == []


def test_one_changed_detail_count_breaks_the_summary() -> None:
    checker = _load_checker()
    parts = checker.load_table(PARTS, checker.diag.PARTS_HEADER)
    mismatches = checker.load_table(MISMATCHES, checker.diag.MISMATCH_HEADER)
    summary = checker.load_table(SUMMARY, checker.diag.SUMMARY_HEADER)
    wave6 = {row["step_file"]: row for row in
             checker.csv.DictReader(DATA.joinpath(
                 "issue83-wave6-per-step.csv").open(newline="", encoding="utf-8"))}
    wave6_summary = {(row["section"], row["key"]): row for row in
                     checker.csv.DictReader(DATA.joinpath(
                         "issue83-wave6-summary.csv").open(newline="",
                                                          encoding="utf-8"))}
    dyn26_summary = {(row["section"], row["key"]): row for row in
                     checker.csv.DictReader(DATA.joinpath(
                         "issue83-verdict-summary.csv").open(newline="",
                                                            encoding="utf-8"))}
    broken = [dict(row) for row in mismatches]
    broken[0]["n_faces"] = str(int(broken[0]["n_faces"]) + 1)
    errors = checker.check_summary(summary, parts, broken, wave6,
                                   wave6_summary, dyn26_summary)
    assert errors, "a changed detail count must break an aggregate"


def test_quantile_and_shape_precedence() -> None:
    checker = _load_checker()
    diag = checker.diag
    assert diag.quantile([], 0.5) != diag.quantile([], 0.5)  # nan
    assert diag.quantile([1.0], 0.9) == 1.0
    assert diag.quantile([0.0, 10.0], 0.5) == 5.0
    assert diag.quantile([0.0, 1.0, 2.0, 3.0], 0.5) == 1.5
    assert diag.shape_class({"non_manifold_edges": 1}) == "non-manifold"
    assert diag.shape_class({"n_components": 2,
                             "open_components": 2}) == "disconnected-shell"
    assert diag.shape_class({"n_components": 1, "open_components": 1,
                             "planar_loops": 1, "closable": 1}) == "planar-cap"
    assert diag.shape_class({"n_components": 1, "open_components": 1,
                             "planar_loops": 0}) == "open-sheet"
    assert diag.shape_class({"n_components": 1, "open_components": 1,
                             "planar_loops": 1, "closable": 0}) == "wide-rim"
