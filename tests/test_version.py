"""Version-marker detection (ticket #13).

Tests cover the three acceptance buckets on synthetic fixtures: marker
within the first 8 KB, marker only beyond 8 KB (64 KB fallback), and no
marker (the ``unknown`` bucket, map decision on ticket #4). Two CLI-level
assertions in test_cli_inspect.py pin the same behavior end to end
through ``catpart-inspect`` JSON.

The pre-R15 law (audit debt #7, 2026-11-29 §5) is pinned on synthetic
byte fixtures shaped like the observed corpus classes: the property
value ``CATIAV5Rnn``, the build tag ``V5Rnn-<tag>``, and the
discriminating negative (an identifier that embeds ``V5Rnn`` must stay
unknown).
"""

from __future__ import annotations

import mmap
from pathlib import Path

from catpart.version import detect_version, detect_version_with_window, prer15_candidates


def test_marker_within_8k_window(build_catpart) -> None:
    # The fixture's CNEXTINFOS line sits right after the container-name
    # table (~0x7xx), well inside the 8 KB primary window.
    assert detect_version(build_catpart()) == "V5R21SP0HF0"


def test_window_bucket_reported(build_catpart) -> None:
    # The evidence counts are per window: 1402 in the 8 KB window, +78
    # recovered by the 64 KB fallback, 338 unknown. The script that
    # backfills the manifest reports this split, so the module exposes it.
    assert detect_version_with_window(build_catpart()) == ("V5R21SP0HF0", "8k")
    assert detect_version_with_window(build_catpart(pad_before_table=9000)) == (
        "V5R21SP0HF0",
        "64k",
    )
    assert detect_version_with_window(build_catpart(with_marker=False)) == (
        "unknown",
        "unknown",
    )


def test_marker_only_beyond_8k_falls_back(build_catpart) -> None:
    # +78 corpus files carry the marker past 8 KB; the 64 KB fallback
    # window recovers them. pad_before_table pushes the marker line
    # past byte 8192 while staying under 64 KB.
    data = build_catpart(pad_before_table=9000)
    assert data.find(b"V5R21SP0HF0") > 8192
    assert detect_version(data) == "V5R21SP0HF0"


def test_marker_straddling_8k_boundary_is_recovered() -> None:
    # A token starting before byte 8192 but truncated by the primary
    # window is missed there and recovered by the fallback — the same
    # counting rule as the evidence scan (one such corpus file).
    line = (
        b"NOTHING-CNEXTINFOS-UpdateVersion-StreamBlock-SafeEarlyBlock-"
        b"StrongEarly&V5R24SP1HF0 built"
    )
    # CNEXTINFOS sits 64 bytes before the token; put CNEXTINFOS at 8122
    # so the token starts at 8186 and the primary window cuts it
    # mid-token. The line opens with "NOTHING-" (8 bytes).
    data = b"V5_CFV2\x00" + b"\x00" * (8114 - 8) + line
    assert data.find(b"CNEXTINFOS") == 8122
    token_start = data.find(b"V5R24SP1HF0")
    assert 8186 <= token_start < 8192 < token_start + len(b"V5R24SP1HF0")
    assert detect_version(data) == "V5R24SP1HF0"


def test_bare_token_without_cnextinfos_is_unknown(build_catpart) -> None:
    # Only the CNEXTINFOS-anchored form is a marker (evidence note:
    # naive V5Rxx patterns are a negative result). A release-token-like
    # string elsewhere in the payload must not be detected.
    data = build_catpart(with_marker=False, payload=b"\x00V5R19SP0HF0\x00")
    assert detect_version(data) == "unknown"


def test_first_anchored_marker_wins(build_catpart) -> None:
    # The marker line repeats across saves; the detected version is the
    # first anchored token in the window (the evidence distribution is
    # the leftmost token, header_scan.py rule).
    payload = (
        b"\x00NOTHING-CNEXTINFOS-UpdateVersion-StreamBlock-SafeEarlyBlock-"
        b"StrongEarly&V5R19SP0HF0 built\x00\x00NOTHING-CNEXTINFOS-"
        b"UpdateVersion-StreamBlock-SafeEarlyBlock-StrongEarly&"
        b"V5R24SP1HF0 built\x00"
    )
    assert detect_version(build_catpart(with_marker=False, payload=payload)) == "V5R19SP0HF0"


