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

## Addendum (2026-12-11): cylinder hole walls

The largest bodies of `CAANuts6Sides` and `CAANuts4Sides` carry
class-0xc9 faces (the through-holes) that the planar law rejected.
The measured cylinder law, fitted on those walls and validated
against the passing control `CAAPriChangeHole` (whose accepted
tessellation rim vertices fix the centre at the payload origin
x/y and the radius at the payload slot):

- A class-0xc9 payload is 129 B (16 f64) or 137 B (17 f64, trailing
  radius-half slot): origin, orthonormal U/V, radius, u/v limits,
  then two 1.0 markers. Hole walls carry full-turn limits
  (`umax − umin == 2πR`); fillet faces carry trimmed limits (a
  quarter turn on the measured pocket corners), so only the
  full-turn upper bound is enforced.
  Evaluation is `φ = u/R` (absolute arc-length parameter),
  `point = origin + R(cosφ·U + sinφ·V) + v·(U×V)`.
- Edge endpoints come from the edge-use parameter records keyed by
  p-curve (three-reference records on arc edges), not from a
  p-curve's native extent: planar 0x96 p-curves carry their trimmed
  native range, cylinder 0x96 p-curves carry the surface extent
  (axial hole-wall edges measure ±10.31 natively against ±10
  trimmed). A planar arc edge (class-0x97 p-curve on the disc face)
  is evaluated through its paired cylinder 0x96 from the class-0xbf
  circle curve; a lone 0x97 fails closed.
- Arcs are subdivided at ≤15° steps; interior rim points are keyed
  by (edge-use, segment index) so disc hole loops and cylinder wall
  strips tessellate identically. Cylinder faces triangulate as an
  arc×axial strip in parameter space (fan chords across the wall
  were measured and rejected: +2.2 % volume error on Nuts6).
  Seam vertices arriving at either u end are unwrapped by
  continuity along the loop.

Validation: over every Dev row the decoder now emits for 23
already-passing parts — all bounding boxes match the accepted mesh,
and signed volumes match exactly except the two `Plaque` open-shell
lids already explained and one tessellation-level 0.02 % (`Part_ToolMotion`).
Exactly two Dev failures decode: `CAANuts6Sides` (60 vertices /
120 triangles; volume 173788.34 mm³ against the analytic
hex-prism-minus-hole 173716.81, the inscribed-24-gon tessellation
error) and `CAANuts4Sides` (56 / 112). The remaining cylinder-bearing
finals (`HolesWithChecksRules`, `CAAPmiDoublePocket*`,
`CAAMaiUdfFor2DProfileContouringInstance`, the last with class-0xd2
faces) still fail closed. A synthetic barrel fixture (2 half-cylinder
faces + 2 arc-loop discs, 48 vertices) pins the law at the exact
tessellated volume; the probe gains both nuts as targets.

### Full-run acceptance of the cylinder law

Run `20261211T225523Z-234f8b` was accepted against baseline
`20261211T221938Z-514e45` (same corpus digest, Python engine,
`include_exact_step=False`): Dev L2 **1,270/1,381 (91.96%)**,
held-out-v1 61/61. The per-SHA join found exactly two fail-to-pass
transitions — `CAANuts6Sides` and `CAANuts4Sides` — zero
pass-to-fail, and zero triangle-count changes on already-passing
parts. The report is
[`fitness/reports/20261211T225523Z-234f8b.json`](../../fitness/reports/20261211T225523Z-234f8b.json).

## Addendum (2026-12-11): pocket fillets and the absolute phase

