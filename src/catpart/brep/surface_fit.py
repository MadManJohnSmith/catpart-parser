"""Exact plane / cylinder fitting over decoded face-group tessellations (cp-04).

The fitter turns triangle soups carried by :class:`FaceGroup` records into
the analytic ``PLANE`` / ``CYLINDRICAL_SURFACE`` parameters that the exact
STEP writer (``exact_solid.py``) emits.  The unit of work is one face group:
the vertices of its triangles, with duplicated positions collapsed.

Numerical design (the corpus reaches ``|X| ~ 5000 mm`` where a naive
``x**2`` normal-equation cancellation destroys the last five digits):

- every fit runs on points CENTERED at the group centroid in ``float64``;
  only the final ``origin`` / ``radius`` are translated back;
- the plane normal is the smallest eigenvector of the area-weighted point
  covariance (Jacobi 3x3) and is oriented by the triangle winding;
- a cylinder axis is seeded from the area-squared Gram matrix
  ``G = sum c c^T`` (``c`` = triangle cross), from neighbour plane normals
  and their pairwise crosses (the 30 degree fillet rescue), and from
  decoded ``33 37`` circle records; each seed is refined by a
  five-parameter Levenberg-Marquardt fit ``(dtheta1, dtheta2, du1, du2, R)``
  with a numerically differentiated Jacobian and per-parameter damping;
- the linear stages use the compact ``_jacobi_eigen`` / ``_solve_linear``
  helpers below (stdlib only, see ``tests/test_import_hygiene.py``).

Anti-false-positive guards are explicit: a cylinder must fit inside
``tol_mm``, have ``1e-4 < R <= 50 * bbox_diag``, subtend a non-zero angle,
and strictly beat the best plane unless the plane misses ``tol_mm``.  A
decoded ``33 37`` circle can promote a matching cylinder from ``fitted`` to
``decoded`` (``curve_confirmed=True``) only when the circle parameters still
reproduce every vertex inside ``tol_mm``.

``refine_face_groups`` wraps the two primitives: a plane pass, a cylinder
pass with neighbour seeds, a record-local sub-split only on groups that fit
neither and contain a dihedral edge above ``split_angle_deg``, and an
optional co-surface merge of adjacent groups whose refit still meets
``tol_mm``.  The module is deliberately shaped for cp-05's quadric
extensions: a new entity only needs another ``fit_*_group`` and one more
branch in the per-group pass.
"""

from __future__ import annotations

import dataclasses
import math

try:  # cp-00 owns exact_types.py; worktrees may merge in either order.
    from .exact_types import (
        ALLOWED_ENTITIES,
        FACE_GROUP_PROVENANCES,
        SURFACE_PROVENANCES,
        FaceGroup,
        FaceSurface,
    )
except ImportError:  # pragma: no cover - exercised until cp-00 lands.
    ALLOWED_ENTITIES = (
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    )
    FACE_GROUP_PROVENANCES = frozenset(
        {"record", "record-merged", "record-subsplit", "segmented"}
    )
    SURFACE_PROVENANCES = frozenset({"decoded", "fitted"})

    @dataclasses.dataclass(frozen=True)
    class FaceGroup:
        """Fallback of the cp-00 contract (identical field names)."""

        face_id: object
        component_id: object
        triangles: tuple[object, ...]
        provenance: str
        stored_normal: tuple[float, float, float] | None = None
        source_marker: object | None = None
        source_offset: object | None = None
        rgb: object | None = None

    @dataclasses.dataclass(frozen=True)
    class FaceSurface:
        """Fallback of the cp-00 contract (identical field names)."""

        entity: str
        params: dict[str, object]
        same_sense: bool
        provenance: str
        rms_mm: float
        max_mm: float
        curve_confirmed: bool = False


__all__ = [
    "ALLOWED_ENTITIES",
    "FACE_GROUP_PROVENANCES",
    "SURFACE_PROVENANCES",
    "FaceGroup",
    "FaceSurface",
    "fit_plane_group",
    "fit_cylinder_group",
    "refine_face_groups",
]

Point3 = tuple[float, float, float]

#: Absolute vertex-to-surface tolerance for the fitted primitives.
TOL_MM = 1e-3
#: A stored/decoded normal is only trusted within this angular distance.
STORED_NORMAL_ANGLE = 1e-5
#: Stored-normal residual budget: ``max(1e-4, 5e-7 * coord_mag)``, capped by TOL_MM.
STORED_NORMAL_ABS = 1e-4
STORED_NORMAL_REL = 5e-7

CYL_MIN_RADIUS = 1e-4
CYL_MAX_RADIUS_FACTOR = 50.0
CYL_PLANE_RMS_RATIO = 0.5
CYL_MIN_SPAN_RAD = 1e-3

CIRCLE_AXIS_ANGLE = 1e-4
CIRCLE_CENTER_MM = 1e-3
CIRCLE_RADIUS_MM = 1e-3

MERGE_ANGLE = 1e-4
MERGE_OFFSET_MM = 1e-3

LM_MAX_ITERATIONS = 80
LM_MAX_RETRIES = 12
LM_INITIAL_DAMPING = 1e-3
LM_MAX_DAMPING = 1e12
LM_MIN_DAMPING = 1e-12


# --------------------------------------------------------------------------
# Small float64 vector helpers
# --------------------------------------------------------------------------


