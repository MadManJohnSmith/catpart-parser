#!/usr/bin/env python3
"""Independent recount of dyn-276 kind-2/kind-3 evidence from dyn-140 CSV (dyn-310).

Re-derives the kind-2 (torus) and kind-3 (corner) counts directly from
dyn-140-f1-shadow-seams.csv without reusing dyn-276 aggregates. Verifies that
the UNPROVEN-UNREFUTED verdict reproduces exactly: 0/652 kind-2 evaluable,
0/321 kind-3 evaluable.

Outputs:

* ``dyn-310-f1-kind23-recount.csv`` -- one row per kind (2, 3) with the
  recomputed evidence budget.

Usage::

    python scripts/triage/dyn310_f1_kind23_recount.py
    python scripts/triage/dyn310_f1_kind23_recount.py --check
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs/evidence/data"
SEAMS = DATA_DIR / "dyn-140-f1-shadow-seams.csv"

OUT_CSV = "dyn-310-f1-kind23-recount.csv"

COLUMNS = (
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

EXPECTED = {
    "2": {
        "seams": 652,
        "files": 33,
        "faces": 149,
        "surfaces": 141,
        "edges": 546,
        "evaluable": 0,
        "exact": 0,
        "rows_with_residual": 0,
        "max_n_candidates": 0,
        "blocker": "torus-path-kind2",
        "verdict": "UNPROVEN-UNREFUTED",
    },
    "3": {
        "seams": 321,
        "files": 23,
        "faces": 67,
        "surfaces": 67,
        "edges": 271,
        "evaluable": 0,
        "exact": 0,
        "rows_with_residual": 0,
        "max_n_candidates": 0,
        "blocker": "corner-patch-kind3",
        "verdict": "UNPROVEN-UNREFUTED",
    },
}


def read_rows(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def verdict_for_kind(evaluable_count: int) -> str:
    if evaluable_count == 0:
        return "UNPROVEN-UNREFUTED"
    return "TESTABLE"


def build():
    seams = read_rows(SEAMS)
    rows = []
    for kind in ("2", "3"):
        kind_rows = [row for row in seams if row["f1_kind"] == kind]
        edges = {(row["sha256"], row["edge_id"]) for row in kind_rows}
        blockers = sorted({row["blocker"] for row in kind_rows})
        if len(blockers) != 1:
            raise SystemExit(f"kind {kind}: expected one blocker, got {blockers}")
        evaluable_count = sum(1 for row in kind_rows if row["evaluable"] == "1")
        rows.append(
            {
                "kind": kind,
                "seams": str(len(kind_rows)),
                "files": str(len({row["sha256"] for row in kind_rows})),
                "faces": str(len({row["face_id"] for row in kind_rows})),
                "surfaces": str(len({row["surface_id"] for row in kind_rows})),
                "edges": str(len(edges)),
                "evaluable": str(evaluable_count),
                "exact": str(sum(1 for row in kind_rows if row["exact"] == "1")),
                "rows_with_residual": str(sum(1 for row in kind_rows if row["residual"])),
                "max_n_candidates": str(
                    max((int(row["n_candidates"]) for row in kind_rows), default=0)
                ),
                "blocker": blockers[0],
                "verdict": verdict_for_kind(evaluable_count),
            }
        )
    rows.sort(key=lambda row: row["kind"])
    return rows


def write_csv(out_dir: Path):
    rows = build()
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / OUT_CSV).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def check(out_dir: Path = DATA_DIR):
    if not SEAMS.is_file():
        raise SystemExit(f"missing source {SEAMS}")
    rows = build()
    for row in rows:
        kind = row["kind"]
        exp = EXPECTED[kind]
        for key in exp:
            if row[key] != str(exp[key]):
                raise SystemExit(
                    f"kind {kind}: {key} mismatch: got {row[key]}, expected {exp[key]}"
                )
    print(f"ok: counts match dyn-276 (kind 2: 652 seams, 0 evaluable; kind 3: 321 seams, 0 evaluable)")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check(args.out_dir)
    count = write_csv(args.out_dir)
    print(f"wrote {count} kind rows to {OUT_CSV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
