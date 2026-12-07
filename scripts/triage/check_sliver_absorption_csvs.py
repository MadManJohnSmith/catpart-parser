#!/usr/bin/env python3
"""Hygiene/arithmetic check for the dyn-45 sliver-absorption CSVs.

The three committed CSVs are:

* ``sliver-absorption-before-after.csv`` -- one row per sliver-bearing part
  (the dyn-31 population), flag-off vs flag-on status and primary cause;
* ``sliver-absorption-regression-sample.csv`` -- one row per part of the
  deterministic 80-part sample of previously exact parts; ``regressed``
  and ``baseline_lost`` are recomputed here and regressions must be zero;
* ``sliver-absorption-classes.csv`` -- the after-run failure classes and
  the remaining dyn-31 none-face classes, recomputed from the per-part
  rows.

No corpus and no ``catpart`` import: pure CSV arithmetic, so it runs in
CI (``scripts/check.sh`` and ``tests/test_sliver_absorption_csvs.py``).

Usage::

    check_sliver_absorption_csvs.py            # check the committed CSVs
    check_sliver_absorption_csvs.py --summary  # print the headline table
    check_sliver_absorption_csvs.py --selftest # synthetic positive/negative cases
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

BEFORE_AFTER = DATA / "sliver-absorption-before-after.csv"
REGRESSION = DATA / "sliver-absorption-regression-sample.csv"
CLASSES = DATA / "sliver-absorption-classes.csv"
NONE_FACES = DATA / "none-faces-per-part.csv"
WAVE5 = DATA / "exact-step-wave5-dev-parts.csv"

BEFORE_AFTER_HEADER = (
    "sha256",
    "part_set",
    "wave5_status",
    "dyn31_classes",
    "before_status",
    "before_refusal",
    "before_rule1_ok",
    "before_rule2_ok",
    "before_rule3_ok",
    "after_status",
    "after_refusal",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_occt_statuses",
    "after_primary_cause",
)
REGRESSION_HEADER = (
    "sha256",
    "wave5_status",
    "before_status",
    "before_refusal",
    "after_status",
    "after_refusal",
    "after_primary_cause",
    "regressed",
    "baseline_lost",
)
CLASSES_HEADER = ("class", "kind", "count", "pct", "sample_part_ids")

PART_SETS = ("sliver-only", "sliver-mixed")
STATUSES = ("exact_ok", "emitter_refused", "validation_failed", "error")
KINDS = ("after-run", "dyn31-remaining")
NO_REMAINING = "(no-remaining-none-face)"
EXACT_OK = "exact_ok"
REGRESSION_SAMPLE_SIZE = 80
HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def header_of(path: Path) -> tuple[str, ...]:
    with path.open(newline="", encoding="utf-8") as handle:
        return tuple(next(csv.reader(handle)))


def _flag(value: str, label: str) -> str | None:
    if value in ("", "0", "1"):
        return None
    return f"{label} is not a 0/1/empty flag: {value!r}"


def primary_cause(row: dict[str, Any]) -> str:
    """Independent mirror of the corpus runner's primary-cause priority."""
    status = row.get("status", "error")
    refusal = row.get("refusal")
    if status == "emitter_refused":
        return str(refusal or "unknown-refusal")
    if status == "error":
        message = str(refusal or "unknown-error")
        return message.split(":", 1)[0].strip() or "unknown-error"
    statuses = row.get("occt_statuses") or []
    if statuses:
        return str(statuses[0])
    if refusal:
        text = str(refusal)
        if text.startswith("read failed"):
            return "read_failed"
        for prefix in ("rule1", "rule2", "rule3", "worker"):
            if text.startswith(prefix):
                return prefix
        return text
    if row.get("rule1_ok") is False:
        return "rule1"
    if row.get("rule2_ok") is False:
        return "rule2"
    if row.get("rule3_ok") is False:
        return "rule3"
    return status


def check_no_heldout(rows: Sequence[dict[str, str]], name: str) -> list[str]:
    errors: list[str] = []
    for number, row in enumerate(rows, start=2):
        for column, value in row.items():
            lowered = str(value).lower()
            if any(marker in lowered for marker in HELDOUT_V2_MARKERS):
                errors.append(f"{name} line {number}: held-out v2 marker in {column}")
    return errors


