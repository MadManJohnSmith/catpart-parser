#!/usr/bin/env python3
"""Independently recount dyn-228's recount of dyn-221/dyn-217/dyn-209/dyn-172.

This meta-recount reads dyn-228's checks CSV (from its unmerged branch) and
re-derives every verdict tally straight from the committed source check CSVs
of dyn-221, dyn-217, dyn-209 and dyn-172. It never takes a count from
dyn-228's script, note or aggregates: each derived value is joined back to
the row dyn-228 published for it. The phase-2 gate headlines are re-derived
from the committed summary CSV and crossed with the committed gates CSV.

It only reads committed CSV artifacts; it never opens the runtime corpus,
STEP exports, JSONL files or held-out v2, and it never writes to the
dyn-228, dyn-221, dyn-217, dyn-209 or dyn-172 artifacts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DYN228_CHECKS = Path("docs/evidence/data/dyn-228-dyn221-recount-checks.csv")
DYN228_NOTE = Path("docs/evidence/2026-12-12-dyn-228-dyn221-recount.md")
# Pinned from origin/fleet/dyn-228-dyn221-recount @ d083957 (PR #300).
DYN228_CHECKS_SHA256 = "ae582a8526592c4e0b57e106bbe1bd2dfcc6188ee1617e9949232e5c422c6721"

SOURCE_CHECKS = {
    "dyn221": Path("docs/evidence/data/dyn-221-dyn217-recount-checks.csv"),
    "dyn217": Path("docs/evidence/data/dyn-217-dyn209-recount-checks.csv"),
    "dyn209": Path("docs/evidence/data/dyn-209-dyn172-recount-checks.csv"),
    "dyn172": Path("docs/evidence/data/dyn-172-wave6-recount-checks.csv"),
}

GATES = Path("docs/evidence/data/dyn-130-phase2-gates.csv")
SUMMARY = Path("docs/evidence/data/dyn-130-phase2-summary.csv")

DOCUMENTED_VERDICTS = {"MATCH", "MISMATCH", "NOT_VERIFIABLE"}

DYN228_CATEGORIES = {
    "dyn221_artifact": 4,
    "dyn221_verdict_recount": 9,
    "dyn221_category_recount": 5,
    "dyn217_verdict_recount": 11,
    "dyn209_verdict_recount": 11,
    "dyn172_verdict_recount": 11,
    "gate_recount": 8,
    "input_integrity": 1,
    "note_claims": 4,
}

DYN221_CATEGORIES = {
    "verdict_recount": 12,
    "structure": 12,
    "input_integrity": 4,
    "gate_recount": 3,
}

OUT = DATA / "dyn-237-dyn228-recount-checks.csv"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def agrees(expected: Any, observed: Any) -> bool:
    return str(expected).strip() == str(observed).strip()


@dataclass
class Check:
    check_id: str
    category: str
    source: str
    description: str
    expected: str
    observed: str
    result: str


class CheckList:
    def __init__(self) -> None:
        self.checks: list[Check] = []

    def compare(self, category: str, source: str, description: str,
                expected: Any, observed: Any) -> None:
        self.checks.append(Check(
            f"C{len(self.checks) + 1:03d}", category, source, description,
            str(expected), str(observed),
            "MATCH" if agrees(expected, observed) else "MISMATCH",
        ))

    def of(self, result: str) -> list[Check]:
        return [check for check in self.checks if check.result == result]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(["check_id", "category", "source", "description",
                             "expected", "observed", "result"])
            for check in self.checks:
                writer.writerow([check.check_id, check.category, check.source,
                                 check.description, check.expected,
                                 check.observed, check.result])


def derive_check_csv(path: Path) -> dict[str, Any]:
    """Recount one checks CSV from its own rows, without any outside count."""
    raw = path.read_bytes()
    rows = read_csv(path)
    ids = [row["check_id"] for row in rows]
    verdicts = Counter(row["result"] for row in rows)
    return {
        "CSV rows": len(rows),
        "unique check_id values": len(set(ids)),
        "consecutive C001..Cnnn IDs": ids == [f"C{i:03d}" for i in range(1, len(rows) + 1)],
        "MATCH rows": verdicts["MATCH"],
        "MISMATCH rows": verdicts["MISMATCH"],
        "NOT_VERIFIABLE rows": verdicts["NOT_VERIFIABLE"],
        "verdicts partition all rows": sum(verdicts.values()),
        "only documented verdict labels": set(verdicts) <= DOCUMENTED_VERDICTS,
        "source CSV SHA-256": hashlib.sha256(raw).hexdigest(),
    }


def check_dyn228_artifacts(checks: CheckList, csv_path: Path, note_path: Path,
                           script_path: Path | None) -> list[dict[str, str]]:
    checks.compare("dyn228_artifact", str(DYN228_CHECKS), "checks CSV present",
                   True, csv_path.is_file())
    checks.compare("dyn228_artifact", str(DYN228_NOTE), "note present",
                   True, note_path.is_file())
    if script_path is not None:
        checks.compare("dyn228_artifact", "audit_dyn228_dyn221_recount.py",
                       "script present", True, script_path.is_file())
    checks.compare("dyn228_artifact", str(DYN228_CHECKS),
                   "checks CSV sha256 (pinned)", DYN228_CHECKS_SHA256,
                   hashlib.sha256(csv_path.read_bytes()).hexdigest())

    rows = read_csv(csv_path)
    ids = [row["check_id"] for row in rows]
    verdicts = Counter(row["result"] for row in rows)
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "total check rows", 64, len(rows))
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "unique check_id values", 64, len(set(ids)))
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "check_id sequence C001..C064", True,
                   ids == [f"C{i:03d}" for i in range(1, 65)])
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "MATCH rows", 64, verdicts["MATCH"])
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "MISMATCH rows", 0, verdicts["MISMATCH"])
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "NOT_VERIFIABLE rows", 0, verdicts["NOT_VERIFIABLE"])
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "verdicts partition total", 64, sum(verdicts.values()))
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "only documented verdict labels", True,
                   set(verdicts) <= DOCUMENTED_VERDICTS)
    checks.compare("dyn228_verdict_recount", str(DYN228_CHECKS),
                   "MATCH rows agree on expected/observed", 0,
                   sum(1 for row in rows if row["result"] == "MATCH"
                       and not agrees(row["expected"], row["observed"])))

    categories = Counter(row["category"] for row in rows)
    for category, expected in DYN228_CATEGORIES.items():
        checks.compare("dyn228_category_recount", str(DYN228_CHECKS),
                       f"rows in category {category}", expected,
                       categories.get(category, 0))
    checks.compare("dyn228_category_recount", str(DYN228_CHECKS),
                   "category counts sum to the CSV total", 64,
                   sum(DYN228_CATEGORIES.values()))
    return rows


def published_row(rows: list[dict[str, str]], description: str) -> dict[str, str] | None:
    for row in rows:
        if row["description"] == description:
            return row
    return None


def join_dyn221_direct(checks: CheckList, dyn228_rows: list[dict[str, str]],
                       path: Path) -> dict[str, Any]:
    derived = derive_check_csv(path)
    descriptions = {
        "CSV rows": "total check rows",
        "unique check_id values": "unique check_id values",
        "consecutive C001..Cnnn IDs": "check_id sequence C001..C031",
        "MATCH rows": "MATCH rows",
        "MISMATCH rows": "MISMATCH rows",
        "NOT_VERIFIABLE rows": "NOT_VERIFIABLE rows",
        "verdicts partition all rows": "verdicts partition total",
        "only documented verdict labels": "only documented verdict labels",
        "source CSV SHA-256": "checks CSV sha256 (pinned)",
    }
    for field, description in descriptions.items():
        row = published_row(dyn228_rows, description)
        checks.compare("dyn221_direct_join", str(SOURCE_CHECKS["dyn221"]),
                       f"{field} recorded by dyn-228 equals independent recount",
                       derived[field], row["observed"] if row else "missing")
    dyn221_rows = read_csv(path)
    disagree = sum(1 for row in dyn221_rows if row["result"] == "MATCH"
                   and not agrees(row["expected"], row["observed"]))
    row = published_row(dyn228_rows, "MATCH rows agree on expected/observed")
    checks.compare("dyn221_direct_join", str(SOURCE_CHECKS["dyn221"]),
                   "MATCH rows agree on expected/observed recorded by dyn-228 "
                   "equals independent recount",
                   disagree, row["observed"] if row else "missing")
    return derived


def join_dyn221_categories(checks: CheckList, dyn228_rows: list[dict[str, str]],
                           path: Path) -> None:
    categories = Counter(row["category"] for row in read_csv(path))
    for category in DYN221_CATEGORIES:
        row = published_row(dyn228_rows, f"rows in category {category}")
        checks.compare("dyn221_category_join", str(SOURCE_CHECKS["dyn221"]),
                       f"rows in category {category} recorded by dyn-228 "
                       "equals independent recount",
                       categories.get(category, 0),
                       row["observed"] if row else "missing")
    row = published_row(dyn228_rows, "category counts sum to the CSV total")
    checks.compare("dyn221_category_join", str(SOURCE_CHECKS["dyn221"]),
                   "category counts sum recorded by dyn-228 equals "
                   "independent recount",
                   sum(categories.values()), row["observed"] if row else "missing")


def join_source(checks: CheckList, name: str, dyn228_rows: list[dict[str, str]],
                path: Path) -> dict[str, Any]:
    derived = derive_check_csv(path)
    published = {row["description"]: row for row in dyn228_rows
                 if row["source"] == str(SOURCE_CHECKS[name])}
    count_row = published.get("dyn-221 published one row per derived field")
    checks.compare(f"{name}_verdict_recount", str(SOURCE_CHECKS[name]),
                   "dyn-228 published one row per derived field", len(derived),
                   count_row["observed"] if count_row else "missing")
    for description, value in derived.items():
        row = published.get(
            f"{description} recorded by dyn-221 equals independent recount")
        checks.compare(f"{name}_verdict_recount", str(SOURCE_CHECKS[name]),
                       f"{description} recorded by dyn-228 equals independent recount",
                       value, row["observed"] if row else "missing")
    checks.compare(f"{name}_verdict_recount", str(SOURCE_CHECKS[name]),
                   "all published rows recorded MATCH", True,
                   all(row["result"] == "MATCH" for row in published.values()))
    return derived


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn228-csv", type=Path, required=True,
                        help="dyn-228 checks CSV (materialize it with git show)")
    parser.add_argument("--dyn228-note", type=Path, required=True,
                        help="dyn-228 evidence note")
    parser.add_argument("--dyn228-script", type=Path, default=None,
                        help="optional dyn-228 audit script for a presence check")
    parser.add_argument("--data-dir", type=Path, default=DATA,
                        help="directory with the committed source CSVs")
    parser.add_argument("--out", type=Path, default=OUT,
                        help="checks CSV destination")
    args = parser.parse_args()

    data = args.data_dir
    checks = CheckList()
    dyn228_rows = check_dyn228_artifacts(
        checks, args.dyn228_csv, args.dyn228_note, args.dyn228_script)

    derived_dyn221 = join_dyn221_direct(
        checks, dyn228_rows, data / SOURCE_CHECKS["dyn221"].name)
    join_dyn221_categories(checks, dyn228_rows, data / SOURCE_CHECKS["dyn221"].name)
    derived = {"dyn221": derived_dyn221}
    for name in ("dyn217", "dyn209", "dyn172"):
        derived[name] = join_source(
            checks, name, dyn228_rows, data / SOURCE_CHECKS[name].name)

    summary = {(row["section"], row["key"]): row for row in read_csv(data / SUMMARY.name)}
    frame = int(summary[("unmatched_reason", "frame_unaligned")]["phase2_count"])
    offset_angle = (
        int(summary[("unmatched_reason", "offset_or_radius_mismatch")]["phase2_count"])
        + int(summary[("unmatched_reason", "angle_mismatch")]["phase2_count"])
    )
    steps_over = int(summary[("verdict", "steps_over_50_halfcyl")]["phase2_count"])

    gate_rows = read_csv(data / GATES.name)
    gates = {(row["gate"], row["key"]): row for row in gate_rows}
    checks.compare("gate_recount", str(GATES), "gate row count", 5, len(gate_rows))
    checks.compare("gate_recount", str(GATES), "passing gate rows", 1,
                   sum(int(row["passed"]) for row in gate_rows))
    for key, derived_value in {
        ("gate1", "frame_unaligned"): frame,
        ("gate2", "offset_plus_angle"): offset_angle,
        ("gate3", "steps_over_50_halfcyl"): steps_over,
    }.items():
        label = f"{key[0]}/{key[1]} measured"
        checks.compare("gate_recount", str(GATES),
                       f"{label} in gates CSV equals summary-derived",
                       derived_value, gates[key]["measured"])
        published = next(row for row in dyn228_rows
                         if row["description"] ==
                         f"{label} recorded by dyn-221 equals summary-derived")
        checks.compare("gate_recount", str(GATES),
                       f"{label} recorded by dyn-228 equals summary-derived",
                       derived_value, published["observed"])

    dyn228_gate_hash = next(row for row in dyn228_rows
                            if row["source"] == str(GATES)
                            and row["description"].startswith("gates CSV SHA-256"))
    checks.compare("input_integrity", str(GATES),
                   "gates CSV SHA-256 recorded by dyn-228 equals committed file",
                   dyn228_gate_hash["observed"],
                   hashlib.sha256((data / GATES.name).read_bytes()).hexdigest())

    note = " ".join(args.dyn228_note.read_text(encoding="utf-8").split())
    for claim in (
        "64 comprobaciones: 64 MATCH / 0 MISMATCH / 0 NOT_VERIFIABLE",
        "375 filas = 374 MATCH / 0 MISMATCH / 1 NOT_VERIFIABLE",
        "343 filas = 342 MATCH / 0 MISMATCH / 1 NOT_VERIFIABLE",
        "688 filas = 675 MATCH / 0 MISMATCH / 13 NOT_VERIFIABLE",
    ):
        checks.compare("note_claims", str(DYN228_NOTE),
                       f"note states '{claim}'", True, claim in note)

    checks.write(args.out)
    print(f"checks={len(checks.checks)} "
          f"matches={len(checks.of('MATCH'))} "
          f"mismatches={len(checks.of('MISMATCH'))}")
    for name, values in derived.items():
        print(f"{name}: rows={values['CSV rows']} "
              f"MATCH={values['MATCH rows']} "
              f"MISMATCH={values['MISMATCH rows']} "
              f"NOT_VERIFIABLE={values['NOT_VERIFIABLE rows']}")
    print(f"gates: frame_unaligned={frame} offset_plus_angle={offset_angle} "
          f"steps_over_50_halfcyl={steps_over}")
    return 0 if not checks.of("MISMATCH") else 1


if __name__ == "__main__":
    raise SystemExit(main())
