#!/usr/bin/env python3
"""dyn-698: independent recount of dyn-683's recount of dyn-654.

The three committed source CSVs are the only inputs to every derivation:

- ``docs/evidence/data/dyn-129-census.csv`` -- the Dev failure rows,
- ``docs/evidence/data/reference-plane-only-parts.csv`` -- the
  reference-plane census joined by dyn-129 (Dev rows only),
- ``manifests/corpus-manifest.csv`` -- the Dev denominators.

dyn-683's published observations are transcribed in ``TARGETS`` and used
only as the join target of the final comparison, one row per check. No
aggregate from its note, checks CSV, test or script feeds a derivation.
The dyn-129, dyn-654 and dyn-683 artifacts are never edited, and only the
Dev split is read: held-out v2 is never opened.

    python scripts/triage/recount_dyn698_dyn683_from_census_manifest.py
    python scripts/triage/recount_dyn698_dyn683_from_census_manifest.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CENSUS = DATA / "dyn-129-census.csv"
REFERENCE = DATA / "reference-plane-only-parts.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = DATA / "dyn-698-dyn683-recount-checks.csv"

DISPOSITIONS = [
    "reference-plane-only", "store-ausente", "no-e5-geometry",
    "e5-candidate-no-link", "e5-candidate-0xf1", "stub",
]
REMAINING_ORDER = [
    "e5-candidate-0xf1", "e5-candidate-no-link", "no-e5-geometry",
    "store-ausente",
]
STORE_ERRORS = {"missing-geometry-store", "empty-geometry-store"}

# (check_id, category, description, dyn-683 observation), transcribed from
# dyn-683's checks CSV ``recomputed`` column (all 109 rows MATCH there).
# Join target only: no derivation reads this table.
TARGETS: list[tuple[str, str, str, str]] = [
    ('D610-001', 'sources', 'census columns', "['sha256', 'split', 'path', 'kind', 'l1_status', 'l2_status', 'failed_check', 'error_class', 'disposition', 'e5_records', 'e5_linked_bodies', 'e5_winner_faces', 'e5_winner_surface_classes', 'e5_f1_kinds', 'f1_kind1_seam_identity', 'e5_first_blocker', 'detector_does_not_discriminate']"),
    ('D610-002', 'sources', 'reference columns', "['sha256', 'split', 'path', 'l2_status', 'l2_class', 'e5_records', 'faces', 'faces_bounded', 'faces_unbounded', 'faces_mixed', 'faces_unresolved', 'ab_face_frames', 'ab_loop_frames', 'fbb_longest_run', 'verdict']"),
    ('D610-003', 'sources', 'manifest columns', "['sha256', 'kind', 'size_bytes', 'split', 'reported_version', 'detected_version', 'repo', 'path', 'local_path', 'source_url', 'copies', 'magic_ok']"),
    ('D610-004', 'sources', 'census splits', "{'dev'}"),
    ('D610-005', 'sources', 'reference splits are known', 'True'),
    ('D610-006', 'sources', 'manifest splits are known', 'True'),
    ('D610-007', 'sources', 'census sha256 is unique', '103'),
    ('D610-008', 'sources', 'reference Dev sha256 is unique', '1381'),
    ('D610-009', 'sources', 'manifest Dev sha256 is unique', '1751'),
    ('D610-010', 'sources', 'full manifest sha256 is unique', '1824'),
    ('D610-011', 'census', 'census rows sorted by sha256', 'sha256:f105b394b76f231986535a1d905531bf0d6baa78ce8eeb0371a36f9804111462'),
    ('D610-012', 'census', 'every census row is a manifest row', '103'),
    ('D610-013', 'census', 'census paths match the manifest', '103'),
    ('D610-014', 'census', 'census sha256 values are distinct', '103'),
    ('D610-015', 'partitions', 'dispositions partition the census', '103'),
    ('D610-016', 'partitions', 'six disposition classes', '6'),
    ('D610-017', 'partitions', 'classes are the expected six names', 'True'),
    ('D610-018', 'partitions', 'every row carries a detector-limit line', '103'),
    ('D610-019', 'partitions', 'class to detector line is a bijection', 'True'),
    ('D610-020', 'partitions', 'each L2 failure has exactly one cause', '101'),
    ('D610-021', 'partitions', 'causes partition the L2 failures', '101'),
    ('D610-022', 'partitions', 'dispositions', '39+25+21+10+2+6'),
    ('D610-023', 'partitions', 'reference-plane-only is the largest class', 'reference-plane-only'),
    ('D610-024', 'l1', 'L1 failures', '6'),
    ('D610-025', 'l1', 'L1 statuses', '5+1'),
    ('D610-026', 'l1', 'L1 statuses partition the L1 failures', '6'),
    ('D610-027', 'l1', 'every L1 failure has a stub disposition', '6'),
    ('D610-028', 'l1', 'every L1 failure is magic_ok=no in the manifest', '6'),
    ('D610-029', 'l1', 'census L1-failure set equals manifest magic_ok=no set', 'True'),
    ('D610-030', 'l1', 'manifest Dev magic_ok splits the Dev rows', '1751'),
    ('D610-031', 'l1', 'manifest magic_ok values are known', "['no', 'yes']"),
    ('D610-032', 'l1', 'L1 Dev clean', '1745/1751'),
    ('D610-033', 'l1', 'L1 clean excluding stubs', '1745/1745'),
    ('D610-034', 'l2', 'L2 failures', '101'),
    ('D610-035', 'l2', 'L2 fail and non-fail rows cover the census', '103'),
    ('D610-036', 'l2', 'L2 status values are known', 'True'),
    ('D610-037', 'l2', 'L2 causes', '72+19+10'),
    ('D610-038', 'l2', 'store errors are missing plus empty', '29'),
    ('D610-039', 'l2', 'empty-mesh dominates the causes', 'empty-mesh'),
    ('D610-040', 'l2', 'every L2 failure is a Dev part', '101'),
    ('D610-041', 'l2', 'L2 non-failures are L1 failures', '2'),
    ('D610-042', 'l2', 'L1/L2 overlap', '4'),
    ('D610-043', 'l2', 'L2 Dev pass is parts minus failures', '1280'),
    ('D610-044', 'l2', 'L2 Dev parts', '1280/1381'),
    ('D610-045', 'reference', 'reference Dev sha set equals Dev parts', 'True'),
    ('D610-046', 'reference', 'every L2 failure fails in the reference census', '101'),
    ('D610-047', 'reference', 'reference-plane-only verdict rows failed L2', '44'),
    ('D610-048', 'reference', 'reference-plane-only rows are in the census', '44'),
    ('D610-049', 'reference', 'joined reference dispositions', '39+5'),
    ('D610-050', 'reference', 'joined reference rows split census plus store', '44'),
    ('D610-051', 'reference', 'joined store rows are empty-geometry-store', '5'),
    ('D610-052', 'reference', 'census reference-plane-only rows carry the verdict', '39'),
    ('D610-053', 'reference', 'census store rows inside the reference set', '5'),
    ('D610-054', 'ceiling', 'documented negatives are reference plus stubs', '48'),
    ('D610-055', 'ceiling', 'reference and stub negatives are disjoint', '0'),
    ('D610-056', 'ceiling', 'L2 stubs are kind=not-a-catpart', '4'),
    ('D610-057', 'ceiling', 'ceiling numerator is parts minus negatives', '1333'),
    ('D610-058', 'ceiling', 'remaining is failures minus negatives', '53'),
    ('D610-059', 'ceiling', 'pass plus remaining equals the ceiling', '1333'),
    ('D610-060', 'ceiling', 'remaining breakdown sums to remaining', '53'),
    ('D610-061', 'ceiling', 'remaining non-reference breakdown', '2+10+21+20'),
    ('D610-062', 'ceiling', 'percent is the rounded ceiling share', '96.5'),
    ('D610-063', 'ceiling', 'honest L2 ceiling', '1333/1381'),
    ('D610-064', 'f1', 'exactly two 0xf1 rows', '2'),
    ('D610-065', 'f1', '0xf1 rows have a linked winner body', '2'),
    ('D610-066', 'f1', '0xf1 rows are empty-mesh L2 failures', '2'),
    ('D610-067', 'f1', 'Support-Servo faces equal its surface-class total', '45'),
    ('D610-068', 'f1', 'Support-Servo 0xf1 kinds equal its 0xf1 faces', '11'),
    ('D610-069', 'f1', 'Bague faces equal its surface-class total', '17'),
    ('D610-070', 'f1', 'Bague 0xf1 kinds equal its 0xf1 faces', '4'),
    ('D610-071', 'f1', 'Support-Servo seam identity is consistent', 'True'),
    ('D610-072', 'f1', 'Support-Servo blockers are edge-pc or surface', 'True'),
    ('D610-073', 'f1', 'Support-Servo surface blocker equals its 0xf1 faces', '11'),
    ('D610-074', 'f1', 'Bague blockers are edge-pc or surface', 'True'),
    ('D610-075', 'f1', 'Bague surface blocker equals its 0xf1 faces', '4'),
    ('D610-076', 'internal', 'no-e5-geometry rows have no e5 records', '21'),
    ('D610-077', 'internal', 'no-link rows carry records but no link', '10'),
    ('D610-078', 'internal', 'reference-plane-only rows have no linked body', '39'),
    ('D610-079', 'internal', 'stub rows carry no e5 records', '6'),
    ('D610-080', 'internal', 'store rows carry a store error class', '25'),
    ('D610-081', 'dyn589_join', 'census rows', '103'),
    ('D610-082', 'dyn589_join', 'L2 failures', '101'),
    ('D610-083', 'dyn589_join', 'L1 failures', '6'),
    ('D610-084', 'dyn589_join', 'L1 statuses', '5+1'),
    ('D610-085', 'dyn589_join', 'L1/L2 overlap', '4'),
    ('D610-086', 'dyn589_join', 'L1 Dev clean', '1745/1751'),
    ('D610-087', 'dyn589_join', 'L1 clean excluding stubs', '1745/1745'),
    ('D610-088', 'dyn589_join', 'L2 Dev pass', '1280'),
    ('D610-089', 'dyn589_join', 'L2 Dev parts', '1280/1381'),
    ('D610-090', 'dyn589_join', 'L2 store errors', '29'),
    ('D610-091', 'dyn589_join', 'L2 causes', '72+19+10'),
    ('D610-092', 'dyn589_join', 'reference-plane-only verdict rows', '44'),
    ('D610-093', 'dyn589_join', 'joined reference dispositions', '39+5'),
    ('D610-094', 'dyn589_join', 'documented negatives', '48'),
    ('D610-095', 'dyn589_join', 'honest L2 ceiling', '1333/1381'),
    ('D610-096', 'dyn589_join', 'honest L2 ceiling numerator', '1333'),
    ('D610-097', 'dyn589_join', 'honest L2 ceiling percent', '96.5'),
    ('D610-098', 'dyn589_join', 'remaining open', '53'),
    ('D610-099', 'dyn589_join', 'remaining non-reference breakdown', '2+10+21+20'),
    ('D610-100', 'dyn589_join', 'dispositions', '39+25+21+10+2+6'),
    ('D610-101', 'dyn589_join', 'Support-Servo winner faces', '45'),
    ('D610-102', 'dyn589_join', 'Support-Servo surface classes', '0xc8:16;0xc9:18;0xf1:11'),
    ('D610-103', 'dyn589_join', 'Support-Servo 0xf1 kinds', '1:6;2:3;3:2'),
    ('D610-104', 'dyn589_join', 'Support-Servo kind-1 seam identity', 'pairs=1;match=1;worst=0'),
    ('D610-105', 'dyn589_join', 'Support-Servo edge blockers', 'edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2'),
    ('D610-106', 'dyn589_join', 'Bague winner faces', '17'),
    ('D610-107', 'dyn589_join', 'Bague surface classes', '0xc8:3;0xc9:10;0xf1:4'),
    ('D610-108', 'dyn589_join', 'Bague 0xf1 kinds', '2:4'),
    ('D610-109', 'dyn589_join', 'Bague edge blockers', 'edge-pc-0x96:2;edge-pc-0x97:2'),
]
CHECK_FIELDS = ["check_id", "category", "description", "dyn683_value",
                "recomputed", "result"]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def dev_only(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    return [row for row in rows if row["split"] == "dev"]


def by_sha(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {row["sha256"]: row for row in rows}


def weighted_counts(text: str) -> dict[str, int]:
    return {name: int(value)
            for name, value in (item.split(":") for item in text.split(";")
                                if item)}


def weighted_total(text: str) -> int:
    return sum(weighted_counts(text).values())


def edge_only(text: str) -> str:
    return ";".join(item for item in text.split(";")
                   if item.startswith("edge-pc-"))


def derive(census_header: list[str], census: list[dict[str, str]],
           reference_header: list[str], reference_all: list[dict[str, str]],
           manifest_header: list[str],
           manifest_all: list[dict[str, str]]) -> dict[str, object]:
    """Recompute every dyn-683 figure from the source rows."""
    reference = dev_only(reference_all)
    manifest = dev_only(manifest_all)
    census_sha = by_sha(census)
    reference_sha = by_sha(reference)
    manifest_sha = by_sha(manifest)

    l2_fail = [row for row in census if row["l2_status"] == "fail"]
    l2_other = [row for row in census if row["l2_status"] != "fail"]
    l1_bad = [row for row in census if row["l1_status"] != "clean"]
    l1_bad_sha = {row["sha256"] for row in l1_bad}
    l1_l2_both = [row for row in l2_fail if row["l1_status"] != "clean"]
    l1_mix = Counter(row["l1_status"] for row in l1_bad)
    disp_mix = Counter(row["disposition"] for row in census)
    cause_mix = Counter(row["failed_check"] or row["error_class"]
                        for row in l2_fail)
    magic_yes = [row for row in manifest if row["magic_ok"] == "yes"]
    magic_no = [row for row in manifest if row["magic_ok"] == "no"]
    dev_parts = [row for row in manifest if row["kind"] == "part"]
    l2_pass = len(dev_parts) - len(l2_fail)

    ref_negative = [row for row in reference
                    if row["verdict"] == "reference-plane-only"]
    ref_negative_sha = {row["sha256"] for row in ref_negative}
    ref_joined = [row for row in ref_negative
                  if row["sha256"] in census_sha]
    ref_joined_store = [row for row in ref_joined
                        if census_sha[row["sha256"]]["disposition"]
                        == "store-ausente"]
    stub_fail = [row for row in l2_fail
                 if row["disposition"] == "stub"]
    stub_sha = {row["sha256"] for row in stub_fail}
    negative_sha = ref_negative_sha | stub_sha
    ceiling = len(dev_parts) - len(negative_sha)
    remaining = [row for row in l2_fail
                 if row["sha256"] not in negative_sha]
    remaining_mix = Counter(row["disposition"] for row in remaining)

    f1_rows = [row for row in census
               if row["disposition"] == "e5-candidate-0xf1"]
    support = next(row for row in f1_rows if "Support-Servo" in row["path"])
    bague = next(row for row in f1_rows if "Bague" in row["path"])
    seam = {name: int(value) for name, value in
            (item.split("=") for item in
             support["f1_kind1_seam_identity"].split(";") if item)}

    lines_by_class: dict[str, set[str]] = {}
    for row in census:
        lines_by_class.setdefault(row["disposition"], set()).add(
            row["detector_does_not_discriminate"])

    v: dict[str, object] = {}

    # sources
    v["D610-001"] = census_header
    v["D610-002"] = reference_header
    v["D610-003"] = manifest_header
    v["D610-004"] = {row["split"] for row in census}
    v["D610-005"] = {row["split"] for row in reference_all} <= {"dev",
                                                               "held-out"}
    v["D610-006"] = {row["split"] for row in manifest_all} <= {"dev",
                                                              "held-out"}
    v["D610-007"] = len(census_sha)
    v["D610-008"] = len(reference_sha)
    v["D610-009"] = len(manifest_sha)
    v["D610-010"] = len({row["sha256"] for row in manifest_all})

    # census
    v["D610-011"] = [row["sha256"] for row in census]
    v["D610-012"] = sum(1 for row in census if row["sha256"] in manifest_sha)
    v["D610-013"] = sum(
        1 for row in census
        if manifest_sha[row["sha256"]]["path"] == row["path"])
    v["D610-014"] = len(census_sha)

    # partitions
    v["D610-015"] = sum(disp_mix.values())
    v["D610-016"] = len(disp_mix)
    v["D610-017"] = set(disp_mix) == set(DISPOSITIONS)
    v["D610-018"] = sum(
        1 for row in census
        if row["detector_does_not_discriminate"].strip())
    v["D610-019"] = (
        len(lines_by_class) == 6
        and all(len(lines) == 1 for lines in lines_by_class.values())
        and len({next(iter(lines)) for lines in lines_by_class.values()}) == 6)
    v["D610-020"] = sum(
        1 for row in l2_fail
        if bool(row["failed_check"]) != bool(row["error_class"]))
    v["D610-021"] = sum(cause_mix.values())
    v["D610-022"] = "+".join(
        str(disp_mix[name]) for name in DISPOSITIONS)
    v["D610-023"] = disp_mix.most_common(1)[0][0]

    # L1
    v["D610-024"] = len(l1_bad)
    v["D610-025"] = f"{l1_mix['missing-invariant']}+{l1_mix['crash']}"
    v["D610-026"] = sum(l1_mix.values())
    v["D610-027"] = sum(
        1 for row in l1_bad if row["disposition"] == "stub")
    v["D610-028"] = sum(
        1 for row in l1_bad
        if manifest_sha[row["sha256"]]["magic_ok"] == "no")
    v["D610-029"] = l1_bad_sha == {row["sha256"] for row in magic_no}
    v["D610-030"] = len(magic_yes) + len(magic_no)
    v["D610-031"] = sorted({row["magic_ok"] for row in manifest})
    v["D610-032"] = f"{len(magic_yes)}/{len(manifest)}"
    v["D610-033"] = f"{len(magic_yes)}/{len(manifest) - len(magic_no)}"

    # L2
    v["D610-034"] = len(l2_fail)
    v["D610-035"] = len(l2_fail) + len(l2_other)
    v["D610-036"] = {row["l2_status"] for row in census} <= {"", "pass",
                                                           "fail"}
    v["D610-037"] = (f"{cause_mix['empty-mesh']}+"
                    f"{cause_mix['missing-geometry-store']}+"
                    f"{cause_mix['empty-geometry-store']}")
    v["D610-038"] = (cause_mix["missing-geometry-store"]
                    + cause_mix["empty-geometry-store"])
    v["D610-039"] = cause_mix.most_common(1)[0][0]
    v["D610-040"] = sum(
        1 for row in l2_fail
        if manifest_sha[row["sha256"]]["kind"] == "part")
    v["D610-041"] = sum(
        1 for row in l2_other if row["sha256"] in l1_bad_sha)
    v["D610-042"] = len(l1_l2_both)
    v["D610-043"] = l2_pass
    v["D610-044"] = f"{l2_pass}/{len(dev_parts)}"

    # reference
    v["D610-045"] = set(reference_sha) == {row["sha256"] for row in dev_parts}
    v["D610-046"] = sum(
        1 for row in l2_fail
        if row["sha256"] in reference_sha
        and reference_sha[row["sha256"]]["l2_status"] == "fail")
    v["D610-047"] = sum(
        1 for row in ref_negative if row["l2_status"] == "fail")
    v["D610-048"] = len(ref_joined)
    v["D610-049"] = (f"{len(ref_joined) - len(ref_joined_store)}+"
                    f"{len(ref_joined_store)}")
    v["D610-050"] = sum(
        1 for row in ref_joined
        if census_sha[row["sha256"]]["disposition"]
        in {"reference-plane-only", "store-ausente"})
    v["D610-051"] = sum(
        1 for row in ref_joined_store
        if census_sha[row["sha256"]]["error_class"] == "empty-geometry-store")
    v["D610-052"] = sum(
        1 for row in census
        if row["disposition"] == "reference-plane-only"
        and row["sha256"] in reference_sha
        and reference_sha[row["sha256"]]["verdict"] == "reference-plane-only")
    v["D610-053"] = sum(
        1 for row in census
        if row["disposition"] == "store-ausente"
        and row["sha256"] in ref_negative_sha)

    # ceiling
    v["D610-054"] = len(ref_negative) + len(stub_fail)
    v["D610-055"] = len(ref_negative_sha & stub_sha)
    v["D610-056"] = sum(
        1 for row in stub_fail if row["kind"] == "not-a-catpart")
    v["D610-057"] = ceiling
    v["D610-058"] = len(remaining)
    v["D610-059"] = l2_pass + len(remaining)
    v["D610-060"] = sum(remaining_mix.values())
    v["D610-061"] = "+".join(
        str(remaining_mix[name]) for name in REMAINING_ORDER)
    v["D610-062"] = round(ceiling / len(dev_parts) * 100, 1)
    v["D610-063"] = f"{ceiling}/{len(dev_parts)}"

    # f1
    v["D610-064"] = len(f1_rows)
    v["D610-065"] = sum(
        1 for row in f1_rows if int(row["e5_linked_bodies"]) > 0)
    v["D610-066"] = sum(
        1 for row in f1_rows
        if row["failed_check"] == "empty-mesh" and row["l2_status"] == "fail")
    v["D610-067"] = weighted_total(support["e5_winner_surface_classes"])
    v["D610-068"] = weighted_total(support["e5_f1_kinds"])
    v["D610-069"] = weighted_total(bague["e5_winner_surface_classes"])
    v["D610-070"] = weighted_total(bague["e5_f1_kinds"])
    v["D610-071"] = (seam["match"] <= seam["pairs"]
                    and seam["worst"] <= seam["pairs"])
    v["D610-072"] = all(
        item.startswith(("edge-pc-", "surface-"))
        for item in support["e5_first_blocker"].split(";") if item)
    v["D610-073"] = weighted_counts(
        support["e5_first_blocker"]).get("surface-0xf1", 0)
    v["D610-074"] = all(
        item.startswith(("edge-pc-", "surface-"))
        for item in bague["e5_first_blocker"].split(";") if item)
    v["D610-075"] = weighted_counts(
        bague["e5_first_blocker"]).get("surface-0xf1", 0)

    # internal
    v["D610-076"] = sum(
        1 for row in census
        if row["disposition"] == "no-e5-geometry"
        and row["e5_records"] == "0")
    v["D610-077"] = sum(
        1 for row in census
        if row["disposition"] == "e5-candidate-no-link"
        and row["e5_linked_bodies"] == "0"
        and int(row["e5_records"]) > 0)
    v["D610-078"] = sum(
        1 for row in census
        if row["disposition"] == "reference-plane-only"
        and row["e5_linked_bodies"] == "0")
    v["D610-079"] = sum(
        1 for row in census
        if row["disposition"] == "stub" and row["e5_records"] == "0")
    v["D610-080"] = sum(
        1 for row in census
        if row["disposition"] == "store-ausente"
        and row["error_class"] in STORE_ERRORS)

    # dyn589_join: the headline joins, recomputed here
    v["D610-081"] = len(census)
    v["D610-082"] = len(l2_fail)
    v["D610-083"] = len(l1_bad)
    v["D610-084"] = v["D610-025"]
    v["D610-085"] = len(l1_l2_both)
    v["D610-086"] = v["D610-032"]
    v["D610-087"] = v["D610-033"]
    v["D610-088"] = l2_pass
    v["D610-089"] = v["D610-044"]
    v["D610-090"] = v["D610-038"]
    v["D610-091"] = v["D610-037"]
    v["D610-092"] = len(ref_negative)
    v["D610-093"] = v["D610-049"]
    v["D610-094"] = len(negative_sha)
    v["D610-095"] = v["D610-063"]
    v["D610-096"] = ceiling
    v["D610-097"] = v["D610-062"]
    v["D610-098"] = len(remaining)
    v["D610-099"] = v["D610-061"]
    v["D610-100"] = v["D610-022"]
    v["D610-101"] = int(support["e5_winner_faces"])
    v["D610-102"] = support["e5_winner_surface_classes"]
    v["D610-103"] = support["e5_f1_kinds"]
    v["D610-104"] = support["f1_kind1_seam_identity"]
    v["D610-105"] = edge_only(support["e5_first_blocker"])
    v["D610-106"] = int(bague["e5_winner_faces"])
    v["D610-107"] = bague["e5_winner_surface_classes"]
    v["D610-108"] = bague["e5_f1_kinds"]
    v["D610-109"] = edge_only(bague["e5_first_blocker"])
    return v


def as_published(target: str, value: object) -> str:
    text = str(value)
    if target.startswith("sha256:"):
        return "sha256:" + hashlib.sha256(text.encode()).hexdigest()
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="regenerate and fail on any MISMATCH")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    census_header, census = read_csv(CENSUS)
    reference_header, reference_all = read_csv(REFERENCE)
    manifest_header, manifest_all = read_csv(MANIFEST)
    values = derive(census_header, census, reference_header, reference_all,
                    manifest_header, manifest_all)

    rows = []
    for check_id, category, description, target in TARGETS:
        recomputed = as_published(target, values[check_id])
        rows.append({
            "check_id": check_id,
            "category": category,
            "description": description,
            "dyn683_value": target,
            "recomputed": recomputed,
            "result": "MATCH" if target == recomputed else "MISMATCH",
        })

    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    mismatches = [row for row in rows if row["result"] != "MATCH"]
    print(f"{len(rows)} checks, {len(mismatches)} mismatches -> {args.out}")
    for row in mismatches:
        print(f"  {row['check_id']} {row['description']}: "
              f"dyn683 {row['dyn683_value']}, recomputed {row['recomputed']}")
    return 1 if args.check and mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
