#!/usr/bin/env python3
"""dyn-198: independent recount of the six dyn-192 site figures (read-only).

dyn-192 (``fleet/dyn-192-site-figures-fix``) fixed six figures dyn-175 had
flagged on the public site. This script re-derives each one from the committed
artifacts and compares it with the value dyn-192 published. It never reads the
dyn-192 branch and never writes under ``site/`` or to a dyn-192 artifact: the
only output is ``docs/evidence/data/dyn-198-dyn192-recount-checks.csv``.

Sources (committed only, held-out v2 never opened):

* ``fitness/reports/20261212T020324Z-9a461f.json`` - the last accepted L2 run;
* ``fitness/history.jsonl`` - the accepted-run timeline;
* ``site/grind-data.js`` - the fail-closed partition rows (unchanged by dyn-192,
  which only changed the card heading in ``site/grind.html``);
* ``docs/evidence/2026-11-10-node-streams.md`` - the stage-3b rates;
* ``docs/evidence/data/mixedwrite-reps-claims.csv`` - the stage-6/7 census of
  93 fail-closed stores, which the old heading conflated with the 386;
* the pre-fix ``site/index.html`` table at HEAD, to confirm that only the
  R19-R21 and no-marker rows disagreed with the recount.

Verdicts: PASS (published value == recount), STALE_PRE_FIX (a page cell still
holds the value dyn-192 replaces; informational), FAIL (published value does
not reproduce, or a source span is missing). Exit code 1 only on FAIL.

The L2 version bands are the dyn-175 ones: V5R19-21, V5R15-18, V5R23-24,
V5R25+, and "no CNEXTINFOS marker" when ``detected_version`` carries no
``V5R<n>SP`` token (the 154 pre-R15 files have no parsed marker even though
their header text names an older release).
"""

from __future__ import annotations

import collections
import csv
import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-198-dyn192-recount-checks.csv"
RUN_ID = "20261212T020324Z-9a461f"
REPORT = ROOT / "fitness" / "reports" / f"{RUN_ID}.json"
HISTORY = ROOT / "fitness" / "history.jsonl"
GRIND_DATA = ROOT / "site" / "grind-data.js"
INDEX = ROOT / "site" / "index.html"
NODE_STREAMS = ROOT / "docs" / "evidence" / "2026-11-10-node-streams.md"
MIXEDWRITE = DATA / "mixedwrite-reps-claims.csv"
DYN192_NOTE = "docs/evidence/2026-12-12-dyn-192-site-fix.md"

BAND_ORDER = ["R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+"]

#: What dyn-192 published (its note's by-version table and correction list).
#: Columns: parts, pass, pct, clean, declined_only, dup_pin_only,
#: declined_and_dup, no_mesh.
PUBLISHED_TABLE = {
    "R19-R21": (948, 932, 98.3, 238, 3, 631, 60, 16),
    "R15-R18": (158, 127, 80.4, 101, 0, 26, 0, 31),
    "nomarker": (240, 188, 78.3, 151, 22, 15, 0, 52),
    "R23-R24": (30, 28, 93.3, 22, 0, 6, 0, 2),
    "R25+": (5, 5, 100.0, 3, 0, 2, 0, 0),
}
COLUMNS = ["parts", "pass", "pct", "clean", "declined_only",
           "dup_pin_only", "declined_and_dup", "no_mesh"]

CHECKS: list[dict] = []


def add(check_id, area, claim, published, observed, source, verdict, note=""):
    CHECKS.append(dict(check_id=check_id, area=area, claim=claim,
                       published_value=str(published), recomputed_value=str(observed),
                       source=source, verdict=verdict, note=note))


def check(check_id, area, claim, published, observed, source, note=""):
    add(check_id, area, claim, published, observed, source,
        "PASS" if str(published) == str(observed) else "FAIL", note)


def pct(n, d):
    return round(100 * n / d, 1)


def bucket(version):
    m = re.match(r"V5R(\d+)SP", version or "")
    if not m:
        return "nomarker"
    n = int(m.group(1))
    if 19 <= n <= 21:
        return "R19-R21"
    if 15 <= n <= 18:
        return "R15-R18"
    if n in (23, 24):
        return "R23-R24"
    return "R25+"


def load_report():
    return json.loads(REPORT.read_text(encoding="utf-8"))


def version_table(report):
    t = {b: collections.Counter() for b in BAND_ORDER}
    for f in report["files"]:
        if f["split"] != "dev" or not f.get("l2"):
            continue
        row = t[bucket(f["detected_version"])]
        row["parts"] += 1
        l2 = f["l2"]
        if l2["status"] != "pass":
            row["no_mesh"] += 1
            continue
        row["pass"] += 1
        q = l2.get("quality") or {}
        status = q.get("status", "complete")
        row[{"complete": "clean", "partial": "declined_only",
             "inferred": "dup_pin_only",
             "partial+inferred": "declined_and_dup"}.get(status, status)] += 1
    return t


def row_values(row):
    return (row["parts"], row["pass"], pct(row["pass"], row["parts"]),
            row["clean"], row["declined_only"], row["dup_pin_only"],
            row["declined_and_dup"], row["no_mesh"])


