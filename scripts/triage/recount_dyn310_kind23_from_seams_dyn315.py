#!/usr/bin/env python3
"""Independent recount of dyn-310's recount of dyn-276 kind-2/kind-3 evidence.

Ticket ``dyn-315-dyn310-recount``. Every value is re-derived by a single
pass over ``docs/evidence/data/dyn-140-f1-shadow-seams.csv``: per
``f1_kind`` the script accumulates row counts, distinct-file/face/
surface/edge sets, evaluable/exact/residual tallies, the blocker label
set and the maximum ``n_candidates``. No aggregate cell from dyn-310
(or dyn-276/dyn-140) feeds the derivation; dyn-310's published CSV is
only joined afterwards, row by row, against this recount's checks CSV
via both its ``expected`` and ``observed`` cells.

dyn-310 is not yet merged into the base branch, so its results CSV is
read from a copy materialized with ``git show`` from
``origin/fleet/dyn-310-dyn276-recount`` (or from its committed path once
merged). Only committed CSVs are read: no corpus payload, STEP file,
runtime JSONL or held-out v2 data is opened, and no dyn-310/dyn-276
artifact is written. The single output is
``docs/evidence/data/dyn-315-dyn310-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
COMMITTED_DYN310 = DATA / "dyn-310-f1-kind23-recount.csv"
TMP_DYN310 = Path("/tmp/dyn315/dyn-310-f1-kind23-recount.csv")
OUT = DATA / "dyn-315-dyn310-recount-checks.csv"

KINDS = ("2", "3")
PUBLISHED_FIELDS = (
    "kind",
    "seams",
    "files",
    "faces",
    "surfaces",
    "edges",
    "evaluable",
    "exact",
    "rows_with_residual",
    "max_n_candidates",
    "blocker",
    "verdict",
)
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def rows_of(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def verdict_for(evaluable: int) -> str:
    return "UNPROVEN-UNREFUTED" if evaluable == 0 else "TESTABLE"


def derive_from_seams() -> tuple[dict[str, dict[str, str]], Counter]:
    """Recompute every kind-2/kind-3 quantity straight from the seam rows."""
    _, seam_rows = rows_of(SEAMS)
    kind_rows = Counter(row["f1_kind"] for row in seam_rows)

    stats: dict[str, dict] = {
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

    derived: dict[str, dict[str, str]] = {}
    for kind in KINDS:
        acc = stats[kind]
        if len(acc["blockers"]) != 1:
            raise SystemExit(f"kind {kind}: expected one blocker, got {sorted(acc['blockers'])}")
        derived[kind] = {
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
            "verdict": verdict_for(acc["evaluable"]),
        }
    return derived, kind_rows


def load_dyn310(path: Path) -> list[dict[str, str]]:
    header, rows = rows_of(path)
    if header != list(PUBLISHED_FIELDS):
        raise SystemExit(f"dyn-310 results header is {header}, expected {list(PUBLISHED_FIELDS)}")
    kinds = [row["kind"] for row in rows]
    if kinds != list(KINDS):
        raise SystemExit(f"dyn-310 kind sequence is {kinds}, expected {list(KINDS)}")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn310-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = (
        args.dyn310_csv
        or (COMMITTED_DYN310 if COMMITTED_DYN310.is_file() else TMP_DYN310)
    )
    if not source.is_file():
        print(f"dyn-310 results CSV not found at {source}", file=sys.stderr)
        return 2
    published = load_dyn310(source)
    derived, kind_rows = derive_from_seams()

    records: list[dict[str, str]] = []
    for row in published:
        kind = row["kind"]
        mine = derived[kind]
        for field in PUBLISHED_FIELDS:
            verdict = "MATCH" if row[field] == mine[field] else "MISMATCH"
            records.append(
                {
                    "check_id": f"C{len(records) + 1:04d}",
                    "category": f"kind {kind}",
                    "description": field,
                    "expected": row[field],
                    "observed": mine[field],
                    "result": verdict,
                }
            )

    mismatches = sum(1 for record in records if record["result"] != "MATCH")
    if args.check:
        _, committed = rows_of(args.out)
        if committed != records:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)

    print(
        "seam kinds: "
        + ", ".join(f"{kind}={kind_rows[kind]}" for kind in sorted(kind_rows))
        + f" total={sum(kind_rows.values())}"
    )
    for kind in KINDS:
        d = derived[kind]
        print(
            f"kind {kind}: seams={d['seams']} evaluable={d['evaluable']} "
            f"exact={d['exact']} blocker={d['blocker']} verdict={d['verdict']}"
        )
    print(f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
