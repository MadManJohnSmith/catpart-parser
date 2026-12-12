"""Fail-closed reconstruction of one directly linked E5 planar body.

This route consumes only the measured E5 record graph used by
``docs/evidence/2026-11-29-reference-plane-only.md`` and the follow-up
stepped-solid measurement in ``docs/evidence/2026-12-11-e5-planar-body.md``:
class-1 records link to class-8 bodies, a class-8 payload directly
references its class-0 faces, and each face references one class-0xc8
plane and one or more class-0x09 loops. Bounded class-0x96 p-curves and
class-0xff edge-use records provide the topological vertex IDs and planar
endpoints.

A document may carry several linked bodies (one per feature stage). The
selected body is the unique linked body with the largest face list: in
the measured documents the fused result of the last feature carries the
faces of every earlier stage, so it is the face-count maximum, while
initial pads and tool bodies carry six or fewer faces. A tie at the
maximum, a missing link target or an unknown record form returns no
mesh. The decoded shell is triangulated per face (convex loops, convex
holes bridged into the outer loop), then required to be one closed,
manifold, oriented shell with positive signed volume; orientation is
fixed by edge-use parity across shared edges, never by a centroid
half-space test, so non-convex solids (a boss rising through a hole in
the face below it) decode while inconsistent windings fail closed.

The class numbers are structural labels, not semantic names for CATIA
objects. Connectivity comes from the decoded edge-use vertex references;
no point cloud, display carrier or feature-tree relation is triangulated.
"""

from __future__ import annotations

import collections
import dataclasses
import math
import struct

from catpart.geometry import grid, mesh


FACE = 0x00
LOOP = 0x09
PARAMETER = 0x0E
PCURVE = 0x96
ARC_PCURVE = 0x97
EDGE_USE = 0xFF
CURVE = 0xC0
CIRCLE_CURVE = 0xBF
COMPOSITE_CURVE = 0xC1
LINK = 0x01
BODY = 0x08
PLANE = 0xC8
CYLINDER = 0xC9
CONE = 0xCA
UNBOUNDED_PARAMETER = 1e6
MAX_FACES = 256
MAX_EDGES = 2048
MAX_FACE_VERTICES = 512
MAX_MID_POINTS = 8192
_ARC_STEP_RAD = math.pi / 12.0
MAX_ASSIGNMENT_NODES = 20000
MAX_MODEL_COORDINATE = grid.COORD_CEIL
_FACE_TAILS = (b"\x01\x00", b"\xff\xff", b"\x01\x00\x00", b"\xff\xff\x00")
_EDGE_USE_TAILS = (
    b"\x21",
    b"\x22",
    b"\x01",
    b"\x02",
    b"\x01\x00\x80",
    b"\xff\xff\x80",
    b"\x01\x00\x80\x02\x00\x80",
    b"\xff\xff\x80\x02\x00\x80",
)

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]
Triangle = tuple[int, int, int]


@dataclasses.dataclass(frozen=True)
class PlanarBodyMesh:
    """A single decoded E5 shell and the face IDs that own its triangles."""

    body_id: int
    face_ids: tuple[int, ...]
    vertices: tuple[Vec3, ...]
    triangles: tuple[Triangle, ...]
    triangle_face_ids: tuple[int, ...]


@dataclasses.dataclass(frozen=True)
class _Edge:
    v0: int
    v1: int
    p0: Vec3
    p1: Vec3
    # Interior tessellation points of a curved edge, in v0 -> v1 order,
    # with the (u, v) parameter of every point on the edge (only set for
    # cylinder edges, whose faces triangulate in parameter space).
    mid_points: tuple[Vec3, ...] = ()
    edge_id: int = 0
    uv_points: tuple[Vec2, ...] = ()


@dataclasses.dataclass(frozen=True)
class _Face:
    face_id: int
    edges: tuple[_Edge, ...]


def decode(data) -> PlanarBodyMesh | None:
    """Return a mesh only for one fully resolved planar E5 body."""
    records = _record_index(data)
    if records is None:
        return None
    return _decode_records(records)


def _decode_records(records: dict[int, tuple[int, bytes]]) -> PlanarBodyMesh | None:
    candidates = list(dict.fromkeys(_linked_bodies(records)))
    if not candidates:
        return None
    max_faces = max(len(face_ids) for _, face_ids in candidates)
    winners = [candidate for candidate in candidates if len(candidate[1]) == max_faces]
    if len(winners) == 1:
        body_id, face_ids = winners[0]
        return _decode_body(body_id, face_ids, records)
    # Tied largest bodies: CATIA sometimes stores the same final
    # shape twice under renumbered records. Accept only when every
    # tied body decodes to the identical mesh.
    decoded = [
        _decode_body(body_id, face_ids, records) for body_id, face_ids in winners
    ]
    if any(mesh_body is None for mesh_body in decoded):
        return None
    signatures = {
        _mesh_signature(mesh_body) for mesh_body in decoded if mesh_body is not None
    }
    if len(signatures) != 1:
        return None
    return decoded[0]


def _mesh_signature(mesh_body: PlanarBodyMesh) -> object:
    # Quantized vertex set plus surface invariants (volume, area):
    # renumbered duplicate bodies compute ulp-identical coordinates
    # and may triangulate planar faces with different diagonals, but
    # the surface they bound is the same.
    vertices = [
        tuple(round(value, 9) for value in point) for point in mesh_body.vertices
    ]
    volume = abs(_signed_volume(mesh_body.vertices, list(mesh_body.triangles)))
    area = mesh.mesh_area(list(mesh_body.triangles), list(mesh_body.vertices))
    return (
        frozenset(vertices),
        round(volume, 4),
        round(area, 4),
    )


def _decode_body(
    body_id: int,
    face_ids: tuple[int, ...],
    records: dict[int, tuple[int, bytes]],
) -> PlanarBodyMesh | None:

    decoded_faces: list[tuple[int, int, int, tuple[_Face, ...]]] = []
    edge_count = 0
    for face_id in face_ids:
        decoded = _decode_face(face_id, records)
        if decoded is None:
            return None
        surface_id, surface_class, loops = decoded
        edge_count += sum(len(loop.edges) for loop in loops)
        if edge_count > MAX_EDGES:
            return None
        decoded_faces.append((face_id, surface_id, surface_class, loops))

    solved = _solve_vertex_coordinates(
        [loop for _, _, _, loops in decoded_faces for loop in loops]
    )
    if solved is None:
        return None
    coordinates, tolerance = solved

    # Interior arc points, keyed by (edge-use, segment index) so the two
    # faces sharing a curved edge tessellate it identically.
    mid_points: dict[tuple[str, int, int], Vec3] = {}
    for _, _, _, loops in decoded_faces:
        for loop in loops:
            for edge in loop.edges:
                for index, point in enumerate(edge.mid_points):
                    key = ("m", edge.edge_id, index)
                    prior = mid_points.setdefault(key, point)
                    if math.dist(prior, point) > tolerance:
                        return None
                    if len(mid_points) > MAX_MID_POINTS:
                        return None

    per_face_triangles: list[list[tuple[tuple[str, int, int], ...]]] = []
    for face_id, surface_id, surface_class, loops in decoded_faces:
        if surface_class == CYLINDER:
            basis = _cylinder_basis(records[surface_id][1])
            if basis is None:
                return None
        elif surface_class == CONE:
            cone_basis = _cone_basis(records[surface_id][1])
            if cone_basis is None:
                return None
        else:
            plane_basis = _plane_basis(records[surface_id][1])
            if plane_basis is None:
                return None
        if surface_class in (CYLINDER, CONE):
            triangles = _triangulate_cylinder_face(loops[0], coordinates)
            if triangles is None:
                return None
            per_face_triangles.append(triangles)
            continue
        polygons: list[tuple[list[tuple[str, int, int]], list[Vec2], float]] = []
        for loop in loops:
            sequence = _loop_sequence(loop, coordinates)
            if sequence is None:
                return None
            keys, points3 = sequence
            origin, u_axis, v_axis = plane_basis  # type: ignore[misc]
            if not _is_convex_polygon(points3, tolerance):
                return None
            points2 = [_project(point, origin, u_axis, v_axis) for point in points3]
            polygons.append((keys, points2, abs(_signed_area(points2))))
        triangles = _triangulate_loops(polygons)
        if triangles is None:
            return None
        per_face_triangles.append(triangles)

    all_vertex_ids = sorted(coordinates)
    if len(all_vertex_ids) < 4:
        return None
    vertices = tuple(coordinates[vertex_id] for vertex_id in all_vertex_ids) + tuple(
        mid_points[key] for key in sorted(mid_points)
    )
    if not all(
        math.isfinite(value) and abs(value) <= MAX_MODEL_COORDINATE
        for point in vertices
        for value in point
    ):
        return None
    vertex_index: dict[tuple[str, int, int], int] = {
        ("v", vertex_id, 0): index for index, vertex_id in enumerate(all_vertex_ids)
    }
    vertex_index.update(
        {
            key: len(all_vertex_ids) + offset
            for offset, key in enumerate(sorted(mid_points))
        }
    )
    indexed: list[list[Triangle]] = [
        [tuple(vertex_index[v] for v in triangle) for triangle in triangles]  # type: ignore[arg-type]
        for triangles in per_face_triangles
    ]
    triangles = _orient_shell(indexed)
    if triangles is None:
        return None
    stats = mesh.mesh_stats(triangles)
    if not stats.closed or not stats.manifold or not stats.oriented:
        return None
    if not _one_triangle_component(triangles):
        return None
    for triangle in triangles:
        area = mesh.triangle_area(triangle, vertices)
        if not math.isfinite(area) or area <= 0.0:
            return None
    signed_volume = _signed_volume(vertices, triangles)
    if signed_volume < 0.0:
        triangles = [(a, c, b) for a, b, c in triangles]
        signed_volume = -signed_volume
    if not math.isfinite(signed_volume) or signed_volume <= 0.0:
        return None
    triangle_face_ids = tuple(
        face_id
        for (face_id, _, _, _), triangles_for_face in zip(
            decoded_faces, indexed, strict=True
        )
        for _ in triangles_for_face
    )
    return PlanarBodyMesh(
        body_id=body_id,
        face_ids=tuple(face_ids),
        vertices=vertices,
        triangles=tuple(triangles),
        triangle_face_ids=triangle_face_ids,
    )


