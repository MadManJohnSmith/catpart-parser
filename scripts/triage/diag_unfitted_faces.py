#!/usr/bin/env python3
"""Which surface family do the rejected face groups actually need? (dyn-27).

The wave-4 full-dev exact STEP run (cp-07e) measured 409/1,381 exact-valid
parts.  The dominant non-exact family is ``unfitted-faces``: the face
fitter of :mod:`catpart.brep.surface_fit` (planes + cylinders, the cp-04
contract used by the production emitter) rejects at least one face group of
a closed shell.  This diagnostic asks, per rejected face group, which
surface family a plain numerical fit would need, and rolls the answer up
per part:

* ``plane`` / ``cylinder`` -- already supported by the production fitter
  (reference residuals: a rejected group that still fits one of these is a
  near-miss or a group the fitter's stricter contract refused);
* ``cone`` / ``sphere`` / ``torus`` -- analytic quadrics that
  ``ALLOWED_ENTITIES`` already admits and whose STEP emission is merged
  (``step_entities.py``) but not wired into ``surface_fit``;
* ``revolution`` -- a surface of revolution whose meridian profile is not
  a line/circle (ellipsoidal or free profile); emittable only through the
  B-spline path;
* ``bspline`` -- a generic smooth patch: a local bicubic in the face's own
  tangent frame reproduces it; emittable only through the B-spline path;
* ``none`` -- no candidate family reproduces the vertices within
  :data:`TOL_MM` (honest negative: noisy/degenerate/over-split groups).

The fits here are deliberately INDEPENDENT of ``surface_fit``'s matchers
(plain PCA / Kasa / Gauss-Newton on the vertex set), so the taxonomy is not
circular: it measures what the geometry is, not what the current fitter
happens to claim.

Runtime contract (the corpus is large and shared):

* dev split only -- the parts CSV is filtered to the two ``unfit_*``
  ceiling bands and parts with a closed shell; any path carrying the
  held-out v2 markers is refused structurally;
* one JSONL row per face plus one per part, flushed immediately;
* ``--batch-size`` parts per batch, ``--part-timeout-s`` (SIGALRM) per
  part, ``--resume`` skips already-recorded parts.

Modes::

    # corpus run (under flock / ulimit in the caller)
    diag_unfitted_faces.py --parts-csv PARTS.csv --corpus-root CORPUS \
        --out-jsonl RUN.jsonl --batch-size 25 --part-timeout-s 120 --resume

    # deterministic CSVs from the runtime JSONL
    diag_unfitted_faces.py --build --parts-jsonl RUN.jsonl \
        --out-per-part ... --out-families ... --out-greedy ...

    # synthetic fitter self-test (no corpus)
    diag_unfitted_faces.py --selftest

Import discipline: module level is stdlib-only; the ``catpart`` mesh
pipeline is imported lazily inside the per-part analysis.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import signal
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_PARTS_CSV = DATA / "exact-step-wave4-dev-parts.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT_JSONL = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "coding-plan"
    / "runs"
    / "dyn-27"
    / "unfitted-faces.jsonl"
)

#: Ceiling bands whose parts carry rejected face groups.
UNFIT_BANDS = ("unfit_with_bspline_bytes", "unfit_other")
#: Structural guard: the held-out v2 split must never be opened.
HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")

#: Vertex-to-surface tolerance, same as ``surface_fit.TOL_MM`` (plan rule 3).
TOL_MM = 1e-3

#: Family vocabulary in Occam order (simplest first).  ``none`` is the
#: honest negative and always sorts last.
FAMILY_ORDER = (
    "plane",
    "cylinder",
    "cone",
    "sphere",
    "torus",
    "revolution",
    "bspline",
)
FAMILIES = FAMILY_ORDER + ("none",)
#: Families the production fitter already supports.
BASELINE_FAMILIES = ("plane", "cylinder")
#: Families that only the B-spline emitter can carry.
BSPLINE_CLASS = ("revolution", "bspline")
#: Emitter capabilities for the greedy build order.  ``bspline`` covers
#: both B-spline-class families: one unwired emitter unlocks them together.
CAPABILITIES = (
    ("cone", ("cone",)),
    ("sphere", ("sphere",)),
    ("torus", ("torus",)),
    ("bspline", ("revolution", "bspline")),
)

#: A quadric must not be claimed from fewer over-determined points.
MIN_POINTS = 8
#: Points used inside the iterative refinement (the final residual is
#: re-evaluated on every unique vertex, so an outlier cannot hide).
REFINE_POINTS = 128
#: Gauss-Newton iteration cap; convergence is usually far earlier.
MAX_ITERATIONS = 20


# ---------------------------------------------------------------------------
# Small float64 vector helpers (stdlib only, mirroring surface_fit's math)
# ---------------------------------------------------------------------------


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: Sequence[float], factor: float) -> tuple[float, float, float]:
    return (a[0] * factor, a[1] * factor, a[2] * factor)


def _norm(a: Sequence[float]) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Sequence[float]) -> tuple[float, float, float] | None:
    length = _norm(a)
    if not math.isfinite(length) or length <= 0.0:
        return None
    return _scale(a, 1.0 / length)


def _centroid(points: Sequence[Sequence[float]]) -> tuple[float, float, float]:
    count = float(len(points))
    return (
        sum(point[0] for point in points) / count,
        sum(point[1] for point in points) / count,
        sum(point[2] for point in points) / count,
    )


def _orthonormal_basis(
    axis: Sequence[float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Two unit vectors spanning the plane perpendicular to ``axis``."""
    unit = _unit(axis)
    assert unit is not None
    helper = (0.0, 0.0, 1.0) if abs(unit[2]) < 0.9 else (1.0, 0.0, 0.0)
    first = _unit(_cross(unit, helper))
    assert first is not None
    second = _cross(unit, first)
    return first, second


# ---------------------------------------------------------------------------
# Dense linear algebra (Jacobi eigen for 3x3, Gaussian elimination)
# ---------------------------------------------------------------------------


def _jacobi_eigen3(
    matrix: Sequence[Sequence[float]],
) -> tuple[tuple[float, float, float], tuple[tuple[float, float, float], ...]]:
    """Eigenvalues (ascending order kept by the caller) and eigenvectors."""
    a = [[float(value) for value in row] for row in matrix]
    v = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _ in range(60):
        off = abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2])
        if off < 1e-15:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            apq = a[p][q]
            if abs(apq) < 1e-18:
                continue
            theta = (a[q][q] - a[p][p]) / (2.0 * apq)
            sign = 1.0 if theta >= 0.0 else -1.0
            t = sign / (abs(theta) + math.sqrt(theta * theta + 1.0))
            c = 1.0 / math.sqrt(t * t + 1.0)
            s = t * c
            for k in range(3):
                akp, akq = a[k][p], a[k][q]
                a[k][p] = c * akp - s * akq
                a[k][q] = s * akp + c * akq
            for k in range(3):
                apk, aqk = a[p][k], a[q][k]
                a[p][k] = c * apk - s * aqk
                a[q][k] = s * apk + c * aqk
            for k in range(3):
                vkp, vkq = v[k][p], v[k][q]
                v[k][p] = c * vkp - s * vkq
                v[k][q] = s * vkp + c * vkq
    values = (a[0][0], a[1][1], a[2][2])
    vectors = tuple((v[0][i], v[1][i], v[2][i]) for i in range(3))
    return values, vectors


