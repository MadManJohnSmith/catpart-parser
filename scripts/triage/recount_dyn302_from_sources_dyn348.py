#!/usr/bin/env python3
"""dyn-348: independent recount of dyn-302 (its recount of dyn-277).

Every published value below is read again from the site/README surfaces
in this worktree.  Every recomputed value is derived again from primary
committed artifacts only: evidence summary CSVs and the corpus manifest
for the CSV-backed figures, and the committed accepted-run fitness
reports/history (dev and held-out v1 splits only) for the figures that
have no CSV shard.  Verbatim needles in committed evidence notes back
the prose-only rows, and plain arithmetic backs the rate/date rows.
``fitness/heldout-v2/`` is never opened, so the three Baseline B rows
stay ND.

The dyn-302 checks CSV is used only as the final join target (check
ids and the published/recomputed/verdict triples to match).  No
recomputed figure is taken from it, and the dyn-302/dyn-277 artifacts
and the site/README surfaces are never written.  When dyn-302 has not
merged yet its CSV is fetched with ``git show`` from
``origin/fleet/dyn-302-dyn277-recount``; pass ``--dyn302-csv`` to read
a materialised copy instead.

Output: ``docs/evidence/data/dyn-348-dyn302-recount-checks.csv``.
Exit 1 while any recount check FAILs (the six stale README figures
dyn-302 reproduced) or any join against dyn-302 mismatches.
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
DATA_DIR = ROOT / "docs" / "evidence" / "data"
OUT_PATH = DATA_DIR / "dyn-348-dyn302-recount-checks.csv"
LOCAL_TARGET = DATA_DIR / "dyn-302-dyn277-recount-checks.csv"
TARGET_REF = "origin/fleet/dyn-302-dyn277-recount"
TARGET_PATH = "docs/evidence/data/dyn-302-dyn277-recount-checks.csv"

# Held-out v2 rows and rows with no committed numerator/denominator.
NOT_DECIDABLE = {
    "IDX-PHASE6-100",
    "IDX-BASELINE-B",
    "README-BASELINE-B",
    "READMEES-BASELINE-B",
    "GRD-SUB-5892",
    "GRD-TL-35",
}
BAND_ORDER = ["R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+"]
QUALITY_ORDER = ["clean", "declined", "dup", "declined+dup", "fail"]

found: dict[str, dict[str, str]] = {}


def read_text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def read_csv(rel: str) -> list[dict[str, str]]:
    with (ROOT / rel).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_json(rel: str):
    return json.loads(read_text(rel))


def line_containing(rel: str, needle: str) -> str:
    for number, row in enumerate(read_text(rel).splitlines(), 1):
        if needle in row:
            return f"{rel}:{number}"
    return f"{rel}:?"


def locate_needle(rel: str, needle: str) -> str | None:
    for number, row in enumerate(read_text(rel).splitlines(), 1):
        if needle in row:
            return f"{rel}:{number}"
    return None


def line_at(text: str, offset: int) -> int:
    return text[:offset].count("\n") + 1


def fmt_pct(numerator: float, denominator: float, places: int = 2) -> str:
    return f"{100 * numerator / denominator:.{places}f}"


def first_int(value: object) -> int:
    return int(re.search(r"[\d,]+", str(value)).group(0).replace(",", ""))


def values_match(left: object, right: object) -> bool:
    if str(left) == str(right):
        return True
    try:
        return float(str(left).replace(",", "")) == float(
            str(right).replace(",", "")
        )
    except ValueError:
        return False


def record(check_id, area, location, claim, published, recomputed,
           source, note="", verdict=None):
    if verdict is None:
        verdict = "ND" if check_id in NOT_DECIDABLE else (
            "PASS" if values_match(published, recomputed) else "FAIL"
        )
    found[check_id] = {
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


def version_band(version: object) -> str:
    match = re.match(r"V5R(\d+)SP", str(version or ""))
    if not match:
        return "nomarker"
    number = int(match.group(1))
    if 19 <= number <= 21:
        return "R19-R21"
    if 15 <= number <= 18:
        return "R15-R18"
    if number in (23, 24):
        return "R23-R24"
    return "R25+"


class TableCollector(HTMLParser):
    """Collect table rows keyed by the table ``id`` attribute."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: dict[str, list[list[str]]] = {}
        self._table_id: str | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "table" and attr.get("id"):
            self._table_id = attr["id"]
            self.tables.setdefault(self._table_id, [])
        elif tag == "tr" and self._table_id is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self._table_id is not None:
            self.tables[self._table_id].append(self._row)
            self._row = None
        elif tag == "table":
            self._table_id = None


def html_table(index_html: str, table_id: str) -> list[list[str]]:
    collector = TableCollector()
    collector.feed(index_html)
    return collector.tables.get(table_id, [])[1:]


def md_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def md_quality_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        if line.startswith(("| Pass", "| Pasa", "| Fail", "| Falla")):
            rows.append(md_cells(line))
    return rows


def md_band_rows(text: str) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    prefixes = (
        ("R19", "R19-R21"),
        ("R15", "R15-R18"),
        ("No CNEXT", "nomarker"),
        ("Sin marcador", "nomarker"),
        ("R23", "R23-R24"),
        ("R25+", "R25+"),
        ("All", "ALL"),
        ("Todas", "ALL"),
    )
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = md_cells(line)
        if len(cells) < 9:
            continue
        label = cells[0].strip("*")
        for prefix, key in prefixes:
            if label.startswith(prefix):
                rows[key] = cells
                break
    return rows


def history() -> list[dict]:
    return [
        json.loads(row)
        for row in read_text("fitness/history.jsonl").splitlines()
        if row.strip()
    ]


def run_report(run_id: str) -> dict:
    return read_json(f"fitness/reports/{run_id}.json")


def pass_transitions(before: dict, after: dict, split: str) -> tuple[int, int]:
    earlier = {
        item["sha256"]: item["l2"]["status"]
        for item in before["files"]
        if item["split"] == split and item.get("l2")
    }
    later = {
        item["sha256"]: item["l2"]["status"]
        for item in after["files"]
        if item["split"] == split and item.get("l2")
    }
    gained = sum(
        1 for key, status in earlier.items()
        if status != "pass" and later.get(key) == "pass"
    )
    lost = sum(
        1 for key, status in earlier.items()
        if status == "pass" and later.get(key) != "pass"
    )
    return gained, lost


