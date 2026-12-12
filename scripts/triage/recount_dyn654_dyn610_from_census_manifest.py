#!/usr/bin/env python3
"""dyn-654: independent recount of dyn-610's recount of dyn-589.

Every figure is re-derived from the three committed source CSVs and nothing
else:

- ``docs/evidence/data/dyn-129-census.csv`` -- the Dev failure rows,
- ``docs/evidence/data/reference-plane-only-parts.csv`` -- the
  reference-plane census the dyn-129 census joins (Dev rows only),
- ``manifests/corpus-manifest.csv`` -- the Dev denominators.

No aggregate from dyn-610's note, checks CSV, test or script is an input to
any derivation. dyn-610's published observations are transcribed in
``EXPECTED`` and used only as the join target of the final comparison, one
row per check. dyn-610's checks CSV read 109/109 MATCH; this script
recomputes each one from the source CSVs. The dyn-129 and dyn-610 artifacts
are never edited, and only the Dev split is read: held-out v2 is never
opened.

    python scripts/triage/recount_dyn654_dyn610_from_census_manifest.py
    python scripts/triage/recount_dyn654_dyn610_from_census_manifest.py --check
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
OUT = DATA / "dyn-654-dyn610-recount-checks.csv"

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

# (check_id, category, description, published observation) transcribed from
# dyn-610's checks CSV. Only the join target: no derivation reads this table.
EXPECTED: list[tuple[str, str, str, str]] = [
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
    # The published observation of D610-011 is the full 103-sha list; it is
    # joined by digest so the script stays readable.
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
CHECK_FIELDS = ["check_id", "category", "description", "published",
                "recomputed", "result"]


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def by_sha(records: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {record["sha256"]: record for record in records}


def counts(text: str) -> dict[str, int]:
    return {name: int(value)
            for name, value in (part.split(":") for part in text.split(";")
                                if part)}


def total(text: str) -> int:
    return sum(counts(text).values())


def edge_only(blockers: str) -> str:
    return ";".join(part for part in blockers.split(";")
                   if part.startswith("edge-pc-"))


def compute(census_header: list[str], census: list[dict[str, str]],
            reference_header: list[str], reference_all: list[dict[str, str]],
            manifest_header: list[str],
            manifest_all: list[dict[str, str]]) -> dict[tuple[str, str], object]:
    """Recompute every dyn-610 figure from the source rows."""
    m: dict[tuple[str, str], object] = {}
    reference = [row for row in reference_all if row["split"] == "dev"]
    manifest = [row for row in manifest_all if row["split"] == "dev"]
    census_sha = by_sha(census)
    reference_sha = by_sha(reference)
    manifest_sha = by_sha(manifest)

    failures = [row for row in census if row["l2_status"] == "fail"]
    non_failures = [row for row in census if row["l2_status"] != "fail"]
    l1_bad = [row for row in census if row["l1_status"] != "clean"]
    l1_bad_sha = {row["sha256"] for row in l1_bad}
    both_bad = [row for row in failures if row["l1_status"] != "clean"]
    l1_status = Counter(row["l1_status"] for row in l1_bad)
    dispositions = Counter(row["disposition"] for row in census)
    causes = Counter(row["failed_check"] or row["error_class"]
                     for row in failures)
    magic_yes = [row for row in manifest if row["magic_ok"] == "yes"]
    magic_no = [row for row in manifest if row["magic_ok"] == "no"]
    parts = [row for row in manifest if row["kind"] == "part"]
    passes = len(parts) - len(failures)

    reference_negative = [row for row in reference
                          if row["verdict"] == "reference-plane-only"]
    joined = [row for row in reference_negative if row["sha256"] in census_sha]
    joined_store = [row for row in joined
                    if census_sha[row["sha256"]]["disposition"]
                    == "store-ausente"]
    stub_failures = [row for row in failures if row["disposition"] == "stub"]
    negative_sha = ({row["sha256"] for row in reference_negative}
                    | {row["sha256"] for row in stub_failures})
    ceiling = len(parts) - len(negative_sha)
    remaining_rows = [row for row in failures
                      if row["sha256"] not in negative_sha]
    remaining_mix = Counter(row["disposition"] for row in remaining_rows)

    f1_rows = [row for row in census
               if row["disposition"] == "e5-candidate-0xf1"]
    support = next(row for row in f1_rows if "Support-Servo" in row["path"])
    bague = next(row for row in f1_rows if "Bague" in row["path"])
    seam = {name: int(value) for name, value in
            (part.split("=") for part in
             support["f1_kind1_seam_identity"].split(";") if part)}

    # sources
    m[("sources", "census columns")] = census_header
    m[("sources", "reference columns")] = reference_header
    m[("sources", "manifest columns")] = manifest_header
    m[("sources", "census splits")] = {row["split"] for row in census}
    m[("sources", "reference splits are known")] = (
        {row["split"] for row in reference_all} <= {"dev", "held-out"})
    m[("sources", "manifest splits are known")] = (
        {row["split"] for row in manifest_all} <= {"dev", "held-out"})
    m[("sources", "census sha256 is unique")] = len(census_sha)
    m[("sources", "reference Dev sha256 is unique")] = len(reference_sha)
    m[("sources", "manifest Dev sha256 is unique")] = len(manifest_sha)
    m[("sources", "full manifest sha256 is unique")] = len(
        {row["sha256"] for row in manifest_all})

    # census
    m[("census", "census rows sorted by sha256")] = [
        row["sha256"] for row in census]
    m[("census", "every census row is a manifest row")] = sum(
        1 for row in census if row["sha256"] in manifest_sha)
    m[("census", "census paths match the manifest")] = sum(
        1 for row in census
        if manifest_sha[row["sha256"]]["path"] == row["path"])
    m[("census", "census sha256 values are distinct")] = len(census_sha)

    # partitions
    m[("partitions", "dispositions partition the census")] = sum(
        dispositions.values())
    m[("partitions", "six disposition classes")] = len(dispositions)
    m[("partitions", "classes are the expected six names")] = (
        set(dispositions) == set(DISPOSITIONS))
    m[("partitions", "every row carries a detector-limit line")] = sum(
        1 for row in census
        if row["detector_does_not_discriminate"].strip())
    lines_by_class: dict[str, set[str]] = {}
    for row in census:
        lines_by_class.setdefault(row["disposition"], set()).add(
            row["detector_does_not_discriminate"])
    m[("partitions", "class to detector line is a bijection")] = (
        len(lines_by_class) == 6
        and all(len(values) == 1 for values in lines_by_class.values())
        and len({next(iter(values))
                 for values in lines_by_class.values()}) == 6)
    m[("partitions", "each L2 failure has exactly one cause")] = sum(
        1 for row in failures
        if bool(row["failed_check"]) != bool(row["error_class"]))
    m[("partitions", "causes partition the L2 failures")] = sum(causes.values())
    m[("partitions", "dispositions")] = "+".join(
        str(dispositions[name]) for name in DISPOSITIONS)
    m[("partitions", "reference-plane-only is the largest class")] = (
        dispositions.most_common(1)[0][0])

    # L1
    m[("l1", "L1 failures")] = len(l1_bad)
    m[("l1", "L1 statuses")] = (f"{l1_status['missing-invariant']}+"
                               f"{l1_status['crash']}")
    m[("l1", "L1 statuses partition the L1 failures")] = sum(
        l1_status.values())
    m[("l1", "every L1 failure has a stub disposition")] = sum(
        1 for row in l1_bad if row["disposition"] == "stub")
    m[("l1", "every L1 failure is magic_ok=no in the manifest")] = sum(
        1 for row in l1_bad if manifest_sha[row["sha256"]]["magic_ok"] == "no")
    m[("l1", "census L1-failure set equals manifest magic_ok=no set")] = (
        l1_bad_sha == {row["sha256"] for row in magic_no})
    m[("l1", "manifest Dev magic_ok splits the Dev rows")] = (
        len(magic_yes) + len(magic_no))
    m[("l1", "manifest magic_ok values are known")] = sorted(
        {row["magic_ok"] for row in manifest})
    m[("l1", "L1 Dev clean")] = f"{len(magic_yes)}/{len(manifest)}"
    m[("l1", "L1 clean excluding stubs")] = (
        f"{len(magic_yes)}/{len(manifest) - len(magic_no)}")

    # L2
    m[("l2", "L2 failures")] = len(failures)
    m[("l2", "L2 fail and non-fail rows cover the census")] = (
        len(failures) + len(non_failures))
    m[("l2", "L2 status values are known")] = (
        {row["l2_status"] for row in census} <= {"", "pass", "fail"})
    m[("l2", "L2 causes")] = (
        f"{causes['empty-mesh']}+{causes['missing-geometry-store']}"
        f"+{causes['empty-geometry-store']}")
    m[("l2", "store errors are missing plus empty")] = (
        causes["missing-geometry-store"] + causes["empty-geometry-store"])
    m[("l2", "empty-mesh dominates the causes")] = causes.most_common(1)[0][0]
    m[("l2", "every L2 failure is a Dev part")] = sum(
        1 for row in failures if manifest_sha[row["sha256"]]["kind"] == "part")
    m[("l2", "L2 non-failures are L1 failures")] = sum(
        1 for row in non_failures if row["sha256"] in l1_bad_sha)
    m[("l2", "L1/L2 overlap")] = len(both_bad)
    m[("l2", "L2 Dev pass is parts minus failures")] = passes
    m[("l2", "L2 Dev parts")] = f"{passes}/{len(parts)}"

    # reference
    m[("reference", "reference Dev sha set equals Dev parts")] = (
        set(reference_sha) == {row["sha256"] for row in parts})
    m[("reference", "every L2 failure fails in the reference census")] = sum(
        1 for row in failures
        if row["sha256"] in reference_sha
        and reference_sha[row["sha256"]]["l2_status"] == "fail")
    m[("reference", "reference-plane-only verdict rows failed L2")] = sum(
        1 for row in reference_negative if row["l2_status"] == "fail")
    m[("reference", "reference-plane-only rows are in the census")] = len(
        joined)
    m[("reference", "joined reference dispositions")] = (
        f"{len(joined) - len(joined_store)}+{len(joined_store)}")
    m[("reference", "joined reference rows split census plus store")] = sum(
        1 for row in joined
        if census_sha[row["sha256"]]["disposition"]
        in {"reference-plane-only", "store-ausente"})
    m[("reference", "joined store rows are empty-geometry-store")] = sum(
        1 for row in joined_store
        if census_sha[row["sha256"]]["error_class"] == "empty-geometry-store")
    m[("reference", "census reference-plane-only rows carry the verdict")] = sum(
        1 for row in census_sha.values()
        if row["disposition"] == "reference-plane-only"
        and row["sha256"] in reference_sha
        and reference_sha[row["sha256"]]["verdict"] == "reference-plane-only")
    m[("reference", "census store rows inside the reference set")] = sum(
        1 for row in census_sha.values()
        if row["disposition"] == "store-ausente"
        and row["sha256"] in {neg["sha256"] for neg in reference_negative})

    # ceiling
    m[("ceiling", "documented negatives are reference plus stubs")] = (
        len(reference_negative) + len(stub_failures))
    m[("ceiling", "reference and stub negatives are disjoint")] = len(
        {row["sha256"] for row in reference_negative}
        & {row["sha256"] for row in stub_failures})
    m[("ceiling", "L2 stubs are kind=not-a-catpart")] = sum(
        1 for row in stub_failures if row["kind"] == "not-a-catpart")
    m[("ceiling", "ceiling numerator is parts minus negatives")] = ceiling
    m[("ceiling", "remaining is failures minus negatives")] = len(
        remaining_rows)
    m[("ceiling", "pass plus remaining equals the ceiling")] = (
        passes + len(remaining_rows))
    m[("ceiling", "remaining breakdown sums to remaining")] = sum(
        remaining_mix.values())
    m[("ceiling", "remaining non-reference breakdown")] = "+".join(
        str(remaining_mix[name]) for name in REMAINING_ORDER)
    m[("ceiling", "percent is the rounded ceiling share")] = round(
        ceiling / len(parts) * 100, 1)
    m[("ceiling", "honest L2 ceiling")] = f"{ceiling}/{len(parts)}"

    # f1
    m[("f1", "exactly two 0xf1 rows")] = len(f1_rows)
    m[("f1", "0xf1 rows have a linked winner body")] = sum(
        1 for row in f1_rows if int(row["e5_linked_bodies"]) > 0)
    m[("f1", "0xf1 rows are empty-mesh L2 failures")] = sum(
        1 for row in f1_rows
        if row["failed_check"] == "empty-mesh" and row["l2_status"] == "fail")
    m[("f1", "Support-Servo faces equal its surface-class total")] = total(
        support["e5_winner_surface_classes"])
    m[("f1", "Support-Servo 0xf1 kinds equal its 0xf1 faces")] = total(
        support["e5_f1_kinds"])
    m[("f1", "Bague faces equal its surface-class total")] = total(
        bague["e5_winner_surface_classes"])
    m[("f1", "Bague 0xf1 kinds equal its 0xf1 faces")] = total(
        bague["e5_f1_kinds"])
    m[("f1", "Support-Servo seam identity is consistent")] = (
        seam["match"] <= seam["pairs"] and seam["worst"] <= seam["pairs"])
    m[("f1", "Support-Servo blockers are edge-pc or surface")] = all(
        part.startswith(("edge-pc-", "surface-"))
        for part in support["e5_first_blocker"].split(";") if part)
    m[("f1", "Support-Servo surface blocker equals its 0xf1 faces")] = (
        counts(support["e5_first_blocker"]).get("surface-0xf1", 0))
    m[("f1", "Bague blockers are edge-pc or surface")] = all(
        part.startswith(("edge-pc-", "surface-"))
        for part in bague["e5_first_blocker"].split(";") if part)
    m[("f1", "Bague surface blocker equals its 0xf1 faces")] = (
        counts(bague["e5_first_blocker"]).get("surface-0xf1", 0))

    # internal
    m[("internal", "no-e5-geometry rows have no e5 records")] = sum(
        1 for row in census if row["disposition"] == "no-e5-geometry"
        and row["e5_records"] == "0")
    m[("internal", "no-link rows carry records but no link")] = sum(
        1 for row in census if row["disposition"] == "e5-candidate-no-link"
        and row["e5_linked_bodies"] == "0" and int(row["e5_records"]) > 0)
    m[("internal", "reference-plane-only rows have no linked body")] = sum(
        1 for row in census if row["disposition"] == "reference-plane-only"
        and row["e5_linked_bodies"] == "0")
    m[("internal", "stub rows carry no e5 records")] = sum(
        1 for row in census if row["disposition"] == "stub"
        and row["e5_records"] == "0")
    m[("internal", "store rows carry a store error class")] = sum(
        1 for row in census if row["disposition"] == "store-ausente"
        and row["error_class"] in STORE_ERRORS)

    # dyn589_join: dyn-610's joins of dyn-589's headline, recomputed here
    m[("dyn589_join", "census rows")] = len(census)
    m[("dyn589_join", "L2 failures")] = len(failures)
    m[("dyn589_join", "L1 failures")] = len(l1_bad)
    m[("dyn589_join", "L1 statuses")] = m[("l1", "L1 statuses")]
    m[("dyn589_join", "L1/L2 overlap")] = len(both_bad)
    m[("dyn589_join", "L1 Dev clean")] = m[("l1", "L1 Dev clean")]
    m[("dyn589_join", "L1 clean excluding stubs")] = m[
        ("l1", "L1 clean excluding stubs")]
    m[("dyn589_join", "L2 Dev pass")] = passes
    m[("dyn589_join", "L2 Dev parts")] = m[("l2", "L2 Dev parts")]
    m[("dyn589_join", "L2 store errors")] = m[
        ("l2", "store errors are missing plus empty")]
    m[("dyn589_join", "L2 causes")] = m[("l2", "L2 causes")]
    m[("dyn589_join", "reference-plane-only verdict rows")] = len(
        reference_negative)
    m[("dyn589_join", "joined reference dispositions")] = m[
        ("reference", "joined reference dispositions")]
    m[("dyn589_join", "documented negatives")] = len(negative_sha)
    m[("dyn589_join", "honest L2 ceiling")] = m[
        ("ceiling", "honest L2 ceiling")]
    m[("dyn589_join", "honest L2 ceiling numerator")] = ceiling
    m[("dyn589_join", "honest L2 ceiling percent")] = m[
        ("ceiling", "percent is the rounded ceiling share")]
    m[("dyn589_join", "remaining open")] = len(remaining_rows)
    m[("dyn589_join", "remaining non-reference breakdown")] = m[
        ("ceiling", "remaining non-reference breakdown")]
    m[("dyn589_join", "dispositions")] = m[("partitions", "dispositions")]
    m[("dyn589_join", "Support-Servo winner faces")] = int(
        support["e5_winner_faces"])
    m[("dyn589_join", "Support-Servo surface classes")] = support[
        "e5_winner_surface_classes"]
    m[("dyn589_join", "Support-Servo 0xf1 kinds")] = support["e5_f1_kinds"]
    m[("dyn589_join", "Support-Servo kind-1 seam identity")] = support[
        "f1_kind1_seam_identity"]
    m[("dyn589_join", "Support-Servo edge blockers")] = edge_only(
        support["e5_first_blocker"])
    m[("dyn589_join", "Bague winner faces")] = int(bague["e5_winner_faces"])
    m[("dyn589_join", "Bague surface classes")] = bague[
        "e5_winner_surface_classes"]
    m[("dyn589_join", "Bague 0xf1 kinds")] = bague["e5_f1_kinds"]
    m[("dyn589_join", "Bague edge blockers")] = edge_only(
        bague["e5_first_blocker"])
    return m


def join_value(published: str, value: object) -> str:
    text = str(value)
    if published.startswith("sha256:"):
        return "sha256:" + hashlib.sha256(text.encode()).hexdigest()
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="regenerate and fail on any MISMATCH")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    census_header, census = read_rows(CENSUS)
    reference_header, reference_all = read_rows(REFERENCE)
    manifest_header, manifest_all = read_rows(MANIFEST)
    metrics = compute(census_header, census, reference_header, reference_all,
                      manifest_header, manifest_all)

    rows = []
    for check_id, category, description, published in EXPECTED:
        recomputed = join_value(published, metrics[(category, description)])
        rows.append({
            "check_id": check_id,
            "category": category,
            "description": description,
            "published": published,
            "recomputed": recomputed,
            "result": "MATCH" if published == recomputed else "MISMATCH",
        })

    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    mismatches = [row for row in rows if row["result"] != "MATCH"]
    print(f"{len(rows)} checks, {len(mismatches)} mismatches -> {args.out}")
    for row in mismatches:
        print(f"  {row['check_id']} {row['description']}: "
              f"published {row['published']}, recomputed {row['recomputed']}")
    return 1 if args.check and mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
