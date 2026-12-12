#!/usr/bin/env python3
"""Profile dyn-125 exact-STEP timeout parts and write a per-stage CSV.

This is a small driver around the existing dyn-40 emitter profiler. It selects
the five ``error,timeout`` rows from the committed dyn-125 Dev CSV, runs each
serially with a 300-second cap, then joins stage/function timings to the best
committed triangle census available for that part. Triangle counts are
historical census values, not counts observed inside a timed-out dyn-125 run.

Example (on the build VM)::

    PYTHONPATH=src:scripts/triage .venv/bin/python \
      scripts/triage/profile_dyn143_exact_timeouts.py run \
      --corpus-root "$HOME/dev/catpart-corpus" \
      --python "$HOME/.local/share/catpart-occ/bin/python" \
      --state-dir .runtime/dyn-143 --run-jsonl .runtime/dyn-143/run.jsonl

The default interpreter should be the OCCT venv interpreter on the VM. The
stage/function hooks are the instrumentation in ``profile_emitter_timeouts``;
this script does not edit production source.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS_CSV = DATA / "dyn-125-dev-parts.csv"
TRIAGE = ROOT / "scripts" / "triage"
PROFILE_RUNNER = TRIAGE / "profile_emitter_timeouts.py"
TRIANGLE_CENSUS = DATA / "w4-open-rate-files.csv"
RESIDUE_CSV = DATA / "dyn-131-residue-parts.csv"
OUT_CSV = DATA / "dyn-143-exact-timeouts.csv"

FIELDS = (
    "part_id",
    "status",
    "timed_out",
    "timeout_stage",
    "record_kind",
    "stage",
    "function",
    "seconds",
    "triangles",
    "triangle_source",
    "profiler",
)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if path.is_file():
        with path.open(encoding="utf-8") as handle:
            rows.extend(json.loads(line) for line in handle if line.strip())
    return rows


def _triangle_counts() -> dict[str, tuple[str, str]]:
    # Prefer the dyn-131 dyn-28 census where it has a value. Fall back to the
    # committed dyn-04 mesh census; its short SHA is unique in that dataset.
    counts: dict[str, tuple[str, str]] = {}
    for row in _read_csv(TRIANGLE_CENSUS):
        short_id = row["sha16"]
        count = row.get("triangles", "")
        # BLANK rows are not measured meshes: don't turn their zero-filled
        # counter into a claim that the profiled input had no triangles.
        if count and row.get("open kind") == "MESH":
            counts[short_id] = (count, "dyn-04 w4-open-rate-files.csv")
    for row in _read_csv(RESIDUE_CSV):
        count = row.get("dyn28_n_triangles", "")
        if count:
            counts[row["sha256"][:16]] = (count, "dyn-131 dyn-28 census")
    return counts


def _timeout_parts() -> list[dict[str, str]]:
    rows = [
        row
        for row in _read_csv(PARTS_CSV)
        if row.get("status") == "error" and row.get("primary_cause") == "timeout"
    ]
    rows.sort(key=lambda row: row["sha256"])
    if len(rows) != 5:
        raise SystemExit(f"expected five dyn-125 error,timeout rows, found {len(rows)}")
    return rows


def _run(args: argparse.Namespace) -> None:
    parts = _timeout_parts()
    run_jsonl = Path(args.run_jsonl)
    run_jsonl.parent.mkdir(parents=True, exist_ok=True)
    if run_jsonl.exists():
        run_jsonl.unlink()
    command = [
        args.python,
        str(PROFILE_RUNNER),
        "run",
        "--parts-csv",
        str(PARTS_CSV),
        "--corpus-root",
        args.corpus_root,
        "--selection",
        "manual",
        "--out-jsonl",
        str(run_jsonl),
        "--state-dir",
        args.state_dir,
        "--timeout-s",
        str(args.timeout_s),
        "--grace-s",
        str(args.grace_s),
        "--profiler",
        args.profiler,
        "--arm",
        "dyn-143",
        "--no-lock",
    ]
    for row in parts:
        command.extend(("--part-id", row["sha256"][:12]))
    subprocess.run(command, cwd=ROOT, check=True)
    _write_csv(args)


def _write_csv(args: argparse.Namespace) -> None:
    part_ids = {row["sha256"] for row in _timeout_parts()}
    triangles = _triangle_counts()
    run_rows = {row.get("part_id"): row for row in _read_jsonl(Path(args.run_jsonl))}
    missing = sorted(part_ids - set(run_rows))
    if missing:
        raise SystemExit(f"profile JSONL lacks rows for {missing}")

    output = Path(args.out_csv)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for part_id in sorted(part_ids):
            profile = run_rows[part_id]
            triangle_count, triangle_source = triangles.get(
                part_id[:16], ("", "unavailable")
            )
            common = {
                "part_id": part_id,
                "status": profile.get("status", ""),
                "timed_out": str(bool(profile.get("timed_out"))).lower(),
                "timeout_stage": profile.get("timeout_stage") or "",
                "triangles": triangle_count,
                "triangle_source": triangle_source,
                "profiler": profile.get("profiler", ""),
            }
            stages = profile.get("stages") or []
            functions = profile.get("functions") or []
            if not stages and not functions:
                writer.writerow({**common, "record_kind": "no-stage-sample"})
            for stage in stages:
                writer.writerow(
                    {
                        **common,
                        "record_kind": "stage",
                        "stage": stage.get("stage", ""),
                        "seconds": f"{float(stage.get('total_ms', 0)) / 1000:.6f}",
                    }
                )
            for function in functions:
                writer.writerow(
                    {
                        **common,
                        "record_kind": "function-inclusive",
                        "stage": "",
                        "function": f"{function.get('function', '')} ({function.get('file', '')}:{function.get('line', '')})",
                        "seconds": f"{float(function.get('cum_s', 0)):.6f}",
                    }
                )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run profiling and write per-part CSV")
    run.add_argument("--corpus-root", default="/home/alan/dev/catpart-corpus")
    run.add_argument("--python", default=sys.executable)
    run.add_argument("--state-dir", default=".runtime/dyn-143")
    run.add_argument("--run-jsonl", default=".runtime/dyn-143/run.jsonl")
    run.add_argument("--out-csv", default=str(OUT_CSV))
    run.add_argument("--timeout-s", type=float, default=300.0)
    run.add_argument("--grace-s", type=float, default=30.0)
    run.add_argument("--profiler", choices=("stages", "cprofile", "pyspy"), default="cprofile")
    run.set_defaults(func=_run)
    aggregate = sub.add_parser("csv", help="build CSV from a completed run JSONL")
    aggregate.add_argument("--run-jsonl", default=".runtime/dyn-143/run.jsonl")
    aggregate.add_argument("--out-csv", default=str(OUT_CSV))
    aggregate.set_defaults(func=_write_csv)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
