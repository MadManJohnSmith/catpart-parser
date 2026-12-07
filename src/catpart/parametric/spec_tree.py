"""Typed decoder for the CATIA specification tree's parametric records.

The decoder implements exactly the measured laws of
``docs/evidence/2026-12-06-spec-tree-forensics.md`` (dyn-14) and nothing
beyond them:

- **framing (confirmed, F-01)**: a name is a maximal run of
  ``[A-Za-z0-9_.-]`` whose immediately preceding byte is ``len(run) + 1``
  (4..40).  Feature names and parameter names obey the same law;
- **parameter marker (confirmed, F-02)**: a parameter-name item carries
  ``fe`` two bytes before the name;
- **value (confirmed within the candidate family, V-01)**: the first
  ``e6`` tag after the name, before the next framed name and inside a
  32-byte window, whose 8-byte payload is a finite little-endian float64
  in the model envelope ``1e-9 < |v| < 1e7``;
- **record skeleton (candidate, V-02)**: the bytes between the name and
  the ``e6`` tag are a candidate record layout (the dominant family is
  ``80 <u16> <enum> 00 e8 <u8> 07 01``); it is reported only through the
  ``tag``/``confidence`` labels, never as a decoded field;
- **negatives**: no unit is emitted (V-06) and no parent/child link is
  emitted (L-02) -- the id tokens group attributes into semantic
  families, they are not instance pointers (note 5.5).

The decoder never raises: malformed, truncated or random input simply
yields fewer (or no) items.  Ordering is deterministic (by offset, the
byte order of the framed names).
"""

from __future__ import annotations

import dataclasses
import math
import re
import struct

#: The name charset of the framing law (identifiers only: feature types,
#: parameter names, attribute names, class names).  The length bound is
#: 4..40, so a length byte is never itself a name character.
NAME_CHARS = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
NAME_RE = re.compile(b"[" + NAME_CHARS + b"]{2,64}")
MIN_LEN = 4
MAX_LEN = 40

#: The measured feature-type vocabulary (dyn-14 and the w4 feature-tree
#: measurement).  The same list is shipped in
#: :mod:`catpart.geometry.display`; it is duplicated here so the
#: parametric package stays independent of the geometry decoders.
FEATURE_TYPES = (
    "Axis",
    "Boundary",
    "Chamfer",
    "Circle",
    "Curve",
    "EdgeFillet",
    "Hole",
    "Line",
    "Mirror",
    "Offset",
    "Pad",
    "Pattern",
    "Plane",
    "Point",
    "Pocket",
    "Rib",
    "Sketch",
)
_FEATURE_FULL_RE = re.compile(
    r"^(?:" + "|".join(FEATURE_TYPES) + r")(?:\.\d+|\d+)?$"
)

#: The only measured value tag and its plausibility envelope.
VALUE_TAG = 0xE6
VALUE_TAG_HEX = "e6"
VALUE_WINDOW = 32
VALUE_FLOOR = 1e-9
VALUE_CEIL = 1e7

#: The item kinds.
KIND_FEATURE = "feature"
KIND_PARAMETER = "parameter"
KIND_UNKNOWN = "unknown"

#: The dyn-14 confidence vocabulary: ``confirmed`` = a byte-measured law at
#: >= 0.98 or a hard invariant; ``candidate`` = measured below the bar or a
#: plausible decode.
CONFIDENCE_CONFIRMED = "confirmed"
CONFIDENCE_CANDIDATE = "candidate"

#: Version of the JSON document :meth:`SpecTree.to_dict` emits (the
#: committed schema is ``src/catpart/schema/spec-tree-v1.json``).
SCHEMA_VERSION = 1


@dataclasses.dataclass(frozen=True)
class SpecTreeItem:
    """One framed name and what the measured laws say about it.

    ``tag`` is the value tag that carried ``value`` (``"e6"``) or ``None``;
    ``value`` is the decoded little-endian float64 for a parameter item and
    ``None`` otherwise (the name is always kept).  ``confidence`` is the
    dyn-14 label for the item's strongest claim.
    """

    name: str
    kind: str
    tag: str | None
    value: float | None
    offset: int
    confidence: str

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "tag": self.tag,
            "value": self.value,
            "offset": self.offset,
            "confidence": self.confidence,
        }


@dataclasses.dataclass(frozen=True)
class SpecTree:
    """The ordered spec-tree items of one part (byte order, by offset)."""

    items: tuple[SpecTreeItem, ...]

    def __iter__(self):
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def parameters(self) -> tuple[SpecTreeItem, ...]:
        """The decoded parameter items (the ``(name, value)`` sites)."""
        return tuple(item for item in self.items if item.kind == KIND_PARAMETER)

    def to_dict(self) -> dict:
        """The schema-v1 document (``{"schema_version": 1, "items": [...]}``)."""
        return {
            "schema_version": SCHEMA_VERSION,
            "items": [item.to_dict() for item in self.items],
        }


def _as_bytes(data) -> bytes:
    """Materialize the input as ``bytes`` (a memoryview is copied once)."""
    if isinstance(data, bytes):
        return data
    if isinstance(data, bytearray):
        return bytes(data)
    return bytes(memoryview(data))


