"""Corpus-free tests for the dyn-56 identity CSV checker.

The checker is exercised on the committed evidence family and on a small
synthetic family in ``tmp_path`` with one deliberate error per case.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import check_assembly_identity_resolution_csvs as checker  # noqa: E402


def _write(directory: Path, name: str, header: list[str], rows: list[dict]) -> None:
    with (directory / name).open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def _summary_rows() -> list[dict]:
    return [
        {"metric": "dev_products", "value": 1, "note": ""},
        {"metric": "missing_file_total", "value": 3, "note": ""},
        {"metric": "ladder_exact", "value": 0, "note": ""},
        {"metric": "ladder_normalised", "value": 1, "note": ""},
        {"metric": "ladder_ambiguous", "value": 0, "note": ""},
        {"metric": "ladder_absent", "value": 2, "note": ""},
        {"metric": "absent_path", "value": 1, "note": ""},
        {"metric": "absent_basename", "value": 1, "note": ""},
        {"metric": "identity_resolved", "value": 1, "note": ""},
        {"metric": "identity_ambiguous", "value": 0, "note": ""},
        {"metric": "identity_remaining_absent", "value": 0, "note": ""},
        {"metric": "identity_documents", "value": 2, "note": ""},
        {"metric": "identity_resolved:root-product", "value": 1, "note": ""},
    ]


def _sample_rows() -> list[dict]:
    return [
        {"product": "model/P.CATProduct", "reference": "Part1",
         "outcome": checker.OUTCOME_RESOLVED, "rule": "identity",
         "candidate": "Part.CATPart", "source": "root-product"},
    ]


def _family(directory: Path) -> None:
    _write(directory, checker.SUMMARY, checker.SUMMARY_HEADER, _summary_rows())
    _write(directory, checker.SAMPLES, checker.SAMPLES_HEADER, _sample_rows())


def test_checker_accepts_a_consistent_family(tmp_path) -> None:
    _family(tmp_path)
    assert checker.check_dir(tmp_path) == []


def test_committed_family_is_consistent() -> None:
    assert checker.check_dir() == []


def test_checker_rejects_a_missing_metric(tmp_path) -> None:
    _family(tmp_path)
    rows = [row for row in _summary_rows()
            if row["metric"] != "identity_documents"]
    _write(tmp_path, checker.SUMMARY, checker.SUMMARY_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("missing metric" in error for error in errors)


def test_checker_rejects_broken_ladder_arithmetic(tmp_path) -> None:
    _family(tmp_path)
    rows = _summary_rows()
    for row in rows:
        if row["metric"] == "ladder_absent":
            row["value"] = "3"
    _write(tmp_path, checker.SUMMARY, checker.SUMMARY_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("missing_file_total" in error for error in errors)


def test_checker_rejects_broken_identity_arithmetic(tmp_path) -> None:
    _family(tmp_path)
    rows = _summary_rows()
    for row in rows:
        if row["metric"] == "identity_remaining_absent":
            row["value"] = "7"
    _write(tmp_path, checker.SUMMARY, checker.SUMMARY_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("absent_basename" in error for error in errors)


def test_checker_rejects_a_source_total_mismatch(tmp_path) -> None:
    _family(tmp_path)
    rows = _summary_rows()
    for row in rows:
        if row["metric"] == "identity_resolved:root-product":
            row["value"] = "0"
    _write(tmp_path, checker.SUMMARY, checker.SUMMARY_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("identity_resolved" in error for error in errors)


def test_checker_rejects_an_unknown_metric(tmp_path) -> None:
    _family(tmp_path)
    rows = _summary_rows() + [{"metric": "mystery", "value": 1, "note": ""}]
    _write(tmp_path, checker.SUMMARY, checker.SUMMARY_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("unknown metric" in error for error in errors)


def test_checker_rejects_an_unknown_source(tmp_path) -> None:
    _family(tmp_path)
    rows = _sample_rows()
    rows[0]["source"] = "magic"
    _write(tmp_path, checker.SAMPLES, checker.SAMPLES_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("unknown source" in error for error in errors)


def test_checker_rejects_a_resolved_sample_without_candidate(tmp_path) -> None:
    _family(tmp_path)
    rows = _sample_rows()
    rows[0]["candidate"] = ""
    _write(tmp_path, checker.SAMPLES, checker.SAMPLES_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("without a candidate" in error for error in errors)


def test_checker_rejects_a_resolved_sample_count_mismatch(tmp_path) -> None:
    _family(tmp_path)
    _write(tmp_path, checker.SAMPLES, checker.SAMPLES_HEADER, [])
    errors = checker.check_dir(tmp_path)
    assert any("resolved samples" in error for error in errors)


def test_checker_rejects_a_held_out_path(tmp_path) -> None:
    _family(tmp_path)
    rows = _sample_rows()
    rows[0]["product"] = "heldout-v2/x/P.CATProduct"
    _write(tmp_path, checker.SAMPLES, checker.SAMPLES_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("held-out" in error for error in errors)
