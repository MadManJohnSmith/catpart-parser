#!/usr/bin/env python3
"""dyn-134 phase 2 sample selection and before/after measurement.

Two deterministic sets, both derived from the committed dyn-125 artifacts
and pinned to the same rule as :mod:`build_dyn127_sample`:

* **cohort sample** -- the even-spaced, sha256-ordered 99 parts of the
  ``emitter_refused,unfitted-faces`` class, the same set the dyn-127
  ticket censused and the dyn-134 phase-1 classifier classified;
* **regression sample** -- the even-spaced, sha256-ordered 160 parts of
  the 530 dyn-125 ``exact_ok`` parts (the ticket floor is 150).

Modes::

    # subset manifests the corpus runner consumes
    build_dyn134_phase2.py --write-manifests --out-dir RUN_DIR

    # the A/B corpus calls (before = emit_exact_step_no_decoded,
    # after = emit_exact_step), then the deterministic CSVs:
    exact_step_corpus_run.py --split dev --manifest RUN_DIR/cohort-manifest.csv \
        --corpus-root /home/alan/dev/catpart-corpus \
        --emitter exact_step_emitter:emit_exact_step_no_decoded \
        --occ-python ~/.local/share/catpart-occ/bin/python \
        --out-jsonl RUN_DIR/cohort-before.jsonl --resume
    # ... cohort-after, regression-before, regression-after ...
    build_dyn134_phase2.py --build-csvs --out-dir RUN_DIR
    build_dyn134_phase2.py --check

    # arithmetic self-test (no corpus)
    build_dyn134_phase2.py --selftest

The committed family is
``docs/evidence/data/dyn-134-phase2-{cohort,regression,summary}.csv``.
A gain is only ``after_status == exact_ok`` (OCCT rules 1+2+3); a part
that gets past the per-face surface check but refuses downstream is
recorded as ``fit_complete`` and is not a gain.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_PARTS_CSV = DATA / "dyn-125-dev-parts.csv"
DEFAULT_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_FAR_PARTS_CSV = DATA / "dyn-134-far-parts.csv"
DEFAULT_RUN_DIR = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-134-phase2"
)

COHORT_STATUS = "emitter_refused"
COHORT_CAUSE = "unfitted-faces"
EXACT_STATUS = "exact_ok"
DEFAULT_COHORT_SAMPLE = 99
DEFAULT_REGRESSION_SAMPLE = 160
REGRESSION_FLOOR = 150

COHORT_CSV_NAME = "dyn-134-phase2-cohort.csv"
REGRESSION_CSV_NAME = "dyn-134-phase2-regression.csv"
SUMMARY_CSV_NAME = "dyn-134-phase2-summary.csv"

#: Emitter refusals raised after every inspected face already has a
#: fitted/decoded surface.  Only these, ``validation_failed`` and
#: ``exact_ok`` count as ``fit_complete``; ``unfitted-faces`` and the
#: fit-stage errors do not.
POST_SURFACE_CAUSES = frozenset(
    {
        "edge-spline-exceeded",
        "corner-refit-residual-exceeded",
        "corner-refit-shift-exceeded",
        "corner-refit-exceeded",
        "loop-role-undecided",
        "render-failed",
        "unsupported-surface",
    }
)
POST_SURFACE_PREFIXES = ("unsupported-surface:",)

COHORT_COLUMNS = (
    "part_id",
    "census_band",
    "local_path",
    "dyn125_status",
    "dyn125_cause",
    "before_status",
    "before_cause",
    "after_status",
    "after_cause",
    "movement",
    "fit_complete",
    "n_far_groups",
    "n_far_in_solids",
    "n_h1_decoded_confirmed",
    "n_h1_decoded_dense_confirmed",
    "n_h2_mixed_decoded",
    "n_h4_underdetermined",
    "n_h3_freeform_net_close",
    "n_decoded_surfaces_phase1",
    "decoded_families",
    "after_n_faces",
    "after_n_other_surfaces",
    "after_n_decoded_faces",
    "after_n_fitted_faces",
    "after_max_vertex_dist_mm",
    "after_rel_volume_err",
    "after_volume_tol_rel",
    "emit_ms_before",
    "emit_ms_after",
    "emit_delta_ms",
    "validate_ms_before",
    "validate_ms_after",
    "refusal_after",
)
REGRESSION_COLUMNS = (
    "part_id",
    "local_path",
    "dyn125_status",
    "before_status",
    "before_cause",
    "after_status",
    "after_cause",
    "movement",
    "fit_complete",
    "after_n_faces",
    "after_n_other_surfaces",
    "after_n_decoded_faces",
    "after_n_fitted_faces",
    "after_max_vertex_dist_mm",
    "after_rel_volume_err",
    "after_volume_tol_rel",
    "emit_ms_before",
    "emit_ms_after",
    "emit_delta_ms",
    "validate_ms_before",
    "validate_ms_after",
    "refusal_after",
)
SUMMARY_COLUMNS = ("metric", "value", "note")
SURFACE_COLUMNS = {
    "PLANE": "planes",
    "CYLINDRICAL_SURFACE": "cylinders",
    "CONICAL_SURFACE": "cones",
    "SPHERICAL_SURFACE": "spheres",
    "TOROIDAL_SURFACE": "tori",
}
MANIFEST_REQUIRED = ("sha256", "kind", "split", "local_path")


# ---------------------------------------------------------------------------
# Selection (same rule as build_dyn127_sample.py)
# ---------------------------------------------------------------------------


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def even_sample(rows: list[dict[str, str]], size: int) -> list[dict[str, str]]:
    """Even-spaced sample of the sha256-sorted rows (order independent)."""

    if size <= 0:
        return []
    ordered = sorted(rows, key=lambda row: (row.get("sha256") or "").strip())
    if size >= len(ordered):
        return ordered
    if size == 1:
        return [ordered[0]]
    last = len(ordered) - 1
    indices = sorted({round(index * last / (size - 1)) for index in range(size)})
    return [ordered[index] for index in indices]


def select_sets(
    parts_csv: Path,
    *,
    cohort_size: int,
    regression_size: int,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    rows = _read_rows(parts_csv)
    cohort = [
        record
        for record in rows
        if record.get("status") == COHORT_STATUS
        and record.get("primary_cause") == COHORT_CAUSE
    ]
    baseline = [record for record in rows if record.get("status") == EXACT_STATUS]
    return (
        even_sample(cohort, cohort_size),
        even_sample(baseline, regression_size),
    )


def _manifest_rows(path: Path) -> tuple[list[str], dict[str, dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or ())
        rows = list(reader)
    missing = [name for name in MANIFEST_REQUIRED if name not in fieldnames]
    if missing:
        raise SystemExit(f"manifest {path} lacks required columns {missing}")
    return fieldnames, {row["sha256"].strip(): row for row in rows}


def write_manifests(
    *,
    parts_csv: Path,
    manifest: Path,
    out_dir: Path,
    cohort_size: int,
    regression_size: int,
) -> tuple[int, int]:
    cohort, regression = select_sets(
        parts_csv, cohort_size=cohort_size, regression_size=regression_size
    )
    fieldnames, by_sha = _manifest_rows(manifest)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, selected in (
        ("cohort-manifest.csv", cohort),
        ("regression-manifest.csv", regression),
    ):
        path = out_dir / name
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=fieldnames, lineterminator="\n"
            )
            writer.writeheader()
            for record in selected:
                source = by_sha.get(record["sha256"].strip())
                if source is None:
                    raise SystemExit(
                        f"{record['sha256'][:12]} is not in {manifest}"
                    )
                if source.get("kind") != "part" or source.get("split") != "dev":
                    raise SystemExit(
                        f"{record['sha256'][:12]} is not a dev part row"
                    )
                writer.writerow(source)
    return len(cohort), len(regression)


# ---------------------------------------------------------------------------
# JSONL loading and row classification
# ---------------------------------------------------------------------------


def _load_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            record = json.loads(text)
            rows[str(record["part_id"])] = record
    return rows


def primary_cause(record: dict[str, Any]) -> str:
    """The corpus runner's documented cause priority, re-implemented."""

    status = str(record.get("status", ""))
    refusal = record.get("refusal")
    if status == "emitter_refused":
        return str(refusal or "unknown-refusal")
    if status == "error":
        return str(refusal or "unknown-error")
    statuses = record.get("occt_statuses") or []
    if statuses:
        return str(statuses[0])
    if refusal:
        text = str(refusal)
        if text.startswith("read failed"):
            return "read_failed"
        for prefix in ("rule1", "rule2", "rule3", "worker"):
            if text.startswith(prefix):
                return prefix
        return text
    if record.get("rule1_ok") is False:
        return "rule1"
    if record.get("rule2_ok") is False:
        return "rule2"
    if record.get("rule3_ok") is False:
        return "rule3"
    return ""


