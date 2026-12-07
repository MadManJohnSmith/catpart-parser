#!/usr/bin/env python3
"""Version-pair census: natural CATIA V5 A/B pairs from the dev corpus.

CATIA is not available for controlled A/B experiments, so the corpus's
natural version pairs stand in: files in ``split == "dev"`` of
``manifests/corpus-manifest.csv`` that share ``(kind, lowercase basename
with " (N)" copy suffixes stripped)`` but have distinct ``sha256``.  They
are often the same part saved at different times by the same repo.

The census is read-only and streams one pair at a time (the corpus pass
runs under a 4 GB memory cap).  It emits three CSVs:

- ``version-pairs.csv``: one row per candidate pair with its class
  (``same-design-revision`` / ``same-name-different-design`` /
  ``template-clone`` / ``identical-except-header``), the classifying
  rule, both repos/shas/sizes, and the cheap similarity components
  (size ratio, shared container-name table, shared framed feature
  names, identity document name).
- ``version-pair-diff-regions.csv``: for each ``same-design-revision``
  pair, the byte-diff regions inside aligned structures (header,
  container table, named container X, geometry store, feature-tree
  stream, tail catalog, trailer, unknown) with a change kind
  (``timestamp-like`` / ``counter-id-like`` / ``float64-change`` /
  ``string-change`` / ``insertion`` / ``deletion`` / ``byte-change``)
  and the decoded old/new value when numeric or string.
- ``version-pair-param-candidates.csv``: float64 (BE and LE) and string
  changes within +/-128 bytes of a framed feature name (length byte
  ``L`` then ``L-1`` ASCII bytes) -- candidate edited-parameter sites.

Structures are aligned with the shipped parsers: the container-name
table (``catpart.containers``), storage blocks and their payload
regions (``catpart.geometry.store``), the header (``catpart.header``),
the trailer (``catpart.trailer``), the identity document name
(``catpart.identity``) and the framed feature names
(``catpart.geometry.display``).

Run::

    .venv/bin/python scripts/triage/version_pair_census.py
    .venv/bin/python scripts/triage/version_pair_census.py --limit 5
    .venv/bin/python scripts/triage/version_pair_census.py --corpus-root /path
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import difflib
import hashlib
import math
import mmap
import os
import re
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

from catpart import containers, header, identity, trailer
from catpart.geometry import display, store

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_CORPUS_ROOT = Path(
    os.environ.get("CATPART_CORPUS_ROOT", "/home/alan/dev/catpart-corpus")
)
DEFAULT_OUT_DIR = ROOT / "docs" / "evidence" / "data"

PAIRS_CSV = "version-pairs.csv"
REGIONS_CSV = "version-pair-diff-regions.csv"
PARAMS_CSV = "version-pair-param-candidates.csv"

PAIRS_HEADER = [
    "pair_id",
    "class",
    "rule",
    "repo_a",
    "repo_b",
    "sha_a",
    "sha_b",
    "size_a",
    "size_b",
    "similarity",
    "size_ratio",
    "container_jaccard",
    "feature_jaccard",
    "document_name_a",
    "document_name_b",
    "diff_regions",
]
REGIONS_HEADER = [
    "pair_id",
    "structure",
    "offset_a",
    "offset_b",
    "length",
    "change_kind",
    "old_decoded",
    "new_decoded",
]
PARAMS_HEADER = [
    "pair_id",
    "feature_type",
    "feature_name",
    "feature_offset_a",
    "feature_offset_b",
    "distance",
    "site_kind",
    "offset_a",
    "offset_b",
    "length",
    "old_decoded",
    "new_decoded",
    "label",
]

# --- Classification thresholds (the rule string records the ones used) ---

SAME_REVISION_SIZE = 0.80
SAME_REVISION_CONTAINERS = 0.50
SAME_REVISION_FEATURES = 0.30
SAME_REVISION_FALLBACK_SIZE = 0.90
SAME_REVISION_FALLBACK_CONTAINERS = 0.80
TEMPLATE_CONTAINERS = 0.60
TEMPLATE_SIZE = 0.40

# --- Diff tuning ---

SMALL_LIMIT = 4 * 1024  # difflib SequenceMatcher cap (bytes)
CHUNK = 256  # anchored chunk size above SMALL_LIMIT
MAX_CHUNKS = 20000  # above this, trim common prefix/suffix instead
MERGE_GAP = 32  # equal runs shorter than this are merged into one region
SAMPLE = 256  # decoded old/new sample cap
PARAM_WINDOW = 128  # +/- bytes around a framed feature name
MAX_PARAM_ROWS_PER_WINDOW = 64
TRIM_STEP = 64 * 1024  # byte block used by the prefix/suffix trim

GEOMETRY_CONTAINERS = frozenset(
    {
        "CGMGeom",
        "CATStdCont",
        "CATSeeBodyCont",
        "CATBRepModeContainer",
        "CATCGRCont",
    }
)

COPY_SUFFIX_RE = re.compile(r"\s*\(\d+\)$")
_FEATURE_INSTANCE_RE = re.compile(
    "^(" + "|".join(re.escape(t) for t in display.FEATURE_TYPES) + r")(?:\.\d+|\d+)?$"
)
_ASCII_TIMESTAMP_RE = re.compile(
    r"\d{4}[-/]\d{2}[-/]\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?"
)
_PRINTABLE = frozenset(range(0x20, 0x7F)) | {0x09}

#: Unix seconds / Windows FILETIME envelopes for a plausible save time
#: (1990-2030).  A field is timestamp-like only when BOTH sides land in
#: the envelope and the delta is under 20 years.
_UNIX_LO, _UNIX_HI = 631152000, 1893456000
_FILETIME_LO, _FILETIME_HI = 119600064000000000, 135694656000000000


# ---------------------------------------------------------------------------
# Manifest grouping
# ---------------------------------------------------------------------------


def copy_stem(basename: str) -> str:
    """Lowercase basename with ``" (N)"`` copy suffixes stripped from the stem."""
    stem, ext = os.path.splitext(basename)
    return COPY_SUFFIX_RE.sub("", stem).lower() + ext.lower()


def group_key(row: dict) -> tuple[str, str]:
    return (row["kind"], copy_stem(row["path"].rsplit("/", 1)[-1]))


def load_dev_rows(manifest: Path) -> list[dict]:
    with manifest.open(newline="", encoding="utf-8") as fh:
        return [row for row in csv.DictReader(fh) if row["split"] == "dev"]


def build_groups(rows: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Group dev rows by (kind, copy-stripped basename), one row per sha."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    seen: set[tuple[tuple[str, str], str]] = set()
    for row in rows:
        key = group_key(row)
        if (key, row["sha256"]) in seen:
            continue
        seen.add((key, row["sha256"]))
        groups[key].append(row)
    return {key: value for key, value in groups.items() if len(value) > 1}


def build_pairs(
    groups: dict[tuple[str, str], list[dict]],
) -> list[tuple[tuple[str, str], dict, dict]]:
    pairs = []
    for key in sorted(groups):
        members = sorted(groups[key], key=lambda row: row["sha256"])
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                pairs.append((key, members[i], members[j]))
    return pairs


# ---------------------------------------------------------------------------
# Per-file metadata
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class FileMeta:
    sha: str
    kind: str
    repo: str
    size: int
    container_names: frozenset[str]
    container_count: int
    feature_types: tuple[tuple[str, int, int], ...]
    feature_name_count: int
    feature_names: tuple[tuple[str, str, int, int], ...]
    document_name: str | None
    header_dword8: int
    has_trailer: bool
    detected_version: str

    @property
    def feature_type_set(self) -> frozenset[str]:
        return frozenset(item[0] for item in self.feature_types)


def _open_mmap(path: Path):
    fh = path.open("rb")
    try:
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    except Exception:
        fh.close()
        raise
    return fh, mm


class _Mapped:
    """Context manager: open a file as a read-only mmap."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh = None
        self._mm = None

    def __enter__(self):
        self._fh, self._mm = _open_mmap(self.path)
        return self._mm

    def __exit__(self, *exc):
        if self._mm is not None:
            self._mm.close()
        if self._fh is not None:
            self._fh.close()
        return False


