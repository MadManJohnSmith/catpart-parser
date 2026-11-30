"""Fail-closed loader/validator for the candidate-vs-law adopters registry.

The registry (debt item 6 of ``docs/evidence/audit-honesty.md``: the rules
with 0-2 shipped adopters had no candidate-vs-law record) is committed as
one JSON line per rule in ``docs/evidence/data/phase4-laws-adopters-v0.jsonl``,
schema ``laws-adopters-row-v0.json``. Every row must name a rule that the
measured registry CSV (``phase4-laws-registry.csv``, enforced by
``tests/test_laws_registry.py``) also carries - a row for a rule the CSV
does not know is an invented law and is rejected here - and must carry a
code site that exists in the repo, or the explicit ``not_found``
resolution with an empty ``code_file``. Like the fitness history
(``catpart.fitness.history``) it validates through
:mod:`catpart.schema.validate`, the single fail-closed validator, never a
third-party jsonschema.

Corpus-free: the registry, the CSV and the evidence they cite are
committed.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from catpart.schema import load_schema
from catpart.schema.validate import SchemaError, ValidationError, validate

SCHEMA_NAME = "laws-adopters-row-v0"
REPO_ROOT = Path(__file__).resolve().parents[3]
REGISTRY = REPO_ROOT / "docs" / "evidence" / "data" / "phase4-laws-adopters-v0.jsonl"
PHASE4_CSV = REPO_ROOT / "docs" / "evidence" / "data" / "phase4-laws-registry.csv"

#: The audit's bar (docs/evidence/2026-11-29-phase4-fidelity-and-laws.md
#: section 4): a rule is a ``law`` only with >= 5 adopting parts from
#: >= 2 repositories.
MIN_PARTS = 5
MIN_REPOS = 2


class RegistryError(Exception):
    """The registry file or one of its rows is invalid."""


def load_rows(path: Path | None = None) -> list[dict]:
    """Parse the JSONL registry into row dicts (blank lines skipped)."""
    registry = Path(path) if path is not None else REGISTRY
    rows: list[dict] = []
    with registry.open(encoding="utf-8") as fh:
        for number, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RegistryError(f"{registry}:{number}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise RegistryError(f"{registry}:{number}: row must be a JSON object")
            rows.append(row)
    if not rows:
        raise RegistryError(f"{registry}: no rows")
    return rows


def csv_rule_names(path: Path | None = None) -> set[str]:
    """Rule names the measured registry CSV carries."""
    registry_csv = Path(path) if path is not None else PHASE4_CSV
    with registry_csv.open(newline="", encoding="utf-8") as fh:
        return {row["rule"] for row in csv.DictReader(fh)}


def validate_registry(
    path: Path | None = None, repo_root: Path | None = None
) -> list[dict]:
    """Validate every row and the registry's cross-checks; return the rows.

    Fail-closed: raises :class:`RegistryError` naming the offending row on
    the first violation found.
    """
    registry = Path(path) if path is not None else REGISTRY
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    schema = load_schema(SCHEMA_NAME)
    known_rules = csv_rule_names(
        root / "docs" / "evidence" / "data" / "phase4-laws-registry.csv"
    )

    rows = load_rows(registry)
    seen: set[str] = set()
    for index, row in enumerate(rows, 1):
        where = f"{registry.name}:row[{index}]"
        try:
            validate(row, schema, where)
        except (SchemaError, ValidationError) as exc:
            raise RegistryError(str(exc)) from exc

        rule = row["rule"]
        if rule in seen:
            raise RegistryError(f"{where}: duplicate rule {rule!r}")
        seen.add(rule)
        if rule not in known_rules:
            raise RegistryError(
                f"{where}: rule {rule!r} is not in the measured registry CSV "
                "- an invented law"
            )

        adopters = row["adopters"]
        expected = (
            "law"
            if adopters["parts"] >= MIN_PARTS and adopters["repos"] >= MIN_REPOS
            else "candidate"
        )
        if row["state"] != expected:
            raise RegistryError(
                f"{where}: {adopters['parts']} parts / {adopters['repos']} repos "
                f"must be {expected}, registry says {row['state']}"
            )

        code_file = row["code_file"]
        if row["code_resolution"] == "not_found":
            if code_file:
                raise RegistryError(
                    f"{where}: code_resolution not_found must carry an empty code_file"
                )
        elif Path(code_file).is_absolute() or not (root / code_file).is_file():
            raise RegistryError(f"{where}: code site {code_file!r} does not exist in the repo")

        for key in ("source", "registry_source"):
            if not (root / row[key]).is_file():
                raise RegistryError(f"{where}: missing evidence {row[key]!r}")

        if not adopters["pieces_note"] and len(adopters["pieces"]) != adopters["parts"]:
            raise RegistryError(
                f"{where}: {rule!r} counts {adopters['parts']} adopters but pieces "
                f"lists {len(adopters['pieces'])} without a pieces_note"
            )
    return rows
