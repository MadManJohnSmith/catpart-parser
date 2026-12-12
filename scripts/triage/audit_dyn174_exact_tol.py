#!/usr/bin/env python3
"""Independent recount of the dyn-125 exact-metric tolerance caveat (dyn-174).

Reads the committed dyn-125 parts/summary CSVs read-only and recounts, with
the pre-registered chord rule:

* the exact_ok population (530 / 1,381),
* how many exact rows carry an applied volume tolerance above 0.1
  (declared 39 / 530, maximum 8.617412),
* the applied-tolerance distribution per census band (quantiles and maxima),
* the list of exact rows with an applied tolerance above 0.1,

and verifies that no exact_ok row is left without a registered tolerance.

The pre-registered chord rule is the Rule 3 threshold persisted per row as
``volume_tol_rel``: ``1e-6`` for all-PLANE solids, otherwise the emitter's
declared chord-height volume bound with a ``1e-4`` floor for curved solids
(``_chord_volume_tolerance`` in ``src/catpart/brep/exact_solid.py`` and
``validate_exact_step`` in ``scripts/triage/exact_step_validate.py``).  The
emitted STEP is not retained, so the bound itself cannot be recomputed from
the committed artifacts; this audit checks the branch rule and the floor
against the persisted applied tolerance.

Quantiles use linear interpolation at ``(n - 1) * p`` (the common
numpy/R type-7 definition).

No dyn-125 artifact is written.  Outputs (under docs/evidence/data/):
``dyn-174-exact-tol-checks.csv``, ``dyn-174-exact-tol-bands.csv`` and
``dyn-174-exact-tol-parts.csv``.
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
PARTS = DATA / "dyn-125-dev-parts.csv"
SUMMARY = DATA / "dyn-125-dev-summary.csv"

# Declared in README.md / README.es.md / docs/exact-step-progress.md: 39 exact
# rows carry an applied tolerance above 0.1; the maximum is 8.617412.
CAVEAT_THRESHOLD = 0.1
DECLARED_EXACT = 530
DECLARED_TOTAL = 1381
DECLARED_GT_THRESHOLD = 39
DECLARED_MAX_TOL = 8.617412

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


def quantile(values: list[float], p: float) -> float:
    """Type-7 quantile: linear interpolation at (n - 1) * p."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("quantile of empty sample")
    position = (len(ordered) - 1) * p
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(
        self, category: str, description: str, expected: Any, observed: Any
    ) -> None:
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


def band_rows(exact: list[dict[str, str]]) -> list[dict[str, str]]:
    """Distribution rows: ALL, planar/curved classes, then census bands."""
    groups: list[tuple[str, list[dict[str, str]]]] = [
        ("ALL", exact),
        ("class_planar", [r for r in exact if not is_curved(r)]),
        ("class_curved", [r for r in exact if is_curved(r)]),
    ]
    for band in BAND_ORDER:
        groups.append((band, [r for r in exact if r["census_band"] == band]))

    rows: list[dict[str, str]] = []
    for name, group in groups:
        tols = sorted(float(r["volume_tol_rel"]) for r in group)
        if not tols:
            rows.append(
                {
                    "band": name,
                    "n_exact": "0",
                    "min": "",
                    "p25": "",
                    "median": "",
                    "p75": "",
                    "p90": "",
                    "p95": "",
                    "p99": "",
                    "max": "",
                    "n_gt_0.1": "0",
                }
            )
            continue
        rows.append(
            {
                "band": name,
                "n_exact": str(len(tols)),
                "min": repr(tols[0]),
                "p25": repr(quantile(tols, 0.25)),
                "median": repr(quantile(tols, 0.50)),
                "p75": repr(quantile(tols, 0.75)),
                "p90": repr(quantile(tols, 0.90)),
                "p95": repr(quantile(tols, 0.95)),
                "p99": repr(quantile(tols, 0.99)),
                "max": repr(tols[-1]),
                "n_gt_0.1": str(sum(1 for t in tols if t > CAVEAT_THRESHOLD)),
            }
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--out-dir", type=Path, default=DATA)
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

    # Tolerance registration: every exact row must carry a finite, positive
    # applied tolerance.  A blank cell is the failure mode this guards.
    blank = [r for r in exact if not r["volume_tol_rel"].strip()]
    audit.add(
        "tolerance_registration", "exact rows with blank tolerance", 0, len(blank)
    )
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
        round(max_tol, 6),
    )
    audit.add(
        "caveat",
        "exact rows with applied tolerance > 1.0",
        3,
        sum(1 for t in tols if t > 1.0),
    )

    # Pre-registered chord rule: 1e-6 for all-PLANE solids, otherwise the
    # declared chord bound with a 1e-4 floor on curved solids.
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
    audit.add(
        "caveat_by_band",
        "affected rows in planar_only",
        0,
        band_counts.get("planar_only", 0),
    )
    audit.add(
        "caveat_by_band",
        "affected rows in planar_cyl",
        26,
        band_counts.get("planar_cyl", 0),
    )
    audit.add(
        "caveat_by_band",
        "affected rows in unfit_with_bspline_bytes",
        1,
        band_counts.get("unfit_with_bspline_bytes", 0),
    )
    audit.add(
        "caveat_by_band",
        "affected rows in unfit_other",
        12,
        band_counts.get("unfit_other", 0),
    )
    audit.add(
        "caveat_by_band",
        "affected rows in no_closed_shell",
        0,
        band_counts.get("no_closed_shell", 0),
    )

    bands = band_rows(exact)
    audit.add("bands", "band rows", len(BAND_ORDER) + 3, len(bands))
    audit.add(
        "bands",
        "census band exact counts sum to exact_ok",
        DECLARED_EXACT,
        sum(int(row["n_exact"]) for row in bands if row["band"] in BAND_ORDER),
    )
    audit.add(
        "bands",
        "band rows with tolerance > 0.1 sum to the affected count",
        DECLARED_GT_THRESHOLD,
        sum(int(row["n_gt_0.1"]) for row in bands if row["band"] in BAND_ORDER),
    )
    audit.add(
        "bands",
        "ALL row maximum matches the exact-row maximum",
        repr(max_tol),
        next(row["max"] for row in bands if row["band"] == "ALL"),
    )

    out_checks = args.out_dir / "dyn-174-exact-tol-checks.csv"
    out_bands = args.out_dir / "dyn-174-exact-tol-bands.csv"
    out_parts = args.out_dir / "dyn-174-exact-tol-parts.csv"

    audit.write(out_checks)
    with out_bands.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(bands[0].keys()))
        writer.writeheader()
        writer.writerows(bands)
    with out_parts.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "sha256",
                "census_band",
                "volume_tol_rel",
                "rel_volume_err",
                "max_vertex_dist_mm",
                "local_path",
            ],
        )
        writer.writeheader()
        for row, tol in affected:
            writer.writerow(
                {
                    "sha256": row["sha256"],
                    "census_band": row["census_band"],
                    "volume_tol_rel": repr(tol),
                    "rel_volume_err": row["rel_volume_err"],
                    "max_vertex_dist_mm": row["max_vertex_dist_mm"],
                    "local_path": row["local_path"],
                }
            )

    print(
        "dyn-174 exact-tolerance recount: %d rows, %d exact, %d with tol > 0.1, "
        "max %r" % (n, n_exact, len(affected), max_tol)
    )
    print("checks: %d, mismatches: %d" % (len(audit.checks), len(audit.failures)))
    for path in (out_checks, out_bands, out_parts):
        print("output: %s" % path)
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
