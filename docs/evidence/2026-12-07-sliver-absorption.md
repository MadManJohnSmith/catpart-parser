# Sliver absorption after face refinement (dyn-45)

**Question.** dyn-31 (``2026-12-07-none-faces-diagnosis.md``) found 2,991
sliver faces among 8,305 unfitted closed-shell faces on 254 ``dev`` parts,
and slivers were the top greedy class: handling them alone covers 59
parts that have no other none-face class. Slivers are negligible by area,
so the proposal was to absorb each sliver's triangles into a neighbouring
face group whose already-fitted surface reproduces them, instead of
inventing new geometry.

**What was built.** ``src/catpart/brep/sliver_absorb.py`` runs after
``refine_face_groups`` and before the exact-solid build. It uses the
dyn-31 sliver criteria unchanged (few points, small area, thin bbox, poor
triangles), finds neighbours over coordinate-welded shared mesh edges, and
absorbs a sliver only into a neighbour whose fitted surface keeps every
sliver vertex within 1e-3 mm *and* whose analytic normal agrees with every
sliver triangle within 30 degrees. The neighbour surface is never refit or
moved; when no neighbour passes, the sliver stays put and is labelled
``sliver-unabsorbable``. The emitter adapter exposes it behind
``--absorb-slivers`` / ``CATPART_ABSORB_SLIVERS=1``, default OFF.

**Evaluation.** The production adapter
(``exact_step_emitter:emit_exact_step``) was run through
``exact_step_corpus_run.py`` in both arms (flag off / flag on) over 213
``dev`` parts: the 133 dyn-31 sliver-bearing parts (59 sliver-only + 74
mixed) and a deterministic 80-part sample of wave-5 exact parts, chunks of
40, batch 5, 300 s per part, 8 GiB address-space cap. Raw JSONL stays
under ``~/.local/state/catpart-parser/coding-plan/runs/dyn-45/``; the
committed CSVs are ``sliver-absorption-before-after.csv``,
``sliver-absorption-regression-sample.csv`` and
``sliver-absorption-classes.csv``.

## Result: no part unblocked

| population | parts | exact before | exact after | regressions |
|---|---:|---:|---:|---:|
| sliver-bearing (dyn-31) | 133 | 0 | 0 | - |
| - sliver-only | 59 | 0 | 0 | - |
| - sliver-mixed | 74 | 0 | 0 | - |
| previously exact sample | 80 | 80 | 80 | 0 |

Not one part changed status between the arms. The regression sample is
clean (80 of 80 exact in both arms, 0 regressions, 0 lost baselines), so
absorption is harmless where it cannot help -- but it never helped either.

## What still blocks after absorption

Classes of the 133 sliver parts in the flag-on arm
(``sliver-absorption-classes.csv``):

| class | count | share |
|---|---:|---:|
| ``unfitted-faces`` (a non-sliver face) | 69 | 51.8797% |
| ``sliver-unabsorbable`` | 63 | 47.3684% |
| ``edge-spline-exceeded`` | 1 | 0.7519% |

So the fail-closed rule fires often: 63 parts still carry a sliver that no
neighbour reproduces within tolerance. That is the definition of the
label -- an absorbed vertex must stay within the 1e-3 mm rule-3 budget of
the surface that owns it, and these slivers do not fit any adjacent fitted
surface that closely. They are mesh noise *between* surfaces, not
coplanar leftovers *of* one.

Joining the still-failing parts with their dyn-31 none-face classes
(``dyn31-remaining`` rows, sliver excluded) names what blocks next:
``unexplained`` 64, ``d_freeform`` 32, ``c_fillet_blend`` 24,
``f_fit_failure`` 4, and 59 parts whose only none-face class was slivers --
for those, absorbing the slivers does not remove the blocker, because the
part still fails on something the none-face diagnosis never saw (rules 2/3
or topology, not an unfitted face).

## Recommendation: keep it OFF by default

The data does not support default-on: 0 of 133 sliver parts became exact,
while the flag adds a fitting-adjacency pass to every part. It also does
not support deleting it: the mechanism is fail-closed (0 regressions on 80
previously exact parts) and the 63 ``sliver-unabsorbable`` labels are a
useful, honest map of where a real fix would need a different idea -- a
neighbour refit with a declared tolerance, or handling the underlying
mesh defect -- rather than absorption into an unchanged surface.

## Reproduce

```bash
ulimit -Sv 8000000
.venv/bin/python scripts/triage/eval_sliver_absorption.py --run
.venv/bin/python scripts/triage/eval_sliver_absorption.py --build
.venv/bin/python scripts/triage/check_sliver_absorption_csvs.py
```
