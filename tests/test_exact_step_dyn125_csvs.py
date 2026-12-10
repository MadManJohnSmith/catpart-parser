"""dyn-125: current-rule full-dev CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_exact_step_dyn125_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-125-dev-parts.csv"
TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"
SUMMARY = DATA / "dyn-125-dev-summary.csv"
DELTA = DATA / "dyn-125-vs-wave5.csv"
RUN_CONFIG = DATA / "dyn-125-run-config.csv"
VOLUME_STRATA = DATA / "dyn-125-volume-strata.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_exact_step_dyn125_csvs_under_test", CHECKER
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


def test_checker_selftest():
    proc = _run("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker():
    for path in (PARTS, TAXONOMY, SUMMARY, DELTA, RUN_CONFIG, VOLUME_STRATA):
        assert path.exists(), path
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_parts_cover_the_manifest_and_each_census_population():
    checker = _load_checker()
    parts = _rows(PARTS)
    expected = checker.census_populations()
    assert len(parts) == expected["all_dev"] == 1381
    assert len({row["sha256"] for row in parts}) == len(parts)
    closed = [row for row in parts if row["census_band"] != "no_closed_shell"]
    pilot = [row for row in parts if row["pilot_slice"] == "1"]
    rescue = [row for row in parts if row["open_shell_rescue"] == "1"]
    assert len(closed) == expected["closed_shell"] == 992
    assert len(pilot) == expected["pilot_slice"] == 477
    assert len(rescue) == expected["open_shell_rescue"] == 68
    bands = {}
    for row in parts:
        bands[row["census_band"]] = bands.get(row["census_band"], 0) + 1
    assert bands == expected["bands"] == {
        "planar_only": 92,
        "planar_cyl": 385,
        "unfit_with_bspline_bytes": 206,
        "unfit_other": 309,
        "no_closed_shell": 389,
    }
    unbanded = [row for row in parts if row["census_band"] == "no_closed_shell"]
    assert sum(1 for row in unbanded if row["census_status"] == "ok") == 360
    assert sum(1 for row in unbanded if row["census_status"] == "error") == 29
    assert sum(1 for row in parts if row["magic_ok"] == "no") == 4


def test_taxonomy_is_the_exact_recomputation_over_parts():
    checker = _load_checker()
    parts = _rows(PARTS)
    taxonomy = _rows(TAXONOMY)
    assert taxonomy == checker.taxonomy_from_parts(parts)
    assert sum(int(row["count"]) for row in taxonomy) == len(parts) == 1381


def test_summary_recomputes_and_keeps_wave5_observational():
    checker = _load_checker()
    parts = _rows(PARTS)
    summary = _rows(SUMMARY)
    assert summary == checker.summary_from_parts(parts)
    by_name = {row["row"]: row for row in summary}
    assert by_name["all_dev_parts"]["attempted"] == "1381"
    assert by_name["census_closed_shell_population"]["attempted"] == "992"
    assert by_name["pilot_planar_ceiling_slice"]["attempted"] == "477"
    assert by_name["band_no_closed_shell"]["attempted"] == "389"
    assert by_name["band_no_closed_shell_decoded_ok"]["attempted"] == "360"
    assert by_name["band_no_closed_shell_export_error"]["attempted"] == "29"
    assert by_name["manifest_magic_ok_no"]["attempted"] == "4"
    for row in summary:
        assert "no causal attribution" in row["comparability"]


def test_delta_is_the_exact_recomputation_and_has_no_causal_labels():
    checker = _load_checker()
    parts = _rows(PARTS)
    delta = _rows(DELTA)
    assert delta == checker.delta_from_parts(parts)
    assert len(delta) == 1381
    allowed = {"retained_exact", "gained", "lost", "still_failing"}
    assert {row["movement"] for row in delta} <= allowed
    for row in delta:
        assert "no causal attribution" in row["comparability"]


def test_volume_strata_account_for_every_exact_row():
    checker = _load_checker()
    parts = _rows(PARTS)
    strata = _rows(VOLUME_STRATA)
    assert strata == checker.volume_strata_from_parts(parts)
    exact = sum(1 for row in parts if row["status"] == "exact_ok")
    assert sum(int(row["count"]) for row in strata) == exact
    assert any(row["stratum"] == "gt_1e-1" and int(row["count"]) > 0 for row in strata)