def _smallest_eigenvector(
    matrix: Sequence[Sequence[float]],
) -> tuple[float, float, float]:
    values, vectors = _jacobi_eigen3(matrix)
    index = min(range(3), key=lambda i: values[i])
    return vectors[index]


def _solve(
    matrix: Sequence[Sequence[float]], rhs: Sequence[float]
) -> list[float] | None:
    """Gaussian elimination with partial pivoting; ``None`` when singular."""
    size = len(rhs)
    a = [list(row) + [float(rhs[i])] for i, row in enumerate(matrix)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda r: abs(a[r][column]))
        if abs(a[pivot][column]) < 1e-18:
            return None
        if pivot != column:
            a[column], a[pivot] = a[pivot], a[column]
        inv = 1.0 / a[column][column]
        for row in range(column + 1, size):
            factor = a[row][column] * inv
            if factor == 0.0:
                continue
            for k in range(column, size + 1):
                a[row][k] -= factor * a[column][k]
    solution = [0.0] * size
    for row in range(size - 1, -1, -1):
        total = a[row][size]
        for k in range(row + 1, size):
            total -= a[row][k] * solution[k]
        solution[row] = total / a[row][row]
    return solution


def _least_squares(
    columns: Sequence[Sequence[float]], targets: Sequence[float]
) -> list[float] | None:
    """Normal equations for a small dense least-squares system."""
    width = len(columns)
    normal = [[0.0] * width for _ in range(width)]
    rhs = [0.0] * width
    for j in range(width):
        column = columns[j]
        rhs[j] = sum(column[i] * targets[i] for i in range(len(targets)))
        for k in range(j, width):
            value = sum(column[i] * columns[k][i] for i in range(len(targets)))
            normal[j][k] = value
            normal[k][j] = value
    return _solve(normal, rhs)


# ---------------------------------------------------------------------------
# Triangle soup helpers
# ---------------------------------------------------------------------------

Point = tuple[float, float, float]
Triangle3 = tuple[Point, Point, Point]


def _unique_points(triangles: Sequence[Triangle3]) -> list[Point]:
    seen: dict[Point, None] = {}
    for triangle in triangles:
        for point in triangle:
            seen.setdefault(point, None)
    return list(seen)


def _triangle_area(triangle: Triangle3) -> float:
    a, b, c = triangle
    return 0.5 * _norm(_cross(_sub(b, a), _sub(c, a)))


def _triangle_normal(triangle: Triangle3) -> Point | None:
    a, b, c = triangle
    return _unit(_cross(_sub(b, a), _sub(c, a)))


def _point_covariance(points: Sequence[Point]) -> list[list[float]]:
    center = _centroid(points)
    matrix = [[0.0] * 3 for _ in range(3)]
    for point in points:
        delta = _sub(point, center)
        for i in range(3):
            for j in range(i, 3):
                matrix[i][j] += delta[i] * delta[j]
    for i in range(3):
        for j in range(i):
            matrix[i][j] = matrix[j][i]
    count = float(len(points))
    return [[value / count for value in row] for row in matrix]


def _normal_covariance(triangles: Sequence[Triangle3]) -> list[list[float]] | None:
    matrix = [[0.0] * 3 for _ in range(3)]
    total = 0.0
    for triangle in triangles:
        normal = _triangle_normal(triangle)
        if normal is None:
            continue
        weight = _triangle_area(triangle)
        if weight <= 0.0:
            continue
        total += weight
        for i in range(3):
            for j in range(i, 3):
                matrix[i][j] += weight * normal[i] * normal[j]
    if total <= 0.0:
        return None
    for i in range(3):
        for j in range(i):
            matrix[i][j] = matrix[j][i]
    return [[value / total for value in row] for row in matrix]


def _axis_seeds(
    points: Sequence[Point], triangles: Sequence[Triangle3]
) -> list[Point]:
    """Deduped candidate axes: point/normal covariance eigenvectors."""
    seeds: list[Point] = []
    covariances: list[list[list[float]] | None] = [_point_covariance(points)]
    normal_cov = _normal_covariance(triangles)
    if normal_cov is not None:
        covariances.append(normal_cov)
    for matrix in covariances:
        if matrix is None:
            continue
        _values, vectors = _jacobi_eigen3(matrix)
        for vector in vectors:
            unit = _unit(vector)
            if unit is None:
                continue
            if any(abs(_dot(unit, existing)) > 1.0 - 1e-6 for existing in seeds):
                continue
            seeds.append(unit)
    return seeds


