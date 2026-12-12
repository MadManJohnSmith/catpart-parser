#!/usr/bin/env python3
"""Build the dyn-142 L1 failure deep-dive CSV from the pinned fitness report.

One row per dev file that is not L1-clean in the pinned report
(``fitness/reports/20261212T020324Z-9a461f.json``): 1 crash + 5
missing-invariant = 6 rows.  Each row carries the report's verdict, the
manifest's magic_ok flag, the measured header bytes (magic + dword8) and
the classified root cause.

Deterministic: rows sort by sha256, fixed header, no timestamps.  Run from
the repository root:

    python scripts/triage/build_dyn142_l1_fails.py \
        --corpus-root /path/to/corpus --out docs/evidence/data/dyn-142-l1-fails.csv

    python scripts/triage/build_dyn142_l1_fails.py --check
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/dyn-142-l1-fails.csv"

COLUMNS = (
    "sha256",
    "path",
    "local_path",
    "kind",
    "classification",
    "error",
    "magic_ok",
    "size_bytes",
    "magic",
    "header_dword",
    "root_cause",
    "disposition",
    "defect_candidate",
)

ROOT_CAUSE = "non-catia-container (magic != V5_CFV2)"
DISPOSITION = "honest-limit"
DEFECT_CANDIDATE = "src/catpart/fitness/invariants.py:139 (invariant ordering: magic-v5-cfv2 should precede header-dword-below-file-size)"


def build(corpus_root: Path) -> list[dict[str, str]]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    manifest = {
        row["sha256"]: row
        for row in csv.DictReader(MANIFEST.open(newline="", encoding="utf-8"))
    }
    rows: list[dict[str, str]] = []
    for entry in report["files"]:
        if entry.get("split") != "dev":
            continue
        if entry.get("classification") == "clean":
            continue
        sha = entry["sha256"]
        mrow = manifest.get(sha, {})
        local_path = mrow.get("local_path", "")
        payload = (corpus_root / local_path) if local_path else None
        magic = ""
        dword = ""
        if payload is not None and payload.is_file():
            data = payload.read_bytes()
            if len(data) >= 8:
                magic = data[:8].rstrip(b"\x00").decode("latin-1")
            if len(data) >= 12:
                dword = str(int.from_bytes(data[8:12], "big"))
        rows.append(
            {
                "sha256": sha,
                "path": entry.get("path", ""),
                "local_path": local_path,
                "kind": entry.get("kind", ""),
                "classification": entry.get("classification", ""),
                "error": entry.get("error", "") or "",
                "magic_ok": mrow.get("magic_ok", ""),
                "size_bytes": mrow.get("size_bytes", ""),
                "magic": magic,
                "header_dword": dword,
                "root_cause": ROOT_CAUSE,
                "disposition": DISPOSITION,
                "defect_candidate": DEFECT_CANDIDATE
                if entry.get("classification") == "missing-invariant"
                else "src/catpart/header.py:46 (parse_header length guard; <32-byte buffer classified as crash by design)",
            }
        )
    rows.sort(key=lambda r: r["sha256"])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        with args.out.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            header = next(reader)
            if tuple(header) != COLUMNS:
                raise SystemExit(f"header mismatch: {header}")
            count = 0
            for line_no, row in enumerate(reader, 2):
                if len(row) != len(COLUMNS):
                    raise SystemExit(f"{args.out}:{line_no}: width {len(row)}")
                count += 1
        if count != 6:
            raise SystemExit(f"expected 6 rows, got {count}")
        print(f"ok: {args.out} ({count} rows)")
        return 0
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check is set")
    rows = build(args.corpus_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {args.out} ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
