# dyn-128: `edge-spline-exceeded` cohort census (2026-12-11)

Per-edge diagnosis of the 134-part `emitter_refused,edge-spline-exceeded`
cohort left by the dyn-125 full-`dev` run
([dyn-125 note](2026-12-09-dyn-125-current-rule1-dev.md), baseline
530/1381 exact). This is **phase 1**: evidence and a closed fix design
only. No file under `src/catpart/brep/` changed, no tolerance changed and
no new `exact_ok` is claimed.

## Method

* Cohort: the 134 parts whose `status,primary_cause` is
  `emitter_refused,edge-spline-exceeded` in the committed
  [`dyn-125-dev-parts.csv`](data/dyn-125-dev-parts.csv) /
  [`dyn-125-dev-taxonomy.csv`](data/dyn-125-dev-taxonomy.csv), resolved
  through `manifests/corpus-manifest.csv` (134 = the taxonomy count, the
  script refuses on mismatch). Inputs are the corpus payloads at
  `/home/alan/dev/catpart-corpus`; no STEP, OCCT file or payload is
  committed.
* Emitter: `exact_step_emitter:emit_exact_step` with
  `merge_cosurface=True, tol_mm=1e-3, shell_closure=True, planar_caps=False,
  absorb_slivers=False` -- the same decoded pipeline the runner uses.
  No OCCT is imported: this is the pure-Python exact-solid path.
* Instrumentation: the census wraps module-level helpers of
  `catpart.brep.exact_solid` at runtime (`_build_edge_curve`,
  `_interpolating_curve_impl`, `_interpolate_spline`, `_evaluate_spline`,
  `_project_to_intersection`, `_spline_surface_tolerance`,
  `_relaxed_spline_tolerance`, `_analytic_cone_edge`,
  `_periodic_analytic_edge`, `_conic_intersection`). It never edits the
  module. A failing edge is logged and replaced by a throw-away `LINE` so
  the remaining edges of the same part are still censused; the first
  logged failure is the edge the faithful renderer aborts on.
* Every raise site below was verified against `main` at **01b8c6c**:
  `_project_to_intersection:1104`, `_interpolate_spline:1248`,
  `_interpolating_curve_impl:1424` and `:1454`.
* Determinism: no timings, no RSS, fixed float formatting (`repr`), rows
  sorted by part SHA / edge index.

Data committed with this note:

* [`dyn-128-edge-spline-parts.csv`](data/dyn-128-edge-spline-parts.csv) --
  one row per cohort part: status, faithful vs swallowed refusal, edge
  counts by outcome, first failing edge/pair/class, control-point and
  projection maxima, sought-tolerance range, and the pre-edge failure
  record when the part refused before any edge record existed.
* [`dyn-128-edge-spline-edges.csv`](data/dyn-128-edge-spline-edges.csv) --
  one row per failing edge: the S1/S2 entities and their fit envelopes
  (`max_mm`, `rms_mm`), chain length, closed flag, analytic branch tried,
  number of spline attempts and their tolerances, control points,
  iterations, projection calls/failures, spline evaluations, final worst
  deviation, refusal detail/class and raise `file:line`.
* [`scripts/triage/dyn128_edge_spline_census.py`](../../scripts/triage/dyn128_edge_spline_census.py)
  (`--selftest`, `--summary`, `--check`, `--limit`, `--offset`, `--merge`);
  the CI-safe test is
  [`tests/test_dyn128_census_csvs.py`](../../tests/test_dyn128_census_csvs.py)
  and the checker is wired into `scripts/check.sh`.

## Reproduction

Full census (23m20s, foreground, 4 GiB address-space cap):

```sh
PYTHONPATH=src:scripts/triage python3 scripts/triage/dyn128_edge_spline_census.py \
  --out docs/evidence/data
```

Committed family hashes:

```
50eeafecc4550879acb990f7318fba1cb0b1f1d73e0c46ec6cb3582e99e1930e  dyn-128-edge-spline-parts.csv
2402e2bf8c6aef872b153fd53c9f78b70b1010ce0be2c5caada78c55830c29ca  dyn-128-edge-spline-edges.csv
```

