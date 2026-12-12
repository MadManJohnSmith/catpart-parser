"""dyn-128 edge-spline census CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "dyn128_edge_spline_census.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-128-edge-spline-parts.csv"
EDGES = DATA / "dyn-128-edge-spline-edges.csv"
TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"

_MODULE = None


def _load_module():
    global _MODULE
    if _MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "dyn128_edge_spline_census_under_test", SCRIPT
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _MODULE = module
    return _MODULE


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_selftest():
    proc = _run("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_family_is_mechanically_consistent():
    proc = _run("--check", "--out", str(DATA))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "check ok" in proc.stdout


def test_committed_family_covers_the_taxonomy_cohort():
    module = _load_module()
    expected = module._taxonomy_cohort_count(TAXONOMY)
    parts = _rows(PARTS)
    edges = _rows(EDGES)
    assert len(parts) == expected
    assert len(parts) >= 60
    assert parts == sorted(parts, key=lambda row: row["sha256"])
    assert {row["refusal"] for row in edges} == {"edge-spline-exceeded"}
    assert {row["sha256"] for row in edges} <= {row["sha256"] for row in parts}
    assert all(row["raise_function"] and row["raise_line"] for row in edges)


def test_checker_rejects_a_corrupted_family():
    module = _load_module()
    parts = _rows(PARTS)
    edges = _rows(EDGES)
    assert module.check_family(parts, edges, len(parts)) == []

    broken = [dict(row) for row in edges]
    broken[0]["refusal"] = "other"
    assert module.check_family(parts, broken, len(parts))

    broken = [dict(row) for row in edges]
    broken[0]["raise_line"] = ""
    assert module.check_family(parts, broken, len(parts))

    assert module.check_family(parts, edges, len(parts) + 1)


def test_detail_classes_and_parsing():
    module = _load_module()
    assert (
        module._classify_detail(
            "projected B-spline cannot reach 0.001 mm (worst 0.002 mm)"
        )
        == "spline-not-reached"
    )
    assert (
        module._classify_detail(
            "Newton projection to the surface intersection stalled at "
            "(0.1, -0.2) mm"
        )
        == "newton-stalled"
    )
    worst, tolerance = module._parse_detail(
        "projected B-spline cannot reach 0.001 mm (worst 0.002 mm)"
    )
    assert (worst, tolerance) == (0.002, 0.001)
