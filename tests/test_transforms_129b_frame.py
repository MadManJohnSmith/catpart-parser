"""Tests for the 129-byte two-row orthonormal frame decoder.

The 129-byte modern transform record (``b5 13 27 79`` / ``b5 03 27 79``)
carries 15 ``f64le`` payload doubles.  They are **not** a translation plus a
quaternion::

    d0..d2   translation (tx, ty, tz)
    d3..d5   A, a unit row of the rotation
    d6..d8   B, a unit row of the rotation, orthogonal to A
    d9..d10  both exactly 1.0
    d11..d14 bounding-box extents

``A`` and ``B`` are rows 0 and 1 of a right-handed rotation matrix; row 2 is
``A x B``, so ``R = [A; B; A x B]`` in row-major order.  This file pins:

- the row (not column) convention and ``det(R) = +1``;
- the exact axis convention empirically: on the ten dev documents that carry
  both layers, only ``R = [A; B; A x B]`` matches any genuinely
  non-axis-aligned co-located ``8d 81`` ``_Position`` rotation (the other
  eleven row/column cyclic completions match zero);
- the corpus census: 577/577 records decode (508 ``b51327`` + 69 ``b50327``);
- the fixture asserted by the Rust twin in
  ``port/src/product/transforms.rs``.

The corpus tests skip when the read-only ``corpus/`` link is absent (the
corpus-free CI suite); the synthetic tests always run.
"""

from __future__ import annotations

import csv
import math
import struct
from pathlib import Path

import pytest

