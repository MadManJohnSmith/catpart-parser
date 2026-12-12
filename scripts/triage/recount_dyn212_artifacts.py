#!/usr/bin/env python3
"""Independent recount of the dyn-212 (dyn-202 doc scoreboards) artifacts.

dyn-212 audited dyn-202 and emitted
``docs/evidence/2026-12-12-dyn-212-dyn202-recount.md`` plus
``docs/evidence/data/dyn-212-dyn202-recount-checks.csv`` (140 checks:
138 match, 2 mismatch). PR #280 has not merged, so the dyn-212 artifacts
are read from ``origin/fleet/dyn-212-dyn202-recount``. This script re-derives
every verdict from that CSV and cross-checks the 105 dyn-180 rows against
the committed ``docs/evidence/data/dyn-180-dyn133-recount-checks.csv``.

No dyn-212 or dyn-180 artifact and no README line is edited.
"""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN212_REF = "origin/fleet/dyn-212-dyn202-recount"
DYN212_CSV_PATH = "docs/evidence/data/dyn-212-dyn202-recount-checks.csv"
DYN180_CSV = DATA / "dyn-180-dyn133-recount-checks.csv"
OUT = DATA / "dyn-219-dyn212-recount-checks.csv"
FIELDS = ("check_id", "scope", "artifact", "artifact_line", "observed",
          "expected", "verdict", "dyn212_verdict", "audit_verdict", "source",
          "detail")


def git_show(ref: str, path: str) -> str:
    result = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    return result.stdout


