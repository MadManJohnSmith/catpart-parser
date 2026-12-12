#!/usr/bin/env python3
"""Independent recount of dyn-312's recount of dyn-304/dyn-292/dyn-149/dyn-176.

Ticket ``dyn-324-dyn312-recount``. Every value is re-derived by counting
and summing rows: the dev frame is rebuilt from
``manifests/corpus-manifest.csv`` (``split == "dev"``, ordered by
``(sha256, local_path)``) and the six shard CSVs
``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` are read row by row. No
published total or summary cell from dyn-312 (or dyn-304/dyn-292/
dyn-149/dyn-176) feeds the derivation; published values are only joined
afterwards, row by row, against this recount's checks CSV via both its
``expected`` and ``observed`` cells.

dyn-312 was not yet merged into the base branch, so its checks CSV is
read from a copy materialized with ``git show`` from
``origin/fleet/dyn-312-dyn304-recount`` (or from its committed path once
merged). Only committed CSVs are read: no corpus payload, STEP file,
runtime JSONL or held-out v2 data is opened, and no dyn-312/dyn-304
artifact is written. The single output is
``docs/evidence/data/dyn-324-dyn312-recount-checks.csv``.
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
COMMITTED_DYN312 = DATA / "dyn-312-dyn304-recount-checks.csv"
TMP_DYN312 = Path("/tmp/opencode/dyn324/dyn-312-dyn304-recount-checks.csv")
OUT = DATA / "dyn-324-dyn312-recount-checks.csv"
SHARD_NAMES = ("s1", "s2", "s3", "s4", "s5", "s6")
VOCABULARY = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def rows_of(path: Path) -> tuple[list[str], list[dict[str, str]]]:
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


def derive_from_rows() -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    """Recompute every quantity dyn-312 checked, straight from the rows."""
    manifest_sha = digest_of(MANIFEST)
    _, manifest = rows_of(MANIFEST)
    frame = sorted(
        (row for row in manifest if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_sha = [row["sha256"] for row in frame]
    frame_size = {row["sha256"]: int(row["size_bytes"]) for row in frame}
    frame_bytes = sum(frame_size.values())

    values: dict[tuple[str, str], str] = {}
    values[("manifest", "manifest file sha256")] = manifest_sha
    values[("manifest", "manifest rows")] = str(len(manifest))
    values[("manifest", "dev rows")] = str(len(frame))
    values[("manifest", "non-dev rows (manifest minus dev)")] = str(
        len(manifest) - len(frame)
    )
    values[("frame", "dev frame bytes (sum of size_bytes)")] = str(frame_bytes)
    values[("frame", "dev frame unique sha256")] = str(len(set(frame_sha)))
    values[("frame", "dev frame sorted by sha256")] = yes_no(
        frame_sha == sorted(frame_sha)
    )

    pooled_sha: list[str] = []
    pooled_status: Counter[str] = Counter()
    pooled_bytes = 0
    cursor = 0
    offsets: list[int] = []
    shard_row_counts: list[str] = []
    per_shard_sha: list[set[str]] = []
    for name in SHARD_NAMES:
        header, shard_rows = rows_of(DATA / f"dyn-149-full-shard-{name}.csv")
        sha_seq = [row["sha256"] for row in shard_rows]
        counts = Counter(row["status"] for row in shard_rows)
        shard_bytes = sum(int(row["size"]) for row in shard_rows)
        offsets.append(cursor)
        shard_row_counts.append(f"{name}={len(shard_rows)}")
        per_shard_sha.append(set(sha_seq))
        values[(f"shard {name}", f"{name} header")] = ",".join(header)
        values[(f"shard {name}", f"{name} offset")] = str(cursor)
        values[(f"shard {name}", f"{name} rows")] = str(len(shard_rows))
        values[(f"shard {name}", f"{name} bytes (sum of size cells)")] = str(
            shard_bytes
        )
        for label in VOCABULARY:
            values[(f"shard {name}", f"{name} status {label}")] = str(counts[label])
        values[(f"shard {name}", f"{name} unique sha256")] = str(len(set(sha_seq)))
        values[(f"shard {name}", f"{name} sha sequence equals frame window")] = (
            yes_no(sha_seq == frame_sha[cursor : cursor + len(shard_rows)])
        )
        values[(f"shard {name}", f"{name} size cells equal manifest size_bytes")] = (
            yes_no(
                all(
                    frame_size.get(row["sha256"]) == int(row["size"])
                    for row in shard_rows
                )
            )
        )
        values[(f"shard {name}", f"{name} sha256 ascending within shard")] = yes_no(
            sha_seq == sorted(sha_seq)
        )
        values[(f"shard {name}", f"{name} statuses outside shard vocabulary")] = str(
            sum(count for label, count in counts.items() if label not in VOCABULARY)
        )
        pooled_sha.extend(sha_seq)
        pooled_status.update(counts)
        pooled_bytes += shard_bytes
        cursor += len(shard_rows)

    cross_overlap = sum(
        len(per_shard_sha[i] & per_shard_sha[j])
        for i in range(len(per_shard_sha))
        for j in range(i + 1, len(per_shard_sha))
    )
    values[("combined", "combined rows (sum of shard rows)")] = str(len(pooled_sha))
    for label in VOCABULARY:
        values[("combined", f"combined status {label}")] = str(pooled_status[label])
    values[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    values[("combined", "combined unique sha256")] = str(len(set(pooled_sha)))
    values[("combined", "combined sha sequence equals full dev frame")] = yes_no(
        pooled_sha == frame_sha
    )
    values[("combined", "pairwise cross-shard sha overlap")] = str(cross_overlap)
    values[("combined", "final window end")] = str(cursor)
    values[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(count for label, count in pooled_status.items() if label not in VOCABULARY)
    )

    clean = (
        pooled_status["ok"] == len(pooled_sha)
        and all(pooled_status[label] == 0 for label in VOCABULARY[1:])
        and pooled_bytes == frame_bytes
        and pooled_sha == frame_sha
    )
    summary = {
        "shards": str(len(SHARD_NAMES)),
        "frame_rows": str(len(pooled_sha)),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest)),
        "offsets": ";".join(str(offset) for offset in offsets),
        "shard_rows": ";".join(shard_row_counts),
        **{label: str(pooled_status[label]) for label in VOCABULARY},
        "total_bytes": str(pooled_bytes),
        "all_ok": yes_no(clean),
        "manifest_sha256": manifest_sha,
    }
    for field, cell in summary.items():
        values[("dyn-176 summary", f"dyn-176 summary cell {field} vs derived")] = cell

    totals = {"rows": len(pooled_sha), "ok": pooled_status["ok"], "bytes": pooled_bytes}
    return values, totals


def load_dyn312(path: Path) -> list[dict[str, str]]:
    header, rows = rows_of(path)
    if header != FIELDS:
        raise SystemExit(f"dyn-312 checks header is {header}, expected {FIELDS}")
    ids = [row["check_id"] for row in rows]
    if ids != [f"C{i:04d}" for i in range(1, len(rows) + 1)]:
        raise SystemExit("dyn-312 check_id sequence is not consecutive C0001..Cnnnn")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn312-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = (
        args.dyn312_csv
        or (COMMITTED_DYN312 if COMMITTED_DYN312.is_file() else TMP_DYN312)
    )
    if not source.is_file():
        print(f"dyn-312 checks CSV not found at {source}", file=sys.stderr)
        return 2
    published = load_dyn312(source)
    derived, totals = derive_from_rows()

    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(
                f"unmapped dyn-312 row: {row['category']} / {row['description']}"
            )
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
        _, committed = rows_of(args.out)
        if committed != records:
            print(
                f"check: committed {args.out} differs from recomputation",
                file=sys.stderr,
            )
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)

    published_matches = sum(1 for row in published if row["result"] == "MATCH")
    print(
        f"dyn312={len(published)} rows sha256={digest_of(source)} MATCH={published_matches}"
    )
    print(
        f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}"
    )
    print(f"combined: rows={totals['rows']} ok={totals['ok']} bytes={totals['bytes']}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
