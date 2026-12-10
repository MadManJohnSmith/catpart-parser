# Capturing `viewer-demo.gif`

The README demo shows the complete local TR-1700 S42 CATPart mesh set in the
WebAssembly viewer. It contains **757/757 unique CATPart meshes**, rendered at
720×576 and 10 fps in a 4.5-second looping GIF (128-colour palette, about
583 KB). The source snapshot is local-only and is not part of the Dev fitness
corpus or committed to this repository.

## Why the flat capture is used

The snapshot contains 199 `.CATProduct` and 757 `.CATPart` files. Its root
product does not carry complete usable placements for every nested occurrence.
The part meshes themselves include assembly-world coordinates (confirmed on
the pressure-hull sections and the assembled viewer bounds), so the capture
loads each unique CATPart file once with an identity instance transform. It
does not recursively stack nested products or duplicate shared part files.

The current WASM summary serializer rejects two parts because their summary
contains non-string map keys. The capture builder decodes those two files with
the native parser and stages their triangle meshes as binary sidecars; the
remaining 755 are decoded by the browser WASM path. The viewer status and
capture label must report **757 decoded meshes** before recording.

## Build and open the local capture page

Prerequisites: Python dependencies from the repository environment,
`agent-browser`, and `ffmpeg` with `libvpx`, `palettegen`, and `paletteuse`.

```sh
SNAPSHOT=/path/to/Submarine-Tr-1700-S42-Catia
OUT=/tmp/submarine-viewer
.venv/bin/python scripts/capture_submarine_viewer.py "$SNAPSHOT" "$OUT"
python3 -m http.server 8799 --bind 127.0.0.1 --directory "$OUT/web"
```

In another terminal, use a 720×576 viewport and open the staged viewer:

```sh
S=submarine-capture
S="$(agent-browser session id --scope worktree --prefix "$S")"
agent-browser --session "$S" open \
  'http://127.0.0.1:8799/viewer/viewer.html?flatAssembly=%2Fdata%2Fassembly.json&flatCapture=1'
agent-browser --session "$S" set viewport 720 576
```

Before recording, confirm the page has `status="loaded"`, `total=757`,
`uniqueGeometries=757`, and zero unresolved or undecodable instances:

```sh
agent-browser --session "$S" eval \
  'JSON.stringify({status:viewer.status,counts:viewer.assembly.counts,unique:viewer.assembly.uniqueGeometries})'
```

The `flatCapture=1` view fills the viewport, starts in Front, and labels the
loaded mesh count. Wait for the camera transition to settle, then record a
slow side-to-side orbit. The selected capture starts and ends at the same
profile, with a roughly 32° yaw swing. Because the full mesh is costly to
render in headless Chromium, record at 5 fps and speed the clip up 10× during
encoding:

```sh
agent-browser --session "$S" record start /tmp/submarine.webm --fps 5
agent-browser --session "$S" mouse move 320 288
agent-browser --session "$S" mouse down
agent-browser --session "$S" mouse move 390 288 --duration 1800 --steps 8
agent-browser --session "$S" mouse up
agent-browser --session "$S" mouse move 390 288
agent-browser --session "$S" mouse down
agent-browser --session "$S" mouse move 320 288 --duration 1800 --steps 8
agent-browser --session "$S" mouse up
agent-browser --session "$S" record stop
```

Encode with the committed dimensions and palette:

```sh
ffmpeg -y -i /tmp/submarine.webm \
  -vf "setpts=PTS/10,fps=10,scale=720:576:flags=lanczos,palettegen=max_colors=128" \
  /tmp/palette.png
ffmpeg -y -i /tmp/submarine.webm -i /tmp/palette.png \
  -lavfi "[0:v]setpts=PTS/10,fps=10,scale=720:576:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5" \
  docs/readme-assets/viewer-demo.gif
```

The checked-in GIF is the rendered artifact; the snapshot and staged viewer
data stay outside the repository. This capture demonstrates the browser
viewer and mesh coverage. It is not evidence for the exact-STEP fitness score
or CATIA placement fidelity.
