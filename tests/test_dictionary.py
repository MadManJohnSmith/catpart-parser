"""The format dictionary as data: schema, evidence paths and coverage CSV.

Complements ``tests/test_format_dictionary.py`` (which pins the checker's
failure modes and the rendered page): this test validates every entry against
``docs/format/dictionary.schema.json``, proves every ``evidence`` path exists,
and pins ``docs/evidence/data/dictionary-coverage.csv`` to
``scripts/triage/dictionary_coverage.py``.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DICTIONARY = REPO_ROOT / "docs" / "format" / "dictionary.json"
SCHEMA = REPO_ROOT / "docs" / "format" / "dictionary.schema.json"
CHECKER = REPO_ROOT / "scripts" / "triage" / "check_format_dictionary.py"
COVERAGE = REPO_ROOT / "scripts" / "triage" / "dictionary_coverage.py"
COVERAGE_CSV = REPO_ROOT / "docs" / "evidence" / "data" / "dictionary-coverage.csv"
RENDERED = REPO_ROOT / "docs" / "format" / "DICTIONARY.md"


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def dictionary() -> dict:
    return json.loads(DICTIONARY.read_text(encoding="utf-8"))


def test_every_entry_validates_against_the_schema() -> None:
    checker = load_module(CHECKER, "check_format_dictionary")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    violations: list[str] = []
    for index, entry in enumerate(dictionary()["entries"]):
        violations.extend(
            checker.validate_schema(
                entry,
                schema["$defs"]["entry"],
                schema,
                f"entries[{index}] ({entry.get('id')})",
            )
        )
    assert violations == []


def test_every_evidence_path_exists() -> None:
    missing = [
        f"{entry['id']}: {path}"
        for entry in dictionary()["entries"]
        for path in entry["evidence"]
        if not (REPO_ROOT / path).is_file()
    ]
    assert missing == []


def test_coverage_csv_reproduces_from_the_dictionary() -> None:
    coverage = load_module(COVERAGE, "dictionary_coverage")
    expected = coverage.render_csv(coverage.coverage_rows(dictionary()))
    assert COVERAGE_CSV.read_text(encoding="utf-8") == expected, (
        "docs/evidence/data/dictionary-coverage.csv is stale: re-run "
        "scripts/triage/dictionary_coverage.py"
    )


def test_rendered_coverage_table_matches_the_csv() -> None:
    coverage = load_module(COVERAGE, "dictionary_coverage")
    with COVERAGE_CSV.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert coverage.markdown_table(rows) in RENDERED.read_text(encoding="utf-8")


def test_coverage_check_mode_passes_on_the_real_tree() -> None:
    proc = subprocess.run(
        [sys.executable, "-I", str(COVERAGE), "--root", str(REPO_ROOT), "--check"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_coverage_check_mode_detects_a_stale_csv(tmp_path: Path) -> None:
    (tmp_path / "docs" / "format").mkdir(parents=True)
    (tmp_path / "docs" / "evidence" / "data").mkdir(parents=True)
    (tmp_path / "docs" / "format" / "dictionary.json").write_text(
        json.dumps(dictionary()), encoding="utf-8"
    )
    (tmp_path / "docs" / "evidence" / "data" / "dictionary-coverage.csv").write_text(
        "stale\n", encoding="utf-8"
    )
    proc = subprocess.run(
        [sys.executable, "-I", str(COVERAGE), "--root", str(tmp_path), "--check"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 1
    assert "stale" in proc.stdout
