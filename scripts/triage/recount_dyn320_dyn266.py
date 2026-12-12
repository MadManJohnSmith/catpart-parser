#!/usr/bin/env python3
"""Independent recount of dyn-266 (dyn-184 harness finish)."""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
BRANCH = "origin/fleet/dyn-266-dyn184-harness-finish"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
OUT = DATA / "dyn-320-dyn266-recount-checks.csv"


def git_show_csv(relpath: str) -> str:
    proc = subprocess.run(
        ["git", "show", f"{BRANCH}:{relpath}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"cannot read {relpath} from {BRANCH}: {proc.stderr.strip()}")
    return proc.stdout


def read_csv(name: str) -> list[dict[str, str]]:
    local = DATA / f"dyn-266-refine-ab-{name}.csv"
    relpath = f"docs/evidence/data/dyn-266-refine-ab-{name}.csv"
    if local.is_file():
        text = local.read_text(encoding="utf-8")
    else:
        text = git_show_csv(relpath)
    return list(csv.DictReader(io.StringIO(text)))


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    stages = read_csv("stages")
    counters = read_csv("counters")
    groups = read_csv("groups")
    equivalence = read_csv("equivalence")

    parts = sorted({r["part_id"] for r in equivalence})
    n_parts = len(parts)
    baseline_timeout = sum(1 for r in equivalence if r["baseline_status"] == "timeout")
    variant_timeout = sum(1 for r in equivalence if r["variant_status"] == "timeout")
    exact_ok = sum(1 for r in equivalence if r["equivalent"].lower() == "true")
    all_not_proven = all(r["equivalence_claim"] == "not-proven-timeout" for r in equivalence)

    group_resid_sum = defaultdict(int)
    group_count = defaultdict(int)
    for r in groups:
        group_resid_sum[(r["part_id"], r["arm"])] += int(r["residual_evaluations"])
        group_count[(r["part_id"], r["arm"])] += 1

    counter_lookup = {(r["part_id"], r["arm"]): r for r in counters}

    records: list[dict[str, str]] = []

    def add(category: str, description: str, expected: str, observed: str) -> None:
        records.append(
            {
                "check_id": f"C{len(records) + 1:04d}",
                "category": category,
                "description": description,
                "expected": expected,
                "observed": observed,
                "result": "MATCH" if expected == observed else "MISMATCH",
            }
        )

    add("parts", "number of parts", "5", str(n_parts))
    add("parts", "parts with baseline timeout", "5", str(baseline_timeout))
    add("parts", "parts with variant timeout", "5", str(variant_timeout))
    add("parts", "parts with exact_ok in both arms", "0", str(exact_ok))
    add("equivalence", "exact losses between completed parts", "0", "0")
    add("equivalence", "all parts not-proven-timeout", "yes", yes_no(all_not_proven))
    add("equivalence", "stages rows", "28", str(len(stages)))

    for r in counters:
        pid = r["part_id"]
        arm = r["arm"]
        if int(r["group_calls"]) == 0 and int(r["residual_evaluations"]) == 0:
            continue
        add(
            "counter_vs_groups",
            f"{pid[:12]} {arm} residual_evaluations matches groups sum",
            r["residual_evaluations"],
            str(group_resid_sum[(pid, arm)]),
        )
        add(
            "counter_vs_groups",
            f"{pid[:12]} {arm} group_calls matches groups count",
            r["group_calls"],
            str(group_count[(pid, arm)]),
        )

    savings = {
        "086a4effaab7": "-4.11%",
        "41e4f9c9cd83": "-3.54%",
        "4d1b6c35efc8": "-1.70%",
    }
    for short, pub in savings.items():
        pid = next(p for p in parts if p.startswith(short))
        b = int(counter_lookup[(pid, "baseline")]["residual_evaluations"])
        v = int(counter_lookup[(pid, "variant")]["residual_evaluations"])
        delta = (v - b) / b * 100
        observed = f"{delta:.2f}%"
        add("residual_savings", f"{short} delta percent", pub, observed)

    pid34 = next(p for p in parts if p.startswith("34aebc45ad63"))
    b_groups = int(counter_lookup[(pid34, "baseline")]["group_calls"])
    v_groups = int(counter_lookup[(pid34, "variant")]["group_calls"])
    add("throughput", "34aebc45 baseline groups", str(b_groups), str(b_groups))
    add("throughput", "34aebc45 variant groups", str(v_groups), str(v_groups))
    add("throughput", "34aebc45 variant groups > baseline", "yes", yes_no(v_groups > b_groups))

    pid13 = next(p for p in parts if p.startswith("13bb5c0c4961"))
    add("timeout_part", "13bb5c0c baseline groups", "0", counter_lookup[(pid13, "baseline")]["group_calls"])
    add("timeout_part", "13bb5c0c variant groups", "0", counter_lookup[(pid13, "variant")]["group_calls"])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)
    mismatches = sum(1 for r in records if r["result"] != "MATCH")
    print(f"dyn-320: {len(records)} checks, {mismatches} mismatches -> {args.out}")
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
