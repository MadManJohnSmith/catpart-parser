#!/usr/bin/env python3
"""Check the dyn-55 open-shell residue CSVs (arithmetic + provenance).

The family is two committed CSVs derived from the runtime JSONL of
``diag_open_shell_residue.py``:

* ``open-shell-residue-parts.csv`` -- one row per selected part of the
  three wave-5 residue buckets (50 weldable-crack, 31 newly-exposed
  unfitted, 29 export-failed), with the bucket-specific diagnosis;
* ``open-shell-residue-summary.csv`` -- the long-format aggregate over
  those rows (bucket, metric, value, unit, definition).

This checker independently re-derives the selection from the committed
wave-5 / dyn-28 / dyn-27 CSVs and every summary aggregate from the
per-part CSV, so no prose figure can drift from the data:

1. both files parse at a constant width with the exact committed header;
2. the per-part population is exactly the deterministic 50 + 31 + 29
   selection, with unique part ids and no extras;
3. each row's wave-5 status/cause/refusal matches the wave-5 CSV;
4. per-bucket invariants hold (gap ordering and counts, blocker ladder,
   family-count sum, container kind vocabulary);
5. the summary equals the independent recomputation from the per-part
   rows.

``--summary`` prints the exact numbers quoted by the evidence note;
``--selftest`` pins each discriminating edge on synthetic rows.
"""

from __future__ import annotations

import argparse
import csv
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "open-shell-residue-parts.csv"
SUMMARY = DATA / "open-shell-residue-summary.csv"
WAVE5 = DATA / "exact-step-wave5-dev-parts.csv"
NO_CLOSED_SHELL_DIAG = DATA / "no-closed-shell-diag.csv"
UNFITTED_PER_PART = DATA / "unfitted-faces-per-part.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"

BUCKET_WELD = "weldable-crack"
BUCKET_UNFITTED = "newly-exposed-unfitted"
BUCKET_EXPORT = "export-failed"
BUCKETS = (BUCKET_WELD, BUCKET_UNFITTED, BUCKET_EXPORT)
EXPECTED_COUNTS = {BUCKET_WELD: 50, BUCKET_UNFITTED: 31, BUCKET_EXPORT: 29}

PARTS_HEADER = (
    "bucket",
    "sha256",
    "rel_path",
    "wave5_status",
    "wave5_primary_cause",
    "wave5_refusal",
    "n_vertices",
    "n_triangles",
    "n_groups",
    "group_triangle_loss",
    "closed_components_before",
    "boundary_edges",
    "boundary_length_mm",
    "boundary_loops",
    "planar_loops",
    "nonplanar_loops",
    "non_manifold_edges",
    "duplicate_boundary_vertices_exact",
    "duplicate_boundary_vertices_tol",
    "t_junctions",
    "min_gap_mm",
    "p50_gap_mm",
    "max_gap_mm",
    "gap_vertices_le_1e-3",
    "gap_vertices_le_1e-2",
    "dup_vertices_1e-3",
    "dup_vertices_1e-2",
    "closed_tj_1e-4",
    "blocker",
    "n_rejected_closed",
    "family_counts",
    "none_faces",
    "ambiguous_faces",
    "rejected_area_mm2",
    "container_kind",
    "container_names",
    "store_blocks",
    "stdcont_store",
    "xdoclink_store",
    "seebody_store",
    "other_store",
    "detail",
)
SUMMARY_HEADER = ("bucket", "metric", "value", "unit", "definition")

BLOCKERS = (
    "weld-closes-1e-4",
    "small-gap-snap-1e-3",
    "small-gap-snap-1e-2",
    "non-manifold",
    "missing-face",
    "gap-not-snapped",
    "open-tessellation",
)
CONTAINER_KINDS = ("part", "product", "unknown", "not-a-catpart")


class CheckError(AssertionError):
    """A committed CSV violates its own derivation."""


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _int(row: dict[str, str], column: str) -> int:
    value = row.get(column, "")
    if value in ("", None):
        return 0
    return int(value)


def _float_or_none(row: dict[str, str], column: str) -> float | None:
    value = row.get(column, "")
    return None if value in ("", None) else float(value)


def expected_selection() -> dict[str, str]:
    """Independently re-derive the bucket for every selected part."""
    wave5 = {row["sha256"]: row for row in _read_csv(WAVE5)}
    diag = [row for row in _read_csv(NO_CLOSED_SHELL_DIAG) if row["source"] == "dev"]
    dyn27 = {row["sha256"] for row in _read_csv(UNFITTED_PER_PART)}
    selected: dict[str, str] = {}
    for row in diag:
        sha = row["part_id"]
        if (
            row["root_cause_class"] == "weldable-crack"
            and sha in wave5
            and wave5[sha]["primary_cause"] == "no-closed-shell"
        ):
            selected.setdefault(sha, BUCKET_WELD)
    for sha, row in wave5.items():
        if row["primary_cause"] == "unfitted-faces" and sha not in dyn27:
            selected.setdefault(sha, BUCKET_UNFITTED)
        if row["refusal"].startswith("export-failed"):
            selected.setdefault(sha, BUCKET_EXPORT)
    return selected


