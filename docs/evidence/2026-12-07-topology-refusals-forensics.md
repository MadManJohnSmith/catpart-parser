# Post-surface-fit topology refusals (dyn-52, 2026-12-07)

Follow-up to the wave-5 full-dev census
([`exact-step-wave5-dev-parts.csv`](data/exact-step-wave5-dev-parts.csv), 502/1,381
exact) and the cp-08c revolution/B-spline support note
([2026-12-07](2026-12-07-revolution-bspline-support.md)). This note covers the
**157 `dev` parts that still fail after a surface was fitted per face**:
edge-curve projection, corner refit, shell topology, degenerate
apex/pole/triangle, OCCT `BRepCheck` validity, and the rule-3 fidelity gate.
For each part it records the fresh refusal, the measured sub-mechanism, and
four in-process unblock experiments, then ranks the engineering fixes by the
part recovery each one can plausibly reach.

**Headline.** Of the 157 parts, only **3 convert exactly** with a tested knob
(raising the projected-spline bound from `5e-5` to `1e-3 mm`), **9 emit a STEP
that still fails the pre-registered metric**, and **145 are not unblocked at
all** by the tested knobs. The dominant edge class is G1-tangent surface pairs
whose projection is ill-conditioned (44 of 71 measured pairs are within
`1e-3 deg` of tangency), and the dominant corner class is an acceptance/shift
budget rather than a solver singularity. The largest *unproven* upper bounds
are OCCT wire/trim repair (up to 20 parts) and the revolution/B-spline corner
solver gap (12 parts).

Data committed with this note:

* [`topology-refusals-parts.csv`](data/topology-refusals-parts.csv) -- one row
  per selected part (157 rows): fresh status/refusal, sub-mechanism, surface
  mix, failing surface pair/triple, corner condition/angle/shift/limits,
  spline worst/tolerance, OCCT metric cells and deep-census counts, every
  experiment outcome, and the fix class.
* [`topology-refusals-summary.csv`](data/topology-refusals-summary.csv) -- the
  same rows aggregated by fix class and ranked by exact recoveries (13 rows).
* [`scripts/triage/diag_topology_refusals.py`](../../scripts/triage/diag_topology_refusals.py)
  (`--select-csv`, `--run`, `--build-csvs`, `--summary`, `--selftest`) selects,
  reproduces and diagnoses the parts, and carries the OCCT deep-census
  worker.
* [`scripts/triage/check_topology_refusals_csvs.py`](../../scripts/triage/check_topology_refusals_csvs.py)
  (`--selftest`, `--summary`) is the schema/vocabulary/arithmetic check;
  [`tests/test_topology_refusals_csvs.py`](../../tests/test_topology_refusals_csvs.py)
  runs it in CI.

Every figure below is a cell or arithmetic over cells of those two CSVs;
`check_topology_refusals_csvs.py --summary` prints the same aggregates.

## Scope and split hygiene

Only `dev` parts were opened. The population is the union of

* every wave-5 `dev` row whose `primary_cause` (or OCCT status) is one of
  `edge-spline-exceeded`, `corner-refit-*`, `shell-non-manifold`,
  `cone-apex-degenerate`, `sphere-pole-degenerate`,
  `face-degenerate-triangle`, `rule2`, `rule3`, `worker`, `BRepCheck_*`; and
* every `unfit_other` / `unfit_with_bspline_bytes` part in
  [`revolution-bspline-before-after.csv`](data/revolution-bspline-before-after.csv)
  whose cp-08c failure is one of the same post-surface labels (these were
  `unfitted-faces` before cp-08c and only now reach the topology stages).

No held-out manifest or `heldout-v2` path was read; the parts CSV keeps only
`corpus/...` relative paths, and the checker refuses any `heldout` path.

The run used an isolated venv (`uv venv -p 3.14 .venv && uv pip install
--python .venv/bin/python -e '.[test,lint]'`), the local corpus at
`/home/alan/dev/catpart-corpus`, and the dedicated OCCT interpreter
`~/.local/share/catpart-occ/bin/python`. It was serialized against the other
agents on the host:

```bash
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  ... diag_topology_refusals.py --run --shard $i --shards 4 ...'
```

Runtime artifacts (selection, per-shard JSONL, logs, STEP dumps) live under
`~/.local/state/catpart-parser/coding-plan/runs/dyn-52/` and are not committed.

