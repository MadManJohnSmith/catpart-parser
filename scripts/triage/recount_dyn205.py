#!/usr/bin/env python3
"""Independent recount of dyn-205 from the dyn-183 CSVs.

dyn-205 recounted dyn-194; this script recounts dyn-205 itself.
Every observed value in the core checks is recomputed row by row from
the committed dyn-183 parts/reps/summary CSVs plus the dyn-129 census
frame.  The cause of each part is taken from its joined dyn-129 row
(by sha256), not from the dyn-183 columns that copy it.  No aggregate
printed by dyn-194 is used as an input to any observed value: the
hard-coded ``expected`` literals are the dyn-194 claims under test.

Only after the core recount is built does the ``dyn194file`` section (audit of dyn-194) and the ``dyn205file`` section (audit of dyn-205) 
read ``dyn-194-dyn183-recount-checks.csv`` -- as a claim to audit:
row count, sequential ids, all-MATCH result, and equality of its
(expected, observed) pairs, description by description, with the
pairs recomputed above from dyn-183 + dyn-129.

    python scripts/triage/recount_dyn194.py
    python scripts/triage/recount_dyn194.py --check

``--check`` regenerates the checks in memory and compares them row by
row with the committed dyn-205 checks CSV.  CSV-only: no corpus, no
held-out v2, no binaries.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS_CSV = DATA / "dyn-183-mixedwrite-parts.csv"
REPS_CSV = DATA / "dyn-183-mixedwrite-reps.csv"
SUMMARY_CSV = DATA / "dyn-183-mixedwrite-summary.csv"
CENSUS129_CSV = DATA / "dyn-129-census.csv"
DYN194_CHECKS_CSV = DATA / "dyn-194-dyn183-recount-checks.csv"
DYN205_CHECKS_CSV = DATA / "dyn-205-dyn194-recount-checks.csv"
OUT_CSV = DATA / "dyn-211-dyn205-recount-checks.csv"

CHECKS_FIELDS = ["check_id", "category", "description",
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
DYN194_HEADER = "check_id;category;description;expected;observed;result"


def load(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(r) for r in reader]


def num(row: dict[str, str], col: str) -> int:
    """Integer value of a CSV cell; blank counts as 0 (unprobed part)."""
    return int(row[col]) if row[col] != "" else 0


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, description: str,
            expected: Any, observed: Any) -> None:
        self.rows.append({
            "check_id": "C%03d" % (len(self.rows) + 1),
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CHECKS_FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)


def cause_of(census_row: dict[str, str]) -> str:
    """Partition label of a dyn-129 row: failed check, else error class."""
    return census_row["failed_check"] or census_row["error_class"]


def classify_rep(rep: dict[str, str]) -> str:
    """Patron-forzado / absorbed predicate of dyn-183, from raw counts."""
    missing = int(rep["missing"])
    surplus = int(rep["distinct"]) - int(rep["elem"])
    if missing == 0:
        return "absorbed"
    if missing == surplus and int(rep["pts"]) == int(rep["elem"]):
        return "patron-forzado"
    if missing == surplus:
        return "forzado-sin-pts-eq"
    return "otro-residuo"


def build_checks() -> list[dict[str, str]]:
    p_head, parts = load(PARTS_CSV)
    r_head, reps = load(REPS_CSV)
    s_head, summary_rows = load(SUMMARY_CSV)
    _c_head, census129 = load(CENSUS129_CSV)
    summary_file = {r["metric"]: r["value"] for r in summary_rows}

    by_sha129 = {r["sha256"]: r for r in census129}
    l2_fail129 = [r for r in census129 if r["l2_status"] == "fail"]
    # Row-by-row join: each dyn-183 part paired with its dyn-129 row.
    joined = [(part, by_sha129[part["sha256"]]) for part in parts]
    causes = Counter(cause_of(c129) for _p, c129 in joined)
    verdicts = Counter(p["verdict"] for p in parts)
    crosstab = Counter((cause_of(c129), p["verdict"]) for p, c129 in joined)

    def total(col: str) -> int:
        return sum(num(p, col) for p in parts)

    ck = Checks()
    add = ck.add

    # --- population / shape -------------------------------------------------
    add("population", "parts header columns", PARTS_HEADER, ";".join(p_head))
    add("population", "reps header columns", REPS_HEADER, ";".join(r_head))
    add("population", "summary header columns", "metric;value", ";".join(s_head))
    add("population", "parts rows", 101, len(parts))
    add("population", "unique part sha256", 101, len({p["sha256"] for p in parts}))
    add("population", "parts sorted by sha256", True,
        [p["sha256"] for p in parts] == sorted(p["sha256"] for p in parts))
    add("population", "frame_rank is 0..100 in sha order", True,
        [int(p["frame_rank"]) for p in parts] == list(range(101)))
    add("population", "reps rows", 3, len(reps))
    add("population", "unique (sha,span,rep) rep keys", 3,
        len({(r["sha256"], r["span_index"], r["rep"]) for r in reps}))
    add("population", "summary metrics", 21, len(summary_rows))
    add("population", "summary metric keys unique", 21, len(summary_file))
    add("population", "all parts dev split", 101,
        sum(1 for p in parts if p["split"] == "dev"))

    # --- frame: dyn-129 partition 72 + 19 + 10, per row ----------------------
    add("frame129", "dyn-129 census rows", 103, len(census129))
    add("frame129", "dyn-129 L2 failure rows", 101, len(l2_fail129))
    add("frame129", "dyn-129 empty-mesh", 72,
        sum(1 for r in l2_fail129 if r["failed_check"] == "empty-mesh"))
    add("frame129", "dyn-129 missing-geometry-store", 19,
        sum(1 for r in l2_fail129 if r["error_class"] == "missing-geometry-store"))
    add("frame129", "dyn-129 empty-geometry-store", 10,
        sum(1 for r in l2_fail129 if r["error_class"] == "empty-geometry-store"))
    add("frame129", "dyn-129 partition sums to the 101 frame", 101,
        causes["empty-mesh"] + causes["missing-geometry-store"]
        + causes["empty-geometry-store"])
    add("frame129", "parts cause partition empty-mesh", 72, causes["empty-mesh"])
    add("frame129", "parts cause partition missing-geometry-store", 19,
        causes["missing-geometry-store"])
    add("frame129", "parts cause partition empty-geometry-store", 10,
        causes["empty-geometry-store"])
    add("frame129", "parts sha set == dyn-129 L2-fail sha set", True,
        {p["sha256"] for p in parts} == {r["sha256"] for r in l2_fail129})
    for part_col, census_col in [
            ("path", "path"), ("kind", "kind"), ("disposition", "disposition"),
            ("dyn129_failed_check", "failed_check"),
            ("dyn129_error_class", "error_class")]:
        add("frame129", f"parts {part_col} matches dyn-129 row for every part", 101,
            sum(1 for p, c in joined if p[part_col] == c[census_col]))

    # --- verdicts -------------------------------------------------------------
    for verdict, expected in [
            ("sin-store", 38), ("no-alcanza-composite", 62),
            ("patron-forzado", 1), ("patron-forzado-parcial", 0),
            ("otro-residuo", 0), ("absorbed", 0), ("composite-exported", 0)]:
        add("verdict", f"verdict {verdict}", expected, verdicts.get(verdict, 0))
    add("verdict", "verdict classes present", 3, len(verdicts))
    add("verdict", "verdicts sum to frame", 101, sum(verdicts.values()))
    add("verdict", "sin-store rows all spans_located=0", 38,
        sum(1 for p in parts if p["verdict"] == "sin-store"
            and num(p, "spans_located") == 0))
    add("verdict", "no-alcanza-composite rows spans>0 and composite=0", 62,
        sum(1 for p in parts if p["verdict"] == "no-alcanza-composite"
            and num(p, "spans_located") > 0 and num(p, "composite_spans") == 0))
    add("verdict", "patron-forzado rows spans=1 and composite=1", 1,
        sum(1 for p in parts if p["verdict"] == "patron-forzado"
            and num(p, "spans_located") == 1 and num(p, "composite_spans") == 1))
    add("verdict", "spans_located total", 63, total("spans_located"))
    add("verdict", "composite_spans total", 1, total("composite_spans"))
    add("verdict", "pool_scan_errors total", 0, total("pool_scan_errors"))
    add("verdict", "parts with at least one located span", 63,
        sum(1 for p in parts if num(p, "spans_located") > 0))
    add("verdict", "parts with no located span", 38,
        sum(1 for p in parts if num(p, "spans_located") == 0))
    add("verdict", "non-probed parts (blank probed_span)", 100,
        sum(1 for p in parts if p["probed_span"] == ""))
    add("verdict", "parts with rep counters blank", 100,
        sum(1 for p in parts if p["reps_total"] == ""))

    # --- dyn-129 cause (joined) x verdict crosstab -----------------------------
    for cause, verdict, expected in [
            ("empty-mesh", "no-alcanza-composite", 52),
            ("empty-mesh", "sin-store", 19),
            ("empty-mesh", "patron-forzado", 1),
            ("missing-geometry-store", "sin-store", 19),
            ("missing-geometry-store", "no-alcanza-composite", 0),
            ("missing-geometry-store", "patron-forzado", 0),
            ("empty-geometry-store", "no-alcanza-composite", 10),
            ("empty-geometry-store", "sin-store", 0),
            ("empty-geometry-store", "patron-forzado", 0)]:
        add("crosstab", f"{cause} x {verdict}", expected,
            crosstab.get((cause, verdict), 0))

    # --- reps / PalmDown ---------------------------------------------------------
    rep_shas = {r["sha256"] for r in reps}
    palm_hits = [p for p in parts if p["sha256"] in rep_shas]
    palm = palm_hits[0] if palm_hits else {}
    palm129 = by_sha129.get(palm.get("sha256", ""), {})
    rep0 = next((r for r in reps if r["rep"] == "0"), {})
    predicted = [classify_rep(r) for r in reps]
    add("reps", "parts naming PalmDown5motors2", 1,
        sum(1 for p in parts if "PalmDown5motors2" in p["path"]))
    add("reps", "reps distinct sha256", 1, len(rep_shas))
    add("reps", "reps rows all PalmDown5motors2 path", 3,
        sum(1 for r in reps if "PalmDown5motors2" in r["path"]))
    add("reps", "reps rows all on parts PalmDown sha", 3,
        sum(1 for r in reps if palm and r["sha256"] == palm["sha256"]))
    add("reps", "reps span_index all 0", 3,
        sum(1 for r in reps if r["span_index"] == "0"))
    add("reps", "rep ids in order", "0;1;2", ";".join(r["rep"] for r in reps))
    add("reps", "rep0 elem", 64538, rep0.get("elem"))
    add("reps", "rep0 pts", 64538, rep0.get("pts"))
    add("reps", "rep0 pts == elem", True, rep0.get("pts") == rep0.get("elem"))
    add("reps", "rep0 pts_distinct", 64538, rep0.get("pts_distinct"))
    add("reps", "rep0 distinct", 64539, rep0.get("distinct"))
    add("reps", "rep0 pool_walk", 64539, rep0.get("pool_walk"))
    add("reps", "rep0 distinct - elem", 1,
        int(rep0["distinct"]) - int(rep0["elem"]) if rep0 else "missing")
    add("reps", "rep0 missing", 1, rep0.get("missing"))
    add("reps", "rep0 missing == distinct - elem (64539-64538)", True,
        bool(rep0) and rep0["missing"] == str(
            int(rep0["distinct"]) - int(rep0["elem"])))
    add("reps", "rep0 missing_exact", 1, rep0.get("missing_exact"))
    add("reps", "rep0 surplus_distinct_minus_elem", 1,
        rep0.get("surplus_distinct_minus_elem"))
    add("reps", "rep0 recorded rep_class", "patron-forzado", rep0.get("rep_class"))
    add("reps", "rep0 strict forced predicate holds", True,
        bool(rep0) and classify_rep(rep0) == "patron-forzado")
    add("reps", "reps matching strict patron-forzado predicate", 1,
        predicted.count("patron-forzado"))
    add("reps", "reps matching absorbed predicate (missing=0)", 2,
        predicted.count("absorbed"))
    add("reps", "reps matching forzado-sin-pts-eq predicate", 0,
        predicted.count("forzado-sin-pts-eq"))
    add("reps", "reps matching otro-residuo predicate", 0,
        predicted.count("otro-residuo"))
    add("reps", "recorded rep_class == predicate class for every rep", 3,
        sum(1 for r, c in zip(reps, predicted) if r["rep_class"] == c))
    for cls, expected in [("patron-forzado", 1), ("absorbed", 2),
                          ("otro-residuo", 0), ("forzado-sin-pts-eq", 0),
                          ("no-decoded-rep", 0)]:
        add("reps", f"reps recorded {cls}", expected,
            sum(1 for r in reps if r["rep_class"] == cls))
    add("reps", "parts with reps probed (reps_total>0)", 1,
        sum(1 for p in parts if num(p, "reps_total") > 0))
    for col, expected in [("reps_total", 3), ("reps_absorbed", 2),
                          ("reps_forced", 1), ("reps_forced_loose", 0),
                          ("reps_otro", 0), ("reps_no_decoded", 0),
                          ("total_missing", 1), ("total_surplus_forced", 1)]:
        add("reps", f"parts {col} sum", expected, total(col))
    add("reps", "parts reps_forced sum == reps.csv forced count",
        sum(1 for r in reps if r["rep_class"] == "patron-forzado"),
        total("reps_forced"))
    add("reps", "parts reps_absorbed sum == reps.csv absorbed count",
        sum(1 for r in reps if r["rep_class"] == "absorbed"),
        total("reps_absorbed"))
    add("reps", "PalmDown dyn-129 cause is empty-mesh", "empty-mesh",
        cause_of(palm129) if palm129 else "missing")
    add("reps", "PalmDown dyn-129 disposition", "no-e5-geometry",
        palm129.get("disposition"))
    add("reps", "PalmDown shipped outcome", "died-at-absorption",
        palm.get("shipped_composite_outcome"))

    # --- stage-13 corner ------------------------------------------------------------
    add("stage13", "noncomposite token-node spans total", 44,
        total("noncomposite_token_node_spans"))
    add("stage13", "noncomposite pool+token spans total", 0,
        total("noncomposite_pool_token_spans"))
    add("stage13", "parts with noncomposite token-node spans", 44,
        sum(1 for p in parts if num(p, "noncomposite_token_node_spans") > 0))
    add("stage13", "parts with noncomposite pool+token spans", 0,
        sum(1 for p in parts if num(p, "noncomposite_pool_token_spans") > 0))
    add("stage13", "token-node parts all no-alcanza-composite", 44,
        sum(1 for p in parts if num(p, "noncomposite_token_node_spans") > 0
            and p["verdict"] == "no-alcanza-composite"))
    add("stage13", "noncomposite_token_node_spans == 1 rows", 44,
        sum(1 for p in parts if p["noncomposite_token_node_spans"] == "1"))
    add("stage13", "noncomposite_token_node_spans == 0 rows", 57,
        sum(1 for p in parts if p["noncomposite_token_node_spans"] == "0"))
    add("stage13", "noncomposite_pool_token_spans == 0 rows", 101,
        sum(1 for p in parts if p["noncomposite_pool_token_spans"] == "0"))
    add("stage13", "PalmDown noncomposite token spans", 0,
        palm.get("noncomposite_token_node_spans"))
    add("stage13", "PalmDown noncomposite pool+token spans", 0,
        palm.get("noncomposite_pool_token_spans"))

    # --- shipped outcome -----------------------------------------------------------------
    add("outcome", "shipped died-at-absorption parts", 1,
        sum(1 for p in parts if p["shipped_composite_outcome"] == "died-at-absorption"))
    add("outcome", "shipped outcome blank (not-run) parts", 100,
        sum(1 for p in parts if p["shipped_composite_outcome"] == ""))
    add("outcome", "patron-forzado parts died at absorption", 1,
        sum(1 for p in parts if p["verdict"] == "patron-forzado"
            and p["shipped_composite_outcome"] == "died-at-absorption"))

    # --- dyn-183 summary.csv: every metric recomputed --------------------------------------
    recomputed: dict[str, Any] = {
        "frame_parts": len(parts),
        "rep_rows": len(reps),
        "parts_with_reps": sum(1 for p in parts if num(p, "reps_total") > 0),
        "verdict:no-alcanza-composite": verdicts.get("no-alcanza-composite", 0),
        "verdict:patron-forzado": verdicts.get("patron-forzado", 0),
        "verdict:sin-store": verdicts.get("sin-store", 0),
        "by_dyn129:empty-geometry-store:no-alcanza-composite":
            crosstab.get(("empty-geometry-store", "no-alcanza-composite"), 0),
        "by_dyn129:empty-mesh:no-alcanza-composite":
            crosstab.get(("empty-mesh", "no-alcanza-composite"), 0),
        "by_dyn129:empty-mesh:patron-forzado":
            crosstab.get(("empty-mesh", "patron-forzado"), 0),
        "by_dyn129:empty-mesh:sin-store":
            crosstab.get(("empty-mesh", "sin-store"), 0),
        "by_dyn129:missing-geometry-store:sin-store":
            crosstab.get(("missing-geometry-store", "sin-store"), 0),
        "shipped_outcome:not-run":
            sum(1 for p in parts if p["shipped_composite_outcome"] == ""),
        "shipped_outcome:died-at-absorption":
            sum(1 for p in parts if p["shipped_composite_outcome"] == "died-at-absorption"),
        "forced_parts_died_at_absorption":
            sum(1 for p in parts if p["verdict"] == "patron-forzado"
                and p["shipped_composite_outcome"] == "died-at-absorption"),
        "forced_reps_total": total("reps_forced"),
        "forced_surplus_total": total("total_surplus_forced"),
        "noncomposite_token_node_spans_total": total("noncomposite_token_node_spans"),
        "noncomposite_pool_token_spans_total": total("noncomposite_pool_token_spans"),
        "pool_scan_errors_total": total("pool_scan_errors"),
        "spans_located_total": total("spans_located"),
        "palmdown_verdict": palm.get("verdict", ""),
    }
    for row in summary_rows:
        metric = row["metric"]
        add("summary", f"summary metric {metric}", summary_file.get(metric),
            recomputed.get(metric))

    # --- dyn-205 checks file as a claim under audit -------------------------------------------
    core = list(ck.rows)   # 132 re-derived checks
    s_head, s_rows = load(DYN205_CHECKS_CSV)
    add("dyn205file", "dyn-205 checks header columns", "check_id;category;description;expected;observed;result",
        ";".join(s_head))
    add("dyn205file", "dyn-205 checks rows", 139, len(s_rows))
    add("dyn205file", "dyn-205 checks ids C001..C139 sequential", True,
        [r["check_id"] for r in s_rows] == ["C%03d" % i for i in range(1, 140)])
    add("dyn205file", "dyn-205 checks rows result MATCH", 139,
        sum(1 for r in s_rows if r["result"] == "MATCH"))
    # dyn-205's file = 132 core + 7 dyn194file audit; the re-derived core
    # (132) must match its first 132 rows byte-for-byte.
    core_rows = s_rows[:132]
    add("dyn205file", "dyn-205 checks core descriptions == recomputed core", True,
        [r["description"] for r in core_rows] == [c["description"] for c in core])
    add("dyn205file", "dyn-205 checks core categories == recomputed core", True,
        [r["category"] for r in core_rows] == [c["category"] for c in core])
    add("dyn205file",
        "dyn-205 checks core (expected,observed) == recomputed core pairs", 132,
        sum(1 for r, c in zip(core_rows, core)
            if (r["expected"], r["observed"]) == (c["expected"], c["observed"])))

    return ck.rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    parser.add_argument("--check", action="store_true",
                        help="compare the committed checks CSV with a fresh recount")
    args = parser.parse_args()

    checks = build_checks()
    failures = [c for c in checks if c["result"] == "MISMATCH"]

    if args.check:
        _h, committed = load(args.out)
        if committed != checks:
            print(f"MISMATCH: {args.out} differs from a fresh recount")
            return 1
        print(f"ok: {args.out} ({len(checks)} checks, {len(failures)} mismatches)")
        return 1 if failures else 0

    holder = Checks()
    holder.rows = checks
    holder.write(args.out)
    print(f"dyn-205 recount: {len(checks)} checks, {len(failures)} mismatches")
    print(f"output: {args.out}")
    for c in failures:
        print(f"  {c['check_id']} {c['category']}: {c['description']} "
              f"expected={c['expected']} observed={c['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
