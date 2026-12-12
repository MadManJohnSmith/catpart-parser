"""dyn-173 residual CSV family: committed cells and deterministic checker."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILDER = REPO_ROOT / "scripts" / "triage" / "build_dyn173_dyn128_residual.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_dyn173_dyn128_residual", BUILDER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_committed_family_checks_clean() -> None:
    module = _load_builder()
    assert module.check() == []


def test_summary_cells_match_the_diagnosis() -> None:
    module = _load_builder()
    summary = {
        row["metric"]: row["value"]
        for row in _rows(module.DATA / module.SUMMARY_NAME)
    }
    assert summary["residual_edge_spline_parts"] == "86"
    assert summary["phase1_edges_residual_parts"] == "1027"
    assert summary["phase2_after_fail_edges_residual_parts"] == "1020"
    assert summary["cause_branch_bridge_edges"] == "549"
    assert summary["cause_acondicionamiento_edges"] == "235"
    assert summary["cause_busqueda_edges"] == "243"
    assert summary["parts_primary_branch_bridge"] == "36"
    assert summary["parts_primary_acondicionamiento"] == "35"
    assert summary["parts_primary_busqueda"] == "15"
    assert summary["overlap_residual_dyn134_far_parts"] == "0"
    assert summary["dyn134_far_population_groups"] == "1882"
    assert summary["dyn134_far_population_parts"] == "82"


def test_every_row_parses() -> None:
    module = _load_builder()
    for fname in (module.PARTS_NAME, module.EDGES_NAME, module.CAUSES_NAME, module.CLASSES_NAME, module.SUMMARY_NAME):
        path = module.DATA / fname
        rows = _rows(path)
        assert rows, fname


def test_selftest_passes() -> None:
    module = _load_builder()
    assert module._selftest() == 0
