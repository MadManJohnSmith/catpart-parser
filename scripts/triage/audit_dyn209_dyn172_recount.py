#!/usr/bin/env python3
"""Independently recount dyn-172's wave-6 / dyn-130 phase-2 audit.

This meta-recount reads only committed aggregate CSVs plus the dyn-172
recount artifacts (checks CSV, note, script) from a checkout of its branch.
It re-derives the verdict tallies from the checks CSV, recomputes the phase-2
gates and the aggregate equality with wave 6 from the source CSVs, and pins
the inputs it reads.  It never opens the runtime corpus, STEP exports, JSONL
files, or held-out v2, and it never writes to the dyn-172/wave-6 artifacts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN172_CHECKS = Path("docs/evidence/data/dyn-172-wave6-recount-checks.csv")
DYN172_NOTE = Path("docs/evidence/2026-12-12-dyn-172-wave6-recount.md")
DYN172_SCRIPT = Path("scripts/triage/audit_dyn172_wave6_recount.py")
OUT = DATA / "dyn-209-dyn172-recount-checks.csv"

# Hashes dyn-172 pinned for the ten aggregate CSVs it audited.  Re-checking
# them here proves the source artifacts have not moved since that recount.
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

# Pin of the dyn-172 checks CSV this recount was written against (branch
# fleet/dyn-172-tr1700-wave6-recount, commit d3aee52).
DYN172_CHECKS_SHA256 = "5f129857abce404a2eb012ef422c82ee6331dd832c6fef784b96b9919a9d3367"

PER_STEP_FIELDS = {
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


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def number(value: str | int | float) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def same(expected: Any, observed: Any) -> bool:
    left = number(expected) if expected is not None else None
    right = number(observed) if observed is not None else None
    if left is not None and right is not None:
        return left == right
    return str(expected).strip() == str(observed).strip()


def by_key(rows: list[dict[str, str]], *columns: str) -> dict[tuple[str, ...], dict[str, str]]:
    return {tuple(row[column] for column in columns): row for row in rows}


class Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, source: str, description: str,
            expected: Any, observed: Any) -> None:
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if same(expected, observed) else "MISMATCH",
        })

    def unverifiable(self, category: str, source: str, description: str,
                     claim: Any, limitation: str) -> None:
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": str(claim),
            "observed": limitation,
            "result": "NOT_VERIFIABLE",
        })

    @property
    def mismatches(self) -> list[dict[str, str]]:
        return [row for row in self.rows if row["result"] == "MISMATCH"]

    @property
    def unverified(self) -> list[dict[str, str]]:
        return [row for row in self.rows if row["result"] == "NOT_VERIFIABLE"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=[
                "check_id", "category", "source", "description",
                "expected", "observed", "result",
            ], lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)


def recount_dyn172(audit: Audit, root: Path) -> list[dict[str, str]]:
    checks_path = root / DYN172_CHECKS
    note_path = root / DYN172_NOTE
    script_path = root / DYN172_SCRIPT
    for label, path in (("checks CSV", checks_path), ("note", note_path),
                       ("script", script_path)):
        audit.add("dyn172_artifact", str(path.relative_to(root)), f"{label} present",
                  True, path.is_file())
    if not checks_path.is_file():
        raise SystemExit(f"dyn-172 checks CSV not found under {root}; "
                         "pass --dyn172-root pointing at its branch checkout")

    raw = checks_path.read_bytes()
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "checks CSV sha256 (pinned)",
              DYN172_CHECKS_SHA256, hashlib.sha256(raw).hexdigest())

    rows = read_csv(checks_path)
    verdicts = Counter(row["result"] for row in rows)
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "total check rows", 688, len(rows))
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "unique check_id values",
              688, len({row["check_id"] for row in rows}))
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "check_id sequence C001..C688",
              True, [row["check_id"] for row in rows] == [f"C{i:03d}" for i in range(1, 689)])
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "MATCH rows", 675, verdicts["MATCH"])
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "MISMATCH rows", 0, verdicts["MISMATCH"])
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "NOT_VERIFIABLE rows",
              13, verdicts["NOT_VERIFIABLE"])
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "verdicts partition total",
              688, sum(verdicts.values()))
    audit.add("dyn172_artifact", str(DYN172_CHECKS), "only MATCH/NOT_VERIFIABLE verdicts",
              {"MATCH", "NOT_VERIFIABLE"}, set(verdicts))

    unverifiable_by_category = Counter(row["category"] for row in rows
                                       if row["result"] == "NOT_VERIFIABLE")
    for category, expected in {
        "byte_parity": 1, "provenance": 1, "test_claim": 1,
        "runtime_measurement": 9, "configuration": 1,
    }.items():
        audit.add("dyn172_verdict_recount", str(DYN172_CHECKS),
                  f"NOT_VERIFIABLE rows in {category}", expected,
                  unverifiable_by_category.get(category, 0))
    audit.add("dyn172_verdict_recount", str(DYN172_CHECKS),
              "NOT_VERIFIABLE rows carry a limitation", True,
              all(row["observed"].strip() for row in rows
                  if row["result"] == "NOT_VERIFIABLE"))
    disagreeing = [row["check_id"] for row in rows
                   if row["result"] == "MATCH"
                   and not same(row["expected"], row["observed"])]
    audit.add("dyn172_verdict_recount", str(DYN172_CHECKS),
              "MATCH rows agree on expected/observed", 0, len(disagreeing))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn172-root", type=Path, default=ROOT,
                        help="checkout containing the dyn-172 artifacts")
    parser.add_argument("--data-dir", type=Path, default=DATA,
                        help="directory with the committed aggregate CSVs")
    parser.add_argument("--out", type=Path, default=OUT,
                        help="checks CSV destination")
    args = parser.parse_args()

    data = args.data_dir
    audit = Audit()
    dyn172_rows = recount_dyn172(audit, args.dyn172_root.resolve())

    for name, expected_hash in SOURCE_HASHES.items():
        observed_hash = hashlib.sha256((data / name).read_bytes()).hexdigest()
        audit.add("input_integrity", name, "committed input sha256",
                  expected_hash, observed_hash)
    dyn172_integrity = [row for row in dyn172_rows if row["category"] == "input_integrity"]
    audit.add("input_integrity", str(DYN172_CHECKS), "dyn-172 input_integrity rows",
              10, len(dyn172_integrity))
    audit.add("input_integrity", str(DYN172_CHECKS),
              "dyn-172 input_integrity rows all MATCH", True,
              all(row["result"] == "MATCH" for row in dyn172_integrity))

    wave_step = read_csv(data / "issue83-wave6-per-step.csv")
    wave_summary_rows = read_csv(data / "issue83-wave6-summary.csv")
    phase_step = read_csv(data / "dyn-130-phase2-per-step.csv")
    phase_summary_rows = read_csv(data / "dyn-130-phase2-summary.csv")
    gate_rows = read_csv(data / "dyn-130-phase2-gates.csv")
    ceiling = {row["metric"]: row for row in read_csv(data / "dyn-130-ceiling.csv")}

    wave_steps = by_key(wave_step, "step_file")
    phase_steps = by_key(phase_step, "step_file")
    wave_summary = by_key(wave_summary_rows, "section", "key")
    phase_summary = by_key(phase_summary_rows, "section", "key")

    audit.add("population", "wave6 + phase2 per-step CSVs", "same nine STEP keys",
              9, len(wave_steps) if set(wave_steps) == set(phase_steps) else
              f"wave6={len(wave_steps)} phase2={len(phase_steps)} keys_differ")

    # Aggregate equality: every shared per-STEP result field against wave 6.
    for step in sorted(set(wave_steps) & set(phase_steps)):
        phase = phase_steps[step]
        wave = wave_steps[step]
        for phase_field, wave_field in PER_STEP_FIELDS.items():
            audit.add("per_step_parity",
                      "dyn-130-phase2-per-step.csv; issue83-wave6-per-step.csv",
                      f"{step} {phase_field} equals wave-6 {wave_field}",
                      wave[wave_field], phase[phase_field])
        audit.add("per_step_parity",
                  "dyn-130-phase2-per-step.csv; issue83-wave6-per-step.csv",
                  f"{step} stored wave6_faces_matched_halfcyl",
                  wave["faces_matched_halfcyl"], phase["wave6_faces_matched_halfcyl"])

    # Aggregate equality: summary counts and fractions against wave 6.
    for key in sorted(set(phase_summary) | set(wave_summary)):
        phase = phase_summary.get(key)
        wave = wave_summary.get(key)
        label = f"{key[0]}/{key[1]}"
        source = "dyn-130-phase2-summary.csv; issue83-wave6-summary.csv"
        audit.add("summary_parity", source, f"{label} phase2_count equals wave6_count",
                  int(wave["wave6_count"]) if wave else 0,
                  int(phase["phase2_count"]) if phase else 0)
        audit.add("summary_parity", source, f"{label} phase2_fraction equals wave6_fraction",
                  wave["wave6_fraction"] if wave else "",
                  phase["phase2_fraction"] if phase else "")

    oracle_total = sum(int(row["oracle_faces_total"]) for row in phase_step)
    strict_total = sum(int(row["faces_matched_strict"]) for row in phase_step)
    halfcyl_total = sum(int(row["faces_matched_halfcyl"]) for row in phase_step)
    steps_over = sum(1 for row in phase_step
                     if 2 * int(row["faces_matched_halfcyl"]) > int(row["oracle_faces_total"]))
    halfcyl_fraction = Decimal(halfcyl_total) / Decimal(oracle_total)
    audit.add("aggregate_recount", "dyn-130-phase2-per-step.csv",
              "oracle faces total", 442668, oracle_total)
    audit.add("aggregate_recount", "dyn-130-phase2-per-step.csv",
              "strict matched faces total", 14019, strict_total)
    audit.add("aggregate_recount", "dyn-130-phase2-per-step.csv",
              "half-cylinder matched faces total", 14098, halfcyl_total)
    audit.add("aggregate_recount", "dyn-130-phase2-per-step.csv",
              "STEPs over 50% half-cylinder", 0, steps_over)
    audit.add("aggregate_recount", "dyn-130-phase2-per-step.csv; dyn-130-ceiling.csv",
              "half-cylinder matched fraction", ceiling["matched_faces"]["fraction"],
              f"{halfcyl_fraction:.11f}")

    # Gates re-derived from the source summaries, not from dyn-172's script.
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

    expected_gates = {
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
    audit.add("gate_recount", "dyn-130-phase2-gates.csv", "gate row count", 5, len(gate_rows))
    audit.add("gate_recount", "dyn-130-phase2-gates.csv", "passing gate rows", 1,
              sum(int(row["passed"]) for row in gate_rows))
    for key, values in expected_gates.items():
        row = gate_map.get(key)
        if row is None:
            audit.add("gate_recount", "dyn-130-phase2-gates.csv",
                      f"gate {key} present", True, False)
            continue
        for column, expected in values.items():
            audit.add("gate_recount", "dyn-130-phase2-gates.csv",
                      f"{key[0]}/{key[1]} {column} independently derived",
                      expected, row[column])
    audit.add("gate_headline", "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
              "frame_unaligned count", 4, frame)
    audit.add("gate_headline", "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
              "offset + angle count", 8122, offset_angle)
    audit.add("gate_headline", "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
              "steps over 50% count", 0, summary_steps_over)

    # Join this recount's gate values back to the rows dyn-172 published.
    dyn172_by_description = {row["description"]: row for row in dyn172_rows}
    for key, values in expected_gates.items():
        for column in ("measured", "passed"):
            description = f"{key[0]}/{key[1]} {column} independently derived"
            row = dyn172_by_description.get(description)
            audit.add("dyn172_gate_join", str(DYN172_CHECKS),
                      f"{description} recorded as MATCH with this value",
                      f"MATCH {values[column]}",
                      f"{row['result']} {row['expected']}" if row else "missing")
    for description, expected in (
        ("frame_unaligned count", 4),
        ("offset + angle count", 8122),
        ("steps over 50% count", 0),
    ):
        row = dyn172_by_description.get(description)
        audit.add("dyn172_gate_join", str(DYN172_CHECKS),
                  f"{description} recorded as MATCH with this value",
                  f"MATCH {expected}",
                  f"{row['result']} {row['expected']}" if row else "missing")

    # The dyn-172 note's headline numbers must match the recounted CSV.
    if (args.dyn172_root / DYN172_NOTE).is_file():
        note = (args.dyn172_root / DYN172_NOTE).read_text(encoding="utf-8")
        for claim in (
            "checks=688 matches=675 mismatches=0 not_verifiable=13",
            "14.098", "442.668", "8.122", "0 de 9", "byte-identical",
        ):
            audit.add("note_claims", str(DYN172_NOTE),
                      f"note states {claim!r}", True, claim in note)

    # Aggregate equality is testable; literal byte identity is not, because
    # the raw runtime verdict CSVs were never committed.
    phase_header = (data / "dyn-130-phase2-per-step.csv").read_text(
        encoding="utf-8").splitlines()[0].split(",")
    audit.add("byte_parity", "dyn-130-phase2-per-step.csv",
              "phase-2 per-step CSV is a derived aggregate (has wave-6/delta columns)",
              True, {"wave6_faces_matched_halfcyl", "delta_vs_wave6",
                     "movement_vs_wave6"} <= set(phase_header))
    audit.add("byte_parity", str(DYN172_CHECKS),
              "dyn-172 marks literal byte parity NOT_VERIFIABLE", True,
              any(row["category"] == "byte_parity" and row["result"] == "NOT_VERIFIABLE"
                  for row in dyn172_rows))
    audit.unverifiable(
        "byte_parity", "dyn-130-phase2-rerun.md §1-2",
        "literal byte-identical runtime verdict CSVs vs wave 6",
        "byte-identical",
        "raw phase-2 runtime CSVs are not in committed artifacts; only derived aggregates are")

    audit.write(args.out)
    print(f"checks={len(audit.rows)} "
          f"matches={sum(row['result'] == 'MATCH' for row in audit.rows)} "
          f"mismatches={len(audit.mismatches)} "
          f"not_verifiable={len(audit.unverified)}")
    print(f"csv={args.out}")
    if audit.mismatches:
        for row in audit.mismatches:
            print(f"{row['check_id']} {row['description']}: "
                  f"expected {row['expected']!r}, observed {row['observed']!r}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
