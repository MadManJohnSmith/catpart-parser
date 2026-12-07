#!/usr/bin/env python3
"""Width/format and arithmetic checker for the dyn-43 parameter-gap CSVs.

``parameter-gap-per-part.csv``, ``parameter-gap-classes.csv`` and
``parameter-gap-version-matrix.csv`` are written by
``scripts/triage/diag_parameter_gap.py``; this is the gate that keeps them
honest without touching the corpus:

- the per-part file has the committed header, one unique row per part, the
  dev split only, a known class, non-negative integers, a parseable
  ``site_outcomes`` string whose counts equal
  ``fe_name_sites - param_value_sites`` (every fe-marked name is either a
  decoded value or a measured outcome), and the class invariants
  (``has-parameters`` iff a value decoded; ``names-no-inline-record`` means
  vocabulary names but no fe marker; ...);
- the classes file reproduces from the per-part rows: every ``gap-class``
  count, every site outcome and variant split, the container and
  feature-type two-group counts, the mesh-export tally, the value-kind
  split, the solid-design tally and the entropy medians are recomputed and
  compared row by row, with no missing or extra ``(dimension, key)``;
- the version matrix reproduces from the per-part rows: one row per
  detected version, every count and both rates recomputed.

Exit 0 when all three files pass, 1 with one line per problem otherwise.

Run::

    .venv/bin/python scripts/triage/check_parameter_gap_csvs.py
    .venv/bin/python scripts/triage/check_parameter_gap_csvs.py --data-dir <path>
"""

from __future__ import annotations

import argparse
import collections
import csv
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

PER_PART_NAME = "parameter-gap-per-part.csv"
CLASSES_NAME = "parameter-gap-classes.csv"
VERSION_MATRIX_NAME = "parameter-gap-version-matrix.csv"

PER_PART_HEADER = (
    "split",
    "sha16",
    "path",
    "repo",
    "size",
    "detected_version",
    "version_window",
    "manifest_version",
    "framed_names",
    "feature_names",
    "attribute_names",
    "class_names",
    "other_names",
    "fe_name_sites",
    "param_value_sites",
    "non_camera_value_sites",
    "vocab_name_hits",
    "vocab_fe_hits",
    "name_runs",
    "max_name_run",
    "vocab_run_hits",
    "gap_class",
    "site_outcomes",
    "example_site",
    "blob_sites",
    "beyond_window_sites",
    "e6_implausible_sites",
    "other_tag_sites",
    "after_next_name_sites",
    "solid_design_features",
    "feature_types",
    "containers",
    "container_count",
    "mesh_export_status",
    "file_entropy",
    "fe_seg_entropy_median",
    "value_prefix_entropy_median",
    "runtime_s",
)

CLASSES_HEADER = (
    "dimension",
    "key",
    "n_parts",
    "n_sites",
    "n_compare_parts",
    "sha16",
    "path",
    "detail",
)

VERSION_MATRIX_HEADER = (
    "detected_version",
    "parts",
    "parts_with_framed_names",
    "parts_with_features",
    "parts_with_parameters",
    "parts_with_non_camera_values",
    "parts_with_features_no_parameters",
    "parameter_part_rate",
    "feature_part_rate",
    "gap_names_no_inline",
    "gap_fe_no_value",
    "gap_no_parameter_names",
)

GAP_CLASSES = frozenset(
    {
        "has-parameters",
        "no-feature-records",
        "fe-no-value-walk-exact-beyond-window",
        "fe-no-value-walk-exact-encoding-variant",
        "fe-no-value-walk-exact-other-tag",
        "fe-no-value-blob",
        "fe-no-value-no-record",
        "fe-no-value-mixed",
        "names-no-inline-record",
        "no-parameter-names",
        "timeout",
    }
)
SITE_VARIANTS = frozenset(
    {"beyond-window", "encoding-variant", "other-tag", "blob", "no-record"}
)
ENCODING_KINDS = frozenset(
    {"f32", "int32", "int64", "zero", "nonfinite", "large", "tiny", "garbage", "short"}
)

