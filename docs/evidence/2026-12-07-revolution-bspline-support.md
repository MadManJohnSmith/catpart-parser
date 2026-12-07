# Surface of revolution and generic B-spline STEP support (cp-08c, 2026-12-07)

Follow-up to the dyn-27 unfitted-face taxonomy
([2026-12-07](2026-12-07-unfitted-faces-taxonomy.md)) and the wave-5
full-`dev` exact run ([2026-12-07](2026-12-07-exact-step-wave5-dev-run.md)).
The wave-5 run left **396** `unfitted-faces` parts; dyn-27 ranks
`revolution` (56 parts alone, +15 marginal) and `bspline` (49 alone,
+8 marginal) as the two missing B-spline-class surface families beyond
the analytic quadrics. This ticket adds both to the production ladder and
the exact STEP writer.

Data committed with this note:

* [`revolution-bspline-before-after.csv`](data/revolution-bspline-before-after.csv)
  — one row per dev part in the measured population, with the wave-5
  before status and the post-change after status;
* [`revolution-bspline-failure-classes.csv`](data/revolution-bspline-failure-classes.csv)
  — after-failure classes aggregated per subset;
* [`revolution-bspline-regression-sample.csv`](data/revolution-bspline-regression-sample.csv)
  — the deterministic 80-part previously-exact sample;
* [`scripts/triage/build_revolution_bspline_csvs.py`](../../scripts/triage/build_revolution_bspline_csvs.py)
  (`--summary`) rebuilds the CSVs from the committed dyn-27/wave-5 CSVs
  and the runtime JSONL;
* [`scripts/triage/check_revolution_bspline_csvs.py`](../../scripts/triage/check_revolution_bspline_csvs.py)
  (`--selftest`, `--summary`) is the hygiene/arithmetic checker;
  [`tests/test_revolution_bspline_csvs.py`](../../tests/test_revolution_bspline_csvs.py)
  runs it in CI.

Every figure below is a cell or arithmetic over those committed CSVs;
`check_revolution_bspline_csvs.py --summary` prints the same numbers.

## Scope and split hygiene

Only the `dev` split was opened. The revolution population is the
116 dev parts whose dyn-27 `family_counts` contains `revolution=` and
whose wave-5 status is not `exact_ok`; the B-spline population is the
177 such parts for `bspline=`; their union is 222 (71 parts carry both).
The regression sample is 80 of the 502 wave-5 exact-valid dev parts,
stratified over planar, cylinder, cone and sphere/torus families
(24 / 24 / 23 / 9 in the committed CSV). Held-out v1 was not opened;
held-out v2 was never touched.

CATIA binaries and generated STEP files are not committed. The runtime
JSONL, taxonomy and summary stay under
`~/.local/state/catpart-parser/coding-plan/runs/cp-08c/`.

## Method

The production adapter (`exact_step_emitter:emit_exact_step`) remains
the only measurement path: decode → `refine_face_groups` → the exact
STEP writer → the pre-registered OCCT metric. Rules 1–3 in
`scripts/triage/exact_step_validate.py` are untouched; no tolerance was
relaxed.

The Occam ladder is extended **after** torus, so no existing
classification can change:

1. `SURFACE_OF_REVOLUTION` — the axis is seeded from the point/normal
   covariance eigenvectors and pairwise normal crosses, refined by a
   four-parameter Levenberg-Marquardt fit of the meridian profile. The
   profile is chosen in Occam order: exact line, exact circle, clamped
   cubic B-spline, then a piecewise-linear B-spline (sharp polyline
   profiles). A fitted surface is refused when the radius crosses the
   axis, when the profile is not a graph, or when a plane/cylinder/cone/
   sphere/torus already fits within tolerance.
2. `B_SPLINE_SURFACE_WITH_KNOTS` — a single-patch bicubic tensor-product
   graph over the PCA plane. Parameter coordinates are physical Greville
   abscissae, so the emitted patch is an exact graph over its frame; the
   control net grows 4×4 → 6×6 → 8×8 → 10×10 → 12×12 → 14×14 until the
   maximum perpendicular deviation reaches half the fit tolerance. A
   folded projection, a disconnected multi-patch group, or a net that
   hits the 14×14 cap is refused rather than approximated. Edges use the
   existing sampled-projection `B_SPLINE_CURVE_WITH_KNOTS` fallback.

Both families are emitted with the same canonical shared-edge topology,
corner refit and projected-spline rim machinery as the quadrics. The
revolution profile is emitted as `LINE`, `CIRCLE` or
`B_SPLINE_CURVE_WITH_KNOTS`; the axis placement is `AXIS1_PLACEMENT`
and the Part-21 parameter order is `(swept_curve, axis_position)`, as
CATIA writes it. A full 360° revolution face keeps the periodic
axisymmetric loop roles of a cylinder (every wire is a `FACE_BOUND`).

The runs were serialized on the shared machine:

```bash
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  export CARGO_BUILD_JOBS=2 PYTHONPATH=scripts/triage
  .venv/bin/python scripts/triage/exact_step_corpus_run.py \
    --split dev --manifest SELECTED.csv \
    --corpus-root /home/alan/dev/catpart-corpus \
    --batch-size 25 --part-timeout-s 300 --resume \
    --out-jsonl RUN/parts.jsonl \
    --emitter exact_step_emitter:emit_exact_step \
    --occ-python ~/.local/share/catpart-occ/bin/python
'
```

