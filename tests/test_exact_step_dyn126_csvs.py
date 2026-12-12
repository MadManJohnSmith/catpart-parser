"""Committed dyn-126 rescue CSVs: format, arithmetic and zero-loss gate.

The evidence note derives every figure from
``docs/evidence/data/dyn-126-sample-parts.csv`` and
``dyn-126-summary.csv``.  This test runs the same mechanical checker the
delivery uses, so a malformed row, a summary drift or a regression loss
fails CI without reading the prose.
"""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER = REPO_ROOT / "scripts" / "triage" / "check_exact_step_dyn126_csvs.py"
DATA = REPO_ROOT / "docs" / "evidence" / "data"


def _load_checker():
    spec = importlib.util.spec_from_file_location(
        "check_exact_step_dyn126_csvs", CHECKER
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


checker = _load_checker()


def _summary() -> dict[str, dict[str, str]]:
    with (DATA / checker.SUMMARY_NAME).open(newline="", encoding="utf-8") as handle:
        return {row["population"]: row for row in csv.DictReader(handle)}


def test_committed_family_passes_the_mechanical_check() -> None:
    assert checker.check_family(DATA) == []


def test_causes_csv_matches_the_per_part_movement() -> None:
    with (DATA / checker.PARTS_NAME).open(newline="", encoding="utf-8") as handle:
        parts = list(csv.DictReader(handle))
    with (DATA / checker.CAUSES_NAME).open(newline="", encoding="utf-8") as handle:
        causes = list(csv.DictReader(handle))
    assert checker.check_causes(parts, causes) == []


def test_family_has_the_pre_registered_minimum_samples_and_a_gain() -> None:
    summary = _summary()
    cohort = summary["cohort_no_closed_shell"]
    regression = summary["regression_exact_ok"]
    assert int(cohort["sample_size"]) >= checker.MIN_COHORT
    assert int(regression["sample_size"]) >= checker.MIN_REGRESSION
    assert int(cohort["gained_exact"]) >= 1
    assert int(regression["lost_exact"]) == 0
    assert int(regression["after_exact"]) == int(regression["before_exact"])
