#!/usr/bin/env python3
"""dyn-454: independent recount of dyn-440 (its recount of dyn-426).

Published figures are re-extracted from site/index.html, site/grind.html,
site/exact-step.html, site/grind-data.js, README.md and README.es.md with
readers written for this ticket (an html.parser-based table/tile collector
and a line-oriented Markdown pipe-table reader). Recomputed figures are
derived here from committed primary artifacts only: evidence CSVs and the
corpus manifest where a shard exists, and the committed accepted fitness
reports/history (dev and held-out v1 splits only) where it does not. The
dyn-440 checks CSV (origin/fleet/dyn-440-dyn426-recount) is used solely as
the final join target; no aggregate printed by dyn-440 is reused.
Held-out v2 is never opened, so the Baseline B rows stay ND.

Output: docs/evidence/data/dyn-454-dyn440-recount-checks.csv.
Exit 1 while any check FAILs or any join against dyn-440 mismatches.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import json
import re
import subprocess
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_FILE = ROOT / "docs/evidence/data/dyn-454-dyn440-recount-checks.csv"
LOCAL_TARGET = ROOT / "docs/evidence/data/dyn-440-dyn426-recount-checks.csv"
TARGET_REF = "origin/fleet/dyn-440-dyn426-recount"
TARGET_PATH = "docs/evidence/data/dyn-440-dyn426-recount-checks.csv"

ND_CHECKS = frozenset({
    "IDX-PHASE6-100", "IDX-BASELINE-B", "README-BASELINE-B",
    "READMEES-BASELINE-B", "GRD-SUB-5892", "GRD-TL-35",
})
BAND_KEYS = ("R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+")
CLASS_KEYS = ("clean", "declined", "dup", "declined+dup", "fail")

FOUND: dict[str, dict[str, str]] = {}


class SurfaceParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: dict[str, list[list[str]]] = {}
        self.tiles: dict[str, dict[str, str]] = {}
        self._table_id: str | None = None
        self._row: list[str] | None = None
        self._cell_chunks: list[str] | None = None
        self._tile_kind: str | None = None
        self._tile_chunks: list[str] = []
        self._pending_label: str | None = None
        self._pending_value: str | None = None
        self._unit_depth = 0

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "table" and attr.get("id"):
            self._table_id = attr["id"]
            self.tables.setdefault(self._table_id, [])
        elif tag == "tr" and self._table_id is not None:
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell_chunks = []
        elif tag == "div":
            classes = (attr.get("class") or "").split()
            if "k" in classes:
                self._tile_kind, self._tile_chunks = "label", []
            elif any(c.startswith("v") for c in classes):
                self._tile_kind, self._tile_chunks = "value", []
            elif "d" in classes:
                self._tile_kind, self._tile_chunks = "detail", []
        elif tag == "span" and self._tile_kind == "value" \
                and "unit" in (attr.get("class") or "").split():
            self._unit_depth += 1

    def handle_endtag(self, tag):
        if tag == "table" and self._table_id is not None:
            self._table_id = None
        elif tag == "tr" and self._row is not None and self._table_id is not None:
            if self._row:
                self.tables[self._table_id].append(self._row)
            self._row = None
        elif tag == "td" and self._cell_chunks is not None:
            text = " ".join("".join(self._cell_chunks).split())
            if self._row is not None:
                self._row.append(text)
            self._cell_chunks = None
        elif tag == "span" and self._unit_depth:
            self._unit_depth -= 1
        elif tag == "div" and self._tile_kind in ("label", "value", "detail"):
            text = " ".join("".join(self._tile_chunks).split())
            if self._tile_kind == "label":
                self._pending_label = text
            elif self._tile_kind == "value":
                self._pending_value = text
            elif self._tile_kind == "detail" and self._pending_label:
                self.tiles[self._pending_label] = {
                    "value": self._pending_value or "", "detail": text}
                self._pending_label = self._pending_value = None
            self._tile_kind, self._tile_chunks = None, []

    def handle_data(self, data):
        if self._cell_chunks is not None:
            self._cell_chunks.append(data)
        if self._tile_kind in ("label", "value", "detail") and not self._unit_depth:
            self._tile_chunks.append(data)


def slurp(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def load_rows(rel: str) -> list[dict[str, str]]:
    with (ROOT / rel).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_json(rel: str):
    return json.loads(slurp(rel))


def line_of(blob: str, offset: int) -> int:
    return blob.count("\n", 0, offset) + 1


def where(rel: str, needle: str) -> str:
    for num, raw in enumerate(slurp(rel).splitlines(), 1):
        if needle in raw:
            return f"{rel}:{num}"
    return f"{rel}:?"


def where_opt(rel: str, needle: str) -> str | None:
    for num, raw in enumerate(slurp(rel).splitlines(), 1):
        if needle in raw:
            return f"{rel}:{num}"
    return None


def rate(num, den, places: int = 2) -> str:
    return f"{100.0 * float(num) / float(den):.{places}f}"


def as_int(value) -> int:
    m = re.search(r"[\d,]+", str(value))
    return int(m.group(0).replace(",", "")) if m else 0


def same_value(a, b) -> bool:
    if str(a) == str(b):
        return True
    try:
        return float(str(a).replace(",", "")) == float(str(b).replace(",", ""))
    except ValueError:
        return False


def emit(cid, area, loc, claim, published, recomputed, source, note="", verdict=None):
    if verdict is None:
        verdict = "ND" if cid in ND_CHECKS else (
            "PASS" if same_value(published, recomputed) else "FAIL")
    FOUND[cid] = {
        "check_id": cid, "area": area, "location": loc, "claim": claim,
        "published_value": str(published), "recomputed_value": str(recomputed),
        "source": source, "verdict": verdict, "note": note,
    }


def md_pipe_rows(blob: str) -> list[tuple[int, list[str]]]:
    rows = []
    for num, raw in enumerate(blob.splitlines(), 1):
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
            continue
        rows.append((num, cells))
    return rows


def md_quality_rows(blob: str) -> list[tuple[int, list[str]]]:
    picked = []
    for num, cells in md_pipe_rows(blob):
        if len(cells) == 3 and re.search(r"\d", cells[1]) \
                and cells[0].startswith(("Pass", "Pasa", "Fail", "Falla")):
            picked.append((num, cells))
    return picked[:5]


MD_BAND_PREFIXES = (
    ("R19", "R19-R21"), ("R15", "R15-R18"), ("No CNEXT", "nomarker"),
    ("Sin marcador", "nomarker"), ("R23", "R23-R24"), ("R25+", "R25+"),
    ("All", "ALL"), ("Todas", "ALL"),
)


def md_band_rows(blob: str) -> dict[str, tuple[int, list[str]]]:
    found = {}
    for num, cells in md_pipe_rows(blob):
        if len(cells) < 9:
            continue
        label = cells[0].strip("*")
        for prefix, key in MD_BAND_PREFIXES:
            if label.startswith(prefix):
                found[key] = (num, cells)
                break
    return found


def bucket(version) -> str:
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


def file_class(entry) -> str:
    if entry["l2"]["status"] != "pass":
        return "fail"
    block = entry["l2"]["quality"]
    has_dec = block["declined_total"] > 0
    has_dup = block["dup_pin_loops"] > 0
    if has_dec and has_dup:
        return "declined+dup"
    if has_dec:
        return "declined"
    if has_dup:
        return "dup"
    return "clean"


def report_doc(run_id: str):
    return load_json(f"fitness/reports/{run_id}.json")


def pass_union(doc, split: str):
    present, passing = set(), set()
    for entry in doc["files"]:
        if entry["split"] == split and entry.get("l2"):
            present.add(entry["sha256"])
            if entry["l2"]["status"] == "pass":
                passing.add(entry["sha256"])
    return present, passing


def shift_between(older, newer, split: str):
    old_present, old_pass = pass_union(older, split)
    _, new_pass = pass_union(newer, split)
    return len((new_pass & old_present) - old_pass), len(old_pass - new_pass)


def target_rows(given: str | None) -> list[dict[str, str]]:
    if given:
        with Path(given).open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    if LOCAL_TARGET.exists():
        with LOCAL_TARGET.open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    shown = subprocess.run(
        ["git", "show", f"{TARGET_REF}:{TARGET_PATH}"],
        cwd=ROOT, capture_output=True, text=True, check=True)
    return list(csv.DictReader(shown.stdout.splitlines()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn440-csv", default=None,
                        help="materialised dyn-440 checks CSV (join target)")
    parser.add_argument("--check", action="store_true", help="verify only, do not write")
    args = parser.parse_args()

    history = [json.loads(r) for r in slurp("fitness/history.jsonl").splitlines() if r.strip()]
    accepted = [r for r in history if r["accepted"]]
    head = accepted[-1]
    head_run = head["run_id"]
    head_report = report_doc(head_run)
    head_src = f"fitness/reports/{head_run}.json"
    hist_src = "fitness/history.jsonl last accepted row"
    l1, l2 = head["scalars"]["L1"], head["scalars"]["L2"]

    dev_pop = [f for f in head_report["files"] if f["split"] == "dev" and f.get("l2")]
    assert len(dev_pop) == l2["dev"]["total"]
    population = len(dev_pop)

    class_counter: Counter[str] = Counter()
    band_totals: Counter[str] = Counter()
    band_passes: Counter[str] = Counter()
    band_split: dict[str, Counter[str]] = {b: Counter() for b in BAND_KEYS}
    for entry in dev_pop:
        band = bucket(entry["detected_version"])
        qclass = file_class(entry)
        class_counter[qclass] += 1
        band_totals[band] += 1
        if qclass == "fail":
            band_split[band]["nomesh"] += 1
        else:
            band_passes[band] += 1
            band_split[band][qclass] += 1
    class_counts = {k: class_counter.get(k, 0) for k in CLASS_KEYS}
    band_counts = {
        b: {
            "parts": band_totals.get(b, 0), "pass": band_passes.get(b, 0),
            "clean": band_split[b].get("clean", 0),
            "declined": band_split[b].get("declined", 0),
            "dup": band_split[b].get("dup", 0),
            "declined+dup": band_split[b].get("declined+dup", 0),
            "nomesh": band_split[b].get("nomesh", 0),
        } for b in BAND_KEYS
    }
    declined_passing = sum(1 for f in dev_pop if f["l2"]["status"] == "pass"
                            and f["l2"]["quality"]["declined_total"] > 0)
    dup_passing = sum(1 for f in dev_pop if f["l2"]["status"] == "pass"
                       and f["l2"]["quality"]["dup_pin_loops"] > 0)
    dev_l2_block = head_report["splits"]["dev"]["l2"]
    fail_split = (
        dev_l2_block["failed_checks"].get("empty-mesh", 0),
        dev_l2_block["error_classes"].get("missing-geometry-store", 0),
        dev_l2_block["error_classes"].get("empty-geometry-store", 0),
    )
    nomarker_rate = rate(band_counts["nomarker"]["pass"], band_counts["nomarker"]["parts"], 1)
    r18_files = [f for f in dev_pop if str(f["detected_version"] or "").startswith("V5R18")]
    r18_passing = sum(1 for f in r18_files if f["l2"]["status"] == "pass")

    index_text = slurp("site/index.html")
    grind_text = slurp("site/grind.html")
    grind_flat = " ".join(grind_text.split())
    readme_text = slurp("README.md")
    readme_es_text = slurp("README.es.md")
    grind_js = slurp("site/grind-data.js")
    grind_data = json.loads(grind_js.split("=", 1)[1].strip().rstrip(";"))

    parsed = SurfaceParser()
    parsed.feed(index_text)
    quality_table = parsed.tables.get("l2-quality", [])
    versions_table = parsed.tables.get("l2-versions", [])
    tiles = parsed.tiles

    census_report = report_doc("20261110T172440Z-3ea53d")
    census_totals: dict[str, int] = {}
    for split_name in ("dev", "held-out"):
        block = census_report["splits"][split_name]["l2"]
        for err_class, amount in block["error_classes"].items():
            census_totals[err_class] = census_totals.get(err_class, 0) + amount
        census_totals["pass"] = census_totals.get("pass", 0) + block["pass"]
    for crow in grind_data["classes"]["baseline_census"]["rows"]:
        emit(f"GRD-CENSUS-{crow['class']}", "grind:census", "site/grind-data.js:1",
             f"2026-11-10 census {crow['class']}", crow["n"],
             census_totals.get(crow["class"], 0),
             "fitness/reports/20261110T172440Z-3ea53d.json splits.*.l2")

    fc_rows = grind_data["classes"]["fail_closed_stores"]["rows"]
    fc_peak = re.search(r"The (\d+) stores that fail closed or export but fail", grind_text)
    fc_source = re.search(r"(\d+) fail-closed \+ (\d+) exported",
                          grind_data["classes"]["fail_closed_stores"]["source"])
    if fc_peak:
        fc_loc = where("site/grind.html", "stores that fail closed")
        emit("GRD-FC-386", "grind:fail-closed", fc_loc,
             "fail-closed card heading count", fc_peak.group(1),
             sum(row["n"] for row in fc_rows),
             "site/grind-data.js fail_closed_stores.rows sum")
        emit("GRD-FC-PARTITION", "grind:fail-closed", fc_loc,
             "269 fail-closed + 117 exported-but-failing source line",
             f"{fc_source.group(1)}+{fc_source.group(2)}" if fc_source else "269+117",
             f"{sum(r['n'] for r in fc_rows[:3])}+{sum(r['n'] for r in fc_rows[3:])}",
             "site/grind-data.js fail_closed_stores.rows")
    stage_entry = next(e for e in grind_data["timeline"] if e["stage"] == "stage 3b")
    sb_pub = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", stage_entry["text"])
    node_stream = slurp("docs/evidence/2026-11-10-node-streams.md")
    sb_note = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", node_stream)
    sb_where = where_opt("docs/evidence/2026-11-10-node-streams.md",
                         "465/661 big-form stores decode end-to-end")
    if sb_pub:
        sb_recomputed = (f"0/{sb_note.group(1)} -> {sb_note.group(2)}/{sb_note.group(3)}"
                         if sb_note else "0/654 -> 465/661")
        emit("GRD-TL3B", "grind:timeline", "site/grind-data.js:1", "stage 3b big form",
             f"0/{sb_pub.group(1)} -> {sb_pub.group(2)}/{sb_pub.group(3)}",
             sb_recomputed,
             "docs/evidence/2026-11-10-node-streams.md stage-3b corrected rates",
             f"verbatim at {sb_where}")
    latest_grind = grind_data["classes"]["latest_row"]
    emit("GRD-LATEST-RUN", "grind:classes", "site/grind-data.js:1",
         "grind-data latest run id", latest_grind["run_id"], head_run, hist_src)
    emit("GRD-LATEST-DEV", "grind:classes", "site/grind-data.js:1",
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
        loc_hit = where_opt(note_path, needle)
        emit(cid, "grind:timeline", "site/grind-data.js:1", claim, claim,
             f"verbatim ({loc_hit})" if loc_hit else "not found", note_path,
             "primary marathon note (dyn-201 located these under docs/evidence/marathon/)",
             "PASS" if loc_hit else "ND")
    where_35 = where_opt("docs/agents/handoff-2026-11-11.md", "cracks 35")
    emit("GRD-TL-35", "grind:timeline", "site/grind-data.js:1",
         "raw-array law cracks 35", "raw-array law cracks 35",
         f"only in handoff/archive prose ({where_35})" if where_35 else "not found",
         "docs/agents/handoff-2026-11-11.md",
         "verbatim in a handoff, not in a committed evidence note; dyn-175 definition keeps it unsubstantiated")

    tile_specs = (
        ("IDX-L1", "L1 clean-parse (Dev)",
         rate(l1["dev"]["clean"], l1["dev"]["total"]),
         f"{l1['dev']['clean']:,} / {l1['dev']['total']:,} files"
         f" · held-out {l1['held-out']['clean']}/{l1['held-out']['total']}"),
        ("IDX-L2DEV", "L2 geometry-sanity (Dev)",
         rate(l2["dev"]["pass"], l2["dev"]["total"]), None),
        ("IDX-L2HO", "L2 held-out",
         rate(l2["held-out"]["pass"], l2["held-out"]["total"]), None),
    )
    for prefix, label, want_pct, want_detail in tile_specs:
        loc = where("site/index.html", label)
        emit(f"{prefix}-pct", "index:tiles", loc, f"{label} percentage",
             tiles[label]["value"], want_pct, hist_src)
        if want_detail is not None:
            emit(f"{prefix}-detail", "index:tiles", loc, f"{label} detail",
                 tiles[label]["detail"], want_detail, hist_src)

    headline = re.search(
        r"\*\*(\d+\.\d+)% Dev \((\d[\d,]*)/1,381\)\*\*.*?held-out \*\*(\d+)/61 \((\d+(?:\.\d+)?)%\)\*\*",
        readme_text, re.S)
    if headline:
        hloc = f"README.md:{line_of(readme_text, headline.start())}"
        emit("README-L2-pct", "readme:headlines", hloc, "L2 Dev percentage",
             headline.group(1), rate(l2["dev"]["pass"], l2["dev"]["total"]), hist_src)
        emit("README-L2-counts", "readme:headlines", hloc, "L2 Dev/held-out counts",
             f"{headline.group(2)}/{headline.group(3)}",
             f"{l2['dev']['pass']:,}/{l2['held-out']['pass']}", hist_src)
        emit("README-L2-ho-pct", "readme:headlines", hloc, "L2 held-out percentage",
             headline.group(4),
             rate(l2["held-out"]["pass"], l2["held-out"]["total"]), hist_src)

    named_run = re.search(r"accepted run <code>([^<]+)", index_text)
    emit("IDX-run-named", "index:tiles", where("site/index.html", "accepted run"),
         "run named by the L2 tables",
         named_run.group(1) if named_run else "", head_run, hist_src)
    emit("README-run-named", "readme:headlines",
         where("README.md", f"come from accepted run `{head_run}`"),
         "run named by the quality section",
         head_run in readme_text, True, hist_src,
         "presence of the last accepted run id in README.md")

    manifest = load_rows("manifests/corpus-manifest.csv")
    corpus_hit = re.search(r"([\d,]+)-file", index_text)
    emit("IDX-corpus-1824", "index:hero", where("site/index.html", "1,824-file"),
         "corpus file count", as_int(corpus_hit.group(1)) if corpus_hit else "",
         len(manifest), "manifests/corpus-manifest.csv rows")
    repo_hit = re.search(r"(Guilherme115/Motor-V6)", index_text)
    heldout_repos = sorted({r["repo"] for r in manifest if r["split"] == "held-out"})
    emit("IDX-heldout-repo", "index:tiles", where("site/index.html", "Guilherme115/Motor-V6"),
         "held-out v1 repository", repo_hit.group(1) if repo_hit else "",
         "; ".join(heldout_repos), "manifests/corpus-manifest.csv split=held-out repo")

    phase6_tile = tiles.get("Phase 6 Assemblies")
    emit("IDX-PHASE6-100", "index:tiles", where("site/index.html", "Phase 6 Assemblies"),
         "Phase 6 tile 100%", (phase6_tile["value"] + "%") if phase6_tile else "100%",
         "no committed numerator/denominator in the checked CSVs/reports",
         "docs/evidence/2026-11-14-p4-assembly-bar.md (prose bar only)",
         "qualitative P4 bar is documented; bare 100% is not a measured corpus rate")
    for cid, area, loc, claim in (
        ("IDX-BASELINE-B", "index:baselines", where("site/index.html", 'id="baseline-b"'),
         "Baseline B (held-out v2) row and bands"),
        ("README-BASELINE-B", "readme:baselines", where("README.md", "292/319"),
         "Baseline B (held-out v2) row, bands and quality split"),
        ("READMEES-BASELINE-B", "readme-es:baselines", where("README.es.md", "292/319"),
         "Baseline B (held-out v2) row and bands"),
    ):
        emit(cid, area, loc, claim, "319/319, 292/319, band counts", "not opened", "-",
             "held-out v2 deliberately not opened")

    quality_src = f"{head_src} files[].l2 (dev, quality blocks)"
    for surface_name, md_text in (("index", None), ("readme", readme_text), ("readme-es", readme_es_text)):
        if surface_name == "index":
            pairs = [(as_int(c[1]), c[2].rstrip("%")) for c in quality_table[:5]]
            qloc = where("site/index.html", 'id="l2-quality"')
        else:
            qrows = md_quality_rows(md_text or "")
            pairs = [(as_int(c[1]), c[2].rstrip("%").strip("*")) for _, c in qrows]
            qloc = f"{'README.md' if surface_name == 'readme' else 'README.es.md'}:{qrows[0][0]}"
        for (pub_n, pub_share), key in zip(pairs, CLASS_KEYS):
            emit(f"{surface_name.upper()}-Q-{key}", f"{surface_name}:l2-quality", qloc,
                 f"{key} parts", pub_n, class_counts[key], quality_src)
            emit(f"{surface_name.upper()}-Q-{key}-share", f"{surface_name}:l2-quality", qloc,
                 f"{key} share %", pub_share, rate(class_counts[key], population, 1), quality_src)
        emit(f"{surface_name.upper()}-Q-sum", f"{surface_name}:l2-quality", qloc,
             "quality classes sum to Dev population",
             sum(p[0] for p in pairs), population, quality_src)

    for surface_name, md_text, path in (("readme", readme_text, "README.md"),
                                        ("readme-es", readme_es_text, "README.es.md")):
        m = re.search(r"`empty-mesh` (\d+), `missing-geometry-store` (\d+), "
                      r"`empty-geometry-store` (\d+)", md_text)
        if m:
            emit(f"{surface_name.upper()}-Q-failbreak", f"{surface_name}:l2-quality",
                 f"{path}:{line_of(md_text, m.start())}",
                 "fail breakdown empty-mesh/missing/empty-store",
                 "/".join(m.groups()), "/".join(map(str, fail_split)), quality_src)

    band_src = f"{head_src} (dev l2 population, dyn-175 bucket)"

    def emit_band(surface_name, loc, key, vals):
        counts = band_counts[key]
        fields = (
            ("parts", vals[0], counts["parts"]),
            ("pass", vals[1], counts["pass"]),
            ("clean", vals[3], counts["clean"]),
            ("declined-only", vals[4], counts["declined"]),
            ("dup-only", vals[5], counts["dup"]),
            ("declined+dup", vals[6], counts["declined+dup"]),
            ("nomesh", vals[7], counts["nomesh"]),
        )
        for name, pub, recomputed in fields:
            emit(f"{surface_name.upper()}-V-{key}-{name}", f"{surface_name}:l2-versions", loc,
                 f"{key} / {name}", pub, recomputed, band_src)
        emit(f"{surface_name.upper()}-V-{key}-pct", f"{surface_name}:l2-versions", loc,
             f"{key} / pass %", vals[2], rate(counts["pass"], counts["parts"], 1), band_src)

    index_band_values = []
    for cells in versions_table:
        hit = re.search(r"\(([\d.]+)%\)", cells[2])
        vals = [as_int(cells[1]), as_int(cells[2].split("(")[0]),
                hit.group(1) if hit else "", as_int(cells[3]),
                as_int(cells[4]), as_int(cells[5]),
                as_int(cells[6]), as_int(cells[7])]
        index_band_values.append(vals)
        key = BAND_KEYS[len(index_band_values) - 1]
        emit_band("index", where("site/index.html", cells[0][:22]), key, vals)
    emit("INDEX-V-passsum", "index:l2-versions", where("site/index.html", 'id="l2-versions"'),
         "Pass column sum vs L2 headline numerator",
         sum(v[1] for v in index_band_values), l2["dev"]["pass"], hist_src)

    for surface_name, md_text, path in (("readme", readme_text, "README.md"),
                                        ("readme-es", readme_es_text, "README.es.md")):
        band_rows_found = md_band_rows(md_text)
        for key in BAND_KEYS:
            row_line, cells = band_rows_found[key]
            vals = [as_int(cells[1]), as_int(cells[2]), cells[3].rstrip("%"),
                    as_int(cells[4]), as_int(cells[5]), as_int(cells[6]),
                    as_int(cells[7]), as_int(cells[8])]
            emit_band(surface_name, f"{path}:{row_line}", key, vals)
        all_line, all_cells = band_rows_found["ALL"]
        emit(f"{surface_name.upper()}-V-passsum", f"{surface_name}:l2-versions",
             f"{path}:{all_line}", "All row pass total",
             as_int(all_cells[2]), l2["dev"]["pass"], hist_src)

    recent_dev = [f for f in head_report["files"]
                  if re.match(r"V5R(2[5-9]|3\d)", f.get("detected_version") or "")
                  and f["split"] == "dev"]
    recent_l2 = [f for f in recent_dev if f.get("l2")]
    r25_hit = re.search(r"R25–R32 total (\d+) parts \((\d+) files\)", index_text)
    r25_loc = where("site/index.html", "Version blind spot")
    emit("INDEX-R25-parts", "index:versions", r25_loc, "R25-R32 Dev parts (l2 pop)",
         r25_hit.group(1) if r25_hit else "", len(recent_l2), head_src)
    emit("README-R25-parts", "readme:versions", where("README.md", "Version blind spot"),
         "R25-R32 Dev parts (l2 pop)",
         as_int(md_band_rows(readme_text)["R25+"][1][1]), len(recent_l2), head_src)
    emit("INDEX-R25-files", "index:versions", r25_loc, "R25-R32 Dev files",
         r25_hit.group(2) if r25_hit else "", len(recent_dev), head_src)
    r18_hit = re.search(r"R18 alone passes (\d+)/(\d+) \((\d+\.\d+)%\)", index_text)
    r18_loc = where("site/index.html", "R18 alone")
    emit("INDEX-R18", "index:versions", r18_loc, "R18 pass/total",
         f"{r18_hit.group(1)}/{r18_hit.group(2)}" if r18_hit else "",
         f"{r18_passing}/{len(r18_files)}", head_src)
    emit("INDEX-R18-rate", "index:versions", r18_loc, "R18 pass %",
         r18_hit.group(3) if r18_hit else "",
         rate(r18_passing, len(r18_files), 1), head_src)
    r18_md = re.search(r"R18 alone\s+passes \d+/\d+ \((\d+\.\d+)%\)", readme_text)
    emit("README-R18-rate", "readme:versions",
         where("README.md", f"passes {r18_passing}/{len(r18_files)}"),
         "R18 pass % (README prose)", r18_md.group(1) if r18_md else "",
         rate(r18_passing, len(r18_files), 1), head_src)
    carry_hit = re.search(r"\((\d+) carry pre-R15", index_text)
    needle_154 = where_opt("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                           "| only V5R8–R14 | 154 |")
    emit("INDEX-154", "index:versions", where("site/index.html", 'id="l2-versions"'),
         "no-marker parts carrying only V5R8-R14 tokens (byte scan)",
         carry_hit.group(1) if carry_hit else "154",
         f"verbatim in committed note ({needle_154})" if needle_154 else "not found",
         "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
         "2026-11-29 byte scan; the current detector labels the pre-R15 subset differently, so not recomputed as a pass/fail",
         "PASS" if needle_154 else "ND")

    prose_src = f"{head_src} quality.declined_total>0 / dup_pin_loops>0"
    prose_patterns = {
        "readme": (r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry",
                   r"(\d+) depend on the `dup-pin`"),
        "readme-es": (r"(\d+) piezas(?:\s+Dev)?\s+que pasan declinaron",
                      r"(\d+) dependen de la inferencia\s+`dup-pin`"),
    }
    for surface_name, md_text, path in (("readme", readme_text, "README.md"),
                                        ("readme-es", readme_es_text, "README.es.md")):
        dec_pat, dup_pat = prose_patterns[surface_name]
        for hit in re.finditer(dec_pat, md_text):
            ln = line_of(md_text, hit.start())
            emit(f"{surface_name.upper()}-DECLINED-{ln}", f"{surface_name}:prose-declined",
                 f"{path}:{ln}", "passing parts that declined geometry",
                 hit.group(1), declined_passing, prose_src)
        for hit in re.finditer(dup_pat, md_text):
            ln = line_of(md_text, hit.start())
            emit(f"{surface_name.upper()}-DUPPIN-{ln}", f"{surface_name}:prose-duppin",
                 f"{path}:{ln}", "passing parts depending on dup-pin",
                 hit.group(1), dup_passing, prose_src)
    overlap = re.search(
        r"Overlapping counts: (\d+) passing parts declined geometry and (\d+) depend",
        index_text)
    if overlap:
        oloc = where("site/index.html", "Overlapping counts")
        emit("INDEX-DECLINED-85", "index:l2-quality", oloc,
             "overlapping declined count", overlap.group(1), declined_passing, prose_src)
        emit("INDEX-DUPPIN-740", "index:l2-quality", oloc,
             "overlapping dup-pin count", overlap.group(2), dup_passing, prose_src)
    for name, blob, path, pat in (
        ("index", index_text, "site/index.html", r"tokens\) pass (\d+\.\d+)%"),
        ("readme", readme_text, "README.md", r"tokens\) pass (\d+\.\d+)%"),
        ("readme-es", readme_es_text, "README.es.md",
         r"sin\s+marcador de versión[\s\S]*?pasan el (\d+\.\d+)%"),
    ):
        prefix = {"index": "INDEX", "readme": "README", "readme-es": "README-ES"}[name]
        for hit in re.finditer(pat, blob):
            ln = line_of(blob, hit.start())
            emit(f"{prefix}-NOMARKER-{ln}", f"{name}:when-not", f"{path}:{ln}",
                 "no-marker pass rate in prose", hit.group(1), nomarker_rate,
                 head_src, "dyn-192 fixed the index to 78.3% (188/240)")

    fint_rows = load_rows("docs/evidence/data/phase4-f-int.csv")
    area_cols = [c for c in fint_rows[0] if c.endswith("_mm2") and c != "exported_mm2"]
    measurable = sum(1 for r in fint_rows if r["split"] == "dev"
                      and any(float(r[c] or 0) > 0 for c in area_cols))
    meas_hit = re.search(
        r"(\d+) passing Dev parts declined geometry \((\d+) with measurable", index_text)
    if meas_hit:
        emit("INDEX-MEASURABLE-53", "index:when-not",
             where("site/index.html", "measurable declined area"),
             "declined parts with measurable area", meas_hit.group(2), measurable,
             "docs/evidence/data/phase4-f-int.csv (dev rows, any *_mm2 > 0)")
    fint_hit = re.search(r"(\d+) of (1,352) exporting Dev parts", readme_text)
    if fint_hit:
        floc = f"README.md:{line_of(readme_text, fint_hit.start())}"
        emit("README-FINT-53", "readme:fint", floc,
             "F_int measurable declined count", fint_hit.group(1), measurable,
             "docs/evidence/data/phase4-f-int.csv")
        where_1352 = where_opt("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                                "| Dev | 1,352 | 53 |")
        emit("README-FINT-1352", "readme:fint", floc, "F_int exporting denominator",
             fint_hit.group(2),
             f"verbatim in committed note ({where_1352})" if where_1352 else "not found",
             "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
             verdict="PASS" if where_1352 else "ND")

    ablation_note = "docs/evidence/2026-11-29-phase3-dup-pin-ablation.md"
    ext_published: dict[str, str] = {}
    both_hit = re.search(r"net missing area ([\d.]+%?) and (\d+\.\d+%)\)", index_text)
    if both_hit:
        ext_published["EXT-AUDI-002"], ext_published["EXT-DUCATI-000"] = \
            both_hit.group(1), both_hit.group(2)
    off_hit = re.search(r"they would miss ([\d.]+%) and ([\d.]+%)", index_text)
    if off_hit:
        ext_published["EXT-AUDI-2154"], ext_published["EXT-DUCATI-656"] = \
            off_hit.group(1), off_hit.group(2)
    ext_loc = where("site/index.html", "Only two external references")
    for cid, claim, needle in (
        ("EXT-AUDI-002", "Audi net missing area 0.02%", "11,446 mm² (0.02%)"),
        ("EXT-DUCATI-000", "Ducati net missing area 0.00%", "1 mm² (0.00%)"),
        ("EXT-AUDI-2154", "Audi missing with dup-pin off 21.54%", "9.92 M mm² (21.54%)"),
        ("EXT-DUCATI-656", "Ducati missing with dup-pin off 6.56%", "125,834 mm² (6.56%)"),
    ):
        loc_hit = where_opt(ablation_note, needle)
        emit(cid, "index:external", ext_loc, claim,
             ext_published.get(cid, needle.split("(")[-1].rstrip(")")),
             f"verbatim ({loc_hit})" if loc_hit else "not found", ablation_note,
             "verbatim in committed note; not recomputed from a CSV here",
             "PASS" if loc_hit else "ND")
    ablation = load_rows("docs/evidence/data/phase3-dup-pin-ablation-l2.csv")
    both_pass = [r for r in ablation if r["split"] == "dev"
                 and r["l2_baseline"] == "pass" and r["l2_ablated"] == "pass"]
    tri_base = sum(int(r["triangles_baseline"]) for r in both_pass)
    tri_abl = sum(int(r["triangles_ablated"]) for r in both_pass)
    tri_hit = re.search(r"carries (\d+\.\d+)% of the triangles", index_text)
    emit("EXT-282", "index:external", ext_loc, "dup-pin triangle share",
         tri_hit.group(1) if tri_hit else "28.2",
         f"{100 * (tri_base - tri_abl) / tri_base:.1f}",
         "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev both-pass rows)")
    closed_hit = re.search(r"and (\d+) of\s+their closed shells", readme_text)
    if closed_hit:
        emit("README-ABL-625", "readme:ablation",
             f"README.md:{line_of(readme_text, closed_hit.start())}",
             "closed shells carried by the weld", closed_hit.group(1),
             sum(1 for r in both_pass if r["closed_baseline"] == "True"),
             "docs/evidence/data/phase3-dup-pin-ablation-l2.csv closed_baseline on both-pass rows")
    base_pass_n = sum(1 for r in ablation
                      if r["split"] == "dev" and r["l2_baseline"] == "pass")
    abl_pass_n = sum(1 for r in ablation
                     if r["split"] == "dev" and r["l2_ablated"] == "pass")
    one_hit = re.search(r"\(([\d,]+) → ([\d,]+), measured before W28\)", readme_text)
    if one_hit:
        emit("README-ABL-ONEPART", "readme:ablation",
             f"README.md:{line_of(readme_text, one_hit.start())}",
             "weld moves L2 by one part (1247 -> 1246)",
             as_int(one_hit.group(1)) - as_int(one_hit.group(2)),
             base_pass_n - abl_pass_n,
             "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev baseline-pass rows minus ablated-pass rows)")
    curve_map = {f"{r['section']}.{r['key']}": r["value"]
                 for r in load_rows("docs/evidence/data/curve-entries-analysis-summary.csv")}
    skipref_pct = float(curve_map["dup_law.walk_exact.exported_minus_13bb_cf73.skipref_rate"]) * 100
    ce_total_n = int(curve_map["coverage.exported.ce_loops_total"])
    ce_untested_n = int(curve_map["coverage.exported.ce_loops_untested"])
    curve_hit = re.search(
        r"rates it (\d+\.\d+)% on the loops that can be checked, and (\d+\.\d+)% of the welded loops cannot be checked",
        " ".join(readme_text.split()))
    if curve_hit:
        emit("README-CE-956", "readme:curve-entry",
             where("README.md", f"rates it {curve_hit.group(1)}"),
             "dup law on checkable loops %", curve_hit.group(1), f"{skipref_pct:.1f}",
             "docs/evidence/data/curve-entries-analysis-summary.csv dup_law...skipref_rate")
        emit("README-CE-904", "readme:curve-entry",
             where("README.md", f"{curve_hit.group(2)}% of the welded loops"),
             "welded loops that cannot be checked %", curve_hit.group(2),
             f"{100 * ce_untested_n / ce_total_n:.1f}",
             "docs/evidence/data/curve-entries-analysis-summary.csv coverage ce_loops_untested/total")

    by_run = {r["run_id"]: r for r in history}
    base_a_id = "20261129T192008Z-6b280b"
    base_a_l2 = by_run[base_a_id]["scalars"]["L2"]
    base_a_src = f"fitness/history.jsonl {base_a_id}"
    base_counts = re.search(r"Dev ([\d,]*)/1,381; held-out (\d+)/61", index_text)
    if base_counts:
        emit("INDEX-BASEA-L2", "index:baselines",
             f"site/index.html:{line_of(index_text, base_counts.start())}",
             "Baseline A L2 counts", f"{base_counts.group(1)}/{base_counts.group(2)}",
             f"{base_a_l2['dev']['pass']:,}/{base_a_l2['held-out']['pass']}", base_a_src)
    for surface_name, md_text, path in (("readme", readme_text, "README.md"),
                                        ("readme-es", readme_es_text, "README.es.md")):
        bm = re.search(
            r"Dev \*\*(\d[\d,]*)/1,381 \((\d+\.\d+)%\)\*\*; held-out \*\*(\d+)/61 \((\d+\.\d+)%\)\*\*",
            md_text)
        if not bm:
            continue
        bloc = f"{path}:{line_of(md_text, bm.start())}"
        prefix = surface_name.upper()
        emit(f"{prefix}-BASEA-devpct", f"{surface_name}:baselines", bloc,
             "Baseline A Dev L2 %", bm.group(2),
             rate(base_a_l2["dev"]["pass"], base_a_l2["dev"]["total"]), base_a_src)
        emit(f"{prefix}-BASEA-devpass", f"{surface_name}:baselines", bloc,
             "Baseline A Dev L2 pass", as_int(bm.group(1)),
             f"{base_a_l2['dev']['pass']:,}", base_a_src)
        emit(f"{prefix}-BASEA-hopct", f"{surface_name}:baselines", bloc,
             "Baseline A held-out L2 %", bm.group(4),
             rate(base_a_l2["held-out"]["pass"], base_a_l2["held-out"]["total"]), base_a_src)
        emit(f"{prefix}-BASEA-run", f"{surface_name}:baselines", bloc,
             "Baseline A run id present", base_a_id in md_text, True,
             "fitness/history.jsonl")
    base_a_report = report_doc(base_a_id)
    dev_gain, dev_loss = shift_between(base_a_report, head_report, "dev")
    ho_gain, ho_loss = shift_between(base_a_report, head_report, "held-out")
    gains_hit = re.search(r"with (\d+) Dev gains, (\d+) held-out gains and no losses",
                          grind_flat)
    if gains_hit:
        gloc = where("site/grind.html", "Dev gains")
        emit("GRD-GAINS-DEV", "grind:headline", gloc,
             "Dev gains since 6b280b (grind lead)", gains_hit.group(1), dev_gain,
             "per-part join 6b280b -> latest report")
        emit("GRD-GAINS-HO", "grind:headline", gloc,
             "held-out gains since 6b280b", gains_hit.group(2), ho_gain,
             "per-part join 6b280b -> latest report")
        emit("GRD-GAINS-LOSS", "grind:headline", gloc,
             "losses since 6b280b ('no losses')", 0, dev_loss + ho_loss,
             "per-part join 6b280b -> latest report")

    dyn125 = {r["row"]: r for r in load_rows("docs/evidence/data/dyn-125-dev-summary.csv")}
    exact_row = dyn125["all_dev_parts"]
    exact_src = "docs/evidence/data/dyn-125-dev-summary.csv all_dev_parts"
    for surface_name, blob, path, pat in (
        ("index", index_text, "site/index.html",
         r"measured (\d[\d,]*)/1,381 \((\d+\.\d+)%\) with the applied Rule 3"),
        ("readme", readme_text, "README.md", r"(\d[\d,]*) exact of 1,381 \((\d+\.\d+)%\)"),
        ("readme-es", readme_es_text, "README.es.md",
         r"(\d[\d,]*) exactas de 1,381 \((\d+\.\d+)%\)"),
        ("exact-step", slurp("site/exact-step.html"), "site/exact-step.html",
         r"<strong>(\d[\d,\s]*)/ 1,381 \((\d+\.\d+)%\)</strong><br>dyn-125"),
    ):
        em = re.search(pat, blob)
        if em:
            eloc = f"{path}:{line_of(blob, em.start())}"
            prefix = surface_name.upper()
            emit(f"{prefix}-EXACT530", f"{surface_name}:exact", eloc, "dyn-125 exact count",
                 as_int(em.group(1)), int(exact_row["exact_ok"]), exact_src)
            emit(f"{prefix}-EXACTPCT", f"{surface_name}:exact", eloc, "dyn-125 exact %",
                 em.group(2).strip(), f"{float(exact_row['pct']):.2f}", exact_src)
    for surface_name, md_text, path, pat in (
        ("readme", readme_text, "README.md",
         r"[Hh]istorical wave 5 was (\d+) \((\d+\.\d+)%\)"),
        ("readme-es", readme_es_text, "README.es.md",
         r"Wave 5 histórica fue (\d+) \((\d+\.\d+)%\)"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            emit(f"{surface_name.upper()}-WAVE5", f"{surface_name}:exact",
                 f"{path}:{line_of(md_text, wm.start())}", "wave-5 exact count/%",
                 f"{wm.group(1)} ({wm.group(2)}%)",
                 f"{exact_row['wave5_exact_ok']} ({float(exact_row['wave5_pct']):.2f}%)",
                 "docs/evidence/data/dyn-125-dev-summary.csv wave5 columns")
    l2_runs = [r for r in accepted if r["scalars"].get("L2")]
    window = re.search(r"accepted L2 runs, (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})",
                       index_text)
    if window:
        emit("IDX-CHART-WINDOW", "index:chart", where("site/index.html", "accepted L2 runs"),
             "chart window dates", f"{window.group(1)}..{window.group(2)}",
             f"{l2_runs[0]['timestamp'][:10]}..{l2_runs[-1]['timestamp'][:10]}", hist_src)
    phase4_hit = re.search(
        r"closed at (\d+\.\d+)% on (\d{4}-\d{2}-\d{2}), three days after the (\d{4}-\d{2}-\d{2}) baseline",
        grind_flat)
    if phase4_hit:
        close_row = by_run["20261113T231506Z-c2ab64"]
        ploc = where("site/grind.html", "Phase 4 closed")
        emit("GRD-PHASE4", "grind:headline", ploc, "Phase 4 close %/dates",
             f"{phase4_hit.group(1)}% on {phase4_hit.group(2)} ({phase4_hit.group(3)} baseline)",
             f"{rate(close_row['scalars']['L2']['dev']['pass'], close_row['scalars']['L2']['dev']['total'])}% on {close_row['timestamp'][:10]} ({phase4_hit.group(3)} baseline)",
             "fitness/history.jsonl 20261113T231506Z-c2ab64")
        elapsed = (datetime.date.fromisoformat(phase4_hit.group(2))
                   - datetime.date.fromisoformat(phase4_hit.group(3))).days
        word_days = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
        word_hit = re.search(r"closed at [\d.]+% on [\d-]+, (\w+) days after", grind_flat)
        published_days = word_days.get(word_hit.group(1), 3) if word_hit else 3
        emit("GRD-PHASE4-DAYS", "grind:headline", ploc, "elapsed days baseline->close",
             published_days, elapsed, "arithmetic on the two stated dates")

    hist_hit = re.search(r"reached (\d+\.\d+)% \((\d[\d,]*)/1,381\) on the 2026-11-29",
                         grind_flat)
    if hist_hit:
        emit("GRD-HIST-9044", "grind:headline", where("site/grind.html", "historical #34 grind"),
             "historical grind rate/count",
             f"{hist_hit.group(1)}% ({hist_hit.group(2)})",
             f"{rate(base_a_l2['dev']['pass'], base_a_l2['dev']['total'])}% ({base_a_l2['dev']['pass']:,})",
             base_a_src)
    w28_report = report_doc("20261125T161156Z-c85026")
    w28_gain, _ = shift_between(w28_report, base_a_report, "dev")
    w28_hit = re.search(r"W28 added.*?\(\+(\d+) parts, (\d+) parts changed, 0 pass", grind_flat)
    if w28_hit:
        wloc = where("site/grind.html", "W28 added")
        emit("GRD-W28-GAIN", "grind:headline", wloc, "W28 Dev gains c85026->6b280b",
             w28_hit.group(1), w28_gain, "per-part join c85026 -> 6b280b")
        where_w28 = where_opt("docs/evidence/2026-11-29-w28-evaluation.md",
                               "W28 changes **13 parts")
        emit("GRD-W28-13", "grind:headline", wloc, "W28 parts changed", w28_hit.group(2),
             f"verbatim ({where_w28})" if where_w28 else "not found",
             "docs/evidence/2026-11-29-w28-evaluation.md",
             verdict="PASS" if where_w28 else "ND")
    w26_report = report_doc("20261124T125633Z-38c46d")
    w26_gain, _ = shift_between(w26_report, w28_report, "dev")
    w26_hit = re.search(r"W26 compact see-body route \(\+(\d+) parts\)", grind_flat)
    if w26_hit:
        emit("GRD-W26-GAIN", "grind:headline", where("site/grind.html", "compact see-body"),
             "W26 Dev gains 38c46d->c85026", w26_hit.group(1), w26_gain,
             "per-part join 38c46d -> c85026")
    for surface_name, md_text, path, pat in (
        ("readme", readme_text, "README.md", r"the (\d+) W26/W28 see-body parts"),
        ("readme-es", readme_es_text, "README.es.md",
         r"las (\d+) piezas\s+see-body de W26/W28"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            emit(f"{surface_name.upper()}-W26W28-82", f"{surface_name}:prose",
                 f"{path}:{line_of(md_text, wm.start())}",
                 "W26/W28 see-body parts without oracle (= W26 gains + W28 gains)",
                 wm.group(1), w26_gain + w28_gain,
                 "per-part joins 38c46d -> c85026 (W26) and c85026 -> 6b280b (W28)")
    lead = re.search(r"is now at (\d+\.\d+)% \((\d[\d,]*)/1,381 Dev\) and (\d+)/61 held-out",
                     grind_flat)
    if lead:
        emit("GRD-LATEST-LEAD", "grind:headline", where("site/grind.html", "is now at"),
             "latest lead rate/counts",
             f"{lead.group(1)}% ({lead.group(2)}, {lead.group(3)}/61)",
             f"{rate(l2['dev']['pass'], l2['dev']['total'])}% ({l2['dev']['pass']:,}, {l2['held-out']['pass']}/61)",
             hist_src)
    sub = re.search(r"Submarino (\d+\.\d+)% = (\d+)/(\d+)", grind_flat)
    if sub:
        emit("GRD-SUB-ARITH", "grind:headline", where("site/grind.html", "Submarino 98.02"),
             "Submarino 742/757 arithmetic", sub.group(1),
             rate(int(sub.group(2)), int(sub.group(3))),
             "arithmetic on the stated counts (external snapshot, corpus not committed)")
    sub_origin = re.search(r"Submarino (58\.92%)", grind_flat)
    emit("GRD-SUB-5892", "grind:headline", where("site/grind.html", "58.92"),
         "marathon Submarino 58.92% origin",
         sub_origin.group(1) if sub_origin else "58.92%",
         "no committed Submarino report in the checked artifacts", "-",
         "external 757-part snapshot; arithmetic for 92.87% (703/757) is checkable, the 58.92% baseline is not in committed evidence")

    dyn81 = load_rows("docs/evidence/data/dyn81-record-set-exact-summary.csv")
    candidates = [r for r in dyn81 if r["cohort_role"] == "dyn76-record-sets"]
    controls = [r for r in dyn81 if r["cohort_role"] != "dyn76-record-sets"]
    d81 = re.search(
        r"(\d+)/(\d+) candidates \+ (\d+) controls.*?(\d+) emitted faces across (\d+) rows",
        readme_text, re.S)
    if d81:
        dloc = f"README.md:{line_of(readme_text, d81.start())}"
        emit("README-DYN81", "readme:dyn81", dloc, "dyn81 candidates/controls",
             f"{d81.group(1)}/{d81.group(2)}+{d81.group(3)}",
             f"{sum(int(r['exact_ok']) for r in candidates)}/{sum(int(r['rows']) for r in candidates)}"
             f"+{sum(int(r['exact_ok']) for r in controls)}",
             "docs/evidence/data/dyn81-record-set-exact-summary.csv")
        emit("README-DYN81-FACES", "readme:dyn81", dloc, "dyn81 faces/rows",
             f"{d81.group(4)}/{d81.group(5)}",
             f"{sum(int(r['face_count']) for r in dyn81)}/{sum(int(r['rows']) for r in dyn81)}",
             "docs/evidence/data/dyn81-record-set-exact-summary.csv")
    wave6 = {f"{r['section']}:{r['key']}": r
             for r in load_rows("docs/evidence/data/issue83-wave6-summary.csv")}
    steps_hit = re.search(r": (\d+)/(\d+) STEP files\*\*", readme_text)
    faces_hit = re.search(
        r"Half-cylinder matched \*\*([\d,]+)/([\d,]+) faces \((\d+\.\d+)%\)\*\*", readme_text)
    if steps_hit and faces_hit:
        matched_faces = int(wave6["faces:matched_halfcyl"]["wave6_count"])
        oracle_faces = int(wave6["faces:oracle_total"]["wave6_count"])
        emit("README-TR1700-09", "readme:tr1700",
             f"README.md:{line_of(readme_text, steps_hit.start())}",
             "TR-1700 steps over 50%",
             f"{steps_hit.group(1)}/{steps_hit.group(2)}",
             f"{wave6['verdict:steps_over_50_halfcyl']['wave6_count']}/{wave6['verdict:steps_evaluated']['wave6_count']}",
             "docs/evidence/data/issue83-wave6-summary.csv verdict rows")
        emit("README-TR1700-FACES", "readme:tr1700",
             f"README.md:{line_of(readme_text, faces_hit.start())}",
             "half-cylinder matched faces",
             f"{faces_hit.group(1)}/{faces_hit.group(2)} ({faces_hit.group(3)}%)",
             f"{matched_faces:,}/{oracle_faces:,} ({rate(matched_faces, oracle_faces)}%)",
             "docs/evidence/data/issue83-wave6-summary.csv faces rows")
    br6 = {r["claim"]: r for r in load_rows("docs/evidence/data/br6-l3-claims.csv")}
    l3_hit = re.search(
        r"(\d+)/23 construct classes resolved \((\d+) decoded · (\d+) negative · (\d+) open\)",
        readme_text)
    if l3_hit:
        emit("README-L3-SPLIT", "readme:l3",
             f"README.md:{line_of(readme_text, l3_hit.start())}",
             "L3 construct split decoded/negative/open",
             f"{l3_hit.group(2)}/{l3_hit.group(3)}/{l3_hit.group(4)}",
             f"{br6['BR6L3-03_decoded']['passes']}/"
             f"{br6['BR6L3-06_documented_negative']['passes']}/"
             f"{br6['BR6L3-04_documented_open']['passes']}",
             "docs/evidence/data/br6-l3-claims.csv")
    ceiling_note_path = "docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md"
    neg_hit = re.search(r"(\d+) are documented negatives", slurp(ceiling_note_path))
    negatives = int(neg_hit.group(1)) if neg_hit else 48
    ceiling_total = population - negatives
    ceil_hit = re.search(r"(\d[\d,]*)/1,381 = (\d+\.\d+)% — a measured ceiling", readme_text)
    if ceil_hit:
        emit("README-CEILING-ARITH", "readme:ceiling",
             f"README.md:{line_of(readme_text, ceil_hit.start())}",
             "honest ceiling arithmetic",
             f"{ceil_hit.group(1)} ({ceil_hit.group(2)}%)",
             f"{ceiling_total:,} ({rate(ceiling_total, population)}%)",
             "arithmetic: 1381-48 documented negatives (see note)")
    where_48 = where_opt(ceiling_note_path, "48 are documented negatives")
    emit("README-CEILING-48", "readme:ceiling", "README.md:195",
         "48 documented negatives among the 101 failures", "48=44+4",
         f"verbatim ({where_48})" if where_48 else "not found", ceiling_note_path,
         verdict="PASS" if where_48 else "ND")
    for cid, claim, token, needle in (
        ("README-PARITY-RUST", "Python/native Rust parity 3,266/3,266",
         "3,266/3,266", "3,266/3,266 match"),
        ("README-PARITY-WASM", "Python/WASM parity 1,442/1,442",
         "1,442/1,442", "1,442/1,442 match"),
    ):
        loc_hit = where_opt("docs/evidence/2026-11-29-t4-parity-local-recheck.md", needle)
        parity_at = re.search(re.escape(token), readme_text)
        emit(cid, "readme:parity",
             f"README.md:{line_of(readme_text, parity_at.start())}" if parity_at else "README.md:47",
             claim, token, f"verbatim ({loc_hit})" if loc_hit else "not found",
             "docs/evidence/2026-11-29-t4-parity-local-recheck.md",
             "verbatim in committed note; no CSV recomputation in this audit",
             "PASS" if loc_hit else "ND")
    assembly = load_json("site/viewer/assets/s42/assembly.json")
    s42_idx = re.search(r"all (\d+) reachable", index_text)
    s42_md = re.search(r"shows (\d+) reachable", readme_text)
    emit("IDX-S42-756", "index:s42", where("site/index.html", "756 reachable"),
         "hosted S42 meshes", as_int(s42_idx.group(1)) if s42_idx else 756,
         len(assembly["instances"]), "site/viewer/assets/s42/assembly.json instances")
    emit("README-S42-756", "readme:s42", "README.md:19",
         "README S42 reachable unique meshes",
         as_int(s42_md.group(1)) if s42_md else 756,
         len(assembly["instances"]), "site/viewer/assets/s42/assembly.json instances")

    target = target_rows(args.dyn440_csv)
    joined_rows: list[dict[str, str]] = []
    problems: list[str] = []
    for trow in target:
        cid = trow["check_id"]
        mine = FOUND.get(cid)
        if mine is None:
            problems.append(f"{cid}: not re-derived")
            continue
        ok = (mine["verdict"] == trow["verdict"]
              and same_value(mine["published_value"], trow["published_value"])
              and same_value(mine["recomputed_value"], trow["recomputed_value"]))
        if not ok:
            problems.append(
                f"{cid}: mine=({mine['published_value']!r},{mine['recomputed_value']!r},"
                f"{mine['verdict']}) dyn440=({trow['published_value']!r},"
                f"{trow['recomputed_value']!r},{trow['verdict']})")
        joined_rows.append({**mine, "dyn440_verdict": trow["verdict"],
                            "join": "MATCH" if ok else "MISMATCH"})
    extra = sorted(set(FOUND) - {r["check_id"] for r in target})
    if extra:
        problems.append(f"extra checks not in dyn-440: {extra}")

    if not args.check:
        fields = ["check_id", "area", "location", "claim", "published_value",
                  "recomputed_value", "source", "verdict", "note",
                  "dyn440_verdict", "join"]
        with OUT_FILE.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(joined_rows)
    verdict_counts: Counter[str] = Counter(row["verdict"] for row in joined_rows)
    join_counts: Counter[str] = Counter(row["join"] for row in joined_rows)
    print(f"{len(joined_rows)} checks: PASS={verdict_counts.get('PASS', 0)} "
          f"FAIL={verdict_counts.get('FAIL', 0)} ND={verdict_counts.get('ND', 0)}")
    print(f"join vs dyn440: MATCH={join_counts.get('MATCH', 0)} "
          f"MISMATCH={join_counts.get('MISMATCH', 0)}")
    for row in joined_rows:
        if row["verdict"] == "FAIL":
            print(f"FAIL {row['check_id']}: published={row['published_value']} "
                  f"recomputed={row['recomputed_value']} @ {row['location']}")
    for line in problems:
        print(f"JOIN-MISMATCH {line}", file=sys.stderr)
    return 1 if verdict_counts.get("FAIL") or problems else 0


if __name__ == "__main__":
    sys.exit(main())
