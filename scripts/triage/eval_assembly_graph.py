#!/usr/bin/env python3
"""Evaluate the assembly graph on the dev split and the TR-1700 oracle.

Two validations of ``catpart.assembly.build_assembly_graph``, both streaming
(one product at a time, bounded memory, deterministic manifest order):

1. **TR-1700 poses** (``--tr1700``): for each of the nine CATIA reference
   STEP exports the graph of its walked root is built from the W9 snapshot
   (``~/.local/state/catpart-parser/w9-sub/.../Submarine-Tr-1700-S42-Catia``)
   and every flattened leaf's world bbox centre is compared with the CATIA
   reference solid centroids of ``oracle_solids.jsonl``.  The solid-to-leaf
   pairing is the dyn-17 matcher's discipline, read-only: solids are owned
   by a leaf through the committed W9 join (``catia-step-oracle-join.csv``,
   CATPart stem -> product), each ownership group is solved with the
   matcher's optimal Hungarian assignment (never greedy) on the centroid
   distance, and the unit/frame convention is the matcher's
   (``p32.JOIN_SCALES``; ``None`` keeps the declared STEP unit and is
   labelled ``local_frame_unit_<unit>``).  A leaf is within 1 mm / 5 mm when
   its assigned reference solid centroid is.

2. **Dev products** (``--dev``): the 370 dev-split products of the corpus
   manifest are walked one at a time under a per-product timeout; the row
   records build success, the unresolved-reference taxonomy, instance
   counts, cycles and runtime.

Outputs (``docs/evidence/data/``):

- ``assembly-graph-products.csv`` -- one row per dev product;
- ``assembly-graph-tr1700-poses.csv`` -- one row per TR-1700 leaf;
- ``assembly-graph-summary.csv`` -- one row per TR-1700 assembly with the
  1 mm / 5 mm fractions.

Chunking: ``--offset``/``--limit`` run a window of the dev rows; with
``--offset > 0`` the products CSV is appended to (the header exists), so a
run is a sequence of bounded chunks (the dispatch lock policy: <= 40
products per chunk, no corpus lock).  Every prose number in
``docs/evidence/2026-12-07-assembly-graph.md`` is a row of these CSVs.

Run::

    ulimit -Sv 4000000
    .venv/bin/python -I scripts/triage/eval_assembly_graph.py --dev --offset 0 --limit 40
    .venv/bin/python -I scripts/triage/eval_assembly_graph.py --tr1700
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import csv
import json
import math
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import p32_w9_step_oracle_join as p32  # noqa: E402
import step_oracle_fidelity as sof  # noqa: E402
from catpart.assembly import build_assembly_graph, flatten  # noqa: E402
from catpart.assembly.transforms import bbox_center  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")
DEFAULT_W9 = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub"
    / "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20"
    / "Submarine-Tr-1700-S42-Catia"
)
DEFAULT_ORACLE = (
    Path.home() / ".local/state/catpart-parser/exact-step/oracle_solids.jsonl"
)
DEFAULT_JOIN = DATA_DIR / "catia-step-oracle-join.csv"

#: The largest dev window one invocation may cover (dispatch lock policy).
MAX_CHUNK = 40
#: A Hungarian cost at or above this is the padded dummy column, not a pair.
_NO_PAIR = 1e12

PRODUCTS_CSV = "assembly-graph-products.csv"
POSES_CSV = "assembly-graph-tr1700-poses.csv"
SUMMARY_CSV = "assembly-graph-summary.csv"

PRODUCTS_HEADER = [
    "sha16", "path", "repo", "detected_version", "ok", "nodes", "products",
    "parts", "edges", "leaves", "leaves_with_bbox", "instance_total",
    "constraints", "cycles", "unresolved_total", "unresolved_kinds",
    "parts_max_instances", "runtime_s", "error",
]
POSES_HEADER = [
    "assembly", "frame", "instance_path", "part_name", "leaf_status",
    "leaf_center_x", "leaf_center_y", "leaf_center_z", "paired_solid",
    "oracle_solid_name", "oracle_center_x_mm", "oracle_center_y_mm",
    "oracle_center_z_mm", "distance_mm", "within_1mm", "within_5mm",
]
SUMMARY_HEADER = [
    "assembly", "frame", "scale", "graph_ok", "graph_nodes", "graph_edges",
    "graph_leaves", "leaves_with_pose", "leaves_with_bbox", "paired",
    "within_1mm", "within_5mm", "pct_1mm", "pct_5mm", "pct_paired_1mm",
    "pct_paired_5mm", "oracle_solids", "runtime_s", "note",
]


# ---------------------------------------------------------------------------
# helpers


class _Timeout(BaseException):
    """A per-product deadline expired.

    ``BaseException`` on purpose: the graph walker catches ``Exception`` for
    malformed products, and a deadline must never be swallowed as a walk
    error.
    """


def _on_alarm(_signum, _frame):
    raise _Timeout()


@contextlib.contextmanager
def deadline(seconds: float | None):
    """Raise :class:`_Timeout` inside the block after ``seconds`` (SIGALRM)."""
    if not seconds or seconds <= 0:
        yield
        return
    previous = signal.signal(signal.SIGALRM, _on_alarm)
    signal.setitimer(signal.ITIMER_REAL, float(seconds))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous)


def select_dev_products(rows):
    """Keep only dev-split product rows (the held-out split is never opened)."""
    return [row for row in rows if row["split"] == "dev" and row["kind"] == "product"]


def _sha16(row) -> str:
    return row["sha256"][:16]


def _fmt(value: float | None) -> str:
    return "" if value is None else f"{value:.6f}"


def _pct(part: int, whole: int) -> str:
    return f"{100.0 * part / whole:.3f}" if whole else "0.000"


def _distance(a, b) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


# ---------------------------------------------------------------------------
# dev validation


def dev_row(meta: dict, graph, runtime_s: float, error: str = "") -> dict:
    """One products-CSV row from a built graph (or a failure)."""
    row = {
        "sha16": meta["sha16"],
        "path": meta["path"],
        "repo": meta["repo"],
        "detected_version": meta["detected_version"],
        "ok": 0,
        "nodes": 0,
        "products": 0,
        "parts": 0,
        "edges": 0,
        "leaves": 0,
        "leaves_with_bbox": 0,
        "instance_total": 0,
        "constraints": 0,
        "cycles": 0,
        "unresolved_total": 0,
        "unresolved_kinds": "",
        "parts_max_instances": 0,
        "runtime_s": f"{runtime_s:.3f}",
        "error": error,
    }
    if graph is None:
        return row
    leaves = flatten(graph)
    kinds = collections.Counter(record["kind"] for record in graph.unresolved)
    counts = {record["node"]: record["count"] for record in graph.instance_counts}
    parts_max = max(
        (counts.get(node["id"], 0) for node in graph.nodes if node["kind"] == "part"),
        default=0,
    )
    row.update({
        "ok": 1,
        "nodes": graph.stats["nodes"],
        "products": graph.stats["products"],
        "parts": graph.stats["parts"],
        "edges": graph.stats["edges"],
        "leaves": len(leaves),
        "leaves_with_bbox": sum(1 for leaf in leaves if leaf["world_bbox"]),
        "instance_total": graph.stats["instance_total"],
        "constraints": graph.stats["constraints"],
        "cycles": graph.stats["cycles"],
        "unresolved_total": len(graph.unresolved),
        "unresolved_kinds": ";".join(f"{k}:{v}" for k, v in sorted(kinds.items())),
        "parts_max_instances": parts_max,
    })
    return row


def _write_csv(path: Path, header: list[str], rows: list[dict], *, append: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append and path.exists() else "w"
    with path.open(mode, newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        if mode == "w":
            writer.writeheader()
        writer.writerows(rows)


def run_dev(args) -> int:
    rows = select_dev_products(list(csv.DictReader(MANIFEST.open(newline=""))))
    window = rows[args.offset: args.offset + args.limit]
    if not window:
        print(f"dev: no rows in window offset {args.offset} limit {args.limit}")
        return 1
    out_rows: list[dict] = []
    started = time.time()
    for index, row in enumerate(window):
        path = args.corpus_root / row["local_path"]
        meta = {
            "sha16": _sha16(row),
            "path": row["path"],
            "repo": row["repo"],
            "detected_version": row["detected_version"],
        }
        t0 = time.time()
        try:
            with deadline(args.timeout):
                graph = build_assembly_graph(path)
        except _Timeout:
            out_rows.append(dev_row(meta, None, time.time() - t0,
                                    f"timeout after {args.timeout:g} s"))
            print(f"  [{index + 1}/{len(window)}] {_sha16(row)} TIMEOUT", flush=True)
            continue
        except Exception as exc:  # noqa: BLE001 - one bad product is a row, not a stop
            out_rows.append(dev_row(meta, None, time.time() - t0,
                                    f"{type(exc).__name__}: {exc}"[:200]))
            print(f"  [{index + 1}/{len(window)}] {_sha16(row)} FAIL {exc}", flush=True)
            continue
        record = dev_row(meta, graph, time.time() - t0)
        out_rows.append(record)
        print(
            f"  [{index + 1}/{len(window)}] {_sha16(row)} ok "
            f"{record['runtime_s']}s nodes {record['nodes']} edges {record['edges']} "
            f"leaves {record['leaves']} unresolved {record['unresolved_kinds'] or '-'}",
            flush=True,
        )
    if args.anchor:
        # One product's evidence goes to stdout; never clobber the family CSV.
        print(json.dumps(out_rows[0], indent=2, sort_keys=True))
        return 0
    _write_csv(DATA_DIR / PRODUCTS_CSV, PRODUCTS_HEADER, out_rows,
               append=args.offset > 0)
    ok = sum(row["ok"] for row in out_rows)
    print(f"dev: {ok}/{len(out_rows)} products built in {time.time() - started:.1f}s "
          f"-> {DATA_DIR / PRODUCTS_CSV}")
    return 0


# ---------------------------------------------------------------------------
# TR-1700 pose validation


def join_stems(join_rows: list[dict], step: str) -> dict[str, set[str]]:
    """``CATPart stem (lower) -> product names`` for one STEP export."""
    mapping: dict[str, set[str]] = collections.defaultdict(set)
    for row in join_rows:
        if row.get("step_file") != step:
            continue
        for stem in (row.get("catpart_stem") or "").split(";"):
            if stem.strip():
                mapping[stem.strip().lower()].add(row.get("product_name", ""))
    return mapping


def oracle_groups(solids: list[dict], step: str) -> dict[str, list[tuple]]:
    """``product name (lower) -> [(solid index, solid, bbox)]`` for one STEP."""
    groups: dict[str, list[tuple]] = collections.defaultdict(list)
    for index, solid in enumerate(solids):
        if solid.step_file != step:
            continue
        groups[solid.product_name.lower()].append(
            (index, solid, sof.solid_bbox(solid))
        )
    return groups


def assembly_frame(step: str, solids: list) -> tuple[float, str]:
    """mm-per-raw-unit scale and frame label, the matcher's convention."""
    unit_clause = next((solid.unit_clause for solid in solids if solid.unit_clause), "")
    scale = p32.JOIN_SCALES.get(step)
    if scale is None:
        unit_scale, unit_name = sof.declared_unit_scale(unit_clause)
        return unit_scale, f"local_frame_unit_{unit_name}"
    return float(scale), f"w9_scale_{scale:g}"


