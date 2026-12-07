# Intrinsic UV free-form / variable-blend B-spline prototype (dyn-53, 2026-12-07)

Follow-up to the dyn-31 none-face diagnosis
([2026-12-07](2026-12-07-none-faces-diagnosis.md)).  dyn-31 left 194
`dev` parts carrying `c_fillet_blend` (52.25% of the `none` area),
`d_freeform` or `unexplained` face groups; its own ranked recommendation
was a parameter-space B-spline, not another analytic family.  This
prototype adds that fitter as a brand-new module
(`src/catpart/brep/freeform_fit.py`) **without touching the production
ladder** (`surface_fit.py`, `exact_solid.py`) or any held-out manifest.

## What the prototype does

The cp-08c generic patch is a graph over one PCA plane, so it refuses
every face whose projection folds.  The prototype fits the same
`B_SPLINE_SURFACE_WITH_KNOTS` closed contract as a **3D parametric
surface over an intrinsic UV chart**:

* **spine-cylindrical** — a per-slice cross-section centre spine (a Kasa
  circle centre when the slice is a blend arc, else the bin centroid)
  gives an arc-length-normalised `u` and a largest-gap-unwrapped azimuth
  `v`.  A circularity score ranks the generator-axis candidates; the
  rolling-ball fillet, variable-radius blend and channel fixtures are
  single-valued here even though they fold over every planar projection.
* **spherical-polar** — a Kasa sphere fit, a mean-direction pole search
  and an unwrapped `(theta, phi)` rectangle for dome/cup patches.
  Stereographic plane coordinates are the fallback for caps whose
  azimuth closes on itself.
* **harmonic-disk** — the Tutte/uniform-Laplacian fallback for a
  single-boundary loop patch: the boundary is pinned to a circle by arc
  length and the interior solves the discrete Laplace equation by SOR.
  Groups with zero or several boundary loops (closed tubes, multi-trimmed
  holes) are refused up front.
* **pca-normal** — the single-chart plane fallback, fitted as a 3D
  parametric patch, so a doubly curved saddle succeeds while a genuinely
  folded projection fails the residual gate.

The solver is a clamped bicubic tensor-product net (degree 3 on both
axes) with **rectangular** adaptive control counts.  Each axis is capped
by its distinct parameter-level count and the other axis refines
independently: a six-ring lathe tessellation cannot receive an
over-parameterised eight-row `u` net whose extra rows are unconstrained
and oscillate between rings.  A ridge toward an affine background plus a
normalised 2D Laplacian pins sparsely supported corner controls.

Every accepted patch must pass, fail closed:

* `max_err <= tol / 2` and `rms <= tol / 2` over **all unique vertices,
  all triangle centroids and all unique edge midpoints**;
* finite control points and knots, clamped `(4, ..., 4)` end
  multiplicities, and a closed-key `exact_types` / `StepEntityArena`
  schema check;
* one edge-connected triangle component, no non-manifold edge and no
  dihedral above 40 degrees;
* a non-degenerate, orientation-consistent surface Jacobian;
* a clean refusal (``None``) for few points, disconnected groups, sharp
  creases, folded projections, closed tubes and over-budget groups.

## Data committed with this note

* [`freeform-fit-parts.csv`](data/freeform-fit-parts.csv) — one row per
  analysed part, carrying the encoded per-class face/fitted counts,
  per-class fitted maxima and the part-level all-fitted/target-fitted
  flags;
* [`freeform-fit-summary.csv`](data/freeform-fit-summary.csv) — one row
  per target class plus `all`, exactly recomputable from the per-part
  rows;
* [`scripts/triage/eval_freeform_fit.py`](../../scripts/triage/eval_freeform_fit.py)
  (`--selftest`, run, `--build`) generates the runtime JSONL and the
  CSVs;
* [`scripts/triage/check_freeform_fit_csvs.py`](../../scripts/triage/check_freeform_fit_csvs.py)
  (`--selftest`, `--summary`) is the hygiene/arithmetic check and
  [`tests/test_freeform_fit_csvs.py`](../../tests/test_freeform_fit_csvs.py)
  runs it in CI.

The unit evidence is
[`tests/test_freeform_fit.py`](../../tests/test_freeform_fit.py): a
220-degree variable-radius blend (where cp-08c's graph returns `None` and
the prototype fits at `3.3e-4 mm`, inside `tol / 2`), a doubly curved
saddle and a 120-degree spherical lune (both normal spreads above 110
degrees), and fail-closed L-bracket / disconnected / noisy / closed-tube
negatives.  The schema test feeds the fitted patch through
`validate_surface_params`,
`StepEntityArena.b_spline_surface_with_knots` and `surface_nearest`.

## Scope and split hygiene

Only the `dev` split was opened.  The population is the 194 rows of the
committed dyn-31 per-part CSV whose `classes` intersects
`c_fillet_blend`, `d_freeform` or `unexplained`.  The evaluation samples
**18** of them deterministically (seed 530053) after skipping parts with
more than 80 `none` groups; the cap keeps one 1,092-group part from
dominating the runtime.  The sample carries 209 `none` groups:

| group class | faces | parts |
|---|---:|---:|
| `c_fillet_blend` | 22 | 5 |
| `d_freeform` | 24 | 6 |
| `unexplained` | 83 | 18 |
| `b_sliver` | 78 | 7 |
| `f_fit_failure` | 2 | 1 |

The per-face labels come from the existing dyn-31 runtime JSONL
(`~/.local/state/catpart-parser/coding-plan/runs/dyn-31/`), not from a
fresh classifier.  Held-out v1 was not opened; held-out v2 was never
touched (the script refuses its path markers structurally).  All 18
sampled parts ended `analyzed`; there were no timeouts.

