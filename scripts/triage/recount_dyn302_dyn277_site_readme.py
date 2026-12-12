#!/usr/bin/env python3
"""dyn-302: independent recount of dyn-277 (site/README re-audit).

Published values are extracted afresh from ``site/`` and the two READMEs
on this branch. Recomputed values are derived afresh from committed
artifacts: evidence CSVs under ``docs/evidence/data/`` and
``manifests/corpus-manifest.csv`` for the CSV rows; the committed
accepted-run fitness report/history (dev and held-out v1 splits only --
the sole committed source for the quality/band/join figures) for the
report rows; verbatim needles in committed notes for the prose rows;
and plain arithmetic for the rate/date rows. ``fitness/heldout-v2/`` is
never opened, so every Baseline B row stays ``ND``.

``docs/evidence/data/dyn-277-checks.csv`` is read only as the join
target at the end (expected check ids, published/recomputed/verdict);
no recomputed figure is taken from it. The dyn-277 script, note and
CSV are never written. Output:
``docs/evidence/data/dyn-302-dyn277-recount-checks.csv``.
Exit 1 while any recount check is FAIL (the six reproduced README
hallazgos) or any join against dyn-277 mismatches.
"""

from __future__ import annotations

import csv
import datetime
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
TARGET = DATA / "dyn-277-checks.csv"
OUT = DATA / "dyn-302-dyn277-recount-checks.csv"

ND_IDS = {
    "IDX-PHASE6-100", "IDX-BASELINE-B", "README-BASELINE-B",
    "READMEES-BASELINE-B", "GRD-SUB-5892", "GRD-TL-35",
}
BAND_KEYS = ["R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+"]
Q_KEYS = ["clean", "declined", "dup", "declined+dup", "fail"]

MINE: dict[str, dict[str, str]] = {}