def framed_feature_names(data) -> tuple[tuple[str, str, int, int], ...]:
    """Every framed feature name as ``(type, name, offset, length)``.

    The writer's framing is a length byte ``L`` followed by exactly
    ``L - 1`` ASCII name bytes; the name must match a pinned feature type
    with an optional instance suffix (``catpart.geometry.display``).
    ``offset`` is the first name byte (after the length byte).
    """
    found = []
    for match in display.FEATURE_CANDIDATE_RE.finditer(data):
        name = match.group(1)
        if data[match.start()] != len(name) + 1:
            continue
        try:
            text = name.decode("ascii")
        except UnicodeDecodeError:
            continue
        instance = _FEATURE_INSTANCE_RE.match(text)
        if instance is None:
            continue
        typ = text[: instance.end(1)]
        found.append((typ, text, match.start() + 1, len(name)))
    return tuple(found)


def load_meta(row: dict, corpus_root: Path) -> FileMeta:
    path = corpus_root / row["local_path"]
    with _Mapped(path) as data:
        head = header.parse_header(data[:32])
        records = containers.parse_container_table(data)
        tree = display.scan_feature_tree(data)
        names = framed_feature_names(data)
        doc = identity.parse_document_name(data)
        tr = trailer.parse_trailer(data)
        return FileMeta(
            sha=row["sha256"],
            kind=row["kind"],
            repo=row["repo"],
            size=int(row["size_bytes"]),
            container_names=frozenset(record.name for record in records),
            container_count=len(records),
            feature_types=tree.features,
            feature_name_count=tree.feature_names,
            feature_names=names,
            document_name=doc,
            header_dword8=head.header_dword,
            has_trailer=tr is not None,
            detected_version=row.get("detected_version", ""),
        )


