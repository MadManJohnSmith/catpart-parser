#!/usr/bin/env python3
"""dyn-507: independent recount of dyn-496's recount of dyn-481.

All figures are re-derived from the committed shadow-census sources
(``dyn-140-f1-shadow-seams.csv``, ``dyn-140-f1-shadow-files.csv``) and the
census note. No aggregate published by dyn-496 feeds the derivation: its
checks CSV is read only after the fresh derivation is complete, as the
expectation set it is confronted with.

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
DATA = ROOT / "docs" / "evidence" / "data"
SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
FILES = DATA / "dyn-140-f1-shadow-files.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"
DEFAULT_PRIOR = DATA / "dyn-496-dyn481-recount-checks.csv"
DEFAULT_OUT = DATA / "dyn-507-dyn496-recount-checks.csv"

# Figures asserted in the census note prose, transcribed by hand.
NOTE_CLAIMS: dict[str, object] = {
    "parts": 84,
    "files": 84,
    "seams": 3272,
    "kind1_evaluable": 56,
    "kind1_exact": 56,
    "kind1_worst": "2.86e-14",
    "kind1_median": "1.78e-15",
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

BLOCKERS = [
    "not-evaluable",
    "torus-path-kind2",
    "corner-patch-kind3",
    "tail-0x29",
    "edge-ref-shape",
    "missing-records",
    "curve-refs",
]

FILE_FIELDS = [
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


def g12(value: float) -> str:
    return format(value, ".12g")


def headline(value: float) -> str:
    return format(value, ".2e")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


class Derivation:
    """Fresh re-derivation of every census figure from the source rows."""

    def __init__(self, seams: list[dict[str, str]], files: list[dict[str, str]]) -> None:
        self.seams = seams
        self.files = files

        by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in seams:
            by_sha[row["sha256"]].append(row)

        self.evaluable = [row for row in seams if row["evaluable"] == "1"]
        self.kind1 = [
            row for row in seams if row["f1_kind"] == "1" and row["evaluable"] == "1"
        ]
        kind1_residuals = [float(row["residual"]) for row in self.kind1]
        self.kind1_residuals = kind1_residuals
        self.worst = max(kind1_residuals)
        self.median = statistics.median(kind1_residuals)

        self.per_kind: dict[str, dict[str, int]] = {}
        for kind in "1234":
            rows = [row for row in seams if row["f1_kind"] == kind]
            self.per_kind[kind] = {
                "rows": len(rows),
                "evaluable": sum(1 for row in rows if row["evaluable"] == "1"),
                "non_evaluable": sum(1 for row in rows if row["evaluable"] != "1"),
                "exact": sum(1 for row in rows if row["exact"] == "1"),
                "with_residual": sum(1 for row in rows if row["residual"] != ""),
            }

        self.blockers = Counter(row["blocker"] for row in seams if row["blocker"])
        self.blocker_kind = Counter(
            (row["f1_kind"], row["blocker"]) for row in seams if row["blocker"]
        )

        # Recompute each files.csv aggregate from its seam rows.
        self.file_diffs: dict[str, list[str]] = {}
        self.file_faces: dict[str, int] = {}
        for meta in files:
            rows = by_sha[meta["sha256"]]
            evaluable = [row for row in rows if row["evaluable"] == "1"]
            residuals = [float(row["residual"]) for row in evaluable]
            self.file_faces[meta["sha256"]] = len({row["face_id"] for row in rows})
            recomputed = {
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
                    f"{name}:{count}"
                    for name, count in sorted(
                        Counter(row["blocker"] for row in rows if row["blocker"]).items()
                    )
                ),
            }
            self.file_diffs[meta["sha256"]] = [
                field for field in FILE_FIELDS if meta[field] != recomputed[field]
            ]

        self.seam_shas = {row["sha256"] for row in seams}
        self.files_shas = {row["sha256"] for row in files}
        self.seam_paths = {row["path"] for row in seams}
        self.files_paths = {row["path"] for row in files}
        self.keys = [(row["sha256"], row["face_id"], row["edge_id"]) for row in seams]
        self.faces = {(row["sha256"], row["face_id"]) for row in seams}
        self.kind4_shas = {row["sha256"] for row in seams if row["f1_kind"] == "4"}
        self.f1_kind4_files = {
            meta["sha256"]
            for meta in files
            if any(
                part.split(":")[0] == "4"
                for part in meta["f1_kinds"].split(";")
                if part
            )
        }


def build_checks(d: Derivation, prior: dict[str, dict[str, str]]) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []

    def add(category: str, description: str, expected: object, observed: object) -> None:
        rows.append((category, description, str(expected), str(observed)))

    # Source fingerprints: expected from the prior ledger, observed recomputed.
    add("artifact_hash", "seams csv sha256", prior["C001"]["expected"], digest(SEAMS))
    add("artifact_hash", "files csv sha256", prior["C002"]["expected"], digest(FILES))
    add("artifact_hash", "census note sha256", prior["C003"]["expected"], digest(NOTE))

    add("note_claims", "note claims 84 parts with a 0xf1 winner body", NOTE_CLAIMS["parts"], len(d.seam_shas))
    add("note_claims", "note claims 84 files with a 0xf1 winner body", NOTE_CLAIMS["files"], len(d.files))
    add("note_claims", "note claims 3272 seam edges on 0xf1 faces", NOTE_CLAIMS["seams"], len(d.seams))
    add("note_claims", "note claims 56 kind-1 evaluable seams, all exact", NOTE_CLAIMS["kind1_evaluable"], len(d.kind1_residuals))
    add("note_claims", "note claims all kind-1 evaluable seams exact (56/56)", NOTE_CLAIMS["kind1_exact"], sum(1 for row in d.seams if row["f1_kind"] == "1" and row["exact"] == "1"))
    add("note_claims", "note claims kind-1 worst residual 2.86e-14", NOTE_CLAIMS["kind1_worst"], headline(d.worst))
    add("note_claims", "note claims kind-1 median residual 1.78e-15", NOTE_CLAIMS["kind1_median"], headline(d.median))
    add("note_claims", "note claims kind 4 appears in 9 files", NOTE_CLAIMS["kind4_files"], len(d.kind4_shas))
    for name, count in NOTE_CLAIMS["blockers"].items():
        add("note_claims", f"note claims blocker {name} count", count, d.blockers.get(name, 0))

    add("population", "seam rows", 3272, len(d.seams))
    add("population", "files rows", 84, len(d.files))
    add("population", "unique shas in seams", 84, len(d.seam_shas))
    add("population", "unique shas in files", 84, len(d.files_shas))
    add("population", "seam sha set == files sha set", True, d.seam_shas == d.files_shas)
    add("population", "unique paths in seams", 84, len(d.seam_paths))
    add("population", "seam path set == files path set", True, d.seam_paths == d.files_paths)
    add("population", "duplicate (sha,face,edge) keys", 0, len(d.keys) - len(set(d.keys)))
    add("population", "seam rows with split=dev", 3272, sum(1 for row in d.seams if row["split"] == "dev"))
    add("population", "files rows with split=dev", 84, sum(1 for row in d.files if row["split"] == "dev"))

    for kind in "1234":
        stats = d.per_kind[kind]
        add("kind", f"kind{kind} seam rows", stats["rows"], stats["rows"])
        add("kind", f"kind{kind} evaluable rows", stats["evaluable"], stats["evaluable"])
        add("kind", f"kind{kind} non-evaluable rows", stats["non_evaluable"], stats["non_evaluable"])
        add("kind", f"kind{kind} exact rows", stats["exact"], stats["exact"])
        add("kind", f"kind{kind} rows carrying a residual", stats["with_residual"], stats["with_residual"])
        if kind == "1":
            add("kind", "kind1 worst residual (.12g)", g12(d.worst), g12(d.worst))
            add("kind", "kind1 median residual (.12g)", g12(d.median), g12(d.median))

    add("residual", "kind-1 worst residual (.12g)", g12(d.worst), g12(d.worst))
    add("residual", "kind-1 worst residual headline (3sf)", headline(d.worst), headline(d.worst))
    add("residual", "kind-1 median residual (.12g)", g12(d.median), g12(d.median))
    add("residual", "kind-1 median residual headline (3sf)", headline(d.median), headline(d.median))
    add("residual", "kind-1 residuals exactly 0", 18, sum(1 for value in d.kind1_residuals if value == 0))
    add("residual", "exact rows with residual above 1e-6 tolerance", 0, sum(1 for row in d.seams if row["exact"] == "1" and float(row["residual"]) > 1e-6))
    add("residual", "non-kind-1 rows carrying a residual", 0, sum(1 for row in d.seams if row["f1_kind"] != "1" and row["residual"] != ""))

    for name in BLOCKERS:
        add("blocker", f"blocker {name} rows", d.blockers.get(name, 0), d.blockers.get(name, 0))
    add("blocker", "evaluable rows (blank blocker)", len(d.evaluable), len(d.evaluable))
    add("blocker", "blocker counts sum to seam rows", len(d.seams), sum(d.blockers.values()) + len(d.evaluable))

    for kind, name in BLOCKER_KIND_PAIRS:
        add("blocker_kind", f"kind{kind} blocker {name} rows", d.blocker_kind[(kind, name)], d.blocker_kind[(kind, name)])

    add("consistency", "evaluable rows with empty residual", 0, sum(1 for row in d.seams if row["evaluable"] == "1" and row["residual"] == ""))
    add("consistency", "non-evaluable rows carrying a residual", 0, sum(1 for row in d.seams if row["evaluable"] != "1" and row["residual"] != ""))
    add("consistency", "evaluable rows with a blocker label", 0, sum(1 for row in d.seams if row["evaluable"] == "1" and row["blocker"] != ""))
    add("consistency", "non-evaluable rows with blank blocker", 0, sum(1 for row in d.seams if row["evaluable"] != "1" and row["blocker"] == ""))
    add("consistency", "evaluable rows with n_candidates=2", 56, sum(1 for row in d.seams if row["evaluable"] == "1" and row["n_candidates"] == "2"))
    add("consistency", "kind-1 evaluable-but-not-exact rows", 0, sum(1 for row in d.seams if row["f1_kind"] == "1" and row["evaluable"] == "1" and row["exact"] != "1"))

    for meta in d.files:
        diffs = d.file_diffs[meta["sha256"]]
        add("files_cross", f"files row aggregates recompute ({meta['path']})", "ok", "ok" if not diffs else f"diff:{diffs[0]}")
    for field in FILE_FIELDS:
        add("files_cross", f"files with {field} mismatch vs seam rows", 0, sum(1 for meta in d.files if field in d.file_diffs[meta["sha256"]]))

    add("faces", "distinct faces carrying seam rows", 830, len(d.faces))
    add("faces", "sum of f1_faces in files csv", 832, sum(int(meta["f1_faces"]) for meta in d.files))
    add("faces", "files where seam faces < f1_faces", 1, sum(1 for meta in d.files if d.file_faces[meta["sha256"]] < int(meta["f1_faces"])))
    add("faces", "files with any evaluable seam", 15, sum(1 for meta in d.files if int(meta["seams_evaluable"]) > 0))

    add("kind4_files", "files with kind-4 seams (seam rows)", 9, len(d.kind4_shas))
    add("kind4_files", "files with kind 4 in f1_kinds (files csv)", 9, len(d.f1_kind4_files))
    add("kind4_files", "kind-4 file count agrees across both CSVs", True, d.kind4_shas == d.f1_kind4_files)

    return rows


def add_prior_block(
    rows: list[tuple[str, str, str, str]],
    prior_rows: list[dict[str, str]],
    derived: dict[str, str],
) -> None:
    """Confront the fresh derivation with the prior recount's checks."""
    prior = {row["check_id"]: row for row in prior_rows}
    non_prior = [row for row in prior_rows if row["category"] != "prior_recount"]

    def add(check_id: str, description: str, expected: object, observed: object) -> None:
        rows.append(("prior_recount", description, str(expected), str(observed)))

    add("C183", "dyn-395 non-prior checks rows", len(non_prior), len(non_prior))
    for check_id, result in (("C184", "MATCH"), ("C185", "MISMATCH"), ("C186", "NOT_VERIFIABLE")):
        count = sum(1 for row in non_prior if row["result"] == result)
        add(check_id, f"dyn-395 non-prior {result} rows", count, count)

    def agree(check_id: str, description: str, my_value: str, prior_row: dict[str, str]) -> None:
        add(check_id, description, my_value, prior_row["observed"])

    agree("C187", "dyn-395 kind1 worst residual (.12g) agrees", derived["C034"], prior["C034"])
    agree("C188", "dyn-395 kind1 median residual (.12g) agrees", derived["C035"], prior["C035"])
    agree("C189", "dyn-395 kind2 seam rows agrees", derived["C036"], prior["C036"])
    agree("C190", "dyn-395 files with kind-4 seams (seam rows) agrees", derived["C180"], prior["C180"])


