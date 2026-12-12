"""dyn-154 repro: the 11-byte placeholder is a documented refusal."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import pytest

from catpart.cli import build_inspect_report
from catpart.fitness.runner import _classify_file
from catpart.header import NotACatiaContainerError, parse_header

ROOT = Path(__file__).resolve().parents[1]
DYN142_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-142-l1-fails.csv"
STUB = b"placeholder"
EXPECTED_SHA256 = "4097889236a2af26c293033feb964c4cf118c0224e0d063fec0a89e9d0569ef2"


def test_stub_matches_dyn142_source_row() -> None:
    with DYN142_CSV.open(newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row["sha256"] == EXPECTED_SHA256]
    assert len(rows) == 1
    row = rows[0]
    assert hashlib.sha256(STUB).hexdigest() == row["sha256"]
    assert len(STUB) == int(row["size_bytes"]) == 11
    assert row["magic"] == "placehol" and row["magic_ok"] == "no"


def test_parse_header_refusal_remains_value_error_compatible() -> None:
    with pytest.raises(ValueError, match="header needs 32 bytes, got 11") as excinfo:
        parse_header(STUB)
    assert isinstance(excinfo.value, NotACatiaContainerError)


def test_inspect_guard_uses_same_refusal_type(tmp_path: Path) -> None:
    path = tmp_path / "AssemblyTemplate.CATProduct"
    path.write_bytes(STUB)
    with pytest.raises(NotACatiaContainerError, match="header needs 32 bytes, got 11"):
        build_inspect_report(path)


def test_runner_labels_stub_as_non_container(tmp_path: Path) -> None:
    path = tmp_path / "AssemblyTemplate.CATProduct"
    path.write_bytes(STUB)
    classification, error, output = _classify_file(path)
    assert classification == "not-catia-container"
    assert error == (
        "NotACatiaContainerError: not a CATIA V5 container: "
        "header needs 32 bytes, got 11"
    )
    assert output is None
