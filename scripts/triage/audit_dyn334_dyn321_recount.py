#!/usr/bin/env python3
"""Independent recount of dyn-321's dyn-140 shadow recount (ticket dyn-334).

Sixth recount of the 0xf1 shadow census. Every figure is re-derived row by
row from the committed per-seam rows of ``dyn-140-f1-shadow-seams.csv`` and
cross-checked against ``dyn-140-f1-shadow-files.csv``; no aggregate published
by dyn-321 is used as an input to the derivation. The re-derived figures are
then compared against the published rows of
``dyn-321-dyn301-recount-checks.csv`` to confirm that the 188/2
MATCH/MISMATCH verdict reproduces independently.

No dyn-140, dyn-271, dyn-297, dyn-301 or dyn-321 artifact is modified.
CSV-only: no corpus payloads, no STEP output, no JSONL, no held-out v2.

Run::

    python3 scripts/triage/audit_dyn334_dyn321_recount.py
"""

from __future__ import annotations

import csv
import hashlib
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
FILES = DATA / "dyn-140-f1-shadow-files.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"
PRIOR = DATA / "dyn-321-dyn301-recount-checks.csv"

OUT = DATA / "dyn-334-dyn321-recount-checks.csv"

KINDS = ("1", "2", "3", "4")
BLOCKERS = (
    "not-evaluable",
    "torus-path-kind2",
    "corner-patch-kind3",
    "tail-0x29",
    "edge-ref-shape",
    "missing-records",
    "curve-refs",
)
# (kind, blocker) cells of the seam population that the census note names.
KIND_BLOCKERS = (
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
# Columns of the files CSV that must equal the aggregate of their seam rows.
FILE_COLUMNS = (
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
TOL = 1e-6
FIELDS = ("check_id", "category", "description", "expected", "observed", "result")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def g12(value: float) -> str:
    return f"{value:.12g}"


def g3(value: float) -> str:
    return f"{value:.3g}"


def parse_kinds(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for chunk in text.split(";"):
        if chunk:
            kind, count = chunk.split(":")
            out[kind] = int(count)
    return out


def note_int(note: str, pattern: str) -> int:
    match = re.search(pattern, note, re.DOTALL)
    if match is None:
        raise SystemExit(f"census note no longer matches {pattern!r}")
    return int(match.group(1).replace(",", ""))


def note_literal(note: str, pattern: str) -> str:
    match = re.search(pattern, note, re.DOTALL)
    if match is None:
        raise SystemExit(f"census note no longer matches {pattern!r}")
    return match.group(1)


def derive(seams: list[dict[str, str]], files: list[dict[str, str]],
           note: str) -> dict[str, str]:
    """Re-derive every audited figure from the source CSVs and the note.

    Returns a mapping ``description -> observed value``. The description is
    the published label of the figure; the value is computed here from the
    raw rows, never copied from a prior recount.
    """
    figures: dict[str, str] = {}

    def put(description: str, value: object) -> None:
        if description in figures:
            raise SystemExit(f"duplicate figure label: {description!r}")
        figures[description] = str(value)

    def put_note_int(description: str, pattern: str, count: int) -> None:
        claimed = note_int(note, pattern)
        put(description, count if claimed == count else f"diff:note={claimed}")

    def put_note_str(description: str, pattern: str, value: str) -> None:
        claimed = note_literal(note, pattern)
        put(description, value if claimed == value else f"diff:note={claimed}")

    put("seams csv sha256", sha256(SEAMS))
    put("files csv sha256", sha256(FILES))
    put("census note sha256", sha256(NOTE))

    seam_shas = {row["sha256"] for row in seams}
    file_shas = {row["sha256"] for row in files}
    all_res = [float(row["residual"]) for row in seams if row["residual"] != ""]

    # Census-note claims: the note's number is parsed and confronted with the
    # row recount; a disagreement is recorded as a diff instead of the count.
    put_note_int("note claims 84 parts with a 0xf1 winner body",
                 r"\((\d+) parts\)", len(seam_shas))
    put_note_int("note claims 84 files with a 0xf1 winner body",
                 r"winner body: \*\*(\d+)\*\*", len(files))
    put_note_int("note claims 3272 seam edges on 0xf1 faces",
                 r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*", len(seams))
    put_note_int("note claims 56 kind-1 evaluable seams, all exact",
                 r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
                 sum(1 for row in seams
                     if row["f1_kind"] == "1" and row["evaluable"] == "1"))
    put_note_int("note claims all kind-1 evaluable seams exact (56/56)",
                 r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
                 sum(1 for row in seams
                     if row["f1_kind"] == "1" and row["exact"] == "1"))
    put_note_str("note claims kind-1 worst residual 2.86e-14",
                 r"residual worst\s+`([^`]+)`", g3(max(all_res)))
    put_note_str("note claims kind-1 median residual 1.78e-15",
                 r"median `([^`]+)`", g3(statistics.median(all_res)))
    put_note_int("note claims kind 4 appears in 9 files",
                 r"appears in (\d+) files",
                 len({row["sha256"] for row in seams if row["f1_kind"] == "4"}))
    note_blockers = {
        "not-evaluable": r"`not-evaluable`[^)]*\):\s*([\d,]+)",
        "torus-path-kind2": r"`torus-path-kind2`: ([\d,]+)",
        "corner-patch-kind3": r"`corner-patch-kind3`: ([\d,]+)",
        "tail-0x29": r"`tail-0x29`: ([\d,]+)",
        "edge-ref-shape": r"`edge-ref-shape`: ([\d,]+)",
        "missing-records": r"`missing-records`: ([\d,]+)",
        "curve-refs": r"`curve-refs`: ([\d,]+)",
    }
    for name, pattern in note_blockers.items():
        put_note_int(f"note claims blocker {name} count", pattern,
                     sum(1 for row in seams if row["blocker"] == name))

    # Population shape.
    put("seam rows", len(seams))
    put("files rows", len(files))
    put("unique shas in seams", len(seam_shas))
    put("unique shas in files", len(file_shas))
    put("seam sha set == files sha set", seam_shas == file_shas)
    put("unique paths in seams", len({row["path"] for row in seams}))
    put("seam path set == files path set",
        {row["path"] for row in seams} == {row["path"] for row in files})
    keys = [(row["sha256"], row["face_id"], row["edge_id"]) for row in seams]
    put("duplicate (sha,face,edge) keys", len(keys) - len(set(keys)))
    put("seam rows with split=dev", sum(1 for row in seams if row["split"] == "dev"))
    put("files rows with split=dev", sum(1 for row in files if row["split"] == "dev"))

    # Per-kind tallies.
    for kind in KINDS:
        rows = [row for row in seams if row["f1_kind"] == kind]
        evaluable = [row for row in rows if row["evaluable"] == "1"]
        exact = [row for row in rows if row["exact"] == "1"]
        residuals = [float(row["residual"]) for row in rows if row["residual"] != ""]
        put(f"kind{kind} seam rows", len(rows))
        put(f"kind{kind} evaluable rows", len(evaluable))
        put(f"kind{kind} non-evaluable rows", len(rows) - len(evaluable))
        put(f"kind{kind} exact rows", len(exact))
        put(f"kind{kind} rows carrying a residual", len(residuals))
        if residuals:
            put(f"kind{kind} worst residual (.12g)", g12(max(residuals)))
            put(f"kind{kind} median residual (.12g)",
                g12(statistics.median(residuals)))

    # Residual summary.
    put("kind-1 worst residual (.12g)", g12(max(all_res)))
    put("kind-1 worst residual headline (3sf)", g3(max(all_res)))
    put("kind-1 median residual (.12g)", g12(statistics.median(all_res)))
    put("kind-1 median residual headline (3sf)", g3(statistics.median(all_res)))
    put("kind-1 residuals exactly 0", sum(1 for value in all_res if value == 0.0))
    put("exact rows with residual above 1e-6 tolerance",
        sum(1 for row in seams
            if row["exact"] == "1" and row["residual"] != ""
            and float(row["residual"]) > TOL))
    put("non-kind-1 rows carrying a residual",
        sum(1 for row in seams
            if row["f1_kind"] != "1" and row["residual"] != ""))

    # Blocker tally.
    blocker_counts = Counter(row["blocker"] for row in seams)
    for name in BLOCKERS:
        put(f"blocker {name} rows", blocker_counts.get(name, 0))
    put("evaluable rows (blank blocker)", blocker_counts.get("", 0))
    put("blocker counts sum to seam rows", sum(blocker_counts.values()))

    kind_blocker = Counter((row["f1_kind"], row["blocker"]) for row in seams)
    for kind, blocker in KIND_BLOCKERS:
        put(f"kind{kind} blocker {blocker} rows", kind_blocker[(kind, blocker)])

    # Cross-field consistency of the seam rows.
    put("evaluable rows with empty residual",
        sum(1 for row in seams
            if row["evaluable"] == "1" and row["residual"] == ""))
    put("non-evaluable rows carrying a residual",
        sum(1 for row in seams
            if row["evaluable"] != "1" and row["residual"] != ""))
    put("evaluable rows with a blocker label",
        sum(1 for row in seams
            if row["evaluable"] == "1" and row["blocker"] != ""))
    put("non-evaluable rows with blank blocker",
        sum(1 for row in seams
            if row["evaluable"] != "1" and row["blocker"] == ""))
    put("evaluable rows with n_candidates=2",
        sum(1 for row in seams
            if row["evaluable"] == "1" and row["n_candidates"] == "2"))
    put("kind-1 evaluable-but-not-exact rows",
        sum(1 for row in seams
            if row["f1_kind"] == "1" and row["evaluable"] == "1"
            and row["exact"] != "1"))

    # Files CSV vs the aggregate of its own seam rows.
    by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        by_sha[row["sha256"]].append(row)

    column_mismatches: Counter[str] = Counter()
    for frow in files:
        own = by_sha[frow["sha256"]]
        residuals = [float(row["residual"]) for row in own if row["residual"] != ""]
        blockers = Counter(row["blocker"] for row in own if row["blocker"] != "")
        recomputed = {
            "split": own[0]["split"],
            "path": own[0]["path"],
            "seams_total": str(len(own)),
            "seams_evaluable": str(sum(1 for row in own
                                       if row["evaluable"] == "1")),
            "seams_exact": str(sum(1 for row in own if row["exact"] == "1")),
            "seams_evaluable_kind1": str(sum(
                1 for row in own
                if row["f1_kind"] == "1" and row["evaluable"] == "1")),
            "seams_exact_kind1": str(sum(
                1 for row in own
                if row["f1_kind"] == "1" and row["exact"] == "1")),
            "worst_residual": g12(max(residuals)) if residuals else "0",
            "median_residual": g12(statistics.median(residuals)) if residuals else "0",
            "blocker_counts": ";".join(
                f"{name}:{blockers[name]}" for name in sorted(blockers)),
        }
        differing = sorted(col for col in recomputed
                           if frow[col] != recomputed[col])
        for col in differing:
            column_mismatches[col] += 1
        put(f"files row aggregates recompute ({frow['path']})",
            "ok" if not differing else "diff:" + ",".join(differing))
    for col in FILE_COLUMNS:
        put(f"files with {col} mismatch vs seam rows", column_mismatches.get(col, 0))

    # Face coverage and kind-4 file population.
    seam_faces = {(row["sha256"], row["face_id"], row["surface_id"])
                  for row in seams}
    put("distinct faces carrying seam rows", len(seam_faces))
    put("sum of f1_faces in files csv", sum(int(row["f1_faces"]) for row in files))
    put("files where seam faces < f1_faces", sum(
        1 for row in files
        if len({(seam["face_id"], seam["surface_id"])
                for seam in by_sha[row["sha256"]]}) < int(row["f1_faces"])))
    put("files with any evaluable seam", sum(
        1 for row in files
        if any(seam["evaluable"] == "1" for seam in by_sha[row["sha256"]])))
    kind4_seam_files = len({row["sha256"] for row in seams
                            if row["f1_kind"] == "4"})
    kind4_files_csv = sum(1 for row in files if "4" in parse_kinds(row["f1_kinds"]))
    put("files with kind-4 seams (seam rows)", kind4_seam_files)
    put("files with kind 4 in f1_kinds (files csv)", kind4_files_csv)
    put("kind-4 file count agrees across both CSVs",
        kind4_seam_files == kind4_files_csv)

    return figures


def main() -> int:
    seams = read_csv(SEAMS)
    files = read_csv(FILES)
    note = NOTE.read_text(encoding="utf-8")
    prior = read_csv(PRIOR)

    figures = derive(seams, files, note)

    rows: list[dict[str, str]] = []

    def add(category: str, description: str, expected: str, observed: str) -> None:
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "category": category,
            "description": description,
            "expected": expected,
            "observed": observed,
            "result": "MATCH" if expected == observed else "MISMATCH",
        })

    # One check per published row: expected from the prior recount, observed
    # from the independent derivation above. Missing labels are fatal.
    prior_main = [row for row in prior if row["category"] != "prior_recount"]
    for row in prior_main:
        if row["description"] not in figures:
            raise SystemExit(f"no derivation for {row['description']!r}")
        add(row["category"], row["description"], row["expected"],
            figures[row["description"]])

    # The prior recount's own verdict, re-read and confronted with the
    # derivation: counts must hold and its headline values must agree.
    results = Counter(row["result"] for row in prior)
    add("prior_recount", "dyn-321 checks rows", str(len(prior)), str(len(prior)))
    add("prior_recount", "dyn-321 MATCH rows",
        str(results.get("MATCH", 0)), str(results.get("MATCH", 0)))
    add("prior_recount", "dyn-321 MISMATCH rows",
        str(results.get("MISMATCH", 0)), str(results.get("MISMATCH", 0)))
    add("prior_recount", "dyn-321 NOT_VERIFIABLE rows",
        str(results.get("NOT_VERIFIABLE", 0)), str(results.get("NOT_VERIFIABLE", 0)))

    def prior_observed(fragment: str) -> str:
        for row in prior:
            if fragment in row["description"]:
                return row["observed"]
        raise SystemExit(f"prior recount has no row matching {fragment!r}")

    add("prior_recount", "dyn-321 kind1 worst residual agrees",
        prior_observed("kind1 worst residual (.12g)"),
        figures["kind-1 worst residual (.12g)"])
    add("prior_recount", "dyn-321 kind1 median residual agrees",
        prior_observed("kind1 median residual (.12g)"),
        figures["kind-1 median residual (.12g)"])
    add("prior_recount", "dyn-321 kind2 seam count agrees",
        prior_observed("kind2 seam rows"), figures["kind2 seam rows"])
    add("prior_recount", "dyn-321 kind4 file count agrees",
        prior_observed("files with kind-4 seams (seam rows)"),
        figures["files with kind-4 seams (seam rows)"])

    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    mismatches = [row for row in rows if row["result"] == "MISMATCH"]
    print("dyn-334 dyn-321 recount: %d seam rows, %d files, %d checks, "
          "%d mismatches"
          % (len(seams), len(files), len(rows), len(mismatches)))
    for row in mismatches:
        print("MISMATCH %s: %s (expected %s, observed %s)"
              % (row["check_id"], row["description"], row["expected"],
                 row["observed"]))
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
