"""The opt-in record-set component exporter (dyn-77 pilot).

Built on the dyn-76 evidence: a no-pool composite store can carry many
token-node record sets, each with its own element space, facet records
and placement.  The shipped reading exports one of them; the opt-in
path exports every one as an independent component, preserving local
point/face ids.  The default export must stay byte-for-byte unchanged,
and malformed or ambiguous sets must fail closed.
"""

from __future__ import annotations

import json

import pytest

from catpart.geometry import export
from catpart.geometry.errors import ExportError
from catpart.schema import load_schema
from catpart.schema.validate import validate
from fixtures_gen import build_fixture

TWO_SETS = "geometry-unrouted-elementspace-two-record-sets"
MALFORMED_SECOND = "geometry-unrouted-elementspace-two-record-sets-malformed-second"


def _data(variant: str) -> bytes:
    return build_fixture("part", seed=7, variant=variant)


def test_default_export_still_emits_one_record_set():
    """The shipped reading is untouched: set 0 only, no opt-in block."""
    summary, vertices, triangles = export._export_data(_data(TWO_SETS))
    assert summary["vertex_count"] == 12
    assert summary["triangle_count"] == 12
    assert len(vertices) == 12
    assert len(triangles) == 12
    assert "record_sets" not in summary
    validate(summary, load_schema("export-summary-v1"))


def test_opt_in_exports_each_record_set_as_an_independent_component():
    result = export.export_record_set_components(_data(TWO_SETS))
    assert len(result.components) == 2
    first, second = result.components
    for component in result.components:
        assert len(component.points) == 12
        assert len(component.triangles) == 12
        assert component.mesh["manifold"] and component.mesh["closed"]
        # local point ids: every triangle indexes this component's points
        assert max(max(t) for t in component.triangles) < len(component.points)
    # independent face-id spaces: both start at 0 and name the same six
    # local records, never a renamed global id
    assert first.face_groups[0].face_id == second.face_groups[0].face_id == 0
    assert [g.face_id for g in first.face_groups] == [
        g.face_id for g in second.face_groups
    ]
    # placement is preserved per component (the second box is +200 in y)
    assert second.centroid == pytest.approx(
        (first.centroid[0], first.centroid[1] + 200.0, first.centroid[2])
    )
    assert second.bbox_min == pytest.approx(
        (first.bbox_min[0], first.bbox_min[1] + 200.0, first.bbox_min[2])
    )
    assert result.summary["record_sets"][0]["face_ids"] == list(range(6))
    assert result.summary["record_sets"][1]["face_ids"] == list(range(6))
    validate(result.summary, load_schema("export-summary-v1"))


def test_malformed_second_set_keeps_default_and_fails_opt_in_closed():
    data = _data(MALFORMED_SECOND)
    summary, _vertices, _triangles = export._export_data(data)
    assert summary["vertex_count"] == 12
    assert summary["triangle_count"] == 12
    with pytest.raises(ExportError) as caught:
        export.export_record_set_components(data)
    assert caught.value.error_class == "undecoded-variant"
    assert "record set 1" in caught.value.detail


def test_pool_groups_are_ambiguous_and_refused():
    data = _data("geometry-composite-law")
    with pytest.raises(ExportError) as caught:
        export.export_record_set_components(data)
    assert "ambiguous" in caught.value.detail
    assert "pool group" in caught.value.detail


def test_opt_in_is_deterministic():
    first = export.export_record_set_components(_data(TWO_SETS))
    second = export.export_record_set_components(_data(TWO_SETS))
    assert first == second
    assert json.dumps(first.summary, sort_keys=True) == json.dumps(
        second.summary, sort_keys=True
    )
