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

## Frontier (next decision tickets, in order)

1. **Class 0xd2 surfaces** — two faces of
   `CAAMaiUdfFor2DProfileContouringInstance` final body; question:
   identify the surface kind (sphere/torus/cone) from payload +
   passing-control tessellation before any decode.
2. **AB-frame-only parts** — `CAASddCreatePlate`/`CAASfdCreatePlate`,
   WT profiles, `PalmDown5motors2`: geometry lives in the compact
   A/B store the exporter does not locate; question: locate without
   inventing extent.
3. **Missing/empty store parts without E5** (~21): question per
   family whether a nested CATSeeBodyCont/CATXDocLinkCont stream
   carries the geometry in an unlocated form, or the part is
   honestly blank (sketch/toolpath samples).
4. **Remaining bounded-E5 finals** (PCB-Coiffe, Bague-Vissage, Jack
   frames, Support-Servo, Patin-class plane arc edges): question
   per family which attempt law or surface form still rejects.

## Not yet specified (fog)

- Whether the remaining bounded-E5 finals with cylinder faces
  (PCB-Coiffe, Bague-Vissage, Jack frames, Support-Servo) share one
  law or several writer variants — answer comes after ticket 1.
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
