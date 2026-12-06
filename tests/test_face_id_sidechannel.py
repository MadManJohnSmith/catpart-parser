"""The ``face_id`` side channel (cp-02): opt-in tracking, zero regression.

The side channel carries, per exported triangle, the face that produced it
(a facet/face-GP record) plus that face's metadata (stored normal, marker,
offset, native color).  It is strictly opt-in: every pre-existing route with
its default ``track_faces=False`` keeps its exact ``(summary, vertices,
triangles)``, and :func:`export_mesh_with_faces` is bit-for-bit
:func:`_export_data` on the mesh it reports.

Coverage:

- every synthetic ``fixtures_gen`` variant that exports geometry: the
  bit-for-bit parity + the group invariants (union covers the triangles
  exactly, parallel face-id array aligned, component ids dense);
- the pool-only path (:func:`facets.decode_soup_with_faces`);
- the ``dup-pin`` weld (:func:`composite._e0b_dup_pin`) and its
  multi-island split under one face id;
- the extended-header records (:class:`composite.ExtendedFacetRecord`);
- the stage-15 dedup (:func:`composite._apply_unordered_dedup`) keeping the
  face-id array aligned when it drops duplicates;
- the compact see-body route (:mod:`catpart.geometry.seebody_gp`);
- the stdlib-only constraint of the touched modules.
"""

from __future__ import annotations

import struct

import pytest

from catpart.geometry import composite, seebody_gp
from catpart.geometry.export import _export_data, export_mesh_with_faces
from catpart.geometry.facets import (
    decode_soup,
    decode_soup_with_faces,
    lex_rank_map,
    scan_facets,
)
from fixtures_gen import (
    SEEBODY_CREASE_COLORS,
    VALID_VARIANTS,
    build_fixture,
    build_seebody_crease_fixture,
)

ALLOWED_PROVENANCES = {"record", "record-merged", "record-subsplit", "segmented"}


def _face_ids_aligned(triangles, groups) -> None:
    """The group partition: exact cover, dense components, known provenance."""
    covered = [tri for group in groups for tri in group.triangles]
    assert sorted(covered) == sorted(triangles)
    by_face: dict[int, list[int]] = {}
    for group in groups:
        assert group.provenance in ALLOWED_PROVENANCES
        assert group.triangles
        by_face.setdefault(group.face_id, []).append(group.component_id)
    for face_id, component_ids in by_face.items():
        assert sorted(component_ids) == list(range(len(component_ids))), face_id


def _exports(variant: str) -> bool:
    try:
        _export_data(build_fixture(variant=variant))
    except Exception:  # noqa: BLE001 - the corrupted-shaped variants decline
        return False
    return True


EXPORTING_VARIANTS = [v for v in VALID_VARIANTS if _exports(v)]


@pytest.mark.parametrize("variant", EXPORTING_VARIANTS)
def test_export_mesh_with_faces_is_bit_identical(variant: str) -> None:
    """The tracked export returns exactly the default export's triple."""
    data = build_fixture(variant=variant)
    baseline = _export_data(data)
    summary, vertices, triangles, groups = export_mesh_with_faces(data)
    assert summary == baseline[0]
    assert vertices == baseline[1]
    assert triangles == baseline[2]
    _face_ids_aligned(triangles, groups)


def test_the_exporting_variant_census_is_wide() -> None:
    # A guard on the parametrization: a future law change that stops the
    # whole fixture family from exporting must not silently shrink the
    # bit-identity coverage to nothing.
    assert len(EXPORTING_VARIANTS) >= 40


def test_seebody_crease_fixture_parity_and_record_provenance() -> None:
    data = build_seebody_crease_fixture()
    baseline = _export_data(data)
    summary, vertices, triangles, groups = export_mesh_with_faces(data)
    assert (summary, vertices, triangles) == baseline
    _face_ids_aligned(triangles, groups)
    assert {group.provenance for group in groups} == {"record"}
    assert {group.rgb for group in groups} == set(SEEBODY_CREASE_COLORS)


# --- the pool-only path (facets.py) ---------------------------------------


def _facet_record(mk: int, counts, refs, normal=None) -> bytes:
    out = bytearray((0x01, mk, 0x01, 0xFF))
    out += struct.pack("<I", len(refs))
    if normal is not None:
        out += struct.pack("<fff", *normal)
    out += bytes(counts)
    out += bytes(refs)
    return bytes(out)


POOL = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0)]


def test_decode_soup_with_faces_names_each_record() -> None:
    rec0 = _facet_record(0x4A, (4,), (0, 1, 2, 3), normal=(0.0, 0.0, 1.0))
    rec1 = _facet_record(0x4C, (3,), (1, 2, 3), normal=(0.0, 1.0, 0.0))
    body = rec0 + rec1
    scan = scan_facets(body, 0, len(body))
    assert len(scan.records) == 2
    soup, face_ids, meta = decode_soup_with_faces(POOL, lex_rank_map(POOL), scan)
    assert soup == decode_soup(POOL, lex_rank_map(POOL), scan)
    # 0x4a 4-ref strip -> 2 triangles; 0x4c 3-ref fan -> 1
    assert face_ids == (0, 0, 1)
    assert meta[0] == {
        "stored_normal": (0.0, 0.0, 1.0),
        "source_marker": "0x4a",
        "source_offset": 0,
    }
    assert meta[1]["source_marker"] == "0x4c"
    assert meta[1]["source_offset"] == len(rec0)
    assert meta[1]["stored_normal"] == (0.0, 1.0, 0.0)