def family_items(value: str) -> dict[str, int]:
    items: dict[str, int] = {}
    for chunk in (value or "").split(";"):
        if "=" in chunk:
            key, count = chunk.split("=", 1)
            items[key] = int(count)
    return items


# ---------------------------------------------------------------------------
# Per-row invariants
# ---------------------------------------------------------------------------


def check_row(row: dict[str, str], wave5: dict[str, str]) -> None:
    sha = row["sha256"]
    if row["bucket"] not in BUCKETS:
        raise CheckError(f"{sha}: unknown bucket {row['bucket']!r}")
    if row["wave5_status"] != wave5["status"]:
        raise CheckError(f"{sha}: wave5 status drift")
    if row["wave5_primary_cause"] != wave5["primary_cause"]:
        raise CheckError(f"{sha}: wave5 cause drift")
    if row["wave5_refusal"] != wave5["refusal"]:
        raise CheckError(f"{sha}: wave5 refusal drift")
    if row["bucket"] == BUCKET_WELD:
        _check_weld_row(row)
    elif row["bucket"] == BUCKET_UNFITTED:
        _check_unfitted_row(row)
    else:
        _check_export_row(row)


def _check_weld_row(row: dict[str, str]) -> None:
    gaps = [
        _float_or_none(row, column)
        for column in ("min_gap_mm", "p50_gap_mm", "max_gap_mm")
    ]
    present = [value for value in gaps if value is not None]
    if present:
        if len(present) != 3:
            raise CheckError(f"{row['sha256']}: partial gap triplet")
        if not (gaps[0] <= gaps[1] <= gaps[2]):
            raise CheckError(f"{row['sha256']}: gap order min<=p50<=max violated")
    if _int(row, "gap_vertices_le_1e-3") > _int(row, "gap_vertices_le_1e-2"):
        raise CheckError(f"{row['sha256']}: gap threshold counts not monotone")
    if _int(row, "dup_vertices_1e-3") > _int(row, "dup_vertices_1e-2"):
        raise CheckError(f"{row['sha256']}: duplicate threshold counts not monotone")
    baseline = _int(row, "closed_components_before")
    blocker = row["blocker"]
    if not blocker:
        # A runner timeout/error row keeps the part as an honest negative
        # with no measured closure columns.
        return
    if blocker not in BLOCKERS:
        raise CheckError(f"{row['sha256']}: unknown blocker {blocker!r}")
    worst = _float_or_none(row, "max_gap_mm")
    if _int(row, "closed_tj_1e-4") > baseline:
        if blocker != "weld-closes-1e-4":
            raise CheckError(f"{row['sha256']}: blocker disagrees with the 1e-4 closure")
        return
    if _int(row, "non_manifold_edges") > 0:
        if blocker != "non-manifold":
            raise CheckError(f"{row['sha256']}: blocker disagrees with non-manifold edges")
        return
    if blocker == "small-gap-snap-1e-3":
        if worst is None or worst > 1e-3:
            raise CheckError(f"{row['sha256']}: 1e-3 snap claimed above 1e-3 mm")
    elif blocker == "small-gap-snap-1e-2":
        if worst is None or worst > 1e-2:
            raise CheckError(f"{row['sha256']}: 1e-2 snap claimed above 1e-2 mm")
    elif blocker in ("missing-face", "open-tessellation"):
        if worst is not None and worst <= 1e-2:
            raise CheckError(f"{row['sha256']}: structural blocker below the 1e-2 gap")
    else:
        raise CheckError(f"{row['sha256']}: unexpected blocker {blocker!r}")


def _check_unfitted_row(row: dict[str, str]) -> None:
    families = family_items(row["family_counts"])
    if sum(families.values()) != _int(row, "n_rejected_closed"):
        raise CheckError(f"{row['sha256']}: family counts do not sum to rejected")
    if _int(row, "none_faces") > _int(row, "n_rejected_closed"):
        raise CheckError(f"{row['sha256']}: none faces exceed rejected")
    if _int(row, "ambiguous_faces") > _int(row, "n_rejected_closed"):
        raise CheckError(f"{row['sha256']}: ambiguous faces exceed rejected")
    if float(row["rejected_area_mm2"] or 0.0) < 0.0:
        raise CheckError(f"{row['sha256']}: negative rejected area")


def _check_export_row(row: dict[str, str]) -> None:
    if not row["container_kind"]:
        return
    if row["container_kind"] not in CONTAINER_KINDS:
        raise CheckError(f"{row['sha256']}: unknown container kind")
    if row["container_kind"] == "part" and not row["container_names"]:
        raise CheckError(f"{row['sha256']}: part kind without container names")


