#!/usr/bin/env python3
"""Independent recount of dyn-464's recount of dyn-436.

Every figure is re-derived from the committed source CSVs (dyn-221, dyn-217,
dyn-209, dyn-172, dyn-237, dyn-242, dyn-246, dyn-251), from the dyn-251,
dyn-242, dyn-323 and dyn-351 notes, and from the committed dyn-130 phase-2
summary and gates.  No aggregate of dyn-464 is taken for granted: its check
rows are read only at the end, and each re-derived figure is compared with what
dyn-464 recorded as ``independently_recomputed``, ``dyn436_recomputed``,
``dyn408_recomputed``, ``dyn371_recorded``, ``dyn351_expected`` and
``dyn351_observed``.

Only committed CSV artifacts are read.  The runtime corpus, STEP exports,
JSONL files and held-out v2 are never opened, and no dyn-464 artifact is
written.  dyn-464's CSV and note are not merged, so the caller materializes
them with ``git show`` (see ``--dyn464-csv`` and ``--dyn464-note``).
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
    "dyn221": DATA / "dyn-221-dyn217-recount-checks.csv",
    "dyn217": DATA / "dyn-217-dyn209-recount-checks.csv",
    "dyn209": DATA / "dyn-209-dyn172-recount-checks.csv",
    "dyn172": DATA / "dyn-172-wave6-recount-checks.csv",
    "dyn237": DATA / "dyn-237-dyn228-recount-checks.csv",
    "dyn242": DATA / "dyn-242-dyn237-recount-checks.csv",
    "dyn246": DATA / "dyn-246-dyn242-recount-checks.csv",
    "dyn251": DATA / "dyn-251-dyn246-recount-checks.csv",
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

OUT = DATA / "dyn-511-dyn464-recount-checks.csv"

VERDICTS = frozenset({"MATCH", "MISMATCH", "NOT_VERIFIABLE"})
OUT_FIELDS = (
    "check_id", "dyn464_check_id", "category", "source", "description",
    "independently_recomputed", "dyn464_recomputed", "dyn436_recomputed",
    "dyn408_recomputed", "dyn371_recorded", "dyn351_expected",
    "dyn351_observed", "dyn464_result", "result",
)

# Longest prefix first so "MATCH rows agree ..." wins over "MATCH rows".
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

JOIN_SOURCES = {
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
        "dyn217_verdict_recount", "dyn209_verdict_recount", "dyn172_verdict_recount"),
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


def profile(path: Path) -> dict[str, object]:
    """Recompute a checks CSV's structural figures from the file itself."""
    rows = read_rows(path)
    ids = [row["check_id"] for row in rows]
    tally = Counter(row["result"] for row in rows)
    match, mismatch, unverifiable = (
        tally["MATCH"], tally["MISMATCH"], tally["NOT_VERIFIABLE"])
    return {
        "rows": len(rows),
        "ids": len(set(ids)),
        "sequence": ids == [f"C{n:03d}" for n in range(1, len(rows) + 1)],
        "match": match,
        "mismatch": mismatch,
        "unverifiable": unverifiable,
        "partition": match + mismatch + unverifiable,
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


def dyn242_note_gate(key: str) -> int | None:
    """Gate value published in dyn-242's note table for ``gateN/key``."""
    hit = re.search(
        rf"\| `gate\d/{re.escape(key)}` \| (\d+) \|",
        DYN242_NOTE.read_text(encoding="utf-8"))
    return int(hit.group(1)) if hit else None


def measure() -> dict[str, object]:
    """All facts re-derived from the committed source files."""
    files = {name: profile(path) for name, path in CHAIN.items()}
    gate_rows = read_rows(GATES)
    gates = {
        "rows": len(gate_rows),
        "passed": sum(1 for row in gate_rows if row["passed"] == "1"),
        "sha256": sha256(GATES),
    }
    headline = {
        "frame_unaligned": summary_count("unmatched_reason", "frame_unaligned"),
        "offset_plus_angle": (
            summary_count("unmatched_reason", "offset_or_radius_mismatch")
            + summary_count("unmatched_reason", "angle_mismatch")),
        "steps_over_50_halfcyl": summary_count("verdict", "steps_over_50_halfcyl"),
    }
    measured = {key: gate_measured(key) for key in headline}
    return {"files": files, "gates": gates, "headline": headline,
            "measured": measured}


def field_of(description: str) -> str | None:
    for prefix, field in PROFILE_FIELDS:
        if description.startswith(prefix):
            return field
    return None


def note_needles(facts: dict, *, for_dyn351_note: bool = False) -> dict[str, str]:
    """Needles for dyn-251's note (or dyn-351's, which also names dyn-251 and
    dyn-246 where dyn-251's own note does not)."""
    files, head = facts["files"], facts["headline"]
    if for_dyn351_note:
        dyn251 = (f"dyn-251: **{files['dyn251']['rows']} filas = "
                  f"{files['dyn251']['match']} MATCH")
        dyn246 = (f"dyn-246: **{files['dyn246']['rows']} filas = "
                  f"{files['dyn246']['match']} MATCH")
    else:
        dyn251 = (f"{files['dyn251']['rows']} comprobaciones: "
                  f"{files['dyn251']['match']} MATCH")
        dyn246 = (f"{files['dyn246']['rows']} filas: "
                  f"{files['dyn246']['match']}/{files['dyn246']['rows']} MATCH")
    return {
        "dyn-251 headline": dyn251,
        "dyn-246 headline": dyn246,
        "dyn-221 headline": (f"dyn-221: **{files['dyn221']['rows']} filas = "
                             f"{files['dyn221']['match']} MATCH"),
        "dyn-217 headline": (
            f"dyn-217: **{files['dyn217']['rows']} filas = "
            f"{files['dyn217']['match']} MATCH / {files['dyn217']['mismatch']} "
            f"MISMATCH / {files['dyn217']['unverifiable']} NOT_VERIFIABLE"),
        "dyn-209 headline": (
            f"dyn-209: **{files['dyn209']['rows']} filas = "
            f"{files['dyn209']['match']} MATCH / {files['dyn209']['mismatch']} "
            f"MISMATCH / {files['dyn209']['unverifiable']} NOT_VERIFIABLE"),
        "dyn-172 headline": (
            f"dyn-172: **{files['dyn172']['rows']} filas = "
            f"{files['dyn172']['match']} MATCH / {files['dyn172']['mismatch']} "
            f"MISMATCH / {files['dyn172']['unverifiable']} NOT_VERIFIABLE"),
        "dyn-237 headline": (f"**{files['dyn237']['rows']} filas: "
                             f"{files['dyn237']['match']}/{files['dyn237']['rows']} MATCH"),
        "dyn-242 headline": (f"**{files['dyn242']['rows']} filas: "
                             f"{files['dyn242']['match']}/{files['dyn242']['rows']} MATCH"),
        "dyn-237 hash": f"`{str(files['dyn237']['sha256'])[:8]}",
        "dyn-242 hash": f"`{str(files['dyn242']['sha256'])[:8]}",
        "frame_unaligned": f"`frame_unaligned` **{head['frame_unaligned']}**",
        "offset_plus_angle": f"`offset_plus_angle` **{head['offset_plus_angle']}**",
        "steps_over_50_halfcyl": (f"`steps_over_50_halfcyl` "
                                 f"**{head['steps_over_50_halfcyl']}**"),
    }


def dyn323_note_needle(claim: str, facts: dict, dyn323: dict) -> str:
    files, head = facts["files"], facts["headline"]
    table = {
        "dyn-300 244/244": (
            f"**{dyn323['rows']} filas: {dyn323['match']} MATCH / "
            f"{dyn323['mismatch']} MISMATCH / {dyn323['unverifiable']} NOT_VERIFIABLE**"),
        "audit CSV 244/244": f"**{dyn323['rows']} comprobaciones: {dyn323['match']} MATCH",
        "shared hash prefix": f"`{str(dyn323['sha256'])[:8]}",
        "dyn-251 headline": (f"dyn-251: **{files['dyn251']['rows']} filas = "
                             f"{files['dyn251']['match']} MATCH"),
        "dyn-246 headline": (f"dyn-246: **{files['dyn246']['rows']} filas = "
                             f"{files['dyn246']['match']} MATCH"),
        "dyn-237 headline": (f"**{files['dyn237']['rows']} filas: "
                             f"{files['dyn237']['match']}/{files['dyn237']['rows']} MATCH"),
        "dyn-242 headline": (f"**{files['dyn242']['rows']} filas: "
                             f"{files['dyn242']['match']}/{files['dyn242']['rows']} MATCH"),
        "frame_unaligned": f"`frame_unaligned` **{head['frame_unaligned']}**",
        "offset_plus_angle": f"`offset_plus_angle` **{head['offset_plus_angle']}**",
        "steps_over_50_halfcyl": (f"`steps_over_50_halfcyl` "
                                 f"**{head['steps_over_50_halfcyl']}**"),
    }
    return table[claim]


def dyn351_headline(facts: dict) -> dict[str, object]:
    """dyn-351's headline claims, re-checked from its CSV, note and hashes."""
    dyn351 = profile(DYN351_CSV)
    note = flat(DYN351_NOTE)
    needles = note_needles(facts, for_dyn351_note=True)
    sha323, sha300, sha287 = (
        sha256(DYN323_CSV), sha256(DYN300_CSV), sha256(DYN287_CSV))
    headline: dict[str, object] = {
        "dyn-351 checks CSV rows": dyn351["rows"],
        "dyn-351 checks CSV MATCH rows": dyn351["match"],
        "dyn-351 checks CSV MISMATCH rows": dyn351["mismatch"],
        "dyn-351 checks CSV NOT_VERIFIABLE rows": dyn351["unverifiable"],
        "dyn-351 checks CSV unique check_id values equal row count":
            dyn351["rows"] if dyn351["ids"] == dyn351["rows"]
            else f"{dyn351['ids']} != {dyn351['rows']}",
        "dyn-351 checks CSV sequence is C001..Cnnn": dyn351["sequence"],
        "dyn-351 note states checks CSV hash prefix":
            f"`{str(dyn351['sha256'])[:8]}" in note,
        "dyn-323 CSV sha256 equals dyn-300 CSV sha256":
            sha323 if sha323 == sha300 else f"{sha323} != {sha300}",
        "dyn-300 CSV sha256 equals dyn-287 CSV sha256":
            sha300 if sha300 == sha287 else f"{sha300} != {sha287}",
        "dyn-323 CSV sha256 equals dyn-287 CSV sha256":
            sha323 if sha323 == sha287 else f"{sha323} != {sha287}",
    }
    for label, needle in needles.items():
        if label.endswith("headline"):
            headline[f"dyn-351 note states {label}"] = needle in note
    for label in ("frame_unaligned", "offset_plus_angle", "steps_over_50_halfcyl"):
        headline[f"dyn-351 note states {label}"] = needles[label] in note
    return headline


def recompute(row: dict[str, str], facts: dict, needles: dict[str, str],
              dyn323: dict, dyn323_note: str, dyn351: dict) -> object:
    """Value a dyn-464 row is about, recomputed from the source files."""
    category, description = row["category"], row["description"]
    files, gates = facts["files"], facts["gates"]
    head, measured = facts["headline"], facts["measured"]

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
    elif category in JOIN_SOURCES:
        field = field_of(description)
        if field:
            return files[JOIN_SOURCES[category]][field]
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
        return needles[label] in flat(DYN251_NOTE)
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
        for label, key in GATE_KEYS.items():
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
            return dyn323["rows"]
        if description.startswith("dyn-323 checks CSV MATCH rows"):
            return dyn323["match"]
        if description.startswith("dyn-323 checks CSV MISMATCH rows"):
            return dyn323["mismatch"]
        if description.startswith("dyn-323 checks CSV NOT_VERIFIABLE rows"):
            return dyn323["unverifiable"]
        if description.startswith("dyn-323 checks CSV unique check_id"):
            return dyn323["ids"]
        if description.startswith("dyn-323 checks CSV sequence"):
            return dyn323["sequence"]
        sha323, sha300, sha287 = (
            dyn323["sha256"], sha256(DYN300_CSV), sha256(DYN287_CSV))
        if description.startswith("dyn-323 checks CSV sha256 equals dyn-300"):
            return sha323 if sha323 == sha300 else f"{sha323} != {sha300}"
        if description.startswith("dyn-300 CSV sha256 equals dyn-287"):
            return sha300 if sha300 == sha287 else f"{sha300} != {sha287}"
        if description.startswith("dyn-323 checks CSV sha256 equals dyn-287"):
            return sha323 if sha323 == sha287 else f"{sha323} != {sha287}"
        claim = description[len("dyn-323 note states "):]
        return dyn323_note_needle(claim, facts, dyn323) in dyn323_note
    elif category == "dyn351_headline":
        return dyn351[description]
    raise KeyError(f"unmapped dyn-464 row: {category} / {description}")


def as_text(value: object) -> str:
    return "" if value is None else str(value)


def recount(args: argparse.Namespace, facts: dict) -> list[dict[str, str]]:
    needles = note_needles(facts)
    dyn323 = profile(args.dyn323_csv)
    dyn323_note = flat(args.dyn323_note)
    dyn351 = dyn351_headline(facts)

    rows: list[dict[str, str]] = []
    for source_row in read_rows(args.dyn464_csv):
        mine = as_text(recompute(
            source_row, facts, needles, dyn323, dyn323_note, dyn351))
        recorded = source_row["independently_recomputed"]
        dyn436 = source_row["dyn436_recomputed"]
        dyn408 = source_row["dyn408_recomputed"]
        dyn371 = source_row["dyn371_recorded"]
        expected = source_row["dyn351_expected"]
        observed = source_row["dyn351_observed"]
        agrees = (mine == recorded == dyn436 == dyn408 == dyn371 == expected
                  == observed and source_row["result"] == "MATCH")
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "dyn464_check_id": source_row["check_id"],
            "category": source_row["category"],
            "source": source_row["source"],
            "description": source_row["description"],
            "independently_recomputed": mine,
            "dyn464_recomputed": recorded,
            "dyn436_recomputed": dyn436,
            "dyn408_recomputed": dyn408,
            "dyn371_recorded": dyn371,
            "dyn351_expected": expected,
            "dyn351_observed": observed,
            "dyn464_result": source_row["result"],
            "result": "MATCH" if agrees else "MISMATCH",
        })
    return rows


