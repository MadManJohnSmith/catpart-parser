#!/usr/bin/env python3
"""Mechanical check of the version-diff evidence CSVs (dyn-34).

The dispatch rule requires a new evidence-data family to land with its
width/format check.  This checker validates the two committed files of the
version-diff family:

- ``docs/evidence/data/version-diff-pairs.csv`` -- exact header, unique
  ``vd-NNNN`` pair ids, non-negative integer counts, parseable numbers,
  ``explained_fraction`` in [0, 1] consistent with
  ``explained / changed``, and ``explained + unexplained == changed``;
- ``docs/evidence/data/version-diff-summary.csv`` -- exact header, unique
  metrics, and every aggregate re-derived from the pair rows (totals,
  agreement counts, pair counts) so the note's prose cannot drift from
  the data.

Run::

    .venv/bin/python scripts/triage/check_version_diff_csvs.py
    .venv/bin/python scripts/triage/check_version_diff_csvs.py --dir <path>
"""

from __future__ import annotations

import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

PAIRS_FILE = "version-diff-pairs.csv"
SUMMARY_FILE = "version-diff-summary.csv"

PAIRS_HEADER = [
    "pair_id",
    "repo",
    "path",
    "kind",
    "size_a",
    "size_b",
    "status",
    "runtime_s",
    "features_added",
    "features_removed",
    "features_renamed",
    "params_added",
    "params_removed",
    "params_changed",
    "constraints_added",
    "constraints_removed",
    "instances_added",
    "instances_removed",
    "instances_moved",
    "bbox_extent_delta_max",
    "volume_delta",
    "triangle_count_delta",
    "face_group_count_delta",
    "face_groups_changed",
    "mesh_status",
    "changed_bytes",
    "explained_bytes",
    "unexplained_bytes",
    "explained_fraction",
    "semantic_items",
    "nonempty_explained",
    "param_geom_checked",
    "param_geom_agree",
    "param_geom_disagree",
]

SUMMARY_HEADER = ["metric", "value", "detail"]

INT_COLUMNS = [
    "size_a",
    "size_b",
    "features_added",
    "features_removed",
    "features_renamed",
    "params_added",
    "params_removed",
    "params_changed",
    "constraints_added",
    "constraints_removed",
    "instances_added",
    "instances_removed",
    "instances_moved",
    "triangle_count_delta",
    "face_group_count_delta",
    "face_groups_changed",
    "changed_bytes",
    "explained_bytes",
    "unexplained_bytes",
    "semantic_items",
    "param_geom_checked",
    "param_geom_agree",
    "param_geom_disagree",
]

#: Integer columns that are empty when geometry was not decoded.
NULLABLE_INT_COLUMNS = {
    "triangle_count_delta",
    "face_group_count_delta",
    "face_groups_changed",
}

STATUS_VALUES = {"ok", "timeout", "error"}
MESH_STATUS_VALUES = {"ok", "skipped", "unavailable", "timeout", "error"}

def _as_int(value) -> int:
    return int(value) if value not in ("", None) else 0


#: metric -> how to re-derive its value from the pair rows.
DERIVED = {
    "pairs_total": lambda rows: len(rows),
    "pairs_evaluated": lambda rows: sum(1 for r in rows if r["status"] == "ok"),
    "pairs_timeout": lambda rows: sum(1 for r in rows if r["status"] == "timeout"),
    "pairs_error": lambda rows: sum(1 for r in rows if r["status"] == "error"),
    "pairs_identical": lambda rows: sum(
        1 for r in rows if _as_int(r["changed_bytes"]) == 0
    ),
    "pairs_mesh_exported": lambda rows: sum(1 for r in rows if r["mesh_status"] == "ok"),
    "pairs_mesh_unavailable": lambda rows: sum(
        1 for r in rows if r["mesh_status"] == "unavailable"
    ),
    "pairs_with_explained_diff": lambda rows: sum(
        1 for r in rows if r["nonempty_explained"] == "yes"
    ),
    "pairs_with_explained_bytes": lambda rows: sum(
        1 for r in rows if _as_int(r["explained_bytes"]) > 0
    ),
    "pairs_with_parameter_change": lambda rows: sum(
        1 for r in rows if _as_int(r["params_changed"]) > 0
    ),
    "pairs_with_geometry_change": lambda rows: sum(
        1
        for r in rows
        if r["mesh_status"] == "ok"
        and (
            _as_int(r["triangle_count_delta"]) != 0
            or _as_int(r["face_groups_changed"]) > 0
            or r["bbox_extent_delta_max"] not in ("", "0")
            or r["volume_delta"] not in ("", "0")
        )
    ),
    "changed_bytes_total": lambda rows: sum(_as_int(r["changed_bytes"]) for r in rows),
    "explained_bytes_total": lambda rows: sum(
        _as_int(r["explained_bytes"]) for r in rows
    ),
    "unexplained_bytes_total": lambda rows: sum(
        _as_int(r["unexplained_bytes"]) for r in rows
    ),
    "param_geom_checked": lambda rows: sum(_as_int(r["param_geom_checked"]) for r in rows),
    "param_geom_agree": lambda rows: sum(_as_int(r["param_geom_agree"]) for r in rows),
    "param_geom_disagree": lambda rows: sum(
        _as_int(r["param_geom_disagree"]) for r in rows
    ),
}

