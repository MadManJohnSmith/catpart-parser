# CONE support: fit, CONICAL_SURFACE emission and the measured dev gain (cp-08a, 2026-12-07)

The dyn-27 taxonomy ranked the rejected-face families and put `cone`
first: 2,740 faces across 265 `dev` parts, 95 parts "unlocked alone"
and a marginal gain of 54 over the 409-part wave-4 baseline
(`2026-12-07-unfitted-faces-taxonomy.md`,
`unfitted-faces-families.csv` and `unfitted-faces-per-part.csv` on branch
`fleet/dyn-27-unfitted-faces-taxonomy`).  This
ticket adds the missing half of the pipeline: the cp-05 cone fitter is now
robust enough for narrow/off-centroid patches and runs in the production
`refine_face_groups` path, and `exact_solid.py` emits `CONICAL_SURFACE`
faces and their conic/periodic topology.  The pre-registered OCCT metric
(`exact_step_validate.py` rules 1-3) is untouched.

## Split and population hygiene

Only the `dev` split was opened.  Held-out v1 was not read; held-out v2
was never touched.  The population is the 265 parts of the dyn-27
per-part CSV whose rejected-face `families` field contains `cone`; every
one of them was `emitter_refused`/`unfitted-faces` in the wave-4 dev run
([`exact-step-wave4-dev-parts.csv`](data/exact-step-wave4-dev-parts.csv)),
so the committed before count is 0 exact of 265.

`unfitted-faces-families.csv` reports 95 parts unlocked by cone alone.
That number includes the 41-part plane/cylinder baseline (its "alone"
column is the same 41 for the two baseline families).  Of the 95, 54 are
cone-bearing parts; those 54 are the cone-only stratum in the committed
CSV and were run first, followed by the remaining 211 cone parts.

Raw run artifacts (JSONL, logs, subset manifests) stay outside git under
`~/.local/state/catpart-parser/coding-plan/runs/cp-08a/`.

## What changed

### Fit (`src/catpart/brep/surface_fit.py`)

* **Normal-plane apex seed.**  A cone's tangent planes all pass through
  its apex, so a weighted 3x3 least-squares solve of
  `n . (p - apex) = 0` over the triangle normals gives an apex that does
  not depend on where the patch sits relative to its centroid.  The point
  cloud then gives the one-parameter slope `rho = tan(alpha) h` around
  that apex.  This is what fits the narrow, off-centroid patches the
  cp-05 centroid seed saw as a cylinder.
* **Fallback seed.**  The old `rho = r0 + tan(alpha) h` centroid
  regression remains as a second initialization; the candidate keeps the
  lower RMS of the two six-parameter LM fits.
* **Gates unchanged in spirit.**  `CONE_MIN_SEMI_ANGLE` rejects
  near-cylinders, `pi/2 - CONE_MIN_SEMI_ANGLE` rejects near-planes, every
  vertex must lie on the positive nappe, the radius is bounded by
  `CONE_MAX_RADIUS_FACTOR * diagonal`, and the cone must strictly beat a
  fitting plane/cylinder in RMS (`QUADRIC_RMS_RATIO`).  A fit that misses
  `tol_mm = 1e-3` or the gates returns `None` (the emitter then keeps its
  fail-closed `unfitted-faces` label).
* **Production integration after the split pass.**  `refine_face_groups`
  keeps its cp-04 plane/cylinder passes and its record-sub-split pass
  byte-for-byte; only after that does a remaining group get a cone
  attempt, before co-surface merging.  A group that fits a plane or a
  cylinder is never re-examined as a cone, so the plane/cylinder result
  on every currently-fitting part is unchanged.

The full ladder `fit_all_faces` (cone/sphere/torus/B-spline) is unchanged
in order and still available to future tickets.

### Emission (`src/catpart/brep/exact_solid.py`)

* `CONICAL_SURFACE` is in `_SUPPORTED_ENTITIES`; `_cone_equation`
  validates `origin/axis/radius/semi_angle`; `AXIS2_PLACEMENT_3D` +
  `CONICAL_SURFACE('',placement,radius,semi_angle)` is emitted.  AP214's
  radius is a positive length, so a fitted apex origin (radius exactly 0)
  is shifted one unit radius along the axis; the infinite cone is the
  same.
* Cone signed distance and gradient come from the dyn-10
  `quadric_intersections` evaluator (the same field its truncated-SVD
  corner refit uses), with a local apex-inclusive fallback.  Face
  `same_sense` is the area-weighted dot of the mesh normals with the
  analytic `radial cos(alpha) - axis sin(alpha)` gradient.
