#!/usr/bin/env python3
"""dyn-514: independent recount of dyn-498's 26 checks against dyn-125.

Every observed value is recomputed from the committed dyn-125
development CSVs only (parts + summary, read-only). The dyn-498 checks
CSV supplied via ``--dyn498-csv`` is solely the audit target: it
supplies check ids, categories, descriptions and the published
expected/observed strings to cross-check. No aggregate published by
dyn-498 (or by any earlier recount in the chain) feeds a derivation.
No corpus, STEP, runtime JSONL or held-out v2 data is read. While
dyn-498 is unmerged, materialize its CSV with ``git show
origin/fleet/dyn-498-dyn492-recount:docs/evidence/data/dyn-498-dyn492-recount-checks.csv``.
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
DEFAULT_OUT = DATA / "dyn-514-dyn498-recount-checks.csv"
CURVED_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
HEADLINE_ROWS = ("all_dev_parts", "census_closed_shell_population", "pilot_planar_ceiling_slice")
FLAG_LIMIT = 0.1
CHORD_FLOOR = 1e-4
VERTEX_LIMIT = 1e-3
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
BAND_FLAG_CHECKS = {
    "planar_only": "C018",
    "planar_cyl": "C019",
    "unfit_with_bspline_bytes": "C020",
    "unfit_other": "C021",
    "no_closed_shell": "C022",
}


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def parse_tolerance(raw: str) -> float | None:
    try:
        value = float(raw.strip())
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def is_curved(row: dict[str, str]) -> bool:
    return any(int(row[field] or 0) > 0 for field in CURVED_FIELDS)


def recompute(parts: list[dict[str, str]], summary: list[dict[str, str]]) -> dict[str, str]:
    by_row = {entry["row"]: entry for entry in summary}
    headline = by_row["all_dev_parts"]
    exact = [row for row in parts if row["status"] == "exact_ok"]
    registered = [
        (row, tol)
        for row in exact
        if (tol := parse_tolerance(row["volume_tol_rel"])) is not None
    ]
    tolerances = [tol for _, tol in registered]
    flagged = [(row, tol) for row, tol in registered if tol > FLAG_LIMIT]
    planar = [(row, tol) for row, tol in registered if not is_curved(row)]
    curved = [(row, tol) for row, tol in registered if is_curved(row)]
    bands = sorted({row["census_band"] for row in parts})
    exact_per_band = Counter(row["census_band"] for row in exact)
    flagged_per_band = Counter(row["census_band"] for row, _ in flagged)
    wanted = set(HEADLINE_ROWS) | {f"band_{band}" for band in bands}
    peak = max(tolerances)
    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(len(exact) - len(registered)),
        "C007": str(len(registered)),
        "C008": str(len(flagged)),
        "C009": f"{peak:.6f}",
        "C010": str(sum(1 for tol in tolerances if tol > 1.0)),
        "C011": str(len(planar)),
        "C012": str(sorted({tol for _, tol in planar})),
        "C013": str(len(curved)),
        "C014": str(min(tol for _, tol in curved)),
        "C015": str(sum(1 for _, tol in curved if tol < CHORD_FLOOR)),
        "C016": str(sum(1 for row, tol in registered if float(row["rel_volume_err"]) <= tol)),
        "C017": str(sum(1 for row, _ in registered if float(row["max_vertex_dist_mm"]) <= VERTEX_LIMIT)),
        "C023": str(len(wanted & set(by_row))),
        "C024": str(sum(exact_per_band[band] for band in bands)),
        "C025": str(sum(flagged_per_band[band] for band in bands)),
        "C026": repr(peak),
    }
    for band, check_id in BAND_FLAG_CHECKS.items():
        values[check_id] = str(flagged_per_band.get(band, 0))
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--dyn498-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    derived = recompute(read_rows(args.parts), read_rows(args.summary))
    target_rows = read_rows(args.dyn498_csv)
    target_ids = [row["check_id"] for row in target_rows]
    if set(target_ids) != set(derived) or len(target_ids) != len(derived):
        raise ValueError(f"dyn-498 check ids {target_ids} do not match derived ids {sorted(derived)}")
    out_rows: list[dict[str, str]] = []
    mismatched: list[str] = []
    for target in target_rows:
        check_id = target["check_id"]
        observed = derived[check_id]
        ok = observed == target["expected"] == target["observed"]
        if not ok:
            mismatched.append(check_id)
        out_rows.append(
            {
                "check_id": check_id,
                "category": target["category"],
                "description": target["description"],
                "expected": target["expected"],
                "observed": observed,
                "result": "MATCH" if ok else "MISMATCH",
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)
    matched = len(out_rows) - len(mismatched)
    print(f"dyn-498 recount: {len(out_rows)} checks, {matched} MATCH, {len(mismatched)} mismatches")
    print(f"output: {args.out}")
    for row in out_rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']}: expected={row['expected']} observed={row['observed']}")
    return 1 if mismatched else 0


if __name__ == "__main__":
    sys.exit(main())