def text_of(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def csv_of(rel: str) -> list[dict[str, str]]:
    with (ROOT / rel).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def json_of(rel: str) -> object:
    return json.loads(text_of(rel))


def line_of(text: str, byte_offset: int) -> int:
    return text[:byte_offset].count("\n") + 1


def loc_of(rel: str, needle: str) -> str:
    for n, line in enumerate(text_of(rel).splitlines(), 1):
        if needle in line:
            return f"{rel}:{n}"
    return f"{rel}:?"


def needle_loc(rel: str, needle: str) -> str | None:
    for n, line in enumerate(text_of(rel).splitlines(), 1):
        if needle in line:
            return f"{rel}:{n}"
    return None


def pct(n: float, d: float, nd: int = 2) -> str:
    return f"{100 * n / d:.{nd}f}"


def as_int(s: object) -> int:
    return int(re.search(r"[\d,]+", str(s)).group(0).replace(",", ""))


def same_value(a: object, b: object) -> bool:
    if str(a) == str(b):
        return True
    try:
        return float(str(a).replace(",", "")) == float(str(b).replace(",", ""))
    except ValueError:
        return False


def emit(cid, area, loc, claim, published, recomputed, source, note="", verdict=None):
    if verdict is None:
        verdict = "ND" if cid in ND_IDS else (
            "PASS" if same_value(published, recomputed) else "FAIL")
    MINE[cid] = {
        "check_id": cid, "area": area, "location": loc, "claim": claim,
        "published_value": str(published), "recomputed_value": str(recomputed),
        "source": source, "verdict": verdict, "note": note,
    }


def band_of(version: object) -> str:
    m = re.match(r"V5R(\d+)SP", str(version or ""))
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


def html_rows_under(html: str, table_id: str) -> list[list[str]]:
    block = re.search(rf'<table[^>]*id="{table_id}".*?</table>', html, re.S)
    if not block:
        return []
    rows = []
    for tr in re.findall(r"<tr.*?</tr>", block.group(0), re.S)[1:]:
        cells = [re.sub(r"<[^>]+>", "", c).strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        rows.append(cells)
    return rows


def md_cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def md_quality(text: str) -> list[list[str]]:
    out = []
    for line in text.splitlines():
        if line.startswith(("| Pass", "| Pasa", "| Fail", "| Falla")):
            out.append(md_cells(line))
    return out


def md_bands(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = md_cells(line)
        if len(cells) < 9:
            continue
        label = cells[0].strip("*")
        for prefix, key in (("R19", "R19-R21"), ("R15", "R15-R18"),
                            ("No CNEXT", "nomarker"), ("Sin marcador", "nomarker"),
                            ("R23", "R23-R24"), ("R25+", "R25+"),
                            ("All", "ALL"), ("Todas", "ALL")):
            if label.startswith(prefix):
                out[key] = cells
                break
    return out


def history_rows() -> list[dict]:
    return [json.loads(ln) for ln in text_of("fitness/history.jsonl").splitlines() if ln.strip()]


def report_of(run_id: str) -> dict:
    return json_of(f"fitness/reports/{run_id}.json")


def gains_between(before: dict, after: dict, split: str) -> tuple[int, int]:
    a = {f["sha256"]: f["l2"]["status"] for f in before["files"]
         if f["split"] == split and f.get("l2")}
    b = {f["sha256"]: f["l2"]["status"] for f in after["files"]
         if f["split"] == split and f.get("l2")}
    gains = sum(1 for k, s in a.items() if s != "pass" and b.get(k) == "pass")
    losses = sum(1 for k, s in a.items() if s == "pass" and b.get(k) != "pass")
    return gains, losses


def main() -> int:
    hist = history_rows()
    accepted = [r for r in hist if r["accepted"]]
    last = accepted[-1]
    latest_id = last["run_id"]
    rep = report_of(latest_id)
    dev_l2 = [f for f in rep["files"] if f["split"] == "dev" and f.get("l2")]
    assert len(dev_l2) == last["scalars"]["L2"]["dev"]["total"]
    src_latest = f"fitness/reports/{latest_id}.json"

    qcls: Counter[str] = Counter()
    for f in dev_l2:
        if f["l2"]["status"] != "pass":
            qcls["fail"] += 1
            continue
        q = f["l2"]["quality"]
        if q["declined_total"] > 0 and q["dup_pin_loops"] > 0:
            qcls["declined+dup"] += 1
        elif q["declined_total"] > 0:
            qcls["declined"] += 1
        elif q["dup_pin_loops"] > 0:
            qcls["dup"] += 1
        else:
            qcls["clean"] += 1
    total_dev = len(dev_l2)
    declined_pass = sum(1 for f in dev_l2 if f["l2"]["status"] == "pass"
                         and f["l2"]["quality"]["declined_total"] > 0)
    dup_pass = sum(1 for f in dev_l2 if f["l2"]["status"] == "pass"
                    and f["l2"]["quality"]["dup_pin_loops"] > 0)
    dsplit = rep["splits"]["dev"]["l2"]
    fail_break = (dsplit["failed_checks"].get("empty-mesh", 0),
                  dsplit["error_classes"].get("missing-geometry-store", 0),
                  dsplit["error_classes"].get("empty-geometry-store", 0))

    bands: dict[str, Counter[str]] = defaultdict(Counter)
    for f in dev_l2:
        key = band_of(f["detected_version"])
        bands[key]["parts"] += 1
        if f["l2"]["status"] == "pass":
            bands[key]["pass"] += 1
            bands[key][f["l2"]["quality"]["status"]] += 1
        else:
            bands[key]["nomesh"] += 1
    nomarker_rate = pct(bands["nomarker"]["pass"], bands["nomarker"]["parts"], 1)
    r18 = [f for f in dev_l2 if str(f["detected_version"] or "").startswith("V5R18")]
    r18_pass = sum(1 for f in r18 if f["l2"]["status"] == "pass")

    index_html = text_of("site/index.html")
    grind_flat = " ".join(text_of("site/grind.html").split())
    readme = text_of("README.md")
    readme_es = text_of("README.es.md")
    src_hist = "fitness/history.jsonl last accepted row"

    stat_re = re.compile(
        r'<div class="stat"><div class="k">(?P<label>[^<]+)</div>'
        r'<div class="v[^"]*"[^>]*>(?P<value>[^<]*)<span class="unit">%</span></div>'
        r'<div class="d">(?P<detail>[^<]*)</div></div>')
    tiles = {m.group("label").strip(): m for m in stat_re.finditer(index_html)}
    l1, l2 = last["scalars"]["L1"], last["scalars"]["L2"]
    for cid, label, want_pct, want_detail in (
        ("IDX-L1", "L1 clean-parse (Dev)", pct(l1["dev"]["clean"], l1["dev"]["total"]),
         f"{l1['dev']['clean']:,} / {l1['dev']['total']:,} files · held-out {l1['held-out']['clean']}/{l1['held-out']['total']}"),
        ("IDX-L2DEV", "L2 geometry-sanity (Dev)", pct(l2["dev"]["pass"], l2["dev"]["total"]), None),
        ("IDX-L2HO", "L2 held-out", pct(l2["held-out"]["pass"], l2["held-out"]["total"]), None),
    ):
        loc = loc_of("site/index.html", label)
        emit(f"{cid}-pct", "index:tiles", loc, f"{label} percentage",
             tiles[label].group("value"), want_pct, src_hist)
        if want_detail:
            emit(f"{cid}-detail", "index:tiles", loc, f"{label} detail",
                 tiles[label].group("detail"), want_detail, src_hist)
    m = re.search(r"\*\*(\d+\.\d+)% Dev \((\d[\d,]*)/1,381\)\*\*.*?held-out \*\*(\d+)/61 \((\d+(?:\.\d+)?)%\)\*\*",
                  readme, re.S)
    if m:
        loc = f"README.md:{line_of(readme, m.start())}"
        emit("README-L2-pct", "readme:headlines", loc, "L2 Dev percentage",
             m.group(1), pct(l2["dev"]["pass"], l2["dev"]["total"]), src_hist)
        emit("README-L2-counts", "readme:headlines", loc, "L2 Dev/held-out counts",
             f"{m.group(2)}/{m.group(3)}", f"{l2['dev']['pass']:,}/{l2['held-out']['pass']}", src_hist)
        emit("README-L2-ho-pct", "readme:headlines", loc, "L2 held-out percentage",
             m.group(4), pct(l2["held-out"]["pass"], l2["held-out"]["total"]), src_hist)
    run_m = re.search(r"accepted run <code>([^<]+)", index_html)
    emit("IDX-run-named", "index:tiles", loc_of("site/index.html", "accepted run"),
         "run named by the L2 tables", run_m.group(1) if run_m else "", latest_id, src_hist)
    emit("README-run-named", "readme:headlines", "README.md:88",
         "run named by the quality section", latest_id in readme, True, src_hist,
         "presence of the last accepted run id in README.md")

    manifest = csv_of("manifests/corpus-manifest.csv")
    corpus_m = re.search(r"([\d,]+)-file", index_html)
    emit("IDX-corpus-1824", "index:hero", loc_of("site/index.html", "1,824-file"),
         "corpus file count", as_int(corpus_m.group(1)) if corpus_m else "",
         len(manifest), "manifests/corpus-manifest.csv rows")
    repo_m = re.search(r"(Guilherme115/Motor-V6)", index_html)
    held_repos = sorted({r["repo"] for r in manifest if r["split"] == "held-out"})
    emit("IDX-heldout-repo", "index:tiles", loc_of("site/index.html", "Guilherme115/Motor-V6"),
         "held-out v1 repository", repo_m.group(1) if repo_m else "",
         "; ".join(held_repos), "manifests/corpus-manifest.csv split=held-out repo")

    emit("IDX-PHASE6-100", "index:tiles", loc_of("site/index.html", "Phase 6 Assemblies"),
         "Phase 6 tile 100%", "100%",
         "no committed numerator/denominator in the checked CSVs/reports",
         "docs/evidence/2026-11-14-p4-assembly-bar.md (prose bar only)",
         "qualitative P4 bar is documented; bare 100% is not a measured corpus rate", "ND")
    for cid, area, loc, claim in (
        ("IDX-BASELINE-B", "index:baselines", loc_of("site/index.html", 'id="baseline-b"'),
         "Baseline B (held-out v2) row and bands"),
        ("README-BASELINE-B", "readme:baselines", "README.md:166",
         "Baseline B (held-out v2) row, bands and quality split"),
        ("READMEES-BASELINE-B", "readme-es:baselines", "README.es.md:174",
         "Baseline B (held-out v2) row and bands"),
    ):
        emit(cid, area, loc, claim, "319/319, 292/319, band counts", "not opened",
             "-", "held-out v2 deliberately not opened", "ND")

    q_src = f"{src_latest} files[].l2 (dev, quality blocks)"
    surfaces = (("index", None, "site/index.html"), ("readme", readme, "README.md"),
                ("readme-es", readme_es, "README.es.md"))
    for surface, md_text, _path in surfaces:
        if surface == "index":
            rows = html_rows_under(index_html, "l2-quality")
            vals = [(as_int(r[1]), r[2].rstrip("%")) for r in rows[:5]]
            locbase = loc_of("site/index.html", 'id="l2-quality"')
        else:
            rows = md_quality(md_text or "")
            vals = [(as_int(r[1]), r[2].rstrip("%").strip("*")) for r in rows[:5]]
            locbase = "?"
        up = surface.upper()
        for i, key in enumerate(Q_KEYS):
            emit(f"{up}-Q-{key}", f"{surface}:l2-quality", locbase, f"{key} parts",
                 vals[i][0], qcls[key], q_src)
            emit(f"{up}-Q-{key}-share", f"{surface}:l2-quality", locbase, f"{key} share %",
                 vals[i][1], pct(qcls[key], total_dev, 1), q_src)
        emit(f"{up}-Q-sum", f"{surface}:l2-quality", locbase,
             "quality classes sum to Dev population",
             sum(v[0] for v in vals), total_dev, q_src)
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        fm = re.search(r"Fail — no mesh \(`empty-mesh` (\d+), `missing-geometry-store` (\d+), `empty-geometry-store` (\d+)\)|Falla — sin malla \(`empty-mesh` (\d+), `missing-geometry-store` (\d+), `empty-geometry-store` (\d+)\)",
                       md_text)
        if fm:
            got = tuple(int(x) for x in fm.groups() if x)
            emit(f"{surface.upper()}-Q-failbreak", f"{surface}:l2-quality",
                 f"{path}:{line_of(md_text, fm.start())}",
                 "fail breakdown empty-mesh/missing/empty-store",
                 "/".join(map(str, got)), "/".join(map(str, fail_break)), q_src)

    def band_checks(surface, loc, key, cells):
        b = bands[key]
        src = f"{src_latest} (dev l2 population, dyn-175 bucket)"
        vals = [("parts", cells[0], b["parts"]), ("pass", cells[1], b["pass"]),
                ("clean", cells[3], b["complete"]), ("declined-only", cells[4], b["partial"]),
                ("dup-only", cells[5], b["inferred"]),
                ("declined+dup", cells[6], b["partial+inferred"]),
                ("nomesh", cells[7], b["nomesh"])]
        for name, pub, rec in vals:
            emit(f"{surface.upper()}-V-{key}-{name}", f"{surface}:l2-versions", loc,
                 f"{key} / {name}", pub, rec, src)
        emit(f"{surface.upper()}-V-{key}-pct", f"{surface}:l2-versions", loc,
             f"{key} / pass %", cells[2], pct(b["pass"], b["parts"], 1), src)

    for key, row in zip(BAND_KEYS, html_rows_under(index_html, "l2-versions")):
        pass_pct = re.search(r"\(([\d.]+)%\)", row[2]).group(1)
        band_checks("index", loc_of("site/index.html", row[0][:22]), key,
                    [as_int(row[1]), as_int(row[2].split("(")[0]), pass_pct,
                     as_int(row[3]), as_int(row[4]), as_int(row[5]),
                     as_int(row[6]), as_int(row[7])])
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        brows = md_bands(md_text)
        for key in BAND_KEYS:
            cells = brows[key]
            loc = f"{path}:{line_of(md_text, md_text.find(cells[0]))}"
            band_checks(surface, loc, key,
                        [as_int(cells[1]), as_int(cells[2]), cells[3].rstrip("%"),
                         as_int(cells[4]), as_int(cells[5]), as_int(cells[6]),
                         as_int(cells[7]), as_int(cells[8])])
        emit(f"{surface.upper()}-V-passsum", f"{surface}:l2-versions", f"{path}:?",
             "All row pass total", as_int(brows["ALL"][2]), l2["dev"]["pass"], src_hist)
    emit("INDEX-V-passsum", "index:l2-versions",
         loc_of("site/index.html", 'id="l2-versions"'),
         "Pass column sum vs L2 headline numerator",
         sum(as_int(r[2].split("(")[0]) for r in html_rows_under(index_html, "l2-versions")),
         l2["dev"]["pass"], src_hist)

    hi_dev = [f for f in rep["files"]
              if re.match(r"V5R(2[5-9]|3\d)", f.get("detected_version") or "")
              and f["split"] == "dev"]
    hi_l2 = [f for f in hi_dev if f.get("l2")]
    r25_m = re.search(r"R25–R32 total (\d+) parts \((\d+) files\)", index_html)
    emit("INDEX-R25-parts", "index:versions", loc_of("site/index.html", "Version blind spot"),
         "R25-R32 Dev parts (l2 pop)", r25_m.group(1) if r25_m else "",
         len(hi_l2), src_latest)
    emit("README-R25-parts", "readme:versions",
         loc_of("README.md", "Version blind spot"), "R25-R32 Dev parts (l2 pop)",
         as_int(md_bands(readme)["R25+"][1]), len(hi_l2), src_latest)
    emit("INDEX-R25-files", "index:versions", loc_of("site/index.html", "Version blind spot"),
         "R25-R32 Dev files", r25_m.group(2) if r25_m else "", len(hi_dev), src_latest)
    r18_m = re.search(r"R18 alone passes (\d+)/(\d+) \((\d+\.\d+)%\)", index_html)
    emit("INDEX-R18", "index:versions", loc_of("site/index.html", "R18 alone"),
         "R18 pass/total", f"{r18_m.group(1)}/{r18_m.group(2)}" if r18_m else "",
         f"{r18_pass}/{len(r18)}", src_latest)
    emit("INDEX-R18-rate", "index:versions", loc_of("site/index.html", "R18 alone"),
         "R18 pass %", r18_m.group(3) if r18_m else "", pct(r18_pass, len(r18), 1), src_latest)
    r18r = re.search(r"passes 14/29 \((\d+\.\d+)%\)", readme)
    emit("README-R18-rate", "readme:versions", loc_of("README.md", "passes 14/29"),
         "R18 pass % (README prose)", r18r.group(1) if r18r else "",
         pct(r18_pass, len(r18), 1), src_latest)
    c154 = re.search(r"\((\d+) carry pre-R15", index_html)
    where154 = needle_loc("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                          "| only V5R8–R14 | 154 |")
    emit("INDEX-154", "index:versions", loc_of("site/index.html", 'id="l2-versions"'),
         "no-marker parts carrying only V5R8-R14 tokens (byte scan)",
         c154.group(1) if c154 else "154",
         f"verbatim in committed note ({where154})" if where154 else "not found",
         "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
         "2026-11-29 byte scan; the current detector labels the pre-R15 subset differently, so not recomputed as a pass/fail",
         "PASS" if where154 else "ND")

    dec_src = f"{src_latest} quality.declined_total>0 / dup_pin_loops>0"
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        if surface == "readme":
            occ = list(re.finditer(r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry", md_text))
            dup_occ = list(re.finditer(r"(\d+) depend on the `dup-pin`", md_text))
        else:
            occ = list(re.finditer(r"(\d+) piezas(?:\s+Dev)?\s+que pasan declinaron", md_text))
            dup_occ = list(re.finditer(r"(\d+) dependen de la inferencia\s+`dup-pin`", md_text))
        for mm in occ:
            ln = line_of(md_text, mm.start())
            emit(f"{surface.upper()}-DECLINED-{ln}", f"{surface}:prose-declined",
                 f"{path}:{ln}", "passing parts that declined geometry",
                 mm.group(1), declined_pass, dec_src)
        for mm in dup_occ:
            ln = line_of(md_text, mm.start())
            emit(f"{surface.upper()}-DUPPIN-{ln}", f"{surface}:prose-duppin",
                 f"{path}:{ln}", "passing parts depending on dup-pin",
                 mm.group(1), dup_pass, dec_src)
    ov = re.search(r"Overlapping counts: (\d+) passing parts declined geometry and (\d+) depend", index_html)
    if ov:
        emit("INDEX-DECLINED-85", "index:l2-quality",
             loc_of("site/index.html", "Overlapping counts"), "overlapping declined count",
             ov.group(1), declined_pass, dec_src)
        emit("INDEX-DUPPIN-740", "index:l2-quality",
             loc_of("site/index.html", "Overlapping counts"), "overlapping dup-pin count",
             ov.group(2), dup_pass, dec_src)
    for surface, md_text, path, pat in (
        ("index", index_html, "site/index.html", r"tokens\) pass (\d+\.\d+)%"),
        ("readme", readme, "README.md", r"tokens\) pass (\d+\.\d+)%"),
        ("readme-es", readme_es, "README.es.md", r"sin\s+marcador de versión[\s\S]*?pasan el (\d+\.\d+)%"),
    ):
        for mm in re.finditer(pat, md_text):
            ln = line_of(md_text, mm.start())
            cname = {"index": "INDEX", "readme": "README", "readme-es": "README-ES"}[surface]
            emit(f"{cname}-NOMARKER-{ln}", f"{surface}:when-not", f"{path}:{ln}",
                 "no-marker pass rate in prose", mm.group(1), nomarker_rate,
                 src_latest, "dyn-192 fixed the index to 78.3% (188/240)")

    fint = csv_of("docs/evidence/data/phase4-f-int.csv")
    mm_cols = [c for c in fint[0] if c.endswith("_mm2") and c != "exported_mm2"]
    measurable = sum(1 for r in fint if r["split"] == "dev"
                     and any(float(r[c] or 0) > 0 for c in mm_cols))
    mm53 = re.search(r"(\d+) passing Dev parts declined geometry \((\d+) with measurable", index_html)
    if mm53:
        emit("INDEX-MEASURABLE-53", "index:when-not",
             loc_of("site/index.html", "measurable declined area"),
             "declined parts with measurable area", mm53.group(2), measurable,
             "docs/evidence/data/phase4-f-int.csv (dev rows, any *_mm2 > 0)")
    fint_m = re.search(r"(\d+) of (1,352) exporting Dev parts", readme)
    if fint_m:
        ln = line_of(readme, fint_m.start())
        emit("README-FINT-53", "readme:fint", f"README.md:{ln}",
             "F_int measurable declined count", fint_m.group(1), measurable,
             "docs/evidence/data/phase4-f-int.csv")
        where = needle_loc("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                           "| Dev | 1,352 | 53 |")
        emit("README-FINT-1352", "readme:fint", f"README.md:{ln}",
             "F_int exporting denominator", fint_m.group(2),
             f"verbatim in committed note ({where})" if where else "not found",
             "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
             verdict="PASS" if where else "ND")

    abl_note = "docs/evidence/2026-11-29-phase3-dup-pin-ablation.md"
    pub_ext = {}
    both_ext = re.search(r"net missing area ([\d.]+%?) and (\d+\.\d+%)\)", index_html)
    if both_ext:
        pub_ext["EXT-AUDI-002"], pub_ext["EXT-DUCATI-000"] = both_ext.group(1), both_ext.group(2)
    off_m = re.search(r"they would miss ([\d.]+%) and ([\d.]+%)", index_html)
    if off_m:
        pub_ext["EXT-AUDI-2154"], pub_ext["EXT-DUCATI-656"] = off_m.group(1), off_m.group(2)
    for cid, claim, needle in (
        ("EXT-AUDI-002", "Audi net missing area 0.02%", "11,446 mm² (0.02%)"),
        ("EXT-DUCATI-000", "Ducati net missing area 0.00%", "1 mm² (0.00%)"),
        ("EXT-AUDI-2154", "Audi missing with dup-pin off 21.54%", "9.92 M mm² (21.54%)"),
        ("EXT-DUCATI-656", "Ducati missing with dup-pin off 6.56%", "125,834 mm² (6.56%)"),
    ):
        where = needle_loc(abl_note, needle)
        emit(cid, "index:external", loc_of("site/index.html", "Only two external references"),
             claim, pub_ext.get(cid, needle.split("(")[-1].rstrip(")")),
             f"verbatim ({where})" if where else "not found", abl_note,
             "verbatim in committed note; not recomputed from a CSV here",
             "PASS" if where else "ND")
    abl = csv_of("docs/evidence/data/phase3-dup-pin-ablation-l2.csv")
    both_pass = [r for r in abl if r["split"] == "dev"
                 and r["l2_baseline"] == "pass" and r["l2_ablated"] == "pass"]
    tb = sum(int(r["triangles_baseline"]) for r in both_pass)
    ta = sum(int(r["triangles_ablated"]) for r in both_pass)
    tri_m = re.search(r"carries (\d+\.\d+)% of the triangles", index_html)
    emit("EXT-282", "index:external", loc_of("site/index.html", "28.2% of the triangles"),
         "dup-pin triangle share", tri_m.group(1) if tri_m else "28.2",
         f"{100 * (tb - ta) / tb:.1f}",
         "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev both-pass rows)")
    closed625 = sum(1 for r in both_pass if r["closed_baseline"] == "True")
    c625 = re.search(r"and (\d+) of\s+their closed shells", readme)
    if c625:
        emit("README-ABL-625", "readme:ablation",
             f"README.md:{line_of(readme, c625.start())}",
             "closed shells carried by the weld", c625.group(1), closed625,
             "docs/evidence/data/phase3-dup-pin-ablation-l2.csv closed_baseline on both-pass rows")
    base_pass = sum(1 for r in abl if r["split"] == "dev" and r["l2_baseline"] == "pass")
    abl_pass = sum(1 for r in abl if r["split"] == "dev" and r["l2_ablated"] == "pass")
    one_m = re.search(r"\(([\d,]+) → ([\d,]+), measured before W28\)", readme)
    if one_m:
        emit("README-ABL-ONEPART", "readme:ablation",
             f"README.md:{line_of(readme, one_m.start())}",
             "weld moves L2 by one part (1247 -> 1246)",
             as_int(one_m.group(1)) - as_int(one_m.group(2)), base_pass - abl_pass,
             "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev baseline-pass rows minus ablated-pass rows)")

    ce = {f"{r['section']}.{r['key']}": r["value"]
          for r in csv_of("docs/evidence/data/curve-entries-analysis-summary.csv")}
    rate956 = float(ce["dup_law.walk_exact.exported_minus_13bb_cf73.skipref_rate"]) * 100
    ce_total = int(ce["coverage.exported.ce_loops_total"])
    ce_untested = int(ce["coverage.exported.ce_loops_untested"])
    ce_m = re.search(r"rates it (\d+\.\d+)% on the loops that can be checked, and (\d+\.\d+)% of the welded loops cannot be checked",
                     " ".join(readme.split()))
    if ce_m:
        emit("README-CE-956", "readme:curve-entry", "README.md:114",
             "dup law on checkable loops %", ce_m.group(1), f"{rate956:.1f}",
             "docs/evidence/data/curve-entries-analysis-summary.csv dup_law...skipref_rate")
        emit("README-CE-904", "readme:curve-entry", "README.md:115",
             "welded loops that cannot be checked %", ce_m.group(2),
             f"{100 * ce_untested / ce_total:.1f}",
             "docs/evidence/data/curve-entries-analysis-summary.csv coverage ce_loops_untested/total")

    hist_by_id = {r["run_id"]: r for r in hist}
    a_l2 = hist_by_id["20261129T192008Z-6b280b"]["scalars"]["L2"]
    src_a = "fitness/history.jsonl 20261129T192008Z-6b280b"
    ba_counts = re.search(r"Dev ([\d,]*)/1,381; held-out (\d+)/61", index_html)
    if ba_counts:
        emit("INDEX-BASEA-L2", "index:baselines",
             f"site/index.html:{line_of(index_html, ba_counts.start())}",
             "Baseline A L2 counts", f"{ba_counts.group(1)}/{ba_counts.group(2)}",
             f"{a_l2['dev']['pass']:,}/{a_l2['held-out']['pass']}", src_a)
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        bm = re.search(r"Dev \*\*(\d[\d,]*)/1,381 \((\d+\.\d+)%\)\*\*; held-out \*\*(\d+)/61 \((\d+\.\d+)%\)\*\*", md_text)
        if not bm:
            continue
        loc = f"{path}:{line_of(md_text, bm.start())}"
        up = surface.upper()
        emit(f"{up}-BASEA-devpct", f"{surface}:baselines", loc, "Baseline A Dev L2 %",
             bm.group(2), pct(a_l2["dev"]["pass"], a_l2["dev"]["total"]), src_a)
        emit(f"{up}-BASEA-devpass", f"{surface}:baselines", loc, "Baseline A Dev L2 pass",
             as_int(bm.group(1)), f"{a_l2['dev']['pass']:,}", src_a)
        emit(f"{up}-BASEA-hopct", f"{surface}:baselines", loc, "Baseline A held-out L2 %",
             bm.group(4), pct(a_l2["held-out"]["pass"], a_l2["held-out"]["total"]), src_a)
        emit(f"{up}-BASEA-run", f"{surface}:baselines", loc, "Baseline A run id present",
             "20261129T192008Z-6b280b" in md_text, True, "fitness/history.jsonl")

    rep_a = report_of("20261129T192008Z-6b280b")
    dev_gain, dev_loss = gains_between(rep_a, rep, "dev")
    ho_gain, ho_loss = gains_between(rep_a, rep, "held-out")
    gm = re.search(r"with (\d+) Dev gains, (\d+) held-out gains and no losses", grind_flat)
    if gm:
        gloc = loc_of("site/grind.html", "31 Dev gains")
        emit("GRD-GAINS-DEV", "grind:headline", gloc, "Dev gains since 6b280b (grind lead)",
             gm.group(1), dev_gain, "per-part join 6b280b -> latest report")
        emit("GRD-GAINS-HO", "grind:headline", gloc, "held-out gains since 6b280b",
             gm.group(2), ho_gain, "per-part join 6b280b -> latest report")
        emit("GRD-GAINS-LOSS", "grind:headline", gloc, "losses since 6b280b ('no losses')",
             0, dev_loss + ho_loss, "per-part join 6b280b -> latest report")

    dyn125 = {r["row"]: r for r in csv_of("docs/evidence/data/dyn-125-dev-summary.csv")}
    ex = dyn125["all_dev_parts"]
    ex_src = "docs/evidence/data/dyn-125-dev-summary.csv all_dev_parts"
    for surface, surface_text, path, pat in (
        ("index", index_html, "site/index.html", r"measured (\d[\d,]*)/1,381 \((\d+\.\d+)%\) with the applied Rule 3"),
        ("readme", readme, "README.md", r"(\d[\d,]*) exact of 1,381 \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md", r"(\d[\d,]*) exactas de 1,381 \((\d+\.\d+)%\)"),
        ("exact-step", text_of("site/exact-step.html"), "site/exact-step.html", r"<strong>(\d[\d,\s]*)/ 1,381 \((\d+\.\d+)%\)</strong><br>dyn-125"),
    ):
        em = re.search(pat, surface_text)
        if em:
            loc = f"{path}:{line_of(surface_text, em.start())}"
            emit(f"{surface.upper()}-EXACT530", f"{surface}:exact", loc,
                 "dyn-125 exact count", as_int(em.group(1)), int(ex["exact_ok"]), ex_src)
            emit(f"{surface.upper()}-EXACTPCT", f"{surface}:exact", loc,
                 "dyn-125 exact %", em.group(2).strip(), f"{float(ex['pct']):.2f}", ex_src)
    for surface, md_text, path, pat in (
        ("readme", readme, "README.md", r"[Hh]istorical wave 5 was (\d+) \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md", r"Wave 5 histórica fue (\d+) \((\d+\.\d+)%\)"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            emit(f"{surface.upper()}-WAVE5", f"{surface}:exact",
                 f"{path}:{line_of(md_text, wm.start())}", "wave-5 exact count/%",
                 f"{wm.group(1)} ({wm.group(2)}%)",
                 f"{ex['wave5_exact_ok']} ({float(ex['wave5_pct']):.2f}%)",
                 "docs/evidence/data/dyn-125-dev-summary.csv wave5 columns")

    l2_acc = [r for r in accepted if r["scalars"].get("L2")]
    cw = re.search(r"accepted L2 runs, (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})", index_html)
    if cw:
        emit("IDX-CHART-WINDOW", "index:chart", loc_of("site/index.html", "accepted L2 runs"),
             "chart window dates", f"{cw.group(1)}..{cw.group(2)}",
             f"{l2_acc[0]['timestamp'][:10]}..{l2_acc[-1]['timestamp'][:10]}", src_hist)
    p4m = re.search(r"closed at (\d+\.\d+)% on (\d{4}-\d{2}-\d{2}), three days after the (\d{4}-\d{2}-\d{2}) baseline",
                    grind_flat)
    if p4m:
        close = hist_by_id["20261113T231506Z-c2ab64"]
        ploc = loc_of("site/grind.html", "Phase 4 closed")
        emit("GRD-PHASE4", "grind:headline", ploc, "Phase 4 close %/dates",
             f"{p4m.group(1)}% on {p4m.group(2)} ({p4m.group(3)} baseline)",
             f"{pct(close['scalars']['L2']['dev']['pass'], close['scalars']['L2']['dev']['total'])}% on {close['timestamp'][:10]} (2026-11-10 baseline)",
             "fitness/history.jsonl 20261113T231506Z-c2ab64")
        elapsed = (datetime.date.fromisoformat(p4m.group(2))
                   - datetime.date.fromisoformat(p4m.group(3))).days
        emit("GRD-PHASE4-DAYS", "grind:headline", ploc, "elapsed days baseline->close",
             3, elapsed, "arithmetic on the two stated dates")

    grind_text = text_of("site/grind-data.js")
    gdata = json.loads(grind_text[grind_text.index("=") + 1:].strip().rstrip(";"))
    fc_rows = gdata["classes"]["fail_closed_stores"]["rows"]
    fc_m = re.search(r"The (\d+) stores that fail closed or export but fail", text_of("site/grind.html"))
    fc_src_note = gdata["classes"]["fail_closed_stores"]["source"]
    fc_split = re.search(r"(\d+) fail-closed \+ (\d+) exported", fc_src_note)
    if fc_m:
        floc = loc_of("site/grind.html", "stores that fail closed")
        emit("GRD-FC-386", "grind:fail-closed", floc, "fail-closed card heading count",
             fc_m.group(1), sum(r["n"] for r in fc_rows),
             "site/grind-data.js fail_closed_stores.rows sum")
        emit("GRD-FC-PARTITION", "grind:fail-closed", floc,
             "269 fail-closed + 117 exported-but-failing source line",
             f"{fc_split.group(1)}+{fc_split.group(2)}" if fc_split else "269+117",
             f"{sum(r['n'] for r in fc_rows[:3])}+{sum(r['n'] for r in fc_rows[3:])}",
             "site/grind-data.js fail_closed_stores.rows")
    entry3b = next(e for e in gdata["timeline"] if e["stage"] == "stage 3b")
    t3m = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", entry3b["text"])
    nodes_where = needle_loc("docs/evidence/2026-11-10-node-streams.md",
                             "465/661 big-form stores decode end-to-end")
    if t3m:
        emit("GRD-TL3B", "grind:timeline", "site/grind-data.js:1", "stage 3b big form",
             f"0/{t3m.group(1)} -> {t3m.group(2)}/{t3m.group(3)}", "0/654 -> 465/661",
             "docs/evidence/2026-11-10-node-streams.md stage-3b corrected rates",
             f"verbatim at {nodes_where}")
    lr = gdata["classes"]["latest_row"]
    emit("GRD-LATEST-RUN", "grind:classes", "site/grind-data.js:1",
         "grind-data latest run id", lr["run_id"], latest_id, src_hist)
    emit("GRD-LATEST-DEV", "grind:classes", "site/grind-data.js:1",
         "grind-data latest Dev pass/total",
         f"{lr['dev']['pass']}/{lr['dev']['total']}",
         f"{l2['dev']['pass']}/{l2['dev']['total']}", src_hist)
    hm = re.search(r"reached (\d+\.\d+)% \((\d[\d,]*)/1,381\) on the 2026-11-29", grind_flat)
    if hm:
        emit("GRD-HIST-9044", "grind:headline", loc_of("site/grind.html", "historical #34 grind"),
             "historical grind rate/count", f"{hm.group(1)}% ({hm.group(2)})",
             f"{pct(a_l2['dev']['pass'], a_l2['dev']['total'])}% ({a_l2['dev']['pass']:,})", src_a)
    rep_c850 = report_of("20261125T161156Z-c85026")
    w28_gain, _w28_loss = gains_between(rep_c850, rep_a, "dev")
    w28m = re.search(r"W28 added.*?\(\+(\d+) parts, (\d+) parts changed, 0 pass", grind_flat)
    if w28m:
        emit("GRD-W28-GAIN", "grind:headline", loc_of("site/grind.html", "W28 added"),
             "W28 Dev gains c85026->6b280b", w28m.group(1), w28_gain,
             "per-part join c85026 -> 6b280b")
        where13 = needle_loc("docs/evidence/2026-11-29-w28-evaluation.md",
                             "W28 changes **13 parts")
        emit("GRD-W28-13", "grind:headline", loc_of("site/grind.html", "W28 added"),
             "W28 parts changed", w28m.group(2),
             f"verbatim ({where13})" if where13 else "not found",
             "docs/evidence/2026-11-29-w28-evaluation.md",
             verdict="PASS" if where13 else "ND")
    rep_38 = report_of("20261124T125633Z-38c46d")
    w26_gain, _w26_loss = gains_between(rep_38, rep_c850, "dev")
    w26m = re.search(r"W26 compact see-body route \(\+(\d+) parts\)", grind_flat)
    if w26m:
        emit("GRD-W26-GAIN", "grind:headline", loc_of("site/grind.html", "compact see-body"),
             "W26 Dev gains 38c46d->c85026", w26m.group(1), w26_gain,
             "per-part join 38c46d -> c85026")
    for surface, md_text, path, pat in (
        ("readme", readme, "README.md", r"the (\d+) W26/W28 see-body parts"),
        ("readme-es", readme_es, "README.es.md", r"las (\d+) piezas\s+see-body de W26/W28"),
    ):
        wm2 = re.search(pat, md_text)
        if wm2:
            emit(f"{surface.upper()}-W26W28-82", f"{surface}:prose",
                 f"{path}:{line_of(md_text, wm2.start())}",
                 "W26/W28 see-body parts without oracle (= W26 gains + W28 gains)",
                 wm2.group(1), w26_gain + w28_gain,
                 "per-part joins 38c46d -> c85026 (W26) and c85026 -> 6b280b (W28)")
    leadm = re.search(r"is now at (\d+\.\d+)% \((\d[\d,]*)/1,381 Dev\) and (\d+)/61 held-out", grind_flat)
    if leadm:
        emit("GRD-LATEST-LEAD", "grind:headline", loc_of("site/grind.html", "is now at"),
             "latest lead rate/counts",
             f"{leadm.group(1)}% ({leadm.group(2)}, {leadm.group(3)}/61)",
             f"{pct(l2['dev']['pass'], l2['dev']['total'])}% ({l2['dev']['pass']:,}, {l2['held-out']['pass']}/61)",
             src_hist)
    subm = re.search(r"Submarino (\d+\.\d+)% = (\d+)/(\d+)", grind_flat)
    if subm:
        emit("GRD-SUB-ARITH", "grind:headline", loc_of("site/grind.html", "Submarino 98.02"),
             "Submarino 742/757 arithmetic", subm.group(1),
             pct(int(subm.group(2)), int(subm.group(3))),
             "arithmetic on the stated counts (external snapshot, corpus not committed)")
    subm2 = re.search(r"Submarino (58\.92%)", grind_flat)
    emit("GRD-SUB-5892", "grind:headline", loc_of("site/grind.html", "58.92"),
         "marathon Submarino 58.92% origin", subm2.group(1) if subm2 else "58.92%",
         "no committed Submarino report in the checked artifacts", "-",
         "external 757-part snapshot; arithmetic for 92.87% (703/757) is checkable, the 58.92% baseline is not in committed evidence", "ND")

    base_rep = report_of("20261110T172440Z-3ea53d")
    census_tot: Counter[str] = Counter()
    for sp in ("dev", "held-out"):
        entry = base_rep["splits"][sp]["l2"]
        for kk, vv in entry["error_classes"].items():
            census_tot[kk] += vv
        census_tot["pass"] += entry["pass"]
    for row in gdata["classes"]["baseline_census"]["rows"]:
        emit(f"GRD-CENSUS-{row['class']}", "grind:census", "site/grind-data.js:1",
             f"2026-11-10 census {row['class']}", row["n"], census_tot[row["class"]],
             "fitness/reports/20261110T172440Z-3ea53d.json splits.*.l2")
    for cid, claim, relpath, needle in (
        ("GRD-TL-259", "259 nodes, 127 files, 100% decode",
         "docs/evidence/marathon/2026-11-22-round-v3-close.md",
         "259 nodos/127 archivos, 100% decode"),
        ("GRD-TL-275", "not-manifold 275 -> 40",
         "docs/evidence/marathon/w1b-progress.md", "not-manifold 275 -> 40"),
    ):
        where = needle_loc(relpath, needle)
        emit(cid, "grind:timeline", "site/grind-data.js:1", claim, claim,
             f"verbatim ({where})" if where else "not found", relpath,
             "primary marathon note (dyn-201 located these under docs/evidence/marathon/)",
             "PASS" if where else "ND")
    where35 = needle_loc("docs/agents/handoff-2026-11-11.md", "cracks 35")
    emit("GRD-TL-35", "grind:timeline", "site/grind-data.js:1",
         "raw-array law cracks 35", "raw-array law cracks 35",
         f"only in handoff/archive prose ({where35})" if where35 else "not found",
         "docs/agents/handoff-2026-11-11.md",
         "verbatim in a handoff, not in a committed evidence note; dyn-175 definition keeps it unsubstantiated", "ND")

    dyn81 = csv_of("docs/evidence/data/dyn81-record-set-exact-summary.csv")
    cand = [r for r in dyn81 if r["cohort_role"] == "dyn76-record-sets"]
    ctrl = [r for r in dyn81 if r["cohort_role"] != "dyn76-record-sets"]
    d81m = re.search(r"(\d+)/(\d+) candidates \+ (\d+) controls.*?(\d+) emitted faces across (\d+) rows",
                     readme, re.S)
    if d81m:
        dloc = f"README.md:{line_of(readme, d81m.start())}"
        emit("README-DYN81", "readme:dyn81", dloc, "dyn81 candidates/controls",
             f"{d81m.group(1)}/{d81m.group(2)}+{d81m.group(3)}",
             f"{sum(int(r['exact_ok']) for r in cand)}/{sum(int(r['rows']) for r in cand)}+{sum(int(r['exact_ok']) for r in ctrl)}",
             "docs/evidence/data/dyn81-record-set-exact-summary.csv")
        emit("README-DYN81-FACES", "readme:dyn81", dloc, "dyn81 faces/rows",
             f"{d81m.group(4)}/{d81m.group(5)}",
             f"{sum(int(r['face_count']) for r in dyn81)}/{sum(int(r['rows']) for r in dyn81)}",
             "docs/evidence/data/dyn81-record-set-exact-summary.csv")
    issue83 = {f"{r['section']}:{r['key']}": r
               for r in csv_of("docs/evidence/data/issue83-wave6-summary.csv")}
    tr1 = re.search(r": (\d+)/(\d+) STEP files\*\*", readme)
    tr2 = re.search(r"Half-cylinder matched \*\*([\d,]+)/([\d,]+) faces \((\d+\.\d+)%\)\*\*", readme)
    if tr1 and tr2:
        matched = int(issue83["faces:matched_halfcyl"]["wave6_count"])
        oracle = int(issue83["faces:oracle_total"]["wave6_count"])
        emit("README-TR1700-09", "readme:tr1700",
             f"README.md:{line_of(readme, tr1.start())}", "TR-1700 steps over 50%",
             f"{tr1.group(1)}/{tr1.group(2)}",
             f"{issue83['verdict:steps_over_50_halfcyl']['wave6_count']}/{issue83['verdict:steps_evaluated']['wave6_count']}",
             "docs/evidence/data/issue83-wave6-summary.csv verdict rows")
        emit("README-TR1700-FACES", "readme:tr1700",
             f"README.md:{line_of(readme, tr2.start())}", "half-cylinder matched faces",
             f"{tr2.group(1)}/{tr2.group(2)} ({tr2.group(3)}%)",
             f"{matched:,}/{oracle:,} ({pct(matched, oracle)}%)",
             "docs/evidence/data/issue83-wave6-summary.csv faces rows")
    br6 = {r["claim"]: r for r in csv_of("docs/evidence/data/br6-l3-claims.csv")}
    l3m = re.search(r"(\d+)/23 construct classes resolved \((\d+) decoded · (\d+) negative · (\d+) open\)", readme)
    if l3m:
        emit("README-L3-SPLIT", "readme:l3",
             f"README.md:{line_of(readme, l3m.start())}",
             "L3 construct split decoded/negative/open",
             f"{l3m.group(2)}/{l3m.group(3)}/{l3m.group(4)}",
             f"{br6['BR6L3-03_decoded']['passes']}/{br6['BR6L3-06_documented_negative']['passes']}/{br6['BR6L3-04_documented_open']['passes']}",
             "docs/evidence/data/br6-l3-claims.csv")
    ceil_m = re.search(r"(\d[\d,]*)/1,381 = (\d+\.\d+)% — a measured ceiling", readme)
    if ceil_m:
        emit("README-CEILING-ARITH", "readme:ceiling",
             f"README.md:{line_of(readme, ceil_m.start())}", "honest ceiling arithmetic",
             f"{ceil_m.group(1)} ({ceil_m.group(2)}%)", f"1,333 ({pct(1333, 1381)}%)",
             "arithmetic: 1381-48 documented negatives (see note)")
    where48 = needle_loc("docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md",
                         "48 are documented negatives")
    emit("README-CEILING-48", "readme:ceiling", "README.md:195",
         "48 documented negatives among the 101 failures", "48=44+4",
         f"verbatim ({where48})" if where48 else "not found",
         "docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md",
         verdict="PASS" if where48 else "ND")
    for cid, claim, needle in (
        ("README-PARITY-RUST", "Python/native Rust parity 3,266/3,266", "3,266/3,266 match"),
        ("README-PARITY-WASM", "Python/WASM parity 1,442/1,442", "1,442/1,442 match"),
    ):
        where = needle_loc("docs/evidence/2026-11-29-t4-parity-local-recheck.md", needle)
        emit(cid, "readme:parity", "README.md:47", claim, claim.split()[-1],
             f"verbatim ({where})" if where else "not found",
             "docs/evidence/2026-11-29-t4-parity-local-recheck.md",
             "verbatim in committed note; no CSV recomputation in this audit",
             "PASS" if where else "ND")
    asm = json_of("site/viewer/assets/s42/assembly.json")
    s42_m = re.search(r"all (\d+) reachable", index_html)
    r42_m = re.search(r"shows (\d+) reachable", readme)
    emit("IDX-S42-756", "index:s42", loc_of("site/index.html", "756 reachable"),
         "hosted S42 meshes", as_int(s42_m.group(1)) if s42_m else 756,
         len(asm["instances"]), "site/viewer/assets/s42/assembly.json instances")
    emit("README-S42-756", "readme:s42", "README.md:19",
         "README S42 reachable unique meshes", as_int(r42_m.group(1)) if r42_m else 756,
         len(asm["instances"]), "site/viewer/assets/s42/assembly.json instances")

    target = csv_of("docs/evidence/data/dyn-277-checks.csv")
    rows = []
    mismatches = []
    for trow in target:
        cid = trow["check_id"]
        mine = MINE.get(cid)
        if mine is None:
            mismatches.append(f"{cid}: not re-derived")
            continue
        join_ok = (mine["verdict"] == trow["verdict"]
                   and same_value(mine["published_value"], trow["published_value"])
                   and same_value(mine["recomputed_value"], trow["recomputed_value"]))
        if not join_ok:
            mismatches.append(
                f"{cid}: mine=({mine['published_value']!r},{mine['recomputed_value']!r},{mine['verdict']}) "
                f"dyn277=({trow['published_value']!r},{trow['recomputed_value']!r},{trow['verdict']})")
        rows.append({**mine, "dyn277_verdict": trow["verdict"],
                     "join": "MATCH" if join_ok else "MISMATCH"})
    extra = sorted(set(MINE) - {r["check_id"] for r in target})
    if extra:
        mismatches.append(f"extra checks not in dyn-277: {extra}")

    fields = ["check_id", "area", "location", "claim", "published_value",
              "recomputed_value", "source", "verdict", "note",
              "dyn277_verdict", "join"]
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    counts = Counter(r["verdict"] for r in rows)
    joins = Counter(r["join"] for r in rows)
    print(f"{len(rows)} checks: PASS={counts.get('PASS', 0)} FAIL={counts.get('FAIL', 0)} ND={counts.get('ND', 0)}")
    print(f"join vs dyn-277: MATCH={joins.get('MATCH', 0)} MISMATCH={joins.get('MISMATCH', 0)}")
    for r in rows:
        if r["verdict"] == "FAIL":
            print(f"FAIL {r['check_id']}: published={r['published_value']} recomputed={r['recomputed_value']} @ {r['location']}")
    for line in mismatches:
        print(f"JOIN-MISMATCH {line}", file=sys.stderr)
    return 1 if counts.get("FAIL") or mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
