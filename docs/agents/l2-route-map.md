# Wayfinder map: honest L2 ceiling route

## Destination

Maximize the Dev L2 mesh-export rate (the hill-climb eval is the
repository fitness protocol: `run_fitness`, Python engine,
`include_exact_step=False`, baseline = last accepted row in
`fitness/history.jsonl`) without ever emitting geometry the bytes
do not prove. The route ends when every remaining Dev failure is a
documented negative (no bounded surface / not a CATPart) or a named
open family with a measured diagnosis — expected landing
≈1,333/1,381 (96.5%), not 100% (see Decisions).

## Notes

- Skills applied per session: hill-climb (eval = fitness protocol,
  baseline recorded per accepted run), decision-shadow (candidate
  decoders run in probe/shadow against accepted meshes before any
  production acceptance), chief-of-staff memory = dated evidence
  notes under `docs/evidence/` (this map is the index for the E5
  route), jev-eval as a self-review rubric over diffs (simulation
  mode, `jev_called: false` — no external Jev service was chosen).
- Repo rule (AGENTS.md) overrides chief-of-staff delegation: no
  headless subagents; work executes in the main thread.
- Splits hygiene: design/tuning only on `dev` + TR-1700; held-out
  v1 only through the fitness protocol itself.

## Decisions so far

- [E5 directly linked planar body](../evidence/2026-12-11-e5-planar-body.md):
  single-link convex law, +1 (CAAOmbPart2), run `9079f6`, commit `9c98be9`.
- [Multi-body selection + holed faces](../evidence/2026-12-11-e5-planar-body.md):
  unique largest linked body, multi-loop faces, parity orientation,
  +1 (ContouringTemplate stepped solid), run `514e45`, commit `9c98be9`.
- [Cylinder hole walls](../evidence/2026-12-11-e5-planar-body.md):
  class-0xc9 law, arc subdivision shared with disc hole loops,
  +2 (CAANuts6Sides/CAANuts4Sides), run `234f8b`, commit `3b37c08`.
- [Pocket fillets + absolute cylinder phase](../evidence/2026-12-11-e5-planar-body.md):
  `φ = u/R`, trimmed limits to one full turn, pocket edge-use tails,
  tied largest bodies accepted only on identical decoded surface;
  +2 (both DoublePocket UDF finals), run `ea7c07`, commit `a13af79`.
- [Cone faces + arc-keyed cylinder rims](../evidence/2026-12-11-e5-planar-body.md):
  class-0xca law (slant v, arc-length-scaled u, 48-byte p-curve
  form), cylinder forms driven by 0x97-arc-keyed circle parameters,
  tolerance-based two-reference guard; +3 (HolesWithChecksRules,
  CAAOmbPart1, PN-27112000-1700), run `0bfab4`, commit `0e7ead4`.
- [Compact plane form + Jack writer forms](../evidence/2026-12-11-e5-planar-body.md):
  90-byte axis-aligned plane records (selector byte + axis signs),
  Jack face/loop tails, class-0xc1 composite curve references;
  +1 (CATIA1 Part2), run `17fe99`, commit `8020fa3`.
- [Remaining plane forms + dual-parameter offsets](../evidence/2026-12-11-e5-planar-body.md):
  98/106/114/122-byte plane layouts, whole-turn and constant-offset
  dual-parameter equivalences; +1 (PCB-Coiffe), run `00bbf7`,
  commit `efaabcf`.
- [Jack_Branch_3: arc phase + solver rounding](../evidence/2026-12-11-e5-planar-body.md):
  0x97 arc lengths converted to cylinder `u` through the arc
  plane's phase (centre-on-axis fail-closed), solver tolerance
  floor `1e-7·scale` for cross-record writer rounding, split arc
  chains in cylinder strips, planar+simple plane loops (bent end
  faces, collinear intermediates); +1 (Jack_Branch_3),
  run `6cd6c4`, commit `6b911e2`.
- [Spline and cosine p-curves (0xa0/0x9b)](../evidence/2026-12-11-e5-planar-body.md):
  class-0xa0 quintic Hermite spline p-curves (values + first/second
  derivatives at knots, fail-closed header/multiplicity/trailer),
  per-segment parameter entries (marker = 1-based segment index,
  value = local offset), class-0x9b cosine plane/cylinder rim law
  (`k = 1/R`, exact to ~1e-14 across paired forms), generalized
  cylinder-strip zippers for unequal chains and stepped sides;
  +1 (Jack_Frame, 494v/988t), run `3001e0`, commit `781f5fe`.
