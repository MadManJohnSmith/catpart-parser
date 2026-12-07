#!/usr/bin/env python3
"""Hygiene and arithmetic check for the cp-08a cone-support CSVs.

Validates the two committed artifacts of the CONE ticket:

* ``docs/evidence/data/cone-before-after.csv`` — one row per dev part
  whose dyn-27 rejected faces fit a cone (265 parts), with the fitter's
  claimed cone faces, the committed wave-4 before status/cause and the
  post-change emitter/metric outcome;
* ``docs/evidence/data/cone-failure-classes.csv`` — the post-change
  failure classes aggregated over the same rows.

Every number printed by ``--summary`` is a cell or arithmetic over the
committed CSVs; the evidence note quotes the same numbers.

Usage::

    python scripts/triage/check_cone_csvs.py --selftest
    python scripts/triage/check_cone_csvs.py
    python scripts/triage/check_cone_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PER_PART = _REPO_ROOT / "docs/evidence/data/cone-before-after.csv"
DEFAULT_CLASSES = (
    _REPO_ROOT / "docs/evidence/data/cone-failure-classes.csv"
)
DEFAULT_REGRESSION = (
    _REPO_ROOT / "docs/evidence/data/cone-regression-sample.csv"
)

#: The dyn-27 cone population and the subset whose rejected families are
#: only the supplied baseline {plane, cylinder} plus cone.  dyn-27's
#: "95 unlocked alone" includes the 41-part plane/cylinder baseline, so
#: 54 cone-bearing parts are the measurable cone-only stratum.
CONE_POPULATION = 265
CONE_ONLY = 54

PER_PART_COLUMNS = (
    "sha256",
    "ceiling_class",
    "cone_only",
    "cone_faces",
    "families",
    "before_status",
    "before_cause",
    "after_status",
    "after_refusal",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "exact_after",
    "cone_faces_fitted",
    "cone_apex_faces",
    "failure_class",
)
CLASS_COLUMNS = (
    "failure_class",
    "parts",
    "cone_only_parts",
    "note",
)
REGRESSION_COLUMNS = (
    "sha256",
    "stratum",
    "before_status",
    "before_cause",
    "after_status",
    "after_refusal",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "exact_after",
)
REGRESSION_STRATA = (
    "planar_only_exact",
    "planar_cyl_exact_with_cylinders",
)

AFTER_STATUSES = frozenset(
    {"exact_ok", "emitter_refused", "validation_failed", "timeout", "error"}
)
FLAG_COLUMNS = ("rule1_ok", "rule2_ok", "rule3_ok")
_SUCCESS = "exact_ok"


class _CsvError(Exception):
    pass


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            header = list(reader.fieldnames or ())
            rows = list(reader)
    except OSError as exc:
        raise _CsvError(f"{path}: {exc}") from exc
    return header, rows


def _int_cell(
    row: dict[str, str], column: str, label: str, errors: list[str]
) -> int | None:
    raw = (row.get(column) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        errors.append(f"{label}: {column}={raw!r} is not an integer")
        return None
    return value


def _flag_cell(
    row: dict[str, str], column: str, label: str, errors: list[str]
) -> int | None:
    raw = (row.get(column) or "").strip()
    if raw == "":
        return None
    if raw not in {"0", "1"}:
        errors.append(f"{label}: {column}={raw!r} is not 0/1/empty")
        return None
    return int(raw)


def _validate_rows(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: Counter[str] = Counter()
    for position, row in enumerate(rows, start=2):
        sha = (row.get("sha256") or "").strip()
        label = f"line {position}" + (f" ({sha[:12]})" if sha else "")
        if not sha:
            errors.append(f"{label}: empty sha256")
            continue
        seen[sha] += 1
        cone_faces = _int_cell(row, "cone_faces", label, errors)
        if cone_faces is None or cone_faces < 1:
            errors.append(f"{label}: cone_faces must be >= 1")
        families = (row.get("families") or "").split(";")
        if "cone" not in families:
            errors.append(f"{label}: families {row.get('families')!r} lacks cone")
        cone_only = _int_cell(row, "cone_only", label, errors)
        if cone_only not in {0, 1}:
            errors.append(f"{label}: cone_only must be 0/1")
        if (row.get("before_status") or "") != "emitter_refused":
            errors.append(f"{label}: before_status must be emitter_refused")
        if (row.get("before_cause") or "") != "unfitted-faces":
            errors.append(f"{label}: before_cause must be unfitted-faces")
        after_status = (row.get("after_status") or "").strip()
        if after_status not in AFTER_STATUSES:
            errors.append(f"{label}: unknown after_status {after_status!r}")
        exact_after = _int_cell(row, "exact_after", label, errors)
        if exact_after not in {0, 1}:
            errors.append(f"{label}: exact_after must be 0/1")
        elif exact_after != int(after_status == _SUCCESS):
            errors.append(
                f"{label}: exact_after={exact_after} disagrees with "
                f"after_status={after_status!r}"
            )
        refusal = (row.get("after_refusal") or "").strip()
        if after_status == _SUCCESS and refusal:
            errors.append(f"{label}: exact_ok row carries a refusal")
        if after_status != _SUCCESS and not refusal:
            errors.append(f"{label}: non-exact row has no after_refusal")
        flags = {
            column: _flag_cell(row, column, label, errors)
            for column in FLAG_COLUMNS
        }
        if after_status == _SUCCESS:
            if any(flags[column] != 1 for column in FLAG_COLUMNS):
                errors.append(f"{label}: exact_ok must have rule1/2/3 = 1")
        elif after_status == "validation_failed":
            if all(flags[column] == 1 for column in FLAG_COLUMNS):
                errors.append(
                    f"{label}: validation_failed but rule1/2/3 are all 1"
                )
        elif any(flags[column] is not None for column in FLAG_COLUMNS):
            errors.append(
                f"{label}: {after_status} must leave the rule flags empty"
            )
        failure_class = (row.get("failure_class") or "").strip()
        if not failure_class:
            errors.append(f"{label}: empty failure_class")
        elif (failure_class == _SUCCESS) != (after_status == _SUCCESS):
            errors.append(
                f"{label}: failure_class={failure_class!r} disagrees with "
                f"after_status={after_status!r}"
            )
        fitted = _int_cell(row, "cone_faces_fitted", label, errors)
        apex = _int_cell(row, "cone_apex_faces", label, errors)
        if fitted is None or fitted < 0:
            errors.append(f"{label}: cone_faces_fitted must be >= 0")
        if apex is None or apex < 0:
            errors.append(f"{label}: cone_apex_faces must be >= 0")
        if fitted is not None and apex is not None and apex > fitted:
            errors.append(f"{label}: cone_apex_faces exceeds cone_faces_fitted")
    for sha, count in seen.items():
        if count > 1:
            errors.append(f"duplicate sha256 {sha}")
    return errors


def _validate_classes(
    rows: list[dict[str, str]], per_part: list[dict[str, str]]
) -> list[str]:
    errors: list[str] = []
    expected = Counter(
        (row.get("failure_class") or "").strip() for row in per_part
    )
    expected_cone_only = Counter(
        (row.get("failure_class") or "").strip()
        for row in per_part
        if (row.get("cone_only") or "").strip() == "1"
    )
    seen: set[str] = set()
    totals: Counter[str] = Counter()
    cone_only_totals: Counter[str] = Counter()
    for position, row in enumerate(rows, start=2):
        name = (row.get("failure_class") or "").strip()
        if not name:
            errors.append(f"classes line {position}: empty failure_class")
            continue
        if name in seen:
            errors.append(f"classes line {position}: duplicate {name!r}")
        seen.add(name)
        parts = _int_cell(row, "parts", f"classes line {position}", errors)
        cone_only = _int_cell(
            row, "cone_only_parts", f"classes line {position}", errors
        )
        if parts is None or parts < 1:
            errors.append(f"classes line {position}: parts must be >= 1")
        elif cone_only is None or cone_only < 0 or cone_only > parts:
            errors.append(
                f"classes line {position}: cone_only_parts must be 0..parts"
            )
        else:
            totals[name] += parts
            cone_only_totals[name] += cone_only
        if not (row.get("note") or "").strip():
            errors.append(f"classes line {position}: empty note")
    if set(totals) != set(expected):
        errors.append(
            "classes/parts failure classes differ: "
            f"missing={sorted(set(expected) - set(totals))} "
            f"extra={sorted(set(totals) - set(expected))}"
        )
    for name, count in expected.items():
        if totals.get(name) != count:
            errors.append(
                f"class {name!r}: parts={totals.get(name)} want {count}"
            )
        if cone_only_totals.get(name, 0) != expected_cone_only.get(name, 0):
            errors.append(
                f"class {name!r}: cone_only_parts="
                f"{cone_only_totals.get(name, 0)} want "
                f"{expected_cone_only.get(name, 0)}"
            )
    return errors


def _validate_regression(
    rows: list[dict[str, str]], *, expected_parts: int, expected_stratum: int
) -> list[str]:
    errors: list[str] = []
    if len(rows) != expected_parts:
        errors.append(f"regression rows={len(rows)} want {expected_parts}")
    counts: Counter[str] = Counter()
    seen: Counter[str] = Counter()
    for position, row in enumerate(rows, start=2):
        sha = (row.get("sha256") or "").strip()
        label = f"regression line {position}" + (
            f" ({sha[:12]})" if sha else ""
        )
        if not sha:
            errors.append(f"{label}: empty sha256")
            continue
        seen[sha] += 1
        stratum = (row.get("stratum") or "").strip()
        if stratum not in REGRESSION_STRATA:
            errors.append(f"{label}: unknown stratum {stratum!r}")
        counts[stratum] += 1
        if (row.get("before_status") or "") != "exact_ok":
            errors.append(f"{label}: before_status must be exact_ok")
        if (row.get("after_status") or "") != "exact_ok":
            errors.append(f"{label}: after_status must be exact_ok")
        if (row.get("after_refusal") or "").strip():
            errors.append(f"{label}: exact_ok row carries a refusal")
        if (row.get("exact_after") or "") != "1":
            errors.append(f"{label}: exact_after must be 1")
        for column in FLAG_COLUMNS:
            if (row.get(column) or "") != "1":
                errors.append(f"{label}: {column} must be 1")
    for sha, count in seen.items():
        if count > 1:
            errors.append(f"duplicate regression sha256 {sha}")
    for stratum in REGRESSION_STRATA:
        if counts.get(stratum, 0) != expected_stratum:
            errors.append(
                f"regression stratum {stratum!r}: rows="
                f"{counts.get(stratum, 0)} want {expected_stratum}"
            )
    return errors


def check(
    per_part_path: Path = DEFAULT_PER_PART,
    classes_path: Path = DEFAULT_CLASSES,
    regression_path: Path = DEFAULT_REGRESSION,
    *,
    expected_parts: int = CONE_POPULATION,
    expected_cone_only: int = CONE_ONLY,
    expected_regression: int = 80,
    expected_stratum: int = 40,
) -> list[str]:
    """Return the validation errors for the three committed CSVs."""
    errors: list[str] = []
    try:
        header, per_part = _read_csv(per_part_path)
        class_header, classes = _read_csv(classes_path)
        regression_header, regression = _read_csv(regression_path)
    except _CsvError as exc:
        return [str(exc)]
    if tuple(header) != PER_PART_COLUMNS:
        errors.append(
            f"{per_part_path.name}: header {header!r} != {list(PER_PART_COLUMNS)!r}"
        )
    if tuple(class_header) != CLASS_COLUMNS:
        errors.append(
            f"{classes_path.name}: header {class_header!r} != "
            f"{list(CLASS_COLUMNS)!r}"
        )
    if tuple(regression_header) != REGRESSION_COLUMNS:
        errors.append(
            f"{regression_path.name}: header {regression_header!r} != "
            f"{list(REGRESSION_COLUMNS)!r}"
        )
    if len(per_part) != expected_parts:
        errors.append(
            f"per-part rows={len(per_part)} want {expected_parts}"
        )
    cone_only = sum(
        1 for row in per_part if (row.get("cone_only") or "").strip() == "1"
    )
    if cone_only != expected_cone_only:
        errors.append(f"cone_only rows={cone_only} want {expected_cone_only}")
    errors.extend(_validate_rows(per_part))
    errors.extend(
        _validate_regression(
            regression,
            expected_parts=expected_regression,
            expected_stratum=expected_stratum,
        )
    )
    if not errors:
        errors.extend(_validate_classes(classes, per_part))
    return errors


def summary(
    per_part_path: Path = DEFAULT_PER_PART,
    classes_path: Path = DEFAULT_CLASSES,
    regression_path: Path = DEFAULT_REGRESSION,
) -> dict[str, object]:
    """Headline counts, computed from the CSV cells only."""
    _header, rows = _read_csv(per_part_path)
    _class_header, classes = _read_csv(classes_path)
    _regression_header, regression = _read_csv(regression_path)
    exact = sum(
        1 for row in rows if (row.get("exact_after") or "").strip() == "1"
    )
    cone_only_exact = sum(
        1
        for row in rows
        if (row.get("cone_only") or "").strip() == "1"
        and (row.get("exact_after") or "").strip() == "1"
    )
    fitted_parts = sum(
        1
        for row in rows
        if int((row.get("cone_faces_fitted") or "0").strip() or 0) > 0
    )
    fitted_faces = sum(
        int((row.get("cone_faces_fitted") or "0").strip() or 0)
        for row in rows
    )
    return {
        "parts": len(rows),
        "cone_only": sum(
            1 for row in rows if (row.get("cone_only") or "").strip() == "1"
        ),
        "before_exact": sum(
            1
            for row in rows
            if (row.get("before_status") or "").strip() == _SUCCESS
        ),
        "after_exact": exact,
        "cone_only_after_exact": cone_only_exact,
        "cone_fit_parts": fitted_parts,
        "cone_fit_faces": fitted_faces,
        "classes": [
            {
                "failure_class": row["failure_class"],
                "parts": int(row["parts"]),
                "cone_only_parts": int(row["cone_only_parts"]),
            }
            for row in classes
        ],
        "regression_parts": len(regression),
        "regressions": sum(
            1
            for row in regression
            if (row.get("exact_after") or "").strip() != "1"
        ),
    }


def _selftest() -> int:
    good_rows = [
        {
            "sha256": "a" * 64,
            "ceiling_class": "unfit_other",
            "cone_only": "1",
            "cone_faces": "2",
            "families": "cone;torus",
            "before_status": "emitter_refused",
            "before_cause": "unfitted-faces",
            "after_status": "exact_ok",
            "after_refusal": "",
            "rule1_ok": "1",
            "rule2_ok": "1",
            "rule3_ok": "1",
            "exact_after": "1",
            "cone_faces_fitted": "2",
            "cone_apex_faces": "0",
            "failure_class": "exact_ok",
        },
        {
            "sha256": "b" * 64,
            "ceiling_class": "unfit_with_bspline_bytes",
            "cone_only": "0",
            "cone_faces": "3",
            "families": "cone;bspline",
            "before_status": "emitter_refused",
            "before_cause": "unfitted-faces",
            "after_status": "emitter_refused",
            "after_refusal": "unfitted-faces",
            "rule1_ok": "",
            "rule2_ok": "",
            "rule3_ok": "",
            "exact_after": "0",
            "cone_faces_fitted": "1",
            "cone_apex_faces": "0",
            "failure_class": "unfitted-faces",
        },
    ]
    good_classes = [
        {
            "failure_class": "exact_ok",
            "parts": "1",
            "cone_only_parts": "1",
            "note": "emitted and metric-clean",
        },
        {
            "failure_class": "unfitted-faces",
            "parts": "1",
            "cone_only_parts": "0",
            "note": "some face family is still unfitted",
        },
    ]
    good_regression = [
        {
            "sha256": "c" * 64,
            "stratum": "planar_only_exact",
            "before_status": "exact_ok",
            "before_cause": "exact_ok",
            "after_status": "exact_ok",
            "after_refusal": "",
            "rule1_ok": "1",
            "rule2_ok": "1",
            "rule3_ok": "1",
            "exact_after": "1",
        },
        {
            "sha256": "d" * 64,
            "stratum": "planar_cyl_exact_with_cylinders",
            "before_status": "exact_ok",
            "before_cause": "exact_ok",
            "after_status": "exact_ok",
            "after_refusal": "",
            "rule1_ok": "1",
            "rule2_ok": "1",
            "rule3_ok": "1",
            "exact_after": "1",
        },
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        per_part = root / "cone-before-after.csv"
        classes = root / "cone-failure-classes.csv"
        regression = root / "cone-regression-sample.csv"
        with per_part.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=PER_PART_COLUMNS)
            writer.writeheader()
            writer.writerows(good_rows)
        with classes.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CLASS_COLUMNS)
            writer.writeheader()
            writer.writerows(good_classes)
        with regression.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=REGRESSION_COLUMNS)
            writer.writeheader()
            writer.writerows(good_regression)
        errors = check(
            per_part,
            classes,
            regression,
            expected_parts=2,
            expected_cone_only=1,
            expected_regression=2,
            expected_stratum=1,
        )
        if errors:
            print(f"selftest FAIL: good fixture rejected: {errors}", file=sys.stderr)
            return 1
        bad = [dict(row) for row in good_rows]
        bad[0]["rule2_ok"] = "0"
        with per_part.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=PER_PART_COLUMNS)
            writer.writeheader()
            writer.writerows(bad)
        errors = check(
            per_part,
            classes,
            regression,
            expected_parts=2,
            expected_cone_only=1,
            expected_regression=2,
            expected_stratum=1,
        )
        if not errors:
            print("selftest FAIL: corrupted rule flag accepted", file=sys.stderr)
            return 1
    print("selftest OK: fixture arithmetic and one corruption are detected")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--per-part", type=Path, default=DEFAULT_PER_PART, help="per-part CSV"
    )
    parser.add_argument(
        "--classes", type=Path, default=DEFAULT_CLASSES, help="failure classes CSV"
    )
    parser.add_argument(
        "--regression",
        type=Path,
        default=DEFAULT_REGRESSION,
        help="previously-exact regression sample CSV",
    )
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    errors = check(args.per_part, args.classes, args.regression)
    if errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 1
    if args.summary:
        data = summary(args.per_part, args.classes, args.regression)
        print(
            f"cone parts: {data['parts']} (cone-only {data['cone_only']}); "
            f"before exact {data['before_exact']} -> after exact "
            f"{data['after_exact']} (cone-only {data['cone_only_after_exact']})"
        )
        print(
            f"fit: {data['cone_fit_parts']} parts / "
            f"{data['cone_fit_faces']} faces claimed a cone"
        )
        for entry in data["classes"]:
            print(
                f"{entry['failure_class']:<24} {entry['parts']:>4} parts "
                f"({entry['cone_only_parts']} cone-only)"
            )
        print(
            f"regression sample: {data['regression_parts']} parts, "
            f"{data['regressions']} regressions"
        )
    else:
        print("cone CSVs OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
