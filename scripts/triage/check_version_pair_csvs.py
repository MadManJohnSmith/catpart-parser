#!/usr/bin/env python3
"""Check the version-pair census CSVs (schema, width, counts, quoting).

The version-pair family (``version-pairs.csv``,
``version-pair-diff-regions.csv``, ``version-pair-param-candidates.csv``)
is the machine-readable layer of
``docs/evidence/2026-12-06-version-pairs.md``.  This checker enforces the
mechanical part on the committed data directory:

- each file exists with its exact header;
- every row parses under ``csv.reader`` at the header's field count (one
  unquoted comma shifts columns silently);
- every field is free of stray leading/trailing whitespace;
- every ``pair_id`` in the diff-region and parameter CSVs exists in
  ``version-pairs.csv``;
- the ``diff_regions`` count in ``version-pairs.csv`` equals the number
  of diff-region rows carrying that pair id.

``--selftest`` pins the discriminating edges on synthetic fixtures: a
valid directory passes, an unquoted comma fails the width check, and a
region row naming an unknown pair fails the referential check.
"""

from __future__ import annotations

import argparse
import csv
import io
import tempfile
from collections import Counter
from pathlib import Path

PAIRS_CSV = "version-pairs.csv"
REGIONS_CSV = "version-pair-diff-regions.csv"
PARAMS_CSV = "version-pair-param-candidates.csv"

PAIRS_HEADER = [
    "pair_id",
    "class",
    "rule",
    "repo_a",
    "repo_b",
    "sha_a",
    "sha_b",
    "size_a",
    "size_b",
    "similarity",
    "size_ratio",
    "container_jaccard",
    "feature_jaccard",
    "document_name_a",
    "document_name_b",
    "diff_regions",
]
REGIONS_HEADER = [
    "pair_id",
    "structure",
    "offset_a",
    "offset_b",
    "length",
    "change_kind",
    "old_decoded",
    "new_decoded",
]
PARAMS_HEADER = [
    "pair_id",
    "feature_type",
    "feature_name",
    "feature_offset_a",
    "feature_offset_b",
    "distance",
    "site_kind",
    "offset_a",
    "offset_b",
    "length",
    "old_decoded",
    "new_decoded",
    "label",
]
SCHEMAS = {
    PAIRS_CSV: PAIRS_HEADER,
    REGIONS_CSV: REGIONS_HEADER,
    PARAMS_CSV: PARAMS_HEADER,
}


def _read_rows(path: Path) -> list[list[str]]:
    return list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))


def check_dir(data_dir: Path) -> list[str]:
    failures: list[str] = []
    tables: dict[str, list[list[str]]] = {}
    for name, expected in SCHEMAS.items():
        path = data_dir / name
        if not path.is_file():
            failures.append(f"{name}: missing")
            continue
        rows = _read_rows(path)
        if not rows:
            failures.append(f"{name}: empty")
            continue
        if rows[0] != expected:
            failures.append(f"{name}: header mismatch: {rows[0]}")
            continue
        width = len(expected)
        for index, row in enumerate(rows[1:], 1):
            if len(row) != width:
                failures.append(
                    f"{name}: row {index} has {len(row)} fields, header has {width}"
                )
            for field in row:
                if field != field.strip():
                    failures.append(f"{name}: row {index} field has stray whitespace")
                    break
        tables[name] = rows[1:]

    pairs = tables.get(PAIRS_CSV, [])
    pair_ids = {row[0] for row in pairs}
    region_counts = Counter(
        row[0] for row in tables.get(REGIONS_CSV, []) if row
    )
    for index, row in enumerate(pairs, 1):
        try:
            declared = int(row[-1])
        except (ValueError, IndexError):
            failures.append(f"{PAIRS_CSV}: row {index} diff_regions is not an int")
            continue
        if declared != region_counts.get(row[0], 0):
            failures.append(
                f"{PAIRS_CSV}: pair {row[0]} declares {declared} regions, "
                f"found {region_counts.get(row[0], 0)}"
            )
    for name in (REGIONS_CSV, PARAMS_CSV):
        for index, row in enumerate(tables.get(name, []), 1):
            if row and row[0] not in pair_ids:
                failures.append(f"{name}: row {index} names unknown pair {row[0]}")
    return failures


def run_selftest() -> list[str]:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / PAIRS_CSV).write_text(
            ",".join(PAIRS_HEADER) + "\n"
            "vp-0001,same-design-revision,rule,a,a,sha1,sha2,10,12,"
            "0.9,0.8,0.7,0.6,Doc.CATPart,Doc.CATPart,1\n",
            encoding="utf-8",
        )
        (root / REGIONS_CSV).write_text(
            ",".join(REGIONS_HEADER) + "\n"
            "vp-0001,header,0,0,4,float64-change,1.0,2.0\n",
            encoding="utf-8",
        )
        (root / PARAMS_CSV).write_text(
            ",".join(PARAMS_HEADER) + "\n"
            "vp-0001,Pad,Pad1,100,100,3,float64-le,120,120,8,1.0,2.0,confirmed\n",
            encoding="utf-8",
        )
        if check_dir(root):
            failures.append("selftest: valid fixture rejected")
        (root / REGIONS_CSV).write_text(
            ",".join(REGIONS_HEADER) + "\n"
            "vp-9999,header,0,0,4,byte-change,aa,bb\n",
            encoding="utf-8",
        )
        if not any("unknown pair" in item for item in check_dir(root)):
            failures.append("selftest: unknown pair id not flagged")
        (root / REGIONS_CSV).write_text(
            ",".join(REGIONS_HEADER) + "\n"
            "vp-0001,header,0,0,4,string-change,old,new,extra\n",
            encoding="utf-8",
        )
        if not any("fields" in item for item in check_dir(root)):
            failures.append("selftest: width-shifted row not flagged")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_version_pair_csvs",
        description="Schema/count check for the version-pair census CSVs.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "docs" / "evidence" / "data",
    )
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        failures = run_selftest()
        if failures:
            for failure in failures:
                print(f"selftest FAIL: {failure}")
            return 1
        print("selftest ok")
        return 0
    failures = check_dir(args.data_dir)
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(f"ok: {len(SCHEMAS)} version-pair CSVs parse at constant width")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