def _linked_bodies(
    records: dict[int, tuple[int, bytes]],
) -> list[tuple[int, tuple[int, ...]]]:
    """Every class-1-linked class-8 body whose face list fully resolves."""
    candidates: list[tuple[int, tuple[int, ...]]] = []
    for record_class, payload in records.values():
        if record_class != LINK:
            continue
        link_refs = _references(payload)
        if link_refs is None or len(link_refs[0]) != 1 or link_refs[1] != len(payload):
            continue
        body_id = link_refs[0][0]
        body_record = records.get(body_id)
        if body_record is None or body_record[0] != BODY:
            continue
        body_refs = _references(body_record[1])
        if body_refs is None:
            continue
        face_ids = body_refs[0]
        tail = body_record[1][body_refs[1] :]
        # Measured body tails are 2*n+5 bytes for an n-face list and open
        # with the tagged count followed by the 01 00 stamp.
        if (
            len(face_ids) < 4
            or len(face_ids) > MAX_FACES
            or len(set(face_ids)) != len(face_ids)
            or len(tail) != 2 * len(face_ids) + 5
            or tail[0] != 0x80 + len(face_ids)
            or tail[1:3] != b"\x01\x00"
            or any(
                records.get(face_id, (None, None))[0] != FACE for face_id in face_ids
            )
        ):
            continue
        candidates.append((body_id, tuple(face_ids)))
    return candidates


def _record_index(data) -> dict[int, tuple[int, bytes]] | None:
    records: dict[int, tuple[int, bytes]] = {}
    for lo, hi in grid.regions(data):
        for _run_start, payload, end, record_class in grid._records(data, lo, hi):
            start = payload - grid.E5_HEADER_BYTES
            record_id = struct.unpack_from("<I", data, start + 9)[0]
            if record_id in records:
                return None
            # The measured class table keys records by the low byte of the
            # u16 class field (0x0209 is the loop class 0x09).
            records[record_id] = (record_class & 0xFF, bytes(data[payload:end]))
    return records or None


def _reference_token(payload: bytes, offset: int) -> tuple[int, int] | None:
    if offset >= len(payload):
        return None
    tag = payload[offset]
    if tag >= 0x80:
        return tag - 0x80, offset + 1
    if tag == 0x08 and offset + 2 <= len(payload):
        return payload[offset + 1], offset + 2
    if tag == 0x10 and offset + 2 <= len(payload):
        return payload[offset + 1] << 8, offset + 2
    if tag == 0x18 and offset + 3 <= len(payload):
        return payload[offset + 1] | payload[offset + 2] << 8, offset + 3
    if tag == 0x30 and offset + 3 <= len(payload):
        return (payload[offset + 1] | payload[offset + 2] << 8) << 8, offset + 3
    if tag == 0x38 and offset + 4 <= len(payload):
        return (
            payload[offset + 1] | payload[offset + 2] << 8 | payload[offset + 3] << 16,
            offset + 4,
        )
    return None


def _references(payload: bytes) -> tuple[list[int], int] | None:
    if not payload or payload[0] < 0x80:
        return None
    count = payload[0] - 0x80
    offset = 1
    result = []
    for _ in range(count):
        parsed = _reference_token(payload, offset)
        if parsed is None:
            return None
        value, offset = parsed
        result.append(value)
    return result, offset


def _parameter_map(payload: bytes) -> dict[int, float] | None:
    refs = _references(payload)
    if (
        refs is None
        or len(refs[0]) < 2
        or len(set(refs[0])) != len(refs[0])
        or refs[1] >= len(payload)
    ):
        return None
    count_tag = payload[refs[1]]
    # Measured files use both one-byte counts (0x82 and 0x02) and u32
    # counts, with either no trailer or a three-byte trailer. For a small
    # count the leading byte alone is ambiguous, so select only a layout
    # whose exact payload length closes on one of those observed endings.
    layouts = []
    byte_count = count_tag - 0x80 if count_tag >= 0x80 else count_tag
    if count_tag >= 0x80:
        if refs[1] + 1 + 12 * byte_count in (len(payload), len(payload) - 3):
            layouts.append((byte_count, refs[1] + 1))
    else:
        for trailer in (0, 3):
            if refs[1] + 1 + 12 * byte_count + trailer == len(payload):
                layouts.append((byte_count, refs[1] + 1))
        if refs[1] + 4 <= len(payload):
            word_count = struct.unpack_from("<I", payload, refs[1])[0]
            for trailer in (0, 3):
                if refs[1] + 4 + 12 * word_count + trailer == len(payload):
                    layouts.append((word_count, refs[1] + 4))
    candidates = []
    for count, offset in layouts:
        if count != len(refs[0]) or payload[offset + 12 * count :] not in (
            b"",
            b"\x00\x00\x00",
        ):
            continue
        entries = [
            (
                struct.unpack_from("<d", payload, offset + 12 * index)[0],
                struct.unpack_from("<I", payload, offset + 12 * index + 8)[0],
            )
            for index in range(count)
        ]
        if all(math.isfinite(value) and marker == 1 for value, marker in entries):
            candidates.append((count, offset, [value for value, _ in entries]))
    if len(candidates) != 1:
        return None
    count, _offset, decoded = candidates[0]
    return dict(zip(refs[0], decoded, strict=True))


_PLANE90_BYTE_AXES = {
    # byte -> (u-axis components, v-axis components) as signed
    # coordinate axes, measured on decoded disc/straight edges.
    46: ((1, 0, 0), (0, 1, 0)),
    53: ((0, 1, 0), (1, 0, 0)),
    29: ((0, 1, 0), (0, 0, 1)),
    43: ((0, 0, 1), (0, 1, 0)),
    51: ((0, 0, 1), (1, 0, 0)),
    30: ((1, 0, 0), (0, 0, 1)),
}


