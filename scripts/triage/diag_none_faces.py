#!/usr/bin/env python3
"""What ARE the ``none`` faces, and which class of them is fixable? (dyn-31).

The dyn-27 taxonomy (``docs/evidence/2026-12-07-unfitted-faces-taxonomy.md``)
left 8,305 rejected closed-shell face groups on 254 ``dev`` parts with no
surface family within 1e-3 mm.  They are 97.56% of the rejected area and no
new analytic family can unlock those parts.  This diagnostic takes exactly
those faces and tests the six explanations with data:

``a_over_merged``
    the group is several merged surfaces: connected sub-regions (dihedral
    split) or a RANSAC plane + remainder each fit an analytic family;
``b_sliver``
    the group is below the size/degeneracy floor (few points, thin bbox,
    poor triangles): mesh noise, not surface;
``c_fillet_blend``
    developable, one principal curvature ~0, the other non-zero and NOT
    constant (variable-radius rolling-ball blend signature);
``d_freeform``
    smooth doubly-curved patch, no analytic fit, but a bicubic graph in
    the face's own tangent frame reproduces every vertex;
``e_tessellation``
    mesh defect: degenerate/flipped/inconsistently wound triangles,
    non-manifold edges or duplicated vertices;
``f_fit_failure``
    our own fitters missed it: ``surface_fit``'s plane/cylinder/cone/
    sphere/torus fits succeed under a different deterministic seed, or a
    trimmed robust re-fit leaves <=10% outliers;
``unexplained``
    none of the above.

Every face gets exactly one class (priority in :data:`CLASS_PRIORITY`),
rolled up per part into the class set, and the build derives
"parts that would be unblocked if class X were handled" plus a greedy
order over the classes.

Runtime contract (same corpus discipline as dyn-27):

* ``dev`` split only; any path carrying the held-out v2 markers is refused;
* one JSONL row per diagnosed face plus one per part, flushed per part;
* ``--batch-size`` parts per batch, ``--part-timeout-s`` (SIGALRM) per part,
  ``--resume`` skips already-recorded parts;
* the per-face CSV is a seeded stratified sample (<= 2,000 faces), the
  per-part / classes / greedy CSVs are built from every diagnosed face.

Modes::

    # corpus run (under flock / ulimit in the caller)
    diag_none_faces.py --resume --batch-size 25 --part-timeout-s 120 \
        --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-31/none-faces.jsonl

    # deterministic CSVs from the runtime JSONL
    diag_none_faces.py --build --parts-jsonl RUN.jsonl

    # synthetic geometry/decision self-test (no corpus, no catpart)
    diag_none_faces.py --selftest

Import discipline: module level is stdlib plus the dyn-27 sibling script
(itself stdlib-only at import); the ``catpart`` mesh pipeline and
``surface_fit`` are imported lazily inside the per-part analysis.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import hashlib
import json
import math
import random
import signal
import statistics
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_PER_PART_CSV = DATA / "unfitted-faces-per-part.csv"
DEFAULT_PARTS_CSV = DATA / "exact-step-wave4-dev-parts.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT_JSONL = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "coding-plan"
    / "runs"
    / "dyn-31"
    / "none-faces.jsonl"
)
DEFAULT_DYN27_JSONL = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "coding-plan"
    / "runs"
    / "dyn-27"
    / "unfitted-faces.jsonl"
)

sys.path.insert(0, str(HERE))

import diag_unfitted_faces as taxonomy  # noqa: E402

#: Vertex-to-surface tolerance, the same plan-rule-3 budget as dyn-27.
TOL_MM = 1e-3
#: Structural guard: the held-out v2 split must never be opened.
HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")

#: The class vocabulary, alphabetical so CSV order is stable.
CLASSES = (
    "a_over_merged",
    "b_sliver",
    "c_fillet_blend",
    "d_freeform",
    "e_tessellation",
    "f_fit_failure",
    "unexplained",
)
CLASS_DESCRIPTIONS = {
    "a_over_merged": (
        "two or more sub-regions of the group each fit an analytic surface "
        "within 1e-3 mm (refine_face_groups failed to split)"
    ),
    "b_sliver": (
        "below the size/degeneracy floor: few points, thin bbox or poor "
        "triangle quality (mesh noise, not a surface)"
    ),
    "c_fillet_blend": (
        "developable with one curvature ~0 and the other non-zero and "
        "non-constant: variable-radius blend/fillet signature"
    ),
    "d_freeform": (
        "smooth single-region patch with no analytic fit: a bicubic graph "
        "within 1e-3 mm, or a generic graph fit within 1e-4 of the face "
        "diagonal (free-form B-spline candidate)"
    ),
    "e_tessellation": (
        "mesh defect: degenerate/flipped/inconsistently wound triangles, "
        "non-manifold edges or duplicated vertices"
    ),
    "f_fit_failure": (
        "an existing analytic fit succeeds under a different deterministic "
        "seed, or a trimmed robust re-fit leaves <=10% outliers"
    ),
    "unexplained": "none of the above",
}
#: Applied top to bottom; the first hit wins (exactly one class per face).
CLASS_PRIORITY = (
    "f_fit_failure",  # a refit already succeeded: strongest, most actionable
    "a_over_merged",  # splitting is the next concrete fix
    "e_tessellation",  # a mesh defect invalidates the geometry below it
    "b_sliver",  # too little geometry to say anything else
    "c_fillet_blend",  # a named surface shape
    "d_freeform",  # a generic smooth patch
)

#: Curvature estimation budget per face.
CURVATURE_SAMPLES = 60
CURVATURE_NEIGHBORS = 8
CURVATURE_POOL = 1000
#: Significance floor as a fraction of 1/bbox_diagonal (radius < 20 diag).
CURVATURE_SIGNIFICANCE = 0.05
#: Bicubic graph fit budget and acceptance.
BICUBIC_POINTS = 2000
BICUBIC_TOL_MM = TOL_MM
#: Sub-clustering budget.
SUBCLUSTER_DIHEDRAL_DEG = 20.0
SUBCLUSTER_MAX_REGIONS = 3
SUBCLUSTER_MIN_POINTS = 10
SUBCLUSTER_MIN_AREA_SHARE = 0.05
RANSAC_ITERATIONS = 120
#: Analytic re-fit budget.  Torus is the only expensive family: three seed
#: variants only on near misses, one variant up to 1 mm, skipped beyond.
TORUS_REFIT_MAX_POINTS = 5000
TORUS_REFIT_MAX_RESIDUAL_MM = 1.0
TORUS_REFIT_THREE_SEED_RESIDUAL_MM = 0.1
#: Robust trimmed re-fit budget.
ROBUST_MAX_POINTS = 1500
ROBUST_ROUNDS = 2
ROBUST_MIN_INLIER_SHARE = 0.9
ROBUST_OUTLIER_MAX_MM = 0.1

#: Committed per-face sample.
SAMPLE_LIMIT = 2000
SAMPLE_FLOOR_PER_CLASS = 25
SAMPLE_SEED = 20261207

#: Pre-registered classification thresholds.
SLIVER_MIN_POINTS = 8
SLIVER_AREA_MM2 = 1e-3
SLIVER_THINNESS = 1e-3
SLIVER_QUALITY = 0.02
DEGENERATE_SHARE = 0.05
FLIPPED_SHARE = 0.01
INCONSISTENT_SHARE = 0.05
DUPLICATE_RATIO = 0.5
FILLET_MIN_POINTS = 30
FILLET_DEVELOPABLE = 0.6
FILLET_CURVATURE_RATIO = 0.15
FILLET_KMAX_CV = 0.25
#: A free-form patch is one smooth connected region whose generic graph fit
#: is good relative to its size (the absolute 1e-3 mm is a plan-rule budget,
#: not a mesh-scale one).
SMOOTH_P95_DIHEDRAL_DEG = 30.0
SMOOTH_MAX_DIHEDRAL_DEG = 90.0
FREEFORM_REL_TOL = 1e-4

ANALYTIC_FAMILIES = ("plane", "cylinder", "cone", "sphere", "torus")
#: A seed variant is only evidence for the whole face when it still
#: references (almost) every unique vertex.
SEED_MIN_COVERAGE = 0.99
#: Cheap family set for sub-region classification (cone/torus are the slow
#: fitters and a merged sub-region is overwhelmingly plane/cylinder/sphere).
SUBCLUSTER_FAMILIES = ("plane", "cylinder", "sphere")
#: One cone attempt is allowed for the RANSAC remainder (a merged cone pair).
RANSAC_REMAINDER_FAMILIES = ("plane", "cylinder", "sphere", "cone")
SEED_VARIANTS = ("full", "reversed", "stride2")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def _fmt(value: object, digits: int = 9) -> str:
    """CSV cell: empty for missing/non-finite, else a compact float."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return f"{value:.{digits}g}"
    return str(value)


def _int(value: object) -> int:
    return int(value or 0)


def _median(values: Sequence[float]) -> float:
    return statistics.median(values) if values else 0.0


def _cv(values: Sequence[float]) -> float:
    """Coefficient of variation, 0 for a constant nonzero set."""
    if len(values) < 3:
        return 0.0
    mean = statistics.fmean(values)
    if abs(mean) <= 1e-300:
        return 0.0
    return statistics.pstdev(values) / abs(mean)


def _encode_map(
    mapping: dict[str, float], keys: Sequence[str], *, digits: int = 0
) -> str:
    chunks: list[str] = []
    for key in keys:
        value = mapping.get(key, 0)
        if digits:
            if value:
                chunks.append(f"{key}={value:.{digits}f}")
        elif value:
            chunks.append(f"{key}={int(value)}")
    return ";".join(chunks)


def _decode_map(text: str, *, numeric: type = int) -> dict[str, float]:
    decoded: dict[str, float] = {}
    for chunk in (text or "").split(";"):
        if not chunk:
            continue
        key, _sep, value = chunk.partition("=")
        decoded[key] = numeric(float(value))
    return decoded


