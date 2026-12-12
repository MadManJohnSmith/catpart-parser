#!/usr/bin/env python3
"""dyn-128 census of the ``emitter_refused,edge-spline-exceeded`` cohort.

The dyn-125 full-``dev`` run left 134 parts refused with
``edge-spline-exceeded`` (9.7031% of 1,381).  This script reproduces that
cohort with the committed manifest and records, per part and per failing
edge, *why* the S1-cap-S2 projected B-spline fallback gave up:

* the two fitted surface entities (and their fit envelope ``max_mm`` /
  ``rms_mm``),
* which analytic branch was tried first (cone / periodic / plane-cylinder
  conic) and what it returned,
* the spline attempt tolerances (tight ``5e-5`` mm and the relaxed
  ``1e-3`` mm retry), the number of interpolation passes, the largest
  control-point count, the projection-call count and the spline
  evaluation count,
* the exact failure detail, its normalised class, and the ``file:line``
  of the raise site recovered from the traceback.

The instrumentation wraps module-level functions of
:mod:`catpart.brep.exact_solid` at runtime.  It never edits that module,
never imports OCCT and never validates a STEP.  A failing edge is
recorded and replaced by a throw-away ``LINE`` so the remaining edges of
the part are still censused; the first recorded failure is therefore the
same edge the faithful renderer would have aborted on.

Output is deterministic: no timings, no RSS, fixed float formatting and
rows sorted by part SHA.  The two CSVs are written to ``--out`` (default
``/tmp/dyn128-census``, outside the repo).  Use
``--out docs/evidence/data`` to regenerate the committed family.

Usage::

    PYTHONPATH=src:scripts/triage .venv/bin/python \\
        scripts/triage/dyn128_edge_spline_census.py \\
        --corpus-root /home/alan/dev/catpart-corpus

    PYTHONPATH=src:scripts/triage .venv/bin/python \\
        scripts/triage/dyn128_edge_spline_census.py --summary

    PYTHONPATH=src:scripts/triage .venv/bin/python \\
        scripts/triage/dyn128_edge_spline_census.py --check

    PYTHONPATH=src:scripts/triage .venv/bin/python \\
        scripts/triage/dyn128_edge_spline_census.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import math
import re
import sys
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TRIAGE_DIR = Path(__file__).resolve().parent
if str(_TRIAGE_DIR) not in sys.path:
    sys.path.insert(0, str(_TRIAGE_DIR))

from exact_step_emitter import emit_exact_step  # noqa: E402

from catpart.brep import exact_solid  # noqa: E402
from catpart.brep.exact_solid import (  # noqa: E402
    EdgeCurveGeometry,
    ExactSolidError,
)

Point = tuple[float, float, float]

DEFAULT_PARTS_CSV = _REPO_ROOT / "docs/evidence/data/dyn-125-dev-parts.csv"
DEFAULT_TAXONOMY_CSV = _REPO_ROOT / "docs/evidence/data/dyn-125-dev-taxonomy.csv"
DEFAULT_MANIFEST = _REPO_ROOT / "manifests/corpus-manifest.csv"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT = Path("/tmp/dyn128-census")
COMMITTED_DIR = _REPO_ROOT / "docs/evidence/data"

PARTS_NAME = "dyn-128-edge-spline-parts.csv"
EDGES_NAME = "dyn-128-edge-spline-edges.csv"

COHORT_STATUS = "emitter_refused"
COHORT_CAUSE = "edge-spline-exceeded"

PARTS_HEADER = [
    "sha256",
    "local_path",
    "census_band",
    "status",
    "swallow_export_refusal",
    "faithful_refusal",
    "n_edges",
    "n_analytic_edges",
    "n_spline_edges",
    "n_failed_edges",
    "first_fail_edge_index",
    "first_fail_entity_pair",
    "first_fail_class",
    "max_control_points",
    "max_spline_iterations",
    "max_projection_calls",
    "min_tolerance_mm",
    "max_tolerance_mm",
    "max_worst_mm",
    "pre_edge_failure",
    "run_error",
]

EDGES_HEADER = [
    "sha256",
    "local_path",
    "edge_index",
    "surface_a",
    "surface_b",
    "entity_pair",
    "surface_a_max_mm",
    "surface_b_max_mm",
    "surface_a_rms_mm",
    "surface_b_rms_mm",
    "closed",
    "chain_points",
    "edge_length_mm",
    "endpoint_distance_mm",
    "max_abs_coord_mm",
    "analytic_branch",
    "spline_attempts",
    "tolerance_tight_mm",
    "tolerance_relaxed_mm",
    "tolerance_sought_mm",
    "max_control_points",
    "spline_iterations",
    "projection_calls",
    "projection_failures",
    "spline_evaluations",
    "worst_mm",
    "tolerance_reported_mm",
    "refusal",
    "failure_class",
    "detail",
    "raise_function",
    "raise_line",
]


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def _num(value: float | None) -> str:
    """Shortest round-trip decimal for a float, or an empty cell."""
    if value is None:
        return ""
    return repr(float(value))


def _int(value: int | None) -> str:
    return "" if value is None else str(int(value))


def _norm(vector: Sequence[float]) -> float:
    return math.sqrt(sum(component * component for component in vector))


def _sub(a: Sequence[float], b: Sequence[float]) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


# ---------------------------------------------------------------------------
# Instrumentation
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class _EdgeRecord:
    edge_index: int = 0
    surface_a: str = ""
    surface_b: str = ""
    surface_a_max_mm: float | None = None
    surface_b_max_mm: float | None = None
    surface_a_rms_mm: float | None = None
    surface_b_rms_mm: float | None = None
    closed: bool = False
    chain_points: int = 0
    edge_length_mm: float = 0.0
    endpoint_distance_mm: float = 0.0
    max_abs_coord_mm: float = 0.0
    analytic_branch: list[str] = dataclasses.field(default_factory=list)
    spline_attempts: int = 0
    spline_tolerances: list[float] = dataclasses.field(default_factory=list)
    tolerance_tight_mm: float | None = None
    tolerance_relaxed_mm: float | None = None
    max_control_points: int = 0
    spline_iterations: int = 0
    projection_calls: int = 0
    projection_failures: int = 0
    spline_evaluations: int = 0
    outcome: str = ""
    refusal: str = ""
    failure_class: str = ""
    detail: str = ""
    worst_mm: float | None = None
    tolerance_reported_mm: float | None = None
    raise_function: str = ""
    raise_line: int | None = None

    @property
    def tolerance_sought_mm(self) -> float | None:
        return self.spline_tolerances[-1] if self.spline_tolerances else None

    @property
    def entity_pair(self) -> str:
        return "|".join(sorted([self.surface_a, self.surface_b]))


_RECORDS: list[_EdgeRecord] = []
_PRE_EDGE_FAILURES: list[dict[str, str]] = []
_CURRENT: _EdgeRecord | None = None
_INSTRUMENTED = False
_ORIGINALS: dict[str, Any] = {}

_DETAIL_CLASSES = (
    ("projected B-spline cannot reach", "spline-not-reached"),
    ("Newton projection to the surface intersection diverged", "newton-diverged"),
    ("Newton projection to the surface intersection stalled", "newton-stalled"),
    ("projected B-spline refinement stagnated", "refinement-stagnated"),
    ("projected B-spline refinement did not converge", "refinement-not-converged"),
    ("B-spline interpolation system is singular", "interpolation-singular"),
    ("edge chain has zero or non-finite chord length", "zero-chord"),
    ("no projected B-spline control points", "no-control-points"),
    ("edge chain has fewer than two points", "short-chain"),
    ("closed edge chain has fewer than three points", "short-closed-chain"),
)

_CANNOT_REACH = re.compile(
    r"cannot reach (?P<tolerance>\S+) mm \(worst (?P<worst>\S+) mm\)"
)
_STALLED = re.compile(r"stalled at \((?P<values>[^)]*)\) mm")


def _classify_detail(detail: str) -> str:
    for prefix, label in _DETAIL_CLASSES:
        if detail.startswith(prefix):
            return label
    return "other"


def _parse_detail(detail: str) -> tuple[float | None, float | None]:
    """Return ``(worst_mm, tolerance_reported_mm)`` from a failure detail."""
    match = _CANNOT_REACH.search(detail)
    if match is not None:
        return float(match.group("worst")), float(match.group("tolerance"))
    match = _STALLED.search(detail)
    if match is not None:
        values = [part.strip() for part in match.group("values").split(",")]
        parsed = [abs(float(value)) for value in values if value]
        return (max(parsed) if parsed else None), None
    return None, None


def _raise_site(error: BaseException) -> tuple[str, int | None]:
    """Innermost ``exact_solid.py`` frame of the traceback."""
    function = ""
    line: int | None = None
    for frame in traceback.extract_tb(error.__traceback__):
        if Path(frame.filename).name == "exact_solid.py":
            function = frame.name
            line = frame.lineno
    return function, line


def _instrument() -> None:
    """Wrap the edge-curve helpers once; never edit the module."""
    global _INSTRUMENTED
    if _INSTRUMENTED:
        return

    originals = {
        name: getattr(exact_solid, name)
        for name in (
            "_build_edge_curve",
            "_interpolating_curve_impl",
            "_interpolate_spline",
            "_evaluate_spline",
            "_project_to_intersection",
            "_spline_surface_tolerance",
            "_relaxed_spline_tolerance",
            "_analytic_cone_edge",
            "_periodic_analytic_edge",
            "_conic_intersection",
        )
    }
    _ORIGINALS.update(originals)

    build = originals["_build_edge_curve"]
    impl = originals["_interpolating_curve_impl"]
    interpolate = originals["_interpolate_spline"]
    evaluate = originals["_evaluate_spline"]
    project = originals["_project_to_intersection"]
    tight = originals["_spline_surface_tolerance"]
    relaxed = originals["_relaxed_spline_tolerance"]
    cone = originals["_analytic_cone_edge"]
    periodic = originals["_periodic_analytic_edge"]
    conic = originals["_conic_intersection"]

    def build_edge_curve(surface_a, surface_b, chain_points, v_start, v_end):
        global _CURRENT
        points = [
            tuple(float(component) for component in point)
            for point in chain_points
        ]
        start = tuple(float(component) for component in v_start)
        end = tuple(float(component) for component in v_end)
        endpoint_distance = _norm(_sub(end, start))
        length = 0.0
        for previous, current in zip(points, points[1:]):
            length += _norm(_sub(current, previous))
        record = _EdgeRecord(
            edge_index=len(_RECORDS),
            surface_a=surface_a.entity,
            surface_b=surface_b.entity,
            surface_a_max_mm=getattr(surface_a, "max_mm", None),
            surface_b_max_mm=getattr(surface_b, "max_mm", None),
            surface_a_rms_mm=getattr(surface_a, "rms_mm", None),
            surface_b_rms_mm=getattr(surface_b, "rms_mm", None),
            closed=endpoint_distance <= 1e-9,
            chain_points=len(points),
            edge_length_mm=length,
            endpoint_distance_mm=endpoint_distance,
            max_abs_coord_mm=max(
                (
                    abs(component)
                    for point in (*points, start, end)
                    for component in point
                ),
                default=0.0,
            ),
        )
        _RECORDS.append(record)
        previous_record = _CURRENT
        _CURRENT = record
        try:
            curve = build(surface_a, surface_b, chain_points, v_start, v_end)
        except ExactSolidError as error:
            record.refusal = error.refusal
            record.detail = error.detail
            record.failure_class = _classify_detail(error.detail)
            record.worst_mm, record.tolerance_reported_mm = _parse_detail(
                error.detail
            )
            record.raise_function, record.raise_line = _raise_site(error)
            if error.refusal != "edge-spline-exceeded":
                raise
            return EdgeCurveGeometry(
                kind="LINE",
                start=start,
                end=end,
                closed=record.closed,
                direction=None,
            )
        else:
            record.outcome = f"ok:{curve.kind}"
            return curve
        finally:
            _CURRENT = previous_record

    def interpolating_curve_impl(
        surface_a, surface_b, chain_points, v_start, v_end, *, tolerance
    ):
        if _CURRENT is not None:
            _CURRENT.spline_attempts += 1
            _CURRENT.spline_tolerances.append(float(tolerance))
        return impl(
            surface_a,
            surface_b,
            chain_points,
            v_start,
            v_end,
            tolerance=tolerance,
        )

    def interpolate_spline(points, degree):
        control, knots = interpolate(points, degree)
        if _CURRENT is not None:
            _CURRENT.spline_iterations += 1
            _CURRENT.max_control_points = max(
                _CURRENT.max_control_points, len(control)
            )
        return control, knots

    def evaluate_spline(control_points, degree, knots, parameter):
        if _CURRENT is not None:
            _CURRENT.spline_evaluations += 1
        return evaluate(control_points, degree, knots, parameter)

    def project_to_intersection(
        point,
        surface_a,
        surface_b,
        *,
        tolerance_mm=exact_solid.SPLINE_SURFACE_TOLERANCE_MM,
        seed=None,
        trust_radius_mm=None,
    ):
        if _CURRENT is not None:
            _CURRENT.projection_calls += 1
        try:
            return project(
                point,
                surface_a,
                surface_b,
                tolerance_mm=tolerance_mm,
                seed=seed,
                trust_radius_mm=trust_radius_mm,
            )
        except ExactSolidError as error:
            if _CURRENT is not None:
                _CURRENT.projection_failures += 1
            else:
                # Endpoint projection before the edge-curve loop (the
                # non-corner vertex path), so no edge record exists yet.
                function, line = _raise_site(error)
                _PRE_EDGE_FAILURES.append(
                    {
                        "entity_pair": "|".join(
                            sorted([surface_a.entity, surface_b.entity])
                        ),
                        "failure_class": _classify_detail(error.detail),
                        "detail": error.detail,
                        "raise_function": function,
                        "raise_line": _int(line),
                    }
                )
            raise

    def spline_surface_tolerance(surface_a, surface_b, endpoints):
        value = tight(surface_a, surface_b, endpoints)
        if _CURRENT is not None:
            _CURRENT.tolerance_tight_mm = float(value)
        return value

    def relaxed_spline_tolerance(surface_a, surface_b, tight_mm):
        value = relaxed(surface_a, surface_b, tight_mm)
        if _CURRENT is not None:
            _CURRENT.tolerance_relaxed_mm = float(value)
        return value

    def analytic_cone_edge(*args, **kwargs):
        result = cone(*args, **kwargs)
        if _CURRENT is not None:
            _CURRENT.analytic_branch.append(
                "cone:" + ("none" if result is None else result.kind)
            )
        return result

    def periodic_analytic_edge(*args, **kwargs):
        result = periodic(*args, **kwargs)
        if _CURRENT is not None:
            _CURRENT.analytic_branch.append(
                "periodic:" + ("none" if result is None else result.kind)
            )
        return result

    def conic_intersection(plane, cylinder):
        result = conic(plane, cylinder)
        if _CURRENT is not None:
            _CURRENT.analytic_branch.append("conic:" + str(result[0]))
        return result

    exact_solid._build_edge_curve = build_edge_curve
    exact_solid._interpolating_curve_impl = interpolating_curve_impl
    exact_solid._interpolate_spline = interpolate_spline
    exact_solid._evaluate_spline = evaluate_spline
    exact_solid._project_to_intersection = project_to_intersection
    exact_solid._spline_surface_tolerance = spline_surface_tolerance
    exact_solid._relaxed_spline_tolerance = relaxed_spline_tolerance
    exact_solid._analytic_cone_edge = analytic_cone_edge
    exact_solid._periodic_analytic_edge = periodic_analytic_edge
    exact_solid._conic_intersection = conic_intersection
    _INSTRUMENTED = True


# ---------------------------------------------------------------------------
# Cohort loading
# ---------------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _taxonomy_cohort_count(taxonomy: Path) -> int:
    for row in _read_csv(taxonomy):
        if row["status"] == COHORT_STATUS and row["primary_cause"] == COHORT_CAUSE:
            return int(row["count"])
    raise SystemExit(
        f"{taxonomy}: no {COHORT_STATUS},{COHORT_CAUSE} row in the taxonomy"
    )


def _manifest_paths(manifest: Path) -> dict[str, str]:
    return {
        row["sha256"]: row["local_path"]
        for row in _read_csv(manifest)
        if row.get("kind") == "part" and row.get("local_path")
    }


def load_cohort(parts_csv: Path, taxonomy: Path, manifest: Path) -> list[dict[str, str]]:
    """The committed cohort, resolved through the manifest, sorted by SHA."""
    expected = _taxonomy_cohort_count(taxonomy)
    paths = _manifest_paths(manifest)
    cohort = [
        row
        for row in _read_csv(parts_csv)
        if row["status"] == COHORT_STATUS and row["primary_cause"] == COHORT_CAUSE
    ]
    if len(cohort) != expected:
        raise SystemExit(
            f"cohort mismatch: parts CSV has {len(cohort)}, taxonomy says {expected}"
        )
    for row in cohort:
        manifest_path = paths.get(row["sha256"])
        if manifest_path is None:
            raise SystemExit(f"{row['sha256']}: not a part row in {manifest}")
        if row["local_path"] and row["local_path"] != manifest_path:
            raise SystemExit(
                f"{row['sha256']}: parts CSV path {row['local_path']!r} != "
                f"manifest {manifest_path!r}"
            )
        row["local_path"] = manifest_path
    return sorted(cohort, key=lambda row: row["sha256"])


# ---------------------------------------------------------------------------
# Census
# ---------------------------------------------------------------------------


def _part_row(part: dict[str, str], export, error: str) -> dict[str, str]:
    failed = [record for record in _RECORDS if record.refusal]
    spline = [record for record in _RECORDS if record.spline_attempts]
    analytic = [
        record
        for record in _RECORDS
        if record.outcome in {"ok:LINE", "ok:CIRCLE", "ok:ELLIPSE"}
    ]
    first = failed[0] if failed else None
    pre_edge = _PRE_EDGE_FAILURES[0] if first is None and _PRE_EDGE_FAILURES else None
    tolerances = [
        value
        for record in failed
        for value in (record.tolerance_sought_mm,)
        if value is not None
    ]
    worst = [record.worst_mm for record in failed if record.worst_mm is not None]
    export_refusal = (
        getattr(export, "refusal", None) if export is not None else None
    )
    if first is not None:
        status = "refused"
        faithful_refusal = first.refusal
    elif error:
        status = "error"
        faithful_refusal = ""
    else:
        status = "emitted" if export_refusal is None else "refused"
        faithful_refusal = export_refusal or ""
    return {
        "sha256": part["sha256"],
        "local_path": part["local_path"],
        "census_band": part["census_band"],
        "status": status,
        "swallow_export_refusal": export_refusal or "",
        "faithful_refusal": faithful_refusal,
        "n_edges": _int(len(_RECORDS)),
        "n_analytic_edges": _int(len(analytic)),
        "n_spline_edges": _int(len(spline)),
        "n_failed_edges": _int(len(failed)),
        "first_fail_edge_index": _int(first.edge_index) if first else "",
        "first_fail_entity_pair": (
            first.entity_pair if first else (pre_edge["entity_pair"] if pre_edge else "")
        ),
        "first_fail_class": (
            first.failure_class
            if first
            else (pre_edge["failure_class"] if pre_edge else "")
        ),
        "max_control_points": _int(
            max((record.max_control_points for record in failed), default=0)
        ),
        "max_spline_iterations": _int(
            max((record.spline_iterations for record in failed), default=0)
        ),
        "max_projection_calls": _int(
            max((record.projection_calls for record in failed), default=0)
        ),
        "min_tolerance_mm": _num(min(tolerances)) if tolerances else "",
        "max_tolerance_mm": _num(max(tolerances)) if tolerances else "",
        "max_worst_mm": _num(max(worst)) if worst else "",
        "pre_edge_failure": (
            ":".join(
                [
                    pre_edge["raise_function"],
                    pre_edge["raise_line"],
                    pre_edge["failure_class"],
                    pre_edge["entity_pair"],
                ]
            )
            if pre_edge
            else ""
        ),
        "run_error": error,
    }


def _edge_row(part: dict[str, str], record: _EdgeRecord) -> dict[str, str]:
    return {
        "sha256": part["sha256"],
        "local_path": part["local_path"],
        "edge_index": _int(record.edge_index),
        "surface_a": record.surface_a,
        "surface_b": record.surface_b,
        "entity_pair": record.entity_pair,
        "surface_a_max_mm": _num(record.surface_a_max_mm),
        "surface_b_max_mm": _num(record.surface_b_max_mm),
        "surface_a_rms_mm": _num(record.surface_a_rms_mm),
        "surface_b_rms_mm": _num(record.surface_b_rms_mm),
        "closed": "1" if record.closed else "0",
        "chain_points": _int(record.chain_points),
        "edge_length_mm": _num(record.edge_length_mm),
        "endpoint_distance_mm": _num(record.endpoint_distance_mm),
        "max_abs_coord_mm": _num(record.max_abs_coord_mm),
        "analytic_branch": ";".join(record.analytic_branch) or "none",
        "spline_attempts": _int(record.spline_attempts),
        "tolerance_tight_mm": _num(record.tolerance_tight_mm),
        "tolerance_relaxed_mm": _num(record.tolerance_relaxed_mm),
        "tolerance_sought_mm": _num(record.tolerance_sought_mm),
        "max_control_points": _int(record.max_control_points),
        "spline_iterations": _int(record.spline_iterations),
        "projection_calls": _int(record.projection_calls),
        "projection_failures": _int(record.projection_failures),
        "spline_evaluations": _int(record.spline_evaluations),
        "worst_mm": _num(record.worst_mm),
        "tolerance_reported_mm": _num(record.tolerance_reported_mm),
        "refusal": record.refusal,
        "failure_class": record.failure_class,
        "detail": record.detail,
        "raise_function": record.raise_function,
        "raise_line": _int(record.raise_line),
    }


def run_census(
    cohort: Sequence[dict[str, str]], corpus_root: Path
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    _instrument()
    part_rows: list[dict[str, str]] = []
    edge_rows: list[dict[str, str]] = []
    for part in cohort:
        path = corpus_root / part["local_path"]
        _RECORDS.clear()
        _PRE_EDGE_FAILURES.clear()
        error = ""
        export = None
        try:
            export, _vertices, _triangles = emit_exact_step(
                path,
                merge_cosurface=True,
                tol_mm=1e-3,
                shell_closure=True,
                planar_caps=False,
                absorb_slivers=False,
            )
        except Exception as exc:  # noqa: BLE001 - census keeps going
            error = f"{type(exc).__name__}: {exc}"
        part_rows.append(_part_row(part, export, error))
        for record in _RECORDS:
            if record.refusal:
                edge_rows.append(_edge_row(part, record))
    part_rows.sort(key=lambda row: (row["sha256"], row["local_path"]))
    edge_rows.sort(key=lambda row: (row["sha256"], int(row["edge_index"])))
    return part_rows, edge_rows


# ---------------------------------------------------------------------------
# CSV IO
# ---------------------------------------------------------------------------


def write_csv(
    path: Path, header: Sequence[str], rows: Iterable[dict[str, str]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(header), lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_family(
    out: Path,
    part_rows: Sequence[dict[str, str]],
    edge_rows: Sequence[dict[str, str]],
) -> tuple[Path, Path]:
    parts_path = out / PARTS_NAME
    edges_path = out / EDGES_NAME
    write_csv(parts_path, PARTS_HEADER, part_rows)
    write_csv(edges_path, EDGES_HEADER, edge_rows)
    return parts_path, edges_path


def read_family(out: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    return _read_csv(out / PARTS_NAME), _read_csv(out / EDGES_NAME)


# ---------------------------------------------------------------------------
# Mechanical check and summary
# ---------------------------------------------------------------------------


def check_family(
    part_rows: Sequence[dict[str, str]],
    edge_rows: Sequence[dict[str, str]],
    expected_cohort: int | None = None,
) -> list[str]:
    """Structural checks over one census family; returns the problems."""
    problems: list[str] = []
    if expected_cohort is not None and len(part_rows) != expected_cohort:
        problems.append(
            f"parts rows {len(part_rows)} != expected cohort {expected_cohort}"
        )
    if not part_rows:
        problems.append("parts CSV is empty")
    by_sha: dict[str, list[dict[str, str]]] = {}
    for row in edge_rows:
        by_sha.setdefault(row["sha256"], []).append(row)
        if row["refusal"] != COHORT_CAUSE:
            problems.append(
                f"{row['sha256']}#{row['edge_index']}: refusal {row['refusal']!r}"
            )
        if not row["raise_function"] or not row["raise_line"]:
            problems.append(
                f"{row['sha256']}#{row['edge_index']}: missing raise site"
            )
        pair = row["entity_pair"].split("|")
        if len(pair) != 2 or pair != sorted(pair):
            problems.append(
                f"{row['sha256']}#{row['edge_index']}: bad entity_pair "
                f"{row['entity_pair']!r}"
            )
        for column in (
            "edge_length_mm",
            "endpoint_distance_mm",
            "max_abs_coord_mm",
            "max_control_points",
            "spline_iterations",
            "projection_calls",
        ):
            try:
                float(row[column])
            except ValueError:
                problems.append(
                    f"{row['sha256']}#{row['edge_index']}: {column} not numeric"
                )
    seen: set[str] = set()
    for row in part_rows:
        sha = row["sha256"]
        if sha in seen:
            problems.append(f"{sha}: duplicate part row")
        seen.add(sha)
        failures = by_sha.get(sha, [])
        if int(row["n_failed_edges"]) != len(failures):
            problems.append(
                f"{sha}: n_failed_edges {row['n_failed_edges']} != "
                f"{len(failures)} edge rows"
            )
        if failures:
            indexes = [int(item["edge_index"]) for item in failures]
            if row["first_fail_edge_index"] != str(min(indexes)):
                problems.append(f"{sha}: first_fail_edge_index mismatch")
            if row["first_fail_entity_pair"] != failures[0]["entity_pair"]:
                problems.append(f"{sha}: first_fail_entity_pair mismatch")
        elif row["status"] == "refused" and not row["pre_edge_failure"]:
            problems.append(f"{sha}: refused with no failing edge row")
        if row["pre_edge_failure"]:
            fields = row["pre_edge_failure"].split(":")
            if len(fields) != 4 or not fields[1].isdigit():
                problems.append(f"{sha}: bad pre_edge_failure")
            elif failures:
                problems.append(f"{sha}: pre-edge failure alongside edge failures")
    for sha, rows in by_sha.items():
        if sha not in seen:
            problems.append(f"{sha}: edge rows without a part row")
        ordered = [int(row["edge_index"]) for row in rows]
        if ordered != sorted(ordered) or len(set(ordered)) != len(ordered):
            problems.append(f"{sha}: edge indexes not unique/sorted")
    if part_rows != sorted(part_rows, key=lambda row: row["sha256"]):
        problems.append("part rows are not sorted by sha256")
    return problems


def _summary(
    part_rows: Sequence[dict[str, str]], edge_rows: Sequence[dict[str, str]]
) -> None:
    print(f"parts: {len(part_rows)}  failing edges: {len(edge_rows)}")
    print("part status:", dict(Counter(row["status"] for row in part_rows)))
    print(
        "failure classes:",
        dict(Counter(row["failure_class"] for row in edge_rows).most_common()),
    )
    print(
        "entity pairs:",
        dict(Counter(row["entity_pair"] for row in edge_rows).most_common()),
    )
    print(
        "sought tolerances:",
        dict(
            Counter(
                row["tolerance_sought_mm"] for row in edge_rows
            ).most_common()
        ),
    )
    print(
        "raise sites:",
        dict(
            Counter(
                f"{row['raise_function']}:{row['raise_line']}"
                for row in edge_rows
            ).most_common()
        ),
    )
    multi = [row for row in part_rows if int(row["n_failed_edges"]) > 1]
    print(f"parts with >1 failing edge: {len(multi)}")
    controls = sorted(int(row["max_control_points"]) for row in edge_rows)
    if controls:
        print(
            f"control points: min {controls[0]} median "
            f"{controls[len(controls) // 2]} max {controls[-1]}"
        )


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _selftest() -> int:
    failures: list[str] = []
    cases = {
        "projected B-spline cannot reach 0.001 mm (worst 0.002 mm)": (
            "spline-not-reached",
            0.002,
            0.001,
        ),
        "Newton projection to the surface intersection stalled at (0.1, -0.2) mm": (
            "newton-stalled",
            0.2,
            None,
        ),
        "projected B-spline refinement stagnated": (
            "refinement-stagnated",
            None,
            None,
        ),
        "B-spline interpolation system is singular": (
            "interpolation-singular",
            None,
            None,
        ),
        "something new": ("other", None, None),
    }
    for detail, (label, worst, tolerance) in cases.items():
        if _classify_detail(detail) != label:
            failures.append(
                f"class {detail!r}: {_classify_detail(detail)} != {label}"
            )
        got_worst, got_tolerance = _parse_detail(detail)
        if got_worst != worst or got_tolerance != tolerance:
            failures.append(
                f"parse {detail!r}: {(got_worst, got_tolerance)} != "
                f"{(worst, tolerance)}"
            )
    try:
        exact_solid._chord_parameters([(0.0, 0.0, 0.0)])
    except ExactSolidError as error:
        function, line = _raise_site(error)
        if function != "_chord_parameters" or not line:
            failures.append(f"raise site: {(function, line)}")
    else:
        failures.append("zero chord did not raise")

    part = {
        "sha256": "a" * 64,
        "local_path": "corpus/x/y.CATPart",
        "census_band": "unfit_other",
    }
    records = [
        _EdgeRecord(
            edge_index=0,
            surface_a="CYLINDRICAL_SURFACE",
            surface_b="CYLINDRICAL_SURFACE",
            outcome="ok:CIRCLE",
        ),
        _EdgeRecord(
            edge_index=1,
            surface_a="PLANE",
            surface_b="B_SPLINE_SURFACE_WITH_KNOTS",
            spline_attempts=2,
            spline_tolerances=[5e-5, 1e-3],
            max_control_points=12,
            spline_iterations=3,
            projection_calls=7,
            refusal="edge-spline-exceeded",
            failure_class="spline-not-reached",
            detail="projected B-spline cannot reach 0.001 mm (worst 0.002 mm)",
            worst_mm=0.002,
            tolerance_reported_mm=0.001,
            raise_function="_interpolating_curve_impl",
            raise_line=1425,
        ),
    ]
    global _RECORDS
    saved = _RECORDS
    _RECORDS = records
    try:
        part_row = _part_row(part, None, "")
        edge_row = _edge_row(part, records[1])
    finally:
        _RECORDS = saved
    if part_row["n_failed_edges"] != "1" or part_row["status"] != "refused":
        failures.append(f"part row: {part_row}")
    if edge_row["entity_pair"] != "B_SPLINE_SURFACE_WITH_KNOTS|PLANE":
        failures.append(f"entity pair: {edge_row['entity_pair']}")
    if edge_row["tolerance_sought_mm"] != "0.001":
        failures.append(f"sought tolerance: {edge_row['tolerance_sought_mm']}")

    import tempfile

    with tempfile.TemporaryDirectory(prefix="dyn128-selftest-") as directory:
        out = Path(directory)
        write_family(out, [part_row], [edge_row])
        parts, edges = read_family(out)
        problems = check_family(parts, edges, expected_cohort=None)
        if problems:
            failures.extend(problems)
        # A corrupted family must be rejected, not silently accepted.
        broken = [dict(edges[0])]
        broken[0]["refusal"] = "other"
        if not check_family(parts, broken):
            failures.append("checker accepted a bad refusal")

    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    print("selftest ok: detail classes, raise site, CSV round-trip and checker")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="dyn-128 edge-spline-exceeded census (instrumentation only, "
        "no edits to exact_solid.py, no OCCT)."
    )
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS_CSV)
    parser.add_argument("--taxonomy", type=Path, default=DEFAULT_TAXONOMY_CSV)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="output directory (default /tmp/dyn128-census; use "
        "docs/evidence/data for the committed family)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="census only the first N cohort parts of the slice (0 = all)",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="skip the first N cohort parts (chunked runs)",
    )
    parser.add_argument(
        "--merge",
        type=Path,
        nargs="+",
        metavar="DIR",
        help="merge chunk directories into --out (no corpus access)",
    )
    parser.add_argument(
        "--summary", action="store_true", help="summarise --out"
    )
    parser.add_argument(
        "--check", action="store_true", help="mechanically check --out"
    )
    parser.add_argument(
        "--selftest", action="store_true", help="no corpus needed"
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.selftest:
        return _selftest()

    if args.merge:
        part_rows: list[dict[str, str]] = []
        edge_rows: list[dict[str, str]] = []
        for directory in args.merge:
            chunk_parts, chunk_edges = read_family(directory)
            part_rows.extend(chunk_parts)
            edge_rows.extend(chunk_edges)
        part_rows.sort(key=lambda row: (row["sha256"], row["local_path"]))
        edge_rows.sort(key=lambda row: (row["sha256"], int(row["edge_index"])))
        duplicates = len(part_rows) - len({row["sha256"] for row in part_rows})
        if duplicates:
            print(
                f"merge FAIL: {duplicates} duplicate part rows", file=sys.stderr
            )
            return 1
        parts_path, edges_path = write_family(args.out, part_rows, edge_rows)
        print(f"wrote {parts_path} ({len(part_rows)} parts)")
        print(f"wrote {edges_path} ({len(edge_rows)} failing edges)")
        return 0

    if args.summary or args.check:
        part_rows, edge_rows = read_family(args.out)
        expected = None
        if args.parts_csv.is_file() and args.taxonomy.is_file():
            expected = _taxonomy_cohort_count(args.taxonomy)
        if args.check:
            problems = check_family(part_rows, edge_rows, expected)
            if problems:
                for problem in problems:
                    print(f"check FAIL: {problem}", file=sys.stderr)
                return 1
            print("check ok")
            return 0
        _summary(part_rows, edge_rows)
        return 0

    cohort = load_cohort(args.parts_csv, args.taxonomy, args.manifest)
    cohort = cohort[args.offset :]
    if args.limit > 0:
        cohort = cohort[: args.limit]
    part_rows, edge_rows = run_census(cohort, args.corpus_root)
    parts_path, edges_path = write_family(args.out, part_rows, edge_rows)
    print(f"wrote {parts_path} ({len(part_rows)} parts)")
    print(f"wrote {edges_path} ({len(edge_rows)} failing edges)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
