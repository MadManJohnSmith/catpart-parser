#!/usr/bin/env python3
"""Independent recount audit of dyn-130 phase 2 (Issue #83 re-run)."""

from __future__ import annotations

import argparse
import csv
import hashlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

PHASE2_STEP = DATA / "dyn-130-phase2-per-step.csv"
PHASE2_SUMMARY = DATA / "dyn-130-phase2-summary.csv"
PHASE2_GATES = DATA / "dyn-130-phase2-gates.csv"
WAVE6_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
DYN26_STEP = DATA / "issue83-verdict-per-step.csv"
DYN26_SUMMARY = DATA / "issue83-verdict-summary.csv"
POSE_KEYING = DATA / "dyn-130-pose-keying.csv"
CEILING = DATA / "dyn-130-ceiling.csv"
TAXONOMY = DATA / "dyn-130-mismatch-taxonomy.csv"

SHA256 = {
    "dyn-130-phase2-per-step.csv": "716f5563579cccf94447ae0f87a2c529319efb3ea43e1019f7838e6a4beae2d6",
    "dyn-130-phase2-summary.csv": "81ba89afe41e5ab7b2f975325f4387855ffdfc2193330ebc0eb8ee3f656cf95e",
    "dyn-130-phase2-gates.csv": "dd8a682be7c57e2b68c164ddaf38182d6ccfce8001b4b4c238141ccb6fbfb733",
    "issue83-wave6-per-step.csv": "e5540d96ec535afdebfe50b799e0637e55b049f16392146d15372ac1aa6ab15e",
    "issue83-wave6-summary.csv": "5d4d997f622e3a4798b6a1866d0d021042292a890498382ce95bf8bc4f0d6be5",
    "issue83-verdict-per-step.csv": "53cd63302ad2c74985096e059fec8872d28a304793bdaa24ded0d2501b3e2bde",
    "issue83-verdict-summary.csv": "d5ef7ab3472f2b5eb358ec1534305100e5844e30943078cc82d8d6c21e89eeb5",
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        cid = "C%03d" % self.n
        match = str(expected) == str(observed)
        self.checks.append({
            "check_id": cid,
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if match else "MISMATCH",
        })

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
            )
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase2-step", type=Path, default=PHASE2_STEP)
    parser.add_argument("--phase2-summary", type=Path, default=PHASE2_SUMMARY)
    parser.add_argument("--phase2-gates", type=Path, default=PHASE2_GATES)
    parser.add_argument("--wave6-step", type=Path, default=WAVE6_STEP)
    parser.add_argument("--wave6-summary", type=Path, default=WAVE6_SUMMARY)
    parser.add_argument("--dyn26-step", type=Path, default=DYN26_STEP)
    parser.add_argument("--dyn26-summary", type=Path, default=DYN26_SUMMARY)
    parser.add_argument("--pose-keying", type=Path, default=POSE_KEYING)
    parser.add_argument("--ceiling", type=Path, default=CEILING)
    parser.add_argument("--taxonomy", type=Path, default=TAXONOMY)
    parser.add_argument("--out", type=Path, default=DATA / "dyn-188-dyn130p2-recount-checks.csv")
    args = parser.parse_args()

    audit = Audit()

    phase2_step = read_csv(args.phase2_step)
    phase2_summary = read_csv(args.phase2_summary)
    phase2_gates = read_csv(args.phase2_gates)
    wave6_step = read_csv(args.wave6_step)
    wave6_summary = read_csv(args.wave6_summary)
    dyn26_step = read_csv(args.dyn26_step)
    dyn26_summary = read_csv(args.dyn26_summary)
    pose = read_csv(args.pose_keying)
    ceiling = read_csv(args.ceiling)
    taxonomy = read_csv(args.taxonomy)

    for name, path in [("dyn-130-phase2-per-step.csv", args.phase2_step),
                       ("dyn-130-phase2-summary.csv", args.phase2_summary),
                       ("dyn-130-phase2-gates.csv", args.phase2_gates),
                       ("issue83-wave6-per-step.csv", args.wave6_step),
                       ("issue83-wave6-summary.csv", args.wave6_summary),
                       ("issue83-verdict-per-step.csv", args.dyn26_step),
                       ("issue83-verdict-summary.csv", args.dyn26_summary)]:
        expected = SHA256[name]
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        audit.add("file_hash", name + " sha256 (pinned)", expected, observed)

    psum = {(r["section"], r["key"]): r for r in phase2_summary}

    audit.add("structure", "phase-2 per-STEP rows", 9, len(phase2_step))
    audit.add("structure", "phase-2 summary rows", 80, len(phase2_summary))
    audit.add("structure", "phase-2 gate rows", 5, len(phase2_gates))
    audit.add("structure", "wave-6 per-STEP rows", 9, len(wave6_step))
    audit.add("structure", "dyn-26 per-STEP rows", 9, len(dyn26_step))

    phase2_matched = sum(int(r["faces_matched_halfcyl"]) for r in phase2_step)
    phase2_oracle = sum(int(r["oracle_faces_total"]) for r in phase2_step)
    wave6_matched = sum(int(r["wave6_faces_matched_halfcyl"]) for r in phase2_step)
    dyn26_matched = sum(int(r["dyn26_faces_matched_halfcyl"]) for r in phase2_step)
    audit.add("headline", "matched faces (half-cyl) phase-2", 14098, phase2_matched)
    audit.add("headline", "matched faces (half-cyl) wave-6 (via per-step)", 14098, wave6_matched)
    audit.add("headline", "matched faces (half-cyl) dyn-26 (via per-step)", 13159, dyn26_matched)
    audit.add("headline", "oracle faces total", 442668, phase2_oracle)
    audit.add("headline", "matched strict phase-2", 14019,
              sum(int(r["faces_matched_strict"]) for r in phase2_step))

    audit.add("summary", "faces.matched_halfcyl phase2_count", 14098,
              int(psum[("faces", "matched_halfcyl")]["phase2_count"]))
    audit.add("summary", "faces.matched_halfcyl wave6_count", 14098,
              int(psum[("faces", "matched_halfcyl")]["wave6_count"]))
    audit.add("summary", "faces.matched_halfcyl dyn26_count", 13159,
              int(psum[("faces", "matched_halfcyl")]["dyn26_count"]))
    audit.add("summary", "faces.oracle_total", 442668,
              int(psum[("faces", "oracle_total")]["phase2_count"]))
    audit.add("summary", "faces.unmatched_total", 428570,
              int(psum[("faces", "unmatched_total")]["phase2_count"]))

    reasons = sum(int(r["phase2_count"]) for (sec, _), r in psum.items()
                  if sec == "unmatched_reason")
    audit.add("taxonomy", "unmatched_reason sum == unmatched_total", 428570, reasons)

    offset = int(psum[("unmatched_reason", "offset_or_radius_mismatch")]["phase2_count"])
    angle = int(psum[("unmatched_reason", "angle_mismatch")]["phase2_count"])
    frame = int(psum[("unmatched_reason", "frame_unaligned")]["phase2_count"])
    extra = int(psum[("unmatched_reason", "extra_or_missing_face_count")]["phase2_count"])
    audit.add("headline", "offset_or_radius_mismatch", 7484, offset)
    audit.add("headline", "angle_mismatch", 638, angle)
    audit.add("headline", "offset + angle", 8122, offset + angle)
    audit.add("headline", "frame_unaligned", 4, frame)
    audit.add("headline", "extra_or_missing_face_count", 83, extra)

    w_offset = int([r for r in wave6_summary if r["section"]=="unmatched_reason" and r["key"]=="offset_or_radius_mismatch"][0]["wave6_count"])
    w_angle = int([r for r in wave6_summary if r["section"]=="unmatched_reason" and r["key"]=="angle_mismatch"][0]["wave6_count"])
    w_frame = int([r for r in wave6_summary if r["section"]=="unmatched_reason" and r["key"]=="frame_unaligned"][0]["wave6_count"])
    audit.add("wave6", "wave6 offset + angle", 8122, w_offset + w_angle)
    audit.add("wave6", "wave6 frame_unaligned", 4, w_frame)

    d_offset = int([r for r in dyn26_summary if r["section"]=="unmatched_reason" and r["key"]=="offset_or_radius_mismatch"][0]["count"])
    d_angle = int([r for r in dyn26_summary if r["section"]=="unmatched_reason" and r["key"]=="angle_mismatch"][0]["count"])
    audit.add("dyn26", "dyn26 offset + angle (weak floor)", 7123, d_offset + d_angle)

    steps_over = int(psum[("verdict", "steps_over_50_halfcyl")]["phase2_count"])
    audit.add("headline", "steps_over_50_halfcyl", 0, steps_over)
    audit.add("headline", "steps_evaluated", 9, int(psum[("verdict", "steps_evaluated")]["phase2_count"]))

    losing = sum(1 for r in phase2_step if int(r["delta_vs_wave6"]) < 0)
    delta_sum = sum(int(r["delta_vs_wave6"]) for r in phase2_step)
    audit.add("per_step", "STEPs losing matched faces vs wave6", 0, losing)
    audit.add("per_step", "sum delta_vs_wave6", 0, delta_sum)
    audit.add("per_step", "all delta_vs_wave6 == 0", True,
              all(int(r["delta_vs_wave6"]) == 0 for r in phase2_step))
    audit.add("per_step", "movement_vs_wave6 all unchanged", True,
              all(r["movement_vs_wave6"] == "unchanged" for r in phase2_step))

    all_delta_zero = all(int(r["delta_vs_wave6"]) == 0 for r in phase2_summary)
    audit.add("byte_identical", "all summary delta_vs_wave6 == 0", True, all_delta_zero)

    gates = {(r["gate"], r["key"]): r for r in phase2_gates}
    audit.add("gate", "gate1 frame_unaligned measured", 4,
              int(gates[("gate1", "frame_unaligned")]["measured"]))
    audit.add("gate", "gate1 frame_unaligned passed", 0,
              int(gates[("gate1", "frame_unaligned")]["passed"]))
    audit.add("gate", "gate1 steps_losing measured", 0,
              int(gates[("gate1", "steps_losing_matched_faces")]["measured"]))
    audit.add("gate", "gate1 steps_losing passed", 1,
              int(gates[("gate1", "steps_losing_matched_faces")]["passed"]))
    audit.add("gate", "gate2 offset_plus_angle measured", 8122,
              int(gates[("gate2", "offset_plus_angle")]["measured"]))
    audit.add("gate", "gate2 target (half of wave6)", 4061,
              int(gates[("gate2", "offset_plus_angle")]["target"]))
    audit.add("gate", "gate2 baseline (dyn26)", 7123,
              int(gates[("gate2", "offset_plus_angle")]["baseline"]))
    audit.add("gate", "gate2 offset_plus_angle passed", 0,
              int(gates[("gate2", "offset_plus_angle")]["passed"]))
    audit.add("gate", "gate2 vs floor measured", 8122,
              int(gates[("gate2", "offset_plus_angle_vs_floor")]["measured"]))
    audit.add("gate", "gate2 vs floor passed", 0,
              int(gates[("gate2", "offset_plus_angle_vs_floor")]["passed"]))
    audit.add("gate", "gate3 steps_over_50 measured", 0,
              int(gates[("gate3", "steps_over_50_halfcyl")]["measured"]))
    audit.add("gate", "gate3 target", 5,
              int(gates[("gate3", "steps_over_50_halfcyl")]["target"]))
    audit.add("gate", "gate3 passed", 0,
              int(gates[("gate3", "steps_over_50_halfcyl")]["passed"]))
    audit.add("gate", "gates passed total", 1,
              sum(int(r["passed"]) for r in phase2_gates))

    ceiling_map = {r["metric"]: r for r in ceiling}
    audit.add("ceiling", "paired_faces", 22307, int(ceiling_map["paired_faces"]["value"]))
    audit.add("ceiling", "paired fraction (6dp)", "0.050392",
              ceiling_map["paired_faces"]["fraction"][:8])
    audit.add("ceiling", "matched_halfcyl faces", 14098, int(ceiling_map["matched_faces"]["value"]))

    total_row = [r for r in pose if r["step_file"] == "TOTAL"][0]
    audit.add("pose_keying", "total instances", 961, int(total_row["instances"]))
    audit.add("pose_keying", "identity", 791, int(total_row["identity"]))
    audit.add("pose_keying", "placed_identity", 15, int(total_row["placed_identity"]))
    audit.add("pose_keying", "placed_rotated", 14, int(total_row["placed_rotated"]))
    audit.add("pose_keying", "undecodable", 102, int(total_row["undecodable"]))
    audit.add("pose_keying", "no_walk_row", 39, int(total_row["no_walk_row"]))
    audit.add("pose_keying", "pose_keying rows sum instances", 961,
              sum(int(r["instances"]) for r in pose if r["step_file"] != "TOTAL"))
    audit.add("pose_keying", "pose step rows", 9, len([r for r in pose if r["step_file"] != "TOTAL"]))

    tax = {r["key"]: r for r in taxonomy if r["scope"] == "reason"}
    audit.add("taxonomy_detail", "offset share_of_mismatch", "0.9116822999",
              tax["offset_or_radius_mismatch"]["share_of_mismatch"])
    audit.add("taxonomy_detail", "angle share_of_mismatch", "0.07771957608",
              tax["angle_mismatch"]["share_of_mismatch"])

    audit.add("surface", "PLANE unmatched", 323609,
              int(psum[("unmatched_surface", "PLANE")]["phase2_count"]))
    audit.add("surface", "CYLINDRICAL unmatched", 94451,
              int(psum[("unmatched_surface", "CYLINDRICAL_SURFACE")]["phase2_count"]))

    audit.add("parts", "parts_total", 710,
              int(psum[("part", "parts_total")]["phase2_count"]))
    audit.add("parts", "parts_exported", 203,
              int(psum[("part", "parts_exported")]["phase2_count"]))
    audit.add("parts", "parts_failed", 507,
              int(psum[("part", "parts_failed")]["phase2_count"]))
    audit.add("parts", "parts_exported+failed", 710,
              int(psum[("part", "parts_exported")]["phase2_count"]) +
              int(psum[("part", "parts_failed")]["phase2_count"]))

    audit.write(args.out)

    print("dyn-130 phase-2 recount audit: %d checks, %d mismatches"
          % (audit.n, len(audit.failures)))
    if audit.failures:
        for failure in audit.failures:
            print("MISMATCH %s: %s (expected %s, observed %s)"
                  % (failure["check_id"], failure["description"],
                     failure["expected"], failure["observed"]))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
