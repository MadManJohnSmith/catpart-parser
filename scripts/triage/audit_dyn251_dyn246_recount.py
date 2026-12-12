#!/usr/bin/env python3
"""Independently recount dyn-246's recount of dyn-242.

Every figure is re-derived from the committed check CSVs of dyn-221, dyn-217,
dyn-209 and dyn-172, from dyn-237's checks CSV and from the committed phase-2
summary for the gate headlines. No count is taken from dyn-246's script, note
or aggregates: each value is computed from the source file and only then
joined back to the row dyn-246 published for it and, for source counts, to the
row dyn-242 published before it. dyn-246's artifacts are still unmerged and
are passed in materialized with ``git show``; dyn-242's are now in main.

It only reads committed CSV artifacts; it never opens the runtime corpus, STEP
exports, JSONL files or held-out v2, and it never writes to the dyn-246 or
dyn-242 artifacts.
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

DYN246_CHECKS = Path("docs/evidence/data/dyn-246-dyn242-recount-checks.csv")
DYN246_NOTE = Path("docs/evidence/2026-12-12-dyn-246-dyn242-recount.md")
DYN246_SCRIPT = "audit_dyn246_dyn242_recount.py"
# Pinned from origin/fleet/dyn-246-dyn242-recount @ e17ff4a (PR unmerged).
DYN246_CHECKS_SHA256 = "6fe5cfcfde4117f5bb68859cfe8e1bc1a0c92a55eb594a44fdced546cb8d65ee"

DYN242_CHECKS = Path("docs/evidence/data/dyn-242-dyn237-recount-checks.csv")
# Pinned from origin/main (PR #310, merge 4630eb3).
DYN242_CHECKS_SHA256 = "66c614d0c672dd89cd56b8213903c9bf7bdb68dc9b06e09856fac7eacf5c9097"

DYN237_CHECKS = Path("docs/evidence/data/dyn-237-dyn228-recount-checks.csv")
DYN237_NOTE = Path("docs/evidence/2026-12-12-dyn-237-dyn228-recount.md")
# Pinned from main (PR #303).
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

# Category totals dyn-246's note documents for its own 110 checks.
DYN246_CATEGORY_GROUPS = {
    "artifact+verdicts of dyn-242": (
        ["dyn237_artifact", "dyn237_verdict_recount", "dyn237_category_recount"], 25),
    "join against dyn-237 CSV": (["dyn237_join"], 10),
    "dyn-237 note claims": (["note_claims"], 18),
    "direct join against dyn-221": (
        ["dyn221_direct_join", "dyn221_category_join"], 15),
    "join against dyn-217/dyn-209/dyn-172": (
        ["dyn217_verdict_recount", "dyn209_verdict_recount",
         "dyn172_verdict_recount"], 33),
    "gate rows": (["gate_recount"], 8),
    "gates hash": (["input_integrity"], 1),
}

OUT = DATA / "dyn-251-dyn246-recount-checks.csv"

FIELDS = [
    "check_id",
    "category",
    "source",
    "description",
    "expected",
    "observed",
    "result",
]

BASE_LABELS = {
    "rows": "CSV rows",
    "unique_ids": "unique check_id values",
    "consecutive_ids": "consecutive C001..Cnnn IDs",
    "match": "MATCH rows",
    "mismatch": "MISMATCH rows",
    "not_verifiable": "NOT_VERIFIABLE rows",
    "partition": "verdicts partition all rows",
    "documented_labels": "only documented verdict labels",
    "sha256": "source CSV SHA-256",
    "disagreeing": "MATCH rows agree on expected/observed",
}

DYN242_LABELS = {
    "rows": "total check rows",
    "unique_ids": "unique check_id values",
    "consecutive_ids": "check_id sequence C001..C091",
    "match": "MATCH rows",
    "mismatch": "MISMATCH rows",
    "not_verifiable": "NOT_VERIFIABLE rows",
    "partition": "verdicts partition total",
    "documented_labels": "only documented verdict labels",
    "disagreeing": "MATCH rows agree on expected/observed",
}

DYN237_LABELS = {
    "rows": "total check rows",
    "unique_ids": "unique check_id values",
    "consecutive_ids": "check_id sequence C001..C084",
    "match": "MATCH rows",
    "mismatch": "MISMATCH rows",
    "not_verifiable": "NOT_VERIFIABLE rows",
    "partition": "verdicts partition total",
    "documented_labels": "only documented verdict labels",
    "sha256": "checks CSV sha256 (pinned)",
    "disagreeing": "MATCH rows agree on expected/observed",
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def agrees(expected: Any, observed: Any) -> bool:
    return str(expected).strip() == str(observed).strip()


def row_with(rows: list[dict[str, str]], description: str) -> dict[str, str] | None:
    for row in rows:
        if row["description"] == description:
            return row
    return None


def observed_of(rows: list[dict[str, str]], description: str) -> str:
    row = row_with(rows, description)
    return row["observed"] if row else "missing"


def rows_from(rows: list[dict[str, str]], path: Path) -> list[dict[str, str]]:
    return [row for row in rows if Path(row["source"]).name == path.name]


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


def recount(path: Path) -> dict[str, Any]:
    """Recount one checks CSV from its own rows, without any outside count."""
    raw = path.read_bytes()
    rows = read_csv(path)
    ids = [row["check_id"] for row in rows]
    verdicts = Counter(row["result"] for row in rows)
    return {
        "rows": len(rows),
        "unique_ids": len(set(ids)),
        "consecutive_ids": ids == [f"C{i:03d}" for i in range(1, len(rows) + 1)],
        "match": verdicts["MATCH"],
        "mismatch": verdicts["MISMATCH"],
        "not_verifiable": verdicts["NOT_VERIFIABLE"],
        "partition": sum(verdicts.values()),
        "documented_labels": set(verdicts) <= DOCUMENTED_VERDICTS,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "disagreeing": sum(1 for row in rows
                          if row["result"] == "MATCH"
                          and not agrees(row["expected"], row["observed"])),
    }


def check_dyn246_artifacts(checks: Checks, csv_path: Path, note_path: Path,
                           script_path: Path | None) -> list[dict[str, str]]:
    checks.compare("dyn246_artifact", str(DYN246_CHECKS), "checks CSV present",
                   True, csv_path.is_file())
    checks.compare("dyn246_artifact", str(DYN246_NOTE), "note present",
                   True, note_path.is_file())
    if script_path is not None:
        checks.compare("dyn246_artifact", DYN246_SCRIPT, "script present",
                       True, script_path.is_file())
    checks.compare("dyn246_artifact", str(DYN246_CHECKS),
                   "checks CSV sha256 (pinned)", DYN246_CHECKS_SHA256,
                   hashlib.sha256(csv_path.read_bytes()).hexdigest())

    derived = recount(csv_path)
    rows = read_csv(csv_path)
    structural = [
        ("unique check_id values equal row count", derived["rows"],
         derived["unique_ids"]),
        ("check_id sequence is C001..Cnnn", True, derived["consecutive_ids"]),
        ("verdicts partition all rows", derived["rows"], derived["partition"]),
        ("MATCH + MISMATCH + NOT_VERIFIABLE equal row count", derived["rows"],
         derived["match"] + derived["mismatch"] + derived["not_verifiable"]),
        ("MATCH rows equal row count (no MISMATCH)", derived["rows"],
         derived["match"]),
        ("MISMATCH rows", 0, derived["mismatch"]),
        ("NOT_VERIFIABLE rows", 0, derived["not_verifiable"]),
        ("only documented verdict labels", True, derived["documented_labels"]),
        ("MATCH rows agree on expected/observed", 0, derived["disagreeing"]),
    ]
    for label, expected, observed in structural:
        checks.compare("dyn246_structure", str(DYN246_CHECKS), label,
                       expected, observed)

    categories = Counter(row["category"] for row in rows)
    checks.compare("dyn246_category", str(DYN246_CHECKS),
                   "every category row is MATCH", True,
                   all(row["result"] == "MATCH" for row in rows))
    for name, (members, expected) in DYN246_CATEGORY_GROUPS.items():
        checks.compare("dyn246_category", str(DYN246_CHECKS),
                       f"rows in group {name}", expected,
                       sum(categories.get(member, 0) for member in members))
    checks.compare("dyn246_category", str(DYN246_CHECKS),
                   "documented groups sum to the CSV total", derived["rows"],
                   sum(expected for _, expected in DYN246_CATEGORY_GROUPS.values()))
    return rows


def join_value(checks: Checks, category: str, source: str,
               label: str, derived: Any, dyn246_rows: list[dict[str, str]],
               dyn242_rows: list[dict[str, str]] | None = None,
               dyn242_label: str | None = None) -> None:
    description = f"{label} recorded by dyn-242 equals independent recount"
    row = row_with(dyn246_rows, description)
    checks.compare(category, source,
                   f"{label}: dyn-246 expected equals independent recount",
                   derived, row["expected"] if row else "missing")
    checks.compare(category, source,
                   f"{label}: dyn-246 observed equals independent recount",
                   derived, row["observed"] if row else "missing")
    if dyn242_rows is not None:
        checks.compare(
            category, source,
            f"{label}: dyn-242 observed equals independent recount", derived,
            observed_of(dyn242_rows,
                        dyn242_label or f"{label} recorded by dyn-237 equals independent recount"))


def join_source(checks: Checks, name: str, dyn246_rows: list[dict[str, str]],
                dyn242_rows: list[dict[str, str]], path: Path) -> dict[str, Any]:
    derived = recount(path)
    rows246 = rows_from(dyn246_rows, path)
    rows242 = rows_from(dyn242_rows, path)
    for key, label in BASE_LABELS.items():
        if row_with(rows246, f"{label} recorded by dyn-242 equals independent recount") is None:
            continue
        join_value(checks, f"{name}_join", str(path), label, derived[key],
                   rows246, rows242)
    return derived


def join_dyn221_categories(checks: Checks, dyn246_rows: list[dict[str, str]],
                           dyn242_rows: list[dict[str, str]], path: Path) -> None:
    categories = Counter(row["category"] for row in read_csv(path))
    for row in rows_from(dyn246_rows, path):
        if row["category"] != "dyn221_category_join":
            continue
        description = row["description"]
        if description.startswith("rows in category "):
            category = description[len("rows in category "):].split(" recorded")[0]
            derived = categories.get(category, 0)
        elif description.startswith("category counts sum"):
            derived = sum(categories.values())
        else:
            continue
        checks.compare("dyn221_category_join", str(path),
                       f"{description}: dyn-246 expected equals independent recount",
                       derived, row["expected"])
        checks.compare("dyn221_category_join", str(path),
                       f"{description}: dyn-246 observed equals independent recount",
                       derived, row["observed"])
        checks.compare(
            "dyn221_category_join", str(path),
            f"{description}: dyn-242 observed equals independent recount",
            derived, observed_of(dyn242_rows,
                                 description.replace("dyn-242", "dyn-237")))


def join_published_controls(checks: Checks, name: str,
                            dyn246_rows: list[dict[str, str]],
                            dyn242_rows: list[dict[str, str]],
                            path: Path, field_count: int) -> None:
    rows246 = rows_from(dyn246_rows, path)
    rows242 = rows_from(dyn242_rows, path)
    checks.compare(f"{name}_join", str(path),
                   "dyn-246 expected field count equals independent recount",
                   field_count,
                   (row_with(rows246, "dyn-242 published one row per derived field")
                    or {}).get("expected", "missing"))
    checks.compare(f"{name}_join", str(path),
                   "dyn-246 all published rows MATCH equals independent recount",
                   all(row["result"] == "MATCH" for row in rows242),
                   (row_with(rows246, "all published rows recorded MATCH")
                    or {}).get("observed", "missing"))


def join_dyn242(checks: Checks, dyn246_rows: list[dict[str, str]],
                path: Path) -> dict[str, Any]:
    derived = recount(path)
    for key, label in DYN242_LABELS.items():
        row = row_with(dyn246_rows, label)
        checks.compare("dyn242_recount", str(path),
                       f"{label}: dyn-246 expected equals independent recount",
                       derived[key], row["expected"] if row else "missing")
        checks.compare("dyn242_recount", str(path),
                       f"{label}: dyn-246 observed equals independent recount",
                       derived[key], row["observed"] if row else "missing")

    categories = Counter(row["category"] for row in read_csv(path))
    for row in dyn246_rows:
        if row["category"] != "dyn237_category_recount":
            continue
        description = row["description"]
        if description.startswith("rows in category "):
            category = description[len("rows in category "):]
            derived_value = categories.get(category, 0)
        elif description.startswith("category counts sum"):
            derived_value = sum(categories.values())
        else:
            continue
        checks.compare("dyn242_category_recount", str(path),
                       f"{description}: dyn-246 expected equals independent recount",
                       derived_value, row["expected"])
    return derived


def observed_for_claim(rows: list[dict[str, str]], claim: str,
                       label: str) -> str:
    for row in rows:
        if claim in row["description"]:
            return row["observed"]
    for row in rows:
        if row["description"] == f"note states {label}":
            return row["observed"]
    return "missing"


def join_note_claims(checks: Checks, dyn246_rows: list[dict[str, str]],
                     dyn242_rows: list[dict[str, str]], note_path: Path,
                     claims: list[tuple[str, str]]) -> None:
    note = " ".join(note_path.read_text(encoding="utf-8").split())
    for claim, label in claims:
        present = claim in note
        row = row_with(dyn246_rows, f"note states {label}")
        checks.compare("dyn237_note_claims", str(DYN237_NOTE),
                       f"{label}: dyn-246 expected equals independent recount",
                       present, row["expected"] if row else "missing")
        checks.compare("dyn237_note_claims", str(DYN237_NOTE),
                       f"{label}: dyn-246 observed equals independent recount",
                       present, row["observed"] if row else "missing")
        checks.compare("dyn237_note_claims", str(DYN237_NOTE),
                       f"{label}: dyn-242 observed equals independent recount",
                       present, observed_for_claim(dyn242_rows, claim, label))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn246-csv", type=Path, required=True,
                        help="dyn-246 checks CSV (materialize it with git show)")
    parser.add_argument("--dyn246-note", type=Path, required=True,
                        help="dyn-246 evidence note")
    parser.add_argument("--dyn246-script", type=Path, default=None,
                        help="optional dyn-246 audit script for a presence check")
    parser.add_argument("--dyn242-csv", type=Path, required=True,
                        help="dyn-242 checks CSV (committed in main)")
    parser.add_argument("--dyn237-csv", type=Path, required=True,
                        help="dyn-237 checks CSV")
    parser.add_argument("--dyn237-note", type=Path, required=True,
                        help="dyn-237 evidence note")
    parser.add_argument("--data-dir", type=Path, default=DATA,
                        help="directory with the committed source CSVs")
    parser.add_argument("--out", type=Path, default=OUT,
                        help="checks CSV destination")
    args = parser.parse_args()

    data = args.data_dir
    checks = Checks()
    dyn246_rows = check_dyn246_artifacts(
        checks, args.dyn246_csv, args.dyn246_note, args.dyn246_script)
    dyn242_rows = read_csv(args.dyn242_csv)

    join_dyn242(checks, dyn246_rows, args.dyn242_csv)

    dyn237 = recount(args.dyn237_csv)
    dyn237_rows242 = rows_from(dyn242_rows, DYN237_CHECKS)
    for key, label in BASE_LABELS.items():
        join_value(checks, "dyn237_join", str(DYN237_CHECKS), label,
                   dyn237[key], rows_from(dyn246_rows, DYN237_CHECKS),
                   dyn237_rows242, DYN237_LABELS[key])

    derived = {"dyn221": join_source(
        checks, "dyn221", dyn246_rows, dyn242_rows, data / SOURCE_CHECKS["dyn221"].name)}
    join_dyn221_categories(checks, dyn246_rows, dyn242_rows,
                           data / SOURCE_CHECKS["dyn221"].name)
    for name in ("dyn217", "dyn209", "dyn172"):
        path = data / SOURCE_CHECKS[name].name
        derived[name] = join_source(checks, name, dyn246_rows, dyn242_rows, path)
        join_published_controls(checks, name, dyn246_rows, dyn242_rows, path,
                                len(BASE_LABELS) - 1)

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
    for (gate, key), value in {
        ("gate1", "frame_unaligned"): frame,
        ("gate2", "offset_plus_angle"): offset_angle,
        ("gate3", "steps_over_50_halfcyl"): steps_over,
    }.items():
        checks.compare("gate_recount", str(GATES),
                       f"{gate}/{key} measured in gates CSV equals summary-derived",
                       value, gates[(gate, key)]["measured"])
        for phrase in (
            f"{gate}/{key} measured in gates CSV equals summary-derived",
            f"{gate}/{key} measured recorded by dyn-242 equals summary-derived",
        ):
            row = row_with(dyn246_rows, phrase)
            checks.compare("gate_recount", str(GATES),
                           f"{phrase}: dyn-246 expected", value,
                           row["expected"] if row else "missing")
            checks.compare("gate_recount", str(GATES),
                           f"{phrase}: dyn-246 observed", value,
                           row["observed"] if row else "missing")

    checks.compare("input_integrity", str(DYN237_CHECKS),
                   "dyn-237 checks CSV SHA-256 equals pinned", DYN237_CHECKS_SHA256,
                   dyn237["sha256"])
    checks.compare("input_integrity", str(DYN242_CHECKS),
                   "dyn-242 checks CSV SHA-256 equals pinned", DYN242_CHECKS_SHA256,
                   recount(args.dyn242_csv)["sha256"])
    gate_hash_row = row_with(dyn246_rows, "gates CSV SHA-256 recorded by dyn-242 equals committed file")
    checks.compare("input_integrity", str(GATES),
                   "gates CSV SHA-256 recorded by dyn-246 equals committed file",
                   (gate_hash_row or {}).get("observed", "missing"),
                   hashlib.sha256((data / GATES.name).read_bytes()).hexdigest())

    dyn246 = recount(args.dyn246_csv)
    dyn242 = recount(args.dyn242_csv)
    note_claims = [
        ("the dyn-246 headline",
         f"{dyn246['rows']} comprobaciones: {dyn246['match']} MATCH / "
         f"{dyn246['mismatch']} MISMATCH / {dyn246['not_verifiable']} NOT_VERIFIABLE"),
        ("dyn-242 verdicts",
         f"{dyn242['rows']} filas: {dyn242['match']}/{dyn242['match']} MATCH / "
         f"{dyn242['mismatch']} MISMATCH / {dyn242['not_verifiable']} NOT_VERIFIABLE"),
        ("dyn-221 verdicts",
         f"{derived['dyn221']['rows']} filas = {derived['dyn221']['match']} MATCH / "
         f"{derived['dyn221']['mismatch']} MISMATCH / {derived['dyn221']['not_verifiable']} NOT_VERIFIABLE"),
        ("dyn-217 verdicts",
         f"{derived['dyn217']['rows']} filas = {derived['dyn217']['match']} MATCH / "
         f"{derived['dyn217']['mismatch']} MISMATCH / {derived['dyn217']['not_verifiable']} NOT_VERIFIABLE"),
        ("dyn-209 verdicts",
         f"{derived['dyn209']['rows']} filas = {derived['dyn209']['match']} MATCH / "
         f"{derived['dyn209']['mismatch']} MISMATCH / {derived['dyn209']['not_verifiable']} NOT_VERIFIABLE"),
        ("dyn-172 verdicts",
         f"{derived['dyn172']['rows']} filas = {derived['dyn172']['match']} MATCH / "
         f"{derived['dyn172']['mismatch']} MISMATCH / {derived['dyn172']['not_verifiable']} NOT_VERIFIABLE"),
        ("frame_unaligned", f"`frame_unaligned` **{frame}**"),
        ("offset_plus_angle", f"`offset_plus_angle` **{offset_angle}**"),
        ("the offset+angle breakdown", f"({offset} + {angle})"),
        ("steps_over_50_halfcyl", f"`steps_over_50_halfcyl` **{steps_over}**"),
        ("the dyn-237 headline",
         f"{dyn237['rows']} filas: {dyn237['match']}/{dyn237['match']} MATCH / 0 MISMATCH / 0 NOT_VERIFIABLE"),
        ("the dyn-237 hash", f"`{dyn237['sha256'][:8]}…`"),
    ]
    dyn246_note = " ".join(args.dyn246_note.read_text(encoding="utf-8").split())
    for label, claim in note_claims:
        checks.compare("dyn246_note_claims", str(DYN246_NOTE),
                       f"note states {label}", True, claim in dyn246_note)

    dyn237_note_claims = [
        (f"{dyn237['rows']} comprobaciones: {dyn237['match']} MATCH / "
         f"{dyn237['mismatch']} MISMATCH / {dyn237['not_verifiable']} NOT_VERIFIABLE",
         "the 84-check headline"),
        (f"{derived['dyn221']['rows']} filas = {derived['dyn221']['match']} MATCH / "
         f"{derived['dyn221']['mismatch']} MISMATCH / {derived['dyn221']['not_verifiable']} NOT_VERIFIABLE",
         "dyn-221 verdicts"),
        (f"{derived['dyn217']['rows']} filas = {derived['dyn217']['match']} MATCH / "
         f"{derived['dyn217']['mismatch']} MISMATCH / {derived['dyn217']['not_verifiable']} NOT_VERIFIABLE",
         "dyn-217 verdicts"),
        (f"{derived['dyn209']['rows']} filas = {derived['dyn209']['match']} MATCH / "
         f"{derived['dyn209']['mismatch']} MISMATCH / {derived['dyn209']['not_verifiable']} NOT_VERIFIABLE",
         "dyn-209 verdicts"),
        (f"{derived['dyn172']['rows']} filas = {derived['dyn172']['match']} MATCH / "
         f"{derived['dyn172']['mismatch']} MISMATCH / {derived['dyn172']['not_verifiable']} NOT_VERIFIABLE",
         "dyn-172 verdicts"),
        (f"`frame_unaligned` **{frame}**", "frame_unaligned"),
        (f"`offset_plus_angle` **{offset_angle}**", "offset_plus_angle"),
        (f"`steps_over_50_halfcyl` **{steps_over}**", "steps_over_50_halfcyl"),
        (f"({offset} + {angle})", "the offset+angle breakdown"),
    ]
    join_note_claims(checks, dyn246_rows, dyn242_rows, args.dyn237_note,
                     dyn237_note_claims)

    checks.write(args.out)
    print(f"checks={len(checks.rows)} matches={checks.count('MATCH')} "
          f"mismatches={checks.count('MISMATCH')}")
    for name, values in derived.items():
        print(f"{name}: rows={values['rows']} "
              f"MATCH={values['match']} "
              f"MISMATCH={values['mismatch']} "
              f"NOT_VERIFIABLE={values['not_verifiable']}")
    print(f"gates: frame_unaligned={frame} offset_plus_angle={offset_angle} "
          f"steps_over_50_halfcyl={steps_over}")
    return 0 if checks.count("MISMATCH") == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
