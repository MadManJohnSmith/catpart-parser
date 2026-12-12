#!/usr/bin/env python3
"""Independent recount of dyn-373 (dyn-385): re-derive its 26 checks.

All observed values are computed solely from the committed dyn-125
development CSVs (`dyn-125-dev-parts.csv`, `dyn-125-dev-summary.csv`).
The dyn-373 checks CSV is read only as the audit target (check ids,
descriptions, and the published expected/observed strings are compared
against the values derived here); no aggregate from dyn-373, dyn-363,
or any earlier recount is used as an input to a derivation. Nothing
under dyn-125, dyn-272, dyn-317, dyn-327, dyn-340, dyn-350, dyn-363, or
dyn-373 is written. No corpus, STEP, runtime JSONL, or held-out v2
data is read.

While dyn-373 is unmerged, materialize its CSV with:
  git show origin/fleet/dyn-373-dyn363-recount:docs/evidence/data/dyn-373-dyn363-recount-checks.csv > /tmp/opencode/dyn385/dyn-373-checks.csv
and pass it via --dyn373-csv. Output defaults to
docs/evidence/data/dyn-385-dyn373-recount-checks.csv.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DATA = ROOT / "docs" / "evidence" / "data"
PARTS_PATH = EVIDENCE_DATA / "dyn-125-dev-parts.csv"
SUMMARY_PATH = EVIDENCE_DATA / "dyn-125-dev-summary.csv"
DEFAULT_TARGET = EVIDENCE_DATA / "dyn-373-dyn363-recount-checks.csv"
DEFAULT_OUT = EVIDENCE_DATA / "dyn-385-dyn373-recount-checks.csv"
CURVED_COUNT_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
SUMMARY_HEADLINE_ROWS = {
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
}
CAVEAT_THRESHOLD = 0.1
CHORD_FLOOR = 1e-4
VERTEX_LIMIT_MM = 1e-3
OUTPUT_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAVEAT_BAND_ORDER = (
    ("C018", "planar_only"),
    ("C019", "planar_cyl"),
    ("C020", "unfit_with_bspline_bytes"),
    ("C021", "unfit_other"),
    ("C022", "no_closed_shell"),
)


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def parse_registered_tolerance(raw: str) -> float | None:
    try:
        value = float(raw.strip())
    except ValueError:
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def has_curved_surface(row: dict[str, str]) -> bool:
    return any(int(row[field] or 0) > 0 for field in CURVED_COUNT_FIELDS)


def derive_observed_values(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    summary_by_row = {entry["row"]: entry for entry in summary}
    headline = summary_by_row["all_dev_parts"]

    exact_parts = [row for row in parts if row["status"] == "exact_ok"]
    registered: list[tuple[dict[str, str], float]] = []
    unregistered = 0
    for row in exact_parts:
        tolerance = parse_registered_tolerance(row["volume_tol_rel"])
        if tolerance is None:
            unregistered += 1
        else:
            registered.append((row, tolerance))

    tolerances = [tolerance for _, tolerance in registered]
    flagged = [(row, tol) for row, tol in registered if tol > CAVEAT_THRESHOLD]
    flagged_counts = Counter(row["census_band"] for row, _ in flagged)
    registered_counts = Counter(row["census_band"] for row, _ in registered)
    census_bands = sorted({row["census_band"] for row in parts})
    planar_exact = [(row, tol) for row, tol in registered if not has_curved_surface(row)]
    curved_exact = [(row, tol) for row, tol in registered if has_curved_surface(row)]

    expected_summary_rows = SUMMARY_HEADLINE_ROWS | {f"band_{band}" for band in census_bands}
    summary_rows_present = sum(1 for name in summary_by_row if name in expected_summary_rows)

    values: dict[str, str] = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact_parts)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(unregistered),
        "C007": str(len(registered)),
        "C008": str(len(flagged)),
        "C009": str(round(max(tolerances), 6)),
        "C010": str(sum(1 for tol in tolerances if tol > 1.0)),
        "C011": str(len(planar_exact)),
        "C012": str(sorted({tol for _, tol in planar_exact})),
        "C013": str(len(curved_exact)),
        "C014": str(min(tol for _, tol in curved_exact)),
        "C015": str(sum(1 for _, tol in curved_exact if tol < CHORD_FLOOR)),
        "C016": str(
            sum(1 for row, tol in registered if float(row["rel_volume_err"]) <= tol)
        ),
        "C017": str(
            sum(
                1
                for row, _ in registered
                if float(row["max_vertex_dist_mm"]) <= VERTEX_LIMIT_MM
            )
        ),
        "C023": str(summary_rows_present),
        "C024": str(sum(registered_counts[band] for band in census_bands)),
        "C025": str(sum(flagged_counts.get(band, 0) for band in census_bands)),
        "C026": repr(max(tolerances)),
    }
    for check_id, band in CAVEAT_BAND_ORDER:
        values[check_id] = str(flagged_counts.get(band, 0))
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_PATH)
    parser.add_argument("--summary", type=Path, default=SUMMARY_PATH)
    parser.add_argument(
        "--dyn373-csv",
        type=Path,
        default=DEFAULT_TARGET,
        help="dyn-373 checks CSV under audit (expected/observed only)",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    derived = derive_observed_values(load_rows(args.parts), load_rows(args.summary))
    target_rows = load_rows(args.dyn373_csv)

    out_rows: list[dict[str, str]] = []
    mismatches: list[str] = []
    for target in target_rows:
        check_id = target["check_id"]
        if check_id not in derived:
            raise KeyError(f"no dyn-125 derivation mapped for dyn-373 check {check_id}")
        observed = derived[check_id]
        is_match = observed == target["expected"] == target["observed"]
        if not is_match:
            mismatches.append(check_id)
        out_rows.append(
            {
                "check_id": check_id,
                "category": target["category"],
                "description": target["description"],
                "expected": target["expected"],
                "observed": observed,
                "result": "MATCH" if is_match else "MISMATCH",
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)

    matches = len(out_rows) - len(mismatches)
    print(f"dyn-373 recount: {len(out_rows)} checks, {matches} MATCH, {len(mismatches)} mismatches")
    print(f"output: {args.out}")
    for row in out_rows:
        if row["result"] != "MATCH":
            print(
                f"MISMATCH {row['check_id']}: "
                f"expected={row['expected']} observed={row['observed']}"
            )
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
