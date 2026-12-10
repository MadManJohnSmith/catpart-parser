#!/usr/bin/env python3
"""Stage a local CATPart snapshot for the browser's flat-assembly capture mode.

The output is a small web root with symlinks to the viewer and source parts;
the snapshot itself is never copied into the repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from catpart.assembly.graph import build_assembly_graph, flatten  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

PREDECODED_PARTS = (
    "BW-Eske-33dZ-YL",
    "BW-Eske-33dZ-YR",
)
ROOT_PRODUCT = "Submarine-Tr-1700-S42.CATProduct"
KNOWN_UNREACHABLE_PARTS = {"ST-hull-pink-blue-stern"}
EXPECTED_PART_FILES = 757
EXPECTED_RENDERED_PARTS = 756


def _write_predecoded_mesh(part_path: Path, output_path: Path) -> tuple[int, int]:
    _summary, vertices, triangles, _groups = export_mesh_with_faces(part_path.read_bytes())
    flat_vertices = [coordinate for vertex in vertices for coordinate in vertex]
    flat_triangles = [index for triangle in triangles for index in triangle]
    with output_path.open("wb") as handle:
        handle.write(struct.pack(f"<{len(flat_vertices)}f", *flat_vertices))
        handle.write(struct.pack(f"<{len(flat_triangles)}I", *flat_triangles))
    return len(vertices), len(triangles)


def _source_inventory_sha256(parts: list[Path]) -> str:
    inventory = hashlib.sha256()
    for part in parts:
        content_hash = hashlib.sha256()
        with part.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                content_hash.update(chunk)
        inventory.update(part.name.encode("utf-8"))
        inventory.update(b"\0")
        inventory.update(content_hash.hexdigest().encode("ascii"))
        inventory.update(b"\n")
    return inventory.hexdigest()


def stage(snapshot: Path, output: Path) -> Path:
    parts = sorted(snapshot.glob("*.CATPart"), key=lambda path: (path.name.casefold(), path.name))
    if not parts:
        raise ValueError(f"no top-level .CATPart files found in {snapshot}")
    if len(parts) != EXPECTED_PART_FILES:
        raise ValueError(f"expected {EXPECTED_PART_FILES} CATPart files, found {len(parts)}")
    graph = build_assembly_graph(
        snapshot / ROOT_PRODUCT,
        resolve_parts=False,
        resolution="normalised",
    )
    reachable = {Path(leaf["part_name"]).stem for leaf in flatten(graph)}
    available = {part.stem for part in parts}
    unreachable = available - reachable
    if unreachable != KNOWN_UNREACHABLE_PARTS:
        raise ValueError(f"unexpected CATPart reachability difference: {sorted(unreachable)}")
    source_inventory_sha256 = _source_inventory_sha256(parts)
    parts = [part for part in parts if part.stem in reachable]
    if len(parts) != EXPECTED_RENDERED_PARTS:
        raise ValueError(f"expected {EXPECTED_RENDERED_PARTS} reachable CATPart files, found {len(parts)}")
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
        "source_file_manifest_sha256": source_inventory_sha256,
        "excluded_parts": sorted(unreachable),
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
