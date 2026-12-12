#!/usr/bin/env python3
"""Independent recount of dyn-349 (dyn-339/dyn-324 chain), ticket dyn-365.

Every value is re-derived row by row: the dev frame is rebuilt from
``manifests/corpus-manifest.csv`` (``split == "dev"`` sorted by
``(sha256, local_path)``) and the six committed shard CSVs
``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` are counted and summed
again. No aggregate published by dyn-349 (or dyn-339, dyn-324,
dyn-312, dyn-304, dyn-149, dyn-176) feeds the derivation; published
``expected`` and ``observed`` cells are joined only afterwards, per
check row, and a row is MATCH only when both equal the derived value.

dyn-349 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy materialized from
``origin/fleet/dyn-349-dyn339-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP file,
runtime JSONL or held-out v2 data is opened, and no dyn-349/dyn-339
artifact is written. The single output is
``docs/evidence/data/dyn-365-dyn349-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
COMMITTED_DYN349 = DATA / "dyn-349-dyn339-recount-checks.csv"
TMP_DYN349 = Path("/tmp/opencode/dyn365/dyn-349-dyn339-recount-checks.csv")
OUT = DATA / "dyn-365-dyn349-recount-checks.csv"
SHARD_NAMES = ("s1", "s2", "s3", "s4", "s5", "s6")
VOCABULARY = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def load(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


@dataclass
class ShardTally:
    name: str
    offset: int
    rows: list[dict[str, str]] = field(default_factory=list)
    header: list[str] = field(default_factory=list)

    @property
    def hashes(self) -> list[str]:
        return [row["sha256"] for row in self.rows]

    @property
    def byte_total(self) -> int:
        return sum(int(row["size"]) for row in self.rows)

    @property
    def status_counts(self) -> Counter[str]:
        return Counter(row["status"] for row in self.rows)


def derive() -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    manifest_digest = file_sha256(MANIFEST)
    _, manifest_rows = load(MANIFEST)
    frame = sorted(
        (row for row in manifest_rows if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_hashes = [row["sha256"] for row in frame]
    frame_sizes = {row["sha256"]: int(row["size_bytes"]) for row in frame}
    frame_bytes = sum(int(row["size_bytes"]) for row in frame)

    values: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_digest,
        ("manifest", "manifest rows"): str(len(manifest_rows)),
        ("manifest", "dev rows"): str(len(frame)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest_rows) - len(frame)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_hashes))),
        ("frame", "dev frame sorted by sha256"): yes_no(
            frame_hashes == sorted(frame_hashes)
        ),
    }

    tallies: list[ShardTally] = []
    cursor = 0
    for name in SHARD_NAMES:
        header, rows = load(DATA / f"dyn-149-full-shard-{name}.csv")
        tally = ShardTally(name=name, offset=cursor, rows=rows, header=header)
        tallies.append(tally)
        counts = tally.status_counts
        window = frame_hashes[cursor : cursor + len(rows)]
        values[(f"shard {name}", f"{name} header")] = ",".join(header)
        values[(f"shard {name}", f"{name} offset")] = str(cursor)
        values[(f"shard {name}", f"{name} rows")] = str(len(rows))
        values[(f"shard {name}", f"{name} bytes (sum of size cells)")] = str(
            tally.byte_total
        )
        for status in VOCABULARY:
            values[(f"shard {name}", f"{name} status {status}")] = str(counts[status])
        values[(f"shard {name}", f"{name} unique sha256")] = str(
            len(set(tally.hashes))
        )
        values[(f"shard {name}", f"{name} sha sequence equals frame window")] = yes_no(
            tally.hashes == window
        )
        values[(f"shard {name}", f"{name} size cells equal manifest size_bytes")] = (
            yes_no(
                all(
                    frame_sizes.get(row["sha256"]) == int(row["size"])
                    for row in rows
                )
            )
        )
        values[(f"shard {name}", f"{name} sha256 ascending within shard")] = yes_no(
            tally.hashes == sorted(tally.hashes)
        )
        values[
            (f"shard {name}", f"{name} statuses outside shard vocabulary")
        ] = str(sum(n for label, n in counts.items() if label not in VOCABULARY))
        cursor += len(rows)

    pooled_hashes: list[str] = []
    pooled_counts: Counter[str] = Counter()
    pooled_bytes = 0
    hash_sets: list[set[str]] = []
    for tally in tallies:
        pooled_hashes.extend(tally.hashes)
        pooled_counts.update(tally.status_counts)
        pooled_bytes += tally.byte_total
        hash_sets.append(set(tally.hashes))
    overlap = sum(
        len(hash_sets[i] & hash_sets[j])
        for i in range(len(hash_sets))
        for j in range(i + 1, len(hash_sets))
    )
    values[("combined", "combined rows (sum of shard rows)")] = str(len(pooled_hashes))
    for status in VOCABULARY:
        values[("combined", f"combined status {status}")] = str(pooled_counts[status])
    values[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    values[("combined", "combined unique sha256")] = str(len(set(pooled_hashes)))
    values[("combined", "combined sha sequence equals full dev frame")] = yes_no(
        pooled_hashes == frame_hashes
    )
    values[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    values[("combined", "final window end")] = str(cursor)
    values[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(n for label, n in pooled_counts.items() if label not in VOCABULARY)
    )

    clean = (
        pooled_counts["ok"] == len(pooled_hashes)
        and all(pooled_counts[s] == 0 for s in VOCABULARY[1:])
        and pooled_bytes == frame_bytes
        and pooled_hashes == frame_hashes
    )
    offsets = ";".join(str(tally.offset) for tally in tallies)
    shard_row_spec = ";".join(f"{tally.name}={len(tally.rows)}" for tally in tallies)
    summary_cells = {
        "shards": str(len(SHARD_NAMES)),
        "frame_rows": str(len(pooled_hashes)),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest_rows)),
        "offsets": offsets,
        "shard_rows": shard_row_spec,
        **{s: str(pooled_counts[s]) for s in VOCABULARY},
        "total_bytes": str(pooled_bytes),
        "all_ok": yes_no(clean),
        "manifest_sha256": manifest_digest,
    }
    for cell_name, cell_value in summary_cells.items():
        values[
            ("dyn-176 summary", f"dyn-176 summary cell {cell_name} vs derived")
        ] = cell_value

    totals = {
        "rows": len(pooled_hashes),
        "ok": pooled_counts["ok"],
        "bytes": pooled_bytes,
    }
    return values, totals


def load_published(path: Path) -> list[dict[str, str]]:
    header, rows = load(path)
    if header != FIELDS:
        raise SystemExit(f"dyn-349 checks header is {header}, expected {FIELDS}")
    ids = [row["check_id"] for row in rows]
    if ids != [f"C{i:04d}" for i in range(1, len(rows) + 1)]:
        raise SystemExit("dyn-349 check_id sequence is not consecutive C0001..Cnnnn")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn349-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = args.dyn349_csv or (
        COMMITTED_DYN349 if COMMITTED_DYN349.is_file() else TMP_DYN349
    )
    if not source.is_file():
        print(f"dyn-349 checks CSV not found at {source}", file=sys.stderr)
        return 2
    published = load_published(source)
    derived, totals = derive()

    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-349 row: {key[0]} / {key[1]}")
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
        _, committed = load(args.out)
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
        f"dyn349={len(published)} rows sha256={file_sha256(source)} "
        f"MATCH={published_matches}"
    )
    print(
        f"checks={len(records)} matches={len(records) - mismatches} "
        f"mismatches={mismatches}"
    )
    print(f"combined: rows={totals['rows']} ok={totals['ok']} bytes={totals['bytes']}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