An independent chunked run of the same cohort (six `--offset/--limit`
slices: 30+25+25+25+25+4 parts) was merged with

```sh
PYTHONPATH=src:scripts/triage python3 scripts/triage/dyn128_edge_spline_census.py \
  --merge /tmp/dyn128-c0 /tmp/dyn128-c1 /tmp/dyn128-c2 \
          /tmp/dyn128-c3 /tmp/dyn128-c4 /tmp/dyn128-c5 \
  --out /tmp/dyn128-merged
```

and is **byte-identical** to both committed CSVs (same sha256 above).
`--check` passes on the committed family.

## Cohort shape

| measure | value |
|---|---:|
| cohort parts | 134 |
| parts with at least one failing edge | 132 |
| parts refusing before the edge loop (pre-edge projection) | 2 |
| failing edges | 1,248 |
| failing edges per part: min / median / mean / max | 0 / 5 / 9.31 / 98 |
| parts with a single failing edge | 9 |
| parts whose failures span more than one class | 55 |
| control points on a failing edge: min / median / max | 0 / 57 / 390 (`_SPLINE_MAX_DATA_POINTS = 400`) |

All 134 faithful refusals are `edge-spline-exceeded`, matching the dyn-125
taxonomy. The `swallow_export_refusal` column is an artifact of the
census replacing the refused edge with a `LINE`: 132 parts then fail later
with `corner-refit-exceeded`, and the 2 pre-edge parts still report
`edge-spline-exceeded`.

## Sub-causes

Every failing edge is one of four classes; the raise site is exact.

| class | raise site | edges | share | parts touched | parts where it is the only class |
|---|---|---:|---:|---:|---:|
| `refinement-not-converged` | `_interpolating_curve_impl:1454` | 887 | 71.07% | 107 | 56 |
| `newton-stalled` | `_project_to_intersection:1104` | 307 | 24.60% | 73 | 19 |
| `interpolation-singular` | `_interpolate_spline:1248` | 39 | 3.13% | 8 | 1 |
| `spline-not-reached` | `_interpolating_curve_impl:1424` | 15 | 1.20% | 5 | 1 |

The dominant sub-cause is **`refinement-not-converged`**: the 10-pass
refinement loop is exhausted while the projected spline still misses the
`S1 cap S2` tolerance.

Top S1/S2 pairs per class (of the pair total in parentheses):

* `refinement-not-converged` (887): `CONICAL|CYLINDRICAL` 220,
  `CYLINDRICAL|PLANE` 124, `CYLINDRICAL|CYLINDRICAL` 111,
  `B_SPLINE_WITH_KNOTS|CYLINDRICAL` 100,
  `B_SPLINE_WITH_KNOTS|B_SPLINE_WITH_KNOTS` 69, `PLANE|TOROIDAL` 49.
* `newton-stalled` (307): `CYLINDRICAL|TOROIDAL` 46,
  `B_SPLINE_WITH_KNOTS|CYLINDRICAL` 42, `B_SPLINE_WITH_KNOTS|PLANE` 35,
  `PLANE|SURFACE_OF_REVOLUTION` 34,
  `B_SPLINE_WITH_KNOTS|B_SPLINE_WITH_KNOTS` 32, `PLANE|TOROIDAL` 23.
* `interpolation-singular` (39): `CONICAL|CONICAL` 30 (77%),
  `B_SPLINE_WITH_KNOTS|PLANE` 5, `B_SPLINE_WITH_KNOTS|B_SPLINE_WITH_KNOTS` 3,
  `CYLINDRICAL|PLANE` 1.
* `spline-not-reached` (15): `PLANE|SURFACE_OF_REVOLUTION` 9,
  `B_SPLINE_WITH_KNOTS|CYLINDRICAL` 3, `CONICAL|SURFACE_OF_REVOLUTION` 2,
  `B_SPLINE_WITH_KNOTS|TOROIDAL` 1.