def _assign(costs: list[list[float]]) -> list[int]:
    """Optimal row -> column assignment (Hungarian), padded to a square.

    Rows may outnumber real columns: the dummy columns cost :data:`_NO_PAIR`,
    so a row gets one only when no real pair exists.
    """
    if not costs:
        return []
    n_rows = len(costs)
    n_cols = len(costs[0])
    width = max(n_rows, n_cols)
    matrix = [
        list(row) + [_NO_PAIR] * (width - n_cols)
        for row in costs
    ]
    while len(matrix) < width:
        matrix.append([_NO_PAIR] * width)
    assigned = sof._hungarian(matrix)
    return [
        assigned[i] if assigned[i] < n_cols else -1
        for i in range(n_rows)
    ]


def _solid_center_mm(bbox, scale: float) -> tuple[float, float, float]:
    return tuple((bbox[0][i] + bbox[1][i]) / 2.0 * scale for i in range(3))


def pair_leaves(leaves: list[dict], groups: dict[str, list[tuple]],
                stems: dict[str, set[str]], scale: float) -> list[dict]:
    """Pair every leaf with at most one oracle solid, optimally per group.

    ``groups`` maps a lower-cased product name to ``(index, solid, bbox)``.
    A leaf's candidate solids are the solids of the products its CATPart stem
    is joined to (plus its own name).  Leaves with identical candidate sets
    are solved together with the Hungarian assignment on centroid distance.
    Returns one record per leaf, in leaf order, with ``status`` in
    ``no-pose`` / ``no-oracle-solid`` / ``unpaired`` / ``paired``.
    """
    records = [
        {
            "leaf": leaf,
            "center": bbox_center(leaf["world_bbox"])
            if leaf["world_bbox"] is not None else None,
            "candidates": [],
            "status": "no-pose",
            "solid": None,
            "distance": None,
        }
        for leaf in leaves
    ]
    by_key: dict[tuple, list[dict]] = collections.defaultdict(list)
    for record in records:
        if record["center"] is None:
            continue
        names = set(stems.get(record["leaf"]["part_name"].lower(), set()))
        names.add(record["leaf"]["part_name"])
        candidates = sorted({
            entry[0]
            for name in names
            for entry in groups.get(name.lower(), [])
        })
        record["candidates"] = candidates
        if not candidates:
            record["status"] = "no-oracle-solid"
            continue
        by_key[tuple(candidates)].append(record)

    solids_by_index = {
        index: (solid, bbox)
        for entries in groups.values()
        for index, solid, bbox in entries
    }
    for key in sorted(by_key):
        group = by_key[key]
        costs: list[list[float]] = []
        for record in group:
            row: list[float] = []
            for index in key:
                bbox = solids_by_index[index][1]
                if bbox is None:
                    row.append(_NO_PAIR)
                    continue
                row.append(_distance(record["center"], _solid_center_mm(bbox, scale)))
            costs.append(row)
        assigned = _assign(costs)
        for row_index, record in enumerate(group):
            column = assigned[row_index]
            if column < 0 or costs[row_index][column] >= _NO_PAIR:
                record["status"] = "unpaired"
                continue
            solid, bbox = solids_by_index[key[column]]
            record.update({
                "status": "paired",
                "solid": solid,
                "oracle_center": _solid_center_mm(bbox, scale),
                "distance": costs[row_index][column],
            })
    return records


