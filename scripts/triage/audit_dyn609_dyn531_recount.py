#!/usr/bin/env python3
"""Independent recount of dyn-531's recount of dyn-511.

Every figure is re-derived from committed source files: the checks CSVs of
dyn-221, dyn-217, dyn-209, dyn-172, dyn-237, dyn-242, dyn-246 and dyn-251,
the dyn-251, dyn-242, dyn-323 and dyn-351 notes, and the committed
dyn-130 phase-2 summary and gates.  No aggregate of dyn-531 is reused: its
check rows are read only at the end, to join each re-derived value against
the seven inherited dyn-511 columns and against dyn-531's own verdict.

Only committed CSV artifacts and notes are read.  The runtime corpus, STEP
exports, JSONL files and held-out v2 are never opened, and no dyn-531 or
dyn-511 artifact is written.  dyn-531's CSV and note are not merged, so the
caller materializes them with ``git show`` (see ``--dyn531-csv`` and
``--dyn531-note``).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence"
DATA = EVIDENCE / "data"

CHAIN = {
    "dyn221": "dyn-221-dyn217-recount-checks.csv",
    "dyn217": "dyn-217-dyn209-recount-checks.csv",
    "dyn209": "dyn-209-dyn172-recount-checks.csv",
    "dyn172": "dyn-172-wave6-recount-checks.csv",
    "dyn237": "dyn-237-dyn228-recount-checks.csv",
    "dyn242": "dyn-242-dyn237-recount-checks.csv",
    "dyn246": "dyn-246-dyn242-recount-checks.csv",
    "dyn251": "dyn-251-dyn246-recount-checks.csv",
}
DYN251_NOTE = EVIDENCE / "2026-12-12-dyn-251-dyn246-recount.md"
DYN242_NOTE = EVIDENCE / "2026-12-12-dyn-242-dyn237-recount.md"
DYN323_NOTE = EVIDENCE / "2026-12-13-dyn-323-dyn300-recount.md"
DYN351_NOTE = EVIDENCE / "2026-12-13-dyn-351-dyn323-recount.md"
SUMMARY = DATA / "dyn-130-phase2-summary.csv"
GATES = DATA / "dyn-130-phase2-gates.csv"

DYN287_CSV = DATA / "dyn-287-dyn269-recount-checks.csv"
DYN300_CSV = DATA / "dyn-300-dyn287-recount-checks.csv"
DYN323_CSV = DATA / "dyn-323-dyn300-recount-checks.csv"
DYN351_CSV = DATA / "dyn-351-dyn323-recount-checks.csv"
DYN371_CSV = DATA / "dyn-371-dyn351-recount-checks.csv"
DYN408_CSV = DATA / "dyn-408-dyn371-recount-checks.csv"
DYN436_CSV = DATA / "dyn-436-dyn408-recount-checks.csv"
DYN464_CSV = DATA / "dyn-464-dyn436-recount-checks.csv"

OUT = DATA / "dyn-609-dyn531-recount-checks.csv"

VERDICTS = frozenset({"MATCH", "MISMATCH", "NOT_VERIFIABLE"})

# Seven columns dyn-531 inherited from dyn-511; a row is accepted only when
# the re-derived figure equals all of them.
INHERITED = (
    "dyn511_recomputed", "dyn464_recomputed", "dyn436_recomputed",
    "dyn408_recomputed", "dyn371_recorded", "dyn351_expected",
    "dyn351_observed",
)
OUT_FIELDS = (
    "check_id", "dyn531_check_id", "category", "source", "description",
    "dyn609_recomputed",
) + INHERITED + (
    "dyn531_recomputed", "dyn531_result", "dyn511_result", "result",
)

# Suffixes that only name which recorded columns a join row exercises.
JOIN_SUFFIXES = (
    ": dyn-246 expected equals independent recount",
    ": dyn-246 observed equals independent recount",
    ": dyn-242 observed equals independent recount",
)

# Longest prefix first: "MATCH rows agree ..." must win over "MATCH rows".
PROFILE_FIELDS = (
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

PROFILE_TARGET = {
    "dyn251_structure": "dyn251",
    "dyn246_structure": "dyn246",
    "dyn242_recount": "dyn242",
    "dyn237_join": "dyn237",
    "dyn221_join": "dyn221",
    "dyn217_join": "dyn217",
    "dyn209_join": "dyn209",
    "dyn172_join": "dyn172",
}

# Group membership documented by dyn-251 for dyn-246's categories.
DYN246_GROUPS = {
    "artifact+verdicts of dyn-242": (
        "dyn237_artifact", "dyn237_verdict_recount", "dyn237_category_recount"),
    "join against dyn-237 CSV": ("dyn237_join",),
    "dyn-237 note claims": ("note_claims",),
    "direct join against dyn-221": ("dyn221_direct_join", "dyn221_category_join"),
    "join against dyn-217/dyn-209/dyn-172": (
        "dyn217_verdict_recount", "dyn209_verdict_recount",
        "dyn172_verdict_recount"),
    "gate rows": ("gate_recount",),
    "gates hash": ("input_integrity",),
}

GATE_KEYS = {
    "gate1/frame_unaligned": "frame_unaligned",
    "gate2/offset_plus_angle": "offset_plus_angle",
    "gate3/steps_over_50_halfcyl": "steps_over_50_halfcyl",
}


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def same(left: str, right: str) -> str:
    return left if left == right else f"{left} != {right}"


def profile(path: Path) -> dict[str, object]:
    """Recompute a checks CSV's structural figures from the file itself."""
    rows = read_rows(path)
    ids = [row["check_id"] for row in rows]
    tally = Counter(row["result"] for row in rows)
    return {
        "rows": len(rows),
        "ids": len(set(ids)),
        "sequence": ids == [f"C{n:03d}" for n in range(1, len(rows) + 1)],
        "match": tally["MATCH"],
        "mismatch": tally["MISMATCH"],
        "unverifiable": tally["NOT_VERIFIABLE"],
        "partition": tally["MATCH"] + tally["MISMATCH"] + tally["NOT_VERIFIABLE"],
        "labels": set(tally) <= VERDICTS,
        "contradictions": sum(
            1 for row in rows
            if row["result"] == "MATCH"
            and "expected" in row and "observed" in row
            and row["expected"] != row["observed"]),
        "sha256": sha256(path),
        "categories": Counter(row["category"] for row in rows),
    }


