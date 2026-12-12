#!/usr/bin/env python3
"""dyn-149 audit: manifest ``size_bytes``/``sha256`` against corpus payloads.

The committed manifest (``manifests/corpus-manifest.csv``) already carries a
SHA-256 and a size per row.  This audit re-reads a deterministic sample of
``dev`` rows from the payload tree and compares both cells: a manifest row is
only trustworthy when the bytes it names still hash to the recorded digest.

Sample selection is deterministic and needs no RNG:

* keep ``split == "dev"`` rows (``held-out`` is never read);
* sort them by ``sha256`` (ties by ``local_path``);
* take the ``--offset``/``--limit`` window.

A prefix of a SHA-ordered set is a uniform sample without replacement: every
row has the same chance of falling below the cut, and re-running the audit on
the same manifest reproduces the same rows.  The sample is sharded by running
one window per ``cloud-build run`` on the build VM, then merged locally::

    # one shard (VM, foreground)
    python3 scripts/triage/audit_manifest_integrity.py \\
        --manifest manifests/corpus-manifest.csv \\
        --corpus-root "$HOME/catpart-corpus" \\
        --offset 0 --limit 60 --shard-id s0 --out-dir .runtime/dyn-149/s0

    # merge the shard directories into the committed family
    python3 scripts/triage/audit_manifest_integrity.py --merge \\
        .runtime/dyn-149/s0 .runtime/dyn-149/s1 \\
        .runtime/dyn-149/s2 .runtime/dyn-149/s3

    # corpus-free gate over the committed family
    python3 scripts/triage/audit_manifest_integrity.py --check

The committed family is three CSVs under ``docs/evidence/data``:

* ``dyn-149-manifest-rows.csv`` -- one row per sampled manifest row, with the
  expected size/SHA and the payload's measured size/SHA;
* ``dyn-149-manifest-shards.csv`` -- one row per window, counts recomputed
  from the row file;
* ``dyn-149-manifest-summary.csv`` -- totals plus the audited manifest's SHA.

``--selftest`` builds a synthetic corpus in a temporary directory (good,
size-only, SHA-only, both, missing and unreadable payloads, plus one
``held-out`` row that must stay out) and exercises shard, merge and check.
No CATIA binary, no real corpus and no OCCT are touched.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import io
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMITTED_DIR = REPO_ROOT / "docs/evidence/data"
DEFAULT_MANIFEST = REPO_ROOT / "manifests/corpus-manifest.csv"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT = Path("/tmp/dyn-149-audit")
DEFAULT_LIMIT = 240
DEFAULT_WORKERS = 8
SAMPLE_SPLIT = "dev"
HASH_CHUNK = 1 << 20

ROWS_NAME = "dyn-149-manifest-rows.csv"
SHARDS_NAME = "dyn-149-manifest-shards.csv"
SUMMARY_NAME = "dyn-149-manifest-summary.csv"

ROWS_HEADER = [
    "shard",
    "sha256",
    "split",
    "kind",
    "size_bytes",
    "local_path",
    "payload_bytes",
    "payload_sha256",
    "size_ok",
    "sha_ok",
    "status",
    "detail",
]
SHARDS_HEADER = [
    "shard",
    "offset",
    "limit",
    "rows",
    "ok",
    "size_mismatch",
    "sha_mismatch",
    "both_mismatch",
    "missing",
    "unreadable",
    "payload_bytes_hashed",
    "all_ok",
]
SUMMARY_HEADER = [
    "shards",
    "sample_rows",
    "sample_offset_min",
    "sample_offset_max",
    "manifest_rows",
    "dev_rows",
    "ok",
    "size_mismatch",
    "sha_mismatch",
    "both_mismatch",
    "missing",
    "unreadable",
    "payload_bytes_hashed",
    "sample_bytes_manifest",
    "all_ok",
    "manifest_sha256",
    "corpus_root",
]

STATUSES = ("ok", "size_mismatch", "sha_mismatch", "both_mismatch", "missing", "unreadable")
COUNT_KEYS = ("ok", "size_mismatch", "sha_mismatch", "both_mismatch", "missing", "unreadable")


def sha256_file(path: Path) -> tuple[int, str]:
    """Return ``(bytes_hashed, hex_digest)`` for one payload."""
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(HASH_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
    return total, digest.hexdigest()


def manifest_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(HASH_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields = set(reader.fieldnames or ())
        required = {"sha256", "kind", "size_bytes", "split", "local_path"}
        missing = sorted(required - fields)
        if missing:
            raise SystemExit(f"{path}: manifest lacks columns {missing}")
        rows = list(reader)
    seen: set[str] = set()
    for row in rows:
        sha = row["sha256"]
        if sha in seen:
            raise SystemExit(f"{path}: duplicate manifest sha256 {sha}")
        seen.add(sha)
        try:
            size = int(row["size_bytes"])
        except ValueError as exc:
            raise SystemExit(f"{path}: bad size_bytes for {sha}: {exc}") from exc
        if size < 0:
            raise SystemExit(f"{path}: negative size_bytes for {sha}")
    return rows


def dev_rows(rows: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    """The deterministic sample frame: dev rows sorted by SHA."""
    frame = [row for row in rows if row["split"] == SAMPLE_SPLIT]
    frame.sort(key=lambda row: (row["sha256"], row["local_path"]))
    return frame


def payload_path(corpus_root: Path, local_path: str) -> Path:
    rel = Path(local_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise SystemExit(f"refusing non-relative payload path: {local_path!r}")
    return corpus_root / rel


def verify_row(
    row: dict[str, str], corpus_root: Path, shard: str
) -> dict[str, str]:
    expected_size = int(row["size_bytes"])
    expected_sha = row["sha256"]
    record = {
        "shard": shard,
        "sha256": expected_sha,
        "split": row["split"],
        "kind": row["kind"],
        "size_bytes": row["size_bytes"],
        "local_path": row["local_path"],
        "payload_bytes": "",
        "payload_sha256": "",
        "size_ok": "no",
        "sha_ok": "no",
        "status": "missing",
        "detail": "",
    }
    path = payload_path(corpus_root, row["local_path"])
    try:
        actual_size, actual_sha = sha256_file(path)
    except FileNotFoundError:
        return record
    except OSError as exc:
        record["status"] = "unreadable"
        record["detail"] = type(exc).__name__
        return record
    record["payload_bytes"] = str(actual_size)
    record["payload_sha256"] = actual_sha
    size_ok = actual_size == expected_size
    sha_ok = actual_sha == expected_sha
    record["size_ok"] = "yes" if size_ok else "no"
    record["sha_ok"] = "yes" if sha_ok else "no"
    if size_ok and sha_ok:
        record["status"] = "ok"
    elif size_ok:
        record["status"] = "sha_mismatch"
    elif sha_ok:
        record["status"] = "size_mismatch"
    else:
        record["status"] = "both_mismatch"
    return record


def verify_window(
    frame: Sequence[dict[str, str]],
    corpus_root: Path,
    shard: str,
    workers: int,
) -> list[dict[str, str]]:
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(lambda row: verify_row(row, corpus_root, shard), frame))


def aggregate(
    shard: str, offset: int, limit: int, records: Sequence[dict[str, str]]
) -> dict[str, str]:
    counts = Counter(record["status"] for record in records)
    total = len(records)
    payload_bytes = sum(
        int(record["payload_bytes"]) for record in records if record["payload_bytes"]
    )
    result = {
        "shard": shard,
        "offset": str(offset),
        "limit": str(limit),
        "rows": str(total),
        "payload_bytes_hashed": str(payload_bytes),
        "all_ok": "yes" if total and counts["ok"] == total else "no",
    }
    for key in COUNT_KEYS:
        result[key] = str(counts[key])
    return result


def summarize(
    rows: Sequence[dict[str, str]],
    shards: Sequence[dict[str, str]],
    manifest_rows: int,
    dev_row_count: int,
    manifest_sha: str,
    corpus_root: Path,
) -> dict[str, str]:
    counts = Counter(row["status"] for row in rows if row["status"] in STATUSES)
    payload_bytes = sum(
        int(row["payload_bytes"]) for row in rows if row["payload_bytes"]
    )
    expected_bytes = sum(int(row["size_bytes"]) for row in rows)
    offsets = [int(shard["offset"]) for shard in shards]
    result = {
        "shards": str(len(shards)),
        "sample_rows": str(len(rows)),
        "sample_offset_min": str(min(offsets)) if offsets else "",
        "sample_offset_max": str(
            max(int(shard["offset"]) + int(shard["rows"]) for shard in shards)
        )
        if shards
        else "",
        "manifest_rows": str(manifest_rows),
        "dev_rows": str(dev_row_count),
        "payload_bytes_hashed": str(payload_bytes),
        "sample_bytes_manifest": str(expected_bytes),
        "all_ok": "yes"
        if rows and counts["ok"] == len(rows)
        else "no",
        "manifest_sha256": manifest_sha,
        "corpus_root": str(corpus_root),
    }
    for key in COUNT_KEYS:
        result[key] = str(counts[key])
    return result


def write_csv(path: Path, header: Sequence[str], rows: Sequence[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in header})
    tmp.replace(path)


def read_csv(path: Path, header: Sequence[str]) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != list(header):
            raise SystemExit(
                f"{path}: header {reader.fieldnames} != expected {list(header)}"
            )
        return list(reader)


def check_record(record: dict[str, str]) -> list[str]:
    """Return the coherence errors of one evidence row (empty when valid)."""
    errors: list[str] = []
    status = record["status"]
    size_ok = record["size_ok"]
    sha_ok = record["sha_ok"]
    if status not in STATUSES:
        return [f"unknown status {status!r}"]
    if record["split"] != SAMPLE_SPLIT:
        errors.append(f"{record['sha256']}: split {record['split']!r}")
    if int(record["size_bytes"]) < 0:
        errors.append(f"{record['sha256']}: negative size_bytes")
    if status == "ok":
        valid = (
            size_ok == "yes"
            and sha_ok == "yes"
            and record["payload_sha256"] == record["sha256"]
            and record["payload_bytes"] == record["size_bytes"]
        )
    elif status == "size_mismatch":
        valid = (
            size_ok == "no"
            and sha_ok == "yes"
            and record["payload_sha256"] == record["sha256"]
            and record["payload_bytes"] != record["size_bytes"]
        )
    elif status == "sha_mismatch":
        valid = (
            size_ok == "yes"
            and sha_ok == "no"
            and record["payload_sha256"] != record["sha256"]
            and record["payload_bytes"] == record["size_bytes"]
        )
    elif status == "both_mismatch":
        valid = (
            size_ok == "no"
            and sha_ok == "no"
            and record["payload_sha256"] != record["sha256"]
            and record["payload_bytes"] != record["size_bytes"]
        )
    elif status == "missing":
        valid = (
            size_ok == "no"
            and sha_ok == "no"
            and record["payload_sha256"] == ""
            and record["payload_bytes"] == ""
        )
    else:  # unreadable
        valid = (
            size_ok == "no"
            and sha_ok == "no"
            and record["payload_sha256"] == ""
            and record["payload_bytes"] == ""
            and record["detail"] != ""
        )
    if not valid:
        errors.append(f"{record['sha256']}: {status} flags do not cohere")
    if record["local_path"].startswith("/") or ".." in Path(record["local_path"]).parts:
        errors.append(f"{record['sha256']}: unsafe local_path")
    return errors


def run_verify(args: argparse.Namespace) -> int:
    manifest = args.manifest
    if not manifest.is_file():
        print(f"audit: manifest not found: {manifest}", file=sys.stderr)
        return 2
    if not args.corpus_root.is_dir():
        print(
            f"audit: corpus root not found: {args.corpus_root} "
            "(pass --corpus-root; the VM keeps it at $HOME/catpart-corpus)",
            file=sys.stderr,
        )
        return 2
    if args.offset < 0:
        print("audit: --offset must be >= 0", file=sys.stderr)
        return 2
    if args.limit <= 0:
        print("audit: --limit must be > 0", file=sys.stderr)
        return 2

    rows = read_manifest(manifest)
    frame = dev_rows(rows)
    window = frame[args.offset : args.offset + args.limit]
    if not window:
        print(
            f"audit: window offset={args.offset} limit={args.limit} selects no rows "
            f"(dev rows: {len(frame)})",
            file=sys.stderr,
        )
        return 2

    shard = args.shard_id or f"{args.offset:05d}-{args.offset + len(window):05d}"
    records = verify_window(window, args.corpus_root, shard, args.workers)
    shard_row = aggregate(shard, args.offset, args.limit, records)

    out_dir = args.out_dir
    write_csv(out_dir / ROWS_NAME, ROWS_HEADER, records)
    write_csv(out_dir / SHARDS_NAME, SHARDS_HEADER, [shard_row])

    print(
        f"audit: shard={shard} rows={shard_row['rows']} ok={shard_row['ok']} "
        f"size_mismatch={shard_row['size_mismatch']} "
        f"sha_mismatch={shard_row['sha_mismatch']} "
        f"both_mismatch={shard_row['both_mismatch']} "
        f"missing={shard_row['missing']} unreadable={shard_row['unreadable']} "
        f"bytes_hashed={shard_row['payload_bytes_hashed']}"
    )
    print(f"audit: wrote {out_dir / ROWS_NAME}")
    return 0


def run_merge(args: argparse.Namespace) -> int:
    manifest = args.manifest
    if not manifest.is_file():
        print(f"audit: manifest not found: {manifest}", file=sys.stderr)
        return 2
    rows: list[dict[str, str]] = []
    shards: list[dict[str, str]] = []
    seen_shards: set[str] = set()
    for directory in args.merge:
        shard_rows = read_csv(directory / ROWS_NAME, ROWS_HEADER)
        shard_meta = read_csv(directory / SHARDS_NAME, SHARDS_HEADER)
        if len(shard_meta) != 1:
            raise SystemExit(f"{directory}: expected exactly one shard row")
        meta = shard_meta[0]
        if meta["shard"] in seen_shards:
            raise SystemExit(f"{directory}: duplicate shard id {meta['shard']!r}")
        seen_shards.add(meta["shard"])
        measured = aggregate(meta["shard"], int(meta["offset"]), int(meta["limit"]), shard_rows)
        if measured != meta:
            raise SystemExit(
                f"{directory}: shard row does not recompute from its rows "
                f"({measured} != {meta})"
            )
        rows.extend(shard_rows)
        shards.append(meta)

    manifest_rows = read_manifest(manifest)
    frame = dev_rows(manifest_rows)
    shards.sort(key=lambda shard: int(shard["offset"]))
    for shard in shards:
        offset = int(shard["offset"])
        expected = frame[offset : offset + int(shard["limit"])]
        got = [row for row in rows if row["shard"] == shard["shard"]]
        if [row["sha256"] for row in got] != [row["sha256"] for row in expected]:
            raise SystemExit(
                f"shard {shard['shard']}: rows are not the deterministic window "
                f"offset={offset} limit={shard['limit']}"
            )
        if len(got) != int(shard["rows"]):
            raise SystemExit(f"shard {shard['shard']}: row count drifted")
    windows = sorted(
        (int(shard["offset"]), int(shard["offset"]) + int(shard["rows"]))
        for shard in shards
    )
    for (_, previous_end), (start, _) in zip(windows, windows[1:]):
        if start < previous_end:
            raise SystemExit("shard windows overlap")

    rows.sort(key=lambda row: row["sha256"])
    if len({row["sha256"] for row in rows}) != len(rows):
        raise SystemExit("duplicate sha256 across shards")
    for row in rows:
        problems = check_record(row)
        if problems:
            raise SystemExit("; ".join(problems))

    summary = summarize(
        rows,
        shards,
        len(manifest_rows),
        len(frame),
        manifest_digest(manifest),
        args.corpus_root,
    )
    out_dir = args.out_dir
    write_csv(out_dir / ROWS_NAME, ROWS_HEADER, rows)
    write_csv(out_dir / SHARDS_NAME, SHARDS_HEADER, shards)
    write_csv(out_dir / SUMMARY_NAME, SUMMARY_HEADER, [summary])
    print(
        f"audit: merged {summary['shards']} shards, {summary['sample_rows']} rows, "
        f"ok={summary['ok']} mismatches="
        f"{int(summary['size_mismatch']) + int(summary['sha_mismatch']) + int(summary['both_mismatch'])} "
        f"missing={summary['missing']} unreadable={summary['unreadable']} "
        f"all_ok={summary['all_ok']}"
    )
    print(f"audit: wrote {out_dir / ROWS_NAME}")
    return 0


def run_check(directory: Path, min_rows: int = 200) -> int:
    try:
        rows = read_csv(directory / ROWS_NAME, ROWS_HEADER)
        shards = read_csv(directory / SHARDS_NAME, SHARDS_HEADER)
        summaries = read_csv(directory / SUMMARY_NAME, SUMMARY_HEADER)
    except OSError as exc:
        print(f"check: cannot read family under {directory}: {exc}", file=sys.stderr)
        return 1
    if len(summaries) != 1:
        print("check: summary must hold exactly one row", file=sys.stderr)
        return 1
    summary = summaries[0]

    problems: list[str] = []
    if len(rows) < min_rows:
        problems.append(f"sample has {len(rows)} rows, need >= {min_rows}")
    shas = [row["sha256"] for row in rows]
    if shas != sorted(shas):
        problems.append("rows are not sorted by sha256")
    if len(set(shas)) != len(shas):
        problems.append("duplicate sha256 in rows")

    counts = Counter(row["status"] for row in rows)
    for row in rows:
        problems.extend(check_record(row))

    shards.sort(key=lambda shard: int(shard["offset"]))
    grouped = {shard["shard"]: [] for shard in shards}
    for row in rows:
        if row["shard"] not in grouped:
            problems.append(f"{row['sha256']}: unknown shard {row['shard']!r}")
        else:
            grouped[row["shard"]].append(row)
    for shard in shards:
        measured = aggregate(
            shard["shard"], int(shard["offset"]), int(shard["limit"]), grouped[shard["shard"]]
        )
        if measured != shard:
            problems.append(f"shard {shard['shard']}: aggregate does not recompute")

    measured_summary = summarize(
        rows,
        shards,
        int(summary["manifest_rows"]),
        int(summary["dev_rows"]),
        summary["manifest_sha256"],
        summary["corpus_root"],
    )
    for field in SUMMARY_HEADER:
        if measured_summary[field] != summary[field]:
            problems.append(
                f"summary.{field}: {summary[field]!r} != recomputed {measured_summary[field]!r}"
            )
    if summary["all_ok"] == "yes" and counts["ok"] != len(rows):
        problems.append("summary claims all_ok but rows disagree")

    if problems:
        for problem in problems:
            print(f"check: FAIL {problem}", file=sys.stderr)
        return 1
    if not (
        int(summary["dev_rows"]) >= int(summary["sample_rows"])
        and int(summary["manifest_rows"]) >= int(summary["dev_rows"])
        and int(summary["sample_offset_max"]) <= int(summary["dev_rows"])
    ):
        print("check: FAIL summary row counts are inconsistent", file=sys.stderr)
        return 1
    if len(summary["manifest_sha256"]) != 64 or any(
        char not in "0123456789abcdef" for char in summary["manifest_sha256"]
    ):
        print("check: FAIL manifest_sha256 is not a lowercase SHA-256", file=sys.stderr)
        return 1
    print(
        f"check: OK {len(rows)} rows from {len(shards)} shards, "
        f"ok={counts['ok']} mismatches="
        f"{counts['size_mismatch'] + counts['sha_mismatch'] + counts['both_mismatch']} "
        f"missing={counts['missing']} unreadable={counts['unreadable']} "
        f"all_ok={summary['all_ok']}"
    )
    return 0


def selftest() -> int:
    import tempfile

    def build(manifest_path: Path, corpus: Path) -> dict[str, str]:
        # Each dev case isolates one outcome: same bytes/size (ok), manifest
        # size off by one (size-only), same size with other bytes (sha-only),
        # both off, a directory instead of a file (unreadable) and no file at
        # all (missing).  The held-out row must never enter the sample.
        good = b"good-payload"
        size = b"size-payload"
        sha = b"sha-payload"
        both = b"both-payload"
        unreadable = b"directory-payload"
        heldout = b"held-out-payload"
        cases = [
            ("good", good, len(good), hashlib.sha256(good).hexdigest(), "dev"),
            ("size", size, len(size) + 1, hashlib.sha256(size).hexdigest(), "dev"),
            ("sha", b"SHA-payload", len(sha), hashlib.sha256(b"other-payload").hexdigest(), "dev"),
            (
                "both",
                b"different",
                len(both) + 1,
                hashlib.sha256(b"other-longer-payload").hexdigest(),
                "dev",
            ),
            (
                "unreadable",
                None,
                len(unreadable),
                hashlib.sha256(unreadable).hexdigest(),
                "dev",
            ),
            ("missing", None, 17, "0" * 64, "dev"),
            (
                "heldout",
                heldout,
                len(heldout),
                hashlib.sha256(heldout).hexdigest(),
                "held-out",
            ),
        ]
        status = {
            "good": "ok",
            "size": "size_mismatch",
            "sha": "sha_mismatch",
            "both": "both_mismatch",
            "unreadable": "unreadable",
        }
        rows = []
        for name, data, size_bytes, sha256, split in cases:
            rel = Path("corpus") / "self" / name
            path = corpus / rel
            if name == "unreadable":
                path.mkdir(parents=True)
            elif data is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            rows.append(
                {
                    "sha256": sha256,
                    "kind": "part",
                    "size_bytes": str(size_bytes),
                    "split": split,
                    "local_path": str(rel),
                }
            )
        rows.sort(key=lambda row: row["sha256"])
        with manifest_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["sha256", "kind", "size_bytes", "split", "local_path"],
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(rows)
        return status

    with tempfile.TemporaryDirectory(prefix="dyn-149-selftest-") as temp:
        root = Path(temp)
        manifest = root / "manifest.csv"
        corpus = root / "corpus-root"
        expected_status = build(manifest, corpus)

        shard_dirs = [root / "s0", root / "s1"]
        verify_args = [
            "--manifest",
            str(manifest),
            "--corpus-root",
            str(corpus),
            "--workers",
            "2",
        ]
        for index, (offset, limit) in enumerate(((0, 3), (3, 4))):
            code = run_verify(
                _parse(
                    verify_args
                    + ["--offset", str(offset), "--limit", str(limit)]
                    + ["--out-dir", str(shard_dirs[index])]
                )
            )
            if code != 0:
                print("selftest: FAIL shard verify", file=sys.stderr)
                return 1

        verified = read_csv(shard_dirs[0] / ROWS_NAME, ROWS_HEADER) + read_csv(
            shard_dirs[1] / ROWS_NAME, ROWS_HEADER
        )
        by_path = {row["local_path"]: row["status"] for row in verified}
        for name, status in expected_status.items():
            got = by_path.get(f"corpus/self/{name}")
            if got != status:
                print(
                    f"selftest: FAIL {name}: status {got!r} != {status!r}",
                    file=sys.stderr,
                )
                return 1
        if by_path.get("corpus/self/missing") != "missing":
            print("selftest: FAIL missing payload not flagged", file=sys.stderr)
            return 1
        if "corpus/self/heldout" in by_path:
            print("selftest: FAIL held-out row leaked into the sample", file=sys.stderr)
            return 1
        if len(by_path) != 6:
            print(f"selftest: FAIL expected 6 sampled rows, got {len(by_path)}", file=sys.stderr)
            return 1

        out = root / "merged"
        code = run_merge(
            _parse(
                [
                    "--manifest",
                    str(manifest),
                    "--corpus-root",
                    str(corpus),
                    "--out-dir",
                    str(out),
                    "--merge",
                    str(shard_dirs[0]),
                    str(shard_dirs[1]),
                ]
            )
        )
        if code != 0:
            print("selftest: FAIL merge", file=sys.stderr)
            return 1
        summary = read_csv(out / SUMMARY_NAME, SUMMARY_HEADER)[0]
        if summary["sample_rows"] != "6" or summary["all_ok"] != "no":
            print(f"selftest: FAIL summary {summary}", file=sys.stderr)
            return 1
        if summary["missing"] != "1" or summary["unreadable"] != "1":
            print(f"selftest: FAIL counts {summary}", file=sys.stderr)
            return 1

        if run_check(out, min_rows=1) != 0:
            print("selftest: FAIL check on the merged family", file=sys.stderr)
            return 1
        tampered = read_csv(out / SUMMARY_NAME, SUMMARY_HEADER)
        tampered[0]["sample_rows"] = "999"
        write_csv(out / SUMMARY_NAME, SUMMARY_HEADER, tampered)
        with contextlib.redirect_stderr(io.StringIO()):
            tampered_code = run_check(out, min_rows=1)
        if tampered_code == 0:
            print("selftest: FAIL check accepted a tampered summary", file=sys.stderr)
            return 1

    print("selftest: OK (6 statuses, 2 shards, merge and check roundtrip)")
    return 0



def _parse(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="audit_manifest_integrity",
        description="audit manifest size_bytes/sha256 against corpus payloads",
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--shard-id", default="")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--merge", nargs="+", type=Path, metavar="SHARD_DIR")
    mode.add_argument("--check", nargs="?", const=COMMITTED_DIR, type=Path)
    mode.add_argument("--selftest", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse(sys.argv[1:] if argv is None else argv)
    if args.selftest:
        return selftest()
    if args.check is not None:
        return run_check(args.check)
    if args.merge:
        return run_merge(args)
    return run_verify(args)


if __name__ == "__main__":
    raise SystemExit(main())
