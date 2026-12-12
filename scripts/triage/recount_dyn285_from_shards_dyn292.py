#!/usr/bin/env python3
"""Independent recount of dyn-285's recount of dyn-149/dyn-176.

Ticket ``dyn-292-dyn285-recount``. Every figure below is re-derived by
counting and summing rows: the dev frame is rebuilt from
``manifests/corpus-manifest.csv`` (``split == "dev"``, ordered by
``(sha256, local_path)``) and each of the six shard CSVs
``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` is read row by row. No total,
per-shard figure or summary cell published by dyn-285 (or dyn-149/dyn-176)
feeds the derivation. Only after a value is computed from the rows is it
joined, row by row, against both the ``expected`` and the ``observed``
cell dyn-285 published for that check in its checks CSV.

dyn-285 was not yet merged into the base branch, so its checks CSV is
read from a copy materialized with ``git show`` from
``origin/fleet/dyn-285-dyn149-recount`` (or from its committed path once
merged). Only committed CSVs are read: no corpus payload, STEP file,
runtime JSONL or held-out v2 data is opened, and no dyn-285/dyn-149
artifact is written. The single output is
``docs/evidence/data/dyn-292-dyn285-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
COMMITTED_DYN285 = DATA / "dyn-285-dyn149-recount-checks.csv"
TMP_DYN285 = Path("/tmp/opencode/dyn292/dyn-285-dyn149-recount-checks.csv")
OUT = DATA / "dyn-292-dyn285-recount-checks.csv"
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


def derive_from_rows() -> dict[str, Any]:
    """Recompute every quantity dyn-285 checked, straight from the rows."""
    _, manifest = rows_of(MANIFEST)
    frame = sorted(
        (row for row in manifest if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_sha = [row["sha256"] for row in frame]
    frame_size = {row["sha256"]: int(row["size_bytes"]) for row in frame}

    per_shard: dict[str, dict[str, object]] = {}
    pooled_sha: list[str] = []
    pooled_status: Counter[str] = Counter()
    pooled_bytes = 0
    cursor = 0
    for name in SHARD_NAMES:
        header, shard_rows = rows_of(DATA / f"dyn-149-full-shard-{name}.csv")
        sha_seq = [row["sha256"] for row in shard_rows]
        counts = Counter(row["status"] for row in shard_rows)
        window = frame_sha[cursor : cursor + len(shard_rows)]
        per_shard[name] = {
            "header": ",".join(header),
            "offset": cursor,
            "rows": len(shard_rows),
            "bytes": sum(int(row["size"]) for row in shard_rows),
            "counts": counts,
            "unique": len(set(sha_seq)),
            "window_eq": sha_seq == window,
            "sizes_eq": all(
                frame_size.get(row["sha256"]) == int(row["size"]) for row in shard_rows
            ),
            "ascending": sha_seq == sorted(sha_seq),
            "out_of_vocab": sum(
                count for label, count in counts.items() if label not in VOCABULARY
            ),
            "sha": sha_seq,
        }
        pooled_sha.extend(sha_seq)
        pooled_status.update(counts)
        pooled_bytes += per_shard[name]["bytes"]
        cursor += len(shard_rows)

    sha_sets = [set(per_shard[name]["sha"]) for name in SHARD_NAMES]
    cross_overlap = sum(
        len(sha_sets[i] & sha_sets[j])
        for i in range(len(sha_sets))
        for j in range(i + 1, len(sha_sets))
    )

    combined = {
        "rows": len(pooled_sha),
        "counts": pooled_status,
        "bytes": pooled_bytes,
        "unique": len(set(pooled_sha)),
        "frame_eq": pooled_sha == frame_sha,
        "end": cursor,
        "out_of_vocab": sum(
            count for label, count in pooled_status.items() if label not in VOCABULARY
        ),
        "cross_overlap": cross_overlap,
    }
    clean = (
        pooled_status["ok"] == len(pooled_sha)
        and all(pooled_status[label] == 0 for label in VOCABULARY[1:])
        and pooled_bytes == sum(frame_size.values())
        and pooled_sha == frame_sha
    )
    summary = {
        "shards": str(len(SHARD_NAMES)),
        "frame_rows": str(combined["rows"]),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest)),
        "offsets": ";".join(str(per_shard[name]["offset"]) for name in SHARD_NAMES),
        "shard_rows": ";".join(f"{name}={per_shard[name]['rows']}" for name in SHARD_NAMES),
        **{label: str(pooled_status[label]) for label in VOCABULARY},
        "total_bytes": str(pooled_bytes),
        "all_ok": yes_no(clean),
        "manifest_sha256": digest_of(MANIFEST),
    }
    return {
        "manifest_sha": summary["manifest_sha256"],
        "manifest_rows": len(manifest),
        "dev_rows": len(frame),
        "non_dev_rows": len(manifest) - len(frame),
        "frame_bytes": sum(frame_size.values()),
        "frame_unique": len(set(frame_sha)),
        "frame_sorted": yes_no(frame_sha == sorted(frame_sha)),
        "per_shard": per_shard,
        "combined": combined,
        "summary": summary,
    }


def rederived(value: dict[str, Any], category: str, description: str) -> object:
    """Return the row-derived value behind one dyn-285 check row."""
    if category == "manifest":
        return {
            "manifest file sha256": value["manifest_sha"],
            "manifest rows": value["manifest_rows"],
            "dev rows": value["dev_rows"],
            "non-dev rows (manifest minus dev)": value["non_dev_rows"],
        }[description]
    if category == "frame":
        return {
            "dev frame bytes (sum of size_bytes)": value["frame_bytes"],
            "dev frame unique sha256": value["frame_unique"],
            "dev frame sorted by sha256": value["frame_sorted"],
        }[description]

    shards = value["per_shard"]
    combined = value["combined"]
    if category.startswith("shard "):
        name = category.removeprefix("shard ")
        shard = shards[name]
        suffix = description.removeprefix(f"{name} ")
        if suffix == "header":
            return shard["header"]
        if suffix == "offset":
            return shard["offset"]
        if suffix == "rows":
            return shard["rows"]
        if suffix == "bytes (sum of size cells)":
            return shard["bytes"]
        if suffix.startswith("status "):
            return shard["counts"][suffix.removeprefix("status ")]
        if suffix == "unique sha256":
            return shard["unique"]
        if suffix == "sha sequence equals frame window":
            return yes_no(bool(shard["window_eq"]))
        if suffix == "size cells equal manifest size_bytes":
            return yes_no(bool(shard["sizes_eq"]))
        if suffix == "sha256 ascending within shard":
            return yes_no(bool(shard["ascending"]))
        if suffix == "statuses outside shard vocabulary":
            return shard["out_of_vocab"]
    if category == "combined":
        if description == "combined rows (sum of shard rows)":
            return combined["rows"]
        if description.startswith("combined status "):
            return combined["counts"][description.removeprefix("combined status ")]
        if description == "combined bytes (sum of shard bytes)":
            return combined["bytes"]
        if description == "combined unique sha256":
            return combined["unique"]
        if description == "combined sha sequence equals full dev frame":
            return yes_no(bool(combined["frame_eq"]))
        if description == "pairwise cross-shard sha overlap":
            return combined["cross_overlap"]
        if description == "final window end":
            return combined["end"]
        if description == "combined statuses outside shard vocabulary":
            return combined["out_of_vocab"]
    if category == "dyn-176 summary":
        field = description.removeprefix("dyn-176 summary cell ").removesuffix(" vs derived")
        return value["summary"][field]
    raise KeyError(f"unmapped dyn-285 row: {category} / {description}")


def load_dyn285(path: Path) -> list[dict[str, str]]:
    header, rows = rows_of(path)
    if header != FIELDS:
        raise SystemExit(f"dyn-285 checks header is {header}, expected {FIELDS}")
    ids = [row["check_id"] for row in rows]
    if ids != [f"C{i:04d}" for i in range(1, len(rows) + 1)]:
        raise SystemExit("dyn-285 check_id sequence is not consecutive C0001..Cnnnn")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn285-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()

    source = args.dyn285_csv or (COMMITTED_DYN285 if COMMITTED_DYN285.is_file() else TMP_DYN285)
    if not source.is_file():
        print(f"dyn-285 checks CSV not found at {source}", file=sys.stderr)
        return 2
    published = load_dyn285(source)
    derived = derive_from_rows()

    records: list[dict[str, str]] = []
    for row in published:
        mine = str(rederived(derived, row["category"], row["description"]))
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
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)

    combined = derived["combined"]
    print(
        f"dyn285={len(published)} rows sha256={digest_of(source)} "
        f"MATCH={sum(1 for row in published if row['result'] == 'MATCH')}"
    )
    print(
        f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}"
    )
    print(
        f"combined: rows={combined['rows']} ok={combined['counts']['ok']} "
        f"bytes={combined['bytes']}"
    )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