**Reproducibility.** The 157-part run was executed twice end to end (the
second time with the surface-mix instrumentation fixed). The two runs agree on
`status`, `sub_mechanism` and `recovery_upper_bound` for all 157 parts. The
committed cells are the second run, with the 40 corner rows replaced by a third
focused run that added the generic-distance-solver experiment.

## Population

157 parts: 128 wave-5-only, 28 revolution/B-spline-only, and 1 present in both
tables.

| family (`ceiling_class`) | parts |
|---|---:|
| `unfit_other` | 54 |
| `planar_cyl` | 47 |
| `unfit_with_bspline_bytes` | 22 |
| `revolution` | 12 |
| `bspline` | 12 |
| `planar_only` | 5 |
| `revolution+bspline` | 4 |
| `no_closed_shell` | 1 |

Fresh status: **125 `emitter_refused`, 32 `validation_failed`**. The wave-5
cause of the same parts is `edge-spline-exceeded` 72, `corner-refit-shift-exceeded`
27, `corner-refit-degenerate` 12, `rule3` 12, `BRepCheck_CheckFail` 11,
`shell-non-manifold` 6, `cone-apex-degenerate` 4,
`BRepCheck_UnorientableShape` 4, `worker` 3, `sphere-pole-degenerate` 2,
`rule2` 2, `face-degenerate-triangle` 1, `corner-refit-residual-exceeded` 1.

Across the fitted surface groups of all 157 parts (`n_faces` is the number of
`(face_id, component)` surface groups returned by `refine_face_groups`, not the
number of BREP faces):

| surface | count |
|---|---:|
| `PLANE` | 25,443 |
| `CYLINDRICAL_SURFACE` | 7,433 |
| `CONICAL_SURFACE` | 553 |
| `SPHERICAL_SURFACE` | 198 |
| `TOROIDAL_SURFACE` | 121 |
| `SURFACE_OF_REVOLUTION` | 92 |
| `B_SPLINE_SURFACE_WITH_KNOTS` | 121 |
| other | 0 |
| **total** | **33,961** |

## Refusal taxonomy

| sub-mechanism | parts |
|---|---:|
| `edge-spline-nonconvergent` | 50 |
| `corner-refit-shift-exceeded` | 27 |
| `edge-newton-stall` | 14 |
| `corner-refit-degenerate` | 12 |
| `rule3-volume` | 12 |
| `occt-checkfail` | 11 |
| `shell-non-manifold` | 6 |
| `edge-spline-accuracy` | 5 |
| `cone-apex` | 4 |
| `occt-unorientable` | 4 |
| `edge-spline-singular` | 3 |
| `occt-worker` | 3 |
| `occt-rule2` | 2 |
| `sphere-pole` | 2 |
| `face-degenerate-triangle` | 1 |
| `corner-refit-residual-exceeded` | 1 |

Root causes, as written in the CSV: `spline-refinement` 50,
`corner-shift-budget` 16, `occt-kernel-invalid` 13, `rule3-volume` 12,
`pair-projection-stall` 10, `non-quadric-corner-solver` 9,
`geometry-accuracy` 9, `degenerate-surface-parameterization` 7,
`ill-conditioned-tangent-corner` 7, `non-manifold-edge-use` 6,
`wire-orientation` 4, `spline-cannot-reach-fit-envelope` 5,
`worker-resource` 3, `solver-budget` 3, `corner-acceptance-budget` 2,
`corner-residual-budget` 1.

## Edge-curve refusals (72 parts)

| failing surface pair | parts |
|---|---:|
| `CYLINDRICAL_SURFACE/PLANE` | 16 |
| `CONICAL_SURFACE/CYLINDRICAL_SURFACE` | 12 |
| `CYLINDRICAL_SURFACE/CYLINDRICAL_SURFACE` | 8 |
| `SPHERICAL_SURFACE/SPHERICAL_SURFACE` | 8 |
| `CYLINDRICAL_SURFACE/TOROIDAL_SURFACE` | 6 |
| `PLANE/SURFACE_OF_REVOLUTION` | 5 |
| `CONICAL_SURFACE/CONICAL_SURFACE` | 5 |
| `PLANE/TOROIDAL_SURFACE` | 3 |
| `CONICAL_SURFACE/PLANE` | 2 |
| `B_SPLINE_SURFACE_WITH_KNOTS/PLANE` | 2 |
| `CONICAL_SURFACE/SPHERICAL_SURFACE` | 2 |
| `B_SPLINE_SURFACE_WITH_KNOTS/CYLINDRICAL_SURFACE` | 1 |
| `CYLINDRICAL_SURFACE/SURFACE_OF_REVOLUTION` | 1 |
| `SURFACE_OF_REVOLUTION/SURFACE_OF_REVOLUTION` | 1 |

