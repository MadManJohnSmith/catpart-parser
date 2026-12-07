#!/usr/bin/env python3
"""Hygiene and arithmetic check for the dyn-30 mesh-gap CSVs.

Validates the committed artifacts:

* ``docs/evidence/data/mesh-gap-parts.csv`` — the 32-part population
  (dyn-29's ``mesh-records-undecoded`` + ``see-body-records-unanchored``
  classes, dev + TR-1700);
* ``docs/evidence/data/mesh-gap-before-after.csv`` — the per-part
  export before/after;
* ``docs/evidence/data/mesh-gap-regression-sample.csv`` — the seeded
  40-part sample of currently-exporting dev parts (the fail-closed
  guard: every row must be identical).

Every number printed by ``--summary`` is a cell or arithmetic over the
committed CSVs; the evidence note quotes the same numbers.

Usage::

    python scripts/triage/check_mesh_gap_csvs.py --selftest
    python scripts/triage/check_mesh_gap_csvs.py
    python scripts/triage/check_mesh_gap_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PARTS = _REPO_ROOT / "docs/evidence/data/mesh-gap-parts.csv"
DEFAULT_BEFORE_AFTER = _REPO_ROOT / "docs/evidence/data/mesh-gap-before-after.csv"
DEFAULT_REGRESSION = _REPO_ROOT / "docs/evidence/data/mesh-gap-regression-sample.csv"

PARTS_COLUMNS = ("source", "part_id", "rel_path", "structural_class")
BEFORE_AFTER_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "structural_class",
    "triangles_before",
    "triangles_after",
    "face_groups_before",
    "face_groups_after",
    "closed_shell_before",
    "closed_shell_after",
    "outcome",
    "before_detail",
    "after_detail",
)
REGRESSION_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "seed",
    "triangles_before",
    "triangles_after",
    "face_groups_before",
    "face_groups_after",
    "identical",
)

CLASSES = ("mesh-records-undecoded", "see-body-records-unanchored")
OUTCOMES = frozenset({"fixed", "open", "unchanged", "regressed"})
REGRESSION_SAMPLE = 40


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


def check_parts(path: Path = DEFAULT_PARTS) -> tuple[list[str], dict]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(PARTS_COLUMNS):
        return [f"parts header mismatch: {header}"], {}
    counts = Counter()
    seen = set()
    for index, row in enumerate(rows, start=2):
        label = f"parts line {index}"
        if row["source"] not in ("dev", "tr1700"):
            failures.append(f"{label}: bad source {row['source']!r}")
        if not row["part_id"] or not row["rel_path"]:
            failures.append(f"{label}: empty part_id/rel_path")
        if (row["source"], row["part_id"]) in seen:
            failures.append(f"{label}: duplicate part")
        seen.add((row["source"], row["part_id"]))
        if row["structural_class"] not in CLASSES:
            failures.append(f"{label}: unknown class {row['structural_class']!r}")
        counts[row["structural_class"]] += 1
    if len(rows) != 32:
        failures.append(f"parts rows {len(rows)} != 32")
    if counts["mesh-records-undecoded"] != 7:
        failures.append(f"mesh-records-undecoded {counts['mesh-records-undecoded']} != 7")
    if counts["see-body-records-unanchored"] != 25:
        failures.append(
            f"see-body-records-unanchored {counts['see-body-records-unanchored']} != 25"
        )
    return failures, {"rows": len(rows), "counts": dict(counts)}


def check_before_after(
    path: Path = DEFAULT_BEFORE_AFTER, parts: Path = DEFAULT_PARTS
) -> tuple[list[str], dict]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(BEFORE_AFTER_COLUMNS):
        return [f"before-after header mismatch: {header}"], {}
    _part_failures, part_summary = check_parts(parts)
    expected = {}
    if part_summary:
        _h, part_rows = _read(parts)
        expected = {(r["source"], r["part_id"]): r["structural_class"] for r in part_rows}
    seen = set()
    fixed = Counter()
    open_parts = Counter()
    for index, row in enumerate(rows, start=2):
        label = f"before-after line {index}"
        key = (row["source"], row["part_id"])
        if key in seen:
            failures.append(f"{label}: duplicate part")
        seen.add(key)
        if expected and key not in expected:
            failures.append(f"{label}: part not in the population")
        elif expected and expected[key] != row["structural_class"]:
            failures.append(f"{label}: class differs from the population")
        tb = _int(row["triangles_before"], label, failures)
        ta = _int(row["triangles_after"], label, failures)
        gb = _int(row["face_groups_before"], label, failures)
        ga = _int(row["face_groups_after"], label, failures)
        if row["outcome"] not in OUTCOMES:
            failures.append(f"{label}: unknown outcome {row['outcome']!r}")
        if tb is None or ta is None or gb is None or ga is None:
            continue
        # the dyn-29 premise: every part was decoder-empty before.
        if tb != 0 or gb != 0:
            failures.append(f"{label}: before is not empty ({tb} triangles, {gb} groups)")
        if row["outcome"] == "fixed":
            if ta <= tb:
                failures.append(f"{label}: fixed but triangles {tb} -> {ta}")
            if ga < gb:
                failures.append(f"{label}: fixed but face groups {gb} -> {ga}")
            fixed[row["structural_class"]] += 1
        elif row["outcome"] in ("open", "unchanged"):
            if (ta, ga) != (tb, gb):
                failures.append(f"{label}: {row['outcome']} but counts changed")
            if row["outcome"] == "open":
                open_parts[row["structural_class"]] += 1
        elif row["outcome"] == "regressed":
            failures.append(f"{label}: regressed")
        for field in ("closed_shell_before", "closed_shell_after"):
            if row[field] not in ("True", "False", "n/a"):
                failures.append(f"{label}: bad {field} {row[field]!r}")
        if ta == 0 and row["closed_shell_after"] != "n/a":
            failures.append(f"{label}: empty after-mesh must read closed n/a")
    if len(rows) != 32:
        failures.append(f"before-after rows {len(rows)} != 32")
    return failures, {
        "rows": len(rows),
        "fixed": dict(fixed),
        "fixed_total": sum(fixed.values()),
        "open": dict(open_parts),
        "open_total": sum(open_parts.values()),
    }


def check_regression(path: Path = DEFAULT_REGRESSION) -> tuple[list[str], dict]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(REGRESSION_COLUMNS):
        return [f"regression header mismatch: {header}"], {}
    seeds = set()
    seen = set()
    for index, row in enumerate(rows, start=2):
        label = f"regression line {index}"
        if row["part_id"] in seen:
            failures.append(f"{label}: duplicate part")
        seen.add(row["part_id"])
        seeds.add(row["seed"])
        tb = _int(row["triangles_before"], label, failures)
        ta = _int(row["triangles_after"], label, failures)
        gb = _int(row["face_groups_before"], label, failures)
        ga = _int(row["face_groups_after"], label, failures)
        if tb is None or ta is None or gb is None or ga is None:
            continue
        if tb <= 0:
            failures.append(f"{label}: sampled part did not export before ({tb})")
        if (tb, gb) != (ta, ga):
            failures.append(
                f"{label}: NOT identical ({tb},{gb}) -> ({ta},{ga})"
            )
        if row["identical"] != "True":
            failures.append(f"{label}: identical={row['identical']!r}")
    if len(rows) != REGRESSION_SAMPLE:
        failures.append(f"regression rows {len(rows)} != {REGRESSION_SAMPLE}")
    if len(seeds) != 1:
        failures.append(f"regression carries several seeds: {sorted(seeds)}")
    identical = sum(
        1
        for row in rows
        if (row["triangles_before"], row["face_groups_before"])
        == (row["triangles_after"], row["face_groups_after"])
        and row["identical"] == "True"
    )
    return failures, {
        "rows": len(rows),
        "identical": identical,
        "triangles_total": sum(int(r["triangles_before"]) for r in rows),
    }


def summary_line() -> str:
    _f, parts = check_parts()
    _f, ba = check_before_after()
    _f, reg = check_regression()
    return (
        f"parts {parts['rows']} "
        f"(mesh-records-undecoded {parts['counts'].get('mesh-records-undecoded', 0)}, "
        f"see-body-records-unanchored {parts['counts'].get('see-body-records-unanchored', 0)}); "
        f"fixed {ba['fixed_total']} "
        f"(mesh-records-undecoded {ba['fixed'].get('mesh-records-undecoded', 0)}, "
        f"see-body-records-unanchored {ba['fixed'].get('see-body-records-unanchored', 0)}); "
        f"open {ba['open_total']}; "
        f"regression identical {reg['identical']}/{reg['rows']}"
    )


def _write(path: Path, header, rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def _synthetic_population() -> list[dict[str, str]]:
    """The committed shape: 7 mesh-records + 25 see-body parts."""
    rows = []
    for i in range(32):
        cls = "mesh-records-undecoded" if i < 7 else "see-body-records-unanchored"
        source = "tr1700" if i == 6 else "dev"
        rows.append(
            {
                "source": source,
                "part_id": f"p{i:02d}",
                "rel_path": f"{'tr1700' if source == 'tr1700' else 'corpus'}/p{i:02d}.CATPart",
                "structural_class": cls,
            }
        )
    return rows


def selftest() -> int:
    """The three checks on synthetic CSVs: clean passes, corruption fails."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        population = _synthetic_population()
        parts = tmp / "parts.csv"
        _write(parts, PARTS_COLUMNS, population)
        failures, summary = check_parts(parts)
        assert failures == [], failures
        assert summary["counts"] == {
            "mesh-records-undecoded": 7,
            "see-body-records-unanchored": 25,
        }
        before_after = []
        for i, part in enumerate(population):
            fixed = i == 0
            before_after.append(
                {
                    **part,
                    "triangles_before": "0",
                    "triangles_after": "12" if fixed else "0",
                    "face_groups_before": "0",
                    "face_groups_after": "3" if fixed else "0",
                    "closed_shell_before": "n/a",
                    "closed_shell_after": "True" if fixed else "n/a",
                    "outcome": "fixed" if fixed else "open",
                    "before_detail": "warn:no-surface-display",
                    "after_detail": "identity-attribute-table" if fixed else "",
                }
            )
        ba = tmp / "ba.csv"
        _write(ba, BEFORE_AFTER_COLUMNS, before_after)
        failures, summary = check_before_after(ba, parts)
        assert failures == [], failures
        assert summary["fixed_total"] == 1 and summary["open_total"] == 31
        # a "fixed" row whose triangle count did not grow is a failure
        corrupt = [dict(r) for r in before_after]
        corrupt[0]["triangles_after"] = "0"
        _write(ba, BEFORE_AFTER_COLUMNS, corrupt)
        failures, _summary = check_before_after(ba, parts)
        assert any("fixed but triangles" in f for f in failures), failures
        # a before row that was not empty breaks the dyn-29 premise
        corrupt = [dict(r) for r in before_after]
        corrupt[1]["triangles_before"] = "5"
        _write(ba, BEFORE_AFTER_COLUMNS, corrupt)
        failures, _summary = check_before_after(ba, parts)
        assert any("before is not empty" in f for f in failures), failures
        reg = tmp / "reg.csv"
        sample = [
            {
                "source": "dev",
                "part_id": f"r{i:02d}",
                "rel_path": f"corpus/r{i:02d}.CATPart",
                "seed": "30",
                "triangles_before": "10",
                "triangles_after": "10",
                "face_groups_before": "2",
                "face_groups_after": "2",
                "identical": "True",
            }
            for i in range(REGRESSION_SAMPLE)
        ]
        _write(reg, REGRESSION_COLUMNS, sample)
        failures, summary = check_regression(reg)
        assert failures == [], failures
        assert summary["identical"] == REGRESSION_SAMPLE
        changed = [dict(r) for r in sample]
        changed[0]["triangles_after"] = "9"
        _write(reg, REGRESSION_COLUMNS, changed)
        failures, _summary = check_regression(reg)
        assert any("NOT identical" in f for f in failures), failures
    print("selftest ok")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parts", type=Path, default=DEFAULT_PARTS)
    parser.add_argument("--before-after", type=Path, default=DEFAULT_BEFORE_AFTER)
    parser.add_argument("--regression", type=Path, default=DEFAULT_REGRESSION)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    failures = []
    for check, path in (
        (lambda: check_parts(args.parts), args.parts),
        (lambda: check_before_after(args.before_after, args.parts), args.before_after),
        (lambda: check_regression(args.regression), args.regression),
    ):
        if not path.exists():
            failures.append(f"{path}: missing")
            continue
        found, _summary = check()
        failures.extend(f"{path.name}: {f}" for f in found)
    if failures:
        for failure in failures:
            print(f"FAIL {failure}", file=sys.stderr)
        return 1
    if args.summary:
        print(summary_line())
    else:
        print("mesh-gap CSVs ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
