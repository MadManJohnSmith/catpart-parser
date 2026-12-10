# Capturing `viewer-demo.gif`

`viewer-demo.gif` is a screen recording of the static WebAssembly viewer
decoding one registered **Dev** corpus part. The current capture uses:

| field | value |
|---|---|
| part sha256 (manifest `sha256` field) | `02ee154402795740f131b7c87c4a950664d188eb6356ceb0e85793aefae662b5` |
| manifest file sha256 | `dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164` |
| corpus path | `corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Electronica/Raspberry pi - model B/672982090_USB.CATPart` |
| split / kind | `dev` / `part` |
| viewer summary | 2,152 vertices, 4,408 triangles, manifold and closed |
| output | 720x576, 10 fps, 71 frames (7.1 s), 128-colour palette, 1.4 MB |

The CATPart and the recorded video are **not** committed; only the GIF and
this recipe are.

## Why not the submarine

The README demo used to show the spur gear from `Guilherme115/Motor-V6`,
which the frozen manifest now marks `held-out`. It was replaced with a Dev
part. The TR-1700 submarine is not in the Dev manifest, and the local
documented snapshot is a nested `CATProduct` tree: the viewer loads one
product level at a time, the top product resolves only eight child
products (all unresolved), and most decoded placements are identity, so a
full non-exploded capture would be a pile of parts rather than the boat.
The snapshot is also not a metrics input. Held-out v1/v2 were not opened.

## Prerequisites

* `agent-browser` (Chromium) with `ffmpeg` on `PATH` for `record`;
* `ffmpeg` with the `libvpx` encoder and the `palettegen`/`paletteuse`
  filters (for the GIF);
* ImageMagick (`magick`) only for the framing check.

## Steps

Serve the static site (the viewer needs HTTP for its ES modules and WASM):

```sh
python3 -m http.server 8799 --bind 127.0.0.1 \
  --directory /path/to/catpart-parser/site
```

Open the viewer and load the part:

```sh
S=demo-capture
agent-browser --session $S open http://127.0.0.1:8799/viewer/viewer.html
agent-browser --session $S set viewport 720 576
agent-browser --session $S upload "#file-input" \
  /home/alan/dev/catpart-corpus/corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Electronica/Raspberry\ pi\ -\ model\ B/672982090_USB.CATPart
```

Click **Iso**, then scroll the canvas into view and zoom out with the wheel
until the model has clear margins (`mouse wheel <positive>` dollies out).
With `FRAME_MARGIN = 2.2` and a 50 degree vertical FOV, the default fit can
clip the bounding sphere at the top/bottom, so do not skip the zoom-out.

Verify framing before recording: take a screenshot, crop the canvas
rectangle reported by `getBoundingClientRect()`, and trim against the solid
background. Every margin must stay positive (the accepted still was
`199x228+222+92` inside a `638x420` canvas). This checks that still pose only;
the manual orbit recipe does not include a per-frame clipping sweep, so it
does not guarantee that every part of the model stays inside the frame during
the whole animation.

Record a slow orbit:

```sh
agent-browser --session $S record start /tmp/viewer-demo.webm
agent-browser --session $S mouse move 320 300
agent-browser --session $S mouse down
agent-browser --session $S mouse move 470 325 --duration 5000 --steps 100
agent-browser --session $S mouse up
agent-browser --session $S record stop
```

Encode the GIF (same size/fps/palette conventions):

```sh
ffmpeg -y -i /tmp/viewer-demo.webm \
  -vf "fps=10,scale=720:576:flags=lanczos,palettegen=max_colors=128" palette.png
ffmpeg -y -i /tmp/viewer-demo.webm -i palette.png \
  -lavfi "fps=10,scale=720:576:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5" \
  docs/readme-assets/viewer-demo.gif
```

`tests/test_readme_gif.py` pins the GIF format, dimensions and size budget.