def _plane_basis(payload: bytes) -> tuple[Vec3, Vec3, Vec3] | None:
    if len(payload) == 90 and payload[0] == 0x80:
        # Compact axis-aligned form: origin, one selector byte, the
        # two axis signs, two 1.0 markers, then bounds. The byte
        # selects which coordinate axes (U, V) are, in which order;
        # the signs carry the axis directions.
        selector = _PLANE90_BYTE_AXES.get(payload[25])
        if selector is None:
            return None
        origin = struct.unpack_from("<3d", payload, 1)
        sign_u, sign_v, marker_a, marker_b = struct.unpack_from("<4d", payload, 26)
        if (
            not all(math.isfinite(value) for value in origin)
            or abs(sign_u) != 1.0
            or abs(sign_v) != 1.0
            or marker_a != 1.0
            or marker_b != 1.0
        ):
            return None
        (u_parts, v_parts) = selector
        u_axis = tuple(sign_u * part for part in u_parts)
        v_axis = tuple(sign_v * part for part in v_parts)
        return origin, u_axis, v_axis  # type: ignore[return-value]
    if len(payload) == 98 and payload[0] == 0x80:
        # Partial-axes variant: origin, selector byte, three stored
        # components, then markers/bounds. The byte selects which
        # components are stored and which are implicit zeros or a
        # signed unit axis (fitted on decoded straight edges).
        origin = struct.unpack_from("<3d", payload, 1)
        a, b, c, marker = struct.unpack_from("<4d", payload, 26)
        if not all(math.isfinite(value) for value in (a, b, c)) or marker != 1.0:
            return None
        if payload[25] == 14:
            u_axis, v_axis = (a, 0.0, 0.0), (0.0, b, c)
        elif payload[25] == 21:
            u_axis, v_axis = (0.0, a, 0.0), (b, 0.0, c)
        elif payload[25] == 28:
            u_axis, v_axis = (a, b, 0.0), (0.0, 0.0, c)
        elif payload[25] == 35:
            u_axis, v_axis = (0.0, 0.0, a), (b, c, 0.0)
        elif payload[25] == 42:
            u_axis, v_axis = (a, 0.0, b), (0.0, c, 0.0)
        elif payload[25] == 49:
            u_axis, v_axis = (0.0, a, b), (c, 0.0, 0.0)
        else:
            return None
        if (
            not all(math.isfinite(value) for value in origin)
            or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
            or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
            or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
        ):
            return None
        return origin, u_axis, v_axis
    if len(payload) == 106 and payload[0] == 0x80:
        # Four stored components with the remaining U/V components
        # implicit zeros (selector bytes 36/9/18 measured on decoded
        # straight edges; other selectors fail closed).
        origin = struct.unpack_from("<3d", payload, 1)
        a, b, c, d, marker_a, marker_b = struct.unpack_from("<6d", payload, 26)
        if marker_a != 1.0 or marker_b != 1.0:
            return None
        if payload[25] == 36:
            u_axis, v_axis = (a, b, 0.0), (c, d, 0.0)
        elif payload[25] == 9:
            if b != 0.0 or c != 0.0 or abs(a) != 1.0 or d != 1.0:
                return None
            u_axis, v_axis = (0.0, a, 0.0), (0.0, 0.0, d)
        elif payload[25] == 18:
            if b != 0.0 or c != 0.0 or abs(a) != 1.0 or d != -1.0:
                return None
            u_axis, v_axis = (a, 0.0, 0.0), (0.0, 0.0, d)
        else:
            return None
        if (
            not all(math.isfinite(value) for value in origin)
            or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
            or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
            or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
        ):
            return None
        return origin, u_axis, v_axis
    if len(payload) == 114 and payload[0] == 0x80 and payload[25] == 32:
        # Partial-axes variant: U stored in full, V stored in the
        # xy-plane (z implicit 0), then the two 1.0 markers.
        origin = struct.unpack_from("<3d", payload, 1)
        u_axis = struct.unpack_from("<3d", payload, 26)
        v_axis = (*struct.unpack_from("<2d", payload, 50), 0.0)
        markers = struct.unpack_from("<2d", payload, 66)
        if (
            not all(math.isfinite(value) for value in origin)
            or markers != (1.0, 1.0)
            or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
            or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
            or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
        ):
            return None
        return origin, u_axis, v_axis
    if len(payload) == 122 and payload[0] == 0x80 and payload[25] == 0:
        # Explicit-axes variant: origin, zero byte, U, V, the two
        # 1.0 markers, then trailing writer fields the basis does
        # not consume. Orthonormality is enforced fail-closed.
        origin = struct.unpack_from("<3d", payload, 1)
        axes = struct.unpack_from("<6d", payload, 26)
        u_axis, v_axis = axes[:3], axes[3:]
        markers = struct.unpack_from("<2d", payload, 74)
        values = (*origin, *u_axis, *v_axis)
        if (
            not all(math.isfinite(value) for value in values)
            or markers != (1.0, 1.0)
            or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
            or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
            or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
        ):
            return None
        return origin, u_axis, v_axis
    if len(payload) != 121 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<15d", payload, 1)
    origin, u_axis, v_axis = values[:3], values[3:6], values[6:9]
    if not all(math.isfinite(value) for value in values):
        return None
    u_norm = sum(value * value for value in u_axis)
    v_norm = sum(value * value for value in v_axis)
    uv_dot = sum(u_axis[i] * v_axis[i] for i in range(3))
    if abs(u_norm - 1.0) > 1e-9 or abs(v_norm - 1.0) > 1e-9 or abs(uv_dot) > 1e-9:
        return None
    return origin, u_axis, v_axis


def _cylinder_basis(
    payload: bytes,
) -> tuple[Vec3, Vec3, Vec3, float, float, float, float, float] | None:
    """Parse a class-0xc9 cylinder surface (129 B / 16 f64, or the
    137 B / 17 f64 writer form with a trailing radius-half slot).

    Layout measured on the hole walls of passing controls: origin,
    U and V orthonormal axes, radius, u/v parameter limits, then
    the two 1.0 markers. Hole walls carry full-turn limits
    (``umax - umin == 2*pi*R``); fillet faces carry trimmed limits
    (a quarter turn on the measured pocket corners), so only the
    full-turn upper bound is enforced.
    """
    if len(payload) not in (129, 137) or payload[0] != 0x80:
        return None
    count = (len(payload) - 1) // 8
    values = struct.unpack_from(f"<{count}d", payload, 1)
    if not all(math.isfinite(value) for value in values):
        return None
    origin, u_axis, v_axis = values[:3], values[3:6], values[6:9]
    radius, u_min, u_max, v_min, v_max = values[9:14]
    if values[14] != 1.0 or values[15] != 1.0:
        return None
    u_norm = sum(value * value for value in u_axis)
    v_norm = sum(value * value for value in v_axis)
    uv_dot = sum(u_axis[i] * v_axis[i] for i in range(3))
    if abs(u_norm - 1.0) > 1e-9 or abs(v_norm - 1.0) > 1e-9 or abs(uv_dot) > 1e-9:
        return None
    if radius <= 0.0 or not u_min < u_max or not v_min < v_max:
        return None
    width = u_max - u_min
    if width > 2.0 * math.pi * radius * (1.0 + 1e-7):
        return None
    return origin, u_axis, v_axis, radius, u_min, u_max, v_min, v_max


def _cylinder_point(
    basis: tuple[Vec3, Vec3, Vec3, float, float, float, float, float],
    u: float,
    v: float,
) -> Vec3 | None:
    origin, u_axis, v_axis, radius, _u_min, _u_max, _v_min, _v_max = basis
    phi = u / radius
    axial = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    point = tuple(
        origin[i] + radius * (cos_phi * u_axis[i] + sin_phi * v_axis[i]) + v * axial[i]
        for i in range(3)
    )
    return point if all(math.isfinite(value) for value in point) else None


