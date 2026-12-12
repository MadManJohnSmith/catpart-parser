#!/usr/bin/env python3
"""Independently recount dyn-243 checks from the committed source CSVs.

All 132 core observations are recomputed from the committed dyn-183
parts/reps/summary CSVs and dyn-129 census, joining each part to dyn-129 by
sha256. The seven file-audit checks re-derive dyn-222 claims from its checks
CSV and verify that dyn-243 carries those checks unchanged. No aggregate from
dyn-243 is used to compute the core.

Pass the dyn-243 checks CSV under audit with ``--dyn243-checks`` (for example,
extracted from origin/fleet/dyn-243-dyn232-recount).
That file is only compared with this independently generated result.

    python scripts/triage/recount_dyn243.py --dyn243-checks /tmp/dyn-243-dyn232-recount-checks.csv
    python scripts/triage/recount_dyn243.py --check --dyn243-checks /tmp/dyn-243-dyn232-recount-checks.csv

CSV-only: no corpus, held-out v2, binaries, STEP files, or JSONL.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

PARTS_CSV = DATA / "dyn-183-mixedwrite-parts.csv"
REPS_CSV = DATA / "dyn-183-mixedwrite-reps.csv"
SUMMARY_CSV = DATA / "dyn-183-mixedwrite-summary.csv"
CENSUS129_CSV = DATA / "dyn-129-census.csv"
DYN222_CHECKS_CSV = DATA / "dyn-222-dyn216-recount-checks.csv"
DYN227_CHECKS_CSV = DATA / "dyn-227-dyn222-recount-checks.csv"
OUT_CSV = DATA / "dyn-249-dyn243-recount-checks.csv"

FIELDS = ["check_id", "category", "description",
          "expected", "observed", "result"]

PARTS_HEADER = (
    "sha256;frame_rank;split;path;kind;dyn129_failed_check;"
    "dyn129_error_class;disposition;size_bytes;spans_located;"
    "composite_spans;noncomposite_token_node_spans;"
    "noncomposite_pool_token_spans;pool_scan_errors;probed_span;"
    "span_container;span_block_start;body_bytes;pool_groups;"
    "token_nodes;nodes_decoded;reps_total;reps_absorbed;reps_forced;"
    "reps_forced_loose;reps_otro;reps_no_decoded;total_missing;"
    "total_surplus_forced;shipped_composite_outcome;verdict;detail"
)
REPS_HEADER = (
    "sha256;path;span_index;rep;group_offset;node_pos;law;elem;pts;"
    "pts_distinct;pool_walk;distinct;missing_exact;missing;"
    "surplus_distinct_minus_elem;rep_class"
)


def read_table(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(r) for r in reader]


def count(row: dict[str, str], column: str) -> int:
    """Integer cell; a blank means the part was not probed."""
    cell = row[column]
    return int(cell) if cell != "" else 0


def failure_cause(census_row: dict[str, str]) -> str:
    """dyn-129 partition label: failed check when present, else error class."""
    return census_row["failed_check"] or census_row["error_class"]


def rep_verdict(rep: dict[str, str]) -> str:
    """Classify a rep from its raw counts alone (dyn-183 predicate)."""
    missing = int(rep["missing"])
    surplus = int(rep["distinct"]) - int(rep["elem"])
    if missing == 0:
        return "absorbed"
    if missing != surplus:
        return "otro-residuo"
    if int(rep["pts"]) == int(rep["elem"]):
        return "patron-forzado"
    return "forzado-sin-pts-eq"


class Ledger:
    """Ordered check list; ids are assigned in insertion order."""

    def __init__(self) -> None:
        self.entries: list[tuple[str, str, Any, Any]] = []

    def want(self, category: str, description: str,
             expected: Any, observed: Any) -> None:
        self.entries.append((category, description, expected, observed))

    def rows(self) -> list[dict[str, str]]:
        rows = []
        for index, (category, description, expected, observed) in enumerate(
                self.entries, start=1):
            want, got = str(expected), str(observed)
            rows.append({
                "check_id": "C%03d" % index,
                "category": category,
                "description": description,
                "expected": want,
                "observed": got,
                "result": "MATCH" if want == got else "MISMATCH",
            })
        return rows


def build_core() -> list[dict[str, str]]:
    parts_head, parts = read_table(PARTS_CSV)
    reps_head, reps = read_table(REPS_CSV)
    summary_head, summary = read_table(SUMMARY_CSV)
    _census_head, census = read_table(CENSUS129_CSV)

    summary_map = {row["metric"]: row["value"] for row in summary}
    census_by_sha = {row["sha256"]: row for row in census}
    l2_fail = [row for row in census if row["l2_status"] == "fail"]
    paired = [(part, census_by_sha[part["sha256"]]) for part in parts]

    causes = Counter(failure_cause(c) for _p, c in paired)
    verdicts = Counter(p["verdict"] for p in parts)
    cross = Counter((failure_cause(c), p["verdict"]) for p, c in paired)

    def column_total(column: str) -> int:
        return sum(count(p, column) for p in parts)

    book = Ledger()

    # population and shape
    book.want("population", "parts header columns", PARTS_HEADER, ";".join(parts_head))
    book.want("population", "reps header columns", REPS_HEADER, ";".join(reps_head))
    book.want("population", "summary header columns", "metric;value", ";".join(summary_head))
    book.want("population", "parts rows", 101, len(parts))
    book.want("population", "unique part sha256", 101, len({p["sha256"] for p in parts}))
    book.want("population", "parts sorted by sha256", True,
              [p["sha256"] for p in parts] == sorted(p["sha256"] for p in parts))
    book.want("population", "frame_rank is 0..100 in sha order", True,
              [int(p["frame_rank"]) for p in parts] == list(range(101)))
    book.want("population", "reps rows", 3, len(reps))
    book.want("population", "unique (sha,span,rep) rep keys", 3,
              len({(r["sha256"], r["span_index"], r["rep"]) for r in reps}))
    book.want("population", "summary metrics", 21, len(summary))
    book.want("population", "summary metric keys unique", 21, len(summary_map))
    book.want("population", "all parts dev split", 101,
              sum(1 for p in parts if p["split"] == "dev"))

    # dyn-129 frame, per row
    book.want("frame129", "dyn-129 census rows", 103, len(census))
    book.want("frame129", "dyn-129 L2 failure rows", 101, len(l2_fail))
    book.want("frame129", "dyn-129 empty-mesh", 72,
              sum(1 for r in l2_fail if r["failed_check"] == "empty-mesh"))
    book.want("frame129", "dyn-129 missing-geometry-store", 19,
              sum(1 for r in l2_fail if r["error_class"] == "missing-geometry-store"))
    book.want("frame129", "dyn-129 empty-geometry-store", 10,
              sum(1 for r in l2_fail if r["error_class"] == "empty-geometry-store"))
    book.want("frame129", "dyn-129 partition sums to the 101 frame", 101,
              causes["empty-mesh"] + causes["missing-geometry-store"]
              + causes["empty-geometry-store"])
    book.want("frame129", "parts cause partition empty-mesh", 72, causes["empty-mesh"])
    book.want("frame129", "parts cause partition missing-geometry-store", 19,
              causes["missing-geometry-store"])
    book.want("frame129", "parts cause partition empty-geometry-store", 10,
              causes["empty-geometry-store"])
    book.want("frame129", "parts sha set == dyn-129 L2-fail sha set", True,
              {p["sha256"] for p in parts} == {r["sha256"] for r in l2_fail})
    for part_column, census_column in (
            ("path", "path"), ("kind", "kind"), ("disposition", "disposition"),
            ("dyn129_failed_check", "failed_check"),
            ("dyn129_error_class", "error_class")):
        book.want("frame129",
                  f"parts {part_column} matches dyn-129 row for every part", 101,
                  sum(1 for p, c in paired if p[part_column] == c[census_column]))

    # verdicts
    for name, total in (("sin-store", 38), ("no-alcanza-composite", 62),
                        ("patron-forzado", 1), ("patron-forzado-parcial", 0),
                        ("otro-residuo", 0), ("absorbed", 0),
                        ("composite-exported", 0)):
        book.want("verdict", f"verdict {name}", total, verdicts.get(name, 0))
    book.want("verdict", "verdict classes present", 3, len(verdicts))
    book.want("verdict", "verdicts sum to frame", 101, sum(verdicts.values()))
    book.want("verdict", "sin-store rows all spans_located=0", 38,
              sum(1 for p in parts if p["verdict"] == "sin-store"
                  and count(p, "spans_located") == 0))
    book.want("verdict", "no-alcanza-composite rows spans>0 and composite=0", 62,
              sum(1 for p in parts if p["verdict"] == "no-alcanza-composite"
                  and count(p, "spans_located") > 0
                  and count(p, "composite_spans") == 0))
    book.want("verdict", "patron-forzado rows spans=1 and composite=1", 1,
              sum(1 for p in parts if p["verdict"] == "patron-forzado"
                  and count(p, "spans_located") == 1
                  and count(p, "composite_spans") == 1))
    book.want("verdict", "spans_located total", 63, column_total("spans_located"))
    book.want("verdict", "composite_spans total", 1, column_total("composite_spans"))
    book.want("verdict", "pool_scan_errors total", 0, column_total("pool_scan_errors"))
    book.want("verdict", "parts with at least one located span", 63,
              sum(1 for p in parts if count(p, "spans_located") > 0))
    book.want("verdict", "parts with no located span", 38,
              sum(1 for p in parts if count(p, "spans_located") == 0))
    book.want("verdict", "non-probed parts (blank probed_span)", 100,
              sum(1 for p in parts if p["probed_span"] == ""))
    book.want("verdict", "parts with rep counters blank", 100,
              sum(1 for p in parts if p["reps_total"] == ""))

    # dyn-129 cause x verdict crosstab
    for cause, verdict, total in (
            ("empty-mesh", "no-alcanza-composite", 52),
            ("empty-mesh", "sin-store", 19),
            ("empty-mesh", "patron-forzado", 1),
            ("missing-geometry-store", "sin-store", 19),
            ("missing-geometry-store", "no-alcanza-composite", 0),
            ("missing-geometry-store", "patron-forzado", 0),
            ("empty-geometry-store", "no-alcanza-composite", 10),
            ("empty-geometry-store", "sin-store", 0),
            ("empty-geometry-store", "patron-forzado", 0)):
        book.want("crosstab", f"{cause} x {verdict}", total,
                  cross.get((cause, verdict), 0))

    # reps, PalmDown
    rep_shas = {r["sha256"] for r in reps}
    palm = next((p for p in parts if p["sha256"] in rep_shas), {})
    palm_sha = palm.get("sha256", "")
    palm129 = census_by_sha.get(palm_sha, {})
    rep0 = next((r for r in reps if r["rep"] == "0"), {})
    predicted = [rep_verdict(r) for r in reps]

    book.want("reps", "parts naming PalmDown5motors2", 1,
              sum(1 for p in parts if "PalmDown5motors2" in p["path"]))
    book.want("reps", "reps distinct sha256", 1, len(rep_shas))
    book.want("reps", "reps rows all PalmDown5motors2 path", 3,
              sum(1 for r in reps if "PalmDown5motors2" in r["path"]))
    book.want("reps", "reps rows all on parts PalmDown sha", 3,
              sum(1 for r in reps if r["sha256"] == palm_sha))
    book.want("reps", "reps span_index all 0", 3,
              sum(1 for r in reps if r["span_index"] == "0"))
    book.want("reps", "rep ids in order", "0;1;2",
              ";".join(r["rep"] for r in reps))
    book.want("reps", "rep0 elem", 64538, rep0.get("elem"))
    book.want("reps", "rep0 pts", 64538, rep0.get("pts"))
    book.want("reps", "rep0 pts == elem", True,
              rep0.get("pts") == rep0.get("elem"))
    book.want("reps", "rep0 pts_distinct", 64538, rep0.get("pts_distinct"))
    book.want("reps", "rep0 distinct", 64539, rep0.get("distinct"))
    book.want("reps", "rep0 pool_walk", 64539, rep0.get("pool_walk"))
    book.want("reps", "rep0 distinct - elem", 1,
              int(rep0["distinct"]) - int(rep0["elem"]) if rep0 else "missing")
    book.want("reps", "rep0 missing", 1, rep0.get("missing"))
    book.want("reps", "rep0 missing == distinct - elem (64539-64538)", True,
              bool(rep0) and rep0["missing"] == str(
                  int(rep0["distinct"]) - int(rep0["elem"])))
    book.want("reps", "rep0 missing_exact", 1, rep0.get("missing_exact"))
    book.want("reps", "rep0 surplus_distinct_minus_elem", 1,
              rep0.get("surplus_distinct_minus_elem"))
    book.want("reps", "rep0 recorded rep_class", "patron-forzado",
              rep0.get("rep_class"))
    book.want("reps", "rep0 strict forced predicate holds", True,
              bool(rep0) and rep_verdict(rep0) == "patron-forzado")
    book.want("reps", "reps matching strict patron-forzado predicate", 1,
              predicted.count("patron-forzado"))
    book.want("reps", "reps matching absorbed predicate (missing=0)", 2,
              predicted.count("absorbed"))
    book.want("reps", "reps matching forzado-sin-pts-eq predicate", 0,
              predicted.count("forzado-sin-pts-eq"))
    book.want("reps", "reps matching otro-residuo predicate", 0,
              predicted.count("otro-residuo"))
    book.want("reps", "recorded rep_class == predicate class for every rep", 3,
              sum(1 for r, c in zip(reps, predicted) if r["rep_class"] == c))
    for name, total in (("patron-forzado", 1), ("absorbed", 2),
                        ("otro-residuo", 0), ("forzado-sin-pts-eq", 0),
                        ("no-decoded-rep", 0)):
        book.want("reps", f"reps recorded {name}", total,
                  sum(1 for r in reps if r["rep_class"] == name))
    book.want("reps", "parts with reps probed (reps_total>0)", 1,
              sum(1 for p in parts if count(p, "reps_total") > 0))
    for column, total in (("reps_total", 3), ("reps_absorbed", 2),
                          ("reps_forced", 1), ("reps_forced_loose", 0),
                          ("reps_otro", 0), ("reps_no_decoded", 0),
                          ("total_missing", 1), ("total_surplus_forced", 1)):
        book.want("reps", f"parts {column} sum", total, column_total(column))
    book.want("reps", "parts reps_forced sum == reps.csv forced count",
              sum(1 for r in reps if r["rep_class"] == "patron-forzado"),
              column_total("reps_forced"))
    book.want("reps", "parts reps_absorbed sum == reps.csv absorbed count",
              sum(1 for r in reps if r["rep_class"] == "absorbed"),
              column_total("reps_absorbed"))
    book.want("reps", "PalmDown dyn-129 cause is empty-mesh", "empty-mesh",
              failure_cause(palm129) if palm129 else "missing")
    book.want("reps", "PalmDown dyn-129 disposition", "no-e5-geometry",
              palm129.get("disposition"))
    book.want("reps", "PalmDown shipped outcome", "died-at-absorption",
              palm.get("shipped_composite_outcome"))

    # stage-13 corner
    book.want("stage13", "noncomposite token-node spans total", 44,
              column_total("noncomposite_token_node_spans"))
    book.want("stage13", "noncomposite pool+token spans total", 0,
              column_total("noncomposite_pool_token_spans"))
    book.want("stage13", "parts with noncomposite token-node spans", 44,
              sum(1 for p in parts
                  if count(p, "noncomposite_token_node_spans") > 0))
    book.want("stage13", "parts with noncomposite pool+token spans", 0,
              sum(1 for p in parts
                  if count(p, "noncomposite_pool_token_spans") > 0))
    book.want("stage13", "token-node parts all no-alcanza-composite", 44,
              sum(1 for p in parts
                  if count(p, "noncomposite_token_node_spans") > 0
                  and p["verdict"] == "no-alcanza-composite"))
    book.want("stage13", "noncomposite_token_node_spans == 1 rows", 44,
              sum(1 for p in parts if p["noncomposite_token_node_spans"] == "1"))
    book.want("stage13", "noncomposite_token_node_spans == 0 rows", 57,
              sum(1 for p in parts if p["noncomposite_token_node_spans"] == "0"))
    book.want("stage13", "noncomposite_pool_token_spans == 0 rows", 101,
              sum(1 for p in parts if p["noncomposite_pool_token_spans"] == "0"))
    book.want("stage13", "PalmDown noncomposite token spans", 0,
              palm.get("noncomposite_token_node_spans"))
    book.want("stage13", "PalmDown noncomposite pool+token spans", 0,
              palm.get("noncomposite_pool_token_spans"))

    # shipped outcome
    book.want("outcome", "shipped died-at-absorption parts", 1,
              sum(1 for p in parts
                  if p["shipped_composite_outcome"] == "died-at-absorption"))
    book.want("outcome", "shipped outcome blank (not-run) parts", 100,
              sum(1 for p in parts if p["shipped_composite_outcome"] == ""))
    book.want("outcome", "patron-forzado parts died at absorption", 1,
              sum(1 for p in parts if p["verdict"] == "patron-forzado"
                  and p["shipped_composite_outcome"] == "died-at-absorption"))

    # dyn-183 summary: every metric recomputed from parts + reps
    recomputed: dict[str, Any] = {
        "frame_parts": len(parts),
        "rep_rows": len(reps),
        "parts_with_reps": sum(1 for p in parts if count(p, "reps_total") > 0),
        "verdict:no-alcanza-composite": verdicts.get("no-alcanza-composite", 0),
        "verdict:patron-forzado": verdicts.get("patron-forzado", 0),
        "verdict:sin-store": verdicts.get("sin-store", 0),
        "by_dyn129:empty-geometry-store:no-alcanza-composite":
            cross.get(("empty-geometry-store", "no-alcanza-composite"), 0),
        "by_dyn129:empty-mesh:no-alcanza-composite":
            cross.get(("empty-mesh", "no-alcanza-composite"), 0),
        "by_dyn129:empty-mesh:patron-forzado":
            cross.get(("empty-mesh", "patron-forzado"), 0),
        "by_dyn129:empty-mesh:sin-store":
            cross.get(("empty-mesh", "sin-store"), 0),
        "by_dyn129:missing-geometry-store:sin-store":
            cross.get(("missing-geometry-store", "sin-store"), 0),
        "shipped_outcome:not-run":
            sum(1 for p in parts if p["shipped_composite_outcome"] == ""),
        "shipped_outcome:died-at-absorption":
            sum(1 for p in parts
                if p["shipped_composite_outcome"] == "died-at-absorption"),
        "forced_parts_died_at_absorption":
            sum(1 for p in parts if p["verdict"] == "patron-forzado"
                and p["shipped_composite_outcome"] == "died-at-absorption"),
        "forced_reps_total": column_total("reps_forced"),
        "forced_surplus_total": column_total("total_surplus_forced"),
        "noncomposite_token_node_spans_total":
            column_total("noncomposite_token_node_spans"),
        "noncomposite_pool_token_spans_total":
            column_total("noncomposite_pool_token_spans"),
        "pool_scan_errors_total": column_total("pool_scan_errors"),
        "spans_located_total": column_total("spans_located"),
        "palmdown_verdict": palm.get("verdict", ""),
    }
    for row in summary:
        metric = row["metric"]
        book.want("summary", f"summary metric {metric}",
                  summary_map.get(metric), recomputed.get(metric))

    return book.rows()


def tail_claims(dyn222_head: list[str], dyn222_rows: list[dict[str, str]],
                core: list[dict[str, str]]) -> list[tuple[str, Any, Any]]:
    """Re-derive the seven dyn222file claims from dyn-222's checks file."""
    first_132 = dyn222_rows[:132]
    return [
        ("dyn-222 checks header columns",
         "check_id;category;description;expected;observed;result",
         ";".join(dyn222_head)),
        ("dyn-222 checks rows", 139, len(dyn222_rows)),
        ("dyn-222 checks ids C001..C139 sequential", True,
         [r["check_id"] for r in dyn222_rows]
         == ["C%03d" % i for i in range(1, 140)]),
        ("dyn-222 checks rows result MATCH", 139,
         sum(1 for r in dyn222_rows if r["result"] == "MATCH")),
        ("dyn-222 checks core descriptions == recomputed core", True,
         [r["description"] for r in first_132]
         == [c["description"] for c in core]),
        ("dyn-222 checks core categories == recomputed core", True,
         [r["category"] for r in first_132]
         == [c["category"] for c in core]),
        ("dyn-222 checks core (expected,observed) == recomputed core pairs", 132,
         sum(1 for r, c in zip(first_132, core)
             if (r["expected"], r["observed"]) == (c["expected"], c["observed"]))),
    ]


