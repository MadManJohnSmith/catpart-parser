"""Structured description of one CATIA V5 document (dyn-35).

:func:`describe` turns a ``.CATPart``/``.CATProduct`` into one
schema-validated, JSON-serialisable document assembled only from trusted
decoders, every claim labelled by ``source`` and ``confidence``;
:func:`to_prompt` renders it as compact deterministic text for an LLM
prompt.  The gaps the format cannot close are listed in
``known_unknowns`` instead of being hidden.
"""

from catpart.describe.describe import (
    CONFIDENCE_ASSUMPTION,
    CONFIDENCE_CANDIDATE,
    CONFIDENCE_CONFIRMED,
    CONFIDENCE_INFERENCE,
    CONFIDENCE_NEGATIVE,
    CONFIDENCE_UNKNOWN,
    DescribeError,
    Description,
    SCHEMA_VERSION,
    describe,
    to_prompt,
)

__all__ = [
    "CONFIDENCE_ASSUMPTION",
    "CONFIDENCE_CANDIDATE",
    "CONFIDENCE_CONFIRMED",
    "CONFIDENCE_INFERENCE",
    "CONFIDENCE_NEGATIVE",
    "CONFIDENCE_UNKNOWN",
    "DescribeError",
    "Description",
    "SCHEMA_VERSION",
    "describe",
    "to_prompt",
]
