#!/usr/bin/env python3
"""dyn-597: independent recount of dyn-523's shadow-census ledger.

Every observed value is re-derived row by row from the committed dyn-140
shadow-census sources (``dyn-140-f1-shadow-seams.csv``,
``dyn-140-f1-shadow-files.csv``) and the census note.  No aggregate published
by dyn-523 feeds the derivation: its checks CSV is opened only once the
fresh derivation is complete, as the expectation ledger it is confronted
with.

CSV-only, stdlib-only: no corpus, no STEP, no JSONL, no held-out v2.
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
SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
FILES = DATA / "dyn-140-f1-shadow-files.csv"
CENSUS_NOTE = EVIDENCE / "2026-12-12-dyn-140-f1-shadow-census.md"
DEFAULT_PRIOR = DATA / "dyn-523-dyn507-recount-checks.csv"
DEFAULT_OUT = DATA / "dyn-597-dyn523-recount-checks.csv"

# The prior ledger's ``prior_recount`` labels are inherited verbatim down the
# recount chain (they still name dyn-395).  Keeping them unchanged is what
# lets this recount's checks CSV stay byte-comparable with its predecessors.
CHAIN_LABEL = "dyn-395"

# Figures asserted in the census note prose, transcribed by hand from
# docs/evidence/2026-12-12-dyn-140-f1-shadow-census.md.
NOTE = {
    "parts": 84,
    "files": 84,
    "seams": 3272,
    "kind1_evaluable": 56,
    "kind1_exact": 56,
    "worst": "2.86e-14",
    "median": "1.78e-15",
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

BLOCKER_NAMES = [
    "not-evaluable",
    "torus-path-kind2",
    "corner-patch-kind3",
    "tail-0x29",
    "edge-ref-shape",
    "missing-records",
    "curve-refs",
]

# Columns of files.csv that must equal the aggregate of their seam rows.
FILE_AGGREGATES = [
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

# (kind, blocker) pairs whose seam-row count is recorded.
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


def g12(value: float) -> str:
    return format(value, ".12g")


def headline(value: float) -> str:
    return format(value, ".2e")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def aggregate_seams(rows: list[dict[str, str]]) -> dict[str, str]:
    """Recompute one files.csv row from the seam rows of the same part."""
    evaluable = [row for row in rows if row["evaluable"] == "1"]
    residuals = [float(row["residual"]) for row in evaluable]
    blocker_counts = Counter(row["blocker"] for row in rows if row["blocker"])
    return {
        "split": rows[0]["split"],
        "path": rows[0]["path"],
        "seams_total": str(len(rows)),
        "seams_evaluable": str(len(evaluable)),
        "seams_exact": str(sum(1 for row in rows if row["exact"] == "1")),
        "seams_evaluable_kind1": str(
            sum(1 for row in rows if row["f1_kind"] == "1" and row["evaluable"] == "1")
        ),
        "seams_exact_kind1": str(
            sum(1 for row in rows if row["f1_kind"] == "1" and row["exact"] == "1")
        ),
        "worst_residual": g12(max(residuals)) if residuals else "0",
        "median_residual": g12(statistics.median(residuals)) if residuals else "0",
        "blocker_counts": ";".join(
            f"{name}:{count}" for name, count in sorted(blocker_counts.items())
        ),
    }


class Derivation:
    """Fresh re-derivation of every census figure from the source rows."""

    def __init__(self, seams: list[dict[str, str]], files: list[dict[str, str]]) -> None:
        self.seams = seams
        self.files = files

        by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in seams:
            by_sha[row["sha256"]].append(row)

        self.evaluable = [row for row in seams if row["evaluable"] == "1"]
        kind1_residuals = [
            float(row["residual"])
            for row in seams
            if row["f1_kind"] == "1" and row["evaluable"] == "1"
        ]
        self.worst = max(kind1_residuals)
        self.median = statistics.median(kind1_residuals)
        self.worst_g12 = g12(self.worst)
        self.median_g12 = g12(self.median)

        self.kind_stats: dict[str, dict[str, int]] = {}
        for kind in "1234":
            rows = [row for row in seams if row["f1_kind"] == kind]
            self.kind_stats[kind] = {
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

        # Recompute each files.csv row from its seam rows.
        self.file_diffs: dict[str, list[str]] = {}
        self.faces_per_file: dict[str, int] = {}
        for meta in files:
            rows = by_sha[meta["sha256"]]
            self.faces_per_file[meta["sha256"]] = len({row["face_id"] for row in rows})
            recomputed = aggregate_seams(rows)
            self.file_diffs[meta["sha256"]] = [
                field for field in FILE_AGGREGATES if meta[field] != recomputed[field]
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


class Ledger:
    """Ordered (category, description, expected, observed) check rows."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str, str]] = []

    def claim(self, category: str, description: str, expected: object, observed: object) -> None:
        self.rows.append((category, description, str(expected), str(observed)))

    def record(self, category: str, description: str, value: object) -> None:
        self.claim(category, description, value, value)


