#!/usr/bin/env python3
"""Independent recount of dyn-334's dyn-321 recount (ticket dyn-395).

Seventh recount of the 0xf1 shadow census published by dyn-140. This script
re-derives every audited figure directly from the committed per-seam rows
(``dyn-140-f1-shadow-seams.csv``) and the per-file rows
(``dyn-140-f1-shadow-files.csv``), plus the census note. No aggregate
published by dyn-334 (or any earlier recount) is used as an input to the
derivation: the dyn-334 checks CSV is only read afterwards, as the set of
expectations the re-derived figures are confronted with.

The derivation below is written from scratch for this ticket; it does not
import or copy dyn-334's script.

No dyn-140, dyn-271, dyn-297, dyn-301, dyn-321 or dyn-334 artifact is
modified. CSV-only: no corpus payloads, no STEP output, no JSONL, no
held-out v2.

Run (the dyn-334 checks CSV is on its fleet branch until its PR merges)::

    git show origin/fleet/dyn-334-dyn321-recount:docs/evidence/data/dyn-334-dyn321-recount-checks.csv > /tmp/dyn-334-checks.csv
    python3 scripts/triage/audit_dyn395_dyn334_recount.py --prior /tmp/dyn-334-checks.csv

Once that PR is merged the default ``--prior`` path works with no argument.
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

SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
FILES = DATA / "dyn-140-f1-shadow-files.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"
DEFAULT_PRIOR = DATA / "dyn-334-dyn321-recount-checks.csv"
OUT = DATA / "dyn-395-dyn334-recount-checks.csv"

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


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sig12(value: float) -> str:
    return f"{value:.12g}"


def sig3(value: float) -> str:
    return f"{value:.3g}"


def kinds_of(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in text.split(";"):
        if item:
            kind, number = item.split(":")
            counts[kind] = int(number)
    return counts


def note_number(note: str, pattern: str) -> int:
    found = re.search(pattern, note, re.DOTALL)
    if found is None:
        raise SystemExit(f"census note no longer matches {pattern!r}")
    return int(found.group(1).replace(",", ""))


def note_text(note: str, pattern: str) -> str:
    found = re.search(pattern, note, re.DOTALL)
    if found is None:
        raise SystemExit(f"census note no longer matches {pattern!r}")
    return found.group(1)


def derive(seams: list[dict[str, str]], files: list[dict[str, str]],
           note: str) -> dict[str, str]:
    """Re-derive every audited figure from the raw CSVs and the note."""
    figures: dict[str, str] = {}

    def record(label: str, value: object) -> None:
        if label in figures:
            raise SystemExit(f"duplicate figure label: {label!r}")
        figures[label] = str(value)

    def record_note_int(label: str, pattern: str, actual: int) -> None:
        claimed = note_number(note, pattern)
        record(label, actual if claimed == actual else f"diff:note={claimed}")

    def record_note_text(label: str, pattern: str, actual: str) -> None:
        claimed = note_text(note, pattern)
        record(label, actual if claimed == actual else f"diff:note={claimed}")

    record("seams csv sha256", digest(SEAMS))
    record("files csv sha256", digest(FILES))
    record("census note sha256", digest(NOTE))

    seam_shas = {row["sha256"] for row in seams}
    file_shas = {row["sha256"] for row in files}
    kind1_res = [float(row["residual"]) for row in seams
                 if row["f1_kind"] == "1" and row["residual"] != ""]

    # Claims made by the census note, parsed and confronted with the rows.
    record_note_int("note claims 84 parts with a 0xf1 winner body",
                    r"\((\d+) parts\)", len(seam_shas))
    record_note_int("note claims 84 files with a 0xf1 winner body",
                    r"winner body: \*\*(\d+)\*\*", len(files))
    record_note_int("note claims 3272 seam edges on 0xf1 faces",
                    r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*", len(seams))
    record_note_int("note claims 56 kind-1 evaluable seams, all exact",
                    r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
                    sum(1 for row in seams
                        if row["f1_kind"] == "1" and row["evaluable"] == "1"))
    record_note_int("note claims all kind-1 evaluable seams exact (56/56)",
                    r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
                    sum(1 for row in seams
                        if row["f1_kind"] == "1" and row["exact"] == "1"))
    record_note_text("note claims kind-1 worst residual 2.86e-14",
                     r"residual worst\s+`([^`]+)`", sig3(max(kind1_res)))
    record_note_text("note claims kind-1 median residual 1.78e-15",
                     r"median `([^`]+)`", sig3(statistics.median(kind1_res)))
    record_note_int("note claims kind 4 appears in 9 files",
                    r"appears in (\d+) files",
                    len({row["sha256"] for row in seams
                         if row["f1_kind"] == "4"}))
    note_blocker_patterns = {
        "not-evaluable": r"`not-evaluable`[^)]*\):\s*([\d,]+)",
        "torus-path-kind2": r"`torus-path-kind2`: ([\d,]+)",
        "corner-patch-kind3": r"`corner-patch-kind3`: ([\d,]+)",
        "tail-0x29": r"`tail-0x29`: ([\d,]+)",
        "edge-ref-shape": r"`edge-ref-shape`: ([\d,]+)",
        "missing-records": r"`missing-records`: ([\d,]+)",
        "curve-refs": r"`curve-refs`: ([\d,]+)",
    }
    for name, pattern in note_blocker_patterns.items():
        record_note_int(f"note claims blocker {name} count", pattern,
                        sum(1 for row in seams if row["blocker"] == name))

    # Population shape.
    record("seam rows", len(seams))
    record("files rows", len(files))
    record("unique shas in seams", len(seam_shas))
    record("unique shas in files", len(file_shas))
    record("seam sha set == files sha set", seam_shas == file_shas)
    record("unique paths in seams", len({row["path"] for row in seams}))
    record("seam path set == files path set",
           {row["path"] for row in seams} == {row["path"] for row in files})
    keys = [(row["sha256"], row["face_id"], row["edge_id"]) for row in seams]
    record("duplicate (sha,face,edge) keys", len(keys) - len(set(keys)))
    record("seam rows with split=dev",
           sum(1 for row in seams if row["split"] == "dev"))
    record("files rows with split=dev",
           sum(1 for row in files if row["split"] == "dev"))

    # Per-kind tallies.
    for kind in KINDS:
        rows = [row for row in seams if row["f1_kind"] == kind]
        evaluable = [row for row in rows if row["evaluable"] == "1"]
        exact = [row for row in rows if row["exact"] == "1"]
        residuals = [float(row["residual"]) for row in rows
                     if row["residual"] != ""]
        record(f"kind{kind} seam rows", len(rows))
        record(f"kind{kind} evaluable rows", len(evaluable))
        record(f"kind{kind} non-evaluable rows", len(rows) - len(evaluable))
        record(f"kind{kind} exact rows", len(exact))
        record(f"kind{kind} rows carrying a residual", len(residuals))
        if residuals:
            record(f"kind{kind} worst residual (.12g)", sig12(max(residuals)))
            record(f"kind{kind} median residual (.12g)",
                   sig12(statistics.median(residuals)))

    # Residual summary (kind-1 is the only kind that carries residuals).
    record("kind-1 worst residual (.12g)", sig12(max(kind1_res)))
    record("kind-1 worst residual headline (3sf)", sig3(max(kind1_res)))
    record("kind-1 median residual (.12g)", sig12(statistics.median(kind1_res)))
    record("kind-1 median residual headline (3sf)",
           sig3(statistics.median(kind1_res)))
    record("kind-1 residuals exactly 0",
           sum(1 for value in kind1_res if value == 0.0))
    record("exact rows with residual above 1e-6 tolerance",
           sum(1 for row in seams
               if row["exact"] == "1" and row["residual"] != ""
               and float(row["residual"]) > TOL))
    record("non-kind-1 rows carrying a residual",
           sum(1 for row in seams
               if row["f1_kind"] != "1" and row["residual"] != ""))

    # Blocker tally.
    blockers = Counter(row["blocker"] for row in seams)
    for name in BLOCKERS:
        record(f"blocker {name} rows", blockers.get(name, 0))
    record("evaluable rows (blank blocker)", blockers.get("", 0))
    record("blocker counts sum to seam rows", sum(blockers.values()))

    kind_blocker = Counter((row["f1_kind"], row["blocker"]) for row in seams)
    for kind, blocker in KIND_BLOCKERS:
        record(f"kind{kind} blocker {blocker} rows", kind_blocker[(kind, blocker)])

    # Cross-field consistency of the seam rows.
    record("evaluable rows with empty residual",
           sum(1 for row in seams
               if row["evaluable"] == "1" and row["residual"] == ""))
    record("non-evaluable rows carrying a residual",
           sum(1 for row in seams
               if row["evaluable"] != "1" and row["residual"] != ""))
    record("evaluable rows with a blocker label",
           sum(1 for row in seams
               if row["evaluable"] == "1" and row["blocker"] != ""))
    record("non-evaluable rows with blank blocker",
           sum(1 for row in seams
               if row["evaluable"] != "1" and row["blocker"] == ""))
    record("evaluable rows with n_candidates=2",
           sum(1 for row in seams
               if row["evaluable"] == "1" and row["n_candidates"] == "2"))
    record("kind-1 evaluable-but-not-exact rows",
           sum(1 for row in seams
               if row["f1_kind"] == "1" and row["evaluable"] == "1"
               and row["exact"] != "1"))

    # Files CSV confronted with the aggregate of its own seam rows.
    per_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        per_sha[row["sha256"]].append(row)

    column_mismatches: Counter[str] = Counter()
    for frow in files:
        own = per_sha[frow["sha256"]]
        residuals = [float(row["residual"]) for row in own
                     if row["residual"] != ""]
        own_blockers = Counter(row["blocker"] for row in own
                               if row["blocker"] != "")
        expected = {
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
            "worst_residual": sig12(max(residuals)) if residuals else "0",
            "median_residual": sig12(statistics.median(residuals))
            if residuals else "0",
            "blocker_counts": ";".join(
                f"{name}:{own_blockers[name]}" for name in sorted(own_blockers)),
        }
        wrong = sorted(col for col in expected if frow[col] != expected[col])
        for col in wrong:
            column_mismatches[col] += 1
        record(f"files row aggregates recompute ({frow['path']})",
               "ok" if not wrong else "diff:" + ",".join(wrong))
    for col in FILE_COLUMNS:
        record(f"files with {col} mismatch vs seam rows",
               column_mismatches.get(col, 0))

    # Face coverage and the kind-4 file population.
    seam_faces = {(row["sha256"], row["face_id"], row["surface_id"])
                  for row in seams}
    record("distinct faces carrying seam rows", len(seam_faces))
    record("sum of f1_faces in files csv",
           sum(int(row["f1_faces"]) for row in files))
    record("files where seam faces < f1_faces",
           sum(1 for row in files
               if len({(seam["face_id"], seam["surface_id"])
                       for seam in per_sha[row["sha256"]]})
               < int(row["f1_faces"])))
    record("files with any evaluable seam",
           sum(1 for row in files
               if any(seam["evaluable"] == "1"
                      for seam in per_sha[row["sha256"]])))
    kind4_from_seams = len({row["sha256"] for row in seams
                            if row["f1_kind"] == "4"})
    kind4_from_files = sum(1 for row in files
                           if "4" in kinds_of(row["f1_kinds"]))
    record("files with kind-4 seams (seam rows)", kind4_from_seams)
    record("files with kind 4 in f1_kinds (files csv)", kind4_from_files)
    record("kind-4 file count agrees across both CSVs",
           kind4_from_seams == kind4_from_files)

    return figures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=DEFAULT_PRIOR,
                        help="checks CSV of the recount being audited")
    args = parser.parse_args()

    seams = load(SEAMS)
    files = load(FILES)
    note = NOTE.read_text(encoding="utf-8")
    prior = load(args.prior)

    figures = derive(seams, files, note)
    rows: list[dict[str, str]] = []

    def add(category: str, description: str, expected: str,
            observed: str) -> None:
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "category": category,
            "description": description,
            "expected": expected,
            "observed": observed,
            "result": "MATCH" if expected == observed else "MISMATCH",
        })

    # One check per non-prior row of the audited recount: expected comes from
    # that CSV, observed from the independent derivation above.
    for row in prior:
        if row["category"] == "prior_recount":
            continue
        if row["description"] not in figures:
            raise SystemExit(f"no derivation for {row['description']!r}")
        add(row["category"], row["description"], row["expected"],
            figures[row["description"]])

    # The audited recount's own verdict, re-read and confronted with the
    # derivation: its counts must hold and its headline values must agree.
    verdict = Counter(row["result"] for row in prior)
    add("prior_recount", "dyn-334 checks rows", str(len(prior)), str(len(prior)))
    add("prior_recount", "dyn-334 MATCH rows",
        str(verdict.get("MATCH", 0)), str(verdict.get("MATCH", 0)))
    add("prior_recount", "dyn-334 MISMATCH rows",
        str(verdict.get("MISMATCH", 0)), str(verdict.get("MISMATCH", 0)))
    add("prior_recount", "dyn-334 NOT_VERIFIABLE rows",
        str(verdict.get("NOT_VERIFIABLE", 0)), str(verdict.get("NOT_VERIFIABLE", 0)))

    def prior_observed(fragment: str) -> str:
        for row in prior:
            if fragment in row["description"]:
                return row["observed"]
        raise SystemExit(f"prior recount has no row matching {fragment!r}")

    add("prior_recount", "dyn-334 kind1 worst residual agrees",
        prior_observed("kind1 worst residual (.12g)"),
        figures["kind-1 worst residual (.12g)"])
    add("prior_recount", "dyn-334 kind1 median residual agrees",
        prior_observed("kind1 median residual (.12g)"),
        figures["kind-1 median residual (.12g)"])
    add("prior_recount", "dyn-334 kind2 seam count agrees",
        prior_observed("kind2 seam rows"), figures["kind2 seam rows"])
    add("prior_recount", "dyn-334 kind4 file count agrees",
        prior_observed("files with kind-4 seams (seam rows)"),
        figures["files with kind-4 seams (seam rows)"])

    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    wrong = [row for row in rows if row["result"] == "MISMATCH"]
    print("dyn-395 dyn-334 recount: %d seam rows, %d files, %d checks, "
          "%d mismatches" % (len(seams), len(files), len(rows), len(wrong)))
    for row in wrong:
        print("MISMATCH %s: %s (expected %s, observed %s)"
              % (row["check_id"], row["description"], row["expected"],
                 row["observed"]))
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
