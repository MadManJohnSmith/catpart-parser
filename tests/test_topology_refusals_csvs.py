"""dyn-52: topology-refusal forensics CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_topology_refusals_csvs.py"
DIAG = ROOT / "scripts" / "triage" / "diag_topology_refusals.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "topology-refusals-parts.csv"
SUMMARY = DATA / "topology-refusals-summary.csv"

POST_SURFACE_PREFIXES = (
    "edge-spline-exceeded",
    "corner-refit-",
    "shell-non-manifold",
    "cone-apex-degenerate",
    "sphere-pole-degenerate",
    "face-degenerate-triangle",
    "rule2",
    "rule3",
    "worker",
    "BRepCheck_",
)

_CHECKER_MODULE = None
_DIAG_MODULE = None


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        _CHECKER_MODULE = _load("check_topology_refusals_csvs_under_test", CHECKER)
    return _CHECKER_MODULE


def _diag():
    global _DIAG_MODULE
    if _DIAG_MODULE is None:
        sys.path.insert(0, str(DIAG.parent))
        _DIAG_MODULE = _load("diag_topology_refusals_under_test", DIAG)
    return _DIAG_MODULE


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _is_post_surface(cause: str) -> bool:
    return any(cause.startswith(prefix) for prefix in POST_SURFACE_PREFIXES)


def test_checker_selftest() -> None:
    proc = _run("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_diag_selftest() -> None:
    proc = subprocess.run(
        [sys.executable, str(DIAG), "--selftest"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker() -> None:
    assert PARTS.exists() and SUMMARY.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_parts_match_the_reproducible_selection() -> None:
    selected = _diag().select_parts()
    rows = _rows(PARTS)
    assert {item["sha256"] for item in selected} == {
        row["sha256"] for row in rows
    }
    assert len(rows) == len(selected) == len({row["sha256"] for row in rows})


def test_parts_are_dev_and_post_surface_only() -> None:
    for row in _rows(PARTS):
        assert "heldout" not in row["local_path"].lower()
        assert _is_post_surface(row["wave5_cause"]), row["wave5_cause"]
        assert row["status"] in {
            "exact_ok",
            "emitter_refused",
            "validation_failed",
            "error",
        }


def test_recovery_cells_are_backed_by_exact_experiments() -> None:
    experiment_columns = [
        "experiment_spline_points",
        "experiment_spline_tolerance",
        "experiment_corner_rank",
        "experiment_corner_shift",
        "experiment_corner_generic",
        "experiment_analytic_edge",
    ]
    for row in _rows(PARTS):
        exact = [
            column
            for column in experiment_columns
            if row[column] == "exact"
        ]
        assert (row["recovery_upper_bound"] == "exact") == bool(exact), row[
            "sha256"
        ]
        assert bool(row["recovered_by"]) == bool(exact), row["sha256"]


def test_summary_is_ranked_by_measured_recovery() -> None:
    rows = _rows(SUMMARY)
    assert rows, "summary is empty"
    assert [int(row["rank"]) for row in rows] == list(
        range(1, len(rows) + 1)
    )
    keys = [
        (-int(row["exact_recoveries"]), -int(row["parts"]), row["fix_class"])
        for row in rows
    ]
    assert keys == sorted(keys)
    assert sum(int(row["parts"]) for row in rows) == len(_rows(PARTS))
    assert int(rows[0]["exact_recoveries"]) == max(
        int(row["exact_recoveries"]) for row in rows
    )
