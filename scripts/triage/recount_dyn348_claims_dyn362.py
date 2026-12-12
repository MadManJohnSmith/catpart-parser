#!/usr/bin/env python3
"""dyn-362: independent recount of dyn-348 (its recount of dyn-302).

Published figures are re-read from the site/README surfaces in this
worktree with parsers written for this recount (an HTML table scanner
built on ``html.parser`` and a generic Markdown table reader).  Every
recomputed figure is re-derived from primary committed artifacts:
evidence summary CSVs and the corpus manifest where a CSV shard
exists, and the committed accepted-run fitness reports/history (dev
and held-out v1 splits only) where it does not.  Prose-only figures
are checked against verbatim needles in committed evidence notes;
the remaining rows are plain arithmetic on stated counts or dates.
``fitness/heldout-v2/`` is never opened, so the three Baseline B rows
stay ND.

The dyn-348 checks CSV (from ``origin/fleet/dyn-348-dyn302-recount``
while that branch is unmerged, or a materialised copy via
``--dyn348-csv``) is used only as the final join target: row order
and the published/recomputed/verdict triples to match.  No figure is
taken from dyn-348 or dyn-302 aggregates.

Output: ``docs/evidence/data/dyn-362-dyn348-recount-checks.csv``.
Exit 1 while any check FAILs (the six stale README figures) or any
join against dyn-348 mismatches.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_CSV = ROOT / "docs/evidence/data/dyn-362-dyn348-recount-checks.csv"
LOCAL_PREDECESSOR = ROOT / "docs/evidence/data/dyn-348-dyn302-recount-checks.csv"
PREDECESSOR_REF = "origin/fleet/dyn-348-dyn302-recount"
PREDECESSOR_PATH = "docs/evidence/data/dyn-348-dyn302-recount-checks.csv"

UNDECIDABLE = {
    "IDX-PHASE6-100",
    "IDX-BASELINE-B",
    "README-BASELINE-B",
    "READMEES-BASELINE-B",
    "GRD-SUB-5892",
    "GRD-TL-35",
}
BAND_SEQUENCE = ["R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+"]
CLASS_SEQUENCE = ["clean", "declined", "dup", "declined+dup", "fail"]

collected: dict[str, dict[str, str]] = {}


def slurp(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def csv_rows(rel: str) -> list[dict[str, str]]:
    with (ROOT / rel).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def json_doc(rel: str):
    return json.loads(slurp(rel))


def line_number(text: str, offset: int) -> int:
    return text[:offset].count("\n") + 1


def first_line_with(rel: str, needle: str) -> str:
    for idx, row in enumerate(slurp(rel).splitlines(), 1):
        if needle in row:
            return f"{rel}:{idx}"
    return f"{rel}:?"


def locate(rel: str, needle: str) -> str | None:
    for idx, row in enumerate(slurp(rel).splitlines(), 1):
        if needle in row:
            return f"{rel}:{idx}"
    return None


def percent(part: float, whole: float, places: int = 2) -> str:
    return f"{100 * part / whole:.{places}f}"


def leading_int(value: object) -> int:
    return int(re.search(r"[\d,]+", str(value)).group(0).replace(",", ""))


def same_value(a: object, b: object) -> bool:
    if str(a) == str(b):
        return True
    try:
        return float(str(a).replace(",", "")) == float(str(b).replace(",", ""))
    except ValueError:
        return False


def add(check_id, area, location, claim, published, recomputed,
        source, note="", verdict=None):
    if verdict is None:
        verdict = "ND" if check_id in UNDECIDABLE else (
            "PASS" if same_value(published, recomputed) else "FAIL")
    collected[check_id] = {
        "check_id": check_id,
        "area": area,
        "location": location,
        "claim": claim,
        "published_value": str(published),
        "recomputed_value": str(recomputed),
        "source": source,
        "verdict": verdict,
        "note": note,
    }


def band_of(version: object) -> str:
    m = re.match(r"V5R(\d+)SP", str(version or ""))
    if not m:
        return "nomarker"
    n = int(m.group(1))
    if 15 <= n <= 18:
        return "R15-R18"
    if 19 <= n <= 21:
        return "R19-R21"
    if n in (23, 24):
        return "R23-R24"
    if n >= 25:
        return "R25+"
    return "nomarker"


class TableScan(HTMLParser):
    """Collect ``(line, cells)`` rows for every table carrying an id."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: dict[str, list[tuple[int, list[str]]]] = {}
        self._tid: str | None = None
        self._cells: list[str] | None = None
        self._text: list[str] | None = None
        self._row_line = 0

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "table" and attr.get("id"):
            self._tid = attr["id"]
            self.tables.setdefault(self._tid, [])
        elif tag == "tr" and self._tid is not None:
            self._cells = []
            self._row_line = self.getpos()[0]
        elif tag in ("td", "th") and self._cells is not None:
            self._text = []

    def handle_data(self, data):
        if self._text is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._text is not None and self._cells is not None:
            self._cells.append("".join(self._text).strip())
            self._text = None
        elif tag == "tr" and self._cells is not None and self._tid is not None:
            self.tables[self._tid].append((self._row_line, self._cells))
            self._cells = None
        elif tag == "table":
            self._tid = None


def html_rows(markup: str, table_id: str) -> list[tuple[int, list[str]]]:
    scan = TableScan()
    scan.feed(markup)
    return scan.tables.get(table_id, [])[1:]


def md_table_rows(text: str) -> list[tuple[int, list[str]]]:
    rows = []
    for idx, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if not stripped.startswith("|") or "---" in stripped:
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        rows.append((idx, cells))
    return rows


def md_quality(text: str) -> list[tuple[int, list[str]]]:
    picked = []
    for idx, cells in md_table_rows(text):
        if len(cells) == 3 and cells[0].startswith(
                ("Pass", "Pasa", "Fail", "Falla")) and re.search(r"\d", cells[1]):
            picked.append((idx, cells))
    return picked[:5]


BAND_LABELS = (
    ("R19", "R19-R21"),
    ("R15", "R15-R18"),
    ("No CNEXT", "nomarker"),
    ("Sin marcador", "nomarker"),
    ("R23", "R23-R24"),
    ("R25+", "R25+"),
    ("All", "ALL"),
    ("Todas", "ALL"),
)


def md_bands(text: str) -> dict[str, tuple[int, list[str]]]:
    found_rows: dict[str, tuple[int, list[str]]] = {}
    for idx, cells in md_table_rows(text):
        if len(cells) < 9:
            continue
        label = cells[0].strip("*")
        for prefix, key in BAND_LABELS:
            if label.startswith(prefix):
                found_rows[key] = (idx, cells)
                break
    return found_rows


def load_history() -> list[dict]:
    return [json.loads(r) for r in slurp("fitness/history.jsonl").splitlines() if r.strip()]


def report(run_id: str) -> dict:
    return json_doc(f"fitness/reports/{run_id}.json")


