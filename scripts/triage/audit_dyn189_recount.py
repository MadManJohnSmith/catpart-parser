#!/usr/bin/env python3
"""Independent recount audit of the dyn-189 recount audit (2026-12-12)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYNAUDIT = ROOT / "scripts" / "triage" / "audit_dyn161_recount.py"
DYNNOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-189-dyn161-recount.md"
DYNCHECKS = DATA / "dyn-189-dyn161-recount-checks.csv"
CURVES = ROOT / "src" / "catpart" / "geometry" / "curves.py"
RUNNER = ROOT / "scripts" / "triage" / "measure_u4_skip_law.py"
DEFAULT_OUT = DATA / "dyn-203-dyn189-recount-checks.csv"

FIELDS = [
    "check_id",
    "category",
    "description",
    "claim_id",
    "entry_id",
    "source",
    "citation",
    "claim",
    "expected",
    "observed",
    "result",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []
        self.n = 0
        self.mismatches: list[dict[str, str]] = []

    def add(self, category, description, expected, observed, **extra):
        self.n += 1
        row = {
            "check_id": f"C{self.n:03d}",
            "category": category,
            "description": description,
            "claim_id": extra.get("claim_id", ""),
            "entry_id": extra.get("entry_id", ""),
            "source": extra.get("source", ""),
            "citation": extra.get("citation", ""),
            "claim": extra.get("claim", ""),
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        }
        self.rows.append(row)
        if row["result"] == "MISMATCH":
            self.mismatches.append(row)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)


def csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    audit = Audit()

    tmp = Path("/tmp/opencode/dyn203-dyn189-recomputed.csv")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-I", str(DYNAUDIT), "--out", str(tmp)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    recomputed_hash = sha256(tmp) if tmp.exists() else ""
    committed_hash = sha256(DYNCHECKS)
    audit.add(
        "file_hash",
        "re-run audit_dyn161_recount.py matches committed dyn-189 checks CSV",
        committed_hash,
        recomputed_hash,
        source=str(DYNAUDIT.relative_to(ROOT)),
        citation=str(DYNCHECKS.relative_to(ROOT)),
    )

    recomputed = csv_rows(tmp) if tmp.exists() else []
    total = len(recomputed)
    match = sum(1 for r in recomputed if r["result"] == "MATCH")
    mismatch = sum(1 for r in recomputed if r["result"] == "MISMATCH")
    audit.add("population", "dyn-189 checks total", 171, total)
    audit.add("population", "dyn-189 checks MATCH", 143, match)
    audit.add("population", "dyn-189 checks MISMATCH", 28, mismatch)

    cats = Counter(r["category"] for r in recomputed)
    expected_cats = {
        "file_hash": 2,
        "population": 10,
        "sample_citation": 40,
        "sample_claim": 40,
        "sample_group": 22,
        "probe": 21,
        "aggregation": 19,
        "coverage": 5,
        "decoder": 3,
        "note_prose": 8,
        "unsupported_claim": 1,
    }
    for cat, exp in sorted(expected_cats.items()):
        audit.add("category_count", f"dyn-189 category {cat}", exp, cats.get(cat, 0))

    agg_rows = [r for r in recomputed if r["category"] == "aggregation"]
    verbatim = 179 - len(agg_rows)
    audit.add("coverage", "verbatim-token claims", 160, verbatim)
    audit.add("coverage", "claims needing aggregation/ratio", 19, len(agg_rows))
    agg_mismatch = [r for r in agg_rows if r["result"] == "MISMATCH"]
    audit.add("coverage", "aggregation claims reproduced", 18, len(agg_rows) - len(agg_mismatch))
    audit.add("coverage", "aggregation claims unsupported", 1, len(agg_mismatch))

    cite_rows = [r for r in recomputed if r["category"] == "sample_citation"]
    line_exact = sum(1 for r in cite_rows if r["result"] == "MATCH")
    off_line = sum(1 for r in cite_rows if r["result"] == "MISMATCH")
    audit.add("sample_citation", "sample citations line-exact", 19, line_exact)
    audit.add("sample_citation", "sample citations off-line", 21, off_line)

    dict_path = ROOT / "docs" / "format" / "dictionary.json"
    entries = json.loads(dict_path.read_text(encoding="utf-8"))["entries"]
    conf = Counter(e.get("confidence") for e in entries)
    claims = []
    for e in entries:
        for c in (e.get("coverage") or []):
            claims.append(c)
    audit.add("population", "dictionary entries", 100, len(entries))
    audit.add("population", "confidence confirmed", 51, conf.get("confirmed", 0))
    audit.add("population", "confidence candidate", 36, conf.get("candidate", 0))
    audit.add("population", "confidence negative", 7, conf.get("negative", 0))
    audit.add("population", "confidence unknown", 6, conf.get("unknown", 0))
    audit.add("population", "coverage claims", 179, len(claims))

    cited_note = ROOT / "docs" / "evidence" / "2026-11-12-curve-entry-analysis.md"
    note_text = cited_note.read_text(encoding="utf-8", errors="replace")
    audit.add(
        "curve_entries",
        "cited note contains 669",
        "absent",
        "present" if "669" in note_text else "absent",
        citation=str(cited_note.relative_to(ROOT)),
    )
    audit.add(
        "curve_entries",
        "cited note contains 8,992/8992",
        "absent",
        "present" if ("8992" in note_text or "8,992" in note_text) else "absent",
        citation=str(cited_note.relative_to(ROOT)),
    )
    curves_text = CURVES.read_text(encoding="utf-8", errors="replace")
    curves_lines = curves_text.splitlines()
    line18 = curves_lines[17] if len(curves_lines) >= 18 else ""
    audit.add(
        "curve_entries",
        "curves.py:18 contains 669",
        "present",
        "present" if "669" in line18 else "absent",
        citation="src/catpart/geometry/curves.py:18",
    )
    audit.add(
        "curve_entries",
        "curves.py:18 contains 8,992",
        "present",
        "present" if ("8,992" in line18 or "8992" in line18) else "absent",
        citation="src/catpart/geometry/curves.py:18",
    )
    audit.add(
        "curve_entries",
        "runner measure_u4_skip_law.py exists",
        "exists",
        "exists" if RUNNER.exists() else "missing",
    )
    u4_files = DATA / "u4-skip-law-files.csv"
    u4_claims = DATA / "u4-skip-law-claims.csv"
    audit.add(
        "curve_entries",
        "runner output u4-skip-law-files.csv committed",
        "not committed",
        "committed" if u4_files.exists() else "not committed",
    )
    audit.add(
        "curve_entries",
        "runner output u4-skip-law-claims.csv committed",
        "not committed",
        "committed" if u4_claims.exists() else "not committed",
    )

    note = DYNNOTE.read_text(encoding="utf-8", errors="replace")
    audit.add("note_prose", "note mentions 171 checks", "171", "171" if "171 checks" in note else "missing")
    audit.add("note_prose", "note mentions 143 MATCH", "143", "143" if "143 MATCH" in note else "missing")
    audit.add("note_prose", "note mentions 28 MISMATCH", "28", "28" if "28 MISMATCH" in note else "missing")
    audit.add("note_prose", "note mentions 100 entries", "100", "100" if "100 entries" in note else "missing")
    audit.add("note_prose", "note mentions 51/36/7/6 split", "51/36/7/6", "51/36/7/6" if "51/36/7/6" in note else "missing")
    audit.add("note_prose", "note mentions 179 claims", "179", "179" if ("179 coverage claims" in note or "179 claims" in note) else "missing")
    audit.add("note_prose", "note mentions 178/179 supported", "178/179", "178/179" if "178/179" in note else "missing")
    audit.add("note_prose", "note mentions 160/19 split", "160/19", "160/19" if "160/19" in note else "missing")
    audit.add("note_prose", "note mentions 156/23 split", "156/23", "156/23" if "156/23" in note else "missing")
    audit.add("note_prose", "note mentions 19/40 line-exact", "19/40", "19/40" if "19/40" in note else "missing")

    audit.write(args.out)
    print(
        "dyn-189 recount: "
        f"{len(audit.rows)} checks, {len(audit.mismatches)} mismatches"
    )
    for row in audit.mismatches:
        print(
            f"  MISMATCH {row['check_id']} {row['category']} "
            f"{row['entry_id'] or row['claim_id'] or ''}: "
            f"expected {row['expected']!r}, observed {row['observed']!r}"
        )
    return 1 if audit.mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
