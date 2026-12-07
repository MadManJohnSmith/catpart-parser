"""cp-07e: wave-4 full-dev CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_exact_step_wave4_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "exact-step-wave4-dev-parts.csv"
TAXONOMY = DATA / "exact-step-wave4-dev-taxonomy.csv"
SUMMARY = DATA / "exact-step-wave4-dev-summary.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_exact_step_wave4_csvs_under_test", CHECKER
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
    assert PARTS.exists() and TAXONOMY.exists() and SUMMARY.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_parts_cover_the_pre_registered_dev_populations():
    checker = _load_checker()
    parts = _rows(PARTS)
    expected = checker.h1_populations()
    assert len(parts) == expected["all_dev"] == 1381
    assert len({row["sha256"] for row in parts}) == len(parts)
    assert checker.check_parts(parts, expected) == []
    closed = [row for row in parts if row["ceiling_class"] != "no_closed_shell"]
    pilot = [row for row in parts if row["pilot_slice"] == "1"]
    rescue = [row for row in parts if row["open_shell_rescue"] == "1"]
    assert len(closed) == expected["closed_shell"] == 992
    assert len(pilot) == expected["pilot_slice"] == 477
    assert len(rescue) == expected["open_shell_rescue"] == 68
    bands = {}
    for row in parts:
        bands[row["ceiling_class"]] = bands.get(row["ceiling_class"], 0) + 1
    assert bands == expected["bands"] == {
        "planar_only": 92,
        "planar_cyl": 385,
        "unfit_with_bspline_bytes": 206,
        "unfit_other": 309,
        "no_closed_shell": 389,
    }


def test_taxonomy_is_the_exact_recomputation_over_parts():
    checker = _load_checker()
    parts = _rows(PARTS)
    taxonomy = _rows(TAXONOMY)
    assert taxonomy == checker.taxonomy_from_parts(parts)
    assert sum(int(row["count"]) for row in taxonomy) == len(parts) == 1381
    for row in taxonomy:
        count = int(row["count"])
        assert row["pct"] == f"{count / len(parts) * 100.0:.4f}"


def test_summary_is_the_exact_denominator_table():
    checker = _load_checker()
    parts = _rows(PARTS)
    summary = _rows(SUMMARY)
    assert summary == checker.summary_from_parts(parts)
    by_name = {row["row"]: row for row in summary}
    assert by_name["all_dev_parts"]["attempted"] == "1381"
    assert by_name["h1_closed_shell_population"]["attempted"] == "992"
    assert by_name["pilot_planar_ceiling_slice"]["attempted"] == "477"
    for band in ("planar_only", "planar_cyl", "unfit_with_bspline_bytes", "unfit_other"):
        assert by_name[f"band_{band}"]["attempted"] == str(
            checker.h1_populations()["bands"][band]
        )
    assert by_name["open_shell_rescue_candidates"]["attempted"] == "68"
    exact = sum(1 for row in parts if row["status"] == "exact_ok")
    assert int(by_name["all_dev_parts"]["exact_ok"]) == exact


def test_pilot_movement_columns_match_committed_pilot_and_dyn18():
    checker = _load_checker()
    parts = _rows(PARTS)
    _ph, pilot_rows = checker.read_rows(checker.PILOT_PARTS)
    _dh, dyn18_rows = checker.read_rows(checker.DYN18)
    assert checker.check_movement(parts, pilot_rows, dyn18_rows) == []
    movement = checker.movement_counts(parts, pilot_rows, dyn18_rows)
    assert movement["pilot_slice"] == 477
    assert movement["wave3_exact_ok"] == 266
    assert movement["dyn18_exact_ok"] == 363
    assert movement["gained_since_dyn18"] - movement["lost_since_dyn18"] == (
        movement["wave4_exact_ok"] - movement["dyn18_exact_ok"]
    )


def test_runtime_stats_are_arithmetic_over_parts():
    checker = _load_checker()
    runtime = checker.runtime_stats(_rows(PARTS))
    assert runtime["parts"] == 1381
    assert runtime["emit_median_ms"] is not None
    assert runtime["emit_p95_ms"] >= runtime["emit_median_ms"]
    assert runtime["emit_max_ms"] >= runtime["emit_p95_ms"]
    assert runtime["timeouts"] >= 0


def test_checker_rejects_duplicate_id_and_cause_drift():
    checker = _load_checker()
    parts = checker._fixture_parts()
    expected = checker._fixture_expected(parts)

    duplicate = [dict(row) for row in parts]
    duplicate[1]["sha256"] = duplicate[0]["sha256"]
    assert _has(checker.check_parts(duplicate, expected), "duplicate sha256")

    cause = [dict(row) for row in parts]
    cause[2]["primary_cause"] = "bogus"
    assert _has(checker.check_parts(cause, expected), "runner priority")

    coverage = checker.check_parts(
        parts,
        {**expected, "bands": {**expected["bands"], "planar_only": 2}},
    )
    assert _has(coverage, "coverage: planar_only rows 1 != cp-03 ceiling 2")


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


def test_checker_rejects_summary_and_rescue_drift():
    checker = _load_checker()
    parts = checker._fixture_parts()
    summary = checker.summary_from_parts(parts)

    bad_summary = [dict(row) for row in summary]
    for row in bad_summary:
        if row["row"] == "all_dev_parts":
            row["denominator"] = "999"
    assert _has(checker.check_summary(bad_summary, parts), "denominator=")

    rescue = [dict(row) for row in parts]
    rescue[1]["h1_closed"] = "0"
    rescue[1]["closed_shells"] = "2"
    assert _has(
        checker.check_parts(rescue, checker._fixture_expected(parts)),
        "open_shell_rescue",
    )