def summary_count(section: str, key: str) -> int:
    for row in read_rows(SUMMARY):
        if row["section"] == section and row["key"] == key:
            return int(row["phase2_count"])
    raise KeyError(f"{section}/{key}")


def gate_measured(key: str) -> int:
    for row in read_rows(GATES):
        if row["key"] == key:
            return int(row["measured"])
    raise KeyError(key)


def measure() -> dict[str, object]:
    """All facts re-derived from the committed source files."""
    files = {name: profile(DATA / filename) for name, filename in CHAIN.items()}
    gate_rows = read_rows(GATES)
    headline = {
        "frame_unaligned": summary_count("unmatched_reason", "frame_unaligned"),
        "offset_plus_angle": (
            summary_count("unmatched_reason", "offset_or_radius_mismatch")
            + summary_count("unmatched_reason", "angle_mismatch")),
        "steps_over_50_halfcyl": summary_count("verdict", "steps_over_50_halfcyl"),
    }
    return {
        "files": files,
        "gates": {
            "rows": len(gate_rows),
            "passed": sum(1 for row in gate_rows if row["passed"] == "1"),
            "sha256": sha256(GATES),
        },
        "headline": headline,
        "measured": {key: gate_measured(key) for key in headline},
    }


def without_join_suffix(description: str) -> str:
    for suffix in JOIN_SUFFIXES:
        if description.endswith(suffix):
            return description[:-len(suffix)]
    return description


def profile_field(description: str) -> str | None:
    for prefix, field in PROFILE_FIELDS:
        if description.startswith(prefix):
            return field
    return None


