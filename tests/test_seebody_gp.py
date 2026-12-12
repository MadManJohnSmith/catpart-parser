"""Corpus-free tests for the compact see-body face-GP route (W26).

The fixtures build the measured stream in this module:

- the ``04 04 fd ff`` node with its ``ff ff 02 00`` token, the
  ``a5 d4 68 53 00`` LCP header, the 2-bit slot table and the
  ``u32le`` write count (the walk-exact gate);
- the ``0x51`` face record with its optional
  ``[0x20|0x30] 04 04 ff ff <B><G><R>`` native-color header.

Every gate is fail-closed: a wrong write count, a record that does not
close byte-exact or an over-using edge leaves the part without a mesh.
"""

from __future__ import annotations

import struct
import time

from catpart.geometry import build_export, mesh, seebody_gp

SHAPES = {0: 3, 1: 0, 2: 1, 3: 2}

TETRA = [
    (0.0, 0.0, 0.0),
    (10.0, 0.0, 0.0),
    (0.0, 10.0, 0.0),
    (0.0, 0.0, 10.0),
]
TETRA_TRIS = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]

#: six distinct points for the W28 variant fixtures (width 1)
SIX = [
    (0.0, 0.0, 0.0),
    (10.0, 0.0, 0.0),
    (0.0, 10.0, 0.0),
    (0.0, 0.0, 10.0),
    (10.0, 10.0, 0.0),
    (5.0, 5.0, 10.0),
]


