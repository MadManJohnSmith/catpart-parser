#!/usr/bin/env python3
"""Independent recount of dyn-487 (ticket dyn-495-dyn487-recount).

All values are re-derived from raw rows: the dev frame is rebuilt
from ``manifests/corpus-manifest.csv`` (``split == "dev"``, ordered
by ``(sha256, local_path)``) and the six committed shard CSVs
``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` are re-read shard by
shard, aligning each shard's ``sha256`` sequence with its positional
frame window and each ``size`` cell with the window ``size_bytes``.
No aggregate from dyn-487 or earlier recounts feeds the derivation;
the dyn-487 checks CSV is read only after every derived value
exists, joined by ``(category, description)``, and a row is MATCH
only when both published ``expected`` and ``observed`` equal the
derived value. Its file sha256 is checked against the published
anchor ``3db4b953...ce3c`` (a mismatch warns on stderr but still
recounts, so an altered copy yields MISMATCH rows, not an abort).

The dyn-487 PR had not merged into the base branch, so its checks
CSV is read from a ``git show`` copy materialized from
``origin/fleet/dyn-487-dyn478-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP
file, runtime JSONL or held-out v2 data is opened. The single
output is ``docs/evidence/data/dyn-495-dyn487-recount-checks.csv``;
no dyn-487 artifact is edited.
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
COMMITTED_DYN487 = DATA_DIR / "dyn-487-dyn478-recount-checks.csv"
TMP_DYN487 = Path("/tmp/opencode/dyn495/dyn-487-checks.csv")
OUT_PATH = DATA_DIR / "dyn-495-dyn487-recount-checks.csv"
ANCHOR_SHA = "3db4b9537df9cff7f5e27cbd4862e56696a6f09365f5f096c21cb733ebcece3c"
SHARD_LABELS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUS_VOCABULARY = ("ok", "size", "sha", "missing", "unreadable")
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


def yn(flag: bool) -> str:
    return "yes" if flag else "no"


def derive_from_rows() -> tuple[dict[tuple[str, str], str], int, int, int]:
    manifest_sha = sha256_of(MANIFEST_PATH)
    _, manifest = read_csv(MANIFEST_PATH)
    dev = sorted(
        (row for row in manifest if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_sha = [row["sha256"] for row in dev]
    frame_bytes = sum(int(row["size_bytes"]) for row in dev)

    values: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_sha,
        ("manifest", "manifest rows"): str(len(manifest)),
        ("manifest", "dev rows"): str(len(dev)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest) - len(dev)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_sha))),
        ("frame", "dev frame sorted by sha256"): yn(
            frame_sha == sorted(frame_sha)
        ),
    }

    pooled_sha: list[str] = []
    pooled_status: Counter[str] = Counter()
    pooled_bytes = 0
    seen_by_shard: list[set[str]] = []
    offsets: list[int] = []
    shard_lengths: list[int] = []
    for label in SHARD_LABELS:
        cursor = len(pooled_sha)
        header, rows = read_csv(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
        sha_seq = [row["sha256"] for row in rows]
        status_counts = Counter(row["status"] for row in rows)
        shard_bytes = sum(int(row["size"]) for row in rows)
        window = dev[cursor : cursor + len(rows)]
        cat = f"shard {label}"
        values[(cat, f"{label} header")] = ",".join(header)
        values[(cat, f"{label} offset")] = str(cursor)
        values[(cat, f"{label} rows")] = str(len(rows))
        values[(cat, f"{label} bytes (sum of size cells)")] = str(shard_bytes)
        for status in STATUS_VOCABULARY:
            values[(cat, f"{label} status {status}")] = str(status_counts[status])
        values[(cat, f"{label} unique sha256")] = str(len(set(sha_seq)))
        values[(cat, f"{label} sha sequence equals frame window")] = yn(
            sha_seq == [row["sha256"] for row in window]
        )
        values[(cat, f"{label} size cells equal manifest size_bytes")] = yn(
            len(window) == len(rows)
            and all(
                int(shard_row["size"]) == int(frame_row["size_bytes"])
                for shard_row, frame_row in zip(rows, window, strict=True)
            )
        )
        values[(cat, f"{label} sha256 ascending within shard")] = yn(
            sha_seq == sorted(sha_seq)
        )
        values[(cat, f"{label} statuses outside shard vocabulary")] = str(
            sum(
                n
                for name, n in status_counts.items()
                if name not in STATUS_VOCABULARY
            )
        )
        offsets.append(cursor)
        shard_lengths.append(len(rows))
        pooled_sha.extend(sha_seq)
        pooled_status.update(status_counts)
        pooled_bytes += shard_bytes
        seen_by_shard.append(set(sha_seq))

    overlap = sum(
        len(seen_by_shard[i] & seen_by_shard[j])
        for i in range(len(seen_by_shard))
        for j in range(i + 1, len(seen_by_shard))
    )
    values[("combined", "combined rows (sum of shard rows)")] = str(
        len(pooled_sha)
    )
    for status in STATUS_VOCABULARY:
        values[("combined", f"combined status {status}")] = str(
            pooled_status[status]
        )
    values[("combined", "combined bytes (sum of shard bytes)")] = str(
        pooled_bytes
    )
    values[("combined", "combined unique sha256")] = str(len(set(pooled_sha)))
    values[("combined", "combined sha sequence equals full dev frame")] = yn(
        pooled_sha == frame_sha
    )
    values[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    values[("combined", "final window end")] = str(len(pooled_sha))
    values[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(
            n
            for name, n in pooled_status.items()
            if name not in STATUS_VOCABULARY
        )
    )

    all_ok = (
        pooled_status["ok"] == len(pooled_sha)
        and all(pooled_status[s] == 0 for s in STATUS_VOCABULARY[1:])
        and pooled_bytes == frame_bytes
        and pooled_sha == frame_sha
    )
    summary = {
        "shards": str(len(SHARD_LABELS)),
        "frame_rows": str(len(pooled_sha)),
        "dev_rows": str(len(dev)),
        "manifest_rows": str(len(manifest)),
        "offsets": ";".join(str(o) for o in offsets),
        "shard_rows": ";".join(
            f"{label}={n}"
            for label, n in zip(SHARD_LABELS, shard_lengths, strict=True)
        ),
        **{s: str(pooled_status[s]) for s in STATUS_VOCABULARY},
        "total_bytes": str(pooled_bytes),
        "all_ok": yn(all_ok),
        "manifest_sha256": manifest_sha,
    }
    for cell, cell_value in summary.items():
        values[("dyn-176 summary", f"dyn-176 summary cell {cell} vs derived")] = (
            cell_value
        )
    return values, len(pooled_sha), pooled_status["ok"], pooled_bytes


def load_published(path: Path) -> list[dict[str, str]]:
    if sha256_of(path) != ANCHOR_SHA:
        print(f"warning: dyn-487 checks sha256 differs from anchor: {path}", file=sys.stderr)
    header, rows = read_csv(path)
    if header != FIELDS:
        raise SystemExit(f"dyn-487 checks header is {header}, expected {FIELDS}")
    want_ids = [f"C{i:04d}" for i in range(1, len(rows) + 1)]
    if [row["check_id"] for row in rows] != want_ids:
        raise SystemExit("dyn-487 check_id sequence is not consecutive C0001..Cnnnn")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn487-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = args.dyn487_csv or (
        COMMITTED_DYN487 if COMMITTED_DYN487.is_file() else TMP_DYN487
    )
    if not source.is_file():
        print(f"dyn-487 checks CSV not found at {source}", file=sys.stderr)
        return 2

    published = load_published(source)
    derived, total_rows, total_ok, total_bytes = derive_from_rows()

    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-487 row: {key[0]} / {key[1]}")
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
            print(f"check: committed {args.out} differs", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)

    published_match = sum(1 for row in published if row["result"] == "MATCH")
    print(
        f"dyn487={len(published)} rows sha256={sha256_of(source)} "
        f"MATCH={published_match}"
    )
    print(
        f"checks={len(records)} matches={len(records) - mismatches} "
        f"mismatches={mismatches}"
    )
    print(f"combined: rows={total_rows} ok={total_ok} bytes={total_bytes}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