# ---------------------------------------------------------------------------
# Summary re-derivation
# ---------------------------------------------------------------------------


def expected_summary(rows: Sequence[dict[str, str]]) -> list[tuple[str, str, str]]:
    """(bucket, metric, value) recomputed independently from the parts."""
    out: list[tuple[str, str, str]] = []

    def fmt(value: Any) -> str:
        if isinstance(value, float):
            return f"{value:.6f}"
        return str(value)

    def emit(bucket: str, metric: str, value: Any) -> None:
        out.append((bucket, metric, fmt(value)))

    emit("all", "n_parts", len(rows))
    for bucket in BUCKETS:
        members = [row for row in rows if row["bucket"] == bucket]
        emit(bucket, "n_parts", len(members))
        if bucket == BUCKET_WELD:
            baseline = [int(row["closed_components_before"] or 0) for row in members]
            gaps = [
                float(row["min_gap_mm"])
                for row in members
                if row["min_gap_mm"] != ""
            ]
            emit(
                bucket,
                "n_weld_closable_1e-4",
                sum(1 for row, base in zip(members, baseline) if int(row["closed_tj_1e-4"] or 0) > base),
            )
            emit(
                bucket,
                "n_snap_candidates_1e-3",
                sum(
                    1
                    for row in members
                    if int(row["gap_vertices_le_1e-3"] or 0) > 0
                    or int(row["dup_vertices_1e-3"] or 0) > 0
                ),
            )
            emit(
                bucket,
                "n_snap_candidates_1e-2",
                sum(
                    1
                    for row in members
                    if int(row["gap_vertices_le_1e-2"] or 0) > 0
                    or int(row["dup_vertices_1e-2"] or 0) > 0
                ),
            )
            emit(bucket, "n_with_gap", len(gaps))
            emit(bucket, "min_gap_mm_min", round(min(gaps), 6) if gaps else "")
            emit(bucket, "min_gap_mm_p50", round(statistics.median(gaps), 6) if gaps else "")
            emit(bucket, "min_gap_mm_max", round(max(gaps), 6) if gaps else "")
            worst = [
                float(row["max_gap_mm"])
                for row in members
                if row["max_gap_mm"] != ""
            ]
            emit(bucket, "max_gap_mm_min", round(min(worst), 6) if worst else "")
            emit(bucket, "max_gap_mm_p50", round(statistics.median(worst), 6) if worst else "")
            emit(bucket, "max_gap_mm_max", round(max(worst), 6) if worst else "")
            emit(bucket, "n_max_gap_le_1e-3", sum(1 for value in worst if value <= 1e-3))
            emit(bucket, "n_max_gap_le_1e-2", sum(1 for value in worst if value <= 1e-2))
            for name, count in sorted(Counter(row["blocker"] for row in members).items()):
                emit(bucket, f"blocker_{name}", count)
        elif bucket == BUCKET_UNFITTED:
            emit(
                bucket,
                "n_with_none_face",
                sum(1 for row in members if int(row["none_faces"] or 0) > 0),
            )
            emit(
                bucket,
                "n_rejected_closed_faces",
                sum(int(row["n_rejected_closed"] or 0) for row in members),
            )
            emit(
                bucket,
                "rejected_area_mm2",
                round(sum(float(row["rejected_area_mm2"] or 0.0) for row in members), 6),
            )
            faces: Counter[str] = Counter()
            parts: Counter[str] = Counter()
            for row in members:
                for family, count in family_items(row["family_counts"]).items():
                    faces[family] += count
                    parts[family] += 1
            for family in sorted(faces):
                emit(bucket, f"family_{family}_faces", faces[family])
                emit(bucket, f"family_{family}_parts", parts[family])
        else:
            for kind, count in sorted(Counter(row["container_kind"] for row in members).items()):
                emit(bucket, f"container_kind_{kind}", count)
            for column, label in (
                ("stdcont_store", "stdcont"),
                ("xdoclink_store", "xdoclink"),
                ("seebody_store", "seebody"),
                ("other_store", "other"),
            ):
                emit(
                    bucket,
                    f"{label}_store_located",
                    sum(1 for row in members if "located:" in row[column]),
                )
            emit(
                bucket,
                "n_missing_geometry_store",
                sum(1 for row in members if "missing-geometry-store" in row["wave5_refusal"]),
            )
            emit(
                bucket,
                "n_empty_geometry_store",
                sum(1 for row in members if "empty-geometry-store" in row["wave5_refusal"]),
            )
    return out


# ---------------------------------------------------------------------------
# Top-level validation
# ---------------------------------------------------------------------------