def _status(record: dict[str, Any] | None) -> str:
    return "missing" if record is None else str(record.get("status", ""))


def _cause(record: dict[str, Any] | None) -> str:
    return "not-run" if record is None else primary_cause(record)


def fit_complete(record: dict[str, Any] | None) -> int:
    """Whether every inspected face had a surface (exact or later refusal)."""

    if record is None:
        return 0
    status = str(record.get("status", ""))
    if status in (EXACT_STATUS, "validation_failed"):
        return 1
    if status != "emitter_refused":
        return 0
    cause = primary_cause(record)
    return int(
        cause in POST_SURFACE_CAUSES
        or any(cause.startswith(prefix) for prefix in POST_SURFACE_PREFIXES)
    )


def movement(before: str, after: str) -> str:
    if after == "missing":
        return "missing"
    if before == EXACT_STATUS:
        return "retained" if after == EXACT_STATUS else "lost"
    if after == EXACT_STATUS:
        return "gained"
    return "still_refused"


def _metric(record: dict[str, Any] | None, key: str) -> str:
    if record is None:
        return ""
    value = record.get(key)
    if value is None:
        metric = record.get("metric") or {}
        value = metric.get(key)
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.9g}"
    return str(value)


def _numeric(record: dict[str, Any] | None, key: str) -> float | None:
    text = _metric(record, key)
    if text == "":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _after_surfaces(record: dict[str, Any] | None) -> dict[str, str]:
    if record is None:
        return {
            "after_n_faces": "",
            "after_n_other_surfaces": "",
            "after_n_decoded_faces": "",
            "after_n_fitted_faces": "",
            "after_max_vertex_dist_mm": "",
            "after_rel_volume_err": "",
            "after_volume_tol_rel": "",
            "refusal_after": "",
        }
    by_surface = dict(record.get("by_surface") or {})
    by_provenance = dict(record.get("by_provenance") or {})
    other = sum(
        int(count)
        for entity, count in by_surface.items()
        if entity not in SURFACE_COLUMNS
    )
    return {
        "after_n_faces": _metric(record, "n_faces"),
        "after_n_other_surfaces": str(other),
        "after_n_decoded_faces": str(int(by_provenance.get("decoded", 0))),
        "after_n_fitted_faces": str(int(by_provenance.get("fitted", 0))),
        "after_max_vertex_dist_mm": _metric(record, "max_vertex_dist_mm"),
        "after_rel_volume_err": _metric(record, "rel_volume_err"),
        "after_volume_tol_rel": _metric(record, "volume_tol_rel"),
        "refusal_after": str(record.get("refusal") or ""),
    }