def _cone_basis(
    payload: bytes,
) -> (
    tuple[Vec3, Vec3, Vec3, Vec3, float, float, float, float, float, float, float]
    | None
):
    """Parse a class-0xca cone surface (185 B / 23 f64).

    Layout measured on the frustum of the passing control
    `Patin.CATPart` and the drill cones of `HolesWithChecksRules`:
    origin, orthonormal U/V/W axes (W the cone axis), half-angle,
    base radius, angle limits closing on a full turn, slant-distance
    limits, the arc-length scale (surface u is angle times this
    scale), then the 1.0/0.0 markers and the repeated angle limits.
    """
    if len(payload) != 185 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<23d", payload, 1)
    if not all(math.isfinite(value) for value in values):
        return None
    origin, u_axis, v_axis, w_axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    half_angle, radius, theta_min, theta_max, v_min, v_max, scale = values[12:19]
    if values[19] != 1.0 or values[20] != 0.0:
        return None
    if values[21] != theta_min or values[22] != theta_max:
        return None
    for axis in (u_axis, v_axis, w_axis):
        if abs(sum(value * value for value in axis) - 1.0) > 1e-9:
            return None
    dots = (
        sum(u_axis[i] * v_axis[i] for i in range(3)),
        sum(u_axis[i] * w_axis[i] for i in range(3)),
        sum(v_axis[i] * w_axis[i] for i in range(3)),
    )
    if any(abs(dot) > 1e-9 for dot in dots):
        return None
    cross = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    if any(abs(cross[i] - w_axis[i]) > 1e-9 for i in range(3)):
        return None
    if not 0.0 < half_angle < math.pi / 2.0:
        return None
    if radius <= 0.0 or scale <= 0.0 or not theta_min < theta_max or not v_min < v_max:
        return None
    if theta_max - theta_min > 2.0 * math.pi * (1.0 + 1e-7):
        return None
    return (
        origin,
        u_axis,
        v_axis,
        w_axis,
        half_angle,
        radius,
        scale,
        theta_min,
        theta_max,
        v_min,
        v_max,
    )


def _cone_point(
    basis: tuple[
        Vec3, Vec3, Vec3, Vec3, float, float, float, float, float, float, float
    ],
    u: float,
    v: float,
) -> Vec3 | None:
    origin, u_axis, v_axis, w_axis, half_angle, radius, scale, *_limits = basis
    theta = u / scale
    ring_radius = radius + v * math.sin(half_angle)
    axial = v * math.cos(half_angle)
    cos_theta, sin_theta = math.cos(theta), math.sin(theta)
    point = tuple(
        origin[i]
        + ring_radius * (cos_theta * u_axis[i] + sin_theta * v_axis[i])
        + axial * w_axis[i]
        for i in range(3)
    )
    return point if all(math.isfinite(value) for value in point) else None


def _plane_point(payload: bytes, u: float, v: float) -> Vec3 | None:
    basis = _plane_basis(payload)
    if basis is None:
        return None
    origin, u_axis, v_axis = basis
    point = tuple(origin[i] + u * u_axis[i] + v * v_axis[i] for i in range(3))
    return point if all(math.isfinite(value) for value in point) else None


def _pcurve96_points(
    payload: bytes,
    surface_id: int,
    surface_record: tuple[int, bytes],
    start_parameter: float,
    end_parameter: float,
) -> tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None:
    """Evaluate one class-0x96 p-curve between its parameter records.

    Endpoints come from the edge-use parameter values, not the
    p-curve's native extent (the axial hole-wall edges measure the
    difference: parameters \u00b110 against a \u00b110.31 extent). A
    cylinder arc is subdivided at \u226415\u00b0 steps so the rim points
    are shared with the adjacent planar faces' hole loops.
    """
    refs = _references(payload)
    if refs is None or refs[0] != [surface_id]:
        return None
    # Two measured writer forms: the 64-byte form carries a sentinel
    # and a 1.0 marker around the linear coefficients; the 48-byte
    # form (cone faces of the passing Patin control) carries only
    # (u0, v0, du, dv, native_start, native_end).
    remainder = len(payload) - refs[1]
    if remainder == 64:
        u0, v0, sentinel, du, dv, native_start, native_end, marker = struct.unpack_from(
            "<8d", payload, refs[1]
        )
        values = (u0, v0, sentinel, du, dv, native_start, native_end, marker)
        if sentinel > -1e250 or marker != 1.0:
            return None
    elif remainder == 48:
        u0, v0, du, dv, native_start, native_end = struct.unpack_from(
            "<6d", payload, refs[1]
        )
        values = (u0, v0, du, dv, native_start, native_end)
    else:
        return None
    if (
        not all(math.isfinite(value) for value in values)
        or native_start >= native_end
        or abs(native_start) >= UNBOUNDED_PARAMETER
        or abs(native_end) >= UNBOUNDED_PARAMETER
        or not math.isfinite(start_parameter)
        or not math.isfinite(end_parameter)
        or abs(start_parameter) >= UNBOUNDED_PARAMETER
        or abs(end_parameter) >= UNBOUNDED_PARAMETER
        or start_parameter >= end_parameter
    ):
        return None
    if surface_record[0] == PLANE:
        basis = _plane_basis(surface_record[1])
        if basis is None:
            return None
        origin, u_axis, v_axis = basis
        points = []
        for parameter in (start_parameter, end_parameter):
            u, v = u0 + du * parameter, v0 + dv * parameter
            point = tuple(origin[i] + u * u_axis[i] + v * v_axis[i] for i in range(3))
            if not all(math.isfinite(value) for value in point):
                return None
            points.append(point)
        return tuple(points), ()
    if surface_record[0] == CYLINDER:
        basis = _cylinder_basis(surface_record[1])
        if basis is None:
            return None
        radius = basis[3]
        delta_phi = abs(du * (end_parameter - start_parameter)) / radius
        segments = (
            max(1, math.ceil(delta_phi / _ARC_STEP_RAD - 1e-9)) if delta_phi else 1
        )
        if segments > MAX_FACE_VERTICES:
            return None
        points: list[Vec3] = []
        uv_points: list[Vec2] = []
        for index in range(segments + 1):
            parameter = start_parameter + (end_parameter - start_parameter) * (
                index / segments
            )
            u, v = u0 + du * parameter, v0 + dv * parameter
            point = _cylinder_point(basis, u, v)
            if point is None:
                return None
            points.append(point)
            uv_points.append((u, v))
        return tuple(points), tuple(uv_points)
    if surface_record[0] == CONE:
        basis = _cone_basis(surface_record[1])
        if basis is None:
            return None
        scale = basis[6]
        delta_theta = abs(du * (end_parameter - start_parameter)) / scale
        segments = (
            max(1, math.ceil(delta_theta / _ARC_STEP_RAD - 1e-9)) if delta_theta else 1
        )
        if segments > MAX_FACE_VERTICES:
            return None
        points: list[Vec3] = []
        uv_points: list[Vec2] = []
        for index in range(segments + 1):
            parameter = start_parameter + (end_parameter - start_parameter) * (
                index / segments
            )
            u, v = u0 + du * parameter, v0 + dv * parameter
            point = _cone_point(basis, u, v)
            if point is None:
                return None
            points.append(point)
            uv_points.append((u, v))
        return tuple(points), tuple(uv_points)
    return None


def _decode_face(
    face_id: int, records: dict[int, tuple[int, bytes]]
) -> tuple[int, int, tuple[_Face, ...]] | None:
    """Decode one face's surface (plane, cylinder or cone) and its loops."""
    face_record = records.get(face_id)
    if face_record is None or face_record[0] != FACE:
        return None
    face_refs = _references(face_record[1])
    if (
        face_refs is None
        or len(face_refs[0]) < 2
        or face_record[1][face_refs[1] :] not in _FACE_TAILS
    ):
        return None
    surface_id, loop_ids = face_refs[0][0], face_refs[0][1:]
    surface_record = records.get(surface_id)
    if surface_record is None or surface_record[0] not in (PLANE, CYLINDER, CONE):
        return None
    if surface_record[0] in (CYLINDER, CONE) and len(loop_ids) != 1:
        return None

    loops: list[_Face] = []
    for loop_id in loop_ids:
        loop = _decode_loop(loop_id, surface_id, records)
        if loop is None:
            return None
        loops.append(_Face(face_id=face_id, edges=loop))
    return surface_id, surface_record[0], tuple(loops)


