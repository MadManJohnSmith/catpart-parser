#!/usr/bin/env python3
"""Independent recount of dyn-609's recount of dyn-531.

Every figure is re-derived from committed source files: the checks CSVs of
dyn-221, dyn-217, dyn-209, dyn-172, dyn-237, dyn-242, dyn-246 and dyn-251,
the dyn-251, dyn-242, dyn-323 and dyn-351 notes, and the committed dyn-130
phase-2 summary and gates.  No aggregate of dyn-609 is reused: its check rows
are read only at the end, to join each re-derived value against its own
column, the seven inherited dyn-511 columns, dyn-531's column and the three
recorded verdicts.

Only committed CSV artifacts and notes are read.  The runtime corpus, STEP
exports, JSONL files and held-out v2 are never opened, and no dyn-609 or
dyn-531 artifact is written.  dyn-609's CSV and note live on an unmerged
branch, so the caller materializes them with ``git show`` (see
``--dyn609-csv`` and ``--dyn609-note``).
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
NOTES = {
    "dyn251": EVIDENCE / "2026-12-12-dyn-251-dyn246-recount.md",
    "dyn242": EVIDENCE / "2026-12-12-dyn-242-dyn237-recount.md",
    "dyn323": EVIDENCE / "2026-12-13-dyn-323-dyn300-recount.md",
    "dyn351": EVIDENCE / "2026-12-13-dyn-351-dyn323-recount.md",
}
SUMMARY = DATA / "dyn-130-phase2-summary.csv"
GATES = DATA / "dyn-130-phase2-gates.csv"

EXTRA = {
    "dyn287": DATA / "dyn-287-dyn269-recount-checks.csv",
    "dyn300": DATA / "dyn-300-dyn287-recount-checks.csv",
    "dyn323": DATA / "dyn-323-dyn300-recount-checks.csv",
    "dyn351": DATA / "dyn-351-dyn323-recount-checks.csv",
    "dyn371": DATA / "dyn-371-dyn351-recount-checks.csv",
    "dyn408": DATA / "dyn-408-dyn371-recount-checks.csv",
    "dyn436": DATA / "dyn-436-dyn408-recount-checks.csv",
    "dyn464": DATA / "dyn-464-dyn436-recount-checks.csv",
}

OUT = DATA / "dyn-635-dyn609-recount-checks.csv"

VERDICTS = frozenset({"MATCH", "MISMATCH", "NOT_VERIFIABLE"})

# Seven columns dyn-531 inherited from dyn-511.  A row is accepted only when
# the value re-derived from the source files equals every one of them.
INHERITED = (
    "dyn511_recomputed", "dyn464_recomputed", "dyn436_recomputed",
    "dyn408_recomputed", "dyn371_recorded", "dyn351_expected",
    "dyn351_observed",
)
OUT_FIELDS = (
    "check_id", "dyn609_check_id", "category", "source", "description",
    "dyn635_recomputed",
) + ("dyn609_recomputed",) + INHERITED + (
    "dyn531_recomputed", "dyn609_result", "dyn531_result", "dyn511_result",
    "result",
)

JOIN_SUFFIXES = (
    ": dyn-246 expected equals independent recount",
    ": dyn-246 observed equals independent recount",
    ": dyn-242 observed equals independent recount",
)

# Longest prefix first: "MATCH rows agree ..." must win over "MATCH rows".
METRICS = (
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
    ("NOT_VERIFIABLE rows", "not_verifiable"),
    ("source CSV SHA-256", "sha256"),
)

PROFILE_TARGET = {
    "dyn251_structure": "dyn251",
    "dyn246_structure": "dyn246",
}
JOIN_TARGET = {
    "dyn242_recount": "dyn242",
    "dyn237_join": "dyn237",
    "dyn221_join": "dyn221",
    "dyn217_join": "dyn217",
    "dyn209_join": "dyn209",
    "dyn172_join": "dyn172",
}

# dyn-246 categories grouped as dyn-251's note documents them.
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


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def same(left: str, right: str) -> str:
    return left if left == right else f"{left} != {right}"


def profile(path: Path) -> dict[str, object]:
    """Structural figures of a checks CSV, computed from the file itself."""
    rows = read_rows(path)
    ids = [row["check_id"] for row in rows]
    tally = Counter(row["result"] for row in rows)
    return {
        "rows": len(rows),
        "ids": len(set(ids)),
        "sequence": ids == [f"C{n:03d}" for n in range(1, len(rows) + 1)],
        "match": tally["MATCH"],
        "mismatch": tally["MISMATCH"],
        "not_verifiable": tally["NOT_VERIFIABLE"],
        "partition": sum(tally[verdict] for verdict in VERDICTS),
        "labels": set(tally) <= VERDICTS,
        "contradictions": sum(
            1 for row in rows
            if row["result"] == "MATCH"
            and "expected" in row and "observed" in row
            and row["expected"] != row["observed"]),
        "sha256": digest(path),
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


def dyn242_gate_value(key: str) -> int | None:
    """Gate value published in dyn-242's note table for ``gateN/key``."""
    hit = re.search(
        rf"\| `gate\d/{re.escape(key)}` \| (\d+) \|",
        NOTES["dyn242"].read_text(encoding="utf-8"))
    return int(hit.group(1)) if hit else None


