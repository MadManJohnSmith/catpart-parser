"""Corpus-free tests for the parameter-gap CSV checker (dyn-43).

The checker (``scripts/triage/check_parameter_gap_csvs.py``) is the
mechanical gate over the three committed evidence-data files.  These tests
build a minimal consistent trio in ``tmp_path`` with the producer's own
aggregation functions (``diag_parameter_gap.build_classes`` /
``build_version_matrix``), then corrupt one cell at a time: every
corruption the checker is meant to catch must come back as an error naming
the file, while the untouched trio stays clean (no corpus access).
"""

from __future__ import annotations

import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import check_parameter_gap_csvs as checker  # noqa: E402
import diag_parameter_gap as producer  # noqa: E402


def _row(**overrides):
    row = {
        "split": "dev",
        "sha16": "0123456789abcdef",
        "path": "corpus/example/Part1.CATPart",
        "repo": "example",
        "size": "1024",
        "detected_version": "V5R10",
        "version_window": "8k",
        "manifest_version": "V5R10",
        "framed_names": "40",
        "feature_names": "3",
        "attribute_names": "2",
        "class_names": "4",
        "other_names": "1",
        "fe_name_sites": "2",
        "param_value_sites": "2",
        "non_camera_value_sites": "0",
        "vocab_name_hits": "2",
        "vocab_fe_hits": "2",
        "name_runs": "1",
        "max_name_run": "3",
        "vocab_run_hits": "2",
        "gap_class": "has-parameters",
        "site_outcomes": "",
        "example_site": "",
        "blob_sites": "0",
        "beyond_window_sites": "0",
        "e6_implausible_sites": "0",
        "other_tag_sites": "0",
        "after_next_name_sites": "0",
        "solid_design_features": "2",
        "feature_types": "Pad:2;Sketch:1",
        "containers": "AppliCont;CGMGeom",
        "container_count": "2",
        "mesh_export_status": "ok",
        "file_entropy": "5.500000",
        "fe_seg_entropy_median": "",
        "value_prefix_entropy_median": "2.000000",
        "runtime_s": "0.100000",
    }
    row.update(overrides)
    return row


def _per_part_rows():
    return [
        # a camera-only parameter part
        _row(),
        # a part with a modelling parameter, no camera
        _row(
            sha16="1111111111111111",
            path="corpus/example/Part2.CATPart",
            framed_names="30",
            feature_names="1",
            fe_name_sites="1",
            param_value_sites="1",
            non_camera_value_sites="1",
            vocab_name_hits="1",
            vocab_fe_hits="1",
            vocab_run_hits="1",
            feature_types="Hole:1",
            containers="AppliCont",
            file_entropy="6.000000",
            value_prefix_entropy_median="3.000000",
        ),
        # the dominant gap: parameter names framed without an inline record
        _row(
            sha16="2222222222222222",
            path="corpus/example/Part3.CATPart",
            detected_version="V5R21SP0HF0",
            framed_names="80",
            feature_names="2",
            fe_name_sites="0",
            param_value_sites="0",
            non_camera_value_sites="0",
            vocab_name_hits="4",
            vocab_fe_hits="0",
            name_runs="2",
            max_name_run="5",
            vocab_run_hits="4",
            gap_class="names-no-inline-record",
            example_site="before_hex=00ff;run_len=3;after_hex=1a2b",
            feature_types="Pad:1;Sketch:1",
            containers="CGMGeom",
            mesh_export_status="error:ExportError",
            file_entropy="5.000000",
            value_prefix_entropy_median="",
        ),
        # fe-marked names whose records are a mix of families
        _row(
            sha16="3333333333333333",
            path="corpus/example/Part4.CATPart",
            detected_version="V5R21SP0HF0",
            framed_names="50",
            feature_names="1",
            fe_name_sites="3",
            param_value_sites="0",
            non_camera_value_sites="0",
            vocab_name_hits="1",
            vocab_fe_hits="1",
            vocab_run_hits="1",
            gap_class="fe-no-value-mixed",
            site_outcomes="blob:1;no-tag:2",
            blob_sites="1",
            feature_types="Pocket:1",
            containers="AppliCont;CGMGeom",
            file_entropy="7.000000",
            fe_seg_entropy_median="2.500000",
            value_prefix_entropy_median="",
        ),
        # neither the marker nor the vocabulary
        _row(
            sha16="4444444444444444",
            path="corpus/example/Part5.CATPart",
            detected_version="V5R13",
            framed_names="20",
            feature_names="1",
            fe_name_sites="0",
            param_value_sites="0",
            non_camera_value_sites="0",
            vocab_name_hits="0",
            vocab_fe_hits="0",
            name_runs="0",
            max_name_run="1",
            vocab_run_hits="0",
            gap_class="no-parameter-names",
            feature_types="Axis:1",
            containers="CGMGeom",
            mesh_export_status="timeout",
            file_entropy="4.000000",
            value_prefix_entropy_median="",
        ),
    ]


