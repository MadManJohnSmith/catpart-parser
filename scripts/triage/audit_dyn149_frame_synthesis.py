#!/usr/bin/env python3
"""dyn-176: synthesize the full dyn-149 manifest-integrity frame.

The dyn-149 audit re-hashed the ``dev`` frame of
``manifests/corpus-manifest.csv`` in six contiguous windows, each committed
as a compact ``sha256,size,status`` CSV.  This script combines those six
shard files and proves they are the complete frame, not just six plausible
lists:

* the frame is the manifest's ``split == dev`` rows sorted by
  ``(sha256, local_path)`` -- the same definition as
  :mod:`audit_manifest_integrity`;
* the shards are ordered ``s1..s6`` and cover it as disjoint windows whose
  cumulative offsets start at 0 (expected ``0/292/584/876/1168/1460``);
* every shard row's ``sha256`` and ``size`` equals the manifest row at that
  offset, so there are no duplicates, no holes and no rows from another
  window;
* the summary CSV recomputes the frame totals from the shard rows.

The shard CSVs already carry the audit verdicts; no payload is re-read and
no corpus or VM is needed.

Usage::

    # normal run (S1-S6 committed under docs/evidence/data)
    python3 scripts/triage/audit_dyn149_frame_synthesis.py

    # S5 not merged yet: read it from PR #231 without committing it
    git show origin/fleet/dyn-154-manifest-integrity-shard-s5:\
docs/evidence/data/dyn-149-full-shard-s5.csv > .runtime/dyn-176/s5.csv
    python3 scripts/triage/audit_dyn149_frame_synthesis.py \
        --shard s5=.runtime/dyn-176/s5.csv

    # corpus-free gate over the committed summary
    python3 scripts/triage/audit_dyn149_frame_synthesis.py --check

    # synthetic frame and mutation checks
    python3 scripts/triage/audit_dyn149_frame_synthesis.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from audit_manifest_integrity import (  # noqa: E402
    dev_rows,
    manifest_digest,
    read_manifest,
)

REPO_ROOT = HERE.parents[1]
DEFAULT_MANIFEST = REPO_ROOT / "manifests/corpus-manifest.csv"
DEFAULT_DATA_DIR = REPO_ROOT / "docs/evidence/data"
SUMMARY_NAME = "dyn-176-manifest-frame-summary.csv"

SHARD_IDS = tuple(f"s{index}" for index in range(1, 7))
SHARD_HEADER = ["sha256", "size", "status"]
STATUSES = ("ok", "size", "sha", "missing", "unreadable")
SUMMARY_HEADER = [
    "shards",
    "frame_rows",
    "dev_rows",
    "manifest_rows",
    "offsets",
    "shard_rows",
    "ok",
    "size",
    "sha",
    "missing",
    "unreadable",
    "total_bytes",
    "all_ok",
    "manifest_sha256",
]


class SynthesisError(Exception):
    """Structural drift between the shard CSVs and the manifest frame."""


@dataclass(frozen=True)
class Shard:
    shard_id: str
    rows: list[dict[str, str]]


def shard_key(shard_id: str) -> int:
    return int(shard_id[1:])


def read_shard(path: Path) -> list[dict[str, str]]:
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != SHARD_HEADER:
                raise SynthesisError(
                    f"{path}: header {reader.fieldnames} != {SHARD_HEADER}"
                )
            rows = list(reader)
    except OSError as exc:
        raise SynthesisError(f"{path}: cannot read shard CSV: {exc}") from exc
    if not rows:
        raise SynthesisError(f"{path}: empty shard CSV")
    problems: list[str] = []
    for row in rows:
        sha = row["sha256"]
        if len(sha) != 64 or any(char not in "0123456789abcdef" for char in sha):
            problems.append(f"{path}: not a lowercase SHA-256: {sha!r}")
        try:
            size = int(row["size"])
        except ValueError:
            problems.append(f"{path}: bad size for {sha}: {row['size']!r}")
        else:
            if size < 0:
                problems.append(f"{path}: negative size for {sha}")
        if row["status"] not in STATUSES:
            problems.append(f"{path}: unknown status {row['status']!r} for {sha}")
    if problems:
        raise SynthesisError("; ".join(problems))
    return rows


def resolve_shards(data_dir: Path, overrides: Sequence[str]) -> list[Shard]:
    paths = {
        shard_id: data_dir / f"dyn-149-full-shard-{shard_id}.csv"
        for shard_id in SHARD_IDS
    }
    for override in overrides:
        shard_id, separator, raw_path = override.partition("=")
        if not separator or not raw_path:
            raise SynthesisError(
                f"--shard expects ID=PATH, got {override!r}"
            )
        if shard_id not in paths:
            raise SynthesisError(
                f"--shard {shard_id!r} is not one of {', '.join(SHARD_IDS)}"
            )
        paths[shard_id] = Path(raw_path)
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        hint = (
            " (S5 may still live on its PR branch; pass "
            "--shard s5=PATH after `git show`)"
            if any(
                Path(path).name == "dyn-149-full-shard-s5.csv" for path in missing
            )
            else ""
        )
        raise SynthesisError("missing shard CSV(s): " + ", ".join(missing) + hint)
    return [
        Shard(shard_id, read_shard(paths[shard_id]))
        for shard_id in sorted(paths, key=shard_key)
    ]


def synthesize(
    frame: Sequence[dict[str, str]],
    shards: Sequence[Shard],
    manifest_rows: int,
    manifest_sha: str,
) -> dict[str, str]:
    """Verify the shards are exactly ``frame`` and return the summary row."""
    if not shards:
        raise SynthesisError("no shards to synthesize")
    problems: list[str] = []

    shards = sorted(shards, key=lambda shard: shard_key(shard.shard_id))
    got_ids = [shard.shard_id for shard in shards]
    expected_ids = list(SHARD_IDS[: len(shards)])
    if got_ids != expected_ids:
        problems.append(f"shard ids {got_ids} != {expected_ids}")

    rows: list[dict[str, str]] = []
    offsets: list[int] = []
    shard_counts: list[str] = []
    offset = 0
    for shard in shards:
        expected = frame[offset : offset + len(shard.rows)]
        got_shas = [row["sha256"] for row in shard.rows]
        expected_shas = [row["sha256"] for row in expected]
        if got_shas != expected_shas:
            if len(shard.rows) != len(expected):
                problems.append(
                    f"{shard.shard_id}: {len(shard.rows)} rows at offset "
                    f"{offset}, frame has {len(expected)}"
                )
            else:
                problems.append(
                    f"{shard.shard_id}: rows at offset {offset} are not the "
                    "manifest window (first differing sha "
                    f"{next((a for a, b in zip(got_shas, expected_shas) if a != b), '?')})"
                )
        got_sizes = [row["size"] for row in shard.rows]
        expected_sizes = [row["size_bytes"] for row in expected]
        if got_sizes != expected_sizes:
            problems.append(
                f"{shard.shard_id}: size cells at offset {offset} do not "
                "match manifest size_bytes"
            )
        offsets.append(offset)
        shard_counts.append(f"{shard.shard_id}={len(shard.rows)}")
        rows.extend(shard.rows)
        offset += len(shard.rows)

    if offset != len(frame):
        problems.append(f"shards cover {offset} rows, dev frame has {len(frame)}")
    frame_shas = [row["sha256"] for row in frame]
    row_shas = [row["sha256"] for row in rows]
    if row_shas != frame_shas:
        problems.append("combined shard rows are not the complete dev frame")
    if len(set(row_shas)) != len(row_shas):
        problems.append("duplicate sha256 across shards")
    if row_shas != sorted(row_shas):
        problems.append("combined rows are not ordered by sha256")
    if problems:
        raise SynthesisError("; ".join(problems))

    counts = Counter(row["status"] for row in rows)
    total_bytes = sum(int(row["size"]) for row in rows)
    expected_bytes = sum(int(row["size_bytes"]) for row in frame)
    if total_bytes != expected_bytes:
        problems.append(
            f"shard bytes {total_bytes} != manifest frame bytes {expected_bytes}"
        )
    if problems:
        raise SynthesisError("; ".join(problems))

    summary = {
        "shards": len(shards),
        "frame_rows": len(rows),
        "dev_rows": len(frame),
        "manifest_rows": manifest_rows,
        "offsets": ";".join(str(value) for value in offsets),
        "shard_rows": ";".join(shard_counts),
        "total_bytes": total_bytes,
        "all_ok": "yes" if counts["ok"] == len(rows) else "no",
        "manifest_sha256": manifest_sha,
    }
    for status in STATUSES:
        summary[status] = counts[status]
    return {field: str(summary[field]) for field in SUMMARY_HEADER}


def write_summary(path: Path, summary: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=SUMMARY_HEADER, lineterminator="\n"
        )
        writer.writeheader()
        writer.writerow(summary)
    tmp.replace(path)


def read_summary(path: Path) -> dict[str, str]:
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != SUMMARY_HEADER:
                raise SynthesisError(
                    f"{path}: header {reader.fieldnames} != {SUMMARY_HEADER}"
                )
            rows = list(reader)
    except OSError as exc:
        raise SynthesisError(f"{path}: cannot read summary CSV: {exc}") from exc
    if len(rows) != 1:
        raise SynthesisError(f"{path}: expected exactly one summary row")
    return rows[0]


def build(manifest: Path, data_dir: Path, overrides: Sequence[str]) -> tuple[
    dict[str, str], list[Shard]
]:
    if not manifest.is_file():
        raise SynthesisError(f"manifest not found: {manifest}")
    manifest_rows = read_manifest(manifest)
    frame = dev_rows(manifest_rows)
    shards = resolve_shards(data_dir, overrides)
    summary = synthesize(
        frame,
        shards,
        len(manifest_rows),
        manifest_digest(manifest),
    )
    return summary, shards


def run(args: argparse.Namespace) -> int:
    out = args.out or args.data_dir / SUMMARY_NAME
    try:
        summary, _ = build(args.manifest, args.data_dir, args.shard)
        if args.check:
            committed = read_summary(out)
            drift = [
                f"{field}: committed {committed[field]!r} != recomputed {summary[field]!r}"
                for field in SUMMARY_HEADER
                if committed[field] != summary[field]
            ]
            if drift:
                raise SynthesisError("; ".join(drift))
            print(
                f"check: OK {summary['frame_rows']} rows from "
                f"{summary['shards']} shards, offsets {summary['offsets']}, "
                f"ok={summary['ok']} mismatches="
                f"{int(summary['size']) + int(summary['sha'])} "
                f"missing={summary['missing']} unreadable={summary['unreadable']} "
                f"bytes={summary['total_bytes']}"
            )
            return 0
        write_summary(out, summary)
    except SynthesisError as exc:
        print(f"audit: FAIL {exc}", file=sys.stderr)
        return 1
    print(
        f"audit: synthesized {summary['frame_rows']} rows from "
        f"{summary['shards']} shards, offsets {summary['offsets']}, "
        f"ok={summary['ok']} size={summary['size']} sha={summary['sha']} "
        f"missing={summary['missing']} unreadable={summary['unreadable']} "
        f"bytes={summary['total_bytes']} all_ok={summary['all_ok']}"
    )
    print(f"audit: wrote {out}")
    return 0


def _selftest_manifest(count: int) -> list[dict[str, str]]:
    rows = []
    for index in range(count):
        payload = f"dev-payload-{index}".encode()
        rows.append(
            {
                "sha256": hashlib.sha256(payload).hexdigest(),
                "kind": "part",
                "size_bytes": str(100 + index),
                "split": "dev",
                "local_path": f"corpus/dev/{index}.CATPart",
            }
        )
    rows.append(
        {
            "sha256": hashlib.sha256(b"heldout").hexdigest(),
            "kind": "part",
            "size_bytes": "7",
            "split": "heldout",
            "local_path": "corpus/heldout/secret.CATPart",
        }
    )
    return rows


def _write_manifest(path: Path, rows: Sequence[dict[str, str]]) -> None:
    header = ["sha256", "kind", "size_bytes", "split", "local_path"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row[field] for field in header})


def selftest() -> int:
    manifest_rows = _selftest_manifest(12)
    frame = dev_rows(manifest_rows)
    statuses = ["ok", "size", "sha", "missing", "unreadable", "ok"]
    shards = [
        Shard(
            shard_id,
            [
                {
                    "sha256": row["sha256"],
                    "size": row["size_bytes"],
                    "status": statuses[index],
                }
                for row in frame[index * 2 : index * 2 + 2]
            ],
        )
        for index, shard_id in enumerate(SHARD_IDS)
    ]

    try:
        summary = synthesize(
            frame, shards, len(manifest_rows), "0" * 64
        )
    except SynthesisError as exc:
        print(f"selftest: FAIL good frame rejected: {exc}", file=sys.stderr)
        return 1
    expected = {
        "frame_rows": "12",
        "ok": "4",
        "size": "2",
        "sha": "2",
        "missing": "2",
        "unreadable": "2",
        "offsets": "0;2;4;6;8;10",
        "all_ok": "no",
    }
    drift = {
        field: (summary[field], value)
        for field, value in expected.items()
        if summary[field] != value
    }
    if drift:
        print(f"selftest: FAIL summary drift: {drift}", file=sys.stderr)
        return 1

    mutations: list[tuple[str, list[Shard]]] = []
    extra = Shard("s6", [dict(row) for row in shards[5].rows] + [dict(shards[5].rows[0])])
    mutations.append(("duplicate row", shards[:5] + [extra]))
    dropped = Shard("s6", [dict(shards[5].rows[0])])
    mutations.append(("dropped row", shards[:5] + [dropped]))
    swapped = Shard("s6", [dict(row) for row in reversed(shards[5].rows)])
    mutations.append(("reordered rows", shards[:5] + [swapped]))
    bad_size = [
        dict(shard.rows[0], size=str(int(shard.rows[0]["size"]) + 1))
        for shard in [shards[0]]
    ]
    mutations.append(
        ("drifted size", [Shard("s1", bad_size)] + shards[1:])
    )
    for label, mutated in mutations:
        try:
            synthesize(frame, mutated, len(manifest_rows), "0" * 64)
        except SynthesisError:
            continue
        print(f"selftest: FAIL mutation not caught: {label}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        _write_manifest(data_dir / "manifest.csv", manifest_rows)
        for shard in shards:
            with (data_dir / f"dyn-149-full-shard-{shard.shard_id}.csv").open(
                "w", newline="", encoding="utf-8"
            ) as handle:
                writer = csv.DictWriter(
                    handle, fieldnames=SHARD_HEADER, lineterminator="\n"
                )
                writer.writeheader()
                writer.writerows(shard.rows)
        loaded = resolve_shards(data_dir, [])
        if [shard.rows for shard in loaded] != [shard.rows for shard in shards]:
            print("selftest: FAIL shard round-trip drifted", file=sys.stderr)
            return 1
        bad = data_dir / "dyn-149-full-shard-s1.csv"
        bad.write_text("sha256,size,status\n" + "not-a-sha,1,ok\n")
        try:
            resolve_shards(data_dir, [])
        except SynthesisError:
            pass
        else:
            print("selftest: FAIL malformed shard accepted", file=sys.stderr)
            return 1

    print("selftest: OK frame synthesis, totals and mutations")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="audit_dyn149_frame_synthesis",
        description=(
            "combine the dyn-149 shard CSVs into the full dev frame and "
            "verify it against the committed manifest"
        ),
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument(
        "--shard",
        action="append",
        default=[],
        metavar="ID=PATH",
        help="override one shard CSV (e.g. s5=.runtime/.../s5.csv)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help=f"summary CSV path (default: <data-dir>/{SUMMARY_NAME})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute and compare against the committed summary; no write",
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="run the synthetic frame and mutation checks",
    )
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
