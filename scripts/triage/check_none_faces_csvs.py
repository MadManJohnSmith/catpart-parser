#!/usr/bin/env python3
"""Hygiene/arithmetic check for the dyn-31 none-face diagnosis CSVs.

The four committed CSVs are:

* ``none-faces-per-face-sample.csv`` -- a seeded stratified sample
  (<= 2,000) of the diagnosed ``none`` faces;
* ``none-faces-per-part.csv`` -- one row per part with the encoded class
  counts and areas;
* ``none-faces-classes.csv`` -- one row per class, recomputable from the
  per-part rows;
* ``none-faces-greedy.csv`` -- the greedy class order, recomputable from
  the per-part rows.

No corpus and no ``catpart`` import: the check is pure CSV arithmetic so
it runs in CI (``scripts/check.sh`` and ``tests/test_none_faces_csvs.py``).

Usage::

    check_none_faces_csvs.py            # check the committed CSVs
    check_none_faces_csvs.py --summary  # print the class table
    check_none_faces_csvs.py --selftest # synthetic positive/negative cases
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PER_FACE = DATA / "none-faces-per-face-sample.csv"
PER_PART = DATA / "none-faces-per-part.csv"
CLASSES = DATA / "none-faces-classes.csv"
GREEDY = DATA / "none-faces-greedy.csv"

CLASS_ORDER = (
    "a_over_merged",
    "b_sliver",
    "c_fillet_blend",
    "d_freeform",
    "e_tessellation",
    "f_fit_failure",
    "unexplained",
)
DESCRIPTIONS = {
    "a_over_merged": (
        "two or more sub-regions of the group each fit an analytic surface "
        "within 1e-3 mm (refine_face_groups failed to split)"
    ),
    "b_sliver": (
        "below the size/degeneracy floor: few points, thin bbox or poor "
        "triangle quality (mesh noise, not a surface)"
    ),
    "c_fillet_blend": (
        "developable with one curvature ~0 and the other non-zero and "
        "non-constant: variable-radius blend/fillet signature"
    ),
    "d_freeform": (
        "smooth single-region patch with no analytic fit: a bicubic graph "
        "within 1e-3 mm, or a generic graph fit within 1e-4 of the face "
        "diagonal (free-form B-spline candidate)"
    ),
    "e_tessellation": (
        "mesh defect: degenerate/flipped/inconsistently wound triangles, "
        "non-manifold edges or duplicated vertices"
    ),
    "f_fit_failure": (
        "an existing analytic fit succeeds under a different deterministic "
        "seed, or a trimmed robust re-fit leaves <=10% outliers"
    ),
    "unexplained": "none of the above",
}

PER_PART_HEADER = (
    "sha256",
    "ceiling_class",
    "wave4_cause",
    "status",
    "n_none_faces",
    "n_diagnosed",
    "n_missing",
    "classes",
    "class_counts",
    "class_area_mm2",
    "dominant_class",
    "part_area_mm2",
    "none_area_mm2",
    "none_area_share",
    "other_families",
    "strictly_unblocked_by",
    "elapsed_s",
    "detail",
)
CLASSES_HEADER = (
    "class",
    "description",
    "n_faces",
    "n_parts",
    "area_mm2",
    "area_share_pct",
    "parts_none_only",
    "parts_unblocked_strict",
)
GREEDY_HEADER = (
    "step",
    "class",
    "handled_classes",
    "parts_covered",
    "newly_covered",
    "faces_covered",
    "newly_faces",
    "parts_strict_covered",
    "newly_strict",
)
PER_FACE_HEADER = (
    "sha256",
    "face_id",
    "component_id",
    "provenance",
    "group_source",
    "fitted_now",
    "n_points",
    "n_triangles",
    "area_mm2",
    "area_share",
    "bbox_diag_mm",
    "thinness",
    "median_triangle_quality",
    "duplicate_vertex_ratio",
    "degenerate_triangle_share",
    "nonmanifold_edges",
    "boundary_edge_share",
    "flipped_edge_share",
    "inconsistent_winding_share",
    "mean_dihedral_deg",
    "max_dihedral_deg",
    "p95_dihedral_deg",
    "sliver",
    "sliver_reason",
    "normal_lambda1",
    "normal_lambda2",
    "normal_lambda3",
    "normal_mean_dev_deg",
    "normal_max_dev_deg",
    "curvature_class",
    "kmax_median",
    "kmin_median",
    "kmax_cv",
    "gauss_median",
    "gauss_cv",
    "mean_median",
    "mean_cv",
    "developable_frac",
    "doubly_curved_frac",
    "constant_gauss",
    "constant_mean",
    "bicubic_max_mm",
    "bicubic_rms_mm",
    "bicubic_ok",
    "n_subregions",
    "n_analytic_subregions",
    "subcluster_families",
    "over_merged",
    "refit_families",
    "refit_best_family",
    "refit_best_max_mm",
    "refit_seeds",
    "refit_variant",
    "refit_coverage",
    "refit_skipped",
    "robust_family",
    "robust_inlier_share",
    "robust_outlier_max_mm",
    "dyn27_closest_family",
    "dyn27_closest_max_mm",
    "face_class",
    "class_reason",
)

SAMPLE_LIMIT = 2000
SAMPLE_FLOOR_PER_CLASS = 25


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def header_of(path: Path) -> tuple[str, ...]:
    with path.open(newline="", encoding="utf-8") as handle:
        return tuple(next(csv.reader(handle)))


def decode_ints(text: str) -> dict[str, int]:
    decoded: dict[str, int] = {}
    for chunk in (text or "").split(";"):
        if not chunk:
            continue
        key, _sep, value = chunk.partition("=")
        decoded[key] = int(value)
    return decoded


def decode_floats(text: str) -> dict[str, float]:
    decoded: dict[str, float] = {}
    for chunk in (text or "").split(";"):
        if not chunk:
            continue
        key, _sep, value = chunk.partition("=")
        decoded[key] = float(value)
    return decoded


def encode_ints(mapping: dict[str, int]) -> str:
    return ";".join(
        f"{name}={mapping[name]}" for name in CLASS_ORDER if mapping.get(name)
    )


def encode_floats(mapping: dict[str, float]) -> str:
    return ";".join(
        f"{name}={mapping[name]:.6f}" for name in CLASS_ORDER if mapping.get(name)
    )


def check_per_part(rows: Sequence[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    if not rows:
        return ["per-part CSV is empty"]
    for number, row in enumerate(rows, start=2):
        sha = row["sha256"]
        if sha in seen:
            errors.append(f"line {number}: duplicate sha256 {sha}")
        seen.add(sha)
        if row["status"] not in ("analyzed", "timeout") and not row["status"].startswith("error:"):
            errors.append(f"line {number}: unknown status {row['status']!r}")
        counts = decode_ints(row["class_counts"])
        areas = decode_floats(row["class_area_mm2"])
        diagnosed = int(row["n_diagnosed"])
        missing = int(row["n_missing"])
        total = int(row["n_none_faces"])
        if sum(counts.values()) != diagnosed:
            errors.append(f"line {number}: class counts {sum(counts.values())} != n_diagnosed {diagnosed}")
        if diagnosed + missing != total:
            errors.append(f"line {number}: diagnosed+missing != n_none_faces ({diagnosed}+{missing}!={total})")
        classes = [name for name in row["classes"].split(";") if name]
        if classes != [name for name in CLASS_ORDER if counts.get(name)]:
            errors.append(f"line {number}: classes field is not the canonical count keys")
        if set(areas) - {name for name in counts if counts[name]}:
            errors.append(f"line {number}: area map has a class with no count")
        if classes and row["dominant_class"] != max(
            classes, key=lambda name: (counts[name], -CLASS_ORDER.index(name))
        ):
            errors.append(f"line {number}: dominant_class is not the argmax")
        if not classes and row["dominant_class"]:
            errors.append(f"line {number}: dominant_class set with no classes")
        part_area = float(row["part_area_mm2"])
        none_area = float(row["none_area_mm2"])
        if abs(none_area - sum(areas.values())) > max(1e-6, 1e-6 * none_area):
            errors.append(f"line {number}: none_area_mm2 is not the sum of class areas")
        expected_share = none_area / part_area if part_area > 0.0 else 0.0
        if abs(float(row["none_area_share"]) - expected_share) > 1e-6:
            errors.append(f"line {number}: none_area_share is not area/part area")
        strict = row["strictly_unblocked_by"]
        other = {name for name in row["other_families"].split(";") if name}
        if strict:
            if strict not in classes or len(classes) != 1:
                errors.append(f"line {number}: strict class is not the only none class")
            if not other <= {"plane", "cylinder"}:
                errors.append(f"line {number}: strict class with another non-baseline family")
    return errors


def classes_from_parts(parts: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    faces = {name: 0 for name in CLASS_ORDER}
    parts_count = {name: 0 for name in CLASS_ORDER}
    areas = {name: 0.0 for name in CLASS_ORDER}
    none_only = {name: 0 for name in CLASS_ORDER}
    strict = {name: 0 for name in CLASS_ORDER}
    for row in parts:
        counts = decode_ints(row["class_counts"])
        row_areas = decode_floats(row["class_area_mm2"])
        classes = [name for name in row["classes"].split(";") if name]
        for name in classes:
            faces[name] += counts.get(name, 0)
            parts_count[name] += 1
            areas[name] += row_areas.get(name, 0.0)
        if len(classes) == 1:
            none_only[classes[0]] += 1
        if row["strictly_unblocked_by"]:
            strict[row["strictly_unblocked_by"]] += 1
    total = sum(areas.values())
    return [
        {
            "class": name,
            "description": DESCRIPTIONS[name],
            "n_faces": str(faces[name]),
            "n_parts": str(parts_count[name]),
            "area_mm2": f"{areas[name]:.6f}",
            "area_share_pct": f"{(100.0 * areas[name] / total) if total > 0.0 else 0.0:.6f}",
            "parts_none_only": str(none_only[name]),
            "parts_unblocked_strict": str(strict[name]),
        }
        for name in CLASS_ORDER
    ]


def greedy_from_parts(parts: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    part_classes = [
        {name for name in row["classes"].split(";") if name} for row in parts
    ]
    counts = [decode_ints(row["class_counts"]) for row in parts]
    strict_classes = [
        {row["strictly_unblocked_by"]} if row["strictly_unblocked_by"] else set()
        for row in parts
    ]
    present = sorted({name for classes in part_classes for name in classes}, key=CLASS_ORDER.index)
    handled: set[str] = set()
    rows: list[dict[str, str]] = []
    covered = 0
    strict_covered = 0
    faces_covered = 0
    total_faces = sum(sum(count.values()) for count in counts)
    step = 0
    while faces_covered < total_faces:
        best: tuple[tuple[int, int, int, int], str, int, int, int] | None = None
        for candidate in present:
            if candidate in handled:
                continue
            trial = handled | {candidate}
            trial_covered = sum(1 for classes in part_classes if classes <= trial)
            trial_faces = sum(
                sum(counts[index].get(name, 0) for name in trial)
                for index in range(len(parts))
            )
            trial_strict = sum(1 for classes in strict_classes if classes and classes <= trial)
            key = (
                trial_covered - covered,
                trial_faces - faces_covered,
                trial_strict - strict_covered,
                -CLASS_ORDER.index(candidate),
            )
            if best is None or key > best[0]:
                best = (key, candidate, trial_covered, trial_faces, trial_strict)
        if best is None or (best[0][0] == 0 and best[0][1] == 0):
            break
        key, candidate, trial_covered, trial_faces, trial_strict = best
        step += 1
        handled.add(candidate)
        covered = trial_covered
        faces_covered = trial_faces
        strict_covered = trial_strict
        rows.append(
            {
                "step": str(step),
                "class": candidate,
                "handled_classes": ";".join(name for name in CLASS_ORDER if name in handled),
                "parts_covered": str(covered),
                "newly_covered": str(key[0]),
                "faces_covered": str(faces_covered),
                "newly_faces": str(key[1]),
                "parts_strict_covered": str(strict_covered),
                "newly_strict": str(key[2]),
            }
        )
    return rows


def check_classes(rows: Sequence[dict[str, str]], parts: Sequence[dict[str, str]]) -> list[str]:
    expected = classes_from_parts(parts)
    errors: list[str] = []
    if list(rows) != expected:
        for got, want in zip(rows, expected):
            if got != want:
                errors.append(f"classes row {want['class']}: {got} != {want}")
        if len(rows) != len(expected):
            errors.append(f"classes rows: {len(rows)} != {len(expected)}")
    return errors


def check_greedy(rows: Sequence[dict[str, str]], parts: Sequence[dict[str, str]]) -> list[str]:
    expected = greedy_from_parts(parts)
    errors: list[str] = []
    if list(rows) != expected:
        errors.append(f"greedy rows are not the recomputation: {rows} != {expected}")
    return errors


def check_sample(
    rows: Sequence[dict[str, str]],
    parts: Sequence[dict[str, str]],
    *,
    limit: int = SAMPLE_LIMIT,
    floor: int = SAMPLE_FLOOR_PER_CLASS,
) -> list[str]:
    errors: list[str] = []
    if len(rows) > limit:
        errors.append(f"sample has {len(rows)} rows > limit {limit}")
    by_sha = {row["sha256"]: row for row in parts}
    seen: set[tuple[str, str, str]] = set()
    sampled: dict[str, dict[str, int]] = {}
    for number, row in enumerate(rows, start=2):
        key = (row["sha256"], row["face_id"], row["component_id"])
        if key in seen:
            errors.append(f"line {number}: duplicate face {key}")
        seen.add(key)
        part = by_sha.get(row["sha256"])
        if part is None:
            errors.append(f"line {number}: sha256 not in the per-part CSV")
            continue
        counts = decode_ints(part["class_counts"])
        name = row["face_class"]
        if counts.get(name, 0) <= 0:
            errors.append(f"line {number}: class {name} not counted for its part")
        bucket = sampled.setdefault(row["sha256"], {})
        bucket[name] = bucket.get(name, 0) + 1
    for sha, bucket in sampled.items():
        counts = decode_ints(by_sha[sha]["class_counts"])
        for name, value in bucket.items():
            if value > counts.get(name, 0):
                errors.append(f"{sha}: sampled {value} {name} > counted {counts.get(name, 0)}")
    class_totals: dict[str, int] = {}
    for row in rows:
        class_totals[row["face_class"]] = class_totals.get(row["face_class"], 0) + 1
    for name in CLASS_ORDER:
        faces = sum(decode_ints(part["class_counts"]).get(name, 0) for part in parts)
        if faces and class_totals.get(name, 0) < min(floor, faces):
            errors.append(f"sample coverage: {class_totals.get(name, 0)} {name} < min({floor}, {faces})")
    return errors


def load_committed() -> tuple[
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
]:
    return read_csv(PER_FACE), read_csv(PER_PART), read_csv(CLASSES), read_csv(GREEDY)


def check_headers() -> list[str]:
    errors: list[str] = []
    for path, expected in (
        (PER_FACE, PER_FACE_HEADER),
        (PER_PART, PER_PART_HEADER),
        (CLASSES, CLASSES_HEADER),
        (GREEDY, GREEDY_HEADER),
    ):
        if not path.is_file():
            errors.append(f"missing {path}")
            continue
        got = header_of(path)
        if got != expected:
            errors.append(f"{path.name}: header {got} != {expected}")
    return errors


def summary() -> str:
    _sample, parts, classes, greedy = load_committed()
    lines = [
        "class,n_faces,n_parts,parts_none_only,parts_strict",
    ]
    for row in classes:
        lines.append(
            f"{row['class']},{row['n_faces']},{row['n_parts']},"
            f"{row['parts_none_only']},{row['parts_unblocked_strict']}"
        )
    lines.append("greedy," + " -> ".join(row["class"] for row in greedy))
    lines.append(f"parts,{len(parts)}")
    return "\n".join(lines)


def selftest() -> list[str]:
    failures: list[str] = []
    parts = [
        {
            "sha256": "1" * 64,
            "ceiling_class": "unfit_other",
            "wave4_cause": "unfitted-faces",
            "status": "analyzed",
            "n_none_faces": "2",
            "n_diagnosed": "2",
            "n_missing": "0",
            "classes": "a_over_merged",
            "class_counts": "a_over_merged=2",
            "class_area_mm2": "a_over_merged=1.500000",
            "dominant_class": "a_over_merged",
            "part_area_mm2": "10",
            "none_area_mm2": "1.5",
            "none_area_share": "0.15",
            "other_families": "",
            "strictly_unblocked_by": "a_over_merged",
            "elapsed_s": "1",
            "detail": "",
        },
        {
            "sha256": "2" * 64,
            "ceiling_class": "unfit_other",
            "wave4_cause": "unfitted-faces",
            "status": "analyzed",
            "n_none_faces": "4",
            "n_diagnosed": "4",
            "n_missing": "0",
            "classes": "a_over_merged;b_sliver",
            "class_counts": "a_over_merged=1;b_sliver=3",
            "class_area_mm2": "a_over_merged=0.500000;b_sliver=2.000000",
            "dominant_class": "b_sliver",
            "part_area_mm2": "20",
            "none_area_mm2": "2.5",
            "none_area_share": "0.125",
            "other_families": "cone",
            "strictly_unblocked_by": "",
            "elapsed_s": "1",
            "detail": "",
        },
        {
            "sha256": "3" * 64,
            "ceiling_class": "unfit_with_bspline_bytes",
            "wave4_cause": "unfitted-faces",
            "status": "analyzed",
            "n_none_faces": "2",
            "n_diagnosed": "2",
            "n_missing": "0",
            "classes": "b_sliver",
            "class_counts": "b_sliver=2",
            "class_area_mm2": "b_sliver=0.250000",
            "dominant_class": "b_sliver",
            "part_area_mm2": "5",
            "none_area_mm2": "0.25",
            "none_area_share": "0.05",
            "other_families": "plane",
            "strictly_unblocked_by": "b_sliver",
            "elapsed_s": "1",
            "detail": "",
        },
    ]
    if check_per_part(parts):
        failures.append(f"per-part rejects valid rows: {check_per_part(parts)}")
    classes = classes_from_parts(parts)
    if check_classes(classes, parts):
        failures.append("classes recomputation is not idempotent")
    greedy = greedy_from_parts(parts)
    if check_greedy(greedy, parts):
        failures.append("greedy recomputation is not idempotent")
    if [row["class"] for row in greedy][:2] != ["b_sliver", "a_over_merged"]:
        failures.append(f"greedy order: {[row['class'] for row in greedy]}")
    sample = [
        {"sha256": "1" * 64, "face_id": "1", "component_id": "0", "face_class": "a_over_merged"},
        {"sha256": "2" * 64, "face_id": "2", "component_id": "0", "face_class": "b_sliver"},
        {"sha256": "3" * 64, "face_id": "3", "component_id": "0", "face_class": "b_sliver"},
    ]
    if check_sample(sample, parts, floor=1):
        failures.append(f"sample rejects valid rows: {check_sample(sample, parts, floor=1)}")
    # Negative cases: every check must flag a corrupted row.
    bad_part = [dict(parts[0], class_counts="a_over_merged=1")]
    if not check_per_part(bad_part):
        failures.append("per-part accepted a wrong count total")
    bad_classes = [dict(row) for row in classes]
    bad_classes[0]["n_faces"] = "999"
    if not check_classes(bad_classes, parts):
        failures.append("classes accepted a wrong n_faces")
    if not check_greedy(greedy[:-1], parts):
        failures.append("greedy accepted a truncated curve")
    if not check_sample(
        sample + [{"sha256": "1" * 64, "face_id": "1", "component_id": "0", "face_class": "a_over_merged"}],
        parts,
        floor=1,
    ):
        failures.append("sample accepted a duplicate face")
    if not check_sample(
        [{"sha256": "1" * 64, "face_id": "9", "component_id": "0", "face_class": "b_sliver"}],
        parts,
        floor=1,
    ):
        failures.append("sample accepted a class not counted for the part")
    return failures


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the dyn-31 none-face CSVs.")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        failures = selftest()
        for failure in failures:
            print(f"selftest FAIL: {failure}")
        print("selftest ok" if not failures else f"selftest: {len(failures)} failure(s)")
        return 0 if not failures else 1
    errors = check_headers()
    if not errors:
        sample, parts, classes, greedy = load_committed()
        errors.extend(check_per_part(parts))
        errors.extend(check_classes(classes, parts))
        errors.extend(check_greedy(greedy, parts))
        errors.extend(check_sample(sample, parts))
    if args.summary:
        print(summary())
    if errors:
        for error in errors:
            print(f"check: FAIL {error}", file=sys.stderr)
        return 1
    print("check ok: dyn-31 none-face CSVs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