def _sample(points: Sequence[Point], limit: int = REFINE_POINTS) -> list[Point]:
    """Deterministic representative subset: bbox extremes then a stride."""
    if len(points) <= limit:
        return list(points)
    chosen: list[Point] = []
    seen: set[Point] = set()
    for axis in range(3):
        for pick in (min, max):
            point = pick(points, key=lambda p, axis=axis: p[axis])
            if point not in seen:
                seen.add(point)
                chosen.append(point)
    stride = max(1, (len(points) - 1) // max(1, limit - len(chosen)))
    for index in range(0, len(points), stride):
        point = points[index]
        if point not in seen:
            seen.add(point)
            chosen.append(point)
        if len(chosen) >= limit:
            break
    return chosen


# ---------------------------------------------------------------------------
# Generic Gauss-Newton refinement on a small parameter vector
# ---------------------------------------------------------------------------


def _refine(
    params: list[float],
    residual_fn: Any,
    *,
    iterations: int = MAX_ITERATIONS,
    tolerance: float = 1e-10,
) -> tuple[list[float], list[float]]:
    """Damped Gauss-Newton with a finite-difference Jacobian."""
    best = list(params)
    residuals = residual_fn(best)
    cost = sum(value * value for value in residuals)
    damping = 1e-6
    for _ in range(iterations):
        columns: list[list[float]] = []
        for index in range(len(best)):
            step = 1e-7 * max(1.0, abs(best[index]))
            probe = list(best)
            probe[index] += step
            shifted = residual_fn(probe)
            columns.append(
                [(new - old) / step for old, new in zip(residuals, shifted)]
            )
        width = len(best)
        normal = [[0.0] * width for _ in range(width)]
        rhs = [0.0] * width
        for j in range(width):
            column = columns[j]
            rhs[j] = -sum(column[i] * residuals[i] for i in range(len(residuals)))
            for k in range(j, width):
                value = sum(column[i] * columns[k][i] for i in range(len(residuals)))
                normal[j][k] = value
                normal[k][j] = value
        for j in range(width):
            normal[j][j] += damping * max(1.0, normal[j][j])
        delta = _solve(normal, rhs)
        if delta is None:
            break
        candidate = [value + step for value, step in zip(best, delta)]
        candidate_residuals = residual_fn(candidate)
        candidate_cost = sum(value * value for value in candidate_residuals)
        if candidate_cost < cost:
            improvement = (cost - candidate_cost) / max(cost, 1e-300)
            best = candidate
            residuals = candidate_residuals
            cost = candidate_cost
            damping = max(damping * 0.3, 1e-12)
            if improvement < tolerance:
                break
        else:
            damping = min(damping * 10.0, 1e12)
    return best, residuals


def _stats(residuals: Iterable[float]) -> dict[str, float]:
    values = [abs(value) for value in residuals]
    count = len(values)
    return {
        "max": max(values) if values else float("inf"),
        "rms": math.sqrt(sum(value * value for value in values) / count)
        if count
        else float("inf"),
    }


def _fit_result(
    residuals: Sequence[float], params: dict[str, float] | None = None
) -> dict[str, Any]:
    stats = _stats(residuals)
    return {"max": stats["max"], "rms": stats["rms"], "params": params or {}}


# ---------------------------------------------------------------------------
# Family fits (independent of surface_fit's matchers)
# ---------------------------------------------------------------------------


def fit_plane(points: Sequence[Point]) -> dict[str, Any]:
    center = _centroid(points)
    normal = _unit(_smallest_eigenvector(_point_covariance(points)))
    if normal is None:
        return _fit_result([float("inf")])
    residuals = [abs(_dot(_sub(point, center), normal)) for point in points]
    return _fit_result(residuals, {"normal": normal})


def _kasa_circle(
    coordinates: Sequence[tuple[float, float]],
) -> tuple[float, float, float] | None:
    """Algebraic circle fit (Kasa): minimise sum (u^2+v^2 - 2a u - 2b v + c)^2."""
    n = float(len(coordinates))
    if n < 3.0:
        return None
    su = sum(u for u, _v in coordinates)
    sv = sum(v for _u, v in coordinates)
    suu = sum(u * u for u, _v in coordinates)
    svv = sum(v * v for _u, v in coordinates)
    suv = sum(u * v for u, v in coordinates)
    suuu = sum(u * u * u for u, _v in coordinates)
    svvv = sum(v * v * v for _u, v in coordinates)
    suvv = sum(u * v * v for u, v in coordinates)
    svuu = sum(v * u * u for u, v in coordinates)
    matrix = [
        [2.0 * suu, 2.0 * suv, -su],
        [2.0 * suv, 2.0 * svv, -sv],
        [-2.0 * su, -2.0 * sv, n],
    ]
    rhs = [
        suuu + suvv,
        svvv + svuu,
        -(suu + svv),
    ]
    solution = _solve(matrix, rhs)
    if solution is None:
        return None
    cu, cv, c = solution
    radius_sq = cu * cu + cv * cv - c
    if radius_sq <= 0.0:
        return None
    return cu, cv, math.sqrt(radius_sq)


def fit_cylinder(points: Sequence[Point], triangles: Sequence[Triangle3]) -> dict[str, Any]:
    sample = _sample(points)
    best: dict[str, Any] | None = None
    for axis in _axis_seeds(points, triangles):
        e1, e2 = _orthonormal_basis(axis)
        center = _centroid(sample)
        coordinates = [
            (_dot(_sub(point, center), e1), _dot(_sub(point, center), e2))
            for point in sample
        ]
        circle = _kasa_circle(coordinates)
        if circle is None:
            continue

        def residuals(params: list[float], coordinates=coordinates) -> list[float]:
            return [
                math.hypot(u - params[0], v - params[1]) - params[2]
                for u, v in coordinates
            ]

        refined, _ = _refine(list(circle), residuals, iterations=12)
        if refined[2] <= 0.0:
            continue
        max_residual = max(abs(value) for value in residuals(refined))
        if best is None or max_residual < best["max"]:
            best = _fit_result(
                [abs(value) for value in residuals(refined)],
                {"radius": refined[2]},
            )
    if best is None:
        return _fit_result([float("inf")])
    return best


def fit_sphere(points: Sequence[Point]) -> dict[str, Any]:
    center = _centroid(points)
    local = [_sub(point, center) for point in points]
    columns: list[list[float]] = [[], [], [], []]
    targets: list[float] = []
    for point in local:
        squared = _dot(point, point)
        for index in range(3):
            columns[index].append(-2.0 * point[index])
        columns[3].append(1.0)
        targets.append(-squared)
    solution = _least_squares(columns, targets)
    if solution is None:
        return _fit_result([float("inf")])
    offset = (solution[0], solution[1], solution[2])
    radius_sq = _dot(offset, offset) - solution[3]
    if radius_sq <= 0.0:
        return _fit_result([float("inf")])
    radius = math.sqrt(radius_sq)
    sphere_center = _add(center, offset)

    def residuals(params: list[float]) -> list[float]:
        c = (params[0], params[1], params[2])
        return [_norm(_sub(point, c)) - params[3] for point in points]

    refined, _ = _refine([*sphere_center, radius], residuals, iterations=20)
    values = residuals(refined)
    return _fit_result(values, {"radius": refined[3]})


def _meridian_coordinates(
    points: Sequence[Point], axis: Point, origin: Point | None = None
) -> tuple[list[float], list[float]]:
    base = _centroid(points) if origin is None else origin
    heights: list[float] = []
    radii: list[float] = []
    for point in points:
        delta = _sub(point, base)
        height = _dot(delta, axis)
        radii.append(_norm(_sub(delta, _scale(axis, height))))
        heights.append(height)
    return heights, radii


def _rotated_axis(base: Point, tilt: Sequence[float]) -> Point:
    e1, e2 = _orthonormal_basis(base)
    return _unit(
        (
            base[0] + tilt[0] * e1[0] + tilt[1] * e2[0],
            base[1] + tilt[0] * e1[1] + tilt[1] * e2[1],
            base[2] + tilt[0] * e1[2] + tilt[1] * e2[2],
        )
    ) or base


def _cone_meridian(height: Sequence[float], radius: Sequence[float]) -> tuple[list[float], dict[str, float]]:
    count = float(len(height))
    mean_h = sum(height) / count
    mean_r = sum(radius) / count
    sxx = sum((h - mean_h) ** 2 for h in height)
    sxy = sum((h - mean_h) * (r - mean_r) for h, r in zip(height, radius))
    if sxx <= 0.0:
        return [1e9] * len(height), {}
    slope = sxy / sxx
    intercept = mean_r - slope * mean_h
    if abs(slope) < 1e-9 or abs(slope) > math.tan(math.radians(80.0)):
        return [1e9] * len(height), {}
    apex = -intercept / slope
    scale = math.sqrt(1.0 + slope * slope)
    return (
        [(r - slope * (h - apex)) / scale for h, r in zip(height, radius)],
        {"semi_angle": math.atan(abs(slope))},
    )


def _torus_meridian(height: Sequence[float], radius: Sequence[float]) -> tuple[list[float], dict[str, float]]:
    circle = _kasa_circle(list(zip(height, radius)))
    if circle is None:
        return [1e9] * len(height), {}
    h0, major, minor = circle
    if major <= max(1e-4, 1e-3 * minor) or minor <= 0.0:
        return [1e9] * len(height), {}
    return (
        [math.hypot(r - major, h - h0) - minor for h, r in zip(height, radius)],
        {"major_radius": major, "minor_radius": minor},
    )


def _polyfit(xs: Sequence[float], ys: Sequence[float], degree: int) -> list[float] | None:
    shift = sum(xs) / len(xs)
    span = max(abs(x - shift) for x in xs) or 1.0
    columns = [
        [((x - shift) / span) ** power for x in xs] for power in range(degree + 1)
    ]
    solution = _least_squares(columns, ys)
    if solution is None:
        return None
    # Fold the normalization back into plain monomial coefficients.
    coefficients = [0.0] * (degree + 1)
    for power, value in enumerate(solution):
        for k in range(power + 1):
            coefficients[k] += (
                value
                * math.comb(power, k)
                * (-shift / span) ** (power - k)
                / span**k
            )
    return coefficients


def _polyval(coefficients: Sequence[float], x: float) -> float:
    total = 0.0
    for coefficient in reversed(coefficients):
        total = total * x + coefficient
    return total


def _polyder(coefficients: Sequence[float]) -> list[float]:
    return [power * coefficient for power, coefficient in enumerate(coefficients)][1:]


def _revolution_meridian(height: Sequence[float], radius: Sequence[float]) -> tuple[list[float], dict[str, float]]:
    degree = min(4, max(1, len(height) // 4))
    coefficients = _polyfit(height, radius, degree)
    if coefficients is None:
        return [1e9] * len(height), {}
    derivative = _polyder(coefficients)
    residuals = []
    for h, r in zip(height, radius):
        slope = _polyval(derivative, h)
        residuals.append(
            (r - _polyval(coefficients, h)) / math.sqrt(1.0 + slope * slope)
        )
    return residuals, {"profile_degree": float(degree)}


def _rotational_fit(
    points: Sequence[Point],
    triangles: Sequence[Triangle3],
    meridian: Any,
    *,
    with_offset: bool,
    iterations: int,
    seed_lines: Sequence[tuple[Point, Point]] | None = None,
) -> dict[str, Any]:
    """Try every covariance axis seed and refine (tilt[, offset]) by GN.

    The inner meridian fit is re-solved inside every residual evaluation, so
    the outer parameters are only the axis direction (2) and, when the family
    needs a positioned axis (torus, revolution), its perpendicular offset (2).
    """
    sample = _sample(points)
    center = _centroid(points)
    if seed_lines is None:
        seed_lines = [(seed, center) for seed in _axis_seeds(points, triangles)]
    best: dict[str, Any] | None = None
    for seed, base_origin in seed_lines:
        def residuals(params: list[float], seed=seed, base_origin=base_origin) -> list[float]:
            axis = _rotated_axis(seed, params[:2])
            origin = base_origin
            if with_offset:
                e1, e2 = _orthonormal_basis(axis)
                origin = _add(
                    base_origin,
                    _add(_scale(e1, params[2]), _scale(e2, params[3])),
                )
            height, radius = _meridian_coordinates(sample, axis, origin)
            return meridian(height, radius)[0]

        start = [0.0, 0.0] + ([0.0, 0.0] if with_offset else [])
        refined, _ = _refine(start, residuals, iterations=iterations)
        max_residual = max(abs(value) for value in residuals(refined))
        if best is not None and max_residual >= best["max"]:
            continue
        axis = _rotated_axis(seed, refined[:2])
        origin = base_origin
        if with_offset:
            e1, e2 = _orthonormal_basis(axis)
            origin = _add(
                base_origin,
                _add(_scale(e1, refined[2]), _scale(e2, refined[3])),
            )
        height, radius = _meridian_coordinates(points, axis, origin)
        values, params = meridian(height, radius)
        best = _fit_result(values, params)
    if best is None:
        return _fit_result([float("inf")])
    return best


def fit_cone(points: Sequence[Point], triangles: Sequence[Triangle3]) -> dict[str, Any]:
    return _rotational_fit(
        points, triangles, _cone_meridian, with_offset=True, iterations=12
    )


def _torus_axis_seed(
    points: Sequence[Point], triangles: Sequence[Triangle3]
) -> tuple[Point, Point, float, float] | None:
    """Tube-center circle of a torus by scanning the normal offset.

    ``p - r * n`` lies on the tube-center circle exactly when ``r`` is the
    minor radius, so a scan over ``r`` turns the axis estimate into a plain
    plane + circle fit on the shifted points (the circle center is on the
    axis, which fixes the line, not just its direction).
    """
    pairs: list[tuple[Point, Point, float]] = []
    if len(triangles) > 2000:
        stride = math.ceil(len(triangles) / 2000)
        triangles = list(triangles)[::stride]
    for triangle in triangles:
        normal = _triangle_normal(triangle)
        if normal is None:
            continue
        weight = _triangle_area(triangle)
        if weight <= 0.0:
            continue
        centroid = (
            (triangle[0][0] + triangle[1][0] + triangle[2][0]) / 3.0,
            (triangle[0][1] + triangle[1][1] + triangle[2][1]) / 3.0,
            (triangle[0][2] + triangle[1][2] + triangle[2][2]) / 3.0,
        )
        pairs.append((centroid, normal, weight))
    if len(pairs) > 300:
        stride = math.ceil(len(pairs) / 300)
        pairs = pairs[::stride]
    if len(pairs) < 6:
        return None
    low = [min(point[i] for point in points) for i in range(3)]
    high = [max(point[i] for point in points) for i in range(3)]
    diagonal = _norm(_sub(high, low))
    if diagonal <= 0.0:
        return None
    best: tuple[float, Point, Point, float, float] | None = None
    fractions = (0.005, 0.01, 0.02, 0.03, 0.05, 0.08, 0.12, 0.16, 0.2, 0.25, 0.3)
    for sign in (1.0, -1.0):
        for fraction in fractions:
            radius = sign * fraction * diagonal
            shifted = [
                (_sub(point, _scale(normal, radius)), weight)
                for point, normal, weight in pairs
            ]
            total = sum(weight for _p, weight in shifted)
            center = (
                sum(weight * point[0] for point, weight in shifted) / total,
                sum(weight * point[1] for point, weight in shifted) / total,
                sum(weight * point[2] for point, weight in shifted) / total,
            )
            covariance = [[0.0] * 3 for _ in range(3)]
            for point, weight in shifted:
                delta = _sub(point, center)
                for i in range(3):
                    for j in range(i, 3):
                        covariance[i][j] += weight * delta[i] * delta[j]
            for i in range(3):
                for j in range(i):
                    covariance[i][j] = covariance[j][i]
            axis = _unit(_smallest_eigenvector(covariance))
            if axis is None:
                continue
            e1, e2 = _orthonormal_basis(axis)
            uv = []
            for point, _weight in shifted:
                delta = _sub(point, center)
                uv.append((_dot(delta, e1), _dot(delta, e2)))
            circle = _kasa_circle(uv)
            if circle is None:
                continue

            def circle_residuals(
                params: list[float], uv: list[tuple[float, float]] = uv
            ) -> list[float]:
                return [
                    math.hypot(u - params[0], v - params[1]) - params[2]
                    for u, v in uv
                ]

            circle, _ = _refine(list(circle), circle_residuals, iterations=10)
            cu, cv, major = circle
            if major <= 0.0:
                continue
            residual = max(abs(value) for value in circle_residuals(circle))
            if best is None or residual < best[0]:
                origin = _add(center, _add(_scale(e1, cu), _scale(e2, cv)))
                best = (residual, axis, origin, major, abs(radius))
    if best is None:
        return None
    return best[1], best[2], best[3], best[4]


def fit_torus(points: Sequence[Point], triangles: Sequence[Triangle3]) -> dict[str, Any]:
    seed = _torus_axis_seed(points, triangles)
    seed_lines = [seed[:2]] if seed is not None else None
    return _rotational_fit(
        points,
        triangles,
        _torus_meridian,
        with_offset=True,
        iterations=12,
        seed_lines=seed_lines,
    )


def fit_revolution(
    points: Sequence[Point], triangles: Sequence[Triangle3]
) -> dict[str, Any]:
    return _rotational_fit(
        points, triangles, _revolution_meridian, with_offset=True, iterations=6
    )


#: Highest local-graph degree; the actual degree shrinks with the point count.
MAX_LOCAL_DEGREE = 5


def _local_poly_terms(degree: int) -> list[tuple[int, int]]:
    return [
        (power_u, power_v)
        for total in range(degree + 1)
        for power_u in range(total + 1)
        for power_v in (total - power_u,)
    ]


def fit_freeform(points: Sequence[Point]) -> dict[str, Any]:
    """Local bicubic graph in the PCA tangent frame."""
    center = _centroid(points)
    values, vectors = _jacobi_eigen3(_point_covariance(points))
    normal = _unit(vectors[min(range(3), key=lambda i: values[i])])
    if normal is None:
        return _fit_result([float("inf")])
    tangent_u, tangent_v = _orthonormal_basis(normal)
    uv: list[tuple[float, float]] = []
    w: list[float] = []
    for point in points:
        delta = _sub(point, center)
        uv.append((_dot(delta, tangent_u), _dot(delta, tangent_v)))
        w.append(_dot(delta, normal))
    span = max((abs(u) for pair in uv for u in pair), default=1.0) or 1.0
    scaled = [(u / span, v / span) for u, v in uv]
    degree = 1
    while degree < MAX_LOCAL_DEGREE and len(_local_poly_terms(degree + 1)) < len(points):
        degree += 1
    terms = _local_poly_terms(degree)
    columns = [
        [u**power_u * v**power_v for u, v in scaled]
        for power_u, power_v in terms
    ]
    coefficients = _least_squares(columns, w)
    if coefficients is None:
        return _fit_result([float("inf")])
    residuals: list[float] = []
    for (u, v), height in zip(scaled, w):
        value = 0.0
        du = 0.0
        dv = 0.0
        for coefficient, (power_u, power_v) in zip(coefficients, terms):
            value += coefficient * u**power_u * v**power_v
            if power_u:
                du += coefficient * power_u * u ** (power_u - 1) * v**power_v
            if power_v:
                dv += coefficient * power_v * u**power_u * v ** (power_v - 1)
        residuals.append(
            (height - value) / math.sqrt(1.0 + du * du + dv * dv)
        )
    return _fit_result(residuals)


FITTERS = {
    "plane": lambda points, triangles: fit_plane(points),
    "cylinder": fit_cylinder,
    "cone": fit_cone,
    "sphere": lambda points, triangles: fit_sphere(points),
    "torus": fit_torus,
    "revolution": fit_revolution,
    "bspline": lambda points, triangles: fit_freeform(points),
}


# ---------------------------------------------------------------------------
# Per-face classification
# ---------------------------------------------------------------------------


def classify_face(triangles: Sequence[Triangle3]) -> dict[str, Any]:
    """Fit every family to one rejected face group and rank the results."""
    points = _unique_points(triangles)
    row: dict[str, Any] = {
        "kind": "face",
        "n_triangles": len(triangles),
        "n_points": len(points),
        "area_mm2": 0.0,
        "fits": {},
        "best_family": "none",
        "best_max_mm": float("inf"),
        "second_family": "",
        "second_max_mm": float("inf"),
        "ambiguous": 0,
        "closest_family": "",
        "closest_max_mm": float("inf"),
    }
    row["area_mm2"] = sum(_triangle_area(triangle) for triangle in triangles)
    if len(points) < 3:
        row["note"] = "degenerate"
        return row
    for family in FAMILY_ORDER:
        if family not in ("plane", "bspline", "sphere") and len(points) < MIN_POINTS:
            row["fits"][family] = {"max": float("inf"), "rms": float("inf")}
            continue
        if family == "sphere" and len(points) < MIN_POINTS:
            row["fits"][family] = {"max": float("inf"), "rms": float("inf")}
            continue
        result = FITTERS[family](points, triangles)
        row["fits"][family] = {
            "max": result["max"],
            "rms": result["rms"],
        }
    ordered = sorted(
        FAMILY_ORDER, key=lambda family: (row["fits"][family]["max"], FAMILY_ORDER.index(family))
    )
    row["closest_family"] = ordered[0]
    row["closest_max_mm"] = row["fits"][ordered[0]]["max"]
    within = [family for family in FAMILY_ORDER if row["fits"][family]["max"] <= TOL_MM]
    if within:
        row["best_family"] = within[0]
        row["best_max_mm"] = row["fits"][within[0]]["max"]
        if len(within) > 1:
            row["second_family"] = within[1]
            row["second_max_mm"] = row["fits"][within[1]]["max"]
            row["ambiguous"] = int(
                row["second_max_mm"] <= max(2.0 * row["best_max_mm"], TOL_MM)
            )
    else:
        row["best_family"] = "none"
    return row


# ---------------------------------------------------------------------------
# Per-part analysis (corpus pipeline imported lazily)
# ---------------------------------------------------------------------------


def _triangles_3d(
    vertices: Sequence[Sequence[float]], group: Any
) -> list[Triangle3]:
    triangles: list[Triangle3] = []
    for triangle in group.triangles:
        if len(triangle) != 3:
            continue
        a, b, c = (int(triangle[0]), int(triangle[1]), int(triangle[2]))
        triangles.append(
            (
                (float(vertices[a][0]), float(vertices[a][1]), float(vertices[a][2])),
                (float(vertices[b][0]), float(vertices[b][1]), float(vertices[b][2])),
                (float(vertices[c][0]), float(vertices[c][1]), float(vertices[c][2])),
            )
        )
    return triangles


def analyse_part(path: Path, part_row: dict[str, str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Decode one part, fit its rejected face groups, roll the part up."""
    from catpart.brep.surface_fit import refine_face_groups
    from catpart.geometry.export import export_mesh_with_faces

    part: dict[str, Any] = {
        "kind": "part",
        "sha256": part_row["sha256"],
        "ceiling_class": part_row["ceiling_class"],
        "wave4_cause": part_row.get("primary_cause", ""),
        "local_path": part_row["local_path"],
        "status": "analyzed",
        "detail": "",
        "n_groups": 0,
        "n_refined_groups": 0,
        "n_rejected_all": 0,
        "n_rejected_closed": 0,
        "n_solid_components": 0,
        "closed_restriction": "extracted",
        "total_area_mm2": 0.0,
        "rejected_area_mm2": 0.0,
        "families": [],
        "family_counts": {},
        "family_area_mm2": {},
        "ambiguous_faces": 0,
        "none_faces": 0,
        "elapsed_s": 0.0,
    }
    faces: list[dict[str, Any]] = []
    started = time.monotonic()
    data = None
    try:
        with open(path, "rb") as handle:
            import mmap

            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
    finally:
        if data is not None:
            data.close()
    part["n_groups"] = len(groups)

    refined, fitted = refine_face_groups(vertices, groups)
    part["n_refined_groups"] = len(refined)
    rejected = [
        group
        for group in refined
        if fitted[(group.face_id, group.component_id)] is None
    ]
    part["n_rejected_all"] = len(rejected)
    try:
        from catpart.brep.exact_solid import extract_closed_components

        extraction = extract_closed_components(vertices, refined)
        closed_indices: set[int] = set()
        for solid in extraction.solids:
            for shell in (solid.outer, *solid.voids):
                for face in shell.faces:
                    closed_indices.add(int(face.group))
        part["n_solid_components"] = len(extraction.solids)
        if not extraction.solids:
            part["detail"] = "no closed component in refined groups"
    except Exception as exc:  # noqa: BLE001 - topology defect is a part status
        part["closed_restriction"] = "all-groups"
        part["detail"] = f"topology: {type(exc).__name__}: {exc}"
        closed_indices = set(range(len(refined)))

    total_area = 0.0
    for group in refined:
        for triangle in _triangles_3d(vertices, group):
            total_area += _triangle_area(triangle)
    part["total_area_mm2"] = total_area

    family_counts: dict[str, int] = {}
    family_area: dict[str, float] = {}
    for index, group in enumerate(refined):
        if index not in closed_indices:
            continue
        triangles = _triangles_3d(vertices, group)
        if not triangles:
            continue
        if fitted[(group.face_id, group.component_id)] is not None:
            continue
        classification = classify_face(triangles)
        family = classification["best_family"]
        family_counts[family] = family_counts.get(family, 0) + 1
        family_area[family] = family_area.get(family, 0.0) + classification["area_mm2"]
        if classification["ambiguous"]:
            part["ambiguous_faces"] += 1
        if family == "none":
            part["none_faces"] += 1
        faces.append(
            {
                "kind": "face",
                "sha256": part["sha256"],
                "ceiling_class": part["ceiling_class"],
                "face_id": group.face_id,
                "component_id": group.component_id,
                "provenance": group.provenance,
                **classification,
            }
        )
    part["n_rejected_closed"] = sum(family_counts.values())
    part["rejected_area_mm2"] = sum(family_area.values())
    part["family_counts"] = family_counts
    part["family_area_mm2"] = family_area
    part["families"] = [
        family for family in FAMILIES if family_counts.get(family, 0) > 0
    ]
    part["elapsed_s"] = round(time.monotonic() - started, 3)
    return part, faces


# ---------------------------------------------------------------------------
# JSONL streaming + resume
# ---------------------------------------------------------------------------


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _recorded_parts(path: Path) -> set[str]:
    return {
        row["sha256"]
        for row in read_jsonl(path)
        if row.get("kind") == "part" and row.get("sha256")
    }


class _Timeout(Exception):
    """Raised by the SIGALRM handler of the per-part wall-clock cap."""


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


# ---------------------------------------------------------------------------
# The corpus run
# ---------------------------------------------------------------------------


def select_parts(parts_csv: Path) -> list[dict[str, str]]:
    """The unfit-band, closed-shell population of the committed parts CSV."""
    with parts_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    selected: list[dict[str, str]] = []
    for row in rows:
        if row.get("ceiling_class") not in UNFIT_BANDS:
            continue
        try:
            closed = int(row.get("closed_shells") or 0)
        except ValueError:
            closed = 0
        if closed <= 0:
            continue
        selected.append(row)
    return selected


def _guard_heldout(paths: Iterable[Path | str]) -> None:
    for path in paths:
        text = str(path).lower()
        if any(marker in text for marker in HELDOUT_V2_MARKERS):
            raise SystemExit(f"refusing held-out v2 path: {path}")


def run(
    *,
    parts_csv: Path,
    corpus_root: Path,
    out_jsonl: Path,
    batch_size: int = 25,
    part_timeout_s: float | None = 120.0,
    resume: bool = False,
    limit: int = 0,
) -> int:
    _guard_heldout([parts_csv, corpus_root, out_jsonl])
    selected = select_parts(parts_csv)
    if limit:
        selected = selected[:limit]
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    done = _recorded_parts(out_jsonl) if resume else set()
    pending = [row for row in selected if row["sha256"] not in done]
    print(
        f"diag: {len(selected)} unfit closed-shell parts, "
        f"{len(done)} already recorded, {len(pending)} pending",
        file=sys.stderr,
    )
    counts: dict[str, int] = {}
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
                        part, faces = analyse_part(path, part_row)
                except _Timeout:
                    part = {
                        "kind": "part",
                        "sha256": part_row["sha256"],
                        "ceiling_class": part_row["ceiling_class"],
                        "wave4_cause": part_row.get("primary_cause", ""),
                        "local_path": part_row["local_path"],
                        "status": "timeout",
                        "detail": f"exceeded {part_timeout_s:g}s",
                        "families": [],
                        "family_counts": {},
                        "family_area_mm2": {},
                    }
                    faces = []
                except Exception as exc:  # noqa: BLE001 - a part defect is a row
                    part = {
                        "kind": "part",
                        "sha256": part_row["sha256"],
                        "ceiling_class": part_row["ceiling_class"],
                        "wave4_cause": part_row.get("primary_cause", ""),
                        "local_path": part_row["local_path"],
                        "status": f"error: {type(exc).__name__}",
                        "detail": str(exc),
                        "families": [],
                        "family_counts": {},
                        "family_area_mm2": {},
                    }
                    faces = []
                part.setdefault("elapsed_s", round(time.monotonic() - began, 3))
                for face in faces:
                    sink.write(json.dumps(face, sort_keys=True) + "\n")
                sink.write(json.dumps(part, sort_keys=True) + "\n")
                sink.flush()
                counts[part["status"]] = counts.get(part["status"], 0) + 1
                if offset == len(batch) or offset % 5 == 0:
                    elapsed = time.monotonic() - started_run
                    print(
                        f"diag: batch {batch_number} [{batch_start + offset}"
                        f"/{len(pending)}] statuses={counts} elapsed={elapsed:.0f}s",
                        file=sys.stderr,
                    )
    print(
        f"diag: finished {len(pending)} parts in "
        f"{time.monotonic() - started_run:.0f}s: {counts}",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# CSV build from the runtime JSONL (deterministic)
# ---------------------------------------------------------------------------

PER_PART_HEADER = (
    "sha256",
    "ceiling_class",
    "wave4_cause",
    "status",
    "closed_restriction",
    "n_groups",
    "n_refined_groups",
    "n_rejected_all",
    "n_rejected_closed",
    "n_solid_components",
    "rejected_area_mm2",
    "total_area_mm2",
    "rejected_area_share",
    "families",
    "best_family",
    "family_counts",
    "family_area_mm2",
    "ambiguous_faces",
    "none_faces",
    "blocked_regardless",
    "elapsed_s",
    "detail",
)
FAMILIES_HEADER = (
    "family",
    "class",
    "n_faces",
    "n_parts",
    "parts_unlocked_alone",
    "marginal_unlocked",
    "area_mm2",
    "area_share_pct",
)
GREEDY_HEADER = (
    "step",
    "capability",
    "families_covered",
    "supported_capabilities",
    "parts_surface_unlocked",
    "newly_unlocked",
    "gain_upper_bound",
    "upper_bound_exact_valid",
    "pct_of_closed_shell_992",
    "pct_of_all_dev_1381",
)

FAMILY_CLASS = {
    "plane": "baseline",
    "cylinder": "baseline",
    "cone": "analytic",
    "sphere": "analytic",
    "torus": "analytic",
    "revolution": "bspline-class",
    "bspline": "bspline-class",
    "none": "unclassified",
}


def _encode_family_map(mapping: dict[str, float], digits: int = 0) -> str:
    chunks = []
    for family in FAMILY_ORDER:
        value = mapping.get(family, 0)
        if not value:
            continue
        chunks.append(
            f"{family}={int(value)}" if digits == 0 else f"{family}={value:.{digits}f}"
        )
    return ";".join(chunks)


def _decode_family_map(text: str, *, digits: int = 0) -> dict[str, float]:
    result: dict[str, float] = {}
    if not text:
        return result
    for chunk in text.split(";"):
        family, _, raw = chunk.partition("=")
        if family not in FAMILIES or not raw:
            raise ValueError(f"bad family field {chunk!r}")
        value = float(raw)
        if digits == 0 and value != int(value):
            raise ValueError(f"non-integer family count {chunk!r}")
        result[family] = value
    return result


def part_family_set(row: dict[str, Any]) -> set[str]:
    return set(row.get("families") or ())


def covered(families: Iterable[str], supported: Iterable[str]) -> bool:
    return set(families) <= set(supported)


def baseline_unlocked(parts: Sequence[dict[str, Any]]) -> int:
    return sum(1 for row in parts if covered(part_family_set(row), BASELINE_FAMILIES))


def single_family_unlocked(parts: Sequence[dict[str, Any]], family: str) -> int:
    if family == "none":
        return 0
    return sum(
        1
        for row in parts
        if covered(part_family_set(row), {*BASELINE_FAMILIES, family})
    )


def _capability_covered(capability: str) -> set[str]:
    for name, families in CAPABILITIES:
        if name == capability:
            return set(families)
    return set()


def greedy_curve(
    parts: Sequence[dict[str, Any]], *, baseline_exact: int, closed_shell: int, all_dev: int
) -> list[dict[str, str]]:
    baseline = baseline_unlocked(parts)
    support: set[str] = set()
    remaining = [name for name, _families in CAPABILITIES]
    rows: list[dict[str, str]] = []

    def unlocked(support_names: Iterable[str]) -> int:
        families = set(BASELINE_FAMILIES)
        for name in support_names:
            families |= _capability_covered(name)
        return sum(1 for row in parts if covered(part_family_set(row), families))

    def add_row(step: int, capability: str, names: list[str]) -> None:
        count = unlocked(names)
        gain = max(0, count - baseline)
        upper = baseline_exact + gain
        rows.append(
            {
                "step": str(step),
                "capability": capability,
                "families_covered": ";".join(
                    family
                    for family in FAMILY_ORDER
                    if family in BASELINE_FAMILIES
                    or any(family in _capability_covered(name) for name in names)
                ),
                "supported_capabilities": ";".join(names),
                "parts_surface_unlocked": str(count),
                "newly_unlocked": str(count - (baseline if step == 0 else int(rows[-1]["parts_surface_unlocked"]))),
                "gain_upper_bound": str(gain),
                "upper_bound_exact_valid": str(upper),
                "pct_of_closed_shell_992": f"{upper / closed_shell * 100.0:.4f}" if closed_shell else "0.0000",
                "pct_of_all_dev_1381": f"{upper / all_dev * 100.0:.4f}" if all_dev else "0.0000",
            }
        )

    add_row(0, "baseline", [])
    step = 0
    while remaining:
        step += 1
        best = max(
            remaining,
            key=lambda name: (
                unlocked([*support, name]),
                -remaining.index(name),
            ),
        )
        support.add(best)
        remaining.remove(best)
        add_row(step, best, [name for name in support])
    return rows


def build_per_part_rows(parts: Sequence[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for part in sorted(parts, key=lambda row: row["sha256"]):
        counts = part.get("family_counts") or {}
        areas = part.get("family_area_mm2") or {}
        total = float(part.get("total_area_mm2") or 0.0)
        rejected = float(part.get("rejected_area_mm2") or 0.0)
        families = part_family_set(part)
        best = ""
        if counts:
            best = max(
                FAMILY_ORDER,
                key=lambda family: (
                    float(areas.get(family, 0.0)),
                    -FAMILY_ORDER.index(family),
                ),
            )
            if counts.get(best, 0) == 0:
                best = ""
        rows.append(
            {
                "sha256": part["sha256"],
                "ceiling_class": part.get("ceiling_class", ""),
                "wave4_cause": part.get("wave4_cause", ""),
                "status": part.get("status", ""),
                "closed_restriction": part.get("closed_restriction", ""),
                "n_groups": str(part.get("n_groups", "")),
                "n_refined_groups": str(part.get("n_refined_groups", "")),
                "n_rejected_all": str(part.get("n_rejected_all", "")),
                "n_rejected_closed": str(part.get("n_rejected_closed", "")),
                "n_solid_components": str(part.get("n_solid_components", "")),
                "rejected_area_mm2": f"{rejected:.6f}",
                "total_area_mm2": f"{total:.6f}",
                "rejected_area_share": f"{(rejected / total if total else 0.0):.6f}",
                "families": ";".join(
                    family for family in FAMILIES if family in families
                ),
                "best_family": best,
                "family_counts": _encode_family_map(
                    {family: float(count) for family, count in counts.items()}
                ),
                "family_area_mm2": _encode_family_map(areas, digits=6),
                "ambiguous_faces": str(part.get("ambiguous_faces", 0)),
                "none_faces": str(part.get("none_faces", 0)),
                "blocked_regardless": "1" if families & set(BSPLINE_CLASS) else "0",
                "elapsed_s": f"{float(part.get('elapsed_s') or 0.0):.3f}",
                "detail": part.get("detail", ""),
            }
        )
    return rows


def build_family_rows(parts: Sequence[dict[str, Any]]) -> list[dict[str, str]]:
    faces = {family: 0 for family in FAMILIES}
    area = {family: 0.0 for family in FAMILIES}
    present: dict[str, int] = {family: 0 for family in FAMILIES}
    for part in parts:
        counts = part.get("family_counts") or {}
        areas = part.get("family_area_mm2") or {}
        for family in FAMILIES:
            faces[family] += int(counts.get(family, 0))
            area[family] += float(areas.get(family, 0.0))
            if int(counts.get(family, 0)) > 0:
                present[family] += 1
    total_area = sum(area.values())
    baseline = baseline_unlocked(parts)
    rows: list[dict[str, str]] = []
    for family in FAMILIES:
        alone = single_family_unlocked(parts, family)
        rows.append(
            {
                "family": family,
                "class": FAMILY_CLASS[family],
                "n_faces": str(faces[family]),
                "n_parts": str(present[family]),
                "parts_unlocked_alone": str(alone),
                "marginal_unlocked": str(max(0, alone - baseline)),
                "area_mm2": f"{area[family]:.6f}",
                "area_share_pct": f"{(area[family] / total_area * 100.0 if total_area else 0.0):.4f}",
            }
        )
    return rows


def write_csv(path: Path, header: Sequence[str], rows: Sequence[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _wave4_denominators(parts_csv: Path) -> tuple[int, int, int]:
    with parts_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    all_dev = len(rows)
    closed = sum(1 for row in rows if row.get("ceiling_class") != "no_closed_shell")
    exact = sum(1 for row in rows if row.get("status") == "exact_ok")
    return exact, closed, all_dev


def build(
    *,
    parts_jsonl: Path,
    parts_csv: Path,
    out_per_part: Path,
    out_families: Path,
    out_greedy: Path,
) -> int:
    parts = [row for row in read_jsonl(parts_jsonl) if row.get("kind") == "part"]
    if not parts:
        print(f"build: no part rows in {parts_jsonl}", file=sys.stderr)
        return 1
    baseline_exact, closed_shell, all_dev = _wave4_denominators(parts_csv)
    write_csv(out_per_part, PER_PART_HEADER, build_per_part_rows(parts))
    write_csv(out_families, FAMILIES_HEADER, build_family_rows(parts))
    write_csv(
        out_greedy,
        GREEDY_HEADER,
        greedy_curve(
            parts,
            baseline_exact=baseline_exact,
            closed_shell=closed_shell,
            all_dev=all_dev,
        ),
    )
    print(
        f"build: {len(parts)} parts -> {out_per_part.name}, "
        f"{out_families.name}, {out_greedy.name}",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Synthetic fitter self-test (no corpus)
# ---------------------------------------------------------------------------


def _linspace(start: float, stop: float, count: int) -> list[float]:
    return [start + (stop - start) * i / (count - 1) for i in range(count)]


def _grid_mesh(
    fn: Any, us: Sequence[float], vs: Sequence[float]
) -> list[Triangle3]:
    grid = [[fn(u, v) for v in vs] for u in us]
    triangles: list[Triangle3] = []
    for i in range(len(us) - 1):
        for j in range(len(vs) - 1):
            p00, p10 = grid[i][j], grid[i + 1][j]
            p11, p01 = grid[i + 1][j + 1], grid[i][j + 1]
            triangles.append((p00, p10, p11))
            triangles.append((p00, p11, p01))
    return triangles


def _selftest_cases() -> list[tuple[str, list[Triangle3], str]]:
    import math as _math

    cases: list[tuple[str, list[Triangle3], str]] = []

    cases.append(
        (
            "plane",
            _grid_mesh(
                lambda u, v: (u, v, 0.0),
                _linspace(-5, 5, 9),
                _linspace(-5, 5, 9),
            ),
            "plane",
        )
    )
    radius = 5.0
    cases.append(
        (
            "cylinder",
            _grid_mesh(
                lambda u, v: (
                    radius * _math.cos(u),
                    radius * _math.sin(u),
                    v,
                ),
                _linspace(0.0, _math.pi, 17),
                _linspace(-5, 5, 9),
            ),
            "cylinder",
        )
    )
    semi = _math.radians(30.0)
    cases.append(
        (
            "cone",
            _grid_mesh(
                lambda u, h: (
                    (2.0 + _math.tan(semi) * h) * _math.cos(u),
                    (2.0 + _math.tan(semi) * h) * _math.sin(u),
                    h,
                ),
                _linspace(0.0, 2 * _math.pi, 17),
                _linspace(0.0, 6.0, 9),
            ),
            "cone",
        )
    )
    sphere_radius = 5.0
    cases.append(
        (
            "sphere",
            _grid_mesh(
                lambda theta, phi: (
                    sphere_radius * _math.sin(theta) * _math.cos(phi),
                    sphere_radius * _math.sin(theta) * _math.sin(phi),
                    sphere_radius * _math.cos(theta),
                ),
                _linspace(0.3, 1.2, 9),
                _linspace(0.0, 2 * _math.pi, 17),
            ),
            "sphere",
        )
    )
    major, minor = 10.0, 3.0
    cases.append(
        (
            "torus",
            _grid_mesh(
                lambda phi, theta: (
                    (major + minor * _math.cos(theta)) * _math.cos(phi),
                    (major + minor * _math.cos(theta)) * _math.sin(phi),
                    minor * _math.sin(theta),
                ),
                _linspace(0.0, _math.pi, 13),
                _linspace(0.0, 2 * _math.pi, 13),
            ),
            "torus",
        )
    )
    a_axis, b_axis = 1.0, 2.0
    cases.append(
        (
            "revolution",
            _grid_mesh(
                lambda theta, phi: (
                    a_axis * _math.sin(theta) * _math.cos(phi),
                    a_axis * _math.sin(theta) * _math.sin(phi),
                    b_axis * _math.cos(theta),
                ),
                _linspace(0.55, 0.75, 7),
                _linspace(0.0, 2 * _math.pi, 17),
            ),
            "revolution",
        )
    )
    cases.append(
        (
            "freeform",
            _grid_mesh(
                lambda u, v: (u, v, 0.5 * _math.sin(u) * _math.cos(v)),
                _linspace(-1.0, 1.0, 9),
                _linspace(-1.0, 1.0, 9),
            ),
            "bspline",
        )
    )
    return cases


def selftest() -> list[str]:
    failures: list[str] = []
    for name, triangles, expected in _selftest_cases():
        row = classify_face(triangles)
        if row["best_family"] != expected:
            failures.append(
                f"selftest {name}: best {row['best_family']!r} != {expected!r} "
                f"(closest {row['closest_family']} {row['closest_max_mm']:.3e}, "
                f"fits {row['fits']})"
            )
    return failures


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="diag_unfitted_faces",
        description=(
            "Which surface family do the rejected face groups need? (dyn-27)"
        ),
    )
    parser.add_argument("--selftest", action="store_true", help="synthetic fits only")
    parser.add_argument("--build", action="store_true", help="CSVs from the JSONL")
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS_CSV)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--part-timeout-s", type=float, default=120.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="first N parts only")
    parser.add_argument("--parts-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument(
        "--out-per-part",
        type=Path,
        default=DATA / "unfitted-faces-per-part.csv",
    )
    parser.add_argument(
        "--out-families",
        type=Path,
        default=DATA / "unfitted-faces-families.csv",
    )
    parser.add_argument(
        "--out-greedy",
        type=Path,
        default=DATA / "unfitted-faces-greedy-curve.csv",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.selftest:
        failures = selftest()
        if failures:
            for failure in failures:
                print(f"selftest FAIL: {failure}")
            return 1
        print("selftest ok")
        return 0
    if args.build:
        return build(
            parts_jsonl=args.parts_jsonl,
            parts_csv=args.parts_csv,
            out_per_part=args.out_per_part,
            out_families=args.out_families,
            out_greedy=args.out_greedy,
        )
    return run(
        parts_csv=args.parts_csv,
        corpus_root=args.corpus_root,
        out_jsonl=args.out_jsonl,
        batch_size=max(1, args.batch_size),
        part_timeout_s=args.part_timeout_s if args.part_timeout_s > 0 else None,
        resume=args.resume,
        limit=max(0, args.limit),
    )


if __name__ == "__main__":
    raise SystemExit(main())
