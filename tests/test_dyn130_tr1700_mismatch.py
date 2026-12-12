"""dyn-130: TR-1700 paired-solid mismatch diagnosis CSVs, CI-safe."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
DATA = ROOT / "docs" / "evidence" / "data"
BUILDER = TRIAGE / "build_dyn130_tr1700_mismatch.py"

sys.path.insert(0, str(TRIAGE))

_SPEC = importlib.util.spec_from_file_location("build_dyn130_under_test", BUILDER)
_BUILDER = importlib.util.module_from_spec(_SPEC)
sys.modules["build_dyn130_under_test"] = _BUILDER
_SPEC.loader.exec_module(_BUILDER)

TABLES = (
    "dyn-130-paired-population.csv",
    "dyn-130-mismatch-taxonomy.csv",
    "dyn-130-ceiling.csv",
    "dyn-130-unit-frame.csv",
    "dyn-130-pose-keying.csv",
    "dyn-130-placement-evidence.csv",
    "dyn-130-subcauses.csv",
)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _by(path: Path, key: str) -> dict[str, dict[str, str]]:
    return {row[key]: row for row in _rows(path)}


def test_builder_reproduces_the_committed_csvs(tmp_path: Path):
    _BUILDER.build(tmp_path)
    for name in TABLES:
        produced = (tmp_path / name).read_bytes()
        committed = (DATA / name).read_bytes()
        assert produced == committed, f"{name} drifted from the committed table"


def test_paired_population_arithmetic():
    total = _by(DATA / "dyn-130-paired-population.csv", "step_file")["TOTAL"]
    ceiling = _by(DATA / "dyn-130-ceiling.csv", "metric")
    paired = int(ceiling["paired_faces"]["value"])
    matched = int(ceiling["matched_faces"]["value"])
    mismatch = int(ceiling["mismatch_faces"]["value"])
    assert int(total["solids_paired"]) == 2109
    assert paired == matched + mismatch == 22307
    assert int(total["matched_halfcyl"]) == matched
    assert float(ceiling["max_matched_if_all_mismatch_fixed"]["fraction"]) < 0.5


def test_mismatch_taxonomy_sums_to_the_mismatch_population():
    rows = _rows(DATA / "dyn-130-mismatch-taxonomy.csv")
    reasons = [row for row in rows if row["scope"] == "reason"]
    assert sum(int(row["faces"]) for row in reasons) == 8209
    by_key = {row["key"]: row for row in reasons}
    assert int(by_key["offset_or_radius_mismatch"]["faces"]) == 7484
    assert int(by_key["angle_mismatch"]["faces"]) == 638


def test_unit_and_scale_do_not_change():
    total = _by(DATA / "dyn-130-unit-frame.csv", "step_file")["TOTAL"]
    assert int(total["unit_changed"]) == 0
    for row in _rows(DATA / "dyn-130-unit-frame.csv"):
        if row["step_file"] == "TOTAL":
            continue
        assert row["declared_unit_before"] == row["declared_unit_after"]
        assert row["unit_scale_before"] == row["unit_scale_after"]


def test_pose_keying_counts():
    total = _by(DATA / "dyn-130-pose-keying.csv", "step_file")["TOTAL"]
    assert int(total["instances"]) == 961
    assert int(total["pose_unresolved"]) == 141
    assert int(total["moved_but_undecodable"]) == 12
    assert int(total["placed_rotated"]) == 14


def test_record_set_placement_evidence():
    rows = _rows(DATA / "dyn-130-placement-evidence.csv")
    assert len(rows) == 3
    for row in rows:
        assert row["oracle_matched"] == row["oracle_solids"]
        assert row["components_exported"] == row["oracle_solids"]
        assert row["distinct_assigned_solids"] == row["oracle_solids"]


def test_subcause_ledger():
    rows = _by(DATA / "dyn-130-subcauses.csv", "subcause")
    assert rows["pose_placement_keying"]["upper_bound_faces"] == "8209"
    assert rows["unit_or_scale"]["measured_faces"] == "0"
    assert rows["frame_unaligned"]["measured_faces"] == "4"
    assert rows["fitted_vs_decoded_parameters"]["evidence_class"] == "unknown"