# ---------------------------------------------------------------------------
# Cheap similarity and pair classification
# ---------------------------------------------------------------------------


def _jaccard(a: frozenset, b: frozenset) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def similarity(meta_a: FileMeta, meta_b: FileMeta, same_repo: bool) -> dict:
    size_ratio = min(meta_a.size, meta_b.size) / max(meta_a.size, meta_b.size)
    container_jaccard = _jaccard(meta_a.container_names, meta_b.container_names)
    feature_jaccard = _jaccard(
        meta_a.feature_type_set, meta_b.feature_type_set
    )
    if meta_a.document_name and meta_b.document_name:
        doc_score = 1.0 if meta_a.document_name == meta_b.document_name else 0.0
    else:
        doc_score = 0.5
    score = (
        0.40 * size_ratio
        + 0.25 * container_jaccard
        + 0.25 * feature_jaccard
        + 0.10 * doc_score
    )
    if same_repo:
        score = min(1.0, score + 0.05)
    return {
        "similarity": round(score, 4),
        "size_ratio": round(size_ratio, 4),
        "container_jaccard": round(container_jaccard, 4),
        "feature_jaccard": round(feature_jaccard, 4),
    }


def same_bytes_after_header(path_a: Path, path_b: Path) -> bool:
    """True when the two files are byte-identical after the 32-byte header."""
    if path_a.stat().st_size != path_b.stat().st_size:
        return False
    with _Mapped(path_a) as da, _Mapped(path_b) as db:
        if len(da) != len(db):
            return False
        step = 1 << 20
        for offset in range(32, len(da), step):
            if da[offset : offset + step] != db[offset : offset + step]:
                return False
    return True


def classify_pair(
    meta_a: FileMeta,
    meta_b: FileMeta,
    sim: dict,
    same_repo: bool,
    identical_except_header: bool,
) -> tuple[str, str]:
    """Return ``(class, rule)`` for one candidate pair."""
    if identical_except_header:
        return "identical-except-header", "bytes equal after the 32-byte header"
    size_ratio = sim["size_ratio"]
    container_jaccard = sim["container_jaccard"]
    feature_jaccard = sim["feature_jaccard"]
    doc_match = (
        meta_a.document_name is not None
        and meta_a.document_name == meta_b.document_name
    )
    if (
        same_repo
        and size_ratio >= SAME_REVISION_SIZE
        and container_jaccard >= SAME_REVISION_CONTAINERS
        and (
            feature_jaccard >= SAME_REVISION_FEATURES
            or (not meta_a.feature_type_set and not meta_b.feature_type_set and doc_match)
        )
    ):
        return (
            "same-design-revision",
            "same-repo & size_ratio>=0.80 & container_jaccard>=0.50 & "
            "(feature_jaccard>=0.30 | no-feature-names & document-name match)",
        )
    if (
        same_repo
        and size_ratio >= SAME_REVISION_FALLBACK_SIZE
        and container_jaccard >= SAME_REVISION_FALLBACK_CONTAINERS
    ):
        return (
            "same-design-revision",
            "same-repo & size_ratio>=0.90 & container_jaccard>=0.80",
        )
    if container_jaccard >= TEMPLATE_CONTAINERS and size_ratio >= TEMPLATE_SIZE:
        return (
            "template-clone",
            "container_jaccard>=0.60 & size_ratio>=0.40 "
            "(shared skeleton, not a revision)",
        )
    return (
        "same-name-different-design",
        "no shared-revision evidence (similarity below the revision rules)",
    )


# ---------------------------------------------------------------------------
# Change classification
# ---------------------------------------------------------------------------


def _text(value: bytes) -> str:
    return value.decode("ascii", "replace")


def _printable_ratio(value: bytes) -> float:
    if not value:
        return 0.0
    return sum(1 for byte in value if byte in _PRINTABLE) / len(value)


def _escape(value: bytes, limit: int = 60) -> str:
    text = value[:limit].decode("latin-1")
    out = []
    for char in text:
        code = ord(char)
        if 0x20 <= code < 0x7F:
            out.append(char)
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        else:
            out.append(f"\\x{code:02x}")
    return "".join(out)


def _plausible_double(value: float) -> bool:
    return math.isfinite(value) and (value == 0.0 or 1e-9 <= abs(value) <= 1e9)


def _time_value(value: int, width: int) -> bool:
    if width == 4:
        return _UNIX_LO <= value <= _UNIX_HI
    return _FILETIME_LO <= value <= _FILETIME_HI


def _ascii_timestamp(value: bytes) -> str | None:
    match = _ASCII_TIMESTAMP_RE.search(_text(value))
    return match.group(0) if match else None


