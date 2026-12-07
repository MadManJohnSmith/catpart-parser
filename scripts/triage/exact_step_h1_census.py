#!/usr/bin/env python3
"""H1 census over the ``dev`` split: one facet record == one CATIA face?

Reads every ``split == "dev"`` part of ``manifests/corpus-manifest.csv``
(one part at a time, streaming) and, in a single pass per part:

1. decodes the mesh + face side channel with
   :func:`catpart.geometry.export.export_mesh_with_faces` (cp-02);
2. fits every :class:`FaceGroup` to a ``PLANE`` and then a
   ``CYLINDRICAL_SURFACE`` with cp-04's :func:`fit_plane_group` /
   :func:`fit_cylinder_group`, recording the marker family of the record
   that produced it (H1 audit by marker);
3. splits the soup into closed manifold components with
   :func:`catpart.brep.exact_solid.extract_closed_components` and
   classifies each part that carries at least one closed shell (the
   ceiling prediction), rescuing closed bodies inside open parts;
4. records raw byte-marker presence (``a5 03 34`` / ``e5 0d .. e7 00`` /
   ``33 37``) for the B-spline / circle follow-up tickets.

The same run cross-checks H1 against the CATIA STEP oracle: for every
``catia-step-oracle-join.csv`` row whose product resolves to CATPart
files under ``w9-sub``, our record ``FaceGroup`` count is compared with
the oracle's native ``n_faces``.

Runtime detail goes to a JSONL under ``~/.local/state`` (never
committed); the committed evidence is three CSVs under
``docs/evidence/data/``:

- ``exact-step-h1-by-marker.csv``
- ``exact-step-h1-ceiling.csv``
- ``exact-step-h1-tr1700-ratio.csv``

Detector honesty (what each detector does NOT discriminate) is stated in
``docs/evidence/2026-12-06-exact-step-h1-ceiling.md``.

``--selftest`` exercises marker classification, closed-component rescue
and a curved-group negative with a synthetic fixture; it needs neither
the corpus nor ``w9-sub``.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import math
import mmap
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.brep.exact_solid import extract_closed_components  # noqa: E402
from catpart.brep.surface_fit import fit_cylinder_group, fit_plane_group  # noqa: E402
from catpart.geometry import mesh  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
JOIN_CSV = ROOT / "docs" / "evidence" / "data" / "catia-step-oracle-join.csv"
DATA_DIR = ROOT / "docs" / "evidence" / "data"

DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_W9_DIR = Path.home() / ".local" / "state" / "catpart-parser" / "w9-sub"
DEFAULT_JSONL = (
    Path.home() / ".local" / "state" / "catpart-parser" / "exact-step" / "h1_dev_census.jsonl"
)

#: Marker-family buckets, in committed CSV order.  ``5-byte`` folds the
#: 5-byte 2-primitive extended-header markers; ``segmented`` is a face id
#: with no record metadata (a route with no per-face record).
MARKER_BUCKETS = (
    "0x4c",
    "0x4a",
    "0x49",
    "0x42",
    "0x47",
    "0x4f",
    "0x41",
    "0x44",
    "5-byte",
    "seebody_0x51",
    "seebody_0x50",
    "segmented",
    "otros",
)

#: The cylinder LM is O(points x iterations); a census group is capped to
#: this many unique points (deterministic triangle stride) so one huge
#: extended-header record cannot dominate the pass.  The plane fit and the
#: residual guard are unchanged; the cap only seeds/refines on a subset.
CYL_FIT_MAX_POINTS = 48

#: 5-byte 2-primitive extended-header markers (composite.py).
FIVE_BYTE_MARKERS = frozenset({"0x43", "0x45", "0x46", "0x4b", "0x4d", "0x4e"})

#: Markers named individually in the census.
NAMED_MARKERS = frozenset(
    {"0x4c", "0x4a", "0x49", "0x42", "0x47", "0x4f", "0x41", "0x44"}
)

BY_MARKER_HEADER = [
    "bucket", "parts", "groups", "triangles", "plane", "cylinder", "unfit",
    "plane_pct", "cylinder_pct", "unfit_pct", "stored_normal", "decoded",
    "stored_normal_pct", "decoded_pct",
]

CEILING_HEADER = [
    "row", "parts", "parts_with_closed_shell", "planar_only", "planar_cyl",
    "unfit_with_bspline_bytes", "unfit_other", "unfit_with_a5_03_34",
    "unfit_with_e5_e7", "unfit_with_33_37", "closed_shells",
]

RATIO_HEADER = [
    "step_file", "product_name", "catpart_files", "n_faces_oracle",
    "n_facegroups_record", "ratio", "within_10pct", "status",
]


# --------------------------------------------------------------------------
# Marker classification
# --------------------------------------------------------------------------


def marker_bucket(group) -> str:
    """Marker-family bucket of one ``FaceGroup``.

    ``segmented`` wins when the route carries no per-face record.  A
    ``0x51``/``0x50`` marker is the compact see-body face-GP route; the
    5-byte extended-header markers fold together; every other marker is
    its own hex label when individually named, else ``otros``.

    Does NOT discriminate: record geometry (a marker names the record
    family, not a face); ``segmented`` ids are per-island, not per-face.
    """
    if getattr(group, "provenance", None) == "segmented":
        return "segmented"
    marker = getattr(group, "source_marker", None)
    if marker is None:
        return "otros"
    label = str(marker).lower()
    if label in ("0x51", "0x50"):
        return f"seebody_{label}"
    if label in FIVE_BYTE_MARKERS:
        return "5-byte"
    if label in NAMED_MARKERS:
        return label
    return "otros"


# --------------------------------------------------------------------------
# Raw byte markers (presence only)
# --------------------------------------------------------------------------


def byte_markers(data) -> dict[str, bool]:
    """Presence of the ``a5 03 34`` / ``E5 0xe7`` / ``33 37`` byte markers.

    ``E5 0xe7`` is an ``e5 0d`` bulk record whose ``class:u16le`` is
    ``0x00e7`` (surface.E5_SURFACE_CLASS).  Presence only: this does NOT
    discriminate a validated, evaluable record from a chance byte run;
    it is a follow-up filter, never a face count.
    """
    a5 = data.find(b"\xa5\x034") >= 0
    e5 = False
    start = 0
    while True:
        pos = data.find(b"\xe5\x0d", start)
        if pos < 0:
            break
        if pos + 5 <= len(data) and data[pos + 3 : pos + 5] == b"\xe7\x00":
            e5 = True
            break
        start = pos + 1
    circle = data.find(b"\x33\x37") >= 0
    return {"a5_03_34": a5, "e5_e7": e5, "33_37": circle}


# --------------------------------------------------------------------------
# Per-group fitting
# --------------------------------------------------------------------------


def classify_group(vertices, group) -> tuple[str, str]:
    """``(kind, provenance)`` for one group: plane, cylinder or unfit.

    Plane wins over cylinder (the cylinder fit is the expensive LM pass
    and is only attempted when the plane fails).  ``provenance`` is the
    plane/cylinder surface provenance (``decoded``/``fitted``); ``none``
    for an unfit or empty group.

    Does NOT discriminate conic/sphere/torus/B-spline surfaces: those
    are exactly the ``unfit`` class this census hands to cp-05.
    """
    if not getattr(group, "triangles", ()):
        return "empty", "none"
    try:
        plane = fit_plane_group(vertices, group)
    except Exception:  # noqa: BLE001 - a fit failure is data, not a crash
        plane = None
    if plane is not None:
        return "plane", plane.provenance
    try:
        triangles = group.triangles
        max_triangles = max(8, CYL_FIT_MAX_POINTS // 3)
        if len(triangles) > max_triangles:
            step = math.ceil(len(triangles) / max_triangles)
            group = dataclasses.replace(group, triangles=triangles[::step])
        cylinder = fit_cylinder_group(vertices, group)
    except Exception:  # noqa: BLE001
        cylinder = None
    if cylinder is not None:
        return "cylinder", cylinder.provenance
    return "unfit", "none"


# --------------------------------------------------------------------------
# One part
# --------------------------------------------------------------------------


def _empty_marker_counts() -> dict:
    return {
        "groups": 0, "triangles": 0, "plane": 0, "cylinder": 0,
        "unfit": 0, "stored_normal": 0, "decoded": 0,
    }


def summarize_part(path: Path, relative: str) -> dict:
    """The full census record of one part (also the JSONL line)."""
    record: dict = {
        "path": relative,
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "status": "ok",
        "error": "",
        "triangles": 0,
        "vertices": 0,
        "closed": False,
        "manifold": False,
        "oriented": False,
        "groups": 0,
        "record_groups": 0,
        "markers": {},
        "bytes": {"a5_03_34": False, "e5_e7": False, "33_37": False},
        "closed_shells": 0,
        "excluded_components": 0,
        "rescued": False,
        "ceiling_class": "",
    }
    if not path.exists():
        record["status"] = "missing"
        record["error"] = "file-not-found"
        return record
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                record["bytes"] = byte_markers(data)
                summary, vertices, triangles, groups = export_mesh_with_faces(data)
            finally:
                data.close()
    except Exception as exc:  # noqa: BLE001 - classified failure is data
        record["status"] = "error"
        record["error"] = f"{type(exc).__name__}: {exc}"[:400]
        return record

    stats = mesh.mesh_stats(triangles)
    record.update(
        {
            "triangles": len(triangles),
            "vertices": len(vertices),
            "closed": stats.closed,
            "manifold": stats.manifold,
            "oriented": stats.oriented,
            "groups": len(groups),
            "record_groups": sum(1 for g in groups if g.provenance == "record"),
        }
    )
    if summary.get("warnings"):
        record["warnings"] = [w.get("class") for w in summary["warnings"]]

    markers = {bucket: _empty_marker_counts() for bucket in MARKER_BUCKETS}
    kinds: list[tuple[str, str]] = []
    for group in groups:
        bucket = marker_bucket(group)
        entry = markers[bucket]
        entry["groups"] += 1
        entry["triangles"] += len(group.triangles)
        if group.stored_normal is not None:
            entry["stored_normal"] += 1
        kind, provenance = classify_group(vertices, group)
        kinds.append((kind, provenance))
        if kind in ("plane", "cylinder", "unfit"):
            entry[kind] += 1
            if kind == "plane" and provenance == "decoded":
                entry["decoded"] += 1
    record["markers"] = markers

    if triangles:
        try:
            extraction = extract_closed_components(vertices, groups)
        except Exception as exc:  # noqa: BLE001
            extraction = None
            record["solid_error"] = f"{type(exc).__name__}: {exc}"[:300]
        if extraction is not None:
            record["closed_shells"] = extraction.closed_count
            record["excluded_components"] = len(extraction.excluded)
            record["rescued"] = bool(extraction.closed_count) and not stats.closed
            if extraction.closed_count:
                solid_groups: set[int] = set()
                for solid in extraction.solids:
                    for face in solid.outer.faces:
                        solid_groups.add(face.group)
                    for void in solid.voids:
                        for face in void.faces:
                            solid_groups.add(face.group)
                counts = {"plane": 0, "cylinder": 0, "unfit": 0}
                for index in solid_groups:
                    kind, _provenance = kinds[index]
                    if kind in counts:
                        counts[kind] += 1
                if counts["unfit"] == 0 and counts["cylinder"] == 0:
                    record["ceiling_class"] = "planar_only"
                elif counts["unfit"] == 0:
                    record["ceiling_class"] = "planar_cyl"
                elif record["bytes"]["a5_03_34"] or record["bytes"]["e5_e7"]:
                    record["ceiling_class"] = "unfit_with_bspline_bytes"
                else:
                    record["ceiling_class"] = "unfit_other"
                record["solid_group_fits"] = counts
    return record


# --------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------


def _pct(numerator: int, denominator: int) -> str:
    if not denominator:
        return "0.00"
    return f"{100.0 * numerator / denominator:.2f}"


def by_marker_rows(records: list[dict]) -> list[list[str]]:
    totals = {bucket: _empty_marker_counts() | {"parts": 0} for bucket in MARKER_BUCKETS}
    for record in records:
        if record["status"] != "ok":
            continue
        for bucket, entry in record["markers"].items():
            target = totals[bucket]
            if entry["groups"]:
                target["parts"] += 1
            for key, value in entry.items():
                target[key] += value
    rows: list[list[str]] = []
    grand = _empty_marker_counts() | {"parts": 0}
    for bucket in MARKER_BUCKETS:
        entry = totals[bucket]
        rows.append(
            [
                bucket,
                str(entry["parts"]),
                str(entry["groups"]),
                str(entry["triangles"]),
                str(entry["plane"]),
                str(entry["cylinder"]),
                str(entry["unfit"]),
                _pct(entry["plane"], entry["groups"]),
                _pct(entry["cylinder"], entry["groups"]),
                _pct(entry["unfit"], entry["groups"]),
                str(entry["stored_normal"]),
                str(entry["decoded"]),
                _pct(entry["stored_normal"], entry["groups"]),
                _pct(entry["decoded"], entry["stored_normal"]),
            ]
        )
        for key, value in entry.items():
            grand[key] += value
    rows.append(
        [
            "TOTAL",
            str(grand["parts"]),
            str(grand["groups"]),
            str(grand["triangles"]),
            str(grand["plane"]),
            str(grand["cylinder"]),
            str(grand["unfit"]),
            _pct(grand["plane"], grand["groups"]),
            _pct(grand["cylinder"], grand["groups"]),
            _pct(grand["unfit"], grand["groups"]),
            str(grand["stored_normal"]),
            str(grand["decoded"]),
            _pct(grand["stored_normal"], grand["groups"]),
            _pct(grand["decoded"], grand["stored_normal"]),
        ]
    )
    return rows


def ceiling_rows(records: list[dict]) -> list[list[str]]:
    scanned = len(records)
    errors = sum(1 for r in records if r["status"] != "ok")
    buckets = {
        "dev_closed": [r for r in records if r["status"] == "ok" and r["closed"] and r["closed_shells"]],
        "dev_open_rescued_components": [
            r for r in records if r["status"] == "ok" and not r["closed"] and r["closed_shells"]
        ],
    }
    buckets["dev_total"] = buckets["dev_closed"] + buckets["dev_open_rescued_components"]

    def ceiling_line(name: str, subset: list[dict]) -> list[str]:
        classes = {
            "planar_only": 0, "planar_cyl": 0,
            "unfit_with_bspline_bytes": 0, "unfit_other": 0,
        }
        a5 = e5 = c37 = 0
        shells = 0
        for record in subset:
            shells += record["closed_shells"]
            klass = record["ceiling_class"]
            if klass in classes:
                classes[klass] += 1
            if klass.startswith("unfit"):
                if record["bytes"]["a5_03_34"]:
                    a5 += 1
                if record["bytes"]["e5_e7"]:
                    e5 += 1
                if record["bytes"]["33_37"]:
                    c37 += 1
        return [
            name, str(len(subset)), str(len(subset)),
            str(classes["planar_only"]), str(classes["planar_cyl"]),
            str(classes["unfit_with_bspline_bytes"]), str(classes["unfit_other"]),
            str(a5), str(e5), str(c37), str(shells),
        ]

    rows = [
        ["dev_parts_scanned", str(scanned), "0", "0", "0", "0", "0", "0", "0", "0", "0"],
        ["dev_export_errors", str(errors), "0", "0", "0", "0", "0", "0", "0", "0", "0"],
        ceiling_line("dev_closed", buckets["dev_closed"]),
        ceiling_line("dev_open_rescued_components", buckets["dev_open_rescued_components"]),
        ceiling_line("dev_total", buckets["dev_total"]),
    ]
    return rows


def _catpart_index(w9_dir: Path) -> dict[str, list[Path]]:
    index: dict[str, list[Path]] = {}
    for path in sorted(w9_dir.rglob("*.CATPart")):
        index.setdefault(path.stem, []).append(path)
    return index


def _record_group_count(path: Path, cache: dict[str, int | None]) -> int | None:
    key = str(path)
    if key in cache:
        return cache[key]
    count: int | None = None
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                _summary, _vertices, _triangles, groups = export_mesh_with_faces(data)
                count = sum(1 for g in groups if g.provenance == "record")
            finally:
                data.close()
    except Exception:  # noqa: BLE001 - a failed decode is a row status
        count = None
    cache[key] = count
    return count


def ratio_rows(w9_dir: Path, join_csv: Path) -> list[list[str]]:
    index = _catpart_index(w9_dir)
    cache: dict[str, int | None] = {}
    rows: list[list[str]] = []
    if not join_csv.exists():
        return rows
    with join_csv.open(newline="", encoding="utf-8") as handle:
        for join in csv.DictReader(handle):
            stems = [s for s in (join.get("catpart_stem") or "").split(";") if s]
            files: list[Path] = []
            for stem in stems:
                files.extend(index.get(stem, []))
            # de-duplicate while keeping order
            seen: set[str] = set()
            unique = []
            for path in files:
                if str(path) not in seen:
                    seen.add(str(path))
                    unique.append(path)
            oracle = int(join["n_faces"])
            if not unique:
                rows.append([join["step_file"], join["product_name"], "", str(oracle), "", "", "", "missing"])
                continue
            counts = [_record_group_count(path, cache) for path in unique]
            names = ";".join(path.name for path in unique)
            if all(count is None for count in counts):
                rows.append([join["step_file"], join["product_name"], names, str(oracle), "", "", "", "decode-failed"])
                continue
            total = sum(count for count in counts if count is not None)
            status = "ok" if all(count is not None for count in counts) else "partial"
            ratio = total / oracle if oracle else math.inf
            rows.append(
                [
                    join["step_file"], join["product_name"], names, str(oracle),
                    str(total), f"{ratio:.6f}",
                    "1" if abs(ratio - 1.0) <= 0.10 else "0", status,
                ]
            )
    return rows


def ratio_summary(rows: list[list[str]]) -> dict:
    ratios = sorted(float(r[5]) for r in rows if r[7] == "ok" and r[5])
    if not ratios:
        return {"n": 0}
    q1, median, q3 = statistics.quantiles(ratios, n=4, method="inclusive") if len(ratios) > 1 else (ratios[0],) * 3
    within = sum(1 for r in rows if r[7] == "ok" and r[6] == "1")
    return {
        "n": len(ratios),
        "median": median,
        "q1": q1,
        "q3": q3,
        "iqr": q3 - q1,
        "within_10pct": within,
        "within_10pct_pct": 100.0 * within / len(ratios),
    }


# --------------------------------------------------------------------------
# Selftest
# --------------------------------------------------------------------------


def _cube() -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    vertices = [
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0), (1.0, 0.0, 1.0), (1.0, 1.0, 1.0), (0.0, 1.0, 1.0),
    ]
    triangles = [
        (0, 3, 2), (0, 2, 1),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (1, 2, 6), (1, 6, 5),
        (2, 3, 7), (2, 7, 6),
        (3, 0, 4), (3, 4, 7),
    ]
    return vertices, triangles


def _cylinder_group_vertices() -> tuple[list[tuple[float, float, float]], tuple[tuple[int, int, int], ...]]:
    vertices = []
    for z in (0.0, 1.0):
        for i in range(8):
            angle = 2.0 * math.pi * i / 8
            vertices.append((2.0 * math.cos(angle), 2.0 * math.sin(angle), z))
    triangles = []
    for i in range(8):
        j = (i + 1) % 8
        triangles.append((i, j, 8 + j))
        triangles.append((i, 8 + j, 8 + i))
    return vertices, tuple(triangles)


def run_selftest() -> list[str]:
    from catpart.brep.surface_fit import FaceGroup

    failures: list[str] = []

    # 1. marker classification
    marker_cases = [
        (FaceGroup(0, 0, (), "record", source_marker="0x4c"), "0x4c"),
        (FaceGroup(0, 0, (), "record", source_marker="0x43"), "5-byte"),
        (FaceGroup(0, 0, (), "record", source_marker="0x51"), "seebody_0x51"),
        (FaceGroup(0, 0, (), "record", source_marker="0x50"), "seebody_0x50"),
        (FaceGroup(0, 0, (), "segmented"), "segmented"),
        (FaceGroup(0, 0, (), "record", source_marker="0x99"), "otros"),
    ]
    for group, expected in marker_cases:
        got = marker_bucket(group)
        if got != expected:
            failures.append(f"marker: {group.source_marker!r}/{group.provenance} -> {got}, expected {expected}")

    # 2. byte markers
    data = b"\x00" * 4 + b"\xa5\x034" + b"\x00" + b"\xe5\x0d\x01\xe7\x00" + b"\x00" + b"\x33\x37"
    marks = byte_markers(data)
    if marks != {"a5_03_34": True, "e5_e7": True, "33_37": True}:
        failures.append(f"byte markers: {marks}")
    if byte_markers(b"\xe5\x0d\x01\xe6\x00")["e5_e7"]:
        failures.append("byte markers: wrong E5 class accepted")

    # 3. closed cube + open sheet attached at one vertex
    cube_vertices, cube_triangles = _cube()
    sheet_vertices = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (2.0, 1.0, 0.0), (1.0, 1.0, 0.0)]
    vertices = cube_vertices + sheet_vertices[1:]
    cube_groups = [
        FaceGroup(i, 0, tuple(cube_triangles[2 * i : 2 * i + 2]), "record", source_marker="0x4c")
        for i in range(6)
    ]
    sheet_groups = [
        FaceGroup(100, 0, ((0, 8, 9),), "record", source_marker="0x51"),
        FaceGroup(101, 0, ((0, 9, 10),), "record", source_marker="0x51"),
    ]
    all_triangles = cube_triangles + [(0, 8, 9), (0, 9, 10)]
    stats = mesh.mesh_stats(all_triangles)
    if stats.closed or not stats.manifold:
        failures.append(f"rescue fixture: expected open manifold, got {stats}")
    extraction = extract_closed_components(vertices, cube_groups + sheet_groups)
    if extraction.closed_count < 1:
        failures.append(f"rescue: cube not found, closed={extraction.closed_count}")

    # 4. curved group negative: a cylinder strip is not a plane
    cyl_vertices, cyl_triangles = _cylinder_group_vertices()
    curved = FaceGroup(200, 0, cyl_triangles, "record", source_marker="0x47")
    if classify_group(cyl_vertices, curved)[0] == "plane":
        failures.append("negative: curved cylinder strip classified as plane")
    if fit_plane_group(cyl_vertices, curved) is not None:
        failures.append("negative: fit_plane_group accepted a cylinder strip")
    if marker_bucket(curved) != "0x47":
        failures.append("marker: 0x47 bucket wrong")

    # 5. a cube face group is planar
    flat = FaceGroup(0, 0, tuple(cube_triangles[0:2]), "record", source_marker="0x4c")
    if classify_group(cube_vertices, flat)[0] != "plane":
        failures.append("positive: cube face not classified as plane")

    return failures


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="exact_step_h1_census",
        description="H1 face-per-record audit and dev ceiling census (split dev only).",
    )
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--w9-dir", type=Path, default=DEFAULT_W9_DIR)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--csv-dir", type=Path, default=DATA_DIR)
    parser.add_argument(
        "--skip-tr1700", action="store_true",
        help="skip the CATIA STEP oracle cross-check (dev CSV only)",
    )
    args = parser.parse_args(argv)

    if args.selftest:
        failures = run_selftest()
        if failures:
            for failure in failures:
                print(f"selftest FAIL: {failure}")
            return 1
        print("selftest ok")
        return 0

    parts = []
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            # Hard split rule: dev only; held-out manifests are never opened.
            if row["split"] != "dev" or row["kind"] != "part":
                continue
            parts.append(row)
    parts.sort(key=lambda row: row["local_path"])
    if args.limit is not None:
        parts = parts[: args.limit]

    args.jsonl.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    with args.jsonl.open("w", encoding="utf-8") as handle:
        for position, row in enumerate(parts, 1):
            path = args.corpus_root / row["local_path"]
            record = summarize_part(path, row["local_path"])
            records.append(record)
            handle.write(json.dumps(record, sort_keys=True) + "\n")
            if position % 50 == 0:
                print(f"census {position}/{len(parts)}", file=sys.stderr)

    _write_csv(args.csv_dir / "exact-step-h1-by-marker.csv", BY_MARKER_HEADER, by_marker_rows(records))
    _write_csv(args.csv_dir / "exact-step-h1-ceiling.csv", CEILING_HEADER, ceiling_rows(records))

    if args.skip_tr1700:
        ratio = []
    else:
        ratio = ratio_rows(args.w9_dir, JOIN_CSV)
    _write_csv(args.csv_dir / "exact-step-h1-tr1700-ratio.csv", RATIO_HEADER, ratio)

    summary = ratio_summary(ratio)
    print(json.dumps({"parts": len(records), "ratio": summary}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
