#!/usr/bin/env python3
"""Independent recount of dyn-395's recount of dyn-334 (ticket dyn-416).

Eighth recount of the 0xf1 shadow census documented in
``docs/evidence/2026-12-12-dyn-140-f1-shadow-census.md``.  Every audited
figure is re-derived from the committed per-seam rows
(``dyn-140-f1-shadow-seams.csv``), the per-file rows
(``dyn-140-f1-shadow-files.csv``) and the census note.  dyn-395's checks CSV
is read only *after* the derivation, as the list of expectations to
confront; none of its published aggregates is an input.

CSV-only: no corpus payloads, no STEP output, no JSONL, no held-out v2.
No dyn-140/dyn-271/dyn-297/dyn-301/dyn-321/dyn-334/dyn-395 artifact is
modified.

Run (dyn-395's checks CSV lives on its fleet branch until its PR merges)::

    git show origin/fleet/dyn-395-dyn334-recount:docs/evidence/data/dyn-395-dyn334-recount-checks.csv > /tmp/dyn-395-checks.csv
    python3 scripts/triage/audit_dyn416_dyn395_recount.py --prior /tmp/dyn-395-checks.csv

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
DEFAULT_PRIOR = DATA / "dyn-395-dyn334-recount-checks.csv"
OUT = DATA / "dyn-416-dyn395-recount-checks.csv"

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


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def hash_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def g12(value: float) -> str:
    return f"{value:.12g}"


def g3(value: float) -> str:
    return f"{value:.3g}"


def kind_counts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for chunk in text.split(";"):
        if chunk:
            kind, number = chunk.split(":")
            counts[kind] = int(number)
    return counts


def note_match(note: str, pattern: str) -> str:
    found = re.search(pattern, note, re.DOTALL)
    if found is None:
        raise SystemExit(f"census note no longer matches {pattern!r}")
    return found.group(1)


def note_int(note: str, pattern: str) -> int:
    return int(note_match(note, pattern).replace(",", ""))


class Observations:
    """Description -> re-derived value, rejecting duplicate descriptions."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def put(self, description: str, value: object) -> None:
        if description in self._values:
            raise SystemExit(f"duplicate observation: {description!r}")
        self._values[description] = str(value)

    def against_note_int(self, description: str, note: str, pattern: str,
                         actual: int) -> None:
        claimed = note_int(note, pattern)
        self.put(description, actual if claimed == actual else f"diff:note={claimed}")

    def against_note_text(self, description: str, note: str, pattern: str,
                          actual: str) -> None:
        claimed = note_match(note, pattern)
        self.put(description, actual if claimed == actual else f"diff:note={claimed}")

    def get(self, description: str) -> str:
        if description not in self._values:
            raise SystemExit(f"no observation for {description!r}")
        return self._values[description]


