#!/usr/bin/env python3
"""Per-piece export of the pre-R15 recovered version, crossed with L2 results.

Wrapper over ``catpart.version.detect_version_with_window`` (the detector
validated by ``prer15_version_census.py --selftest``) that emits, unlike
the census aggregate, a per-piece mapping, and crosses it with one
fitness report's ``files`` list (split, detected_version, l2.status,
l2.error_class, l2.failed_check).

Bucket (matches the census denominator): manifest rows with
``split == "dev"``, ``kind == "part"``, stored ``detected_version``
empty or ``unknown``, ``magic_ok == "yes"``.

Outputs (default under docs/evidence/data/):
- ``prer15-l2-per-piece.csv`` — one row per bucket piece: stored and
  recovered version, report presence, L2 status/class/check.
- ``prer15-l2-by-version.csv`` — the cross table: rows are the recovered
  release (V5R8..V5R15 then unknown), columns are piece count, L2 pass,
  L2 fail and fail counts per class (empty-mesh,
  missing-geometry-store, empty-geometry-store, other).

Read-only with respect to the corpus, the manifest and the report.

Run with the project environment (stdlib-only core per ADR-0002):

    .venv/bin/python -I scripts/triage/prer15_l2_cross.py \
        --report fitness/reports/<run>.json
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from catpart.version import detect_version_with_window

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")
HEAD = 65536
STORED_UNKNOWN = ("", "unknown")


def release_sort_key(version: str) -> tuple:
    if version == "unknown":
        return (1, 0)
    digits = "".join(ch for ch in version if ch.isdigit())
    return (0, int(digits))


def fail_class(piece: dict) -> str:
    if piece["l2_failed_check"] == "empty-mesh":
        return "empty-mesh"
    error_class = piece["l2_error_class"]
    if error_class in ("missing-geometry-store", "empty-geometry-store"):
        return error_class
    return "other"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = ap.parse_args()

    with args.manifest.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    report = json.loads(args.report.read_text())
    by_sha = {}
    for entry in report["files"]:
        by_sha.setdefault(entry["sha256"], entry)

    bucket = [
        row
        for row in rows
        if row["split"] == "dev"
        and row["kind"] == "part"
        and row["detected_version"] in STORED_UNKNOWN
        and row["magic_ok"] == "yes"
    ]

    per_piece = []
    missing_files = 0
    for row in bucket:
        path = args.corpus_root / row["local_path"]
        try:
            with path.open("rb") as fh:
                head = fh.read(HEAD)
        except OSError:
            missing_files += 1
            recovered = "unreadable"
        else:
            recovered = detect_version_with_window(head)[0]
        entry = by_sha.get(row["sha256"])
        per_piece.append(
            {
                "sha256": row["sha256"],
                "path": row["path"],
                "stored_version": row["detected_version"] or "empty",
                "recovered_version": recovered,
                "report_present": "yes" if entry else "no",
                "report_detected_version": (entry or {}).get("detected_version") or "absent",
                "l2_status": (entry or {}).get("l2", {}).get("status") or "absent",
                "l2_error_class": (entry or {}).get("l2", {}).get("error_class") or "",
                "l2_failed_check": (entry or {}).get("l2", {}).get("failed_check") or "",
            }
        )

    table: dict[str, Counter] = {}
    for piece in per_piece:
        version = piece["recovered_version"]
        cell = table.setdefault(
            version,
            Counter(piezas=0, l2_pass=0, l2_fail=0, fail_empty_mesh=0,
                    fail_missing_geometry_store=0, fail_empty_geometry_store=0,
                    fail_other=0, report_absent=0),
        )
        cell["piezas"] += 1
        if piece["report_present"] != "yes":
            cell["report_absent"] += 1
        elif piece["l2_status"] == "pass":
            cell["l2_pass"] += 1
        elif piece["l2_status"] == "fail":
            cell["l2_fail"] += 1
            cell[f"fail_{fail_class(piece).replace('-', '_')}"] += 1

    args.data_dir.mkdir(parents=True, exist_ok=True)
    piece_path = args.data_dir / "prer15-l2-per-piece.csv"
    with piece_path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(per_piece[0].keys()))
        writer.writeheader()
        writer.writerows(per_piece)
    table_path = args.data_dir / "prer15-l2-by-version.csv"
    columns = ["piezas", "l2_pass", "l2_fail", "fail_empty_mesh",
               "fail_missing_geometry_store", "fail_empty_geometry_store",
               "fail_other", "report_absent"]
    with table_path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["recovered_version"] + columns)
        for version in sorted(table, key=release_sort_key):
            cell = table[version]
            writer.writerow([version] + [cell[c] for c in columns])
        totals = Counter()
        for cell in table.values():
            totals.update(cell)
        writer.writerow(["TOTAL"] + [totals[c] for c in columns])

    print(f"bucket pieces: {len(per_piece)} | corpus heads unreadable: {missing_files}")
    print(f"wrote {piece_path}")
    print(f"wrote {table_path}")
    for version in sorted(table, key=release_sort_key):
        print(f"  {version}: {dict(table[version])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