def note_needles(facts: dict, style: str) -> dict[str, str]:
    """Phrases as dyn-251's note (``short``), the dyn-242/dyn-323/dyn-351
    notes (``long``) or dyn-531's note (``dyn531``) write them."""
    files = facts["files"]
    head = facts["headline"]

    def verdicts(name: str) -> str:
        f = files[name]
        return (f"{f['rows']} filas = {f['match']} MATCH / "
                f"{f['mismatch']} MISMATCH / {f['unverifiable']} NOT_VERIFIABLE")

    def ratio(name: str) -> str:
        f = files[name]
        return f"**{f['rows']} filas: {f['match']}/{f['rows']} MATCH"

    if style == "short":
        dyn251 = (f"{files['dyn251']['rows']} comprobaciones: "
                  f"{files['dyn251']['match']} MATCH")
        dyn246 = (f"{files['dyn246']['rows']} filas: "
                  f"{files['dyn246']['match']}/{files['dyn246']['rows']} MATCH")
    else:
        dyn251 = (f"dyn-251: **{files['dyn251']['rows']} filas = "
                  f"{files['dyn251']['match']} MATCH")
        dyn246 = (f"dyn-246: **{files['dyn246']['rows']} filas = "
                  f"{files['dyn246']['match']} MATCH")
    if style == "dyn531":
        dyn237 = f"dyn-237: **{verdicts('dyn237')}"
        dyn242 = f"dyn-242: **{verdicts('dyn242')}"
    else:
        dyn237 = ratio("dyn237")
        dyn242 = ratio("dyn242")
    return {
        "dyn-251 headline": dyn251,
        "dyn-246 headline": dyn246,
        "dyn-221 headline": f"dyn-221: **{verdicts('dyn221')}",
        "dyn-217 headline": f"dyn-217: **{verdicts('dyn217')}",
        "dyn-209 headline": f"dyn-209: **{verdicts('dyn209')}",
        "dyn-172 headline": f"dyn-172: **{verdicts('dyn172')}",
        "dyn-237 headline": dyn237,
        "dyn-242 headline": dyn242,
        "dyn-237 hash": f"`{str(files['dyn237']['sha256'])[:8]}",
        "dyn-242 hash": f"`{str(files['dyn242']['sha256'])[:8]}",
        "frame_unaligned": f"`frame_unaligned` **{head['frame_unaligned']}**",
        "offset_plus_angle": f"`offset_plus_angle` **{head['offset_plus_angle']}**",
        "steps_over_50_halfcyl": (f"`steps_over_50_halfcyl` "
                                 f"**{head['steps_over_50_halfcyl']}**"),
    }


def dyn323_values(facts: dict) -> dict[str, object]:
    """dyn-323's headline figures as dyn-531's rows name them."""
    checks = profile(DYN323_CSV)
    note = flat(DYN323_NOTE)
    long = note_needles(facts, "long")
    sha323, sha300, sha287 = (
        sha256(DYN323_CSV), sha256(DYN300_CSV), sha256(DYN287_CSV))
    values: dict[str, object] = {
        "dyn-323 checks CSV rows": checks["rows"],
        "dyn-323 checks CSV MATCH rows": checks["match"],
        "dyn-323 checks CSV MISMATCH rows": checks["mismatch"],
        "dyn-323 checks CSV NOT_VERIFIABLE rows": checks["unverifiable"],
        "dyn-323 checks CSV unique check_id values equal row count":
            checks["ids"],
        "dyn-323 checks CSV sequence is C001..Cnnn": checks["sequence"],
        "dyn-323 checks CSV sha256 equals dyn-300 CSV sha256":
            same(sha323, sha300),
        "dyn-300 CSV sha256 equals dyn-287 CSV sha256":
            same(sha300, sha287),
        "dyn-323 checks CSV sha256 equals dyn-287 CSV sha256":
            same(sha323, sha287),
    }
    claims = {
        "dyn-300 244/244": (
            f"**{checks['rows']} filas: {checks['match']} MATCH / "
            f"{checks['mismatch']} MISMATCH / {checks['unverifiable']} "
            f"NOT_VERIFIABLE**"),
        "audit CSV 244/244": (
            f"**{checks['rows']} comprobaciones: {checks['match']} MATCH"),
        "shared hash prefix": f"`{str(checks['sha256'])[:8]}",
    }
    for label in ("dyn-251 headline", "dyn-246 headline", "dyn-237 headline",
                  "dyn-242 headline", "frame_unaligned", "offset_plus_angle",
                  "steps_over_50_halfcyl"):
        claims[label] = long[label]
    for claim, needle in claims.items():
        values[f"dyn-323 note states {claim}"] = needle in note
    return values