_INT_COLUMNS = (
    "size",
    "framed_names",
    "feature_names",
    "attribute_names",
    "class_names",
    "other_names",
    "fe_name_sites",
    "param_value_sites",
    "non_camera_value_sites",
    "vocab_name_hits",
    "vocab_fe_hits",
    "name_runs",
    "max_name_run",
    "vocab_run_hits",
    "blob_sites",
    "beyond_window_sites",
    "e6_implausible_sites",
    "other_tag_sites",
    "after_next_name_sites",
    "solid_design_features",
    "container_count",
)

_SHA16_RE = re.compile(r"^[0-9a-f]{16}$")


# --------------------------------------------------------------------------
# reading


def read_csv(path, expected_header):
    """Read one CSV; returns ``(rows, problems)`` with a header check."""
    problems = []
    if not os.path.exists(path):
        return [], [f"{os.path.basename(path)}: missing"]
    with open(path, newline="") as fh:
        reader = csv.reader(fh)
        try:
            header = tuple(next(reader))
        except StopIteration:
            return [], [f"{os.path.basename(path)}: empty file"]
        if header != expected_header:
            missing = [name for name in expected_header if name not in header]
            extra = [name for name in header if name not in expected_header]
            problems.append(
                f"{os.path.basename(path)}: header mismatch "
                f"(missing={missing}, extra={extra}, order={'ok' if not missing and not extra else 'wrong'})"
            )
        rows = []
        for line, values in enumerate(reader, start=2):
            if len(values) != len(header):
                problems.append(
                    f"{os.path.basename(path)}:{line}: width {len(values)} != {len(header)}"
                )
                continue
            rows.append(dict(zip(header, values)))
    return rows, problems


def _int(row, key, problems, where):
    value = row.get(key, "")
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        problems.append(f"{where}: {key}={value!r} is not an integer")
        return 0
    if parsed < 0:
        problems.append(f"{where}: {key}={parsed} is negative")
    return parsed


def _float(row, key, problems, where):
    value = row.get(key, "")
    if value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        problems.append(f"{where}: {key}={value!r} is not a number")
        return None


def _pairs(text):
    """Parse a ``k:v;k:v`` string into a Counter (empty items skipped)."""
    out = collections.Counter()
    for item in filter(None, str(text).split(";")):
        key, _, value = item.rpartition(":")
        if not key or not value:
            raise ValueError(f"bad pair {item!r}")
        out[key] += int(value)
    return out


def _median(values):
    if not values:
        return ""
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _fmt(value):
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def _site_variant(kind):
    if kind == "beyond-window":
        return "beyond-window"
    if kind in ENCODING_KINDS:
        return "encoding-variant"
    if kind.startswith("other-tag"):
        return "other-tag"
    if kind == "blob":
        return "blob"
    return "no-record"


# --------------------------------------------------------------------------
# per-part


