#!/usr/bin/env python3
"""Independent recount of dyn-149/dyn-176 from the six shard rows.

Ticket ``dyn-285-dyn149-recount``. This script re-derives every total by
summing/counting the rows of ``docs/evidence/data/dyn-149-full-shard-s1.csv``
.. ``s6.csv`` (``sha256,size,status``) and by partitioning
``manifests/corpus-manifest.csv`` into its ``dev`` frame sorted by
``(sha256, local_path)``. No aggregate from dyn-149 or dyn-176 is an input
to the derivation: the dyn-176 summary CSV and the dyn-176 per-shard table
are loaded only afterwards, read-only, as comparison targets. Its only
write is ``docs/evidence/data/dyn-285-dyn149-recount-checks.csv``. No corpus
payload, STEP file, runtime JSONL or held-out v2 data is read.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = DATA / "dyn-285-dyn149-recount-checks.csv"
SUMMARY_176 = DATA / "dyn-176-manifest-frame-summary.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
SHARD_IDS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
EXPECTED_MANIFEST_SHA256 = "dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164"
EXPECTED_MANIFEST_ROWS = 1824
EXPECTED_DEV_ROWS = 1751
EXPECTED_TOTAL_BYTES = 3426349028
EXPECTED_OFFSETS = (0, 292, 584, 876, 1168, 1460)
# Published per-shard table of dyn-176 (comparison target only, never summed).
EXPECTED_SHARDS = {
    "s1": (292, 755618118),
    "s2": (292, 624372742),
    "s3": (292, 550462503),
    "s4": (292, 332197449),
    "s5": (292, 945093194),
    "s6": (291, 218605022),
}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def build_checks() -> list[tuple[str, str, str, str]]:
    checks: list[tuple[str, str, str, str]] = []

    def add(category: str, description: str, expected: object, observed: object) -> None:
        checks.append((category, description, str(expected), str(observed)))

    manifest_sha = file_sha256(MANIFEST)
    _, manifest_rows = read_rows(MANIFEST)
    frame = sorted(
        (row for row in manifest_rows if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_sha = [row["sha256"] for row in frame]
    frame_by_sha = {row["sha256"]: row for row in frame}
    frame_bytes = sum(int(row["size_bytes"]) for row in frame)

    add("manifest", "manifest file sha256", EXPECTED_MANIFEST_SHA256, manifest_sha)
    add("manifest", "manifest rows", EXPECTED_MANIFEST_ROWS, len(manifest_rows))
    add("manifest", "dev rows", EXPECTED_DEV_ROWS, len(frame))
    add(
        "manifest",
        "non-dev rows (manifest minus dev)",
        EXPECTED_MANIFEST_ROWS - EXPECTED_DEV_ROWS,
        len(manifest_rows) - len(frame),
    )
    add("frame", "dev frame bytes (sum of size_bytes)", EXPECTED_TOTAL_BYTES, frame_bytes)
    add("frame", "dev frame unique sha256", EXPECTED_DEV_ROWS, len(set(frame_sha)))
    add("frame", "dev frame sorted by sha256", "yes", "yes" if frame_sha == sorted(frame_sha) else "no")

    shards: dict[str, dict[str, object]] = {}
    combined_sha: list[str] = []
    offset = 0
    for shard_id in SHARD_IDS:
        path = DATA / f"dyn-149-full-shard-{shard_id}.csv"
        header, rows = read_rows(path)
        sha_list = [row["sha256"] for row in rows]
        counts = Counter(row["status"] for row in rows)
        shard_bytes = sum(int(row["size"]) for row in rows)
        expected_rows, expected_bytes = EXPECTED_SHARDS[shard_id]
        expected_offset = EXPECTED_OFFSETS[SHARD_IDS.index(shard_id)]
        window = frame[offset : offset + len(rows)]
        sizes_match = all(
            row["sha256"] in frame_by_sha
            and int(row["size"]) == int(frame_by_sha[row["sha256"]]["size_bytes"])
            for row in rows
        )
        shards[shard_id] = {
            "offset": offset,
            "rows": len(rows),
            "bytes": shard_bytes,
            "counts": counts,
            "sha": sha_list,
        }
        add(
            f"shard {shard_id}",
            f"{shard_id} header",
            "sha256,size,status",
            ",".join(header),
        )
        add(f"shard {shard_id}", f"{shard_id} offset", expected_offset, offset)
        add(f"shard {shard_id}", f"{shard_id} rows", expected_rows, len(rows))
        add(f"shard {shard_id}", f"{shard_id} bytes (sum of size cells)", expected_bytes, shard_bytes)
        for status in STATUSES:
            expected_status = len(rows) if status == "ok" else 0
            if status == "ok":
                expected_status = expected_rows
            add(f"shard {shard_id}", f"{shard_id} status {status}", expected_status, counts[status])
        add(f"shard {shard_id}", f"{shard_id} unique sha256", len(rows), len(set(sha_list)))
        add(
            f"shard {shard_id}",
            f"{shard_id} sha sequence equals frame window",
            "yes",
            "yes" if sha_list == [row["sha256"] for row in window] else "no",
        )
        add(
            f"shard {shard_id}",
            f"{shard_id} size cells equal manifest size_bytes",
            "yes",
            "yes" if sizes_match else "no",
        )
        add(
            f"shard {shard_id}",
            f"{shard_id} sha256 ascending within shard",
            "yes",
            "yes" if sha_list == sorted(sha_list) else "no",
        )
        add(
            f"shard {shard_id}",
            f"{shard_id} statuses outside shard vocabulary",
            0,
            sum(count for name, count in counts.items() if name not in STATUSES),
        )
        combined_sha.extend(sha_list)
        offset += len(rows)

    totals: Counter[str] = Counter()
    for shard in shards.values():
        totals.update(shard["counts"])
    total_bytes = sum(int(shard["bytes"]) for shard in shards.values())
    set_by_shard = [set(shard["sha"]) for shard in shards.values()]
    overlap = sum(
        len(set_by_shard[i] & set_by_shard[j])
        for i in range(len(set_by_shard))
        for j in range(i + 1, len(set_by_shard))
    )
    add("combined", "combined rows (sum of shard rows)", EXPECTED_DEV_ROWS, len(combined_sha))
    for status in STATUSES:
        expected_status = EXPECTED_DEV_ROWS if status == "ok" else 0
        add("combined", f"combined status {status}", expected_status, totals[status])
    add("combined", "combined bytes (sum of shard bytes)", EXPECTED_TOTAL_BYTES, total_bytes)
    add("combined", "combined unique sha256", EXPECTED_DEV_ROWS, len(set(combined_sha)))
    add(
        "combined",
        "combined sha sequence equals full dev frame",
        "yes",
        "yes" if combined_sha == frame_sha else "no",
    )
    add("combined", "pairwise cross-shard sha overlap", 0, overlap)
    add("combined", "final window end", EXPECTED_DEV_ROWS, offset)
    add(
        "combined",
        "combined statuses outside shard vocabulary",
        0,
        sum(count for name, count in totals.items() if name not in STATUSES),
    )
    all_ok = "yes" if totals["ok"] == len(combined_sha) and total_bytes == EXPECTED_TOTAL_BYTES else "no"

    derived_summary = {
        "shards": str(len(SHARD_IDS)),
        "frame_rows": str(len(combined_sha)),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest_rows)),
        "offsets": ";".join(str(shard["offset"]) for shard in shards.values()),
        "shard_rows": ";".join(f"{sid}={shards[sid]['rows']}" for sid in SHARD_IDS),
        "ok": str(totals["ok"]),
        "size": str(totals["size"]),
        "sha": str(totals["sha"]),
        "missing": str(totals["missing"]),
        "unreadable": str(totals["unreadable"]),
        "total_bytes": str(total_bytes),
        "all_ok": all_ok,
        "manifest_sha256": manifest_sha,
    }
    _, summary_rows = read_rows(SUMMARY_176)
    published = summary_rows[0]
    for field in derived_summary:
        add(
            "dyn-176 summary",
            f"dyn-176 summary cell {field} vs derived",
            published[field],
            derived_summary[field],
        )
    return checks


def to_records(checks: list[tuple[str, str, str, str]]) -> list[dict[str, str]]:
    records = []
    for index, (category, description, expected, observed) in enumerate(checks, start=1):
        records.append(
            {
                "check_id": f"C{index:04d}",
                "category": category,
                "description": description,
                "expected": expected,
                "observed": observed,
                "result": "MATCH" if expected == observed else "MISMATCH",
            }
        )
    return records


def write_checks(records: list[dict[str, str]]) -> None:
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--build", action="store_true", help="write the checks CSV")
    group.add_argument("--check", action="store_true", help="compare against the committed checks CSV")
    args = parser.parse_args()
    records = to_records(build_checks())
    mismatches = sum(1 for record in records if record["result"] != "MATCH")
    if args.build:
        write_checks(records)
    else:
        _, committed = read_rows(OUT)
        if committed != records:
            print(f"check: committed {OUT} does not match recomputation", file=sys.stderr)
            return 1
    print(f"{len(records)} checks, {mismatches} mismatches")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