def _dot(a: Point3, b: Point3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Point3, b: Point3) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Point3, b: Point3) -> Point3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: Point3, k: float) -> Point3:
    return (a[0] * k, a[1] * k, a[2] * k)


def _cross(a: Point3, b: Point3) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: Point3) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Point3, *, eps: float = 0.0) -> Point3 | None:
    n = _norm(a)
    if n <= eps:
        return None
    return (a[0] / n, a[1] / n, a[2] / n)


def _point(value: object) -> Point3:
    return (float(value[0]), float(value[1]), float(value[2]))  # type: ignore[index]


def _position(vertices: object, ref: object) -> Point3:
    if isinstance(ref, int) and not isinstance(ref, bool):
        return _point(vertices[ref])  # type: ignore[index]
    return _point(ref)


def _ref_key(ref: object) -> object:
    if isinstance(ref, int) and not isinstance(ref, bool):
        return ref
    if isinstance(ref, (tuple, list)):
        return tuple(float(x) for x in ref)
    return ref


def _group_triangles(
    vertices: object, group: FaceGroup
) -> tuple[list[tuple[Point3, Point3, Point3]], list[tuple[object, ...]]]:
    """Resolve a group's triangles to positions and topology-safe edge keys."""

    positions: list[tuple[Point3, Point3, Point3]] = []
    refs: list[tuple[object, ...]] = []
    for triangle in group.triangles:
        if len(triangle) != 3:  # type: ignore[arg-type]
            continue
        corners = tuple(_position(vertices, ref) for ref in triangle)  # type: ignore[arg-type]
        positions.append((corners[0], corners[1], corners[2]))
        refs.append(tuple(_ref_key(ref) for ref in triangle))  # type: ignore[arg-type]
    return positions, refs


def _triangle_cross(triangle: tuple[Point3, Point3, Point3]) -> Point3:
    a, b, c = triangle
    return _cross(_sub(b, a), _sub(c, a))


def _unique_points(triangles: list[tuple[Point3, Point3, Point3]]) -> list[Point3]:
    seen: set[Point3] = set()
    points: list[Point3] = []
    for triangle in triangles:
        for point in triangle:
            if point in seen:
                continue
            seen.add(point)
            points.append(point)
    return points


def _centroid(points: list[Point3]) -> Point3:
    n = float(len(points))
    return (
        sum(p[0] for p in points) / n,
        sum(p[1] for p in points) / n,
        sum(p[2] for p in points) / n,
    )


def _bbox_diagonal(points: list[Point3]) -> float:
    lo = [min(p[i] for p in points) for i in range(3)]
    hi = [max(p[i] for p in points) for i in range(3)]
    return _norm(_sub((hi[0], hi[1], hi[2]), (lo[0], lo[1], lo[2])))


def _coord_magnitude(points: list[Point3]) -> float:
    return max(abs(coordinate) for p in points for coordinate in p)


def _max_abs(values: list[float]) -> float:
    return max((abs(value) for value in values), default=0.0)


def _rms(values: list[float]) -> float:
    if not values:
        return 0.0
    return math.sqrt(sum(value * value for value in values) / len(values))


def _perp_basis(axis: Point3) -> tuple[Point3, Point3] | None:
    """A right-handed orthonormal pair ``(e1, e2)`` with ``e1 x e2 == axis``."""

    a = _unit(axis)
    if a is None:
        return None
    if abs(a[0]) < 0.9:
        reference: Point3 = (1.0, 0.0, 0.0)
    elif abs(a[1]) < 0.9:
        reference = (0.0, 1.0, 0.0)
    else:
        reference = (0.0, 0.0, 1.0)
    e1 = _unit(_cross(a, reference))
    if e1 is None:
        return None
    e2 = _cross(a, e1)
    return e1, e2


# --------------------------------------------------------------------------
# Compact dense linear algebra (stdlib only, float64)
# --------------------------------------------------------------------------


def _jacobi_eigen(matrix: list[list[float]]) -> list[tuple[float, Point3]]:
    """Eigenpairs of a symmetric 3x3 matrix, ascending by eigenvalue.

    Cyclic Jacobi rotations on a copy of the matrix and the identity; the
    returned eigenvectors are the columns of the accumulated rotation.
    """

    a = [list(row) for row in matrix]
    v = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    scale = abs(a[0][0]) + abs(a[1][1]) + abs(a[2][2])
    threshold = 1e-15 * max(scale, 1e-300)
    for _ in range(64):
        off = abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2])
        if off <= threshold:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            apq = a[p][q]
            if abs(apq) <= threshold:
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
    eigenpairs = [
        (a[i][i], (v[0][i], v[1][i], v[2][i])) for i in range(3)
    ]
    eigenpairs.sort(key=lambda pair: pair[0])
    return eigenpairs


def _smallest_eigenvector(matrix: list[list[float]]) -> Point3 | None:
    eigenpairs = _jacobi_eigen(matrix)
    if not eigenpairs:
        return None
    return _unit(eigenpairs[0][1], eps=0.0)


