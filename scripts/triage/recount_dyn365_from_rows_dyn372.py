#!/usr/bin/env python3
"""Independent recount of dyn-365 (ticket dyn-372), from source rows.

The dev frame is rebuilt from ``manifests/corpus-manifest.csv``
(rows with ``split == "dev"`` sorted by ``(sha256, local_path)``)
and the six committed shard CSVs ``dyn-149-full-shard-s1.csv`` ..
``s6.csv`` are counted and summed again row by row. No aggregate
published by dyn-365 (or dyn-349, dyn-339, dyn-324, dyn-176) feeds
the derivation: the published ``expected``/``observed`` cells of
dyn-365 are joined only after every value has been derived, and a
row is MATCH only when both cells equal the derived value.

dyn-365 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy materialized from
``origin/fleet/dyn-365-dyn349-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP
file, runtime JSONL or held-out v2 data is opened. The single
output is ``docs/evidence/data/dyn-372-dyn365-recount-checks.csv``.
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
COMMITTED_DYN365 = DATA_DIR / "dyn-365-dyn349-recount-checks.csv"
TMP_DYN365 = Path("/tmp/opencode/dyn372/dyn-365-dyn349-recount-checks.csv")
OUT_PATH = DATA_DIR / "dyn-372-dyn365-recount-checks.csv"
SHARD_LABELS = ("s1", "s2", "s3", "s4", "s5", "s6")
ALLOWED_STATUSES = ("ok", "size", "sha", "missing", "unreadable")
CHECK_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def derive_values() -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    manifest_digest = sha256_of(MANIFEST_PATH)
    _, manifest_rows = read_csv(MANIFEST_PATH)
    dev_frame = sorted(
        (row for row in manifest_rows if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_hashes = [row["sha256"] for row in dev_frame]
    frame_sizes: dict[str, int] = {}
    for row in dev_frame:
        frame_sizes[row["sha256"]] = int(row["size_bytes"])
    frame_total_bytes = sum(frame_sizes[row["sha256"]] for row in dev_frame)

    derived: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_digest,
        ("manifest", "manifest rows"): str(len(manifest_rows)),
        ("manifest", "dev rows"): str(len(dev_frame)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest_rows) - len(dev_frame)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_total_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_hashes))),
        ("frame", "dev frame sorted by sha256"): yes_no(
            frame_hashes == sorted(frame_hashes)
        ),
    }

    shard_offsets: list[int] = []
    shard_row_counts: list[int] = []
    pooled_hashes: list[str] = []
    pooled_statuses: Counter[str] = Counter()
    pooled_bytes = 0
    earlier_hash_sets: list[set[str]] = []

    cursor = 0
    for label in SHARD_LABELS:
        header, rows = read_csv(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
        hashes = [row["sha256"] for row in rows]
        status_counts: Counter[str] = Counter(row["status"] for row in rows)
        shard_bytes = sum(int(row["size"]) for row in rows)
        frame_window = frame_hashes[cursor : cursor + len(rows)]

        derived[(f"shard {label}", f"{label} header")] = ",".join(header)
        derived[(f"shard {label}", f"{label} offset")] = str(cursor)
        derived[(f"shard {label}", f"{label} rows")] = str(len(rows))
        derived[(f"shard {label}", f"{label} bytes (sum of size cells)")] = str(
            shard_bytes
        )
        for status in ALLOWED_STATUSES:
            derived[(f"shard {label}", f"{label} status {status}")] = str(
                status_counts[status]
            )
        derived[(f"shard {label}", f"{label} unique sha256")] = str(
            len(set(hashes))
        )
        derived[
            (f"shard {label}", f"{label} sha sequence equals frame window")
        ] = yes_no(hashes == frame_window)
        derived[
            (f"shard {label}", f"{label} size cells equal manifest size_bytes")
        ] = yes_no(
            all(frame_sizes.get(row["sha256"]) == int(row["size"]) for row in rows)
        )
        derived[
            (f"shard {label}", f"{label} sha256 ascending within shard")
        ] = yes_no(hashes == sorted(hashes))
        derived[
            (f"shard {label}", f"{label} statuses outside shard vocabulary")
        ] = str(
            sum(n for name, n in status_counts.items() if name not in ALLOWED_STATUSES)
        )

        shard_offsets.append(cursor)
        shard_row_counts.append(len(rows))
        pooled_hashes.extend(hashes)
        pooled_statuses.update(status_counts)
        pooled_bytes += shard_bytes
        earlier_hash_sets.append(set(hashes))
        cursor += len(rows)

    overlap_total = 0
    for i in range(len(earlier_hash_sets)):
        for j in range(i + 1, len(earlier_hash_sets)):
            overlap_total += len(earlier_hash_sets[i] & earlier_hash_sets[j])

    derived[("combined", "combined rows (sum of shard rows)")] = str(
        len(pooled_hashes)
    )
    for status in ALLOWED_STATUSES:
        derived[("combined", f"combined status {status}")] = str(
            pooled_statuses[status]
        )
    derived[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    derived[("combined", "combined unique sha256")] = str(len(set(pooled_hashes)))
    derived[("combined", "combined sha sequence equals full dev frame")] = yes_no(
        pooled_hashes == frame_hashes
    )
    derived[("combined", "pairwise cross-shard sha overlap")] = str(overlap_total)
    derived[("combined", "final window end")] = str(cursor)
    derived[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(
            n
            for name, n in pooled_statuses.items()
            if name not in ALLOWED_STATUSES
        )
    )

    all_ok = (
        pooled_statuses["ok"] == len(pooled_hashes)
        and all(pooled_statuses[s] == 0 for s in ALLOWED_STATUSES[1:])
        and pooled_bytes == frame_total_bytes
        and pooled_hashes == frame_hashes
    )
    summary_derived = {
        "shards": str(len(SHARD_LABELS)),
        "frame_rows": str(len(pooled_hashes)),
        "dev_rows": str(len(dev_frame)),
        "manifest_rows": str(len(manifest_rows)),
        "offsets": ";".join(str(offset) for offset in shard_offsets),
        "shard_rows": ";".join(
            f"{label}={count}"
            for label, count in zip(SHARD_LABELS, shard_row_counts, strict=True)
        ),
        **{status: str(pooled_statuses[status]) for status in ALLOWED_STATUSES},
        "total_bytes": str(pooled_bytes),
        "all_ok": yes_no(all_ok),
        "manifest_sha256": manifest_digest,
    }
    for cell_name, cell_value in summary_derived.items():
        derived[
            ("dyn-176 summary", f"dyn-176 summary cell {cell_name} vs derived")
        ] = cell_value

    totals = {
        "rows": len(pooled_hashes),
        "ok": pooled_statuses["ok"],
        "bytes": pooled_bytes,
    }
    return derived, totals


def load_published(path: Path) -> list[dict[str, str]]:
    header, rows = read_csv(path)
    if header != CHECK_FIELDS:
        raise SystemExit(f"dyn-365 checks header is {header}, expected {CHECK_FIELDS}")
    expected_ids = [f"C{index:04d}" for index in range(1, len(rows) + 1)]
    if [row["check_id"] for row in rows] != expected_ids:
        raise SystemExit("dyn-365 check_id sequence is not consecutive C0001..Cnnnn")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn365-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = args.dyn365_csv or (
        COMMITTED_DYN365 if COMMITTED_DYN365.is_file() else TMP_DYN365
    )
    if not source.is_file():
        print(f"dyn-365 checks CSV not found at {source}", file=sys.stderr)
        return 2

    published = load_published(source)
    derived, totals = derive_values()

    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-365 row: {key[0]} / {key[1]}")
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

    mismatch_count = sum(1 for record in records if record["result"] != "MATCH")
    if args.check:
        _, committed = read_csv(args.out)
        if committed != records:
            print(
                f"check: committed {args.out} differs from recomputation",
                file=sys.stderr,
            )
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
            writer.writeheader()
            writer.writerows(records)

    published_match_count = sum(1 for row in published if row["result"] == "MATCH")
    print(
        f"dyn365={len(published)} rows sha256={sha256_of(source)} "
        f"MATCH={published_match_count}"
    )
    print(
        f"checks={len(records)} matches={len(records) - mismatch_count} "
        f"mismatches={mismatch_count}"
    )
    print(f"combined: rows={totals['rows']} ok={totals['ok']} bytes={totals['bytes']}")
    return 1 if mismatch_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
