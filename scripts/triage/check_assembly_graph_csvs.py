#!/usr/bin/env python3
"""CSV hygiene and arithmetic for the assembly-graph evidence family (dyn-36).

The dispatch rule (docs/agents/dispatch-recipes.md, hard rules) requires a
new evidence-data family to land with its mechanical checker.  The family is
``docs/evidence/data/assembly-graph-*.csv``:

- ``assembly-graph-products.csv`` -- one row per dev product;
- ``assembly-graph-tr1700-poses.csv`` -- one row per TR-1700 leaf;
- ``assembly-graph-summary.csv`` -- one row per TR-1700 assembly.

Checked here (beyond header width, which catches an unquoted comma shifting a
row into the wrong columns):

- products: ``ok`` is 0/1; every count is a non-negative integer;
  ``unresolved_total`` equals the sum of the ``kind:count`` pairs of
  ``unresolved_kinds``; a failed row carries an error and no counts.
- poses: ``within_1mm <= within_5mm``; a within flag implies a paired solid
  and the matching distance bound; a paired row has a distance; a
  non-paired row has no within flag; a row with a pose has its centre.
- summary: ``within_1mm <= within_5mm <= paired <= graph_leaves``;
  ``leaves_with_*`` are bounded by the leaves; every percentage is the
  rounded arithmetic on its row; and the pose rows aggregate back to the
  assembly's summary (rows, paired, within counts, leaves with a centre).

Run::

    .venv/bin/python scripts/triage/check_assembly_graph_csvs.py
    .venv/bin/python scripts/triage/check_assembly_graph_csvs.py --dir <path>
"""

from __future__ import annotations

import argparse
import collections
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")
sys.path.insert(0, os.path.join(ROOT, "src"))

from catpart.assembly.graph import UNRESOLVED_KINDS  # noqa: E402

PRODUCTS = "assembly-graph-products.csv"
POSES = "assembly-graph-tr1700-poses.csv"
SUMMARY = "assembly-graph-summary.csv"

PRODUCT_INT_FIELDS = (
    "nodes", "products", "parts", "edges", "leaves", "leaves_with_bbox",
    "instance_total", "constraints", "cycles", "unresolved_total",
    "parts_max_instances",
)
POSE_STATUSES = {"paired", "no-pose", "no-oracle-solid", "unpaired"}


def _read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return reader.fieldnames or [], rows


def _int(value):
    return int(value)


def _flag(value):
    return value in ("0", "1")


def check_products(rows):
    """Products-CSV failures (one row per dev product)."""
    errors = []
    for number, row in enumerate(rows, start=2):
        where = f"{PRODUCTS} row {number}"
        if row["ok"] not in ("0", "1"):
            errors.append(f"{where}: ok must be 0/1, got {row['ok']!r}")
        try:
            counts = {name: _int(row[name]) for name in PRODUCT_INT_FIELDS}
        except (TypeError, ValueError):
            errors.append(f"{where}: a count column is not an integer")
            continue
        for name, value in counts.items():
            if value < 0:
                errors.append(f"{where}: {name} is negative ({value})")
        try:
            runtime = float(row["runtime_s"])
        except ValueError:
            errors.append(f"{where}: runtime_s is not a number")
            runtime = -1.0
        if runtime < 0:
            errors.append(f"{where}: runtime_s is negative")
        kinds = {}
        if row["unresolved_kinds"]:
            for item in row["unresolved_kinds"].split(";"):
                kind, _, count = item.partition(":")
                if kind not in UNRESOLVED_KINDS:
                    errors.append(f"{where}: unknown unresolved kind {kind!r}")
                try:
                    kinds[kind] = _int(count)
                except ValueError:
                    errors.append(f"{where}: bad unresolved count {item!r}")
                    kinds[kind] = -1
        if sum(kinds.values()) != counts["unresolved_total"]:
            errors.append(
                f"{where}: unresolved_total {counts['unresolved_total']} != "
                f"sum of kinds {sum(kinds.values())}"
            )
        if row["ok"] == "0":
            if not row["error"]:
                errors.append(f"{where}: failed row without an error text")
            if any(counts.values()):
                errors.append(f"{where}: failed row carries non-zero counts")
        elif row["error"]:
            errors.append(f"{where}: ok row with an error text")
        if counts["parts_max_instances"] > counts["instance_total"]:
            errors.append(f"{where}: parts_max_instances exceeds instance_total")
    return errors


