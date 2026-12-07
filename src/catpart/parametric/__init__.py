"""Parametric records: the spec tree behind the framed CATIA names.

The writer stores the specification tree as length-framed ASCII names
(``L = strlen + 1`` over ``[A-Za-z0-9_.-]``) interleaved with binary
records; a parameter-name item is ``fe``-marked and followed by a value
record whose ``e6`` tag carries a little-endian float64.

- :mod:`catpart.parametric.spec_tree` -- the typed decoder
  (:func:`~catpart.parametric.spec_tree.scan_spec_tree`), returning the
  ordered item list ``{name, kind, tag, value, offset, confidence}``.

What is confirmed, candidate and negative is recorded in
``docs/format/parametric-records.md`` (evidence:
``docs/evidence/2026-12-06-spec-tree-forensics.md``). No parent/child
link and no unit is emitted: both are documented negatives.
"""

from catpart.parametric.spec_tree import (
    KIND_FEATURE,
    KIND_PARAMETER,
    KIND_UNKNOWN,
    SCHEMA_VERSION,
    SpecTree,
    SpecTreeItem,
    scan_spec_tree,
)

__all__ = [
    "KIND_FEATURE",
    "KIND_PARAMETER",
    "KIND_UNKNOWN",
    "SCHEMA_VERSION",
    "SpecTree",
    "SpecTreeItem",
    "scan_spec_tree",
]
