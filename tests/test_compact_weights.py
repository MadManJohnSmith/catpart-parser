"""Synthetic tests for the compact ``0x05`` weight decoder.

Every byte string here is built in the test: no corpus file is opened
(CI-safe).  Positives pin the two measured encodings, negatives pin the
fail-closed contract (any doubt is ``None``, never an exception).
"""

from __future__ import annotations

import math
import struct

import pytest

from catpart.geometry.compact_weights import (
    CompactWeightsResult,
    decode_compact_05_weights,
)

TAIL = 141


def f64(value: float) -> bytes:
    return struct.pack("<d", value)


def u16(value: int) -> bytes:
    return struct.pack("<H", value)


def flat_body(rows: int, cols: int, value: float = 1.0) -> bytes:
    return b"".join(f64(value) for _ in range(rows * cols))


# --- positives -------------------------------------------------------------


def test_flat_exact_tail() -> None:
    data = flat_body(2, 3) + bytes(TAIL)
    result = decode_compact_05_weights(data, 0, 2, 3)
    assert result is not None
    assert result.mode == "flat"
    assert result.bytes_consumed == 8 * 2 * 3
    assert result.tail_bytes == TAIL
    assert result.weights == ((1.0, 1.0, 1.0), (1.0, 1.0, 1.0))


def test_flat_with_record_end_and_trailing_junk() -> None:
    body = flat_body(1, 2, 2.5) + bytes(TAIL)
    data = body + b"\xff" * 16
    result = decode_compact_05_weights(data, 0, 1, 2, record_end=len(body))
    assert result is not None
    assert result.mode == "flat"
    assert result.tail_bytes == TAIL


def test_flat_accepts_bytearray_and_memoryview() -> None:
    data = flat_body(1, 1) + bytes(TAIL)
    for view in (bytearray(data), memoryview(data)):
        result = decode_compact_05_weights(view, 0, 1, 1)
        assert result is not None and result.mode == "flat"


def test_flat_offset() -> None:
    data = b"\x99" * 5 + flat_body(1, 2) + bytes(TAIL)
    result = decode_compact_05_weights(data, 5, 1, 2)
    assert result is not None
    assert result.bytes_consumed == 16


def test_row_compressed_mix() -> None:
    # poles_u = 4, poles_v = 4
    stream = b"".join(
        [
            bytes([0x00]) + b"".join(f64(v) for v in (1.0, 2.0, 3.0, 4.0)),
            bytes([0x01]) + u16(0b0001) + b"".join(f64(v) for v in (5.0, 6.0, 7.0)),
            bytes([0x02]),
            bytes([0x05]) + u16(0b0011) + u16(0b0001) + f64(2.5),
        ]
    )
    data = stream + bytes(TAIL)
    result = decode_compact_05_weights(data, 0, 4, 4)
    assert result is not None
    assert result.mode == "row-compressed"
    assert result.tail_bytes == TAIL
    assert result.bytes_consumed == len(stream)
    assert result.weights[0] == (1.0, 2.0, 3.0, 4.0)
    # mask bit 0 mirrors column 0 onto column 3.
    assert result.weights[1] == (5.0, 6.0, 7.0, 5.0)
    assert result.weights[2] == result.weights[1]
    # 4 - popcount(0b11) - popcount(0b1) = 1 stored value, repeated.
    assert result.weights[3] == (2.5, 2.5, 2.5, 2.5)


def test_row_compressed_odd_width() -> None:
    # poles_v = 5: bit 0 mirrors 0 <-> 4; the middle column is always read.
    stream = bytes([0x01]) + u16(0b0001) + b"".join(f64(v) for v in (1.0, 2.0, 3.0, 4.0))
    data = stream + bytes(TAIL)
    result = decode_compact_05_weights(data, 0, 1, 5)
    assert result is not None
    assert result.weights[0] == (1.0, 2.0, 3.0, 4.0, 1.0)


def test_row_compressed_no_tail_check() -> None:
    stream = bytes([0x00]) + f64(1.0) + f64(2.0)
    result = decode_compact_05_weights(stream, 0, 1, 2, expected_tail_bytes=None)
    assert result is not None
    assert result.mode == "row-compressed"
    assert result.tail_bytes == 0


# --- negatives: fail closed ------------------------------------------------


def _no_mode(data: bytes, offset: int, pu: int, pv: int, **kwargs) -> None:
    result = decode_compact_05_weights(data, offset, pu, pv, **kwargs)
    assert result is None


def test_bad_tail_length() -> None:
    data = flat_body(1, 2) + bytes(TAIL - 1)
    _no_mode(data, 0, 1, 2)


def test_non_positive_weight() -> None:
    data = b"".join(f64(v) for v in (1.0, 0.0)) + bytes(TAIL)
    _no_mode(data, 0, 1, 2)


def test_negative_weight() -> None:
    data = b"".join(f64(v) for v in (1.0, -3.0)) + bytes(TAIL)
    _no_mode(data, 0, 1, 2)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_weight(bad: float) -> None:
    data = b"".join(f64(v) for v in (1.0, bad)) + bytes(TAIL)
    _no_mode(data, 0, 1, 2)


def test_truncated_flat() -> None:
    _no_mode(f64(1.0) + f64(2.0)[:4], 0, 1, 2)


def test_truncated_row_stream() -> None:
    data = bytes([0x00]) + f64(1.0)  # one of two values, no tail
    _no_mode(data, 0, 1, 2, expected_tail_bytes=None)


def test_repeat_in_row_zero() -> None:
    data = bytes([0x02]) + bytes(TAIL)
    _no_mode(data, 0, 1, 2)


def test_unknown_opcode() -> None:
    data = bytes([0x03]) + bytes(TAIL)
    _no_mode(data, 0, 1, 2)


def test_mirror_mask_outside_half() -> None:
    # poles_v = 4 -> only bits 0..1 are legal; bit 2 is not.
    stream = bytes([0x01]) + u16(0b0100) + b"".join(f64(v) for v in (1.0, 2.0))
    _no_mode(stream + bytes(TAIL), 0, 1, 4)


def test_double_mask_values_disagree() -> None:
    stream = bytes([0x05]) + u16(0b0011) + u16(0b0001) + f64(1.0) + f64(2.0)
    _no_mode(stream + bytes(TAIL), 0, 1, 4)


def test_double_mask_too_many_bits() -> None:
    # popcounts exceed poles_v -> negative read count.
    stream = bytes([0x05]) + u16(0b1111) + u16(0b1111)
    _no_mode(stream + bytes(TAIL), 0, 1, 4)


def test_offset_out_of_range() -> None:
    _no_mode(bytes(TAIL), 1000, 1, 1)


def test_record_end_before_offset() -> None:
    _no_mode(bytes(TAIL), 10, 1, 1, record_end=5)


def test_zero_poles() -> None:
    _no_mode(bytes(TAIL), 0, 0, 2)


# --- result contract -------------------------------------------------------


def test_result_is_frozen_and_validated() -> None:
    result = CompactWeightsResult(((1.0,),), "flat", 8, 0)
    with pytest.raises(Exception):
        result.mode = "other"  # type: ignore[misc]
    with pytest.raises(ValueError):
        CompactWeightsResult(((0.0,),), "flat", 8, 0)
    with pytest.raises(ValueError):
        CompactWeightsResult(((1.0,),), "bogus", 8, 0)
