#!/usr/bin/env python3
"""dyn-201: independent recount of the dyn-175 site audit (read-only).

The dyn-175 artifacts are not on ``main``: they live only on
``fleet/dyn-175-site-remaining-figures`` at commit ``d793666``.  This script
pins that commit for the audit note, its checks CSV, the site snapshot and the
fitness sources, re-derives the verdict tally from the CSV, and re-checks the
six Hallazgos against the sources the note cites.  Nothing under ``site/`` is
edited; the only write is the recount CSV.

    python3 scripts/triage/audit_dyn175_recount.py

Exit 1 when any check is MISMATCH (the expected state while the two
false-negative verdicts, the H1 line distance and the H6/cracks wording
discrepancies stand).
"""

from __future__ import annotations

import collections
import csv
import datetime as dt
import hashlib
import io
import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-201-dyn175-recount-checks.csv"

PIN = "d79366641276aafada439f117818b58c78f3295c"
DYN_NOTE = "docs/evidence/2026-12-12-dyn-175-site-remaining-audit.md"
DYN_CSV = "docs/evidence/data/dyn-175-checks.csv"
RUN_5EC = "20261211T083831Z-5ec009"
RUN_9A4 = "20261212T020324Z-9a461f"
RUN_6B2 = "20261129T192008Z-6b280b"

CHECKS: list[dict[str, str]] = []


@lru_cache(maxsize=64)
def pin_bytes(path: str) -> bytes:
    proc = subprocess.run(
        ["git", "show", f"{PIN}:{path}"],
        cwd=ROOT,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise SystemExit(
            f"cannot read {PIN}:{path}; fetch fleet/dyn-175-site-remaining-figures"
        )
    return proc.stdout


def pin_text(path: str) -> str:
    return pin_bytes(path).decode("utf-8")


def add(
    check_id: str,
    category: str,
    description: str,
    expected: object,
    observed: object,
    result: str | None = None,
) -> None:
    if result is None:
        result = "MATCH" if str(expected) == str(observed) else "MISMATCH"
    CHECKS.append(
        {
            "check_id": check_id,
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": result,
        }
    )


def differ(
    check_id: str, category: str, description: str, site: object, recount: object
) -> None:
    """Record that the site value differs from the recount (a Hallazgo)."""
    add(
        check_id,
        category,
        description,
        "site differs from recount",
        f"{site} != {recount}" if site != recount else f"{site} == {recount}",
        "MATCH" if site != recount else "MISMATCH",
    )


def line_of(text: str, needle: str) -> int | None:
    for i, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return i
    return None


def cells(tr: str) -> list[str]:
    return [
        re.sub(r"<[^>]+>", "", c).strip()
        for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)
    ]


def table_block(html: str, table_id: str) -> str:
    m = re.search(rf'<table[^>]*id="{table_id}".*?</table>', html, re.S)
    if not m:
        raise SystemExit(f"table {table_id!r} not found")
    return m.group(0)


def table_rows(html: str, table_id: str) -> list[list[str]]:
    block = table_block(html, table_id)
    return [cells(r) for r in re.findall(r"<tr.*?</tr>", block, re.S)][1:]


def num(text: str) -> int:
    return int(re.search(r"[\d,]+", text).group(0).replace(",", ""))


def pct(n: int, d: int, nd: int = 1) -> str:
    return f"{100 * n / d:.{nd}f}"


def bucket(version: str | None) -> str:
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


def l2_pop(report: dict) -> list[dict]:
    return [f for f in report["files"] if f["split"] == "dev" and f.get("l2")]


def version_table(report: dict) -> dict[str, collections.Counter]:
    table: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for f in l2_pop(report):
        key = bucket(f.get("detected_version"))
        table[key]["parts"] += 1
        if f["l2"]["status"] == "pass":
            table[key]["pass"] += 1
            table[key][f["l2"]["quality"]["status"]] += 1
        else:
            table[key]["nomesh"] += 1
    return table


def load_report(run_id: str) -> dict:
    return json.loads(pin_text(f"fitness/reports/{run_id}.json"))