def _delta(before: str, after: str) -> str:
    left = float(before) if before else None
    right = float(after) if after else None
    if left is None or right is None:
        return ""
    return f"{right - left:.9g}"


# ---------------------------------------------------------------------------
# CSV build
# ---------------------------------------------------------------------------


def cohort_rows(
    *,
    parts_csv: Path,
    far_parts_csv: Path,
    before_jsonl: Path,
    after_jsonl: Path,
    cohort_size: int,
) -> list[dict[str, str]]:
    cohort, _regression = select_sets(
        parts_csv,
        cohort_size=cohort_size,
        regression_size=DEFAULT_REGRESSION_SAMPLE,
    )
    baseline = {row["sha256"].strip(): row for row in _read_rows(parts_csv)}
    far = {row["part_id"]: row for row in _read_rows(far_parts_csv)}
    before = _load_jsonl(before_jsonl)
    after = _load_jsonl(after_jsonl)
    rows: list[dict[str, str]] = []
    for record in cohort:
        part_id = record["sha256"].strip()
        source = baseline[part_id]
        census = far.get(part_id)
        before_row = before.get(part_id)
        after_row = after.get(part_id)
        before_status = _status(before_row)
        after_status = _status(after_row)
        census_columns = {
            "n_far_groups": census.get("n_far_groups", "") if census else "",
            "n_far_in_solids": census.get("n_far_in_solids", "") if census else "",
            "n_h1_decoded_confirmed": (
                census.get("n_h1_decoded_confirmed", "") if census else ""
            ),
            "n_h1_decoded_dense_confirmed": (
                census.get("n_h1_decoded_dense_confirmed", "") if census else ""
            ),
            "n_h2_mixed_decoded": (
                census.get("n_h2_mixed_decoded", "") if census else ""
            ),
            "n_h4_underdetermined": (
                census.get("n_h4_underdetermined", "") if census else ""
            ),
            "n_h3_freeform_net_close": (
                census.get("n_h3_freeform_net_close", "") if census else ""
            ),
            "n_decoded_surfaces_phase1": (
                census.get("n_decoded_surfaces", "") if census else ""
            ),
            "decoded_families": (
                census.get("decoded_families", "") if census else ""
            ),
        }
        emit_before = _metric(before_row, "emit_ms")
        emit_after = _metric(after_row, "emit_ms")
        rows.append(
            {
                "part_id": part_id,
                "census_band": record.get("census_band", ""),
                "local_path": record.get("local_path", ""),
                "dyn125_status": source.get("status", ""),
                "dyn125_cause": source.get("primary_cause", ""),
                "before_status": before_status,
                "before_cause": _cause(before_row),
                "after_status": after_status,
                "after_cause": _cause(after_row),
                "movement": movement(before_status, after_status),
                "fit_complete": str(fit_complete(after_row)),
                **census_columns,
                **_after_surfaces(after_row),
                "emit_ms_before": emit_before,
                "emit_ms_after": emit_after,
                "emit_delta_ms": _delta(emit_before, emit_after),
                "validate_ms_before": _metric(before_row, "validate_ms"),
                "validate_ms_after": _metric(after_row, "validate_ms"),
            }
        )
    order = {name: index for index, name in enumerate(COHORT_COLUMNS)}
    return [{key: row[key] for key in sorted(row, key=order.__getitem__)} for row in rows]


