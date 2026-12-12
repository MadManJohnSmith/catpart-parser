#!/usr/bin/env python3
"""Independent recount of the dyn-183 mixed-write absorption census.

Recomputes every headline figure of
``docs/evidence/2026-12-12-dyn-183-mixedwrite-census.md`` from the committed
dyn-183 CSVs (parts, reps, summary) plus the dyn-129 census frame, without
reusing any aggregate printed in the dyn-183 note as input. The dyn-183
artifacts are read-only inputs here; nothing in this script writes to them.

If the dyn-183 CSVs are not yet present on this branch (their PR has not
merged), they are read directly from
``origin/fleet/dyn-183-mixedwrite-residue-census`` via ``git show``.

    python scripts/triage/recount_dyn183.py
    python scripts/triage/recount_dyn183.py --check

``--check`` regenerates the checks in memory and compares them row by row
with the committed checks CSV.
"""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-183-mixedwrite-parts.csv"
REPS = DATA / "dyn-183-mixedwrite-reps.csv"
SUMMARY = DATA / "dyn-183-mixedwrite-summary.csv"
CENSUS129 = DATA / "dyn-129-census.csv"
OUT = DATA / "dyn-194-dyn183-recount-checks.csv"
DYN183_REF = "origin/fleet/dyn-183-mixedwrite-residue-census"