def lcp_node(points, slots) -> bytes:
    """A compact node: token, LCP header, slot table, count, written words."""
    n_verts = len(points)
    assert len(slots) == n_verts
    floats = []
    for pt, slot in zip(points, slots):
        shape = SHAPES[slot]
        if shape == 3:
            floats += list(pt)
        elif shape == 2:
            floats += [pt[1], pt[2]]
        elif shape == 1:
            floats += [pt[2]]
    out = b"\x04\x04\xfd\xff"
    out += b"\xff\xff\x02\x00"
    if 3 * n_verts <= 255:
        out += bytes([3 * n_verts])
    else:
        out += b"\xff" + struct.pack("<I", 3 * n_verts)
    out += b"\x11" * 5
    out += b"\xa5\xd4\x68\x53\x00"
    table = bytearray((n_verts + 3) // 4)
    for i, slot in enumerate(slots):
        table[i // 4] |= slot << (2 * (i % 4))
    out += bytes(table)
    out += struct.pack("<I", len(floats))
    out += b"".join(struct.pack("<f", value) for value in floats)
    return out


def face_record(tris, n_verts: int, color=None, tail: bytes = b"\x00") -> bytes:
    """One ``0x51`` compact face record over the node's element space."""
    width = 1 if n_verts <= 255 else 2
    out = b""
    if color is not None:
        r, g, b = color
        out += b"\x30\x04\x04\xff\xff" + bytes([b, g, r])
    out += b"\x51" + struct.pack("<I", 1)
    out += b"\x02\x00\x33\x32"
    out += b"\x22" * 40
    out += struct.pack(">H", 3)
    out += bytes([len(tris), 0, 0])
    out += b"\x33" * 8
    for tri in tris:
        for vertex in tri:
            out += bytes([vertex]) if width == 1 else struct.pack(">H", vertex)
    return out + tail


def compact_part(color=None, tris=TETRA_TRIS, tail=b"\x00") -> bytes:
    return lcp_node(TETRA, [0, 0, 0, 0]) + face_record(tris, len(TETRA), color, tail)


def test_the_tetra_walks_exact_and_exports(tmp_path) -> None:
    path = tmp_path / "tetra.CATPart"
    path.write_bytes(compact_part())
    summary = build_export(path, tmp_path / "tetra.ply")
    assert summary["vertex_count"] == 4
    assert summary["triangle_count"] == 4
    assert summary["degenerate_triangle_count"] == 0
    assert summary["mesh"]["manifold"] is True
    assert summary["mesh"]["closed"] is True
    block = summary["seebody_gp"]
    assert block["source"] == seebody_gp.SOURCE
    assert block["nodes"] == 1
    assert block["records_total"] == 1
    assert block["records_exact_close"] == 1
    assert block["records_accepted"] == 1
    assert block["native_color_count"] == 1
    assert [w["class"] for w in summary["warnings"]] == [
        "seebody-compact-face-gp-meshed"
    ]


def test_the_native_color_header_is_read_bgr_to_rgb() -> None:
    # the header carries <B><G><R> = 10 20 30; the scan exposes RGB
    scan = seebody_gp.scan_part(compact_part(color=(0x30, 0x20, 0x10)))
    assert scan is not None
    assert scan.tri_colors == ((0x30, 0x20, 0x10),) * len(TETRA_TRIS)


def test_a_part_without_a_color_header_uses_catia_lavender_gray() -> None:
    scan = seebody_gp.scan_part(compact_part())
    assert scan is not None
    assert scan.tri_colors == (seebody_gp.DEFAULT_COLOR,) * len(TETRA_TRIS)


def test_a_wrong_write_count_declines_the_node() -> None:
    data = bytearray(compact_part())
    # the count sits right after the 1-byte slot table (4 vertices)
    at = data.find(b"\xa5\xd4\x68\x53\x00") + 5 + 1
    assert struct.unpack_from("<I", data, at)[0] == 12
    struct.pack_into("<I", data, at, 13)
    assert seebody_gp.scan_part(bytes(data)) is None


def test_an_over_using_edge_refuses_the_record() -> None:
    # edge 0-1 appears in all three triangles: the guard refuses the
    # whole record, so no mesh survives
    scan = seebody_gp.scan_part(
        compact_part(tris=[(0, 1, 2), (0, 1, 3), (0, 1, 3)])
    )
    assert scan is None


def test_a_record_that_does_not_close_byte_exact_is_not_emitted() -> None:
    # two trailing bytes after the record's own terminator: the stream
    # stops two bytes short of the extent, the closure gate refuses it
    scan = seebody_gp.scan_part(compact_part(tail=b"\x00\x00\x00"))
    assert scan is None


def test_a_truncated_stream_never_raises() -> None:
    data = compact_part()
    for cut in range(1, len(data), 7):
        assert seebody_gp.scan_part(data[:cut]) is None or isinstance(
            seebody_gp.scan_part(data[:cut]), seebody_gp.SeeBodyScan
        )


def test_the_merged_mesh_is_manifold_by_construction() -> None:
    scan = seebody_gp.scan_part(compact_part())
    assert scan is not None
    assert mesh.mesh_stats(list(scan.triangles)).manifold is True


def test_the_viewer_crease_fixture_decodes_two_native_colors(tmp_path) -> None:
    # The Playwright case (scripts/viewer_acceptance.py) renders this part;
    # the reference pins what the WASM must hand the viewer.
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "fixtures_gen", Path(__file__).with_name("fixtures_gen.py")
    )
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    path = tmp_path / "crease.CATPart"
    path.write_bytes(gen.build_seebody_crease_fixture())
    summary = build_export(path, tmp_path / "crease.ply")
    assert summary["triangle_count"] == 8 and summary["mesh"]["manifold"] is True
    assert summary["seebody_gp"]["native_color_count"] == 2
    scan = seebody_gp.scan_part(path.read_bytes())
    a, c = gen.SEEBODY_CREASE_COLORS
    assert scan.tri_colors == (a,) * 4 + (c,) * 4


# --- the W28 record variants (2026-11-29-facegp-extra-variant.md) ----------


def _header(flag: int) -> bytes:
    """``[0x30] 04 04 ff ff <B><G><R>`` + the event flag byte."""
    return b"\x30\x04\x04\xff\xff" + bytes([0x10, 0x20, 0x30]) + bytes([flag])


def _refs(values, width: int) -> bytes:
    if width == 1:
        return bytes(values)
    return b"".join(struct.pack(">H", v) for v in values)


def a_record(strips, fans, tris=(), width: int = 1, extra: int = 0xFFFF) -> bytes:
    """Format A: the ``extra`` slot carries 0xffff ("no extra"), the kind
    bytes ``00 00`` sit at +55, the u8 counts at +57..59, the 2B flag at
    +60..61 — then 3*nt refs, the STRIPS' counts + their values, the
    FANS' counts + their values (the split tables), then ``00``."""
    out = _header(0x50)
    out += struct.pack("<I", 2)
    out += struct.pack("<H", extra)
    out += b"\x22" * 40
    out += b"\x00\x00"  # kind at +55
    out += bytes([len(tris), len(strips), len(fans)])
    out += b"\x77\x77"  # the 2B flag slot
    out += _refs([v for tri in tris for v in tri], width)
    if strips:
        out += _refs([len(s) for s in strips], width)
        out += _refs([v for s in strips for v in s], width)
    if fans:
        out += _refs([len(f) for f in fans], width)
        out += _refs([v for f in fans for v in f], width)
    return out + b"\x00"


def u_record(strips, fans, tris=(), width: int = 1, extra: int = 0) -> bytes:
    """The W26 up-front body under an ``extra <= 256`` header: one counts
    table (strips then fans), then the values in the same order, then
    ``00``.  This is the reading the fallback must keep first."""
    out = _header(0x50)
    out += struct.pack("<I", 2)
    out += struct.pack("<H", extra)
    out += b"\x22" * 40
    out += b"\x00\x00"  # kind at +55
    out += bytes([len(tris), len(strips), len(fans)])
    out += b"\x77\x77"  # the 2B flag slot
    out += _refs([v for tri in tris for v in tri], width)
    if strips or fans:
        out += _refs([len(s) for s in strips] + [len(f) for f in fans], width)
        out += _refs(
            [v for s in strips for v in s] + [v for f in fans for v in f], width
        )
    return out + b"\x00"


def a51_record(strips, fans, tris=()) -> bytes:
    """Format A-51: the 0x50 header shape with the 0x51 event flag, kind
    ``00 03`` at +55, the 8B normal block at +60..67, then format A's
    split-table body."""
    out = _header(0x51)
    out += struct.pack("<I", 3)
    out += struct.pack("<H", 0)  # extra slot 0 — the kind sits at +55
    out += b"\x22" * 40
    out += b"\x00\x03"  # kind 3 at +55
    out += bytes([len(tris), len(strips), len(fans)])
    out += b"\x44" * 8  # the 8B normal block
    out += _refs([v for tri in tris for v in tri], 1)
    if strips:
        out += bytes([len(s) for s in strips])
        out += bytes([v for s in strips for v in s])
    if fans:
        out += bytes([len(f) for f in fans])
        out += bytes([v for f in fans for v in f])
    return out + b"\x00"


def b_record(tris, strips, width: int = 1, extra: int = 0xFFFF) -> bytes:
    """Format B: the ``ff`` escape at +57 widens the counts to u16le
    (nt at +58, ns at +62, nf at +64 — the nf field is header-only),
    refs from +66, then ONE up-front strips' table + values, then ``00``."""
    out = _header(0x50)
    out += struct.pack("<I", 4)
    out += struct.pack("<H", extra)
    out += b"\x22" * 40
    out += b"\x00\x00"  # kind at +55
    out += b"\xff"  # the escape byte at +57
    out += struct.pack("<H", len(tris))  # nt u16le at +58
    out += b"\x77\x77"  # the 2B flag at +60
    out += struct.pack("<H", len(strips))  # ns u16le at +62
    out += struct.pack("<H", 1)  # nf u16le at +64 (no body counterpart)
    out += _refs([v for tri in tris for v in tri], width)
    if strips:
        out += _refs([len(s) for s in strips], width)
        out += _refs([v for s in strips for v in s], width)
    return out + b"\x00"


def bare51_record(tris, rec_id: int = 6) -> bytes:
    """A ``0x51`` record with no color header (a ``b0`` block may
    precede it): tag, id, bbox, kind, counts, 8B block, refs, ``00``."""
    out = b"\x51" + struct.pack("<I", rec_id)
    out += b"\x02\x00\x33\x32"
    out += b"\x22" * 40
    out += struct.pack(">H", 3)
    out += bytes([len(tris), 0, 0])
    out += b"\x33" * 8
    out += bytes([v for tri in tris for v in tri])
    return out + b"\x00"


def split_51_record(strips, fans, tris=()) -> bytes:
    """A normal ``0x51`` record (the ``02 00 33 32`` tag at +5) carrying
    the split body.  The same-signature 0x51 fan tails are unverified, so
    the 0x50 fallback must not claim them."""
    out = b"\x51" + struct.pack("<I", 7)
    out += b"\x02\x00\x33\x32"
    out += b"\x22" * 40
    out += struct.pack(">H", 3)
    out += bytes([len(tris), len(strips), len(fans)])
    out += b"\x33" * 8
    out += _refs([v for tri in tris for v in tri], 1)
    if strips:
        out += _refs([len(s) for s in strips], 1)
        out += _refs([v for s in strips for v in s], 1)
    if fans:
        out += _refs([len(f) for f in fans], 1)
        out += _refs([v for f in fans for v in f], 1)
    return out + b"\x00"


def test_format_a_extra_ffff_walks_the_split_tables() -> None:
    # strips' counts + values, then the fans' counts + values: the fan
    # count byte sits AFTER the strip values — the W26 up-front law
    # would read it as a third count (0 < 3) and refuse the record
    node = lcp_node(SIX, [0] * 6)
    rec = a_record(strips=[(0, 1, 2, 3), (3, 4, 5)], fans=[(5, 0, 3)])
    scan = seebody_gp.scan_part(node + rec)
    assert scan is not None
    assert scan.records_total == 1
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert len(scan.triangles) == 4
    assert scan.tri_colors == ((0x30, 0x20, 0x10),) * 4
    assert mesh.mesh_stats(list(scan.triangles)).manifold is True


def test_extra_zero_mixed_records_fall_back_to_the_split_tables() -> None:
    # dyn-80 / dyn-79: the measured FlangeForVirtualUsage records carry
    # extra=18 (the W26 up-front header class) but the split body.  The
    # up-front reading overruns; the fallback closes byte-exact only on
    # the split reading, with the explicit triangle prefix preserved.
    node = lcp_node(TETRA, [0] * 4)
    rec = a_record(
        tris=[(0, 2, 1)],
        strips=[(0, 1, 3, 2)],
        fans=[(0, 3, 2)],
        extra=0,
    )
    scan = seebody_gp.scan_part(node + rec)
    assert scan is not None
    assert scan.records_total == 1
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert len(scan.triangles) == 4
    assert scan.triangles[0] == (0, 2, 1)  # the explicit prefix survives
    assert mesh.mesh_stats(list(scan.triangles)).closed is True


def test_the_split_fallback_reads_wide_refs() -> None:
    # the measured records are width 2 (a 300-element node)
    points = SIX + [(1.0 + i, 2.0 + i, 3.0 + i) for i in range(294)]
    node = lcp_node(points, [0] * 6 + [1] * 294)
    rec = a_record(
        strips=[(0, 1, 2, 3), (3, 4, 5)],
        fans=[(5, 0, 3)],
        width=2,
        extra=0,
    )
    scan = seebody_gp.scan_part(node + rec)
    assert scan is not None
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert len(scan.triangles) == 4


def test_split_fallback_discards_speculative_leading_keep_origin() -> None:
    # The failed up-front attempt can read a terminator as ref 0 and cause
    # _KeepResolver to append the initial origin. The successful split
    # reading never refers to that leading keep, so the speculative point
    # must not leak into the exported point pool or its bounding box.
    points = [(0.0, 0.0, 0.0)] + [(10.0 + i, 10.0 + i, 10.0 + i) for i in range(6)]
    node = lcp_node(points, [1, 0, 0, 0, 0, 0, 0])
    rec = a_record(
        strips=[(4, 6, 3)],
        fans=[(1, 2, 3), (1, 2, 5), (3, 4, 5)],
        extra=0,
    )

    scan = seebody_gp.scan_part(node + rec)

    assert scan is not None
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert len(scan.vertices) == 6
    assert min(point[0] for point in scan.vertices) == 10.0


def test_the_split_fallback_does_not_claim_unmeasured_51_tails() -> None:
    # dyn-79: the refused 0x51 tails have the same signature but are
    # unverified; the fallback is limited to the measured 0x50 class.
    node = lcp_node(SIX, [0] * 6)
    rec = split_51_record(strips=[(0, 1, 2, 3), (3, 4, 5)], fans=[(5, 0, 3)])
    assert seebody_gp.scan_part(node + rec) is None


def test_an_upfront_mixed_record_keeps_the_up_front_reading() -> None:
    # an extra=0 mixed record whose body is the W26 order must be read
    # up front; only a non-closing up-front reading reaches the fallback.
    node = lcp_node(SIX, [0] * 6)
    rec = u_record(strips=[(0, 1, 2, 3), (3, 4, 5)], fans=[(5, 0, 3)])
    scan = seebody_gp.scan_part(node + rec)
    assert scan is not None
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert len(scan.triangles) == 4


def test_an_extra_zero_fan_only_record_keeps_the_up_front_reading() -> None:
    # ns == 0: the up-front and split laws are byte-identical, so the
    # fallback is never considered (the measured fan-only records).
    node = lcp_node(TETRA, [0] * 4)
    rec = a_record(
        strips=[],
        fans=[(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)],
        extra=0,
    )
    scan = seebody_gp.scan_part(node + rec)
    assert scan is not None
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert mesh.mesh_stats(list(scan.triangles)).closed is True


def test_the_split_fallback_still_requires_exact_closure() -> None:
    # one padding byte before the record's own terminator: the split
    # reading stops two bytes from the boundary, so the fallback declines.
    node = lcp_node(SIX, [0] * 6)
    rec = a_record(strips=[(0, 1, 2, 3)], fans=[(5, 0, 3)], extra=0)
    assert seebody_gp.scan_part(node + rec[:-1] + b"\x00\x00") is None


def test_the_split_fallback_still_rejects_an_out_of_space_ref() -> None:
    node = lcp_node(SIX, [0] * 6)
    rec = a_record(strips=[(0, 1, 2, 3)], fans=[(5, 0, 99)], extra=0)
    assert seebody_gp.scan_part(node + rec) is None


def test_format_a_records_refuse_when_a_ref_leaves_the_element_space() -> None:
    node = lcp_node(SIX, [0] * 6)
    rec = a_record(strips=[(0, 1, 2, 9)], fans=[])
    assert seebody_gp.scan_part(node + rec) is None


def test_extra_values_between_257_and_fffe_stay_refused() -> None:
    # any other over-256 extra value has no reading: fail closed
    node = lcp_node(SIX, [0] * 6)
    rec = a_record(strips=[(0, 1, 2, 3)], fans=[(5, 0, 3)], extra=0x1234)
    assert seebody_gp.scan_part(node + rec) is None


def test_format_a51_walks_the_8b_block_then_the_split_tables() -> None:
    node = lcp_node(SIX, [0] * 6)
    rec = a51_record(strips=[(0, 1, 2, 3), (3, 4, 5)], fans=[(5, 0, 3)])
    scan = seebody_gp.scan_part(node + rec)
    assert scan is not None
    assert scan.records_total == 1
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert len(scan.triangles) == 4
    assert scan.tri_colors == ((0x30, 0x20, 0x10),) * 4


def test_a_51_flagged_header_without_kind_0003_stays_refused() -> None:
    node = lcp_node(SIX, [0] * 6)
    rec = a51_record(strips=[(0, 1, 2, 3)], fans=[(5, 0, 3)])
    # kind 00 00 at +55 (instead of 00 03) is no measured form
    at = len(node) + 55
    data = bytearray(node + rec)
    assert data[at : at + 2] == b"\x00\x03"
    data[at] = 0x00
    data[at + 1] = 0x00
    assert seebody_gp.scan_part(bytes(data)) is None


def test_format_b_escape_walks_the_wide_counts() -> None:
    node = lcp_node(SIX, [0] * 6)
    rec = b_record(tris=[(5, 0, 3)], strips=[(0, 1, 2, 3)])
    scan = seebody_gp.scan_part(node + rec)
    assert scan is not None
    assert scan.records_total == 1
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert len(scan.triangles) == 3
    assert mesh.mesh_stats(list(scan.triangles)).manifold is True


def test_format_b_over_wide_refs_reads_u16be() -> None:
    # a 300-element node (width 2): the nt/ns header counts stay u16le,
    # the body's refs and strip counts go u16be
    points = SIX + [(1.0 + i, 2.0 + i, 3.0 + i) for i in range(294)]
    node = lcp_node(points, [0] * 6 + [1] * 294)
    rec = b_record(tris=[(0, 2, 4)], strips=[(0, 1, 2, 3)], width=2)
    scan = seebody_gp.scan_part(node + rec)
    assert scan is not None
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert len(scan.triangles) == 3


def test_the_b0_block_is_a_boundary_before_a_bare_51_record() -> None:
    # rec1 closes byte-exact against the b0 block (the block is rec2's
    # boundary); rec2 walks from the block; no color is claimed from it
    node = lcp_node(TETRA, [0] * 4)
    rec1 = face_record([(0, 1, 2), (0, 1, 3)], 4, color=(0x30, 0x20, 0x10))
    rec2 = b"\xb0\x04\x04\xff" + b"\xd9\x00\xff\xff"
    rec2 += bare51_record([(1, 2, 3), (0, 2, 3)])
    scan = seebody_gp.scan_part(node + rec1 + rec2)
    assert scan is not None
    assert scan.records_total == 2
    assert scan.records_exact_close == 2
    assert scan.records_accepted == 2
    assert len(scan.triangles) == 4
    assert mesh.mesh_stats(list(scan.triangles)).closed is True
    # the b0 block claims no color: rec2 keeps rec1's RGB
    assert scan.tri_colors == ((0x30, 0x20, 0x10),) * 4


def test_a_node_final_b0_block_still_refuses_the_record() -> None:
    # 2 of the 6 measured b0 rows: the block is followed by a bare 00
    # and the node end — nothing absorbs it, the record stays refused
    node = lcp_node(TETRA, [0] * 4)
    rec = face_record([(0, 1, 2), (0, 1, 3)], 4)
    data = node + rec + b"\xb0\x04\x04\xff" + b"\xbd\xff\x80\x00" + b"\x00"
    assert seebody_gp.scan_part(data) is None


def count_first_node(points, slots) -> bytes:
    """A compact node under the count-first token form (dyn-30):
    ``ff ff 00 ff`` + u32le float count instead of ``ff ff 02 00`` +
    P1g."""
    n_verts = len(points)
    assert len(slots) == n_verts
    floats = []
    for pt, slot in zip(points, slots):
        shape = SHAPES[slot]
        if shape == 3:
            floats += list(pt)
        elif shape == 2:
            floats += [pt[1], pt[2]]
        elif shape == 1:
            floats += [pt[2]]
    out = b"\x04\x04\xfd\xff"
    out += b"\xff\xff\x00\xff" + struct.pack("<I", 3 * n_verts)
    out += b"\x11" * 5
    out += b"\xa5\xd4\x68\x53\x00"
    table = bytearray((n_verts + 3) // 4)
    for i, slot in enumerate(slots):
        table[i // 4] |= slot << (2 * (i % 4))
    out += bytes(table)
    out += struct.pack("<I", len(floats))
    out += b"".join(struct.pack("<f", value) for value in floats)
    return out


def test_count_first_token_node_decodes():
    """dyn-30: the count-first node form is the only exact-walk node form
    on 9/25 see-body-empty parts; the same walk-exact gate applies."""
    node = count_first_node(TETRA, [0, 0, 0, 0])
    nodes = seebody_gp._find_cgr_nodes(node)
    assert len(nodes) == 1
    _pos, n_verts, _end, elements, layout = nodes[0]
    assert n_verts == len(TETRA)
    assert [pt for _v, pt in elements] == TETRA
    assert layout == "lcp"


def test_count_first_token_node_fails_closed_on_a_wrong_count():
    node = count_first_node(TETRA, [0, 0, 0, 0])
    corrupt = node.replace(struct.pack("<I", 12), struct.pack("<I", 13), 1)
    assert seebody_gp._find_cgr_nodes(corrupt) == []


def full_write_node(points, marker: int = 1) -> bytes:
    """Candidate direct-XYZ node: declared count, CGR header, marker,
    then exactly the declared number of f32 coordinate words."""
    n_floats = 3 * len(points)
    out = bytearray(b"\x04\x04\xfd\xff\xff\xff\x02\x00")
    if n_floats <= 255:
        out.append(n_floats)
    else:
        out.append(0xFF)
        out.extend(struct.pack("<I", n_floats))
    out.extend(b"\x11" * 5)
    out.extend(b"\xa5\xd4\x68\x53")
    out.append(marker)
    out.extend(struct.pack("<" + "f" * n_floats, *(v for p in points for v in p)))
    return bytes(out)


def test_candidate_full_xyz_vertex_region_exports_only_with_exact_face_records(tmp_path) -> None:
    node = full_write_node(TETRA)
    scan = seebody_gp.scan_part(node + face_record(TETRA_TRIS, len(TETRA)))
    assert scan is not None
    assert scan.full_write_nodes == 1
    assert scan.records_exact_close == 1
    assert scan.records_accepted == 1
    assert scan.triangles == tuple(TETRA_TRIS)
    assert mesh.mesh_stats(list(scan.triangles)).closed is True

    source = tmp_path / "candidate-full-write.CATPart"
    source.write_bytes(node + face_record(TETRA_TRIS, len(TETRA)))
    summary = build_export(source, tmp_path / "candidate-full-write.ply")
    assert summary["triangle_count"] == 4
    assert summary["mesh"]["manifold"] is True
    assert summary["seebody_gp"]["full_write_nodes"] == 1
    warning = next(w for w in summary["warnings"] if w["class"] == "seebody-compact-face-gp-meshed")
    assert "candidate direct full-XYZ node" in warning["detail"]


def test_candidate_full_xyz_vertex_region_fails_closed_on_marker_or_record_drift() -> None:
    node = full_write_node(TETRA, marker=2)
    rec = face_record(TETRA_TRIS, len(TETRA))
    assert seebody_gp.scan_part(node + rec) is None

    valid_node = full_write_node(TETRA)
    assert seebody_gp.scan_part(valid_node + rec[:-4]) is None


def test_a_leading_keep_resolves_to_the_origin():
    """dyn-37: slot 0 is a keep (shape 0), so the LCP state is the
    initial origin; a record referencing it exports the origin vertex."""
    node = lcp_node(TETRA, [1, 0, 0, 0])
    scan = seebody_gp.scan_part(node + face_record(TETRA_TRIS, len(TETRA)))
    assert scan is not None
    assert len(scan.vertices) == len(TETRA)  # 3 written + the origin
    assert (0.0, 0.0, 0.0) in scan.vertices
    assert len(scan.triangles) == len(TETRA_TRIS)
    assert scan.records_accepted == 1
    assert mesh.mesh_stats(list(scan.triangles)).closed is True


def test_the_origin_is_not_added_when_no_record_uses_it():
    node = lcp_node(TETRA, [1, 0, 0, 0])
    scan = seebody_gp.scan_part(node + face_record([(1, 2, 3)], len(TETRA)))
    assert scan is not None
    assert len(scan.vertices) == len(TETRA) - 1  # the origin stays out
    assert (0.0, 0.0, 0.0) not in scan.vertices


# --- AUD-06: keep-run resolution is O(1) per reference -----------------------


def _naive_resolve(elems, r):
    """The pre-AUD-06 walk-back, kept as the oracle for the resolver."""
    if r >= len(elems):
        return None
    j = r
    while j >= 0 and elems[j][1] is None:
        j -= 1
    return j if j >= 0 else -1  # -1: the origin


def test_resolving_a_long_keep_run_is_linear():
    """AUD-06: 200k keep slots behind one written element resolve in O(1)
    per reference; the walk-back visits the whole run per reference."""
    elems = [(1, None)] * 200_000
    elems[0] = (0, (1.0, 2.0, 3.0))
    points = []
    resolver = seebody_gp._KeepResolver(elems, points)
    start = time.perf_counter()
    for _ in range(100_000):
        assert resolver.resolve(199_999) == 0
    elapsed = time.perf_counter() - start
    assert elapsed < 10.0, f"200k-slot keep run took {elapsed:.1f}s"


def test_the_keep_resolver_matches_the_naive_walk():
    state = 20261207
    for _ in range(60):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        length = state % 40
        pattern = []
        written = []
        for _i in range(length):
            state = (state * 1103515245 + 12345) & 0x7FFFFFFF
            is_written = state % 3 == 0
            pattern.append(is_written)
            if is_written:
                written.append(len(pattern) - 1)
        elems = [
            (0, (float(i), 0.0, 0.0)) if is_written else (1, None)
            for i, is_written in enumerate(pattern)
        ]
        rank_of = {index: rank for rank, index in enumerate(written)}
        points = []
        resolver = seebody_gp._KeepResolver(elems, points)
        origin_used = False
        for r in range(length + 2):
            naive = _naive_resolve(elems, r)
            if naive is None:
                expected = None
            elif naive == -1:
                expected = len(written)
                origin_used = True
            else:
                expected = rank_of[naive]
            assert resolver.resolve(r) == expected, (pattern, r)
        expected_points = [(float(i), 0.0, 0.0) for i in written]
        if origin_used:
            expected_points.append((0.0, 0.0, 0.0))
        assert points == expected_points