Whole-cohort pair totals: `CONICAL|CYLINDRICAL` 230, `CYLINDRICAL|PLANE`
147, `B_SPLINE_WITH_KNOTS|CYLINDRICAL` 145, `CYLINDRICAL|CYLINDRICAL` 113,
`B_SPLINE_WITH_KNOTS|B_SPLINE_WITH_KNOTS` 104, `CYLINDRICAL|TOROIDAL` 79,
`PLANE|TOROIDAL` 72, `B_SPLINE_WITH_KNOTS|PLANE` 68,
`PLANE|SURFACE_OF_REVOLUTION` 64, `CONICAL|CONICAL` 60,
`SPHERICAL|SPHERICAL` 29, and 13 more pairs below 30.

## Curve attempted and tolerance sought vs reached

`_build_edge_curve` tries the analytic branches first
(`_analytic_cone_edge` for cone pairs, `_periodic_analytic_edge` for
sphere/torus pairs, `_conic_intersection` for plane/cylinder) and falls
through to the projected interpolating spline when they return `None` or
fail verification. Logged branch per failing edge: `none` 537,
`cone:none` 305, `periodic:none` 237, `conic:ELLIPSE` 84,
`conic:LINE` 63, `cone:none;periodic:none` 22. The `conic:*` rows are
plane/cylinder chains where the intersection kind was computed but the
candidate was rejected by verification -- they never reach a conic edge.

The spline budget is the fit-aware tight bound
`max(5e-5 mm, measured endpoint residual)` and, for pairs not excluded by
`_relaxed_spline_tolerance`, a `1e-3 mm` retry:

* 988 edges (79.2%) made **two** attempts and failed at the relaxed
  `1e-3 mm` bound -- the last allowed fidelity budget.
* 260 edges made **one** attempt and failed at the tight bound: 147
  `CYLINDRICAL|PLANE` and 113 `CYLINDRICAL|CYLINDRICAL`, exactly the pairs
  `_relaxed_spline_tolerance` refuses to relax. 235 of them are
  `refinement-not-converged`, 24 `newton-stalled`, 1 singular.
* Sought tolerance: `1e-3` on 988 edges, exactly `5e-5` on 227, and the
  measured endpoint floor (5.4e-5 to 5.1e-4) on the remaining 33.

Reached deviation (from the raise detail):

* `newton-stalled`: residual after 80 Newton iterations min 5.6e-5,
  median 1.15e-2 mm, max 3.14e9 mm, although the fitted surfaces' own
  `max_mm` envelopes are 1e-7 to 5e-4 mm. The step can leave the local
  patch entirely; the huge residuals are divergence, not a tight
  tolerance.
* `spline-not-reached`: worst 898 to 6808 mm with 313-364 control points. (Range corrected 2026-12-12 per dyn-164 recount audit.)
  The interpolated spline overshoots far from the surfaces; this is an
  interpolation-stability failure near the data-point cap, not a
  shortfall of the tolerance.
* 385 of 1,248 edges recorded at least one failed inner projection.

## Design for phase 2 (closed)

Constraint: **metric §1 stays intact**. The acceptance test in
`_interpolating_curve_impl` remains `worst <= tolerance`, with the same
`5e-5`/`1e-3` budgets and the same pair exclusions. Nothing below changes a
tolerance, a floor or a validator rule; the changes are search strategy,
parameterisation and numerical robustness.

**D1 -- projection robustness** (`_project_to_intersection:1104`;
`newton-stalled` 307 edges/73 parts, plus the 2 pre-edge parts):

1. Backtracking line search on `residual = max(|f_a|, |f_b|)`: halve the
   Newton step up to 8 times and accept only a strict residual decrease.
2. Trust radius from local scale: reject a step longer than the current
   chain segment length (or the fitted surfaces' `max_mm` envelope when
   that is larger), instead of the unbounded full step.
3. Continuation along the chain: seed each inner point from the previous
   projected point rather than the raw decoded point.
4. If the line search cannot decrease the residual, take a damped
   Gauss-Newton/Levenberg step before giving up.
5. Record the final residual in the raise detail for every failure class
   so the census can separate "close" from "diverged".

**D2 -- adaptive refinement** (`_interpolating_curve_impl:1454`;
`refinement-not-converged` 887 edges/107 parts):

1. Score each segment by deviation normalised by its chord length and
   insert only the worst `k` segments per pass
   (`k <= max(1, len(cleaned)//8)`) instead of every flagged segment.
