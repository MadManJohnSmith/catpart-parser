#!/usr/bin/env python3
"""Independent recount of dyn-372 (ticket dyn-388), from source rows.

The dev frame is rebuilt from ``manifests/corpus-manifest.csv``
(``split == "dev"`` sorted by ``(sha256, local_path)``) and the six
committed shard CSVs ``dyn-149-full-shard-s1.csv`` .. ``s6.csv``
are re-read row by row. No aggregate published by dyn-372, dyn-365
or dyn-176 feeds the derivation: their published cells are joined
by ``(category, description)`` only after every derived value is
computed from the source rows, and a row is MATCH only when both
published cells equal the derived value.

dyn-372 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy materialized from
``origin/fleet/dyn-372-dyn365-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP
file, runtime JSONL or held-out v2 data is opened. The single
output is ``docs/evidence/data/dyn-388-dyn372-recount-checks.csv``.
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
COMMITTED_DYN372 = DATA_DIR / "dyn-372-dyn365-recount-checks.csv"
TMP_DYN372 = Path("/tmp/opencode/dyn388/dyn-372-checks.csv")
OUT_PATH = DATA_DIR / "dyn-388-dyn372-recount-checks.csv"
SHARDS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def rows_of(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def flag(value: bool) -> str:
    return "yes" if value else "no"


def derive() -> tuple[dict[tuple[str, str], str], int, int, int]:
    manifest_digest = file_sha256(MANIFEST_PATH)
    _, manifest = rows_of(MANIFEST_PATH)
    dev = sorted(
        (row for row in manifest if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    dev_hashes = [row["sha256"] for row in dev]
    dev_size = {row["sha256"]: int(row["size_bytes"]) for row in dev}
    dev_bytes = sum(int(row["size_bytes"]) for row in dev)

    values: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_digest,
        ("manifest", "manifest rows"): str(len(manifest)),
        ("manifest", "dev rows"): str(len(dev)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest) - len(dev)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(dev_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(dev_hashes))),
        ("frame", "dev frame sorted by sha256"): flag(
            dev_hashes == sorted(dev_hashes)
        ),
    }

    starts: list[int] = []
    lengths: list[int] = []
    pooled: list[str] = []
    pooled_counts: Counter[str] = Counter()
    pooled_bytes = 0
    seen_hashes: list[set[str]] = []
    cursor = 0
    for label in SHARDS:
        header, shard = rows_of(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
        hashes = [row["sha256"] for row in shard]
        counts = Counter(row["status"] for row in shard)
        nbytes = sum(int(row["size"]) for row in shard)
        window = dev_hashes[cursor : cursor + len(shard)]
        cat = f"shard {label}"
        values[(cat, f"{label} header")] = ",".join(header)
        values[(cat, f"{label} offset")] = str(cursor)
        values[(cat, f"{label} rows")] = str(len(shard))
        values[(cat, f"{label} bytes (sum of size cells)")] = str(nbytes)
        for status in STATUSES:
            values[(cat, f"{label} status {status}")] = str(counts[status])
        values[(cat, f"{label} unique sha256")] = str(len(set(hashes)))
        values[(cat, f"{label} sha sequence equals frame window")] = flag(
            hashes == window
        )
        values[(cat, f"{label} size cells equal manifest size_bytes")] = flag(
            all(dev_size.get(row["sha256"]) == int(row["size"]) for row in shard)
        )
        values[(cat, f"{label} sha256 ascending within shard")] = flag(
            hashes == sorted(hashes)
        )
        values[(cat, f"{label} statuses outside shard vocabulary")] = str(
            sum(n for name, n in counts.items() if name not in STATUSES)
        )
        starts.append(cursor)
        lengths.append(len(shard))
        pooled.extend(hashes)
        pooled_counts.update(counts)
        pooled_bytes += nbytes
        seen_hashes.append(set(hashes))
        cursor += len(shard)

    overlap = sum(
        len(seen_hashes[i] & seen_hashes[j])
        for i in range(len(seen_hashes))
        for j in range(i + 1, len(seen_hashes))
    )
    values[("combined", "combined rows (sum of shard rows)")] = str(len(pooled))
    for status in STATUSES:
        values[("combined", f"combined status {status}")] = str(
            pooled_counts[status]
        )
    values[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    values[("combined", "combined unique sha256")] = str(len(set(pooled)))
    values[("combined", "combined sha sequence equals full dev frame")] = flag(
        pooled == dev_hashes
    )
    values[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    values[("combined", "final window end")] = str(cursor)
    values[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(n for name, n in pooled_counts.items() if name not in STATUSES)
    )

    everything_ok = (
        pooled_counts["ok"] == len(pooled)
        and all(pooled_counts[s] == 0 for s in STATUSES[1:])
        and pooled_bytes == dev_bytes
        and pooled == dev_hashes
    )
    summary = {
        "shards": str(len(SHARDS)),
        "frame_rows": str(len(pooled)),
        "dev_rows": str(len(dev)),
        "manifest_rows": str(len(manifest)),
        "offsets": ";".join(str(value) for value in starts),
        "shard_rows": ";".join(
            f"{label}={count}"
            for label, count in zip(SHARDS, lengths, strict=True)
        ),
        **{status: str(pooled_counts[status]) for status in STATUSES},
        "total_bytes": str(pooled_bytes),
        "all_ok": flag(everything_ok),
        "manifest_sha256": manifest_digest,
    }
    for name, value in summary.items():
        values[("dyn-176 summary", f"dyn-176 summary cell {name} vs derived")] = value
    return values, len(pooled), pooled_counts["ok"], pooled_bytes


def published_rows(path: Path) -> list[dict[str, str]]:
    header, rows = rows_of(path)
    if header != FIELDS:
        raise SystemExit(f"dyn-372 checks header is {header}, expected {FIELDS}")
    wanted = [f"C{index:04d}" for index in range(1, len(rows) + 1)]
    if [row["check_id"] for row in rows] != wanted:
        raise SystemExit("dyn-372 check_id sequence is not consecutive C0001..Cnnnn")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn372-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = args.dyn372_csv or (
        COMMITTED_DYN372 if COMMITTED_DYN372.is_file() else TMP_DYN372
    )
    if not source.is_file():
        print(f"dyn-372 checks CSV not found at {source}", file=sys.stderr)
        return 2

    published = published_rows(source)
    derived, total_rows, total_ok, total_bytes = derive()

    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-372 row: {key[0]} / {key[1]}")
        mine = derived[key]
        verdict = (
            "MATCH"
            if row["expected"] == mine and row["observed"] == mine
            else "MISMATCH"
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

    bad = sum(1 for record in records if record["result"] != "MATCH")
    if args.check:
        _, committed = rows_of(args.out)
        if committed != records:
            print(f"check: committed {args.out} differs", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)

    published_ok = sum(1 for row in published if row["result"] == "MATCH")
    print(
        f"dyn372={len(published)} rows sha256={file_sha256(source)} "
        f"MATCH={published_ok}"
    )
    print(f"checks={len(records)} matches={len(records) - bad} mismatches={bad}")
    print(f"combined: rows={total_rows} ok={total_ok} bytes={total_bytes}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