def test_detect_version_accepts_mmap(build_catpart, tmp_path: Path) -> None:
    # The CLI hands the function a read-only mmap of the whole file.
    path = tmp_path / "sample.CATPart"
    path.write_bytes(build_catpart())
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
        assert detect_version(data) == "V5R21SP0HF0"


_PRER15_PROPERTY = (
    b"\x14\x00MinimalVersionToRead\x0e\x00\x00\x00\x0a\x00\x00\x00"
    b"CATIAV5R11\x0f\x00LastSaveVersion"
)


def test_prer15_property_value_form() -> None:
    # Pre-R15 files carry no CNEXTINFOS line at all (0 occurrences in
    # the 64 KB head of every token-bearing marked-unknown corpus file);
    # the release token survives as a length-prefixed property value
    # ("MinimalVersionToRead" -> "CATIAV5Rnn", audit 2026-11-29 §5).
    data = b"V5_CFV2\x00" + b"\x00" * 64 + _PRER15_PROPERTY
    assert detect_version_with_window(data) == ("V5R11", "8k")


def test_prer15_build_tag_form() -> None:
    # The build-tag form, length-prefixed "V5Rnn-<tag>" strings with or
    # without leading spaces — the three observed corpus classes.
    assert detect_version(b"\x00" * 32 + b"\x12\x00\x00\x00  V5R12-HCN:052003\x80\x80") == "V5R12"
    assert detect_version(b"\x00\x01V6\x00\x00" + b"\x0a\x00\x00\x00V5R10-TYCX") == "V5R10"
    assert detect_version(b"\x00" * 32 + b"\x20\x00\x00\x00V5R8-Dassault Systemes 2001-") == "V5R8"


def test_prer15_named_identifier_is_not_a_version() -> None:
    # The discriminating negative: an identifier that embeds the release
    # token ("MfgBatchV5R11_...", a corpus class — no CATIA prefix, no
    # build-tag hyphen) must not be detected, and neither does a bare
    # "V5Rnn" string (the existing naive-pattern negative).
    data = b"\x00" * 32 + b"4-MfgBatchV5R11_Drilling_Rotabl\x00\x00V5R14\x00"
    assert detect_version(data) == "unknown"


def test_prer15_past_8k_window_falls_back() -> None:
    # The same 8 KB -> 64 KB window hierarchy applies to the pre-R15 law.
    data = b"\x00" * 9000 + b"\x0e\x00\x00\x00\x0a\x00\x00\x00CATIAV5R13\x00"
    assert data.find(b"CATIAV5R13") > 8192
    assert detect_version_with_window(data) == ("V5R13", "64k")


def test_marker_form_wins_over_prer15_token(build_catpart) -> None:
    # The marker law is checked across both windows before the pre-R15
    # law starts: a file with a "CATIAV5R14" property token in the
    # primary window and the marker in the 64 KB fallback keeps the
    # marker version — the rule that keeps every already-detected corpus
    # file unchanged (census: 1480/1480 identical).
    payload = (
        b"\x0a\x00\x00\x00CATIAV5R14\x00" + b"\x00" * 9000
        + b"NOTHING-CNEXTINFOS-UpdateVersion-StreamBlock-SafeEarlyBlock-"
        + b"StrongEarly&V5R19SP0HF0 built"
    )
    assert detect_version(build_catpart(with_marker=False, payload=payload)) == "V5R19SP0HF0"


def test_prer15_leftmost_anchored_token_wins() -> None:
    # Mixed forms (two corpus files, CAAPlantShipInterfaces samples): the
    # leftmost anchored token decides — a "V5R15-" build tag before a
    # "CATIAV5R14" property value.
    data = (
        b"\x00" * 32 + b"\x0e\x00\x00\x00V5R15-PlantShip\x00"
        + b"\x0a\x00\x00\x00CATIAV5R14\x00"
    )
    assert detect_version(data) == "V5R15"
    assert [start for start, _ in prer15_candidates(data[:8192])] == sorted(
        start for start, _ in prer15_candidates(data[:8192])
    )
