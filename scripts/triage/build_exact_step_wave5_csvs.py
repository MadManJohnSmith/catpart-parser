#!/usr/bin/env python3
"""Build the cp-07f wave-5 full-dev CSVs from a runner JSONL.

Inputs (never committed):

* the corpus runner's runtime JSONL (``--jsonl``), one row per attempted
  ``split == "dev"`` part;
* the cp-03 H1 per-part census JSONL (``--h1-census``) that generated the
  committed ``exact-step-h1-ceiling.csv`` — the per-part source of the
  pre-registered ceiling band;
* optionally, the wave-5 loss-rerun JSONL (``--loss-rerun-jsonl``) used
  only to label a lost part as nondeterministic or a real regression.

Committed inputs used for the comparison columns:

* ``manifests/corpus-manifest.csv`` (the 1,381 ``dev`` part rows);
* ``docs/evidence/data/exact-step-wave4-dev-parts.csv`` (the wave-4
  baseline this run is compared against).

Outputs (committed):

* ``exact-step-wave5-dev-parts.csv`` — one row per ``dev`` part;
* ``exact-step-wave5-dev-taxonomy.csv`` — the runner taxonomy over the
  same JSONL;
* ``exact-step-wave5-dev-summary.csv`` — the denominator table with the
  wave-4 comparison cells;
* ``exact-step-wave5-vs-wave4.csv`` — one row per part with the
  wave-4/wave-5 status, movement, and the gain attribution derivable
  from the recorded cause and the emitted surface mix.

The builder is deterministic: manifest order, fixed headers, fixed
number formatting.  Arithmetic/hygiene checks live in
``check_exact_step_wave5_csvs.py``.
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
DEFAULT_WAVE4_PARTS = DATA / "exact-step-wave4-dev-parts.csv"
DEFAULT_LOSS_RERUNS = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "coding-plan"
    / "runs"
    / "cp-07f"
    / "loss-reruns.jsonl"
)
DEFAULT_OUT_PARTS = DATA / "exact-step-wave5-dev-parts.csv"
DEFAULT_OUT_TAXONOMY = DATA / "exact-step-wave5-dev-taxonomy.csv"
DEFAULT_OUT_SUMMARY = DATA / "exact-step-wave5-dev-summary.csv"
DEFAULT_OUT_DELTA = DATA / "exact-step-wave5-vs-wave4.csv"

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
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_other_surfaces",
    "n_decoded",
    "n_fitted",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "emit_ms",
    "validate_ms",
    "refusal",
    "wave4_status",
    "wave4_cause",
    "local_path",
)
TAXONOMY_HEADER = ("status", "primary_cause", "count", "pct", "sample_part_ids")
SUMMARY_HEADER = (
    "row",
    "denominator",
    "attempted",
    "exact_ok",
    "pct",
    "wave4_exact_ok",
    "wave4_pct",
    "delta",
    "definition",
)
DELTA_HEADER = (
    "sha256",
    "ceiling_class",
    "pilot_slice",
    "wave4_status",
    "wave4_primary_cause",
    "wave4_emit_ms",
    "wave5_status",
    "wave5_primary_cause",
    "wave5_emit_ms",
    "movement",
    "attribution",
    "primary_ticket",
    "evidence",
    "loss_verdict",
    "loss_reruns",
    "local_path",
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

SURFACE_COLUMNS = {
    "PLANE": "n_planes",
    "CYLINDRICAL_SURFACE": "n_cylinders",
    "CONICAL_SURFACE": "n_cones",
    "SPHERICAL_SURFACE": "n_spheres",
    "TOROIDAL_SURFACE": "n_tori",
}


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


def _surface_counts(run: dict[str, Any]) -> dict[str, int]:
    by_surface = dict(run.get("by_surface") or {})
    counts = {column: int(by_surface.get(entity, 0)) for entity, column in SURFACE_COLUMNS.items()}
    counts["n_other_surfaces"] = sum(
        int(count)
        for entity, count in by_surface.items()
        if entity not in SURFACE_COLUMNS
    )
    return counts


def part_row(
    item: dict[str, str],
    h1: dict[str, Any],
    run: dict[str, Any],
    wave4: dict[str, str],
) -> dict[str, str]:
    by_provenance = dict(run.get("by_provenance") or {})
    closed_shells = int(h1.get("closed_shells") or 0)
    ceiling_class = (h1.get("ceiling_class") or "").strip() or NO_SHELL_CLASS
    closed = bool(h1.get("closed"))
    surfaces = _surface_counts(run)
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
        **{column: str(value) for column, value in surfaces.items()},
        "n_decoded": str(int(by_provenance.get("decoded", 0))),
        "n_fitted": str(int(by_provenance.get("fitted", 0))),
        "rule1_ok": _flag(run.get("rule1_ok")),
        "rule2_ok": _flag(run.get("rule2_ok")),
        "rule3_ok": _flag(run.get("rule3_ok")),
        "emit_ms": _blank(run.get("emit_ms")),
        "validate_ms": _blank(run.get("validate_ms")),
        "refusal": _single_line(run.get("refusal")),
        "wave4_status": wave4["status"],
        "wave4_cause": wave4["primary_cause"],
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
    wave4_by_id: dict[str, dict[str, str]],
) -> dict[str, str]:
    selected = list(rows)
    attempted = len(selected)
    exact = sum(1 for row in selected if row["status"] == "exact_ok")
    wave4_exact = sum(
        1
        for row in selected
        if wave4_by_id[row["sha256"]]["status"] == "exact_ok"
    )
    return {
        "row": name,
        "denominator": str(attempted),
        "attempted": str(attempted),
        "exact_ok": str(exact),
        "pct": f"{exact / attempted * 100.0:.4f}" if attempted else "0.0000",
        "wave4_exact_ok": str(wave4_exact),
        "wave4_pct": f"{wave4_exact / attempted * 100.0:.4f}" if attempted else "0.0000",
        "delta": str(exact - wave4_exact),
        "definition": definition,
    }


def summary_rows(
    parts: list[dict[str, str]], wave4_parts: list[dict[str, str]]
) -> list[dict[str, str]]:
    wave4_by_id = {row["sha256"]: row for row in wave4_parts}
    rows = [
        _population_row(
            "all_dev_parts",
            parts,
            "all manifest rows with split=dev and kind=part",
            wave4_by_id,
        ),
        _population_row(
            "h1_closed_shell_population",
            (row for row in parts if row["ceiling_class"] != NO_SHELL_CLASS),
            "dev parts with >=1 closed manifold shell (cp-03 dev_total)",
            wave4_by_id,
        ),
        _population_row(
            "pilot_planar_ceiling_slice",
            (row for row in parts if row["pilot_slice"] == "1"),
            "cp-07c 477-part pilot slice (planar_only + planar_cyl)",
            wave4_by_id,
        ),
    ]
    for band in CEILING_BANDS:
        rows.append(
            _population_row(
                f"band_{band}",
                (row for row in parts if row["ceiling_class"] == band),
                f"cp-03 ceiling band {band}",
                wave4_by_id,
            )
        )
    rows.append(
        _population_row(
            "band_no_closed_shell",
            (row for row in parts if row["ceiling_class"] == NO_SHELL_CLASS),
            "dev parts with no closed manifold shell (incl. H1 export errors)",
            wave4_by_id,
        )
    )
    rows.append(
        _population_row(
            "open_shell_rescue_candidates",
            (row for row in parts if row["open_shell_rescue"] == "1"),
            "open-mesh dev parts contributing >=1 closed component (cp-03 rescued)",
            wave4_by_id,
        )
    )
    rows.append(
        _population_row(
            "h1_export_errors",
            (row for row in parts if row["h1_status"] == "error"),
            "dev parts whose cp-03 H1 census export failed",
            wave4_by_id,
        )
    )
    return rows


def _movement(wave4_status: str, wave5_status: str) -> str:
    if wave4_status == "exact_ok":
        return "retained_exact" if wave5_status == "exact_ok" else "lost"
    if wave5_status == "exact_ok":
        return "gained"
    return "still_failing"


def _gain_labels(row: dict[str, str]) -> list[str]:
    """The merged-ticket families a gained part's recorded evidence supports."""
    labels: list[str] = []
    cause = row["wave4_cause"]
    if cause.startswith("edge-spline-exceeded"):
        labels.append("edge")
    if cause.startswith("BRepCheck_"):
        labels.append("rule2")
    if cause == "no-closed-shell":
        labels.append("shell-closure")
    if int(row["n_cones"] or 0) > 0:
        labels.append("cone")
    if int(row["n_spheres"] or 0) > 0 or int(row["n_tori"] or 0) > 0:
        labels.append("torus-sphere")
    return labels