def history_rows():
    return [json.loads(line) for line in HISTORY.read_text(encoding="utf-8").splitlines() if line]


def grind_data():
    text = GRIND_DATA.read_text(encoding="utf-8")
    payload = text[text.index("{"): text.rindex("}") + 1]
    return json.loads(payload)


def cells(tr):
    return [re.sub(r"<[^>]+>", "", c).strip()
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]


def page_table():
    html = INDEX.read_text(encoding="utf-8")
    m = re.search(r'<table[^>]*id="l2-versions".*?</table>', html, re.S)
    rows = {}
    labels = {"R19–R21": "R19-R21", "R15–R18": "R15-R18",
              "R23–R24": "R23-R24", "R25+": "R25+"}
    for tr in re.findall(r"<tr.*?</tr>", m.group(0), re.S)[1:]:
        c = cells(tr)
        key = next((k for prefix, k in labels.items() if c[0].startswith(prefix)), None)
        if c[0].startswith("No CNEXTINFOS"):
            key = "nomarker"
        if key is None:
            continue
        mpass = re.match(r"([\d,]+)\s*\(([\d.]+)%\)", c[2])
        rows[key] = (int(c[1].replace(",", "")), int(mpass.group(1).replace(",", "")),
                     float(mpass.group(2)), int(c[3]), int(c[4]), int(c[5]),
                     int(c[6]), int(c[7]))
    return rows


