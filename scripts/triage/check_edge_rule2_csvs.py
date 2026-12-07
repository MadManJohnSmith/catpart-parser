#!/usr/bin/env python3
"""Hygiene and arithmetic check for the dyn-23 diagnosis CSVs.

Validates the two committed artifacts of the edge-spline / rule-2
ticket:

* ``docs/evidence/data/edge-rule2-diag.csv`` — one root-cause row per
  part of the two committed failing cohorts (56 ``edge-spline-exceeded``
  + 32 OCCT rule-2 parts);
* ``docs/evidence/data/edge-rule2-before-after.csv`` — one row per part
  of those cohorts plus the 60-part previously-passing regression
  sample, joining the pre-fix and post-fix corpus runs.

Every number printed by ``--summary`` is a cell or arithmetic over the
committed CSVs; the evidence note quotes the same numbers.

Usage::

    python scripts/triage/check_edge_rule2_csvs.py --selftest
    python scripts/triage/check_edge_rule2_csvs.py
    python scripts/triage/check_edge_rule2_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIAG = _REPO_ROOT / "docs/evidence/data/edge-rule2-diag.csv"
DEFAULT_BEFORE_AFTER = (
    _REPO_ROOT / "docs/evidence/data/edge-rule2-before-after.csv"
)

EDGE_CAUSE = "edge-spline-exceeded"
RULE2_CAUSES = frozenset(
    {
        "BRepCheck_CheckFail",
        "BRepCheck_UnorientableShape",
        "BRepCheck_FreeEdge",
    }
)
ROOT_CAUSES = frozenset(
    {
        "parallel-cylinder-tangent",
        "parallel-cylinder-lines",
        "nonparallel-cylinder-tangent",
        "plane-cylinder-line-branches",
        "plane-cylinder-degenerate-ellipse",
        "plane-cylinder-conic",
        "fit-envelope-anchored",
        "ellipse-placement-frame",
        "conic-arc-sense",
        "ellipse-vertex-off-conic",
        "unorientable-shape",
        "open-shell",
        "checkfail-volume",
        "checkfail-topology",
        "rule3-open-component",
        "rule3-wrong-solid",
        "exact-ok",
        "not-reproduced",
        "other",
    }
)
DIAG_COLUMNS = (
    "sha256",
    "cohort",
    "committed_cause",
    "measured_status",
    "root_cause_class",
    "occt_statuses",
)
BEFORE_AFTER_COLUMNS = (
    "sha256",
    "cohort",
    "committed_cause",
    "before_status",
    "after_status",
    "recovered",
    "regression",
)

#: The cp-07c pilot exact-valid count this ticket starts from.
PILOT_BEFORE = 363
PILOT_PARTS = 477
SUCCESS = "exact_ok"


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _validate_diag(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: Counter[str] = Counter()
    for position, row in enumerate(rows, start=2):
        sha = (row.get("sha256") or "").strip()
        if not sha:
            errors.append(f"diag line {position}: empty sha256")
            continue
        seen[sha] += 1
        cohort = row.get("cohort")
        cause = row.get("committed_cause")
        if cohort == "edge" and cause != EDGE_CAUSE:
            errors.append(
                f"diag {sha[:12]}: edge cohort has committed cause {cause!r}"
            )
        if cohort == "rule2" and cause not in RULE2_CAUSES:
            errors.append(
                f"diag {sha[:12]}: rule2 cohort has committed cause {cause!r}"
            )
        if cohort in ("wave4-extra", "wave4-regression") and cause not in (
            EDGE_CAUSE,
            *RULE2_CAUSES,
        ):
            errors.append(
                f"diag {sha[:12]}: wave-4 cohort has committed cause {cause!r}"
            )
        if cohort not in ("edge", "rule2", "wave4-extra", "wave4-regression"):
            errors.append(f"diag {sha[:12]}: unknown cohort {cohort!r}")
        if row.get("root_cause_class") not in ROOT_CAUSES:
            errors.append(
                f"diag {sha[:12]}: unknown root cause "
                f"{row.get('root_cause_class')!r}"
            )
        statuses = row.get("occt_statuses") or ""
        for status in filter(None, statuses.split(",")):
            if status not in RULE2_CAUSES:
                errors.append(f"diag {sha[:12]}: unexpected OCCT status {status!r}")
    for sha, count in seen.items():
        if count != 1:
            errors.append(f"diag: {sha[:12]} appears {count} times")
    cohorts = Counter(row.get("cohort") for row in rows)
    if cohorts.get("edge", 0) != 56:
        errors.append(f"diag: {cohorts.get('edge', 0)} edge rows, want 56")
    if cohorts.get("rule2", 0) != 32:
        errors.append(f"diag: {cohorts.get('rule2', 0)} rule2 rows, want 32")
    if cohorts.get("wave4-extra", 0) != 23:
        errors.append(
            f"diag: {cohorts.get('wave4-extra', 0)} wave4-extra rows, want 23"
        )
    if cohorts.get("wave4-regression", 0) != 1:
        errors.append(
            f"diag: {cohorts.get('wave4-regression', 0)} wave4-regression rows, "
            "want 1"
        )
    return errors


def _validate_before_after(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: Counter[str] = Counter()
    for position, row in enumerate(rows, start=2):
        sha = (row.get("sha256") or "").strip()
        if not sha:
            errors.append(f"before/after line {position}: empty sha256")
            continue
        seen[sha] += 1
        cohort = row.get("cohort")
        committed = row.get("committed_cause")
        if cohort == "edge" and committed != EDGE_CAUSE:
            errors.append(
                f"before/after {sha[:12]}: edge cohort committed {committed!r}"
            )
        if cohort == "rule2" and committed not in RULE2_CAUSES:
            errors.append(
                f"before/after {sha[:12]}: rule2 cohort committed {committed!r}"
            )
        if cohort in ("wave4-extra", "wave4-regression") and committed not in (
            EDGE_CAUSE,
            *RULE2_CAUSES,
        ):
            errors.append(
                f"before/after {sha[:12]}: wave-4 cohort committed "
                f"{committed!r}"
            )
        if cohort not in ("edge", "rule2", "regression", "wave4-extra", "wave4-regression"):
            errors.append(
                f"before/after {sha[:12]}: unknown cohort {cohort!r}"
            )
        try:
            recovered = int(row["recovered"])
            regression = int(row["regression"])
        except (KeyError, ValueError):
            errors.append(f"before/after {sha[:12]}: non-integer flags")
            continue
        expected_recovered = int(
            row["before_status"] != SUCCESS and row["after_status"] == SUCCESS
        )
        expected_regression = int(
            row["before_status"] == SUCCESS and row["after_status"] != SUCCESS
        )
        if recovered != expected_recovered:
            errors.append(
                f"before/after {sha[:12]}: recovered {recovered} != "
                f"{expected_recovered}"
            )
        if regression != expected_regression:
            errors.append(
                f"before/after {sha[:12]}: regression {regression} != "
                f"{expected_regression}"
            )
    for sha, count in seen.items():
        if count != 1:
            errors.append(f"before/after: {sha[:12]} appears {count} times")
    cohorts = Counter(row.get("cohort") for row in rows)
    if cohorts.get("edge", 0) != 56:
        errors.append(f"before/after: {cohorts.get('edge', 0)} edge rows, want 56")
    if cohorts.get("rule2", 0) != 32:
        errors.append(f"before/after: {cohorts.get('rule2', 0)} rule2 rows, want 32")
    if cohorts.get("regression", 0) < 60:
        errors.append(
            f"before/after: {cohorts.get('regression', 0)} regression rows, "
            "want at least 60"
        )
    if cohorts.get("wave4-extra", 0) != 23:
        errors.append(
            f"before/after: {cohorts.get('wave4-extra', 0)} wave4-extra rows, "
            "want 23"
        )
    if cohorts.get("wave4-regression", 0) != 1:
        errors.append(
            f"before/after: {cohorts.get('wave4-regression', 0)} "
            "wave4-regression rows, want 1"
        )
    regressions = [row for row in rows if row.get("regression") == "1"]
    for row in regressions:
        errors.append(
            f"before/after: regression {row.get('sha256', '')[:12]} "
            f"{row.get('before_status')} -> {row.get('after_status')}"
        )
    return errors


def check_diag(path: Path) -> tuple[list[str], dict[str, object]]:
    """Validate one diagnosis CSV; returns ``(failures, summary)``."""
    rows = _read_csv(path)
    return _validate_diag(rows), {
        "rows": len(rows),
        "cohorts": dict(Counter(row.get("cohort") for row in rows)),
        "classes": dict(
            sorted(Counter(row.get("root_cause_class") for row in rows).items())
        ),
    }


def check_before_after(path: Path) -> tuple[list[str], dict[str, object]]:
    """Validate one before/after CSV; returns ``(failures, summary)``."""
    rows = _read_csv(path)
    summary = _summary([], rows)
    return _validate_before_after(rows), summary


def _summary(
    diag: list[dict[str, str]], pairs: list[dict[str, str]]
) -> dict[str, object]:
    diag_classes = Counter(row["root_cause_class"] for row in diag)
    cohorts = Counter(row["cohort"] for row in pairs)
    exact_before = Counter(
        row["cohort"] for row in pairs if row.get("before_status") == SUCCESS
    )
    exact_after = Counter(
        row["cohort"] for row in pairs if row.get("after_status") == SUCCESS
    )
    recovered = sum(int(row["recovered"]) for row in pairs)
    regressions = sum(int(row["regression"]) for row in pairs)
    # The other 389 pilot parts are unchanged by this ticket (the 60-part
    # regression sample plus the 88 committed failures cover the rest).
    pilot_after = (
        PILOT_BEFORE
        + exact_after.get("edge", 0)
        + exact_after.get("rule2", 0)
    )
    pilot_recovered = sum(
        int(row["recovered"])
        for row in pairs
        if row.get("cohort") in ("edge", "rule2", "regression")
    )
    return {
        "diag_rows": len(diag),
        "diag_classes": dict(sorted(diag_classes.items())),
        "cohorts": dict(cohorts),
        "exact_before": dict(exact_before),
        "exact_after": dict(exact_after),
        "recovered": recovered,
        "pilot_recovered": pilot_recovered,
        "regressions": regressions,
        "pilot_after": pilot_after,
        "pilot_parts": PILOT_PARTS,
    }


def _print_summary(
    diag: list[dict[str, str]], pairs: list[dict[str, str]]
) -> None:
    summary = _summary(diag, pairs)
    print(f"diag rows: {summary['diag_rows']}")
    for cohort in ("edge", "rule2"):
        counts = Counter(
            row["root_cause_class"] for row in diag if row["cohort"] == cohort
        )
        print(f"  {cohort} root causes: {sum(counts.values())} parts")
        for name, count in sorted(counts.items()):
            print(f"    {name}: {count}")
    print(f"before/after rows: {len(pairs)}")
    for cohort in ("edge", "rule2", "regression"):
        selected = [row for row in pairs if row["cohort"] == cohort]
        before = sum(row["before_status"] == SUCCESS for row in selected)
        after = sum(row["after_status"] == SUCCESS for row in selected)
        recovered = sum(int(row["recovered"]) for row in selected)
        print(
            f"  {cohort}: {len(selected)} parts, measured before {before} "
            f"exact, after {after} exact, recovered {recovered}"
        )
    print(
        f"pilot exact-valid: {PILOT_BEFORE}/{PILOT_PARTS} -> "
        f"{summary['pilot_after']}/{PILOT_PARTS}; "
        f"pilot recovered {summary['pilot_recovered']} "
        f"(all measured {summary['recovered']}), "
        f"regressions {summary['regressions']}"
    )


def _selftest() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        diag_path = root / "diag.csv"
        pair_path = root / "pairs.csv"
        with diag_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=DIAG_COLUMNS, lineterminator="\n"
            )
            writer.writeheader()
            for index in range(56):
                writer.writerow(
                    {
                        "sha256": f"edge{index:03d}",
                        "cohort": "edge",
                        "committed_cause": EDGE_CAUSE,
                        "measured_status": "emitter_refused",
                        "root_cause_class": "parallel-cylinder-tangent",
                        "occt_statuses": "",
                    }
                )
            for index in range(32):
                writer.writerow(
                    {
                        "sha256": f"rule{index:03d}",
                        "cohort": "rule2",
                        "committed_cause": "BRepCheck_CheckFail",
                        "measured_status": "validation_failed",
                        "root_cause_class": "unorientable-shape",
                        "occt_statuses": "BRepCheck_UnorientableShape",
                    }
                )
            for index in range(23):
                writer.writerow(
                    {
                        "sha256": f"wave{index:03d}",
                        "cohort": "wave4-extra",
                        "committed_cause": "BRepCheck_CheckFail",
                        "measured_status": "validation_failed",
                        "root_cause_class": "checkfail-topology",
                        "occt_statuses": "BRepCheck_CheckFail",
                    }
                )
            writer.writerow(
                {
                    "sha256": "wave4reg000",
                    "cohort": "wave4-regression",
                    "committed_cause": EDGE_CAUSE,
                    "measured_status": "emitter_refused",
                    "root_cause_class": "parallel-cylinder-tangent",
                    "occt_statuses": "",
                }
            )
        with pair_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=BEFORE_AFTER_COLUMNS, lineterminator="\n"
            )
            writer.writeheader()
            for index in range(56):
                writer.writerow(
                    {
                        "sha256": f"edge{index:03d}",
                        "cohort": "edge",
                        "committed_cause": EDGE_CAUSE,
                        "before_status": "emitter_refused",
                        "after_status": SUCCESS if index < 54 else "emitter_refused",
                        "recovered": int(index < 54),
                        "regression": 0,
                    }
                )
            for index in range(32):
                writer.writerow(
                    {
                        "sha256": f"rule{index:03d}",
                        "cohort": "rule2",
                        "committed_cause": "BRepCheck_CheckFail",
                        "before_status": "validation_failed",
                        "after_status": SUCCESS if index < 21 else "validation_failed",
                        "recovered": int(index < 21),
                        "regression": 0,
                    }
                )
            for index in range(60):
                writer.writerow(
                    {
                        "sha256": f"reg{index:03d}",
                        "cohort": "regression",
                        "committed_cause": SUCCESS,
                        "before_status": SUCCESS,
                        "after_status": SUCCESS,
                        "recovered": 0,
                        "regression": 0,
                    }
                )
            for index in range(23):
                writer.writerow(
                    {
                        "sha256": f"wave{index:03d}",
                        "cohort": "wave4-extra",
                        "committed_cause": "BRepCheck_CheckFail",
                        "before_status": "validation_failed",
                        "after_status": SUCCESS if index < 5 else "validation_failed",
                        "recovered": int(index < 5),
                        "regression": 0,
                    }
                )
            writer.writerow(
                {
                    "sha256": "wave4reg000",
                    "cohort": "wave4-regression",
                    "committed_cause": EDGE_CAUSE,
                    "before_status": "emitter_refused",
                    "after_status": SUCCESS,
                    "recovered": 1,
                    "regression": 0,
                }
            )
        diag = _read_csv(diag_path)
        pairs = _read_csv(pair_path)
        errors = _validate_diag(diag) + _validate_before_after(pairs)
        if errors:
            failures.extend(errors)
        summary = _summary(diag, pairs)
        if summary["pilot_after"] != PILOT_BEFORE + 54 + 21:
            failures.append(
                f"pilot arithmetic: {summary['pilot_after']} != "
                f"{PILOT_BEFORE + 75}"
            )
        if summary["regressions"] != 0:
            failures.append("synthetic population reports a regression")
        # Corrupt one flag and one cohort: the checks must catch both.
        broken = [dict(row) for row in pairs]
        broken[0]["recovered"] = "0"
        if not _validate_before_after(broken):
            failures.append("recovered-flag mutation was not detected")
        broken = [dict(row) for row in pairs]
        broken[0]["cohort"] = "rule2"
        if not _validate_before_after(broken):
            failures.append("cohort mutation was not detected")
        broken_diag = [dict(row) for row in diag]
        broken_diag[0]["root_cause_class"] = "invented"
        if not _validate_diag(broken_diag):
            failures.append("unknown root-cause mutation was not detected")
    if failures:
        for message in failures:
            print(f"SELFTEST FAILED: {message}", file=sys.stderr)
        return 1
    print("selftest ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diag", type=Path, default=DEFAULT_DIAG)
    parser.add_argument(
        "--before-after", type=Path, default=DEFAULT_BEFORE_AFTER
    )
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if not args.diag.is_file() or not args.before_after.is_file():
        print(
            f"missing CSVs: {args.diag} / {args.before_after}", file=sys.stderr
        )
        return 1
    diag = _read_csv(args.diag)
    pairs = _read_csv(args.before_after)
    errors = _validate_diag(diag) + _validate_before_after(pairs)
    if args.summary:
        _print_summary(diag, pairs)
    if errors:
        for message in errors:
            print(f"FAILED: {message}", file=sys.stderr)
        return 1
    print(
        f"ok: {len(diag)} diagnosis rows, {len(pairs)} before/after rows",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
