#!/usr/bin/env python3
"""dyn-552: independent recount of dyn-548's 26 checks against dyn-125.

Every observed value below is recomputed from the committed dyn-125
development CSVs only (``dyn-125-dev-parts.csv`` and
``dyn-125-dev-summary.csv``, read-only). The dyn-548 checks CSV passed
via ``--dyn548-csv`` is solely the audit target: it supplies check ids,
categories, descriptions, and the published expected/observed strings
to compare against. No aggregate published by dyn-548, or by any
earlier recount (dyn-538, dyn-528, ...), feeds a derivation. No corpus,
STEP, runtime JSONL, or held-out v2 data is read. While dyn-548 is
unmerged, materialize its CSV with ``git show
origin/fleet/dyn-548-dyn538-recount:docs/evidence/data/dyn-548-dyn538-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS_PATH = DATA / "dyn-125-dev-parts.csv"
SUMMARY_PATH = DATA / "dyn-125-dev-summary.csv"
DEFAULT_OUT = DATA / "dyn-552-dyn548-recount-checks.csv"
OUT_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CURVED_COUNT_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
SUMMARY_HEADLINE_ROWS = frozenset(
    {"all_dev_parts", "census_closed_shell_population", "pilot_planar_ceiling_slice"}
)
FLAGGED_THRESHOLD = 0.1
CHORD_FLOOR = 0.0001
VERTEX_DISTANCE_LIMIT = 0.001
FLAGGED_BY_BAND_CHECKS = (
    ("planar_only", "C018"),
    ("planar_cyl", "C019"),
    ("unfit_with_bspline_bytes", "C020"),
    ("unfit_other", "C021"),
    ("no_closed_shell", "C022"),
)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def usable_tolerance(raw: str) -> float | None:
    try:
        parsed = float(raw.strip())
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) and parsed > 0 else None


def row_has_curved_surface(row: dict[str, str]) -> bool:
    return any(int(row[field] or 0) > 0 for field in CURVED_COUNT_FIELDS)


def compute_observed(parts: list[dict[str, str]], summary: list[dict[str, str]]) -> dict[str, str]:
    summary_by_row = {entry["row"]: entry for entry in summary}
    headline = summary_by_row["all_dev_parts"]
    exact_rows = [row for row in parts if row["status"] == "exact_ok"]
    registered: list[tuple[dict[str, str], float]] = []
    for row in exact_rows:
        tolerance = usable_tolerance(row["volume_tol_rel"])
        if tolerance is not None:
            registered.append((row, tolerance))
    applied = [tolerance for _, tolerance in registered]
    flagged = [
        (row, tolerance) for row, tolerance in registered if tolerance > FLAGGED_THRESHOLD
    ]
    planar_exact = [
        (row, tolerance) for row, tolerance in registered if not row_has_curved_surface(row)
    ]
    curved_exact = [
        (row, tolerance) for row, tolerance in registered if row_has_curved_surface(row)
    ]
    census_bands = sorted({row["census_band"] for row in parts})
    exact_per_band = {band: sum(1 for r in exact_rows if r["census_band"] == band) for band in census_bands}
    flagged_per_band = {
        band: sum(1 for row, _ in flagged if row["census_band"] == band) for band in census_bands
    }
    sought_summary_rows = set(SUMMARY_HEADLINE_ROWS) | {f"band_{band}" for band in census_bands}
    peak_tolerance = max(applied)
    values: dict[str, str] = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact_rows)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(len(exact_rows) - len(registered)),
        "C007": str(len(registered)),
        "C008": str(len(flagged)),
        "C009": f"{peak_tolerance:.6f}",
        "C010": str(sum(1 for tolerance in applied if tolerance > 1.0)),
        "C011": str(len(planar_exact)),
        "C012": str(sorted({tolerance for _, tolerance in planar_exact})),
        "C013": str(len(curved_exact)),
        "C014": str(min(tolerance for _, tolerance in curved_exact)),
        "C015": str(sum(1 for _, tolerance in curved_exact if tolerance < CHORD_FLOOR)),
        "C016": str(
            sum(1 for row, tolerance in registered if float(row["rel_volume_err"]) <= tolerance)
        ),
        "C017": str(
            sum(
                1
                for row, _ in registered
                if float(row["max_vertex_dist_mm"]) <= VERTEX_DISTANCE_LIMIT
            )
        ),
        "C023": str(len(sought_summary_rows & set(summary_by_row))),
        "C024": str(sum(exact_per_band.values())),
        "C025": str(sum(flagged_per_band.values())),
        "C026": repr(peak_tolerance),
    }
    for band, check_id in FLAGGED_BY_BAND_CHECKS:
        values[check_id] = str(flagged_per_band.get(band, 0))
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_PATH)
    parser.add_argument("--summary", type=Path, default=SUMMARY_PATH)
    parser.add_argument("--dyn548-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    derived = compute_observed(read_rows(args.parts), read_rows(args.summary))
    target_rows = read_rows(args.dyn548_csv)
    target_ids = [row["check_id"] for row in target_rows]
    if set(target_ids) != set(derived) or len(target_ids) != len(derived):
        raise ValueError(
            f"dyn-548 check ids {target_ids} do not match derived ids {sorted(derived)}"
        )
    out_rows: list[dict[str, str]] = []
    mismatched: list[str] = []
    for target in target_rows:
        check_id = target["check_id"]
        observed = derived[check_id]
        agrees = observed == target["expected"] == target["observed"]
        if not agrees:
            mismatched.append(check_id)
        out_rows.append(
            {
                "check_id": check_id,
                "category": target["category"],
                "description": target["description"],
                "expected": target["expected"],
                "observed": observed,
                "result": "MATCH" if agrees else "MISMATCH",
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUT_FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)
    matched = len(out_rows) - len(mismatched)
    print(f"dyn-548 recount: {len(out_rows)} checks, {matched} MATCH, {len(mismatched)} mismatches")
    print(f"output: {args.out}")
    for row in out_rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']}: expected={row['expected']} observed={row['observed']}")
    return 1 if mismatched else 0


if __name__ == "__main__":
    sys.exit(main())