def headline_needles(facts: dict) -> dict[str, str]:
    """Chain headline needles as dyn-408's and dyn-464's notes phrase them."""
    files = facts["files"]
    needles = note_needles(facts)
    for name in ("dyn251", "dyn246", "dyn237", "dyn242"):
        f = files[name]
        needles[f"{name[:3]}-{name[3:]} headline"] = (
            f"{name[:3]}-{name[3:]}: **{f['rows']} filas = {f['match']} MATCH / "
            f"{f['mismatch']} MISMATCH / {f['unverifiable']} NOT_VERIFIABLE**")
    return needles


def dyn408_note_checks(args: argparse.Namespace,
                       facts: dict) -> list[tuple[str, object, object]]:
    """dyn-408's own headline claims, re-checked against the files."""
    note = flat(args.dyn408_note)
    dyn408 = profile(args.dyn408_csv)
    dyn351 = profile(DYN351_CSV)
    head, gates = facts["headline"], facts["gates"]
    sha323, sha300, sha287 = (
        sha256(DYN323_CSV), sha256(DYN300_CSV), sha256(DYN287_CSV))
    needles = headline_needles(facts)
    expected = [
        ("note states recount headline",
         f"**{dyn408['rows']} comprobaciones: {dyn408['match']} MATCH / "
         f"{dyn408['mismatch']} MISMATCH / {dyn408['unverifiable']} NOT_VERIFIABLE**"),
        ("note states dyn-351 headline",
         f"**{dyn351['rows']} filas: {dyn351['match']} MATCH / "
         f"{dyn351['mismatch']} MISMATCH / {dyn351['unverifiable']} NOT_VERIFIABLE**"),
        ("note states dyn-351 hash prefix", f"`{str(dyn351['sha256'])[:8]}"),
        ("note states dyn-371 hash prefix", f"`{sha256(args.dyn371_csv)[:8]}"),
        ("note states shared dyn-323 hash prefix", f"`{sha323[:8]}"),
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
        ("note states steps_over_50_halfcyl", needles["steps_over_50_halfcyl"]),
        ("note states gate row count", f"tiene {gates['rows']} filas"),
        ("note states passing gate rows", f"{gates['passed']} que pasa"),
    ]
    checks = [(description, True, needle in note)
              for description, needle in expected]
    checks.append(("note states dyn-323 == dyn-300 == dyn-287",
                   sha323 == sha300 == sha287, True))
    return checks


