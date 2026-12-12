#!/usr/bin/env python3
"""Independent recount of the dyn-140 0xf1 shadow census (ticket dyn-271).

Second recount after dyn-182. Every figure is re-derived row by row from
the committed per-seam rows of ``dyn-140-f1-shadow-seams.csv`` and
cross-checked against ``dyn-140-f1-shadow-files.csv``; headline claims are
parsed out of the dyn-140 census note itself. No aggregate published by
dyn-140 (or by the earlier dyn-182 recount) is used as an input: expected
values are either literals parsed from the note text or figures already
published by dyn-140/dyn-182, and observed values are fresh sums, pivots
and recomputations over the source rows.

No dyn-140 artifact is modified. CSV-only: no corpus payloads, no STEP
output, no JSONL, no held-out v2.

Run::

    python3 scripts/triage/audit_dyn271_dyn140_recount.py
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
PRIOR = DATA / "dyn-182-dyn140-recount-checks.csv"

# sha256 of the committed dyn-140 artifacts as they stand on main.
SEAMS_SHA256 = "7655495b70aad938af2e1ab7cdd7dd38a9372c39a35ea95b6a4feaf93a0a2448"
FILES_SHA256 = "0f5f05c69b8fcbdd5df92464533c7c7ae297deb51ff21acfff7de4b3ae23fea5"
NOTE_SHA256 = "016324f667065d8fa56789b6d6528ee29f80c6a8e45e3950ec16c464a667fd8a"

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

OUT = DATA / "dyn-271-dyn140-recount-checks.csv"
FIELDS = [
    "check_id",
    "category",
    "description",
    "expected",
    "observed",
    "result",
]

# Figures published by dyn-140's note / CSVs and by the dyn-182 recount;
# they are the claims under audit, never inputs to the derivation.
CLAIM = {
    "files": 84,
    "seam_rows": 3272,
    "kind_seams": {"1": 2042, "2": 652, "3": 321, "4": 257},
    "kind_evaluable": {"1": 56, "2": 0, "3": 0, "4": 0},
    "kind_exact": {"1": 56, "2": 0, "3": 0, "4": 0},
    "blocker_totals": {
        "not-evaluable": 2009,
        "torus-path-kind2": 652,
        "corner-patch-kind3": 321,
        "tail-0x29": 210,
        "edge-ref-shape": 16,
        "missing-records": 7,
        "curve-refs": 1,
    },
    "kind_blockers": {
        ("1", "not-evaluable"): 1804,
        ("1", "tail-0x29"): 182,
        ("2", "torus-path-kind2"): 652,
        ("3", "corner-patch-kind3"): 321,
        ("4", "not-evaluable"): 205,
        ("4", "tail-0x29"): 28,
        ("4", "edge-ref-shape"): 16,
        ("4", "missing-records"): 7,
        ("4", "curve-refs"): 1,
    },
    "distinct_faces": 830,
    "f1_faces_sum": 832,
    "files_with_evaluable": 15,
    "kind4_files": 9,
    "kind1_worst_12g": "2.86428933844e-14",
    "kind1_median_12g": "1.7763568394e-15",
    "kind1_worst_3sf": "2.86e-14",
    "kind1_median_3sf": "1.78e-15",
    "kind1_zero_residuals": 18,
}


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

    # --- artifact hashes -------------------------------------------------
    checks.add("artifact_hash", "seams csv sha256", SEAMS_SHA256, sha256(SEAMS))
    checks.add("artifact_hash", "files csv sha256", FILES_SHA256, sha256(FILES))
    checks.add("artifact_hash", "census note sha256", NOTE_SHA256, sha256(NOTE))

    # --- headline claims parsed from the dyn-140 note --------------------
    note_evaluable = note_int(
        r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact", note_text)
    note_claims = [
        ("note claims 84 parts with a 0xf1 winner body",
         note_int(r"\((\d+) parts\)", note_text),
         len({r["sha256"] for r in seams})),
        ("note claims 84 files with a 0xf1 winner body",
         note_int(r"winner body: \*\*(\d+)\*\*", note_text),
         len(files)),
        ("note claims 3272 seam edges on 0xf1 faces",
         note_int(r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*", note_text),
         len(seams)),
        ("note claims 56 kind-1 evaluable seams, all exact",
         note_evaluable,
         sum(1 for r in seams if r["f1_kind"] == "1" and r["evaluable"] == "1")),
        ("note claims all kind-1 evaluable seams exact (56/56)",
         note_evaluable,
         sum(1 for r in seams if r["f1_kind"] == "1" and r["exact"] == "1")),
        ("note claims kind-1 worst residual 2.86e-14",
         note_literal(r"residual worst\s+`([^`]+)`", note_text),
         "%.3g" % max(float(r["residual"]) for r in seams if r["residual"] != "")),
        ("note claims kind-1 median residual 1.78e-15",
         note_literal(r"median `([^`]+)`", note_text),
         "%.3g" % statistics.median(
             float(r["residual"]) for r in seams if r["residual"] != "")),
        ("note claims kind 4 appears in 9 files",
         note_int(r"appears in (\d+) files", note_text),
         len({r["sha256"] for r in seams if r["f1_kind"] == "4"})),
    ]
    for name, blocker_name in (
        ("not-evaluable", r"`not-evaluable`[^)]*\):\s*([\d,]+)"),
        ("torus-path-kind2", r"`torus-path-kind2`: ([\d,]+)"),
        ("corner-patch-kind3", r"`corner-patch-kind3`: ([\d,]+)"),
        ("tail-0x29", r"`tail-0x29`: ([\d,]+)"),
        ("edge-ref-shape", r"`edge-ref-shape`: ([\d,]+)"),
        ("missing-records", r"`missing-records`: ([\d,]+)"),
        ("curve-refs", r"`curve-refs`: ([\d,]+)"),
    ):
        note_claims.append(
            (f"note claims blocker {name} count",
             note_int(blocker_name, note_text),
             sum(1 for r in seams if r["blocker"] == name)))
    for description, expected, observed in note_claims:
        checks.add("note_claims", description, expected, observed)

    # --- population -------------------------------------------------------
    seam_shas = {r["sha256"] for r in seams}
    file_shas = {r["sha256"] for r in files}
    checks.add("population", "seam rows", CLAIM["seam_rows"], len(seams))
    checks.add("population", "files rows", CLAIM["files"], len(files))
    checks.add("population", "unique shas in seams", CLAIM["files"], len(seam_shas))
    checks.add("population", "unique shas in files", CLAIM["files"], len(file_shas))
    checks.add("population", "seam sha set == files sha set", True, seam_shas == file_shas)
    checks.add("population", "unique paths in seams", CLAIM["files"],
               len({r["path"] for r in seams}))
    checks.add("population", "seam path set == files path set", True,
               {r["path"] for r in seams} == {r["path"] for r in files})
    keys3 = [(r["sha256"], r["face_id"], r["edge_id"]) for r in seams]
    checks.add("population", "duplicate (sha,face,edge) keys", 0,
               len(keys3) - len(set(keys3)))
    checks.add("population", "seam rows with split=dev", CLAIM["seam_rows"],
               sum(1 for r in seams if r["split"] == "dev"))
    checks.add("population", "files rows with split=dev", CLAIM["files"],
               sum(1 for r in files if r["split"] == "dev"))

    # --- per-kind metrics, re-derived from seam rows only -----------------
    for kind in KINDS:
        rows = [r for r in seams if r["f1_kind"] == kind]
        ev = [r for r in rows if r["evaluable"] == "1"]
        ex = [r for r in rows if r["exact"] == "1"]
        res = [float(r["residual"]) for r in rows if r["residual"] != ""]
        checks.add("kind", f"kind{kind} seam rows", CLAIM["kind_seams"][kind], len(rows))
        checks.add("kind", f"kind{kind} evaluable rows", CLAIM["kind_evaluable"][kind], len(ev))
        checks.add("kind", f"kind{kind} non-evaluable rows",
                   CLAIM["kind_seams"][kind] - CLAIM["kind_evaluable"][kind],
                   len(rows) - len(ev))
        checks.add("kind", f"kind{kind} exact rows", CLAIM["kind_exact"][kind], len(ex))
        checks.add("kind", f"kind{kind} rows carrying a residual",
                   CLAIM["kind_evaluable"][kind], len(res))
        if res:
            checks.add("kind", f"kind{kind} worst residual (.12g)",
                       CLAIM["kind1_worst_12g"] if kind == "1" else fmt12(max(res)),
                       fmt12(max(res)))
            checks.add("kind", f"kind{kind} median residual (.12g)",
                       CLAIM["kind1_median_12g"] if kind == "1" else fmt12(statistics.median(res)),
                       fmt12(statistics.median(res)))

    # --- residuals ---------------------------------------------------------
    all_res = [float(r["residual"]) for r in seams if r["residual"] != ""]
    checks.add("residual", "kind-1 worst residual (.12g)", CLAIM["kind1_worst_12g"],
               fmt12(max(all_res)))
    checks.add("residual", "kind-1 worst residual headline (3sf)", CLAIM["kind1_worst_3sf"],
               "%.3g" % max(all_res))
    checks.add("residual", "kind-1 median residual (.12g)", CLAIM["kind1_median_12g"],
               fmt12(statistics.median(all_res)))
    checks.add("residual", "kind-1 median residual headline (3sf)", CLAIM["kind1_median_3sf"],
               "%.3g" % statistics.median(all_res))
    checks.add("residual", "kind-1 residuals exactly 0", CLAIM["kind1_zero_residuals"],
               sum(1 for v in all_res if v == 0.0))
    checks.add("residual", "exact rows with residual above 1e-6 tolerance", 0,
               sum(1 for r in seams if r["exact"] == "1" and r["residual"] != ""
                   and float(r["residual"]) > TOL))
    checks.add("residual", "non-kind-1 rows carrying a residual", 0,
               sum(1 for r in seams if r["f1_kind"] != "1" and r["residual"] != ""))

    # --- blocker totals and kind x blocker matrix --------------------------
    blocker_counts = Counter(r["blocker"] for r in seams)
    for name in BLOCKER_NAMES:
        checks.add("blocker", f"blocker {name} rows", CLAIM["blocker_totals"][name],
                   blocker_counts.get(name, 0))
    checks.add("blocker", "evaluable rows (blank blocker)", CLAIM["kind_evaluable"]["1"],
               blocker_counts.get("", 0))
    checks.add("blocker", "blocker counts sum to seam rows", CLAIM["seam_rows"],
               sum(blocker_counts.values()))
    for (kind, blocker), expected in sorted(CLAIM["kind_blockers"].items()):
        checks.add("blocker_kind", f"kind{kind} blocker {blocker} rows", expected,
                   sum(1 for r in seams
                       if r["f1_kind"] == kind and r["blocker"] == blocker))

    # --- internal consistency of the seam rows -----------------------------
    checks.add("consistency", "evaluable rows with empty residual", 0,
               sum(1 for r in seams if r["evaluable"] == "1" and r["residual"] == ""))
    checks.add("consistency", "non-evaluable rows carrying a residual", 0,
               sum(1 for r in seams if r["evaluable"] != "1" and r["residual"] != ""))
    checks.add("consistency", "evaluable rows with a blocker label", 0,
               sum(1 for r in seams if r["evaluable"] == "1" and r["blocker"] != ""))
    checks.add("consistency", "non-evaluable rows with blank blocker", 0,
               sum(1 for r in seams if r["evaluable"] != "1" and r["blocker"] == ""))
    checks.add("consistency", "evaluable rows with n_candidates=2",
               CLAIM["kind_evaluable"]["1"],
               sum(1 for r in seams if r["evaluable"] == "1" and r["n_candidates"] == "2"))
    checks.add("consistency", "kind-1 evaluable-but-not-exact rows", 0,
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
        checks.add("files_cross", f"files with {col} mismatch vs seam rows", 0,
                   col_mismatches.get(col, 0))

    # --- face coverage ------------------------------------------------------
    seam_faces = {(r["sha256"], r["face_id"], r["surface_id"]) for r in seams}
    checks.add("faces", "distinct faces carrying seam rows", CLAIM["distinct_faces"],
               len(seam_faces))
    checks.add("faces", "sum of f1_faces in files csv", CLAIM["f1_faces_sum"],
               sum(int(r["f1_faces"]) for r in files))
    short = sum(
        1 for r in files
        if len({(g["face_id"], g["surface_id"]) for g in by_sha[r["sha256"]]})
        < int(r["f1_faces"]))
    checks.add("faces", "files where seam faces < f1_faces", 1, short)
    checks.add("faces", "files with any evaluable seam", CLAIM["files_with_evaluable"],
               sum(1 for r in files if int(r["seams_evaluable"]) > 0))
    kind4_seam_files = len({r["sha256"] for r in seams if r["f1_kind"] == "4"})
    kind4_files_csv = sum(1 for r in files if "4" in parse_kinds_cell(r["f1_kinds"]))
    checks.add("kind4_files", "files with kind-4 seams (seam rows)", CLAIM["kind4_files"],
               kind4_seam_files)
    checks.add("kind4_files", "files with kind 4 in f1_kinds (files csv)",
               CLAIM["kind4_files"], kind4_files_csv)
    checks.add("kind4_files", "kind-4 file count agrees across both CSVs", True,
               kind4_seam_files == kind4_files_csv)

    # --- cross-check against the committed dyn-182 recount ------------------
    prior = read_csv(PRIOR)
    prior_results = Counter(r["result"] for r in prior)
    checks.add("prior_recount", "dyn-182 checks rows", 88, len(prior))
    checks.add("prior_recount", "dyn-182 MATCH rows", 86, prior_results.get("MATCH", 0))
    checks.add("prior_recount", "dyn-182 MISMATCH rows", 2, prior_results.get("MISMATCH", 0))
    checks.add("prior_recount", "dyn-182 NOT_VERIFIABLE rows", 0,
               prior_results.get("NOT_VERIFIABLE", 0))

    def prior_observed(fragment: str) -> str | None:
        for row in prior:
            if fragment in row["description"]:
                return row["observed"]
        return None

    checks.add("prior_recount", "dyn-182 kind1 worst residual agrees",
               prior_observed("kind1 worst residual (.12g)"), CLAIM["kind1_worst_12g"])
    checks.add("prior_recount", "dyn-182 kind1 median residual agrees",
               prior_observed("kind1 median residual (.12g)"), CLAIM["kind1_median_12g"])
    checks.add("prior_recount", "dyn-182 kind2 seam count agrees",
               prior_observed("kind2 seam rows"), str(CLAIM["kind_seams"]["2"]))
    checks.add("prior_recount", "dyn-182 kind4 file count agrees",
               prior_observed("files with kind4 seams (seam rows)"),
               str(CLAIM["kind4_files"]))

    checks.write(OUT)

    mismatches = [r for r in checks.rows if r["result"] == "MISMATCH"]
    print(
        "dyn-271 dyn-140 recount: %d seam rows, %d files, %d checks, %d mismatches"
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
