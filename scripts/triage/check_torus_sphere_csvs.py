#!/usr/bin/env python3
"""Hygiene and arithmetic check for the cp-08b torus/sphere CSVs.

Validates the committed artifacts of the TORUS+SPHERE ticket:

* ``docs/evidence/data/torus-sphere-before-after.csv`` — one row per dev
  part whose dyn-27 rejected faces fit a torus and/or a sphere, with the
  dyn-27 family counts, the cp-08a baseline outcome and the post-change
  emitter/metric outcome;
* ``docs/evidence/data/torus-sphere-failure-classes.csv`` — the
  post-change failure classes aggregated over the same rows;
* ``docs/evidence/data/torus-sphere-regression-sample.csv`` — the
  80-part previously-exact regression sample stratified across the
  planar-only, planar+cylinder and cone-exact families.

Every number printed by ``--summary`` is a cell or arithmetic over the
committed CSVs; the evidence note quotes the same numbers.

Usage::

    python scripts/triage/check_torus_sphere_csvs.py --selftest
    python scripts/triage/check_torus_sphere_csvs.py
    python scripts/triage/check_torus_sphere_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PER_PART = _REPO_ROOT / "docs/evidence/data/torus-sphere-before-after.csv"
DEFAULT_CLASSES = (
    _REPO_ROOT / "docs/evidence/data/torus-sphere-failure-classes.csv"
)
DEFAULT_REGRESSION = (
    _REPO_ROOT / "docs/evidence/data/torus-sphere-regression-sample.csv"
)

#: dyn-27 dev parts whose rejected families include torus or sphere and
#: that were not already exact in the wave-4 run.
POPULATION = 256
REGRESSION_PARTS = 80

PER_PART_COLUMNS = (
    "sha256",
    "ceiling_class",
    "families",
    "touches_torus",
    "touches_sphere",
    "torus_faces",
    "sphere_faces",
    "before_status",
    "before_cause",
    "after_status",
    "after_refusal",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "exact_after",
    "failure_class",
)
CLASS_COLUMNS = (
    "failure_class",
    "parts",
    "torus_parts",
    "sphere_parts",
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
    "planar_cyl_exact",
    "cone_exact",
)

AFTER_STATUSES = frozenset(
    {"exact_ok", "emitter_refused", "validation_failed", "timeout", "error"}
)
BEFORE_STATUSES = frozenset(
    {"exact_ok", "emitter_refused", "validation_failed"}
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


def _classify_failure(row: dict[str, str]) -> str:
    """The failure class implied by one after row's status and flags."""
    status = (row.get("after_status") or "").strip()
    if status == _SUCCESS:
        return "exact_ok"
    if status == "emitter_refused":
        return (row.get("after_refusal") or "emitter_refused").strip()
    if status == "validation_failed":
        if (row.get("rule1_ok") or "").strip() == "0":
            return "rule1"
        if (row.get("rule2_ok") or "").strip() == "0":
            return "rule2"
        if (row.get("rule3_ok") or "").strip() == "0":
            return "rule3"
        return "validation_failed"
    if status == "timeout":
        return "timeout"
    return "error"


def _check_header(
    header: list[str], expected: tuple[str, ...], label: str, errors: list[str]
) -> None:
    if tuple(header) != expected:
        errors.append(
            f"{label}: header {tuple(header)!r} != expected {expected!r}"
        )


