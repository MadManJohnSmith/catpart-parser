"""The w6_laya_fit serving gate (``route == "auto"`` + ``probabilities``).

Pins the gate the 12:17 laya-fit-metrics.json was scored under: only
auto-routed answers with non-empty ``probabilities`` count toward the
gated confusion; raw ``confidence`` never gates an answer in. Also pins
the draft-integrated ``route_record`` tolerance for a missing
``report_kind``. Pure unit tests over synthetic dicts — no laya import,
no models, no network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import router  # noqa: E402
from w6_laya_fit import evaluate, gate_decision, route_record  # noqa: E402


def test_auto_route_with_probabilities_counts():
    assert gate_decision(
        {"route": "auto", "probabilities": {"pass": 0.9, "check:not-manifold": 0.1}}
    ) == (True, "pass")


def test_argmax_picks_max_probability():
    assert gate_decision(
        {"route": "auto", "probabilities": {"pass": 0.2, "check:empty-mesh": 0.8}}
    ) == (True, "check:empty-mesh")


def test_missing_route_is_gated_out():
    assert gate_decision({"probabilities": {"pass": 1.0}}) == (False, None)


def test_non_auto_route_is_gated_out():
    assert gate_decision(
        {"route": "manual", "probabilities": {"pass": 1.0}, "confidence": 1.0}
    ) == (False, None)


def test_auto_route_without_probabilities_is_gated_out():
    assert gate_decision({"route": "auto", "probabilities": {}}) == (False, None)
    assert gate_decision({"route": "auto"}) == (False, None)


def test_empty_answer_and_none_are_gated_out():
    assert gate_decision({}) == (False, None)
    assert gate_decision(None) == (False, None)


def test_confidence_never_gates_in():
    # the documented gate: high raw confidence with a non-auto route does
    # not count — only route/probabilities do
    ans = {"route": "conformal", "confidence": 0.99, "probabilities": {"pass": 1.0}}
    assert gate_decision(ans) == (False, None)


def test_route_record_tolerates_missing_report_kind():
    # draft integration: records without report_kind route by class
    rec = {
        "path": "p.CATPart",
        "source": "corpus",
        "error_class": "not-manifold",
        "failed_check": "",
        "l2_status": "fail",
        "open_class": "",
        "warnings": [],
        "triangle_count": 10,
        "vertex_count": 12,
        "display_points": 3,
        "display_segments": 0,
        "size_bytes": 100,
        "containers": ["CGMGeom"],
    }
    assert route_record(rec) is not None
    assert router.route(route_record(rec)).bucket == "known_seam_not_manifold"


def test_evaluate_writes_route_without_name_error(tmp_path):
    # regression: the gate_decision() extraction dropped the `route` local
    # in evaluate(), NameErroring on the first verdict — stub agent, no
    # laya, no network
    rec = {
        "path": "smoke.CATPart",
        "source": "corpus",
        "version_family": "V5-6R2019",
        "classification": "solid",
        "error_class": "not-manifold",
        "failed_check": "",
        "open_class": "",
        "warnings": [],
        "triangle_count": 10,
        "vertex_count": 12,
        "degenerate_triangle_count": 0,
        "display_points": 3,
        "display_segments": 0,
        "mesh_manifold": None,
        "mesh_closed": None,
        "boundary_edge_count": 0,
        "size_bytes": 100,
        "containers": ["CGMGeom"],
        "seconds": 0.0,
        "fail_family": "check:not-manifold",
    }
    pred = {
        "answers": {
            "fail_family": {
                "route": "auto",
                "choice": "check:not-manifold",
                "probabilities": {"check:not-manifold": 0.7, "pass": 0.3},
            }
        }
    }

    class StubAgent:
        def predict_batch(self, states, questions):
            return [pred for _ in states]

    out = evaluate("smoke", [rec], StubAgent(), {}, tmp_path)
    row = json.loads((tmp_path / "w6-verdicts-smoke.jsonl").read_text().splitlines()[0])
    assert row["route"] == "auto"
    assert row["truth"] == "check:not-manifold"
    assert out["auto_routed"] == 1
    assert out["gated_out"] == 0
