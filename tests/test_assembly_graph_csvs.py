"""Synthetic tests for the assembly-graph CSV checker (dyn-36).

The checker (``scripts/triage/check_assembly_graph_csvs.py``) is the
mechanical gate of the ``docs/evidence/data/assembly-graph-*.csv`` family.
These tests build a small valid family in a temp directory and corrupt one
column at a time: width, unresolved sums, pose flags, summary arithmetic and
the pose-to-summary aggregation must each fail closed.  No corpus access.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import check_assembly_graph_csvs as checker  # noqa: E402
import eval_assembly_graph as ev  # noqa: E402

PRODUCT_OK = {
    "sha16": "0123456789abcdef",
    "path": "repo/model/Asm.CATProduct",
    "repo": "repo",
    "detected_version": "V5R26",
    "ok": 1,
    "nodes": 4, "products": 1, "parts": 3, "edges": 3, "leaves": 3,
    "leaves_with_bbox": 3, "instance_total": 4, "constraints": 2, "cycles": 0,
    "unresolved_total": 3,
    "unresolved_kinds": "missing-file:2;undecodable-placement:1",
    "parts_max_instances": 2,
    "runtime_s": "0.123",
    "error": "",
}

PRODUCT_FAIL = {
    **PRODUCT_OK,
    "sha16": "fedcba9876543210",
    "path": "repo/model/Bad.CATProduct",
    "ok": 0, "nodes": 0, "products": 0, "parts": 0, "edges": 0, "leaves": 0,
    "leaves_with_bbox": 0, "instance_total": 0, "constraints": 0, "cycles": 0,
    "unresolved_total": 0, "unresolved_kinds": "", "parts_max_instances": 0,
    "runtime_s": "120.000",
    "error": "timeout after 120 s",
}


def _pose(path, status, *, center=("1.000000", "2.000000", "3.000000"),
          solid="42", distance="", within_1=0, within_5=0):
    return {
        "assembly": "Asm", "frame": "w9_scale_1", "instance_path": path,
        "part_name": path.split("/")[-1], "leaf_status": status,
        "leaf_center_x": center[0], "leaf_center_y": center[1],
        "leaf_center_z": center[2],
        "paired_solid": solid, "oracle_solid_name": "Body.1" if solid else "",
        "oracle_center_x_mm": "10.000000" if solid else "",
        "oracle_center_y_mm": "10.000000" if solid else "",
        "oracle_center_z_mm": "10.000000" if solid else "",
        "distance_mm": distance,
        "within_1mm": within_1, "within_5mm": within_5,
    }


POSES = [
    _pose("P1", "paired", distance="0.500000", within_1=1, within_5=1),
    _pose("P2", "paired", distance="3.000000", within_5=1),
    _pose("P3", "no-pose", center=("", "", ""), solid=""),
]

SUMMARY = {
    "assembly": "Asm", "frame": "w9_scale_1", "scale": "1", "graph_ok": 1,
    "graph_nodes": 4, "graph_edges": 3, "graph_leaves": 3,
    "leaves_with_pose": 2, "leaves_with_bbox": 2, "paired": 2,
    "within_1mm": 1, "within_5mm": 2,
    "pct_1mm": "33.333", "pct_5mm": "66.667",
    "pct_paired_1mm": "50.000", "pct_paired_5mm": "100.000",
    "oracle_solids": 5, "runtime_s": "1.000", "note": "",
}


def _family(directory, *, products=None, poses=None, summary=None):
    def write(name, header, rows):
        with (directory / name).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=header)
            writer.writeheader()
            writer.writerows(rows)

    write(ev.PRODUCTS_CSV, ev.PRODUCTS_HEADER,
          [PRODUCT_OK, PRODUCT_FAIL] if products is None else products)
    write(ev.POSES_CSV, ev.POSES_HEADER, POSES if poses is None else poses)
    write(ev.SUMMARY_CSV, ev.SUMMARY_HEADER, [SUMMARY] if summary is None else summary)


def test_valid_family_passes(tmp_path):
    _family(tmp_path)
    assert checker.check_dir(tmp_path) == []


def test_unresolved_sum_mismatch_fails(tmp_path):
    _family(tmp_path, products=[{**PRODUCT_OK, "unresolved_total": 99}])
    errors = checker.check_dir(tmp_path)
    assert any("unresolved_total" in error for error in errors)


def test_failed_row_with_counts_fails(tmp_path):
    _family(tmp_path, products=[{**PRODUCT_FAIL, "nodes": 3}])
    errors = checker.check_dir(tmp_path)
    assert any("non-zero counts" in error for error in errors)


def test_shifted_row_fails(tmp_path):
    _family(tmp_path)
    path = tmp_path / ev.PRODUCTS_CSV
    with path.open("a", encoding="utf-8") as fh:
        fh.write("too,many,fields\n")
    errors = checker.check_dir(tmp_path)
    assert any("fields" in error for error in errors)


def test_within_1mm_with_far_distance_fails(tmp_path):
    poses = [dict(POSES[0], distance_mm="2.000000")]
    _family(tmp_path, poses=poses,
            summary=[{**SUMMARY, "graph_leaves": 1, "leaves_with_pose": 1,
                      "leaves_with_bbox": 1, "paired": 1, "within_1mm": 1,
                      "within_5mm": 1, "pct_1mm": "100.000",
                      "pct_5mm": "100.000", "pct_paired_1mm": "100.000",
                      "pct_paired_5mm": "100.000"}])
    errors = checker.check_dir(tmp_path)
    assert any("within_1mm but distance" in error for error in errors)


def test_paired_row_without_distance_fails(tmp_path):
    _family(tmp_path, poses=[_pose("P1", "paired")])
    errors = checker.check_dir(tmp_path)
    assert any("paired row without a distance" in error for error in errors)


def test_summary_percentage_mismatch_fails(tmp_path):
    _family(tmp_path, summary=[{**SUMMARY, "pct_1mm": "0.000"}])
    errors = checker.check_dir(tmp_path)
    assert any("pct_1mm" in error for error in errors)


def test_summary_disagrees_with_pose_rows_fails(tmp_path):
    _family(tmp_path, summary=[{**SUMMARY, "paired": 3, "within_5mm": 2,
                                "pct_paired_1mm": "33.333",
                                "pct_paired_5mm": "66.667"}])
    errors = checker.check_dir(tmp_path)
    assert any("paired 3 != pose rows 2" in error for error in errors)


def test_missing_file_fails(tmp_path):
    _family(tmp_path)
    (tmp_path / ev.SUMMARY_CSV).unlink()
    errors = checker.check_dir(tmp_path)
    assert any("missing" in error for error in errors)
