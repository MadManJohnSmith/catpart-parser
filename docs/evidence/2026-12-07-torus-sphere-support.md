# TORUS and SPHERE support: fit, emission and the measured dev gain (cp-08b, 2026-12-07)

The dyn-27 taxonomy ranked torus and sphere as the next analytic families
after cone: 2,208 rejected torus faces (179 dev parts) and 2,112 sphere
faces (131 parts), with 57 and 48 parts "unlocked alone" and marginal
gains of 16 and 7 over the 409-part wave-4 baseline
([`2026-12-07-unfitted-faces-taxonomy.md`](2026-12-07-unfitted-faces-taxonomy.md),
[`unfitted-faces-families.csv`](data/unfitted-faces-families.csv)).
This ticket adds the missing half of both pipelines: the cp-05 sphere and
torus fitters run in the production `refine_face_groups` path after
plane/cylinder/cone, and `exact_solid.py` emits `SPHERICAL_SURFACE` /
`TOROIDAL_SURFACE` faces with their analytic and projected edges.  The
pre-registered OCCT metric (`exact_step_validate.py` rules 1-3) is
untouched.

## Split and population hygiene

Only the `dev` split was opened.  Held-out v1 was not read; held-out v2
was never touched.  The population is the dyn-27 per-part rows whose
`families` field contains `torus` or `sphere` and whose wave-4 status was
not `exact_ok`: **256 parts** (179 torus-touching, 131 sphere-touching,
54 both).  Every one was `emitter_refused` in the wave-4 dev run
([`exact-step-wave4-dev-parts.csv`](data/exact-step-wave4-dev-parts.csv)),
so the wave-4 before count is 0 exact of 256.  The comparison point for
this ticket is the cp-08a base: joining
[`cone-before-after.csv`](data/cone-before-after.csv) gives 6 parts that
cp-08a had already made exact (the remaining 87 torus/sphere parts have
no cone family and were untouched by cp-08a).

The population is not dominated by the two new families alone: 131 rows
also carry a dyn-27 `none` face and 111 a `bspline` face, so the
surface-unlocked upper bound over families
`{plane, cylinder, cone, sphere, torus}` is **94 parts**, not 256
(arithmetic over [`torus-sphere-before-after.csv`](data/torus-sphere-before-after.csv)).

Raw run artifacts (JSONL, logs, subset manifests, the CSV builder and the
diagnostics) stay outside git under
`~/.local/state/catpart-parser/coding-plan/runs/cp-08b/`.

## What changed

### Fit (`src/catpart/brep/surface_fit.py`)

* **Production integration after the split pass.**  After the cp-04
  plane/cylinder passes, the record-sub-split pass and the cp-08a cone
  attempt, a still-unfitted group walks sphere then ring torus.  A group
  that fits a plane, cylinder or cone is never re-examined as a more
  complex entity, so every currently-classified face is unchanged.
* **Sphere.**  Algebraic centered Kasa seed plus a four-parameter LM on
  `||p - c|| - R`; the existing two-axis angular-spread gate and the
  radius factor remain.  The Occam gate now uses a `1e-9 mm` RMS floor:
  every vertex of a cylinder band also lies exactly on a sphere through
  both rims, and the old `0.0 >= 0.5 * 1e-16` comparison let the sphere
  win by floating-point noise.  With the floor the simpler fit wins.
* **Torus.**  Axis seeds from neighbour axes/crosses, point covariance,
  normal covariance and the Plücker normal-line sweep; the shortlist is
  ranked by a new offset-independent axial score (the residual of
  `h` regressed on `n_h`, which removes the unknown minor radius and
  does not depend on the patch centroid being near the axis) with the
  centroid-biased 2D Kasa score as a tiebreaker.  Seven-parameter LM on
  `sqrt((rho - R)^2 + (h - h0)^2) - r`.
* **Degenerate gates.**  Only a ring torus is claimed:
  `major > minor * (1 + 1e-3)`.  Horn (`major == minor`) and spindle
  (`major < minor`) tori are refused by the fitter and labelled
  `torus-spindle-degenerate` by the emitter.  The scale-aware
  `major <= 50 * diagonal` upper bound is the cylinder (`R -> infinity`)
  gate, and the sphere (`R -> 0`) case is the same non-ring gate.

### Emission (`src/catpart/brep/exact_solid.py`)

* `SPHERICAL_SURFACE` (`center`, positive `radius`) and
  `TOROIDAL_SURFACE` (`origin`, `axis`, `major_radius`, `minor_radius`)
  are in `_SUPPORTED_ENTITIES`, validated by `_sphere_equation` /
  `_torus_equation`, and emitted from a deterministic
  `AXIS2_PLACEMENT_3D` (the sphere uses `+Z`; the torus uses its fitted
  axis).  `same_sense` is the area-weighted dot of the mesh normals with
  the analytic gradient, exactly as for the cone.
