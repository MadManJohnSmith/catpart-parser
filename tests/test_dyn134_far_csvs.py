"""CI-safe checks for the dyn-134 far-group evidence CSV family.

The family is built by
:mod:`scripts.triage.dyn134_far_group_classifier` from a corpus run and
committed as:

* ``dyn-134-far-groups.csv`` -- one probe row per dyn-127
  ``far-above-tolerance`` group of the deterministic 82-part sample;
* ``dyn-134-far-parts.csv`` -- per-part analysis and sub-family counts;
* ``dyn-134-far-summary.csv`` -- every headline cell recomputed from the
  per-row files and the committed dyn-127 census;
* ``dyn-134-far-ladder.csv`` -- the bounded 4..20-control graph-net
  ladder for a deterministic subset.

No corpus, OCCT or network is needed: the committed summary is checked
against the committed rows and the dyn-127 census, the synthetic
round-trip exercises the builder/checker contract, and the local-support
evaluator is compared to the shipped one.  The measured corpus numbers
are never re-derived here.
"""

from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIFIER = ROOT / "scripts/triage/dyn134_far_group_classifier.py"
CHECKER = ROOT / "scripts/triage/check_dyn134_csvs.py"
DATA = ROOT / "docs/evidence/data"
GROUP_CSV = DATA / "dyn-134-far-groups.csv"
PART_CSV = DATA / "dyn-134-far-parts.csv"
SUMMARY_CSV = DATA / "dyn-134-far-summary.csv"
LADDER_CSV = DATA / "dyn-134-far-ladder.csv"


def _run(*arguments: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *map(str, arguments)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _summary() -> dict[str, str]:
    with SUMMARY_CSV.open(newline="", encoding="utf-8") as handle:
        return {row["metric"]: row["value"] for row in csv.DictReader(handle)}


def test_classifier_selftest() -> None:
    result = _run(CLASSIFIER, "--selftest")
    assert result.returncode == 0, result.stderr


def test_family_checker_accepts_committed_csvs() -> None:
    result = _run(CHECKER)
    assert result.returncode == 0, result.stderr
    assert "check: OK" in result.stderr


def test_committed_family_shapes_and_headline() -> None:
    with GROUP_CSV.open(newline="", encoding="utf-8") as handle:
        groups = list(csv.DictReader(handle))
    with PART_CSV.open(newline="", encoding="utf-8") as handle:
        parts = list(csv.DictReader(handle))
    with LADDER_CSV.open(newline="", encoding="utf-8") as handle:
        ladder = list(csv.DictReader(handle))
    summary = _summary()

    assert len(parts) == 82
    assert len(groups) == 1882
    assert summary["population_far_groups"] == "1882"
    assert summary["far_groups"] == "1882"
    assert summary["far_groups_in_solids"] == "1099"
    assert summary["groups_missing"] == "0"
    assert summary["groups_production_fitted"] == "0"
    assert summary["subfamily_h1_decoded_confirmed"] == "137"
    assert summary["subfamily_h1_decoded_dense_confirmed"] == "8"
    assert summary["subfamily_h2_mixed_decoded"] == "0"
    assert summary["subfamily_h4_underdetermined"] == "796"
    assert summary["h4_underdetermined_groups"] == "820"
    assert summary["h4_underdetermined_groups_in_solid"] == "598"
    assert summary["h1_scope_bbox_hit_unrelated"] == "833"
    assert summary["h3_estimate_beyond_admissible"] == "469"
    assert summary["parts_analysis_timeout"] == "0"
    assert summary["parts_analysis_error"] == "0"
    assert summary["ladder_groups"] == str(len(ladder))
    assert all(row["analysis"] == "ok" for row in parts)
    assert {row["part_id"] for row in parts} == {
        row["part_id"] for row in groups
    }
    assert {row["subfamily"] for row in groups} <= {
        "h1-decoded-confirmed",
        "h1-decoded-dense-confirmed",
        "h2-mixed-decoded",
        "h4-underdetermined",
        "h3-freeform-net-close",
        "h3-freeform-net-far",
        "h3-freeform-net-unavailable",
        "h3-freeform-below-net",
        "unknown-stale",
    }
    # The per-family cells must sum to the row count; the exact split is
    # the measured deliverable and is pinned in the note.
    assert sum(
        int(summary[f"subfamily_{name}"]) for name in (
            "h1_decoded_confirmed",
            "h1_decoded_dense_confirmed",
            "h2_mixed_decoded",
            "h4_underdetermined",
            "h3_freeform_net_close",
            "h3_freeform_net_far",
            "h3_freeform_net_unavailable",
            "h3_freeform_below_net",
            "unknown_stale",
        )
    ) == len(groups)


def test_fast_local_basis_matches_shipped_evaluator() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT / "scripts/triage"))
    import dyn134_far_group_classifier as classifier
    from catpart.geometry import surface as geometry_surface

    poles = [
        [(float(i), float(j), 0.25 * i * j) for j in range(5)]
        for i in range(5)
    ]
    knots_u = [0.0, 0.0, 0.0, 1.0, 2.0, 3.0, 3.0, 3.0]
    knots_v = [0.0, 0.0, 0.0, 0.0, 0.5, 1.0, 1.0, 1.0, 1.0]
    weights = [
        [1.0 + 0.1 * i + 0.2 * j for j in range(5)] for i in range(5)
    ]
    for u, v in ((0.0, 0.0), (3.0, 1.0), (0.7, 0.4), (2.2, 0.9), (1.5, 0.5)):
        for matrix in (None, weights):
            expected = geometry_surface.evaluate(
                poles, knots_u, knots_v, u, v, 2, 3, matrix
            )
            got = classifier._fast_evaluate(
                poles, knots_u, knots_v, u, v, 2, 3, matrix
            )
            assert max(abs(a - b) for a, b in zip(got, expected)) <= 1e-12


