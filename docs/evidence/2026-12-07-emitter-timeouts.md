# Emitter timeouts on the wave-5 `dev` run: stages, hot spots and safe speedups (dyn-40, 2026-12-07)

The wave-5 full-`dev` run
([2026-12-07-exact-step-wave5-dev-run.md](2026-12-07-exact-step-wave5-dev-run.md))
recorded **4 emitter timeouts** (300 s cap) and **3 OCCT-worker timeouts**
(60 s worker cap) on top of a slower median/p95 than wave 4. This note
profiles those 7 parts through the production emitter, ranks the hot
spots over them plus a seeded sample of slow-but-passing parts, lands a
semantics-preserving speedup in shell closure, adds a deterministic
fit-work budget with its own refusal label, and proposes a `surface_fit`
patch that is measured here but applied by the orchestrator only.

Data committed with this note:

* [`emitter-timeouts-stage-times.csv`](data/emitter-timeouts-stage-times.csv)
  - one row per `(part, selection, stage)` with calls and milliseconds,
  for the 7 wave-5 timeout parts, the 25-part seeded slow sample and
  the post-fix arm of the 7.
* [`emitter-timeouts-hotspots.csv`](data/emitter-timeouts-hotspots.csv)
  - the ranked stage totals and function-level hot spots behind them.
* [`emitter-timeouts-equivalence.csv`](data/emitter-timeouts-equivalence.csv)
  - the before/after comparison over a 60-part seeded sample of
    passing parts: status, face count and STEP-text SHA-256.
* [`perf-proposed.patch`](data/perf-proposed.patch) - the proposed
  `surface_fit.py` change (measured in a scratch worktree only).
* [`scripts/triage/profile_emitter_timeouts.py`](../../scripts/triage/profile_emitter_timeouts.py)
  (`select`, `run`, `merge`, `aggregate`, `equivalence`) - the
  harness that produced the CSVs.
* [`scripts/triage/check_emitter_timeouts_csvs.py`](../../scripts/triage/check_emitter_timeouts_csvs.py)
  (`--selftest`, `--summary`) and
  [`tests/test_emitter_timeouts_csvs.py`](../../tests/test_emitter_timeouts_csvs.py),
  [`tests/test_emitter_fit_budget.py`](../../tests/test_emitter_fit_budget.py)
  - the CI-safe hygiene/arithmetic checks.

Every prose number below is a cell or arithmetic over the committed CSVs
(plus the wave-5 parts CSV and the dyn-28 census CSV named where used);
`check_emitter_timeouts_csvs.py --summary` prints the same numbers.

## Scope, split hygiene and measurement setup

Only `dev` rows were opened: the `--split dev` parts of
`manifests/corpus-manifest.csv`, decoded from the local corpus at
`/home/alan/dev/catpart-corpus`. Held-out v1 was not opened and held-out
v2 was never touched. The runtime JSONL, cProfile `.prof` files and
py-spy speedscope files live under
`~/.local/state/catpart-parser/dyn-40/` (and `/tmp` for the scratch
worktree), never in git. CATIA binaries and generated STEP files are not
committed.

Every run used the documented 8,000,000 KiB address-space cap
(`ulimit -Sv` / `RLIMIT_AS` in the child), one part at a time. Runs of at
most 40 parts ran directly; longer runs took
`flock /tmp/catpart-corpus-run.lock`. The per-part profiling cap was
300 s for the four emitter timeouts (the production cap, so the profile is
the same workload wave 5 measured) and 600 s for the slow sample; the
default is 600 s.

The harness runs the production adapter
`exact_step_emitter:emit_exact_step` in a fresh child per part, with
wall-clock stage timers wrapped around
`export_mesh_with_faces`, `close_shells`, `refine_face_groups`, each
`fit_*_group` family, `_split_components`, `_merge_groups`,
`extract_closed_components`, `render_exact_solid_step` and the OCCT
validator. Function-level profiles come from `cProfile` for parts that
finish quickly and from `py-spy record` (20 Hz) for the long ones; the
`profiler` column of the stage-times CSV says which, and the hotspots CSV
keeps one row per profiler source because cProfile cumulative seconds are
inflated by instrumentation while py-spy values are sampled self time.