def check_poses(rows):
    """Poses-CSV failures (one row per TR-1700 leaf)."""
    errors = []
    for number, row in enumerate(rows, start=2):
        where = f"{POSES} row {number}"
        status = row["leaf_status"]
        if status not in POSE_STATUSES:
            errors.append(f"{where}: unknown leaf_status {status!r}")
            continue
        for name in ("within_1mm", "within_5mm"):
            if not _flag(row[name]):
                errors.append(f"{where}: {name} must be 0/1, got {row[name]!r}")
        if row["within_1mm"] == "1" and row["within_5mm"] != "1":
            errors.append(f"{where}: within_1mm without within_5mm")
        if row["within_5mm"] == "1" and status != "paired":
            errors.append(f"{where}: within_5mm on a non-paired row")
        distance = None
        if row["distance_mm"]:
            try:
                distance = float(row["distance_mm"])
            except ValueError:
                errors.append(f"{where}: distance_mm is not a number")
        if status == "paired" and distance is None:
            errors.append(f"{where}: paired row without a distance")
        if status != "paired":
            if distance is not None:
                errors.append(f"{where}: non-paired row with a distance")
            if row["within_1mm"] == "1" or row["within_5mm"] == "1":
                errors.append(f"{where}: non-paired row with a within flag")
        if distance is not None:
            if row["within_1mm"] == "1" and distance > 1.0:
                errors.append(f"{where}: within_1mm but distance {distance}")
            if row["within_5mm"] == "1" and distance > 5.0:
                errors.append(f"{where}: within_5mm but distance {distance}")
        has_center = all(row[f"leaf_center_{axis}"] for axis in "xyz")
        partial = any(row[f"leaf_center_{axis}"] for axis in "xyz") and not has_center
        if partial:
            errors.append(f"{where}: partial leaf centre")
        if status == "no-pose" and has_center:
            errors.append(f"{where}: no-pose row with a centre")
        if status != "no-pose" and not has_center:
            errors.append(f"{where}: row without a centre outside no-pose")
    return errors


def _pct(part, whole):
    return f"{100.0 * part / whole:.3f}" if whole else "0.000"


def check_summary(rows, pose_rows):
    """Summary-CSV failures, including the aggregation of the pose rows."""
    errors = []
    by_assembly = collections.defaultdict(list)
    for row in pose_rows:
        by_assembly[row["assembly"]].append(row)
    for number, row in enumerate(rows, start=2):
        where = f"{SUMMARY} row {number}"
        try:
            leaves = _int(row["graph_leaves"])
            paired = _int(row["paired"])
            within_1 = _int(row["within_1mm"])
            within_5 = _int(row["within_5mm"])
            with_pose = _int(row["leaves_with_pose"])
            with_bbox = _int(row["leaves_with_bbox"])
        except ValueError:
            errors.append(f"{where}: a count column is not an integer")
            continue
        if row["graph_ok"] not in ("0", "1"):
            errors.append(f"{where}: graph_ok must be 0/1")
        for name, value in (("graph_leaves", leaves), ("paired", paired),
                           ("within_1mm", within_1), ("within_5mm", within_5)):
            if value < 0:
                errors.append(f"{where}: {name} is negative")
        if not (within_1 <= within_5 <= paired <= leaves):
            errors.append(
                f"{where}: expected within_1mm <= within_5mm <= paired <= leaves"
            )
        if with_pose > leaves or with_bbox > leaves:
            errors.append(f"{where}: leaves_with_* exceeds graph_leaves")
        if row["graph_ok"] == "0" and leaves:
            errors.append(f"{where}: failed graph with leaves")
        for value, field, whole in (
            (within_1, "pct_1mm", leaves),
            (within_5, "pct_5mm", leaves),
            (within_1, "pct_paired_1mm", paired),
            (within_5, "pct_paired_5mm", paired),
        ):
            expected = _pct(value, whole)
            if row[field] != expected:
                errors.append(f"{where}: {field} {row[field]!r} != {expected!r}")

        assembly_rows = by_assembly.get(row["assembly"], [])
        if row["graph_ok"] == "1" and len(assembly_rows) != leaves:
            errors.append(
                f"{where}: {len(assembly_rows)} pose rows for {leaves} leaves"
            )
        if assembly_rows:
            checks = (
                ("paired", sum(1 for r in assembly_rows if r["leaf_status"] == "paired")),
                ("within_1mm", sum(1 for r in assembly_rows if r["within_1mm"] == "1")),
                ("within_5mm", sum(1 for r in assembly_rows if r["within_5mm"] == "1")),
                ("leaves_with_bbox",
                 sum(1 for r in assembly_rows if r["leaf_center_x"])),
            )
            for field, measured in checks:
                if _int(row[field]) != measured:
                    errors.append(
                        f"{where}: {field} {row[field]} != pose rows {measured}"
                    )
    return errors


def _width_errors(path):
    """Rows whose field count differs from the header (shifted columns)."""
    errors = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        try:
            width = len(next(reader))
        except StopIteration:
            return [f"{os.path.basename(path)}: empty file"]
        for number, row in enumerate(reader, start=2):
            if len(row) != width:
                errors.append(
                    f"{os.path.basename(path)} row {number}: {len(row)} fields, "
                    f"header has {width}"
                )
    return errors


def check_dir(directory=DATA_DIR):
    """Every failure of the assembly-graph CSV family in ``directory``."""
    errors = []
    paths = {}
    for name in (PRODUCTS, POSES, SUMMARY):
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            errors.append(f"{name}: missing")
        else:
            paths[name] = path
    if errors:
        return errors
    for path in paths.values():
        errors.extend(_width_errors(path))
    if errors:
        return errors
    _products_header, products = _read(paths[PRODUCTS])
    _poses_header, poses = _read(paths[POSES])
    _summary_header, summary = _read(paths[SUMMARY])
    errors.extend(check_products(products))
    errors.extend(check_poses(poses))
    errors.extend(check_summary(summary, poses))
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=DATA_DIR)
    args = parser.parse_args(argv)
    errors = check_dir(args.dir)
    for error in errors:
        print(f"assembly-graph CSV: FAIL {error}", file=sys.stderr)
    if errors:
        return 1
    print("assembly-graph CSV: 3 files parse at header width with consistent counts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
