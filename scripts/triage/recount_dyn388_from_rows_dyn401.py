#!/usr/bin/env python3
"""Independent recount of dyn-388 (ticket dyn-401), from source rows.

The dev frame is rebuilt from ``manifests/corpus-manifest.csv``
(``split == "dev"`` sorted by ``(sha256, local_path)``) and the six
committed shard CSVs ``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` are
re-read row by row. No aggregate published by dyn-388, dyn-372,
dyn-365 or dyn-176 feeds the derivation: published cells are joined
by ``(category, description)`` only after every derived value is
computed from the source rows, and a row is MATCH only when both
published cells equal the derived value.

dyn-388 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy materialized from
``origin/fleet/dyn-388-dyn372-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP
file, runtime JSONL or held-out v2 data is opened. The single
output is ``docs/evidence/data/dyn-401-dyn388-recount-checks.csv``.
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
COMMITTED_DYN388 = DATA_DIR / "dyn-388-dyn372-recount-checks.csv"
TMP_DYN388 = Path("/tmp/opencode/dyn401/dyn-388-checks.csv")
OUT_PATH = DATA_DIR / "dyn-401-dyn388-recount-checks.csv"
SHARDS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def digest_of(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            hasher.update(block)
    return hasher.hexdigest()


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def derive_values() -> tuple[dict[tuple[str, str], str], int, int, int]:
    manifest_digest = digest_of(MANIFEST_PATH)
    _, manifest_rows = read_rows(MANIFEST_PATH)
    dev_rows = sorted(
        (row for row in manifest_rows if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_hashes = [row["sha256"] for row in dev_rows]
    frame_sizes = {row["sha256"]: int(row["size_bytes"]) for row in dev_rows}
    frame_bytes = sum(int(row["size_bytes"]) for row in dev_rows)

    derived: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_digest,
        ("manifest", "manifest rows"): str(len(manifest_rows)),
        ("manifest", "dev rows"): str(len(dev_rows)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest_rows) - len(dev_rows)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_hashes))),
        ("frame", "dev frame sorted by sha256"): yes_no(
            frame_hashes == sorted(frame_hashes)
        ),
    }

    offsets: list[int] = []
    lengths: list[int] = []
    pooled_hashes: list[str] = []
    pooled_counts: Counter[str] = Counter()
    pooled_bytes = 0
    shard_hash_sets: list[set[str]] = []
    cursor = 0
    for label in SHARDS:
        header, shard_rows = read_rows(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
        hashes = [row["sha256"] for row in shard_rows]
        counts = Counter(row["status"] for row in shard_rows)
        shard_bytes = sum(int(row["size"]) for row in shard_rows)
        window = frame_hashes[cursor : cursor + len(shard_rows)]
        category = f"shard {label}"
        derived[(category, f"{label} header")] = ",".join(header)
        derived[(category, f"{label} offset")] = str(cursor)
        derived[(category, f"{label} rows")] = str(len(shard_rows))
        derived[(category, f"{label} bytes (sum of size cells)")] = str(shard_bytes)
        for status in STATUSES:
            derived[(category, f"{label} status {status}")] = str(counts[status])
        derived[(category, f"{label} unique sha256")] = str(len(set(hashes)))
        derived[(category, f"{label} sha sequence equals frame window")] = yes_no(
            hashes == window
        )
        derived[(category, f"{label} size cells equal manifest size_bytes")] = yes_no(
            all(frame_sizes.get(row["sha256"]) == int(row["size"]) for row in shard_rows)
        )
        derived[(category, f"{label} sha256 ascending within shard")] = yes_no(
            hashes == sorted(hashes)
        )
        derived[(category, f"{label} statuses outside shard vocabulary")] = str(
            sum(count for name, count in counts.items() if name not in STATUSES)
        )
        offsets.append(cursor)
        lengths.append(len(shard_rows))
        pooled_hashes.extend(hashes)
        pooled_counts.update(counts)
        pooled_bytes += shard_bytes
        shard_hash_sets.append(set(hashes))
        cursor += len(shard_rows)

    overlap = sum(
        len(shard_hash_sets[i] & shard_hash_sets[j])
        for i in range(len(shard_hash_sets))
        for j in range(i + 1, len(shard_hash_sets))
    )
    derived[("combined", "combined rows (sum of shard rows)")] = str(len(pooled_hashes))
    for status in STATUSES:
        derived[("combined", f"combined status {status}")] = str(pooled_counts[status])
    derived[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    derived[("combined", "combined unique sha256")] = str(len(set(pooled_hashes)))
    derived[("combined", "combined sha sequence equals full dev frame")] = yes_no(
        pooled_hashes == frame_hashes
    )
    derived[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    derived[("combined", "final window end")] = str(cursor)
    derived[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(count for name, count in pooled_counts.items() if name not in STATUSES)
    )

    everything_ok = (
        pooled_counts["ok"] == len(pooled_hashes)
        and all(pooled_counts[status] == 0 for status in STATUSES[1:])
        and pooled_bytes == frame_bytes
        and pooled_hashes == frame_hashes
    )
    summary_cells = {
        "shards": str(len(SHARDS)),
        "frame_rows": str(len(pooled_hashes)),
        "dev_rows": str(len(dev_rows)),
        "manifest_rows": str(len(manifest_rows)),
        "offsets": ";".join(str(offset) for offset in offsets),
        "shard_rows": ";".join(
            f"{label}={count}" for label, count in zip(SHARDS, lengths, strict=True)
        ),
        **{status: str(pooled_counts[status]) for status in STATUSES},
        "total_bytes": str(pooled_bytes),
        "all_ok": yes_no(everything_ok),
        "manifest_sha256": manifest_digest,
    }
    for cell_name, cell_value in summary_cells.items():
        key = ("dyn-176 summary", f"dyn-176 summary cell {cell_name} vs derived")
        derived[key] = cell_value
    return derived, len(pooled_hashes), pooled_counts["ok"], pooled_bytes


def load_published(path: Path) -> list[dict[str, str]]:
    header, rows = read_rows(path)
    if header != FIELDS:
        raise SystemExit(f"dyn-388 checks header is {header}, expected {FIELDS}")
    expected_ids = [f"C{index:04d}" for index in range(1, len(rows) + 1)]
    if [row["check_id"] for row in rows] != expected_ids:
        raise SystemExit("dyn-388 check_id sequence is not consecutive C0001..Cnnnn")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn388-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = args.dyn388_csv or (
        COMMITTED_DYN388 if COMMITTED_DYN388.is_file() else TMP_DYN388
    )
    if not source.is_file():
        print(f"dyn-388 checks CSV not found at {source}", file=sys.stderr)
        return 2

    published = load_published(source)
    derived, total_rows, total_ok, total_bytes = derive_values()

    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-388 row: {key[0]} / {key[1]}")
        mine = derived[key]
        verdict = (
            "MATCH" if row["expected"] == mine and row["observed"] == mine else "MISMATCH"
        )
        records.append(
            {
                "check_id": f"C{len(records) + 1:04d}",
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": mine,
                "result": verdict,
            }
        )

    mismatches = sum(1 for record in records if record["result"] != "MATCH")
    if args.check:
        _, committed = read_rows(args.out)
        if committed != records:
            print(f"check: committed {args.out} differs", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)

    published_match = sum(1 for row in published if row["result"] == "MATCH")
    print(
        f"dyn388={len(published)} rows sha256={digest_of(source)} "
        f"MATCH={published_match}"
    )
    print(f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}")
    print(f"combined: rows={total_rows} ok={total_ok} bytes={total_bytes}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