def derive(seams: list[dict[str, str]], files: list[dict[str, str]],
           note: str) -> Observations:
    """Re-derive every audited figure from the raw CSVs and the note."""
    obs = Observations()

    # -- artifact fingerprints -------------------------------------------
    obs.put("seams csv sha256", hash_file(SEAMS))
    obs.put("files csv sha256", hash_file(FILES))
    obs.put("census note sha256", hash_file(NOTE))

    # -- claims the census note makes about its own rows ------------------
    seam_shas = {row["sha256"] for row in seams}
    file_shas = {row["sha256"] for row in files}
    kind1_res = [float(row["residual"]) for row in seams
                 if row["f1_kind"] == "1" and row["residual"] != ""]
    kind1_rows = [row for row in seams if row["f1_kind"] == "1"]

    obs.against_note_int("note claims 84 parts with a 0xf1 winner body",
                         note, r"\((\d+) parts\)", len(seam_shas))
    obs.against_note_int("note claims 84 files with a 0xf1 winner body",
                         note, r"winner body: \*\*(\d+)\*\*", len(files))
    obs.against_note_int("note claims 3272 seam edges on 0xf1 faces",
                         note, r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*",
                         len(seams))
    obs.against_note_int(
        "note claims 56 kind-1 evaluable seams, all exact", note,
        r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
        sum(1 for row in kind1_rows if row["evaluable"] == "1"))
    obs.against_note_int(
        "note claims all kind-1 evaluable seams exact (56/56)", note,
        r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
        sum(1 for row in kind1_rows if row["exact"] == "1"))
    obs.against_note_text("note claims kind-1 worst residual 2.86e-14",
                          note, r"residual worst\s+`([^`]+)`",
                          g3(max(kind1_res)))
    obs.against_note_text("note claims kind-1 median residual 1.78e-15",
                          note, r"median `([^`]+)`",
                          g3(statistics.median(kind1_res)))
    obs.against_note_int("note claims kind 4 appears in 9 files",
                         note, r"appears in (\d+) files",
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
        obs.against_note_int(f"note claims blocker {name} count", note,
                             pattern,
                             sum(1 for row in seams if row["blocker"] == name))

    # -- population shape -------------------------------------------------
    obs.put("seam rows", len(seams))
    obs.put("files rows", len(files))
    obs.put("unique shas in seams", len(seam_shas))
    obs.put("unique shas in files", len(file_shas))
    obs.put("seam sha set == files sha set", seam_shas == file_shas)
    obs.put("unique paths in seams", len({row["path"] for row in seams}))
    obs.put("seam path set == files path set",
            {row["path"] for row in seams} == {row["path"] for row in files})
    seam_keys = [(row["sha256"], row["face_id"], row["edge_id"])
                 for row in seams]
    obs.put("duplicate (sha,face,edge) keys",
            len(seam_keys) - len(set(seam_keys)))
    obs.put("seam rows with split=dev",
            sum(1 for row in seams if row["split"] == "dev"))
    obs.put("files rows with split=dev",
            sum(1 for row in files if row["split"] == "dev"))

    # -- per-kind tallies -------------------------------------------------
    for kind in KINDS:
        rows = [row for row in seams if row["f1_kind"] == kind]
        residuals = [float(row["residual"]) for row in rows
                     if row["residual"] != ""]
        obs.put(f"kind{kind} seam rows", len(rows))
        obs.put(f"kind{kind} evaluable rows",
                sum(1 for row in rows if row["evaluable"] == "1"))
        obs.put(f"kind{kind} non-evaluable rows",
                sum(1 for row in rows if row["evaluable"] != "1"))
        obs.put(f"kind{kind} exact rows",
                sum(1 for row in rows if row["exact"] == "1"))
        obs.put(f"kind{kind} rows carrying a residual", len(residuals))
        if residuals:
            obs.put(f"kind{kind} worst residual (.12g)", g12(max(residuals)))
            obs.put(f"kind{kind} median residual (.12g)",
                    g12(statistics.median(residuals)))

    # -- residual summary (kind 1 is the only kind with residuals) --------
    obs.put("kind-1 worst residual (.12g)", g12(max(kind1_res)))
    obs.put("kind-1 worst residual headline (3sf)", g3(max(kind1_res)))
    obs.put("kind-1 median residual (.12g)", g12(statistics.median(kind1_res)))
    obs.put("kind-1 median residual headline (3sf)",
            g3(statistics.median(kind1_res)))
    obs.put("kind-1 residuals exactly 0",
            sum(1 for value in kind1_res if value == 0.0))
    obs.put("exact rows with residual above 1e-6 tolerance",
            sum(1 for row in seams
                if row["exact"] == "1" and row["residual"] != ""
                and float(row["residual"]) > TOL))
    obs.put("non-kind-1 rows carrying a residual",
            sum(1 for row in seams
                if row["f1_kind"] != "1" and row["residual"] != ""))

    # -- blocker tally ----------------------------------------------------
    blocker_rows = Counter(row["blocker"] for row in seams)
    for name in BLOCKERS:
        obs.put(f"blocker {name} rows", blocker_rows.get(name, 0))
    obs.put("evaluable rows (blank blocker)", blocker_rows.get("", 0))
    obs.put("blocker counts sum to seam rows", sum(blocker_rows.values()))

    kind_blocker = Counter((row["f1_kind"], row["blocker"]) for row in seams)
    for kind, blocker in KIND_BLOCKERS:
        obs.put(f"kind{kind} blocker {blocker} rows",
                kind_blocker[(kind, blocker)])

    # -- cross-field consistency of the seam rows -------------------------
    obs.put("evaluable rows with empty residual",
            sum(1 for row in seams
                if row["evaluable"] == "1" and row["residual"] == ""))
    obs.put("non-evaluable rows carrying a residual",
            sum(1 for row in seams
                if row["evaluable"] != "1" and row["residual"] != ""))
    obs.put("evaluable rows with a blocker label",
            sum(1 for row in seams
                if row["evaluable"] == "1" and row["blocker"] != ""))
    obs.put("non-evaluable rows with blank blocker",
            sum(1 for row in seams
                if row["evaluable"] != "1" and row["blocker"] == ""))
    obs.put("evaluable rows with n_candidates=2",
            sum(1 for row in seams
                if row["evaluable"] == "1" and row["n_candidates"] == "2"))
    obs.put("kind-1 evaluable-but-not-exact rows",
            sum(1 for row in kind1_rows
                if row["evaluable"] == "1" and row["exact"] != "1"))

    # -- files CSV confronted with the aggregate of its own seam rows -----
    seams_by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        seams_by_sha[row["sha256"]].append(row)

    wrong_by_column: Counter[str] = Counter()
    for frow in files:
        own = seams_by_sha[frow["sha256"]]
        residuals = [float(row["residual"]) for row in own
                     if row["residual"] != ""]
        own_blockers = Counter(row["blocker"] for row in own
                               if row["blocker"] != "")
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
            "median_residual": g12(statistics.median(residuals))
            if residuals else "0",
            "blocker_counts": ";".join(
                f"{name}:{own_blockers[name]}" for name in sorted(own_blockers)),
        }
        wrong = sorted(col for col in recomputed
                       if frow[col] != recomputed[col])
        for col in wrong:
            wrong_by_column[col] += 1
        obs.put(f"files row aggregates recompute ({frow['path']})",
                "ok" if not wrong else "diff:" + ",".join(wrong))
    for col in FILE_COLUMNS:
        obs.put(f"files with {col} mismatch vs seam rows",
                wrong_by_column.get(col, 0))

    # -- face coverage and the kind-4 file population ---------------------
    seam_faces = {(row["sha256"], row["face_id"], row["surface_id"])
                  for row in seams}
    obs.put("distinct faces carrying seam rows", len(seam_faces))
    obs.put("sum of f1_faces in files csv",
            sum(int(row["f1_faces"]) for row in files))
    obs.put("files where seam faces < f1_faces",
            sum(1 for row in files
                if len({(seam["face_id"], seam["surface_id"])
                        for seam in seams_by_sha[row["sha256"]]})
                < int(row["f1_faces"])))
    obs.put("files with any evaluable seam",
            sum(1 for row in files
                if any(seam["evaluable"] == "1"
                       for seam in seams_by_sha[row["sha256"]])))
    kind4_from_seams = len({row["sha256"] for row in seams
                            if row["f1_kind"] == "4"})
    kind4_from_files = sum(1 for row in files
                           if "4" in kind_counts(row["f1_kinds"]))
    obs.put("files with kind-4 seams (seam rows)", kind4_from_seams)
    obs.put("files with kind 4 in f1_kinds (files csv)", kind4_from_files)
    obs.put("kind-4 file count agrees across both CSVs",
            kind4_from_seams == kind4_from_files)

    return obs


