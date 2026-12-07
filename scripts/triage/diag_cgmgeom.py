#!/usr/bin/env python3
"""CGMGeom exact-geometry triage (dyn-38): grammar, coverage, mesh oracle.

Question: the dyn-29 empty-mesh triage found ``CGMGeom`` on 103 of 104
parts that export no mesh.  Does the CGM (exact-model) container carry the
part's exact B-rep -- planes/cylinders/cones/spheres/tori/NURBS -- that the
mesh route never tessellates?  If it does, a derived exact B-rep source
would also bypass tessellation for exact STEP.

Population (never held-out v1/v2):

* ``curves-only`` -- the 25 rows of ``empty-mesh-parts.csv`` whose
  structural class is ``curves-only`` (``33 3X`` curve records, no
  surface and no tessellation record);
* ``control`` -- 5 parts that DO export a mesh (``n_triangles > 0`` in
  ``exact-step-wave3-forensics-by-part.csv``) and also carry a CGMGeom
  block.  The exported mesh is the oracle: any surface reconstructed from
  CGM bytes must have the mesh vertices on it.

What is measured per part, with the shipped decoders plus the CGM record
grammar documented in ``docs/evidence/2026-11-18-cgm-grid-probe.md``:

* the CGMGeom block region (``store.valid_blocks`` / ``probe_region``),
  its identity preamble (``cgm_nurbs.parse_identity``) and the object
  dictionary (``cgm_nurbs.scan_dictionary``);
* the two-family record walk (id-run u32 -> companion -> id-run u16,
  id-range guarded), byte coverage = framed / (region - preamble), and
  exact tiling = zero residue;
* numeric payload: guarded f64/f32 coordinate triples (the alias guards
  of the CGM grid probe), knot and weight signatures
  (``cgm_nurbs.nurbs_signatures``), version tags (``2-0``/``2X-0``),
  zlib magic positions and decompression trials;
* quadric parameter candidates: a unit direction triple with an origin
  triple before it and a scalar after it, read as plane / sphere /
  cylinder hypotheses; on controls each hypothesis is checked against the
  exported mesh (share of mesh vertices within tolerance).

Runtime JSONL stays under ``~/.local/state``; only the two derived CSVs
are committed.  CATIA binaries are never committed.

Usage::

    ulimit -Sv 6000000
    flock /tmp/catpart-corpus-run.lock .venv/bin/python \
        scripts/triage/diag_cgmgeom.py --run
    .venv/bin/python scripts/triage/diag_cgmgeom.py --build-csvs
    .venv/bin/python scripts/triage/diag_cgmgeom.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import mmap
import signal
import struct
import sys
import zlib
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from catpart.brep import cgm_nurbs  # noqa: E402
from catpart.geometry import export, store  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.version import detect_version  # noqa: E402

CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
TR_ROOT = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/"
    "Submarine-Tr-1700-S42-Catia"
)
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
HELDOUT = ROOT / "manifests" / "heldout-v2-manifest.csv"
EMPTY_PARTS = ROOT / "docs" / "evidence" / "data" / "empty-mesh-parts.csv"
MESH_PARTS = ROOT / "docs" / "evidence" / "data" / "exact-step-wave3-forensics-by-part.csv"
PER_PART_CSV = ROOT / "docs" / "evidence" / "data" / "cgmgeom-per-part.csv"
GRAMMAR_CSV = ROOT / "docs" / "evidence" / "data" / "cgmgeom-grammar.csv"
DEFAULT_JSONL = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-38/scan.jsonl"
)

POP_CURVES = "curves-only"
POP_CONTROL = "control"
POPULATIONS = (POP_CURVES, POP_CONTROL)
CONTROL_COUNT = 5
CONTROL_PROBE_CAP = 60
SPLITS = ("dev", "tr1700")

#: BR5's object-id range law (shipped dictionary ids stay below 2**28).
BR5_MAX_ID = 1 << 28
COMPANION_MAX_FLAG = 4
COMPANION_MAX_IDS = 64

#: Coordinate-like band of the numeric scans (CGM grid probe).
TRIPLE_FLOOR = 1e-3
TRIPLE_CEIL = 1e6
#: Cap on quadric candidates kept per part (bounded work).
QUADRIC_CAP = 2000
#: Mesh vertices sampled for one oracle check, and the agreement bar.
ORACLE_SAMPLES = 500
ORACLE_AGREE = 0.9

PER_PART_COLUMNS = (
    "population",
    "part_id",
    "source",
    "rel_path",
    "detected_version",
    "file_size",
    "cgmgeom_regions",
    "cgmgeom_bytes",
    "identity_ok",
    "dict_idrun32",
    "dict_idrun16",
    "dict_idrefs",
    "dict_idrun32_bytes",
    "dict_idrun16_bytes",
    "dict_framed_bytes",
    "dict_marker1",
    "grid_records",
    "grid_companion",
    "grid_companion_bytes",
    "preamble_bytes",
    "grid_framed_bytes",
    "grid_residue_bytes",
    "grid_coverage",
    "exact_tiling",
    "dict_idrun32_markers",
    "dict_idrun16_markers",
    "grid_companion_flags",
    "f64_triples_raw",
    "f64_triples_guarded",
    "f32_triples_raw",
    "f32_triples_guarded",
    "knot_runs",
    "weight_runs",
    "version_tags",
    "zlib_magic_positions",
    "zlib_streams",
    "quadric_candidates",
    "quadric_capped",
    "quadric_agreed",
    "mesh_triangles",
    "mesh_vertices",
    "mesh_face_groups",
    "cgm_faces_decoded",
    "controls_agreement",
    "decodability",
)

GRAMMAR_COLUMNS = (
    "record_kind",
    "tag",
    "length_law",
    "fields",
    "records",
    "parts",
    "bytes",
    "status",
    "detail",
)

DECODABILITY_VALUES = (
    "no-cgm-region",
    "identity-only",
    "dictionary-only",
    "numeric-no-surface",
    "geometry-signature",
)
AGREEMENT_VALUES = ("no-oracle", "not-testable", "disagreed", "agreed")


# ---------------------------------------------------------------------------
# The two-family CGM record grammar (docs/evidence/2026-11-18-cgm-grid-probe.md)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Record:
    """One framed CGM record.  ``end`` is exclusive."""

    family: str
    start: int
    end: int
    marker: int
    x: int
    flag: int
    count: int
    ids: tuple[int, ...]

    @property
    def type_word(self) -> int:
        return self.ids[-1] if self.ids else 0


@dataclass(frozen=True)
class Tiling:
    region_lo: int
    region_hi: int
    grid_lo: int | None
    records: tuple[Record, ...]
    residue_lo: int | None

    @property
    def preamble(self) -> int:
        return 0 if self.grid_lo is None else self.grid_lo - self.region_lo

    @property
    def framed(self) -> int:
        return sum(r.end - r.start for r in self.records)

    @property
    def residue(self) -> int:
        if self.grid_lo is None:
            return self.region_hi - self.region_lo
        return self.region_hi - (self.grid_lo + self.framed)

    @property
    def exact(self) -> bool:
        return self.grid_lo is not None and self.residue == 0

    @property
    def coverage(self) -> float:
        body = self.region_hi - self.region_lo - self.preamble
        return 0.0 if body <= 0 else self.framed / body


def _u16(data, off: int) -> int:
    return struct.unpack_from("<H", data, off)[0]


def _u32(data, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def is_marker(data, off: int, hi: int) -> bool:
    """``k 00 04 00`` for k in 0..15 (the observed marker alphabet)."""
    return (
        off + 4 <= hi
        and data[off] < 16
        and data[off + 1] == 0
        and data[off + 2] == 4
        and data[off + 3] == 0
    )


def parse_idrun(data, pos: int, hi: int, width: int, id_max: int | None = None):
    """Object id-run record with a u32 or u16 count field."""
    if not is_marker(data, pos, hi):
        return None
    if width == 32:
        count, ids_at = _u32(data, pos + 9), pos + 13
    else:
        count, ids_at = _u16(data, pos + 9), pos + 11
    if not 0 < count < 200_000 or ids_at + 4 * count + 2 > hi:
        return None
    if bytes(data[ids_at + 4 * count : ids_at + 4 * count + 2]) != b"\x00\x00":
        return None
    ids = struct.unpack_from(f"<{count}I", data, ids_at)
    if id_max is not None and ids and max(ids) >= id_max:
        return None
    return Record(
        family=f"idrun{width}",
        start=pos,
        end=ids_at + 4 * count + 2,
        marker=data[pos],
        x=_u32(data, pos + 4),
        flag=data[pos + 8],
        count=count,
        ids=ids,
    )


def parse_companion(data, pos: int, hi: int):
    """The 31 + 4*flag byte companion record (6-byte opaque trailer)."""
    if pos + 31 > hi or bytes(data[pos : pos + 4]) != b"\x01\x00\x04\x00":
        return None
    if data[pos + 9] != 0:
        return None
    flag = data[pos + 8]
    if flag > COMPANION_MAX_FLAG:
        return None
    end = pos + 31 + 4 * flag
    if end > hi:
        return None
    count_at = pos + 10 + 4 * (flag + 1)
    count = _u16(data, count_at)
    if not 1 <= count <= COMPANION_MAX_IDS:
        return None
    ids_at = count_at + 2
    if ids_at + 4 * count + 1 + 6 != end:
        return None
    if data[ids_at + 4 * count] != 0:
        return None
    ids = struct.unpack_from(f"<{count}I", data, ids_at)
    return Record(
        family="companion",
        start=pos,
        end=end,
        marker=1,
        x=_u32(data, pos + 4),
        flag=flag,
        count=count,
        ids=ids,
    )


def parse_record(data, pos: int, hi: int, id_max: int | None = None):
    """One record in the fixed order u32 id-run -> companion -> u16 id-run."""
    return (
        parse_idrun(data, pos, hi, 32, id_max)
        or parse_companion(data, pos, hi)
        or parse_idrun(data, pos, hi, 16, id_max)
    )


def grid_start(data, lo: int, hi: int, id_max: int | None = None):
    """First offset where a record starts a runnable (two-record) grid."""
    for pos in range(lo, max(lo, hi - 4)):
        rec = parse_record(data, pos, hi, id_max)
        if rec is None:
            continue
        if rec.end >= hi or parse_record(data, rec.end, hi, id_max) is not None:
            return pos
    return None


def walk(data, lo: int, hi: int, id_max: int | None = None) -> Tiling:
    """Tile ``[lo, hi)`` with the two-family grammar."""
    start = grid_start(data, lo, hi, id_max)
    if start is None:
        return Tiling(lo, hi, None, (), lo)
    records: list[Record] = []
    pos = start
    while pos < hi:
        rec = parse_record(data, pos, hi, id_max)
        if rec is None:
            break
        records.append(rec)
        pos = rec.end
    return Tiling(lo, hi, start, tuple(records), None if pos >= hi else pos)


# ---------------------------------------------------------------------------
# Numeric payload scans
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NumericScan:
    f64_raw: int
    f64_guarded: int
    f32_raw: int
    f32_guarded: int
    knot_runs: int
    weight_runs: int


def _pow2_chain(a: float, b: float, eps: float = 1e-3) -> bool:
    if a == 0.0 or b == 0.0:
        return False
    ratio = abs(b / a)
    if ratio <= 0.0:
        return False
    log = math.log2(ratio)
    return abs(log - round(log)) < eps


def _fixed_point_ramp(triple: tuple[float, float, float]) -> bool:
    d1 = triple[1] - triple[0]
    d2 = triple[2] - triple[1]
    if d1 == 0.0 or abs(d1 - d2) > 1e-12 * max(1.0, abs(d1)):
        return False
    log = math.log2(abs(d1))
    return abs(log - round(log)) < 1e-9


def _ascii_word(data, off: int, size: int) -> bool:
    return all(32 <= b < 127 for b in bytes(data[off : off + size]))


def _triple_alias(data, off: int, triple, size: int) -> str | None:
    if len(set(triple)) < 2:
        return "const"
    if _ascii_word(data, off, 3 * size):
        return "ascii"
    if _pow2_chain(triple[0], triple[1]) and _pow2_chain(triple[1], triple[2]):
        return "pow2"
    if _fixed_point_ramp(triple):
        return "ramp"
    return None


def _triple_scan(data, lo: int, hi: int, fmt: str, width: int):
    raw = guarded = 0
    for phase in range(width):
        start = lo + ((phase - lo) % width)
        n = (hi - start) // width
        run: list[float] = []
        for i in range(n):
            off = start + i * width
            value = struct.unpack_from(fmt, data, off)[0]
            if math.isfinite(value) and TRIPLE_FLOOR <= abs(value) <= TRIPLE_CEIL:
                run.append(value)
                if len(run) >= 3:
                    raw += 1
                    if _triple_alias(data, off - 2 * width, (run[-3], run[-2], run[-1]), width) is None:
                        guarded += 1
            else:
                run = []
    return raw, guarded


def numeric_scan(data, lo: int, hi: int) -> NumericScan:
    f64_raw, f64_guarded = _triple_scan(data, lo, hi, "<d", 8)
    f32_raw, f32_guarded = _triple_scan(data, lo, hi, "<f", 4)
    signatures = cgm_nurbs.nurbs_signatures(data, lo, hi)
    return NumericScan(
        f64_raw=f64_raw,
        f64_guarded=f64_guarded,
        f32_raw=f32_raw,
        f32_guarded=f32_guarded,
        knot_runs=len(signatures.knot_runs),
        weight_runs=len(signatures.weight_runs),
    )


def merge_numeric(parts: list[NumericScan]) -> NumericScan:
    return NumericScan(
        f64_raw=sum(p.f64_raw for p in parts),
        f64_guarded=sum(p.f64_guarded for p in parts),
        f32_raw=sum(p.f32_raw for p in parts),
        f32_guarded=sum(p.f32_guarded for p in parts),
        knot_runs=sum(p.knot_runs for p in parts),
        weight_runs=sum(p.weight_runs for p in parts),
    )


#: B4's observed version-tag family: a short version word followed by the
#: ASCII ``2-0`` / ``2X-0`` (GE-V7, content-dependent, a candidate only).
VERSION_TAGS = (b"2-0", b"2X-0")


def count_version_tags(data, lo: int, hi: int) -> int:
    span = bytes(data[lo:hi])
    return sum(span.count(tag) for tag in VERSION_TAGS)


#: zlib CMF/FLG pairs with a 32 KiB window (the shipped CGM NURBS note's set).
ZLIB_MAGICS = (b"\x78\x01", b"\x78\x9c", b"\x78\xda", b"\x78\x5e")


def zlib_probe(data, lo: int, hi: int) -> tuple[int, int]:
    """(magic positions, positions where a non-empty stream decompresses)."""
    positions = streams = 0
    for magic in ZLIB_MAGICS:
        pos = data.find(magic, lo, hi)
        while pos >= 0:
            positions += 1
            try:
                decomp = zlib.decompressobj()
                out = decomp.decompress(bytes(data[pos : min(pos + 8192, hi)]), 65536)
                if out:
                    streams += 1
            except zlib.error:
                pass
            pos = data.find(magic, pos + 1, hi)
    return positions, streams


@dataclass(frozen=True)
class QuadricCandidate:
    """A unit direction triple with an origin before it and a scalar after."""

    width: int
    offset: int
    origin: tuple[float, float, float]
    direction: tuple[float, float, float]
    scalar: float


def _unit_direction(values) -> bool:
    norm = math.sqrt(sum(v * v for v in values))
    return abs(norm - 1.0) <= 1e-6


def quadric_scan(
    data, lo: int, hi: int, cap: int = QUADRIC_CAP
) -> tuple[list[QuadricCandidate], bool]:
    """Scan for ``origin[3] direction[3] scalar`` f64/f32 windows.

    ``direction`` must be a unit vector; ``origin`` and ``scalar`` must be
    finite and in the coordinate band.  This is a structural candidate, not
    a decoded record: the oracle check (mesh vertices on the hypothesised
    plane/sphere/cylinder) is what decides whether it is geometry.
    """
    out: list[QuadricCandidate] = []
    for width, fmt in ((8, "<d"), (4, "<f")):
        for phase in range(width):
            start = lo + ((phase - lo) % width)
            n = (hi - start) // width
            window: deque[float] = deque(maxlen=7)
            for i in range(n):
                off = start + i * width
                value = struct.unpack_from(fmt, data, off)[0]
                window.append(value)
                if len(window) < 7:
                    continue
                if not all(math.isfinite(v) and abs(v) <= TRIPLE_CEIL for v in window):
                    continue
                direction = (window[3], window[4], window[5])
                if not _unit_direction(direction):
                    continue
                scalar = window[6]
                if not 0.0 < scalar <= TRIPLE_CEIL:
                    continue
                if len(out) >= cap:
                    return out, True
                out.append(
                    QuadricCandidate(
                        width=width,
                        offset=off,
                        origin=(window[0], window[1], window[2]),
                        direction=direction,
                        scalar=scalar,
                    )
                )
    return out, False


class MeshOracle:
    """The exported mesh as a point set, plus its face-group count."""

    def __init__(self, vertices, face_groups: int):
        self.vertices = [tuple(v) for v in vertices]
        self.face_groups = face_groups
        step = max(1, len(self.vertices) // ORACLE_SAMPLES)
        self.sample = self.vertices[::step][:ORACLE_SAMPLES]
        if self.vertices:
            xs = [v[0] for v in self.vertices]
            ys = [v[1] for v in self.vertices]
            zs = [v[2] for v in self.vertices]
            self.diagonal = math.dist(
                (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
            )
        else:
            self.diagonal = 0.0
        self.tol = max(1e-6, 1e-3 * self.diagonal)

    def _agree(self, distance) -> bool:
        if not self.sample:
            return False
        inside = sum(1 for point in self.sample if distance(point) <= self.tol)
        return inside / len(self.sample) >= ORACLE_AGREE

    def agrees(self, candidate: QuadricCandidate) -> bool:
        ox, oy, oz = candidate.origin
        nx, ny, nz = candidate.direction
        radius = candidate.scalar

        def plane(point) -> float:
            return abs(
                (point[0] - ox) * nx + (point[1] - oy) * ny + (point[2] - oz) * nz
            )

        def sphere(point) -> float:
            return abs(math.dist(point, candidate.origin) - radius)

        def cylinder(point) -> float:
            dx, dy, dz = point[0] - ox, point[1] - oy, point[2] - oz
            along = dx * nx + dy * ny + dz * nz
            radial = math.sqrt(
                max(0.0, dx * dx + dy * dy + dz * dz - along * along)
            )
            return abs(radial - radius)

        return any(
            self._agree(check) for check in (plane, sphere, cylinder)
        )


# ---------------------------------------------------------------------------
# Part scan
# ---------------------------------------------------------------------------


def _resolve_path(rel_path: str, source: str, corpus_root: Path, tr_root: Path) -> Path:
    if source == "tr1700":
        return tr_root / rel_path.split("/", 1)[1]
    return corpus_root / rel_path


def _heldout_ids() -> set[str]:
    if not HELDOUT.exists():
        return set()
    with HELDOUT.open(newline="", encoding="utf-8") as handle:
        return {row["sha256"] for row in csv.DictReader(handle)}


def _guard(part_id: str, rel_path: str, heldout: set[str]) -> None:
    if part_id in heldout or "heldout" in rel_path.lower() or "held-out" in rel_path.lower():
        raise SystemExit(f"refusing held-out part: {part_id} {rel_path}")


def _manifest() -> dict[str, dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return {row["sha256"]: row for row in csv.DictReader(handle)}


def _curves_only_rows(corpus_root: Path, tr_root: Path) -> list[dict[str, str]]:
    with EMPTY_PARTS.open(newline="", encoding="utf-8") as handle:
        rows = [
            row
            for row in csv.DictReader(handle)
            if row["structural_class"] == POP_CURVES
        ]
    for row in rows:
        row["population"] = POP_CURVES
        row["_path"] = _resolve_path(row["rel_path"], row["source"], corpus_root, tr_root)
    return rows


def _control_rows(
    corpus_root: Path,
    tr_root: Path,
    manifest: dict[str, dict[str, str]],
    heldout: set[str],
) -> list[dict[str, str]]:
    """5 mesh-exporting parts that also carry a CGMGeom block.

    Deterministic: wave-3 forensic parts with ``n_triangles > 0`` in
    sha256 order, keeping the first five that still export a non-empty mesh
    and carry a CGMGeom region (up to ``CONTROL_PROBE_CAP`` opens).
    """
    with MESH_PARTS.open(newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if int(row["n_triangles"] or 0) > 0]
    rows.sort(key=lambda row: row["sha256"])
    controls: list[dict[str, str]] = []
    probed = 0
    for row in rows:
        if len(controls) >= CONTROL_COUNT or probed >= CONTROL_PROBE_CAP:
            break
        sha = row["sha256"]
        manifest_row = manifest.get(sha)
        if manifest_row is None or sha in heldout:
            continue
        path = corpus_root / manifest_row["local_path"]
        if not path.is_file():
            continue
        probed += 1
        try:
            with open(path, "rb") as handle, mmap.mmap(
                handle.fileno(), 0, access=mmap.ACCESS_READ
            ) as data:
                regions = _cgm_regions(data)
                if not regions:
                    continue
                _summary, _verts, triangles, _groups = export.export_mesh_with_faces(data)
                if not triangles:
                    continue
        except (ExportError, OSError, ValueError):
            continue
        controls.append(
            {
                "population": POP_CONTROL,
                "part_id": sha,
                "source": "dev",
                "rel_path": manifest_row["local_path"],
                "detected_version": manifest_row["detected_version"],
                "_path": path,
            }
        )
    return controls


def _cgm_regions(data) -> list[tuple[int, int]]:
    """``(block_start, region_end)`` for every CGMGeom storage block."""
    blocks = store.valid_blocks(data)
    d8_outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    return [
        (block, store.probe_region(data, block, blocks, d8_outer))
        for block, name in blocks
        if name == cgm_nurbs.CGM_BLOCK_NAME
    ]


def _histogram(values: list[int]) -> str:
    counts = Counter(values)
    return ";".join(f"{key}:{counts[key]}" for key in sorted(counts))


def _parse_histogram(text: str) -> Counter:
    out: Counter = Counter()
    for item in text.split(";"):
        if not item:
            continue
        key, value = item.split(":")
        out[int(key)] += int(value)
    return out


def scan_part(row: dict[str, str], *, want_oracle: bool) -> dict:
    """Measure one part; return a flat row keyed by ``PER_PART_COLUMNS``."""
    path = Path(row["_path"])
    record: dict = {
        "population": row["population"],
        "part_id": row["part_id"],
        "source": row["source"],
        "rel_path": row["rel_path"],
        "detected_version": row.get("detected_version", ""),
        "file_size": path.stat().st_size,
    }
    with open(path, "rb") as handle, mmap.mmap(
        handle.fileno(), 0, access=mmap.ACCESS_READ
    ) as data:
        record["detected_version"] = record["detected_version"] or detect_version(data)
        regions = _cgm_regions(data)
        record["cgmgeom_regions"] = len(regions)
        tilings: list[Tiling] = []
        scans: list[NumericScan] = []
        grid_runs: list[Record] = []
        dict_runs: list[cgm_nurbs.IdRun] = []
        identity_ok = 0
        preamble = dict_marker1 = dict_refs = 0
        dict32_bytes = dict16_bytes = 0
        version_tags = zlib_positions = zlib_streams = 0
        candidates: list[QuadricCandidate] = []
        capped = False
        for block, region_end in regions:
            identity = cgm_nurbs.parse_identity(data, block, region_end)
            identity_ok += int(identity.ok())
            dictionary = cgm_nurbs.scan_dictionary(data, block, region_end)
            dict_runs.extend(dictionary.runs)
            dict_marker1 += dictionary.marker1_records
            dict_refs += dictionary.id_refs
            tiling = walk(data, block, region_end, id_max=BR5_MAX_ID)
            tilings.append(tiling)
            preamble += tiling.preamble
            grid_runs.extend(tiling.records)
            scans.append(numeric_scan(data, block, region_end))
            version_tags += count_version_tags(data, block, region_end)
            positions, streams = zlib_probe(data, block, region_end)
            zlib_positions += positions
            zlib_streams += streams
            found, hit_cap = quadric_scan(data, block, region_end)
            candidates.extend(found)
            capped = capped or hit_cap
        for run in dict_runs:
            if run.width == 32:
                dict32_bytes += run.end - run.start
            else:
                dict16_bytes += run.end - run.start
        companion_bytes = sum(
            run.end - run.start for run in grid_runs if run.family == "companion"
        )
        scan = merge_numeric(scans)
        grid_framed = sum(t.framed for t in tilings)
        residue = sum(t.residue for t in tilings)
        cgm_bytes = sum(end - block for block, end in regions)
        record.update(
            {
                "cgmgeom_bytes": cgm_bytes,
                "identity_ok": int(identity_ok == len(regions) and bool(regions)),
                "dict_idrun32": sum(1 for run in dict_runs if run.width == 32),
                "dict_idrun16": sum(1 for run in dict_runs if run.width == 16),
                "dict_idrefs": dict_refs,
                "dict_idrun32_bytes": dict32_bytes,
                "dict_idrun16_bytes": dict16_bytes,
                "dict_framed_bytes": dict32_bytes + dict16_bytes,
                "dict_marker1": dict_marker1,
                "grid_records": len(grid_runs),
                "grid_companion": sum(
                    1 for run in grid_runs if run.family == "companion"
                ),
                "grid_companion_bytes": companion_bytes,
                "preamble_bytes": preamble,
                "grid_framed_bytes": grid_framed,
                "grid_residue_bytes": residue,
                "grid_coverage": _rate(grid_framed, cgm_bytes - preamble),
                "exact_tiling": int(bool(regions) and residue == 0 and grid_runs),
                "dict_idrun32_markers": _histogram(
                    [run.marker for run in dict_runs if run.width == 32]
                ),
                "dict_idrun16_markers": _histogram(
                    [run.marker for run in dict_runs if run.width == 16]
                ),
                "grid_companion_flags": _histogram(
                    [run.flag for run in grid_runs if run.family == "companion"]
                ),
                "f64_triples_raw": scan.f64_raw,
                "f64_triples_guarded": scan.f64_guarded,
                "f32_triples_raw": scan.f32_raw,
                "f32_triples_guarded": scan.f32_guarded,
                "knot_runs": scan.knot_runs,
                "weight_runs": scan.weight_runs,
                "version_tags": version_tags,
                "zlib_magic_positions": zlib_positions,
                "zlib_streams": zlib_streams,
                "quadric_candidates": len(candidates),
                "quadric_capped": int(capped),
            }
        )
        if want_oracle:
            summary, vertices, triangles, groups = export.export_mesh_with_faces(data)
            oracle = MeshOracle(vertices, len(groups))
            agreed = sum(1 for cand in candidates[:200] if oracle.agrees(cand))
            record.update(
                {
                    "quadric_agreed": agreed,
                    "mesh_triangles": len(triangles),
                    "mesh_vertices": len(vertices),
                    "mesh_face_groups": oracle.face_groups,
                    "controls_agreement": (
                        "agreed"
                        if agreed
                        else "disagreed"
                        if candidates
                        else "not-testable"
                    ),
                }
            )
        else:
            record.update(
                {
                    "quadric_agreed": 0,
                    "mesh_triangles": 0,
                    "mesh_vertices": 0,
                    "mesh_face_groups": 0,
                    "controls_agreement": "no-oracle",
                }
            )
    record["cgm_faces_decoded"] = 0
    record["decodability"] = classify(record)
    return record


def _rate(num: int, den: int) -> str:
    return "" if den <= 0 else f"{num / den:.4f}"


def classify(record: dict) -> str:
    """Best-supported reading of one part's CGM region."""
    if not record.get("cgmgeom_regions"):
        return "no-cgm-region"
    if record.get("knot_runs", 0) or record.get("quadric_agreed", 0):
        return "geometry-signature"
    if record.get("f64_triples_guarded", 0):
        return "numeric-no-surface"
    if (
        record.get("dict_idrun32", 0)
        or record.get("dict_idrun16", 0)
        or record.get("grid_records", 0)
    ):
        return "dictionary-only"
    return "identity-only"


