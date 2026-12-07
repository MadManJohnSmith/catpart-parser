#!/usr/bin/env python3
"""Deterministic builder for the cp-08c revolution/B-spline evidence CSVs.

Inputs are the committed dyn-27 per-part taxonomy, the committed wave-5
parts CSV and the runtime JSONL of the cp-08c corpus runs.  The builder
recomputes the dev-only subset selection from the two committed CSVs, so
the documented population is not hand-copied.  Outputs:

* ``revolution-bspline-before-after.csv`` — one row per selected part
  with the wave-5 before status and the post-change after status;
* ``revolution-bspline-failure-classes.csv`` — after-failure classes
  aggregated per subset and overall;
* ``revolution-bspline-regression-sample.csv`` — the deterministic
  80-part previously-exact sample with its before/after status.

Usage::

    python scripts/triage/build_revolution_bspline_csvs.py \
      --revolution-jsonl RUN/revolution/parts.jsonl \
      --bspline-jsonl RUN/bspline/parts.jsonl \
      --regression-jsonl RUN/regression/parts.jsonl

The raw JSONL files stay under
``~/.local/state/catpart-parser/coding-plan/runs/cp-08c/`` and are not
committed.  Every count printed by ``--summary`` is a cell or arithmetic
over the emitted CSVs.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WAVE5 = _REPO_ROOT / "docs/evidence/data/exact-step-wave5-dev-parts.csv"
DEFAULT_DYN27 = _REPO_ROOT / "docs/evidence/data/unfitted-faces-per-part.csv"
DEFAULT_MANIFEST = _REPO_ROOT / "manifests/corpus-manifest.csv"
DEFAULT_OUT_DIR = _REPO_ROOT / "docs/evidence/data"

BEFORE_AFTER_COLUMNS = (
    "subset",
    "part_id",
    "family",
    "wave5_status",
    "before_exact",
    "after_status",
    "after_exact",
    "failure_class",
    "surfaces",
    "local_path",
)
CLASS_COLUMNS = (
    "subset",
    "failure_class",
    "count",
    "pct",
    "sample_part_ids",
)
REGRESSION_COLUMNS = (
    "stratum",
    "part_id",
    "wave5_status",
    "before_exact",
    "after_status",
    "after_exact",
    "failure_class",
    "surfaces",
    "local_path",
)

STRATA = ("planar", "cylinder", "cone", "sphere-torus")
SAMPLE_QUOTAS = {"planar": 20, "cylinder": 20, "cone": 20, "sphere-torus": 9}
SAMPLE_TOTAL = 80


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, columns: Sequence[str], rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(columns), lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in columns})


def _hash_key(prefix: str, part_id: str) -> str:
    return hashlib.sha256(f"{prefix}{part_id}".encode()).hexdigest()


def _stratum(row: dict[str, str]) -> str:
    def count(name: str) -> int:
        return int(row.get(name) or 0)

    if count("n_spheres") or count("n_tori"):
        return "sphere-torus"
    if count("n_cones"):
        return "cone"
    if count("n_faces") and count("n_planes") == count("n_faces"):
        return "planar"
    if count("n_cylinders"):
        return "cylinder"
    return "other"


def select_population(
    wave5_path: Path = DEFAULT_WAVE5,
    dyn27_path: Path = DEFAULT_DYN27,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    """Recompute the dev-only revolution/B-spline and regression populations."""
    wave5 = _read_csv(wave5_path)
    dyn27 = _read_csv(dyn27_path)
    manifest = _read_csv(manifest_path)
    wave5_by_id = {row["sha256"]: row for row in wave5}
    dev_manifest = {
        row["sha256"]: row
        for row in manifest
        if row.get("kind") == "part" and row.get("split") == "dev"
    }
    revolution: list[str] = []
    bspline: list[str] = []
    for row in dyn27:
        part_id = row.get("sha256", "")
        before = wave5_by_id.get(part_id)
        if before is None or before.get("status") == "exact_ok":
            continue
        if part_id not in dev_manifest:
            continue
        families = row.get("family_counts", "")
        if "revolution=" in families:
            revolution.append(part_id)
        if "bspline=" in families:
            bspline.append(part_id)
    revolution = sorted(set(revolution), key=lambda value: _hash_key("rev", value))
    bspline = sorted(set(bspline), key=lambda value: _hash_key("bs", value))
    union = sorted(set(revolution) | set(bspline))

    exact = [
        row
        for row in wave5
        if row.get("status") == "exact_ok" and row["sha256"] in dev_manifest
    ]
    by_stratum: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in exact:
        by_stratum[_stratum(row)].append(row)
    for key in by_stratum:
        by_stratum[key].sort(
            key=lambda row: _hash_key("reg", row["sha256"])
        )
    sample: list[dict[str, str]] = []
    for stratum in STRATA:
        sample.extend(by_stratum.get(stratum, [])[: SAMPLE_QUOTAS[stratum]])
    pools = {
        stratum: list(by_stratum.get(stratum, [])[SAMPLE_QUOTAS[stratum] :])
        for stratum in STRATA
    }
    while len(sample) < SAMPLE_TOTAL:
        progressed = False
        for stratum in STRATA:
            if pools[stratum] and len(sample) < SAMPLE_TOTAL:
                sample.append(pools[stratum].pop(0))
                progressed = True
        if not progressed:
            break
    order = {row["sha256"]: index for index, row in enumerate(manifest)}
    sample.sort(key=lambda row: order.get(row["sha256"], 1 << 30))
    return {
        "wave5": wave5_by_id,
        "manifest": dev_manifest,
        "revolution": revolution,
        "bspline": bspline,
        "union": union,
        "regression": [row["sha256"] for row in sample],
        "regression_strata": {
            row["sha256"]: _stratum(row) for row in sample
        },
    }


def _load_jsonl(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            part_id = str(row.get("part_id") or "")
            if part_id:
                rows[part_id] = row
    return rows


def _failure_class(row: dict[str, Any]) -> str:
    if row.get("status") == "exact_ok":
        return ""
    refusal = str(row.get("refusal") or "").strip()
    statuses = [str(value) for value in (row.get("occt_statuses") or [])]
    for status in statuses:
        if status.startswith("BRepCheck"):
            return status
    if refusal:
        text = refusal.splitlines()[0]
        for prefix in (
            "unsupported-surface",
            "export-failed",
            "fit-failed",
            "validation-failed",
            "topology-failed",
        ):
            if text.startswith(prefix):
                return text.split(":", 1)[0]
        if text.startswith("rule"):
            return text.split(":", 1)[0].split()[0]
        if text.startswith("corner-refit"):
            return text.split(":", 1)[0].split()[0]
        if text.startswith("BRepCheck"):
            return text.split(":", 1)[0].split()[0]
        if text.startswith("timeout"):
            return "timeout"
        return text.split(":", 1)[0].split()[0]
    for status in statuses:
        return status
    return str(row.get("status") or "unknown")


def _surfaces(row: dict[str, Any]) -> str:
    counts = row.get("by_surface") or {}
    return ";".join(
        f"{name}={int(counts[name])}" for name in sorted(counts)
    )


def _family_label(part_id: str, population: dict[str, Any]) -> str:
    in_rev = part_id in set(population["revolution"])
    in_bs = part_id in set(population["bspline"])
    if in_rev and in_bs:
        return "revolution+bspline"
    return "revolution" if in_rev else "bspline"


def _merged_after(
    part_id: str,
    revolution: dict[str, dict[str, Any]],
    bspline: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    return bspline.get(part_id) or revolution.get(part_id)


def build(
    *,
    revolution_jsonl: Path | None,
    bspline_jsonl: Path | None,
    regression_jsonl: Path | None,
    out_dir: Path = DEFAULT_OUT_DIR,
    wave5_path: Path = DEFAULT_WAVE5,
    dyn27_path: Path = DEFAULT_DYN27,
    manifest_path: Path = DEFAULT_MANIFEST,
    include_subsets: str = "all",
) -> dict[str, Any]:
    population = select_population(wave5_path, dyn27_path, manifest_path)
    revolution = _load_jsonl(revolution_jsonl)
    bspline = _load_jsonl(bspline_jsonl)
    regression = _load_jsonl(regression_jsonl)

    rows: list[dict[str, Any]] = []
    for part_id in population["union"]:
        label = _family_label(part_id, population)
        if include_subsets == "revolution" and "revolution" not in label:
            continue
        after = _merged_after(part_id, revolution, bspline)
        wave5 = population["wave5"][part_id]
        status = str(after.get("status")) if after else "not-run"
        exact = 1 if status == "exact_ok" else 0
        rows.append(
            {
                "subset": label,
                "part_id": part_id,
                "family": label,
                "wave5_status": wave5.get("status", ""),
                "before_exact": 1 if wave5.get("status") == "exact_ok" else 0,
                "after_status": status,
                "after_exact": exact,
                "failure_class": _failure_class(after) if after else "not-run",
                "surfaces": _surfaces(after) if after else "",
                "local_path": population["manifest"][part_id].get(
                    "local_path", ""
                ),
            }
        )

    by_subset: dict[str, Counter[str]] = defaultdict(Counter)
    samples: dict[tuple[str, str], list[str]] = defaultdict(list)
    for row in rows:
        subset = row["subset"]
        failure = row["failure_class"] or "(none)"
        by_subset[subset][failure] += 1
        if len(samples[(subset, failure)]) < 5:
            samples[(subset, failure)].append(row["part_id"])
    class_rows: list[dict[str, Any]] = []
    for subset in sorted(by_subset):
        total = sum(by_subset[subset].values())
        for failure, count in sorted(
            by_subset[subset].items(), key=lambda item: (-item[1], item[0])
        ):
            class_rows.append(
                {
                    "subset": subset,
                    "failure_class": failure,
                    "count": count,
                    "pct": f"{count / total * 100.0:.4f}" if total else "0.0000",
                    "sample_part_ids": ";".join(samples[(subset, failure)]),
                }
            )

    regression_rows: list[dict[str, Any]] = []
    for part_id in population["regression"]:
        after = regression.get(part_id)
        wave5 = population["wave5"][part_id]
        status = str(after.get("status")) if after else "not-run"
        regression_rows.append(
            {
                "stratum": population["regression_strata"][part_id],
                "part_id": part_id,
                "wave5_status": wave5.get("status", ""),
                "before_exact": 1 if wave5.get("status") == "exact_ok" else 0,
                "after_status": status,
                "after_exact": 1 if status == "exact_ok" else 0,
                "failure_class": _failure_class(after) if after else "not-run",
                "surfaces": _surfaces(after) if after else "",
                "local_path": population["manifest"][part_id].get(
                    "local_path", ""
                ),
            }
        )

    _write_csv(out_dir / "revolution-bspline-before-after.csv", BEFORE_AFTER_COLUMNS, rows)
    _write_csv(
        out_dir / "revolution-bspline-failure-classes.csv",
        CLASS_COLUMNS,
        class_rows,
    )
    _write_csv(
        out_dir / "revolution-bspline-regression-sample.csv",
        REGRESSION_COLUMNS,
        regression_rows,
    )

    def exact_count(subset: str) -> tuple[int, int]:
        selected = [row for row in rows if row["subset"] == subset]
        return sum(row["after_exact"] for row in selected), len(selected)

    summary = {
        "revolution": exact_count("revolution"),
        "bspline": exact_count("bspline"),
        "revolution+bspline": exact_count("revolution+bspline"),
        "union_exact": sum(row["after_exact"] for row in rows),
        "union_total": len(rows),
        "not_run": sum(1 for row in rows if row["after_status"] == "not-run"),
        "regression_exact": sum(row["after_exact"] for row in regression_rows),
        "regression_total": len(regression_rows),
        "regressions": sum(
            1
            for row in regression_rows
            if row["before_exact"] and not row["after_exact"]
        ),
        "failure_classes": total_class_counts(class_rows),
    }
    return {"rows": rows, "classes": class_rows, "regression": regression_rows, "summary": summary}


def total_class_counts(class_rows: Sequence[dict[str, Any]]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for row in class_rows:
        counts[str(row["failure_class"])] += int(row["count"])
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revolution-jsonl", type=Path)
    parser.add_argument("--bspline-jsonl", type=Path)
    parser.add_argument("--regression-jsonl", type=Path)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--wave5-parts", type=Path, default=DEFAULT_WAVE5)
    parser.add_argument("--dyn27-parts", type=Path, default=DEFAULT_DYN27)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--include-subsets",
        choices=("all", "revolution"),
        default="all",
        help="emit all revolution/B-spline rows or the revolution-only stage",
    )
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    result = build(
        revolution_jsonl=args.revolution_jsonl,
        bspline_jsonl=args.bspline_jsonl,
        regression_jsonl=args.regression_jsonl,
        out_dir=args.out_dir,
        wave5_path=args.wave5_parts,
        dyn27_path=args.dyn27_parts,
        manifest_path=args.manifest,
        include_subsets=args.include_subsets,
    )
    if args.summary:
        print(json.dumps(result["summary"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
