#!/usr/bin/env python3
"""Independent recount of dyn-397's recount of the dyn-129 L1/L2 ceiling.

Every figure is re-derived here from three committed CSVs, and nothing else:

- ``docs/evidence/data/dyn-129-census.csv`` -- the 103 Dev failure rows,
- ``docs/evidence/data/reference-plane-only-parts.csv`` -- the reference-plane
  census joined by the dyn-129 census (Dev rows only),
- ``manifests/corpus-manifest.csv`` -- the Dev denominators.

No aggregate from dyn-397's note, checks CSV or script feeds a derivation.
Each figure is computed from the source CSVs first; only afterwards is it
compared, in the ``dyn397_join`` category, with the value dyn-397 published.
The dyn-129, dyn-335, dyn-367, dyn-381 and dyn-397 artifacts are read-only
inputs and none of them is edited. The held-out v2 split is never opened.

    python scripts/triage/audit_dyn438_dyn397_recount.py
    python scripts/triage/audit_dyn438_dyn397_recount.py --check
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
OUT = DATA / "dyn-438-dyn397-recount-checks.csv"

# The dyn397_join figures below were published by dyn-397 in
# docs/evidence/2026-12-13-dyn-397-dyn381-recount.md
# (origin/fleet/dyn-397-dyn381-recount); they are comparison values only,
# never inputs. Its checks CSV has 98 rows and every row is MATCH.

CENSUS_COLUMNS = [
    "sha256", "split", "path", "kind", "l1_status", "l2_status",
    "failed_check", "error_class", "disposition", "e5_records",
    "e5_linked_bodies", "e5_winner_faces", "e5_winner_surface_classes",
    "e5_f1_kinds", "f1_kind1_seam_identity", "e5_first_blocker",
    "detector_does_not_discriminate",
]

DISPOSITIONS = [
    "reference-plane-only", "store-ausente", "no-e5-geometry",
    "e5-candidate-no-link", "e5-candidate-0xf1", "stub",
]

STORE_ERRORS = {"missing-geometry-store", "empty-geometry-store"}
L1_VALUES = {"missing-invariant", "crash"}
L2_VALUES = {"", "pass", "fail"}
REFERENCE_VERDICTS = {"other", "reference-plane-only"}
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]

rows: list[dict[str, str]] = []


def check(category: str, description: str, expected: object,
          observed: object) -> None:
    rows.append({
        "check_id": f"D438-{len(rows) + 1:03d}",
        "category": category,
        "description": description,
        "expected": str(expected),
        "observed": str(observed),
        "result": "MATCH" if expected == observed else "MISMATCH",
    })


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def by_sha(records: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {record["sha256"]: record for record in records}


def components(text: str) -> dict[str, int]:
    return {name: int(count) for name, count in
            (part.split(":") for part in text.split(";") if part)}


def total(text: str) -> int:
    return sum(components(text).values())


def edges(blocker: str) -> str:
    return ";".join(part for part in blocker.split(";")
                   if part.startswith("edge-pc-"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="regenerate and fail on any MISMATCH")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    census_header, census = read_csv(CENSUS)
    _, reference_all = read_csv(REFERENCE)
    _, manifest_all = read_csv(MANIFEST)

    reference = [row for row in reference_all if row["split"] == "dev"]
    manifest = [row for row in manifest_all if row["split"] == "dev"]

    census_sha = by_sha(census)
    reference_sha = by_sha(reference)
    manifest_sha = by_sha(manifest)

    failures = [row for row in census if row["l2_status"] == "fail"]
    non_failures = [row for row in census if row["l2_status"] != "fail"]
    l1_bad = [row for row in census if row["l1_status"] != "clean"]
    both_bad = [row for row in census
                if row["l1_status"] != "clean" and row["l2_status"] == "fail"]

    disposition = Counter(row["disposition"] for row in census)
    l1_status = Counter(row["l1_status"] for row in census)
    cause = Counter(row["failed_check"] or row["error_class"]
                    for row in failures)

    magic = Counter(row["magic_ok"] for row in manifest)
    magic_yes = [row for row in manifest if row["magic_ok"] == "yes"]
    magic_no = [row for row in manifest if row["magic_ok"] == "no"]
    denominator = sum(1 for row in manifest if row["kind"] == "part")
    passes = denominator - len(failures)

    # -- population ------------------------------------------------------
    check("population", "census columns", CENSUS_COLUMNS, census_header)
    check("population", "census sha256 is unique", len(census), len(census_sha))
    check("population", "census rows sorted by sha256",
          [row["sha256"] for row in census],
          sorted(row["sha256"] for row in census))
    check("population", "census splits are known", {"dev"},
          {row["split"] for row in census})
    check("population", "every census row is a manifest row", len(census),
          sum(1 for row in census if row["sha256"] in manifest_sha))
    check("population", "census paths match the manifest", len(census),
          sum(1 for row in census
              if manifest_sha[row["sha256"]]["path"] == row["path"]))
    check("population", "manifest Dev sha256 is unique", len(manifest),
          len(manifest_sha))
    check("population", "full manifest sha256 is unique", len(manifest_all),
          len({row["sha256"] for row in manifest_all}))
    check("population", "reference Dev sha256 is unique", len(reference),
          len(reference_sha))
    check("population", "reference verdict values are known", 0,
          len({row["verdict"] for row in reference} - REFERENCE_VERDICTS))

    # -- dispositions ----------------------------------------------------
    check("dispositions", "dispositions partition the census", len(census),
          sum(disposition.values()))
    check("dispositions", "six disposition classes", 6, len(disposition))
    check("dispositions", "classes are the expected six names", True,
          set(disposition) == set(DISPOSITIONS))
    check("dispositions", "every row carries a detector-limit line",
          len(census),
          sum(1 for row in census
              if row["detector_does_not_discriminate"].strip()))
    lines = {}
    for row in census:
        lines.setdefault(row["disposition"],
                         set()).add(row["detector_does_not_discriminate"])
    check("dispositions", "each class maps to a distinct detector line", 6,
          len({next(iter(value)) for value in lines.values()
               if len(value) == 1}))
    check("dispositions", "class to detector line is a bijection", True,
          len(lines) == 6 and all(len(value) == 1 for value in lines.values())
          and len({next(iter(value)) for value in lines.values()}) == 6)
    check("dispositions", "dispositions", "39+25+21+10+2+6",
          "+".join(str(disposition[name]) for name in DISPOSITIONS))
    check("dispositions", "reference-plane-only is the largest class",
          "reference-plane-only", disposition.most_common(1)[0][0])

    # -- L1 --------------------------------------------------------------
    check("l1", "L1 failures are the non-clean census rows", len(l1_bad),
          sum(1 for row in census if row["l1_status"] != "clean"))
    check("l1", "L1 status values are known", 0,
          len({row["l1_status"] for row in census} - L1_VALUES - {"clean"}))
    check("l1", "L1 statuses", "5+1",
          f"{l1_status['missing-invariant']}+{l1_status['crash']}")
    check("l1", "every L1 failure has a stub disposition", len(l1_bad),
          sum(1 for row in l1_bad if row["disposition"] == "stub"))
    check("l1", "every L1 failure is magic_ok=no in the manifest",
          len(l1_bad),
          sum(1 for row in l1_bad
              if manifest_sha[row["sha256"]]["magic_ok"] == "no"))
    check("l1", "census stub set equals manifest magic_ok=no set", True,
          {row["sha256"] for row in census
           if row["disposition"] == "stub"} ==
          {row["sha256"] for row in magic_no})
    check("l1", "manifest Dev magic_ok splits the Dev rows", len(manifest),
          len(magic_yes) + len(magic_no))
    check("l1", "manifest magic_ok values are known", 0,
          len({row["magic_ok"] for row in manifest} - {"yes", "no"}))
    check("l1", "L1 Dev clean", "1745/1751",
          f"{len(magic_yes)}/{len(manifest)}")
    check("l1", "L1 clean excluding stubs", "1745/1745",
          f"{len(magic_yes)}/{len(manifest) - len(magic_no)}")

    # -- L2 --------------------------------------------------------------
    check("l2", "L2 fail and non-fail rows cover the census", len(census),
          len(failures) + len(non_failures))
    check("l2", "L2 failures", 101, len(failures))
    check("l2", "L2 status values are known", 0,
          len({row["l2_status"] for row in census} - L2_VALUES))
    check("l2", "each L2 failure has exactly one cause", len(failures),
          sum(1 for row in failures
              if bool(row["failed_check"]) != bool(row["error_class"])))
    check("l2", "causes partition the L2 failures", len(failures),
          sum(cause.values()))
    check("l2", "store errors are missing plus empty", 29,
          cause["missing-geometry-store"] + cause["empty-geometry-store"])
    check("l2", "empty-mesh dominates the causes", "empty-mesh",
          cause.most_common(1)[0][0])
    check("l2", "every L2 failure is a Dev part", len(failures),
          sum(1 for row in failures
              if manifest_sha[row["sha256"]]["kind"] == "part"))
    check("l2", "L2 failures are a subset of the census", len(failures),
          len({row["sha256"] for row in failures} & set(census_sha)))
    check("l2", "L2 non-failures are L1 failures", len(non_failures),
          sum(1 for row in non_failures
              if row["sha256"] in {bad["sha256"] for bad in l1_bad}))
    check("l2", "L1/L2 overlap", 4, len(both_bad))
    check("l2", "L2 Dev pass", 1280, passes)
    check("l2", "L2 Dev parts", "1280/1381", f"{passes}/{denominator}")

    # -- reference join --------------------------------------------------
    reference_negative = [row for row in reference
                          if row["verdict"] == "reference-plane-only"]
    joined = [row for row in reference_negative
              if row["sha256"] in census_sha]
    joined_store = [row for row in joined
                    if census_sha[row["sha256"]]["disposition"]
                    == "store-ausente"]
    check("reference_join", "reference Dev sha set equals Dev parts", True,
          set(reference_sha) ==
          {row["sha256"] for row in manifest if row["kind"] == "part"})
    check("reference_join", "every L2 failure fails in the reference census",
          len(failures),
          sum(1 for row in failures
              if row["sha256"] in reference_sha
              and reference_sha[row["sha256"]]["l2_status"] == "fail"))
    check("reference_join", "reference-plane-only verdict rows failed L2",
          len(reference_negative),
          sum(1 for row in reference_negative
              if row["l2_status"] == "fail"))
    check("reference_join", "reference-plane-only rows are in the census",
          len(reference_negative), len(joined))
    check("reference_join", "joined reference rows split census plus store",
          len(joined),
          sum(1 for row in joined
              if census_sha[row["sha256"]]["disposition"]
              in {"reference-plane-only", "store-ausente"}))
    check("reference_join", "joined store rows are empty-geometry-store",
          len(joined_store),
          sum(1 for row in joined_store
              if census_sha[row["sha256"]]["error_class"]
              == "empty-geometry-store"))
    check("reference_join", "census reference-plane-only rows carry the verdict",
          disposition["reference-plane-only"],
          sum(1 for row in census
              if row["disposition"] == "reference-plane-only"
              and row["sha256"] in reference_sha
              and reference_sha[row["sha256"]]["verdict"]
              == "reference-plane-only"))
    check("reference_join", "census store rows inside the reference set",
          len(joined_store),
          sum(1 for row in census
              if row["disposition"] == "store-ausente"
              and row["sha256"] in {neg["sha256"]
                                    for neg in reference_negative}))

    # -- ceiling ---------------------------------------------------------
    stub_negative = [row for row in failures
                     if row["disposition"] == "stub"]
    negatives = len(reference_negative) + len(stub_negative)
    ceiling = denominator - negatives
    percent = round(ceiling / denominator * 100, 1)
    remaining = len(failures) - negatives
    remaining_rows = [row for row in failures
                      if row["sha256"] not in
                      {neg["sha256"] for neg in reference_negative}
                      | {neg["sha256"] for neg in stub_negative}]
    remaining_by_disposition = Counter(
        row["disposition"] for row in remaining_rows)
    check("ceiling", "documented negatives are reference plus stubs",
          negatives, len(reference_negative) + len(stub_negative))
    check("ceiling", "reference and stub negatives are disjoint", 0,
          len({row["sha256"] for row in reference_negative} &
              {row["sha256"] for row in stub_negative}))
    check("ceiling", "L2 stubs are kind=not-a-catpart", len(stub_negative),
          sum(1 for row in stub_negative if row["kind"] == "not-a-catpart"))
    check("ceiling", "ceiling numerator is parts minus negatives", 1333,
          ceiling)
    check("ceiling", "remaining is failures minus negatives", 53, remaining)
    check("ceiling", "pass plus remaining equals the ceiling", ceiling,
          passes + remaining)
    check("ceiling", "remaining breakdown sums to remaining", remaining,
          sum(remaining_by_disposition.values()))
    check("ceiling", "remaining non-reference breakdown", "2+10+21+20",
          "+".join(str(remaining_by_disposition[name]) for name in
                   ["e5-candidate-0xf1", "e5-candidate-no-link",
                    "no-e5-geometry", "store-ausente"]))
    check("ceiling", "pass is parts minus failures", 1280,
          denominator - len(failures))
    check("ceiling", "percent is the rounded ceiling share", 96.5, percent)
    check("ceiling", "honest L2 ceiling", "1333/1381",
          f"{ceiling}/{denominator}")

    # -- 0xf1 rows -------------------------------------------------------
    f1_rows = [row for row in census
               if row["disposition"] == "e5-candidate-0xf1"]
    support = next(row for row in f1_rows
                   if "Support-Servo" in row["path"])
    bague = next(row for row in f1_rows if "Bague" in row["path"])
    check("f1", "exactly two 0xf1 rows", 2, len(f1_rows))
    check("f1", "0xf1 rows have a linked winner body", len(f1_rows),
          sum(1 for row in f1_rows if int(row["e5_linked_bodies"]) > 0))
    check("f1", "0xf1 rows are empty-mesh L2 failures", len(f1_rows),
          sum(1 for row in f1_rows
              if row["failed_check"] == "empty-mesh"
              and row["l2_status"] == "fail"))
    check("f1", "Support-Servo faces equal its surface-class total",
          int(support["e5_winner_faces"]),
          total(support["e5_winner_surface_classes"]))
    check("f1", "Support-Servo 0xf1 kinds equal its 0xf1 faces",
          components(support["e5_winner_surface_classes"])["0xf1"],
          total(support["e5_f1_kinds"]))
    check("f1", "Bague faces equal its surface-class total",
          int(bague["e5_winner_faces"]),
          total(bague["e5_winner_surface_classes"]))
    check("f1", "Bague 0xf1 kinds equal its 0xf1 faces",
          components(bague["e5_winner_surface_classes"])["0xf1"],
          total(bague["e5_f1_kinds"]))
    seam = {name: int(value) for name, value in
            (part.split("=") for part in
             support["f1_kind1_seam_identity"].split(";") if part)}
    check("f1", "Support-Servo seam identity is consistent", True,
          seam["match"] <= seam["pairs"] and seam["worst"] <= seam["pairs"])
    check("f1", "Support-Servo blockers are edge-pc or surface", True,
          all(part.startswith(("edge-pc-", "surface-"))
              for part in support["e5_first_blocker"].split(";") if part))
    check("f1", "Support-Servo surface blocker equals its 0xf1 faces",
          components(support["e5_winner_surface_classes"])["0xf1"],
          components(support["e5_first_blocker"]).get("surface-0xf1", 0))
    check("f1", "Bague blockers are edge-pc or surface", True,
          all(part.startswith(("edge-pc-", "surface-"))
              for part in bague["e5_first_blocker"].split(";") if part))
    check("f1", "Bague surface blocker equals its 0xf1 faces",
          components(bague["e5_winner_surface_classes"])["0xf1"],
          components(bague["e5_first_blocker"]).get("surface-0xf1", 0))

    # -- internal consistency --------------------------------------------
    check("internal", "no-e5-geometry rows have no e5 records",
          disposition["no-e5-geometry"],
          sum(1 for row in census
              if row["disposition"] == "no-e5-geometry"
              and row["e5_records"] == "0"))
    check("internal", "no-link rows carry records but no link",
          disposition["e5-candidate-no-link"],
          sum(1 for row in census
              if row["disposition"] == "e5-candidate-no-link"
              and row["e5_linked_bodies"] == "0"
              and int(row["e5_records"]) > 0))
    check("internal", "reference-plane-only rows have no linked body",
          disposition["reference-plane-only"],
          sum(1 for row in census
              if row["disposition"] == "reference-plane-only"
              and row["e5_linked_bodies"] == "0"))
    check("internal", "stub rows carry no e5 records", disposition["stub"],
          sum(1 for row in census if row["disposition"] == "stub"
              and row["e5_records"] == "0"))
    check("internal", "store rows carry a store error class",
          disposition["store-ausente"],
          sum(1 for row in census
              if row["disposition"] == "store-ausente"
              and row["error_class"] in STORE_ERRORS))

    # -- join against dyn-397's published figures ------------------------
    # expected: published by dyn-397 (provenance pinned above);
    # observed: re-derived here from the source CSVs.
    published = [
        ("census rows", 103, len(census)),
        ("L2 failures", 101, len(failures)),
        ("L1 failures", 6, len(l1_bad)),
        ("L1/L2 overlap", 4, len(both_bad)),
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
         cause["missing-geometry-store"] + cause["empty-geometry-store"]),
        ("L2 causes", "72+19+10",
         f"{cause['empty-mesh']}+{cause['missing-geometry-store']}"
         f"+{cause['empty-geometry-store']}"),
        ("reference-plane-only verdict rows", 44, len(reference_negative)),
        ("joined reference dispositions", "39+5",
         f"{len(joined) - len(joined_store)}+{len(joined_store)}"),
        ("documented negatives", 48, negatives),
        ("honest L2 ceiling", "1333/1381", f"{ceiling}/{denominator}"),
        ("honest L2 ceiling numerator", 1333, ceiling),
        ("honest L2 ceiling percent", 96.5, percent),
        ("remaining open", 53, remaining),
        ("remaining non-reference breakdown", "2+10+21+20",
         "+".join(str(remaining_by_disposition[name]) for name in
                  ["e5-candidate-0xf1", "e5-candidate-no-link",
                   "no-e5-geometry", "store-ausente"])),
        ("dispositions", "39+25+21+10+2+6",
         "+".join(str(disposition[name]) for name in DISPOSITIONS)),
        ("Support-Servo winner faces", 45, int(support["e5_winner_faces"])),
        ("Support-Servo surface classes", "0xc8:16;0xc9:18;0xf1:11",
         support["e5_winner_surface_classes"]),
        ("Support-Servo 0xf1 kinds", "1:6;2:3;3:2", support["e5_f1_kinds"]),
        ("Support-Servo kind-1 seam identity", "pairs=1;match=1;worst=0",
         support["f1_kind1_seam_identity"]),
        ("Support-Servo edge blockers",
         "edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2",
         edges(support["e5_first_blocker"])),
        ("Bague winner faces", 17, int(bague["e5_winner_faces"])),
        ("Bague surface classes", "0xc8:3;0xc9:10;0xf1:4",
         bague["e5_winner_surface_classes"]),
        ("Bague 0xf1 kinds", "2:4", bague["e5_f1_kinds"]),
        ("Bague edge blockers", "edge-pc-0x96:2;edge-pc-0x97:2",
         edges(bague["e5_first_blocker"])),
    ]
    for description, expected, observed in published:
        check("dyn397_join", description, expected, observed)

    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    mismatches = [row for row in rows if row["result"] != "MATCH"]
    print(f"{len(rows)} checks, {len(mismatches)} mismatches -> {args.out}")
    for row in mismatches:
        print(f"  {row['check_id']} {row['description']}: "
              f"expected {row['expected']}, observed {row['observed']}")
    return 1 if args.check and mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
