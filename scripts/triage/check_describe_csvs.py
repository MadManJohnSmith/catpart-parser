#!/usr/bin/env python3
"""Width/format checker for the dyn-35 describe coverage CSVs.

``docs/evidence/data/describe-coverage.csv`` and ``describe-summary.csv``
are written by ``scripts/triage/eval_describe.py``; this checker is the
gate that keeps them honest:

- the coverage header is exactly the committed contract, every row is a
  dev-split row (the held-out split must never appear in committed data),
  flags are 1/0 for successful rows, counts are integers **exactly when**
  the section was populated, an ``ok=1`` row has no error and an
  ``ok=0`` row names one;
- the summary must reproduce from the coverage rows: the checker
  recomputes the section population rates, the runtime median/p95/max and
  the count medians with the same documented formulas (nearest-rank p95,
  ``statistics.median``) and fails on any metric that is missing, extra or
  different.  A prose number taken from the summary is therefore always
  traceable to a coverage row.

Exit 0 when both files pass, 1 with one line per problem otherwise.
"""

from __future__ import annotations

import argparse
import csv
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_COVERAGE = REPO_ROOT / "docs" / "evidence" / "data" / "describe-coverage.csv"
DEFAULT_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "describe-summary.csv"

SECTION_COLUMNS = (
    "file",
    "units",
    "bbox",
    "mesh",
    "features",
    "parameters",
    "constraints",
    "instances",
    "geometry",
    "exact_step",
    "known_unknowns",
)

COVERAGE_HEADER = (
    "sha16",
    "path",
    "kind",
    "split",
    "ok",
    "error_class",
    "error_detail",
    *(f"{section}_section" for section in SECTION_COLUMNS),
    "feature_count",
    "parameter_count",
    "constraint_count",
    "instance_count",
    "face_group_count",
    "surface_family_count",
    "closed_shell",
    "known_unknown_count",
    "known_unknown_byte_fraction",
    "vertex_count",
    "triangle_count",
    "runtime_s",
)

SUMMARY_HEADER = ("metric", "value", "detail")

COUNT_COLUMNS = (
    "feature_count",
    "parameter_count",
    "constraint_count",
    "instance_count",
    "face_group_count",
    "surface_family_count",
    "known_unknown_count",
    "vertex_count",
    "triangle_count",
)


def _is_int(text: str) -> bool:
    return text.isdigit()


def _is_float(text: str) -> bool:
    try:
        value = float(text)
    except ValueError:
        return False
    return math.isfinite(value)


def _p95(values: list[float]) -> float:
    """Nearest-rank 95th percentile of an already sorted non-empty list."""
    index = max(0, math.ceil(0.95 * len(values)) - 1)
    return values[index]


def expected_summary(rows: list[dict]) -> dict[str, tuple[str, str]]:
    """Recompute the summary metrics from coverage rows (metric -> value/detail)."""
    total = len(rows)
    ok = [row for row in rows if row["ok"] == "1"]
    out: dict[str, tuple[str, str]] = {
        "files_total": (str(total), "coverage rows"),
        "files_ok": (str(len(ok)), "ok=1"),
        "files_error": (str(total - len(ok)), "ok=0"),
    }
    taxonomy = Counter(row["error_class"] for row in rows if row["ok"] == "0")
    for name in sorted(taxonomy):
        out[f"error_class:{name}"] = (str(taxonomy[name]), "ok=0 rows")
    for section in SECTION_COLUMNS:
        key = f"{section}_section"
        rate = (sum(int(row[key]) for row in ok) / len(ok)) if ok else 0.0
        out[f"section:{section}_rate"] = (f"{rate:.6f}", f"n_ok={len(ok)}")
    runtimes = sorted(float(row["runtime_s"]) for row in rows)
    if runtimes:
        out["runtime_s_median"] = (
            f"{statistics.median(runtimes):.6f}",
            f"n={len(runtimes)}",
        )
        out["runtime_s_p95"] = (f"{_p95(runtimes):.6f}", f"n={len(runtimes)}")
        out["runtime_s_max"] = (f"{runtimes[-1]:.6f}", f"n={len(runtimes)}")
    for column in (
        "feature_count",
        "parameter_count",
        "constraint_count",
        "instance_count",
        "face_group_count",
    ):
        values = sorted(int(row[column]) for row in ok)
        if values:
            out[f"{column}_median"] = (
                f"{statistics.median(values):.6f}",
                f"n_ok={len(values)}",
            )
    fractions = sorted(float(row["known_unknown_byte_fraction"]) for row in ok)
    if fractions:
        out["known_unknown_byte_fraction_median"] = (
            f"{statistics.median(fractions):.6f}",
            f"n_ok={len(fractions)}",
        )
    return out


