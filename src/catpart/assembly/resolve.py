"""Fail-closed resolution of CATIA assembly references to files.

A CATProduct stores the *internal* name of its children, not the file name:
``Part001``, ``512.000_NOTE``, ``Battery 6Volts``, ``Adaptive.1``.  The corpus
stores the files as CATIA saved them, so the stem on disk differs by case,
whitespace, an instance ordinal, a copy suffix or a separator.  dyn-36
resolved stem-exactly (case-insensitive) and reported every mismatch as
``missing-file`` (5,653 records on the 370 dev products).

This module adds an explicit, ordered normalisation ladder and resolves only
when a stage has **exactly one** candidate.  It never guesses, and a stage
that finds several candidates stops the ladder as ``ambiguous`` (a weaker
stage is never consulted afterwards).

Ladder (cumulative; the first stage with any candidate decides):

0. ``exact`` -- ``.CATPart``/``.CATProduct`` extension stripped from the
   reference, case-folded (the pre-dyn-46 stem-exact rule);
1. ``whitespace`` -- plus surrounding whitespace stripped on both sides
   (``Bague centrale`` vs ``Bague centrale .CATPart``);
2. ``instance-ordinal`` -- plus a trailing ``.<digits>`` (the CATIA instance
   ordinal: ``Adaptive.1`` -> ``Adaptive``);
3. ``copy-suffix`` -- plus a trailing ``[ _-]<digits>``, ``(<digits>)`` or
   ``[ _-]v<digits>`` (saved copies: ``main_1``, ``Foo(1)``, ``Bar_v2``);
4. ``separator`` -- plus every non-alphanumeric character removed
   (``Battery 6Volts`` -> ``battery6volts``,
   ``Geometrical Bundle1`` -> ``geometricalbundle1``).

A reference containing a path separator is matched as a relative path only
(stages 0-1), never by its basename: parameter paths such as
``Manikin1.1/Anthropometry.1/Longueur`` are not file references.

The normalisation is a naming convention, not an identity proof: a resolved
reference is labelled ``normalised`` with the rule that matched, and the
caller keeps it distinguishable from an ``exact`` hit.
"""

from __future__ import annotations

import collections
import dataclasses
import re
from collections.abc import Iterable

#: The four labels of a resolution (also the eval CSV vocabulary).
EXACT = "exact"
NORMALISED = "normalised"
AMBIGUOUS = "ambiguous"
ABSENT = "absent"

_EXTENSION = re.compile(r"\.(?:catpart|catproduct)$", re.IGNORECASE)
_INSTANCE_ORDINAL = re.compile(r"\.\d+$")
_COPY_SUFFIX = re.compile(r"(?:\(\d+\)|[ _-]v\d+|[ _-]\d+)$", re.IGNORECASE)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

#: Stage labels, in ladder order (index == stage number).
STAGE_RULES = ("", "whitespace", "instance-ordinal", "copy-suffix", "separator")


@dataclasses.dataclass(frozen=True)
class Resolution:
    """One reference resolved against the file index.

    ``status`` is :data:`EXACT`, :data:`NORMALISED`, :data:`AMBIGUOUS` or
    :data:`ABSENT`; ``candidate`` is the matched relative path (POSIX) only
    when the status resolves, ``rule`` the normalisation stage that decided
    (``""`` for exact/absent) and ``detail`` a human-readable reason.
    """

    status: str
    candidate: str | None = None
    rule: str = ""
    detail: str = ""

    @property
    def resolved(self) -> bool:
        return self.status in (EXACT, NORMALISED)


def reference_name(reference: str) -> str:
    """The reference with the CATIA extension and surrounding space stripped."""
    return _EXTENSION.sub("", (reference or "").replace("\\", "/").strip()).strip()


def stage_keys(name: str) -> list[str]:
    """The five cumulative normalisation keys of ``name``, ladder order."""
    base = _EXTENSION.sub("", name)
    keys = [base.casefold()]
    trimmed = base.strip()
    keys.append(trimmed.casefold())
    ordinal = _INSTANCE_ORDINAL.sub("", trimmed)
    keys.append(ordinal.casefold())
    copy = _COPY_SUFFIX.sub("", ordinal)
    keys.append(copy.casefold())
    keys.append(_NON_ALNUM.sub("", copy.casefold()))
    return keys


class Resolver:
    """An immutable file index resolved by the normalisation ladder.

    ``paths`` are the files under the search root as relative POSIX paths
    (with extension).  The index is sorted, so every candidate list -- and
    every ambiguity verdict -- is deterministic.
    """

    def __init__(self, paths: Iterable[str], *, max_stage: int = 4) -> None:
        if not 0 <= max_stage < len(STAGE_RULES):
            raise ValueError(f"max_stage must be in [0, {len(STAGE_RULES) - 1}]")
        self.max_stage = max_stage
        self.paths: list[str] = sorted(
            {str(path).replace("\\", "/") for path in paths}
        )
        # basename keys (name references) and full-path keys (path references)
        self._names: list[dict[str, list[str]]] = [
            collections.defaultdict(list) for _ in STAGE_RULES
        ]
        self._full: list[dict[str, list[str]]] = [
            collections.defaultdict(list) for _ in STAGE_RULES
        ]
        for path in self.paths:
            name = _EXTENSION.sub("", path)
            basename = name.rsplit("/", 1)[-1]
            by_name = stage_keys(basename)
            by_path = stage_keys(name)
            for stage in range(len(STAGE_RULES)):
                self._names[stage][by_name[stage]].append(path)
                self._full[stage][by_path[stage]].append(path)
        for index in self._names + self._full:
            for key in index:
                index[key] = sorted(set(index[key]))

    def resolve(self, reference: str) -> Resolution:
        """Resolve one reference, or label why it cannot be resolved."""
        raw = (reference or "").replace("\\", "/").strip()
        if not raw:
            return Resolution(ABSENT, detail="empty reference")
        name = reference_name(raw)
        is_path = "/" in name
        if is_path:
            stages = stage_keys(name)[: min(2, self.max_stage + 1)]
            index = self._full
        else:
            name = name.rsplit("/", 1)[-1]
            stages = stage_keys(name)[: self.max_stage + 1]
            index = self._names
        for stage, key in enumerate(stages):
            candidates = index[stage].get(key) or []
            if not candidates:
                continue
            rule = STAGE_RULES[stage]
            if len(candidates) == 1:
                status = EXACT if stage == 0 else NORMALISED
                return Resolution(status, candidates[0], rule)
            names = ", ".join(candidates)
            where = f" under {rule}" if rule else ""
            return Resolution(
                AMBIGUOUS, None, rule,
                f"{len(candidates)} candidates{where}: {names}",
            )
        if is_path:
            return Resolution(
                ABSENT, detail=f"no file at relative path {raw!r}"
            )
        return Resolution(ABSENT, detail=f"no file named {name!r}")


__all__ = [
    "ABSENT",
    "AMBIGUOUS",
    "EXACT",
    "NORMALISED",
    "Resolution",
    "Resolver",
    "STAGE_RULES",
    "reference_name",
    "stage_keys",
]
