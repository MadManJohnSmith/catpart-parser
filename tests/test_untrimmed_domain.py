"""The untrimmed-domain check: the 2026-11-29 phase-4 audit's B-spline debt.

Every tessellated surface is meshed over its FULL parametric knot domain.
The record tail (152/154 B two-lane and patch, 141..3,597 B compact,
142..152 B E5) is measured but not interpreted and may carry trim/display
data the decode never applies
(docs/evidence/2026-11-21-surface-compact-head.md,
docs/evidence/2026-11-22-e5-class-table.md section 7), so the shown mesh
can exceed the trimmed region.  The check's signal is the decoded head's
own byte evidence: a non-empty record tail on a tessellated surface.  No
trim grammar is documented anywhere, so the check names the untrimmed
condition — it does not measure an over-display area.  The zero-tail
compact record (the tail is not a closure law on the compact grammar) is
the committed synthetic negative.
"""

import test_e5_surface as e5t
import test_surface_compact_head as cth

from fixtures_gen import build_fixture

from catpart.geometry import export, surface


def _part(variant: str) -> bytes:
    return build_fixture("part", seed=0, variant=variant)


def test_scan_part_counts_the_untrimmed_two_lane_domain() -> None:
    data = _part("geometry-surface-bspline")
    scan = surface.scan_part(data)
    assert scan.tessellated == 1
    head = surface.parse_surface_head(data, *surface.candidate_frames(data)[0][1:])
    assert head is not None and head.tail > 0
    assert scan.untrimmed_domain == 1
    assert scan.untrimmed_tail_bytes == head.tail


def test_scan_part_counts_the_untrimmed_e5_domain() -> None:
    payload = e5t.e5_payload()
    head = surface.parse_e5_surface(payload, 0, len(payload))
    assert head is not None and head.tail > 0
    filler = e5t.e5_record(b"\x00" * 8, cls=0x000E, ident=1)
    data = e5t.e5_part(
        filler + e5t.e5_record(payload, ident=2) + e5t.e5_record(payload, ident=3)
    )
    scan = surface.scan_part(data)
    assert scan.tessellated == 2
    assert scan.untrimmed_domain == 2
    assert scan.untrimmed_tail_bytes == 2 * head.tail


def test_scan_part_counts_the_untrimmed_patch_variants() -> None:
    for variant in ("geometry-surface-patch", "geometry-surface-patch-rational"):
        scan = surface.scan_part(_part(variant))
        assert scan.tessellated == 1
        assert scan.untrimmed_domain == 1
        assert scan.untrimmed_tail_bytes > 0


def test_the_zero_tail_compact_record_is_the_negative() -> None:
    blob = cth.compact_payload(tail=0)
    scan = surface.scan_part(cth.compact_part(blob))
    assert scan.decoded == 1
    assert scan.tessellated == 1
    assert scan.has_mesh
    assert scan.untrimmed_domain == 0
    assert scan.untrimmed_tail_bytes == 0


def test_export_emits_the_untrimmed_domain_warning(tmp_path) -> None:
    path = tmp_path / "part.CATPart"
    path.write_bytes(_part("geometry-surface-bspline"))
    out = tmp_path / "out.ply"
    summary = export.build_export(path, out)
    untrimmed = [
        warning
        for warning in summary["warnings"]
        if warning["class"] == export.WARN_UNTRIMMED_DOMAIN
    ]
    assert len(untrimmed) == 1
    assert untrimmed[0]["detail"].startswith("1 of 1 tessellated B-spline")
    assert summary["surface_tessellation"]["untrimmed_domain"] == 1
    assert summary["surface_tessellation"]["untrimmed_tail_bytes"] > 0