def regression_rows(
    *,
    parts_csv: Path,
    before_jsonl: Path,
    after_jsonl: Path,
    regression_size: int,
) -> list[dict[str, str]]:
    _cohort, regression = select_sets(
        parts_csv,
        cohort_size=DEFAULT_COHORT_SAMPLE,
        regression_size=regression_size,
    )
    baseline = {row["sha256"].strip(): row for row in _read_rows(parts_csv)}
    before = _load_jsonl(before_jsonl)
    after = _load_jsonl(after_jsonl)
    rows: list[dict[str, str]] = []
    for record in regression:
        part_id = record["sha256"].strip()
        source = baseline[part_id]
        before_row = before.get(part_id)
        after_row = after.get(part_id)
        before_status = _status(before_row)
        after_status = _status(after_row)
        emit_before = _metric(before_row, "emit_ms")
        emit_after = _metric(after_row, "emit_ms")
        rows.append(
            {
                "part_id": part_id,
                "local_path": record.get("local_path", ""),
                "dyn125_status": source.get("status", ""),
                "before_status": before_status,
                "before_cause": _cause(before_row),
                "after_status": after_status,
                "after_cause": _cause(after_row),
                "movement": movement(before_status, after_status),
                "fit_complete": str(fit_complete(after_row)),
                **_after_surfaces(after_row),
                "emit_ms_before": emit_before,
                "emit_ms_after": emit_after,
                "emit_delta_ms": _delta(emit_before, emit_after),
                "validate_ms_before": _metric(before_row, "validate_ms"),
                "validate_ms_after": _metric(after_row, "validate_ms"),
            }
        )
    order = {name: index for index, name in enumerate(REGRESSION_COLUMNS)}
    return [{key: row[key] for key in sorted(row, key=order.__getitem__)} for row in rows]


def _median(values: Sequence[float]) -> str:
    if not values:
        return ""
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return f"{ordered[middle]:.9g}"
    return f"{(ordered[middle - 1] + ordered[middle]) / 2.0:.9g}"


def _float_column(rows: Sequence[dict[str, str]], name: str) -> list[float]:
    values: list[float] = []
    for row in rows:
        text = row.get(name, "")
        if text == "":
            continue
        try:
            values.append(float(text))
        except ValueError:
            continue
    return values


def _count(rows: Sequence[dict[str, str]], name: str, value: str) -> int:
    return sum(1 for row in rows if row.get(name) == value)


