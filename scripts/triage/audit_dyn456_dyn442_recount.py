#!/usr/bin/env python3
"""Independent recount of dyn-442's recount of dyn-416 (ticket dyn-456).

Every audited figure is re-derived here from the committed per-seam rows
(``dyn-140-f1-shadow-seams.csv``), the per-file rows
(``dyn-140-f1-shadow-files.csv``) and the census note itself.  dyn-442's
checks CSV is opened only afterwards, as the list of expectations to
confront; none of its published aggregates is an input of the derivation.

CSV-only: no corpus payloads, no STEP output, no JSONL, no held-out v2.
No dyn-140/dyn-271/dyn-297/dyn-301/dyn-321/dyn-334/dyn-395/dyn-416/dyn-442
artifact is modified.

Run while dyn-442's PR is still unmerged::

    git show origin/fleet/dyn-442-dyn416-recount:docs/evidence/data/dyn-442-dyn416-recount-checks.csv > /tmp/dyn-442-checks.csv
    python3 scripts/triage/audit_dyn456_dyn442_recount.py --prior /tmp/dyn-442-checks.csv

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

SEAMS_CSV = DATA / "dyn-140-f1-shadow-seams.csv"
FILES_CSV = DATA / "dyn-140-f1-shadow-files.csv"
CENSUS_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"
DEFAULT_PRIOR = DATA / "dyn-442-dyn416-recount-checks.csv"
OUT_CSV = DATA / "dyn-456-dyn442-recount-checks.csv"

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
KIND_BLOCKER_PAIRS = (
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
FILE_AGGREGATE_COLUMNS = (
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
CHECK_FIELDS = ("check_id", "category", "description", "expected", "observed",
                "result")


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def short12(value: float) -> str:
    return f"{value:.12g}"


def short3(value: float) -> str:
    return f"{value:.3g}"


def kind_counts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for chunk in text.split(";"):
        if chunk:
            kind, number = chunk.split(":")
            counts[kind] = int(number)
    return counts


class Observations:
    """Exact description -> re-derived value; a repeat is a bug."""

    def __init__(self) -> None:
        self.by_description: dict[str, str] = {}

    def put(self, description: str, value: object) -> None:
        if description in self.by_description:
            raise SystemExit(f"duplicate observation: {description!r}")
        self.by_description[description] = str(value)

    def get(self, description: str) -> str:
        if description not in self.by_description:
            raise SystemExit(f"no observation for {description!r}")
        return self.by_description[description]


def note_match(note: str, pattern: str) -> str:
    found = re.search(pattern, note, re.DOTALL)
    if found is None:
        raise SystemExit(f"census note no longer matches {pattern!r}")
    return found.group(1)


def note_count(note: str, pattern: str) -> int:
    return int(note_match(note, pattern).replace(",", ""))


def put_note_int(obs: Observations, description: str, note: str,
                 pattern: str, actual: int) -> None:
    claimed = note_count(note, pattern)
    obs.put(description, actual if claimed == actual else f"diff:note={claimed}")


def put_note_text(obs: Observations, description: str, note: str,
                  pattern: str, actual: str) -> None:
    claimed = note_match(note, pattern)
    obs.put(description, actual if claimed == actual else f"diff:note={claimed}")


def derive(seams: list[dict[str, str]], files: list[dict[str, str]],
           note: str) -> Observations:
    """Recompute every audited figure straight from the source rows."""
    obs = Observations()

    # Fingerprints of the three source artifacts.
    obs.put("seams csv sha256", digest(SEAMS_CSV))
    obs.put("files csv sha256", digest(FILES_CSV))
    obs.put("census note sha256", digest(CENSUS_NOTE))

    seam_shas = {row["sha256"] for row in seams}
    file_shas = {row["sha256"] for row in files}
    kind1 = [row for row in seams if row["f1_kind"] == "1"]
    kind1_residuals = [float(row["residual"]) for row in kind1
                       if row["residual"] != ""]

    # What the census note claims, confronted with the raw rows.
    put_note_int(obs, "note claims 84 parts with a 0xf1 winner body", note,
                 r"winning E5 body contains at\nleast one 0xf1 surface \((\d+) parts\)",
                 len(seam_shas))
    put_note_int(obs, "note claims 84 files with a 0xf1 winner body", note,
                 r"winner body: \*\*(\d+)\*\*", len(files))
    put_note_int(obs, "note claims 3272 seam edges on 0xf1 faces", note,
                 r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*", len(seams))
    put_note_int(obs, "note claims 56 kind-1 evaluable seams, all exact", note,
                 r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
                 sum(1 for row in kind1 if row["evaluable"] == "1"))
    put_note_int(obs, "note claims all kind-1 evaluable seams exact (56/56)",
                 note, r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
                 sum(1 for row in kind1 if row["exact"] == "1"))
    put_note_text(obs, "note claims kind-1 worst residual 2.86e-14", note,
                  r"residual worst\s+`([^`]+)`", short3(max(kind1_residuals)))
    put_note_text(obs, "note claims kind-1 median residual 1.78e-15", note,
                  r"median `([^`]+)`", short3(statistics.median(kind1_residuals)))
    put_note_int(obs, "note claims kind 4 appears in 9 files", note,
                 r"appears in (\d+) files",
                 len({row["sha256"] for row in seams if row["f1_kind"] == "4"}))
    note_blocker = {
        "not-evaluable": r"`not-evaluable`[^)]*\):\s*([\d,]+)",
        "torus-path-kind2": r"`torus-path-kind2`: ([\d,]+)",
        "corner-patch-kind3": r"`corner-patch-kind3`: ([\d,]+)",
        "tail-0x29": r"`tail-0x29`: ([\d,]+)",
        "edge-ref-shape": r"`edge-ref-shape`: ([\d,]+)",
        "missing-records": r"`missing-records`: ([\d,]+)",
        "curve-refs": r"`curve-refs`: ([\d,]+)",
    }
    for blocker, pattern in note_blocker.items():
        put_note_int(obs, f"note claims blocker {blocker} count", note, pattern,
                     sum(1 for row in seams if row["blocker"] == blocker))

    # Shape of the population.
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

    # Tallies per f1 kind.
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
            obs.put(f"kind{kind} worst residual (.12g)",
                    short12(max(residuals)))
            obs.put(f"kind{kind} median residual (.12g)",
                    short12(statistics.median(residuals)))

    # Residual summary.
    obs.put("kind-1 worst residual (.12g)", short12(max(kind1_residuals)))
    obs.put("kind-1 worst residual headline (3sf)",
            short3(max(kind1_residuals)))
    obs.put("kind-1 median residual (.12g)",
            short12(statistics.median(kind1_residuals)))
    obs.put("kind-1 median residual headline (3sf)",
            short3(statistics.median(kind1_residuals)))
    obs.put("kind-1 residuals exactly 0",
            sum(1 for value in kind1_residuals if value == 0.0))
    obs.put("exact rows with residual above 1e-6 tolerance",
            sum(1 for row in seams
                if row["exact"] == "1" and row["residual"] != ""
                and float(row["residual"]) > TOLERANCE))
    obs.put("non-kind-1 rows carrying a residual",
            sum(1 for row in seams
                if row["f1_kind"] != "1" and row["residual"] != ""))

    # Blocker tally, global and per kind.
    blocker_rows = Counter(row["blocker"] for row in seams)
    for blocker in BLOCKERS:
        obs.put(f"blocker {blocker} rows", blocker_rows.get(blocker, 0))
    obs.put("evaluable rows (blank blocker)", blocker_rows.get("", 0))
    obs.put("blocker counts sum to seam rows", sum(blocker_rows.values()))
    kind_blocker = Counter((row["f1_kind"], row["blocker"]) for row in seams)
    for kind, blocker in KIND_BLOCKER_PAIRS:
        obs.put(f"kind{kind} blocker {blocker} rows",
                kind_blocker[(kind, blocker)])

    # Cross-field consistency inside the seam rows.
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
            sum(1 for row in kind1
                if row["evaluable"] == "1" and row["exact"] != "1"))

    # Each files.csv row confronted with the aggregate of its own seam rows.
    seams_by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        seams_by_sha[row["sha256"]].append(row)

    column_mismatches: Counter[str] = Counter()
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
            "worst_residual": short12(max(residuals)) if residuals else "0",
            "median_residual": short12(statistics.median(residuals))
            if residuals else "0",
            "blocker_counts": ";".join(
                f"{blocker}:{own_blockers[blocker]}"
                for blocker in sorted(own_blockers)),
        }
        wrong = sorted(column for column in recomputed
                       if frow[column] != recomputed[column])
        for column in wrong:
            column_mismatches[column] += 1
        obs.put(f"files row aggregates recompute ({frow['path']})",
                "ok" if not wrong else "diff:" + ",".join(wrong))
    for column in FILE_AGGREGATE_COLUMNS:
        obs.put(f"files with {column} mismatch vs seam rows",
                column_mismatches.get(column, 0))

    # Face coverage and the kind-4 file population.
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
    kind4_seams = len({row["sha256"] for row in seams
                       if row["f1_kind"] == "4"})
    kind4_files = sum(1 for row in files
                      if "4" in kind_counts(row["f1_kinds"]))
    obs.put("files with kind-4 seams (seam rows)", kind4_seams)
    obs.put("files with kind 4 in f1_kinds (files csv)", kind4_files)
    obs.put("kind-4 file count agrees across both CSVs",
            kind4_seams == kind4_files)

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


def prior_value(prior: list[dict[str, str]], description: str) -> str:
    for row in prior:
        if row["description"] == description:
            return row["observed"]
    raise SystemExit(f"prior recount has no row {description!r}")


def prior_label(prior: list[dict[str, str]]) -> str:
    for row in prior:
        if row["category"] == "prior_recount":
            return row["description"].split(" non-prior checks rows")[0]
    raise SystemExit("prior recount has no prior_recount block")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=DEFAULT_PRIOR,
                        help="checks CSV of the recount being audited")
    args = parser.parse_args()

    seams = load_csv(SEAMS_CSV)
    files = load_csv(FILES_CSV)
    note = CENSUS_NOTE.read_text(encoding="utf-8")
    prior = load_csv(args.prior)

    derived = derive(seams, files, note)
    checks: list[dict[str, str]] = []

    # One check per audited row: expected from dyn-442's CSV, observed from
    # the re-derivation above.
    for row in prior:
        if row["category"] == "prior_recount":
            continue
        checks.append(make_check(
            len(checks) + 1, row["category"], row["description"],
            row["expected"], derived.get(row["description"])))

    # The audited recount's own verdict, confronted with this tally.
    audited = [row for row in prior if row["category"] != "prior_recount"]
    audited_tally = Counter(row["result"] for row in audited)
    my_tally = Counter(row["result"] for row in checks)
    label = prior_label(prior)
    checks.append(make_check(
        len(checks) + 1, "prior_recount", f"{label} non-prior checks rows",
        str(len(audited)), str(len(checks))))
    for verdict in ("MATCH", "MISMATCH", "NOT_VERIFIABLE"):
        checks.append(make_check(
            len(checks) + 1, "prior_recount",
            f"{label} non-prior {verdict} rows",
            str(audited_tally.get(verdict, 0)), str(my_tally.get(verdict, 0))))

    # Headline values dyn-442 published, confronted with the derivation.
    headline_agreements = (
        ("kind1 worst residual (.12g)", "kind-1 worst residual (.12g)",
         "kind-1 worst residual (.12g)"),
        ("kind1 median residual (.12g)", "kind-1 median residual (.12g)",
         "kind-1 median residual (.12g)"),
        ("kind2 seam rows", "kind2 seam rows", "kind2 seam rows"),
        ("files with kind-4 seams (seam rows)",
         "files with kind-4 seams (seam rows)",
         "files with kind-4 seams (seam rows)"),
    )
    for published_label, prior_row, rederived in headline_agreements:
        checks.append(make_check(
            len(checks) + 1, "prior_recount",
            f"{label} {published_label} agrees",
            prior_value(prior, prior_row), derived.get(rederived)))

    with OUT_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS,
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(checks)

    mismatches = [row for row in checks if row["result"] == "MISMATCH"]
    print("dyn-456 dyn-442 recount: %d seam rows, %d files, %d checks, "
          "%d mismatches" % (len(seams), len(files), len(checks),
                             len(mismatches)))
    for row in mismatches:
        print("MISMATCH %s: %s (expected %s, observed %s)"
              % (row["check_id"], row["description"], row["expected"],
                 row["observed"]))
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
