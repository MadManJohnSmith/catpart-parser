#!/usr/bin/env python3
"""Independent recount of dyn-529 (ticket dyn-539-dyn529-recount).

Every checked value is derived again from committed rows only. The
dev frame is rebuilt from ``manifests/corpus-manifest.csv`` by
keeping ``split == "dev"`` rows sorted by ``(sha256, local_path)``,
and shards ``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` are re-read
one by one, aligned positionally against successive frame windows
and cell-by-cell against manifest ``size_bytes``. No published
aggregate from dyn-529 (nor from dyn-515/dyn-176) enters the
derivation; the dyn-529 checks CSV is opened only afterwards and
joined by ``(category, description)``, with MATCH requiring both
its ``expected`` and ``observed`` to equal the derived value. A
source sha256 different from the anchor warns but still recounts,
so a tampered copy surfaces as MISMATCH rows instead of aborting.

dyn-529 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy taken from
``origin/fleet/dyn-529-dyn515-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP,
runtime JSONL or held-out v2 data is opened. The single output is
``docs/evidence/data/dyn-539-dyn529-recount-checks.csv``; no dyn-529
artifact is edited.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs" / "evidence" / "data"
MANIFEST_PATH = ROOT / "manifests" / "corpus-manifest.csv"
COMMITTED = DATA_DIR / "dyn-529-dyn515-recount-checks.csv"
TMP_SOURCE = Path("/tmp/opencode/dyn539/dyn529-checks.csv")
OUT_PATH = DATA_DIR / "dyn-539-dyn529-recount-checks.csv"
ANCHOR_SHA256 = "3db4b9537df9cff7f5e27cbd4862e56696a6f09365f5f096c21cb733ebcece3c"
SHARD_LABELS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def derive_from_rows() -> tuple[dict[tuple[str, str], str], int, int, int]:
    manifest_sha256 = sha256_of(MANIFEST_PATH)
    _, manifest_rows = read_csv(MANIFEST_PATH)
    frame_rows = sorted(
        (row for row in manifest_rows if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_hashes = [row["sha256"] for row in frame_rows]
    frame_total_bytes = sum(int(row["size_bytes"]) for row in frame_rows)
    derived: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_sha256,
        ("manifest", "manifest rows"): str(len(manifest_rows)),
        ("manifest", "dev rows"): str(len(frame_rows)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest_rows) - len(frame_rows)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_total_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_hashes))),
        ("frame", "dev frame sorted by sha256"): yes_no(
            frame_hashes == sorted(frame_hashes)
        ),
    }
    pooled_hashes: list[str] = []
    pooled_statuses: Counter[str] = Counter()
    pooled_bytes = 0
    shard_hash_sets: list[set[str]] = []
    offsets: list[int] = []
    shard_lengths: list[int] = []
    for label in SHARD_LABELS:
        start = len(pooled_hashes)
        header, shard_rows = read_csv(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
        window = frame_rows[start : start + len(shard_rows)]
        shard_hashes = [row["sha256"] for row in shard_rows]
        status_counts: Counter[str] = Counter(row["status"] for row in shard_rows)
        shard_bytes = sum(int(row["size"]) for row in shard_rows)
        category = f"shard {label}"
        derived[(category, f"{label} header")] = ",".join(header)
        derived[(category, f"{label} offset")] = str(start)
        derived[(category, f"{label} rows")] = str(len(shard_rows))
        derived[(category, f"{label} bytes (sum of size cells)")] = str(shard_bytes)
        for status in STATUSES:
            derived[(category, f"{label} status {status}")] = str(status_counts[status])
        derived[(category, f"{label} unique sha256")] = str(len(set(shard_hashes)))
        derived[(category, f"{label} sha sequence equals frame window")] = yes_no(
            shard_hashes == [row["sha256"] for row in window]
        )
        derived[(category, f"{label} size cells equal manifest size_bytes")] = yes_no(
            len(window) == len(shard_rows)
            and all(
                int(shard_row["size"]) == int(frame_row["size_bytes"])
                for shard_row, frame_row in zip(shard_rows, window)
            )
        )
        derived[(category, f"{label} sha256 ascending within shard")] = yes_no(
            shard_hashes == sorted(shard_hashes)
        )
        derived[(category, f"{label} statuses outside shard vocabulary")] = str(
            sum(count for name, count in status_counts.items() if name not in STATUSES)
        )
        offsets.append(start)
        shard_lengths.append(len(shard_rows))
        pooled_hashes.extend(shard_hashes)
        pooled_statuses.update(status_counts)
        pooled_bytes += shard_bytes
        shard_hash_sets.append(set(shard_hashes))
    overlap = sum(
        len(shard_hash_sets[i] & shard_hash_sets[j])
        for i in range(len(shard_hash_sets))
        for j in range(i + 1, len(shard_hash_sets))
    )
    derived[("combined", "combined rows (sum of shard rows)")] = str(len(pooled_hashes))
    for status in STATUSES:
        derived[("combined", f"combined status {status}")] = str(
            pooled_statuses[status]
        )
    derived[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    derived[("combined", "combined unique sha256")] = str(len(set(pooled_hashes)))
    derived[("combined", "combined sha sequence equals full dev frame")] = yes_no(
        pooled_hashes == frame_hashes
    )
    derived[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    derived[("combined", "final window end")] = str(len(pooled_hashes))
    derived[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(count for name, count in pooled_statuses.items() if name not in STATUSES)
    )
    summary_cells = {
        "shards": str(len(SHARD_LABELS)),
        "frame_rows": str(len(pooled_hashes)),
        "dev_rows": str(len(frame_rows)),
        "manifest_rows": str(len(manifest_rows)),
        "offsets": ";".join(str(value) for value in offsets),
        "shard_rows": ";".join(
            f"{label}={length}" for label, length in zip(SHARD_LABELS, shard_lengths)
        ),
        **{status: str(pooled_statuses[status]) for status in STATUSES},
        "total_bytes": str(pooled_bytes),
        "all_ok": yes_no(
            pooled_statuses["ok"] == len(pooled_hashes)
            and all(pooled_statuses[status] == 0 for status in STATUSES[1:])
            and pooled_bytes == frame_total_bytes
            and pooled_hashes == frame_hashes
        ),
        "manifest_sha256": manifest_sha256,
    }
    for cell, value in summary_cells.items():
        derived[("dyn-176 summary", f"dyn-176 summary cell {cell} vs derived")] = value
    return derived, len(pooled_hashes), pooled_statuses["ok"], pooled_bytes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn529-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()
    source = args.dyn529_csv or (COMMITTED if COMMITTED.is_file() else TMP_SOURCE)
    if not source.is_file():
        print(f"dyn-529 checks CSV not found at {source}", file=sys.stderr)
        return 2
    source_sha256 = sha256_of(source)
    if source_sha256 != ANCHOR_SHA256:
        print(
            f"warning: dyn-529 checks sha256 differs from anchor: {source}",
            file=sys.stderr,
        )
    header, published = read_csv(source)
    if header != FIELDS:
        raise SystemExit(f"dyn-529 checks header is {header}, expected {FIELDS}")
    expected_ids = [f"C{index:04d}" for index in range(1, len(published) + 1)]
    if [row["check_id"] for row in published] != expected_ids:
        raise SystemExit("dyn-529 check_id sequence is not consecutive C0001..Cnnnn")
    derived, total_rows, total_ok, total_bytes = derive_from_rows()
    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-529 row: {key[0]} / {key[1]}")
        value = derived[key]
        records.append(
            {
                "check_id": f"C{len(records) + 1:04d}",
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": value,
                "result": "MATCH"
                if row["expected"] == value and row["observed"] == value
                else "MISMATCH",
            }
        )
    mismatches = sum(1 for record in records if record["result"] != "MATCH")
    if args.check:
        _, committed_rows = read_csv(args.out)
        if committed_rows != records:
            print(f"check: committed {args.out} differs", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)
    published_match = sum(1 for row in published if row["result"] == "MATCH")
    print(
        f"dyn529={len(published)} rows sha256={source_sha256} MATCH={published_match}"
    )
    print(
        f"checks={len(records)} matches={len(records) - mismatches} "
        f"mismatches={mismatches}"
    )
    print(f"combined: rows={total_rows} ok={total_ok} bytes={total_bytes}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
