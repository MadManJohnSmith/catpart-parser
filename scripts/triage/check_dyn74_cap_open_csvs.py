"""Hygiene and arithmetic checks for the dyn-74 cap-opens CSVs.

Reads the committed before/after and summary CSVs plus the committed
dyn-28 diagnosis that pre-registers the cohort, and fails on:

* a header, width or id-space drift;
* a part outside the pre-registered cohort (``dev``, open component,
  no non-planar boundary loop);
* an impossible status/flag combination or a refusal on an exact row;
* a summary value that cannot be recomputed from the per-part rows;
* an exact-count identity that does not close
  (``exact_after == exact_before + gained - regressed``).

``--summary`` prints the recomputed aggregates; ``--selftest`` builds a
synthetic pair in a temporary directory and checks the refusal cases.
CI-safe: no corpus, no OCCT.
"""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
DIAG_CSV = ROOT / "docs" / "evidence" / "data" / "no-closed-shell-diag.csv"
BEFORE_AFTER_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-74-cap-opens-before-after.csv"
SUMMARY_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-74-cap-opens-summary.csv"

BEFORE_AFTER_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "root_cause_class",
    "before_status",
    "before_refusal",
    "after_status",
    "after_refusal",
    "rel_volume_err_before",
    "rel_volume_err_after",
    "max_vertex_dist_mm_before",
    "max_vertex_dist_mm_after",
    "changed",
    "gained",
    "regressed",
)
SUMMARY_COLUMNS = ("row", "value", "definition")
STATUSES = ("exact_ok", "emitter_refused", "validation_failed", "error")

