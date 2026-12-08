"""Version comparison: the structured, fail-closed diff of two CATIA docs.

The first AI-copilot primitive (dyn-34): COMPARE VERSIONS.
:func:`diff_versions` returns a schema-validated :class:`VersionDiff` and
:func:`summarize` renders it as one deterministic paragraph.
"""

from catpart.diff.byte_attribution import (
    AttributedRegion,
    ByteDiffAttribution,
    attribute_diff_regions,
)
from catpart.diff.version_diff import (
    SCHEMA_NAME,
    SCHEMA_VERSION,
    VersionDiff,
    diff_versions,
    summarize,
)

__all__ = [
    "AttributedRegion",
    "ByteDiffAttribution",
    "SCHEMA_NAME",
    "SCHEMA_VERSION",
    "VersionDiff",
    "attribute_diff_regions",
    "diff_versions",
    "summarize",
]
