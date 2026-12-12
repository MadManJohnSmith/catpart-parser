#!/usr/bin/env python3
"""Build the dyn-130 phase-2 Issue #83 re-run CSVs.

Phase 2 re-ran the Issue #83 verdict (``issue83_verdict.py --skip-export``)
on the existing dyn-51 runtime exports with the per-occurrence pose wiring
(Fix A) and the bounded occurrence assignment (Fix B).  This builder only
re-aggregates the runtime per-STEP and summary CSVs together with the
committed wave-6 and dyn-26 verdict tables -- it never runs the matcher.

Inputs:

* ``--per-step`` / ``--summary`` -- the phase-2 runtime verdict CSVs
  (outside git, produced by the re-run);
* ``issue83-wave6-per-step.csv`` / ``issue83-wave6-summary.csv`` -- wave 6;
* ``issue83-verdict-per-step.csv`` / ``issue83-verdict-summary.csv`` -- the
  dyn-26 baseline.

Outputs (committed, ``docs/evidence/data/dyn-130-phase2-*.csv``):

* ``dyn-130-phase2-per-step.csv`` -- the re-run per STEP plus the wave-6 and
  dyn-26 matched-face comparison and movement;
* ``dyn-130-phase2-summary.csv`` -- long format over every section/key of
  the three summaries with the two deltas (the taxonomy lives here);
* ``dyn-130-phase2-gates.csv`` -- the three closed phase-2 gates, each read
  from the tables above: frame alignment, offset+angle budget, Issue #83.
"""

from __future__ import annotations

import argparse
import csv
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

WAVE6_PER_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
DYN26_PER_STEP = DATA / "issue83-verdict-per-step.csv"
DYN26_SUMMARY = DATA / "issue83-verdict-summary.csv"

OUT_PER_STEP = DATA / "dyn-130-phase2-per-step.csv"
OUT_SUMMARY = DATA / "dyn-130-phase2-summary.csv"
OUT_GATES = DATA / "dyn-130-phase2-gates.csv"

#: Issue #83 needs more than 50% of faces in at least this many STEPs.
ISSUE83_NEED = 5
#: Closed phase-2 gate 2: at most half of the wave-6 8,122 offset+angle
#: faces earns the "pose dominant" label; the weak floor is dyn-26's 7,123.
GATE2_TARGET_DIVISOR = 2

PER_STEP_HEADER = [
    "step_file", "oracle_solids", "oracle_faces_total", "faces_matched_strict",
    "faces_matched_halfcyl", "pct_faces_halfcyl", "issue83_step_halfcyl",
    "solids_paired", "parts_total", "parts_exported", "parts_failed",
    "wave6_faces_matched_halfcyl", "delta_vs_wave6",
    "dyn26_faces_matched_halfcyl", "delta_vs_dyn26",
    "movement_vs_wave6", "movement_vs_dyn26",
]
SUMMARY_HEADER = [
    "section", "key", "phase2_count", "phase2_fraction", "wave6_count",
    "wave6_fraction", "dyn26_count", "dyn26_fraction", "delta_vs_wave6",
    "delta_vs_dyn26",
]
GATES_HEADER = ["gate", "key", "measured", "target", "baseline", "passed",
                "note"]

