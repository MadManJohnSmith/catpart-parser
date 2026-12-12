#!/usr/bin/env python3
"""Independent recount of the dyn-129 L1/L2 ceiling census.

Recomputes every headline figure of
``docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md`` from the
committed sources only -- the dyn-129 census CSV itself, the
reference-plane census it joins, the corpus manifest, and the pinned
fitness report the census was built from -- without reusing any aggregate
printed in the dyn-129 note as input.  The dyn-129 artifacts are read-only
inputs here; nothing in this script writes to them.

    python scripts/triage/recount_dyn129.py
    python scripts/triage/recount_dyn129.py --check

``--check`` regenerates the checks in memory and compares them row by row
with the committed checks CSV.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CENSUS = DATA / "dyn-129-census.csv"
REFERENCE = DATA / "reference-plane-only-parts.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
REPORT = ROOT / "fitness" / "reports" / "20261212T020324Z-9a461f.json"
OUT = DATA / "dyn-171-dyn129-recount-checks.csv"

CENSUS_COLUMNS = [
    "sha256",
    "split",
    "path",
    "kind",
    "l1_status",
    "l2_status",
    "failed_check",
    "error_class",
    "disposition",
    "e5_records",
    "e5_linked_bodies",
    "e5_winner_faces",
    "e5_winner_surface_classes",
    "e5_f1_kinds",
    "f1_kind1_seam_identity",
    "e5_first_blocker",
    "detector_does_not_discriminate",
]

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        self.checks.append(
            {
                "check_id": "C%03d" % self.n,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.checks)


def build_checks(
    census_path: Path, reference_path: Path, manifest_path: Path, report_path: Path
) -> list[dict[str, str]]:
    audit = Audit()
    add = audit.add

    header, census = read_csv(census_path)
    _rh, reference = read_csv(reference_path)
    _mh, manifest = read_csv(manifest_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    man_by_sha = {row["sha256"]: row for row in manifest}
    ref_verdict_by_sha = {
        row["sha256"]: row["verdict"]
        for row in reference
        if row["verdict"] == "reference-plane-only"
    }
    ref_only_shas = set(ref_verdict_by_sha)

    l1_fail = [r for r in census if r["l1_status"] != "clean"]
    l2_fail = [r for r in census if r["l2_status"] == "fail"]
    overlap = [r for r in census if r["l1_status"] != "clean" and r["l2_status"] == "fail"]

    # --- shape / population -------------------------------------------------
    add("population", "census header columns", ";".join(CENSUS_COLUMNS), ";".join(header))
    add("population", "census rows", 103, len(census))
    add("population", "unique sha256", len(census), len({r["sha256"] for r in census}))
    add("population", "rows sorted by sha256", True,
        [r["sha256"] for r in census] == sorted(r["sha256"] for r in census))
    add("population", "all rows dev split", 103, sum(1 for r in census if r["split"] == "dev"))
    add("population", "L2 failure rows", 101, len(l2_fail))
    add("population", "L1 non-clean rows", 6, len(l1_fail))
    add("population", "L1/L2 overlap rows", 4, len(overlap))
    add("population", "union 101 + 6 - 4", 103, len(l2_fail) + len(l1_fail) - len(overlap))

    # --- disposition table (dyn-129 census table) ---------------------------
    disp = Counter(r["disposition"] for r in census)
    for name, expected in [
        ("reference-plane-only", 39),
        ("store-ausente", 25),
        ("no-e5-geometry", 21),
        ("e5-candidate-no-link", 10),
        ("e5-candidate-0xf1", 2),
        ("stub", 6),
    ]:
        add("disposition", f"disposition {name}", expected, disp.get(name, 0))
    add("disposition", "dispositions sum to census rows", len(census), sum(disp.values()))
    add("disposition", "disposition classes present", 6, len(disp))
    add("disposition", "one detector-limit line per class", 6,
        len({r["detector_does_not_discriminate"] for r in census}))
    add("disposition", "every row has a detector-limit line", len(census),
        sum(1 for r in census if r["detector_does_not_discriminate"]))

    # --- L1 breakdown and the magic_ok=no block -----------------------------
    l1_status = Counter(r["l1_status"] for r in l1_fail)
    add("l1", "L1 missing-invariant failures", 5, l1_status.get("missing-invariant", 0))
    add("l1", "L1 crash failures", 1, l1_status.get("crash", 0))
    add("l1", "L1 failures all stub disposition", 6,
        sum(1 for r in l1_fail if r["disposition"] == "stub"))
    add("l1", "L1 failures magic_ok=no (manifest join)", 6,
        sum(1 for r in l1_fail
            if man_by_sha.get(r["sha256"], {}).get("magic_ok") == "no"))
    add("l1", "census rows magic_ok=no (manifest join)", 6,
        sum(1 for r in census if man_by_sha.get(r["sha256"], {}).get("magic_ok") == "no"))
    add("l1", "census rows magic_ok=no are exactly the stubs", True,
        {r["sha256"] for r in census if man_by_sha.get(r["sha256"], {}).get("magic_ok") == "no"}
        == {r["sha256"] for r in census if r["disposition"] == "stub"})

    dev_rows = [r for r in manifest if r["split"] == "dev"]
    dev_magic_yes = [r for r in dev_rows if r["magic_ok"] == "yes"]
    dev_magic_no = [r for r in dev_rows if r["magic_ok"] == "no"]
    add("l1", "dev rows in manifest", 1751, len(dev_rows))
    add("l1", "dev magic_ok=yes rows in manifest", 1745, len(dev_magic_yes))
    add("l1", "dev magic_ok=no rows in manifest", 6, len(dev_magic_no))
    add("l1", "L1 clean/total derived from manifest", "1745/1751",
        f"{len(dev_magic_yes)}/{len(dev_rows)}")

    dev_files = {f["sha256"]: f for f in report["files"] if f.get("split") == "dev"}
    add("l1", "pinned report L1 dev clean/total", "1745/1751",
        f"{report['scalars']['L1']['dev']['clean']}/{report['scalars']['L1']['dev']['total']}")
    add("l1", "report dev clean set == manifest magic_ok=yes dev set", True,
        {s for s, f in dev_files.items() if f.get("classification") == "clean"}
        == {r["sha256"] for r in dev_magic_yes})
    add("l1", "census L1-fail sha set == report L1-fail sha set", True,
        {r["sha256"] for r in l1_fail}
        == {s for s, f in dev_files.items() if f.get("classification") != "clean"})
    add("l1", "L1 if stubs excluded (proposal arithmetic)", "1745/1745",
        f"{len(dev_rows) - len(dev_magic_no)}/{len(dev_rows) - len(dev_magic_no)}")

    # --- L2 cause breakdown ---------------------------------------------------
    empty_mesh = sum(1 for r in l2_fail if r["failed_check"] == "empty-mesh")
    missing_store = sum(1 for r in l2_fail if r["error_class"] == "missing-geometry-store")
    empty_store = sum(1 for r in l2_fail if r["error_class"] == "empty-geometry-store")
    add("l2_cause", "L2 failures empty-mesh (failed_check)", 72, empty_mesh)
    add("l2_cause", "L2 failures missing-geometry-store (error_class)", 19, missing_store)
    add("l2_cause", "L2 failures empty-geometry-store (error_class)", 10, empty_store)
    add("l2_cause", "L2 store errors (missing + empty)", 29, missing_store + empty_store)
    add("l2_cause", "causes partition the 101 failures", 101,
        empty_mesh + missing_store + empty_store)
    add("l2_cause", "rows with both failed_check and error_class", 0,
        sum(1 for r in l2_fail if r["failed_check"] and r["error_class"]))
    add("l2_cause", "rows with neither failed_check nor error_class", 0,
        sum(1 for r in l2_fail if not r["failed_check"] and not r["error_class"]))

    dev_l2 = report["splits"]["dev"]["l2"]
    add("l2_cause", "pinned report L2 dev pass/total", "1280/1381",
        f"{dev_l2['pass']}/{dev_l2['parts']}")
    add("l2_cause", "pinned report L2 dev failures", 101, dev_l2["fail"])
    dev_parts = [r for r in dev_rows if r["kind"] == "part"]
    add("l2_cause", "dev kind=part rows in manifest (L2 denominator)", 1381, len(dev_parts))
    add("l2_cause", "report L2 population == manifest dev part set", True,
        {s for s, f in dev_files.items() if f.get("l2")}
        == {r["sha256"] for r in dev_parts})
    add("l2_cause", "L2 pass derived as denominator - failures", 1280,
        len(dev_parts) - len(l2_fail))
    add("l2_cause", "census L2-fail sha set == report L2-fail sha set", True,
        {r["sha256"] for r in l2_fail}
        == {s for s, f in dev_files.items()
            if f.get("l2") and f["l2"].get("status") != "pass"})

    # --- reference-plane join -------------------------------------------------
    ref_only_rows = [r for r in reference if r["verdict"] == "reference-plane-only"]
    add("reference_join", "reference-plane-only verdict rows", 44, len(ref_only_rows))
    add("reference_join", "reference-plane-only rows all L2 fail there", 44,
        sum(1 for r in ref_only_rows if r["l2_status"] == "fail"))
    census_by_sha = {r["sha256"]: r for r in census}
    joined = [census_by_sha[s] for s in ref_only_shas if s in census_by_sha]
    add("reference_join", "reference-plane-only rows present in census", 44, len(joined))
    add("reference_join", "of those, disposition reference-plane-only", 39,
        sum(1 for r in joined if r["disposition"] == "reference-plane-only"))
    add("reference_join", "of those, disposition store-ausente", 5,
        sum(1 for r in joined if r["disposition"] == "store-ausente"))
    add("reference_join", "the 5 store-ausente are empty-geometry-store", 5,
        sum(1 for r in joined
            if r["disposition"] == "store-ausente"
            and r["error_class"] == "empty-geometry-store"))
    add("reference_join", "census reference-plane-only rows all carry the verdict", 39,
        sum(1 for r in census
            if r["disposition"] == "reference-plane-only" and r["sha256"] in ref_only_shas))

    # --- documented negatives, honest ceiling, remaining open -----------------
    doc_neg_ref = sum(1 for r in l2_fail if r["sha256"] in ref_only_shas)
    doc_neg_stub = sum(1 for r in l2_fail if r["disposition"] == "stub")
    doc_neg_overlap = sum(
        1 for r in l2_fail if r["sha256"] in ref_only_shas and r["disposition"] == "stub"
    )
    documented = doc_neg_ref + doc_neg_stub - doc_neg_overlap
    add("ceiling", "documented negatives: reference-plane-only among L2 failures", 44, doc_neg_ref)
    add("ceiling", "documented negatives: stub among L2 failures", 4, doc_neg_stub)
    add("ceiling", "documented-negative stubs all kind=not-a-catpart", 4,
        sum(1 for r in l2_fail
            if r["disposition"] == "stub" and r["kind"] == "not-a-catpart"))
    add("ceiling", "reference/stub overlap among L2 failures", 0, doc_neg_overlap)
    add("ceiling", "documented negatives total", 48, documented)
    ceiling_num = len(dev_parts) - documented
    add("ceiling", "honest L2 ceiling numerator (1381 - 48)", 1333, ceiling_num)
    add("ceiling", "honest L2 ceiling", "1333/1381", f"{ceiling_num}/{len(dev_parts)}")
    add("ceiling", "honest L2 ceiling percent (1dp)", "96.5",
        f"{ceiling_num / len(dev_parts) * 100:.1f}")

    remaining = [
        r for r in l2_fail
        if r["sha256"] not in ref_only_shas and r["disposition"] != "stub"
    ]
    rem_disp = Counter(r["disposition"] for r in remaining)
    add("ceiling", "remaining open failures", 53, len(remaining))
    add("ceiling", "remaining e5-candidate-0xf1", 2, rem_disp.get("e5-candidate-0xf1", 0))
    add("ceiling", "remaining e5-candidate-no-link", 10, rem_disp.get("e5-candidate-no-link", 0))
    add("ceiling", "remaining no-e5-geometry", 21, rem_disp.get("no-e5-geometry", 0))
    add("ceiling", "remaining non-reference store-ausente", 20, rem_disp.get("store-ausente", 0))
    add("ceiling", "remaining breakdown sums to 53", 53, sum(rem_disp.values()))
    add("ceiling", "pass + remaining == ceiling numerator", ceiling_num,
        (len(dev_parts) - len(l2_fail)) + len(remaining))

    # --- 0xf1 rows --------------------------------------------------------------
    f1_rows = {r["path"]: r for r in census if r["disposition"] == "e5-candidate-0xf1"}
    servo = next((r for p, r in f1_rows.items() if "Support-Servo-Para" in p), {})
    bague = next((r for p, r in f1_rows.items() if "Bague-Vissage-Propu" in p), {})
    add("f1", "Support-Servo winner faces", 45, servo.get("e5_winner_faces"))
    add("f1", "Support-Servo winner surface classes",
        "0xc8:16;0xc9:18;0xf1:11", servo.get("e5_winner_surface_classes"))
    add("f1", "Support-Servo 0xf1 kinds", "1:6;2:3;3:2", servo.get("e5_f1_kinds"))
    add("f1", "Support-Servo kind-1 seam identity",
        "pairs=1;match=1;worst=0", servo.get("f1_kind1_seam_identity"))
    add("f1", "Support-Servo edge blockers",
        "edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2",
        ";".join(t for t in servo.get("e5_first_blocker", "").split(";")
                 if t.startswith("edge-pc-")))
    add("f1", "Bague winner faces", 17, bague.get("e5_winner_faces"))
    add("f1", "Bague winner surface classes",
        "0xc8:3;0xc9:10;0xf1:4", bague.get("e5_winner_surface_classes"))
    add("f1", "Bague 0xf1 kinds", "2:4", bague.get("e5_f1_kinds"))
    add("f1", "Bague edge blockers", "edge-pc-0x96:2;edge-pc-0x97:2",
        ";".join(t for t in bague.get("e5_first_blocker", "").split(";")
                 if t.startswith("edge-pc-")))
    add("f1", "both 0xf1 rows have linked winner bodies", True,
        all(int(r["e5_linked_bodies"]) > 0 and int(r["e5_winner_faces"]) > 0
            for r in f1_rows.values()))

    # --- internal consistency of the class columns ------------------------------
    by_disp = {d: [r for r in census if r["disposition"] == d] for d in disp}
    add("internal", "no-e5-geometry rows all e5_records=0", 21,
        sum(1 for r in by_disp.get("no-e5-geometry", []) if r["e5_records"] == "0"))
    add("internal", "e5-candidate-no-link rows all linked_bodies=0, records>0", 10,
        sum(1 for r in by_disp.get("e5-candidate-no-link", [])
            if r["e5_linked_bodies"] == "0" and int(r["e5_records"]) > 0))
    add("internal", "reference-plane-only rows all linked_bodies=0", 39,
        sum(1 for r in by_disp.get("reference-plane-only", [])
            if r["e5_linked_bodies"] == "0"))
    add("internal", "stub rows all e5_records=0", 6,
        sum(1 for r in by_disp.get("stub", []) if r["e5_records"] == "0"))
    add("internal", "store-ausente rows all carry a store error_class", 25,
        sum(1 for r in by_disp.get("store-ausente", []) if r["error_class"]))

    # --- pinned-report scalars not present in the census CSV ----------------------
    ho = report["scalars"]["L2"]["held-out"]
    add("report_scalar", "pinned report L2 held-out", "61/61", f"{ho['pass']}/{ho['total']}")
    l3 = report["scalars"]["L3"]
    add("report_scalar", "pinned report L3 resolved/total", "23/23",
        f"{l3['resolved']}/{l3['total']}")
    add("report_scalar", "pinned report run_id", "20261212T020324Z-9a461f",
        report.get("run_id"))

    return audit.checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--census", type=Path, default=CENSUS)
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="compare the committed checks CSV with a fresh recount")
    args = parser.parse_args()

    checks = build_checks(args.census, args.reference, args.manifest, args.report)
    failures = [c for c in checks if c["result"] == "MISMATCH"]

    if args.check:
        _h, committed = read_csv(args.out)
        if committed != checks:
            print(f"MISMATCH: {args.out} differs from a fresh recount")
            return 1
        print(f"ok: {args.out} ({len(checks)} checks, {len(failures)} mismatches)")
        return 1 if failures else 0

    audit = Audit()
    audit.checks = checks
    audit.n = len(checks)
    audit.write(args.out)
    print(f"dyn-129 recount: {len(checks)} checks, {len(failures)} mismatches")
    print(f"output: {args.out}")
    for c in failures:
        print(f"  {c['check_id']} {c['category']}: {c['description']} "
              f"expected={c['expected']} observed={c['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