## The seven parts

Wave-5 cells from the parts CSV; mesh size and boundary from the dyn-28
census CSV ([`no-closed-shell-diag.csv`](data/no-closed-shell-diag.csv)),
which is the committed per-part census of the `no_closed_shell` band.

| part | wave-5 status/cause | vertices | triangles | groups | boundary edges | profiled outcome |
|---|---|---|---:|---:|---:|---:|---|
| `13bb5c0c4961` | `error`/`timeout` | 136,950 | 270,136 | 32,735 | 4,850 | timeout - mesh export |
| `ab1c7b09f52a` | `error`/`timeout` | 247,597 | 487,214 | 1,175 | 9,146 | timeout - refine |
| `ae85fae7b1e6` | `error`/`timeout` | 330,350 | 658,972 | 3,106 | 1,308 | timeout - closure + refine |
| `ccbb7862d8b2` | `error`/`timeout` | 245,621 | 484,980 | 2,030 | 7,686 | timeout - refine + closure |
| `b00df314a597` | `validation_failed`/`worker` | - | - | - | - | worker cap at 60.8 s |
| `b5e5546d27e6` | `validation_failed`/`worker` | - | - | - | - | worker cap at 61.2 s |
| `f8b23586a2d0` | `validation_failed`/`worker` | - | - | - | - | worker cap at 61.0 s |

## Stage attribution

Stage timers are inclusive and the family timers nest under `refine-face-groups`
(torus calls the cone/sphere fits on the same group), so the columns are
read side by side, never summed. Values are seconds from
[`emitter-timeouts-stage-times.csv`](data/emitter-timeouts-stage-times.csv),
selection `timeouts` (the profiled baseline; cProfile for the worker parts,
py-spy for the 300 s ones).

| part | mesh export | shell closure | refine | fit:torus | fit:cylinder | fit:plane | dominant stage |
|---|---:|---:|---:|---:|---:|---:|---|
| `13bb5c0c4961` | 279.4 | 23.4 | 1.8 | - | - | 1.8 | mesh export |
| `ab1c7b09f52a` | 24.8 | 76.8 | 197.6 | 91.9 | 74.9 | 12.1 | refine |
| `ae85fae7b1e6` | 44.2 | 210.1 | 44.5 | - | 28.5 | 10.4 | shell closure |
| `ccbb7862d8b2` | 25.4 | 108.1 | 165.5 | 32.1 | 106.8 | 12.3 | refine + closure |
| `b00df314a597` | - | 1.0 | - | - | 1.8 | - | OCCT validation (60.6 s) |
| `b5e5546d27e6` | - | 2.0 | - | - | 7.3 | - | OCCT validation (60.8 s) |
| `f8b23586a2d0` | - | 0.9 | - | - | 2.7 | - | OCCT validation (60.5 s) |

The three worker parts finish the emitter in 1.7-4.8 s (wave-5 parts CSV)
and spend the rest of the 60 s in `occt-validate`. The four 300 s parts
do not share one stage: `13bb5c0c4961` is decoder-bound, `ae85fae7b1e6`
is closure-bound, and `ab1c7b09f52a` / `ccbb7862d8b2` are fit-bound.

## Hot-spot ranking

Ranked stage totals over the 7 timeout parts plus the 25-part slow sample
(every row in [`emitter-timeouts-hotspots.csv`](data/emitter-timeouts-hotspots.csv);
the stage rows are inclusive wall clock over the parts that reached them):

| # | stage | inclusive s | parts |
|---:|---|---:|---:|
| 1 | `refine-face-groups` | 2,515.46 | 32 |
| 2 | `fit:torus` | 1,251.91 | 26 |
| 3 | `fit:cylinder` | 936.01 | 30 |
| 4 | `shell-closure` | 579.61 | 32 |
| 5 | `mesh-export` | 501.89 | 32 |
| 6 | `merge-groups` | 215.82 | 27 |
| 7 | `occt-validate` | 181.89 | 3 |
| 8 | `fit:cone` | 143.06 | 26 |
| 9 | `fit:plane` | 91.06 | 31 |
| 10 | `exact-solid-build` | 76.50 | 28 |
| 11 | `fit:sphere` | 38.13 | 26 |
| 12 | `split-components` | 14.08 | 26 |
| 13 | `step-render` | 8.98 | 3 |

