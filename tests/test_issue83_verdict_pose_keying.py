"""Per-occurrence oracle pose keying in the Issue #83 harness.

``evaluate_step_instances`` used to resolve a product's pose with
``transform_for(product_name)`` -- occurrence 0 -- for every solid of that
product. These tests pin the dyn-73 wiring: a per-occurrence list is
consumed in occurrence order, so the second solid of a product gets the
second pose, and a solid beyond the resolved occurrences keeps the labelled
identity fallback instead of borrowing another solid's placement.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "triage"))
sys.path.insert(0, str(ROOT / "src"))

import issue83_verdict as v  # noqa: E402
import step_oracle_fidelity as sof  # noqa: E402


def _solid(eid: int, product: str = "PART") -> sof.Solid:
    return sof.Solid("S", eid, f"body-{eid}", product,
                     [sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))])


def _capture_placed(monkeypatch) -> list[tuple]:
    """Record the placed oracle face origins ``pair_solids`` receives."""
    seen: list[tuple] = []

    def fake_pair_solids(candidates, placed, band=sof.STANDARD, allowed=None):
        seen.extend(s.faces[0].params["origin"] for s in placed)
        return {}

    monkeypatch.setattr(sof, "pair_solids", fake_pair_solids)
    return seen


def test_second_solid_consumes_second_occurrence_pose(monkeypatch):
    oracle = [_solid(0), _solid(1)]
    mine = [_solid(10)]
    first = sof.Transform(translation=(100.0, 0.0, 0.0), label="occ0")
    second = sof.Transform(translation=(200.0, 0.0, 0.0), label="occ1")
    seen = _capture_placed(monkeypatch)

    v.evaluate_step_instances("S", oracle, mine, {"PART": [first, second]},
                              join_rows=[])

    assert seen == [(100.0, 0.0, 0.0), (200.0, 0.0, 0.0)]


def test_solid_beyond_occurrences_keeps_labelled_identity(monkeypatch):
    oracle = [_solid(0), _solid(1), _solid(2)]
    mine = [_solid(10)]
    first = sof.Transform(translation=(100.0, 0.0, 0.0), label="occ0")
    second = sof.Transform(translation=(200.0, 0.0, 0.0), label="occ1")
    seen = _capture_placed(monkeypatch)

    v.evaluate_step_instances("S", oracle, mine, {"PART": [first, second]},
                              join_rows=[])

    # the third solid is not given occurrence 0's (or 1's) pose
    assert seen == [(100.0, 0.0, 0.0), (200.0, 0.0, 0.0), (0.0, 0.0, 0.0)]
