#!/usr/bin/env python3
"""Evaluate the version differ on every adjacent revision pair (dyn-34).

Reads the dev revision manifest, pairs consecutive revisions of each file
(721 adjacent pairs), runs :func:`catpart.diff.diff_versions` on each pair
and writes the two evidence CSVs:

- ``version-diff-pairs.csv`` -- one row per pair: the counted semantic
  entries per section, the geometric deltas, the byte accounting
  (changed / explained / unexplained), the mesh status and the runtime;
- ``version-diff-summary.csv`` -- aggregates re-derived from those rows.

Runs are chunked and shardable so the 721-pair pass can go in parallel
wedges: ``--start/--stride/--limit`` select a slice of the size-ordered
schedule (a stride interleaves big and small pairs so wedges finish
together) and ``--shard-dir`` writes each chunk's rows to its own CSV;
``--merge`` combines the shards into the committed pair CSV and summary. A single
pair is bounded by ``--mesh-timeout`` seconds for the mesh attempt; on a
mesh timeout the pair is re-run without the mesh (so the spec-tree diff
survives) under ``--fallback-timeout`` -- 120 s per pair in total with
the defaults. One corpus file is read at a time; the caller sets the
memory cap (``ulimit -Sv 4000000``).

Run::

    .venv/bin/python scripts/triage/eval_version_diff.py --merge
    .venv/bin/python scripts/triage/eval_version_diff.py --start 0 --limit 40 \\
        --shard-dir /tmp/opencode/version-diff-shards
"""

from __future__ import annotations