def measure() -> dict[str, object]:
    """Facts re-derived from the committed source files."""
    files = {name: profile(DATA / filename) for name, filename in CHAIN.items()}
    extra = {name: profile(path) for name, path in EXTRA.items()}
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
        "extra": extra,
        "gates": {
            "rows": len(gate_rows),
            "passed": sum(1 for row in gate_rows if row["passed"] == "1"),
            "sha256": digest(GATES),
        },
        "headline": headline,
        "measured": {key: gate_measured(key) for key in headline},
    }


def strip_suffix(description: str) -> str:
    for suffix in JOIN_SUFFIXES:
        if description.endswith(suffix):
            return description[:-len(suffix)]
    return description


def metric_of(description: str) -> str | None:
    for prefix, metric in METRICS:
        if description.startswith(prefix):
            return metric
    return None


def long_verdicts(facts: dict[str, object]) -> str:
    return (f"{facts['rows']} filas = {facts['match']} MATCH / "
            f"{facts['mismatch']} MISMATCH / {facts['not_verifiable']} "
            f"NOT_VERIFIABLE")


def ratio(facts: dict[str, object]) -> str:
    return f"**{facts['rows']} filas: {facts['match']}/{facts['rows']} MATCH"


def headline_needle(name: str, style: str, files: dict) -> str:
    """How a note writes the headline of ``name``.

    ``short`` is dyn-251's note, ``long`` the dyn-242/dyn-323/dyn-351 notes
    and ``dyn609`` dyn-609's own note.
    """
    facts = files[name]
    if name == "dyn251":
        if style == "short":
            return f"{facts['rows']} comprobaciones: {facts['match']} MATCH"
        return f"dyn-251: **{facts['rows']} filas = {facts['match']} MATCH"
    if name == "dyn246":
        if style == "short":
            return f"{facts['rows']} filas: {facts['match']}/{facts['rows']} MATCH"
        return f"dyn-246: **{facts['rows']} filas = {facts['match']} MATCH"
    if name in ("dyn237", "dyn242"):
        if style == "dyn609":
            return f"dyn-{name[3:]}: **{long_verdicts(facts)}"
        return ratio(facts)
    return f"dyn-{name[3:]}: **{long_verdicts(facts)}"


def note_needles(facts: dict, style: str) -> dict[str, str]:
    files = facts["files"]
    head = facts["headline"]
    return {
        "dyn-251 headline": headline_needle("dyn251", style, files),
        "dyn-246 headline": headline_needle("dyn246", style, files),
        "dyn-221 headline": headline_needle("dyn221", style, files),
        "dyn-217 headline": headline_needle("dyn217", style, files),
        "dyn-209 headline": headline_needle("dyn209", style, files),
        "dyn-172 headline": headline_needle("dyn172", style, files),
        "dyn-237 headline": headline_needle("dyn237", style, files),
        "dyn-242 headline": headline_needle("dyn242", style, files),
        "dyn-237 hash": f"`{str(files['dyn237']['sha256'])[:8]}",
        "dyn-242 hash": f"`{str(files['dyn242']['sha256'])[:8]}",
        "frame_unaligned": f"`frame_unaligned` **{head['frame_unaligned']}**",
        "offset_plus_angle": f"`offset_plus_angle` **{head['offset_plus_angle']}**",
        "steps_over_50_halfcyl": (f"`steps_over_50_halfcyl` "
                                 f"**{head['steps_over_50_halfcyl']}**"),
    }