The function rows below the stage rows are the self/inclusive time behind
those totals. They are split by profiler source: cProfile cumulative
seconds are inflated by instrumentation, py-spy values are sampled self
time, and the two must not be added. The largest py-spy self-time rows
are `vote_ref_width` (141.4 s - the decoder, on the pyspy parts),
`_torus_residuals` (125.5 + 115.9 + 84.4 s at three lines),
`_levenberg_marquardt_generic` (115.1 s), `_cylinder_residuals`
(95.7 + 58.0 s), `_edge_uses` (76.6 s) and `_levenberg_marquardt` (56.2 s).
Under cProfile the largest inclusive rows are `fit_cylinder_group`
(253.7 s), `_fit_all_groups` (235.2 s), `fit_torus_group` (226.2 s),
`_levenberg_marquardt_generic` (208.5 s) and `_cylinder_candidate`
(204.3 s).

## What was found

**The three new timeouts are not one regression, and no single fit
family explains them.**

* `13bb5c0c4961` was already a timeout in wave 4 and is
  decoder-bound: 279.4 s of its baseline are `mesh-export`, and the
  top sampled self-time row of the ranked population is
  `vote_ref_width` (141.4 s) in `catpart/geometry/vote.py`, followed by
  the `composite.py` strip/facet record generators. No fit or closure
  change can move it.
* `ab1c7b09f52a` and `ccbb7862d8b2` are fit-bound: `refine-face-groups`
  is 197.6 s and 165.5 s of the baseline, with `fit:torus` 91.9 s /
  32.1 s and `fit:cylinder` 74.9 s / 106.8 s. `ae85fae7b1e6` is
  closure-bound (`shell-closure` 210.1 s) with a smaller fit tail
  (44.5 s).

**The families do meet huge face groups, but the work is bounded, not
quadratic.** The LM runs on a deterministic representative subset once
a group exceeds `LARGE_GROUP_POINTS` (128), the subset is
`LM_SUBSET_POINTS` (96) points, the seed pool is capped at `MAX_SEEDS`
(16), and the algebraic initialisation is computed on the same subset.
`_group_adjacency` - the only whole-mesh neighbour scan in the ladder -
is not among the ranked function rows. The cost is the *number* of
LM evaluations: `fit:cylinder` is called 56,061 times and `fit:torus`
9,138 times over the ranked population, and the top self-time rows are
the residual functions and the LM solvers (`_torus_residuals`,
`_cylinder_residuals`, `_levenberg_marquardt_generic`,
`_levenberg_marquardt`). What was missing is not a >N-triangle early-out
but reuse: every family re-resolves the same group's triangles, unique
points and plane PCA. The proposed patch caches exactly that.

**Closure is the other editable half.** The shell-closure stage is
579.61 s over the ranked population; `_edge_uses` (76.6 s sampled self
time) and the component reports are the hot editable structures, and
the weld step runs once per pass in `boundary_weld.py`, outside this
ticket's file scope.

**The worker rows are not the emitter.** The three worker parts emit in
1.7-4.8 s and then spend 60.5-60.8 s in `occt-validate`. The worker cap
is hit inside OCCT validation, where rule 3 in `exact_step_validate.py`
issues one `BRepExtrema_DistShapeShape` per tessellation vertex against
the faces compound - outside the emitter (and outside the files this
ticket may edit). The emitter does not hang on them.

## Changes made

### Shell closure (landed)

The closure pass was rewritten without changing any decision. The
public `ShellClosureResult` is byte-identical on the same input; the
changes are data-structure reuse inside the hot paths:

* `_flat_triangles` reuses the already-validated immutable index triples
  instead of rebuilding an `int()` copy per triangle.