The first failing pair is G1 tangent in most parts: over the 71 rows with a
measured angle, 44 are below `1e-3 deg` and 48 below `1 deg` (median
`8.365239157e-06 deg`, minimum 0). The Jacobian condition of the pair is
correspondingly large (median `834.1346321`, maximum `999817.3788`).

The exact refusal details split into `projected B-spline refinement did not
converge` (50), Newton projection stalled (14), `projected B-spline cannot
reach 5e-05 mm` (5, worst deviations `963484000`, `963484000`, `963484000`,
`1024740`, `0.194933` mm), and `B-spline interpolation system is singular` (3).

The five accuracy outliers are the actionable signal:

| part (12 hex) | pair | worst (mm) | tolerance (mm) |
|---|---|---|---:|---:|
| `77645787e3e5` | `PLANE/SURFACE_OF_REVOLUTION` | 963484000 | 5e-05 |
| `91084cfa4cea` | `PLANE/SURFACE_OF_REVOLUTION` | 963484000 | 5e-05 |
| `c8de3cb0eb02` | `PLANE/SURFACE_OF_REVOLUTION` | 963484000 | 5e-05 |
| `482a129f7ee3` | `PLANE/SURFACE_OF_REVOLUTION` | 1024740 | 5e-05 |
| `8f1bb5e3b92a` | `SPHERICAL_SURFACE/SPHERICAL_SURFACE` | 0.194933 | 5e-05 |

