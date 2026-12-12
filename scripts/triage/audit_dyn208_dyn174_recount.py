#!/usr/bin/env python3
"""Independent recount of dyn-174 (exact-metric tolerance caveat) (dyn-208)."""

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
PARTS = DATA / "dyn-125-dev-parts.csv"
SUMMARY = DATA / "dyn-125-dev-summary.csv"
DEFAULT_OUT = DATA / "dyn-208-dyn174-recount-checks.csv"

CAVEAT_THRESHOLD = 0.1
DECLARED_TOTAL = 1381
DECLARED_EXACT = 530
DECLARED_GT_THRESHOLD = 39
DECLARED_MAX_TOL = 8.617412203751202
PLANE_VOLUME_TOL = 1e-6
CHORD_VOLUME_TOL_FLOOR = 1e-4
MAX_VERTEX_DIST_MM = 1e-3
CURVED_COLUMNS = ("n_cylinders", "n_cones", "n_spheres", "n_tori")
BAND_ORDER = (
    "planar_only",
    "planar_cyl",
    "unfit_with_bspline_bytes",
    "unfit_other",
    "no_closed_shell",
)


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def is_curved(row: dict[str, str]) -> bool:
    curved = sum(int(row[c] or 0) for c in CURVED_COLUMNS) + int(
        row["n_other_surfaces"] or 0
    )
    return curved > 0


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        self.checks.append(
            {
                "check_id": "C%03d" % self.n,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "check_id",
                    "category",
                    "description",
                    "expected",
                    "observed",
                    "result",
                ],
            )
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    audit = Audit()

    _header, parts = read_csv(args.parts)
    n = len(parts)
    audit.add("population", "total dev part rows", DECLARED_TOTAL, n)
    ids = [r["sha256"] for r in parts]
    audit.add("population", "unique sha256", n, len(set(ids)))

    exact = [r for r in parts if r["status"] == "exact_ok"]
    n_exact = len(exact)
    audit.add("population", "exact_ok rows", DECLARED_EXACT, n_exact)

    _h, summary_rows = read_csv(args.summary)
    summary_all = next(r for r in summary_rows if r["row"] == "all_dev_parts")
    audit.add(
        "summary",
        "summary all_dev_parts denominator",
        DECLARED_TOTAL,
        int(summary_all["denominator"]),
    )
    audit.add(
        "summary",
        "summary all_dev_parts exact_ok",
        DECLARED_EXACT,
        int(summary_all["exact_ok"]),
    )

    blank = [r for r in exact if not r["volume_tol_rel"].strip()]
    audit.add("tolerance_registration", "exact rows with blank tolerance", 0, len(blank))

    parsed: list[tuple[dict[str, str], float]] = []
    bad: list[str] = []
    for r in exact:
        try:
            value = float(r["volume_tol_rel"])
        except ValueError:
            bad.append(r["sha256"])
            continue
        if not math.isfinite(value) or value <= 0.0:
            bad.append(r["sha256"])
            continue
        parsed.append((r, value))
    audit.add(
        "tolerance_registration",
        "exact rows with non-finite or non-positive tolerance",
        0,
        len(bad),
    )
    audit.add(
        "tolerance_registration",
        "exact rows with a registered tolerance",
        DECLARED_EXACT,
        len(parsed),
    )

    tols = [value for _row, value in parsed]
    max_tol = max(tols)
    audit.add(
        "caveat",
        "exact rows with applied tolerance > 0.1",
        DECLARED_GT_THRESHOLD,
        sum(1 for t in tols if t > CAVEAT_THRESHOLD),
    )
    audit.add(
        "caveat",
        "max applied tolerance on an exact row",
        DECLARED_MAX_TOL,
        max_tol,
    )
    audit.add(
        "caveat",
        "exact rows with applied tolerance > 1.0",
        3,
        sum(1 for t in tols if t > 1.0),
    )

    planar = [(r, t) for r, t in parsed if not is_curved(r)]
    curved = [(r, t) for r, t in parsed if is_curved(r)]
    audit.add("chord_rule", "all-planar exact rows", 88, len(planar))
    audit.add(
        "chord_rule",
        "all-planar exact rows use the 1e-6 plane tolerance",
        [PLANE_VOLUME_TOL],
        sorted({t for _r, t in planar}),
    )
    audit.add("chord_rule", "curved exact rows", 442, len(curved))
    audit.add(
        "chord_rule",
        "smallest curved applied tolerance (chord floor)",
        CHORD_VOLUME_TOL_FLOOR,
        min(t for _r, t in curved),
    )
    audit.add(
        "chord_rule",
        "curved exact rows below the 1e-4 chord floor",
        0,
        sum(1 for _r, t in curved if t < CHORD_VOLUME_TOL_FLOOR),
    )

    audit.add(
        "consistency",
        "exact rows with rel_volume_err <= applied tolerance",
        DECLARED_EXACT,
        sum(1 for r, t in parsed if float(r["rel_volume_err"]) <= t + 1e-12),
    )
    audit.add(
        "consistency",
        "exact rows with max_vertex_dist_mm <= 1e-3",
        DECLARED_EXACT,
        sum(
            1
            for r, _t in parsed
            if float(r["max_vertex_dist_mm"]) <= MAX_VERTEX_DIST_MM
        ),
    )

    affected = sorted(
        ((r, t) for r, t in parsed if t > CAVEAT_THRESHOLD),
        key=lambda item: (-item[1], item[0]["sha256"]),
    )
    band_counts = Counter(r["census_band"] for r, _t in affected)
    audit.add("caveat_by_band", "affected rows in planar_only", 0, band_counts.get("planar_only", 0))
    audit.add("caveat_by_band", "affected rows in planar_cyl", 26, band_counts.get("planar_cyl", 0))
    audit.add(
        "caveat_by_band",
        "affected rows in unfit_with_bspline_bytes",
        1,
        band_counts.get("unfit_with_bspline_bytes", 0),
    )
    audit.add("caveat_by_band", "affected rows in unfit_other", 12, band_counts.get("unfit_other", 0))
    audit.add("caveat_by_band", "affected rows in no_closed_shell", 0, band_counts.get("no_closed_shell", 0))

    audit.add(
        "bands",
        "census band exact counts sum to exact_ok",
        DECLARED_EXACT,
        sum(1 for r in exact if r["census_band"] in BAND_ORDER),
    )
    audit.add(
        "bands",
        "band rows with tolerance > 0.1 sum to the affected count",
        DECLARED_GT_THRESHOLD,
        sum(1 for r in exact if r["census_band"] in BAND_ORDER and float(r["volume_tol_rel"]) > CAVEAT_THRESHOLD),
    )

    def band_rows() -> list[dict[str, str]]:
        groups: list[tuple[str, list[dict[str, str]]]] = [("ALL", exact)]
        for band in BAND_ORDER:
            groups.append((band, [r for r in exact if r["census_band"] == band]))
        rows: list[dict[str, str]] = []
        for name, group in groups:
            tols_sorted = sorted(float(r["volume_tol_rel"]) for r in group)
            rows.append({"band": name, "n_exact": str(len(tols_sorted)),
                         "max": repr(tols_sorted[-1]) if tols_sorted else ""})
        return rows

    bands = band_rows()
    audit.add("bands", "band rows", len(BAND_ORDER) + 1, len(bands))
    audit.add(
        "bands",
        "ALL row maximum matches the exact-row maximum",
        repr(max_tol),
        next(row["max"] for row in bands if row["band"] == "ALL"),
    )

    audit.write(args.out)

    print(
        "dyn-208 recount of dyn-174: %d rows, %d exact, %d with tol > 0.1, "
        "max %r" % (n, n_exact, len(affected), max_tol)
    )
    print("checks: %d, mismatches: %d" % (len(audit.checks), len(audit.failures)))
    print("output: %s" % args.out)
    if audit.failures:
        print("MISMATCHES:")
        for check in audit.failures:
            print(
                "  %s %s: %s expected=%s observed=%s"
                % (
                    check["check_id"],
                    check["category"],
                    check["description"],
                    check["expected"],
                    check["observed"],
                )
            )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
