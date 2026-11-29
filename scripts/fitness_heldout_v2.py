#!/usr/bin/env python3
"""Baseline B: one read-only measurement of held-out v2 (docs/design/heldout-v2.md).

Scores every ``split = heldout-v2`` row of ``manifests/heldout-v2-manifest.csv``
with the fitness runner's own seams:

- L1: :func:`catpart.fitness.runner._classify_file`;
- L2: :func:`catpart.geometry.export.build_export` followed by
  :func:`catpart.fitness.runner._score_export`, the same sanity gate as
  baseline A;
- the export summary's ``quality`` status.

The result is a separate series, ``fitness/heldout-v2/history.jsonl`` plus a
per-file report. It is never added to or compared with the baseline A history.

Read-only discipline: the script refuses to run when ``src/`` has uncommitted
changes or when any held-out file's sha256 differs from the frozen manifest,
and it writes no file under the corpus. Reserve rows are never opened.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

MANIFEST = REPO_ROOT / "manifests" / "heldout-v2-manifest.csv"
OUT_DIR = REPO_ROOT / "fitness" / "heldout-v2"


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", type=Path, required=True)
    args = ap.parse_args()

    if _git("status", "--porcelain", "--", "src", "manifests/heldout-v2-manifest.csv"):
        raise SystemExit("src/ or the frozen manifest has uncommitted changes: refusing to run")
    commit = _git("rev-parse", "HEAD")

    from catpart.fitness.runner import _classify_file, _score_export
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import build_export

    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "heldout-v2"]
    for r in rows:
        data = (args.corpus_root / r["local_path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != r["sha256"]:
            raise SystemExit(f"{r['local_path']}: sha256 differs from the frozen manifest")

    files = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, r in enumerate(rows):
            path = args.corpus_root / r["local_path"]
            l1, err, _doc = _classify_file(path)
            try:
                summary = build_export(path, Path(tmp) / f"{i}.ply")
                l2 = _score_export(summary)
                quality = (summary.get("quality") or {}).get("status")
            except ExportError as exc:
                l2 = {"status": "fail", "error_class": exc.error_class}
                quality = None
            except Exception as exc:  # noqa: BLE001 - classification boundary
                l2 = {"status": "fail", "error_class": f"export-crash:{type(exc).__name__}"}
                quality = None
            files.append({
                "sha256": r["sha256"], "owner": r["owner"], "repo": r["repo"], "band": r["band"],
                "detected_version": r["detected_version"], "l1": l1,
                "l2_status": l2["status"], "l2_error_class": l2.get("error_class"),
                "l2_failed_check": l2.get("failed_check"), "quality": quality,
            })

    n = len(files)
    l1_clean = sum(f["l1"] == "clean" for f in files)
    l2_pass = sum(f["l2_status"] == "pass" for f in files)
    by_band = collections.defaultdict(lambda: [0, 0])
    for f in files:
        by_band[f["band"]][0] += 1
        by_band[f["band"]][1] += f["l2_status"] == "pass"
    stamp = datetime.now(timezone.utc)
    run_id = stamp.strftime("%Y%m%dT%H%M%SZ") + "-" + commit[:6]
    row = {
        "series": "heldout-v2",
        "schema_version": 1,
        "run_id": run_id,
        "timestamp": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": commit,
        "manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "parts": n,
        "owners": len({f["owner"] for f in files}),
        "L1": {"clean": l1_clean, "total": n, "rate": l1_clean / n},
        "L2": {"pass": l2_pass, "total": n, "rate": l2_pass / n},
        "L2_by_band": {b: {"pass": p, "total": t} for b, (t, p) in sorted(by_band.items())},
        "L2_failures": dict(collections.Counter(f["l2_error_class"] or f["l2_failed_check"] for f in files if f["l2_status"] != "pass")),
        "quality": dict(collections.Counter(f["quality"] for f in files if f["l2_status"] == "pass")),
        "report": f"reports/{run_id}.json",
    }
    (OUT_DIR / "reports").mkdir(parents=True, exist_ok=True)
    (OUT_DIR / row["report"]).write_text(json.dumps({"row": row, "files": files}, indent=1) + "\n", encoding="utf-8")
    with (OUT_DIR / "history.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    print(json.dumps(row, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