def _solve_linear(matrix: list[list[float]], rhs: list[float]) -> list[float] | None:
    """Gaussian elimination with partial pivoting (small dense systems)."""

    n = len(rhs)
    if n == 0 or len(matrix) != n:
        return None
    augmented = [list(matrix[i]) + [rhs[i]] for i in range(n)]
    scale = max(
        (abs(augmented[i][j]) for i in range(n) for j in range(n)),
        default=0.0,
    )
    floor = 1e-14 * max(scale, 1e-300)
    for column in range(n):
        pivot_row = max(range(column, n), key=lambda row: abs(augmented[row][column]))
        pivot = augmented[pivot_row][column]
        if abs(pivot) <= floor:
            return None
        if pivot_row != column:
            augmented[column], augmented[pivot_row] = (
                augmented[pivot_row],
                augmented[column],
            )
        inverse = 1.0 / pivot
        for j in range(column, n + 1):
            augmented[column][j] *= inverse
        for row in range(n):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0.0:
                continue
            for j in range(column, n + 1):
                augmented[row][j] -= factor * augmented[column][j]
    return [augmented[i][n] for i in range(n)]


# --------------------------------------------------------------------------
# Plane fit
# --------------------------------------------------------------------------


def _plane_geometry(
    points: list[Point3], triangles: list[tuple[Point3, Point3, Point3]]
) -> tuple[Point3, Point3, float, float] | None:
    """PCA plane through the centroid: ``(normal, origin, rms, max)``."""

    if len(points) < 3:
        return None
    centroid = _centroid(points)
    covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    weight_sum = 0.0
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        area = 0.5 * _norm(cross)
        if area <= 0.0:
            continue
        weight = area / 3.0
        for point in triangle:
            delta = _sub(point, centroid)
            for i in range(3):
                for j in range(i, 3):
                    covariance[i][j] += weight * delta[i] * delta[j]
        weight_sum += area
    if weight_sum <= 0.0:
        inverse_n = 1.0 / len(points)
        for point in points:
            delta = _sub(point, centroid)
            for i in range(3):
                for j in range(i, 3):
                    covariance[i][j] += inverse_n * delta[i] * delta[j]
    for i in range(3):
        for j in range(i):
            covariance[i][j] = covariance[j][i]

    normal = _smallest_eigenvector(covariance)
    if normal is None:
        return None

    winding = 0.0
    for triangle in triangles:
        winding += _dot(_triangle_cross(triangle), normal)
    if winding < 0.0:
        normal = _scale(normal, -1.0)

    offsets = [_dot(_sub(point, centroid), normal) for point in points]
    mean_offset = sum(offsets) / len(offsets)
    origin = _add(centroid, _scale(normal, mean_offset))
    residuals = [offset - mean_offset for offset in offsets]
    return normal, origin, _rms(residuals), _max_abs(residuals)


def _align_normal(candidate: Point3, reference: Point3) -> Point3:
    if _dot(candidate, reference) < 0.0:
        return _scale(candidate, -1.0)
    return candidate


def fit_plane_group(
    vertices: object, group: FaceGroup, *, tol_mm: float = TOL_MM
) -> FaceSurface | None:
    """Fit one face group to a plane, honoring a decoded ``stored_normal``.

    The centroid-centered PCA fit is the fallback; when ``group.stored_normal``
    is well formed, agrees with the fitted normal within
    :data:`STORED_NORMAL_ANGLE`, and reproduces every vertex within the
    stored-normal budget, the decoded normal is kept and the provenance is
    ``decoded``.  Otherwise a fitted plane is returned only when every
    vertex is within ``tol_mm``.
    """

    triangles, _refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    geometry = _plane_geometry(points, triangles)
    if geometry is None:
        return None
    normal, origin, rms_mm, max_mm = geometry
    centroid = _centroid(points)

    stored_normal = getattr(group, "stored_normal", None)
    if stored_normal is not None:
        stored = _unit(_point(stored_normal), eps=1e-6)
        if stored is not None:
            cosine = min(1.0, max(-1.0, abs(_dot(stored, normal))))
            angle = math.acos(cosine)
            if angle <= STORED_NORMAL_ANGLE:
                stored = _align_normal(stored, normal)
                offsets = [_dot(_sub(point, centroid), stored) for point in points]
                mean_offset = sum(offsets) / len(offsets)
                stored_origin = _add(centroid, _scale(stored, mean_offset))
                residuals = [offset - mean_offset for offset in offsets]
                stored_max = _max_abs(residuals)
                magnitude = _coord_magnitude(points)
                budget = min(
                    tol_mm,
                    max(STORED_NORMAL_ABS, STORED_NORMAL_REL * magnitude),
                )
                if stored_max <= budget:
                    return FaceSurface(
                        entity="PLANE",
                        params={"origin": stored_origin, "normal": stored},
                        same_sense=True,
                        provenance="decoded",
                        rms_mm=_rms(residuals),
                        max_mm=stored_max,
                    )

    if max_mm <= tol_mm:
        return FaceSurface(
            entity="PLANE",
            params={"origin": origin, "normal": normal},
            same_sense=True,
            provenance="fitted",
            rms_mm=rms_mm,
            max_mm=max_mm,
        )
    return None


# --------------------------------------------------------------------------
# Cylinder fit
# --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _CylinderFit:
    axis: Point3
    origin: Point3
    radius: float
    rms_mm: float
    max_mm: float
    span_rad: float
    same_sense: bool
    confirmed: bool
    decoded: bool


