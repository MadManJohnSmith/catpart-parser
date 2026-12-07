#!/usr/bin/env python3
"""CSV hygiene and arithmetic for the TR-1700 units / 129-byte forensics family (dyn-57).

The dispatch rule (docs/agents/dispatch-recipes.md, hard rules) requires a new
evidence-data family to land with its mechanical checker.  The family is
``docs/evidence/data/tr1700-units-and-129b-*.csv``:

- ``tr1700-units-and-129b-assemblies.csv`` -- one row per (assembly,
  hypothesis) of the TR-1700 unit/frame diagnosis;
- ``tr1700-units-and-129b-records.csv`` -- one row per 129-byte record of the
  dev product documents, with the measured row-frame invariants;
- ``tr1700-units-and-129b-summary.csv`` -- the derived totals (written by
  ``--summary``).

Checked here (beyond header width, which catches an unquoted comma shifting a
row into the wrong columns):

- assemblies: unique ``(assembly, hypothesis)`` rows, every assembly carries
  every registered hypothesis, ``within_1mm <= within_5mm <= paired <=
  leaves``, ordered percentiles, and the ``baseline`` rows reproduce the
  committed dyn-46 TR-1700 measurement (leaves, paired, 1 mm, 5 mm);
- records: unique offsets per document, non-overlapping records, a valid
  marker, the invariant separator, ``quaternion_unit`` iff the record is
  classified ``unit``, the measured row-frame invariants (unit A, unit B,
  orthogonal), an even-length hexdump of at most 64 bytes exactly for the
  non-unit subset, and the marker / non-unit totals of the committed dyn-46
  record-shape census;
- split hygiene: no row mentions the held-out corpus split.

Run::

    .venv/bin/python scripts/triage/check_tr1700_units_and_129b_csvs.py
    .venv/bin/python scripts/triage/check_tr1700_units_and_129b_csvs.py --selftest
    .venv/bin/python scripts/triage/check_tr1700_units_and_129b_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

ASSEMBLIES = "tr1700-units-and-129b-assemblies.csv"
RECORDS = "tr1700-units-and-129b-records.csv"
SUMMARY = "tr1700-units-and-129b-summary.csv"
DYN46_TR1700 = "assembly-resolution-tr1700-before-after.csv"
DYN46_PLACEMENTS = "assembly-resolution-placements.csv"

ASSEMBLIES_HEADER = [
    "assembly", "hypothesis", "step_unit_clauses", "declared_unit_scale",
    "join_scale", "leaf_scale", "oracle_scale", "shift_mm", "leaves", "paired",
    "within_1mm", "within_5mm", "p10_mm", "p50_mm", "p90_mm", "note",
]
RECORDS_HEADER = [
    "marker", "document", "record_index", "offset", "oid", "prev_gap",
    "next_gap", "header_hex", "separator_ok", "tx", "ty", "tz",
    "q0", "q1", "q2", "q3", "q_norm", "q_norm2", "norm_error",
    "a_norm", "b_norm", "ab_dot", "row_frame", "quaternion_unit",
    "extra0", "extra1", "extra2", "extra3", "extra4", "extra5", "extra6",
    "extra7", "classification", "unit_windows", "hypothesis", "frame_match",
    "hexdump64",
]
SUMMARY_HEADER = ["section", "metric", "value", "detail"]

#: The registered hypotheses of the diagnosis (one row per assembly each).
HYPOTHESES = (
    "baseline", "declared-unit", "oracle-x1e3", "oracle-x1e-3",
    "leaf-x1e3", "leaf-x1e-3", "best-fit-scale", "centroid-shift",
)
MARKERS = {"b50327", "b51327"}
CLASSES = {"unit", "near-unit", "non-unit", "zero", "nonfinite"}
HEXDUMP_BYTES = 64
TOL = 1e-9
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


def _float(value, where, field, errors):
    try:
        return float(value)
    except (TypeError, ValueError):
        errors.append(f"{where}: {field} is not a number ({value!r})")
        return None


def _is_hexdump(value):
    return (
        len(value) % 2 == 0
        and len(value) <= HEXDUMP_BYTES * 2
        and all(char in "0123456789abcdef" for char in value)
    )


def check_assemblies(rows, dyn46):
    errors = []
    seen = set()
    by_assembly = {}
    for number, row in enumerate(rows, start=2):
        where = f"{ASSEMBLIES} row {number}"
        key = (row["assembly"], row["hypothesis"])
        if key in seen:
            errors.append(f"{where}: duplicate (assembly, hypothesis) {key}")
        seen.add(key)
        if row["hypothesis"] not in HYPOTHESES:
            errors.append(f"{where}: unknown hypothesis {row['hypothesis']!r}")
        by_assembly.setdefault(row["assembly"], {})[row["hypothesis"]] = row
        values = {}
        for field in ("leaves", "paired", "within_1mm", "within_5mm"):
            values[field] = _int(row[field], where, field, errors)
        for field in ("declared_unit_scale", "join_scale", "leaf_scale",
                      "oracle_scale", "shift_mm", "p10_mm", "p50_mm", "p90_mm"):
            value = row[field]
            if value:
                _float(value, where, field, errors)
        if any(value is None for value in values.values()):
            continue
        if not (values["within_1mm"] <= values["within_5mm"]
                <= values["paired"] <= values["leaves"]):
            errors.append(
                f"{where}: expected within_1mm <= within_5mm <= paired <= leaves"
            )
        percentiles = [
            float(row[field]) for field in ("p10_mm", "p50_mm", "p90_mm")
            if row[field]
        ]
        if percentiles and percentiles != sorted(percentiles):
            errors.append(f"{where}: p10/p50/p90 are not ordered")
    for assembly, hypotheses in sorted(by_assembly.items()):
        missing = set(HYPOTHESES) - set(hypotheses)
        if missing:
            errors.append(
                f"{ASSEMBLIES}: assembly {assembly!r} misses {sorted(missing)}"
            )
        baseline = hypotheses.get("baseline")
        if baseline is None:
            continue
        old = dyn46.get(assembly)
        if old is None:
            errors.append(
                f"{ASSEMBLIES}: baseline assembly {assembly!r} missing from "
                f"{DYN46_TR1700}"
            )
            continue
        for field, before_field in (
            ("leaves", "after_leaves"),
            ("paired", "after_paired"),
            ("within_1mm", "after_within_1mm"),
            ("within_5mm", "after_within_5mm"),
        ):
            if int(baseline[field]) != int(old[before_field]):
                errors.append(
                    f"{ASSEMBLIES}: baseline {assembly} {field} {baseline[field]} "
                    f"!= committed {DYN46_TR1700} {before_field} {old[before_field]}"
                )
    if HELD_OUT_MARKER in " ".join(row["note"] for row in rows):
        errors.append(f"{ASSEMBLIES}: held-out split path in a note")
    return errors


def check_records(rows, dyn46_shapes):
    errors = []
    offsets = {}
    markers = {}
    non_unit = 0
    for number, row in enumerate(rows, start=2):
        where = f"{RECORDS} row {number}"
        if row["marker"] not in MARKERS:
            errors.append(f"{where}: unknown marker {row['marker']!r}")
        markers[row["marker"]] = markers.get(row["marker"], 0) + 1
        if row["classification"] not in CLASSES:
            errors.append(f"{where}: unknown classification {row['classification']!r}")
        if row["separator_ok"] != "1":
            errors.append(f"{where}: separator is not the invariant 0x80")
        offset = _int(row["offset"], where, "offset", errors)
        _int(row["oid"], where, "oid", errors)
        _int(row["record_index"], where, "record_index", errors)
        if offset is not None:
            key = (row["document"], offset)
            if key in offsets:
                errors.append(f"{where}: duplicate offset {offset} in {row['document']}")
            offsets[key] = True
        for field in ("prev_gap", "next_gap"):
            if row[field]:
                gap = _int(row[field], where, field, errors)
                if gap is not None and gap < 0:
                    errors.append(f"{where}: {field} overlaps the neighbour")
        values = {}
        for field in ("q_norm", "q_norm2", "norm_error", "a_norm", "b_norm",
                      "ab_dot"):
            values[field] = _float(row[field], where, field, errors)
        row_frame = _int(row["row_frame"], where, "row_frame", errors)
        quaternion_unit = _int(row["quaternion_unit"], where, "quaternion_unit",
                               errors)
        if any(value is None for value in values.values()):
            continue
        if abs(values["q_norm2"] - values["q_norm"] ** 2) > 1e-9:
            errors.append(f"{where}: q_norm2 != q_norm^2")
        if abs(values["norm_error"] - abs(values["q_norm"] - 1.0)) > 1e-9:
            errors.append(f"{where}: norm_error != |q_norm - 1|")
        if row_frame is not None:
            if row_frame != 1:
                errors.append(f"{where}: row_frame is not the measured invariant")
            if abs(values["a_norm"] - 1.0) > TOL:
                errors.append(f"{where}: |A| != 1")
            if abs(values["b_norm"] - 1.0) > TOL:
                errors.append(f"{where}: |B| != 1")
            if abs(values["ab_dot"]) > TOL:
                errors.append(f"{where}: A.B != 0")
        if quaternion_unit is not None:
            expected = 1 if row["classification"] == "unit" else 0
            if quaternion_unit != expected:
                errors.append(
                    f"{where}: quaternion_unit {quaternion_unit} != {expected} "
                    f"for classification {row['classification']}"
                )
        if row["classification"] != "unit":
            non_unit += 1
            if not row["hexdump64"]:
                errors.append(f"{where}: non-unit record without a hexdump")
        elif row["hexdump64"]:
            errors.append(f"{where}: unit record carries a hexdump")
        if row["hexdump64"] and not _is_hexdump(row["hexdump64"]):
            errors.append(
                f"{where}: hexdump is not even-length hex of <= {HEXDUMP_BYTES} bytes"
            )
        if HELD_OUT_MARKER in row["document"]:
            errors.append(f"{where}: held-out split path in document")
    for marker in sorted(MARKERS):
        expected = dyn46_shapes.get(f"record-shape:129b-{marker}-marker")
        if expected is not None and markers.get(marker, 0) != expected:
            errors.append(
                f"{RECORDS}: {marker} records {markers.get(marker, 0)} != committed "
                f"dyn-46 marker count {expected}"
            )
    expected_non_unit = (
        (dyn46_shapes.get("record-shape:129b-b51327-nonunit-quaternion") or 0)
        + (dyn46_shapes.get("record-shape:129b-b50327-nonunit-quaternion") or 0)
        + (dyn46_shapes.get("record-shape:129b-b51327-nearunit-quaternion") or 0)
        + (dyn46_shapes.get("record-shape:129b-b50327-nearunit-quaternion") or 0)
    )
    if expected_non_unit and non_unit != expected_non_unit:
        errors.append(
            f"{RECORDS}: non-unit records {non_unit} != committed dyn-46 "
            f"non-unit census {expected_non_unit}"
        )
    return errors


def _dyn46_shapes(rows):
    return {
        row["class"]: int(row["count"])
        for row in rows if row["class"].startswith("record-shape:129b-")
    }


def check_dir(directory=DATA_DIR):
    """Every failure of the TR-1700 units / 129-byte CSV family."""
    errors = []
    paths = {}
    for name in (ASSEMBLIES, RECORDS, DYN46_TR1700, DYN46_PLACEMENTS):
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
    assemblies_header, assemblies = _read(paths[ASSEMBLIES])
    records_header, records = _read(paths[RECORDS])
    _dyn46_header, dyn46 = _read(paths[DYN46_TR1700])
    _shapes_header, shapes = _read(paths[DYN46_PLACEMENTS])
    for name, got, want in (
        (ASSEMBLIES, assemblies_header, ASSEMBLIES_HEADER),
        (RECORDS, records_header, RECORDS_HEADER),
    ):
        if got != want:
            errors.append(f"{name}: header {got} != {want}")
    if errors:
        return errors
    errors.extend(check_assemblies(assemblies, {row["assembly"]: row for row in dyn46}))
    errors.extend(check_records(records, _dyn46_shapes(shapes)))
    return errors


def summary_rows(directory=DATA_DIR):
    """The derived totals of the family, as ``(section, metric, value, detail)``."""
    _header, assemblies = _read(os.path.join(directory, ASSEMBLIES))
    _header, records = _read(os.path.join(directory, RECORDS))
    baseline = [row for row in assemblies if row["hypothesis"] == "baseline"]
    rows = [
        ("tr1700", "assemblies", len(baseline), "TR-1700 STEP exports"),
        ("tr1700", "hypotheses", len(HYPOTHESES), "scored per assembly"),
        ("tr1700", "leaves", sum(int(row["leaves"]) for row in baseline),
         "flattened leaves, all nine assemblies"),
        ("tr1700", "baseline_paired", sum(int(row["paired"]) for row in baseline),
         "Hungarian pairs under the production scale"),
        ("tr1700", "baseline_within_1mm",
         sum(int(row["within_1mm"]) for row in baseline), "distance <= 1 mm"),
        ("tr1700", "baseline_within_5mm",
         sum(int(row["within_5mm"]) for row in baseline), "distance <= 5 mm"),
    ]
    by_hypothesis = {}
    for row in assemblies:
        if row["p50_mm"]:
            by_hypothesis.setdefault(row["hypothesis"], []).append(
                (int(row["within_1mm"]), float(row["p50_mm"])))
    best = max(
        by_hypothesis,
        key=lambda name: (
            sum(one for one, _median in by_hypothesis[name]),
            -sum(median for _one, median in by_hypothesis[name]),
        ),
    )
    rows.append((
        "tr1700", "best_hypothesis", best,
        "most 1 mm pairs, then smallest summed median",
    ))
    classes = {}
    for row in records:
        classes[row["classification"]] = classes.get(row["classification"], 0) + 1
    rows.extend([
        ("records", "total", len(records), "129-byte records"),
        ("records", "unit", classes.get("unit", 0), "|q| = 1"),
        ("records", "non-unit", classes.get("non-unit", 0), "|q| != 1"),
        ("records", "near-unit", classes.get("near-unit", 0), "0 < ||q|-1| < 0.01"),
        ("records", "row_frame", sum(int(row["row_frame"]) for row in records),
         "|A| = |B| = 1, A.B = 0"),
        ("records", "frame_match_nonunit",
         sum(1 for row in records
             if row["classification"] != "unit" and row["frame_match"] != "none"),
         "non-unit records whose frame matches a document rotation"),
    ])
    return rows


def summary(directory=DATA_DIR):
    rows = summary_rows(directory)
    with open(os.path.join(directory, SUMMARY), "w", newline="",
              encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(SUMMARY_HEADER)
        writer.writerows(rows)
    for row in rows:
        print(f"{row[0]}.{row[1]}: {row[2]}")
    return 0


def _selftest_family(directory):
    """A minimal consistent family plus the committed inputs it cross-checks."""
    dyn46 = (
        "assembly,after_leaves,after_paired,after_within_1mm,after_within_5mm\n"
        "BW-test,10,4,1,2\n"
    )
    shapes = "class,count\n"
    for name, count in (
        ("record-shape:129b-b51327-marker", 2),
        ("record-shape:129b-b50327-marker", 1),
        ("record-shape:129b-b51327-nonunit-quaternion", 1),
    ):
        shapes += f"{name},{count}\n"
    (directory / DYN46_TR1700).write_text(dyn46, encoding="utf-8")
    (directory / DYN46_PLACEMENTS).write_text(shapes, encoding="utf-8")
    assembly_rows = []
    for hypothesis in HYPOTHESES:
        assembly_rows.append({
            "assembly": "BW-test", "hypothesis": hypothesis,
            "step_unit_clauses": "SI_UNIT(.MILLI.,.METRE.)",
            "declared_unit_scale": "1", "join_scale": "1",
            "leaf_scale": "1", "oracle_scale": "1", "shift_mm": "0",
            "leaves": 10, "paired": 4, "within_1mm": 1, "within_5mm": 2,
            "p10_mm": "0.1", "p50_mm": "0.5", "p90_mm": "3",
            "note": "",
        })
    record_base = {
        "document": "model/P.CATProduct", "oid": 7, "prev_gap": "", "next_gap": "",
        "header_hex": "b51327790700000080", "separator_ok": 1,
        "tx": "0", "ty": "0", "tz": "0",
        "q0": "0", "q1": "0", "q2": "1", "q3": "0",
        "q_norm": "1", "q_norm2": "1", "norm_error": "0",
        "a_norm": "1", "b_norm": "1", "ab_dot": "0", "row_frame": 1,
        "quaternion_unit": 1,
        "extra0": "1", "extra1": "0", "extra2": "1", "extra3": "1",
        "extra4": "0", "extra5": "0", "extra6": "0", "extra7": "0",
        "classification": "unit", "unit_windows": "3", "hypothesis": "quaternion-unit",
        "frame_match": "none", "hexdump64": "",
    }
    record_rows = [
        {**record_base, "marker": "b51327", "record_index": 0, "offset": 100},
        {**record_base, "marker": "b51327", "record_index": 1, "offset": 229,
         "q0": "0", "q1": "0", "q2": "1", "q3": "1",
         "q_norm": "1.4142135623730951", "q_norm2": "2",
         "norm_error": "0.41421356237309515", "quaternion_unit": 0,
         "classification": "non-unit", "unit_windows": "",
         "hypothesis": "two-row-frame: d6 is B0, not qz",
         "hexdump64": "b51327790700000080" + "00" * 55},
        {**record_base, "marker": "b50327", "record_index": 2, "offset": 400,
         "next_gap": 10},
    ]
    for name, header, rows in (
        (ASSEMBLIES, ASSEMBLIES_HEADER, assembly_rows),
        (RECORDS, RECORDS_HEADER, record_rows),
    ):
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
        path = directory / RECORDS
        rows = list(csv.DictReader(path.open(newline="")))
        rows[0]["a_norm"] = "0.5"
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=RECORDS_HEADER)
            writer.writeheader()
            writer.writerows(rows)
        if not check_dir(directory):
            print("selftest: FAIL broken row-frame norm accepted")
            return 1
    print("selftest: ok (consistent family accepted, broken row-frame rejected)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=DATA_DIR)
    parser.add_argument("--selftest", action="store_true",
                        help="run the checker on a synthetic family")
    parser.add_argument("--summary", action="store_true",
                        help="write and print the derived summary CSV")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    errors = check_dir(args.dir)
    for error in errors:
        print(f"tr1700/129b CSV: FAIL {error}", file=sys.stderr)
    if errors:
        return 1
    print("tr1700/129b CSV: 2 files parse at header width with consistent counts")
    if args.summary:
        return summary(args.dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