_REQUIRED_SUMMARY_ROWS = (
    "cohort_parts",
    "exact_before",
    "exact_after",
    "emitter_refused_before",
    "emitter_refused_after",
    "validation_failed_before",
    "validation_failed_after",
    "error_before",
    "error_after",
    "changed",
    "gained",
    "regressed",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _number(text: str | None) -> float | None:
    if text is None or text == "":
        return None
    return float(text)


def cohort_rows(diag_csv: Path = DIAG_CSV) -> list[dict[str, str]]:
    """The pre-registered cohort, identical to the builder's definition."""
    rows = _read(diag_csv)
    selected = [
        row
        for row in rows
        if row["source"] == "dev"
        and int(float(row["open_components"] or 0)) > 0
        and int(float(row["nonplanar_loops"] or 0)) == 0
    ]
    return selected


def check_before_after(
    path: Path = BEFORE_AFTER_CSV,
    diag_csv: Path = DIAG_CSV,
) -> tuple[list[str], dict[str, Any]]:
    failures: list[str] = []
    rows = _read(path)
    if not rows:
        return [f"{path}: no rows"], {}
    present = tuple(rows[0].keys())
    if present != BEFORE_AFTER_COLUMNS:
        failures.append(f"{path}: header drift {present!r}")
        return failures, {}
    expected, pre_registered = _cohort_ids(diag_csv)
    labels = {
        row["part_id"]: (row["rel_path"], row["root_cause_class"])
        for row in pre_registered
    }
    seen: set[str] = set()
    for line_number, row in enumerate(rows, start=2):
        prefix = f"{path}:{line_number}"
        part_id = row["part_id"]
        if not part_id or len(part_id) != 64:
            failures.append(f"{prefix}: part_id is not a 64-char sha256")
        if part_id in seen:
            failures.append(f"{prefix}: duplicate part_id {part_id}")
        seen.add(part_id)
        if row["source"] != "dev":
            failures.append(f"{prefix}: source is {row['source']!r}, expected 'dev'")
        if not row["rel_path"] or not row["root_cause_class"]:
            failures.append(f"{prefix}: empty rel_path/root_cause_class")
        expected_label = labels.get(part_id)
        if expected_label is not None and (
            row["rel_path"], row["root_cause_class"]
        ) != expected_label:
            failures.append(
                f"{prefix}: label drift, expected {expected_label!r}, "
                f"got {(row['rel_path'], row['root_cause_class'])!r}"
            )
        before, after = row["before_status"], row["after_status"]
        if before not in STATUSES or after not in STATUSES:
            failures.append(f"{prefix}: unknown status {before!r} -> {after!r}")
            continue
        if after == "exact_ok" and row["after_refusal"]:
            failures.append(f"{prefix}: exact row carries a refusal")
        if after != "exact_ok" and not row["after_refusal"]:
            failures.append(f"{prefix}: non-exact row has no refusal")
        if before == "exact_ok" and row["before_refusal"]:
            failures.append(f"{prefix}: exact before row carries a refusal")
        if before != "exact_ok" and not row["before_refusal"]:
            failures.append(f"{prefix}: non-exact before row has no refusal")
        changed = int(before != after)
        gained = int(before != "exact_ok" and after == "exact_ok")
        regressed = int(before == "exact_ok" and after != "exact_ok")
        for name, expected_flag in (
            ("changed", changed),
            ("gained", gained),
            ("regressed", regressed),
        ):
            try:
                actual = int(row[name])
            except ValueError:
                failures.append(f"{prefix}: {name}={row[name]!r} is not an int")
                continue
            if actual != expected_flag:
                failures.append(
                    f"{prefix}: {name}={actual}, expected {expected_flag}"
                )
        for name in (
            "rel_volume_err_before",
            "rel_volume_err_after",
            "max_vertex_dist_mm_before",
            "max_vertex_dist_mm_after",
        ):
            try:
                _number(row[name])
            except ValueError:
                failures.append(f"{prefix}: {name}={row[name]!r} is not numeric")
    if seen != expected:
        missing = sorted(expected - seen)
        extra = sorted(seen - expected)
        failures.append(
            f"{path}: cohort drift, missing={missing[:3]} extra={extra[:3]}"
        )
    summary = _aggregate(rows)
    return failures, summary


def _cohort_ids(diag_csv: Path) -> tuple[set[str], list[dict[str, str]]]:
    rows = cohort_rows(diag_csv)
    return {row["part_id"] for row in rows}, rows


def _aggregate(rows: Sequence[dict[str, str]]) -> dict[str, Any]:
    before = Counter(row["before_status"] for row in rows)
    after = Counter(row["after_status"] for row in rows)
    classes = sorted({row["root_cause_class"] for row in rows})
    exact_before_by_class = {
        name: sum(
            1
            for row in rows
            if row["root_cause_class"] == name and row["before_status"] == "exact_ok"
        )
        for name in classes
    }
    exact_after_by_class = {
        name: sum(
            1
            for row in rows
            if row["root_cause_class"] == name and row["after_status"] == "exact_ok"
        )
        for name in classes
    }
    return {
        "cohort_parts": len(rows),
        "exact_before": before["exact_ok"],
        "exact_after": after["exact_ok"],
        "emitter_refused_before": before["emitter_refused"],
        "emitter_refused_after": after["emitter_refused"],
        "validation_failed_before": before["validation_failed"],
        "validation_failed_after": after["validation_failed"],
        "error_before": before["error"],
        "error_after": after["error"],
        "changed": sum(int(row["changed"]) for row in rows),
        "gained": sum(int(row["gained"]) for row in rows),
        "regressed": sum(int(row["regressed"]) for row in rows),
        "cohort_by_class": dict(sorted(Counter(
            row["root_cause_class"] for row in rows
        ).items())),
        "exact_before_by_class": exact_before_by_class,
        "exact_after_by_class": exact_after_by_class,
    }


def _recompute_summary(aggregates: dict[str, Any]) -> dict[str, int]:
    values = {
        name: int(aggregates[name])
        for name in _REQUIRED_SUMMARY_ROWS
    }
    for name, count in aggregates["cohort_by_class"].items():
        values[f"cohort_parts:{name}"] = count
    for name, count in aggregates["exact_before_by_class"].items():
        values[f"exact_before:{name}"] = count
    for name, count in aggregates["exact_after_by_class"].items():
        values[f"exact_after:{name}"] = count
    return values


def check_summary(
    path: Path = SUMMARY_CSV,
    before_after: Path = BEFORE_AFTER_CSV,
    diag_csv: Path = DIAG_CSV,
) -> tuple[list[str], dict[str, Any]]:
    failures, aggregates = check_before_after(before_after, diag_csv)
    if not aggregates:
        return failures, {}
    rows = _read(path)
    if not rows:
        return failures + [f"{path}: no rows"], aggregates
    if tuple(rows[0].keys()) != SUMMARY_COLUMNS:
        return failures + [f"{path}: header drift {tuple(rows[0].keys())!r}"], aggregates
    values: dict[str, int] = {}
    for line_number, row in enumerate(rows, start=2):
        name = row["row"]
        if not name:
            failures.append(f"{path}:{line_number}: empty row name")
            continue
        if name in values:
            failures.append(f"{path}:{line_number}: duplicate row {name}")
        try:
            values[name] = int(row["value"])
        except ValueError:
            failures.append(f"{path}:{line_number}: value {row['value']!r} is not an int")
        if not row["definition"]:
            failures.append(f"{path}:{line_number}: empty definition")
    missing = [name for name in _REQUIRED_SUMMARY_ROWS if name not in values]
    if missing:
        failures.append(f"{path}: missing summary rows {missing}")
    recomputed = _recompute_summary(aggregates)
    for name, expected in recomputed.items():
        if name not in values:
            failures.append(f"{path}: missing recomputable row {name}")
        elif values[name] != expected:
            failures.append(
                f"{path}: {name}={values[name]}, per-part rows say {expected}"
            )
    extra = sorted(set(values) - set(recomputed))
    if extra:
        failures.append(f"{path}: rows not recomputable from per-part data {extra[:5]}")
    if values.get("exact_after") != (
        values.get("exact_before", 0)
        + values.get("gained", 0)
        - values.get("regressed", 0)
    ):
        failures.append(
            f"{path}: exact_after != exact_before + gained - regressed"
        )
    count_sum = sum(
        values.get(name, 0)
        for name in (
            "exact_before",
            "emitter_refused_before",
            "validation_failed_before",
            "error_before",
        )
    )
    if count_sum != values.get("cohort_parts"):
        failures.append(f"{path}: before status counts sum to {count_sum}, not cohort_parts")
    count_sum_after = sum(
        values.get(name, 0)
        for name in (
            "exact_after",
            "emitter_refused_after",
            "validation_failed_after",
            "error_after",
        )
    )
    if count_sum_after != values.get("cohort_parts"):
        failures.append(f"{path}: after status counts sum to {count_sum_after}, not cohort_parts")
    return failures, {**aggregates, "summary": values}


def _selftest() -> int:
    with tempfile.TemporaryDirectory(prefix="dyn74-check-") as directory:
        root = Path(directory)
        diag = root / "diag.csv"
        diag.write_text(
            "source,part_id,rel_path,open_components,nonplanar_loops,root_cause_class\n"
            f"dev,{'a' * 64},corpus/a.CATPart,1,0,planar-cap-hole\n"
            f"dev,{'b' * 64},corpus/b.CATPart,2,0,open-nonplanar\n"
            f"dev,{'c' * 64},corpus/c.CATPart,1,1,sheet-body-not-solid\n",
            encoding="utf-8",
        )
        before_after = root / "before-after.csv"
        fields = ",".join(BEFORE_AFTER_COLUMNS)
        before_after.write_text(
            fields
            + "\n"
            + f"dev,{'a' * 64},corpus/a.CATPart,planar-cap-hole,"
            + "emitter_refused,no-closed-shell,exact_ok,,,1e-09,,1e-06,1,1,0\n"
            + f"dev,{'b' * 64},corpus/b.CATPart,open-nonplanar,"
            + "emitter_refused,unfitted-faces,emitter_refused,unfitted-faces,,,,,0,0,0\n",
            encoding="utf-8",
        )
        summary = root / "summary.csv"
        rows = [
            ("cohort_parts", 2),
            ("exact_before", 0),
            ("exact_after", 1),
            ("emitter_refused_before", 2),
            ("emitter_refused_after", 1),
            ("validation_failed_before", 0),
            ("validation_failed_after", 0),
            ("error_before", 0),
            ("error_after", 0),
            ("changed", 1),
            ("gained", 1),
            ("regressed", 0),
            ("cohort_parts:open-nonplanar", 1),
            ("cohort_parts:planar-cap-hole", 1),
            ("exact_before:open-nonplanar", 0),
            ("exact_before:planar-cap-hole", 0),
            ("exact_after:open-nonplanar", 0),
            ("exact_after:planar-cap-hole", 1),
        ]
        summary.write_text(
            "row,value,definition\n"
            + "\n".join(f"{name},{value},selftest" for name, value in rows)
            + "\n",
            encoding="utf-8",
        )
        failures, aggregates = check_before_after(before_after, diag)
        assert not failures, failures
        assert aggregates["cohort_parts"] == 2, aggregates
        assert aggregates["gained"] == 1, aggregates
        assert aggregates["exact_after_by_class"] == {"open-nonplanar": 0, "planar-cap-hole": 1}
        failures, _ = check_summary(summary, before_after, diag)
        assert not failures, failures
        # A wrong flag and a wrong aggregate must be refused.
        broken = before_after.read_text(encoding="utf-8").replace(
            "1,1,0", "1,0,0"
        )
        before_after.write_text(broken, encoding="utf-8")
        failures, _ = check_before_after(before_after, diag)
        assert failures and "gained=0, expected 1" in failures[0], failures
        before_after.write_text(
            fields
            + "\n"
            + f"dev,{'a' * 64},corpus/a.CATPart,planar-cap-hole,"
            + "emitter_refused,no-closed-shell,exact_ok,,,1e-09,,1e-06,1,1,0\n"
            + f"dev,{'b' * 64},corpus/b.CATPart,open-nonplanar,"
            + "emitter_refused,unfitted-faces,emitter_refused,unfitted-faces,,,,,0,0,0\n",
            encoding="utf-8",
        )
        broken_summary = summary.read_text(encoding="utf-8").replace(
            "exact_after,1,", "exact_after,2,"
        )
        summary.write_text(broken_summary, encoding="utf-8")
        failures, _ = check_summary(summary, before_after, diag)
        assert failures and "exact_after=2" in failures[0], failures
    print("selftest ok")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-after", type=Path, default=BEFORE_AFTER_CSV)
    parser.add_argument("--summary-csv", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--diag-csv", type=Path, default=DIAG_CSV)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    failures, aggregates = check_summary(
        args.summary_csv, args.before_after, args.diag_csv
    )
    if args.summary:
        print(json.dumps(aggregates, indent=2, sort_keys=True))
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "ok: "
        f"{aggregates['cohort_parts']} parts, "
        f"exact {aggregates['exact_before']} -> {aggregates['exact_after']}, "
        f"gained {aggregates['gained']}, regressed {aggregates['regressed']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