def _kasa_circle_2d(points: list[tuple[float, float]]) -> tuple[float, float, float] | None:
    """Algebraic Kasa circle fit in the centered projection plane."""

    n = float(len(points))
    if n < 3.0:
        return None
    su = sum(u for u, _v in points)
    sv = sum(v for _u, v in points)
    suu = sum(u * u for u, _v in points)
    svv = sum(v * v for _u, v in points)
    suv = sum(u * v for u, v in points)
    sss = sum((u * u + v * v) for u, v in points)
    suuu = sum(u * (u * u + v * v) for u, v in points)
    svvv = sum(v * (u * u + v * v) for u, v in points)
    matrix = [
        [suu, suv, su],
        [suv, svv, sv],
        [su, sv, n],
    ]
    solution = _solve_linear(matrix, [-suuu, -svvv, -sss])
    if solution is None:
        return None
    a, b, c = solution
    cu = -0.5 * a
    cv = -0.5 * b
    radius_squared = cu * cu + cv * cv - c
    if radius_squared <= 0.0:
        return None
    return cu, cv, math.sqrt(radius_squared)


def _cylinder_residuals(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> tuple[list[float], Point3, Point3] | None:
    """LM residual block for ``params = (theta1, theta2, u1, u2, radius)``."""

    theta1, theta2, u1, u2, radius = params
    axis = _unit(
        (
            base_axis[0] + theta1 * e1[0] + theta2 * e2[0],
            base_axis[1] + theta1 * e1[1] + theta2 * e2[1],
            base_axis[2] + theta1 * e1[2] + theta2 * e2[2],
        )
    )
    if axis is None:
        return None
    center = (u1 * e1[0] + u2 * e2[0], u1 * e1[1] + u2 * e2[1], u1 * e1[2] + u2 * e2[2])
    residuals: list[float] = []
    for point in centered:
        delta = _sub(point, center)
        axial = _dot(delta, axis)
        radial = _sub(delta, _scale(axis, axial))
        residuals.append(_norm(radial) - radius)
    return residuals, axis, center


def _cylinder_cost(residuals: list[float]) -> float:
    return sum(value * value for value in residuals)


def _numeric_jacobian(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
    steps: list[float],
) -> list[list[float]] | None:
    n = len(centered)
    jacobian = [[0.0] * 5 for _ in range(n)]
    for column in range(5):
        step = steps[column]
        high = list(params)
        low = list(params)
        high[column] += step
        low[column] -= step
        high_block = _cylinder_residuals(centered, base_axis, e1, e2, high)
        low_block = _cylinder_residuals(centered, base_axis, e1, e2, low)
        if high_block is None or low_block is None:
            return None
        high_residuals = high_block[0]
        low_residuals = low_block[0]
        inverse = 1.0 / (2.0 * step)
        for row in range(n):
            jacobian[row][column] = (high_residuals[row] - low_residuals[row]) * inverse
    return jacobian


def _levenberg_marquardt(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    initial: list[float],
    length_step: float,
) -> tuple[list[float], list[float], Point3, Point3] | None:
    """Five-parameter LM over ``(theta1, theta2, u1, u2, R)``."""

    block = _cylinder_residuals(centered, base_axis, e1, e2, initial)
    if block is None:
        return None
    residuals, axis, center = block
    cost = _cylinder_cost(residuals)
    params = list(initial)
    steps = [1e-7, 1e-7, length_step, length_step, length_step]
    damping = LM_INITIAL_DAMPING
    n = len(centered)
    for _ in range(LM_MAX_ITERATIONS):
        jacobian = _numeric_jacobian(
            centered, base_axis, e1, e2, params, steps
        )
        if jacobian is None:
            break
        normal = [[0.0] * 5 for _ in range(5)]
        gradient = [0.0] * 5
        for row in range(n):
            residual = residuals[row]
            row_values = jacobian[row]
            for i in range(5):
                gradient[i] += row_values[i] * residual
                for j in range(i, 5):
                    normal[i][j] += row_values[i] * row_values[j]
        for i in range(5):
            for j in range(i):
                normal[i][j] = normal[j][i]
        if max((abs(value) for value in gradient), default=0.0) <= 1e-15 * max(
            cost, 1.0
        ):
            break
        accepted = False
        for _attempt in range(LM_MAX_RETRIES):
            damped = [list(row) for row in normal]
            for i in range(5):
                damped[i][i] += damping * (normal[i][i] + 1e-15)
            delta = _solve_linear(damped, [-value for value in gradient])
            if delta is None:
                damping = min(LM_MAX_DAMPING, damping * 10.0)
                continue
            if math.sqrt(sum(value * value for value in delta)) <= 1e-15 * max(
                1.0, length_step
            ):
                return params, residuals, axis, center
            trial = [params[i] + delta[i] for i in range(5)]
            trial_block = _cylinder_residuals(centered, base_axis, e1, e2, trial)
            if trial_block is None:
                damping = min(LM_MAX_DAMPING, damping * 10.0)
                continue
            trial_residuals, trial_axis, trial_center = trial_block
            trial_cost = _cylinder_cost(trial_residuals)
            if trial_cost < cost:
                params = trial
                residuals = trial_residuals
                axis = trial_axis
                center = trial_center
                cost = trial_cost
                damping = max(LM_MIN_DAMPING, damping * 0.1)
                accepted = True
                break
            damping = min(LM_MAX_DAMPING, damping * 10.0)
        if not accepted:
            break
    return params, residuals, axis, center


def _angular_span(centered: list[Point3], axis: Point3, center: Point3) -> float:
    frame = _perp_basis(axis)
    if frame is None:
        return 0.0
    e1, e2 = frame
    angles: list[float] = []
    for point in centered:
        delta = _sub(point, center)
        radial = _sub(delta, _scale(axis, _dot(delta, axis)))
        angles.append(math.atan2(_dot(radial, e2), _dot(radial, e1)))
    if len(angles) < 2:
        return 0.0
    angles.sort()
    gaps = [angles[i + 1] - angles[i] for i in range(len(angles) - 1)]
    wrap_gap = 2.0 * math.pi - (angles[-1] - angles[0])
    return max(0.0, 2.0 * math.pi - max(max(gaps, default=0.0), wrap_gap))


def _same_sense(
    triangles: list[tuple[Point3, Point3, Point3]],
    axis: Point3,
    center: Point3,
    centroid: Point3,
) -> bool:
    score = 0.0
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        magnitude = _norm(cross)
        if magnitude <= 0.0:
            continue
        centroid_triangle = _scale(
            _add(_add(triangle[0], triangle[1]), triangle[2]), 1.0 / 3.0
        )
        delta = _sub(_sub(centroid_triangle, centroid), center)
        radial = _sub(delta, _scale(axis, _dot(delta, axis)))
        radial_norm = _norm(radial)
        if radial_norm <= 0.0:
            continue
        score += _dot(cross, radial) / radial_norm
    return score >= 0.0


def _cylinder_candidate(
    centered: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    seed_axis: Point3,
    centroid: Point3,
) -> _CylinderFit | None:
    """Refine one seed axis into a candidate cylinder in centered coordinates."""

    frame = _perp_basis(seed_axis)
    if frame is None:
        return None
    base_axis = _unit(seed_axis)
    if base_axis is None:
        return None
    e1, e2 = frame
    projected = [(_dot(point, e1), _dot(point, e2)) for point in centered]
    kasa = _kasa_circle_2d(projected)
    if kasa is None:
        return None
    u0, v0, r0 = kasa
    if r0 <= 0.0 or not math.isfinite(r0):
        return None
    length_scale = max(1.0, abs(u0), abs(v0), r0)
    length_step = 1e-7 * length_scale
    refined = _levenberg_marquardt(
        centered,
        base_axis,
        e1,
        e2,
        [0.0, 0.0, u0, v0, r0],
        length_step,
    )
    if refined is None:
        return None
    params, residuals, axis, center = refined
    radius = params[4]
    if not math.isfinite(radius) or radius <= CYL_MIN_RADIUS:
        return None
    max_mm = _max_abs(residuals)
    rms_mm = _rms(residuals)
    span = _angular_span(centered, axis, center)
    mean_axial = sum(_dot(point, axis) for point in centered) / len(centered)
    return _CylinderFit(
        axis=axis,
        origin=_add(center, _scale(axis, mean_axial)),
        radius=radius,
        rms_mm=rms_mm,
        max_mm=max_mm,
        span_rad=span,
        same_sense=_same_sense(triangles, axis, center, centroid),
        confirmed=False,
        decoded=False,
    )


def _coerce_axis(value: object) -> Point3 | None:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("axis", "normal", "direction"):
            if value.get(key) is not None:
                return _unit(_point(value[key]))
        return None
    params = getattr(value, "params", None)
    if isinstance(params, dict):
        for key in ("axis", "normal"):
            if params.get(key) is not None:
                return _unit(_point(params[key]))
    for attribute in ("axis", "normal"):
        candidate = getattr(value, attribute, None)
        if candidate is not None:
            return _unit(_point(candidate))
    if isinstance(value, (tuple, list)) and len(value) == 3:
        return _unit(_point(value))
    return None


def _circle_fields(
    circle: object,
) -> tuple[Point3, Point3 | None, float] | None:
    if isinstance(circle, dict):
        center = circle.get("center")
        axis = circle.get("normal") or circle.get("axis")
        radius = circle.get("radius")
    else:
        center = getattr(circle, "center", None)
        axis = getattr(circle, "normal", getattr(circle, "axis", None))
        radius = getattr(circle, "radius", None)
    if center is None or radius is None:
        return None
    try:
        center_point = _point(center)
        radius_value = float(radius)
    except (TypeError, ValueError, IndexError):
        return None
    if not math.isfinite(radius_value) or radius_value <= 0.0:
        return None
    axis_point = _coerce_axis(axis) if axis is not None else None
    return center_point, axis_point, radius_value


def _circle_confirmation(
    circles: object,
    centroid: Point3,
    axis: Point3,
    origin: Point3,
    radius: float,
    centered: list[Point3],
    tol_mm: float,
) -> tuple[bool, bool]:
    """``(confirmed, decoded)`` against the decoded circle records.

    All arguments are in the group-centered frame; ``centroid`` translates
    the global circle center into that frame.
    """

    confirmed = False
    decoded = False
    for circle in circles:  # type: ignore[union-attr]
        fields = _circle_fields(circle)
        if fields is None:
            continue
        center_global, circle_axis, circle_radius = fields
        center = _sub(center_global, centroid)
        if circle_axis is not None:
            cosine = min(1.0, max(-1.0, abs(_dot(axis, circle_axis))))
            if math.acos(cosine) > CIRCLE_AXIS_ANGLE:
                continue
        delta = _sub(center, origin)
        perpendicular = _sub(delta, _scale(axis, _dot(delta, axis)))
        if _norm(perpendicular) > CIRCLE_CENTER_MM:
            continue
        if abs(circle_radius - radius) > CIRCLE_RADIUS_MM:
            continue
        confirmed = True
        circle_direction = circle_axis if circle_axis is not None else axis
        residuals: list[float] = []
        for point in centered:
            delta_point = _sub(point, center)
            axial = _dot(delta_point, circle_direction)
            radial = _sub(delta_point, _scale(circle_direction, axial))
            residuals.append(_norm(radial) - circle_radius)
        if _max_abs(residuals) <= tol_mm:
            decoded = True
    return confirmed, decoded


def fit_cylinder_group(
    vertices: object,
    group: FaceGroup,
    *,
    neighbor_axes: object = (),
    circles: object = (),
    tol_mm: float = TOL_MM,
) -> FaceSurface | None:
    """Fit one face group to a cylinder, with neighbor and circle seeds.

    Seed axes come from the area-squared Gram matrix of the triangle
    crosses, from ``neighbor_axes`` (and their pairwise crosses), and from
    the axes of decoded circle records.  Every candidate is refined by the
    five-parameter LM and must pass the radius / residual / plane-improvement
    guards; a decoded circle match can promote the winner to ``decoded``.
    """

    triangles, _refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < 3:
        return None
    centroid = _centroid(points)
    centered = [_sub(point, centroid) for point in points]
    diagonal = _bbox_diagonal(points)
    if diagonal <= 0.0:
        return None

    plane_geometry = _plane_geometry(points, triangles)
    plane_fits = plane_geometry is not None and plane_geometry[3] <= tol_mm
    plane_rms = plane_geometry[2] if plane_geometry is not None else math.inf

    seeds: list[Point3] = []

    def add_seed(candidate: object) -> None:
        axis = _coerce_axis(candidate)
        if axis is None:
            return
        for existing in seeds:
            if abs(_dot(existing, axis)) >= 1.0 - 1e-12:
                return
        seeds.append(axis)

    gram = [[0.0, 0.0, 0.0] for _ in range(3)]
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        for i in range(3):
            for j in range(i, 3):
                gram[i][j] += cross[i] * cross[j]
    for i in range(3):
        for j in range(i):
            gram[i][j] = gram[j][i]
    gram_axis = _smallest_eigenvector(gram)
    add_seed(gram_axis)

    neighbor_normals: list[Point3] = []
    for entry in neighbor_axes:  # type: ignore[union-attr]
        axis = _coerce_axis(entry)
        if axis is None:
            continue
        add_seed(axis)
        neighbor_normals.append(axis)
    for i in range(len(neighbor_normals)):
        for j in range(i + 1, len(neighbor_normals)):
            cross = _cross(neighbor_normals[i], neighbor_normals[j])
            axis = _unit(cross, eps=1e-12)
            if axis is not None:
                add_seed(axis)

    for circle in circles:  # type: ignore[union-attr]
        fields = _circle_fields(circle)
        if fields is not None and fields[1] is not None:
            add_seed(fields[1])

    candidates: list[_CylinderFit] = []
    for seed in seeds:
        candidate = _cylinder_candidate(centered, triangles, seed, centroid)
        if candidate is None:
            continue
        if candidate.radius > CYL_MAX_RADIUS_FACTOR * diagonal:
            continue
        if candidate.max_mm > tol_mm:
            continue
        if plane_fits:
            if candidate.rms_mm >= CYL_PLANE_RMS_RATIO * plane_rms:
                continue
            if candidate.span_rad <= CYL_MIN_SPAN_RAD:
                continue
        confirmed, decoded = _circle_confirmation(
            circles,
            centroid,
            candidate.axis,
            candidate.origin,
            candidate.radius,
            centered,
            tol_mm,
        )
        candidates.append(
            dataclasses.replace(candidate, confirmed=confirmed, decoded=decoded)
        )

    if not candidates:
        return None
    candidates.sort(
        key=lambda candidate: (
            1 if candidate.decoded else 0,
            1 if candidate.confirmed else 0,
            -candidate.rms_mm,
            -candidate.max_mm,
        ),
        reverse=True,
    )
    winner = candidates[0]
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={
            "origin": _add(centroid, winner.origin),
            "axis": winner.axis,
            "radius": winner.radius,
        },
        same_sense=winner.same_sense,
        provenance="decoded" if winner.decoded else "fitted",
        rms_mm=winner.rms_mm,
        max_mm=winner.max_mm,
        curve_confirmed=winner.confirmed,
    )