# ---------------------------------------------------------------------------
# Run / build
# ---------------------------------------------------------------------------


class _PartTimeout(Exception):
    """One part exceeded the per-part wall clock."""


def _timeout_handler(signum, frame):
    raise _PartTimeout("part timeout")


def run(
    *,
    corpus_root: Path,
    tr_root: Path,
    out_jsonl: Path,
    resume: bool = False,
    limit: int = 0,
    part_timeout: int = 300,
) -> int:
    manifest = _manifest()
    heldout = _heldout_ids()
    rows = _curves_only_rows(corpus_root, tr_root) + _control_rows(
        corpus_root, tr_root, manifest, heldout
    )
    for row in rows:
        _guard(row["part_id"], row["rel_path"], heldout)
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    done: set[str] = set()
    if resume and out_jsonl.exists():
        for line in out_jsonl.read_text(encoding="utf-8").splitlines():
            done.add(json.loads(line)["part_id"])
    pending = [row for row in rows if row["part_id"] not in done]
    recorded = len(rows) - len(pending)
    if limit:
        pending = pending[:limit]
    print(
        f"cgmgeom: {len(rows)} parts, {recorded} recorded, {len(pending)} pending",
        file=sys.stderr,
    )
    with out_jsonl.open("a", encoding="utf-8") as sink:
        for index, row in enumerate(pending, start=1):
            armed = bool(part_timeout) and hasattr(signal, "SIGALRM")
            previous = None
            if armed:
                previous = signal.signal(signal.SIGALRM, _timeout_handler)
                signal.alarm(int(part_timeout))
            try:
                record = scan_part(row, want_oracle=row["population"] == POP_CONTROL)
            except Exception as exc:  # noqa: BLE001 - a defect is a row
                record = {
                    "population": row["population"],
                    "part_id": row["part_id"],
                    "source": row["source"],
                    "rel_path": row["rel_path"],
                    "scan_error": f"{type(exc).__name__}: {exc}",
                }
            finally:
                if armed:
                    signal.alarm(0)
                    signal.signal(signal.SIGALRM, previous)
            sink.write(json.dumps(record, sort_keys=True) + "\n")
            sink.flush()
            if index % 25 == 0:
                print(f"cgmgeom: {index}/{len(pending)}", file=sys.stderr)
    return 0


