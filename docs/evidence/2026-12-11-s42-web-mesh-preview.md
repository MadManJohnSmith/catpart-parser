# TR-1700 S42 hosted mesh preview

**Purpose:** let a visitor open a useful S42 view from the main page or web
viewer with one click, without downloading CATIA tools or selecting a local
folder.

## What the page serves

The main page has a **View the TR-1700 S42 submarine** button that opens the
hosted package directly. The viewer also has an **Open S42 submarine mesh
preview** link. Both load
`site/viewer/assets/s42/assembly.json` and four gzip-compressed `.meshpack`
files from the same site origin. The generated assets contain 756 reachable,
unique triangle meshes. They do not contain the original CATPart/CATProduct
files.

This is a mesh collection preview. It does not reconstruct repeated CATProduct
occurrences, and it is not a claim that assembly placements match CATIA. One
unreachable duplicate stern file, `ST-hull-pink-blue-stern.CATPart`, is excluded.

## Rebuilding the hosted package

The source snapshot is local and is not committed. From the repository root,
run:

```sh
.venv/bin/python scripts/build_s42_mesh_packs.py \
  /path/to/Submarine-Tr-1700-S42-Catia \
  site/viewer/assets/s42
```

The destination must be new or empty. The builder checks the 757-file input
inventory, the known unreachable part, and the 756 reachable unique parts. It
exports triangle meshes, checks finite coordinates and triangle indices,
groups them into packs capped at 16 MiB uncompressed, and writes compressed
packs plus a manifest containing SHA-256 hashes, byte ranges, mesh counts, and
the source inventory hash. It never copies source CAD files into the output.

For the snapshot used here, the source inventory hash is
`e632a7cd4bedb6ae57d80007a84a8a93463cbd9088be152617194a66c34efb34`.
The generated package has 756 meshes, 4 packs, 55,466,004 uncompressed mesh
bytes, and 19,676,841 compressed mesh bytes. Individual pack and mesh hashes,
byte ranges, payload lengths, and every triangle index were checked after the
build.

## Browser verification

With the site served locally, opening
`/viewer/viewer.html?flatAssembly=assets/s42/assembly.json` reached `loaded`
with 756 instances, 756 unique meshes, zero unresolved instances, and zero
undecodable instances. The browser fetched all four same-origin packs and the
page displayed the scope note above the canvas. The visitor-facing entry point
is the direct button in `site/index.html` or the hosted-preview button in
`site/viewer/viewer.html`.
