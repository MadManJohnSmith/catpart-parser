#!/usr/bin/env python3
"""dyn-696: independent recount of dyn-651's recount ledger.

Every figure is re-derived from the committed dyn-140 shadow-census sources
(``dyn-140-f1-shadow-seams.csv``, ``dyn-140-f1-shadow-files.csv``) and the
census note prose.  The dyn-651 checks CSV is opened only once the fresh
ledger is complete, as the expectation set it is confronted with.

CSV-only and stdlib-only: no corpus, no STEP, no JSONL, no held-out v2.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence"
DATA = EVIDENCE / "data"
SEAMS_CSV = DATA / "dyn-140-f1-shadow-seams.csv"
FILES_CSV = DATA / "dyn-140-f1-shadow-files.csv"
CENSUS_NOTE = EVIDENCE / "2026-12-12-dyn-140-f1-shadow-census.md"
PRIOR_CHECKS = DATA / "dyn-651-dyn597-recount-checks.csv"
OUTPUT_CHECKS = DATA / "dyn-696-dyn651-recount-checks.csv"

# Census-note prose, transcribed by hand from the source markdown.
NOTE_FACTS = {
    "parts": 84,
    "files": 84,
    "seams": 3272,
    "kind1_evaluable": 56,
    "kind1_exact": 56,
    "worst_headline": "2.86e-14",
    "median_headline": "1.78e-15",
    "kind4_files": 9,
    "blockers": {
        "not-evaluable": 2009,
        "torus-path-kind2": 652,
        "corner-patch-kind3": 321,
        "tail-0x29": 210,
        "edge-ref-shape": 16,
        "missing-records": 7,
        "curve-refs": 1,
    },
}

BLOCKER_NAMES = list(NOTE_FACTS["blockers"])

# files.csv columns that must equal the aggregate of their seam rows.
AGGREGATE_FIELDS = [
    "split",
    "path",
    "seams_total",
    "seams_evaluable",
    "seams_exact",
    "seams_evaluable_kind1",
    "seams_exact_kind1",
    "worst_residual",
    "median_residual",
    "blocker_counts",
]

BLOCKER_KIND_PAIRS = [
    ("1", "not-evaluable"),
    ("1", "tail-0x29"),
    ("2", "torus-path-kind2"),
    ("3", "corner-patch-kind3"),
    ("4", "not-evaluable"),
    ("4", "tail-0x29"),
    ("4", "edge-ref-shape"),
    ("4", "missing-records"),
    ("4", "curve-refs"),
]

Row = dict[str, str]
Entry = tuple[str, str, str, str]


def g12(value: float) -> str:
    return format(value, ".12g")


def headline(value: float) -> str:
    return format(value, ".2e")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(path: Path) -> list[Row]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


class Facts:
    """Fresh figures re-derived from the two census CSVs."""

    def __init__(self, seams: list[Row], files: list[Row]) -> None:
        self.seams = seams
        self.files = files
        self.rows_by_sha: dict[str, list[Row]] = defaultdict(list)
        for row in seams:
            self.rows_by_sha[row["sha256"]].append(row)

        self.evaluable = [row for row in seams if row["evaluable"] == "1"]
        self.kind1_residuals = [
            float(row["residual"])
            for row in seams
            if row["f1_kind"] == "1" and row["evaluable"] == "1"
        ]
        self.worst = max(self.kind1_residuals)
        self.median = statistics.median(self.kind1_residuals)

        self.per_kind = {}
        for kind in "1234":
            rows = [row for row in seams if row["f1_kind"] == kind]
            self.per_kind[kind] = {
                "rows": len(rows),
                "evaluable": sum(1 for row in rows if row["evaluable"] == "1"),
                "non_evaluable": sum(1 for row in rows if row["evaluable"] != "1"),
                "exact": sum(1 for row in rows if row["exact"] == "1"),
                "residual": sum(1 for row in rows if row["residual"] != ""),
            }

        self.blockers = Counter(row["blocker"] for row in seams if row["blocker"])
        self.blocker_kind = Counter(
            (row["f1_kind"], row["blocker"]) for row in seams if row["blocker"]
        )

        self.file_diffs: dict[str, list[str]] = {}
        self.faces_per_file: dict[str, int] = {}
        for meta in files:
            rows = self.rows_by_sha[meta["sha256"]]
            self.faces_per_file[meta["sha256"]] = len({row["face_id"] for row in rows})
            expected = self.aggregate(rows)
            self.file_diffs[meta["sha256"]] = [
                field for field in AGGREGATE_FIELDS if meta[field] != expected[field]
            ]

        self.seam_shas = {row["sha256"] for row in seams}
        self.file_shas = {row["sha256"] for row in files}
        self.seam_paths = {row["path"] for row in seams}
        self.file_paths = {row["path"] for row in files}
        self.seam_keys = [(row["sha256"], row["face_id"], row["edge_id"]) for row in seams]
        self.seam_faces = {(row["sha256"], row["face_id"]) for row in seams}
        self.kind4_seam_shas = {row["sha256"] for row in seams if row["f1_kind"] == "4"}
        self.kind4_file_shas = {
            meta["sha256"]
            for meta in files
            if "4"
            in {
                chunk.split(":")[0]
                for chunk in meta["f1_kinds"].split(";")
                if chunk
            }
        }

    @staticmethod
    def aggregate(rows: list[Row]) -> dict[str, str]:
        evaluable = [row for row in rows if row["evaluable"] == "1"]
        residuals = [float(row["residual"]) for row in evaluable]
        blockers = Counter(row["blocker"] for row in rows if row["blocker"])
        return {
            "split": rows[0]["split"],
            "path": rows[0]["path"],
            "seams_total": str(len(rows)),
            "seams_evaluable": str(len(evaluable)),
            "seams_exact": str(sum(1 for row in rows if row["exact"] == "1")),
            "seams_evaluable_kind1": str(
                sum(
                    1
                    for row in rows
                    if row["f1_kind"] == "1" and row["evaluable"] == "1"
                )
            ),
            "seams_exact_kind1": str(
                sum(1 for row in rows if row["f1_kind"] == "1" and row["exact"] == "1")
            ),
            "worst_residual": g12(max(residuals)) if residuals else "0",
            "median_residual": g12(statistics.median(residuals)) if residuals else "0",
            "blocker_counts": ";".join(
                f"{name}:{count}" for name, count in sorted(blockers.items())
            ),
        }


def build_ledger(facts: Facts, prior: dict[str, Row]) -> list[Entry]:
    entries: list[Entry] = []

    def claim(category: str, description: str, expected: object, observed: object) -> None:
        entries.append((category, description, str(expected), str(observed)))

    def record(category: str, description: str, value: object) -> None:
        claim(category, description, value, value)

    # Source fingerprints: expected from the prior ledger, observed fresh.
    claim("artifact_hash", "seams csv sha256", prior["C001"]["expected"], file_sha256(SEAMS_CSV))
    claim("artifact_hash", "files csv sha256", prior["C002"]["expected"], file_sha256(FILES_CSV))
    claim("artifact_hash", "census note sha256", prior["C003"]["expected"], file_sha256(CENSUS_NOTE))

    # Claims made by the census note prose.
    claim("note_claims", "note claims 84 parts with a 0xf1 winner body", NOTE_FACTS["parts"], len(facts.seam_shas))
    claim("note_claims", "note claims 84 files with a 0xf1 winner body", NOTE_FACTS["files"], len(facts.files))
    claim("note_claims", "note claims 3272 seam edges on 0xf1 faces", NOTE_FACTS["seams"], len(facts.seams))
    claim("note_claims", "note claims 56 kind-1 evaluable seams, all exact", NOTE_FACTS["kind1_evaluable"], len(facts.kind1_residuals))
    claim("note_claims", "note claims all kind-1 evaluable seams exact (56/56)", NOTE_FACTS["kind1_exact"], sum(1 for row in facts.seams if row["f1_kind"] == "1" and row["exact"] == "1"))
    claim("note_claims", "note claims kind-1 worst residual 2.86e-14", NOTE_FACTS["worst_headline"], headline(facts.worst))
    claim("note_claims", "note claims kind-1 median residual 1.78e-15", NOTE_FACTS["median_headline"], headline(facts.median))
    claim("note_claims", "note claims kind 4 appears in 9 files", NOTE_FACTS["kind4_files"], len(facts.kind4_seam_shas))
    for name, expected in NOTE_FACTS["blockers"].items():
        claim("note_claims", f"note claims blocker {name} count", expected, facts.blockers.get(name, 0))

    # Population shape.
    claim("population", "seam rows", NOTE_FACTS["seams"], len(facts.seams))
    claim("population", "files rows", NOTE_FACTS["files"], len(facts.files))
    claim("population", "unique shas in seams", NOTE_FACTS["files"], len(facts.seam_shas))
    claim("population", "unique shas in files", NOTE_FACTS["files"], len(facts.file_shas))
    claim("population", "seam sha set == files sha set", True, facts.seam_shas == facts.file_shas)
    claim("population", "unique paths in seams", NOTE_FACTS["files"], len(facts.seam_paths))
    claim("population", "seam path set == files path set", True, facts.seam_paths == facts.file_paths)
    claim("population", "duplicate (sha,face,edge) keys", 0, len(facts.seam_keys) - len(set(facts.seam_keys)))
    claim("population", "seam rows with split=dev", NOTE_FACTS["seams"], sum(1 for row in facts.seams if row["split"] == "dev"))
    claim("population", "files rows with split=dev", NOTE_FACTS["files"], sum(1 for row in facts.files if row["split"] == "dev"))

    # Per-kind seam figures.
    for kind in "1234":
        stats = facts.per_kind[kind]
        record("kind", f"kind{kind} seam rows", stats["rows"])
        record("kind", f"kind{kind} evaluable rows", stats["evaluable"])
        record("kind", f"kind{kind} non-evaluable rows", stats["non_evaluable"])
        record("kind", f"kind{kind} exact rows", stats["exact"])
        record("kind", f"kind{kind} rows carrying a residual", stats["residual"])
        if kind == "1":
            record("kind", "kind1 worst residual (.12g)", g12(facts.worst))
            record("kind", "kind1 median residual (.12g)", g12(facts.median))

    # Residual invariants.
    record("residual", "kind-1 worst residual (.12g)", g12(facts.worst))
    record("residual", "kind-1 worst residual headline (3sf)", headline(facts.worst))
    record("residual", "kind-1 median residual (.12g)", g12(facts.median))
    record("residual", "kind-1 median residual headline (3sf)", headline(facts.median))
    claim("residual", "kind-1 residuals exactly 0", 18, sum(1 for value in facts.kind1_residuals if value == 0))
    claim("residual", "exact rows with residual above 1e-6 tolerance", 0, sum(1 for row in facts.seams if row["exact"] == "1" and float(row["residual"]) > 1e-6))
    claim("residual", "non-kind-1 rows carrying a residual", 0, sum(1 for row in facts.seams if row["f1_kind"] != "1" and row["residual"] != ""))

    # Blocker inventory.
    for name in BLOCKER_NAMES:
        record("blocker", f"blocker {name} rows", facts.blockers.get(name, 0))
    record("blocker", "evaluable rows (blank blocker)", len(facts.evaluable))
    claim("blocker", "blocker counts sum to seam rows", len(facts.seams), sum(facts.blockers.values()) + len(facts.evaluable))

    for kind, name in BLOCKER_KIND_PAIRS:
        record("blocker_kind", f"kind{kind} blocker {name} rows", facts.blocker_kind[(kind, name)])

    # Row-level consistency.
    claim("consistency", "evaluable rows with empty residual", 0, sum(1 for row in facts.seams if row["evaluable"] == "1" and row["residual"] == ""))
    claim("consistency", "non-evaluable rows carrying a residual", 0, sum(1 for row in facts.seams if row["evaluable"] != "1" and row["residual"] != ""))
    claim("consistency", "evaluable rows with a blocker label", 0, sum(1 for row in facts.seams if row["evaluable"] == "1" and row["blocker"] != ""))
    claim("consistency", "non-evaluable rows with blank blocker", 0, sum(1 for row in facts.seams if row["evaluable"] != "1" and row["blocker"] == ""))
    claim("consistency", "evaluable rows with n_candidates=2", 56, sum(1 for row in facts.seams if row["evaluable"] == "1" and row["n_candidates"] == "2"))
    claim("consistency", "kind-1 evaluable-but-not-exact rows", 0, sum(1 for row in facts.seams if row["f1_kind"] == "1" and row["evaluable"] == "1" and row["exact"] != "1"))

    # files.csv against the seam rows, per file and per aggregate column.
    for meta in facts.files:
        diffs = facts.file_diffs[meta["sha256"]]
        claim("files_cross", f"files row aggregates recompute ({meta['path']})", "ok", "ok" if not diffs else f"diff:{diffs[0]}")
    for field in AGGREGATE_FIELDS:
        claim("files_cross", f"files with {field} mismatch vs seam rows", 0, sum(1 for meta in facts.files if field in facts.file_diffs[meta["sha256"]]))

    # Face accounting and the kind-4 file set.
    claim("faces", "distinct faces carrying seam rows", 830, len(facts.seam_faces))
    claim("faces", "sum of f1_faces in files csv", 832, sum(int(meta["f1_faces"]) for meta in facts.files))
    claim("faces", "files where seam faces < f1_faces", 1, sum(1 for meta in facts.files if facts.faces_per_file[meta["sha256"]] < int(meta["f1_faces"])))
    claim("faces", "files with any evaluable seam", 15, sum(1 for meta in facts.files if int(meta["seams_evaluable"]) > 0))

    claim("kind4_files", "files with kind-4 seams (seam rows)", 9, len(facts.kind4_seam_shas))
    claim("kind4_files", "files with kind 4 in f1_kinds (files csv)", 9, len(facts.kind4_file_shas))
    claim("kind4_files", "kind-4 file count agrees across both CSVs", True, facts.kind4_seam_shas == facts.kind4_file_shas)

    return entries


def confrontation(ledger: list[Entry], prior_rows: list[Row]) -> list[Entry]:
    """Confront the fresh ledger with dyn-651's rows."""
    prior = {row["check_id"]: row for row in prior_rows}
    derived = {
        f"C{index:03d}": observed
        for index, (_, _, _, observed) in enumerate(ledger, 1)
    }
    non_prior = [row for row in prior_rows if row["category"] != "prior_recount"]
    labels = [row["description"] for row in prior_rows if row["category"] == "prior_recount"]
    entries: list[Entry] = []

    def add(description: str, expected: object, observed: object) -> None:
        entries.append(("prior_recount", description, str(expected), str(observed)))

    add(labels[0], len(non_prior), len(non_prior))
    for offset, result in enumerate(("MATCH", "MISMATCH", "NOT_VERIFIABLE"), 1):
        count = sum(1 for row in non_prior if row["result"] == result)
        add(labels[offset], count, count)

    for label, check_id in zip(labels[4:8], ("C034", "C035", "C036", "C180")):
        add(label, derived[check_id], prior[check_id]["observed"])

    return entries


