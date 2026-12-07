#!/usr/bin/env python3
"""CSV hygiene and arithmetic for the assembly-resolution evidence family (dyn-46).

The dispatch rule (docs/agents/dispatch-recipes.md, hard rules) requires a
new evidence-data family to land with its mechanical checker.  The family is
``docs/evidence/data/assembly-resolution-*.csv``:

- ``assembly-resolution-missing-file.csv`` -- class counts + samples of the
  dyn-36 missing-file records, labelled by the normalisation ladder;
- ``assembly-resolution-placements.csv`` -- class counts + hexdump samples
  of the dyn-36 undecodable-placement records, plus the record-shape census;
- ``assembly-resolution-tr1700-before-after.csv`` -- one row per TR-1700
  assembly with the committed dyn-36 measurement as the "before" side.

Checked here (beyond header width, which catches an unquoted comma shifting a
row into the wrong columns):

- missing-file: unique ``(label, rule)`` rows, known labels/rules, the counts
  sum to the missing-file total of the committed dyn-36 products CSV, and a
  non-zero count carries a sample;
- placements: unique classes, the non-``record-shape:`` counts sum to the
  undecodable-placement total of the dyn-36 products CSV, every hexdump is
  even-length hex of at most 64 bytes;
- TR-1700: one row per assembly, the before columns reproduce the committed
  dyn-36 summary, the after status split adds up to the leaves,
  ``within_1mm <= within_5mm <= paired`` and every delta is
  ``after - before``;
- split hygiene: no row mentions the held-out corpus split.

Run::

    .venv/bin/python scripts/triage/check_assembly_resolution_csvs.py
    .venv/bin/python scripts/triage/check_assembly_resolution_csvs.py --dir <path>
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")
sys.path.insert(0, os.path.join(ROOT, "src"))

from catpart.assembly.graph import UNRESOLVED_KINDS  # noqa: E402

MISSING = "assembly-resolution-missing-file.csv"
PLACEMENTS = "assembly-resolution-placements.csv"
TR1700 = "assembly-resolution-tr1700-before-after.csv"
BEFORE_SUMMARY = "assembly-graph-summary.csv"
BEFORE_PRODUCTS = "assembly-graph-products.csv"

MISSING_HEADER = ["label", "rule", "count", "documents", "sample"]
PLACEMENT_HEADER = [
    "class", "count", "documents", "position_records", "own_children",
    "explicit", "identity", "shared", "records_129b", "pool_position",
    "hexdump", "detail", "sample",
]
TR1700_HEADER = [
    "assembly", "before_leaves", "before_with_pose", "before_paired",
    "before_within_1mm", "before_within_5mm", "after_leaves",
    "after_with_pose", "after_paired", "after_within_1mm",
    "after_within_5mm", "after_no_pose", "after_no_oracle_solid",
    "after_unpaired", "delta_leaves", "delta_1mm", "delta_5mm", "note",
]

MISSING_LABELS = {"exact", "normalised", "ambiguous", "absent"}
MISSING_RULES = {
    "none", "whitespace", "instance-ordinal", "copy-suffix", "separator", "path",
}
AFTER_GRAPH = "after-graph"
TR1700_INT_FIELDS = TR1700_HEADER[1:-1]
HEXDUMP_BYTES = 64
HELD_OUT_MARKER = "heldout"


def _read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return reader.fieldnames or [], rows


def _width_errors(path):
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


def _int(value, where, field, errors):
    try:
        number = int(value)
    except (TypeError, ValueError):
        errors.append(f"{where}: {field} is not an integer ({value!r})")
        return None
    if number < 0:
        errors.append(f"{where}: {field} is negative ({number})")
    return number


def _counts_from_products(rows, kind):
    total = 0
    for row in rows:
        for item in (row.get("unresolved_kinds") or "").split(";"):
            name, _, count = item.partition(":")
            if name == kind:
                total += int(count)
    return total


def _is_hexdump(value):
    return (
        len(value) % 2 == 0
        and len(value) <= HEXDUMP_BYTES * 2
        and all(char in "0123456789abcdef" for char in value)
    )


def check_missing(rows, expected_total):
    errors = []
    seen = set()
    total = 0
    after_graph = 0
    for number, row in enumerate(rows, start=2):
        where = f"{MISSING} row {number}"
        key = (row["label"], row["rule"])
        if key in seen:
            errors.append(f"{where}: duplicate class {key}")
        seen.add(key)
        if row["label"] == AFTER_GRAPH:
            # Post-change graph totals, not part of the dyn-36 ladder total.
            if row["rule"] not in UNRESOLVED_KINDS:
                errors.append(f"{where}: unknown unresolved kind {row['rule']!r}")
            count = _int(row["count"], where, "count", errors)
            if count is not None:
                after_graph += count
            continue
        if row["label"] not in MISSING_LABELS:
            errors.append(f"{where}: unknown label {row['label']!r}")
        base_rule, _, target = row["rule"].partition("/")
        if base_rule not in MISSING_RULES:
            errors.append(f"{where}: unknown rule {row['rule']!r}")
        if target and target not in ("CATPart", "CATProduct"):
            errors.append(f"{where}: unknown resolution target {target!r}")
        count = _int(row["count"], where, "count", errors)
        _int(row["documents"], where, "documents", errors)
        if count is not None:
            total += count
            if count and not row["sample"]:
                errors.append(f"{where}: non-zero count without a sample")
        if HELD_OUT_MARKER in row["sample"]:
            errors.append(f"{where}: held-out split path in the sample")
    if total != expected_total:
        errors.append(f"{MISSING}: counts sum to {total}, expected {expected_total}")
    if after_graph < 0:
        errors.append(f"{MISSING}: negative after-graph total")
    return errors


def check_placements(rows, expected_total):
    errors = []
    seen = set()
    total = 0
    for number, row in enumerate(rows, start=2):
        where = f"{PLACEMENTS} row {number}"
        if row["class"] in seen:
            errors.append(f"{where}: duplicate class {row['class']!r}")
        seen.add(row["class"])
        count = _int(row["count"], where, "count", errors)
        if row["class"].startswith(("record-shape:", "experiment:")):
            pass  # census / pre-registered experiment rows, not the 5,216 family
        elif count is not None:
            total += count
        if row["hexdump"] and not _is_hexdump(row["hexdump"]):
            errors.append(
                f"{where}: hexdump is not even-length hex of <= {HEXDUMP_BYTES} bytes"
            )
        for field in ("detail", "sample"):
            if HELD_OUT_MARKER in row[field]:
                errors.append(f"{where}: held-out split path in {field}")
    if total != expected_total:
        errors.append(f"{PLACEMENTS}: counts sum to {total}, expected {expected_total}")
    return errors


def check_tr1700(rows, before_rows):
    errors = []
    seen = set()
    for number, row in enumerate(rows, start=2):
        where = f"{TR1700} row {number}"
        assembly = row["assembly"]
        if assembly in seen:
            errors.append(f"{where}: duplicate assembly {assembly!r}")
        seen.add(assembly)
        values = {}
        for field in TR1700_INT_FIELDS:
            values[field] = _int(row[field], where, field, errors)
        if any(value is None for value in values.values()):
            continue
        old = before_rows.get(assembly)
        if old is None:
            errors.append(f"{where}: assembly {assembly!r} missing from {BEFORE_SUMMARY}")
            continue
        for after_field, before_field in (
            ("before_leaves", "graph_leaves"),
            ("before_with_pose", "leaves_with_pose"),
            ("before_paired", "paired"),
            ("before_within_1mm", "within_1mm"),
            ("before_within_5mm", "within_5mm"),
        ):
            if values[after_field] != int(old[before_field]):
                errors.append(
                    f"{where}: {after_field} {values[after_field]} != committed "
                    f"{BEFORE_SUMMARY} {before_field} {old[before_field]}"
                )
        if not (
            values["after_within_1mm"]
            <= values["after_within_5mm"]
            <= values["after_paired"]
            <= values["after_leaves"]
        ):
            errors.append(
                f"{where}: expected after_within_1mm <= after_within_5mm "
                "<= after_paired <= after_leaves"
            )
        statuses = (
            values["after_paired"] + values["after_no_oracle_solid"]
            + values["after_unpaired"] + values["after_no_pose"]
        )
        if statuses != values["after_leaves"]:
            errors.append(
                f"{where}: after status split {statuses} != after_leaves "
                f"{values['after_leaves']}"
            )
        if not (
            values["after_paired"] + values["after_no_oracle_solid"]
            + values["after_unpaired"]
            <= values["after_with_pose"]
            <= values["after_leaves"]
        ):
            errors.append(f"{where}: after_with_pose outside its bounds")
        for delta, after_field, before_field in (
            ("delta_leaves", "after_leaves", "before_leaves"),
            ("delta_1mm", "after_within_1mm", "before_within_1mm"),
            ("delta_5mm", "after_within_5mm", "before_within_5mm"),
        ):
            expected = values[after_field] - values[before_field]
            if values[delta] != expected:
                errors.append(f"{where}: {delta} {values[delta]} != {expected}")
    if HELD_OUT_MARKER in " ".join(row["note"] for row in rows):
        errors.append(f"{TR1700}: held-out split path in a note")
    return errors


def check_dir(directory=DATA_DIR):
    """Every failure of the assembly-resolution CSV family in ``directory``."""
    errors = []
    paths = {}
    for name in (MISSING, PLACEMENTS, TR1700, BEFORE_SUMMARY, BEFORE_PRODUCTS):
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
    missing_header, missing = _read(paths[MISSING])
    placement_header, placements = _read(paths[PLACEMENTS])
    tr1700_header, tr1700 = _read(paths[TR1700])
    before_header, before = _read(paths[BEFORE_SUMMARY])
    products_header, products = _read(paths[BEFORE_PRODUCTS])
    for name, got, want in (
        (MISSING, missing_header, MISSING_HEADER),
        (PLACEMENTS, placement_header, PLACEMENT_HEADER),
        (TR1700, tr1700_header, TR1700_HEADER),
    ):
        if got != want:
            errors.append(f"{name}: header {got} != {want}")
    if errors:
        return errors
    expected_missing = _counts_from_products(products, "missing-file")
    expected_placements = _counts_from_products(products, "undecodable-placement")
    before_rows = {row["assembly"]: row for row in before}
    errors.extend(check_missing(missing, expected_missing))
    errors.extend(check_placements(placements, expected_placements))
    errors.extend(check_tr1700(tr1700, before_rows))
    return errors


def _selftest_family(directory):
    """A minimal consistent family of the three CSVs plus their two inputs."""
    products = "sha16,unresolved_kinds\nabc,missing-file:3;undecodable-placement:2\n"
    summary = (
        "assembly,graph_leaves,leaves_with_pose,paired,within_1mm,within_5mm\n"
        "BW-test,10,5,4,1,2\n"
    )
    (directory / BEFORE_PRODUCTS).write_text(products, encoding="utf-8")
    (directory / BEFORE_SUMMARY).write_text(summary, encoding="utf-8")
    families = (
        (MISSING, MISSING_HEADER, [
            {"label": "normalised", "rule": "instance-ordinal/CATPart", "count": 2,
             "documents": 1, "sample": "model/P.CATProduct::Adaptive.1 -> Adaptive.CATPart"},
            {"label": "absent", "rule": "none", "count": 1, "documents": 1,
             "sample": "model/P.CATProduct::Ghost"},
        ]),
        (PLACEMENTS, PLACEMENT_HEADER, [
            {"class": "position-count-mismatch", "count": 2, "documents": 1,
             "position_records": 4, "own_children": 3, "explicit": 3,
             "identity": 1, "shared": 0, "records_129b": 0, "pool_position": 1,
             "hexdump": "8d81e8f40737", "detail": "count mismatch",
             "sample": "P::A"},
        ]),
        (TR1700, TR1700_HEADER, [{
            "assembly": "BW-test", "before_leaves": 10, "before_with_pose": 5,
            "before_paired": 4, "before_within_1mm": 1, "before_within_5mm": 2,
            "after_leaves": 10, "after_with_pose": 5, "after_paired": 4,
            "after_within_1mm": 1, "after_within_5mm": 2, "after_no_pose": 5,
            "after_no_oracle_solid": 1, "after_unpaired": 0, "delta_leaves": 0,
            "delta_1mm": 0, "delta_5mm": 0, "note": "",
        }]),
    )
    for name, header, rows in families:
        with (directory / name).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=header)
            writer.writeheader()
            writer.writerows(rows)


def selftest():
    """Check the checker accepts a consistent family and rejects a broken one."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        _selftest_family(directory)
        accepted = check_dir(directory)
        if accepted:
            print(f"selftest: FAIL consistent family rejected: {accepted[0]}")
            return 1
        path = directory / TR1700
        rows = list(csv.DictReader(path.open(newline="")))
        rows[0]["delta_1mm"] = "7"
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=TR1700_HEADER)
            writer.writeheader()
            writer.writerows(rows)
        if not check_dir(directory):
            print("selftest: FAIL broken delta accepted")
            return 1
    print("selftest: ok (consistent family accepted, broken delta rejected)")
    return 0