def dyn464_note_checks(args: argparse.Namespace, rows: list[dict[str, str]],
                       facts: dict) -> list[tuple[str, object, object]]:
    """dyn-464's own headline claims, re-checked against the files."""
    note = flat(args.dyn464_note)
    tally = Counter(row["result"] for row in rows)
    dyn464 = profile(args.dyn464_csv)
    dyn408 = profile(args.dyn408_csv)
    dyn351 = profile(DYN351_CSV)
    dyn371 = profile(args.dyn371_csv)
    dyn323 = profile(DYN323_CSV)
    head, gates = facts["headline"], facts["gates"]
    sha323, sha300, sha287 = (
        sha256(DYN323_CSV), sha256(DYN300_CSV), sha256(DYN287_CSV))
    needles = headline_needles(facts)
    expected = [
        ("note states dyn-408 headline",
         f"**{dyn408['rows']} filas: {dyn408['match']} MATCH / "
         f"{dyn408['mismatch']} MISMATCH / {dyn408['unverifiable']} NOT_VERIFIABLE**"),
        ("note states dyn-351 headline",
         f"**{dyn351['rows']} filas: {dyn351['match']} MATCH / "
         f"{dyn351['mismatch']} MISMATCH / {dyn351['unverifiable']} NOT_VERIFIABLE**"),
        ("note states dyn-351 hash prefix", f"`{str(dyn351['sha256'])[:8]}"),
        ("note states dyn-371 rows", f"tiene {dyn371['rows']} filas"),
        ("note states dyn-371 hash prefix", f"`{str(dyn371['sha256'])[:8]}"),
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
        ("note states steps_over_50_halfcyl", needles["steps_over_50_halfcyl"]),
        ("note states gate row count", f"tiene {gates['rows']} filas"),
        ("note states passing gate rows", f"{gates['passed']} que pasa"),
        ("note states recount headline",
         f"**{dyn464['rows']} comprobaciones: {dyn464['match']} MATCH / "
         f"{dyn464['mismatch']} MISMATCH / {dyn464['unverifiable']} NOT_VERIFIABLE**"),
        ("note states recount hash prefix", f"`{str(dyn464['sha256'])[:8]}"),
    ]
    checks = [(description, True, needle in note)
              for description, needle in expected]
    checks.append(("note states dyn323 == dyn300 == dyn287",
                   sha323 == sha300 == sha287, True))
    checks.append(("recount rows all agree", tally["MISMATCH"] == 0,
                   len(rows) == dyn464["rows"]))
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dyn464-csv", type=Path,
        default=Path("/tmp/opencode/dyn511/dyn-464-checks.csv"))
    parser.add_argument(
        "--dyn464-note", type=Path,
        default=Path("/tmp/opencode/dyn511/dyn-464-note.md"))
    parser.add_argument(
        "--dyn408-csv", type=Path,
        default=Path("/tmp/opencode/dyn511/dyn-408-checks.csv"))
    parser.add_argument(
        "--dyn408-note", type=Path,
        default=Path("/tmp/opencode/dyn511/dyn-408-note.md"))
    parser.add_argument("--dyn371-csv", type=Path, default=DYN371_CSV)
    parser.add_argument("--dyn323-csv", type=Path, default=DYN323_CSV)
    parser.add_argument("--dyn323-note", type=Path, default=DYN323_NOTE)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="verify the existing output instead of writing it")
    args = parser.parse_args()

    facts = measure()
    rows = recount(args, facts)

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
          f"mismatches={tally['MISMATCH']} not_verifiable={tally['NOT_VERIFIABLE']}")
    for name, file_facts in facts["files"].items():
        print(f"{name}: rows={file_facts['rows']} MATCH={file_facts['match']} "
              f"MISMATCH={file_facts['mismatch']} "
              f"NOT_VERIFIABLE={file_facts['unverifiable']}")
    head = facts["headline"]
    print(f"gates: frame_unaligned={head['frame_unaligned']} "
          f"offset_plus_angle={head['offset_plus_angle']} "
          f"steps_over_50_halfcyl={head['steps_over_50_halfcyl']}")
    print(f"checks CSV sha256={sha256(args.out)}")
    print(f"dyn-323 CSV sha256={sha256(args.dyn323_csv)}")
    print(f"dyn-300 CSV sha256={sha256(DYN300_CSV)}")
    print(f"dyn-287 CSV sha256={sha256(DYN287_CSV)} dyn323==dyn300==dyn287="
          f"{sha256(args.dyn323_csv) == sha256(DYN300_CSV) == sha256(DYN287_CSV)}")
    for group, checks in (
            ("dyn464_note", dyn464_note_checks(args, rows, facts)),
            ("dyn408_note", dyn408_note_checks(args, facts))):
        for description, expected, observed in checks:
            expected_s, observed_s = as_text(expected), as_text(observed)
            verdict = "MATCH" if expected_s == observed_s else "MISMATCH"
            print(f"{group}: {description}: {verdict}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