def build_checks(dyn227_path: Path, dyn222_path: Path) -> list[dict[str, str]]:
    core = build_core()

    dyn227_head, dyn227_rows = read_table(dyn227_path)
    dyn222_head, dyn222_rows = read_table(dyn222_path)
    dyn227_core = dyn227_rows[:132]
    tail = dyn227_rows[132:]

    book = Ledger()
    book.want("dyn227file", "dyn-227 checks header columns",
              "check_id;category;description;expected;observed;result",
              ";".join(dyn227_head))
    book.want("dyn227file", "dyn-227 checks rows", 139, len(dyn227_rows))
    book.want("dyn227file", "dyn-227 checks ids C001..C139 sequential", True,
              [r["check_id"] for r in dyn227_rows]
              == ["C%03d" % i for i in range(1, 140)])
    book.want("dyn227file", "dyn-227 checks rows result MATCH", 139,
              sum(1 for r in dyn227_rows if r["result"] == "MATCH"))
    book.want("dyn227file",
              "dyn-227 checks core (description,category) == recomputed core",
              132,
              sum(1 for r, c in zip(dyn227_core, core)
                  if (r["description"], r["category"])
                  == (c["description"], c["category"])))
    book.want("dyn227file",
              "dyn-227 checks core (expected,observed) == recomputed core pairs",
              132,
              sum(1 for r, c in zip(dyn227_core, core)
                  if (r["expected"], r["observed"]) == (c["expected"], c["observed"])))
    # The seven tail rows audit dyn-222's file; count how many of them
    # match the same claims re-derived here.
    claims = tail_claims(dyn222_head, dyn222_rows, core)
    tail_true = sum(
        1 for row, (_desc, want, got) in zip(tail, claims)
        if row["description"] == _desc
        and (row["expected"], row["observed"]) == (str(want), str(got)))
    book.want("dyn227file", "dyn-227 checks dyn222file tail claims true", 7,
              tail_true)

    rows = core + book.rows()
    for index, row in enumerate(rows, start=1):
        row["check_id"] = "C%03d" % index
    return rows


