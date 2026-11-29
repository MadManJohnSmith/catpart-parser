#!/usr/bin/env python3
"""W28 A/B sweep: the full export chain + fitness L2 gate over every
``kind=part`` manifest row, one CSV row per part (evidence note
``docs/evidence/2026-11-29-facegp-extra-variant.md``).

Run it twice — against a baseline checkout of ``origin/main`` and the
branch tree — and diff the two CSVs (per-row ``failed_check`` +
``triangle_count``).  The drive is ``_export_data`` + ``_score_export``
exactly as ``scripts/triage/w26_seebody_census.py``.  sha256 verified
per file; one file in memory at a time; ``ExportError`` classified
like the fitness runner.

Usage::

    python3 -I scripts/triage/w28_facegp_ab_sweep.py \
        --src /tmp/w28work/base --out /tmp/w28work/ab-base.csv
    python3 -I scripts/triage/w28_facegp_ab_sweep.py \
        --src . --out /tmp/w28work/ab-branch.csv
"""

import argparse
import csv
import gc
import hashlib
import json
import os
import sys
import time
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIELDS = [
    "sha16", "path", "split", "outcome", "failed_check", "vertices",
    "triangles", "seebody", "warning", "seconds", "detail",
]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--src", required=True,
        help="checkout root whose src/ tree the sweep imports",
    )
    parser.add_argument("--out", required=True)
    parser.add_argument(
        "--manifest", default=os.path.join(ROOT, "manifests/corpus-manifest.csv"),
    )
    parser.add_argument(
        "--report", default=None,
        help="optional accepted fitness report JSON; when given, the "
        "sweep also prints its per-class reconciliation against it",
    )
    args = parser.parse_args(argv)
    sys.path.insert(0, os.path.join(args.src, "src"))

    from catpart.fitness.runner import _score_export  # noqa: E402
    from catpart.geometry.errors import ExportError  # noqa: E402
    from catpart.geometry.export import _export_data  # noqa: E402

    rows = []
    with open(args.manifest, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["kind"] == "part":
                rows.append(row)
    print(f"parts: {len(rows)} src={args.src}")
    counts = Counter()
    sha_bad = 0
    started_all = time.time()
    with open(args.out, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        for i, mrow in enumerate(rows, 1):
            path = os.path.join(ROOT, mrow["local_path"])
            rec = {
                "sha16": mrow["sha256"][:16],
                "path": mrow["path"],
                "split": mrow["split"],
            }
            started = time.time()
            try:
                data = open(path, "rb").read()
                if hashlib.sha256(data).hexdigest() != mrow["sha256"]:
                    sha_bad += 1
                    rec.update(outcome="sha-mismatch",
                               failed_check="sha-mismatch")
                else:
                    summary, _vertices, _triangles = _export_data(data)
                    scored = _score_export(summary)
                    rec.update(
                        outcome="export",
                        failed_check=scored["failed_check"] or "pass",
                        vertices=summary["vertex_count"],
                        triangles=summary["triangle_count"],
                        seebody="seebody_gp" in summary,
                        warning=",".join(w["class"] for w in summary["warnings"]),
                    )
            except ExportError as exc:
                rec.update(outcome="error", failed_check=exc.error_class,
                           detail=exc.detail[:160])
            except Exception as exc:  # noqa: BLE001 - the sweep keeps going
                rec.update(outcome="crash", failed_check=type(exc).__name__,
                           detail=str(exc)[:160])
            rec["seconds"] = round(time.time() - started, 3)
            counts[rec["failed_check"]] = counts.get(rec["failed_check"], 0) + 1
            writer.writerow(rec)
            if i % 200 == 0:
                print(f"  ..{i}/{len(rows)} {time.time() - started_all:.0f}s",
                      flush=True)
            gc.collect()
    print("done", len(rows), f"{time.time() - started_all:.0f}s", dict(counts),
          "sha_bad", sha_bad, args.out)
    if args.report:
        report = json.load(open(args.report))
        want = Counter()
        for row in report["files"]:
            rec = row.get("l2") or {}
            key = rec.get("failed_check") or "pass"
            want[key] += 1
        print("report reconciliation:", dict(want))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