# --------------------------------------------------------------------------
# Group refinement: adjacency, sub-split, co-surface merge
# --------------------------------------------------------------------------


def _triangle_edges(refs: tuple[object, ...]) -> tuple[tuple[object, object], ...]:
    return (
        tuple(sorted((refs[0], refs[1]), key=repr)),
        tuple(sorted((refs[1], refs[2]), key=repr)),
        tuple(sorted((refs[2], refs[0]), key=repr)),
    )


def _group_adjacency(groups: list[FaceGroup]) -> dict[int, set[int]]:
    owners: dict[tuple[object, object], set[int]] = {}
    for index, group in enumerate(groups):
        for triangle in group.triangles:
            if len(triangle) != 3:  # type: ignore[arg-type]
                continue
            refs = tuple(_ref_key(ref) for ref in triangle)  # type: ignore[arg-type]
            for edge in _triangle_edges(refs):
                owners.setdefault(edge, set()).add(index)
    adjacency: dict[int, set[int]] = {index: set() for index in range(len(groups))}
    for edge_owners in owners.values():
        if len(edge_owners) < 2:
            continue
        ordered = sorted(edge_owners)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                adjacency[ordered[i]].add(ordered[j])
                adjacency[ordered[j]].add(ordered[i])
    return adjacency


def _neighbor_axes(
    neighbors: set[int], surfaces: list[FaceSurface | None]
) -> list[Point3]:
    normals: list[Point3] = []
    for neighbor in sorted(neighbors):
        surface = surfaces[neighbor]
        if surface is None or surface.entity != "PLANE":
            continue
        normal = _coerce_axis(surface)
        if normal is None:
            continue
        if not any(abs(_dot(normal, existing)) >= 1.0 - 1e-12 for existing in normals):
            normals.append(normal)
    axes = list(normals)
    for i in range(len(normals)):
        for j in range(i + 1, len(normals)):
            axis = _unit(_cross(normals[i], normals[j]), eps=1e-12)
            if axis is None:
                continue
            if not any(abs(_dot(axis, existing)) >= 1.0 - 1e-12 for existing in axes):
                axes.append(axis)
    return axes


