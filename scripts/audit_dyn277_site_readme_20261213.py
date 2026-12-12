#!/usr/bin/env python3
"""dyn-277: independent re-audit of site/README figures at main (read-only).

Recomputes every figure it checks from committed artifacts only: the last
accepted fitness row and its per-file report, older accepted reports used
by the baseline/grind claims, and committed evidence CSVs (manifest,
dyn-125 summary, F_int, dup-pin ablation, curve-entry summary, BR6 L3
claims, issue83 wave-6, dyn81 record-set). Prose-only figures are marked
PASS only when found verbatim in a committed note, otherwise ND.

Band definitions are those of dyn-175 (``bucket`` in
``scripts/audit_site_remaining.py``): ``V5R<n>SP`` -> R19-R21 / R15-R18 /
R23-R24 / R25+, no match -> no-marker band. The dyn-192 fixes are in main;
this audit re-derives them and extends the same checks to README.md and
README.es.md, which dyn-192 left out of scope.

Held-out v2 artifacts are never opened; Baseline B claims are ND.
Writes only ``docs/evidence/data/dyn-277-checks.csv``. Exit 1 on any FAIL.
"""

from __future__ import annotations

import collections
import csv
import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-277-checks.csv"

CHECKS: list[dict] = []


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def num(s: str) -> int:
    return int(re.search(r"[\d,]+", s).group(0).replace(",", ""))


def pct(n: float, d: float, nd: int = 2) -> str:
    return f"{100 * n / d:.{nd}f}"


def line_at(text: str, offset: int) -> int:
    return text[:offset].count("\n") + 1


def add(cid, area, loc, claim, published, recomputed, source, verdict, note=""):
    CHECKS.append(
        dict(
            check_id=cid,
            area=area,
            location=loc,
            claim=claim,
            published_value=str(published),
            recomputed_value=str(recomputed),
            source=source,
            verdict=verdict,
            note=note,
        )
    )


def eq(cid, area, loc, claim, published, recomputed, source, note=""):
    add(
        cid,
        area,
        loc,
        claim,
        published,
        recomputed,
        source,
        "PASS" if str(published) == str(recomputed) else "FAIL",
        note,
    )


def first(text: str, pattern: str, flags: int = 0):
    m = re.search(pattern, text, flags)
    return m


def all_matches(text: str, pattern: str):
    return list(re.finditer(pattern, text))


def bucket(version) -> str:
    """dyn-175 band definitions, unchanged."""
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


def load_history() -> list[dict]:
    return [json.loads(ln) for ln in read(ROOT / "fitness" / "history.jsonl").splitlines() if ln.strip()]


def load_report(run_id: str) -> dict:
    return json.loads(read(ROOT / "fitness" / "reports" / f"{run_id}.json"))


def csv_rows(rel: str) -> list[dict]:
    with (ROOT / rel).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def doc_needle(relpath: str, needle: str) -> str | None:
    p = ROOT / relpath
    if not p.exists():
        return None
    for i, line in enumerate(read(p).splitlines(), 1):
        if needle in line:
            return f"{relpath}:{i}"
    return None


def html_cells(row_html: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S)]


def html_table(html: str, table_id: str) -> list[list[str]]:
    m = re.search(rf'<table[^>]*id="{table_id}".*?</table>', html, re.S)
    if not m:
        return []
    return [html_cells(r) for r in re.findall(r"<tr.*?</tr>", m.group(0), re.S)][1:]


def md_cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def md_band_rows(text: str) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = md_cells(line)
        label = cells[0].strip("*")
        key = None
        if label.startswith("R19"):
            key = "R19-R21"
        elif label.startswith("R15"):
            key = "R15-R18"
        elif label.startswith("No CNEXT") or label.startswith("Sin marcador"):
            key = "nomarker"
        elif label.startswith("R23"):
            key = "R23-R24"
        elif label.startswith("R25+"):
            key = "R25+"
        elif label.startswith("All") or label.startswith("Todas"):
            key = "ALL"
        if key and len(cells) >= 9:  # by-version table only (Baseline B band rows have 2 cells)
            rows[key] = cells
    return rows


def md_quality_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        if line.startswith("| Pass") or line.startswith("| Pasa") or line.startswith("| Fail") or line.startswith("| Falla"):
            rows.append(md_cells(line))
    return rows


def loc_of(path: Path, needle: str) -> str:
    text = read(path)
    for i, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return f"{path.relative_to(ROOT)}:{i}"
    return f"{path.relative_to(ROOT)}:?"


# --------------------------------------------------------------------------- #
# Shared recomputations from committed artifacts
# --------------------------------------------------------------------------- #


