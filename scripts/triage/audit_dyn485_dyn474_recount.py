#!/usr/bin/env python3
"""dyn-485: independent recount of dyn-474's 26 checks.

Observed values are recomputed only from the committed dyn-125
development CSVs (parts and summary), read-only. The dyn-474 checks
CSV, passed via ``--dyn474-csv``, is only the audit target (ids,
categories, descriptions, published expected/observed); no dyn-474
aggregate feeds any derivation. No corpus, STEP, runtime JSONL, or
held-out v2 data is read. While dyn-474 is unmerged, materialize its
CSV with ``git show
origin/fleet/dyn-474-dyn469-recount:docs/evidence/data/dyn-474-dyn469-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-125-dev-parts.csv"
SUMMARY = DATA / "dyn-125-dev-summary.csv"
DEFAULT_OUT = DATA / "dyn-485-dyn474-recount-checks.csv"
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
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def has_curvature(row: dict[str, str]) -> bool:
    return any(int(row[field] or 0) > 0 for field in CURVED_FIELDS)


def recompute_from_dyn125(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    summary_by_row = {entry["row"]: entry for entry in summary}
    headline = summary_by_row["all_dev_parts"]

    exact_rows = [row for row in parts if row["status"] == "exact_ok"]
    with_tol: list[tuple[dict[str, str], float]] = []
    without_tol = 0
    for row in exact_rows:
        tol = parse_tolerance(row["volume_tol_rel"])
        if tol is None:
            without_tol += 1
        else:
            with_tol.append((row, tol))

    tolerances = [tol for _, tol in with_tol]
    over_flag = [(row, tol) for row, tol in with_tol if tol > FLAG_LIMIT]
    planar_rows = [(row, tol) for row, tol in with_tol if not has_curvature(row)]
    curved_rows = [(row, tol) for row, tol in with_tol if has_curvature(row)]
    all_bands = sorted({row["census_band"] for row in parts})

    exact_per_band = {band: 0 for band in all_bands}
    for row in exact_rows:
        exact_per_band[row["census_band"]] += 1
    flagged_per_band = {band: 0 for band in all_bands}
    for row, _tol in over_flag:
        flagged_per_band[row["census_band"]] += 1

    wanted_summary_rows = set(HEADLINE_ROWS) | {f"band_{band}" for band in all_bands}
    peak = max(tolerances)

    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact_rows)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(without_tol),
        "C007": str(len(with_tol)),
        "C008": str(len(over_flag)),
        "C009": str(round(peak, 6)),
        "C010": str(sum(1 for tol in tolerances if tol > 1.0)),
        "C011": str(len(planar_rows)),
        "C012": str(sorted({tol for _, tol in planar_rows})),
        "C013": str(len(curved_rows)),
        "C014": str(min(tol for _, tol in curved_rows)),
        "C015": str(sum(1 for _, tol in curved_rows if tol < CHORD_FLOOR)),
        "C016": str(
            sum(1 for row, tol in with_tol if float(row["rel_volume_err"]) <= tol)
        ),
        "C017": str(
            sum(
                1
                for row, _tol in with_tol
                if float(row["max_vertex_dist_mm"]) <= VERTEX_LIMIT
            )
        ),
        "C023": str(sum(1 for name in summary_by_row if name in wanted_summary_rows)),
        "C024": str(sum(exact_per_band.values())),
        "C025": str(sum(flagged_per_band.values())),
        "C026": repr(peak),
    }
    for band, check_id in BAND_FLAG_CHECKS.items():
        values[check_id] = str(flagged_per_band.get(band, 0))
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--dyn474-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    derived = recompute_from_dyn125(read_rows(args.parts), read_rows(args.summary))
    target_rows = read_rows(args.dyn474_csv)
    target_ids = [row["check_id"] for row in target_rows]
    if set(target_ids) != set(derived) or len(target_ids) != len(derived):
        raise ValueError(
            f"dyn-474 check ids {target_ids} do not match derived ids {sorted(derived)}"
        )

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
    print(f"dyn-474 recount: {len(out_rows)} checks, {matched} MATCH, {len(mismatched)} mismatches")
    print(f"output: {args.out}")
    for row in out_rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']}: expected={row['expected']} observed={row['observed']}")
    return 1 if mismatched else 0


if __name__ == "__main__":
    sys.exit(main())
