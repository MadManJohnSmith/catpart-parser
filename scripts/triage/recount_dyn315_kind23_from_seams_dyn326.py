#!/usr/bin/env python3
"""Independent recount of dyn-315's recount of dyn-310's kind-2/kind-3 evidence.

Ticket ``dyn-326-dyn315-recount``. This script re-derives the same quantities
as dyn-315 (and dyn-310) by a separate single-pass derivation from
``docs/evidence/data/dyn-140-f1-shadow-seams.csv`` without reusing any
aggregate from dyn-315. The implementation is intentionally distinct:
different code structure, different variable names, different accumulation
pattern, but computes the same per-kind metrics (row count, distinct
sha256/face_id/surface_id/(sha256,edge_id) sets, evaluable/exact/residual
tallies, blocker label set, max n_candidates, and verdict).

dyn-315 is not yet merged into the base branch, so its checks CSV is read
from a copy materialized with ``git show`` from
``origin/fleet/dyn-315-dyn310-recount`` (or from its committed path once
merged). Only committed CSVs are read: no corpus payload, STEP file,
runtime JSONL or held-out v2 data is opened, and no dyn-315/dyn-310/dyn-276
artifact is written. The single output is
``docs/evidence/data/dyn-326-dyn315-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
COMMITTED_DYN315 = DATA / "dyn-315-dyn310-recount-checks.csv"
TMP_DYN315 = Path("/tmp/dyn326/dyn-315-dyn310-recount-checks.csv")
OUT = DATA / "dyn-326-dyn315-recount-checks.csv"

TARGET_KINDS = {"2", "3"}
EXPECTED_FIELDS = (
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
OUT_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv_rows(filepath: Path) -> tuple[list[str], list[dict[str, str]]]:
    with filepath.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def determine_verdict(evaluable_count: int) -> str:
    return "UNPROVEN-UNREFUTED" if evaluable_count == 0 else "TESTABLE"


def compute_kind_stats_from_seams() -> tuple[dict[str, dict[str, str]], dict[str, int]]:
    header, seam_rows = read_csv_rows(SEAMS)
    kind_distribution = defaultdict(int)

    per_kind: dict[str, dict] = {
        kind: {
            "total_rows": 0,
            "unique_sha256": set(),
            "unique_face_id": set(),
            "unique_surface_id": set(),
            "unique_edge_pairs": set(),
            "evaluable_count": 0,
            "exact_count": 0,
            "residual_count": 0,
            "candidate_max": 0,
            "blocker_labels": set(),
        }
        for kind in TARGET_KINDS
    }

    for row in seam_rows:
        kind_tag = row["f1_kind"]
        kind_distribution[kind_tag] += 1

        if kind_tag not in TARGET_KINDS:
            continue

        acc = per_kind[kind_tag]
        acc["total_rows"] += 1
        acc["unique_sha256"].add(row["sha256"])
        acc["unique_face_id"].add(row["face_id"])
        acc["unique_surface_id"].add(row["surface_id"])
        acc["unique_edge_pairs"].add((row["sha256"], row["edge_id"]))

        if row["evaluable"] == "1":
            acc["evaluable_count"] += 1
        if row["exact"] == "1":
            acc["exact_count"] += 1
        if row["residual"]:
            acc["residual_count"] += 1

        cand_val = int(row["n_candidates"])
        if cand_val > acc["candidate_max"]:
            acc["candidate_max"] = cand_val

        acc["blocker_labels"].add(row["blocker"])

    results: dict[str, dict[str, str]] = {}
    for kind in TARGET_KINDS:
        acc = per_kind[kind]
        if len(acc["blocker_labels"]) != 1:
            raise SystemExit(f"kind {kind}: expected single blocker, found {sorted(acc['blocker_labels'])}")

        results[kind] = {
            "kind": kind,
            "seams": str(acc["total_rows"]),
            "files": str(len(acc["unique_sha256"])),
            "faces": str(len(acc["unique_face_id"])),
            "surfaces": str(len(acc["unique_surface_id"])),
            "edges": str(len(acc["unique_edge_pairs"])),
            "evaluable": str(acc["evaluable_count"]),
            "exact": str(acc["exact_count"]),
            "rows_with_residual": str(acc["residual_count"]),
            "max_n_candidates": str(acc["candidate_max"]),
            "blocker": next(iter(acc["blocker_labels"])),
            "verdict": determine_verdict(acc["evaluable_count"]),
        }

    return results, dict(kind_distribution)


def load_dyn315_checks(path: Path) -> list[dict[str, str]]:
    header, rows = read_csv_rows(path)
    if header != list(OUT_FIELDS):
        raise SystemExit(f"dyn-315 checks header is {header}, expected {list(OUT_FIELDS)}")

    expected_categories = {f"kind {k}" for k in TARGET_KINDS}
    found_categories = {row["category"] for row in rows}
    if expected_categories != found_categories:
        raise SystemExit(f"dyn-315 categories: found {found_categories}, expected {expected_categories}")

    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn315-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source_path = (
        args.dyn315_csv
        or (COMMITTED_DYN315 if COMMITTED_DYN315.is_file() else TMP_DYN315)
    )
    if not source_path.is_file():
        print(f"dyn-315 checks CSV not found at {source_path}", file=sys.stderr)
        return 2

    dyn315_records = load_dyn315_checks(source_path)
    my_results, kind_dist = compute_kind_stats_from_seams()

    output_rows: list[dict[str, str]] = []
    for record in dyn315_records:
        category = record["category"]
        kind_num = category.split()[1]
        my_values = my_results[kind_num]

        expected_val = record["expected"]
        observed_val = my_values[record["description"]]
        match_status = "MATCH" if expected_val == observed_val else "MISMATCH"

        output_rows.append(
            {
                "check_id": record["check_id"],
                "category": category,
                "description": record["description"],
                "expected": expected_val,
                "observed": observed_val,
                "result": match_status,
            }
        )

    mismatch_count = sum(1 for r in output_rows if r["result"] != "MATCH")

    if args.check:
        _, committed = read_csv_rows(args.out)
        if committed != output_rows:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=OUT_FIELDS)
            writer.writeheader()
            writer.writerows(output_rows)

    dist_str = ", ".join(f"{k}={kind_dist[k]}" for k in sorted(kind_dist))
    print(f"seam kind distribution: {dist_str} total={sum(kind_dist.values())}")

    for kind in sorted(TARGET_KINDS):
        d = my_results[kind]
        print(
            f"kind {kind}: seams={d['seams']} evaluable={d['evaluable']} "
            f"exact={d['exact']} blocker={d['blocker']} verdict={d['verdict']}"
        )

    print(f"checks={len(output_rows)} matches={len(output_rows) - mismatch_count} mismatches={mismatch_count}")
    return 1 if mismatch_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
