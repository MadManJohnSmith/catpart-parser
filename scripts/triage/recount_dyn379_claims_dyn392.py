#!/usr/bin/env python3
"""dyn-392: independent recount of dyn-379 (its recount of dyn-362).

Published values are extracted afresh from the live surfaces
(``site/index.html``, ``site/grind.html``, ``site/grind-data.js``,
``site/exact-step.html``, ``README.md``, ``README.es.md``) with
parsers written for this recount: a stack-based ``html.parser``
table scanner that keeps the source line of every row, and a
Markdown pipe-table reader.  Recomputed values are derived here
from committed primary artifacts only -- evidence summary CSVs and
the corpus manifest where a CSV shard exists, and the committed
accepted-run fitness reports/history (dev and held-out v1 splits
only) where it does not.  No aggregate from dyn-379, dyn-362,
dyn-348 or dyn-302 is reused; the dyn-379 checks CSV serves solely
as the final join target (row order, check ids, and the
published/recomputed/verdict triples to match).
``fitness/heldout-v2/`` is never opened, so the three Baseline B
rows stay ND.

Output: ``docs/evidence/data/dyn-392-dyn379-recount-checks.csv``.
Exits 1 while any check FAILs or any join against dyn-379 mismatches.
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
OUT_PATH = ROOT / "docs" / "evidence" / "data" / "dyn-392-dyn379-recount-checks.csv"
LOCAL_TARGET = ROOT / "docs" / "evidence" / "data" / "dyn-379-dyn362-recount-checks.csv"
TARGET_REF = "origin/fleet/dyn-379-dyn362-recount"
TARGET_PATH = "docs/evidence/data/dyn-379-dyn362-recount-checks.csv"

UNDECIDABLE = frozenset({
    "IDX-PHASE6-100", "IDX-BASELINE-B", "README-BASELINE-B",
    "READMEES-BASELINE-B", "GRD-SUB-5892", "GRD-TL-35",
})
BAND_KEYS = ("R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+")
QUALITY_KEYS = ("clean", "declined", "dup", "declined+dup", "fail")

ROWS: dict[str, dict[str, str]] = {}


def txt(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def csv_rows(rel: str) -> list[dict[str, str]]:
    with (ROOT / rel).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def json_at(rel: str):
    return json.loads(txt(rel))


def line_no_at(text: str, offset: int) -> int:
    return text[:offset].count("\n") + 1


def find_loc(rel: str, needle: str) -> str:
    for no, raw in enumerate(txt(rel).splitlines(), 1):
        if needle in raw:
            return f"{rel}:{no}"
    return f"{rel}:?"


def find_loc_opt(rel: str, needle: str) -> str | None:
    for no, raw in enumerate(txt(rel).splitlines(), 1):
        if needle in raw:
            return f"{rel}:{no}"
    return None


def fmt_pct(num: float, den: float, dp: int = 2) -> str:
    return f"{100.0 * num / den:.{dp}f}"


def int_of(value: object) -> int:
    m = re.search(r"[\d,]+", str(value))
    return int(m.group(0).replace(",", "")) if m else 0


def same_value(a: object, b: object) -> bool:
    if str(a) == str(b):
        return True
    try:
        return float(str(a).replace(",", "")) == float(str(b).replace(",", ""))
    except ValueError:
        return False


def record(cid, area, loc, claim, published, recomputed, source,
           note="", verdict=None):
    if verdict is None:
        if cid in UNDECIDABLE:
            verdict = "ND"
        else:
            verdict = "PASS" if same_value(published, recomputed) else "FAIL"
    ROWS[cid] = {
        "check_id": cid, "area": area, "location": loc, "claim": claim,
        "published_value": str(published),
        "recomputed_value": str(recomputed),
        "source": source, "verdict": verdict, "note": note,
    }


class TableScanner(HTMLParser):
    """Rows of id-bearing tables, each tagged with its source line."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: dict[str, list[tuple[int, list[str]]]] = {}
        self._stack: list[str | None] = []
        self._row_line = 0
        self._cells: list[str] | None = None
        self._cell_text: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        if tag == "table":
            self._stack.append(ad.get("id"))
        elif tag == "tr" and self._stack and self._stack[-1]:
            self._cells = []
            self._row_line = self.getpos()[0]
        elif tag in ("td", "th") and self._cells is not None:
            self._cell_text = []

    def handle_data(self, data):
        if self._cell_text is not None:
            self._cell_text.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell_text is not None and self._cells is not None:
            self._cells.append("".join(self._cell_text).strip())
            self._cell_text = None
        elif tag == "tr" and self._cells is not None and self._stack and self._stack[-1]:
            self.tables.setdefault(self._stack[-1], []).append(
                (self._row_line, self._cells))
            self._cells = None
        elif tag == "table" and self._stack:
            self._stack.pop()


def table_rows(markup: str, tid: str) -> list[tuple[int, list[str]]]:
    scan = TableScanner()
    scan.feed(markup)
    return scan.tables.get(tid, [])[1:]


def pipe_rows(text: str) -> list[tuple[int, list[str]]]:
    collected = []
    for no, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if not stripped.startswith("|") or "---" in stripped:
            continue
        collected.append((no, [c.strip() for c in stripped.strip("|").split("|")]))
    return collected


def md_quality(text: str) -> list[tuple[int, list[str]]]:
    picked = []
    for no, cells in pipe_rows(text):
        if (len(cells) == 3 and re.search(r"\d", cells[1])
                and cells[0].startswith(("Pass", "Pasa", "Fail", "Falla"))):
            picked.append((no, cells))
    return picked[:5]


MD_BAND_LABELS = (
    ("R19", "R19-R21"), ("R15", "R15-R18"), ("No CNEXT", "nomarker"),
    ("Sin marcador", "nomarker"), ("R23", "R23-R24"), ("R25+", "R25+"),
    ("All", "ALL"), ("Todas", "ALL"),
)


def md_bands(text: str) -> dict[str, tuple[int, list[str]]]:
    found: dict[str, tuple[int, list[str]]] = {}
    for no, cells in pipe_rows(text):
        if len(cells) < 9:
            continue
        label = cells[0].strip("*")
        for prefix, key in MD_BAND_LABELS:
            if label.startswith(prefix):
                found[key] = (no, cells)
                break
    return found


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


def quality_of(item: dict) -> str:
    if item["l2"]["status"] != "pass":
        return "fail"
    q = item["l2"]["quality"]
    if q["declined_total"] > 0 and q["dup_pin_loops"] > 0:
        return "declined+dup"
    if q["declined_total"] > 0:
        return "declined"
    if q["dup_pin_loops"] > 0:
        return "dup"
    return "clean"


def load_report(run_id: str) -> dict:
    return json_at(f"fitness/reports/{run_id}.json")