def summary_rows(
    cohort: Sequence[dict[str, str]],
    regression: Sequence[dict[str, str]],
    *,
    dyn125_exact_ok_population: int,
) -> list[dict[str, str]]:
    cohort_before = [
        row for row in cohort if row["before_status"] != "missing"
    ]
    cohort_after = [row for row in cohort if row["after_status"] != "missing"]
    regression_before = [
        row for row in regression if row["before_status"] != "missing"
    ]
    regression_after = [
        row for row in regression if row["after_status"] != "missing"
    ]
    cohort_gained = [row for row in cohort if row["movement"] == "gained"]
    cohort_retained = [row for row in cohort if row["movement"] == "retained"]
    cohort_lost = [row for row in cohort if row["movement"] == "lost"]
    regression_lost = [row for row in regression if row["movement"] == "lost"]
    regression_retained = [
        row for row in regression if row["movement"] == "retained"
    ]
    fit_complete_parts = [row for row in cohort if row["fit_complete"] == "1"]
    fit_stage_gained = [
        row
        for row in cohort
        if row["before_cause"] == COHORT_CAUSE and row["fit_complete"] == "1"
    ]
    emit_before = _float_column(cohort, "emit_ms_before")
    emit_after = _float_column(cohort, "emit_ms_after")
    emit_delta = _float_column(cohort, "emit_delta_ms")
    reg_emit_before = _float_column(regression, "emit_ms_before")
    reg_emit_after = _float_column(regression, "emit_ms_after")
    reg_emit_delta = _float_column(regression, "emit_delta_ms")
    phase1_decoded = [
        row
        for row in cohort
        if row["n_decoded_surfaces_phase1"] not in ("", "0")
    ]
    bounds = _dense_bounds()
    return [
        _summary("cohort_sample_parts", len(cohort), "even-spaced dyn-125 unfitted cohort"),
        _summary(
            "cohort_before_exact",
            sum(1 for row in cohort if row["before_status"] == EXACT_STATUS),
            "before arm (emit_exact_step_no_decoded) exact_ok",
        ),
        _summary(
            "cohort_after_exact",
            sum(1 for row in cohort if row["after_status"] == EXACT_STATUS),
            "after arm (emit_exact_step) exact_ok",
        ),
        _summary(
            "cohort_gained_exact",
            len(cohort_gained),
            "parts moved to exact_ok; the acceptance floor is >= 1",
        ),
        _summary(
            "cohort_retained_exact",
            len(cohort_retained),
            "baseline exact parts that stayed exact in this cohort",
        ),
        _summary("cohort_lost_exact", len(cohort_lost), "cohort exact_ok losses"),
        _summary(
            "cohort_still_refused",
            sum(1 for row in cohort if row["after_status"] != EXACT_STATUS),
            "after rows not exact_ok (fit-complete refusals included)",
        ),
        _summary(
            "cohort_fit_complete",
            len(fit_complete_parts),
            "after rows past the per-face surface check (not a gain)",
        ),
        _summary(
            "cohort_fit_stage_gained",
            len(fit_stage_gained),
            "parts whose before refusal was unfitted-faces and the after run got past the fit",
        ),
        _summary(
            "cohort_after_unfitted_faces",
            sum(1 for row in cohort if row["after_cause"] == COHORT_CAUSE),
            "after rows still refusing at unfitted-faces",
        ),
        _summary(
            "cohort_missing_before",
            len(cohort) - len(cohort_before),
            "cohort parts without a before JSONL row (must be 0)",
        ),
        _summary(
            "cohort_missing_after",
            len(cohort) - len(cohort_after),
            "cohort parts without an after JSONL row (must be 0)",
        ),
        _summary(
            "cohort_parts_with_decoded_bytes_phase1",
            len(phase1_decoded),
            "phase-1 inventory: cohort parts with >= 1 decoded exact B-spline",
        ),
        _summary("cohort_emit_ms_median_before", _median(emit_before), "per-part emitter wall clock"),
        _summary("cohort_emit_ms_median_after", _median(emit_after), "per-part emitter wall clock"),
        _summary("cohort_emit_ms_max_before", f"{max(emit_before):.9g}" if emit_before else "", "per-part emitter wall clock"),
        _summary("cohort_emit_ms_max_after", f"{max(emit_after):.9g}" if emit_after else "", "per-part emitter wall clock"),
        _summary("cohort_emit_ms_delta_median", _median(emit_delta), "after - before, paired parts"),
        _summary(
            "cohort_emit_ms_delta_positive",
            sum(1 for value in emit_delta if value > 0.0),
            "paired parts whose after arm is slower",
        ),
        _summary(
            "cohort_after_timeouts",
            sum(1 for row in cohort if "timeout" in row["refusal_after"]),
            "after rows whose refusal is the runner's 300 s cap",
        ),
        _summary(
            "regression_sample_parts",
            len(regression),
            "even-spaced slice of the 530 dyn-125 exact_ok parts",
        ),
        _summary(
            "regression_floor",
            REGRESSION_FLOOR,
            "ticket floor on the retained exact_ok count",
        ),
        _summary(
            "regression_before_exact",
            sum(1 for row in regression if row["before_status"] == EXACT_STATUS),
            "before arm exact_ok",
        ),
        _summary(
            "regression_after_exact",
            sum(1 for row in regression if row["after_status"] == EXACT_STATUS),
            "after arm exact_ok",
        ),
        _summary(
            "regression_retained",
            len(regression_retained),
            "parts exact_ok before and after (must be >= regression_floor)",
        ),
        _summary(
            "regression_lost",
            len(regression_lost),
            "parts that stopped being exact_ok (target 0)",
        ),
        _summary(
            "regression_missing_before",
            len(regression) - len(regression_before),
            "regression parts without a before JSONL row (must be 0)",
        ),
        _summary(
            "regression_missing_after",
            len(regression) - len(regression_after),
            "regression parts without an after JSONL row (must be 0)",
        ),
        _summary("regression_emit_ms_median_before", _median(reg_emit_before), "per-part emitter wall clock"),
        _summary("regression_emit_ms_median_after", _median(reg_emit_after), "per-part emitter wall clock"),
        _summary("regression_emit_ms_max_before", f"{max(reg_emit_before):.9g}" if reg_emit_before else "", "per-part emitter wall clock"),
        _summary("regression_emit_ms_max_after", f"{max(reg_emit_after):.9g}" if reg_emit_after else "", "per-part emitter wall clock"),
        _summary("regression_emit_ms_delta_median", _median(reg_emit_delta), "after - before, paired parts"),
        _summary(
            "dyn125_exact_ok_population",
            dyn125_exact_ok_population,
            "denominator of the non-regression set in dyn-125-dev-parts.csv",
        ),
        *[_summary(name, value, "dyn-134 phase-2 retry bound") for name, value in bounds],
    ]