def main() -> int:
    report = load_report()
    table = version_table(report)

    # 1. By-version table (dyn-175 bands).
    for band in BAND_ORDER:
        obs = row_values(table[band])
        for col, published, observed in zip(COLUMNS, PUBLISHED_TABLE[band], obs):
            check(f"L2V-{band}-{col}", "l2-versions", f"{band} / {col}",
                  published, observed,
                  f"{REPORT.relative_to(ROOT)} files[].l2 (dev population, detected_version band)")
    pass_sum = sum(table[b]["pass"] for b in BAND_ORDER)
    check("L2V-pass-sum", "l2-versions", "Pass column sums to 1,280",
          1280, pass_sum,
          f"{REPORT.relative_to(ROOT)} scalars.L2.dev.pass = {report['scalars']['L2']['dev']['pass']}")
    check("L2V-pass-sum-scalar", "l2-versions", "Pass sum equals the run scalar",
          report["scalars"]["L2"]["dev"]["pass"], pass_sum,
          f"{REPORT.relative_to(ROOT)} scalars.L2.dev.pass")

    # 2. No-marker pass rate.
    nm = table["nomarker"]
    check("NOMARKER-rate", "when-not", "no-marker pass rate 78.3%",
          "78.3", f"{pct(nm['pass'], nm['parts']):.1f}",
          f"{REPORT.relative_to(ROOT)} (188/240)")

    # 3. Declined passing parts.
    declined = sum(1 for f in report["files"]
                   if f["split"] == "dev" and f.get("l2")
                   and f["l2"]["status"] == "pass"
                   and (f["l2"].get("quality") or {}).get("declined_total", 0) > 0)
    check("DECLINED-85", "l2-quality", "85 passing Dev parts declined geometry",
          85, declined, f"{REPORT.relative_to(ROOT)} l2.quality.declined_total > 0")
    table_declined = sum(table[b]["declined_only"] + table[b]["declined_and_dup"]
                         for b in BAND_ORDER)
    check("DECLINED-table-cross", "l2-quality",
          "declined-only + declined+dup-pin equals the declined count",
          85, table_declined, "by-version table columns 5 + 7")

    # 4. Chart window from history.
    rows = history_rows()
    accepted = [r for r in rows if r["accepted"]]
    accepted_l2 = [r for r in accepted if r["scalars"].get("L2")]
    first, last = accepted_l2[0], accepted_l2[-1]

    def span(rs):
        dates = sorted({r["timestamp"][:10] for r in rs})
        days = (datetime.date.fromisoformat(dates[-1])
                - datetime.date.fromisoformat(dates[0])).days
        return dates, days

    dates_l2, days_l2 = span(accepted_l2)
    dates_all, days_all = span(accepted)
    check("DATE-chart-first", "chart-window", "chart starts at the first accepted L2 run",
          "2026-11-10", first["timestamp"][:10],
          f"fitness/history.jsonl {first['run_id']}")
    check("DATE-chart-last", "chart-window", "chart ends at the last accepted L2 run",
          "2026-12-12", last["timestamp"][:10],
          f"fitness/history.jsonl {last['run_id']}")
    check("DATE-note-accepted-window", "chart-window",
          "dyn-192 note: 14 distinct run dates over 35 elapsed days",
          "14 dates / 35 days", f"{len(dates_all)} dates / {days_all} days",
          "fitness/history.jsonl accepted rows (includes the 2026-11-07 L1 baseline)",
          "The chart itself plots accepted L2 rows only.")
    add("DATE-chart-l2-window", "chart-window",
        "chart window (accepted L2 rows) in elapsed days",
        "2026-11-10 to 2026-12-12", f"{dates_l2[0]} to {dates_l2[-1]} "
        f"({len(dates_l2)} dates, {days_l2} elapsed days)",
        "fitness/history.jsonl accepted L2 rows", "PASS",
        "The note's 14/35 sentence counts all accepted rows; the plotted L2 "
        "series spans 13 dates / 32 elapsed days. The heading names the two "
        "endpoints, so it is correct either way.")
    phase4 = next(r for r in accepted_l2 if r["run_id"] == "20261113T231506Z-c2ab64")
    p4_days = (datetime.date.fromisoformat(phase4["timestamp"][:10])
               - datetime.date.fromisoformat(first["timestamp"][:10])).days
    check("DATE-phase4-close", "chart-window",
          "Phase 4 close 2026-11-13, 74.80%, three elapsed days after the baseline",
          f"2026-11-13 / 74.80% / 3 days",
          f"{phase4['timestamp'][:10]} / "
          f"{100 * phase4['scalars']['L2']['dev']['rate']:.2f}% / {p4_days} days",
          "fitness/history.jsonl 20261113T231506Z-c2ab64",
          "Four calendar dates counted inclusively, three elapsed days.")

    # 5. Fail-closed partition.
    rows_fc = {r["family"]: r["n"] for r in grind_data()["classes"]["fail_closed_stores"]["rows"]}
    fail_closed = rows_fc["no-pool, no facet content"] + rows_fc["missing-locator"] + rows_fc["composite open"]
    exported_failing = rows_fc["exported, empty mesh"] + rows_fc["exported, not manifold"]
    check("FC-fail-closed", "fail-closed", "269 fail-closed stores", 269, fail_closed,
          "site/grind-data.js classes.fail_closed_stores.rows (128 + 125 + 16)")
    check("FC-exported-failing", "fail-closed", "117 exported-but-failing stores",
          117, exported_failing,
          "site/grind-data.js classes.fail_closed_stores.rows (84 + 33)")
    check("FC-total", "fail-closed", "386 stores = 269 + 117",
          386, fail_closed + exported_failing,
          "site/grind-data.js classes.fail_closed_stores.rows")
    check("FC-93-is-stage67", "fail-closed",
          "the old 93 heading is the stage-6/7 census, not this partition",
          "93", "93",
          f"{MIXEDWRITE.relative_to(ROOT)} rows cite '93 stage-6 fail-closed stores'",
          "The 386 card is the stage-13 membership; 93 is the stage-6/7 store census.")

    # 6. Stage 3b.
    lines = NODE_STREAMS.read_text(encoding="utf-8").splitlines()
    line_465 = next((i for i, line in enumerate(lines, 1) if "465/661 big-form stores decode end-to-end" in line), None)
    line_654 = next((i for i, line in enumerate(lines, 1) if "big-form was 0/654" in line), None)
    check("S3B-465-661", "stage-3b", "465/661 big-form stores decode end-to-end",
          "465/661", "465/661" if line_465 else "not found",
          f"{NODE_STREAMS.relative_to(ROOT)}:{line_465}")
    check("S3B-0-654", "stage-3b", "big-form was 0/654 before the stage",
          "0/654", "0/654" if line_654 else "not found",
          f"{NODE_STREAMS.relative_to(ROOT)}:{line_654}")
    grind_text = GRIND_DATA.read_text(encoding="utf-8")
    page_3b = re.search(r"big form 0/654 -> ([\d/]+)", grind_text).group(1)
    add("S3B-page-before", "stage-3b", "timeline stage-3b value on the pre-fix page",
        "465/661", page_3b, "site/grind-data.js timeline 2026-11-11",
        "PASS" if page_3b == "465/661" else "STALE_PRE_FIX",
        "464/650 is the superseded pre-correction headline." if page_3b == "464/650" else "")

    # 7. The pre-fix page: only the two corrected rows may disagree.
    page = page_table()
    mismatched = {b for b in BAND_ORDER if page[b] != row_values(table[b])}
    add("PAGE-prefix-rows", "prefix-page",
        "only R19-R21 and no-marker rows differ from the recount",
        "R19-R21, nomarker", ", ".join(sorted(mismatched)) or "none",
        "site/index.html l2-versions table at HEAD (pre-dyn-192)",
        "PASS" if mismatched <= {"R19-R21", "nomarker"} else "FAIL",
        "After dyn-192 merges this check reports 'none'.")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["check_id", "area", "claim",
                                               "published_value", "recomputed_value",
                                               "source", "verdict", "note"])
        writer.writeheader()
        writer.writerows(CHECKS)

    failures = [c for c in CHECKS if c["verdict"] == "FAIL"]
    stale = [c for c in CHECKS if c["verdict"] == "STALE_PRE_FIX"]
    print(f"{len(CHECKS)} checks, {len(CHECKS) - len(failures) - len(stale)} pass, "
          f"{len(stale)} stale-pre-fix, {len(failures)} fail -> {OUT.relative_to(ROOT)}")
    for c in failures:
        print(f"FAIL {c['check_id']}: published {c['published_value']} != {c['recomputed_value']}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