def check_per_part(rows, problems):
    """Validate the per-part rows in place; returns typed views of them."""
    seen = set()
    for line, row in enumerate(rows, start=2):
        where = f"{PER_PART_NAME}:{line} ({row.get('sha16', '?')})"
        if row["split"] != "dev":
            problems.append(f"{where}: split={row['split']!r} is not dev")
        sha = row["sha16"]
        if not _SHA16_RE.match(sha):
            problems.append(f"{where}: sha16={sha!r} is not 16 lowercase hex")
        if sha in seen:
            problems.append(f"{where}: duplicate sha16 {sha}")
        seen.add(sha)
        if not row["path"]:
            problems.append(f"{where}: empty path")
        if row["gap_class"] not in GAP_CLASSES:
            problems.append(f"{where}: unknown gap_class {row['gap_class']!r}")
        counts = {key: _int(row, key, problems, where) for key in _INT_COLUMNS}
        try:
            outcomes = _pairs(row["site_outcomes"])
        except ValueError as exc:
            problems.append(f"{where}: site_outcomes {exc}")
            outcomes = collections.Counter()
        if sum(outcomes.values()) != counts["fe_name_sites"] - counts["param_value_sites"]:
            problems.append(
                f"{where}: site_outcomes sum {sum(outcomes.values())} != "
                f"fe_name_sites - param_value_sites "
                f"({counts['fe_name_sites']} - {counts['param_value_sites']})"
            )
        if counts["non_camera_value_sites"] > counts["param_value_sites"]:
            problems.append(f"{where}: non_camera_value_sites > param_value_sites")
        if counts["vocab_fe_hits"] > counts["vocab_name_hits"]:
            problems.append(f"{where}: vocab_fe_hits > vocab_name_hits")
        if counts["vocab_run_hits"] > counts["vocab_name_hits"]:
            problems.append(f"{where}: vocab_run_hits > vocab_name_hits")
        if counts["max_name_run"] > counts["framed_names"]:
            problems.append(f"{where}: max_name_run > framed_names")
        gap_class = row["gap_class"]
        if gap_class == "has-parameters":
            if counts["param_value_sites"] == 0:
                problems.append(f"{where}: has-parameters with no value site")
        elif gap_class != "timeout":
            if counts["param_value_sites"] != 0:
                problems.append(f"{where}: {gap_class} with a value site")
        if gap_class.startswith("fe-no-value"):
            if counts["feature_names"] == 0 or counts["fe_name_sites"] == 0:
                problems.append(f"{where}: {gap_class} without features or fe sites")
        if gap_class == "names-no-inline-record":
            if counts["fe_name_sites"] != 0 or counts["vocab_name_hits"] == 0:
                problems.append(
                    f"{where}: names-no-inline-record needs fe=0 and a vocabulary hit"
                )
        if gap_class == "no-parameter-names":
            if counts["fe_name_sites"] or counts["vocab_name_hits"]:
                problems.append(f"{where}: no-parameter-names with fe or vocabulary hits")
        if gap_class == "timeout":
            if any(counts[key] for key in _INT_COLUMNS):
                problems.append(f"{where}: timeout row carries counts")
        if row["detected_version"] == "" and gap_class != "timeout":
            problems.append(f"{where}: empty detected_version on a scanned row")
        if row["version_window"] not in ("8k", "64k", "unknown", "") :
            problems.append(f"{where}: unknown version_window {row['version_window']!r}")
        for key in ("file_entropy", "fe_seg_entropy_median", "value_prefix_entropy_median"):
            value = _float(row, key, problems, where)
            if value is not None and not 0.0 <= value <= 8.0:
                problems.append(f"{where}: {key}={value} outside [0, 8]")
    return rows


def _gap_rows(rows):
    return [
        row
        for row in rows
        if int(row["feature_names"]) > 0 and int(row["param_value_sites"]) == 0
    ]


def _param_rows(rows):
    return [row for row in rows if int(row["param_value_sites"]) > 0]


# --------------------------------------------------------------------------
# classes


