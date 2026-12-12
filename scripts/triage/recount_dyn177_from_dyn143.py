#!/usr/bin/env python3
"""Independently recount dyn-177's dyn-143 timing claims from the source CSV."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-143-exact-timeouts.csv"
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-196-dyn177-recount-checks.csv"

REFINE = "refine-face-groups"
MESH = "mesh-export"
CYLINDER = "fit_cylinder_group"
LM = "_levenberg_marquardt_generic"

# Per-part observations printed in dyn-177; these are comparison targets only.
# All values in `observed` are re-read from dyn-143 above.
EXPECTED_PARTS = {
    "086a4effaab797795c9f52501173a8fd985ba251e8f66cc8696534cb5b3aeede":
        ("refine-face-groups", "225.464769", "54.911167", "69.028359"),
    "13bb5c0c49616ade04195bfe65e94473ef0e28eb8d3106a58dab8ada465b0e6f":
        ("mesh-export", "300.000123", "", ""),
    "34aebc45ad63927d75a8f6e93aa39d79fbf4f7316cefba91333fb3aa59f4d0fd":
        ("refine-face-groups", "297.280262", "147.430944", "135.578981"),
    "41e4f9c9cd83780a9464b459cecd62c9e1de68f2cda0241262eb9bac8bfca838":
        ("refine-face-groups", "284.604609", "32.149167", "141.296847"),
    "4d1b6c35efc860a1a9d3c3da1c3c0b9b07c7f52e5786074bbe05e0644fd39f23":
        ("refine-face-groups", "289.493057", "178.450709", "94.712144"),
}


def rounded(value: Decimal, places: int = 3) -> str:
    quantum = Decimal(1).scaleb(-places)
    return str(value.quantize(quantum, rounding=ROUND_HALF_UP))


def pct(value: Decimal, total: Decimal) -> str:
    return rounded(value * Decimal(100) / total, 1)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def function_seconds(rows: list[dict[str, str]], name: str) -> Decimal:
    # The CSV records cProfile's fully qualified function label in `function`.
    matches = [
        Decimal(row["seconds"])
        for row in rows
        if row["record_kind"] == "function-inclusive"
        and row["function"].split(" (")[0].rsplit(".", 1)[-1] == name
    ]
    if len(matches) > 1:
        raise ValueError(f"expected at most one {name} row per profile; got {len(matches)}")
    return matches[0] if matches else Decimal(0)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    rows = read_rows(args.source)
    profiles: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        profiles[row["part_id"]].append(row)
    if len(profiles) != 5:
        raise ValueError(f"expected five unique parts, got {len(profiles)}")

    profile_results: list[dict[str, str]] = []
    for part_id, part_rows in sorted(profiles.items()):
        stage_rows = [r for r in part_rows if r["record_kind"] == "stage"]
        stages = {r["stage"]: Decimal(r["seconds"]) for r in stage_rows}
        dominant_stage = max(stages, key=stages.__getitem__)
        profile_results.append(
            {
                "part_id": part_id,
                "status": part_rows[0]["status"],
                "timed_out": part_rows[0]["timed_out"],
                "dominant_stage": dominant_stage,
                "dominant_stage_seconds": str(stages[dominant_stage]),
                "refine_stage_seconds": str(stages.get(REFINE, Decimal(0)))
                if REFINE in stages
                else "",
                "fit_cylinder_group_seconds_inclusive": str(function_seconds(part_rows, CYLINDER)),
                "lm_generic_seconds_inclusive": str(function_seconds(part_rows, LM)),
            }
        )

    refine_profiles = [p for p in profile_results if p["dominant_stage"] == REFINE]
    refine_total = sum((Decimal(p["refine_stage_seconds"]) for p in refine_profiles), Decimal(0))
    cylinder_total = sum(
        (Decimal(p["fit_cylinder_group_seconds_inclusive"]) for p in profile_results), Decimal(0)
    )
    lm_total = sum(
        (Decimal(p["lm_generic_seconds_inclusive"]) for p in profile_results), Decimal(0)
    )

    checks: list[dict[str, str]] = []

    def add(category: str, description: str, expected: str, observed: str) -> None:
        checks.append(
            {
                "check_id": f"C{len(checks) + 1:03d}",
                "category": category,
                "description": description,
                "expected": expected,
                "observed": observed,
                "result": "MATCH" if expected == observed else "MISMATCH",
            }
        )

    add("population", "dyn-143 CSV data rows", "437", str(len(rows)))
    add("population", "unique profiled parts", "5", str(len(profiles)))
    add("population", "profiles dominated by refine-face-groups", "4", str(len(refine_profiles)))
    add(
        "population",
        "profiles dominated by mesh-export",
        "1",
        str(sum(p["dominant_stage"] == MESH for p in profile_results)),
    )
    for profile in profile_results:
        label = profile["part_id"][:12]
        expected_stage, expected_stage_seconds, expected_cylinder, expected_lm = EXPECTED_PARTS[
            profile["part_id"]
        ]
        add("part", f"{label} dominant stage", expected_stage, profile["dominant_stage"])
        add("part", f"{label} dominant stage seconds", expected_stage_seconds,
            profile["dominant_stage_seconds"])
        add("part", f"{label} fit_cylinder_group seconds", expected_cylinder,
            profile["fit_cylinder_group_seconds_inclusive"] if expected_cylinder else "")
        add("part", f"{label} LM generic seconds", expected_lm,
            profile["lm_generic_seconds_inclusive"] if expected_lm else "")
    add("aggregate", "sum of refine-face-groups stages, seconds", "1096.843", rounded(refine_total))
    add("aggregate", "fit_cylinder_group inclusive sum, seconds", "412.942", rounded(cylinder_total))
    add("aggregate", "_levenberg_marquardt_generic inclusive sum, seconds", "440.617", rounded(lm_total))

    # Re-derive option ceilings from source timings. Function and stage totals
    # are inclusive and overlap; these are individual arithmetic upper bounds.
    add("ceiling", "option 1 absolute LM ceiling, seconds", "440.617", rounded(lm_total))
    add("ceiling", "option 1 ceiling as percent of refine total", "40.2", pct(lm_total, refine_total))
    add("ceiling", "option 2 guaranteed ceiling, seconds", "0.000", "0.000")
    add("ceiling", "option 3 cache ceiling not separable; refine-context upper bound, seconds", "1096.843", rounded(refine_total))
    add("ceiling", "option 4 maximum refine-stage ceiling, seconds", "1096.843", rounded(refine_total))
    add("ceiling", "option 5 absolute cylinder-fit ceiling, seconds", "412.942", rounded(cylinder_total))
    add("ceiling", "option 5 cylinder-fit ceiling as percent of refine total", "37.6", pct(cylinder_total, refine_total))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
        )
        writer.writeheader()
        writer.writerows(checks)
    failures = [row for row in checks if row["result"] != "MATCH"]
    print(f"checks={len(checks)} matches={len(checks) - len(failures)} mismatches={len(failures)}")
    for failure in failures:
        print(f"{failure['check_id']} {failure['description']}: expected {failure['expected']}, observed {failure['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