def framed_names(data, lo: int = 0, hi: int | None = None):
    """Yield ``(offset, length_byte, name_bytes)`` for every framed name.

    ``offset`` is the first name byte (the length byte is at
    ``offset - 1``).  The law is the dyn-14 one: a length byte ``L``
    (4..40) followed by exactly ``L - 1`` name-charset bytes, the run
    being maximal in the charset.
    """
    if hi is None:
        hi = len(data)
    for match in NAME_RE.finditer(data, lo, hi):
        run = match.group()
        start = match.start()
        length = len(run) + 1
        if not MIN_LEN <= length <= MAX_LEN:
            continue
        if start < 1 or data[start - 1] != length:
            continue
        yield start, length, run


def _feature_type(run: bytes) -> str | None:
    """The measured feature type of ``run`` or ``None`` (instance suffix allowed)."""
    text = run.decode("ascii", "replace")
    if _FEATURE_FULL_RE.match(text) is None:
        return None
    return text.split(".")[0].rstrip("0123456789")


def _name_family(run: bytes) -> str:
    """The dyn-14 name family: ``feature``, ``attribute``, ``class`` or ``other``.

    Parameter-ness is not a property of the text alone (it is the value
    site that follows), so it is decided in :func:`scan_spec_tree`.
    """
    if _feature_type(run) is not None:
        return "feature"
    if run[:1] == b"_":
        return "attribute"
    text = run.decode("ascii", "replace")
    if text[:1].isupper() and re.match(r"^[A-Za-z][A-Za-z0-9]*$", text):
        return "class"
    return "other"


def _plausible(value: float) -> bool:
    return math.isfinite(value) and VALUE_FLOOR < abs(value) < VALUE_CEIL


def find_value(data, start: int, limit: int | None = None):
    """The first plausible ``e6 <f64le>`` value in ``[start, limit)``.

    The search is bounded by the 32-byte window and never crosses
    ``limit`` (the next framed name): a value belongs to the nearest
    preceding name only when no other name intervenes.  Returns
    ``(tag_offset, value)`` or ``None``.  The float64 is little-endian
    only: the big-endian control is the measured plausibility separator.
    """
    end = min(len(data), start + VALUE_WINDOW)
    if limit is not None:
        end = min(end, limit)
    tag = bytes((VALUE_TAG,))
    pos = data.find(tag, start, end)
    while pos >= 0:
        chunk = data[pos + 1 : pos + 9]
        if len(chunk) == 8:
            value = struct.unpack("<d", chunk)[0]
            if _plausible(value):
                return pos, value
        pos = data.find(tag, pos + 1, end)
    return None


def scan_spec_tree(data: bytes | bytearray | memoryview) -> SpecTree:
    """Decode one part's specification tree into ordered typed items.

    Every framed name yields one item:

    - ``feature`` (``confirmed``): a name matching the measured feature
      vocabulary (``Sketch``, ``Pad1``, ``Sketch.1`` ...);
    - ``parameter`` (``candidate``): an ``fe``-marked name followed by a
      plausible ``e6`` little-endian float64 before the next name; the
      value and tag are carried on the item;
    - ``unknown`` (``candidate``): every other framed name, kept with a
      ``None`` value -- attribute and class names included.

    Never raises: on malformed input the scan returns the items it could
    establish (possibly none).
    """
    try:
        raw = _as_bytes(data)
    except Exception:  # noqa: BLE001 - not bytes-like: an empty tree, never a raise
        return SpecTree(())
    items: list[SpecTreeItem] = []
    names = list(framed_names(raw))
    for index, (offset, _length, run) in enumerate(names):
        next_offset = names[index + 1][0] if index + 1 < len(names) else len(raw)
        name = run.decode("ascii", "replace")
        family = _name_family(run)
        if family == "feature":
            items.append(
                SpecTreeItem(
                    name=name,
                    kind=KIND_FEATURE,
                    tag=None,
                    value=None,
                    offset=offset,
                    confidence=CONFIDENCE_CONFIRMED,
                )
            )
            continue
        if family == "attribute":
            items.append(
                SpecTreeItem(
                    name=name,
                    kind=KIND_UNKNOWN,
                    tag=None,
                    value=None,
                    offset=offset,
                    confidence=CONFIDENCE_CANDIDATE,
                )
            )
            continue
        # A parameter-name item: the fe-tagged identifier the writer frames
        # before a value record (the dyn-14 condition, verbatim).
        site = None
        if (
            offset >= 2
            and raw[offset - 2] == 0xFE
            and len(run) >= 4
            and run[:1].isalpha()
        ):
            site = find_value(raw, offset + len(run), limit=next_offset)
        if site is not None:
            items.append(
                SpecTreeItem(
                    name=name,
                    kind=KIND_PARAMETER,
                    tag=VALUE_TAG_HEX,
                    value=site[1],
                    offset=offset,
                    confidence=CONFIDENCE_CANDIDATE,
                )
            )
            continue
        items.append(
            SpecTreeItem(
                name=name,
                kind=KIND_UNKNOWN,
                tag=None,
                value=None,
                offset=offset,
                confidence=CONFIDENCE_CANDIDATE,
            )
        )
    return SpecTree(tuple(items))
