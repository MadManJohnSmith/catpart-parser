"""Independent recount of dyn-727 (ticket dyn-739-dyn727-recount).

Every value is re-derived from committed rows alone: the dev frame is
rebuilt from ``manifests/corpus-manifest.csv`` (1824 rows, ``split ==
"dev"`` ordered by ``(sha256, local_path)``, 1751 rows) and the six
shards ``dyn-149-full-shard-s1.csv`` .. ``s6.csv``
(``sha256,size,status``) are re-read, re-counted and re-summed,
aligned positionally against successive frame windows and cell by
cell against manifest ``size_bytes``. No aggregate published by
dyn-727 (or dyn-721) feeds the derivation; the dyn-727 checks CSV is
opened only after deriving each value, and MATCH requires both its
``expected`` and ``observed`` cells to equal the derived value. A
source whose hash differs from the anchor warns but still recounts,
so a tampered copy reports MISMATCH rows instead of aborting.

dyn-727 had not merged into the base branch, so its checks CSV is
read from a ``git show`` copy taken from
``origin/fleet/dyn-727-dyn721-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP,
runtime JSONL or held-out v2 data is opened. The single output is
``docs/evidence/data/dyn-739-dyn727-recount-checks.csv``; no dyn-727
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
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
COMMITTED = DATA_DIR / "dyn-727-dyn721-recount-checks.csv"
TMP_SOURCE = Path("/tmp/opencode/dyn739/dyn727-checks.csv")
OUT_PATH = DATA_DIR / "dyn-739-dyn727-recount-checks.csv"
ANCHOR_SHA256 = "3db4b9537df9cff7f5e27cbd4862e56696a6f09365f5f096c21cb733ebcece3c"
SHARDS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def load_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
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


def derive() -> tuple[dict[tuple[str, str], str], int, int, int]:
    manifest_sha = file_sha256(MANIFEST)
    _, manifest_rows = load_csv(MANIFEST)
    frame = sorted(
        (row for row in manifest_rows if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_sha = [row["sha256"] for row in frame]
    frame_total = sum(int(row["size_bytes"]) for row in frame)
    values: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_sha,
        ("manifest", "manifest rows"): str(len(manifest_rows)),
        ("manifest", "dev rows"): str(len(frame)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest_rows) - len(frame)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_total),
        ("frame", "dev frame unique sha256"): str(len(set(frame_sha))),
        ("frame", "dev frame sorted by sha256"): yes_no(frame_sha == sorted(frame_sha)),
    }
    all_sha: list[str] = []
    all_status: Counter[str] = Counter()
    all_bytes = 0
    seen_sets: list[set[str]] = []
    offsets: list[int] = []
    lengths: list[int] = []
    for label in SHARDS:
        offset = sum(lengths)
        header, rows = load_csv(DATA_DIR / f"dyn-149-full-shard-{label}.csv")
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
        values[(cat, f"{label} sha sequence equals frame window")] = yes_no(
            hashes == [row["sha256"] for row in window]
        )
        values[(cat, f"{label} size cells equal manifest size_bytes")] = yes_no(
            len(window) == len(rows)
            and all(
                int(got["size"]) == int(want["size_bytes"])
                for got, want in zip(rows, window, strict=True)
            )
        )
        values[(cat, f"{label} sha256 ascending within shard")] = yes_no(
            hashes == sorted(hashes)
        )
        values[(cat, f"{label} statuses outside shard vocabulary")] = str(
            sum(n for name, n in counts.items() if name not in STATUSES)
        )
        offsets.append(offset)
        lengths.append(len(rows))
        all_sha.extend(hashes)
        all_status.update(counts)
        all_bytes += nbytes
        seen_sets.append(set(hashes))
    overlap = sum(
        len(seen_sets[i] & seen_sets[j])
        for i in range(len(seen_sets))
        for j in range(i + 1, len(seen_sets))
    )
    values[("combined", "combined rows (sum of shard rows)")] = str(len(all_sha))
    for status in STATUSES:
        values[("combined", f"combined status {status}")] = str(all_status[status])
    values[("combined", "combined bytes (sum of shard bytes)")] = str(all_bytes)
    values[("combined", "combined unique sha256")] = str(len(set(all_sha)))
    values[("combined", "combined sha sequence equals full dev frame")] = yes_no(
        all_sha == frame_sha
    )
    values[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    values[("combined", "final window end")] = str(len(all_sha))
    values[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(n for name, n in all_status.items() if name not in STATUSES)
    )
    summary = {
        "shards": str(len(SHARDS)),
        "frame_rows": str(len(all_sha)),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest_rows)),
        "offsets": ";".join(str(v) for v in offsets),
        "shard_rows": ";".join(f"{label}={n}" for label, n in zip(SHARDS, lengths)),
        **{status: str(all_status[status]) for status in STATUSES},
        "total_bytes": str(all_bytes),
        "all_ok": yes_no(
            all_status["ok"] == len(all_sha)
            and all(all_status[s] == 0 for s in STATUSES[1:])
            and all_bytes == frame_total
            and all_sha == frame_sha
        ),
        "manifest_sha256": manifest_sha,
    }
    for cell, val in summary.items():
        values[("dyn-176 summary", f"dyn-176 summary cell {cell} vs derived")] = val
    return values, len(all_sha), all_status["ok"], all_bytes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn727-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()
    source = args.dyn727_csv or (COMMITTED if COMMITTED.is_file() else TMP_SOURCE)
    if not source.is_file():
        print(f"dyn-727 checks CSV not found at {source}", file=sys.stderr)
        return 2
    source_sha = file_sha256(source)
    if source_sha != ANCHOR_SHA256:
        print(
            f"warning: dyn-727 checks sha256 differs from anchor: {source}",
            file=sys.stderr,
        )
    header, published = load_csv(source)
    if header != FIELDS:
        raise SystemExit(f"dyn-727 checks header is {header}, expected {FIELDS}")
    if [row["check_id"] for row in published] != [
        f"C{n:04d}" for n in range(1, len(published) + 1)
    ]:
        raise SystemExit("dyn-727 check_id sequence is not consecutive C0001..Cnnnn")
    values, total_rows, total_ok, total_bytes = derive()
    published_keys = {(row["category"], row["description"]) for row in published}
    if published_keys != set(values):
        raise SystemExit(
            "dyn-727 keys differ from derived keys: "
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
        _, committed_rows = load_csv(args.out)
        if committed_rows != records:
            print(f"check: committed {args.out} differs", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)
    published_match = sum(1 for row in published if row["result"] == "MATCH")
    print(f"dyn727={len(published)} rows sha256={source_sha} MATCH={published_match}")
    print(
        f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}"
    )
    print(f"combined: rows={total_rows} ok={total_ok} bytes={total_bytes}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