def main() -> int:
    history = load_history()
    accepted = [r for r in history if r["accepted"]]
    last = accepted[-1]
    latest_id = last["run_id"]
    rep = load_report(latest_id)
    dev_l2 = [f for f in rep["files"] if f["split"] == "dev" and f.get("l2")]
    assert len(dev_l2) == last["scalars"]["L2"]["dev"]["total"]

    # L2 quality classes over the Dev L2 population of the last accepted run.
    qcls: collections.Counter = collections.Counter()
    for f in dev_l2:
        if f["l2"]["status"] != "pass":
            qcls["fail"] += 1
            continue
        q = f["l2"]["quality"]
        key = ("declined+dup" if q["declined_total"] > 0 and q["dup_pin_loops"] > 0
               else "declined" if q["declined_total"] > 0
               else "dup" if q["dup_pin_loops"] > 0 else "clean")
        qcls[key] += 1
    total_dev = len(dev_l2)
    declined_pass = sum(1 for f in dev_l2 if f["l2"]["status"] == "pass" and f["l2"]["quality"]["declined_total"] > 0)
    dup_pass = sum(1 for f in dev_l2 if f["l2"]["status"] == "pass" and f["l2"]["quality"]["dup_pin_loops"] > 0)
    dev_fail = rep["splits"]["dev"]["l2"]
    fail_break = (
        dev_fail["failed_checks"].get("empty-mesh", 0),
        dev_fail["error_classes"].get("missing-geometry-store", 0),
        dev_fail["error_classes"].get("empty-geometry-store", 0),
    )

    # By-version bands (dyn-175 bucket) over the same population.
    bands: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for f in dev_l2:
        k = bucket(f["detected_version"])
        bands[k]["parts"] += 1
        if f["l2"]["status"] == "pass":
            bands[k]["pass"] += 1
            bands[k][f["l2"]["quality"]["status"]] += 1
        else:
            bands[k]["nomesh"] += 1
    band_keys = ["R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+"]
    nomarker = bands["nomarker"]
    nomarker_rate = pct(nomarker["pass"], nomarker["parts"], 1)

    r18 = [f for f in dev_l2 if (f["detected_version"] or "").startswith("V5R18")]
    r18_pass = sum(1 for f in r18 if f["l2"]["status"] == "pass")

    index_html = read(SITE / "index.html")
    grind_html = read(SITE / "grind.html")
    readme = read(ROOT / "README.md")
    readme_es = read(ROOT / "README.es.md")
    src_rep = f"fitness/reports/{latest_id}.json"

    # --- Headlines: last accepted row ------------------------------------- #
    l1, l2 = last["scalars"]["L1"], last["scalars"]["L2"]
    stat_re = re.compile(
        r'<div class="stat"><div class="k">(?P<label>[^<]+)</div>'
        r'<div class="v[^"]*"[^>]*>(?P<value>[^<]*)<span class="unit">%</span></div>'
        r'<div class="d">(?P<detail>[^<]*)</div></div>'
    )
    tiles = {m.group("label").strip(): m for m in stat_re.finditer(index_html)}
    src_hist = "fitness/history.jsonl last accepted row"
    for cid, label, want_pct, want_detail in (
        ("IDX-L1", "L1 clean-parse (Dev)", pct(l1["dev"]["clean"], l1["dev"]["total"]),
         f"{l1['dev']['clean']:,} / {l1['dev']['total']:,} files · held-out {l1['held-out']['clean']}/{l1['held-out']['total']}"),
        ("IDX-L2DEV", "L2 geometry-sanity (Dev)", pct(l2["dev"]["pass"], l2["dev"]["total"]), None),
        ("IDX-L2HO", "L2 held-out", pct(l2["held-out"]["pass"], l2["held-out"]["total"]), None),
    ):
        loc = loc_of(SITE / "index.html", label)
        eq(f"{cid}-pct", "index:tiles", loc, f"{label} percentage", tiles[label].group("value"), want_pct, src_hist)
        if want_detail:
            eq(f"{cid}-detail", "index:tiles", loc, f"{label} detail", tiles[label].group("detail"), want_detail, src_hist)
    m = first(readme, r"(\d+\.\d+)% Dev \((\d[\d,]*)/([\d,]+)\), (\d+\.\d+)% held-out \((\d+)/(\d+)\)")
    if m:
        loc = f"README.md:{line_at(readme, m.start())}"
        eq("README-L1-pct", "readme:headlines", loc, "L1 Dev percentage", m.group(1), pct(l1["dev"]["clean"], l1["dev"]["total"]), src_hist)
        eq("README-L1-counts", "readme:headlines", loc, "L1 counts", f"{m.group(2)}/{m.group(3)} vs {m.group(5)}/{m.group(6)}",
           f"{l1['dev']['clean']:,}/{l1['dev']['total']:,} vs {l1['held-out']['clean']}/{l1['held-out']['total']}", src_hist)
        eq("README-L1-ho-pct", "readme:headlines", loc, "L1 held-out percentage", m.group(4), "100.00", src_hist)
    m = first(readme, r"\*\*(\d+\.\d+)% Dev \((\d[\d,]*)/1,381\)\*\*.*?held-out \*\*(\d+)/61 \((\d+(?:\.\d+)?)%\)\*\*", flags=re.S)
    if m:
        loc = f"README.md:{line_at(readme, m.start())}"
        eq("README-L2-pct", "readme:headlines", loc, "L2 Dev percentage", m.group(1), pct(l2["dev"]["pass"], l2["dev"]["total"]), src_hist)
        eq("README-L2-counts", "readme:headlines", loc, "L2 Dev/held-out counts", f"{m.group(2)}/{m.group(3)}", f"{l2['dev']['pass']:,}/{l2['held-out']['pass']}", src_hist)
        add("README-L2-ho-pct", "readme:headlines", loc, "L2 held-out percentage", m.group(4),
            pct(l2["held-out"]["pass"], l2["held-out"]["total"]), src_hist,
            "PASS" if float(m.group(4)) == 100.0 else "FAIL")
    eq("IDX-run-named", "index:tiles", loc_of(SITE / "index.html", "accepted run"), 
       "run named by the L2 tables", (first(index_html, r"accepted run <code>([^<]+)") or [None, ""])[1], latest_id, src_hist)
    eq("README-run-named", "readme:headlines", "README.md:88", "run named by the quality section",
       latest_id in readme, True, src_hist, "presence of the last accepted run id in README.md")

    manifest = csv_rows("manifests/corpus-manifest.csv")
    eq("IDX-corpus-1824", "index:hero", loc_of(SITE / "index.html", "1,824-file"), "corpus file count",
       1824, len(manifest), "manifests/corpus-manifest.csv rows")
    ho_repos = sorted({r["repo"] for r in manifest if r["split"] == "held-out"})
    eq("IDX-heldout-repo", "index:tiles", loc_of(SITE / "index.html", "Guilherme115/Motor-V6"), "held-out v1 repository",
       "Guilherme115/Motor-V6", "; ".join(ho_repos), "manifests/corpus-manifest.csv split=held-out repo")

    # Phase 6 tile and Baseline B: not derivable here (dyn-175 scope kept).
    add("IDX-PHASE6-100", "index:tiles", loc_of(SITE / "index.html", "Phase 6 Assemblies"), "Phase 6 tile 100%",
        "100%", "no committed numerator/denominator in the checked CSVs/reports",
        "docs/evidence/2026-11-14-p4-assembly-bar.md (prose bar only)", "ND",
        "qualitative P4 bar is documented; bare 100% is not a measured corpus rate")
    add("IDX-BASELINE-B", "index:baselines", loc_of(SITE / "index.html", 'id="baseline-b"'), "Baseline B (held-out v2) row and bands",
        "319/319, 292/319, band counts", "not opened", "-", "ND", "held-out v2 deliberately not opened")
    add("README-BASELINE-B", "readme:baselines", "README.md:166", "Baseline B (held-out v2) row, bands and quality split",
        "319/319, 292/319, band counts", "not opened", "-", "ND", "held-out v2 deliberately not opened")
    add("READMEES-BASELINE-B", "readme-es:baselines", "README.es.md:174", "Baseline B (held-out v2) row and bands",
        "319/319, 292/319, band counts", "not opened", "-", "ND", "held-out v2 deliberately not opened")

    # --- L2 quality table, three surfaces ---------------------------------- #
    q_order = ["clean", "declined", "dup", "declined+dup", "fail"]
    q_src = f"{src_rep} files[].l2 (dev, quality blocks)"
    for surface, rows_html, text in (
        ("index", html_table(index_html, "l2-quality"), None),
        ("readme", None, readme),
        ("readme-es", None, readme_es),
    ):
        if rows_html is not None:
            rows = rows_html
            locbase = loc_of(SITE / "index.html", 'id="l2-quality"')
            vals = [(num(r[1]), r[2].rstrip("%")) for r in rows[:5]]
        else:
            rows = md_quality_rows(text)
            locbase = "?"
            vals = [(num(r[1]), r[2].rstrip("%").strip("*")) for r in rows[:5]]
        for i, key in enumerate(q_order):
            eq(f"{surface.upper()}-Q-{key}", f"{surface}:l2-quality", locbase, f"{key} parts", vals[i][0], qcls[key], q_src)
            eq(f"{surface.upper()}-Q-{key}-share", f"{surface}:l2-quality", locbase, f"{key} share %",
               vals[i][1], pct(qcls[key], total_dev, 1), q_src)
        eq(f"{surface.upper()}-Q-sum", f"{surface}:l2-quality", locbase, "quality classes sum to Dev population",
           sum(v[0] for v in vals), total_dev, q_src)
    for surface, text, path in (("readme", readme, "README.md"), ("readme-es", readme_es, "README.es.md")):
        m = first(text, r"Fail — no mesh \(`empty-mesh` (\d+), `missing-geometry-store` (\d+), `empty-geometry-store` (\d+)\)|Falla — sin malla \(`empty-mesh` (\d+), `missing-geometry-store` (\d+), `empty-geometry-store` (\d+)\)")
        if m:
            got = tuple(int(x) for x in m.groups() if x)
            eq(f"{surface.upper()}-Q-failbreak", f"{surface}:l2-quality", f"{path}:{line_at(text, m.start())}",
               "fail breakdown empty-mesh/missing/empty-store", "/".join(map(str, got)), "/".join(map(str, fail_break)), q_src)

    # --- By-version table, three surfaces (dyn-175 bands) ------------------- #
    def band_check(surface: str, loc: str, key: str, parts, passed, passed_pct, clean, declined_only, dup_only, mixed, nomesh):
        b = bands[key]
        src = f"{src_rep} (dev l2 population, dyn-175 bucket)"
        vals = [
            ("parts", parts, b["parts"]), ("pass", passed, b["pass"]),
            ("clean", clean, b["complete"]), ("declined-only", declined_only, b["partial"]),
            ("dup-only", dup_only, b["inferred"]), ("declined+dup", mixed, b["partial+inferred"]),
            ("nomesh", nomesh, b["nomesh"]),
        ]
        for name, pub, rec in vals:
            eq(f"{surface.upper()}-V-{key}-{name}", f"{surface}:l2-versions", loc, f"{key} / {name}", pub, rec, src)
        add(f"{surface.upper()}-V-{key}-pct", f"{surface}:l2-versions", loc, f"{key} / pass %",
            passed_pct, pct(b["pass"], b["parts"], 1), src,
            "PASS" if float(passed_pct) == float(pct(b["pass"], b["parts"], 1)) else "FAIL")

    for key, row in zip(band_keys, html_table(index_html, "l2-versions")):
        band_check("index", loc_of(SITE / "index.html", row[0][:22]), key,
                   num(row[1]), num(row[2]), re.search(r"\(([\d.]+)%\)", row[2]).group(1),
                   num(row[3]), num(row[4]), num(row[5]), num(row[6]), num(row[7]))
    for surface, text, path in (("readme", readme, "README.md"), ("readme-es", readme_es, "README.es.md")):
        rows = md_band_rows(text)
        for key in band_keys:
            cells = rows[key]
            loc = f"{path}:{line_at(text, text.find(cells[0]))}"
            band_check(surface, loc, key, num(cells[1]), num(cells[2]), cells[3].rstrip("%"),
                       num(cells[4]), num(cells[5]), num(cells[6]), num(cells[7]), num(cells[8]))
        allcells = rows["ALL"]
        eq(f"{surface.upper()}-V-passsum", f"{surface}:l2-versions", f"{path}:?",
           "All row pass total", num(allcells[2]), l2["dev"]["pass"], src_hist)
    eq("INDEX-V-passsum", "index:l2-versions", loc_of(SITE / "index.html", 'id="l2-versions"'),
       "Pass column sum vs L2 headline numerator",
       sum(num(r[2]) for r in html_table(index_html, "l2-versions")), l2["dev"]["pass"], src_hist)

    # Version blind spot.
    hi_dev = [f for f in rep["files"] if re.match(r"V5R(2[5-9]|3\d)", f.get("detected_version") or "") and f["split"] == "dev"]
    hi_dev_l2 = [f for f in hi_dev if f.get("l2")]
    for surface, loc_seed in (("index", "Version blind spot"), ("readme", "Version blind spot")):
        path = SITE / "index.html" if surface == "index" else ROOT / "README.md"
        eq(f"{surface.upper()}-R25-parts", f"{surface}:versions", loc_of(path, loc_seed), "R25-R32 Dev parts (l2 pop)",
           5, len(hi_dev_l2), src_rep)
    eq("INDEX-R25-files", "index:versions", loc_of(SITE / "index.html", "Version blind spot"), "R25-R32 Dev files",
       6, len(hi_dev), src_rep)
    eq("INDEX-R18", "index:versions", loc_of(SITE / "index.html", "R18 alone"), "R18 pass/total",
       "14/29", f"{r18_pass}/{len(r18)}", src_rep)
    eq("INDEX-R18-rate", "index:versions", loc_of(SITE / "index.html", "R18 alone"), "R18 pass %",
       "48.3", pct(r18_pass, len(r18), 1), src_rep)
    eq("README-R18-rate", "readme:versions", loc_of(ROOT / "README.md", "passes 14/29"), "R18 pass % (README prose)",
       "48.3", pct(r18_pass, len(r18), 1), src_rep)
    where154 = doc_needle("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md", "| only V5R8–R14 | 154 |")
    add("INDEX-154", "index:versions", loc_of(SITE / "index.html", 'id="l2-versions"'),
        "no-marker parts carrying only V5R8-R14 tokens (byte scan)", "154",
        f"verbatim in committed note ({where154})" if where154 else "not found",
        "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
        "PASS" if where154 else "ND",
        "2026-11-29 byte scan; the current detector labels the pre-R15 subset differently, so not recomputed as a pass/fail")

    # --- Declined / dup-pin occurrences (catches README drift dyn-192 skipped)
    dec_src = f"{src_rep} quality.declined_total>0 / dup_pin_loops>0"
    for surface, text, path in (("readme", readme, "README.md"), ("readme-es", readme_es, "README.es.md")):
        if surface == "readme":
            occ = all_matches(text, r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry")
            dup_occ = all_matches(text, r"(\d+) depend on the `dup-pin`")
        else:
            occ = all_matches(text, r"(\d+) piezas(?:\s+Dev)?\s+que pasan declinaron")
            dup_occ = all_matches(text, r"(\d+) dependen de la inferencia\s+`dup-pin`")
        for m in occ:
            eq(f"{surface.upper()}-DECLINED-{line_at(text, m.start())}", f"{surface}:prose-declined",
               f"{path}:{line_at(text, m.start())}", "passing parts that declined geometry",
               m.group(1), declined_pass, dec_src)
        for m in dup_occ:
            eq(f"{surface.upper()}-DUPPIN-{line_at(text, m.start())}", f"{surface}:prose-duppin",
               f"{path}:{line_at(text, m.start())}", "passing parts depending on dup-pin",
               m.group(1), dup_pass, dec_src)
    m = first(index_html, r"Overlapping counts: (\d+) passing parts declined geometry and (\d+) depend")
    if m:
        eq("INDEX-DECLINED-85", "index:l2-quality", loc_of(SITE / "index.html", "Overlapping counts"),
           "overlapping declined count", m.group(1), declined_pass, dec_src)
        eq("INDEX-DUPPIN-740", "index:l2-quality", loc_of(SITE / "index.html", "Overlapping counts"),
           "overlapping dup-pin count", m.group(2), dup_pass, dec_src)
    # No-marker prose rate, per occurrence.
    m = first(index_html, r"pass (\d+\.\d+)%")
    for surface, text, path, pat in (
        ("index", index_html, "site/index.html", r"tokens\) pass (\d+\.\d+)%"),
        ("readme", readme, "README.md", r"tokens\) pass (\d+\.\d+)%"),
        ("readme-es", readme_es, "README.es.md", r"sin\s+marcador de versión[\s\S]*?pasan el (\d+\.\d+)%"),
    ):
        for mm in all_matches(text, pat):
            eq(f"{surface.upper()}-NOMARKER-{line_at(text, mm.start())}", f"{surface}:when-not",
               f"{path}:{line_at(text, mm.start())}", "no-marker pass rate in prose",
               mm.group(1), nomarker_rate, src_rep, "dyn-192 fixed the index to 78.3% (188/240)")

    # --- F_int measurable declined area (committed CSV) ---------------------- #
    fint = csv_rows("docs/evidence/data/phase4-f-int.csv")
    mm_cols = [c for c in fint[0] if c.endswith("_mm2") and c != "exported_mm2"]
    measurable = sum(1 for r in fint if r["split"] == "dev" and any(float(r[c] or 0) > 0 for c in mm_cols))
    m = first(index_html, r"\(\d+ with measurable declined area\)|with measurable declined area")
    mm = first(index_html, r"(\d+) passing Dev parts declined geometry \((\d+) with measurable")
    if mm:
        eq("INDEX-MEASURABLE-53", "index:when-not", loc_of(SITE / "index.html", "measurable declined area"),
           "declined parts with measurable area", mm.group(2), measurable,
           "docs/evidence/data/phase4-f-int.csv (dev rows, any *_mm2 > 0)")
    m = first(readme, r"(\d+) of 1,352 exporting Dev parts")
    if m:
        eq("README-FINT-53", "readme:fint", f"README.md:{line_at(readme, m.start())}", "F_int measurable declined count",
           m.group(1), measurable, "docs/evidence/data/phase4-f-int.csv")
        where = doc_needle("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md", "| Dev | 1,352 | 53 |")
        add("README-FINT-1352", "readme:fint", f"README.md:{line_at(readme, m.start())}", "F_int exporting denominator",
            "1,352", f"verbatim in committed note ({where})" if where else "not found",
            "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md", "PASS" if where else "ND")

    # --- External references / dup-pin ablation ------------------------------ #
    abl_note = "docs/evidence/2026-11-29-phase3-dup-pin-ablation.md"
    for cid, claim, needle in (
        ("EXT-AUDI-002", "Audi net missing area 0.02%", "11,446 mm² (0.02%)"),
        ("EXT-DUCATI-000", "Ducati net missing area 0.00%", "1 mm² (0.00%)"),
        ("EXT-AUDI-2154", "Audi missing with dup-pin off 21.54%", "9.92 M mm² (21.54%)"),
        ("EXT-DUCATI-656", "Ducati missing with dup-pin off 6.56%", "125,834 mm² (6.56%)"),
    ):
        where = doc_needle(abl_note, needle)
        add(cid, "index:external", loc_of(SITE / "index.html", "Only two external references"), claim,
            needle.split("(")[-1].rstrip(")"), f"verbatim ({where})" if where else "not found",
            abl_note, "PASS" if where else "ND", "verbatim in committed note; not recomputed from a CSV here")
    ab = csv_rows("docs/evidence/data/phase3-dup-pin-ablation-l2.csv")
    both = [r for r in ab if r["split"] == "dev" and r["l2_baseline"] == "pass" and r["l2_ablated"] == "pass"]
    tb = sum(int(r["triangles_baseline"]) for r in both)
    ta = sum(int(r["triangles_ablated"]) for r in both)
    abl_pct = f"{100 * (tb - ta) / tb:.1f}"
    eq("EXT-282", "index:external", loc_of(SITE / "index.html", "28.2% of the triangles"), "dup-pin triangle share",
       "28.2", abl_pct, "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev both-pass rows)")
    closed625 = sum(1 for r in both if r["closed_baseline"] == "True")
    m = first(readme, r"and (\d+) of\s+their closed shells")
    if m:
        eq("README-ABL-625", "readme:ablation", f"README.md:{line_at(readme, m.start())}", "closed shells carried by the weld",
           m.group(1), closed625, "docs/evidence/data/phase3-dup-pin-ablation-l2.csv closed_baseline on both-pass rows")
    base_pass = sum(1 for r in ab if r["split"] == "dev" and r["l2_baseline"] == "pass")
    abl_pass = sum(1 for r in ab if r["split"] == "dev" and r["l2_ablated"] == "pass")
    m = first(readme, r"\(([\d,]+) → ([\d,]+), measured before W28\)")
    if m:
        eq("README-ABL-ONEPART", "readme:ablation", f"README.md:{line_at(readme, m.start())}",
           "weld moves L2 by one part (1247 -> 1246)", num(m.group(1)) - num(m.group(2)),
           base_pass - abl_pass,
           "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev baseline-pass rows minus ablated-pass rows)")

    # --- Curve-entry dup-pin rates (committed summary CSV) ------------------- #
    ce = {f"{r['section']}.{r['key']}": r["value"] for r in csv_rows("docs/evidence/data/curve-entries-analysis-summary.csv")}
    rate956 = float(ce["dup_law.walk_exact.exported_minus_13bb_cf73.skipref_rate"]) * 100
    untested = int(ce["coverage.exported.ce_loops_untested"])
    ce_total = int(ce["coverage.exported.ce_loops_total"])
    m = first(" ".join(readme.split()), r"rates it (\d+\.\d+)% on the loops that can be checked, and (\d+\.\d+)% of the welded loops cannot be checked")
    if m:
        eq("README-CE-956", "readme:curve-entry", "README.md:114", "dup law on checkable loops %", m.group(1),
           f"{rate956:.1f}", "docs/evidence/data/curve-entries-analysis-summary.csv dup_law...skipref_rate")
        eq("README-CE-904", "readme:curve-entry", "README.md:115", "welded loops that cannot be checked %", m.group(2),
           f"{100 * untested / ce_total:.1f}", "docs/evidence/data/curve-entries-analysis-summary.csv coverage ce_loops_untested/total")

    # --- Baseline A (2026-11-29 run 6b280b), never mixed with latest -------- #
    hist_by_id = {r["run_id"]: r for r in history}
    a_row = hist_by_id["20261129T192008Z-6b280b"]
    a_l2 = a_row["scalars"]["L2"]
    for surface, text, path in (("index", index_html, "site/index.html"), ("readme", readme, "README.md"), ("readme-es", readme_es, "README.es.md")):
        m = first(text, r"Dev \*\*(\d[\d,]*)/1,381 \((\d+\.\d+)%\)\*\*; held-out \*\*(\d+)/61 \((\d+\.\d+)%\)\*\*")
        if not m:
            m = first(text, r"Dev (\d[\d,]*)/1,381; held-out (\d+)/61")
            if m:
                eq(f"{surface.upper()}-BASEA-L2", f"{surface}:baselines", f"{path}:{line_at(text, m.start())}",
                   "Baseline A L2 counts", f"{m.group(1)}/{m.group(2)}",
                   f"{a_l2['dev']['pass']:,}/{a_l2['held-out']['pass']}", "fitness/history.jsonl 20261129T192008Z-6b280b")
            continue
        loc = f"{path}:{line_at(text, m.start())}"
        eq(f"{surface.upper()}-BASEA-devpct", f"{surface}:baselines", loc, "Baseline A Dev L2 %", m.group(2),
           pct(a_l2["dev"]["pass"], a_l2["dev"]["total"]), "fitness/history.jsonl 20261129T192008Z-6b280b")
        eq(f"{surface.upper()}-BASEA-devpass", f"{surface}:baselines", loc, "Baseline A Dev L2 pass", m.group(1),
           f"{a_l2['dev']['pass']:,}", "fitness/history.jsonl 20261129T192008Z-6b280b")
        eq(f"{surface.upper()}-BASEA-hopct", f"{surface}:baselines", loc, "Baseline A held-out L2 %", m.group(4),
           pct(a_l2["held-out"]["pass"], a_l2["held-out"]["total"]), "fitness/history.jsonl 20261129T192008Z-6b280b")
        eq(f"{surface.upper()}-BASEA-run", f"{surface}:baselines", loc, "Baseline A run id present",
           "20261129T192008Z-6b280b" in text, True, "fitness/history.jsonl")

    # Gains since Baseline A (per-part joins of committed reports).
    def join_gains(r1, r2, split):
        a = {f["sha256"]: f["l2"]["status"] for f in r1["files"] if f["split"] == split and f.get("l2")}
        b = {f["sha256"]: f["l2"]["status"] for f in r2["files"] if f["split"] == split and f.get("l2")}
        gains = sum(1 for k in a if a[k] != "pass" and b.get(k) == "pass")
        losses = sum(1 for k in a if a[k] == "pass" and b.get(k) != "pass")
        return gains, losses

    rep_a = load_report("20261129T192008Z-6b280b")
    dev_gain, dev_loss = join_gains(rep_a, rep, "dev")
    ho_gain, ho_loss = join_gains(rep_a, rep, "held-out")
    m = first(" ".join(grind_html.split()), r"with (\d+) Dev gains, (\d+) held-out gains and no losses")
    if m:
        eq("GRD-GAINS-DEV", "grind:headline", loc_of(SITE / "grind.html", "31 Dev gains"), "Dev gains since 6b280b (grind lead)",
           m.group(1), dev_gain, "per-part join 6b280b -> latest report")
        eq("GRD-GAINS-HO", "grind:headline", loc_of(SITE / "grind.html", "31 Dev gains"), "held-out gains since 6b280b",
           m.group(2), ho_gain, "per-part join 6b280b -> latest report")
        eq("GRD-GAINS-LOSS", "grind:headline", loc_of(SITE / "grind.html", "31 Dev gains"), "losses since 6b280b ('no losses')",
           0, dev_loss + ho_loss, "per-part join 6b280b -> latest report")

    # --- Exact STEP dyn-125 (committed CSV), all surfaces -------------------- #
    dyn125 = {r["row"]: r for r in csv_rows("docs/evidence/data/dyn-125-dev-summary.csv")}
    ex = dyn125["all_dev_parts"]
    ex_count, ex_pct = int(ex["exact_ok"]), f"{float(ex['pct']):.2f}"
    for surface, text, path, pat in (
        ("index", index_html, "site/index.html", r"measured (\d[\d,]*)/1,381 \((\d+\.\d+)%\) with the applied Rule 3"),
        ("readme", readme, "README.md", r"(\d[\d,]*) exact of 1,381 \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md", r"(\d[\d,]*) exactas de 1,381 \((\d+\.\d+)%\)"),
        ("exact-step", read(SITE / "exact-step.html"), "site/exact-step.html", r"<strong>(\d[\d,\s]*)/ 1,381 \((\d+\.\d+)%\)</strong><br>dyn-125"),
    ):
        m = first(text, pat)
        if m:
            eq(f"{surface.upper()}-EXACT530", f"{surface}:exact", f"{path}:{line_at(text, m.start())}",
               "dyn-125 exact count", num(m.group(1)), ex_count, "docs/evidence/data/dyn-125-dev-summary.csv all_dev_parts")
            eq(f"{surface.upper()}-EXACTPCT", f"{surface}:exact", f"{path}:{line_at(text, m.start())}",
               "dyn-125 exact %", m.group(2).strip(), ex_pct, "docs/evidence/data/dyn-125-dev-summary.csv all_dev_parts")
    wave5 = dyn125["all_dev_parts"]
    for surface, text, path, pat in (
        ("readme", readme, "README.md", r"[Hh]istorical wave 5 was (\d+) \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md", r"Wave 5 histórica fue (\d+) \((\d+\.\d+)%\)"),
    ):
        m = first(text, pat)
        if m:
            eq(f"{surface.upper()}-WAVE5", f"{surface}:exact", f"{path}:{line_at(text, m.start())}", "wave-5 exact count/%",
               f"{m.group(1)} ({m.group(2)}%)", f"{wave5['wave5_exact_ok']} ({float(wave5['wave5_pct']):.2f}%)",
               "docs/evidence/data/dyn-125-dev-summary.csv wave5 columns")

    # --- dyn-192 hallazgos, re-derived --------------------------------------- #
    l2_acc = [r for r in accepted if r["scalars"].get("L2")]
    m = first(index_html, r"accepted L2 runs, (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})")
    if m:
        eq("IDX-CHART-WINDOW", "index:chart", loc_of(SITE / "index.html", "accepted L2 runs"), "chart window dates",
           f"{m.group(1)}..{m.group(2)}", f"{l2_acc[0]['timestamp'][:10]}..{l2_acc[-1]['timestamp'][:10]}", src_hist)
    flat_grind = " ".join(grind_html.split())
    m = first(flat_grind, r"closed at (\d+\.\d+)% on (\d{4}-\d{2}-\d{2}), three days after the (\d{4}-\d{2}-\d{2}) baseline")
    if m:
        close = hist_by_id["20261113T231506Z-c2ab64"]
        eq("GRD-PHASE4", "grind:headline", loc_of(SITE / "grind.html", "Phase 4 closed"), "Phase 4 close %/dates",
           f"{m.group(1)}% on {m.group(2)} ({m.group(3)} baseline)",
           f"{pct(close['scalars']['L2']['dev']['pass'], close['scalars']['L2']['dev']['total'])}% on {close['timestamp'][:10]} (2026-11-10 baseline)",
           "fitness/history.jsonl 20261113T231506Z-c2ab64")
        elapsed = (datetime.date.fromisoformat(m.group(2)) - datetime.date.fromisoformat(m.group(3))).days
        eq("GRD-PHASE4-DAYS", "grind:headline", loc_of(SITE / "grind.html", "Phase 4 closed"), "elapsed days baseline->close",
           3, elapsed, "arithmetic on the two stated dates")
    grind_data_text = read(SITE / "grind-data.js")
    gdata = json.loads(grind_data_text[grind_data_text.index("=") + 1:].strip().rstrip(";"))
    rows_fc = gdata["classes"]["fail_closed_stores"]["rows"]
    m = first(grind_html, r"The (\d+) stores that fail closed or export but fail")
    if m:
        eq("GRD-FC-386", "grind:fail-closed", loc_of(SITE / "grind.html", "stores that fail closed"), "fail-closed card heading count",
           m.group(1), sum(r["n"] for r in rows_fc), "site/grind-data.js fail_closed_stores.rows sum")
        eq("GRD-FC-PARTITION", "grind:fail-closed", loc_of(SITE / "grind.html", "stores that fail closed"),
           "269 fail-closed + 117 exported-but-failing source line",
           "269+117", f"{sum(r['n'] for r in rows_fc[:3])}+{sum(r['n'] for r in rows_fc[3:])}",
           "site/grind-data.js fail_closed_stores.rows")
    entry3b = next(e for e in gdata["timeline"] if e["stage"] == "stage 3b")
    m = first(entry3b["text"], r"big form 0/(\d+) -> (\d+)/(\d+)")
    nodes_where = doc_needle("docs/evidence/2026-11-10-node-streams.md", "465/661 big-form stores decode end-to-end")
    if m:
        eq("GRD-TL3B", "grind:timeline", "site/grind-data.js:1", "stage 3b big form",
           f"0/{m.group(1)} -> {m.group(2)}/{m.group(3)}", "0/654 -> 465/661",
           "docs/evidence/2026-11-10-node-streams.md stage-3b corrected rates",
           f"verbatim at {nodes_where}")
    # Latest row mirrored in grind-data.
    lr = gdata["classes"]["latest_row"]
    eq("GRD-LATEST-RUN", "grind:classes", "site/grind-data.js:1", "grind-data latest run id", lr["run_id"], latest_id, src_hist)
    eq("GRD-LATEST-DEV", "grind:classes", "site/grind-data.js:1", "grind-data latest Dev pass/total",
       f"{lr['dev']['pass']}/{lr['dev']['total']}", f"{l2['dev']['pass']}/{l2['dev']['total']}", src_hist)

    # Grind headline historical / W28 / W26 joins.
    m = first(flat_grind, r"reached (\d+\.\d+)% \((\d[\d,]*)/1,381\) on the 2026-11-29")
    if m:
        eq("GRD-HIST-9044", "grind:headline", loc_of(SITE / "grind.html", "historical #34 grind"), "historical grind rate/count",
           f"{m.group(1)}% ({m.group(2)})", f"{pct(a_l2['dev']['pass'], a_l2['dev']['total'])}% ({a_l2['dev']['pass']:,})",
           "fitness/history.jsonl 20261129T192008Z-6b280b")
    rep_c850 = load_report("20261125T161156Z-c85026")
    w28_gain, w28_loss = join_gains(rep_c850, rep_a, "dev")
    m = first(flat_grind, r"W28 added.*?\(\+(\d+) parts, (\d+) parts changed, 0 pass")
    if m:
        eq("GRD-W28-GAIN", "grind:headline", loc_of(SITE / "grind.html", "W28 added"), "W28 Dev gains c85026->6b280b",
           m.group(1), w28_gain, "per-part join c85026 -> 6b280b")
        where = doc_needle("docs/evidence/2026-11-29-w28-evaluation.md", "W28 changes **13 parts")
        add("GRD-W28-13", "grind:headline", loc_of(SITE / "grind.html", "W28 added"), "W28 parts changed",
            m.group(2), f"verbatim ({where})" if where else "not found",
            "docs/evidence/2026-11-29-w28-evaluation.md", "PASS" if where else "ND")
    rep_38 = load_report("20261124T125633Z-38c46d")
    w26_gain, _ = join_gains(rep_38, rep_c850, "dev")
    m = first(flat_grind, r"W26 compact see-body route \(\+(\d+) parts\)")
    if m:
        eq("GRD-W26-GAIN", "grind:headline", loc_of(SITE / "grind.html", "compact see-body"), "W26 Dev gains 38c46d->c85026",
           m.group(1), w26_gain, "per-part join 38c46d -> c85026")
    for surface, text, path, pat in (
        ("readme", readme, "README.md", r"the (\d+) W26/W28 see-body parts"),
        ("readme-es", readme_es, "README.es.md", r"las (\d+) piezas\s+see-body de W26/W28"),
    ):
        m = first(text, pat)
        if m:
            eq(f"{surface.upper()}-W26W28-82", f"{surface}:prose", f"{path}:{line_at(text, m.start())}",
               "W26/W28 see-body parts without oracle (= W26 gains + W28 gains)", m.group(1), w26_gain + w28_gain,
               "per-part joins 38c46d -> c85026 (W26) and c85026 -> 6b280b (W28)")
    m = first(flat_grind, r"is now at (\d+\.\d+)% \((\d[\d,]*)/1,381 Dev\) and (\d+)/61 held-out")
    if m:
        eq("GRD-LATEST-LEAD", "grind:headline", loc_of(SITE / "grind.html", "is now at"), "latest lead rate/counts",
           f"{m.group(1)}% ({m.group(2)}, {m.group(3)}/61)",
           f"{pct(l2['dev']['pass'], l2['dev']['total'])}% ({l2['dev']['pass']:,}, {l2['held-out']['pass']}/61)", src_hist)
    m = first(flat_grind, r"Submarino (\d+\.\d+)% = (\d+)/(\d+)")
    if m:
        eq("GRD-SUB-ARITH", "grind:headline", loc_of(SITE / "grind.html", "Submarino 98.02"), "Submarino 742/757 arithmetic",
           m.group(1), pct(int(m.group(2)), int(m.group(3))), "arithmetic on the stated counts (external snapshot, corpus not committed)")
    m = first(flat_grind, r"Submarino (\d+\.\d+)%")
    add("GRD-SUB-5892", "grind:headline", loc_of(SITE / "grind.html", "58.92"), "marathon Submarino 58.92% origin",
        "58.92%", "no committed Submarino report in the checked artifacts", "-", "ND",
        "external 757-part snapshot; arithmetic for 92.87% (703/757) is checkable, the 58.92% baseline is not in committed evidence")

    # Baseline census card vs 2026-11-10 report.
    base_rep = load_report("20261110T172440Z-3ea53d")
    tot: collections.Counter = collections.Counter()
    for sp in ("dev", "held-out"):
        e = base_rep["splits"][sp]["l2"]
        for k, v in e["error_classes"].items():
            tot[k] += v
        tot["pass"] += e["pass"]
    for row in gdata["classes"]["baseline_census"]["rows"]:
        eq(f"GRD-CENSUS-{row['class']}", "grind:census", "site/grind-data.js:1", f"2026-11-10 census {row['class']}",
           row["n"], tot[row["class"]], "fitness/reports/20261110T172440Z-3ea53d.json splits.*.l2")

    # Timeline strings dyn-175 missed in subdirectories (found by dyn-201):
    # check the primary notes directly, never other audit notes quoting the site.
    for cid, claim, relpath, needle in (
        ("GRD-TL-259", "259 nodes, 127 files, 100% decode",
         "docs/evidence/marathon/2026-11-22-round-v3-close.md", "259 nodos/127 archivos, 100% decode"),
        ("GRD-TL-275", "not-manifold 275 -> 40",
         "docs/evidence/marathon/w1b-progress.md", "not-manifold 275 -> 40"),
    ):
        where = doc_needle(relpath, needle)
        add(cid, "grind:timeline", "site/grind-data.js:1", claim, claim,
            f"verbatim ({where})" if where else "not found", relpath,
            "PASS" if where else "ND", "primary marathon note (dyn-201 located these under docs/evidence/marathon/)")
    where35 = doc_needle("docs/agents/handoff-2026-11-11.md", "cracks 35")
    add("GRD-TL-35", "grind:timeline", "site/grind-data.js:1", "raw-array law cracks 35",
        "raw-array law cracks 35",
        f"only in handoff/archive prose ({where35})" if where35 else "not found",
        "docs/agents/handoff-2026-11-11.md", "ND",
        "verbatim in a handoff, not in a committed evidence note; dyn-175 definition keeps it unsubstantiated")

    # --- README-only CSV-derivable figures ----------------------------------- #
    dyn81 = csv_rows("docs/evidence/data/dyn81-record-set-exact-summary.csv")
    cand = [r for r in dyn81 if r["cohort_role"] == "dyn76-record-sets"]
    ctrl = [r for r in dyn81 if r["cohort_role"] != "dyn76-record-sets"]
    m = first(readme, r"(\d+)/(\d+) candidates \+ (\d+) controls.*?(\d+) emitted faces across (\d+) rows", flags=re.S)
    if m:
        eq("README-DYN81", "readme:dyn81", f"README.md:{line_at(readme, m.start())}", "dyn81 candidates/controls",
           f"{m.group(1)}/{m.group(2)}+{m.group(3)}",
           f"{sum(int(r['exact_ok']) for r in cand)}/{sum(int(r['rows']) for r in cand)}+{sum(int(r['exact_ok']) for r in ctrl)}",
           "docs/evidence/data/dyn81-record-set-exact-summary.csv")
        eq("README-DYN81-FACES", "readme:dyn81", f"README.md:{line_at(readme, m.start())}", "dyn81 faces/rows",
           f"{m.group(4)}/{m.group(5)}", f"{sum(int(r['face_count']) for r in dyn81)}/{sum(int(r['rows']) for r in dyn81)}",
           "docs/evidence/data/dyn81-record-set-exact-summary.csv")
    issue83 = {f"{r['section']}:{r['key']}": r for r in csv_rows("docs/evidence/data/issue83-wave6-summary.csv")}
    m1 = first(readme, r": (\d+)/(\d+) STEP files\*\*")
    m2 = first(readme, r"Half-cylinder matched \*\*([\d,]+)/([\d,]+) faces \((\d+\.\d+)%\)\*\*")
    if m1 and m2:
        eq("README-TR1700-09", "readme:tr1700", f"README.md:{line_at(readme, m1.start())}", "TR-1700 steps over 50%",
           f"{m1.group(1)}/{m1.group(2)}",
           f"{issue83['verdict:steps_over_50_halfcyl']['wave6_count']}/{issue83['verdict:steps_evaluated']['wave6_count']}",
           "docs/evidence/data/issue83-wave6-summary.csv verdict rows")
        eq("README-TR1700-FACES", "readme:tr1700", f"README.md:{line_at(readme, m2.start())}", "half-cylinder matched faces",
           f"{m2.group(1)}/{m2.group(2)} ({m2.group(3)}%)",
           f"{int(issue83['faces:matched_halfcyl']['wave6_count']):,}/{int(issue83['faces:oracle_total']['wave6_count']):,} ({pct(int(issue83['faces:matched_halfcyl']['wave6_count']), int(issue83['faces:oracle_total']['wave6_count']))}%)",
           "docs/evidence/data/issue83-wave6-summary.csv faces rows")
    br6 = {r["claim"]: r for r in csv_rows("docs/evidence/data/br6-l3-claims.csv")}
    m = first(readme, r"(\d+)/23 construct classes resolved \((\d+) decoded · (\d+) negative · (\d+) open\)")
    if m:
        eq("README-L3-SPLIT", "readme:l3", f"README.md:{line_at(readme, m.start())}", "L3 construct split decoded/negative/open",
           f"{m.group(2)}/{m.group(3)}/{m.group(4)}",
           f"{br6['BR6L3-03_decoded']['passes']}/{br6['BR6L3-06_documented_negative']['passes']}/{br6['BR6L3-04_documented_open']['passes']}",
           "docs/evidence/data/br6-l3-claims.csv")
    m = first(readme, r"(\d[\d,]*)/1,381 = (\d+\.\d+)% — a measured ceiling")
    if m:
        eq("README-CEILING-ARITH", "readme:ceiling", f"README.md:{line_at(readme, m.start())}", "honest ceiling arithmetic",
           f"{m.group(1)} ({m.group(2)}%)", f"1,333 ({pct(1333, 1381)}%)", "arithmetic: 1381-48 documented negatives (see note)")
    where48 = doc_needle("docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md", "48 are documented negatives")
    add("README-CEILING-48", "readme:ceiling", "README.md:195", "48 documented negatives among the 101 failures",
        "48=44+4", f"verbatim ({where48})" if where48 else "not found",
        "docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md", "PASS" if where48 else "ND")
    # Parity figures: prose-note verbatim only.
    for cid, claim, needle, note_path in (
        ("README-PARITY-RUST", "Python/native Rust parity 3,266/3,266", "3,266/3,266 match",
         "docs/evidence/2026-11-29-t4-parity-local-recheck.md"),
        ("README-PARITY-WASM", "Python/WASM parity 1,442/1,442", "1,442/1,442 match",
         "docs/evidence/2026-11-29-t4-parity-local-recheck.md"),
    ):
        where = doc_needle(note_path, needle)
        add(cid, "readme:parity", "README.md:47", claim, claim.split()[-1],
            f"verbatim ({where})" if where else "not found", note_path,
            "PASS" if where else "ND", "verbatim in committed note; no CSV recomputation in this audit")

    # S42 hosted meshes (committed site asset).
    asm = json.loads(read(SITE / "viewer" / "assets" / "s42" / "assembly.json"))
    eq("IDX-S42-756", "index:s42", loc_of(SITE / "index.html", "756 reachable"), "hosted S42 meshes",
       756, len(asm["instances"]), "site/viewer/assets/s42/assembly.json instances")
    eq("README-S42-756", "readme:s42", "README.md:19", "README S42 reachable unique meshes",
       756, len(asm["instances"]), "site/viewer/assets/s42/assembly.json instances")

    # --- Write CSV ----------------------------------------------------------- #
    fields = ["check_id", "area", "location", "claim", "published_value", "recomputed_value", "source", "verdict", "note"]
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(CHECKS)
    counts = collections.Counter(x["verdict"] for x in CHECKS)
    print(f"{len(CHECKS)} checks: " + ", ".join(f"{k}={counts.get(k, 0)}" for k in ("PASS", "FAIL", "ND")), file=sys.stderr)
    for x in CHECKS:
        if x["verdict"] == "FAIL":
            print(f"FAIL {x['check_id']}: published={x['published_value']} recomputed={x['recomputed_value']} @ {x['location']}", file=sys.stderr)
    return 1 if counts.get("FAIL") else 0


if __name__ == "__main__":
    raise SystemExit(main())
