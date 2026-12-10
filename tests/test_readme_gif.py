"""README viewer GIF: format, dimensions and size budget."""

from __future__ import annotations

import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GIF = ROOT / "docs" / "readme-assets" / "viewer-demo.gif"
READMES = (ROOT / "README.md", ROOT / "README.es.md")
MAX_BYTES = 5_000_000


def test_gif_format_dimensions_and_size():
    data = GIF.read_bytes()
    assert data[:6] in (b"GIF87a", b"GIF89a")
    width, height = struct.unpack("<HH", data[6:10])
    assert (width, height) == (720, 576)
    assert len(data) <= MAX_BYTES


def test_both_readmes_reference_the_gif():
    for readme in READMES:
        text = readme.read_text(encoding="utf-8")
        assert "docs/readme-assets/viewer-demo.gif" in text
        assert "![" in text
