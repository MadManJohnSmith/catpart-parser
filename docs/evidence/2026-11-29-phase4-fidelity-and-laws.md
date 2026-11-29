# Phase 4 (honesty audit): fidelity re-measured on HEAD, F_int in mm², the laws registry, and T3

Date: 2026-11-29. Branch `audit/honesty`.

## 0. Runs and exact commits

Every run below is on `e6b80b4649cd272d8f3e9e64cedd1d8a9dda3d01`, whose `src/`
is byte-identical to `e18e832`. Each tool writes the commit and the `src/` git
status into its own output (`src_dirty: false` throughout). The corpus is the
full manifest, 1,824/1,824 rows sha256-verified, copied from agentvm2 to
Gallifrey at `/home/alan/dev/catpart-corpus` (it had been left out of the
workspace move, not deleted).

| Run | Tool | Machine |
|---|---|---|
| Oracle PLYs: Audi, Ducati, Dodge (baseline; dup-pin-off; t3-off) | `catpart.geometry.export.build_export` under `scripts/ablate_dup_pin.py` or with `RELAXED_SHORT_MARKERS = ()` | Gallifrey |
| Surface distance and weld/T3 diagnosis | `scripts/triage/p4_weld_diagnosis.py` | Gallifrey |
| Corpus ablations: baseline, t3-off, p1g-off, w4-0x50-off | `scripts/measure_parts.py` | Gallifrey |
| F_int, corpus and oracles | `scripts/f_int.py` | Gallifrey |
| Held-out candidate census | GitHub API, plus `runner._classify_file` on samples | Gallifrey |

## 1. Fidelity on HEAD (`F_ext`)

### 1.1 The oracles

| Pair | Status | Why |
|---|---|---|
| Audi R8 | **valid** | same tessellation: 225,958 of 225,958 exported triangles match a reference triangle one-to-one |
| Ducati Motor | **valid** | 251,365 / 251,380 one-to-one |
| Dodge Challenger | **`invalid-oracle`** | 0 / 435,988 reference triangles match one-to-one, 0 of 2,017,633 exported vertices lie within 2e-3 mm of a reference vertex, bbox diagonal ratio 10.16, area ratio 263.8 (export 3,222,914 triangles). The reference is an independent re-tessellation of a different extent (W20), so it fails the audit's validity gate (< 50% matched and bbox mismatch) and is not scored. |

### 1.2 Surface distance, both directions, and area

Each mesh is sampled at every vertex, triangle centroid and edge midpoint. Each
sample is measured to the nearest point of the other mesh's triangles: exact
point–triangle distance, with every sample above 1e-3 mm re-measured on an
AABB tree. That makes p95 and max exact, not vertex-to-vertex.

| Pair | ours → ref p95 | ours → ref max | ref → ours p95 | ref → ours max | Area ours/ref |
|---|---:|---:|---:|---:|---:|
| Audi R8 | 0.00026 mm | 0.00099 mm | 0.00026 mm | **18.51 mm** | 0.999753 |
| Ducati Motor | 0.000035 mm | 0.00081 mm | 0.000035 mm | 0.00081 mm | 0.99999995 |

- **Ours → ref:** below 0.001 mm everywhere on both pairs. Nothing the export
  emits lies off the reference surface.
- **Ref → ours max on Audi (18.5 mm):** this is the export's only real gap. The
  reference has 15 triangles the export lacks. Their area agrees with the two
  dup-pin loops the mesh guard refuses (11,097 mm², §2, against the oracle's
  net missing 11,446 mm²). That they are the same triangles is an inference
  from the area match; it was not checked triangle by triangle.
- **Ducati:** the 15 unmatched triangles on each side fall within the same
  0.0008 mm.

### 1.3 Why "23.3–26.6% of welded triangles are not exact" was wrong

The Phase 3 split came from W12's triangle key
(`w12_oracle_lib.triangle_key_set`), which rounds every vertex to 3 decimals,
a 1 µm grid. Exported vertices are f32. The Audi reference is an ASCII STL
with 7 significant digits. A coordinate that sits near a rounding boundary
lands in different cells on the two sides, so identical triangles get
different keys.

Measured on the welded triangles (baseline minus dup-pin-off, by vertex
triple):