def check_before_after_rows(rows: Sequence[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    if not rows:
        return ["before/after CSV is empty"]
    seen: set[str] = set()
    for number, row in enumerate(rows, start=2):
        sha = row["sha256"]
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            errors.append(f"line {number}: sha256 is not 64 hex chars")
        if sha in seen:
            errors.append(f"line {number}: duplicate sha256 {sha}")
        seen.add(sha)
        if row["part_set"] not in PART_SETS:
            errors.append(f"line {number}: unknown part_set {row['part_set']!r}")
        classes = [name for name in row["dyn31_classes"].split(";") if name]
        if "b_sliver" not in classes:
            errors.append(f"line {number}: dyn31_classes lacks b_sliver")
        if row["part_set"] == "sliver-only" and len(classes) != 1:
            errors.append(f"line {number}: sliver-only row has {len(classes)} classes")
        if row["part_set"] == "sliver-mixed" and len(classes) < 2:
            errors.append(f"line {number}: sliver-mixed row has one class")
        for prefix in ("before", "after"):
            status = row[f"{prefix}_status"]
            if status not in STATUSES:
                errors.append(f"line {number}: {prefix}_status {status!r}")
            for rule in (1, 2, 3):
                problem = _flag(row[f"{prefix}_rule{rule}_ok"], f"{prefix}_rule{rule}_ok")
                if problem:
                    errors.append(f"line {number}: {problem}")
        after = {
            "status": row["after_status"],
            "refusal": row["after_refusal"],
            "occt_statuses": [
                value for value in row["after_occt_statuses"].split(";") if value
            ],
            "rule1_ok": row["after_rule1_ok"] == "1",
            "rule2_ok": row["after_rule2_ok"] == "1",
            "rule3_ok": row["after_rule3_ok"] == "1",
        }
        expected = primary_cause(after)
        if row["after_primary_cause"] != expected:
            errors.append(
                f"line {number}: after_primary_cause {row['after_primary_cause']!r} "
                f"!= recomputed {expected!r}"
            )
    return errors


def check_regression_rows(rows: Sequence[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    if len(rows) != REGRESSION_SAMPLE_SIZE:
        errors.append(f"regression sample has {len(rows)} rows != {REGRESSION_SAMPLE_SIZE}")
    seen: set[str] = set()
    regressions = 0
    for number, row in enumerate(rows, start=2):
        sha = row["sha256"]
        if sha in seen:
            errors.append(f"line {number}: duplicate sha256 {sha}")
        seen.add(sha)
        if row["wave5_status"] != EXACT_OK:
            errors.append(f"line {number}: wave5_status is not exact_ok")
        for column in ("before_status", "after_status"):
            if row[column] not in STATUSES:
                errors.append(f"line {number}: {column} {row[column]!r}")
        expected_regressed = int(
            row["before_status"] == EXACT_OK and row["after_status"] != EXACT_OK
        )
        if int(row["regressed"]) != expected_regressed:
            errors.append(
                f"line {number}: regressed {row['regressed']} != {expected_regressed}"
            )
        expected_lost = int(row["before_status"] != EXACT_OK)
        if int(row["baseline_lost"]) != expected_lost:
            errors.append(
                f"line {number}: baseline_lost {row['baseline_lost']} != {expected_lost}"
            )
        regressions += int(row["regressed"])
    if regressions:
        errors.append(f"regression sample carries {regressions} regression(s)")
    return errors


def _classes_from_parts(rows: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    total = len(rows)
    after: dict[str, list[str]] = {}
    remaining: dict[str, list[str]] = {}
    for row in rows:
        after.setdefault(row["after_primary_cause"], []).append(row["sha256"])
    for row in rows:
        if row["after_status"] == EXACT_OK:
            continue
        names = [
            name
            for name in row["dyn31_classes"].split(";")
            if name and name != "b_sliver"
        ]
        if not names:
            remaining.setdefault(NO_REMAINING, []).append(row["sha256"])
        for name in names:
            remaining.setdefault(name, []).append(row["sha256"])
    expected: list[dict[str, str]] = []
    for kind, buckets in (("after-run", after), ("dyn31-remaining", remaining)):
        for name in sorted(buckets):
            count = len(buckets[name])
            expected.append(
                {
                    "class": name,
                    "kind": kind,
                    "count": str(count),
                    "pct": f"{100.0 * count / total:.4f}" if total else "0.0000",
                    "sample_part_ids": ";".join(sorted(buckets[name])[:5]),
                }
            )
    return expected


def check_classes_rows(
    rows: Sequence[dict[str, str]], before_after: Sequence[dict[str, str]]
) -> list[str]:
    expected = _classes_from_parts(before_after)
    if list(rows) == expected:
        return []
    errors: list[str] = []
    got_by_key = {(row["class"], row["kind"]): row for row in rows}
    want_by_key = {(row["class"], row["kind"]): row for row in expected}
    for key in sorted(set(got_by_key) | set(want_by_key)):
        got = got_by_key.get(key)
        want = want_by_key.get(key)
        if got != want:
            errors.append(f"classes row {key}: {got} != {want}")
    return errors


def check_population(
    before_after: Sequence[dict[str, str]], regression: Sequence[dict[str, str]]
) -> list[str]:
    errors: list[str] = []
    sliver = {
        row["sha256"]
        for row in read_csv(NONE_FACES)
        if "b_sliver" in (row.get("classes") or "").split(";")
    }
    rows = {row["sha256"] for row in before_after}
    if rows != sliver:
        errors.append(
            f"before/after population is not the dyn-31 sliver set "
            f"(missing {len(sliver - rows)}, extra {len(rows - sliver)})"
        )
    exact = {
        row["sha256"]
        for row in read_csv(WAVE5)
        if row.get("status") == EXACT_OK
    }
    regression_ids = {row["sha256"] for row in regression}
    if not regression_ids <= exact:
        errors.append(
            f"regression sample has {len(regression_ids - exact)} part(s) "
            "not previously exact"
        )
    if regression_ids & rows:
        errors.append("regression sample overlaps the sliver population")
    return errors


def check_headers() -> list[str]:
    errors: list[str] = []
    for path, expected in (
        (BEFORE_AFTER, BEFORE_AFTER_HEADER),
        (REGRESSION, REGRESSION_HEADER),
        (CLASSES, CLASSES_HEADER),
    ):
        if not path.is_file():
            errors.append(f"missing {path}")
            continue
        got = header_of(path)
        if got != expected:
            errors.append(f"{path.name}: header {got} != {expected}")
    return errors


def summary() -> str:
    before_after = read_csv(BEFORE_AFTER)
    regression = read_csv(REGRESSION)
    classes = read_csv(CLASSES)
    exact_before = sum(1 for row in before_after if row["before_status"] == EXACT_OK)
    exact_after = sum(1 for row in before_after if row["after_status"] == EXACT_OK)
    regressions = sum(int(row["regressed"]) for row in regression)
    lines = [
        "kind,class,count,pct",
    ]
    lines.extend(
        f"{row['kind']},{row['class']},{row['count']},{row['pct']}" for row in classes
    )
    lines.append(f"parts,{len(before_after)}")
    lines.append(f"exact_before,{exact_before}")
    lines.append(f"exact_after,{exact_after}")
    lines.append(f"regressions,{regressions}")
    return "\n".join(lines)


def selftest() -> list[str]:
    failures: list[str] = []
    before_after = [
        {
            "sha256": "a" * 64,
            "part_set": "sliver-only",
            "wave5_status": "emitter_refused",
            "dyn31_classes": "b_sliver",
            "before_status": "emitter_refused",
            "before_refusal": "unfitted-faces",
            "before_rule1_ok": "",
            "before_rule2_ok": "",
            "before_rule3_ok": "",
            "after_status": "exact_ok",
            "after_refusal": "",
            "after_rule1_ok": "1",
            "after_rule2_ok": "1",
            "after_rule3_ok": "1",
            "after_occt_statuses": "",
            "after_primary_cause": "exact_ok",
        },
        {
            "sha256": "b" * 64,
            "part_set": "sliver-mixed",
            "wave5_status": "emitter_refused",
            "dyn31_classes": "b_sliver;c_fillet_blend",
            "before_status": "emitter_refused",
            "before_refusal": "unfitted-faces",
            "before_rule1_ok": "",
            "before_rule2_ok": "",
            "before_rule3_ok": "",
            "after_status": "emitter_refused",
            "after_refusal": "sliver-unabsorbable",
            "after_rule1_ok": "",
            "after_rule2_ok": "",
            "after_rule3_ok": "",
            "after_occt_statuses": "",
            "after_primary_cause": "sliver-unabsorbable",
        },
        {
            "sha256": "c" * 64,
            "part_set": "sliver-mixed",
            "wave5_status": "validation_failed",
            "dyn31_classes": "b_sliver;d_freeform",
            "before_status": "validation_failed",
            "before_refusal": "rule3: max_vertex_dist_mm=0.5",
            "before_rule1_ok": "1",
            "before_rule2_ok": "1",
            "before_rule3_ok": "0",
            "after_status": "validation_failed",
            "after_refusal": "rule3: max_vertex_dist_mm=0.5",
            "after_rule1_ok": "1",
            "after_rule2_ok": "1",
            "after_rule3_ok": "0",
            "after_occt_statuses": "",
            "after_primary_cause": "rule3",
        },
    ]
    regression = [
        {
            "sha256": "d" * 64,
            "wave5_status": EXACT_OK,
            "before_status": EXACT_OK,
            "before_refusal": "",
            "after_status": EXACT_OK,
            "after_refusal": "",
            "after_primary_cause": EXACT_OK,
            "regressed": "0",
            "baseline_lost": "0",
        }
    ] * REGRESSION_SAMPLE_SIZE
    regression = [
        dict(row, sha256=f"{index:064x}") for index, row in enumerate(regression)
    ]
    classes = _classes_from_parts(before_after)

    for label, errors in (
        ("before/after", check_before_after_rows(before_after)),
        ("regression", check_regression_rows(regression)),
        ("classes", check_classes_rows(classes, before_after)),
    ):
        if errors:
            failures.append(f"{label} rejects valid rows: {errors}")

    bad = [dict(row) for row in before_after]
    bad[0]["after_primary_cause"] = "unfitted-faces"
    if not check_before_after_rows(bad):
        failures.append("before/after accepted a wrong primary cause")
    bad = [dict(row) for row in before_after]
    bad[0]["part_set"] = "sliver-only"
    bad[0]["dyn31_classes"] = "b_sliver;c_fillet_blend"
    if not check_before_after_rows(bad):
        failures.append("before/after accepted a sliver-only row with two classes")
    bad_regression = [dict(row) for row in regression]
    bad_regression[0]["after_status"] = "emitter_refused"
    bad_regression[0]["regressed"] = "0"
    if not check_regression_rows(bad_regression):
        failures.append("regression accepted a lost exact baseline")
    bad_classes = [dict(row) for row in classes]
    bad_classes[0]["count"] = "999"
    if not check_classes_rows(bad_classes, before_after):
        failures.append("classes accepted a wrong count")
    if not check_no_heldout(
        [{"path": "corpus/heldout-v2/part.CATPart"}], "selftest"
    ):
        failures.append("held-out guard accepted a v2 path")
    return failures


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the dyn-45 sliver-absorption CSVs."
    )
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.selftest:
        failures = selftest()
        for failure in failures:
            print(f"selftest FAIL: {failure}")
        print("selftest ok" if not failures else f"selftest: {len(failures)} failure(s)")
        return 0 if not failures else 1
    errors = check_headers()
    if not errors:
        before_after = read_csv(BEFORE_AFTER)
        regression = read_csv(REGRESSION)
        classes = read_csv(CLASSES)
        for name, rows in (
            ("before/after", before_after),
            ("regression", regression),
            ("classes", classes),
        ):
            errors.extend(check_no_heldout(rows, name))
        errors.extend(check_before_after_rows(before_after))
        errors.extend(check_regression_rows(regression))
        errors.extend(check_classes_rows(classes, before_after))
        errors.extend(check_population(before_after, regression))
    if args.summary:
        print(summary())
    if errors:
        for error in errors:
            print(f"check: FAIL {error}", file=sys.stderr)
        return 1
    print("check ok: dyn-45 sliver-absorption CSVs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