def _expected_classes(rows):
    """The classes rows the per-part rows imply, keyed by (dimension, key)."""
    expected = {}
    gap = _gap_rows(rows)
    param = _param_rows(rows)

    counts = collections.Counter(row["gap_class"] for row in rows)
    for gap_class, count in counts.items():
        expected[("gap-class", gap_class)] = {"n_parts": count, "n_sites": "", "n_compare_parts": ""}

    site_parts = collections.Counter()
    site_totals = collections.Counter()
    for row in rows:
        for kind, count in _pairs(row["site_outcomes"]).items():
            site_parts[kind] += 1
            site_totals[kind] += count
    for kind in site_totals:
        expected[("site-outcome", kind)] = {
            "n_parts": site_parts[kind],
            "n_sites": site_totals[kind],
            "n_compare_parts": "",
        }

    for group_name, group in (("gap", gap), ("param", param)):
        parts = collections.Counter()
        totals = collections.Counter()
        for row in group:
            variants = collections.Counter()
            for kind, count in _pairs(row["site_outcomes"]).items():
                variants[_site_variant(kind)] += count
            for variant, count in variants.items():
                parts[variant] += 1
                totals[variant] += count
        for variant in totals:
            expected[(f"site-variant-{group_name}", variant)] = {
                "n_parts": parts[variant],
                "n_sites": totals[variant],
                "n_compare_parts": "",
            }

    def two_group(dimension, column, left, right):
        def tally(group):
            counter = collections.Counter()
            for row in group:
                for name in filter(None, str(row[column]).split(";")):
                    counter[name] += 1
            return counter

        left_counts = tally(left)
        right_counts = tally(right)
        for name in set(left_counts) | set(right_counts):
            expected[(dimension, name)] = {
                "n_parts": left_counts[name],
                "n_sites": "",
                "n_compare_parts": right_counts[name],
            }

    two_group("container", "containers", gap, param)
    two_group("feature-type", "feature_types", gap, param)
    two_group("mesh-export", "mesh_export_status", gap, param)

    for group_name, group in (("gap", gap), ("param", param)):
        expected[("name-runs", group_name)] = {
            "n_parts": sum(1 for row in group if int(row["vocab_run_hits"]) > 0),
            "n_sites": sum(int(row["vocab_run_hits"]) for row in group),
            "n_compare_parts": len(group),
        }

    expected[("value-kind", "camera-only")] = {
        "n_parts": sum(1 for row in param if int(row["non_camera_value_sites"]) == 0),
        "n_sites": "",
        "n_compare_parts": len(param),
    }
    expected[("value-kind", "has-non-camera")] = {
        "n_parts": sum(1 for row in param if int(row["non_camera_value_sites"]) > 0),
        "n_sites": "",
        "n_compare_parts": len(param),
    }

    for group_name, group in (("gap", gap), ("param", param)):
        values = [float(row["file_entropy"]) for row in group if row["file_entropy"] != ""]
        expected[("file-entropy", group_name)] = {
            "n_parts": len(values),
            "n_sites": "",
            "n_compare_parts": "",
            "detail": f"median={_fmt(_median(values))};n={len(values)}",
        }

    for key, column in (
        ("fe-seg-no-value", "fe_seg_entropy_median"),
        ("value-prefix", "value_prefix_entropy_median"),
    ):
        values = [float(row[column]) for row in rows if row[column] != ""]
        expected[("entropy", key)] = {
            "n_parts": len(values),
            "n_sites": "",
            "n_compare_parts": "",
            "detail": f"median_of_part_medians={_fmt(_median(values))};n={len(values)}",
        }

    for group_name, group in (("gap", gap), ("parameters", param)):
        solid = sum(1 for row in group if int(row["solid_design_features"]) > 0)
        expected[("solid-design", group_name)] = {
            "n_parts": solid,
            "n_sites": "",
            "n_compare_parts": len(group),
        }
    return expected


def check_classes(rows, class_rows, problems):
    """Recompute every classes row from the per-part rows and compare."""
    expected = _expected_classes(rows)
    actual = {}
    for line, row in enumerate(class_rows, start=2):
        where = f"{CLASSES_NAME}:{line} ({row['dimension']}/{row['key']})"
        key = (row["dimension"], row["key"])
        if key in actual:
            problems.append(f"{where}: duplicate row")
        actual[key] = row
        if not row["dimension"] or not row["key"]:
            problems.append(f"{where}: empty dimension or key")
        if row["n_sites"] != "":
            try:
                int(row["n_sites"])
            except ValueError:
                problems.append(f"{where}: n_sites={row['n_sites']!r} is not an integer")
        if row["n_compare_parts"] != "":
            try:
                int(row["n_compare_parts"])
            except ValueError:
                problems.append(f"{where}: n_compare_parts={row['n_compare_parts']!r} is not an integer")
    for key in sorted(set(expected) - set(actual)):
        problems.append(f"{CLASSES_NAME}: missing row {key[0]}/{key[1]}")
    for key in sorted(set(actual) - set(expected)):
        problems.append(f"{CLASSES_NAME}: unexpected row {key[0]}/{key[1]}")
    for key in sorted(set(expected) & set(actual)):
        want = expected[key]
        got = actual[key]
        for field in ("n_parts", "n_sites", "n_compare_parts"):
            if field not in want:
                continue
            if str(got[field]) != str(want[field]):
                problems.append(
                    f"{CLASSES_NAME}: {key[0]}/{key[1]} {field}={got[field]!r} != recomputed {want[field]!r}"
                )
        if "detail" in want and got["detail"] != want["detail"]:
            problems.append(
                f"{CLASSES_NAME}: {key[0]}/{key[1]} detail={got['detail']!r} != recomputed {want['detail']!r}"
            )
    return actual