def _guard_heldout(paths: Iterable[Path | str]) -> None:
    for path in paths:
        text = str(path).lower()
        if any(marker in text for marker in HELDOUT_V2_MARKERS):
            raise SystemExit(f"refusing held-out v2 path: {path}")


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, header: Sequence[str], rows: Sequence[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


# ---------------------------------------------------------------------------
# Mesh / triangle helpers (indexed triangles plus coordinate soups)
# ---------------------------------------------------------------------------


def indexed_triangles(group: Any) -> list[tuple[int, int, int]]:
    triangles: list[tuple[int, int, int]] = []
    for triangle in group.triangles:
        if len(triangle) != 3:
            continue
        triangles.append((int(triangle[0]), int(triangle[1]), int(triangle[2])))
    return triangles


def coordinates(
    vertices: Sequence[Sequence[float]], triangles: Sequence[tuple[int, int, int]]
) -> list[taxonomy.Triangle3]:
    return [
        (
            (float(vertices[a][0]), float(vertices[a][1]), float(vertices[a][2])),
            (float(vertices[b][0]), float(vertices[b][1]), float(vertices[b][2])),
            (float(vertices[c][0]), float(vertices[c][1]), float(vertices[c][2])),
        )
        for a, b, c in triangles
    ]


def _bbox(points: Sequence[taxonomy.Point]) -> tuple[taxonomy.Point, taxonomy.Point]:
    low = tuple(min(point[i] for point in points) for i in range(3))
    high = tuple(max(point[i] for point in points) for i in range(3))
    return low, high  # type: ignore[return-value]


def _diagonal(points: Sequence[taxonomy.Point]) -> float:
    if not points:
        return 0.0
    low, high = _bbox(points)
    return taxonomy._norm(taxonomy._sub(high, low))


def _triangle_quality(triangle: taxonomy.Triangle3) -> float:
    a, b, c = triangle
    area = taxonomy._triangle_area(triangle)
    squared = (
        taxonomy._dot(taxonomy._sub(b, a), taxonomy._sub(b, a))
        + taxonomy._dot(taxonomy._sub(c, b), taxonomy._sub(c, b))
        + taxonomy._dot(taxonomy._sub(a, c), taxonomy._sub(a, c))
    )
    if squared <= 0.0:
        return 0.0
    return 4.0 * math.sqrt(3.0) * area / squared


def mesh_defects(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[tuple[int, int, int]],
) -> dict[str, float]:
    """Degenerate/flipped/non-manifold statistics on coordinate-welded corners.

    The CATIA facet export is largely non-indexed (one vertex record per
    triangle corner), so an absolute duplicate ratio is not a defect; the
    topology counts below weld corners by coordinate first.
    """
    referenced = [corner for triangle in triangles for corner in triangle]
    unique_indices = sorted(set(referenced))
    coordinate = {
        index: (
            round(vertices[index][0], 9),
            round(vertices[index][1], 9),
            round(vertices[index][2], 9),
        )
        for index in unique_indices
    }
    canonical: dict[int, int] = {}
    first_by_coordinate: dict[tuple[float, float, float], int] = {}
    for index in unique_indices:
        key = coordinate[index]
        canonical[index] = first_by_coordinate.setdefault(key, index)
    duplicate_ratio = (
        len(first_by_coordinate) / len(unique_indices) if unique_indices else 1.0
    )
    degenerate = 0
    qualities: list[float] = []
    normals: list[taxonomy.Point | None] = []
    for a, b, c in triangles:
        triangle = (
            (vertices[a][0], vertices[a][1], vertices[a][2]),
            (vertices[b][0], vertices[b][1], vertices[b][2]),
            (vertices[c][0], vertices[c][1], vertices[c][2]),
        )
        area = taxonomy._triangle_area(triangle)
        normal = taxonomy._triangle_normal(triangle)
        normals.append(normal)
        qualities.append(_triangle_quality(triangle))
        if len({a, b, c}) != 3 or area <= 1e-12 or normal is None:
            degenerate += 1
    edge_uses: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    for index, (a, b, c) in enumerate(triangles):
        welded = (canonical[a], canonical[b], canonical[c])
        for start, end in (
            (welded[0], welded[1]),
            (welded[1], welded[2]),
            (welded[2], welded[0]),
        ):
            key = (start, end) if start < end else (end, start)
            edge_uses.setdefault(key, []).append((index, start, end))
    nonmanifold = 0
    boundary = 0
    flipped = 0
    inconsistent = 0
    paired = 0
    dihedrals: list[float] = []
    for uses in edge_uses.values():
        if len(uses) > 2:
            nonmanifold += 1
        elif len(uses) == 1:
            boundary += 1
        elif len(uses) == 2:
            paired += 1
            (first, a1, b1), (second, a2, b2) = uses
            if (a1, b1) == (a2, b2):
                inconsistent += 1
            n1, n2 = normals[first], normals[second]
            if n1 is None or n2 is None:
                continue
            if taxonomy._dot(n1, n2) < -0.5:
                flipped += 1
            else:
                cosine = max(-1.0, min(1.0, taxonomy._dot(n1, n2)))
                dihedrals.append(math.degrees(math.acos(cosine)))
    ordered = sorted(dihedrals)
    total_edges = len(edge_uses) or 1
    return {
        "duplicate_vertex_ratio": duplicate_ratio,
        "degenerate_triangle_share": degenerate / len(triangles) if triangles else 0.0,
        "nonmanifold_edges": float(nonmanifold),
        "boundary_edge_share": boundary / total_edges,
        "flipped_edge_share": flipped / paired if paired else 0.0,
        "inconsistent_winding_share": inconsistent / paired if paired else 0.0,
        "median_triangle_quality": _median(qualities),
        "mean_dihedral_deg": statistics.fmean(ordered) if ordered else 0.0,
        "max_dihedral_deg": ordered[-1] if ordered else 0.0,
        "p95_dihedral_deg": ordered[int(0.95 * (len(ordered) - 1))] if ordered else 0.0,
    }


def _normal_statistics(triangles: Sequence[taxonomy.Triangle3]) -> dict[str, float]:
    matrix = [[0.0] * 3 for _ in range(3)]
    total = 0.0
    weighted: list[tuple[taxonomy.Point, float]] = []
    for triangle in triangles:
        normal = taxonomy._triangle_normal(triangle)
        if normal is None:
            continue
        weight = taxonomy._triangle_area(triangle)
        if weight <= 0.0:
            continue
        weighted.append((normal, weight))
        total += weight
        for i in range(3):
            for j in range(3):
                matrix[i][j] += weight * normal[i] * normal[j]
    if total <= 0.0 or not weighted:
        return {
            "normal_lambda1": 0.0,
            "normal_lambda2": 0.0,
            "normal_lambda3": 0.0,
            "normal_mean_dev_deg": 0.0,
            "normal_max_dev_deg": 0.0,
        }
    mean = (
        sum(weight * normal[0] for normal, weight in weighted) / total,
        sum(weight * normal[1] for normal, weight in weighted) / total,
        sum(weight * normal[2] for normal, weight in weighted) / total,
    )
    mean = taxonomy._unit(mean) or (0.0, 0.0, 1.0)
    deviations = []
    for normal, _weight in weighted:
        cosine = max(-1.0, min(1.0, taxonomy._dot(normal, mean)))
        deviations.append(math.degrees(math.acos(cosine)))
    values, _vectors = taxonomy._jacobi_eigen3(matrix)
    ordered = sorted((value / total for value in values), reverse=True)
    return {
        "normal_lambda1": ordered[0],
        "normal_lambda2": ordered[1],
        "normal_lambda3": ordered[2],
        "normal_mean_dev_deg": statistics.fmean(deviations),
        "normal_max_dev_deg": max(deviations),
    }


# ---------------------------------------------------------------------------
# Principal curvatures from local quadric fits
# ---------------------------------------------------------------------------


def _grid(points: Sequence[taxonomy.Point], cell: float) -> dict[tuple[int, int, int], list[int]]:
    grid: dict[tuple[int, int, int], list[int]] = {}
    for index, point in enumerate(points):
        key = (
            int(math.floor(point[0] / cell)),
            int(math.floor(point[1] / cell)),
            int(math.floor(point[2] / cell)),
        )
        grid.setdefault(key, []).append(index)
    return grid


def _nearest(
    grid: dict[tuple[int, int, int], list[int]],
    points: Sequence[taxonomy.Point],
    query: taxonomy.Point,
    count: int,
    cell: float,
    *,
    max_ring: int = 6,
) -> list[int]:
    base = (
        int(math.floor(query[0] / cell)),
        int(math.floor(query[1] / cell)),
        int(math.floor(query[2] / cell)),
    )
    found: list[int] = []
    ring = 1
    while ring <= max_ring:
        for dx in range(-ring, ring + 1):
            for dy in range(-ring, ring + 1):
                for dz in range(-ring, ring + 1):
                    if max(abs(dx), abs(dy), abs(dz)) != ring:
                        continue
                    found.extend(grid.get((base[0] + dx, base[1] + dy, base[2] + dz), ()))
        if len(found) >= count:
            break
        ring += 1
    ranked = sorted(
        (index for index in found if taxonomy._norm(taxonomy._sub(points[index], query)) > 1e-12),
        key=lambda index: taxonomy._norm(taxonomy._sub(points[index], query)),
    )
    return ranked[:count]


def _local_frame(
    points: Sequence[taxonomy.Point], neighbors: Sequence[int], center: taxonomy.Point
) -> tuple[taxonomy.Point, taxonomy.Point, taxonomy.Point] | None:
    local = [taxonomy._sub(points[index], center) for index in neighbors]
    matrix = [[0.0] * 3 for _ in range(3)]
    for delta in local:
        for i in range(3):
            for j in range(3):
                matrix[i][j] += delta[i] * delta[j]
    values, vectors = taxonomy._jacobi_eigen3(matrix)
    order = sorted(range(3), key=lambda index: values[index])
    normal = taxonomy._unit(vectors[order[0]])
    direction = taxonomy._unit(vectors[order[2]])
    if normal is None or direction is None:
        return None
    tangent = taxonomy._cross(normal, direction)
    return normal, direction, tangent


def _curvature_at(
    points: Sequence[taxonomy.Point],
    grid: dict[tuple[int, int, int], list[int]],
    query_index: int,
    cell: float,
) -> tuple[float, float] | None:
    query = points[query_index]
    neighbors = _nearest(grid, points, query, CURVATURE_NEIGHBORS, cell)
    if len(neighbors) < 5:
        return None
    frame = _local_frame(points, neighbors, query)
    if frame is None:
        return None
    normal, e1, e2 = frame
    columns: list[list[float]] = [[], [], [], [], [], []]
    targets: list[float] = []
    for index in neighbors:
        delta = taxonomy._sub(points[index], query)
        u = taxonomy._dot(delta, e1)
        v = taxonomy._dot(delta, e2)
        w = taxonomy._dot(delta, normal)
        for column, term in zip(
            columns, (u * u, u * v, v * v, u, v, 1.0)
        ):
            column.append(term)
        targets.append(w)
    solution = taxonomy._least_squares(columns, targets)
    if solution is None:
        return None
    a, b, c, d, e, _f = solution
    denominator = 1.0 + d * d + e * e
    gauss = (4.0 * a * c - b * b) / (denominator * denominator)
    mean = (
        (1.0 + e * e) * 2.0 * a
        - 2.0 * d * e * b
        + (1.0 + d * d) * 2.0 * c
    ) / (2.0 * denominator**1.5)
    disc = max(mean * mean - gauss, 0.0)
    root = math.sqrt(disc)
    return mean + root, mean - root


def curvature_statistics(
    triangles: Sequence[taxonomy.Triangle3], seed: int
) -> dict[str, float | str | bool]:
    points = taxonomy._unique_points(triangles)
    empty: dict[str, float | str | bool] = {
        "curvature_class": "indeterminate",
        "kmax_median": 0.0,
        "kmin_median": 0.0,
        "kmax_cv": 0.0,
        "gauss_median": 0.0,
        "gauss_cv": 0.0,
        "mean_median": 0.0,
        "mean_cv": 0.0,
        "developable_frac": 0.0,
        "doubly_curved_frac": 0.0,
        "constant_gauss": False,
        "constant_mean": False,
    }
    if len(points) < 6:
        return empty
    diagonal = _diagonal(points)
    if diagonal <= 0.0:
        return empty
    pool = points
    if len(pool) > CURVATURE_POOL:
        stride = math.ceil(len(pool) / CURVATURE_POOL)
        pool = pool[::stride]
    edges = []
    for triangle in triangles[:200]:
        a, b, c = triangle
        edges.extend(
            (taxonomy._norm(taxonomy._sub(b, a)), taxonomy._norm(taxonomy._sub(c, b)), taxonomy._norm(taxonomy._sub(a, c)))
        )
    positive = sorted(edge for edge in edges if edge > 0.0)
    cell = _median(positive) if positive else diagonal / 10.0
    if cell <= 0.0:
        return empty
    grid = _grid(pool, cell)
    pool_index = {point: index for index, point in enumerate(pool)}
    rng = random.Random(seed)
    sample = rng.sample(range(len(points)), min(CURVATURE_SAMPLES, len(points)))
    values: list[tuple[float, float]] = []
    for index in sample:
        point = points[index]
        if point not in pool_index:
            continue
        pair = _curvature_at(pool, grid, pool_index[point], cell)
        if pair is not None and all(math.isfinite(value) for value in pair):
            values.append(pair)
    if len(values) < 3:
        return empty
    floor = CURVATURE_SIGNIFICANCE / diagonal
    significant = [pair for pair in values if max(abs(pair[0]), abs(pair[1])) > floor]
    if len(significant) < 3:
        empty["curvature_class"] = "flat"
        return empty
    ratios = [min(abs(k1), abs(k2)) / max(abs(k1), abs(k2)) for k1, k2 in significant]
    kmax = [max(abs(k1), abs(k2)) for k1, k2 in significant]
    kmin = [min(abs(k1), abs(k2)) for k1, k2 in significant]
    gauss = [k1 * k2 for k1, k2 in significant]
    mean = [(k1 + k2) / 2.0 for k1, k2 in significant]
    developable = sum(1 for ratio in ratios if ratio < 0.15) / len(ratios)
    doubly = sum(1 for ratio in ratios if ratio > 0.5) / len(ratios)
    kmin_median = _median(kmin)
    kmax_median = _median(kmax)
    if developable >= 0.6:
        curvature_class = "ruled" if kmin_median <= 0.1 * max(kmax_median, 1e-300) else "developable"
    elif doubly >= 0.6:
        curvature_class = "doubly_curved"
    else:
        curvature_class = "mixed"
    gauss_median = _median([abs(value) for value in gauss])
    mean_median = _median([abs(value) for value in mean])
    gauss_cv = _cv(gauss) if gauss_median > floor * floor else 0.0
    mean_cv = _cv(mean) if mean_median > floor else 0.0
    return {
        "curvature_class": curvature_class,
        "kmax_median": kmax_median,
        "kmin_median": kmin_median,
        "kmax_cv": _cv(kmax),
        "gauss_median": _median(gauss),
        "gauss_cv": gauss_cv,
        "mean_median": _median(mean),
        "mean_cv": mean_cv,
        "developable_frac": developable,
        "doubly_curved_frac": doubly,
        "constant_gauss": curvature_class == "doubly_curved" and gauss_cv < 0.25,
        "constant_mean": curvature_class == "doubly_curved" and mean_cv < 0.25,
    }


# ---------------------------------------------------------------------------
# Bicubic graph fit in the face's own tangent frame
# ---------------------------------------------------------------------------


def bicubic_fit(triangles: Sequence[taxonomy.Triangle3]) -> dict[str, float | bool]:
    points = taxonomy._unique_points(triangles)
    result: dict[str, float | bool | None] = {
        "bicubic_max_mm": None,
        "bicubic_rms_mm": None,
        "bicubic_ok": False,
    }
    # 16 coefficients need an over-determined system to mean anything.
    if len(points) < 2 * 16:
        return result
    if len(points) > BICUBIC_POINTS:
        stride = math.ceil(len(points) / BICUBIC_POINTS)
        points = points[::stride]
    center = taxonomy._centroid(points)
    covariance = taxonomy._point_covariance(points)
    values, vectors = taxonomy._jacobi_eigen3(covariance)
    order = sorted(range(3), key=lambda index: values[index])
    normal = taxonomy._unit(vectors[order[0]]) or (0.0, 0.0, 1.0)
    east = taxonomy._unit(vectors[order[2]]) or (1.0, 0.0, 0.0)
    north = taxonomy._cross(normal, east)
    local = [
        (
            taxonomy._dot(taxonomy._sub(point, center), east),
            taxonomy._dot(taxonomy._sub(point, center), north),
            taxonomy._dot(taxonomy._sub(point, center), normal),
        )
        for point in points
    ]
    su = max((abs(u) for u, _v, _w in local), default=0.0) or 1.0
    sv = max((abs(v) for _u, v, _w in local), default=0.0) or 1.0
    columns: list[list[float]] = [[] for _ in range(16)]
    targets: list[float] = []
    for u, v, w in local:
        u /= su
        v /= sv
        for i in range(4):
            for j in range(4):
                columns[i * 4 + j].append((u**i) * (v**j))
        targets.append(w)
    coefficients = taxonomy._least_squares(columns, targets)
    if coefficients is None:
        return result
    residuals = []
    for row, w in enumerate(targets):
        predicted = sum(coefficients[index] * columns[index][row] for index in range(16))
        residuals.append(w - predicted)
    maximum = max(abs(value) for value in residuals)
    rms = math.sqrt(sum(value * value for value in residuals) / len(residuals))
    return {
        "bicubic_max_mm": maximum,
        "bicubic_rms_mm": rms,
        "bicubic_ok": maximum <= BICUBIC_TOL_MM,
    }


# ---------------------------------------------------------------------------
# Sub-clustering: over-merged face groups
# ---------------------------------------------------------------------------


def _region_grow(
    soup: Sequence[taxonomy.Triangle3],
    triangles: Sequence[tuple[int, int, int]],
    threshold_deg: float,
) -> list[list[int]]:
    count = len(triangles)
    parents = list(range(count))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(first: int, second: int) -> None:
        a, b = find(first), find(second)
        if a != b:
            parents[b] = a

    normals = [taxonomy._triangle_normal(triangle) for triangle in soup]
    cosine = math.cos(math.radians(threshold_deg))
    edges: dict[tuple[int, int], list[int]] = {}
    for index, (a, b, c) in enumerate(triangles):
        for start, end in ((a, b), (b, c), (c, a)):
            key = (start, end) if start < end else (end, start)
            edges.setdefault(key, []).append(index)
    for uses in edges.values():
        if len(uses) != 2:
            continue
        first, second = uses
        n1, n2 = normals[first], normals[second]
        if n1 is not None and n2 is not None and taxonomy._dot(n1, n2) >= cosine:
            union(first, second)
    groups: dict[int, list[int]] = {}
    for index in range(count):
        groups.setdefault(find(index), []).append(index)
    return sorted(groups.values(), key=lambda group: (-len(group), group[0]))


def _fit_families(
    triangles: Sequence[taxonomy.Triangle3], families: Sequence[str]
) -> tuple[str, float]:
    if len(triangles) > 2000:
        stride = math.ceil(len(triangles) / 2000)
        triangles = list(triangles)[::stride]
    points = taxonomy._unique_points(triangles)
    best_family = "none"
    best_max = float("inf")
    for family in families:
        if family != "plane" and len(points) < taxonomy.MIN_POINTS:
            continue
        result = taxonomy.FITTERS[family](points, triangles)
        if result["max"] <= TOL_MM:
            return family, result["max"]
        if result["max"] < best_max:
            best_max = result["max"]
    return best_family, best_max


def _plane_ransac(
    points: Sequence[taxonomy.Point], seed: int
) -> tuple[set[int], taxonomy.Point, taxonomy.Point] | None:
    """Best plane through a deterministic 3-point RANSAC, if it splits."""
    if len(points) < 12:
        return None
    sample_pool = points
    if len(points) > 1000:
        stride = math.ceil(len(points) / 1000)
        sample_pool = points[::stride]
    rng = random.Random(seed)
    best: tuple[int, taxonomy.Point, taxonomy.Point] | None = None
    for _ in range(RANSAC_ITERATIONS):
        sample = rng.sample(range(len(sample_pool)), 3)
        a, b, c = (sample_pool[index] for index in sample)
        normal = taxonomy._unit(taxonomy._cross(taxonomy._sub(b, a), taxonomy._sub(c, a)))
        if normal is None:
            continue
        count = sum(
            1
            for point in sample_pool
            if abs(taxonomy._dot(taxonomy._sub(point, a), normal)) <= TOL_MM
        )
        if best is None or count > best[0]:
            best = (count, a, normal)
    if best is None:
        return None
    _count, anchor, normal = best
    inliers = {
        index
        for index, point in enumerate(points)
        if abs(taxonomy._dot(taxonomy._sub(point, anchor), normal)) <= TOL_MM
    }
    if not (0.1 * len(points) <= len(inliers) <= 0.9 * len(points)):
        return None
    return inliers, anchor, normal


def subcluster_analysis(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[tuple[int, int, int]],
    area_mm2: float,
    seed: int,
) -> dict[str, Any]:
    soup = coordinates(vertices, triangles)
    regions = _region_grow(soup, triangles, SUBCLUSTER_DIHEDRAL_DEG)
    region_rows: list[dict[str, Any]] = []
    families: list[str] = []
    for region in regions:
        if len(region_rows) >= SUBCLUSTER_MAX_REGIONS:
            break
        region_soup = [soup[index] for index in region]
        points = taxonomy._unique_points(region_soup)
        region_area = sum(taxonomy._triangle_area(triangle) for triangle in region_soup)
        if len(points) < SUBCLUSTER_MIN_POINTS:
            continue
        if area_mm2 > 0.0 and region_area < SUBCLUSTER_MIN_AREA_SHARE * area_mm2:
            continue
        family, residual = _fit_families(region_soup, SUBCLUSTER_FAMILIES)
        region_rows.append(
            {"n_triangles": len(region), "n_points": len(points), "family": family, "max_mm": residual}
        )
        if family != "none":
            families.append(family)
    over_merged = sum(1 for row in region_rows if row["family"] != "none") >= 2
    detail = ""
    if not over_merged and len(regions) == 1 and len(triangles) >= 12:
        points = taxonomy._unique_points(soup)
        point_index = {point: index for index, point in enumerate(points)}
        split = _plane_ransac(points, seed)
        if split is not None:
            inliers, _anchor, _normal = split
            remainder_triangles = [
                triangle
                for triangle in soup
                if sum(1 for point in triangle if point_index[point] not in inliers) >= 2
            ]
            remainder_points = taxonomy._unique_points(remainder_triangles)
            if (
                len(remainder_points) >= SUBCLUSTER_MIN_POINTS
                and len(remainder_triangles) >= 3
            ):
                family, _residual = _fit_families(remainder_triangles, RANSAC_REMAINDER_FAMILIES)
                if family != "none":
                    over_merged = True
                    families.append(family)
                    detail = f"ransac-plane+{family}"
    return {
        "n_subregions": len(regions),
        "n_analytic_subregions": len(families),
        "subcluster_families": ";".join(families),
        "over_merged": over_merged,
        "subcluster_detail": detail,
    }


# ---------------------------------------------------------------------------
# Analytic re-fits through surface_fit (read-only) and residual evaluation
# ---------------------------------------------------------------------------


def _seed_variant(group: Any, name: str) -> tuple[Any, float]:
    """One deterministic seed variant plus its unique-vertex coverage."""
    triangles = tuple(group.triangles)
    if name == "full":
        return group, 1.0
    if name == "reversed":
        return dataclasses.replace(group, triangles=triangles[::-1]), 1.0
    stride = max(1, len(triangles) // 2)
    subset = triangles[::stride] if len(triangles) >= 8 else triangles[1::2]
    original = {int(corner) for triangle in triangles for corner in triangle}
    kept = {int(corner) for triangle in subset for corner in triangle}
    coverage = len(kept) / len(original) if original else 1.0
    return dataclasses.replace(group, triangles=subset), coverage


def _surface_fitters() -> dict[str, Any]:
    from catpart.brep import surface_fit

    return {
        "plane": surface_fit.fit_plane_group,
        "cylinder": surface_fit.fit_cylinder_group,
        "cone": surface_fit.fit_cone_group,
        "sphere": surface_fit.fit_sphere_group,
        "torus": surface_fit.fit_torus_group,
    }


def _surface_residuals(surface: Any, points: Sequence[taxonomy.Point]) -> list[float]:
    params = surface.params
    entity = surface.entity
    if entity == "PLANE":
        origin = params["origin"]
        normal = params["normal"]
        return [abs(taxonomy._dot(taxonomy._sub(point, origin), normal)) for point in points]
    if entity == "CYLINDRICAL_SURFACE":
        origin = params["origin"]
        axis = params["axis"]
        radius = params["radius"]
        residuals = []
        for point in points:
            delta = taxonomy._sub(point, origin)
            height = taxonomy._dot(delta, axis)
            radial = taxonomy._norm(taxonomy._sub(delta, taxonomy._scale(axis, height)))
            residuals.append(abs(radial - radius))
        return residuals
    if entity == "CONICAL_SURFACE":
        origin = params["origin"]
        axis = params["axis"]
        radius = params["radius"]
        semi = params["semi_angle"]
        cosine = math.cos(semi)
        residuals = []
        for point in points:
            delta = taxonomy._sub(point, origin)
            height = taxonomy._dot(delta, axis)
            radial = taxonomy._norm(taxonomy._sub(delta, taxonomy._scale(axis, height)))
            residuals.append(abs(radial - (radius + height * math.tan(semi))) * cosine)
        return residuals
    if entity == "SPHERICAL_SURFACE":
        center = params["center"]
        radius = params["radius"]
        return [abs(taxonomy._norm(taxonomy._sub(point, center)) - radius) for point in points]
    if entity == "TOROIDAL_SURFACE":
        origin = params["origin"]
        axis = params["axis"]
        major = params["major_radius"]
        minor = params["minor_radius"]
        residuals = []
        for point in points:
            delta = taxonomy._sub(point, origin)
            height = taxonomy._dot(delta, axis)
            radial = taxonomy._norm(taxonomy._sub(delta, taxonomy._scale(axis, height)))
            residuals.append(abs(math.sqrt((radial - major) ** 2 + height**2) - minor))
        return residuals
    return [float("inf")] * len(points)


def _subset_group(group: Any, vertex_to_point: dict[int, int], inliers: set[int]) -> Any | None:
    kept = [
        triangle
        for triangle in group.triangles
        if all(vertex_to_point.get(int(triangle[i])) in inliers for i in range(3))
    ]
    if len(kept) < 3:
        return None
    return dataclasses.replace(group, triangles=tuple(kept))


def _robust_refit(
    vertices: Sequence[Sequence[float]],
    group: Any,
    family: str,
    fitter: Any,
    points: Sequence[taxonomy.Point],
    vertex_to_point: dict[int, int],
) -> dict[str, Any] | None:
    if len(points) > ROBUST_MAX_POINTS or len(points) < taxonomy.MIN_POINTS:
        return None
    inliers = set(range(len(points)))
    best_surface = None
    bootstrapped = False
    for _round in range(ROBUST_ROUNDS + 1):
        subset = _subset_group(group, vertex_to_point, inliers)
        surface = fitter(vertices, subset) if subset is not None else None
        if surface is None:
            if not bootstrapped and len(points) > taxonomy.MIN_POINTS:
                bootstrapped = True
                inliers = {index for index in range(len(points)) if index % 10 != 0}
                continue
            break
        best_surface = surface
        residuals = _surface_residuals(surface, points)
        ordered = sorted(residuals[index] for index in inliers)
        median = ordered[len(ordered) // 2]
        threshold = max(TOL_MM, 3.0 * median)
        updated = {index for index in range(len(points)) if residuals[index] <= threshold}
        if len(updated) == len(inliers) or len(updated) < max(taxonomy.MIN_POINTS, len(points) // 2):
            break
        inliers = updated
    if best_surface is None:
        return None
    residuals = _surface_residuals(best_surface, points)
    outliers = [residuals[index] for index in range(len(points)) if index not in inliers]
    return {
        "family": family,
        "inlier_share": len(inliers) / len(points),
        "inlier_max_mm": max(residuals[index] for index in inliers),
        "outlier_max_mm": max(outliers) if outliers else 0.0,
    }


def analytic_refits(
    vertices: Sequence[Sequence[float]],
    group: Any,
    points: Sequence[taxonomy.Point],
    dyn27_fits: dict[str, float],
) -> dict[str, Any]:
    """Three deterministic seed variants per family through surface_fit."""
    fitters = _surface_fitters()
    result: dict[str, Any] = {
        "refit_families": {},
        "refit_best_family": "",
        "refit_best_max_mm": None,
        "refit_seeds": 0,
        "refit_variant": "",
        "refit_coverage": None,
        "refit_skipped": "",
    }
    for family in ANALYTIC_FAMILIES:
        fitter = fitters[family]
        variants = SEED_VARIANTS
        skipped = ""
        if family == "torus":
            torus_residual = dyn27_fits.get("torus", float("inf"))
            if len(points) > TORUS_REFIT_MAX_POINTS:
                variants = ()
                skipped = "torus:points-budget"
            elif torus_residual > TORUS_REFIT_MAX_RESIDUAL_MM:
                variants = ()
                skipped = "torus:residual-budget"
            elif torus_residual > TORUS_REFIT_THREE_SEED_RESIDUAL_MM:
                variants = ("full",)
        if not variants:
            if skipped:
                result["refit_skipped"] = (
                    f"{result['refit_skipped']};{skipped}" if result["refit_skipped"] else skipped
                )
            continue
        best_family_max = float("inf")
        for name in variants:
            variant, coverage = _seed_variant(group, name)
            if coverage < SEED_MIN_COVERAGE:
                skip = f"{family}:{name}-coverage"
                result["refit_skipped"] = (
                    f"{result['refit_skipped']};{skip}" if result["refit_skipped"] else skip
                )
                continue
            result["refit_seeds"] += 1
            try:
                surface = fitter(vertices, variant)
            except Exception:  # noqa: BLE001 - a fitter crash is just no fit
                surface = None
            if surface is None:
                continue
            if surface.max_mm < best_family_max:
                best_family_max = surface.max_mm
            result["refit_families"][family] = min(
                result["refit_families"].get(family, float("inf")), surface.max_mm
            )
            if surface.max_mm <= TOL_MM:
                result["refit_best_family"] = family
                result["refit_best_max_mm"] = surface.max_mm
                result["refit_variant"] = name
                result["refit_coverage"] = coverage
                break
    return result


# ---------------------------------------------------------------------------
# Per-face classification
# ---------------------------------------------------------------------------


def classify_diagnostic(row: dict[str, Any]) -> tuple[str, str]:
    """Assign exactly one (a)-(f)/unexplained class from the evidence row."""
    already_fitted = row.get("fitted_now") or ""
    if not already_fitted and row.get("refit_best_family"):
        return "f_fit_failure", (
            f"refit:{row['refit_best_family']}@max={row['refit_best_max_mm']:.3g}mm"
        )
    if row.get("over_merged"):
        return "a_over_merged", f"subclusters:{row.get('subcluster_families') or 'none'}"
    defects = row.get("defects") or {}
    if (
        defects.get("degenerate_triangle_share", 0.0) > DEGENERATE_SHARE
        or defects.get("nonmanifold_edges", 0.0) > 0
        or defects.get("flipped_edge_share", 0.0) > FLIPPED_SHARE
        or defects.get("inconsistent_winding_share", 0.0) > INCONSISTENT_SHARE
    ):
        return "e_tessellation", (
            "mesh-defect:"
            f"degenerate={defects.get('degenerate_triangle_share', 0.0):.3f},"
            f"nonmanifold={int(defects.get('nonmanifold_edges', 0.0))},"
            f"flipped={defects.get('flipped_edge_share', 0.0):.3f},"
            f"winding={defects.get('inconsistent_winding_share', 0.0):.3f}"
        )
    if row.get("sliver"):
        return "b_sliver", f"sliver:{row.get('sliver_reason')}"
    if (
        row.get("curvature_class") in ("developable", "ruled")
        and row.get("developable_frac", 0.0) >= FILLET_DEVELOPABLE
        and row.get("kmin_median", 0.0)
        <= FILLET_CURVATURE_RATIO * max(row.get("kmax_median", 0.0), 1e-300)
        and (
            row.get("kmax_cv", 0.0) >= FILLET_KMAX_CV
            or (row.get("constant_mean") and not row.get("constant_gauss"))
        )
        and row.get("n_points", 0) >= FILLET_MIN_POINTS
    ):
        return "c_fillet_blend", (
            f"developable-kmax_cv={row.get('kmax_cv', 0.0):.3f},"
            f"constant_mean={int(bool(row.get('constant_mean')))}"
        )
    if row.get("bicubic_ok"):
        return "d_freeform", f"bicubic-max={row.get('bicubic_max_mm', 0.0):.3g}mm"
    defects = row.get("defects") or {}
    smooth_patch = (
        row.get("n_subregions", 0) == 1
        and row.get("n_points", 0) >= 16
        and defects.get("p95_dihedral_deg", 180.0) <= SMOOTH_P95_DIHEDRAL_DEG
        and defects.get("max_dihedral_deg", 180.0) <= SMOOTH_MAX_DIHEDRAL_DEG
    )
    closest = row.get("dyn27_closest_max_mm")
    freeform_ok = (
        row.get("dyn27_closest_family") in ("bspline", "revolution")
        and _finite(closest)
        and closest <= max(TOL_MM, FREEFORM_REL_TOL * row.get("bbox_diag_mm", 0.0))
    )
    if smooth_patch and freeform_ok:
        return "d_freeform", (
            f"smooth-patch:{row.get('dyn27_closest_family')}@{closest:.3g}mm"
        )
    robust = row.get("robust") or {}
    if (
        not already_fitted
        and robust.get("inlier_share", 0.0) >= ROBUST_MIN_INLIER_SHARE
        and robust.get("outlier_max_mm", float("inf")) <= ROBUST_OUTLIER_MAX_MM
    ):
        return "f_fit_failure", (
            f"robust:{robust.get('family')}:inliers={robust.get('inlier_share', 0.0):.3f},"
            f"outlier_max={robust.get('outlier_max_mm', 0.0):.3g}mm"
        )
    if already_fitted:
        return "unexplained", f"already-fitted:{already_fitted}"
    return "unexplained", "no-evidence"


def face_diagnostics(
    vertices: Sequence[Sequence[float]],
    group: Any,
    *,
    part_area_mm2: float,
    dyn27_face: dict[str, Any],
    group_source: str,
    seed: int,
    fitted_now: str = "",
    use_surface_fit: bool = True,
) -> dict[str, Any]:
    triangles = indexed_triangles(group)
    soup = coordinates(vertices, triangles)
    points = taxonomy._unique_points(soup)
    area = sum(taxonomy._triangle_area(triangle) for triangle in soup)
    defects = mesh_defects(vertices, triangles)
    low, high = _bbox(points) if points else ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    extents = sorted(high[i] - low[i] for i in range(3))
    diagonal = taxonomy._norm(taxonomy._sub(high, low))
    thinness = extents[0] / extents[2] if extents[2] > 0.0 else 0.0
    sliver_reasons: list[str] = []
    if len(points) < SLIVER_MIN_POINTS:
        sliver_reasons.append("few-points")
    if area < SLIVER_AREA_MM2:
        sliver_reasons.append("small-area")
    if thinness < SLIVER_THINNESS:
        sliver_reasons.append("thin-bbox")
    if defects["median_triangle_quality"] < SLIVER_QUALITY:
        sliver_reasons.append("poor-triangles")
    row: dict[str, Any] = {
        "kind": "face",
        "sha256": dyn27_face["sha256"],
        "face_id": dyn27_face["face_id"],
        "component_id": dyn27_face["component_id"],
        "provenance": dyn27_face.get("provenance", ""),
        "group_source": group_source,
        "fitted_now": fitted_now,
        "n_points": len(points),
        "n_triangles": len(triangles),
        "area_mm2": area,
        "part_area_mm2": part_area_mm2,
        "area_share": area / part_area_mm2 if part_area_mm2 > 0.0 else 0.0,
        "bbox_diag_mm": diagonal,
        "thinness": thinness,
        "median_triangle_quality": defects["median_triangle_quality"],
        "defects": {
            key: defects[key]
            for key in (
                "duplicate_vertex_ratio",
                "degenerate_triangle_share",
                "nonmanifold_edges",
                "boundary_edge_share",
                "flipped_edge_share",
                "inconsistent_winding_share",
                "mean_dihedral_deg",
                "max_dihedral_deg",
                "p95_dihedral_deg",
            )
        },
        "sliver": bool(sliver_reasons),
        "sliver_reason": "+".join(sliver_reasons),
        "dyn27_closest_family": dyn27_face.get("closest_family", ""),
        "dyn27_closest_max_mm": dyn27_face.get("closest_max_mm"),
        "dyn27_fits": {
            family: (dyn27_face.get("fits", {}).get(family) or {}).get("max", float("inf"))
            for family in ANALYTIC_FAMILIES
        },
    }
    row.update(_normal_statistics(soup))
    row.update(curvature_statistics(soup, seed))
    row.update(bicubic_fit(soup))
    row.update(subcluster_analysis(vertices, triangles, area, seed))
    row.update(
        analytic_refits(vertices, group, points, row["dyn27_fits"])
        if use_surface_fit
        else {
            "refit_families": {},
            "refit_best_family": "",
            "refit_best_max_mm": None,
            "refit_seeds": 0,
            "refit_variant": "",
            "refit_coverage": None,
            "refit_skipped": "disabled",
        }
    )
    row["robust"] = None
    if use_surface_fit and len(points) >= taxonomy.MIN_POINTS:
        closest = min(ANALYTIC_FAMILIES, key=lambda family: row["dyn27_fits"].get(family, float("inf")))
        torus_ok = closest != "torus" or row["dyn27_fits"].get("torus", float("inf")) <= TORUS_REFIT_THREE_SEED_RESIDUAL_MM
        if _finite(row["dyn27_fits"].get(closest)) and torus_ok:
            fitters = _surface_fitters()
            point_index = {point: index for index, point in enumerate(points)}
            vertex_to_point: dict[int, int] = {}
            for triangle in triangles:
                for corner in triangle:
                    vertex_to_point[corner] = point_index[
                        (
                            float(vertices[corner][0]),
                            float(vertices[corner][1]),
                            float(vertices[corner][2]),
                        )
                    ]
            row["robust"] = _robust_refit(
                vertices, group, closest, fitters[closest], points, vertex_to_point
            )
    row["face_class"], row["class_reason"] = classify_diagnostic(row)
    return row


# ---------------------------------------------------------------------------
# Per-part analysis
# ---------------------------------------------------------------------------


def analyse_part(
    path: Path,
    part_row: dict[str, str],
    none_faces: Sequence[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from catpart.brep.surface_fit import refine_face_groups
    from catpart.geometry.export import export_mesh_with_faces

    part: dict[str, Any] = {
        "kind": "part",
        "sha256": part_row["sha256"],
        "ceiling_class": part_row.get("ceiling_class", ""),
        "wave4_cause": part_row.get("wave4_cause", ""),
        "local_path": part_row.get("local_path", ""),
        "status": "analyzed",
        "detail": "",
        "n_none_faces": len(none_faces),
        "n_diagnosed": 0,
        "n_missing": 0,
        "class_counts": {},
        "class_area_mm2": {},
        "other_families": [
            family
            for family in (part_row.get("families", "").split(";"))
            if family and family != "none"
        ],
        "part_area_mm2": 0.0,
        "elapsed_s": 0.0,
    }
    rows: list[dict[str, Any]] = []
    started = time.monotonic()
    handle = open(path, "rb")
    try:
        import mmap

        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
        finally:
            data.close()
    finally:
        handle.close()
    refined, fitted = refine_face_groups(vertices, groups)
    keymap = {(group.face_id, group.component_id): group for group in refined}
    rawmap = {(group.face_id, group.component_id): group for group in groups}
    part_area = 0.0
    for group in refined:
        for triangle in coordinates(vertices, indexed_triangles(group)):
            part_area += taxonomy._triangle_area(triangle)
    part["part_area_mm2"] = part_area
    for order, dyn27_face in enumerate(none_faces):
        key = (dyn27_face["face_id"], dyn27_face["component_id"])
        group = keymap.get(key)
        source = "refined"
        if group is None:
            group = rawmap.get(key)
            source = "raw"
        if group is None:
            part["n_missing"] += 1
            continue
        stable = int.from_bytes(
            hashlib.sha256(f"{key}".encode()).digest()[:4], "big"
        )
        seed = (SAMPLE_SEED + order * 1000003 + stable) & 0x7FFFFFFF
        surface = fitted.get(key)
        row = face_diagnostics(
            vertices,
            group,
            part_area_mm2=part_area,
            dyn27_face=dyn27_face,
            group_source=source,
            seed=seed,
            fitted_now=surface.entity if surface is not None else "",
        )
        counts = part["class_counts"]
        counts[row["face_class"]] = counts.get(row["face_class"], 0) + 1
        areas = part["class_area_mm2"]
        areas[row["face_class"]] = areas.get(row["face_class"], 0.0) + row["area_mm2"]
        part["n_diagnosed"] += 1
        rows.append(row)
    part["elapsed_s"] = round(time.monotonic() - started, 3)
    return part, rows


# ---------------------------------------------------------------------------
# The corpus run
# ---------------------------------------------------------------------------


class _Timeout(Exception):
    pass


def _alarm_handler(signum: int, frame: Any) -> None:  # noqa: ARG001
    raise _Timeout()


@contextmanager
def _wall_clock_cap(seconds: float | None) -> Iterator[None]:
    if not seconds:
        yield
        return
    previous = signal.signal(signal.SIGALRM, _alarm_handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous)


def load_population(
    per_part_csv: Path, parts_csv: Path
) -> tuple[list[dict[str, str]], dict[str, str]]:
    """The 254 none-face parts, joined to their corpus path by sha256."""
    rows = [
        row
        for row in _read_csv(per_part_csv)
        if _int(row.get("none_faces")) > 0
    ]
    paths = {row["sha256"]: row["local_path"] for row in _read_csv(parts_csv)}
    for row in rows:
        row["local_path"] = paths.get(row["sha256"], "")
        if not row["local_path"]:
            raise SystemExit(f"no corpus path for part {row['sha256']}")
    return rows, paths


def load_none_faces(dyn27_jsonl: Path) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in _read_jsonl(dyn27_jsonl):
        if row.get("kind") == "face" and row.get("best_family") == "none":
            grouped.setdefault(row["sha256"], []).append(row)
    for faces in grouped.values():
        faces.sort(key=lambda face: (face["face_id"], face["component_id"]))
    return grouped


def _recorded_parts(path: Path) -> dict[str, str]:
    recorded: dict[str, str] = {}
    for row in _read_jsonl(path):
        if row.get("kind") == "part" and row.get("sha256"):
            recorded[row["sha256"]] = row.get("status", "")
    return recorded


def run(
    *,
    per_part_csv: Path,
    parts_csv: Path,
    dyn27_jsonl: Path,
    corpus_root: Path,
    out_jsonl: Path,
    batch_size: int = 25,
    part_timeout_s: float | None = 120.0,
    resume: bool = False,
    retry_timeouts: bool = False,
    retry_from: Path | None = None,
    limit: int = 0,
    max_parts: int = 0,
) -> int:
    _guard_heldout([per_part_csv, parts_csv, dyn27_jsonl, corpus_root, out_jsonl])
    population, _paths = load_population(per_part_csv, parts_csv)
    none_faces = load_none_faces(dyn27_jsonl)
    if limit:
        population = population[:limit]
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    done = _recorded_parts(out_jsonl) if resume else {}
    if retry_timeouts:
        source = retry_from or out_jsonl
        timed_out = {
            sha for sha, status in _recorded_parts(source).items() if status == "timeout"
        }
        pending = [row for row in population if row["sha256"] in timed_out]
    else:
        pending = [
            row
            for row in population
            if row["sha256"] not in done
            or (retry_timeouts and done.get(row["sha256"]) == "timeout")
        ]
    if max_parts:
        pending = pending[:max_parts]
    print(
        f"diag: {len(population)} none-face parts, {len(pending)} pending",
        file=sys.stderr,
    )
    statuses: dict[str, int] = {}
    started_run = time.monotonic()
    with out_jsonl.open("a", encoding="utf-8") as sink:
        for batch_start in range(0, len(pending), batch_size):
            batch = pending[batch_start : batch_start + batch_size]
            batch_number = batch_start // batch_size + 1
            for offset, part_row in enumerate(batch, start=1):
                path = corpus_root / part_row["local_path"]
                began = time.monotonic()
                try:
                    with _wall_clock_cap(part_timeout_s):
                        part, faces = analyse_part(
                            path, part_row, none_faces.get(part_row["sha256"], [])
                        )
                except _Timeout:
                    part = {
                        "kind": "part",
                        "sha256": part_row["sha256"],
                        "ceiling_class": part_row.get("ceiling_class", ""),
                        "wave4_cause": part_row.get("wave4_cause", ""),
                        "local_path": part_row["local_path"],
                        "status": "timeout",
                        "detail": f"exceeded {part_timeout_s:g}s",
                        "n_none_faces": len(none_faces.get(part_row["sha256"], [])),
                        "n_diagnosed": 0,
                        "n_missing": 0,
                        "class_counts": {},
                        "class_area_mm2": {},
                        "other_families": [],
                        "part_area_mm2": 0.0,
                    }
                    faces = []
                except Exception as exc:  # noqa: BLE001 - a part defect is a row
                    part = {
                        "kind": "part",
                        "sha256": part_row["sha256"],
                        "ceiling_class": part_row.get("ceiling_class", ""),
                        "wave4_cause": part_row.get("wave4_cause", ""),
                        "local_path": part_row["local_path"],
                        "status": f"error: {type(exc).__name__}",
                        "detail": str(exc),
                        "n_none_faces": len(none_faces.get(part_row["sha256"], [])),
                        "n_diagnosed": 0,
                        "n_missing": 0,
                        "class_counts": {},
                        "class_area_mm2": {},
                        "other_families": [],
                        "part_area_mm2": 0.0,
                    }
                    faces = []
                part.setdefault("elapsed_s", round(time.monotonic() - began, 3))
                for face in faces:
                    sink.write(json.dumps(face, sort_keys=True) + "\n")
                sink.write(json.dumps(part, sort_keys=True) + "\n")
                sink.flush()
                statuses[part["status"]] = statuses.get(part["status"], 0) + 1
                if offset == len(batch) or offset % 5 == 0:
                    elapsed = time.monotonic() - started_run
                    print(
                        f"diag: batch {batch_number} [{batch_start + offset}/{len(pending)}] "
                        f"statuses={statuses} elapsed={elapsed:.0f}s",
                        file=sys.stderr,
                    )
    print(
        f"diag: finished {len(pending)} parts in {time.monotonic() - started_run:.0f}s: {statuses}",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# CSV build from the runtime JSONL (deterministic)
# ---------------------------------------------------------------------------

PER_FACE_HEADER = (
    "sha256",
    "face_id",
    "component_id",
    "provenance",
    "group_source",
    "fitted_now",
    "n_points",
    "n_triangles",
    "area_mm2",
    "area_share",
    "bbox_diag_mm",
    "thinness",
    "median_triangle_quality",
    "duplicate_vertex_ratio",
    "degenerate_triangle_share",
    "nonmanifold_edges",
    "boundary_edge_share",
    "flipped_edge_share",
    "inconsistent_winding_share",
    "mean_dihedral_deg",
    "max_dihedral_deg",
    "p95_dihedral_deg",
    "sliver",
    "sliver_reason",
    "normal_lambda1",
    "normal_lambda2",
    "normal_lambda3",
    "normal_mean_dev_deg",
    "normal_max_dev_deg",
    "curvature_class",
    "kmax_median",
    "kmin_median",
    "kmax_cv",
    "gauss_median",
    "gauss_cv",
    "mean_median",
    "mean_cv",
    "developable_frac",
    "doubly_curved_frac",
    "constant_gauss",
    "constant_mean",
    "bicubic_max_mm",
    "bicubic_rms_mm",
    "bicubic_ok",
    "n_subregions",
    "n_analytic_subregions",
    "subcluster_families",
    "over_merged",
    "refit_families",
    "refit_best_family",
    "refit_best_max_mm",
    "refit_seeds",
    "refit_variant",
    "refit_coverage",
    "refit_skipped",
    "robust_family",
    "robust_inlier_share",
    "robust_outlier_max_mm",
    "dyn27_closest_family",
    "dyn27_closest_max_mm",
    "face_class",
    "class_reason",
)

PER_PART_HEADER = (
    "sha256",
    "ceiling_class",
    "wave4_cause",
    "status",
    "n_none_faces",
    "n_diagnosed",
    "n_missing",
    "classes",
    "class_counts",
    "class_area_mm2",
    "dominant_class",
    "part_area_mm2",
    "none_area_mm2",
    "none_area_share",
    "other_families",
    "strictly_unblocked_by",
    "elapsed_s",
    "detail",
)

CLASSES_HEADER = (
    "class",
    "description",
    "n_faces",
    "n_parts",
    "area_mm2",
    "area_share_pct",
    "parts_none_only",
    "parts_unblocked_strict",
)

GREEDY_HEADER = (
    "step",
    "class",
    "handled_classes",
    "parts_covered",
    "newly_covered",
    "faces_covered",
    "newly_faces",
    "parts_strict_covered",
    "newly_strict",
)


def _merge_part_rows(files: Sequence[Path]) -> list[dict[str, Any]]:
    """Later files override earlier part rows (timeout retries)."""
    parts: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for path in files:
        for row in _read_jsonl(path):
            if row.get("kind") != "part":
                continue
            sha = row["sha256"]
            if sha not in parts:
                order.append(sha)
            parts[sha] = row
    return [parts[sha] for sha in order]


def _merge_face_rows(files: Sequence[Path], winners: set[str]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, Any, Any], dict[str, Any]] = {}
    for path in files:
        for row in _read_jsonl(path):
            if row.get("kind") == "face" and row["sha256"] in winners:
                merged[(row["sha256"], row["face_id"], row["component_id"])] = row
    faces = list(merged.values())
    faces.sort(key=lambda row: (row["sha256"], int(row["face_id"]), int(row["component_id"])))
    return faces


def sample_faces(
    faces: Sequence[dict[str, Any]],
    *,
    limit: int = SAMPLE_LIMIT,
    floor: int = SAMPLE_FLOOR_PER_CLASS,
    seed: int = SAMPLE_SEED,
) -> list[dict[str, Any]]:
    """Seeded stratified sample: up to ``floor`` per class, then hash order."""
    def digest(face: dict[str, Any]) -> str:
        key = f"{seed}:{face['sha256']}:{face['face_id']}:{face['component_id']}"
        return hashlib.sha256(key.encode()).hexdigest()

    ordered = sorted(faces, key=lambda face: (face["face_class"], digest(face)))
    chosen: list[dict[str, Any]] = []
    chosen_keys: set[tuple[str, Any, Any]] = set()
    seen_per_class: dict[str, int] = {}
    for face in ordered:
        name = face["face_class"]
        if seen_per_class.get(name, 0) >= floor:
            continue
        seen_per_class[name] = seen_per_class.get(name, 0) + 1
        chosen.append(face)
        chosen_keys.add((face["sha256"], face["face_id"], face["component_id"]))
    remaining = sorted(
        (
            face
            for face in ordered
            if (face["sha256"], face["face_id"], face["component_id"]) not in chosen_keys
        ),
        key=digest,
    )
    for face in remaining:
        if len(chosen) >= limit:
            break
        chosen.append(face)
    chosen.sort(key=lambda face: (face["sha256"], int(face["face_id"]), int(face["component_id"])))
    return chosen[:limit]


def build_per_face_row(face: dict[str, Any]) -> dict[str, str]:
    defects = face.get("defects") or {}
    robust = face.get("robust") or {}
    row = {
        "sha256": face["sha256"],
        "face_id": face["face_id"],
        "component_id": face["component_id"],
        "provenance": face.get("provenance", ""),
        "group_source": face.get("group_source", ""),
        "fitted_now": face.get("fitted_now", ""),
        "n_points": face["n_points"],
        "n_triangles": face["n_triangles"],
        "area_mm2": face["area_mm2"],
        "area_share": face["area_share"],
        "bbox_diag_mm": face["bbox_diag_mm"],
        "thinness": face["thinness"],
        "median_triangle_quality": face["median_triangle_quality"],
        "duplicate_vertex_ratio": defects.get("duplicate_vertex_ratio"),
        "degenerate_triangle_share": defects.get("degenerate_triangle_share"),
        "nonmanifold_edges": defects.get("nonmanifold_edges"),
        "boundary_edge_share": defects.get("boundary_edge_share"),
        "flipped_edge_share": defects.get("flipped_edge_share"),
        "inconsistent_winding_share": defects.get("inconsistent_winding_share"),
        "mean_dihedral_deg": defects.get("mean_dihedral_deg"),
        "max_dihedral_deg": defects.get("max_dihedral_deg"),
        "p95_dihedral_deg": defects.get("p95_dihedral_deg"),
        "sliver": int(bool(face.get("sliver"))),
        "sliver_reason": face.get("sliver_reason", ""),
        "normal_lambda1": face.get("normal_lambda1"),
        "normal_lambda2": face.get("normal_lambda2"),
        "normal_lambda3": face.get("normal_lambda3"),
        "normal_mean_dev_deg": face.get("normal_mean_dev_deg"),
        "normal_max_dev_deg": face.get("normal_max_dev_deg"),
        "curvature_class": face.get("curvature_class", ""),
        "kmax_median": face.get("kmax_median"),
        "kmin_median": face.get("kmin_median"),
        "kmax_cv": face.get("kmax_cv"),
        "gauss_median": face.get("gauss_median"),
        "gauss_cv": face.get("gauss_cv"),
        "mean_median": face.get("mean_median"),
        "mean_cv": face.get("mean_cv"),
        "developable_frac": face.get("developable_frac"),
        "doubly_curved_frac": face.get("doubly_curved_frac"),
        "constant_gauss": int(bool(face.get("constant_gauss"))),
        "constant_mean": int(bool(face.get("constant_mean"))),
        "bicubic_max_mm": face.get("bicubic_max_mm"),
        "bicubic_rms_mm": face.get("bicubic_rms_mm"),
        "bicubic_ok": int(bool(face.get("bicubic_ok"))),
        "n_subregions": face.get("n_subregions"),
        "n_analytic_subregions": face.get("n_analytic_subregions"),
        "subcluster_families": face.get("subcluster_families", ""),
        "over_merged": int(bool(face.get("over_merged"))),
        "refit_families": _encode_map(
            face.get("refit_families") or {}, ANALYTIC_FAMILIES, digits=6
        ),
        "refit_best_family": face.get("refit_best_family", ""),
        "refit_best_max_mm": face.get("refit_best_max_mm"),
        "refit_seeds": face.get("refit_seeds"),
        "refit_variant": face.get("refit_variant", ""),
        "refit_coverage": face.get("refit_coverage"),
        "refit_skipped": face.get("refit_skipped", ""),
        "robust_family": robust.get("family", ""),
        "robust_inlier_share": robust.get("inlier_share"),
        "robust_outlier_max_mm": robust.get("outlier_max_mm"),
        "dyn27_closest_family": face.get("dyn27_closest_family", ""),
        "dyn27_closest_max_mm": face.get("dyn27_closest_max_mm"),
        "face_class": face["face_class"],
        "class_reason": face.get("class_reason", ""),
    }
    return {key: _fmt(row.get(key)) for key in PER_FACE_HEADER}


def build_per_part_row(
    part: dict[str, Any],
    face_counts: dict[str, int],
    face_areas: dict[str, float],
) -> dict[str, str]:
    classes = [name for name in CLASSES if face_counts.get(name, 0) > 0]
    dominant = ""
    if classes:
        dominant = max(classes, key=lambda name: (face_counts[name], -CLASSES.index(name)))
    other = part.get("other_families") or []
    strict = ""
    if len(classes) == 1 and set(other) <= {"plane", "cylinder"}:
        strict = classes[0]
    part_area = part.get("part_area_mm2", 0.0) or 0.0
    none_area = sum(face_areas.values())
    row = {
        "sha256": part["sha256"],
        "ceiling_class": part.get("ceiling_class", ""),
        "wave4_cause": part.get("wave4_cause", ""),
        "status": part.get("status", ""),
        "n_none_faces": part.get("n_none_faces", 0),
        "n_diagnosed": part.get("n_diagnosed", 0),
        "n_missing": part.get("n_missing", 0),
        "classes": ";".join(classes),
        "class_counts": _encode_map(face_counts, CLASSES),
        "class_area_mm2": _encode_map(face_areas, CLASSES, digits=6),
        "dominant_class": dominant,
        "part_area_mm2": part_area,
        "none_area_mm2": none_area,
        "none_area_share": none_area / part_area if part_area > 0.0 else 0.0,
        "other_families": ";".join(other),
        "strictly_unblocked_by": strict,
        "elapsed_s": part.get("elapsed_s", 0.0),
        "detail": part.get("detail", ""),
    }
    return {key: _fmt(row.get(key)) for key in PER_PART_HEADER}


def classes_from_parts(parts: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    total_area = 0.0
    per_class_area: dict[str, float] = {name: 0.0 for name in CLASSES}
    per_class_faces: dict[str, int] = {name: 0 for name in CLASSES}
    per_class_parts: dict[str, int] = {name: 0 for name in CLASSES}
    none_only: dict[str, int] = {name: 0 for name in CLASSES}
    strict: dict[str, int] = {name: 0 for name in CLASSES}
    for row in parts:
        counts = _decode_map(row["class_counts"], numeric=int)
        areas = _decode_map(row["class_area_mm2"], numeric=float)
        classes = [name for name in row["classes"].split(";") if name]
        for name in classes:
            per_class_faces[name] += int(counts.get(name, 0))
            per_class_area[name] += areas.get(name, 0.0)
            per_class_parts[name] += 1
        if len(classes) == 1:
            none_only[classes[0]] += 1
        if row["strictly_unblocked_by"]:
            strict[row["strictly_unblocked_by"]] += 1
        total_area += sum(areas.values())
    for name in CLASSES:
        area = per_class_area[name]
        rows.append(
            {
                "class": name,
                "description": CLASS_DESCRIPTIONS[name],
                "n_faces": str(per_class_faces[name]),
                "n_parts": str(per_class_parts[name]),
                "area_mm2": f"{area:.6f}",
                "area_share_pct": f"{(100.0 * area / total_area) if total_area > 0.0 else 0.0:.6f}",
                "parts_none_only": str(none_only[name]),
                "parts_unblocked_strict": str(strict[name]),
            }
        )
    return rows


def greedy_from_parts(parts: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    part_classes = [
        {name for name in row["classes"].split(";") if name} for row in parts
    ]
    counts = [_decode_map(row["class_counts"], numeric=int) for row in parts]
    strict_classes = [
        {row["strictly_unblocked_by"]} if row["strictly_unblocked_by"] else set()
        for row in parts
    ]
    present = sorted({name for classes in part_classes for name in classes}, key=CLASSES.index)
    handled: set[str] = set()
    rows: list[dict[str, str]] = []
    covered = 0
    strict_covered = 0
    faces_covered = 0
    total_faces = sum(sum(count.values()) for count in counts)
    step = 0
    while faces_covered < total_faces:
        best: tuple[tuple[int, int, int, int], str, int, int, int] | None = None
        for candidate in present:
            if candidate in handled:
                continue
            trial = handled | {candidate}
            trial_covered = sum(1 for classes in part_classes if classes <= trial)
            trial_faces = sum(
                sum(counts[index].get(name, 0) for name in trial)
                for index in range(len(parts))
            )
            trial_strict = sum(1 for classes in strict_classes if classes and classes <= trial)
            key = (
                trial_covered - covered,
                trial_faces - faces_covered,
                trial_strict - strict_covered,
                -CLASSES.index(candidate),
            )
            if best is None or key > best[0]:
                best = (key, candidate, trial_covered, trial_faces, trial_strict)
        if best is None or (best[0][0] == 0 and best[0][1] == 0):
            break
        key, candidate, trial_covered, trial_faces, trial_strict = best
        step += 1
        handled.add(candidate)
        covered = trial_covered
        faces_covered = trial_faces
        strict_covered = trial_strict
        rows.append(
            {
                "step": str(step),
                "class": candidate,
                "handled_classes": ";".join(name for name in CLASSES if name in handled),
                "parts_covered": str(covered),
                "newly_covered": str(key[0]),
                "faces_covered": str(faces_covered),
                "newly_faces": str(key[1]),
                "parts_strict_covered": str(strict_covered),
                "newly_strict": str(key[2]),
            }
        )
    return rows


def build(
    *,
    parts_jsonl: Sequence[Path],
    out_per_face: Path,
    out_per_part: Path,
    out_classes: Path,
    out_greedy: Path,
    sample_limit: int = SAMPLE_LIMIT,
    seed: int = SAMPLE_SEED,
) -> dict[str, Any]:
    parts = _merge_part_rows(parts_jsonl)
    winners = {part["sha256"] for part in parts if part.get("status") == "analyzed"}
    faces = _merge_face_rows(parts_jsonl, winners)
    by_part: dict[str, list[dict[str, Any]]] = {}
    for face in faces:
        by_part.setdefault(face["sha256"], []).append(face)
    per_part_rows: list[dict[str, str]] = []
    for part in parts:
        counts: dict[str, int] = {}
        areas: dict[str, float] = {}
        for face in by_part.get(part["sha256"], []):
            name = face["face_class"]
            counts[name] = counts.get(name, 0) + 1
            areas[name] = areas.get(name, 0.0) + face["area_mm2"]
        per_part_rows.append(build_per_part_row(part, counts, areas))
    sample = sample_faces(faces, limit=sample_limit, seed=seed)
    per_face_rows = [build_per_face_row(face) for face in sample]
    class_rows = classes_from_parts(per_part_rows)
    greedy_rows = greedy_from_parts(per_part_rows)
    _write_csv(out_per_face, PER_FACE_HEADER, per_face_rows)
    _write_csv(out_per_part, PER_PART_HEADER, per_part_rows)
    _write_csv(out_classes, CLASSES_HEADER, class_rows)
    _write_csv(out_greedy, GREEDY_HEADER, greedy_rows)
    class_totals = {row["class"]: int(row["n_faces"]) for row in class_rows}
    return {
        "parts": len(per_part_rows),
        "faces": len(faces),
        "sample": len(per_face_rows),
        "classes": class_totals,
        "greedy_top": greedy_rows[0]["class"] if greedy_rows else "",
    }


# ---------------------------------------------------------------------------
# Self-test (synthetic geometry, no corpus, no catpart)
# ---------------------------------------------------------------------------


def _grid_mesh(
    function: Any, u_steps: int, v_steps: int, u_range: tuple[float, float], v_range: tuple[float, float]
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    vertices: list[tuple[float, float, float]] = []
    index: dict[tuple[int, int], int] = {}
    for i in range(u_steps + 1):
        for j in range(v_steps + 1):
            u = u_range[0] + (u_range[1] - u_range[0]) * i / u_steps
            v = v_range[0] + (v_range[1] - v_range[0]) * j / v_steps
            index[(i, j)] = len(vertices)
            vertices.append(function(u, v))
    triangles: list[tuple[int, int, int]] = []
    for i in range(u_steps):
        for j in range(v_steps):
            a, b = index[(i, j)], index[(i + 1, j)]
            c, d = index[(i + 1, j + 1)], index[(i, j + 1)]
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


class _SyntheticGroup:
    def __init__(self, triangles: Sequence[tuple[int, int, int]]) -> None:
        self.face_id = 0
        self.component_id = 0
        self.triangles = tuple(triangles)
        self.provenance = "synthetic"
        self.stored_normal = None


def _synthetic_dyn27(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "sha256": "0" * 64,
        "face_id": 0,
        "component_id": 0,
        "provenance": "synthetic",
        "closest_family": "bspline",
        "closest_max_mm": 1.0,
        "fits": {family: {"max": 1.0, "rms": 1.0} for family in ANALYTIC_FAMILIES},
        **row,
    }


def selftest() -> list[str]:
    failures: list[str] = []
    # 1. Curvature: a sphere patch is doubly curved with near-constant Gauss.
    vertices, triangles = _grid_mesh(
        lambda u, v: (
            50.0 * math.cos(u) * math.cos(v),
            50.0 * math.cos(u) * math.sin(v),
            50.0 * math.sin(u),
        ),
        8,
        8,
        (-0.6, 0.6),
        (-0.6, 0.6),
    )
    soup = coordinates(vertices, triangles)
    curvature = curvature_statistics(soup, 7)
    if curvature["curvature_class"] not in ("doubly_curved", "mixed"):
        failures.append(f"sphere curvature: {curvature['curvature_class']}")
    if not curvature["developable_frac"] < 0.5:
        failures.append(f"sphere should not be developable: {curvature['developable_frac']}")
    # 2. Curvature: a cylinder is developable/ruled.
    vertices, triangles = _grid_mesh(
        lambda u, v: (40.0 * math.cos(u), 40.0 * math.sin(u), v),
        8,
        4,
        (-1.0, 1.0),
        (0.0, 60.0),
    )
    curvature = curvature_statistics(coordinates(vertices, triangles), 7)
    if curvature["curvature_class"] not in ("developable", "ruled"):
        failures.append(f"cylinder curvature: {curvature['curvature_class']}")
    if curvature["developable_frac"] < 0.6:
        failures.append("cylinder developable fraction")
    # 3. Bicubic: a paraboloid graph fits, a high-frequency wave does not.
    vertices, triangles = _grid_mesh(
        lambda u, v: (u, v, 0.02 * u * u + 0.01 * u * v - 0.015 * v * v),
        8,
        8,
        (-10.0, 10.0),
        (-10.0, 10.0),
    )
    if not bicubic_fit(coordinates(vertices, triangles))["bicubic_ok"]:
        failures.append("bicubic paraboloid")
    vertices, triangles = _grid_mesh(
        lambda u, v: (u, v, 0.5 * math.sin(3.0 * u) * math.cos(4.0 * v)),
        16,
        16,
        (-10.0, 10.0),
        (-10.0, 10.0),
    )
    if bicubic_fit(coordinates(vertices, triangles))["bicubic_ok"]:
        failures.append("bicubic should reject a wavy patch")
    # 4. Over-merged: two orthogonal planar strips joined along an edge.
    vertices = []
    triangles = []
    for i in range(6):
        for j in range(3):
            vertices.append((float(i), float(j), 0.0))
    for i in range(5):
        for j in range(2):
            a = i * 3 + j
            triangles.append((a, a + 3, a + 4))
            triangles.append((a, a + 4, a + 1))
    base = len(vertices)
    for i in range(6):
        for j in range(3):
            vertices.append((float(i), 0.0, float(j)))
    for i in range(5):
        for j in range(2):
            a = base + i * 3 + j
            triangles.append((a, a + 3, a + 4))
            triangles.append((a, a + 4, a + 1))
    merged = _SyntheticGroup(triangles)
    soup = coordinates(vertices, triangles)
    area = sum(taxonomy._triangle_area(triangle) for triangle in soup)
    split = subcluster_analysis(vertices, triangles, area, 11)
    if not split["over_merged"]:
        failures.append(f"over-merged split: {split}")
    # 5. Sliver: a single long thin triangle is below the floor.
    vertices = [(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 0.001, 0.0)]
    diagnostics = face_diagnostics(
        vertices,
        _SyntheticGroup([(0, 1, 2)]),
        part_area_mm2=100.0,
        dyn27_face=_synthetic_dyn27({}),
        group_source="refined",
        seed=3,
        use_surface_fit=False,
    )
    if diagnostics["face_class"] != "b_sliver":
        failures.append(f"sliver class: {diagnostics['face_class']}")
    # 6. Decision tree: each evidence kind maps to its own class.
    cases = [
        ({"refit_best_family": "cone", "refit_best_max_mm": 5e-4}, "f_fit_failure"),
        ({"over_merged": True, "subcluster_families": "plane;cylinder"}, "a_over_merged"),
        ({"defects": {"degenerate_triangle_share": 0.5}}, "e_tessellation"),
        ({"sliver": True, "sliver_reason": "few-points"}, "b_sliver"),
        (
            {
                "curvature_class": "developable",
                "developable_frac": 0.9,
                "kmin_median": 1e-6,
                "kmax_median": 0.1,
                "kmax_cv": 0.5,
                "n_points": 100,
            },
            "c_fillet_blend",
        ),
        ({"bicubic_ok": True, "bicubic_max_mm": 5e-4}, "d_freeform"),
        (
            {
                "robust": {
                    "family": "cylinder",
                    "inlier_share": 0.95,
                    "outlier_max_mm": 0.01,
                }
            },
            "f_fit_failure",
        ),
        ({}, "unexplained"),
    ]
    for evidence, expected in cases:
        got, _reason = classify_diagnostic(evidence)
        if got != expected:
            failures.append(f"classify {evidence} -> {got}, want {expected}")
    # 7. Seed-variant and map codecs stay deterministic.
    if _decode_map(_encode_map({"a": 3, "b": 0}, ("a", "b", "c")), numeric=int) != {"a": 3}:
        failures.append("count map codec")
    if _decode_map(_encode_map({"a": 1.5}, ("a",), digits=3), numeric=float) != {"a": 1.5}:
        failures.append("area map codec")
    return failures


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Diagnose the dyn-27 'none' faces (dyn-31).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--per-part-csv", type=Path, default=DEFAULT_PER_PART_CSV)
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS_CSV)
    parser.add_argument("--dyn27-jsonl", type=Path, default=DEFAULT_DYN27_JSONL)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--part-timeout-s", type=float, default=120.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--retry-timeouts", action="store_true")
    parser.add_argument("--retry-from", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--max-parts", type=int, default=0)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--parts-jsonl", type=Path, nargs="+", default=None)
    parser.add_argument("--sample-limit", type=int, default=SAMPLE_LIMIT)
    parser.add_argument("--seed", type=int, default=SAMPLE_SEED)
    parser.add_argument("--out-per-face", type=Path, default=DATA / "none-faces-per-face-sample.csv")
    parser.add_argument("--out-per-part", type=Path, default=DATA / "none-faces-per-part.csv")
    parser.add_argument("--out-classes", type=Path, default=DATA / "none-faces-classes.csv")
    parser.add_argument("--out-greedy", type=Path, default=DATA / "none-faces-greedy.csv")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        failures = selftest()
        for failure in failures:
            print(f"selftest FAIL: {failure}")
        print("selftest ok" if not failures else f"selftest: {len(failures)} failure(s)")
        return 0 if not failures else 1
    if args.build:
        files = args.parts_jsonl or [args.out_jsonl]
        summary = build(
            parts_jsonl=files,
            out_per_face=args.out_per_face,
            out_per_part=args.out_per_part,
            out_classes=args.out_classes,
            out_greedy=args.out_greedy,
            sample_limit=args.sample_limit,
            seed=args.seed,
        )
        print(json.dumps(summary, sort_keys=True))
        return 0
    return run(
        per_part_csv=args.per_part_csv,
        parts_csv=args.parts_csv,
        dyn27_jsonl=args.dyn27_jsonl,
        corpus_root=args.corpus_root,
        out_jsonl=args.out_jsonl,
        batch_size=args.batch_size,
        part_timeout_s=args.part_timeout_s,
        resume=args.resume,
        retry_timeouts=args.retry_timeouts,
        retry_from=args.retry_from,
        limit=args.limit,
        max_parts=args.max_parts,
    )


if __name__ == "__main__":
    raise SystemExit(main())