## Method

Per selected part: decode → `refine_face_groups` → for every dyn-31
`none` face still present, run `analyze_freeform_group` with an 8 s
per-group budget.  A group is reported as fitted only when the surface
passes every gate above; otherwise the refusal label and the best
residual observed are recorded.  Face rows and the part row are flushed
to the runtime JSONL; the committed CSVs are built deterministically from
that JSONL.

The run is serialised on the shared machine:

```bash
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  export CARGO_BUILD_JOBS=2
  .venv/bin/python scripts/triage/eval_freeform_fit.py \
    --sample 18 --max-none-faces 80 \
    --part-timeout-s 180 --group-timeout-s 8 --resume \
    --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-53/freeform-fit-v2.jsonl
'
.venv/bin/python scripts/triage/eval_freeform_fit.py \
  --build --parts-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-53/freeform-fit-v2.jsonl
```

Runtime: 243 s for the 18 parts; 59.6 s of that is inside the freeform
fitter (median group 0.03 ms because most refusals are immediate
few-points/topology exits; p95 1.66 s, max 5.43 s) and the rest is corpus
decode + production `refine_face_groups` (median 11.2 s, max 25.7 s per
part).  No group hit the 8 s budget.

## Results

**Zero of the 209 groups, and zero of the 129 target-class groups, met
the fail-closed vertex-and-derived `tol / 2` gate.**  Every part therefore
still has all of its remaining unfitted groups unfitted.

| class | faces | fitted | rate | parts | parts all fitted | best max (mm) | median max (mm) | max max (mm) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `c_fillet_blend` | 22 | 0 | 0% | 5 | 0 | 0.0160 | 0.0936 | 1.540 |
| `d_freeform` | 24 | 0 | 0% | 6 | 0 | 0.0327 | 0.2363 | 1.511 |
| `unexplained` | 83 | 0 | 0% | 18 | 0 | 0.000120 | 0.0947 | 3.009 |
| `all` target classes | 129 | 0 | 0% | 18 | 0 | 0.000120 | 0.1000 | 3.009 |

(From [`freeform-fit-summary.csv`](data/freeform-fit-summary.csv) and
the per-part best-residual distributions in the runtime JSONL;
`check_freeform_fit_csvs.py --summary` prints the same table.)

Refusals: **101 residual**, **108 few-points**, **0 over-budget**, and
**0 timeouts**.  The few-points split is 75 `b_sliver`, 31
`unexplained` and 2 `f_fit_failure` faces; c/d faces all reached a chart
and failed the residual gate.  No group in this sample was refused for a
sharp crease, non-manifold edge or disconnected component; those gates
are pinned by the synthetic negatives.

## Honest negatives and limits

* **The fail-closed derived gate caught false positives.**  Twelve
  `unexplained` faces (three parts, four faces each) reached a
  vertex-only maximum of 1.2e-4–2.3e-4 mm with a 10x10 pca-normal net.
  All twelve failed the triangle-centroid/midpoint gate: the measured
  example at `94c6d66e/47/3` has a derived maximum of **0.164 mm** at
  10x10 (its 4x4 derived maximum is already 0.030 mm).  The surface
  oscillates between vertices near a fold; accepting the vertex-only
  number would claim a sheet that misses the mesh.
* **The charts do not capture the real c/d groups.**  The best
  `c_fillet_blend` vertex residual is 0.016 mm and the best
  `d_freeform` is 0.033 mm, 32x and 65x above the 5e-4 gate.  The
  failures are residual, not crashes: the intrinsic spine, spherical,
  stereographic, harmonic-disk and PCA-normal charts were all probed and
  the best was still far away.  These groups are likely smooth
  *multi-face* merges (the dyn-31 `a_over_merged` detector only finds
  sharp/RANSAC splits, not tangential seams), or need a
  curvature-aligned/ruling chart rather than one of the five families.
* **No extreme aspect ratio in this sample.**  All 209 groups have a
  bounding-box thinness above 0.1; the `b_sliver`/few-points negatives are
  small-area meshes, not long thin ribbons.  A thin-ribbon population
  would need its own check.
* **Multi-trimmed boundary holes** are not separately classified by the
  prototype: a group with several boundary loops is refused by the
  harmonic chart (`no-chart`/`residual`) or can still fit the other
  charts if the extra trims are outside the chart's single-valued region.
  This sample produced no such refusal label because the other charts
  were tried first.
* **The evaluation is a deterministic sample, not the full population.**
  18 of 194 parts and 209 of 8,305 faces were opened.  The sample covers
  every target class (5/6/18 parts) but not every geometric family; a
  full run would need the same 8 s budget and the shared corpus lock.
* **The prototype is not wired into production.**  `surface_fit.py` and
  `exact_solid.py` are unchanged; the fitter is a measurement module with
  its own tests and CSV family.  The production ladder would need a
  split/merge stage and a ruling/curvature chart before these groups can
  be claimed.

## Reproduction

```bash
.venv/bin/python -m pytest -q tests/test_freeform_fit.py tests/test_freeform_fit_csvs.py
.venv/bin/python scripts/triage/eval_freeform_fit.py --selftest
.venv/bin/python scripts/triage/check_freeform_fit_csvs.py --selftest
.venv/bin/python scripts/triage/check_freeform_fit_csvs.py --summary
flock /tmp/catpart-check-sh.lock bash -lc 'env CARGO_BUILD_JOBS=2 RUSTC_WRAPPER= bash scripts/check.sh'
```
