"""dyn-128 phase-2 CSV family: committed cells and deterministic checker."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILDER = REPO_ROOT / "scripts" / "triage" / "build_dyn128_phase2_csvs.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_dyn128_phase2_csvs", BUILDER)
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


def test_summary_cells_match_the_measurement() -> None:
    module = _load_builder()
    summary = {
        row["metric"]: row["value"]
        for row in _rows(module.DATA / module.SUMMARY_NAME)
    }
    assert summary["cohort_parts"] == "134"
    assert summary["dyn125_before_exact_ok"] == "0"
    assert summary["same_base_before_exact_ok"] == "11"
    assert summary["d1_only_exact_ok"] == "30"
    assert summary["after_exact_ok"] == "34"
    assert summary["gained_vs_same_base"] == "23"
    assert summary["lost_vs_same_base"] == "0"
    assert summary["gained_d1_vs_same_base"] == "19"
    assert summary["gained_d2_over_d1"] == "4"
    assert summary["regression_sample_parts"] == "150"
    assert summary["regression_retained"] == "150"
    assert summary["regression_lost"] == "0"
    assert summary["census_before_edges"] == "1189"
    assert summary["census_after_edges"] == "1020"


def test_every_row_parses_at_header_width() -> None:
    module = _load_builder()
    for name, header in (
        (module.COHORT_NAME, module.COHORT_HEADER),
        (module.REGRESSION_NAME, module.REGRESSION_HEADER),
        (module.CLASSES_NAME, module.CLASSES_HEADER),
        (module.SUMMARY_NAME, module.SUMMARY_HEADER),
    ):
        path = module.DATA / name
        rows = _rows(path)
        assert rows, name
        assert set(rows[0]) == set(header), name


def test_selftest_passes() -> None:
    module = _load_builder()
    assert module._selftest() == 0
