#!/usr/bin/env python3
"""CSV hygiene and arithmetic for the assembly-identity evidence family (dyn-56).

The family is ``docs/evidence/data/assembly-identity-resolution-*.csv``:

- ``...-summary.csv`` -- one metric per row (counts, source split, notes);
- ``...-samples.csv`` -- each identity-resolved/ambiguous record and up to
  three remaining-absent samples per product.

Checked here (beyond header width, which catches an unquoted comma shifting a
row into the wrong columns):

- summary: unique metrics, known metric vocabulary, non-negative integers, and
  the measured arithmetic -- the ladder split adds up to the missing-file
  total, path + basename adds up to the absent total, the identity outcomes add
  up to the basename total, and the source rows add up to the resolved total;
- samples: known outcomes, a resolved row carries a candidate and a known
  source, ambiguous/absent rows carry none, and the resolved/ambiguous sample
  counts equal the summary (absent samples are capped by design);
- split hygiene: no row mentions the held-out corpus split.

Run::

    .venv/bin/python scripts/triage/check_assembly_identity_resolution_csvs.py
    .venv/bin/python scripts/triage/check_assembly_identity_resolution_csvs.py --selftest
    .venv/bin/python scripts/triage/check_assembly_identity_resolution_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

SUMMARY = "assembly-identity-resolution-summary.csv"
SAMPLES = "assembly-identity-resolution-samples.csv"
SUMMARY_HEADER = ["metric", "value", "note"]
SAMPLES_HEADER = ["product", "reference", "outcome", "rule", "candidate", "source"]

OUTCOME_RESOLVED = "identity-resolved"
OUTCOME_AMBIGUOUS = "identity-ambiguous"
OUTCOME_ABSENT = "identity-absent"
OUTCOMES = {OUTCOME_RESOLVED, OUTCOME_AMBIGUOUS, OUTCOME_ABSENT}
SOURCES = {"identity-block", "root-product", "root-part-number"}
SOURCE_PREFIX = "identity_resolved:"

BASE_METRICS = {
    "dev_products",
    "missing_file_total",
    "ladder_exact",
    "ladder_normalised",
    "ladder_ambiguous",
    "ladder_absent",
    "absent_path",
    "absent_basename",
    "identity_resolved",
    "identity_ambiguous",
    "identity_remaining_absent",
    "identity_documents",
}
HELD_OUT_MARKER = "heldout"


def _read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return reader.fieldnames or [], list(reader)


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


def check_summary(rows):
    errors = []
    metrics: dict[str, int] = {}
    for number, row in enumerate(rows, start=2):
        where = f"{SUMMARY} row {number}"
        metric = row["metric"]
        if metric in metrics:
            errors.append(f"{where}: duplicate metric {metric!r}")
            continue
        if metric not in BASE_METRICS and not metric.startswith(SOURCE_PREFIX):
            errors.append(f"{where}: unknown metric {metric!r}")
        value = _int(row["value"], where, "value", errors)
        if value is not None:
            metrics[metric] = value
        if HELD_OUT_MARKER in (row["note"] or "").lower():
            errors.append(f"{where}: held-out split path in the note")
    for metric in sorted(BASE_METRICS):
        if metric not in metrics:
            errors.append(f"{SUMMARY}: missing metric {metric!r}")
    if errors:
        return errors

    def check(name, left, right):
        if left != right:
            errors.append(f"{SUMMARY}: {name} {left} != {right}")

    check(
        "missing_file_total",
        metrics["missing_file_total"],
        metrics["ladder_exact"] + metrics["ladder_normalised"]
        + metrics["ladder_ambiguous"] + metrics["ladder_absent"],
    )
    check(
        "ladder_absent",
        metrics["ladder_absent"],
        metrics["absent_path"] + metrics["absent_basename"],
    )
    check(
        "absent_basename",
        metrics["absent_basename"],
        metrics["identity_resolved"] + metrics["identity_ambiguous"]
        + metrics["identity_remaining_absent"],
    )
    source_total = sum(
        value for metric, value in metrics.items() if metric.startswith(SOURCE_PREFIX)
    )
    check("identity_resolved", metrics["identity_resolved"], source_total)
    return errors


def check_samples(rows, summary):
    errors = []
    seen_resolved = seen_ambiguous = seen_absent = 0
    for number, row in enumerate(rows, start=2):
        where = f"{SAMPLES} row {number}"
        outcome = row["outcome"]
        if outcome not in OUTCOMES:
            errors.append(f"{where}: unknown outcome {outcome!r}")
            continue
        if outcome == OUTCOME_RESOLVED:
            seen_resolved += 1
            if not row["candidate"]:
                errors.append(f"{where}: resolved sample without a candidate")
            if row["source"] not in SOURCES:
                errors.append(f"{where}: unknown source {row['source']!r}")
            if row["rule"] != "identity":
                errors.append(f"{where}: resolved sample rule {row['rule']!r}")
        else:
            if outcome == OUTCOME_AMBIGUOUS:
                seen_ambiguous += 1
            else:
                seen_absent += 1
            if row["candidate"]:
                errors.append(f"{where}: {outcome} sample carries a candidate")
        for field in ("product", "candidate"):
            if HELD_OUT_MARKER in (row[field] or "").lower():
                errors.append(f"{where}: held-out split path in {field}")
    if seen_resolved != summary["identity_resolved"]:
        errors.append(
            f"{SAMPLES}: {seen_resolved} resolved samples != summary "
            f"{summary['identity_resolved']}"
        )
    if seen_ambiguous != summary["identity_ambiguous"]:
        errors.append(
            f"{SAMPLES}: {seen_ambiguous} ambiguous samples != summary "
            f"{summary['identity_ambiguous']}"
        )
    if seen_absent > summary["identity_remaining_absent"]:
        errors.append(
            f"{SAMPLES}: {seen_absent} absent samples > remaining absent "
            f"{summary['identity_remaining_absent']}"
        )
    return errors


def check_dir(directory=DATA_DIR):
    """Every failure of the assembly-identity CSV family in ``directory``."""
    errors = []
    paths = {}
    for name in (SUMMARY, SAMPLES):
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
    summary_header, summary_rows = _read(paths[SUMMARY])
    samples_header, samples_rows = _read(paths[SAMPLES])
    if summary_header != SUMMARY_HEADER:
        errors.append(f"{SUMMARY}: header {summary_header} != {SUMMARY_HEADER}")
    if samples_header != SAMPLES_HEADER:
        errors.append(f"{SAMPLES}: header {samples_header} != {SAMPLES_HEADER}")
    if errors:
        return errors
    errors.extend(check_summary(summary_rows))
    if errors:
        return errors
    summary = {row["metric"]: int(row["value"]) for row in summary_rows}
    errors.extend(check_samples(samples_rows, summary))
    return errors


def _selftest_family(directory: Path) -> None:
    summary = [
        {"metric": "dev_products", "value": 1, "note": ""},
        {"metric": "missing_file_total", "value": 3, "note": ""},
        {"metric": "ladder_exact", "value": 0, "note": ""},
        {"metric": "ladder_normalised", "value": 1, "note": ""},
        {"metric": "ladder_ambiguous", "value": 0, "note": ""},
        {"metric": "ladder_absent", "value": 2, "note": ""},
        {"metric": "absent_path", "value": 1, "note": ""},
        {"metric": "absent_basename", "value": 1, "note": ""},
        {"metric": "identity_resolved", "value": 1, "note": ""},
        {"metric": "identity_ambiguous", "value": 0, "note": ""},
        {"metric": "identity_remaining_absent", "value": 0, "note": ""},
        {"metric": "identity_documents", "value": 2, "note": ""},
        {"metric": "identity_resolved:root-product", "value": 1, "note": ""},
    ]
    samples = [
        {"product": "model/P.CATProduct", "reference": "Part1",
         "outcome": OUTCOME_RESOLVED, "rule": "identity",
         "candidate": "Part.CATPart", "source": "root-product"},
    ]
    with (directory / SUMMARY).open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUMMARY_HEADER)
        writer.writeheader()
        writer.writerows(summary)
    with (directory / SAMPLES).open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SAMPLES_HEADER)
        writer.writeheader()
        writer.writerows(samples)


def _rewrite(directory: Path, name: str, header: list[str], rows: list[dict]) -> None:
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
        _header, rows = _read(directory / SUMMARY)
        for row in rows:
            if row["metric"] == "identity_remaining_absent":
                row["value"] = "7"
        _rewrite(directory, SUMMARY, SUMMARY_HEADER, rows)
        if not check_dir(directory):
            print("selftest: FAIL broken arithmetic accepted")
            return 1
        _selftest_family(directory)
        _header, samples = _read(directory / SAMPLES)
        samples[0]["candidate"] = ""
        _rewrite(directory, SAMPLES, SAMPLES_HEADER, samples)
        if not check_dir(directory):
            print("selftest: FAIL resolved sample without candidate accepted")
            return 1
    print("selftest: ok (consistent family accepted, broken arithmetic and "
          "sample rejected)")
    return 0


def summary(directory=DATA_DIR):
    """One-line-per-family summary of a checked directory."""
    _header, summary_rows = _read(os.path.join(directory, SUMMARY))
    metrics = {row["metric"]: int(row["value"]) for row in summary_rows}
    print(
        f"identity: {metrics['missing_file_total']} missing-file records -> "
        f"ladder {metrics['ladder_normalised']} resolved, "
        f"{metrics['ladder_ambiguous']} ambiguous, {metrics['ladder_absent']} absent; "
        f"identity {metrics['identity_resolved']} resolved, "
        f"{metrics['identity_ambiguous']} ambiguous, "
        f"{metrics['identity_remaining_absent']} remaining absent"
    )
    sources = [
        (metric.split(":", 1)[1], value)
        for metric, value in metrics.items()
        if metric.startswith(SOURCE_PREFIX)
    ]
    print("identity sources: " + "; ".join(
        f"{source}:{value}" for source, value in sorted(sources)
    ))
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
        print(f"assembly-identity CSV: FAIL {error}", file=sys.stderr)
    if errors:
        return 1
    print("assembly-identity CSV: 2 files parse at header width with consistent counts")
    if args.summary:
        return summary(args.dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
