#!/usr/bin/env python3
"""Re-score the TR-1700 poses with the 129-byte frame decoder wired in (dyn-72).

Read-only, dev/TR-1700 only: the nine CATIA reference assemblies of the W9
snapshot (``--w9-dir``) are rebuilt exactly as ``eval_assembly_graph --tr1700``
does (root product, ``flatten``, the committed W9 join, the matcher's
Hungarian pairing) and each mode's paired leaf-centre distances are compared
with the CATIA reference solid centroids of ``oracle_solids.jsonl``.  The
held-out corpus split is never touched: no manifest row is read here.

Modes (one graph build each, cached per assembly):

- ``before`` -- the historical parser: ``d3..d6`` read as a quaternion, only
  unit windows accepted (the pre-dyn-72 ``parse_129b_transform_records``);
- ``after`` -- the dyn-72 wiring: the same historical placement subset (the
  count law was derived on it, so coso/servo's ``_Position`` attribution does
  not move) but each rotation read as the canonical frame
  ``R = [A; B; A x B]``;
- ``full`` -- every decodable frame (the 577-record dev population), i.e. the
  records the historical gate dropped are included.  This is a measurement,
  not a placement law (the 129-byte layer is a connector/constraint layer,
  P3PL-2).

The dyn-57 baseline (``docs/evidence/2026-12-07-tr1700-units-and-129b.md``:
289 pairs, 14 within 1 mm, 32 within 5 mm, and the per-assembly table) is the
reference every delta is taken against.  Honest zeros are reported as zeros.

Optimisation: when no 129-byte frame record exists anywhere under
``--w9-dir``, the parser cannot change a pose, so a cached ``before`` side is
reused for ``after``/``full`` instead of rebuilding (the row notes it).  With
``--baseline-cache`` a dyn-57-style ``{assembly}.leaves.json`` directory seeds
the ``before`` side.

Outputs (ONLY under the dyn-72 runtime directory,
``~/.local/state/catpart-parser/coding-plan/runs/dyn-72`` by default):

- ``tr1700-129b-poses.csv`` -- one row per (assembly, mode);
- ``tr1700-129b-poses-summary.csv`` -- totals per mode vs the dyn-57 baseline.

Run (heavy: the W9 snapshot; lock the corpus and bound memory)::

    ulimit -Sv 8000000
    flock /tmp/catpart-corpus-run.lock \\
        .venv/bin/python -I scripts/triage/eval_tr1700_129b_poses.py \\
        --modes before,after,full
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import csv
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import catpart.fixtures_assembly as fa  # noqa: E402
import eval_assembly_graph as eag  # noqa: E402
import p32_w9_step_oracle_join as p32  # noqa: E402
import step_oracle_fidelity as sof  # noqa: E402
from catpart.assembly import build_assembly_graph, flatten  # noqa: E402

DEFAULT_W9 = eag.DEFAULT_W9
DEFAULT_ORACLE = eag.DEFAULT_ORACLE
DEFAULT_JOIN = eag.DEFAULT_JOIN
DEFAULT_OUT = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-72"
)

POSES_CSV = "tr1700-129b-poses.csv"
SUMMARY_CSV = "tr1700-129b-poses-summary.csv"

POSES_HEADER = [
    "assembly", "mode", "parser", "leaves", "paired", "within_1mm",
    "within_5mm", "p10_mm", "p50_mm", "p90_mm", "delta_paired",
    "delta_within_1mm", "delta_within_5mm", "note",
]
SUMMARY_HEADER = [
    "mode", "assemblies", "leaves", "paired", "within_1mm", "within_5mm",
    "dyn57_paired", "dyn57_within_1mm", "dyn57_within_5mm", "delta_paired",
    "delta_within_1mm", "delta_within_5mm",
]

MODES = ("before", "after", "full")

#: The dyn-57 baseline, per assembly (``paired``, ``1 mm``, ``5 mm``), from
#: docs/evidence/2026-12-07-tr1700-units-and-129b.md section 2.2.
DYN57_BASELINE: dict[str, tuple[int, int, int]] = {
    "BW-Flooding-compartment-sup": (5, 0, 0),
    "BW-section-bow": (66, 3, 4),
    "MD-Compart-02A-mtu": (10, 0, 4),
    "MD-Control-power-room": (50, 3, 5),
    "MD-MTU-16V-652-MB81": (0, 0, 0),
    "MD-Medio-Stern": (101, 8, 19),
    "MD-swbd-panel-0A1w": (0, 0, 0),
    "VM-vela-Mast": (30, 0, 0),
    "submarine-Tr-1700-S42-vela-Mast": (27, 0, 0),
}


# ---------------------------------------------------------------------------
# parser modes


def legacy_scan(data: bytes) -> list[dict]:
    """The pre-dyn-72 placement scanner (verbatim): ``d3..d6`` as a quaternion."""
    records = []
    i = 0
    n = len(data)
    while i <= n - 129:
        if (
            (data[i : i + 2] == b"\xb5\x13" or data[i : i + 2] == b"\xb5\x03")
            and data[i + 2] == 0x27
            and data[i + 8] == fa.SEPARATOR_BYTE
        ):
            oid = struct.unpack_from("<I", data, i + 4)[0]
            doubles = struct.unpack_from("<15d", data, i + 9)
            if all(math.isfinite(d) for d in doubles):
                t = doubles[0:3]
                q = doubles[3:7]
                norm2 = q[0] ** 2 + q[1] ** 2 + q[2] ** 2 + q[3] ** 2
                if abs(norm2 - 1.0) <= 1e-9:
                    records.append({
                        "object_id": oid,
                        "translation": list(t),
                        "quaternion": list(q),
                        "offset": i,
                    })
                    i += 129
                    continue
        i += 1
    return records


def full_scan(data: bytes) -> list[dict]:
    """Every decodable frame (the full-population hypothesis)."""
    return fa.parse_129b_frame_records(data)


@contextlib.contextmanager
def parser_mode(mode: str):
    """Temporarily select the 129-byte scanner a graph build sees."""
    original = fa.parse_129b_transform_records
    try:
        if mode == "before":
            fa.parse_129b_transform_records = legacy_scan
        elif mode == "full":
            fa.parse_129b_transform_records = full_scan
        yield
    finally:
        fa.parse_129b_transform_records = original


PARSER_LABEL = {
    "before": "legacy d3..d6 quaternion, 411-subset",
    "after": "dyn-72 frame quaternion, 411-subset",
    "full": "dyn-72 frame quaternion, 577 population",
}


# ---------------------------------------------------------------------------
# helpers


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * (len(ordered) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def _fmt(value: float | None) -> str:
    return "" if value is None else f"{value:.12g}"


def _write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def _load_leaves(path: Path) -> list[dict] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, list) else None


def _save_leaves(path: Path, leaves: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(leaves), encoding="utf-8")


def _leaves(
    mode: str,
    step: str,
    root_path: Path,
    cache_dir: Path | None,
    timeout: float,
) -> tuple[list[dict], str]:
    """Cached (or freshly built) flattened leaves of one assembly and one mode."""
    cache_path = cache_dir / f"{step}.{mode}.leaves.json" if cache_dir else None
    if cache_path is not None:
        cached = _load_leaves(cache_path)
        if cached is not None:
            return cached, "cached"
    with parser_mode(mode), eag.deadline(timeout):
        graph = build_assembly_graph(root_path)
        leaves = flatten(graph)
    if cache_path is not None:
        _save_leaves(cache_path, leaves)
    return leaves, "built"


def _census_frames(w9_dir: Path) -> tuple[int, int, dict[str, int]]:
    """(documents with frames, total frames, per-document counts) under W9."""
    per_document: dict[str, int] = {}
    total = 0
    for path in sorted(w9_dir.rglob("*.CATProduct")):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        frames = len(fa.parse_129b_frame_records(data))
        if frames:
            per_document[path.name] = frames
            total += frames
    return len(per_document), total, per_document


def _score_mode(
    leaves: list[dict],
    groups: dict,
    stems: dict,
    solids_by_index: dict,
    scale: float,
) -> dict:
    records = eag.pair_leaves(leaves, groups, stems, scale)
    distances = [
        record["distance"] for record in records
        if record["status"] == "paired"
    ]
    return {
        "records": records,
        "paired": len(distances),
        "within_1mm": sum(1 for value in distances if value <= 1.0),
        "within_5mm": sum(1 for value in distances if value <= 5.0),
        "p10_mm": _percentile(distances, 0.10),
        "p50_mm": _percentile(distances, 0.50),
        "p90_mm": _percentile(distances, 0.90),
    }


# ---------------------------------------------------------------------------
# main evaluation


def run(args) -> int:
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir: Path | None = args.cache_dir
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)

    solids_all = sof.load_oracle_jsonl(args.oracle)
    join_rows = list(csv.DictReader(args.join.open(newline="")))
    snapshots = sorted(args.w9_dir.rglob("*.CATProduct"))
    by_stem = {path.stem: path for path in snapshots}

    n_docs, n_frames, per_document = _census_frames(args.w9_dir)
    print(
        f"129b census: {n_frames} frame(s) in {n_docs} document(s) under "
        f"{args.w9_dir}",
        flush=True,
    )
    census_zero = n_frames == 0

    modes = [mode.strip() for mode in args.modes.split(",") if mode.strip()]
    unknown = [mode for mode in modes if mode not in MODES]
    if unknown:
        raise SystemExit(f"unknown mode(s) {unknown}; choose from {MODES}")

    steps = [args.assembly] if args.assembly else sorted(p32.JOIN_ROOTS)
    rows: list[dict] = []
    totals: dict[str, collections.Counter] = {
        mode: collections.Counter() for mode in modes
    }
    for step in steps:
        if step not in p32.JOIN_ROOTS:
            raise SystemExit(f"unknown TR-1700 assembly {step!r}")
        root = p32.JOIN_ROOTS[step]
        if root not in by_stem:
            print(f"  {step}: root product {root!r} not found", flush=True)
            continue
        step_solids = [solid for solid in solids_all if solid.step_file == step]
        scale, _frame = eag.assembly_frame(step, step_solids)
        groups = eag.oracle_groups(solids_all, step)
        stems = eag.join_stems(join_rows, step)
        solids_by_index = {
            index: (solid, bbox)
            for entries in groups.values()
            for index, solid, bbox in entries
        }
        baseline = DYN57_BASELINE.get(step)
        scored: dict[str, dict] = {}
        for mode in modes:
            note = ""
            if (
                census_zero
                and mode != "before"
                and "before" in scored
            ):
                # No 129-byte frame exists in the snapshot: the parser cannot
                # change a pose, so the before side is the after side.
                leaves = scored["before"]["leaves"]
                source = "reused-before (129b census is zero)"
            else:
                if (
                    census_zero
                    and mode == "before"
                    and args.baseline_cache is not None
                ):
                    seeded = _load_leaves(args.baseline_cache / f"{step}.leaves.json")
                    if seeded is not None and cache_dir is not None:
                        _save_leaves(cache_dir / f"{step}.before.leaves.json", seeded)
                        note = "seeded from the dyn-57 baseline cache"
                leaves, source = _leaves(mode, step, by_stem[root], cache_dir, args.timeout)
            score = _score_mode(leaves, groups, stems, solids_by_index, scale)
            score.update({
                "leaves": leaves,
                "source": source,
                "note": note,
            })
            scored[mode] = score
            reference = baseline or (0, 0, 0)
            rows.append({
                "assembly": step,
                "mode": mode,
                "parser": PARSER_LABEL[mode],
                "leaves": len(leaves),
                "paired": score["paired"],
                "within_1mm": score["within_1mm"],
                "within_5mm": score["within_5mm"],
                "p10_mm": _fmt(score["p10_mm"]),
                "p50_mm": _fmt(score["p50_mm"]),
                "p90_mm": _fmt(score["p90_mm"]),
                "delta_paired": score["paired"] - reference[0],
                "delta_within_1mm": score["within_1mm"] - reference[1],
                "delta_within_5mm": score["within_5mm"] - reference[2],
                "note": note or source,
            })
            counter = totals[mode]
            counter["assemblies"] += 1
            counter["leaves"] += len(leaves)
            counter["paired"] += score["paired"]
            counter["within_1mm"] += score["within_1mm"]
            counter["within_5mm"] += score["within_5mm"]
        print(
            f"  {step}: "
            + " ".join(
                f"{mode} paired {scored[mode]['paired']} "
                f"1mm {scored[mode]['within_1mm']} "
                f"5mm {scored[mode]['within_5mm']}"
                for mode in modes
                if mode in scored
            ),
            flush=True,
        )

    summary_rows = []
    baseline_steps = [step for step in steps if step in DYN57_BASELINE]
    reference_totals = (
        tuple(
            sum(DYN57_BASELINE[step][k] for step in baseline_steps)
            for k in range(3)
        )
        if baseline_steps
        else (0, 0, 0)
    )
    for mode in modes:
        counter = totals[mode]
        summary_rows.append({
            "mode": mode,
            "assemblies": counter["assemblies"],
            "leaves": counter["leaves"],
            "paired": counter["paired"],
            "within_1mm": counter["within_1mm"],
            "within_5mm": counter["within_5mm"],
            "dyn57_paired": reference_totals[0],
            "dyn57_within_1mm": reference_totals[1],
            "dyn57_within_5mm": reference_totals[2],
            "delta_paired": counter["paired"] - reference_totals[0],
            "delta_within_1mm": counter["within_1mm"] - reference_totals[1],
            "delta_within_5mm": counter["within_5mm"] - reference_totals[2],
        })

    _write_csv(out_dir / POSES_CSV, POSES_HEADER, rows)
    _write_csv(out_dir / SUMMARY_CSV, SUMMARY_HEADER, summary_rows)
    for row in summary_rows:
        print(
            f"{row['mode']}: {row['assemblies']} assemblies, {row['leaves']} leaves, "
            f"paired {row['paired']} (dyn-57 {row['dyn57_paired']}, "
            f"delta {row['delta_paired']:+d}), 1 mm {row['within_1mm']} "
            f"(delta {row['delta_within_1mm']:+d}), 5 mm {row['within_5mm']} "
            f"(delta {row['delta_within_5mm']:+d})",
            flush=True,
        )
    print(f"-> {out_dir / POSES_CSV}")
    print(f"-> {out_dir / SUMMARY_CSV}")
    if per_document:
        for name, count in sorted(per_document.items()):
            print(f"   129b frames in {name}: {count}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Re-score the TR-1700 assembly poses before/after the 129-byte "
            "frame decoder wiring (dyn-72), against the dyn-57 baseline."
        )
    )
    parser.add_argument("--w9-dir", type=Path, default=DEFAULT_W9)
    parser.add_argument("--oracle", type=Path, default=DEFAULT_ORACLE)
    parser.add_argument("--join", type=Path, default=DEFAULT_JOIN)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--cache-dir", type=Path, default=None,
        help="per-assembly {assembly}.{mode}.leaves.json cache (runtime scratch)",
    )
    parser.add_argument(
        "--baseline-cache", type=Path, default=None,
        help="directory of dyn-57-style {assembly}.leaves.json to seed 'before'",
    )
    parser.add_argument(
        "--modes", default="before,after",
        help=f"comma-separated subset of {MODES} (default before,after)",
    )
    parser.add_argument("--assembly", default="", help="one TR-1700 assembly only")
    parser.add_argument("--timeout", type=float, default=1200.0,
                        help="per-assembly graph build deadline (seconds)")
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
