# E5 directly linked planar body: measured candidate and controls

**Date:** 2026-12-11  
**Status:** accepted full-run L2 improvement.  
**Metric:** unchanged L2 gate, `catpart.fitness.runner._score_export`.  
**Scope:** one Dev empty-mesh candidate, three already-passing Dev controls, and one ambiguous negative. No held-out files were read.

## Result

The candidate `CAAOmbPart2ForSamplePDM.CATPart` now exports an 8-vertex,
12-triangle closed, manifold, oriented mesh through the E5 body graph. The
existing L2 scorer passes it. Its pinned accepted baseline row was
`empty-mesh` with zero vertices and triangles. The accepted controls retain
their prior L2 passes and triangle counts; the multi-root negative remains
unmeshed and fails `empty-mesh`.

| Case | SHA-256 prefix | Baseline L2 | Current L2 | Current mesh |
|---|---|---|---|---:|
| `CAAOmbPart2ForSamplePDM` (candidate) | `28eed7866aba` | fail, `empty-mesh` | pass | 8 vertices / 12 triangles |
| `CAAPstContextualProduct_Cube` | `aa5f5e28eedf` | pass | pass | 8 / 12 |
| `Cube_R13_Freq` | `e2aea6b9298d` | pass | pass | 8 / 12 |
| `CAAPstContextualProduct_Plate` | `2aa2dc84be5d` | pass | pass | 12 / 14 |
| `CAANuts6Sides` (three class-1 links) | `4360727601d9` | fail | fail, `empty-mesh` | 0 / 0 |

The candidate mesh bounds are `[-50, -40, -20]` to `[50, 40, 0]`. The
baseline display-carrier bounds were `[-50, -40, -1]` to `[100, 50, 20]`;
these are different decoded sources, so this probe does **not** claim the
mesh matches those carrier bounds or an external CATIA oracle.

All five payloads were present in the Dev `kind=part` manifest slice, and
their on-disk sizes and SHA-256 values matched the manifest. The comparison
uses the committed accepted baseline
`fitness/reports/20261211T083831Z-5ec009.json`. The probe writes temporary
PLY files only.

## Measured record pattern admitted

The target and the three accepted controls each have one class-1 link to one
class-8 body. That body directly lists six class-0 faces. Each face points to
one class-0xc8 plane and one class-0x09 loop; each loop has four paired
class-0x96 p-curves and class-0xff edge-use records. The edge-use records
carry the vertex IDs. Their referenced class-0xc0 curve records point back
to the p-curve, while the rest of each curve payload remains opaque.

The decoder accepts only the observed bounded form: the p-curve's eight
f64 values describe an affine UV line on a finite plane domain; the class-0xe
parameter records resolve to two references with finite, matching scalar
values and the measured marker; plane origins and axes are finite, with
orthonormal U/V axes. The edge-use endpoint assignment must have exactly one
solution consistent across the shared vertex IDs. Resulting coordinates
must fit the exporter's existing `grid.COORD_CEIL` model envelope. Each face
must form one simple convex loop, all listed vertices must lie inside every
outward face half-space, and the triangulated result must be one closed,
manifold, oriented shell with positive signed volume.

This is a narrow decode of that measured topology and its planar p-curves.
It does not triangulate display points, infer a point cloud, decode the
class-0xc0 curve payload, or claim a general E5 solid decoder. Multiple
roots/bodies, holes, extra loops, unresolved references, unbounded or
out-of-envelope coordinates, non-convex bodies, ambiguous vertex
assignments, disconnected shells, and unknown record forms fail closed.

## Acceptance and reproduction

The L2 thresholds and `_score_export` were not changed. Existing exporter
routes still take precedence; the accepted cube and plate continue to use
their previous mesh routes, and the R13 cube remains on its existing export
route (no E5 warning is added). Synthetic tests exercise the observable exporter
route, the unchanged L2 gate, edge/face attribution, boundedness,
parameter-reference consistency, coordinate limits, ambiguous roots, and
priority of existing routes.

Run the focused real-payload probe and synthetic tests with:

```bash
PYTHONPATH=src .venv/bin/python scripts/triage/probe_e5_planar_body.py \
  --corpus-root /home/alan/dev/catpart-corpus
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_e5_planar.py
```

## Full-run acceptance

Run `20261211T213538Z-9079f6` was accepted by the repository fitness
protocol against baseline `20261211T083831Z-5ec009`, with the same corpus
digest `dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164`.
The run used the Python engine and `include_exact_step=False`.

| Population | Baseline | Accepted run | Movement |
|---|---:|---:|---:|
| Dev L2 | 1,266/1,381 (91.6727%) | **1,267/1,381 (91.7451%)** | 1 gained, 0 lost |
| Held-out-v1 L2 | 61/61 (100%) | **61/61 (100%)** | 0 gained, 0 lost |

The full per-part reports have the same 1,824 SHA-256 keys. Their L2 join
found exactly one Dev fail-to-pass: `28eed7866abae094ef581fd7114d9bdc9ebfc437b0d1e829cba7e24d504626ae`
(`CAAOmbPart2ForSamplePDM.CATPart`). There were no pass-to-fail transitions.
The accepted history row records `L2 dev rose with L1 dev flat`; the held-out
L2 gate did not fall. This establishes the one-part score movement for this
change, without claiming the mesh matches an external CATIA oracle.

