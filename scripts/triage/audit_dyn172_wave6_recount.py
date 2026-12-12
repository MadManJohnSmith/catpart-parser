#!/usr/bin/env python3
"""Independently recount committed dyn-130 phase-2 and wave-6 CSVs.

This audit reads only committed aggregate CSVs.  It never opens the runtime
corpus, STEP exports, JSONL files, or held-out v2.  It writes one row per
recount/consistency check so the result can be reviewed without trusting this
script's printed summary.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-172-wave6-recount-checks.csv"

INPUT_HASHES = {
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


def read_csv(name: str) -> list[dict[str, str]]:
    path = DATA / name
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

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=[
                "check_id", "category", "source", "description",
                "expected", "observed", "result",
            ], lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)

    @property
    def mismatches(self) -> list[dict[str, str]]:
        return [row for row in self.rows if row["result"] == "MISMATCH"]

    @property
    def unverified(self) -> list[dict[str, str]]:
        return [row for row in self.rows if row["result"] == "NOT_VERIFIABLE"]


def by_key(rows: list[dict[str, str]], *columns: str) -> dict[tuple[str, ...], dict[str, str]]:
    return {tuple(row[column] for column in columns): row for row in rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT,
                        help="checks CSV destination (default: dyn-172 data CSV)")
    args = parser.parse_args()

    audit = Audit()
    for name, expected_hash in INPUT_HASHES.items():
        path = DATA / name
        observed_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        audit.add("input_integrity", name, "committed input sha256",
                  expected_hash, observed_hash)

    wave_step = read_csv("issue83-wave6-per-step.csv")
    wave_summary_rows = read_csv("issue83-wave6-summary.csv")
    phase_step = read_csv("dyn-130-phase2-per-step.csv")
    phase_summary_rows = read_csv("dyn-130-phase2-summary.csv")
    gate_rows = read_csv("dyn-130-phase2-gates.csv")
    ceiling_rows = read_csv("dyn-130-ceiling.csv")
    paired_rows = read_csv("dyn-130-paired-population.csv")
    taxonomy_rows = read_csv("dyn-130-mismatch-taxonomy.csv")
    pose_rows = read_csv("dyn-130-pose-keying.csv")
    placement_rows = read_csv("dyn-130-placement-evidence.csv")

    wave_steps = by_key(wave_step, "step_file")
    phase_steps = by_key(phase_step, "step_file")
    phase_summary = by_key(phase_summary_rows, "section", "key")
    wave_summary = by_key(wave_summary_rows, "section", "key")
    audit.add("population", "wave6 + phase2 per-step CSVs",
              "same nine STEP keys", 9,
              len(wave_steps) if set(wave_steps) == set(phase_steps) else
              f"wave6={len(wave_steps)} phase2={len(phase_steps)} keys_differ")
    audit.add("population", "dyn-130-phase2-per-step.csv",
              "unique phase-2 STEP rows", len(phase_step), len(phase_steps))
    audit.add("population", "issue83-wave6-per-step.csv",
              "unique wave-6 STEP rows", len(wave_step), len(wave_steps))
    audit.add("population", "dyn-130-phase2-summary.csv; issue83-wave6-summary.csv",
              "same (section,key) set", True, set(phase_summary) == set(wave_summary))
    audit.add("population", "dyn-130-phase2-summary.csv",
              "unique (section,key) rows", len(phase_summary_rows), len(phase_summary))
    audit.add("population", "issue83-wave6-summary.csv",
              "unique (section,key) rows", len(wave_summary_rows), len(wave_summary))

    # Compare every shared, committed per-STEP result field directly to wave 6.
    for step in sorted(set(wave_steps) & set(phase_steps)):
        phase = phase_steps[step]
        wave = wave_steps[step]
        for phase_field, wave_field in PER_STEP_FIELDS.items():
            audit.add("per_step_parity", "dyn-130-phase2-per-step.csv; issue83-wave6-per-step.csv",
                      f"{step} {phase_field} equals wave-6 {wave_field}",
                      wave[wave_field], phase[phase_field])
        audit.add("per_step_parity", "dyn-130-phase2-per-step.csv; issue83-wave6-per-step.csv",
                  f"{step} stored wave6_faces_matched_halfcyl", wave["faces_matched_halfcyl"],
                  phase["wave6_faces_matched_halfcyl"])
        delta = int(phase["faces_matched_halfcyl"]) - int(wave["faces_matched_halfcyl"])
        audit.add("per_step_arithmetic", "dyn-130-phase2-per-step.csv",
                  f"{step} delta_vs_wave6", delta, phase["delta_vs_wave6"])
        movement = "improved" if delta > 0 else "regressed" if delta < 0 else "unchanged"
        audit.add("per_step_arithmetic", "dyn-130-phase2-per-step.csv",
                  f"{step} movement_vs_wave6", movement, phase["movement_vs_wave6"])

    for key in sorted(set(phase_summary) | set(wave_summary)):
        phase = phase_summary.get(key)
        wave = wave_summary.get(key)
        p_count = int(phase["phase2_count"]) if phase else 0
        w_count = int(wave["wave6_count"]) if wave else 0
        source = "dyn-130-phase2-summary.csv; issue83-wave6-summary.csv"
        label = f"{key[0]}/{key[1]}"
        audit.add("summary_parity", source, f"{label} phase2_count equals wave6_count",
                  w_count, p_count)
        p_fraction = phase["phase2_fraction"] if phase else ""
        w_fraction = wave["wave6_fraction"] if wave else ""
        audit.add("summary_parity", source, f"{label} phase2_fraction equals wave6_fraction",
                  w_fraction, p_fraction)
        stored_wave_count = int(phase["wave6_count"]) if phase else 0
        audit.add("summary_source", "dyn-130-phase2-summary.csv; issue83-wave6-summary.csv",
                  f"{label} stored wave6_count matches source", w_count, stored_wave_count)
        stored_wave_fraction = phase["wave6_fraction"] if phase else ""
        audit.add("summary_source", "dyn-130-phase2-summary.csv; issue83-wave6-summary.csv",
                  f"{label} stored wave6_fraction matches source", w_fraction,
                  stored_wave_fraction)
        if phase:
            delta = p_count - w_count
            audit.add("summary_arithmetic", "dyn-130-phase2-summary.csv",
                      f"{label} delta_vs_wave6", delta, phase["delta_vs_wave6"])

    p_steps = len(phase_step)
    w_steps = len(wave_step)
    p_oracle = sum(int(row["oracle_faces_total"]) for row in phase_step)
    w_oracle = sum(int(row["oracle_faces_total"]) for row in wave_step)
    p_strict = sum(int(row["faces_matched_strict"]) for row in phase_step)
    w_strict = sum(int(row["faces_matched_strict"]) for row in wave_step)
    p_half = sum(int(row["faces_matched_halfcyl"]) for row in phase_step)
    w_half = sum(int(row["faces_matched_halfcyl"]) for row in wave_step)
    p_over = sum(int(row["issue83_step_halfcyl"]) for row in phase_step)
    w_over = sum(int(row["issue83_step_halfcyl"]) for row in wave_step)
    for dataset, rows in (("dyn-130-phase2-per-step.csv", phase_step),
                          ("issue83-wave6-per-step.csv", wave_step)):
        for row in rows:
            above = int(2 * int(row["faces_matched_halfcyl"]) > int(row["oracle_faces_total"]))
            audit.add("threshold_recount", dataset,
                      f"{row['step_file']} issue83_step_halfcyl computed from faces",
                      above, row["issue83_step_halfcyl"])

    for name, table in (("dyn-130-phase2-summary.csv", phase_summary),
                        ("issue83-wave6-summary.csv", wave_summary)):
        values = {
            "steps_evaluated": ("verdict", "steps_evaluated", p_steps if "phase2" in name else w_steps),
            "steps_over_50_halfcyl": ("verdict", "steps_over_50_halfcyl", p_over if "phase2" in name else w_over),
            "issue83_halfcyl": ("verdict", "issue83_halfcyl", p_over if "phase2" in name else w_over),
            "oracle_total": ("faces", "oracle_total", p_oracle if "phase2" in name else w_oracle),
            "matched_strict": ("faces", "matched_strict", p_strict if "phase2" in name else w_strict),
            "matched_halfcyl": ("faces", "matched_halfcyl", p_half if "phase2" in name else w_half),
        }
        for label, (section, key, independently_summed) in values.items():
            row = table.get((section, key))
            observed = row.get("phase2_count" if "phase2" in name else "wave6_count") if row else "MISSING"
            audit.add("per_step_recount", name,
                      f"sum(per-step) {label} equals summary", independently_summed, observed)

    # The headline counts and the three gates are independently derived.
    for name, steps, over, total, matched in (
        ("dyn-130 phase 2", p_steps, p_over, p_oracle, p_half),
        ("wave 6", w_steps, w_over, w_oracle, w_half),
    ):
        audit.add("headline", "per-step CSVs", f"{name}: evaluated STEP count", 9, steps)
        audit.add("headline", "per-step CSVs", f"{name}: STEPs >50% halfcyl", 0, over)
        audit.add("headline", "per-step CSVs", f"{name}: halfcyl matched / oracle faces",
                  "14098 / 442668", f"{matched} / {total}")

    phase_reason = {(row["section"], row["key"]): int(row["phase2_count"])
                    for row in phase_summary_rows}
    wave_reason = {(row["section"], row["key"]): int(row["wave6_count"])
                   for row in wave_summary_rows}
    dyn26_reason = {(row["section"], row["key"]): int(row["dyn26_count"])
                    for row in phase_summary_rows}
    phase_offset = phase_reason[("unmatched_reason", "offset_or_radius_mismatch")]
    phase_angle = phase_reason[("unmatched_reason", "angle_mismatch")]
    wave_offset = wave_reason[("unmatched_reason", "offset_or_radius_mismatch")]
    wave_angle = wave_reason[("unmatched_reason", "angle_mismatch")]
    dyn26_offset = dyn26_reason[("unmatched_reason", "offset_or_radius_mismatch")]
    dyn26_angle = dyn26_reason[("unmatched_reason", "angle_mismatch")]
    phase_frame = phase_reason[("unmatched_reason", "frame_unaligned")]
    phase_steps_over = phase_reason[("verdict", "steps_over_50_halfcyl")]
    wave_offset_angle = wave_offset + wave_angle
    phase_offset_angle = phase_offset + phase_angle
    dyn26_offset_angle = dyn26_offset + dyn26_angle

    gate_map = {(row["gate"], row["key"]): row for row in gate_rows}
    expected_gates = {
        ("gate1", "frame_unaligned"): (phase_frame, 0, phase_frame, int(phase_frame == 0)),
        ("gate1", "steps_losing_matched_faces"): (
            sum(1 for row in phase_step if int(row["delta_vs_wave6"]) < 0), 0, 0,
            int(all(int(row["delta_vs_wave6"]) >= 0 for row in phase_step))),
        ("gate2", "offset_plus_angle"): (
            phase_offset_angle, wave_offset_angle // 2, dyn26_offset_angle,
            int(phase_offset_angle <= wave_offset_angle // 2)),
        ("gate2", "offset_plus_angle_vs_floor"): (
            phase_offset_angle, dyn26_offset_angle, dyn26_offset_angle,
            int(phase_offset_angle <= dyn26_offset_angle)),
        ("gate3", "steps_over_50_halfcyl"): (
            phase_steps_over, 5, 0, int(phase_steps_over >= 5)),
    }
    audit.add("gate_population", "dyn-130-phase2-gates.csv", "gate row count", 5, len(gate_rows))
    audit.add("gate_population", "dyn-130-phase2-gates.csv", "gate1 row count", 2,
              sum(row["gate"] == "gate1" for row in gate_rows))
    audit.add("gate_population", "dyn-130-phase2-gates.csv", "gate2 row count", 2,
              sum(row["gate"] == "gate2" for row in gate_rows))
    audit.add("gate_population", "dyn-130-phase2-gates.csv", "gate3 row count", 1,
              sum(row["gate"] == "gate3" for row in gate_rows))
    audit.add("gate_population", "dyn-130-phase2-gates.csv", "passing gate rows", 1,
              sum(int(row["passed"]) for row in gate_rows))
    for key, values in expected_gates.items():
        row = gate_map.get(key)
        if row is None:
            audit.add("gate_recount", "dyn-130-phase2-gates.csv", f"missing gate {key}",
                      "present", "missing")
            continue
        for column, expected in zip(("measured", "target", "baseline", "passed"), values):
            audit.add("gate_recount", "dyn-130-phase2-gates.csv",
                      f"{key[0]}/{key[1]} {column} independently derived",
                      expected, row[column])
    audit.add("gate_headline", "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
              "frame_unaligned count", 4, phase_frame)
    audit.add("gate_headline", "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
              "offset + angle count", 8122, phase_offset_angle)
    audit.add("gate_headline", "dyn-130-phase2-summary.csv; dyn-130-phase2-gates.csv",
              "steps over 50% count", 0, phase_steps_over)

    # Cross-check every reason/surface taxonomy count against the phase-2 summary.
    taxonomy_map = {(row["scope"], row["key"]): int(row["faces"])
                    for row in taxonomy_rows}
    for row in taxonomy_rows:
        section = "unmatched_reason" if row["scope"] == "reason" else "unmatched_surface_reason"
        audit.add("taxonomy_recount", "dyn-130-mismatch-taxonomy.csv; dyn-130-phase2-summary.csv",
                  f"{row['scope']}/{row['key']} faces", row["faces"],
                  phase_reason.get((section, row["key"]), 0))
    taxonomy_mismatch = sum(value for (scope, _), value in taxonomy_map.items()
                            if scope == "reason")
    audit.add("taxonomy_arithmetic", "dyn-130-mismatch-taxonomy.csv",
              "four reason counts total", 8209, taxonomy_mismatch)
    audit.add("taxonomy_arithmetic", "dyn-130-mismatch-taxonomy.csv",
              "offset + angle", 8122,
              taxonomy_map[("reason", "offset_or_radius_mismatch")]
              + taxonomy_map[("reason", "angle_mismatch")])

    # Reconcile the ceiling claim (5.04%) from its committed source counts.
    ceiling = {row["metric"]: row for row in ceiling_rows}
    for metric, expected in {
        "paired_faces": 22307,
        "matched_faces": 14098,
        "matched_strict_faces": 14019,
        "halfcyl_equivalence_credit": 79,
        "mismatch_faces": 8209,
        "max_matched_if_all_mismatch_fixed": 22307,
        "steps_over_50_halfcyl": 0,
        "steps_required_for_issue83": 5,
    }.items():
        audit.add("ceiling_recount", "dyn-130-ceiling.csv", f"{metric} value",
                  expected, ceiling[metric]["value"])
    ceiling_fraction = Decimal(22307) / Decimal(442668)
    observed_fraction = ceiling["max_matched_if_all_mismatch_fixed"]["fraction"]
    audit.add("ceiling_arithmetic", "dyn-130-ceiling.csv",
              "max matched share = paired_faces / oracle_total",
              f"{ceiling_fraction:.11f}",
              observed_fraction)
    audit.add("ceiling_arithmetic", "dyn-130-ceiling.csv",
              "matched plus mismatches = ceiling", 22307,
              int(ceiling["matched_faces"]["value"]) + int(ceiling["mismatch_faces"]["value"]))
    audit.add("ceiling_arithmetic", "dyn-130-ceiling.csv; dyn-130-phase2-summary.csv",
              "5.04% ceiling rounds from 22307 / 442668", "5.04%",
              f"{ceiling_fraction * 100:.2f}%")

    # Recount the paired-population per-STEP totals used by phase 2.
    paired_by_step = by_key([r for r in paired_rows if r["step_file"] != "TOTAL"], "step_file")
    for step in sorted(set(paired_by_step) & set(phase_steps)):
        paired = paired_by_step[step]
        phase = phase_steps[step]
        for paired_field, phase_field in (
            ("oracle_solids", "oracle_solids"), ("oracle_faces", "oracle_faces_total"),
            ("matched_halfcyl", "faces_matched_halfcyl"),
            ("solids_paired", "solids_paired"),
            ("issue83_step_halfcyl", "issue83_step_halfcyl"),
        ):
            audit.add("paired_population", "dyn-130-paired-population.csv; dyn-130-phase2-per-step.csv",
                      f"{step} {paired_field}", phase[phase_field], paired[paired_field])
    paired_total = by_key(paired_rows, "step_file").get(("TOTAL",))
    if paired_total:
        for paired_field, expected in (
            ("oracle_faces", 442668), ("matched_halfcyl", 14098),
            ("issue83_step_halfcyl", 0), ("solids_paired", 2109),
        ):
            audit.add("paired_population", "dyn-130-paired-population.csv",
                      f"TOTAL {paired_field}", expected, paired_total[paired_field])

    # Validate the reported 961-instance tally, but call out what this aggregate
    # cannot show: per-name uniqueness and whether the assignment branch ran.
    pose_total = next((row for row in pose_rows if row["step_file"] == "TOTAL"), None)
    if pose_total:
        instance_sum = sum(int(row["instances"]) for row in pose_rows if row["step_file"] != "TOTAL")
        audit.add("pose_keying", "dyn-130-pose-keying.csv", "sum per-STEP instances",
                  pose_total["instances"], instance_sum)
        audit.add("pose_keying", "dyn-130-pose-keying.csv", "reported total instances",
                  961, pose_total["instances"])

    placement = {row["catpart_stem"]: row for row in placement_rows}
    nut = placement.get("Nut-Z04")
    if nut:
        audit.add("placement_evidence", "dyn-130-placement-evidence.csv",
                  "Nut-Z04 oracle_solids", 32, nut["oracle_solids"])
        audit.add("placement_evidence", "dyn-130-placement-evidence.csv",
                  "Nut-Z04 MD-Control-power-room join faces", 352,
                  dict(item.split(":", 1) for item in nut["step_files"].split(";")).get(
                      "MD-Control-power-room", "missing"))

    # The raw phase-2 runtime verdict CSVs and per-face dump were not committed.
    # Aggregate parity is testable; literal bytes and runtime-only measurements are not.
    audit.unverifiable("byte_parity", "dyn-130-phase2-rerun.md §1-2",
                       "literal byte-identical runtime verdict CSVs vs wave 6",
                       "byte-identical", "raw phase-2 runtime CSVs are not in committed artifacts")
    audit.unverifiable("provenance", "dyn-130-phase2-rerun.md §Short answer",
                       "identical dyn-26 oracle and matcher tolerance bands",
                       "same oracle and same bands", "committed aggregate CSVs do not fingerprint the runtime oracle or matcher configuration")
    audit.unverifiable("test_claim", "dyn-130-phase2-rerun.md §1-2",
                       "Fix A / Fix B targeted tests and builder selftest passed",
                       "tests passed", "these aggregate CSVs do not record test execution")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §1",
                       "unique instance_name values; zero list transforms / zero Fix-B assignments",
                       "961 instances, all names unique; zero list transforms and assignments",
                       "committed pose-keying CSV has counts but no instance_name keys or branch counts")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §Method",
                       "runtime duration, 83 MB oracle size, 490 runtime CATParts",
                       "~16 s; 83 MB; 490 CATParts",
                       "runtime logs and exports are not committed CSV inputs")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §3",
                       "all per-face angle/distance p10/p50/p90 values and in-band classification",
                       "percentile values and 81 in-band faces stated in the note",
                       "mismatch-detail.csv is runtime-only; committed taxonomy contains counts only")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §3",
                       "ratios of median residuals to matcher bands",
                       "2e5 x offset band; 4,500 x angle band",
                       "ratios depend on uncommitted per-face percentiles and runtime band configuration")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §3",
                       "cylindrical offset rows with numeric parameter distance",
                       "307 numeric rows out of the mismatch-detail population",
                       "the committed taxonomy has 1,356 cylindrical offset mismatches but no numeric-value subset")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §3",
                       "Varrilla-Cobre-PsiT-Ngt-02B product-level solid/face counts",
                       "224 oracle solids / 1,792 faces; export 1 solid / 8 faces",
                       "product-level mismatch dump is not a committed CSV")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §3",
                       "Nut-Z04 exported CATPart solid/face counts and per-STEP solid count",
                       "MD-Control: 1 solid / 10 faces; 32 oracle solids / 352 faces",
                       "placement CSV verifies 32 oracle solids and 352 join faces, but not exported solid/face counts")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §Limits",
                       "MD-Medio-Stern occt_volume_status",
                       "skipped_size", "volume status is not present in the committed dyn-130 aggregate CSVs")
    audit.unverifiable("runtime_measurement", "dyn-130-phase2-rerun.md §4",
                       "statement that no sub-cause failed twice",
                       "zero repeated failures", "sub-cause attempt history is not present in the committed aggregate CSVs")
    audit.unverifiable("configuration", "dyn-130-phase2-rerun.md §2-3",
                       "matcher tolerance bands and claim that all 81 faces lie inside the band",
                       "1e-4 rad / 1e-3 mm; 81 inside the band",
                       "band configuration and per-face residuals are not represented in these CSVs")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    audit.write(args.out)
    print(f"checks={len(audit.rows)} matches={sum(r['result'] == 'MATCH' for r in audit.rows)} "
          f"mismatches={len(audit.mismatches)} not_verifiable={len(audit.unverified)}")
    print(f"csv={args.out}")
    if audit.mismatches:
        for row in audit.mismatches:
            print(f"{row['check_id']} {row['description']}: expected {row['expected']!r}, "
                  f"observed {row['observed']!r}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
