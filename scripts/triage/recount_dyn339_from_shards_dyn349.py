#!/usr/bin/env python3
"""Independent recount of dyn-339's recount of dyn-324/dyn-312.

Ticket ``dyn-349-dyn339-recount``. Every checked value is re-derived
row by row: the dev frame is rebuilt from
``manifests/corpus-manifest.csv`` (``split == "dev"`` sorted by
``(sha256, local_path)``) and the six committed shard CSVs
``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` are counted and summed
again. No aggregate published by dyn-339 (or dyn-324, dyn-312,
dyn-304, dyn-149, dyn-176) feeds the derivation; published
``expected`` and ``observed`` cells are joined only afterwards, per
check row.

dyn-339 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy materialized from
``origin/fleet/dyn-339-dyn324-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP file,
runtime JSONL or held-out v2 data is opened, and no dyn-339/dyn-324
artifact is written. The single output is
``docs/evidence/data/dyn-349-dyn339-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
COMMITTED_DYN339 = DATA / "dyn-339-dyn324-recount-checks.csv"
TMP_DYN339 = Path("/tmp/opencode/dyn349/dyn-339-dyn324-recount-checks.csv")
OUT = DATA / "dyn-349-dyn339-recount-checks.csv"
SHARDS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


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


def yn(flag: bool) -> str:
    return "yes" if flag else "no"


def derive() -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    manifest_hash = sha256_of(MANIFEST)
    _, manifest_rows = read_csv(MANIFEST)
    frame = sorted(
        (row for row in manifest_rows if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_hashes = [row["sha256"] for row in frame]
    frame_sizes = {row["sha256"]: int(row["size_bytes"]) for row in frame}
    frame_bytes = sum(int(row["size_bytes"]) for row in frame)

    derived: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_hash,
        ("manifest", "manifest rows"): str(len(manifest_rows)),
        ("manifest", "dev rows"): str(len(frame)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest_rows) - len(frame)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_hashes))),
        ("frame", "dev frame sorted by sha256"): yn(
            frame_hashes == sorted(frame_hashes)
        ),
    }

    pooled_hashes: list[str] = []
    pooled_statuses: Counter[str] = Counter()
    pooled_bytes = 0
    cursor = 0
    offsets: list[int] = []
    per_shard_counts: list[str] = []
    per_shard_hash_sets: list[set[str]] = []

    for name in SHARDS:
        header, rows = read_csv(DATA / f"dyn-149-full-shard-{name}.csv")
        hashes = [row["sha256"] for row in rows]
        counts = Counter(row["status"] for row in rows)
        shard_bytes = sum(int(row["size"]) for row in rows)
        window = frame_hashes[cursor : cursor + len(rows)]
        offsets.append(cursor)
        per_shard_counts.append(f"{name}={len(rows)}")
        per_shard_hash_sets.append(set(hashes))
        derived[(f"shard {name}", f"{name} header")] = ",".join(header)
        derived[(f"shard {name}", f"{name} offset")] = str(cursor)
        derived[(f"shard {name}", f"{name} rows")] = str(len(rows))
        derived[(f"shard {name}", f"{name} bytes (sum of size cells)")] = str(
            shard_bytes
        )
        for status in STATUSES:
            derived[(f"shard {name}", f"{name} status {status}")] = str(counts[status])
        derived[(f"shard {name}", f"{name} unique sha256")] = str(len(set(hashes)))
        derived[(f"shard {name}", f"{name} sha sequence equals frame window")] = yn(
            hashes == window
        )
        derived[(f"shard {name}", f"{name} size cells equal manifest size_bytes")] = yn(
            all(frame_sizes.get(row["sha256"]) == int(row["size"]) for row in rows)
        )
        derived[(f"shard {name}", f"{name} sha256 ascending within shard")] = yn(
            hashes == sorted(hashes)
        )
        derived[(f"shard {name}", f"{name} statuses outside shard vocabulary")] = str(
            sum(n for label, n in counts.items() if label not in STATUSES)
        )
        pooled_hashes.extend(hashes)
        pooled_statuses.update(counts)
        pooled_bytes += shard_bytes
        cursor += len(rows)

    overlap = sum(
        len(per_shard_hash_sets[i] & per_shard_hash_sets[j])
        for i in range(len(per_shard_hash_sets))
        for j in range(i + 1, len(per_shard_hash_sets))
    )
    derived[("combined", "combined rows (sum of shard rows)")] = str(len(pooled_hashes))
    for status in STATUSES:
        derived[("combined", f"combined status {status}")] = str(pooled_statuses[status])
    derived[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    derived[("combined", "combined unique sha256")] = str(len(set(pooled_hashes)))
    derived[("combined", "combined sha sequence equals full dev frame")] = yn(
        pooled_hashes == frame_hashes
    )
    derived[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    derived[("combined", "final window end")] = str(cursor)
    derived[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(n for label, n in pooled_statuses.items() if label not in STATUSES)
    )

    clean = (
        pooled_statuses["ok"] == len(pooled_hashes)
        and all(pooled_statuses[s] == 0 for s in STATUSES[1:])
        and pooled_bytes == frame_bytes
        and pooled_hashes == frame_hashes
    )
    summary_cells = {
        "shards": str(len(SHARDS)),
        "frame_rows": str(len(pooled_hashes)),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest_rows)),
        "offsets": ";".join(str(o) for o in offsets),
        "shard_rows": ";".join(per_shard_counts),
        **{s: str(pooled_statuses[s]) for s in STATUSES},
        "total_bytes": str(pooled_bytes),
        "all_ok": yn(clean),
        "manifest_sha256": manifest_hash,
    }
    for field, cell in summary_cells.items():
        derived[("dyn-176 summary", f"dyn-176 summary cell {field} vs derived")] = cell

    totals = {
        "rows": len(pooled_hashes),
        "ok": pooled_statuses["ok"],
        "bytes": pooled_bytes,
    }
    return derived, totals


def load_published(path: Path) -> list[dict[str, str]]:
    header, rows = read_csv(path)
    if header != FIELDS:
        raise SystemExit(f"dyn-339 checks header is {header}, expected {FIELDS}")
    ids = [row["check_id"] for row in rows]
    if ids != [f"C{i:04d}" for i in range(1, len(rows) + 1)]:
        raise SystemExit("dyn-339 check_id sequence is not consecutive C0001..Cnnnn")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn339-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = args.dyn339_csv or (
        COMMITTED_DYN339 if COMMITTED_DYN339.is_file() else TMP_DYN339
    )
    if not source.is_file():
        print(f"dyn-339 checks CSV not found at {source}", file=sys.stderr)
        return 2
    published = load_published(source)
    derived, totals = derive()

    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-339 row: {key[0]} / {key[1]}")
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

    mismatches = sum(1 for record in records if record["result"] != "MATCH")
    if args.check:
        _, committed = read_csv(args.out)
        if committed != records:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)

    published_matches = sum(1 for row in published if row["result"] == "MATCH")
    print(f"dyn339={len(published)} rows sha256={sha256_of(source)} MATCH={published_matches}")
    print(f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}")
    print(f"combined: rows={totals['rows']} ok={totals['ok']} bytes={totals['bytes']}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