- [Ellipse + extruded surfaces (0x98/0xd2)](../evidence/2026-12-11-e5-planar-body.md):
  class-0x98 ellipse p-curves (`θ = θ0 + t/scale`, `scale =
  hypot(a, b)`), class-0xd2 extrusion of an ellipse profile
  along a unit direction (only the measured `(1, 1)` profile kind
  ships), long `82+6e` loop tails carrying trimmed bounds,
  adaptive spline sampling step; +1 (ContouringInstance,
  346v/688t), run `9a461f`, commit `c07e7e0`.

## Frontier (next decision tickets, in order)

1. **Class 0xf1 fillet surfaces** — measured diagnosis (2026-12-12,
   not yet shipped): 0xf1 is a composite blend record (5 refs,
   28-byte tail with kind u16 ∈ {1, 2, 3}). Kind 1: fillet between
   the two plane refs, underlying surface = ref0 cylinder whose
   (u, v) matches the F1 p-curve coefficients exactly on the
   Support-Servo-Para boundary lines (u=0 and u=π both lie on the
   base R2 cylinder). Kind 2: fillet between ref1 cylinder and
   ref2 plane, underlying torus = ref0 class-0xcc (201 B: centre,
   orthonormal frame, major 38 / minor 2 fillet radii); measured
   mapping `θ = u/R_major`, `φ = v/2` against the decoded seam
   curves. Kind 3: corner patches on class-0xcb records (153 B,
   axes scaled by the minor radius). Only 2 Dev files currently
   fail with 0xf1 winner faces (Support-Servo-Para needs all three
   kinds; Bague-Vissage-Propu needs kind 2); 82 already-passing
   files offer shadow validation. Question: confirm kind-1 (u, v)
   identity and kind-3 law from seam ground truth, then ship
   fail-closed per kind.
   (dyn-129, 2026-12-11: re-measured and still not shipped. Kinds
   are `1:6;2:3;3:2` in Support-Servo and `2:4` in Bague; a kind-1
   p-curve evaluated on ref0 through the 0xf1 surface key matched
   its paired plane endpoints exactly on the one evaluable seam
   pair. Kind 1 also needs the `82+6e` loop bounds form on a
   cylinder and the unmeasured edge-use tail `0x29`; kind 2 needs a
   torus path; both bodies keep non-fillet edge failures, so 0xf1
   alone cannot close them. See
   `docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md`.)
2. **Remaining plane selectors** (114 B byte 2; rare 106 B bytes)
   — ambiguous or unsampled layouts; question: resolve from more
   solved straight edges.
3. **AB-frame-only parts** — `CAASddCreatePlate`/`CAASfdCreatePlate`,
   WT profiles, `PalmDown5motors2`: geometry lives in the compact
   A/B store the exporter does not locate; question: locate without
   inventing extent.
4. **Missing/empty store parts without E5** (~21): question per
   family whether a nested CATSeeBodyCont/CATXDocLinkCont stream
   carries the geometry in an unlocated form, or the part is
   honestly blank (sketch/toolpath samples).

## Not yet specified (fog)

- Whether the remaining bounded-E5 finals with cylinder faces
  (Bague-Vissage, Support-Servo) share one law or several writer
  variants — answer comes after tickets 1–2.
  (Jack_Branch_3, PCB-Coiffe and Jack_Frame are settled: same
  cylinder/plane laws, different writer dialects.)
- The exact-STEP percentage objective (separate metric, OCCT gate)
  and TR-1700 fidelity are different hills; this map only climbs L2.

## Out of scope

- Emitting meshes for the 44 reference-plane-only parts or the
  non-CATPart stubs: no bounded surface exists in the bytes;
  reaching 100% would require inventing geometry (20 km reference
  squares) or redefining the denominator — an owner re-baseline
  decision, not a climb (see
  `docs/evidence/2026-11-29-reference-plane-only.md` §3).
- Per-link intermediate bodies (initial pads of multi-feature
  parts): measured to be pre-final stages, never the shipped shape.