2. Keep an error history; when the worst error fails to halve over two
   passes, stop inserting and refit by least squares (below) instead of
   spending the remaining passes.
3. Raise the pass budget from 10 to 20 **only** together with a monotone
   progress criterion; keep `_SPLINE_MAX_DATA_POINTS = 400` as a hard
   resource cap.
4. Replace the interpolating solve with an oversampled least-squares fit
   (more samples than control points, same cubic basis), which does not
   oscillate when chord parameters are nearly duplicated.
5. Insert knots at the parameter of maximum deviation (not only the
   mid-segment projection) and re-project each inserted knot.

**D2b -- `spline-not-reached`** (`:1424`; 15 edges/5 parts): covered by
D2's least-squares refit and bounded insertions. Additionally, detect
overshoot (sample deviation above a multiple of the chain length or the
part bounding-box diagonal) and restart with centripetal
parameterisation; when the data-point cap is the cause, classify it as a
distinct `data-point-cap` refusal instead of "cannot reach".

**D3 -- interpolation stability** (`_interpolate_spline:1248`;
`interpolation-singular` 39 edges/8 parts, 30 cone/cone):

1. Deduplicate points with a scale-aware epsilon (relative to chain
   length), and enforce a minimum gap between consecutive chord
   parameters.
2. Try centripetal parameterisation when chord parameters are ill
   conditioned.
3. If `_solve_banded` is still singular, refit with degree 2 or a
   regularised least-squares system before refusing.

**D4 -- analytic first for the tight-only pairs** (260 edges, 147
`CYLINDRICAL|PLANE` + 113 `CYLINDRICAL|CYLINDRICAL`): these never get the
relaxed retry by design. For plane/cylinder, improve the existing conic
verification/angular parameterisation (84 `ELLIPSE` and 63 `LINE`
candidates were rejected) rather than the spline. For cylinder/cylinder,
add the exact special cases (parallel axes, equal radii) before the
spline. This is analytic work, not a tolerance change.

**D5 -- pre-edge failures**: the same D1 fix applies to the endpoint
projection before the edge loop; the census now records them as a
first-class part cause (`pre_edge_failure`).

## How phase 2 will be measured

* **Cohort**: the same committed 134-part cohort, re-censused edge by
  edge. A class that disappears is a lead, not a gain.
* **Gains**: only parts whose emitted STEP becomes `exact_ok` under the
  OCCT validator (Rules 1+2+3) count. Census-level conversions are not
  claimed as exact gains.
* **Regression**: at least 150 of the 530 dyn-125 exact parts, sampled
  deterministically (first 150 by SHA, or a recorded seed), rerun through
  the exact-step runner; every one must remain `exact_ok` (zero losses).
* **Guard**: a diff check that no tolerance source changed
  (`SPLINE_SURFACE_TOLERANCE_MM`, `RELAXED_SPLINE_TOLERANCE_MM`,
  `_spline_surface_tolerance`, `_relaxed_spline_tolerance`, validator
  rules). Phase 2 fails if any of them moved.
* Held-out v1 is not opened and held-out v2 is never touched.

## Limits

* The census replaces refused edges with `LINE`, so it keeps walking a
  part after the first failure; per-edge causes are faithful, but the
  part-level export refusal after substitution is an artifact.
* Only the first pre-edge failure per part is recorded.
* The fitted-surface envelopes are the emitter's fit envelope, not an
  independent surface re-analysis.
* No STEP is retained; this census cannot be replayed through OCCT.
* Phase 1 measures no new `exact_ok`; the 530/1381 baseline is unchanged.

## Provenance of the census implementation

`scripts/triage/dyn128_edge_spline_census.py` and
`tests/test_dyn128_census_csvs.py` are based on the uncommitted residual
left by the earlier dyn-128 attempt
(`~/.local/state/catpart-parser/coding-plan/residuals/dyn128-phase1/`,
about 95% of the script reused). That material was treated as untrusted:
every entry point was re-checked against `main` 01b8c6c, the selftest was
rerun, and the full census was rerun in the foreground. The `pre_edge_failure`
column, `--offset` and `--merge` were added during this revalidation; the
default full-run code path was unchanged and its output was confirmed
byte-identical (above). None of the residual's background run was reused.
