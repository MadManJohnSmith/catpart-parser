#!/usr/bin/env python3
"""Python reference ≡ shipped WASM, including the viewer-only arrays
(honesty audit 2026-11-29, Phase 3.2).

``scripts/fidelity_run.py`` proves the Python reference equal to the
NATIVE Rust port (summary parsed-equal, PLY byte-identical). What the
browser renders comes from the wasm32 build, and two of its outputs were
never compared against anything: the summary's ``quality`` block (added
2026-11-29) is inside the summary, but the per-triangle native colors
(``triColors``, the compact see-body route) are not in the PLY at all.

This harness closes both on the shipped bundle (``site/viewer/pkg``,
checked byte-identical to ``port/pkg``): for every ``kind=part`` manifest
row it decodes the file in-process with the Python reference
(:func:`catpart.geometry.export._export_data`) and in node with the WASM
``decode_export`` (``scripts/wasm_parity_worker.mjs``) and compares

- the outcome: both export, or both fail with the same ``error_class``;
- the summary, parsed-equal (JSON numbers: the JS side has no int/float
  distinction, so ``1 == 1.0`` — the strict int/float check is the
  native harness's job);
- the vertex array as little-endian f32 and the triangle array as
  little-endian u32 (sha256), i.e. the exact buffers the viewer uploads;
- ``triColors``: the Python side's expected colors are the see-body
  scan's ``tri_colors`` (flat RGB, triangle order) when the summary
  carries the ``seebody_gp`` block — that route exports exactly the scan's
  triangles — and empty on every other route.

Any harness failure (worker death, unreadable output) is its own outcome
and never counts as a match. Local-only (ADR-0003): the corpus is not in
git. Writes a JSON report and prints the tally.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import mmap
import struct
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from catpart.geometry import seebody_gp  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.geometry.export import _export_data  # noqa: E402

MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"
WORKER = REPO_ROOT / "scripts" / "wasm_parity_worker.mjs"


def _sha(fmt: str, values) -> str:
    return hashlib.sha256(struct.pack(f"<{len(values)}{fmt}", *values)).hexdigest()


def python_row(path: Path) -> dict:
    with path.open("rb") as fh:
        data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    try:
        try:
            summary, vertices, triangles = _export_data(data)
        except ExportError as exc:
            return {"ok": False, "error_class": exc.error_class}
        colors: list[int] = []
        if "seebody_gp" in summary:
            scan = seebody_gp.scan_part(bytes(data))
            assert scan is not None and list(scan.triangles) == list(triangles), path
            colors = [c for rgb in scan.tri_colors for c in rgb]
    finally:
        data.close()
    flat_v = [c for v in vertices for c in v]
    flat_t = [i for t in triangles for i in t]
    return {
        "ok": True,
        "summary": json.loads(json.dumps(summary)),
        "vertices_sha": _sha("f", flat_v),
        "triangles_sha": _sha("I", flat_t),
        "tri_colors_sha": hashlib.sha256(bytes(colors)).hexdigest(),
        "tri_colors_len": len(colors),
    }


def compare(py: dict, wa: dict) -> str:
    if not py["ok"] or not wa["ok"]:
        if py["ok"] != wa["ok"]:
            return "outcome-mismatch"
        return "match" if py["error_class"] == wa["error_class"] else "error-class-mismatch"
    if py["summary"] != wa["summary"]:
        return "summary-mismatch"
    if py["vertices_sha"] != wa["vertices_sha"] or py["triangles_sha"] != wa["triangles_sha"]:
        return "mesh-mismatch"
    if py["tri_colors_len"] != wa["tri_colors_len"] or py["tri_colors_sha"] != wa["tri_colors_sha"]:
        return "tri-colors-mismatch"
    return "match"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", type=Path, default=REPO_ROOT, help="base of manifest local_path")
    ap.add_argument("--split", default="all", help="dev, held-out or all")
    ap.add_argument("--out", type=Path, required=True, help="JSON report path")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--files", type=Path, nargs="*", help="explicit parts instead of the manifest")
    args = ap.parse_args()

    pkg_a = (REPO_ROOT / "port" / "pkg" / "port_bg.wasm").read_bytes()
    pkg_b = (REPO_ROOT / "site" / "viewer" / "pkg" / "port_bg.wasm").read_bytes()
    if pkg_a != pkg_b:
        print("port/pkg and site/viewer/pkg differ: the shipped bundle is stale", file=sys.stderr)
        return 2

    if args.files:
        rows = [{"sha256": "", "split": "explicit", "local_path": str(p.resolve())} for p in args.files]
    else:
        with MANIFEST.open(newline="", encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if r["kind"] == "part"]
        if args.split != "all":
            rows = [r for r in rows if r["split"] == args.split]
    if args.limit:
        rows = rows[: args.limit]
    paths = [args.corpus_root / r["local_path"] for r in rows]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        print(f"{len(missing)} manifest parts are not on disk, e.g. {missing[0]}", file=sys.stderr)
        return 2

    worker = subprocess.Popen(
        ["node", str(WORKER)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    outcomes: Counter[str] = Counter()
    records = []
    started = time.time()
    for row, path in zip(rows, paths, strict=True):
        py = python_row(path)
        worker.stdin.write(str(path) + "\n")
        worker.stdin.flush()
        line = worker.stdout.readline()
        if not line:
            outcome, wa = "harness-worker-died", None
        else:
            wa = json.loads(line)
            outcome = compare(py, wa)
        outcomes[outcome] += 1
        rec = {
            "sha256": row["sha256"] or str(path),
            "split": row["split"],
            "outcome": outcome,
            "tri_colors_len": py.get("tri_colors_len", 0),
        }
        if outcome != "match":
            rec["python"] = {k: v for k, v in py.items() if k != "summary"}
            rec["wasm"] = None if wa is None else {k: v for k, v in wa.items() if k != "summary"}
        records.append(rec)
        if outcome == "harness-worker-died":
            break
    worker.stdin.close()
    worker.wait(timeout=60)

    report = {
        "tool": "scripts/wasm_parity.py",
        "split": args.split,
        "parts": len(rows),
        "compared": len(records),
        "outcomes": dict(outcomes),
        "parts_with_native_colors": sum(1 for r in records if r["tri_colors_len"]),
        "seconds": round(time.time() - started, 1),
        "records": records,
    }
    args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "records"}))
    return 0 if outcomes and set(outcomes) == {"match"} and len(records) == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