def dyn351_values(facts: dict) -> dict[str, object]:
    """dyn-351's headline figures as dyn-531's rows name them."""
    checks = profile(DYN351_CSV)
    note = flat(DYN351_NOTE)
    long = note_needles(facts, "long")
    sha323, sha300, sha287 = (
        sha256(DYN323_CSV), sha256(DYN300_CSV), sha256(DYN287_CSV))
    values: dict[str, object] = {
        "dyn-351 checks CSV rows": checks["rows"],
        "dyn-351 checks CSV MATCH rows": checks["match"],
        "dyn-351 checks CSV MISMATCH rows": checks["mismatch"],
        "dyn-351 checks CSV NOT_VERIFIABLE rows": checks["unverifiable"],
        "dyn-351 checks CSV unique check_id values equal row count":
            checks["ids"],
        "dyn-351 checks CSV sequence is C001..Cnnn": checks["sequence"],
        "dyn-351 note states checks CSV hash prefix":
            f"`{str(checks['sha256'])[:8]}" in note,
        "dyn-323 CSV sha256 equals dyn-300 CSV sha256": same(sha323, sha300),
        "dyn-300 CSV sha256 equals dyn-287 CSV sha256": same(sha300, sha287),
        "dyn-323 CSV sha256 equals dyn-287 CSV sha256": same(sha323, sha287),
    }
    for label, needle in long.items():
        if label.endswith("headline"):
            values[f"dyn-351 note states {label}"] = needle in note
    for label in ("frame_unaligned", "offset_plus_angle",
                  "steps_over_50_halfcyl"):
        values[f"dyn-351 note states {label}"] = long[label] in note
    return values


def dyn242_gate_value(key: str) -> int | None:
    """Gate value published in dyn-242's note table for ``gateN/key``."""
    hit = re.search(
        rf"\| `gate\d/{re.escape(key)}` \| (\d+) \|",
        DYN242_NOTE.read_text(encoding="utf-8"))
    return int(hit.group(1)) if hit else None


def recompute(row: dict[str, str], facts: dict,
              context: dict[str, object]) -> object:
    """Value a dyn-531 row is about, recomputed from the source files."""
    category = row["category"]
    text = without_join_suffix(row["description"])
    files = facts["files"]
    gates = facts["gates"]
    head, measured = facts["headline"], facts["measured"]

    if category == "dyn251_artifact":
        if text.startswith("checks CSV present"):
            return (DATA / CHAIN["dyn251"]).is_file()
        if text.startswith("note present"):
            return DYN251_NOTE.is_file()
    elif category in PROFILE_TARGET:
        field = profile_field(text)
        if field:
            return files[PROFILE_TARGET[category]][field]
    elif category == "dyn251_category":
        return sum(files["dyn251"]["categories"].values())
    elif category == "dyn246_artifact":
        return files["dyn246"]["sha256"]
    elif category == "dyn246_category":
        group = next((name for name in DYN246_GROUPS
                      if text.startswith(f"rows in group {name}")), None)
        if group is not None:
            return sum(files["dyn246"]["categories"][member]
                       for member in DYN246_GROUPS[group])
    elif category == "dyn242_category_recount":
        name = text[len("rows in category "):].split(":")[0]
        return files["dyn242"]["categories"][name]
    elif category == "dyn221_category_join":
        name = text[len("rows in category "):].split(" recorded by")[0]
        return files["dyn221"]["categories"][name]
    elif category == "dyn251_note_claim":
        label = text[len("note states "):]
        return context["dyn251_needles"][label] in context["dyn251_note"]
    elif category == "input_integrity":
        if text.startswith("dyn-237"):
            return files["dyn237"]["sha256"]
        if text.startswith("dyn-242"):
            return files["dyn242"]["sha256"]
        if text.startswith("gates CSV"):
            return gates["sha256"]
    elif category == "gate_recount":
        if text == "gate row count":
            return gates["rows"]
        if text == "passing gate rows":
            return gates["passed"]
        hit = re.match(r"(gate\d/[a-z0-9_]+)", text)
        if hit:
            key = GATE_KEYS[hit.group(1)]
            value = head[key]
            if "recorded by dyn-242" in text:
                recorded = dyn242_gate_value(key)
                if recorded != value:
                    return f"{value} (dyn-242 note records {recorded})"
            if "measured in gates CSV" in text:
                if measured[key] != value:
                    return f"{value} (gates CSV measured {measured[key]})"
            return value
    elif category == "dyn323_headline":
        return context["dyn323"][text]
    elif category == "dyn351_headline":
        return context["dyn351"][text]
    raise KeyError(f"unmapped dyn-531 row: {category} / {text}")