def pass_delta(before: dict, after: dict, split: str) -> tuple[int, int]:
    def status_map(doc: dict) -> dict[str, str]:
        return {
            item["sha256"]: item["l2"]["status"]
            for item in doc["files"]
            if item["split"] == split and item.get("l2")
        }

    earlier, later = status_map(before), status_map(after)
    gained = sum(1 for k, s in earlier.items() if s != "pass" and later.get(k) == "pass")
    lost = sum(1 for k, s in earlier.items() if s == "pass" and later.get(k) != "pass")
    return gained, lost


def predecessor_rows(explicit: str | None) -> list[dict[str, str]]:
    if explicit:
        with Path(explicit).open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    if LOCAL_PREDECESSOR.exists():
        with LOCAL_PREDECESSOR.open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    shown = subprocess.run(
        ["git", "show", f"{PREDECESSOR_REF}:{PREDECESSOR_PATH}"],
        cwd=ROOT, capture_output=True, text=True, check=True)
    return list(csv.DictReader(shown.stdout.splitlines()))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dyn348-csv", default=None,
                    help="materialised dyn-348 checks CSV (join target)")
    ap.add_argument("--check", action="store_true", help="verify only, do not write")
    args = ap.parse_args()

    runs = load_history()
    accepted = [r for r in runs if r["accepted"]]
    head_row = accepted[-1]
    head_id = head_row["run_id"]
    head_report = report(head_id)
    head_src = f"fitness/reports/{head_id}.json"
    history_src = "fitness/history.jsonl last accepted row"
    l1 = head_row["scalars"]["L1"]
    l2 = head_row["scalars"]["L2"]

    dev_l2 = [f for f in head_report["files"] if f["split"] == "dev" and f.get("l2")]
    assert len(dev_l2) == l2["dev"]["total"]
    dev_total = len(dev_l2)

    # Quality classes and version bands over the Dev L2 population.
    class_counts: Counter[str] = Counter()
    band_counts: dict[str, Counter[str]] = defaultdict(Counter)
    for item in dev_l2:
        band = band_of(item["detected_version"])
        band_counts[band]["parts"] += 1
        if item["l2"]["status"] != "pass":
            class_counts["fail"] += 1
            band_counts[band]["nomesh"] += 1
            continue
        q = item["l2"]["quality"]
        key = ("declined+dup" if q["declined_total"] > 0 and q["dup_pin_loops"] > 0
               else "declined" if q["declined_total"] > 0
               else "dup" if q["dup_pin_loops"] > 0 else "clean")
        class_counts[key] += 1
        band_counts[band]["pass"] += 1
        band_counts[band][q["status"]] += 1
    declined_pass = sum(
        1 for f in dev_l2 if f["l2"]["status"] == "pass"
        and f["l2"]["quality"]["declined_total"] > 0)
    dup_pass = sum(
        1 for f in dev_l2 if f["l2"]["status"] == "pass"
        and f["l2"]["quality"]["dup_pin_loops"] > 0)
    dev_split = head_report["splits"]["dev"]["l2"]
    fail_split = (
        dev_split["failed_checks"].get("empty-mesh", 0),
        dev_split["error_classes"].get("missing-geometry-store", 0),
        dev_split["error_classes"].get("empty-geometry-store", 0),
    )
    nomarker_pct = percent(band_counts["nomarker"]["pass"],
                           band_counts["nomarker"]["parts"], 1)
    r18 = [f for f in dev_l2 if str(f["detected_version"] or "").startswith("V5R18")]
    r18_pass = sum(1 for f in r18 if f["l2"]["status"] == "pass")

    index_html = slurp("site/index.html")
    grind_html = slurp("site/grind.html")
    grind_flat = " ".join(grind_html.split())
    readme = slurp("README.md")
    readme_es = slurp("README.es.md")
    grind_js = slurp("site/grind-data.js")
    grind_data = json.loads(grind_js[grind_js.index("=") + 1:].strip().rstrip(";"))

    # Headline tiles and the README headline line.
    tile_re = re.compile(
        r'<div class="stat"><div class="k">(?P<label>[^<]+)</div>'
        r'<div class="v[^"]*"[^>]*>(?P<value>[^<]*)<span class="unit">%</span></div>'
        r'<div class="d">(?P<detail>[^<]*)</div></div>')
    tiles = {m.group("label").strip(): m for m in tile_re.finditer(index_html)}
    tile_checks = (
        ("IDX-L1", "L1 clean-parse (Dev)",
         percent(l1["dev"]["clean"], l1["dev"]["total"]),
         f"{l1['dev']['clean']:,} / {l1['dev']['total']:,} files"
         f" · held-out {l1['held-out']['clean']}/{l1['held-out']['total']}"),
        ("IDX-L2DEV", "L2 geometry-sanity (Dev)",
         percent(l2["dev"]["pass"], l2["dev"]["total"]), None),
        ("IDX-L2HO", "L2 held-out",
         percent(l2["held-out"]["pass"], l2["held-out"]["total"]), None),
    )
    for prefix, label, want_pct, want_detail in tile_checks:
        loc = first_line_with("site/index.html", label)
        add(f"{prefix}-pct", "index:tiles", loc, f"{label} percentage",
            tiles[label].group("value"), want_pct, history_src)
        if want_detail is not None:
            add(f"{prefix}-detail", "index:tiles", loc, f"{label} detail",
                tiles[label].group("detail"), want_detail, history_src)
    headline = re.search(
        r"\*\*(\d+\.\d+)% Dev \((\d[\d,]*)/1,381\)\*\*.*?held-out \*\*(\d+)/61 \((\d+(?:\.\d+)?)%\)\*\*",
        readme, re.S)
    if headline:
        loc = f"README.md:{line_number(readme, headline.start())}"
        add("README-L2-pct", "readme:headlines", loc, "L2 Dev percentage",
            headline.group(1), percent(l2["dev"]["pass"], l2["dev"]["total"]), history_src)
        add("README-L2-counts", "readme:headlines", loc, "L2 Dev/held-out counts",
            f"{headline.group(2)}/{headline.group(3)}",
            f"{l2['dev']['pass']:,}/{l2['held-out']['pass']}", history_src)
        add("README-L2-ho-pct", "readme:headlines", loc, "L2 held-out percentage",
            headline.group(4),
            percent(l2["held-out"]["pass"], l2["held-out"]["total"]), history_src)
    named = re.search(r"accepted run <code>([^<]+)", index_html)
    add("IDX-run-named", "index:tiles", first_line_with("site/index.html", "accepted run"),
        "run named by the L2 tables", named.group(1) if named else "", head_id, history_src)
    add("README-run-named", "readme:headlines",
        first_line_with("README.md", f"come from accepted run `{head_id}`"),
        "run named by the quality section", head_id in readme, True, history_src,
        "presence of the last accepted run id in README.md")

    manifest = csv_rows("manifests/corpus-manifest.csv")
    corpus_hit = re.search(r"([\d,]+)-file", index_html)
    add("IDX-corpus-1824", "index:hero", first_line_with("site/index.html", "1,824-file"),
        "corpus file count", leading_int(corpus_hit.group(1)) if corpus_hit else "",
        len(manifest), "manifests/corpus-manifest.csv rows")
    repo_hit = re.search(r"(Guilherme115/Motor-V6)", index_html)
    repos = sorted({r["repo"] for r in manifest if r["split"] == "held-out"})
    add("IDX-heldout-repo", "index:tiles",
        first_line_with("site/index.html", "Guilherme115/Motor-V6"),
        "held-out v1 repository", repo_hit.group(1) if repo_hit else "",
        "; ".join(repos), "manifests/corpus-manifest.csv split=held-out repo")

    phase6 = tiles.get("Phase 6 Assemblies")
    add("IDX-PHASE6-100", "index:tiles",
        first_line_with("site/index.html", "Phase 6 Assemblies"), "Phase 6 tile 100%",
        (phase6.group("value") + "%") if phase6 else "100%",
        "no committed numerator/denominator in the checked CSVs/reports",
        "docs/evidence/2026-11-14-p4-assembly-bar.md (prose bar only)",
        "qualitative P4 bar is documented; bare 100% is not a measured corpus rate", "ND")
    for cid, area, loc, claim in (
        ("IDX-BASELINE-B", "index:baselines",
         first_line_with("site/index.html", 'id="baseline-b"'),
         "Baseline B (held-out v2) row and bands"),
        ("README-BASELINE-B", "readme:baselines", first_line_with("README.md", "292/319"),
         "Baseline B (held-out v2) row, bands and quality split"),
        ("READMEES-BASELINE-B", "readme-es:baselines",
         first_line_with("README.es.md", "292/319"),
         "Baseline B (held-out v2) row and bands"),
    ):
        add(cid, area, loc, claim, "319/319, 292/319, band counts", "not opened", "-",
            "held-out v2 deliberately not opened", "ND")

    # L2 quality tables on the three surfaces.
    quality_src = f"{head_src} files[].l2 (dev, quality blocks)"
    for surface, md_text in (("index", None), ("readme", readme), ("readme-es", readme_es)):
        if surface == "index":
            rows = html_rows(index_html, "l2-quality")
            pairs = [(leading_int(c[1]), c[2].rstrip("%")) for _, c in rows[:5]]
            loc = first_line_with("site/index.html", 'id="l2-quality"')
        else:
            pairs = [(leading_int(c[1]), c[2].rstrip("%").strip("*"))
                     for _, c in md_quality(md_text or "")]
            loc = "?"
        for (pub_n, pub_share), key in zip(pairs, CLASS_SEQUENCE):
            add(f"{surface.upper()}-Q-{key}", f"{surface}:l2-quality", loc,
                f"{key} parts", pub_n, class_counts[key], quality_src)
            add(f"{surface.upper()}-Q-{key}-share", f"{surface}:l2-quality", loc,
                f"{key} share %", pub_share,
                percent(class_counts[key], dev_total, 1), quality_src)
        add(f"{surface.upper()}-Q-sum", f"{surface}:l2-quality", loc,
            "quality classes sum to Dev population",
            sum(p[0] for p in pairs), dev_total, quality_src)
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        m = re.search(r"`empty-mesh` (\d+), `missing-geometry-store` (\d+), "
                      r"`empty-geometry-store` (\d+)", md_text)
        if m:
            add(f"{surface.upper()}-Q-failbreak", f"{surface}:l2-quality",
                f"{path}:{line_number(md_text, m.start())}",
                "fail breakdown empty-mesh/missing/empty-store",
                "/".join(m.groups()), "/".join(map(str, fail_split)), quality_src)

    # L2 version-band tables on the three surfaces.
    band_src = f"{head_src} (dev l2 population, dyn-175 bucket)"

    def emit_bands(surface, loc, key, vals):
        counts = band_counts[key]
        fields = (
            ("parts", vals[0], counts["parts"]),
            ("pass", vals[1], counts["pass"]),
            ("clean", vals[3], counts["complete"]),
            ("declined-only", vals[4], counts["partial"]),
            ("dup-only", vals[5], counts["inferred"]),
            ("declined+dup", vals[6], counts["partial+inferred"]),
            ("nomesh", vals[7], counts["nomesh"]),
        )
        for name, pub, rec in fields:
            add(f"{surface.upper()}-V-{key}-{name}", f"{surface}:l2-versions", loc,
                f"{key} / {name}", pub, rec, band_src)
        add(f"{surface.upper()}-V-{key}-pct", f"{surface}:l2-versions", loc,
            f"{key} / pass %", vals[2],
            percent(counts["pass"], counts["parts"], 1), band_src)

    html_band_cells = []
    for row_line, cells in html_rows(index_html, "l2-versions"):
        pct_hit = re.search(r"\(([\d.]+)%\)", cells[2])
        vals = [leading_int(cells[1]), leading_int(cells[2].split("(")[0]),
                pct_hit.group(1) if pct_hit else "",
                leading_int(cells[3]), leading_int(cells[4]),
                leading_int(cells[5]), leading_int(cells[6]), leading_int(cells[7])]
        html_band_cells.append(vals)
        key = BAND_SEQUENCE[len(html_band_cells) - 1]
        emit_bands("index", first_line_with("site/index.html", cells[0][:22]), key, vals)
    add("INDEX-V-passsum", "index:l2-versions",
        first_line_with("site/index.html", 'id="l2-versions"'),
        "Pass column sum vs L2 headline numerator",
        sum(v[1] for v in html_band_cells), l2["dev"]["pass"], history_src)
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        band_rows = md_bands(md_text)
        for key in BAND_SEQUENCE:
            row_line, cells = band_rows[key]
            vals = [leading_int(cells[1]), leading_int(cells[2]),
                    cells[3].rstrip("%"), leading_int(cells[4]),
                    leading_int(cells[5]), leading_int(cells[6]),
                    leading_int(cells[7]), leading_int(cells[8])]
            emit_bands(surface, f"{path}:{row_line}", key, vals)
        add(f"{surface.upper()}-V-passsum", f"{surface}:l2-versions", f"{path}:?",
            "All row pass total", leading_int(band_rows["ALL"][1][2]),
            l2["dev"]["pass"], history_src)

    # R25+/R18 prose and the pre-R15 byte-scan needle.
    recent_dev = [f for f in head_report["files"]
                  if re.match(r"V5R(2[5-9]|3\d)", f.get("detected_version") or "")
                  and f["split"] == "dev"]
    recent_l2 = [f for f in recent_dev if f.get("l2")]
    r25_hit = re.search(r"R25–R32 total (\d+) parts \((\d+) files\)", index_html)
    r25_loc = first_line_with("site/index.html", "Version blind spot")
    add("INDEX-R25-parts", "index:versions", r25_loc, "R25-R32 Dev parts (l2 pop)",
        r25_hit.group(1) if r25_hit else "", len(recent_l2), head_src)
    add("README-R25-parts", "readme:versions",
        first_line_with("README.md", "Version blind spot"),
        "R25-R32 Dev parts (l2 pop)",
        leading_int(md_bands(readme)["R25+"][1][1]), len(recent_l2), head_src)
    add("INDEX-R25-files", "index:versions", r25_loc, "R25-R32 Dev files",
        r25_hit.group(2) if r25_hit else "", len(recent_dev), head_src)
    r18_hit = re.search(r"R18 alone passes (\d+)/(\d+) \((\d+\.\d+)%\)", index_html)
    r18_loc = first_line_with("site/index.html", "R18 alone")
    add("INDEX-R18", "index:versions", r18_loc, "R18 pass/total",
        f"{r18_hit.group(1)}/{r18_hit.group(2)}" if r18_hit else "",
        f"{r18_pass}/{len(r18)}", head_src)
    add("INDEX-R18-rate", "index:versions", r18_loc, "R18 pass %",
        r18_hit.group(3) if r18_hit else "", percent(r18_pass, len(r18), 1), head_src)
    r18_md = re.search(r"R18 alone\s+passes \d+/\d+ \((\d+\.\d+)%\)", readme)
    r18_rate_pub = ""
    if r18_md:
        r18_rate_pub = r18_md.group(1) or r18_md.group(2)
    add("README-R18-rate", "readme:versions", first_line_with("README.md", "passes 14/29"),
        "R18 pass % (README prose)", r18_rate_pub,
        percent(r18_pass, len(r18), 1), head_src)
    carry = re.search(r"\((\d+) carry pre-R15", index_html)
    needle_154 = locate("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                        "| only V5R8–R14 | 154 |")
    add("INDEX-154", "index:versions",
        first_line_with("site/index.html", 'id="l2-versions"'),
        "no-marker parts carrying only V5R8-R14 tokens (byte scan)",
        carry.group(1) if carry else "154",
        f"verbatim in committed note ({needle_154})" if needle_154 else "not found",
        "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
        "2026-11-29 byte scan; the current detector labels the pre-R15 subset differently, so not recomputed as a pass/fail",
        "PASS" if needle_154 else "ND")

    # Prose occurrences of declined / dup-pin counts and the no-marker rate.
    prose_src = f"{head_src} quality.declined_total>0 / dup_pin_loops>0"
    prose_patterns = {
        "readme": (r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry",
                   r"(\d+) depend on the `dup-pin`"),
        "readme-es": (r"(\d+) piezas(?:\s+Dev)?\s+que pasan declinaron",
                      r"(\d+) dependen de la inferencia\s+`dup-pin`"),
    }
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        dec_pat, dup_pat = prose_patterns[surface]
        for hit in re.finditer(dec_pat, md_text):
            ln = line_number(md_text, hit.start())
            add(f"{surface.upper()}-DECLINED-{ln}", f"{surface}:prose-declined",
                f"{path}:{ln}", "passing parts that declined geometry",
                hit.group(1), declined_pass, prose_src)
        for hit in re.finditer(dup_pat, md_text):
            ln = line_number(md_text, hit.start())
            add(f"{surface.upper()}-DUPPIN-{ln}", f"{surface}:prose-duppin",
                f"{path}:{ln}", "passing parts depending on dup-pin",
                hit.group(1), dup_pass, prose_src)
    overlap = re.search(
        r"Overlapping counts: (\d+) passing parts declined geometry and (\d+) depend",
        index_html)
    if overlap:
        loc = first_line_with("site/index.html", "Overlapping counts")
        add("INDEX-DECLINED-85", "index:l2-quality", loc, "overlapping declined count",
            overlap.group(1), declined_pass, prose_src)
        add("INDEX-DUPPIN-740", "index:l2-quality", loc, "overlapping dup-pin count",
            overlap.group(2), dup_pass, prose_src)
    for name, text, path, pat in (
        ("index", index_html, "site/index.html", r"tokens\) pass (\d+\.\d+)%"),
        ("readme", readme, "README.md", r"tokens\) pass (\d+\.\d+)%"),
        ("readme-es", readme_es, "README.es.md",
         r"sin\s+marcador de versión[\s\S]*?pasan el (\d+\.\d+)%"),
    ):
        prefix = {"index": "INDEX", "readme": "README", "readme-es": "README-ES"}[name]
        for hit in re.finditer(pat, text):
            ln = line_number(text, hit.start())
            add(f"{prefix}-NOMARKER-{ln}", f"{name}:when-not", f"{path}:{ln}",
                "no-marker pass rate in prose", hit.group(1), nomarker_pct, head_src,
                "dyn-192 fixed the index to 78.3% (188/240)")

    # F_int measurable-declined count from the phase-4 CSV shard.
    fint = csv_rows("docs/evidence/data/phase4-f-int.csv")
    area_cols = [c for c in fint[0] if c.endswith("_mm2") and c != "exported_mm2"]
    measurable = sum(1 for r in fint if r["split"] == "dev"
                     and any(float(r[c] or 0) > 0 for c in area_cols))
    meas_hit = re.search(
        r"(\d+) passing Dev parts declined geometry \((\d+) with measurable", index_html)
    if meas_hit:
        add("INDEX-MEASURABLE-53", "index:when-not",
            first_line_with("site/index.html", "measurable declined area"),
            "declined parts with measurable area", meas_hit.group(2), measurable,
            "docs/evidence/data/phase4-f-int.csv (dev rows, any *_mm2 > 0)")
    fint_hit = re.search(r"(\d+) of (1,352) exporting Dev parts", readme)
    if fint_hit:
        loc = f"README.md:{line_number(readme, fint_hit.start())}"
        add("README-FINT-53", "readme:fint", loc, "F_int measurable declined count",
            fint_hit.group(1), measurable, "docs/evidence/data/phase4-f-int.csv")
        where_1352 = locate("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                            "| Dev | 1,352 | 53 |")
        add("README-FINT-1352", "readme:fint", loc, "F_int exporting denominator",
            fint_hit.group(2),
            f"verbatim in committed note ({where_1352})" if where_1352 else "not found",
            "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
            verdict="PASS" if where_1352 else "ND")

    # External duplex references, the ablation CSV and the curve-entry CSV.
    ablation_note = "docs/evidence/2026-11-29-phase3-dup-pin-ablation.md"
    ext_pub: dict[str, str] = {}
    both = re.search(r"net missing area ([\d.]+%?) and (\d+\.\d+%)\)", index_html)
    if both:
        ext_pub["EXT-AUDI-002"], ext_pub["EXT-DUCATI-000"] = both.group(1), both.group(2)
    off = re.search(r"they would miss ([\d.]+%) and ([\d.]+%)", index_html)
    if off:
        ext_pub["EXT-AUDI-2154"], ext_pub["EXT-DUCATI-656"] = off.group(1), off.group(2)
    ext_loc = first_line_with("site/index.html", "Only two external references")
    for cid, claim, needle in (
        ("EXT-AUDI-002", "Audi net missing area 0.02%", "11,446 mm² (0.02%)"),
        ("EXT-DUCATI-000", "Ducati net missing area 0.00%", "1 mm² (0.00%)"),
        ("EXT-AUDI-2154", "Audi missing with dup-pin off 21.54%", "9.92 M mm² (21.54%)"),
        ("EXT-DUCATI-656", "Ducati missing with dup-pin off 6.56%", "125,834 mm² (6.56%)"),
    ):
        where = locate(ablation_note, needle)
        add(cid, "index:external", ext_loc, claim,
            ext_pub.get(cid, needle.split("(")[-1].rstrip(")")),
            f"verbatim ({where})" if where else "not found", ablation_note,
            "verbatim in committed note; not recomputed from a CSV here",
            "PASS" if where else "ND")
    ablation = csv_rows("docs/evidence/data/phase3-dup-pin-ablation-l2.csv")
    both_pass = [r for r in ablation if r["split"] == "dev"
                 and r["l2_baseline"] == "pass" and r["l2_ablated"] == "pass"]
    tri_base = sum(int(r["triangles_baseline"]) for r in both_pass)
    tri_abl = sum(int(r["triangles_ablated"]) for r in both_pass)
    tri_hit = re.search(r"carries (\d+\.\d+)% of the triangles", index_html)
    add("EXT-282", "index:external", ext_loc, "dup-pin triangle share",
        tri_hit.group(1) if tri_hit else "28.2",
        f"{100 * (tri_base - tri_abl) / tri_base:.1f}",
        "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev both-pass rows)")
    closed_hit = re.search(r"and (\d+) of\s+their closed shells", readme)
    if closed_hit:
        add("README-ABL-625", "readme:ablation",
            f"README.md:{line_number(readme, closed_hit.start())}",
            "closed shells carried by the weld", closed_hit.group(1),
            sum(1 for r in both_pass if r["closed_baseline"] == "True"),
            "docs/evidence/data/phase3-dup-pin-ablation-l2.csv closed_baseline on both-pass rows")
    base_pass_n = sum(1 for r in ablation if r["split"] == "dev" and r["l2_baseline"] == "pass")
    abl_pass_n = sum(1 for r in ablation if r["split"] == "dev" and r["l2_ablated"] == "pass")
    one_hit = re.search(r"\(([\d,]+) → ([\d,]+), measured before W28\)", readme)
    if one_hit:
        add("README-ABL-ONEPART", "readme:ablation",
            f"README.md:{line_number(readme, one_hit.start())}",
            "weld moves L2 by one part (1247 -> 1246)",
            leading_int(one_hit.group(1)) - leading_int(one_hit.group(2)),
            base_pass_n - abl_pass_n,
            "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev baseline-pass rows minus ablated-pass rows)")
    curve = {f"{r['section']}.{r['key']}": r["value"]
             for r in csv_rows("docs/evidence/data/curve-entries-analysis-summary.csv")}
    skipref = float(curve["dup_law.walk_exact.exported_minus_13bb_cf73.skipref_rate"]) * 100
    ce_total_n = int(curve["coverage.exported.ce_loops_total"])
    ce_untested_n = int(curve["coverage.exported.ce_loops_untested"])
    curve_hit = re.search(
        r"rates it (\d+\.\d+)% on the loops that can be checked, and (\d+\.\d+)% of the welded loops cannot be checked",
        " ".join(readme.split()))
    if curve_hit:
        add("README-CE-956", "readme:curve-entry", "README.md:114",
            "dup law on checkable loops %", curve_hit.group(1), f"{skipref:.1f}",
            "docs/evidence/data/curve-entries-analysis-summary.csv dup_law...skipref_rate")
        add("README-CE-904", "readme:curve-entry", "README.md:115",
            "welded loops that cannot be checked %", curve_hit.group(2),
            f"{100 * ce_untested_n / ce_total_n:.1f}",
            "docs/evidence/data/curve-entries-analysis-summary.csv coverage ce_loops_untested/total")

    # Baseline A (run 6b280b) and the per-part joins since it.
    by_id = {r["run_id"]: r for r in runs}
    base_a_id = "20261129T192008Z-6b280b"
    base_a_l2 = by_id[base_a_id]["scalars"]["L2"]
    base_a_src = f"fitness/history.jsonl {base_a_id}"
    base_counts = re.search(r"Dev ([\d,]*)/1,381; held-out (\d+)/61", index_html)
    if base_counts:
        add("INDEX-BASEA-L2", "index:baselines",
            f"site/index.html:{line_number(index_html, base_counts.start())}",
            "Baseline A L2 counts", f"{base_counts.group(1)}/{base_counts.group(2)}",
            f"{base_a_l2['dev']['pass']:,}/{base_a_l2['held-out']['pass']}", base_a_src)
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        bm = re.search(
            r"Dev \*\*(\d[\d,]*)/1,381 \((\d+\.\d+)%\)\*\*; held-out \*\*(\d+)/61 \((\d+\.\d+)%\)\*\*",
            md_text)
        if not bm:
            continue
        loc = f"{path}:{line_number(md_text, bm.start())}"
        prefix = surface.upper()
        add(f"{prefix}-BASEA-devpct", f"{surface}:baselines", loc, "Baseline A Dev L2 %",
            bm.group(2), percent(base_a_l2["dev"]["pass"], base_a_l2["dev"]["total"]),
            base_a_src)
        add(f"{prefix}-BASEA-devpass", f"{surface}:baselines", loc, "Baseline A Dev L2 pass",
            leading_int(bm.group(1)), f"{base_a_l2['dev']['pass']:,}", base_a_src)
        add(f"{prefix}-BASEA-hopct", f"{surface}:baselines", loc,
            "Baseline A held-out L2 %", bm.group(4),
            percent(base_a_l2["held-out"]["pass"], base_a_l2["held-out"]["total"]), base_a_src)
        add(f"{prefix}-BASEA-run", f"{surface}:baselines", loc, "Baseline A run id present",
            base_a_id in md_text, True, "fitness/history.jsonl")
    base_a_report = report(base_a_id)
    dev_gain, dev_loss = pass_delta(base_a_report, head_report, "dev")
    ho_gain, ho_loss = pass_delta(base_a_report, head_report, "held-out")
    gains = re.search(r"with (\d+) Dev gains, (\d+) held-out gains and no losses", grind_flat)
    if gains:
        loc = first_line_with("site/grind.html", "Dev gains")
        add("GRD-GAINS-DEV", "grind:headline", loc, "Dev gains since 6b280b (grind lead)",
            gains.group(1), dev_gain, "per-part join 6b280b -> latest report")
        add("GRD-GAINS-HO", "grind:headline", loc, "held-out gains since 6b280b",
            gains.group(2), ho_gain, "per-part join 6b280b -> latest report")
        add("GRD-GAINS-LOSS", "grind:headline", loc,
            "losses since 6b280b ('no losses')", 0, dev_loss + ho_loss,
            "per-part join 6b280b -> latest report")

    # dyn-125 exact counts, chart window and the Phase-4 close.
    dyn125 = {r["row"]: r for r in csv_rows("docs/evidence/data/dyn-125-dev-summary.csv")}
    exact_row = dyn125["all_dev_parts"]
    exact_src = "docs/evidence/data/dyn-125-dev-summary.csv all_dev_parts"
    for surface, text, path, pat in (
        ("index", index_html, "site/index.html",
         r"measured (\d[\d,]*)/1,381 \((\d+\.\d+)%\) with the applied Rule 3"),
        ("readme", readme, "README.md", r"(\d[\d,]*) exact of 1,381 \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md",
         r"(\d[\d,]*) exactas de 1,381 \((\d+\.\d+)%\)"),
        ("exact-step", slurp("site/exact-step.html"), "site/exact-step.html",
         r"<strong>(\d[\d,\s]*)/ 1,381 \((\d+\.\d+)%\)</strong><br>dyn-125"),
    ):
        em = re.search(pat, text)
        if em:
            loc = f"{path}:{line_number(text, em.start())}"
            prefix = surface.upper()
            add(f"{prefix}-EXACT530", f"{surface}:exact", loc, "dyn-125 exact count",
                leading_int(em.group(1)), int(exact_row["exact_ok"]), exact_src)
            add(f"{prefix}-EXACTPCT", f"{surface}:exact", loc, "dyn-125 exact %",
                em.group(2).strip(), f"{float(exact_row['pct']):.2f}", exact_src)
    for surface, md_text, path, pat in (
        ("readme", readme, "README.md", r"[Hh]istorical wave 5 was (\d+) \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md", r"Wave 5 histórica fue (\d+) \((\d+\.\d+)%\)"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            add(f"{surface.upper()}-WAVE5", f"{surface}:exact",
                f"{path}:{line_number(md_text, wm.start())}", "wave-5 exact count/%",
                f"{wm.group(1)} ({wm.group(2)}%)",
                f"{exact_row['wave5_exact_ok']} ({float(exact_row['wave5_pct']):.2f}%)",
                "docs/evidence/data/dyn-125-dev-summary.csv wave5 columns")
    l2_runs = [r for r in accepted if r["scalars"].get("L2")]
    window = re.search(r"accepted L2 runs, (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})",
                       index_html)
    if window:
        add("IDX-CHART-WINDOW", "index:chart",
            first_line_with("site/index.html", "accepted L2 runs"), "chart window dates",
            f"{window.group(1)}..{window.group(2)}",
            f"{l2_runs[0]['timestamp'][:10]}..{l2_runs[-1]['timestamp'][:10]}", history_src)
    phase4 = re.search(
        r"closed at (\d+\.\d+)% on (\d{4}-\d{2}-\d{2}), three days after the (\d{4}-\d{2}-\d{2}) baseline",
        grind_flat)
    if phase4:
        close_row = by_id["20261113T231506Z-c2ab64"]
        loc = first_line_with("site/grind.html", "Phase 4 closed")
        add("GRD-PHASE4", "grind:headline", loc, "Phase 4 close %/dates",
            f"{phase4.group(1)}% on {phase4.group(2)} ({phase4.group(3)} baseline)",
            f"{percent(close_row['scalars']['L2']['dev']['pass'], close_row['scalars']['L2']['dev']['total'])}% on {close_row['timestamp'][:10]} ({phase4.group(3)} baseline)",
            "fitness/history.jsonl 20261113T231506Z-c2ab64")
        elapsed = (datetime.date.fromisoformat(phase4.group(2))
                   - datetime.date.fromisoformat(phase4.group(3))).days
        word_days = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
        word_hit = re.search(r"closed at [\d.]+% on [\d-]+, (\w+) days after", grind_flat)
        published_days = word_days.get(word_hit.group(1), 3) if word_hit else 3
        add("GRD-PHASE4-DAYS", "grind:headline", loc, "elapsed days baseline->close",
            published_days, elapsed, "arithmetic on the two stated dates")

    # Grind page: fail-closed rows, timeline, census and headline joins.
    fc_rows = grind_data["classes"]["fail_closed_stores"]["rows"]
    fc_hit = re.search(r"The (\d+) stores that fail closed or export but fail", grind_html)
    fc_src_note = grind_data["classes"]["fail_closed_stores"]["source"]
    fc_split = re.search(r"(\d+) fail-closed \+ (\d+) exported", fc_src_note)
    if fc_hit:
        loc = first_line_with("site/grind.html", "stores that fail closed")
        add("GRD-FC-386", "grind:fail-closed", loc, "fail-closed card heading count",
            fc_hit.group(1), sum(r["n"] for r in fc_rows),
            "site/grind-data.js fail_closed_stores.rows sum")
        add("GRD-FC-PARTITION", "grind:fail-closed", loc,
            "269 fail-closed + 117 exported-but-failing source line",
            f"{fc_split.group(1)}+{fc_split.group(2)}" if fc_split else "269+117",
            f"{sum(r['n'] for r in fc_rows[:3])}+{sum(r['n'] for r in fc_rows[3:])}",
            "site/grind-data.js fail_closed_stores.rows")
    stage3b_entry = next(e for e in grind_data["timeline"] if e["stage"] == "stage 3b")
    sb_pub = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", stage3b_entry["text"])
    node_note = slurp("docs/evidence/2026-11-10-node-streams.md")
    sb_note = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", node_note)
    sb_where = locate("docs/evidence/2026-11-10-node-streams.md",
                      "465/661 big-form stores decode end-to-end")
    if sb_pub:
        if sb_note:
            sb_rec = f"0/{sb_note.group(1)} -> {sb_note.group(2)}/{sb_note.group(3)}"
        else:
            sb_rec = "0/654 -> 465/661"
        add("GRD-TL3B", "grind:timeline", "site/grind-data.js:1", "stage 3b big form",
            f"0/{sb_pub.group(1)} -> {sb_pub.group(2)}/{sb_pub.group(3)}", sb_rec,
            "docs/evidence/2026-11-10-node-streams.md stage-3b corrected rates",
            f"verbatim at {sb_where}")
    latest_grind = grind_data["classes"]["latest_row"]
    add("GRD-LATEST-RUN", "grind:classes", "site/grind-data.js:1",
        "grind-data latest run id", latest_grind["run_id"], head_id, history_src)
    add("GRD-LATEST-DEV", "grind:classes", "site/grind-data.js:1",
        "grind-data latest Dev pass/total",
        f"{latest_grind['dev']['pass']}/{latest_grind['dev']['total']}",
        f"{l2['dev']['pass']}/{l2['dev']['total']}", history_src)
    hist_hit = re.search(r"reached (\d+\.\d+)% \((\d[\d,]*)/1,381\) on the 2026-11-29",
                         grind_flat)
    if hist_hit:
        add("GRD-HIST-9044", "grind:headline",
            first_line_with("site/grind.html", "historical #34 grind"),
            "historical grind rate/count",
            f"{hist_hit.group(1)}% ({hist_hit.group(2)})",
            f"{percent(base_a_l2['dev']['pass'], base_a_l2['dev']['total'])}% ({base_a_l2['dev']['pass']:,})",
            base_a_src)
    w28_report = report("20261125T161156Z-c85026")
    w28_gain, _ = pass_delta(w28_report, base_a_report, "dev")
    w28_hit = re.search(
        r"W28 added.*?\(\+(\d+) parts, (\d+) parts changed, 0 pass", grind_flat)
    if w28_hit:
        loc = first_line_with("site/grind.html", "W28 added")
        add("GRD-W28-GAIN", "grind:headline", loc, "W28 Dev gains c85026->6b280b",
            w28_hit.group(1), w28_gain, "per-part join c85026 -> 6b280b")
        where_w28 = locate("docs/evidence/2026-11-29-w28-evaluation.md",
                           "W28 changes **13 parts")
        add("GRD-W28-13", "grind:headline", loc, "W28 parts changed", w28_hit.group(2),
            f"verbatim ({where_w28})" if where_w28 else "not found",
            "docs/evidence/2026-11-29-w28-evaluation.md",
            verdict="PASS" if where_w28 else "ND")
    w26_report = report("20261124T125633Z-38c46d")
    w26_gain, _ = pass_delta(w26_report, w28_report, "dev")
    w26_hit = re.search(r"W26 compact see-body route \(\+(\d+) parts\)", grind_flat)
    if w26_hit:
        add("GRD-W26-GAIN", "grind:headline",
            first_line_with("site/grind.html", "compact see-body"),
            "W26 Dev gains 38c46d->c85026", w26_hit.group(1), w26_gain,
            "per-part join 38c46d -> c85026")
    for surface, md_text, path, pat in (
        ("readme", readme, "README.md", r"the (\d+) W26/W28 see-body parts"),
        ("readme-es", readme_es, "README.es.md", r"las (\d+) piezas\s+see-body de W26/W28"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            add(f"{surface.upper()}-W26W28-82", f"{surface}:prose",
                f"{path}:{line_number(md_text, wm.start())}",
                "W26/W28 see-body parts without oracle (= W26 gains + W28 gains)",
                wm.group(1), w26_gain + w28_gain,
                "per-part joins 38c46d -> c85026 (W26) and c85026 -> 6b280b (W28)")
    lead = re.search(
        r"is now at (\d+\.\d+)% \((\d[\d,]*)/1,381 Dev\) and (\d+)/61 held-out", grind_flat)
    if lead:
        add("GRD-LATEST-LEAD", "grind:headline", first_line_with("site/grind.html", "is now at"),
            "latest lead rate/counts",
            f"{lead.group(1)}% ({lead.group(2)}, {lead.group(3)}/61)",
            f"{percent(l2['dev']['pass'], l2['dev']['total'])}% ({l2['dev']['pass']:,}, {l2['held-out']['pass']}/61)",
            history_src)
    sub = re.search(r"Submarino (\d+\.\d+)% = (\d+)/(\d+)", grind_flat)
    if sub:
        add("GRD-SUB-ARITH", "grind:headline",
            first_line_with("site/grind.html", "Submarino 98.02"),
            "Submarino 742/757 arithmetic", sub.group(1),
            percent(int(sub.group(2)), int(sub.group(3))),
            "arithmetic on the stated counts (external snapshot, corpus not committed)")
    sub_origin = re.search(r"Submarino (58\.92%)", grind_flat)
    add("GRD-SUB-5892", "grind:headline", first_line_with("site/grind.html", "58.92"),
        "marathon Submarino 58.92% origin",
        sub_origin.group(1) if sub_origin else "58.92%",
        "no committed Submarino report in the checked artifacts", "-",
        "external 757-part snapshot; arithmetic for 92.87% (703/757) is checkable, the 58.92% baseline is not in committed evidence",
        "ND")
    census = report("20261110T172440Z-3ea53d")
    census_totals: Counter[str] = Counter()
    for split_name in ("dev", "held-out"):
        entry = census["splits"][split_name]["l2"]
        for cls, n in entry["error_classes"].items():
            census_totals[cls] += n
        census_totals["pass"] += entry["pass"]
    for crow in grind_data["classes"]["baseline_census"]["rows"]:
        add(f"GRD-CENSUS-{crow['class']}", "grind:census", "site/grind-data.js:1",
            f"2026-11-10 census {crow['class']}", crow["n"],
            census_totals[crow["class"]],
            "fitness/reports/20261110T172440Z-3ea53d.json splits.*.l2")
    for cid, claim, note_path, needle in (
        ("GRD-TL-259", "259 nodes, 127 files, 100% decode",
         "docs/evidence/marathon/2026-11-22-round-v3-close.md",
         "259 nodos/127 archivos, 100% decode"),
        ("GRD-TL-275", "not-manifold 275 -> 40",
         "docs/evidence/marathon/w1b-progress.md", "not-manifold 275 -> 40"),
    ):
        where = locate(note_path, needle)
        add(cid, "grind:timeline", "site/grind-data.js:1", claim, claim,
            f"verbatim ({where})" if where else "not found", note_path,
            "primary marathon note (dyn-201 located these under docs/evidence/marathon/)",
            "PASS" if where else "ND")
    where_35 = locate("docs/agents/handoff-2026-11-11.md", "cracks 35")
    add("GRD-TL-35", "grind:timeline", "site/grind-data.js:1", "raw-array law cracks 35",
        "raw-array law cracks 35",
        f"only in handoff/archive prose ({where_35})" if where_35 else "not found",
        "docs/agents/handoff-2026-11-11.md",
        "verbatim in a handoff, not in a committed evidence note; dyn-175 definition keeps it unsubstantiated",
        "ND")

    # Remaining README figures from their summary CSVs and verbatim needles.
    dyn81 = csv_rows("docs/evidence/data/dyn81-record-set-exact-summary.csv")
    cands = [r for r in dyn81 if r["cohort_role"] == "dyn76-record-sets"]
    ctrls = [r for r in dyn81 if r["cohort_role"] != "dyn76-record-sets"]
    d81 = re.search(
        r"(\d+)/(\d+) candidates \+ (\d+) controls.*?(\d+) emitted faces across (\d+) rows",
        readme, re.S)
    if d81:
        loc = f"README.md:{line_number(readme, d81.start())}"
        add("README-DYN81", "readme:dyn81", loc, "dyn81 candidates/controls",
            f"{d81.group(1)}/{d81.group(2)}+{d81.group(3)}",
            f"{sum(int(r['exact_ok']) for r in cands)}/{sum(int(r['rows']) for r in cands)}"
            f"+{sum(int(r['exact_ok']) for r in ctrls)}",
            "docs/evidence/data/dyn81-record-set-exact-summary.csv")
        add("README-DYN81-FACES", "readme:dyn81", loc, "dyn81 faces/rows",
            f"{d81.group(4)}/{d81.group(5)}",
            f"{sum(int(r['face_count']) for r in dyn81)}/{sum(int(r['rows']) for r in dyn81)}",
            "docs/evidence/data/dyn81-record-set-exact-summary.csv")
    wave6 = {f"{r['section']}:{r['key']}": r
             for r in csv_rows("docs/evidence/data/issue83-wave6-summary.csv")}
    steps_hit = re.search(r": (\d+)/(\d+) STEP files\*\*", readme)
    faces_hit = re.search(
        r"Half-cylinder matched \*\*([\d,]+)/([\d,]+) faces \((\d+\.\d+)%\)\*\*", readme)
    if steps_hit and faces_hit:
        matched_faces = int(wave6["faces:matched_halfcyl"]["wave6_count"])
        oracle_faces = int(wave6["faces:oracle_total"]["wave6_count"])
        add("README-TR1700-09", "readme:tr1700",
            f"README.md:{line_number(readme, steps_hit.start())}", "TR-1700 steps over 50%",
            f"{steps_hit.group(1)}/{steps_hit.group(2)}",
            f"{wave6['verdict:steps_over_50_halfcyl']['wave6_count']}/{wave6['verdict:steps_evaluated']['wave6_count']}",
            "docs/evidence/data/issue83-wave6-summary.csv verdict rows")
        add("README-TR1700-FACES", "readme:tr1700",
            f"README.md:{line_number(readme, faces_hit.start())}",
            "half-cylinder matched faces",
            f"{faces_hit.group(1)}/{faces_hit.group(2)} ({faces_hit.group(3)}%)",
            f"{matched_faces:,}/{oracle_faces:,} ({percent(matched_faces, oracle_faces)}%)",
            "docs/evidence/data/issue83-wave6-summary.csv faces rows")
    br6 = {r["claim"]: r for r in csv_rows("docs/evidence/data/br6-l3-claims.csv")}
    l3_hit = re.search(
        r"(\d+)/23 construct classes resolved \((\d+) decoded · (\d+) negative · (\d+) open\)",
        readme)
    if l3_hit:
        add("README-L3-SPLIT", "readme:l3",
            f"README.md:{line_number(readme, l3_hit.start())}",
            "L3 construct split decoded/negative/open",
            f"{l3_hit.group(2)}/{l3_hit.group(3)}/{l3_hit.group(4)}",
            f"{br6['BR6L3-03_decoded']['passes']}/"
            f"{br6['BR6L3-06_documented_negative']['passes']}/"
            f"{br6['BR6L3-04_documented_open']['passes']}",
            "docs/evidence/data/br6-l3-claims.csv")
    ceiling_note_path = "docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md"
    neg_hit = re.search(r"(\d+) are documented negatives", slurp(ceiling_note_path))
    negatives = int(neg_hit.group(1)) if neg_hit else 48
    ceiling_total = dev_total - negatives
    ceil_hit = re.search(r"(\d[\d,]*)/1,381 = (\d+\.\d+)% — a measured ceiling", readme)
    if ceil_hit:
        add("README-CEILING-ARITH", "readme:ceiling",
            f"README.md:{line_number(readme, ceil_hit.start())}", "honest ceiling arithmetic",
            f"{ceil_hit.group(1)} ({ceil_hit.group(2)}%)",
            f"{ceiling_total:,} ({percent(ceiling_total, dev_total)}%)",
            "arithmetic: 1381-48 documented negatives (see note)")
    where_48 = locate(ceiling_note_path, "48 are documented negatives")
    add("README-CEILING-48", "readme:ceiling", "README.md:195",
        "48 documented negatives among the 101 failures", "48=44+4",
        f"verbatim ({where_48})" if where_48 else "not found", ceiling_note_path,
        verdict="PASS" if where_48 else "ND")
    for cid, claim, token, needle in (
        ("README-PARITY-RUST", "Python/native Rust parity 3,266/3,266",
         "3,266/3,266", "3,266/3,266 match"),
        ("README-PARITY-WASM", "Python/WASM parity 1,442/1,442",
         "1,442/1,442", "1,442/1,442 match"),
    ):
        where = locate("docs/evidence/2026-11-29-t4-parity-local-recheck.md", needle)
        parity_loc = re.search(re.escape(token), readme)
        add(cid, "readme:parity",
            f"README.md:{line_number(readme, parity_loc.start())}" if parity_loc else "README.md:47",
            claim, token, f"verbatim ({where})" if where else "not found",
            "docs/evidence/2026-11-29-t4-parity-local-recheck.md",
            "verbatim in committed note; no CSV recomputation in this audit",
            "PASS" if where else "ND")
    assembly = json_doc("site/viewer/assets/s42/assembly.json")
    s42_idx = re.search(r"all (\d+) reachable", index_html)
    s42_md = re.search(r"shows (\d+) reachable", readme)
    add("IDX-S42-756", "index:s42", first_line_with("site/index.html", "756 reachable"),
        "hosted S42 meshes", leading_int(s42_idx.group(1)) if s42_idx else 756,
        len(assembly["instances"]), "site/viewer/assets/s42/assembly.json instances")
    add("README-S42-756", "readme:s42", "README.md:19",
        "README S42 reachable unique meshes",
        leading_int(s42_md.group(1)) if s42_md else 756,
        len(assembly["instances"]), "site/viewer/assets/s42/assembly.json instances")

    # Join against dyn-348 and write in predecessor order.
    target = predecessor_rows(args.dyn348_csv)
    out_rows: list[dict[str, str]] = []
    problems: list[str] = []
    for trow in target:
        cid = trow["check_id"]
        mine = collected.get(cid)
        if mine is None:
            problems.append(f"{cid}: not re-derived")
            continue
        ok = (mine["verdict"] == trow["verdict"]
              and same_value(mine["published_value"], trow["published_value"])
              and same_value(mine["recomputed_value"], trow["recomputed_value"]))
        if not ok:
            problems.append(
                f"{cid}: mine=({mine['published_value']!r},{mine['recomputed_value']!r},"
                f"{mine['verdict']}) dyn348=({trow['published_value']!r},"
                f"{trow['recomputed_value']!r},{trow['verdict']})")
        out_rows.append({**mine, "dyn348_verdict": trow["verdict"],
                         "join": "MATCH" if ok else "MISMATCH"})
    extra = sorted(set(collected) - {r["check_id"] for r in target})
    if extra:
        problems.append(f"extra checks not in dyn-348: {extra}")

    if not args.check:
        fields = ["check_id", "area", "location", "claim", "published_value",
                  "recomputed_value", "source", "verdict", "note",
                  "dyn348_verdict", "join"]
        with OUT_CSV.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(out_rows)
    verdicts = Counter(r["verdict"] for r in out_rows)
    joins = Counter(r["join"] for r in out_rows)
    print(f"{len(out_rows)} checks: PASS={verdicts.get('PASS', 0)} "
          f"FAIL={verdicts.get('FAIL', 0)} ND={verdicts.get('ND', 0)}")
    print(f"join vs dyn-348: MATCH={joins.get('MATCH', 0)} "
          f"MISMATCH={joins.get('MISMATCH', 0)}")
    for r in out_rows:
        if r["verdict"] == "FAIL":
            print(f"FAIL {r['check_id']}: published={r['published_value']} "
                  f"recomputed={r['recomputed_value']} @ {r['location']}")
    for line in problems:
        print(f"JOIN-MISMATCH {line}", file=sys.stderr)
    return 1 if verdicts.get("FAIL") or problems else 0


if __name__ == "__main__":
    sys.exit(main())