* **Periodic u/v loops.**  A sphere/torus face is classified in its
  unwrapped `(u, v)` frame.  A face closed in `u` (sphere band, torus
  cut by a plane) or in `v` (torus elbow between tube circles) has no
  outer loop: every wire is a `FACE_BOUND`, the same convention as the
  cylinder 360-degree band.  A patch open in both parameters keeps the
  positive-area outer loop.  Ambiguous loop roles refuse
  `loop-role-undecided`.
* **Seam refusals.**  A full sphere or torus face has no boundary wire
  at all.  The writer cannot synthesize a closing meridian/u-v seam, so
  it refuses with the named `sphere-pole-degenerate` /
  `torus-seam-degenerate` classes instead of emitting an invalid face.
  A two-face hemisphere split and a torus half closed by planar caps are
  emitted and kernel-validated.
* **Edges.**  Sphere/plane and torus/plane intersections reuse the
  dyn-10 `intersect_analytic_pair` branches (`CIRCLE`, and `ELLIPSE`
  where applicable) and verify every chain vertex; coaxial
  torus/cylinder, torus/cone and torus/sphere pairs reuse the meridian
  branches (`CIRCLE`).  A generic plane/torus quartic (Villarceau-class
  included) is never approximated by a circle: it falls through to the
  fit-aware projected cubic `B_SPLINE_CURVE_WITH_KNOTS` within
  `SPLINE_SURFACE_TOLERANCE_MM`.  The branch chooser now scores a
  candidate against every chain sample instead of the chain centroid,
  which is what selects the outer vs inner concentric torus circle.
* **Chord-volume bound.**  Sphere triangles contribute the cap sagitta
  from the triangle circumradius; torus triangles use the tightest
  normal/geodesic curvature (`max(1/minor, 1/(major-minor))`) and are
  capped by the tube diameter.  The declared bound is doubled and the
  rule-1/2/3 thresholds are unchanged.

### Adapter (`scripts/triage/exact_step_emitter.py`)

The support probe reads the updated `_SUPPORTED_ENTITIES`, so sphere and
torus surfaces no longer refuse as `unsupported-surface`.  The selftest
now uses `B_SPLINE_SURFACE_WITH_KNOTS` (an allowed contract entity with
no production emitter yet) as its still-unsupported case, and checks
that the probe reports `SPHERICAL_SURFACE` and `TOROIDAL_SURFACE`.

## Artifacts

* [`torus-sphere-before-after.csv`](data/torus-sphere-before-after.csv):
  one row per part (256), with the dyn-27 `families`/face counts, the
  cp-08a baseline status/cause, the post-change outcome and the failure
  class.
* [`torus-sphere-failure-classes.csv`](data/torus-sphere-failure-classes.csv):
  the post-change failure classes over those 256 rows.
* [`torus-sphere-regression-sample.csv`](data/torus-sphere-regression-sample.csv):
  the 80 previously-exact regression parts (26 `planar_only_exact`, 26
  `planar_cyl_exact`, 28 `cone_exact`).
* `scripts/triage/check_torus_sphere_csvs.py` (`--selftest`,
  `--summary`) checks headers, arithmetic, rule-flag/status consistency,
  class aggregates and the regression sample; `tests/test_torus_sphere_csvs.py`
  runs it in CI and `scripts/check.sh` invokes it after the edge/rule-2
  CSV step.
* New corpus-free tests: `tests/test_torus_sphere_fit.py` (full sphere,
  hemisphere, shifted center, noise, ring torus, 60-degree fillet,
  near-cylinder/near-plane rejection, horn/spindle refusal, refine
  ladder) and `tests/test_exact_solid_torus_sphere.py` (hemisphere
  sphere, cap+disk, ring-torus half with caps, full-sphere/full-torus
  seam refusals, spindle refusal, plane-sphere and plane-torus circles,
  coaxial torus-cylinder, oblique torus-plane B-spline fallback, real
  OCCT rules 1-3).

## Method

Both runs used the untouched production adapter
`exact_step_emitter:emit_exact_step` through
`scripts/triage/exact_step_corpus_run.py`:

```bash
RUN=~/.local/state/catpart-parser/coding-plan/runs/cp-08b
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  CARGO_BUILD_JOBS=2 PYTHONPATH=scripts/triage \
    .venv/bin/python scripts/triage/exact_step_corpus_run.py \
      --manifest '"$RUN"'/torus-sphere-subset-manifest.csv --split dev \
      --emitter exact_step_emitter:emit_exact_step \
      --batch-size 25 --part-timeout-s 300 --resume \
      --out-jsonl '"$RUN"'/torus-sphere-run.jsonl \
      --taxonomy-csv '"$RUN"'/torus-sphere-taxonomy.csv \
      --summary-json '"$RUN"'/torus-sphere-summary.json
'
```