def _primary_ticket(labels: list[str], row: dict[str, str]) -> str:
    if not labels:
        return "unattributed"
    if "edge" in labels:
        return "dyn-23"
    if "rule2" in labels:
        return "dyn-23"
    if "shell-closure" in labels:
        return "dyn-28"
    if "cone" in labels and "torus-sphere" not in labels:
        return "cp-08a"
    if "torus-sphere" in labels and "cone" not in labels:
        return "cp-08b"
    # Both surface families are present: the one with more emitted faces wins.
    if int(row["n_cones"] or 0) >= int(row["n_spheres"] or 0) + int(row["n_tori"] or 0):
        return "cp-08a"
    return "cp-08b"


def _surface_evidence(row: dict[str, str]) -> str:
    return (
        f"faces plane={row['n_planes']} cyl={row['n_cylinders']} "
        f"cone={row['n_cones']} sphere={row['n_spheres']} torus={row['n_tori']} "
        f"other={row['n_other_surfaces']}"
    )


def _loss_rerun_evidence(attempts: list[dict[str, Any]]) -> str:
    return ";".join(
        f"{index}:{attempt.get('status')}/{primary_cause(attempt)}"
        for index, attempt in enumerate(attempts, start=1)
    )


def _loss_verdict(
    row: dict[str, str],
    reruns: dict[str, list[dict[str, Any]]],
    wave5_by_id: dict[str, dict[str, str]],
) -> str:
    if row["status"] == "error" and row["primary_cause"] == "timeout":
        return "timeout"
    if row["status"] == "validation_failed" and row["primary_cause"] == "worker":
        return "worker-timeout"
    attempts = reruns.get(row["sha256"], [])
    if any(attempt.get("status") == "exact_ok" for attempt in attempts):
        return "nondeterministic"
    if attempts:
        original = (row["status"], row["primary_cause"])
        if any(
            (str(attempt.get("status")), primary_cause(attempt)) != original
            for attempt in attempts
        ):
            return "nondeterministic"
        return "regression"
    if wave5_by_id[row["sha256"]]["status"] == "exact_ok":
        return ""
    return "uninvestigated"