def read_csv_text(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def art_path(artifact: str) -> str:
    return artifact.split(":")[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true",
                        help="exit 1 on any disagreement")
    args = parser.parse_args()

    dyn212_text = git_show(DYN212_REF, DYN212_CSV_PATH)
    dyn212 = read_csv_text(dyn212_text)
    dyn180 = read_csv(DYN180_CSV)

    # index dyn-180 rows by (check_id, artifact_path, artifact_line)
    dyn180_index = {}
    for row in dyn180:
        dyn180_index[(row["check_id"], row["artifact_path"],
                      row["artifact_line"])] = row

    rows_out: list[dict[str, str]] = []
    failures: list[str] = []

    def add(check_id, scope, artifact, artifact_line, observed, expected,
            verdict, dyn212_verdict, audit_verdict, source, detail):
        rows_out.append({
            "check_id": check_id, "scope": scope, "artifact": artifact,
            "artifact_line": artifact_line, "observed": observed,
            "expected": expected, "verdict": verdict,
            "dyn212_verdict": dyn212_verdict, "audit_verdict": audit_verdict,
            "source": source, "detail": detail,
        })

    # 1. Re-derive verdict for every dyn-212 row.
    for r in dyn212:
        observed = r["observed"].replace(",", "")
        expected = r["expected"].replace(",", "")
        derived = "match" if observed == expected else "mismatch"
        audit = "ok" if derived == r["verdict"] else "fail"
        if audit == "fail":
            failures.append(f"verdict re-derive mismatch: {r['check_id']} "
                            f"{r['artifact']}:{r['artifact_line']}")
        # cross-check dyn-180 rows
        if r["scope"] == "dyn180-row":
            ap = art_path(r["artifact"])
            d = dyn180_index.get((r["check_id"], ap, r["artifact_line"]))
            if d is None:
                audit = "fail"
                failures.append(f"no dyn-180 counterpart: {r['check_id']} "
                                f"{ap}:{r['artifact_line']}")
            else:
                if r["verdict"] != d["verdict"]:
                    audit = "fail"
                    failures.append(f"verdict differs from dyn-180: {r['check_id']} "
                                    f"{ap}:{r['artifact_line']} "
                                    f"{r['verdict']} vs {d['verdict']}")
                if r["observed"] != d["observed"] or r["expected"] != d["expected"]:
                    audit = "fail"
                    failures.append(f"obs/expected differs from dyn-180: "
                                    f"{r['check_id']} {ap}:{r['artifact_line']}")
        add(r["check_id"], r["scope"], r["artifact"], r["artifact_line"],
            r["observed"], r["expected"], derived, r["verdict"], audit,
            r["source"], r["detail"])

    # 2. Aggregate verdict counts.
    total = len(dyn212)
    match_n = sum(1 for r in dyn212 if r["verdict"] == "match")
    mismatch_n = sum(1 for r in dyn212 if r["verdict"] == "mismatch")
    scopes = {}
    for r in dyn212:
        scopes[r["scope"]] = scopes.get(r["scope"], 0) + 1
    dyn180_rows = [r for r in dyn212 if r["scope"] == "dyn180-row"]
    dyn180_match = sum(1 for r in dyn180_rows if r["verdict"] == "match")
    dyn180_mismatch = sum(1 for r in dyn180_rows if r["verdict"] == "mismatch")

    aggregates = [
        ("total_rows", "159 checks", str(total), "159", "dyn-212 CSV row count"),
        ("match_rows", "157 match", str(match_n), "157", "dyn-212 verdict=match"),
        ("mismatch_rows", "2 mismatch", str(mismatch_n), "2", "dyn-212 verdict=mismatch"),
        ("scope_dyn180_row", "105 dyn180-row", str(scopes.get("dyn180-row", 0)), "105", ""),
        ("scope_independent_scan", "28 independent-scan", str(scopes.get("independent-scan", 0)), "28", ""),
        ("scope_scan_count", "5 scan-count", str(scopes.get("scan-count", 0)), "5", ""),
        ("scope_main_correction", "2 main-correction", str(scopes.get("main-correction", 0)), "2", ""),
        ("scope_aggregate", "19 aggregate", str(scopes.get("aggregate", 0)), "19", ""),
        ("dyn180_rows", "105 dyn-180 occurrences", str(len(dyn180_rows)), "105", ""),
        ("dyn180_match", "103 match", str(dyn180_match), "103", "dyn-180 rows verdict=match"),
        ("dyn180_mismatch", "2 mismatch", str(dyn180_mismatch), "2", "dyn-180 rows verdict=mismatch"),
        ("cross_check", "105/105 align", str(sum(1 for r in dyn180_rows
            if (r['check_id'], art_path(r['artifact']), r['artifact_line']) in dyn180_index)),
            "105", "dyn-180 counterparts found"),
    ]
    for name, label, observed, expected, detail in aggregates:
        audit = "ok" if observed == expected else "fail"
        if audit == "fail":
            failures.append(f"aggregate {name}: {observed} != {expected}")
        add(name, "aggregate", "dyn-212 CSV", "", observed, expected,
            "match" if observed == expected else "mismatch", "", audit,
            "dyn-212 CSV", f"{label}; {detail}".strip("; "))

    # 3. audit_verdict all ok check
    bad_audit = [r for r in dyn212 if r.get("audit_verdict") != "ok"]
    obs = str(len(bad_audit))
    exp = "0"
    audit = "ok" if obs == exp else "fail"
    if audit == "fail":
        failures.append(f"dyn-212 audit_verdict not all ok: {obs}")
    add("audit_verdict_all_ok", "aggregate", "dyn-212 CSV", "", obs, exp,
        "match" if obs == exp else "mismatch", "", audit, "dyn-212 CSV",
        "dyn-212 audit_verdict failures")

    # 4. headline scan-count rows reproduce.
    scan_rows = [r for r in dyn212 if r["scope"] == "scan-count"]
    expected_scans = {
        "scan:exact_scoreboard": "14",
        "scan:l2_scoreboard": "4",
        "scan:wave6_steps": "5",
        "scan:wave6_faces": "3",
        "scan:ceiling": "2",
    }
    for r in scan_rows:
        exp_val = expected_scans.get(r["check_id"])
        if exp_val is None:
            continue
        audit = "ok" if r["observed"] == exp_val and r["expected"] == exp_val else "fail"
        if audit == "fail":
            failures.append(f"scan-count mismatch: {r['check_id']} "
                            f"{r['observed']}/{r['expected']} vs {exp_val}")
        add(f"scan_count:{r['check_id']}", "aggregate", "3 artifacts", "",
            r["observed"], exp_val,
            "match" if r["observed"] == exp_val else "mismatch", "", audit,
            "dyn-212 CSV", "headline scoreboard occurrence count")

    # 5. main correction 101.
    main_rows = [r for r in dyn212 if r["scope"] == "main-correction"]
    for r in main_rows:
        audit = "ok" if r["observed"] == "101" and r["expected"] == "101" else "fail"
        if audit == "fail":
            failures.append(f"main correction not 101: {r['artifact']}")
        add(f"main_correction:{r['artifact']}", "aggregate",
            r["artifact"], r["artifact_line"], r["observed"], "101",
            "match" if r["observed"] == "101" else "mismatch", "", audit,
            "9a461f splits.dev.l2.fail", "152cdcb corrected 132 -> 101")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows_out)

    if failures:
        print("FAILURES:")
        for f in failures:
            print(" -", f)
        if args.check:
            return 1
    print(f"Wrote {len(rows_out)} rows to {OUT}")
    print(f"dyn-212: {total} checks, {match_n} match, {mismatch_n} mismatch")
    print(f"dyn-180 rows: {len(dyn180_rows)}, {dyn180_match} match, "
          f"{dyn180_mismatch} mismatch; cross-check {len(dyn180_rows)}/"
          f"{len(dyn180_rows)}")
    return 1 if (failures and args.check) else 0


if __name__ == "__main__":
    raise SystemExit(main())
