#!/usr/bin/env python3
"""Independently recount dyn-209's recount of dyn-172's wave-6 audit.

This meta-recount reads the dyn-209 and dyn-172 recount artifacts from
checkouts of their branches plus the committed aggregate CSVs from this tree.
It re-derives every verdict tally, the phase-2 gates and the aggregate
equality with wave 6 straight from the source CSVs, and joins the results
back to the rows dyn-209 published.

It never opens the runtime corpus, STEP exports, JSONL files or held-out v2,
and it never writes to the dyn-172, dyn-209, wave-6 or dyn-130 artifacts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DYN209_CHECKS = Path("docs/evidence/data/dyn-209-dyn172-recount-checks.csv")
DYN209_NOTE = Path("docs/evidence/2026-12-12-dyn-209-dyn172-recount.md")
DYN209_SCRIPT = Path("scripts/triage/audit_dyn209_dyn172_recount.py")
DYN209_CHECKS_SHA256 = "6d331aa94ad2ce424ea9b8e44d25a4428d7875393bd3e64855fe2f89fc20dc20"

DYN172_CHECKS = Path("docs/evidence/data/dyn-172-wave6-recount-checks.csv")
DYN172_NOTE = Path("docs/evidence/2026-12-12-dyn-172-wave6-recount.md")
DYN172_SCRIPT = Path("scripts/triage/audit_dyn172_wave6_recount.py")
DYN172_CHECKS_SHA256 = "5f129857abce404a2eb012ef422c82ee6331dd832c6fef784b96b9919a9d3367"

OUT = DATA / "dyn-217-dyn209-recount-checks.csv"

# dyn-172 pinned these ten aggregate CSVs; re-checking them proves the inputs
# have not moved since that recount.
SOURCE_HASHES = {
    "issue83-wave6-per-step.csv": "e5540d96ec535afdebfe50b799e0637e55b049f16392146d15372ac1aa6ab15e",
    "issue83-wave6-summary.csv": "5d4d997f622e3a4798b6a1866d0d021042292a890498382ce95bf8bc4f0d6be5",
    "dyn-130-phase2-per-step.csv": "716f5563579cccf94447ae0f87a2c529319efb3ea43e1019f7838e6a4beae2d6",
    "dyn-130-phase2-summary.csv": "81ba89afe41e5ab7b2f975325f4387855ffdfc2193330ebc0eb8ee3f656cf95e",
    "dyn-130-phase2-gates.csv": "dd8a682be7c57e2b68c164ddaf38182d6ccfce8001b4b4c238141ccb6fbfb733",
    "dyn-130-ceiling.csv": "308cbbfd2450011c4f5da58721e0ebc2c88a078fb3a7dc9a04152c34a4c2eb93",
    "dyn-130-paired-population.csv": "f72cc1d0e75fc083e180b9dbac79ff1d357ec5618d91dfd0b79e9176239ff3d2",
    "dyn-130-mismatch-taxonomy.csv": "a05899ebf4c92d6b05496a0a842e63154c36e9c0966406ea3408699b81bdbd6f",
    "dyn-130-pose-keying.csv": "ecc9eedb139be7c073770830138507fbfb50886a692901551360adb7d2a9dd32",
    "dyn-130-placement-evidence.csv": "99904e1c24b3149e3dd4867812bca5a00c9daf6e192f19926a6fcac5e066adb9",
}

# Shared per-STEP result columns: phase-2 field -> wave-6 field.
SHARED_STEP_FIELDS = {
    "oracle_solids": "oracle_solids",
    "oracle_faces_total": "oracle_faces_total",
    "faces_matched_strict": "faces_matched_strict",
    "faces_matched_halfcyl": "faces_matched_halfcyl",
    "pct_faces_halfcyl": "pct_faces_halfcyl",
    "issue83_step_halfcyl": "issue83_step_halfcyl",
    "solids_paired": "solids_paired",
    "parts_total": "parts_total",
    "parts_exported": "parts_exported",
    "parts_failed": "parts_failed",
}

# Category -> count claimed by the dyn-209 note's prose.
DYN209_NOTE_CATEGORIES = {
    "per_step_parity": 99,
    "summary_parity": 160,
    "gate_recount": 22,
    "dyn172_gate_join": 13,
    "dyn172_artifact": 12,
    "input_integrity": 12,
    "dyn172_verdict_recount": 7,
    "note_claims": 6,
    "aggregate_recount": 5,
    "gate_headline": 3,
    "byte_parity": 3,
    "population": 1,
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def as_decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def agrees(expected: Any, observed: Any) -> bool:
    left, right = as_decimal(expected), as_decimal(observed)
    if left is not None and right is not None:
        return left == right
    return str(expected).strip() == str(observed).strip()


def keyed(rows: Iterable[dict[str, str]], *columns: str) -> dict[tuple[str, ...], dict[str, str]]:
    return {tuple(row[column] for column in columns): row for row in rows}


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

    def declare_unverifiable(self, category: str, source: str, description: str,
                             claim: Any, limitation: str) -> None:
        self.checks.append(Check(
            f"C{len(self.checks) + 1:03d}", category, source, description,
            str(claim), limitation, "NOT_VERIFIABLE",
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


def check_artifact_set(checks: CheckList, root: Path, prefix: str,
                       paths: dict[str, Path], checks_path: Path,
                       checks_sha256: str) -> list[dict[str, str]]:
    for label, relative in paths.items():
        checks.compare(f"{prefix}_artifact", str(relative), f"{label} present",
                       True, (root / relative).is_file())
    if not (root / checks_path).is_file():
        raise SystemExit(f"{prefix} checks CSV not found under {root}; "
                         f"pass --{prefix}-root pointing at its branch checkout")
    raw = (root / checks_path).read_bytes()
    checks.compare(f"{prefix}_artifact", str(checks_path),
                   "checks CSV sha256 (pinned)", checks_sha256,
                   hashlib.sha256(raw).hexdigest())
    return read_csv(root / checks_path)


def check_verdicts(checks: CheckList, prefix: str, source: str,
                   rows: list[dict[str, str]], total: int,
                   expected_match: int, expected_unverifiable: int) -> Counter:
    verdicts = Counter(row["result"] for row in rows)
    ids = [row["check_id"] for row in rows]
    checks.compare(f"{prefix}_verdict_recount", source, "total check rows", total, len(rows))
    checks.compare(f"{prefix}_verdict_recount", source, "unique check_id values",
                   total, len(set(ids)))
    checks.compare(f"{prefix}_verdict_recount", source,
                   f"check_id sequence C001..C{total:03d}", True,
                   ids == [f"C{i:03d}" for i in range(1, total + 1)])
    checks.compare(f"{prefix}_verdict_recount", source, "MATCH rows",
                   expected_match, verdicts["MATCH"])
    checks.compare(f"{prefix}_verdict_recount", source, "MISMATCH rows", 0, verdicts["MISMATCH"])
    checks.compare(f"{prefix}_verdict_recount", source, "NOT_VERIFIABLE rows",
                   expected_unverifiable, verdicts["NOT_VERIFIABLE"])
    checks.compare(f"{prefix}_verdict_recount", source, "verdicts partition total",
                   total, sum(verdicts.values()))
    checks.compare(f"{prefix}_verdict_recount", source,
                   "only MATCH/NOT_VERIFIABLE verdicts", True,
                   set(verdicts) == {"MATCH", "NOT_VERIFIABLE"})
    checks.compare(f"{prefix}_verdict_recount", source,
                   "NOT_VERIFIABLE rows carry a limitation", True,
                   all(row["observed"].strip() for row in rows
                       if row["result"] == "NOT_VERIFIABLE"))
    disagreeing = [row["check_id"] for row in rows
                   if row["result"] == "MATCH"
                   and not agrees(row["expected"], row["observed"])]
    checks.compare(f"{prefix}_verdict_recount", source,
                   "MATCH rows agree on expected/observed", 0, len(disagreeing))
    return verdicts


def recount_dyn209(checks: CheckList, root: Path) -> list[dict[str, str]]:
    rows = check_artifact_set(
        checks, root, "dyn209",
        {"checks CSV": DYN209_CHECKS, "note": DYN209_NOTE, "script": DYN209_SCRIPT},
        DYN209_CHECKS, DYN209_CHECKS_SHA256,
    )
    source = str(DYN209_CHECKS)
    check_verdicts(checks, "dyn209", source, rows, 343, 342, 1)

    unverifiable = Counter(row["category"] for row in rows
                           if row["result"] == "NOT_VERIFIABLE")
    checks.compare("dyn209_verdict_recount", source,
                   "NOT_VERIFIABLE rows in byte_parity", 1,
                   unverifiable.get("byte_parity", 0))

    categories = Counter(row["category"] for row in rows)
    for category, expected in DYN209_NOTE_CATEGORIES.items():
        checks.compare("dyn209_category_recount", source,
                       f"rows in category {category}", expected,
                       categories.get(category, 0))
    checks.compare("dyn209_category_recount", source,
                   "note category counts sum to the CSV total", 343,
                   sum(DYN209_NOTE_CATEGORIES.values()))
    checks.compare("dyn209_category_recount", source,
                   "CSV categories are exactly the note's set", True,
                   set(categories) == set(DYN209_NOTE_CATEGORIES))
    return rows


def recount_dyn172(checks: CheckList, root: Path) -> list[dict[str, str]]:
    rows = check_artifact_set(
        checks, root, "dyn172",
        {"checks CSV": DYN172_CHECKS, "note": DYN172_NOTE, "script": DYN172_SCRIPT},
        DYN172_CHECKS, DYN172_CHECKS_SHA256,
    )
    source = str(DYN172_CHECKS)
    check_verdicts(checks, "dyn172", source, rows, 688, 675, 13)

    unverifiable = Counter(row["category"] for row in rows
                           if row["result"] == "NOT_VERIFIABLE")
    for category, expected in {
        "runtime_measurement": 9, "byte_parity": 1, "provenance": 1,
        "test_claim": 1, "configuration": 1,
    }.items():
        checks.compare("dyn172_verdict_recount", source,
                       f"NOT_VERIFIABLE rows in {category}", expected,
                       unverifiable.get(category, 0))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn209-root", type=Path, default=ROOT,
                        help="checkout containing the dyn-209 artifacts")
    parser.add_argument("--dyn172-root", type=Path, default=ROOT,
                        help="checkout containing the dyn-172 artifacts")
    parser.add_argument("--data-dir", type=Path, default=DATA,
                        help="directory with the committed aggregate CSVs")
    parser.add_argument("--out", type=Path, default=OUT,
                        help="checks CSV destination")
    args = parser.parse_args()

    data = args.data_dir
    dyn209_root = args.dyn209_root.resolve()
    dyn172_root = args.dyn172_root.resolve()
    checks = CheckList()

    dyn209_rows = recount_dyn209(checks, dyn209_root)
    dyn172_rows = recount_dyn172(checks, dyn172_root)

    for name, expected_hash in SOURCE_HASHES.items():
        checks.compare("input_integrity", name, "committed input sha256",
                       expected_hash,
                       hashlib.sha256((data / name).read_bytes()).hexdigest())

    dyn209_integrity = [row for row in dyn209_rows if row["category"] == "input_integrity"]
    checks.compare("input_integrity", str(DYN209_CHECKS),
                   "dyn-209 input_integrity rows", 12, len(dyn209_integrity))
    checks.compare("input_integrity", str(DYN209_CHECKS),
                   "dyn-209 input_integrity rows all MATCH", True,
                   all(row["result"] == "MATCH" for row in dyn209_integrity))
    dyn172_integrity = [row for row in dyn172_rows if row["category"] == "input_integrity"]
    checks.compare("input_integrity", str(DYN172_CHECKS),
                   "dyn-172 input_integrity rows", 10, len(dyn172_integrity))
    checks.compare("input_integrity", str(DYN172_CHECKS),
                   "dyn-172 input_integrity rows all MATCH", True,
                   all(row["result"] == "MATCH" for row in dyn172_integrity))

    wave_step = read_csv(data / "issue83-wave6-per-step.csv")
    wave_summary_rows = read_csv(data / "issue83-wave6-summary.csv")
    phase_step = read_csv(data / "dyn-130-phase2-per-step.csv")
    phase_summary_rows = read_csv(data / "dyn-130-phase2-summary.csv")
    gate_rows = read_csv(data / "dyn-130-phase2-gates.csv")
    ceiling = {row["metric"]: row for row in read_csv(data / "dyn-130-ceiling.csv")}

    wave_steps = keyed(wave_step, "step_file")
    phase_steps = keyed(phase_step, "step_file")
    wave_summary = keyed(wave_summary_rows, "section", "key")
    phase_summary = keyed(phase_summary_rows, "section", "key")

    checks.compare("population", "wave6 + phase2 per-step CSVs",
                   "same nine STEP keys", 9,
                   len(wave_steps) if set(wave_steps) == set(phase_steps)
                   else f"wave6={len(wave_steps)} phase2={len(phase_steps)} keys_differ")

    for step in sorted(set(wave_steps) & set(phase_steps)):
        phase, wave = phase_steps[step], wave_steps[step]
        for phase_field, wave_field in SHARED_STEP_FIELDS.items():
            checks.compare("per_step_parity",
                           "dyn-130-phase2-per-step.csv; issue83-wave6-per-step.csv",
                           f"{step} {phase_field} equals wave-6 {wave_field}",
                           wave[wave_field], phase[phase_field])
        checks.compare("per_step_parity",
                       "dyn-130-phase2-per-step.csv; issue83-wave6-per-step.csv",
                       f"{step} stored wave6_faces_matched_halfcyl",
                       wave["faces_matched_halfcyl"],
                       phase["wave6_faces_matched_halfcyl"])

    for key in sorted(set(phase_summary) | set(wave_summary)):
        phase, wave = phase_summary.get(key), wave_summary.get(key)
        label = f"{key[0]}/{key[1]}"
        source = "dyn-130-phase2-summary.csv; issue83-wave6-summary.csv"
        checks.compare("summary_parity", source,
                       f"{label} phase2_count equals wave6_count",
                       int(wave["wave6_count"]) if wave else 0,
                       int(phase["phase2_count"]) if phase else 0)
        checks.compare("summary_parity", source,
                       f"{label} phase2_fraction equals wave6_fraction",
                       wave["wave6_fraction"] if wave else "",
                       phase["phase2_fraction"] if phase else "")

    oracle_total = sum(int(row["oracle_faces_total"]) for row in phase_step)
    strict_total = sum(int(row["faces_matched_strict"]) for row in phase_step)
    halfcyl_total = sum(int(row["faces_matched_halfcyl"]) for row in phase_step)
    steps_over = sum(1 for row in phase_step
                     if 2 * int(row["faces_matched_halfcyl"]) > int(row["oracle_faces_total"]))
    halfcyl_fraction = Decimal(halfcyl_total) / Decimal(oracle_total)
    checks.compare("aggregate_recount", "dyn-130-phase2-per-step.csv",
                   "oracle faces total", 442668, oracle_total)
    checks.compare("aggregate_recount", "dyn-130-phase2-per-step.csv",
                   "strict matched faces total", 14019, strict_total)
    checks.compare("aggregate_recount", "dyn-130-phase2-per-step.csv",
                   "half-cylinder matched faces total", 14098, halfcyl_total)
    checks.compare("aggregate_recount", "dyn-130-phase2-per-step.csv",
                   "STEPs over 50% half-cylinder", 0, steps_over)
    checks.compare("aggregate_recount",
                   "dyn-130-phase2-per-step.csv; dyn-130-ceiling.csv",
                   "half-cylinder matched fraction",
                   ceiling["matched_faces"]["fraction"], f"{halfcyl_fraction:.11f}")

    reason = {(row["section"], row["key"]): int(row["phase2_count"])
              for row in phase_summary_rows}
    wave_reason = {(row["section"], row["key"]): int(row["wave6_count"])
                   for row in wave_summary_rows}
    dyn26_reason = {(row["section"], row["key"]): int(row["dyn26_count"])
                    for row in phase_summary_rows}
    frame = reason[("unmatched_reason", "frame_unaligned")]
    offset_angle = (reason[("unmatched_reason", "offset_or_radius_mismatch")]
                    + reason[("unmatched_reason", "angle_mismatch")])
    wave_offset_angle = (wave_reason[("unmatched_reason", "offset_or_radius_mismatch")]
                         + wave_reason[("unmatched_reason", "angle_mismatch")])
    dyn26_offset_angle = (dyn26_reason[("unmatched_reason", "offset_or_radius_mismatch")]
                          + dyn26_reason[("unmatched_reason", "angle_mismatch")])
    summary_steps_over = reason[("verdict", "steps_over_50_halfcyl")]
    steps_losing = sum(1 for row in phase_step if int(row["delta_vs_wave6"]) < 0)

    derived_gates = {
        ("gate1", "frame_unaligned"): {
            "measured": frame, "target": 0, "baseline": frame,
            "passed": int(frame == 0)},
        ("gate1", "steps_losing_matched_faces"): {
            "measured": steps_losing, "target": 0, "baseline": 0,
            "passed": int(steps_losing == 0)},
        ("gate2", "offset_plus_angle"): {
            "measured": offset_angle, "target": wave_offset_angle // 2,
            "baseline": dyn26_offset_angle,
            "passed": int(offset_angle <= wave_offset_angle // 2)},
        ("gate2", "offset_plus_angle_vs_floor"): {
            "measured": offset_angle, "target": dyn26_offset_angle,
            "baseline": dyn26_offset_angle,
            "passed": int(offset_angle <= dyn26_offset_angle)},
        ("gate3", "steps_over_50_halfcyl"): {
            "measured": summary_steps_over, "target": 5, "baseline": 0,
            "passed": int(summary_steps_over >= 5)},
    }
    gate_map = {(row["gate"], row["key"]): row for row in gate_rows}
    checks.compare("gate_recount", "dyn-130-phase2-gates.csv",
                   "gate row count", 5, len(gate_rows))
    checks.compare("gate_recount", "dyn-130-phase2-gates.csv",
                   "passing gate rows", 1,
                   sum(int(row["passed"]) for row in gate_rows))
    for key, values in derived_gates.items():
        row = gate_map.get(key)
        if row is None:
            checks.compare("gate_recount", "dyn-130-phase2-gates.csv",
                           f"gate {key} present", True, False)
            continue
        for column, expected in values.items():
            checks.compare("gate_recount", "dyn-130-phase2-gates.csv",
                           f"{key[0]}/{key[1]} {column} independently derived",
                           expected, row[column])
    checks.compare("gate_headline",
                   "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
                   "frame_unaligned count", 4, frame)
    checks.compare("gate_headline",
                   "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
                   "offset + angle count", 8122, offset_angle)
    checks.compare("gate_headline",
                   "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
                   "steps over 50% count", 0, summary_steps_over)

    dyn209_by_description = {row["description"]: row for row in dyn209_rows}
    for key, values in derived_gates.items():
        for column in ("measured", "passed"):
            description = f"{key[0]}/{key[1]} {column} independently derived"
            row = dyn209_by_description.get(description)
            checks.compare("dyn209_gate_join", str(DYN209_CHECKS),
                           f"{description} recorded as MATCH with this value",
                           f"MATCH {values[column]}",
                           f"{row['result']} {row['expected']}" if row else "missing")
    for description, expected in (
        ("frame_unaligned count", 4),
        ("offset + angle count", 8122),
        ("steps over 50% count", 0),
    ):
        row = dyn209_by_description.get(description)
        checks.compare("dyn209_gate_join", str(DYN209_CHECKS),
                       f"{description} recorded as MATCH with this value",
                       f"MATCH {expected}",
                       f"{row['result']} {row['expected']}" if row else "missing")

    if (dyn209_root / DYN209_NOTE).is_file():
        note = (dyn209_root / DYN209_NOTE).read_text(encoding="utf-8")
        for claim in (
            "checks=343 matches=342 mismatches=0 not_verifiable=1",
            "688",
            "675 MATCH",
            "13 no verificables",
            "4 / 8.122 / 0",
            "1 de 5",
        ):
            checks.compare("note_claims", str(DYN209_NOTE),
                           f"note states {claim!r}", True, claim in note)

    phase_header = (data / "dyn-130-phase2-per-step.csv").read_text(
        encoding="utf-8").splitlines()[0].split(",")
    checks.compare("byte_parity", "dyn-130-phase2-per-step.csv",
                   "phase-2 per-step CSV is a derived aggregate (has wave-6/delta columns)",
                   True, {"wave6_faces_matched_halfcyl", "delta_vs_wave6",
                          "movement_vs_wave6"} <= set(phase_header))
    checks.compare("byte_parity", str(DYN172_CHECKS),
                   "dyn-172 marks literal byte parity NOT_VERIFIABLE", True,
                   any(row["category"] == "byte_parity"
                       and row["result"] == "NOT_VERIFIABLE" for row in dyn172_rows))
    checks.compare("byte_parity", str(DYN209_CHECKS),
                   "dyn-209 marks literal byte parity NOT_VERIFIABLE", True,
                   any(row["category"] == "byte_parity"
                       and row["result"] == "NOT_VERIFIABLE" for row in dyn209_rows))
    checks.declare_unverifiable(
        "byte_parity", "dyn-130-phase2-rerun.md §1-2",
        "literal byte-identical runtime verdict CSVs vs wave 6",
        "byte-identical",
        "raw phase-2 runtime CSVs are not committed; only derived aggregates are")

    checks.write(args.out)
    print(f"checks={len(checks.checks)} "
          f"matches={len(checks.of('MATCH'))} "
          f"mismatches={len(checks.of('MISMATCH'))} "
          f"not_verifiable={len(checks.of('NOT_VERIFIABLE'))}")
    print(f"csv={args.out}")
    if checks.of("MISMATCH"):
        for check in checks.of("MISMATCH"):
            print(f"{check.check_id} {check.description}: "
                  f"expected {check.expected!r}, observed {check.observed!r}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
