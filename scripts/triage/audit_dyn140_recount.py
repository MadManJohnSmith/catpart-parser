#!/usr/bin/env python3
"""Independent recount audit of the dyn-140 0xf1 shadow census."""

from __future__ import annotations

import argparse
import csv
import hashlib
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
FILES = DATA / "dyn-140-f1-shadow-files.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"

SEAMS_SHA256 = "7655495b70aad938af2e1ab7cdd7dd38a9372c39a35ea95b6a4feaf93a0a2448"
FILES_SHA256 = "0f5f05c69b8fcbdd5df92464533c7c7ae297deb51ff21acfff7de4b3ae23fea5"
NOTE_SHA256 = "b7a31b63c66195fe405dd360d899737ff5565a172882dceddccec938890398c5"

KINDS = ["1", "2", "3", "4"]
BLOCKERS = [
    "",
    "not-evaluable",
    "torus-path-kind2",
    "corner-patch-kind3",
    "tail-0x29",
    "edge-ref-shape",
    "missing-records",
    "curve-refs",
]
TOL = 1e-6


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def parse_kind_faces(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for part in text.split(";"):
        if part:
            kind, count = part.split(":")
            out[kind] = int(count)
    return out


def fmt12(value: float) -> str:
    return f"{value:.12g}"


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        self.checks.append(
            {
                "check_id": "C%03d" % self.n,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "check_id",
                    "category",
                    "description",
                    "expected",
                    "observed",
                    "result",
                ],
            )
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seams", type=Path, default=SEAMS)
    parser.add_argument("--files", type=Path, default=FILES)
    parser.add_argument("--note", type=Path, default=NOTE)
    parser.add_argument(
        "--out", type=Path, default=DATA / "dyn-182-dyn140-recount-checks.csv"
    )
    args = parser.parse_args()

    audit = Audit()

    _hs, seams = read_csv(args.seams)
    _hf, files = read_csv(args.files)

    # file hashes (pinned to the committed dyn-140 artifacts)
    audit.add(
        "file_hash",
        "dyn-140 seams csv sha256",
        SEAMS_SHA256,
        hashlib.sha256(args.seams.read_bytes()).hexdigest(),
    )
    audit.add(
        "file_hash",
        "dyn-140 files csv sha256",
        FILES_SHA256,
        hashlib.sha256(args.files.read_bytes()).hexdigest(),
    )
    audit.add(
        "file_hash",
        "dyn-140 census note sha256",
        NOTE_SHA256,
        hashlib.sha256(args.note.read_bytes()).hexdigest(),
    )

    # population
    seam_shas = {r["sha256"] for r in seams}
    file_shas = {r["sha256"] for r in files}
    audit.add("population", "seam rows", 3272, len(seams))
    audit.add("population", "files rows", 84, len(files))
    audit.add("population", "unique shas in seams", 84, len(seam_shas))
    audit.add("population", "unique shas in files", 84, len(file_shas))
    audit.add("population", "seam sha set == files sha set", True, seam_shas == file_shas)
    audit.add("population", "unique paths in seams", 84, len({r["path"] for r in seams}))
    audit.add(
        "population",
        "seam path set == files path set",
        True,
        {r["path"] for r in seams} == {r["path"] for r in files},
    )
    keys = [(r["sha256"], r["face_id"], r["edge_id"]) for r in seams]
    audit.add("population", "duplicate (sha,face,edge) keys", 0, len(keys) - len(set(keys)))
    keys4 = [
        (r["sha256"], r["face_id"], r["surface_id"], r["edge_id"]) for r in seams
    ]
    audit.add(
        "population",
        "duplicate (sha,face,surface,edge) keys",
        0,
        len(keys4) - len(set(keys4)),
    )
    audit.add(
        "population", "seam rows with split=dev", 3272,
        sum(1 for r in seams if r["split"] == "dev"),
    )
    audit.add(
        "population", "seam rows with split != dev", 0,
        sum(1 for r in seams if r["split"] != "dev"),
    )
    audit.add(
        "population", "files rows with split=dev", 84,
        sum(1 for r in files if r["split"] == "dev"),
    )

    # per-kind totals derived from seam rows only
    kind_counts = Counter(r["f1_kind"] for r in seams)
    expected_kinds = {"1": 2042, "2": 652, "3": 321, "4": 257}
    for kind in KINDS:
        audit.add("kind", f"kind{kind} seam rows", expected_kinds[kind], kind_counts.get(kind, 0))
    audit.add("kind", "kind counts sum to seam rows", len(seams), sum(kind_counts.values()))

    # evaluable / non-evaluable per kind
    expected_eval = {
        "1": (56, 1986),
        "2": (0, 652),
        "3": (0, 321),
        "4": (0, 257),
    }
    for kind in KINDS:
        ev, non = expected_eval[kind]
        audit.add(
            "evaluable",
            f"kind{kind} evaluable rows",
            ev,
            sum(1 for r in seams if r["f1_kind"] == kind and r["evaluable"] == "1"),
        )
        audit.add(
            "evaluable",
            f"kind{kind} non-evaluable rows",
            non,
            sum(1 for r in seams if r["f1_kind"] == kind and r["evaluable"] != "1"),
        )
    audit.add(
        "evaluable", "total evaluable rows", 56,
        sum(1 for r in seams if r["evaluable"] == "1"),
    )
    audit.add(
        "evaluable", "total non-evaluable rows", 3216,
        sum(1 for r in seams if r["evaluable"] != "1"),
    )

    # exact flags
    audit.add(
        "exact", "kind1 exact rows", 56,
        sum(1 for r in seams if r["f1_kind"] == "1" and r["exact"] == "1"),
    )
    audit.add(
        "exact", "kind1 evaluable-but-not-exact rows", 0,
        sum(
            1
            for r in seams
            if r["f1_kind"] == "1" and r["evaluable"] == "1" and r["exact"] != "1"
        ),
    )
    audit.add(
        "exact", "non-evaluable exact rows", 0,
        sum(1 for r in seams if r["evaluable"] != "1" and r["exact"] == "1"),
    )
    audit.add(
        "exact", "total exact rows", 56,
        sum(1 for r in seams if r["exact"] == "1"),
    )
    for kind in ("2", "3", "4"):
        audit.add(
            "exact", f"kind{kind} exact rows", 0,
            sum(1 for r in seams if r["f1_kind"] == kind and r["exact"] == "1"),
        )

    # residuals per kind (from seam rows only; kinds 2/3/4 carry none)
    residuals_by_kind: dict[str, list[float]] = {
        kind: [
            float(r["residual"])
            for r in seams
            if r["f1_kind"] == kind and r["residual"] != ""
        ]
        for kind in KINDS
    }
    expected_nres = {"1": 56, "2": 0, "3": 0, "4": 0}
    for kind in KINDS:
        audit.add(
            "residual",
            f"kind{kind} rows with residual",
            expected_nres[kind],
            len(residuals_by_kind[kind]),
        )
    k1 = residuals_by_kind["1"]
    audit.add(
        "residual", "kind1 worst residual (.12g)", "2.86428933844e-14",
        fmt12(max(k1)) if k1 else "",
    )
    audit.add(
        "residual", "kind1 worst residual headline (3sf)", "2.86e-14",
        "%.3g" % max(k1) if k1 else "",
    )
    audit.add(
        "residual", "kind1 median residual (.12g)", "1.7763568394e-15",
        fmt12(statistics.median(k1)) if k1 else "",
    )
    audit.add(
        "residual", "kind1 median residual headline (3sf)", "1.78e-15",
        "%.3g" % statistics.median(k1) if k1 else "",
    )
    audit.add(
        "residual", "kind1 rows with residual == 0", 18,
        sum(1 for v in k1 if v == 0.0),
    )
    audit.add(
        "residual", "exact rows with residual > 1e-6 tol", 0,
        sum(
            1
            for r in seams
            if r["exact"] == "1" and r["residual"] != "" and float(r["residual"]) > TOL
        ),
    )

    # residual / blocker / candidate consistency with the evaluable flag
    audit.add(
        "consistency", "evaluable rows with empty residual", 0,
        sum(1 for r in seams if r["evaluable"] == "1" and r["residual"] == ""),
    )
    audit.add(
        "consistency", "non-evaluable rows with residual", 0,
        sum(1 for r in seams if r["evaluable"] != "1" and r["residual"] != ""),
    )
    audit.add(
        "consistency", "evaluable rows with non-empty blocker", 0,
        sum(1 for r in seams if r["evaluable"] == "1" and r["blocker"] != ""),
    )
    audit.add(
        "consistency", "non-evaluable rows with empty blocker", 0,
        sum(1 for r in seams if r["evaluable"] != "1" and r["blocker"] == ""),
    )
    audit.add(
        "consistency", "evaluable rows with n_candidates=2", 56,
        sum(1 for r in seams if r["evaluable"] == "1" and r["n_candidates"] == "2"),
    )

    # blockers: totals, then the per-kind matrix
    blocker_counts = Counter(r["blocker"] for r in seams)
    expected_blockers = {
        "": 56,
        "not-evaluable": 2009,
        "torus-path-kind2": 652,
        "corner-patch-kind3": 321,
        "tail-0x29": 210,
        "edge-ref-shape": 16,
        "missing-records": 7,
        "curve-refs": 1,
    }
    for name in BLOCKERS:
        label = name if name else "(blank/evaluable)"
        audit.add(
            "blocker", f"blocker {label} rows", expected_blockers[name],
            blocker_counts.get(name, 0),
        )
    audit.add(
        "blocker", "blocker counts sum to seam rows", len(seams),
        sum(blocker_counts.values()),
    )
    expected_matrix = {
        ("1", "not-evaluable"): 1804,
        ("1", "tail-0x29"): 182,
        ("1", ""): 56,
        ("2", "torus-path-kind2"): 652,
        ("3", "corner-patch-kind3"): 321,
        ("4", "not-evaluable"): 205,
        ("4", "tail-0x29"): 28,
        ("4", "edge-ref-shape"): 16,
        ("4", "missing-records"): 7,
        ("4", "curve-refs"): 1,
    }
    for (kind, blocker), expected in expected_matrix.items():
        label = blocker if blocker else "(blank/evaluable)"
        audit.add(
            "blocker_kind",
            f"kind{kind} blocker {label} rows",
            expected,
            sum(
                1
                for r in seams
                if r["f1_kind"] == kind and r["blocker"] == blocker
            ),
        )

    # kind-4 file presence: seams vs files.csv agree; the note prose says 14
    kind4_seam_files = len({r["sha256"] for r in seams if r["f1_kind"] == "4"})
    kind4_files_csv = sum(
        1 for r in files if "4" in parse_kind_faces(r["f1_kinds"])
    )
    audit.add(
        "kind4_files", "files with kind4 seams (seam rows)", 9, kind4_seam_files
    )
    audit.add(
        "kind4_files", "files with kind4 in f1_kinds (files csv)", 9, kind4_files_csv
    )
    audit.add(
        "kind4_files", "kind4 file count seams == files csv", True,
        kind4_seam_files == kind4_files_csv,
    )
    audit.add(
        "kind4_files", "note prose: files where kind4 appears", 14, kind4_seam_files
    )

    # face coverage: seam rows span distinct faces; files.csv counts f1 faces
    seam_faces = {(r["sha256"], r["face_id"], r["surface_id"]) for r in seams}
    audit.add("faces", "distinct faces in seam rows", 830, len(seam_faces))
    audit.add(
        "faces", "sum of f1_faces in files csv", 832,
        sum(int(r["f1_faces"]) for r in files),
    )
    by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in seams:
        by_sha[r["sha256"]].append(r)
    faces_short = sum(
        1
        for r in files
        if len({(g["face_id"], g["surface_id"]) for g in by_sha[r["sha256"]]})
        < int(r["f1_faces"])
    )
    audit.add(
        "faces", "files where distinct seam faces < f1_faces", 1, faces_short
    )
    audit.add(
        "faces", "files with any evaluable seam", 15,
        sum(1 for r in files if int(r["seams_evaluable"]) > 0),
    )

    # per-file cross-consistency: files.csv cells recomputed from seam rows
    mismatch_counts = Counter()
    for r in files:
        own = by_sha[r["sha256"]]
        own_res = [
            float(g["residual"])
            for g in own
            if g["residual"] != ""
        ]
        worst = fmt12(max(own_res)) if own_res else "0"
        median = fmt12(statistics.median(own_res)) if own_res else "0"
        bc = Counter(g["blocker"] for g in own if g["blocker"] != "")
        blocker_text = ";".join(f"{k}:{bc[k]}" for k in sorted(bc))
        comparisons = {
            "seams_total": str(len(own)) == r["seams_total"],
            "seams_evaluable": str(
                sum(1 for g in own if g["evaluable"] == "1")
            )
            == r["seams_evaluable"],
            "seams_exact": str(sum(1 for g in own if g["exact"] == "1"))
            == r["seams_exact"],
            "seams_evaluable_kind1": str(
                sum(
                    1
                    for g in own
                    if g["f1_kind"] == "1" and g["evaluable"] == "1"
                )
            )
            == r["seams_evaluable_kind1"],
            "seams_exact_kind1": str(
                sum(1 for g in own if g["f1_kind"] == "1" and g["exact"] == "1")
            )
            == r["seams_exact_kind1"],
            "worst_residual": worst == r["worst_residual"],
            "median_residual": median == r["median_residual"],
            "blocker_counts": blocker_text == r["blocker_counts"],
            "identity": (
                r["split"] == own[0]["split"] and r["path"] == own[0]["path"]
            )
            if own
            else False,
        }
        for field, ok in comparisons.items():
            if not ok:
                mismatch_counts[field] += 1
    for field in (
        "seams_total",
        "seams_evaluable",
        "seams_exact",
        "seams_evaluable_kind1",
        "seams_exact_kind1",
        "worst_residual",
        "median_residual",
        "blocker_counts",
        "identity",
    ):
        audit.add(
            "files_cross",
            f"files with {field} mismatch vs seam rows",
            0,
            mismatch_counts.get(field, 0),
        )

    audit.write(args.out)

    print(
        "dyn-140 recount audit: %d seams, %d files, %d checks, %d mismatches"
        % (len(seams), len(files), audit.n, len(audit.failures))
    )
    if audit.failures:
        for failure in audit.failures:
            print(
                "MISMATCH %s: %s (expected %s, observed %s)"
                % (
                    failure["check_id"],
                    failure["description"],
                    failure["expected"],
                    failure["observed"],
                )
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