def check_coverage(rows: list[dict], header: list[str]) -> list[str]:
    problems: list[str] = []
    if tuple(header) != COVERAGE_HEADER:
        return [f"coverage header mismatch: {header!r}"]
    seen: set[str] = set()
    for number, row in enumerate(rows, start=2):
        where = f"coverage line {number}"
        sha16 = row["sha16"]
        if len(sha16) != 16 or any(ch not in "0123456789abcdef" for ch in sha16):
            problems.append(f"{where}: sha16 is not 16 lowercase hex chars: {sha16!r}")
        if sha16 in seen:
            problems.append(f"{where}: duplicate sha16 {sha16}")
        seen.add(sha16)
        if not row["path"]:
            problems.append(f"{where}: empty path")
        if row["split"] != "dev":
            problems.append(f"{where}: split must be 'dev' (held-out never committed): {row['split']!r}")
        if row["kind"] not in ("part", "product"):
            problems.append(f"{where}: kind must be part|product, got {row['kind']!r}")
        if row["ok"] not in ("0", "1"):
            problems.append(f"{where}: ok must be 0|1, got {row['ok']!r}")
            continue
        if not _is_float(row["runtime_s"]) or float(row["runtime_s"]) < 0:
            problems.append(f"{where}: runtime_s is not a non-negative number: {row['runtime_s']!r}")
        if row["ok"] == "1":
            if row["error_class"] or row["error_detail"]:
                problems.append(f"{where}: ok=1 row carries an error")
            for section in SECTION_COLUMNS:
                key = f"{section}_section"
                if row[key] not in ("0", "1"):
                    problems.append(f"{where}: {key} must be 0|1 on an ok row, got {row[key]!r}")
        elif not row["error_class"]:
            problems.append(f"{where}: ok=0 row without an error_class")
        for column in COUNT_COLUMNS:
            value = row[column]
            if value and not _is_int(value):
                problems.append(f"{where}: {column} is not a non-negative integer: {value!r}")
        if row["closed_shell"] not in ("", "yes", "no"):
            problems.append(f"{where}: closed_shell must be ''|yes|no, got {row['closed_shell']!r}")
        fraction = row["known_unknown_byte_fraction"]
        if fraction and (not _is_float(fraction) or not 0.0 <= float(fraction) <= 1.0):
            problems.append(f"{where}: known_unknown_byte_fraction out of [0,1]: {fraction!r}")
    return problems


def check_summary(rows: list[dict], summary: list[tuple[str, ...]]) -> list[str]:
    problems: list[str] = []
    metrics: dict[str, tuple[str, str]] = {}
    for row in summary:
        if len(row) != 3:
            problems.append(f"summary: row is not 3 columns: {row!r}")
            continue
        metric, value, detail = row
        if metric in metrics:
            problems.append(f"summary: duplicate metric {metric!r}")
        metrics[metric] = (value, detail)
    expected = expected_summary(rows)
    for metric in sorted(set(expected) - set(metrics)):
        problems.append(f"summary: missing metric {metric!r}")
    for metric in sorted(set(metrics) - set(expected)):
        problems.append(f"summary: unexpected metric {metric!r}")
    for metric in sorted(set(expected) & set(metrics)):
        if metrics[metric] != expected[metric]:
            problems.append(
                f"summary: {metric!r} is {metrics[metric]!r}, "
                f"coverage rows give {expected[metric]!r}"
            )
    return problems


def check(coverage_path: Path, summary_path: Path) -> list[str]:
    """All problems of one coverage/summary pair (empty list = green)."""
    with open(coverage_path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        coverage_header = reader.fieldnames or []
        coverage_rows = list(reader)
    with open(summary_path, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        summary_header = next(reader, [])
        summary_rows = [tuple(row) for row in reader]
    problems: list[str] = []
    if not coverage_rows:
        problems.append("coverage: no data rows")
    problems.extend(check_coverage(coverage_rows, coverage_header))
    if tuple(summary_header) != SUMMARY_HEADER:
        problems.append(f"summary header mismatch: {summary_header!r}")
    else:
        problems.extend(check_summary(coverage_rows, summary_rows))
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_describe_csvs",
        description=(
            "Validate the dyn-35 describe coverage/summary CSVs: exact width, "
            "dev-split rows, flag/count/error coherence and a summary that "
            "reproduces from the coverage rows."
        ),
    )
    parser.add_argument("--coverage", type=Path, default=DEFAULT_COVERAGE)
    parser.add_argument("--summary", type=Path, default=DEFAULT_SUMMARY)
    args = parser.parse_args(argv)
    try:
        problems = check(args.coverage, args.summary)
    except OSError as exc:
        print(f"check_describe_csvs: cannot read the CSV pair: {exc}", file=sys.stderr)
        return 1
    if problems:
        for problem in problems:
            print(f"check_describe_csvs: {problem}", file=sys.stderr)
        return 1
    print(
        f"check_describe_csvs: OK ({args.coverage.name} + {args.summary.name})",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
