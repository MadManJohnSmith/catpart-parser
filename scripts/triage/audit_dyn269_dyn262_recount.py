#!/usr/bin/env python3
"""Independently recount dyn-262's recount of dyn-251.

Every figure is re-derived from the committed check CSVs of dyn-221, dyn-217,
dyn-209, dyn-172, dyn-237, dyn-242 and dyn-246, from dyn-251's check CSV and
note, and from the committed phase-2 summary and gates for the gate headlines.
No aggregate is taken from dyn-262's script, note or CSV: each value is
computed from the source file and only then joined back to both the expected
and the observed value dyn-262 published for it.

dyn-262's artifacts are still unmerged and are read with ``git show`` (the
caller materializes them). Only committed CSV artifacts are read: the runtime
corpus, STEP exports, JSONL files and held-out v2 are never opened, and no
artifact of dyn-262, dyn-251 or any earlier recount is written.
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

DYN251_CHECKS = DATA / "dyn-251-dyn246-recount-checks.csv"
DYN251_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-251-dyn246-recount.md"
DYN246_CHECKS = DATA / "dyn-246-dyn242-recount-checks.csv"
DYN242_CHECKS = DATA / "dyn-242-dyn237-recount-checks.csv"
DYN242_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-242-dyn237-recount.md"
DYN237_CHECKS = DATA / "dyn-237-dyn228-recount-checks.csv"
GATES = DATA / "dyn-130-phase2-gates.csv"
SUMMARY = DATA / "dyn-130-phase2-summary.csv"

SOURCE_CHECKS = {
    "dyn221": DATA / "dyn-221-dyn217-recount-checks.csv",
    "dyn217": DATA / "dyn-217-dyn209-recount-checks.csv",
    "dyn209": DATA / "dyn-209-dyn172-recount-checks.csv",
    "dyn172": DATA / "dyn-172-wave6-recount-checks.csv",
}

DOCUMENTED_VERDICTS = {"MATCH", "MISMATCH", "NOT_VERIFIABLE"}

OUT = DATA / "dyn-269-dyn262-recount-checks.csv"
FIELDS = ["check_id", "category", "source", "description", "expected", "observed", "result"]


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stats(path: Path) -> dict[str, object]:
    """Re-derive every structural figure of a checks CSV from the file itself."""
    rows = read_rows(path)
    ids = [row["check_id"] for row in rows]
    counts = Counter(row["result"] for row in rows)
    match, mismatch, nv = counts["MATCH"], counts["MISMATCH"], counts["NOT_VERIFIABLE"]
    return {
        "rows": len(rows),
        "unique_ids": len(set(ids)),
        "seq_ok": ids == [f"C{i:03d}" for i in range(1, len(rows) + 1)],
        "match": match,
        "mismatch": mismatch,
        "nv": nv,
        "partition": match + mismatch + nv,
        "labels_ok": set(counts) <= DOCUMENTED_VERDICTS,
        "bad_match": sum(
            1 for row in rows if row["result"] == "MATCH" and row["expected"] != row["observed"]
        ),
        "sha": sha256(path),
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
    """Read the gate table dyn-242's note publishes for ``gateN/key``."""
    pattern = rf"\| `gate\d/{re.escape(key)}` \| (\d+) \|"
    match = re.search(pattern, DYN242_NOTE.read_text(encoding="utf-8"))
    return int(match.group(1)) if match else None


def derived() -> dict:
    """All figures re-derived from the committed source files."""
    sources = {name: stats(path) for name, path in SOURCE_CHECKS.items()}
    sources["dyn237"] = stats(DYN237_CHECKS)
    sources["dyn242"] = stats(DYN242_CHECKS)
    sources["dyn246"] = stats(DYN246_CHECKS)
    sources["dyn251"] = stats(DYN251_CHECKS)

    gates_rows = read_rows(GATES)
    gates = {
        "rows": len(gates_rows),
        "passed": sum(1 for row in gates_rows if row["passed"] == "1"),
        "sha": sha256(GATES),
    }
    head = {
        "frame_unaligned": summary_count("unmatched_reason", "frame_unaligned"),
        "offset": summary_count("unmatched_reason", "offset_or_radius_mismatch"),
        "angle": summary_count("unmatched_reason", "angle_mismatch"),
        "steps_over_50_halfcyl": summary_count("verdict", "steps_over_50_halfcyl"),
    }
    head["offset_plus_angle"] = head["offset"] + head["angle"]
    gates["frame_unaligned"] = gate_measured("frame_unaligned")
    gates["offset_plus_angle"] = gate_measured("offset_plus_angle")
    gates["steps_over_50_halfcyl"] = gate_measured("steps_over_50_halfcyl")
    return {"sources": sources, "gates": gates, "head": head}