def delta_rows(
    parts: list[dict[str, str]],
    wave4_parts: list[dict[str, str]],
    reruns: dict[str, list[dict[str, Any]]] | None = None,
) -> list[dict[str, str]]:
    wave4_by_id = {row["sha256"]: row for row in wave4_parts}
    wave5_by_id = {row["sha256"]: row for row in parts}
    reruns = reruns or {}
    rows: list[dict[str, str]] = []
    for row in parts:
        part_id = row["sha256"]
        before = wave4_by_id[part_id]
        movement = _movement(before["status"], row["status"])
        labels = _gain_labels(row) if movement == "gained" else []
        attribution = ";".join(labels) if labels else ""
        ticket = _primary_ticket(labels, row) if movement == "gained" else ""
        if movement == "gained":
            evidence = (
                f"wave4 cause {before['primary_cause']}; "
                f"wave5 exact; {_surface_evidence(row)}"
            )
        elif movement == "lost":
            evidence = (
                f"wave4 exact; wave5 cause {row['primary_cause']}; "
                f"refusal {row['refusal']}"
            )
        elif movement == "retained_exact":
            evidence = "wave4 exact; wave5 exact"
        else:
            evidence = (
                f"wave4 cause {before['primary_cause']}; "
                f"wave5 cause {row['primary_cause']}"
            )
        rows.append(
            {
                "sha256": part_id,
                "ceiling_class": row["ceiling_class"],
                "pilot_slice": row["pilot_slice"],
                "wave4_status": before["status"],
                "wave4_primary_cause": before["primary_cause"],
                "wave4_emit_ms": before.get("emit_ms", ""),
                "wave5_status": row["status"],
                "wave5_primary_cause": row["primary_cause"],
                "wave5_emit_ms": row.get("emit_ms", ""),
                "movement": movement,
                "attribution": attribution,
                "primary_ticket": ticket,
                "evidence": _single_line(evidence),
                "loss_verdict": (
                    _loss_verdict(row, reruns, wave5_by_id)
                    if movement == "lost"
                    else ""
                ),
                "loss_reruns": (
                    _loss_rerun_evidence(reruns.get(part_id, []))
                    if movement == "lost"
                    else ""
                ),
                "local_path": row["local_path"],
            }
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
    wave4_parts: Path,
    out_parts: Path,
    out_taxonomy: Path,
    out_summary: Path,
    out_delta: Path,
    loss_rerun_jsonl: Path | None = None,
) -> dict[str, int]:
    manifest_rows = [
        row
        for row in read_csv_rows(manifest)
        if row.get("split") == "dev" and row.get("kind") == "part"
    ]
    h1_by_path = {str(row.get("path")): row for row in read_jsonl(h1_census)}
    run_by_id = {str(row["part_id"]): row for row in read_jsonl(jsonl)}
    wave4_by_id = {row["sha256"]: row for row in read_csv_rows(wave4_parts)}
    reruns: dict[str, list[dict[str, Any]]] = {}
    if loss_rerun_jsonl is not None and loss_rerun_jsonl.is_file():
        for row in read_jsonl(loss_rerun_jsonl):
            reruns.setdefault(str(row.get("part_id")), []).append(row)

    parts: list[dict[str, str]] = []
    for item in manifest_rows:
        part_id = item["sha256"]
        if item["local_path"] not in h1_by_path:
            raise SystemExit(f"H1 census has no row for {item['local_path']}")
        if part_id not in run_by_id:
            raise SystemExit(f"runner JSONL has no row for {part_id}")
        if part_id not in wave4_by_id:
            raise SystemExit(f"wave-4 parts CSV has no row for {part_id}")
        parts.append(
            part_row(
                item,
                h1_by_path[item["local_path"]],
                run_by_id[part_id],
                wave4_by_id[part_id],
            )
        )

    taxonomy = taxonomy_rows(parts)
    summary = summary_rows(parts, list(wave4_by_id.values()))
    delta = delta_rows(parts, list(wave4_by_id.values()), reruns)
    write_csv(out_parts, PARTS_HEADER, parts)
    write_csv(out_taxonomy, TAXONOMY_HEADER, taxonomy)
    write_csv(out_summary, SUMMARY_HEADER, summary)
    write_csv(out_delta, DELTA_HEADER, delta)
    movement = Counter(row["movement"] for row in delta)
    return {
        "parts": len(parts),
        "taxonomy": len(taxonomy),
        "summary": len(summary),
        "delta": len(delta),
        "exact_ok": sum(1 for row in parts if row["status"] == "exact_ok"),
        "gained": movement["gained"],
        "lost": movement["lost"],
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_exact_step_wave5_csvs",
        description="Build the cp-07f full-dev parts/taxonomy/summary/delta CSVs.",
    )
    parser.add_argument("--jsonl", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--h1-census", type=Path, default=DEFAULT_H1_CENSUS)
    parser.add_argument("--wave4-parts", type=Path, default=DEFAULT_WAVE4_PARTS)
    parser.add_argument("--loss-rerun-jsonl", type=Path, default=DEFAULT_LOSS_RERUNS)
    parser.add_argument("--out-parts", type=Path, default=DEFAULT_OUT_PARTS)
    parser.add_argument("--out-taxonomy", type=Path, default=DEFAULT_OUT_TAXONOMY)
    parser.add_argument("--out-summary", type=Path, default=DEFAULT_OUT_SUMMARY)
    parser.add_argument("--out-delta", type=Path, default=DEFAULT_OUT_DELTA)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    counts = build(
        jsonl=args.jsonl,
        manifest=args.manifest,
        h1_census=args.h1_census,
        wave4_parts=args.wave4_parts,
        out_parts=args.out_parts,
        out_taxonomy=args.out_taxonomy,
        out_summary=args.out_summary,
        out_delta=args.out_delta,
        loss_rerun_jsonl=args.loss_rerun_jsonl,
    )
    print(
        "wrote {parts} parts, {taxonomy} taxonomy rows, {summary} summary rows, "
        "{delta} delta rows ({exact_ok} exact_ok, gained {gained}, lost {lost})".format(
            **counts
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
