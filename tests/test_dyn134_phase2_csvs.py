"""CI-safe checks for the dyn-134 phase-2 evidence CSV family.

The committed family is ``dyn-134-phase2-{cohort,regression,summary}.csv``,
built by :mod:`scripts.triage.build_dyn134_phase2` from the two
deterministic samples and the runtime before/after JSONL of the real
emitter plus the OCCT validator.  The corpus-dependent numbers are never
re-derived here; the corpus-free assertions are:

* the two manifests are the documented sha256 even samples (99 cohort
  parts, 160 regression parts) and are byte-identical across runs;
* the builder round-trips synthetic JSONL into a checked family, and the
  checker refuses a tampered summary cell;
* the committed family recomputes from its own per-row CSVs and anchors
  every row to the committed dyn-125 baseline and dyn-134 phase-1 census.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts/triage/build_dyn134_phase2.py"
DATA = ROOT / "docs/evidence/data"
COHORT_CSV = DATA / "dyn-134-phase2-cohort.csv"
REGRESSION_CSV = DATA / "dyn-134-phase2-regression.csv"
SUMMARY_CSV = DATA / "dyn-134-phase2-summary.csv"


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(BUILDER), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )


def _cohort_record(
    part_id: str,
    *,
    status: str = "emitter_refused",
    refusal: str | None = "unfitted-faces",
    emit_ms: float = 100.0,
) -> dict[str, object]:
    return {
        "part_id": part_id,
        "status": status,
        "refusal": refusal,
        "n_faces": 0,
        "by_surface": {},
        "by_provenance": {},
        "occt_statuses": [],
        "rule1_ok": None,
        "rule2_ok": None,
        "rule3_ok": None,
        "rel_volume_err": None,
        "max_vertex_dist_mm": None,
        "volume_tol_rel": None,
        "emit_ms": emit_ms,
        "validate_ms": None,
    }


def _exact_record(part_id: str, emit_ms: float = 100.0) -> dict[str, object]:
    return {
        "part_id": part_id,
        "status": "exact_ok",
        "refusal": None,
        "n_faces": 60,
        "by_surface": {"PLANE": 40, "CYLINDRICAL_SURFACE": 20},
        "by_provenance": {"fitted": 60},
        "occt_statuses": [],
        "rule1_ok": True,
        "rule2_ok": True,
        "rule3_ok": True,
        "rel_volume_err": 0.001,
        "max_vertex_dist_mm": 0.0002,
        "volume_tol_rel": 0.01,
        "emit_ms": emit_ms,
        "validate_ms": 50.0,
    }


def _write_manifests(tmp_path: Path) -> Path:
    run = tmp_path / "run"
    result = _run("--write-manifests", "--out-dir", str(run))
    assert result.returncode == 0, result.stderr
    return run


def test_manifests_are_the_documented_deterministic_samples(tmp_path: Path) -> None:
    first = _write_manifests(tmp_path / "a")
    second = _write_manifests(tmp_path / "b")
    for name in ("cohort-manifest.csv", "regression-manifest.csv"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    cohort = _rows(first / "cohort-manifest.csv")
    regression = _rows(first / "regression-manifest.csv")
    assert len(cohort) == 99
    assert len(regression) == 160
    assert len({row["sha256"] for row in cohort}) == 99
    assert len({row["sha256"] for row in regression}) == 160
    baseline = {row["sha256"]: row for row in _rows(DATA / "dyn-125-dev-parts.csv")}
    for row in cohort:
        assert baseline[row["sha256"]]["status"] == "emitter_refused"
        assert baseline[row["sha256"]]["primary_cause"] == "unfitted-faces"
        assert row["split"] == "dev" and row["kind"] == "part"
    for row in regression:
        assert baseline[row["sha256"]]["status"] == "exact_ok"
        assert row["split"] == "dev" and row["kind"] == "part"
    cohort_ids = [row["sha256"] for row in cohort]
    assert cohort_ids == sorted(cohort_ids)
    regression_ids = [row["sha256"] for row in regression]
    assert regression_ids == sorted(regression_ids)


def test_builder_round_trip_and_checker(tmp_path: Path) -> None:
    run = _write_manifests(tmp_path)
    cohort = _rows(run / "cohort-manifest.csv")
    regression = _rows(run / "regression-manifest.csv")
    cohort_ids = [row["sha256"] for row in cohort]
    regression_ids = [row["sha256"] for row in regression]

    before = [
        _cohort_record(part_id, emit_ms=10.0 + index)
        for index, part_id in enumerate(cohort_ids)
    ]
    after: list[dict[str, object]] = [
        _exact_record(cohort_ids[0], emit_ms=20.0),
        _cohort_record(
            cohort_ids[1],
            refusal="edge-spline-exceeded",
            emit_ms=30.0,
        ),
        _cohort_record(
            cohort_ids[2],
            refusal="unsupported-surface",
            emit_ms=40.0,
        ),
    ]
    after.extend(
        _cohort_record(part_id, emit_ms=50.0)
        for part_id in cohort_ids[3:]
    )
    reg_before = [
        _exact_record(part_id, emit_ms=5.0) for part_id in regression_ids
    ]
    reg_after = [
        _exact_record(part_id, emit_ms=6.0) for part_id in regression_ids
    ]
    _write_jsonl(run / "cohort-before.jsonl", before)
    _write_jsonl(run / "cohort-after.jsonl", after)
    _write_jsonl(run / "regression-before.jsonl", reg_before)
    _write_jsonl(run / "regression-after.jsonl", reg_after)

    data = tmp_path / "data"
    built = _run(
        "--build-csvs", "--out-dir", str(run), "--data-dir", str(data)
    )
    assert built.returncode == 0, built.stderr
    checked = _run("--check", "--data-dir", str(data))
    assert checked.returncode == 0, checked.stderr

    cohort_csv = _rows(data / "dyn-134-phase2-cohort.csv")
    assert len(cohort_csv) == 99
    assert cohort_csv[0]["movement"] == "gained"
    assert cohort_csv[1]["fit_complete"] == "1"
    assert cohort_csv[2]["fit_complete"] == "1"
    assert cohort_csv[3]["after_cause"] == "unfitted-faces"
    summary = {
        row["metric"]: row["value"]
        for row in _rows(data / "dyn-134-phase2-summary.csv")
    }
    assert summary["cohort_gained_exact"] == "1"
    assert summary["cohort_fit_complete"] == "3"
    assert summary["cohort_after_unfitted_faces"] == "96"
    assert summary["regression_retained"] == "160"
    assert summary["regression_lost"] == "0"
    assert summary["dense_retry_grid"] == "24x24"

    summary_path = data / "dyn-134-phase2-summary.csv"
    text = summary_path.read_text(encoding="utf-8")
    summary_path.write_text(
        text.replace("cohort_gained_exact,1,", "cohort_gained_exact,2,"),
        encoding="utf-8",
    )
    tampered = _run("--check", "--data-dir", str(data))
    assert tampered.returncode != 0
    assert "cohort_gained_exact" in tampered.stderr


def test_committed_phase2_family_checks() -> None:
    result = _run("--check")
    assert result.returncode == 0, result.stderr
    cohort = _rows(COHORT_CSV)
    regression = _rows(REGRESSION_CSV)
    summary = {
        row["metric"]: row["value"] for row in _rows(SUMMARY_CSV)
    }
    assert len(cohort) == 99 and len(regression) == 160
    assert summary["cohort_missing_before"] == "0"
    assert summary["cohort_missing_after"] == "0"
    assert summary["regression_missing_before"] == "0"
    assert summary["regression_missing_after"] == "0"
    assert summary["regression_lost"] == "0"
    assert int(summary["regression_retained"]) >= 150
