#!/usr/bin/env python3
"""Width/format checker for the brep-audit evidence CSVs.

Three committed families (the dispatch rule: a new data family lands WITH
its checker):

- ``docs/evidence/data/brep-audit-findings.csv``: one row per audited
  finding (id, file, line, class, severity, confidence, summary,
  repro_test, impact);
- ``docs/evidence/data/brep-audit-twin-fuzz.csv``: one row per fuzzed
  twin function (twin, cases, divergences, seed, first divergence);
- ``docs/evidence/data/brep-audit-fixes-before-after.csv``: one row per
  measured fix (check, metric, before, after, delta, detail) - the
  history the live twin-fuzz CSV no longer holds after a rerun.

Every rule here is a real way a row could misstate the evidence, not a
style rule:

- a finding's ``file:line`` must resolve in this checkout (a stale path
  makes the finding unverifiable);
- ``severity``/``confidence``/``class`` come from the fixed vocabularies
  the note and the ticket use, so a typo cannot invent a category;
- a parity row with a divergence must carry the first divergent input
  (hex) and a detail, while a clean row must carry neither (a leftover
  hex would make a 0-divergence row look like it found something);
- ``0 <= divergences <= cases`` and the two required twin rows exist;
- a before/after row's ``delta`` must be ``after - before`` and each
  measured check must keep its row (the note quotes these numbers).

Usage::

    python scripts/triage/check_brep_audit_csvs.py
    python scripts/triage/check_brep_audit_csvs.py --findings P --fuzz Q
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FINDINGS = REPO_ROOT / "docs" / "evidence" / "data" / "brep-audit-findings.csv"
TWIN_FUZZ = REPO_ROOT / "docs" / "evidence" / "data" / "brep-audit-twin-fuzz.csv"
FIXES = REPO_ROOT / "docs" / "evidence" / "data" / "brep-audit-fixes-before-after.csv"

FINDINGS_HEADER = [
    "id",
    "file",
    "line",
    "class",
    "severity",
    "confidence",
    "summary",
    "repro_test",
    "impact",
]
TWIN_FUZZ_HEADER = [
    "twin",
    "cases",
    "divergences",
    "seed",
    "first_divergence_hex",
    "first_divergence_detail",
]
FIXES_HEADER = ["check", "metric", "before", "after", "delta", "detail"]

CLASSES = frozenset(
    {"geometry", "metric", "parity", "test", "determinism", "tolerance", "robustness"}
)
SEVERITIES = frozenset(
    {"wrong-geometry", "metric-integrity", "parity", "test-quality", "nit"}
)
CONFIDENCES = frozenset({"confirmed", "plausible"})
REQUIRED_TWINS = frozenset({"seebody_gp", "spec_tree"})
FUZZ_CASES = 500
#: Every fix family the dyn-48 note quotes must keep its measured row.
REQUIRED_FIX_CHECKS = frozenset(
    {"twin_fuzz", "seebody_parity", "boundary_weld_dev40", "audit_repro"}
)

_HEX = frozenset("0123456789abcdef")


def _rows(path: Path, header: list[str], errors: list[str]) -> list[dict[str, str]]:
    if not path.is_file():
        errors.append(f"{path}: missing")
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        try:
            actual_header = next(reader)
        except StopIteration:
            errors.append(f"{path}: empty file")
            return []
        if actual_header != header:
            errors.append(f"{path}: header {actual_header} != {header}")
            return []
        rows = []
        for number, row in enumerate(reader, start=2):
            if len(row) != len(header):
                errors.append(
                    f"{path}:{number}: {len(row)} columns for a {len(header)}-column family"
                )
                continue
            rows.append(dict(zip(header, row)))
    return rows


def _is_int(text: str) -> bool:
    return text.strip().lstrip("-").isdigit()


def check_findings(path: Path) -> list[str]:
    errors: list[str] = []
    rows = _rows(path, FINDINGS_HEADER, errors)
    seen_ids: set[str] = set()
    seen_sites: set[tuple[str, str, str]] = set()
    for number, row in enumerate(rows, start=2):
        where = f"{path}:{number}"
        finding_id = row["id"]
        if not finding_id.startswith("AUD-") or not finding_id[4:].isdigit():
            errors.append(f"{where}: id {finding_id!r} is not AUD-<n>")
        if finding_id in seen_ids:
            errors.append(f"{where}: duplicate id {finding_id}")
        seen_ids.add(finding_id)
        if row["class"] not in CLASSES:
            errors.append(f"{where}: class {row['class']!r} not in {sorted(CLASSES)}")
        if row["severity"] not in SEVERITIES:
            errors.append(f"{where}: severity {row['severity']!r} not in {sorted(SEVERITIES)}")
        if row["confidence"] not in CONFIDENCES:
            errors.append(
                f"{where}: confidence {row['confidence']!r} not in {sorted(CONFIDENCES)}"
            )
        for column in ("summary", "impact"):
            if not row[column].strip():
                errors.append(f"{where}: empty {column}")
        if "\n" in row["summary"] or "\n" in row["impact"]:
            errors.append(f"{where}: multi-line free text in a CSV cell")
        if row["file"] != "-":
            target = REPO_ROOT / row["file"]
            if not target.is_file():
                errors.append(f"{where}: file {row['file']!r} does not exist")
            elif not _is_int(row["line"]):
                errors.append(f"{where}: line {row['line']!r} is not an integer")
            else:
                line = int(row["line"])
                length = len(target.read_text(encoding="utf-8", errors="replace").splitlines())
                if not 1 <= line <= length:
                    errors.append(f"{where}: line {line} outside 1..{length} of {row['file']}")
        elif row["line"] != "-":
            errors.append(f"{where}: file '-' must carry line '-'")
        repro = row["repro_test"]
        if repro != "-" and not (REPO_ROOT / repro.split("::")[0]).is_file():
            errors.append(f"{where}: repro_test {repro!r} does not exist")
        site = (row["file"], row["line"], row["class"])
        if site in seen_sites:
            errors.append(f"{where}: duplicate finding site {site}")
        seen_sites.add(site)
    return errors


def check_twin_fuzz(path: Path) -> list[str]:
    errors: list[str] = []
    rows = _rows(path, TWIN_FUZZ_HEADER, errors)
    twins: set[str] = set()
    for number, row in enumerate(rows, start=2):
        where = f"{path}:{number}"
        twin = row["twin"]
        if twin in twins:
            errors.append(f"{where}: duplicate twin row {twin!r}")
        twins.add(twin)
        if not _is_int(row["cases"]) or not _is_int(row["divergences"]):
            errors.append(f"{where}: cases/divergences must be integers")
            continue
        cases, divergences = int(row["cases"]), int(row["divergences"])
        if cases != FUZZ_CASES:
            errors.append(f"{where}: cases {cases} != the pre-registered {FUZZ_CASES}")
        if not 0 <= divergences <= cases:
            errors.append(f"{where}: divergences {divergences} outside 0..{cases}")
        if not _is_int(row["seed"]):
            errors.append(f"{where}: seed {row['seed']!r} is not an integer")
        hex_text = row["first_divergence_hex"]
        detail = row["first_divergence_detail"]
        if divergences:
            if not hex_text or len(hex_text) % 2 or not set(hex_text.lower()) <= _HEX:
                errors.append(f"{where}: a divergent row needs an even-length hex repro")
            if not detail.strip():
                errors.append(f"{where}: a divergent row needs a detail")
        else:
            if hex_text or detail:
                errors.append(f"{where}: a clean row must not carry a divergence")
    missing = REQUIRED_TWINS - twins
    if missing:
        errors.append(f"{path}: missing twin row(s) {sorted(missing)}")
    return errors


def check_fixes(path: Path) -> list[str]:
    errors: list[str] = []
    rows = _rows(path, FIXES_HEADER, errors)
    seen: set[tuple[str, str]] = set()
    checks: set[str] = set()
    for number, row in enumerate(rows, start=2):
        where = f"{path}:{number}"
        if not row["check"].strip() or not row["metric"].strip():
            errors.append(f"{where}: empty check/metric")
            continue
        checks.add(row["check"])
        key = (row["check"], row["metric"])
        if key in seen:
            errors.append(f"{where}: duplicate row {key}")
        seen.add(key)
        if not all(_is_int(row[column]) for column in ("before", "after", "delta")):
            errors.append(f"{where}: before/after/delta must be integers")
            continue
        before, after, delta = (
            int(row["before"]),
            int(row["after"]),
            int(row["delta"]),
        )
        if delta != after - before:
            errors.append(f"{where}: delta {delta} != after {after} - before {before}")
        if not row["detail"].strip():
            errors.append(f"{where}: empty detail")
        if "\n" in row["detail"]:
            errors.append(f"{where}: multi-line free text in a CSV cell")
    missing = REQUIRED_FIX_CHECKS - checks
    if missing:
        errors.append(f"{path}: missing fix row(s) {sorted(missing)}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--findings", type=Path, default=FINDINGS)
    parser.add_argument("--fuzz", type=Path, default=TWIN_FUZZ)
    parser.add_argument("--fixes", type=Path, default=FIXES)
    args = parser.parse_args(argv)
    errors = (
        check_findings(args.findings)
        + check_twin_fuzz(args.fuzz)
        + check_fixes(args.fixes)
    )
    if errors:
        for error in errors:
            print(f"brep-audit CSV: {error}", file=sys.stderr)
        return 1
    print("brep-audit CSVs OK: findings + twin fuzz + fixes before/after")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
