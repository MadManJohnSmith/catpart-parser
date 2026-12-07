"""Fail-closed decoder for the rational weights of compact ``0x05`` heads.

The compact surface grammar (``catpart.geometry.surface.parse_compact_head``)
opens its pole net with a one-byte marker: ``0x01`` for a plain net and
``0x05`` for a net whose weights follow the coordinates.  ``surface.py``
currently reports ``rational=False`` for both, because it only decodes the
coordinate block; this module decodes the weight block that a ``0x05``
marker promises, without touching the existing parser.

Layout after the coordinate block
---------------------------------
``offset`` is the first byte after ``24 * poles_u * poles_v`` coordinate
bytes.  Two encodings close on the measured 141-byte record tail:

``flat``
    ``8 * poles_u * poles_v`` little-endian ``f64`` weights, row-major,
    followed by the record tail.

``row-compressed``
    One opcode per u-row, walked in order:

    ==================  =================================================
    ``0x00``            ``poles_v`` plain ``f64le`` weights.
    ``0x01 <u16 mask>``  palindromic row: bit ``j`` (``j < poles_v // 2``)
                        mirrors column ``j`` onto ``poles_v - 1 - j``; the
                        ``poles_v - popcount(mask)`` stored values fill the
                        unmasked columns left to right.
    ``0x02``            repeat the previous row (illegal in row 0).
    ``0x05 <m1><m2>``   double mask: ``poles_v - popcount(m1) - popcount(m2)``
                        stored values.  Every measured row of this kind
                        carries one repeated value, so the row is accepted
                        only when all stored values agree; the row is then
                        that constant.
    ==================  =================================================

The mask widths were measured on the corpus: ``0x01`` masks never set a bit
at or above ``poles_v // 2``, and the ``0x05`` read-count formula above is
the only one that closes every well-formed record exactly at the 141-byte
tail (``pv - popcount(m1)`` and ``pv - popcount(m1 | m2)`` both lose records).

Any truncation, non-positive or non-finite weight, unknown opcode, illegal
repeat or tail mismatch returns ``None``; the decoder never raises on bad
input.  Standard library only (``tests/test_import_hygiene.py``).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

__all__ = ["CompactWeightsResult", "decode_compact_05_weights"]

_OP_FLAT_ROW = 0x00
_OP_MIRROR = 0x01
_OP_REPEAT = 0x02
_OP_DOUBLE_MASK = 0x05


@dataclass(frozen=True)
class CompactWeightsResult:
    """One decoded weight block.

    ``weights`` is ``poles_u`` rows of ``poles_v`` finite, strictly positive
    floats; ``mode`` is ``"flat"`` or ``"row-compressed"``; ``bytes_consumed``
    counts the weight bytes from ``offset`` and ``tail_bytes`` the record
    bytes after them.
    """

    weights: tuple[tuple[float, ...], ...]
    mode: str
    bytes_consumed: int
    tail_bytes: int

    def __post_init__(self) -> None:
        if self.mode not in ("flat", "row-compressed"):
            raise ValueError(f"mode {self.mode!r} is not flat/row-compressed")
        if self.bytes_consumed < 0 or self.tail_bytes < 0:
            raise ValueError("bytes_consumed and tail_bytes must be non-negative")
        if not self.weights:
            raise ValueError("weights must have at least one row")
        width = len(self.weights[0])
        for row in self.weights:
            if len(row) != width:
                raise ValueError("weights rows must share one width")
            for value in row:
                if not math.isfinite(value) or value <= 0.0:
                    raise ValueError(f"weight {value!r} is not finite and positive")


def _f64le(data, offset: int) -> float:
    return struct.unpack_from("<d", data, offset)[0]


def _u16le(data, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def _popcount(mask: int) -> int:
    return bin(mask).count("1")


def _positive_row(values) -> bool:
    return all(math.isfinite(value) and value > 0.0 for value in values)


def _mirror_row(mask: int, stored, poles_v: int):
    """Build a palindromic row: bit ``j`` mirrors ``j`` onto ``v - 1 - j``."""
    half = poles_v // 2
    if mask >> half:
        return None
    row: list[float | None] = [None] * poles_v
    values = iter(stored)
    for column in range(poles_v):
        mirror = poles_v - 1 - column
        if column >= poles_v - half and (mask >> mirror) & 1:
            continue
        row[column] = next(values)
    for column in range(half):
        if (mask >> column) & 1:
            row[poles_v - 1 - column] = row[column]
    if any(value is None for value in row):
        return None
    return row


def _decode_rows(data, cursor: int, end: int, poles_u: int, poles_v: int):
    """Walk the row-compressed stream; ``(rows, cursor)`` or ``None``."""
    rows: list[tuple[float, ...]] = []
    previous: tuple[float, ...] | None = None
    for _ in range(poles_u):
        if cursor >= end:
            return None
        opcode = data[cursor]
        cursor += 1
        if opcode == _OP_FLAT_ROW:
            need = 8 * poles_v
            if cursor + need > end:
                return None
            row = tuple(_f64le(data, cursor + 8 * j) for j in range(poles_v))
            cursor += need
        elif opcode == _OP_MIRROR:
            if cursor + 2 > end:
                return None
            mask = _u16le(data, cursor)
            cursor += 2
            count = poles_v - _popcount(mask)
            if count < 0 or cursor + 8 * count > end:
                return None
            stored = tuple(_f64le(data, cursor + 8 * j) for j in range(count))
            cursor += 8 * count
            built = _mirror_row(mask, stored, poles_v)
            if built is None:
                return None
            row = tuple(built)
        elif opcode == _OP_REPEAT:
            if previous is None:
                return None
            row = previous
        elif opcode == _OP_DOUBLE_MASK:
            if cursor + 4 > end:
                return None
            mask1 = _u16le(data, cursor)
            mask2 = _u16le(data, cursor + 2)
            cursor += 4
            if mask1 >= 1 << poles_v or mask2 >= 1 << poles_v:
                return None
            count = poles_v - _popcount(mask1) - _popcount(mask2)
            if count < 0 or cursor + 8 * count > end:
                return None
            stored = tuple(_f64le(data, cursor + 8 * j) for j in range(count))
            cursor += 8 * count
            if len(set(stored)) != 1:
                return None
            row = (stored[0],) * poles_v
        else:
            return None
        if not _positive_row(row):
            return None
        rows.append(row)
        previous = row
    return tuple(rows), cursor


def decode_compact_05_weights(
    data: bytes | bytearray | memoryview,
    offset: int,
    poles_u: int,
    poles_v: int,
    *,
    expected_tail_bytes: int | None = 141,
    record_end: int | None = None,
) -> CompactWeightsResult | None:
    """Decode the weight block of a compact ``0x05`` head, or ``None``.

    ``offset`` is the first byte after the coordinate block
    (``grid + 24 * poles_u * poles_v``).  ``record_end`` is the end of the
    surface frame when the caller knows it; without it the decoder uses
    ``len(data)``.  When ``expected_tail_bytes`` is given the bytes after the
    weight block must be exactly that many, otherwise any non-negative tail
    is accepted.  Flat weights are tried first, then the row-compressed
    grammar; every failure path returns ``None``.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        return None
    if record_end is not None and not isinstance(record_end, int):
        return None
    if expected_tail_bytes is not None and not isinstance(expected_tail_bytes, int):
        return None
    end = len(data) if record_end is None else record_end
    if not isinstance(offset, int) or not isinstance(poles_u, int) or not isinstance(poles_v, int):
        return None
    if poles_u < 1 or poles_v < 1:
        return None
    if not 0 <= offset <= end <= len(data):
        return None
    if expected_tail_bytes is not None and expected_tail_bytes < 0:
        return None

    total = poles_u * poles_v
    flat_bytes = 8 * total
    if offset + flat_bytes <= end:
        flat = tuple(
            tuple(_f64le(data, offset + 8 * (i * poles_v + j)) for j in range(poles_v))
            for i in range(poles_u)
        )
        if _positive_row(value for row in flat for value in row):
            tail = end - offset - flat_bytes
            if expected_tail_bytes is None or tail == expected_tail_bytes:
                return CompactWeightsResult(flat, "flat", flat_bytes, tail)

    decoded = _decode_rows(data, offset, end, poles_u, poles_v)
    if decoded is None:
        return None
    rows, cursor = decoded
    tail = end - cursor
    if expected_tail_bytes is not None and tail != expected_tail_bytes:
        return None
    return CompactWeightsResult(rows, "row-compressed", cursor - offset, tail)
