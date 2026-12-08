#!/usr/bin/env python3
"""Build the dyn-51 wave-6 Issue #83 CATIA face-fidelity CSVs (post cp-08c).

Re-evaluates Issue #83 on the same nine TR-1700 reference STEPs as the
dyn-26 verdict (``issue83_verdict.py``) on the current tree, after cones
(cp-08a), sphere/torus (cp-08b), shell closure (dyn-28) and
revolution/B-spline (cp-08c), and writes three committed CSVs:

* ``issue83-wave6-per-step.csv`` -- the post-cp-08c per-STEP verdict table
  (the 23 dyn-26 columns) plus the dyn-26/delta/movement comparison
  columns;
* ``issue83-wave6-summary.csv`` -- long format
  ``section,key,wave6_count,wave6_fraction,dyn26_count,dyn26_fraction,delta_count``
  over the same sections/keys as the dyn-26 verdict summary;
* ``issue83-wave6-vs-dyn26.csv`` -- long format
  ``scope,key,metric,wave6,dyn26,delta`` with the per-STEP and aggregate
  deltas.

The evaluation writes its runtime per-step/summary CSVs, the parts JSONL
and every emitted STEP under ``--out-dir`` (outside the checkout); the
committed dyn-26 verdict CSVs are only ever read.  ``--skip-evaluate``
rebuilds from an existing runtime directory.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DATA = ROOT / "docs" / "evidence" / "data"
sys.path.insert(0, str(HERE))

import issue83_verdict as v  # noqa: E402

DYN26_PER_STEP = DATA / "issue83-verdict-per-step.csv"
DYN26_SUMMARY = DATA / "issue83-verdict-summary.csv"
OUT_PER_STEP = DATA / "issue83-wave6-per-step.csv"
OUT_SUMMARY = DATA / "issue83-wave6-summary.csv"
OUT_VS_DYN26 = DATA / "issue83-wave6-vs-dyn26.csv"

RUNS = Path.home() / ".local" / "state" / "catpart-parser" / "coding-plan" / "runs"
DEFAULT_OUT_DIR = RUNS / "dyn-51"
DEFAULT_ORACLE = RUNS / "dyn-26" / "oracle_solids.jsonl"
DEFAULT_W9_DIR = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "w9-sub"
    / "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20"
)

#: Columns appended to the dyn-26 per-STEP verdict table.
PER_STEP_EXTRA_HEADER = [
    "dyn26_faces_matched_strict",
    "dyn26_faces_matched_halfcyl",
    "dyn26_pct_faces_halfcyl",
    "delta_faces_matched_strict",
    "delta_faces_matched_halfcyl",
    "delta_pct_faces_halfcyl",
    "dyn26_parts_exported",
    "dyn26_parts_failed",
    "delta_parts_exported",
    "delta_parts_failed",
    "movement",
]
WAVE6_PER_STEP_HEADER = list(v.PER_STEP_HEADER) + PER_STEP_EXTRA_HEADER
WAVE6_SUMMARY_HEADER = [
    "section",
    "key",
    "wave6_count",
    "wave6_fraction",
    "dyn26_count",
    "dyn26_fraction",
    "delta_count",
]
VS_DYN26_HEADER = ["scope", "key", "metric", "wave6", "dyn26", "delta"]

#: Per-STEP metrics compared in ``issue83-wave6-vs-dyn26.csv``.
STEP_METRICS = (
    "faces_matched_strict",
    "faces_matched_halfcyl",
    "pct_faces_halfcyl",
    "solids_paired",
    "parts_exported",
    "parts_failed",
)
#: Integer-only STEP metrics (everything but the percentage).
STEP_INT_METRICS = tuple(m for m in STEP_METRICS if not m.startswith("pct_"))
VERDICT_VS_KEYS = ("steps_over_50_strict", "steps_over_50_halfcyl",
                   "issue83_halfcyl")
UPPER_BOUND_KEYS = (
    "unmatched_bspline_faces",
    "unmatched_conic_faces",
    "steps_over_50_if_bspline_supported",
    "steps_over_50_if_conic_supported",
    "steps_over_50_if_bspline_and_conic_supported",
)

MOVEMENTS = ("improved", "unchanged", "regressed")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def read_csv_rows(path: Path) -> list[dict[str, str]]:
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


def summary_counts(rows: list[dict[str, str]]) -> dict[tuple[str, str], int]:
    return {(row["section"], row["key"]): int(row["count"]) for row in rows}


def _fmt(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    return v.fmt_number(float(value))


def movement(delta_matched: int) -> str:
    if delta_matched > 0:
        return "improved"
    if delta_matched < 0:
        return "regressed"
    return "unchanged"


# ---------------------------------------------------------------------------
# Committed tables
# ---------------------------------------------------------------------------


def per_step_rows(runtime_rows: list[dict[str, str]],
                  dyn26_rows: list[dict[str, str]]) -> list[dict[str, object]]:
    """Append the dyn-26 comparison columns to each runtime STEP row."""
    dyn26_by_step = {row["step_file"]: row for row in dyn26_rows}
    missing = [row["step_file"] for row in runtime_rows
               if row["step_file"] not in dyn26_by_step]
    extra = sorted(set(dyn26_by_step) - {row["step_file"] for row in runtime_rows})
    if missing or extra:
        raise SystemExit(f"STEP set differs from dyn-26 (missing={missing}, "
                         f"extra={extra})")
    out: list[dict[str, object]] = []
    for row in runtime_rows:
        before = dyn26_by_step[row["step_file"]]
        w_strict = int(row["faces_matched_strict"])
        w_half = int(row["faces_matched_halfcyl"])
        w_pct = float(row["pct_faces_halfcyl"])
        w_exp = int(row["parts_exported"])
        w_fail = int(row["parts_failed"])
        d_strict = int(before["faces_matched_strict"])
        d_half = int(before["faces_matched_halfcyl"])
        d_pct = float(before["pct_faces_halfcyl"])
        d_exp = int(before["parts_exported"])
        d_fail = int(before["parts_failed"])
        merged: dict[str, object] = dict(row)
        merged.update({
            "dyn26_faces_matched_strict": d_strict,
            "dyn26_faces_matched_halfcyl": d_half,
            "dyn26_pct_faces_halfcyl": v.fmt_number(d_pct),
            "delta_faces_matched_strict": w_strict - d_strict,
            "delta_faces_matched_halfcyl": w_half - d_half,
            "delta_pct_faces_halfcyl": v.fmt_number(w_pct - d_pct),
            "dyn26_parts_exported": d_exp,
            "dyn26_parts_failed": d_fail,
            "delta_parts_exported": w_exp - d_exp,
            "delta_parts_failed": w_fail - d_fail,
            "movement": movement(w_half - d_half),
        })
        out.append(merged)
    return out


def summary_rows(runtime_rows: list[dict[str, str]],
                 dyn26_rows: list[dict[str, str]]) -> list[dict[str, object]]:
    """Union of both summaries with the delta (missing side counts as 0)."""
    wave6 = {(row["section"], row["key"]): row for row in runtime_rows}
    dyn26 = {(row["section"], row["key"]): row for row in dyn26_rows}
    ordered = [(row["section"], row["key"]) for row in runtime_rows]
    ordered += [key for key in ((row["section"], row["key"])
                                for row in dyn26_rows) if key not in wave6]
    out: list[dict[str, object]] = []
    for section, key in ordered:
        w = wave6.get((section, key))
        d = dyn26.get((section, key))
        w_count = int(w["count"]) if w else 0
        d_count = int(d["count"]) if d else 0
        out.append({
            "section": section,
            "key": key,
            "wave6_count": w_count,
            "wave6_fraction": w["fraction"] if w else "",
            "dyn26_count": d_count,
            "dyn26_fraction": d["fraction"] if d else "",
            "delta_count": w_count - d_count,
        })
    return out


def _metric_value(row: dict[str, str], column: str) -> int | float:
    return float(row[column]) if column.startswith("pct_") else int(row[column])


def build_vs_rows(
    wave6_per_step: list[dict[str, object]],
    dyn26_per_step: list[dict[str, str]],
    wave6_summary: dict[tuple[str, str], int],
    dyn26_summary: dict[tuple[str, str], int],
) -> list[dict[str, object]]:
    """One row per compared metric: ``wave6, dyn26, delta``."""
    dyn26_by_step = {row["step_file"]: row for row in dyn26_per_step}
    rows: list[dict[str, object]] = []

    def add(scope: str, key: str, metric: str,
            wave6: int | float, dyn26: int | float) -> None:
        delta = wave6 - dyn26
        rows.append({
            "scope": scope, "key": key, "metric": metric,
            "wave6": _fmt(wave6), "dyn26": _fmt(dyn26), "delta": _fmt(delta),
        })

    for row in wave6_per_step:
        step = str(row["step_file"])
        before = dyn26_by_step[step]
        for metric in STEP_METRICS:
            add("STEP", step, metric, _metric_value(row, metric),
                _metric_value(before, metric))

    for metric in STEP_METRICS:
        if metric in STEP_INT_METRICS:
            w_total = sum(int(row[metric]) for row in wave6_per_step)
            d_total = sum(int(row[metric]) for row in dyn26_per_step)
        else:
            w_faces = sum(int(row["oracle_faces_total"]) for row in wave6_per_step)
            d_faces = sum(int(row["oracle_faces_total"]) for row in dyn26_per_step)
            w_total = (100.0 * sum(int(row["faces_matched_halfcyl"])
                                  for row in wave6_per_step) / w_faces
                       if w_faces else 0.0)
            d_total = (100.0 * sum(int(row["faces_matched_halfcyl"])
                                  for row in dyn26_per_step) / d_faces
                       if d_faces else 0.0)
        add("TOTAL", "all_steps", metric, w_total, d_total)

    for key in VERDICT_VS_KEYS:
        add("VERDICT", key, "count", wave6_summary.get(("verdict", key), 0),
            dyn26_summary.get(("verdict", key), 0))

    for section, scope, keys in (
        ("part_failure", "PART_FAILURE", None),
        ("unmatched_reason", "UNMATCHED_REASON", list(v.UNMATCHED_REASONS)),
        ("unmatched_surface", "UNMATCHED_SURFACE", list(v.SURFACE_ORDER)),
        ("upper_bound", "UPPER_BOUND", list(UPPER_BOUND_KEYS)),
    ):
        if keys is None:
            keys = sorted({key for sect, key in wave6_summary if sect == section}
                          | {key for sect, key in dyn26_summary if sect == section})
        for key in keys:
            add(scope, key, "count", wave6_summary.get((section, key), 0),
                dyn26_summary.get((section, key), 0))
    return rows


def build_from_runtime(
    runtime_per_step: Path,
    runtime_summary: Path,
    dyn26_per_step: Path,
    dyn26_summary: Path,
    out_per_step: Path,
    out_summary: Path,
    out_vs: Path,
) -> dict[str, int]:
    """Read the runtime CSVs and write the three committed wave-6 CSVs."""
    runtime_step = read_csv_rows(runtime_per_step)
    runtime_sum = read_csv_rows(runtime_summary)
    dyn26_step = read_csv_rows(dyn26_per_step)
    dyn26_sum = read_csv_rows(dyn26_summary)

    wave6_per_step = per_step_rows(runtime_step, dyn26_step)
    wave6_summary = summary_rows(runtime_sum, dyn26_sum)
    vs = build_vs_rows(wave6_per_step, dyn26_step,
                       summary_counts(runtime_sum), summary_counts(dyn26_sum))

    write_csv(out_per_step, WAVE6_PER_STEP_HEADER, wave6_per_step)
    write_csv(out_summary, WAVE6_SUMMARY_HEADER, wave6_summary)
    write_csv(out_vs, VS_DYN26_HEADER, vs)
    return {
        "steps": len(wave6_per_step),
        "summary": len(wave6_summary),
        "vs": len(vs),
        "improved": sum(1 for row in wave6_per_step
                        if row["movement"] == "improved"),
        "regressed": sum(1 for row in wave6_per_step
                         if row["movement"] == "regressed"),
        "unchanged": sum(1 for row in wave6_per_step
                         if row["movement"] == "unchanged"),
    }


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def evaluate(out_dir: Path, w9_dir: Path, oracle_jsonl: Path,
             part_timeout_s: float, resume: bool,
             extra_args: list[str] | None = None) -> None:
    """Run the dyn-26 verdict harness into ``out_dir`` (runtime only)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    argv = [
        sys.executable, str(HERE / "issue83_verdict.py"),
        "--w9-dir", str(w9_dir),
        "--oracle-jsonl", str(oracle_jsonl),
        "--out-dir", str(out_dir),
        "--per-step-csv", str(out_dir / "issue83-verdict-per-step.csv"),
        "--summary-csv", str(out_dir / "issue83-verdict-summary.csv"),
        "--part-timeout-s", str(part_timeout_s),
    ]
    if resume:
        argv.append("--resume")
    argv.extend(extra_args or [])
    print("evaluate:", " ".join(argv), file=sys.stderr)
    subprocess.run(argv, cwd=ROOT, check=True)


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _fixture(matched_by_step: list[int],
             refusal: str = "unsupported-surface:CONICAL_SURFACE"
             ) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """A consistent 9-STEP verdict fixture (per-step rows + unmatched)."""
    rows: list[dict] = []
    unmatched: list[tuple[str, str, str]] = []
    for index, matched in enumerate(matched_by_step):
        step = f"STEP-{index}"
        total = 100
        raw = {
            "step_file": step, "oracle_solids": 1, "oracle_faces_total": total,
            "faces_matched_strict": max(0, matched - 2),
            "faces_matched_halfcyl": matched,
            "solids_paired": 1, "solids_complete_strict": 0,
            "solids_complete_equiv": 0,
        }
        step_unmatched = []
        for face_index in range(total - matched):
            if face_index % 4 == 0:
                entity, reason = "B_SPLINE_SURFACE_WITH_KNOTS", \
                    "unsupported_surface_type"
            elif face_index % 4 == 1:
                entity, reason = "CONICAL_SURFACE", "angle_mismatch"
            elif face_index % 4 == 2:
                entity, reason = "PLANE", "offset_or_radius_mismatch"
            else:
                entity, reason = "CYLINDRICAL_SURFACE", \
                    "extra_or_missing_face_count"
            step_unmatched.append((step, entity, reason))
        parts = [
            {"stem": f"part{index}", "status": "exported", "refusal": None},
            {"stem": f"fail{index}", "status": "refused", "refusal": refusal},
            {"stem": f"err{index}", "status": "error",
             "refusal": "no-closed-shell"},
        ]
        rows.append(v.finalize_step_row(raw, step_unmatched, parts))
        unmatched.extend(step_unmatched)
    return rows, unmatched