def _read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            return None, []
        return header, list(reader)


def _fail(message):
    print(f"version-diff CSV: FAIL {message}", file=sys.stderr)
    return 1


def check_pairs(path):
    header, rows = _read(path)
    if header != PAIRS_HEADER:
        return None, _fail(f"{PAIRS_FILE}: header mismatch: {header!r}")
    out = []
    seen = set()
    for number, row in enumerate(rows, start=2):
        if len(row) != len(PAIRS_HEADER):
            return None, _fail(f"{PAIRS_FILE} row {number}: width {len(row)}")
        record = dict(zip(PAIRS_HEADER, row))
        if record["pair_id"] in seen:
            return None, _fail(f"{PAIRS_FILE} row {number}: duplicate id")
        seen.add(record["pair_id"])
        if record["status"] not in STATUS_VALUES:
            return None, _fail(f"{PAIRS_FILE} row {number}: status")
        if record["mesh_status"] not in MESH_STATUS_VALUES:
            return None, _fail(f"{PAIRS_FILE} row {number}: mesh_status")
        if record["nonempty_explained"] not in ("yes", "no"):
            return None, _fail(f"{PAIRS_FILE} row {number}: nonempty_explained")
        for column in INT_COLUMNS:
            if column in NULLABLE_INT_COLUMNS and record[column] == "":
                continue
            try:
                value = int(record[column])
            except ValueError:
                return None, _fail(f"{PAIRS_FILE} row {number}: {column} not an int")
            if column not in ("triangle_count_delta", "face_group_count_delta") and value < 0:
                return None, _fail(f"{PAIRS_FILE} row {number}: {column} negative")
        try:
            runtime = float(record["runtime_s"])
            fraction = float(record["explained_fraction"])
        except ValueError:
            return None, _fail(f"{PAIRS_FILE} row {number}: number parse")
        if runtime < 0:
            return None, _fail(f"{PAIRS_FILE} row {number}: runtime negative")
        if not 0.0 <= fraction <= 1.0:
            return None, _fail(f"{PAIRS_FILE} row {number}: fraction out of range")
        changed = int(record["changed_bytes"])
        explained = int(record["explained_bytes"])
        unexplained = int(record["unexplained_bytes"])
        if explained + unexplained != changed:
            return None, _fail(f"{PAIRS_FILE} row {number}: byte accounting")
        if changed:
            expected = explained / changed
            if abs(expected - fraction) > 1e-6:
                return None, _fail(f"{PAIRS_FILE} row {number}: fraction drift")
        for column in ("bbox_extent_delta_max", "volume_delta"):
            if record[column] not in ("",):
                try:
                    float(record[column])
                except ValueError:
                    return None, _fail(f"{PAIRS_FILE} row {number}: {column}")
        out.append(
            {
                key: (
                    int(value)
                    if key in INT_COLUMNS and value != ""
                    else value
                )
                for key, value in record.items()
            }
        )
    return out, 0


def check_summary(path, rows):
    header, lines = _read(path)
    if header != SUMMARY_HEADER:
        return _fail(f"{SUMMARY_FILE}: header mismatch: {header!r}")
    metrics = {}
    for number, line in enumerate(lines, start=2):
        if len(line) != len(SUMMARY_HEADER):
            return _fail(f"{SUMMARY_FILE} row {number}: width {len(line)}")
        metric, value, _detail = line
        if metric in metrics:
            return _fail(f"{SUMMARY_FILE} row {number}: duplicate metric {metric}")
        metrics[metric] = value
    for metric, derive in DERIVED.items():
        if metric not in metrics:
            return _fail(f"{SUMMARY_FILE}: missing metric {metric}")
        expected = derive(rows)
        try:
            got = float(metrics[metric])
        except ValueError:
            return _fail(f"{SUMMARY_FILE}: {metric} is not numeric")
        if abs(got - expected) > 1e-9:
            return _fail(
                f"{SUMMARY_FILE}: {metric} = {metrics[metric]} but rows give {expected}"
            )
    if "explained_fraction" in metrics:
        changed = sum(r["changed_bytes"] for r in rows)
        explained = sum(r["explained_bytes"] for r in rows)
        expected = (explained / changed) if changed else 1.0
        if abs(float(metrics["explained_fraction"]) - expected) > 1e-6:
            return _fail(f"{SUMMARY_FILE}: explained_fraction drift")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=DATA_DIR)
    args = parser.parse_args(argv)
    rows, code = check_pairs(os.path.join(args.dir, PAIRS_FILE))
    if code:
        return code
    code = check_summary(os.path.join(args.dir, SUMMARY_FILE), rows)
    if code:
        return code
    print(
        f"version-diff CSV: {len(rows)} pairs parse; summary reproduces from rows"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
