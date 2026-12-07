"""Rigid 4x4 transforms for the assembly graph (millimetres).

A transform is a tuple of 16 floats, row-major homogeneous:

    [ r00 r01 r02 tx ]
    [ r10 r11 r12 ty ]
    [ r20 r21 r22 tz ]
    [  0   0   0  1  ]

The placement convention is the W9 walk's: ``assembly = t + R @ local``,
so composing a parent placement ``P`` with a child placement ``C`` is the
plain matrix product ``P @ C`` and a point maps as ``T @ [x, y, z, 1]``.

Poses arrive as the 7-tuples of :func:`catpart.fixtures_assembly.
resolve_owned_assembly`: ``[tx, ty, tz, qw, qx, qy, qz]`` (translation in
mm, w-first unit quaternion).  The quaternion is normalised here; a
zero-norm quaternion is a malformed record and raises instead of being
silently turned into a rotation.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

#: The identity placement.
IDENTITY = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)

_EPS = 1e-12


def quaternion_rotation(qw: float, qx: float, qy: float, qz: float) -> tuple[float, ...]:
    """Row-major 3x3 rotation (9 floats) from a w-first quaternion.

    Raises :class:`ValueError` for a non-finite or zero-norm quaternion: a
    malformed placement must fail closed, never become an identity.
    """
    values = (qw, qx, qy, qz)
    if not all(math.isfinite(v) for v in values):
        raise ValueError(f"non-finite quaternion: {values!r}")
    norm = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
    if norm < _EPS:
        raise ValueError(f"zero-norm quaternion: {values!r}")
    w, x, y, z = (v / norm for v in values)
    return (
        1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
        2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
        2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y),
    )


def pose_to_matrix(pose: Sequence[float]) -> tuple[float, ...]:
    """4x4 placement from a W9 pose ``[tx, ty, tz, qw, qx, qy, qz]``."""
    if len(pose) != 7:
        raise ValueError(f"pose needs 7 values, got {len(pose)}")
    tx, ty, tz, qw, qx, qy, qz = (float(v) for v in pose)
    if not all(math.isfinite(v) for v in (tx, ty, tz)):
        raise ValueError(f"non-finite translation: {(tx, ty, tz)!r}")
    r = quaternion_rotation(qw, qx, qy, qz)
    return (
        r[0], r[1], r[2], tx,
        r[3], r[4], r[5], ty,
        r[6], r[7], r[8], tz,
        0.0, 0.0, 0.0, 1.0,
    )


def matmul(a: Sequence[float], b: Sequence[float]) -> tuple[float, ...]:
    """Compose two 4x4 transforms (``a @ b``: apply ``b`` first, then ``a``)."""
    return tuple(
        sum(a[4 * i + k] * b[4 * k + j] for k in range(4))
        for i in range(4)
        for j in range(4)
    )


def apply(matrix: Sequence[float], point: Sequence[float]) -> tuple[float, float, float]:
    """Map one point through a 4x4 transform (affine, w = 1)."""
    x, y, z = point[0], point[1], point[2]
    return (
        matrix[0] * x + matrix[1] * y + matrix[2] * z + matrix[3],
        matrix[4] * x + matrix[5] * y + matrix[6] * z + matrix[7],
        matrix[8] * x + matrix[9] * y + matrix[10] * z + matrix[11],
    )


def transform_bbox(
    matrix: Sequence[float], bbox: dict | None
) -> dict | None:
    """World bbox of an axis-aligned local bbox through ``matrix``.

    The eight corners are mapped and re-bounded, which is exact for an
    axis-aligned box only under an axis-aligned rotation; for a general
    rotation it is the conservative enclosing box (the same reading the
    pose matcher uses). Returns ``None`` when ``bbox`` is ``None``.
    """
    if bbox is None:
        return None
    lo = bbox["min"]
    hi = bbox["max"]
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for x in (lo[0], hi[0]):
        for y in (lo[1], hi[1]):
            for z in (lo[2], hi[2]):
                px, py, pz = apply(matrix, (x, y, z))
                xs.append(px)
                ys.append(py)
                zs.append(pz)
    return {"min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]}


def union_bbox(a: dict | None, b: dict | None) -> dict | None:
    """Component-wise union of two bboxes (``None`` is the empty union)."""
    if a is None:
        return b
    if b is None:
        return a
    return {
        "min": [min(a["min"][i], b["min"][i]) for i in range(3)],
        "max": [max(a["max"][i], b["max"][i]) for i in range(3)],
    }


def bbox_center(bbox: dict) -> tuple[float, float, float]:
    """Centre of an axis-aligned bbox."""
    return tuple((bbox["min"][i] + bbox["max"][i]) / 2.0 for i in range(3))


def rotation_angle_deg(matrix: Sequence[float]) -> float:
    """Rotation angle (degrees) of a 4x4's 3x3 block, from its trace."""
    trace = matrix[0] + matrix[5] + matrix[10]
    cosine = max(-1.0, min(1.0, (trace - 1.0) / 2.0))
    return math.degrees(math.acos(cosine))


def inverse(matrix: Sequence[float]) -> tuple[float, ...]:
    """Inverse of a rigid 4x4 (``R^T``, ``-R^T t``); raises on a singular R."""
    r = (matrix[0], matrix[1], matrix[2],
         matrix[4], matrix[5], matrix[6],
         matrix[8], matrix[9], matrix[10])
    t = (matrix[3], matrix[7], matrix[11])
    det = (
        r[0] * (r[4] * r[8] - r[5] * r[7])
        - r[1] * (r[3] * r[8] - r[5] * r[6])
        + r[2] * (r[3] * r[7] - r[4] * r[6])
    )
    if not math.isfinite(det) or abs(det) < 1e-12:
        raise ValueError("non-invertible rotation block")
    rt = (
        r[0], r[3], r[6],
        r[1], r[4], r[7],
        r[2], r[5], r[8],
    )
    ti = (
        -(rt[0] * t[0] + rt[1] * t[1] + rt[2] * t[2]),
        -(rt[3] * t[0] + rt[4] * t[1] + rt[5] * t[2]),
        -(rt[6] * t[0] + rt[7] * t[1] + rt[8] * t[2]),
    )
    return (
        rt[0], rt[1], rt[2], ti[0],
        rt[3], rt[4], rt[5], ti[1],
        rt[6], rt[7], rt[8], ti[2],
        0.0, 0.0, 0.0, 1.0,
    )


def pose_delta(a: Sequence[float], b: Sequence[float]) -> dict:
    """Difference between two 4x4 placements: ``b`` relative to ``a``.

    ``translation`` is the displacement of the origin in mm (in ``a``'s
    frame is irrelevant for its norm), ``distance_mm`` its length and
    ``rotation_deg`` the angle of the relative rotation.
    """
    relative = matmul(inverse(a), b)
    t = (relative[3], relative[7], relative[11])
    return {
        "translation": [t[0], t[1], t[2]],
        "distance_mm": math.sqrt(t[0] * t[0] + t[1] * t[1] + t[2] * t[2]),
        "rotation_deg": rotation_angle_deg(relative),
    }