| Pair | Welded | With a vertex whose 1 µm rounding differs from its snapped reference twin | W12 "non-identical" (Phase 3) | Max snap distance |
|---|---:|---:|---:|---:|
| Audi R8 | 57,498 | 15,445 (26.9%) | 15,313 | 0.00069 mm |
| Ducati Motor | 22,367 | 5,118 (22.9%) | 5,204 | 0.000085 mm |

With nearest-vertex snapping at 2e-3 mm (the coarsest reference resolution,
far below the vertex spacing), **every welded triangle is an exact reference
triangle**:

- Audi 57,498/57,498 (9,990,435 mm²), whose own surface deviation is at most
  0.00089 mm;
- Ducati 22,367/22,367 (125,832 mm²), at most 0.00081 mm.

So there is no diagonal flip and no geometric deviation on either oracle. Of
the four diagnosis classes, `diagonal-flip-*` and `other` are empty. Data:
`data/phase4-weld-diagnosis-{audi,ducati}.json`.

This does not validate the weld on the other 786 parts that use it, which have
no oracle. The viewer keeps its `inferred` badge.

## 2. F_int: declined geometry in mm²

> **53 vs 89.** README and site count **89** passing Dev parts with declined
> geometry: parts whose `quality` block names any declined unit. That
> includes curve-entry loops with no coordinates and refused route records,
> which have no measurable area. F_int counts the **53** passing Dev parts
> where a refused unit has measurable area > 0, and all 53 are among the 89.
> The audit's earlier "121" counted a different warning set: it included
> `unused-pool-vertices` and degenerate `members-filtered`, which lose no
> surface, and left out refused route records. It is superseded.

`scripts/f_int.py` wraps `EdgeGuard.admit` for one process; `src/` is
unchanged. It measures each refused unit against the emission site's own
`points`:

- **Primary seam:** counted only on its sliver arm. Measurement reverts when the
  seam is declined, because the pre-seam emission is returned unchanged.
- **Composite store:** it decodes twice (seam off, then seam armed). Only the
  kept pass counts.
- **Reconciliation:** every part is checked against the summary's own `quality`
  counts. Primary and extended counts must be equal; dup-pin, T3 and route
  counts must be at most the summary's. **Unreconciled parts: 0 of 1,352 Dev
  and 0 of 61 held-out exports.**

Calibration on the oracles:

| Pair | Declined units / area | Measured missing |
|---|---|---|
| Audi | 2 dup-pin loops, **11,097 mm²** | 11,446 mm² |
| Ducati | none | 1 mm² |

| Split | Exports | With declined area > 0 | By site (parts / units / mm²) | Declined share over parts with any (p10 / median / p90 / max) |
|---|---:|---:|---|---|
| Dev | 1,352 | 53 | extended-header 36 / 345 / 14,072,525,041; dup-pin guard 20 / 521 / 57,608,224; primary sliver 14 / 16 / 0.8; see-body 1 / 1 / 153; T3 1 / 1 / 0.0 | 0.0003% / 0.1534% / 77.4% / 98.1% |
| Held-out | 61 | 6 | dup-pin guard 6 / 510 / 173,406 | 0.106% / 7.04% / 19.4% / 20.2% |

**Reading F_int.** It is an **upper bound** on missing area, not a measurement.
A refused unit is often surface that is already present, or a misread record.
On 8 Dev parts the declined area exceeds the whole exported area (up to 52× on
`ef61cfc2`). One part (`50c37f72`) accounts for 13.9 × 10⁹ mm², declined
against 10.8 × 10⁹ mm² exported. These are records the guard was right to
refuse, not lost surface.

The share is therefore published as a **distribution with its tail named**,
never as a corpus scalar. The two points where it can be checked against an
oracle agree: Audi within 3% of the missing area, Ducati at zero.

Per-part rows: [`data/phase4-f-int.csv`](data/phase4-f-int.csv) (63 parts with
any declined unit).

## 3. T3: the plan's removal was not executed

The plan said: "remove or put behind an experimental flag the T3 route, whose
run was rejected with +0 gains". The +0 is the 2026-11-20 L2 count. On HEAD,
after the 4-bit law gave 0x44/0x41 their semantics (closed fan / triangle
list), the T3 families change the geometry of many parts.

Measured with `RELAXED_SHORT_MARKERS = ()` against baseline, on the full
corpus:

| Split | L2 flips | Parts changed | Repos | Triangles | Area | Closed shells lost |
|---|---:|---:|---:|---:|---:|---:|
| Dev | 0 | 268 | 9 | +48,122 | +575,481 mm² | 214 |
| Held-out | 0 | 28 | 1 | +1,662 | +31,958 mm² | 21 |

On the oracles, every T3 triangle is an exact reference triangle: Ducati
8,077/8,077 (25,473 mm², deviation ≤ 0.00006 mm), Audi 1,453/1,453
(394,286 mm², ≤ 0.00046 mm). Data: `data/phase4-t3-diagnosis-{audi,ducati}.json`.

T3 is therefore L2-invisible, as dup-pin is, but it is not a +0 rule. It meets
the registry's law bar (296 parts, 10 repositories), and on both oracles its
output is exact surface. Disabling it would remove oracle-validated surface
and open 235 closed shells. **The removal is held for the owner's decision**;
no code changed.

## 4. The laws registry

[`data/phase4-laws-registry.csv`](data/phase4-laws-registry.csv) gives, per
rule, the adopter parts and repositories measured on HEAD, the method, the
oracle validation and the source. Rule: a rule is a `law` only with **≥ 5
adopting parts from ≥ 2 repositories**; otherwise it is a `candidate`.
`tests/test_laws_registry.py` enforces the status. Adopters are measured
either by the rule's own export warning (run `20261129T151242Z-1cd630`, same
`src/`) or by an ablation through `scripts/measure_parts.py`.

| Status | Rules |
|---|---|
| **law** | dup-pin weld (788 / 10), T3 0x44/0x41 (296 / 10), #64 P1g-escaped headers (50 / 5), B-spline tessellation (34 / 3), extended-header member filter (9 / 4) |
| **candidate**, one repository | W26 see-body (80 / 1), #63 face-GP (14 / 1), primary seam (14 / 1), W4 0x50 counter table (9 / 1), surface-members-filtered (2 / 1), W9 law R (2 placements, submarine), acc-Cont-Lft (1, submarine) |
| **candidate**, no adopter on HEAD | #70 relist skip and #72 tiebreak, L1.1, stage-15 dedup, W1-B multi-region, T1/T2 grids (runtime firings below) |

**Zero adopters: zero firings or zero effect?**
`scripts/triage/p4_route_firings.py` (on `98ca056`, `src/` = `e18e832`, all
1,442 parts) wraps each route's entry point and separates invoked, adopted and
declined:

| Route | Invoked | Adopted | Reading |
|---|---:|---:|---|
| #70 relist skip (and L1.1 and #72, which ride on it) | 0 parts | 0 | never runs: its trigger (chosen mesh not manifold with kept primary loops) never occurs |
| stage-15 dedup | 1,064 parts | 0 | runs as a check; 0 drops and 0 explicit declines |
| W1-B multi-region | 128 parts | 0 | the reading returns ok on 0 |
| T1/T2 grids | 232 scans | 0 | candidates on 1 part, refused by its gate |

So these are not "0 L2 flips with hidden effect": none of them changes any
exported part on HEAD. The registry records this per row (`runtime_firings`).
They stay in the code for now, unremoved.

The audit's ≤ 3-part list is refined, not confirmed:

- **#64 is a law by adoption.** It moved L2 by +2, but it changes 50 parts in
  5 repositories.
- **W26 (80 parts) and #63 are candidates.** All their adopters are in one
  repository.

## 5. Version labels

The 240 Dev parts reported as "pre-R15" carry no version marker. A byte scan
for `V5Rnn` tokens over the 236 marked `unknown`:

| Tokens found | Parts |
|---|---:|
| only V5R8–R14 | 154 |
| only R15 or later | 19 |
| mixed | 13 |
| none | 50 |

The other 4 have an empty version field. README and site now say "no version
marker (154 carry only V5R8–R14 tokens)" instead of "pre-R15".

## 6. Held-out v2

See [`../design/heldout-v2.md`](../design/heldout-v2.md).

- The Tardis `candidatos` folder yields nothing usable: the benchmarks are
  excluded, and Cummins is SolidWorks with 0 CATIA files.
- GitHub repository search yields 54 never-seen repositories with 792 CATParts.
- 10 of those repositories reach R25–R32. No R33–R35 source was found.
