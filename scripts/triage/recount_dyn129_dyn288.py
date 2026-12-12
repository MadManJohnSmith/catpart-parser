#!/usr/bin/env python3
"""Independent recount of the dyn-129 L1/L2 ceiling census (dyn-288 retry).

Re-derives the honest L2 ceiling and the documented-negative count from the
committed CSVs only -- ``docs/evidence/data/dyn-129-census.csv``, the
reference-plane census it joins (``reference-plane-only-parts.csv``) and the
corpus manifest (``manifests/corpus-manifest.csv``) -- without importing or
reusing any aggregate of the dyn-129 note or of the earlier dyn-171 recount.
The dyn-129 artifacts are read-only inputs; nothing here writes to them.

    python scripts/triage/recount_dyn129_dyn288.py
    python scripts/triage/recount_dyn129_dyn288.py --check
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
CENSUS = DATA / "dyn-129-census.csv"
REFERENCE = DATA / "reference-plane-only-parts.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = DATA / "dyn-288-dyn129-recount-checks.csv"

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

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        expected, observed = str(expected), str(observed)
        self.checks.append(
            {
                "check_id": "D288-%03d" % (len(self.checks) + 1),
                "category": category,
                "description": description,
                "expected": expected,
                "observed": observed,
                "result": "MATCH" if expected == observed else "MISMATCH",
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


def build_checks(census_path: Path, reference_path: Path, manifest_path: Path) -> list[dict[str, str]]:
    audit = Audit()
    add = audit.add

    header, census = read_csv(census_path)
    _reference_header, reference = read_csv(reference_path)
    _manifest_header, manifest = read_csv(manifest_path)

    man_by_sha = {row["sha256"]: row for row in manifest}
    census_by_sha = {row["sha256"]: row for row in census}
    reference_only = {row["sha256"] for row in reference if row["verdict"] == "reference-plane-only"}

    l1_fail = [row for row in census if row["l1_status"] != "clean"]
    l2_fail = [row for row in census if row["l2_status"] == "fail"]
    overlap = [row for row in l1_fail if row["l2_status"] == "fail"]

    # -- census shape ---------------------------------------------------------
    add("population", "census columns", ";".join(CENSUS_COLUMNS), ";".join(header))
    add("population", "census rows", 103, len(census))
    add("population", "distinct sha256", len(census), len(census_by_sha))
    add("population", "rows sorted by sha256", True,
        [row["sha256"] for row in census] == sorted(row["sha256"] for row in census))
    add("population", "all rows dev split", len(census),
        sum(1 for row in census if row["split"] == "dev"))
    add("population", "L2 failure rows", 101, len(l2_fail))
    add("population", "L1 non-clean rows", 6, len(l1_fail))
    add("population", "L1/L2 overlap rows", 4, len(overlap))
    add("population", "L1 union L2 = census rows", len(census),
        len(l1_fail) + len(l2_fail) - len(overlap))

    # -- disposition table ----------------------------------------------------
    dispositions = Counter(row["disposition"] for row in census)
    add("disposition", "reference-plane-only rows", 39, dispositions.get("reference-plane-only", 0))
    add("disposition", "store-ausente rows", 25, dispositions.get("store-ausente", 0))
    add("disposition", "no-e5-geometry rows", 21, dispositions.get("no-e5-geometry", 0))
    add("disposition", "e5-candidate-no-link rows", 10, dispositions.get("e5-candidate-no-link", 0))
    add("disposition", "e5-candidate-0xf1 rows", 2, dispositions.get("e5-candidate-0xf1", 0))
    add("disposition", "stub rows", 6, dispositions.get("stub", 0))
    add("disposition", "dispositions partition the census", len(census), sum(dispositions.values()))
    add("disposition", "distinct disposition classes", 6, len(dispositions))
    add("disposition", "every row carries a detector-limit line", len(census),
        sum(1 for row in census if row["detector_does_not_discriminate"]))
    add("disposition", "one detector-limit line per class", 6,
        len({row["detector_does_not_discriminate"] for row in census}))

    # -- L1 failures are the non-CATPart stubs --------------------------------
    l1_status = Counter(row["l1_status"] for row in l1_fail)
    add("l1", "missing-invariant failures", 5, l1_status.get("missing-invariant", 0))
    add("l1", "crash failures", 1, l1_status.get("crash", 0))
    add("l1", "L1 failures with stub disposition", len(l1_fail),
        sum(1 for row in l1_fail if row["disposition"] == "stub"))
    add("l1", "L1 failures with magic_ok=no", len(l1_fail),
        sum(1 for row in l1_fail if man_by_sha.get(row["sha256"], {}).get("magic_ok") == "no"))
    add("l1", "census magic_ok=no set equals stub set", True,
        {row["sha256"] for row in census if man_by_sha.get(row["sha256"], {}).get("magic_ok") == "no"}
        == {row["sha256"] for row in census if row["disposition"] == "stub"})

    dev_rows = [row for row in manifest if row["split"] == "dev"]
    dev_magic_yes = [row for row in dev_rows if row["magic_ok"] == "yes"]
    dev_magic_no = [row for row in dev_rows if row["magic_ok"] == "no"]
    add("l1", "manifest dev rows", 1751, len(dev_rows))
    add("l1", "manifest dev magic_ok=yes", 1745, len(dev_magic_yes))
    add("l1", "manifest dev magic_ok=no", 6, len(dev_magic_no))
    add("l1", "L1 clean/total derived from manifest", "1745/1751",
        f"{len(dev_magic_yes)}/{len(dev_rows)}")
    add("l1", "L1 total if the 6 stubs are excluded", "1745/1745",
        f"{len(dev_rows) - len(dev_magic_no)}/{len(dev_rows) - len(dev_magic_no)}")

    # -- L2 causes ------------------------------------------------------------
    empty_mesh = sum(1 for row in l2_fail if row["failed_check"] == "empty-mesh")
    missing_store = sum(1 for row in l2_fail if row["error_class"] == "missing-geometry-store")
    empty_store = sum(1 for row in l2_fail if row["error_class"] == "empty-geometry-store")
    add("l2_cause", "empty-mesh failures", 72, empty_mesh)
    add("l2_cause", "missing-geometry-store failures", 19, missing_store)
    add("l2_cause", "empty-geometry-store failures", 10, empty_store)
    add("l2_cause", "store errors (missing + empty)", 29, missing_store + empty_store)
    add("l2_cause", "causes partition the failures", len(l2_fail),
        empty_mesh + missing_store + empty_store)
    add("l2_cause", "rows with both failed_check and error_class", 0,
        sum(1 for row in l2_fail if row["failed_check"] and row["error_class"]))
    add("l2_cause", "rows with neither failed_check nor error_class", 0,
        sum(1 for row in l2_fail if not row["failed_check"] and not row["error_class"]))

    dev_parts = [row for row in dev_rows if row["kind"] == "part"]
    add("l2_denominator", "manifest dev kind=part (L2 denominator)", 1381, len(dev_parts))
    add("l2_denominator", "L2 pass derived as denominator - failures", 1280,
        len(dev_parts) - len(l2_fail))
    add("l2_denominator", "L2 Dev rate derived from the CSVs", "1280/1381",
        f"{len(dev_parts) - len(l2_fail)}/{len(dev_parts)}")

    # -- reference-plane join -------------------------------------------------
    reference_rows = [row for row in reference if row["verdict"] == "reference-plane-only"]
    add("reference_join", "reference-plane-only verdict rows", 44, len(reference_rows))
    add("reference_join", "those rows are all L2 failures in the census", len(reference_only),
        sum(1 for row in reference_rows if row["l2_status"] == "fail"))
    joined = [census_by_sha[sha] for sha in reference_only if sha in census_by_sha]
    add("reference_join", "reference-plane-only rows present in the census", len(reference_only),
        len(joined))
    add("reference_join", "joined rows with reference-plane-only disposition", 39,
        sum(1 for row in joined if row["disposition"] == "reference-plane-only"))
    add("reference_join", "joined rows with store-ausente disposition", 5,
        sum(1 for row in joined if row["disposition"] == "store-ausente"))
    add("reference_join", "joined store-ausente rows are empty-geometry-store", 5,
        sum(1 for row in joined
            if row["disposition"] == "store-ausente"
            and row["error_class"] == "empty-geometry-store"))
    add("reference_join", "census reference-plane-only rows all carry the verdict", 39,
        sum(1 for row in census
            if row["disposition"] == "reference-plane-only" and row["sha256"] in reference_only))

    # -- documented negatives and the honest ceiling --------------------------
    neg_reference = sum(1 for row in l2_fail if row["sha256"] in reference_only)
    neg_stub = sum(1 for row in l2_fail if row["disposition"] == "stub")
    neg_overlap = sum(1 for row in l2_fail
                      if row["sha256"] in reference_only and row["disposition"] == "stub")
    documented = neg_reference + neg_stub - neg_overlap
    add("ceiling", "documented negatives: reference-plane-only", 44, neg_reference)
    add("ceiling", "documented negatives: stub", 4, neg_stub)
    add("ceiling", "documented-negative stubs are kind=not-a-catpart", 4,
        sum(1 for row in l2_fail
            if row["disposition"] == "stub" and row["kind"] == "not-a-catpart"))
    add("ceiling", "reference/stub overlap", 0, neg_overlap)
    add("ceiling", "documented negatives total", 48, documented)
    ceiling = len(dev_parts) - documented
    add("ceiling", "honest L2 ceiling numerator", 1333, ceiling)
    add("ceiling", "honest L2 ceiling", "1333/1381", f"{ceiling}/{len(dev_parts)}")
    add("ceiling", "honest L2 ceiling percent (1dp)", "96.5",
        f"{ceiling / len(dev_parts) * 100:.1f}")

    remaining = [row for row in l2_fail
                 if row["sha256"] not in reference_only and row["disposition"] != "stub"]
    remaining_dispositions = Counter(row["disposition"] for row in remaining)
    add("ceiling", "remaining open failures", 53, len(remaining))
    add("ceiling", "remaining e5-candidate-0xf1", 2,
        remaining_dispositions.get("e5-candidate-0xf1", 0))
    add("ceiling", "remaining e5-candidate-no-link", 10,
        remaining_dispositions.get("e5-candidate-no-link", 0))
    add("ceiling", "remaining no-e5-geometry", 21,
        remaining_dispositions.get("no-e5-geometry", 0))
    add("ceiling", "remaining non-reference store-ausente", 20,
        remaining_dispositions.get("store-ausente", 0))
    add("ceiling", "remaining breakdown sums to 53", len(remaining),
        sum(remaining_dispositions.values()))
    add("ceiling", "pass + remaining equals ceiling", ceiling,
        (len(dev_parts) - len(l2_fail)) + len(remaining))

    # -- 0xf1 rows ------------------------------------------------------------
    f1_rows = [row for row in census if row["disposition"] == "e5-candidate-0xf1"]
    servo = next((row for row in f1_rows if "Support-Servo-Para" in row["path"]), {})
    bague = next((row for row in f1_rows if "Bague-Vissage-Propu" in row["path"]), {})
    add("f1", "Support-Servo winner faces", 45, servo.get("e5_winner_faces"))
    add("f1", "Support-Servo surface classes", "0xc8:16;0xc9:18;0xf1:11",
        servo.get("e5_winner_surface_classes"))
    add("f1", "Support-Servo 0xf1 kinds", "1:6;2:3;3:2", servo.get("e5_f1_kinds"))
    add("f1", "Support-Servo kind-1 seam identity", "pairs=1;match=1;worst=0",
        servo.get("f1_kind1_seam_identity"))
    add("f1", "Support-Servo edge blockers",
        "edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2",
        ";".join(token for token in servo.get("e5_first_blocker", "").split(";")
                 if token.startswith("edge-pc-")))
    add("f1", "Bague winner faces", 17, bague.get("e5_winner_faces"))
    add("f1", "Bague surface classes", "0xc8:3;0xc9:10;0xf1:4",
        bague.get("e5_winner_surface_classes"))
    add("f1", "Bague 0xf1 kinds", "2:4", bague.get("e5_f1_kinds"))
    add("f1", "Bague edge blockers", "edge-pc-0x96:2;edge-pc-0x97:2",
        ";".join(token for token in bague.get("e5_first_blocker", "").split(";")
                 if token.startswith("edge-pc-")))
    add("f1", "both 0xf1 rows have a linked winner body", 2,
        sum(1 for row in f1_rows
            if int(row["e5_linked_bodies"]) > 0 and int(row["e5_winner_faces"]) > 0))

    # -- class-column consistency --------------------------------------------
    by_disposition = {name: [row for row in census if row["disposition"] == name]
                      for name in dispositions}
    add("internal", "no-e5-geometry rows have e5_records=0", 21,
        sum(1 for row in by_disposition.get("no-e5-geometry", [])
            if row["e5_records"] == "0"))
    add("internal", "e5-candidate-no-link rows: no linked body, records>0", 10,
        sum(1 for row in by_disposition.get("e5-candidate-no-link", [])
            if row["e5_linked_bodies"] == "0" and int(row["e5_records"]) > 0))
    add("internal", "reference-plane-only rows have no linked body", 39,
        sum(1 for row in by_disposition.get("reference-plane-only", [])
            if row["e5_linked_bodies"] == "0"))
    add("internal", "stub rows have e5_records=0", 6,
        sum(1 for row in by_disposition.get("stub", []) if row["e5_records"] == "0"))
    add("internal", "store-ausente rows carry a store error_class", 25,
        sum(1 for row in by_disposition.get("store-ausente", []) if row["error_class"]))

    return audit.checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--census", type=Path, default=CENSUS)
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="compare the committed checks CSV with a fresh recount")
    args = parser.parse_args()

    checks = build_checks(args.census, args.reference, args.manifest)
    failures = [check for check in checks if check["result"] == "MISMATCH"]

    if args.check:
        _header, committed = read_csv(args.out)
        if committed != checks:
            print(f"MISMATCH: {args.out} differs from a fresh recount")
            return 1
        print(f"ok: {args.out} ({len(checks)} checks, {len(failures)} mismatches)")
        return 1 if failures else 0

    audit = Audit()
    audit.checks = checks
    audit.write(args.out)
    print(f"dyn-129 recount (dyn-288): {len(checks)} checks, {len(failures)} mismatches")
    print(f"output: {args.out}")
    for check in failures:
        print(f"  {check['check_id']} {check['category']}: {check['description']} "
              f"expected={check['expected']} observed={check['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
