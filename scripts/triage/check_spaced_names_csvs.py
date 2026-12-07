#!/usr/bin/env python3
"""CI-safe checker for the dyn-42 spaced-names evidence CSVs.

Validates the three ``spaced-names-*.csv`` files committed under
``docs/evidence/data/`` (see ``scripts/triage/diag_spaced_names.py``):

- ``classes.csv`` -- long format ``row_kind,class,metric,value,text``: the
  declared class and metric vocabularies, unique (row_kind, class, metric),
  the candidate partition (``items`` = the six verdict buckets), the
  admission contexts (``admitted`` = next + prev + fe), an example exactly
  when a class admits something, and the uniform-window control rows;
- ``before-after.csv`` -- one row per dev-split manifest file, in manifest
  order: non-negative integer counters, ``features + parameters + unknown
  == framed`` on both sides, the widened law only adds (``framed_after >=
  framed_before``, ``widened_admitted == framed_after - framed_before``),
  and the constraint counters never grow faster than the admitted names;
- ``regression.csv`` -- the seeded 80-part sample: every baseline item
  survives unchanged (``removed == changed == 0``, ``identical ==
  old_items``), ``added == new_items - old_items`` and the status is the
  declared pass value; the old/new item counts must equal the
  before-after row of the same part.

Cross-file: the admitted names of the class table are exactly the widened
items of the before-after table.  The checker is corpus-free (the manifest
is the only input) and exits non-zero with one line per violation.
``tests/test_spaced_names_csvs.py`` exercises every rule on synthetic rows.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

CLASSES_CSV = "spaced-names-classes.csv"
BEFORE_AFTER_CSV = "spaced-names-before-after.csv"
REGRESSION_CSV = "spaced-names-regression.csv"

CLASSES_FIELDS = ["row_kind", "class", "metric", "value", "text"]
BEFORE_AFTER_FIELDS = [
    "sha16",
    "path",
    "kind",
    "size",
    "framed_before",
    "framed_after",
    "features_before",
    "features_after",
    "parameters_before",
    "parameters_after",
    "constraints_before",
    "constraints_after",
    "unknown_before",
    "unknown_after",
    "widened_admitted",
]
REGRESSION_FIELDS = [
    "sha16",
    "path",
    "old_items",
    "new_items",
    "added",
    "removed",
    "changed",
    "identical",
    "status",
]

ROW_KINDS = {"class", "control", "sample"}
CLASSES = {
    "space",
    "paren",
    "non-ascii",
    "space+paren",
    "space+non-ascii",
    "paren+non-ascii",
    "space+paren+non-ascii",
}
CLASS_METRICS = {
    "items",
    "admitted",
    "chain_next",
    "chain_prev",
    "chain_fe",
    "no_context",
    "overlap",
    "continuation",
    "not_name",
    "short_core",
    "example",
}
VERDICT_METRICS = (
    "no_context",
    "overlap",
    "continuation",
    "not_name",
    "short_core",
)
CONTEXT_METRICS = ("chain_next", "chain_prev", "chain_fe")
CONTROL_CLASS = "lcg-window"
CONTROL_METRICS = {"windows", "bytes", "old_frames", "widened_frames"}
SAMPLE_CLASS = "60-parts"
SAMPLE_SIZE = 60
SAMPLE_METRICS = {
    "parts",
    "admitted",
    "chain_next",
    "chain_prev",
    "chain_fe",
    "distinct",
    "periodic_flagged",
}
#: A sample row can also carry one reviewed name with its occurrence count.
SAMPLE_NAME_METRIC = "name"
KINDS = {"part", "product"}
PASS_STATUS = "identical-additions"


def is_int(value, minimum=0):
    try:
        return int(value) >= minimum
    except (TypeError, ValueError):
        return False


def manifest_rows(manifest=MANIFEST):
    """The dev-split manifest rows in order (the held-out split is never used)."""
    with open(manifest, newline="") as handle:
        return [row for row in csv.DictReader(handle) if row["split"] == "dev"]


def check_header(errors, name, fields, expected):
    if fields != expected:
        errors.append(f"{name}: header mismatch (got {fields})")


def check_classes(rows):
    errors = []
    seen = set()
    table = {
        (row.get("row_kind"), row.get("class"), row.get("metric")): row for row in rows
    }
    for number, row in enumerate(rows, 2):
        where = f"{CLASSES_CSV}:{number}"
        kind = row.get("row_kind", "")
        name = row.get("class", "")
        metric = row.get("metric", "")
        if kind not in ROW_KINDS:
            errors.append(f"{where}: row_kind {kind!r} not declared")
            continue
        if kind == "class":
            if name not in CLASSES:
                errors.append(f"{where}: class {name!r} not declared")
            if metric not in CLASS_METRICS:
                errors.append(f"{where}: metric {metric!r} not declared")
        elif kind == "control":
            if name != CONTROL_CLASS:
                errors.append(f"{where}: control class {name!r} not declared")
            if metric not in CONTROL_METRICS:
                errors.append(f"{where}: control metric {metric!r} not declared")
        else:
            if name != SAMPLE_CLASS:
                errors.append(f"{where}: sample class {name!r} not declared")
            if metric not in SAMPLE_METRICS and metric != SAMPLE_NAME_METRIC:
                errors.append(f"{where}: sample metric {metric!r} not declared")
        key = (
            kind,
            name,
            metric,
            row.get("text", "") if metric == SAMPLE_NAME_METRIC else "",
        )
        if key in seen:
            errors.append(f"{where}: duplicate ({kind}, {name}, {metric}, {key[3]!r})")
        seen.add(key)
        if not is_int(row.get("value")):
            errors.append(f"{where}: value is not a non-negative integer")
        text = row.get("text", "")
        if metric in ("example", SAMPLE_NAME_METRIC):
            if not text:
                errors.append(f"{where}: an example row needs its text")
        elif text:
            errors.append(f"{where}: text only belongs to an example row")
    for name in sorted(CLASSES):
        row = {
            metric: table.get(("class", name, metric), {}).get("value")
            for metric in CLASS_METRICS
        }
        metrics = [metric for metric in CLASS_METRICS if metric != "example"]
        missing = [metric for metric in metrics if not is_int(row[metric])]
        if missing:
            errors.append(f"{CLASSES_CSV}: class {name} misses metrics {missing}")
            continue
        values = {metric: int(row[metric]) for metric in metrics}
        partition = sum(values[metric] for metric in VERDICT_METRICS)
        if values["items"] != values["admitted"] + partition:
            errors.append(
                f"{CLASSES_CSV}: class {name} items {values['items']} != admitted "
                f"+ verdicts {values['admitted'] + partition}"
            )
        contexts = sum(values[metric] for metric in CONTEXT_METRICS)
        if values["admitted"] != contexts:
            errors.append(
                f"{CLASSES_CSV}: class {name} admitted {values['admitted']} != "
                f"contexts {contexts}"
            )
        has_example = ("class", name, "example", "") in seen
        if values["admitted"] > 0 and not has_example:
            errors.append(
                f"{CLASSES_CSV}: class {name} admits names without an example"
            )
        if values["admitted"] == 0 and has_example:
            errors.append(
                f"{CLASSES_CSV}: class {name} has an example but admits nothing"
            )
    sample = {
        metric: table.get(("sample", SAMPLE_CLASS, metric), {}).get("value")
        for metric in SAMPLE_METRICS
    }
    missing = [metric for metric, value in sample.items() if not is_int(value)]
    if missing:
        errors.append(f"{CLASSES_CSV}: sample misses metrics {sorted(missing)}")
    else:
        parts = int(sample["parts"])
        if parts != SAMPLE_SIZE:
            errors.append(f"{CLASSES_CSV}: sample has {parts} parts, not {SAMPLE_SIZE}")
        contexts = (
            int(sample["chain_next"])
            + int(sample["chain_prev"])
            + int(sample["chain_fe"])
        )
        if int(sample["admitted"]) != contexts:
            errors.append(f"{CLASSES_CSV}: sample admitted != its contexts")
        if int(sample["distinct"]) > int(sample["admitted"]):
            errors.append(f"{CLASSES_CSV}: sample distinct exceeds admitted")
        if int(sample["periodic_flagged"]) > int(sample["admitted"]):
            errors.append(f"{CLASSES_CSV}: sample periodic flags exceed admitted")
        names = [
            row
            for row in rows
            if row.get("row_kind") == "sample"
            and row.get("class") == SAMPLE_CLASS
            and row.get("metric") == SAMPLE_NAME_METRIC
        ]
        for row in names:
            if not is_int(row.get("value"), minimum=1) or not row.get("text"):
                errors.append(f"{CLASSES_CSV}: malformed sample name {row!r}")
        total = sum(int(row["value"]) for row in names if is_int(row.get("value")))
        if total != int(sample["admitted"]):
            errors.append(
                f"{CLASSES_CSV}: sample names sum {total} != admitted "
                f"{sample['admitted']}"
            )
        if len(names) != int(sample["distinct"]):
            errors.append(
                f"{CLASSES_CSV}: sample names {len(names)} != distinct "
                f"{sample['distinct']}"
            )
    control = {
        metric: table.get(("control", CONTROL_CLASS, metric), {}).get("value")
        for metric in CONTROL_METRICS
    }
    missing = [metric for metric, value in control.items() if not is_int(value)]
    if missing:
        errors.append(f"{CLASSES_CSV}: control misses metrics {sorted(missing)}")
    else:
        windows = int(control["windows"])
        if windows == 0:
            errors.append(f"{CLASSES_CSV}: control has no window")
        elif int(control["bytes"]) % windows:
            errors.append(f"{CLASSES_CSV}: control bytes are not whole windows")
    return errors


def check_before_after(rows, manifest):
    errors = []
    expected = [row["sha256"][:16] for row in manifest]
    got = [row.get("sha16", "") for row in rows]
    if got != expected:
        errors.append(
            f"{BEFORE_AFTER_CSV}: rows are not the dev manifest exactly once, in order"
        )
    by_sha = {row["sha256"][:16]: row for row in manifest}
    for number, row in enumerate(rows, 2):
        where = f"{BEFORE_AFTER_CSV}:{number}"
        sha = row.get("sha16", "")
        if sha not in by_sha:
            errors.append(f"{where}: sha16 {sha!r} is not a dev manifest row")
            continue
        if row.get("path") != by_sha[sha]["path"]:
            errors.append(f"{where}: path differs from the manifest")
        if row.get("kind") not in KINDS:
            errors.append(f"{where}: kind {row.get('kind')!r} not declared")
        elif row.get("kind") != by_sha[sha]["kind"]:
            errors.append(f"{where}: kind differs from the manifest")
        numeric = [
            field
            for field in BEFORE_AFTER_FIELDS
            if field not in ("sha16", "path", "kind")
        ]
        for field in numeric:
            if not is_int(row.get(field)):
                errors.append(f"{where}: {field} is not a non-negative integer")
        if not all(is_int(row.get(field)) for field in numeric):
            continue
        values = {field: int(row[field]) for field in numeric}
        for before, after in (
            ("framed_before", "framed_after"),
            ("features_before", "features_after"),
            ("parameters_before", "parameters_after"),
            ("constraints_before", "constraints_after"),
            ("unknown_before", "unknown_after"),
        ):
            if values[after] < values[before]:
                errors.append(f"{where}: {after} shrinks below {before}")
        for side in ("before", "after"):
            total = (
                values[f"features_{side}"]
                + values[f"parameters_{side}"]
                + values[f"unknown_{side}"]
            )
            if total != values[f"framed_{side}"]:
                errors.append(f"{where}: {side} kinds do not sum to framed")
        if (
            values["widened_admitted"]
            != values["framed_after"] - values["framed_before"]
        ):
            errors.append(f"{where}: widened_admitted != framed_after - framed_before")
        if (
            values["constraints_after"] - values["constraints_before"]
            > values["widened_admitted"]
        ):
            errors.append(f"{where}: constraint gain exceeds the admitted names")
    return errors


def check_regression(rows, before_after):
    errors = []
    by_sha = {row.get("sha16"): row for row in before_after}
    seen = set()
    for number, row in enumerate(rows, 2):
        where = f"{REGRESSION_CSV}:{number}"
        sha = row.get("sha16", "")
        if sha in seen:
            errors.append(f"{where}: duplicate sha16 {sha!r}")
        seen.add(sha)
        if sha not in by_sha:
            errors.append(f"{where}: sha16 {sha!r} has no before-after row")
            continue
        source = by_sha[sha]
        if source.get("kind") != "part":
            errors.append(f"{where}: sampled row is not a dev part")
        for field in (
            "old_items",
            "new_items",
            "added",
            "removed",
            "changed",
            "identical",
        ):
            if not is_int(row.get(field)):
                errors.append(f"{where}: {field} is not a non-negative integer")
        if not all(
            is_int(row.get(field))
            for field in (
                "old_items",
                "new_items",
                "added",
                "removed",
                "changed",
                "identical",
            )
        ):
            continue
        if int(row["removed"]) != 0 or int(row["changed"]) != 0:
            errors.append(f"{where}: a baseline item was removed or changed")
        if int(row["identical"]) != int(row["old_items"]):
            errors.append(f"{where}: identical != old_items")
        if int(row["added"]) != int(row["new_items"]) - int(row["old_items"]):
            errors.append(f"{where}: added != new_items - old_items")
        if row.get("status") != PASS_STATUS:
            errors.append(f"{where}: status {row.get('status')!r} is not {PASS_STATUS}")
        if int(row["old_items"]) != int(source["framed_before"]):
            errors.append(f"{where}: old_items differs from the before-after row")
        if int(row["new_items"]) != int(source["framed_after"]):
            errors.append(f"{where}: new_items differs from the before-after row")
    return errors


def check_cross_file(classes_rows, before_after):
    errors = []
    admitted = sum(
        int(row["value"])
        for row in classes_rows
        if row.get("row_kind") == "class"
        and row.get("metric") == "admitted"
        and is_int(row.get("value"))
    )
    widened = sum(
        int(row["widened_admitted"])
        for row in before_after
        if is_int(row.get("widened_admitted"))
    )
    if admitted != widened:
        errors.append(
            f"{CLASSES_CSV}: admitted {admitted} != widened items {widened} "
            f"of {BEFORE_AFTER_CSV}"
        )
    return errors


def read_csv(path):
    with open(path, newline="") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames or [], list(reader)


def check_dir(data_dir=DATA_DIR, manifest=MANIFEST):
    errors = []
    dev = manifest_rows(manifest)

    fields, classes = read_csv(os.path.join(data_dir, CLASSES_CSV))
    check_header(errors, CLASSES_CSV, fields, CLASSES_FIELDS)
    errors.extend(check_classes(classes))

    fields, before_after = read_csv(os.path.join(data_dir, BEFORE_AFTER_CSV))
    check_header(errors, BEFORE_AFTER_CSV, fields, BEFORE_AFTER_FIELDS)
    errors.extend(check_before_after(before_after, dev))

    fields, regression = read_csv(os.path.join(data_dir, REGRESSION_CSV))
    check_header(errors, REGRESSION_CSV, fields, REGRESSION_FIELDS)
    errors.extend(check_regression(regression, before_after))

    errors.extend(check_cross_file(classes, before_after))
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", default=DATA_DIR)
    args = parser.parse_args(argv)
    errors = check_dir(args.data_dir)
    if errors:
        for error in errors:
            print(f"FAIL {error}", file=sys.stderr)
        return 1
    print("spaced-names CSVs: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
