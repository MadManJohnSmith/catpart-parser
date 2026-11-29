#!/usr/bin/env python3
"""Surface-distance fidelity and the dup-pin weld diagnosis against a
same-tessellation oracle (honesty audit Phase 4.2).

Inputs: our PLY with the weld (baseline), our PLY without it (``dup-pin-off``,
same vertex pool), and the reference STL. Outputs one JSON document:

1. **Bidirectional surface distance**, reported separately for ours→ref and
   ref→ours, p95 and max in mm. Each mesh is sampled at every vertex, every
   triangle centroid and every edge midpoint, and each sample is measured to
   the nearest point of the other mesh's TRIANGLES (exact point–triangle
   distance over the 16 nearest candidate triangles by centroid). It is not a
   vertex-to-vertex distance, so a triangle that bridges two on-surface
   vertices across a gap is caught by its centroid and midpoints.
2. **Area ratio** ours/ref.
3. **The welded triangles**: baseline minus ablated, by vertex triple. Each
   one is classified as
   - ``exact``: its three vertices are a reference triangle (coordinates
     snapped to reference vertices at :data:`SNAP_MM`);
   - ``diagonal-flip-planar``: it shares an edge with another welded or
     exported triangle, and the quad they form is two reference triangles on
     the other diagonal, with the quad planar (dihedral < 0.5°);
   - ``diagonal-flip-nonplanar``: the same with dihedral >= 0.5°;
   - ``other``: none of the above.

   For each class the tool reports the triangles' own maximum surface
   deviation from the reference (centroid and midpoints), as p95 and max mm.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree


#: Vertex snap tolerance to the reference. The Audi reference is an ASCII STL
#: with 7 significant digits (1e-3 mm at its coordinates); the snap must be
#: coarser than that rounding and far finer than the mesh's vertex spacing
#: (checked: the report carries the minimum reference vertex spacing).
SNAP_MM = 2e-3


def read_ply(path: Path):
    data = path.read_bytes()
    end = data.index(b"end_header\n") + len(b"end_header\n")
    header = data[:end].decode("ascii").splitlines()
    nv = nt = 0
    for line in header:
        if line.startswith("element vertex"):
            nv = int(line.split()[-1])
        elif line.startswith("element face"):
            nt = int(line.split()[-1])
    v = np.frombuffer(data, dtype="<f4", count=3 * nv, offset=end).reshape(nv, 3).astype(np.float64)
    p = end + 12 * nv
    tris = np.empty((nt, 3), dtype=np.int64)
    for i in range(nt):
        n = data[p]
        assert n == 3, "non-triangle face"
        tris[i] = struct.unpack_from("<3i", data, p + 1)
        p += 13
    return v, tris


def read_stl(path: Path):
    data = path.read_bytes()
    n = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else -1
    if 84 + 50 * n == len(data):
        rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=n, offset=84)
        pts = rec["v"].reshape(-1, 3).astype(np.float64)
    else:  # ASCII STL: every "vertex x y z" line, three per facet
        vals = [line.split()[1:4] for line in data.decode("ascii", "replace").splitlines() if line.lstrip().startswith("vertex")]
        pts = np.asarray(vals, dtype=np.float64)
        assert len(pts) % 3 == 0, "ASCII STL facets must have three vertices"
    # Weld exact and near-exact duplicates (the binary references carry
    # vertices 1e-7 mm apart): 1e-5 mm is below every reference's own
    # resolution and far below its vertex spacing.
    uniq, inv = np.unique(np.round(pts, 5), axis=0, return_inverse=True)
    return uniq, inv.reshape(-1, 3).astype(np.int64)


def point_triangle_distance(p, a, b, c):
    """Exact distance from points p (N,3) to triangles (a, b, c) (N,3 each)."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
    bp = p - b
    d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
    cp = p - c
    d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4
    out = np.empty(len(p))
    done = np.zeros(len(p), dtype=bool)

    def put(mask, q):
        m = mask & ~done
        out[m] = np.linalg.norm(p[m] - q[m], axis=1)
        done[m] = True

    put((d1 <= 0) & (d2 <= 0), a)
    put((d3 >= 0) & (d4 <= d3), b)
    put((d6 >= 0) & (d5 <= d6), c)
    with np.errstate(divide="ignore", invalid="ignore"):
        v = d1 / (d1 - d3)
        put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + v[:, None] * ab)
        w = d2 / (d2 - d6)
        put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + w[:, None] * ac)
        w2 = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + w2[:, None] * (c - b))
        denom = 1.0 / (va + vb + vc)
        v2, w3 = vb * denom, vc * denom
        put(np.ones(len(p), dtype=bool), a + v2[:, None] * ab + w3[:, None] * ac)
    return out


class Surface:
    """Point-to-mesh distance. The k nearest triangle centroids give an
    UPPER bound (the true nearest triangle may be a large one whose centroid
    is far); every sample whose bound exceeds ``refine_mm`` is re-measured
    exactly with trimesh's AABB tree, so the reported p95 and max are exact."""

    def __init__(self, v, t, k=16, refine_mm=1e-3):
        self.v, self.t = v, t
        self.a, self.b, self.c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
        self.tree = cKDTree((self.a + self.b + self.c) / 3)
        self.k = min(k, len(t))
        self.refine_mm = refine_mm
        self._mesh = None

    def _exact(self, pts):
        import trimesh

        if self._mesh is None:
            self._mesh = trimesh.Trimesh(vertices=self.v, faces=self.t, process=False)
        _closest, dist, _tri = trimesh.proximity.closest_point(self._mesh, pts)
        return dist

    def distance(self, pts, chunk=200_000):
        out = self._bound(pts, chunk)
        far = out > self.refine_mm
        if far.any():
            out[far] = np.minimum(out[far], self._exact(pts[far]))
        return out

    def _bound(self, pts, chunk):
        out = np.empty(len(pts))
        for s in range(0, len(pts), chunk):
            p = pts[s : s + chunk]
            _, idx = self.tree.query(p, k=self.k)
            best = np.full(len(p), np.inf)
            for j in range(self.k):
                i = idx[:, j]
                best = np.minimum(best, point_triangle_distance(p, self.a[i], self.b[i], self.c[i]))
            out[s : s + chunk] = best
        return out