def _timestamp_pair(old: bytes, new: bytes) -> tuple[str, str] | None:
    ts_old, ts_new = _ascii_timestamp(old), _ascii_timestamp(new)
    if ts_old and ts_new and ts_old != ts_new:
        return ts_old, ts_new
    # A 4-byte field is only tried when the span is exactly 4 bytes: the
    # high half of a big-endian float64 can land in the unix envelope, so
    # a longer span prefers the 8-byte (FILETIME) reading.
    widths = (8,) if len(old) >= 8 and len(new) >= 8 else (4,)
    for width in widths:
        if len(old) < width or len(new) < width:
            continue
        for endian in ("little", "big"):
            a = int.from_bytes(old[:width], endian)
            b = int.from_bytes(new[:width], endian)
            if a == b or not (_time_value(a, width) and _time_value(b, width)):
                continue
            if abs(a - b) < 20 * 365 * 86400 * (10_000_000 if width == 8 else 1):
                return str(a), str(b)
    return None


def float64_windows(old: bytes, new: bytes) -> list[tuple[str, int, float, float]]:
    """Differing plausible float64 windows as ``(endian, index, old, new)``."""
    out = []
    count = min(len(old), len(new)) // 8
    for index in range(count):
        for endian in ("<", ">"):
            a = struct.unpack_from(endian + "d", old, 8 * index)[0]
            b = struct.unpack_from(endian + "d", new, 8 * index)[0]
            if a != b and _plausible_double(a) and _plausible_double(b):
                out.append((endian, index, a, b))
    return out


def _counter_pair(old: bytes, new: bytes) -> tuple[str, str] | None:
    if len(old) != len(new) or not old:
        return None
    for width in (4, 8):
        if len(old) < width:
            continue
        for endian in ("little", "big"):
            a = int.from_bytes(old[:width], endian)
            b = int.from_bytes(new[:width], endian)
            if a != b and abs(a - b) <= 1 << 20:
                return str(a), str(b)
    if len(old) == 16 and sum(x != y for x, y in zip(old, new)) <= 4:
        return old.hex(), new.hex()
    return None


def _string_pair(old: bytes, new: bytes) -> tuple[str, str] | None:
    if len(old) < 2 or len(new) < 2 or old == new:
        return None
    if _printable_ratio(old) < 0.9 or _printable_ratio(new) < 0.9:
        return None
    if not (any(chr(b).isalpha() for b in old) or any(chr(b).isalpha() for b in new)):
        return None
    return _escape(old), _escape(new)


def describe_change(
    old: bytes, new: bytes, tag: str
) -> tuple[str, str, str]:
    """Return ``(change_kind, old_decoded, new_decoded)`` for one span."""
    if tag == "insert":
        return "insertion", "", _escape(new)
    if tag == "delete":
        return "deletion", _escape(old), ""
    stamp = _timestamp_pair(old, new)
    if stamp is not None:
        return "timestamp-like", stamp[0], stamp[1]
    floats = float64_windows(old, new)
    if floats:
        endian, index, a, b = floats[0]
        suffix = "le" if endian == "<" else "be"
        return "float64-change", f"{a:.6g} ({suffix})", f"{b:.6g} ({suffix})"
    strings = _string_pair(old, new)
    if strings is not None:
        return "string-change", strings[0], strings[1]
    counter = _counter_pair(old, new)
    if counter is not None:
        return "counter-id-like", counter[0], counter[1]
    return "byte-change", _escape(old, 32), _escape(new, 32)


# ---------------------------------------------------------------------------
# Diff spans
# ---------------------------------------------------------------------------


def merged_changes(matcher: difflib.SequenceMatcher) -> list[tuple[str, int, int, int, int]]:
    """Matcher opcodes with non-equal spans merged across short equal gaps."""
    ops = list(matcher.get_opcodes())
    spans: list[list[int]] = []
    index = 0
    while index < len(ops):
        tag, i1, i2, j1, j2 = ops[index]
        index += 1
        if tag == "equal":
            continue
        end_i, end_j = i2, j2
        # Absorb a following short equal gap only when another change follows.
        while (
            index + 1 < len(ops)
            and ops[index][0] == "equal"
            and ops[index][2] - ops[index][1] < MERGE_GAP
            and ops[index + 1][0] != "equal"
        ):
            end_i, end_j = ops[index + 1][2], ops[index + 1][4]
            index += 2
        spans.append([i1, end_i, j1, end_j])
    return [
        (_span_tag(i1, i2, j1, j2), i1, i2, j1, j2)
        for i1, i2, j1, j2 in spans
    ]


def _span_tag(i1: int, i2: int, j1: int, j2: int) -> str:
    if i2 > i1 and j2 > j1:
        return "replace"
    if i2 > i1:
        return "delete"
    return "insert"


def _chunk_hashes(data, lo: int, hi: int) -> list[tuple[int, bytes]]:
    out = []
    for offset in range(lo, hi, CHUNK):
        piece = bytes(data[offset : min(offset + CHUNK, hi)])
        out.append((offset, hashlib.blake2b(piece, digest_size=8).digest()))
    return out