#: Matched-face movement labels.
MOVEMENTS = ("improved", "unchanged", "regressed")


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def write_csv(path: Path, header: list[str],
              rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow([row.get(column, "") for column in header])


def fmt(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    return f"{value:.10g}"


def movement(delta: int) -> str:
    if delta > 0:
        return "improved"
    if delta < 0:
        return "regressed"
    return "unchanged"


def counts(rows: list[dict[str, str]],
           column: str = "count") -> dict[tuple[str, str], int]:
    return {(row["section"], row["key"]): int(row[column]) for row in rows}


def per_step_rows(rerun: list[dict[str, str]], wave6: list[dict[str, str]],
                  dyn26: list[dict[str, str]]) -> list[dict[str, object]]:
    """The re-run per-STEP row plus both matched-face comparisons."""
    wave6_by = {row["step_file"]: row for row in wave6}
    dyn26_by = {row["step_file"]: row for row in dyn26}
    steps = [row["step_file"] for row in rerun]
    missing = [step for step in steps
               if step not in wave6_by or step not in dyn26_by]
    if missing:
        raise SystemExit(f"STEP set differs from the baselines: {missing}")
    out: list[dict[str, object]] = []
    for row in rerun:
        step = row["step_file"]
        matched = int(row["faces_matched_halfcyl"])
        w6 = int(wave6_by[step]["faces_matched_halfcyl"])
        d26 = int(dyn26_by[step]["faces_matched_halfcyl"])
        merged: dict[str, object] = dict(row)
        merged.update({
            "pct_faces_halfcyl": fmt(float(row["pct_faces_halfcyl"])),
            "wave6_faces_matched_halfcyl": w6,
            "delta_vs_wave6": matched - w6,
            "dyn26_faces_matched_halfcyl": d26,
            "delta_vs_dyn26": matched - d26,
            "movement_vs_wave6": movement(matched - w6),
            "movement_vs_dyn26": movement(matched - d26),
        })
        out.append(merged)
    return out


def summary_rows(rerun: list[dict[str, str]], wave6: list[dict[str, str]],
                 dyn26: list[dict[str, str]]) -> list[dict[str, object]]:
    """Union of the three summaries with both count deltas."""
    phase2 = {(row["section"], row["key"]): row for row in rerun}
    w6 = {(row["section"], row["key"]): row for row in wave6}
    d26 = {(row["section"], row["key"]): row for row in dyn26}
    ordered = [(row["section"], row["key"]) for row in rerun]
    ordered += [key for key in ((row["section"], row["key"])
                                for row in wave6) if key not in phase2]
    ordered += [key for key in ((row["section"], row["key"])
                                for row in dyn26)
                if key not in phase2 and key not in w6]
    out: list[dict[str, object]] = []
    for section, key in ordered:
        p = phase2.get((section, key))
        w = w6.get((section, key))
        d = d26.get((section, key))
        # the wave-6 summary names its columns wave6_*, the other two count
        p_count = int(p["count"]) if p else 0
        w_count = int(w["wave6_count"]) if w else 0
        d_count = int(d["count"]) if d else 0
        out.append({
            "section": section,
            "key": key,
            "phase2_count": p_count,
            "phase2_fraction": p["fraction"] if p else "",
            "wave6_count": w_count,
            "wave6_fraction": w["wave6_fraction"] if w else "",
            "dyn26_count": d_count,
            "dyn26_fraction": d["fraction"] if d else "",
            "delta_vs_wave6": p_count - w_count,
            "delta_vs_dyn26": p_count - d_count,
        })
    return out


def gate_rows(per_step: list[dict[str, object]],
              rerun_summary: dict[tuple[str, str], int],
              wave6_summary: dict[tuple[str, str], int],
              dyn26_summary: dict[tuple[str, str], int]
              ) -> list[dict[str, object]]:
    """The three closed gates, every value read from the tables above."""
    frame_unaligned = rerun_summary[("unmatched_reason", "frame_unaligned")]
    offset = rerun_summary[("unmatched_reason", "offset_or_radius_mismatch")]
    angle = rerun_summary[("unmatched_reason", "angle_mismatch")]
    offset_angle = offset + angle
    wave6_offset_angle = (wave6_summary[("unmatched_reason", "offset_or_radius_mismatch")]
                          + wave6_summary[("unmatched_reason", "angle_mismatch")])
    dyn26_offset_angle = (dyn26_summary[("unmatched_reason", "offset_or_radius_mismatch")]
                          + dyn26_summary[("unmatched_reason", "angle_mismatch")])
    target = wave6_offset_angle // GATE2_TARGET_DIVISOR
    steps_over = rerun_summary[("verdict", "steps_over_50_halfcyl")]
    losing = sum(1 for row in per_step if int(row["delta_vs_wave6"]) < 0)
    return [
        {
            "gate": "gate1", "key": "frame_unaligned",
            "measured": frame_unaligned, "target": 0,
            "baseline": frame_unaligned,
            "passed": int(frame_unaligned == 0),
            "note": "identity-pose faces farther than 1 mm; a subset of the "
                    "pose problem, not a separate cause",
        },
        {
            "gate": "gate1", "key": "steps_losing_matched_faces",
            "measured": losing, "target": 0, "baseline": 0,
            "passed": int(losing == 0),
            "note": "STEPs whose half-cylinder matched faces fell below wave 6",
        },
        {
            "gate": "gate2", "key": "offset_plus_angle",
            "measured": offset_angle, "target": target,
            "baseline": dyn26_offset_angle,
            "passed": int(offset_angle <= target),
            "note": f"target = half of wave-6 {wave6_offset_angle} "
                    "(pose dominant); baseline = dyn-26 "
                    f"{dyn26_offset_angle} (weak floor)",
        },
        {
            "gate": "gate2", "key": "offset_plus_angle_vs_floor",
            "measured": offset_angle, "target": dyn26_offset_angle,
            "baseline": dyn26_offset_angle,
            "passed": int(offset_angle <= dyn26_offset_angle),
            "note": "weak floor: at or below the dyn-26 baseline",
        },
        {
            "gate": "gate3", "key": "steps_over_50_halfcyl",
            "measured": steps_over, "target": ISSUE83_NEED, "baseline": 0,
            "passed": int(steps_over >= ISSUE83_NEED),
            "note": "Issue #83 needs >50% faces in at least 5 of 9 STEPs; "
                    "the 5.04% ceiling means the paired population must grow",
        },
    ]


def build(per_step_path: Path, summary_path: Path,
          out_dir: Path = DATA,
          wave6_step_path: Path = WAVE6_PER_STEP,
          wave6_summary_path: Path = WAVE6_SUMMARY,
          dyn26_step_path: Path = DYN26_PER_STEP,
          dyn26_summary_path: Path = DYN26_SUMMARY) -> dict[str, int]:
    rerun_step = read_rows(per_step_path)
    rerun_summary_rows = read_rows(summary_path)
    wave6_step = read_rows(wave6_step_path)
    wave6_summary = read_rows(wave6_summary_path)
    dyn26_step = read_rows(dyn26_step_path)
    dyn26_summary = read_rows(dyn26_summary_path)

    per_step = per_step_rows(rerun_step, wave6_step, dyn26_step)
    summary = summary_rows(rerun_summary_rows, wave6_summary, dyn26_summary)
    gates = gate_rows(per_step, counts(rerun_summary_rows),
                      counts(wave6_summary, "wave6_count"),
                      counts(dyn26_summary))

    write_csv(out_dir / OUT_PER_STEP.name, PER_STEP_HEADER, per_step)
    write_csv(out_dir / OUT_SUMMARY.name, SUMMARY_HEADER, summary)
    write_csv(out_dir / OUT_GATES.name, GATES_HEADER, gates)
    return {
        "steps": len(per_step),
        "summary": len(summary),
        "gates": len(gates),
        "gates_passed": sum(int(row["passed"]) for row in gates),
    }


# ---------------------------------------------------------------------------
# Selftest: synthetic 9-STEP rerun through the three tables
# ---------------------------------------------------------------------------


def _fixture(matched: list[int]
             ) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    steps: list[dict[str, str]] = []
    offset = angle = frame = 0
    for index, faces in enumerate(matched):
        step = f"STEP-{index}"
        total = 100
        steps.append({
            "step_file": step, "oracle_solids": "1",
            "oracle_faces_total": str(total),
            "faces_matched_strict": str(max(0, faces - 2)),
            "faces_matched_halfcyl": str(faces),
            "pct_faces_halfcyl": fmt(100.0 * faces / total),
            "issue83_step_halfcyl": str(int(100.0 * faces / total > 50.0)),
            "solids_paired": "1", "parts_total": "1", "parts_exported": "1",
            "parts_failed": "0",
        })
        # one offset, one angle and one frame face per STEP keeps the
        # taxonomy sum well-defined for the selftest
        offset += 1
        angle += 1
        frame += 1
    summary_rows_ = [
        {"section": "verdict", "key": "steps_over_50_halfcyl",
         "count": str(sum(1 for faces in matched if faces > 50)),
         "fraction": ""},
        {"section": "faces", "key": "matched_halfcyl",
         "count": str(sum(matched)), "fraction": ""},
        {"section": "unmatched_reason", "key": "offset_or_radius_mismatch",
         "count": str(offset), "fraction": ""},
        {"section": "unmatched_reason", "key": "angle_mismatch",
         "count": str(angle), "fraction": ""},
        {"section": "unmatched_reason", "key": "frame_unaligned",
         "count": str(frame), "fraction": ""},
    ]
    return steps, summary_rows_


def _summary_fixture(offset_angle: int, steps_over: int,
                     count_key: str = "count",
                     fraction_key: str = "fraction") -> list[dict[str, str]]:
    def row(section: str, key: str, count: int) -> dict[str, str]:
        return {"section": section, "key": key, count_key: str(count),
                fraction_key: ""}
    return [
        row("verdict", "steps_over_50_halfcyl", steps_over),
        row("unmatched_reason", "offset_or_radius_mismatch",
            offset_angle // 2),
        row("unmatched_reason", "angle_mismatch",
            offset_angle - offset_angle // 2),
        row("unmatched_reason", "frame_unaligned", 0),
    ]


def run_selftest() -> int:
    rerun_step, rerun_summary = _fixture([60] * 5 + [40] * 4)
    wave6_step, _ = _fixture([45] * 9)
    dyn26_step, _ = _fixture([30] * 9)
    with tempfile.TemporaryDirectory(prefix="dyn130-phase2-") as tmp:
        directory = Path(tmp)
        inputs = {
            "rerun-step.csv": (PER_STEP_HEADER, rerun_step),
            "rerun-sum.csv": (["section", "key", "count", "fraction"],
                              rerun_summary),
            "w6-step.csv": (PER_STEP_HEADER, wave6_step),
            "w6-sum.csv": (["section", "key", "wave6_count", "wave6_fraction"],
                           _summary_fixture(20, 0, "wave6_count",
                                            "wave6_fraction")),
            "d26-step.csv": (PER_STEP_HEADER, dyn26_step),
            "d26-sum.csv": (["section", "key", "count", "fraction"],
                            _summary_fixture(16, 0)),
        }
        for name, (header, rows) in inputs.items():
            (directory / name).write_text(_write_text(header, rows),
                                          encoding="utf-8")
        result = build(
            directory / "rerun-step.csv", directory / "rerun-sum.csv",
            directory, directory / "w6-step.csv", directory / "w6-sum.csv",
            directory / "d26-step.csv", directory / "d26-sum.csv")
        if result["steps"] != 9:
            raise AssertionError(f"selftest: expected 9 STEP rows, {result}")
        gates = {(row["gate"], row["key"]): row for row in
                 read_rows(directory / OUT_GATES.name)}
        if int(gates[("gate3", "steps_over_50_halfcyl")]["measured"]) != 5:
            raise AssertionError("selftest: gate 3 count drift")
        if int(gates[("gate2", "offset_plus_angle")]["measured"]) != 18:
            raise AssertionError("selftest: gate 2 count drift")
        if int(gates[("gate2", "offset_plus_angle")]["target"]) != 10:
            raise AssertionError("selftest: gate 2 target drift")
        if int(gates[("gate1", "frame_unaligned")]["measured"]) != 9:
            raise AssertionError("selftest: gate 1 count drift")
        per_step = read_rows(directory / OUT_PER_STEP.name)
        if [int(row["delta_vs_wave6"]) for row in per_step] != [15] * 5 + [-5] * 4:
            raise AssertionError("selftest: per-STEP delta drift")
    print("selftest ok: per-step, summary and gate tables round trip")
    return 0


def _write_text(header: list[str], rows: list[dict[str, str]]) -> str:
    lines = [",".join(header)]
    lines += [",".join(str(row.get(column, "")) for column in header)
              for row in rows]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_dyn130_phase2_csvs",
        description="Re-aggregate the dyn-130 phase-2 Issue #83 re-run.")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--per-step", type=Path,
                        help="phase-2 runtime per-STEP verdict CSV")
    parser.add_argument("--summary", type=Path,
                        help="phase-2 runtime summary CSV")
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    if args.selftest:
        return run_selftest()
    if args.per_step is None or args.summary is None:
        parser.error("--per-step and --summary are required")
    result = build(args.per_step, args.summary, args.out_dir)
    print("dyn-130 phase2: {steps} STEP rows, {summary} summary rows, "
          "{gates_passed}/{gates} gates passed".format(**result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
