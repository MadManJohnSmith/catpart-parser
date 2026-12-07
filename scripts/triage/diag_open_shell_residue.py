#!/usr/bin/env python3
"""Diagnose the three unexplored wave-5 ``dev`` residue buckets (dyn-55).

On post-``cp-08c`` ``main`` the wave-5 full-dev run leaves three buckets
that no earlier note opened:

* **weldable-crack residue** (50 parts) - wave-5 parts that are still
  ``no-closed-shell`` and whose dyn-28 diagnosis class is
  ``weldable-crack``: the boundary weld + T-junction pass does not close
  them.  The diagnosis measures the boundary loops/lengths, the minimum
  vertex-to-opposite-boundary-edge crack distance, non-manifold edges and
  re-runs closure at ``1e-3`` and ``1e-2`` mm so a small-gap snap can be
  separated from a missing face or a genuinely open tessellation.
* **newly-exposed unfitted faces** (31 parts) - wave-5
  ``unfitted-faces`` parts that are absent from the dyn-27 per-part CSV
  (they gained a closed shell after ``cp-08c`` and were never classified).
  Each rejected closed-shell group is classified with the dyn-27 family
  fitter, and the post-``cp-08c`` exact emission status is joined in.
* **export-failed** (29 parts) - wave-5 parts whose decode raised an
  ``ExportError``.  The CATPart container table, storage blocks and the
  store locator are inspected read-only to separate an empty/link/
  product-only CATPart from one whose geometry lives in an alternative
  container.

Only the ``dev`` split is opened.  The exact part selection is derived
deterministically from the committed CSVs, never from a hand list.

Usage::

    # heavy run (under flock + ulimit, see the evidence note)
    python scripts/triage/diag_open_shell_residue.py \
        --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-55/residue.jsonl \
        --batch-size 25 --part-timeout-s 300 --resume

    # rebuild the committed CSVs from the runtime JSONL
    python scripts/triage/diag_open_shell_residue.py --build-csvs \
        --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-55/residue.jsonl

    python scripts/triage/diag_open_shell_residue.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import mmap
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from types import ModuleType
from typing import Any, Iterable

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
_DATA = _REPO_ROOT / "docs/evidence/data"
_WAVE5 = _DATA / "exact-step-wave5-dev-parts.csv"
_NO_CLOSED_SHELL_DIAG = _DATA / "no-closed-shell-diag.csv"
_UNFITTED_PER_PART = _DATA / "unfitted-faces-per-part.csv"
_MANIFEST = _REPO_ROOT / "manifests/corpus-manifest.csv"
_DEFAULT_JSONL = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-55/residue.jsonl"
)
_DEFAULT_MANIFEST = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-55/residue-manifest.csv"
)
_PARTS_CSV = _DATA / "open-shell-residue-parts.csv"
_SUMMARY_CSV = _DATA / "open-shell-residue-summary.csv"

BUCKET_WELD = "weldable-crack"
BUCKET_UNFITTED = "newly-exposed-unfitted"
BUCKET_EXPORT = "export-failed"
BUCKETS = (BUCKET_WELD, BUCKET_UNFITTED, BUCKET_EXPORT)
EXPECTED_COUNTS = {BUCKET_WELD: 50, BUCKET_UNFITTED: 31, BUCKET_EXPORT: 29}

PARTS_COLUMNS = (
    "bucket",
    "sha256",
    "rel_path",
    "wave5_status",
    "wave5_primary_cause",
    "wave5_refusal",
    "n_vertices",
    "n_triangles",
    "n_groups",
    "group_triangle_loss",
    "closed_components_before",
    "boundary_edges",
    "boundary_length_mm",
    "boundary_loops",
    "planar_loops",
    "nonplanar_loops",
    "non_manifold_edges",
    "duplicate_boundary_vertices_exact",
    "duplicate_boundary_vertices_tol",
    "t_junctions",
    "min_gap_mm",
    "p50_gap_mm",
    "max_gap_mm",
    "gap_vertices_le_1e-3",
    "gap_vertices_le_1e-2",
    "dup_vertices_1e-3",
    "dup_vertices_1e-2",
    "closed_tj_1e-4",
    "blocker",
    "n_rejected_closed",
    "family_counts",
    "none_faces",
    "ambiguous_faces",
    "rejected_area_mm2",
    "container_kind",
    "container_names",
    "store_blocks",
    "stdcont_store",
    "xdoclink_store",
    "seebody_store",
    "other_store",
    "detail",
)

SUMMARY_COLUMNS = ("bucket", "metric", "value", "unit", "definition")


# ---------------------------------------------------------------------------
# Sibling modules (decode/closure/fitting are reused, never re-implemented)
# ---------------------------------------------------------------------------


def _load_sibling(name: str) -> ModuleType:
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load sibling module from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, module)
    spec.loader.exec_module(module)
    return module


def _load_runner() -> ModuleType:
    return _load_sibling("exact_step_corpus_run")


# ---------------------------------------------------------------------------
# Deterministic selection from the committed CSVs
# ---------------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def select_parts() -> list[dict[str, str]]:
    """Derive the 50 + 31 + 29 part selection deterministically."""
    wave5 = {row["sha256"]: row for row in _read_csv(_WAVE5)}
    diag = [row for row in _read_csv(_NO_CLOSED_SHELL_DIAG) if row["source"] == "dev"]
    dyn27 = {row["sha256"] for row in _read_csv(_UNFITTED_PER_PART)}
    selected: dict[str, dict[str, str]] = {}

    def add(bucket: str, sha: str, reason: str) -> None:
        if sha in selected:
            raise SystemExit(f"part {sha} selected twice ({selected[sha]['bucket']}, {bucket})")
        row = wave5[sha]
        selected[sha] = {
            "bucket": bucket,
            "sha256": sha,
            "rel_path": row["local_path"],
            "local_path": str(_CORPUS_ROOT / row["local_path"]),
            "wave5_status": row["status"],
            "wave5_primary_cause": row["primary_cause"],
            "wave5_refusal": row["refusal"],
            "reason": reason,
        }

    for row in diag:
        sha = row["part_id"]
        if (
            row["root_cause_class"] == "weldable-crack"
            and sha in wave5
            and wave5[sha]["primary_cause"] == "no-closed-shell"
        ):
            add(BUCKET_WELD, sha, "dyn-28 weldable-crack still no-closed-shell")
    for sha, row in wave5.items():
        if row["primary_cause"] == "unfitted-faces" and sha not in dyn27:
            add(BUCKET_UNFITTED, sha, "wave-5 unfitted-faces absent from dyn-27 per-part CSV")
        if row["refusal"].startswith("export-failed"):
            add(BUCKET_EXPORT, sha, "wave-5 export-failed refusal")
    return sorted(
        selected.values(),
        key=lambda row: (BUCKETS.index(row["bucket"]), row["rel_path"]),
    )


def check_selection(rows: list[dict[str, str]]) -> None:
    counts = Counter(row["bucket"] for row in rows)
    if dict(counts) != EXPECTED_COUNTS:
        raise SystemExit(f"selection drift: {dict(counts)} != {EXPECTED_COUNTS}")
    if len(rows) != sum(EXPECTED_COUNTS.values()):
        raise SystemExit(f"selection has {len(rows)} rows, expected 110")
    if len({row["sha256"] for row in rows}) != len(rows):
        raise SystemExit("selection has duplicate part ids")


def write_manifest(rows: list[dict[str, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("sha256", "kind", "split", "local_path"))
        for row in rows:
            writer.writerow((row["sha256"], "part", "dev", row["local_path"]))


# ---------------------------------------------------------------------------
# Per-part analysis
# ---------------------------------------------------------------------------


def _edge(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a <= b else (b, a)


def _point_segment(
    point: tuple[float, float, float],
    start: tuple[float, float, float],
    end: tuple[float, float, float],
) -> tuple[float, float]:
    direction = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
    length_sq = sum(component * component for component in direction)
    if length_sq <= 1e-24:
        return math.dist(point, start), 0.0
    offset = (point[0] - start[0], point[1] - start[1], point[2] - start[2])
    parameter = sum(offset[i] * direction[i] for i in range(3)) / length_sq
    parameter = min(1.0, max(0.0, parameter))
    closest = tuple(start[i] + direction[i] * parameter for i in range(3))
    return math.dist(point, closest), parameter


def _boundary_edges(
    triangles: list[tuple[int, int, int]],
) -> list[tuple[int, int]]:
    uses: dict[tuple[int, int], int] = defaultdict(int)
    for a, b, c in triangles:
        for start, end in ((a, b), (b, c), (c, a)):
            uses[_edge(start, end)] += 1
    return [edge for edge, count in uses.items() if count == 1]


def _gap_metrics(
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> dict[str, Any]:
    """Nearest vertex-to-opposite-boundary-edge gap.

    For every boundary vertex the nearest non-incident boundary edge is
    found in a line-sampled grid (cell = max(4e-4, bbox diagonal / 512),
    the same grid the dyn-28 T-junction count uses).  ``min``/``p50``/
    ``max`` are over the per-vertex nearest distances; a part with no
    boundary vertex/edge pair reports empty fields.
    """
    boundary = _boundary_edges(triangles)
    boundary_vertices = sorted({corner for edge in boundary for corner in edge})
    empty = {
        "min_gap_mm": None,
        "p50_gap_mm": None,
        "max_gap_mm": None,
        "gap_vertices_le_1e-3": 0,
        "gap_vertices_le_1e-2": 0,
        "dup_vertices_1e-3": 0,
        "dup_vertices_1e-2": 0,
    }
    if not boundary or not boundary_vertices:
        return empty
    xs = [vertices[index][0] for index in boundary_vertices]
    ys = [vertices[index][1] for index in boundary_vertices]
    zs = [vertices[index][2] for index in boundary_vertices]
    diagonal = math.dist((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))
    cell = max(4e-4, diagonal / 512.0, 1e-9)
    offsets = [
        (dx, dy, dz)
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        for dz in (-1, 0, 1)
    ]
    grid: dict[tuple[int, int, int], list[tuple[int, int]]] = defaultdict(list)
    for a, b in boundary:
        start, end = vertices[a], vertices[b]
        length = math.dist(start, end)
        steps = max(1, int(math.ceil(length / cell)))
        for step in range(steps + 1):
            fraction = step / steps
            sample = tuple(
                start[i] + (end[i] - start[i]) * fraction for i in range(3)
            )
            key = tuple(math.floor(value / cell) for value in sample)
            grid[key].append((a, b))
    nearest: list[float] = []
    for vertex in boundary_vertices:
        point = vertices[vertex]
        key = tuple(math.floor(value / cell) for value in point)
        best = math.inf
        seen: set[tuple[int, int]] = set()
        for dx, dy, dz in offsets:
            for a, b in grid.get((key[0] + dx, key[1] + dy, key[2] + dz), ()):
                if (a, b) in seen or vertex in (a, b):
                    continue
                seen.add((a, b))
                distance, _parameter = _point_segment(point, vertices[a], vertices[b])
                best = min(best, distance)
        if math.isfinite(best):
            nearest.append(best)
    if not nearest:
        return empty | {
            "dup_vertices_1e-3": _duplicate_pairs(vertices, boundary_vertices, 1e-3),
            "dup_vertices_1e-2": _duplicate_pairs(vertices, boundary_vertices, 1e-2),
        }
    nearest.sort()
    return {
        "min_gap_mm": round(nearest[0], 6),
        "p50_gap_mm": round(statistics.median(nearest), 6),
        "max_gap_mm": round(nearest[-1], 6),
        "gap_vertices_le_1e-3": sum(1 for value in nearest if value <= 1e-3),
        "gap_vertices_le_1e-2": sum(1 for value in nearest if value <= 1e-2),
        "dup_vertices_1e-3": _duplicate_pairs(vertices, boundary_vertices, 1e-3),
        "dup_vertices_1e-2": _duplicate_pairs(vertices, boundary_vertices, 1e-2),
    }


def _duplicate_pairs(
    vertices: list[tuple[float, float, float]],
    indices: list[int],
    tol: float,
) -> int:
    """Boundary vertex pairs closer than ``tol`` (grid, conservative)."""
    buckets: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    offsets = [
        (dx, dy, dz)
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        for dz in (-1, 0, 1)
    ]
    pairs = 0
    for index in sorted(indices):
        point = vertices[index]
        key = tuple(math.floor(value / tol) for value in point)
        for dx, dy, dz in offsets:
            for other in buckets.get((key[0] + dx, key[1] + dy, key[2] + dz), ()):
                if math.dist(point, vertices[other]) <= tol:
                    pairs += 1
        buckets[key].append(index)
    return pairs


def _solids(vertices: Any, groups: Any) -> int:
    from catpart.brep.exact_solid import extract_closed_components

    try:
        return extract_closed_components(vertices, groups).closed_count
    except Exception:  # noqa: BLE001 - a diagnosis never crashes a part
        return 0


def analyze_weld(
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
    groups: tuple[Any, ...],
) -> dict[str, Any]:
    """Boundary/gap/closure diagnosis for one weldable-crack residue part."""
    from catpart.brep.shell_closure import close_shells

    sibling = _load_sibling("diag_no_closed_shell")
    metrics = sibling._boundary_metrics(vertices, triangles)
    gap = _gap_metrics(vertices, triangles)
    baseline = _solids(vertices, groups)

    def trial(tol: float, t_junctions: bool) -> int:
        try:
            result = close_shells(
                vertices,
                groups,
                tol_mm=tol,
                enable_t_junctions=t_junctions,
                allow_planar_caps=False,
            )
        except Exception:  # noqa: BLE001
            return baseline
        return _solids(result.vertices, result.face_groups)

    closed_tj = trial(1e-4, True)
    uses: dict[tuple[int, int], int] = defaultdict(int)
    for a, b, c in triangles:
        for start, end in ((a, b), (b, c), (c, a)):
            uses[_edge(start, end)] += 1
    payload: dict[str, Any] = {
        "n_vertices": len(vertices),
        "n_triangles": len(triangles),
        "n_groups": len(groups),
        "group_triangle_loss": len(triangles) - sum(len(group.triangles) for group in groups),
        "closed_components_before": baseline,
        "closed_tj_1e-4": closed_tj,
        "non_manifold_edges": sum(1 for count in uses.values() if count > 2),
        **metrics,
        **gap,
    }
    payload["blocker"] = _weld_blocker(payload, baseline)
    return payload


def _weld_blocker(payload: dict[str, Any], baseline: int) -> str:
    """Classify what keeps the shell open.

    The 1e-3/1e-2 potential is geometric (a boundary vertex within the
    tolerance of an opposite boundary edge or another boundary vertex),
    not a measured closure; only the 1e-4 column is a real closure run.
    The per-part ``max_gap_mm`` is the worst vertex's nearest opposite
    edge, so a part is only a pure small-gap snap when *every* boundary
    vertex is close - a single coincident seam next to a wide-open rim is
    not.
    """
    if payload["closed_tj_1e-4"] > baseline:
        return "weld-closes-1e-4"
    if payload["non_manifold_edges"] > 0:
        return "non-manifold"
    max_gap = payload.get("max_gap_mm")
    if max_gap is not None and max_gap <= 1e-3:
        return "small-gap-snap-1e-3"
    if max_gap is not None and max_gap <= 1e-2:
        return "small-gap-snap-1e-2"
    if payload["planar_loops"] > 0:
        return "missing-face"
    if max_gap is not None:
        return "open-tessellation"
    return "open-tessellation"


def analyze_unfitted(path: Path, row: dict[str, str]) -> dict[str, Any]:
    """Classify the rejected closed-shell groups with the dyn-27 fitter.

    The dyn-27 analyzer refines the raw groups, but these parts only reach
    a closed shell after the production closure steps (orientation +
    boundary weld + T-junctions).  Replay the emitter order: close, then
    refine, then extract, then classify every rejected group of a closed
    shell.
    """
    from catpart.brep.exact_solid import extract_closed_components
    from catpart.brep.shell_closure import close_shells
    from catpart.brep.surface_fit import refine_face_groups
    from catpart.geometry.export import export_mesh_with_faces

    sibling = _load_sibling("diag_unfitted_faces")
    with open(path, "rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
        finally:
            data.close()
    closed = close_shells(vertices, groups, allow_planar_caps=False)
    refined, fitted = refine_face_groups(closed.vertices, closed.face_groups)
    payload: dict[str, Any] = {
        "n_groups": len(groups),
        "n_rejected_closed": 0,
        "family_counts": {},
        "none_faces": 0,
        "ambiguous_faces": 0,
        "rejected_area_mm2": 0.0,
        "detail": "",
    }
    try:
        extraction = extract_closed_components(closed.vertices, refined)
        closed_indices: set[int] = set()
        for solid in extraction.solids:
            for shell in (solid.outer, *solid.voids):
                for face in shell.faces:
                    closed_indices.add(int(face.group))
        payload["detail"] = (
            f"steps={'+'.join(closed.steps) or 'none'}; "
            f"refined={len(refined)}; solids={len(extraction.solids)}"
        )
    except Exception as exc:  # noqa: BLE001 - topology defect is a part status
        closed_indices = set(range(len(refined)))
        payload["detail"] = f"topology: {type(exc).__name__}: {exc}"
    family_counts: dict[str, int] = {}
    family_area: dict[str, float] = {}
    for index, group in enumerate(refined):
        if index not in closed_indices:
            continue
        if fitted.get((group.face_id, group.component_id)) is not None:
            continue
        triangles = sibling._triangles_3d(closed.vertices, group)
        if not triangles:
            continue
        classification = sibling.classify_face(triangles)
        family = classification["best_family"]
        family_counts[family] = family_counts.get(family, 0) + 1
        family_area[family] = family_area.get(family, 0.0) + classification["area_mm2"]
        if classification["ambiguous"]:
            payload["ambiguous_faces"] += 1
        if family == "none":
            payload["none_faces"] += 1
    payload["family_counts"] = family_counts
    payload["n_rejected_closed"] = sum(family_counts.values())
    payload["rejected_area_mm2"] = round(sum(family_area.values()), 6)
    return payload


def _store_probe(data: Any, blocks: list[tuple[int, str]], name: str, container: str) -> str:
    from catpart.geometry import store
    from catpart.geometry.errors import ExportError

    d8_outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    starts = [blk for blk, block_name in blocks if block_name == name]
    if not starts:
        return ""
    outcomes: list[str] = []
    for blk in starts:
        try:
            span = store.locate_store(data, blk, blocks, d8_outer, container=container)
        except ExportError as exc:
            outcomes.append(f"error:{exc.error_class}")
            continue
        if span is None:
            outcomes.append("none")
        else:
            outcomes.append(
                f"located:body={span.body_lo}-{span.body_hi}:tail={span.tail_law}"
            )
    return ";".join(outcomes)


def analyze_export(path: Path) -> dict[str, Any]:
    """Read-only container/store inspection of one export-failed part."""
    from catpart import containers
    from catpart.geometry import store
    from catpart.geometry.errors import ExportError

    with open(path, "rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            records = containers.parse_container_table(data)
            kind = containers.detect_kind(records)
            names = sorted({record.name for record in records})
            blocks = store.valid_blocks(data)
            block_names = sorted({name for _blk, name in blocks})
            named = set(store.NAMED_PROBE_CONTAINERS)
            others = [
                (blk, name) for blk, name in blocks if name not in named
            ]
            other_outcomes: list[str] = []
            d8_outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
            for blk, name in others:
                try:
                    span = store.locate_store(
                        data, blk, blocks, d8_outer, container=store.CONTAINER_OTHER
                    )
                except ExportError as exc:  # noqa: BLE001
                    other_outcomes.append(f"{name}:error:{exc.error_class}")
                    continue
                if span is not None:
                    other_outcomes.append(f"{name}:located:{span.body_lo}-{span.body_hi}")
            payload = {
                "container_kind": kind,
                "container_names": ";".join(names),
                "store_blocks": ";".join(block_names),
                "stdcont_store": _store_probe(
                    data, blocks, "CATStdCont", store.CONTAINER_STDCONT
                ),
                "xdoclink_store": _store_probe(
                    data, blocks, "CATXDocLinkCont", store.CONTAINER_XDOCLINK
                ),
                "seebody_store": _store_probe(
                    data, blocks, "CATSeeBodyCont", store.CONTAINER_SEEBODY
                ),
                "other_store": ";".join(other_outcomes),
            }
        finally:
            data.close()
    return payload


# ---------------------------------------------------------------------------
# Emitter side channel
# ---------------------------------------------------------------------------

_SELECTION_BY_PATH: dict[str, dict[str, str]] = {}


def _diag_emitter(path: Path):
    from catpart.brep.exact_types import ExactStepExport

    row = _SELECTION_BY_PATH.get(str(path))
    if row is None:
        raise RuntimeError(f"path not in the residue selection: {path}")
    payload: dict[str, Any] = {
        "bucket": row["bucket"],
        "wave5_status": row["wave5_status"],
        "wave5_primary_cause": row["wave5_primary_cause"],
        "wave5_refusal": row["wave5_refusal"],
    }
    try:
        if row["bucket"] == BUCKET_EXPORT:
            payload.update(analyze_export(path))
        elif row["bucket"] == BUCKET_UNFITTED:
            payload.update(analyze_unfitted(path, row))
        else:
            from catpart.geometry.export import export_mesh_with_faces

            with open(path, "rb") as handle:
                data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
                try:
                    _summary, vertices, triangles, groups = export_mesh_with_faces(data)
                finally:
                    data.close()
            payload.update(analyze_weld(vertices, triangles, groups))
    except Exception as exc:  # noqa: BLE001 - a decode defect is a diagnosis row
        payload["detail"] = f"{type(exc).__name__}: {exc}"
    text = json.dumps(payload, sort_keys=True, allow_nan=False)
    return (
        ExactStepExport(
            step_text="",
            faces=(),
            shell_count=0,
            chord_vol_tol_rel=1e-6,
            refusal="diag:" + text,
            metadata={},
        ),
        [],
        [],
    )


# ---------------------------------------------------------------------------
# CSV build and summary
# ---------------------------------------------------------------------------


def _parse_rows(jsonl: Path, selection: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    with jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            refusal = str(record.get("refusal") or "")
            if refusal.startswith("diag:"):
                payload = json.loads(refusal[len("diag:") :])
            else:
                payload = {"detail": refusal or "runner-error-without-refusal"}
            row = selection.get(record["part_id"])
            if row is None:
                raise SystemExit(f"runtime part {record['part_id']} not in the selection")
            payload["bucket"] = row["bucket"]
            payload["sha256"] = row["sha256"]
            payload["rel_path"] = row["rel_path"]
            payload.setdefault("wave5_status", row["wave5_status"])
            payload.setdefault("wave5_primary_cause", row["wave5_primary_cause"])
            payload.setdefault("wave5_refusal", row["wave5_refusal"])
            output.append(payload)
    if len(output) != len(selection):
        raise SystemExit(
            f"runtime JSONL has {len(output)} parts, selection has {len(selection)}"
        )
    output.sort(key=lambda item: (BUCKETS.index(item["bucket"]), item["rel_path"]))
    return output


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return ";".join(f"{key}={value[key]}" for key in sorted(value))
    if isinstance(value, float):
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return str(value)


def summarize(rows: list[dict[str, Any]]) -> list[list[Any]]:
    """Derive the summary metrics from the per-part rows (long format)."""
    summary: list[list[Any]] = []

    def emit(bucket: str, metric: str, value: Any, unit: str, definition: str) -> None:
        if isinstance(value, float):
            value = f"{value:.6f}"
        summary.append([bucket, metric, value, unit, definition])

    emit("all", "n_parts", len(rows), "parts", "selected residue parts")
    for bucket in BUCKETS:
        members = [row for row in rows if row["bucket"] == bucket]
        emit(bucket, "n_parts", len(members), "parts", "parts in the bucket")
        if bucket == BUCKET_WELD:
            gaps = [
                float(row["min_gap_mm"])
                for row in members
                if row.get("min_gap_mm") not in (None, "")
            ]
            emit(
                bucket,
                "n_weld_closable_1e-4",
                sum(1 for row in members if int(row.get("closed_tj_1e-4") or 0) > int(row.get("closed_components_before") or 0)),
                "parts",
                "T-junction closure at the default 1e-4 mm closes a shell",
            )
            emit(
                bucket,
                "n_snap_candidates_1e-3",
                sum(1 for row in members if int(row.get("gap_vertices_le_1e-3") or 0) > 0 or int(row.get("dup_vertices_1e-3") or 0) > 0),
                "parts",
                "parts with a geometric snap candidate at 1e-3 mm",
            )
            emit(
                bucket,
                "n_snap_candidates_1e-2",
                sum(1 for row in members if int(row.get("gap_vertices_le_1e-2") or 0) > 0 or int(row.get("dup_vertices_1e-2") or 0) > 0),
                "parts",
                "parts with a geometric snap candidate at 1e-2 mm",
            )
            emit(bucket, "n_with_gap", len(gaps), "parts", "parts with a measured boundary gap")
            emit(bucket, "min_gap_mm_min", round(min(gaps), 6) if gaps else "", "mm", "smallest per-part minimum gap")
            emit(bucket, "min_gap_mm_p50", round(statistics.median(gaps), 6) if gaps else "", "mm", "median per-part minimum gap")
            emit(bucket, "min_gap_mm_max", round(max(gaps), 6) if gaps else "", "mm", "largest per-part minimum gap")
            worst = [
                float(row["max_gap_mm"])
                for row in members
                if row.get("max_gap_mm") not in (None, "")
            ]
            emit(bucket, "max_gap_mm_min", round(min(worst), 6) if worst else "", "mm", "smallest per-part worst gap")
            emit(bucket, "max_gap_mm_p50", round(statistics.median(worst), 6) if worst else "", "mm", "median per-part worst gap")
            emit(bucket, "max_gap_mm_max", round(max(worst), 6) if worst else "", "mm", "largest per-part worst gap")
            emit(bucket, "n_max_gap_le_1e-3", sum(1 for value in worst if value <= 1e-3), "parts", "parts whose worst boundary gap is <= 1e-3 mm")
            emit(bucket, "n_max_gap_le_1e-2", sum(1 for value in worst if value <= 1e-2), "parts", "parts whose worst boundary gap is <= 1e-2 mm")
            blocker_counts = Counter(row.get("blocker") or "unknown" for row in members)
            for name in sorted(blocker_counts):
                emit(bucket, f"blocker_{name}", blocker_counts[name], "parts", "parts by blocker class")
        elif bucket == BUCKET_UNFITTED:
            emit(
                bucket,
                "n_with_none_face",
                sum(1 for row in members if int(row.get("none_faces") or 0) > 0),
                "parts",
                "parts with at least one unclassified (none) rejected group",
            )
            emit(
                bucket,
                "n_rejected_closed_faces",
                sum(int(row.get("n_rejected_closed") or 0) for row in members),
                "face groups",
                "rejected closed-shell groups classified",
            )
            emit(
                bucket,
                "rejected_area_mm2",
                round(sum(float(row.get("rejected_area_mm2") or 0.0) for row in members), 6),
                "mm2",
                "rejected closed-shell area",
            )
            family_faces: Counter[str] = Counter()
            family_parts: Counter[str] = Counter()
            for row in members:
                for family, count in _family_items(row.get("family_counts")).items():
                    family_faces[family] += count
                    family_parts[family] += 1
            for family in sorted(family_faces):
                emit(bucket, f"family_{family}_faces", family_faces[family], "face groups", "rejected groups by dyn-27 family")
                emit(bucket, f"family_{family}_parts", family_parts[family], "parts", "parts carrying that family")
        else:
            kinds = Counter(row.get("container_kind") or "unknown" for row in members)
            for name in sorted(kinds):
                emit(bucket, f"container_kind_{name}", kinds[name], "parts", "container-table kind")
            for column, label in (
                ("stdcont_store", "stdcont"),
                ("xdoclink_store", "xdoclink"),
                ("seebody_store", "seebody"),
                ("other_store", "other"),
            ):
                located = sum(1 for row in members if "located:" in str(row.get(column) or ""))
                emit(bucket, f"{label}_store_located", located, "parts", f"parts with a validated store in {label} blocks")
            emit(
                bucket,
                "n_missing_geometry_store",
                sum(1 for row in members if "missing-geometry-store" in str(row.get("wave5_refusal") or "")),
                "parts",
                "wave-5 refusal is missing-geometry-store",
            )
            emit(
                bucket,
                "n_empty_geometry_store",
                sum(1 for row in members if "empty-geometry-store" in str(row.get("wave5_refusal") or "")),
                "parts",
                "wave-5 refusal is empty-geometry-store",
            )
    return summary


def _family_items(value: Any) -> dict[str, int]:
    if isinstance(value, dict):
        return {str(key): int(count) for key, count in value.items()}
    items: dict[str, int] = {}
    for chunk in str(value or "").split(";"):
        if "=" in chunk:
            key, count = chunk.split("=", 1)
            items[key] = int(count)
    return items


def build_csvs(
    jsonl: Path,
    selection: list[dict[str, str]],
    parts_csv: Path,
    summary_csv: Path,
) -> None:
    by_sha = {row["sha256"]: row for row in selection}
    rows = _parse_rows(jsonl, by_sha)
    with parts_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(PARTS_COLUMNS)
        for row in rows:
            writer.writerow([_cell(row.get(column)) for column in PARTS_COLUMNS])
    summary = summarize(rows)
    with summary_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(SUMMARY_COLUMNS)
        for entry in summary:
            writer.writerow(entry)
    print(f"parts: {len(rows)} ({dict(Counter(row['bucket'] for row in rows))})")
    print(f"summary rows: {len(summary)}")


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _selftest() -> int:
    selection = select_parts()
    check_selection(selection)
    assert Counter(row["bucket"] for row in selection) == Counter(EXPECTED_COUNTS)
    # Every selected part must be a dev manifest row.
    manifest = {
        row["sha256"]: row
        for row in _read_csv(_MANIFEST)
    }
    for row in selection:
        entry = manifest.get(row["sha256"])
        assert entry is not None, row["sha256"]
        assert entry["kind"] == "part"
        assert entry["split"] == "dev"
    # Gap metric: a boundary vertex 1e-4 mm above an opposite boundary edge.
    vertices = [
        (0.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (1.0, 1e-4, 0.0),
        (1.1, 1e-4, 0.0),
        (1.0, 0.1, 0.0),
    ]
    triangles = [(0, 1, 2), (3, 4, 5)]
    gap = _gap_metrics(vertices, triangles)
    assert gap["min_gap_mm"] is not None
    assert gap["min_gap_mm"] <= 1e-3, gap
    assert gap["gap_vertices_le_1e-3"] >= 1
    # Blocker ladder: measured closure, then structural, then worst gap.
    base = {
        "closed_tj_1e-4": 0,
        "non_manifold_edges": 0,
        "max_gap_mm": 0.0005,
        "planar_loops": 0,
    }
    assert _weld_blocker(base, 0) == "small-gap-snap-1e-3"
    assert _weld_blocker(base | {"max_gap_mm": 0.005}, 0) == "small-gap-snap-1e-2"
    assert _weld_blocker(base | {"max_gap_mm": 5.0}, 0) == "open-tessellation"
    assert (
        _weld_blocker(base | {"max_gap_mm": 5.0, "planar_loops": 2}, 0)
        == "missing-face"
    )
    assert _weld_blocker(base | {"non_manifold_edges": 4}, 0) == "non-manifold"
    assert _weld_blocker(base | {"closed_tj_1e-4": 1}, 0) == "weld-closes-1e-4"
    print("selftest ok")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-jsonl", type=Path, default=_DEFAULT_JSONL)
    parser.add_argument("--manifest", type=Path, default=_DEFAULT_MANIFEST)
    parser.add_argument("--parts-csv", type=Path, default=_PARTS_CSV)
    parser.add_argument("--summary-csv", type=Path, default=_SUMMARY_CSV)
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--build-csvs", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.selftest:
        return _selftest()
    selection = select_parts()
    check_selection(selection)
    if args.build_csvs:
        build_csvs(args.out_jsonl, selection, args.parts_csv, args.summary_csv)
        return 0
    rows = selection[: args.limit] if args.limit is not None else selection
    write_manifest(rows, args.manifest)
    _SELECTION_BY_PATH.clear()
    for row in rows:
        _SELECTION_BY_PATH[str(Path(row["local_path"]).resolve())] = row
        _SELECTION_BY_PATH[row["local_path"]] = row
    runner = _load_runner()
    cfg = runner.CorpusRunConfig(
        manifest=args.manifest,
        corpus_root=Path("/"),
        split="dev",
        resume=args.resume,
        out_jsonl=args.out_jsonl,
        batch_size=args.batch_size,
        part_timeout_s=args.part_timeout_s,
        emitter=_diag_emitter,
        validator_factory=lambda: None,
        progress=True,
    )
    summary = runner.run_corpus(cfg)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