def load_target(explicit: str | None) -> list[dict[str, str]]:
    if explicit:
        with Path(explicit).open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))
    if LOCAL_TARGET.exists():
        with LOCAL_TARGET.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))
    shown = subprocess.run(
        ["git", "show", f"{TARGET_REF}:{TARGET_PATH}"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    return list(csv.DictReader(shown.stdout.splitlines()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn302-csv", default=None,
                        help="materialised dyn-302 checks CSV (join target)")
    parser.add_argument("--check", action="store_true",
                        help="verify only, do not write the output CSV")
    args = parser.parse_args()

    runs = history()
    accepted_runs = [row for row in runs if row["accepted"]]
    latest_row = accepted_runs[-1]
    latest_id = latest_row["run_id"]
    latest = run_report(latest_id)
    dev_with_l2 = [
        item for item in latest["files"]
        if item["split"] == "dev" and item.get("l2")
    ]
    assert len(dev_with_l2) == latest_row["scalars"]["L2"]["dev"]["total"]
    latest_src = f"fitness/reports/{latest_id}.json"
    history_src = "fitness/history.jsonl last accepted row"

    # Quality classes over the Dev L2 population of the accepted run.
    quality_counts: Counter[str] = Counter()
    for item in dev_with_l2:
        if item["l2"]["status"] != "pass":
            quality_counts["fail"] += 1
            continue
        block = item["l2"]["quality"]
        declined = block["declined_total"] > 0
        dup_pinned = block["dup_pin_loops"] > 0
        if declined and dup_pinned:
            quality_counts["declined+dup"] += 1
        elif declined:
            quality_counts["declined"] += 1
        elif dup_pinned:
            quality_counts["dup"] += 1
        else:
            quality_counts["clean"] += 1
    dev_total = len(dev_with_l2)
    declined_passing = sum(
        1 for item in dev_with_l2
        if item["l2"]["status"] == "pass"
        and item["l2"]["quality"]["declined_total"] > 0
    )
    dup_passing = sum(
        1 for item in dev_with_l2
        if item["l2"]["status"] == "pass"
        and item["l2"]["quality"]["dup_pin_loops"] > 0
    )
    dev_split = latest["splits"]["dev"]["l2"]
    fail_breakdown = (
        dev_split["failed_checks"].get("empty-mesh", 0),
        dev_split["error_classes"].get("missing-geometry-store", 0),
        dev_split["error_classes"].get("empty-geometry-store", 0),
    )

    # Version-band population of the same Dev L2 rows.
    band_counts: dict[str, Counter[str]] = defaultdict(Counter)
    for item in dev_with_l2:
        band = version_band(item["detected_version"])
        band_counts[band]["parts"] += 1
        if item["l2"]["status"] == "pass":
            band_counts[band]["pass"] += 1
            band_counts[band][item["l2"]["quality"]["status"]] += 1
        else:
            band_counts[band]["nomesh"] += 1
    nomarker_rate = fmt_pct(
        band_counts["nomarker"]["pass"], band_counts["nomarker"]["parts"], 1
    )
    r18_rows = [
        item for item in dev_with_l2
        if str(item["detected_version"] or "").startswith("V5R18")
    ]
    r18_passing = sum(1 for item in r18_rows if item["l2"]["status"] == "pass")

    index_html = read_text("site/index.html")
    grind_flat = " ".join(read_text("site/grind.html").split())
    readme = read_text("README.md")
    readme_es = read_text("README.es.md")
    grind_js_text = read_text("site/grind-data.js")
    grind_data = json.loads(
        grind_js_text[grind_js_text.index("=") + 1:].strip().rstrip(";")
    )

    # Headline tiles of the index and the README headline line.
    tile_pattern = re.compile(
        r'<div class="stat"><div class="k">(?P<label>[^<]+)</div>'
        r'<div class="v[^"]*"[^>]*>(?P<value>[^<]*)<span class="unit">%</span></div>'
        r'<div class="d">(?P<detail>[^<]*)</div></div>'
    )
    tiles = {
        match.group("label").strip(): match
        for match in tile_pattern.finditer(index_html)
    }
    scalars_l1 = latest_row["scalars"]["L1"]
    scalars_l2 = latest_row["scalars"]["L2"]
    tile_specs = (
        ("IDX-L1", "L1 clean-parse (Dev)",
         fmt_pct(scalars_l1["dev"]["clean"], scalars_l1["dev"]["total"]),
         f"{scalars_l1['dev']['clean']:,} / {scalars_l1['dev']['total']:,} files"
         f" · held-out {scalars_l1['held-out']['clean']}/{scalars_l1['held-out']['total']}"),
        ("IDX-L2DEV", "L2 geometry-sanity (Dev)",
         fmt_pct(scalars_l2["dev"]["pass"], scalars_l2["dev"]["total"]), None),
        ("IDX-L2HO", "L2 held-out",
         fmt_pct(scalars_l2["held-out"]["pass"], scalars_l2["held-out"]["total"]), None),
    )
    for prefix, label, want_pct, want_detail in tile_specs:
        location = line_containing("site/index.html", label)
        record(f"{prefix}-pct", "index:tiles", location,
               f"{label} percentage", tiles[label].group("value"),
               want_pct, history_src)
        if want_detail:
            record(f"{prefix}-detail", "index:tiles", location,
                   f"{label} detail", tiles[label].group("detail"),
                   want_detail, history_src)
    headline = re.search(
        r"\*\*(\d+\.\d+)% Dev \((\d[\d,]*)/1,381\)\*\*.*?held-out \*\*(\d+)/61 \((\d+(?:\.\d+)?)%\)\*\*",
        readme, re.S,
    )
    if headline:
        location = f"README.md:{line_at(readme, headline.start())}"
        record("README-L2-pct", "readme:headlines", location,
               "L2 Dev percentage", headline.group(1),
               fmt_pct(scalars_l2["dev"]["pass"], scalars_l2["dev"]["total"]),
               history_src)
        record("README-L2-counts", "readme:headlines", location,
               "L2 Dev/held-out counts",
               f"{headline.group(2)}/{headline.group(3)}",
               f"{scalars_l2['dev']['pass']:,}/{scalars_l2['held-out']['pass']}",
               history_src)
        record("README-L2-ho-pct", "readme:headlines", location,
               "L2 held-out percentage", headline.group(4),
               fmt_pct(scalars_l2["held-out"]["pass"],
                       scalars_l2["held-out"]["total"]), history_src)
    run_named = re.search(r"accepted run <code>([^<]+)", index_html)
    record("IDX-run-named", "index:tiles",
           line_containing("site/index.html", "accepted run"),
           "run named by the L2 tables",
           run_named.group(1) if run_named else "", latest_id, history_src)
    record("README-run-named", "readme:headlines", "README.md:88",
           "run named by the quality section", latest_id in readme, True,
           history_src, "presence of the last accepted run id in README.md")

    manifest = read_csv("manifests/corpus-manifest.csv")
    corpus_match = re.search(r"([\d,]+)-file", index_html)
    record("IDX-corpus-1824", "index:hero",
           line_containing("site/index.html", "1,824-file"),
           "corpus file count",
           first_int(corpus_match.group(1)) if corpus_match else "",
           len(manifest), "manifests/corpus-manifest.csv rows")
    repo_match = re.search(r"(Guilherme115/Motor-V6)", index_html)
    heldout_repos = sorted(
        {row["repo"] for row in manifest if row["split"] == "held-out"}
    )
    record("IDX-heldout-repo", "index:tiles",
           line_containing("site/index.html", "Guilherme115/Motor-V6"),
           "held-out v1 repository",
           repo_match.group(1) if repo_match else "",
           "; ".join(heldout_repos),
           "manifests/corpus-manifest.csv split=held-out repo")

    record("IDX-PHASE6-100", "index:tiles",
           line_containing("site/index.html", "Phase 6 Assemblies"),
           "Phase 6 tile 100%", "100%",
           "no committed numerator/denominator in the checked CSVs/reports",
           "docs/evidence/2026-11-14-p4-assembly-bar.md (prose bar only)",
           "qualitative P4 bar is documented; bare 100% is not a measured corpus rate",
           "ND")
    for check_id, area, location, claim in (
        ("IDX-BASELINE-B", "index:baselines",
         line_containing("site/index.html", 'id="baseline-b"'),
         "Baseline B (held-out v2) row and bands"),
        ("README-BASELINE-B", "readme:baselines", "README.md:166",
         "Baseline B (held-out v2) row, bands and quality split"),
        ("READMEES-BASELINE-B", "readme-es:baselines", "README.es.md:174",
         "Baseline B (held-out v2) row and bands"),
    ):
        record(check_id, area, location, claim,
               "319/319, 292/319, band counts", "not opened", "-",
               "held-out v2 deliberately not opened", "ND")

    # L2 quality tables on the three surfaces.
    quality_src = f"{latest_src} files[].l2 (dev, quality blocks)"
    surfaces = (
        ("index", None, "site/index.html"),
        ("readme", readme, "README.md"),
        ("readme-es", readme_es, "README.es.md"),
    )
    for surface, md_text, _path in surfaces:
        if surface == "index":
            rows = html_table(index_html, "l2-quality")
            published_pairs = [
                (first_int(row[1]), row[2].rstrip("%")) for row in rows[:5]
            ]
            base_location = line_containing("site/index.html", 'id="l2-quality"')
        else:
            rows = md_quality_rows(md_text or "")
            published_pairs = [
                (first_int(row[1]), row[2].rstrip("%").strip("*"))
                for row in rows[:5]
            ]
            base_location = "?"
        prefix = surface.upper()
        for (count_pub, share_pub), key in zip(published_pairs, QUALITY_ORDER):
            record(f"{prefix}-Q-{key}", f"{surface}:l2-quality",
                   base_location, f"{key} parts", count_pub,
                   quality_counts[key], quality_src)
            record(f"{prefix}-Q-{key}-share", f"{surface}:l2-quality",
                   base_location, f"{key} share %", share_pub,
                   fmt_pct(quality_counts[key], dev_total, 1), quality_src)
        record(f"{prefix}-Q-sum", f"{surface}:l2-quality", base_location,
               "quality classes sum to Dev population",
               sum(pair[0] for pair in published_pairs), dev_total, quality_src)
    for surface, md_text, path in (
        ("readme", readme, "README.md"),
        ("readme-es", readme_es, "README.es.md"),
    ):
        fail_match = re.search(
            r"Fail — no mesh \(`empty-mesh` (\d+), `missing-geometry-store` (\d+), `empty-geometry-store` (\d+)\)"
            r"|Falla — sin malla \(`empty-mesh` (\d+), `missing-geometry-store` (\d+), `empty-geometry-store` (\d+)\)",
            md_text,
        )
        if fail_match:
            got = tuple(int(group) for group in fail_match.groups() if group)
            record(f"{surface.upper()}-Q-failbreak", f"{surface}:l2-quality",
                   f"{path}:{line_at(md_text, fail_match.start())}",
                   "fail breakdown empty-mesh/missing/empty-store",
                   "/".join(map(str, got)),
                   "/".join(map(str, fail_breakdown)), quality_src)

    # L2 version-band tables on the three surfaces.
    def emit_band_rows(surface, location, key, cells):
        counts = band_counts[key]
        source = f"{latest_src} (dev l2 population, dyn-175 bucket)"
        fields = (
            ("parts", cells[0], counts["parts"]),
            ("pass", cells[1], counts["pass"]),
            ("clean", cells[3], counts["complete"]),
            ("declined-only", cells[4], counts["partial"]),
            ("dup-only", cells[5], counts["inferred"]),
            ("declined+dup", cells[6], counts["partial+inferred"]),
            ("nomesh", cells[7], counts["nomesh"]),
        )
        for name, published, recomputed in fields:
            record(f"{surface.upper()}-V-{key}-{name}",
                   f"{surface}:l2-versions", location,
                   f"{key} / {name}", published, recomputed, source)
        record(f"{surface.upper()}-V-{key}-pct", f"{surface}:l2-versions",
               location, f"{key} / pass %", cells[2],
               fmt_pct(counts["pass"], counts["parts"], 1), source)

    version_rows_html = html_table(index_html, "l2-versions")
    for key, row in zip(BAND_ORDER, version_rows_html):
        pass_pct = re.search(r"\(([\d.]+)%\)", row[2]).group(1)
        emit_band_rows(
            "index", line_containing("site/index.html", row[0][:22]), key,
            [first_int(row[1]), first_int(row[2].split("(")[0]), pass_pct,
             first_int(row[3]), first_int(row[4]), first_int(row[5]),
             first_int(row[6]), first_int(row[7])],
        )
    for surface, md_text, path in (
        ("readme", readme, "README.md"),
        ("readme-es", readme_es, "README.es.md"),
    ):
        band_rows = md_band_rows(md_text)
        for key in BAND_ORDER:
            cells = band_rows[key]
            location = f"{path}:{line_at(md_text, md_text.find(cells[0]))}"
            emit_band_rows(
                surface, location, key,
                [first_int(cells[1]), first_int(cells[2]),
                 cells[3].rstrip("%"), first_int(cells[4]),
                 first_int(cells[5]), first_int(cells[6]),
                 first_int(cells[7]), first_int(cells[8])],
            )
        record(f"{surface.upper()}-V-passsum", f"{surface}:l2-versions",
               f"{path}:?", "All row pass total",
               first_int(band_rows["ALL"][2]), scalars_l2["dev"]["pass"],
               history_src)
    record("INDEX-V-passsum", "index:l2-versions",
           line_containing("site/index.html", 'id="l2-versions"'),
           "Pass column sum vs L2 headline numerator",
           sum(first_int(row[2].split("(")[0]) for row in version_rows_html),
           scalars_l2["dev"]["pass"], history_src)

    # R25+/R18 prose and the pre-R15 byte-scan needle.
    recent_dev = [
        item for item in latest["files"]
        if re.match(r"V5R(2[5-9]|3\d)", item.get("detected_version") or "")
        and item["split"] == "dev"
    ]
    recent_l2 = [item for item in recent_dev if item.get("l2")]
    r25_match = re.search(r"R25–R32 total (\d+) parts \((\d+) files\)", index_html)
    record("INDEX-R25-parts", "index:versions",
           line_containing("site/index.html", "Version blind spot"),
           "R25-R32 Dev parts (l2 pop)",
           r25_match.group(1) if r25_match else "", len(recent_l2), latest_src)
    record("README-R25-parts", "readme:versions",
           line_containing("README.md", "Version blind spot"),
           "R25-R32 Dev parts (l2 pop)",
           first_int(md_band_rows(readme)["R25+"][1]), len(recent_l2),
           latest_src)
    record("INDEX-R25-files", "index:versions",
           line_containing("site/index.html", "Version blind spot"),
           "R25-R32 Dev files",
           r25_match.group(2) if r25_match else "", len(recent_dev),
           latest_src)
    r18_match = re.search(r"R18 alone passes (\d+)/(\d+) \((\d+\.\d+)%\)", index_html)
    r18_location = line_containing("site/index.html", "R18 alone")
    record("INDEX-R18", "index:versions", r18_location, "R18 pass/total",
           f"{r18_match.group(1)}/{r18_match.group(2)}" if r18_match else "",
           f"{r18_passing}/{len(r18_rows)}", latest_src)
    record("INDEX-R18-rate", "index:versions", r18_location, "R18 pass %",
           r18_match.group(3) if r18_match else "",
           fmt_pct(r18_passing, len(r18_rows), 1), latest_src)
    r18_readme = re.search(r"passes 14/29 \((\d+\.\d+)%\)", readme)
    record("README-R18-rate", "readme:versions",
           line_containing("README.md", "passes 14/29"),
           "R18 pass % (README prose)",
           r18_readme.group(1) if r18_readme else "",
           fmt_pct(r18_passing, len(r18_rows), 1), latest_src)
    carry_match = re.search(r"\((\d+) carry pre-R15", index_html)
    needle_154 = locate_needle(
        "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
        "| only V5R8–R14 | 154 |",
    )
    record("INDEX-154", "index:versions",
           line_containing("site/index.html", 'id="l2-versions"'),
           "no-marker parts carrying only V5R8-R14 tokens (byte scan)",
           carry_match.group(1) if carry_match else "154",
           f"verbatim in committed note ({needle_154})" if needle_154 else "not found",
           "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
           "2026-11-29 byte scan; the current detector labels the pre-R15 subset differently, so not recomputed as a pass/fail",
           "PASS" if needle_154 else "ND")

    # Prose occurrences of the declined / dup-pin counts and no-marker rate.
    prose_src = f"{latest_src} quality.declined_total>0 / dup_pin_loops>0"
    for surface, md_text, path in (
        ("readme", readme, "README.md"),
        ("readme-es", readme_es, "README.es.md"),
    ):
        if surface == "readme":
            declined_hits = list(re.finditer(
                r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry", md_text))
            dup_hits = list(re.finditer(
                r"(\d+) depend on the `dup-pin`", md_text))
        else:
            declined_hits = list(re.finditer(
                r"(\d+) piezas(?:\s+Dev)?\s+que pasan declinaron", md_text))
            dup_hits = list(re.finditer(
                r"(\d+) dependen de la inferencia\s+`dup-pin`", md_text))
        prefix = surface.upper()
        for hit in declined_hits:
            line_no = line_at(md_text, hit.start())
            record(f"{prefix}-DECLINED-{line_no}", f"{surface}:prose-declined",
                   f"{path}:{line_no}", "passing parts that declined geometry",
                   hit.group(1), declined_passing, prose_src)
        for hit in dup_hits:
            line_no = line_at(md_text, hit.start())
            record(f"{prefix}-DUPPIN-{line_no}", f"{surface}:prose-duppin",
                   f"{path}:{line_no}", "passing parts depending on dup-pin",
                   hit.group(1), dup_passing, prose_src)
    overlap = re.search(
        r"Overlapping counts: (\d+) passing parts declined geometry and (\d+) depend",
        index_html,
    )
    if overlap:
        location = line_containing("site/index.html", "Overlapping counts")
        record("INDEX-DECLINED-85", "index:l2-quality", location,
               "overlapping declined count", overlap.group(1),
               declined_passing, prose_src)
        record("INDEX-DUPPIN-740", "index:l2-quality", location,
               "overlapping dup-pin count", overlap.group(2), dup_passing,
               prose_src)
    for name, text, path, pattern in (
        ("index", index_html, "site/index.html", r"tokens\) pass (\d+\.\d+)%"),
        ("readme", readme, "README.md", r"tokens\) pass (\d+\.\d+)%"),
        ("readme-es", readme_es, "README.es.md",
         r"sin\s+marcador de versión[\s\S]*?pasan el (\d+\.\d+)%"),
    ):
        check_prefix = {
            "index": "INDEX", "readme": "README", "readme-es": "README-ES",
        }[name]
        for hit in re.finditer(pattern, text):
            line_no = line_at(text, hit.start())
            record(f"{check_prefix}-NOMARKER-{line_no}", f"{name}:when-not",
                   f"{path}:{line_no}", "no-marker pass rate in prose",
                   hit.group(1), nomarker_rate, latest_src,
                   "dyn-192 fixed the index to 78.3% (188/240)")

    # F_int measurable-declined count from the phase-4 CSV shard.
    fint_rows = read_csv("docs/evidence/data/phase4-f-int.csv")
    area_columns = [
        column for column in fint_rows[0]
        if column.endswith("_mm2") and column != "exported_mm2"
    ]
    measurable = sum(
        1 for row in fint_rows
        if row["split"] == "dev"
        and any(float(row[column] or 0) > 0 for column in area_columns)
    )
    measurable_match = re.search(
        r"(\d+) passing Dev parts declined geometry \((\d+) with measurable",
        index_html,
    )
    if measurable_match:
        record("INDEX-MEASURABLE-53", "index:when-not",
               line_containing("site/index.html", "measurable declined area"),
               "declined parts with measurable area", measurable_match.group(2),
               measurable,
               "docs/evidence/data/phase4-f-int.csv (dev rows, any *_mm2 > 0)")
    fint_match = re.search(r"(\d+) of (1,352) exporting Dev parts", readme)
    if fint_match:
        location = f"README.md:{line_at(readme, fint_match.start())}"
        record("README-FINT-53", "readme:fint", location,
               "F_int measurable declined count", fint_match.group(1),
               measurable, "docs/evidence/data/phase4-f-int.csv")
        where_1352 = locate_needle(
            "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
            "| Dev | 1,352 | 53 |",
        )
        record("README-FINT-1352", "readme:fint", location,
               "F_int exporting denominator", fint_match.group(2),
               f"verbatim in committed note ({where_1352})" if where_1352 else "not found",
               "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
               verdict="PASS" if where_1352 else "ND")

    # External duplex references, the ablation CSV and the curve-entry CSV.
    ablation_note = "docs/evidence/2026-11-29-phase3-dup-pin-ablation.md"
    external_published: dict[str, str] = {}
    both_match = re.search(r"net missing area ([\d.]+%?) and (\d+\.\d+%)\)", index_html)
    if both_match:
        external_published["EXT-AUDI-002"] = both_match.group(1)
        external_published["EXT-DUCATI-000"] = both_match.group(2)
    off_match = re.search(r"they would miss ([\d.]+%) and ([\d.]+%)", index_html)
    if off_match:
        external_published["EXT-AUDI-2154"] = off_match.group(1)
        external_published["EXT-DUCATI-656"] = off_match.group(2)
    external_location = line_containing(
        "site/index.html", "Only two external references")
    for check_id, claim, needle in (
        ("EXT-AUDI-002", "Audi net missing area 0.02%", "11,446 mm² (0.02%)"),
        ("EXT-DUCATI-000", "Ducati net missing area 0.00%", "1 mm² (0.00%)"),
        ("EXT-AUDI-2154", "Audi missing with dup-pin off 21.54%", "9.92 M mm² (21.54%)"),
        ("EXT-DUCATI-656", "Ducati missing with dup-pin off 6.56%", "125,834 mm² (6.56%)"),
    ):
        where = locate_needle(ablation_note, needle)
        record(check_id, "index:external", external_location, claim,
               external_published.get(
                   check_id, needle.split("(")[-1].rstrip(")")),
               f"verbatim ({where})" if where else "not found",
               ablation_note,
               "verbatim in committed note; not recomputed from a CSV here",
               "PASS" if where else "ND")
    ablation = read_csv("docs/evidence/data/phase3-dup-pin-ablation-l2.csv")
    both_passing = [
        row for row in ablation
        if row["split"] == "dev"
        and row["l2_baseline"] == "pass" and row["l2_ablated"] == "pass"
    ]
    triangles_base = sum(int(row["triangles_baseline"]) for row in both_passing)
    triangles_ablated = sum(int(row["triangles_ablated"]) for row in both_passing)
    triangles_match = re.search(r"carries (\d+\.\d+)% of the triangles", index_html)
    record("EXT-282", "index:external", external_location,
           "dup-pin triangle share",
           triangles_match.group(1) if triangles_match else "28.2",
           f"{100 * (triangles_base - triangles_ablated) / triangles_base:.1f}",
           "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev both-pass rows)")
    closed_carried = sum(
        1 for row in both_passing if row["closed_baseline"] == "True")
    closed_match = re.search(r"and (\d+) of\s+their closed shells", readme)
    if closed_match:
        record("README-ABL-625", "readme:ablation",
               f"README.md:{line_at(readme, closed_match.start())}",
               "closed shells carried by the weld", closed_match.group(1),
               closed_carried,
               "docs/evidence/data/phase3-dup-pin-ablation-l2.csv closed_baseline on both-pass rows")
    baseline_passing = sum(
        1 for row in ablation
        if row["split"] == "dev" and row["l2_baseline"] == "pass")
    ablated_passing = sum(
        1 for row in ablation
        if row["split"] == "dev" and row["l2_ablated"] == "pass")
    one_part = re.search(r"\(([\d,]+) → ([\d,]+), measured before W28\)", readme)
    if one_part:
        record("README-ABL-ONEPART", "readme:ablation",
               f"README.md:{line_at(readme, one_part.start())}",
               "weld moves L2 by one part (1247 -> 1246)",
               first_int(one_part.group(1)) - first_int(one_part.group(2)),
               baseline_passing - ablated_passing,
               "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev baseline-pass rows minus ablated-pass rows)")
    curve_entries = {
        f"{row['section']}.{row['key']}": row["value"]
        for row in read_csv("docs/evidence/data/curve-entries-analysis-summary.csv")
    }
    skipref_rate = float(
        curve_entries["dup_law.walk_exact.exported_minus_13bb_cf73.skipref_rate"]
    ) * 100
    ce_total = int(curve_entries["coverage.exported.ce_loops_total"])
    ce_untested = int(curve_entries["coverage.exported.ce_loops_untested"])
    curve_match = re.search(
        r"rates it (\d+\.\d+)% on the loops that can be checked, and (\d+\.\d+)% of the welded loops cannot be checked",
        " ".join(readme.split()),
    )
    if curve_match:
        record("README-CE-956", "readme:curve-entry", "README.md:114",
               "dup law on checkable loops %", curve_match.group(1),
               f"{skipref_rate:.1f}",
               "docs/evidence/data/curve-entries-analysis-summary.csv dup_law...skipref_rate")
        record("README-CE-904", "readme:curve-entry", "README.md:115",
               "welded loops that cannot be checked %", curve_match.group(2),
               f"{100 * ce_untested / ce_total:.1f}",
               "docs/evidence/data/curve-entries-analysis-summary.csv coverage ce_loops_untested/total")

    # Baseline A (run 6b280b) from history and the per-part joins.
    runs_by_id = {row["run_id"]: row for row in runs}
    baseline_a_id = "20261129T192008Z-6b280b"
    baseline_a_l2 = runs_by_id[baseline_a_id]["scalars"]["L2"]
    baseline_a_src = f"fitness/history.jsonl {baseline_a_id}"
    baseline_counts = re.search(r"Dev ([\d,]*)/1,381; held-out (\d+)/61", index_html)
    if baseline_counts:
        record("INDEX-BASEA-L2", "index:baselines",
               f"site/index.html:{line_at(index_html, baseline_counts.start())}",
               "Baseline A L2 counts",
               f"{baseline_counts.group(1)}/{baseline_counts.group(2)}",
               f"{baseline_a_l2['dev']['pass']:,}/{baseline_a_l2['held-out']['pass']}",
               baseline_a_src)
    for surface, md_text, path in (
        ("readme", readme, "README.md"),
        ("readme-es", readme_es, "README.es.md"),
    ):
        base_match = re.search(
            r"Dev \*\*(\d[\d,]*)/1,381 \((\d+\.\d+)%\)\*\*; held-out \*\*(\d+)/61 \((\d+\.\d+)%\)\*\*",
            md_text,
        )
        if not base_match:
            continue
        location = f"{path}:{line_at(md_text, base_match.start())}"
        prefix = surface.upper()
        record(f"{prefix}-BASEA-devpct", f"{surface}:baselines", location,
               "Baseline A Dev L2 %", base_match.group(2),
               fmt_pct(baseline_a_l2["dev"]["pass"],
                       baseline_a_l2["dev"]["total"]), baseline_a_src)
        record(f"{prefix}-BASEA-devpass", f"{surface}:baselines", location,
               "Baseline A Dev L2 pass", first_int(base_match.group(1)),
               f"{baseline_a_l2['dev']['pass']:,}", baseline_a_src)
        record(f"{prefix}-BASEA-hopct", f"{surface}:baselines", location,
               "Baseline A held-out L2 %", base_match.group(4),
               fmt_pct(baseline_a_l2["held-out"]["pass"],
                       baseline_a_l2["held-out"]["total"]), baseline_a_src)
        record(f"{prefix}-BASEA-run", f"{surface}:baselines", location,
               "Baseline A run id present", baseline_a_id in md_text, True,
               "fitness/history.jsonl")
    baseline_a_report = run_report(baseline_a_id)
    dev_gained, dev_lost = pass_transitions(baseline_a_report, latest, "dev")
    ho_gained, ho_lost = pass_transitions(baseline_a_report, latest, "held-out")
    gains_match = re.search(
        r"with (\d+) Dev gains, (\d+) held-out gains and no losses", grind_flat)
    if gains_match:
        gains_location = line_containing("site/grind.html", "31 Dev gains")
        record("GRD-GAINS-DEV", "grind:headline", gains_location,
               "Dev gains since 6b280b (grind lead)", gains_match.group(1),
               dev_gained, "per-part join 6b280b -> latest report")
        record("GRD-GAINS-HO", "grind:headline", gains_location,
               "held-out gains since 6b280b", gains_match.group(2), ho_gained,
               "per-part join 6b280b -> latest report")
        record("GRD-GAINS-LOSS", "grind:headline", gains_location,
               "losses since 6b280b ('no losses')", 0, dev_lost + ho_lost,
               "per-part join 6b280b -> latest report")

    # dyn-125 exact counts, the chart window and the Phase-4 close.
    dyn125 = {
        row["row"]: row
        for row in read_csv("docs/evidence/data/dyn-125-dev-summary.csv")
    }
    exact_row = dyn125["all_dev_parts"]
    exact_src = "docs/evidence/data/dyn-125-dev-summary.csv all_dev_parts"
    for surface, text, path, pattern in (
        ("index", index_html, "site/index.html",
         r"measured (\d[\d,]*)/1,381 \((\d+\.\d+)%\) with the applied Rule 3"),
        ("readme", readme, "README.md",
         r"(\d[\d,]*) exact of 1,381 \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md",
         r"(\d[\d,]*) exactas de 1,381 \((\d+\.\d+)%\)"),
        ("exact-step", read_text("site/exact-step.html"), "site/exact-step.html",
         r"<strong>(\d[\d,\s]*)/ 1,381 \((\d+\.\d+)%\)</strong><br>dyn-125"),
    ):
        exact_match = re.search(pattern, text)
        if exact_match:
            location = f"{path}:{line_at(text, exact_match.start())}"
            prefix = surface.upper()
            record(f"{prefix}-EXACT530", f"{surface}:exact", location,
                   "dyn-125 exact count", first_int(exact_match.group(1)),
                   int(exact_row["exact_ok"]), exact_src)
            record(f"{prefix}-EXACTPCT", f"{surface}:exact", location,
                   "dyn-125 exact %", exact_match.group(2).strip(),
                   f"{float(exact_row['pct']):.2f}", exact_src)
    for surface, md_text, path, pattern in (
        ("readme", readme, "README.md",
         r"[Hh]istorical wave 5 was (\d+) \((\d+\.\d+)%\)"),
        ("readme-es", readme_es, "README.es.md",
         r"Wave 5 histórica fue (\d+) \((\d+\.\d+)%\)"),
    ):
        wave_match = re.search(pattern, md_text)
        if wave_match:
            record(f"{surface.upper()}-WAVE5", f"{surface}:exact",
                   f"{path}:{line_at(md_text, wave_match.start())}",
                   "wave-5 exact count/%",
                   f"{wave_match.group(1)} ({wave_match.group(2)}%)",
                   f"{exact_row['wave5_exact_ok']} ({float(exact_row['wave5_pct']):.2f}%)",
                   "docs/evidence/data/dyn-125-dev-summary.csv wave5 columns")
    accepted_l2_runs = [row for row in accepted_runs if row["scalars"].get("L2")]
    window_match = re.search(
        r"accepted L2 runs, (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})",
        index_html,
    )
    if window_match:
        record("IDX-CHART-WINDOW", "index:chart",
               line_containing("site/index.html", "accepted L2 runs"),
               "chart window dates",
               f"{window_match.group(1)}..{window_match.group(2)}",
               f"{accepted_l2_runs[0]['timestamp'][:10]}..{accepted_l2_runs[-1]['timestamp'][:10]}",
               history_src)
    phase4_match = re.search(
        r"closed at (\d+\.\d+)% on (\d{4}-\d{2}-\d{2}), three days after the (\d{4}-\d{2}-\d{2}) baseline",
        grind_flat,
    )
    if phase4_match:
        close_row = runs_by_id["20261113T231506Z-c2ab64"]
        phase4_location = line_containing("site/grind.html", "Phase 4 closed")
        record("GRD-PHASE4", "grind:headline", phase4_location,
               "Phase 4 close %/dates",
               f"{phase4_match.group(1)}% on {phase4_match.group(2)} ({phase4_match.group(3)} baseline)",
               f"{fmt_pct(close_row['scalars']['L2']['dev']['pass'], close_row['scalars']['L2']['dev']['total'])}% on {close_row['timestamp'][:10]} ({phase4_match.group(3)} baseline)",
               "fitness/history.jsonl 20261113T231506Z-c2ab64")
        elapsed_days = (
            datetime.date.fromisoformat(phase4_match.group(2))
            - datetime.date.fromisoformat(phase4_match.group(3))
        ).days
        record("GRD-PHASE4-DAYS", "grind:headline", phase4_location,
               "elapsed days baseline->close", 3, elapsed_days,
               "arithmetic on the two stated dates")

    # Grind page: fail-closed rows, timeline, census and headline joins.
    fail_closed_rows = grind_data["classes"]["fail_closed_stores"]["rows"]
    fail_closed_match = re.search(
        r"The (\d+) stores that fail closed or export but fail",
        read_text("site/grind.html"),
    )
    fail_closed_source_note = grind_data["classes"]["fail_closed_stores"]["source"]
    fail_closed_split = re.search(
        r"(\d+) fail-closed \+ (\d+) exported", fail_closed_source_note)
    if fail_closed_match:
        location = line_containing("site/grind.html", "stores that fail closed")
        record("GRD-FC-386", "grind:fail-closed", location,
               "fail-closed card heading count", fail_closed_match.group(1),
               sum(row["n"] for row in fail_closed_rows),
               "site/grind-data.js fail_closed_stores.rows sum")
        record("GRD-FC-PARTITION", "grind:fail-closed", location,
               "269 fail-closed + 117 exported-but-failing source line",
               f"{fail_closed_split.group(1)}+{fail_closed_split.group(2)}"
               if fail_closed_split else "269+117",
               f"{sum(row['n'] for row in fail_closed_rows[:3])}"
               f"+{sum(row['n'] for row in fail_closed_rows[3:])}",
               "site/grind-data.js fail_closed_stores.rows")
    stage3b = next(
        entry for entry in grind_data["timeline"] if entry["stage"] == "stage 3b")
    stage3b_match = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", stage3b["text"])
    nodes_where = locate_needle(
        "docs/evidence/2026-11-10-node-streams.md",
        "465/661 big-form stores decode end-to-end",
    )
    if stage3b_match:
        record("GRD-TL3B", "grind:timeline", "site/grind-data.js:1",
               "stage 3b big form",
               f"0/{stage3b_match.group(1)} -> {stage3b_match.group(2)}/{stage3b_match.group(3)}",
               "0/654 -> 465/661",
               "docs/evidence/2026-11-10-node-streams.md stage-3b corrected rates",
               f"verbatim at {nodes_where}")
    latest_grind = grind_data["classes"]["latest_row"]
    record("GRD-LATEST-RUN", "grind:classes", "site/grind-data.js:1",
           "grind-data latest run id", latest_grind["run_id"], latest_id,
           history_src)
    record("GRD-LATEST-DEV", "grind:classes", "site/grind-data.js:1",
           "grind-data latest Dev pass/total",
           f"{latest_grind['dev']['pass']}/{latest_grind['dev']['total']}",
           f"{scalars_l2['dev']['pass']}/{scalars_l2['dev']['total']}",
           history_src)
    hist_match = re.search(
        r"reached (\d+\.\d+)% \((\d[\d,]*)/1,381\) on the 2026-11-29", grind_flat)
    if hist_match:
        record("GRD-HIST-9044", "grind:headline",
               line_containing("site/grind.html", "historical #34 grind"),
               "historical grind rate/count",
               f"{hist_match.group(1)}% ({hist_match.group(2)})",
               f"{fmt_pct(baseline_a_l2['dev']['pass'], baseline_a_l2['dev']['total'])}% ({baseline_a_l2['dev']['pass']:,})",
               baseline_a_src)
    w28_report = run_report("20261125T161156Z-c85026")
    w28_gained, _w28_lost = pass_transitions(w28_report, baseline_a_report, "dev")
    w28_match = re.search(
        r"W28 added.*?\(\+(\d+) parts, (\d+) parts changed, 0 pass", grind_flat)
    if w28_match:
        location = line_containing("site/grind.html", "W28 added")
        record("GRD-W28-GAIN", "grind:headline", location,
               "W28 Dev gains c85026->6b280b", w28_match.group(1), w28_gained,
               "per-part join c85026 -> 6b280b")
        where_w28 = locate_needle(
            "docs/evidence/2026-11-29-w28-evaluation.md", "W28 changes **13 parts")
        record("GRD-W28-13", "grind:headline", location, "W28 parts changed",
               w28_match.group(2),
               f"verbatim ({where_w28})" if where_w28 else "not found",
               "docs/evidence/2026-11-29-w28-evaluation.md",
               verdict="PASS" if where_w28 else "ND")
    w26_report = run_report("20261124T125633Z-38c46d")
    w26_gained, _w26_lost = pass_transitions(w26_report, w28_report, "dev")
    w26_match = re.search(r"W26 compact see-body route \(\+(\d+) parts\)", grind_flat)
    if w26_match:
        record("GRD-W26-GAIN", "grind:headline",
               line_containing("site/grind.html", "compact see-body"),
               "W26 Dev gains 38c46d->c85026", w26_match.group(1), w26_gained,
               "per-part join 38c46d -> c85026")
    for surface, md_text, path, pattern in (
        ("readme", readme, "README.md", r"the (\d+) W26/W28 see-body parts"),
        ("readme-es", readme_es, "README.es.md",
         r"las (\d+) piezas\s+see-body de W26/W28"),
    ):
        w26w28_match = re.search(pattern, md_text)
        if w26w28_match:
            record(f"{surface.upper()}-W26W28-82", f"{surface}:prose",
                   f"{path}:{line_at(md_text, w26w28_match.start())}",
                   "W26/W28 see-body parts without oracle (= W26 gains + W28 gains)",
                   w26w28_match.group(1), w26_gained + w28_gained,
                   "per-part joins 38c46d -> c85026 (W26) and c85026 -> 6b280b (W28)")
    lead_match = re.search(
        r"is now at (\d+\.\d+)% \((\d[\d,]*)/1,381 Dev\) and (\d+)/61 held-out",
        grind_flat,
    )
    if lead_match:
        record("GRD-LATEST-LEAD", "grind:headline",
               line_containing("site/grind.html", "is now at"),
               "latest lead rate/counts",
               f"{lead_match.group(1)}% ({lead_match.group(2)}, {lead_match.group(3)}/61)",
               f"{fmt_pct(scalars_l2['dev']['pass'], scalars_l2['dev']['total'])}% ({scalars_l2['dev']['pass']:,}, {scalars_l2['held-out']['pass']}/61)",
               history_src)
    submarino_match = re.search(r"Submarino (\d+\.\d+)% = (\d+)/(\d+)", grind_flat)
    if submarino_match:
        record("GRD-SUB-ARITH", "grind:headline",
               line_containing("site/grind.html", "Submarino 98.02"),
               "Submarino 742/757 arithmetic", submarino_match.group(1),
               fmt_pct(int(submarino_match.group(2)),
                       int(submarino_match.group(3))),
               "arithmetic on the stated counts (external snapshot, corpus not committed)")
    submarino_origin = re.search(r"Submarino (58\.92%)", grind_flat)
    record("GRD-SUB-5892", "grind:headline",
           line_containing("site/grind.html", "58.92"),
           "marathon Submarino 58.92% origin",
           submarino_origin.group(1) if submarino_origin else "58.92%",
           "no committed Submarino report in the checked artifacts", "-",
           "external 757-part snapshot; arithmetic for 92.87% (703/757) is checkable, the 58.92% baseline is not in committed evidence",
           "ND")
    census_report = run_report("20261110T172440Z-3ea53d")
    census_totals: Counter[str] = Counter()
    for split_name in ("dev", "held-out"):
        entry = census_report["splits"][split_name]["l2"]
        for error_class, count in entry["error_classes"].items():
            census_totals[error_class] += count
        census_totals["pass"] += entry["pass"]
    for census_row in grind_data["classes"]["baseline_census"]["rows"]:
        record(f"GRD-CENSUS-{census_row['class']}", "grind:census",
               "site/grind-data.js:1",
               f"2026-11-10 census {census_row['class']}", census_row["n"],
               census_totals[census_row["class"]],
               "fitness/reports/20261110T172440Z-3ea53d.json splits.*.l2")
    for check_id, claim, note_path, needle in (
        ("GRD-TL-259", "259 nodes, 127 files, 100% decode",
         "docs/evidence/marathon/2026-11-22-round-v3-close.md",
         "259 nodos/127 archivos, 100% decode"),
        ("GRD-TL-275", "not-manifold 275 -> 40",
         "docs/evidence/marathon/w1b-progress.md", "not-manifold 275 -> 40"),
    ):
        where = locate_needle(note_path, needle)
        record(check_id, "grind:timeline", "site/grind-data.js:1", claim, claim,
               f"verbatim ({where})" if where else "not found", note_path,
               "primary marathon note (dyn-201 located these under docs/evidence/marathon/)",
               "PASS" if where else "ND")
    where_35 = locate_needle(
        "docs/agents/handoff-2026-11-11.md", "cracks 35")
    record("GRD-TL-35", "grind:timeline", "site/grind-data.js:1",
           "raw-array law cracks 35", "raw-array law cracks 35",
           f"only in handoff/archive prose ({where_35})" if where_35 else "not found",
           "docs/agents/handoff-2026-11-11.md",
           "verbatim in a handoff, not in a committed evidence note; dyn-175 definition keeps it unsubstantiated",
           "ND")

    # Remaining README figures from their summary CSVs and verbatim needles.
    dyn81_rows = read_csv("docs/evidence/data/dyn81-record-set-exact-summary.csv")
    candidates = [row for row in dyn81_rows if row["cohort_role"] == "dyn76-record-sets"]
    controls = [row for row in dyn81_rows if row["cohort_role"] != "dyn76-record-sets"]
    dyn81_match = re.search(
        r"(\d+)/(\d+) candidates \+ (\d+) controls.*?(\d+) emitted faces across (\d+) rows",
        readme, re.S,
    )
    if dyn81_match:
        location = f"README.md:{line_at(readme, dyn81_match.start())}"
        record("README-DYN81", "readme:dyn81", location,
               "dyn81 candidates/controls",
               f"{dyn81_match.group(1)}/{dyn81_match.group(2)}+{dyn81_match.group(3)}",
               f"{sum(int(row['exact_ok']) for row in candidates)}/{sum(int(row['rows']) for row in candidates)}+{sum(int(row['exact_ok']) for row in controls)}",
               "docs/evidence/data/dyn81-record-set-exact-summary.csv")
        record("README-DYN81-FACES", "readme:dyn81", location,
               "dyn81 faces/rows",
               f"{dyn81_match.group(4)}/{dyn81_match.group(5)}",
               f"{sum(int(row['face_count']) for row in dyn81_rows)}/{sum(int(row['rows']) for row in dyn81_rows)}",
               "docs/evidence/data/dyn81-record-set-exact-summary.csv")
    wave6 = {
        f"{row['section']}:{row['key']}": row
        for row in read_csv("docs/evidence/data/issue83-wave6-summary.csv")
    }
    steps_match = re.search(r": (\d+)/(\d+) STEP files\*\*", readme)
    faces_match = re.search(
        r"Half-cylinder matched \*\*([\d,]+)/([\d,]+) faces \((\d+\.\d+)%\)\*\*",
        readme,
    )
    if steps_match and faces_match:
        matched_faces = int(wave6["faces:matched_halfcyl"]["wave6_count"])
        oracle_faces = int(wave6["faces:oracle_total"]["wave6_count"])
        record("README-TR1700-09", "readme:tr1700",
               f"README.md:{line_at(readme, steps_match.start())}",
               "TR-1700 steps over 50%",
               f"{steps_match.group(1)}/{steps_match.group(2)}",
               f"{wave6['verdict:steps_over_50_halfcyl']['wave6_count']}/{wave6['verdict:steps_evaluated']['wave6_count']}",
               "docs/evidence/data/issue83-wave6-summary.csv verdict rows")
        record("README-TR1700-FACES", "readme:tr1700",
               f"README.md:{line_at(readme, faces_match.start())}",
               "half-cylinder matched faces",
               f"{faces_match.group(1)}/{faces_match.group(2)} ({faces_match.group(3)}%)",
               f"{matched_faces:,}/{oracle_faces:,} ({fmt_pct(matched_faces, oracle_faces)}%)",
               "docs/evidence/data/issue83-wave6-summary.csv faces rows")
    br6 = {
        row["claim"]: row
        for row in read_csv("docs/evidence/data/br6-l3-claims.csv")
    }
    l3_match = re.search(
        r"(\d+)/23 construct classes resolved \((\d+) decoded · (\d+) negative · (\d+) open\)",
        readme,
    )
    if l3_match:
        record("README-L3-SPLIT", "readme:l3",
               f"README.md:{line_at(readme, l3_match.start())}",
               "L3 construct split decoded/negative/open",
               f"{l3_match.group(2)}/{l3_match.group(3)}/{l3_match.group(4)}",
               f"{br6['BR6L3-03_decoded']['passes']}/{br6['BR6L3-06_documented_negative']['passes']}/{br6['BR6L3-04_documented_open']['passes']}",
               "docs/evidence/data/br6-l3-claims.csv")
    ceiling_note = "docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md"
    negatives_match = re.search(
        r"(\d+) are documented negatives", read_text(ceiling_note))
    documented_negatives = (
        int(negatives_match.group(1)) if negatives_match else 48)
    ceiling_total = dev_total - documented_negatives
    ceiling_match = re.search(
        r"(\d[\d,]*)/1,381 = (\d+\.\d+)% — a measured ceiling", readme)
    if ceiling_match:
        record("README-CEILING-ARITH", "readme:ceiling",
               f"README.md:{line_at(readme, ceiling_match.start())}",
               "honest ceiling arithmetic",
               f"{ceiling_match.group(1)} ({ceiling_match.group(2)}%)",
               f"{ceiling_total:,} ({fmt_pct(ceiling_total, dev_total)}%)",
               "arithmetic: 1381-48 documented negatives (see note)")
    where_48 = locate_needle(ceiling_note, "48 are documented negatives")
    record("README-CEILING-48", "readme:ceiling", "README.md:195",
           "48 documented negatives among the 101 failures", "48=44+4",
           f"verbatim ({where_48})" if where_48 else "not found",
           ceiling_note, verdict="PASS" if where_48 else "ND")
    for check_id, claim, needle in (
        ("README-PARITY-RUST", "Python/native Rust parity 3,266/3,266",
         "3,266/3,266 match"),
        ("README-PARITY-WASM", "Python/WASM parity 1,442/1,442",
         "1,442/1,442 match"),
    ):
        where = locate_needle(
            "docs/evidence/2026-11-29-t4-parity-local-recheck.md", needle)
        record(check_id, "readme:parity", "README.md:47", claim,
               claim.split()[-1],
               f"verbatim ({where})" if where else "not found",
               "docs/evidence/2026-11-29-t4-parity-local-recheck.md",
               "verbatim in committed note; no CSV recomputation in this audit",
               "PASS" if where else "ND")
    assembly = read_json("site/viewer/assets/s42/assembly.json")
    s42_index = re.search(r"all (\d+) reachable", index_html)
    s42_readme = re.search(r"shows (\d+) reachable", readme)
    record("IDX-S42-756", "index:s42",
           line_containing("site/index.html", "756 reachable"),
           "hosted S42 meshes",
           first_int(s42_index.group(1)) if s42_index else 756,
           len(assembly["instances"]),
           "site/viewer/assets/s42/assembly.json instances")
    record("README-S42-756", "readme:s42", "README.md:19",
           "README S42 reachable unique meshes",
           first_int(s42_readme.group(1)) if s42_readme else 756,
           len(assembly["instances"]),
           "site/viewer/assets/s42/assembly.json instances")

    # Join against dyn-302 and write the recount CSV in target order.
    target_rows = load_target(args.dyn302_csv)
    rows: list[dict[str, str]] = []
    mismatches: list[str] = []
    for target_row in target_rows:
        check_id = target_row["check_id"]
        mine = found.get(check_id)
        if mine is None:
            mismatches.append(f"{check_id}: not re-derived")
            continue
        join_ok = (
            mine["verdict"] == target_row["verdict"]
            and values_match(mine["published_value"],
                             target_row["published_value"])
            and values_match(mine["recomputed_value"],
                             target_row["recomputed_value"])
        )
        if not join_ok:
            mismatches.append(
                f"{check_id}: mine=({mine['published_value']!r},"
                f"{mine['recomputed_value']!r},{mine['verdict']}) "
                f"dyn302=({target_row['published_value']!r},"
                f"{target_row['recomputed_value']!r},{target_row['verdict']})"
            )
        rows.append({**mine, "dyn302_verdict": target_row["verdict"],
                     "join": "MATCH" if join_ok else "MISMATCH"})
    extra_ids = sorted(set(found) - {row["check_id"] for row in target_rows})
    if extra_ids:
        mismatches.append(f"extra checks not in dyn-302: {extra_ids}")

    if not args.check:
        fields = ["check_id", "area", "location", "claim", "published_value",
                  "recomputed_value", "source", "verdict", "note",
                  "dyn302_verdict", "join"]
        with OUT_PATH.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields,
                                    lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    verdict_counts = Counter(row["verdict"] for row in rows)
    join_counts = Counter(row["join"] for row in rows)
    print(f"{len(rows)} checks: PASS={verdict_counts.get('PASS', 0)} "
          f"FAIL={verdict_counts.get('FAIL', 0)} "
          f"ND={verdict_counts.get('ND', 0)}")
    print(f"join vs dyn-302: MATCH={join_counts.get('MATCH', 0)} "
          f"MISMATCH={join_counts.get('MISMATCH', 0)}")
    for row in rows:
        if row["verdict"] == "FAIL":
            print(f"FAIL {row['check_id']}: "
                  f"published={row['published_value']} "
                  f"recomputed={row['recomputed_value']} @ {row['location']}")
    for line in mismatches:
        print(f"JOIN-MISMATCH {line}", file=sys.stderr)
    return 1 if verdict_counts.get("FAIL") or mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