def _decode_loop(
    loop_id: int,
    surface_id: int,
    records: dict[int, tuple[int, bytes]],
) -> tuple[_Edge, ...] | None:
    loop_record = records.get(loop_id)
    if loop_record is None or loop_record[0] != LOOP:
        return None
    loop_refs = _references(loop_record[1])
    if loop_refs is None:
        return None
    edge_refs = list(loop_refs[0])
    # Two measured writer forms: the newer form appends the surface
    # reference after the edge pairs (9+6e tail); the older form
    # omits it and carries a 7+6e tail (both Jack frames).
    if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
        edge_refs = edge_refs[:-1]
        tail_bytes = 9
    elif len(edge_refs) % 2 == 0:
        tail_bytes = 7
    else:
        return None
    edge_count = len(edge_refs) // 2
    if (
        edge_count < 2
        or len(loop_record[1]) - loop_refs[1] != tail_bytes + 6 * edge_count
    ):
        return None

    edges: list[_Edge] = []
    for pcurve_id, edge_id in zip(edge_refs[::2], edge_refs[1::2], strict=True):
        edge = _decode_edge(pcurve_id, edge_id, records)
        if edge is None:
            return None
        edges.append(edge)
    return tuple(edges)


def _decode_edge(
    pcurve_id: int,
    edge_id: int,
    records: dict[int, tuple[int, bytes]],
) -> _Edge | None:
    """Decode one edge-use from any p-curve its curve record lists.

    The curve record names one p-curve per adjacent face (a planar
    0x96, a cylinder 0x96, or a planar arc 0x97 paired with the
    cylinder 0x96). Endpoints are evaluated from the first listed
    0x96 p-curve whose parameter values the edge-use records carry;
    a lone 0x97 arc has no measured evaluation and fails closed.
    """
    edge_use = records.get(edge_id)
    if edge_use is None or edge_use[0] != EDGE_USE:
        return None
    edge_refs = _references(edge_use[1])
    if (
        edge_refs is None
        or len(edge_refs[0]) != 5
        or edge_use[1][edge_refs[1] :] not in _EDGE_USE_TAILS
    ):
        return None
    curve_id, v0, v1, start_parameter_id, end_parameter_id = edge_refs[0]
    curve_record = records.get(curve_id)
    start_record = records.get(start_parameter_id)
    end_record = records.get(end_parameter_id)
    if (
        v0 == v1
        or curve_record is None
        or curve_record[0] not in (CURVE, CIRCLE_CURVE, COMPOSITE_CURVE)
        or (curve_refs := _references(curve_record[1])) is None
        or start_record is None
        or start_record[0] != PARAMETER
        or end_record is None
        or end_record[0] != PARAMETER
    ):
        return None

    def collect_candidates(ref_ids: list[int], depth: int = 0) -> list[int]:
        """Flatten composite-curve references to p-curve candidates.

        The class-0xc1 form lists class-0xc0 sub-curves, each in
        turn listing its p-curve forms (measured on Jack_Branch_3);
        plain forms list p-curves directly and pass through.
        """
        collected: list[int] = []
        for ref_id in ref_ids:
            ref_record = records.get(ref_id)
            if (
                ref_record is not None
                and ref_record[0] in (CURVE, CIRCLE_CURVE, COMPOSITE_CURVE)
                and depth < 3
            ):
                sub_refs = _references(ref_record[1])
                if sub_refs is not None:
                    collected.extend(collect_candidates(sub_refs[0], depth + 1))
                    continue
            collected.append(ref_id)
        return collected

    flattened_refs = collect_candidates(curve_refs[0])
    if pcurve_id not in flattened_refs:
        return None
    start_values = _parameter_map(start_record[1])
    end_values = _parameter_map(end_record[1])
    if start_values is None or end_values is None:
        return None

    points_and_uv: tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None = None
    candidate_order = [pcurve_id] + [
        candidate for candidate in flattened_refs if candidate != pcurve_id
    ]

    def candidate_surface(candidate_id: int) -> tuple[int, int] | None:
        record = records.get(candidate_id)
        if record is None or record[0] != PCURVE:
            return None
        record_refs = _references(record[1])
        if record_refs is None or len(record_refs[0]) != 1:
            return None
        surface = records.get(record_refs[0][0])
        if surface is None:
            return None
        return record_refs[0][0], surface[0]

    # Attempt order: parameter-keyed forms in listed order (own
    # form first, then paired forms), then cylinder forms driven
    # by 0x97-arc-keyed values (below), then native ranges in
    # listed order. The pocket axial edges measure why native
    # ranges must not jump ahead of a parameter-keyed paired form:
    # the native range of the loop's own fillet form spans the
    # full wall height while the trimmed paired values stop at
    # the intermediate floor vertex.
    attempts: list[tuple[int, float, float]] = []
    # Two-reference records carry one value per referencing form.
    # The forms agree only up to measurable equivalences: exact
    # agreement (to writer rounding, 1 ulp on cone rims), a whole
    # number of surface turns (PCB-Coiffe rims: the arc form's
    # parameter sits one full turn from the curve's), or — when no
    # curved candidate can be driven by the other form's values —
    # a constant origin offset between the two forms
    # (Support-Servo straight edges). Anything else stays rejected.
    if len(start_values) == 2 and len(end_values) == 2:
        start_pair = tuple(start_values.values())
        end_pair = tuple(end_values.values())
        d_start = abs(start_pair[0] - start_pair[1])
        d_end = abs(end_pair[0] - end_pair[1])
        scale = max(1.0, *(abs(v) for v in (*start_pair, *end_pair)))
        tolerance = 1e-9 * scale
        periods: list[float] = []
        has_curved = False
        for candidate_id in flattened_refs:
            surface = candidate_surface(candidate_id)
            if surface is None:
                continue
            surface_id, surface_class = surface
            if surface_class == CYLINDER:
                has_curved = True
                basis = _cylinder_basis(records[surface_id][1])
                if basis is not None:
                    periods.append(2.0 * math.pi * basis[3])
            elif surface_class == CONE:
                has_curved = True
                cone_basis = _cone_basis(records[surface_id][1])
                if cone_basis is not None:
                    periods.append(2.0 * math.pi * cone_basis[6])
        agrees = d_start <= tolerance and d_end <= tolerance
        if not agrees:
            agrees = any(
                abs(d_start - round(d_start / period) * period) <= tolerance
                and abs(d_end - round(d_end / period) * period) <= tolerance
                for period in periods
            )
        if not agrees and not has_curved:
            agrees = abs(d_start - d_end) <= tolerance
        if not agrees:
            return None
    for candidate_id in candidate_order:
        start_parameter = start_values.get(candidate_id)
        end_parameter = end_values.get(candidate_id)
        if start_parameter is None or end_parameter is None:
            continue
        if candidate_surface(candidate_id) is None:
            continue
        attempts.append((candidate_id, start_parameter, end_parameter))
    # Measured on the Holes disc rims: parameter records are keyed
    # by the planar 0x97 arc form (and the curve), not by the paired
    # cylinder p-curve, while the values are the shared circle
    # arc-length parameter the cylinder linear form consumes
    # (u is arc length at the rim radius on both forms). Drive
    # cylinder forms with values keyed by a 0x97 arc form only:
    # values keyed by another 0x96 form belong to that form's own
    # parameter scale (the pocket axial edges measure the
    # misplacement), and cone forms consume their own scaled
    # parameter, so cone arcs keep the direct/native attempts.
    for candidate_id in candidate_order:
        surface = candidate_surface(candidate_id)
        if surface is None or surface[1] != CYLINDER:
            continue
        for source_id in candidate_order:
            if source_id == candidate_id:
                continue
            source_record = records.get(source_id)
            if source_record is None or source_record[0] != ARC_PCURVE:
                continue
            start_parameter = start_values.get(source_id)
            end_parameter = end_values.get(source_id)
            if start_parameter is None or end_parameter is None:
                continue
            attempts.append((candidate_id, start_parameter, end_parameter))

    def native_attempt(pcurve_record_id: int) -> None:
        record = records.get(pcurve_record_id)
        if record is None or record[0] != PCURVE:
            return
        record_refs = _references(record[1])
        if record_refs is None:
            return
        remainder = len(record[1]) - record_refs[1]
        if remainder == 64:
            native = struct.unpack_from("<8d", record[1], record_refs[1])
            native_start, native_end = native[5], native[6]
        elif remainder == 48:
            native = struct.unpack_from("<6d", record[1], record_refs[1])
            native_start, native_end = native[4], native[5]
        else:
            return
        if candidate_surface(pcurve_record_id) is None:
            return
        attempts.append((pcurve_record_id, native_start, native_end))

    for candidate_id in candidate_order:
        native_attempt(candidate_id)
    for candidate_id, start_parameter, end_parameter in attempts:
        candidate = records.get(candidate_id)
        if candidate is None or candidate[0] != PCURVE:
            continue
        candidate_refs = _references(candidate[1])
        if candidate_refs is None or len(candidate_refs[0]) != 1:
            continue
        surface_record = records.get(candidate_refs[0][0])
        if surface_record is None or surface_record[0] not in (PLANE, CYLINDER, CONE):
            continue
        points_and_uv = _pcurve96_points(
            candidate[1],
            candidate_refs[0][0],
            surface_record,
            start_parameter,
            end_parameter,
        )
        if points_and_uv is not None:
            break
    if points_and_uv is None:
        return None
    points, uv_points = points_and_uv
    return _Edge(
        v0=v0,
        v1=v1,
        p0=points[0],
        p1=points[-1],
        mid_points=points[1:-1],
        edge_id=edge_id,
        uv_points=uv_points,
    )


