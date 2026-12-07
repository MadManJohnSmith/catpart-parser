"""cp-07c: wave-3 pilot CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_exact_step_wave3_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "exact-step-wave3-pilot-parts.csv"
TAXONOMY = DATA / "exact-step-wave3-pilot-taxonomy.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_exact_step_wave3_csvs_under_test", CHECKER
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _CHECKER_MODULE = module
    return _CHECKER_MODULE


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


def _has(failures: list[str], needle: str) -> bool:
    return any(needle in failure for failure in failures)


def test_checker_selftest():
    proc = _run("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker():
    assert PARTS.exists() and TAXONOMY.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_parts_cover_the_pre_registered_ceiling_population():
    checker = _load_checker()
    parts = _rows(PARTS)
    expected = checker.ceiling_counts()
    counts = {}
    for row in parts:
        counts[row["ceiling_class"]] = counts.get(row["ceiling_class"], 0) + 1
    assert counts == expected == {"planar_only": 92, "planar_cyl": 385}
    assert len({row["sha256"] for row in parts}) == len(parts) == 477
    assert checker.check_parts(parts, expected) == []


def test_taxonomy_is_the_exact_recomputation_over_parts():
    checker = _load_checker()
    parts = _rows(PARTS)
    taxonomy = _rows(TAXONOMY)
    assert taxonomy == checker.taxonomy_from_parts(parts)
    assert sum(int(row["count"]) for row in taxonomy) == len(parts) == 477
    for row in taxonomy:
        count = int(row["count"])
        assert row["pct"] == f"{count / len(parts) * 100.0:.4f}"


def test_summary_reports_the_pilot_figures():
    checker = _load_checker()
    summary = checker.summarize(_rows(PARTS), _rows(TAXONOMY))
    assert summary["attempted"] == 477
    assert summary["exact_ok"] == 266
    assert summary["exact_ok_pct"] == 266 / 477 * 100.0
    assert summary["per_class"]["planar_only"] == {
        "attempted": 92, "exact_ok": 87, "pct": 87 / 92 * 100.0,
    }
    assert summary["per_class"]["planar_cyl"] == {
        "attempted": 385, "exact_ok": 179, "pct": 179 / 385 * 100.0,
    }
    assert summary["by_status"] == {
        "exact_ok": 266,
        "emitter_refused": 204,
        "validation_failed": 7,
        "error": 0,
    }


def test_checker_rejects_duplicate_id_and_cause_drift():
    checker = _load_checker()
    parts = checker._fixture_parts()
    expected = {"planar_only": 2, "planar_cyl": 1}

    duplicate = [dict(row) for row in parts]
    duplicate[1]["sha256"] = duplicate[0]["sha256"]
    assert _has(checker.check_parts(duplicate, expected), "duplicate sha256")

    cause = [dict(row) for row in parts]
    cause[2]["primary_cause"] = "bogus"
    assert _has(checker.check_parts(cause, expected), "runner priority")

    coverage = checker.check_parts(parts, {"planar_only": 1, "planar_cyl": 2})
    assert _has(coverage, "coverage: planar_only rows 2 != cp-03 ceiling 1")


def test_checker_rejects_taxonomy_count_pct_and_sample_drift():
    checker = _load_checker()
    parts = checker._fixture_parts()
    taxonomy = checker.taxonomy_from_parts(parts)

    bad_count = [dict(row) for row in taxonomy]
    bad_count[0]["count"] = "99"
    assert _has(checker.check_taxonomy(bad_count, parts), "count=")

    bad_pct = [dict(row) for row in taxonomy]
    bad_pct[0]["pct"] = "0.0000"
    assert _has(checker.check_taxonomy(bad_pct, parts), "pct=")

    bad_sample = [dict(row) for row in taxonomy]
    bad_sample[0]["sample_part_ids"] = "deadbeef"
    assert _has(checker.check_taxonomy(bad_sample, parts), "sample_part_ids=")

    bad_surfaces = [dict(row) for row in parts]
    bad_surfaces[0]["n_other_surfaces"] = "1"
    assert _has(checker.check_parts(bad_surfaces), "!= n_faces")
