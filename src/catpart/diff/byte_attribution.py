"""Attribute changed bytes between two revisions to semantic layers (dyn-65).

:func:`attribute_diff_regions` aligns two documents with the same bounded
chunk-hash matcher the version differ uses
(:func:`catpart.diff.version_diff._changed_spans`), then intersects every
changed region with the two :class:`catpart.byte_map.DocumentByteMap`
partitions.  A changed byte counts as *attributed* only when the paired
bytes on both sides belong to the same semantic layer (or, for a pure
insertion/deletion, when the present side is mapped at all); everything
else is the exact ``unexplained_bytes`` remainder.

This closes the ``0.000001`` explained-byte blind spot of
``docs/evidence/2026-12-07-version-differ.md`` honestly: the geometry store,
container table, spec-tree names and assembly records now carry byte spans,
so a changed geometry block is attributed to ``geometry_store`` even though
the mesh is still not byte-localized.  Nothing is over-claimed -- a name on
one side paired with opaque bytes on the other stays unexplained.

Accounting is exact by construction, for every input::

    attributed_bytes + unexplained_bytes == changed_bytes
"""

from __future__ import annotations

import bisect
import dataclasses

from catpart.byte_map import (
    CONFIDENCE_RANK,
    LAYER_UNMAPPED,
    ByteSpan,
    DocumentByteMap,
    map_document_bytes,
)
from catpart.diff.version_diff import MAX_REGIONS, _changed_spans

_RANK_CONFIDENCE = {rank: name for name, rank in CONFIDENCE_RANK.items()}


# ---------------------------------------------------------------------------
# dataclasses


@dataclasses.dataclass(frozen=True)
class AttributedRegion:
    """One changed region and how its bytes were attributed."""

    a_start: int
    a_end: int
    b_start: int
    b_end: int
    length: int
    attributed: int
    unexplained: int
    by_layer: dict[str, int]

    def to_dict(self) -> dict:
        return {
            "a_start": self.a_start,
            "a_end": self.a_end,
            "b_start": self.b_start,
            "b_end": self.b_end,
            "length": self.length,
            "attributed": self.attributed,
            "unexplained": self.unexplained,
            "by_layer": dict(sorted(self.by_layer.items())),
        }


@dataclasses.dataclass(frozen=True)
class ByteDiffAttribution:
    """The exact byte attribution of one revision pair."""

    size_a: int
    size_b: int
    identical: bool
    changed_bytes: int
    attributed_bytes: int
    unexplained_bytes: int
    by_layer: dict[str, int]
    by_container: dict[str, int]
    by_confidence: dict[str, int]
    regions: tuple[AttributedRegion, ...]
    regions_total: int
    truncated: bool

    @property
    def explained_fraction(self) -> float:
        if not self.changed_bytes:
            return 1.0
        return self.attributed_bytes / self.changed_bytes

    def is_exact(self) -> bool:
        return self.attributed_bytes + self.unexplained_bytes == self.changed_bytes

    def summary(self) -> dict:
        return {
            "size_a": self.size_a,
            "size_b": self.size_b,
            "identical": self.identical,
            "changed_bytes": self.changed_bytes,
            "attributed_bytes": self.attributed_bytes,
            "unexplained_bytes": self.unexplained_bytes,
            "explained_fraction": self.explained_fraction,
            "by_layer": dict(sorted(self.by_layer.items())),
            "by_container": dict(sorted(self.by_container.items())),
            "by_confidence": dict(sorted(self.by_confidence.items())),
            "regions_total": self.regions_total,
            "regions_listed": len(self.regions),
            "truncated": self.truncated,
        }

    def to_dict(self) -> dict:
        document = self.summary()
        document["regions"] = [region.to_dict() for region in self.regions]
        return document


# ---------------------------------------------------------------------------
# span intersection


class _Side:
    """A sorted, non-overlapping partition with cached starts."""

    def __init__(self, document: DocumentByteMap) -> None:
        self.spans: tuple[ByteSpan, ...] = document.spans
        self.starts = [span.start for span in self.spans]

    def segments(self, lo: int, hi: int) -> list[tuple[int, ByteSpan]]:
        """``(length, span)`` pieces of ``[lo, hi)`` in order."""
        if lo >= hi or not self.spans:
            return []
        index = bisect.bisect_right(self.starts, lo) - 1
        if index < 0:
            index = 0
        out: list[tuple[int, ByteSpan]] = []
        for span in self.spans[index:]:
            if span.start >= hi:
                break
            start = max(span.start, lo)
            end = min(span.end, hi)
            if end > start:
                out.append((end - start, span))
        return out


# ---------------------------------------------------------------------------
# attribution


class _Totals:
    def __init__(self) -> None:
        self.by_layer: dict[str, int] = {}
        self.by_container: dict[str, int] = {}
        self.by_confidence: dict[str, int] = {}
        self.attributed = 0
        self.unexplained = 0

    def _bump(self, table: dict[str, int], key: str, amount: int) -> None:
        table[key] = table.get(key, 0) + amount

    def attribute(self, amount: int, layer: str, container: str, confidence: str) -> None:
        self.attributed += amount
        self._bump(self.by_layer, layer, amount)
        self._bump(self.by_container, container, amount)
        self._bump(self.by_confidence, confidence, amount)

    def miss(self, amount: int) -> None:
        self.unexplained += amount