The selected manifests are deterministic filters of
`manifests/corpus-manifest.csv`; the selection is recomputed by the CSV
builder from the committed dyn-27 and wave-5 CSVs.

## Results

### Revolution stage

The revolution ladder was measured with the generic B-spline ladder
disabled, on the 116 dev parts dyn-27 tags `revolution` and wave 5 leaves
non-exact.  The subset is 45 parts whose dyn-27 families are
revolution-only plus 71 parts that also carry B-spline families.

| subset | parts | wave-5 exact before | exact after | regressions |
|---|---:|---:|---:|---:|
| revolution-touching | 116 | 0 | 2 | 0 |
| — revolution-only | 45 | 0 | 1 | 0 |
| — revolution+bspline | 71 | 0 | 1 | 0 |
| regression sample | 80 | 80 | 80 | 0 |

(From `revolution-bspline-before-after.csv` and
`revolution-bspline-regression-sample.csv`; the touching rows are the
two subset labels.  Every regression-sample row was exact in wave 5 and
stayed exact.)

The 80-part stratified regression sample is **80/80 exact** after the
change: planar 24, cylinder 24, cone 23, sphere/torus 9.  No previously
exact part became non-exact.

The remaining revolution-stage failure classes over the 116 rows are
(from `revolution-bspline-failure-classes.csv`):

| failure class | parts |
|---|---:|
| `unfitted-faces` | 103 |
| `edge-spline-exceeded` | 6 |
| `corner-refit-degenerate` | 3 |
| `BRepCheck_CheckFail` | 1 |
| `timeout` | 1 |
| exact (`(none)`) | 2 |

The gain is honest but small: the dyn-27 population is dominated by
parts that also carry `none`-class or multi-patch faces, so fitting the
revolution group alone does not close the solid.  Fourteen
`unsupported-surface` refusals from the first pass were traced to the
generic nearest-point search on a wiggly 20-pole meridian profile; the
graph evaluation fixed them and the twelve affected parts were re-run
(the raw JSONL keeps one row per part).  Six of those now reach the
projected-edge stage and one remains a rule-2 check failure; none became
exact.  The one timeout is a 300 s emitter cap, not a metric loss.

### B-spline stage and union

The generic B-spline ladder was then enabled and the union of the
revolution- and B-spline-touching populations was measured in one run,
followed by the same 80-part previously-exact sample:

| subset | parts | wave-5 exact before | exact after | regressions |
|---|---:|---:|---:|---:|
| revolution-touching | 116 | 0 | 2 | 0 |
| B-spline-touching | 177 | 0 | 2 | 0 |
| union | 222 | 0 | 3 | 0 |
| regression sample | 80 | 80 | 80 | 0 |

(From the final `revolution-bspline-before-after.csv` and
`revolution-bspline-regression-sample.csv`; a part counts in both
touching rows when dyn-27 lists both families.  The three union gains
are one revolution-only part, one part carrying both families and one
B-spline-only part.)

The union after-failure classes are:

| failure class | parts |
|---|---:|
| `unfitted-faces` | 189 |
| `edge-spline-exceeded` | 14 |
| `corner-refit-degenerate` | 12 |
| `rule3` | 1 |
| `shell-non-manifold` | 1 |
| `BRepCheck_CheckFail` | 1 |
| `timeout` | 1 |
| exact (`(none)`) | 3 |

The B-spline ladder is doing real work (189 remaining `unfitted-faces`
is below the 222-row population and the emitted surface mix includes
B-spline faces), but the corpus parts are dominated by additional
`none`-class, multi-patch or trimmed faces.  Fourteen parts now fail at
the projected-edge stage and twelve at the corner refit, which is the
next lever; one part misses rule 3 by `1.386e-3 mm` against the
`1e-3 mm` bound.  The 80-part regression sample stayed **80/80 exact**,
so the new ladder did not change any previously exact classification.

## Honest negatives

* The revolution profile is a single-valued graph over the axis height.
  A meridian that overhangs (two radii at one height) is refused; the
  dyn-27 quartic meridian classifier is more permissive in that
  direction.
* The B-spline fit is deliberately single-patch and graph-like. Trimmed
  faces with a folded projection or disconnected patches stay refused.
  The 14×14 control cap is a complexity bound, not a proof that every
  free-form face is reachable.
* The fit budget is half the acceptance tolerance; the emitted solid
  must still pass rules 2 and 3. A face that fits at 0.5×10⁻³ mm can
  still be refused by the corner refit or the projected edge spline.
* The revolution/B-spline fitters add runtime to parts with many
  unfitted groups. The measurement reports the runtime; no attempt was
  made to hide it.
* No held-out part was opened and no CATIA oracle comparison is claimed
  here.

## Reproduction

```bash
.venv/bin/python scripts/triage/check_revolution_bspline_csvs.py --selftest
.venv/bin/python scripts/triage/check_revolution_bspline_csvs.py --summary
.venv/bin/pytest -q tests/test_revolution_fit.py \
  tests/test_bspline_surface_fit.py \
  tests/test_exact_solid_revolution_bspline.py \
  tests/test_revolution_bspline_csvs.py
```