def _common_prefix(da, la: int, ha: int, db, lb: int, hb: int) -> int:
    """Length of the common prefix of two regions (linear, chunked)."""
    limit = min(ha - la, hb - lb)
    offset = 0
    while offset < limit:
        step = min(TRIM_STEP, limit - offset)
        if da[la + offset : la + offset + step] != db[lb + offset : lb + offset + step]:
            break
        offset += step
    # Refine inside the failing block byte by byte (bounded by TRIM_STEP).
    while offset < limit and da[la + offset] == db[lb + offset]:
        offset += 1
    return offset


def _common_suffix(da, la: int, ha: int, db, lb: int, hb: int, prefix: int) -> int:
    """Length of the common suffix not overlapping ``prefix``."""
    limit = min(ha - la, hb - lb) - prefix
    offset = 0
    while offset < limit:
        step = min(TRIM_STEP, limit - offset)
        if (
            da[ha - offset - step : ha - offset]
            != db[hb - offset - step : hb - offset]
        ):
            break
        offset += step
    while offset < limit and da[ha - offset - 1] == db[hb - offset - 1]:
        offset += 1
    return offset


def _trimmed_span(da, la: int, ha: int, db, lb: int, hb: int):
    prefix = _common_prefix(da, la, ha, db, lb, hb)
    suffix = _common_suffix(da, la, ha, db, lb, hb, prefix)
    a1, a2 = la + prefix, ha - suffix
    b1, b2 = lb + prefix, hb - suffix
    if a1 >= a2 and b1 >= b2:
        return []
    return [(_span_tag(a1, a2, b1, b2), a1, a2, b1, b2)]


def anchored_changes(
    da, la: int, ha: int, db, lb: int, hb: int
) -> list[tuple[str, int, int, int, int]]:
    """Changed spans of two large regions via anchored chunk hashing."""
    if max(ha - la, hb - lb) // CHUNK > MAX_CHUNKS:
        return _trimmed_span(da, la, ha, db, lb, hb)
    ca = _chunk_hashes(da, la, ha)
    cb = _chunk_hashes(db, lb, hb)
    matcher = difflib.SequenceMatcher(
        None, [h for _, h in ca], [h for _, h in cb], autojunk=False
    )
    out = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        a1 = ca[i1][0] if i1 < len(ca) else ha
        a2 = ca[i2][0] if i2 < len(ca) else ha
        b1 = cb[j1][0] if j1 < len(cb) else hb
        b2 = cb[j2][0] if j2 < len(cb) else hb
        out.append((_span_tag(a1, a2, b1, b2), a1, a2, b1, b2))
    return out


# ---------------------------------------------------------------------------
# Parameter-candidate scan
# ---------------------------------------------------------------------------


def _nearby_names(
    names: tuple[tuple[str, str, int, int], ...], lo: int, hi: int
) -> list[tuple[str, str, int, int, int]]:
    out = []
    for typ, name, offset, length in names:
        if offset + length < lo - PARAM_WINDOW or offset > hi + PARAM_WINDOW:
            continue
        if offset + length < lo:
            distance = lo - (offset + length)
        elif offset > hi:
            distance = offset - hi
        else:
            distance = 0
        out.append((typ, name, offset, length, distance))
    return out


def _structure_near_feature(
    base: str,
    a1: int,
    a2: int,
    b1: int,
    b2: int,
    names_a: tuple[tuple[str, str, int, int], ...],
    names_b: tuple[tuple[str, str, int, int], ...],
) -> str:
    if base in ("header", "container-table", "tail-catalog", "trailer"):
        return base
    if _nearby_names(names_a, a1, a2) or _nearby_names(names_b, b1, b2):
        return "feature-tree-stream"
    return base


def _mapped_offset(
    a1: int, a2: int, b1: int, b2: int, offset: int, tag: str
) -> int | None:
    """Map an offset in A's span to B's span (None when there is no B side)."""
    if tag == "delete":
        return None
    if a2 == a1:
        return b1
    relative = offset - a1
    if a2 - a1 == b2 - b1:
        return b1 + relative
    return b1 + round(relative * (b2 - b1) / (a2 - a1))


def _param_label(kind: str, old: float, new: float) -> str:
    """Evidence label of one parameter candidate.

    ``confirmed``: a full 8-byte float64 window changed and BOTH sides are
    plausible non-zero doubles -- the bytes establish a numeric parameter
    edit at that location (its meaning stays unproven).  ``candidate``: a
    float64 window with a zero side, where a counter/flag reinterpretation
    cannot be excluded.  ``inference``: a nearby string change, which may
    be a shifted property-name stream rather than an edited value.
    """
    if kind == "string":
        return "inference"
    if old != 0.0 and new != 0.0:
        return "confirmed"
    return "candidate"