PARTS_COLUMNS = [
    "sha256", "frame_rank", "split", "path", "kind", "dyn129_failed_check",
    "dyn129_error_class", "disposition", "size_bytes", "spans_located",
    "composite_spans", "noncomposite_token_node_spans",
    "noncomposite_pool_token_spans", "pool_scan_errors", "probed_span",
    "span_container", "span_block_start", "body_bytes", "pool_groups",
    "token_nodes", "nodes_decoded", "reps_total", "reps_absorbed",
    "reps_forced", "reps_forced_loose", "reps_otro", "reps_no_decoded",
    "total_missing", "total_surplus_forced", "shipped_composite_outcome",
    "verdict", "detail",
]
REPS_COLUMNS = [
    "sha256", "path", "span_index", "rep", "group_offset", "node_pos",
    "law", "elem", "pts", "pts_distinct", "pool_walk", "distinct",
    "missing_exact", "missing", "surplus_distinct_minus_elem", "rep_class",
]

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_rows(path: Path, rel: str) -> tuple[list[str], list[dict[str, str]]]:
    if path.exists():
        text = path.read_text(encoding="utf-8")
    else:
        proc = subprocess.run(
            ["git", "show", f"{DYN183_REF}:{rel}"],
            cwd=ROOT, capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(
                f"cannot read {rel}: not present locally and not on {DYN183_REF}")
        text = proc.stdout
    reader = csv.DictReader(io.StringIO(text))
    return list(reader.fieldnames or []), [dict(row) for row in reader]


def read_local(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def i0(row: dict[str, str], col: str) -> int:
    return int(row[col]) if row[col] != "" else 0


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        self.checks.append({
            "check_id": "C%03d" % self.n,
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.checks)


def rep_predicate(row: dict[str, str]) -> str:
    missing = int(row["missing"])
    distinct = int(row["distinct"])
    elem = int(row["elem"])
    pts = int(row["pts"])
    if missing == 0:
        return "absorbed"
    if missing == distinct - elem and pts == elem:
        return "patron-forzado"
    if missing == distinct - elem:
        return "forzado-sin-pts-eq"
    return "otro-residuo"


def build_checks(parts_path: Path, reps_path: Path, summary_path: Path,
                 census129_path: Path) -> list[dict[str, str]]:
    audit = Audit()
    add = audit.add

    p_header, parts = read_rows(parts_path, "docs/evidence/data/dyn-183-mixedwrite-parts.csv")
    r_header, reps = read_rows(reps_path, "docs/evidence/data/dyn-183-mixedwrite-reps.csv")
    s_header, summary_rows = read_rows(summary_path, "docs/evidence/data/dyn-183-mixedwrite-summary.csv")
    _c_header, census129 = read_local(census129_path)
    summary = {r["metric"]: r["value"] for r in summary_rows}

    def cause_dyn129(row: dict[str, str]) -> str:
        return row["dyn129_failed_check"] or row["dyn129_error_class"]

    def total(col: str) -> int:
        return sum(i0(r, col) for r in parts)

    verdicts = Counter(r["verdict"] for r in parts)
    causes = Counter(cause_dyn129(r) for r in parts)
    crosstab = Counter((cause_dyn129(r), r["verdict"]) for r in parts)

    # --- shape / population -------------------------------------------------
    add("population", "parts header columns", ";".join(PARTS_COLUMNS), ";".join(p_header))
    add("population", "reps header columns", ";".join(REPS_COLUMNS), ";".join(r_header))
    add("population", "summary header columns", "metric;value", ";".join(s_header))
    add("population", "parts rows", 101, len(parts))
    add("population", "unique part sha256", 101, len({r["sha256"] for r in parts}))
    add("population", "parts sorted by sha256", True,
        [r["sha256"] for r in parts] == sorted(r["sha256"] for r in parts))
    add("population", "frame_rank is 0..100 in sha order", True,
        [int(r["frame_rank"]) for r in parts] == list(range(101)))
    add("population", "reps rows", 3, len(reps))
    add("population", "unique (sha,span,rep) rep keys", 3,
        len({(r["sha256"], r["span_index"], r["rep"]) for r in reps}))
    add("population", "summary metrics", 21, len(summary_rows))
    add("population", "summary metric keys unique", 21, len(summary))
    add("population", "all parts dev split", 101,
        sum(1 for r in parts if r["split"] == "dev"))

    # --- frame: dyn-129 partition 72 + 19 + 10 ------------------------------
    l2_fail129 = [r for r in census129 if r["l2_status"] == "fail"]
    by_sha129 = {r["sha256"]: r for r in census129}
    add("frame129", "dyn-129 census rows", 103, len(census129))
    add("frame129", "dyn-129 L2 failure rows", 101, len(l2_fail129))
    add("frame129", "dyn-129 empty-mesh", 72,
        sum(1 for r in l2_fail129 if r["failed_check"] == "empty-mesh"))
    add("frame129", "dyn-129 missing-geometry-store", 19,
        sum(1 for r in l2_fail129 if r["error_class"] == "missing-geometry-store"))
    add("frame129", "dyn-129 empty-geometry-store", 10,
        sum(1 for r in l2_fail129 if r["error_class"] == "empty-geometry-store"))
    add("frame129", "dyn-129 partition sums to the 101 frame", 101,
        causes.get("empty-mesh", 0) + causes.get("missing-geometry-store", 0)
        + causes.get("empty-geometry-store", 0))
    add("frame129", "parts cause partition empty-mesh", 72, causes.get("empty-mesh", 0))
    add("frame129", "parts cause partition missing-geometry-store", 19,
        causes.get("missing-geometry-store", 0))
    add("frame129", "parts cause partition empty-geometry-store", 10,
        causes.get("empty-geometry-store", 0))
    add("frame129", "parts sha set == dyn-129 L2-fail sha set", True,
        {r["sha256"] for r in parts} == {r["sha256"] for r in l2_fail129})
    for col, source in [("path", "path"), ("kind", "kind"),
                        ("disposition", "disposition"),
                        ("dyn129_failed_check", "failed_check"),
                        ("dyn129_error_class", "error_class")]:
        add("frame129", f"parts {col} matches dyn-129 row for every part", 101,
            sum(1 for r in parts if r[col] == by_sha129[r["sha256"]][source]))

    # --- verdicts -------------------------------------------------------------
    add("verdict", "verdict sin-store", 38, verdicts.get("sin-store", 0))
    add("verdict", "verdict no-alcanza-composite", 62,
        verdicts.get("no-alcanza-composite", 0))
    add("verdict", "verdict patron-forzado", 1, verdicts.get("patron-forzado", 0))
    add("verdict", "verdict patron-forzado-parcial", 0,
        verdicts.get("patron-forzado-parcial", 0))
    add("verdict", "verdict otro-residuo", 0, verdicts.get("otro-residuo", 0))
    add("verdict", "verdict absorbed", 0, verdicts.get("absorbed", 0))
    add("verdict", "verdict composite-exported", 0,
        verdicts.get("composite-exported", 0))
    add("verdict", "verdict classes present", 3, len(verdicts))
    add("verdict", "verdicts sum to frame", 101, sum(verdicts.values()))
    add("verdict", "sin-store rows all spans_located=0", 38,
        sum(1 for r in parts if r["verdict"] == "sin-store" and r["spans_located"] == "0"))
    add("verdict", "no-alcanza-composite rows spans>0 and composite=0", 62,
        sum(1 for r in parts if r["verdict"] == "no-alcanza-composite"
            and i0(r, "spans_located") > 0 and r["composite_spans"] == "0"))
    add("verdict", "patron-forzado rows spans=1 and composite=1", 1,
        sum(1 for r in parts if r["verdict"] == "patron-forzado"
            and r["spans_located"] == "1" and r["composite_spans"] == "1"))
    add("verdict", "spans_located total", 63, total("spans_located"))
    add("verdict", "composite_spans total", 1, total("composite_spans"))
    add("verdict", "pool_scan_errors total", 0, total("pool_scan_errors"))
    add("verdict", "parts with at least one located span", 63,
        sum(1 for r in parts if i0(r, "spans_located") > 0))
    add("verdict", "parts with no located span", 38,
        sum(1 for r in parts if i0(r, "spans_located") == 0))
    add("verdict", "non-probed parts (blank probed_span)", 100,
        sum(1 for r in parts if r["probed_span"] == ""))
    add("verdict", "parts with rep counters blank", 100,
        sum(1 for r in parts if r["reps_total"] == ""))

    # --- dyn-129 cause x verdict crosstab -------------------------------------
    for cause, verdict, expected in [
        ("empty-mesh", "no-alcanza-composite", 52),
        ("empty-mesh", "sin-store", 19),
        ("empty-mesh", "patron-forzado", 1),
        ("missing-geometry-store", "sin-store", 19),
        ("missing-geometry-store", "no-alcanza-composite", 0),
        ("missing-geometry-store", "patron-forzado", 0),
        ("empty-geometry-store", "no-alcanza-composite", 10),
        ("empty-geometry-store", "sin-store", 0),
        ("empty-geometry-store", "patron-forzado", 0),
    ]:
        add("crosstab", f"{cause} x {verdict}", expected, crosstab.get((cause, verdict), 0))

    # --- reps / PalmDown --------------------------------------------------------
    palm_rows = [r for r in parts if "PalmDown5motors2" in r["path"]]
    palm = palm_rows[0] if palm_rows else {}
    rep0 = next((r for r in reps if r["rep"] == "0"), {})
    add("reps", "parts naming PalmDown5motors2", 1, len(palm_rows))
    add("reps", "reps distinct sha256", 1, len({r["sha256"] for r in reps}))
    add("reps", "reps rows all PalmDown5motors2 path", 3,
        sum(1 for r in reps if "PalmDown5motors2" in r["path"]))
    add("reps", "reps rows all on parts PalmDown sha", 3,
        sum(1 for r in reps if palm and r["sha256"] == palm.get("sha256")))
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
        rep0.get("missing") == str(int(rep0["distinct"]) - int(rep0["elem"])) if rep0 else False)
    add("reps", "rep0 missing_exact", 1, rep0.get("missing_exact"))
    add("reps", "rep0 surplus_distinct_minus_elem", 1,
        rep0.get("surplus_distinct_minus_elem"))
    add("reps", "rep0 recorded rep_class", "patron-forzado", rep0.get("rep_class"))
    add("reps", "rep0 strict forced predicate holds", True,
        bool(rep0) and rep_predicate(rep0) == "patron-forzado")
    add("reps", "reps matching strict patron-forzado predicate", 1,
        sum(1 for r in reps if rep_predicate(r) == "patron-forzado"))
    add("reps", "reps matching absorbed predicate (missing=0)", 2,
        sum(1 for r in reps if rep_predicate(r) == "absorbed"))
    add("reps", "reps matching forzado-sin-pts-eq predicate", 0,
        sum(1 for r in reps if rep_predicate(r) == "forzado-sin-pts-eq"))
    add("reps", "reps matching otro-residuo predicate", 0,
        sum(1 for r in reps if rep_predicate(r) == "otro-residuo"))
    add("reps", "recorded rep_class == predicate class for every rep", 3,
        sum(1 for r in reps if r["rep_class"] == rep_predicate(r)))
    add("reps", "reps recorded patron-forzado", 1,
        sum(1 for r in reps if r["rep_class"] == "patron-forzado"))
    add("reps", "reps recorded absorbed", 2,
        sum(1 for r in reps if r["rep_class"] == "absorbed"))
    add("reps", "reps recorded otro-residuo", 0,
        sum(1 for r in reps if r["rep_class"] == "otro-residuo"))
    add("reps", "reps recorded forzado-sin-pts-eq", 0,
        sum(1 for r in reps if r["rep_class"] == "forzado-sin-pts-eq"))
    add("reps", "reps recorded no-decoded-rep", 0,
        sum(1 for r in reps if r["rep_class"] == "no-decoded-rep"))
    add("reps", "parts with reps probed (reps_total>0)", 1,
        sum(1 for r in parts if i0(r, "reps_total") > 0))
    add("reps", "parts reps_total sum", 3, total("reps_total"))
    add("reps", "parts reps_absorbed sum", 2, total("reps_absorbed"))
    add("reps", "parts reps_forced sum", 1, total("reps_forced"))
    add("reps", "parts reps_forced_loose sum", 0, total("reps_forced_loose"))
    add("reps", "parts reps_otro sum", 0, total("reps_otro"))
    add("reps", "parts reps_no_decoded sum", 0, total("reps_no_decoded"))
    add("reps", "parts total_missing sum", 1, total("total_missing"))
    add("reps", "parts total_surplus_forced sum", 1, total("total_surplus_forced"))
    add("reps", "parts reps_forced sum == reps.csv forced count",
        sum(1 for r in reps if r["rep_class"] == "patron-forzado"), total("reps_forced"))
    add("reps", "parts reps_absorbed sum == reps.csv absorbed count",
        sum(1 for r in reps if r["rep_class"] == "absorbed"), total("reps_absorbed"))
    add("reps", "PalmDown dyn-129 cause is empty-mesh", "empty-mesh",
        cause_dyn129(palm) if palm else "missing")
    add("reps", "PalmDown dyn-129 disposition", "no-e5-geometry", palm.get("disposition"))
    add("reps", "PalmDown shipped outcome", "died-at-absorption",
        palm.get("shipped_composite_outcome"))

    # --- stage-13 corner ---------------------------------------------------------
    add("stage13", "noncomposite token-node spans total", 44,
        total("noncomposite_token_node_spans"))
    add("stage13", "noncomposite pool+token spans total", 0,
        total("noncomposite_pool_token_spans"))
    add("stage13", "parts with noncomposite token-node spans", 44,
        sum(1 for r in parts if i0(r, "noncomposite_token_node_spans") > 0))
    add("stage13", "parts with noncomposite pool+token spans", 0,
        sum(1 for r in parts if i0(r, "noncomposite_pool_token_spans") > 0))
    add("stage13", "token-node parts all no-alcanza-composite", 44,
        sum(1 for r in parts if i0(r, "noncomposite_token_node_spans") > 0
            and r["verdict"] == "no-alcanza-composite"))
    add("stage13", "noncomposite_token_node_spans == 1 rows", 44,
        sum(1 for r in parts if r["noncomposite_token_node_spans"] == "1"))
    add("stage13", "noncomposite_token_node_spans == 0 rows", 57,
        sum(1 for r in parts if r["noncomposite_token_node_spans"] == "0"))
    add("stage13", "noncomposite_pool_token_spans == 0 rows", 101,
        sum(1 for r in parts if r["noncomposite_pool_token_spans"] == "0"))
    add("stage13", "PalmDown noncomposite token spans", 0,
        palm.get("noncomposite_token_node_spans"))
    add("stage13", "PalmDown noncomposite pool+token spans", 0,
        palm.get("noncomposite_pool_token_spans"))

    # --- shipped outcome -----------------------------------------------------------
    add("outcome", "shipped died-at-absorption parts", 1,
        sum(1 for r in parts if r["shipped_composite_outcome"] == "died-at-absorption"))
    add("outcome", "shipped outcome blank (not-run) parts", 100,
        sum(1 for r in parts if r["shipped_composite_outcome"] == ""))
    add("outcome", "patron-forzado parts died at absorption", 1,
        sum(1 for r in parts if r["verdict"] == "patron-forzado"
            and r["shipped_composite_outcome"] == "died-at-absorption"))

    # --- summary.csv cross-check (every metric recomputed) --------------------------
    recomputed = {
        "frame_parts": len(parts),
        "rep_rows": len(reps),
        "parts_with_reps": sum(1 for r in parts if i0(r, "reps_total") > 0),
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
            sum(1 for r in parts if r["shipped_composite_outcome"] == ""),
        "shipped_outcome:died-at-absorption":
            sum(1 for r in parts if r["shipped_composite_outcome"] == "died-at-absorption"),
        "forced_parts_died_at_absorption":
            sum(1 for r in parts if r["verdict"] == "patron-forzado"
                and r["shipped_composite_outcome"] == "died-at-absorption"),
        "forced_reps_total": total("reps_forced"),
        "forced_surplus_total": total("total_surplus_forced"),
        "noncomposite_token_node_spans_total": total("noncomposite_token_node_spans"),
        "noncomposite_pool_token_spans_total": total("noncomposite_pool_token_spans"),
        "pool_scan_errors_total": total("pool_scan_errors"),
        "spans_located_total": total("spans_located"),
        "palmdown_verdict": palm.get("verdict", ""),
    }
    for metric in [r["metric"] for r in summary_rows]:
        add("summary", f"summary metric {metric}", summary.get(metric),
            recomputed.get(metric))

    return audit.checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--reps", type=Path, default=REPS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--census129", type=Path, default=CENSUS129)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="compare the committed checks CSV with a fresh recount")
    args = parser.parse_args()

    checks = build_checks(args.parts, args.reps, args.summary, args.census129)
    failures = [c for c in checks if c["result"] == "MISMATCH"]

    if args.check:
        _h, committed = read_local(args.out)
        if committed != checks:
            print(f"MISMATCH: {args.out} differs from a fresh recount")
            return 1
        print(f"ok: {args.out} ({len(checks)} checks, {len(failures)} mismatches)")
        return 1 if failures else 0

    audit = Audit()
    audit.checks = checks
    audit.n = len(checks)
    audit.write(args.out)
    print(f"dyn-183 recount: {len(checks)} checks, {len(failures)} mismatches")
    print(f"output: {args.out}")
    for c in failures:
        print(f"  {c['check_id']} {c['category']}: {c['description']} "
              f"expected={c['expected']} observed={c['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