def check(
    per_part: Path,
    classes: Path,
    regression: Path,
    *,
    expected_parts: int = POPULATION,
    expected_regression: int = REGRESSION_PARTS,
) -> list[str]:
    errors: list[str] = []
    try:
        per_header, rows = _read_csv(per_part)
        class_header, class_rows = _read_csv(classes)
        reg_header, reg_rows = _read_csv(regression)
    except _CsvError as exc:
        return [str(exc)]
    _check_header(per_header, PER_PART_COLUMNS, str(per_part), errors)
    _check_header(class_header, CLASS_COLUMNS, str(classes), errors)
    _check_header(reg_header, REGRESSION_COLUMNS, str(regression), errors)
    if errors:
        return errors
    if len(rows) != expected_parts:
        errors.append(f"parts: {len(rows)} != expected {expected_parts}")
    if len(reg_rows) != expected_regression:
        errors.append(
            f"regression parts: {len(reg_rows)} != expected "
            f"{expected_regression}"
        )

    seen: set[str] = set()
    after_exact = 0
    class_members = Counter()
    class_torus_members = Counter()
    class_sphere_members = Counter()
    for line, row in enumerate(rows, start=2):
        label = f"{per_part.name}:{line}"
        sha = (row.get("sha256") or "").strip()
        if len(sha) != 64 or any(
            character not in "0123456789abcdef" for character in sha
        ):
            errors.append(f"{label}: sha256={sha!r} is not 64 lowercase hex")
        if sha in seen:
            errors.append(f"{label}: duplicate sha256 {sha}")
        seen.add(sha)
        families = {
            family.strip()
            for family in (row.get("families") or "").split(";")
            if family.strip()
        }
        if not ({"torus", "sphere"} & families):
            errors.append(f"{label}: families={sorted(families)!r} has no torus/sphere")
        touches_torus = _int_cell(row, "touches_torus", label, errors)
        touches_sphere = _int_cell(row, "touches_sphere", label, errors)
        if touches_torus not in {0, 1} or touches_sphere not in {0, 1}:
            errors.append(f"{label}: touch flags must be 0/1")
        if touches_torus is not None and touches_torus != int("torus" in families):
            errors.append(f"{label}: touches_torus disagrees with families")
        if touches_sphere is not None and touches_sphere != int("sphere" in families):
            errors.append(f"{label}: touches_sphere disagrees with families")
        torus_faces = _int_cell(row, "torus_faces", label, errors)
        sphere_faces = _int_cell(row, "sphere_faces", label, errors)
        if torus_faces is not None and torus_faces < 0:
            errors.append(f"{label}: torus_faces is negative")
        if sphere_faces is not None and sphere_faces < 0:
            errors.append(f"{label}: sphere_faces is negative")
        if touches_torus == 0 and torus_faces:
            errors.append(f"{label}: torus_faces > 0 without a torus family")
        if touches_sphere == 0 and sphere_faces:
            errors.append(f"{label}: sphere_faces > 0 without a sphere family")
        before = (row.get("before_status") or "").strip()
        after = (row.get("after_status") or "").strip()
        if before not in BEFORE_STATUSES:
            errors.append(f"{label}: before_status={before!r} invalid")
        if after not in AFTER_STATUSES:
            errors.append(f"{label}: after_status={after!r} invalid")
        flags = {
            column: (row.get(column) or "").strip()
            for column in FLAG_COLUMNS
        }
        if any(value not in {"", "0", "1"} for value in flags.values()):
            errors.append(f"{label}: rule flags must be empty/0/1")
        exact = _int_cell(row, "exact_after", label, errors)
        if exact is not None and exact not in {0, 1}:
            errors.append(f"{label}: exact_after must be 0/1")
        if exact == 1:
            after_exact += 1
            if after != _SUCCESS:
                errors.append(f"{label}: exact_after=1 with after_status={after!r}")
            if any(flags[column] != "1" for column in FLAG_COLUMNS):
                errors.append(f"{label}: exact_after=1 without all rule flags")
        else:
            if after == _SUCCESS:
                errors.append(f"{label}: exact_after=0 with after_status=exact_ok")
            if (row.get("rule1_ok") or "").strip() == "1" and after == _SUCCESS:
                errors.append(f"{label}: exact_after=0 but rule1_ok=1")
        failure_class = (row.get("failure_class") or "").strip()
        if not failure_class:
            errors.append(f"{label}: empty failure_class")
        class_members[failure_class] += 1
        if touches_torus == 1:
            class_torus_members[failure_class] += 1
        if touches_sphere == 1:
            class_sphere_members[failure_class] += 1
        implied = _classify_failure(row)
        if failure_class != implied:
            errors.append(
                f"{label}: failure_class={failure_class!r} != implied {implied!r}"
            )

    class_seen: set[str] = set()
    class_total = 0
    class_exact = None
    for line, row in enumerate(class_rows, start=2):
        label = f"{classes.name}:{line}"
        name = (row.get("failure_class") or "").strip()
        if not name:
            errors.append(f"{label}: empty failure_class")
        if name in class_seen:
            errors.append(f"{label}: duplicate failure_class {name!r}")
        class_seen.add(name)
        parts = _int_cell(row, "parts", label, errors)
        if parts is None:
            continue
        if parts < 0:
            errors.append(f"{label}: parts is negative")
        class_total += parts
        if name == _SUCCESS:
            class_exact = parts
        members = class_members.get(name)
        if members is None:
            errors.append(f"{label}: failure class {name!r} has no member rows")
        elif members != parts:
            errors.append(
                f"{label}: parts={parts} != {members} member rows"
            )
        torus_parts = _int_cell(row, "torus_parts", label, errors)
        sphere_parts = _int_cell(row, "sphere_parts", label, errors)
        if torus_parts is not None and parts is not None and torus_parts > parts:
            errors.append(f"{label}: torus_parts > parts")
        if sphere_parts is not None and parts is not None and sphere_parts > parts:
            errors.append(f"{label}: sphere_parts > parts")
        if torus_parts is not None:
            expected_torus = class_torus_members.get(name, 0)
            if torus_parts != expected_torus:
                errors.append(
                    f"{label}: torus_parts={torus_parts} != "
                    f"{expected_torus} member rows"
                )
        if sphere_parts is not None:
            expected_sphere = class_sphere_members.get(name, 0)
            if sphere_parts != expected_sphere:
                errors.append(
                    f"{label}: sphere_parts={sphere_parts} != "
                    f"{expected_sphere} member rows"
                )
    if class_total != expected_parts:
        errors.append(
            f"failure classes: {class_total} != expected {expected_parts}"
        )
    if class_exact != after_exact:
        errors.append(
            f"failure classes: exact_ok={class_exact} != exact_after={after_exact}"
        )
    for name, members in class_members.items():
        if name not in class_seen:
            errors.append(f"failure classes: missing class {name!r} ({members} rows)")

    reg_seen: set[str] = set()
    reg_exact = 0
    for line, row in enumerate(reg_rows, start=2):
        label = f"{regression.name}:{line}"
        sha = (row.get("sha256") or "").strip()
        if len(sha) != 64 or any(
            character not in "0123456789abcdef" for character in sha
        ):
            errors.append(f"{label}: sha256={sha!r} is not 64 lowercase hex")
        if sha in reg_seen:
            errors.append(f"{label}: duplicate sha256 {sha}")
        reg_seen.add(sha)
        stratum = (row.get("stratum") or "").strip()
        if stratum not in REGRESSION_STRATA:
            errors.append(f"{label}: stratum={stratum!r} invalid")
        before = (row.get("before_status") or "").strip()
        if before != _SUCCESS:
            errors.append(f"{label}: regression part was not exact before")
        exact = _int_cell(row, "exact_after", label, errors)
        if exact == 1:
            reg_exact += 1
        elif exact == 0:
            if (row.get("after_status") or "").strip() == _SUCCESS:
                errors.append(f"{label}: after_status=exact_ok but exact_after=0")
        elif exact is not None:
            errors.append(f"{label}: exact_after must be 0/1")
    if reg_exact != len(reg_rows):
        errors.append(
            f"regressions: {len(reg_rows) - reg_exact} of {len(reg_rows)} "
            "previously-exact parts are no longer exact"
        )
    return errors


