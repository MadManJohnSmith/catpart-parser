#!/usr/bin/env python3
"""Independently recount dyn-251's recount of dyn-246.

Every figure is re-derived from the committed check CSVs of dyn-221, dyn-217,
dyn-209 and dyn-172, from the dyn-237, dyn-242 and dyn-246 check CSVs and from
the committed phase-2 summary for the gate headlines. No count is taken from
dyn-251's script, note or aggregates: each value is computed from the source
file and only then joined back to the row dyn-251 published for it.

dyn-251's artifacts are still unmerged and are passed in materialized with
``git show``; the source CSVs are in main.

It only reads committed CSV artifacts; it never opens the runtime corpus, STEP
exports, JSONL files or held-out v2, and it never writes to the dyn-251 or
dyn-246 artifacts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DYN246_CHECKS = Path("docs/evidence/data/dyn-246-dyn242-recount-checks.csv")
DYN242_CHECKS = Path("docs/evidence/data/dyn-242-dyn237-recount-checks.csv")
DYN237_CHECKS = Path("docs/evidence/data/dyn-237-dyn228-recount-checks.csv")
GATES = Path("docs/evidence/data/dyn-130-phase2-gates.csv")
SUMMARY = Path("docs/evidence/data/dyn-130-phase2-summary.csv")

SOURCE_CHECKS = {
    "dyn221": Path("docs/evidence/data/dyn-221-dyn217-recount-checks.csv"),
    "dyn217": Path("docs/evidence/data/dyn-217-dyn209-recount-checks.csv"),
    "dyn209": Path("docs/evidence/data/dyn-209-dyn172-recount-checks.csv"),
    "dyn172": Path("docs/evidence/data/dyn-172-wave6-recount-checks.csv"),
}

DOCUMENTED_VERDICTS = {"MATCH", "MISMATCH", "NOT_VERIFIABLE"}

OUT = DATA / "dyn-262-dyn251-recount-checks.csv"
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
    verdicts = [row["result"] for row in rows]
    counts = Counter(verdicts)
    match, mismatch, nv = counts["MATCH"], counts["MISMATCH"], counts["NOT_VERIFIABLE"]
    return {
        "rows": len(rows),
        "unique_ids": len(set(ids)),
        "seq_ok": ids == [f"C{i:03d}" for i in range(1, len(rows) + 1)],
        "match": match,
        "mismatch": mismatch,
        "nv": nv,
        "partition": match + mismatch + nv,
        "labels_ok": set(verdicts) <= DOCUMENTED_VERDICTS,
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


def derived() -> dict[str, dict[str, object]]:
    """All figures re-derived from the committed source files."""
    sources = {name: stats(path) for name, path in SOURCE_CHECKS.items()}
    sources["dyn237"] = stats(DYN237_CHECKS)
    sources["dyn242"] = stats(DYN242_CHECKS)
    sources["dyn246"] = stats(DYN246_CHECKS)

    gates_rows = read_rows(GATES)
    gates = {
        "rows": len(gates_rows),
        "passed": sum(1 for row in gates_rows if row["passed"] == "1"),
        "g1": int(next(r["measured"] for r in gates_rows if r["gate"] == "gate1"
                       and r["key"] == "frame_unaligned")),
        "g2": int(next(r["measured"] for r in gates_rows if r["gate"] == "gate2"
                       and r["key"] == "offset_plus_angle")),
        "g3": int(next(r["measured"] for r in gates_rows if r["gate"] == "gate3"
                       and r["key"] == "steps_over_50_halfcyl")),
        "sha": sha256(GATES),
    }
    head = {
        "frame_unaligned": summary_count("unmatched_reason", "frame_unaligned"),
        "offset": summary_count("unmatched_reason", "offset_or_radius_mismatch"),
        "angle": summary_count("unmatched_reason", "angle_mismatch"),
        "steps_over_50_halfcyl": summary_count("verdict", "steps_over_50_halfcyl"),
    }
    head["offset_plus_angle"] = head["offset"] + head["angle"]
    return {"sources": sources, "gates": gates, "head": head}


# Description prefix -> stat name, per join category of dyn-251's CSV.
SOURCE_STATS = {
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

JOIN_MAP: dict[str, dict[str, tuple[str, str]]] = {
    "dyn246_artifact": {"checks CSV sha256 (pinned)": ("source:dyn246", "sha")},
    "dyn246_structure": {
        "unique check_id values equal row count": ("source:dyn246", "unique_ids"),
        "check_id sequence is C001..Cnnn": ("source:dyn246", "seq_ok"),
        "verdicts partition all rows": ("source:dyn246", "partition"),
        "MATCH + MISMATCH + NOT_VERIFIABLE equal row count": ("source:dyn246", "partition"),
        "MATCH rows equal row count (no MISMATCH)": ("source:dyn246", "match"),
        "MISMATCH rows": ("source:dyn246", "mismatch"),
        "NOT_VERIFIABLE rows": ("source:dyn246", "nv"),
        "only documented verdict labels": ("source:dyn246", "labels_ok"),
        "MATCH rows agree on expected/observed": ("source:dyn246", "bad_match"),
    },
    "dyn242_recount": {
        "total check rows": ("source:dyn242", "rows"),
        "unique check_id values": ("source:dyn242", "unique_ids"),
        "check_id sequence C001..C091": ("source:dyn242", "seq_ok"),
        "MATCH rows": ("source:dyn242", "match"),
        "MISMATCH rows": ("source:dyn242", "mismatch"),
        "NOT_VERIFIABLE rows": ("source:dyn242", "nv"),
        "verdicts partition total": ("source:dyn242", "partition"),
        "only documented verdict labels": ("source:dyn242", "labels_ok"),
        "MATCH rows agree on expected/observed": ("source:dyn242", "bad_match"),
    },
    "dyn237_join": {prefix: ("source:dyn237", stat) for prefix, stat in SOURCE_STATS.items()},
    "dyn221_join": {prefix: ("source:dyn221", stat) for prefix, stat in SOURCE_STATS.items()},
    "dyn217_join": {prefix: ("source:dyn217", stat) for prefix, stat in SOURCE_STATS.items()},
    "dyn209_join": {prefix: ("source:dyn209", stat) for prefix, stat in SOURCE_STATS.items()},
    "dyn172_join": {prefix: ("source:dyn172", stat) for prefix, stat in SOURCE_STATS.items()},
    "gate_recount": {
        "gate row count": ("gates", "rows"),
        "passing gate rows": ("gates", "passed"),
        "gate1/frame_unaligned": ("head", "frame_unaligned"),
        "gate2/offset_plus_angle": ("head", "offset_plus_angle"),
        "gate3/steps_over_50_halfcyl": ("head", "steps_over_50_halfcyl"),
    },
    "input_integrity": {
        "dyn-237 checks CSV SHA-256 equals pinned": ("source:dyn237", "sha"),
        "dyn-242 checks CSV SHA-256 equals pinned": ("source:dyn242", "sha"),
        "gates CSV SHA-256 recorded by dyn-246 equals committed file": ("gates", "sha"),
    },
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


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, source: str, description: str,
            expected: object, observed: object) -> None:
        expected_s, observed_s = str(expected), str(observed)
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": expected_s,
            "observed": observed_s,
            "result": "MATCH" if expected_s == observed_s else "MISMATCH",
        })


def lookup(derived_all: dict, scope: str, stat: str) -> object:
    if ":" in scope:
        section, name = scope.split(":")
        if section == "source":
            return derived_all["sources"][name][stat]
        return derived_all[section][name][stat]
    return derived_all[scope][stat]


def join_checks(checks: Checks, dyn251: list[dict[str, str]], derived_all: dict) -> None:
    unmapped: list[str] = []
    for row in dyn251:
        mapping = JOIN_MAP.get(row["category"], {})
        prefixes = [p for p in mapping if row["description"].startswith(p)]
        if not prefixes:
            continue
        prefix = max(prefixes, key=len)
        scope, stat = mapping[prefix]
        observed = lookup(derived_all, scope, stat)
        checks.add(row["category"], row["source"], row["description"],
                   row["expected"], observed)
    # Category-group claims about dyn-246's own CSV and the dyn-242/dyn-221 CSVs.
    for row in dyn251:
        desc = row["description"]
        if row["category"] == "dyn246_category" and desc.startswith("rows in group "):
            group = next((key for key in DYN246_GROUPS
                          if desc.startswith(f"rows in group {key}")), None)
            if group is not None:
                observed = sum(derived_all["sources"]["dyn246"]["categories"][c]
                               for c in DYN246_GROUPS[group])
                checks.add(row["category"], row["source"], desc, row["expected"], observed)
            else:
                unmapped.append(desc)
        elif row["category"] == "dyn242_category_recount" and desc.startswith(
                "rows in category "):
            cat = desc[len("rows in category "):].split(":")[0]
            observed = derived_all["sources"]["dyn242"]["categories"][cat]
            checks.add(row["category"], row["source"], desc, row["expected"], observed)
        elif row["category"] == "dyn221_category_join" and desc.startswith(
                "rows in category "):
            cat = desc[len("rows in category "):].split(" recorded")[0]
            observed = derived_all["sources"]["dyn221"]["categories"][cat]
            checks.add(row["category"], row["source"], desc, row["expected"], observed)
    for desc in unmapped:
        checks.add("dyn246_category", "docs/evidence/data/dyn-246-dyn242-recount-checks.csv",
                   desc, "mapped", "unmapped")


def structure_checks(checks: Checks, dyn251_path: Path) -> None:
    s = stats(dyn251_path)
    src = str(dyn251_path)
    checks.add("dyn251_structure", src, "unique check_id values equal row count",
               s["rows"], s["unique_ids"])
    checks.add("dyn251_structure", src, "check_id sequence is C001..Cnnn",
               True, s["seq_ok"])
    checks.add("dyn251_structure", src, "verdicts partition all rows",
               s["rows"], s["partition"])
    checks.add("dyn251_structure", src, "MATCH + MISMATCH + NOT_VERIFIABLE equal row count",
               s["rows"], s["match"] + s["mismatch"] + s["nv"])
    checks.add("dyn251_structure", src, "MATCH rows equal row count (no MISMATCH)",
               s["rows"], s["match"])
    checks.add("dyn251_structure", src, "MISMATCH rows", 0, s["mismatch"])
    checks.add("dyn251_structure", src, "NOT_VERIFIABLE rows", 0, s["nv"])
    checks.add("dyn251_structure", src, "only documented verdict labels",
               True, s["labels_ok"])
    checks.add("dyn251_structure", src, "MATCH rows agree on expected/observed",
               0, s["bad_match"])
    checks.add("dyn251_category", src, "category counts sum to the CSV total",
               s["rows"], sum(s["categories"].values()))


def note_checks(checks: Checks, note_path: Path, derived_all: dict) -> None:
    text = " ".join(note_path.read_text(encoding="utf-8").split())
    src = str(note_path)
    s = derived_all["sources"]
    head = derived_all["head"]
    claims = {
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
    for label, needle in claims.items():
        checks.add("dyn251_note_claim", src, f"note states {label}", True, needle in text)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn251-csv", type=Path,
                        default=Path("/tmp/dyn-251-dyn246-recount-checks.csv"))
    parser.add_argument("--dyn251-note", type=Path,
                        default=Path("/tmp/2026-12-12-dyn-251-dyn246-recount.md"))
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    derived_all = derived()
    derived_all["sources"]["dyn251"] = stats(args.dyn251_csv)
    dyn251 = read_rows(args.dyn251_csv)

    checks = Checks()
    for name in ("dyn251_artifact",):
        checks.add(name, str(args.dyn251_csv), "checks CSV present",
                   True, args.dyn251_csv.is_file())
        checks.add(name, str(args.dyn251_note), "note present",
                   True, args.dyn251_note.is_file())
    structure_checks(checks, args.dyn251_csv)
    join_checks(checks, dyn251, derived_all)
    note_checks(checks, args.dyn251_note, derived_all)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(checks.rows)

    counts = Counter(row["result"] for row in checks.rows)
    print(f"checks={len(checks.rows)} matches={counts['MATCH']} "
          f"mismatches={counts['MISMATCH']} not_verifiable={counts['NOT_VERIFIABLE']}")
    for name in ("dyn221", "dyn217", "dyn209", "dyn172", "dyn237", "dyn242", "dyn246", "dyn251"):
        s = derived_all["sources"][name]
        print(f"{name}: rows={s['rows']} MATCH={s['match']} MISMATCH={s['mismatch']} "
              f"NOT_VERIFIABLE={s['nv']}")
    head = derived_all["head"]
    print(f"gates: frame_unaligned={head['frame_unaligned']} "
          f"offset_plus_angle={head['offset_plus_angle']} "
          f"steps_over_50_halfcyl={head['steps_over_50_halfcyl']}")


if __name__ == "__main__":
    main()
