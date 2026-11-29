#!/usr/bin/env python3
"""F_int: the area in mm² of geometry the exporter decoded and then declined
(honesty audit 2026-11-29, Phase 4.2).

The export summary counts declined units (records, loops) in its warnings
and ``quality`` block, but not their area. This harness measures the area
without editing ``src/``. It wraps :meth:`catpart.geometry.mesh.EdgeGuard.admit`
for one process. When a unit is refused, the caller's frame says which
emission site refused it, and the unit's triangles are measured against that
frame's ``points``, the same written-rank coordinates the emission would have
used. Per site:

- ``primary-loop-manifold-skip``: the primary seam in ``_triangulate``. A
  refused loop is declined only on the sliver arm
  (``area <= PRIMARY_LOOP_AREA_REL * seam_area``, evaluated on the caller's
  own locals); a larger over-use is kept and is not counted.
- ``extended-header-geometry-declined``: the extended-header record whose
  valid remainder the guard refuses is declined whole.
- ``dup-pin-guard-refused``: a pinned, battery-supported curve-entry loop the
  guard refuses. Loops refused earlier for being unpinnable have no
  coordinates and cannot be measured; they are only counted.
- ``t3-relaxed-refused``: the second-pass 0x44/0x41 loops.
- ``seebody-record-refused`` and ``face-gp-refused``: the compact see-body
  and CATSurfacicRep face-GP routes. They are measured only when the
  caller's ``points`` covers the unit's indices; otherwise they are counted
  as unmeasured.

A refused unit is often a re-listing of surface already emitted (that is why
its edges are over-used), so declined area is an upper bound on missing
area, not a measurement of it. On the two valid oracles the harness reports
both, so the bound can be calibrated against the W12 net-missing figure.

Writes one JSON line per part (header line first: commit, ``src/`` status)
with the exported area and the per-site units and mm².
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"

_ACC: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0])  # units, mm², unmeasured units


def _tri_area(tri, pts) -> float:
    a, b, c = (pts[i] for i in tri)
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    return 0.5 * math.sqrt((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + (ux * vy - uy * vx) ** 2)


def _points_for(frame, tris):
    need = max(max(t) for t in tris)
    f = frame
    for _ in range(4):
        if f is None:
            return None
        pts = f.f_locals.get("points")
        if isinstance(pts, (list, tuple)) and len(pts) > need and pts and len(pts[0]) == 3:
            return pts
        f = f.f_back
    return None


def _install() -> None:
    from catpart.geometry import composite, mesh

    original = mesh.EdgeGuard.admit
    rel = composite.PRIMARY_LOOP_AREA_REL

    def admit(self, tris):
        accepted = original(self, tris)
        if accepted or not tris:
            return accepted
        caller = sys._getframe(1)
        code = caller.f_code
        mod = Path(code.co_filename).name
        loc = caller.f_locals
        if mod == "composite.py" and code.co_name == "_e0b_dup_pin":
            site = "dup-pin-guard-refused"
        elif mod == "composite.py" and code.co_name == "_triangulate" and loc.get("rec_triangles") is tris:
            site = "extended-header-geometry-declined"
        elif mod == "composite.py" and code.co_name == "_triangulate":
            site = "t3-relaxed-refused"  # the second-pass relaxed loops
        elif mod == "composite.py" and code.co_name == "emit":
            # the primary seam (``_triangulate``'s ``emit`` closure)
            seam, area = loc.get("seam_area"), loc.get("area")
            if seam is None or area > rel * seam:
                return accepted  # the keep arm: not declined
            site = "primary-loop-manifold-skip"
        elif mod == "seebody_gp.py":
            site = "seebody-record-refused"
        elif mod == "face_gp.py":
            site = "face-gp-refused"
        else:
            site = f"other:{mod}:{code.co_name}:{caller.f_lineno}"
        acc = _ACC[site]
        acc[0] += 1
        pts = _points_for(caller, tris)
        if pts is None:
            acc[2] += 1
        else:
            acc[1] += sum(_tri_area(t, pts) for t in tris)
        return accepted

    mesh.EdgeGuard.admit = admit

    # The composite store decodes twice (seam off to measure the area,
    # then seam armed) and keeps one pass: the armed one, unless the
    # seam is declined and the seam-off emission is returned. Only the
    # kept pass's refusals are losses.
    decode = composite.decode_composite_store
    unset = composite._SEAM_UNSET

    def wrapped(*args, _seam_area=unset, **kwargs):
        if _seam_area is not unset:
            before = _snapshot()
            try:
                return decode(*args, _seam_area=_seam_area, **kwargs)
            finally:
                _PASSES.append((_seam_area is None, _delta(before)))
                _restore(before)
        outer_before = _snapshot()
        _PASSES.clear()
        result = decode(*args, **kwargs)
        info = result[3]
        passes = list(_PASSES)
        _PASSES.clear()
        if len(passes) == 2:
            keep = passes[0] if info.get("primary_loop_seam_declined") else passes[1]
        elif len(passes) == 1:
            keep = passes[0]
        else:
            keep = (None, {})
        _restore(outer_before)
        for site, (units, mm2, unmeasured) in keep[1].items():
            acc = _ACC[site]
            acc[0] += units
            acc[1] += mm2
            acc[2] += unmeasured
        return result

    composite.decode_composite_store = wrapped


_PASSES: list = []


def _snapshot() -> dict:
    return {k: list(v) for k, v in _ACC.items()}


def _delta(before: dict) -> dict:
    out = {}
    for k, v in _ACC.items():
        b = before.get(k, [0, 0.0, 0])
        d = (v[0] - b[0], v[1] - b[1], v[2] - b[2])
        if any(d):
            out[k] = d
    return out


def _restore(state: dict) -> None:
    _ACC.clear()
    for k, v in state.items():
        _ACC[k] = list(v)


def measure(job: tuple[str, str, str]) -> dict:
    sha, split, path = job
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import _export_data

    _ACC.clear()
    rec: dict = {"sha256": sha, "split": split}
    try:
        summary, vertices, triangles = _export_data(Path(path).read_bytes())
    except ExportError as exc:
        rec.update(ok=False, error_class=exc.error_class)
        return rec
    except Exception as exc:  # noqa: BLE001 - measurement boundary
        rec.update(ok=False, error_class=f"crash:{type(exc).__name__}")
        return rec
    exported = sum(_tri_area(t, vertices) for t in triangles)
    quality = summary.get("quality") or {}
    declined = {k: {"units": v[0], "mm2": round(v[1], 3), "unmeasured_units": v[2]} for k, v in _ACC.items()}
    # The primary seam reverts when it is declined (primary-loop-manifold-
    # declined: the pre-seam emission is returned unchanged), so its
    # refused slivers are not losses unless the summary counts them.
    if not quality.get("declined", {}).get(WARN_PRIMARY_SKIP) and "primary-loop-manifold-skip" in declined:
        declined["primary-loop-manifold-skip-reverted"] = declined.pop("primary-loop-manifold-skip")
    rec.update(
        ok=True,
        exported_mm2=round(exported, 3),
        declined=declined,
        unreconciled=_unreconciled(declined, quality),
        quality=quality,
    )
    return rec


WARN_PRIMARY_SKIP = "primary-loop-manifold-skip"

#: measured site -> (quality ``declined`` key, relation the units must hold).
_RECONCILE = {
    "primary-loop-manifold-skip": (WARN_PRIMARY_SKIP, "=="),
    "extended-header-geometry-declined": ("extended-header-geometry-declined", "=="),
    "dup-pin-guard-refused": ("curve-entry-loops-unexported", "<="),
    "t3-relaxed-refused": ("composite-relaxed-loops-declined", "<="),
    "seebody-record-refused": ("route-records-refused", "<="),
    "face-gp-refused": ("route-records-refused", "<="),
}


def _unreconciled(declined: dict, quality: dict) -> list[str]:
    """Sites whose measured units disagree with the summary's own count (a
    discarded decode attempt or a site the classifier misread). Those
    parts are reported, never folded into the distribution."""
    counts = quality.get("declined") or {}
    bad = []
    for site, block in declined.items():
        if site.endswith("-reverted"):
            continue
        rule = _RECONCILE.get(site)
        if rule is None:
            bad.append(site)
            continue
        key, rel = rule
        have = counts.get(key, 0)
        if (rel == "==" and block["units"] != have) or (rel == "<=" and block["units"] > have):
            bad.append(site)
    for key, rel in {v[0]: v[1] for v in _RECONCILE.values() if v[1] == "=="}.items():
        site = next(k for k, v in _RECONCILE.items() if v[0] == key)
        if counts.get(key) and site not in declined:
            bad.append(site)
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", type=Path, default=REPO_ROOT)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--files", type=Path, nargs="*")
    args = ap.parse_args()
    if args.files:
        jobs = [(str(p), "explicit", str(p)) for p in args.files]
    else:
        with MANIFEST.open(newline="", encoding="utf-8") as fh:
            jobs = [
                (r["sha256"], r["split"], str(args.corpus_root / r["local_path"]))
                for r in csv.DictReader(fh)
                if r["kind"] == "part"
            ]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "src"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()
    with args.out.open("w", encoding="utf-8") as out:
        out.write(json.dumps({"tool": "scripts/f_int.py", "commit": head, "src_dirty": bool(dirty), "parts": len(jobs)}) + "\n")
        with ProcessPoolExecutor(args.workers, initializer=_install) as pool:
            for rec in pool.map(measure, jobs, chunksize=1):
                out.write(json.dumps(rec) + "\n")
                out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
