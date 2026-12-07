#!/usr/bin/env python3
"""CI-safe checker for the feature-kind semantics CSVs (dyn-32).

Validates the three committed evidence-data files without touching the
corpus:

- ``feature-kinds-table.csv`` -- one row per type token;
- ``feature-kinds-per-part.csv`` -- one row per part/type token;
- ``feature-kinds-crosschecks.csv`` -- one row per mesh cross-check.

It checks the invariants a claim in the note relies on:

- the confidence vocabulary and the count arithmetic
  (``parts_both <= parts_with_token`` and ``<= parts_with_params``, purity
  reproduces from the counts);
- every per-part token and cross-check token exists in the table, and the
  kind columns agree;
- a per-part ``param_values`` entry is a ``name=value`` pair that parses as
  a float, and every cross-check ``(parameter_name, parameter_value)``
  pair appears in the per-part row of the same part/token;
- the table's cross-check counters equal the cross-check CSV grouped by
  ``(type_token, check)``;
- verdicts and sources stay in their vocabularies.

Run::

    .venv/bin/python scripts/triage/check_feature_kinds_csvs.py
    .venv/bin/python scripts/triage/check_feature_kinds_csvs.py --data-dir <path>
"""

from __future__ import annotations

import argparse
import collections
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

TABLE = "feature-kinds-table.csv"
PER_PART = "feature-kinds-per-part.csv"
CROSSCHECKS = "feature-kinds-crosschecks.csv"

TABLE_COLUMNS = [
    "type_token",
    "feature_kind",
    "kind_class",
    "source",
    "instance_names",
    "parameter_names",
    "parameter_families",
    "parts_with_token",
    "parts_with_params",
    "parts_both",
    "token_param_purity",
    "param_token_purity",
    "max_instances_in_part",
    "leader_refs",
    "name_refs",
    "ref_attribute_names",
    "top_parameter_stems",
    "top_token_stems",
    "param_ref_target_sites",
    "param_id_link_sites",
    "crosscheck_families",
    "crosscheck_pass",
    "crosscheck_violate",
    "crosscheck_unavailable",
    "confidence",
]

PER_PART_COLUMNS = [
    "sha16",
    "path",
    "repo",
    "detected_version",
    "layout",
    "adjacency",
    "type_token",
    "feature_kind",
    "kind_class",
    "source",
    "instance_names",
    "instance_count",
    "first_name_index",
    "first_ref_index",
    "param_names",
    "param_values",
    "param_count",
    "leader_refs",
    "name_refs",
    "ref_attribute_names",
    "pointer_ids",
    "class_ids",
]

CROSSCHECK_COLUMNS = [
    "sha16",
    "path",
    "type_token",
    "feature_kind",
    "parameter_name",
    "parameter_value",
    "check",
    "measured",
    "relation",
    "tolerance",
    "verdict",
    "detail",
]

CONFIDENCES = {"confirmed", "candidate", "negative", "unknown"}
VERDICTS = {"pass", "violate", "unavailable"}
SOURCES = {"both", "instance", "parameter", "none"}
LAYOUTS = {"table", "interleaved", "mixed"}


def read_csv(path):
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        return reader.fieldnames or [], list(reader)


def is_int(value):
    try:
        int(value)
    except (TypeError, ValueError):
        return False
    return True


def is_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return number == number and number not in (float("inf"), float("-inf"))