def samples(v, t):
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    return np.vstack([v, (a + b + c) / 3, (a + b) / 2, (b + c) / 2, (c + a) / 2])


def tri_samples(v, t):
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    return np.stack([(a + b + c) / 3, (a + b) / 2, (b + c) / 2, (c + a) / 2], axis=1)


def area(v, t):
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    return float(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())


def stats(d):
    if len(d) == 0:
        return {"n": 0}
    return {"n": int(len(d)), "p95_mm": float(np.percentile(d, 95)), "max_mm": float(d.max())}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--baseline-ply", type=Path, required=True)
    ap.add_argument("--ablated-ply", type=Path, required=True)
    ap.add_argument("--reference-stl", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    ov, ot = read_ply(args.baseline_ply)
    av, at = read_ply(args.ablated_ply)
    rv, rt = read_stl(args.reference_stl)
    assert np.array_equal(ov, av), "baseline and ablated must share the vertex pool"

    ref_surface, our_surface = Surface(rv, rt), Surface(ov, ot)
    d_or = ref_surface.distance(samples(ov, ot))
    d_ro = our_surface.distance(samples(rv, rt))

    # Welded = baseline - ablated, by vertex triple (orientation-free).
    key = lambda t: tuple(sorted(t))  # noqa: E731
    ablated = {key(t) for t in at.tolist()}
    welded = np.array([t for t in ot.tolist() if key(t) not in ablated], dtype=np.int64).reshape(-1, 3)

    # Snap our vertices to reference vertices (same tessellation: identical
    # coordinates up to f32 round-trips).
    dist, snap = cKDTree(rv).query(ov, k=1)
    snapped = np.where(dist <= SNAP_MM, snap, -1)
    ref_keys = {key(t) for t in rt.tolist()}

    # Edge -> triangles over the whole baseline mesh (for the flip test).
    edge_tris: dict[tuple[int, int], list[int]] = {}
    for i, (a, b, c) in enumerate(ot.tolist()):
        for e in ((a, b), (b, c), (c, a)):
            edge_tris.setdefault(tuple(sorted(e)), []).append(i)

    def normal(t):
        a, b, c = ov[t[0]], ov[t[1]], ov[t[2]]
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n)
        return n / ln if ln else n

    def as_ref(tri):
        s = [snapped[i] for i in tri]
        return None if min(s) < 0 else key(s)

    classes = {"exact": [], "diagonal-flip-planar": [], "diagonal-flip-nonplanar": [], "other": []}
    for t in welded.tolist():
        if as_ref(t) in ref_keys:
            classes["exact"].append(t)
            continue
        flipped = None
        for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            for j in edge_tris.get(tuple(sorted(e)), []):
                u = ot[j].tolist()
                if key(u) == key(t):
                    continue
                p = next(x for x in t if x not in e)
                q = next((x for x in u if x not in e), None)
                if q is None:
                    continue
                f1, f2 = as_ref((p, q, e[0])), as_ref((p, q, e[1]))
                if f1 in ref_keys and f2 in ref_keys:
                    cosang = float(np.clip(np.dot(normal(t), normal(u)), -1, 1))
                    flipped = math.degrees(math.acos(abs(cosang)))
                    break
            if flipped is not None:
                break
        if flipped is None:
            classes["other"].append(t)
        elif flipped < 0.5:
            classes["diagonal-flip-planar"].append(t)
        else:
            classes["diagonal-flip-nonplanar"].append(t)

    weld_report = {}
    for name, tris in classes.items():
        arr = np.array(tris, dtype=np.int64).reshape(-1, 3)
        if len(arr):
            s = tri_samples(ov, arr)
            dev = ref_surface.distance(s.reshape(-1, 3)).reshape(len(arr), 4).max(axis=1)
        else:
            dev = np.array([])
        weld_report[name] = {"triangles": int(len(arr)), "area_mm2": round(area(ov, arr), 3) if len(arr) else 0.0, "deviation": stats(dev)}

    ref_spacing = float(cKDTree(rv).query(rv, k=2)[0][:, 1].min())
    doc = {
        "snap_mm": SNAP_MM,
        "ref_min_vertex_spacing_mm": ref_spacing,
        "ours_vertices_snapped": int((snapped >= 0).sum()),
        "ours_vertices": int(len(ov)),
        "baseline_ply": str(args.baseline_ply),
        "ablated_ply": str(args.ablated_ply),
        "reference": str(args.reference_stl),
        "ours_triangles": int(len(ot)),
        "ref_triangles": int(len(rt)),
        "area_ours_mm2": area(ov, ot),
        "area_ref_mm2": area(rv, rt),
        "area_ratio": area(ov, ot) / area(rv, rt),
        "ours_to_ref": stats(d_or),
        "ref_to_ours": stats(d_ro),
        "welded_triangles": int(len(welded)),
        "welded": weld_report,
    }
    args.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(doc, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
