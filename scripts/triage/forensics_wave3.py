#!/usr/bin/env python3
"""Forensic cross-tab of the cp-07c wave-3 exact-STEP pilot (data only).

The cp-07c pilot attempted the 477 ``dev`` ceiling parts
(92 ``planar_only`` + 385 ``planar_cyl``) through the exact STEP
pipeline and got 266 exact-valid (55.77%).  This script does not change
the pipeline; it joins the pilot with geometry and manifest facts to say
where the next gains are.

Inputs (all paths are arguments):

* the pilot runtime JSONL (``pilot.jsonl``, not committed);
* the committed pilot parts CSV (ceiling class, status, primary cause);
* the committed corpus manifest (repo, detected CATIA version,
  ``local_path``), joined by ``sha256``;
* the corpus root (only the ``dev`` files of this pilot are opened);
* the committed TR-1700 CATIA STEP oracle join CSV.

Outputs:

* ``exact-step-wave3-forensics-by-part.csv`` - one row per pilot part:
  status/cause, bbox extents, max |coordinate| and the float32 ULP at
  that magnitude, triangle/face counts, fitted cylinder count and radius
  range, repo, detected version, and refusal details parsed from the
  JSONL (only the fields the JSONL actually carries).
* ``exact-step-wave3-forensics-summary.csv`` - the separability tables
  and derived counts (``--summary-out``).

``--rerun-refit`` additionally re-runs the emitter on the non-exact
parts and records which corner-refit check fired (residual vs
displacement) and its magnitude.  The pilot JSONL only stores the
refusal *code* for those rows, so this re-measurement is the only way to
see the magnitude; it is deterministic under the checkout that runs it
and the ``rerun_*`` columns name it as a re-measurement, not pilot data.

Split hygiene: only ``split == dev`` parts of the pilot are ever opened;
the held-out manifests and corpora are not read.

``--selftest`` exercises the pure helpers on synthetic values and needs
neither the corpus nor the JSONL.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import importlib
import json
import math
import mmap
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_PILOT_PARTS = DATA / "exact-step-wave3-pilot-parts.csv"
DEFAULT_JOIN = DATA / "catia-step-oracle-join.csv"
DEFAULT_PART_OUT = DATA / "exact-step-wave3-forensics-by-part.csv"
DEFAULT_SUMMARY_OUT = DATA / "exact-step-wave3-forensics-summary.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")

#: The corner-refit displacement limit (``CORNER_REFIT_TOLERANCE_MM`` in
#: ``exact_solid``); the scale-aware question is asked against this.
CORNER_TOL_MM = 2e-3

#: The absolute residual limit after a corner Gauss-Newton refit.
CORNER_RESIDUAL_TOL_MM = 1e-9

#: float32 has a 24-bit significand.
F32_SIGNIFICAND_BITS = 24

#: Cylinder fit cap copied from the cp-03 H1 census (deterministic
#: triangle stride) so a huge extended-header record cannot dominate.
CYL_FIT_MAX_POINTS = 48

SCALE_FACTORS = (1, 2, 4, 8)

PART_HEADER = (
    "sha256",
    "ceiling_class",
    "status",
    "primary_cause",
    "repo",
    "detected_version",
    "local_path",
    "n_triangles",
    "n_faces_jsonl",
    "n_face_groups",
    "n_planes_fit",
    "n_cylinders_fit",
    "cyl_radius_min_mm",
    "cyl_radius_max_mm",
    "bbox_x_mm",
    "bbox_y_mm",
    "bbox_z_mm",
    "bbox_diag_mm",
    "max_abs_coord_mm",
    "f32_ulp_mm",
    "corner_tol_mm",
    "tol_in_ulps",
    "refusal_raw",
    "refusal_corner_vertex",
    "refusal_face_types",
    "refusal_displacement_mm",
    "refusal_limit_mm",
    "refusal_residual_mm",
    "refusal_rel_volume_err",
    "refusal_volume_tol_mm3",
    "worker_stderr",
    "rerun_refusal",
    "rerun_check",
    "rerun_value_mm",
    "rerun_limit_mm",
    "rerun_vertex",
)

SUMMARY_HEADER = (
    "table",
    "bucket",
    "parts",
    "exact_ok",
    "corner",
    "edge",
    "rule3",
    "other",
    "pass_rate_pct",
    "metric",
    "value",
)

FACE_BUCKETS = (0, 1, 6, 12, 24, 48, 96, 192, 384)
CYL_BUCKETS = (0, 1, 4, 8, 16, 32)

_FLOAT = r"[0-9.eE+-]+"


# ---------------------------------------------------------------------------
# Numeric helpers
# ---------------------------------------------------------------------------


def float32_ulp(value: float) -> float:
    """Spacing of float32 numbers at ``|value|`` (mm).

    ``value`` is a magnitude in mm.  A float32 has a 24-bit significand,
    so at exponent ``e = floor(log2(|value|))`` the spacing is
    ``2 ** (e - 23)``.  Zero returns the smallest subnormal spacing.
    """
    magnitude = abs(float(value))
    if not math.isfinite(magnitude):
        return math.nan
    if magnitude == 0.0:
        return 2.0**-149
    exponent = math.floor(math.log2(magnitude))
    return 2.0 ** (exponent - (F32_SIGNIFICAND_BITS - 1))


def bbox_stats(vertices: Iterable[Sequence[float]]) -> dict[str, float]:
    """Axis-aligned bbox of ``vertices``: extents, diagonal, max |coord|."""
    lows = [math.inf, math.inf, math.inf]
    highs = [-math.inf, -math.inf, -math.inf]
    max_abs = 0.0
    count = 0
    for vertex in vertices:
        count += 1
        for axis in range(3):
            component = float(vertex[axis])
            lows[axis] = min(lows[axis], component)
            highs[axis] = max(highs[axis], component)
            max_abs = max(max_abs, abs(component))
    if count == 0:
        return {
            "x": 0.0, "y": 0.0, "z": 0.0, "diag": 0.0, "max_abs": 0.0,
        }
    extents = [highs[axis] - lows[axis] for axis in range(3)]
    return {
        "x": extents[0],
        "y": extents[1],
        "z": extents[2],
        "diag": math.sqrt(sum(extent * extent for extent in extents)),
        "max_abs": max_abs,
    }


def decade_bucket(value: float) -> str:
    """``10^k-10^(k+1)`` label of a positive magnitude (``<0`` for 0)."""
    if value is None or value <= 0:
        return "<=0"
    exponent = math.floor(math.log10(value))
    low = 10.0**exponent
    return f"{low:g}-{low * 10:g}"


def count_bucket(value: int, edges: Sequence[int]) -> str:
    """Half-open bucket label ``[edges[i], edges[i+1])`` (last edge open)."""
    for index in range(len(edges) - 1):
        if value < edges[index + 1]:
            if edges[index] == 0 and edges[index + 1] == 1:
                return "0"
            return f"{edges[index]}-{edges[index + 1] - 1}"
    return f"{edges[-1]}+"


# ---------------------------------------------------------------------------
# Refusal parsing
# ---------------------------------------------------------------------------


def _search(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text)
    return float(match.group(1)) if match else None


def parse_refusal(text: str | None) -> dict[str, Any]:
    """Fields carried by a refusal string (blank when absent).

    The corner-refit and edge-spline refusals in the pilot JSONL are the
    bare code, so their vertex/displacement fields are empty here; the
    rule3 and worker strings do carry numbers and a stderr tail.
    """
    raw = text or ""
    parsed: dict[str, Any] = {
        "raw": raw,
        "corner_vertex": None,
        "face_types": "",
        "displacement_mm": None,
        "limit_mm": None,
        "residual_mm": None,
        "rel_volume_err": None,
        "volume_tol_mm3": None,
        "worker_stderr": "",
    }
    vertex = re.search(r"vertex (\d+)", raw)
    if vertex:
        parsed["corner_vertex"] = int(vertex.group(1))
    parsed["displacement_mm"] = _search(rf"moved ({_FLOAT}) mm", raw)
    if parsed["displacement_mm"] is None:
        parsed["displacement_mm"] = _search(rf"max_vertex_dist_mm=({_FLOAT})", raw)
    parsed["limit_mm"] = _search(rf"limit ({_FLOAT}) mm", raw)
    parsed["residual_mm"] = _search(rf"residual ({_FLOAT}) mm", raw)
    parsed["rel_volume_err"] = _search(rf"rel_volume_err=({_FLOAT})", raw)
    parsed["volume_tol_mm3"] = _search(rf"tol volume=({_FLOAT})", raw)
    tail = raw.split("stderr tail:", 1)
    if len(tail) == 2:
        parsed["worker_stderr"] = tail[1].strip()
    return parsed


def classify_refit(code: str, message: str) -> str:
    """Which corner/edge refit check a raised message came from."""
    if "residual" in message:
        return "residual"
    if "refit moved" in message:
        return "displacement"
    if "projection moved" in message:
        return "edge-anchor"
    if "off the refit line" in message:
        return "edge-line"
    if "singular" in message:
        return "singular"
    if "not finite" in message:
        return "nonfinite"
    if "collapsed" in message:
        return "collapsed"
    if "incomplete" in message:
        return "incomplete-curve"
    return code


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------


def classify_groups(
    vertices: Sequence[Sequence[float]], groups: Iterable[Any]
) -> dict[str, Any]:
    """Fit each face group (plane first, then capped cylinder).

    The same rule as the cp-03 H1 census, so the cylinder count is
    comparable with the pilot's ``ceiling_class``.  Returns counts and
    the cylinder radius range.
    """
    from catpart.brep.surface_fit import fit_cylinder_group, fit_plane_group

    planes = cylinders = 0
    radii: list[float] = []
    groups = list(groups)
    for group in groups:
        try:
            plane = fit_plane_group(vertices, group)
        except Exception:  # noqa: BLE001 - a fit failure is data, not a crash
            plane = None
        if plane is not None:
            planes += 1
            continue
        triangles = getattr(group, "triangles", ())
        max_triangles = max(8, CYL_FIT_MAX_POINTS // 3)
        if len(triangles) > max_triangles:
            step = math.ceil(len(triangles) / max_triangles)
            group = dataclasses.replace(group, triangles=triangles[::step])
        try:
            cylinder = fit_cylinder_group(vertices, group)
        except Exception:  # noqa: BLE001
            cylinder = None
        if cylinder is not None:
            cylinders += 1
            radius = cylinder.params.get("radius")
            if radius is not None:
                radii.append(float(radius))
    return {
        "n_groups": len(groups),
        "n_planes": planes,
        "n_cylinders": cylinders,
        "radius_min": min(radii) if radii else None,
        "radius_max": max(radii) if radii else None,
    }


def decode_part(path: Path) -> tuple[list[Any], list[Any], list[Any]]:
    """Decode one CATPart to ``(vertices, triangles, face groups)``."""
    from catpart.geometry.export import export_mesh_with_faces

    with open(path, "rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, triangles, groups = export_mesh_with_faces(data)
        finally:
            data.close()
    return vertices, triangles, groups


def _corpus_path(corpus_root: Path, local_path: str) -> Path:
    path = Path(local_path)
    return path if path.is_absolute() else corpus_root / path


# ---------------------------------------------------------------------------
# Optional refit re-measurement
# ---------------------------------------------------------------------------


def rerun_refit(path: Path) -> dict[str, Any]:
    """Re-run the emitter and report which refit check fired, with value.

    The pilot JSONL stores only the refusal code for corner/edge rows.
    ``ExactSolidError`` is patched for the duration of the call so the
    raised message (vertex, value, limit) is captured; it is restored in
    a ``finally`` block.  Deterministic for a fixed checkout.
    """
    from catpart.brep.exact_solid import ExactSolidError

    triage_dir = str(ROOT / "scripts" / "triage")
    if triage_dir not in sys.path:
        sys.path.insert(0, triage_dir)
    emitter = importlib.import_module("exact_step_emitter")

    captured: list[tuple[str, str]] = []
    original = ExactSolidError.__init__

    def _capture(self, code, message=""):
        captured.append((code, message))
        original(self, code, message)

    ExactSolidError.__init__ = _capture
    try:
        export, _vertices, _triangles = emitter.emit_exact_step(path)
        refusal = export.refusal
    finally:
        ExactSolidError.__init__ = original
    if not captured:
        return {"refusal": refusal, "check": "now_ok" if refusal is None else "", "value": None, "limit": None, "vertex": None}
    code, message = captured[-1]
    return {
        "refusal": refusal,
        "check": classify_refit(code, message),
        "value": _search(rf"(?:residual|moved) ({_FLOAT}) mm", message),
        "limit": _search(rf"limit ({_FLOAT}) mm", message),
        "vertex": int(m.group(1)) if (m := re.search(r"vertex (\d+)", message)) else None,
    }


# ---------------------------------------------------------------------------
# Loading and the per-part CSV
# ---------------------------------------------------------------------------


def load_manifest(path: Path) -> dict[str, dict[str, str]]:
    """``sha256 -> manifest row`` for the committed corpus manifest."""
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["sha256"]: row for row in csv.DictReader(handle)}


def load_pilot_parts(path: Path) -> dict[str, dict[str, str]]:
    """``sha256 -> committed pilot row``."""
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["sha256"]: row for row in csv.DictReader(handle)}


def load_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    """``sha256 -> runtime record``, streamed line by line."""
    records: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            records[record["part_id"]] = record
    return records


def _fmt(value: Any) -> str:
    """CSV cell: empty for None, round-trip repr for floats."""
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        return repr(value)
    return str(value)


def build_part_rows(
    *,
    jsonl: dict[str, dict[str, Any]],
    pilot_parts: dict[str, dict[str, str]],
    manifest: dict[str, dict[str, str]],
    corpus_root: Path,
    rerun: bool,
) -> list[dict[str, str]]:
    """One forensic row per pilot part, sorted by sha256."""
    rows: list[dict[str, str]] = []
    for sha256 in sorted(pilot_parts):
        pilot = pilot_parts[sha256]
        runtime = jsonl[sha256]
        manifest_row = manifest[sha256]
        local_path = manifest_row["local_path"]
        refusal = parse_refusal(runtime.get("refusal"))
        face_types = ";".join(
            f"{name}:{count}"
            for name, count in sorted((runtime.get("by_surface") or {}).items())
        )

        geometry: dict[str, Any] = {}
        error = ""
        try:
            vertices, triangles, groups = decode_part(
                _corpus_path(corpus_root, local_path)
            )
            geometry = {
                "n_triangles": len(triangles),
                **bbox_stats(vertices),
                **classify_groups(vertices, groups),
            }
        except Exception as exc:  # noqa: BLE001 - record, never abort the sweep
            error = f"decode-failed:{type(exc).__name__}:{exc}"

        max_abs = geometry.get("max_abs", 0.0)
        ulp = float32_ulp(max_abs) if geometry else None
        rerun_fields: dict[str, Any] = {
            "refusal": "", "check": "", "value": None, "limit": None, "vertex": None,
        }
        if rerun and runtime.get("status") != "exact_ok":
            try:
                rerun_fields = rerun_refit(_corpus_path(corpus_root, local_path))
            except Exception as exc:  # noqa: BLE001
                rerun_fields = {
                    "refusal": f"rerun-failed:{type(exc).__name__}:{exc}",
                    "check": "", "value": None, "limit": None, "vertex": None,
                }

        row = {
            "sha256": sha256,
            "ceiling_class": pilot["ceiling_class"],
            "status": runtime.get("status", ""),
            "primary_cause": pilot["primary_cause"],
            "repo": manifest_row.get("repo", ""),
            "detected_version": manifest_row.get("detected_version", ""),
            "local_path": local_path,
            "n_triangles": geometry.get("n_triangles"),
            "n_faces_jsonl": runtime.get("n_faces"),
            "n_face_groups": geometry.get("n_groups"),
            "n_planes_fit": geometry.get("n_planes"),
            "n_cylinders_fit": geometry.get("n_cylinders"),
            "cyl_radius_min_mm": geometry.get("radius_min"),
            "cyl_radius_max_mm": geometry.get("radius_max"),
            "bbox_x_mm": geometry.get("x"),
            "bbox_y_mm": geometry.get("y"),
            "bbox_z_mm": geometry.get("z"),
            "bbox_diag_mm": geometry.get("diag"),
            "max_abs_coord_mm": geometry.get("max_abs"),
            "f32_ulp_mm": ulp,
            "corner_tol_mm": CORNER_TOL_MM,
            "tol_in_ulps": (CORNER_TOL_MM / ulp) if ulp else None,
            "refusal_raw": refusal["raw"],
            "refusal_corner_vertex": refusal["corner_vertex"],
            "refusal_face_types": face_types,
            "refusal_displacement_mm": refusal["displacement_mm"],
            "refusal_limit_mm": refusal["limit_mm"],
            "refusal_residual_mm": refusal["residual_mm"],
            "refusal_rel_volume_err": refusal["rel_volume_err"],
            "refusal_volume_tol_mm3": refusal["volume_tol_mm3"],
            "worker_stderr": refusal["worker_stderr"],
            "rerun_refusal": rerun_fields["refusal"],
            "rerun_check": rerun_fields["check"],
            "rerun_value_mm": rerun_fields["value"],
            "rerun_limit_mm": rerun_fields["limit"],
            "rerun_vertex": rerun_fields["vertex"],
        }
        if error:
            row["refusal_raw"] = (row["refusal_raw"] + " " + error).strip()
        rows.append({key: _fmt(row.get(key)) for key in PART_HEADER})
    return rows


# ---------------------------------------------------------------------------
# Summary tables
# ---------------------------------------------------------------------------


def cramers_v(pairs: Sequence[tuple[str, str]]) -> float:
    """Cramér's V for a 2 x k contingency table of (bucket, outcome).

    ``outcome`` has exactly two values in the caller.  Returns 0 when a
    margin is degenerate.  V grows with bucket count, so compare it only
    between properties with a similar number of populated buckets.
    """
    if not pairs:
        return 0.0
    n = len(pairs)
    rows = Counter(outcome for _bucket, outcome in pairs)
    cols = Counter(bucket for bucket, _outcome in pairs)
    if len(rows) < 2 or len(cols) < 2:
        return 0.0
    cells = Counter(pairs)
    chi2 = 0.0
    for outcome in rows:
        for bucket in cols:
            observed = cells.get((bucket, outcome), 0)
            expected = rows[outcome] * cols[bucket] / n
            if expected > 0:
                chi2 += (observed - expected) ** 2 / expected
    denominator = n * (min(len(rows), len(cols)) - 1)
    return math.sqrt(chi2 / denominator) if denominator else 0.0


def _outcome(primary_cause: str) -> str:
    if primary_cause == "exact_ok":
        return "exact_ok"
    if primary_cause.startswith("corner-refit"):
        return "corner"
    if primary_cause.startswith("edge-spline"):
        return "edge"
    if primary_cause.startswith("rule3"):
        return "rule3"
    return "other"


def _num(cell: str) -> float | None:
    if cell == "":
        return None
    try:
        value = float(cell)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _int(cell: str) -> int:
    value = _num(cell)
    return int(value) if value is not None else 0


def _bucket_rows(
    table: str, rows: Sequence[dict[str, str]], key: Any
) -> list[dict[str, str]]:
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    out: list[dict[str, str]] = []
    for bucket in sorted(groups):
        members = groups[bucket]
        counts = Counter(_outcome(member["primary_cause"]) for member in members)
        exact = counts["exact_ok"]
        out.append(
            {
                "table": table,
                "bucket": bucket,
                "parts": str(len(members)),
                "exact_ok": str(exact),
                "corner": str(counts["corner"]),
                "edge": str(counts["edge"]),
                "rule3": str(counts["rule3"]),
                "other": str(counts["other"]),
                "pass_rate_pct": f"{100.0 * exact / len(members):.2f}",
                "metric": "",
                "value": "",
            }
        )
    return out


def _analysis(table: str, bucket: str, metric: str, value: Any, **counts: int) -> dict[str, str]:
    row = {
        "table": table,
        "bucket": bucket,
        "parts": str(counts.get("parts", 0)),
        "exact_ok": str(counts.get("exact_ok", 0)),
        "corner": str(counts.get("corner", 0)),
        "edge": str(counts.get("edge", 0)),
        "rule3": str(counts.get("rule3", 0)),
        "other": str(counts.get("other", 0)),
        "pass_rate_pct": "",
        "metric": metric,
        "value": _fmt(value),
    }
    return row


def _join_by_stem(join_csv: Path) -> dict[str, list[dict[str, str]]]:
    index: dict[str, list[dict[str, str]]] = defaultdict(list)
    with join_csv.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            for stem in (row.get("catpart_stem") or "").split(";"):
                stem = stem.strip()
                if stem:
                    index[stem].append(row)
    return index


def build_summary_rows(
    part_rows: Sequence[dict[str, str]], join_csv: Path
) -> list[dict[str, str]]:
    """Separability tables, refit distributions, rescue counts, TR-1700 overlap."""
    rows: list[dict[str, str]] = []
    by_id = {row["sha256"]: row for row in part_rows}

    properties = {
        "max_coord_decade": lambda row: decade_bucket(_num(row["max_abs_coord_mm"]) or 0.0),
        "bbox_diag_decade": lambda row: decade_bucket(_num(row["bbox_diag_mm"]) or 0.0),
        "face_count_bucket": lambda row: count_bucket(_int(row["n_face_groups"]), FACE_BUCKETS),
        "triangle_count_bucket": lambda row: count_bucket(
            _int(row["n_triangles"]), (0, 12, 48, 192, 768, 3072, 12288, 49152)
        ),
        "cylinder_count_bucket": lambda row: count_bucket(_int(row["n_cylinders_fit"]), CYL_BUCKETS),
        "has_cylinder": lambda row: "yes" if _int(row["n_cylinders_fit"]) else "no",
        "repo": lambda row: row["repo"],
        "version": lambda row: row["detected_version"],
        "ceiling_class": lambda row: row["ceiling_class"],
    }

    for name, key in properties.items():
        rows.extend(_bucket_rows(name, part_rows, key))

    exact = [row for row in part_rows if _outcome(row["primary_cause"]) == "exact_ok"]
    for contrast, cause in (("corner", "corner"), ("edge", "edge"), ("rule3", "rule3")):
        failures = [row for row in part_rows if _outcome(row["primary_cause"]) == cause]
        subset = exact + failures
        for name, key in properties.items():
            pairs = [(key(row), "exact_ok") for row in exact]
            pairs += [(key(row), contrast) for row in failures]
            rows.append(
                _analysis(
                    "separator",
                    f"{name}:exact_vs_{contrast}",
                    "cramers_v",
                    f"{cramers_v(pairs):.4f}",
                    parts=len(subset),
                    exact_ok=len(exact),
                )
            )

    corner_scores = {
        row["bucket"].split(":", 1)[0]: float(row["value"])
        for row in rows
        if row["table"] == "separator"
        and row["bucket"].endswith(":exact_vs_corner")
        and row["value"]
    }
    best = max(corner_scores, key=corner_scores.get) if corner_scores else ""
    rows.append(_analysis("analysis", "best_separator", "property", best))
    if best:
        rows.append(_analysis("analysis", "best_separator", "cramers_v", f"{corner_scores[best]:.4f}"))

    # Refit re-measurement distribution and scale-aware rescue counts.
    corner_rows = [row for row in part_rows if _outcome(row["primary_cause"]) == "corner"]
    edge_rows = [row for row in part_rows if _outcome(row["primary_cause"]) == "edge"]
    for label, members in (("corner", corner_rows), ("edge", edge_rows)):
        checks = Counter(row["rerun_check"] or "not_rerun" for row in members)
        for check, count in sorted(checks.items()):
            rows.append(_analysis(f"{label}_rerun_check", check, "count", count, parts=count))
        now_ok = sum(1 for row in members if row["rerun_check"] == "now_ok")
        rows.append(_analysis("analysis", f"{label}_now_ok_under_current_main", "count", now_ok))

    displacement_rows = [row for row in corner_rows if row["rerun_check"] == "displacement"]
    residual_rows = [row for row in corner_rows if row["rerun_check"] == "residual"]
    for label, members, floor in (
        ("displacement", displacement_rows, CORNER_TOL_MM),
        ("residual", residual_rows, CORNER_RESIDUAL_TOL_MM),
    ):
        values = sorted(
            value
            for value in (_num(row["rerun_value_mm"]) for row in members)
            if value is not None
        )
        for check, count in Counter(decade_bucket(value) for value in values).items():
            rows.append(_analysis(f"{label}_decade", check, "count", count, parts=count))
        if values:
            rows.append(_analysis("analysis", f"{label}_min_mm", "value", values[0]))
            rows.append(_analysis("analysis", f"{label}_median_mm", "value", statistics.median(values)))
            rows.append(_analysis("analysis", f"{label}_max_mm", "value", values[-1]))
        if label == "displacement" and values:
            below = sum(1 for value in values if value < 1e-2)
            rows.append(_analysis("analysis", "displacement_below_1e-2_mm", "count", below))
            rows.append(_analysis("analysis", "displacement_at_least_1e-2_mm", "count", len(values) - below))
        for factor in SCALE_FACTORS:
            rescuable = sum(
                1
                for row in members
                if (value := _num(row["rerun_value_mm"])) is not None
                and (ulp := _num(row["f32_ulp_mm"])) is not None
                and value <= max(floor, factor * ulp)
            )
            rows.append(
                _analysis(
                    "rescue",
                    f"{label}:k={factor}",
                    f"rescuable_of_{len(members)}",
                    rescuable,
                    parts=rescuable,
                )
            )
        # The literal formula asked by the ticket, on the same failures.
        for factor in SCALE_FACTORS:
            rescuable = sum(
                1
                for row in members
                if (value := _num(row["rerun_value_mm"])) is not None
                and (ulp := _num(row["f32_ulp_mm"])) is not None
                and value <= max(CORNER_TOL_MM, factor * ulp)
            )
            rows.append(
                _analysis(
                    "rescue_literal",
                    f"{label}:k={factor}",
                    f"rescuable_of_{len(members)}",
                    rescuable,
                    parts=rescuable,
                )
            )

    # TR-1700 oracle join overlap, by CATPart stem (many-to-many by design).
    stem_index = _join_by_stem(join_csv)
    matched: list[tuple[dict[str, str], list[dict[str, str]]]] = []
    for row in part_rows:
        stem = Path(row["local_path"]).stem
        if stem in stem_index:
            matched.append((row, stem_index[stem]))
    rows.append(
        _analysis(
            "tr1700_overlap",
            "pilot_parts_with_stem",
            "count",
            len(matched),
            parts=len(matched),
            corner=sum(1 for row, _ in matched if _outcome(row["primary_cause"]) == "corner"),
            exact_ok=sum(1 for row, _ in matched if _outcome(row["primary_cause"]) == "exact_ok"),
        )
    )
    classes: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row, joins in matched:
        for join in joins:
            classes[join.get("ceiling_class") or "unknown"].append(row)
    for ceiling, members in sorted(classes.items()):
        rows.append(
            _analysis(
                "tr1700_overlap_ceiling",
                ceiling,
                "pilot_parts",
                len(members),
                parts=len(members),
                corner=sum(1 for row in members if _outcome(row["primary_cause"]) == "corner"),
                exact_ok=sum(1 for row in members if _outcome(row["primary_cause"]) == "exact_ok"),
                edge=sum(1 for row in members if _outcome(row["primary_cause"]) == "edge"),
                rule3=sum(1 for row in members if _outcome(row["primary_cause"]) == "rule3"),
            )
        )
    del by_id
    return rows


# ---------------------------------------------------------------------------
# I/O
# ---------------------------------------------------------------------------


def write_csv(path: Path, header: Sequence[str], rows: Sequence[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in header})


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def run_selftest() -> int:
    """Synthetic checks for every pure helper (no corpus, no JSONL)."""
    failures: list[str] = []

    def check(condition: bool, label: str) -> None:
        if not condition:
            failures.append(label)

    # float32 ULP: 1.0 -> 2^-23, 1024.0 -> 2^(10-23), 0 -> subnormal.
    check(float32_ulp(1.0) == 2.0**-23, "ulp(1)")
    check(float32_ulp(1024.0) == 2.0 ** (10 - 23), "ulp(1024)")
    check(float32_ulp(0.0) == 2.0**-149, "ulp(0)")

    # bbox: unit-ish box with one negative coordinate.
    stats = bbox_stats([(0, 0, 0), (1, 2, -3)])
    check(stats["x"] == 1 and stats["y"] == 2 and stats["z"] == 3, "bbox extents")
    check(stats["max_abs"] == 3, "bbox max_abs")
    check(abs(stats["diag"] - math.sqrt(14)) < 1e-12, "bbox diag")
    check(bbox_stats([])["max_abs"] == 0.0, "bbox empty")

    # Buckets.
    check(decade_bucket(0.0) == "<=0", "decade zero")
    check(decade_bucket(5.0) == "1-10", "decade 5")
    check(decade_bucket(0.02) == "0.01-0.1", "decade 0.02")
    check(count_bucket(0, FACE_BUCKETS) == "0", "count 0")
    check(count_bucket(3, FACE_BUCKETS) == "1-5", "count 3")
    check(count_bucket(6, FACE_BUCKETS) == "6-11", "count 6")
    check(count_bucket(7, FACE_BUCKETS) == "6-11", "count 7")
    check(count_bucket(999, FACE_BUCKETS) == "384+", "count 999")

    # Refusal parsing: rule3 numbers, worker tail, bare corner code.
    parsed = parse_refusal(
        "rule3: max_vertex_dist_mm=66.9 rel_volume_err=0.56 "
        "(tol volume=0.022, dist=0.001)"
    )
    check(parsed["displacement_mm"] == 66.9, "rule3 displacement")
    check(parsed["rel_volume_err"] == 0.56, "rule3 rel volume")
    check(parsed["volume_tol_mm3"] == 0.022, "rule3 volume tol")
    worker = parse_refusal("worker: worker restart after timeout/crash; stderr tail: boom")
    check(worker["worker_stderr"] == "boom", "worker stderr")
    bare = parse_refusal("corner-refit-exceeded")
    check(bare["displacement_mm"] is None and bare["corner_vertex"] is None, "bare corner")

    # Refit classification and magnitude extraction.
    check(classify_refit("corner-refit-exceeded", "vertex 3: residual 1e-06 mm after refit") == "residual", "class residual")
    check(classify_refit("corner-refit-exceeded", "vertex 3: refit moved 0.003 mm (limit 0.002 mm)") == "displacement", "class displacement")
    check(classify_refit("corner-refit-exceeded", "edge 4 collapsed to zero length after refit") == "collapsed", "class collapsed")
    check(classify_refit("corner-refit-exceeded", "vertex 1: incident surfaces are singular") == "singular", "class singular")

    # Cramér's V: perfectly separated 2x2 is 1, independent is 0.
    check(abs(cramers_v([("a", "x")] * 5 + [("b", "y")] * 5) - 1.0) < 1e-12, "V perfect")
    check(abs(cramers_v([("a", "x")] * 5 + [("a", "y")] * 5 + [("b", "x")] * 5 + [("b", "y")] * 5)) < 1e-12, "V independent")
    check(cramers_v([("a", "x")] * 5) == 0.0, "V degenerate")

    if failures:
        print("selftest failed: " + ", ".join(failures))
        return 1
    print("selftest ok")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="forensics_wave3",
        description="Data-only forensics over the cp-07c wave-3 pilot.",
    )
    parser.add_argument("--jsonl", type=Path, help="pilot runtime JSONL")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--pilot-parts", type=Path, default=DEFAULT_PILOT_PARTS)
    parser.add_argument("--join-csv", type=Path, default=DEFAULT_JOIN)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--part-out", type=Path, default=DEFAULT_PART_OUT)
    parser.add_argument("--summary-out", type=Path, default=None)
    parser.add_argument(
        "--rerun-refit",
        action="store_true",
        help="re-run the emitter on non-exact parts to capture refit check/value",
    )
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()
    if args.jsonl is None:
        parser.error("--jsonl is required unless --selftest")

    manifest = load_manifest(args.manifest)
    pilot_parts = load_pilot_parts(args.pilot_parts)
    jsonl = load_jsonl(args.jsonl)
    missing = [sha for sha in pilot_parts if sha not in jsonl or sha not in manifest]
    if missing:
        print(f"{len(missing)} pilot parts missing from JSONL/manifest", file=sys.stderr)
        return 1

    part_rows = build_part_rows(
        jsonl=jsonl,
        pilot_parts=pilot_parts,
        manifest=manifest,
        corpus_root=args.corpus_root,
        rerun=args.rerun_refit,
    )
    write_csv(args.part_out, PART_HEADER, part_rows)
    print(f"wrote {len(part_rows)} rows to {args.part_out}")

    if args.summary_out is not None:
        summary = build_summary_rows(part_rows, args.join_csv)
        write_csv(args.summary_out, SUMMARY_HEADER, summary)
        print(f"wrote {len(summary)} rows to {args.summary_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