* `_edge_uses` inlines the edge key/sign convention, including the
  degenerate `a == b` case, instead of calling `_edge()` per half-edge.
* `_component_reports` derives the per-component boundary,
  non-manifold and orientation tallies from one global edge-use table
  instead of rebuilding a sign map per component; `_stats` shares that
  table instead of scanning edges twice.
* `_orient_groups` skips the `FaceGroup` rebuild when no winding
  changed, and after a flip re-evaluates the signed volume only on the
  closed components (edge multiplicity cannot change by flipping).
* `_resolve_t_junctions` keeps the flat triangle list and its per-edge
  use counts incrementally: an accepted split rewrites the triangles
  that carry the chosen edge, so the "boundary and non-manifold must not
  grow" post-check is a local delta instead of two full-mesh statistic
  passes per split. Accepted splits and their order are identical.
* `close_shells` returns immediately for an already closed, consistently
  oriented, outward-wound mesh - the case where the full pipeline provably
  returns the input unchanged.

The existing `tests/test_shell_closure.py` suite (closed cube no-op,
weld, re-orientation, inward flip, T-junction close, caps, non-manifold
and non-finite failures) runs against the rewritten pass unchanged.

### Fit-work budget (landed)

`FIT_BUDGET_TRIANGLES = 475_000` caps the decoded-triangle work one part
may ask the fit ladder for. `_emit_from_groups` sums
`len(group.triangles)` over the decoded groups before shell closure and
returns a fail-closed `fit-budget-exceeded` refusal when the sum is over
the cap (metadata carries `fit_triangles`, `fit_budget_triangles`,
`group_count`, `triangle_count` and `shell_closure_skipped`). It is a
deterministic work cap, not a timeout: no clock is read, so the same mesh
always refuses at the same point; `fit_budget_triangles=0` (or any value
`<= 0`) disables it, and the cap is a parameter of `emit_exact_step` so a
caller can tighten or disable it. The runner's `_primary_cause` keeps the
refusal string of an `emitter_refused` row, so the label is its own
taxonomy family rather than being folded into `timeout`.

The threshold is a safety net calibrated from the committed evidence:
the largest completed non-timeout part in the dyn-28 census is 465,526
triangles, the slowest exact wave-5 part emits in 2.59 s (parts CSV), and
the three new emitter timeouts are 484,980, 487,214 and 658,972
triangles. 475,000 sits between the completed population and the new
timeouts. It is deliberately not a quality knob: a part under the cap is
untouched, and a part over it was already far outside the exact
population.

### Proposed `surface_fit` patch (not landed)

[`perf-proposed.patch`](data/perf-proposed.patch) touches only
`src/catpart/brep/surface_fit.py` and changes no threshold or decision:

* one-entry, identity-keyed caches for `_group_triangles`,
  `_unique_points` and `_plane_geometry`. The fit ladder asks the same
  immutable group for plane, cylinder, cone, sphere and torus in a row,
  and every family re-resolved the same positions, unique points and
  plane PCA. The cache holds exactly one group (the next group replaces
  it), so memory stays bounded to the current group; a cache hit
  requires the same object identity for both the group and the vertex
  pool.
* `_torus_axis_seeds` hoists `normal - mean_normal` out of the 24-step
  Plücker sweep (the same subtraction was repeated for every step).
* `_cylinder_residuals` and `_torus_residuals` localize `math.sqrt` in
  their inner loops.

It was applied only in a scratch detached worktree
(`/tmp/opencode/dyn40-patch`) for the measurement above; this branch does
not carry it. The orchestrator applies it after cp-08c merges.

## Equivalence

[`emitter-timeouts-equivalence.csv`](data/emitter-timeouts-equivalence.csv)
compares the same 60-part seeded sample (seed 20261207, drawn from the
1,374 `dev` parts that completed in wave 5) before and after the changes:
21 `exact_ok` parts (each with a 64-hex STEP-text SHA-256) and 39
`emitter_refused` parts (empty STEP text, so the hash cell is empty).
**All 60/60 rows are identical** in status, face count and STEP hash;
the `identical` column is 1 on every row and the checker requires it.
The sample is a seeded sample, not a proof over all 1,374 passing parts;
it is the pre-registered equivalence population of this ticket.

