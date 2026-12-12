#!/usr/bin/env python3
"""dyn-589: independent recount of dyn-563's recount of dyn-550.

Every figure is re-derived from three committed CSVs and nothing else:

- ``docs/evidence/data/dyn-129-census.csv`` -- the Dev failure rows,
- ``docs/evidence/data/reference-plane-only-parts.csv`` -- the reference-plane
  census the dyn-129 census joins (Dev rows only are read),
- ``manifests/corpus-manifest.csv`` -- the Dev denominators.

No aggregate from dyn-563's note, checks CSV, test or script is an input to
any derivation. Each figure is computed from the source CSVs first and only
then compared, in the ``dyn563_join`` category, with the values dyn-563
published in ``docs/evidence/2026-12-13-dyn-563-dyn550-recount.md`` (read
read-only from ``origin/fleet/dyn-563-dyn550-recount`` while its PR is not
merged). The dyn-129, dyn-550 and dyn-563 artifacts are never edited. Only
the Dev split is read; held-out v2 is never opened.

    python scripts/triage/recount_dyn589_dyn563_from_census_manifest.py
    python scripts/triage/recount_dyn589_dyn563_from_census_manifest.py --check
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
OUT = DATA / "dyn-589-dyn563-recount-checks.csv"

CENSUS_COLUMNS = [
    "sha256", "split", "path", "kind", "l1_status", "l2_status",
    "failed_check", "error_class", "disposition", "e5_records",
    "e5_linked_bodies", "e5_winner_faces", "e5_winner_surface_classes",
    "e5_f1_kinds", "f1_kind1_seam_identity", "e5_first_blocker",
    "detector_does_not_discriminate",
]
REFERENCE_COLUMNS = [
    "sha256", "split", "path", "l2_status", "l2_class", "e5_records", "faces",
    "faces_bounded", "faces_unbounded", "faces_mixed", "faces_unresolved",
    "ab_face_frames", "ab_loop_frames", "fbb_longest_run", "verdict",
]
MANIFEST_COLUMNS = [
    "sha256", "kind", "size_bytes", "split", "reported_version",
    "detected_version", "repo", "path", "local_path", "source_url", "copies",
    "magic_ok",
]
DISPOSITIONS = [
    "reference-plane-only", "store-ausente", "no-e5-geometry",
    "e5-candidate-no-link", "e5-candidate-0xf1", "stub",
]
REMAINING_ORDER = [
    "e5-candidate-0xf1", "e5-candidate-no-link", "no-e5-geometry",
    "store-ausente",
]
STORE_ERRORS = {"missing-geometry-store", "empty-geometry-store"}
CHECK_FIELDS = ["check_id", "category", "description", "expected", "observed",
                "result"]

checks: list[dict[str, str]] = []


def check(category: str, description: str, expected: object,
          observed: object) -> None:
    checks.append({
        "check_id": f"D589-{len(checks) + 1:03d}",
        "category": category,
        "description": description,
        "expected": str(expected),
        "observed": str(observed),
        "result": "MATCH" if expected == observed else "MISMATCH",
    })


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def by_sha(records: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {record["sha256"]: record for record in records}


def parsed_counts(text: str) -> dict[str, int]:
    return {name: int(value) for name, value in
            (part.split(":") for part in text.split(";") if part)}


def total_counts(text: str) -> int:
    return sum(parsed_counts(text).values())


def edge_only(blockers: str) -> str:
    return ";".join(part for part in blockers.split(";")
                   if part.startswith("edge-pc-"))


def derive(census: list[dict[str, str]], reference: list[dict[str, str]],
           manifest: list[dict[str, str]]) -> dict[str, object]:
    """Compute every figure from the source CSVs, before any join."""
    census_sha = by_sha(census)
    reference_sha = by_sha(reference)
    manifest_sha = by_sha(manifest)

    failures = [row for row in census if row["l2_status"] == "fail"]
    non_failures = [row for row in census if row["l2_status"] != "fail"]
    l1_bad = [row for row in census if row["l1_status"] != "clean"]
    both_bad = [row for row in failures if row["l1_status"] != "clean"]

    dispositions = Counter(row["disposition"] for row in census)
    causes = Counter(row["failed_check"] or row["error_class"]
                     for row in failures)
    l1_status = Counter(row["l1_status"] for row in l1_bad)

    magic_yes = [row for row in manifest if row["magic_ok"] == "yes"]
    magic_no = [row for row in manifest if row["magic_ok"] == "no"]
    parts = [row for row in manifest if row["kind"] == "part"]
    passes = len(parts) - len(failures)

    reference_negative = [row for row in reference
                          if row["verdict"] == "reference-plane-only"]
    joined = [row for row in reference_negative
              if row["sha256"] in census_sha]
    joined_store = [row for row in joined
                    if census_sha[row["sha256"]]["disposition"]
                    == "store-ausente"]

    stub_failures = [row for row in failures
                     if row["disposition"] == "stub"]
    negative_shas = ({row["sha256"] for row in reference_negative}
                     | {row["sha256"] for row in stub_failures})
    negatives = len(negative_shas)
    ceiling = len(parts) - negatives
    remaining_rows = [row for row in failures
                      if row["sha256"] not in negative_shas]
    remaining = len(remaining_rows)
    remaining_mix = Counter(row["disposition"] for row in remaining_rows)

    f1_rows = [row for row in census
               if row["disposition"] == "e5-candidate-0xf1"]
    support = next(row for row in f1_rows if "Support-Servo" in row["path"])
    bague = next(row for row in f1_rows if "Bague" in row["path"])
    seam = {name: int(value) for name, value in
            (part.split("=") for part in
             support["f1_kind1_seam_identity"].split(";") if part)}

    return {
        "census": census,
        "census_sha": census_sha,
        "reference_sha": reference_sha,
        "manifest_sha": manifest_sha,
        "failures": failures,
        "non_failures": non_failures,
        "l1_bad": l1_bad,
        "both_bad": both_bad,
        "dispositions": dispositions,
        "causes": causes,
        "l1_status": l1_status,
        "magic_yes": magic_yes,
        "magic_no": magic_no,
        "parts": parts,
        "passes": passes,
        "reference_negative": reference_negative,
        "joined": joined,
        "joined_store": joined_store,
        "stub_failures": stub_failures,
        "negatives": negatives,
        "ceiling": ceiling,
        "remaining": remaining,
        "remaining_mix": remaining_mix,
        "f1_rows": f1_rows,
        "support": support,
        "bague": bague,
        "seam": seam,
    }


def add_source_checks(census_header: list[str], reference_header: list[str],
                      manifest_header: list[str],
                      census: list[dict[str, str]],
                      reference_all: list[dict[str, str]],
                      reference: list[dict[str, str]],
                      manifest_all: list[dict[str, str]],
                      manifest: list[dict[str, str]]) -> None:
    check("sources", "census columns", CENSUS_COLUMNS, census_header)
    check("sources", "reference columns", REFERENCE_COLUMNS, reference_header)
    check("sources", "manifest columns", MANIFEST_COLUMNS, manifest_header)
    check("sources", "census splits", {"dev"},
          {row["split"] for row in census})
    check("sources", "reference splits are known", True,
          {row["split"] for row in reference_all} <= {"dev", "held-out"})
    check("sources", "manifest splits are known", True,
          {row["split"] for row in manifest_all} <= {"dev", "held-out"})
    check("sources", "census sha256 is unique", len(census),
          len(by_sha(census)))
    check("sources", "reference Dev sha256 is unique", len(reference),
          len(by_sha(reference)))
    check("sources", "manifest Dev sha256 is unique", len(manifest),
          len(by_sha(manifest)))
    check("sources", "full manifest sha256 is unique", len(manifest_all),
          len({row["sha256"] for row in manifest_all}))


def add_census_checks(derived: dict[str, object]) -> None:
    census = derived["census"]
    census_sha = derived["census_sha"]
    manifest_sha = derived["manifest_sha"]
    check("census", "census rows sorted by sha256",
          sorted(row["sha256"] for row in census),
          [row["sha256"] for row in census])
    check("census", "every census row is a manifest row", len(census),
          sum(1 for row in census if row["sha256"] in manifest_sha))
    check("census", "census paths match the manifest", len(census),
          sum(1 for row in census
              if manifest_sha[row["sha256"]]["path"] == row["path"]))
    check("census", "census sha256 values are distinct", len(census),
          len(census_sha))


def add_partition_checks(derived: dict[str, object]) -> None:
    census = derived["census"]
    failures = derived["failures"]
    dispositions = derived["dispositions"]
    causes = derived["causes"]
    check("partitions", "dispositions partition the census", len(census),
          sum(dispositions.values()))
    check("partitions", "six disposition classes", 6, len(dispositions))
    check("partitions", "classes are the expected six names", True,
          set(dispositions) == set(DISPOSITIONS))
    check("partitions", "every row carries a detector-limit line",
          len(census),
          sum(1 for row in census
              if row["detector_does_not_discriminate"].strip()))
    lines: dict[str, set[str]] = {}
    for row in census:
        lines.setdefault(row["disposition"], set()).add(
            row["detector_does_not_discriminate"])
    check("partitions", "class to detector line is a bijection", True,
          len(lines) == 6 and all(len(value) == 1 for value in lines.values())
          and len({next(iter(value)) for value in lines.values()}) == 6)
    check("partitions", "each L2 failure has exactly one cause",
          len(failures),
          sum(1 for row in failures
              if bool(row["failed_check"]) != bool(row["error_class"])))
    check("partitions", "causes partition the L2 failures", len(failures),
          sum(causes.values()))
    check("partitions", "dispositions", "39+25+21+10+2+6",
          "+".join(str(dispositions[name]) for name in DISPOSITIONS))
    check("partitions", "reference-plane-only is the largest class",
          "reference-plane-only", dispositions.most_common(1)[0][0])


def add_l1_checks(derived: dict[str, object]) -> None:
    l1_bad = derived["l1_bad"]
    l1_status = derived["l1_status"]
    magic_yes = derived["magic_yes"]
    magic_no = derived["magic_no"]
    manifest = derived["manifest_sha"]
    check("l1", "L1 failures", 6, len(l1_bad))
    check("l1", "L1 statuses", "5+1",
          f"{l1_status['missing-invariant']}+{l1_status['crash']}")
    check("l1", "L1 statuses partition the L1 failures", len(l1_bad),
          sum(l1_status.values()))
    check("l1", "every L1 failure has a stub disposition", len(l1_bad),
          sum(1 for row in l1_bad if row["disposition"] == "stub"))
    check("l1", "every L1 failure is magic_ok=no in the manifest",
          len(l1_bad),
          sum(1 for row in l1_bad
              if manifest[row["sha256"]]["magic_ok"] == "no"))
    check("l1", "census stub set equals manifest magic_ok=no set", True,
          {row["sha256"] for row in l1_bad} ==
          {row["sha256"] for row in magic_no})
    check("l1", "manifest Dev magic_ok splits the Dev rows", len(manifest),
          len(magic_yes) + len(magic_no))
    check("l1", "manifest magic_ok values are known", ["no", "yes"],
          sorted({row["magic_ok"] for row in manifest.values()}))
    check("l1", "L1 Dev clean", "1745/1751",
          f"{len(magic_yes)}/{len(manifest)}")
    check("l1", "L1 clean excluding stubs", "1745/1745",
          f"{len(magic_yes)}/{len(manifest) - len(magic_no)}")


def add_l2_checks(derived: dict[str, object]) -> None:
    census = derived["census"]
    failures = derived["failures"]
    non_failures = derived["non_failures"]
    causes = derived["causes"]
    l1_bad = derived["l1_bad"]
    both_bad = derived["both_bad"]
    manifest = derived["manifest_sha"]
    passes = derived["passes"]
    parts = derived["parts"]
    check("l2", "L2 failures", 101, len(failures))
    check("l2", "L2 fail and non-fail rows cover the census", len(census),
          len(failures) + len(non_failures))
    check("l2", "L2 status values are known", True,
          {row["l2_status"] for row in census} <= {"", "pass", "fail"})
    check("l2", "L2 causes", "72+19+10",
          f"{causes['empty-mesh']}+{causes['missing-geometry-store']}"
          f"+{causes['empty-geometry-store']}")
    check("l2", "store errors are missing plus empty", 29,
          causes["missing-geometry-store"] + causes["empty-geometry-store"])
    check("l2", "empty-mesh dominates the causes", "empty-mesh",
          causes.most_common(1)[0][0])
    check("l2", "every L2 failure is a Dev part", len(failures),
          sum(1 for row in failures
              if manifest[row["sha256"]]["kind"] == "part"))
    check("l2", "L2 non-failures are L1 failures", len(non_failures),
          sum(1 for row in non_failures
              if row["sha256"] in {bad["sha256"] for bad in l1_bad}))
    check("l2", "L1/L2 overlap", 4, len(both_bad))
    check("l2", "L2 Dev pass is parts minus failures", passes,
          len(parts) - len(failures))
    check("l2", "L2 Dev pass", 1280, passes)
    check("l2", "L2 Dev parts", "1280/1381", f"{passes}/{len(parts)}")


def add_reference_checks(derived: dict[str, object]) -> None:
    failures = derived["failures"]
    reference_negative = derived["reference_negative"]
    reference_sha = derived["reference_sha"]
    census_sha = derived["census_sha"]
    joined = derived["joined"]
    joined_store = derived["joined_store"]
    parts = derived["parts"]
    check("reference", "reference Dev sha set equals Dev parts", True,
          set(reference_sha) == {row["sha256"] for row in parts})
    check("reference", "every L2 failure fails in the reference census",
          len(failures),
          sum(1 for row in failures
              if row["sha256"] in reference_sha
              and reference_sha[row["sha256"]]["l2_status"] == "fail"))
    check("reference", "reference-plane-only verdict rows failed L2",
          len(reference_negative),
          sum(1 for row in reference_negative
              if row["l2_status"] == "fail"))
    check("reference", "reference-plane-only rows are in the census",
          len(reference_negative), len(joined))
    check("reference", "joined reference dispositions", "39+5",
          f"{len(joined) - len(joined_store)}+{len(joined_store)}")
    check("reference", "joined reference rows split census plus store",
          len(joined),
          sum(1 for row in joined
              if census_sha[row["sha256"]]["disposition"]
              in {"reference-plane-only", "store-ausente"}))
    check("reference", "joined store rows are empty-geometry-store",
          len(joined_store),
          sum(1 for row in joined_store
              if census_sha[row["sha256"]]["error_class"]
              == "empty-geometry-store"))
    check("reference", "census reference-plane-only rows carry the verdict",
          39,
          sum(1 for row in census_sha.values()
              if row["disposition"] == "reference-plane-only"
              and row["sha256"] in reference_sha
              and reference_sha[row["sha256"]]["verdict"]
              == "reference-plane-only"))
    check("reference", "census store rows inside the reference set", 5,
          sum(1 for row in census_sha.values()
              if row["disposition"] == "store-ausente"
              and row["sha256"] in {neg["sha256"]
                                    for neg in reference_negative}))


def add_ceiling_checks(derived: dict[str, object]) -> None:
    reference_negative = derived["reference_negative"]
    stub_failures = derived["stub_failures"]
    negatives = derived["negatives"]
    ceiling = derived["ceiling"]
    remaining = derived["remaining"]
    remaining_mix = derived["remaining_mix"]
    passes = derived["passes"]
    parts = derived["parts"]
    check("ceiling", "documented negatives are reference plus stubs",
          negatives, len(reference_negative) + len(stub_failures))
    check("ceiling", "reference and stub negatives are disjoint", 0,
          len({row["sha256"] for row in reference_negative}
              & {row["sha256"] for row in stub_failures}))
    check("ceiling", "L2 stubs are kind=not-a-catpart", len(stub_failures),
          sum(1 for row in stub_failures if row["kind"] == "not-a-catpart"))
    check("ceiling", "ceiling numerator is parts minus negatives", 1333,
          ceiling)
    check("ceiling", "remaining is failures minus negatives", 53, remaining)
    check("ceiling", "pass plus remaining equals the ceiling", ceiling,
          passes + remaining)
    check("ceiling", "remaining breakdown sums to remaining", remaining,
          sum(remaining_mix.values()))
    check("ceiling", "remaining non-reference breakdown", "2+10+21+20",
          "+".join(str(remaining_mix[name]) for name in REMAINING_ORDER))
    check("ceiling", "percent is the rounded ceiling share", 96.5,
          round(ceiling / len(parts) * 100, 1))
    check("ceiling", "honest L2 ceiling", "1333/1381",
          f"{ceiling}/{len(parts)}")


def add_f1_checks(derived: dict[str, object]) -> None:
    f1_rows = derived["f1_rows"]
    support = derived["support"]
    bague = derived["bague"]
    seam = derived["seam"]
    check("f1", "exactly two 0xf1 rows", 2, len(f1_rows))
    check("f1", "0xf1 rows have a linked winner body", len(f1_rows),
          sum(1 for row in f1_rows if int(row["e5_linked_bodies"]) > 0))
    check("f1", "0xf1 rows are empty-mesh L2 failures", len(f1_rows),
          sum(1 for row in f1_rows
              if row["failed_check"] == "empty-mesh"
              and row["l2_status"] == "fail"))
    check("f1", "Support-Servo faces equal its surface-class total",
          int(support["e5_winner_faces"]),
          total_counts(support["e5_winner_surface_classes"]))
    check("f1", "Support-Servo 0xf1 kinds equal its 0xf1 faces",
          parsed_counts(support["e5_winner_surface_classes"])["0xf1"],
          total_counts(support["e5_f1_kinds"]))
    check("f1", "Bague faces equal its surface-class total",
          int(bague["e5_winner_faces"]),
          total_counts(bague["e5_winner_surface_classes"]))
    check("f1", "Bague 0xf1 kinds equal its 0xf1 faces",
          parsed_counts(bague["e5_winner_surface_classes"])["0xf1"],
          total_counts(bague["e5_f1_kinds"]))
    check("f1", "Support-Servo seam identity is consistent", True,
          seam["match"] <= seam["pairs"] and seam["worst"] <= seam["pairs"])
    check("f1", "Support-Servo blockers are edge-pc or surface", True,
          all(part.startswith(("edge-pc-", "surface-"))
              for part in support["e5_first_blocker"].split(";") if part))
    check("f1", "Support-Servo surface blocker equals its 0xf1 faces",
          parsed_counts(support["e5_winner_surface_classes"])["0xf1"],
          parsed_counts(support["e5_first_blocker"]).get("surface-0xf1", 0))
    check("f1", "Bague blockers are edge-pc or surface", True,
          all(part.startswith(("edge-pc-", "surface-"))
              for part in bague["e5_first_blocker"].split(";") if part))
    check("f1", "Bague surface blocker equals its 0xf1 faces",
          parsed_counts(bague["e5_winner_surface_classes"])["0xf1"],
          parsed_counts(bague["e5_first_blocker"]).get("surface-0xf1", 0))


def add_internal_checks(derived: dict[str, object]) -> None:
    census = derived["census"]
    dispositions = derived["dispositions"]
    check("internal", "no-e5-geometry rows have no e5 records",
          dispositions["no-e5-geometry"],
          sum(1 for row in census
              if row["disposition"] == "no-e5-geometry"
              and row["e5_records"] == "0"))
    check("internal", "no-link rows carry records but no link",
          dispositions["e5-candidate-no-link"],
          sum(1 for row in census
              if row["disposition"] == "e5-candidate-no-link"
              and row["e5_linked_bodies"] == "0"
              and int(row["e5_records"]) > 0))
    check("internal", "reference-plane-only rows have no linked body",
          dispositions["reference-plane-only"],
          sum(1 for row in census
              if row["disposition"] == "reference-plane-only"
              and row["e5_linked_bodies"] == "0"))
    check("internal", "stub rows carry no e5 records",
          dispositions["stub"],
          sum(1 for row in census if row["disposition"] == "stub"
              and row["e5_records"] == "0"))
    check("internal", "store rows carry a store error class",
          dispositions["store-ausente"],
          sum(1 for row in census
              if row["disposition"] == "store-ausente"
              and row["error_class"] in STORE_ERRORS))


def add_join_checks(derived: dict[str, object]) -> None:
    """expected: published by dyn-563; observed: re-derived from the CSVs."""
    support = derived["support"]
    bague = derived["bague"]
    remaining_mix = derived["remaining_mix"]
    dispositions = derived["dispositions"]
    causes = derived["causes"]
    published = [
        ("census rows", 103, len(derived["census"])),
        ("L2 failures", 101, len(derived["failures"])),
        ("L1 failures", 6, len(derived["l1_bad"])),
        ("L1 statuses", "5+1",
         f"{derived['l1_status']['missing-invariant']}+"
         f"{derived['l1_status']['crash']}"),
        ("L1/L2 overlap", 4, len(derived["both_bad"])),
        ("L1 Dev clean", "1745/1751",
         f"{len(derived['magic_yes'])}/{len(derived['manifest_sha'])}"),
        ("L1 clean excluding stubs", "1745/1745",
         f"{len(derived['magic_yes'])}/"
         f"{len(derived['manifest_sha']) - len(derived['magic_no'])}"),
        ("L2 Dev pass", 1280, derived["passes"]),
        ("L2 Dev parts", "1280/1381",
         f"{derived['passes']}/{len(derived['parts'])}"),
        ("L2 store errors", 29,
         causes["missing-geometry-store"] + causes["empty-geometry-store"]),
        ("L2 causes", "72+19+10",
         f"{causes['empty-mesh']}+{causes['missing-geometry-store']}"
         f"+{causes['empty-geometry-store']}"),
        ("reference-plane-only verdict rows", 44,
         len(derived["reference_negative"])),
        ("joined reference dispositions", "39+5",
         f"{len(derived['joined']) - len(derived['joined_store'])}"
         f"+{len(derived['joined_store'])}"),
        ("documented negatives", 48, derived["negatives"]),
        ("honest L2 ceiling", "1333/1381",
         f"{derived['ceiling']}/{len(derived['parts'])}"),
        ("honest L2 ceiling numerator", 1333, derived["ceiling"]),
        ("honest L2 ceiling percent", 96.5,
         round(derived["ceiling"] / len(derived["parts"]) * 100, 1)),
        ("remaining open", 53, derived["remaining"]),
        ("remaining non-reference breakdown", "2+10+21+20",
         "+".join(str(remaining_mix[name]) for name in REMAINING_ORDER)),
        ("dispositions", "39+25+21+10+2+6",
         "+".join(str(dispositions[name]) for name in DISPOSITIONS)),
        ("Support-Servo winner faces", 45, int(support["e5_winner_faces"])),
        ("Support-Servo surface classes", "0xc8:16;0xc9:18;0xf1:11",
         support["e5_winner_surface_classes"]),
        ("Support-Servo 0xf1 kinds", "1:6;2:3;3:2",
         support["e5_f1_kinds"]),
        ("Support-Servo kind-1 seam identity", "pairs=1;match=1;worst=0",
         support["f1_kind1_seam_identity"]),
        ("Support-Servo edge blockers",
         "edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2",
         edge_only(support["e5_first_blocker"])),
        ("Bague winner faces", 17, int(bague["e5_winner_faces"])),
        ("Bague surface classes", "0xc8:3;0xc9:10;0xf1:4",
         bague["e5_winner_surface_classes"]),
        ("Bague 0xf1 kinds", "2:4", bague["e5_f1_kinds"]),
        ("Bague edge blockers", "edge-pc-0x96:2;edge-pc-0x97:2",
         edge_only(bague["e5_first_blocker"])),
    ]
    for description, expected, observed in published:
        check("dyn563_join", description, expected, observed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="regenerate and fail on any MISMATCH")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    census_header, census = read_rows(CENSUS)
    reference_header, reference_all = read_rows(REFERENCE)
    manifest_header, manifest_all = read_rows(MANIFEST)
    reference = [row for row in reference_all if row["split"] == "dev"]
    manifest = [row for row in manifest_all if row["split"] == "dev"]

    add_source_checks(census_header, reference_header, manifest_header,
                      census, reference_all, reference,
                      manifest_all, manifest)
    derived = derive(census, reference, manifest)
    add_census_checks(derived)
    add_partition_checks(derived)
    add_l1_checks(derived)
    add_l2_checks(derived)
    add_reference_checks(derived)
    add_ceiling_checks(derived)
    add_f1_checks(derived)
    add_internal_checks(derived)
    add_join_checks(derived)

    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
        writer.writeheader()
        writer.writerows(checks)

    mismatches = [row for row in checks if row["result"] != "MATCH"]
    print(f"{len(checks)} checks, {len(mismatches)} mismatches -> {args.out}")
    for row in mismatches:
        print(f"  {row['check_id']} {row['description']}: "
              f"expected {row['expected']}, observed {row['observed']}")
    return 1 if args.check and mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