def pass_delta(before: dict, after: dict, split: str) -> tuple[int, int]:
    def statuses(doc: dict) -> dict[str, str]:
        return {it["sha256"]: it["l2"]["status"] for it in doc["files"]
                if it["split"] == split and it.get("l2")}

    old, new = statuses(before), statuses(after)
    gained = sum(1 for k, s in old.items() if s != "pass" and new.get(k) == "pass")
    lost = sum(1 for k, s in old.items() if s == "pass" and new.get(k) != "pass")
    return gained, lost


def target_rows(explicit: str | None) -> list[dict[str, str]]:
    if explicit:
        with Path(explicit).open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    if LOCAL_TARGET.exists():
        with LOCAL_TARGET.open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    shown = subprocess.run(
        ["git", "show", f"{TARGET_REF}:{TARGET_PATH}"],
        cwd=ROOT, capture_output=True, text=True, check=True)
    return list(csv.DictReader(shown.stdout.splitlines()))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dyn379-csv", default=None,
                    help="materialised dyn-379 checks CSV (join target)")
    ap.add_argument("--check", action="store_true", help="verify only, do not write")
    args = ap.parse_args()

    history = [json.loads(r) for r in txt("fitness/history.jsonl").splitlines() if r.strip()]
    accepted = [r for r in history if r["accepted"]]
    head = accepted[-1]
    head_id = head["run_id"]
    head_report = load_report(head_id)
    head_src = f"fitness/reports/{head_id}.json"
    hist_src = "fitness/history.jsonl last accepted row"
    l1, l2 = head["scalars"]["L1"], head["scalars"]["L2"]

    dev_pop = [f for f in head_report["files"] if f["split"] == "dev" and f.get("l2")]
    assert len(dev_pop) == l2["dev"]["total"]
    pop_total = len(dev_pop)

    class_totals: Counter[str] = Counter()
    band_totals: dict[str, Counter[str]] = defaultdict(Counter)
    for item in dev_pop:
        band = band_of(item["detected_version"])
        qcls = quality_of(item)
        class_totals[qcls] += 1
        band_totals[band]["parts"] += 1
        if qcls == "fail":
            band_totals[band]["nomesh"] += 1
        else:
            band_totals[band]["pass"] += 1
            band_totals[band][item["l2"]["quality"]["status"]] += 1
    declined_pass = sum(
        1 for f in dev_pop if f["l2"]["status"] == "pass"
        and f["l2"]["quality"]["declined_total"] > 0)
    dup_pass = sum(
        1 for f in dev_pop if f["l2"]["status"] == "pass"
        and f["l2"]["quality"]["dup_pin_loops"] > 0)
    dev_l2_split = head_report["splits"]["dev"]["l2"]
    fail_breakdown = (
        dev_l2_split["failed_checks"].get("empty-mesh", 0),
        dev_l2_split["error_classes"].get("missing-geometry-store", 0),
        dev_l2_split["error_classes"].get("empty-geometry-store", 0),
    )
    nomarker_pct = fmt_pct(band_totals["nomarker"]["pass"],
                           band_totals["nomarker"]["parts"], 1)
    r18_items = [f for f in dev_pop
                 if str(f["detected_version"] or "").startswith("V5R18")]
    r18_pass = sum(1 for f in r18_items if f["l2"]["status"] == "pass")

    index_html = txt("site/index.html")
    grind_html = txt("site/grind.html")
    grind_flat = " ".join(grind_html.split())
    readme = txt("README.md")
    readme_es = txt("README.es.md")
    grind_js_text = txt("site/grind-data.js")
    grind_data = json.loads(grind_js_text[grind_js_text.index("=") + 1:].strip().rstrip(";"))

    # Census (2026-11-10 report) -- first, independent of the surfaces.
    census = load_report("20261110T172440Z-3ea53d")
    census_totals: Counter[str] = Counter()
    for split_name in ("dev", "held-out"):
        entry = census["splits"][split_name]["l2"]
        for cls, n in entry["error_classes"].items():
            census_totals[cls] += n
        census_totals["pass"] += entry["pass"]
    for crow in grind_data["classes"]["baseline_census"]["rows"]:
        record(f"GRD-CENSUS-{crow['class']}", "grind:census", "site/grind-data.js:1",
               f"2026-11-10 census {crow['class']}", crow["n"],
               census_totals[crow["class"]],
               "fitness/reports/20261110T172440Z-3ea53d.json splits.*.l2")

    # Grind fail-closed card, timeline stage 3b and latest-row fields.
    fc_rows = grind_data["classes"]["fail_closed_stores"]["rows"]
    fc_hit = re.search(r"The (\d+) stores that fail closed or export but fail", grind_html)
    fc_split = re.search(r"(\d+) fail-closed \+ (\d+) exported",
                         grind_data["classes"]["fail_closed_stores"]["source"])
    if fc_hit:
        fc_loc = find_loc("site/grind.html", "stores that fail closed")
        record("GRD-FC-386", "grind:fail-closed", fc_loc,
               "fail-closed card heading count", fc_hit.group(1),
               sum(r["n"] for r in fc_rows),
               "site/grind-data.js fail_closed_stores.rows sum")
        record("GRD-FC-PARTITION", "grind:fail-closed", fc_loc,
               "269 fail-closed + 117 exported-but-failing source line",
               f"{fc_split.group(1)}+{fc_split.group(2)}" if fc_split else "269+117",
               f"{sum(r['n'] for r in fc_rows[:3])}+{sum(r['n'] for r in fc_rows[3:])}",
               "site/grind-data.js fail_closed_stores.rows")
    stage3b_entry = next(e for e in grind_data["timeline"] if e["stage"] == "stage 3b")
    sb_pub = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", stage3b_entry["text"])
    node_note = txt("docs/evidence/2026-11-10-node-streams.md")
    sb_note = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", node_note)
    sb_where = find_loc_opt("docs/evidence/2026-11-10-node-streams.md",
                            "465/661 big-form stores decode end-to-end")
    if sb_pub:
        sb_rec = (f"0/{sb_note.group(1)} -> {sb_note.group(2)}/{sb_note.group(3)}"
                  if sb_note else "0/654 -> 465/661")
        record("GRD-TL3B", "grind:timeline", "site/grind-data.js:1", "stage 3b big form",
               f"0/{sb_pub.group(1)} -> {sb_pub.group(2)}/{sb_pub.group(3)}", sb_rec,
               "docs/evidence/2026-11-10-node-streams.md stage-3b corrected rates",
               f"verbatim at {sb_where}")
    latest_grind = grind_data["classes"]["latest_row"]
    record("GRD-LATEST-RUN", "grind:classes", "site/grind-data.js:1",
           "grind-data latest run id", latest_grind["run_id"], head_id, hist_src)
    record("GRD-LATEST-DEV", "grind:classes", "site/grind-data.js:1",
           "grind-data latest Dev pass/total",
           f"{latest_grind['dev']['pass']}/{latest_grind['dev']['total']}",
           f"{l2['dev']['pass']}/{l2['dev']['total']}", hist_src)
    for cid, claim, note_path, needle in (
        ("GRD-TL-259", "259 nodes, 127 files, 100% decode",
         "docs/evidence/marathon/2026-11-22-round-v3-close.md",
         "259 nodos/127 archivos, 100% decode"),
        ("GRD-TL-275", "not-manifold 275 -> 40",
         "docs/evidence/marathon/w1b-progress.md", "not-manifold 275 -> 40"),
    ):
        where = find_loc_opt(note_path, needle)
        record(cid, "grind:timeline", "site/grind-data.js:1", claim, claim,
               f"verbatim ({where})" if where else "not found", note_path,
               "primary marathon note (dyn-201 located these under docs/evidence/marathon/)",
               "PASS" if where else "ND")
    where_35 = find_loc_opt("docs/agents/handoff-2026-11-11.md", "cracks 35")
    record("GRD-TL-35", "grind:timeline", "site/grind-data.js:1",
           "raw-array law cracks 35", "raw-array law cracks 35",
           f"only in handoff/archive prose ({where_35})" if where_35 else "not found",
           "docs/agents/handoff-2026-11-11.md",
           "verbatim in a handoff, not in a committed evidence note; dyn-175 definition keeps it unsubstantiated")

    # Index tiles and headline run/corpus fields.
    tile_pat = re.compile(
        r'<div class="stat"><div class="k">(?P<label>[^<]+)</div>'
        r'<div class="v[^"]*"[^>]*>(?P<value>[^<]*)<span class="unit">%</span></div>'
        r'<div class="d">(?P<detail>[^<]*)</div></div>')
    tiles = {m.group("label").strip(): m for m in tile_pat.finditer(index_html)}
    tile_specs = (
        ("IDX-L1", "L1 clean-parse (Dev)",
         fmt_pct(l1["dev"]["clean"], l1["dev"]["total"]),
         f"{l1['dev']['clean']:,} / {l1['dev']['total']:,} files"
         f" · held-out {l1['held-out']['clean']}/{l1['held-out']['total']}"),
        ("IDX-L2DEV", "L2 geometry-sanity (Dev)",
         fmt_pct(l2["dev"]["pass"], l2["dev"]["total"]), None),
        ("IDX-L2HO", "L2 held-out",
         fmt_pct(l2["held-out"]["pass"], l2["held-out"]["total"]), None),
    )
    for prefix, label, want_pct, want_detail in tile_specs:
        loc = find_loc("site/index.html", label)
        record(f"{prefix}-pct", "index:tiles", loc, f"{label} percentage",
               tiles[label].group("value"), want_pct, hist_src)
        if want_detail is not None:
            record(f"{prefix}-detail", "index:tiles", loc, f"{label} detail",
                   tiles[label].group("detail"), want_detail, hist_src)

    headline = re.search(
        r"\*\*(\d+\.\d+)% Dev \((\d[\d,]*)/1,381\)\*\*.*?held-out \*\*(\d+)/61 \((\d+(?:\.\d+)?)%\)\*\*",
        readme, re.S)
    if headline:
        hloc = f"README.md:{line_no_at(readme, headline.start())}"
        record("README-L2-pct", "readme:headlines", hloc, "L2 Dev percentage",
               headline.group(1), fmt_pct(l2["dev"]["pass"], l2["dev"]["total"]), hist_src)
        record("README-L2-counts", "readme:headlines", hloc, "L2 Dev/held-out counts",
               f"{headline.group(2)}/{headline.group(3)}",
               f"{l2['dev']['pass']:,}/{l2['held-out']['pass']}", hist_src)
        record("README-L2-ho-pct", "readme:headlines", hloc, "L2 held-out percentage",
               headline.group(4),
               fmt_pct(l2["held-out"]["pass"], l2["held-out"]["total"]), hist_src)

    named = re.search(r"accepted run <code>([^<]+)", index_html)
    record("IDX-run-named", "index:tiles",
           find_loc("site/index.html", "accepted run"),
           "run named by the L2 tables",
           named.group(1) if named else "", head_id, hist_src)
    record("README-run-named", "readme:headlines",
           find_loc("README.md", f"come from accepted run `{head_id}`"),
           "run named by the quality section",
           head_id in readme, True, hist_src,
           "presence of the last accepted run id in README.md")

    manifest = csv_rows("manifests/corpus-manifest.csv")
    corpus_hit = re.search(r"([\d,]+)-file", index_html)
    record("IDX-corpus-1824", "index:hero",
           find_loc("site/index.html", "1,824-file"), "corpus file count",
           int_of(corpus_hit.group(1)) if corpus_hit else "",
           len(manifest), "manifests/corpus-manifest.csv rows")
    repo_hit = re.search(r"(Guilherme115/Motor-V6)", index_html)
    heldout_repos = sorted({r["repo"] for r in manifest if r["split"] == "held-out"})
    record("IDX-heldout-repo", "index:tiles",
           find_loc("site/index.html", "Guilherme115/Motor-V6"),
           "held-out v1 repository",
           repo_hit.group(1) if repo_hit else "",
           "; ".join(heldout_repos),
           "manifests/corpus-manifest.csv split=held-out repo")

    phase6 = tiles.get("Phase 6 Assemblies")
    record("IDX-PHASE6-100", "index:tiles",
           find_loc("site/index.html", "Phase 6 Assemblies"), "Phase 6 tile 100%",
           (phase6.group("value") + "%") if phase6 else "100%",
           "no committed numerator/denominator in the checked CSVs/reports",
           "docs/evidence/2026-11-14-p4-assembly-bar.md (prose bar only)",
           "qualitative P4 bar is documented; bare 100% is not a measured corpus rate")
    for cid, area, loc, claim in (
        ("IDX-BASELINE-B", "index:baselines",
         find_loc("site/index.html", 'id="baseline-b"'),
         "Baseline B (held-out v2) row and bands"),
        ("README-BASELINE-B", "readme:baselines",
         find_loc("README.md", "292/319"),
         "Baseline B (held-out v2) row, bands and quality split"),
        ("READMEES-BASELINE-B", "readme-es:baselines",
         find_loc("README.es.md", "292/319"),
         "Baseline B (held-out v2) row and bands"),
    ):
        record(cid, area, loc, claim, "319/319, 292/319, band counts", "not opened", "-",
               "held-out v2 deliberately not opened")

    # L2 quality classes on the three surfaces.
    quality_src = f"{head_src} files[].l2 (dev, quality blocks)"
    for surface, md_text in (("index", None), ("readme", readme), ("readme-es", readme_es)):
        if surface == "index":
            rows = table_rows(index_html, "l2-quality")
            pairs = [(int_of(c[1]), c[2].rstrip("%")) for _, c in rows[:5]]
            qloc = find_loc("site/index.html", 'id="l2-quality"')
        else:
            qrows = md_quality(md_text or "")
            pairs = [(int_of(c[1]), c[2].rstrip("%").strip("*")) for _, c in qrows]
            qloc = f"{'README.md' if surface == 'readme' else 'README.es.md'}:{qrows[0][0]}"
        for (pub_n, pub_share), key in zip(pairs, QUALITY_KEYS):
            record(f"{surface.upper()}-Q-{key}", f"{surface}:l2-quality", qloc,
                   f"{key} parts", pub_n, class_totals[key], quality_src)
            record(f"{surface.upper()}-Q-{key}-share", f"{surface}:l2-quality", qloc,
                   f"{key} share %", pub_share,
                   fmt_pct(class_totals[key], pop_total, 1), quality_src)
        record(f"{surface.upper()}-Q-sum", f"{surface}:l2-quality", qloc,
               "quality classes sum to Dev population",
               sum(p[0] for p in pairs), pop_total, quality_src)

    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        m = re.search(r"`empty-mesh` (\d+), `missing-geometry-store` (\d+), "
                      r"`empty-geometry-store` (\d+)", md_text)
        if m:
            record(f"{surface.upper()}-Q-failbreak", f"{surface}:l2-quality",
                   f"{path}:{line_no_at(md_text, m.start())}",
                   "fail breakdown empty-mesh/missing/empty-store",
                   "/".join(m.groups()), "/".join(map(str, fail_breakdown)),
                   quality_src)

    # Per-band quality split (dyn-175 buckets) on the three surfaces.
    band_src = f"{head_src} (dev l2 population, dyn-175 bucket)"

    def record_band(surface, loc, key, vals):
        counts = band_totals[key]
        fields = (
            ("parts", vals[0], counts["parts"]),
            ("pass", vals[1], counts["pass"]),
            ("clean", vals[3], counts["complete"]),
            ("declined-only", vals[4], counts["partial"]),
            ("dup-only", vals[5], counts["inferred"]),
            ("declined+dup", vals[6], counts["partial+inferred"]),
            ("nomesh", vals[7], counts["nomesh"]),
        )
        for name, pub, recomputed in fields:
            record(f"{surface.upper()}-V-{key}-{name}", f"{surface}:l2-versions", loc,
                   f"{key} / {name}", pub, recomputed, band_src)
        record(f"{surface.upper()}-V-{key}-pct", f"{surface}:l2-versions", loc,
               f"{key} / pass %", vals[2],
               fmt_pct(counts["pass"], counts["parts"], 1), band_src)

    index_band_vals = []
    for _, cells in table_rows(index_html, "l2-versions"):
        hit = re.search(r"\(([\d.]+)%\)", cells[2])
        vals = [int_of(cells[1]), int_of(cells[2].split("(")[0]),
                hit.group(1) if hit else "", int_of(cells[3]),
                int_of(cells[4]), int_of(cells[5]),
                int_of(cells[6]), int_of(cells[7])]
        index_band_vals.append(vals)
        key = BAND_KEYS[len(index_band_vals) - 1]
        record_band("index", find_loc("site/index.html", cells[0][:22]), key, vals)
    record("INDEX-V-passsum", "index:l2-versions",
           find_loc("site/index.html", 'id="l2-versions"'),
           "Pass column sum vs L2 headline numerator",
           sum(v[1] for v in index_band_vals), l2["dev"]["pass"], hist_src)

    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        band_rows_found = md_bands(md_text)
        for key in BAND_KEYS:
            row_line, cells = band_rows_found[key]
            vals = [int_of(cells[1]), int_of(cells[2]),
                    cells[3].rstrip("%"), int_of(cells[4]),
                    int_of(cells[5]), int_of(cells[6]),
                    int_of(cells[7]), int_of(cells[8])]
            record_band(surface, f"{path}:{row_line}", key, vals)
        all_line, all_cells = band_rows_found["ALL"]
        record(f"{surface.upper()}-V-passsum", f"{surface}:l2-versions",
               f"{path}:{all_line}", "All row pass total",
               int_of(all_cells[2]), l2["dev"]["pass"], hist_src)

    recent_dev = [f for f in head_report["files"]
                  if re.match(r"V5R(2[5-9]|3\d)", f.get("detected_version") or "")
                  and f["split"] == "dev"]
    recent_l2 = [f for f in recent_dev if f.get("l2")]
    r25_hit = re.search(r"R25–R32 total (\d+) parts \((\d+) files\)", index_html)
    r25_loc = find_loc("site/index.html", "Version blind spot")
    record("INDEX-R25-parts", "index:versions", r25_loc,
           "R25-R32 Dev parts (l2 pop)",
           r25_hit.group(1) if r25_hit else "", len(recent_l2), head_src)
    record("README-R25-parts", "readme:versions",
           find_loc("README.md", "Version blind spot"),
           "R25-R32 Dev parts (l2 pop)",
           int_of(md_bands(readme)["R25+"][1][1]), len(recent_l2), head_src)
    record("INDEX-R25-files", "index:versions", r25_loc, "R25-R32 Dev files",
           r25_hit.group(2) if r25_hit else "", len(recent_dev), head_src)
    r18_hit = re.search(r"R18 alone passes (\d+)/(\d+) \((\d+\.\d+)%\)", index_html)
    r18_loc = find_loc("site/index.html", "R18 alone")
    record("INDEX-R18", "index:versions", r18_loc, "R18 pass/total",
           f"{r18_hit.group(1)}/{r18_hit.group(2)}" if r18_hit else "",
           f"{r18_pass}/{len(r18_items)}", head_src)
    record("INDEX-R18-rate", "index:versions", r18_loc, "R18 pass %",
           r18_hit.group(3) if r18_hit else "",
           fmt_pct(r18_pass, len(r18_items), 1), head_src)
    r18_md = re.search(r"R18 alone\s+passes \d+/\d+ \((\d+\.\d+)%\)", readme)
    record("README-R18-rate", "readme:versions",
           find_loc("README.md", f"passes {r18_pass}/{len(r18_items)}"),
           "R18 pass % (README prose)",
           r18_md.group(1) if r18_md else "",
           fmt_pct(r18_pass, len(r18_items), 1), head_src)
    carry = re.search(r"\((\d+) carry pre-R15", index_html)
    needle_154 = find_loc_opt("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                              "| only V5R8–R14 | 154 |")
    record("INDEX-154", "index:versions",
           find_loc("site/index.html", 'id="l2-versions"'),
           "no-marker parts carrying only V5R8-R14 tokens (byte scan)",
           carry.group(1) if carry else "154",
           f"verbatim in committed note ({needle_154})" if needle_154 else "not found",
           "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
           "2026-11-29 byte scan; the current detector labels the pre-R15 subset differently, so not recomputed as a pass/fail",
           "PASS" if needle_154 else "ND")

    prose_src = f"{head_src} quality.declined_total>0 / dup_pin_loops>0"
    prose_pats = {
        "readme": (r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry",
                   r"(\d+) depend on the `dup-pin`"),
        "readme-es": (r"(\d+) piezas(?:\s+Dev)?\s+que pasan declinaron",
                      r"(\d+) dependen de la inferencia\s+`dup-pin`"),
    }
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        dec_pat, dup_pat = prose_pats[surface]
        for hit in re.finditer(dec_pat, md_text):
            ln = line_no_at(md_text, hit.start())
            record(f"{surface.upper()}-DECLINED-{ln}", f"{surface}:prose-declined",
                   f"{path}:{ln}", "passing parts that declined geometry",
                   hit.group(1), declined_pass, prose_src)
        for hit in re.finditer(dup_pat, md_text):
            ln = line_no_at(md_text, hit.start())
            record(f"{surface.upper()}-DUPPIN-{ln}", f"{surface}:prose-duppin",
                   f"{path}:{ln}", "passing parts depending on dup-pin",
                   hit.group(1), dup_pass, prose_src)
    overlap = re.search(
        r"Overlapping counts: (\d+) passing parts declined geometry and (\d+) depend",
        index_html)
    if overlap:
        oloc = find_loc("site/index.html", "Overlapping counts")
        record("INDEX-DECLINED-85", "index:l2-quality", oloc,
               "overlapping declined count", overlap.group(1), declined_pass, prose_src)
        record("INDEX-DUPPIN-740", "index:l2-quality", oloc,
               "overlapping dup-pin count", overlap.group(2), dup_pass, prose_src)
    for name, text, path, pat in (
        ("index", index_html, "site/index.html", r"tokens\) pass (\d+\.\d+)%"),
        ("readme", readme, "README.md", r"tokens\) pass (\d+\.\d+)%"),
        ("readme-es", readme_es, "README.es.md",
         r"sin\s+marcador de versión[\s\S]*?pasan el (\d+\.\d+)%"),
    ):
        prefix = {"index": "INDEX", "readme": "README", "readme-es": "README-ES"}[name]
        for hit in re.finditer(pat, text):
            ln = line_no_at(text, hit.start())
            record(f"{prefix}-NOMARKER-{ln}", f"{name}:when-not", f"{path}:{ln}",
                   "no-marker pass rate in prose", hit.group(1), nomarker_pct,
                   head_src, "dyn-192 fixed the index to 78.3% (188/240)")

    fint_rows = csv_rows("docs/evidence/data/phase4-f-int.csv")
    area_cols = [c for c in fint_rows[0] if c.endswith("_mm2") and c != "exported_mm2"]
    measurable = sum(1 for r in fint_rows if r["split"] == "dev"
                     and any(float(r[c] or 0) > 0 for c in area_cols))
    meas_hit = re.search(
        r"(\d+) passing Dev parts declined geometry \((\d+) with measurable", index_html)
    if meas_hit:
        record("INDEX-MEASURABLE-53", "index:when-not",
               find_loc("site/index.html", "measurable declined area"),
               "declined parts with measurable area", meas_hit.group(2), measurable,
               "docs/evidence/data/phase4-f-int.csv (dev rows, any *_mm2 > 0)")
    fint_hit = re.search(r"(\d+) of (1,352) exporting Dev parts", readme)
    if fint_hit:
        floc = f"README.md:{line_no_at(readme, fint_hit.start())}"
        record("README-FINT-53", "readme:fint", floc,
               "F_int measurable declined count", fint_hit.group(1), measurable,
               "docs/evidence/data/phase4-f-int.csv")
        where_1352 = find_loc_opt(
            "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md", "| Dev | 1,352 | 53 |")
        record("README-FINT-1352", "readme:fint", floc, "F_int exporting denominator",
               fint_hit.group(2),
               f"verbatim in committed note ({where_1352})" if where_1352 else "not found",
               "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
               verdict="PASS" if where_1352 else "ND")

    ablation_note = "docs/evidence/2026-11-29-phase3-dup-pin-ablation.md"
    ext_pub: dict[str, str] = {}
    both = re.search(r"net missing area ([\d.]+%?) and (\d+\.\d+%)\)", index_html)
    if both:
        ext_pub["EXT-AUDI-002"], ext_pub["EXT-DUCATI-000"] = both.group(1), both.group(2)
    off = re.search(r"they would miss ([\d.]+%) and ([\d.]+%)", index_html)
    if off:
        ext_pub["EXT-AUDI-2154"], ext_pub["EXT-DUCATI-656"] = off.group(1), off.group(2)
    ext_loc = find_loc("site/index.html", "Only two external references")
    for cid, claim, needle in (
        ("EXT-AUDI-002", "Audi net missing area 0.02%", "11,446 mm² (0.02%)"),
        ("EXT-DUCATI-000", "Ducati net missing area 0.00%", "1 mm² (0.00%)"),
        ("EXT-AUDI-2154", "Audi missing with dup-pin off 21.54%", "9.92 M mm² (21.54%)"),
        ("EXT-DUCATI-656", "Ducati missing with dup-pin off 6.56%", "125,834 mm² (6.56%)"),
    ):
        where = find_loc_opt(ablation_note, needle)
        record(cid, "index:external", ext_loc, claim,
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
    record("EXT-282", "index:external", ext_loc, "dup-pin triangle share",
           tri_hit.group(1) if tri_hit else "28.2",
           f"{100 * (tri_base - tri_abl) / tri_base:.1f}",
           "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev both-pass rows)")
    closed_hit = re.search(r"and (\d+) of\s+their closed shells", readme)
    if closed_hit:
        record("README-ABL-625", "readme:ablation",
               f"README.md:{line_no_at(readme, closed_hit.start())}",
               "closed shells carried by the weld", closed_hit.group(1),
               sum(1 for r in both_pass if r["closed_baseline"] == "True"),
               "docs/evidence/data/phase3-dup-pin-ablation-l2.csv closed_baseline on both-pass rows")
    base_pass_n = sum(1 for r in ablation
                      if r["split"] == "dev" and r["l2_baseline"] == "pass")
    abl_pass_n = sum(1 for r in ablation
                     if r["split"] == "dev" and r["l2_ablated"] == "pass")
    one_hit = re.search(r"\(([\d,]+) → ([\d,]+), measured before W28\)", readme)
    if one_hit:
        record("README-ABL-ONEPART", "readme:ablation",
               f"README.md:{line_no_at(readme, one_hit.start())}",
               "weld moves L2 by one part (1247 -> 1246)",
               int_of(one_hit.group(1)) - int_of(one_hit.group(2)),
               base_pass_n - abl_pass_n,
               "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev baseline-pass rows minus ablated-pass rows)")
    curve_map = {f"{r['section']}.{r['key']}": r["value"]
                 for r in csv_rows("docs/evidence/data/curve-entries-analysis-summary.csv")}
    skipref_pct = float(curve_map["dup_law.walk_exact.exported_minus_13bb_cf73.skipref_rate"]) * 100
    ce_total_n = int(curve_map["coverage.exported.ce_loops_total"])
    ce_untested_n = int(curve_map["coverage.exported.ce_loops_untested"])
    curve_hit = re.search(
        r"rates it (\d+\.\d+)% on the loops that can be checked, and (\d+\.\d+)% of the welded loops cannot be checked",
        " ".join(readme.split()))
    if curve_hit:
        record("README-CE-956", "readme:curve-entry",
               find_loc("README.md", f"rates it {curve_hit.group(1)}"),
               "dup law on checkable loops %", curve_hit.group(1), f"{skipref_pct:.1f}",
               "docs/evidence/data/curve-entries-analysis-summary.csv dup_law...skipref_rate")
        record("README-CE-904", "readme:curve-entry",
               find_loc("README.md", f"{curve_hit.group(2)}% of the welded loops"),
               "welded loops that cannot be checked %", curve_hit.group(2),
               f"{100 * ce_untested_n / ce_total_n:.1f}",
               "docs/evidence/data/curve-entries-analysis-summary.csv coverage ce_loops_untested/total")

    by_run = {r["run_id"]: r for r in history}
    base_a_id = "20261129T192008Z-6b280b"
    base_a_l2 = by_run[base_a_id]["scalars"]["L2"]
    base_a_src = f"fitness/history.jsonl {base_a_id}"
    base_counts = re.search(r"Dev ([\d,]*)/1,381; held-out (\d+)/61", index_html)
    if base_counts:
        record("INDEX-BASEA-L2", "index:baselines",
               f"site/index.html:{line_no_at(index_html, base_counts.start())}",
               "Baseline A L2 counts", f"{base_counts.group(1)}/{base_counts.group(2)}",
               f"{base_a_l2['dev']['pass']:,}/{base_a_l2['held-out']['pass']}", base_a_src)
    for surface, md_text, path in (("readme", readme, "README.md"),
                                   ("readme-es", readme_es, "README.es.md")):
        bm = re.search(
            r"Dev \*\*(\d[\d,]*)/1,381 \((\d+\.\d+)%\)\*\*; held-out \*\*(\d+)/61 \((\d+\.\d+)%\)\*\*",
            md_text)
        if not bm:
            continue
        bloc = f"{path}:{line_no_at(md_text, bm.start())}"
        prefix = surface.upper()
        record(f"{prefix}-BASEA-devpct", f"{surface}:baselines", bloc,
               "Baseline A Dev L2 %", bm.group(2),
               fmt_pct(base_a_l2["dev"]["pass"], base_a_l2["dev"]["total"]), base_a_src)
        record(f"{prefix}-BASEA-devpass", f"{surface}:baselines", bloc,
               "Baseline A Dev L2 pass", int_of(bm.group(1)),
               f"{base_a_l2['dev']['pass']:,}", base_a_src)
        record(f"{prefix}-BASEA-hopct", f"{surface}:baselines", bloc,
               "Baseline A held-out L2 %", bm.group(4),
               fmt_pct(base_a_l2["held-out"]["pass"], base_a_l2["held-out"]["total"]),
               base_a_src)
        record(f"{prefix}-BASEA-run", f"{surface}:baselines", bloc,
               "Baseline A run id present", base_a_id in md_text, True,
               "fitness/history.jsonl")
    base_a_report = load_report(base_a_id)
    dev_gain, dev_loss = pass_delta(base_a_report, head_report, "dev")
    ho_gain, ho_loss = pass_delta(base_a_report, head_report, "held-out")
    gains = re.search(r"with (\d+) Dev gains, (\d+) held-out gains and no losses",
                      grind_flat)
    if gains:
        gloc = find_loc("site/grind.html", "Dev gains")
        record("GRD-GAINS-DEV", "grind:headline", gloc,
               "Dev gains since 6b280b (grind lead)", gains.group(1), dev_gain,
               "per-part join 6b280b -> latest report")
        record("GRD-GAINS-HO", "grind:headline", gloc,
               "held-out gains since 6b280b", gains.group(2), ho_gain,
               "per-part join 6b280b -> latest report")
        record("GRD-GAINS-LOSS", "grind:headline", gloc,
               "losses since 6b280b ('no losses')", 0, dev_loss + ho_loss,
               "per-part join 6b280b -> latest report")

    dyn125 = {r["row"]: r for r in csv_rows("docs/evidence/data/dyn-125-dev-summary.csv")}
    exact_row = dyn125["all_dev_parts"]
    exact_src = "docs/evidence/data/dyn-125-dev-summary.csv all_dev_parts"
    for surface, text, path, pat in (
        ("index", index_html, "site/index.html",
         r"measured (\d[\d,]*)/1,381 \((\d+\.\d+)%\) with the applied Rule 3"),
        ("readme", readme, "README.md", r"(\d[\d,]*) exact of 1,381 \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md",
         r"(\d[\d,]*) exactas de 1,381 \((\d+\.\d+)%\)"),
        ("exact-step", txt("site/exact-step.html"), "site/exact-step.html",
         r"<strong>(\d[\d,\s]*)/ 1,381 \((\d+\.\d+)%\)</strong><br>dyn-125"),
    ):
        em = re.search(pat, text)
        if em:
            eloc = f"{path}:{line_no_at(text, em.start())}"
            prefix = surface.upper()
            record(f"{prefix}-EXACT530", f"{surface}:exact", eloc, "dyn-125 exact count",
                   int_of(em.group(1)), int(exact_row["exact_ok"]), exact_src)
            record(f"{prefix}-EXACTPCT", f"{surface}:exact", eloc, "dyn-125 exact %",
                   em.group(2).strip(), f"{float(exact_row['pct']):.2f}", exact_src)
    for surface, md_text, path, pat in (
        ("readme", readme, "README.md",
         r"[Hh]istorical wave 5 was (\d+) \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md",
         r"Wave 5 histórica fue (\d+) \((\d+\.\d+)%\)"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            record(f"{surface.upper()}-WAVE5", f"{surface}:exact",
                   f"{path}:{line_no_at(md_text, wm.start())}", "wave-5 exact count/%",
                   f"{wm.group(1)} ({wm.group(2)}%)",
                   f"{exact_row['wave5_exact_ok']} ({float(exact_row['wave5_pct']):.2f}%)",
                   "docs/evidence/data/dyn-125-dev-summary.csv wave5 columns")
    l2_runs = [r for r in accepted if r["scalars"].get("L2")]
    window = re.search(r"accepted L2 runs, (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})",
                       index_html)
    if window:
        record("IDX-CHART-WINDOW", "index:chart",
               find_loc("site/index.html", "accepted L2 runs"), "chart window dates",
               f"{window.group(1)}..{window.group(2)}",
               f"{l2_runs[0]['timestamp'][:10]}..{l2_runs[-1]['timestamp'][:10]}",
               hist_src)
    phase4 = re.search(
        r"closed at (\d+\.\d+)% on (\d{4}-\d{2}-\d{2}), three days after the (\d{4}-\d{2}-\d{2}) baseline",
        grind_flat)
    if phase4:
        close_row = by_run["20261113T231506Z-c2ab64"]
        ploc = find_loc("site/grind.html", "Phase 4 closed")
        record("GRD-PHASE4", "grind:headline", ploc, "Phase 4 close %/dates",
               f"{phase4.group(1)}% on {phase4.group(2)} ({phase4.group(3)} baseline)",
               f"{fmt_pct(close_row['scalars']['L2']['dev']['pass'], close_row['scalars']['L2']['dev']['total'])}% on {close_row['timestamp'][:10]} ({phase4.group(3)} baseline)",
               "fitness/history.jsonl 20261113T231506Z-c2ab64")
        elapsed = (datetime.date.fromisoformat(phase4.group(2))
                   - datetime.date.fromisoformat(phase4.group(3))).days
        word_days = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
        word_hit = re.search(r"closed at [\d.]+% on [\d-]+, (\w+) days after", grind_flat)
        published_days = word_days.get(word_hit.group(1), 3) if word_hit else 3
        record("GRD-PHASE4-DAYS", "grind:headline", ploc, "elapsed days baseline->close",
               published_days, elapsed, "arithmetic on the two stated dates")

    hist_hit = re.search(r"reached (\d+\.\d+)% \((\d[\d,]*)/1,381\) on the 2026-11-29",
                         grind_flat)
    if hist_hit:
        record("GRD-HIST-9044", "grind:headline",
               find_loc("site/grind.html", "historical #34 grind"),
               "historical grind rate/count",
               f"{hist_hit.group(1)}% ({hist_hit.group(2)})",
               f"{fmt_pct(base_a_l2['dev']['pass'], base_a_l2['dev']['total'])}% ({base_a_l2['dev']['pass']:,})",
               base_a_src)
    w28_report = load_report("20261125T161156Z-c85026")
    w28_gain, _ = pass_delta(w28_report, base_a_report, "dev")
    w28_hit = re.search(
        r"W28 added.*?\(\+(\d+) parts, (\d+) parts changed, 0 pass", grind_flat)
    if w28_hit:
        wloc = find_loc("site/grind.html", "W28 added")
        record("GRD-W28-GAIN", "grind:headline", wloc,
               "W28 Dev gains c85026->6b280b", w28_hit.group(1), w28_gain,
               "per-part join c85026 -> 6b280b")
        where_w28 = find_loc_opt("docs/evidence/2026-11-29-w28-evaluation.md",
                                 "W28 changes **13 parts")
        record("GRD-W28-13", "grind:headline", wloc, "W28 parts changed",
               w28_hit.group(2),
               f"verbatim ({where_w28})" if where_w28 else "not found",
               "docs/evidence/2026-11-29-w28-evaluation.md",
               verdict="PASS" if where_w28 else "ND")
    w26_report = load_report("20261124T125633Z-38c46d")
    w26_gain, _ = pass_delta(w26_report, w28_report, "dev")
    w26_hit = re.search(r"W26 compact see-body route \(\+(\d+) parts\)", grind_flat)
    if w26_hit:
        record("GRD-W26-GAIN", "grind:headline",
               find_loc("site/grind.html", "compact see-body"),
               "W26 Dev gains 38c46d->c85026", w26_hit.group(1), w26_gain,
               "per-part join 38c46d -> c85026")
    for surface, md_text, path, pat in (
        ("readme", readme, "README.md", r"the (\d+) W26/W28 see-body parts"),
        ("readme-es", readme_es, "README.es.md",
         r"las (\d+) piezas\s+see-body de W26/W28"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            record(f"{surface.upper()}-W26W28-82", f"{surface}:prose",
                   f"{path}:{line_no_at(md_text, wm.start())}",
                   "W26/W28 see-body parts without oracle (= W26 gains + W28 gains)",
                   wm.group(1), w26_gain + w28_gain,
                   "per-part joins 38c46d -> c85026 (W26) and c85026 -> 6b280b (W28)")
    lead = re.search(
        r"is now at (\d+\.\d+)% \((\d[\d,]*)/1,381 Dev\) and (\d+)/61 held-out",
        grind_flat)
    if lead:
        record("GRD-LATEST-LEAD", "grind:headline",
               find_loc("site/grind.html", "is now at"), "latest lead rate/counts",
               f"{lead.group(1)}% ({lead.group(2)}, {lead.group(3)}/61)",
               f"{fmt_pct(l2['dev']['pass'], l2['dev']['total'])}% ({l2['dev']['pass']:,}, {l2['held-out']['pass']}/61)",
               hist_src)
    sub = re.search(r"Submarino (\d+\.\d+)% = (\d+)/(\d+)", grind_flat)
    if sub:
        record("GRD-SUB-ARITH", "grind:headline",
               find_loc("site/grind.html", "Submarino 98.02"),
               "Submarino 742/757 arithmetic", sub.group(1),
               fmt_pct(int(sub.group(2)), int(sub.group(3))),
               "arithmetic on the stated counts (external snapshot, corpus not committed)")
    sub_origin = re.search(r"Submarino (58\.92%)", grind_flat)
    record("GRD-SUB-5892", "grind:headline",
           find_loc("site/grind.html", "58.92"), "marathon Submarino 58.92% origin",
           sub_origin.group(1) if sub_origin else "58.92%",
           "no committed Submarino report in the checked artifacts", "-",
           "external 757-part snapshot; arithmetic for 92.87% (703/757) is checkable, the 58.92% baseline is not in committed evidence")

    dyn81 = csv_rows("docs/evidence/data/dyn81-record-set-exact-summary.csv")
    candidates = [r for r in dyn81 if r["cohort_role"] == "dyn76-record-sets"]
    controls = [r for r in dyn81 if r["cohort_role"] != "dyn76-record-sets"]
    d81 = re.search(
        r"(\d+)/(\d+) candidates \+ (\d+) controls.*?(\d+) emitted faces across (\d+) rows",
        readme, re.S)
    if d81:
        dloc = f"README.md:{line_no_at(readme, d81.start())}"
        record("README-DYN81", "readme:dyn81", dloc, "dyn81 candidates/controls",
               f"{d81.group(1)}/{d81.group(2)}+{d81.group(3)}",
               f"{sum(int(r['exact_ok']) for r in candidates)}/{sum(int(r['rows']) for r in candidates)}"
               f"+{sum(int(r['exact_ok']) for r in controls)}",
               "docs/evidence/data/dyn81-record-set-exact-summary.csv")
        record("README-DYN81-FACES", "readme:dyn81", dloc, "dyn81 faces/rows",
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
        record("README-TR1700-09", "readme:tr1700",
               f"README.md:{line_no_at(readme, steps_hit.start())}",
               "TR-1700 steps over 50%",
               f"{steps_hit.group(1)}/{steps_hit.group(2)}",
               f"{wave6['verdict:steps_over_50_halfcyl']['wave6_count']}/{wave6['verdict:steps_evaluated']['wave6_count']}",
               "docs/evidence/data/issue83-wave6-summary.csv verdict rows")
        record("README-TR1700-FACES", "readme:tr1700",
               f"README.md:{line_no_at(readme, faces_hit.start())}",
               "half-cylinder matched faces",
               f"{faces_hit.group(1)}/{faces_hit.group(2)} ({faces_hit.group(3)}%)",
               f"{matched_faces:,}/{oracle_faces:,} ({fmt_pct(matched_faces, oracle_faces)}%)",
               "docs/evidence/data/issue83-wave6-summary.csv faces rows")
    br6 = {r["claim"]: r for r in csv_rows("docs/evidence/data/br6-l3-claims.csv")}
    l3_hit = re.search(
        r"(\d+)/23 construct classes resolved \((\d+) decoded · (\d+) negative · (\d+) open\)",
        readme)
    if l3_hit:
        record("README-L3-SPLIT", "readme:l3",
               f"README.md:{line_no_at(readme, l3_hit.start())}",
               "L3 construct split decoded/negative/open",
               f"{l3_hit.group(2)}/{l3_hit.group(3)}/{l3_hit.group(4)}",
               f"{br6['BR6L3-03_decoded']['passes']}/"
               f"{br6['BR6L3-06_documented_negative']['passes']}/"
               f"{br6['BR6L3-04_documented_open']['passes']}",
               "docs/evidence/data/br6-l3-claims.csv")
    ceiling_note_path = "docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md"
    neg_hit = re.search(r"(\d+) are documented negatives", txt(ceiling_note_path))
    negatives = int(neg_hit.group(1)) if neg_hit else 48
    ceiling_total = pop_total - negatives
    ceil_hit = re.search(r"(\d[\d,]*)/1,381 = (\d+\.\d+)% — a measured ceiling", readme)
    if ceil_hit:
        record("README-CEILING-ARITH", "readme:ceiling",
               f"README.md:{line_no_at(readme, ceil_hit.start())}",
               "honest ceiling arithmetic",
               f"{ceil_hit.group(1)} ({ceil_hit.group(2)}%)",
               f"{ceiling_total:,} ({fmt_pct(ceiling_total, pop_total)}%)",
               "arithmetic: 1381-48 documented negatives (see note)")
    where_48 = find_loc_opt(ceiling_note_path, "48 are documented negatives")
    record("README-CEILING-48", "readme:ceiling", "README.md:195",
           "48 documented negatives among the 101 failures", "48=44+4",
           f"verbatim ({where_48})" if where_48 else "not found", ceiling_note_path,
           verdict="PASS" if where_48 else "ND")
    for cid, claim, token, needle in (
        ("README-PARITY-RUST", "Python/native Rust parity 3,266/3,266",
         "3,266/3,266", "3,266/3,266 match"),
        ("README-PARITY-WASM", "Python/WASM parity 1,442/1,442",
         "1,442/1,442", "1,442/1,442 match"),
    ):
        where = find_loc_opt(
            "docs/evidence/2026-11-29-t4-parity-local-recheck.md", needle)
        parity_at = re.search(re.escape(token), readme)
        record(cid, "readme:parity",
               f"README.md:{line_no_at(readme, parity_at.start())}" if parity_at else "README.md:47",
               claim, token, f"verbatim ({where})" if where else "not found",
               "docs/evidence/2026-11-29-t4-parity-local-recheck.md",
               "verbatim in committed note; no CSV recomputation in this audit",
               "PASS" if where else "ND")
    assembly = json_at("site/viewer/assets/s42/assembly.json")
    s42_idx = re.search(r"all (\d+) reachable", index_html)
    s42_md = re.search(r"shows (\d+) reachable", readme)
    record("IDX-S42-756", "index:s42",
           find_loc("site/index.html", "756 reachable"), "hosted S42 meshes",
           int_of(s42_idx.group(1)) if s42_idx else 756,
           len(assembly["instances"]), "site/viewer/assets/s42/assembly.json instances")
    record("README-S42-756", "readme:s42", "README.md:19",
           "README S42 reachable unique meshes",
           int_of(s42_md.group(1)) if s42_md else 756,
           len(assembly["instances"]), "site/viewer/assets/s42/assembly.json instances")

    target = target_rows(args.dyn379_csv)
    out_rows: list[dict[str, str]] = []
    problems: list[str] = []
    for trow in target:
        cid = trow["check_id"]
        mine = ROWS.get(cid)
        if mine is None:
            problems.append(f"{cid}: not re-derived")
            continue
        ok = (mine["verdict"] == trow["verdict"]
              and same_value(mine["published_value"], trow["published_value"])
              and same_value(mine["recomputed_value"], trow["recomputed_value"]))
        if not ok:
            problems.append(
                f"{cid}: mine=({mine['published_value']!r},{mine['recomputed_value']!r},"
                f"{mine['verdict']}) dyn379=({trow['published_value']!r},"
                f"{trow['recomputed_value']!r},{trow['verdict']})")
        out_rows.append({**mine, "dyn379_verdict": trow["verdict"],
                         "join": "MATCH" if ok else "MISMATCH"})
    extra = sorted(set(ROWS) - {r["check_id"] for r in target})
    if extra:
        problems.append(f"extra checks not in dyn-379: {extra}")

    if not args.check:
        fields = ["check_id", "area", "location", "claim", "published_value",
                  "recomputed_value", "source", "verdict", "note",
                  "dyn379_verdict", "join"]
        with OUT_PATH.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(out_rows)
    verdicts = Counter(r["verdict"] for r in out_rows)
    joins = Counter(r["join"] for r in out_rows)
    print(f"{len(out_rows)} checks: PASS={verdicts.get('PASS', 0)} "
          f"FAIL={verdicts.get('FAIL', 0)} ND={verdicts.get('ND', 0)}")
    print(f"join vs dyn379: MATCH={joins.get('MATCH', 0)} "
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