def _aligned_bounds(lo: int, hi: int, size: int, limit: int) -> tuple[int, int]:
    """Expand ``[lo, hi)`` to whole 8-byte windows, capped to ``limit`` bytes."""
    start = lo - (lo % 8)
    end = min(size, hi + ((8 - hi % 8) % 8))
    if end - start > limit:
        end = start + limit
    return start, end


def scan_param_candidates(
    rows: list[list],
    pair_id: str,
    da,
    a1: int,
    a2: int,
    db,
    b1: int,
    b2: int,
    tag: str,
    names_a: tuple[tuple[str, str, int, int], ...],
    names_b: tuple[tuple[str, str, int, int], ...],
) -> None:
    """Emit float64/string candidates within +/-128 B of framed feature names."""
    seen: set[tuple] = set()
    for side, names, lo, hi in (("a", names_a, a1, a2), ("b", names_b, b1, b2)):
        for typ, name, offset, length, distance in _nearby_names(names, lo, hi):
            w0 = max(lo, offset - PARAM_WINDOW)
            w1 = min(hi, offset + length + PARAM_WINDOW)
            start = w0 - (w0 % 8)
            if start + 8 <= lo:
                start += 8
            if w1 - start < 8:
                continue
            b0 = _mapped_offset(a1, a2, b1, b2, start, tag)
            if b0 is None:
                continue
            b_start = min(max(b0, 0), len(db))
            length_window = min(w1 - start, len(db) - b_start)
            if length_window < 8:
                continue
            emitted = 0
            for index in range(length_window // 8):
                if emitted >= MAX_PARAM_ROWS_PER_WINDOW:
                    break
                old = bytes(da[start + 8 * index : start + 8 * index + 8])
                new = bytes(db[b_start + 8 * index : b_start + 8 * index + 8])
                if len(old) < 8 or len(new) < 8 or old == new:
                    continue
                chosen = None
                for endian in ("<", ">"):
                    a = struct.unpack(endian + "d", old)[0]
                    b = struct.unpack(endian + "d", new)[0]
                    if a != b and _plausible_double(a) and _plausible_double(b):
                        chosen = (endian, a, b)
                        break
                if chosen is None:
                    continue
                endian, a, b = chosen
                key = (start + 8 * index, endian)
                if key in seen:
                    continue
                seen.add(key)
                rows.append(
                    [
                        pair_id,
                        typ,
                        name,
                        offset if side == "a" else -1,
                        offset if side == "b" else -1,
                        distance,
                        "float64-le" if endian == "<" else "float64-be",
                        start + 8 * index,
                        b_start + 8 * index,
                        8,
                        f"{a:.6g}",
                        f"{b:.6g}",
                        _param_label("float64", a, b),
                    ]
                )
                emitted += 1
            old_window = bytes(da[start : start + length_window])
            new_window = bytes(db[b_start : b_start + length_window])
            strings = _string_pair(old_window, new_window)
            if strings is not None:
                key = ("string", start)
                if key not in seen:
                    seen.add(key)
                    rows.append(
                        [
                            pair_id,
                            typ,
                            name,
                            offset if side == "a" else -1,
                            offset if side == "b" else -1,
                            distance,
                            "string-change",
                            start,
                            b_start,
                            length_window,
                            strings[0],
                            strings[1],
                            _param_label("string", 0.0, 0.0),
                        ]
                    )


# ---------------------------------------------------------------------------
# Per-pair diff
# ---------------------------------------------------------------------------


def _trailer_start(data, has_trailer: bool) -> int:
    return len(data) - trailer.TRAILER_SIZE if has_trailer else len(data)


def _block_regions(
    blocks: list[tuple[int, str]], size: int, d8: int, trailer_start: int
) -> list[tuple[str, int, int]]:
    starts = [blk for blk, _ in blocks]
    out = []
    for index, (blk, name) in enumerate(blocks):
        ends = [size, trailer_start]
        if index + 1 < len(starts):
            ends.append(starts[index + 1])
        if 0 < d8 and d8 > blk:
            ends.append(d8)
        end = min(ends)
        if end > blk:
            out.append((name, blk, end))
    return out


def _fixed_regions(
    size: int, d8: int, blocks: list[tuple[int, str]], has_trailer: bool
) -> list[tuple[str, int, int]]:
    trailer_start = size - trailer.TRAILER_SIZE if has_trailer else size
    first = blocks[0][0] if blocks else min(
        value for value in (d8 or size, trailer_start, size)
    )
    prefix_end = min(first, d8 if 0 < d8 < size else size, trailer_start)
    regions = [("header", 0, min(32, size))]
    if prefix_end > 32:
        regions.append(("container-table", 32, prefix_end))
    if 32 < d8 < trailer_start:
        regions.append(("tail-catalog", d8, trailer_start))
    if has_trailer:
        regions.append(("trailer", trailer_start, size))
    return regions


def _structure_label(name: str) -> str:
    if name in GEOMETRY_CONTAINERS:
        return "geometry-store"
    return f"container:{name}"


def _handle_change(
    region_rows: list[list],
    param_rows: list[list],
    pair_id: str,
    structure: str,
    da,
    a1: int,
    a2: int,
    db,
    b1: int,
    b2: int,
    tag: str,
    names_a,
    names_b,
) -> None:
    if tag in ("insert", "delete"):
        old = bytes(da[a1 : min(a2, a1 + SAMPLE)])
        new = bytes(db[b1 : min(b2, b1 + SAMPLE)])
    else:
        sa, ea = _aligned_bounds(a1, a2, len(da), SAMPLE + 8)
        sb, eb = _aligned_bounds(b1, b2, len(db), SAMPLE + 8)
        old = bytes(da[sa:ea])
        new = bytes(db[sb:eb])
    kind, old_decoded, new_decoded = describe_change(old, new, tag)
    struct = _structure_near_feature(structure, a1, a2, b1, b2, names_a, names_b)
    region_rows.append(
        [
            pair_id,
            struct,
            a1,
            b1,
            max(a2 - a1, b2 - b1),
            kind,
            old_decoded,
            new_decoded,
        ]
    )
    scan_param_candidates(
        param_rows, pair_id, da, a1, a2, db, b1, b2, tag, names_a, names_b
    )


def diff_region(
    region_rows: list[list],
    param_rows: list[list],
    pair_id: str,
    structure: str,
    da,
    la: int,
    ha: int,
    db,
    lb: int,
    hb: int,
    names_a,
    names_b,
) -> int:
    if ha <= la and hb <= lb:
        return 0
    if ha <= la or hb <= lb:
        tag = "insert" if ha <= la else "delete"
        _handle_change(
            region_rows, param_rows, pair_id, structure, da, la, ha, db, lb, hb,
            tag, names_a, names_b,
        )
        return 1
    if max(ha - la, hb - lb) <= SMALL_LIMIT:
        a = bytes(da[la:ha])
        b = bytes(db[lb:hb])
        matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
        spans = merged_changes(matcher)
        for tag, i1, i2, j1, j2 in spans:
            _handle_change(
                region_rows, param_rows, pair_id, structure,
                da, la + i1, la + i2, db, lb + j1, lb + j2,
                tag, names_a, names_b,
            )
        return len(spans)
    spans = anchored_changes(da, la, ha, db, lb, hb)
    for tag, a1, a2, b1, b2 in spans:
        _handle_change(
            region_rows, param_rows, pair_id, structure,
            da, a1, a2, db, b1, b2, tag, names_a, names_b,
        )
    return len(spans)


def diff_pair(
    pair_id: str,
    path_a: Path,
    path_b: Path,
    meta_a: FileMeta,
    meta_b: FileMeta,
    region_rows: list[list],
    param_rows: list[list],
) -> int:
    with _Mapped(path_a) as da, _Mapped(path_b) as db:
        blocks_a = store.valid_blocks(da)
        blocks_b = store.valid_blocks(db)
        d8a, d8b = meta_a.header_dword8, meta_b.header_dword8
        fixed_a = _fixed_regions(len(da), d8a, blocks_a, meta_a.has_trailer)
        fixed_b = _fixed_regions(len(db), d8b, blocks_b, meta_b.has_trailer)
        regions_a = _block_regions(blocks_a, len(da), d8a, _trailer_start(da, meta_a.has_trailer))
        regions_b = _block_regions(blocks_b, len(db), d8b, _trailer_start(db, meta_b.has_trailer))
        count = 0
        map_a = dict((name, (lo, hi)) for name, lo, hi in fixed_a)
        map_b = dict((name, (lo, hi)) for name, lo, hi in fixed_b)
        for name in ("header", "container-table", "tail-catalog", "trailer"):
            if name in map_a and name in map_b:
                la, ha = map_a[name]
                lb, hb = map_b[name]
                count += diff_region(
                    region_rows, param_rows, pair_id, name,
                    da, la, ha, db, lb, hb, meta_a.feature_names, meta_b.feature_names,
                )
            elif name in map_a:
                la, ha = map_a[name]
                count += diff_region(
                    region_rows, param_rows, pair_id, name,
                    da, la, ha, db, 0, 0, meta_a.feature_names, meta_b.feature_names,
                )
            elif name in map_b:
                lb, hb = map_b[name]
                count += diff_region(
                    region_rows, param_rows, pair_id, name,
                    da, 0, 0, db, lb, hb, meta_a.feature_names, meta_b.feature_names,
                )
        by_name_a: dict[str, list[tuple[int, int]]] = defaultdict(list)
        by_name_b: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for name, lo, hi in regions_a:
            by_name_a[name].append((lo, hi))
        for name, lo, hi in regions_b:
            by_name_b[name].append((lo, hi))
        for name in sorted(set(by_name_a) | set(by_name_b)):
            left = by_name_a.get(name, [])
            right = by_name_b.get(name, [])
            structure = _structure_label(name)
            for index in range(max(len(left), len(right))):
                if index < len(left) and index < len(right):
                    la, ha = left[index]
                    lb, hb = right[index]
                    count += diff_region(
                        region_rows, param_rows, pair_id, structure,
                        da, la, ha, db, lb, hb,
                        meta_a.feature_names, meta_b.feature_names,
                    )
                elif index < len(left):
                    la, ha = left[index]
                    count += diff_region(
                        region_rows, param_rows, pair_id, structure,
                        da, la, ha, db, 0, 0,
                        meta_a.feature_names, meta_b.feature_names,
                    )
                else:
                    lb, hb = right[index]
                    count += diff_region(
                        region_rows, param_rows, pair_id, structure,
                        da, 0, 0, db, lb, hb,
                        meta_a.feature_names, meta_b.feature_names,
                    )
        return count


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def _write_row(writer: csv.writer, row: list) -> None:
    writer.writerow([_clean_field(value) for value in row])


def _clean_field(value) -> str:
    text = str(value)
    text = text.replace("\r", " ").replace("\n", " ")
    return text.strip()


def run(
    corpus_root: Path,
    out_dir: Path,
    manifest: Path,
    limit: int | None = None,
) -> dict:
    rows = load_dev_rows(manifest)
    groups = build_groups(rows)
    pairs = build_pairs(groups)
    if limit is not None:
        pairs = pairs[:limit]
    out_dir.mkdir(parents=True, exist_ok=True)
    metas: dict[str, FileMeta] = {}
    stats = Counter()
    with (
        (out_dir / PAIRS_CSV).open("w", newline="", encoding="utf-8") as pairs_fh,
        (out_dir / REGIONS_CSV).open("w", newline="", encoding="utf-8") as regions_fh,
        (out_dir / PARAMS_CSV).open("w", newline="", encoding="utf-8") as params_fh,
    ):
        pairs_writer = csv.writer(pairs_fh)
        regions_writer = csv.writer(regions_fh)
        params_writer = csv.writer(params_fh)
        pairs_writer.writerow(PAIRS_HEADER)
        regions_writer.writerow(REGIONS_HEADER)
        params_writer.writerow(PARAMS_HEADER)
        for index, (_key, row_a, row_b) in enumerate(pairs, 1):
            pair_id = f"vp-{index:04d}"
            for row in (row_a, row_b):
                if row["sha256"] not in metas:
                    metas[row["sha256"]] = load_meta(row, corpus_root)
            meta_a = metas[row_a["sha256"]]
            meta_b = metas[row_b["sha256"]]
            same_repo = row_a["repo"] == row_b["repo"]
            sim = similarity(meta_a, meta_b, same_repo)
            identical = False
            if (
                meta_a.size == meta_b.size
                and meta_a.container_names == meta_b.container_names
                and meta_a.feature_type_set == meta_b.feature_type_set
            ):
                identical = same_bytes_after_header(
                    corpus_root / row_a["local_path"],
                    corpus_root / row_b["local_path"],
                )
            pair_class, rule = classify_pair(
                meta_a, meta_b, sim, same_repo, identical
            )
            stats[pair_class] += 1
            region_rows: list[list] = []
            param_rows: list[list] = []
            if pair_class == "same-design-revision":
                count = diff_pair(
                    pair_id,
                    corpus_root / row_a["local_path"],
                    corpus_root / row_b["local_path"],
                    meta_a,
                    meta_b,
                    region_rows,
                    param_rows,
                )
            else:
                count = 0
            _write_row(
                pairs_writer,
                [
                    pair_id,
                    pair_class,
                    rule,
                    row_a["repo"],
                    row_b["repo"],
                    row_a["sha256"],
                    row_b["sha256"],
                    row_a["size_bytes"],
                    row_b["size_bytes"],
                    sim["similarity"],
                    sim["size_ratio"],
                    sim["container_jaccard"],
                    sim["feature_jaccard"],
                    meta_a.document_name or "",
                    meta_b.document_name or "",
                    count,
                ],
            )
            for row in region_rows:
                _write_row(regions_writer, row)
            for row in param_rows:
                _write_row(params_writer, row)
            stats["region_rows"] += len(region_rows)
            stats["param_rows"] += len(param_rows)
            print(
                f"{pair_id} {pair_class} regions={count} params={len(param_rows)}",
                file=sys.stderr,
            )
    stats["pairs"] = len(pairs)
    stats["groups"] = len(groups)
    return dict(stats)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="version_pair_census",
        description="Natural CATIA version-pair census over the dev corpus.",
    )
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument(
        "--limit", type=int, default=None, help="process only the first N pairs"
    )
    args = parser.parse_args(argv)
    stats = run(args.corpus_root, args.out_dir, args.manifest, args.limit)
    keys = (
        "pairs",
        "groups",
        "same-design-revision",
        "template-clone",
        "same-name-different-design",
        "identical-except-header",
        "region_rows",
        "param_rows",
    )
    print(" ".join(f"{key}={stats.get(key, 0)}" for key in keys), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
