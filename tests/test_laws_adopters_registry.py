"""The candidate-vs-law adopters registry (audit-honesty debt item 6).

``docs/evidence/data/phase4-laws-adopters-v0.jsonl`` records, per rule the
debt item names or that the phase4 audit measures at 0-2 adopters, where
the rule lives in ``src/``, the measured adopters with the pieces behind
them, the candidate|law state against the audit's bar, and what would
confirm or refute the row. ``catpart.schema.laws_adopters`` is the
fail-closed validator; the negative tests below are its committed
fixtures for the discriminating edges (an invented rule, a state above
the bar, a not_found row carrying a code site, a missing evidence
source, a duplicate rule, pieces that do not account the count).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from catpart.schema.laws_adopters import (
    MIN_PARTS,
    MIN_REPOS,
    RegistryError,
    load_rows,
    validate_registry,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def rows() -> list[dict]:
    return validate_registry()


def tmp_registry(tmp_path: Path, rule: str, mutate) -> Path:
    """A one-row registry copy with ``mutate`` applied to the named row."""
    matches = [copy.deepcopy(r) for r in load_rows() if rule in r["rule"]]
    assert len(matches) == 1, f"fixture selector {rule!r} matched {len(matches)} rows"
    row = matches[0]
    mutate(row)
    target = tmp_path / "registry.jsonl"
    target.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return target


def test_the_registry_validates_end_to_end() -> None:
    assert rows()


def test_the_debt_named_and_0_2_adopter_rules_are_registered() -> None:
    names = " | ".join(row["rule"] for row in rows())
    for needle in (
        "T3 relaxed families",
        "#64 P1g-escaped",
        "Fase 3 relist skip",
        "L1.1",
        "surface-members-filtered",
        "stage-15",
        "W1-B",
        "T1/T2",
        "W9 law R",
        "acc-Cont-Lft",
    ):
        assert needle in names, f"registry lacks {needle}"


def test_state_follows_the_adopter_bar() -> None:
    for row in rows():
        parts, repos = row["adopters"]["parts"], row["adopters"]["repos"]
        expected = "law" if parts >= MIN_PARTS and repos >= MIN_REPOS else "candidate"
        assert row["state"] == expected, (
            f"{row['rule']}: {parts} parts / {repos} repos must be {expected}, "
            f"registry says {row['state']}"
        )


def test_the_0_2_adopter_rows_are_candidates() -> None:
    # The debt's population: whatever else lands additively, a rule with
    # at most 2 measured adopters may not claim law status.
    for row in rows():
        if row["adopters"]["parts"] <= 2:
            assert row["state"] == "candidate", row["rule"]


def test_code_sites_resolve_in_this_repo() -> None:
    for row in rows():
        code_file = row["code_file"]
        if row["code_resolution"] == "not_found":
            assert code_file == "", f"{row['rule']}: not_found must clear code_file"
        else:
            assert (REPO_ROOT / code_file).is_file(), f"{row['rule']}: {code_file}"


def test_evidence_sources_exist() -> None:
    for row in rows():
        assert (REPO_ROOT / row["source"]).is_file(), f"{row['rule']}: {row['source']}"
        assert (REPO_ROOT / row["registry_source"]).is_file(), row["rule"]


def test_pieces_account_the_count_or_the_note_explains() -> None:
    for row in rows():
        adopters = row["adopters"]
        if not adopters["pieces_note"]:
            assert len(adopters["pieces"]) == adopters["parts"], row["rule"]


def test_rules_are_unique() -> None:
    rules = [row["rule"] for row in rows()]
    assert len(rules) == len(set(rules))


def test_rejects_a_state_above_the_bar(tmp_path: Path) -> None:
    target = tmp_registry(
        tmp_path, "surface-members-filtered", lambda row: row.update(state="law")
    )
    with pytest.raises(RegistryError, match="must be candidate"):
        validate_registry(target, repo_root=REPO_ROOT)


def test_rejects_an_invented_rule(tmp_path: Path) -> None:
    target = tmp_registry(
        tmp_path, "acc-Cont-Lft", lambda row: row.update(rule="invented law (never measured)")
    )
    with pytest.raises(RegistryError, match="invented law"):
        validate_registry(target, repo_root=REPO_ROOT)


def test_rejects_a_row_missing_required_fields(tmp_path: Path) -> None:
    target = tmp_registry(
        tmp_path, "surface-members-filtered", lambda row: row.pop("confirm")
    )
    with pytest.raises(RegistryError, match="confirm"):
        validate_registry(target, repo_root=REPO_ROOT)


def test_rejects_not_found_with_a_code_site(tmp_path: Path) -> None:
    target = tmp_registry(
        tmp_path, "surface-members-filtered", lambda row: row.update(code_resolution="not_found")
    )
    with pytest.raises(RegistryError, match="empty code_file"):
        validate_registry(target, repo_root=REPO_ROOT)


def test_accepts_a_not_found_row_citing_the_audit(tmp_path: Path) -> None:
    target = tmp_registry(
        tmp_path,
        "surface-members-filtered",
        lambda row: row.update(
            code_resolution="not_found",
            code_file="",
            code_symbol="no symbol; registered from the audit citation only",
        ),
    )
    assert validate_registry(target, repo_root=REPO_ROOT)[0]["rule"]


def test_rejects_pieces_that_do_not_account_the_count(tmp_path: Path) -> None:
    target = tmp_registry(tmp_path, "acc-Cont-Lft", lambda row: row["adopters"].update(pieces=[]))
    with pytest.raises(RegistryError, match="pieces"):
        validate_registry(target, repo_root=REPO_ROOT)


def test_rejects_a_missing_evidence_source(tmp_path: Path) -> None:
    target = tmp_registry(
        tmp_path,
        "surface-members-filtered",
        lambda row: row.update(source="docs/evidence/nonexistent-source.md"),
    )
    with pytest.raises(RegistryError, match="missing evidence"):
        validate_registry(target, repo_root=REPO_ROOT)


def test_rejects_a_duplicate_rule(tmp_path: Path) -> None:
    row = copy.deepcopy(load_rows()[0])
    target = tmp_path / "registry.jsonl"
    target.write_text(
        json.dumps(row) + "\n" + json.dumps(row) + "\n", encoding="utf-8"
    )
    with pytest.raises(RegistryError, match="duplicate rule"):
        validate_registry(target, repo_root=REPO_ROOT)
