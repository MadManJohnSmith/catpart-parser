"""CI-safe checks for the dyn-127 evidence CSV family.

Two committed families and their deterministic builders:

* ``dyn-127-unfitted-{face-census,parts,census-summary}.csv`` -- the
  pre-fix census of the dyn-125 ``emitter_refused,unfitted-faces`` cohort
  sample, built by :mod:`scripts.triage.diag_unfitted_faces_dyn127`;
* ``dyn-127-{cohort,regression}-results.csv`` + ``dyn-127-run-summary.csv``
  -- the before/after OCCT measurement, built by
  :mod:`scripts.triage.build_dyn127_sample`.

The corpus-free assertions are: the committed summary cells recompute
from the committed per-row CSVs, the builders round-trip synthetic JSONL
into a checked family, and the checker refuses a tampered cell.  The
corpus-dependent census/OCCT numbers are never re-derived here.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIAG = ROOT / "scripts/triage/diag_unfitted_faces_dyn127.py"
SAMPLE = ROOT / "scripts/triage/build_dyn127_sample.py"
LM_PROBE = ROOT / "scripts/triage/probe_dyn127_lm_budget.py"
DATA = ROOT / "docs/evidence/data"

CENSUS_GROUP_CSV = DATA / "dyn-127-unfitted-face-census.csv"
CENSUS_PART_CSV = DATA / "dyn-127-unfitted-parts.csv"
CENSUS_SUMMARY_CSV = DATA / "dyn-127-unfitted-census-summary.csv"
SAMPLE_COHORT_CSV = DATA / "dyn-127-cohort-results.csv"
SAMPLE_REGRESSION_CSV = DATA / "dyn-127-regression-results.csv"
SAMPLE_SUMMARY_CSV = DATA / "dyn-127-run-summary.csv"
LM_BUDGET_CSV = DATA / "dyn-127-near-miss-lm-budget.csv"


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _group(
    part_id: str,
    face_id: int,
    cls: str,
    *,
    in_solid: int = 1,
    best_max_mm: float | None = 0.05,
) -> dict[str, object]:
    return {
        "face_id": str(face_id),
        "component_id": "0",
        "emitted_face_id": str(face_id),
        "provenance": "record",
        "in_solid": in_solid,
        "n_triangles": 8,
        "n_points": 9,
        "bbox_diag_mm": 2.0,
        "n_components": 1,
        "n_split_components_15deg": 1,
        "best_family": "cylinder" if best_max_mm is not None else "",
        "best_max_mm": best_max_mm,
        "best_rms_mm": best_max_mm,
        "deep_family": "cone" if cls == "search-miss" else "",
        "ext_bspline_max_mm": 0.0005 if cls == "bspline-control-cap" else None,
        "ext_bspline_controls": 18 if cls == "bspline-control-cap" else "",
        "cls": cls,
        "flag_search_miss": int(cls == "search-miss"),
        "flag_bspline_cap": int(cls == "bspline-control-cap"),
        "flag_disjoint": int(cls == "disjoint-components"),
        "flag_near_miss": int(cls == "near-miss"),
        **{
            f"p_{family}_{suffix}": (
                None if suffix in ("max_mm", "rms_mm") else "refused"
                if suffix == "outcome"
                else 1.0
            )
            for family in (
                "plane",
                "cylinder",
                "cone",
                "sphere",
                "torus",
                "revolution",
                "bspline",
            )
            for suffix in ("max_mm", "rms_mm", "outcome", "gate_mm")
        },
        **{
            f"d_{family}_max_mm": None
            for family in ("cylinder", "cone", "torus")
        },
    }


def _part(part_id: str, band: str, groups: list[dict[str, object]]) -> dict[str, object]:
    return {
        "part_id": part_id,
        "local_path": f"corpus/x/{part_id}.CATPart",
        "census_band": band,
        "analysis": "ok",
        "error": "",
        "groups": groups,
        "n_input_groups": len(groups),
        "n_refined_groups": len(groups),
        "n_solids": 1,
        "face_id_collisions": 0,
        "refine_ms": 12.5,
        "rss_mb": 100.0,
    }


def test_census_builder_round_trip(tmp_path: Path) -> None:
    parts = [
        _part("a" * 64, "unfit_other", [_group("a" * 64, 3, "search-miss")]),
        _part(
            "b" * 64,
            "unfit_with_bspline_bytes",
            [
                _group("b" * 64, 7, "bspline-control-cap", best_max_mm=0.011),
                _group("b" * 64, 9, "far-above-tolerance", in_solid=0),
            ],
        ),
    ]
    jsonl = tmp_path / "census.jsonl"
    jsonl.write_text(
        "\n".join(json.dumps(part, sort_keys=True) for part in parts) + "\n",
        encoding="utf-8",
    )
    group_csv = tmp_path / "groups.csv"
    part_csv = tmp_path / "parts.csv"
    summary_csv = tmp_path / "summary.csv"
    built = _run(
        str(DIAG),
        "--build",
        "--parts-jsonl",
        str(jsonl),
        "--out-group-csv",
        str(group_csv),
        "--out-part-csv",
        str(part_csv),
        "--out-summary-csv",
        str(summary_csv),
    )
    assert built.returncode == 0, built.stderr
    checked = _run(
        str(DIAG),
        "--check",
        "--out-group-csv",
        str(group_csv),
        "--out-part-csv",
        str(part_csv),
        "--out-summary-csv",
        str(summary_csv),
    )
    assert checked.returncode == 0, checked.stderr

    summary = {row["metric"]: row["value"] for row in csv.DictReader(summary_csv.open())}
    assert summary["cohort_parts"] == "2"
    assert summary["unfitted_groups"] == "3"
    assert summary["unfitted_groups_in_solids"] == "2"
    assert summary["class_search_miss"] == "1"
    assert summary["class_bspline_control_cap"] == "1"


def test_census_checker_rejects_a_tampered_summary(tmp_path: Path) -> None:
    parts = [_part("c" * 64, "unfit_other", [_group("c" * 64, 1, "near-miss")])]
    jsonl = tmp_path / "census.jsonl"
    jsonl.write_text(json.dumps(parts[0], sort_keys=True) + "\n", encoding="utf-8")
    group_csv = tmp_path / "groups.csv"
    part_csv = tmp_path / "parts.csv"
    summary_csv = tmp_path / "summary.csv"
    assert (
        _run(
            str(DIAG),
            "--build",
            "--parts-jsonl",
            str(jsonl),
            "--out-group-csv",
            str(group_csv),
            "--out-part-csv",
            str(part_csv),
            "--out-summary-csv",
            str(summary_csv),
        ).returncode
        == 0
    )
    rows = list(csv.DictReader(summary_csv.open()))
    for row in rows:
        if row["metric"] == "class_near_miss":
            row["value"] = "9"
    with summary_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["metric", "value", "note"])
        writer.writeheader()
        writer.writerows(rows)
    tampered = _run(
        str(DIAG),
        "--check",
        "--out-group-csv",
        str(group_csv),
        "--out-part-csv",
        str(part_csv),
        "--out-summary-csv",
        str(summary_csv),
    )
    assert tampered.returncode != 0
    assert "class_near_miss" in tampered.stderr


def test_sample_builder_round_trip(tmp_path: Path) -> None:
    # The real dyn-125 parts CSV supplies the deterministic selection; the
    # synthetic after JSONL only needs the requested part ids.
    selection = _run(
        str(SAMPLE), "--write-manifests", "--run-dir", str(tmp_path)
    )
    assert selection.returncode == 0, selection.stderr
    cohort_ids = [
        row["sha256"]
        for row in csv.DictReader((tmp_path / "cohort-manifest.csv").open())
    ][:3]
    regression_ids = [
        row["sha256"]
        for row in csv.DictReader((tmp_path / "regression-manifest.csv").open())
    ][:4]
    census_csv = tmp_path / "census-parts.csv"
    with census_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "part_id",
                "census_band",
                "local_path",
                "analysis",
                "error",
                "n_input_groups",
                "n_refined_groups",
                "n_unfitted_groups",
                "n_unfitted_in_solids",
                "n_unfitted_outside_solids",
                "n_solids",
                "face_id_collisions",
                "n_class_search_miss",
                "n_class_bspline_control_cap",
                "n_class_disjoint_components",
                "n_class_near_miss",
                "n_class_far_above_tolerance",
                "n_class_probe_gate_exceeded",
                "refine_ms",
                "rss_mb",
            ],
        )
        writer.writeheader()
        for index, part_id in enumerate(cohort_ids):
            writer.writerow(
                {
                    "part_id": part_id,
                    "census_band": "unfit_other",
                    "local_path": "",
                    "analysis": "ok",
                    "error": "",
                    "n_input_groups": "1",
                    "n_refined_groups": "1",
                    "n_unfitted_groups": "1",
                    "n_unfitted_in_solids": "1",
                    "n_unfitted_outside_solids": "0",
                    "n_solids": "1",
                    "face_id_collisions": "0",
                    "n_class_search_miss": "1" if index == 0 else "0",
                    "n_class_bspline_control_cap": "0",
                    "n_class_disjoint_components": "0",
                    "n_class_near_miss": "0",
                    "n_class_far_above_tolerance": "0",
                    "n_class_probe_gate_exceeded": "0",
                    "refine_ms": "1.0",
                    "rss_mb": "10.0",
                }
            )
    cohort_jsonl = tmp_path / "cohort-after.jsonl"
    cohort_jsonl.write_text(
        "\n".join(
            json.dumps(
                {
                    "part_id": part_id,
                    "status": "exact_ok" if index == 0 else "emitter_refused",
                    "primary_cause": "exact_ok" if index == 0 else "unfitted-faces",
                    "refusal": "" if index == 0 else "unfitted-faces",
                    "n_faces": 10,
                    "by_surface": {"PLANE": 10},
                    "by_provenance": {"fitted": 10},
                    "emit_ms": 5.0,
                    "validate_ms": 1.0,
                },
                sort_keys=True,
            )
            for index, part_id in enumerate(cohort_ids)
        )
        + "\n",
        encoding="utf-8",
    )
    regression_jsonl = tmp_path / "regression-after.jsonl"
    regression_jsonl.write_text(
        "\n".join(
            json.dumps(
                {
                    "part_id": part_id,
                    "status": "exact_ok",
                    "primary_cause": "exact_ok",
                    "refusal": "",
                    "n_faces": 4,
                    "by_surface": {"PLANE": 4},
                    "by_provenance": {"fitted": 4},
                    "emit_ms": 2.0,
                    "validate_ms": 1.0,
                },
                sort_keys=True,
            )
            for part_id in regression_ids
        )
        + "\n",
        encoding="utf-8",
    )
    out_cohort = tmp_path / "cohort-results.csv"
    out_regression = tmp_path / "regression-results.csv"
    out_summary = tmp_path / "run-summary.csv"
    built = _run(
        str(SAMPLE),
        "--build-csvs",
        "--run-dir",
        str(tmp_path),
        "--census-parts-csv",
        str(census_csv),
        "--out-cohort-csv",
        str(out_cohort),
        "--out-regression-csv",
        str(out_regression),
        "--out-summary-csv",
        str(out_summary),
    )
    assert built.returncode == 0, built.stderr
    checked = _run(
        str(SAMPLE),
        "--check",
        "--out-cohort-csv",
        str(out_cohort),
        "--out-regression-csv",
        str(out_regression),
        "--out-summary-csv",
        str(out_summary),
    )
    assert checked.returncode == 0, checked.stderr
    summary = {row["metric"]: row["value"] for row in csv.DictReader(out_summary.open())}
    assert summary["cohort_sample_parts"] == "99"
    assert summary["cohort_gained_exact"] == "1"
    assert summary["cohort_missing"] == "96"
    assert summary["regression_sample_parts"] == "160"
    assert summary["regression_retained"] == "4"


def test_committed_census_csvs_recompute() -> None:
    checked = _run(
        str(DIAG),
        "--check",
        "--out-group-csv",
        str(CENSUS_GROUP_CSV),
        "--out-part-csv",
        str(CENSUS_PART_CSV),
        "--out-summary-csv",
        str(CENSUS_SUMMARY_CSV),
    )
    assert checked.returncode == 0, checked.stderr


def test_committed_sample_csvs_recompute() -> None:
    checked = _run(
        str(SAMPLE),
        "--check",
        "--out-cohort-csv",
        str(SAMPLE_COHORT_CSV),
        "--out-regression-csv",
        str(SAMPLE_REGRESSION_CSV),
        "--out-summary-csv",
        str(SAMPLE_SUMMARY_CSV),
    )
    assert checked.returncode == 0, checked.stderr


def test_committed_lm_budget_csv_recomputes() -> None:
    checked = _run(str(LM_PROBE), "--check", "--out-csv", str(LM_BUDGET_CSV))
    assert checked.returncode == 0, checked.stderr
