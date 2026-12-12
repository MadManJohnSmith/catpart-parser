#!/usr/bin/env python3
"""Independent recount of dyn-298's dyn-290 exact-metric tolerance audit (dyn-311).

Every figure is re-derived from the committed dyn-125 development CSVs
(``docs/evidence/data/dyn-125-dev-parts.csv`` and
``docs/evidence/data/dyn-125-dev-summary.csv``), read-only.  The dyn-298
checks CSV is the audit target: it supplies the check rows and the published
expected/observed values, but no dyn-298 aggregate is used to derive a figure.
No dyn-125, dyn-272, dyn-290 or dyn-298 artifact is written, and no corpus
payload, STEP export or runtime JSONL is read.

While dyn-298 is unmerged, materialize its checks CSV with ``git show`` and
pass it as ``--dyn298-csv``.  Output:
``docs/evidence/data/dyn-311-dyn298-recount-checks.csv``.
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
DYN298_CHECKS_CSV = DATA / "dyn-298-dyn290-recount-checks.csv"
OUT_CSV = DATA / "dyn-311-dyn298-recount-checks.csv"
DYN272_PARTS_CSV = DATA / "dyn-272-dyn174-recount-parts.csv"

TOL_CAVEAT = 0.1
TOL_GT_ONE = 1.0
CURVED_TOL_FLOOR = 1e-4
VERTEX_DIST_LIMIT = 1e-3

CURVED_SURFACE_COLS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
CENSUS_BANDS = ("planar_only", "planar_cyl", "unfit_with_bspline_bytes", "unfit_other", "no_closed_shell")
CHECK_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
PARTS_FIELDS = ["sha256", "census_band", "volume_tol_rel", "rel_volume_err", "max_vertex_dist_mm", "local_path"]


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def is_curved(row: dict[str, str]) -> bool:
    return sum(int(row[col] or 0) for col in CURVED_SURFACE_COLS) > 0


def derived_observations(parts: list[dict[str, str]], summary: list[dict[str, str]]) -> dict[tuple[str, str], str]:
    exact = [row for row in parts if row["status"] == "exact_ok"]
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

    tols = [row["tol"] for row in exact_rows]
    affected = [row for row in exact_rows if row["tol"] > TOL_CAVEAT]
    band_affected = Counter(row["census_band"] for row in affected)
    plane = [row for row in exact_rows if not is_curved(row)]
    curved = [row for row in exact_rows if is_curved(row)]
    groups: dict[str, list[dict[str, Any]]] = {
        "ALL": exact_rows,
        "class_planar": plane,
        "class_curved": curved,
    }
    for band in CENSUS_BANDS:
        groups[band] = [row for row in exact_rows if row["census_band"] == band]

    all_dev = next(row for row in summary if row["row"] == "all_dev_parts")
    values: dict[tuple[str, str], str] = {}

    def put(category: str, description: str, value: Any) -> None:
        values[(category, description)] = str(value)

    put("population", "total dev part rows", len(parts))
    put("population", "unique sha256", len({row["sha256"] for row in parts}))
    put("population", "exact_ok rows", len(exact))
    put("summary", "summary all_dev_parts denominator", int(all_dev["denominator"]))
    put("summary", "summary all_dev_parts exact_ok", int(all_dev["exact_ok"]))
    put("tolerance_registration", "exact rows with unparseable tolerance", unparseable)
    put("tolerance_registration", "exact rows with a registered tolerance", len(exact_rows))
    put("caveat", "exact rows with applied tolerance > 0.1", len(affected))
    put("caveat", "max applied tolerance on an exact row", round(max(tols), 6))
    put("caveat", "exact rows with applied tolerance > 1.0",
        sum(1 for tol in tols if tol > TOL_GT_ONE))
    put("chord_rule", "all-planar exact rows", len(plane))
    put("chord_rule", "all-planar exact rows use the 1e-6 plane tolerance",
        sorted({row["tol"] for row in plane}))
    put("chord_rule", "curved exact rows", len(curved))
    put("chord_rule", "smallest curved applied tolerance (chord floor)", min(row["tol"] for row in curved))
    put("chord_rule", "curved exact rows below the 1e-4 chord floor",
        sum(1 for row in curved if row["tol"] < CURVED_TOL_FLOOR))
    put("consistency", "exact rows with rel_volume_err <= applied tolerance",
        sum(1 for row in exact_rows if float(row["rel_volume_err"]) <= row["tol"] + 1e-12))
    put("consistency", "exact rows with max_vertex_dist_mm <= 1e-3",
        sum(1 for row in exact_rows if float(row["max_vertex_dist_mm"]) <= VERTEX_DIST_LIMIT))
    for band in CENSUS_BANDS:
        put("caveat_by_band", f"affected rows in {band}", band_affected.get(band, 0))
    put("bands", "band rows", len(groups))
    put("bands", "census band exact counts sum to exact_ok",
        sum(len(groups[band]) for band in CENSUS_BANDS))
    put("bands", "band rows with tolerance > 0.1 sum to the affected count",
        sum(1 for row in exact_rows if row["census_band"] in CENSUS_BANDS and row["tol"] > TOL_CAVEAT))
    put("bands", "ALL row maximum matches the exact-row maximum", repr(max(tols)))
    return values


def generate_affected_parts_csv(exact_rows: list[dict[str, Any]], out_path: Path) -> None:
    affected = [row for row in exact_rows if row["tol"] > TOL_CAVEAT]
    affected_sorted = sorted(affected, key=lambda r: r["tol"], reverse=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=PARTS_FIELDS)
        writer.writeheader()
        for row in affected_sorted:
            writer.writerow({
                "sha256": row["sha256"],
                "census_band": row["census_band"],
                "volume_tol_rel": row["volume_tol_rel"],
                "rel_volume_err": row["rel_volume_err"],
                "max_vertex_dist_mm": row["max_vertex_dist_mm"],
                "local_path": row["local_path"],
            })


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--dyn298-csv", type=Path, default=DYN298_CHECKS_CSV,
                        help="dyn-298 checks CSV under audit (expected/observed only)")
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    parser.add_argument("--verify-dyn272", action="store_true",
                        help="verify generated parts CSV against dyn-272 parts CSV")
    args = parser.parse_args()

    parts = load_rows(args.parts)
    summary = load_rows(args.summary)
    observed = derived_observations(parts, summary)
    dyn298_rows = load_rows(args.dyn298_csv)

    exact = [row for row in parts if row["status"] == "exact_ok"]
    exact_rows: list[dict[str, Any]] = []
    for row in exact:
        raw = row["volume_tol_rel"].strip()
        try:
            tol = float(raw)
        except ValueError:
            continue
        if not math.isfinite(tol) or tol <= 0.0:
            continue
        exact_rows.append({**row, "tol": tol})

    if args.verify_dyn272:
        dyn272_rows = load_rows(DYN272_PARTS_CSV)
        affected = [row for row in exact_rows if row["tol"] > TOL_CAVEAT]
        affected_sorted = sorted(affected, key=lambda r: r["tol"], reverse=True)
        if len(dyn272_rows) != len(affected_sorted):
            print(f"ERROR: dyn-272 parts CSV has {len(dyn272_rows)} rows, but derived affected rows is {len(affected_sorted)}")
            return 1
        dyn272_by_sha = {r["sha256"]: r for r in dyn272_rows}
        mismatches = []
        for row in affected_sorted:
            dyn272 = dyn272_by_sha.get(row["sha256"])
            if not dyn272:
                mismatches.append(f"Missing in dyn-272: {row['sha256']}")
                continue
            if dyn272["census_band"] != row["census_band"]:
                mismatches.append(f"Band mismatch for {row['sha256']}: dyn-272={dyn272['census_band']}, derived={row['census_band']}")
            if dyn272["volume_tol_rel"] != row["volume_tol_rel"]:
                mismatches.append(f"Tolerance mismatch for {row['sha256']}")
            if dyn272["rel_volume_err"] != row["rel_volume_err"]:
                mismatches.append(f"rel_volume_err mismatch for {row['sha256']}")
            if dyn272["max_vertex_dist_mm"] != row["max_vertex_dist_mm"]:
                mismatches.append(f"max_vertex_dist_mm mismatch for {row['sha256']}")
            if dyn272["local_path"] != row["local_path"]:
                mismatches.append(f"local_path mismatch for {row['sha256']}")
        if mismatches:
            print("ERROR: Parts CSV verification against dyn-272 failed:")
            for m in mismatches[:10]:
                print(f"  {m}")
            if len(mismatches) > 10:
                print(f"  ... and {len(mismatches) - 10} more")
            return 1
        print(f"Parts CSV verification against dyn-272: {len(affected_sorted)} affected rows match")

    rows: list[dict[str, str]] = []
    mismatches: list[tuple[dict[str, str], str]] = []
    for source in dyn298_rows:
        key = (source["category"], source["description"])
        if key not in observed:
            raise KeyError(f"unmapped dyn-298 check: {key[0]} / {key[1]}")
        mine = observed[key]
        expected = source["expected"]
        published = source["observed"]
        row = {
            "check_id": f"C{len(rows) + 1:03d}",
            "category": source["category"],
            "description": source["description"],
            "expected": expected,
            "observed": mine,
            "result": "MATCH" if expected == mine and published == mine else "MISMATCH",
        }
        rows.append(row)
        if row["result"] != "MATCH":
            mismatches.append((row, published))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"dyn-298 recount: {len(rows)} checks, {len(mismatches)} mismatches")
    print(f"output: {args.out}")
    for row, published in mismatches:
        print("MISMATCH %s %s: expected=%s observed=%s published=%s"
              % (row["check_id"], row["description"], row["expected"],
                 row["observed"], published))
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
