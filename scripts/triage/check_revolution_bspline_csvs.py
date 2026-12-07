#!/usr/bin/env python3
"""Hygiene and arithmetic check for the cp-08c revolution/B-spline CSVs.

Validates the three committed artifacts:

* ``docs/evidence/data/revolution-bspline-before-after.csv`` — the dev
  parts whose dyn-27 rejected faces carry a revolution and/or B-spline
  family and that were not exact in wave 5, with before/after status;
* ``docs/evidence/data/revolution-bspline-failure-classes.csv`` — the
  after-failure classes per subset;
* ``docs/evidence/data/revolution-bspline-regression-sample.csv`` — the
  deterministic 80-part previously-exact sample.

The checker recomputes the population from the committed dyn-27, wave-5
and manifest CSVs, so a stale or hand-edited population fails.  A staged
CSV may omit one complete subset (the revolution-only commit); it may
never publish a partial subset or a ``not-run`` row.

Usage::

    python scripts/triage/check_revolution_bspline_csvs.py --selftest
    python scripts/triage/check_revolution_bspline_csvs.py
    python scripts/triage/check_revolution_bspline_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BEFORE_AFTER = (
    _REPO_ROOT / "docs/evidence/data/revolution-bspline-before-after.csv"
)
DEFAULT_CLASSES = (
    _REPO_ROOT / "docs/evidence/data/revolution-bspline-failure-classes.csv"
)
DEFAULT_REGRESSION = (
    _REPO_ROOT / "docs/evidence/data/revolution-bspline-regression-sample.csv"
)
DEFAULT_WAVE5 = _REPO_ROOT / "docs/evidence/data/exact-step-wave5-dev-parts.csv"
DEFAULT_DYN27 = _REPO_ROOT / "docs/evidence/data/unfitted-faces-per-part.csv"
DEFAULT_MANIFEST = _REPO_ROOT / "manifests/corpus-manifest.csv"

BEFORE_AFTER_COLUMNS = (
    "subset",
    "part_id",
    "family",
    "wave5_status",
    "before_exact",
    "after_status",
    "after_exact",
    "failure_class",
    "surfaces",
    "local_path",
)
CLASS_COLUMNS = (
    "subset",
    "failure_class",
    "count",
    "pct",
    "sample_part_ids",
)
REGRESSION_COLUMNS = (
    "stratum",
    "part_id",
    "wave5_status",
    "before_exact",
    "after_status",
    "after_exact",
    "failure_class",
    "surfaces",
    "local_path",
)
SUBSET_LABELS = frozenset({"revolution", "bspline", "revolution+bspline"})
STRATA = ("planar", "cylinder", "cone", "sphere-torus")


class CheckError(ValueError):
    """A CSV violates its documented contract."""


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        columns = tuple(reader.fieldnames or ())
        rows = list(reader)
    return rows if columns else []


def _header(path: Path) -> tuple[str, ...]:
    with path.open(newline="", encoding="utf-8") as handle:
        return tuple(csv.DictReader(handle).fieldnames or ())


def _as_int(value: object, label: str) -> int:
    text = str(value).strip()
    if text not in {"0", "1"}:
        raise CheckError(f"{label}: expected 0/1, got {value!r}")
    return int(text)


def recompute_population(
    wave5_path: Path = DEFAULT_WAVE5,
    dyn27_path: Path = DEFAULT_DYN27,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    wave5 = _read_csv(wave5_path)
    dyn27 = _read_csv(dyn27_path)
    manifest = _read_csv(manifest_path)
    wave5_by_id = {row["sha256"]: row for row in wave5}
    dev_manifest = {
        row["sha256"]: row
        for row in manifest
        if row.get("kind") == "part" and row.get("split") == "dev"
    }
    revolution: list[str] = []
    bspline: list[str] = []
    for row in dyn27:
        part_id = row.get("sha256", "")
        before = wave5_by_id.get(part_id)
        if before is None or before.get("status") == "exact_ok":
            continue
        if part_id not in dev_manifest:
            continue
        families = row.get("family_counts", "")
        if "revolution=" in families:
            revolution.append(part_id)
        if "bspline=" in families:
            bspline.append(part_id)
    revolution_set = set(revolution)
    bspline_set = set(bspline)
    labels: dict[str, str] = {}
    for part_id in revolution_set | bspline_set:
        if part_id in revolution_set and part_id in bspline_set:
            labels[part_id] = "revolution+bspline"
        elif part_id in revolution_set:
            labels[part_id] = "revolution"
        else:
            labels[part_id] = "bspline"

    def stratum(row: dict[str, str]) -> str:
        def count(name: str) -> int:
            return int(row.get(name) or 0)

        if count("n_spheres") or count("n_tori"):
            return "sphere-torus"
        if count("n_cones"):
            return "cone"
        if count("n_faces") and count("n_planes") == count("n_faces"):
            return "planar"
        if count("n_cylinders"):
            return "cylinder"
        return "other"

    sample = _regression_sample(wave5, dev_manifest, stratum)
    return {
        "wave5": wave5_by_id,
        "manifest": dev_manifest,
        "labels": labels,
        "revolution": revolution,
        "bspline": bspline,
        "union": sorted(revolution_set | bspline_set),
        "regression": [row["sha256"] for row in sample],
        "strata": {row["sha256"]: stratum(row) for row in sample},
    }


def _regression_sample(
    wave5: Sequence[dict[str, str]],
    dev_manifest: dict[str, dict[str, str]],
    stratum,
) -> list[dict[str, str]]:
    import hashlib

    exact = [
        row
        for row in wave5
        if row.get("status") == "exact_ok" and row["sha256"] in dev_manifest
    ]
    by_stratum: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in exact:
        by_stratum[stratum(row)].append(row)
    for key in by_stratum:
        by_stratum[key].sort(
            key=lambda row: hashlib.sha256(
                f"reg{row['sha256']}".encode()
            ).hexdigest()
        )
    quotas = {"planar": 20, "cylinder": 20, "cone": 20, "sphere-torus": 9}
    sample: list[dict[str, str]] = []
    for key in STRATA:
        sample.extend(by_stratum.get(key, [])[: quotas[key]])
    pools = {
        key: list(by_stratum.get(key, [])[quotas[key] :]) for key in STRATA
    }
    while len(sample) < 80:
        progressed = False
        for key in STRATA:
            if pools[key] and len(sample) < 80:
                sample.append(pools[key].pop(0))
                progressed = True
        if not progressed:
            break
    return sample


def _check_before_after(
    rows: Sequence[dict[str, str]],
    population: dict[str, Any] | None,
) -> dict[str, Any]:
    if not rows:
        raise CheckError("before/after CSV has no rows")
    seen: set[str] = set()
    summary: dict[str, Any] = defaultdict(
        lambda: {"n": 0, "before": 0, "after": 0}
    )
    for index, row in enumerate(rows, start=2):
        part_id = row.get("part_id", "")
        if not part_id:
            raise CheckError(f"row {index}: empty part_id")
        if part_id in seen:
            raise CheckError(f"row {index}: duplicate part_id {part_id}")
        seen.add(part_id)
        subset = row.get("subset", "")
        if subset not in SUBSET_LABELS:
            raise CheckError(f"row {index}: unknown subset {subset!r}")
        if row.get("family", "") != subset:
            raise CheckError(
                f"row {index}: family {row.get('family')!r} != subset {subset!r}"
            )
        before = _as_int(row.get("before_exact"), f"row {index} before_exact")
        after = _as_int(row.get("after_exact"), f"row {index} after_exact")
        status = row.get("after_status", "")
        if after != (1 if status == "exact_ok" else 0):
            raise CheckError(
                f"row {index}: after_exact {after} != status {status!r}"
            )
        if row.get("before_exact") == "1":
            raise CheckError(f"row {index}: before_exact must be 0")
        if row.get("wave5_status") == "exact_ok":
            raise CheckError(f"row {index}: wave-5 status is exact_ok")
        if status == "not-run":
            raise CheckError(f"row {index}: not-run row in a published CSV")
        failure = row.get("failure_class", "")
        if after == 1 and failure:
            raise CheckError(f"row {index}: exact row carries failure {failure!r}")
        if after == 0 and not failure:
            raise CheckError(f"row {index}: failed row has no failure class")
        bucket = summary[subset]
        bucket["n"] += 1
        bucket["before"] += before
        bucket["after"] += after

    if population is not None:
        expected = population["labels"]
        published_ids = set(seen)
        extra = sorted(published_ids - set(expected))
        if extra:
            raise CheckError(
                "before/after contains non-population parts: "
                f"{extra[:5]}"
            )
        published_labels = {expected[part_id] for part_id in published_ids}
        if not published_labels:
            raise CheckError("before/after CSV publishes no subset")
        for label in published_labels:
            expected_ids = {
                part_id
                for part_id, expected_label in expected.items()
                if expected_label == label
            }
            missing = sorted(expected_ids - published_ids)
            if missing:
                raise CheckError(
                    f"{label}: partial subset, missing={missing[:5]}"
                )
        for row in rows:
            expected_label = expected[row["part_id"]]
            if row["subset"] != expected_label:
                raise CheckError(
                    f"{row['part_id']}: subset {row['subset']!r} "
                    f"but dyn-27 says {expected_label!r}"
                )
    return {key: dict(value) for key, value in summary.items()}


def _check_classes(
    rows: Sequence[dict[str, str]],
    before_after: Sequence[dict[str, str]],
) -> dict[str, Any]:
    if not rows:
        raise CheckError("failure-classes CSV has no rows")
    expected_columns = CLASS_COLUMNS
    if tuple(rows[0]) != expected_columns:
        raise CheckError(
            f"failure-classes columns {tuple(rows[0])} != {expected_columns}"
        )
    actual: Counter[tuple[str, str]] = Counter()
    for index, row in enumerate(rows, start=2):
        key = (row.get("subset", ""), row.get("failure_class", ""))
        count = int(row.get("count") or 0)
        if count < 0:
            raise CheckError(f"row {index}: negative count")
        actual[key] += count
        pct = float(row.get("pct") or 0.0)
        if not 0.0 <= pct <= 100.0:
            raise CheckError(f"row {index}: pct out of range")
    expected: Counter[tuple[str, str]] = Counter()
    for row in before_after:
        subset = row["subset"]
        failure = row["failure_class"] or "(none)"
        expected[(subset, failure)] += 1
    if actual != expected:
        raise CheckError(
            f"failure-class counts do not match before/after rows: "
            f"extra={dict(actual - expected)} missing={dict(expected - actual)}"
        )
    by_subset: dict[str, Counter[str]] = defaultdict(Counter)
    for (subset, failure), count in actual.items():
        by_subset[subset][failure] += count
    for subset, counts in by_subset.items():
        total = sum(counts.values())
        for row in rows:
            if row["subset"] != subset:
                continue
            pct = float(row.get("pct") or 0.0)
            want = int(row["count"]) / total * 100.0
            if abs(pct - want) > 5e-4:
                raise CheckError(
                    f"{subset}/{row['failure_class']}: pct {pct} != {want:.4f}"
                )
    return {
        "by_subset": {key: dict(value) for key, value in by_subset.items()},
    }


def _check_regression(
    rows: Sequence[dict[str, str]],
    population: dict[str, Any] | None,
) -> dict[str, Any]:
    if not rows:
        raise CheckError("regression CSV has no rows")
    seen: set[str] = set()
    strata: Counter[str] = Counter()
    regressions = 0
    for index, row in enumerate(rows, start=2):
        part_id = row.get("part_id", "")
        if not part_id or part_id in seen:
            raise CheckError(f"row {index}: missing/duplicate part_id")
        seen.add(part_id)
        stratum = row.get("stratum", "")
        if stratum not in STRATA:
            raise CheckError(f"row {index}: unknown stratum {stratum!r}")
        strata[stratum] += 1
        before = _as_int(row.get("before_exact"), f"row {index} before_exact")
        after = _as_int(row.get("after_exact"), f"row {index} after_exact")
        if before != 1:
            raise CheckError(f"row {index}: regression row was not exact before")
        if after != (1 if row.get("after_status") == "exact_ok" else 0):
            raise CheckError(f"row {index}: after flag/status mismatch")
        if row.get("after_status") == "not-run":
            raise CheckError(f"row {index}: not-run row in a published CSV")
        if before == 1 and after == 0:
            regressions += 1
    if len(rows) != 80:
        raise CheckError(f"regression sample has {len(rows)} rows, want 80")
    if population is not None:
        expected_ids = set(population["regression"])
        if seen != expected_ids:
            raise CheckError(
                "regression sample ids differ from the deterministic selection: "
                f"missing={sorted(expected_ids - seen)[:5]} "
                f"extra={sorted(seen - expected_ids)[:5]}"
            )
        for row in rows:
            want = population["strata"][row["part_id"]]
            if row["stratum"] != want:
                raise CheckError(
                    f"{row['part_id']}: stratum {row['stratum']!r} != {want!r}"
                )
    return {
        "n": len(rows),
        "exact": sum(1 for row in rows if row["after_exact"] == "1"),
        "regressions": regressions,
        "strata": dict(sorted(strata.items())),
    }


def validate_csvs(
    before_after_path: Path = DEFAULT_BEFORE_AFTER,
    classes_path: Path = DEFAULT_CLASSES,
    regression_path: Path = DEFAULT_REGRESSION,
    *,
    population: dict[str, Any] | None = None,
) -> dict[str, Any]:
    for path, columns in (
        (before_after_path, BEFORE_AFTER_COLUMNS),
        (classes_path, CLASS_COLUMNS),
        (regression_path, REGRESSION_COLUMNS),
    ):
        if not path.is_file():
            raise CheckError(f"missing CSV: {path}")
        actual = _header(path)
        if actual != columns:
            raise CheckError(f"{path.name}: header {actual} != {columns}")
    before_after = _read_csv(before_after_path)
    classes = _read_csv(classes_path)
    regression = _read_csv(regression_path)
    if population is None:
        population = recompute_population()
    summary = _check_before_after(before_after, population)
    class_summary = _check_classes(classes, before_after)
    regression_summary = _check_regression(regression, population)
    failure_counts: Counter[str] = Counter()
    for counts in class_summary["by_subset"].values():
        for failure, count in counts.items():
            failure_counts[failure] += count
    touching: dict[str, dict[str, int]] = {}
    for name, token in (
        ("revolution", "revolution"),
        ("bspline", "bspline"),
        ("union", None),
    ):
        selected = [
            row
            for row in before_after
            if token is None or token in row["subset"]
        ]
        touching[name] = {
            "n": len(selected),
            "exact": sum(1 for row in selected if row["after_exact"] == "1"),
        }
    return {
        "before_after": summary,
        "touching": touching,
        "classes": dict(failure_counts),
        "regression": regression_summary,
    }


def _selftest() -> None:
    with tempfile.TemporaryDirectory(prefix="cp08c-csvs-") as directory:
        root = Path(directory)
        before_after = root / "before-after.csv"
        classes = root / "classes.csv"
        regression = root / "regression.csv"
        ba_rows = [
            {
                "subset": "revolution",
                "part_id": "a" * 64,
                "family": "revolution",
                "wave5_status": "emitter_refused",
                "before_exact": "0",
                "after_status": "exact_ok",
                "after_exact": "1",
                "failure_class": "",
                "surfaces": "SURFACE_OF_REVOLUTION=1",
                "local_path": "a.CATPart",
            },
            {
                "subset": "bspline",
                "part_id": "b" * 64,
                "family": "bspline",
                "wave5_status": "emitter_refused",
                "before_exact": "0",
                "after_status": "emitter_refused",
                "after_exact": "0",
                "failure_class": "unfitted-faces",
                "surfaces": "",
                "local_path": "b.CATPart",
            },
        ]
        class_rows = [
            {
                "subset": "revolution",
                "failure_class": "(none)",
                "count": "1",
                "pct": "100.0000",
                "sample_part_ids": "a" * 64,
            },
            {
                "subset": "bspline",
                "failure_class": "unfitted-faces",
                "count": "1",
                "pct": "100.0000",
                "sample_part_ids": "b" * 64,
            },
        ]
        regression_rows = [
            {
                "stratum": "planar",
                "part_id": "c" * 64,
                "wave5_status": "exact_ok",
                "before_exact": "1",
                "after_status": "exact_ok",
                "after_exact": "1",
                "failure_class": "",
                "surfaces": "PLANE=6",
                "local_path": "c.CATPart",
            }
        ]
        _write(before_after, BEFORE_AFTER_COLUMNS, ba_rows)
        _write(classes, CLASS_COLUMNS, class_rows)
        _write(regression, REGRESSION_COLUMNS, regression_rows)
        # Population-free selftest covers row arithmetic, not the 80-sample
        # total; inject 80 regression rows so _check_regression can run.
        regression_rows = []
        for index in range(80):
            regression_rows.append(
                {
                    "stratum": "planar" if index < 20 else "cylinder",
                    "part_id": f"{index:064x}",
                    "wave5_status": "exact_ok",
                    "before_exact": "1",
                    "after_status": "exact_ok",
                    "after_exact": "1",
                    "failure_class": "",
                    "surfaces": "PLANE=6",
                    "local_path": "x.CATPart",
                }
            )
        _write(regression, REGRESSION_COLUMNS, regression_rows)
        # _check_before_after/classes run without the source population.
        _check_before_after(ba_rows, None)
        _check_classes(class_rows, ba_rows)
        _check_regression(regression_rows, None)
        broken = [dict(row) for row in ba_rows]
        broken[1]["after_exact"] = "1"
        try:
            _check_before_after(broken, None)
        except CheckError:
            pass
        else:  # pragma: no cover - the assertion is the selftest
            raise CheckError("selftest: corrupted after flag was accepted")


def _write(path: Path, columns: Sequence[str], rows: Sequence[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--before-after", type=Path, default=DEFAULT_BEFORE_AFTER)
    parser.add_argument("--classes", type=Path, default=DEFAULT_CLASSES)
    parser.add_argument("--regression", type=Path, default=DEFAULT_REGRESSION)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.selftest:
        _selftest()
        print("selftest OK: cp-08c CSV arithmetic")
        return 0
    try:
        result = validate_csvs(
            args.before_after, args.classes, args.regression
        )
    except CheckError as error:
        print(f"check: FAIL: {error}", file=sys.stderr)
        return 1
    if args.summary:
        print(json.dumps(result, indent=2, sort_keys=True))
        for subset in sorted(result["before_after"]):
            bucket = result["before_after"][subset]
            print(
                f"{subset}: {bucket['n']} parts, exact before "
                f"{bucket['before']}, after {bucket['after']}"
            )
        for name in ("revolution", "bspline", "union"):
            bucket = result["touching"][name]
            print(
                f"{name} subset: {bucket['exact']}/{bucket['n']} exact-valid"
            )
        regression = result["regression"]
        print(
            f"regression sample: {regression['n']} parts, "
            f"{regression['exact']} exact, {regression['regressions']} regressions"
        )
        print(
            "remaining failure classes: "
            + ", ".join(
                f"{name}:{count}" for name, count in result["classes"].items()
            )
        )
    else:
        print(
            "check OK: "
            + ", ".join(
                f"{subset} {bucket['after']}/{bucket['n']}"
                for subset, bucket in sorted(result["before_after"].items())
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
