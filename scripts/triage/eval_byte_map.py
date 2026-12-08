#!/usr/bin/env python3
"""Evaluate the semantic byte map and diff attribution on dev revision pairs (dyn-65).

Reads ``manifests/revision-manifest.csv``, keeps only rows whose
``split`` column is ``dev`` (a non-dev row is refused, never read), pairs
consecutive revisions of each file, and runs
:func:`catpart.diff.byte_attribution.attribute_diff_regions` on the first
``--limit`` pairs (default 50, deterministic order).

For each pair it records the byte-map coverage of both sides and the
diff-attribution split, then aggregates:

- ``dyn-65-pairs.csv``      -- one row per evaluated pair;
- ``dyn-65-layers.csv``     -- coverage and attributed bytes per semantic layer;
- ``dyn-65-containers.csv`` -- attributed bytes per container/block name;
- ``dyn-65-summary.csv``    -- the run totals.

Every output goes under ``--out-dir`` (default
``/home/alan/.local/state/catpart-parser/coding-plan/runs/dyn-65``), never
inside the repository.  Binaries stay in the read-only corpus root.

Run (memory capped, as the other corpus sweeps)::

    ulimit -Sv 8000000
    .venv/bin/python scripts/triage/eval_byte_map.py --limit 50
"""

from __future__ import annotations

