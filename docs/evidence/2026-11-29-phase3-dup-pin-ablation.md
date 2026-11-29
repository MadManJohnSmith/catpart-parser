# Phase 3 (honesty audit): the dup-pin weld ablated, and full parity re-run

Date: 2026-11-29. Branch `audit/honesty`. Decoder under test: `src/` byte-identical
to `e18e832` (`git diff --quiet e18e832 cd09ab6 -- src` on the measuring machine).
The ablation changes no file under `src/`: `scripts/ablate_dup_pin.py` replaces
`catpart.geometry.composite._e0b_dup_pin` for one process with the conservative
rule it relaxes (every dropped curve-entry loop stays dropped). Baseline and
ablated runs go through the identical in-process path.

## Runs and exact commits

`src/` is byte-identical to `e18e832` in every run below (checked with
`git diff --quiet e18e832 <sha> -- src`). The commits differ only in
`port/`, `site/`, `scripts/` and `tests/`.

| Run | Machine | Commit | Notes |
|---|---|---|---|
| L2 fitness, baseline and dup-pin-off (runs `20261129T151242Z-1cd630`, `20261129T151214Z-bc8ca1`) | agentvm2 | `cd09ab6dd61a407ea4b9087cd95f91db3a1dbbeb` | detached worktree |
| `bench_pairs.py` Audi/Ducati, baseline and dup-pin-off | Gallifrey | `958eee1` plus uncommitted changes outside `src/` (those became `cd09ab6`) | |
| `w12_inverse_oracle.py` Audi/Ducati, baseline and dup-pin-off | Gallifrey | `cd09ab6` | |
| Parity pass 1 (native and WASM) | agentvm2 | `cd09ab6` | |
| Parity pass 2 (native and WASM) | agentvm2 | `93760ce` | after the two port fixes |

> **Correction (Phase 4, 2026-11-29):** the "73.4% / 76.7% exact, 15,313 /
> 5,204 non-identical" split in §2 is an artifact of W12's triangle key,
> which rounds vertices to a 1 µm grid. With nearest-vertex snapping, every
> welded triangle is an exact reference triangle: 57,498/57,498 on Audi and
> 22,367/22,367 on Ducati. See
> [`2026-11-29-phase4-fidelity-and-laws.md`](2026-11-29-phase4-fidelity-and-laws.md) §1.

## 1. L2 (full corpus, agentvm2)

Commands (worktree at `cd09ab6`, corpus symlinked; `<wt>` = the worktree, `<out>` = the output directory):

```
PYTHONPATH=src python scripts/ablate_dup_pin.py baseline fitness manifests/corpus-manifest.csv <wt> <out>/fit-baseline
PYTHONPATH=src python scripts/ablate_dup_pin.py ablated  fitness manifests/corpus-manifest.csv <wt> <out>/fit-ablated
```

Runs `20261129T151242Z-1cd630` (baseline) and `20261129T151214Z-bc8ca1` (ablated),
same `corpus_digest` `dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164`. The baseline reproduces the committed row
(`20261125T161156Z-c85026`): L2 dev 1,247/1,381, held-out 57/61.

| | Baseline | dup-pin disabled |
|---|---:|---:|
| L2 dev pass | 1,247 / 1,381 (90.30%) | 1,246 / 1,381 (90.22%) |
| L2 held-out pass | 57 / 61 (93.44%) | 57 / 61 (93.44%) |
| pass → fail | — | 1 (`2_Cellules_Li-ion.CATPart`, `08f2eccbef48714a`: 1,736 triangles → `empty-mesh`) |
| fail → pass | — | 0 |

The L2 rate barely depends on the weld; the geometry does. On the parts that
use it (dev 732, 357,025 welded loops; held-out 56, 14,743 loops), among those
that pass in both runs:

| | Dev | Held-out |
|---|---:|---:|
| triangles, baseline → ablated | 7,053,667 → 5,062,992 (−28.22%) | 146,914 → 83,991 (−42.83%) |
| closed meshes among all passes, baseline → ablated | 922 → 296 | 49 → 1 |
| closed → open on dup-pin parts | 625 | 48 |

So the sanity gate is blind to the weld: it carries roughly a third of the
triangles of the parts it touches and nearly every closed shell, while moving
the L2 scalar by one part. Per-part rows:
[`data/phase3-dup-pin-ablation-l2.csv`](data/phase3-dup-pin-ablation-l2.csv)
(788 rows: every part whose baseline export carries the
`curve-entry-loops-exported-dup-pin` warning).

## 2. Fidelity against the valid oracles (Gallifrey)

Audi R8 and Ducati Motor are the two pairs whose reference is the same
tessellation (W12/W20; Dodge is an independent re-tessellation and is not an
oracle). Commands, each under `ablate_dup_pin.py {baseline,ablated} script`:

```
bench_pairs.py <repo> pairs.json          # area ratio, Chamfer/Hausdorff
scripts/triage/w12_inverse_oracle.py --pair {audi-r8,ducati-panigale-1199} \
    --pairs-json ~/.local/state/catpart-parser/bench-external/pairs.json --csv <out>/w12-<pair>.csv
```

W12 measures triangle identity (a reference triangle is matched when ours has the
same three vertices) and distance (any vertex farther than 1 mm from the other
mesh):

