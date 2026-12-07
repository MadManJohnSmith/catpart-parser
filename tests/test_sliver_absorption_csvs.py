"""dyn-45: sliver-absorption CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_sliver_absorption_csvs.py"

_MODULE = None


def _load():
    global _MODULE
    if _MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "check_sliver_absorption_csvs_under_test", CHECKER
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _MODULE = module
    return _MODULE


def test_checker_selftest():
    assert _load().selftest() == []


def test_committed_csvs_pass():
    completed = subprocess.run(
        [sys.executable, str(CHECKER)],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert completed.returncode == 0, completed.stderr
    assert "check ok" in completed.stdout
