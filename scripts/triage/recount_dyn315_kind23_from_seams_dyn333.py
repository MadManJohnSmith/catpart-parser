#!/usr/bin/env python3
"""dyn-333: independent recount of dyn-315 (dyn-310 kind-2/kind-3 evidence).

Every value dyn-315 published is re-derived here by a single pass over
``docs/evidence/data/dyn-140-f1-shadow-seams.csv``: per ``f1_kind`` in
{2, 3} the pass accumulates row counts, distinct sha256/face_id/
surface_id/(sha256, edge_id) sets, evaluable/exact/residual tallies,
the blocker label set and the maximum ``n_candidates``. No aggregate
cell from dyn-315 (or dyn-310/dyn-276/dyn-140) feeds any derivation;
dyn-315's checks CSV is used only as a checklist of (category,
description, expected, observed) rows to join against (MATCH requires
both published cells to equal the recomputed value).

dyn-315 is not yet merged into the base branch, so its checks CSV is
read from a copy materialized with ``git show`` from
``origin/fleet/dyn-315-dyn310-recount`` (or from its committed path
once merged). CSV-only and light: no corpus payload, STEP file,
runtime JSONL or held-out v2 data is opened, and no
dyn-315/dyn-310 artifact is written. The single output is
``docs/evidence/data/dyn-333-dyn315-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import io
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
COMMITTED_DYN315 = DATA / "dyn-315-dyn310-recount-checks.csv"
TMP_DYN315 = Path("/tmp/opencode/dyn333/dyn-315-dyn310-recount-checks.csv")
OUT = DATA / "dyn-333-dyn315-recount-checks.csv"

KINDS = ("2", "3")
FIELDS = ("kind", "seams", "files", "faces", "surfaces", "edges", "evaluable", "exact", "rows_with_residual", "max_n_candidates", "blocker", "verdict")
CHECK_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def derive_from_seams() -> tuple[dict[tuple[str, str], str], Counter]:
    """Recompute every kind-2/kind-3 quantity straight from the seam rows."""
    _, seam_rows = read_rows(SEAMS)
    kind_rows: Counter = Counter()
    stats = {
        kind: {
            "rows": 0,
            "files": set(),
            "faces": set(),
            "surfaces": set(),
            "edges": set(),
            "evaluable": 0,
            "exact": 0,
            "residual_rows": 0,
            "max_candidates": 0,
            "blockers": set(),
        }
        for kind in KINDS
    }
    for row in seam_rows:
        kind = row["f1_kind"]
        kind_rows[kind] += 1
        if kind not in stats:
            continue
        acc = stats[kind]
        acc["rows"] += 1
        acc["files"].add(row["sha256"])
        acc["faces"].add(row["face_id"])
        acc["surfaces"].add(row["surface_id"])
        acc["edges"].add((row["sha256"], row["edge_id"]))
        acc["evaluable"] += row["evaluable"] == "1"
        acc["exact"] += row["exact"] == "1"
        acc["residual_rows"] += bool(row["residual"])
        acc["max_candidates"] = max(acc["max_candidates"], int(row["n_candidates"]))
        acc["blockers"].add(row["blocker"])

    derived: dict[tuple[str, str], str] = {}
    for kind in KINDS:
        acc = stats[kind]
        if len(acc["blockers"]) != 1:
            raise SystemExit(f"kind {kind}: expected one blocker, got {sorted(acc['blockers'])}")
        values = {
            "kind": kind,
            "seams": str(acc["rows"]),
            "files": str(len(acc["files"])),
            "faces": str(len(acc["faces"])),
            "surfaces": str(len(acc["surfaces"])),
            "edges": str(len(acc["edges"])),
            "evaluable": str(acc["evaluable"]),
            "exact": str(acc["exact"]),
            "rows_with_residual": str(acc["residual_rows"]),
            "max_n_candidates": str(acc["max_candidates"]),
            "blocker": next(iter(acc["blockers"])),
            "verdict": "UNPROVEN-UNREFUTED" if acc["evaluable"] == 0 else "TESTABLE",
        }
        for field in FIELDS:
            derived[(f"kind {kind}", field)] = values[field]
    return derived, kind_rows


def load_checklist(path: Path) -> list[dict[str, str]]:
    header, rows = read_rows(path)
    if header != CHECK_FIELDS:
        raise SystemExit(f"dyn-315 checks header is {header}, expected {CHECK_FIELDS}")
    ids = [row["check_id"] for row in rows]
    if ids != [f"C{i:04d}" for i in range(1, len(rows) + 1)]:
        raise SystemExit(f"dyn-315 check_id sequence is not C0001..C{len(rows):04d}")
    keys = [(row["category"], row["description"]) for row in rows]
    if len(set(keys)) != len(keys):
        raise SystemExit("dyn-315 checklist has duplicate (category, description) keys")
    return rows


def render_csv(records: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CHECK_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    return buffer.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn315-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true", help="recompute in memory and compare with the committed --out file")
    args = parser.parse_args()

    source = args.dyn315_csv or (COMMITTED_DYN315 if COMMITTED_DYN315.is_file() else TMP_DYN315)
    if not source.is_file():
        print(f"dyn-315 checks CSV not found at {source}")
        return 2
    checklist = load_checklist(source)
    derived, kind_rows = derive_from_seams()

    records: list[dict[str, str]] = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-315 row: {key[0]} / {key[1]}")
        mine = derived[key]
        verdict = "MATCH" if entry["expected"] == mine == entry["observed"] else "MISMATCH"
        records.append({
            "check_id": f"C{len(records) + 1:04d}",
            "category": entry["category"],
            "description": entry["description"],
            "expected": entry["expected"],
            "observed": mine,
            "result": verdict,
        })

    text = render_csv(records)
    if args.check:
        if not args.out.is_file() or args.out.read_text(encoding="utf-8") != text:
            print(f"check: committed {args.out} differs from recomputation")
            return 1
    else:
        args.out.write_text(text, encoding="utf-8")

    mismatches = sum(1 for record in records if record["result"] != "MATCH")
    prior = Counter(row["result"] for row in checklist)
    print("seam kinds: " + ", ".join(f"{kind}={kind_rows[kind]}" for kind in sorted(kind_rows)) + f" total={sum(kind_rows.values())}")
    for kind in KINDS:
        print(f"kind {kind}: seams={derived[(f'kind {kind}', 'seams')]} evaluable={derived[(f'kind {kind}', 'evaluable')]} exact={derived[(f'kind {kind}', 'exact')]} blocker={derived[(f'kind {kind}', 'blocker')]} verdict={derived[(f'kind {kind}', 'verdict')]}")
    print(f"dyn315 checklist: rows={len(checklist)} MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']}")
    print(f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}")
    for record in records:
        if record["result"] != "MATCH":
            print(f"  {record['check_id']} {record['category']}: {record['description']} expected={record['expected']} observed={record['observed']}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
