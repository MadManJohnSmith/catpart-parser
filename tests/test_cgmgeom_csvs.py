"""dyn-38: CGMGeom triage CSVs, CI-safe (no corpus, no CATIA files)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_cgmgeom_csvs.py"
DIAG = ROOT / "scripts" / "triage" / "diag_cgmgeom.py"

_CHECKER_MODULE = None


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        _CHECKER_MODULE = _load(CHECKER, "check_cgmgeom_csvs_under_test")
    return _CHECKER_MODULE


def _run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_checker_selftest():
    result = _run(CHECKER, "--selftest")
    assert result.returncode == 0, result.stderr + result.stdout


def test_diag_selftest():
    result = _run(DIAG, "--selftest")
    assert result.returncode == 0, result.stderr + result.stdout


def test_committed_csvs_pass():
    result = _run(CHECKER)
    assert result.returncode == 0, result.stderr + result.stdout


def test_committed_population_counts():
    checker = _checker()
    data = checker.check_all()
    rows = data["parts"]
    curves = [row for row in rows if row["population"] == "curves-only"]
    controls = [row for row in rows if row["population"] == "control"]
    assert len(rows) == 30
    assert len(curves) == 25
    assert len(controls) == 5
    assert all(int(row["mesh_triangles"]) > 0 for row in controls)
    assert all(int(row["mesh_triangles"]) == 0 for row in curves)
    assert sum(int(row["exact_tiling"]) for row in rows) == 0
    assert sum(int(row["quadric_agreed"]) for row in rows) == 0
    assert sum(
        1 for row in curves if row["decodability"] == "geometry-signature"
    ) == 0
    assert all(row["controls_agreement"] == "no-oracle" for row in curves)


def test_committed_grammar_totals():
    checker = _checker()
    data = checker.check_all()
    rows = data["parts"]
    grammar = {row["record_kind"]: row for row in data["grammar"]}

    def total(key: str) -> int:
        return sum(int(row[key]) for row in rows)

    assert total("cgmgeom_bytes") == 149634
    assert total("dict_framed_bytes") == 46639
    assert total("grid_framed_bytes") == 23601
    assert total("grid_residue_bytes") == 125173
    assert total("dict_idrefs") == 5420
    assert total("knot_runs") == 0
    assert total("weight_runs") == 0
    assert total("f64_triples_guarded") == 0
    assert grammar["idrun32"]["records"] == "487"
    assert grammar["idrun16"]["records"] == "1358"
    assert grammar["companion"]["records"] == "430"
    assert grammar["marker1-unparsed"]["records"] == "1870"
    assert grammar["residue"]["bytes"] == "125173"
    controls = [row for row in rows if row["population"] == "control"]
    assert sum(int(row["mesh_triangles"]) for row in controls) == 2326
    assert sum(int(row["mesh_face_groups"]) for row in controls) == 118
