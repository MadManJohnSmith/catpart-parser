"""dyn-37: round-2 mesh-gap before/after, regression and census CSVs, CI-safe.

No corpus: the checker reads only the committed CSVs.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_mesh_gap2_csvs.py"
DATA = ROOT / "docs" / "evidence" / "data"
GAP2 = DATA / "mesh-gap2-before-after.csv"
REG2 = DATA / "mesh-gap2-regression-sample.csv"
CENSUS = DATA / "mesh-gap2-census.csv"

_CHECKER_MODULE = None


def _load_checker():
    global _CHECKER_MODULE
    if _CHECKER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_mesh_gap2_csvs_under_test", CHECKER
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


def test_checker_selftest() -> None:
    proc = _run("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_committed_csvs_pass_checker() -> None:
    assert GAP2.exists() and REG2.exists() and CENSUS.exists()
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_round2_population_is_the_round1_open_rows() -> None:
    checker = _load_checker()
    failures, summary = checker.check_gap2()
    assert failures == []
    assert summary["rows"] == 17
    # the round-2 fix count is pinned: 1 see-body part (the leading LCP
    # keep resolves to the origin), 16 rows stay open.
    assert summary["fixed"] == {"see-body-records-unanchored": 1}
    assert summary["fixed_total"] == 1
    assert summary["open_total"] == 16


def test_round2_regression_sample_is_identical_and_new() -> None:
    checker = _load_checker()
    failures, summary = checker.check_regression2()
    assert failures == []
    assert summary["rows"] == 40
    assert summary["identical"] == 40
    assert summary["seed"] == ["37"]


def test_census_pins_the_round2_measurements() -> None:
    checker = _load_checker()
    failures, summary = checker.check_census()
    assert failures == []
    assert summary["classes"] == {
        "mesh-records-undecoded": 1,
        "see-body-records-unanchored": 16,
    }
    # count-width census: the only walk-exact reading is width 1, the
    # already-shipped P1g u8 form.
    assert summary["widths"] == {"1": 1}
    # signature-optional variant: no part is eligible (every adjacent
    # sag/angle pair carries the signature).
    assert summary["signature_optional_eligible"] == 0
    # the one landed law: the leading LCP keep is the origin.
    assert summary["leading_keep_nodes"] == 1
    # W17 pairing: 3 container reps pair with 3 pool groups, but the
    # merged reading stays non-manifold (and carries 1 degenerate), so
    # the adoption gate declines it.
    assert summary["pool_groups"] == 3
    assert summary["pool_pairs_exact"] == 3
    assert summary["multiregion_triangles"] > 0
    assert summary["multiregion_degenerate"] == 1
    assert summary["merged_manifold"] == 0
