#!/usr/bin/env python3
"""Independent recount of dyn-350's recount of dyn-340 (dyn-363).

Every figure is re-derived from the committed dyn-125 development CSVs
(``docs/evidence/data/dyn-125-dev-parts.csv`` and
``docs/evidence/data/dyn-125-dev-summary.csv``), read-only. The dyn-350
checks CSV is only the audit target: it supplies the check rows and the
published expected/observed values, and no dyn-350 or earlier aggregate
feeds any derivation here. No dyn-125, dyn-272, dyn-317, dyn-327, dyn-340
or dyn-350 artifact is written, and no corpus payload, STEP export,
runtime JSONL or held-out v2 data is read.

While dyn-350 is unmerged, materialize its checks CSV with ``git show``
from ``origin/fleet/dyn-350-dyn340-recount`` and pass it as
``--dyn350-csv``. Output: ``docs/evidence/data/dyn-363-dyn350-recount-checks.csv``.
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
PARTS_CSV = DATA / "dyn-125-dev-parts.csv"
SUMMARY_CSV = DATA / "dyn-125-dev-summary.csv"
DYN350_CHECKS_CSV = DATA / "dyn-350-dyn340-recount-checks.csv"
OUT_CSV = DATA / "dyn-363-dyn350-recount-checks.csv"
CURVED_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
HEADLINE_ROWS = (
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
)
CAVEAT = 0.1
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def registered_tolerance(row: dict[str, str]) -> float | None:
    raw = row["volume_tol_rel"].strip()
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def is_curved(row: dict[str, str]) -> bool:
    return sum(int(row[field] or 0) for field in CURVED_FIELDS) > 0


def derive_checks(parts: list[dict[str, str]], summary: list[dict[str, str]]) -> dict[str, str]:
    exact_rows = [row for row in parts if row["status"] == "exact_ok"]
    tagged: list[tuple[dict[str, str], float]] = []
    missing = 0
    for row in exact_rows:
        tol = registered_tolerance(row)
        if tol is None:
            missing += 1
        else:
            tagged.append((row, tol))
    tolerances = [tol for _, tol in tagged]
    over_caveat = [(row, tol) for row, tol in tagged if tol > CAVEAT]
    bands_present = sorted({row["census_band"] for row in parts})
    flagged_by_band = Counter(row["census_band"] for row, _ in over_caveat)
    exact_by_band = Counter(row["census_band"] for row, _ in tagged)
    planar = [(row, tol) for row, tol in tagged if not is_curved(row)]
    curved = [(row, tol) for row, tol in tagged if is_curved(row)]
    by_row = {row["row"]: row for row in summary}
    headline = by_row["all_dev_parts"]
    band_row_names = {f"band_{band}" for band in bands_present}
    band_rows_present = sum(
        1
        for name in by_row
        if name in HEADLINE_ROWS or name in band_row_names
    )
    checks = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact_rows)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(missing),
        "C007": str(len(tagged)),
        "C008": str(len(over_caveat)),
        "C009": str(round(max(tolerances), 6)),
        "C010": str(sum(1 for tol in tolerances if tol > 1.0)),
        "C011": str(len(planar)),
        "C012": str(sorted({tol for _, tol in planar})),
        "C013": str(len(curved)),
        "C014": str(min(tol for _, tol in curved)),
        "C015": str(sum(1 for _, tol in curved if tol < 1e-4)),
        "C016": str(
            sum(1 for row, tol in tagged if float(row["rel_volume_err"]) <= tol)
        ),
        "C017": str(
            sum(
                1
                for row, _ in tagged
                if float(row["max_vertex_dist_mm"]) <= 1e-3
            )
        ),
        "C018": str(flagged_by_band.get("planar_only", 0)),
        "C019": str(flagged_by_band.get("planar_cyl", 0)),
        "C020": str(flagged_by_band.get("unfit_with_bspline_bytes", 0)),
        "C021": str(flagged_by_band.get("unfit_other", 0)),
        "C022": str(flagged_by_band.get("no_closed_shell", 0)),
        "C023": str(band_rows_present),
        "C024": str(sum(exact_by_band[band] for band in bands_present)),
        "C025": str(sum(flagged_by_band.get(band, 0) for band in bands_present)),
        "C026": repr(max(tolerances)),
    }
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument(
        "--dyn350-csv",
        type=Path,
        default=DYN350_CHECKS_CSV,
        help="dyn-350 checks CSV under audit (expected/observed only)",
    )
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    args = parser.parse_args()
    derived = derive_checks(read_csv(args.parts), read_csv(args.summary))
    out_rows: list[dict[str, str]] = []
    mismatches = 0
    for source in read_csv(args.dyn350_csv):
        check_id = source["check_id"]
        if check_id not in derived:
            raise KeyError(f"unmapped dyn-350 check: {check_id}")
        observed = derived[check_id]
        matched = observed == source["expected"] == source["observed"]
        mismatches += 0 if matched else 1
        out_rows.append(
            {
                "check_id": check_id,
                "category": source["category"],
                "description": source["description"],
                "expected": source["expected"],
                "observed": observed,
                "result": "MATCH" if matched else "MISMATCH",
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)
    print(f"dyn-350 recount: {len(out_rows)} checks, {len(out_rows) - mismatches} MATCH, {mismatches} mismatches")
    print(f"output: {args.out}")
    for row in out_rows:
        if row["result"] != "MATCH":
            print(f"MISMATCH {row['check_id']}: expected={row['expected']} observed={row['observed']}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