def run_selftest() -> int:
    wave6_rows, wave6_unmatched = _fixture([60] * 5 + [40] * 4)
    dyn26_rows, dyn26_unmatched = _fixture([45] * 9, refusal="unfitted-faces")
    with tempfile.TemporaryDirectory(prefix="issue83-wave6-") as tmp:
        directory = Path(tmp)
        v.write_per_step_csv(directory / "w6-step.csv", wave6_rows)
        v.write_summary_csv(directory / "w6-sum.csv",
                            v.build_summary(wave6_rows, wave6_unmatched))
        v.write_per_step_csv(directory / "d26-step.csv", dyn26_rows)
        v.write_summary_csv(directory / "d26-sum.csv",
                            v.build_summary(dyn26_rows, dyn26_unmatched))
        counts = build_from_runtime(
            directory / "w6-step.csv", directory / "w6-sum.csv",
            directory / "d26-step.csv", directory / "d26-sum.csv",
            directory / "out-step.csv", directory / "out-sum.csv",
            directory / "out-vs.csv")
        if (counts["steps"], counts["improved"], counts["regressed"],
                counts["unchanged"]) != (9, 5, 4, 0):
            raise AssertionError(f"selftest: unexpected movement {counts}")
        per_step = read_csv_rows(directory / "out-step.csv")
        expected = [15] * 5 + [-5] * 4
        if [int(row["delta_faces_matched_halfcyl"]) for row in per_step] != expected:
            raise AssertionError("selftest: per-STEP delta drift")
        summary = {(row["section"], row["key"]): row
                   for row in read_csv_rows(directory / "out-sum.csv")}
        row = summary[("verdict", "steps_over_50_halfcyl")]
        if int(row["wave6_count"]) != 5 or int(row["dyn26_count"]) != 0:
            raise AssertionError("selftest: verdict summary drift")
        if int(row["delta_count"]) != 5:
            raise AssertionError("selftest: verdict delta drift")
        vs = {(row["scope"], row["key"], row["metric"]): row
              for row in read_csv_rows(directory / "out-vs.csv")}
        if int(vs[("TOTAL", "all_steps", "faces_matched_halfcyl")]["delta"]) != 55:
            raise AssertionError("selftest: vs-dyn26 total delta drift")
    print("selftest ok: per-step, summary and vs-dyn26 deltas round trip")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_issue83_wave6_csvs",
        description="Re-evaluate Issue #83 post cp-08c and build the dyn-51 "
                    "comparison CSVs.")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--skip-evaluate", action="store_true",
                        help="rebuild the CSVs from an existing runtime dir")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR,
                        help="runtime output root (outside the checkout)")
    parser.add_argument("--runtime-dir", type=Path,
                        help="where the runtime verdict CSVs live "
                             "(default: --out-dir)")
    parser.add_argument("--w9-dir", type=Path, default=DEFAULT_W9_DIR)
    parser.add_argument("--oracle-jsonl", type=Path, default=DEFAULT_ORACLE)
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--dyn26-per-step", type=Path, default=DYN26_PER_STEP)
    parser.add_argument("--dyn26-summary", type=Path, default=DYN26_SUMMARY)
    parser.add_argument("--out-per-step", type=Path, default=OUT_PER_STEP)
    parser.add_argument("--out-summary", type=Path, default=OUT_SUMMARY)
    parser.add_argument("--out-vs", type=Path, default=OUT_VS_DYN26)
    parser.add_argument("--step", action="append",
                        help="debug: pass through to issue83_verdict")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.selftest:
        return run_selftest()
    runtime_dir = args.runtime_dir or args.out_dir
    if not args.skip_evaluate:
        extra = []
        for step in args.step or ():
            extra.extend(["--step", step])
        evaluate(args.out_dir, args.w9_dir, args.oracle_jsonl,
                 args.part_timeout_s, args.resume, extra)
    counts = build_from_runtime(
        runtime_dir / "issue83-verdict-per-step.csv",
        runtime_dir / "issue83-verdict-summary.csv",
        args.dyn26_per_step, args.dyn26_summary,
        args.out_per_step, args.out_summary, args.out_vs)
    print("wrote {steps} STEP rows, {summary} summary rows, {vs} vs-dyn26 rows "
          "(improved {improved}, regressed {regressed}, unchanged "
          "{unchanged})".format(**counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