def _fit_all_groups(
    vertices: object,
    groups: list[FaceGroup],
    circles: object,
    tol_mm: float,
) -> tuple[list[FaceSurface | None], dict[int, set[int]]]:
    surfaces: list[FaceSurface | None] = [
        fit_plane_group(vertices, group, tol_mm=tol_mm) for group in groups
    ]
    adjacency = _group_adjacency(groups)
    for index, group in enumerate(groups):
        if surfaces[index] is not None:
            continue
        surfaces[index] = fit_cylinder_group(
            vertices,
            group,
            neighbor_axes=_neighbor_axes(adjacency[index], surfaces),
            circles=circles,
            tol_mm=tol_mm,
        )
    return surfaces, adjacency


def _triangle_normals(
    triangles: list[tuple[Point3, Point3, Point3]]
) -> list[Point3 | None]:
    normals: list[Point3 | None] = []
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        normals.append(_unit(cross, eps=0.0))
    return normals


def _split_components(
    triangles: list[tuple[Point3, Point3, Point3]],
    refs: list[tuple[object, ...]],
    split_radians: float,
) -> list[list[int]] | None:
    """Connected triangle components without crossing sharp internal edges."""

    normals = _triangle_normals(triangles)
    edge_owners: dict[tuple[object, object], list[int]] = {}
    for index, triangle_refs in enumerate(refs):
        for edge in _triangle_edges(triangle_refs):
            edge_owners.setdefault(edge, []).append(index)
    parent = list(range(len(triangles)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        root_left = find(left)
        root_right = find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    sharp = False
    for owners in edge_owners.values():
        if len(owners) < 2:
            continue
        for i in range(len(owners)):
            for j in range(i + 1, len(owners)):
                left, right = owners[i], owners[j]
                normal_left = normals[left]
                normal_right = normals[right]
                if normal_left is None or normal_right is None:
                    union(left, right)
                    continue
                cosine = min(1.0, max(-1.0, _dot(normal_left, normal_right)))
                angle = math.acos(cosine)
                if angle <= split_radians:
                    union(left, right)
                else:
                    sharp = True
    if not sharp:
        return None
    components: dict[int, list[int]] = {}
    for index in range(len(triangles)):
        components.setdefault(find(index), []).append(index)
    if len(components) < 2:
        return None
    return [sorted(component) for component in components.values()]


def _next_component_id(component_id: object, suffix: int, counter: list[int]) -> object:
    if isinstance(component_id, int) and not isinstance(component_id, bool):
        value = counter[0]
        counter[0] += 1
        return value
    return f"{component_id}.{suffix}"


def _merge_compatible(left: FaceSurface, right: FaceSurface) -> bool:
    if left.entity != right.entity or left.same_sense != right.same_sense:
        return False
    if left.entity == "PLANE":
        left_normal = _coerce_axis(left)
        right_normal = _coerce_axis(right)
        if left_normal is None or right_normal is None:
            return False
        if _dot(left_normal, right_normal) < math.cos(MERGE_ANGLE):
            return False
        left_offset = _dot(_point(left.params["origin"]), left_normal)
        right_offset = _dot(_point(right.params["origin"]), left_normal)
        return abs(left_offset - right_offset) <= MERGE_OFFSET_MM
    if left.entity == "CYLINDRICAL_SURFACE":
        left_axis = _coerce_axis(left)
        right_axis = _coerce_axis(right)
        if left_axis is None or right_axis is None:
            return False
        if abs(_dot(left_axis, right_axis)) < math.cos(MERGE_ANGLE):
            return False
        left_radius = float(left.params["radius"])  # type: ignore[arg-type]
        right_radius = float(right.params["radius"])  # type: ignore[arg-type]
        if abs(left_radius - right_radius) > MERGE_OFFSET_MM:
            return False
        delta = _sub(_point(right.params["origin"]), _point(left.params["origin"]))
        perpendicular = _sub(delta, _scale(left_axis, _dot(delta, left_axis)))
        return _norm(perpendicular) <= MERGE_OFFSET_MM
    return False


def _merge_groups(
    vertices: object,
    groups: list[FaceGroup],
    surfaces: list[FaceSurface | None],
    adjacency: dict[int, set[int]],
    circles: object,
    tol_mm: float,
) -> tuple[list[FaceGroup], list[FaceSurface | None], bool]:
    for left in range(len(groups)):
        left_surface = surfaces[left]
        if left_surface is None:
            continue
        for right in sorted(adjacency.get(left, set())):
            if right <= left:
                continue
            right_surface = surfaces[right]
            if right_surface is None:
                continue
            if not _merge_compatible(left_surface, right_surface):
                continue
            triangles = tuple(groups[left].triangles) + tuple(groups[right].triangles)
            merged_group = FaceGroup(
                face_id=groups[left].face_id,
                component_id=groups[left].component_id,
                triangles=triangles,
                provenance="record-merged",
                stored_normal=None,
                source_marker=groups[left].source_marker,
                source_offset=groups[left].source_offset,
                rgb=groups[left].rgb,
            )
            union_axes: list[Point3] = []
            for neighbor in sorted(
                (adjacency.get(left, set()) | adjacency.get(right, set()))
                - {left, right}
            ):
                neighbor_surface = surfaces[neighbor]
                if neighbor_surface is None or neighbor_surface.entity != "PLANE":
                    continue
                normal = _coerce_axis(neighbor_surface)
                if normal is not None:
                    union_axes.append(normal)
            if left_surface.entity == "PLANE":
                merged_surface = fit_plane_group(vertices, merged_group, tol_mm=tol_mm)
            else:
                merged_surface = fit_cylinder_group(
                    vertices,
                    merged_group,
                    neighbor_axes=union_axes,
                    circles=circles,
                    tol_mm=tol_mm,
                )
            if merged_surface is None or merged_surface.max_mm > tol_mm:
                continue
            groups = [
                group
                for index, group in enumerate(groups)
                if index not in (left, right)
            ]
            new_index = min(left, right)
            groups.insert(new_index, merged_group)
            surfaces = [
                surface
                for index, surface in enumerate(surfaces)
                if index not in (left, right)
            ]
            surfaces.insert(new_index, merged_surface)
            return groups, surfaces, True
    return groups, surfaces, False


def refine_face_groups(
    vertices: object,
    groups: object,
    *,
    circles: object = (),
    tol_mm: float = TOL_MM,
    split_angle_deg: float = 15.0,
    merge_cosurface: bool = True,
) -> tuple[tuple[FaceGroup, ...], dict[tuple[object, object], FaceSurface | None]]:
    """Fit, record-sub-split and co-surface-merge decoded face groups.

    Pass 1 fits planes; pass 2 fits cylinders to the non-planar groups with
    neighbour-plane seeds.  A group that fits neither and contains an
    internal dihedral above ``split_angle_deg`` is partitioned along the
    sharp edges into ``record-subsplit`` components and re-fitted.  With
    ``merge_cosurface`` adjacent groups of the same entity that remain
    aligned after a union refit are folded into ``record-merged`` groups.
    """

    current = list(groups)  # type: ignore[arg-type]
    surfaces, _adjacency = _fit_all_groups(vertices, current, circles, tol_mm)

    split_radians = math.radians(split_angle_deg)
    integer_ids = [
        group.component_id
        for group in current
        if isinstance(group.component_id, int)
        and not isinstance(group.component_id, bool)
    ]
    counter = [max(integer_ids, default=-1) + 1]
    split_groups: list[FaceGroup] = []
    changed = False
    for index, group in enumerate(current):
        if surfaces[index] is not None:
            split_groups.append(group)
            continue
        triangles, refs = _group_triangles(vertices, group)
        components = _split_components(triangles, refs, split_radians)
        if components is None:
            split_groups.append(group)
            continue
        changed = True
        valid_triangles = [
            triangle for triangle in group.triangles if len(triangle) == 3
        ]
        for suffix, component in enumerate(components):
            component_triangles = tuple(
                valid_triangles[position] for position in component
            )
            split_groups.append(
                FaceGroup(
                    face_id=group.face_id,
                    component_id=_next_component_id(
                        group.component_id, suffix, counter
                    ),
                    triangles=component_triangles,
                    provenance="record-subsplit",
                    stored_normal=group.stored_normal,
                    source_marker=group.source_marker,
                    source_offset=group.source_offset,
                    rgb=group.rgb,
                )
            )
    if changed:
        current = split_groups
        surfaces, _adjacency = _fit_all_groups(vertices, current, circles, tol_mm)

    if merge_cosurface:
        progress = True
        while progress and len(current) > 1:
            adjacency = _group_adjacency(current)
            current, surfaces, progress = _merge_groups(
                vertices, current, surfaces, adjacency, circles, tol_mm
            )

    result = tuple(current)
    fitted: dict[tuple[object, object], FaceSurface | None] = {}
    for index, group in enumerate(result):
        fitted[(group.face_id, group.component_id)] = surfaces[index]
    return result, fitted