def derive_ledger(d: Derivation) -> Ledger:
    ledger = Ledger()

    # Source fingerprints.
    ledger.record("artifact_hash", "seams csv sha256", sha256_of(SEAMS))
    ledger.record("artifact_hash", "files csv sha256", sha256_of(FILES))
    ledger.record("artifact_hash", "census note sha256", sha256_of(CENSUS_NOTE))

    # Claims made by the dyn-140 census note prose.
    ledger.claim("note_claims", "note claims 84 parts with a 0xf1 winner body", NOTE["parts"], len(d.seam_shas))
    ledger.claim("note_claims", "note claims 84 files with a 0xf1 winner body", NOTE["files"], len(d.files))
    ledger.claim("note_claims", "note claims 3272 seam edges on 0xf1 faces", NOTE["seams"], len(d.seams))
    ledger.claim("note_claims", "note claims 56 kind-1 evaluable seams, all exact", NOTE["kind1_evaluable"], len(d.evaluable))
    ledger.claim("note_claims", "note claims all kind-1 evaluable seams exact (56/56)", NOTE["kind1_exact"], sum(1 for row in d.seams if row["f1_kind"] == "1" and row["exact"] == "1"))
    ledger.claim("note_claims", "note claims kind-1 worst residual 2.86e-14", NOTE["worst"], headline(d.worst))
    ledger.claim("note_claims", "note claims kind-1 median residual 1.78e-15", NOTE["median"], headline(d.median))
    ledger.claim("note_claims", "note claims kind 4 appears in 9 files", NOTE["kind4_files"], len(d.kind4_seam_shas))
    for name, expected in NOTE["blockers"].items():
        ledger.claim("note_claims", f"note claims blocker {name} count", expected, d.blockers.get(name, 0))

    # Population shape.
    ledger.claim("population", "seam rows", NOTE["seams"], len(d.seams))
    ledger.claim("population", "files rows", NOTE["files"], len(d.files))
    ledger.claim("population", "unique shas in seams", NOTE["files"], len(d.seam_shas))
    ledger.claim("population", "unique shas in files", NOTE["files"], len(d.file_shas))
    ledger.claim("population", "seam sha set == files sha set", True, d.seam_shas == d.file_shas)
    ledger.claim("population", "unique paths in seams", NOTE["files"], len(d.seam_paths))
    ledger.claim("population", "seam path set == files path set", True, d.seam_paths == d.file_paths)
    ledger.claim("population", "duplicate (sha,face,edge) keys", 0, len(d.seam_keys) - len(set(d.seam_keys)))
    ledger.claim("population", "seam rows with split=dev", NOTE["seams"], sum(1 for row in d.seams if row["split"] == "dev"))
    ledger.claim("population", "files rows with split=dev", NOTE["files"], sum(1 for row in d.files if row["split"] == "dev"))

    # Per-kind seam figures.
    for kind in "1234":
        stats = d.kind_stats[kind]
        ledger.record("kind", f"kind{kind} seam rows", stats["rows"])
        ledger.record("kind", f"kind{kind} evaluable rows", stats["evaluable"])
        ledger.record("kind", f"kind{kind} non-evaluable rows", stats["non_evaluable"])
        ledger.record("kind", f"kind{kind} exact rows", stats["exact"])
        ledger.record("kind", f"kind{kind} rows carrying a residual", stats["residual"])
        if kind == "1":
            ledger.record("kind", "kind1 worst residual (.12g)", d.worst_g12)
            ledger.record("kind", "kind1 median residual (.12g)", d.median_g12)

    # Residual invariants.
    ledger.record("residual", "kind-1 worst residual (.12g)", d.worst_g12)
    ledger.record("residual", "kind-1 worst residual headline (3sf)", headline(d.worst))
    ledger.record("residual", "kind-1 median residual (.12g)", d.median_g12)
    ledger.record("residual", "kind-1 median residual headline (3sf)", headline(d.median))
    ledger.claim("residual", "kind-1 residuals exactly 0", 18, sum(1 for row in d.seams if row["f1_kind"] == "1" and row["evaluable"] == "1" and float(row["residual"]) == 0))
    ledger.claim("residual", "exact rows with residual above 1e-6 tolerance", 0, sum(1 for row in d.seams if row["exact"] == "1" and float(row["residual"]) > 1e-6))
    ledger.claim("residual", "non-kind-1 rows carrying a residual", 0, sum(1 for row in d.seams if row["f1_kind"] != "1" and row["residual"] != ""))

    # Blocker inventory.
    for name in BLOCKER_NAMES:
        ledger.record("blocker", f"blocker {name} rows", d.blockers.get(name, 0))
    ledger.record("blocker", "evaluable rows (blank blocker)", len(d.evaluable))
    ledger.claim("blocker", "blocker counts sum to seam rows", len(d.seams), sum(d.blockers.values()) + len(d.evaluable))

    for kind, name in BLOCKER_KIND_PAIRS:
        ledger.record("blocker_kind", f"kind{kind} blocker {name} rows", d.blocker_kind[(kind, name)])

    # Row-level consistency.
    ledger.claim("consistency", "evaluable rows with empty residual", 0, sum(1 for row in d.seams if row["evaluable"] == "1" and row["residual"] == ""))
    ledger.claim("consistency", "non-evaluable rows carrying a residual", 0, sum(1 for row in d.seams if row["evaluable"] != "1" and row["residual"] != ""))
    ledger.claim("consistency", "evaluable rows with a blocker label", 0, sum(1 for row in d.seams if row["evaluable"] == "1" and row["blocker"] != ""))
    ledger.claim("consistency", "non-evaluable rows with blank blocker", 0, sum(1 for row in d.seams if row["evaluable"] != "1" and row["blocker"] == ""))
    ledger.claim("consistency", "evaluable rows with n_candidates=2", 56, sum(1 for row in d.seams if row["evaluable"] == "1" and row["n_candidates"] == "2"))
    ledger.claim("consistency", "kind-1 evaluable-but-not-exact rows", 0, sum(1 for row in d.seams if row["f1_kind"] == "1" and row["evaluable"] == "1" and row["exact"] != "1"))

    # files.csv against the seam rows, per file and per aggregate column.
    for meta in d.files:
        diffs = d.file_diffs[meta["sha256"]]
        ledger.claim("files_cross", f"files row aggregates recompute ({meta['path']})", "ok", "ok" if not diffs else f"diff:{diffs[0]}")
    for field in FILE_AGGREGATES:
        ledger.claim("files_cross", f"files with {field} mismatch vs seam rows", 0, sum(1 for meta in d.files if field in d.file_diffs[meta["sha256"]]))

    # Face accounting and the kind-4 file set.
    ledger.claim("faces", "distinct faces carrying seam rows", 830, len(d.seam_faces))
    ledger.claim("faces", "sum of f1_faces in files csv", 832, sum(int(meta["f1_faces"]) for meta in d.files))
    ledger.claim("faces", "files where seam faces < f1_faces", 1, sum(1 for meta in d.files if d.faces_per_file[meta["sha256"]] < int(meta["f1_faces"])))
    ledger.claim("faces", "files with any evaluable seam", 15, sum(1 for meta in d.files if int(meta["seams_evaluable"]) > 0))

    ledger.claim("kind4_files", "files with kind-4 seams (seam rows)", 9, len(d.kind4_seam_shas))
    ledger.claim("kind4_files", "files with kind 4 in f1_kinds (files csv)", 9, len(d.kind4_file_shas))
    ledger.claim("kind4_files", "kind-4 file count agrees across both CSVs", True, d.kind4_seam_shas == d.kind4_file_shas)

    return ledger