def make_check(number: int, category: str, description: str, expected: str,
               observed: str) -> dict[str, str]:
    return {
        "check_id": f"C{number:03d}",
        "category": category,
        "description": description,
        "expected": expected,
        "observed": observed,
        "result": "MATCH" if expected == observed else "MISMATCH",
    }


def prior_value(prior: list[dict[str, str]], fragment: str) -> str:
    for row in prior:
        if fragment in row["description"]:
            return row["observed"]
    raise SystemExit(f"prior recount has no row matching {fragment!r}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=DEFAULT_PRIOR,
                        help="checks CSV of the recount being audited")
    args = parser.parse_args()

    seams = read_rows(SEAMS)
    files = read_rows(FILES)
    note = NOTE.read_text(encoding="utf-8")
    prior = read_rows(args.prior)

    obs = derive(seams, files, note)
    checks: list[dict[str, str]] = []

    # One check per audited row: expected from dyn-395's CSV, observed from
    # the independent derivation above.
    for row in prior:
        if row["category"] == "prior_recount":
            continue
        checks.append(make_check(
            len(checks) + 1, row["category"], row["description"],
            row["expected"], obs.get(row["description"])))

    # The audited recount's verdict, confronted with my own tally.
    audited = [row for row in prior if row["category"] != "prior_recount"]
    audited_tally = Counter(row["result"] for row in audited)
    mine_tally = Counter(row["result"] for row in checks)
    checks.append(make_check(
        len(checks) + 1, "prior_recount", "dyn-395 non-prior checks rows",
        str(len(audited)), str(len(checks))))
    for label in ("MATCH", "MISMATCH", "NOT_VERIFIABLE"):
        checks.append(make_check(
            len(checks) + 1, "prior_recount",
            f"dyn-395 non-prior {label} rows",
            str(audited_tally.get(label, 0)), str(mine_tally.get(label, 0))))

    # Headline values dyn-395 published, confronted with the derivation.
    for fragment, label in (
        ("kind1 worst residual (.12g)", "kind-1 worst residual (.12g)"),
        ("kind1 median residual (.12g)", "kind-1 median residual (.12g)"),
        ("kind2 seam rows", "kind2 seam rows"),
        ("files with kind-4 seams (seam rows)",
         "files with kind-4 seams (seam rows)"),
    ):
        checks.append(make_check(
            len(checks) + 1, "prior_recount",
            f"dyn-395 {fragment} agrees",
            prior_value(prior, fragment), obs.get(label)))

    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(checks)

    wrong = [row for row in checks if row["result"] == "MISMATCH"]
    print("dyn-416 dyn-395 recount: %d seam rows, %d files, %d checks, "
          "%d mismatches" % (len(seams), len(files), len(checks), len(wrong)))
    for row in wrong:
        print("MISMATCH %s: %s (expected %s, observed %s)"
              % (row["check_id"], row["description"], row["expected"],
                 row["observed"]))
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
