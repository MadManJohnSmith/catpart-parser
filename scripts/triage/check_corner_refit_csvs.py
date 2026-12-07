#!/usr/bin/env python3
"""Hygiene checks for the dyn-18 corner-refit evidence CSVs.

Two committed artifacts are checked:

* ``docs/evidence/data/corner-refit-diag.csv`` -- one row per failing
  corner of the 185 pilot ``corner-refit-exceeded`` parts;
* ``docs/evidence/data/corner-refit-before-after.csv`` -- one row per
  pilot part (all 477), joining the committed cp-07c cells to the dyn-18
  corpus-run result.

The checks are structural (header/width/number parse), semantic (root
cause vocabulary, one first-failure row per part, first-row class equals
the part class) and arithmetic (cohort totals, recovered consistency).
``--summary`` prints the figures the evidence note quotes; the note's
prose is required to match this output.

Usage::

    python scripts/triage/check_corner_refit_csvs.py
    python scripts/triage/check_corner_refit_csvs.py --summary
    python scripts/triage/check_corner_refit_csvs.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DIAG = DATA / "corner-refit-diag.csv"
BEFORE_AFTER = DATA / "corner-refit-before-after.csv"

ROOT_CAUSES = {
    "precision-floor",
    "degenerate-tangent",
    "bad-seed",
    "wrong-face-set",
    "real-geometry-mismatch",
    "other",
}
AFTER_STATUSES = {
    "exact_ok",
    "emitter_refused",
    "validation_failed",
    "error",
    "missing",
}
HEX64 = re.compile(r"^[0-9a-f]{64}$")

DIAG_COLUMNS = [
    "sha256",
    "ceiling_class",
    "local_path",
    "stratum",
    "has_cylinder",
    "corner",
    "stage",
    "is_first_failure",
    "legacy_gate",
    "legacy_shift_mm",
    "legacy_residual_after_mm",
    "legacy_residual_seed_mm",
    "coordinate_magnitude_mm",
    "f32_ulp_mm",
    "shift_over_ulp",
    "n_faces",
    "face_entities",
    "face_provenances",
    "face_max_mm",
    "seed_residuals_mm",
    "face_max_mms_mm",
    "jacobian_rank",
    "jacobian_condition",
    "seed_residual_max_mm",
    "residual_limit_mm",
    "shift_limit_mm",
    "seed_within_fit",
    "dyn18_action",
    "dyn18_shift_mm",
    "dyn18_residual_mm",
    "dyn18_refusal",
    "corner_class",
    "part_class",
]

BEFORE_AFTER_COLUMNS = [
    "sha256",
    "ceiling_class",
    "local_path",
    "pilot_cohort",
    "before_status",
    "before_primary_cause",
    "after_status",
    "after_primary_cause",
    "after_refusal",
    "after_n_faces",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_max_vertex_dist_mm",
    "after_rel_volume_err",
    "recovered",
]

DIAG_NUMERIC = (
    "legacy_shift_mm",
    "legacy_residual_after_mm",
    "legacy_residual_seed_mm",
    "coordinate_magnitude_mm",
    "f32_ulp_mm",
    "shift_over_ulp",
    "face_max_mm",
    "jacobian_condition",
    "seed_residual_max_mm",
    "residual_limit_mm",
    "shift_limit_mm",
    "dyn18_shift_mm",
    "dyn18_residual_mm",
)


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        header = list(reader.fieldnames or [])
    return header, rows


def _number(text: str, *, allow_inf: bool = False) -> bool:
    try:
        value = float(text)
    except ValueError:
        return False
    if allow_inf:
        return not math.isnan(value)
    return math.isfinite(value)


def check_diag(path: Path = DIAG) -> tuple[list[str], dict[str, Any]]:
    failures: list[str] = []
    header, rows = _read(path)
    summary: dict[str, Any] = {}
    if header != DIAG_COLUMNS:
        failures.append(f"diag header: {header}")
        return failures, summary
    parts: dict[str, list[dict[str, str]]] = {}
    for index, row in enumerate(rows, start=2):
        if None in row:
            failures.append(f"diag row {index}: extra columns")
            continue
        sha = row["sha256"]
        if not HEX64.match(sha):
            failures.append(f"diag row {index}: bad sha256 {sha!r}")
        if row["corner_class"] not in ROOT_CAUSES:
            failures.append(f"diag row {index}: bad corner_class {row['corner_class']!r}")
        if row["part_class"] not in ROOT_CAUSES:
            failures.append(f"diag row {index}: bad part_class {row['part_class']!r}")
        if row["is_first_failure"] not in {"0", "1"}:
            failures.append(f"diag row {index}: is_first_failure {row['is_first_failure']!r}")
        for column in DIAG_NUMERIC:
            allow_inf = column == "jacobian_condition"
            if not _number(row[column], allow_inf=allow_inf):
                failures.append(f"diag row {index}: {column}={row[column]!r}")
        for column in ("corner", "n_faces", "jacobian_rank", "has_cylinder"):
            if not row[column].isdigit():
                failures.append(f"diag row {index}: {column}={row[column]!r}")
        parts.setdefault(sha, []).append(row)

    dup_first = []
    bad_class = []
    for sha, part_rows in parts.items():
        firsts = [row for row in part_rows if row["is_first_failure"] == "1"]
        if len(firsts) != 1:
            dup_first.append(sha)
            continue
        if firsts[0]["corner_class"] != firsts[0]["part_class"]:
            bad_class.append(sha)
        for row in part_rows:
            if row["part_class"] != firsts[0]["part_class"]:
                bad_class.append(sha)
                break
    if dup_first:
        failures.append(f"diag: parts without exactly one first row: {dup_first[:5]}")
    if bad_class:
        failures.append(f"diag: part_class mismatch: {bad_class[:5]}")

    first_classes: dict[str, str] = {}
    for sha, part_rows in parts.items():
        firsts = [row for row in part_rows if row["is_first_failure"] == "1"]
        if firsts:
            first_classes[sha] = firsts[0]["part_class"]
    summary["parts"] = len(parts)
    summary["rows"] = len(rows)
    summary["part_classes"] = Counter(first_classes.values())
    summary["corner_classes"] = Counter(row["corner_class"] for row in rows)
    summary["legacy_gates"] = Counter(
        row["legacy_gate"] for row in rows if row["is_first_failure"] == "1"
    )
    summary["strata"] = Counter(row["stratum"] for row in rows)
    return failures, summary


def check_before_after(path: Path = BEFORE_AFTER) -> tuple[list[str], dict[str, Any]]:
    failures: list[str] = []
    header, rows = _read(path)
    summary: dict[str, Any] = {}
    if header != BEFORE_AFTER_COLUMNS:
        failures.append(f"before/after header: {header}")
        return failures, summary
    seen: set[str] = set()
    before_exact = 0
    after_exact = 0
    recovered = 0
    cohort = Counter()
    causes = Counter()
    for index, row in enumerate(rows, start=2):
        if None in row:
            failures.append(f"before/after row {index}: extra columns")
            continue
        sha = row["sha256"]
        if not HEX64.match(sha):
            failures.append(f"before/after row {index}: bad sha256 {sha!r}")
        if sha in seen:
            failures.append(f"before/after row {index}: duplicate sha {sha[:10]}")
        seen.add(sha)
        if row["after_status"] not in AFTER_STATUSES:
            failures.append(f"before/after row {index}: after_status {row['after_status']!r}")
        is_exact = row["after_status"] == "exact_ok"
        was_exact = row["before_status"] == "exact_ok"
        expected = int(is_exact and not was_exact)
        if row["recovered"] != str(expected):
            failures.append(f"before/after row {index}: recovered={row['recovered']} want {expected}")
        before_exact += int(was_exact)
        after_exact += int(is_exact)
        recovered += expected
        cohort[row["pilot_cohort"]] += 1
        causes[row["after_primary_cause"]] += 1
    if len(rows) != 477:
        failures.append(f"before/after: {len(rows)} rows, want 477")
    if after_exact != before_exact + recovered:
        failures.append(
            f"before/after: {before_exact}+{recovered} != {after_exact} exact-valid"
        )
    summary["rows"] = len(rows)
    summary["before_exact"] = before_exact
    summary["after_exact"] = after_exact
    summary["recovered"] = recovered
    summary["cohorts"] = cohort
    summary["after_causes"] = causes
    return failures, summary


def _selftest() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="corner-refit-check-") as directory:
        base = Path(directory)
        good_diag = base / "diag.csv"
        good_diag.write_text(
            ",".join(DIAG_COLUMNS)
            + "\n"
            + ",".join(
                [
                    "a" * 64,
                    "planar_cyl",
                    "corpus/x/y.CATPart",
                    "small-cyl",
                    "1",
                    "0",
                    "corner",
                    "1",
                    "residual",
                    "0.001",
                    "1e-7",
                    "1e-8",
                    "10",
                    "1e-6",
                    "1000",
                    "3",
                    "PLANE;CYLINDRICAL_SURFACE;PLANE",
                    "decoded;fitted;decoded",
                    "1e-5",
                    "1e-8;1e-7;0",
                    "0;1e-5;0",
                    "2",
                    "1.5",
                    "1e-7",
                    "1e-5",
                    "0.002",
                    "1",
                    "seed",
                    "0",
                    "1e-7",
                    "",
                    "degenerate-tangent",
                    "degenerate-tangent",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        bad_diag = base / "diag-bad.csv"
        lines = good_diag.read_text(encoding="utf-8").splitlines()
        lines[1] = lines[1].replace("degenerate-tangent", "mystery-class")
        bad_diag.write_text("\n".join(lines) + "\n", encoding="utf-8")
        found, summary = check_diag(good_diag)
        if found:
            failures.append(f"selftest: good diag rejected: {found}")
        if summary.get("parts") != 1:
            failures.append(f"selftest: good diag parts {summary.get('parts')}")
        found, _ = check_diag(bad_diag)
        if not found:
            failures.append("selftest: bad diag accepted")

        good_ba = base / "before-after.csv"
        good_ba.write_text(
            ",".join(BEFORE_AFTER_COLUMNS)
            + "\n"
            + ",".join(
                [
                    "a" * 64,
                    "planar_cyl",
                    "corpus/x/y.CATPart",
                    "corner-refit-exceeded",
                    "emitter_refused",
                    "corner-refit-exceeded",
                    "exact_ok",
                    "exact_ok",
                    "",
                    "6",
                    "1",
                    "1",
                    "1",
                    "0.0005",
                    "0.0001",
                    "1",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        found, _ = check_before_after(good_ba)
        # The row count/arithmetic check must reject a one-row file.
        if not found:
            failures.append("selftest: one-row before/after accepted")
    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    print("selftest ok: diag and before/after checks reject corrupt rows")
    return 0


def _print_summary(diag: dict[str, Any], before_after: dict[str, Any]) -> None:
    print(f"diag parts: {diag['parts']}  corner rows: {diag['rows']}")
    print("diag part classes:")
    for key, value in sorted(diag["part_classes"].items()):
        print(f"  {key:24s} {value}")
    print("diag corner classes:")
    for key, value in sorted(diag["corner_classes"].items()):
        print(f"  {key:24s} {value}")
    print("diag first-failure gates:")
    for key, value in sorted(diag["legacy_gates"].items()):
        print(f"  {key:24s} {value}")
    print("diag strata (corner rows):")
    for key, value in sorted(diag["strata"].items()):
        print(f"  {key:24s} {value}")
    print(
        f"before/after: {before_after['rows']} parts, "
        f"{before_after['before_exact']} -> {before_after['after_exact']} "
        f"exact-valid ({before_after['recovered']} recovered)"
    )
    print("pilot cohorts:")
    for key, value in sorted(before_after["cohorts"].items()):
        print(f"  {key:24s} {value}")
    print("after causes:")
    for key, value in sorted(before_after["after_causes"].items()):
        print(f"  {key:24s} {value}")



def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diag", type=Path, default=DIAG)
    parser.add_argument("--before-after", type=Path, default=BEFORE_AFTER)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.selftest:
        return _selftest()
    diag_failures, diag = check_diag(args.diag)
    ba_failures, before_after = check_before_after(args.before_after)
    failures = diag_failures + ba_failures
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    if args.summary:
        _print_summary(diag, before_after)
    print("corner-refit CSVs OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