STAT_PREFIX = {
    "CSV rows": "rows",
    "unique check_id values": "unique_ids",
    "consecutive C001..Cnnn IDs": "seq_ok",
    "MATCH rows": "match",
    "MISMATCH rows": "mismatch",
    "NOT_VERIFIABLE rows": "nv",
    "verdicts partition all rows": "partition",
    "only documented verdict labels": "labels_ok",
    "source CSV SHA-256": "sha",
    "MATCH rows agree on expected/observed": "bad_match",
}

STRUCTURE_PREFIX = {
    "unique check_id values equal row count": "unique_ids",
    "check_id sequence is C001..Cnnn": "seq_ok",
    "verdicts partition all rows": "partition",
    "MATCH + MISMATCH + NOT_VERIFIABLE equal row count": "partition",
    "MATCH rows equal row count (no MISMATCH)": "match",
    "MISMATCH rows": "mismatch",
    "NOT_VERIFIABLE rows": "nv",
    "only documented verdict labels": "labels_ok",
    "MATCH rows agree on expected/observed": "bad_match",
}

DYN242_PREFIX = {
    "total check rows": "rows",
    "unique check_id values": "unique_ids",
    "check_id sequence C001..C091": "seq_ok",
    "MATCH rows": "match",
    "MISMATCH rows": "mismatch",
    "NOT_VERIFIABLE rows": "nv",
    "verdicts partition total": "partition",
    "only documented verdict labels": "labels_ok",
    "MATCH rows agree on expected/observed": "bad_match",
}

JOIN_SOURCE = {
    "dyn237_join": "dyn237",
    "dyn221_join": "dyn221",
    "dyn217_join": "dyn217",
    "dyn209_join": "dyn209",
    "dyn172_join": "dyn172",
}

# Category group totals dyn-251 documents for dyn-246's CSV.
DYN246_GROUPS = {
    "artifact+verdicts of dyn-242": (
        ["dyn237_artifact", "dyn237_verdict_recount", "dyn237_category_recount"]),
    "join against dyn-237 CSV": (["dyn237_join"]),
    "dyn-237 note claims": (["note_claims"]),
    "direct join against dyn-221": (["dyn221_direct_join", "dyn221_category_join"]),
    "join against dyn-217/dyn-209/dyn-172": (
        ["dyn217_verdict_recount", "dyn209_verdict_recount", "dyn172_verdict_recount"]),
    "gate rows": (["gate_recount"]),
    "gates hash": (["input_integrity"]),
}

GATE_HEAD_KEY = {
    "gate1/frame_unaligned": "frame_unaligned",
    "gate2/offset_plus_angle": "offset_plus_angle",
    "gate3/steps_over_50_halfcyl": "steps_over_50_halfcyl",
}


def longest_prefix(description: str, mapping: dict[str, str]) -> str | None:
    hits = [prefix for prefix in mapping if description.startswith(prefix)]
    return max(hits, key=len) if hits else None


def note_needles(d: dict) -> dict[str, str]:
    s, head = d["sources"], d["head"]
    return {
        "dyn-251 headline": f"{s['dyn251']['rows']} comprobaciones: {s['dyn251']['match']} MATCH",
        "dyn-246 headline": f"{s['dyn246']['rows']} filas: {s['dyn246']['match']}/{s['dyn246']['rows']} MATCH",
        "dyn-221 headline": f"{s['dyn221']['rows']} filas = {s['dyn221']['match']} MATCH",
        "dyn-217 headline": (
            f"{s['dyn217']['rows']} filas = {s['dyn217']['match']} MATCH / "
            f"{s['dyn217']['mismatch']} MISMATCH / {s['dyn217']['nv']} NOT_VERIFIABLE"),
        "dyn-209 headline": (
            f"{s['dyn209']['rows']} filas = {s['dyn209']['match']} MATCH / "
            f"{s['dyn209']['mismatch']} MISMATCH / {s['dyn209']['nv']} NOT_VERIFIABLE"),
        "dyn-172 headline": (
            f"{s['dyn172']['rows']} filas = {s['dyn172']['match']} MATCH / "
            f"{s['dyn172']['mismatch']} MISMATCH / {s['dyn172']['nv']} NOT_VERIFIABLE"),
        "dyn-237 headline": f"{s['dyn237']['rows']} filas: {s['dyn237']['match']}/{s['dyn237']['rows']} MATCH",
        "dyn-242 headline": f"{s['dyn242']['rows']} filas: {s['dyn242']['match']}/{s['dyn242']['rows']} MATCH",
        "dyn-237 hash": f"`{str(s['dyn237']['sha'])[:8]}",
        "dyn-242 hash": f"`{str(s['dyn242']['sha'])[:8]}",
        "frame_unaligned": f"`frame_unaligned` **{head['frame_unaligned']}**",
        "offset_plus_angle": f"`offset_plus_angle` **{head['offset_plus_angle']}**",
        "steps_over_50_halfcyl": f"`steps_over_50_halfcyl` **{head['steps_over_50_halfcyl']}**",
    }


