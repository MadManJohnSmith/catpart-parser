"""dyn-151: store-probe CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "triage" / "build_dyn151_store_probes.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-151-store-probes.csv"
BLOCKS = DATA / "dyn-151-store-probes-blocks.csv"
CENSUS = DATA / "dyn-129-census.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_committed_csvs_pass_check():
    result = subprocess.run(
        [sys.executable, str(BUILDER), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def test_frame_is_the_dyn129_store_and_no_e5_rows():
    frame = {
        row["sha256"]
        for row in _rows(CENSUS)
        if row["disposition"] in ("store-ausente", "no-e5-geometry")
    }
    parts = _rows(PARTS)
    assert {row["sha256"] for row in parts} == frame
    assert len(parts) == 46
    dispositions = [row["disposition"] for row in parts]
    assert dispositions.count("store-ausente") == 25
    assert dispositions.count("no-e5-geometry") == 21


def test_verdict_population():
    parts = _rows(PARTS)
    verdicts: dict[str, int] = {}
    classes: dict[str, int] = {}
    for row in parts:
        verdicts[row["verdict"]] = verdicts.get(row["verdict"], 0) + 1
        classes[row["evidence_class"]] = classes.get(row["evidence_class"], 0) + 1
    assert verdicts == {
        "store-recuperable-con-evidencia": 30,
        "probado-sin-geometria": 16,
    }
    assert classes == {
        "pool": 1,
        "vertex-records": 7,
        "topology": 20,
        "bag-rep": 2,
        "point-run": 5,
        "none": 11,
    }


def test_block_probe_population():
    blocks = _rows(BLOCKS)
    assert len(blocks) == 439
    located = [row for row in blocks if row["outcome"] == "located"]
    assert len(located) == 23
    assert sum(1 for row in located if row["container_family"] == "stdcont") == 22
    # The one non-CATStdCont store: CATBRepModeContainer, padded tail.
    other = [row for row in located if row["container_family"] != "stdcont"]
    assert len(other) == 1
    assert other[0]["block_name"] == "CATBRepModeContainer"
    assert other[0]["tail_law"] == "padded"
    # No CATSeeBodyCont / CATXDocLinkCont block located a store in this frame.
    assert not [
        row
        for row in located
        if row["block_name"] in ("CATSeeBodyCont", "CATXDocLinkCont")
    ]
    assert not [row for row in blocks if row["outcome"] == "malformed"]


def test_pinned_recovered_store():
    row = next(
        row
        for row in _rows(PARTS)
        if row["path"] == "model/PalmDown5motors2.CATPart"
    )
    assert row["disposition"] == "no-e5-geometry"
    assert row["evidence_class"] == "pool"
    assert row["verdict"] == "store-recuperable-con-evidencia"
    assert row["pool_groups"] == "3"
    assert row["vrec_hits"] == "98648"
    assert row["node_records"] == "33"
    assert row["point_run"] == "9305"
