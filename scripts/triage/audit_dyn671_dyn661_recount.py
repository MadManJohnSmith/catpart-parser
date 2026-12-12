#!/usr/bin/env python3
"""dyn-671: independent recount of dyn-661's 26 checks against dyn-125.

Every observed value below is recomputed only from the committed dyn-125
development CSVs (``dyn-125-dev-parts.csv`` and ``dyn-125-dev-summary.csv``).
The CSV passed via ``--dyn661-csv`` is the audit target only: it supplies
check ids, categories, descriptions, and the published expected/observed
strings. No aggregate from dyn-661 (or dyn-655, dyn-639, and earlier
recounts) feeds any derivation. While dyn-661 is unmerged, materialize
its CSV with ``git show origin/fleet/dyn-661-dyn655-recount:``
``docs/evidence/data/dyn-661-dyn655-recount-checks.csv``.
No corpus, STEP, runtime JSONL, or held-out v2 data is read.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs" / "evidence" / "data"
PARTS_CSV = DATA_DIR / "dyn-125-dev-parts.csv"
SUMMARY_CSV = DATA_DIR / "dyn-125-dev-summary.csv"
OUT_CSV = DATA_DIR / "dyn-671-dyn661-recount-checks.csv"
OUT_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CURVE_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
HEADLINE_SUMMARY_ROWS = (
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
)
FLAGGED_BAND_CHECKS = {
    "planar_only": "C018",
    "planar_cyl": "C019",
    "unfit_with_bspline_bytes": "C020",
    "unfit_other": "C021",
    "no_closed_shell": "C022",
}
FLAG_THRESHOLD = 0.1
HIGH_THRESHOLD = 1.0
CHORD_FLOOR = 1e-4
VERTEX_CEILING = 1e-3


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def finite_positive(raw: str) -> float | None:
    try:
        value = float((raw or "").strip())
    except ValueError:
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def surface_count(row: dict[str, str], field: str) -> int:
    text = (row[field] or "").strip()
    return int(text) if text else 0


def is_curved(row: dict[str, str]) -> bool:
    return any(surface_count(row, field) > 0 for field in CURVE_FIELDS)


def recount(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    summary_by_row = {entry["row"]: entry for entry in summary}
    all_dev = summary_by_row["all_dev_parts"]

    exact = [row for row in parts if row["status"] == "exact_ok"]
    with_tol: list[tuple[dict[str, str], float]] = []
    without_tol = 0
    for row in exact:
        tol = finite_positive(row["volume_tol_rel"])
        if tol is None:
            without_tol += 1
        else:
            with_tol.append((row, tol))

    tolerances = [tol for _, tol in with_tol]
    peak = max(tolerances)
    planar = [(row, tol) for row, tol in with_tol if not is_curved(row)]
    curved = [(row, tol) for row, tol in with_tol if is_curved(row)]
    flagged = [(row, tol) for row, tol in with_tol if tol > FLAG_THRESHOLD]

    bands_in_parts = sorted({row["census_band"] for row in parts})
    exact_per_band: Counter[str] = Counter(row["census_band"] for row in exact)
    flagged_per_band: Counter[str] = Counter(row["census_band"] for row, _ in flagged)
    flagged_by_band: defaultdict[str, int] = defaultdict(int)
    for row, _ in flagged:
        flagged_by_band[row["census_band"]] += 1

    band_summary_rows = {f"band_{band}" for band in bands_in_parts}
    counted_summary_rows = (set(HEADLINE_SUMMARY_ROWS) | band_summary_rows) & set(
        summary_by_row
    )

    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact)),
        "C004": all_dev["denominator"],
        "C005": all_dev["exact_ok"],
        "C006": str(without_tol),
        "C007": str(len(with_tol)),
        "C008": str(len(flagged)),
        "C009": f"{peak:.6f}",
        "C010": str(sum(1 for tol in tolerances if tol > HIGH_THRESHOLD)),
        "C011": str(len(planar)),
        "C012": str(sorted({tol for _, tol in planar})),
        "C013": str(len(curved)),
        "C014": str(min(tol for _, tol in curved)),
        "C015": str(sum(1 for _, tol in curved if tol < CHORD_FLOOR)),
        "C016": str(
            sum(1 for row, tol in with_tol if float(row["rel_volume_err"]) <= tol)
        ),
        "C017": str(
            sum(
                1
                for row, _ in with_tol
                if float(row["max_vertex_dist_mm"]) <= VERTEX_CEILING
            )
        ),
        "C023": str(len(counted_summary_rows)),
        "C024": str(sum(exact_per_band[band] for band in bands_in_parts)),
        "C025": str(sum(flagged_by_band[band] for band in bands_in_parts)),
        "C026": repr(peak),
    }
    for band, check_id in FLAGGED_BAND_CHECKS.items():
        values[check_id] = str(flagged_by_band[band])
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--dyn661-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    args = parser.parse_args()

    computed = recount(load_csv(args.parts), load_csv(args.summary))
    target = load_csv(args.dyn661_csv)
    target_ids = [row["check_id"] for row in target]
    if len(target_ids) != len(computed) or set(target_ids) != set(computed):
        raise ValueError(
            f"dyn-661 check ids {target_ids} do not match recomputed {sorted(computed)}"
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
        f"dyn-661 recount (dyn-671): {len(out_rows)} checks, "
        f"{len(out_rows) - len(mismatches)} MATCH, {len(mismatches)} mismatches"
    )
    print(f"output: {args.out}")
    for check_id in mismatches:
        matched = next(item for item in out_rows if item["check_id"] == check_id)
        print(
            f"MISMATCH {check_id}: expected={matched['expected']} "
            f"observed={matched['observed']}"
        )
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
