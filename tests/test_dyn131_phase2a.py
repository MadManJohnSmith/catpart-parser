"""dyn-131 phase 2a: pinned BRepCheck report and negative-volume evidence.

CI-safe: no corpus, no OCCT.  The P2-1 worker behavior is covered by
``test_exact_step_validate.py``; this file pins the committed P2-3 CSV
and the CLI's arithmetic check.
"""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "diag_dyn131_negative_volume.py"
CSV = ROOT / "docs" / "evidence" / "data" / "dyn-131-phase2a-negative-volume.csv"
CHECKFAIL_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-131-phase2a-checkfail-statuses.csv"
PART_ID = "75756ce67e471aae0e02a8a640feaa8a73b709bb431a8fffd10fe468a10826b1"

_spec = importlib.util.spec_from_file_location("diag_dyn131_negative_volume", SCRIPT)
diag = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = diag
_spec.loader.exec_module(diag)


def test_negative_volume_csv_arithmetic() -> None:
    rows = diag._read_csv(CSV)
    diag._check_rows(rows)
    values = diag._values(rows)
    assert {row["part_id"] for row in rows} == {PART_ID}
    assert values[("summary", "n_solids")] == "2"
    assert values[("summary", "n_shells")] == "2"
    assert values[("summary", "is_valid")] == "0"
    assert values[("summary", "has_voids")] == "0"
    assert values[("summary", "shared_faces")] == "0"
    assert values[("summary", "per_solid_negative_count")] == "2"
    assert float(values[("summary", "mesh_volume_mm3")]) == pytest.approx(
        2.260608121834364
    )
    assert float(values[("summary", "total_volume_mm3")]) == pytest.approx(
        -5.983192359184385
    )
    assert float(values[("summary", "solid_volume_sum_mm3")]) == pytest.approx(
        -6.02231632069762
    )
    assert float(values[("summary", "reversed_solid_volume_sum_mm3")]) == \
        pytest.approx(6.02231632069762)
    assert float(values[("summary", "total_minus_solid_sum_mm3")]) == \
        pytest.approx(0.039123961513234384)
    for index, volume in enumerate(
        (-2.809640138707448, -3.2126761819901715)
    ):
        scope = f"solid-{index}"
        assert float(values[(scope, "volume_mm3")]) == pytest.approx(volume)
        assert values[(scope, "shell_orientation")] == "TopAbs_REVERSED"


def test_negative_volume_shape_is_not_a_void_or_sign_only_pass() -> None:
    values = diag._values(diag._read_csv(CSV))
    mesh = float(values[("summary", "mesh_volume_mm3")])
    reversed_sum = float(
        values[("summary", "reversed_solid_volume_sum_mm3")]
    )
    # Reversing both shells makes the sign positive but misses fidelity.
    assert reversed_sum > 0.0
    assert abs(reversed_sum - mesh) / mesh > 0.5
    # The rogue geometry is orders of magnitude outside the input mesh.
    assert float(values[("summary", "step_bbox_xmax")]) > 100.0 * float(
        values[("summary", "mesh_bbox_xmax")]
    )
    assert int(values[("summary", "faces_extent_gt_10mm")]) == 13


def test_negative_volume_cli_check_is_ci_safe() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "dyn-131 phase2a negative volume: OK" in result.stdout

def test_checkfail_status_csv_names_all_twelve() -> None:
    with CHECKFAIL_CSV.open(newline="", encoding="utf-8") as handle:
        rows = {row["part_id"]: row for row in csv.DictReader(handle)}
    assert len(rows) == 12
    assert {row["status"] for row in rows.values()} == {"validation_failed"}
    assert {row["brepcheck_source"] for row in rows.values()} == {"wire-census"}
    assert {row["rule2_ok"] for row in rows.values()} == {"False"}
    assert sum(row["rule3_ok"] == "True" for row in rows.values()) == 11
    causes = [row["primary_cause"] for row in rows.values()]
    assert causes.count("BRepCheck_InvalidWire") == 6
    assert causes.count("BRepCheck_SelfIntersectingWire") == 6
    assert all(
        status.startswith("BRepCheck_")
        for row in rows.values()
        for status in row["occt_statuses"].split(";")
    )
    assert "BRepCheck_CheckFail" not in {
        status
        for row in rows.values()
        for status in row["occt_statuses"].split(";")
    }
    assert sum(int(row["brepcheck_bad_wires"]) for row in rows.values()) == 242
    assert sum(int(row["brepcheck_seam_edges"]) for row in rows.values()) == 174

    checkfail = rows[PART_ID]
    assert checkfail["primary_cause"] == "BRepCheck_InvalidWire"
    assert checkfail["occt_statuses"] == (
        "BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire"
    )
    assert checkfail["brepcheck_bad_wires"] == "49"
    assert checkfail["brepcheck_seam_edges"] == "4"
    assert checkfail["n_solids"] == "2"
    assert float(checkfail["volume_mm3"]) < 0.0
    assert checkfail["rule3_ok"] == "False"

    single = rows["04adbcb7d69e18d727eed3269f3549a8c9a1345bfa478b981d2c17a519c2fc9c"]
    assert single["primary_cause"] == "BRepCheck_SelfIntersectingWire"
    assert single["brepcheck_bad_wires"] == "66"
    assert single["brepcheck_seam_edges"] == "3"
    assert single["rule3_ok"] == "True"
