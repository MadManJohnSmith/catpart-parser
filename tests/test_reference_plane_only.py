"""Corpus-free tests for the reference-plane-only probe (2026-11-29).

The probe (``scripts/triage/probe_reference_plane_only.py``) classifies the
E5 B-rep faces of a part as bounded or unbounded from the parameter values
their loops reference.  These tests build E5 streams from bytes and pin:

- the ``0x80 + n`` lead law of topology records, in both writer forms of the
  loop (newer: pairs + trailing surface reference; older: pairs only);
- both ``0x0e`` value-count forms (``0x80+k`` byte and ``u32le k``);
- the unbounded/bounded/mixed decision at the ``1e6`` sentinel, and that a
  broken reference yields ``unresolved`` (never ``unbounded``);
- the file verdict requires every face unbounded AND no A/B face/loop frame
  AND no stride-8 face-bound run.

Fixtures are synthetic; no corpus binary is read.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import probe_reference_plane_only as probe  # noqa: E402


def rec(cls: int, rid: int, payload: bytes, sub: int = 0) -> bytes:
    """One ``e5 0d`` record: 13-byte header + payload."""
    return b"\xe5\x0d\x03" + bytes([cls, sub]) + struct.pack("<H", len(payload)) + b"\x00\x00" + struct.pack(
        "<I", rid
    ) + payload


def r(*ids: int) -> bytes:
    """Reference tokens (1-byte form for ids < 128, ``18 lo hi`` otherwise)."""
    out = b""
    for i in ids:
        out += bytes([0x80 + i]) if i < 0x80 else b"\x18" + struct.pack("<H", i)
    return out


def counted(*ids: int) -> bytes:
    return bytes([0x80 + len(ids)]) + r(*ids)


def param(value: float, new_form: bool = True) -> bytes:
    """A 0x0e bound: two refs (support 1, pcurve 2) and two (f64, u32) values."""
    count = b"\x82" if new_form else struct.pack("<I", 2)
    return counted(1, 2) + count + (struct.pack("<d", value) + struct.pack("<I", 1)) * 2


def square_face(values: list[float], new_loop_form: bool = True, new_param_form: bool = True) -> bytes:
    """Face 9 -> loop 10 -> four edge-uses 20..23 -> params 30..37 (two per edge)."""
    out = rec(0x00, 9, counted(3, 10) + b"\x01\x00")
    pairs = []
    for e in range(4):
        pairs += [40 + e, 20 + e]
    loop_refs = pairs + ([3] if new_loop_form else [])
    out += rec(0x09, 10, counted(*loop_refs) + b"\x84\x01\x00\x01\x00\xff\xff")
    for e in range(4):
        out += rec(0xFF, 20 + e, counted(50, 60 + e, 61 + e, 30 + 2 * e, 31 + 2 * e) + b"\x21")
        out += rec(0x0E, 30 + 2 * e, param(values[2 * e], new_param_form))
        out += rec(0x0E, 31 + 2 * e, param(values[2 * e + 1], new_param_form))
    return out


def stream(body: bytes) -> bytes:
    return b"\x00" * 64 + body + b"\x00" * 64


def whole(data: bytes):
    return [(0, len(data))]


def test_ref_tokens_cover_the_dialect():
    assert probe.ref_token(b"\x85", 0) == (5, 1)
    assert probe.ref_token(b"\x08\x7f", 0) == (0x7F, 2)
    assert probe.ref_token(b"\x10\x02", 0) == (0x200, 2)
    assert probe.ref_token(b"\x18\x34\x12", 0) == (0x1234, 3)
    assert probe.ref_token(b"\x38\x01\x02\x03", 0) == (0x030201, 4)
    assert probe.ref_token(b"\x30\x01\x02", 0) == (0x020100, 3)
    assert probe.ref_token(b"\x05", 0) is None


def _faces(data: bytes):
    byid = probe.e5_by_id(data, whole(data))
    return [probe.classify_face(byid, pl) for cls, pl in byid.values() if cls == probe.FACE]


def test_unbounded_square_in_both_writer_forms():
    for new_loop in (True, False):
        for new_param in (True, False):
            sentinel = 1e7 if new_param else 1e6
            data = stream(square_face([-sentinel, sentinel] * 4, new_loop, new_param))
            assert _faces(data) == ["unbounded"], (new_loop, new_param)


def test_bounded_and_mixed_faces():
    assert _faces(stream(square_face([0.0, 25.0] * 4))) == ["bounded"]
    assert _faces(stream(square_face([0.0, 25.0, -1e7, 1e7] * 2))) == ["mixed"]


def test_missing_parameter_record_is_unresolved_not_unbounded():
    body = square_face([-1e7, 1e7] * 4)
    cut = body.index(rec(0x0E, 37, param(1e7)))
    assert _faces(stream(body[:cut])) == ["unresolved"]


def test_verdict_needs_every_independent_check():
    plain = stream(square_face([-1e7, 1e7] * 4))
    assert probe.measure(plain, whole(plain))["verdict"] == "reference-plane-only"
    with_fbb = plain + b"\x30\x04\x04\xff\x01\x02\x03\x04" * 3
    assert probe.measure(with_fbb, whole(with_fbb))["verdict"] == "other"
    bounded = stream(square_face([0.0, 5.0] * 4))
    m = probe.measure(bounded, whole(bounded))
    assert (m["faces_bounded"], m["verdict"]) == (1, "other")
