#!/usr/bin/env python3
"""Independent recount of dyn-351's recount of dyn-323.

Every figure dyn-351 published is recomputed from the committed source CSVs
(dyn-221, dyn-217, dyn-209, dyn-172, dyn-237, dyn-242, dyn-246, dyn-251),
from dyn-251's and dyn-242's notes and from the committed dyn-130 phase-2
summary and gates.  No aggregate of dyn-351 is reused: its 263 check rows are
only read at the end to join each re-derived figure against what dyn-351
recorded as ``expected`` and as ``observed``, and its headline claims
(263/263 MATCH, dyn-323 CSV byte-identical to dyn-300 and dyn-287) are
re-checked from the files.

Only committed CSV artifacts are read.  The runtime corpus, STEP exports,
JSONL files and held-out v2 are never opened, and no dyn-351 or dyn-323
artifact is written.  dyn-351's CSV and note are still unmerged, so the caller
materializes them with ``git show`` (see ``--dyn351-csv`` / ``--dyn351-note``);
dyn-323's, dyn-300's and dyn-287's CSVs are already in ``main``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
NOTES = ROOT / "docs" / "evidence"

CHAIN = {
    "dyn221": DATA / "dyn-221-dyn217-recount-checks.csv",
    "dyn217": DATA / "dyn-217-dyn209-recount-checks.csv",
    "dyn209": DATA / "dyn-209-dyn172-recount-checks.csv",
    "dyn172": DATA / "dyn-172-wave6-recount-checks.csv",
    "dyn237": DATA / "dyn-237-dyn228-recount-checks.csv",
    "dyn242": DATA / "dyn-242-dyn237-recount-checks.csv",
    "dyn246": DATA / "dyn-246-dyn242-recount-checks.csv",
    "dyn251": DATA / "dyn-251-dyn246-recount-checks.csv",
}
DYN251_NOTE = NOTES / "2026-12-12-dyn-251-dyn246-recount.md"
DYN242_NOTE = NOTES / "2026-12-12-dyn-242-dyn237-recount.md"
DYN323_NOTE = NOTES / "2026-12-13-dyn-323-dyn300-recount.md"
SUMMARY = DATA / "dyn-130-phase2-summary.csv"
GATES = DATA / "dyn-130-phase2-gates.csv"
DYN287_CSV = DATA / "dyn-287-dyn269-recount-checks.csv"
DYN300_CSV = DATA / "dyn-300-dyn287-recount-checks.csv"
DYN323_CSV = DATA / "dyn-323-dyn300-recount-checks.csv"

VERDICTS = frozenset({"MATCH", "MISMATCH", "NOT_VERIFIABLE"})
FIELDS = (
    "check_id", "category", "source", "description", "recomputed",
    "dyn351_expected", "dyn351_observed", "result", "dyn351_check_id",
)
OUT = DATA / "dyn-371-dyn351-recount-checks.csv"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profile(path: Path) -> dict[str, object]:
    """Recompute every structural figure of a checks CSV from the file itself."""
    rows = read_csv(path)
    ids = [row["check_id"] for row in rows]
    verdicts = Counter(row["result"] for row in rows)
    match, mismatch, unverifiable = (
        verdicts["MATCH"], verdicts["MISMATCH"], verdicts["NOT_VERIFIABLE"])
    return {
        "rows": len(rows),
        "ids": len(set(ids)),
        "sequence": ids == [f"C{n:03d}" for n in range(1, len(rows) + 1)],
        "match": match,
        "mismatch": mismatch,
        "unverifiable": unverifiable,
        "partition": match + mismatch + unverifiable,
        "labels": set(verdicts) <= VERDICTS,
        "contradictions": sum(
            1 for row in rows
            if row["result"] == "MATCH" and row["expected"] != row["observed"]),
        "sha256": digest(path),
        "categories": Counter(row["category"] for row in rows),
    }


def summary_count(section: str, key: str) -> int:
    for row in read_csv(SUMMARY):
        if row["section"] == section and row["key"] == key:
            return int(row["phase2_count"])
    raise KeyError(f"{section}/{key}")


def gate_measured(key: str) -> int:
    for row in read_csv(GATES):
        if row["key"] == key:
            return int(row["measured"])
    raise KeyError(key)


def dyn242_note_gate(key: str) -> int | None:
    """Read the gate value dyn-242's note publishes for ``gateN/key``."""
    pattern = rf"\| `gate\d/{re.escape(key)}` \| (\d+) \|"
    hit = re.search(pattern, DYN242_NOTE.read_text(encoding="utf-8"))
    return int(hit.group(1)) if hit else None