def _dense_bounds() -> list[tuple[str, str]]:
    from catpart.brep import surface_fit as sf

    return [
        ("dense_retry_grid", f"{sf.BSPLINE_DENSE_GRID}x{sf.BSPLINE_DENSE_GRID}"),
        ("dense_retry_iterations", str(sf.BSPLINE_DENSE_MAX_ITERATIONS)),
        ("dense_retry_surfaces_per_group", str(sf.BSPLINE_DENSE_RETRY_SURFACES)),
        ("dense_retry_max_points", str(sf.BSPLINE_DENSE_RETRY_MAX_POINTS)),
        ("dense_retry_subset_points", str(sf.BSPLINE_DENSE_SUBSET_POINTS)),
        ("dense_retry_budget_per_part", str(sf.BSPLINE_DENSE_RETRY_BUDGET)),
    ]


def _summary(metric: str, value: object, note: str) -> dict[str, str]:
    return {"metric": metric, "value": str(value), "note": note}


def _write_csv(
    path: Path, columns: Sequence[str], rows: Sequence[dict[str, str]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def build_csvs(
    *,
    parts_csv: Path,
    far_parts_csv: Path,
    before_jsonl: Path,
    after_jsonl: Path,
    regression_before_jsonl: Path,
    regression_after_jsonl: Path,
    data_dir: Path,
    cohort_size: int,
    regression_size: int,
) -> tuple[int, int]:
    cohort = cohort_rows(
        parts_csv=parts_csv,
        far_parts_csv=far_parts_csv,
        before_jsonl=before_jsonl,
        after_jsonl=after_jsonl,
        cohort_size=cohort_size,
    )
    regression = regression_rows(
        parts_csv=parts_csv,
        before_jsonl=regression_before_jsonl,
        after_jsonl=regression_after_jsonl,
        regression_size=regression_size,
    )
    baseline = _read_rows(parts_csv)
    population = sum(1 for row in baseline if row.get("status") == EXACT_STATUS)
    summary = summary_rows(
        cohort, regression, dyn125_exact_ok_population=population
    )
    _write_csv(data_dir / COHORT_CSV_NAME, COHORT_COLUMNS, cohort)
    _write_csv(data_dir / REGRESSION_CSV_NAME, REGRESSION_COLUMNS, regression)
    _write_csv(data_dir / SUMMARY_CSV_NAME, SUMMARY_COLUMNS, summary)
    return len(cohort), len(regression)


# ---------------------------------------------------------------------------
# Check
# ---------------------------------------------------------------------------


class CheckError(SystemExit):
    pass


def _load_csv(path: Path, columns: Sequence[str]) -> list[dict[str, str]]:
    if not path.is_file():
        raise CheckError(f"check: missing {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        if header != tuple(columns):
            raise CheckError(
                f"check: {path.name} header mismatch: {header} != {tuple(columns)}"
            )
        return list(reader)


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise CheckError(f"check: {message}")


def _check_selection(
    *,
    parts_csv: Path,
    rows: Sequence[dict[str, str]],
    cohort_size: int,
    regression_size: int,
    kind: str,
) -> list[dict[str, str]]:
    expected_cohort, expected_regression = select_sets(
        parts_csv,
        cohort_size=cohort_size,
        regression_size=regression_size,
    )
    expected = expected_cohort if kind == "cohort" else expected_regression
    expected_ids = [row["sha256"].strip() for row in expected]
    actual_ids = [row["part_id"] for row in rows]
    _assert(
        actual_ids == expected_ids,
        f"{kind} part ids are not the deterministic sha256 selection",
    )
    baseline = {row["sha256"].strip(): row for row in _read_rows(parts_csv)}
    return [baseline[part_id] for part_id in expected_ids]


def check_family(
    *,
    parts_csv: Path,
    far_parts_csv: Path,
    data_dir: Path,
    cohort_size: int,
    regression_size: int,
) -> None:
    cohort = _load_csv(data_dir / COHORT_CSV_NAME, COHORT_COLUMNS)
    regression = _load_csv(data_dir / REGRESSION_CSV_NAME, REGRESSION_COLUMNS)
    summary = _load_csv(data_dir / SUMMARY_CSV_NAME, SUMMARY_COLUMNS)
    _assert(len(cohort) == cohort_size, f"cohort has {len(cohort)} rows, want {cohort_size}")
    _assert(
        len(regression) == regression_size,
        f"regression has {len(regression)} rows, want {regression_size}",
    )
    cohort_baseline = _check_selection(
        parts_csv=parts_csv,
        rows=cohort,
        cohort_size=cohort_size,
        regression_size=regression_size,
        kind="cohort",
    )
    regression_baseline = _check_selection(
        parts_csv=parts_csv,
        rows=regression,
        cohort_size=cohort_size,
        regression_size=regression_size,
        kind="regression",
    )
    far = {row["part_id"]: row for row in _read_rows(far_parts_csv)}
    for row, baseline in zip(cohort, cohort_baseline):
        _assert(
            row["dyn125_status"] == baseline.get("status", ""),
            f"{row['part_id'][:12]} dyn125_status drifted",
        )
        _assert(
            row["dyn125_cause"] == baseline.get("primary_cause", ""),
            f"{row['part_id'][:12]} dyn125_cause drifted",
        )
        _assert(
            row["local_path"] == baseline.get("local_path", ""),
            f"{row['part_id'][:12]} local_path drifted",
        )
        _assert(
            row["movement"] == movement(row["before_status"], row["after_status"]),
            f"{row['part_id'][:12]} movement does not recompute",
        )
        _assert(
            row["fit_complete"]
            == str(fit_complete(_record_from_csv(row))),
            f"{row['part_id'][:12]} fit_complete does not recompute",
        )
        expected_delta = _delta(row["emit_ms_before"], row["emit_ms_after"])
        _assert(
            row["emit_delta_ms"] == expected_delta,
            f"{row['part_id'][:12]} emit_delta_ms does not recompute",
        )
        census = far.get(row["part_id"])
        for source, target in (
            ("n_far_groups", "n_far_groups"),
            ("n_h1_decoded_confirmed", "n_h1_decoded_confirmed"),
            ("n_h1_decoded_dense_confirmed", "n_h1_decoded_dense_confirmed"),
        ):
            expected_census = census.get(target, "") if census else ""
            _assert(
                row[source] == expected_census,
                f"{row['part_id'][:12]} {source} does not match the phase-1 census",
            )
    for row, baseline in zip(regression, regression_baseline):
        _assert(
            row["dyn125_status"] == baseline.get("status", ""),
            f"{row['part_id'][:12]} dyn125_status drifted",
        )
        _assert(
            row["movement"] == movement(row["before_status"], row["after_status"]),
            f"{row['part_id'][:12]} movement does not recompute",
        )
        _assert(
            row["emit_delta_ms"] == _delta(row["emit_ms_before"], row["emit_ms_after"]),
            f"{row['part_id'][:12]} emit_delta_ms does not recompute",
        )
    _assert(
        all(row["movement"] != "lost" for row in regression),
        "regression sample lost exact_ok parts",
    )
    retained = sum(1 for row in regression if row["movement"] == "retained")
    _assert(
        retained >= REGRESSION_FLOOR,
        f"retained {retained} is below the {REGRESSION_FLOOR}-part floor",
    )
    baseline_rows = _read_rows(parts_csv)
    population = sum(1 for row in baseline_rows if row.get("status") == EXACT_STATUS)
    expected_summary = summary_rows(
        cohort, regression, dyn125_exact_ok_population=population
    )
    actual_summary = {row["metric"]: row["value"] for row in summary}
    _assert(
        list(actual_summary) == [row["metric"] for row in expected_summary],
        "summary metric set/order drifted",
    )
    for expected in expected_summary:
        name = expected["metric"]
        _assert(
            actual_summary.get(name) == expected["value"],
            f"summary {name}: {actual_summary.get(name)!r} != {expected['value']!r}",
        )


def _record_from_csv(row: dict[str, str]) -> dict[str, Any]:
    """A corpus-runner-shaped record from one committed result row."""

    return {
        "status": row["after_status"],
        "refusal": row["refusal_after"],
        "n_faces": row["after_n_faces"],
        "by_surface": {},
        "by_provenance": {},
        "max_vertex_dist_mm": row["after_max_vertex_dist_mm"],
        "rel_volume_err": row["after_rel_volume_err"],
        "volume_tol_rel": row["after_volume_tol_rel"],
        "emit_ms": row["emit_ms_after"],
        "validate_ms": row["validate_ms_after"],
    }


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _selftest() -> int:
    failures: list[str] = []

    rows = [
        {"sha256": "b"},
        {"sha256": "a"},
        {"sha256": "c"},
        {"sha256": "d"},
        {"sha256": "e"},
    ]
    sample = even_sample(rows, 3)
    if [row["sha256"] for row in sample] != ["a", "c", "e"]:
        failures.append(f"even_sample: {[row['sha256'] for row in sample]}")

    cases = [
        ("emitter_refused", "unfitted-faces", 0, "still_refused"),
        ("emitter_refused", "edge-spline-exceeded", 1, "still_refused"),
        ("emitter_refused", "unsupported-surface:FOO", 1, "still_refused"),
        ("validation_failed", "rule3", 1, "still_refused"),
        ("exact_ok", "", 1, "gained"),
    ]
    for status, cause, expected_fit, expected_movement in cases:
        record = {"status": status, "refusal": cause}
        if fit_complete(record) != expected_fit:
            failures.append(f"fit_complete({status},{cause})")
        if movement("emitter_refused", status) != expected_movement:
            failures.append(f"movement({status},{cause})")
    if fit_complete({"status": "error", "refusal": "timeout"}) != 0:
        failures.append("error row counted as fit-complete")

    cohort = [
        {
            "before_status": COHORT_STATUS,
            "before_cause": COHORT_CAUSE,
            "after_status": EXACT_STATUS,
            "after_cause": "",
            "movement": "gained",
            "fit_complete": "1",
            "n_decoded_surfaces_phase1": "2",
            "emit_ms_before": "10",
            "emit_ms_after": "20",
            "emit_delta_ms": "10",
            "refusal_after": "",
        },
        {
            "before_status": COHORT_STATUS,
            "before_cause": COHORT_CAUSE,
            "after_status": COHORT_STATUS,
            "after_cause": COHORT_CAUSE,
            "movement": "still_refused",
            "fit_complete": "0",
            "n_decoded_surfaces_phase1": "",
            "emit_ms_before": "10",
            "emit_ms_after": "20",
            "emit_delta_ms": "10",
            "refusal_after": "unfitted-faces",
        },
        {
            "before_status": COHORT_STATUS,
            "before_cause": COHORT_CAUSE,
            "after_status": COHORT_STATUS,
            "after_cause": "edge-spline-exceeded",
            "movement": "still_refused",
            "fit_complete": "1",
            "n_decoded_surfaces_phase1": "",
            "emit_ms_before": "10",
            "emit_ms_after": "20",
            "emit_delta_ms": "10",
            "refusal_after": "edge-spline-exceeded",
        },
    ]
    regression = [
        {
            "before_status": EXACT_STATUS,
            "after_status": EXACT_STATUS,
            "movement": "retained",
            "emit_ms_before": "1",
            "emit_ms_after": "2",
            "emit_delta_ms": "1",
        }
    ]
    summary = {
        row["metric"]: row["value"]
        for row in summary_rows(cohort, regression, dyn125_exact_ok_population=530)
    }
    expected = {
        "cohort_sample_parts": "3",
        "cohort_gained_exact": "1",
        "cohort_fit_complete": "2",
        "cohort_fit_stage_gained": "2",
        "cohort_after_unfitted_faces": "1",
        "cohort_emit_ms_delta_median": "10",
        "regression_retained": "1",
        "regression_lost": "0",
        "dyn125_exact_ok_population": "530",
        "dense_retry_grid": "24x24",
    }
    for name, value in expected.items():
        if summary.get(name) != value:
            failures.append(f"summary {name}: {summary.get(name)!r} != {value!r}")

    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    print("selftest OK: even sample, movement, fit-complete and summary arithmetic")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="dyn-134 phase-2 sample selection and before/after CSVs"
    )
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS_CSV)
    parser.add_argument("--far-parts-csv", type=Path, default=DEFAULT_FAR_PARTS_CSV)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--cohort-size", type=int, default=DEFAULT_COHORT_SAMPLE)
    parser.add_argument(
        "--regression-size", type=int, default=DEFAULT_REGRESSION_SAMPLE
    )
    parser.add_argument("--write-manifests", action="store_true")
    parser.add_argument("--build-csvs", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.selftest:
        return _selftest()
    if args.check:
        check_family(
            parts_csv=args.parts_csv,
            far_parts_csv=args.far_parts_csv,
            data_dir=args.data_dir,
            cohort_size=args.cohort_size,
            regression_size=args.regression_size,
        )
        print(
            "check OK: dyn-134 phase-2 cohort/regression/summary recompute "
            f"({args.cohort_size}+{args.regression_size} parts)"
        )
        return 0
    if args.write_manifests:
        cohort, regression = write_manifests(
            parts_csv=args.parts_csv,
            manifest=args.manifest,
            out_dir=args.out_dir,
            cohort_size=args.cohort_size,
            regression_size=args.regression_size,
        )
        print(f"manifests: cohort={cohort} regression={regression} in {args.out_dir}")
        return 0
    if args.build_csvs:
        run = args.out_dir
        cohort, regression = build_csvs(
            parts_csv=args.parts_csv,
            far_parts_csv=args.far_parts_csv,
            before_jsonl=run / "cohort-before.jsonl",
            after_jsonl=run / "cohort-after.jsonl",
            regression_before_jsonl=run / "regression-before.jsonl",
            regression_after_jsonl=run / "regression-after.jsonl",
            data_dir=args.data_dir,
            cohort_size=args.cohort_size,
            regression_size=args.regression_size,
        )
        print(f"built: cohort={cohort} regression={regression} in {args.data_dir}")
        return 0
    parser.print_help()
    return 2



if __name__ == "__main__":
    sys.exit(main())