def as_text(value: object) -> str:
    return "" if value is None else str(value)


def recount(args: argparse.Namespace, facts: dict,
            context: dict[str, object]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for source_row in read_rows(args.dyn531_csv):
        mine = as_text(recompute(source_row, facts, context))
        agrees = (
            all(source_row[column] == mine for column in INHERITED)
            and source_row["dyn531_recomputed"] == mine
            and source_row["result"] == "MATCH"
            and source_row["dyn511_result"] == "MATCH")
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "dyn531_check_id": source_row["check_id"],
            "category": source_row["category"],
            "source": source_row["source"],
            "description": source_row["description"],
            "dyn609_recomputed": mine,
            "dyn511_recomputed": source_row["dyn511_recomputed"],
            "dyn464_recomputed": source_row["dyn464_recomputed"],
            "dyn436_recomputed": source_row["dyn436_recomputed"],
            "dyn408_recomputed": source_row["dyn408_recomputed"],
            "dyn371_recorded": source_row["dyn371_recorded"],
            "dyn351_expected": source_row["dyn351_expected"],
            "dyn351_observed": source_row["dyn351_observed"],
            "dyn531_recomputed": source_row["dyn531_recomputed"],
            "dyn531_result": source_row["result"],
            "dyn511_result": source_row["dyn511_result"],
            "result": "MATCH" if agrees else "MISMATCH",
        })
    return rows