def check_features(data_dir):
    """Return the list of violations (empty when the CSV family is sound)."""
    errors = []
    paths = {
        TABLE: os.path.join(data_dir, TABLE),
        PER_PART: os.path.join(data_dir, PER_PART),
        CROSSCHECKS: os.path.join(data_dir, CROSSCHECKS),
    }
    for name, path in paths.items():
        if not os.path.isfile(path):
            errors.append(f"{name}: missing")
    if errors:
        return errors
    table_header, table = read_csv(paths[TABLE])
    part_header, part_rows = read_csv(paths[PER_PART])
    cross_header, cross_rows = read_csv(paths[CROSSCHECKS])
    for name, header, expected in (
        (TABLE, table_header, TABLE_COLUMNS),
        (PER_PART, part_header, PER_PART_COLUMNS),
        (CROSSCHECKS, cross_header, CROSSCHECK_COLUMNS),
    ):
        if header != expected:
            errors.append(f"{name}: header differs from the documented columns")
    if not table:
        errors.append(f"{TABLE}: no rows")
        return errors
    kinds = {}
    for row in table:
        token = row["type_token"]
        if not token:
            errors.append(f"{TABLE}: empty type_token")
            continue
        if token in kinds:
            errors.append(f"{TABLE}: duplicate type_token {token}")
        kinds[token] = row["feature_kind"]
        if row["confidence"] not in CONFIDENCES:
            errors.append(f"{TABLE}: {token}: bad confidence {row['confidence']!r}")
        if row["source"] not in SOURCES:
            errors.append(f"{TABLE}: {token}: bad source {row['source']!r}")
        counts = {}
        for column in (
            "parts_with_token",
            "parts_with_params",
            "parts_both",
            "max_instances_in_part",
            "leader_refs",
            "name_refs",
            "crosscheck_pass",
            "crosscheck_violate",
            "crosscheck_unavailable",
            "param_ref_target_sites",
            "param_id_link_sites",
        ):
            if not is_int(row[column]) or int(row[column]) < 0:
                errors.append(f"{TABLE}: {token}: {column}={row[column]!r} is not a count")
            else:
                counts[column] = int(row[column])
        if len(counts) == 11:
            if counts["parts_both"] > counts["parts_with_token"]:
                errors.append(f"{TABLE}: {token}: parts_both > parts_with_token")
            if counts["parts_both"] > counts["parts_with_params"]:
                errors.append(f"{TABLE}: {token}: parts_both > parts_with_params")
            for column, numerator in (
                ("token_param_purity", "parts_both"),
                ("param_token_purity", "parts_both"),
            ):
                if not is_float(row[column]):
                    errors.append(f"{TABLE}: {token}: {column} not a number")
                    continue
                denominator = (
                    counts["parts_with_token"]
                    if column == "token_param_purity"
                    else counts["parts_with_params"]
                )
                expected = (
                    counts[numerator] / denominator if denominator else 0.0
                )
                if abs(float(row[column]) - expected) > 1e-3:
                    errors.append(
                        f"{TABLE}: {token}: {column}={row[column]} "
                        f"does not reproduce ({expected:.4f})"
                    )
    seen_parts = set()
    part_params = collections.defaultdict(set)
    for number, row in enumerate(part_rows, start=2):
        where = f"{PER_PART} row {number}"
        token = row["type_token"]
        if token not in kinds:
            errors.append(f"{where}: type_token {token!r} not in the table")
            continue
        if row["feature_kind"] != kinds[token]:
            errors.append(f"{where}: feature_kind disagrees with the table")
        sha = row["sha16"]
        if len(sha) != 16 or any(c not in "0123456789abcdef" for c in sha):
            errors.append(f"{where}: sha16 {sha!r} is not 16 hex digits")
        if row["layout"] not in LAYOUTS:
            errors.append(f"{where}: bad layout {row['layout']!r}")
        if not is_float(row["adjacency"]) or not 0.0 <= float(row["adjacency"]) <= 1.0:
            errors.append(f"{where}: adjacency {row['adjacency']!r} outside [0,1]")
        if row["source"] not in SOURCES - {"none"}:
            errors.append(f"{where}: bad source {row['source']!r}")
        if row["source"] in ("instance", "both") and not row["instance_names"]:
            errors.append(f"{where}: source {row['source']} without instance_names")
        if row["source"] in ("parameter", "both") and not row["param_names"]:
            errors.append(f"{where}: source {row['source']} without param_names")
        for column in ("instance_count", "param_count", "leader_refs", "name_refs"):
            if not is_int(row[column]) or int(row[column]) < 0:
                errors.append(f"{where}: {column}={row[column]!r} is not a count")
        if row["param_values"]:
            for pair in row["param_values"].split(";"):
                name, _, value = pair.partition("=")
                if not name or not is_float(value):
                    errors.append(f"{where}: bad param_values entry {pair!r}")
                    continue
                part_params[(sha, token)].add((name, f"{float(value):.12g}"))
    cross_counts = collections.Counter()
    for number, row in enumerate(cross_rows, start=2):
        where = f"{CROSSCHECKS} row {number}"
        token = row["type_token"]
        if token not in kinds:
            errors.append(f"{where}: type_token {token!r} not in the table")
            continue
        if row["feature_kind"] != kinds[token]:
            errors.append(f"{where}: feature_kind disagrees with the table")
        if row["verdict"] not in VERDICTS:
            errors.append(f"{where}: bad verdict {row['verdict']!r}")
        if not row["check"]:
            errors.append(f"{where}: empty check")
        if not is_float(row["parameter_value"]):
            errors.append(f"{where}: parameter_value {row['parameter_value']!r} is not a number")
        if row["tolerance"] and not is_float(row["tolerance"]):
            errors.append(f"{where}: tolerance {row['tolerance']!r} is not a number")
        if not row["relation"]:
            errors.append(f"{where}: empty relation")
        cross_counts[(token, row["check"], row["verdict"])] += 1
        key = (row["sha16"], token)
        pair = (row["parameter_name"], f"{float(row['parameter_value']):.12g}")
        if key in part_params and pair not in part_params[key]:
            errors.append(f"{where}: {pair} not in the per-part param_values")
    for row in table:
        token = row["type_token"]
        checks = {check for (tok, check, _verdict) in cross_counts if tok == token}
        families = {name for name in row["crosscheck_families"].split(";") if name}
        if families != checks:
            errors.append(
                f"{TABLE}: {token}: crosscheck_families {sorted(families)} "
                f"!= cross-check rows {sorted(checks)}"
            )
        for verdict, column in (
            ("pass", "crosscheck_pass"),
            ("violate", "crosscheck_violate"),
            ("unavailable", "crosscheck_unavailable"),
        ):
            expected = sum(
                count
                for (tok, _check, got), count in cross_counts.items()
                if tok == token and got == verdict
            )
            if int(row[column]) != expected:
                errors.append(
                    f"{TABLE}: {token}: {column}={row[column]} "
                    f"!= {expected} from the cross-check CSV"
                )
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-dir", default=DATA_DIR)
    args = ap.parse_args(argv)
    errors = check_features(args.data_dir)
    if errors:
        for error in errors:
            print(f"feature-kinds CSV: FAIL {error}", file=sys.stderr)
        return 1
    print("feature-kinds CSV: table, per-part inventory and cross-checks consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
