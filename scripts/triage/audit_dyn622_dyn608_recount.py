#!/usr/bin/env python3
"""dyn-622: independent recount of dyn-608's 26 checks against dyn-125.

Every observed value is recomputed only from the committed dyn-125
development CSVs (``dyn-125-dev-parts.csv`` and
``dyn-125-dev-summary.csv``). The file passed via ``--dyn608-csv`` is
the audit target only: it supplies check ids, categories,
descriptions, and the published expected/observed strings. No
aggregate from dyn-608 or any earlier recount feeds a derivation.
While dyn-608 is unmerged, materialize its CSV with ``git show
origin/fleet/dyn-608-dyn595-recount:docs/evidence/data/dyn-608-dyn595-recount-checks.csv``.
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
PARTS_CSV = DATA_DIR / "dyn-125-dev-parts.csv"
SUMMARY_CSV = DATA_DIR / "dyn-125-dev-summary.csv"
OUT_CSV = DATA_DIR / "dyn-622-dyn608-recount-checks.csv"
OUT_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
SURFACE_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
SUMMARY_HEADLINE = (
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
)
FLAG_LIMIT = 0.1
HIGH_LIMIT = 1.0
CHORD_FLOOR = 0.0001
VERTEX_LIMIT = 0.001
FLAGGED_BY_BAND = (
    ("planar_only", "C018"),
    ("planar_cyl", "C019"),
    ("unfit_with_bspline_bytes", "C020"),
    ("unfit_other", "C021"),
    ("no_closed_shell", "C022"),
)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def tolerance_of(row: dict[str, str]) -> float | None:
    try:
        value = float(row["volume_tol_rel"].strip())
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def is_curved(row: dict[str, str]) -> bool:
    return any(int(row[field] or 0) > 0 for field in SURFACE_FIELDS)


def recompute(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    summary_by_name = {entry["row"]: entry for entry in summary}
    headline = summary_by_name["all_dev_parts"]
    exact_rows = [row for row in parts if row["status"] == "exact_ok"]
    exact_tol_pairs: list[tuple[dict[str, str], float]] = []
    for row in exact_rows:
        tol = tolerance_of(row)
        if tol is not None:
            exact_tol_pairs.append((row, tol))
    tolerances = [tol for _, tol in exact_tol_pairs]
    over_flag = [(row, tol) for row, tol in exact_tol_pairs if tol > FLAG_LIMIT]
    planar_pairs = [(row, tol) for row, tol in exact_tol_pairs if not is_curved(row)]
    curved_pairs = [(row, tol) for row, tol in exact_tol_pairs if is_curved(row)]
    bands = sorted({row["census_band"] for row in parts})
    exact_by_band: Counter[str] = Counter(row["census_band"] for row in exact_rows)
    flagged_by_band: Counter[str] = Counter(row["census_band"] for row, _ in over_flag)
    sought_summary_rows = set(SUMMARY_HEADLINE) | {f"band_{band}" for band in bands}
    present_summary_rows = sought_summary_rows & set(summary_by_name)
    peak_tol = max(tolerances)
    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact_rows)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(len(exact_rows) - len(exact_tol_pairs)),
        "C007": str(len(exact_tol_pairs)),
        "C008": str(len(over_flag)),
        "C009": f"{peak_tol:.6f}",
        "C010": str(sum(1 for tol in tolerances if tol > HIGH_LIMIT)),
        "C011": str(len(planar_pairs)),
        "C012": str(sorted({tol for _, tol in planar_pairs})),
        "C013": str(len(curved_pairs)),
        "C014": str(min(tol for _, tol in curved_pairs)),
        "C015": str(sum(1 for _, tol in curved_pairs if tol < CHORD_FLOOR)),
        "C016": str(
            sum(
                1 for row, tol in exact_tol_pairs if float(row["rel_volume_err"]) <= tol
            )
        ),
        "C017": str(
            sum(
                1
                for row, _ in exact_tol_pairs
                if float(row["max_vertex_dist_mm"]) <= VERTEX_LIMIT
            )
        ),
        "C023": str(len(present_summary_rows)),
        "C024": str(sum(exact_by_band[band] for band in bands)),
        "C025": str(sum(flagged_by_band[band] for band in bands)),
        "C026": repr(peak_tol),
    }
    for band, check_id in FLAGGED_BY_BAND:
        values[check_id] = str(flagged_by_band[band])
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--dyn608-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    args = parser.parse_args()
    computed = recompute(read_rows(args.parts), read_rows(args.summary))
    target = read_rows(args.dyn608_csv)
    target_ids = [row["check_id"] for row in target]
    if set(target_ids) != set(computed) or len(target_ids) != len(computed):
        raise ValueError(
            f"dyn-608 check ids {target_ids} do not match recomputed {sorted(computed)}"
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
        f"dyn-608 recount (dyn-622): {len(out_rows)} checks, "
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