The full-run report is
[`fitness/reports/20261211T213538Z-9079f6.json`](../../fitness/reports/20261211T213538Z-9079f6.json);
the acceptance row is appended to `fitness/history.jsonl`.

## Addendum (2026-12-11): multi-body documents and holed faces

The single-link law above rejected every document whose class-1 links
numbered more than one. A per-link sweep of the 114 remaining Dev
failures found exactly four files where one link's body decodes under
the old law — and in passing pad+hole controls
(`CAAPriChangeHole`, `CAACafSearch`) that decodable body is always the
**initial pad**, never the final shape: the later fused bodies carry
the hole faces and reject. Emitting a per-link body would therefore
report intermediate geometry, so the selection law changed instead of
the proof bar:

- The selected body is now the **unique linked body with the largest
  face list**. In the measured documents the fused result of the last
  feature carries the faces of every earlier stage ( Template:
  6-face pads, an 11-face two-pad fusion, a 16-face three-pad fusion),
  while pads and tool bodies carry six or fewer faces. A tie at the
  maximum still returns no mesh, and body tails must close on the
  measured `2n+5` law with the tagged count and `01 00` stamp.
- Faces may reference several loops. The largest loop is the outer
  boundary; the rest must be convex holes strictly inside it and
  pairwise disjoint. Holes are bridged into the outer loop and ear
  clipped in the face plane's UV coordinates, and the triangulated
  area must reproduce outer-minus-holes area.
- The centroid half-space test is gone. Face windings are fixed by
  edge-use parity across shared edges, so a non-convex solid (a boss
  rising through the rectangular hole in the face below) decodes,
  while parity conflicts, non-convex loops, unresolved references and
  every previous rejection still fail closed. Loop tails keep the
  measured trailing-surface form (`9+6e` bytes for `e` edges); the
  older non-trailing form is not consumed.

Corpus validation of the selection law over every Dev row (sha-checked
payloads, report `20261211T213538Z-9079f6`): the decoder emits a mesh
for 21 already-passing Dev parts, and all 21 bounding boxes match the
accepted mesh exactly. Signed volumes match the accepted mesh exactly
for 19; the two exceptions are `Plaque1`/`Plaque2`, whose accepted
route emits an open shell missing its lid (10 triangles), so the
divergence volume loses exactly the lid term (`210000 − 70000` and
`256000 − 256000/3`) while the decoded closed box is the complete pad.
Among the 114 Dev failures exactly one new part decodes:
`CAAMaiUdfFor2DProfileContouringTemplate.CATPart`
(`951e4ca2550a…`), 24 vertices / 44 triangles. Its volume is
495400 mm³, the exact stepped sum `160·140·20 + 60·50·11 + 40·30·12`
of its three pads. The other three per-link candidates
(`CAAMaiUdfFor2DProfileContouringInstance`, `CAANuts4Sides`,
`HolesWithChecksRules`) keep failing closed: their largest bodies
carry class-0xc9 cylinder faces this route does not consume, and
their decodable first-link pads are intermediate stages, not the
final shape. Synthetic tests pin the stepped solid (16 vertices /
28 triangles / volume 10), the tied-largest-body negative, and the
unchanged single-body law; the probe gains the stepped target.

### Full-run acceptance of the multi-body law

Run `20261211T221938Z-514e45` was accepted by the repository fitness
protocol against baseline `20261211T213538Z-9079f6`, with the same
corpus digest `dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164`.
The run used the Python engine and `include_exact_step=False`.

| Population | Baseline | Accepted run | Movement |
|---|---:|---:|---:|
| Dev L2 | 1,267/1,381 (91.7451%) | **1,268/1,381 (91.8175%)** | 1 gained, 0 lost |
| Held-out-v1 L2 | 61/61 (100%) | **61/61 (100%)** | 0 gained, 0 lost |

The per-SHA join of the two reports (same 1,824 keys) found exactly
one Dev fail-to-pass, `951e4ca2550a0b33f368db9a68cf7a40eb436716369445779dda0ca0f18ce8b4`
(`CAAMaiUdfFor2DProfileContouringTemplate.CATPart`, 24 vertices /
44 triangles), zero pass-to-fail transitions, and zero triangle-count
changes on already-passing parts — the generalized law only fires
where every earlier route produced no mesh.

The full-run report is
[`fitness/reports/20261211T221938Z-514e45.json`](../../fitness/reports/20261211T221938Z-514e45.json);
the acceptance row is appended to `fitness/history.jsonl`. The
remaining 113 Dev failures split into 44 reference-plane-only
documented negatives (no bounded surface in the bytes), 23 bounded-E5
multi-body parts whose largest bodies carry class-0xc9 cylinder
faces, and the rest without an E5/located-store carrier; the honest
ceiling is therefore below 100 % (see
`2026-11-29-reference-plane-only.md` §3), and the next named lever is
the cylinder surface/p-curve law validated against
`CAAPriChangeHole`.
