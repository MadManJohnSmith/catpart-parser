# The dup-pin oracle (U4-D): independent verification of the welded loops

Date: 2026-11-29. Branch `fleet/v3-dup-pin-oracle` (worktree
`fleet-v3-dup-pin-oracle-7b7604df3bde288f`), base `fb4b0af`. The oracle
half of the audit's debt #1 (the ablation half is
[`2026-11-29-phase3-dup-pin-ablation.md`](2026-11-29-phase3-dup-pin-ablation.md),
re-measured on HEAD in
[`2026-11-29-phase4-fidelity-and-laws.md`](2026-11-29-phase4-fidelity-and-laws.md)).

## 0. What is verified, and why an oracle is possible at all

The dup-pin law (`vote.dup_pin_map`) pins every loop-referenced skip
slot to the bit-exact coordinates of its immediately preceding written
element. Its own battery (`curves.loop_is_battery_supported`) tests the
pinned coordinates coplanar against the record's stored normal — and
leaves the normal-less loops untested: the audit measured 90.4% of the
loops not verifiable and 95.6% precision on the verifiable rest.

A skip slot has no words in the file (the 2-bit table law), so its
coordinates cannot be read directly — the refuted hypotheses
(`src/catpart/geometry/curves.py` docstring: H1 offset-into-records,
H2 inline compressed) rule out every hidden coordinate source. What an
oracle can still test is WHICH written element the law picked: the
law's claim is a specific adjacency, and a wrong pin (a copy of a
DIFFERENT vertex) is geometrically detectable.

## 1. The exact signal

A facet loop walks a face's boundary ring; the ring's written points
tile boundary curves the writer recorded separately as `33 3X`
records. Each skip position carries an independent constraint:

- **constraint side (no dup rule anywhere):** the nearest written
  elements on both sides of the skip along the loop, and the `33 3X`
  curves they lie on — parsed by the canonical walker
  (`catpart.brep.curves.iter_curve_records`), decoded by the shipped
  law-checked accessors (`decode_circle`, `decode_midring`,
  `decode_line` with its `p_rep_ok`/`length_ok` G2 gate), at
  `curves.R_TOL` (5e-3, the stage-4a cross-check tolerance — NOT the
  battery's `PLANE_TOL`). Circle/midring constrain as the spherical
  shell `||p - c| - |r|| <= tol`; a law-holding line as the segment
  `P -> P+Q`.
- **tested side (the law's claim only):** the pinned point must lie on
  those curves.

Per-skip verdicts: `verified` (the pin lies on a curve BOTH written
neighbors lie on — the strict mid-curve form), `verified-corner` (the
strict intersection is empty; the pin lies on one neighbor's curve — a
real corner), `violated` (the neighbors carry memberships and the pin
is on none — the law grabbed the wrong element), `undecided` (no
written neighbor lies on any record), `unpinnable` (the law already
fails the loop closed; counted, not scored). Secondary signals: the
`coincident-neighbor` flag (the pin equals an immediate loop
neighbor's coordinates — consistent with the writer's degenerate-quad
convention AND with a one-step-off pin, so reported, never
auto-scored) and the cross-loop slot consistency (the same slot in
several loops gives independent constraints; verified-in-one /
violated-in-another is a `slot-conflict`, impossible under the law
unless one loop's constraint is wrong).

Independence: the constraint side reads raw bytes (`33 3X` records)
and raw written words only; the dup rule enters on the tested side
alone. The battery's normal-less blind spot is exactly what closes:
verification no longer needs the stored normal.

## 2. What it does NOT discriminate (the honest limits)

- **Bit-exactness.** Passing means the pin is CONSISTENT with the
  skip's boundary geometry, not proven identical to the writer's
  vertex. No independent per-slot coordinate source exists.
- **Shell, not curve.** `33 37`/`33 33` carry no plane normal, so the
  circle constraint is the spherical shell — weaker than true curve
  membership. The midring's direction pair is in-plane but the plane
  itself is unknown.
- **Adjacent-step pins.** A pin to the neighboring ring point on the
  same curve passes; the `coincident-neighbor` flag catches the
  degenerate special case, but a general one-step-off pin on a coarse
  ring sits inside the blind spot at ring-spacing scale.
- **Foreign records.** Records are parsed over the whole file body, so
  a foreign record can in principle contribute a constraint —
  self-guarded: a curve only constrains a skip whose own written
  neighbors lie on it.
- **Topology.** The oracle verifies COORDINATES, not the manifold
  guard's decisions; the sustained set it reports is the
  battery-supported candidate set, reconciled against the summary's
  own `dup_pin_loops` (mismatches name manifold-guard refusals).

## 3. The committed negatives (the discriminating edge)

`dup_pin_oracle.selftest()` (and `tests/test_dup_pin_oracle.py`, 15
tests) pin every verdict class against synthetic element spaces and
raw records: an on-curve pin verifies, an off-curve pin violates, the
corner form pins as corner, an uncovered skip stays undecided, a
law-FAILING `33 32` constrains nothing (the display's same gate), a
law-holding line constrains, an off-segment pin violates, the
coincident case flags, and an unpinnable loop fails closed. The
cross-loop `slot-conflict` class is pinned separately.

## 4. The fixture run (the CLI, corpus-wide ready)

`scripts/triage/dup_pin_oracle.py` drives the SHIPPED decode
(`build_export` with `composite._e0b_dup_pin` wrapped to capture each
store's dropped loops — the weld's own candidate set, unchanged),
parses the records from the raw bytes, classifies, reconciles, and
writes `docs/evidence/data/dup-pin-oracle-{loops,claims}.csv`. Run
over the five e0b/curve-entries fixture variants (generated bytes, NOT
corpus):

| Fixture | dropped loops | battery-supported | summary `dup_pin_loops` | skips verified/corner/violated/undecided |
|---|---:|---:|---:|---|
| e0b-dup-pin | 2 | 2 | 2 | 0/0/0/2 |
| e0b-normal-less | 2 | 2 | 2 | 0/0/0/2 |
| e0b-nonplanar | 2 | 1 (the shipped gate refuses one) | 1 | 0/0/0/2 |
| e0b-degenerate-split | 1 | 1 | 1 | 0/0/0/1 |
| curve-entries | 1 | 0 (refused) | 0 | 0/0/0/1 |
| **total** | **8** | **6** | **6** | **0/0/0/8** |

Reconcile mismatches: 0 of 5 parts. The oracle's battery cross-tab
agrees with the shipped gate on every loop, including the refused
ones.

**Reading the run.** The composite fixtures carry no `33 3X` records
(`curves=0` per part), so every fixture skip is `undecided` — the
oracle's coverage on fixtures is 0 by construction, and the run
demonstrates the machinery, the reconciliation and the fail-closed
verdicts, not a confirmation of the law. The law's verification on
real geometry is the CORPUS run, which this ticket does not execute
(that is the corpus machine's half): the same CLI over the manifest
rows,

```
.venv/bin/python -I scripts/triage/dup_pin_oracle.py \
    --out-dir <out> <part1.CATPart> [<part2.CATPart> ...]
```

produces the per-loop rows, the claims CSV (stage4b schema: the
boundary-curve claim labeled from the measured scope, `fact` only with
decidable observations, `unknown` at 0) and the reconciliation totals.
The audit's 788 dup-pin parts (the `curve-entry-loops-exported-dup-pin`
population) are the intended first slice.

## 5. Claims this note makes

| claim | label | scope |
|---|---|---|
| the oracle discriminates a wrong pin (off-curve -> violated) | fact | committed synthetic negatives |
| the oracle's battery cross-tab reconciles with the summary's `dup_pin_loops` on the fixture set | fact | 5 fixture variants, 8 loops |
| the dup-pin pins lie on the skip's boundary curves | **unknown on fixtures** (0 decidable observations) | — the corpus run decides |
