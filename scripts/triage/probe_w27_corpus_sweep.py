#!/usr/bin/env python3
"""W27 corpus sweep A/B (read-only over the corpus).

Sweep every corpus .CATPart under a size threshold (or the named files
--with, regardless of size) through ``build_export`` in one sequential
process and record (status, failed_check, tris, degen, PLY sha256,
sorted warning classes) into a CSV.  Run once against the BASE root
(4b1f35d, /tmp/w27-base) and once against the HEAD worktree, then join:
the W27 law's expected deltas are the designed class flips and the
re-routed emissions; every same-class row must carry an IDENTICAL PLY
sha256 (0 regressions) — a mismatch names a regression row.

Streaming/anti-OOM: one process, sequential exports, PLY to a temp dir
discarded per file; the sweep never holds two parts in memory.

Usage:
  python probe_w27_corpus_sweep.py <repo-root> <out-csv> [--max-mb N] [--with f1 ...]
"""

from __future__ import annotations

import csv
import hashlib
import sys
import tempfile
from pathlib import Path

OUT_FIELDS = [
    "path", "status", "failed_check", "tris", "degen", "ply_sha256",
    "warning_classes",
]

CORPUS = Path("/home/alan/catpart-parser/corpus")


def main() -> int:
    repo_root = Path(sys.argv[1]).resolve()
    out_csv = Path(sys.argv[2]).resolve()
    max_mb = float(sys.argv[sys.argv.index("--max-mb") + 1]) if "--max-mb" in sys.argv else None
    withs = sys.argv[sys.argv.index("--with") + 1:] if "--with" in sys.argv else []

    sys.path.insert(0, str(repo_root / "src"))
    from catpart.geometry.export import build_export

    parts = []
    for p in sorted(CORPUS.rglob("*.CATPart")):
        if max_mb is None or p.stat().st_size <= max_mb * 1e6:
            parts.append(p)
    extra = []
    for name in withs:
        hits = [p for p in sorted(CORPUS.rglob(name)) if p not in parts]
        extra.extend(hits)
    parts.extend(extra)
    print(f"sweep: {len(parts)} parts (root {repo_root})", flush=True)

    rows = []
    tmp = tempfile.mkdtemp(prefix="w27-sweep-")
    ply = Path(tmp) / "out.ply"
    for i, part in enumerate(parts, 1):
        rel = str(part.relative_to(CORPUS))
        try:
            summary = build_export(part, ply)
        except Exception as exc:
            rows.append({
                "path": rel, "status": "error",
                "failed_check": f"{type(exc).__name__}",
                "tris": "", "degen": "", "ply_sha256": "",
                "warning_classes": "",
            })
        else:
            data = ply.read_bytes()
            mesh = summary.get("mesh") or {}
            degen = summary.get("degenerate_triangle_count") or 0
            if summary["vertex_count"] < 1 or summary["triangle_count"] < 1:
                status, check = "fail", "empty-mesh"
            elif not mesh.get("manifold"):
                status, check = "fail", "not-manifold"
            elif degen > 0:
                status, check = "fail", "degenerate-triangles"
            else:
                status, check = "pass", ""
            classes = ";".join(
                sorted({w.get("class", "?") for w in summary.get("warnings") or []})
            )
            rows.append({
                "path": rel,
                "status": status,
                "failed_check": check,
                "tris": summary["triangle_count"],
                "degen": degen,
                "ply_sha256": hashlib.sha256(data).hexdigest(),
                "warning_classes": classes,
            })
        if i % 200 == 0:
            print(f"  {i}/{len(parts)}", flush=True)
    with open(out_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=OUT_FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"CSV: {out_csv}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