The shipped cylinder law above misplaces trimmed fillet faces:
the phase is the absolute `φ = u/R`, not `(u − umin)/R` — the
accepted `CAAPriChangeHole` rim vertex at φ = 0.5 rad (umin = 2.5,
R = 5) and the pocket fillet corners of
`CAAPmiDoublePocketUdfTemplate` (umin = πR/2 at the second corner,
trimmed quarter-turn limits) both measure the absolute parameter.
Full-turn hole walls are invariant under the correction. With
trimmed limits admitted up to one full turn, the pocket edge-use
tail forms (`01 00 80 02 00 80`, `ff ff 80 02 00 80`), endpoints
from p-curve-keyed parameter records before native ranges, and
partner-native fallback for arc edges, both DoublePocket finals
decode (120 vertices / 236 triangles each): Template volume
487700.74 mm³ against the analytic plate-minus-pockets value
≈487816 mm³ (0.02 %, fillet tessellation; plate 180×140×30, deep
pocket 120×80 outline to z=12, shallow pocket to z=20), Instance
740058.11 mm³ on a 250×180×25 plate. The Instance file stores the
same final shape twice under renumbered records (two tied 24-face
bodies); tied largest bodies are now accepted only when every tied
body decodes to the same surface (quantized vertex set plus volume
and area — triangulations may differ in their diagonals).
Corpus sweep before acceptance: 28 already-passing decodes all
bbox-exact (volumes exact except the two known Plaque open-shell
lids; `RefProt`/`CAAPstBlockMovable_link` accept as open shells, so
their divergence volumes are not comparable), and exactly the two
DoublePocket files decode among the failures. An earlier alarm
that the Template mesh self-intersected was an arithmetic error in
this investigation (pocket outline mistaken for plate outline);
the analytic volume check above is the corrective evidence.

### Full-run acceptance of the pocket law

Run `20261211T232754Z-ea7c07` was accepted against baseline
`20261211T225523Z-234f8b` (same corpus digest, Python engine,
`include_exact_step=False`): Dev L2 **1,272/1,381 (92.11%)**,
held-out-v1 61/61. The per-SHA join found exactly two fail-to-pass
transitions — `CAAPmiDoublePocketUdfTemplate` and
`CAAPmiDoublePocketUdfInstance` — zero pass-to-fail, and zero
triangle/vertex-count changes on already-passing Dev parts. The
report is
[`fitness/reports/20261211T232754Z-ea7c07.json`](../../fitness/reports/20261211T232754Z-ea7c07.json).

## Addendum (2026-12-12): cone faces and arc-keyed cylinder rims

Class-0xca cone surfaces decode. The 185-byte payload carries
origin, orthonormal U/V/W axes, half-angle, base radius, angle
limits closing on a full turn, slant-distance limits, an
arc-length scale, then 1.0/0.0 markers and the repeated angle
limits. Evaluation: `theta = u / scale`,
`radius(v) = R0 + v*sin(alpha)`, axial `v*cos(alpha)` — v is the
slant distance along the generator, u is angle times the stored
scale (measured 3.645710678118655 on the Patin frustum, 100 on the
Holes drill cones; seam u-values divided by the scale reproduce
the surface angle limits exactly on both). Cone p-curves come in
the 68-byte form and a 48-byte form (`u0, v0, du, dv, native_start,
native_end` — no sentinel/marker); both are accepted now, for
plane/cylinder/cone surfaces alike. Cone faces triangulate with
the same arc-by-slant strip as hole walls.

