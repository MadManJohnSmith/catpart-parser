#!/usr/bin/env python3
"""dyn-583: independent recount of dyn-572's 26 checks against dyn-125.

Observed values are recomputed only from the committed dyn-125
development CSVs (``dyn-125-dev-parts.csv`` and
``dyn-125-dev-summary.csv``, read-only). The CSV passed via
``--dyn572-csv`` is the audit target only: it supplies check ids,
categories, descriptions, and the published expected/observed strings.
No aggregate from dyn-572 or any earlier recount feeds a derivation.
While dyn-572 is unmerged, materialize its CSV with ``git show
origin/fleet/dyn-572-dyn561-recount:docs/evidence/data/dyn-572-dyn561-recount-checks.csv``.
No corpus, STEP, runtime JSONL, or held-out v2 data is read.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_PARTS = DATA_DIR / "dyn-125-dev-parts.csv"
DEFAULT_SUMMARY = DATA_DIR / "dyn-125-dev-summary.csv"
DEFAULT_OUT = DATA_DIR / "dyn-583-dyn572-recount-checks.csv"
OUT_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CURVED_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
HEADLINE_ROWS = {
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
}
FLAG_LIMIT = 0.1
HIGH_LIMIT = 1.0
CHORD_FLOOR = 0.0001
VERTEX_LIMIT = 0.001
BAND_CHECKS = (
    ("planar_only", "C018"),
    ("planar_cyl", "C019"),
    ("unfit_with_bspline_bytes", "C020"),
    ("unfit_other", "C021"),
    ("no_closed_shell", "C022"),
)


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def registered_tolerance(raw: str) -> float | None:
    try:
        value = float(raw.strip())
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def has_curvature(row: dict[str, str]) -> bool:
    return any(int(row[field] or 0) > 0 for field in CURVED_FIELDS)


def derive(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    by_row_name = {entry["row"]: entry for entry in summary}
    headline = by_row_name["all_dev_parts"]
    exact = [row for row in parts if row["status"] == "exact_ok"]
    paired: list[tuple[dict[str, str], float]] = []
    for row in exact:
        tol = registered_tolerance(row["volume_tol_rel"])
        if tol is not None:
            paired.append((row, tol))
    tolerances = [tol for _, tol in paired]
    flagged = [(row, tol) for row, tol in paired if tol > FLAG_LIMIT]
    planar = [(row, tol) for row, tol in paired if not has_curvature(row)]
    curved = [(row, tol) for row, tol in paired if has_curvature(row)]
    bands = sorted({row["census_band"] for row in parts})
    exact_by_band: Counter[str] = Counter(row["census_band"] for row in exact)
    flagged_by_band: Counter[str] = Counter(row["census_band"] for row, _ in flagged)
    sought_rows = HEADLINE_ROWS | {f"band_{band}" for band in bands}
    found_rows = sought_rows & set(by_row_name)
    peak = max(tolerances)
    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(len(exact) - len(paired)),
        "C007": str(len(paired)),
        "C008": str(len(flagged)),
        "C009": f"{peak:.6f}",
        "C010": str(sum(1 for tol in tolerances if tol > HIGH_LIMIT)),
        "C011": str(len(planar)),
        "C012": str(sorted({tol for _, tol in planar})),
        "C013": str(len(curved)),
        "C014": str(min(tol for _, tol in curved)),
        "C015": str(sum(1 for _, tol in curved if tol < CHORD_FLOOR)),
        "C016": str(
            sum(1 for row, tol in paired if float(row["rel_volume_err"]) <= tol)
        ),
        "C017": str(
            sum(
                1
                for row, _ in paired
                if float(row["max_vertex_dist_mm"]) <= VERTEX_LIMIT
            )
        ),
        "C023": str(len(found_rows)),
        "C024": str(sum(exact_by_band[band] for band in bands)),
        "C025": str(sum(flagged_by_band[band] for band in bands)),
        "C026": repr(peak),
    }
    for band, check_id in BAND_CHECKS:
        values[check_id] = str(flagged_by_band[band])
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=DEFAULT_PARTS)
    parser.add_argument("--summary", type=Path, default=DEFAULT_SUMMARY)
    parser.add_argument("--dyn572-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    computed = derive(load_csv(args.parts), load_csv(args.summary))
    target = load_csv(args.dyn572_csv)
    target_ids = [row["check_id"] for row in target]
    if set(target_ids) != set(computed) or len(target_ids) != len(computed):
        raise ValueError(
            f"dyn-572 check ids {target_ids} do not match derived {sorted(computed)}"
        )
    out_rows: list[dict[str, str]] = []
    mismatches: list[str] = []
    for row in target:
        observed = computed[row["check_id"]]
        agrees = observed == row["expected"] == row["observed"]
        if not agrees:
            mismatches.append(row["check_id"])
        out_rows.append(
            {
                "check_id": row["check_id"],
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": observed,
                "result": "MATCH" if agrees else "MISMATCH",
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUT_FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)
    print(
        f"dyn-572 recount: {len(out_rows)} checks, "
        f"{len(out_rows) - len(mismatches)} MATCH, {len(mismatches)} mismatches"
    )
    print(f"output: {args.out}")
    for check_id in mismatches:
        row = next(item for item in out_rows if item["check_id"] == check_id)
        print(
            f"MISMATCH {check_id}: expected={row['expected']} observed={row['observed']}"
        )
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
