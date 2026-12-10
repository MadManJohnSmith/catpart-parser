#!/usr/bin/env python3
"""Stage a local CATPart snapshot for the browser's flat-assembly capture mode.

The output is a small web root with symlinks to the viewer and source parts;
the snapshot itself is never copied into the repository.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

PREDECODED_PARTS = (
    "BW-Eske-33dZ-YL",
    "BW-Eske-33dZ-YR",
)


def _write_predecoded_mesh(part_path: Path, output_path: Path) -> tuple[int, int]:
    _summary, vertices, triangles, _groups = export_mesh_with_faces(part_path.read_bytes())
    flat_vertices = [coordinate for vertex in vertices for coordinate in vertex]
    flat_triangles = [index for triangle in triangles for index in triangle]
    with output_path.open("wb") as handle:
        handle.write(struct.pack(f"<{len(flat_vertices)}f", *flat_vertices))
        handle.write(struct.pack(f"<{len(flat_triangles)}I", *flat_triangles))
    return len(vertices), len(triangles)


def stage(snapshot: Path, output: Path) -> Path:
    parts = sorted(snapshot.glob("*.CATPart"), key=lambda path: (path.name.casefold(), path.name))
    if not parts:
        raise ValueError(f"no top-level .CATPart files found in {snapshot}")
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"output directory must be empty: {output}")

    web_root = output / "web"
    data_dir = web_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (web_root / "viewer").symlink_to(ROOT / "site" / "viewer", target_is_directory=True)
    (web_root / "common.js").symlink_to(ROOT / "site" / "common.js")
    (web_root / "style.css").symlink_to(ROOT / "site" / "style.css")
    (data_dir / "parts").symlink_to(snapshot.resolve(), target_is_directory=True)

    records = []
    predecoded = set(PREDECODED_PARTS)
    found_predecoded: set[str] = set()
    for part in parts:
        part_number = part.stem
        record = {
            "instance_name": part_number,
            "part_number": part_number,
            "placement_status": "identity",
            "transform": [0, 0, 0, 1, 0, 0, 0],
            "source_url": f"parts/{quote(part.name)}",
        }
        if part_number in predecoded:
            mesh_name = f"{part_number}.mesh.bin"
            vertex_count, triangle_count = _write_predecoded_mesh(part, data_dir / mesh_name)
            record.update(
                mesh_url=mesh_name,
                vertex_count=vertex_count,
                triangle_count=triangle_count,
            )
            found_predecoded.add(part_number)
        records.append(record)

    if found_predecoded != predecoded:
        missing = ", ".join(sorted(predecoded - found_predecoded))
        raise ValueError(f"snapshot is missing expected WASM-summary workarounds: {missing}")

    manifest = {
        "schema": "catpart-viewer-flat-assembly-v1",
        "title": f"Submarine TR-1700 S42 — {len(records)} unique CATPart meshes",
        "coordinate_frame": "mesh-assembly-world",
        "instances": records,
    }
    manifest_path = data_dir / "assembly.json"
    manifest_path.write_text(json.dumps(manifest, separators=(",", ":")) + "\n")
    return manifest_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="directory containing the local CATIA snapshot")
    parser.add_argument("output", type=Path, help="new or empty staging directory")
    args = parser.parse_args()
    try:
        manifest = stage(args.snapshot.expanduser().resolve(), args.output.expanduser().resolve())
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"staged {manifest}")
    print("serve the output/web directory; open /viewer/viewer.html?flatAssembly=/data/assembly.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