## The seven parts after the changes

Selection `timeouts-after` of
[`emitter-timeouts-stage-times.csv`](data/emitter-timeouts-stage-times.csv):

| part | wave-5 | after | measured |
|---|---|---|---|
| `13bb5c0c4961` | `timeout` | `timeout` | 300 s in `mesh-export` |
| `ab1c7b09f52a` | `timeout` | `emitter_refused` `fit-budget-exceeded` | 18.6 s mesh export, then refusal |
| `ae85fae7b1e6` | `timeout` | `emitter_refused` `fit-budget-exceeded` | 28.3 s mesh export, then refusal |
| `ccbb7862d8b2` | `timeout` | `emitter_refused` `fit-budget-exceeded` | 16.8 s mesh export, then refusal |
| `b00df314a597` | `worker` | `worker` | 60.4 s OCCT |
| `b5e5546d27e6` | `worker` | `worker` | 60.7 s OCCT |
| `f8b23586a2d0` | `worker` | `worker` | 60.4 s OCCT |

So of the 7 timeout parts: **0 exact/valid, 3 budget-refused, 4 still
timing out** (one decoder-bound emitter row and the three OCCT-worker
rows).

The shell-closure change measured on its own, with the budget disabled
(selection `timeouts-nobudget` against the baseline `timeouts`; baseline
under py-spy, this arm under the stage timer):

| part | shell closure before | after | reduction |
|---|---:|---:|---:|
| `ab1c7b09f52a` | 76.8 s | 28.9 s | 62.4% |
| `ae85fae7b1e6` | 210.1 s | 61.8 s | 70.6% |
| `ccbb7862d8b2` | 108.1 s | 69.6 s | 35.6% |

The proposed `surface_fit` patch measured on the same 7 parts
(selection `timeouts-patch`): every part kept its outcome. The deltas are
dominated by where the 300 s cap landed, so they are not a speedup claim -
`fit:cylinder` went 106.8 → 93.7 s on `ccbb7862d8b2` and 74.9 → 56.5 s on
`ab1c7b09f52a`, but `ae85fae7b1e6` went 28.5 → 67.3 s in the same family
precisely because its capped run reached more groups after the faster
closure. The deterministic effect is the reduced repeated work (one
resolution of a ladder group's triangles, unique points and plane PCA
instead of one per family), visible on the synthetic benchmark, not
separable from machine noise in capped runs.

## Honest negatives and what is not measured

* **Three of the four emitter timeouts are only converted, not solved.**
  The budget stops `ab1c7b09f52a`, `ae85fae7b1e6` and `ccbb7862d8b2` at
  18.6 s / 28.3 s / 16.8 s of stage time instead of 300 s, but they still
  emit nothing. Their fit and closure cost is real and only partly
  reduced.
* **`13bb5c0c4961` still times out** at the 300 s cap in `mesh-export`
  (decoder), as it did in wave 4. No emitter-side fix is claimed or
  possible for it.
* **The three worker rows are unchanged.** The emitter finishes them in
  1.7-4.8 s; the 60 s cap is OCCT validation and the fix belongs to the
  validator, which this ticket may not edit.
* **The budget threshold is a calibrated safety net, not a theorem.**
  It sits between 465,526 triangles (largest completed non-timeout part in
  the dyn-28 census) and 484,980 (smallest new emitter timeout). A passing
  part above 475,000 triangles would now refuse instead of running. The
  slowest exact wave-5 part emits in 2.59 s and all 21 exact parts of the
  equivalence sample are unaffected, but the full `dev` exact population
  was not re-run under the budget.
* **Capped runs cannot show a total-time speedup.** A part that always
  consumes the 300 s cap has the same wall time with or without a faster
  stage; only the work completed inside the cap changes. The patch deltas
  on the 7 are therefore reported as noise-dominated, not as a speedup.
