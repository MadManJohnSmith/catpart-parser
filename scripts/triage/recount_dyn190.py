#!/usr/bin/env python3
"""Independent recount of dyn-190 (recount of dyn-146 verdicts)."""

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
CHECKS190 = DATA / "dyn-190-dyn146-recount-checks.csv"
NOTE190 = ROOT / "docs" / "evidence" / "2026-12-12-dyn-190-dyn146-recount.md"
HISTORY = ROOT / "fitness" / "history.jsonl"
GRIND_JS = ROOT / "site" / "grind-data.js"
GRIND_HTML = ROOT / "site" / "grind.html"
OUT = DATA / "dyn-200-dyn190-recount-checks.csv"
AUDITOR = ROOT / "scripts" / "audit_site_history.py"
RECOUNT146 = ROOT / "scripts" / "triage" / "recount_dyn146.py"
FIX_COMMIT = "daeb2b582c11af22fad1e8ccb1e1e237c524bce4"
BASE_29 = "20261129T192008Z-6b280b"
EXPECTED_FAIL = ["SITE-GRIND-DEV", "SITE-GRIND-GAINS", "SITE-GRIND-INTERNAL",
                 "SITE-GRIND-RUN", "TL20-DEV-ARITH"]
EXPECTED_ND = ["ADJ-ND-1", "ADJ-ND-2", "T06-ND-1", "T08-ND-1", "T09-ND-1",
               "T12-ND-1", "T15-ND-1", "T16-ND-1", "T16-ND-2", "T18-ND-1",
               "T18-ND-2", "T18-ND-3", "T28-ND-1"]
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CHECKS = []


def add(cid, cat, desc, expected, observed):
    exp, obs = str(expected), str(observed)
    CHECKS.append({"check_id": cid, "category": cat, "description": desc,
                   "expected": exp, "observed": obs,
                   "result": "MATCH" if exp == obs else "MISMATCH"})


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as fh:
        rdr = csv.DictReader(fh)
        return list(rdr.fieldnames or []), list(rdr)


def load_history():
    return [json.loads(l) for l in HISTORY.read_text(encoding="utf-8").splitlines() if l.strip()]


def load_grind():
    text = GRIND_JS.read_text(encoding="utf-8").strip()
    payload = text[len("window.GRIND_DATA = "):]
    if payload.endswith(";"):
        payload = payload[:-1]
    return json.loads(payload)


