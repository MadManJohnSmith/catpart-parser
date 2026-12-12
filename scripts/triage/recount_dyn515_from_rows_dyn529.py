#!/usr/bin/env python3
"""Independent recount of dyn-515 (ticket dyn-529-dyn515-recount).

All values are re-derived from raw committed rows. The dev frame is
rebuilt from ``manifests/corpus-manifest.csv`` (``split == "dev"``,
ordered by ``(sha256, local_path)``) and the six committed shard
CSVs ``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` are re-read shard by
shard: each shard ``sha256`` sequence is aligned with its positional
frame window and each ``size`` cell with the window ``size_bytes``.
No aggregate from dyn-515 (or dyn-503/dyn-176) feeds the derivation;
the dyn-515 checks CSV is read only after every derived value
exists, joined by ``(category, description)``, and a row is MATCH
only when both its published ``expected`` and ``observed`` equal the
derived value. A checks-file sha256 differing from the anchor
``3db4b953...ce3c`` warns on stderr but still recounts, so an
altered copy yields MISMATCH rows instead of aborting.

The dyn-515 PR had not merged into the base branch, so its checks
CSV is read from a ``git show`` copy materialized from
``origin/fleet/dyn-515-dyn503-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP
file, runtime JSONL or held-out v2 data is opened. The single
output is ``docs/evidence/data/dyn-529-dyn515-recount-checks.csv``;
no dyn-515 artifact is edited.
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
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
COMMITTED = DATA_DIR / "dyn-515-dyn503-recount-checks.csv"
TMP_SOURCE = Path("/tmp/opencode/dyn529/dyn515-checks.csv")
OUT_PATH = DATA_DIR / "dyn-529-dyn515-recount-checks.csv"
ANCHOR = "3db4b9537df9cff7f5e27cbd4862e56696a6f09365f5f096c21cb733ebcece3c"
SHARDS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def load(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            hasher.update(block)
    return hasher.hexdigest()


def yes_no(ok: bool) -> str:
    return "yes" if ok else "no"


def derive() -> tuple[dict[tuple[str, str], str], int, int, int]:
    manifest_sha = file_sha256(MANIFEST)
    _, manifest_rows = load(MANIFEST)
    dev_rows = sorted(
        (row for row in manifest_rows if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_shas = [row["sha256"] for row in dev_rows]
    frame_bytes = sum(int(row["size_bytes"]) for row in dev_rows)
    out: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_sha,
        ("manifest", "manifest rows"): str(len(manifest_rows)),
        ("manifest", "dev rows"): str(len(dev_rows)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest_rows) - len(dev_rows)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_shas))),
        ("frame", "dev frame sorted by sha256"): yes_no(
            frame_shas == sorted(frame_shas)
        ),
    }
    pooled: list[str] = []
    pooled_statuses: Counter[str] = Counter()
    pooled_bytes = 0
    shard_sets: list[set[str]] = []
    offsets: list[int] = []
    lengths: list[int] = []
    for label in SHARDS:
        start = len(pooled)
        header, rows = load(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
        window = dev_rows[start : start + len(rows)]
        seq = [row["sha256"] for row in rows]
        counts = Counter(row["status"] for row in rows)
        shard_bytes = sum(int(row["size"]) for row in rows)
        cat = f"shard {label}"
        out[(cat, f"{label} header")] = ",".join(header)
        out[(cat, f"{label} offset")] = str(start)
        out[(cat, f"{label} rows")] = str(len(rows))
        out[(cat, f"{label} bytes (sum of size cells)")] = str(shard_bytes)
        for status in STATUSES:
            out[(cat, f"{label} status {status}")] = str(counts[status])
        out[(cat, f"{label} unique sha256")] = str(len(set(seq)))
        out[(cat, f"{label} sha sequence equals frame window")] = yes_no(
            seq == [row["sha256"] for row in window]
        )
        out[(cat, f"{label} size cells equal manifest size_bytes")] = yes_no(
            len(window) == len(rows)
            and all(
                int(s_row["size"]) == int(f_row["size_bytes"])
                for s_row, f_row in zip(rows, window, strict=True)
            )
        )
        out[(cat, f"{label} sha256 ascending within shard")] = yes_no(
            seq == sorted(seq)
        )
        out[(cat, f"{label} statuses outside shard vocabulary")] = str(
            sum(n for name, n in counts.items() if name not in STATUSES)
        )
        offsets.append(start)
        lengths.append(len(rows))
        pooled.extend(seq)
        pooled_statuses.update(counts)
        pooled_bytes += shard_bytes
        shard_sets.append(set(seq))
    overlap = sum(
        len(shard_sets[i] & shard_sets[j])
        for i in range(len(shard_sets))
        for j in range(i + 1, len(shard_sets))
    )
    out[("combined", "combined rows (sum of shard rows)")] = str(len(pooled))
    for status in STATUSES:
        out[("combined", f"combined status {status}")] = str(pooled_statuses[status])
    out[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    out[("combined", "combined unique sha256")] = str(len(set(pooled)))
    out[("combined", "combined sha sequence equals full dev frame")] = yes_no(
        pooled == frame_shas
    )
    out[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    out[("combined", "final window end")] = str(len(pooled))
    out[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(n for name, n in pooled_statuses.items() if name not in STATUSES)
    )
    summary = {
        "shards": str(len(SHARDS)),
        "frame_rows": str(len(pooled)),
        "dev_rows": str(len(dev_rows)),
        "manifest_rows": str(len(manifest_rows)),
        "offsets": ";".join(str(o) for o in offsets),
        "shard_rows": ";".join(
            f"{label}={n}" for label, n in zip(SHARDS, lengths, strict=True)
        ),
        **{s: str(pooled_statuses[s]) for s in STATUSES},
        "total_bytes": str(pooled_bytes),
        "all_ok": yes_no(
            pooled_statuses["ok"] == len(pooled)
            and all(pooled_statuses[s] == 0 for s in STATUSES[1:])
            and pooled_bytes == frame_bytes
            and pooled == frame_shas
        ),
        "manifest_sha256": manifest_sha,
    }
    for cell, value in summary.items():
        out[("dyn-176 summary", f"dyn-176 summary cell {cell} vs derived")] = value
    return out, len(pooled), pooled_statuses["ok"], pooled_bytes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn515-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()
    source = args.dyn515_csv or (COMMITTED if COMMITTED.is_file() else TMP_SOURCE)
    if not source.is_file():
        print(f"dyn-515 checks CSV not found at {source}", file=sys.stderr)
        return 2
    source_sha = file_sha256(source)
    if source_sha != ANCHOR:
        print(
            f"warning: dyn-515 checks sha256 differs from anchor: {source}",
            file=sys.stderr,
        )
    header, published = load(source)
    if header != FIELDS:
        raise SystemExit(f"dyn-515 checks header is {header}, expected {FIELDS}")
    want_ids = [f"C{i:04d}" for i in range(1, len(published) + 1)]
    if [row["check_id"] for row in published] != want_ids:
        raise SystemExit("dyn-515 check_id sequence is not consecutive C0001..Cnnnn")
    derived, total_rows, total_ok, total_bytes = derive()
    records: list[dict[str, str]] = []
    for row in published:
        key = (row["category"], row["description"])
        if key not in derived:
            raise SystemExit(f"unmapped dyn-515 row: {key[0]} / {key[1]}")
        mine = derived[key]
        records.append(
            {
                "check_id": f"C{len(records) + 1:04d}",
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": mine,
                "result": "MATCH"
                if row["expected"] == mine and row["observed"] == mine
                else "MISMATCH",
            }
        )
    mismatches = sum(1 for record in records if record["result"] != "MATCH")
    if args.check:
        _, committed = load(args.out)
        if committed != records:
            print(f"check: committed {args.out} differs", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)
    published_match = sum(1 for row in published if row["result"] == "MATCH")
    print(f"dyn515={len(published)} rows sha256={source_sha} MATCH={published_match}")
    print(
        f"checks={len(records)} matches={len(records) - mismatches} "
        f"mismatches={mismatches}"
    )
    print(f"combined: rows={total_rows} ok={total_ok} bytes={total_bytes}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
