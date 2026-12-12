#!/usr/bin/env python3
"""Independently recount dyn-288's recount of the dyn-129 L1/L2 census.

Every figure is re-derived from three committed CSVs only:

- ``docs/evidence/data/dyn-129-census.csv`` (103 Dev failure rows),
- ``docs/evidence/data/reference-plane-only-parts.csv`` (the reference-plane
  census the dyn-129 census joins),
- ``manifests/corpus-manifest.csv`` (the Dev denominators; Dev split only).

No aggregate of dyn-288's note, checks CSV or script is used as an input:
each value is computed from the source CSVs first and only then joined, in
the ``dyn288_join`` category, against the figure dyn-288 published for it.
The dyn-129 and dyn-288 artifacts are read-only here; nothing is written to
them. Only the Dev split is read and held-out v2 is never opened.

    python scripts/triage/audit_dyn335_dyn288_recount.py
    python scripts/triage/audit_dyn335_dyn288_recount.py --check
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CENSUS = DATA / "dyn-129-census.csv"
REFERENCE = DATA / "reference-plane-only-parts.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = DATA / "dyn-335-dyn288-recount-checks.csv"

# Provenance of the figures joined in the dyn288_join category. Read from
# origin/t3/dyn-288-dyn129-recount-retry @ 81c115f, never used as inputs.
DYN288_BRANCH = "origin/t3/dyn-288-dyn129-recount-retry"
DYN288_COMMIT = "81c115f87b409bd00f4b1772a6ac6487c55e63a5"
DYN288_CHECKS_SHA256 = "063e242b149bc554d66153c03bb8ead770bffffe07f038619173c343a853ed37"
DYN288_NOTE_SHA256 = "dad13d671c541dc7fdb7ee27375f96e727301807966818ad2e268047219098f5"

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


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: Any,
            observed: Any) -> None:
        match = expected == observed
        self.rows.append({
            "check_id": f"D335-{len(self.rows) + 1:03d}",
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if match else "MISMATCH",
        })

    def count(self, result: str) -> int:
        return sum(1 for row in self.rows if row["result"] == result)

    def write(self, path: Path) -> None:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)


def index_by_sha(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {row["sha256"]: row for row in rows}


def edge_blockers(blocker: str) -> str:
    """Keep only the edge-pc components of a first-blocker string."""
    return ";".join(part for part in blocker.split(";") if part.startswith("edge-pc-"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="regenerate and fail on any MISMATCH")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    census_columns, census = read_rows(CENSUS)
    _, reference = read_rows(REFERENCE)
    _, manifest = read_rows(MANIFEST)

    dev_manifest = [row for row in manifest if row["split"] == "dev"]
    census_by_sha = index_by_sha(census)
    manifest_by_sha = index_by_sha(dev_manifest)

    l2_failures = [row for row in census if row["l2_status"] == "fail"]
    l1_failures = [row for row in census if row["l1_status"] != "clean"]
    overlap = [row for row in census
               if row["l1_status"] != "clean" and row["l2_status"] == "fail"]

    dispositions = Counter(row["disposition"] for row in census)
    classes = sorted(dispositions)
    detector_lines = {row["disposition"]: row["detector_does_not_discriminate"]
                      for row in census}

    dev_parts = [row for row in dev_manifest if row["kind"] == "part"]
    dev_magic_yes = [row for row in dev_manifest if row["magic_ok"] == "yes"]
    dev_magic_no = [row for row in dev_manifest if row["magic_ok"] == "no"]

    causes = Counter(
        row["failed_check"] or row["error_class"] for row in l2_failures
    )

    reference_verdicts = [row for row in reference
                          if row["verdict"] == "reference-plane-only"]
    reference_shas = {row["sha256"] for row in reference_verdicts}
    reference_joined = [census_by_sha[sha] for sha in reference_shas
                        if sha in census_by_sha]
    reference_store = [row for row in reference_joined
                       if row["disposition"] == "store-ausente"]

    stub_rows = [row for row in census if row["disposition"] == "stub"]
    l2_stubs = [row for row in stub_rows if row["l2_status"] == "fail"]
    stub_shas = {row["sha256"] for row in stub_rows}
    magic_no_shas = {row["sha256"] for row in dev_magic_no}

    negatives_reference = len(reference_verdicts)
    negatives_stub = len(l2_stubs)
    negatives = negatives_reference + negatives_stub
    denominator = len(dev_parts)
    failures = len(l2_failures)
    passes = denominator - failures
    ceiling = denominator - negatives
    remaining = failures - negatives

    percent = round(100 * ceiling / denominator, 1)

    f1_rows = {row["path"].split("/")[-1]: row for row in census
               if row["disposition"] == "e5-candidate-0xf1"}
    support = f1_rows["SP02_BETA_Support-Servo-Para.CATPart"]
    bague = f1_rows["SP02_ALPHA_Bague-Vissage-Propu.CATPart"]

    checks = Checks()

    # -- population -----------------------------------------------------
    checks.add("population", "census columns", CENSUS_COLUMNS, census_columns)
    checks.add("population", "census rows", 103, len(census))
    checks.add("population", "distinct sha256", len(census),
               len(census_by_sha))
    checks.add("population", "rows sorted by sha256", True,
               [row["sha256"] for row in census] == sorted(census_by_sha))
    checks.add("population", "all rows dev split", len(census),
               sum(1 for row in census if row["split"] == "dev"))
    checks.add("population", "L2 failure rows", 101, failures)
    checks.add("population", "L1 non-clean rows", 6, len(l1_failures))
    checks.add("population", "L1/L2 overlap rows", 4, len(overlap))
    checks.add("population", "L1 union L2 = census rows", len(census),
               len({row["sha256"] for row in l1_failures} |
                   {row["sha256"] for row in l2_failures}))
    checks.add("population", "manifest dev rows", 1751, len(dev_manifest))

    # -- disposition ----------------------------------------------------
    for name, total in [
        ("reference-plane-only", 39),
        ("store-ausente", 25),
        ("no-e5-geometry", 21),
        ("e5-candidate-no-link", 10),
        ("e5-candidate-0xf1", 2),
        ("stub", 6),
    ]:
        checks.add("disposition", f"{name} rows", total, dispositions[name])
    checks.add("disposition", "dispositions partition the census", len(census),
               sum(dispositions.values()))
    checks.add("disposition", "distinct disposition classes", 6, len(classes))
    checks.add("disposition", "every row carries a detector-limit line",
               len(census),
               sum(1 for row in census
                   if row["detector_does_not_discriminate"]))
    checks.add("disposition", "one detector-limit line per class", len(classes),
               len(set(detector_lines.values())))
    checks.add("disposition", "class to detector line is a bijection",
               len(classes), len(set(detector_lines.items())))

    # -- L1 -------------------------------------------------------------
    checks.add("l1", "missing-invariant failures", 5,
               sum(1 for row in census
                   if row["l1_status"] == "missing-invariant"))
    checks.add("l1", "crash failures", 1,
               sum(1 for row in census if row["l1_status"] == "crash"))
    checks.add("l1", "L1 failures with stub disposition", len(l1_failures),
               sum(1 for row in l1_failures if row["disposition"] == "stub"))
    checks.add("l1", "L1 failures with magic_ok=no", len(l1_failures),
               sum(1 for row in l1_failures
                   if manifest_by_sha.get(row["sha256"], {}).get("magic_ok") == "no"))
    checks.add("l1", "census magic_ok=no set equals stub set", True,
               stub_shas == magic_no_shas)
    checks.add("l1", "manifest dev magic_ok=yes", 1745, len(dev_magic_yes))
    checks.add("l1", "manifest dev magic_ok=no", 6, len(dev_magic_no))
    checks.add("l1", "L1 clean/total derived from manifest",
               "1745/1751", f"{len(dev_magic_yes)}/{len(dev_manifest)}")
    checks.add("l1", "L1 total if the 6 stubs are excluded",
               "1745/1745", f"{len(dev_magic_yes)}/{len(dev_manifest) - len(dev_magic_no)}")

    # -- L2 cause -------------------------------------------------------
    for cause, total in [
        ("empty-mesh", 72),
        ("missing-geometry-store", 19),
        ("empty-geometry-store", 10),
    ]:
        checks.add("l2_cause", f"{cause} failures", total, causes[cause])
    store_errors = causes["missing-geometry-store"] + causes["empty-geometry-store"]
    checks.add("l2_cause", "store errors (missing + empty)", 29, store_errors)
    checks.add("l2_cause", "causes partition the failures", failures,
               sum(causes.values()))
    checks.add("l2_cause", "rows with both failed_check and error_class", 0,
               sum(1 for row in l2_failures
                   if row["failed_check"] and row["error_class"]))
    checks.add("l2_cause", "rows with neither failed_check nor error_class", 0,
               sum(1 for row in l2_failures
                   if not row["failed_check"] and not row["error_class"]))

    # -- L2 denominator -------------------------------------------------
    checks.add("l2_denominator", "manifest dev kind=part", 1381, denominator)
    checks.add("l2_denominator", "L2 pass derived as denominator - failures",
               1280, passes)
    checks.add("l2_denominator", "L2 Dev rate derived from the CSVs",
               "1280/1381", f"{passes}/{denominator}")

    # -- reference join -------------------------------------------------
    checks.add("reference_join", "reference-plane-only verdict rows", 44,
               len(reference_verdicts))
    checks.add("reference_join", "those rows are all dev", len(reference_verdicts),
               sum(1 for row in reference_verdicts if row["split"] == "dev"))
    checks.add("reference_join", "those rows are all L2 failures in the reference CSV",
               len(reference_verdicts),
               sum(1 for row in reference_verdicts if row["l2_status"] == "fail"))
    checks.add("reference_join", "reference-plane-only rows present in the census",
               len(reference_verdicts), len(reference_joined))
    checks.add("reference_join", "joined rows with reference-plane-only disposition",
               39, sum(1 for row in reference_joined
                       if row["disposition"] == "reference-plane-only"))
    checks.add("reference_join", "joined rows with store-ausente disposition", 5,
               len(reference_store))
    checks.add("reference_join", "joined store-ausente rows are empty-geometry-store",
               len(reference_store),
               sum(1 for row in reference_store
                   if row["error_class"] == "empty-geometry-store"))
    checks.add("reference_join", "census reference-plane-only rows all carry the verdict",
               39, sum(1 for row in census
                       if row["disposition"] == "reference-plane-only"
                       and row["sha256"] in reference_shas))

    # -- ceiling --------------------------------------------------------
    checks.add("ceiling", "documented negatives: reference-plane-only",
               negatives_reference, len(reference_verdicts))
    checks.add("ceiling", "documented negatives: stub", negatives_stub, len(l2_stubs))
    checks.add("ceiling", "documented-negative stubs are kind=not-a-catpart",
               len(l2_stubs),
               sum(1 for row in l2_stubs if row["kind"] == "not-a-catpart"))
    checks.add("ceiling", "reference/stub overlap", 0,
               len(reference_shas & {row["sha256"] for row in l2_stubs}))
    checks.add("ceiling", "documented negatives total", 48, negatives)
    checks.add("ceiling", "honest L2 ceiling numerator", 1333, ceiling)
    checks.add("ceiling", "honest L2 ceiling", "1333/1381",
               f"{ceiling}/{denominator}")
    checks.add("ceiling", "honest L2 ceiling percent (1dp)", 96.5, percent)
    checks.add("ceiling", "remaining open failures", 53, remaining)
    checks.add("ceiling", "remaining e5-candidate-0xf1", 2,
               dispositions["e5-candidate-0xf1"])
    checks.add("ceiling", "remaining e5-candidate-no-link", 10,
               dispositions["e5-candidate-no-link"])
    checks.add("ceiling", "remaining no-e5-geometry", 21,
               dispositions["no-e5-geometry"])
    checks.add("ceiling", "remaining non-reference store-ausente", 20,
               dispositions["store-ausente"] - len(reference_store))
    checks.add("ceiling", "remaining breakdown sums to 53", remaining,
               dispositions["e5-candidate-0xf1"] +
               dispositions["e5-candidate-no-link"] +
               dispositions["no-e5-geometry"] +
               dispositions["store-ausente"] - len(reference_store))
    checks.add("ceiling", "pass + remaining equals ceiling", ceiling,
               passes + remaining)

    # -- 0xf1 rows ------------------------------------------------------
    checks.add("f1", "Support-Servo winner faces", 45, int(support["e5_winner_faces"]))
    checks.add("f1", "Support-Servo surface classes",
               "0xc8:16;0xc9:18;0xf1:11", support["e5_winner_surface_classes"])
    checks.add("f1", "Support-Servo 0xf1 kinds", "1:6;2:3;3:2",
               support["e5_f1_kinds"])
    checks.add("f1", "Support-Servo kind-1 seam identity", "pairs=1;match=1;worst=0",
               support["f1_kind1_seam_identity"])
    checks.add("f1", "Support-Servo edge blockers",
               "edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2",
               edge_blockers(support["e5_first_blocker"]))
    checks.add("f1", "Bague winner faces", 17, int(bague["e5_winner_faces"]))
    checks.add("f1", "Bague surface classes", "0xc8:3;0xc9:10;0xf1:4",
               bague["e5_winner_surface_classes"])
    checks.add("f1", "Bague 0xf1 kinds", "2:4", bague["e5_f1_kinds"])
    checks.add("f1", "Bague edge blockers", "edge-pc-0x96:2;edge-pc-0x97:2",
               edge_blockers(bague["e5_first_blocker"]))
    checks.add("f1", "both 0xf1 rows have a linked winner body", 2,
               sum(1 for row in f1_rows.values()
                   if int(row["e5_linked_bodies"]) > 0))

    # -- internal consistency ------------------------------------------
    checks.add("internal", "no-e5-geometry rows have e5_records=0", 21,
               sum(1 for row in census
                   if row["disposition"] == "no-e5-geometry"
                   and row["e5_records"] == "0"))
    checks.add("internal",
               "e5-candidate-no-link rows: no linked body and records>0", 10,
               sum(1 for row in census
                   if row["disposition"] == "e5-candidate-no-link"
                   and row["e5_linked_bodies"] == "0"
                   and int(row["e5_records"]) > 0))
    checks.add("internal", "reference-plane-only rows have no linked body", 39,
               sum(1 for row in census
                   if row["disposition"] == "reference-plane-only"
                   and row["e5_linked_bodies"] == "0"))
    checks.add("internal", "stub rows have e5_records=0", 6,
               sum(1 for row in stub_rows if row["e5_records"] == "0"))
    checks.add("internal", "store-ausente rows carry a store error_class", 25,
               sum(1 for row in census
                   if row["disposition"] == "store-ausente"
                   and row["error_class"] in {"missing-geometry-store",
                                              "empty-geometry-store"}))

    # -- join against dyn-288's published figures ------------------------
    # expected = what dyn-288 published (provenance pinned above);
    # observed = the value re-derived here from the source CSVs.
    dyn288 = [
        ("census rows", 103, len(census)),
        ("L2 failures", 101, failures),
        ("L1 failures", 6, len(l1_failures)),
        ("L1/L2 overlap", 4, len(overlap)),
        ("L1 Dev clean", "1745/1751",
         f"{len(dev_magic_yes)}/{len(dev_manifest)}"),
        ("L2 Dev parts", "1280/1381", f"{passes}/{denominator}"),
        ("documented negatives", 48, negatives),
        ("honest L2 ceiling", "1333/1381", f"{ceiling}/{denominator}"),
        ("honest L2 ceiling percent", 96.5, percent),
        ("remaining open", 53, remaining),
        ("reference-plane-only verdict rows", 44, len(reference_verdicts)),
        ("joined reference dispositions", "39+5",
         f"{len(reference_joined) - len(reference_store)}+{len(reference_store)}"),
        ("L2 causes", "72+19+10",
         f"{causes['empty-mesh']}+{causes['missing-geometry-store']}"
         f"+{causes['empty-geometry-store']}"),
        ("dispositions",
         "39+25+21+10+2+6",
         "+".join(str(dispositions[name]) for name in [
             "reference-plane-only", "store-ausente", "no-e5-geometry",
             "e5-candidate-no-link", "e5-candidate-0xf1", "stub"])),
        ("Support-Servo edge blockers",
         "edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2",
         edge_blockers(support["e5_first_blocker"])),
        ("Bague edge blockers", "edge-pc-0x96:2;edge-pc-0x97:2",
         edge_blockers(bague["e5_first_blocker"])),
    ]
    for description, published, derived in dyn288:
        checks.add("dyn288_join", description, published, derived)

    checks.write(args.out)
    print(f"checks={len(checks.rows)} matches={checks.count('MATCH')} "
          f"mismatches={checks.count('MISMATCH')}")
    print(f"ceiling={ceiling}/{denominator} negatives={negatives} "
          f"remaining={remaining} dispositions={dict(dispositions)}")
    if args.check and checks.count("MISMATCH"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
