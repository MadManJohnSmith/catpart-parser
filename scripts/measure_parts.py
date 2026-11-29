#!/usr/bin/env python3
"""Per-part geometry measurement under a named ablation (honesty audit,
Phase 4).

For every ``kind=part`` manifest row (or ``--files``) this exports the part
in-process with the Python reference and records one JSON line: the export
outcome, triangle count, mesh area in mm², whether the mesh is closed, the
summary's ``quality`` block and its composite counters. ``--mode`` selects
what is switched off for the whole process. Nothing under ``src/`` is
edited, so each mode measures the same commit:

- ``baseline``: nothing switched off;
- ``dup-pin-off``: :func:`catpart.geometry.composite._e0b_dup_pin` replaced
  by the conservative rule, as in ``scripts/ablate_dup_pin.py``;
- ``t3-off``: the T3 relaxed families (``RELAXED_SHORT_MARKERS``,
  0x44/0x41) emptied. This is the base build of the 2026-11-20 T3 evidence.
- ``p1g-off``: the #64 P1g-escaped extended-header candidates
  (``EXTENDED_ESCAPED_TY_RE``/``_B4_RE``) never match.
- ``w4-0x50-off``: the W4 ``0x50`` counter-table flag of the face-GP route
  never matches.

The output is JSONL in manifest order, with a header line that records the
mode, the commit and ``git status`` of ``src/``.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"


def _apply(mode: str) -> None:
    from catpart.geometry import composite

    if mode == "dup-pin-off":

        def _no_weld(elements, points, written_rank, dropped, triangles):
            return {"triangles": [], "degenerate": 0, "split_skips": 0, "loops": 0, "refused": len(dropped)}

        composite._e0b_dup_pin = _no_weld
    elif mode == "t3-off":
        composite.RELAXED_SHORT_MARKERS = ()
    elif mode == "p1g-off":
        import re

        never = re.compile(rb"(?!)")
        composite.EXTENDED_ESCAPED_TY_RE = never
        composite.EXTENDED_ESCAPED_B4_RE = never
    elif mode == "w4-0x50-off":
        from catpart.geometry import face_gp

        face_gp.FLAG_COUNTER_TABLE = 0x1FF  # no byte equals it
    elif mode != "baseline":
        raise SystemExit(f"unknown mode {mode!r}")


def _area(vertices, triangles) -> float:
    import numpy as np

    if not triangles:
        return 0.0
    v = np.asarray(vertices, dtype=np.float64)
    t = np.asarray(triangles, dtype=np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    return float(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())


_MODE = "baseline"


def _init(mode: str) -> None:
    global _MODE
    _MODE = mode
    _apply(mode)


def measure(job: tuple[str, str, str]) -> dict:
    sha, split, path = job
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import _export_data

    rec: dict = {"sha256": sha, "split": split}
    try:
        data = Path(path).read_bytes()
        summary, vertices, triangles = _export_data(data)
    except ExportError as exc:
        rec.update(ok=False, error_class=exc.error_class)
        return rec
    except Exception as exc:  # noqa: BLE001 - measurement boundary
        rec.update(ok=False, error_class=f"crash:{type(exc).__name__}")
        return rec
    comp = summary.get("composite") or {}
    rec.update(
        ok=True,
        triangles=len(triangles),
        area_mm2=round(_area(vertices, triangles), 3),
        closed=summary["mesh"]["closed"],
        manifold=summary["mesh"]["manifold"],
        quality=summary.get("quality"),
        relaxed_loops_accepted=comp.get("relaxed_loops_accepted", 0),
        relaxed_loops_declined=comp.get("relaxed_loops_declined", 0),
    )
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mode", default="baseline", choices=("baseline", "dup-pin-off", "t3-off", "p1g-off", "w4-0x50-off"))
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
        out.write(json.dumps({"mode": args.mode, "commit": head, "src_dirty": bool(dirty), "parts": len(jobs)}) + "\n")
        with ProcessPoolExecutor(args.workers, initializer=_init, initargs=(args.mode,)) as pool:
            for rec in pool.map(measure, jobs, chunksize=1):
                out.write(json.dumps(rec) + "\n")
                out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
