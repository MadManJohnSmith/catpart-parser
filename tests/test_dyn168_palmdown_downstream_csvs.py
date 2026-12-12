"""dyn-168: pin the PalmDown5motors2 downstream stage probe CSV.

The CSV is the committed evidence for where this part's geometry is
lost between the dyn-151 located store and the L2 empty-mesh verdict.
These tests only recount rows of that CSV; they never reopen the
corpus binary.
"""

import csv
from pathlib import Path

CSV = (
    Path(__file__).resolve().parents[1]
    / "docs/evidence/data/dyn-168-palmdown-downstream.csv"
)
SHA256 = "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0"


def _rows():
    with CSV.open(newline="") as fh:
        return list(csv.DictReader(fh))


def _by(rows, stage, metric):
    matches = [r for r in rows if r["stage"] == stage and r["metric"] == metric]
    assert len(matches) == 1, (stage, metric, len(matches))
    return matches[0]


def test_dyn168_csv_recounts_the_stage_chain():
    rows = _rows()
    assert _by(rows, "file", "bytes")["value"] == "237851950"
    assert _by(rows, "file", "sha256")["value"] == SHA256
    # Locator: shipped-law CATStdCont span (dyn-151's lead, reproduced).
    locator = _by(rows, "locator", "stdcont_0_span")
    assert locator["value"] == "located"
    assert "tail_law=shipped" in locator["detail"]
    assert "container=stdcont" in locator["detail"]
    assert "body_bytes=24685851" in locator["detail"]
    # Pool decoder: 3 groups, composite-space routing.
    assert _by(rows, "pool-decoder", "pool_groups")["value"] == "3"
    assert _by(rows, "pool-decoder", "pool_vertices")["value"] == "93522"
    assert _by(rows, "pool-decoder", "has_composite_space")["value"] == "True"
    assert (
        _by(rows, "pool-decoder", "vertex_records_in_body")["value"] == "93530"
    )
    # The loss point: 1 uncovered distinct pool vertex in rep 0 only.
    rep0 = _by(rows, "mixedwrite-absorption", "rep0")
    assert "missing=1" in rep0["value"]
    assert "elem=64538" in rep0["value"]
    assert "distinct=64539" in rep0["value"]
    assert "missing=0" in _by(rows, "mixedwrite-absorption", "rep1")["value"]
    assert "missing=0" in _by(rows, "mixedwrite-absorption", "rep2")["value"]
    # Store export raises undecoded-variant; the full route then
    # reaches the L2 gate with an empty mesh.
    assert (
        _by(rows, "store-export", "error_class")["value"]
        == "undecoded-variant"
    )
    assert _by(rows, "mesh", "vertex_count")["value"] == "0"
    assert _by(rows, "mesh", "triangle_count")["value"] == "0"
    assert _by(rows, "mesh", "l2_failed_check")["value"] == "empty-mesh"
