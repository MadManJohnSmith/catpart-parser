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
EDGE_USE = 0xFF
CURVE = 0xC0
LINK = 0x01
BODY = 0x08
PLANE = 0xC8
UNBOUNDED_PARAMETER = 1e6
MAX_FACES = 256
MAX_EDGES = 2048
MAX_FACE_VERTICES = 256
MAX_ASSIGNMENT_NODES = 20000
MAX_MODEL_COORDINATE = grid.COORD_CEIL
_FACE_TAILS = (b"\x01\x00", b"\xff\xff")
_EDGE_USE_TAILS = (
    b"\x21",
    b"\x22",
    b"\x01",
    b"\x02",
    b"\x01\x00\x80",
    b"\xff\xff\x80",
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
    candidates = _linked_bodies(records)
    if not candidates:
        return None
    max_faces = max(len(face_ids) for _, face_ids in candidates)
    winners = [candidate for candidate in candidates if len(candidate[1]) == max_faces]
    if len(winners) != 1:
        return None
    body_id, face_ids = winners[0]

    decoded_faces: list[tuple[int, int, tuple[_Face, ...]]] = []
    edge_count = 0
    for face_id in face_ids:
        decoded = _decode_face(face_id, records)
        if decoded is None:
            return None
        surface_id, loops = decoded
        edge_count += sum(len(loop.edges) for loop in loops)
        if edge_count > MAX_EDGES:
            return None
        decoded_faces.append((face_id, surface_id, loops))

    solved = _solve_vertex_coordinates(
        [loop for _, _, loops in decoded_faces for loop in loops]
    )
    if solved is None:
        return None
    coordinates, tolerance = solved

    per_face_triangles: list[list[Triangle]] = []
    for face_id, surface_id, loops in decoded_faces:
        basis = _plane_basis(records[surface_id][1])
        if basis is None:
            return None
        origin, u_axis, v_axis = basis
        polygons: list[tuple[list[int], list[Vec2], float]] = []
        for loop in loops:
            cycle = _face_cycle(loop.edges)
            if cycle is None or len(cycle) > MAX_FACE_VERTICES:
                return None
            points3 = [coordinates[vertex_id] for vertex_id in cycle]
            if not _is_convex_polygon(points3, tolerance):
                return None
            points2 = [_project(point, origin, u_axis, v_axis) for point in points3]
            polygons.append((cycle, points2, abs(_signed_area(points2))))
        triangles = _triangulate_loops(polygons)
        if triangles is None:
            return None
        per_face_triangles.append(triangles)

    all_vertex_ids = sorted(coordinates)
    if len(all_vertex_ids) < 4:
        return None
    vertices = tuple(coordinates[vertex_id] for vertex_id in all_vertex_ids)
    if not all(
        math.isfinite(value) and abs(value) <= MAX_MODEL_COORDINATE
        for point in vertices
        for value in point
    ):
        return None
    vertex_index = {vertex_id: index for index, vertex_id in enumerate(all_vertex_ids)}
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
        for (face_id, _, _), triangles_for_face in zip(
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
        or len(refs[0]) != 2
        or len(set(refs[0])) != 2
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


def _plane_basis(payload: bytes) -> tuple[Vec3, Vec3, Vec3] | None:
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


def _plane_point(payload: bytes, u: float, v: float) -> Vec3 | None:
    basis = _plane_basis(payload)
    if basis is None:
        return None
    origin, u_axis, v_axis = basis
    point = tuple(origin[i] + u * u_axis[i] + v * v_axis[i] for i in range(3))
    return point if all(math.isfinite(value) for value in point) else None


def _pcurve_endpoints(
    payload: bytes,
    surface_id: int,
    surface_payload: bytes,
    curve_parameters: tuple[float, float],
) -> tuple[Vec3, Vec3] | None:
    refs = _references(payload)
    if refs is None or refs[0] != [surface_id] or len(payload) != refs[1] + 64:
        return None
    u0, v0, sentinel, du, dv, native_start, native_end, marker = struct.unpack_from(
        "<8d", payload, refs[1]
    )
    values = (u0, v0, sentinel, du, dv, native_start, native_end, marker)
    if (
        not all(math.isfinite(value) for value in values)
        or sentinel > -1e250
        or native_start >= native_end
        or abs(native_start) >= UNBOUNDED_PARAMETER
        or abs(native_end) >= UNBOUNDED_PARAMETER
        or any(
            not math.isfinite(value) or abs(value) >= UNBOUNDED_PARAMETER
            for value in curve_parameters
        )
        or marker != 1.0
    ):
        return None
    start = _plane_point(
        surface_payload,
        u0 + du * native_start,
        v0 + dv * native_start,
    )
    end = _plane_point(
        surface_payload,
        u0 + du * native_end,
        v0 + dv * native_end,
    )
    return (start, end) if start is not None and end is not None else None


def _decode_face(
    face_id: int, records: dict[int, tuple[int, bytes]]
) -> tuple[int, tuple[_Face, ...]] | None:
    """Decode one face's surface and every loop it references."""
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
    if surface_record is None or surface_record[0] != PLANE:
        return None

    loops: list[_Face] = []
    for loop_id in loop_ids:
        loop = _decode_loop(loop_id, surface_id, surface_record[1], records)
        if loop is None:
            return None
        loops.append(_Face(face_id=face_id, edges=loop))
    return surface_id, tuple(loops)


def _decode_loop(
    loop_id: int,
    surface_id: int,
    surface_payload: bytes,
    records: dict[int, tuple[int, bytes]],
) -> tuple[_Edge, ...] | None:
    loop_record = records.get(loop_id)
    if loop_record is None or loop_record[0] != LOOP:
        return None
    loop_refs = _references(loop_record[1])
    if loop_refs is None:
        return None
    edge_refs = list(loop_refs[0])
    # The measured writer form appends the surface reference after the
    # edge pairs; its 9+6e tail law differs from the older form's, which
    # this route does not consume.
    if len(edge_refs) % 2 == 0 or edge_refs[-1] != surface_id:
        return None
    edge_refs = edge_refs[:-1]
    edge_count = len(edge_refs) // 2
    if edge_count < 2 or len(loop_record[1]) - loop_refs[1] != 9 + 6 * edge_count:
        return None

    edges: list[_Edge] = []
    for pcurve_id, edge_id in zip(edge_refs[::2], edge_refs[1::2], strict=True):
        edge = _decode_edge(pcurve_id, edge_id, surface_id, surface_payload, records)
        if edge is None:
            return None
        edges.append(edge)
    return tuple(edges)


def _decode_edge(
    pcurve_id: int,
    edge_id: int,
    surface_id: int,
    surface_payload: bytes,
    records: dict[int, tuple[int, bytes]],
) -> _Edge | None:
    pcurve = records.get(pcurve_id)
    edge_use = records.get(edge_id)
    if (
        pcurve is None
        or pcurve[0] != PCURVE
        or edge_use is None
        or edge_use[0] != EDGE_USE
    ):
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
        or curve_record[0] != CURVE
        or (curve_refs := _references(curve_record[1])) is None
        or pcurve_id not in curve_refs[0]
        or start_record is None
        or start_record[0] != PARAMETER
        or end_record is None
        or end_record[0] != PARAMETER
    ):
        return None
    start_values = _parameter_map(start_record[1])
    end_values = _parameter_map(end_record[1])
    if start_values is None or end_values is None:
        return None
    if (
        curve_id not in start_values
        or curve_id not in end_values
        or set(start_values) != set(end_values)
        or len(set(start_values.values())) != 1
        or len(set(end_values.values())) != 1
        or any(
            abs(value) >= UNBOUNDED_PARAMETER
            for value in (*start_values.values(), *end_values.values())
        )
    ):
        return None
    endpoints = _pcurve_endpoints(
        pcurve[1],
        surface_id,
        surface_payload,
        (start_values[curve_id], end_values[curve_id]),
    )
    if endpoints is None:
        return None
    return _Edge(v0=v0, v1=v1, p0=endpoints[0], p1=endpoints[1])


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
