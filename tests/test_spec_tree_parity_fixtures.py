"""Pin: the committed spec-tree parity fixtures are Python-decoder fresh.

dyn-25: the Rust twin of ``scan_spec_tree`` is compared against the Python
reference over the same synthetic bytes. The shared data lives in
``port/tests/fixtures/spec_tree_parity.json`` (``scripts/triage/
gen_spec_tree_parity_fixtures.py``): each fixture carries its hex bytes and
the Python decoder's expected schema-v1 document. The Rust integration test
(``port/tests/spec_tree_parity.rs``) embeds the same file with
``include_str!`` and asserts the Rust decoder reproduces every expectation;
this test asserts the expectations themselves are exactly what the Python
decoder produces, and that the committed file is byte-identical to a fresh
regeneration (regenerate, never hand-edit).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from catpart.parametric import scan_spec_tree

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = REPO_ROOT / "scripts" / "triage" / "gen_spec_tree_parity_fixtures.py"
COMMITTED = REPO_ROOT / "port" / "tests" / "fixtures" / "spec_tree_parity.json"

#: The fixture families the ticket requires (dyn-25): the patterns are
#: exercised together with the framing/value/robustness cases.
REQUIRED_FIXTURES = {
    "dictionary_layout_names",
    "interleaved_layout_names",
    "parameter_edge_fillet_radius",
    "parameter_second_skeleton_family",
    "e8_e9_id_tokens",
    "parameter_with_e8_id",
    "parameter_with_e9_id",
    "dictionary_reference_32_u32",
    "truncated_prefix",
    "garbage_bytes",
    "robust_mixed",
}


def _document() -> dict:
    return json.loads(COMMITTED.read_text(encoding="utf-8"))


def test_every_fixture_decodes_to_the_committed_expectation():
    fixtures = _document()["fixtures"]
    assert fixtures, "the parity fixture list must not be empty"
    seen = set()
    for fixture in fixtures:
        assert fixture["name"] not in seen, f"duplicate fixture {fixture['name']}"
        seen.add(fixture["name"])
        tree = scan_spec_tree(bytes.fromhex(fixture["hex"]))
        assert tree.to_dict() == fixture["expected"], fixture["name"]


def test_required_patterns_are_covered():
    names = {fixture["name"] for fixture in _document()["fixtures"]}
    assert REQUIRED_FIXTURES <= names, REQUIRED_FIXTURES - names


def test_fixtures_are_synthetic_not_catia_binaries():
    # The A2 binary guard's magic: nothing here is a CATIA file.
    for fixture in _document()["fixtures"]:
        data = bytes.fromhex(fixture["hex"])
        assert not data.startswith(b"V5_CFV2"), fixture["name"]


def test_committed_parity_data_is_fresh(tmp_path: Path) -> None:
    assert COMMITTED.is_file(), "the generated parity data must be committed"
    out = tmp_path / "spec_tree_parity.json"
    proc = subprocess.run(
        [sys.executable, str(GENERATOR), "--out", str(out)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert proc.returncode == 0, f"the generator failed: {proc.stderr}"
    assert out.read_bytes() == COMMITTED.read_bytes(), (
        "port/tests/fixtures/spec_tree_parity.json is stale: run "
        "`python scripts/triage/gen_spec_tree_parity_fixtures.py` and commit "
        "the result (the generator is a pure function of the Python decoder)"
    )
