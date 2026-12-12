"""dyn-144: committed CSV-only TR-1700 unpaired census, CI-safe."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
DATA = ROOT / "docs" / "evidence" / "data"
BUILDER = TRIAGE / "build_dyn144_unpaired.py"

sys.path.insert(0, str(TRIAGE))
_SPEC = importlib.util.spec_from_file_location("build_dyn144_under_test", BUILDER)
_BUILDER = importlib.util.module_from_spec(_SPEC)
sys.modules["build_dyn144_under_test"] = _BUILDER
_SPEC.loader.exec_module(_BUILDER)

TABLES = (_BUILDER.OUT_STEP, _BUILDER.OUT_TYPE, _BUILDER.OUT_CAUSE,
          _BUILDER.OUT_RANK)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_builder_reproduces_committed_csvs(tmp_path: Path):
    _BUILDER.build(tmp_path)
    for name in TABLES:
        assert (tmp_path / name).read_bytes() == (DATA / name).read_bytes(), name


def test_per_step_solid_and_face_totals_reconcile():
    rows = _rows(DATA / _BUILDER.OUT_STEP)
    total = next(r for r in rows if r["step_file"] == "TOTAL")
    assert int(total["oracle_solids"]) == 20694
    assert int(total["solids_paired"]) == 2109
    assert int(total["solids_unpaired_missing_export"]) == 18585
    assert int(total["faces_unmatched"]) == 428570
    assert sum(int(r["solids_unpaired_missing_export"]) for r in rows[:-1]) == 18585


def test_cause_faces_and_recovery_ladder_reconcile():
    causes = _rows(DATA / _BUILDER.OUT_CAUSE)
    total = {r["cause"]: r for r in causes if r["scope"] == "TOTAL"}
    assert int(total["missing_solid_export"]["unmatched_faces"]) == 420361
    assert total["missing_solid_export"]["oracle_solids"] == "18585"
    assert int(total["mismatch"]["unmatched_faces"]) == 8209
    assert total["mismatch"]["oracle_solids"] == ""
    ladder = _rows(DATA / _BUILDER.OUT_RANK)
    assert [r["lever"] for r in ladder] == [
        "missing_solid_export", "paired_solid_mismatch"]
    assert int(ladder[0]["oracle_faces_represented_after_recovery"]) == 434459
    assert int(ladder[0]["faces_remaining"]) == 8209
    assert int(ladder[1]["oracle_faces_represented_after_recovery"]) == 22307
    assert int(ladder[1]["faces_remaining"]) == 420361


def test_oracle_type_rows_cover_each_step():
    rows = _rows(DATA / _BUILDER.OUT_TYPE)
    assert {r["step_file"] for r in rows} == {
        r["step_file"] for r in _rows(DATA / _BUILDER.OUT_STEP)
        if r["step_file"] != "TOTAL"}
    for row in rows:
        assert 0 <= float(row["share_of_step_faces"]) <= 1
