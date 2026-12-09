"""dyn-76: TR-1700 multi-body source CSVs, CI-safe (no corpus)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
CHECKER = TRIAGE / "check_tr1700_multibody_source_csvs.py"
DIAG = TRIAGE / "diag_tr1700_multibody_source.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "tr1700-multibody-source-parts.csv"
SETS = DATA / "tr1700-multibody-source-record-sets.csv"
ORACLE = DATA / "tr1700-multibody-source-oracle.csv"
SUMMARY = DATA / "tr1700-multibody-source-summary.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_tr1700_multibody_source_csvs_under_test", CHECKER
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


def _tables():
    checker = _load_checker()
    diag = checker.diag
    parts = checker.load_table(PARTS, tuple(diag.PARTS_HEADER))
    sets = checker.load_table(SETS, tuple(diag.RECORD_SETS_HEADER))
    oracle = checker.load_table(ORACLE, tuple(diag.ORACLE_HEADER))
    summary = checker.load_table(SUMMARY, tuple(diag.SUMMARY_HEADER))
    return checker, parts, sets, oracle, summary


def test_checker_selftest() -> None:
    proc = _run(CHECKER, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_diag_selftest() -> None:
    proc = _run(DIAG, "--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker() -> None:
    assert all(p.exists() for p in (PARTS, SETS, ORACLE, SUMMARY))
    proc = _run(CHECKER)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_tables_are_width_clean_and_unique() -> None:
    checker, parts, sets, oracle, _summary = _tables()
    assert parts and sets and oracle
    assert len({r["catpart_stem"] for r in parts}) == len(parts)
    assert len({(r["catpart_stem"], r["record_set"]) for r in sets}) == len(sets)
    assert len(
        {(r["step_file"], r["product_name"], r["solid_eid"]) for r in oracle}
    ) == len(oracle)


def test_every_aggregate_reproduces() -> None:
    checker = _load_checker()
    assert checker.check() == []


def test_one_changed_distance_breaks_crossrefs() -> None:
    checker, parts, sets, oracle, _summary = _tables()
    broken = [dict(row) for row in sets]
    broken[0]["match_distance_mm"] = "9.99"
    errors = checker.check_crossrefs(parts, broken, oracle)
    assert errors, "a changed match distance must break crossrefs"
    errors = checker.check_parts(parts, broken, oracle)
    assert errors, "a changed match distance must break part aggregates"


def test_dangling_assignment_is_rejected() -> None:
    checker, parts, sets, oracle, _summary = _tables()
    broken = [dict(row) for row in oracle]
    broken[0]["assigned_record_set"] = "9999"
    errors = checker.check_crossrefs(parts, sets, broken)
    assert errors, "a dangling oracle assignment must be rejected"


def test_quantile_is_nearest_rank() -> None:
    diag = _load_checker().diag
    assert diag.quantile([], 0.5) != diag.quantile([], 0.5)  # nan
    assert diag.quantile([1.0], 0.9) == 1.0
    assert diag.quantile([0.0, 1.0, 2.0, 3.0], 0.5) == 1.0
    assert diag.quantile([0.0, 1.0, 2.0, 3.0], 0.9) == 3.0
    assert diag.lattice_dims([(0, 0, 0), (1, 0, 0), (0, 2, 0)]) == (2, 2, 1)