def validate(parts_rows: list[dict[str, str]], summary_rows: list[dict[str, str]]) -> None:
    selection = expected_selection()
    if Counter(selection.values()) != Counter(EXPECTED_COUNTS):
        raise CheckError(f"selection drift: {Counter(selection.values())}")
    seen: dict[str, str] = {}
    for row in parts_rows:
        sha = row["sha256"]
        if sha in seen:
            raise CheckError(f"duplicate part {sha}")
        seen[sha] = row["bucket"]
    if seen != selection:
        extra = sorted(set(seen) - set(selection))
        missing = sorted(set(selection) - set(seen))
        wrong = sorted(sha for sha in set(seen) & set(selection) if seen[sha] != selection[sha])
        raise CheckError(f"population drift extra={extra} missing={missing} wrong={wrong}")
    wave5 = {row["sha256"]: row for row in _read_csv(WAVE5)}
    for row in parts_rows:
        check_row(row, wave5[row["sha256"]])
    manifest = {row["sha256"]: row for row in _read_csv(MANIFEST)}
    for sha in selection:
        entry = manifest.get(sha)
        if entry is None or entry["split"] != "dev" or entry["kind"] != "part":
            raise CheckError(f"{sha}: not a dev part in the corpus manifest")
    expected = expected_summary(parts_rows)
    actual = [
        (row["bucket"], row["metric"], row["value"]) for row in summary_rows
    ]
    if actual != expected:
        for want, have in zip(expected, actual):
            if want != have:
                raise CheckError(f"summary drift: expected {want}, have {have}")
        raise CheckError(f"summary length drift: {len(expected)} vs {len(actual)}")


def _load() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    parts_rows = _read_csv(PARTS)
    summary_rows = _read_csv(SUMMARY)
    if tuple(parts_rows[0]) != PARTS_HEADER:
        raise CheckError("parts CSV header drift")
    if tuple(summary_rows[0]) != SUMMARY_HEADER:
        raise CheckError("summary CSV header drift")
    for row in parts_rows:
        if len(row) != len(PARTS_HEADER):
            raise CheckError(f"{row.get('sha256')}: parts row width drift")
    for row in summary_rows:
        if len(row) != len(SUMMARY_HEADER):
            raise CheckError(f"{row.get('bucket')}/{row.get('metric')}: summary width drift")
    return parts_rows, summary_rows


def _summary() -> int:
    parts_rows, summary_rows = _load()
    validate(parts_rows, summary_rows)
    for row in summary_rows:
        print(f"{row['bucket']:<22} {row['metric']:<32} {row['value']:>18} {row['unit']}")
    print(f"\nchecked {len(parts_rows)} parts, {len(summary_rows)} summary rows")
    return 0


def _selftest() -> int:
    good = {
        "bucket": BUCKET_WELD,
        "sha256": "a" * 64,
        "closed_components_before": "0",
        "closed_tj_1e-4": "0",
        "dup_vertices_1e-3": "0",
        "dup_vertices_1e-2": "0",
        "min_gap_mm": "0.0004",
        "p50_gap_mm": "0.0005",
        "max_gap_mm": "0.0008",
        "gap_vertices_le_1e-3": "2",
        "gap_vertices_le_1e-2": "4",
        "blocker": "small-gap-snap-1e-3",
    }
    _check_weld_row(good)
    for column, value in (
        ("p50_gap_mm", "0.1"),  # order violated
        ("gap_vertices_le_1e-3", "9"),  # exceeds the 1e-2 count
        ("dup_vertices_1e-3", "9"),  # exceeds the 1e-2 count
        ("max_gap_mm", "0.5"),  # 1e-3 snap claimed above 1e-3 mm
        ("blocker", "missing-face"),  # structural blocker below 1e-2 mm
    ):
        bad = dict(good, **{column: value})
        try:
            _check_weld_row(bad)
        except CheckError:
            pass
        else:
            raise AssertionError(f"selftest: {column} drift not caught")
    unfitted = {
        "sha256": "b" * 64,
        "family_counts": "cone=2;none=1",
        "n_rejected_closed": "3",
        "none_faces": "1",
        "ambiguous_faces": "0",
        "rejected_area_mm2": "1.5",
    }
    _check_unfitted_row(unfitted)
    for column, value in (
        ("family_counts", "cone=2"),
        ("none_faces", "4"),
    ):
        try:
            _check_unfitted_row(dict(unfitted, **{column: value}))
        except CheckError:
            pass
        else:
            raise AssertionError(f"selftest: unfitted {column} drift not caught")
    rows = [
        dict(good, row=index) for index in range(2)
    ]
    summary = expected_summary(rows)
    assert ("all", "n_parts", "2") in summary
    assert ("weldable-crack", "n_snap_candidates_1e-3", "2") in summary
    print("selftest ok")
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.selftest:
        return _selftest()
    return _summary()


if __name__ == "__main__":
    raise SystemExit(main())