A worst deviation of `9.63484e8 mm` on a millimetre-scale part is not a
plausible geometric error of the mesh: the revolution profile distance
(`catpart.brep.revolution.surface_signed_distance_gradient` evaluates the
meridian tangent line at the point's height) is returning an unbounded value
for these profiles. That is a surface-parameterization defect to fix before
more spline effort is spent on `SURFACE_OF_REVOLUTION`.

### Edge experiments

| experiment | exact | emits-invalid | refused |
|---|---:|---:|---:|
| `_SPLINE_MAX_DATA_POINTS` x4 | 0 | 0 | 72 |
| `SPLINE_SURFACE_TOLERANCE_MM` = `1e-3` | 3 | 2 | 67 |
| analytic per-edge intersection | 0 | 3 | 15 |

* Quadrupling the spline data-point cap changes nothing: the 50
  `nonconvergent` rows are capped by the fixed 10 refinement iterations, not
  by `_SPLINE_MAX_DATA_POINTS`.
* Loosening the spline bound to `1e-3 mm` recovers exactly 3 parts
  (`05c904aef159`, `b1aa1e3349d2`, `b739dc009787`) but produces 2
  metric-invalid solids, so the relaxation is only safe with per-part
  validation.
* When `quadric_intersections` *can* produce an analytic curve for the exact
  failing pair, forcing it still recovers 0 parts: 15 remain refused and 3
  emit invalid. The per-edge curve is not the only blocker of those parts.

## Corner-refit refusals (40 parts)

| root cause | parts |
|---|---:|
| `corner-shift-budget` | 16 |
| `non-quadric-corner-solver` | 9 |
| `ill-conditioned-tangent-corner` | 7 |
| `geometry-accuracy` (experiments emit invalid) | 5 |
| `corner-acceptance-budget` | 2 |
| `corner-residual-budget` | 1 |

Nine rows carry no surface triple: their fatal corner is accepted by the
all-plane exact 3x3 path, which does not pass through the instrumented
`_solve_corner` seam (the recorded condition is the worst over the corners that
did). The measured corner Jacobian condition is
median `23.80661514`, maximum `997166.6655`; 11 of 38 rows have a tangent angle
below `1e-3 deg` and 14 below `1 deg`. The candidate shift exceeds the
`2e-3 mm` budget in 18 of the 31 rows that reached a solvable corner
(median shift/limit `1.236174618`, maximum `7.40680896`).

The 12 `corner-refit-degenerate` rows are rank 0. Every one of them has a
`SURFACE_OF_REVOLUTION` or `B_SPLINE_SURFACE_WITH_KNOTS` incident surface.
That is not an accident of the data: the production corner solver is
`quadric_intersections.solve_corner_svd`, whose `_check_entity` accepts only
the five analytic quadrics and raises for those two entities, while
`exact_solid._signed_distance_gradient` *does* support them.

### Corner experiments

| experiment | exact | emits-invalid | refused |
|---|---:|---:|---:|
| full-rank solve (`CORNER_REFIT_RANK_TOL` = `1e-6`) | 0 | 0 | 40 |
| 50x shift/residual budget | 0 | 2 | 38 |
| generic distance solver fallback | 0 | 3 | 37 |

The generic fallback experiment is the measured answer to "is the entity gap
the only blocker?": it runs `exact_solid._signed_distance_gradient` inside the
same truncated-SVD Gauss-Newton and the same acceptance policy, and recovers
**0 of 12** rank-0 parts -- 9 still refuse and 3 (`98d6d925b497`,
`e46a65465124`, `d39500a72c0c`, all `PLANE/PLANE/SURFACE_OF_REVOLUTION`) emit a
solid the metric rejects. Loosening the shift budget does not help either: the
2 parts it emits are invalid. The corner failures are therefore mostly real
geometry/acceptance, not a single solver-line gap.

## OCCT validity and fidelity (32 parts)

| class | parts | statuses | bad wires | seam edges | bad shells | solids = 0 |
|---|---:|---|---:|---:|---:|---:|
| `occt-checkfail` | 11 | `BRepCheck_CheckFail` | 87 | 167 | 0 | 0 |
| `occt-unorientable` | 4 | `BRepCheck_UnorientableShape` | 82 | 0 | 4 | 0 |
| `occt-rule2` | 2 | (none) | 6 | 52 | 2 | 2 |
| `occt-worker` | 3 | (none) | 42 | 10 | 0 | 3 |
| `rule3-volume` | 12 | (none) | 4 | 86 | 0 | 0 |

"Bad wires" is the sum of faces whose wire fails `ShapeAnalysis_Wire`
(`CheckOrder`, `CheckSelfIntersection` or `CheckSmall`); the per-part list is
capped at 30, so the sums are lower bounds. "Seam edges" counts edges that
`BRep_Tool.IsClosed` reports on a face.

* **Unorientable family.** The 4 rows are the same shape family (134 planes +
  2 cylinders, 3 solids each): `rel_volume_err` = `0.0001228064903`,
  `0.000122856571`, `0.0001228065256`, `0.0001228068041` and
  `max_vertex_dist_mm` = `0.0008402476705`, `0.0007312883963`,
  `0.0007312883964`, `0.0007312448131`. Each has 20-21 bad wires and 1 bad
  shell with no seam edges: a shell/wire orientation defect, not a surface-fit
  one. One repair can recover all four.
* **`occt-rule2`.** Both parts have 3 free edges, 0 solids in the OCCT metric
  and a bad shell: the emitted "solid" is an open shell. Closing the 3-edge
  boundary with a planar cap is the concrete fix.
* **`occt-worker`.** All 3 have `n_solids` = 0 in the deep census and 12-18 bad
  wires: these are not merely slow parts, the shape is invalid before the
  worker gives up.
* **`occt-checkfail`.** 87 bad wires across 11 parts with 167 seam edges; the
  surface mix is cylinder-heavy. Two parts also carry large volume errors
  (`0.07566022184`, `0.1005425941`); the rest are at or below
  `0.007079323844`.
* **`rule3-volume`.** All 12 fail on volume, with `rel_volume_err` from
  `0.0009880743629` to `0.9708969983`:

| part (12 hex) | rel volume err | max vertex dist (mm) | solids | worst face |
|---|---:|---:|---:|---|
| `2ae2751fc4ed` | 0.9638078066 | 49.54467868 | 1 | - |
| `400b074226b8` | 0.9238622117 | 2.714492461 | 4 | - |
| `45ee97344137` | 0.4836595823 | 0.1009999514 | 2 | `face20:Plane@0.101mm` |
| `48fb5a24b5a7` | 0.9238583665 | 2.714498786 | 2 | - |
| `62aa3a4f2d11` | 0.5649510476 | 66.90078871 | 1 | - |
| `65329ee154d0` | 0.01449432112 | 4.165525113 | 1 | `face23:Cylinder@4.16553mm` |
| `677a7c22b889` | 0.00167365391 | 0.001386419042 | 1 | - |
| `8c61ae2c42ac` | 0.0009880743629 | 5.000000519 | 2 | - |
| `a2028ca99091` | 0.9238625966 | 2.714493501 | 3 | - |
| `c2245d3ad7e7` | 0.9708969983 | 67 | 1 | `face4:Plane@67mm` |
| `ceee84085a19` | 0.4937674086 | 55.74181717 | 1 | - |
| `da0802ee47c7` | 0.6065008597 | 63.82865234 | 2 | - |

  Ten parts have `rel_volume_err` above `0.48` and vertex distances of
  `0.101-67 mm`: the exact solid is not a small perturbation of the mesh, it is
  a different shape (missing/extra material, wrong branch, or an uncapped
  component). These are honest negatives for the gate, not near misses.
  `677a7c22b889` is the only row within `2x` of the distance bound
  (`0.001386419042 mm`) while its relative volume error is `0.00167365391`.

## Experiments and ranked fixes

`topology-refusals-summary.csv`, ranked by exact recoveries and then parts
(the `exact` / `invalid` columns are experiment outcomes, not claims):

| rank | fix class | parts | exact | invalid | recovered by |
|---:|---|---:|---:|---:|---|
| 1 | `spline-tolerance-fit-aware` | 3 | 3 | 0 | `spline_tolerance` |
| 2 | `edge-spline-deepening` | 65 | 0 | 0 | - |
| 3 | `corner-solver-deepening` | 35 | 0 | 0 | - |
| 4 | `fidelity-honest-negative` | 12 | 0 | 0 | - |
| 5 | `occt-checkfail` | 11 | 0 | 0 | - |
| 6 | `honest-negative` | 9 | 0 | 9 | - |
| 7 | `shell-topology-repair` | 6 | 0 | 0 | - |
| 8 | `cone-apex-special-case` | 4 | 0 | 0 | - |
| 9 | `occt-wire-orientation` | 4 | 0 | 0 | - |
| 10 | `worker-resource` | 3 | 0 | 0 | - |
| 11 | `occt-rule2` | 2 | 0 | 0 | - |
| 12 | `sphere-pole-special-case` | 2 | 0 | 0 | - |
| 13 | `degenerate-face-repair` | 1 | 0 | 0 | - |

Only rank 1 is a *measured* recovery. The other ranks are the honest state of
the attempts: the class is where the work has to happen, not a proven gain.

### Upper-bound map (overlapping, not additive)

| engineering fix | parts in scope | measured | evidence |
|---|---:|---|---|
| Fit-aware spline bound | 72 edge | **3 exact** | `experiment_spline_tolerance` |
| OCCT wire/shell repair | up to 20 (4 unorientable + 11 checkfail + 3 worker + 2 rule2) | 0 | deep census: 217 bad wires, 4 bad shells, 6 free edges |
| Revolution profile bounds | up to 8 (5 edge + 3 corner) | 0 | worst deviations `963484000`, `1024740` mm; rank-0 corners |
| Non-quadric corner fallback | 12 rank-0 corner | 0 (3 invalid) | `experiment_corner_generic` |
| Sphere/sphere analytic circle | 8 | 0 | all tangent (angle <= `1.64e-05 deg`) |
| Parallel/tangent cylinder line | 8 | 0 | 6 of 8 condition > `1e4` |
| Cone apex / sphere pole / degenerate triangle | 7 | 0 | special-case refusals |
| Non-manifold shell repair | 6 | 0 | `shell-non-manifold` |
| Corner shift budget | 16 | 0 (2 invalid) | `experiment_corner_shift` |
| Rule-3 fidelity | 12 | 0 | gross mesh/solid mismatch |

The `502 -> 620+` target needs +118 exact parts. The *measured* part of this
note contributes 3. The rows above are overlapping scopes, not additive gains:
realistically the largest credible clusters are OCCT wire repair (20) and
revolution/corner handling (8-12 each), and each must be re-measured after its
fix before being counted.

## Concrete fix specs

1. **Fit-aware spline bound (proven, 3 parts).** In
   `exact_solid._interpolating_curve` /
   `_spline_surface_tolerance`, the bound is `max(5e-5, endpoint residual)`.
   Cap it at the metric's own fidelity budget instead: accept a projected
   spline whose worst surface deviation is `<= min(1e-3, fit envelope)`, then
   let the cp-00 rule-3 check decide. The 3 recovered parts
   (`05c904aef159`, `b1aa1e3349d2`, `b739dc009787`) pass rules 1/2/3 at
   `1e-3`; the 2 that do not must stay refused.
2. **Revolution profile sanity (up to 8 parts).** A `PLANE/SURFACE_OF_REVOLUTION`
   chain reporting `963484000 mm` worst deviation means the profile or its
   parameterization is unbounded. Clamp the fitted profile to the part's
   bounding box (height/radius) and reject a fit whose control polygon leaves
   it; then re-run these 5 edge and 3 rank-0 corner parts.
3. **Corner solver entity fallback (12 rank-0 parts, measured 0).** The
   generic-distance experiment is already implemented in
   `diag_topology_refusals._generic_corner_solve`; it proves the entity gap
   alone is not enough. The next iteration should seed from the exact
   pair intersections (`quadric_intersections.intersect_analytic_pair`) and
   use the fit-aware residual limit, not just a different gradient.
4. **OCCT wire/shell repair (up to 20 parts).** Before writing the STEP, run a
   `ShapeFix_Wire`/`ShapeFix_Shell` pass over faces whose wires fail
   `ShapeAnalysis_Wire`, and close open shells with a planar cap when the free
   boundary is small (the 2 `rule2` parts have 3 free edges each). The 4
   unorientable rows are one family and should be used as the regression
   fixture.
5. **Sphere/sphere analytic circle (8 parts).** Extend the quadric dispatch in
   `quadric_intersections` to the general sphere-sphere case (the intersection
   is a circle on the plane through the two centres); these pairs are all
   tangent to machine precision, so the projected spline is the wrong tool.
6. **Parallel/tangent cylinder line (8 parts).** `_parallel_cylinder_lines`
   only accepts a chain when every vertex is on one exact line. Fit the line
   to the chain and accept it when all vertices stay inside both fitted
   envelopes (the same criterion rule 3 will grade), instead of requiring
   per-vertex zero distance.
7. **Apex/pole/triangle special cases (7 parts).** Split the cone/sphere face
   at the apex/pole (or add the missing seam edge), and repair the
   cancel-normal triangle. These are topology special cases with no solver
   involvement.
8. **Non-manifold shell repair (6 parts).** The decoded triangle component is
   not a two-manifold shell; repair the edge fan (or drop the duplicated
   triangle) before surface fitting.
9. **Rule-3 fidelity (12 parts).** Honest negatives: six parts differ by more
   than 48% volume. The next step is to diagnose the extraction (which
   component is missing or mis-oriented), not to loosen the gate.

## Honest negatives

* The 50 `edge-spline-nonconvergent` parts are not data-point-starved
  (0/72 recover with 4x the cap) and are tangent-dominated; a mere knot-count
  increase is not the fix.
* The 38 corner-shift rows do not recover with a 50x budget; 2 emit invalid
  solids and 36 still refuse. Raising the gate would trade correctness for a
  count.
* The 9 parts in the `honest-negative` class emit with a relaxed knob but fail
  the pre-registered metric (corner shift, generic corner solver, spline
  tolerance, analytic edge). They are counted as failures, not recoveries.
* The 12 rule-3 rows are dominated by genuine mesh/solid disagreement
  (`rel_volume_err` up to `0.9708969983`), not by a threshold artifact.
* The 3 `worker` rows are invalid shapes, not resource noise: `n_solids = 0`
  and 12-18 bad wires before the worker times out.

## Verification

* `python scripts/triage/check_topology_refusals_csvs.py --selftest` -> ok
  (schema, vocabularies, cross-field experiment/recovery agreement, summary
  counts and ranks, drift detection).
* `python scripts/triage/check_topology_refusals_csvs.py` -> ok on the
  committed parts and summary CSVs.
* `python scripts/triage/diag_topology_refusals.py --selftest` -> ok.
* `pytest tests/test_topology_refusals_csvs.py` -> 7 passed.
* Serialized full gate:
  `flock /tmp/catpart-check-sh.lock bash -lc 'env CARGO_BUILD_JOBS=2 RUSTC_WRAPPER= bash scripts/check.sh'`
  -> exit 0, `INDEPENDENT VERIFICATION COMPLETE: 24/24 checks passed`.