def _write_synthetic_census(tmp_path: Path) -> tuple[Path, Path]:
    group_header = (
        "part_id,census_band,local_path,face_id,component_id,provenance,"
        "in_solid,n_triangles,n_points,bbox_diag_mm,n_components,"
        "n_split_components_15deg,best_family,best_max_mm,"
        "ext_bspline_max_mm,ext_bspline_controls,cls"
    )
    rows = [
        {
            "part_id": "a" * 64,
            "census_band": "unfit_other",
            "local_path": "corpus/a.CATPart",
            "face_id": "3",
            "component_id": "0",
            "provenance": "record",
            "in_solid": "1",
            "n_triangles": "4",
            "n_points": "6",
            "bbox_diag_mm": "1.5",
            "n_components": "1",
            "n_split_components_15deg": "1",
            "best_family": "cylinder",
            "best_max_mm": "0.00646585662",
            "ext_bspline_max_mm": "",
            "ext_bspline_controls": "",
            "cls": "far-above-tolerance",
        },
        {
            "part_id": "b" * 64,
            "census_band": "unfit_with_bspline_bytes",
            "local_path": "corpus/b.CATPart",
            "face_id": "7",
            "component_id": "0",
            "provenance": "record-subsplit",
            "in_solid": "1",
            "n_triangles": "40",
            "n_points": "30",
            "bbox_diag_mm": "12.0",
            "n_components": "1",
            "n_split_components_15deg": "1",
            "best_family": "cylinder",
            "best_max_mm": "0.05",
            "ext_bspline_max_mm": "0.05",
            "ext_bspline_controls": "20",
            "cls": "far-above-tolerance",
        },
        {
            "part_id": "b" * 64,
            "census_band": "unfit_with_bspline_bytes",
            "local_path": "corpus/b.CATPart",
            "face_id": "9",
            "component_id": "0",
            "provenance": "record",
            "in_solid": "0",
            "n_triangles": "4",
            "n_points": "8",
            "bbox_diag_mm": "2.0",
            "n_components": "1",
            "n_split_components_15deg": "1",
            "best_family": "cylinder",
            "best_max_mm": "0.002",
            "ext_bspline_max_mm": "",
            "ext_bspline_controls": "",
            "cls": "near-miss",
        },
    ]
    group_csv = tmp_path / "census-groups.csv"
    with group_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=group_header.split(","))
        writer.writeheader()
        writer.writerows(rows)
    part_csv = tmp_path / "census-parts.csv"
    with part_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["part_id", "census_band", "local_path"]
        )
        writer.writeheader()
        writer.writerow(
            {
                "part_id": "a" * 64,
                "census_band": "unfit_other",
                "local_path": "corpus/a.CATPart",
            }
        )
        writer.writerow(
            {
                "part_id": "b" * 64,
                "census_band": "unfit_with_bspline_bytes",
                "local_path": "corpus/b.CATPart",
            }
        )
    return group_csv, part_csv


