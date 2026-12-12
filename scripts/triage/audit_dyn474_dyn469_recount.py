#!/usr/bin/env python3
"""dyn-474: independent recount of dyn-469's 26 checks.

Every observed value is recomputed solely from the committed
dyn-125 development CSVs (parts and summary), read-only. The
dyn-469 checks CSV, passed via ``--dyn469-csv``, is only the audit
target (ids, categories, descriptions, published expected/observed).
No dyn-469 aggregate feeds any derivation. No corpus, STEP, runtime
JSONL, or held-out v2 data is read. While dyn-469 is unmerged,
materialize its CSV with ``git show
origin/fleet/dyn-469-dyn457-recount:docs/evidence/data/dyn-469-dyn457-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-125-dev-parts.csv"
SUMMARY = DATA / "dyn-125-dev-summary.csv"
DEFAULT_OUT = DATA / "dyn-474-dyn469-recount-checks.csv"
CURVE_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
HEADLINE = ("all_dev_parts", "census_closed_shell_population", "pilot_planar_ceiling_slice")
FLAG = 0.1
FLOOR = 1e-4
VERTEX_MAX = 1e-3
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
BAND_CHECKS = {
    "planar_only": "C018",
    "planar_cyl": "C019",
    "unfit_with_bspline_bytes": "C020",
    "unfit_other": "C021",
    "no_closed_shell": "C022",
}


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def tolerance(raw: str) -> float | None:
    try:
        value = float(raw.strip())
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def is_curved(row: dict[str, str]) -> bool:
    return any(int(row[field] or 0) > 0 for field in CURVE_FIELDS)


def derive(parts: list[dict[str, str]], summary: list[dict[str, str]]) -> dict[str, str]:
    by_row = {entry["row"]: entry for entry in summary}
    headline = by_row["all_dev_parts"]
    exact = [row for row in parts if row["status"] == "exact_ok"]
    registered: list[tuple[dict[str, str], float]] = []
    missing = 0
    for row in exact:
        tol = tolerance(row["volume_tol_rel"])
        if tol is None:
            missing += 1
        else:
            registered.append((row, tol))
    tols = [tol for _, tol in registered]
    flagged = [(row, tol) for row, tol in registered if tol > FLAG]
    flagged_band = Counter(row["census_band"] for row, _ in flagged)
    exact_band = Counter(row["census_band"] for row, _ in registered)
    bands = sorted({row["census_band"] for row in parts})
    planar = [(row, tol) for row, tol in registered if not is_curved(row)]
    curved = [(row, tol) for row, tol in registered if is_curved(row)]
    wanted = set(HEADLINE) | {f"band_{band}" for band in bands}
    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(missing),
        "C007": str(len(registered)),
        "C008": str(len(flagged)),
        "C009": str(round(max(tols), 6)),
        "C010": str(sum(1 for tol in tols if tol > 1.0)),
        "C011": str(len(planar)),
        "C012": str(sorted({tol for _, tol in planar})),
        "C013": str(len(curved)),
        "C014": str(min(tol for _, tol in curved)),
        "C015": str(sum(1 for _, tol in curved if tol < FLOOR)),
        "C016": str(sum(1 for row, tol in registered if float(row["rel_volume_err"]) <= tol)),
        "C017": str(sum(1 for row, _ in registered if float(row["max_vertex_dist_mm"]) <= VERTEX_MAX)),
        "C023": str(sum(1 for name in by_row if name in wanted)),
        "C024": str(sum(exact_band[band] for band in bands)),
        "C025": str(sum(flagged_band.get(band, 0) for band in bands)),
        "C026": repr(max(tols)),
    }
    for band, check_id in BAND_CHECKS.items():
        values[check_id] = str(flagged_band.get(band, 0))
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--dyn469-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    derived = derive(load(args.parts), load(args.summary))
    rows: list[dict[str, str]] = []
    mismatches: list[str] = []
    for target in load(args.dyn469_csv):
        check_id = target["check_id"]
        if check_id not in derived:
            raise KeyError(f"no dyn-125 derivation for dyn-469 check {check_id}")
        observed = derived[check_id]
        matched = observed == target["expected"] == target["observed"]
        if not matched:
            mismatches.append(check_id)
        rows.append(
            {
                "check_id": check_id,
                "category": target["category"],
                "description": target["description"],
                "expected": target["expected"],
                "observed": observed,
                "result": "MATCH" if matched else "MISMATCH",
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    matched_count = len(rows) - len(mismatches)
    print(f"dyn-469 recount: {len(rows)} checks, {matched_count} MATCH, {len(mismatches)} mismatches")
    print(f"output: {args.out}")
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']}: expected={row['expected']} observed={row['observed']}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