* A 360-degree cone band is classified by the shared axisymmetric
  `(theta, h)` machinery: two full rings are both `FACE_BOUND` (as for a
  cylinder), a single loop keeps the outer-bound role.  Cylinder loop
  classification is unchanged.
* Edges: plane/cone is `LINE` (plane through the apex), `CIRCLE`
  (perpendicular plane) or `ELLIPSE` (oblique plane); coaxial
  cone/cylinder and cone/cone pairs are exact `CIRCLE`s; every other
  cone pair (and the parabola/hyperbola plane cuts) uses the existing
  fit-aware projected `B_SPLINE_CURVE_WITH_KNOTS` fallback.  Corner refit
  and `EDGE_CURVE` emission reuse the dyn-18/dyn-23 machinery.
* An apex vertex interior to a single closed wire has no seam edge to
  bound the nappe; it is refused with the named label
  `cone-apex-degenerate` instead of emitting an unclosed face.  An apex
  reached through a boundary corner (two radial edges) is a valid patch
  and is emitted.
* The chord-volume bound includes cone lateral triangles
  (`rho_max * (1 - cos(span/2)) + 2 * vertex residual`, doubled).  The
  validator's `1e-3 mm` vertex bound and the rule-1/2/3 thresholds are
  not relaxed; rule 3 uses the declared chord bound exactly as it does
  for cylinders.

### Artifacts

* [`cone-before-after.csv`](data/cone-before-after.csv): one row per
  cone part (265), with the dyn-27 `families`/`cone_faces`, the claimed
  cone-fit counts, the wave-4 before status/cause and the post-change
  outcome.
* [`cone-failure-classes.csv`](data/cone-failure-classes.csv): the
  post-change failure classes over those 265 rows.
* [`cone-regression-sample.csv`](data/cone-regression-sample.csv): the
  80 previously-exact regression parts (40 `planar_only` exact + 40
  `planar_cyl` exact with at least one cylinder).
* `scripts/triage/check_cone_csvs.py` (`--selftest`, `--summary`) checks
  the headers, arithmetic, rule-flag/status consistency and class
  aggregates; `tests/test_cone_csvs.py` runs it in CI and
  `scripts/check.sh` invokes it after the dyn-23 CSV step.
* New corpus-free tests: `tests/test_cone_fit.py` (full cone, frustum,
  partial patch, apex, noise, near-cylinder/near-plane rejection,
  refine integration) and `tests/test_exact_solid_cone.py` (frustum
  emission + real OCCT, radius-zero rewrite, interior-apex refusal,
  plane/cone circle/ellipse/line, coaxial cone/cylinder and cone/cone,
  parabola B-spline fallback).

## Method

Fit diagnostic over the 265 parts (decode → `refine_face_groups` →
closed components; count `CONICAL_SURFACE` groups in solids):

```bash
RUN=~/.local/state/catpart-parser/coding-plan/runs/cp-08a
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  CARGO_BUILD_JOBS=2 .venv/bin/python '"$RUN"'/diag_cone.py
'
```

Production run through the untouched adapter
`exact_step_emitter:emit_exact_step`:

```bash
RUN=~/.local/state/catpart-parser/coding-plan/runs/cp-08a
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  CARGO_BUILD_JOBS=2 PYTHONPATH=scripts/triage \
    .venv/bin/python scripts/triage/exact_step_corpus_run.py \
      --manifest '"$RUN"'/cone-subset-manifest.csv --split dev \
      --emitter exact_step_emitter:emit_exact_step \
      --batch-size 25 --part-timeout-s 300 --resume \
      --out-jsonl '"$RUN"'/cone-run.jsonl
'
```

The 80-part regression sample used the same command with
`regression-manifest.csv` / `regression-run.jsonl` in the same run
directory.

## Results

**Cone subset: 0 → 41 exact-valid of 265** (`cone-before-after.csv`).
The cone-only stratum improved **33 of 54**; the remaining 211 mixed-family
parts improved **8 of 211**.  The fitter claimed at least one cone on
**212 parts / 2,224 faces**; **53 parts** still have no fitted cone
(mostly parts whose other families are torus/B-spline/none and whose cone
groups hit the near-cylinder/near-plane or Occam gates).