def write_rows(path: Path, rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn227-checks", type=Path, default=DYN227_CHECKS_CSV)
    parser.add_argument("--dyn222-checks", type=Path, default=DYN222_CHECKS_CSV)
    parser.add_argument("--dyn243-checks", type=Path,
                        help="dyn-243 claims CSV to compare with the independent recount")
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    parser.add_argument("--check", action="store_true",
                        help="compare the committed checks CSV with a fresh recount")
    args = parser.parse_args()

    rows = build_checks(args.dyn227_checks, args.dyn222_checks)
    failures = [r for r in rows if r["result"] == "MISMATCH"]
    dyn243_matches = True
    if args.dyn243_checks:
        _target_head, target_rows = read_table(args.dyn243_checks)
        dyn243_matches = target_rows == rows

    if args.check:
        _head, committed = read_table(args.out)
        if committed != rows:
            print(f"MISMATCH: {args.out} differs from a fresh recount")
            return 1
        if not dyn243_matches:
            print(f"MISMATCH: {args.dyn243_checks} differs from the independent recount")
            return 1
        print(f"ok: {args.out} ({len(rows)} checks, {len(failures)} mismatches)")
        return 1 if failures else 0

    write_rows(args.out, rows)
    print(f"dyn-243 recount: {len(rows)} checks, {len(failures)} mismatches")
    print(f"output: {args.out}")
    if args.dyn243_checks:
        print(f"dyn-243 claim file exact match: {dyn243_matches}")
    for row in failures:
        print(f"  {row['check_id']} {row['category']}: {row['description']} "
              f"expected={row['expected']} observed={row['observed']}")
    return 1 if failures or not dyn243_matches else 0


if __name__ == "__main__":
    sys.exit(main())