def _cycle_edge_order(
    edges: tuple[_Edge, ...],
) -> list[tuple[_Edge, bool]] | None:
    """Walk a loop's edges in cycle order: (edge, traversed v0 -> v1)."""
    adjacency: dict[int, list[int]] = collections.defaultdict(list)
    for index, edge in enumerate(edges):
        adjacency[edge.v0].append(index)
        adjacency[edge.v1].append(index)
    if any(len(incident) != 2 for incident in adjacency.values()):
        return None
    start_vertex = min(adjacency)
    current = start_vertex
    previous_edge = None
    visited = [start_vertex]
    order: list[tuple[_Edge, bool]] = []
    used: set[int] = set()
    while True:
        candidates = [index for index in adjacency[current] if index != previous_edge]
        if not candidates:
            return None
        edge_index = min(candidates) if previous_edge is None else candidates[0]
        if edge_index in used:
            return None
        used.add(edge_index)
        edge = edges[edge_index]
        forward = current == edge.v0
        order.append((edge, forward))
        following = edge.v1 if forward else edge.v0
        if following == start_vertex:
            break
        if following in visited:
            return None
        visited.append(following)
        current, previous_edge = following, edge_index
    if len(order) != len(edges):
        return None
    return order


def _edge_entries(
    edge: _Edge, coordinates: dict[int, Vec3]
) -> list[tuple[tuple[str, int, int], Vec3, Vec2 | None]]:
    """One edge's points in geometric v0 -> v1 order.

    The endpoint assignment solver may flip an edge (its p0 lands on
    v1), so orientation is read from the solved coordinates, never
    from the raw p0/p1 order.
    """
    flipped = math.dist(coordinates[edge.v0], edge.p0) > math.dist(
        coordinates[edge.v0], edge.p1
    )
    points = [edge.p0, *edge.mid_points, edge.p1]
    keys_p0_order = (
        [("v", edge.v1, 0)]
        + [("m", edge.edge_id, index) for index in range(len(edge.mid_points))]
        + [("v", edge.v0, 0)]
        if flipped
        else [("v", edge.v0, 0)]
        + [("m", edge.edge_id, index) for index in range(len(edge.mid_points))]
        + [("v", edge.v1, 0)]
    )
    uv_list: list[Vec2 | None] = list(edge.uv_points) if edge.uv_points else []
    entries: list[tuple[tuple[str, int, int], Vec3, Vec2 | None]] = []
    for index, (key, point) in enumerate(zip(keys_p0_order, points, strict=True)):
        if key[0] == "v":
            point = coordinates[key[1]]
        entries.append((key, point, uv_list[index] if uv_list else None))
    if flipped:
        entries.reverse()
    return entries


def _loop_sequence(
    loop: _Face, coordinates: dict[int, Vec3]
) -> tuple[list[tuple[str, int, int]], list[Vec3]] | None:
    """Cycle keys and 3D points with curved-edge interiors inserted."""
    order = _cycle_edge_order(loop.edges)
    if order is None:
        return None
    first_edge, first_forward = order[0]
    start_vertex = first_edge.v0 if first_forward else first_edge.v1
    keys: list[tuple[str, int, int]] = [("v", start_vertex, 0)]
    points3: list[Vec3] = [coordinates[start_vertex]]
    for edge, forward in order:
        entries = _edge_entries(edge, coordinates)
        if not forward:
            entries.reverse()
        for key, point, _uv in entries[1:]:
            if key == keys[-1]:
                continue
            keys.append(key)
            points3.append(point)
    if keys[-1] == keys[0]:
        keys.pop()
        points3.pop()
    if len(keys) > MAX_FACE_VERTICES:
        return None
    return keys, points3


def _loop_uv(
    loop: _Face,
    keys: list[tuple[str, int, int]],
    coordinates: dict[int, Vec3],
    width: float,
) -> list[Vec2] | None:
    """Parameter-space points of a cylinder loop, in cycle order.

    The same seam vertex can arrive with u at either end of the
    surface range (67.83 vs 5.0 on the measured hole wall); u is
    unwrapped by continuity along the loop so the face polygon stays
    on one sheet.
    """
    order = _cycle_edge_order(loop.edges)
    if order is None:
        return None
    ordered: list[Vec2] = []
    for edge_position, (edge, forward) in enumerate(order):
        entries = _edge_entries(edge, coordinates)
        if not forward:
            entries.reverse()
        segment = entries if edge_position == 0 else entries[1:]
        for _key, _point, uv in segment:
            if uv is None:
                return None
            ordered.append(uv)
    if len(ordered) != len(keys) + 1:
        return None
    ordered.pop()
    unwrapped: list[Vec2] = []
    for uv in ordered:
        u, v = uv
        if unwrapped:
            while u - unwrapped[-1][0] > width / 2.0:
                u -= width
            while unwrapped[-1][0] - u > width / 2.0:
                u += width
        unwrapped.append((u, v))
    return unwrapped


def _is_convex_polygon2d(points2: list[Vec2]) -> bool:
    """Convexity in parameter space; collinear edge points allowed."""
    if len(points2) < 3:
        return False
    scale = max(1.0, *(abs(value) for point in points2 for value in point))
    epsilon = 1e-9 * scale * scale
    signs = set()
    for index in range(len(points2)):
        turn = _orientation(
            points2[index - 1], points2[index], points2[(index + 1) % len(points2)]
        )
        if abs(turn) > epsilon:
            signs.add(turn > 0.0)
    return len(signs) == 1


def _triangulate_cylinder_face(
    loop: _Face, coordinates: dict[int, Vec3]
) -> list[tuple[tuple[str, int, int], ...]] | None:
    """Triangulate a cylinder face as an arc-by-axial strip.

    The measured hole-wall faces are rectangles in parameter space:
    two arc edges (subdivided) joined by two axial edges. Quads
    between corresponding arc points keep the tessellation on the
    cylinder surface instead of fanning chords across it.
    """
    order = _cycle_edge_order(loop.edges)
    if order is None or len(order) != 4:
        return None
    # Rotate the cycle so an arc edge (one carrying interior points)
    # comes first; the walk start vertex is arbitrary.
    for rotation in range(4):
        rotated = order[rotation:] + order[:rotation]
        if len(rotated[0][0].mid_points) >= 1 and len(rotated[2][0].mid_points) >= 1:
            order = rotated
            break
    else:
        return None
    arcs: list[list[tuple[str, int, int]]] = []
    for position, (edge, forward) in enumerate(order):
        entries = _edge_entries(edge, coordinates)
        if not forward:
            entries.reverse()
        keys = [key for key, _point, _uv in entries]
        if position % 2 == 0:
            if len(keys) < 3:
                return None
            arcs.append(keys)
        elif len(keys) != 2:
            return None
    first_arc, second_arc = arcs
    if len(first_arc) != len(second_arc):
        return None
    second_arc.reverse()
    triangles: list[tuple[tuple[str, int, int], ...]] = []
    for index in range(len(first_arc) - 1):
        triangles.append(
            (first_arc[index], first_arc[index + 1], second_arc[index + 1])
        )
        triangles.append((first_arc[index], second_arc[index + 1], second_arc[index]))
    return triangles