def _grammar_rows(records: list[dict]) -> list[dict]:
    """Aggregate the record grammar from the per-part rows."""
    rows: list[dict] = []

    def family(
        kind: str,
        tag: str,
        law: str,
        fields: str,
        count_key: str,
        bytes_key: str,
        hist_key: str,
        status: str,
    ) -> None:
        total = sum(int(r[count_key]) for r in records)
        hist: Counter = Counter()
        for r in records:
            hist.update(_parse_histogram(r[hist_key]))
        detail = ";".join(f"{key}:{hist[key]}" for key in sorted(hist)) or "none"
        rows.append(
            {
                "record_kind": kind,
                "tag": tag,
                "length_law": law,
                "fields": fields,
                "records": total,
                "parts": sum(1 for r in records if int(r[count_key])),
                "bytes": sum(int(r[bytes_key]) for r in records),
                "status": status,
                "detail": detail,
            }
        )

    family(
        "idrun32",
        "k=0x0-0xf",
        "13 + 4*count + 2",
        "marker u32; x u32; flag u8; count u32; ids u32[]; terminator u16=0",
        "dict_idrun32",
        "dict_idrun32_bytes",
        "dict_idrun32_markers",
        "dictionary-framed",
    )
    family(
        "idrun16",
        "k=0x0-0xf",
        "11 + 4*count + 2",
        "marker u32; x u32; flag u8; count u16; ids u32[]; terminator u16=0",
        "dict_idrun16",
        "dict_idrun16_bytes",
        "dict_idrun16_markers",
        "dictionary-framed",
    )
    family(
        "companion",
        "flag=0..4",
        "31 + 4*flag",
        "marker u32=1; x u32; flag u8; 00; (flag+1) u32; count u16; ids u32[]; 00; trailer 6B",
        "grid_companion",
        "grid_companion_bytes",
        "grid_companion_flags",
        "grid-framed-not-decoded",
    )
    marker1 = sum(int(r["dict_marker1"]) for r in records)
    rows.append(
        {
            "record_kind": "marker1-unparsed",
            "tag": "0x01",
            "length_law": "unknown",
            "fields": "marker u32 + opaque",
            "records": marker1,
            "parts": sum(1 for r in records if int(r["dict_marker1"])),
            "bytes": "",
            "status": "counted-not-decoded",
            "detail": "k=1 markers whose id-list parse failed",
        }
    )
    tags = sum(int(r["version_tags"]) for r in records)
    rows.append(
        {
            "record_kind": "version-tag",
            "tag": "2-0 / 2X-0",
            "length_law": "variable",
            "fields": "version word + ASCII tag",
            "records": tags,
            "parts": sum(1 for r in records if int(r["version_tags"])),
            "bytes": "",
            "status": "candidate",
            "detail": "B4 GE-V7 content-dependent tag family",
        }
    )
    residue = sum(int(r["grid_residue_bytes"]) for r in records)
    rows.append(
        {
            "record_kind": "residue",
            "tag": "none",
            "length_law": "unknown",
            "fields": "unframed bytes after the first refusal",
            "records": "",
            "parts": sum(1 for r in records if int(r["grid_residue_bytes"])),
            "bytes": residue,
            "status": "unframed",
            "detail": "no in-record length discriminator (CGM grid probe section 6)",
        }
    )
    return rows


