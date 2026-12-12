#!/usr/bin/env python3
"""dyn-127 sample selection and before/after measurement (ticket harness).

Two deterministic sets, both derived from committed dyn-125 artifacts:

* **cohort sample** -- the same even-spaced, sha256-ordered 99 parts of the
  ``emitter_refused,unfitted-faces`` class that
  :mod:`diag_unfitted_faces_dyn127` censuses;
* **regression sample** -- an even-spaced, sha256-ordered slice of the 530
  dyn-125 ``exact_ok`` parts (default 160, the ticket floor is 150); every
  one must stay ``exact_ok`` after the change.

Modes::

    # write the subset manifests the corpus runner consumes
    build_dyn127_sample.py --write-manifests --out-dir RUN_DIR

    # runner call, under the dyn-125 lock/ulimit contract:
    exact_step_corpus_run.py --split dev --manifest RUN_DIR/cohort-manifest.csv \
        --corpus-root /home/alan/dev/catpart-corpus \
        --emitter exact_step_emitter:emit_exact_step \
        --occ-python ~/.local/share/catpart-occ/bin/python \
        --out-jsonl RUN_DIR/cohort-after.jsonl --resume

    # deterministic CSVs (joins the dyn-125 baseline with the after runs)
    build_dyn127_sample.py --build-csvs --out-dir RUN_DIR

    # verifies the committed CSV family
    build_dyn127_sample.py --check

    # arithmetic self-test (no corpus)
    build_dyn127_sample.py --selftest

Every figure in the dyn-127 note's measurement section is a cell or an
arithmetic over the CSVs written here.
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
DEFAULT_RUN_DIR = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-127"
)
DEFAULT_COHORT_MANIFEST = DEFAULT_RUN_DIR / "cohort-manifest.csv"
DEFAULT_REGRESSION_MANIFEST = DEFAULT_RUN_DIR / "regression-manifest.csv"

DEFAULT_COHORT_CSV = DATA / "dyn-127-cohort-results.csv"
DEFAULT_REGRESSION_CSV = DATA / "dyn-127-regression-results.csv"
DEFAULT_RUN_SUMMARY_CSV = DATA / "dyn-127-run-summary.csv"

COHORT_STATUS = "emitter_refused"
COHORT_CAUSE = "unfitted-faces"
EXACT_STATUS = "exact_ok"
DEFAULT_COHORT_SAMPLE = 99
DEFAULT_REGRESSION_SAMPLE = 160

COHORT_COLUMNS = (
    "part_id",
    "census_band",
    "local_path",
    "dyn125_status",
    "dyn125_cause",
    "dyn127_status",
    "dyn127_cause",
    "movement",
    "fit_complete",
    "n_unfitted_groups",
    "n_unfitted_in_solids",
    "n_class_search_miss",
    "n_class_bspline_control_cap",
    "n_class_disjoint_components",
    "n_class_near_miss",
    "n_class_far_above_tolerance",
    "n_class_probe_gate_exceeded",
    "n_solids",
    "n_faces",
    "n_planes",
    "n_cylinders",
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_other_surfaces",
    "n_decoded",
    "n_fitted",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "volume_tol_rel",
    "emit_ms",
    "validate_ms",
    "refusal",
)
REGRESSION_COLUMNS = (
    "part_id",
    "local_path",
    "dyn125_status",
    "dyn127_status",
    "dyn127_cause",
    "movement",
    "fit_complete",
    "n_faces",
    "n_planes",
    "n_cylinders",
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_other_surfaces",
    "n_decoded",
    "n_fitted",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "volume_tol_rel",
    "emit_ms",
    "validate_ms",
    "refusal",
)
SUMMARY_COLUMNS = (
    "metric",
    "value",
    "note",
)
MANIFEST_REQUIRED = ("sha256", "kind", "split", "local_path")
#: Emitter refusals raised *after* every face of every closed solid has a
#: fitted/decoded surface: the refusal is downstream of the surface fit.
POST_SURFACE_EMITTER_REFUSALS = frozenset(
    {
        "edge-spline-exceeded",
        "corner-refit-residual-exceeded",
        "corner-refit-exceeded",
        "render-failed",
    }
)
#: Emitter ``by_surface`` entities -> result CSV columns (cp-00 vocabulary).
SURFACE_COLUMNS = {
    "PLANE": "n_planes",
    "CYLINDRICAL_SURFACE": "n_cylinders",
    "CONICAL_SURFACE": "n_cones",
    "SPHERICAL_SURFACE": "n_spheres",
    "TOROIDAL_SURFACE": "n_tori",
}


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _sha_key(record: dict[str, str]) -> str:
    return (record.get("sha256") or "").strip()


def even_sample(rows: list[dict[str, str]], size: int) -> list[dict[str, str]]:
    """Even-spaced sample of the sha256-sorted rows (order independent)."""

    if size <= 0:
        return []
    ordered = sorted(rows, key=_sha_key)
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


def _manifest_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or ())
        rows = list(reader)
    missing = [name for name in MANIFEST_REQUIRED if name not in fieldnames]
    if missing:
        raise SystemExit(f"manifest {path} lacks required columns {missing}")
    return fieldnames, rows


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
    fieldnames, manifest_rows = _manifest_rows(manifest)
    by_sha = {row["sha256"].strip(): row for row in manifest_rows}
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
# After-run loading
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
    """The corpus runner's documented cause priority, re-implemented.

    The runner JSONL carries the raw ``status``/``refusal`` pair; the CSV
    family records the normalized cause so prose and the committed table
    agree (dyn-125 uses the same literal mapping).
    """

    status = str(record.get("status", ""))
    refusal = record.get("refusal")
    if status == "emitter_refused":
        return str(refusal or "unknown-refusal")
    if status == "error":
        message = str(refusal or "unknown-error")
        return message.split(":", 1)[0].strip() or "unknown-error"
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


def _metric(record: dict[str, Any], key: str) -> str:
    value = record.get(key)
    if value is None:
        metric = record.get("metric") or {}
        value = metric.get(key)
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.9g}"
    return str(value)


def _after_row(record: dict[str, Any] | None) -> dict[str, str]:
    if record is None:
        return {
            "dyn127_status": "missing",
            "dyn127_cause": "not-run",
            "refusal": "",
            "n_faces": "",
            "n_planes": "",
            "n_cylinders": "",
            "n_cones": "",
            "n_spheres": "",
            "n_tori": "",
            "n_other_surfaces": "",
            "n_decoded": "",
            "n_fitted": "",
            "rel_volume_err": "",
            "max_vertex_dist_mm": "",
            "volume_tol_rel": "",
            "emit_ms": "",
            "validate_ms": "",
        }
    by_surface = dict(record.get("by_surface") or {})
    by_provenance = dict(record.get("by_provenance") or {})
    surfaces = {
        column: str(int(by_surface.get(entity, 0)))
        for entity, column in SURFACE_COLUMNS.items()
    }
    surfaces["n_other_surfaces"] = str(
        sum(
            int(count)
            for entity, count in by_surface.items()
            if entity not in SURFACE_COLUMNS
        )
    )
    return {
        "dyn127_status": str(record.get("status", "")),
        "dyn127_cause": primary_cause(record),
        "refusal": str(record.get("refusal") or ""),
        "n_faces": _metric(record, "n_faces"),
        **surfaces,
        "n_decoded": str(int(by_provenance.get("decoded", 0))),
        "n_fitted": str(int(by_provenance.get("fitted", 0))),
        "rel_volume_err": _metric(record, "rel_volume_err"),
        "max_vertex_dist_mm": _metric(record, "max_vertex_dist_mm"),
        "volume_tol_rel": _metric(record, "volume_tol_rel"),
        "emit_ms": _metric(record, "emit_ms"),
        "validate_ms": _metric(record, "validate_ms"),
    }


def _fit_complete(status: str, cause: str) -> str:
    """Whether the after run got past the per-face surface check.

    ``emitter_refused`` rows whose refusal class is a render/topology
    failure (see :data:`POST_SURFACE_EMITTER_REFUSALS`) had a surface for
    every face the emitter inspected; ``validation_failed`` rows emitted a
    STEP and were rejected by Rule 1/2/3.  ``unfitted-faces`` and
    ``unsupported-surface:*`` are fit-stage refusals; ``error``/timeout
    rows prove nothing either way.
    """

    if status == EXACT_STATUS or status == "validation_failed":
        return "1"
    if status == "emitter_refused":
        cause_key = cause.split(":", 1)[0]
        if cause in POST_SURFACE_EMITTER_REFUSALS or cause_key in (
            POST_SURFACE_EMITTER_REFUSALS
        ):
            return "1"
    return "0"


def _movement(before: str, after: str, expected_exact: bool) -> str:
    if after == "missing":
        return "missing"
    if expected_exact:
        return "retained" if after == EXACT_STATUS else "lost"
    if after == EXACT_STATUS:
        return "gained"
    return "still_refused"


# ---------------------------------------------------------------------------
# CSV build
# ---------------------------------------------------------------------------


def build_csvs(
    *,
    parts_csv: Path,
    census_parts_csv: Path,
    cohort_after_jsonl: Path,
    regression_after_jsonl: Path,
    out_cohort_csv: Path,
    out_regression_csv: Path,
    out_summary_csv: Path,
    cohort_size: int,
    regression_size: int,
) -> tuple[int, int, int]:
    cohort, regression = select_sets(
        parts_csv, cohort_size=cohort_size, regression_size=regression_size
    )
    baseline = {row["sha256"].strip(): row for row in _read_rows(parts_csv)}
    census = {
        row["part_id"]: row for row in _read_rows(census_parts_csv)
    }
    cohort_after = _load_jsonl(cohort_after_jsonl)
    regression_after = _load_jsonl(regression_after_jsonl)

    cohort_rows: list[dict[str, str]] = []
    for record in cohort:
        part_id = record["sha256"].strip()
        after = _after_row(cohort_after.get(part_id))
        classes = census.get(part_id, {})
        row = {
            "part_id": part_id,
            "census_band": record.get("census_band", ""),
            "local_path": record.get("local_path", ""),
            "dyn125_status": record.get("status", ""),
            "dyn125_cause": record.get("primary_cause", ""),
            "movement": _movement(record.get("status", ""), after["dyn127_status"], False),
            "fit_complete": _fit_complete(
                after["dyn127_status"], after["dyn127_cause"]
            ),
            "n_unfitted_groups": classes.get("n_unfitted_groups", ""),
            "n_unfitted_in_solids": classes.get("n_unfitted_in_solids", ""),
            "n_class_search_miss": classes.get("n_class_search_miss", ""),
            "n_class_bspline_control_cap": classes.get(
                "n_class_bspline_control_cap", ""
            ),
            "n_class_disjoint_components": classes.get(
                "n_class_disjoint_components", ""
            ),
            "n_class_near_miss": classes.get("n_class_near_miss", ""),
            "n_class_far_above_tolerance": classes.get(
                "n_class_far_above_tolerance", ""
            ),
            "n_class_probe_gate_exceeded": classes.get(
                "n_class_probe_gate_exceeded", ""
            ),
            "n_solids": classes.get("n_solids", ""),
        }
        row.update(after)
        cohort_rows.append(row)

    regression_rows: list[dict[str, str]] = []
    for record in regression:
        part_id = record["sha256"].strip()
        after = _after_row(regression_after.get(part_id))
        row = {
            "part_id": part_id,
            "local_path": record.get("local_path", ""),
            "dyn125_status": record.get("status", ""),
            "movement": _movement(record.get("status", ""), after["dyn127_status"], True),
            "fit_complete": _fit_complete(
                after["dyn127_status"], after["dyn127_cause"]
            ),
        }
        row.update(after)
        regression_rows.append(row)

    _write_csv(out_cohort_csv, COHORT_COLUMNS, cohort_rows)
    _write_csv(out_regression_csv, REGRESSION_COLUMNS, regression_rows)
    summary = _summary_rows(
        cohort_rows,
        regression_rows,
        cohort_size=cohort_size,
        regression_size=regression_size,
        baseline_rows=baseline,
    )
    _write_csv(out_summary_csv, SUMMARY_COLUMNS, summary)
    return len(cohort_rows), len(regression_rows), len(summary)


def _summary_rows(
    cohort_rows: list[dict[str, str]],
    regression_rows: list[dict[str, str]],
    *,
    cohort_size: int,
    regression_size: int,
    baseline_rows: dict[str, dict[str, str]],
) -> list[dict[str, str]]:
    gained = sum(1 for row in cohort_rows if row["movement"] == "gained")
    still = sum(1 for row in cohort_rows if row["movement"] == "still_refused")
    missing = sum(1 for row in cohort_rows if row["movement"] == "missing")
    retained = sum(1 for row in regression_rows if row["movement"] == "retained")
    lost = sum(1 for row in regression_rows if row["movement"] == "lost")
    regression_missing = sum(
        1 for row in regression_rows if row["movement"] == "missing"
    )
    in_solid = [
        row
        for row in cohort_rows
        if int(row["n_unfitted_in_solids"] or 0) > 0
    ]
    in_solid_gained = sum(1 for row in in_solid if row["movement"] == "gained")
    exact_baseline = sum(
        1 for row in baseline_rows.values() if row.get("status") == EXACT_STATUS
    )
    rows = [
        {
            "metric": "cohort_sample_parts",
            "value": str(len(cohort_rows)),
            "note": "even-spaced dyn-125 emitter_refused,unfitted-faces sample",
        },
        {
            "metric": "cohort_requested",
            "value": str(cohort_size),
            "note": "selection size before the even-spaced clamp",
        },
        {
            "metric": "cohort_gained_exact",
            "value": str(gained),
            "note": "sample parts whose status moved to exact_ok",
        },
        {
            "metric": "cohort_still_refused",
            "value": str(still),
            "note": "sample parts still refused after the change",
        },
        {
            "metric": "cohort_missing",
            "value": str(missing),
            "note": "sample parts with no after-run JSONL row (must be 0)",
        },
        {
            "metric": "cohort_in_solid_groups_parts",
            "value": str(len(in_solid)),
            "note": "sample parts whose census found >= 1 in-solid unfitted group",
        },
        {
            "metric": "cohort_in_solid_groups_gained",
            "value": str(in_solid_gained),
            "note": "of those, parts that became exact_ok",
        },
        {
            "metric": "cohort_fit_complete",
            "value": str(
                sum(1 for row in cohort_rows if row["fit_complete"] == "1")
            ),
            "note": "sample parts the after run got past the per-face "
            "surface check (exact or a post-surface refusal)",
        },
        {
            "metric": "regression_sample_parts",
            "value": str(len(regression_rows)),
            "note": "even-spaced slice of the 530 dyn-125 exact_ok parts",
        },
        {
            "metric": "regression_requested",
            "value": str(regression_size),
            "note": "selection size before the even-spaced clamp",
        },
        {
            "metric": "regression_retained",
            "value": str(retained),
            "note": "regression parts still exact_ok (must equal the sample size)",
        },
        {
            "metric": "regression_lost",
            "value": str(lost),
            "note": "regression parts that stopped being exact_ok (target 0)",
        },
        {
            "metric": "regression_missing",
            "value": str(regression_missing),
            "note": "regression parts with no after-run JSONL row (must be 0)",
        },
        {
            "metric": "dyn125_exact_ok_population",
            "value": str(exact_baseline),
            "note": "denominator of the non-regression set in dyn-125-dev-parts.csv",
        },
    ]
    for name in (
        "n_class_search_miss",
        "n_class_bspline_control_cap",
        "n_class_disjoint_components",
        "n_class_near_miss",
        "n_class_far_above_tolerance",
        "n_class_probe_gate_exceeded",
    ):
        rows.append(
            {
                "metric": f"cohort_{name}",
                "value": str(
                    sum(1 for row in cohort_rows if int(row[name] or 0) > 0)
                ),
                "note": "sample parts carrying >= 1 group of that census class",
            }
        )
    return rows


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


# ---------------------------------------------------------------------------
# Checker
# ---------------------------------------------------------------------------


def check(
    *,
    out_cohort_csv: Path,
    out_regression_csv: Path,
    out_summary_csv: Path,
) -> int:
    errors: list[str] = []
    cohort = _read_rows(out_cohort_csv)
    regression = _read_rows(out_regression_csv)
    summary = {row["metric"]: row["value"] for row in _read_rows(out_summary_csv)}
    with out_cohort_csv.open(encoding="utf-8") as handle:
        if handle.readline().strip() != ",".join(COHORT_COLUMNS):
            errors.append(f"{out_cohort_csv}: unexpected header width")
    with out_regression_csv.open(encoding="utf-8") as handle:
        if handle.readline().strip() != ",".join(REGRESSION_COLUMNS):
            errors.append(f"{out_regression_csv}: unexpected header width")
    gained = sum(1 for row in cohort if row["movement"] == "gained")
    lost = sum(1 for row in regression if row["movement"] == "lost")
    if summary.get("cohort_gained_exact") != str(gained):
        errors.append(f"cohort_gained_exact {summary.get('cohort_gained_exact')} != {gained}")
    if summary.get("regression_lost") != str(lost):
        errors.append(f"regression_lost {summary.get('regression_lost')} != {lost}")
    if summary.get("cohort_sample_parts") != str(len(cohort)):
        errors.append("cohort_sample_parts does not recompute")
    if summary.get("regression_sample_parts") != str(len(regression)):
        errors.append("regression_sample_parts does not recompute")
    if summary.get("cohort_fit_complete") != str(
        sum(1 for row in cohort if row["fit_complete"] == "1")
    ):
        errors.append("cohort_fit_complete does not recompute")
    if summary.get("dyn125_exact_ok_population") != str(
        sum(
            1
            for row in _read_rows(DEFAULT_PARTS_CSV)
            if row.get("status") == EXACT_STATUS
        )
    ):
        errors.append("dyn125_exact_ok_population does not recompute")
    for row in cohort:
        if row["movement"] not in (
            "gained",
            "still_refused",
            "missing",
        ):
            errors.append(f"cohort movement {row['movement']!r}")
        if row["dyn127_status"] not in (
            "exact_ok",
            "emitter_refused",
            "validation_failed",
            "error",
            "missing",
        ):
            errors.append(f"cohort status {row['dyn127_status']!r}")
    for row in regression:
        if row["movement"] not in ("retained", "lost", "missing"):
            errors.append(f"regression movement {row['movement']!r}")
    if errors:
        for error in errors:
            print(f"check: FAIL - {error}", file=sys.stderr)
        return 1
    print(
        f"check: OK - {len(cohort)} cohort parts ({gained} gained), "
        f"{len(regression)} regression parts ({lost} lost)",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------


def selftest() -> int:
    failures: list[str] = []
    rows = [{"sha256": f"{index:064x}"} for index in range(11)]
    for size in (1, 2, 5, 11, 20):
        sampled = even_sample(rows, size)
        want = min(size, len(rows))
        if len(sampled) != want:
            failures.append(f"even_sample({size}) -> {len(sampled)}")
        if len({row['sha256'] for row in sampled}) != len(sampled):
            failures.append(f"even_sample({size}) repeated a row")
    if even_sample(rows, 4) != even_sample(list(reversed(rows)), 4):
        failures.append("even_sample is not order independent")
    if _movement(COHORT_STATUS, EXACT_STATUS, False) != "gained":
        failures.append("gained movement")
    if _movement(COHORT_STATUS, COHORT_STATUS, False) != "still_refused":
        failures.append("still_refused movement")
    if _movement(EXACT_STATUS, EXACT_STATUS, True) != "retained":
        failures.append("retained movement")
    if _movement(EXACT_STATUS, COHORT_STATUS, True) != "lost":
        failures.append("lost movement")
    if _movement(EXACT_STATUS, "missing", True) != "missing":
        failures.append("missing movement")
    after = _after_row(None)
    if after["dyn127_status"] != "missing":
        failures.append("missing after row")
    if failures:
        for failure in failures:
            print(f"selftest: FAIL - {failure}", file=sys.stderr)
        return 1
    print("selftest: OK", file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_dyn127_sample",
        description="dyn-127 cohort/regression sample selection and measurement",
    )
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS_CSV)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--census-parts-csv", type=Path, default=DATA / "dyn-127-unfitted-parts.csv")
    parser.add_argument("--cohort-after-jsonl", type=Path, default=None)
    parser.add_argument("--regression-after-jsonl", type=Path, default=None)
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--out-cohort-csv", type=Path, default=DEFAULT_COHORT_CSV)
    parser.add_argument("--out-regression-csv", type=Path, default=DEFAULT_REGRESSION_CSV)
    parser.add_argument("--out-summary-csv", type=Path, default=DEFAULT_RUN_SUMMARY_CSV)
    parser.add_argument("--cohort-size", type=int, default=DEFAULT_COHORT_SAMPLE)
    parser.add_argument("--regression-size", type=int, default=DEFAULT_REGRESSION_SAMPLE)
    parser.add_argument("--write-manifests", action="store_true")
    parser.add_argument("--build-csvs", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.selftest:
        return selftest()
    if args.check:
        return check(
            out_cohort_csv=args.out_cohort_csv,
            out_regression_csv=args.out_regression_csv,
            out_summary_csv=args.out_summary_csv,
        )
    cohort_jsonl = args.cohort_after_jsonl or (args.run_dir / "cohort-after.jsonl")
    regression_jsonl = args.regression_after_jsonl or (
        args.run_dir / "regression-after.jsonl"
    )
    if args.write_manifests:
        cohort_count, regression_count = write_manifests(
            parts_csv=args.parts_csv,
            manifest=args.manifest,
            out_dir=args.run_dir,
            cohort_size=args.cohort_size,
            regression_size=args.regression_size,
        )
        print(
            f"wrote {cohort_count} cohort rows and {regression_count} "
            f"regression rows to {args.run_dir}",
            file=sys.stderr,
        )
        return 0
    if args.build_csvs:
        build_csvs(
            parts_csv=args.parts_csv,
            census_parts_csv=args.census_parts_csv,
            cohort_after_jsonl=cohort_jsonl,
            regression_after_jsonl=regression_jsonl,
            out_cohort_csv=args.out_cohort_csv,
            out_regression_csv=args.out_regression_csv,
            out_summary_csv=args.out_summary_csv,
            cohort_size=args.cohort_size,
            regression_size=args.regression_size,
        )
        print("built dyn-127 result CSVs", file=sys.stderr)
        return 0
    _parser().print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
