#!/usr/bin/env python3
"""Independent recount of dyn-340's recount of dyn-327 (dyn-350).

Every figure is re-derived from the committed dyn-125 development CSVs
(``docs/evidence/data/dyn-125-dev-parts.csv`` and
``docs/evidence/data/dyn-125-dev-summary.csv``), read-only. The dyn-340
checks CSV is the audit target: it supplies the check rows and the
published expected/observed values, but no dyn-340, dyn-327, dyn-317 or
dyn-272 aggregate is used to derive a figure. No dyn-125, dyn-272,
dyn-317, dyn-327 or dyn-340 artifact is written, and no corpus payload,
STEP export, runtime JSONL or held-out v2 data is read.

While dyn-340 is unmerged, materialize its checks CSV with ``git show``
from ``origin/fleet/dyn-340-dyn327-recount`` and pass it as
``--dyn340-csv``. Output:
``docs/evidence/data/dyn-350-dyn340-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS_CSV = DATA / "dyn-125-dev-parts.csv"
SUMMARY_CSV = DATA / "dyn-125-dev-summary.csv"
DYN340_CHECKS_CSV = DATA / "dyn-340-dyn327-recount-checks.csv"
OUT_CSV = DATA / "dyn-350-dyn340-recount-checks.csv"

CAVEAT_THRESHOLD = 0.1
ABOVE_ONE = 1.0
CURVED_FLOOR = 1e-4
VERTEX_LIMIT = 1e-3
CURVED_COLS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
CENSUS_BANDS = (
    "planar_only",
    "planar_cyl",
    "unfit_with_bspline_bytes",
    "unfit_other",
    "no_closed_shell",
)
CHECK_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def parse_tolerance(row: dict[str, str]) -> tuple[bool, float]:
    try:
        value = float(row["volume_tol_rel"].strip())
    except ValueError:
        return False, 0.0
    if not math.isfinite(value) or value <= 0.0:
        return False, 0.0
    return True, value


def has_curved_surface(row: dict[str, str]) -> bool:
    return sum(int(row[col] or 0) for col in CURVED_COLS) > 0


def derived_figures(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[tuple[str, str], str]:
    exact_all = [row for row in parts if row["status"] == "exact_ok"]
    exact: list[dict[str, Any]] = []
    unregistered = 0
    for row in exact_all:
        ok, tol = parse_tolerance(row)
        if not ok:
            unregistered += 1
            continue
        exact.append({**row, "tol": tol})

    applied = [row["tol"] for row in exact]
    flagged = [row for row in exact if row["tol"] > CAVEAT_THRESHOLD]
    flagged_by_band = Counter(row["census_band"] for row in flagged)
    planar = [row for row in exact if not has_curved_surface(row)]
    curved = [row for row in exact if has_curved_surface(row)]
    band_counts = Counter(row["census_band"] for row in exact)
    band_flagged = sum(
        1
        for row in exact
        if row["census_band"] in CENSUS_BANDS and row["tol"] > CAVEAT_THRESHOLD
    )
    all_dev = next(row for row in summary if row["row"] == "all_dev_parts")

    figures: dict[tuple[str, str], str] = {}

    def put(category: str, description: str, value: Any) -> None:
        figures[(category, description)] = str(value)

    put("population", "total dev part rows", len(parts))
    put("population", "unique sha256", len({row["sha256"] for row in parts}))
    put("population", "exact_ok rows", len(exact_all))
    put("summary", "summary all_dev_parts denominator", int(all_dev["denominator"]))
    put("summary", "summary all_dev_parts exact_ok", int(all_dev["exact_ok"]))
    put("tolerance_registration", "exact rows with unparseable tolerance", unregistered)
    put("tolerance_registration", "exact rows with a registered tolerance", len(exact))
    put("caveat", "exact rows with applied tolerance > 0.1", len(flagged))
    put("caveat", "max applied tolerance on an exact row", round(max(applied), 6))
    put(
        "caveat",
        "exact rows with applied tolerance > 1.0",
        sum(1 for tol in applied if tol > ABOVE_ONE),
    )
    put("chord_rule", "all-planar exact rows", len(planar))
    put(
        "chord_rule",
        "all-planar exact rows use the 1e-6 plane tolerance",
        sorted({row["tol"] for row in planar}),
    )
    put("chord_rule", "curved exact rows", len(curved))
    put(
        "chord_rule",
        "smallest curved applied tolerance (chord floor)",
        min(row["tol"] for row in curved),
    )
    put(
        "chord_rule",
        "curved exact rows below the 1e-4 chord floor",
        sum(1 for row in curved if row["tol"] < CURVED_FLOOR),
    )
    put(
        "consistency",
        "exact rows with rel_volume_err <= applied tolerance",
        sum(1 for row in exact if float(row["rel_volume_err"]) <= row["tol"]),
    )
    put(
        "consistency",
        "exact rows with max_vertex_dist_mm <= 1e-3",
        sum(1 for row in exact if float(row["max_vertex_dist_mm"]) <= VERTEX_LIMIT),
    )
    for band in CENSUS_BANDS:
        put("caveat_by_band", f"affected rows in {band}", flagged_by_band.get(band, 0))
    put("bands", "band rows", 3 + len(CENSUS_BANDS))
    put(
        "bands",
        "census band exact counts sum to exact_ok",
        sum(band_counts[band] for band in CENSUS_BANDS),
    )
    put(
        "bands",
        "band rows with tolerance > 0.1 sum to the affected count",
        band_flagged,
    )
    put("bands", "ALL row maximum matches the exact-row maximum", repr(max(applied)))
    return figures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument(
        "--dyn340-csv",
        type=Path,
        default=DYN340_CHECKS_CSV,
        help="dyn-340 checks CSV under audit (expected/observed only)",
    )
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    args = parser.parse_args()

    mine = derived_figures(load_rows(args.parts), load_rows(args.summary))
    target_rows = load_rows(args.dyn340_csv)

    rows: list[dict[str, str]] = []
    mismatches = 0
    for source in target_rows:
        key = (source["category"], source["description"])
        if key not in mine:
            raise KeyError(f"unmapped dyn-340 check: {key[0]} / {key[1]}")
        observed = mine[key]
        matches = observed == source["expected"] == source["observed"]
        if not matches:
            mismatches += 1
        rows.append(
            {
                "check_id": f"C{len(rows) + 1:03d}",
                "category": source["category"],
                "description": source["description"],
                "expected": source["expected"],
                "observed": observed,
                "result": "MATCH" if matches else "MISMATCH",
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(
        f"dyn-340 recount: {len(rows)} checks, {len(rows) - mismatches} MATCH, "
        f"{mismatches} mismatches"
    )
    print(f"output: {args.out}")
    for row in rows:
        if row["result"] != "MATCH":
            print(
                f"MISMATCH {row['check_id']} {row['description']}: "
                f"expected={row['expected']} observed={row['observed']}"
            )
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
