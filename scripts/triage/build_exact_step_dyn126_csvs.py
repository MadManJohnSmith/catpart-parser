#!/usr/bin/env python3
"""Build the committed dyn-126 no-closed-shell rescue evidence family.

Inputs are the four incremental JSONLs from the A/B sample corpus run
(``cohort`` and ``regression`` populations, each with a ``before`` arm
using :func:`exact_step_emitter.emit_exact_step_no_rescue` and an
``after`` arm using the default rescue path).  The builder joins the two
arms per part, classifies the movement and re-emits only the cohort
sample to record the rescue metadata (cap count, closure steps) that the
corpus runner does not persist.

Outputs (deterministic, sorted by population then sha256):

* ``dyn-126-sample-parts.csv`` -- one row per sampled part.
* ``dyn-126-summary.csv`` -- population counts derived from that file.

Usage::

    python scripts/triage/build_exact_step_dyn126_csvs.py \
        --run-dir ~/.local/state/catpart-parser/coding-plan/runs/dyn-126 \
        --out-dir docs/evidence/data
"""

from __future__ import annotations

import argparse
import csv
import json
import signal
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
if str(TRIAGE) not in sys.path:
    sys.path.insert(0, str(TRIAGE))

import exact_step_corpus_run as corpus_run  # noqa: E402
import exact_step_emitter  # noqa: E402

DEFAULT_RUN_DIR = Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-126"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT_DIR = ROOT / "docs" / "evidence" / "data"

POPULATIONS = (
    ("cohort_no_closed_shell", "cohort"),
    ("regression_exact_ok", "regression"),
)

PART_COLUMNS = (
    "population",
    "sha256",
    "rel_path",
    "before_status",
    "before_primary_cause",
    "before_refusal",
    "after_status",
    "after_primary_cause",
    "after_refusal",
    "before_rule1_ok",
    "before_rule2_ok",
    "before_rule3_ok",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_n_solids",
    "after_rel_volume_err",
    "after_max_vertex_dist_mm",
    "after_volume_tol_rel",
    "outcome",
    "rescue_no_closed_shell",
    "rescue_planar_caps",
    "rescue_vertex_count",
    "rescue_triangle_count",
    "rescue_group_count",
    "rescue_closure_steps",
    "rescue_initial_detail",
)

CAUSE_COLUMNS = (
    "population",
    "phase",
    "status",
    "primary_cause",
    "count",
)

SUMMARY_COLUMNS = (
    "population",
    "sample_size",
    "before_exact",
    "after_exact",
    "gained_exact",
    "retained_exact",
    "lost_exact",
    "still_failing",
)


def _load_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                raise SystemExit(f"{path}:{line_number}: blank line")
            row = json.loads(line)
            part_id = str(row.get("part_id", ""))
            if not part_id:
                raise SystemExit(f"{path}:{line_number}: missing part_id")
            if part_id in rows:
                raise SystemExit(f"{path}:{line_number}: duplicate part_id {part_id}")
            if row.get("split") != "dev":
                raise SystemExit(f"{path}:{line_number}: non-dev row")
            rows[part_id] = row
    return rows


def _flag(value: Any) -> str:
    if value is True:
        return "yes"
    if value is False:
        return "no"
    return ""