def build_csvs(
    out_jsonl: Path,
    *,
    per_part_csv: Path = PER_PART_CSV,
    grammar_csv: Path = GRAMMAR_CSV,
) -> dict[str, int]:
    records = [
        json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines()
    ]
    if any("scan_error" in item for item in records):
        raise SystemExit("scan_error rows present; fix or rerun before building CSVs")
    records.sort(key=lambda item: (POPULATIONS.index(item["population"]), item["part_id"]))
    _write_csv(per_part_csv, PER_PART_COLUMNS, records)
    grammar = _grammar_rows(records)
    _write_csv(grammar_csv, GRAMMAR_COLUMNS, grammar)
    return {"parts": len(records), "grammar": len(grammar)}


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row[key] for key in columns})


# ---------------------------------------------------------------------------
# Selftest (corpus-free)
# ---------------------------------------------------------------------------


def _idrun_bytes(ids: tuple[int, ...], width: int, marker: int = 2) -> bytes:
    out = bytes([marker, 0, 4, 0]) + struct.pack("<I", 9) + b"\x00"
    if width == 32:
        out += struct.pack("<I", len(ids))
    else:
        out += struct.pack("<H", len(ids))
    out += struct.pack(f"<{len(ids)}I", *ids) + b"\x00\x00"
    return out


