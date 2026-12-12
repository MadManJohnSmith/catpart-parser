#!/usr/bin/env python3
"""Build the static, browser-loadable TR-1700 S42 mesh preview.

The generated package contains derived triangle meshes, not CATIA source
files. The viewer downloads one compressed pack at a time from its own site.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from catpart.assembly.graph import build_assembly_graph, flatten  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

ROOT_PRODUCT = "Submarine-Tr-1700-S42.CATProduct"
KNOWN_UNREACHABLE_PARTS = {"ST-hull-pink-blue-stern"}
EXPECTED_PART_FILES = 757
EXPECTED_RENDERED_PARTS = 756
DEFAULT_PACK_BYTES = 16 * 1024 * 1024


def encode_mesh(vertices: list[tuple[float, float, float]], triangles: list[tuple[int, int, int]]) -> bytes:
    """Encode one viewer sidecar: f32 xyz vertices followed by u32 indices."""
    if not vertices or not triangles:
        raise ValueError("every published part must have non-empty vertices and triangles")
    if any(
        not math.isfinite(coordinate)
        for vertex in vertices
        for coordinate in vertex
    ):
        raise ValueError("mesh has a non-finite vertex coordinate")
    vertex_count = len(vertices)
    if any(index < 0 or index >= vertex_count for triangle in triangles for index in triangle):
        raise ValueError("mesh has an out-of-range triangle index")
    flat_vertices = [coordinate for vertex in vertices for coordinate in vertex]
    flat_triangles = [index for triangle in triangles for index in triangle]
    return struct.pack(f"<{len(flat_vertices)}f", *flat_vertices) + struct.pack(
        f"<{len(flat_triangles)}I", *flat_triangles
    )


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


def build(snapshot: Path, output: Path, *, pack_bytes: int = DEFAULT_PACK_BYTES) -> Path:
    if pack_bytes < 1024 * 1024:
        raise ValueError("pack size must be at least 1 MiB")
    source_parts = sorted(snapshot.glob("*.CATPart"), key=lambda path: (path.name.casefold(), path.name))
    if len(source_parts) != EXPECTED_PART_FILES:
        raise ValueError(f"expected {EXPECTED_PART_FILES} CATPart files, found {len(source_parts)}")

    graph = build_assembly_graph(
        snapshot / ROOT_PRODUCT,
        resolve_parts=False,
        resolution="normalised",
    )
    reachable = {Path(leaf["part_name"]).stem for leaf in flatten(graph)}
    available = {part.stem for part in source_parts}
    unreachable = available - reachable
    if unreachable != KNOWN_UNREACHABLE_PARTS:
        raise ValueError(f"unexpected CATPart reachability difference: {sorted(unreachable)}")
    parts = [part for part in source_parts if part.stem in reachable]
    if len(parts) != EXPECTED_RENDERED_PARTS:
        raise ValueError(f"expected {EXPECTED_RENDERED_PARTS} reachable unique parts, found {len(parts)}")
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"output directory must be empty: {output}")

    output.mkdir(parents=True, exist_ok=True)
    pack_dir = output / "meshes"
    pack_dir.mkdir()
    inventory_sha256 = _source_inventory_sha256(source_parts)
    records: list[dict] = []
    packs: list[dict] = []
    current_pack = bytearray()
    current_items: list[tuple[dict, int, bytes]] = []

    def flush_pack() -> None:
        nonlocal current_pack, current_items
        if not current_items:
            return
        pack_name = f"pack-{len(packs):03d}.meshpack"
        compressed = gzip.compress(bytes(current_pack), compresslevel=6, mtime=0)
        (pack_dir / pack_name).write_bytes(compressed)
        pack_info = {
            "url": f"meshes/{pack_name}",
            "compression": "gzip",
            "sha256": hashlib.sha256(compressed).hexdigest(),
            "compressed_bytes": len(compressed),
            "uncompressed_bytes": len(current_pack),
        }
        packs.append(pack_info)
        for record, offset, mesh_bytes in current_items:
            record.update(
                mesh_url=pack_info["url"],
                mesh_offset=offset,
                mesh_length=len(mesh_bytes),
                mesh_sha256=hashlib.sha256(mesh_bytes).hexdigest(),
            )
            records.append(record)
        current_pack = bytearray()
        current_items = []

    for index, part in enumerate(parts, start=1):
        _summary, vertices, triangles, _groups = export_mesh_with_faces(part.read_bytes())
        mesh_bytes = encode_mesh(vertices, triangles)
        if current_pack and len(current_pack) + len(mesh_bytes) > pack_bytes:
            flush_pack()
        offset = len(current_pack)
        current_pack.extend(mesh_bytes)
        current_items.append(
            (
                {
                    "instance_name": part.stem,
                    "part_number": part.stem,
                    "placement_status": "identity",
                    "transform": [0, 0, 0, 1, 0, 0, 0],
                    "vertex_count": len(vertices),
                    "triangle_count": len(triangles),
                },
                offset,
                mesh_bytes,
            )
        )
        if index % 25 == 0:
            print(f"packed {index}/{len(parts)} S42 meshes", file=sys.stderr, flush=True)
    flush_pack()

    manifest = {
        "schema": "catpart-viewer-flat-assembly-v1",
        "title": "TR-1700 S42 — 756 unique mesh preview",
        "coordinate_frame": "mesh-assembly-world",
        "kind": "s42-hosted-mesh-preview",
        "source_product": ROOT_PRODUCT,
        "source_file_count": len(source_parts),
        "source_file_manifest_sha256": inventory_sha256,
        "excluded_parts": sorted(unreachable),
        "preview_note": (
            "Showing 756 reachable unique S42 part meshes. This visual preview does not "
            "reconstruct repeated CATProduct occurrences or certify placement fidelity."
        ),
        "mesh_packs": packs,
        "instances": records,
    }
    manifest_path = output / "assembly.json"
    manifest_path.write_text(json.dumps(manifest, separators=(",", ":")) + "\n", encoding="utf-8")
    return manifest_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="directory containing the local S42 CATIA snapshot")
    parser.add_argument("output", type=Path, help="new or empty directory for generated web assets")
    parser.add_argument("--pack-mib", type=int, default=16, help="maximum uncompressed pack size (default: 16 MiB)")
    args = parser.parse_args()
    try:
        result = build(
            args.snapshot.expanduser().resolve(),
            args.output.expanduser().resolve(),
            pack_bytes=args.pack_mib * 1024 * 1024,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    total = sum(path.stat().st_size for path in (result.parent / "meshes").glob("*.meshpack"))
    print(f"built {result} ({total:,} compressed mesh bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
