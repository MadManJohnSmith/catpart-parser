#!/usr/bin/env python3
"""Recount verdicts in dyn-217, dyn-209 and dyn-172 check CSVs.

The source verdict totals are computed directly from each CSV's ``result``
column.  No counts or result rows are imported from the dyn-217 note or its
audit script.  The audit reads committed CSV evidence only; it never opens
runtime exports, STEP files, JSONL, or held-out v2.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-221-dyn217-recount-checks.csv"

INPUTS = {
    "dyn-217": {
        "rows": 375,
        "MATCH": 374,
        "MISMATCH": 0,
        "NOT_VERIFIABLE": 1,
        "sha256": "6bf17b3c328d00f94f6bdbe725a9a565f4fe50908a47d1068ce23dcb692e701d",
    },
    "dyn-209": {
        "rows": 343,
        "MATCH": 342,
        "MISMATCH": 0,
        "NOT_VERIFIABLE": 1,
        "sha256": "6d331aa94ad2ce424ea9b8e44d25a4428d7875393bd3e64855fe2f89fc20dc20",
    },
    "dyn-172": {
        "rows": 688,
        "MATCH": 675,
        "MISMATCH": 0,
        "NOT_VERIFIABLE": 13,
        "sha256": "5f129857abce404a2eb012ef422c82ee6331dd832c6fef784b96b9919a9d3367",
    },
}

GATES = {
    "gate1/frame_unaligned": 4,
    "gate2/offset_plus_angle": 8122,
    "gate3/steps_over_50_halfcyl": 0,
}


class Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def compare(self, category: str, source: str, description: str,
                expected: object, observed: object) -> None:
        expected_text, observed_text = str(expected), str(observed)
        self.rows.append({
            "check_id": f"C{len(self.rows) + 1:03d}",
            "category": category,
            "source": source,
            "description": description,
            "expected": expected_text,
            "observed": observed_text,
            "result": "MATCH" if expected_text == observed_text else "MISMATCH",
        })

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "source", "description",
                            "expected", "observed", "result"],
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(self.rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def recount(audit: Audit, label: str, path: Path) -> None:
    rows = read_csv(path)
    source = f"docs/evidence/data/{path.name}"
    expected = INPUTS[label]
    verdicts = Counter(row.get("result", "") for row in rows)
    audit.compare("verdict_recount", source, "CSV rows", expected["rows"], len(rows))
    ids = [row.get("check_id", "") for row in rows]
    audit.compare("structure", source, "unique check_id values", len(rows), len(set(ids)))
    audit.compare("structure", source, "consecutive C001..Cnnn IDs", True,
                  ids == [f"C{i:03d}" for i in range(1, len(rows) + 1)])
    for verdict in ("MATCH", "MISMATCH", "NOT_VERIFIABLE"):
        audit.compare("verdict_recount", source, f"{verdict} rows",
                      expected[verdict], verdicts[verdict])
    audit.compare("structure", source, "verdicts partition all rows", len(rows),
                  sum(verdicts.values()))
    audit.compare("structure", source, "only documented verdict labels", True,
                  set(verdicts) <= {"MATCH", "MISMATCH", "NOT_VERIFIABLE"})
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    audit.compare("input_integrity", source, "source CSV SHA-256",
                  expected["sha256"], digest)


def recount_gates(audit: Audit, path: Path) -> None:
    rows = read_csv(path)
    source = "docs/evidence/data/dyn-130-phase2-gates.csv"
    indexed = {(row["gate"], row["key"]): row for row in rows}
    for label, measured in GATES.items():
        gate, key = label.split("/", 1)
        row = indexed.get((gate, key))
        observed = row.get("measured", "MISSING") if row else "MISSING"
        audit.compare("gate_recount", source, f"{label} measured", measured, observed)
    audit.compare("input_integrity", source, "dyn-130 phase-2 gates CSV SHA-256",
                  "dd8a682be7c57e2b68c164ddaf38182d6ccfce8001b4b4c238141ccb6fbfb733",
                  hashlib.sha256(path.read_bytes()).hexdigest())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn217-csv", type=Path, required=True,
                        help="dyn-217 published checks CSV")
    parser.add_argument("--dyn209-csv", type=Path, required=True,
                        help="dyn-209 source checks CSV")
    parser.add_argument("--dyn172-csv", type=Path,
                        default=DATA / "dyn-172-wave6-recount-checks.csv",
                        help="dyn-172 source checks CSV")
    parser.add_argument("--gates-csv", type=Path,
                        default=DATA / "dyn-130-phase2-gates.csv",
                        help="committed dyn-130 gate measurements CSV")
    parser.add_argument("--out", type=Path, default=OUT,
                        help="checks CSV destination")
    args = parser.parse_args()

    audit = Audit()
    recount(audit, "dyn-217", args.dyn217_csv)
    recount(audit, "dyn-209", args.dyn209_csv)
    recount(audit, "dyn-172", args.dyn172_csv)
    recount_gates(audit, args.gates_csv)
    audit.write(args.out)

    results = Counter(row["result"] for row in audit.rows)
    print(f"checks={len(audit.rows)} matches={results['MATCH']} "
          f"mismatches={results['MISMATCH']} not_verifiable={results['NOT_VERIFIABLE']}")
    print(f"csv={args.out}")
    for label, path in (("dyn-217", args.dyn217_csv),
                        ("dyn-209", args.dyn209_csv),
                        ("dyn-172", args.dyn172_csv)):
        verdicts = Counter(row["result"] for row in read_csv(path))
        print(f"{label}: rows={sum(verdicts.values())} "
              f"MATCH={verdicts['MATCH']} MISMATCH={verdicts['MISMATCH']} "
              f"NOT_VERIFIABLE={verdicts['NOT_VERIFIABLE']}")
    return int(results["MISMATCH"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())
