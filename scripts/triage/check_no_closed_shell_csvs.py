#!/usr/bin/env python3
"""Hygiene and arithmetic check for the dyn-28 no-closed-shell CSVs.

Validates the three committed artifacts:

* ``docs/evidence/data/no-closed-shell-diag.csv`` — one diagnosis row per
  ``no_closed_shell`` part (dev + TR-1700);
* ``docs/evidence/data/no-closed-shell-classes.csv`` — class counts and
  the measured closable fractions;
* ``docs/evidence/data/no-closed-shell-before-after.csv`` — the
  closure-off/closure-on exact STEP status for every re-run part,
  including the 60-part previously-exact regression sample.

Every number printed by ``--summary`` is a cell or arithmetic over the
committed CSVs; the evidence note quotes the same numbers.

Usage::

    python scripts/triage/check_no_closed_shell_csvs.py --selftest
    python scripts/triage/check_no_closed_shell_csvs.py
    python scripts/triage/check_no_closed_shell_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Iterable

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIAG = _REPO_ROOT / "docs/evidence/data/no-closed-shell-diag.csv"
DEFAULT_CLASSES = _REPO_ROOT / "docs/evidence/data/no-closed-shell-classes.csv"
DEFAULT_BEFORE_AFTER = (
    _REPO_ROOT / "docs/evidence/data/no-closed-shell-before-after.csv"
)

DIAG_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "root_cause_class",
    "n_vertices",
    "n_triangles",
    "n_groups",
    "group_triangle_loss",
    "n_components",
    "closed_components_before",
    "open_components",
    "non_manifold_edges",
    "boundary_edges",
    "boundary_length_mm",
    "boundary_loops",
    "planar_loops",
    "nonplanar_loops",
    "duplicate_boundary_vertices_exact",
    "duplicate_boundary_vertices_tol",
    "t_junctions",
    "unoriented_components",
    "orientation_closable",
    "weld_closable",
    "weld_boundary_reduction",
    "t_junction_closable",
    "planar_cap_closable",
    "planar_caps",
    "closed_after",
    "closable",
    "steps",
    "refused",
)
CLASS_COLUMNS = (
    "root_cause_class",
    "count",
    "dev_count",
    "tr1700_count",
    "fraction_of_population",
    "orientation_closable",
    "orientation_closable_fraction",
    "weld_closable",
    "weld_closable_fraction",
    "t_junction_closable",
    "t_junction_closable_fraction",
    "planar_cap_closable",
    "planar_cap_closable_fraction",
    "full_pipeline_closable",
    "full_pipeline_closable_fraction",
)
BEFORE_AFTER_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "cohort",
    "previously_exact",
    "before_status",
    "before_refusal",
    "after_status",
    "after_refusal",
    "changed",
    "gained",
    "regressed",
)

CLASSES = frozenset(
    {
        "decode-failed",
        "decoder-empty-mesh",
        "decoder-face-group-loss",
        "non-manifold",
        "closed-not-oriented",
        "weldable-crack",
        "t-junction",
        "planar-cap-hole",
        "sheet-body-not-solid",
        "open-nonplanar",
    }
)
STATUSES = frozenset(
    {"exact_ok", "emitter_refused", "validation_failed", "error", "missing"}
)
REGRESSION_SAMPLE = 60
STEP_TOKENS = frozenset({"orient", "weld", "t-junction", "planar-cap"})

_CLOSABLE_FIELDS = (
    "orientation_closable",
    "weld_closable",
    "t_junction_closable",
    "planar_cap_closable",
    "closable",
)
_ZERO_ONE_FIELDS = ("previously_exact", "changed", "gained", "regressed")


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        return list(reader.fieldnames or ()), rows


def _int(value: str, label: str, failures: list[str]) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: not an integer: {value!r}")
        return None


def _float(value: str, label: str, failures: list[str]) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: not a number: {value!r}")
        return None


def check_diag(
    path: Path = DEFAULT_DIAG,
) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(DIAG_COLUMNS):
        failures.append(f"diag header mismatch: {header}")
        return failures, {}
    if not rows:
        failures.append("diag has no rows")
        return failures, {}
    seen: set[tuple[str, str]] = set()
    by_class: Counter[str] = Counter()
    by_source: Counter[str] = Counter()
    closable_by_class: Counter[str] = Counter()
    for index, row in enumerate(rows, start=2):
        label = f"diag line {index}"
        source = row["source"]
        if source not in ("dev", "tr1700"):
            failures.append(f"{label}: bad source {source!r}")
        part_id = row["part_id"]
        if not part_id:
            failures.append(f"{label}: empty part_id")
        if (source, part_id) in seen:
            failures.append(f"{label}: duplicate part {source}/{part_id}")
        seen.add((source, part_id))
        class_name = row["root_cause_class"]
        if class_name not in CLASSES:
            failures.append(f"{label}: unknown class {class_name!r}")
        by_class[class_name] += 1
        by_source[source] += 1
        for field in (
            "n_vertices",
            "n_triangles",
            "n_groups",
            "group_triangle_loss",
            "n_components",
            "closed_components_before",
            "open_components",
            "non_manifold_edges",
            "boundary_edges",
            "boundary_loops",
            "planar_loops",
            "nonplanar_loops",
            "duplicate_boundary_vertices_exact",
            "duplicate_boundary_vertices_tol",
            "t_junctions",
            "unoriented_components",
            "weld_boundary_reduction",
            "planar_caps",
            "closed_after",
        ):
            value = _int(row[field], f"{label}.{field}", failures)
            if value is not None and value < 0:
                failures.append(f"{label}.{field}: negative ({value})")
        for field in _CLOSABLE_FIELDS:
            value = _int(row[field], f"{label}.{field}", failures)
            if value not in (None, 0, 1):
                failures.append(f"{label}.{field}: expected 0/1, got {value}")
        _float(row["boundary_length_mm"], f"{label}.boundary_length_mm", failures)
        planar = _int(row["planar_loops"], f"{label}.planar_loops", failures)
        nonplanar = _int(
            row["nonplanar_loops"], f"{label}.nonplanar_loops", failures
        )
        loops = _int(row["boundary_loops"], f"{label}.boundary_loops", failures)
        if None not in (planar, nonplanar, loops) and planar + nonplanar != loops:
            failures.append(
                f"{label}: planar_loops + nonplanar_loops != boundary_loops"
            )
        if row["closable"] == "1" and row["closed_after"] == "0":
            failures.append(f"{label}: closable=1 but closed_after=0")
        if row["closable"] == "1":
            closable_by_class[class_name] += 1
        steps = [token for token in row["steps"].split("+") if token]
        unknown = set(steps) - STEP_TOKENS
        if unknown:
            failures.append(f"{label}: unknown steps {sorted(unknown)}")
    summary = {
        "rows": len(rows),
        "by_source": dict(sorted(by_source.items())),
        "by_class": dict(sorted(by_class.items())),
        "closable_by_class": dict(sorted(closable_by_class.items())),
        "closable": sum(closable_by_class.values()),
    }
    return failures, summary


def check_classes(
    path: Path = DEFAULT_CLASSES,
    diag_rows: list[dict[str, str]] | None = None,
) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(CLASS_COLUMNS):
        failures.append(f"classes header mismatch: {header}")
        return failures, {}
    if diag_rows is None:
        _, diag_rows = _read(DEFAULT_DIAG)
    total = len(diag_rows)
    expected_counts = Counter(row["root_cause_class"] for row in diag_rows)
    expected_dev = Counter(
        row["root_cause_class"] for row in diag_rows if row["source"] == "dev"
    )
    expected_tr = Counter(
        row["root_cause_class"] for row in diag_rows if row["source"] == "tr1700"
    )
    expected_closable = Counter(
        row["root_cause_class"] for row in diag_rows if row["closable"] == "1"
    )
    seen: set[str] = set()
    found_counts: Counter[str] = Counter()
    for index, row in enumerate(rows, start=2):
        label = f"classes line {index}"
        class_name = row["root_cause_class"]
        if class_name not in CLASSES:
            failures.append(f"{label}: unknown class {class_name!r}")
        if class_name in seen:
            failures.append(f"{label}: duplicate class {class_name!r}")
        seen.add(class_name)
        count = _int(row["count"], f"{label}.count", failures)
        dev = _int(row["dev_count"], f"{label}.dev_count", failures)
        tr = _int(row["tr1700_count"], f"{label}.tr1700_count", failures)
        if None not in (count, dev, tr) and dev + tr != count:
            failures.append(f"{label}: dev_count + tr1700_count != count")
        if count is not None:
            found_counts[class_name] = count
            if count != expected_counts.get(class_name, 0):
                failures.append(
                    f"{label}: count {count} != diag {expected_counts.get(class_name, 0)}"
                )
        if dev is not None and dev != expected_dev.get(class_name, 0):
            failures.append(f"{label}: dev_count mismatch")
        if tr is not None and tr != expected_tr.get(class_name, 0):
            failures.append(f"{label}: tr1700_count mismatch")
        fraction = _float(
            row["fraction_of_population"], f"{label}.fraction", failures
        )
        if fraction is not None and total:
            expected = count / total if count is not None else 0.0
            if abs(fraction - expected) > 1e-6:
                failures.append(f"{label}: population fraction mismatch")
        for closable_field, fraction_field in (
            ("orientation_closable", "orientation_closable_fraction"),
            ("weld_closable", "weld_closable_fraction"),
            ("t_junction_closable", "t_junction_closable_fraction"),
            ("planar_cap_closable", "planar_cap_closable_fraction"),
            ("full_pipeline_closable", "full_pipeline_closable_fraction"),
        ):
            closable = _int(row[closable_field], f"{label}.{closable_field}", failures)
            value = _float(row[fraction_field], f"{label}.{fraction_field}", failures)
            if closable is not None and count is not None:
                if closable > count:
                    failures.append(f"{label}.{closable_field}: > count")
                expected = closable / count if count else 0.0
                if value is not None and abs(value - expected) > 1e-6:
                    failures.append(f"{label}.{fraction_field}: mismatch")
        if class_name == "decode-failed":
            if row["full_pipeline_closable"] not in ("0", ""):
                failures.append(f"{label}: decode-failed must not be closable")
        if (
            row["full_pipeline_closable"]
            and int(row["full_pipeline_closable"]) != expected_closable.get(class_name, 0)
        ):
            failures.append(f"{label}: full_pipeline_closable != diag closable")
    for class_name, count in expected_counts.items():
        if found_counts.get(class_name, 0) != count:
            failures.append(f"classes: missing/mismatched class {class_name!r}")
    summary = {
        "classes": len(rows),
        "rows": total,
        "counts": dict(sorted(found_counts.items())),
        "closable": sum(expected_closable.values()),
    }
    return failures, summary


def check_before_after(
    path: Path = DEFAULT_BEFORE_AFTER,
) -> tuple[list[str], dict[str, object]]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(BEFORE_AFTER_COLUMNS):
        failures.append(f"before/after header mismatch: {header}")
        return failures, {}
    if not rows:
        failures.append("before/after has no rows")
        return failures, {}
    seen: set[str] = set()
    before_counts: Counter[str] = Counter()
    after_counts: Counter[str] = Counter()
    gained = 0
    regressed = 0
    regressions: list[str] = []
    sample = 0
    for index, row in enumerate(rows, start=2):
        label = f"before/after line {index}"
        part_id = row["part_id"]
        if part_id in seen:
            failures.append(f"{label}: duplicate part {part_id}")
        seen.add(part_id)
        if row["source"] not in ("dev", "tr1700"):
            failures.append(f"{label}: bad source {row['source']!r}")
        if row["before_status"] not in STATUSES:
            failures.append(f"{label}: bad before_status {row['before_status']!r}")
        if row["after_status"] not in STATUSES:
            failures.append(f"{label}: bad after_status {row['after_status']!r}")
        for field in _ZERO_ONE_FIELDS:
            if row[field] not in ("0", "1", ""):
                failures.append(f"{label}.{field}: expected 0/1")
        before_counts[row["before_status"]] += 1
        after_counts[row["after_status"]] += 1
        expected_changed = int(row["before_status"] != row["after_status"])
        expected_gained = int(
            row["before_status"] != "exact_ok" and row["after_status"] == "exact_ok"
        )
        expected_regressed = int(
            row["before_status"] == "exact_ok" and row["after_status"] != "exact_ok"
        )
        for field, expected in (
            ("changed", expected_changed),
            ("gained", expected_gained),
            ("regressed", expected_regressed),
        ):
            if row[field] and int(row[field]) != expected:
                failures.append(f"{label}.{field}: inconsistent with statuses")
        gained += expected_gained
        regressed += expected_regressed
        if expected_regressed:
            regressions.append(part_id)
        if row["previously_exact"] == "1":
            sample += 1
            if row["before_status"] != "exact_ok":
                failures.append(
                    f"{label}: regression-sample row is not previously exact"
                )
    if sample != REGRESSION_SAMPLE:
        failures.append(
            f"regression sample: got {sample} rows, want {REGRESSION_SAMPLE}"
        )
    summary = {
        "rows": len(rows),
        "before": dict(sorted(before_counts.items())),
        "after": dict(sorted(after_counts.items())),
        "gained": gained,
        "regressed": regressed,
        "regressions": regressions,
        "regression_sample": sample,
        "before_exact": before_counts.get("exact_ok", 0),
        "after_exact": after_counts.get("exact_ok", 0),
    }
    return failures, summary


def check_all(
    diag: Path = DEFAULT_DIAG,
    classes: Path = DEFAULT_CLASSES,
    before_after: Path = DEFAULT_BEFORE_AFTER,
) -> tuple[list[str], dict[str, object]]:
    failures, diag_summary = check_diag(diag)
    _, diag_rows = _read(diag)
    class_failures, class_summary = check_classes(classes, diag_rows)
    before_failures, before_summary = check_before_after(before_after)
    failures.extend(class_failures)
    failures.extend(before_failures)
    summary = {
        "diag": diag_summary,
        "classes": class_summary,
        "before_after": before_summary,
    }
    return failures, summary


# ---------------------------------------------------------------------------
# Selftest: build valid fixtures, then corrupt one defect at a time
# ---------------------------------------------------------------------------


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row.get(column, "") for column in columns])


def _fixture_rows() -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    diag = [
        {
            "source": "dev",
            "part_id": "a" * 64,
            "rel_path": "corpus/a.CATPart",
            "root_cause_class": "weldable-crack",
            "n_vertices": "8",
            "n_triangles": "12",
            "n_groups": "1",
            "group_triangle_loss": "0",
            "n_components": "1",
            "closed_components_before": "0",
            "open_components": "1",
            "non_manifold_edges": "0",
            "boundary_edges": "4",
            "boundary_length_mm": "1.0",
            "boundary_loops": "1",
            "planar_loops": "1",
            "nonplanar_loops": "0",
            "duplicate_boundary_vertices_exact": "0",
            "duplicate_boundary_vertices_tol": "1",
            "t_junctions": "0",
            "unoriented_components": "0",
            "orientation_closable": "0",
            "weld_closable": "1",
            "weld_boundary_reduction": "1",
            "t_junction_closable": "0",
            "planar_cap_closable": "0",
            "planar_caps": "0",
            "closed_after": "1",
            "closable": "1",
            "steps": "weld",
            "refused": "",
        },
        {
            "source": "tr1700",
            "part_id": "b" * 64,
            "rel_path": "tr1700/b.CATPart",
            "root_cause_class": "sheet-body-not-solid",
            "n_vertices": "4",
            "n_triangles": "2",
            "n_groups": "1",
            "group_triangle_loss": "0",
            "n_components": "1",
            "closed_components_before": "0",
            "open_components": "1",
            "non_manifold_edges": "0",
            "boundary_edges": "4",
            "boundary_length_mm": "2.0",
            "boundary_loops": "1",
            "planar_loops": "1",
            "nonplanar_loops": "0",
            "duplicate_boundary_vertices_exact": "0",
            "duplicate_boundary_vertices_tol": "0",
            "t_junctions": "0",
            "unoriented_components": "0",
            "orientation_closable": "0",
            "weld_closable": "0",
            "weld_boundary_reduction": "0",
            "t_junction_closable": "0",
            "planar_cap_closable": "0",
            "planar_caps": "0",
            "closed_after": "0",
            "closable": "0",
            "steps": "",
            "refused": "",
        },
    ]
    classes = [
        {
            "root_cause_class": "weldable-crack",
            "count": "1",
            "dev_count": "1",
            "tr1700_count": "0",
            "fraction_of_population": "0.500000",
            "orientation_closable": "0",
            "orientation_closable_fraction": "0.000000",
            "weld_closable": "1",
            "weld_closable_fraction": "1.000000",
            "t_junction_closable": "0",
            "t_junction_closable_fraction": "0.000000",
            "planar_cap_closable": "0",
            "planar_cap_closable_fraction": "0.000000",
            "full_pipeline_closable": "1",
            "full_pipeline_closable_fraction": "1.000000",
        },
        {
            "root_cause_class": "sheet-body-not-solid",
            "count": "1",
            "dev_count": "0",
            "tr1700_count": "1",
            "fraction_of_population": "0.500000",
            "orientation_closable": "0",
            "orientation_closable_fraction": "0.000000",
            "weld_closable": "0",
            "weld_closable_fraction": "0.000000",
            "t_junction_closable": "0",
            "t_junction_closable_fraction": "0.000000",
            "planar_cap_closable": "0",
            "planar_cap_closable_fraction": "0.000000",
            "full_pipeline_closable": "0",
            "full_pipeline_closable_fraction": "0.000000",
        },
    ]
    before_after = []
    for index in range(REGRESSION_SAMPLE):
        before_after.append(
            {
                "source": "dev",
                "part_id": f"{index:064x}",
                "rel_path": f"corpus/exact{index}.CATPart",
                "cohort": "previously-exact",
                "previously_exact": "1",
                "before_status": "exact_ok",
                "before_refusal": "",
                "after_status": "exact_ok",
                "after_refusal": "",
                "changed": "0",
                "gained": "0",
                "regressed": "0",
            }
        )
    before_after.extend(
        [
            {
                "source": "dev",
                "part_id": "a" * 64,
                "rel_path": "corpus/a.CATPart",
                "cohort": "weldable-crack",
                "previously_exact": "0",
                "before_status": "emitter_refused",
                "before_refusal": "no-closed-shell",
                "after_status": "exact_ok",
                "after_refusal": "",
                "changed": "1",
                "gained": "1",
                "regressed": "0",
            },
            {
                "source": "tr1700",
                "part_id": "b" * 64,
                "rel_path": "tr1700/b.CATPart",
                "cohort": "sheet-body-not-solid",
                "previously_exact": "0",
                "before_status": "emitter_refused",
                "before_refusal": "no-closed-shell",
                "after_status": "emitter_refused",
                "after_refusal": "no-closed-shell",
                "changed": "0",
                "gained": "0",
                "regressed": "0",
            },
        ]
    )
    return diag, classes, before_after


def _selftest() -> int:
    with tempfile.TemporaryDirectory(prefix="no-closed-shell-selftest-") as tmp:
        root = Path(tmp)
        diag_rows, class_rows, before_rows = _fixture_rows()

        def write(name: str, columns, rows) -> Path:
            path = root / name
            _write_csv(path, columns, rows)
            return path

        diag = write("diag.csv", DIAG_COLUMNS, diag_rows)
        classes = write("classes.csv", CLASS_COLUMNS, class_rows)
        before_after = write("before-after.csv", BEFORE_AFTER_COLUMNS, before_rows)
        failures, _ = check_all(diag, classes, before_after)
        assert failures == [], failures

        # 1. duplicate part id
        bad = [dict(row) for row in diag_rows]
        bad.append(dict(diag_rows[0]))
        failures, _ = check_diag(write("dup-diag.csv", DIAG_COLUMNS, bad))
        assert failures, "duplicate part not caught"

        # 2. unknown class
        bad = [dict(row) for row in diag_rows]
        bad[0]["root_cause_class"] = "made-up"
        failures, _ = check_diag(write("class-diag.csv", DIAG_COLUMNS, bad))
        assert failures, "unknown class not caught"

        # 3. closable but nothing closed
        bad = [dict(row) for row in diag_rows]
        bad[0]["closed_after"] = "0"
        failures, _ = check_diag(write("closed-diag.csv", DIAG_COLUMNS, bad))
        assert failures, "closable/closed_after inconsistency not caught"

        # 4. loop totals
        bad = [dict(row) for row in diag_rows]
        bad[0]["planar_loops"] = "2"
        failures, _ = check_diag(write("loops-diag.csv", DIAG_COLUMNS, bad))
        assert failures, "loop arithmetic not caught"

        # 5. class count mismatch
        bad = [dict(row) for row in class_rows]
        bad[0]["count"] = "2"
        bad[0]["dev_count"] = "2"
        failures, _ = check_classes(
            write("count-classes.csv", CLASS_COLUMNS, bad), diag_rows
        )
        assert failures, "class count mismatch not caught"

        # 6. fraction mismatch
        bad = [dict(row) for row in class_rows]
        bad[0]["full_pipeline_closable_fraction"] = "0.000000"
        failures, _ = check_classes(
            write("fraction-classes.csv", CLASS_COLUMNS, bad), diag_rows
        )
        assert failures, "closable fraction mismatch not caught"

        # 7. gained inconsistency
        bad = [dict(row) for row in before_rows]
        bad[-1]["gained"] = "1"
        failures, _ = check_before_after(
            write("gained-before-after.csv", BEFORE_AFTER_COLUMNS, bad)
        )
        assert failures, "gained inconsistency not caught"

        # 8. incomplete regression sample
        bad = [dict(row) for row in before_rows if row["previously_exact"] != "1"]
        failures, _ = check_before_after(
            write("sample-before-after.csv", BEFORE_AFTER_COLUMNS, bad)
        )
        assert failures, "incomplete regression sample not caught"

        # 9. hidden regression
        bad = [dict(row) for row in before_rows]
        bad[0]["after_status"] = "validation_failed"
        bad[0]["changed"] = "1"
        bad[0]["regressed"] = "1"
        failures, summary = check_before_after(
            write("regressed-before-after.csv", BEFORE_AFTER_COLUMNS, bad)
        )
        assert summary["regressed"] == 1
        print("selftest ok")
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--diag", type=Path, default=DEFAULT_DIAG)
    parser.add_argument("--classes", type=Path, default=DEFAULT_CLASSES)
    parser.add_argument(
        "--before-after", type=Path, default=DEFAULT_BEFORE_AFTER
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.selftest:
        return _selftest()
    failures, summary = check_all(args.diag, args.classes, args.before_after)
    if args.summary:
        print(json.dumps(summary, indent=2, sort_keys=True))
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    before = summary["before_after"]
    print(
        f"no-closed-shell CSVs ok: diag={summary['diag']['rows']} "
        f"classes={summary['classes']['classes']} "
        f"before_after={before['rows']} "
        f"exact {before['before_exact']} -> {before['after_exact']} "
        f"gained={before['gained']} regressed={before['regressed']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