def resolve(row: dict[str, str], d: dict, needles: dict[str, str]) -> object:
    """Re-derive the value dyn-262's row is about, from the source files."""
    category, description = row["category"], row["description"]
    sources, gates, head = d["sources"], d["gates"], d["head"]

    if category == "dyn251_artifact":
        if description.startswith("checks CSV present"):
            return DYN251_CHECKS.is_file()
        if description.startswith("note present"):
            return DYN251_NOTE.is_file()
    elif category == "dyn251_structure":
        prefix = longest_prefix(description, STRUCTURE_PREFIX)
        if prefix:
            return sources["dyn251"][STRUCTURE_PREFIX[prefix]]
    elif category == "dyn251_category":
        return sources["dyn251"]["rows"]
    elif category == "dyn246_artifact":
        return sources["dyn246"]["sha"]
    elif category == "dyn246_structure":
        prefix = longest_prefix(description, STRUCTURE_PREFIX)
        if prefix:
            return sources["dyn246"][STRUCTURE_PREFIX[prefix]]
    elif category == "dyn242_recount":
        prefix = longest_prefix(description, DYN242_PREFIX)
        if prefix:
            return sources["dyn242"][DYN242_PREFIX[prefix]]
    elif category in JOIN_SOURCE:
        prefix = longest_prefix(description, STAT_PREFIX)
        if prefix:
            return sources[JOIN_SOURCE[category]][STAT_PREFIX[prefix]]
    elif category == "dyn246_category":
        group = next((name for name in DYN246_GROUPS
                      if description.startswith(f"rows in group {name}")), None)
        if group is not None:
            return sum(sources["dyn246"]["categories"][c] for c in DYN246_GROUPS[group])
    elif category == "dyn242_category_recount":
        cat = description[len("rows in category "):].split(":")[0]
        return sources["dyn242"]["categories"][cat]
    elif category == "dyn221_category_join":
        cat = description[len("rows in category "):].split(" recorded")[0]
        return sources["dyn221"]["categories"][cat]
    elif category == "dyn251_note_claim":
        label = description[len("note states "):]
        needle = needles[label]
        return needle in " ".join(DYN251_NOTE.read_text(encoding="utf-8").split())
    elif category == "input_integrity":
        if description.startswith("dyn-237"):
            return sources["dyn237"]["sha"]
        if description.startswith("dyn-242"):
            return sources["dyn242"]["sha"]
        if description.startswith("gates CSV"):
            return gates["sha"]
    elif category == "gate_recount":
        if description == "gate row count":
            return gates["rows"]
        if description == "passing gate rows":
            return gates["passed"]
        for label, key in GATE_HEAD_KEY.items():
            if description.startswith(label):
                value = head[key]
                if "measured in gates CSV" in description and gates[key] != value:
                    return f"{value} (gates CSV measured {gates[key]})"
                if "recorded by dyn-242" in description and dyn242_note_gate(key) != value:
                    return f"{value} (dyn-242 note records {dyn242_note_gate(key)})"
                return value
    raise KeyError(f"unmapped dyn-262 row: {category} / {description}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn262-csv", type=Path,
                        default=Path("/tmp/opencode/dyn269/dyn-262-checks.csv"))
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    d = derived()
    needles = note_needles(d)
    dyn262 = read_rows(args.dyn262_csv)

    rows: list[dict[str, str]] = []
    for row in dyn262:
        mine = str(resolve(row, d, needles))
        expected, observed = row["expected"], row["observed"]
        result = "MATCH" if expected == mine and observed == mine else "MISMATCH"
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "category": row["category"],
            "source": row["source"],
            "description": row["description"],
            "expected": expected,
            "observed": mine,
            "result": result,
        })

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    counts = Counter(row["result"] for row in rows)
    print(f"checks={len(rows)} matches={counts['MATCH']} "
          f"mismatches={counts['MISMATCH']} not_verifiable={counts['NOT_VERIFIABLE']}")
    for name in ("dyn221", "dyn217", "dyn209", "dyn172", "dyn237", "dyn242", "dyn246", "dyn251"):
        s = d["sources"][name]
        print(f"{name}: rows={s['rows']} MATCH={s['match']} MISMATCH={s['mismatch']} "
              f"NOT_VERIFIABLE={s['nv']}")
    head = d["head"]
    print(f"gates: frame_unaligned={head['frame_unaligned']} "
          f"offset_plus_angle={head['offset_plus_angle']} "
          f"steps_over_50_halfcyl={head['steps_over_50_halfcyl']}")


if __name__ == "__main__":
    main()