def _write_trio(tmp_path, rows):
    """Write a consistent trio using the producer's own aggregations."""
    classes = producer.build_classes(rows)
    matrix = producer.build_version_matrix(rows)
    producer.write_csv(
        str(tmp_path / checker.PER_PART_NAME), checker.PER_PART_HEADER, rows
    )
    producer.write_csv(
        str(tmp_path / checker.CLASSES_NAME), checker.CLASSES_HEADER, classes
    )
    producer.write_csv(
        str(tmp_path / checker.VERSION_MATRIX_NAME), checker.VERSION_MATRIX_HEADER, matrix
    )
    return classes, matrix


def _read(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def _write_rows(path, header, rows):
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _problems(tmp_path):
    problems: list[str] = []
    checker.check_all(str(tmp_path), problems)
    return problems


def test_consistent_trio_passes(tmp_path):
    rows = _per_part_rows()
    _write_trio(tmp_path, rows)
    assert _problems(tmp_path) == []


def test_heldout_split_is_rejected(tmp_path):
    rows = _per_part_rows()
    rows[0]["split"] = "heldout"
    _write_trio(tmp_path, rows)
    problems = _problems(tmp_path)
    assert any("is not dev" in problem for problem in problems), problems


def test_class_count_mismatch_is_rejected(tmp_path):
    rows = _per_part_rows()
    _write_trio(tmp_path, rows)
    path = tmp_path / checker.CLASSES_NAME
    classes = _read(path)
    for row in classes:
        if row["dimension"] == "gap-class" and row["key"] == "names-no-inline-record":
            row["n_parts"] = "99"
    _write_rows(path, checker.CLASSES_HEADER, classes)
    problems = _problems(tmp_path)
    assert any("names-no-inline-record" in problem and "recomputed" in problem for problem in problems), problems


def test_missing_version_row_is_rejected(tmp_path):
    rows = _per_part_rows()
    _write_trio(tmp_path, rows)
    path = tmp_path / checker.VERSION_MATRIX_NAME
    matrix = _read(path)
    matrix = [row for row in matrix if row["detected_version"] != "V5R13"]
    _write_rows(path, checker.VERSION_MATRIX_HEADER, matrix)
    problems = _problems(tmp_path)
    assert any("missing version V5R13" in problem for problem in problems), problems


def test_value_without_class_change_is_rejected(tmp_path):
    rows = _per_part_rows()
    _write_trio(tmp_path, rows)
    path = tmp_path / checker.PER_PART_NAME
    per_part = _read(path)
    for row in per_part:
        if row["gap_class"] == "names-no-inline-record":
            row["param_value_sites"] = "1"
    _write_rows(path, checker.PER_PART_HEADER, per_part)
    problems = _problems(tmp_path)
    assert any("names-no-inline-record with a value site" in problem for problem in problems), problems


def test_bad_width_is_rejected(tmp_path):
    rows = _per_part_rows()
    _write_trio(tmp_path, rows)
    path = tmp_path / checker.PER_PART_NAME
    header = list(checker.PER_PART_HEADER)
    header.remove("runtime_s")
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow([row[key] for key in header])
    problems = _problems(tmp_path)
    assert any("header mismatch" in problem for problem in problems), problems
