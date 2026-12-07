#!/usr/bin/env python3
"""Hygiene/arithmetic check for the dyn-53 free-form-fit CSVs.

The committed family is two files:

* ``freeform-fit-parts.csv`` -- one row per analysed dev part, carrying
  the encoded per-class face/fitted counts, per-class fitted maxima and
  the part-level all-fitted/target-fitted flags;
* ``freeform-fit-summary.csv`` -- one row per target class plus ``all``,
  exactly recomputable from the per-part rows.

No corpus and no ``catpart`` import: this is pure CSV arithmetic so it
runs in CI and in ``tests/test_freeform_fit_csvs.py``.

Usage::

    check_freeform_fit_csvs.py            # check the committed CSVs
    check_freeform_fit_csvs.py --summary  # print the class table
    check_freeform_fit_csvs.py --selftest # synthetic positive/negative
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "freeform-fit-parts.csv"
SUMMARY = DATA / "freeform-fit-summary.csv"

TARGET_CLASSES = ("c_fillet_blend", "d_freeform", "unexplained")
ALL_CLASSES = (
    "a_over_merged",
    "b_sliver",
    "c_fillet_blend",
    "d_freeform",
    "e_tessellation",
    "f_fit_failure",
    "unexplained",
)
SUMMARY_ORDER = (*TARGET_CLASSES, "all")

PARTS_HEADER = (
    "sha256",
    "ceiling_class",
    "classes",
    "n_none_faces",
    "n_target_faces",
    "n_fitted_all",
    "n_fitted_target",
    "class_counts",
    "class_fitted_counts",
    "class_fit_max_mm",
    "class_fit_rms_max_mm",
    "class_elapsed_s",
    "all_fitted",
    "target_fitted",
    "max_mm",
    "rms_mm",
    "elapsed_s",
    "status",
    "detail",
)
SUMMARY_HEADER = (
    "class",
    "description",
    "n_faces",
    "n_fitted",
    "fit_rate_pct",
    "n_parts",
    "parts_all_fitted",
    "max_mm_max",
    "rms_max",
    "elapsed_s",
)


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _int(text: Any) -> int:
    try:
        return int(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"expected an integer, got {text!r}") from exc


def _float(text: Any, *, allow_empty: bool = False) -> float | None:
    if text in ("", None):
        if allow_empty:
            return None
        raise ValueError("expected a number, got an empty cell")
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"expected a finite number, got {text!r}")
    return value


def _decode_map(text: str, *, numeric: type = int) -> dict[str, float]:
    decoded: dict[str, float] = {}
    for part in text.split(";"):
        if not part:
            continue
        key, _, value = part.partition("=")
        try:
            decoded[key] = numeric(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"bad map entry {part!r} in {text!r}"
            ) from exc
    return decoded


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    return f"{float(value):.9g}"


# ---------------------------------------------------------------------------
# Per-part checks
# ---------------------------------------------------------------------------


def check_parts(parts: Sequence[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    if not parts:
        return ["parts CSV is empty"]
    for index, row in enumerate(parts):
        label = f"parts[{index}]"
        missing = set(PARTS_HEADER) - set(row)
        if missing:
            errors.append(f"{label}: missing columns {sorted(missing)}")
            continue
        sha = row["sha256"]
        if len(sha) != 64 or any(
            character not in "0123456789abcdef" for character in sha
        ):
            errors.append(f"{label}: bad sha256 {sha!r}")
        if sha in seen:
            errors.append(f"{label}: duplicate sha256 {sha}")
        seen.add(sha)
        if row["status"] != "analyzed":
            errors.append(f"{label}: status {row['status']!r}")
        classes = {value for value in row["classes"].split(";") if value}
        if not classes:
            errors.append(f"{label}: no classes")
        if not classes & set(TARGET_CLASSES):
            errors.append(f"{label}: no target class in {sorted(classes)}")
        unknown = classes - set(ALL_CLASSES)
        if unknown:
            errors.append(f"{label}: unknown classes {sorted(unknown)}")
        try:
            n_none = _int(row["n_none_faces"])
            n_target = _int(row["n_target_faces"])
            n_fitted_all = _int(row["n_fitted_all"])
            n_fitted_target = _int(row["n_fitted_target"])
            counts = _decode_map(row["class_counts"])
            fitted = _decode_map(row["class_fitted_counts"])
            maxima = _decode_map(row["class_fit_max_mm"], numeric=float)
            rms_max = _decode_map(
                row["class_fit_rms_max_mm"], numeric=float
            )
            elapsed = _decode_map(row["class_elapsed_s"], numeric=float)
            part_max = _float(row["max_mm"], allow_empty=True)
            part_rms = _float(row["rms_mm"], allow_empty=True)
            part_elapsed = _float(row["elapsed_s"])
        except ValueError as exc:
            errors.append(f"{label}: {exc}")
            continue
        if min(n_none, n_target, n_fitted_all, n_fitted_target) < 0:
            errors.append(f"{label}: negative face count")
        if n_target > n_none:
            errors.append(f"{label}: n_target ({n_target}) > n_none ({n_none})")
        if n_fitted_all > n_none:
            errors.append(
                f"{label}: n_fitted_all ({n_fitted_all}) > n_none ({n_none})"
            )
        if n_fitted_target > n_target:
            errors.append(
                f"{label}: n_fitted_target ({n_fitted_target}) > "
                f"n_target ({n_target})"
            )
        if any(value < 0 for value in counts.values()):
            errors.append(f"{label}: negative class count")
        if any(value < 0 for value in fitted.values()):
            errors.append(f"{label}: negative fitted class count")
        if sum(int(value) for value in counts.values()) != n_none:
            errors.append(f"{label}: class counts do not sum to n_none")
        if sum(int(value) for value in fitted.values()) != n_fitted_all:
            errors.append(
                f"{label}: fitted class counts do not sum to n_fitted_all"
            )
        target_faces = sum(
            int(counts.get(name, 0.0)) for name in TARGET_CLASSES
        )
        target_fitted = sum(
            int(fitted.get(name, 0.0)) for name in TARGET_CLASSES
        )
        if target_faces != n_target:
            errors.append(
                f"{label}: target class counts sum to {target_faces}, "
                f"expected {n_target}"
            )
        if target_fitted != n_fitted_target:
            errors.append(
                f"{label}: target fitted counts sum to {target_fitted}, "
                f"expected {n_fitted_target}"
            )
        expected_all = "yes" if n_none > 0 and n_fitted_all == n_none else "no"
        if row["all_fitted"] != expected_all:
            errors.append(
                f"{label}: all_fitted={row['all_fitted']!r}, "
                f"expected {expected_all!r}"
            )
        expected_target = (
            "yes"
            if n_target > 0 and n_fitted_target == n_target
            else "no"
        )
        if row["target_fitted"] != expected_target:
            errors.append(
                f"{label}: target_fitted={row['target_fitted']!r}, "
                f"expected {expected_target!r}"
            )
        for name, value in maxima.items():
            if name not in counts:
                errors.append(
                    f"{label}: fit max for class {name!r} without a face count"
                )
            if value < 0.0:
                errors.append(f"{label}: negative fit max for {name}")
        for name, value in rms_max.items():
            if name not in counts:
                errors.append(
                    f"{label}: fit rms for class {name!r} without a face count"
                )
            if value < 0.0:
                errors.append(f"{label}: negative fit rms for {name}")
        if part_max is not None and part_max < 0.0:
            errors.append(f"{label}: negative part max")
        if part_rms is not None and part_rms < 0.0:
            errors.append(f"{label}: negative part rms")
        if part_elapsed < 0.0:
            errors.append(f"{label}: negative elapsed")
        if part_elapsed + 1e-9 < sum(elapsed.values()):
            errors.append(
                f"{label}: part elapsed {part_elapsed} < class elapsed sum "
                f"{sum(elapsed.values())}"
            )
    return errors


# ---------------------------------------------------------------------------
# Summary recomputation
# ---------------------------------------------------------------------------


def summary_from_parts(
    parts: Sequence[dict[str, str]],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for target_class in SUMMARY_ORDER:
        if target_class == "all":
            selected = list(parts)
        else:
            selected = [
                row
                for row in parts
                if int(
                    _decode_map(row["class_counts"]).get(target_class, 0)
                )
                > 0
            ]
        class_counts = [
            _decode_map(row["class_counts"]) for row in selected
        ]
        fitted_counts = [
            _decode_map(row["class_fitted_counts"]) for row in selected
        ]
        maxima = [
            _decode_map(row["class_fit_max_mm"], numeric=float)
            for row in selected
        ]
        rms_maxima = [
            _decode_map(row["class_fit_rms_max_mm"], numeric=float)
            for row in selected
        ]
        elapsed_maps = [
            _decode_map(row["class_elapsed_s"], numeric=float)
            for row in selected
        ]
        if target_class == "all":
            faces = sum(
                sum(int(counts.get(name, 0)) for name in TARGET_CLASSES)
                for counts in class_counts
            )
            fitted = sum(
                sum(int(counts.get(name, 0)) for name in TARGET_CLASSES)
                for counts in fitted_counts
            )
            max_values = [
                value
                for mapping in maxima
                for name, value in mapping.items()
                if name in TARGET_CLASSES
            ]
            rms_values = [
                value
                for mapping in rms_maxima
                for name, value in mapping.items()
                if name in TARGET_CLASSES
            ]
            elapsed = sum(
                value
                for mapping in elapsed_maps
                for name, value in mapping.items()
                if name in TARGET_CLASSES
            )
        else:
            faces = sum(
                int(counts.get(target_class, 0)) for counts in class_counts
            )
            fitted = sum(
                int(counts.get(target_class, 0))
                for counts in fitted_counts
            )
            max_values = [
                mapping[target_class]
                for mapping in maxima
                if target_class in mapping
            ]
            rms_values = [
                mapping[target_class]
                for mapping in rms_maxima
                if target_class in mapping
            ]
            elapsed = sum(
                mapping.get(target_class, 0.0) for mapping in elapsed_maps
            )
        rows.append(
            {
                "class": target_class,
                "description": "",
                "n_faces": str(faces),
                "n_fitted": str(fitted),
                "fit_rate_pct": _fmt(
                    100.0 * fitted / faces if faces else 0.0
                ),
                "n_parts": str(len(selected)),
                "parts_all_fitted": str(
                    sum(
                        1
                        for row in selected
                        if row.get("all_fitted") == "yes"
                    )
                ),
                "max_mm_max": _fmt(max(max_values) if max_values else None),
                "rms_max": _fmt(max(rms_values) if rms_values else None),
                "elapsed_s": _fmt(elapsed),
            }
        )
    return rows


def check_summary(
    parts: Sequence[dict[str, str]],
    summary: Sequence[dict[str, str]],
) -> list[str]:
    errors: list[str] = []
    if not summary:
        return ["summary CSV is empty"]
    expected = summary_from_parts(parts)
    if [row["class"] for row in summary] != [
        row["class"] for row in expected
    ]:
        errors.append(
            "summary class order must be "
            f"{[row['class'] for row in expected]}, got "
            f"{[row['class'] for row in summary]}"
        )
        return errors
    for actual, wanted in zip(summary, expected):
        label = f"summary[{wanted['class']}]"
        missing = set(SUMMARY_HEADER) - set(actual)
        if missing:
            errors.append(f"{label}: missing columns {sorted(missing)}")
            continue
        if not actual["description"]:
            errors.append(f"{label}: empty description")
        for key in SUMMARY_HEADER:
            if key in {"class", "description"}:
                continue
            if actual[key] != wanted[key]:
                errors.append(
                    f"{label}: {key}={actual[key]!r}, expected {wanted[key]!r}"
                )
    return errors


# ---------------------------------------------------------------------------
# Summary printing
# ---------------------------------------------------------------------------


def print_summary(summary: Sequence[dict[str, str]]) -> None:
    header = (
        f"{'class':<18} {'faces':>7} {'fitted':>7} {'rate%':>7} "
        f"{'parts':>5} {'all-fit':>7} {'max_mm':>10} {'rms_max':>10}"
    )
    print(header)
    print("-" * len(header))
    for row in summary:
        print(
            f"{row['class']:<18} {row['n_faces']:>7} {row['n_fitted']:>7} "
            f"{row['fit_rate_pct']:>7} {row['n_parts']:>5} "
            f"{row['parts_all_fitted']:>7} {row['max_mm_max']:>10} "
            f"{row['rms_max']:>10}"
        )


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------


def _selftest_rows() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    parts = [
        {
            "sha256": "a" * 64,
            "ceiling_class": "unfitted-faces",
            "classes": "c_fillet_blend",
            "n_none_faces": "2",
            "n_target_faces": "2",
            "n_fitted_all": "2",
            "n_fitted_target": "2",
            "class_counts": "c_fillet_blend=2",
            "class_fitted_counts": "c_fillet_blend=2",
            "class_fit_max_mm": "c_fillet_blend=0.0002",
            "class_fit_rms_max_mm": "c_fillet_blend=0.0001",
            "class_elapsed_s": "c_fillet_blend=0.5",
            "all_fitted": "yes",
            "target_fitted": "yes",
            "max_mm": "0.0002",
            "rms_mm": "0.0001",
            "elapsed_s": "0.5",
            "status": "analyzed",
            "detail": "",
        },
        {
            "sha256": "b" * 64,
            "ceiling_class": "unfitted-faces",
            "classes": "d_freeform;unexplained",
            "n_none_faces": "2",
            "n_target_faces": "2",
            "n_fitted_all": "1",
            "n_fitted_target": "1",
            "class_counts": "d_freeform=1;unexplained=1",
            "class_fitted_counts": "unexplained=1",
            "class_fit_max_mm": "unexplained=0.0004",
            "class_fit_rms_max_mm": "unexplained=0.0002",
            "class_elapsed_s": "d_freeform=0.3;unexplained=0.2",
            "all_fitted": "no",
            "target_fitted": "no",
            "max_mm": "0.0004",
            "rms_mm": "0.0002",
            "elapsed_s": "0.6",
            "status": "analyzed",
            "detail": "",
        },
    ]
    summary = summary_from_parts(parts)
    descriptions = {
        "c_fillet_blend": "blend",
        "d_freeform": "freeform",
        "unexplained": "unexplained",
        "all": "all",
    }
    for row in summary:
        row["description"] = descriptions[row["class"]]
    return parts, summary


def _selftest() -> int:
    parts, summary = _selftest_rows()
    if errors := check_parts(parts):
        raise SystemExit(f"selftest: valid parts rejected: {errors}")
    if errors := check_summary(parts, summary):
        raise SystemExit(f"selftest: valid summary rejected: {errors}")
    bad_parts = [dict(row) for row in parts]
    bad_parts[1]["n_fitted_all"] = "2"
    if not check_parts(bad_parts):
        raise SystemExit("selftest: corrupted fitted count accepted")
    bad_summary = [dict(row) for row in summary]
    bad_summary[0]["n_faces"] = "99"
    if not check_summary(parts, bad_summary):
        raise SystemExit("selftest: corrupted summary accepted")
    print("check_freeform_fit_csvs selftest ok")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if not PARTS.exists() or not SUMMARY.exists():
        print(
            f"check: missing {PARTS.name} or {SUMMARY.name}", file=sys.stderr
        )
        return 1
    parts = _read_csv(PARTS)
    summary = _read_csv(SUMMARY)
    errors = check_parts(parts) + check_summary(parts, summary)
    if errors:
        for error in errors:
            print(f"check: {error}", file=sys.stderr)
        return 1
    if args.summary:
        print_summary(summary)
    print(f"check ok: {len(parts)} parts, {len(summary)} summary rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
