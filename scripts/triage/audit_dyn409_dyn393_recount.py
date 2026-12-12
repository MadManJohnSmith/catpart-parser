#!/usr/bin/env python3
"""Recount dyn-393's recount of the dyn-129 L1/L2 ceiling census, from scratch.

The only inputs are three committed CSVs:

- ``docs/evidence/data/dyn-129-census.csv`` -- the 103 Dev failure rows,
- ``docs/evidence/data/reference-plane-only-parts.csv`` -- the reference-plane
  census; only its Dev rows are read,
- ``manifests/corpus-manifest.csv`` -- the Dev denominators.

Every figure is re-derived here from those rows; no aggregate from dyn-393's
note, checks CSV or script is an input. Only once a figure is derived is it
joined, in the ``dyn393_join`` category, against the value dyn-393 published.
The dyn-129, dyn-335, dyn-367, dyn-381 and dyn-393 artifacts are read-only and
none is edited. The held-out v2 split is never opened.

    python scripts/triage/audit_dyn409_dyn393_recount.py
    python scripts/triage/audit_dyn409_dyn393_recount.py --check
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CENSUS = DATA / "dyn-129-census.csv"
REFERENCE = DATA / "reference-plane-only-parts.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = DATA / "dyn-409-dyn393-recount-checks.csv"

# Comparison values published by dyn-393 in
# docs/evidence/2026-12-13-dyn-393-dyn381-recount.md and its checks CSV
# (origin/fleet/dyn-393-dyn381-recount @ eb5a0793). They are never inputs.

CENSUS_COLUMNS = [
    "sha256", "split", "path", "kind", "l1_status", "l2_status",
    "failed_check", "error_class", "disposition", "e5_records",
    "e5_linked_bodies", "e5_winner_faces", "e5_winner_surface_classes",
    "e5_f1_kinds", "f1_kind1_seam_identity", "e5_first_blocker",
    "detector_does_not_discriminate",
]
DISPOSITIONS = (
    "reference-plane-only", "store-ausente", "no-e5-geometry",
    "e5-candidate-no-link", "e5-candidate-0xf1", "stub",
)
STORE_ERRORS = {"missing-geometry-store", "empty-geometry-store"}
L1_VALUES = {"missing-invariant", "crash"}
FIELDS = ("check_id", "category", "description", "expected", "observed",
          "result")

checks: list[dict[str, str]] = []


def check(category: str, description: str, expected: object,
          observed: object) -> None:
    checks.append({
        "check_id": f"D409-{len(checks) + 1:03d}",
        "category": category,
        "description": description,
        "expected": str(expected),
        "observed": str(observed),
        "result": "MATCH" if expected == observed else "MISMATCH",
    })


def load(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def with_counts(text: str) -> dict[str, int]:
    return {name: int(count) for name, count in
            (part.split(":") for part in text.split(";") if part)}


def edge_blockers(blocker: str) -> str:
    return ";".join(part for part in blocker.split(";")
                   if part.startswith("edge-pc-"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="regenerate and fail on any MISMATCH")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    census_header, census = load(CENSUS)
    _, reference_all = load(REFERENCE)
    _, manifest_all = load(MANIFEST)
    reference = [row for row in reference_all if row["split"] == "dev"]
    manifest = [row for row in manifest_all if row["split"] == "dev"]

    census_sha = {row["sha256"]: row for row in census}
    reference_sha = {row["sha256"]: row for row in reference}
    manifest_sha = {row["sha256"]: row for row in manifest}

    # -- independent derivation from the source rows --------------------
    l1_failed = [row for row in census if row["l1_status"] != "clean"]
    l2_failed = [row for row in census if row["l2_status"] == "fail"]
    both_failed = [row for row in census
                   if row["l1_status"] != "clean" and row["l2_status"] == "fail"]

    disposition_counts = Counter(row["disposition"] for row in census)
    cause_counts = Counter(row["failed_check"] or row["error_class"]
                           for row in l2_failed)
    limit_lines = {row["disposition"]: row["detector_does_not_discriminate"]
                   for row in census}

    dev_parts = [row for row in manifest if row["kind"] == "part"]
    magic_yes = [row for row in manifest if row["magic_ok"] == "yes"]
    magic_no = [row for row in manifest if row["magic_ok"] == "no"]
    dev_part_sha = {row["sha256"] for row in dev_parts}

    reference_negative = [row for row in reference
                          if row["verdict"] == "reference-plane-only"]
    negative_sha = {row["sha256"] for row in reference_negative}
    joined = [census_sha[sha] for sha in negative_sha if sha in census_sha]
    joined_store = [row for row in joined
                    if row["disposition"] == "store-ausente"]

    stub_l2 = [row for row in census
               if row["disposition"] == "stub" and row["l2_status"] == "fail"]
    stub_sha = {row["sha256"] for row in census if row["disposition"] == "stub"}

    denominator = len(dev_parts)
    failures = len(l2_failed)
    passes = denominator - failures
    negatives = len(reference_negative) + len(stub_l2)
    ceiling = denominator - negatives
    remaining = failures - negatives
    percent = round(100 * ceiling / denominator, 1)

    f1_rows = {row["path"].rsplit("/", 1)[-1]: row for row in census
               if row["disposition"] == "e5-candidate-0xf1"}
    support = f1_rows["SP02_BETA_Support-Servo-Para.CATPart"]
    bague = f1_rows["SP02_ALPHA_Bague-Vissage-Propu.CATPart"]

    # -- source integrity -----------------------------------------------
    check("sources", "census header", CENSUS_COLUMNS, census_header)
    check("sources", "census sha256 unique", len(census), len(census_sha))
    check("sources", "census sorted by sha256", True,
          [row["sha256"] for row in census] == sorted(census_sha))
    check("sources", "every census row is Dev", len(census),
          sum(1 for row in census if row["split"] == "dev"))
    check("sources", "every census row is in the manifest", len(census),
          sum(1 for row in census if row["sha256"] in manifest_sha))
    check("sources", "manifest Dev sha256 unique", len(manifest),
          len(manifest_sha))

    # -- reference census -----------------------------------------------
    check("reference", "reference Dev rows equal Dev parts", len(dev_parts),
          len(reference))
    check("reference", "reference Dev sha set equals Dev parts", True,
          set(reference_sha) == dev_part_sha)
    check("reference", "reference verdicts are known", True,
          {row["verdict"] for row in reference} <= {"other",
                                                    "reference-plane-only"})

    # -- dispositions ----------------------------------------------------
    check("dispositions", "dispositions partition the census", len(census),
          sum(disposition_counts.values()))
    check("dispositions", "six disposition classes", 6,
          len(disposition_counts))
    check("dispositions", "class set is the documented one", True,
          set(disposition_counts) == set(DISPOSITIONS))
    check("dispositions", "every row carries a detector-limit line",
          len(census),
          sum(1 for row in census if row["detector_does_not_discriminate"]))
    check("dispositions", "one detector-limit line per class", len(DISPOSITIONS),
          len(set(limit_lines.values())))
    check("dispositions", "class maps one-to-one to its line", len(DISPOSITIONS),
          len(set(limit_lines.items())))
    check("dispositions", "reference-plane-only is the largest class",
          "reference-plane-only", disposition_counts.most_common(1)[0][0])

    # -- L1 --------------------------------------------------------------
    check("l1", "L1 failures are the non-clean rows", 6, len(l1_failed))
    check("l1", "L1 status values are known", 0,
          sum(1 for row in l1_failed if row["l1_status"] not in L1_VALUES))
    check("l1", "every L1 failure is a stub", len(l1_failed),
          sum(1 for row in l1_failed if row["disposition"] == "stub"))
    check("l1", "every L1 failure is magic_ok=no", len(l1_failed),
          sum(1 for row in l1_failed
              if manifest_sha.get(row["sha256"], {}).get("magic_ok") == "no"))
    check("l1", "census stubs equal manifest magic_ok=no", True,
          stub_sha == {row["sha256"] for row in magic_no})
    check("l1", "magic_ok splits the Dev rows", len(manifest),
          len(magic_yes) + len(magic_no))
    check("l1", "magic_ok=no rows are the six stubs", 6, len(magic_no))

    # -- L2 --------------------------------------------------------------
    check("l2", "L2 status splits the census", len(census),
          len(l2_failed)
          + sum(1 for row in census if row["l2_status"] != "fail"))
    check("l2", "each L2 failure has exactly one cause", len(l2_failed),
          sum(1 for row in l2_failed
              if bool(row["failed_check"]) != bool(row["error_class"])))
    check("l2", "causes partition the L2 failures", len(l2_failed),
          sum(cause_counts.values()))
    check("l2", "store errors are missing plus empty",
          cause_counts["missing-geometry-store"]
          + cause_counts["empty-geometry-store"], 29)
    check("l2", "empty-mesh is the dominant cause", "empty-mesh",
          cause_counts.most_common(1)[0][0])
    check("l2", "every L2 failure is a Dev part", len(l2_failed),
          sum(1 for row in l2_failed
              if manifest_sha.get(row["sha256"], {}).get("kind") == "part"))
    check("l2", "L2 failures are census rows", len(l2_failed),
          sum(1 for row in l2_failed if row["sha256"] in census_sha))

    # -- reference join --------------------------------------------------
    check("reference_join", "every L2 failure also fails in the reference",
          len(l2_failed),
          sum(1 for row in l2_failed
              if reference_sha.get(row["sha256"], {}).get("l2_status")
              == "fail"))
    check("reference_join", "reference verdict rows are L2 failures",
          len(reference_negative),
          sum(1 for row in reference_negative
              if row["l2_status"] == "fail"))
    check("reference_join", "reference verdict rows are in the census",
          len(reference_negative), len(joined))
    check("reference_join", "joined dispositions partition", len(joined),
          sum(1 for row in joined
              if row["disposition"] == "reference-plane-only")
          + len(joined_store))
    check("reference_join", "joined store rows are empty-geometry-store",
          len(joined_store),
          sum(1 for row in joined_store
              if row["error_class"] == "empty-geometry-store"))
    check("reference_join", "census reference rows carry the verdict",
          disposition_counts["reference-plane-only"],
          sum(1 for row in census
              if row["disposition"] == "reference-plane-only"
              and row["sha256"] in negative_sha))
    check("reference_join", "census store rows inside the reference set",
          len(joined_store),
          sum(1 for row in census
              if row["disposition"] == "store-ausente"
              and row["sha256"] in negative_sha))

    # -- documented negatives --------------------------------------------
    check("negatives", "reference verdict rows", 44, len(reference_negative))
    check("negatives", "reference and stub negatives are disjoint", 0,
          len(negative_sha & {row["sha256"] for row in stub_l2}))
    check("negatives", "L2 stubs are kind=not-a-catpart", len(stub_l2),
          sum(1 for row in stub_l2 if row["kind"] == "not-a-catpart"))
    check("negatives", "documented negatives are reference plus stub", 48,
          negatives)
    check("negatives", "joined reference dispositions are 39+5", "39+5",
          f"{len(joined) - len(joined_store)}+{len(joined_store)}")

    # -- ceiling ---------------------------------------------------------
    check("ceiling", "denominator is the Dev parts", 1381, denominator)
    check("ceiling", "L2 pass is derived from the denominator", 1280, passes)
    check("ceiling", "ceiling is the denominator minus negatives", 1333,
          ceiling)
    check("ceiling", "remaining is failures minus negatives", 53, remaining)
    check("ceiling", "pass plus remaining equals the ceiling", ceiling,
          passes + remaining)
    check("ceiling", "remaining breakdown sums to remaining", remaining,
          disposition_counts["e5-candidate-0xf1"]
          + disposition_counts["e5-candidate-no-link"]
          + disposition_counts["no-e5-geometry"]
          + disposition_counts["store-ausente"] - len(joined_store))
    check("ceiling", "ceiling percent", 96.5, percent)

    # -- 0xf1 rows -------------------------------------------------------
    check("f1", "exactly two 0xf1 rows", 2, len(f1_rows))
    check("f1", "0xf1 rows have a linked winner body", len(f1_rows),
          sum(1 for row in f1_rows.values()
              if int(row["e5_linked_bodies"]) > 0))
    for name, row in (("Support-Servo", support), ("Bague", bague)):
        surface = with_counts(row["e5_winner_surface_classes"])
        blocker = with_counts(row["e5_first_blocker"])
        check("f1", f"{name} faces equal its surface-class total",
              int(row["e5_winner_faces"]), sum(surface.values()))
        check("f1", f"{name} 0xf1 kinds equal its 0xf1 faces",
              surface.get("0xf1", 0), sum(with_counts(row["e5_f1_kinds"]).values()))
        check("f1", f"{name} blockers are edge-pc or surface", True,
              all(part.startswith(("edge-pc-", "surface-"))
                  for part in row["e5_first_blocker"].split(";")))
        check("f1", f"{name} surface blocker equals its 0xf1 faces",
              surface.get("0xf1", 0), blocker.get("surface-0xf1", 0))
    check("f1", "Support-Servo seam identity", "pairs=1;match=1;worst=0",
          support["f1_kind1_seam_identity"])

    # -- internal consistency --------------------------------------------
    check("internal", "no-e5-geometry rows carry no e5 records",
          disposition_counts["no-e5-geometry"],
          sum(1 for row in census
              if row["disposition"] == "no-e5-geometry"
              and row["e5_records"] == "0"))
    check("internal", "no-link rows carry records but no link",
          disposition_counts["e5-candidate-no-link"],
          sum(1 for row in census
              if row["disposition"] == "e5-candidate-no-link"
              and row["e5_linked_bodies"] == "0"
              and int(row["e5_records"]) > 0))
    check("internal", "reference-plane-only rows have no linked body",
          disposition_counts["reference-plane-only"],
          sum(1 for row in census
              if row["disposition"] == "reference-plane-only"
              and row["e5_linked_bodies"] == "0"))
    check("internal", "stub rows carry no e5 records", len(stub_sha),
          sum(1 for row in census
              if row["disposition"] == "stub" and row["e5_records"] == "0"))
    check("internal", "store rows carry a store error class",
          disposition_counts["store-ausente"],
          sum(1 for row in census
              if row["disposition"] == "store-ausente"
              and row["error_class"] in STORE_ERRORS))

    # -- join against dyn-393's published figures ------------------------
    # expected: published by dyn-393 (provenance pinned above);
    # observed: re-derived here from the source rows.
    published = [
        ("census rows", 103, len(census)),
        ("L2 failures", 101, failures),
        ("L1 failures", 6, len(l1_failed)),
        ("L1/L2 overlap", 4, len(both_failed)),
        ("manifest Dev rows", 1751, len(manifest)),
        ("manifest Dev parts", 1381, denominator),
        ("manifest Dev magic_ok=yes", 1745, len(magic_yes)),
        ("manifest Dev magic_ok=no", 6, len(magic_no)),
        ("L1 Dev clean", "1745/1751", f"{len(magic_yes)}/{len(manifest)}"),
        ("L1 clean excluding stubs", "1745/1745",
         f"{len(magic_yes)}/{len(manifest) - len(magic_no)}"),
        ("L2 Dev pass", 1280, passes),
        ("L2 Dev parts", "1280/1381", f"{passes}/{denominator}"),
        ("L2 store errors", 29,
         cause_counts["missing-geometry-store"]
         + cause_counts["empty-geometry-store"]),
        ("L2 causes", "72+19+10",
         f"{cause_counts['empty-mesh']}"
         f"+{cause_counts['missing-geometry-store']}"
         f"+{cause_counts['empty-geometry-store']}"),
        ("reference-plane-only verdict rows", 44, len(reference_negative)),
        ("joined reference dispositions", "39+5",
         f"{len(joined) - len(joined_store)}+{len(joined_store)}"),
        ("documented negatives", 48, negatives),
        ("honest L2 ceiling", "1333/1381", f"{ceiling}/{denominator}"),
        ("honest L2 ceiling numerator", 1333, ceiling),
        ("honest L2 ceiling percent", 96.5, percent),
        ("remaining open", 53, remaining),
        ("dispositions", "39+25+21+10+2+6",
         "+".join(str(disposition_counts[name]) for name in DISPOSITIONS)),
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
        check("dyn393_join", description, expected, observed)

    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(checks)

    mismatches = sum(1 for row in checks if row["result"] == "MISMATCH")
    print(f"checks={len(checks)} matches={len(checks) - mismatches} "
          f"mismatches={mismatches}")
    print(f"ceiling={ceiling}/{denominator} negatives={negatives} "
          f"remaining={remaining} dispositions={dict(disposition_counts)}")
    return 1 if args.check and mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