| Pair | Run | Ours / ref tris | Area ours/ref | Matched tris | Missing (area) | Extra (area) | Net missing | Far (either way) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Audi R8 | baseline | 225,958 / 225,973 | 0.9998 | 165,599 | 60,374 (11.26 M mm²) | 60,359 (11.25 M mm²) | 11,446 mm² (0.02%) | 0 / 0 |
| Audi R8 | ablated | 168,460 / 225,973 | 0.7828 | 123,414 | 102,559 (19.00 M mm²) | 45,086 (9.08 M mm²) | 9.92 M mm² (21.54%) | 0 / 0 |
| Ducati Motor | baseline | 251,380 / 251,380 | 1.0000 | 197,206 | 54,174 (394,341 mm²) | 54,174 (394,341 mm²) | 1 mm² (0.00%) | 0 / 0 |
| Ducati Motor | ablated | 229,013 / 251,380 | 0.9345 | 180,043 | 71,337 (496,020 mm²) | 48,970 (370,187 mm²) | 125,834 mm² (6.56%) | 0 / 0 |

What the weld adds, by difference:

- **Audi**: +57,498 triangles, of which +42,185 are exact reference triangles
  (73.4%). The other 15,313 do not match a reference triangle by vertex
  identity, but they lie on the reference: no vertex is farther than 1 mm, and
  the net missing area falls from 9.92 M mm² to 11,446 mm².
- **Ducati**: +22,367 triangles, +17,163 exact (76.7%). Net missing falls from
  125,834 mm² to 1 mm².
- Even with the weld, about 54–60 k triangles per pair differ from the reference
  by identity while the missing and extra areas cancel to within 0.02%. This is
  consistent with a different diagonal choice on the same quads, not with lost
  or invented surface. The vertex-distance check cannot rule out a non-identical
  triangle that bridges two on-surface vertices across a gap. The area balance
  bounds that effect to the 11,446 mm² net figure on Audi.

**Correction.** The README and site quoted "Audi R8 area ratio 0.878 (12.3%
missing), Ducati Motor 0.828 (17.2% missing)". That was W12 on `65b7a0e`
(2026-11-22), before the 4-bit facet law and W26. The honesty audit marked it
"not re-measured", and Phase 1 still published it. On the current decoder the
figures are 0.02% and 0.00% net missing, and a pass on these two oracles is
geometrically complete to within 1 mm. Without the dup-pin weld they would be
21.54% and 6.56%.

## 3. Parity on the full corpus (agentvm2)

Two harnesses, every manifest row:

- `scripts/fidelity_run.py --slice both --split all`: Python reference ≡ native
  Rust `fidelity-cli` (inspect document on all 1,824 rows; export summary
  parsed-equal, PLY byte-identical and error class on the 1,442 parts).
- `scripts/wasm_parity.py --split all` (new): Python reference ≡ the shipped
  `site/viewer/pkg` bundle run in node. It compares the summary (including the
  `quality` block), the f32 vertex and u32 triangle buffers the viewer uploads,
  and `triColors` against the see-body scan's `tri_colors`.

| Pass | Commit | Native (rows) | WASM (parts) |
|---|---|---:|---:|
| 1 | `cd09ab6` | 3,261 match, 5 output-mismatch | 1,436 match, 6 summary-mismatch; 80 parts with native colors |
| 2 | `93760ce` | **3,266 / 3,266 match**, 0 harness failures | **1,442 / 1,442 match**; 80 parts with native colors |

All six divergences in pass 1 were summary counters or serialization. Vertex,
triangle, PLY and color buffers were byte-identical on every row.

- 5 parts, native and WASM: `composite.curve_entry_split_skips` was over-counted
  or present only in the port. `e0b_dup_pin` added a loop's collapsed halves
  before refusing a loop whose every triangle collapses, and the twin counts
  after. Fixed in `93760ce`; Rust and Python unit tests pin 0 for the
  all-collapsed loop (red on the old order).
- 1 part, WASM only (`CAAPriPocket`): `no_surface_display.block` was `null` in
  Python and missing in WASM. `cd09ab6` had already fixed `quality.declined`
  crossing as an ES2015 `Map`, found on the Dodge bench part. The summary now
  crosses with `Serializer::json_compatible()`.

Artifacts: [`data/phase3-fidelity-full-corpus-claims.csv`](data/phase3-fidelity-full-corpus-claims.csv)
(3,266 rows, pass 2) and [`data/phase3-wasm-parity.json`](data/phase3-wasm-parity.json)
(1,442 records, pass 2).

## 4. Viewer: native colors and the 28° crease law (Playwright)

`scripts/viewer_acceptance.py` case 4c renders a synthetic compact see-body part
(`tests/fixtures_gen.py::build_seebody_crease_fixture`). It has four panels, with
A→B folded 20°, B→C coplanar (where the color changes) and C→D folded 40°. It
reads `window.viewer.render`, a read-only readout of the uploaded buffers:

- 2 native colors rendered, `200,40,40` and `40,40,200`, with vertex colors on;
- 14 crease-split vertices. Mutating the shading threshold to 15° gives 16 and
  to 45° gives 12, and both fail the case;
- 11 overlay edges (10 boundary plus the 40° hinge).

Case 4b also checks a pure-inferred `dup-pin` export: the badge shows with
nothing declined. The declined classes reach the badge's title.
