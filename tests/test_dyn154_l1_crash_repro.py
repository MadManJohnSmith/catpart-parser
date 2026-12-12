"""dyn-154: pinned lightweight repro of the sole dyn-142 L1 ``crash``.

The dyn-142 row (docs/evidence/data/dyn-142-l1-fails.csv) is the 11-byte
``templates/AssemblyTemplate.CATProduct`` stub. Its bytes are exactly
``b"placeholder"`` -- proven here by sha256 against the committed row, so
no corpus file is needed. These tests pin the current behaviour through
all three seams (direct header parse, inspect report, fitness runner);
a future reclassification of the documented <32-byte refusal must update
them deliberately, together with the dyn-154 evidence note.
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import pytest

from catpart.cli import build_inspect_report
from catpart.fitness.runner import _classify_file
from catpart.header import parse_header

ROOT = Path(__file__).resolve().parents[1]
DYN142_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-142-l1-fails.csv"
DYN154_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-154-l1-crash.csv"

STUB = b"placeholder"
EXPECTED_SHA256 = (
    "4097889236a2af26c293033feb964c4cf118c0224e0d063fec0a89e9d0569ef2"
)
EXPECTED_ERROR = "not a CATIA V5 container: header needs 32 bytes, got 11"


def _dyn142_crash_row() -> dict[str, str]:
    with DYN142_CSV.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["classification"] == "crash"]
    assert len(rows) == 1
    return rows[0]


def test_stub_bytes_match_dyn142_row() -> None:
    row = _dyn142_crash_row()
    assert row["sha256"] == EXPECTED_SHA256
    assert hashlib.sha256(STUB).hexdigest() == row["sha256"]
    assert len(STUB) == int(row["size_bytes"]) == 11
    assert STUB[:8].decode("latin-1") == row["magic"] == "placehol"
    assert row["path"] == "templates/AssemblyTemplate.CATProduct"
    assert row["magic_ok"] == "no"


def test_parse_header_refuses_stub() -> None:
    with pytest.raises(ValueError, match="header needs 32 bytes, got 11"):
        parse_header(STUB)


def test_build_inspect_report_refuses_stub(tmp_path: Path) -> None:
    path = tmp_path / "AssemblyTemplate.CATProduct"
    path.write_bytes(STUB)
    with pytest.raises(ValueError) as excinfo:
        build_inspect_report(path)
    assert str(excinfo.value) == EXPECTED_ERROR


def test_runner_classifies_stub_as_crash(tmp_path: Path) -> None:
    path = tmp_path / "AssemblyTemplate.CATProduct"
    path.write_bytes(STUB)
    classification, error, output = _classify_file(path)
    assert classification == "crash"
    assert error == f"ValueError: {EXPECTED_ERROR}"
    assert output is None


def test_dyn154_csv_matches_dyn142_row() -> None:
    with DYN154_CSV.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["sha256"] == EXPECTED_SHA256
    assert rows[0]["classification"] == "crash"
    assert rows[0]["error"] == f"ValueError: {EXPECTED_ERROR}"
    assert rows[0]["size_bytes"] == "11"