def main() -> int:
    note = pin_text(DYN_NOTE)
    dyn_rows = list(csv.DictReader(io.StringIO(pin_text(DYN_CSV))))
    site_index = pin_text("site/index.html")
    site_grind = pin_text("site/grind.html")
    grind_data = json.loads(
        re.search(
            r"window\.GRIND_DATA\s*=\s*(\{.*\});?\s*$",
            pin_text("site/grind-data.js"),
            re.S,
        ).group(1)
    )

    # -- provenance -----------------------------------------------------------
    add("P-01", "provenance", "dyn-175 checks rows", 189, len(dyn_rows))
    add(
        "P-02",
        "provenance",
        "dyn-175 checks CSV sha256",
        "18aeff7be736c26992f9d3d3fc746fca5a9d22863b7d7875c6416b742b4f1aaf",
        hashlib.sha256(pin_bytes(DYN_CSV)).hexdigest(),
    )
    add(
        "P-03",
        "provenance",
        "dyn-175 note sha256",
        "64be640b3630d6118d27330a24ad8b13d811013927e6496aeaabb4625eb80d31",
        hashlib.sha256(pin_bytes(DYN_NOTE)).hexdigest(),
    )
    add(
        "P-04",
        "provenance",
        "site/index.html sha256 at the audit commit",
        "e8774b6abfb4e698d31bd338533575b30d3c11040f3870867d11a5fc37548b10",
        hashlib.sha256(pin_bytes("site/index.html")).hexdigest(),
    )
    add(
        "P-05",
        "provenance",
        "fitness/reports/9a461f sha256",
        "2969f6e2798a3ec12313d3ea3bfcd71c9bbb2d8f04cdcb1f03690164ff6c7b41",
        hashlib.sha256(pin_bytes(f"fitness/reports/{RUN_9A4}.json")).hexdigest(),
    )
    main_has = (
        subprocess.run(
            ["git", "cat-file", "-e", f"origin/main:{DYN_CSV}"],
            cwd=ROOT,
            capture_output=True,
        ).returncode
        == 0
    )
    add(
        "P-06",
        "provenance",
        "dyn-175 artifacts present on origin/main",
        "present on origin/main",
        "present" if main_has else f"absent from origin/main; present only at {PIN}",
        "MATCH" if main_has else "MISMATCH",
    )

    # -- verdict tally re-derived from the CSV --------------------------------
    counts = collections.Counter(r["status"] for r in dyn_rows)
    expected_counts = {
        "PASS": 130,
        "PASS_DOC": 38,
        "FAIL": 15,
        "UNSUBSTANTIATED": 4,
        "NOT_DERIVABLE": 1,
        "SKIPPED_HELD_OUT_V2": 1,
    }
    for i, (status, expected) in enumerate(expected_counts.items(), start=1):
        add(
            f"V-{i:02d}",
            "verdicts",
            f"status {status}",
            expected,
            counts.get(status, 0),
        )
    add(
        "V-07",
        "verdicts",
        "status counts sum to 189",
        189,
        sum(counts.values()),
    )

    def group(row: dict) -> str:
        area = row["area"]
        if area.startswith("index:"):
            return "site/index.html"
        if area.startswith("grind:"):
            return "site/grind.html + grind-data.js"
        if area == "evidence-data":
            return "site/evidence-data.js"
        if area.startswith("gallery"):
            return "site/gallery-data.js + gallery.html"
        return "site/exact-step.html"

    groups: dict[str, list[dict]] = collections.defaultdict(list)
    for row in dyn_rows:
        groups[group(row)].append(row)
    expected_groups = {
        "site/index.html": (94, 64, 15, 13, 1, 1),
        "site/grind.html + grind-data.js": (61, 32, 23, 2, 3, 1),
        "site/evidence-data.js": (23, 23, 0, 0, 0, 0),
        "site/gallery-data.js + gallery.html": (6, 6, 0, 0, 0, 0),
        "site/exact-step.html": (5, 5, 0, 0, 0, 0),
    }
    for i, (name, expected) in enumerate(expected_groups.items(), start=1):
        got = collections.Counter(r["status"] for r in groups[name])
        observed = (
            len(groups[name]),
            got["PASS"],
            got["PASS_DOC"],
            got["FAIL"],
            got["UNSUBSTANTIATED"],
            got["NOT_DERIVABLE"] + got["SKIPPED_HELD_OUT_V2"],
        )
        add(f"V-{i + 7:02d}", "verdicts", f"area table: {name}", expected, observed)

    fail_ids = {r["check_id"] for r in dyn_rows if r["status"] == "FAIL"}
    expected_fail_ids = {
        "IDX-V-R19-R21-pass",
        "IDX-V-R19-R21-complete",
        "IDX-V-R19-R21-nomesh",
        "IDX-V-R19-R21-passpct",
        "IDX-V-nomarker-pass",
        "IDX-V-nomarker-complete",
        "IDX-V-nomarker-nomesh",
        "IDX-V-nomarker-passpct",
        "IDX-V-PROVENANCE",
        "IDX-V-passtotal",
        "IDX-NOMARKER-rate",
        "IDX-WHEN-declined",
        "IDX-GRIND-3days",
        "GRD-FC-heading",
        "GRD-TL3b-big-form",
    }
    add(
        "V-13",
        "verdicts",
        "FAIL row ids are the six Hallazgos",
        tuple(sorted(expected_fail_ids)),
        tuple(sorted(fail_ids)),
    )
    add(
        "V-14",
        "verdicts",
        "FAIL checks per Hallazgo (H1..H6)",
        (10, 1, 1, 1, 1, 1),
        (
            len([i for i in fail_ids if i.startswith("IDX-V-")]),
            1 if "IDX-NOMARKER-rate" in fail_ids else 0,
            1 if "IDX-WHEN-declined" in fail_ids else 0,
            1 if "IDX-GRIND-3days" in fail_ids else 0,
            1 if "GRD-FC-heading" in fail_ids else 0,
            1 if "GRD-TL3b-big-form" in fail_ids else 0,
        ),
    )

    # -- H1: stale by-version table ------------------------------------------
    version_rows = table_rows(site_index, "l2-versions")
    keys = ["R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+"]
    site_vals: dict[str, dict] = {}
    for key, row in zip(keys, version_rows):
        site_vals[key] = {
            "parts": num(row[1]),
            "pass": num(row[2]),
            "passpct": re.search(r"\(([\d.]+)%\)", row[2]).group(1),
            "complete": num(row[3]),
            "partial": num(row[4]),
            "inferred": num(row[5]),
            "pinf": num(row[6]),
            "nomesh": num(row[7]),
        }
    colmap = [
        ("parts", "parts"),
        ("pass", "pass"),
        ("complete", "complete"),
        ("partial", "partial"),
        ("inferred", "inferred"),
        ("pinf", "partial+inferred"),
        ("nomesh", "nomesh"),
    ]
    t5 = version_table(load_report(RUN_5EC))
    t9 = version_table(load_report(RUN_9A4))
    bad5 = sum(site_vals[k][sk] != t5[k][ck] for k in keys for sk, ck in colmap)
    bad9 = sum(site_vals[k][sk] != t9[k][ck] for k in keys for sk, ck in colmap)
    pct5 = sum(
        float(site_vals[k]["passpct"]) != float(pct(t5[k]["pass"], t5[k]["parts"]))
        for k in keys
    )
    pct9 = sum(
        float(site_vals[k]["passpct"]) != float(pct(t9[k]["pass"], t9[k]["parts"]))
        for k in keys
    )
    site_pass_total = sum(site_vals[k]["pass"] for k in keys)
    run_line = line_of(site_index, RUN_9A4) or 0
    table_line = line_of(site_index, 'id="l2-versions"') or 0
    distance = table_line - run_line
    note_distance = int(re.search(r"(\d+) lines earlier", note).group(1))
    version_block = table_block(site_index, "l2-versions")
    add("H1-01", "H1", "by-version table data rows", 5, len(version_rows))
    add("H1-02", "H1", f"35 table cells vs {RUN_5EC}", 0, bad5)
    add("H1-03", "H1", f"5 pass rates vs {RUN_5EC}", 0, pct5)
    add("H1-04", "H1", f"35 table cells vs {RUN_9A4}", 6, bad9)
    add("H1-05", "H1", f"5 pass rates vs {RUN_9A4}", 2, pct9)
    add("H1-06", "H1", "site Pass column total", 1266, site_pass_total)
    add(
        "H1-07",
        "H1",
        f"recount Pass total at {RUN_9A4}",
        1280,
        load_report(RUN_9A4)["scalars"]["L2"]["dev"]["pass"],
    )
    add(
        "H1-08",
        "H1",
        "run id printed inside the by-version table",
        0,
        len(re.findall(r"20\d{6}T\d{6}Z-[0-9a-f]{6}", version_block)),
    )
    add(
        "H1-09",
        "H1",
        "dyn-175 says the run is named N lines before the table",
        note_distance,
        distance,
    )
    readme = pin_text("README.md")
    add(
        "H1-11",
        "H1",
        "README carries the current by-version rows",
        (True, True),
        ("| 932 | 98.3% |" in readme, "| 188 | 78.3% |" in readme),
    )
    differ(
        "H1-10",
        "H1",
        "H1: table Pass total vs current L2 numerator",
        site_pass_total,
        1280,
    )

    # -- H2: third no-marker rate --------------------------------------------
    def nomarker(run_id: str) -> tuple[int, int]:
        pop = l2_pop(load_report(run_id))
        rows = [f for f in pop if bucket(f.get("detected_version")) == "nomarker"]
        return sum(f["l2"]["status"] == "pass" for f in rows), len(rows)

    p6b, n6b = nomarker(RUN_6B2)
    p9a, n9a = nomarker(RUN_9A4)
    p5ec, n5ec = nomarker(RUN_5EC)
    add(
        "H2-01",
        "H2",
        f"{RUN_6B2} no-marker pass rate",
        "164/240 = 68.3",
        f"{p6b}/{n6b} = {pct(p6b, n6b)}",
    )
    add(
        "H2-02",
        "H2",
        f"{RUN_9A4} no-marker pass rate",
        "188/240 = 78.3",
        f"{p9a}/{n9a} = {pct(p9a, n9a)}",
    )
    add(
        "H2-03",
        "H2",
        f"{RUN_5EC} no-marker pass rate",
        "176/240 = 73.3",
        f"{p5ec}/{n5ec} = {pct(p5ec, n5ec)}",
    )
    add(
        "H2-04",
        "H2",
        "site prints both 68.3% and 73.3%",
        (True, True),
        ("pass 68.3%" in site_index, "176 (73.3%)" in version_block),
    )
    differ("H2-05", "H2", "H2: site rate vs current recount", "68.3", "78.3")

    # -- H3: 84 vs 85 declined passes ----------------------------------------
    pop9 = l2_pop(load_report(RUN_9A4))
    passes9 = [f for f in pop9 if f["l2"]["status"] == "pass"]
    declined = [f for f in passes9 if f["l2"]["quality"]["declined_total"] > 0]
    fint = list(
        csv.DictReader(io.StringIO(pin_text("docs/evidence/data/phase4-f-int.csv")))
    )
    unit_cols = [c for c in fint[0] if c.endswith("_units")]
    mm2_cols = [c for c in fint[0] if c.endswith("_mm2") and c != "exported_mm2"]
    dev = [r for r in fint if r["split"] == "dev"]
    with_units = {
        r["sha256"] for r in dev if any(int(r[c] or 0) > 0 for c in unit_cols)
    }
    with_mm2 = {r["sha256"] for r in dev if any(float(r[c] or 0) > 0 for c in mm2_cols)}
    declined_sha = {f["sha256"] for f in declined}
    add("H3-01", "H3", "passing Dev parts with declined_total > 0", 85, len(declined))
    add("H3-02", "H3", "25 declined-only + 60 declined+dup-pin", 85, 25 + 60)
    add("H3-03", "H3", "phase4-f-int Dev rows with declined units", 57, len(with_units))
    add(
        "H3-04", "H3", "phase4-f-int Dev rows with declined area > 0", 53, len(with_mm2)
    )
    add(
        "H3-05",
        "H3",
        "all 53/57 F_int rows are among the 85",
        True,
        with_mm2 <= declined_sha and with_units <= declined_sha,
    )
    add(
        "H3-06",
        "H3",
        "site prints 84 and 53",
        (True, True),
        (
            "84 passing Dev parts declined geometry" in site_index,
            "53 with measurable declined area" in site_index,
        ),
    )
    readme = pin_text("README.md")
    add(
        "H3-08",
        "H3",
        "README.md:122 still prints 84 declined passes",
        122,
        line_of(readme, "84 passing Dev parts declined geometry"),
    )
    add(
        "H3-09",
        "H3",
        "README.md:113 prints the current 85-part count",
        113,
        line_of(readme, "current 85-part count"),
    )
    differ("H3-07", "H3", "H3: site declined count vs recount", 84, len(declined))

    # -- H4: "3 days of the #34 grind" ---------------------------------------
    history = [
        json.loads(line)
        for line in pin_text("fitness/history.jsonl").splitlines()
        if line.strip()
    ]
    accepted = [r for r in history if r["accepted"]]
    dates = sorted({r["timestamp"][:10] for r in accepted})
    span = (dt.date.fromisoformat(dates[-1]) - dt.date.fromisoformat(dates[0])).days
    add("H4-01", "H4", "accepted history rows", 38, len(accepted))
    add("H4-02", "H4", "distinct accepted run dates", 14, len(dates))
    add("H4-03", "H4", "elapsed days across accepted history", 35, span)
    phase4 = {r["run_id"]: r["timestamp"][:10] for r in accepted}
    add(
        "H4-04",
        "H4",
        "Phase 4 baseline/close dates",
        ("2026-11-10", "2026-11-13"),
        (phase4.get("20261110T172440Z-3ea53d"), phase4.get("20261113T231506Z-c2ab64")),
    )
    add(
        "H4-05",
        "H4",
        "site says 3 days; grind.html says four days",
        (True, True),
        ("3 days of the #34 grind" in site_index, "in four days" in site_grind),
    )
    differ(
        "H4-06",
        "H4",
        "H4: heading days vs accepted-history span",
        "3 days",
        f"{span} days",
    )

    # -- H5: 93 heading vs 386 rows ------------------------------------------
    fail_closed = grind_data["classes"]["fail_closed_stores"]
    row_sum = sum(row["n"] for row in fail_closed["rows"])
    first_three = sum(row["n"] for row in fail_closed["rows"][:3])
    last_two = sum(row["n"] for row in fail_closed["rows"][3:])
    mw = list(
        csv.DictReader(
            io.StringIO(pin_text("docs/evidence/data/mixedwrite-reps-claims.csv"))
        )
    )
    add("H5-01", "H5", "fail_closed_stores rows sum", 386, row_sum)
    add(
        "H5-02",
        "H5",
        "269 fail-closed + 117 exported-but-failing",
        (269, 117),
        (first_three, last_two),
    )
    add(
        "H5-03",
        "H5",
        "source line states the two populations",
        True,
        "269 fail-closed + 117 exported-but-failing" in fail_closed["source"],
    )
    add(
        "H5-04",
        "H5",
        "mixedwrite CSV scope is the 93-store stage-6 census",
        True,
        any("93 stage-6 fail-closed stores" in row["scope"] for row in mw),
    )
    add(
        "H5-05",
        "H5",
        "site heading prints 93",
        True,
        "The 93 fail-closed stores" in site_grind,
    )
    differ("H5-06", "H5", "H5: heading count vs card rows", 93, row_sum)

    # -- H6: stage 3b 464/650 -------------------------------------------------
    timeline_3b = next(
        row
        for row in grind_data["timeline"]
        if row["date"] == "2026-11-11" and row["stage"] == "stage 3b"
    )
    node_streams = pin_text("docs/evidence/2026-11-10-node-streams.md")
    handoff = pin_text("docs/agents/handoff-2026-11-11.md")
    add(
        "H6-01",
        "H6",
        "site stage-3b timeline text has 0/654 -> 464/650",
        True,
        "464/650" in timeline_3b["text"] and "0/654" in timeline_3b["text"],
    )
    add(
        "H6-02",
        "H6",
        "node-streams corrected end-to-end figure",
        True,
        "465/661 big-form stores decode end-to-end" in node_streams,
    )
    add(
        "H6-03",
        "H6",
        "node-streams export-seam figure",
        True,
        "big 464/654" in node_streams,
    )
    hand_line = line_of(handoff, "464/650")
    add(
        "H6-04",
        "H6",
        "dyn-175 says no committed note contains 464/650",
        "not found in any committed note",
        f"found in docs/agents/handoff-2026-11-11.md:{hand_line}"
        if hand_line
        else "not found",
        "MISMATCH" if hand_line else "MATCH",
    )
    commit_msg = subprocess.run(
        ["git", "log", "-1", "--format=%B", "249135b"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout
    add(
        "H6-05",
        "H6",
        "stage-3b commit message contains 464/650",
        True,
        "464/650" in commit_msg,
    )
    differ("H6-06", "H6", "H6: site figure vs corrected note", "464/650", "465/661")

    # -- re-check the four UNSUBSTANTIATED verdicts --------------------------
    marathon_close = pin_text("docs/evidence/marathon/2026-11-22-round-v3-close.md")
    w1b = pin_text("docs/evidence/marathon/w1b-progress.md")
    branch_archive = pin_text("docs/BRANCH-ARCHIVE.md")
    neg_sources = {
        "GRD-TL21-259nodes": (
            "docs/evidence/marathon/2026-11-22-round-v3-close.md",
            "259 nodos/127 archivos",
            marathon_close,
        ),
        "GRD-TL20-275to40": (
            "docs/evidence/marathon/w1b-progress.md",
            "not-manifold 275 -> 40",
            w1b,
        ),
    }
    corrected = collections.Counter(counts)
    for check_id, (path, needle, text) in neg_sources.items():
        where = line_of(text, needle)
        row = next(r for r in dyn_rows if r["check_id"] == check_id)
        observed_status = "PASS_DOC" if where else row["status"]
        if where:
            corrected["UNSUBSTANTIATED"] -= 1
            corrected["PASS_DOC"] += 1
        add(
            f"NEG-{check_id}",
            "negative verdicts",
            f"independent status for {check_id}",
            row["status"],
            f"{observed_status} ({path}:{where})" if where else observed_status,
            "MATCH" if observed_status == row["status"] else "MISMATCH",
        )
    # "cracks 35" is not in docs/evidence, but it is verbatim in a committed
    # handoff and the branch archive; dyn-175's blanket "no committed note
    # states" wording is still wrong, even though the evidence-note verdict
    # stays UNSUBSTANTIATED under its own definition.
    cracks_hand = line_of(handoff, "raw-array law cracks 35")
    cracks_archive = line_of(branch_archive, "raw-array law cracks 35")
    add(
        "NEG-TL6-wording",
        "negative verdicts",
        "dyn-175 says no committed note states 'cracks 35'",
        "not found in any committed document",
        f"docs/agents/handoff-2026-11-11.md:{cracks_hand}, docs/BRANCH-ARCHIVE.md:{cracks_archive}",
        "MISMATCH" if cracks_hand and cracks_archive else "MATCH",
    )
    # The Phase 6 100% tile stays unsubstantiated: the note gives a framed
    # 253-part agreement, not a corpus-level numerator/denominator.
    p4 = pin_text("docs/evidence/2026-11-14-p4-assembly-bar.md")
    add(
        "NEG-ASM-100",
        "negative verdicts",
        "Phase 6 100% tile: framed 253-part agreement, no corpus rate",
        True,
        "framed population (253" in p4 and "100% agreement" in p4,
    )
    emitted = "/".join(
        str(expected_counts[s])
        for s in [
            "PASS",
            "PASS_DOC",
            "FAIL",
            "UNSUBSTANTIATED",
            "NOT_DERIVABLE",
            "SKIPPED_HELD_OUT_V2",
        ]
    )
    got = "/".join(
        str(corrected[s])
        for s in [
            "PASS",
            "PASS_DOC",
            "FAIL",
            "UNSUBSTANTIATED",
            "NOT_DERIVABLE",
            "SKIPPED_HELD_OUT_V2",
        ]
    )
    add(
        "NEG-SUMMARY",
        "negative verdicts",
        "dyn-175 tally vs corrected recount",
        emitted,
        got,
        "MISMATCH" if emitted != got else "MATCH",
    )

    # -- declared matches: L2 quality table ----------------------------------
    quality_rows = table_rows(site_index, "l2-quality")
    cls = collections.Counter()
    for f in pop9:
        l2 = f["l2"]
        if l2["status"] != "pass":
            cls["fail"] += 1
            continue
        declined_row = l2["quality"]["declined_total"] > 0
        dup = l2["quality"]["dup_pin_loops"] > 0
        cls[
            "declined+dup"
            if declined_row and dup
            else "declined"
            if declined_row
            else "dup"
            if dup
            else "clean"
        ] += 1
    order = ["clean", "declined", "dup", "declined+dup", "fail"]
    expected_parts = [515, 25, 680, 60, 101]
    expected_shares = ["37.3", "1.8", "49.2", "4.3", "7.3"]
    for i, (key, row_num, share) in enumerate(
        zip(order, expected_parts, expected_shares), start=1
    ):
        add(
            f"M-Q-{i}",
            "declared matches",
            f"L2 quality row {key}: parts",
            row_num,
            cls[key],
        )
        add(
            f"M-Q-{i}-share",
            "declared matches",
            f"L2 quality row {key}: share",
            share,
            pct(cls[key], len(pop9), 1),
        )
    add(
        "M-Q-06",
        "declared matches",
        "L2 quality classes sum to the Dev population",
        1381,
        sum(num(row[1]) for row in quality_rows),
    )
    add(
        "M-Q-07",
        "declared matches",
        "accepted run named by the quality table",
        RUN_9A4,
        re.search(r"accepted run <code>([^<]+)", site_index).group(1),
    )
    add(
        "M-Q-08",
        "declared matches",
        "passing Dev parts that depend on dup-pin",
        740,
        sum(f["l2"]["quality"]["dup_pin_loops"] > 0 for f in passes9),
    )

    # -- declared matches: S42 756 meshes ------------------------------------
    asm = json.loads(pin_text("site/viewer/assets/s42/assembly.json"))
    instances = asm["instances"]
    mesh_ids = {(i["mesh_url"], i["mesh_offset"], i["mesh_sha256"]) for i in instances}
    add("M-S42-01", "declared matches", "S42 hosted instances", 756, len(instances))
    add("M-S42-02", "declared matches", "S42 distinct meshes", 756, len(mesh_ids))
    add(
        "M-S42-03",
        "declared matches",
        "S42 source inventory / excluded",
        "757/1",
        f"{asm['source_file_count']}/{len(asm['excluded_parts'])}",
    )
    pack_ok = 0
    for pack in asm["mesh_packs"]:
        digest = hashlib.sha256(
            pin_bytes(f"site/viewer/assets/s42/{pack['url']}")
        ).hexdigest()
        pack_ok += digest == pack["sha256"]
    add(
        "M-S42-04",
        "declared matches",
        "S42 mesh packs hashing to the manifest",
        4,
        pack_ok,
    )
    add(
        "M-S42-05",
        "declared matches",
        "S42 uncompressed/compressed bytes",
        "55466004/19676841",
        f"{sum(p['uncompressed_bytes'] for p in asm['mesh_packs'])}/{sum(p['compressed_bytes'] for p in asm['mesh_packs'])}",
    )

    # -- declared matches: 12 evidence-data tables ---------------------------
    evidence = json.loads(
        re.search(
            r"window\.EVIDENCE_DATA\s*=\s*(\{.*\});?\s*$",
            pin_text("site/evidence-data.js"),
            re.S,
        ).group(1)
    )
    add(
        "M-EVD-00",
        "declared matches",
        "evidence-data tables",
        12,
        len(evidence["tables"]),
    )
    for i, table in enumerate(evidence["tables"], start=1):
        rows = list(csv.DictReader(io.StringIO(pin_text(table["source"]))))
        cols = list(rows[0].keys())
        bad = 0
        for csv_row, page_row in zip(rows, table["rows"]):
            for col in cols:
                if str(csv_row[col]) != str(page_row.get(col)):
                    bad += 1
        ok = cols == table["columns"] and len(rows) == len(table["rows"]) and bad == 0
        add(
            f"M-EVD-{i:02d}",
            "declared matches",
            f"{table['title']} mirrors {table['source']}",
            "identical",
            f"{len(table['rows'])} rows, {len(table['columns'])} cols, {bad} differing cells",
            "MATCH" if ok else "MISMATCH",
        )

    # -- write ----------------------------------------------------------------
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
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
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(CHECKS)
    mismatches = [c for c in CHECKS if c["result"] != "MATCH"]
    print(
        f"{len(CHECKS)} checks, {len(mismatches)} MISMATCH, {len(CHECKS) - len(mismatches)} MATCH"
    )
    for c in mismatches:
        print(
            f"  {c['check_id']}: {c['description']}: {c['expected']} -> {c['observed']}"
        )
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