def _solve_vertex_coordinates(
    faces: list[_Face],
) -> tuple[dict[int, Vec3], float] | None:
    edges = [edge for face in faces for edge in face.edges]
    scale = max(
        1.0,
        *(
            abs(value)
            for edge in edges
            for point in (edge.p0, edge.p1)
            for value in point
        ),
    )
    tolerance = 64.0 * math.ulp(scale)
    solutions: list[dict[int, Vec3]] = []
    pending = [(0, {})]
    nodes = 0
    while pending and nodes < MAX_ASSIGNMENT_NODES and len(solutions) < 2:
        index, known = pending.pop()
        nodes += 1
        if index == len(edges):
            solutions.append(known)
            continue
        edge = edges[index]
        options = (
            ((edge.v0, edge.p0), (edge.v1, edge.p1)),
            ((edge.v0, edge.p1), (edge.v1, edge.p0)),
        )
        for assignment in reversed(options):
            updated = dict(known)
            consistent = True
            for vertex_id, point in assignment:
                prior = updated.get(vertex_id)
                if prior is not None and math.dist(prior, point) > tolerance:
                    consistent = False
                    break
                if prior is None:
                    updated[vertex_id] = point
            if consistent:
                pending.append((index + 1, updated))

    if pending or len(solutions) != 1:
        return None
    return solutions[0], tolerance


def _face_cycle(edges: tuple[_Edge, ...]) -> list[int] | None:
    adjacency: dict[int, list[int]] = collections.defaultdict(list)
    edge_vertices = []
    for index, edge in enumerate(edges):
        adjacency[edge.v0].append(index)
        adjacency[edge.v1].append(index)
        edge_vertices.append((edge.v0, edge.v1))
    if any(len(incident) != 2 for incident in adjacency.values()):
        return None
    start = min(adjacency)
    current = start
    previous_edge = None
    cycle = [start]
    used = set()
    while True:
        candidates = [index for index in adjacency[current] if index != previous_edge]
        if not candidates:
            return None
        edge_index = min(candidates) if previous_edge is None else candidates[0]
        if edge_index in used:
            return None
        used.add(edge_index)
        v0, v1 = edge_vertices[edge_index]
        following = v1 if current == v0 else v0
        if following == start:
            break
        if following in cycle:
            return None
        cycle.append(following)
        current, previous_edge = following, edge_index
    return cycle if len(used) == len(edges) and len(cycle) == len(adjacency) else None


def _newell_normal(points: list[Vec3]) -> Vec3 | None:
    if len(points) < 3:
        return None
    normal = [0.0, 0.0, 0.0]
    for first, second in zip(points, points[1:] + points[:1], strict=True):
        normal[0] += (first[1] - second[1]) * (first[2] + second[2])
        normal[1] += (first[2] - second[2]) * (first[0] + second[0])
        normal[2] += (first[0] - second[0]) * (first[1] + second[1])
    if not all(math.isfinite(value) for value in normal):
        return None
    if sum(value * value for value in normal) == 0.0:
        return None
    return tuple(normal)  # type: ignore[return-value]


def _is_convex_polygon(points: list[Vec3], tolerance: float) -> bool:
    normal = _newell_normal(points)
    if normal is None:
        return False
    axis = max(range(3), key=lambda index: abs(normal[index]))
    projected = [
        tuple(point[index] for index in range(3) if index != axis) for point in points
    ]
    scale = max(1.0, *(abs(value) for point in projected for value in point))
    epsilon = tolerance * scale
    turns = []
    for index in range(len(projected)):
        a = projected[index - 1]
        b = projected[index]
        c = projected[(index + 1) % len(projected)]
        turn = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(turn) <= epsilon:
            return False
        turns.append(turn > 0.0)
    if len(set(turns)) != 1:
        return False
    origin = points[0]
    norm = math.sqrt(sum(value * value for value in normal))
    return all(
        abs(sum(normal[i] * (point[i] - origin[i]) for i in range(3)))
        <= tolerance * norm
        for point in points
    )


def _one_triangle_component(triangles: list[Triangle]) -> bool:
    if not triangles:
        return False
    parent = list(range(len(triangles)))

    def find(item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(first: int, second: int) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parent[second_root] = first_root

    owners: dict[tuple[int, int], int] = {}
    for triangle_index, (a, b, c) in enumerate(triangles):
        for first, second in ((a, b), (b, c), (c, a)):
            edge = (first, second) if first < second else (second, first)
            prior = owners.setdefault(edge, triangle_index)
            union(prior, triangle_index)
    return len({find(index) for index in range(len(triangles))}) == 1


def _project(point: Vec3, origin: Vec3, u_axis: Vec3, v_axis: Vec3) -> Vec2:
    delta = tuple(point[i] - origin[i] for i in range(3))
    return (
        sum(delta[i] * u_axis[i] for i in range(3)),
        sum(delta[i] * v_axis[i] for i in range(3)),
    )


def _signed_area(points2: list[Vec2]) -> float:
    return 0.5 * sum(
        points2[index][0] * points2[(index + 1) % len(points2)][1]
        - points2[(index + 1) % len(points2)][0] * points2[index][1]
        for index in range(len(points2))
    )


def _point_in_polygon(point: Vec2, polygon: list[Vec2]) -> bool:
    """Strict ray-casting membership; boundary points measure outside."""
    x, y = point
    inside = False
    for index in range(len(polygon)):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % len(polygon)]
        if (y1 > y) != (y2 > y):
            x_cross = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < x_cross:
                inside = not inside
    return inside


def _orientation(a: Vec2, b: Vec2, c: Vec2) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_cross(first: Vec2, second: Vec2, third: Vec2, fourth: Vec2) -> bool:
    """Proper crossings only; collinear touches are not crossings."""
    d1 = _orientation(third, fourth, first)
    d2 = _orientation(third, fourth, second)
    d3 = _orientation(first, second, third)
    d4 = _orientation(first, second, fourth)
    return ((d1 > 0.0) != (d2 > 0.0)) and ((d3 > 0.0) != (d4 > 0.0))


def _point_on_segment(point: Vec2, start: Vec2, end: Vec2) -> bool:
    if _orientation(start, end, point) != 0.0:
        return False
    return min(start[0], end[0]) <= point[0] <= max(start[0], end[0]) and min(
        start[1], end[1]
    ) <= point[1] <= max(start[1], end[1])


