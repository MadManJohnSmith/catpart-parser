"""Synthetic tests for scripts/triage/check_brep_audit_csvs.py (dyn-47).

The checker is the gate for the two committed audit evidence families, so
it is exercised on small synthetic CSVs: one clean pair (no errors) and
one mutation per validation rule (each mutation must be named).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECKER = REPO_ROOT / "scripts" / "triage" / "check_brep_audit_csvs.py"

FINDINGS_HEADER = (
    "id,file,line,class,severity,confidence,summary,repro_test,impact\n"
)
FUZZ_HEADER = "twin,cases,divergences,seed,first_divergence_hex,first_divergence_detail\n"


def _checker():
    spec = importlib.util.spec_from_file_location("check_brep_audit_csvs", CHECKER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_brep_audit_csvs"] = module
    spec.loader.exec_module(module)
    return module


def _findings(path: Path, extra: str = "") -> Path:
    path.write_text(
        FINDINGS_HEADER
        + "AUD-01,src/catpart/brep/boundary_weld.py,280,tolerance,nit,confirmed,"
        '"a summary",tests/audit/test_brep_audit_repros.py,"an impact"\n'
        + extra,
        encoding="utf-8",
    )
    return path


def _fuzz(path: Path, extra: str = "") -> Path:
    path.write_text(
        FUZZ_HEADER
        + "seebody_gp,500,1,7,deadbeef,case 3: field 5 differs\n"
        + "spec_tree,500,0,7,,\n"
        + extra,
        encoding="utf-8",
    )
    return path


def test_committed_csvs_pass_the_checker(tmp_path):
    checker = _checker()
    assert checker.main([]) == 0


def test_clean_synthetic_pair_has_no_errors(tmp_path):
    checker = _checker()
    assert checker.check_findings(_findings(tmp_path / "f.csv")) == []
    assert checker.check_twin_fuzz(_fuzz(tmp_path / "z.csv")) == []


def test_unknown_severity_is_named(tmp_path):
    checker = _checker()
    path = _findings(
        tmp_path / "f.csv",
        "AUD-02,src/catpart/brep/shell_closure.py,1,geometry,cosmic,confirmed,"
        '"s",-,"i"\n',
    )
    errors = checker.check_findings(path)
    assert any("severity 'cosmic'" in error for error in errors), errors


def test_missing_source_file_is_named(tmp_path):
    checker = _checker()
    path = _findings(
        tmp_path / "f.csv",
        "AUD-02,src/catpart/brep/absent.py,1,geometry,nit,confirmed,"
        '"s",-,"i"\n',
    )
    errors = checker.check_findings(path)
    assert any("does not exist" in error for error in errors), errors


def test_line_outside_the_file_is_named(tmp_path):
    checker = _checker()
    path = _findings(
        tmp_path / "f.csv",
        "AUD-02,src/catpart/brep/shell_closure.py,999999,geometry,nit,"
        'confirmed,"s",-,"i"\n',
    )
    errors = checker.check_findings(path)
    assert any("outside 1.." in error for error in errors), errors


def test_duplicate_id_is_named(tmp_path):
    checker = _checker()
    path = _findings(
        tmp_path / "f.csv",
        "AUD-01,src/catpart/brep/shell_closure.py,1,geometry,nit,confirmed,"
        '"s",-,"i"\n',
    )
    errors = checker.check_findings(path)
    assert any("duplicate id AUD-01" in error for error in errors), errors


def test_divergences_above_cases_is_named(tmp_path):
    checker = _checker()
    path = _fuzz(tmp_path / "z.csv")
    path.write_text(path.read_text().replace("seebody_gp,500,1", "seebody_gp,500,501"))
    errors = checker.check_twin_fuzz(path)
    assert any("outside 0..500" in error for error in errors), errors


def test_clean_row_with_a_repro_is_named(tmp_path):
    checker = _checker()
    path = _fuzz(tmp_path / "z.csv")
    path.write_text(path.read_text().replace("spec_tree,500,0,7,,", "spec_tree,500,0,7,dead,detail"))
    errors = checker.check_twin_fuzz(path)
    assert any("clean row" in error for error in errors), errors


def test_missing_twin_row_is_named(tmp_path):
    checker = _checker()
    path = tmp_path / "z.csv"
    path.write_text(FUZZ_HEADER + "seebody_gp,500,0,7,,\n", encoding="utf-8")
    errors = checker.check_twin_fuzz(path)
    assert any("missing twin row" in error for error in errors), errors


def test_wrong_case_count_is_named(tmp_path):
    checker = _checker()
    path = _fuzz(tmp_path / "z.csv")
    path.write_text(path.read_text().replace("seebody_gp,500", "seebody_gp,499"))
    errors = checker.check_twin_fuzz(path)
    assert any("pre-registered 500" in error for error in errors), errors