def pose_row(assembly: str, frame: str, record: dict) -> dict:
    leaf = record["leaf"]
    center = record["center"]
    solid = record["solid"]
    oracle = record.get("oracle_center")
    distance = record["distance"]
    return {
        "assembly": assembly,
        "frame": frame,
        "instance_path": leaf["instance_path"],
        "part_name": leaf["part_name"],
        "leaf_status": record["status"],
        "leaf_center_x": _fmt(center[0]) if center else "",
        "leaf_center_y": _fmt(center[1]) if center else "",
        "leaf_center_z": _fmt(center[2]) if center else "",
        "paired_solid": "" if solid is None else solid.solid_eid,
        "oracle_solid_name": "" if solid is None else solid.solid_name,
        "oracle_center_x_mm": _fmt(oracle[0]) if oracle else "",
        "oracle_center_y_mm": _fmt(oracle[1]) if oracle else "",
        "oracle_center_z_mm": _fmt(oracle[2]) if oracle else "",
        "distance_mm": _fmt(distance),
        "within_1mm": 1 if distance is not None and distance <= 1.0 else 0,
        "within_5mm": 1 if distance is not None and distance <= 5.0 else 0,
    }


def run_tr1700(args) -> int:
    solids_all = sof.load_oracle_jsonl(args.oracle)
    join_rows = list(csv.DictReader(args.join.open(newline="")))
    graphs: dict[str, dict] = {}
    pose_rows: list[dict] = []
    summary_rows: list[dict] = []
    snapshots = sorted(args.w9_dir.rglob("*.CATProduct"))
    by_stem = {path.stem: path for path in snapshots}
    steps = [args.assembly] if args.assembly else sorted(p32.JOIN_ROOTS)
    for step in steps:
        if step not in p32.JOIN_ROOTS:
            raise SystemExit(f"unknown TR-1700 assembly {step!r}")
        root = p32.JOIN_ROOTS[step]
        started = time.time()
        note = ""
        if root not in by_stem:
            summary_rows.append({
                "assembly": step, "frame": "", "scale": "", "graph_ok": 0,
                "graph_nodes": 0, "graph_edges": 0, "graph_leaves": 0,
                "leaves_with_pose": 0, "leaves_with_bbox": 0, "paired": 0,
                "within_1mm": 0, "within_5mm": 0, "pct_1mm": "0.000",
                "pct_5mm": "0.000", "pct_paired_1mm": "0.000",
                "pct_paired_5mm": "0.000", "oracle_solids": 0,
                "runtime_s": f"{time.time() - started:.3f}",
                "note": f"root product {root!r} not found",
            })
            continue
        try:
            with deadline(args.timeout):
                if root not in graphs:
                    graph = build_assembly_graph(by_stem[root])
                    leaves = flatten(graph)
                    graphs[root] = {
                        "ok": 1,
                        "stats": graph.stats,
                        "leaves": leaves,
                        "unresolved": collections.Counter(
                            record["kind"] for record in graph.unresolved
                        ),
                    }
                cached = graphs[root]
        except _Timeout:
            note = f"timeout after {args.timeout:g} s"
            cached = None
        except Exception as exc:  # noqa: BLE001 - one bad assembly is a row
            note = f"{type(exc).__name__}: {exc}"[:200]
            cached = None
        if cached is None:
            summary_rows.append({
                "assembly": step, "frame": "", "scale": "", "graph_ok": 0,
                "graph_nodes": 0, "graph_edges": 0, "graph_leaves": 0,
                "leaves_with_pose": 0, "leaves_with_bbox": 0, "paired": 0,
                "within_1mm": 0, "within_5mm": 0, "pct_1mm": "0.000",
                "pct_5mm": "0.000", "pct_paired_1mm": "0.000",
                "pct_paired_5mm": "0.000", "oracle_solids": 0,
                "runtime_s": f"{time.time() - started:.3f}", "note": note,
            })
            continue
        step_solids = [solid for solid in solids_all if solid.step_file == step]
        scale, frame = assembly_frame(step, step_solids)
        groups = oracle_groups(solids_all, step)
        stems = join_stems(join_rows, step)
        leaves = cached["leaves"]
        records = pair_leaves(leaves, groups, stems, scale)
        for record in records:
            pose_rows.append(pose_row(step, frame, record))
        paired = sum(1 for record in records if record["status"] == "paired")
        within_1 = sum(
            1 for record in records
            if record["distance"] is not None and record["distance"] <= 1.0
        )
        within_5 = sum(
            1 for record in records
            if record["distance"] is not None and record["distance"] <= 5.0
        )
        summary_rows.append({
            "assembly": step,
            "frame": frame,
            "scale": f"{scale:.12g}",
            "graph_ok": cached["ok"],
            "graph_nodes": cached["stats"]["nodes"],
            "graph_edges": cached["stats"]["edges"],
            "graph_leaves": len(leaves),
            "leaves_with_pose": sum(
                1 for leaf in leaves if leaf["world_transform"] is not None
            ),
            "leaves_with_bbox": sum(1 for leaf in leaves if leaf["world_bbox"]),
            "paired": paired,
            "within_1mm": within_1,
            "within_5mm": within_5,
            "pct_1mm": _pct(within_1, len(leaves)),
            "pct_5mm": _pct(within_5, len(leaves)),
            "pct_paired_1mm": _pct(within_1, paired),
            "pct_paired_5mm": _pct(within_5, paired),
            "oracle_solids": len(step_solids),
            "runtime_s": f"{time.time() - started:.3f}",
            "note": note,
        })
        print(
            f"  {step}: leaves {len(leaves)} paired {paired} "
            f"1mm {within_1} 5mm {within_5} "
            f"({_pct(within_1, len(leaves))}% / {_pct(within_5, len(leaves))}%)",
            flush=True,
        )
    _write_csv(DATA_DIR / POSES_CSV, POSES_HEADER, pose_rows, append=args.append)
    _write_csv(DATA_DIR / SUMMARY_CSV, SUMMARY_HEADER, summary_rows, append=args.append)
    total_leaves = sum(row["graph_leaves"] for row in summary_rows)
    total_1 = sum(row["within_1mm"] for row in summary_rows)
    total_5 = sum(row["within_5mm"] for row in summary_rows)
    print(f"tr1700: leaves {total_leaves} within 1 mm {total_1} "
          f"({_pct(total_1, total_leaves)}%), within 5 mm {total_5} "
          f"({_pct(total_5, total_leaves)}%) -> {DATA_DIR / SUMMARY_CSV}")
    return 0