Two attempt-law findings shipped with the cone. First, disc-rim
parameter records on `HolesWithChecksRules` are keyed by the
planar 0x97 arc form (and the curve), not by the paired cylinder
p-curve, while the values are the shared circle arc-length
parameter the cylinder form consumes: cylinder forms are now
also driven by values keyed by a listed 0x97 form. Values keyed
by another 0x96 form are *not* reused that way — the pocket
axial edges measure the misplacement (a paired form's values fed
into the loop's own form shift the endpoints by the form offset),
and cone forms consume their own scaled parameter, so cone arcs
keep direct/native attempts. Second, two-reference parameter
records agree only to writer rounding on cone rims (1 ulp), so
the fail-closed equality guard is tolerance-based (1e-9 relative)
instead of exact.

Validation before acceptance: the passing control
`Patin.CATPart`'s two cone faces decode (its full E5 body still
fails on unrelated planar arc edges; the part passes through the
primary route, so the fallback is never consulted for it).
`HolesWithChecksRules` decodes closed (248 vertices / 492
triangles, volume 281766.21 mm³ on its 20×160×90 plate,
288000 mm³ bounding box). `CAAOmbPart1ForSamplePDM` is a
radius-30 puck: decoded 55904.91 mm³ against the analytic
cylinder 56548.67 mm³, the exact inscribed-24-gon ratio.
`PN-27112000-1700`'s failing row decodes byte-identically to its
passing sibling row's mesh. A synthetic cone-frustum fixture
(two half-cone faces + two discs, 48 vertices) pins the law at
the exact tessellated frustum volume. Corpus sweep before
acceptance: exactly those three Dev failures decode among the
failures; already-passing files are unaffected because the E5
route remains the last fallback behind the primary exporters.

### Full-run acceptance of the cone law

Run `20261212T000004Z-0bfab4` was accepted against baseline
`20261211T232754Z-ea7c07` (same corpus digest, Python engine,
`include_exact_step=False`): Dev L2 **1,275/1,381 (92.32%)**,
held-out-v1 61/61. The per-SHA join found exactly three
fail-to-pass transitions — `HolesWithChecksRules`,
`CAAOmbPart1ForSamplePDM`, `PN-27112000-1700` — zero pass-to-fail,
and zero triangle/vertex-count changes on already-passing Dev
parts. The report is
[`fitness/reports/20261212T000004Z-0bfab4.json`](../../fitness/reports/20261212T000004Z-0bfab4.json).

## Addendum (2026-12-12): compact plane form and Jack writer forms

Class-0xc8 planes also ship in a compact 90-byte axis-aligned
form: origin, one selector byte, two axis signs, two 1.0 markers,
then bounds. The selector byte chooses the (U, V) coordinate axes
and their order (46: x/y, 53: y/x, 29: y/z, 43: z/y, 51: z/x,
30: x/z); the signs carry the directions. The mapping was fitted
against decoded straight edges whose endpoints come from paired
cylinder forms (108 solved cases, every selector consistent), and
`CATIA1/Part2`'s two disc planes (selector 46, signs +1/-1) decode
through it. Other plane payload lengths (98/106/114/122 bytes)
remain undecoded.

The Jack frames use an older record dialect, also shipped: face
tails `01 00 00` / `ff ff 00`, loop reference lists without the
trailing surface reference (7+6e tail), and class-0xc1 composite
curve records that reference class-0xc0 sub-curves in turn.
With those, every `Jack_Branch_3` face decodes (its body still
fails the vertex-assignment solver on inconsistent arc endpoints
in two plane faces) and most `Jack_Frame` faces decode (the rest
wait on class-0xa0/0x9b spline p-curves). No Dev gain came from
the Jack forms alone in this increment; they shipped together
with the plane form because the corpus sweep showed no
regression and the Part2 gain carried the acceptance.

### Full-run acceptance of the compact plane form

Run `20261212T002047Z-17fe99` was accepted against baseline
`20261212T000004Z-0bfab4` (same corpus digest, Python engine,
`include_exact_step=False`): Dev L2 **1,276/1,381 (92.40%)**,
held-out-v1 61/61. The per-SHA join found exactly one fail-to-pass
transition — `CATIA1/Part2` (96 vertices / 192 triangles) — zero
pass-to-fail, and zero triangle/vertex-count changes on
already-passing Dev parts. The report is
[`fitness/reports/20261212T002047Z-17fe99.json`](../../fitness/reports/20261212T002047Z-17fe99.json).

## Addendum (2026-12-12): remaining plane forms and dual-parameter offsets

The other class-0xc8 payload lengths share the same skeleton —
origin, selector byte, stored axis components, markers, bounds —
with per-length layouts fitted on decoded straight edges whose
endpoints come from paired forms (the same solver used for the
90-byte form):