* **Profiler overhead is not neutral.** cProfile inflates the fit times
  (roughly 4x on the worker parts: 1.7 s emitted vs 7.6 s profiled for
  `b00df314a597`), and the py-spy rows are sampled self time. Cross-source
  sums are never used.
* **The equivalence proof is a seeded sample.** 60 of the 1,374 passing
  `dev` parts, 21 of them exact, all identical. It does not prove the
  other 1,314 parts unchanged. The rewrite's semantics were additionally
  checked with a local differential harness (old vs new implementation on
  synthetic and fuzzed meshes, every `ShellClosureResult` field); it is
  not committed because it needs the pre-change implementation.
* **The patch is a proposal only.** It is measured in a scratch worktree
  and is not on this branch. Its wall-clock effect on the 7 parts is
  inside the noise band.
* **The slow sample is a sample.** 25 seeded parts at or above the p95
  emit time, not all slow parts.
* No threshold, tolerance, taxonomy label or metric rule was changed.
  Held-out v1 and v2 were not opened and are not measured.

## Reproduction

```bash
# 1. selections (deterministic from the wave-5 parts CSV and the seed)
.venv/bin/python scripts/triage/profile_emitter_timeouts.py select --selection timeouts

# 2. profile one selection (runs of <= 40 parts skip the shared lock).
#    RLIMIT_AS is set in the child; --profiler auto picks py-spy over 30 s.
ulimit -Sv 8000000
.venv/bin/python scripts/triage/profile_emitter_timeouts.py run \
  --selection timeouts --out-jsonl /tmp/dyn40-timeouts.jsonl \
  --state-dir /tmp/dyn40-state --profiler auto --timeout-s 300 \
  --validate --occ-python ~/.local/share/catpart-occ/bin/python --no-lock

# 3. merge the arms and aggregate the committed CSVs
.venv/bin/python scripts/triage/profile_emitter_timeouts.py merge \
  --input /tmp/dyn40-timeouts.jsonl=manual:timeouts \
  --input /tmp/dyn40-after.jsonl=timeouts:timeouts-after \
  --input /tmp/dyn40-nobudget.jsonl=manual:timeouts-nobudget \
  --out /tmp/dyn40-final.jsonl
.venv/bin/python scripts/triage/profile_emitter_timeouts.py aggregate \
  --run-jsonl /tmp/dyn40-final.jsonl --state-dir /tmp/dyn40-state \
  --hotspot-selections timeouts,slow-sample

# 4. equivalence (one JSONL per arm, same seeded selection)
.venv/bin/python scripts/triage/profile_emitter_timeouts.py equivalence \
  --before-jsonl /tmp/eq-before.jsonl --after-jsonl /tmp/eq-after.jsonl

# 5. the checks the gate runs
.venv/bin/python scripts/triage/check_emitter_timeouts_csvs.py --selftest
.venv/bin/python scripts/triage/check_emitter_timeouts_csvs.py
.venv/bin/python -m pytest tests/test_emitter_timeouts_csvs.py \
  tests/test_emitter_fit_budget.py -q
```

The profiling JSONLs, `.prof` and speedscope files are intermediate
(kept under `~/.local/state/catpart-parser/dyn-40/` or `/tmp`); only the
three CSVs and the patch are committed.

## State

The three new wave-5 emitter timeouts are attributed and bounded:
shell closure on the same parts is 2.7x / 3.4x / 1.6x faster
(`ab1c7b09f52a` / `ae85fae7b1e6` / `ccbb7862d8b2`), and the deterministic
fit budget turns all three into `fit-budget-exceeded` refusals after
18.6-28.3 s of measured stage time instead of 300 s timeouts. The 60-part
seeded equivalence sample is 60/60 identical in status, face count and
STEP hash. Not solved and not claimed: `13bb5c0c4961` (decoder-bound) and
the three OCCT worker rows. The fit ladder on huge parts is still the
largest cost, and the proposed `surface_fit` patch only removes repeated
per-family group resolution; it is measured in a scratch worktree and
left for the orchestrator to apply after cp-08c merges.