# ---------------------------------------------------------------------------
# CLI


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate the assembly graph on the dev split (--dev) and the "
            "nine TR-1700 CATIA reference assemblies (--tr1700)."
        )
    )
    parser.add_argument("--dev", action="store_true", help="run the dev-product validation")
    parser.add_argument("--tr1700", action="store_true", help="run the TR-1700 pose validation")
    parser.add_argument("--offset", type=int, default=0, help="dev window start")
    parser.add_argument("--limit", type=int, default=MAX_CHUNK,
                        help=f"dev window size (<= {MAX_CHUNK} per invocation)")
    parser.add_argument("--anchor", default="", help="run only this dev product sha16")
    parser.add_argument("--timeout", type=float, default=120.0,
                        help="per-product deadline in seconds (default 120)")
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--w9-dir", type=Path, default=DEFAULT_W9)
    parser.add_argument("--oracle", type=Path, default=DEFAULT_ORACLE)
    parser.add_argument("--join", type=Path, default=DEFAULT_JOIN)
    parser.add_argument("--assembly", default="",
                        help="run only this TR-1700 assembly (STEP file stem)")
    parser.add_argument("--append", action="store_true",
                        help="append TR-1700 rows to the existing CSVs")
    args = parser.parse_args(argv)
    if args.limit > MAX_CHUNK:
        parser.error(f"--limit {args.limit} exceeds the {MAX_CHUNK}-product chunk policy")
    if args.anchor:
        rows = select_dev_products(list(csv.DictReader(MANIFEST.open(newline=""))))
        for index, row in enumerate(rows):
            if _sha16(row) == args.anchor:
                args.offset, args.limit = index, 1
                args.dev = True
                break
        else:
            parser.error(f"anchor {args.anchor!r} is not a dev product")
    if not args.dev and not args.tr1700:
        args.dev = args.tr1700 = True
    status = 0
    if args.dev:
        status |= run_dev(args)
    if args.tr1700:
        status |= run_tr1700(args)
    return status


if __name__ == "__main__":
    sys.exit(main())
