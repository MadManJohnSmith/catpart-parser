#!/usr/bin/env python3
"""L2 pass-rate by writer version and export quality (audit improvement 2).

Builds the "L2 by version and quality" table proposed by
``docs/evidence/audit-honesty.md`` (§5 draft table, "MEJORAS OPCIONALES" #2)
from committed fitness data only: one run report
(``fitness/reports/<run>.json``) plus its aggregate block for cross-checks.
No corpus access.

Quality taxonomy is the exporter's committed ``quality_block``
(``src/catpart/geometry/export.py``):

- **partial** — the export carries a declined-class warning
  (``QUALITY_DECLINED_CLASSES``): geometry existed but was not exported.
- **inferred** — the pass uses the dup-pin weld or the candidate
  point-grid connectivity.
- **complete** — neither. Filter-class warnings are explicitly *not* loss
  ("degenerate-member filters drop zero-area members only", export.py) and
  route notices (open-shell, unused-pool-vertices, seebody/bagrep meshed,
  bspline-tessellated) change nothing.

Reports written before the runner persisted the per-file ``quality`` block
derive the status from the warnings the report does carry, mirroring the
exporter's status precedence (partial+inferred > partial > inferred >
complete). The summary route counters the exporter folds into ``declined``
(seebody/bagrep/surface guard refusals, composite blocks) are not in the
report, so a few parts may derive ``complete`` where the exporter's own
block says ``partial`` — exact once reports carry ``quality``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

#: Committed exporter taxonomy, ``src/catpart/geometry/export.py``.
DECLINED_CLASSES = (
    "curve-entry-loops-unexported",
    "extended-header-geometry-declined",
    "primary-loop-manifold-skip",
    "grid-candidates-refused",
)
#: dup-pin weld (U4-D) and the candidate point-grid connectivity.
INFERRED_CLASSES = (
    "curve-entry-loops-exported-dup-pin",
    "point-grid-meshed",
)

#: Version bucket: the R number of the CNEXTINFOS release token; everything
#: else is the audit's "sin marcador (pre-R15)" row. R25 and above share a
#: row (audit §3.1 groups R25/R26/R28/R32).
VERSION_RE = re.compile(r"^V5R(\d+)SP")
UNKNOWN_LABEL = "unknown (no version marker)"
HIGH_VERSION_MIN = 25


def bucket(version: str | None) -> str:
    match = VERSION_RE.match(version or "")
    if not match:
        return UNKNOWN_LABEL
    return f"R{int(match.group(1))}" if int(match.group(1)) < HIGH_VERSION_MIN else f"R{HIGH_VERSION_MIN}+"


def row_label(bucketed: str) -> str:
    if bucketed == UNKNOWN_LABEL:
        return f"{bucketed}; pre-R15 per audit §3.1"
    return bucketed


def derived_status(l2: dict) -> str:
    """The exporter's status precedence from the report's warnings alone."""
    classes = {warning["class"] for warning in (l2.get("warnings") or [])}
    declined = any(cls in classes for cls in DECLINED_CLASSES)
    inferred = any(cls in classes for cls in INFERRED_CLASSES)
    if declined and inferred:
        return "partial+inferred"
    if declined:
        return "partial"
    if inferred:
        return "inferred"
    return "complete"


def quality_status(l2: dict) -> str:
    """Authoritative exporter block when the report carries it, else derived."""
    quality = l2.get("quality")
    if isinstance(quality, dict) and quality.get("status"):
        return quality["status"]
    return derived_status(l2)


def newest_accepted_report() -> Path:
    reports = sorted((REPO_ROOT / "fitness" / "reports").glob("*.json"))
    accepted = []
    for path in reports:
        if json.loads(path.read_text(encoding="utf-8")).get("accepted"):
            accepted.append(path)
    if not accepted:
        raise SystemExit("no accepted report under fitness/reports/")
    return accepted[-1]


def build_table(report: dict) -> tuple[str, dict]:
    counts: dict[tuple[str, str], dict[str, int]] = {}
    for record in report["files"]:
        l2 = record.get("l2")
        if not l2:
            continue  # the L2 population: kind=part rows only
        key = (bucket(record.get("detected_version")), record["split"])
        cell = counts.setdefault(
            key,
            {"parts": 0, "pass": 0, "fail": 0, "complete": 0, "partial": 0,
             "inferred": 0, "partial+inferred": 0},
        )
        cell["parts"] += 1
        cell[l2["status"]] += 1
        if l2["status"] == "pass":
            cell[quality_status(l2)] += 1

    for split, aggregate in report["splits"].items():
        parts = sum(cell["parts"] for (bkt, spl), cell in counts.items() if spl == split)
        passed = sum(cell["pass"] for (bkt, spl), cell in counts.items() if spl == split)
        if parts != aggregate["l2"]["parts"] or passed != aggregate["l2"]["pass"]:
            raise SystemExit(
                f"cross-check failed for split {split!r}: "
                f"table parts {parts}/{aggregate['l2']['parts']}, "
                f"pass {passed}/{aggregate['l2']['pass']}"
            )

    buckets = sorted({bkt for bkt, _ in counts}, key=_bucket_sort)
    splits = sorted({split for _, split in counts})
    lines = [
        "| Version | Split | L2 parts | pass | complete | partial | inferred | partial+inferred |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for bkt in buckets:
        for split in splits:
            cell = counts.get((bkt, split))
            if not cell:
                continue
            lines.append(
                f"| {row_label(bkt)} | {split} | {cell['parts']} | {cell['pass']} "
                f"| {cell['complete']} | {cell['partial']} | {cell['inferred']} "
                f"| {cell['partial+inferred']} |"
            )
    return "\n".join(lines), counts


def _bucket_sort(bkt: str) -> tuple[int, str]:
    if bkt == UNKNOWN_LABEL:
        return (0, "")
    match = re.match(r"R(\d+)", bkt)
    return (1, f"{int(match.group(1)):02d}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", type=Path, default=None,
                        help="fitness report JSON (default: newest accepted)")
    parser.add_argument("--out", type=Path, default=None,
                        help="write the markdown table here (default stdout)")
    args = parser.parse_args()

    path = args.report or newest_accepted_report()
    report = json.loads(path.read_text(encoding="utf-8"))
    table, counts = build_table(report)

    resolved = path.resolve()
    try:
        shown = resolved.relative_to(REPO_ROOT)
    except ValueError:
        shown = resolved  # report outside the repo: show the absolute path
    header = (
        f"<!-- generated by scripts/l2_by_version_quality.py --report {shown} "
        f"-->\n<!-- run {report['run_id']} ({report['timestamp']}), accepted={report['accepted']}, "
        f"corpus_digest={report['corpus_digest'][:12]}… -->"
    )
    text = f"{header}\n{table}\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        print(text, end="")
    print(json.dumps({f"{bkt}|{split}": cell for (bkt, split), cell in sorted(counts.items())},
                     indent=2, sort_keys=True), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
