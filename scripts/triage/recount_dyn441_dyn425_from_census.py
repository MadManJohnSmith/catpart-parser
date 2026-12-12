#!/usr/bin/env python3
"""Independent recount of dyn-425's recount of the dyn-129 L1/L2 census.

Only three committed CSVs are read:

- ``docs/evidence/data/dyn-129-census.csv``: the Dev failure rows,
- ``docs/evidence/data/reference-plane-only-parts.csv``: the reference-plane
  census, Dev rows only,
- ``manifests/corpus-manifest.csv``: the Dev denominators.

Every figure is recomputed here from those rows. No aggregate from dyn-425's
note, checks CSV or script is an input: dyn-425's published values are only
joined back, one check at a time, after the figure has been derived. The
dyn-129, dyn-409 and dyn-425 artifacts are read-only and none is edited. The
held-out v2 split is never opened.

    python scripts/triage/recount_dyn441_dyn425_from_census.py
    python scripts/triage/recount_dyn441_dyn425_from_census.py --check
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CENSUS_PATH = DATA / "dyn-129-census.csv"
REFERENCE_PATH = DATA / "reference-plane-only-parts.csv"
MANIFEST_PATH = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_OUT = DATA / "dyn-441-dyn425-recount-checks.csv"

Row = dict[str, str]

CENSUS_HEADER = [
    "sha256", "split", "path", "kind", "l1_status", "l2_status",
    "failed_check", "error_class", "disposition", "e5_records",
    "e5_linked_bodies", "e5_winner_faces", "e5_winner_surface_classes",
    "e5_f1_kinds", "f1_kind1_seam_identity", "e5_first_blocker",
    "detector_does_not_discriminate",
]
DISPOSITION_ORDER = (
    "reference-plane-only", "store-ausente", "no-e5-geometry",
    "e5-candidate-no-link", "e5-candidate-0xf1", "stub",
)
STORE_CLASSES = {"missing-geometry-store", "empty-geometry-store"}
L1_CLASSES = {"missing-invariant", "crash"}
CHECK_FIELDS = ("check_id", "category", "description", "expected", "observed",
                "result")

# Values dyn-425 published for dyn-409 (origin/fleet/dyn-425-dyn409-recount @
# 3369d18e, docs/evidence/2026-12-13-dyn-425-dyn409-recount.md and its checks
# CSV). They are comparison targets, never derivation inputs.
PUBLISHED = {
    "census rows": "103",
    "L2 failures": "101",
    "L1 failures": "6",
    "L1/L2 overlap": "4",
    "manifest Dev rows": "1751",
    "manifest Dev parts": "1381",
    "manifest Dev magic_ok=yes": "1745",
    "manifest Dev magic_ok=no": "6",
    "L1 Dev clean": "1745/1751",
    "L1 clean excluding stubs": "1745/1745",
    "L2 Dev pass": "1280",
    "L2 Dev parts": "1280/1381",
    "L2 store errors": "29",
    "L2 causes": "72+19+10",
    "reference-plane-only verdict rows": "44",
    "joined reference dispositions": "39+5",
    "documented negatives": "48",
    "honest L2 ceiling": "1333/1381",
    "honest L2 ceiling numerator": "1333",
    "honest L2 ceiling percent": "96.5",
    "remaining open": "53",
    "dispositions": "39+25+21+10+2+6",
    "Support-Servo winner faces": "45",
    "Support-Servo surface classes": "0xc8:16;0xc9:18;0xf1:11",
    "Support-Servo 0xf1 kinds": "1:6;2:3;3:2",
    "Support-Servo kind-1 seam identity": "pairs=1;match=1;worst=0",
    "Support-Servo edge blockers": "edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2",
    "Bague winner faces": "17",
    "Bague surface classes": "0xc8:3;0xc9:10;0xf1:4",
    "Bague 0xf1 kinds": "2:4",
    "Bague edge blockers": "edge-pc-0x96:2;edge-pc-0x97:2",
}


def read_rows(path: Path) -> tuple[list[str], list[Row]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def tally(text: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for entry in filter(None, text.split(";")):
        name, _, value = entry.partition(":")
        counts[name] += int(value)
    return counts


def edge_pc_blockers(text: str) -> str:
    return ";".join(entry for entry in text.split(";")
                   if entry.startswith("edge-pc-"))


class Recount:
    def __init__(self) -> None:
        self.checks: list[Row] = []

    def expect(self, category: str, description: str, observed: object,
               expected: object) -> None:
        observed_text, expected_text = str(observed), str(expected)
        self.checks.append({
            "check_id": f"D441-{len(self.checks) + 1:03d}",
            "category": category,
            "description": description,
            "expected": expected_text,
            "observed": observed_text,
            "result": ("MATCH" if observed_text == expected_text
                       else "MISMATCH"),
        })

    def mismatches(self) -> int:
        return sum(check["result"] == "MISMATCH" for check in self.checks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="exit non-zero when any check mismatches")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    census_header, census = read_rows(CENSUS_PATH)
    _, reference_rows = read_rows(REFERENCE_PATH)
    _, manifest_rows = read_rows(MANIFEST_PATH)
    reference = [row for row in reference_rows if row["split"] == "dev"]
    manifest = [row for row in manifest_rows if row["split"] == "dev"]

    census_by_sha = {row["sha256"]: row for row in census}
    reference_by_sha = {row["sha256"]: row for row in reference}
    manifest_by_sha = {row["sha256"]: row for row in manifest}

    # -- derivation -------------------------------------------------------
    l1_failing = [row for row in census if row["l1_status"] != "clean"]
    l2_failing = [row for row in census if row["l2_status"] == "fail"]
    both_failing = [row for row in l1_failing if row["l2_status"] == "fail"]

    dispositions = Counter(row["disposition"] for row in census)
    causes = Counter(row["failed_check"] or row["error_class"]
                     for row in l2_failing)
    store_errors = sum(causes[name] for name in STORE_CLASSES)
    limit_lines = {row["disposition"]: row["detector_does_not_discriminate"]
                   for row in census}

    dev_parts = [row for row in manifest if row["kind"] == "part"]
    magic_yes = [row for row in manifest if row["magic_ok"] == "yes"]
    magic_no = [row for row in manifest if row["magic_ok"] == "no"]
    dev_part_sha = {row["sha256"] for row in dev_parts}

    reference_negatives = [row for row in reference
                           if row["verdict"] == "reference-plane-only"]
    reference_negative_sha = {row["sha256"] for row in reference_negatives}
    in_census = [census_by_sha[sha] for sha in reference_negative_sha
                 if sha in census_by_sha]
    in_census_store = [row for row in in_census
                       if row["disposition"] == "store-ausente"]

    stub_rows = [row for row in census if row["disposition"] == "stub"]
    stub_l2 = [row for row in stub_rows if row["l2_status"] == "fail"]
    stub_sha = {row["sha256"] for row in stub_rows}

    denominator = len(dev_parts)
    failures = len(l2_failing)
    passes = denominator - failures
    negatives = len(reference_negatives) + len(stub_l2)
    ceiling = denominator - negatives
    remaining = failures - negatives
    percent = round(100 * ceiling / denominator, 1)

    f1_by_file = {row["path"].rsplit("/", 1)[-1]: row for row in census
                  if row["disposition"] == "e5-candidate-0xf1"}
    support = f1_by_file["SP02_BETA_Support-Servo-Para.CATPart"]
    bague = f1_by_file["SP02_ALPHA_Bague-Vissage-Propu.CATPart"]

    recount = Recount()
    expect = recount.expect

    # -- sources ----------------------------------------------------------
    expect("sources", "census header is the documented one", census_header,
           CENSUS_HEADER)
    expect("sources", "census sha256 values are unique", len(census_by_sha),
           len(census))
    expect("sources", "census is sorted by sha256",
           [row["sha256"] for row in census] == sorted(census_by_sha), True)
    expect("sources", "every census row is Dev",
           sum(row["split"] == "dev" for row in census), len(census))
    expect("sources", "every census row is in the manifest",
           sum(row["sha256"] in manifest_by_sha for row in census), len(census))
    expect("sources", "manifest Dev sha256 values are unique",
           len(manifest_by_sha), len(manifest))

    # -- reference census -------------------------------------------------
    expect("reference", "reference Dev rows equal Dev parts", len(reference),
           len(dev_parts))
    expect("reference", "reference Dev sha set equals Dev parts",
           set(reference_by_sha) == dev_part_sha, True)
    expect("reference", "reference verdicts are known",
           {row["verdict"] for row in reference} <= {"other",
                                                    "reference-plane-only"},
           True)
    expect("reference", "reference verdicts split the Dev rows",
           sum(1 for row in reference if row["verdict"] == "other")
           + len(reference_negatives), len(reference))

    # -- dispositions -----------------------------------------------------
    expect("dispositions", "dispositions partition the census",
           sum(dispositions.values()), len(census))
    expect("dispositions", "there are six disposition classes",
           len(dispositions), 6)
    expect("dispositions", "the class set is the documented one",
           set(dispositions) == set(DISPOSITION_ORDER), True)
    expect("dispositions", "every row carries a detector-limit line",
           sum(bool(row["detector_does_not_discriminate"]) for row in census),
           len(census))
    expect("dispositions", "each class carries a distinct line",
           len(set(limit_lines.values())), len(DISPOSITION_ORDER))
    expect("dispositions", "the class-to-line mapping is a bijection",
           len(set(limit_lines.items())), len(DISPOSITION_ORDER))
    expect("dispositions", "reference-plane-only is the largest class",
           dispositions.most_common(1)[0][0], "reference-plane-only")

    # -- L1 ---------------------------------------------------------------
    expect("l1", "L1 failures are the non-clean rows", len(l1_failing), 6)
    expect("l1", "L1 status values are known",
           sum(row["l1_status"] not in L1_CLASSES for row in l1_failing), 0)
    expect("l1", "every L1 failure is a stub",
           sum(row["disposition"] == "stub" for row in l1_failing),
           len(l1_failing))
    expect("l1", "every L1 failure is magic_ok=no",
           sum(manifest_by_sha.get(row["sha256"], {}).get("magic_ok") == "no"
               for row in l1_failing), len(l1_failing))
    expect("l1", "census stubs equal manifest magic_ok=no",
           stub_sha == {row["sha256"] for row in magic_no}, True)
    expect("l1", "magic_ok splits the Dev rows",
           len(magic_yes) + len(magic_no), len(manifest))
    expect("l1", "manifest magic_ok=no rows are the six stubs", len(magic_no),
           6)

    # -- L2 ---------------------------------------------------------------
    expect("l2", "L2 status splits the census",
           len(l2_failing)
           + sum(row["l2_status"] != "fail" for row in census), len(census))
    expect("l2", "each L2 failure has exactly one cause",
           sum(bool(row["failed_check"]) != bool(row["error_class"])
               for row in l2_failing), len(l2_failing))
    expect("l2", "causes partition the L2 failures", sum(causes.values()),
           len(l2_failing))
    expect("l2", "store errors are missing plus empty", store_errors, 29)
    expect("l2", "empty-mesh is the dominant cause",
           causes.most_common(1)[0][0], "empty-mesh")
    expect("l2", "every L2 failure is a Dev part",
           sum(manifest_by_sha.get(row["sha256"], {}).get("kind") == "part"
               for row in l2_failing), len(l2_failing))
    expect("l2", "every L2 failure is a census row",
           sum(row["sha256"] in census_by_sha for row in l2_failing),
           len(l2_failing))

    # -- reference join ---------------------------------------------------
    expect("reference_join", "every L2 failure also fails in the reference",
           sum(reference_by_sha.get(row["sha256"], {}).get("l2_status")
               == "fail" for row in l2_failing), len(l2_failing))
    expect("reference_join", "reference verdict rows are L2 failures",
           sum(row["l2_status"] == "fail" for row in reference_negatives),
           len(reference_negatives))
    expect("reference_join", "reference verdict rows are in the census",
           len(in_census), len(reference_negatives))
    expect("reference_join", "joined dispositions partition the join",
           sum(row["disposition"] == "reference-plane-only"
               for row in in_census) + len(in_census_store), len(in_census))
    expect("reference_join", "joined store rows are empty-geometry-store",
           sum(row["error_class"] == "empty-geometry-store"
               for row in in_census_store), len(in_census_store))
    expect("reference_join", "census reference rows carry the verdict",
           sum(row["disposition"] == "reference-plane-only"
               and row["sha256"] in reference_negative_sha for row in census),
           dispositions["reference-plane-only"])
    expect("reference_join", "census store rows inside the reference set",
           sum(row["disposition"] == "store-ausente"
               and row["sha256"] in reference_negative_sha for row in census),
           len(in_census_store))

    # -- documented negatives ---------------------------------------------
    expect("negatives", "reference verdict rows", len(reference_negatives),
           44)
    expect("negatives", "reference and stub negatives are disjoint",
           len(reference_negative_sha & {row["sha256"] for row in stub_l2}), 0)
    expect("negatives", "L2 stubs are kind=not-a-catpart",
           sum(row["kind"] == "not-a-catpart" for row in stub_l2),
           len(stub_l2))
    expect("negatives", "documented negatives are reference plus stub",
           negatives, 48)
    expect("negatives", "joined reference dispositions are 39+5",
           f"{len(in_census) - len(in_census_store)}+{len(in_census_store)}",
           "39+5")

    # -- ceiling ----------------------------------------------------------
    expect("ceiling", "denominator is the Dev parts", denominator, 1381)
    expect("ceiling", "L2 pass is derived from the denominator", passes, 1280)
    expect("ceiling", "ceiling is the denominator minus negatives", ceiling,
           1333)
    expect("ceiling", "remaining is failures minus negatives", remaining, 53)
    expect("ceiling", "pass plus remaining equals the ceiling",
           passes + remaining, ceiling)
    expect("ceiling", "remaining breakdown sums to remaining",
           dispositions["e5-candidate-0xf1"]
           + dispositions["e5-candidate-no-link"]
           + dispositions["no-e5-geometry"]
           + dispositions["store-ausente"] - len(in_census_store), remaining)
    expect("ceiling", "ceiling percent", percent, 96.5)

    # -- the two 0xf1 rows ------------------------------------------------
    expect("f1", "exactly two 0xf1 rows", len(f1_by_file), 2)
    expect("f1", "0xf1 rows have a linked winner body",
           sum(int(row["e5_linked_bodies"]) > 0 for row in f1_by_file.values()),
           len(f1_by_file))
    for name, row in (("Support-Servo", support), ("Bague", bague)):
        surfaces = tally(row["e5_winner_surface_classes"])
        blockers = tally(row["e5_first_blocker"])
        expect("f1", f"{name} faces equal its surface-class total",
               sum(surfaces.values()), int(row["e5_winner_faces"]))
        expect("f1", f"{name} 0xf1 kinds equal its 0xf1 faces",
               sum(tally(row["e5_f1_kinds"]).values()), surfaces["0xf1"])
        expect("f1", f"{name} blockers are edge-pc or surface",
               all(entry.startswith(("edge-pc-", "surface-"))
                   for entry in filter(None, row["e5_first_blocker"].split(";"))),
               True)
        expect("f1", f"{name} surface blocker equals its 0xf1 faces",
               blockers["surface-0xf1"], surfaces["0xf1"])
    seam = dict(entry.split("=") for entry
                in support["f1_kind1_seam_identity"].split(";"))
    expect("f1", "Support-Servo seam match does not exceed its pairs",
           int(seam["match"]) <= int(seam["pairs"]), True)

    # -- internal consistency --------------------------------------------
    expect("internal", "no-e5-geometry rows carry no e5 records",
           sum(row["e5_records"] == "0" for row in census
               if row["disposition"] == "no-e5-geometry"),
           dispositions["no-e5-geometry"])
    expect("internal", "no-link rows carry records but no link",
           sum(row["e5_linked_bodies"] == "0" and int(row["e5_records"]) > 0
               for row in census
               if row["disposition"] == "e5-candidate-no-link"),
           dispositions["e5-candidate-no-link"])
    expect("internal", "reference-plane-only rows have no linked body",
           sum(row["e5_linked_bodies"] == "0" for row in census
               if row["disposition"] == "reference-plane-only"),
           dispositions["reference-plane-only"])
    expect("internal", "stub rows carry no e5 records",
           sum(row["e5_records"] == "0" for row in census
               if row["disposition"] == "stub"), len(stub_sha))
    expect("internal", "store rows carry a store error class",
           sum(row["error_class"] in STORE_CLASSES for row in census
               if row["disposition"] == "store-ausente"),
           dispositions["store-ausente"])

    # -- join against dyn-425's published figures -------------------------
    derived = {
        "census rows": len(census),
        "L2 failures": failures,
        "L1 failures": len(l1_failing),
        "L1/L2 overlap": len(both_failing),
        "manifest Dev rows": len(manifest),
        "manifest Dev parts": denominator,
        "manifest Dev magic_ok=yes": len(magic_yes),
        "manifest Dev magic_ok=no": len(magic_no),
        "L1 Dev clean": f"{len(magic_yes)}/{len(manifest)}",
        "L1 clean excluding stubs":
            f"{len(magic_yes)}/{len(manifest) - len(magic_no)}",
        "L2 Dev pass": passes,
        "L2 Dev parts": f"{passes}/{denominator}",
        "L2 store errors": store_errors,
        "L2 causes": (f"{causes['empty-mesh']}"
                      f"+{causes['missing-geometry-store']}"
                      f"+{causes['empty-geometry-store']}"),
        "reference-plane-only verdict rows": len(reference_negatives),
        "joined reference dispositions":
            f"{len(in_census) - len(in_census_store)}+{len(in_census_store)}",
        "documented negatives": negatives,
        "honest L2 ceiling": f"{ceiling}/{denominator}",
        "honest L2 ceiling numerator": ceiling,
        "honest L2 ceiling percent": percent,
        "remaining open": remaining,
        "dispositions": "+".join(str(dispositions[name])
                                 for name in DISPOSITION_ORDER),
        "Support-Servo winner faces": int(support["e5_winner_faces"]),
        "Support-Servo surface classes": support["e5_winner_surface_classes"],
        "Support-Servo 0xf1 kinds": support["e5_f1_kinds"],
        "Support-Servo kind-1 seam identity": support["f1_kind1_seam_identity"],
        "Support-Servo edge blockers":
            edge_pc_blockers(support["e5_first_blocker"]),
        "Bague winner faces": int(bague["e5_winner_faces"]),
        "Bague surface classes": bague["e5_winner_surface_classes"],
        "Bague 0xf1 kinds": bague["e5_f1_kinds"],
        "Bague edge blockers": edge_pc_blockers(bague["e5_first_blocker"]),
    }
    for label, published in PUBLISHED.items():
        expect("dyn425_join", label, derived[label], published)

    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
        writer.writeheader()
        writer.writerows(recount.checks)

    mismatched = recount.mismatches()
    print(f"checks={len(recount.checks)} "
          f"matches={len(recount.checks) - mismatched} mismatches={mismatched}")
    print(f"ceiling={ceiling}/{denominator} negatives={negatives} "
          f"remaining={remaining} dispositions={dict(dispositions)}")
    return 1 if args.check and mismatched else 0


if __name__ == "__main__":
    raise SystemExit(main())