import argparse
import collections
import csv
import os
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "revision-manifest.csv"
DEFAULT_CORPUS = Path(os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus"))
DEFAULT_OUT_DIR = Path(
    os.environ.get(
        "CATPART_RUN_DIR",
        "/home/alan/.local/state/catpart-parser/coding-plan/runs/dyn-65",
    )
)

PAIRS_FILE = "dyn-65-pairs.csv"
LAYERS_FILE = "dyn-65-layers.csv"
CONTAINERS_FILE = "dyn-65-containers.csv"
SUMMARY_FILE = "dyn-65-summary.csv"

PAIRS_HEADER = [
    "pair_id",
    "repo",
    "path",
    "size_a",
    "size_b",
    "status",
    "runtime_s",
    "coverage_a",
    "coverage_b",
    "changed_bytes",
    "attributed_bytes",
    "unexplained_bytes",
    "explained_fraction",
    "exact",
]

LAYERS_HEADER = ["metric", "semantic_layer", "bytes", "denominator", "fraction"]
CONTAINERS_HEADER = ["container", "attributed_bytes", "fraction_of_attributed"]
SUMMARY_HEADER = ["metric", "value", "detail"]


def _timeout_handler(signum, frame):  # noqa: ARG001 - the signal API
    raise TimeoutError("pair timeout")


def _read_manifest(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        if row.get("split") != "dev":
            raise SystemExit(
                f"refusing non-dev manifest row: {row.get('repo')} {row.get('path')} "
                f"split={row.get('split')!r}"
            )
    return rows


def build_pairs(rows: list[dict]) -> list[tuple[str, dict, dict]]:
    """Adjacent revision pairs with stable ids, in a deterministic order."""
    groups: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for row in rows:
        groups[(row["repo"], row["path"])].append(row)
    ordered: list[tuple[dict, dict]] = []
    for key in sorted(groups):
        revisions = sorted(
            groups[key],
            key=lambda row: (row["commit_date"], row["commit"], row["local_path"]),
        )
        ordered.extend(zip(revisions, revisions[1:]))
    return [
        (f"bm-{number:04d}", older, newer)
        for number, (older, newer) in enumerate(ordered, start=1)
    ]


def run_pair(
    pair_id: str,
    older: dict,
    newer: dict,
    corpus_root: Path,
    timeout: float,
) -> tuple[dict, dict, dict]:
    """Evaluate one pair; returns (row, layer_samples, container_samples)."""
    from catpart.byte_map import map_document_bytes
    from catpart.diff.byte_attribution import attribute_diff_regions

    started = time.perf_counter()
    row = {
        "pair_id": pair_id,
        "repo": older["repo"],
        "path": older["path"],
        "size_a": int(older["size_bytes"]),
        "size_b": int(newer["size_bytes"]),
        "status": "ok",
        "runtime_s": "0.000",
        "coverage_a": "0.000000",
        "coverage_b": "0.000000",
        "changed_bytes": 0,
        "attributed_bytes": 0,
        "unexplained_bytes": 0,
        "explained_fraction": "0.000000",
        "exact": "no",
    }
    empty_layers: dict[str, int] = {}
    empty_containers: dict[str, int] = {}
    try:
        a_bytes = (corpus_root / older["local_path"]).read_bytes()
        b_bytes = (corpus_root / newer["local_path"]).read_bytes()
    except OSError as exc:
        row["status"] = "error"
        row["runtime_s"] = format(time.perf_counter() - started, ".3f")
        print(f"{pair_id}: read error: {exc}", file=sys.stderr)
        return row, empty_layers, empty_containers
    try:
        signal.setitimer(signal.ITIMER_REAL, timeout)
        try:
            coverage_a = map_document_bytes(a_bytes).summary()
            coverage_b = map_document_bytes(b_bytes).summary()
            attribution = attribute_diff_regions(a_bytes, b_bytes)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    except TimeoutError:
        row["status"] = "timeout"
        row["runtime_s"] = format(time.perf_counter() - started, ".3f")
        print(f"{pair_id}: timeout", file=sys.stderr)
        return row, empty_layers, empty_containers
    except Exception as exc:  # noqa: BLE001 - one pair never kills the run
        row["status"] = "error"
        row["runtime_s"] = format(time.perf_counter() - started, ".3f")
        print(f"{pair_id}: error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return row, empty_layers, empty_containers
    row.update(
        coverage_a=format(coverage_a["coverage"], ".6f"),
        coverage_b=format(coverage_b["coverage"], ".6f"),
        changed_bytes=attribution.changed_bytes,
        attributed_bytes=attribution.attributed_bytes,
        unexplained_bytes=attribution.unexplained_bytes,
        explained_fraction=format(attribution.explained_fraction, ".6f"),
        exact="yes" if attribution.is_exact() else "no",
    )
    row["runtime_s"] = format(time.perf_counter() - started, ".3f")
    return row, dict(attribution.by_layer), dict(attribution.by_container)


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _int(row: dict, key: str) -> int:
    value = row.get(key)
    return int(value) if value not in ("", None) else 0


def _float(row: dict, key: str) -> float:
    value = row.get(key)
    return float(value) if value not in ("", None) else 0.0


def build_layer_rows(pairs: list[dict], layer_totals: dict[str, int]) -> list[dict]:
    """Coverage and attribution rows per semantic layer.

    Coverage uses the per-pair mapped fraction (the byte map summary); the
    attribution numerator is the exact attributed byte count per layer.
    """
    size_total = sum(_int(r, "size_a") + _int(r, "size_b") for r in pairs)
    changed_total = sum(_int(r, "changed_bytes") for r in pairs)
    rows = []
    for layer in sorted(layer_totals):
        rows.append(
            {
                "metric": "attribution",
                "semantic_layer": layer,
                "bytes": layer_totals[layer],
                "denominator": changed_total,
                "fraction": (
                    format(layer_totals[layer] / changed_total, ".6f")
                    if changed_total
                    else "0.000000"
                ),
            }
        )
    coverage = (
        sum(
            _float(r, "coverage_a") * _int(r, "size_a")
            + _float(r, "coverage_b") * _int(r, "size_b")
            for r in pairs
        )
        / size_total
        if size_total
        else 0.0
    )
    rows.append(
        {
            "metric": "coverage",
            "semantic_layer": "(all mapped)",
            "bytes": int(round(coverage * size_total)),
            "denominator": size_total,
            "fraction": format(coverage, ".6f"),
        }
    )
    return rows


def build_container_rows(container_totals: dict[str, int]) -> list[dict]:
    attributed = sum(container_totals.values())
    return [
        {
            "container": name,
            "attributed_bytes": amount,
            "fraction_of_attributed": (
                format(amount / attributed, ".6f") if attributed else "0.000000"
            ),
        }
        for name, amount in sorted(
            container_totals.items(), key=lambda item: (-item[1], item[0])
        )
    ]


def build_summary_rows(pairs: list[dict], layer_totals: dict[str, int]) -> list[list[str]]:
    def count(predicate) -> int:
        return sum(1 for row in pairs if predicate(row))

    changed = sum(_int(r, "changed_bytes") for r in pairs)
    attributed = sum(_int(r, "attributed_bytes") for r in pairs)
    size_total = sum(_int(r, "size_a") + _int(r, "size_b") for r in pairs)
    covered = sum(
        _float(r, "coverage_a") * _int(r, "size_a")
        + _float(r, "coverage_b") * _int(r, "size_b")
        for r in pairs
    )
    return [
        ["pairs", str(len(pairs)), "pairs evaluated"],
        ["pairs_ok", str(count(lambda r: r["status"] == "ok")), "status ok"],
        ["pairs_error", str(count(lambda r: r["status"] == "error")), "status error"],
        ["pairs_timeout", str(count(lambda r: r["status"] == "timeout")), "status timeout"],
        ["pairs_identical", str(count(lambda r: _int(r, "changed_bytes") == 0)), "no changed bytes"],
        ["pairs_exact", str(count(lambda r: r["exact"] == "yes")), "attributed + unexplained == changed"],
        ["bytes_total", str(size_total), "sum of both sides' sizes"],
        ["bytes_covered", str(int(round(covered))), "sum of mapped bytes"],
        ["byte_coverage", format(covered / size_total if size_total else 0.0, ".6f"), "mapped / total"],
        ["changed_bytes_total", str(changed), "sum of changed bytes"],
        ["attributed_bytes_total", str(attributed), "sum of attributed bytes"],
        ["unexplained_bytes_total", str(changed - attributed), "sum of unexplained bytes"],
        ["attribution_fraction", format(attributed / changed if changed else 0.0, ".6f"), "attributed / changed"],
        ["layers_with_attribution", str(sum(1 for v in layer_totals.values() if v)), "non-zero layer totals"],
    ]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)

    signal.signal(signal.SIGALRM, _timeout_handler)
    rows = _read_manifest(args.manifest)
    pairs = build_pairs(rows)[: args.limit]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    pair_rows: list[dict] = []
    layer_totals: dict[str, int] = collections.defaultdict(int)
    container_totals: dict[str, int] = collections.defaultdict(int)
    for pair_id, older, newer in pairs:
        row, layers, containers = run_pair(
            pair_id, older, newer, args.corpus_root, args.timeout
        )
        pair_rows.append(row)
        for layer, amount in layers.items():
            layer_totals[layer] += amount
        for name, amount in containers.items():
            container_totals[name] += amount
        print(
            f"{pair_id}: {row['status']} changed={row['changed_bytes']} "
            f"attributed={row['attributed_bytes']} ({row['runtime_s']}s)",
            file=sys.stderr,
        )

    _write_csv(args.out_dir / PAIRS_FILE, PAIRS_HEADER, pair_rows)
    _write_csv(
        args.out_dir / LAYERS_FILE,
        LAYERS_HEADER,
        build_layer_rows(pair_rows, dict(layer_totals)),
    )
    _write_csv(
        args.out_dir / CONTAINERS_FILE,
        CONTAINERS_HEADER,
        build_container_rows(dict(container_totals)),
    )
    with (args.out_dir / SUMMARY_FILE).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(SUMMARY_HEADER)
        writer.writerows(build_summary_rows(pair_rows, dict(layer_totals)))
    print(f"wrote {len(pair_rows)} pairs to {args.out_dir}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
