"""Assembly graphs: products, parts, instances, constraints and versions.

One entry point builds a JSON-serialisable, schema-validated graph from a
``.CATProduct`` (schema ``assembly-graph-v1``), and two operations work on
it: :func:`flatten` (the leaves as ``(part, world transform)`` records) and
:func:`diff_graphs` (a structured, deterministic version diff).

- :mod:`catpart.assembly.graph` -- :func:`build_assembly_graph`, the walk,
  the graph document, :func:`flatten` and :func:`diff_graphs`;
- :mod:`catpart.assembly.transforms` -- the rigid 4x4 composition
  (``assembly = t + R @ local``, millimetres);
- :mod:`catpart.assembly.constraints` -- the typed constraint vocabulary
  and the documented operands negative.

What is confirmed, candidate and negative is recorded in
``docs/evidence/2026-12-07-assembly-graph.md``.
"""

from catpart.assembly.graph import (
    SCHEMA_NAME,
    SCHEMA_VERSION,
    AssemblyGraph,
    AssemblyGraphError,
    build_assembly_graph,
    diff_graphs,
    flatten,
    summarize,
    validate_assembly_graph,
)

__all__ = [
    "AssemblyGraph",
    "AssemblyGraphError",
    "SCHEMA_NAME",
    "SCHEMA_VERSION",
    "build_assembly_graph",
    "diff_graphs",
    "flatten",
    "summarize",
    "validate_assembly_graph",
]