def summary(directory=DATA_DIR):
    """One-line-per-family summary of a checked directory."""
    _header, missing = _read(os.path.join(directory, MISSING))
    _header, placements = _read(os.path.join(directory, PLACEMENTS))
    _header, tr1700 = _read(os.path.join(directory, TR1700))
    ladder = [row for row in missing if row["label"] != AFTER_GRAPH]
    by_label = {}
    for row in ladder:
        by_label[row["label"]] = by_label.get(row["label"], 0) + int(row["count"])
    classes = [
        row for row in placements
        if not row["class"].startswith(("record-shape:", "experiment:"))
    ]
    shapes = [row for row in placements if row["class"].startswith("record-shape:")]
    total = sum(int(row["count"]) for row in classes)
    leaves = sum(int(row["after_leaves"]) for row in tr1700)
    within_1 = sum(int(row["after_within_1mm"]) for row in tr1700)
    within_5 = sum(int(row["after_within_5mm"]) for row in tr1700)
    before_1 = sum(int(row["before_within_1mm"]) for row in tr1700)
    before_5 = sum(int(row["before_within_5mm"]) for row in tr1700)
    print(
        f"missing-file: {sum(by_label.values())} records -> resolved "
        f"{by_label.get('normalised', 0)}, ambiguous {by_label.get('ambiguous', 0)}, "
        f"absent {by_label.get('absent', 0)}, exact {by_label.get('exact', 0)}"
    )
    print(
        f"placements: {total} undecodable records in {len(classes)} classes, "
        f"{len(shapes)} record-shape rows"
    )
    print(
        f"tr1700: {leaves} leaves, within 1 mm {before_1} -> {within_1}, "
        f"within 5 mm {before_5} -> {within_5}"
    )
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=DATA_DIR)
    parser.add_argument("--selftest", action="store_true",
                        help="run the checker on a synthetic family")
    parser.add_argument("--summary", action="store_true",
                        help="print the family totals after checking")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    errors = check_dir(args.dir)
    for error in errors:
        print(f"assembly-resolution CSV: FAIL {error}", file=sys.stderr)
    if errors:
        return 1
    print("assembly-resolution CSV: 3 files parse at header width with consistent counts")
    if args.summary:
        return summary(args.dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
