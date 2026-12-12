"""dyn-128 phase 2: tolerance-source pin.

Phase 2 is allowed to change search strategy, parameterisation and
numerical robustness.  It is **not** allowed to move the metric.  This
test fails if any of the registered tolerance sources move: the tight
and relaxed spline bounds, the two helpers that derive a per-edge
budget from the endpoints, the hard resource cap, the emitter's metric
defaults, or the OCCT validator's rule-1/rule-3 limits.
"""

from __future__ import annotations

import importlib.util
import inspect
import sys
from pathlib import Path

from catpart.brep import exact_solid

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"
EMITTER = REPO_ROOT / "scripts" / "triage" / "exact_step_emitter.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _plane(max_mm: float) -> exact_solid.FaceSurface:
    return exact_solid.FaceSurface(
        entity="PLANE",
        params={"normal": (0.0, 0.0, 1.0), "origin": (0.0, 0.0, 0.0)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _cylinder(max_mm: float = 0.0) -> exact_solid.FaceSurface:
    return exact_solid.FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "radius": 5.0,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _cone(max_mm: float = 0.0) -> exact_solid.FaceSurface:
    return exact_solid.FaceSurface(
        entity="CONICAL_SURFACE",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "radius": 5.0,
            "semi_angle": 0.5,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def test_spline_tolerance_constants_are_pinned() -> None:
    assert exact_solid.SPLINE_SURFACE_TOLERANCE_MM == 5e-5
    assert exact_solid.RELAXED_SPLINE_TOLERANCE_MM == 1e-3
    assert exact_solid._SPLINE_MAX_DATA_POINTS == 400
    assert exact_solid.ANALYTIC_EDGE_TOLERANCE_MM == 5e-5
    assert exact_solid.EDGE_REFIT_TOLERANCE_MM == 2e-3


def test_spline_surface_tolerance_helper_is_pinned() -> None:
    surface_a = _plane(0.0)
    surface_b = _cylinder()
    assert exact_solid._spline_surface_tolerance(
        surface_a, surface_b, ((5.0, 0.0, 0.0), (5.0, 0.0, 0.0))
    ) == 5e-5
    # A vertex outside the tight bound raises the floor to the measured
    # endpoint residual, never below 5e-5.
    assert exact_solid._spline_surface_tolerance(
        surface_a, surface_b, ((5.0, 0.0, 2.5e-4), (5.0, 0.0, 0.0))
    ) == 2.5e-4


def test_relaxed_spline_tolerance_helper_is_pinned() -> None:
    tight = 5e-5
    assert (
        exact_solid._relaxed_spline_tolerance(
            _cylinder(), _cylinder(), tight
        )
        == tight
    )
    assert (
        exact_solid._relaxed_spline_tolerance(
            _plane(0.0), _cylinder(), tight
        )
        == tight
    )
    assert (
        exact_solid._relaxed_spline_tolerance(
            _plane(0.0), _cone(), tight
        )
        == 1e-3
    )
    assert (
        exact_solid._relaxed_spline_tolerance(
            _plane(0.0), _cone(), 2e-3
        )
        == 2e-3
    )


def test_validator_and_emitter_metric_defaults_are_pinned() -> None:
    validator = _load("exact_step_validate_dyn128_pin", VALIDATOR)
    assert validator.MAX_VERTEX_DIST_MM == 1e-3
    assert validator.PLANE_VOLUME_TOL_REL == 1e-6

    emitter = _load("exact_step_emitter_dyn128_pin", EMITTER)
    defaults = inspect.signature(emitter.emit_exact_step).parameters
    assert defaults["merge_cosurface"].default is True
    assert defaults["tol_mm"].default == 1e-3
    assert defaults["shell_closure"].default is True
    assert defaults["planar_caps"].default is False
    assert defaults["absorb_slivers"].default is None