def dyn323_values(facts: dict) -> dict[str, object]:
    """dyn-323's headline figures as dyn-609's rows name them."""
    checks = facts["extra"]["dyn323"]
    note = flat(NOTES["dyn323"])
    long = note_needles(facts, "long")
    sha323 = digest(EXTRA["dyn323"])
    sha300 = digest(EXTRA["dyn300"])
    sha287 = digest(EXTRA["dyn287"])
    values: dict[str, object] = {
        "dyn-323 checks CSV rows": checks["rows"],
        "dyn-323 checks CSV MATCH rows": checks["match"],
        "dyn-323 checks CSV MISMATCH rows": checks["mismatch"],
        "dyn-323 checks CSV NOT_VERIFIABLE rows": checks["not_verifiable"],
        "dyn-323 checks CSV unique check_id values equal row count":
            checks["ids"],
        "dyn-323 checks CSV sequence is C001..Cnnn": checks["sequence"],
        "dyn-323 checks CSV sha256 equals dyn-300 CSV sha256":
            same(sha323, sha300),
        "dyn-300 CSV sha256 equals dyn-287 CSV sha256": same(sha300, sha287),
        "dyn-323 checks CSV sha256 equals dyn-287 CSV sha256":
            same(sha323, sha287),
    }
    claims = {
        "dyn-300 244/244": (
            f"**{checks['rows']} filas: {checks['match']} MATCH / "
            f"{checks['mismatch']} MISMATCH / {checks['not_verifiable']} "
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
    """dyn-351's headline figures as dyn-609's rows name them."""
    checks = facts["extra"]["dyn351"]
    note = flat(NOTES["dyn351"])
    long = note_needles(facts, "long")
    sha323 = digest(EXTRA["dyn323"])
    sha300 = digest(EXTRA["dyn300"])
    sha287 = digest(EXTRA["dyn287"])
    values: dict[str, object] = {
        "dyn-351 checks CSV rows": checks["rows"],
        "dyn-351 checks CSV MATCH rows": checks["match"],
        "dyn-351 checks CSV MISMATCH rows": checks["mismatch"],
        "dyn-351 checks CSV NOT_VERIFIABLE rows": checks["not_verifiable"],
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


def derive(row: dict[str, str], facts: dict,
           context: dict[str, object]) -> object:
    """Value a dyn-609 row is about, recomputed from the source files."""
    category = row["category"]
    text = strip_suffix(row["description"])
    files = facts["files"]
    gates = facts["gates"]
    head, measured = facts["headline"], facts["measured"]

    if category == "dyn251_artifact":
        if text.startswith("checks CSV present"):
            return (DATA / CHAIN["dyn251"]).is_file()
        if text.startswith("note present"):
            return NOTES["dyn251"].is_file()
    elif category in PROFILE_TARGET:
        metric = metric_of(text)
        if metric:
            return files[PROFILE_TARGET[category]][metric]
    elif category in JOIN_TARGET:
        metric = metric_of(text)
        if metric:
            return files[JOIN_TARGET[category]][metric]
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
            if "measured in gates CSV" in text and measured[key] != value:
                return f"{value} (gates CSV measured {measured[key]})"
            return value
    elif category == "dyn323_headline":
        return context["dyn323"][text]
    elif category == "dyn351_headline":
        return context["dyn351"][text]
    raise KeyError(f"unmapped dyn-609 row: {category} / {text}")


def as_text(value: object) -> str:
    return "" if value is None else str(value)


def recount(join_csv: Path, facts: dict,
            context: dict[str, object]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for source_row in read_rows(join_csv):
        mine = as_text(derive(source_row, facts, context))
        agrees = (
            all(source_row[column] == mine for column in INHERITED)
            and source_row["dyn609_recomputed"] == mine
            and source_row["dyn531_recomputed"] == mine
            and source_row["result"] == "MATCH"
            and source_row["dyn531_result"] == "MATCH"
            and source_row["dyn511_result"] == "MATCH")
        out = {
            "check_id": f"C{len(rows) + 1:03d}",
            "dyn609_check_id": source_row["check_id"],
            "category": source_row["category"],
            "source": source_row["source"],
            "description": source_row["description"],
            "dyn635_recomputed": mine,
            "dyn609_recomputed": source_row["dyn609_recomputed"],
            "dyn531_recomputed": source_row["dyn531_recomputed"],
            "dyn609_result": source_row["result"],
            "dyn531_result": source_row["dyn531_result"],
            "dyn511_result": source_row["dyn511_result"],
            "result": "MATCH" if agrees else "MISMATCH",
        }
        for column in INHERITED:
            out[column] = source_row[column]
        rows.append(out)
    return rows


def headline_checks(dyn609_csv: Path, dyn609_note: Path,
                    rows: list[dict[str, str]],
                    facts: dict) -> list[tuple[str, object, object]]:
    """dyn-609's headline claims, re-derived and looked up in its note."""
    note = flat(dyn609_note)
    extra = facts["extra"]
    gates = facts["gates"]
    needles = note_needles(facts, "dyn609")
    mine = profile(dyn609_csv)
    dyn531 = profile(DATA / "dyn-531-dyn511-recount-checks.csv")
    sha323 = digest(EXTRA["dyn323"])
    sha300 = digest(EXTRA["dyn300"])
    sha287 = digest(EXTRA["dyn287"])

    claims: list[tuple[str, str]] = [
        ("dyn-531 headline",
         f"**{dyn531['rows']} filas: {dyn531['match']} MATCH / "
         f"{dyn531['mismatch']} MISMATCH / {dyn531['not_verifiable']} "
         f"NOT_VERIFIABLE**"),
        ("dyn-531 hash prefix", f"`{str(dyn531['sha256'])[:8]}"),
    ]
    for name in ("dyn251", "dyn246", "dyn221", "dyn217", "dyn209", "dyn172",
                 "dyn237", "dyn242"):
        claims.append((f"dyn-{name[3:]} headline",
                       needles[f"dyn-{name[3:]} headline"]))
    claims += [
        ("dyn-237 hash prefix", needles["dyn-237 hash"]),
        ("dyn-242 hash prefix", needles["dyn-242 hash"]),
        ("shared dyn-323 hash prefix", f"`{str(sha323)[:8]}"),
        ("dyn-323 table row", f"| {extra['dyn323']['rows']} | "
                              f"{extra['dyn323']['match']} | "
                              f"{extra['dyn323']['mismatch']} | "
                              f"{extra['dyn323']['not_verifiable']} |"),
        ("dyn-351 prose rows",
         f"El de dyn-351 tiene {extra['dyn351']['rows']} filas"),
        ("dyn-371 prose rows", f"el de dyn-371 {extra['dyn371']['rows']}"),
        ("frame_unaligned", needles["frame_unaligned"]),
        ("offset_plus_angle", needles["offset_plus_angle"]),
        ("steps_over_50_halfcyl", needles["steps_over_50_halfcyl"]),
        ("gate row count", f"tiene {gates['rows']} filas"),
        ("passing gate rows", f"{gates['passed']} que pasa"),
        ("gates CSV hash prefix", f"`{str(gates['sha256'])[:8]}"),
        ("recount headline",
         f"**{mine['rows']} comprobaciones: {mine['match']} MATCH / "
         f"{mine['mismatch']} MISMATCH / {mine['not_verifiable']} "
         f"NOT_VERIFIABLE**"),
        ("recount hash prefix", f"`{str(mine['sha256'])[:8]}"),
        ("dyn-464 table hash", f"`{str(extra['dyn464']['sha256'])[:8]}"),
        ("dyn-436 table hash", f"`{str(extra['dyn436']['sha256'])[:8]}"),
        ("dyn-408 table hash", f"`{str(extra['dyn408']['sha256'])[:8]}"),
        ("dyn-371 table hash", f"`{str(extra['dyn371']['sha256'])[:8]}"),
        ("dyn-351 table hash", f"`{str(extra['dyn351']['sha256'])[:8]}"),
    ]
    checks = [(label, True, needle in note) for label, needle in claims]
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
        "--dyn609-csv", type=Path,
        default=Path("/tmp/opencode/dyn635/dyn-609-checks.csv"))
    parser.add_argument(
        "--dyn609-note", type=Path,
        default=Path("/tmp/opencode/dyn635/dyn-609-note.md"))
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="verify the existing output instead of writing it")
    args = parser.parse_args()

    facts = measure()
    context = {
        "dyn251_note": flat(NOTES["dyn251"]),
        "dyn251_needles": note_needles(facts, "short"),
        "dyn323": dyn323_values(facts),
        "dyn351": dyn351_values(facts),
    }
    rows = recount(args.dyn609_csv, facts, context)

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
              f"NOT_VERIFIABLE={file_facts['not_verifiable']}")
    head = facts["headline"]
    print(f"gates: frame_unaligned={head['frame_unaligned']} "
          f"offset_plus_angle={head['offset_plus_angle']} "
          f"steps_over_50_halfcyl={head['steps_over_50_halfcyl']}")
    print(f"checks CSV sha256={digest(args.out)}")
    print(f"dyn-323 CSV sha256={digest(EXTRA['dyn323'])}")
    print(f"dyn-300 CSV sha256={digest(EXTRA['dyn300'])}")
    print(f"dyn-287 CSV sha256={digest(EXTRA['dyn287'])} dyn323==dyn300==dyn287="
          f"{digest(EXTRA['dyn323']) == digest(EXTRA['dyn300']) == digest(EXTRA['dyn287'])}")

    headline = headline_checks(args.dyn609_csv, args.dyn609_note, rows, facts)
    failed = 0
    for label, expected, observed in headline:
        verdict = "MATCH" if as_text(expected) == as_text(observed) else "MISMATCH"
        if verdict != "MATCH":
            failed += 1
        print(f"dyn609_note: {label}: {verdict}")
    print(f"headline checks={len(headline)} matched={len(headline) - failed}")
    return 1 if tally["MISMATCH"] or failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