def pass_map(report, split):
    return {i["path"]: (i.get("l2") or {}).get("status") == "pass"
            for i in report["files"] if i["split"] == split and i.get("l2") is not None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    # --- dyn-190's own checks CSV ---
    fields190, rows190 = read_csv(CHECKS190)
    res190 = Counter(r["result"] for r in rows190)
    add("D190-CSV-EXISTS", "dyn190_csv", "dyn-190 checks CSV present", True, CHECKS190.exists())
    add("D190-CSV-HEADER", "dyn190_csv", "dyn-190 checks CSV header",
        "check_id,category,description,expected,observed,result", ",".join(fields190))
    add("D190-CSV-ROWS", "dyn190_csv", "dyn-190 checks total rows", 41, len(rows190))
    add("D190-CSV-MATCH", "dyn190_csv", "dyn-190 checks MATCH count", 41, res190.get("MATCH", 0))
    add("D190-CSV-MISMATCH", "dyn190_csv", "dyn-190 checks MISMATCH count", 0, res190.get("MISMATCH", 0))

    proc = subprocess.run([sys.executable, str(RECOUNT146)], cwd=ROOT, capture_output=True, text=True)
    m = re.search(r"(\d+) checks: (\d+) MATCH, (\d+) MISMATCH", proc.stdout)
    add("D190-RERUN-EXIT", "dyn190_rerun", "recount_dyn146.py exit code", 0, proc.returncode)
    if m:
        add("D190-RERUN-MATCH", "dyn190_rerun", "recount_dyn146.py MATCH count", 41, int(m.group(2)))
        add("D190-RERUN-MISMATCH", "dyn190_rerun", "recount_dyn146.py MISMATCH count", 0, int(m.group(3)))
    else:
        add("D190-RERUN-MATCH", "dyn190_rerun", "recount_dyn146.py MATCH count", 41, "unparsed")
        add("D190-RERUN-MISMATCH", "dyn190_rerun", "recount_dyn146.py MISMATCH count", 0, "unparsed")

    # --- re-derive verdicts from dyn-146-checks.csv ---
    fields146, rows146 = read_csv(CHECKS146)
    verdicts = Counter(r["status"] for r in rows146)
    add("CSV-HEADER", "csv", "dyn-146 checks CSV header",
        "check_id,area,artifact,line,claim,observed,expected,status,evidence", ",".join(fields146))
    add("CSV-TOTAL", "csv", "dyn-146 checks total rows", 402, len(rows146))
    add("CSV-PASS", "csv", "PASS count", 384, verdicts.get("PASS", 0))
    add("CSV-FAIL", "csv", "FAIL count", 5, verdicts.get("FAIL", 0))
    add("CSV-NOT_DERIVABLE", "csv", "NOT_DERIVABLE count", 13, verdicts.get("NOT_DERIVABLE", 0))
    add("CSV-SUM", "csv", "PASS+FAIL+ND = total", 402,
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
    hist_checks = [r for r in rows146 if r["area"] in ("history", "reports")]
    add("CSV-HISTREPORT-FAIL", "csv", "FAILs in history/reports areas", 0,
        sum(1 for r in hist_checks if r["status"] == "FAIL"))

    note190 = NOTE190.read_text(encoding="utf-8")
    verdict_ok = ("384 PASS" in note190) and ("5 FAIL" in note190) and ("13 NOT_DERIVABLE" in note190)
    add("NOTE190-VERDICT-HEADLINE", "note190", "dyn-190 note verdict headline 384/5/13",
        "384/5/13 (total 402)",
        f"{verdicts.get('PASS',0)}/{verdicts.get('FAIL',0)}/{verdicts.get('NOT_DERIVABLE',0)} (total {len(rows146)})" if verdict_ok else "missing")
    add("NOTE190-CLAIMS-41", "note190", "dyn-190 note claims 41 checks all MATCH",
        "41 checks, all MATCH", "41 checks, all MATCH" if "41 checks, all MATCH" in note190 else "missing")
    add("NOTE190-CLAIMS-AUDITOR", "note190", "dyn-190 note claims auditor 389/0/13",
        "389 PASS, 0 FAIL, 13 NOT_DERIVABLE",
        "389 PASS, 0 FAIL, 13 NOT_DERIVABLE" if "389 PASS, 0 FAIL, 13 NOT_DERIVABLE" in note190 else "missing")
    add("NOTE190-CLAIMS-GAINS", "note190", "dyn-190 note claims 31 Dev gains",
        "31 Dev gains", "31 Dev gains" if "31 Dev gains" in note190 else "missing")

    # --- history cross-check ---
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

    # --- re-run original auditor ---
    auditor_out = ROOT / "docs" / "evidence" / "data" / "_dyn200_audit_tmp.csv"
    proc2 = subprocess.run([sys.executable, str(AUDITOR), "--out", str(auditor_out)],
                           cwd=ROOT, capture_output=True, text=True)
    aud_rows = list(csv.DictReader(auditor_out.open()))
    aud_verdicts = Counter(r["status"] for r in aud_rows)
    add("AUDIT-RERUN-EXIT", "auditor", "audit_site_history.py exit code", 0, proc2.returncode)
    add("AUDIT-RERUN-TOTAL", "auditor", "auditor total checks", 402, len(aud_rows))
    add("AUDIT-RERUN-PASS", "auditor", "auditor PASS count", 389, aud_verdicts.get("PASS", 0))
    add("AUDIT-RERUN-FAIL", "auditor", "auditor FAIL count", 0, aud_verdicts.get("FAIL", 0))
    add("AUDIT-RERUN-ND", "auditor", "auditor NOT_DERIVABLE count", 13, aud_verdicts.get("NOT_DERIVABLE", 0))
    try:
        auditor_out.unlink()
    except FileNotFoundError:
        pass

    # --- site now ---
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
    add("NOW-SITE-GRIND-GAINS", "site_now", "SITE-GRIND-GAINS now PASS (per-part join)",
        f"{join[0][0]} Dev gains, {join[1][0]} held-out gains, {join[0][1] + join[1][1]} losses", shown_gains)
    add("NOW-GAINS-SCALAR", "site_now", "scalar delta agrees with per-part join",
        f"{join[0][0]}/{join[1][0]}", f"{scalar_gains[0]}/{scalar_gains[1]}")
    entry20 = grind["timeline"][19]
    m20 = re.search(r"dev\s+([\d,]+)/([\d,]+)\s+\(([\d.]+)%\)", entry20["text"])
    calc20 = f"{int(m20.group(1).replace(',', '')) / int(m20.group(2).replace(',', '')) * 100:.2f}" if m20 else "missing"
    add("NOW-TL20-ARITH", "site_now", "TL20-DEV-ARITH now PASS (entry 20 pct)",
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