def norm(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def measure() -> dict[str, object]:
    """All figures re-derived from the committed source files."""
    files = {name: profile(path) for name, path in CHAIN.items()}
    gate_rows = read_csv(GATES)
    gates = {
        "rows": len(gate_rows),
        "passed": sum(1 for row in gate_rows if row["passed"] == "1"),
        "sha256": digest(GATES),
    }
    headline = {
        "frame_unaligned": summary_count("unmatched_reason", "frame_unaligned"),
        "offset_plus_angle": (
            summary_count("unmatched_reason", "offset_or_radius_mismatch")
            + summary_count("unmatched_reason", "angle_mismatch")),
        "steps_over_50_halfcyl": summary_count("verdict", "steps_over_50_halfcyl"),
    }
    measured = {
        "frame_unaligned": gate_measured("frame_unaligned"),
        "offset_plus_angle": gate_measured("offset_plus_angle"),
        "steps_over_50_halfcyl": gate_measured("steps_over_50_halfcyl"),
    }
    return {"files": files, "gates": gates, "headline": headline, "measured": measured}


# Longest/most specific description prefix first: every checks-CSV figure.
FIELD_PREFIXES = (
    ("MATCH rows agree on expected/observed", "contradictions"),
    ("MATCH + MISMATCH + NOT_VERIFIABLE", "partition"),
    ("only documented verdict labels", "labels"),
    ("unique check_id values", "ids"),
    ("check_id sequence", "sequence"),
    ("consecutive C001..Cnnn IDs", "sequence"),
    ("verdicts partition", "partition"),
    ("MATCH rows equal row count", "match"),
    ("total check rows", "rows"),
    ("CSV rows", "rows"),
    ("MATCH rows", "match"),
    ("MISMATCH rows", "mismatch"),
    ("NOT_VERIFIABLE rows", "unverifiable"),
    ("source CSV SHA-256", "sha256"),
)

JOIN_TARGET = {
    "dyn237_join": "dyn237",
    "dyn221_join": "dyn221",
    "dyn217_join": "dyn217",
    "dyn209_join": "dyn209",
    "dyn172_join": "dyn172",
}

# Group membership documented by dyn-251 in
# scripts/triage/audit_dyn251_dyn246_recount.py (DYN246_CATEGORY_GROUPS).
DYN246_GROUPS = {
    "artifact+verdicts of dyn-242": (
        "dyn237_artifact", "dyn237_verdict_recount", "dyn237_category_recount"),
    "join against dyn-237 CSV": ("dyn237_join",),
    "dyn-237 note claims": ("note_claims",),
    "direct join against dyn-221": ("dyn221_direct_join", "dyn221_category_join"),
    "join against dyn-217/dyn-209/dyn-172": (
        "dyn217_verdict_recount", "dyn209_verdict_recount", "dyn172_verdict_recount"),
    "gate rows": ("gate_recount",),
    "gates hash": ("input_integrity",),
}

GATE_LABEL = {
    "gate1/frame_unaligned": "frame_unaligned",
    "gate2/offset_plus_angle": "offset_plus_angle",
    "gate3/steps_over_50_halfcyl": "steps_over_50_halfcyl",
}


def field_of(description: str) -> str | None:
    for prefix, field in FIELD_PREFIXES:
        if description.startswith(prefix):
            return field
    return None


def note_needles(m: dict, *, named_headline: bool = False) -> dict[str, str]:
    """Needles for dyn-251's note; ``named_headline`` for dyn-351's note, which
    names dyn-251 and dyn-246 where dyn-251's own note does not."""
    f, head = m["files"], m["headline"]
    dyn251 = (f"dyn-251: **{f['dyn251']['rows']} filas = {f['dyn251']['match']} MATCH"
              if named_headline else
              f"{f['dyn251']['rows']} comprobaciones: {f['dyn251']['match']} MATCH")
    dyn246 = (f"dyn-246: **{f['dyn246']['rows']} filas = {f['dyn246']['match']} MATCH"
              if named_headline else
              f"{f['dyn246']['rows']} filas: {f['dyn246']['match']}/{f['dyn246']['rows']} MATCH")
    return {
        "dyn-251 headline": dyn251,
        "dyn-246 headline": dyn246,
        "dyn-221 headline": f"dyn-221: **{f['dyn221']['rows']} filas = {f['dyn221']['match']} MATCH",
        "dyn-217 headline": (
            f"dyn-217: **{f['dyn217']['rows']} filas = {f['dyn217']['match']} MATCH / "
            f"{f['dyn217']['mismatch']} MISMATCH / {f['dyn217']['unverifiable']} NOT_VERIFIABLE"),
        "dyn-209 headline": (
            f"dyn-209: **{f['dyn209']['rows']} filas = {f['dyn209']['match']} MATCH / "
            f"{f['dyn209']['mismatch']} MISMATCH / {f['dyn209']['unverifiable']} NOT_VERIFIABLE"),
        "dyn-172 headline": (
            f"dyn-172: **{f['dyn172']['rows']} filas = {f['dyn172']['match']} MATCH / "
            f"{f['dyn172']['mismatch']} MISMATCH / {f['dyn172']['unverifiable']} NOT_VERIFIABLE"),
        "dyn-237 headline": f"**{f['dyn237']['rows']} filas: {f['dyn237']['match']}/{f['dyn237']['rows']} MATCH",
        "dyn-242 headline": f"**{f['dyn242']['rows']} filas: {f['dyn242']['match']}/{f['dyn242']['rows']} MATCH",
        "dyn-237 hash": f"`{str(f['dyn237']['sha256'])[:8]}",
        "dyn-242 hash": f"`{str(f['dyn242']['sha256'])[:8]}",
        "frame_unaligned": f"`frame_unaligned` **{head['frame_unaligned']}**",
        "offset_plus_angle": f"`offset_plus_angle` **{head['offset_plus_angle']}**",
        "steps_over_50_halfcyl": f"`steps_over_50_halfcyl` **{head['steps_over_50_halfcyl']}**",
    }


def derive(row: dict[str, str], m: dict, needles: dict[str, str],
           p323: dict, dyn323_note: str) -> object:
    """Recompute, from the source files, the value dyn-351's row is about."""
    category, description = row["category"], row["description"]
    files, gates = m["files"], m["gates"]
    head, measured = m["headline"], m["measured"]

    if category == "dyn251_artifact":
        if description.startswith("checks CSV present"):
            return CHAIN["dyn251"].is_file()
        if description.startswith("note present"):
            return DYN251_NOTE.is_file()
    elif category in ("dyn251_structure", "dyn246_structure"):
        field = field_of(description)
        if field:
            target = "dyn251" if category == "dyn251_structure" else "dyn246"
            return files[target][field]
    elif category == "dyn251_category":
        return sum(files["dyn251"]["categories"].values())
    elif category == "dyn246_artifact":
        return files["dyn246"]["sha256"]
    elif category == "dyn242_recount":
        field = field_of(description)
        if field:
            return files["dyn242"][field]
    elif category in JOIN_TARGET:
        field = field_of(description)
        if field:
            return files[JOIN_TARGET[category]][field]
    elif category == "dyn246_category":
        group = next((name for name in DYN246_GROUPS
                      if description.startswith(f"rows in group {name}")), None)
        if group is not None:
            return sum(files["dyn246"]["categories"][c] for c in DYN246_GROUPS[group])
    elif category == "dyn242_category_recount":
        name = description[len("rows in category "):].split(":")[0]
        return files["dyn242"]["categories"][name]
    elif category == "dyn221_category_join":
        name = description[len("rows in category "):].split(" recorded")[0]
        return files["dyn221"]["categories"][name]
    elif category == "dyn251_note_claim":
        label = description[len("note states "):]
        return needles[label] in norm(DYN251_NOTE)
    elif category == "input_integrity":
        if description.startswith("dyn-237"):
            return files["dyn237"]["sha256"]
        if description.startswith("dyn-242"):
            return files["dyn242"]["sha256"]
        if description.startswith("gates CSV"):
            return gates["sha256"]
    elif category == "gate_recount":
        if description == "gate row count":
            return gates["rows"]
        if description == "passing gate rows":
            return gates["passed"]
        for label, key in GATE_LABEL.items():
            if description.startswith(label):
                value = head[key]
                if "measured in gates CSV" in description and measured[key] != value:
                    return f"{value} (gates CSV measured {measured[key]})"
                if "recorded by dyn-242" in description:
                    recorded = dyn242_note_gate(key)
                    if recorded != value:
                        return f"{value} (dyn-242 note records {recorded})"
                return value
    elif category == "dyn323_headline":
        if description.startswith("dyn-323 checks CSV rows"):
            return p323["rows"]
        if description.startswith("dyn-323 checks CSV MATCH rows"):
            return p323["match"]
        if description.startswith("dyn-323 checks CSV MISMATCH rows"):
            return p323["mismatch"]
        if description.startswith("dyn-323 checks CSV NOT_VERIFIABLE rows"):
            return p323["unverifiable"]
        if description.startswith("dyn-323 checks CSV unique check_id"):
            return p323["ids"]
        if description.startswith("dyn-323 checks CSV sequence"):
            return p323["sequence"]
        sha323, sha300, sha287 = (
            p323["sha256"], digest(DYN300_CSV), digest(DYN287_CSV))
        if description.startswith("dyn-323 checks CSV sha256 equals dyn-300"):
            return sha323 if sha323 == sha300 else f"{sha323} != {sha300}"
        if description.startswith("dyn-300 CSV sha256 equals dyn-287"):
            return sha300 if sha300 == sha287 else f"{sha300} != {sha287}"
        if description.startswith("dyn-323 checks CSV sha256 equals dyn-287"):
            return sha323 if sha323 == sha287 else f"{sha323} != {sha287}"
        claim = description[len("dyn-323 note states "):]
        return dyn323_headline_needle(claim, m, p323) in dyn323_note
    raise KeyError(f"unmapped dyn-351 row: {category} / {description}")


def dyn323_headline_needle(claim: str, m: dict, p323: dict) -> str:
    f, head = m["files"], m["headline"]
    needles = {
        "dyn-300 244/244": (
            f"**{p323['rows']} filas: {p323['match']} MATCH / "
            f"{p323['mismatch']} MISMATCH / {p323['unverifiable']} NOT_VERIFIABLE**"),
        "audit CSV 244/244": f"**{p323['rows']} comprobaciones: {p323['match']} MATCH",
        "shared hash prefix": f"`{str(p323['sha256'])[:8]}",
        "dyn-251 headline": f"dyn-251: **{f['dyn251']['rows']} filas = {f['dyn251']['match']} MATCH",
        "dyn-246 headline": f"dyn-246: **{f['dyn246']['rows']} filas = {f['dyn246']['match']} MATCH",
        "dyn-237 headline": f"**{f['dyn237']['rows']} filas: {f['dyn237']['match']}/{f['dyn237']['rows']} MATCH",
        "dyn-242 headline": f"**{f['dyn242']['rows']} filas: {f['dyn242']['match']}/{f['dyn242']['rows']} MATCH",
        "frame_unaligned": f"`frame_unaligned` **{head['frame_unaligned']}**",
        "offset_plus_angle": f"`offset_plus_angle` **{head['offset_plus_angle']}**",
        "steps_over_50_halfcyl": f"`steps_over_50_halfcyl` **{head['steps_over_50_halfcyl']}**",
    }
    return needles[claim]


def published_headline(note: str) -> dict[str, str]:
    """The audit headline dyn-351's note publishes, parsed back from the note."""
    hit = re.search(
        r"(\d+) comprobaciones: (\d+) MATCH / (\d+) MISMATCH / (\d+) NOT_VERIFIABLE",
        note)
    if not hit:
        return {}
    rows, match, mismatch, unverifiable = hit.groups()
    return {"rows": rows, "match": match, "mismatch": mismatch,
            "unverifiable": unverifiable}


def headline_rows(args: argparse.Namespace, m: dict) -> list[dict[str, str]]:
    """dyn-351's own headline claims, re-checked from the files."""
    p351 = profile(args.dyn351_csv)
    sha351 = p351["sha256"]
    sha323 = digest(DYN323_CSV)
    sha300 = digest(DYN300_CSV)
    sha287 = digest(DYN287_CSV)
    note = norm(args.dyn351_note)
    published = published_headline(note)
    needles = note_needles(m, named_headline=True)

    claims = [
        ("dyn-351 checks CSV rows", published.get("rows"), p351["rows"]),
        ("dyn-351 checks CSV MATCH rows", published.get("match"), p351["match"]),
        ("dyn-351 checks CSV MISMATCH rows", published.get("mismatch"), p351["mismatch"]),
        ("dyn-351 checks CSV NOT_VERIFIABLE rows",
         published.get("unverifiable"), p351["unverifiable"]),
        ("dyn-351 checks CSV unique check_id values equal row count",
         p351["rows"], p351["ids"]),
        ("dyn-351 checks CSV sequence is C001..Cnnn", True, p351["sequence"]),
        ("dyn-351 note states checks CSV hash prefix", True, f"`{sha351[:8]}" in note),
        ("dyn-323 CSV sha256 equals dyn-300 CSV sha256", sha323, sha300),
        ("dyn-300 CSV sha256 equals dyn-287 CSV sha256", sha300, sha287),
        ("dyn-323 CSV sha256 equals dyn-287 CSV sha256", sha323, sha287),
    ]
    for label, needle in needles.items():
        if label in ("dyn-251 headline", "dyn-246 headline", "dyn-221 headline",
                     "dyn-217 headline", "dyn-209 headline", "dyn-172 headline",
                     "dyn-237 headline", "dyn-242 headline"):
            claims.append((f"dyn-351 note states {label}", True, needle in note))
    for label in ("frame_unaligned", "offset_plus_angle", "steps_over_50_halfcyl"):
        claims.append((f"dyn-351 note states {label}", True, needles[label] in note))

    rows = []
    for description, expected, observed in claims:
        expected_s = "" if expected is None else str(expected)
        observed_s = str(observed)
        rows.append({
            "check_id": "",
            "category": "dyn351_headline",
            "source": str(args.dyn351_csv),
            "description": description,
            "recomputed": observed_s,
            "dyn351_expected": expected_s,
            "dyn351_observed": expected_s,
            "result": "MATCH" if expected_s == observed_s else "MISMATCH",
            "dyn351_check_id": "",
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn351-csv", type=Path,
                        default=Path("/tmp/opencode/dyn371/dyn-351-checks.csv"))
    parser.add_argument("--dyn351-note", type=Path,
                        default=Path("/tmp/opencode/dyn371/dyn-351-note.md"))
    parser.add_argument("--dyn323-csv", type=Path, default=DYN323_CSV)
    parser.add_argument("--dyn323-note", type=Path, default=DYN323_NOTE)
    parser.add_argument("--dyn300-csv", type=Path, default=DYN300_CSV)
    parser.add_argument("--dyn287-csv", type=Path, default=DYN287_CSV)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="verify the existing output instead of writing it")
    args = parser.parse_args()

    m = measure()
    needles = note_needles(m)
    p323 = profile(args.dyn323_csv)
    dyn323_note = norm(args.dyn323_note)

    rows: list[dict[str, str]] = []
    for row in read_csv(args.dyn351_csv):
        mine = str(derive(row, m, needles, p323, dyn323_note))
        expected, observed = row["expected"], row["observed"]
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "category": row["category"],
            "source": row["source"],
            "description": row["description"],
            "recomputed": mine,
            "dyn351_expected": expected,
            "dyn351_observed": observed,
            "result": "MATCH" if expected == mine and observed == mine else "MISMATCH",
            "dyn351_check_id": row["check_id"],
        })
    for extra in headline_rows(args, m):
        extra["check_id"] = f"C{len(rows) + 1:03d}"
        rows.append(extra)

    if args.check:
        if not args.out.is_file():
            print(f"missing output: {args.out}")
            return 1
        existing = read_csv(args.out)
        if existing == rows:
            print(f"output up to date: {args.out}")
            return 0
        print(f"output differs: {args.out}")
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    verdicts = Counter(row["result"] for row in rows)
    print(f"checks={len(rows)} matches={verdicts['MATCH']} "
          f"mismatches={verdicts['MISMATCH']} not_verifiable={verdicts['NOT_VERIFIABLE']}")
    for name in CHAIN:
        f = m["files"][name]
        print(f"{name}: rows={f['rows']} MATCH={f['match']} MISMATCH={f['mismatch']} "
              f"NOT_VERIFIABLE={f['unverifiable']}")
    head = m["headline"]
    print(f"gates: frame_unaligned={head['frame_unaligned']} "
          f"offset_plus_angle={head['offset_plus_angle']} "
          f"steps_over_50_halfcyl={head['steps_over_50_halfcyl']}")
    print(f"checks CSV sha256={digest(args.out)}")
    print(f"dyn-323 CSV sha256={digest(args.dyn323_csv)}")
    print(f"dyn-300 CSV sha256={digest(args.dyn300_csv)}")
    print(f"dyn-287 CSV sha256={digest(args.dyn287_csv)} dyn323==dyn300==dyn287="
          f"{digest(args.dyn323_csv) == digest(args.dyn300_csv) == digest(args.dyn287_csv)}")
    return 1 if verdicts["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