# --------------------------------------------------------------------------
# version matrix


def _version_rows(rows):
    groups = collections.defaultdict(list)
    for row in rows:
        groups[row["detected_version"] or "unknown"].append(row)
    expected = {}
    for version, members in groups.items():
        parts = len(members)
        with_features = sum(1 for row in members if int(row["feature_names"]) > 0)
        with_params = sum(1 for row in members if int(row["param_value_sites"]) > 0)
        expected[version] = {
            "parts": parts,
            "parts_with_framed_names": sum(1 for row in members if int(row["framed_names"]) > 0),
            "parts_with_features": with_features,
            "parts_with_parameters": with_params,
            "parts_with_non_camera_values": sum(
                1 for row in members if int(row["non_camera_value_sites"]) > 0
            ),
            "parts_with_features_no_parameters": sum(
                1
                for row in members
                if int(row["feature_names"]) > 0 and int(row["param_value_sites"]) == 0
            ),
            "parameter_part_rate": f"{with_params / parts:.6f}",
            "feature_part_rate": f"{with_features / parts:.6f}",
            "gap_names_no_inline": sum(
                1 for row in members if row["gap_class"] == "names-no-inline-record"
            ),
            "gap_fe_no_value": sum(
                1 for row in members if row["gap_class"].startswith("fe-no-value")
            ),
            "gap_no_parameter_names": sum(
                1 for row in members if row["gap_class"] == "no-parameter-names"
            ),
        }
    return expected


def check_version_matrix(rows, matrix_rows, problems):
    expected = _version_rows(rows)
    actual = {}
    for line, row in enumerate(matrix_rows, start=2):
        version = row["detected_version"]
        where = f"{VERSION_MATRIX_NAME}:{line} ({version})"
        if version in actual:
            problems.append(f"{where}: duplicate version")
        actual[version] = row
        for key in VERSION_MATRIX_HEADER[1:]:
            if key.endswith("_rate"):
                try:
                    value = float(row[key])
                except ValueError:
                    problems.append(f"{where}: {key}={row[key]!r} is not a rate")
                    continue
                if not 0.0 <= value <= 1.0:
                    problems.append(f"{where}: {key}={value} outside [0, 1]")
            else:
                try:
                    value = int(row[key])
                except ValueError:
                    problems.append(f"{where}: {key}={row[key]!r} is not an integer")
                    continue
                if value < 0:
                    problems.append(f"{where}: {key}={value} is negative")
    for version in sorted(set(expected) - set(actual)):
        problems.append(f"{VERSION_MATRIX_NAME}: missing version {version}")
    for version in sorted(set(actual) - set(expected)):
        problems.append(f"{VERSION_MATRIX_NAME}: unexpected version {version}")
    for version in sorted(set(expected) & set(actual)):
        for key, want in expected[version].items():
            if actual[version][key] != str(want):
                problems.append(
                    f"{VERSION_MATRIX_NAME}: {version} {key}={actual[version][key]!r} != recomputed {want!r}"
                )


# --------------------------------------------------------------------------
# entry point


def check_all(data_dir, problems):
    per_part_path = os.path.join(data_dir, PER_PART_NAME)
    classes_path = os.path.join(data_dir, CLASSES_NAME)
    matrix_path = os.path.join(data_dir, VERSION_MATRIX_NAME)
    rows, row_problems = read_csv(per_part_path, PER_PART_HEADER)
    problems.extend(row_problems)
    class_rows, class_problems = read_csv(classes_path, CLASSES_HEADER)
    problems.extend(class_problems)
    matrix_rows, matrix_problems = read_csv(matrix_path, VERSION_MATRIX_HEADER)
    problems.extend(matrix_problems)
    if row_problems:
        return
    check_per_part(rows, problems)
    check_classes(rows, class_rows, problems)
    check_version_matrix(rows, matrix_rows, problems)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", default=DATA_DIR)
    args = parser.parse_args(argv)
    problems: list[str] = []
    check_all(args.data_dir, problems)
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"parameter-gap CSVs: FAIL ({len(problems)} problem(s))", file=sys.stderr)
        return 1
    print("parameter-gap CSVs: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
