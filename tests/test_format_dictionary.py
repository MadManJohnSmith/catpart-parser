"""The format-dictionary checker and renderer.

``docs/format/dictionary.json`` is the consolidated map of the CATIA V5
byte format, validated against ``docs/format/dictionary.schema.json`` by
``scripts/triage/check_format_dictionary.py``: schema, unique ids,
resolvable parent links, existing evidence paths, importable/greppable
decoder symbols, and a source file for every numeric coverage claim.

This test pins the checker with a passing run over the real dictionary
and a failing run per rule over a synthetic root (the guard must be able
to fail, like the claim-hygiene checker), and pins the generated
``docs/format/DICTIONARY.md`` to the renderer's current output.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER = REPO_ROOT / "scripts" / "triage" / "check_format_dictionary.py"
RENDERER = REPO_ROOT / "scripts" / "triage" / "render_format_dictionary.py"
SCHEMA = REPO_ROOT / "docs" / "format" / "dictionary.schema.json"


def run_checker(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(CHECKER), "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=120,
    )


def _entry(**overrides) -> dict:
    entry = {
        "id": "sample.entry",
        "file_kind": "both",
        "parent": None,
        "locator": {"kind": "scan", "detail": "a scan"},
        "layout": [{"name": "f", "type": "u8", "size": "1", "endianness": "little"}],
        "meaning": "a sample structure",
        "semantic_layer": "container",
        "confidence": "confirmed",
        "coverage": [{"claim": "1/2 files", "source": "docs/evidence/data.csv"}],
        "evidence": ["docs/evidence/note.md"],
        "decoder": {"python": "catpart.header:parse_header", "rust": None},
        "versions": "all observed",
    }
    entry.update(overrides)
    return entry


def write_root(root: Path, entries: list[dict]) -> None:
    (root / "docs" / "format").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "evidence").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "evidence" / "note.md").write_text("note", encoding="utf-8")
    (root / "docs" / "evidence" / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (root / "docs" / "format" / "dictionary.schema.json").write_text(
        SCHEMA.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (root / "docs" / "format" / "dictionary.json").write_text(
        json.dumps({"version": 1, "entries": entries}), encoding="utf-8"
    )


def test_real_dictionary_passes() -> None:
    proc = run_checker(REPO_ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    line = proc.stdout.strip()
    assert line.startswith("ok: entries ")
    assert "gaps " in line


def test_synthetic_valid_dictionary_passes(tmp_path: Path) -> None:
    write_root(tmp_path, [_entry()])
    proc = run_checker(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_duplicate_id_fails(tmp_path: Path) -> None:
    write_root(tmp_path, [_entry(), _entry()])
    proc = run_checker(tmp_path)
    assert proc.returncode == 1
    assert "duplicate id" in proc.stdout


def test_unresolved_parent_fails(tmp_path: Path) -> None:
    write_root(tmp_path, [_entry(parent="does.not.exist")])
    proc = run_checker(tmp_path)
    assert proc.returncode == 1
    assert "does not resolve" in proc.stdout


def test_missing_evidence_fails(tmp_path: Path) -> None:
    write_root(tmp_path, [_entry(evidence=["docs/evidence/missing.md"])])
    proc = run_checker(tmp_path)
    assert proc.returncode == 1
    assert "evidence" in proc.stdout and "does not exist" in proc.stdout


def test_missing_coverage_source_fails(tmp_path: Path) -> None:
    write_root(
        tmp_path,
        [_entry(coverage=[{"claim": "3/4 files", "source": "docs/evidence/nope.csv"}])],
    )
    proc = run_checker(tmp_path)
    assert proc.returncode == 1
    assert "coverage source" in proc.stdout


def test_bad_decoder_symbol_fails(tmp_path: Path) -> None:
    write_root(
        tmp_path,
        [_entry(decoder={"python": "catpart.header:not_a_symbol", "rust": None})],
    )
    proc = run_checker(tmp_path)
    assert proc.returncode == 1
    assert "no symbol" in proc.stdout


def test_missing_rust_twin_fails(tmp_path: Path) -> None:
    write_root(
        tmp_path,
        [_entry(decoder={"python": "catpart.header:parse_header", "rust": "port/src/nope.rs"})],
    )
    proc = run_checker(tmp_path)
    assert proc.returncode == 1
    assert "rust twin" in proc.stdout


def test_schema_violation_fails(tmp_path: Path) -> None:
    write_root(tmp_path, [_entry(confidence="certain")])
    proc = run_checker(tmp_path)
    assert proc.returncode == 1
    assert "not in enum" in proc.stdout


def test_rendered_page_is_current(tmp_path: Path) -> None:
    """docs/format/DICTIONARY.md must equal the renderer's output."""
    (tmp_path / "docs" / "format").mkdir(parents=True)
    (tmp_path / "docs" / "format" / "dictionary.json").write_text(
        (REPO_ROOT / "docs" / "format" / "dictionary.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "-I", str(RENDERER), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rendered = (tmp_path / "docs" / "format" / "DICTIONARY.md").read_text(encoding="utf-8")
    committed = (REPO_ROOT / "docs" / "format" / "DICTIONARY.md").read_text(encoding="utf-8")
    assert rendered == committed, (
        "docs/format/DICTIONARY.md is stale: re-run "
        "scripts/triage/render_format_dictionary.py"
    )