from catpart.assembly.transforms import (
    RECORD_129B_LEN,
    RECORD_129B_MAGIC_R20,
    RECORD_129B_MAGIC_R20_ALT,
    SEPARATOR_BYTE,
    decode_129b_record,
    frame_rotation,
    mat3_to_quat,
    quaternion_rotation,
    scan_129b_frame_records,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS = REPO_ROOT / "corpus"
MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"

#: Byte-identical fixture to `parity_fixture_matches_python_expected_values`
#: in `port/src/product/transforms.rs`.
PARITY_RECORD_HEX = (
    "b5132779785634128000000000000029400000000000000ac00000000000001f4008"
    "b57ea540addfbf24316f6748ccebbf50bf52a0d6af94bf793b4362deced03f58eb57"
    "0ad4fac5bf1089793b4362ee3f000000000000f03f000000000000f03f00000000"
    "0000f0bf000000000000004000000000000008c00000000000001040"
)

#: Dev documents that carry 129-byte records and their expected frame counts.
EXPECTED_DEV_FRAMES = {
    "diseño_3d/cabeza_con_mecanismos/head.CATProduct": 145,
    "diseño_3d/cachete/mecanismo_cachetes.CATProduct": 50,
    "diseño_3d/labios/movimiento_labios.CATProduct": 41,
    "diseño_3d/lengua/lengua_v1/lengua.CATProduct": 21,
    "diseño_3d/lengua/lengua_v2/lengua.CATProduct": 250,
    "diseño_3d/lengua/lengua_v2/servo_STS3215_03a v1.CATProduct": 2,
    "diseño_3d/lengua/tensor/tensor.CATProduct": 30,
    "diseño_3d/mecanismos/movimiento_labios/labio.CATProduct": 24,
    "diseño_3d/mecanismos/movimiento_mandibula/ejercicio1.CATProduct": 5,
    "diseño_3d/prueba_tensor_cable/coso.CATProduct": 9,
}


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
    rec = bytearray(magic)
    rec += struct.pack("<I", tag)
    rec.append(sep)
    rec += struct.pack("<3d", *t)
    rec += struct.pack("<3d", *a)
    rec += struct.pack("<3d", *b)
    rec += struct.pack("<2d", *scale)
    rec += struct.pack("<4d", *bbox)
    assert len(rec) == RECORD_129B_LEN
    return bytes(rec)


def _det9(r: tuple[float, ...]) -> float:
    return (
        r[0] * (r[4] * r[8] - r[5] * r[7])
        - r[1] * (r[3] * r[8] - r[5] * r[6])
        + r[2] * (r[3] * r[7] - r[4] * r[6])
    )


def _close9(got: tuple[float, ...], want: tuple[float, ...], tol: float = 1e-12) -> bool:
    return max(abs(g - w) for g, w in zip(got, want)) <= tol


def _require_corpus() -> None:
    if not CORPUS.exists() or not MANIFEST.exists():
        pytest.skip("read-only corpus is not linked in this checkout")


def _dev_product_rows() -> list[dict[str, str]]:
    with MANIFEST.open(newline="") as fh:
        return [
            row
            for row in csv.DictReader(fh)
            if row["split"] == "dev" and row["kind"] == "product"
        ]


# ---------------------------------------------------------------------------
# synthetic: layout, convention and rejection gates


def test_decodes_identity_frame():
    rec = decode_129b_record(
        _record((12.5, 0.0, 17.4), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    )
    assert rec is not None
    assert rec.translation == (12.5, 0.0, 17.4)
    assert rec.scale == (1.0, 1.0)
    assert rec.quaternion == pytest.approx((1.0, 0.0, 0.0, 0.0))
    assert rec.rotation == pytest.approx(
        (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    )


def test_frame_rows_are_rows_not_columns():
    # 90 deg about Z: rows are A, B, A x B.
    rec = decode_129b_record(
        _record((0.0, 0.0, 0.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0))
    )
    assert rec is not None
    want = (0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
    assert _close9(rec.rotation, want)
    # The column-at-a-time misreading would give the transpose.
    transpose = (want[0], want[3], want[6], want[1], want[4], want[7], want[2], want[5], want[8])
    assert not _close9(rec.rotation, transpose)
    assert _det9(rec.rotation) == pytest.approx(1.0)
    half_sqrt2 = math.sqrt(0.5)
    assert rec.quaternion[0] == pytest.approx(half_sqrt2)
    assert rec.quaternion[3] == pytest.approx(half_sqrt2)


def test_parity_fixture_matches_rust_expected_values():
    rec = decode_129b_record(bytes.fromhex(PARITY_RECORD_HEX))
    assert rec is not None
    assert rec.tag_id == 0x12345678
    assert rec.translation == (12.5, -3.25, 7.75)
    assert rec.scale == (1.0, 1.0)
    assert rec.bounding_box == (-1.0, 2.0, -3.0, 4.0)
    assert rec.quaternion == pytest.approx(
        (
            0.40201512610368484,
            -0.30151134457776363,
            0.502518907629606,
            0.7035264706814484,
        ),
        abs=1e-12,
    )
    want_rows = (
        -0.49494949494949525,
        -0.868686868686869,
        -0.020202020202020166,
        0.2626262626262626,
        -0.17171717171717193,
        0.9494949494949498,
        -0.8282828282828288,
        0.4646464646464651,
        0.31313131313131337,
    )
    assert _close9(rec.rotation, want_rows)


@pytest.mark.parametrize(
    "quaternion",
    [
        (1.0, 0.0, 0.0, 0.0),
        (0.5, 0.5, 0.5, 0.5),
        (0.4, -0.3, 0.5, 0.7),
        (0.1, 0.2, 0.3, 0.9),
    ],
)
def test_frame_roundtrips_a_quaternion_rotation(quaternion):
    rotation = quaternion_rotation(*quaternion)
    a, b = rotation[0:3], rotation[3:6]
    rec = decode_129b_record(_record((0.0, 0.0, 0.0), a, b))
    assert rec is not None
    assert _close9(rec.rotation, rotation)
    # mat3_to_quat pins qw >= 0, so compare up to the quaternion sign.
    root = math.sqrt(sum(v * v for v in quaternion))
    want = tuple(v / root for v in quaternion)
    got = rec.quaternion
    if got[0] * want[0] < 0.0:
        want = tuple(-v for v in want)
    assert got == pytest.approx(want, abs=1e-12)


def test_frame_rotation_is_right_handed():
    for a, b in (
        ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    ):
        rotation = frame_rotation(a, b)
        assert _det9(rotation) == pytest.approx(1.0)
        for i in range(3):
            row_i = rotation[3 * i : 3 * i + 3]
            assert math.sqrt(sum(v * v for v in row_i)) == pytest.approx(1.0)
            for j in range(i + 1, 3):
                row_j = rotation[3 * j : 3 * j + 3]
                assert sum(x * y for x, y in zip(row_i, row_j)) == pytest.approx(0.0)


def test_frame_rotation_rejects_bad_rows():
    with pytest.raises(ValueError):
        frame_rotation((0.0, 0.0, 2.0), (1.0, 0.0, 0.0))
    with pytest.raises(ValueError):
        frame_rotation((1.0, 0.0, 0.0), (1.0, 0.0, 0.0))


def test_rejects_short_buffer_and_bad_magic_and_separator():
    good = _record((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert decode_129b_record(good[:-1]) is None
    assert decode_129b_record(b"\x00" * 129) is None
    assert (
        decode_129b_record(
            _record(
                (0.0, 0.0, 0.0),
                (1.0, 0.0, 0.0),
                (0.0, 1.0, 0.0),
                magic=RECORD_129B_MAGIC_R20_ALT,
            )
        )
        is not None
    )
    assert (
        decode_129b_record(
            _record(
                (0.0, 0.0, 0.0),
                (1.0, 0.0, 0.0),
                (0.0, 1.0, 0.0),
                sep=0x00,
            )
        )
        is None
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"a": (0.0, 0.0, 2.0)},  # |A| = 2
        {"b": (2.0, 0.0, 0.0)},  # |B| = 2
        {"b": (0.0, 0.0, 1.0)},  # A . B = 1
        {"scale": (1.0, 1.1)},  # d10 != 1
        {"scale": (0.9998, 1.0)},  # d9 !~= 1
        {"t": (1e8, 0.0, 0.0)},  # translation bound
    ],
)
def test_rejects_invalid_payloads(kwargs):
    args = {
        "t": (0.0, 0.0, 0.0),
        "a": (0.0, 0.0, 1.0),
        "b": (1.0, 0.0, 0.0),
    }
    args.update(kwargs)
    assert decode_129b_record(_record(**args)) is None


def test_rejects_non_finite_frame_row():
    rec = bytearray(
        _record((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    )
    rec[33:41] = struct.pack("<d", math.nan)
    assert decode_129b_record(bytes(rec)) is None


def test_mat3_to_quat_pins_positive_w():
    for q in ((0.2, -0.3, 0.4, -0.5), (-0.2, 0.3, -0.4, 0.5)):
        norm = math.sqrt(sum(v * v for v in q))
        unit = tuple(v / norm for v in q)
        rotation = quaternion_rotation(*unit)
        got = mat3_to_quat(rotation)
        assert got[0] >= 0.0
        assert quaternion_rotation(*got) == pytest.approx(rotation, abs=1e-12)


def test_scan_129b_frame_records_returns_every_valid_frame():
    first = _record((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    second = _record(
        (1.0, 2.0, 3.0),
        (0.0, 0.0, 1.0),
        (1.0, 0.0, 0.0),
        magic=RECORD_129B_MAGIC_R20_ALT,
        tag=2,
    )
    # An 81-byte connector body between the two frames must not be mistaken
    # for a frame; the scanner simply skips it byte by byte.
    data = first + b"\xb5\x13\x0e\x49" + b"\x00" * 60 + second
    records = scan_129b_frame_records(data)
    assert [rec.tag_id for rec in records] == [1, 2]


# ---------------------------------------------------------------------------
# corpus: the 577-record census and the empirical axis-convention proof


def _iter_raw_129b(data: bytes):
    i = 0
    limit = len(data) - RECORD_129B_LEN
    while i <= limit:
        if (
            data[i : i + 3] in (b"\xb5\x13\x27", b"\xb5\x03\x27")
            and data[i + 8] == SEPARATOR_BYTE
        ):
            yield i, data[i : i + RECORD_129B_LEN]
            i += RECORD_129B_LEN
        else:
            i += 1


def _parse_run_length_floats(stream: bytes, count: int) -> list[float] | None:
    values: list[float] = []
    p = 0
    while p < len(stream) and len(values) < count:
        tag = stream[p]
        if tag == 0xE8:
            values.append(0.0)
            p += 1
        elif tag == 0xE7:
            values.append(1.0)
            p += 1
        elif tag == 0xE9:
            values.append(-1.0)
            p += 1
        elif tag == 0xE6 and p + 9 <= len(stream):
            value = struct.unpack_from("<d", stream, p + 1)[0]
            if not math.isfinite(value):
                return None
            values.append(value)
            p += 9
        else:
            return None
    return values if len(values) == count else None


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _transpose(r):
    return [[r[j][i] for j in range(3)] for i in range(3)]


def _candidate_frames(doubles):
    a, b = doubles[3:6], doubles[6:9]
    c = _cross(a, b)
    base = {
        "ABC": [list(a), list(b), list(c)],
        "BCA": [list(b), list(c), list(a)],
        "CAB": [list(c), list(a), list(b)],
        "ACB": [list(a), list(c), list(b)],
        "BAC": [list(b), list(a), list(c)],
        "CBA": [list(c), list(b), list(a)],
    }
    frames = {}
    for name, rows in base.items():
        frames["rows_" + name] = rows
        frames["cols_" + name] = _transpose(rows)
    return frames


def _matrix_close(a, b, tol):
    return max(abs(a[i][j] - b[i][j]) for i in range(3) for j in range(3)) <= tol


def _is_identity(r, tol=1e-6):
    return _matrix_close(r, [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], tol)


_ALLOWED_ANGLES = {
    0.0,
    1.0,
    -1.0,
    0.5,
    -0.5,
    math.sqrt(0.5),
    -math.sqrt(0.5),
    math.sqrt(3.0) / 2.0,
    -math.sqrt(3.0) / 2.0,
}


def _is_axis_aligned(r):
    return all(
        min(abs(value - allowed) for allowed in _ALLOWED_ANGLES) <= 1e-6
        for row in r
        for value in row
    )


def test_corpus_all_dev_129b_records_decode():
    _require_corpus()
    total = 0
    old_gate_rejections = 0
    markers = {b"\xb5\x13\x27": 0, b"\xb5\x03\x27": 0}
    per_document: dict[str, int] = {}
    for row in _dev_product_rows():
        path = REPO_ROOT / row["local_path"]
        if not path.exists():
            continue
        data = path.read_bytes()
        frames = scan_129b_frame_records(data)
        if not frames:
            continue
        per_document[row["path"]] = len(frames)
        total += len(frames)
        for _offset, raw in _iter_raw_129b(data):
            assert decode_129b_record(raw) is not None, row["path"]
            markers[raw[:3]] += 1
            doubles = struct.unpack_from("<15d", raw, 9)
            norm2 = sum(doubles[3 + k] ** 2 for k in range(4))
            if abs(norm2 - 1.0) > 1e-9:
                old_gate_rejections += 1

    assert per_document == EXPECTED_DEV_FRAMES
    assert total == 577
    assert markers[b"\xb5\x13\x27"] == 508
    assert markers[b"\xb5\x03\x27"] == 69
    # 164 large-d6 frames plus the 2 near-unit frames (|q| ~ 1.0034) that the
    # historical strict gate also discarded. All 166 now decode.
    assert old_gate_rejections == 166

    # The frames all carry exact orthonormal rows and d9 = d10 = 1.0; the
    # decoded matrices are proper rotations (det = +1).
    for row in _dev_product_rows():
        path = REPO_ROOT / row["local_path"]
        if not path.exists() or row["path"] not in per_document:
            continue
        for rec in scan_129b_frame_records(path.read_bytes()):
            assert rec.scale == (1.0, 1.0)
            assert abs(_det9(rec.rotation) - 1.0) <= 1e-12
            for i in range(3):
                row_i = rec.rotation[3 * i : 3 * i + 3]
                assert math.sqrt(sum(v * v for v in row_i)) == pytest.approx(1.0)
                for j in range(i + 1, 3):
                    row_j = rec.rotation[3 * j : 3 * j + 3]
                    assert sum(a * b for a, b in zip(row_i, row_j)) == pytest.approx(
                        0.0, abs=1e-12
                    )


def test_axis_convention_is_rows_abc_empirically():
    """Only R = [A; B; A x B] matches non-axis-aligned 8d81 rotations.

    The comparison is deliberately restricted to genuinely non-axis-aligned
    rotations, where a coincidental match is impossible: 34 such 129-byte
    frames and 73 such 8d81 matrices occur in the ten dev documents. At
    tolerances 1e-6 .. 1e-3, rows_ABC matches 3 frames / 4 matrices; the
    other eleven row/column cyclic completions match zero.
    """
    _require_corpus()
    matched_frames = 0
    matched_matrices = 0
    other_hits: dict[str, int] = {}
    for row in _dev_product_rows():
        path = REPO_ROOT / row["local_path"]
        if not path.exists():
            continue
        data = path.read_bytes()
        frames = list(_iter_raw_129b(data))
        if not frames:
            continue

        matrices = []
        pos = 0
        while True:
            marker = data.find(b"\x8d\x81", pos)
            if marker < 0:
                break
            values = _parse_run_length_floats(data[marker + 2 :], 12)
            if values is not None:
                rotation = [
                    [values[0], values[1], values[2]],
                    [values[3], values[4], values[5]],
                    [values[6], values[7], values[8]],
                ]
                if (
                    abs(_det9(tuple(v for r in rotation for v in r)) - 1.0) <= 1e-6
                    and not _is_identity(rotation)
                    and not _is_axis_aligned(rotation)
                ):
                    matrices.append(rotation)
            pos = marker + 2

        for _offset, raw in frames:
            doubles = struct.unpack_from("<15d", raw, 9)
            candidates = _candidate_frames(doubles)
            if _is_axis_aligned(candidates["rows_ABC"]):
                continue
            hits = {}
            for name, frame in candidates.items():
                hits[name] = sum(
                    1 for matrix in matrices if _matrix_close(frame, matrix, 1e-6)
                )
            if hits["rows_ABC"]:
                matched_frames += 1
                matched_matrices += hits["rows_ABC"]
            for name, count in hits.items():
                if name != "rows_ABC" and count:
                    other_hits[name] = other_hits.get(name, 0) + count

    assert matched_frames == 3, "rare-rotation match count changed: corpus changed?"
    assert matched_matrices == 4
    assert other_hits == {}