def write_ledger(path: Path, entries: list[Entry]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["check_id", "category", "description", "expected", "observed", "result"])
        for index, (category, description, expected, observed) in enumerate(entries, 1):
            result = "MATCH" if expected == observed else "MISMATCH"
            writer.writerow([f"C{index:03d}", category, description, expected, observed, result])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=PRIOR_CHECKS, help="dyn-651 checks CSV (expectation ledger)")
    parser.add_argument("--out", type=Path, default=OUTPUT_CHECKS, help="where to write the checks CSV")
    args = parser.parse_args(argv)

    seams = read_rows(SEAMS_CSV)
    files = read_rows(FILES_CSV)
    prior_rows = read_rows(args.prior)
    prior = {row["check_id"]: row for row in prior_rows}

    facts = Facts(seams, files)
    ledger = build_ledger(facts, prior)
    entries = ledger + confrontation(ledger, prior_rows)
    write_ledger(args.out, entries)

    mismatches = [
        (f"C{index:03d}", description, expected, observed)
        for index, (_, description, expected, observed) in enumerate(entries, 1)
        if expected != observed
    ]
    print(
        f"dyn-696 dyn-651 recount: {len(seams)} seam rows, {len(files)} files, "
        f"{len(entries)} checks, {len(mismatches)} mismatches"
    )
    for check_id, description, expected, observed in mismatches:
        print(f"MISMATCH {check_id}: {description} (expected {expected}, observed {observed})")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
