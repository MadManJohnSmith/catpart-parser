"""README viewer GIF: format, dimensions and size budget."""

from __future__ import annotations

import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GIF = ROOT / "docs" / "readme-assets" / "viewer-demo.gif"
READMES = (ROOT / "README.md", ROOT / "README.es.md")
MAX_BYTES = 5_000_000


def _gif_frame_count_and_duration(data: bytes) -> tuple[int, int]:
    offset = 13
    packed = data[10]
    if packed & 0x80:
        offset += 3 * (2 ** ((packed & 0x07) + 1))
    frame_count = 0
    duration_cs = 0
    pending_delay = 0

    def skip_sub_blocks(start: int) -> int:
        while True:
            size = data[start]
            start += 1
            if size == 0:
                return start
            start += size

    while offset < len(data):
        marker = data[offset]
        offset += 1
        if marker == 0x3B:
            break
        if marker == 0x21:
            label = data[offset]
            offset += 1
            if label == 0xF9:
                block_size = data[offset]
                if block_size != 4:
                    raise AssertionError(f"unexpected GIF control block size: {block_size}")
                pending_delay = int.from_bytes(data[offset + 2:offset + 4], "little")
                offset += 1 + block_size + 1
            else:
                offset = skip_sub_blocks(offset)
            continue
        if marker != 0x2C:
            raise AssertionError(f"unexpected GIF block marker: {marker:#x}")
        descriptor_packed = data[offset + 8]
        offset += 9
        if descriptor_packed & 0x80:
            offset += 3 * (2 ** ((descriptor_packed & 0x07) + 1))
        offset += 1  # LZW minimum code size
        offset = skip_sub_blocks(offset)
        frame_count += 1
        duration_cs += pending_delay
        pending_delay = 0
    return frame_count, duration_cs


def test_gif_format_dimensions_and_size():
    data = GIF.read_bytes()
    assert data[:6] in (b"GIF87a", b"GIF89a")
    width, height = struct.unpack("<HH", data[6:10])
    assert (width, height) == (720, 576)
    assert len(data) <= MAX_BYTES
    frame_count, duration_cs = _gif_frame_count_and_duration(data)
    assert frame_count == 33
    assert duration_cs == 330


def test_both_readmes_reference_the_gif():
    for readme in READMES:
        text = readme.read_text(encoding="utf-8")
        assert "docs/readme-assets/viewer-demo.gif" in text
        assert "![" in text


def test_capture_recipe_names_the_viewer_labels_and_source_specific_cut():
    text = (ROOT / "docs" / "readme-assets" / "CAPTURE.md").read_text(encoding="utf-8")
    assert "756 decoded parts" in text
    assert "756/756 meshes" in text
    assert "single-sweep procedure" in text
    assert "not a universal endpoint finder" in text
    assert "zero-based frames 0–32" in text
    assert "end one frame earlier" in text