def _write_synthetic_jsonl(tmp_path: Path) -> Path:
    exponent = f"{math.log(0.1 / 0.05) / math.log(6 / 4):.9g}"
    parts = [
        {
            "part_id": "a" * 64,
            "census_band": "unfit_other",
            "local_path": "corpus/a.CATPart",
            "analysis": "ok",
            "error": "",
            "n_far_groups": 1,
            "n_far_in_solids": 1,
            "groups": [
                {
                    "face_id": 3,
                    "component_id": 0,
                    "found": 1,
                    "provenance": "record",
                    "in_solid": 1,
                    "n_triangles": 4,
                    "n_points": 6,
                    "bbox_diag_mm": 1.5,
                    "n_components": 1,
                    "n_split_components_15deg": 1,
                    "best_family": "cylinder",
                    "best_max_mm": 0.00646585662,
                    "ext_bspline_max_mm": None,
                    "ext_bspline_controls": None,
                    "production_fitted": 0,
                    "production_entity": "",
                    "n_decoded_surfaces": 0,
                    "decoded_families": "",
                    "h1_scope": "no-bytes",
                    "h1_bbox_hits": 0,
                    "h1_shipped_confirm": 0,
                    "h1_dense_confirm": 0,
                    "h1_neighbor_claimed": 0,
                    "h2_union_surfaces": 0,
                    "h2_union_min_cover": 0.0,
                    "h4_underdetermined": 1,
                    "subfamily": "h4-underdetermined",
                    "evidence": "probed",
                    "mechanism": "n_points-6<=11;no-decoded-bytes",
                }
            ],
            "ladder": [],
        },
        {
            "part_id": "b" * 64,
            "census_band": "unfit_with_bspline_bytes",
            "local_path": "corpus/b.CATPart",
            "analysis": "ok",
            "error": "",
            "n_far_groups": 1,
            "n_far_in_solids": 1,
            "groups": [
                {
                    "face_id": 7,
                    "component_id": 0,
                    "found": 1,
                    "provenance": "record-subsplit",
                    "in_solid": 1,
                    "n_triangles": 40,
                    "n_points": 30,
                    "bbox_diag_mm": 12.0,
                    "n_components": 1,
                    "n_split_components_15deg": 1,
                    "best_family": "cylinder",
                    "best_max_mm": 0.05,
                    "ext_bspline_max_mm": 0.05,
                    "ext_bspline_controls": 20,
                    "production_fitted": 0,
                    "production_entity": "",
                    "n_decoded_surfaces": 2,
                    "decoded_families": "e5-0xe7:2",
                    "h1_scope": "no-bbox-hit",
                    "h1_bbox_hits": 0,
                    "h1_shipped_confirm": 0,
                    "h1_dense_confirm": 0,
                    "h1_neighbor_claimed": 0,
                    "h2_union_surfaces": 0,
                    "h2_union_min_cover": 0.0,
                    "h3_net_admissible": 1,
                    "h3_ext_ratio": 50.0,
                    "h3_poles_needed_estimate": 141.421356,
                    "h3_estimate_kind": "beyond-admissible",
                    "h4_underdetermined": 0,
                    "subfamily": "h3-freeform-net-far",
                    "evidence": "census",
                    "mechanism": "no-decoded-confirm;net-50x-tol",
                }
            ],
            "ladder": [
                {
                    "part_id": "b" * 64,
                    "face_id": "7",
                    "component_id": "0",
                    "n_points": "30",
                    "controls": "4;6",
                    "residuals_mm": "0.1;0.05",
                    "observed_exponent": exponent,
                    "poles_needed_observed": "141.421356",
                }
            ],
        },
    ]
    jsonl = tmp_path / "far-groups.jsonl"
    jsonl.write_text(
        "\n".join(json.dumps(part, sort_keys=True) for part in parts) + "\n",
        encoding="utf-8",
    )
    return jsonl


def test_builder_round_trip_and_tamper(tmp_path: Path) -> None:
    group_csv, part_csv = _write_synthetic_census(tmp_path)
    jsonl = _write_synthetic_jsonl(tmp_path)
    out_group = tmp_path / "groups.csv"
    out_part = tmp_path / "parts.csv"
    out_summary = tmp_path / "summary.csv"
    out_ladder = tmp_path / "ladder.csv"
    built = _run(
        CLASSIFIER,
        "--build",
        "--census-group-csv",
        group_csv,
        "--census-part-csv",
        part_csv,
        "--parts-jsonl",
        jsonl,
        "--sample",
        "2",
        "--out-group-csv",
        out_group,
        "--out-part-csv",
        out_part,
        "--out-summary-csv",
        out_summary,
        "--out-ladder-csv",
        out_ladder,
    )
    assert built.returncode == 0, built.stderr
    checked = _run(
        CLASSIFIER,
        "--check",
        "--census-group-csv",
        group_csv,
        "--census-part-csv",
        part_csv,
        "--sample",
        "2",
        "--out-group-csv",
        out_group,
        "--out-part-csv",
        out_part,
        "--out-summary-csv",
        out_summary,
        "--out-ladder-csv",
        out_ladder,
    )
    assert checked.returncode == 0, checked.stderr

    with out_summary.open(newline="", encoding="utf-8") as handle:
        summary = {row["metric"]: row["value"] for row in csv.DictReader(handle)}
    assert summary["population_far_groups"] == "2"
    assert summary["sampled_parts"] == "2"
    assert summary["far_groups"] == "2"
    assert summary["subfamily_h4_underdetermined"] == "1"
    assert summary["subfamily_h3_freeform_net_far"] == "1"
    assert summary["h1_scope_no_bytes"] == "1"
    assert summary["h1_scope_no_bbox_hit"] == "1"
    assert summary["ladder_groups"] == "1"

    rows = list(csv.DictReader(out_summary.open(newline="", encoding="utf-8")))
    for row in rows:
        if row["metric"] == "subfamily_h4_underdetermined":
            row["value"] = "9"
    with out_summary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["metric", "value", "note"], lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
    tampered = _run(
        CLASSIFIER,
        "--check",
        "--census-group-csv",
        group_csv,
        "--census-part-csv",
        part_csv,
        "--sample",
        "2",
        "--out-group-csv",
        out_group,
        "--out-part-csv",
        out_part,
        "--out-summary-csv",
        out_summary,
        "--out-ladder-csv",
        out_ladder,
    )
    assert tampered.returncode != 0
    assert "subfamily_h4_underdetermined" in tampered.stderr
