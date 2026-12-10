#!/usr/bin/env python3
"""Build the dyn-125 full-Dev exact STEP CSVs from a runner JSONL.

The run repeats the pre-registered exact-SOLID metric (plan §1) over all
1,381 ``split == "dev" and kind == "part"`` manifest rows with the Rule 1
eligibility boundary restored by dyn-121 and the signed mesh volume kept
by dyn-123.  It resumes the prior stopped attempt, so the JSONL may carry
rows written by an earlier process; every row is keyed by manifest
``sha256`` and the builder requires the complete manifest population.

Inputs (never committed):

* the corpus runner's runtime JSONL (``--jsonl``), one row per attempted
  ``dev`` part;
* ``manifests/corpus-manifest.csv`` (committed) for the population,
  ordering, repository and local path;
* ``docs/evidence/data/exact-step-wave5-dev-parts.csv`` (committed) for
  the cp-03 census/fidelity band, the pilot-slice flag and the historical wave-5
  status/cause cells.

Outputs (committed):

* ``dyn-125-dev-parts.csv`` -- one row per ``dev`` part: status, cause,
  OCCT statuses, solid/face/surface/provenance counts, the recorded
  volume/fidelity/timing/RSS cells, refusal, and the wave-5 cells;
* ``dyn-125-dev-taxonomy.csv`` -- ``status,primary_cause,count,pct,
  sample_part_ids`` recomputed from the parts.
* ``dyn-125-dev-summary.csv`` -- the denominator table (all dev, closed
  shell, pilot slice, each census/fidelity band, the unclassified
  decoded-ok and export-error split, open-shell rescue candidates) with the wave-5 comparison cells and an explicit
  comparability cell (the metric rules changed after wave 5).
* ``dyn-125-vs-wave5.csv`` -- one row per part with the wave-5 and
  dyn-125 status/cause and the movement label.  Observational only: the
  Rule 1 boundary (dyn-121) and the signed-volume fix (dyn-123) landed
  after wave 5, so a movement is not a causal attribution.

The builder is deterministic: manifest order, fixed headers, fixed
number formatting.  Arithmetic/hygiene checks live in
``check_exact_step_dyn125_csvs.py``.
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
DEFAULT_BASELINE = DATA / "exact-step-wave5-dev-parts.csv"
DEFAULT_OUT_PARTS = DATA / "dyn-125-dev-parts.csv"
DEFAULT_OUT_TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"
DEFAULT_OUT_SUMMARY = DATA / "dyn-125-dev-summary.csv"
DEFAULT_OUT_DELTA = DATA / "dyn-125-vs-wave5.csv"
DEFAULT_OUT_VOLUME_STRATA = DATA / "dyn-125-volume-strata.csv"

PARTS_HEADER = (
    "sha256",
    "census_band",
    "census_status",
    "census_closed",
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
    "volume_mm3",
    "mesh_volume_mm3",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "volume_tol_rel",
    "emit_ms",
    "validate_ms",
    "rss_mb",
    "refusal",
    "wave5_status",
    "wave5_cause",
    "magic_ok",
    "local_path",
)
TAXONOMY_HEADER = ("status", "primary_cause", "count", "pct", "sample_part_ids")
SUMMARY_HEADER = (
    "row",
    "denominator",
    "attempted",
    "exact_ok",
    "pct",
    "wave5_exact_ok",
    "wave5_pct",
    "delta",
    "comparability",
    "definition",
)
VOLUME_STRATA_HEADER = (
    "stratum",
    "count",
    "pct_of_exact",
    "max_rel_volume_err",
    "definition",
)
DELTA_HEADER = (
    "sha256",
    "census_band",
    "pilot_slice",
    "wave5_status",
    "wave5_primary_cause",
    "dyn125_status",
    "dyn125_primary_cause",
    "movement",
    "comparability",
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
COMPARABILITY = (
    "observational only: wave 5 predates the dyn-121 Rule 1 boundary; "
    "no causal attribution"
)

SURFACE_COLUMNS = {
    "PLANE": "n_planes",
    "CYLINDRICAL_SURFACE": "n_cylinders",
    "CONICAL_SURFACE": "n_cones",
    "SPHERICAL_SURFACE": "n_spheres",
    "TOROIDAL_SURFACE": "n_tori",
}


def read_csv_rows(path: Path) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return tuple(reader.fieldnames or ()), [dict(row) for row in reader]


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
    counts = {
        column: int(by_surface.get(entity, 0))
        for entity, column in SURFACE_COLUMNS.items()
    }
    counts["n_other_surfaces"] = sum(
        int(count)
        for entity, count in by_surface.items()
        if entity not in SURFACE_COLUMNS
    )
    return counts


def part_row(
    item: dict[str, str],
    baseline: dict[str, str],
    run: dict[str, Any],
) -> dict[str, str]:
    by_provenance = dict(run.get("by_provenance") or {})
    surfaces = _surface_counts(run)
    return {
        "sha256": item["sha256"],
        "census_band": baseline["ceiling_class"],
        "census_status": baseline["h1_status"],
        "census_closed": baseline["h1_closed"],
        "closed_shells": baseline["closed_shells"],
        "open_shell_rescue": baseline["open_shell_rescue"],
        "pilot_slice": baseline["pilot_slice"],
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
        "volume_mm3": _blank(run.get("volume_mm3")),
        "mesh_volume_mm3": _blank(run.get("mesh_volume_mm3")),
        "rel_volume_err": _blank(run.get("rel_volume_err")),
        "max_vertex_dist_mm": _blank(run.get("max_vertex_dist_mm")),
        "volume_tol_rel": _blank(run.get("volume_tol_rel")),
        "emit_ms": _blank(run.get("emit_ms")),
        "validate_ms": _blank(run.get("validate_ms")),
        "rss_mb": _blank(run.get("rss_mb")),
        "refusal": _single_line(run.get("refusal")),
        "wave5_status": baseline["status"],
        "wave5_cause": baseline["primary_cause"],
        "magic_ok": item.get("magic_ok", ""),
        "local_path": item["local_path"],
    }


def taxonomy_rows(parts: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    rows = list(parts)
    total = len(rows)
    counts: Counter[tuple[str, str]] = Counter()
    samples: dict[tuple[str, str], list[str]] = {}
    for row in rows:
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
    wave5_exact = sum(1 for row in selected if row["wave5_status"] == "exact_ok")
    return {
        "row": name,
        "denominator": str(attempted),
        "attempted": str(attempted),
        "exact_ok": str(exact),
        "pct": f"{exact / attempted * 100.0:.4f}" if attempted else "0.0000",
        "wave5_exact_ok": str(wave5_exact),
        "wave5_pct": (
            f"{wave5_exact / attempted * 100.0:.4f}" if attempted else "0.0000"
        ),
        "delta": str(exact - wave5_exact),
        "comparability": COMPARABILITY,
        "definition": definition,
    }


def summary_rows(parts: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    rows = list(parts)
    out = [
        _population_row(
            "all_dev_parts",
            rows,
            "all manifest rows with split=dev and kind=part",
        ),
        _population_row(
            "census_closed_shell_population",
            (row for row in rows if row["census_band"] != NO_SHELL_CLASS),
            "dev parts with >=1 closed manifold shell (cp-03 dev_total)",
        ),
        _population_row(
            "pilot_planar_ceiling_slice",
            (row for row in rows if row["pilot_slice"] == "1"),
            "cp-07c 477-part pilot slice (planar_only + planar_cyl)",
        ),
    ]
    for band in CEILING_BANDS:
        out.append(
            _population_row(
                f"band_{band}",
                (row for row in rows if row["census_band"] == band),
                f"cp-03 ceiling band {band}",
            )
        )
    out.append(
        _population_row(
            "band_no_closed_shell",
            (row for row in rows if row["census_band"] == NO_SHELL_CLASS),
            "dev parts outside the cp-03 fidelity bands: decoded ok with no "
            "closed manifold shell, plus census export errors",
        )
    )
    out.append(
        _population_row(
            "band_no_closed_shell_decoded_ok",
            (
                row
                for row in rows
                if row["census_band"] == NO_SHELL_CLASS
                and row["census_status"] == "ok"
            ),
            "decoded ok but no closed manifold shell: not classified by the "
            "cp-03 fidelity bands",
        )
    )
    out.append(
        _population_row(
            "band_no_closed_shell_export_error",
            (
                row
                for row in rows
                if row["census_band"] == NO_SHELL_CLASS
                and row["census_status"] == "error"
            ),
            "cp-03 census export failed: no closed-shell classification exists",
        )
    )
    out.append(
        _population_row(
            "manifest_magic_ok_no",
            (row for row in rows if row["magic_ok"] == "no"),
            "manifest rows whose container magic failed; kept in the denominator",
        )
    )
    out.append(
        _population_row(
            "open_shell_rescue_candidates",
            (row for row in rows if row["open_shell_rescue"] == "1"),
            "open-mesh dev parts contributing >=1 closed component (cp-03 rescued)",
        )
    )
    out.append(
        _population_row(
            "census_export_errors",
            (row for row in rows if row["census_status"] == "error"),
            "dev parts whose cp-03 census export failed",
        )
    )
    return out


def _movement(wave5_status: str, current_status: str) -> str:
    if wave5_status == "exact_ok":
        return "retained_exact" if current_status == "exact_ok" else "lost"
    if current_status == "exact_ok":
        return "gained"
    return "still_failing"


VOLUME_STRATA = (
    ("le_1e-6", 0.0, 1e-6),
    ("le_1e-4", 1e-6, 1e-4),
    ("le_1e-3", 1e-4, 1e-3),
    ("le_1e-2", 1e-3, 1e-2),
    ("le_1e-1", 1e-2, 1e-1),
    ("gt_1e-1", 1e-1, None),
)


def volume_strata_rows(parts: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    """Recorded Rule 3 volume-error strata for exact_ok rows.

    Rule 3 honors the emitter's per-part ``chord_vol_tol_rel``, so an
    ``exact_ok`` is not a fixed 1e-4 volume agreement; this table keeps
    the declared spread visible instead of implying tightness.
    """
    exact = [row for row in parts if row["status"] == "exact_ok"]
    total = len(exact)
    out = []
    for name, low, high in VOLUME_STRATA:
        values = []
        for row in exact:
            value = float(row["rel_volume_err"])
            inside_low = value >= low if low == 0.0 else value > low
            if inside_low and (high is None or value <= high):
                values.append(value)
        out.append(
            {
                "stratum": name,
                "count": str(len(values)),
                "pct_of_exact": (
                    f"{len(values) / total * 100.0:.4f}" if total else "0.0000"
                ),
                "max_rel_volume_err": f"{max(values):.6g}" if values else "",
                "definition": (
                    "exact_ok with rel_volume_err in "
                    f"{'[' if low == 0.0 else '('}{low:g}, "
                    f"{'inf' if high is None else format(high, 'g')}]; Rule 3 "
                    "honors the emitter's per-part chord_vol_tol_rel"
                ),
            }
        )
    return out


def delta_rows(parts: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {
            "sha256": row["sha256"],
            "census_band": row["census_band"],
            "pilot_slice": row["pilot_slice"],
            "wave5_status": row["wave5_status"],
            "wave5_primary_cause": row["wave5_cause"],
            "dyn125_status": row["status"],
            "dyn125_primary_cause": row["primary_cause"],
            "movement": _movement(row["wave5_status"], row["status"]),
            "comparability": COMPARABILITY,
            "local_path": row["local_path"],
        }
        for row in parts
    ]


def write_csv(path: Path, header: tuple[str, ...], rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def build(
    jsonl: Path,
    manifest: Path,
    baseline: Path,
    out_parts: Path,
    out_taxonomy: Path,
    out_summary: Path,
    out_delta: Path,
    out_volume_strata: Path,
) -> dict[str, int]:
    _mh, manifest_rows = read_csv_rows(manifest)
    items = [
        row for row in manifest_rows if row["split"] == "dev" and row["kind"] == "part"
    ]
    _bh, baseline_rows = read_csv_rows(baseline)
    baseline_by_id = {row["sha256"]: row for row in baseline_rows}
    runs = read_jsonl(jsonl)
    run_by_id: dict[str, dict[str, Any]] = {}
    for run in runs:
        part_id = run.get("part_id")
        if part_id in run_by_id:
            raise SystemExit(f"duplicate runner row for part_id {part_id}")
        run_by_id[part_id] = run

    expected = {item["sha256"] for item in items}
    missing = expected - set(run_by_id)
    extra = set(run_by_id) - expected
    if missing or extra:
        raise SystemExit(
            f"runner population mismatch: {len(missing)} missing, "
            f"{len(extra)} extra (complete the run before building)"
        )
    if len(items) != len(expected):
        raise SystemExit("manifest has duplicate dev part ids")

    parts = []
    for item in items:
        part_id = item["sha256"]
        if part_id not in baseline_by_id:
            raise SystemExit(f"part {part_id} missing from the wave-5 baseline")
        run = run_by_id[part_id]
        if run.get("split") != "dev":
            raise SystemExit(f"part {part_id} has split {run.get('split')!r}")
        if run.get("rel_path") != item["local_path"]:
            raise SystemExit(
                f"part {part_id} payload path {run.get('rel_path')!r} != "
                f"manifest {item['local_path']!r}"
            )
        parts.append(part_row(item, baseline_by_id[part_id], run))

    taxonomy = taxonomy_rows(parts)
    summary = summary_rows(parts)
    delta = delta_rows(parts)
    volume_strata = volume_strata_rows(parts)
    write_csv(out_parts, PARTS_HEADER, parts)
    write_csv(out_taxonomy, TAXONOMY_HEADER, taxonomy)
    write_csv(out_summary, SUMMARY_HEADER, summary)
    write_csv(out_delta, DELTA_HEADER, delta)
    write_csv(out_volume_strata, VOLUME_STRATA_HEADER, volume_strata)
    return {
        "parts": len(parts),
        "taxonomy_rows": len(taxonomy),
        "summary_rows": len(summary),
        "delta_rows": len(delta),
        "volume_strata_rows": len(volume_strata),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", required=True, type=Path)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--out-parts", type=Path, default=DEFAULT_OUT_PARTS)
    parser.add_argument("--out-taxonomy", type=Path, default=DEFAULT_OUT_TAXONOMY)
    parser.add_argument("--out-summary", type=Path, default=DEFAULT_OUT_SUMMARY)
    parser.add_argument("--out-delta", type=Path, default=DEFAULT_OUT_DELTA)
    parser.add_argument(
        "--out-volume-strata", type=Path, default=DEFAULT_OUT_VOLUME_STRATA
    )
    args = parser.parse_args(argv)
    counts = build(
        args.jsonl,
        args.manifest,
        args.baseline,
        args.out_parts,
        args.out_taxonomy,
        args.out_summary,
        args.out_delta,
        args.out_volume_strata,
    )
    print(
        "dyn-125 CSVs: "
        + ", ".join(f"{name}={value}" for name, value in counts.items())
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