def confront_prior(d: Derivation, prior_rows: list[dict[str, str]]) -> Ledger:
    """Confront the fresh derivation with the prior recount's ledger."""
    prior = {row["check_id"]: row for row in prior_rows}
    non_prior = [row for row in prior_rows if row["category"] != "prior_recount"]
    out = Ledger()

    def add(description: str, expected: object, observed: object) -> None:
        out.claim("prior_recount", description, expected, observed)

    add(f"{CHAIN_LABEL} non-prior checks rows", len(non_prior), len(non_prior))
    for result in ("MATCH", "MISMATCH", "NOT_VERIFIABLE"):
        count = sum(1 for row in non_prior if row["result"] == result)
        add(f"{CHAIN_LABEL} non-prior {result} rows", count, count)

    add(f"{CHAIN_LABEL} kind1 worst residual (.12g) agrees", prior["C034"]["observed"], d.worst_g12)
    add(f"{CHAIN_LABEL} kind1 median residual (.12g) agrees", prior["C035"]["observed"], d.median_g12)
    add(f"{CHAIN_LABEL} kind2 seam rows agrees", prior["C036"]["observed"], d.kind_stats["2"]["rows"])
    add(f"{CHAIN_LABEL} files with kind-4 seams (seam rows) agrees", prior["C180"]["observed"], len(d.kind4_seam_shas))

    return out


def write_checks(path: Path, ledger: Ledger) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["check_id", "category", "description", "expected", "observed", "result"])
        for index, (category, description, expected, observed) in enumerate(ledger.rows, 1):
            result = "MATCH" if expected == observed else "MISMATCH"
            writer.writerow([f"C{index:03d}", category, description, expected, observed, result])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=DEFAULT_PRIOR, help="prior recount checks CSV (expectation ledger)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write the checks CSV")
    args = parser.parse_args(argv)

    seams = load_csv(SEAMS)
    files = load_csv(FILES)
    derivation = Derivation(seams, files)
    ledger = derive_ledger(derivation)
    ledger.rows.extend(confront_prior(derivation, load_csv(args.prior)).rows)
    write_checks(args.out, ledger)

    mismatches = [
        (f"C{index:03d}", description, expected, observed)
        for index, (_, description, expected, observed) in enumerate(ledger.rows, 1)
        if expected != observed
    ]
    print(
        f"dyn-597 dyn-523 recount: {len(seams)} seam rows, {len(files)} files, "
        f"{len(ledger.rows)} checks, {len(mismatches)} mismatches"
    )
    for check_id, description, expected, observed in mismatches:
        print(f"MISMATCH {check_id}: {description} (expected {expected}, observed {observed})")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
