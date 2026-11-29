#!/usr/bin/env python3
"""Do the zero-adopter routes ever run? (honesty audit Phase 4 follow-up)

The laws registry lists five routes with 0 adopting parts on HEAD: the Fase 3
relist skip (#70; #72 tiebreak and L1.1 ride on it), the stage-15
unordered-triangle dedup, the W1-B multi-region decode and the T1/T2 point
grids. "0 adopters" was measured from the export warnings, and those are
emitted only when a route ADOPTS a change. This probe separates three
outcomes per route and part, without editing ``src/``:

- ``invoked``: the route's entry point ran;
- ``adopted``: the final summary carries the route's adoption counter;
- ``declined``: the route ran and its fail-closed arm kept the previous
  emission (its decline counter, or invoked and not adopted).

Entry points wrapped for one process: ``decode_composite_store`` called with
``_relist_skip=True`` (relist), ``_apply_unordered_dedup`` (dedup),
``_decode_multiregion`` (multi-region), ``grid.scan_part`` and
``grid._relaxed_triangles`` (grids). Writes JSONL (header line first: commit
and ``src/`` status) and prints the corpus tally.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))
MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"

_CALLS: collections.Counter = collections.Counter()


def _install() -> None:
    from catpart.geometry import composite, grid

    decode = composite.decode_composite_store

    def decode_wrapped(*args, **kwargs):
        if kwargs.get("_relist_skip"):
            _CALLS["relist"] += 1
        return decode(*args, **kwargs)

    composite.decode_composite_store = decode_wrapped

    dedup = composite._apply_unordered_dedup

    def dedup_wrapped(*args, **kwargs):
        _CALLS["dedup"] += 1
        return dedup(*args, **kwargs)

    composite._apply_unordered_dedup = dedup_wrapped

    multi = composite._decode_multiregion

    def multi_wrapped(*args, **kwargs):
        _CALLS["multiregion"] += 1
        out = multi(*args, **kwargs)
        if out[0] == "ok":
            _CALLS["multiregion-ok"] += 1
        return out

    composite._decode_multiregion = multi_wrapped

    scan = grid.scan_part

    def scan_wrapped(*args, **kwargs):
        _CALLS["grid-scan"] += 1
        out = scan(*args, **kwargs)
        if getattr(out, "has_candidates", False):
            _CALLS["grid-candidates"] += 1
        return out

    grid.scan_part = scan_wrapped
    # export imports grid's scan by module attribute or by name; cover both.
    from catpart.geometry import export

    if getattr(export, "scan_grid", None) is scan:
        export.scan_grid = scan_wrapped
    relaxed = grid._relaxed_triangles

    def relaxed_wrapped(*args, **kwargs):
        _CALLS["grid-relaxed"] += 1
        return relaxed(*args, **kwargs)

    grid._relaxed_triangles = relaxed_wrapped


def measure(job: tuple[str, str, str]) -> dict:
    sha, split, path = job
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import _export_data

    _CALLS.clear()
    rec: dict = {"sha256": sha, "split": split}
    try:
        summary, _v, _t = _export_data(Path(path).read_bytes())
        comp = summary.get("composite") or {}
        classes = {w["class"] for w in summary.get("warnings") or []}
        rec["ok"] = True
        rec["adopted"] = {
            "relist": bool(comp.get("primary_loop_relist_skips")),
            "dedup": bool(comp.get("unordered_dedup_dropped")),
            "multiregion": comp.get("stage") == "identity-multiregion",
            "grid": "point-grid-meshed" in classes,
        }
        rec["declined_counter"] = {
            "dedup": bool(comp.get("unordered_dedup_declined")),
            "multiregion": bool(comp.get("multiregion_declined")),
            "grid": "grid-candidates-refused" in classes,
        }
    except ExportError as exc:
        rec.update(ok=False, error_class=exc.error_class)
    except Exception as exc:  # noqa: BLE001 - measurement boundary
        rec.update(ok=False, error_class=f"crash:{type(exc).__name__}")
    rec["calls"] = dict(_CALLS)
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", type=Path, default=REPO_ROOT)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        jobs = [
            (r["sha256"], r["split"], str(args.corpus_root / r["local_path"]))
            for r in csv.DictReader(fh)
            if r["kind"] == "part"
        ]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "src"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()
    tally: dict = collections.defaultdict(collections.Counter)
    with args.out.open("w", encoding="utf-8") as out:
        out.write(json.dumps({"tool": "scripts/triage/p4_route_firings.py", "commit": head, "src_dirty": bool(dirty), "parts": len(jobs)}) + "\n")
        with ProcessPoolExecutor(args.workers, initializer=_install) as pool:
            for rec in pool.map(measure, jobs, chunksize=1):
                out.write(json.dumps(rec) + "\n")
                c = rec["calls"]
                for route, keys in {
                    "relist": ("relist",),
                    "dedup": ("dedup",),
                    "multiregion": ("multiregion",),
                    "grid": ("grid-candidates", "grid-relaxed"),
                }.items():
                    invoked = any(c.get(k) for k in keys)
                    adopted = rec.get("adopted", {}).get(route, False)
                    tally[route]["invoked"] += invoked
                    tally[route]["adopted"] += adopted
                    tally[route]["declined"] += invoked and not adopted
                tally["multiregion"]["reading-ok"] += bool(c.get("multiregion-ok"))
                tally["grid"]["scan-ran"] += bool(c.get("grid-scan"))
    print(json.dumps({k: dict(v) for k, v in tally.items()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