def summary(
    per_part: Path, classes: Path, regression: Path
) -> dict[str, object]:
    _header, rows = _read_csv(per_part)
    _class_header, class_rows = _read_csv(classes)
    _reg_header, reg_rows = _read_csv(regression)
    return {
        "parts": len(rows),
        "before_exact": sum(
            1
            for row in rows
            if (row.get("before_status") or "").strip() == _SUCCESS
        ),
        "after_exact": sum(
            1 for row in rows if (row.get("exact_after") or "").strip() == "1"
        ),
        "torus_parts": sum(
            1 for row in rows if (row.get("touches_torus") or "").strip() == "1"
        ),
        "sphere_parts": sum(
            1 for row in rows if (row.get("touches_sphere") or "").strip() == "1"
        ),
        "classes": [
            {
                "failure_class": row["failure_class"],
                "parts": int(row["parts"]),
                "torus_parts": int(row["torus_parts"]),
                "sphere_parts": int(row["sphere_parts"]),
            }
            for row in class_rows
        ],
        "regression_parts": len(reg_rows),
        "regressions": sum(
            1
            for row in reg_rows
            if (row.get("exact_after") or "").strip() != "1"
        ),
    }


def _write_fixture(root: Path, rows, class_rows, reg_rows) -> tuple[Path, Path, Path]:
    per_part = root / "torus-sphere-before-after.csv"
    classes = root / "torus-sphere-failure-classes.csv"
    regression = root / "torus-sphere-regression-sample.csv"
    with per_part.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=PER_PART_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    with classes.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CLASS_COLUMNS)
        writer.writeheader()
        writer.writerows(class_rows)
    with regression.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REGRESSION_COLUMNS)
        writer.writeheader()
        writer.writerows(reg_rows)
    return per_part, classes, regression