def _companion_bytes(ids: tuple[int, ...], flag: int = 0) -> bytes:
    out = b"\x01\x00\x04\x00" + struct.pack("<I", 3) + bytes([flag, 0])
    out += struct.pack(f"<{flag + 1}I", *([7] * (flag + 1)))
    out += struct.pack("<H", len(ids)) + struct.pack(f"<{len(ids)}I", *ids)
    out += b"\x00" + b"\x18\x05\x51\x3e\x78\xaa"
    assert len(out) == 31 + 4 * flag
    return out


def _selftest() -> None:
    # Grammar: a synthetic region of known records tiles exactly.
    region = (
        b"FINJPL  "
        + _idrun_bytes((3, 4, 5, 6, 7), 32)
        + _companion_bytes((8, 56), 0)
        + _idrun_bytes((9, 10, 11), 16, marker=1)
        + _companion_bytes((20, 64), 2)
    )
    tiling = walk(region, 0, len(region), id_max=BR5_MAX_ID)
    assert tiling.exact, (tiling.residue, len(tiling.records))
    families = [rec.family for rec in tiling.records]
    assert families == ["idrun32", "companion", "idrun16", "companion"], families
    assert tiling.preamble == 8
    assert tiling.coverage == 1.0

    # The id-range guard refuses a shifted count that swallows payload.
    swallow = b"\x02\x00\x04\x00" + struct.pack("<I", 1) + b"\x00"
    swallow += struct.pack("<I", 2) + struct.pack("<2I", 5, BR5_MAX_ID + 1) + b"\x00\x00"
    assert parse_idrun(swallow, 0, len(swallow), 32, None) is not None
    assert parse_idrun(swallow, 0, len(swallow), 32, BR5_MAX_ID) is None

    # Numeric scan: a knot vector is accepted, an integer alias is not.
    knots = struct.pack("<8d", 0.0, 0.0, 0.25, 0.5, 0.5, 0.75, 1.0, 1.0)
    assert cgm_nurbs.nurbs_signatures(knots, 0, len(knots)).knot_runs
    scan = numeric_scan(b"\x00" * 64, 0, 64)
    assert (scan.f64_raw, scan.f64_guarded, scan.knot_runs) == (0, 0, 0)

    # Quadric candidate: origin, unit direction, radius; sphere oracle agrees.
    frame = struct.pack("<7d", 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 5.0)
    candidates, capped = quadric_scan(frame, 0, len(frame))
    assert candidates and not capped
    sphere_points = []
    for i in range(100):
        theta = 2.0 * math.pi * i / 100
        phi = math.pi * (i % 37) / 37
        sphere_points.append(
            (
                5.0 * math.sin(phi) * math.cos(theta),
                5.0 * math.sin(phi) * math.sin(theta),
                5.0 * math.cos(phi),
            )
        )
    oracle = MeshOracle(sphere_points, face_groups=1)
    assert oracle.agrees(candidates[0])
    off_center = MeshOracle([(100.0, 100.0, 100.0)], face_groups=1)
    assert not off_center.agrees(candidates[0])

    # zlib: a real stream is found, random magic bytes are not.
    payload = zlib.compress(b"catpart " * 1000)
    buffer = b"\x00" * 16 + payload
    positions, streams = zlib_probe(buffer, 0, len(buffer))
    assert positions >= 1 and streams >= 1, (positions, streams)
    assert zlib_probe(b"\x78\x9c" + b"\xff" * 64, 0, 66) == (1, 0)

    # Version tags and the decodability classification.
    assert count_version_tags(b"\x03\x00\x00\x00" + b"2-0" + b"2X-0", 0, 11) == 2
    assert classify({"cgmgeom_regions": 0}) == "no-cgm-region"
    assert classify({"cgmgeom_regions": 1}) == "identity-only"
    assert classify({"cgmgeom_regions": 1, "dict_idrun32": 1}) == "dictionary-only"
    assert (
        classify({"cgmgeom_regions": 1, "f64_triples_guarded": 1})
        == "numeric-no-surface"
    )
    assert classify({"cgmgeom_regions": 1, "knot_runs": 1}) == "geometry-signature"
    print("selftest ok")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="scan parts into the runtime JSONL")
    mode.add_argument("--build-csvs", action="store_true", help="rebuild the committed CSVs")
    mode.add_argument("--selftest", action="store_true", help="run the built-in checks")
    parser.add_argument("--corpus-root", type=Path, default=CORPUS_ROOT)
    parser.add_argument("--tr-root", type=Path, default=TR_ROOT)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--part-timeout", type=int, default=300)
    args = parser.parse_args(argv)
    if args.selftest:
        _selftest()
        return 0
    if args.run:
        return run(
            corpus_root=args.corpus_root,
            tr_root=args.tr_root,
            out_jsonl=args.out_jsonl,
            resume=args.resume,
            limit=args.limit,
            part_timeout=args.part_timeout,
        )
    counts = build_csvs(args.out_jsonl)
    print(f"built: {counts['parts']} parts, {counts['grammar']} grammar rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