def _min_confidence(left: ByteSpan, right: ByteSpan) -> str:
    rank = min(
        CONFIDENCE_RANK.get(left.confidence, 0),
        CONFIDENCE_RANK.get(right.confidence, 0),
    )
    return _RANK_CONFIDENCE[rank]


def _container(left: ByteSpan, right: ByteSpan) -> str:
    la, lb = left.label, right.label
    if la and lb:
        return la if la == lb else f"{la}->{lb}"
    return la or lb or "(none)"


def _attribute_pair(amount: int, left: ByteSpan, right: ByteSpan, totals: _Totals) -> None:
    if (
        left.semantic_layer == right.semantic_layer
        and left.semantic_layer != LAYER_UNMAPPED
    ):
        totals.attribute(
            amount,
            left.semantic_layer,
            _container(left, right),
            _min_confidence(left, right),
        )
    else:
        totals.miss(amount)


def _attribute_single(amount: int, span: ByteSpan, totals: _Totals) -> None:
    if span.semantic_layer == LAYER_UNMAPPED:
        totals.miss(amount)
    else:
        totals.attribute(
            amount,
            span.semantic_layer,
            span.label or "(none)",
            span.confidence,
        )


def _pair_streams(
    stream_a: list[tuple[int, ByteSpan]],
    stream_b: list[tuple[int, ByteSpan]],
    totals: _Totals,
) -> None:
    """Consume two streams by relative position, pairing equal lengths."""
    index_a = index_b = 0
    remaining_a = stream_a[0][0] if stream_a else 0
    remaining_b = stream_b[0][0] if stream_b else 0
    while index_a < len(stream_a) and index_b < len(stream_b):
        take = min(remaining_a, remaining_b)
        if take:
            _attribute_pair(take, stream_a[index_a][1], stream_b[index_b][1], totals)
        remaining_a -= take
        remaining_b -= take
        if remaining_a == 0:
            index_a += 1
            remaining_a = stream_a[index_a][0] if index_a < len(stream_a) else 0
        if remaining_b == 0:
            index_b += 1
            remaining_b = stream_b[index_b][0] if index_b < len(stream_b) else 0
    _drain(stream_a, index_a, remaining_a, totals)
    _drain(stream_b, index_b, remaining_b, totals)


def _drain(
    stream: list[tuple[int, ByteSpan]],
    index: int,
    remaining: int,
    totals: _Totals,
) -> None:
    """Attribute (or miss) the unpaired tail of the longer stream."""
    if index < len(stream) and remaining:
        _attribute_single(remaining, stream[index][1], totals)
        index += 1
    for length, span in stream[index:]:
        _attribute_single(length, span, totals)


# ---------------------------------------------------------------------------
# public entry point


def attribute_diff_regions(
    a: bytes | bytearray | memoryview,
    b: bytes | bytearray | memoryview,
) -> ByteDiffAttribution:
    """Attribute the changed bytes between ``a`` and ``b`` to semantic layers.

    Total on any inputs: identical documents yield an empty attribution,
    garbage yields unmapped bytes (hence unexplained), and the exact
    invariant ``attributed_bytes + unexplained_bytes == changed_bytes``
    always holds.
    """
    raw_a = bytes(a)
    raw_b = bytes(b)
    side_a = _Side(map_document_bytes(raw_a))
    side_b = _Side(map_document_bytes(raw_b))
    totals = _Totals()
    regions: list[AttributedRegion] = []
    regions_total = 0
    for a_lo, a_hi, b_lo, b_hi in _changed_spans(raw_a, raw_b):
        length = max(a_hi - a_lo, b_hi - b_lo)
        if length <= 0:
            continue
        regions_total += 1
        before_attributed = totals.attributed
        before_unexplained = totals.unexplained
        before_layers = dict(totals.by_layer)
        segments_a = side_a.segments(a_lo, a_hi)
        segments_b = side_b.segments(b_lo, b_hi)
        if segments_a and segments_b:
            _pair_streams(segments_a, segments_b, totals)
        elif segments_a:
            _drain(segments_a, 0, 0, totals)
        elif segments_b:
            _drain(segments_b, 0, 0, totals)
        else:
            totals.miss(length)
        if len(regions) < MAX_REGIONS:
            layer_delta: dict[str, int] = {}
            for layer, amount in totals.by_layer.items():
                delta = amount - before_layers.get(layer, 0)
                if delta:
                    layer_delta[layer] = delta
            regions.append(
                AttributedRegion(
                    a_start=a_lo,
                    a_end=a_hi,
                    b_start=b_lo,
                    b_end=b_hi,
                    length=length,
                    attributed=totals.attributed - before_attributed,
                    unexplained=totals.unexplained - before_unexplained,
                    by_layer=layer_delta,
                )
            )
    return ByteDiffAttribution(
        size_a=len(raw_a),
        size_b=len(raw_b),
        identical=raw_a == raw_b,
        changed_bytes=totals.attributed + totals.unexplained,
        attributed_bytes=totals.attributed,
        unexplained_bytes=totals.unexplained,
        by_layer=dict(totals.by_layer),
        by_container=dict(totals.by_container),
        by_confidence=dict(totals.by_confidence),
        regions=tuple(regions),
        regions_total=regions_total,
        truncated=regions_total > MAX_REGIONS,
    )
