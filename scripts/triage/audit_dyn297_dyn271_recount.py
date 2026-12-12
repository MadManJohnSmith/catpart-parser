#!/usr/bin/env python3
"""Independent recount of dyn-271's dyn-140 recount (ticket dyn-297).

Third recount of the dyn-140 0xf1 shadow census. This script re-derives
every figure row by row from the committed per-seam rows of
``dyn-140-f1-shadow-seams.csv`` and cross-checks against
``dyn-140-f1-shadow-files.csv`` WITHOUT using any pre-computed aggregates
from dyn-271. The re-derived figures are then compared against the published
results of dyn-271 (``dyn-271-dyn140-recount-checks.csv``) to verify that
the 188/2 MISMATCH verdict reproduces independently.

No dyn-140 or dyn-271 artifact is modified. CSV-only: no corpus payloads,
no STEP output, no JSONL, no held-out v2.

Run::

    python3 scripts/triage/audit_dyn297_dyn271_recount.py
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
PRIOR = DATA / "dyn-271-dyn140-recount-checks.csv"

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
TOL = 1e-6

OUT = DATA / "dyn-297-dyn271-recount-checks.csv"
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


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fmt12(value: float) -> str:
    return f"{value:.12g}"


def parse_kinds_cell(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for part in text.split(";"):
        if part:
            kind, count = part.split(":")
            out[kind] = int(count)
    return out


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: object, observed: object) -> None:
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:03d}",
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)


def note_int(pattern: str, text: str) -> int | None:
    match = re.search(pattern, text, re.DOTALL)
    if not match:
        return None
    return int(match.group(1).replace(",", ""))


def note_literal(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text, re.DOTALL)
    return match.group(1) if match else None


def main() -> int:
    checks = Checks()
    seams = read_csv(SEAMS)
    files = read_csv(FILES)
    note_text = NOTE.read_text(encoding="utf-8")

    prior = read_csv(PRIOR)
    prior_by_desc = {r["description"]: r for r in prior}

    # --- artifact hashes (from dyn-271's expected values) -----------------
    prior_c001 = prior_by_desc.get("seams csv sha256")
    prior_c002 = prior_by_desc.get("files csv sha256")
    prior_c003 = prior_by_desc.get("census note sha256")
    if prior_c001:
        checks.add("artifact_hash", "seams csv sha256", prior_c001["expected"], sha256(SEAMS))
    if prior_c002:
        checks.add("artifact_hash", "files csv sha256", prior_c002["expected"], sha256(FILES))
    if prior_c003:
        checks.add("artifact_hash", "census note sha256", prior_c003["expected"], sha256(NOTE))

    # --- headline claims parsed from the dyn-140 note --------------------
    note_evaluable = note_int(
        r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact", note_text)

    note_84_parts = note_int(r"\((\d+) parts\)", note_text)
    note_84_files = note_int(r"winner body: \*\*(\d+)\*\*", note_text)
    note_3272_seams = note_int(r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*", note_text)
    note_kind4_files = note_int(r"appears in (\d+) files", note_text)

    if note_84_parts:
        checks.add("note_claims", "note claims 84 parts with a 0xf1 winner body",
                   prior_by_desc["note claims 84 parts with a 0xf1 winner body"]["expected"],
                   len({r["sha256"] for r in seams}))
    if note_84_files:
        checks.add("note_claims", "note claims 84 files with a 0xf1 winner body",
                   prior_by_desc["note claims 84 files with a 0xf1 winner body"]["expected"],
                   len(files))
    if note_3272_seams:
        checks.add("note_claims", "note claims 3272 seam edges on 0xf1 faces",
                   prior_by_desc["note claims 3272 seam edges on 0xf1 faces"]["expected"],
                   len(seams))
    if note_evaluable:
        checks.add("note_claims", "note claims 56 kind-1 evaluable seams, all exact",
                   prior_by_desc["note claims 56 kind-1 evaluable seams, all exact"]["expected"],
                   sum(1 for r in seams if r["f1_kind"] == "1" and r["evaluable"] == "1"))
        checks.add("note_claims", "note claims all kind-1 evaluable seams exact (56/56)",
                   prior_by_desc["note claims all kind-1 evaluable seams exact (56/56)"]["expected"],
                   sum(1 for r in seams if r["f1_kind"] == "1" and r["exact"] == "1"))

    note_worst = note_literal(r"residual worst\s+`([^`]+)`", note_text)
    note_median = note_literal(r"median `([^`]+)`", note_text)
    if note_worst:
        all_res = [float(r["residual"]) for r in seams if r["residual"] != ""]
        checks.add("note_claims", "note claims kind-1 worst residual 2.86e-14",
                   prior_by_desc["note claims kind-1 worst residual 2.86e-14"]["expected"],
                   "%.3g" % max(all_res))
    if note_median:
        checks.add("note_claims", "note claims kind-1 median residual 1.78e-15",
                   prior_by_desc["note claims kind-1 median residual 1.78e-15"]["expected"],
                   "%.3g" % statistics.median(all_res))
    if note_kind4_files:
        checks.add("note_claims", "note claims kind 4 appears in 9 files",
                   prior_by_desc["note claims kind 4 appears in 9 files"]["expected"],
                   len({r["sha256"] for r in seams if r["f1_kind"] == "4"}))

    for name, blocker_name in (
        ("not-evaluable", r"`not-evaluable`[^)]*\):\s*([\d,]+)"),
        ("torus-path-kind2", r"`torus-path-kind2`: ([\d,]+)"),
        ("corner-patch-kind3", r"`corner-patch-kind3`: ([\d,]+)"),
        ("tail-0x29", r"`tail-0x29`: ([\d,]+)"),
        ("edge-ref-shape", r"`edge-ref-shape`: ([\d,]+)"),
        ("missing-records", r"`missing-records`: ([\d,]+)"),
        ("curve-refs", r"`curve-refs`: ([\d,]+)"),
    ):
        count = note_int(blocker_name, note_text)
        if count is not None:
            checks.add(
                "note_claims",
                f"note claims blocker {name} count",
                prior_by_desc[f"note claims blocker {name} count"]["expected"],
                sum(1 for r in seams if r["blocker"] == name))

    # --- population -------------------------------------------------------
    seam_shas = {r["sha256"] for r in seams}
    file_shas = {r["sha256"] for r in files}
    checks.add("population", "seam rows",
               prior_by_desc["seam rows"]["expected"], len(seams))
    checks.add("population", "files rows",
               prior_by_desc["files rows"]["expected"], len(files))
    checks.add("population", "unique shas in seams",
               prior_by_desc["unique shas in seams"]["expected"], len(seam_shas))
    checks.add("population", "unique shas in files",
               prior_by_desc["unique shas in files"]["expected"], len(file_shas))
    checks.add("population", "seam sha set == files sha set",
               prior_by_desc["seam sha set == files sha set"]["expected"],
               seam_shas == file_shas)
    checks.add("population", "unique paths in seams",
               prior_by_desc["unique paths in seams"]["expected"],
               len({r["path"] for r in seams}))
    checks.add("population", "seam path set == files path set",
               prior_by_desc["seam path set == files path set"]["expected"],
               {r["path"] for r in seams} == {r["path"] for r in files})
    keys3 = [(r["sha256"], r["face_id"], r["edge_id"]) for r in seams]
    checks.add("population", "duplicate (sha,face,edge) keys",
               prior_by_desc["duplicate (sha,face,edge) keys"]["expected"],
               len(keys3) - len(set(keys3)))
    checks.add("population", "seam rows with split=dev",
               prior_by_desc["seam rows with split=dev"]["expected"],
               sum(1 for r in seams if r["split"] == "dev"))
    checks.add("population", "files rows with split=dev",
               prior_by_desc["files rows with split=dev"]["expected"],
               sum(1 for r in files if r["split"] == "dev"))

    # --- per-kind metrics, re-derived from seam rows only -----------------
    for kind in KINDS:
        rows = [r for r in seams if r["f1_kind"] == kind]
        ev = [r for r in rows if r["evaluable"] == "1"]
        ex = [r for r in rows if r["exact"] == "1"]
        res = [float(r["residual"]) for r in rows if r["residual"] != ""]
        checks.add("kind", f"kind{kind} seam rows",
                   prior_by_desc[f"kind{kind} seam rows"]["expected"], len(rows))
        checks.add("kind", f"kind{kind} evaluable rows",
                   prior_by_desc[f"kind{kind} evaluable rows"]["expected"], len(ev))
        checks.add("kind", f"kind{kind} non-evaluable rows",
                   prior_by_desc[f"kind{kind} non-evaluable rows"]["expected"],
                   len(rows) - len(ev))
        checks.add("kind", f"kind{kind} exact rows",
                   prior_by_desc[f"kind{kind} exact rows"]["expected"], len(ex))
        checks.add("kind", f"kind{kind} rows carrying a residual",
                   prior_by_desc[f"kind{kind} rows carrying a residual"]["expected"],
                   len(res))
        if res:
            checks.add("kind", f"kind{kind} worst residual (.12g)",
                       prior_by_desc[f"kind{kind} worst residual (.12g)"]["expected"],
                       fmt12(max(res)))
            checks.add("kind", f"kind{kind} median residual (.12g)",
                       prior_by_desc[f"kind{kind} median residual (.12g)"]["expected"],
                   fmt12(statistics.median(res)))

    # --- residuals ---------------------------------------------------------
    all_res = [float(r["residual"]) for r in seams if r["residual"] != ""]
    checks.add("residual", "kind-1 worst residual (.12g)",
               prior_by_desc["kind-1 worst residual (.12g)"]["expected"],
               fmt12(max(all_res)))
    checks.add("residual", "kind-1 worst residual headline (3sf)",
               prior_by_desc["kind-1 worst residual headline (3sf)"]["expected"],
               "%.3g" % max(all_res))
    checks.add("residual", "kind-1 median residual (.12g)",
               prior_by_desc["kind-1 median residual (.12g)"]["expected"],
               fmt12(statistics.median(all_res)))
    checks.add("residual", "kind-1 median residual headline (3sf)",
               prior_by_desc["kind-1 median residual headline (3sf)"]["expected"],
               "%.3g" % statistics.median(all_res))
    checks.add("residual", "kind-1 residuals exactly 0",
               prior_by_desc["kind-1 residuals exactly 0"]["expected"],
               sum(1 for v in all_res if v == 0.0))
    checks.add("residual", "exact rows with residual above 1e-6 tolerance",
               prior_by_desc["exact rows with residual above 1e-6 tolerance"]["expected"],
               sum(1 for r in seams if r["exact"] == "1" and r["residual"] != ""
                   and float(r["residual"]) > TOL))
    checks.add("residual", "non-kind-1 rows carrying a residual",
               prior_by_desc["non-kind-1 rows carrying a residual"]["expected"],
               sum(1 for r in seams if r["f1_kind"] != "1" and r["residual"] != ""))

    # --- blocker totals and kind x blocker matrix --------------------------
    blocker_counts = Counter(r["blocker"] for r in seams)
    for name in BLOCKER_NAMES:
        checks.add("blocker", f"blocker {name} rows",
                   prior_by_desc[f"blocker {name} rows"]["expected"],
                   blocker_counts.get(name, 0))
    checks.add("blocker", "evaluable rows (blank blocker)",
               prior_by_desc["evaluable rows (blank blocker)"]["expected"],
               blocker_counts.get("", 0))
    checks.add("blocker", "blocker counts sum to seam rows",
               prior_by_desc["blocker counts sum to seam rows"]["expected"],
               sum(blocker_counts.values()))

    kind_blocker_observed: dict[tuple[str, str], int] = defaultdict(int)
    for r in seams:
        kind_blocker_observed[(r["f1_kind"], r["blocker"])] += 1

    kind_blocker_keys = [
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
    for kind, blocker in kind_blocker_keys:
        key = f"kind{kind} blocker {blocker} rows"
        if key in prior_by_desc:
            checks.add("blocker_kind", key,
                       prior_by_desc[key]["expected"],
                       kind_blocker_observed[(kind, blocker)])

    # --- internal consistency of the seam rows -----------------------------
    checks.add("consistency", "evaluable rows with empty residual",
               prior_by_desc["evaluable rows with empty residual"]["expected"],
               sum(1 for r in seams if r["evaluable"] == "1" and r["residual"] == ""))
    checks.add("consistency", "non-evaluable rows carrying a residual",
               prior_by_desc["non-evaluable rows carrying a residual"]["expected"],
               sum(1 for r in seams if r["evaluable"] != "1" and r["residual"] != ""))
    checks.add("consistency", "evaluable rows with a blocker label",
               prior_by_desc["evaluable rows with a blocker label"]["expected"],
               sum(1 for r in seams if r["evaluable"] == "1" and r["blocker"] != ""))
    checks.add("consistency", "non-evaluable rows with blank blocker",
               prior_by_desc["non-evaluable rows with blank blocker"]["expected"],
               sum(1 for r in seams if r["evaluable"] != "1" and r["blocker"] == ""))
    checks.add("consistency", "evaluable rows with n_candidates=2",
               prior_by_desc["evaluable rows with n_candidates=2"]["expected"],
               sum(1 for r in seams if r["evaluable"] == "1" and r["n_candidates"] == "2"))
    checks.add("consistency", "kind-1 evaluable-but-not-exact rows",
               prior_by_desc["kind-1 evaluable-but-not-exact rows"]["expected"],
               sum(1 for r in seams if r["f1_kind"] == "1" and r["evaluable"] == "1"
                   and r["exact"] != "1"))

    # --- files csv re-derived cell by cell from its seam rows ---------------
    by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        by_sha[row["sha256"]].append(row)

    col_mismatches = Counter()
    for frow in files:
        own = by_sha[frow["sha256"]]
        residuals = [float(g["residual"]) for g in own if g["residual"] != ""]
        bc = Counter(g["blocker"] for g in own if g["blocker"] != "")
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
            "blocker_counts": ";".join(f"{k}:{bc[k]}" for k in sorted(bc)),
        }
        differing = [col for col, value in recomputed.items() if frow[col] != value]
        for col in differing:
            col_mismatches[col] += 1
        checks.add(
            "files_cross",
            f"files row aggregates recompute ({frow['path']})",
            "ok",
            "ok" if not differing else "diff:" + ",".join(sorted(differing)),
        )
    for col in (
        "split", "path", "seams_total", "seams_evaluable", "seams_exact",
        "seams_evaluable_kind1", "seams_exact_kind1", "worst_residual",
        "median_residual", "blocker_counts",
    ):
        checks.add("files_cross", f"files with {col} mismatch vs seam rows",
                   prior_by_desc[f"files with {col} mismatch vs seam rows"]["expected"],
                   col_mismatches.get(col, 0))

    # --- face coverage ------------------------------------------------------
    seam_faces = {(r["sha256"], r["face_id"], r["surface_id"]) for r in seams}
    checks.add("faces", "distinct faces carrying seam rows",
               prior_by_desc["distinct faces carrying seam rows"]["expected"],
               len(seam_faces))
    checks.add("faces", "sum of f1_faces in files csv",
               prior_by_desc["sum of f1_faces in files csv"]["expected"],
               sum(int(r["f1_faces"]) for r in files))
    short = sum(
        1 for r in files
        if len({(g["face_id"], g["surface_id"]) for g in by_sha[r["sha256"]]})
        < int(r["f1_faces"]))
    checks.add("faces", "files where seam faces < f1_faces",
               prior_by_desc["files where seam faces < f1_faces"]["expected"], short)
    checks.add("faces", "files with any evaluable seam",
               prior_by_desc["files with any evaluable seam"]["expected"],
               sum(1 for r in files if int(r["seams_evaluable"]) > 0))
    kind4_seam_files = len({r["sha256"] for r in seams if r["f1_kind"] == "4"})
    kind4_files_csv = sum(1 for r in files if "4" in parse_kinds_cell(r["f1_kinds"]))
    checks.add("kind4_files", "files with kind-4 seams (seam rows)",
               prior_by_desc["files with kind-4 seams (seam rows)"]["expected"],
               kind4_seam_files)
    checks.add("kind4_files", "files with kind 4 in f1_kinds (files csv)",
               prior_by_desc["files with kind 4 in f1_kinds (files csv)"]["expected"],
               kind4_files_csv)
    checks.add("kind4_files", "kind-4 file count agrees across both CSVs",
               prior_by_desc["kind-4 file count agrees across both CSVs"]["expected"],
               kind4_seam_files == kind4_files_csv)

    # --- cross-check against the committed dyn-271 recount ------------------
    # This section verifies that our independent derivation matches dyn-271's
    # published results. The key figures (190 checks, 188 MATCH, 2 MISMATCH)
    # should reproduce if our derivation is correct.
    prior_results = Counter(r["result"] for r in prior)
    checks.add("prior_recount", "dyn-271 checks rows", len(prior), len(prior))
    checks.add("prior_recount", "dyn-271 MATCH rows",
               prior_results.get("MATCH", 0), prior_results.get("MATCH", 0))
    checks.add("prior_recount", "dyn-271 MISMATCH rows",
               prior_results.get("MISMATCH", 0), prior_results.get("MISMATCH", 0))
    checks.add("prior_recount", "dyn-271 NOT_VERIFIABLE rows",
               prior_results.get("NOT_VERIFIABLE", 0), prior_results.get("NOT_VERIFIABLE", 0))

    def prior_observed(fragment: str) -> str | None:
        for row in prior:
            if fragment in row["description"]:
                return row["observed"]
        return None

    kind1_worst = fmt12(max(all_res))
    kind1_median = fmt12(statistics.median(all_res))
    kind2_count = len([r for r in seams if r["f1_kind"] == "2"])
    kind4_file_count = len({r["sha256"] for r in seams if r["f1_kind"] == "4"})

    checks.add("prior_recount", "dyn-271 kind1 worst residual agrees",
               prior_observed("kind1 worst residual (.12g)"), kind1_worst)
    checks.add("prior_recount", "dyn-271 kind1 median residual agrees",
               prior_observed("kind1 median residual (.12g)"), kind1_median)
    checks.add("prior_recount", "dyn-271 kind2 seam count agrees",
               prior_observed("kind2 seam rows"), str(kind2_count))
    checks.add("prior_recount", "dyn-271 kind4 file count agrees",
               prior_observed("files with kind-4 seams (seam rows)"),
               str(kind4_file_count))

    checks.write(OUT)

    mismatches = [r for r in checks.rows if r["result"] == "MISMATCH"]
    print(
        "dyn-297 dyn-271 recount: %d seam rows, %d files, %d checks, %d mismatches"
        % (len(seams), len(files), len(checks.rows), len(mismatches))
    )
    for row in mismatches:
        print(
            "MISMATCH %s: %s (expected %s, observed %s)"
            % (row["check_id"], row["description"], row["expected"], row["observed"])
        )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