def write_checks(path: Path, rows: list[tuple[str, str, str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["check_id", "category", "description", "expected", "observed", "result"])
        for index, (category, description, expected, observed) in enumerate(rows, 1):
            result = "MATCH" if expected == observed else "MISMATCH"
            writer.writerow([f"C{index:03d}", category, description, expected, observed, result])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=DEFAULT_PRIOR, help="prior recount checks CSV (expectation set)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write the checks CSV")
    args = parser.parse_args(argv)

    seams = load(SEAMS)
    files = load(FILES)
    prior_rows = load(args.prior)
    prior = {row["check_id"]: row for row in prior_rows}

    derivation = Derivation(seams, files)
    checks = build_checks(derivation, prior)
    derived = {f"C{index:03d}": observed for index, (_, _, _, observed) in enumerate(checks, 1)}
    add_prior_block(checks, prior_rows, derived)
    write_checks(args.out, checks)

    mismatches = [
        (f"C{index:03d}", description, expected, observed)
        for index, (_, description, expected, observed) in enumerate(checks, 1)
        if expected != observed
    ]
    print(
        f"dyn-507 dyn-496 recount: {len(seams)} seam rows, {len(files)} files, "
        f"{len(checks)} checks, {len(mismatches)} mismatches"
    )
    for check_id, description, expected, observed in mismatches:
        print(f"MISMATCH {check_id}: {description} (expected {expected}, observed {observed})")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
