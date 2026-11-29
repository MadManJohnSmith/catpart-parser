#!/usr/bin/env python3
"""W27 corpus hit-file A/B (read-only over the corpus).

For each named corpus part, run ``build_export`` in-process and record
(l2 status, failed_check, PLY sha256, sorted warning classes, triangle
count, degenerate count) into a CSV.  Run the script twice — once
against the BASE repo root (4b1f35d) and once against the HEAD worktree
— and join the rows on the path: the law's expected deltas are the
designed class flips (degenerate-triangles -> pass, or -> the next
failed check) and PLY identity on every part whose emission the law
does not re-route (the member filter never appends or removes an
emitted triangle).

Usage:
  python probe_w27_corpus_ab.py <repo-root> <out-csv> <file1> [file2 ...]

The named paths are corpus-relative (matched by suffix under
/home/alan/catpart-parser/corpus).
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


def main() -> int:
    repo_root = Path(sys.argv[1]).resolve()
    out_csv = Path(sys.argv[2]).resolve()
    names = sys.argv[3:]
    corpus = Path("/home/alan/catpart-parser/corpus")

    sys.path.insert(0, str(repo_root / "src"))
    from catpart.geometry.export import build_export

    rows = []
    tmp = tempfile.mkdtemp(prefix="w27-corpus-ab-")
    for name in names:
        hits = sorted(corpus.rglob(name))
        assert hits, f"not found: {name}"
        part = hits[0]
        ply = Path(tmp) / "out.ply"
        try:
            summary = build_export(part, ply)
        except Exception as exc:
            rows.append({
                "path": name, "status": "error",
                "failed_check": f"{type(exc).__name__}",
                "tris": "", "degen": "", "ply_sha256": "",
                "warning_classes": "",
            })
            continue
        data = ply.read_bytes()
        classes = ";".join(
            sorted({w.get("class", "?") for w in summary.get("warnings") or []})
        )
        mesh = summary.get("mesh") or {}
        # mirror the L2 gate order exactly (the bbox check is skipped:
        # the hit cohort's failing checks are empty-mesh / manifold /
        # degenerate only)
        if summary["vertex_count"] < 1 or summary["triangle_count"] < 1:
            status, check = "fail", "empty-mesh"
        elif not mesh.get("manifold"):
            status, check = "fail", "not-manifold"
        elif (summary.get("degenerate_triangle_count") or 0) > 0:
            status, check = "fail", "degenerate-triangles"
        else:
            status, check = "pass", ""
        rows.append({
            "path": name,
            "status": status,
            "failed_check": check,
            "tris": summary["triangle_count"],
            "degen": summary.get("degenerate_triangle_count") or 0,
            "ply_sha256": hashlib.sha256(data).hexdigest(),
            "warning_classes": classes,
        })
        print(f"{name}: {status}/{check} tris={rows[-1]['tris']}", flush=True)
    with open(out_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=OUT_FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"CSV: {out_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
