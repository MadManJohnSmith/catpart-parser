"""Long-lived contracts for the bounded E5 planar-body export route.

The fixture is a CATPart-shaped byte stream assembled from the measured
class-1 -> class-8 -> class-0 face graph. The exporter may emit triangles
only when edge-use vertex IDs and bounded plane p-curves close as one
convex, closed shell; unresolved or unbounded variants remain unmeshed.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar, mesh
from catpart.schema import load_schema
from catpart.schema.validate import validate

import fixtures_gen


POINTS = (
    (-1.0, -1.0, -1.0),
    (1.0, -1.0, -1.0),
    (1.0, 1.0, -1.0),
    (-1.0, 1.0, -1.0),
    (-1.0, -1.0, 1.0),
    (1.0, -1.0, 1.0),
    (1.0, 1.0, 1.0),
    (-1.0, 1.0, 1.0),
)
FACES = (
    (0, 3, 2, 1),  # z-
    (4, 5, 6, 7),  # z+
    (0, 1, 5, 4),  # y-
    (3, 7, 6, 2),  # y+
    (0, 4, 7, 3),  # x-
    (1, 2, 6, 5),  # x+
)


def _ref(value: int) -> bytes:
    if value < 0x80:
        return bytes((0x80 + value,))
    if value <= 0xFFFF:
        return b"\x18" + struct.pack("<H", value)
    raise ValueError(
        "synthetic record IDs stay within the measured u16 reference dialect"
    )


def _refs(values: tuple[int, ...]) -> bytes:
    if len(values) > 0x7F:
        raise ValueError(
            "synthetic reference lists stay within the measured count dialect"
        )
    return bytes((0x80 + len(values),)) + b"".join(_ref(value) for value in values)


def _record(record_id: int, record_class: int, payload: bytes) -> bytes:
    return (
        b"\xe5\x0d\x03"
        + struct.pack("<HII", record_class, len(payload), record_id)
        + payload
    )


def _cube_part(
    *,
    native_end: float = 1.0,
    extra_link: bool = False,
    parameter_mismatch: bool = False,
    scale: float = 1.0,
) -> bytes:
    """Build a six-face cube using observed E5 reference and trailer forms."""
    records: list[bytes] = []
    # Start above the one-byte reference range to exercise the measured
    # 0x18 + u16 record-reference token in the positive route.
    next_id = 200
    points3 = tuple(tuple(scale * value for value in point) for point in POINTS)

    def alloc() -> int:
        nonlocal next_id
        value = next_id
        next_id += 1
        return value

    link_id, body_id = alloc(), alloc()
    face_ids = tuple(alloc() for _ in FACES)
    plane_ids = tuple(alloc() for _ in FACES)
    loop_ids = tuple(alloc() for _ in FACES)
    vertex_ids = tuple(alloc() for _ in POINTS)

    records.append(_record(link_id, 0x0001, _refs((body_id,))))
    records.append(
        _record(
            body_id,
            0x0008,
            _refs(face_ids) + bytes.fromhex("8601000100ffff0100ffffffff0100ffff"),
        )
    )
    if extra_link:
        records.append(_record(alloc(), 0x0001, _refs((body_id,))))

    for face_index, face_vertices in enumerate(FACES):
        plane_id = plane_ids[face_index]
        loop_id = loop_ids[face_index]
        points = [points3[index] for index in face_vertices]
        origin = points[0]
        u_delta = tuple(points[1][axis] - origin[axis] for axis in range(3))
        v_delta = tuple(points[3][axis] - origin[axis] for axis in range(3))
        u_length = math.sqrt(sum(value * value for value in u_delta))
        v_length = math.sqrt(sum(value * value for value in v_delta))
        u_axis = tuple(value / u_length for value in u_delta)
        v_axis = tuple(value / v_length for value in v_delta)
        plane_values = (
            *origin,
            *u_axis,
            *v_axis,
            1.0,
            1.0,
            -1_000_000.0,
            1_000_000.0,
            -1_000_000.0,
            1_000_000.0,
        )
        records.append(
            _record(plane_id, 0x00C8, b"\x80" + struct.pack("<15d", *plane_values))
        )

        edge_refs: list[int] = []
        for edge_index in range(4):
            start_index = face_vertices[edge_index]
            end_index = face_vertices[(edge_index + 1) % 4]
            start_point, end_point = points3[start_index], points3[end_index]
            start_local = (
                sum(
                    (start_point[axis] - origin[axis]) * u_axis[axis]
                    for axis in range(3)
                ),
                sum(
                    (start_point[axis] - origin[axis]) * v_axis[axis]
                    for axis in range(3)
                ),
            )
            end_local = (
                sum(
                    (end_point[axis] - origin[axis]) * u_axis[axis] for axis in range(3)
                ),
                sum(
                    (end_point[axis] - origin[axis]) * v_axis[axis] for axis in range(3)
                ),
            )
            pcurve_id, edge_id, curve_id = alloc(), alloc(), alloc()
            start_parameter_id, end_parameter_id = alloc(), alloc()
            pcurve = _refs((plane_id,)) + struct.pack(
                "<8d",
                *start_local,
                -6.637330037401465e302,
                end_local[0] - start_local[0],
                end_local[1] - start_local[1],
                0.0,
                native_end,
                1.0,
            )

            def parameter(value: float) -> bytes:
                paired_value = value + 1.0 if parameter_mismatch else value
                return (
                    _refs((curve_id, pcurve_id))
                    + b"\x02"
                    + struct.pack("<dI", value, 1)
                    + struct.pack("<dI", paired_value, 1)
                    + b"\x00\x00\x00"
                )

            edge_use = _refs(
                (
                    curve_id,
                    vertex_ids[start_index],
                    vertex_ids[end_index],
                    start_parameter_id,
                    end_parameter_id,
                )
            ) + (b"\x01\x00\x80" if edge_index % 2 else b"\x21")

            records.extend(
                (
                    _record(pcurve_id, 0x0096, pcurve),
                    _record(edge_id, 0x00FF, edge_use),
                    _record(curve_id, 0x00C0, _refs((pcurve_id,)) + b"\x00"),
                    _record(start_parameter_id, 0x000E, parameter(0.0)),
                    _record(end_parameter_id, 0x000E, parameter(native_end)),
                )
            )
            edge_refs.extend((pcurve_id, edge_id))

        loop_payload = _refs((*edge_refs, plane_id)) + bytes.fromhex(
            "8401000100ffffffff0100ffff010001000100010001000100ffff0100ffff0000"
        )
        records.append(_record(loop_id, 0x0209, loop_payload))
        face_tail = b"\x01\x00" if face_index % 2 == 0 else b"\xff\xff"
        records.append(
            _record(
                face_ids[face_index], 0x0000, _refs((plane_id, loop_id)) + face_tail
            )
        )

    body = b"".join(records)
    payload = (
        fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + body
    )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600,
    )


def test_bounded_e5_body_exports_a_closed_mesh_that_passes_the_existing_l2_gate(
    tmp_path: Path,
) -> None:
    part = tmp_path / "bounded-planar-body.CATPart"
    part.write_bytes(_cube_part())

    summary = build_export(part, tmp_path / "bounded-planar-body.ply")
    validate(summary, load_schema("export-summary-v1"))
    l2 = _score_export(summary)

    assert l2["status"] == L2_PASS
    assert summary["vertex_count"] == 8
    assert summary["triangle_count"] == 12
    assert summary["degenerate_triangle_count"] == 0
    assert summary["mesh"] == {
        "edge_count": 18,
        "manifold": True,
        "closed": True,
        "oriented": True,
        "boundary_edge_count": 0,
    }
    assert summary["e5_planar_body"]["body_selection"] == "unique-largest-linked-body"
    assert summary["e5_planar_body"]["planar_faces_convex"] is True
    assert summary["warnings"][-1]["class"] == "e5-planar-body-meshed"


def test_e5_body_decoder_uses_the_catia_record_graph_and_keeps_edge_faces() -> None:
    decoded = e5_planar.decode(_cube_part())

    assert decoded is not None
    assert len(decoded.face_ids) == 6
    assert len(decoded.vertices) == 8
    assert len(decoded.triangles) == 12
    assert set(decoded.triangle_face_ids) == set(decoded.face_ids)
    stats = mesh.mesh_stats(decoded.triangles)
    assert stats.closed and stats.manifold and stats.oriented


def test_unbounded_pcurve_and_ambiguous_root_do_not_produce_a_mesh() -> None:
    assert e5_planar.decode(_cube_part(native_end=1_000_000.0)) is None
    assert e5_planar.decode(_cube_part(extra_link=True)) is None
    assert e5_planar.decode(_cube_part(parameter_mismatch=True)) is None
    assert e5_planar.decode(_cube_part(scale=100_001.0)) is None


def test_large_ambiguous_endpoint_search_fails_closed_without_python_recursion() -> (
    None
):
    edge = e5_planar._Edge(
        v0=1,
        v1=2,
        p0=(0.0, 0.0, 0.0),
        p1=(1.0, 0.0, 0.0),
    )
    face = e5_planar._Face(face_id=3, edges=(edge,) * 1100)

    assert e5_planar._solve_vertex_coordinates([face]) is None


STEPPED_POINTS = (
    (-2.0, -1.0, 0.0),
    (2.0, -1.0, 0.0),
    (2.0, 1.0, 0.0),
    (-2.0, 1.0, 0.0),
    (-2.0, -1.0, 1.0),
    (2.0, -1.0, 1.0),
    (2.0, 1.0, 1.0),
    (-2.0, 1.0, 1.0),
    (-1.0, -0.5, 2.0),
    (1.0, -0.5, 2.0),
    (1.0, 0.5, 2.0),
    (-1.0, 0.5, 2.0),
    (-1.0, -0.5, 1.0),
    (1.0, -0.5, 1.0),
    (1.0, 0.5, 1.0),
    (-1.0, 0.5, 1.0),
)
# Each face is a list of loops; the base top face carries the boss
# footprint as a second (hole) loop, as in a fused stepped solid.
STEPPED_FACES = (
    ((3, 2, 1, 0),),
    ((0, 1, 5, 4),),
    ((3, 7, 6, 2),),
    ((0, 4, 7, 3),),
    ((1, 2, 6, 5),),
    ((4, 5, 6, 7), (12, 13, 14, 15)),
    ((12, 13, 9, 8),),
    ((15, 11, 10, 14),),
    ((12, 8, 11, 15),),
    ((13, 14, 10, 9),),
    ((8, 9, 10, 11),),
)


def _stepped_part(*, tie_largest_body: bool = False) -> bytes:
    """Build a fused base+boss part: three linked bodies, 11-face largest."""
    records: list[bytes] = []
    next_id = 200

    def alloc() -> int:
        nonlocal next_id
        value = next_id
        next_id += 1
        return value

    def body_tail(face_count: int) -> bytes:
        return (
            bytes((0x80 + face_count,))
            + b"\x01\x00"
            + b"\xff\xff" * face_count
            + b"\xff\xff"
        )

    face_ids = tuple(alloc() for _ in STEPPED_FACES)
    vertex_ids = tuple(alloc() for _ in STEPPED_POINTS)
    fused_id = alloc()
    records.append(
        _record(fused_id, 0x0008, _refs(face_ids) + body_tail(len(face_ids)))
    )
    records.append(_record(alloc(), 0x0001, _refs((fused_id,))))
    for subset in (face_ids[:6], face_ids[5:]):
        subset_id = alloc()
        records.append(
            _record(subset_id, 0x0008, _refs(subset) + body_tail(len(subset)))
        )
        records.append(_record(alloc(), 0x0001, _refs((subset_id,))))
    if tie_largest_body:
        tied_id = alloc()
        records.append(
            _record(tied_id, 0x0008, _refs(face_ids) + body_tail(len(face_ids)))
        )
        records.append(_record(alloc(), 0x0001, _refs((tied_id,))))

    for face_index, loops in enumerate(STEPPED_FACES):
        plane_id = alloc()
        outer = [STEPPED_POINTS[index] for index in loops[0]]
        origin = outer[0]
        u_delta = tuple(outer[1][axis] - origin[axis] for axis in range(3))
        v_delta = tuple(outer[-1][axis] - origin[axis] for axis in range(3))
        u_length = math.sqrt(sum(value * value for value in u_delta))
        v_length = math.sqrt(sum(value * value for value in v_delta))
        u_axis = tuple(value / u_length for value in u_delta)
        v_axis = tuple(value / v_length for value in v_delta)
        plane_values = (
            *origin,
            *u_axis,
            *v_axis,
            1.0,
            1.0,
            -1_000_000.0,
            1_000_000.0,
            -1_000_000.0,
            1_000_000.0,
        )
        records.append(
            _record(plane_id, 0x00C8, b"\x80" + struct.pack("<15d", *plane_values))
        )
        loop_ids: list[int] = []
        for loop in loops:
            edge_refs: list[int] = []
            for edge_index in range(len(loop)):
                start = STEPPED_POINTS[loop[edge_index]]
                end = STEPPED_POINTS[loop[(edge_index + 1) % len(loop)]]
                start_local = (
                    sum(
                        (start[axis] - origin[axis]) * u_axis[axis] for axis in range(3)
                    ),
                    sum(
                        (start[axis] - origin[axis]) * v_axis[axis] for axis in range(3)
                    ),
                )
                end_local = (
                    sum((end[axis] - origin[axis]) * u_axis[axis] for axis in range(3)),
                    sum((end[axis] - origin[axis]) * v_axis[axis] for axis in range(3)),
                )
                pcurve_id, edge_id, curve_id = alloc(), alloc(), alloc()
                start_parameter_id, end_parameter_id = alloc(), alloc()

                def parameter(value: float) -> bytes:
                    return (
                        _refs((curve_id, pcurve_id))
                        + b"\x02"
                        + struct.pack("<dI", value, 1)
                        + struct.pack("<dI", value, 1)
                        + b"\x00\x00\x00"
                    )

                pcurve = _refs((plane_id,)) + struct.pack(
                    "<8d",
                    *start_local,
                    -6.637330037401465e302,
                    end_local[0] - start_local[0],
                    end_local[1] - start_local[1],
                    0.0,
                    1.0,
                    1.0,
                )
                edge_use = (
                    _refs(
                        (
                            curve_id,
                            vertex_ids[loop[edge_index]],
                            vertex_ids[loop[(edge_index + 1) % len(loop)]],
                            start_parameter_id,
                            end_parameter_id,
                        )
                    )
                    + b"\x21"
                )
                records.extend(
                    (
                        _record(pcurve_id, 0x0096, pcurve),
                        _record(edge_id, 0x00FF, edge_use),
                        _record(curve_id, 0x00C0, _refs((pcurve_id,)) + b"\x00"),
                        _record(start_parameter_id, 0x000E, parameter(0.0)),
                        _record(end_parameter_id, 0x000E, parameter(1.0)),
                    )
                )
                edge_refs.extend((pcurve_id, edge_id))
            loop_id = alloc()
            loop_ids.append(loop_id)
            records.append(
                _record(
                    loop_id,
                    0x0209,
                    _refs((*edge_refs, plane_id))
                    + bytes.fromhex(
                        "8401000100ffffffff0100ffff010001000100010001000100ffff0100ffff0000"
                    ),
                )
            )
        records.append(
            _record(
                face_ids[face_index],
                0x0000,
                _refs((plane_id, *loop_ids)) + b"\x01\x00",
            )
        )

    payload = (
        fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + b"".join(records)
    )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600,
    )


def _signed_volume(summary_vertices, triangles) -> float:
    return math.fsum(
        (
            summary_vertices[a][0]
            * (
                summary_vertices[b][1] * summary_vertices[c][2]
                - summary_vertices[b][2] * summary_vertices[c][1]
            )
            + summary_vertices[a][1]
            * (
                summary_vertices[b][2] * summary_vertices[c][0]
                - summary_vertices[b][0] * summary_vertices[c][2]
            )
            + summary_vertices[a][2]
            * (
                summary_vertices[b][0] * summary_vertices[c][1]
                - summary_vertices[b][1] * summary_vertices[c][0]
            )
        )
        / 6.0
        for a, b, c in triangles
    )


def test_stepped_body_with_a_holed_top_face_exports_the_fused_solid(
    tmp_path: Path,
) -> None:
    part = tmp_path / "stepped-planar-body.CATPart"
    part.write_bytes(_stepped_part())

    decoded = e5_planar.decode(_stepped_part())
    assert decoded is not None
    assert len(decoded.face_ids) == 11
    assert len(decoded.vertices) == 16
    assert len(decoded.triangles) == 28
    assert _signed_volume(decoded.vertices, decoded.triangles) == 10.0

    summary = build_export(part, tmp_path / "stepped-planar-body.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert _score_export(summary)["status"] == L2_PASS
    assert summary["triangle_count"] == 28
    assert summary["warnings"][-1]["class"] == "e5-planar-body-meshed"


def test_tied_largest_linked_bodies_do_not_produce_a_mesh() -> None:
    assert e5_planar.decode(_stepped_part(tie_largest_body=True)) is None


def test_existing_mesh_routes_keep_priority_over_the_e5_fallback(
    tmp_path: Path,
) -> None:
    part = tmp_path / "facet-mesh.CATPart"
    part.write_bytes(fixtures_gen.build_fixture("part", seed=7, variant="geometry"))

    summary = build_export(part, tmp_path / "facet-mesh.ply")

    assert summary["triangle_count"] == 12
    assert all(
        warning["class"] != "e5-planar-body-meshed" for warning in summary["warnings"]
    )
