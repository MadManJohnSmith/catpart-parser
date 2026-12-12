#!/usr/bin/env python3
"""Independently recount dyn-381's recount of the dyn-129 L1/L2 census.

Every figure is re-derived from three committed CSVs only:

- ``docs/evidence/data/dyn-129-census.csv`` (103 Dev failure rows),
- ``docs/evidence/data/reference-plane-only-parts.csv`` (the reference-plane
  census the dyn-129 census joins; its Dev rows only are read),
- ``manifests/corpus-manifest.csv`` (the Dev denominators; Dev split only).

No aggregate from dyn-381's note, checks CSV or script is an input. Each
value is computed from the source CSVs first and only then joined, in the
``dyn381_join`` category, against the figure dyn-381 published for it. The
dyn-129, dyn-367 and dyn-381 artifacts are read-only here and none is
edited. Only the Dev split is read; held-out v2 is never used.

    python scripts/triage/audit_dyn397_dyn381_recount.py
    python scripts/triage/audit_dyn397_dyn381_recount.py --check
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
OUT = DATA / "dyn-397-dyn381-recount-checks.csv"

# Provenance of the figures joined in the dyn381_join category: they were
# published in docs/evidence/2026-12-13-dyn-381-dyn367-recount.md and its
# checks CSV on origin/fleet/dyn-381-dyn367-recount @ d46d04cb (90 checks,
# 90 MATCH). They are never used as inputs.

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

DISPOSITIONS = [
    "reference-plane-only",
    "store-ausente",
    "no-e5-geometry",
    "e5-candidate-no-link",
    "e5-candidate-0xf1",
    "stub",
]

STORE_ERRORS = {"missing-geometry-store", "empty-geometry-store"}
L1_STATUSES = {"missing-invariant", "crash"}
REFERENCE_VERDICTS = {"reference-plane-only", "other"}

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def index_by_sha(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {row["sha256"]: row for row in rows}


def components(text: str) -> dict[str, int]:
    """Parse a ``name:count;...`` string into a name to count mapping."""
    return dict(part.split(":") for part in text.split(";") if part)


def component_count(text: str, name: str) -> int:
    return int(components(text).get(name, 0))


def component_total(text: str) -> int:
    return sum(int(count) for count in components(text).values())


def edge_blockers(blocker: str) -> str:
    """Keep only the edge-pc components of a first-blocker string."""
    return ";".join(part for part in blocker.split(";") if part.startswith("edge-pc-"))


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: Any,
            observed: Any) -> None:
        self.rows.append({
            "check_id": f"D397-{len(self.rows) + 1:03d}",
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if expected == observed else "MISMATCH",
        })

    def count(self, result: str) -> int:
        return sum(1 for row in self.rows if row["result"] == result)

    def write(self, path: Path) -> None:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="regenerate and fail on any MISMATCH")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    census_columns, census = read_rows(CENSUS)
    _, reference_rows = read_rows(REFERENCE)
    _, manifest_rows = read_rows(MANIFEST)

    # Only the Dev split is kept from every source.
    reference = [row for row in reference_rows if row["split"] == "dev"]
    manifest = [row for row in manifest_rows if row["split"] == "dev"]

    census_by_sha = index_by_sha(census)
    manifest_by_sha = index_by_sha(manifest)
    reference_by_sha = index_by_sha(reference)

    l1_failures = [row for row in census if row["l1_status"] != "clean"]
    l2_failures = [row for row in census if row["l2_status"] == "fail"]
    l2_other = [row for row in census if row["l2_status"] != "fail"]
    overlap = [row for row in census
               if row["l1_status"] != "clean" and row["l2_status"] == "fail"]

    dispositions = Counter(row["disposition"] for row in census)
    classes = sorted(dispositions)
    detector_lines = {row["disposition"]: row["detector_does_not_discriminate"]
                      for row in census}

    dev_parts = [row for row in manifest if row["kind"] == "part"]
    dev_magic_yes = [row for row in manifest if row["magic_ok"] == "yes"]
    dev_magic_no = [row for row in manifest if row["magic_ok"] == "no"]

    causes = Counter(row["failed_check"] or row["error_class"]
                     for row in l2_failures)
    store_errors = causes["missing-geometry-store"] + causes["empty-geometry-store"]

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

    negatives = len(reference_verdicts) + len(l2_stubs)
    denominator = len(dev_parts)
    failures = len(l2_failures)
    passes = denominator - failures
    ceiling = denominator - negatives
    remaining = failures - negatives
    percent = round(100 * ceiling / denominator, 1)
    remaining_breakdown = (
        dispositions["e5-candidate-0xf1"]
        + dispositions["e5-candidate-no-link"]
        + dispositions["no-e5-geometry"]
        + dispositions["store-ausente"] - len(reference_store)
    )

    f1_rows = {row["path"].split("/")[-1]: row for row in census
               if row["disposition"] == "e5-candidate-0xf1"}
    support = f1_rows["SP02_BETA_Support-Servo-Para.CATPart"]
    bague = f1_rows["SP02_ALPHA_Bague-Vissage-Propu.CATPart"]

    checks = Checks()

    # -- population ------------------------------------------------------
    checks.add("population", "census columns", CENSUS_COLUMNS, census_columns)
    checks.add("population", "census sha256 is unique", len(census),
               len(census_by_sha))
    checks.add("population", "census rows sorted by sha256", True,
               [row["sha256"] for row in census] == sorted(census_by_sha))
    checks.add("population", "every census row is Dev", len(census),
               sum(1 for row in census if row["split"] == "dev"))
    checks.add("population", "every census row is a manifest row", len(census),
               sum(1 for row in census if row["sha256"] in manifest_by_sha))
    checks.add("population", "manifest Dev sha256 is unique", len(manifest),
               len(manifest_by_sha))
    checks.add("population", "full manifest sha256 is unique",
               len(manifest_rows), len(index_by_sha(manifest_rows)))
    checks.add("population", "reference Dev sha256 is unique", len(reference),
               len(reference_by_sha))

    # -- reference source ------------------------------------------------
    checks.add("reference_source", "reference Dev rows are the Dev parts",
               len(dev_parts), len(reference))
    checks.add("reference_source", "reference Dev sha set equals Dev parts", True,
               set(reference_by_sha) == {row["sha256"] for row in dev_parts})
    checks.add("reference_source", "reference verdict values are known", 0,
               sum(1 for row in reference
                   if row["verdict"] not in REFERENCE_VERDICTS))

    # -- dispositions ----------------------------------------------------
    checks.add("dispositions", "dispositions partition the census",
               len(census), sum(dispositions.values()))
    checks.add("dispositions", "six disposition classes", 6, len(classes))
    checks.add("dispositions", "classes are the expected six names", True,
               set(classes) == set(DISPOSITIONS))
    checks.add("dispositions", "every row carries a detector-limit line",
               len(census),
               sum(1 for row in census if row["detector_does_not_discriminate"]))
    checks.add("dispositions", "each class maps to a distinct detector line",
               len(classes), len(set(detector_lines.values())))
    checks.add("dispositions", "class to detector line is a bijection",
               len(classes), len(set(detector_lines.items())))
    checks.add("dispositions", "reference-plane-only is the largest class",
               "reference-plane-only", dispositions.most_common(1)[0][0])

    # -- L1 --------------------------------------------------------------
    checks.add("l1", "L1 failures are the non-clean census rows",
               len(l1_failures),
               sum(1 for row in census if row["l1_status"] != "clean"))
    checks.add("l1", "L1 status values are known", 0,
               sum(1 for row in l1_failures
                   if row["l1_status"] not in L1_STATUSES))
    checks.add("l1", "every L1 failure has a stub disposition",
               len(l1_failures),
               sum(1 for row in l1_failures if row["disposition"] == "stub"))
    checks.add("l1", "every L1 failure is magic_ok=no in the manifest",
               len(l1_failures),
               sum(1 for row in l1_failures
                   if manifest_by_sha.get(row["sha256"], {}).get("magic_ok") == "no"))
    checks.add("l1", "census stub set equals manifest magic_ok=no set", True,
               stub_shas == magic_no_shas)
    checks.add("l1", "manifest Dev magic_ok splits the Dev rows", len(manifest),
               len(dev_magic_yes) + len(dev_magic_no))
    checks.add("l1", "manifest Dev magic_ok=no rows are the six stubs", 6,
               len(dev_magic_no))

    # -- L2 --------------------------------------------------------------
    checks.add("l2", "L2 fail and non-fail rows cover the census",
               len(census), len(l2_failures) + len(l2_other))
    checks.add("l2", "each L2 failure has exactly one cause", len(l2_failures),
               sum(1 for row in l2_failures
                   if bool(row["failed_check"]) != bool(row["error_class"])))
    checks.add("l2", "causes partition the L2 failures", len(l2_failures),
               sum(causes.values()))
    checks.add("l2", "store errors are missing plus empty", 29, store_errors)
    checks.add("l2", "empty-mesh dominates the causes", "empty-mesh",
               causes.most_common(1)[0][0])
    checks.add("l2", "every L2 failure is a Dev part", len(l2_failures),
               sum(1 for row in l2_failures
                   if manifest_by_sha.get(row["sha256"], {}).get("kind") == "part"))
    checks.add("l2", "L2 failures are a subset of the census", len(l2_failures),
               sum(1 for row in l2_failures if row["sha256"] in census_by_sha))
    checks.add("l2", "L2 non-failures are L1 failures", len(l2_other),
               sum(1 for row in l2_other if row["l1_status"] != "clean"))

    # -- reference join --------------------------------------------------
    checks.add("reference_join", "every L2 failure fails in the reference census",
               len(l2_failures),
               sum(1 for row in l2_failures
                   if reference_by_sha.get(row["sha256"], {}).get("l2_status") == "fail"))
    checks.add("reference_join", "reference-plane-only verdict rows failed L2",
               len(reference_verdicts),
               sum(1 for row in reference_verdicts
                   if row["l2_status"] == "fail"))
    checks.add("reference_join", "reference-plane-only rows are in the census",
               len(reference_verdicts), len(reference_joined))
    checks.add("reference_join", "joined reference rows split census plus store",
               len(reference_joined),
               sum(1 for row in reference_joined
                   if row["disposition"] == "reference-plane-only")
               + len(reference_store))
    checks.add("reference_join", "joined store rows are empty-geometry-store",
               len(reference_store),
               sum(1 for row in reference_store
                   if row["error_class"] == "empty-geometry-store"))
    checks.add("reference_join", "census reference-plane-only rows carry the verdict",
               dispositions["reference-plane-only"],
               sum(1 for row in census
                   if row["disposition"] == "reference-plane-only"
                   and row["sha256"] in reference_shas))
    checks.add("reference_join", "census store rows inside the reference set",
               len(reference_store),
               sum(1 for row in census
                   if row["disposition"] == "store-ausente"
                   and row["sha256"] in reference_shas))

    # -- ceiling ---------------------------------------------------------
    checks.add("ceiling", "documented negatives are reference plus stubs",
               negatives, len(reference_verdicts) + len(l2_stubs))
    checks.add("ceiling", "reference and stub negatives are disjoint", 0,
               len(reference_shas & {row["sha256"] for row in l2_stubs}))
    checks.add("ceiling", "L2 stubs are kind=not-a-catpart", len(l2_stubs),
               sum(1 for row in l2_stubs if row["kind"] == "not-a-catpart"))
    checks.add("ceiling", "ceiling numerator is parts minus negatives",
               ceiling, denominator - negatives)
    checks.add("ceiling", "remaining is failures minus negatives",
               remaining, failures - negatives)
    checks.add("ceiling", "pass plus remaining equals the ceiling", ceiling,
               passes + remaining)
    checks.add("ceiling", "remaining breakdown sums to remaining", remaining,
               remaining_breakdown)
    checks.add("ceiling", "pass is parts minus failures", passes,
               denominator - failures)
    checks.add("ceiling", "percent is the rounded ceiling share", 96.5, percent)

    # -- 0xf1 rows -------------------------------------------------------
    checks.add("f1", "exactly two 0xf1 rows", 2, len(f1_rows))
    checks.add("f1", "0xf1 rows have a linked winner body", len(f1_rows),
               sum(1 for row in f1_rows.values()
                   if int(row["e5_linked_bodies"]) > 0))
    checks.add("f1", "0xf1 rows are empty-mesh L2 failures", len(f1_rows),
               sum(1 for row in f1_rows.values()
                   if row["l2_status"] == "fail"
                   and row["failed_check"] == "empty-mesh"))
    checks.add("f1", "Support-Servo faces equal its surface-class total",
               int(support["e5_winner_faces"]),
               component_total(support["e5_winner_surface_classes"]))
    checks.add("f1", "Support-Servo 0xf1 kinds equal its 0xf1 faces",
               component_count(support["e5_winner_surface_classes"], "0xf1"),
               component_total(support["e5_f1_kinds"]))
    checks.add("f1", "Bague faces equal its surface-class total",
               int(bague["e5_winner_faces"]),
               component_total(bague["e5_winner_surface_classes"]))
    checks.add("f1", "Bague 0xf1 kinds equal its 0xf1 faces",
               component_count(bague["e5_winner_surface_classes"], "0xf1"),
               component_total(bague["e5_f1_kinds"]))
    checks.add("f1", "Support-Servo seam identity is consistent", True,
               support["f1_kind1_seam_identity"] == "pairs=1;match=1;worst=0")
    checks.add("f1", "Support-Servo blockers are edge-pc or surface", True,
               all(part.startswith(("edge-pc-", "surface-"))
                   for part in support["e5_first_blocker"].split(";")))
    checks.add("f1", "Support-Servo surface blocker equals its 0xf1 faces",
               component_count(support["e5_winner_surface_classes"], "0xf1"),
               component_count(support["e5_first_blocker"], "surface-0xf1"))
    checks.add("f1", "Bague blockers are edge-pc or surface", True,
               all(part.startswith(("edge-pc-", "surface-"))
                   for part in bague["e5_first_blocker"].split(";")))
    checks.add("f1", "Bague surface blocker equals its 0xf1 faces",
               component_count(bague["e5_winner_surface_classes"], "0xf1"),
               component_count(bague["e5_first_blocker"], "surface-0xf1"))

    # -- internal consistency -------------------------------------------
    checks.add("internal", "no-e5-geometry rows have no e5 records",
               dispositions["no-e5-geometry"],
               sum(1 for row in census
                   if row["disposition"] == "no-e5-geometry"
                   and row["e5_records"] == "0"))
    checks.add("internal", "e5-candidate-no-link rows have records but no link",
               dispositions["e5-candidate-no-link"],
               sum(1 for row in census
                   if row["disposition"] == "e5-candidate-no-link"
                   and row["e5_linked_bodies"] == "0"
                   and int(row["e5_records"]) > 0))
    checks.add("internal", "reference-plane-only rows have no linked body",
               dispositions["reference-plane-only"],
               sum(1 for row in census
                   if row["disposition"] == "reference-plane-only"
                   and row["e5_linked_bodies"] == "0"))
    checks.add("internal", "stub rows have no e5 records", len(stub_rows),
               sum(1 for row in stub_rows if row["e5_records"] == "0"))
    checks.add("internal", "store-ausente rows carry a store error class",
               dispositions["store-ausente"],
               sum(1 for row in census
                   if row["disposition"] == "store-ausente"
                   and row["error_class"] in STORE_ERRORS))

    # -- join against dyn-381's published figures -----------------------
    # expected = what dyn-381 published (provenance pinned above);
    # observed = the value re-derived here from the source CSVs.
    published = [
        ("census rows", 103, len(census)),
        ("L2 failures", 101, failures),
        ("L1 failures", 6, len(l1_failures)),
        ("L1/L2 overlap", 4, len(overlap)),
        ("manifest Dev rows", 1751, len(manifest)),
        ("manifest Dev parts", 1381, denominator),
        ("manifest Dev magic_ok=yes", 1745, len(dev_magic_yes)),
        ("manifest Dev magic_ok=no", 6, len(dev_magic_no)),
        ("L1 Dev clean", "1745/1751", f"{len(dev_magic_yes)}/{len(manifest)}"),
        ("L1 clean excluding stubs", "1745/1745",
         f"{len(dev_magic_yes)}/{len(manifest) - len(dev_magic_no)}"),
        ("L2 Dev pass", 1280, passes),
        ("L2 Dev parts", "1280/1381", f"{passes}/{denominator}"),
        ("L2 store errors", 29, store_errors),
        ("L2 causes", "72+19+10",
         f"{causes['empty-mesh']}+{causes['missing-geometry-store']}"
         f"+{causes['empty-geometry-store']}"),
        ("reference-plane-only verdict rows", 44, len(reference_verdicts)),
        ("joined reference dispositions", "39+5",
         f"{len(reference_joined) - len(reference_store)}+{len(reference_store)}"),
        ("documented negatives", 48, negatives),
        ("honest L2 ceiling", "1333/1381", f"{ceiling}/{denominator}"),
        ("honest L2 ceiling numerator", 1333, ceiling),
        ("honest L2 ceiling percent", 96.5, percent),
        ("remaining open", 53, remaining),
        ("remaining non-reference breakdown", "2+10+21+20",
         f"{dispositions['e5-candidate-0xf1']}"
         f"+{dispositions['e5-candidate-no-link']}"
         f"+{dispositions['no-e5-geometry']}"
         f"+{dispositions['store-ausente'] - len(reference_store)}"),
        ("dispositions", "39+25+21+10+2+6",
         "+".join(str(dispositions[name]) for name in DISPOSITIONS)),
        ("Support-Servo winner faces", 45, int(support["e5_winner_faces"])),
        ("Support-Servo surface classes", "0xc8:16;0xc9:18;0xf1:11",
         support["e5_winner_surface_classes"]),
        ("Support-Servo 0xf1 kinds", "1:6;2:3;3:2", support["e5_f1_kinds"]),
        ("Support-Servo kind-1 seam identity", "pairs=1;match=1;worst=0",
         support["f1_kind1_seam_identity"]),
        ("Support-Servo edge blockers",
         "edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2",
         edge_blockers(support["e5_first_blocker"])),
        ("Bague winner faces", 17, int(bague["e5_winner_faces"])),
        ("Bague surface classes", "0xc8:3;0xc9:10;0xf1:4",
         bague["e5_winner_surface_classes"]),
        ("Bague 0xf1 kinds", "2:4", bague["e5_f1_kinds"]),
        ("Bague edge blockers", "edge-pc-0x96:2;edge-pc-0x97:2",
         edge_blockers(bague["e5_first_blocker"])),
    ]
    for description, expected, observed in published:
        checks.add("dyn381_join", description, expected, observed)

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