# --- the dup-pin weld ------------------------------------------------------


def _dup_pin_elements():
    elements = [
        (0, (0.0, 0.0, 0.0)),
        (0, (1.0, 0.0, 0.0)),
        (1, None),  # skip slot, pins to element 1
        (0, (0.0, 1.0, 0.0)),
        (0, (1.0, 1.0, 0.0)),
    ]
    written_rank = {0: 0, 1: 1, 3: 2, 4: 3}
    points = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0)]
    return elements, points, written_rank


def test_dup_pin_propagates_the_originating_record() -> None:
    elements, points, written_rank = _dup_pin_elements()
    dropped = [(0x42, None, [0, 2, 3, 4], 7)]
    pin = composite._e0b_dup_pin(
        elements, points, written_rank, dropped, [], track_faces=True
    )
    assert pin["loops"] == 1
    assert len(pin["triangles"]) == 2
    assert pin["tri_face_ids"] == [7, 7]


def test_dup_pin_fixture_splits_one_face_into_two_islands() -> None:
    # the e0b fixture welds two disconnected fans from ONE record: the
    # face id is the record, the component ids are the edge islands.
    data = build_fixture(variant="geometry-composite-law-e0b-dup-pin")
    _summary, _vertices, triangles, groups = export_mesh_with_faces(data)
    assert triangles
    components = [
        group.component_id for group in groups if len(group.triangles) and group.face_id == groups[0].face_id
    ]
    assert components == [0, 1]
    assert all(group.provenance == "record" for group in groups)


# --- the extended-header records ------------------------------------------


def test_extended_records_carry_their_face_id() -> None:
    elements = [(0, pt) for pt in POOL]
    record = composite.ExtendedFacetRecord(
        offset=99,
        marker=0x47,
        triangles=2,
        strips=0,
        polygons=0,
        counts=(),
        refs=(0, 1, 2, 0, 1, 3),
        end=140,
        normal=None,
        width=1,
    )
    triangles, degenerate, stats = composite._triangulate(
        elements, [], extended=[record], track_faces=True
    )
    assert degenerate == 0
    assert len(triangles) == 2
    assert stats["_tri_face_ids"] == [0, 0]
    assert stats["_face_meta"][0] == {
        "source_marker": "0x47",
        "source_offset": 99,
        "stored_normal": None,
    }


# --- the stage-15 unordered dedup -----------------------------------------


def test_unordered_dedup_keeps_the_face_id_array_aligned() -> None:
    points = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    triangles = [(0, 1, 2), (0, 1, 2), (0, 1, 3)]  # edge (0,1) used 3x
    info = {"_tri_face_ids": [10, 11, 12]}
    kept = composite._apply_unordered_dedup(triangles, info, points)
    assert kept == [(0, 1, 2), (0, 1, 3)]
    assert info["unordered_dedup_dropped"] == 1
    assert info["_tri_face_ids"] == [10, 12]


def test_dedup_fixture_stays_aligned_end_to_end() -> None:
    data = build_fixture(variant="geometry-composite-law-dedup-unordered")
    summary, _vertices, triangles, groups = export_mesh_with_faces(data)
    assert summary["composite"]["unordered_dedup_dropped"] == 1
    _face_ids_aligned(triangles, groups)


# --- the see-body scan side channel ---------------------------------------


def test_seebody_scan_face_ids_and_meta() -> None:
    scan = seebody_gp.scan_part(build_seebody_crease_fixture())
    assert scan is not None
    assert len(scan.tri_face_ids) == len(scan.triangles) == 8
    assert set(scan.tri_face_ids) == {0, 1}
    assert [scan.tri_face_ids.count(f) for f in (0, 1)] == [4, 4]
    first, second = SEEBODY_CREASE_COLORS
    assert scan.face_meta[0]["rgb"] == first
    assert scan.face_meta[1]["rgb"] == second
    assert scan.face_meta[0]["source_marker"] == "0x51"
    assert scan.face_meta[1]["source_offset"] > scan.face_meta[0]["source_offset"]
    assert scan.tri_colors == (first,) * 4 + (second,) * 4


# --- the stdlib-only constraint -------------------------------------------


def test_touched_modules_import_stdlib_only() -> None:
    from pathlib import Path

    from test_import_hygiene import nonstdlib_roots

    root = Path(__file__).resolve().parents[1] / "src" / "catpart" / "geometry"
    for name in ("facets.py", "composite.py", "seebody_gp.py", "export.py"):
        assert nonstdlib_roots((root / name).read_text(encoding="utf-8")) == set(), name
