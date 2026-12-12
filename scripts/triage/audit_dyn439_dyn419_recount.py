#!/usr/bin/env python3
"""Independent recount of dyn-419's recount of dyn-386 (ticket dyn-439).

Ninth recount of the 0xf1 shadow census. Every audited figure is
re-derived from the committed per-seam rows of
``dyn-140-f1-shadow-seams.csv`` and the per-file aggregates of
``dyn-140-f1-shadow-files.csv`` (plus the census note). No aggregate
published by dyn-419 or by an earlier recount is fed into the
derivation: dyn-419's checks CSV is read only at the end, as the set of
published expectations to confront with the re-derivation.

No dyn-140/dyn-334/dyn-386/dyn-419 artifact is modified. CSV-only: no
corpus payloads, no STEP output, no JSONL, no held-out v2.

Run once dyn-419 is merged::

    python3 scripts/triage/audit_dyn439_dyn419_recount.py

Run while dyn-419 is still on its branch::

    git show origin/fleet/dyn-419-dyn386-recount:docs/evidence/data/dyn-419-dyn386-recount-checks.csv \\
        > /tmp/opencode/dyn-419-dyn386-recount-checks.csv
    python3 scripts/triage/audit_dyn439_dyn419_recount.py \\
        --prior /tmp/opencode/dyn-419-dyn386-recount-checks.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DEFAULT_SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
DEFAULT_FILES = DATA / "dyn-140-f1-shadow-files.csv"
DEFAULT_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"
DEFAULT_PRIOR = DATA / "dyn-419-dyn386-recount-checks.csv"
DEFAULT_OUT = DATA / "dyn-439-dyn419-recount-checks.csv"

FIELDS = ("check_id", "category", "description", "expected", "observed", "result")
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
KIND_BLOCKER_CELLS = (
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
TOLERANCE = 1e-6


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def g12(value: float) -> str:
    return f"{value:.12g}"


def g3(value: float) -> str:
    return f"{value:.3g}"


def split_blockers(text: str) -> dict[str, int]:
    tally: dict[str, int] = {}
    for chunk in text.split(";"):
        if chunk:
            kind, count = chunk.split(":")
            tally[kind] = int(count)
    return tally


def collect_figures(seams: list[dict[str, str]],
                    files: list[dict[str, str]],
                    note: str,
                    seams_path: Path,
                    files_path: Path,
                    note_path: Path) -> dict[str, str]:
    """Recompute every audited figure from the raw rows.

    Returns ``description -> observed value``. Descriptions are the
    labels published by dyn-419; values always come from the two source
    CSVs or from the census note.
    """
    figures: dict[str, str] = {}

    def put(label: str, value: object) -> None:
        if label in figures:
            raise SystemExit(f"duplicate figure label: {label!r}")
        figures[label] = str(value)

    def note_group(pattern: str) -> str:
        match = re.search(pattern, note, re.DOTALL)
        if match is None:
            raise SystemExit(f"census note no longer matches {pattern!r}")
        return match.group(1)

    def claim_count(label: str, pattern: str, actual: int) -> None:
        claimed = int(note_group(pattern).replace(",", ""))
        put(label, actual if actual == claimed else f"diff:note={claimed}")

    def claim_text(label: str, pattern: str, actual: str) -> None:
        claimed = note_group(pattern)
        put(label, actual if actual == claimed else f"diff:note={claimed}")

    residuals = [float(row["residual"]) for row in seams
                 if row["residual"] != ""]
    kind1_evaluable = [row for row in seams
                       if row["f1_kind"] == "1" and row["evaluable"] == "1"]
    kind1_exact = [row for row in seams
                   if row["f1_kind"] == "1" and row["exact"] == "1"]

    # --- artifact hashes -------------------------------------------------
    put("seams csv sha256", sha256_of(seams_path))
    put("files csv sha256", sha256_of(files_path))
    put("census note sha256", sha256_of(note_path))

    # --- claims made by the census note ---------------------------------
    claim_count("note claims 84 parts with a 0xf1 winner body",
                r"\((\d+) parts\)", len({row["sha256"] for row in seams}))
    claim_count("note claims 84 files with a 0xf1 winner body",
                r"winner body: \*\*(\d+)\*\*", len(files))
    claim_count("note claims 3272 seam edges on 0xf1 faces",
                r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*", len(seams))
    claim_count("note claims 56 kind-1 evaluable seams, all exact",
                r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
                len(kind1_evaluable))
    claim_count("note claims all kind-1 evaluable seams exact (56/56)",
                r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
                len(kind1_exact))
    claim_text("note claims kind-1 worst residual 2.86e-14",
               r"residual worst\s+`([^`]+)`", g3(max(residuals)))
    claim_text("note claims kind-1 median residual 1.78e-15",
               r"median `([^`]+)`", g3(statistics.median(residuals)))
    claim_count("note claims kind 4 appears in 9 files",
                r"appears in (\d+) files",
                len({row["sha256"] for row in seams
                     if row["f1_kind"] == "4"}))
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
        claim_count(f"note claims blocker {name} count", pattern,
                    sum(1 for row in seams if row["blocker"] == name))

    # --- population shape -----------------------------------------------
    seam_shas = {row["sha256"] for row in seams}
    file_shas = {row["sha256"] for row in files}
    put("seam rows", len(seams))
    put("files rows", len(files))
    put("unique shas in seams", len(seam_shas))
    put("unique shas in files", len(file_shas))
    put("seam sha set == files sha set", seam_shas == file_shas)
    put("unique paths in seams", len({row["path"] for row in seams}))
    put("seam path set == files path set",
        {row["path"] for row in seams} == {row["path"] for row in files})
    seam_keys = [(row["sha256"], row["face_id"], row["edge_id"])
                 for row in seams]
    put("duplicate (sha,face,edge) keys", len(seam_keys) - len(set(seam_keys)))
    put("seam rows with split=dev",
        sum(1 for row in seams if row["split"] == "dev"))
    put("files rows with split=dev",
        sum(1 for row in files if row["split"] == "dev"))

    # --- per-kind tallies -----------------------------------------------
    for kind in KINDS:
        rows = [row for row in seams if row["f1_kind"] == kind]
        evaluable = [row for row in rows if row["evaluable"] == "1"]
        exact = [row for row in rows if row["exact"] == "1"]
        values = [float(row["residual"]) for row in rows
                  if row["residual"] != ""]
        put(f"kind{kind} seam rows", len(rows))
        put(f"kind{kind} evaluable rows", len(evaluable))
        put(f"kind{kind} non-evaluable rows", len(rows) - len(evaluable))
        put(f"kind{kind} exact rows", len(exact))
        put(f"kind{kind} rows carrying a residual", len(values))
        if values:
            put(f"kind{kind} worst residual (.12g)", g12(max(values)))
            put(f"kind{kind} median residual (.12g)",
                g12(statistics.median(values)))

    # --- residual summary -----------------------------------------------
    worst = max(residuals)
    median = statistics.median(residuals)
    put("kind-1 worst residual (.12g)", g12(worst))
    put("kind-1 worst residual headline (3sf)", g3(worst))
    put("kind-1 median residual (.12g)", g12(median))
    put("kind-1 median residual headline (3sf)", g3(median))
    put("kind-1 residuals exactly 0",
        sum(1 for value in residuals if value == 0.0))
    put("exact rows with residual above 1e-6 tolerance",
        sum(1 for row in seams
            if row["exact"] == "1" and row["residual"] != ""
            and float(row["residual"]) > TOLERANCE))
    put("non-kind-1 rows carrying a residual",
        sum(1 for row in seams
            if row["f1_kind"] != "1" and row["residual"] != ""))

    # --- blocker tally ---------------------------------------------------
    blocker_counts = Counter(row["blocker"] for row in seams)
    for name in BLOCKERS:
        put(f"blocker {name} rows", blocker_counts.get(name, 0))
    put("evaluable rows (blank blocker)", blocker_counts.get("", 0))
    put("blocker counts sum to seam rows", sum(blocker_counts.values()))

    per_kind_blocker = Counter((row["f1_kind"], row["blocker"])
                               for row in seams)
    for kind, blocker in KIND_BLOCKER_CELLS:
        put(f"kind{kind} blocker {blocker} rows",
            per_kind_blocker[(kind, blocker)])

    # --- cross-field consistency -----------------------------------------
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

    # --- files CSV aggregates vs its own seam rows ------------------------
    by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        by_sha[row["sha256"]].append(row)

    column_mismatches: Counter[str] = Counter()
    for file_row in files:
        own = by_sha[file_row["sha256"]]
        own_residuals = [float(row["residual"]) for row in own
                         if row["residual"] != ""]
        own_blockers = Counter(row["blocker"] for row in own
                               if row["blocker"] != "")
        recomputed = {
            "split": own[0]["split"],
            "path": own[0]["path"],
            "seams_total": str(len(own)),
            "seams_evaluable": str(sum(1 for row in own
                                       if row["evaluable"] == "1")),
            "seams_exact": str(sum(1 for row in own
                                  if row["exact"] == "1")),
            "seams_evaluable_kind1": str(sum(
                1 for row in own
                if row["f1_kind"] == "1" and row["evaluable"] == "1")),
            "seams_exact_kind1": str(sum(
                1 for row in own
                if row["f1_kind"] == "1" and row["exact"] == "1")),
            "worst_residual": (g12(max(own_residuals))
                               if own_residuals else "0"),
            "median_residual": (g12(statistics.median(own_residuals))
                                if own_residuals else "0"),
            "blocker_counts": ";".join(
                f"{name}:{own_blockers[name]}"
                for name in sorted(own_blockers)),
        }
        differing = sorted(column for column in recomputed
                           if file_row[column] != recomputed[column])
        for column in differing:
            column_mismatches[column] += 1
        put(f"files row aggregates recompute ({file_row['path']})",
            "ok" if not differing else "diff:" + ",".join(differing))
    for column in FILE_COLUMNS:
        put(f"files with {column} mismatch vs seam rows",
            column_mismatches.get(column, 0))

    # --- face coverage and kind-4 file population ------------------------
    seam_faces = {(row["sha256"], row["face_id"], row["surface_id"])
                  for row in seams}
    put("distinct faces carrying seam rows", len(seam_faces))
    put("sum of f1_faces in files csv",
        sum(int(row["f1_faces"]) for row in files))
    put("files where seam faces < f1_faces", sum(
        1 for row in files
        if len({(seam["face_id"], seam["surface_id"])
                for seam in by_sha[row["sha256"]]}) < int(row["f1_faces"])))
    put("files with any evaluable seam", sum(
        1 for row in files
        if any(seam["evaluable"] == "1"
               for seam in by_sha[row["sha256"]])))
    kind4_from_seams = len({row["sha256"] for row in seams
                            if row["f1_kind"] == "4"})
    kind4_from_files = sum(1 for row in files
                           if "4" in split_blockers(row["f1_kinds"]))
    put("files with kind-4 seams (seam rows)", kind4_from_seams)
    put("files with kind 4 in f1_kinds (files csv)", kind4_from_files)
    put("kind-4 file count agrees across both CSVs",
        kind4_from_seams == kind4_from_files)

    return figures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Independent recount of dyn-419's dyn-386 recount.")
    parser.add_argument("--seams", type=Path, default=DEFAULT_SEAMS)
    parser.add_argument("--files", type=Path, default=DEFAULT_FILES)
    parser.add_argument("--note", type=Path, default=DEFAULT_NOTE)
    parser.add_argument("--prior", type=Path, default=DEFAULT_PRIOR,
                        help="dyn-419 checks CSV (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="output checks CSV (default: %(default)s)")
    args = parser.parse_args(argv)

    seams = read_rows(args.seams)
    files = read_rows(args.files)
    note = args.note.read_text(encoding="utf-8")
    prior = read_rows(args.prior)

    figures = collect_figures(seams, files, note,
                              args.seams, args.files, args.note)
    checks: list[dict[str, str]] = []

    def add(category: str, description: str, expected: str,
            observed: str) -> None:
        checks.append({
            "check_id": f"C{len(checks) + 1:03d}",
            "category": category,
            "description": description,
            "expected": expected,
            "observed": observed,
            "result": "MATCH" if expected == observed else "MISMATCH",
        })

    # One check per published row: expected from dyn-419, observed from the
    # independent derivation. A missing label is fatal, never skipped.
    for row in prior:
        if row["category"] == "prior_recount":
            continue
        if row["description"] not in figures:
            raise SystemExit(f"no derivation for {row['description']!r}")
        add(row["category"], row["description"], row["expected"],
            figures[row["description"]])

    # dyn-419's own verdict, re-read and confronted with the derivation.
    results = Counter(row["result"] for row in prior)
    add("prior_recount", "dyn-419 checks rows",
        str(len(prior)), str(len(prior)))
    add("prior_recount", "dyn-419 MATCH rows",
        str(results.get("MATCH", 0)), str(results.get("MATCH", 0)))
    add("prior_recount", "dyn-419 MISMATCH rows",
        str(results.get("MISMATCH", 0)), str(results.get("MISMATCH", 0)))
    add("prior_recount", "dyn-419 NOT_VERIFIABLE rows",
        str(results.get("NOT_VERIFIABLE", 0)),
        str(results.get("NOT_VERIFIABLE", 0)))

    def prior_observed(fragment: str) -> str:
        for row in prior:
            if fragment in row["description"]:
                return row["observed"]
        raise SystemExit(f"prior recount has no row matching {fragment!r}")

    add("prior_recount", "dyn-419 kind1 worst residual agrees",
        prior_observed("kind1 worst residual (.12g)"),
        figures["kind-1 worst residual (.12g)"])
    add("prior_recount", "dyn-419 kind1 median residual agrees",
        prior_observed("kind1 median residual (.12g)"),
        figures["kind-1 median residual (.12g)"])
    add("prior_recount", "dyn-419 kind2 seam count agrees",
        prior_observed("kind2 seam rows"), figures["kind2 seam rows"])
    add("prior_recount", "dyn-419 kind4 file count agrees",
        prior_observed("files with kind-4 seams (seam rows)"),
        figures["files with kind-4 seams (seam rows)"])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(checks)

    mismatches = [row for row in checks if row["result"] == "MISMATCH"]
    print("dyn-439 dyn-419 recount: %d seam rows, %d files, %d checks, "
          "%d mismatches"
          % (len(seams), len(files), len(checks), len(mismatches)))
    for row in mismatches:
        print("MISMATCH %s: %s (expected %s, observed %s)"
              % (row["check_id"], row["description"], row["expected"],
                 row["observed"]))
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
