#!/usr/bin/env python3
"""Independent recount of the dyn-272 dyn-174 exact-metric tolerance audit (dyn-290).

Re-derives every figure in
``docs/evidence/2026-12-13-dyn-272-dyn174-recount.md`` directly from the
committed dyn-125 development CSVs
(``docs/evidence/data/dyn-125-dev-parts.csv`` and
``docs/evidence/data/dyn-125-dev-summary.csv``), read-only.  The dyn-272
aggregate CSVs are not used as input; dyn-272's declared expectations are
compared as constants, and an optional ``--reference`` CSV (the dyn-272
checks file) can be supplied for a row-by-row cross-check.

Figures re-derived:

* dev population and ``exact_ok`` count (530 / 1,381),
* exact rows with an applied volume tolerance above 0.1 (39) and the
  maximum applied tolerance (8.617412203751202),
* the pre-registered chord rule split (88 all-planar at 1e-6, 442 curved
  with a 1e-4 floor),
* the affected-row distribution across census bands,
* the per-band applied-tolerance quantiles.

Quantiles use linear interpolation at ``(n - 1) * p`` (type-7).  No dyn-125
artifact is written.  Outputs (under docs/evidence/data/):
``dyn-290-dyn272-recount-checks.csv``,
``dyn-290-dyn272-recount-bands.csv`` and
``dyn-290-dyn272-recount-parts.csv``.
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

# Expected figures as declared by dyn-272 (docs/evidence/2026-12-13-dyn-272-dyn174-recount.md).
EXP_TOTAL_ROWS = 1381
EXP_EXACT_ROWS = 530
EXP_GT_01 = 39
EXP_GT_1 = 3
EXP_MAX_TOL = 8.617412203751202
EXP_MAX_TOL_ROUNDED = 8.617412
EXP_PLANE_ROWS = 88
EXP_CURVED_ROWS = 442
EXP_BAND_GT_01 = {
    "planar_only": 0,
    "planar_cyl": 26,
    "unfit_with_bspline_bytes": 1,
    "unfit_other": 12,
    "no_closed_shell": 0,
}

TOL_CAVEAT = 0.1
TOL_GT_ONE = 1.0
PLANE_TOL = 1e-6
CURVED_TOL_FLOOR = 1e-4
VERTEX_DIST_LIMIT = 1e-3

CURVED_SURFACE_COLS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
CENSUS_BANDS = ("planar_only", "planar_cyl", "unfit_with_bspline_bytes", "unfit_other", "no_closed_shell")
QUANTILE_P = (0.25, 0.50, 0.75, 0.90, 0.95, 0.99)

CHECK_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def quantile(sorted_values: list[float], p: float) -> float:
    pos = (len(sorted_values) - 1) * p
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_values[lo]
    frac = pos - lo
    return sorted_values[lo] * (1.0 - frac) + sorted_values[hi] * frac


def surface_count(row: dict[str, str]) -> int:
    return sum(int(row[col] or 0) for col in CURVED_SURFACE_COLS)


def is_curved(row: dict[str, str]) -> bool:
    return surface_count(row) > 0


def band_stats(rows: list[dict[str, float]]) -> dict[str, Any]:
    tols = sorted(r["tol"] for r in rows)
    if not tols:
        return {"n": 0, "n_gt_01": 0}
    stats: dict[str, Any] = {
        "n": len(tols),
        "n_gt_01": sum(1 for t in tols if t > TOL_CAVEAT),
        "min": tols[0],
        "max": tols[-1],
    }
    for p in QUANTILE_P:
        stats["p%d" % round(p * 100)] = quantile(tols, p)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--reference", type=Path, default=None,
                        help="optional dyn-272 checks CSV for row-by-row cross-check")
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args()

    parts = load_rows(args.parts)
    summary = load_rows(args.summary)

    exact = [r for r in parts if r["status"] == "exact_ok"]
    exact_rows: list[dict[str, Any]] = []
    unparseable = 0
    for row in exact:
        raw = row["volume_tol_rel"].strip()
        try:
            tol = float(raw)
        except ValueError:
            unparseable += 1
            continue
        if not math.isfinite(tol) or tol <= 0.0:
            unparseable += 1
            continue
        exact_rows.append({**row, "tol": tol})

    n_total = len(parts)
    n_exact = len(exact)
    tols = [r["tol"] for r in exact_rows]
    affected = sorted(
        (r for r in exact_rows if r["tol"] > TOL_CAVEAT),
        key=lambda r: (-r["tol"], r["sha256"]),
    )
    band_affected = Counter(r["census_band"] for r in affected)

    groups: dict[str, list[dict[str, Any]]] = {
        "ALL": exact_rows,
        "class_planar": [r for r in exact_rows if not is_curved(r)],
        "class_curved": [r for r in exact_rows if is_curved(r)],
    }
    for band in CENSUS_BANDS:
        groups[band] = [r for r in exact_rows if r["census_band"] == band]
    bands = {name: band_stats(rows) for name, rows in groups.items()}

    checks: list[dict[str, str]] = []

    def check(category: str, description: str, expected: Any, observed: Any) -> None:
        checks.append({
            "check_id": "C%03d" % (len(checks) + 1),
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    check("population", "total dev part rows", EXP_TOTAL_ROWS, n_total)
    check("population", "unique sha256", EXP_TOTAL_ROWS, len({r["sha256"] for r in parts}))
    check("population", "exact_ok rows", EXP_EXACT_ROWS, n_exact)

    all_dev = next(r for r in summary if r["row"] == "all_dev_parts")
    check("summary", "summary all_dev_parts denominator", EXP_TOTAL_ROWS, int(all_dev["denominator"]))
    check("summary", "summary all_dev_parts exact_ok", EXP_EXACT_ROWS, int(all_dev["exact_ok"]))

    check("tolerance_registration", "exact rows with unparseable tolerance", 0, unparseable)
    check("tolerance_registration", "exact rows with a registered tolerance",
          EXP_EXACT_ROWS, len(exact_rows))

    check("caveat", "exact rows with applied tolerance > 0.1", EXP_GT_01, len(affected))
    check("caveat", "max applied tolerance on an exact row", EXP_MAX_TOL_ROUNDED,
          round(max(tols), 6))
    check("caveat", "exact rows with applied tolerance > 1.0", EXP_GT_1,
          sum(1 for t in tols if t > TOL_GT_ONE))

    plane = [r for r in exact_rows if not is_curved(r)]
    curved = [r for r in exact_rows if is_curved(r)]
    check("chord_rule", "all-planar exact rows", EXP_PLANE_ROWS, len(plane))
    check("chord_rule", "all-planar exact rows use the 1e-6 plane tolerance",
          [PLANE_TOL], sorted({r["tol"] for r in plane}))
    check("chord_rule", "curved exact rows", EXP_CURVED_ROWS, len(curved))
    check("chord_rule", "smallest curved applied tolerance (chord floor)",
          CURVED_TOL_FLOOR, min(r["tol"] for r in curved))
    check("chord_rule", "curved exact rows below the 1e-4 chord floor",
          0, sum(1 for r in curved if r["tol"] < CURVED_TOL_FLOOR))

    check("consistency", "exact rows with rel_volume_err <= applied tolerance",
          EXP_EXACT_ROWS,
          sum(1 for r in exact_rows if float(r["rel_volume_err"]) <= r["tol"] + 1e-12))
    check("consistency", "exact rows with max_vertex_dist_mm <= 1e-3",
          EXP_EXACT_ROWS,
          sum(1 for r in exact_rows if float(r["max_vertex_dist_mm"]) <= VERTEX_DIST_LIMIT))

    for band in CENSUS_BANDS:
        check("caveat_by_band", "affected rows in %s" % band,
              EXP_BAND_GT_01[band], band_affected.get(band, 0))

    check("bands", "band rows", len(CENSUS_BANDS) + 3, len(groups))
    check("bands", "census band exact counts sum to exact_ok",
          EXP_EXACT_ROWS, sum(bands[b]["n"] for b in CENSUS_BANDS))
    check("bands", "band rows with tolerance > 0.1 sum to the affected count",
          EXP_GT_01, sum(bands[b]["n_gt_01"] for b in CENSUS_BANDS))
    check("bands", "ALL row maximum matches the exact-row maximum",
          repr(EXP_MAX_TOL), repr(bands["ALL"]["max"]))

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    checks_path = out_dir / "dyn-290-dyn272-recount-checks.csv"
    bands_path = out_dir / "dyn-290-dyn272-recount-bands.csv"
    parts_path = out_dir / "dyn-290-dyn272-recount-parts.csv"

    with checks_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
        writer.writeheader()
        writer.writerows(checks)

    band_fields = ["band", "n_exact"] + ["min"] + ["p%d" % round(p * 100) for p in QUANTILE_P] + ["max", "n_gt_0.1"]
    with bands_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=band_fields)
        writer.writeheader()
        for name in ["ALL", "class_planar", "class_curved"] + list(CENSUS_BANDS):
            stats = bands[name]
            if stats["n"] == 0:
                writer.writerow({"band": name, "n_exact": "0", "n_gt_0.1": "0"})
                continue
            row_out = {"band": name, "n_exact": str(stats["n"]), "n_gt_0.1": str(stats["n_gt_01"]),
                       "min": repr(stats["min"]), "max": repr(stats["max"])}
            for p in QUANTILE_P:
                row_out["p%d" % round(p * 100)] = repr(stats["p%d" % round(p * 100)])
            writer.writerow(row_out)

    with parts_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["sha256", "census_band", "volume_tol_rel", "rel_volume_err",
                        "max_vertex_dist_mm", "local_path"],
        )
        writer.writeheader()
        for row in affected:
            writer.writerow({
                "sha256": row["sha256"],
                "census_band": row["census_band"],
                "volume_tol_rel": repr(row["tol"]),
                "rel_volume_err": row["rel_volume_err"],
                "max_vertex_dist_mm": row["max_vertex_dist_mm"],
                "local_path": row["local_path"],
            })

    mismatches = [c for c in checks if c["result"] != "MATCH"]
    print("dyn-290 dyn-272 recount: %d rows, %d exact, %d affected (tol > 0.1), max tol %r"
          % (n_total, n_exact, len(affected), max(tols)))
    print("checks: %d, mismatches: %d" % (len(checks), len(mismatches)))
    print("output: %s" % checks_path)
    print("output: %s" % bands_path)
    print("output: %s" % parts_path)

    if args.reference is not None:
        ref = load_rows(args.reference)
        ref_by_key = {(r["category"], r["description"]): r for r in ref}
        compared = diffs = 0
        mine_keys = {(c["category"], c["description"]) for c in checks}
        for check_row in checks:
            key = (check_row["category"], check_row["description"])
            ref_row = ref_by_key.get(key)
            if ref_row is None:
                continue
            compared += 1
            for field in ("observed", "result"):
                if ref_row[field] != check_row[field]:
                    print("reference diff %s.%s: dyn-290=%r dyn-272=%r"
                          % (check_row["check_id"], field, check_row[field], ref_row[field]))
                    diffs += 1
        uncovered = sorted(set(ref_by_key) - mine_keys)
        print("reference cross-check: %d shared checks compared, %d value diffs, "
              "%d dyn-272 checks without a dyn-290 counterpart" % (compared, diffs, len(uncovered)))
        for category, description in uncovered:
            print("reference: dyn-272 check without dyn-290 counterpart: %s / %s" % (category, description))
        if diffs:
            return 1

    for check_row in mismatches:
        print("MISMATCH %s %s: expected=%s observed=%s"
              % (check_row["check_id"], check_row["description"],
                 check_row["expected"], check_row["observed"]))
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
