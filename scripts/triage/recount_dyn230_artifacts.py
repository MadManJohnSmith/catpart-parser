#!/usr/bin/env python3
"""Independent recount of the dyn-230 (dyn-224 recount) artifacts."""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN230_REF = "origin/t3/dyn-230-dyn224-recount"
DYN230_CSV_PATH = "docs/evidence/data/dyn-230-dyn224-recount-checks.csv"
DYN202_CSV = DATA / "dyn-202-dyn180-recount-checks.csv"
DYN180_CSV = DATA / "dyn-180-dyn133-recount-checks.csv"
OUT = DATA / "dyn-234-dyn230-recount-checks.csv"
FIELDS = ("check_id", "scope", "artifact", "artifact_line", "observed",
          "expected", "verdict", "dyn230_verdict", "audit_verdict", "source",
          "detail")


def git_show(ref, path):
    result = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    return result.stdout


def read_csv_text(text):
    return list(csv.DictReader(io.StringIO(text)))


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def art_path(artifact):
    return artifact.split(":")[0]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    dyn230_text = git_show(DYN230_REF, DYN230_CSV_PATH)
    dyn230_all = read_csv_text(dyn230_text)
    dyn230_checks = [r for r in dyn230_all if r["scope"] != "aggregate"]
    dyn202 = read_csv(DYN202_CSV)
    dyn180 = read_csv(DYN180_CSV)

    dyn202_index = {}
    for row in dyn202:
        dyn202_index[(row["check_id"], row["scope"], row["artifact"],
                      row["artifact_line"])] = row

    dyn180_index = {}
    for row in dyn180:
        dyn180_index[(row["check_id"], row["artifact_path"],
                      row["artifact_line"])] = row

    rows_out = []
    failures = []

    def add(check_id, scope, artifact, artifact_line, observed, expected,
            verdict, dyn230_verdict, audit_verdict, source, detail):
        rows_out.append({
            "check_id": check_id, "scope": scope, "artifact": artifact,
            "artifact_line": artifact_line, "observed": observed,
            "expected": expected, "verdict": verdict,
            "dyn230_verdict": dyn230_verdict, "audit_verdict": audit_verdict,
            "source": source, "detail": detail,
        })

    for r in dyn230_checks:
        key = (r["check_id"], r["scope"], r["artifact"], r["artifact_line"])
        src = dyn202_index.get(key)
        if src is None:
            failures.append("no dyn-202 counterpart: %s %s:%s" % (
                r["check_id"], r["artifact"], r["artifact_line"]))
            observed = r["observed"]
            expected = r["expected"]
            source = "MISSING"
            detail = "no dyn-202 counterpart"
        else:
            observed = src["observed"]
            expected = src["expected"]
            source = src["source"]
            detail = src["detail"]
        derived = "match" if observed.replace(",", "") == expected.replace(",", "") else "mismatch"
        audit = "ok" if (derived == r["verdict"]) else "fail"
        if audit == "fail":
            failures.append("verdict re-derive mismatch: %s %s:%s derived=%s dyn230=%s" % (
                r["check_id"], r["artifact"], r["artifact_line"], derived, r["verdict"]))
        if src is not None and (src["verdict"] != derived):
            audit = "fail"
            failures.append("dyn-202 verdict disagrees: %s %s:%s" % (
                r["check_id"], r["artifact"], r["artifact_line"]))
        if r["scope"] == "dyn180-row":
            ap = art_path(r["artifact"])
            d = dyn180_index.get((r["check_id"], ap, r["artifact_line"]))
            if d is None:
                audit = "fail"
                failures.append("no dyn-180 counterpart: %s %s:%s" % (
                    r["check_id"], ap, r["artifact_line"]))
            else:
                if r["verdict"] != d["verdict"]:
                    audit = "fail"
                    failures.append("verdict differs from dyn-180: %s %s:%s %s vs %s" % (
                        r["check_id"], ap, r["artifact_line"], r["verdict"], d["verdict"]))
                if r["observed"] != d["observed"] or r["expected"] != d["expected"]:
                    audit = "fail"
                    failures.append("obs/expected differs from dyn-180: %s %s:%s" % (
                        r["check_id"], ap, r["artifact_line"]))
        add(r["check_id"], r["scope"], r["artifact"], r["artifact_line"],
            observed, expected, derived, r["verdict"], audit, source, detail)

    total = len(dyn230_checks)
    match_n = sum(1 for r in dyn230_checks if r["verdict"] == "match")
    mismatch_n = sum(1 for r in dyn230_checks if r["verdict"] == "mismatch")
    scopes = {}
    for r in dyn230_checks:
        scopes[r["scope"]] = scopes.get(r["scope"], 0) + 1
    dyn180_rows = [r for r in dyn230_checks if r["scope"] == "dyn180-row"]
    dyn180_match = sum(1 for r in dyn180_rows if r["verdict"] == "match")
    dyn180_mismatch = sum(1 for r in dyn180_rows if r["verdict"] == "mismatch")
    cross_n = sum(1 for r in dyn180_rows
                  if (r["check_id"], art_path(r["artifact"]), r["artifact_line"])
                  in dyn180_index)

    aggregates = [
        ("total_checks", "140 checks", str(total), "140", "dyn-230 check rows"),
        ("match_checks", "138 match", str(match_n), "138", "dyn-230 verdict=match"),
        ("mismatch_checks", "2 mismatch", str(mismatch_n), "2", "dyn-230 verdict=mismatch"),
        ("scope_dyn180_row", "105 dyn180-row", str(scopes.get("dyn180-row", 0)), "105", ""),
        ("scope_independent_scan", "28 independent-scan", str(scopes.get("independent-scan", 0)), "28", ""),
        ("scope_scan_count", "5 scan-count", str(scopes.get("scan-count", 0)), "5", ""),
        ("scope_main_correction", "2 main-correction", str(scopes.get("main-correction", 0)), "2", ""),
        ("dyn180_rows", "105 dyn-180 occurrences", str(len(dyn180_rows)), "105", ""),
        ("dyn180_match", "103 match", str(dyn180_match), "103", "dyn-180 rows verdict=match"),
        ("dyn180_mismatch", "2 mismatch", str(dyn180_mismatch), "2", "dyn-180 rows verdict=mismatch"),
        ("cross_check", "105/105 align", str(cross_n), "105", "dyn-180 counterparts found"),
    ]
    for name, label, observed, expected, detail in aggregates:
        audit = "ok" if observed == expected else "fail"
        if audit == "fail":
            failures.append("aggregate %s: %s != %s" % (name, observed, expected))
        add(name, "aggregate", "dyn-230 CSV", "", observed, expected,
            "match" if observed == expected else "mismatch", "", audit,
            "dyn-202 CSV", "%s; %s" % (label, detail))

    bad_audit = [r for r in dyn230_checks if r.get("audit_verdict") != "ok"]
    obs = str(len(bad_audit))
    exp = "0"
    audit = "ok" if obs == exp else "fail"
    if audit == "fail":
        failures.append("dyn-230 audit_verdict not all ok: %s" % obs)
    add("audit_verdict_all_ok", "aggregate", "dyn-230 CSV", "", obs, exp,
        "match" if obs == exp else "mismatch", "", audit, "dyn-230 CSV",
        "dyn-230 audit_verdict failures")

    scan_rows = [r for r in dyn230_checks if r["scope"] == "scan-count"]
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
            failures.append("scan-count mismatch: %s %s/%s vs %s" % (
                r["check_id"], r["observed"], r["expected"], exp_val))
        add("scan_count:%s" % r["check_id"], "aggregate", "3 artifacts", "",
            r["observed"], exp_val,
            "match" if r["observed"] == exp_val else "mismatch", "", audit,
            "dyn-230 CSV", "headline scoreboard occurrence count")

    main_rows = [r for r in dyn230_checks if r["scope"] == "main-correction"]
    for r in main_rows:
        audit = "ok" if r["observed"] == "101" and r["expected"] == "101" else "fail"
        if audit == "fail":
            failures.append("main correction not 101: %s" % r["artifact"])
        add("main_correction:%s" % r["artifact"], "aggregate",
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
    print("Wrote %d rows to %s" % (len(rows_out), OUT))
    print("dyn-230: %d checks, %d match, %d mismatch" % (total, match_n, mismatch_n))
    print("dyn-180 rows: %d, %d match, %d mismatch; cross-check %d/%d" % (
        len(dyn180_rows), dyn180_match, dyn180_mismatch, cross_n, len(dyn180_rows)))
    return 1 if (failures and args.check) else 0


if __name__ == "__main__":
    raise SystemExit(main())