import argparse
import collections
import csv
import gc
import os
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "revision-manifest.csv"
DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_CORPUS = Path(os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus"))

PAIRS_FILE = "version-diff-pairs.csv"
SUMMARY_FILE = "version-diff-summary.csv"

PAIRS_HEADER = [
    "pair_id",
    "repo",
    "path",
    "kind",
    "size_a",
    "size_b",
    "status",
    "runtime_s",
    "features_added",
    "features_removed",
    "features_renamed",
    "params_added",
    "params_removed",
    "params_changed",
    "constraints_added",
    "constraints_removed",
    "instances_added",
    "instances_removed",
    "instances_moved",
    "bbox_extent_delta_max",
    "volume_delta",
    "triangle_count_delta",
    "face_group_count_delta",
    "face_groups_changed",
    "mesh_status",
    "changed_bytes",
    "explained_bytes",
    "unexplained_bytes",
    "explained_fraction",
    "semantic_items",
    "nonempty_explained",
    "param_geom_checked",
    "param_geom_agree",
    "param_geom_disagree",
]

SUMMARY_HEADER = ["metric", "value", "detail"]

#: The pair row's integer columns (the checker pins the same set).
INT_COLUMNS = {
    "size_a",
    "size_b",
    "features_added",
    "features_removed",
    "features_renamed",
    "params_added",
    "params_removed",
    "params_changed",
    "constraints_added",
    "constraints_removed",
    "instances_added",
    "instances_removed",
    "instances_moved",
    "triangle_count_delta",
    "face_group_count_delta",
    "face_groups_changed",
    "changed_bytes",
    "explained_bytes",
    "unexplained_bytes",
    "semantic_items",
    "param_geom_checked",
    "param_geom_agree",
    "param_geom_disagree",
}


def _timeout_handler(signum, frame):  # noqa: ARG001 - the signal API
    raise TimeoutError("pair timeout")


def build_pairs(manifest: Path):
    """Adjacent revision pairs with stable ids, in a deterministic order."""
    with manifest.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    groups = collections.defaultdict(list)
    for row in rows:
        groups[(row["repo"], row["path"])].append(row)
    ordered = []
    for key in sorted(groups):
        revisions = sorted(
            groups[key],
            key=lambda r: (r["commit_date"], r["commit"], r["local_path"]),
        )
        for older, newer in zip(revisions, revisions[1:]):
            ordered.append((older, newer))
    return [
        (f"vd-{number:04d}", older, newer)
        for number, (older, newer) in enumerate(ordered, start=1)
    ]


def _num(value, spec: str = ".6g") -> str:
    return "" if value is None else format(value, spec)


def _geometry_changed(geometry: dict) -> bool:
    if geometry.get("status") != "ok":
        return False
    bbox = geometry.get("bbox_delta")
    if bbox is not None and any(abs(v) > 0 for v in bbox["extent"]):
        return True
    volume = geometry.get("volume_delta")
    if volume is not None and abs(volume) > 0:
        return True
    if geometry.get("triangle_count_delta"):
        return True
    if geometry.get("face_groups_changed"):
        return True
    if geometry.get("face_groups_added") or geometry.get("face_groups_removed"):
        return True
    return False


def _expected_extent_delta(name: str, extent: list[float]) -> float | None:
    """The bbox delta dyn-21's relation predicts for a dimension name."""
    if name.endswith("Radius"):
        return min(extent) / 2.0
    if name.endswith("Diameter"):
        return max(extent)
    if name.endswith(
        ("Depth", "Distance", "Height", "Length", "Offset", "Thickness", "Width")
    ):
        return max(extent)
    return None


def _param_geometry_agreement(document: dict) -> tuple[int, int, int]:
    geometry = document["geometry"]
    changed_parameters = document["parameters"]["changed"]
    if geometry.get("status") != "ok" or geometry.get("bbox_delta") is None:
        return 0, 0, 0
    extent = geometry["bbox_delta"]["extent"]
    checked = agree = disagree = 0
    for entry in changed_parameters:
        if entry.get("unit") != "mm":
            continue
        expected = _expected_extent_delta(entry["name"], extent)
        if expected is None:
            continue
        checked += 1
        delta = abs(entry["new"] - entry["old"])
        if abs(delta - abs(expected)) <= max(1e-6, 1e-3 * delta):
            agree += 1
        else:
            disagree += 1
    return checked, agree, disagree


def run_pair(pair_id, older, newer, corpus_root: Path, mesh_timeout, fallback_timeout):
    from catpart.diff import diff_versions

    started = time.perf_counter()
    path_a = corpus_root / older["local_path"]
    path_b = corpus_root / newer["local_path"]
    row = {
        "pair_id": pair_id,
        "repo": older["repo"],
        "path": older["path"],
        "kind": "",
        "size_a": int(older["size_bytes"]),
        "size_b": int(newer["size_bytes"]),
        "status": "ok",
        "runtime_s": "0.000",
        "features_added": 0,
        "features_removed": 0,
        "features_renamed": 0,
        "params_added": 0,
        "params_removed": 0,
        "params_changed": 0,
        "constraints_added": 0,
        "constraints_removed": 0,
        "instances_added": 0,
        "instances_removed": 0,
        "instances_moved": 0,
        "bbox_extent_delta_max": "",
        "volume_delta": "",
        "triangle_count_delta": "",
        "face_group_count_delta": "",
        "face_groups_changed": "",
        "mesh_status": "unavailable",
        "changed_bytes": 0,
        "explained_bytes": 0,
        "unexplained_bytes": 0,
        "explained_fraction": "0.000000",
        "semantic_items": 0,
        "nonempty_explained": "no",
        "param_geom_checked": 0,
        "param_geom_agree": 0,
        "param_geom_disagree": 0,
    }
    try:
        a_bytes = path_a.read_bytes()
        b_bytes = path_b.read_bytes()
    except OSError as exc:
        row["status"] = "error"
        row["runtime_s"] = format(time.perf_counter() - started, ".3f")
        print(f"{pair_id}: read error: {exc}", file=sys.stderr)
        return row

    document = None
    try:
        try:
            signal.setitimer(signal.ITIMER_REAL, mesh_timeout)
            try:
                document = diff_versions(a_bytes, b_bytes).to_dict()
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
        except TimeoutError:
            row["mesh_status"] = "timeout"
            signal.setitimer(signal.ITIMER_REAL, fallback_timeout)
            try:
                document = diff_versions(a_bytes, b_bytes, mesh=False).to_dict()
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
    except TimeoutError:
        row["status"] = "timeout"
        row["runtime_s"] = format(time.perf_counter() - started, ".3f")
        print(f"{pair_id}: timeout (mesh and fallback)", file=sys.stderr)
        return row
    except Exception as exc:  # noqa: BLE001 - one pair never kills the run
        row["status"] = "error"
        row["runtime_s"] = format(time.perf_counter() - started, ".3f")
        print(f"{pair_id}: error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return row
    finally:
        del a_bytes, b_bytes
        gc.collect()

    row["kind"] = document["inputs"]["a"]["kind"]
    features = document["features"]
    parameters = document["parameters"]
    constraints = document["constraints"]
    instances = document["product_instances"]
    geometry = document["geometry"]
    file_block = document["file"]
    row.update(
        features_added=len(features["added"]),
        features_removed=len(features["removed"]),
        features_renamed=len(features["renamed"]),
        params_added=len(parameters["added"]),
        params_removed=len(parameters["removed"]),
        params_changed=len(parameters["changed"]),
        constraints_added=len(constraints["added"]),
        constraints_removed=len(constraints["removed"]),
        instances_added=len(instances["added"]),
        instances_removed=len(instances["removed"]),
        instances_moved=len(instances["moved"]),
        mesh_status="timeout" if row["mesh_status"] == "timeout" else geometry["status"],
        changed_bytes=file_block["changed_bytes"],
        explained_bytes=file_block["explained_bytes"],
        unexplained_bytes=file_block["unexplained_bytes"],
        explained_fraction=format(file_block["explained_fraction"], ".6f"),
    )
    if geometry["bbox_delta"] is not None:
        row["bbox_extent_delta_max"] = _num(
            max(abs(v) for v in geometry["bbox_delta"]["extent"])
        )
    if geometry["volume_delta"] is not None:
        row["volume_delta"] = _num(geometry["volume_delta"])
    if geometry["triangle_count_delta"] is not None:
        row["triangle_count_delta"] = geometry["triangle_count_delta"]
    if geometry["face_group_count_delta"] is not None:
        row["face_group_count_delta"] = geometry["face_group_count_delta"]
    if geometry["face_groups_changed"] is not None:
        row["face_groups_changed"] = geometry["face_groups_changed"]
    semantic = (
        len(features["added"])
        + len(features["removed"])
        + len(features["renamed"])
        + len(parameters["added"])
        + len(parameters["removed"])
        + len(parameters["changed"])
        + len(constraints["added"])
        + len(constraints["removed"])
        + len(instances["added"])
        + len(instances["removed"])
        + len(instances["moved"])
        + len(instances["placement_changed"])
    )
    row["semantic_items"] = semantic
    row["nonempty_explained"] = (
        "yes" if semantic > 0 or _geometry_changed(geometry) else "no"
    )
    checked, agree, disagree = _param_geometry_agreement(document)
    row["param_geom_checked"] = checked
    row["param_geom_agree"] = agree
    row["param_geom_disagree"] = disagree
    row["runtime_s"] = format(time.perf_counter() - started, ".3f")
    return row


def _read_rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _write_rows(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=PAIRS_HEADER)
        writer.writeheader()
        for row in sorted(rows, key=lambda r: r["pair_id"]):
            writer.writerow(row)


def _int(row: dict, key: str) -> int:
    value = row.get(key)
    return int(value) if value not in ("", None) else 0


def build_summary(rows: list[dict]) -> list[list[str]]:
    def count(predicate) -> int:
        return sum(1 for row in rows if predicate(row))

    changed = sum(_int(r, "changed_bytes") for r in rows)
    explained = sum(_int(r, "explained_bytes") for r in rows)
    summary = [
        ["pairs_total", str(len(rows)), "rows in version-diff-pairs.csv"],
        ["pairs_evaluated", str(count(lambda r: r["status"] == "ok")), "status ok"],
        ["pairs_timeout", str(count(lambda r: r["status"] == "timeout")), "status timeout"],
        ["pairs_error", str(count(lambda r: r["status"] == "error")), "status error"],
        ["pairs_identical", str(count(lambda r: _int(r, "changed_bytes") == 0)), "no changed bytes"],
        ["pairs_mesh_exported", str(count(lambda r: r["mesh_status"] == "ok")), "mesh decoded on both sides"],
        ["pairs_mesh_unavailable", str(count(lambda r: r["mesh_status"] == "unavailable")), "no mesh on a side"],
        ["pairs_mesh_timeout", str(count(lambda r: r["mesh_status"] == "timeout")), "mesh attempt timed out; spec tree still diffed"],
        ["pairs_with_explained_diff", str(count(lambda r: r["nonempty_explained"] == "yes")), "at least one semantic entry or a non-zero mesh delta"],
        ["pairs_with_explained_bytes", str(count(lambda r: _int(r, "explained_bytes") > 0)), "at least one changed byte covered by a semantic span"],
        ["pairs_with_parameter_change", str(count(lambda r: _int(r, "params_changed") > 0)), "a shared parameter name changed value"],
        ["pairs_with_geometry_change", str(count(lambda r: r["mesh_status"] == "ok" and (
            _int(r, "triangle_count_delta") != 0
            or _int(r, "face_groups_changed") > 0
            or r["bbox_extent_delta_max"] not in ("", "0")
            or r["volume_delta"] not in ("", "0")
        ))), "mesh exported and a geometric delta is non-zero"],
        ["changed_bytes_total", str(changed), "sum of changed_bytes"],
        ["explained_bytes_total", str(explained), "sum of explained_bytes"],
        ["unexplained_bytes_total", str(changed - explained), "sum of unexplained_bytes"],
        ["explained_fraction", _num(explained / changed, ".6f") if changed else "1.000000", "explained / changed over the run"],
        ["feature_changes", str(sum(_int(r, k) for r in rows for k in ("features_added", "features_removed", "features_renamed"))), "added + removed + renamed"],
        ["parameter_changes", str(sum(_int(r, k) for r in rows for k in ("params_added", "params_removed", "params_changed"))), "added + removed + changed"],
        ["constraint_changes", str(sum(_int(r, k) for r in rows for k in ("constraints_added", "constraints_removed"))), "added + removed"],
        ["instance_changes", str(sum(_int(r, k) for r in rows for k in ("instances_added", "instances_removed", "instances_moved"))), "added + removed + moved"],
        ["param_geom_checked", str(sum(_int(r, "param_geom_checked") for r in rows)), "mm parameter changes with a mesh bbox to check"],
        ["param_geom_agree", str(sum(_int(r, "param_geom_agree") for r in rows)), "value delta matches the dyn-21 extent relation"],
        ["param_geom_disagree", str(sum(_int(r, "param_geom_disagree") for r in rows)), "value delta does not match the bbox delta"],
    ]
    return summary


def write_summary(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(SUMMARY_HEADER)
        writer.writerows(build_summary(rows))


def merge_shards(shard_dir: Path, out_dir: Path) -> int:
    combined: dict[str, dict] = {}
    shards = sorted(shard_dir.glob("pairs-*.csv"))
    for shard in shards:
        for row in _read_rows(shard):
            if row["pair_id"] in combined:
                print(f"merge: duplicate {row['pair_id']} in {shard}", file=sys.stderr)
                return 1
            combined[row["pair_id"]] = row
    rows = list(combined.values())
    _write_rows(out_dir / PAIRS_FILE, rows)
    write_summary(out_dir / SUMMARY_FILE, rows)
    print(f"merge: {len(shards)} shards, {len(rows)} pairs", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--shard-dir", type=Path, default=None)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument(
        "--stride",
        type=int,
        default=1,
        help="take every Nth pair from --start (parallel wedges get an even mix)",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--mesh-timeout", type=float, default=90.0)
    parser.add_argument("--fallback-timeout", type=float, default=30.0)
    parser.add_argument("--merge", action="store_true")
    args = parser.parse_args(argv)

    signal.signal(signal.SIGALRM, _timeout_handler)
    if args.merge:
        if args.shard_dir is None:
            parser.error("--merge needs --shard-dir")
        return merge_shards(args.shard_dir, args.out_dir)

    pairs = build_pairs(args.manifest)
    # Size-ordered schedule: a parallel wedge gets the same mix of big and
    # small pairs whatever its slice is.
    schedule = sorted(
        pairs,
        key=lambda p: (
            -(int(p[1]["size_bytes"]) + int(p[2]["size_bytes"])),
            p[0],
        ),
    )
    selected = schedule[args.start :: args.stride]
    if args.limit is not None:
        selected = selected[: args.limit]
    shard_path = None
    if args.shard_dir is not None:
        args.shard_dir.mkdir(parents=True, exist_ok=True)
        shard_path = (
            args.shard_dir
            / f"pairs-{args.start:04d}-{args.stride:02d}-{len(selected):04d}.csv"
        )
    done: list[dict] = []
    for index in range(0, len(selected), args.batch_size):
        batch = selected[index : index + args.batch_size]
        for pair_id, older, newer in batch:
            row = run_pair(
                pair_id,
                older,
                newer,
                args.corpus_root,
                args.mesh_timeout,
                args.fallback_timeout,
            )
            done.append(row)
        gc.collect()
        if shard_path is not None:
            _write_rows(shard_path, done)
        print(
            f"chunk start={args.start} stride={args.stride}: "
            f"{index + len(batch)}/{len(selected)} pairs",
            file=sys.stderr,
        )
    if shard_path is None:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        existing = {
            row["pair_id"]: row
            for row in _read_rows(args.out_dir / PAIRS_FILE)
        }
        for row in done:
            existing[row["pair_id"]] = row
        rows = list(existing.values())
        _write_rows(args.out_dir / PAIRS_FILE, rows)
        write_summary(args.out_dir / SUMMARY_FILE, rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