The 80-part regression sample used the same command with
`regression-manifest.csv` / `regression-run.jsonl`.  The committed CSVs
are a deterministic join of those JSONLs with the dyn-27, wave-4 and
cp-08a CSVs (`tools` and manifests under the raw run directory, not
committed).

## Results

**Torus/sphere subset: 6 -> 16 exact-valid of 256** (numbers from
[`torus-sphere-before-after.csv`](data/torus-sphere-before-after.csv) and
`check_torus_sphere_csvs.py --summary`).  The wave-4 before count is 0;
the cp-08a base count is 6.

**Regression sample: 80 of 80 exact-valid before and after, 0
regressions** ([`torus-sphere-regression-sample.csv`](data/torus-sphere-regression-sample.csv);
26 planar-only + 26 planar+cylinder + 28 cone-exact).

Failure classes over the 256 rows
([`torus-sphere-failure-classes.csv`](data/torus-sphere-failure-classes.csv)):

| class | parts | torus parts | sphere parts | meaning |
|---|---:|---:|---:|---|
| `unfitted-faces` | 201 | 160 | 91 | at least one face group still has no supported analytic surface |
| `edge-spline-exceeded` | 30 | 10 | 23 | projected B-spline did not converge |
| `exact_ok` | 16 | 4 | 12 | adapter emitted; rules 1/2/3 clean |
| `corner-refit-shift-exceeded` | 3 | 3 | 0 | corner refit moved a decoded corner past 2e-3 mm |
| `sphere-pole-degenerate` | 2 | 0 | 2 | full sphere face with no seam wire |
| `face-degenerate-triangle` | 1 | 1 | 1 | face normals cancel against the analytic normal |
| `rule2` | 1 | 0 | 1 | OCCT BRepCheck rejected the solid |
| `shell-non-manifold` | 1 | 1 | 0 | decoded triangle component is not a two-manifold shell |
| `corner-refit-residual-exceeded` | 1 | 0 | 1 | corner refit could not reach the fit envelope |

## Honest negatives

* **The surface-unlocked upper bound is 94, not 256.**  131 of the 256 rows also carry a dyn-27 `none` face, 111 a `bspline` face and 66 a `revolution` face; those families are outside this ticket, so the measured gain is bounded by the 94-part analytic subset.
* **Measured gain: 10 new exact parts of 256** (6 -> 16).  The dyn-27 family marginals (torus 16, sphere 7) are per-family, not additive; the 94-part analytic subset is the honest upper bound and the difference to the measured count is the usual Occam/edge/rule-2 attrition.
* **Cone/cylinder preemption.**  The production ladder claims a fitting plane, cylinder or cone before sphere/torus.  On coarse tessellations a torus tube arc can be vertex-exact as a cone inside 1e-3 mm, and the record-sub-split pass can split a coarse torus before the torus attempt; the fit is vertex-exact, not a proof of the true CAD surface.
* **Full closed surfaces are refused by name.**  A face group that covers a whole sphere or torus has no boundary wire; the writer cannot synthesize a seam, so it refuses `sphere-pole-degenerate` / `torus-seam-degenerate` (see the class table).  Hemisphere/torus-half fixtures are emitted and kernel-validated.
* **Generic intersections.**  Plane/sphere, plane/torus and coaxial quadric pairs are analytic circles/ellipses; Villarceau-class and other quartic cuts use the fit-aware projected B-spline and can still fail `edge-spline-exceeded` (see the class table).  `SPLINE_SURFACE_TOLERANCE_MM` and the rule-1/2/3 thresholds were not relaxed.
* **No held-out run.**  Only `dev` was opened; the numbers are not a full-`dev` rerun, just the 256-part torus/sphere population and the 80-part regression sample.

## Next family

The dyn-27 greedy curve puts the B-spline capability (`revolution` + `bspline`) next: it newly unlocks 62 parts and takes the optimistic upper bound to 569 of 1,381 ([`unfitted-faces-greedy-curve.csv`](data/unfitted-faces-greedy-curve.csv); step 3).  111 of this ticket's 256 parts still carry a `bspline` face and 66 a `revolution` face, so the decoded/fitted B-spline emitter is the largest remaining step.  The dyn-27 `none` class is 97.5572% of the rejected area and needs face splitting or a coarser criterion, not another analytic family ([`unfitted-faces-families.csv`](data/unfitted-faces-families.csv)).

## Reproduce the numbers

```bash
.venv/bin/python scripts/triage/check_torus_sphere_csvs.py --selftest
.venv/bin/python scripts/triage/check_torus_sphere_csvs.py --summary
.venv/bin/python -m pytest -q \
  tests/test_torus_sphere_fit.py tests/test_exact_solid_torus_sphere.py \
  tests/test_torus_sphere_csvs.py
```
