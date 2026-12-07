#!/usr/bin/env python3
"""Build the cp-07e wave-4 full-dev CSVs from a runner JSONL.

Inputs (never committed):

* the corpus runner's runtime JSONL (``--jsonl``), one row per attempted
  ``split == "dev"`` part;
* the cp-03 H1 per-part census JSONL (``--h1-census``) that generated the
  committed ``exact-step-h1-ceiling.csv`` — the per-part source of the
  pre-registered ceiling band.

Committed inputs used for the comparison columns:

* ``manifests/corpus-manifest.csv`` (the 1,381 ``dev`` part rows);
* ``docs/evidence/data/exact-step-wave3-pilot-parts.csv`` (the 477-part
  wave-3 pilot, before dyn-18);
* ``docs/evidence/data/corner-refit-before-after.csv`` (the same 477
  parts after dyn-18).

Outputs (committed):

* ``exact-step-wave4-dev-parts.csv`` — one row per ``dev`` part;
* ``exact-step-wave4-dev-taxonomy.csv`` — the runner taxonomy over the
  same JSONL;
* ``exact-step-wave4-dev-summary.csv`` — the explicit denominator table.

The builder is deterministic: manifest order, fixed headers, fixed
number formatting.  Arithmetic/hygiene checks live in
``check_exact_step_wave4_csvs.py``.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_H1_CENSUS = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "exact-step"
    / "h1_dev_census.jsonl"
)
DEFAULT_PILOT = DATA / "exact-step-wave3-pilot-parts.csv"
DEFAULT_DYN18 = DATA / "corner-refit-before-after.csv"
DEFAULT_OUT_PARTS = DATA / "exact-step-wave4-dev-parts.csv"
DEFAULT_OUT_TAXONOMY = DATA / "exact-step-wave4-dev-taxonomy.csv"
DEFAULT_OUT_SUMMARY = DATA / "exact-step-wave4-dev-summary.csv"

PARTS_HEADER = (
    "sha256",
    "ceiling_class",
    "h1_status",
    "h1_closed",
    "closed_shells",
    "open_shell_rescue",
    "pilot_slice",
    "status",
    "primary_cause",
    "occt_statuses",
    "n_solids",
    "n_faces",
    "n_planes",
    "n_cylinders",
    "n_other_surfaces",
    "n_decoded",
    "n_fitted",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "emit_ms",
    "validate_ms",
    "refusal",
    "pilot_status",
    "pilot_cause",
    "dyn18_after_status",
    "local_path",
)
TAXONOMY_HEADER = ("status", "primary_cause", "count", "pct", "sample_part_ids")
SUMMARY_HEADER = (
    "row",
    "denominator",
    "attempted",
    "exact_ok",
    "pct",
    "definition",
)

STATUSES = ("exact_ok", "emitter_refused", "validation_failed", "error")
CEILING_BANDS = (
    "planar_only",
    "planar_cyl",
    "unfit_with_bspline_bytes",
    "unfit_other",
)
NO_SHELL_CLASS = "no_closed_shell"
PILOT_BANDS = ("planar_only", "planar_cyl")
TAXONOMY_SAMPLE_LIMIT = 5


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _blank(value: Any) -> str:
    return "" if value is None else str(value)


def _flag(value: Any) -> str:
    if value is None:
        return ""
    return "1" if value else "0"


def _single_line(value: Any) -> str:
    """Keep refusals CSV-cell friendly without changing their leading label."""
    if value is None:
        return ""
    return " ".join(str(value).replace("\r", "\n").split("\n")).strip()


def primary_cause(row: dict[str, Any]) -> str:
    """The runner's documented ``_primary_cause`` priority, re-implemented.

    Kept literal on purpose: a change in the runner taxonomy must be
    mirrored here and in the checker.
    """
    status = row.get("status", "error")
    refusal = row.get("refusal")
    if status == "emitter_refused":
        return str(refusal or "unknown-refusal")
    if status == "error":
        message = str(refusal or "unknown-error")
        return message.split(":", 1)[0].strip() or "unknown-error"
    statuses = row.get("occt_statuses") or []
    if statuses:
        return str(statuses[0])
    if refusal:
        text = str(refusal)
        if text.startswith("read failed"):
            return "read_failed"
        for prefix in ("rule1", "rule2", "rule3", "worker"):
            if text.startswith(prefix):
                return prefix
        return text
    if row.get("rule1_ok") is False:
        return "rule1"
    if row.get("rule2_ok") is False:
        return "rule2"
    if row.get("rule3_ok") is False:
        return "rule3"
    return status


def part_row(
    item: dict[str, str],
    h1: dict[str, Any],
    run: dict[str, Any],
    pilot: dict[str, str] | None,
    dyn18: dict[str, str] | None,
) -> dict[str, str]:
    by_surface = dict(run.get("by_surface") or {})
    by_provenance = dict(run.get("by_provenance") or {})
    n_planes = int(by_surface.get("PLANE", 0))
    n_cylinders = int(by_surface.get("CYLINDRICAL_SURFACE", 0))
    n_other = sum(
        int(count)
        for entity, count in by_surface.items()
        if entity not in ("PLANE", "CYLINDRICAL_SURFACE")
    )
    closed_shells = int(h1.get("closed_shells") or 0)
    ceiling_class = (h1.get("ceiling_class") or "").strip() or NO_SHELL_CLASS
    closed = bool(h1.get("closed"))
    return {
        "sha256": item["sha256"],
        "ceiling_class": ceiling_class,
        "h1_status": _blank(h1.get("status")),
        "h1_closed": _flag(closed),
        "closed_shells": str(closed_shells),
        "open_shell_rescue": _flag((not closed) and closed_shells > 0),
        "pilot_slice": _flag(ceiling_class in PILOT_BANDS),
        "status": _blank(run.get("status")),
        "primary_cause": primary_cause(run),
        "occt_statuses": ";".join(str(s) for s in (run.get("occt_statuses") or [])),
        "n_solids": _blank(run.get("n_solids")),
        "n_faces": _blank(run.get("n_faces")),
        "n_planes": str(n_planes),
        "n_cylinders": str(n_cylinders),
        "n_other_surfaces": str(n_other),
        "n_decoded": str(int(by_provenance.get("decoded", 0))),
        "n_fitted": str(int(by_provenance.get("fitted", 0))),
        "rule1_ok": _flag(run.get("rule1_ok")),
        "rule2_ok": _flag(run.get("rule2_ok")),
        "rule3_ok": _flag(run.get("rule3_ok")),
        "emit_ms": _blank(run.get("emit_ms")),
        "validate_ms": _blank(run.get("validate_ms")),
        "refusal": _single_line(run.get("refusal")),
        "pilot_status": _blank(pilot.get("status")) if pilot else "",
        "pilot_cause": _blank(pilot.get("primary_cause")) if pilot else "",
        "dyn18_after_status": _blank(dyn18.get("after_status")) if dyn18 else "",
        "local_path": item["local_path"],
    }


def taxonomy_rows(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    total = len(parts)
    counts: Counter[tuple[str, str]] = Counter()
    samples: dict[tuple[str, str], list[str]] = {}
    for row in parts:
        key = (row["status"], row["primary_cause"])
        counts[key] += 1
        bucket = samples.setdefault(key, [])
        if len(bucket) < TAXONOMY_SAMPLE_LIMIT:
            bucket.append(row["sha256"])
    ordered = sorted(
        counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1])
    )
    return [
        {
            "status": status,
            "primary_cause": cause,
            "count": str(count),
            "pct": f"{count / total * 100.0:.4f}" if total else "0.0000",
            "sample_part_ids": ";".join(samples[(status, cause)]),
        }
        for (status, cause), count in ordered
    ]


def _population_row(
    name: str,
    rows: Iterable[dict[str, str]],
    definition: str,
) -> dict[str, str]:
    selected = list(rows)
    attempted = len(selected)
    exact = sum(1 for row in selected if row["status"] == "exact_ok")
    return {
        "row": name,
        "denominator": str(attempted),
        "attempted": str(attempted),
        "exact_ok": str(exact),
        "pct": f"{exact / attempted * 100.0:.4f}" if attempted else "0.0000",
        "definition": definition,
    }


def summary_rows(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    rows = [
        _population_row(
            "all_dev_parts",
            parts,
            "all manifest rows with split=dev and kind=part",
        ),
        _population_row(
            "h1_closed_shell_population",
            (row for row in parts if row["ceiling_class"] != NO_SHELL_CLASS),
            "dev parts with >=1 closed manifold shell (cp-03 dev_total)",
        ),
        _population_row(
            "pilot_planar_ceiling_slice",
            (row for row in parts if row["pilot_slice"] == "1"),
            "cp-07c 477-part pilot slice (planar_only + planar_cyl)",
        ),
    ]
    for band in CEILING_BANDS:
        rows.append(
            _population_row(
                f"band_{band}",
                (row for row in parts if row["ceiling_class"] == band),
                f"cp-03 ceiling band {band}",
            )
        )
    rows.append(
        _population_row(
            "band_no_closed_shell",
            (row for row in parts if row["ceiling_class"] == NO_SHELL_CLASS),
            "dev parts with no closed manifold shell (incl. H1 export errors)",
        )
    )
    rows.append(
        _population_row(
            "open_shell_rescue_candidates",
            (row for row in parts if row["open_shell_rescue"] == "1"),
            "open-mesh dev parts contributing >=1 closed component (cp-03 rescued)",
        )
    )
    rows.append(
        _population_row(
            "h1_export_errors",
            (row for row in parts if row["h1_status"] == "error"),
            "dev parts whose cp-03 H1 census export failed",
        )
    )
    return rows


def write_csv(path: Path, header: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow([row.get(column, "") for column in header])


def build(
    *,
    jsonl: Path,
    manifest: Path,
    h1_census: Path,
    pilot_parts: Path,
    dyn18_before_after: Path,
    out_parts: Path,
    out_taxonomy: Path,
    out_summary: Path,
) -> dict[str, int]:
    manifest_rows = [
        row
        for row in read_csv_rows(manifest)
        if row.get("split") == "dev" and row.get("kind") == "part"
    ]
    h1_by_path = {str(row.get("path")): row for row in read_jsonl(h1_census)}
    run_by_id = {str(row["part_id"]): row for row in read_jsonl(jsonl)}
    pilot_by_id = {row["sha256"]: row for row in read_csv_rows(pilot_parts)}
    dyn18_by_id = {row["sha256"]: row for row in read_csv_rows(dyn18_before_after)}

    parts: list[dict[str, str]] = []
    for item in manifest_rows:
        part_id = item["sha256"]
        if item["local_path"] not in h1_by_path:
            raise SystemExit(f"H1 census has no row for {item['local_path']}")
        if part_id not in run_by_id:
            raise SystemExit(f"runner JSONL has no row for {part_id}")
        parts.append(
            part_row(
                item,
                h1_by_path[item["local_path"]],
                run_by_id[part_id],
                pilot_by_id.get(part_id),
                dyn18_by_id.get(part_id),
            )
        )

    taxonomy = taxonomy_rows(parts)
    summary = summary_rows(parts)
    write_csv(out_parts, PARTS_HEADER, parts)
    write_csv(out_taxonomy, TAXONOMY_HEADER, taxonomy)
    write_csv(out_summary, SUMMARY_HEADER, summary)
    return {
        "parts": len(parts),
        "taxonomy": len(taxonomy),
        "summary": len(summary),
        "exact_ok": sum(1 for row in parts if row["status"] == "exact_ok"),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_exact_step_wave4_csvs",
        description="Build the cp-07e full-dev parts/taxonomy/summary CSVs.",
    )
    parser.add_argument("--jsonl", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--h1-census", type=Path, default=DEFAULT_H1_CENSUS)
    parser.add_argument("--pilot-parts", type=Path, default=DEFAULT_PILOT)
    parser.add_argument("--dyn18-before-after", type=Path, default=DEFAULT_DYN18)
    parser.add_argument("--out-parts", type=Path, default=DEFAULT_OUT_PARTS)
    parser.add_argument("--out-taxonomy", type=Path, default=DEFAULT_OUT_TAXONOMY)
    parser.add_argument("--out-summary", type=Path, default=DEFAULT_OUT_SUMMARY)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    counts = build(
        jsonl=args.jsonl,
        manifest=args.manifest,
        h1_census=args.h1_census,
        pilot_parts=args.pilot_parts,
        dyn18_before_after=args.dyn18_before_after,
        out_parts=args.out_parts,
        out_taxonomy=args.out_taxonomy,
        out_summary=args.out_summary,
    )
    print(
        "wrote {parts} parts, {taxonomy} taxonomy rows, {summary} summary rows "
        "({exact_ok} exact_ok)".format(**counts)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
