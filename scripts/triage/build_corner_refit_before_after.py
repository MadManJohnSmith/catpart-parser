#!/usr/bin/env python3
"""Build the corner-refit before/after CSV from the pilot and dyn-18 runs.

Inputs (arguments, defaults in the repo/runtime layout):

* ``--pilot-parts``: the committed cp-07c per-part CSV
  (``docs/evidence/data/exact-step-wave3-pilot-parts.csv``);
* ``--after-jsonl``: the dyn-18 corpus-runner JSONL
  (``~/.local/state/catpart-parser/coding-plan/runs/dyn-18/pilot-after.jsonl``);
* ``--out``: ``docs/evidence/data/corner-refit-before-after.csv``.

One row per pilot part (all 477, so the 477-part exact-valid count is
derivable from the committed CSV).  ``pilot_cohort`` separates the 185
``corner-refit-exceeded`` rows from everything else.  The pilot JSONL is
not needed: every ``before_*`` cell is a committed pilot CSV cell.

Usage::

    python scripts/triage/build_corner_refit_before_after.py \
        --after-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-18/pilot-after.jsonl
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PILOT = _REPO_ROOT / "docs/evidence/data/exact-step-wave3-pilot-parts.csv"
DEFAULT_AFTER = Path(
    "~/.local/state/catpart-parser/coding-plan/runs/dyn-18/pilot-after.jsonl"
).expanduser()
DEFAULT_OUT = _REPO_ROOT / "docs/evidence/data/corner-refit-before-after.csv"

COLUMNS = [
    "sha256",
    "ceiling_class",
    "local_path",
    "pilot_cohort",
    "before_status",
    "before_primary_cause",
    "after_status",
    "after_primary_cause",
    "after_refusal",
    "after_n_faces",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_max_vertex_dist_mm",
    "after_rel_volume_err",
    "recovered",
]


def _after_cause(row: dict[str, object]) -> str:
    """The runner's primary-cause mapping (cp-07b), applied post hoc."""
    status = str(row.get("status") or "error")
    refusal = row.get("refusal")
    if status == "emitter_refused":
        return str(refusal or "unknown-refusal")
    if status == "error":
        return str(refusal or "unknown-error").split(":", 1)[0].strip()
    if status == "exact_ok":
        return "exact_ok"
    statuses = row.get("occt_statuses") or []
    if statuses:
        return str(statuses[0])
    if refusal:
        text = str(refusal)
        for prefix in ("rule1", "rule2", "rule3", "worker"):
            if text.startswith(prefix):
                return prefix
        return text
    for rule in ("rule1_ok", "rule2_ok", "rule3_ok"):
        if row.get(rule) is False:
            return rule.removesuffix("_ok")
    return "unknown"


def _format(value: object) -> object:
    if value is None:
        return ""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        return f"{value:.9g}"
    return value


def build(pilot_parts: Path, after_jsonl: Path, out_csv: Path) -> int:
    with pilot_parts.open(newline="", encoding="utf-8") as handle:
        before_rows = list(csv.DictReader(handle))
    after: dict[str, dict[str, object]] = {}
    with after_jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            after[str(row["part_id"])] = row
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    recovered = 0
    exact_after = 0
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for before in before_rows:
            sha = before["sha256"]
            row = after.get(sha)
            after_status = str(row.get("status")) if row else "missing"
            after_cause = _after_cause(row) if row else "missing"
            if after_status == "exact_ok":
                exact_after += 1
            was_exact = before["status"] == "exact_ok"
            is_exact = after_status == "exact_ok"
            if is_exact and not was_exact:
                recovered += 1
            writer.writerow(
                {
                    "sha256": sha,
                    "ceiling_class": before["ceiling_class"],
                    "local_path": before["local_path"],
                    "pilot_cohort": before["primary_cause"],
                    "before_status": before["status"],
                    "before_primary_cause": before["primary_cause"],
                    "after_status": after_status,
                    "after_primary_cause": after_cause,
                    "after_refusal": _format(row.get("refusal") if row else None),
                    "after_n_faces": _format(row.get("n_faces") if row else None),
                    "after_rule1_ok": _format(row.get("rule1_ok") if row else None),
                    "after_rule2_ok": _format(row.get("rule2_ok") if row else None),
                    "after_rule3_ok": _format(row.get("rule3_ok") if row else None),
                    "after_max_vertex_dist_mm": _format(
                        row.get("max_vertex_dist_mm") if row else None
                    ),
                    "after_rel_volume_err": _format(
                        row.get("rel_volume_err") if row else None
                    ),
                    "recovered": int(is_exact and not was_exact),
                }
            )
    print(
        f"wrote {len(before_rows)} rows ({recovered} recovered, "
        f"{exact_after} exact-valid after) to {out_csv}",
        file=sys.stderr,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot-parts", type=Path, default=DEFAULT_PILOT)
    parser.add_argument("--after-jsonl", type=Path, default=DEFAULT_AFTER)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    return build(args.pilot_parts, args.after_jsonl, args.out)


if __name__ == "__main__":
    sys.exit(main())