**Regression sample: 80 of 80 exact-valid before and after, 0
regressions** (`cone-regression-sample.csv`; 40 `planar_only_exact` + 40
`planar_cyl_exact_with_cylinders`).

Failure classes over the 265 cone parts (`cone-failure-classes.csv`):

| class | parts | cone-only | meaning |
|---|---:|---:|---|
| `unfitted-faces` | 202 | 8 | at least one face group still has no supported analytic surface |
| `exact_ok` | 41 | 33 | adapter emitted; rules 1/2/3 clean |
| `edge` | 14 | 6 | `edge-spline-exceeded`: projected B-spline did not converge |
| `rule2` | 4 | 3 | OCCT `BRepCheck` rejected the solid |
| `cone-apex` | 3 | 3 | interior apex with no seam edge (`cone-apex-degenerate`) |
| `shell-non-manifold` | 1 | 1 | decoded triangle component is not a two-manifold shell |

`cone_failure_classes.csv` sums to 265 and the exact row is the 41 above.
Of the 8 cone-only `unfitted-faces`, 5 parts fit no cone at all; the
other 3 fit some cone faces but still carry a rejected group.

Projected total if the zero-regression sample generalizes: 409 + 41 =
450 exact of 1,381 dev parts (32.58%), versus the dyn-27 cone upper bound
of 463 (33.53%).  This is not a full-dev rerun; only the 265 cone parts
and the 80-part regression sample were opened after the change.

## Honest negatives

* **Edge projection at tangency.**  The 14 `edge` parts mostly fail in
  `_interpolating_curve` on G1 cone/cylinder or cone/cone chains whose
  two mesh vertices are a chord of a strongly curved quartic; the
  two-surface Gauss-Newton projection has a rank-1 Jacobian there and
  jumps to another branch (measured one: the chord midpoint is 0.18 mm
  off the cylinder and the nearest projected point is 19 mm away).  The
  emitter refuses rather than relaxing `SPLINE_SURFACE_TOLERANCE_MM`.
* **Interior apex.**  Three cone-only parts have an apex vertex interior
  to a single boundary loop (`cone-apex-degenerate`).  A seam split into
  sector faces would be the follow-up; the current emitter refuses with
  the label.
* **Rule 2.**  Four parts reach a complete emitted file but OCCT rejects
  it (`BRepCheck_CheckFail`); three are cone-only.  These are kernel
  validity negatives, not a metric or tolerance change.
* **One shell negative.**  `SP02_ALPHA_AF_BLOC_BAGUE0` is
  `shell-non-manifold` before/after cone; the decoded component itself is
  not a two-manifold shell.
* **Fit misses.**  The 53 no-cone-fit parts are the near-cylinder/plane
  and Occam cases described above; their dyn-27 families are dominated by
  torus/B-spline/none, so a cone-only change cannot close them.
* **The 95-part upper bound was optimistic.**  The measured gain is 41,
  not 54: 33 of the 54 cone-only parts are exact, so 21 still fail (8
  `unfitted-faces`, 6 `edge`, 3 `rule2`, 3 `cone-apex`, 1
  `shell-non-manifold`).  The other 8 exact parts are from the
  mixed-family stratum, where the non-cone families turned out not to
  block the final closed solid.  The 95 figure also includes the 41-part
  plane/cylinder baseline.

## Next family

The dyn-27 greedy curve puts **torus** next after cone: with cone
supported it adds 44 parts (`newly_unlocked` 44, cumulative gain 98,
optimistic upper bound 507;
`unfitted-faces-greedy-curve.csv` on the dyn-27 branch).  The family's own marginal over the 409 baseline
is 16 parts, but its overlap with the cone population is what makes it
the next largest measured step.  `quadric_intersections` already has the
coaxial cone/torus and sphere/torus meridian branches, so a production
torus pass can reuse the same corner/edge machinery.  Revolution/B-spline
(+15/+8 own marginal) and sphere (+7) remain later steps; the B-spline
class is the largest area share and the natural long pole.

## Reproduce the numbers

```bash
.venv/bin/python scripts/triage/check_cone_csvs.py --selftest
.venv/bin/python scripts/triage/check_cone_csvs.py --summary
.venv/bin/python -m pytest -q tests/test_cone_fit.py tests/test_exact_solid_cone.py tests/test_cone_csvs.py
```

`--summary` prints 265 cone parts (54 cone-only), 0 → 41 exact (33
cone-only), 212 parts / 2,224 fitted cone faces and the class table above
from the committed CSV cells only.
