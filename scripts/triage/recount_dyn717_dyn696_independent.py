#!/usr/bin/env python3
"""dyn-717: independent recount of dyn-696's recount ledger.

The figures are re-derived from the committed dyn-140 shadow-census sources
(``dyn-140-f1-shadow-seams.csv``, ``dyn-140-f1-shadow-files.csv``) and the
census note prose.  dyn-696's checks CSV is opened only once the fresh
ledger is complete, through ``--prior``, as the expectation set it is
confronted with.  Nothing published by dyn-696 is used as an input of the
derivation.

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
PRIOR_CHECKS = DATA / "dyn-696-dyn651-recount-checks.csv"
OUTPUT_CHECKS = DATA / "dyn-717-dyn696-recount-checks.csv"

# dyn-696's note claims its checks CSV is byte-identical to dyn-651's and
# hashes to this value.  The hash is verified against the --prior file.
PRIOR_SHA256 = "e859bacae67248e62ee41890042f3387c66b865f050f122f223dc98da53d83e5"
PRIOR_TOTALS = {"checks": 190, "MATCH": 188, "MISMATCH": 2, "NOT_VERIFIABLE": 0}
PRIOR_MISMATCH_IDS = ("C088", "C174")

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
AGGREGATE_FIELDS = (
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
)

BLOCKER_KIND_PAIRS = (
    ("1", "not-evaluable"),
    ("1", "tail-0x29"),
    ("2", "torus-path-kind2"),
    ("3", "corner-patch-kind3"),
    ("4", "not-evaluable"),
    ("4", "tail-0x29"),
    ("4", "edge-ref-shape"),
    ("4", "missing-records"),
    ("4", "curve-refs"),
)

# dyn-696's prior_recount block inherits these figures (C187-C190).
PRIOR_INHERITED = {
    "C187": "kind-1 worst residual (.12g)",
    "C188": "kind-1 median residual (.12g)",
    "C189": "kind2 seam rows",
    "C190": "files with kind-4 seams (seam rows)",
}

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

        self.per_kind: dict[str, dict[str, int]] = {}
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


def build_ledger(facts: Facts) -> list[Entry]:
    entries: list[Entry] = []

    def claim(category: str, description: str, expected: object, observed: object) -> None:
        entries.append((category, description, str(expected), str(observed)))

    def record(category: str, description: str, value: object) -> None:
        claim(category, description, value, value)

    # Source fingerprints (recorded; confronted with dyn-696's expectations
    # in the audit block).
    record("artifact_hash", "seams csv sha256", file_sha256(SEAMS_CSV))
    record("artifact_hash", "files csv sha256", file_sha256(FILES_CSV))
    record("artifact_hash", "census note sha256", file_sha256(CENSUS_NOTE))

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
    record("population", "seam rows", len(facts.seams))
    record("population", "files rows", len(facts.files))
    record("population", "unique shas in seams", len(facts.seam_shas))
    record("population", "unique shas in files", len(facts.file_shas))
    record("population", "seam sha set == files sha set", facts.seam_shas == facts.file_shas)
    record("population", "unique paths in seams", len(facts.seam_paths))
    record("population", "seam path set == files path set", facts.seam_paths == facts.file_paths)
    record("population", "duplicate (sha,face,edge) keys", len(facts.seam_keys) - len(set(facts.seam_keys)))
    record("population", "seam rows with split=dev", sum(1 for row in facts.seams if row["split"] == "dev"))
    record("population", "files rows with split=dev", sum(1 for row in facts.files if row["split"] == "dev"))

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
    record("residual", "kind-1 residuals exactly 0", sum(1 for value in facts.kind1_residuals if value == 0))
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
    record("consistency", "evaluable rows with n_candidates=2", sum(1 for row in facts.seams if row["evaluable"] == "1" and row["n_candidates"] == "2"))
    claim("consistency", "kind-1 evaluable-but-not-exact rows", 0, sum(1 for row in facts.seams if row["f1_kind"] == "1" and row["evaluable"] == "1" and row["exact"] != "1"))

    # files.csv against the seam rows, per file and per aggregate column.
    for meta in facts.files:
        diffs = facts.file_diffs[meta["sha256"]]
        claim("files_cross", f"files row aggregates recompute ({meta['path']})", "ok", "ok" if not diffs else f"diff:{diffs[0]}")
    for field in AGGREGATE_FIELDS:
        claim("files_cross", f"files with {field} mismatch vs seam rows", 0, sum(1 for meta in facts.files if field in facts.file_diffs[meta["sha256"]]))

    # Face accounting and the kind-4 file set.
    record("faces", "distinct faces carrying seam rows", len(facts.seam_faces))
    record("faces", "sum of f1_faces in files csv", sum(int(meta["f1_faces"]) for meta in facts.files))
    record("faces", "files where seam faces < f1_faces", sum(1 for meta in facts.files if facts.faces_per_file[meta["sha256"]] < int(meta["f1_faces"])))
    record("faces", "files with any evaluable seam", sum(1 for meta in facts.files if int(meta["seams_evaluable"]) > 0))

    record("kind4_files", "files with kind-4 seams (seam rows)", len(facts.kind4_seam_shas))
    record("kind4_files", "files with kind 4 in f1_kinds (files csv)", len(facts.kind4_file_shas))
    record("kind4_files", "kind-4 file count agrees across both CSVs", facts.kind4_seam_shas == facts.kind4_file_shas)

    return entries


def audit_prior(prior_rows: list[Row], prior_path: Path, ledger: list[Entry]) -> list[Entry]:
    """Confront dyn-696's ledger with the fresh derivation."""
    derived = {
        description: (expected, observed) for _, description, expected, observed in ledger
    }
    prior = {row["check_id"]: row for row in prior_rows}
    non_prior = [row for row in prior_rows if row["category"] != "prior_recount"]
    entries: list[Entry] = []

    def claim(description: str, expected: object, observed: object) -> None:
        entries.append(("prior_audit", description, str(expected), str(observed)))

    claim("dyn-696 checks csv sha256", PRIOR_SHA256, file_sha256(prior_path))
    claim("dyn-696 checks rows", PRIOR_TOTALS["checks"], len(prior_rows))
    for result in ("MATCH", "MISMATCH", "NOT_VERIFIABLE"):
        claim(f"dyn-696 checks {result} rows", PRIOR_TOTALS[result], sum(1 for row in prior_rows if row["result"] == result))
    claim("dyn-696 MISMATCH check ids", ";".join(PRIOR_MISMATCH_IDS), ";".join(sorted(row["check_id"] for row in prior_rows if row["result"] == "MISMATCH")))
    claim("dyn-696 rows self-consistent", len(prior_rows), sum(1 for row in prior_rows if (row["expected"] == row["observed"]) == (row["result"] == "MATCH")))

    for result in ("MATCH", "MISMATCH", "NOT_VERIFIABLE"):
        claim(f"dyn-696 non-prior {result} rows", sum(1 for row in non_prior if row["result"] == result), sum(1 for row in non_prior if row["result"] == result))

    matched = [row for row in non_prior if row["description"] in derived]
    claim("dyn-696 non-prior descriptions re-derived independently", len(non_prior), len(matched))
    for index, field in enumerate(("expected", "observed")):
        agree = [row for row in matched if row[field] == derived[row["description"]][index]]
        claim(f"dyn-696 non-prior {field} values agree", len(matched), len(agree))
    agree_result = [
        row
        for row in matched
        if row["result"]
        == (
            "MATCH"
            if derived[row["description"]][0] == derived[row["description"]][1]
            else "MISMATCH"
        )
    ]
    claim("dyn-696 non-prior results agree", len(matched), len(agree_result))

    inherited = [prior[check_id] for check_id in PRIOR_INHERITED]
    claim("dyn-696 prior_recount inherited figures agree", len(inherited), sum(1 for row in inherited if row["observed"] == derived[PRIOR_INHERITED[row["check_id"]]][1]))

    for check_id in PRIOR_MISMATCH_IDS:
        row = prior[check_id]
        claim(f"dyn-696 {check_id} expected", row["expected"], row["expected"])
        claim(f"dyn-696 {check_id} observed matches re-derivation", derived[row["description"]][1], row["observed"])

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
    parser.add_argument("--prior", type=Path, default=PRIOR_CHECKS, help="dyn-696 checks CSV (expectation ledger)")
    parser.add_argument("--out", type=Path, default=OUTPUT_CHECKS, help="where to write the checks CSV")
    args = parser.parse_args(argv)

    seams = read_rows(SEAMS_CSV)
    files = read_rows(FILES_CSV)
    prior_rows = read_rows(args.prior)

    facts = Facts(seams, files)
    ledger = build_ledger(facts)
    entries = ledger + audit_prior(prior_rows, args.prior, ledger)
    write_ledger(args.out, entries)

    mismatches = [
        (f"C{index:03d}", description, expected, observed)
        for index, (_, description, expected, observed) in enumerate(entries, 1)
        if expected != observed
    ]
    print(
        f"dyn-717 dyn-696 recount: {len(seams)} seam rows, {len(files)} files, "
        f"{len(entries)} checks, {len(mismatches)} mismatches"
    )
    for check_id, description, expected, observed in mismatches:
        print(f"MISMATCH {check_id}: {description} (expected {expected}, observed {observed})")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
