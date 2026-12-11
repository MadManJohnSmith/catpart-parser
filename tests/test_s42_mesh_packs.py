import math
import struct

import pytest

from scripts.build_s42_mesh_packs import encode_mesh


def test_mesh_sidecar_is_little_endian_float_vertices_then_u32_indices() -> None:
    packed = encode_mesh(
        [(1.25, -2.5, 3.0), (4.0, 5.5, -6.25), (7.0, 8.0, 9.0)],
        [(0, 1, 2)],
    )

    assert len(packed) == 3 * 3 * 4 + 3 * 4
    assert struct.unpack("<9f", packed[:36]) == (1.25, -2.5, 3.0, 4.0, 5.5, -6.25, 7.0, 8.0, 9.0)
    assert struct.unpack("<3I", packed[36:]) == (0, 1, 2)


@pytest.mark.parametrize(
    ("vertices", "triangles", "message"),
    [
        ([], [(0, 0, 0)], "non-empty"),
        ([(0.0, 0.0, 0.0)], [], "non-empty"),
        ([(math.nan, 0.0, 0.0)], [(0, 0, 0)], "non-finite"),
        ([(0.0, 0.0, 0.0)], [(0, 0, 1)], "out-of-range"),
    ],
)
def test_mesh_pack_rejects_invalid_geometry(vertices, triangles, message) -> None:
    with pytest.raises(ValueError, match=message):
        encode_mesh(vertices, triangles)

