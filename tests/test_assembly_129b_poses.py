"""129-byte frame poses in the assembly reader (dyn-72).

The 129-byte modern transform record is ``translation(3) + A(3) + B(3) +
(1, 1) + extents(4)``: ``A`` and ``B`` are the first two rows of a
right-handed rotation, ``R = [A; B; A x B]`` (dyn-61, pinned in
``tests/test_transforms_129b_frame.py``).  This file pins how the assembly
reader wires that law in:

- :func:`catpart.fixtures_assembly.parse_129b_frame_records` returns every
  valid frame, including the ``d6 != 0`` records the historical quaternion
  gate dropped;
- :func:`catpart.fixtures_assembly.parse_129b_transform_records` keeps the
  **historical placement subset** (the count law was derived on it, so
  coso/servo's ``_Position`` attribution does not move) but reads each
  accepted record's rotation as a frame, not as ``d3..d6``;
- the frame quaternion composes through the graph like any other pose
  (``assembly = t + R @ local``);
- the rejections stay fail-closed (non-unit row, non-orthogonal rows,
  non-unit scale fields, non-finite payload, translation bound);
- the historical quaternion-shaped fixture encoding is preserved and
  documented, because tests outside this ticket pin its bytes.

No corpus is needed: every record is synthetic.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import pytest

import catpart.fixtures_assembly as fa
from catpart.assembly import build_assembly_graph, flatten
from catpart.assembly.transforms import (
    RECORD_129B_LEN,
    RECORD_129B_MAGIC_R20,
    RECORD_129B_MAGIC_R20_ALT,
    SEPARATOR_BYTE,
    decode_129b_record,
    frame_rotation,
    mat3_to_quat,
    matmul,
    pose_to_matrix,
    scan_129b_frame_records,
)

RECORD_BYTES = RECORD_129B_LEN


def _record(
    t: tuple[float, float, float],
    a: tuple[float, float, float],
    b: tuple[float, float, float],
    *,
    scale: tuple[float, float] = (1.0, 1.0),
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0),
    magic: bytes = RECORD_129B_MAGIC_R20,
    tag: int = 1,
    sep: int = SEPARATOR_BYTE,
) -> bytes:
    """One 129-byte frame record with the given rows (the measured layout)."""
    rec = bytearray(magic)
    rec += struct.pack("<I", tag)
    rec.append(sep)
    rec += struct.pack("<3d", *t)
    rec += struct.pack("<3d", *a)
    rec += struct.pack("<3d", *b)
    rec += struct.pack("<2d", *scale)
    rec += struct.pack("<4d", *bbox)
    assert len(rec) == RECORD_BYTES
    return bytes(rec)


def _det9(r) -> float:
    return (
        r[0] * (r[4] * r[8] - r[5] * r[7])
        - r[1] * (r[3] * r[8] - r[5] * r[6])
        + r[2] * (r[3] * r[7] - r[4] * r[6])
    )


def _product(name: str, items: list, payload: bytes = b"") -> bytes:
    chain = b"".join(
        fa.encode_short_item(item) if isinstance(item, str) else item
        for item in items
    )
    pool = fa.encode_structure_pool_record(chain)
    return fa.build_catfile(
        records=fa.KIND_RECORDS["product"],
        identity_name2=name,
        payload=pool + payload,
    )


def _placed_product(
    name: str,
    child: str,
    t: tuple[float, float, float],
    a: tuple[float, float, float],
    b: tuple[float, float, float],
) -> bytes:
    return _product(
        name,
        ["ASMPRODUCT", name, "_Component", child, "_InstanceName",
         f"{child}.1", "_Position", "IsRoot"],
        _record(t, a, b),
    )


# ---------------------------------------------------------------------------
# frame population vs the historical placement subset


def test_full_population_includes_a_d6_nonzero_frame():
    # A = z, B = x: d6 = B0 = 1, so the historical window d3..d6 = (0,0,1,1)
    # has norm^2 = 2 and the quaternion gate drops it -- but it is a frame.
    data = _record((1.0, 2.0, 3.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))

    full = fa.parse_129b_frame_records(data)

    assert len(full) == 1
    assert full[0]["translation"] == [1.0, 2.0, 3.0]
    assert full[0]["quaternion"] == pytest.approx(
        list(mat3_to_quat(frame_rotation((0.0, 0.0, 1.0), (1.0, 0.0, 0.0))))
    )
    # The placement count law keeps the historical subset: unchanged.
    assert fa.parse_129b_transform_records(data) == []


def test_placement_subset_keeps_the_historical_count():
    legacy_shaped = _record(
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    )  # d3..d6 = (1, 0, 0, 0): unit window
    dropped = _record(
        (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
    )  # d3..d6 = (0, 0, 1, 1): not unit
    data = legacy_shaped + dropped

    assert len(fa.parse_129b_frame_records(data)) == 2
    subset = fa.parse_129b_transform_records(data)
    assert len(subset) == 1
    assert subset[0]["offset"] == 0


def test_placement_subset_reads_the_frame_not_the_raw_window():
    # d3..d6 = (1, 0, 0, 0) passes the historical gate and would read as the
    # identity quaternion; the frame R = [A; B; A x B] is a 90 deg rotation.
    a, b = (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    data = _record((5.0, 6.0, 7.0), a, b)

    subset = fa.parse_129b_transform_records(data)

    assert len(subset) == 1
    want = list(mat3_to_quat(frame_rotation(a, b)))
    assert subset[0]["quaternion"] == pytest.approx(want)
    assert subset[0]["quaternion"] != [1.0, 0.0, 0.0, 0.0]
    assert subset[0]["translation"] == [5.0, 6.0, 7.0]


def test_frame_is_right_handed():
    for a, b in (
        ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    ):
        record = fa.parse_129b_frame_records(_record((0.0, 0.0, 0.0), a, b))
        assert len(record) == 1
        rotation = frame_rotation(a, b)
        assert _det9(rotation) == pytest.approx(1.0)
        # The decoded quaternion reproduces the same proper rotation.
        q = record[0]["quaternion"]
        matrix = pose_to_matrix([0.0, 0.0, 0.0, *q])
        assert [matrix[i] for i in (0, 1, 2, 4, 5, 6, 8, 9, 10)] == pytest.approx(
            rotation
        )


# ---------------------------------------------------------------------------
# translation composition through the graph


def test_graph_composes_frame_translation_and_rotation(tmp_path):
    root_t = (10.0, 0.0, 0.0)
    sub_t = (0.0, 20.0, 0.0)
    a, b = (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)  # 90 deg frame, d6 = 0
    (tmp_path / "Sub.CATProduct").write_bytes(
        _placed_product("Sub", "Widget", sub_t, a, b)
    )
    (tmp_path / "Widget.CATPart").write_bytes(fa.generate_synthetic_part("Widget"))
    root = tmp_path / "Root.CATProduct"
    root.write_bytes(_placed_product("Root", "Sub", root_t, a, b))

    graph = build_assembly_graph(root)
    leaves = flatten(graph)

    assert [leaf["part_name"] for leaf in leaves] == ["Widget"]
    q = mat3_to_quat(frame_rotation(a, b))
    expected = matmul(
        pose_to_matrix([*root_t, *q]), pose_to_matrix([*sub_t, *q])
    )
    assert leaves[0]["world_transform"] == pytest.approx(expected)


# ---------------------------------------------------------------------------
# fail-closed rejections


@pytest.mark.parametrize(
    "kwargs",
    [
        {"a": (0.0, 0.0, 2.0)},          # |A| = 2
        {"b": (2.0, 0.0, 0.0)},          # |B| = 2
        {"b": (0.0, 0.0, 1.0)},          # A . B = 1
        {"scale": (1.0, 1.1)},           # d10 != 1
        {"scale": (0.9998, 1.0)},        # d9 !~= 1
        {"t": (1e8, 0.0, 0.0)},          # translation bound
        {"bbox": (math.nan, 0.0, 0.0, 0.0)},  # non-finite payload
    ],
)
def test_frame_scanner_rejects_invalid_payloads(kwargs):
    args = {
        "t": (0.0, 0.0, 0.0),
        "a": (0.0, 0.0, 1.0),
        "b": (1.0, 0.0, 0.0),
    }
    args.update(kwargs)
    assert fa.parse_129b_frame_records(_record(**args)) == []


def test_frame_scanner_rejects_bad_magic_separator_and_short_buffer():
    good = _record((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert fa.parse_129b_frame_records(good[:-1]) == []
    assert fa.parse_129b_frame_records(b"\x00" * RECORD_BYTES) == []
    assert fa.parse_129b_frame_records(
        _record(
            (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), sep=0x00
        )
    ) == []
    # Both measured magics are accepted.
    assert len(fa.parse_129b_frame_records(
        _record(
            (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
            magic=RECORD_129B_MAGIC_R20_ALT,
        )
    )) == 1


def test_historical_encoder_shape_is_preserved_not_promoted():
    # encode_129b_transform_record writes the historical quaternion layout;
    # B = (d6, d7, d8) = (0, 0, 0) is not a unit row, so it is not a frame.
    data = fa.encode_129b_transform_record(
        (1.0, 2.0, 3.0), (1.0, 0.0, 0.0, 0.0), object_id=9
    )

    assert fa.parse_129b_frame_records(data) == []
    subset = fa.parse_129b_transform_records(data)
    assert len(subset) == 1
    assert subset[0]["quaternion"] == [1.0, 0.0, 0.0, 0.0]
    assert subset[0]["translation"] == [1.0, 2.0, 3.0]


# ---------------------------------------------------------------------------
# parity with the canonical decoder and determinism


def test_full_scanner_matches_the_canonical_decoder():
    records = [
        _record((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        _record((1.0, 2.0, 3.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0),
                magic=RECORD_129B_MAGIC_R20_ALT, tag=2),
    ]
    noise = b"\x00" * 17 + _record((0.0, 0.0, 0.0), (0.0, 0.0, 2.0), (1.0, 0.0, 0.0))
    data = records[0] + noise + records[1]

    mine = fa.parse_129b_frame_records(data)
    canonical = scan_129b_frame_records(data)

    assert [r["object_id"] for r in mine] == [r.tag_id for r in canonical] == [1, 2]
    assert [r["quaternion"] for r in mine] == [
        list(r.quaternion) for r in canonical
    ]
    # Deterministic: byte order, stable repeats.
    assert mine == fa.parse_129b_frame_records(data)
    assert fa.parse_129b_transform_records(data) == fa.parse_129b_transform_records(data)


def test_decoder_accepts_a_record_the_subset_gate_drops():
    raw = _record((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    assert decode_129b_record(raw) is not None
    assert fa.parse_129b_transform_records(raw) == []


# ---------------------------------------------------------------------------
# corpus census (skips when the read-only corpus is not linked)


REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS = REPO_ROOT / "corpus"
MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"


@pytest.mark.skipif(
    not (CORPUS.exists() and MANIFEST.exists()),
    reason="read-only corpus is not linked in this checkout",
)
def test_corpus_full_population_is_577_and_placement_subset_is_411():
    import csv

    with MANIFEST.open(newline="") as fh:
        rows = [
            row for row in csv.DictReader(fh)
            if row["split"] == "dev" and row["kind"] == "product"
        ]
    full_total = 0
    subset_total = 0
    for row in rows:
        path = REPO_ROOT / row["local_path"]
        if not path.exists():
            continue
        data = path.read_bytes()
        full = fa.parse_129b_frame_records(data)
        subset = fa.parse_129b_transform_records(data)
        full_total += len(full)
        subset_total += len(subset)
        # The placement subset is a subset of the decoded frames.
        assert {record["offset"] for record in subset} <= {
            record["offset"] for record in full
        }, row["path"]

    # dyn-57 / dyn-61 census: 577 frames, of which the historical placement
    # gate accepts 411 (166 dropped: 164 with d6 != 0 plus 2 near-unit).
    assert full_total == 577
    assert subset_total == 411
