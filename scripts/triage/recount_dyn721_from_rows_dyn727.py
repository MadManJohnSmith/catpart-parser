"""Independent recount of dyn-721 (ticket dyn-727-dyn721-recount).

Every value is re-derived from committed rows alone: the dev frame is
rebuilt from ``manifests/corpus-manifest.csv`` (1824 rows, ``split ==
"dev"`` ordered by ``(sha256, local_path)``, 1751 rows) and the six
shards ``dyn-149-full-shard-s1.csv`` .. ``s6.csv``
(``sha256,size,status``) are re-read, re-counted and re-summed,
aligned positionally against successive frame windows and cell by
cell against manifest ``size_bytes``. No aggregate published by
dyn-721 (or dyn-709) feeds the derivation; the dyn-721 checks CSV is
opened only after deriving each value, and MATCH requires both its
``expected`` and ``observed`` cells to equal the derived value. A
source whose hash differs from the anchor warns but still recounts,
so a tampered copy reports MISMATCH rows instead of aborting.

dyn-721 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy taken from
``origin/fleet/dyn-721-dyn709-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP,
runtime JSONL or held-out v2 data is opened. The single output is
``docs/evidence/data/dyn-727-dyn721-recount-checks.csv``; no dyn-721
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
COMMITTED = DATA_DIR / "dyn-721-dyn709-recount-checks.csv"
TMP_SOURCE = Path("/tmp/opencode/dyn727/dyn721-checks.csv")
OUT_PATH = DATA_DIR / "dyn-727-dyn721-recount-checks.csv"
ANCHOR_SHA256 = "3db4b9537df9cff7f5e27cbd4862e56696a6f09365f5f096c21cb733ebcece3c"
LABELS = ("s1", "s2", "s3", "s4", "s5", "s6")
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


def yn(flag: bool) -> str:
    return "yes" if flag else "no"


def derive() -> tuple[dict[tuple[str, str], str], int, int, int]:
    manifest_hash = sha256_of(MANIFEST_PATH)
    _, manifest = read_csv(MANIFEST_PATH)
    frame = sorted(
        (row for row in manifest if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_hashes = [row["sha256"] for row in frame]
    frame_bytes = sum(int(row["size_bytes"]) for row in frame)
    values: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_hash,
        ("manifest", "manifest rows"): str(len(manifest)),
        ("manifest", "dev rows"): str(len(frame)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest) - len(frame)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_hashes))),
        ("frame", "dev frame sorted by sha256"): yn(
            frame_hashes == sorted(frame_hashes)
        ),
    }
    pooled: list[str] = []
    pooled_status: Counter[str] = Counter()
    pooled_bytes = 0
    hash_sets: list[set[str]] = []
    offsets: list[int] = []
    lengths: list[int] = []
    for label in LABELS:
        offset = sum(lengths)
        header, rows = read_csv(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
        window = frame[offset : offset + len(rows)]
        hashes = [row["sha256"] for row in rows]
        counts: Counter[str] = Counter(row["status"] for row in rows)
        nbytes = sum(int(row["size"]) for row in rows)
        cat = f"shard {label}"
        values[(cat, f"{label} header")] = ",".join(header)
        values[(cat, f"{label} offset")] = str(offset)
        values[(cat, f"{label} rows")] = str(len(rows))
        values[(cat, f"{label} bytes (sum of size cells)")] = str(nbytes)
        for status in STATUSES:
            values[(cat, f"{label} status {status}")] = str(counts[status])
        values[(cat, f"{label} unique sha256")] = str(len(set(hashes)))
        values[(cat, f"{label} sha sequence equals frame window")] = yn(
            hashes == [row["sha256"] for row in window]
        )
        values[(cat, f"{label} size cells equal manifest size_bytes")] = yn(
            len(window) == len(rows)
            and all(
                int(got["size"]) == int(want["size_bytes"])
                for got, want in zip(rows, window)
            )
        )
        values[(cat, f"{label} sha256 ascending within shard")] = yn(
            hashes == sorted(hashes)
        )
        values[(cat, f"{label} statuses outside shard vocabulary")] = str(
            sum(n for name, n in counts.items() if name not in STATUSES)
        )
        offsets.append(offset)
        lengths.append(len(rows))
        pooled.extend(hashes)
        pooled_status.update(counts)
        pooled_bytes += nbytes
        hash_sets.append(set(hashes))
    overlap = sum(
        len(hash_sets[i] & hash_sets[j])
        for i in range(len(hash_sets))
        for j in range(i + 1, len(hash_sets))
    )
    values[("combined", "combined rows (sum of shard rows)")] = str(len(pooled))
    for status in STATUSES:
        values[("combined", f"combined status {status}")] = str(pooled_status[status])
    values[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    values[("combined", "combined unique sha256")] = str(len(set(pooled)))
    values[("combined", "combined sha sequence equals full dev frame")] = yn(
        pooled == frame_hashes
    )
    values[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    values[("combined", "final window end")] = str(len(pooled))
    values[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(n for name, n in pooled_status.items() if name not in STATUSES)
    )
    summary = {
        "shards": str(len(LABELS)),
        "frame_rows": str(len(pooled)),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest)),
        "offsets": ";".join(str(v) for v in offsets),
        "shard_rows": ";".join(f"{label}={n}" for label, n in zip(LABELS, lengths)),
        **{status: str(pooled_status[status]) for status in STATUSES},
        "total_bytes": str(pooled_bytes),
        "all_ok": yn(
            pooled_status["ok"] == len(pooled)
            and all(pooled_status[s] == 0 for s in STATUSES[1:])
            and pooled_bytes == frame_bytes
            and pooled == frame_hashes
        ),
        "manifest_sha256": manifest_hash,
    }
    for cell, val in summary.items():
        values[("dyn-176 summary", f"dyn-176 summary cell {cell} vs derived")] = val
    return values, len(pooled), pooled_status["ok"], pooled_bytes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn721-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()
    source = args.dyn721_csv or (COMMITTED if COMMITTED.is_file() else TMP_SOURCE)
    if not source.is_file():
        print(f"dyn-721 checks CSV not found at {source}", file=sys.stderr)
        return 2
    source_hash = sha256_of(source)
    if source_hash != ANCHOR_SHA256:
        print(
            f"warning: dyn-721 checks sha256 differs from anchor: {source}",
            file=sys.stderr,
        )
    header, published = read_csv(source)
    if header != FIELDS:
        raise SystemExit(f"dyn-721 checks header is {header}, expected {FIELDS}")
    if [row["check_id"] for row in published] != [
        f"C{n:04d}" for n in range(1, len(published) + 1)
    ]:
        raise SystemExit("dyn-721 check_id sequence is not consecutive C0001..Cnnnn")
    values, total_rows, total_ok, total_bytes = derive()
    published_keys = {(row["category"], row["description"]) for row in published}
    if published_keys != set(values):
        raise SystemExit(
            "dyn-721 keys differ from derived keys: "
            f"missing={sorted(set(values) - published_keys)} "
            f"extra={sorted(published_keys - set(values))}"
        )
    records: list[dict[str, str]] = []
    for row in published:
        derived_value = values[(row["category"], row["description"])]
        records.append(
            {
                "check_id": f"C{len(records) + 1:04d}",
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": derived_value,
                "result": "MATCH"
                if row["expected"] == derived_value and row["observed"] == derived_value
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
    print(f"dyn721={len(published)} rows sha256={source_hash} MATCH={published_match}")
    print(
        f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}"
    )
    print(f"combined: rows={total_rows} ok={total_ok} bytes={total_bytes}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
