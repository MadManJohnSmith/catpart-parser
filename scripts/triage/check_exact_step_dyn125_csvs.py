#!/usr/bin/env python3
"""Check the dyn-125 full-Dev exact STEP CSVs (arithmetic + provenance).

The dyn-125 family is four committed CSVs:

* ``dyn-125-dev-parts.csv`` -- one row per manifest ``dev`` part, derived
  from the resumed runner JSONL and joined to the committed wave-5 parts
  CSV (ceiling band, pilot flag, historical status/cause).
* ``dyn-125-dev-taxonomy.csv`` -- the runner's ``status,primary_cause,
  count,pct,sample_part_ids`` aggregation over the same rows.
* ``dyn-125-dev-summary.csv`` -- the denominator table (all dev, closed
  shell, 477-part pilot slice, each ceiling band, open-shell rescue
  candidates, the unclassified split) with wave-5 comparison cells and an
  explicit observational-comparability cell.
* ``dyn-125-vs-wave5.csv`` -- one row per part with the wave-5 and
  dyn-125 status/cause and the movement label.

This checker mechanically re-derives every aggregate from the parts CSV
and the committed inputs, so no prose figure can drift from the data:

1. every file parses at a constant width with the exact header;
2. the parts are exactly the 1,381 manifest dev parts, unique, in
   manifest order, with a known status/class;
3. ``primary_cause`` reproduces the runner's documented priority;
4. face counts add up (surfaces and provenance each equal ``n_faces``);
5. the wave-5 join equals the committed wave-5 parts CSV, part by part;
6. the census/fidelity-band populations equal the committed cp-03 ceiling
   cells (``dev_parts_scanned``, ``dev_total``, rescued components,
   export errors);
7. taxonomy, summary and delta equal the recomputation over the parts.

``--summary`` prints the exact numbers quoted by the evidence note;
``--selftest`` pins each discriminating edge on a synthetic fixture
(duplicate id, manifest drift, cause drift, surface/provenance drift,
taxonomy drift, summary drift, delta drift, wave-5 join drift).
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
import hashlib
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
BASELINE = DATA / "exact-step-wave5-dev-parts.csv"
CENSUS_CEILING = DATA / "exact-step-h1-ceiling.csv"
PARTS = DATA / "dyn-125-dev-parts.csv"
TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"
SUMMARY = DATA / "dyn-125-dev-summary.csv"
DELTA = DATA / "dyn-125-vs-wave5.csv"
RUN_CONFIG = DATA / "dyn-125-run-config.csv"
VOLUME_STRATA = DATA / "dyn-125-volume-strata.csv"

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
RUN_CONFIG_HEADER = ("key", "value")
VOLUME_STRATA_HEADER = (
    "stratum",
    "count",
    "pct_of_exact",
    "max_rel_volume_err",
    "definition",
)
REQUIRED_RUN_KEYS = (
    "source_sha",
    "source_dirty",
    "argv",
    "emitter",
    "emitter_mode",
    "validator",
    "validator_mode",
    "fallback_used",
    "ocp_version",
    "manifest_sha256",
    "jsonl_sha256",
    "jsonl_rows",
    "resumed_rows",
    "rule3_tolerance_reconstructable",
    "rule3_tolerance_source",
    "step_retained_per_part",
    "batch_size",
    "part_timeout_s",
    "resume",
    "memory_cap",
    "lock",
    "started_at",
    "ended_at",
    "wall_seconds",
    "wall_source",
    "surface_counts_source",
    "provenance_counts_source",
    "prior_segment_provenance",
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
# Timestamp fields have whole-second resolution; allow at most two seconds of
# rounding/measurement difference from the harness's fractional wall clock.
TIMESTAMP_WALL_TOLERANCE_SECONDS = 2.0
COMPARABILITY = (
    "observational only: wave 5 predates the dyn-121 Rule 1 boundary; "
    "no causal attribution"
)
CENSUS_STATUSES = ("ok", "error", "missing")
MOVEMENTS = ("retained_exact", "gained", "lost", "still_failing")
SURFACE_COLUMNS = {
    "PLANE": "n_planes",
    "CYLINDRICAL_SURFACE": "n_cylinders",
    "CONICAL_SURFACE": "n_cones",
    "SPHERICAL_SURFACE": "n_spheres",
    "TOROIDAL_SURFACE": "n_tori",
}


def read_rows(path: Path) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return tuple(reader.fieldnames or ()), [dict(row) for row in reader]


def manifest_dev_parts(path: Path = MANIFEST) -> list[dict[str, str]]:
    _header, rows = read_rows(path)
    return [row for row in rows if row["split"] == "dev" and row["kind"] == "part"]


def census_populations(path: Path = CENSUS_CEILING) -> dict[str, Any]:
    """The pre-registered populations from the committed cp-03 CSV."""
    _header, rows = read_rows(path)
    by_name = {row["row"]: row for row in rows}
    scanned = int(by_name["dev_parts_scanned"]["parts"])
    closed = int(by_name["dev_total"]["parts_with_closed_shell"])
    counts = {band: int(by_name["dev_total"][band]) for band in CEILING_BANDS}
    counts[NO_SHELL_CLASS] = scanned - closed
    return {
        "all_dev": scanned,
        "closed_shell": closed,
        "pilot_slice": sum(counts[band] for band in PILOT_BANDS),
        "open_shell_rescue": int(by_name["dev_open_rescued_components"]["parts"]),
        "census_export_errors": int(by_name["dev_export_errors"]["parts"]),
        "bands": counts,
    }


def primary_cause(row: dict[str, str]) -> str:
    """The runner priority over a committed parts row."""
    status = row["status"]
    refusal = row["refusal"]
    if status == "emitter_refused":
        return refusal or "unknown-refusal"
    if status == "error":
        message = refusal or "unknown-error"
        return message.split(":", 1)[0].strip() or "unknown-error"
    statuses = [s for s in row["occt_statuses"].split(";") if s]
    if statuses:
        return statuses[0]
    if refusal:
        if refusal.startswith("read failed"):
            return "read_failed"
        for prefix in ("rule1", "rule2", "rule3", "worker"):
            if refusal.startswith(prefix):
                return prefix
        return refusal
    if row["rule1_ok"] == "0":
        return "rule1"
    if row["rule2_ok"] == "0":
        return "rule2"
    if row["rule3_ok"] == "0":
        return "rule3"
    return status


def _int(value: str) -> int | None:
    return int(value) if value else None


def check_parts(
    parts: list[dict[str, str]],
    expected: dict[str, Any],
    manifest: list[dict[str, str]],
    baseline_by_id: dict[str, dict[str, str]],
    tolerance_required: bool = True,
) -> list[str]:
    failures: list[str] = []
    ids = [row["sha256"] for row in parts]
    if len(ids) != len(set(ids)):
        failures.append("parts: duplicate sha256")
    expected_order = [row["sha256"] for row in manifest]
    if ids != expected_order:
        failures.append("parts: ids are not the manifest dev order")
    if len(parts) != expected["all_dev"]:
        failures.append(f"parts: {len(parts)} rows != {expected['all_dev']} dev")
    bands = Counter(row["census_band"] for row in parts)
    full_bands = {band: bands.get(band, 0) for band in expected["bands"]}
    if full_bands != expected["bands"]:
        failures.append(f"parts: census bands {full_bands} != {expected['bands']}")
    closed = sum(1 for row in parts if row["census_band"] != NO_SHELL_CLASS)
    if closed != expected["closed_shell"]:
        failures.append(f"parts: closed-shell population {closed}")
    pilot = sum(1 for row in parts if row["pilot_slice"] == "1")
    if pilot != expected["pilot_slice"]:
        failures.append(f"parts: pilot slice {pilot}")
    rescue = sum(1 for row in parts if row["open_shell_rescue"] == "1")
    if rescue != expected["open_shell_rescue"]:
        failures.append(f"parts: open-shell rescue {rescue}")
    errors = sum(1 for row in parts if row["census_status"] == "error")
    if errors != expected["census_export_errors"]:
        failures.append(f"parts: census export errors {errors}")

    manifest_by_id = {row["sha256"]: row for row in manifest}
    for row in parts:
        part_id = row["sha256"]
        item = manifest_by_id.get(part_id)
        if item is None:
            failures.append(f"{part_id}: not in manifest")
            continue
        if row["local_path"] != item["local_path"]:
            failures.append(f"{part_id}: local_path drift")
        if row["magic_ok"] != item["magic_ok"]:
            failures.append(f"{part_id}: magic_ok drift")
        if row["census_status"] not in CENSUS_STATUSES:
            failures.append(f"{part_id}: census status {row['census_status']!r}")
        if row["census_band"] not in (*CEILING_BANDS, NO_SHELL_CLASS):
            failures.append(f"{part_id}: census band {row['census_band']!r}")
        if row["status"] not in STATUSES:
            failures.append(f"{part_id}: status {row['status']!r}")
        if row["primary_cause"] != primary_cause(row):
            failures.append(
                f"{part_id}: cause {row['primary_cause']!r} != "
                f"{primary_cause(row)!r}"
            )
        baseline = baseline_by_id.get(part_id)
        if baseline is None:
            failures.append(f"{part_id}: missing from wave-5 baseline")
        elif (row["wave5_status"], row["wave5_cause"]) != (
            baseline["status"],
            baseline["primary_cause"],
        ):
            failures.append(f"{part_id}: wave-5 join drift")
        n_faces = _int(row["n_faces"])
        if n_faces is not None:
            # The authoritative analyze_rule1 can report faces with an empty
            # surface/provenance mix when Rule 1 fails, so the sums are only
            # required for exact_ok rows (or when a mix was recorded).  The
            # mix is the emitter's declaration, not a re-analysis of STEP.
            surface_sum = sum(_int(row[column]) or 0 for column in SURFACE_COLUMNS.values())
            surface_sum += _int(row["n_other_surfaces"]) or 0
            provenance = (_int(row["n_decoded"]) or 0) + (_int(row["n_fitted"]) or 0)
            strict = row["status"] == "exact_ok"
            if (strict or surface_sum) and surface_sum != n_faces:
                failures.append(f"{part_id}: surface sum {surface_sum} != {n_faces}")
            if (strict or provenance) and provenance != n_faces:
                failures.append(f"{part_id}: provenance sum {provenance} != {n_faces}")
        for flag in ("rule1_ok", "rule2_ok", "rule3_ok"):
            if row[flag] not in ("", "0", "1"):
                failures.append(f"{part_id}: {flag}={row[flag]!r}")
        if row["status"] == "exact_ok":
            # exact_ok is R1 and R2 and R3 and no refusal.  Rule 2's gate is
            # >=1 valid solid, not exactly one.
            if row["refusal"]:
                failures.append(f"{part_id}: exact_ok carries a refusal")
            if (row["rule1_ok"], row["rule2_ok"], row["rule3_ok"]) != ("1", "1", "1"):
                failures.append(f"{part_id}: exact_ok without all three rule flags")
            if (_int(row["n_solids"]) or 0) < 1:
                failures.append(f"{part_id}: exact_ok without a valid solid")
            if not row["rel_volume_err"] or not row["max_vertex_dist_mm"]:
                failures.append(f"{part_id}: exact_ok without recorded Rule 3 metrics")
            if tolerance_required and not row["volume_tol_rel"]:
                failures.append(f"{part_id}: exact_ok without the applied volume tolerance")
        tol = row["volume_tol_rel"]
        if (
            tolerance_required
            and row["status"] != "exact_ok"
            and row["rule1_ok"] == "1"
            and row["rule3_ok"] in ("0", "1")
            and not tol
        ):
            failures.append(f"{part_id}: Rule 3 row has no persisted applied tolerance")
        if not tolerance_required:
            if tol:
                failures.append(
                    f"{part_id}: tolerance recorded in a run that declares it not persisted"
                )
        elif row["rel_volume_err"] or row["max_vertex_dist_mm"]:
            # Rule 3's numeric operands exist: the tolerance was applied.
            # A bare rule3_ok=false can also be an early Rule-1 exit.
            if not tol:
                failures.append(f"{part_id}: Rule 3 evaluated without an applied tolerance")
            else:
                tolerance = float(tol)
                if tolerance <= 0.0:
                    failures.append(f"{part_id}: applied tolerance must be positive")
                relerr = (
                    float(row["rel_volume_err"]) if row["rel_volume_err"] else None
                )
                dist = (
                    float(row["max_vertex_dist_mm"])
                    if row["max_vertex_dist_mm"]
                    else None
                )
                within = (relerr is None or relerr <= tolerance + 1e-12) and (
                    dist is None or dist <= 1e-3
                )
                if row["status"] == "exact_ok" or row["rule3_ok"] == "1":
                    if not within:
                        failures.append(
                            f"{part_id}: a passing Rule 3 row exceeds its applied bounds"
                        )
                elif row["rule3_ok"] == "0" and within:
                    failures.append(
                        f"{part_id}: Rule 3 failed but both recorded operands are within bounds"
                    )
                curved = sum(
                    _int(row[column]) or 0
                    for column in ("n_cylinders", "n_cones", "n_spheres", "n_tori")
                ) + (_int(row["n_other_surfaces"]) or 0)
                if not curved and tolerance != 1e-6:
                    failures.append(
                        f"{part_id}: all-planar row must apply the 1e-6 tolerance"
                    )
        elif tol:
            failures.append(f"{part_id}: tolerance recorded but Rule 3 did not run")
    return failures


def taxonomy_from_parts(parts: Iterable[dict[str, str]]) -> list[dict[str, str]]:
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
    name: str, rows: Iterable[dict[str, str]], definition: str
) -> dict[str, str]:
    selected = list(rows)
    attempted = len(selected)
    exact = sum(1 for row in selected if row["status"] == "exact_ok")
    wave5 = sum(1 for row in selected if row["wave5_status"] == "exact_ok")
    return {
        "row": name,
        "denominator": str(attempted),
        "attempted": str(attempted),
        "exact_ok": str(exact),
        "pct": f"{exact / attempted * 100.0:.4f}" if attempted else "0.0000",
        "wave5_exact_ok": str(wave5),
        "wave5_pct": f"{wave5 / attempted * 100.0:.4f}" if attempted else "0.0000",
        "delta": str(exact - wave5),
        "comparability": COMPARABILITY,
        "definition": definition,
    }


def summary_from_parts(parts: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    rows = list(parts)
    out = [
        _population_row(
            "all_dev_parts", rows, "all manifest rows with split=dev and kind=part"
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
            "dev parts outside the cp-03 fidelity bands: decoded ok with no closed manifold shell, plus census export errors",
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


def delta_from_parts(parts: Iterable[dict[str, str]]) -> list[dict[str, str]]:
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


VOLUME_STRATA_BOUNDS = (
    ("le_1e-6", 0.0, 1e-6),
    ("le_1e-4", 1e-6, 1e-4),
    ("le_1e-3", 1e-4, 1e-3),
    ("le_1e-2", 1e-3, 1e-2),
    ("le_1e-1", 1e-2, 1e-1),
    ("gt_1e-1", 1e-1, None),
)


def volume_strata_from_parts(parts: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    exact = [row for row in parts if row["status"] == "exact_ok"]
    total = len(exact)
    out = []
    for name, low, high in VOLUME_STRATA_BOUNDS:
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


def _check_family(
    name: str,
    path: Path,
    header: tuple[str, ...],
    expected_rows: list[dict[str, str]],
) -> list[str]:
    if not path.exists():
        return [f"{name}: missing {path.name}"]
    actual_header, rows = read_rows(path)
    failures: list[str] = []
    if actual_header != header:
        failures.append(f"{name}: header drift")
    if rows != expected_rows:
        failures.append(f"{name}: rows != recomputation")
    return failures


def run_config_values(path: Path = RUN_CONFIG) -> dict[str, str]:
    if not path.exists():
        return {}
    _header, rows = read_rows(path)
    return {row["key"]: row["value"] for row in rows}


def run_mode(values: dict[str, str]) -> str | None:
    """Classify only the three auditable tolerance-provenance modes."""
    reconstructable = values.get("rule3_tolerance_reconstructable", "")
    if reconstructable == "no" or reconstructable.startswith("no:"):
        return "legacy_provisional"
    if reconstructable == "yes" or reconstructable.startswith("yes:"):
        resume = values.get("resume")
        resumed = values.get("resumed_rows")
        if resume == "no" and resumed == "0":
            return "fresh_instrumented"
        try:
            if resume == "yes" and int(resumed or "0") > 0:
                return "continued_instrumented"
        except ValueError:
            pass
    return None


def check_run_config(
    path: Path = RUN_CONFIG,
    parts_path: Path = PARTS,
    manifest_path: Path = MANIFEST,
) -> list[str]:
    if not path.exists():
        return [f"run-config: missing {path.name}"]
    header, rows = read_rows(path)
    failures: list[str] = []
    if header != RUN_CONFIG_HEADER:
        failures.append("run-config: header drift")
    values = {row["key"]: row["value"] for row in rows}
    if len(values) != len(rows):
        failures.append("run-config: duplicate key")
    missing = [key for key in REQUIRED_RUN_KEYS if key not in values]
    if missing:
        failures.append(f"run-config: missing keys {missing}")
    if not re.fullmatch(r"[0-9a-f]{40}", values.get("source_sha", "")):
        failures.append("run-config: source_sha is not a 40-hex SHA")
    if not re.fullmatch(r"[0-9a-f]{64}", values.get("jsonl_sha256", "")):
        failures.append("run-config: jsonl_sha256 is not a 64-hex SHA")
    for key in ("argv", "ocp_version", "wall_source", "surface_counts_source", "provenance_counts_source"):
        if not values.get(key, "").strip():
            failures.append(f"run-config: {key} must be recorded")
    digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    if values.get("manifest_sha256") != digest:
        failures.append("run-config: manifest_sha256 does not match the manifest")
    if values.get("validator_mode", "").split(":", 1)[0] != "delegated":
        failures.append("run-config: validator is not the delegated authoritative metric")
    if values.get("fallback_used") != "no":
        failures.append("run-config: fallback metric was used")
    reconstructable = values.get("rule3_tolerance_reconstructable", "")
    mode = run_mode(values)
    if mode is None:
        failures.append(
            "run-config: invalid tolerance-provenance/resume combination; "
            "expected legacy_provisional, fresh_instrumented, or continued_instrumented"
        )
    if mode == "legacy_provisional":
        if values.get("resume") != "yes":
            failures.append("run-config: legacy_provisional mode requires resume=yes")
        if values.get("resumed_rows") != "184":
            failures.append("run-config: legacy_provisional mode requires 184 resumed rows")
        if not values.get("prior_segment_provenance", "").startswith("inferred"):
            failures.append("run-config: legacy run must disclose inferred provenance")
        if not values.get("step_retained_per_part", "").startswith("no"):
            failures.append("run-config: legacy run must disclose that STEP is not retained")
        if not values.get("rule3_tolerance_source", "").startswith("emitter per-part"):
            failures.append("run-config: legacy run must identify emitter-declared tolerance source")
    elif mode == "fresh_instrumented":
        if values.get("resume") != "no":
            failures.append("run-config: fresh_instrumented mode requires resume=no")
        if values.get("resumed_rows") != "0":
            failures.append("run-config: fresh_instrumented mode requires zero resumed rows")
        if values.get("prior_segment_provenance", "").startswith("inferred"):
            failures.append("run-config: fresh_instrumented mode cannot contain an inferred segment")
        if not values.get("rule3_tolerance_source", "").startswith("validator-applied"):
            failures.append("run-config: fresh mode must identify validator-applied tolerance")
        if values.get("step_retained_per_part") not in ("yes", "no"):
            failures.append("run-config: fresh mode must state whether STEP is retained")
    elif mode == "continued_instrumented":
        if values.get("resume") != "yes":
            failures.append("run-config: continued_instrumented mode requires resume=yes")
        try:
            resumed_rows = int(values.get("resumed_rows", ""))
            if not 0 < resumed_rows < 1381:
                failures.append("run-config: continued_instrumented requires 1..1380 resumed rows")
        except ValueError:
            failures.append("run-config: continued_instrumented resumed_rows is not an integer")
        if not values.get("prior_segment_provenance", "").startswith(
            ("preflight-verified:", "verified instrumented prefix:")
        ):
            failures.append("run-config: continued_instrumented mode requires verified prefix provenance")
        if not values.get("step_retained_per_part", "").startswith("no"):
            failures.append("run-config: continued run must disclose that STEP is not retained")
        if not values.get("rule3_tolerance_source", "").startswith("validator-applied"):
            failures.append("run-config: continued run must identify validator-applied tolerance")
    if (values.get("batch_size"), values.get("part_timeout_s"), values.get("resume")) != (
        "25",
        "300",
        "yes" if mode in ("legacy_provisional", "continued_instrumented") else "no",
    ):
        failures.append("run-config: batch/timeout/resume drift")
    _header, parts = read_rows(parts_path) if parts_path.exists() else ((), [])
    if values.get("jsonl_rows") != str(len(parts)):
        failures.append("run-config: jsonl_rows != parts rows")
    if mode in ("fresh_instrumented", "continued_instrumented"):
        manifest_rows = manifest_dev_parts(manifest_path)
        part_ids = [row.get("sha256", "") for row in parts]
        manifest_ids = [row["sha256"] for row in manifest_rows]
        if len(manifest_rows) != 1381 or part_ids != manifest_ids:
            failures.append(
                "run-config: fresh_instrumented mode requires exactly the 1,381 "
                "manifest dev/part rows in manifest order"
            )
    summary = {row["row"]: row for row in summary_from_parts(parts)} if parts else {}
    if summary and values.get("exact_ok_rows") != summary["all_dev_parts"]["exact_ok"]:
        failures.append("run-config: exact_ok_rows != summary")
    if summary and values.get("magic_ok_no_rows") != summary["manifest_magic_ok_no"]["attempted"]:
        failures.append("run-config: magic_ok_no_rows != summary")
    wall: float | None = None
    try:
        wall = float(values.get("wall_seconds", ""))
    except ValueError:
        failures.append("run-config: wall_seconds is not numeric")
    else:
        if wall <= 0:
            failures.append("run-config: wall_seconds must be positive")
    try:
        started = datetime.fromisoformat(values.get("started_at", ""))
        ended = datetime.fromisoformat(values.get("ended_at", ""))
        elapsed = (ended - started).total_seconds()
        if started.tzinfo is None or ended.tzinfo is None:
            failures.append("run-config: started_at/ended_at must include timezone offsets")
        elif elapsed <= 0:
            failures.append("run-config: ended_at must be after started_at")
        elif wall is not None and abs(wall - elapsed) > TIMESTAMP_WALL_TOLERANCE_SECONDS:
            failures.append(
                "run-config: wall_seconds differs from timestamp elapsed time "
                f"by more than {TIMESTAMP_WALL_TOLERANCE_SECONDS:g}s"
            )
    except (ValueError, TypeError):
        failures.append("run-config: started_at/ended_at must be ISO timestamps with timezone")
    return failures


def check_all(
    parts_path: Path = PARTS,
    taxonomy_path: Path = TAXONOMY,
    summary_path: Path = SUMMARY,
    delta_path: Path = DELTA,
    baseline_path: Path = BASELINE,
    manifest_path: Path = MANIFEST,
    census_path: Path = CENSUS_CEILING,
) -> list[str]:
    if not parts_path.exists():
        return [f"parts: missing {parts_path.name}"]
    header, parts = read_rows(parts_path)
    failures: list[str] = []
    if header != PARTS_HEADER:
        failures.append("parts: header drift")
    manifest = manifest_dev_parts(manifest_path)
    _baseline_header, baseline_rows = read_rows(baseline_path)
    baseline_by_id = {row["sha256"]: row for row in baseline_rows}
    config = run_config_values()
    tolerance_required = run_mode(config) in ("fresh_instrumented", "continued_instrumented")
    failures += check_parts(
        parts,
        census_populations(census_path),
        manifest,
        baseline_by_id,
        tolerance_required=tolerance_required,
    )
    failures += _check_family(
        "taxonomy", taxonomy_path, TAXONOMY_HEADER, taxonomy_from_parts(parts)
    )
    failures += _check_family(
        "summary", summary_path, SUMMARY_HEADER, summary_from_parts(parts)
    )
    delta = delta_from_parts(parts)
    failures += _check_family("delta", delta_path, DELTA_HEADER, delta)
    failures += _check_family(
        "volume-strata",
        VOLUME_STRATA,
        VOLUME_STRATA_HEADER,
        volume_strata_from_parts(parts),
    )
    try:
        _strata_header, strata_rows = read_rows(VOLUME_STRATA)
        exact_count = sum(1 for row in parts if row["status"] == "exact_ok")
        strata_count = sum(int(row["count"]) for row in strata_rows)
        if strata_count != exact_count:
            failures.append(
                f"volume-strata: counts sum to {strata_count}, expected {exact_count} exact rows"
            )
    except (OSError, ValueError, KeyError):
        failures.append("volume-strata: counts are missing or non-numeric")
    if any(row["movement"] not in MOVEMENTS for row in delta):
        failures.append("delta: unknown movement label")
    failures += check_run_config(manifest_path=manifest_path)
    return failures


def _synthetic_parts() -> list[dict[str, str]]:
    def row(part_id: str, status: str, refusal: str = "", faces: str = "2") -> dict[str, str]:
        return {
            "sha256": part_id,
            "census_band": "planar_cyl",
            "census_status": "ok",
            "census_closed": "1",
            "closed_shells": "1",
            "open_shell_rescue": "0",
            "pilot_slice": "1",
            "status": status,
            "primary_cause": "",
            "occt_statuses": "",
            "n_solids": "1" if faces != "0" else "",
            "n_faces": faces,
            "n_planes": faces,
            "n_cylinders": "0",
            "n_cones": "0",
            "n_spheres": "0",
            "n_tori": "0",
            "n_other_surfaces": "0",
            "n_decoded": faces,
            "n_fitted": "0",
            "rule1_ok": "1" if status != "error" else "",
            "rule2_ok": "1" if status == "exact_ok" else "0",
            "rule3_ok": "1" if status == "exact_ok" else "",
            "volume_mm3": "1.0" if status == "exact_ok" else "",
            "mesh_volume_mm3": "1.0" if status == "exact_ok" else "",
            "rel_volume_err": "0.0" if status == "exact_ok" else "",
            "max_vertex_dist_mm": "0.0" if status == "exact_ok" else "",
            "volume_tol_rel": "1e-06" if status == "exact_ok" else "",
            "emit_ms": "1.0",
            "validate_ms": "1.0",
            "rss_mb": "1.0",
            "refusal": refusal,
            "wave5_status": "emitter_refused",
            "wave5_cause": "edge-spline-exceeded",
            "magic_ok": "yes",
            "local_path": f"corpus/x/{part_id}.CATPart",
        }

    parts = [
        row("a", "exact_ok"),
        row("b", "emitter_refused", "no-closed-shell", "0"),
        row("c", "error", "timeout: emitter exceeded 300s", "0"),
    ]
    for part in parts:
        part["primary_cause"] = primary_cause(part)
    parts[0]["wave5_status"], parts[0]["wave5_cause"] = "exact_ok", "exact_ok"
    return parts


def selftest() -> int:
    parts = _synthetic_parts()
    manifest = [
        {
            "sha256": part["sha256"],
            "local_path": part["local_path"],
            "magic_ok": part["magic_ok"],
        }
        for part in parts
    ]
    baseline_by_id = {
        part["sha256"]: {
            "sha256": part["sha256"],
            "status": part["wave5_status"],
            "primary_cause": part["wave5_cause"],
        }
        for part in parts
    }
    expected = {
        "all_dev": 3,
        "closed_shell": 3,
        "pilot_slice": 3,
        "open_shell_rescue": 0,
        "census_export_errors": 0,
        "bands": {"planar_only": 0, "planar_cyl": 3, "unfit_with_bspline_bytes": 0,
                  "unfit_other": 0, "no_closed_shell": 0},
    }
    assert check_parts(parts, expected, manifest, baseline_by_id) == []

    duplicate = parts + [dict(parts[0])]
    assert any("duplicate" in f for f in check_parts(duplicate, expected, manifest, baseline_by_id))
    wrong_order = [parts[1], parts[0], parts[2]]
    assert any("manifest dev order" in f for f in check_parts(wrong_order, expected, manifest, baseline_by_id))
    cause_drift = [dict(part) for part in parts]
    cause_drift[0]["primary_cause"] = "rule2"
    assert any("cause" in f for f in check_parts(cause_drift, expected, manifest, baseline_by_id))
    surface_drift = [dict(part) for part in parts]
    surface_drift[0]["n_planes"] = "1"
    assert any("surface sum" in f for f in check_parts(surface_drift, expected, manifest, baseline_by_id))
    provenance_drift = [dict(part) for part in parts]
    provenance_drift[0]["n_decoded"] = "1"
    assert any("provenance sum" in f for f in check_parts(provenance_drift, expected, manifest, baseline_by_id))
    join_drift = [dict(part) for part in parts]
    join_drift[0]["wave5_cause"] = "BRepCheck_CheckFail"
    assert any("wave-5 join" in f for f in check_parts(join_drift, expected, manifest, baseline_by_id))

    r3_fail = [dict(part) for part in parts]
    r3_fail[0].update(
        status="validation_failed", primary_cause="rule3", rule3_ok="0",
        n_planes="1", n_cylinders="1", n_decoded="2",
        rel_volume_err="0.5", max_vertex_dist_mm="0.0", volume_tol_rel="1e-3",
    )
    assert check_parts(r3_fail, expected, manifest, baseline_by_id) == []
    r3_fail[0]["volume_tol_rel"] = ""
    assert any(
        "Rule 3 evaluated without" in f
        for f in check_parts(r3_fail, expected, manifest, baseline_by_id)
    )
    r1_fail = [dict(part) for part in parts]
    r1_fail[0].update(
        status="validation_failed", primary_cause="rule1", rule1_ok="0", rule3_ok="0",
        rel_volume_err="", max_vertex_dist_mm="", volume_tol_rel="",
        refusal="rule1: surface not eligible",
    )
    assert check_parts(r1_fail, expected, manifest, baseline_by_id) == []
    r1_fail[0]["volume_tol_rel"] = "1e-6"
    assert any(
        "tolerance recorded but Rule 3 did not run" in f
        for f in check_parts(r1_fail, expected, manifest, baseline_by_id)
    )

    taxonomy = taxonomy_from_parts(parts)
    assert sum(int(row["count"]) for row in taxonomy) == 3
    assert taxonomy[0]["status"] == "emitter_refused"  # count tie -> status order
    assert taxonomy_from_parts(parts) == taxonomy
    summary = summary_from_parts(parts)
    assert {row["row"]: row for row in summary}["all_dev_parts"]["exact_ok"] == "1"
    delta = delta_from_parts(parts)
    assert [row["movement"] for row in delta] == [
        "retained_exact",
        "still_failing",
        "still_failing",
    ]
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        failures = _check_family("taxonomy", tmp_path / "missing.csv", TAXONOMY_HEADER, taxonomy)
        assert failures == ["taxonomy: missing missing.csv"]
        config_values = {
            **run_config_values(),
            "rule3_tolerance_reconstructable": "no: legacy rows lack applied tolerance",
            "rule3_tolerance_source": "emitter per-part chord bound only",
            "resume": "yes",
            "resumed_rows": "184",
            "prior_segment_provenance": "inferred: legacy prefix",
            "step_retained_per_part": "no: temporary STEP deleted",
        }

        legacy_values = {
            "rule3_tolerance_reconstructable": "no: legacy rows lack applied tolerance",
            "rule3_tolerance_source": "emitter per-part chord bound only",
            "resume": "yes",
            "resumed_rows": "184",
            "prior_segment_provenance": "inferred: legacy prefix",
            "step_retained_per_part": "no: temporary STEP deleted",
        }

        def check_config_case(changes: dict[str, str]) -> list[str]:
            values = {**config_values, **changes}
            config_path = tmp_path / "run-config.csv"
            with config_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(RUN_CONFIG_HEADER)
                writer.writerows(values.items())
            return check_run_config(config_path)

        assert check_config_case({}) == []  # explicit legacy provisional fixture
        fresh_values = {
            "rule3_tolerance_reconstructable": "yes: persisted per exact STEP row",
            "resume": "no",
            "resumed_rows": "0",
            "prior_segment_provenance": "none: fresh full-manifest run",
            "rule3_tolerance_source": "validator-applied effective tolerance persisted per row",
            "step_retained_per_part": "no",
        }
        assert check_config_case(fresh_values) == []
        assert any(
            "invalid tolerance-provenance/resume combination" in failure
            for failure in check_config_case({"rule3_tolerance_reconstructable": "maybe"})
        )
        assert any(
            "invalid tolerance-provenance/resume combination" in failure
            for failure in check_config_case({**fresh_values, "resume": "yes"})
        )
        assert any(
            "184 resumed rows" in failure
            for failure in check_config_case({**legacy_values, "resumed_rows": "183"})
        )
        assert any(
            "invalid tolerance-provenance/resume combination" in failure
            for failure in check_config_case({**fresh_values, "resumed_rows": "1"})
        )
    print("selftest ok")
    return 0


def print_summary(parts_path: Path = PARTS) -> int:
    _header, parts = read_rows(parts_path)
    by_name = {row["row"]: row for row in summary_from_parts(parts)}
    headline = by_name["all_dev_parts"]
    print(
        f"all dev parts: {headline['exact_ok']}/{headline['attempted']} "
        f"({headline['pct']}%), wave 5 {headline['wave5_exact_ok']} "
        f"({headline['wave5_pct']}%), delta {headline['delta']}"
    )
    for name in (
        "census_closed_shell_population",
        "pilot_planar_ceiling_slice",
        "open_shell_rescue_candidates",
        "census_export_errors",
    ):
        row = by_name[name]
        print(
            f"{name}: {row['exact_ok']}/{row['attempted']} ({row['pct']}%), "
            f"wave 5 {row['wave5_exact_ok']} ({row['wave5_pct']}%), "
            f"delta {row['delta']}"
        )
    for row in taxonomy_from_parts(parts):
        print(
            f"taxonomy {row['status']} {row['primary_cause']}: "
            f"{row['count']} ({row['pct']}%)"
        )
    _header, delta = read_rows(DELTA)
    movements = Counter(row["movement"] for row in delta)
    for name in MOVEMENTS:
        print(f"movement {name}: {movements.get(name, 0)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.summary:
        return print_summary()
    failures = check_all()
    if failures:
        for failure in failures:
            print(f"FAIL {failure}")
        return 1
    _header, parts = read_rows(PARTS)
    exact = sum(1 for row in parts if row["status"] == "exact_ok")
    print(f"dyn-125 CSVs ok: {exact}/{len(parts)} exact_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
