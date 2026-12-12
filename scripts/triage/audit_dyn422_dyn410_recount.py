#!/usr/bin/env python3
"""dyn-422: independent recount of dyn-410's 26 checks against dyn-402.

Every observed value is recomputed from the committed dyn-125
development CSVs alone (``dyn-125-dev-parts.csv``, one row per part,
and ``dyn-125-dev-summary.csv``), read-only. The dyn-410 checks CSV,
supplied via ``--dyn410-csv``, is only the audit target: check ids,
categories, descriptions, and published expected/observed strings.
No aggregate published by dyn-410, dyn-402, dyn-385, or any earlier
recount enters a derivation, and nothing under those tickets (or
dyn-125) is written. No corpus, STEP, runtime JSONL, or held-out v2
data is read.

While dyn-410 is unmerged, materialize its CSV with:
  git show origin/fleet/dyn-410-dyn402-recount:docs/evidence/data/dyn-410-dyn402-recount-checks.csv > /tmp/opencode/dyn422/dyn-410-checks.csv
and pass it via ``--dyn410-csv``. Output defaults to
``docs/evidence/data/dyn-422-dyn410-recount-checks.csv``.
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
DEFAULT_TARGET = EVIDENCE_DATA / "dyn-410-dyn402-recount-checks.csv"
DEFAULT_OUT = EVIDENCE_DATA / "dyn-422-dyn410-recount-checks.csv"
CURVED_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
HEADLINE_ROWS = ("all_dev_parts", "census_closed_shell_population", "pilot_planar_ceiling_slice")
FLAG_LIMIT = 0.1
CURVED_FLOOR = 1e-4
VERTEX_LIMIT = 1e-3
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def registered_tolerance(raw: str) -> float | None:
    try:
        value = float(raw.strip())
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def is_curved(row: dict[str, str]) -> bool:
    return any(int(row[field] or 0) > 0 for field in CURVED_FIELDS)


def derive(parts: list[dict[str, str]], summary: list[dict[str, str]]) -> dict[str, str]:
    summary_by_name = {entry["row"]: entry for entry in summary}
    headline = summary_by_name["all_dev_parts"]
    exact = [row for row in parts if row["status"] == "exact_ok"]
    pairs: list[tuple[dict[str, str], float]] = []
    missing = 0
    for row in exact:
        tol = registered_tolerance(row["volume_tol_rel"])
        if tol is None:
            missing += 1
        else:
            pairs.append((row, tol))
    all_tols = [tol for _, tol in pairs]
    over_limit = [(row, tol) for row, tol in pairs if tol > FLAG_LIMIT]
    over_by_band = Counter(row["census_band"] for row, _ in over_limit)
    exact_by_band = Counter(row["census_band"] for row, _ in pairs)
    bands_present = sorted({row["census_band"] for row in parts})
    flat = [(row, tol) for row, tol in pairs if not is_curved(row)]
    curved = [(row, tol) for row, tol in pairs if is_curved(row)]
    wanted_summary = set(HEADLINE_ROWS) | {f"band_{band}" for band in bands_present}
    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(missing),
        "C007": str(len(pairs)),
        "C008": str(len(over_limit)),
        "C009": str(round(max(all_tols), 6)),
        "C010": str(sum(1 for tol in all_tols if tol > 1.0)),
        "C011": str(len(flat)),
        "C012": str(sorted({tol for _, tol in flat})),
        "C013": str(len(curved)),
        "C014": str(min(tol for _, tol in curved)),
        "C015": str(sum(1 for _, tol in curved if tol < CURVED_FLOOR)),
        "C016": str(sum(1 for row, tol in pairs if float(row["rel_volume_err"]) <= tol)),
        "C017": str(sum(1 for row, _ in pairs if float(row["max_vertex_dist_mm"]) <= VERTEX_LIMIT)),
        "C023": str(sum(1 for name in summary_by_name if name in wanted_summary)),
        "C024": str(sum(exact_by_band[band] for band in bands_present)),
        "C025": str(sum(over_by_band.get(band, 0) for band in bands_present)),
        "C026": repr(max(all_tols)),
    }
    banded = {
        "planar_only": "C018",
        "planar_cyl": "C019",
        "unfit_with_bspline_bytes": "C020",
        "unfit_other": "C021",
        "no_closed_shell": "C022",
    }
    for band, check_id in banded.items():
        values[check_id] = str(over_by_band.get(band, 0))
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_PATH)
    parser.add_argument("--summary", type=Path, default=SUMMARY_PATH)
    parser.add_argument(
        "--dyn410-csv",
        type=Path,
        default=DEFAULT_TARGET,
        help="dyn-410 checks CSV under audit (expected/observed only)",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    derived = derive(read_csv(args.parts), read_csv(args.summary))
    out_rows: list[dict[str, str]] = []
    bad: list[str] = []
    for target in read_csv(args.dyn410_csv):
        check_id = target["check_id"]
        if check_id not in derived:
            raise KeyError(f"no dyn-125 derivation mapped for dyn-410 check {check_id}")
        observed = derived[check_id]
        matched = observed == target["expected"] == target["observed"]
        if not matched:
            bad.append(check_id)
        out_rows.append(
            {
                "check_id": check_id,
                "category": target["category"],
                "description": target["description"],
                "expected": target["expected"],
                "observed": observed,
                "result": "MATCH" if matched else "MISMATCH",
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)
    print(f"dyn-410 recount: {len(out_rows)} checks, {len(out_rows) - len(bad)} MATCH, {len(bad)} mismatches")
    print(f"output: {args.out}")
    for row in out_rows:
        if row["result"] != "MATCH":
            print(f"MISMATCH {row['check_id']}: expected={row['expected']} observed={row['observed']}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