- 122 B: U and V stored in full after a zero byte (3,598 of 3,602
  census records orthonormal; the rest fail closed).
- 98 B: three stored components with the remaining components
  implicit per selector byte (14/21/28/35/42/49); orthonormality
  enforced after reconstruction.
- 106 B: four stored components (selector 36: U/V in the xy-plane;
  9/18: single-axis U with V on z). Other selectors fail closed.
- 114 B: selector 32 only (U in full, V in the xy-plane); the
  selector-2 layout is ambiguous in the fitted cases and stays
  undecoded.

The two-reference parameter guard learned the remaining
equivalences: dual values may differ by a whole number of surface
turns (PCB-Coiffe's arc form sits exactly one full turn, 2πR, from
the curve form) or, when no curved candidate can be driven by the
other form's values, by a constant origin offset
(Support-Servo's plane-to-plane straight edges). Gross or
non-constant disagreement on curved candidates stays rejected —
the pocket axial edges measure why (a paired form's values fed
into the loop's own form shift endpoints by the form offset).

Validation: `SP02_BETA_PCB-Coiffe` decodes closed (252 vertices /
516 triangles; 1.6 × 48.47 × 70 mm plate, volume 4288.58 mm³).
Corpus sweep before acceptance: exactly that one additional Dev
failure decodes; already-passing files are unaffected (the E5
route remains the last fallback).

### Full-run acceptance of the remaining plane forms

Run `20261212T003327Z-00bbf7` was accepted against baseline
`20261212T002047Z-17fe99` (same corpus digest, Python engine,
`include_exact_step=False`): Dev L2 **1,277/1,381 (92.47%)**,
held-out-v1 61/61. The per-SHA join found exactly one fail-to-pass
transition — `SP02_BETA_PCB-Coiffe` — zero pass-to-fail, and zero
triangle/vertex-count changes on already-passing Dev parts. The
report is
[`fitness/reports/20261212T003327Z-00bbf7.json`](../../fitness/reports/20261212T003327Z-00bbf7.json).

## Addendum (2026-12-12): Jack_Branch_3 — arc phase law, solver rounding, split strips, simple plane loops

`Jack_Branch_3`'s 22 faces all decoded after the Jack writer forms,
but the body still failed closed. Four measured laws were missing:

- **Arc-length phase conversion (0x97 → cylinder).** The earlier
  arc-driven attempt fed 0x97 values straight into the paired
  cylinder form as its parameter `t`, which coincides only when the
  form has `u0 = 0, du = 1` and aligned axes (the Holes/pocket
  rims). The values are arc lengths `s` on the rim circle from the
  arc plane's own U axis (centre in plane coordinates, radius;
  verified against direct-keyed cylinder rims corpus-wide:
  `α(s) = s/R`, centre on the cylinder axis, radii equal). The
  surface coordinate is `u = R·(φ0 + sign·s/R_arc)` with `φ0` the
  plane U axis in the cylinder frame and `sign` from the plane
  normal against the cylinder axis, normalised into `[u_min,
  u_min + 2πR)` by whole turns; `t = (u − u0)/du`. Fail-closed on
  off-axis centres, radius mismatch, or non-perpendicular planes;
  the raw attempt remains as fallback. Jack's mid-range `u0`
  forms (e.g. `u0 = 138.749`, native t `±44.263` over
  `u ∈ [94.486, 183.013]`) and its quarter-turn phase offsets
  (arc planes at `φ0 = −π/2`) decode exactly under the conversion
  (endpoint error 0.0 against straight-edge neighbours, versus
  12–35 mm for the raw values).
- **Solver writer-rounding floor.** The same vertex computed from
  independently stored cylinder and plane records agrees only to
  ~1.8e-5 mm on Jack_Branch_3 (7.9e-8 relative to the 223 mm model
  scale; axis components stored to ~3e-8), far above the previous
  64-ulp tolerance. The assignment tolerance is now
  `max(64 ulp(scale), 1e-7 · scale)`. A Dev census of per-vertex
  disagreement over every body whose faces decode puts this file
  alone between the ulp group and the next inconsistency group
  (>1e-3), which stays rejected.
- **Split arc chains in cylinder strips.** Three cylinder faces
  carry a five-edge loop: one rim side split into two quarter arcs
  meeting at an intermediate vertex, the other side a single half
  arc. The strip triangulation now merges consecutive arc edges
  into chains and requires equal merged lengths (13 points per
  side on the measured faces).
- **Simple (not necessarily convex) plane loops.** The bent
  branch end faces are genuinely non-convex outer loops with two
  circular holes, and one side face is a rectangle with collinear
  intermediate vertices on its long edges. Plane loops are now
  accepted when planar and simple in projection (proper-crossing
  free); convexity keeps the strict path and is reported honestly
  via `planar_faces_convex`. The fan shortcut tries every corner
  as centre (a corner on a collinear edge fans a sliver), and ear
  clipping requires ears above the collinearity threshold and
  retries rotations when the greedy scan leaves a collinear triple
  as the final sliver (measured area 8e-9 mm² before the retry).

Validation: `Jack_Branch_3` decodes closed (340 vertices / 692
triangles, volume 22382.92 mm³ at the 15° arc step; 22416.20 mm³ at
a 1° step, the expected chord-tessellation convergence; minimum
triangle area 0.94 mm²). Corpus sweep before acceptance: 23
additional Dev files decode standalone (22 already pass through
primary routes; the solver floor also closes their cross-record
rounding), zero lost, zero changed signatures among the 121
previously decoding files.

### Full-run acceptance of the Jack_Branch_3 increment

Run `20261212T010808Z-6cd6c4` was accepted against baseline
`20261212T003327Z-00bbf7` (same corpus digest, Python engine,
`include_exact_step=False`): Dev L2 **1,278/1,381 (92.54%)**,
held-out-v1 61/61. The per-SHA join found exactly one fail-to-pass
transition — `Jack_Branch_3` — zero pass-to-fail, and zero
triangle/vertex-count changes on already-passing Dev parts. The
report is
[`fitness/reports/20261212T010808Z-6cd6c4.json`](../../fitness/reports/20261212T010808Z-6cd6c4.json).

## Addendum (2026-12-12): spline and cosine p-curves (0xa0 / 0x9b) — Jack_Frame

`Jack_Frame`'s winning body (6163, 68 faces) failed only on edges
whose p-curves are class `0xa0` (16 records) or class `0x9b` (32
records, plane/cylinder rim pairs); every other edge decoded. Two
measured laws were missing:

- **Class-0xa0 quintic Hermite spline p-curves.** Layout (remainder
  after the reference list): seven-u32 header `(5, 0, 0, n, 0, 0, 0)`,
  `n−1` interior knots, multiplicities `(6, 3, …, 3, 6, n)`, grouped
  f64 arrays `u, v, du/dt, dv/dt` at the knots, a `u16 = 1` flag,
  second derivatives `d2u/dt2, d2v/dt2`, and a `(0.0, T)` trailer
  (total `42 + 60n` bytes). The curve is the quintic Hermite spline
  matching values and first/second derivatives at every knot in
  surface `(u, v)`; endpoint arrays are exact curve points (paired
  records' corresponding knots coincide in 3D to ~0). Interior
  cross-surface agreement between paired cylinder forms is
  ~1e-6–6e-6 (cubic Hermite is 100× worse; Catmull-Rom / natural
  spline ~1e-2), inside the solver tolerance. Header, multiplicity
  pattern, flag and trailer are enforced fail-closed (corpus sample
  over Dev: the pattern holds on ~94% of plane/cylinder/cone 0xa0
  records; the rest keep failing closed as before). Sampling
  subdivides by t-extent per segment only, so paired forms produce
  identical point counts.
- **Per-segment parameter entries.** Multi-segment spline endpoints
  are recorded per segment: the parameter value is the offset inside
  segment `marker` (1-based), so the global parameter is the
  segment's left knot plus the value (measured: Jack_Frame e2794's
  end record carries value 1.09905… = last segment length, marker 3;
  e3608 carries 2.74277…, marker 2). The marker-1 `_parameter_map`
  rejects those records outright; `_parameter_entries` recovers
  value+marker under the same fail-closed layout selection and the
  spline attempt converts through the candidate's own knots.
- **Class-0x9b cosine rim p-curves.** The parameter is the paired
  cylinder's `u`. On the cylinder, `v(t) = A·cos(k·t − φ) + offset`
  with `k = 1/R` and `u = t` (a fixed 32-byte leading section; the
  shared 32-byte header's last pair is the cylinder's
  `(umin, umax)`, enforced exactly). On the paired plane both
  coordinates are cosine groups sharing the same `k` (u-group
  amplitude `R/|axis·n|`, v-group amplitude `R`, offsets at the
  axis∩plane point). Paired forms reproduce each other to ~1e-14
  on the measured Jack_Frame rims (exact plane∩cylinder law, not
  an approximation).
- **Generalized cylinder strips.** Jack_Frame's spline-rimmed
  cylinder patches have unequal chain point counts (17 vs 4 on
  face 5140) and multi-edge stepped sides (face 5420's uv boundary
  is a staircase). When the exact two-chain strip does not apply,
  the boundary's two halves (chain + side) are zipped at matching
  arc-length fractions, with explicit corner triangles (a corner
  fan would create the same vertex-pair diagonal the neighbouring
  plane face's ear clip uses, failing the manifold check). The
  previous equal-count strip path is unchanged and tried first.

Validation: `Jack_Frame` decodes closed (494 vertices / 988
triangles, volume 68395.66 mm³, minimum triangle area 0.009 mm²,
bbox x[−50.8, 50.8] y[−69.85, 69.85] z[0, 39.62]). Corpus sweep
before acceptance: 27 additional Dev files decode standalone
(26 already pass through primary routes — they validate the
quintic law on plane/cylinder/cone surfaces — plus Jack_Frame),
zero lost, zero changed signatures among previously decoding
files. The probe gains a pinned `jack-frame-target` case
(494/988).

### Full-run acceptance of the spline/cosine increment

Run `20261212T014109Z-3001e0` was accepted against baseline
`20261212T010808Z-6cd6c4` (same corpus digest, Python engine,
`include_exact_step=False`): Dev L2 **1,279/1,381 (92.61%)**,
held-out-v1 61/61. The per-SHA join found exactly one fail-to-pass
transition — `Jack_Frame` — zero pass-to-fail, and zero
triangle/vertex-count changes on already-passing Dev parts. The
report is
[`fitness/reports/20261212T014109Z-3001e0.json`](../../fitness/reports/20261212T014109Z-3001e0.json).

## Addendum (2026-12-12): ellipse and extruded surfaces (0x98 / 0xd2) — ContouringInstance

The ContouringInstance final body (11664, 12 faces) failed on two
faces of class `0xd2` and one plane face whose rim edges are class
`0x98` p-curves. Measured laws:

- **Class-0x98 ellipse p-curves (plane surfaces).** Layout:
  centre `(cx, cy)` in surface parameters, the `(1, 1)` u32 pair,
  semi-axes `a, b`, start angle `θ0`, an unused slot, the total
  parameter `2π·scale` with `scale = hypot(a, b)` to writer
  rounding, and the 1.0 marker, with an optional 8-byte trailer
  (72-byte and 80-byte remainders both measured). A point at
  parameter `t` sits at angle `θ0 + t/scale`:
  `(cx + a·cos θ, cy + b·sin θ)`. Verified knot-exact (~1e-14)
  against the paired spline rim points of the extruded faces.
- **Class-0xd2 extruded surfaces.** Layout (80-byte remainder):
  unit extrusion direction, `(vmin, vmax, 1.0)`, `(0, 0, umax)`,
  and the `(1, 1)` tail pair, referencing one class-0xc0 curve
  whose single p-curve is a 0x98 ellipse on a plane. The surface
  point is `profile(u) + v·direction` (profile = the ellipse
  curve). Only this measured profile kind ships; other 0xd2
  profile kinds (tails `(1, 2)`, `(1, 3)`, … in other files) fail
  closed. Corpus census: 0xd2 winner-body faces occur in 18 Dev
  files, of which only ContouringInstance currently fails L2.
- **Long loop tails on 0xd2 faces.** Those loops carry an
  `82 + 6e` byte tail: the standard `9 + 6e` structured tail, the
  loop's trimmed `(umin, vmin, umax, vmax)` bounds as f64s, and a
  constant trailer. Accepted only on extrusion surfaces with
  finite ordered bounds inside the surface ranges.
- **Spline sampling step.** Long splines (measured T=138 on the
  contouring ellipse rim) now subdivide at
  `max(0.35, range/128)` t-units instead of a fixed 0.35, keeping
  hole loops under the face-vertex cap; the count remains a
  function of the shared knots/range only.

Validation: ContouringInstance decodes closed (346 vertices / 688
triangles, volume 90673.69 mm³, bbox x[−100, 100] y[−80, 80]
z[0, 21]). Corpus sweep before acceptance: 4 additional Dev files
decode standalone (the three CAAElecConnect Part3 copies, already
passing through primary routes, plus ContouringInstance), zero
lost, zero changed signatures. The probe gains a pinned
`contouring-target` case (346/688).

### Full-run acceptance of the ellipse/extrusion increment

Run `20261212T020324Z-9a461f` was accepted against baseline
`20261212T014109Z-3001e0` (same corpus digest, Python engine,
`include_exact_step=False`): Dev L2 **1,280/1,381 (92.69%)**,
held-out-v1 61/61. The per-SHA join found exactly one fail-to-pass
transition — `CAAMaiUdfFor2DProfileContouringInstance` — zero
pass-to-fail, and zero triangle/vertex-count changes on
already-passing Dev parts. The report is
[`fitness/reports/20261212T020324Z-9a461f.json`](../../fitness/reports/20261212T020324Z-9a461f.json).

## Correction addendum (2026-12-11, independent review A2)

Two early sections above describe the selection/loop laws as shipped
by their own increments; later increments superseded them, and the
text now records the supersession explicitly:

- **Tied largest bodies** (early text: "A tie at the maximum still
  returns no mesh" and the "tied-largest-body negative" test): the
  current decoder accepts tied largest bodies only when every tied
  body decodes to the same mesh signature
  (`src/catpart/geometry/e5_planar.py` `_mesh_signature`): quantized
  vertices (9 decimals) plus volume/area rounded to 4 decimals.
  "Identical" therefore means identical at that quantization, not
  bit-exact geometry. The pinning test is the positive
  `test_tied_largest_bodies_decoding_identically_produce_one_mesh`.
- **Non-convex loops** (early text: "non-convex loops ... fail
  closed"): the plane-forms increment accepts simple (non-self-
  intersecting) planar loops including non-convex ones; the early
  text referred to the convex-holes-only stage it described.

No metric, pin or acceptance table in this note changes; both
independent reviews (A: Savant, A2: Codex) verified the committed
fitness reports, pins and tests (57 passed) and found no fabricated
geometry. Figures in this note that come from uncommitted corpus
sweeps (signed volumes, fit residuals, sweep counts) remain
unverifiable from committed artifacts alone, as flagged by both
reviews; new evidence notes in this repo must carry committed CSVs.