def _selftest() -> int:
    good_rows = [
        {
            "sha256": "a" * 64,
            "ceiling_class": "unfit_other",
            "families": "torus;sphere",
            "touches_torus": "1",
            "touches_sphere": "1",
            "torus_faces": "2",
            "sphere_faces": "1",
            "before_status": "emitter_refused",
            "before_cause": "unfitted-faces",
            "after_status": "exact_ok",
            "after_refusal": "",
            "rule1_ok": "1",
            "rule2_ok": "1",
            "rule3_ok": "1",
            "exact_after": "1",
            "failure_class": "exact_ok",
        },
        {
            "sha256": "b" * 64,
            "ceiling_class": "unfit_with_bspline_bytes",
            "families": "torus;bspline",
            "touches_torus": "1",
            "touches_sphere": "0",
            "torus_faces": "3",
            "sphere_faces": "0",
            "before_status": "emitter_refused",
            "before_cause": "unfitted-faces",
            "after_status": "emitter_refused",
            "after_refusal": "unfitted-faces",
            "rule1_ok": "",
            "rule2_ok": "",
            "rule3_ok": "",
            "exact_after": "0",
            "failure_class": "unfitted-faces",
        },
    ]
    good_classes = [
        {
            "failure_class": "exact_ok",
            "parts": "1",
            "torus_parts": "1",
            "sphere_parts": "1",
            "note": "emitted and metric-clean",
        },
        {
            "failure_class": "unfitted-faces",
            "parts": "1",
            "torus_parts": "1",
            "sphere_parts": "0",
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
            "stratum": "cone_exact",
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
        per_part, classes, regression = _write_fixture(
            root, good_rows, good_classes, good_regression
        )
        errors = check(
            per_part,
            classes,
            regression,
            expected_parts=2,
            expected_regression=2,
        )
        if errors:
            print(f"selftest FAIL: good fixture rejected: {errors}", file=sys.stderr)
            return 1
        bad = [dict(row) for row in good_rows]
        bad[0]["exact_after"] = "0"
        per_part, classes, regression = _write_fixture(
            root, bad, good_classes, good_regression
        )
        errors = check(
            per_part,
            classes,
            regression,
            expected_parts=2,
            expected_regression=2,
        )
        if not errors:
            print("selftest FAIL: inconsistent exact flag accepted", file=sys.stderr)
            return 1
        bad_reg = [dict(row) for row in good_regression]
        bad_reg[0]["exact_after"] = "0"
        per_part, classes, regression = _write_fixture(
            root, good_rows, good_classes, bad_reg
        )
        errors = check(
            per_part,
            classes,
            regression,
            expected_parts=2,
            expected_regression=2,
        )
        if not errors:
            print("selftest FAIL: regression accepted", file=sys.stderr)
            return 1
    print("selftest OK: fixture arithmetic, class totals and a regression are checked")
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
            f"torus/sphere parts: {data['parts']} "
            f"(torus {data['torus_parts']}, sphere {data['sphere_parts']}); "
            f"before exact {data['before_exact']} -> after exact "
            f"{data['after_exact']}"
        )
        for entry in data["classes"]:
            print(
                f"{entry['failure_class']:<28} {entry['parts']:>4} parts "
                f"(torus {entry['torus_parts']}, sphere {entry['sphere_parts']})"
            )
        print(
            f"regression sample: {data['regression_parts']} parts, "
            f"{data['regressions']} regressions"
        )
    else:
        print("torus/sphere CSVs OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
