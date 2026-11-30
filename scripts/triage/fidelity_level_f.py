#!/usr/bin/env python3
"""Re-measurable Level-F fidelity oracle (audit debt #3) + the E5-exact
<-> mesh crossing ``F_x`` (mejora opcional 5).

``docs/evidence/audit-honesty.md`` §2.1 proposes Level F, reported next
to L2 per part, in three families. This tool computes the two a corpus
machine can measure per part:

- **F_ext** (``--reference`` / ``--pairs-json``): mesh<->reference
  fidelity for a pair with an external oracle. The W12 µm-grid
  identity match (``w12_oracle_lib.triangle_key_set``, rounding every
  vertex to 3 decimals) is REPLACED by the phase-4 correction
  (``scripts/triage/p4_weld_diagnosis.py``): each vertex snaps to the
  nearest vertex of the other mesh at ``SNAP_MM`` = 2e-3 mm, and a
  triangle matches when all three snapped vertices form one of the
  other mesh's triangles (winding-independent sorted triple). The
  audit's §1.3 measured the µm-grid false negative at 26.9 % (audi) /
  22.9 % (ducati) of welded triangles; the snap method matched 100 %.
  Reported per pair: area ratio; matched fraction and area BOTH
  directions (with the conservation identity matched_area +
  unmatched_area == mesh_area, exact by construction); bbox diagonal
  ratio; Hausdorff p95/max in BOTH directions (every vertex, centroid
  and edge midpoint measured with exact point-triangle distance over
  an AABB cell index with a provable ring cutoff — ``TriangleGrid``,
  the same exactness argument as the harness's ``VertexGrid``);
  connected components ours vs ref; signed volume when both meshes
  are closed. Validity gate (audit §2.1, the Dodge case):
  ``matched_ref_frac < MATCH_FRAC_MIN`` AND bbox ratio beyond
  ``BBOX_RATIO_GATE`` -> outcome ``invalid-oracle``, never a score.
  Gate-constant sensitivity: the measured bbox ratios are ~1.0
  (audi/ducati, bbox agreement 7e-4 mm) and 10.16 (dodge), so any gate
  in (1e-3, 10) separates the known pairs; ``MATCH_FRAC_MIN`` = 0.5 is
  the audit's own number.

- **F_x** (default mode, no reference needed): where a part decodes
  exact B-rep surfaces (the ``a5 03 34`` / ``0x00e7`` E5 dialects), the
  exact surface is evaluated at the committed tessellator's own grid
  points (``catpart.geometry.surface.tessellate`` — the same decode
  battery, assess gate and density policy as the export route; nothing
  forked, no new sampling constant) and every exact sample is measured
  to the EXPORTED mesh with exact point-triangle distance. Per part:
  p95/max of the exact-surface -> mesh distance plus the route census
  (decoded / evaluable / tessellated per dialect). Reading: when the
  surface route itself contributed the mesh's triangles (E5
  tessellated), the distance is that tessellation's own chordal
  residual; when the mesh comes from the display route only it is the
  true independent-decoding crossing (the audit's prototype: cylinders
  p95 0.0015 mm). ONE-DIRECTIONAL BY CONSTRUCTION: it bounds what the
  exact surface LOSES in the mesh, never what the mesh invents — a
  mesh triangle far from any decoded exact surface is invisible to
  F_x (that is F_ext's ours->ref direction, which needs an oracle).
  It also does not measure trimming: an untrimmed B-spline can cover
  MORE surface than the real face and still measure 0.

Modes: ``--corpus-manifest`` + ``--corpus-root`` runs F_x on every
``kind == "part"`` row of the corpus manifest (F_ext additionally
where a reference exists — the named pairs); ``--fixtures`` runs the
same pipeline over the synthetic fixtures of ``tests/fixtures_gen.py``
(no corpus, no downloads); ``--selftest`` runs the committed synthetic
checks (positive and negative) and prints one line per check.

Outputs: ``--jsonl`` (one row per part, every failure a named outcome,
nothing silent) and a stdout summary in the audit's distribution shape
(median, p10, n with oracle). Every number in a row is this process's
own measurement; no external number is echoed.

What the matching does NOT discriminate (the dispatch-recipes line):
vertex-snap triangle identity does not check winding, normals or
orientation (two coincident triangles of opposite winding match); the
snap is blind to deviation below ``SNAP_MM`` inside a matched triangle
(the Hausdorff columns measure that); F_x is one-directional and
trim-blind as stated above; the connected-component count joins
triangles through shared edges of ANY use count, so a component glued
only through a non-manifold edge still counts as one.

Run (reproduction commands live in the evidence note)::

    python -B scripts/triage/fidelity_level_f.py \\
        --pair audi-r8 --pairs-json ~/.local/state/catpart-parser/bench-external/pairs.json \\
        --jsonl docs/evidence/data/fidelity-level-f.jsonl
    python -B scripts/triage/fidelity_level_f.py \\
        --corpus-manifest manifests/corpus-manifest.csv \\
        --corpus-root /home/alan/dev/catpart-corpus \\
        --jsonl docs/evidence/data/fidelity-level-f-corpus.jsonl
    python -B scripts/triage/fidelity_level_f.py --fixtures --jsonl /tmp/f.jsonl
    python -B scripts/triage/fidelity_level_f.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import build_export  # noqa: E402 - path setup first
from catpart.geometry import errors as geo_errors  # noqa: E402
from catpart.geometry import surface as surface_mod  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from w12_oracle_lib import heron_area, load_harness  # noqa: E402 - sibling triage module

#: Vertex snap tolerance to the other mesh (phase-4 correction, p4_weld_diagnosis.py):
#: coarser than the references' own rounding (1e-3 mm at 7 significant digits),
#: far finer than every measured mesh's vertex spacing.
SNAP_MM = 2e-3

#: The audit §2.1 validity gate: "< 50 % de triángulos emparejan".
MATCH_FRAC_MIN = 0.5

#: Bbox-mismatch operationalization for the same gate. Measured ratios:
#: audi/ducati ~1.0 (bbox agreement 7e-4 mm), dodge 10.16 — any gate in
#: (1e-3, 10) separates them; the value only has to sit between.
BBOX_RATIO_GATE = 1.05

#: Cluster cell convention (W12: cell = diag/256).
CELL_DIVISOR = 256

#: Triangle->cell registration budget (the MAX_CELLS precedent: a named
#: abort, never a silent trim or an OOM).
TRI_INDEX_BUDGET = 8_000_000

#: F_x exact-surface samples per part: above it the run reports the
#: named ``exact-samples-capped`` outcome instead of silently thinning.
F_X_SAMPLE_BUDGET = 2_000_000


class TriangleIndexBudgetExceeded(RuntimeError):
    """Triangle->cell registrations would exceed TRI_INDEX_BUDGET."""


# ---------------------------------------------------------------------------
# Geometry primitives (pure Python; numpy is deliberately not a dependency —
# the corpus scripts run where only the committed harness is installed).
# ---------------------------------------------------------------------------


def point_triangle_distance(
    px, py, pz, ax, ay, az, bx, by, bz, cx, cy, cz
) -> float:
    """Exact point-to-triangle distance (scalar port of the phase-4
    vectorized routine in ``p4_weld_diagnosis.point_triangle_distance``;
    same region tests in the same priority order). Degenerate triangles
    fall back to the vertex minimum instead of returning NaN."""
    abx, aby, abz = bx - ax, by - ay, bz - az
    acx, acy, acz = cx - ax, cy - ay, cz - az
    apx, apy, apz = px - ax, py - ay, pz - az
    d1 = abx * apx + aby * apy + abz * apz
    d2 = acx * apx + acy * apy + acz * apz
    bpx, bpy, bpz = px - bx, py - by, pz - bz
    d3 = abx * bpx + aby * bpy + abz * bpz
    d4 = acx * bpx + acy * bpy + acz * bpz
    cpx, cpy, cpz = px - cx, py - cy, pz - cz
    d5 = abx * cpx + aby * cpy + abz * cpz
    d6 = acx * cpx + acy * cpy + acz * cpz
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4

    def dist(qx, qy, qz):
        dx, dy, dz = px - qx, py - qy, pz - qz
        return math.sqrt(dx * dx + dy * dy + dz * dz)

    if d1 <= 0 and d2 <= 0:
        return dist(ax, ay, az)
    if d3 >= 0 and d4 <= d3:
        return dist(bx, by, bz)
    if d6 >= 0 and d5 <= d6:
        return dist(cx, cy, cz)
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        denom = d1 - d3
        if denom == 0:
            return min(dist(ax, ay, az), dist(bx, by, bz))
        t = d1 / denom
        return dist(ax + t * abx, ay + t * aby, az + t * abz)
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        denom = d2 - d6
        if denom == 0:
            return min(dist(ax, ay, az), dist(cx, cy, cz))
        t = d2 / denom
        return dist(ax + t * acx, ay + t * acy, az + t * acz)
    if va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
        denom = (d4 - d3) + (d5 - d6)
        if denom == 0:
            return min(dist(bx, by, bz), dist(cx, cy, cz))
        t = (d4 - d3) / denom
        return dist(bx + t * (cx - bx), by + t * (cy - by), bz + t * (cz - bz))
    denom = va + vb + vc
    if denom == 0:
        return min(dist(ax, ay, az), dist(bx, by, bz), dist(cx, cy, cz))
    inv = 1.0 / denom
    v = vb * inv
    w = vc * inv
    return dist(ax + v * abx + w * acx, ay + v * aby + w * acy, az + v * abz + w * acz)


def triangle_vertices(vertices, triangles):
    """Yield (ia, ib, ic, a, b, c) per triangle over flat arrays."""
    v = vertices
    for i in range(0, len(triangles), 3):
        ia, ib, ic = triangles[i], triangles[i + 1], triangles[i + 2]
        ja, jb, jc = ia * 3, ib * 3, ic * 3
        yield (
            ia, ib, ic,
            (v[ja], v[ja + 1], v[ja + 2]),
            (v[jb], v[jb + 1], v[jb + 2]),
            (v[jc], v[jc + 1], v[jc + 2]),
        )


def triangle_area_flat(a, b, c) -> float:
    return heron_area(
        a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]
    )


def _ring_cells(cx, cy, cz, r):
    """Cells at Chebyshev distance exactly ``r`` (the ring SHELL). The
    naive full-box rescan per ring costs O(r^4) cumulative and explodes
    on far queries (an invalid pair's displaced geometry, an F_x sample
    over a missing mesh region); the shell is O(r^3)."""
    if r == 0:
        yield (cx, cy, cz)
        return
    for i in range(-r, r + 1):
        for j in range(-r, r + 1):
            yield (cx + i, cy + j, cz - r)
            yield (cx + i, cy + j, cz + r)
    for i in range(-r, r + 1):
        for k in range(-r + 1, r):
            yield (cx + i, cy - r, cz + k)
            yield (cx + i, cy + r, cz + k)
    for j in range(-r + 1, r):
        for k in range(-r + 1, r):
            yield (cx - r, cy + j, cz + k)
            yield (cx + r, cy + j, cz + k)


class TriangleGrid:
    """Exact point->mesh distance over an AABB cell index.

    Every triangle is registered in every cell its AABB covers; a query
    scans ring ``r`` around the query's cell and returns once
    ``best <= r * cell``: any unscanned triangle's AABB misses the
    scanned box, so every point of it is at least ``r * cell`` from the
    query (the harness VertexGrid's exactness argument, one level up).
    Registrations are budgeted; a breach raises
    ``TriangleIndexBudgetExceeded`` instead of degrading silently.
    """

    def __init__(self, vertices, triangles, cell: float):
        if cell <= 0:
            raise ValueError("cell size must be positive")
        self.vertices = vertices
        self.triangles = triangles
        self.cell = cell
        self.cells: dict[tuple[int, int, int], list[int]] = {}
        self.registrations = 0
        n_tris = len(triangles) // 3
        for t in range(n_tris):
            j = t * 3
            ja, jb, jc = triangles[j] * 3, triangles[j + 1] * 3, triangles[j + 2] * 3
            xs = (vertices[ja], vertices[jb], vertices[jc])
            ys = (vertices[ja + 1], vertices[jb + 1], vertices[jc + 1])
            zs = (vertices[ja + 2], vertices[jb + 2], vertices[jc + 2])
            x0 = int(min(xs) // cell)
            x1 = int(max(xs) // cell)
            y0 = int(min(ys) // cell)
            y1 = int(max(ys) // cell)
            z0 = int(min(zs) // cell)
            z1 = int(max(zs) // cell)
            span = (x1 - x0 + 1) * (y1 - y0 + 1) * (z1 - z0 + 1)
            if self.registrations + span > TRI_INDEX_BUDGET:
                raise TriangleIndexBudgetExceeded(
                    f"triangle-index-budget-exceeded: {self.registrations}+{span} "
                    f"> TRI_INDEX_BUDGET={TRI_INDEX_BUDGET}"
                )
            self.registrations += span
            for ix in range(x0, x1 + 1):
                for iy in range(y0, y1 + 1):
                    for iz in range(z0, z1 + 1):
                        key = (ix, iy, iz)
                        bucket = self.cells.get(key)
                        if bucket is None:
                            bucket = self.cells[key] = []
                        bucket.append(t)

    def nearest(self, qx, qy, qz) -> float:
        if not self.cells:
            # No triangle registered: the ring cutoff can never be met,
            # so the search must not start (it would never terminate).
            return math.inf
        cell = self.cell
        cx, cy, cz = int(qx // cell), int(qy // cell), int(qz // cell)
        best = math.inf
        ring = 0
        v = self.vertices
        tris = self.triangles
        while True:
            for ix, iy, iz in _ring_cells(cx, cy, cz, ring):
                bucket = self.cells.get((ix, iy, iz))
                if not bucket:
                    continue
                for t in bucket:
                    j = t * 3
                    ia, ib, ic = tris[j], tris[j + 1], tris[j + 2]
                    ja, jb, jc = ia * 3, ib * 3, ic * 3
                    d = point_triangle_distance(
                        qx, qy, qz,
                        v[ja], v[ja + 1], v[ja + 2],
                        v[jb], v[jb + 1], v[jb + 2],
                        v[jc], v[jc + 1], v[jc + 2],
                    )
                    if d < best:
                        best = d
            if best <= ring * cell:
                return best
            ring += 1


class VertexGridIdx:
    """Vertex index over a flat vertex array for SNAPPING: the nearest
    vertex within a tolerance, exact and bounded. Any vertex within
    ``tol`` of the query sits in the rings 0..ceil(tol/cell), so scanning
    just those shells decides the snap — and a query with NO nearby
    vertex (a missing mesh region, a displaced reference) can never blow
    the search up, which the unbounded exact nearest would."""

    def __init__(self, vertices, cell: float):
        if cell <= 0:
            raise ValueError("cell size must be positive")
        self.vertices = vertices
        self.cell = cell
        self.cells: dict[tuple[int, int, int], list[int]] = {}
        n = len(vertices) // 3
        for i in range(n):
            j = i * 3
            key = (
                int(vertices[j] // cell),
                int(vertices[j + 1] // cell),
                int(vertices[j + 2] // cell),
            )
            bucket = self.cells.get(key)
            if bucket is None:
                bucket = self.cells[key] = []
            bucket.append(i)

    def nearest_within(self, qx, qy, qz, tol: float):
        """(distance, index) of the nearest vertex within ``tol``, or
        (math.inf, -1) when none is. Exact for the within-tol decision:
        every candidate is inside the scanned shells, so the best among
        them is the true nearest-within-tol."""
        cell = self.cell
        cx, cy, cz = int(qx // cell), int(qy // cell), int(qz // cell)
        best = math.inf
        best_i = -1
        v = self.vertices
        max_ring = math.ceil(tol / cell)
        for ring in range(max_ring + 1):
            for ix, iy, iz in _ring_cells(cx, cy, cz, ring):
                bucket = self.cells.get((ix, iy, iz))
                if not bucket:
                    continue
                for i in bucket:
                    j = i * 3
                    dx = v[j] - qx
                    dy = v[j + 1] - qy
                    dz = v[j + 2] - qz
                    d2 = dx * dx + dy * dy + dz * dz
                    if d2 < best:
                        best = d2
                        best_i = i
            if best <= ring * cell:
                break  # nearest found; further shells cannot be closer
        if best <= tol * tol:
            return math.sqrt(best), best_i
        return math.inf, -1


def bbox_diag_flat(vertices) -> float:
    xs = vertices[0::3]
    ys = vertices[1::3]
    zs = vertices[2::3]
    return math.sqrt(
        (max(xs) - min(xs)) ** 2
        + (max(ys) - min(ys)) ** 2
        + (max(zs) - min(zs)) ** 2
    )


def mesh_inventory(vertices, triangles) -> dict:
    """Connected components, boundary/non-manifold edge counts, closed
    flag and signed volume (divergence theorem; only reported closed).

    Components join triangles through a shared edge of ANY use count
    (including non-manifold ones). ``closed`` means every edge used
    exactly twice; orientation is not verified here — the signed volume
    assumes the exporter's oriented-output invariant (the reference's
    orientation shows up in the volume's sign, which the row reports)."""
    edge_uses: dict[tuple[int, int], int] = {}
    edge_tris: dict[tuple[int, int], list[int]] = {}
    parent = {}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    n_tris = len(triangles) // 3
    for t in range(n_tris):
        parent[t] = t
        j = t * 3
        ia, ib, ic = triangles[j], triangles[j + 1], triangles[j + 2]
        for e in ((ia, ib), (ib, ic), (ic, ia)):
            key = (e[0], e[1]) if e[0] <= e[1] else (e[1], e[0])
            edge_uses[key] = edge_uses.get(key, 0) + 1
            edge_tris.setdefault(key, []).append(t)
    # Components join TRIANGLES through any shared edge (including
    # non-manifold ones).
    for members in edge_tris.values():
        for other in members[1:]:
            union(members[0], other)
    boundary = sum(1 for u in edge_uses.values() if u == 1)
    nonmanifold = sum(1 for u in edge_uses.values() if u > 2)
    roots = {find(t) for t in range(n_tris)}
    closed = boundary == 0 and nonmanifold == 0
    volume = None
    if closed:
        total = 0.0
        for _ia, _ib, _ic, a, b, c in triangle_vertices(vertices, triangles):
            total += (
                a[0] * (b[1] * c[2] - b[2] * c[1])
                + a[1] * (b[2] * c[0] - b[0] * c[2])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            )
        volume = total / 6.0
    return {
        "triangles": n_tris,
        "components": len(roots) if n_tris else 0,
        "boundary_edges": boundary,
        "nonmanifold_edges": nonmanifold,
        "closed": closed,
        "signed_volume": volume,
    }


# ---------------------------------------------------------------------------
# F_ext: mesh <-> reference fidelity
# ---------------------------------------------------------------------------


def _triangle_keys(triangles) -> set:
    """Winding-independent sorted vertex-triple keys (index space)."""
    keys = set()
    for i in range(0, len(triangles), 3):
        t = sorted((triangles[i], triangles[i + 1], triangles[i + 2]))
        keys.add((t[0], t[1], t[2]))
    return keys


def snap_match_side(vertices, triangles, other_keys: set, other_grid: VertexGridIdx):
    """One direction of the snap identity match.

    Every vertex of this mesh snaps to the other mesh's nearest vertex
    (within SNAP_MM, exact ring search); a triangle matches when all
    three snapped indices exist and the sorted triple is one of the
    other mesh's triangles. Returns the matched fraction/area and the
    conservation identity (matched + unmatched == total, exact)."""
    snap = []
    n = len(vertices) // 3
    for i in range(n):
        j = i * 3
        _d, idx = other_grid.nearest_within(
            vertices[j], vertices[j + 1], vertices[j + 2], SNAP_MM
        )
        snap.append(idx)
    n_match = 0
    matched_area = 0.0
    total_area = 0.0
    for ia, ib, ic, a, b, c in triangle_vertices(vertices, triangles):
        area = triangle_area_flat(a, b, c)
        total_area += area
        sa, sb, sc = snap[ia], snap[ib], snap[ic]
        if sa < 0 or sb < 0 or sc < 0:
            continue
        t = sorted((sa, sb, sc))
        if (t[0], t[1], t[2]) in other_keys:
            n_match += 1
            matched_area += area
    unmatched_area = total_area - matched_area
    return {
        "triangles": len(triangles) // 3,
        "matched_triangles": n_match,
        "matched_frac": (n_match / (len(triangles) // 3)) if len(triangles) else 0.0,
        "area_total": total_area,
        "area_matched": matched_area,
        "area_unmatched": unmatched_area,
        "vertices_snapped": sum(1 for s in snap if s >= 0),
        "vertices": n,
    }


def pair_status(matched_ref_frac: float, bbox_ratio: float) -> str:
    """The audit §2.1 validity gate (pure function; the Dodge case
    returns ``invalid-oracle`` instead of a score)."""
    if matched_ref_frac < MATCH_FRAC_MIN and not (
        1.0 / BBOX_RATIO_GATE <= bbox_ratio <= BBOX_RATIO_GATE
    ):
        return "invalid-oracle"
    return "valid"


def distance_stats(samples, grid: TriangleGrid, max_samples=None) -> dict:
    """Exact point-triangle distances of ``samples`` (flat xyz) to the
    grid's mesh, with nearest-rank p95/max. ``max_samples`` strides the
    fixed sample order (deterministic) and records the stride — never
    silently."""
    total = len(samples) // 3
    stride = 1
    if max_samples is not None and total > max_samples:
        stride = math.ceil(total / max_samples)
    dists = []
    for k in range(0, total, stride):
        j = k * 3
        dists.append(grid.nearest(samples[j], samples[j + 1], samples[j + 2]))
    dists.sort()
    n = len(dists)
    out = {
        "total_samples": total,
        "stride": stride,
        "n": n,
        "p95_mm": dists[max(0, math.ceil(0.95 * n) - 1)] if n else None,
        "max_mm": dists[-1] if n else None,
    }
    return out


def sample_points(vertices, triangles) -> list:
    """Every vertex, triangle centroid and edge midpoint (the phase-4
    sampling: a triangle bridging two on-surface vertices across a gap
    is caught by its centroid and midpoints)."""
    out = list(vertices)
    for ia, ib, ic, a, b, c in triangle_vertices(vertices, triangles):
        out.extend([
            (a[0] + b[0] + c[0]) / 3.0,
            (a[1] + b[1] + c[1]) / 3.0,
            (a[2] + b[2] + c[2]) / 3.0,
            (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0, (a[2] + b[2]) / 2.0,
            (b[0] + c[0]) / 2.0, (b[1] + c[1]) / 2.0, (b[2] + c[2]) / 2.0,
            (c[0] + a[0]) / 2.0, (c[1] + a[1]) / 2.0, (c[2] + a[2]) / 2.0,
        ])
    return out


def measure_pair_f_ext(harness, catpart_path: Path, reference_path: Path, max_samples=None) -> dict:
    """One F_ext pair: export -> PLY, read both meshes, full metric set."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="fidelity-level-f-") as scratch:
        ply_path = Path(scratch) / "catpart.ply"
        try:
            summary = build_export(catpart_path, ply_path)
        except geo_errors.ExportError as exc:
            return {
                "mode": "f_ext",
                "part": catpart_path.stem,
                "catpart": str(catpart_path),
                "reference": str(reference_path),
                "outcome": "export-failure",
                "error_class": exc.error_class,
                "error_detail": exc.detail,
                "seconds": round(time.monotonic() - started, 2),
            }
        ours = harness._read_binary_le_ply(ply_path)
    ref = harness.read_reference_mesh(reference_path)
    if (ours.vertex_count == 0 or ref.vertex_count == 0
            or not ours.triangles or not ref.triangles):
        return {
            "mode": "f_ext",
            "part": catpart_path.stem,
            "catpart": str(catpart_path),
            "reference": str(reference_path),
            "outcome": "empty-mesh",
            "side": "catpart" if ours.vertex_count == 0 or not ours.triangles else "reference",
            "seconds": round(time.monotonic() - started, 2),
        }

    ours_v, ours_t = ours.vertices, ours.triangles
    ref_v, ref_t = ref.vertices, ref.triangles
    diag_ours = bbox_diag_flat(ours_v)
    diag_ref = bbox_diag_flat(ref_v)
    cell = max(diag_ref, diag_ours, 1e-9) / CELL_DIVISOR

    ours_vgrid = VertexGridIdx(ours_v, SNAP_MM)
    ref_vgrid = VertexGridIdx(ref_v, SNAP_MM)
    ours_keys = _triangle_keys(ours_t)
    ref_keys = _triangle_keys(ref_t)
    ref_side = snap_match_side(ref_v, ref_t, ours_keys, ours_vgrid)
    ours_side = snap_match_side(ours_v, ours_t, ref_keys, ref_vgrid)

    bbox_ratio = diag_ours / diag_ref if diag_ref else math.inf
    status = pair_status(ref_side["matched_frac"], bbox_ratio)
    metrics = {
        "area_ours": sum(
            triangle_area_flat(a, b, c)
            for _i, _j, _k, a, b, c in triangle_vertices(ours_v, ours_t)
        ),
        "area_ref": sum(
            triangle_area_flat(a, b, c)
            for _i, _j, _k, a, b, c in triangle_vertices(ref_v, ref_t)
        ),
        "bbox_diag_ours": diag_ours,
        "bbox_diag_ref": diag_ref,
        "bbox_diag_ratio": bbox_ratio,
        "ref_matched": ref_side,
        "ours_matched": ours_side,
        "snap_mm": SNAP_MM,
        "cell_mm": cell,
    }
    metrics["area_ratio"] = (
        metrics["area_ours"] / metrics["area_ref"] if metrics["area_ref"] else None
    )
    # Conservation identity: matched + unmatched == total, exact by partition.
    metrics["conservation_ref"] = (
        ref_side["area_matched"] + ref_side["area_unmatched"] - ref_side["area_total"]
    )
    if status == "invalid-oracle":
        # The audit's Dodge case: the pair is marked invalid-oracle
        # instead of scoring, so the expensive Hausdorff and inventory
        # columns are not computed at all (nothing scores on an invalid
        # pair, and a displaced-geometry pair is exactly where the exact
        # distance search would burn its budget).
        return {
            "mode": "f_ext",
            "part": catpart_path.stem,
            "catpart": str(catpart_path),
            "reference": str(reference_path),
            "outcome": status,
            "metrics": metrics,
            "warnings": [w.get("class") for w in summary.get("warnings") or []],
            "quality": summary.get("quality"),
            "seconds": round(time.monotonic() - started, 2),
        }
    try:
        ours_tgrid = TriangleGrid(ours_v, ours_t, cell)
        ref_tgrid = TriangleGrid(ref_v, ref_t, cell)
    except TriangleIndexBudgetExceeded as exc:
        return {
            "mode": "f_ext",
            "part": catpart_path.stem,
            "catpart": str(catpart_path),
            "reference": str(reference_path),
            "outcome": "triangle-index-budget-exceeded",
            "error_detail": str(exc),
            "metrics": metrics,
            "seconds": round(time.monotonic() - started, 2),
        }
    metrics["ours_to_ref"] = distance_stats(sample_points(ours_v, ours_t), ref_tgrid, max_samples)
    metrics["ref_to_ours"] = distance_stats(sample_points(ref_v, ref_t), ours_tgrid, max_samples)
    metrics["inventory_ours"] = mesh_inventory(ours_v, ours_t)
    metrics["inventory_ref"] = mesh_inventory(ref_v, ref_t)
    return {
        "mode": "f_ext",
        "part": catpart_path.stem,
        "catpart": str(catpart_path),
        "reference": str(reference_path),
        "outcome": status,
        "metrics": metrics,
        "warnings": [w.get("class") for w in summary.get("warnings") or []],
        "quality": summary.get("quality"),
        "seconds": round(time.monotonic() - started, 2),
    }


# ---------------------------------------------------------------------------
# F_x: exact E5 surface <-> mesh crossing
# ---------------------------------------------------------------------------


def f_x_from_patches(patches, ours_v, ours_t, cell: float | None = None) -> dict:
    """Exact-surface -> mesh distances over the patches' own evaluated
    grid points (the tessellator's density policy, nothing new sampled)."""
    samples: list = []
    for patch in patches:
        for p in patch.vertices:
            samples.extend((p[0], p[1], p[2]))
    if cell is None:
        diag = bbox_diag_flat(ours_v) if len(ours_v) else 0.0
        # The distance-index cell is a PERFORMANCE knob, not a semantic
        # one: the ring cutoff makes ``nearest`` exact for ANY cell, and
        # the tests assert that cell-independence explicitly. diag/64
        # bounds the worst-case ring at 64 while a fine triangle still
        # registers in a handful of cells.
        cell = max(diag / 64.0, 1e-6)
    grid = TriangleGrid(ours_v, ours_t, cell)
    stats = distance_stats(samples, grid)
    return {"samples": len(samples) // 3, "cell_mm": cell, "exact_to_mesh": stats}


def exact_surface_samples(data: bytes, budget: int = F_X_SAMPLE_BUDGET):
    """Decode/assess/tessellate every surface of a part with the
    committed battery (the ``a5 03 34`` frames and, under it, the
    ``0x00e7`` E5 dialect — the same functions and order as
    ``surface.scan_part``, so the census here matches the export route's
    own census). Returns ``(patches, census, status)``; status is
    ``measured`` or ``exact-samples-capped`` (never a silent thinning).
    """
    census = {
        "a5_frames": 0,
        "a5_decoded": 0,
        "a5_evaluable": 0,
        "a5_tessellated": 0,
        "a5_refused": 0,
        "e5_frames": 0,
        "e5_decoded": 0,
        "e5_evaluable": 0,
        "e5_tessellated": 0,
        "e5_refused": 0,
        "grid_points": 0,
    }
    patches = []
    frames = surface_mod.candidate_frames(data)
    census["a5_frames"] = len(frames)
    for _start, payload, end in frames:
        head = surface_mod.parse_surface_head(data, payload, end)
        if head is None:
            continue
        poles, weights = surface_mod.pole_data(data, head)
        if not surface_mod.plausible_net(poles) or not surface_mod.plausible_weights(weights):
            continue
        census["a5_decoded"] += 1
        census["grid_points"] += head.points
        if not surface_mod.assess(head, poles, weights).evaluable:
            census["a5_refused"] += 1
            continue
        census["a5_evaluable"] += 1
        patch = surface_mod.tessellate(head, poles, weights)
        if patch is None:
            census["a5_refused"] += 1
            continue
        census["a5_tessellated"] += 1
        patches.append(patch)
        if len(patches) * len(patch.vertices) * 3 > budget:
            return patches, census, "exact-samples-capped"
    e5_frames = surface_mod.e5_surface_frames(data)
    census["e5_frames"] = len(e5_frames)
    for payload, end in e5_frames:
        patch, status, record_points, _tail_bytes = surface_mod._scan_e5_surface(
            data, payload, end, surface_mod.TOLERANCE_FRACTION
        )
        if status in ("undecoded", "implausible"):
            continue
        census["e5_decoded"] += 1
        census["grid_points"] += record_points
        if status == "refused":
            census["e5_refused"] += 1
            continue
        census["e5_evaluable"] += 1
        patches.append(patch)
        if len(patches) * len(patch.vertices) * 3 > budget:
            return patches, census, "exact-samples-capped"
    return patches, census, "measured"


def measure_f_x(harness, catpart_path: Path, max_exact_samples: int = F_X_SAMPLE_BUDGET) -> dict:
    """One part's F_x: the exact-surface -> exported-mesh crossing."""
    started = time.monotonic()
    row = {
        "mode": "f_x",
        "part": catpart_path.stem,
        "catpart": str(catpart_path),
    }
    try:
        data = catpart_path.read_bytes()
    except OSError as exc:
        row.update({"outcome": "missing-file", "error_detail": str(exc), "seconds": 0.0})
        return row
    patches, census, status = exact_surface_samples(data, max_exact_samples)
    row["surface_census"] = census
    if status == "exact-samples-capped":
        row.update({"outcome": "exact-samples-capped", "seconds": round(time.monotonic() - started, 2)})
        return row
    if not patches:
        row.update({"outcome": "no-exact-surfaces", "seconds": round(time.monotonic() - started, 2)})
        return row
    with tempfile.TemporaryDirectory(prefix="fidelity-level-f-") as scratch:
        ply_path = Path(scratch) / "catpart.ply"
        try:
            summary = build_export(catpart_path, ply_path)
        except geo_errors.ExportError as exc:
            row.update({
                "outcome": "export-failure",
                "error_class": exc.error_class,
                "error_detail": exc.detail,
                "seconds": round(time.monotonic() - started, 2),
            })
            return row
        ours = harness._read_binary_le_ply(ply_path)
    if ours.vertex_count == 0 or not ours.triangles:
        row.update({"outcome": "empty-mesh", "seconds": round(time.monotonic() - started, 2)})
        return row
    try:
        fx = f_x_from_patches(patches, ours.vertices, ours.triangles)
    except TriangleIndexBudgetExceeded as exc:
        row.update({
            "outcome": "triangle-index-budget-exceeded",
            "error_detail": str(exc),
            "seconds": round(time.monotonic() - started, 2),
        })
        return row
    fx["inventory_ours"] = mesh_inventory(ours.vertices, ours.triangles)
    row.update({
        "outcome": "measured",
        "f_x": fx,
        "warnings": [w.get("class") for w in summary.get("warnings") or []],
        "quality": summary.get("quality"),
        "seconds": round(time.monotonic() - started, 2),
    })
    return row


# ---------------------------------------------------------------------------
# Modes and CLI
# ---------------------------------------------------------------------------


def _corpus_file_path(corpus_root: Path, local_path: str) -> Path | None:
    """Manifest local_path -> file on disk. The manifest's ``local_path``
    column carries a leading ``corpus/`` component; if the join misses,
    try without it (both layouts are recorded, neither guessed)."""
    joined = corpus_root / local_path
    if joined.exists():
        return joined
    parts = Path(local_path).parts
    if parts and (corpus_root / Path(*parts[1:])).exists():
        return corpus_root / Path(*parts[1:])
    return None


def iter_corpus_paths(manifest_path: Path, corpus_root: Path, split=None, limit=None):
    with manifest_path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("kind") != "part":
                continue
            if split is not None and row.get("split") != split:
                continue
            yield row


def run_corpus(harness, args, sink=None) -> list:
    """Rows go through ``sink`` (main's incremental JSONL streamer) as each
    part is measured; the return value keeps the in-memory list for the
    final summary. With no sink, rows are only collected (the old behavior)."""
    rows = []
    emit = sink if sink is not None else rows.append
    manifest = args.corpus_manifest
    corpus_root = args.corpus_root
    count = 0
    for entry in iter_corpus_paths(manifest, corpus_root, args.split, args.limit):
        if args.limit is not None and count >= args.limit:
            break
        path = _corpus_file_path(corpus_root, entry["local_path"])
        if path is None:
            emit({
                "mode": "f_x",
                "part": entry["sha256"][:16],
                "local_path": entry["local_path"],
                "outcome": "missing-file",
            })
            count += 1
            continue
        row = measure_f_x(harness, path, args.max_exact_samples)
        row["sha256"] = entry.get("sha256")
        row["split"] = entry.get("split")
        emit(row)
        count += 1
    return rows


def run_fixtures(harness, max_exact_samples: int, sink=None) -> list:
    """The synthetic fixtures of tests/fixtures_gen.py (no corpus)."""
    spec = importlib.util.spec_from_file_location("fixtures_gen", ROOT / "tests" / "fixtures_gen.py")
    gen = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("fixtures_gen", gen)
    spec.loader.exec_module(gen)
    variants = [None] + list(gen.VALID_VARIANTS)
    rows = []
    emit = sink if sink is not None else rows.append
    with tempfile.TemporaryDirectory(prefix="fidelity-level-f-fixtures-") as scratch:
        for variant in variants:
            name = variant or "default"
            path = Path(scratch) / f"fixture-{name}.CATPart"
            path.write_bytes(gen.build_fixture(variant=variant))
            emit(measure_f_x(harness, path, max_exact_samples))
    return rows


def run_selftest() -> int:
    """The committed synthetic checks: positive AND negative, one line
    each, non-zero exit on any failure (the dispatch-recipes rule)."""
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"selftest {'ok' if cond else 'FAIL'} {name}")
        ok = ok and cond

    # point-triangle distance: interior, edge, vertex, degenerate.
    d = point_triangle_distance(1, 1, 5, 0, 0, 0, 10, 0, 0, 0, 10, 0)
    check("pt-distance-interior", abs(d - 5.0) < 1e-12)
    d = point_triangle_distance(-1, 0, 0, 0, 0, 0, 10, 0, 0, 0, 10, 0)
    check("pt-distance-vertex", abs(d - 1.0) < 1e-12)
    d = point_triangle_distance(5, -2, 0, 0, 0, 0, 10, 0, 0, 0, 10, 0)
    check("pt-distance-edge", abs(d - 2.0) < 1e-12)
    d = point_triangle_distance(1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    check("pt-distance-degenerate-finite", math.isfinite(d) and abs(d - math.sqrt(3)) < 1e-12)

    # TriangleGrid exactness vs brute force, including ring expansion.
    verts = [0, 0, 0, 10, 0, 0, 0, 10, 0, 50, 50, 5, 60, 50, 5, 50, 60, 5]
    tris = [0, 1, 2, 3, 4, 5]
    grid = TriangleGrid(verts, tris, 4.0)
    queries = [(2, 2, 3), (12, 4, 1), (5, 5, 0.5), (100, 100, 0), (-5, -5, 7)]
    brute = []
    for qx, qy, qz in queries:
        best = math.inf
        for ia, ib, ic, a, b, c in triangle_vertices(verts, tris):
            best = min(best, point_triangle_distance(
                qx, qy, qz, a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]))
        brute.append(best)
    got = [grid.nearest(q[0], q[1], q[2]) for q in queries]
    check("triangle-grid-exact", all(abs(g - b) < 1e-9 for g, b in zip(got, brute)))

    # Snap matching: 1e-4 mm shift matches, 0.1 mm shift does not.
    ref_v = [0, 0, 0, 10, 0, 0, 0, 10, 0]
    ref_t = [0, 1, 2]
    near_v = [0.0001, 0, 0, 10, 0, 0, 0, 10, 0]
    far_v = [0.1, 0, 0, 10, 0, 0, 0, 10, 0]
    ref_grid = VertexGridIdx(ref_v, SNAP_MM)
    ref_keys = _triangle_keys(ref_t)
    near = snap_match_side(near_v, ref_t, ref_keys, ref_grid)
    far = snap_match_side(far_v, ref_t, ref_keys, ref_grid)
    check("snap-positive", near["matched_frac"] == 1.0)
    check("snap-negative", far["matched_frac"] == 0.0)

    # Validity gate: the Dodge shape -> invalid-oracle; the audi shape -> valid.
    check("gate-dodge", pair_status(0.0, 10.16) == "invalid-oracle")
    check("gate-audi", pair_status(1.0, 1.0 + 1.4e-7) == "valid")

    # Inventory: unit cube closed with volume 1; open quad is not closed.
    cube_v = []
    for x in (0, 1):
        for y in (0, 1):
            for z in (0, 1):
                cube_v.extend((x, y, z))
    cube_t = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1,
              2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    inv = mesh_inventory(cube_v, cube_t)
    check("cube-closed", inv["closed"] and inv["components"] == 1 and abs(inv["signed_volume"] - 1.0) < 1e-9)
    inv = mesh_inventory([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2])
    check("open-quad-boundary", not inv["closed"] and inv["boundary_edges"] == 3 and inv["signed_volume"] is None)

    # F_x: a degree-5 plane (poles reproduce it exactly), positive and
    # negative mesh sides.
    head = surface_mod.SurfaceHead(
        start=0, end=0, n_u=2, n_v=2,
        knots_u=(0.0, 1.0), knots_v=(0.0, 1.0), mode_u=0, mode_v=0, grid=0,
    )
    poles = [[(i / 5.0, j / 5.0, 0.0) for j in range(6)] for i in range(6)]
    patch = surface_mod.tessellate(head, poles)
    assert patch is not None, "selftest: plane patch refused"
    # Perimeter vertex order (0,0) (1,0) (1,1) (0,1) so the quad's two
    # triangles share the diagonal and cover the square.
    plane_same = ([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0], [0, 1, 2, 0, 2, 3])
    fx = f_x_from_patches([patch], plane_same[0], plane_same[1])
    check("fx-plane-coincident", fx["exact_to_mesh"]["max_mm"] < 1e-9)
    plane_offset = ([0, 0, 0.5, 1, 0, 0.5, 1, 1, 0.5, 0, 1, 0.5], [0, 1, 2, 0, 2, 3])
    fx = f_x_from_patches([patch], plane_offset[0], plane_offset[1])
    check("fx-plane-offset-0.5", abs(fx["exact_to_mesh"]["p95_mm"] - 0.5) < 1e-9)
    half = ([0, 0, 0, 0.5, 0, 0, 0, 0.5, 0, 0.5, 0.5, 0], [0, 1, 2, 1, 3, 2])
    fx = f_x_from_patches([patch], half[0], half[1])
    check("fx-half-coverage-caught", fx["exact_to_mesh"]["p95_mm"] > 0.1)

    print("selftest", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def percentile_nearest_rank(sorted_vals, fraction: float):
    n = len(sorted_vals)
    if n == 0:
        return None
    k = max(0, min(n - 1, math.ceil(fraction * n) - 1))
    return sorted_vals[k]


def summarize(rows) -> dict:
    outcomes: dict[str, int] = {}
    for row in rows:
        outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
    summary = {"parts": len(rows), "outcomes": outcomes}
    f_ext_valid = [
        row for row in rows if row["mode"] == "f_ext" and row["outcome"] == "valid"
    ]
    f_ext_invalid = [row for row in rows if row.get("outcome") == "invalid-oracle"]
    summary["f_ext"] = {
        "pairs": sum(1 for row in rows if row["mode"] == "f_ext"),
        "valid": len(f_ext_valid),
        "invalid_oracle": len(f_ext_invalid),
    }
    if f_ext_valid:
        ratios = sorted(row["metrics"]["area_ratio"] for row in f_ext_valid if row["metrics"]["area_ratio"] is not None)
        fracs = sorted(row["metrics"]["ref_matched"]["matched_frac"] for row in f_ext_valid)
        summary["f_ext"]["area_ratio"] = {
            "median": percentile_nearest_rank(ratios, 0.5),
            "p10": percentile_nearest_rank(ratios, 0.10),
        }
        summary["f_ext"]["ref_matched_frac"] = {
            "median": percentile_nearest_rank(fracs, 0.5),
            "p10": percentile_nearest_rank(fracs, 0.10),
        }
    f_x_measured = [
        row for row in rows if row["mode"] == "f_x" and row["outcome"] == "measured"
    ]
    f_x_with_surfaces = [
        row for row in rows
        if row["mode"] == "f_x" and row.get("surface_census", {}).get("a5_tessellated", 0) + row.get("surface_census", {}).get("e5_tessellated", 0) > 0
    ]
    summary["f_x"] = {
        "parts": sum(1 for row in rows if row["mode"] == "f_x"),
        "parts_with_exact_surfaces": len(f_x_with_surfaces),
        "measured": len(f_x_measured),
    }
    if f_x_measured:
        p95s = sorted(row["f_x"]["exact_to_mesh"]["p95_mm"] for row in f_x_measured)
        summary["f_x"]["p95_exact_to_mesh_mm"] = {
            "median": percentile_nearest_rank(p95s, 0.5),
            "p10": percentile_nearest_rank(p95s, 0.10),
            "p90": percentile_nearest_rank(p95s, 0.90),
            "max": max(p95s),
        }
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="fidelity_level_f",
        description="Re-measurable Level-F fidelity oracle (F_ext) + the E5-exact <-> mesh crossing F_x.",
    )
    ap.add_argument("--pair", help="pair name inside --pairs-json")
    ap.add_argument("--pairs-json", type=Path, default=None)
    ap.add_argument("--catpart", type=Path, default=None)
    ap.add_argument("--reference", type=Path, default=None)
    ap.add_argument("--corpus-manifest", type=Path, default=None)
    ap.add_argument("--corpus-root", type=Path, default=None)
    ap.add_argument("--split", default=None, help="manifest split filter (dev/held-out)")
    ap.add_argument("--limit", type=int, default=None, help="corpus smoke limit")
    ap.add_argument("--fixtures", action="store_true", help="run over tests/fixtures_gen.py synthetic fixtures")
    ap.add_argument("--selftest", action="store_true", help="committed synthetic checks")
    ap.add_argument("--max-samples", type=int, default=None,
                    help="cap F_ext Hausdorff samples (deterministic stride, recorded)")
    ap.add_argument("--max-exact-samples", type=int, default=F_X_SAMPLE_BUDGET,
                    help=f"F_x exact-sample budget (default {F_X_SAMPLE_BUDGET}; breach = named outcome)")
    ap.add_argument("--jsonl", type=Path, default=None, help="per-part JSONL output")
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest()
    harness = load_harness()

    rows: list = []
    jsonl_fh = None
    if args.jsonl is not None:
        # Open the JSONL up front and write+flush each row as it lands:
        # a long corpus run cut short must keep every row it already
        # measured on disk, not zero rows.
        args.jsonl.parent.mkdir(parents=True, exist_ok=True)
        jsonl_fh = args.jsonl.open("w", encoding="utf-8")

    def emit(row):
        rows.append(row)
        if jsonl_fh is not None:
            jsonl_fh.write(json.dumps(row, sort_keys=True) + "\n")
            jsonl_fh.flush()

    try:
        if args.pair and args.pairs_json:
            pair = next(p for p in json.loads(args.pairs_json.read_text()) if p["name"] == args.pair)
            emit(measure_pair_f_ext(harness, Path(pair["catpart"]), Path(pair["ref"]), args.max_samples))
        elif args.catpart and args.reference:
            emit(measure_pair_f_ext(harness, args.catpart, args.reference, args.max_samples))
        elif args.catpart:
            emit(measure_f_x(harness, args.catpart, args.max_exact_samples))
        elif args.corpus_manifest:
            if args.corpus_root is None:
                ap.error("--corpus-manifest needs --corpus-root")
            run_corpus(harness, args, sink=emit)
        elif args.fixtures:
            run_fixtures(harness, args.max_exact_samples, sink=emit)
        else:
            ap.error("need --pair+--pairs-json, --catpart[+--reference], --corpus-manifest+--corpus-root, --fixtures, or --selftest")
    finally:
        if jsonl_fh is not None:
            jsonl_fh.close()

    print(json.dumps(summarize(rows), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
