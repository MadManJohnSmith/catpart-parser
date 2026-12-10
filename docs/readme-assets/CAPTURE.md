# Capturing `viewer-demo.gif`

The README demo shows the local TR-1700 S42 submarine mesh view in the
WebAssembly viewer. It contains **756/756 reachable unique CATPart meshes**,
rendered at
720×576 and 10 fps in a 3.3-second looping GIF (128-colour palette, about
1.1 MB). The source snapshot is local-only and is not part of the Dev fitness
corpus or committed to this repository.

Source inventory SHA-256: `e632a7cd4bedb6ae57d80007a84a8a93463cbd9088be152617194a66c34efb34`
(sorted top-level CATPart filenames, each followed by its file SHA-256; includes
the one excluded, unreferenced duplicate).

## Why the flat capture is used

The snapshot contains 199 `.CATProduct` and 757 `.CATPart` files. The root
product graph reaches 756 unique CATPart files. It leaves
`ST-hull-pink-blue-stern.CATPart` unresolved because a product file has the
same stem; that mesh overlaps the reachable `ST-hull-pink-blue-stern-ext-YL`
part, so the capture omits it. The part meshes themselves include
assembly-world coordinates (confirmed on pressure-hull sections and in the
render), so the capture loads each reachable unique CATPart file once with an
identity instance transform. It does not reproduce repeated product
occurrences or validate their placements against the product tree or STEP
oracles. This is a mesh view, not an assembly-placement or fitness result.

The current WASM summary serializer rejects two parts because their summary
contains non-string map keys. The capture builder decodes those two files with
the native parser and stages their triangle meshes as binary sidecars; the
remaining 754 are decoded by the browser WASM path. Before recording, the
viewer status should say **756 decoded parts** and the capture label should
say **756/756 meshes**.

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

Before recording, confirm the page has `status="loaded"`, `total=756`,
`uniqueGeometries=756`, and zero unresolved or undecodable instances:

```sh
agent-browser --session "$S" eval \
  'JSON.stringify({status:viewer.status,counts:viewer.assembly.counts,unique:viewer.assembly.uniqueGeometries})'
```

The `flatCapture=1` view fills the viewport, starts in Front, and labels the
loaded mesh count. Wait for the camera transition to settle, then record one
out-and-back orbit. The checked-in WebM was recorded with that earlier
single-sweep procedure.
Its source duration is 181.6 seconds. The GIF uses zero-based frames 0–32 after
acceleration; frames 0 and 32 match at 47.4 dB PSNR, so the loop
returns near its starting profile.

The checked-in GIF's frame count and endpoint are specific to its source
recording. For a new recording, do not assume index 32 is the right endpoint.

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

Read the recording duration and derive the speed factor before encoding:

```sh
ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 /tmp/submarine.webm
```

```sh
DURATION=$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 /tmp/submarine.webm)
SPEED=$(python3 -c 'import sys; print(float(sys.argv[1]) / 4.5)' "$DURATION")
```

For a new recording, compare frame 0 with candidate end frames in the
accelerated 10-fps video and find an index that returns to the starting
profile. The checked-in loop measures 47.4 dB PSNR at its seam; aim for a
similar score, then try nearby indices to avoid ending mid-motion. If the
matching frame duplicates the starting pose, end one frame earlier to avoid a
brief hold at the loop seam. For example, extract frame 0 and candidate frame
`N` and compare them with ImageMagick:

```sh
ffmpeg -y -i /tmp/submarine.webm \
  -vf "setpts=PTS/$SPEED,fps=10,scale=720:576:flags=lanczos,select='eq(n,0)+eq(n,32)'" \
  -vsync 0 /tmp/profile-%02d.png
compare -metric PSNR /tmp/profile-01.png /tmp/profile-02.png null:
```

Replace `32` with the candidate zero-based frame index. This selects frames
from the specific source recording; it is not a universal endpoint finder.

Encode with the committed dimensions and palette:

```sh
ffmpeg -y -i /tmp/submarine.webm \
  -vf "setpts=PTS/$SPEED,fps=10,scale=720:576:flags=lanczos,select='lte(n,32)',palettegen=max_colors=128" \
  /tmp/palette.png
ffmpeg -y -i /tmp/submarine.webm -i /tmp/palette.png \
  -lavfi "[0:v]setpts=PTS/$SPEED,fps=10,scale=720:576:flags=lanczos,select='lte(n,32)'[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5" \
  docs/readme-assets/viewer-demo.gif
```

The commands above reproduce the checked-in encoding from the original
181.6-second WebM: speed factor `40.3556` (181.6 / 4.5), then frames 0–32.
The 4.5-second intermediate duration is intentional; retaining 33 frames at
10 fps produces the final 3.3-second loop. For a new recording, replace the
fixed `32` frame index in both ffmpeg filters with the endpoint selected by the
profile comparison above.

The checked-in GIF is the rendered artifact; the snapshot and staged viewer
data stay outside the repository. It demonstrates the browser mesh view and
the 756 reachable source files. It is not evidence for exact-STEP fitness,
complete occurrence coverage, or CATIA placement fidelity.
