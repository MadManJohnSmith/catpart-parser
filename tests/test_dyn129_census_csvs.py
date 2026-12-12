"""dyn-129: L1/L2 failure census CSV, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "triage" / "build_dyn129_census.py"
CENSUS = ROOT / "docs" / "evidence" / "data" / "dyn-129-census.csv"

_BUILDER_MODULE = None


def _builder():
    global _BUILDER_MODULE
    if _BUILDER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "build_dyn129_census_under_test", BUILDER
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _BUILDER_MODULE = module
    return _BUILDER_MODULE


def _rows() -> list[dict[str, str]]:
    with CENSUS.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_committed_census_passes_width_check():
    result = subprocess.run(
        [sys.executable, str(BUILDER), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def test_committed_population_counts():
    rows = _rows()
    assert len(rows) == 103
    classes: dict[str, int] = {}
    for row in rows:
        classes[row["disposition"]] = classes.get(row["disposition"], 0) + 1
    assert classes == {
        "reference-plane-only": 39,
        "store-ausente": 25,
        "no-e5-geometry": 21,
        "e5-candidate-no-link": 10,
        "e5-candidate-0xf1": 2,
        "stub": 6,
    }
    # 101 L2 failures + 6 L1 failures over 103 unique files (4 overlap).
    assert sum(1 for row in rows if row["l2_status"] == "fail") == 101
    assert sum(1 for row in rows if row["l1_status"] != "clean") == 6
    # 44 reference-plane-only parts: 39 direct + 5 empty-geometry-store.
    rp = [row for row in rows if row["sha256"] in _reference_plane_ids()]
    assert len(rp) == 44
    assert sum(1 for row in rp if row["disposition"] == "store-ausente") == 5


def _reference_plane_ids() -> set[str]:
    path = ROOT / "docs" / "evidence" / "data" / "reference-plane-only-parts.csv"
    with path.open(newline="", encoding="utf-8") as handle:
        return {
            row["sha256"]
            for row in csv.DictReader(handle)
            if row["verdict"] == "reference-plane-only"
        }


def test_every_class_declares_its_detector_limit():
    limits = _builder().DETECTOR_LIMITS
    for row in _rows():
        assert row["disposition"] in limits
        assert row["detector_does_not_discriminate"] == limits[row["disposition"]]
        assert row["detector_does_not_discriminate"]


def test_rows_are_sorted_and_unique():
    shas = [row["sha256"] for row in _rows()]
    assert shas == sorted(shas)
    assert len(shas) == len(set(shas))


def test_pinned_f1_rows():
    rows = {
        row["path"]: row
        for row in _rows()
        if row["disposition"] == "e5-candidate-0xf1"
    }
    servo = rows["CATIA/CATIA_vol/SP02_BETA/SP02_BETA_Support-Servo-Para.CATPart"]
    assert servo["e5_winner_faces"] == "45"
    assert servo["e5_f1_kinds"] == "1:6;2:3;3:2"
    assert servo["f1_kind1_seam_identity"] == "pairs=1;match=1;worst=0"
    bague = rows["CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_Bague-Vissage-Propu.CATPart"]
    assert bague["e5_winner_faces"] == "17"
    assert bague["e5_f1_kinds"] == "2:4"
    assert bague["f1_kind1_seam_identity"] == ""