def dyn531_note_checks(args: argparse.Namespace, rows: list[dict[str, str]],
                       facts: dict) -> list[tuple[str, object, object]]:
    """dyn-531's own headline claims, re-checked against the files."""
    note = flat(args.dyn531_note)
    mine = profile(args.dyn531_csv)
    dyn464 = profile(DYN464_CSV)
    dyn436 = profile(DYN436_CSV)
    dyn408 = profile(DYN408_CSV)
    dyn351 = profile(DYN351_CSV)
    dyn371 = profile(DYN371_CSV)
    dyn323 = profile(DYN323_CSV)
    gates = facts["gates"]
    sha323, sha300, sha287 = (
        sha256(DYN323_CSV), sha256(DYN300_CSV), sha256(DYN287_CSV))
    needles = note_needles(facts, "dyn531")

    def headline(f: dict[str, object]) -> str:
        return (f"**{f['rows']} filas: {f['match']} MATCH / "
                f"{f['mismatch']} MISMATCH / {f['unverifiable']} "
                f"NOT_VERIFIABLE**")

    expected = [
        ("note states dyn-464 headline", headline(dyn464)),
        ("note states dyn-436 rows and hash",
         f"dyn-436, **{dyn436['match']}/{dyn436['rows']}**, "
         f"`{str(dyn436['sha256'])[:8]}"),
        ("note states dyn-408 rows and hash",
         f"dyn-408, **{dyn408['match']}/{dyn408['rows']}**, "
         f"`{str(dyn408['sha256'])[:8]}"),
        ("note states dyn-351 headline", headline(dyn351)),
        ("note states dyn-371 rows", f"tiene {dyn371['rows']} filas"),
        ("note states dyn-323 rows all MATCH",
         f"las {dyn323['rows']} filas de dyn-323 son todas `MATCH`"),
        ("note states dyn-251 headline", needles["dyn-251 headline"]),
        ("note states dyn-246 headline", needles["dyn-246 headline"]),
        ("note states dyn-221 headline", needles["dyn-221 headline"]),
        ("note states dyn-217 headline", needles["dyn-217 headline"]),
        ("note states dyn-209 headline", needles["dyn-209 headline"]),
        ("note states dyn-172 headline", needles["dyn-172 headline"]),
        ("note states dyn-237 headline", needles["dyn-237 headline"]),
        ("note states dyn-242 headline", needles["dyn-242 headline"]),
        ("note states dyn-237 hash prefix", needles["dyn-237 hash"]),
        ("note states dyn-242 hash prefix", needles["dyn-242 hash"]),
        ("note states frame_unaligned", needles["frame_unaligned"]),
        ("note states offset_plus_angle", needles["offset_plus_angle"]),
        ("note states steps_over_50_halfcyl",
         needles["steps_over_50_halfcyl"]),
        ("note states gate row count", f"tiene {gates['rows']} filas"),
        ("note states passing gate rows", f"{gates['passed']} que pasa"),
        ("note states recount headline",
         f"**{mine['rows']} comprobaciones: {mine['match']} MATCH / "
         f"{mine['mismatch']} MISMATCH / {mine['unverifiable']} "
         f"NOT_VERIFIABLE**"),
        ("note states recount hash prefix", f"`{str(mine['sha256'])[:8]}"),
    ]
    for description, prefix in (
            ("note states dyn-464 hash prefix", dyn464),
            ("note states dyn-436 hash prefix", dyn436),
            ("note states dyn-408 hash prefix", dyn408),
            ("note states dyn-351 hash prefix", dyn351),
            ("note states dyn-371 hash prefix", dyn371),
            ("note states shared dyn-323 hash prefix", dyn323)):
        expected.append((description, f"`{str(prefix['sha256'])[:8]}"))

    checks = [(description, True, needle in note)
              for description, needle in expected]
    checks.append(("dyn323 CSV equals dyn300 CSV equals dyn287 CSV",
                   True, sha323 == sha300 == sha287))
    checks.append(("recount rows all agree",
                   True,
                   Counter(row["result"] for row in rows)["MISMATCH"] == 0
                   and len(rows) == mine["rows"]))
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dyn531-csv", type=Path,
        default=Path("/tmp/opencode/dyn609/dyn-531-checks.csv"))
    parser.add_argument(
        "--dyn531-note", type=Path,
        default=Path("/tmp/opencode/dyn609/dyn-531-note.md"))
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="verify the existing output instead of writing it")
    args = parser.parse_args()

    facts = measure()
    context = {
        "dyn251_note": flat(DYN251_NOTE),
        "dyn251_needles": note_needles(facts, "short"),
        "dyn323": dyn323_values(facts),
        "dyn351": dyn351_values(facts),
    }
    rows = recount(args, facts, context)

    if args.check:
        if not args.out.is_file():
            print(f"missing output: {args.out}")
            return 1
        if read_rows(args.out) == rows:
            print(f"output up to date: {args.out}")
            return 0
        print(f"output differs: {args.out}")
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUT_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    tally = Counter(row["result"] for row in rows)
    print(f"recount checks={len(rows)} matches={tally['MATCH']} "
          f"mismatches={tally['MISMATCH']} "
          f"not_verifiable={tally['NOT_VERIFIABLE']}")
    for name, file_facts in facts["files"].items():
        print(f"{name}: rows={file_facts['rows']} MATCH={file_facts['match']} "
              f"MISMATCH={file_facts['mismatch']} "
              f"NOT_VERIFIABLE={file_facts['unverifiable']}")
    head = facts["headline"]
    print(f"gates: frame_unaligned={head['frame_unaligned']} "
          f"offset_plus_angle={head['offset_plus_angle']} "
          f"steps_over_50_halfcyl={head['steps_over_50_halfcyl']}")
    print(f"checks CSV sha256={sha256(args.out)}")
    print(f"dyn-323 CSV sha256={sha256(DYN323_CSV)}")
    print(f"dyn-300 CSV sha256={sha256(DYN300_CSV)}")
    print(f"dyn-287 CSV sha256={sha256(DYN287_CSV)} dyn323==dyn300==dyn287="
          f"{sha256(DYN323_CSV) == sha256(DYN300_CSV) == sha256(DYN287_CSV)}")

    headline = dyn531_note_checks(args, rows, facts)
    failed = 0
    for description, expected, observed in headline:
        verdict = "MATCH" if as_text(expected) == as_text(observed) else "MISMATCH"
        if verdict != "MATCH":
            failed += 1
        print(f"dyn531_note: {description}: {verdict}")
    return 1 if tally["MISMATCH"] or failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
