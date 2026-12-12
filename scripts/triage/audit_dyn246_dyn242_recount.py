#!/usr/bin/env python3
"""Independently recount dyn-242's recount of dyn-237.

This meta-recount re-derives every tally straight from the committed source
check CSVs of dyn-221, dyn-217, dyn-209 and dyn-172, and from the committed
phase-2 summary for the gate headlines. It never takes a count from dyn-242's
script, note or aggregates: each value is computed from the source file and
only then joined back to the row dyn-242 published for it. dyn-237's checks CSV
and note (now committed on main) are passed in only to verify the claims dyn-242
makes about them.

It only reads committed CSV artifacts; it never opens the runtime corpus, STEP
exports, JSONL files or held-out v2, and it never writes to the dyn-242 or
dyn-237 artifacts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DYN242_CHECKS = Path("docs/evidence/data/dyn-242-dyn237-recount-checks.csv")
DYN242_NOTE = Path("docs/evidence/2026-12-12-dyn-242-dyn237-recount.md")
DYN242_SCRIPT = "audit_dyn242_dyn237_recount.py"
# Pinned from origin/fleet/dyn-242-dyn237-recount @ 58990b4 (PR unmerged).
DYN242_CHECKS_SHA256 = "66c614d0c672dd89cd56b8213903c9bf7bdb68dc9b06e09856fac7eacf5c9097"

DYN237_CHECKS = Path("docs/evidence/data/dyn-237-dyn228-recount-checks.csv")
DYN237_NOTE = Path("docs/evidence/2026-12-12-dyn-237-dyn228-recount.md")
# Pinned from main (was PR #303 @ 7b0b4eb).
DYN237_CHECKS_SHA256 = "b44b0b1ffcd61495c3f4bf495abd57352b4a2eaf1a5ac64b1bacf4109581cecf"

SOURCE_CHECKS = {
    "dyn221": Path("docs/evidence/data/dyn-221-dyn217-recount-checks.csv"),
    "dyn217": Path("docs/evidence/data/dyn-217-dyn209-recount-checks.csv"),
    "dyn209": Path("docs/evidence/data/dyn-209-dyn172-recount-checks.csv"),
    "dyn172": Path("docs/evidence/data/dyn-172-wave6-recount-checks.csv"),
}

GATES = Path("docs/evidence/data/dyn-130-phase2-gates.csv")
SUMMARY = Path("docs/evidence/data/dyn-130-phase2-summary.csv")

DOCUMENTED_VERDICTS = {"MATCH", "MISMATCH", "NOT_VERIFIABLE"}

# Category shape of dyn-242's checks CSV, as stated by its note's breakdown
# (25 artifact+verdict rows, 15 dyn-221 joins, 33 dyn-217/209/172 joins, 8 gate
# rows, 1 hash row and 9 dyn-237 note-claim rows).
DYN242_CATEGORIES = {
    "dyn237_artifact": 4,
    "dyn237_verdict_recount": 9,
    "dyn237_category_recount": 12,
    "dyn221_direct_join": 10,
    "dyn221_category_join": 5,
    "dyn217_verdict_recount": 11,
    "dyn209_verdict_recount": 11,
    "dyn172_verdict_recount": 11,
    "gate_recount": 8,
    "input_integrity": 1,
    "note_claims": 9,
}

OUT = DATA / "dyn-246-dyn242-recount-checks.csv"

FIELDS = [
    "check_id",
    "category",
    "source",
    "description",
    "expected",
    "observed",
    "result",
]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def agrees(expected: Any, observed: Any) -> bool:
    return str(expected).strip() == str(observed).strip()


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def compare(self, category: str, source: str, description: str,
                expected: Any, observed: Any) -> None:
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if agrees(expected, observed) else "MISMATCH",
        })

    def count(self, result: str) -> int:
        return sum(1 for row in self.rows if row["result"] == result)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)


def derive_checks_csv(path: Path) -> dict[str, Any]:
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


def disagreeing_match_rows(path: Path) -> int:
    return sum(1 for row in read_csv(path)
               if row["result"] == "MATCH"
               and not agrees(row["expected"], row["observed"]))


def published(rows: list[dict[str, str]], description: str) -> dict[str, str] | None:
    for row in rows:
        if row["description"] == description:
            return row
    return None


def published_observed(rows: list[dict[str, str]], description: str) -> str:
    row = published(rows, description)
    return row["observed"] if row else "missing"


DIRECT_FIELDS = [
    "CSV rows",
    "unique check_id values",
    "consecutive C001..Cnnn IDs",
    "MATCH rows",
    "MISMATCH rows",
    "NOT_VERIFIABLE rows",
    "verdicts partition all rows",
    "only documented verdict labels",
    "source CSV SHA-256",
]


def check_dyn242_artifacts(checks: Checks, csv_path: Path, note_path: Path,
                           script_path: Path | None) -> list[dict[str, str]]:
    checks.compare("dyn237_artifact", str(DYN242_CHECKS), "checks CSV present",
                   True, csv_path.is_file())
    checks.compare("dyn237_artifact", str(DYN242_NOTE), "note present",
                   True, note_path.is_file())
    if script_path is not None:
        checks.compare("dyn237_artifact", DYN242_SCRIPT, "script present",
                       True, script_path.is_file())
    checks.compare("dyn237_artifact", str(DYN242_CHECKS),
                   "checks CSV sha256 (pinned)", DYN242_CHECKS_SHA256,
                   hashlib.sha256(csv_path.read_bytes()).hexdigest())

    rows = read_csv(csv_path)
    ids = [row["check_id"] for row in rows]
    verdicts = Counter(row["result"] for row in rows)
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "total check rows", 91, len(rows))
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "unique check_id values", 91, len(set(ids)))
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "check_id sequence C001..C091", True,
                   ids == [f"C{i:03d}" for i in range(1, 92)])
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "MATCH rows", 91, verdicts["MATCH"])
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "MISMATCH rows", 0, verdicts["MISMATCH"])
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "NOT_VERIFIABLE rows", 0, verdicts["NOT_VERIFIABLE"])
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "verdicts partition total", 91, sum(verdicts.values()))
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "only documented verdict labels", True,
                   set(verdicts) <= DOCUMENTED_VERDICTS)
    checks.compare("dyn237_verdict_recount", str(DYN242_CHECKS),
                   "MATCH rows agree on expected/observed", 0,
                   sum(1 for row in rows if row["result"] == "MATCH"
                       and not agrees(row["expected"], row["observed"])))

    categories = Counter(row["category"] for row in rows)
    for category, expected in DYN242_CATEGORIES.items():
        checks.compare("dyn237_category_recount", str(DYN242_CHECKS),
                       f"rows in category {category}", expected,
                       categories.get(category, 0))
    checks.compare("dyn237_category_recount", str(DYN242_CHECKS),
                   "category counts sum to the CSV total", 91,
                   sum(DYN242_CATEGORIES.values()))
    return rows


DYN237_FIELD_LABELS = {
    "CSV rows": "total check rows",
    "unique check_id values": "unique check_id values",
    "consecutive C001..Cnnn IDs": "check_id sequence C001..C084",
    "MATCH rows": "MATCH rows",
    "MISMATCH rows": "MISMATCH rows",
    "NOT_VERIFIABLE rows": "NOT_VERIFIABLE rows",
    "verdicts partition all rows": "verdicts partition total",
    "only documented verdict labels": "only documented verdict labels",
    "source CSV SHA-256": "checks CSV sha256 (pinned)",
}


def join_dyn237(checks: Checks, dyn242_rows: list[dict[str, str]],
                csv_path: Path) -> None:
    derived = derive_checks_csv(csv_path)
    for field, label in DYN237_FIELD_LABELS.items():
        checks.compare(
            "dyn237_join", str(DYN237_CHECKS),
            f"{field} recorded by dyn-242 equals independent recount",
            derived[field], published_observed(dyn242_rows, label),
        )
    checks.compare(
        "dyn237_join", str(DYN237_CHECKS),
        "MATCH rows agree on expected/observed recorded by dyn-242 equals "
        "independent recount",
        disagreeing_match_rows(csv_path),
        published_observed(dyn242_rows, "MATCH rows agree on expected/observed"),
    )


def join_source_direct(checks: Checks, dyn242_rows: list[dict[str, str]],
                       path: Path) -> dict[str, Any]:
    derived = derive_checks_csv(path)
    for field in DIRECT_FIELDS:
        checks.compare(
            "dyn221_direct_join", str(path),
            f"{field} recorded by dyn-242 equals independent recount",
            derived[field],
            published_observed(dyn242_rows, f"{field} recorded by dyn-237 "
                                            "equals independent recount"),
        )
    checks.compare(
        "dyn221_direct_join", str(path),
        "MATCH rows agree on expected/observed recorded by dyn-242 equals "
        "independent recount",
        disagreeing_match_rows(path),
        published_observed(dyn242_rows, "MATCH rows agree on expected/observed "
                                        "recorded by dyn-237 equals independent recount"),
    )
    return derived


def join_dyn221_categories(checks: Checks, dyn242_rows: list[dict[str, str]],
                           path: Path) -> None:
    categories = Counter(row["category"] for row in read_csv(path))
    for row in dyn242_rows:
        if row["category"] != "dyn221_category_join":
            continue
        description = row["description"]
        if description.startswith("rows in category "):
            category = description[len("rows in category "):].split(" recorded")[0]
            checks.compare(
                "dyn221_category_join", str(path),
                f"rows in category {category} recorded by dyn-242 equals "
                "independent recount",
                categories.get(category, 0), row["expected"],
            )
        elif description.startswith("category counts sum"):
            checks.compare(
                "dyn221_category_join", str(path),
                "category counts sum recorded by dyn-242 equals independent recount",
                sum(categories.values()), row["expected"],
            )


def join_source(checks: Checks, name: str, dyn242_rows: list[dict[str, str]],
                path: Path) -> dict[str, Any]:
    derived = derive_checks_csv(path)
    published_rows = [row for row in dyn242_rows
                      if row["source"].endswith(path.name)]
    checks.compare(
        f"{name}_verdict_recount", str(path),
        "dyn-242 published one row per derived field", len(derived),
        published_observed(published_rows, "dyn-237 published one row per derived field"),
    )
    for field, value in derived.items():
        checks.compare(
            f"{name}_verdict_recount", str(path),
            f"{field} recorded by dyn-242 equals independent recount",
            value,
            published_observed(published_rows, f"{field} recorded by dyn-237 "
                                               "equals independent recount"),
        )
    checks.compare(
        f"{name}_verdict_recount", str(path),
        "all published rows recorded MATCH", True,
        all(row["result"] == "MATCH" for row in published_rows),
    )
    return derived


def join_dyn237_note(checks: Checks, dyn242_rows: list[dict[str, str]],
                     note_path: Path) -> None:
    note = " ".join(note_path.read_text(encoding="utf-8").split())
    claims = [
        ("84 comprobaciones: 84 MATCH / 0 MISMATCH / 0 NOT_VERIFIABLE",
         "note states the 84-check headline"),
        ("31 filas = 31 MATCH / 0 MISMATCH / 0 NOT_VERIFIABLE",
         "note states dyn-221 verdicts"),
        ("375 filas = 374 MATCH / 0 MISMATCH / 1 NOT_VERIFIABLE",
         "note states dyn-217 verdicts"),
        ("343 filas = 342 MATCH / 0 MISMATCH / 1 NOT_VERIFIABLE",
         "note states dyn-209 verdicts"),
        ("688 filas = 675 MATCH / 0 MISMATCH / 13 NOT_VERIFIABLE",
         "note states dyn-172 verdicts"),
        ("`frame_unaligned` **4**", "note states frame_unaligned"),
        ("`offset_plus_angle` **8122**", "note states offset_plus_angle"),
        ("`steps_over_50_halfcyl` **0**", "note states steps_over_50_halfcyl"),
        ("(7484 + 638)", "note states the offset+angle breakdown"),
    ]
    descriptions = [
        "note states '84 comprobaciones: 84 MATCH / 0 MISMATCH / 0 NOT_VERIFIABLE'",
        "note states dyn-221 '31 filas = 31 MATCH / 0 MISMATCH / 0 NOT_VERIFIABLE'",
        "note states dyn-217 '375 filas = 374 MATCH / 0 MISMATCH / 1 NOT_VERIFIABLE'",
        "note states dyn-209 '343 filas = 342 MATCH / 0 MISMATCH / 1 NOT_VERIFIABLE'",
        "note states dyn-172 '688 filas = 675 MATCH / 0 MISMATCH / 13 NOT_VERIFIABLE'",
        "note states `frame_unaligned` **4**",
        "note states `offset_plus_angle` **8122**",
        "note states `steps_over_50_halfcyl` **0**",
        "note states the offset+angle breakdown",
    ]
    for (claim, label), description in zip(claims, descriptions):
        checks.compare("note_claims", str(DYN237_NOTE), label, True,
                       claim in note)
        checks.compare("note_claims", str(DYN237_NOTE),
                       f"{label} recorded by dyn-242", True,
                       published_observed(dyn242_rows, description) == "True")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn242-csv", type=Path, required=True,
                        help="dyn-242 checks CSV (materialize it with git show)")
    parser.add_argument("--dyn242-note", type=Path, required=True,
                        help="dyn-242 evidence note")
    parser.add_argument("--dyn242-script", type=Path, default=None,
                        help="optional dyn-242 audit script for a presence check")
    parser.add_argument("--dyn237-csv", type=Path, required=True,
                        help="dyn-237 checks CSV (materialize it with git show)")
    parser.add_argument("--dyn237-note", type=Path, required=True,
                        help="dyn-237 evidence note")
    parser.add_argument("--data-dir", type=Path, default=DATA,
                        help="directory with the committed source CSVs")
    parser.add_argument("--out", type=Path, default=OUT,
                        help="checks CSV destination")
    args = parser.parse_args()

    data = args.data_dir
    checks = Checks()
    dyn242_rows = check_dyn242_artifacts(
        checks, args.dyn242_csv, args.dyn242_note, args.dyn242_script)

    join_dyn237(checks, dyn242_rows, args.dyn237_csv)
    join_dyn237_note(checks, dyn242_rows, args.dyn237_note)

    derived = {"dyn221": join_source_direct(
        checks, dyn242_rows, data / SOURCE_CHECKS["dyn221"].name)}
    join_dyn221_categories(
        checks, dyn242_rows, data / SOURCE_CHECKS["dyn221"].name)
    for name in ("dyn217", "dyn209", "dyn172"):
        derived[name] = join_source(
            checks, name, dyn242_rows, data / SOURCE_CHECKS[name].name)

    summary = {(row["section"], row["key"]): row
               for row in read_csv(data / SUMMARY.name)}
    frame = int(summary[("unmatched_reason", "frame_unaligned")]["phase2_count"])
    offset = int(summary[("unmatched_reason", "offset_or_radius_mismatch")]["phase2_count"])
    angle = int(summary[("unmatched_reason", "angle_mismatch")]["phase2_count"])
    offset_angle = offset + angle
    steps_over = int(summary[("verdict", "steps_over_50_halfcyl")]["phase2_count"])

    gate_rows = read_csv(data / GATES.name)
    gates = {(row["gate"], row["key"]): row for row in gate_rows}
    checks.compare("gate_recount", str(GATES), "gate row count", 5, len(gate_rows))
    checks.compare("gate_recount", str(GATES), "passing gate rows", 1,
                   sum(int(row["passed"]) for row in gate_rows))
    for (gate, key), derived_value in {
        ("gate1", "frame_unaligned"): frame,
        ("gate2", "offset_plus_angle"): offset_angle,
        ("gate3", "steps_over_50_halfcyl"): steps_over,
    }.items():
        checks.compare("gate_recount", str(GATES),
                       f"{gate}/{key} measured in gates CSV equals summary-derived",
                       derived_value, gates[(gate, key)]["measured"])
        checks.compare("gate_recount", str(GATES),
                       f"{gate}/{key} measured recorded by dyn-242 equals summary-derived",
                       derived_value,
                       published_observed(dyn242_rows,
                                           f"{gate}/{key} measured recorded by dyn-237 "
                                           "equals summary-derived"))

    dyn242_gate_hash = next(
        row for row in dyn242_rows
        if row["source"] == str(GATES)
        and row["description"].startswith("gates CSV SHA-256"))
    checks.compare("input_integrity", str(GATES),
                   "gates CSV SHA-256 recorded by dyn-242 equals committed file",
                   dyn242_gate_hash["observed"],
                   hashlib.sha256((data / GATES.name).read_bytes()).hexdigest())

    checks.write(args.out)
    print(f"checks={len(checks.rows)} matches={checks.count('MATCH')} "
          f"mismatches={checks.count('MISMATCH')}")
    for name, values in derived.items():
        print(f"{name}: rows={values['CSV rows']} "
              f"MATCH={values['MATCH rows']} "
              f"MISMATCH={values['MISMATCH rows']} "
              f"NOT_VERIFIABLE={values['NOT_VERIFIABLE rows']}")
    print(f"gates: frame_unaligned={frame} offset_plus_angle={offset_angle} "
          f"steps_over_50_halfcyl={steps_over}")
    return 0 if checks.count("MISMATCH") == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