def _number(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _outcome(before: str, after: str) -> str:
    if before == "exact_ok" and after == "exact_ok":
        return "retained_exact"
    if before != "exact_ok" and after == "exact_ok":
        return "gained_exact"
    if before == "exact_ok" and after != "exact_ok":
        return "lost_exact"
    return "still_failing"


def _probe_rescue(
    rel_path: str, corpus_root: Path, timeout_s: int = 120
) -> dict[str, str]:
    """Re-emit one cohort part and expose the rescue metadata.

    The re-emit is diagnostic only.  A wall-clock alarm keeps one very
    large part from blocking the builder; a timeout is recorded, never
    silently treated as a rescue.
    """

    def _expired(_signum, _frame):
        raise TimeoutError(f"probe exceeded {timeout_s}s")

    previous = signal.signal(signal.SIGALRM, _expired)
    signal.alarm(timeout_s)
    try:
        export, _vertices, _triangles = exact_step_emitter.emit_exact_step(
            corpus_root / rel_path
        )
    except Exception as exc:  # noqa: BLE001 - the evidence row records the defect
        return {
            "rescue_no_closed_shell": "",
            "rescue_planar_caps": "",
            "rescue_vertex_count": "",
            "rescue_triangle_count": "",
            "rescue_group_count": "",
            "rescue_closure_steps": f"probe-error:{type(exc).__name__}: {exc}",
            "rescue_initial_detail": "",
        }
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    metadata = export.metadata
    caps = metadata.get("shell_closure_planar_caps")
    steps = metadata.get("shell_closure_steps")
    return {
        "rescue_no_closed_shell": (
            "yes" if metadata.get("rescue_no_closed_shell") else ""
        ),
        "rescue_planar_caps": _number(caps),
        "rescue_vertex_count": _number(metadata.get("vertex_count")),
        "rescue_triangle_count": _number(metadata.get("triangle_count")),
        "rescue_group_count": _number(metadata.get("group_count")),
        "rescue_closure_steps": "|".join(str(step) for step in steps or ()),
        "rescue_initial_detail": str(metadata.get("rescue_initial_detail", "")),
    }


def build(
    run_dir: Path,
    out_dir: Path,
    corpus_root: Path,
    *,
    probe: bool = True,
) -> tuple[Path, Path]:
    arms: dict[str, dict[str, dict[str, Any]]] = {}
    for _population, stem in POPULATIONS:
        for arm in ("before", "after"):
            path = run_dir / f"{stem}-{arm}.jsonl"
            if not path.is_file():
                raise SystemExit(f"missing arm JSONL: {path}")
            arms[f"{stem}-{arm}"] = _load_jsonl(path)

    rows: list[dict[str, str]] = []
    for population, stem in POPULATIONS:
        before = arms[f"{stem}-before"]
        after = arms[f"{stem}-after"]
        if set(before) != set(after):
            only_before = sorted(set(before) - set(after))
            only_after = sorted(set(after) - set(before))
            raise SystemExit(
                f"{stem}: arm part sets differ; only-before={only_before[:3]} "
                f"only-after={only_after[:3]}"
            )
        for part_id in sorted(before):
            before_row = before[part_id]
            after_row = after[part_id]
            rel_path = str(before_row.get("rel_path", ""))
            if rel_path != str(after_row.get("rel_path", "")):
                raise SystemExit(f"{part_id}: arm rel_path differs")
            probe_row = (
                _probe_rescue(rel_path, corpus_root)
                if probe
                and stem == "cohort"
                and after_row.get("status") != "error"
                else {
                    "rescue_no_closed_shell": "",
                    "rescue_planar_caps": "",
                    "rescue_vertex_count": "",
                    "rescue_triangle_count": "",
                    "rescue_group_count": "",
                    "rescue_closure_steps": "",
                    "rescue_initial_detail": (
                        "probe-skipped:after-error"
                        if probe and stem == "cohort"
                        else ""
                    ),
                }
            )
            rows.append(
                {
                    "population": population,
                    "sha256": part_id,
                    "rel_path": rel_path,
                    "before_status": str(before_row.get("status", "")),
                    "before_primary_cause": corpus_run._primary_cause(before_row),
                    "before_refusal": str(before_row.get("refusal") or ""),
                    "after_status": str(after_row.get("status", "")),
                    "after_primary_cause": corpus_run._primary_cause(after_row),
                    "after_refusal": str(after_row.get("refusal") or ""),
                    "before_rule1_ok": _flag(before_row.get("rule1_ok")),
                    "before_rule2_ok": _flag(before_row.get("rule2_ok")),
                    "before_rule3_ok": _flag(before_row.get("rule3_ok")),
                    "after_rule1_ok": _flag(after_row.get("rule1_ok")),
                    "after_rule2_ok": _flag(after_row.get("rule2_ok")),
                    "after_rule3_ok": _flag(after_row.get("rule3_ok")),
                    "after_n_solids": _number(after_row.get("n_solids")),
                    "after_rel_volume_err": _number(after_row.get("rel_volume_err")),
                    "after_max_vertex_dist_mm": _number(
                        after_row.get("max_vertex_dist_mm")
                    ),
                    "after_volume_tol_rel": _number(after_row.get("volume_tol_rel")),
                    "outcome": _outcome(
                        str(before_row.get("status", "")),
                        str(after_row.get("status", "")),
                    ),
                    **probe_row,
                }
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    parts_path = out_dir / "dyn-126-sample-parts.csv"
    with parts_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=PART_COLUMNS, lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)

    cause_rows: list[dict[str, str]] = []
    for population, _stem in POPULATIONS:
        selected = [row for row in rows if row["population"] == population]
        for phase in ("before", "after"):
            counts: dict[tuple[str, str], int] = {}
            for row in selected:
                key = (row[f"{phase}_status"], row[f"{phase}_primary_cause"])
                counts[key] = counts.get(key, 0) + 1
            for (status, cause), count in sorted(counts.items()):
                cause_rows.append(
                    {
                        "population": population,
                        "phase": phase,
                        "status": status,
                        "primary_cause": cause,
                        "count": str(count),
                    }
                )
    causes_path = out_dir / "dyn-126-causes.csv"
    with causes_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=CAUSE_COLUMNS, lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(cause_rows)

    summary_rows: list[dict[str, str]] = []
    for population, _stem in POPULATIONS:
        selected = [row for row in rows if row["population"] == population]
        summary_rows.append(
            {
                "population": population,
                "sample_size": str(len(selected)),
                "before_exact": str(
                    sum(row["before_status"] == "exact_ok" for row in selected)
                ),
                "after_exact": str(
                    sum(row["after_status"] == "exact_ok" for row in selected)
                ),
                "gained_exact": str(
                    sum(row["outcome"] == "gained_exact" for row in selected)
                ),
                "retained_exact": str(
                    sum(row["outcome"] == "retained_exact" for row in selected)
                ),
                "lost_exact": str(
                    sum(row["outcome"] == "lost_exact" for row in selected)
                ),
                "still_failing": str(
                    sum(row["outcome"] == "still_failing" for row in selected)
                ),
            }
        )
    summary_path = out_dir / "dyn-126-summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=SUMMARY_COLUMNS, lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(summary_rows)
    return parts_path, summary_path, causes_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument(
        "--no-probe",
        action="store_true",
        help="skip the rescue-metadata re-emit (leaves those cells empty)",
    )
    args = parser.parse_args(argv)
    parts, summary, causes = build(
        args.run_dir.expanduser().resolve(),
        args.out_dir.expanduser().resolve(),
        args.corpus_root.expanduser().resolve(),
        probe=not args.no_probe,
    )
    print(parts)
    print(summary)
    print(causes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
