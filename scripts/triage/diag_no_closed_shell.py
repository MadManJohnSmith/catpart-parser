#!/usr/bin/env python3
"""Root-cause diagnosis of ``no-closed-shell`` parts (dyn-28).

Runs the decoded-mesh closure analysis over two measured populations and
writes the committed per-part CSV:

* ``dev`` — the 389 parts of the committed wave-4 CSV whose H1 ceiling
  band is ``no_closed_shell`` (359 emitter ``no-closed-shell`` refusals
  plus the 29 export errors and the one 300 s timeout);
* ``tr1700`` — the 186 distinct TR-1700 CATParts whose dyn-26 export
  refused with ``no-closed-shell``.  Held-out v1/v2 are never opened.

The heavy run goes through the corpus runner
(``exact_step_corpus_run.run_corpus``) with the mandated batch size,
resume and per-part wall-clock cap; the diagnosis is carried in the
runner refusal string as ``diag:<compact-json>`` so the uncommitted
raw JSONL stays the only runtime artifact.

Usage::

    # full diagnosis (run under flock + ulimit, see the evidence note)
    python scripts/triage/diag_no_closed_shell.py --source all \
        --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-28/diag.jsonl \
        --batch-size 25 --part-timeout-s 300 --resume

    # rebuild the committed CSVs from the runtime JSONL
    python scripts/triage/diag_no_closed_shell.py --build-csvs \
        --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-28/diag.jsonl

    python scripts/triage/diag_no_closed_shell.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import mmap
import sys
from collections import Counter, defaultdict
from pathlib import Path
from types import ModuleType
from typing import Any, Iterable

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
_WAVE4 = _REPO_ROOT / "docs/evidence/data/exact-step-wave4-dev-parts.csv"
_DEV_DIAG = _REPO_ROOT / "docs/evidence/data/no-closed-shell-diag.csv"
_CLASSES = _REPO_ROOT / "docs/evidence/data/no-closed-shell-classes.csv"
_TR_SNAPSHOT = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/"
    "Submarine-Tr-1700-S42-Catia"
)
_DYN26_PARTS = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-26/parts.jsonl"
)
_DEFAULT_JSONL = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-28/diag.jsonl"
)
_DEFAULT_MANIFEST = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-28/diag-manifest.csv"
)

DIAG_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "root_cause_class",
    "n_vertices",
    "n_triangles",
    "n_groups",
    "group_triangle_loss",
    "n_components",
    "closed_components_before",
    "open_components",
    "non_manifold_edges",
    "boundary_edges",
    "boundary_length_mm",
    "boundary_loops",
    "planar_loops",
    "nonplanar_loops",
    "duplicate_boundary_vertices_exact",
    "duplicate_boundary_vertices_tol",
    "t_junctions",
    "unoriented_components",
    "orientation_closable",
    "weld_closable",
    "weld_boundary_reduction",
    "t_junction_closable",
    "planar_cap_closable",
    "planar_caps",
    "closed_after",
    "closable",
    "steps",
    "refused",
)
CLASS_COLUMNS = (
    "root_cause_class",
    "count",
    "dev_count",
    "tr1700_count",
    "fraction_of_population",
    "orientation_closable",
    "orientation_closable_fraction",
    "weld_closable",
    "weld_closable_fraction",
    "t_junction_closable",
    "t_junction_closable_fraction",
    "planar_cap_closable",
    "planar_cap_closable_fraction",
    "full_pipeline_closable",
    "full_pipeline_closable_fraction",
)

CLASSES = (
    "decode-failed",
    "decoder-empty-mesh",
    "decoder-face-group-loss",
    "non-manifold",
    "closed-not-oriented",
    "weldable-crack",
    "t-junction",
    "planar-cap-hole",
    "sheet-body-not-solid",
    "open-nonplanar",
)

#: Classes that are honest negatives: no repair is claimed.
NEGATIVE_CLASSES = frozenset(
    {"decode-failed", "decoder-empty-mesh", "decoder-face-group-loss",
     "non-manifold", "sheet-body-not-solid", "open-nonplanar"}
)


# ---------------------------------------------------------------------------
# Runner bridge (scripts/triage is not a package)
# ---------------------------------------------------------------------------


def _load_runner() -> ModuleType:
    path = Path(__file__).with_name("exact_step_corpus_run.py")
    spec = importlib.util.spec_from_file_location("exact_step_corpus_run", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load corpus runner from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Population
# ---------------------------------------------------------------------------


def _dev_rows() -> list[dict[str, str]]:
    with _WAVE4.open(newline="", encoding="utf-8") as handle:
        rows = [
            row
            for row in csv.DictReader(handle)
            if row.get("ceiling_class") == "no_closed_shell"
        ]
    return sorted(rows, key=lambda row: row["sha256"])


def _tr_rows() -> list[dict[str, str]]:
    if not _DYN26_PARTS.is_file():
        raise SystemExit(
            f"dyn-26 parts JSONL not found: {_DYN26_PARTS} "
            "(the TR-1700 population is measured runtime, not committed)"
        )
    with _DYN26_PARTS.open(encoding="utf-8") as handle:
        rows = [
            json.loads(line)
            for line in handle
            if line.strip()
        ]
    stems = sorted(
        {row["stem"] for row in rows if row.get("refusal") == "no-closed-shell"}
    )
    output: list[dict[str, str]] = []
    for stem in stems:
        path = _TR_SNAPSHOT / f"{stem}.CATPart"
        if not path.is_file():
            raise SystemExit(f"TR-1700 part not found for stem {stem!r}: {path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        output.append(
            {
                "source": "tr1700",
                "part_id": digest,
                "rel_path": f"tr1700/{stem}.CATPart",
                "local_path": str(path),
                "stem": stem,
            }
        )
    return output


def build_population(source: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if source in ("dev", "all"):
        for row in _dev_rows():
            rows.append(
                {
                    "source": "dev",
                    "part_id": row["sha256"],
                    "rel_path": row["local_path"],
                    "local_path": str(_CORPUS_ROOT / row["local_path"]),
                }
            )
    if source in ("tr1700", "all"):
        rows.extend(_tr_rows())
    rows.sort(key=lambda row: (row["source"], row["rel_path"]))
    return rows


def stable_rel_path(local_path: str) -> str:
    """The committed, machine-independent path for one diagnosed part."""
    path = Path(local_path)
    try:
        return str(path.relative_to(_CORPUS_ROOT))
    except ValueError:
        return f"tr1700/{path.name}"


def source_for_path(local_path: str) -> str:
    return "tr1700" if "tr-1700" in local_path or "tr1700" in local_path else "dev"


def write_manifest(rows: list[dict[str, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("sha256", "kind", "split", "local_path"))
        for row in rows:
            writer.writerow((row["part_id"], "part", "dev", row["local_path"]))


# ---------------------------------------------------------------------------
# Per-part analysis (the emitter side channel)
# ---------------------------------------------------------------------------


def _edge(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a <= b else (b, a)


def _boundary_metrics(
    vertices: list[tuple[float, float, float]], triangles: list[tuple[int, int, int]]
) -> dict[str, Any]:
    uses: dict[tuple[int, int], list[int]] = defaultdict(list)
    for a, b, c in triangles:
        for start, end in ((a, b), (b, c), (c, a)):
            uses[_edge(start, end)].append(1 if start < end else -1)
    boundary = [edge for edge, signs in uses.items() if len(signs) == 1]
    boundary_vertices = sorted({corner for edge in boundary for corner in edge})
    length = sum(
        math.dist(vertices[a], vertices[b]) for a, b in boundary
    )
    # Boundary loops (connected components of the boundary graph) and
    # their planarity, measured with the same Newell criterion as the cap
    # step.
    adjacency: dict[int, list[int]] = defaultdict(list)
    for a, b in boundary:
        adjacency[a].append(b)
        adjacency[b].append(a)
    seen: set[int] = set()
    loops = 0
    planar = 0
    for start in adjacency:
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        members = []
        while stack:
            current = stack.pop()
            members.append(current)
            for other in adjacency[current]:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        loops += 1
        points = [vertices[index] for index in members]
        if len(points) >= 3:
            normal = [0.0, 0.0, 0.0]
            for index, current in enumerate(points):
                following = points[(index + 1) % len(points)]
                normal[0] += (current[1] - following[1]) * (current[2] + following[2])
                normal[1] += (current[2] - following[2]) * (current[0] + following[0])
                normal[2] += (current[0] - following[0]) * (current[1] + following[1])
            norm = math.sqrt(sum(component * component for component in normal))
            if norm > 1e-12:
                unit = [component / norm for component in normal]
                offset = sum(unit[i] * points[0][i] for i in range(3))
                deviation = max(
                    abs(sum(unit[i] * point[i] for i in range(3)) - offset)
                    for point in points
                )
                if deviation <= 1e-4:
                    planar += 1
    by_coordinate: dict[tuple[float, float, float], int] = defaultdict(int)
    for index in boundary_vertices:
        by_coordinate[vertices[index]] += 1
    duplicate_exact = sum(count - 1 for count in by_coordinate.values() if count > 1)
    duplicate_tol = 0
    ordered = sorted(boundary_vertices)
    buckets: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    cell = 1e-4
    offsets = [
        (dx, dy, dz)
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        for dz in (-1, 0, 1)
    ]
    for index in ordered:
        point = vertices[index]
        key = (
            math.floor(point[0] / cell),
            math.floor(point[1] / cell),
            math.floor(point[2] / cell),
        )
        for dx, dy, dz in offsets:
            for other_index in buckets.get(
                (key[0] + dx, key[1] + dy, key[2] + dz), ()
            ):
                other = vertices[other_index]
                if (
                    (point[0] - other[0]) ** 2
                    + (point[1] - other[1]) ** 2
                    + (point[2] - other[2]) ** 2
                    <= 1e-8
                ):
                    duplicate_tol += 1
        buckets[key].append(index)
    # T-junctions: boundary vertex strictly inside another boundary edge.
    # A line-sampled edge grid keeps this linear in the boundary size.
    t_junction_pairs: set[tuple[int, tuple[int, int]]] = set()
    if boundary:
        xs = [vertices[index][0] for index in boundary_vertices]
        ys = [vertices[index][1] for index in boundary_vertices]
        zs = [vertices[index][2] for index in boundary_vertices]
        diagonal = math.dist(
            (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
        )
        edge_cell = max(4e-4, diagonal / 512.0, 1e-9)
        edge_grid: dict[tuple[int, int, int], list[tuple[int, int]]] = defaultdict(list)
        for a, b in boundary:
            start, end = vertices[a], vertices[b]
            length = math.dist(start, end)
            steps = max(1, int(math.ceil(length / edge_cell)))
            for step in range(steps + 1):
                fraction = step / steps
                sample = tuple(
                    start[i] + (end[i] - start[i]) * fraction for i in range(3)
                )
                edge_grid[
                    (
                        math.floor(sample[0] / edge_cell),
                        math.floor(sample[1] / edge_cell),
                        math.floor(sample[2] / edge_cell),
                    )
                ].append((a, b))
        for vertex in boundary_vertices:
            point = vertices[vertex]
            key = (
                math.floor(point[0] / edge_cell),
                math.floor(point[1] / edge_cell),
                math.floor(point[2] / edge_cell),
            )
            seen_edges: set[tuple[int, int]] = set()
            for dx, dy, dz in offsets:
                for a, b in edge_grid.get(
                    (key[0] + dx, key[1] + dy, key[2] + dz), ()
                ):
                    if (a, b) in seen_edges or vertex in (a, b):
                        continue
                    seen_edges.add((a, b))
                    start, end = vertices[a], vertices[b]
                    edge_length = math.dist(start, end)
                    if edge_length <= 1e-12:
                        continue
                    distance, parameter = _point_segment(point, start, end)
                    margin = 1e-4 / edge_length
                    if distance <= 1e-4 and margin < parameter < 1.0 - margin:
                        t_junction_pairs.add((vertex, (a, b)))
    t_junctions = len(t_junction_pairs)
    # Component/orientation metrics.
    parent = list(range(len(triangles)))

    def find(item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    owner: dict[tuple[int, int], int] = {}
    for position, (a, b, c) in enumerate(triangles):
        for edge in (_edge(a, b), _edge(b, c), _edge(c, a)):
            first = owner.get(edge)
            if first is None:
                owner[edge] = position
            else:
                union(first, position)
    members: dict[int, list[int]] = defaultdict(list)
    for position in range(len(triangles)):
        members[find(position)].append(position)
    unoriented = 0
    for positions in members.values():
        signs: dict[tuple[int, int], list[int]] = defaultdict(list)
        for position in positions:
            a, b, c = triangles[position]
            for start, end in ((a, b), (b, c), (c, a)):
                signs[_edge(start, end)].append(1 if start < end else -1)
        if any(
            len(values) == 2 and values[0] == values[1]
            for values in signs.values()
        ):
            unoriented += 1
    return {
        "boundary_edges": len(boundary),
        "boundary_length_mm": round(length, 6),
        "boundary_loops": loops,
        "planar_loops": planar,
        "nonplanar_loops": loops - planar,
        "duplicate_boundary_vertices_exact": duplicate_exact,
        "duplicate_boundary_vertices_tol": duplicate_tol,
        "t_junctions": t_junctions,
        "unoriented_components": unoriented,
    }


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


def _solids(vertices, groups) -> tuple[int, str | None]:
    from catpart.brep.exact_solid import extract_closed_components

    try:
        return extract_closed_components(vertices, groups).closed_count, None
    except Exception as exc:  # noqa: BLE001 - a diagnosis never crashes a part
        return 0, f"{type(exc).__name__}: {exc}"


def diagnose(
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
    groups: tuple[Any, ...],
) -> dict[str, Any]:
    """Return the compact per-part diagnosis payload."""
    from catpart.brep.shell_closure import close_shells

    baseline, baseline_error = _solids(vertices, groups)
    invalid = [triangle for triangle in triangles if len(set(triangle)) != 3]
    n_groups = len(groups)
    group_triangles = sum(len(group.triangles) for group in groups)
    payload: dict[str, Any] = {
        "n_vertices": len(vertices),
        "n_triangles": len(triangles),
        "n_groups": n_groups,
        "group_triangle_loss": len(triangles) - group_triangles,
        "closed_components_before": baseline,
        "baseline_error": baseline_error
        or ("degenerate-triangle" if invalid else None),
        "orientation_closable": 0,
        "weld_closable": 0,
        "weld_boundary_reduction": 0,
        "t_junction_closable": 0,
        "planar_cap_closable": 0,
        "closed_after": baseline,
        "planar_caps": 0,
        "steps": "",
        "refused": "",
        "n_components": 0,
        "open_components": 0,
        "non_manifold_edges": 0,
        "boundary_edges": 0,
        "boundary_length_mm": 0.0,
        "boundary_loops": 0,
        "planar_loops": 0,
        "nonplanar_loops": 0,
        "duplicate_boundary_vertices_exact": 0,
        "duplicate_boundary_vertices_tol": 0,
        "t_junctions": 0,
        "unoriented_components": 0,
    }
    if not triangles:
        payload["root_cause_class"] = "decoder-empty-mesh"
        payload["closable"] = 0
        return payload
    payload.update(_boundary_metrics(vertices, triangles))
    # Edges over two uses and open components.
    uses: dict[tuple[int, int], int] = defaultdict(int)
    for a, b, c in triangles:
        for start, end in ((a, b), (b, c), (c, a)):
            uses[_edge(start, end)] += 1
    reports = _reports(vertices, triangles)
    payload["n_components"] = len(reports)
    payload["open_components"] = sum(1 for report in reports if not report["closed"])
    payload["non_manifold_edges"] = sum(
        1 for value in uses.values() if value > 2
    )

    try:
        orient = close_shells(
            vertices,
            groups,
            enable_weld=False,
            enable_t_junctions=False,
            allow_planar_caps=False,
        )
        weld = close_shells(
            vertices,
            groups,
            enable_t_junctions=False,
            allow_planar_caps=False,
        )
        # The T-junction and cap trials are skipped when the measured
        # boundary cannot contain their precondition: no T-junction pair,
        # or no planar boundary loop at all.  The skipped stage is a
        # provable no-op, so the reported stage outcomes stay identical
        # while the huge-part diagnosis drops two full closure passes.
        t_junction = (
            close_shells(vertices, groups, allow_planar_caps=False)
            if payload.get("t_junctions", 0) > 0
            else None
        )
        cap = (
            close_shells(vertices, groups, allow_planar_caps=True)
            if payload.get("planar_loops", 0) > 0
            else None
        )
    except Exception as exc:  # noqa: BLE001
        payload["refused"] = f"{type(exc).__name__}: {exc}"
        payload["root_cause_class"] = _classify(
            payload, baseline, baseline, baseline, baseline, baseline
        )
        return payload

    orient_closed, orient_error = _solids(orient.vertices, orient.face_groups)
    weld_closed, weld_error = _solids(weld.vertices, weld.face_groups)
    if t_junction is None:
        t_closed, t_error = weld_closed, None
    else:
        t_closed, t_error = _solids(t_junction.vertices, t_junction.face_groups)
    if cap is None:
        cap_closed, cap_error = t_closed, None
    else:
        cap_closed, cap_error = _solids(cap.vertices, cap.face_groups)
    payload["orientation_closable"] = int(orient_closed > baseline)
    payload["weld_closable"] = int(weld_closed > baseline)
    payload["weld_boundary_reduction"] = max(
        0, weld.boundary_edges_before - weld.boundary_edges_after
    )
    payload["t_junction_closable"] = int(t_closed > weld_closed)
    payload["planar_cap_closable"] = int(cap_closed > t_closed)
    payload["closed_after"] = cap_closed
    payload["planar_caps"] = len(cap.planar_caps) if cap is not None else 0
    final = cap or t_junction or weld or orient
    payload["steps"] = "+".join(final.steps)
    errors = [error for error in (orient_error, weld_error, t_error, cap_error) if error]
    payload["refused"] = "; ".join(
        errors + ([final.refused] if final.refused else [])
    )
    payload["closable"] = int(cap_closed > baseline)
    payload["root_cause_class"] = _classify(
        payload, baseline, orient_closed, weld_closed, t_closed, cap_closed
    )
    return payload


def _reports(
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> list[dict[str, Any]]:
    from catpart.brep.shell_closure import _component_reports, _flat_triangles
    from catpart.brep.exact_types import FaceGroup

    group = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )
    flat = _flat_triangles((group,))
    reports = []
    for report in _component_reports(vertices, flat):
        reports.append(
            {
                "closed": report.closed and report.oriented and report.signed_volume > 0.0,
                "boundary": report.boundary_edges,
                "non_manifold": report.non_manifold_edges,
                "oriented": report.oriented,
            }
        )
    return reports


def _classify(
    payload: dict[str, Any],
    baseline: int,
    orient_closed: int,
    weld_closed: int,
    t_closed: int,
    cap_closed: int,
) -> str:
    if payload.get("refused"):
        return "decode-failed"
    if payload.get("baseline_error"):
        return "decode-failed"
    if payload.get("group_triangle_loss", 0) > 0:
        return "decoder-face-group-loss"
    if baseline > 0:
        # Should not happen in this population; keep an honest label.
        return "closed-not-oriented" if orient_closed > baseline else "open-nonplanar"
    if orient_closed > baseline:
        return "closed-not-oriented"
    if weld_closed > baseline:
        return "weldable-crack"
    if t_closed > weld_closed:
        return "t-junction"
    if cap_closed > t_closed:
        return "planar-cap-hole"
    if payload.get("non_manifold_edges", 0) > 0:
        return "non-manifold"
    if (
        payload.get("duplicate_boundary_vertices_exact", 0) > 0
        or payload.get("duplicate_boundary_vertices_tol", 0) > 0
    ):
        return "weldable-crack"  # weldable vertices exist but no full closure
    if payload.get("nonplanar_loops", 0) > 0:
        return "sheet-body-not-solid"
    return "open-nonplanar"


# ---------------------------------------------------------------------------
# Emitter side channel
# ---------------------------------------------------------------------------


def _diag_emitter(path: Path):
    from catpart.brep.exact_types import ExactStepExport
    from catpart.geometry.export import export_mesh_with_faces

    payload: dict[str, Any]
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, triangles, groups = export_mesh_with_faces(data)
        finally:
            data.close()
        payload = diagnose(vertices, triangles, groups)
    except Exception as exc:  # noqa: BLE001 - a decode defect is a diagnosis row
        payload = {
            "root_cause_class": "decode-failed",
            "refused": f"{type(exc).__name__}: {exc}",
        }
    text = json.dumps(payload, sort_keys=True, allow_nan=False)
    export = ExactStepExport(
        step_text="",
        faces=(),
        shell_count=0,
        chord_vol_tol_rel=1e-6,
        refusal="diag:" + text,
        metadata={},
    )
    return export, [], []


# ---------------------------------------------------------------------------
# CSV build
# ---------------------------------------------------------------------------


def _parse_rows(jsonl: Path) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    with jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            refusal = str(row.get("refusal") or "")
            if refusal.startswith("diag:"):
                payload = json.loads(refusal[len("diag:") :])
            else:
                # A runner-level timeout/error never reached the decoder;
                # keep the part in the population as an honest negative.
                payload = {
                    "root_cause_class": "decode-failed",
                    "refused": refusal or "runner-error-without-refusal",
                }
            payload["part_id"] = row["part_id"]
            payload["rel_path"] = row.get("rel_path", "")
            output.append(payload)
    return output


def build_csvs(jsonl: Path, diag_csv: Path, classes_csv: Path) -> None:
    rows = _parse_rows(jsonl)
    if not rows:
        raise SystemExit(f"no diag rows in {jsonl}")
    defaults = {
        column: 0 for column in DIAG_COLUMNS
        if column not in ("source", "part_id", "rel_path", "root_cause_class", "steps", "refused")
    }
    defaults["boundary_length_mm"] = 0.0
    defaults["steps"] = ""
    defaults["refused"] = ""
    for index, row in enumerate(rows):
        row = defaults | row
        rows[index] = row
        absolute = row.get("rel_path", "")
        row["source"] = source_for_path(absolute)
        row["rel_path"] = stable_rel_path(absolute)
    rows.sort(key=lambda row: (row["source"], row["rel_path"]))
    with diag_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(DIAG_COLUMNS)
        for row in rows:
            writer.writerow([row.get(column, "") for column in DIAG_COLUMNS])
    counts = Counter(row["root_cause_class"] for row in rows)
    total = len(rows)
    with classes_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CLASS_COLUMNS)
        for class_name in CLASSES:
            members = [row for row in rows if row["root_cause_class"] == class_name]
            if not members:
                continue
            count = len(members)
            def fraction(key: str) -> str:
                return f"{sum(int(row.get(key, 0)) for row in members) / count:.6f}"
            writer.writerow(
                [
                    class_name,
                    count,
                    sum(1 for row in members if row["source"] == "dev"),
                    sum(1 for row in members if row["source"] == "tr1700"),
                    f"{count / total:.6f}",
                    sum(int(row.get("orientation_closable", 0)) for row in members),
                    fraction("orientation_closable"),
                    sum(int(row.get("weld_closable", 0)) for row in members),
                    fraction("weld_closable"),
                    sum(int(row.get("t_junction_closable", 0)) for row in members),
                    fraction("t_junction_closable"),
                    sum(int(row.get("planar_cap_closable", 0)) for row in members),
                    fraction("planar_cap_closable"),
                    sum(int(row.get("closable", 0)) for row in members),
                    fraction("closable"),
                ]
            )
    # Deterministic status line, used by the evidence note.
    print(f"diag rows: {total}")
    for class_name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        members = [row for row in rows if row["root_cause_class"] == class_name]
        closable = sum(int(row.get("closable", 0)) for row in members)
        print(f"  {class_name}: {count} closable={closable}")


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _selftest() -> int:
    from catpart.brep.exact_types import FaceGroup

    vertices = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (1.0, 0.0, 1.0),
        (1.0, 1.0, 1.0),
        (0.0, 1.0, 1.0),
    ]
    triangles = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (3, 7, 6), (3, 6, 2),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
    ]
    groups = (
        FaceGroup(face_id=0, component_id=0, triangles=tuple(triangles), provenance="record"),
    )
    payload = diagnose(vertices, triangles, groups)
    assert payload["root_cause_class"] == "open-nonplanar" or payload["closed_components_before"] == 1
    assert payload["n_triangles"] == 12
    # Missing top face: a planar-cap hole.
    open_triangles = [
        triangle for triangle in triangles if triangle not in ((4, 5, 6), (4, 6, 7))
    ]
    open_groups = (
        FaceGroup(face_id=0, component_id=0, triangles=tuple(open_triangles), provenance="record"),
    )
    payload = diagnose(vertices, open_triangles, open_groups)
    assert payload["root_cause_class"] == "planar-cap-hole", payload
    assert payload["closable"] == 1
    print("selftest ok")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", choices=("dev", "tr1700", "all"), default="all")
    parser.add_argument("--out-jsonl", type=Path, default=_DEFAULT_JSONL)
    parser.add_argument("--manifest", type=Path, default=_DEFAULT_MANIFEST)
    parser.add_argument("--diag-csv", type=Path, default=_DEV_DIAG)
    parser.add_argument("--classes-csv", type=Path, default=_CLASSES)
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--build-csvs", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.selftest:
        return _selftest()
    if args.build_csvs:
        build_csvs(args.out_jsonl, args.diag_csv, args.classes_csv)
        return 0
    rows = build_population(args.source)
    if args.limit is not None:
        rows = rows[: args.limit]
    write_manifest(rows, args.manifest)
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
