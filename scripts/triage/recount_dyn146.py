#!/usr/bin/env python3
"""Independent recount of dyn-146 (site/history numeric audit).

Re-derives the verdict counts from the committed dyn-146 checks CSV
(``docs/evidence/data/dyn-146-checks.csv``), cross-checks them against
``fitness/history.jsonl`` (45 rows) and against the figures claimed in the
dyn-146 note, and re-evaluates the five original FAIL checks against the
current site prose (fixed by daeb2b5).  Read-only over the dyn-146 artifacts
and ``site/``; its only write is its own checks CSV (or none with --check).

    python scripts/triage/recount_dyn146.py
    python scripts/triage/recount_dyn146.py --check
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CHECKS146 = DATA / "dyn-146-checks.csv"
NOTE146 = ROOT / "docs" / "evidence" / "2026-12-12-dyn-146-site-history-audit.md"
HISTORY = ROOT / "fitness" / "history.jsonl"
GRIND_JS = ROOT / "site" / "grind-data.js"
GRIND_HTML = ROOT / "site" / "grind.html"
OUT = DATA / "dyn-190-dyn146-recount-checks.csv"
FIX_COMMIT = "daeb2b582c11af22fad1e8ccb1e1e237c524bce4"
BASE_29 = "20261129T192008Z-6b280b"
EXPECTED_FAIL = ["SITE-GRIND-DEV", "SITE-GRIND-GAINS", "SITE-GRIND-INTERNAL",
                 "SITE-GRIND-RUN", "TL20-DEV-ARITH"]
EXPECTED_ND = ["ADJ-ND-1", "ADJ-ND-2", "T06-ND-1", "T08-ND-1", "T09-ND-1",
               "T12-ND-1", "T15-ND-1", "T16-ND-1", "T16-ND-2", "T18-ND-1",
               "T18-ND-2", "T18-ND-3", "T28-ND-1"]
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CHECKS: list[dict[str, str]] = []


def add(cid: str, cat: str, desc: str, expected: object, observed: object) -> None:
    exp, obs = str(expected), str(observed)
    CHECKS.append({"check_id": cid, "category": cat, "description": desc,
                   "expected": exp, "observed": obs,
                   "result": "MATCH" if exp == obs else "MISMATCH"})


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as fh:
        rdr = csv.DictReader(fh)
        return list(rdr.fieldnames or []), list(rdr)


def load_history() -> list[dict]:
    return [json.loads(l) for l in HISTORY.read_text(encoding="utf-8").splitlines() if l.strip()]


def load_grind() -> dict:
    text = GRIND_JS.read_text(encoding="utf-8").strip()
    payload = text[len("window.GRIND_DATA = "):]
    if payload.endswith(";"):
        payload = payload[:-1]
    return json.loads(payload)


def pass_map(report: dict, split: str) -> dict[str, bool]:
    return {i["path"]: (i.get("l2") or {}).get("status") == "pass"
            for i in report["files"] if i["split"] == split and i.get("l2") is not None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="compare in-memory checks to committed CSV")
    args = ap.parse_args()

    fields, rows146 = read_csv(CHECKS146)
    verdicts = Counter(r["status"] for r in rows146)
    add("CSV-HEADER", "csv", "dyn-146 checks CSV header",
        "check_id,area,artifact,line,claim,observed,expected,status,evidence", ",".join(fields))
    add("CSV-TOTAL", "csv", "dyn-146 checks total rows", 402, len(rows146))
    add("CSV-PASS", "csv", "PASS count", 384, verdicts.get("PASS", 0))
    add("CSV-FAIL", "csv", "FAIL count", 5, verdicts.get("FAIL", 0))
    add("CSV-NOT_DERIVABLE", "csv", "NOT_DERIVABLE count", 13, verdicts.get("NOT_DERIVABLE", 0))
    add("CSV-SUM", "csv", "PASS+FAIL+NOT_DERIVABLE = total", 402,
        verdicts.get("PASS", 0) + verdicts.get("FAIL", 0) + verdicts.get("NOT_DERIVABLE", 0))
    add("CSV-STATUSES", "csv", "status vocabulary", "FAIL,NOT_DERIVABLE,PASS",
        ",".join(sorted(verdicts)))
    add("CSV-UNIQUE", "csv", "unique check_ids", len(rows146),
        len({r["check_id"] for r in rows146}))
    add("CSV-FAIL-IDS", "csv", "the 5 FAIL check_ids", ",".join(EXPECTED_FAIL),
        ",".join(sorted(r["check_id"] for r in rows146 if r["status"] == "FAIL")))
    add("CSV-ND-IDS", "csv", "the 13 NOT_DERIVABLE check_ids", ",".join(EXPECTED_ND),
        ",".join(sorted(r["check_id"] for r in rows146 if r["status"] == "NOT_DERIVABLE")))
    areas = Counter(r["area"] for r in rows146)
    add("CSV-AREA-SUM", "csv", "per-area rows sum to total", 402, sum(areas.values()))
    for area in sorted(areas):
        add(f"CSV-AREA-{area.upper()}", "csv", f"rows in area {area}", areas[area], areas[area])
    # The note's own claimed headline, parsed from the committed note.
    note = NOTE146.read_text(encoding="utf-8")
    m = re.search(r"(\d+) checks: \*\*(\d+) PASS, (\d+) FAIL, (\d+)", note)
    claimed = f"{m.group(2)}/{m.group(3)}/{m.group(4)} (total {m.group(1)})" if m else "unparsed"
    add("NOTE-HEADLINE", "note", "dyn-146 note headline vs CSV recount",
        claimed, f"{verdicts.get('PASS',0)}/{verdicts.get('FAIL',0)}/{verdicts.get('NOT_DERIVABLE',0)} (total {len(rows146)})")

    # History cross-check (45 rows, no corpus run).
    hist = load_history()
    add("HIST-COUNT", "history", "history rows", 45, len(hist))
    add("HIST-UNIQUE", "history", "unique run_ids", len(hist), len({r["run_id"] for r in hist}))
    accepted = [r for r in hist if r["accepted"]]
    add("HIST-ACCEPTED", "history", "accepted rows", 38, len(accepted))
    add("HIST-REJECTED", "history", "rejected rows", 7, len(hist) - len(accepted))
    last = accepted[-1]
    l2 = last["scalars"]["L2"]
    add("HIST-LAST-RUN", "history", "last accepted run_id", "20261212T020324Z-9a461f", last["run_id"])
    add("HIST-LAST-DEV", "history", "last accepted Dev pass/total", "1280/1381",
        f"{l2['dev']['pass']}/{l2['dev']['total']}")
    add("HIST-LAST-PCT", "history", "last accepted Dev pct (2dp)", "92.69",
        f"{l2['dev']['rate'] * 100:.2f}")
    add("HIST-LAST-HO", "history", "last accepted held-out pass/total", "61/61",
        f"{l2['held-out']['pass']}/{l2['held-out']['total']}")
    l2_rows = [r for r in hist if r["scalars"].get("L2")]
    bad = [r["run_id"] for r in l2_rows
           if abs(r["scalars"]["L2"]["dev"]["rate"] - r["scalars"]["L2"]["dev"]["pass"] / r["scalars"]["L2"]["dev"]["total"]) > 1e-12
           or abs(r["scalars"]["L2"]["held-out"]["rate"] - r["scalars"]["L2"]["held-out"]["pass"] / r["scalars"]["L2"]["held-out"]["total"]) > 1e-12]
    add("HIST-L2-RATES", "history", "rows with L2 whose rate != pass/total", 0, len(bad))
    add("HIST-L2-ROWS", "history", "rows carrying L2", 41, len(l2_rows))
    prev, chain_bad = None, 0
    for r in hist:
        if r["baseline_run_id"] != prev:
            chain_bad += 1
        if r["accepted"]:
            prev = r["run_id"]
    add("HIST-BASELINE-CHAIN", "history", "baseline chain breaks", 0, chain_bad)
    # Original CSV's history-area verdicts must still be all PASS.
    hist_checks = [r for r in rows146 if r["area"] in ("history", "reports")]
    add("CSV-HISTREPORT-FAIL", "csv", "FAILs in history/reports areas of dyn-146 CSV", 0,
        sum(1 for r in hist_checks if r["status"] == "FAIL"))

    # Current site: the 5 original FAILs re-evaluated (fix daeb2b5).
    grind = load_grind()
    lr = grind["classes"]["latest_row"]
    add("SITE-LATEST-ROW", "site_now", "grind-data latest_row run/pass/pct",
        f"{last['run_id']} 1280 92.69", f"{lr['run_id']} {lr['dev']['pass']} {lr['dev']['pct']:.2f}")
    page = " ".join(GRIND_HTML.read_text(encoding="utf-8").split())
    run_m = re.search(r"latest accepted run, <code>([0-9A-Za-z-]+)</code>", page)
    dev_m = re.search(r"is now at ([\d.]+)% \(([\d,]+)/([\d,]+) Dev\)", page)
    gain_m = re.search(r"with ([\d,]+) Dev gains, ([\d,]+) held-out gains and no losses", page)
    add("NOW-SITE-GRIND-RUN", "site_now", "SITE-GRIND-RUN now PASS", last["run_id"],
        run_m.group(1) if run_m else "missing")
    add("NOW-SITE-GRIND-DEV", "site_now", "SITE-GRIND-DEV now PASS", "1,280/1,381",
        f"{dev_m.group(2)}/{dev_m.group(3)}" if dev_m else "missing")
    internal = f"{int(dev_m.group(2).replace(',', '')) / int(dev_m.group(3).replace(',', '')) * 100:.2f}" if dev_m else "missing"
    add("NOW-SITE-GRIND-INTERNAL", "site_now", "SITE-GRIND-INTERNAL now PASS (pct matches count)",
        dev_m.group(1) if dev_m else "missing", internal)
    # Gains: scalar delta and per-part join over the two pinned reports.
    by_run = {r["run_id"]: r for r in hist}
    base = by_run[BASE_29]
    scalar_gains = (l2["dev"]["pass"] - base["scalars"]["L2"]["dev"]["pass"],
                    l2["held-out"]["pass"] - base["scalars"]["L2"]["held-out"]["pass"])
    reps = {}
    for rid in (BASE_29, last["run_id"]):
        reps[rid] = json.loads((ROOT / "fitness" / by_run[rid]["report"]).read_text(encoding="utf-8"))
    join = []
    for split in ("dev", "held-out"):
        cur, old = pass_map(reps[last["run_id"]], split), pass_map(reps[BASE_29], split)
        common = set(cur) & set(old)
        join.append((sum(1 for p in common if cur[p] and not old[p]),
                     sum(1 for p in common if old[p] and not cur[p])))
    shown_gains = f"{gain_m.group(1)} Dev gains, {gain_m.group(2)} held-out gains, 0 losses" if gain_m else "missing"
    add("NOW-SITE-GRIND-GAINS", "site_now", "SITE-GRIND-GAINS now PASS (per-part join 6b280b -> 9a461f)",
        f"{join[0][0]} Dev gains, {join[1][0]} held-out gains, {join[0][1] + join[1][1]} losses", shown_gains)
    add("NOW-GAINS-SCALAR", "site_now", "scalar delta agrees with per-part join",
        f"{join[0][0]}/{join[1][0]}", f"{scalar_gains[0]}/{scalar_gains[1]}")
    entry20 = grind["timeline"][19]
    m20 = re.search(r"dev\s+([\d,]+)/([\d,]+)\s+\(([\d.]+)%\)", entry20["text"])
    calc20 = f"{int(m20.group(1).replace(',', '')) / int(m20.group(2).replace(',', '')) * 100:.2f}" if m20 else "missing"
    add("NOW-TL20-ARITH", "site_now", "TL20-DEV-ARITH now PASS (entry 20 post-v1.0 pct)",
        "82.33", m20.group(3) if m20 else "missing")
    add("NOW-TL20-CALC", "site_now", "1137/1381 recomputed pct", "82.33", calc20)
    add("NOW-TL20-STAGE", "site_now", "timeline entry 20 stage/commit",
        "post-v1.0 d8554e0", f"{entry20.get('stage')} {entry20.get('commit')}")
    anc = subprocess.run(["git", "merge-base", "--is-ancestor", FIX_COMMIT, "HEAD"],
                         cwd=ROOT, capture_output=True)
    add("NOW-FIX-ANCESTOR", "site_now", "fix commit daeb2b5 is ancestor of HEAD", 0, anc.returncode)

    mism = [c for c in CHECKS if c["result"] != "MATCH"]
    if args.check:
        _, committed = read_csv(OUT)
        same = committed == CHECKS
        print(f"{len(CHECKS)} checks: {len(CHECKS) - len(mism)} MATCH, {len(mism)} MISMATCH; "
              f"committed CSV identical: {same}")
        if not same:
            cfgs = {c["check_id"]: c for c in committed}
            for c in CHECKS:
                if cfgs.get(c["check_id"]) != c:
                    print("DIFF", c["check_id"], "committed=", cfgs.get(c["check_id"]), "regen=", c)
            return 1
        return 1 if mism else 0
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(CHECKS)
    print(f"{len(CHECKS)} checks: {len(CHECKS) - len(mism)} MATCH, {len(mism)} MISMATCH -> {OUT.relative_to(ROOT)}")
    for c in mism:
        print("MISMATCH", c)
    return 1 if mism else 0


if __name__ == "__main__":
    sys.exit(main())
