"""The face-gp side channel (cp-02): per-triangle face ids and metadata.

The ``CATSurfacicRep`` patch route used to export as a bare segmentation
(``provenance="segmented"``): the folded mesh carried no per-triangle
record.  The scan now propagates every gated sub-record through the
unordered dedup and the incremental edge guard, so the surviving
triangles keep their originating sub-record (marker, offset, native
color) and the export's ``FaceGroup`` provenance is ``"record"``.

Every fixture here is synthetic bytes built in this module; no corpus
binary is read.  Pinned decisions:

- the tracked export is bit-for-bit the default export's
  ``(summary, vertices, triangles)``;
- a fully deduplicated member and a guard-refused member leave no face
  entry, and ``tri_face_ids`` stays parallel to the triangles;
- both framings (``0x51`` face-GP, ``0x50`` counter table) name their
  marker, the sub-record offset and the native BGR color read back as
  RGB.
"""

from __future__ import annotations

import struct

from catpart.geometry import face_gp
from catpart.geometry.export import _export_data, export_mesh_with_faces

import fixtures_gen

POINTS = [(10.0 * i, 5.0 * (i % 3), 2.0 + i) for i in range(12)]


def _declared_array(points) -> bytes:
    floats = [value for point in points for value in point]
    return (
        struct.pack("<I", len(floats))
        + struct.pack("<I", 1)
        + b"".join(struct.pack("<f", value) for value in floats)
    )


def _header(flag: int, rgb: tuple[int, int, int]) -> bytes:
    red, green, blue = rgb
    return (
        b"\x30\x04\x04\xff\xff"
        + bytes([blue, green, red])
        + bytes([flag])
        + b"\x11" * (face_gp.HEADER_AT - 9)
    )


def _face_gp_record(tris, rgb) -> bytes:
    body = b"\xff\x7f"
    for tri in tris:
        body += b"".join(struct.pack(">H", 3 * vertex) for vertex in tri)
    header = struct.pack("<4I", face_gp.KIND_FACE_GP, len(tris), 0, 0)
    return _header(face_gp.FLAG_FACE_GP, rgb) + header + body + b"\x00"


def _counter_table_record(tris, rgb) -> bytes:
    stream = b""
    for tri in tris:
        stream += b"".join(struct.pack(">H", 3 * vertex) for vertex in tri)
    header = struct.pack("<4I", face_gp.KIND_COUNTER_TABLE, len(tris), 0, 0)
    pad = b"\x00" * (face_gp.COUNTER_TABLE_AT - face_gp.HEADER_AT - 16)
    return (
        _header(face_gp.FLAG_COUNTER_TABLE, rgb)
        + header
        + pad
        + stream
        + b"\x00"
    )


def _span(*subs) -> bytes:
    return (
        struct.pack("<I", 14)
        + b"CATSurfacicRep"
        + _declared_array(POINTS)
        + b"".join(subs)
        + struct.pack("<I", 11)
        + b"CAT3DBagRep"
    )


A_COLOR = (0x30, 0x20, 0x10)
B_COLOR = (0x60, 0x50, 0x40)
C_COLOR = (0x90, 0x80, 0x70)


def _fixture():
    """A span with a kept member, a partly-deduped member and a refused one."""
    first = _face_gp_record([(0, 1, 2), (2, 3, 4)], A_COLOR)
    second = _counter_table_record([(2, 1, 0), (5, 6, 7)], B_COLOR)
    # self-manifold (edge 0-1 twice) but tips the assembled edge 0-1 past
    # two uses once the first member is folded: the guard refuses it whole
    third = _face_gp_record([(0, 1, 8), (0, 1, 9)], C_COLOR)
    body = _span(first, second, third)
    prefix = fixtures_gen.storage_property_block(
        b"CATPrtCont", b"CATContainer"
    ) + b"\x00" * 64
    return prefix + body, body, (first, second, third), len(prefix)


def test_tracked_export_is_bit_identical() -> None:
    data, _body, _subs, _prefix = _fixture()
    baseline = _export_data(data)
    tracked = _export_data(data, track_faces=True)
    assert tracked[:3] == baseline
    summary, vertices, triangles, _track = tracked
    assert summary["bagrep_face_gp"]["records"] == 1
    assert vertices and triangles


def test_face_groups_are_records_with_marker_offset_and_rgb() -> None:
    data, body, subs, prefix = _fixture()
    _summary, _vertices, _triangles, groups = export_mesh_with_faces(data)
    assert groups
    assert {group.provenance for group in groups} == {"record"}
    assert all(group.source_marker in {"0x51", "0x50"} for group in groups)
    assert {group.source_marker for group in groups} == {"0x51", "0x50"}

    offsets = {
        prefix + body.find(sub): color
        for sub, color in zip(subs, (A_COLOR, B_COLOR, C_COLOR))
    }
    for group in groups:
        assert group.source_offset in offsets
        assert group.rgb == offsets[group.source_offset]


def test_dedup_and_guard_keep_the_side_channel_aligned() -> None:
    data, body, subs, prefix = _fixture()
    scan = face_gp.scan_part(data)
    assert scan is not None
    assert scan.dedup_dropped == 1
    assert scan.guard_refused == 1
    assert len(scan.tri_face_ids) == len(scan.triangles) == 3
    assert scan.tri_face_ids == (0, 0, 1)
    # the refused member (id 2) and the fully deduplicated triangle of
    # member 1 leave nothing behind: only members 0 and 1 have metadata
    assert set(scan.face_meta) == {0, 1}
    assert scan.face_meta[0]["source_marker"] == "0x51"
    assert scan.face_meta[1]["source_marker"] == "0x50"
    assert scan.face_meta[0]["rgb"] == A_COLOR
    assert scan.face_meta[1]["rgb"] == B_COLOR
    assert scan.face_meta[0]["source_offset"] == prefix + body.find(subs[0])
    assert scan.face_meta[1]["source_offset"] == prefix + body.find(subs[1])
