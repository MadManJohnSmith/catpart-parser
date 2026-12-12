#!/usr/bin/env python3
"""Independent arithmetic recount of the committed dyn-148 emitter CSVs.

The stage totals are recomputed from the row-level stage timer CSV. Function
totals are transcribed from the committed aggregate hotspots CSV because the
underlying per-part cProfile/py-spy rows are not committed. The output makes
that evidence boundary explicit and includes a row for every part/stage pair.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
STAGE_TIMES = DATA / "emitter-timeouts-stage-times.csv"
HOTSPOTS = DATA / "emitter-timeouts-hotspots.csv"
OUT = DATA / "dyn-187-dyn148-recount-checks.csv"
PART_OUT = DATA / "dyn-187-dyn148-recount-by-part-stage.csv"
STAGE_OUT = DATA / "dyn-187-dyn148-recount-by-stage.csv"
SELECTIONS = {"timeouts", "slow-sample"}
TOLERANCE_S = 0.001


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage-times", type=Path, default=STAGE_TIMES)
    parser.add_argument("--hotspots", type=Path, default=HOTSPOTS)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--part-out", type=Path, default=PART_OUT)
    parser.add_argument("--stage-out", type=Path, default=STAGE_OUT)
    args = parser.parse_args()

    stage_fields, stage_rows = read_csv(args.stage_times)
    hotspot_fields, hotspot_rows = read_csv(args.hotspots)
    checks: list[dict[str, str]] = []

    def add(kind: str, key: str, metric: str, expected: object,
            observed: object, result: str | None = None) -> None:
        expected_s, observed_s = str(expected), str(observed)
        if result is None:
            try:
                match = math.isclose(float(expected_s), float(observed_s),
                                     rel_tol=0.0, abs_tol=TOLERANCE_S)
            except ValueError:
                match = expected_s == observed_s
            result = "MATCH" if match else "MISMATCH"
        checks.append({
            "check_id": f"C{len(checks) + 1:04d}", "kind": kind,
            "key": key, "metric": metric, "expected": expected_s,
            "observed": observed_s, "result": result,
        })

    add("input", args.stage_times.name, "sha256", "committed-input",
        sha256(args.stage_times), "RECORDED")
    add("input", args.hotspots.name, "sha256", "committed-input",
        sha256(args.hotspots), "RECORDED")
    add("schema", args.stage_times.name, "required-columns",
        "part_id,selection,stage,calls,total_ms",
        ",".join(c for c in ("part_id", "selection", "stage", "calls", "total_ms")
                  if c in stage_fields))
    add("schema", args.hotspots.name, "required-columns",
        "rank,kind,hotspot,stage,sources,parts,inclusive_s,self_s",
        ",".join(c for c in ("rank", "kind", "hotspot", "stage", "sources",
                            "parts", "inclusive_s", "self_s")
                  if c in hotspot_fields))

    selected = [r for r in stage_rows if r["selection"] in SELECTIONS]
    per_stage: dict[str, dict[str, float | int | set[str]]] = {}
    per_part_stage: dict[tuple[str, str], dict[str, float | int]] = {}
    for row in selected:
        stage, part = row["stage"], row["part_id"]
        calls, total_ms = int(row["calls"]), float(row["total_ms"])
        aggregate = per_stage.setdefault(stage, {"calls": 0, "total_ms": 0.0,
                                                  "parts": set()})
        aggregate["calls"] = int(aggregate["calls"]) + calls
        aggregate["total_ms"] = float(aggregate["total_ms"]) + total_ms
        part_set = aggregate["parts"]
        assert isinstance(part_set, set)
        part_set.add(part)
        part_aggregate = per_part_stage.setdefault((part, stage),
                                                    {"calls": 0, "total_ms": 0.0})
        part_aggregate["calls"] = int(part_aggregate["calls"]) + calls
        part_aggregate["total_ms"] = float(part_aggregate["total_ms"]) + total_ms

    hotspots_by_stage = {
        row["stage"]: row for row in hotspot_rows if row["kind"] == "stage"
    }
    for stage, values in sorted(per_stage.items()):
        seconds = float(values["total_ms"]) / 1000
        calls = int(values["calls"])
        parts = len(values["parts"])
        add("stage-recount", stage, "inclusive_s_from_stage_rows", "derived",
            f"{seconds:.9f}", "RECORDED")
        add("stage-recount", stage, "calls_from_stage_rows", "derived", calls,
            "RECORDED")
        add("stage-recount", stage, "distinct_parts_from_stage_rows", "derived",
            parts, "RECORDED")
        claimed = hotspots_by_stage.get(stage)
        if claimed is None:
            add("stage-compare", stage, "hotspot_row_present", True, False)
            continue
        add("stage-compare", stage, "inclusive_s", f"{seconds:.9f}",
            claimed["inclusive_s"])
        add("stage-compare", stage, "parts", parts, claimed["parts"],
            "MATCH" if parts == int(claimed["parts"]) else "MISMATCH")
        # The hotspot CSV's stage note encodes the actual stage-call total.
        note_calls = ""
        note = claimed.get("note", "")
        if "calls" in note:
            note_calls = note.rsplit("calls", 1)[0].rsplit(",", 1)[-1].strip()
        add("stage-compare", stage, "calls_from_note", calls, note_calls,
            "MATCH" if note_calls and calls == int(note_calls) else "MISMATCH")

    for (part, stage), values in sorted(per_part_stage.items()):
        add("part-stage", part, f"{stage}.calls", "derived", values["calls"],
            "RECORDED")
        add("part-stage", part, f"{stage}.inclusive_s", "derived",
            f"{float(values['total_ms']) / 1000:.9f}", "RECORDED")

    args.part_out.parent.mkdir(parents=True, exist_ok=True)
    with args.part_out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["part_id", "stage", "calls",
            "total_ms", "total_s", "selections"], lineterminator="\n")
        writer.writeheader()
        for (part, stage), values in sorted(per_part_stage.items()):
            contributing = {r["selection"] for r in selected
                            if r["part_id"] == part and r["stage"] == stage}
            ms = float(values["total_ms"])
            writer.writerow({"part_id": part, "stage": stage,
                "calls": values["calls"], "total_ms": f"{ms:.6f}",
                "total_s": f"{ms / 1000:.9f}",
                "selections": "+".join(sorted(contributing))})

    args.stage_out.parent.mkdir(parents=True, exist_ok=True)
    with args.stage_out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["stage", "calls", "parts",
            "total_ms", "inclusive_s", "hotspot_rank", "hotspot_recorded_s",
            "hotspot_recorded_parts"], lineterminator="\n")
        writer.writeheader()
        for stage, values in sorted(per_stage.items(),
                                    key=lambda item: -float(item[1]["total_ms"])):
            hotspot = hotspots_by_stage.get(stage, {})
            ms = float(values["total_ms"])
            writer.writerow({"stage": stage, "calls": values["calls"],
                "parts": len(values["parts"]), "total_ms": f"{ms:.6f}",
                "inclusive_s": f"{ms / 1000:.9f}",
                "hotspot_rank": hotspot.get("rank", ""),
                "hotspot_recorded_s": hotspot.get("inclusive_s", ""),
                "hotspot_recorded_parts": hotspot.get("parts", "")})
    # Function rows are preserved as observations, not presented as an
    # independently recomputed result: their per-part profiles are unavailable.
    for row in hotspot_rows:
        if row["kind"] != "function":
            continue
        key = f"rank={row['rank']}:{row['hotspot']}"
        add("function-observation", key, "inclusive_s_from_hotspots_csv",
            "aggregate CSV row", row["inclusive_s"], "OBSERVED_ONLY")
        add("function-observation", key, "parts_from_hotspots_csv",
            "aggregate CSV row", row.get("parts", ""), "OBSERVED_ONLY")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["check_id", "kind", "key",
            "metric", "expected", "observed", "result"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(checks)
    failures = [r for r in checks if r["result"] == "MISMATCH"]
    print(f"wrote {len(checks)} checks to {args.out}")
    print(f"wrote per-part stage rows to {args.part_out}")
    print(f"wrote per-stage totals to {args.stage_out}")
    print(f"stage rows={len(selected)} parts={len({r['part_id'] for r in selected})} "
          f"stages={len(per_stage)} mismatches={len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
