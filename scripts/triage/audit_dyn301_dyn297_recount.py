#!/usr/bin/env python3
"""Independent recount of dyn-297's dyn-271 recount (ticket dyn-301).

Fourth recount of the dyn-140 0xf1 shadow census. This script re-derives
every figure row by row from the committed per-seam rows of
``dyn-140-f1-shadow-seams.csv`` and cross-checks against
``dyn-140-f1-shadow-files.csv`` WITHOUT using any aggregate published by
dyn-297 as an input to the derivation. The re-derived figures are then
compared against the expectations published in dyn-297's checks CSV
(``dyn-297-dyn271-recount-checks.csv``, read locally once PR #347 merges or
via ``git show`` from its branch meanwhile) to verify that the 188/2
MATCH/MISMATCH verdict reproduces independently.

No dyn-140, dyn-271 or dyn-297 artifact is modified. CSV-only: no corpus
payloads, no STEP output, no JSONL, no held-out v2.

Run::

    python3 scripts/triage/audit_dyn301_dyn297_recount.py
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import statistics
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
FILES = DATA / "dyn-140-f1-shadow-files.csv"
CENSUS_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"
PRIOR_NAME = "dyn-297-dyn271-recount-checks.csv"
PRIOR_REFS = (
    "origin/t3/dyn-297-dyn271-recount",
    "t3/dyn-297-dyn271-recount",
    "origin/main",
    "main",
)

KINDS = ("1", "2", "3", "4")
BLOCKER_NAMES = (
    "not-evaluable",
    "torus-path-kind2",
    "corner-patch-kind3",
    "tail-0x29",
    "edge-ref-shape",
    "missing-records",
    "curve-refs",
)
KIND_BLOCKER_KEYS = (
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
RESIDUAL_TOL = 1e-6
FILE_COLS = (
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

OUT = DATA / "dyn-301-dyn297-recount-checks.csv"
FIELDS = [
    "check_id",
    "category",
    "description",
    "expected",
    "observed",
    "result",
]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_prior() -> list[dict[str, str]]:
    local = DATA / PRIOR_NAME
    if local.exists():
        return read_csv(local)
    rel = f"docs/evidence/data/{PRIOR_NAME}"
    for ref in PRIOR_REFS:
        proc = subprocess.run(
            ["git", "show", f"{ref}:{rel}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return list(csv.DictReader(io.StringIO(proc.stdout)))
    raise SystemExit(f"cannot read {rel} locally or from {PRIOR_REFS}")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fmt12(value: float) -> str:
    return f"{value:.12g}"


def note_int(pattern: str, text: str) -> int | None:
    match = re.search(pattern, text, re.DOTALL)
    if not match:
        return None
    return int(match.group(1).replace(",", ""))


def note_literal(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text, re.DOTALL)
    return match.group(1) if match else None


def kinds_in_cell(text: str) -> set[str]:
    return {part.split(":", 1)[0] for part in text.split(";") if part}


def main() -> int:
    seams = read_csv(SEAMS)
    files = read_csv(FILES)
    census_text = CENSUS_NOTE.read_text(encoding="utf-8")
    prior = read_prior()
    prior_by_desc = {row["description"]: row for row in prior}

    def published(description: str) -> str:
        return prior_by_desc[description]["expected"]

    rows: list[dict[str, str]] = []

    def check(category: str, description: str, expected: object, observed: object) -> None:
        rows.append(
            {
                "check_id": f"C{len(rows) + 1:03d}",
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    def check_published(category: str, description: str, observed: object) -> None:
        check(category, description, published(description), observed)

    # --- artifact hashes ---------------------------------------------------
    for label, path in (
        ("seams csv sha256", SEAMS),
        ("files csv sha256", FILES),
        ("census note sha256", CENSUS_NOTE),
    ):
        check_published("artifact_hash", label, sha256(path))

    # --- headline claims parsed from the dyn-140 census note ---------------
    seam_shas = {r["sha256"] for r in seams}
    all_residuals = [
        float(r["residual"]) for r in seams if r["residual"] != ""
    ]

    note_gates = (
        (
            r"\((\d+) parts\)",
            "note claims 84 parts with a 0xf1 winner body",
            len(seam_shas),
        ),
        (
            r"winner body: \*\*(\d+)\*\*",
            "note claims 84 files with a 0xf1 winner body",
            len(files),
        ),
        (
            r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*",
            "note claims 3272 seam edges on 0xf1 faces",
            len(seams),
        ),
        (
            r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
            "note claims 56 kind-1 evaluable seams, all exact",
            sum(1 for r in seams if r["f1_kind"] == "1" and r["evaluable"] == "1"),
        ),
    )
    for pattern, description, observed in note_gates:
        if note_int(pattern, census_text) is not None:
            check_published("note_claims", description, observed)
    check_published(
        "note_claims",
        "note claims all kind-1 evaluable seams exact (56/56)",
        sum(1 for r in seams if r["f1_kind"] == "1" and r["exact"] == "1"),
    )
    if note_literal(r"residual worst\s+`([^`]+)`", census_text):
        check_published(
            "note_claims",
            "note claims kind-1 worst residual 2.86e-14",
            "%.3g" % max(all_residuals),
        )
    if note_literal(r"median `([^`]+)`", census_text):
        check_published(
            "note_claims",
            "note claims kind-1 median residual 1.78e-15",
            "%.3g" % statistics.median(all_residuals),
        )
    if note_int(r"appears in (\d+) files", census_text) is not None:
        check_published(
            "note_claims",
            "note claims kind 4 appears in 9 files",
            len({r["sha256"] for r in seams if r["f1_kind"] == "4"}),
        )
    for name, pattern in (
        ("not-evaluable", r"`not-evaluable`[^)]*\):\s*([\d,]+)"),
        ("torus-path-kind2", r"`torus-path-kind2`: ([\d,]+)"),
        ("corner-patch-kind3", r"`corner-patch-kind3`: ([\d,]+)"),
        ("tail-0x29", r"`tail-0x29`: ([\d,]+)"),
        ("edge-ref-shape", r"`edge-ref-shape`: ([\d,]+)"),
        ("missing-records", r"`missing-records`: ([\d,]+)"),
        ("curve-refs", r"`curve-refs`: ([\d,]+)"),
    ):
        if note_int(pattern, census_text) is not None:
            check_published(
                "note_claims",
                f"note claims blocker {name} count",
                sum(1 for r in seams if r["blocker"] == name),
            )

    # --- population ---------------------------------------------------------
    file_shas = {r["sha256"] for r in files}
    dup_keys = len(seams) - len({(r["sha256"], r["face_id"], r["edge_id"]) for r in seams})
    population = (
        ("seam rows", len(seams)),
        ("files rows", len(files)),
        ("unique shas in seams", len(seam_shas)),
        ("unique shas in files", len(file_shas)),
        ("seam sha set == files sha set", seam_shas == file_shas),
        ("unique paths in seams", len({r["path"] for r in seams})),
        ("seam path set == files path set",
         {r["path"] for r in seams} == {r["path"] for r in files}),
        ("duplicate (sha,face,edge) keys", dup_keys),
        ("seam rows with split=dev", sum(1 for r in seams if r["split"] == "dev")),
        ("files rows with split=dev", sum(1 for r in files if r["split"] == "dev")),
    )
    for description, observed in population:
        check_published("population", description, observed)

    # --- per-kind metrics ----------------------------------------------------
    for kind in KINDS:
        rows_k = [r for r in seams if r["f1_kind"] == kind]
        residuals_k = [float(r["residual"]) for r in rows_k if r["residual"] != ""]
        metrics = (
            ("seam rows", len(rows_k)),
            ("evaluable rows", sum(1 for r in rows_k if r["evaluable"] == "1")),
            ("non-evaluable rows",
             sum(1 for r in rows_k if r["evaluable"] != "1")),
            ("exact rows", sum(1 for r in rows_k if r["exact"] == "1")),
            ("rows carrying a residual", len(residuals_k)),
        )
        for suffix, observed in metrics:
            check_published("kind", f"kind{kind} {suffix}", observed)
        if residuals_k:
            check_published(
                "kind", f"kind{kind} worst residual (.12g)", fmt12(max(residuals_k)))
            check_published(
                "kind", f"kind{kind} median residual (.12g)",
                fmt12(statistics.median(residuals_k)))

    # --- residuals -------------------------------------------------------------
    check_published("residual", "kind-1 worst residual (.12g)", fmt12(max(all_residuals)))
    check_published("residual", "kind-1 worst residual headline (3sf)",
                    "%.3g" % max(all_residuals))
    check_published("residual", "kind-1 median residual (.12g)",
                    fmt12(statistics.median(all_residuals)))
    check_published("residual", "kind-1 median residual headline (3sf)",
                    "%.3g" % statistics.median(all_residuals))
    check_published("residual", "kind-1 residuals exactly 0",
                    sum(1 for v in all_residuals if v == 0.0))
    check_published(
        "residual", "exact rows with residual above 1e-6 tolerance",
        sum(1 for r in seams if r["exact"] == "1" and r["residual"] != ""
            and float(r["residual"]) > RESIDUAL_TOL))
    check_published("residual", "non-kind-1 rows carrying a residual",
                    sum(1 for r in seams if r["f1_kind"] != "1" and r["residual"] != ""))

    # --- blocker totals and kind x blocker matrix --------------------------------
    blocker_counts = Counter(r["blocker"] for r in seams)
    for name in BLOCKER_NAMES:
        check_published("blocker", f"blocker {name} rows", blocker_counts.get(name, 0))
    check_published("blocker", "evaluable rows (blank blocker)",
                    blocker_counts.get("", 0))
    check_published("blocker", "blocker counts sum to seam rows",
                    sum(blocker_counts.values()))

    kind_blocker = Counter((r["f1_kind"], r["blocker"]) for r in seams)
    for kind, blocker in KIND_BLOCKER_KEYS:
        check_published("blocker_kind", f"kind{kind} blocker {blocker} rows",
                        kind_blocker.get((kind, blocker), 0))

    # --- internal consistency ------------------------------------------------------
    consistency = (
        ("evaluable rows with empty residual",
         sum(1 for r in seams if r["evaluable"] == "1" and r["residual"] == "")),
        ("non-evaluable rows carrying a residual",
         sum(1 for r in seams if r["evaluable"] != "1" and r["residual"] != "")),
        ("evaluable rows with a blocker label",
         sum(1 for r in seams if r["evaluable"] == "1" and r["blocker"] != "")),
        ("non-evaluable rows with blank blocker",
         sum(1 for r in seams if r["evaluable"] != "1" and r["blocker"] == "")),
        ("evaluable rows with n_candidates=2",
         sum(1 for r in seams if r["evaluable"] == "1" and r["n_candidates"] == "2")),
        ("kind-1 evaluable-but-not-exact rows",
         sum(1 for r in seams if r["f1_kind"] == "1" and r["evaluable"] == "1"
             and r["exact"] != "1")),
    )
    for description, observed in consistency:
        check_published("consistency", description, observed)

    # --- files csv re-derived cell by cell from its seam rows -------------------------
    by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        by_sha[row["sha256"]].append(row)

    col_mismatches: Counter[str] = Counter()
    for frow in files:
        own = by_sha[frow["sha256"]]
        residuals = [float(g["residual"]) for g in own if g["residual"] != ""]
        blockers = Counter(g["blocker"] for g in own if g["blocker"] != "")
        recomputed = {
            "split": own[0]["split"],
            "path": own[0]["path"],
            "seams_total": str(len(own)),
            "seams_evaluable": str(sum(1 for g in own if g["evaluable"] == "1")),
            "seams_exact": str(sum(1 for g in own if g["exact"] == "1")),
            "seams_evaluable_kind1": str(sum(
                1 for g in own if g["f1_kind"] == "1" and g["evaluable"] == "1")),
            "seams_exact_kind1": str(sum(
                1 for g in own if g["f1_kind"] == "1" and g["exact"] == "1")),
            "worst_residual": fmt12(max(residuals)) if residuals else "0",
            "median_residual": fmt12(statistics.median(residuals)) if residuals else "0",
            "blocker_counts": ";".join(f"{k}:{blockers[k]}" for k in sorted(blockers)),
        }
        differing = sorted(col for col in FILE_COLS if frow[col] != recomputed[col])
        col_mismatches.update(differing)
        check_published(
            "files_cross",
            f"files row aggregates recompute ({frow['path']})",
            "ok" if not differing else "diff:" + ",".join(differing),
        )
    for col in FILE_COLS:
        check_published("files_cross", f"files with {col} mismatch vs seam rows",
                        col_mismatches.get(col, 0))

    # --- face coverage ------------------------------------------------------------------
    seam_faces = {(r["sha256"], r["face_id"], r["surface_id"]) for r in seams}
    faces = (
        ("distinct faces carrying seam rows", len(seam_faces)),
        ("sum of f1_faces in files csv", sum(int(r["f1_faces"]) for r in files)),
        ("files where seam faces < f1_faces",
         sum(1 for r in files
             if len({(g["face_id"], g["surface_id"]) for g in by_sha[r["sha256"]]})
             < int(r["f1_faces"]))),
        ("files with any evaluable seam",
         sum(1 for r in files if int(r["seams_evaluable"]) > 0)),
    )
    for description, observed in faces:
        check_published("faces", description, observed)

    kind4_from_seams = len({r["sha256"] for r in seams if r["f1_kind"] == "4"})
    kind4_from_files = sum(1 for r in files if "4" in kinds_in_cell(r["f1_kinds"]))
    kind4_files = (
        ("files with kind-4 seams (seam rows)", kind4_from_seams),
        ("files with kind 4 in f1_kinds (files csv)", kind4_from_files),
        ("kind-4 file count agrees across both CSVs", kind4_from_seams == kind4_from_files),
    )
    for description, observed in kind4_files:
        check_published("kind4_files", description, observed)

    # --- cross-check against the published dyn-297 recount --------------------------------
    prior_results = Counter(r["result"] for r in prior)

    def prior_observed(fragment: str) -> str | None:
        for row in prior:
            if fragment in row["description"]:
                return row["observed"]
        return None

    kind2_rows = sum(1 for r in seams if r["f1_kind"] == "2")
    prior_recount = (
        ("dyn-297 checks rows", 190, len(prior)),
        ("dyn-297 MATCH rows", 188, prior_results.get("MATCH", 0)),
        ("dyn-297 MISMATCH rows", 2, prior_results.get("MISMATCH", 0)),
        ("dyn-297 NOT_VERIFIABLE rows", 0, prior_results.get("NOT_VERIFIABLE", 0)),
        ("dyn-297 kind1 worst residual agrees",
         prior_observed("kind1 worst residual (.12g)"), fmt12(max(all_residuals))),
        ("dyn-297 kind1 median residual agrees",
         prior_observed("kind1 median residual (.12g)"),
         fmt12(statistics.median(all_residuals))),
        ("dyn-297 kind2 seam count agrees", prior_observed("kind2 seam rows"),
         str(kind2_rows)),
        ("dyn-297 kind4 file count agrees",
         prior_observed("files with kind-4 seams (seam rows)"), str(kind4_from_seams)),
    )
    for description, expected, observed in prior_recount:
        check("prior_recount", description, expected, observed)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    mismatches = [r for r in rows if r["result"] == "MISMATCH"]
    print(
        "dyn-301 dyn-297 recount: %d seam rows, %d files, %d checks, %d mismatches"
        % (len(seams), len(files), len(rows), len(mismatches))
    )
    for row in mismatches:
        print(
            "MISMATCH %s: %s (expected %s, observed %s)"
            % (row["check_id"], row["description"], row["expected"], row["observed"])
        )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
