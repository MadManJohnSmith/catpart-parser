"""Independent recount of dyn-672 (ticket dyn-679-dyn672-recount).

Every checked value is re-derived from committed rows alone. The dev
frame is rebuilt from ``manifests/corpus-manifest.csv`` (rows with
``split == "dev"`` sorted by ``(sha256, local_path)``) and each shard
CSV ``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` is re-read, counted,
summed and aligned positionally against successive frame windows and
cell-by-cell against manifest ``size_bytes``. No aggregate published
by dyn-672 (nor dyn-663/dyn-652/dyn-641/dyn-631/dyn-619/dyn-607/
dyn-596/dyn-176) feeds the derivation; the dyn-672 checks CSV is
opened only afterwards and joined by ``(category, description)``,
with MATCH requiring both its ``expected`` and ``observed`` cells to
equal the derived value. A source whose hash differs from the anchor
warns but still recounts, so a tampered copy reports MISMATCH rows
instead of aborting.

dyn-672 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy taken from
``origin/fleet/dyn-672-dyn663-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP,
runtime JSONL or held-out v2 data is opened. The single output is
``docs/evidence/data/dyn-679-dyn672-recount-checks.csv``; no dyn-672
or dyn-663 artifact is edited.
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
COMMITTED = DATA_DIR / "dyn-672-dyn663-recount-checks.csv"
TMP_SOURCE = Path("/tmp/opencode/dyn679/dyn672-checks.csv")
OUT_PATH = DATA_DIR / "dyn-679-dyn672-recount-checks.csv"
ANCHOR_SHA256 = "3db4b9537df9cff7f5e27cbd4862e56696a6f09365f5f096c21cb733ebcece3c"
SHARD_LABELS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def load_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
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


def derive_values() -> tuple[dict[tuple[str, str], str], int, int, int]:
    manifest_hash = file_sha256(MANIFEST_PATH)
    _, manifest = load_rows(MANIFEST_PATH)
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
        ("frame", "dev frame sorted by sha256"): yes_no(
            frame_hashes == sorted(frame_hashes)
        ),
    }
    pooled_hashes: list[str] = []
    pooled_status: Counter[str] = Counter()
    pooled_bytes = 0
    shard_hash_sets: list[set[str]] = []
    offsets: list[int] = []
    shard_lengths: list[int] = []
    for label in SHARD_LABELS:
        offset = len(pooled_hashes)
        header, rows = load_rows(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
        window = frame[offset : offset + len(rows)]
        hashes = [row["sha256"] for row in rows]
        counts: Counter[str] = Counter(row["status"] for row in rows)
        nbytes = sum(int(row["size"]) for row in rows)
        category = f"shard {label}"
        values[(category, f"{label} header")] = ",".join(header)
        values[(category, f"{label} offset")] = str(offset)
        values[(category, f"{label} rows")] = str(len(rows))
        values[(category, f"{label} bytes (sum of size cells)")] = str(nbytes)
        for status in STATUSES:
            values[(category, f"{label} status {status}")] = str(counts[status])
        values[(category, f"{label} unique sha256")] = str(len(set(hashes)))
        values[(category, f"{label} sha sequence equals frame window")] = yes_no(
            hashes == [row["sha256"] for row in window]
        )
        values[(category, f"{label} size cells equal manifest size_bytes")] = yes_no(
            len(window) == len(rows)
            and all(
                int(got["size"]) == int(want["size_bytes"])
                for got, want in zip(rows, window)
            )
        )
        values[(category, f"{label} sha256 ascending within shard")] = yes_no(
            hashes == sorted(hashes)
        )
        values[(category, f"{label} statuses outside shard vocabulary")] = str(
            sum(n for name, n in counts.items() if name not in STATUSES)
        )
        offsets.append(offset)
        shard_lengths.append(len(rows))
        pooled_hashes.extend(hashes)
        pooled_status.update(counts)
        pooled_bytes += nbytes
        shard_hash_sets.append(set(hashes))
    overlap = sum(
        len(shard_hash_sets[i] & shard_hash_sets[j])
        for i in range(len(shard_hash_sets))
        for j in range(i + 1, len(shard_hash_sets))
    )
    values[("combined", "combined rows (sum of shard rows)")] = str(len(pooled_hashes))
    for status in STATUSES:
        values[("combined", f"combined status {status}")] = str(pooled_status[status])
    values[("combined", "combined bytes (sum of shard bytes)")] = str(pooled_bytes)
    values[("combined", "combined unique sha256")] = str(len(set(pooled_hashes)))
    values[("combined", "combined sha sequence equals full dev frame")] = yes_no(
        pooled_hashes == frame_hashes
    )
    values[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    values[("combined", "final window end")] = str(len(pooled_hashes))
    values[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(n for name, n in pooled_status.items() if name not in STATUSES)
    )
    summary = {
        "shards": str(len(SHARD_LABELS)),
        "frame_rows": str(len(pooled_hashes)),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest)),
        "offsets": ";".join(str(value) for value in offsets),
        "shard_rows": ";".join(
            f"{label}={n}" for label, n in zip(SHARD_LABELS, shard_lengths)
        ),
        **{status: str(pooled_status[status]) for status in STATUSES},
        "total_bytes": str(pooled_bytes),
        "all_ok": yes_no(
            pooled_status["ok"] == len(pooled_hashes)
            and all(pooled_status[s] == 0 for s in STATUSES[1:])
            and pooled_bytes == frame_bytes
            and pooled_hashes == frame_hashes
        ),
        "manifest_sha256": manifest_hash,
    }
    for cell, val in summary.items():
        values[("dyn-176 summary", f"dyn-176 summary cell {cell} vs derived")] = val
    return values, len(pooled_hashes), pooled_status["ok"], pooled_bytes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn672-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()
    source = args.dyn672_csv or (COMMITTED if COMMITTED.is_file() else TMP_SOURCE)
    if not source.is_file():
        print(f"dyn-672 checks CSV not found at {source}", file=sys.stderr)
        return 2
    source_hash = file_sha256(source)
    if source_hash != ANCHOR_SHA256:
        print(
            f"warning: dyn-672 checks sha256 differs from anchor: {source}",
            file=sys.stderr,
        )
    header, published = load_rows(source)
    if header != FIELDS:
        raise SystemExit(f"dyn-672 checks header is {header}, expected {FIELDS}")
    wanted_ids = [f"C{n:04d}" for n in range(1, len(published) + 1)]
    if [row["check_id"] for row in published] != wanted_ids:
        raise SystemExit("dyn-672 check_id sequence is not consecutive C0001..Cnnnn")
    values, total_rows, total_ok, total_bytes = derive_values()
    published_keys = {(row["category"], row["description"]) for row in published}
    if published_keys != set(values):
        raise SystemExit(
            "dyn-672 keys differ from derived keys: "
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
        _, committed_rows = load_rows(args.out)
        if committed_rows != records:
            print(f"check: committed {args.out} differs", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)
    published_match = sum(1 for row in published if row["result"] == "MATCH")
    print(f"dyn672={len(published)} rows sha256={source_hash} MATCH={published_match}")
    print(
        f"checks={len(records)} matches={len(records) - mismatches} "
        f"mismatches={mismatches}"
    )
    print(f"combined: rows={total_rows} ok={total_ok} bytes={total_bytes}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