def _triangulate_loops(
    polygons: list[tuple[list[int], list[Vec2], float]],
) -> list[tuple[int, int, int]] | None:
    """Triangulate one face: the largest loop is the outer boundary.

    Every other loop must be a convex hole strictly inside it, pairwise
    disjoint from the remaining holes. Holes are bridged into the outer
    loop one at a time and the merged weakly-simple polygon is ear
    clipped; the result must reproduce outer-minus-holes area exactly.
    """
    ordered = sorted(polygons, key=lambda polygon: -polygon[2])
    outer_ids, outer_points, outer_area = ordered[0]
    holes = ordered[1:]
    if any(hole_area >= outer_area for _, _, hole_area in holes):
        return None
    for hole_ids, hole_points, _ in holes:
        if not all(_point_in_polygon(point, outer_points) for point in hole_points):
            return None
    for index, (_, first_points, _) in enumerate(holes):
        for second_points in (hole[1] for hole in holes[index + 1 :]):
            if any(
                _point_in_polygon(point, second_points) for point in first_points
            ) or any(
                _segments_cross(
                    first_points[i],
                    first_points[(i + 1) % len(first_points)],
                    second_points[j],
                    second_points[(j + 1) % len(second_points)],
                )
                for i in range(len(first_points))
                for j in range(len(second_points))
            ):
                return None

    if _signed_area(outer_points) < 0.0:
        outer_ids = outer_ids[::-1]
        outer_points = outer_points[::-1]
    merged_ids = list(outer_ids)
    merged_points = list(outer_points)
    hole_polygons = [points for _, points, _ in holes]
    for hole_ids, hole_points, _ in holes:
        if _signed_area(hole_points) > 0.0:
            hole_ids = hole_ids[::-1]
            hole_points = hole_points[::-1]
        merged = _bridge_hole(
            merged_ids,
            merged_points,
            outer_points,
            hole_polygons,
            hole_ids,
            hole_points,
        )
        if merged is None:
            return None
        merged_ids, merged_points = merged

    if not holes and _is_convex_polygon2d(outer_points):
        # Fan from the first corner: collinear parameter-space points
        # on a straight UV edge (arc subdivisions of a cylinder face)
        # stall ear clipping, while their 3D triangles are valid and
        # carry the shared rim edges the adjacent faces need.
        triangles = [
            (merged_ids[0], merged_ids[index], merged_ids[index + 1])
            for index in range(1, len(merged_ids) - 1)
        ]
    else:
        triangles = _ear_clip(merged_points, merged_ids)
    if triangles is None:
        return None
    points_by_id = dict(zip(outer_ids, outer_points, strict=True))
    for hole_ids, hole_points, _ in holes:
        points_by_id.update(zip(hole_ids, hole_points, strict=True))
    triangulated_area = sum(
        abs(_signed_area([points_by_id[a], points_by_id[b], points_by_id[c]]))
        for a, b, c in triangles
    )
    expected_area = outer_area - sum(hole_area for _, _, hole_area in holes)
    if abs(triangulated_area - expected_area) > max(1e-9 * triangulated_area, 1e-9):
        return None
    return triangles


def _bridge_hole(
    merged_ids: list[int],
    merged_points: list[Vec2],
    outer_points: list[Vec2],
    hole_polygons: list[list[Vec2]],
    hole_ids: list[int],
    hole_points: list[Vec2],
) -> tuple[list[int], list[Vec2]] | None:
    """Splice one clockwise hole into the merged polygon by a bridge."""
    hole_start = max(
        range(len(hole_points)),
        key=lambda index: (hole_points[index][0], hole_points[index][1]),
    )
    hole_point = hole_points[hole_start]
    rotated_ids = [
        hole_ids[(hole_start + i) % len(hole_ids)] for i in range(len(hole_ids))
    ]
    rotated_points = [
        hole_points[(hole_start + i) % len(hole_points)]
        for i in range(len(hole_points))
    ]
    candidates = sorted(
        range(len(merged_points)),
        key=lambda index: math.dist(merged_points[index], hole_point),
    )
    for bridge_index in candidates:
        bridge_point = merged_points[bridge_index]
        if bridge_point == hole_point:
            continue
        midpoint = (
            (hole_point[0] + bridge_point[0]) / 2.0,
            (hole_point[1] + bridge_point[1]) / 2.0,
        )
        if not _point_in_polygon(midpoint, outer_points):
            continue
        if any(_point_in_polygon(midpoint, hole) for hole in hole_polygons):
            continue
        if _segment_blocked(hole_point, bridge_point, merged_points, bridge_index):
            continue
        if _segment_blocked(hole_point, bridge_point, hole_points, hole_start):
            continue
        return (
            merged_ids[: bridge_index + 1]
            + rotated_ids
            + [rotated_ids[0], merged_ids[bridge_index]]
            + merged_ids[bridge_index + 1 :],
            merged_points[: bridge_index + 1]
            + rotated_points
            + [hole_point, bridge_point]
            + merged_points[bridge_index + 1 :],
        )
    return None


def _segment_blocked(
    start: Vec2, end: Vec2, polygon: list[Vec2], endpoint_index: int
) -> bool:
    """True when a bridge segment crosses or passes through the polygon."""
    count = len(polygon)
    for index in range(count):
        if index in (endpoint_index, (endpoint_index - 1) % count):
            continue
        if _segments_cross(start, end, polygon[index], polygon[(index + 1) % count]):
            return True
    return any(
        _point_on_segment(point, start, end)
        for index, point in enumerate(polygon)
        if index != endpoint_index and point != start and point != end
    )


def _ear_clip(
    points: list[Vec2], vertex_ids: list[int]
) -> list[tuple[int, int, int]] | None:
    remaining = list(range(len(points)))
    triangles: list[tuple[int, int, int]] = []
    guard = 0
    while len(remaining) > 3:
        guard += 1
        if guard > len(points) * len(points) + 16:
            return None
        clipped = False
        for position in range(len(remaining)):
            previous = remaining[position - 1]
            current = remaining[position]
            following = remaining[(position + 1) % len(remaining)]
            if (
                _orientation(points[previous], points[current], points[following])
                <= 0.0
            ):
                continue
            if any(
                index not in (previous, current, following)
                and _orientation(points[previous], points[current], points[index]) > 0.0
                and _orientation(points[current], points[following], points[index])
                > 0.0
                and _orientation(points[following], points[previous], points[index])
                > 0.0
                for index in remaining
            ):
                continue
            triangles.append(
                (vertex_ids[previous], vertex_ids[current], vertex_ids[following])
            )
            del remaining[position]
            clipped = True
            break
        if not clipped:
            return None
    triangles.append(
        (
            vertex_ids[remaining[0]],
            vertex_ids[remaining[1]],
            vertex_ids[remaining[2]],
        )
    )
    if (
        _orientation(points[remaining[0]], points[remaining[1]], points[remaining[2]])
        <= 0.0
    ):
        return None
    return triangles


def _orient_shell(
    indexed_faces: list[list[Triangle]],
) -> list[Triangle] | None:
    """Flip whole faces until every shared edge runs in opposite senses."""
    edge_faces: dict[tuple[int, int], list[tuple[int, tuple[int, int]]]] = (
        collections.defaultdict(list)
    )
    for face_index, triangles in enumerate(indexed_faces):
        for triangle in triangles:
            for first, second in (
                (triangle[0], triangle[1]),
                (triangle[1], triangle[2]),
                (triangle[2], triangle[0]),
            ):
                key = (first, second) if first < second else (second, first)
                edge_faces[key].append((face_index, (first, second)))
    adjacency: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    for uses in edge_faces.values():
        if len(uses) != 2:
            continue
        (first_face, first_direction), (second_face, second_direction) = uses
        if first_face == second_face:
            continue
        different_parity = 1 if first_direction == second_direction else 0
        adjacency[first_face].append((second_face, different_parity))
        adjacency[second_face].append((first_face, different_parity))
    parity: dict[int, int] = {}
    for start in range(len(indexed_faces)):
        if start in parity:
            continue
        parity[start] = 0
        stack = [start]
        while stack:
            face = stack.pop()
            for neighbour, different_parity in adjacency[face]:
                wanted = parity[face] ^ different_parity
                if neighbour in parity:
                    if parity[neighbour] != wanted:
                        return None
                else:
                    parity[neighbour] = wanted
                    stack.append(neighbour)
    triangles: list[Triangle] = []
    for face_index, face_triangles in enumerate(indexed_faces):
        for triangle in face_triangles:
            triangles.append(
                (triangle[0], triangle[2], triangle[1])
                if parity[face_index]
                else triangle
            )
    return triangles


def _signed_volume(vertices: tuple[Vec3, ...], triangles: list[Triangle]) -> float:
    return math.fsum(
        (
            vertices[a][0]
            * (vertices[b][1] * vertices[c][2] - vertices[b][2] * vertices[c][1])
            + vertices[a][1]
            * (vertices[b][2] * vertices[c][0] - vertices[b][0] * vertices[c][2])
            + vertices[a][2]
            * (vertices[b][0] * vertices[c][1] - vertices[b][1] * vertices[c][0])
        )
        / 6.0
        for a, b, c in triangles
    )
