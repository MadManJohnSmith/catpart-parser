"""The laws registry (honesty audit Phase 4): a rule is a ``law`` only when
measured adopters reach the bar, otherwise a ``candidate``.

``docs/evidence/data/phase4-laws-registry.csv`` records, per rule, the
adopting parts and repositories measured on a named commit and the method
used. The bar is the audit's: at least 5 adopting parts from at least 2
repositories. A rule that drops below it, or that was never measured, cannot
be called a law. Corpus-free: the CSV and the evidence it cites are committed.
"""

from __future__ import annotations

import csv
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
REGISTRY = REPO_ROOT / "docs" / "evidence" / "data" / "phase4-laws-registry.csv"

MIN_PARTS = 5
MIN_REPOS = 2


def rows() -> list[dict]:
    with REGISTRY.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_status_follows_the_adopter_bar() -> None:
    for row in rows():
        parts, repos = int(row["adopter_parts"]), int(row["adopter_repos"])
        expected = "law" if parts >= MIN_PARTS and repos >= MIN_REPOS else "candidate"
        assert row["status"] == expected, (
            f"{row['rule']}: {parts} parts / {repos} repos must be {expected}, "
            f"registry says {row['status']}"
        )


def test_every_row_names_a_method_a_commit_and_existing_evidence() -> None:
    for row in rows():
        assert row["method"].strip(), row["rule"]
        assert row["measured_on"].strip(), row["rule"]
        source = REPO_ROOT / row["source"]
        assert source.is_file(), f"{row['rule']}: missing evidence {row['source']}"


def test_the_audit_rules_are_registered() -> None:
    # The rules the honesty audit listed as low-adopter (§4.1) must each
    # have a row, whatever their status.
    names = " | ".join(r["rule"] for r in rows())
    for needle in ("#64", "#70", "L1.1", "surface-members-filtered", "W9 law R", "acc-Cont-Lft", "W4 0x50", "T3"):
        assert needle in names, f"registry lacks {needle}"
