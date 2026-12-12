# dyn-127: exact-unfitted-faces fit (2026-12-11)

Target: the largest actionable refusal class of the dyn-125 full-`dev`
exact STEP run, `emitter_refused,unfitted-faces` (298 parts, 21.5786%,
[note](2026-12-09-dyn-125-current-rule1-dev.md)). This ticket attacks the
`surface_fit.py` side only: the pre-registered metric (plan §1), the
`1e-3 mm` per-vertex acceptance gate, and the cp-04/cp-05
false-positive guards are unchanged. `exact_solid.py` and
`exact_step_emitter.py` are owned by other tickets and were not touched.

**Result, in one paragraph.** The census finds the dominant sub-cause is
not a narrow search miss: 76.8% of the 2,450 sampled unfitted groups are
`far-above-tolerance` freeform patches that no fail-closed family
reproduces, while `search-miss` (5.4%) and `bspline-control-cap` (0.2%)
are real but small. The two implemented widenings therefore complete the
surface fit on **4 of 99** sampled parts (4.04%), but **0 parts became
`exact_ok`**: all four stop at `exact_solid.py`'s `edge-spline-exceeded`
/ `corner-refit-residual-exceeded`, which this ticket may not edit. The
160-part non-regression sample stayed **160/160 exact_ok (0 lost)**. The
ticket's headline acceptance (at least one `exact_ok` gain) is **not
met**; the measured fit-level gain and the documented blockers are the
deliverable.

Data committed with this note:

* [`dyn-127-unfitted-face-census.csv`](data/dyn-127-unfitted-face-census.csv)
  -- one row per still-unfitted group of the census sample (family
  residuals, extended-net residual, components, class/flags, emitted face
  id and in-solid flag).
* [`dyn-127-unfitted-parts.csv`](data/dyn-127-unfitted-parts.csv) --
  one row per censused part (analysis status, group/class counts,
  reindex collisions, timings).
* [`dyn-127-unfitted-census-summary.csv`](data/dyn-127-unfitted-census-summary.csv)
  -- class and coverage cells recomputed from the two files above.
* [`dyn-127-cohort-results.csv`](data/dyn-127-cohort-results.csv) -- the
  before/after row per cohort-sample part, joined with its census class
  counts.
* [`dyn-127-regression-results.csv`](data/dyn-127-regression-results.csv)
  -- the before/after row per regression-sample part.
* [`dyn-127-run-summary.csv`](data/dyn-127-run-summary.csv) -- measured
  gains/losses and coverage, recomputed from both result CSVs.
* [`dyn-127-near-miss-lm-budget.csv`](data/dyn-127-near-miss-lm-budget.csv)
  -- the LM-budget negative probe (§5): residual of every in-solid
  near-miss group at 80/12, 400/40 and 2000/80 iterations/retries, and
  whether the three agree.
* Builders: [`diag_unfitted_faces_dyn127.py`](../../scripts/triage/diag_unfitted_faces_dyn127.py)
  (census, `--build`, `--check`, `--selftest`) and
  [`build_dyn127_sample.py`](../../scripts/triage/build_dyn127_sample.py)
  (sample selection, `--build-csvs`, `--check`, `--selftest`). The
  CI-safe families are pinned by
  [`tests/test_dyn127_csvs.py`](../../tests/test_dyn127_csvs.py); the
  fitter changes by
  [`tests/test_surface_fit_dyn127.py`](../../tests/test_surface_fit_dyn127.py).

Every figure in the prose below is a cell or an arithmetic over those
CSVs; `--check` recomputes the summary cells from the per-row files.

## 1. Pre-registered metric and acceptance (unchanged)

A face group is accepted by a family only when **every unique vertex**
is within `tol_mm = 1e-3 mm` of the fitted surface and the family's own
guard holds (`surface_fit.TOL_MM`, `_validated_surface`, cp-04 azimuth
and decoded-circle guards, cp-05 quadric RMS/apex/spread/torus-ring
guards). A part is `exact_ok` only when the emitted STEP passes OCCT
Rule 1, Rule 2 (`BRepCheck_Analyzer`, no free bounds) and Rule 3
(vertex distance ≤ `1e-3 mm`, relative volume inside the per-part chord
tolerance) with no emitter refusal. This work changes **which seeds and
how many control poles the optimizer may try**, never the acceptance
test: the widenings run only after the strict pass rejected the group,
and they still call the same gated fitters.

## 2. Phase 1 -- pre-fix census (sample and instrument)

The census re-runs the dyn-125 pipeline
(`export_mesh_with_faces` → shell closure → `refine_face_groups`) on a
deterministic even-spaced sample of the 298-part cohort
(`--sample 99`, sha256-sorted, order independent; the same rule selects
the after-run parts). It was measured against the **pre-fix** source:
`surface_fit.py` from `main @ 0cf0e9e` (`git show` into a pinned
`PYTHONPATH` tree), while the working tree already carried the Phase-2
edits. Every part row records the analysis status and every group row
records:

* the group's shape (`n_points`, `n_triangles`, bbox diagonal, edge
  components) and its 15-degree dihedral split count;
* for each production family, the residual its own optimizer reaches
  with the instrumented gate open (`PROBE_TOL_MM = 1.0 mm`, 1000x the
  contract; `p_<family>_max_mm`) and, for the families whose search is
  capped, the residual of the same unchanged-gate fit once **every**
  scored seed reaches the LM (`d_<family>_max_mm`);
* the residual of an extended B-spline graph net up to 20x20 poles
  (`ext_bspline_*`), which separates the net cap from the geometry;
* the **emitter-reindexed** face id and whether that face is inside a
  closed solid (`in_solid`), which is the only population the emitter's
  refusal gate inspects.

Class semantics and what each class does **not** discriminate:

| class | positive evidence | does **not** discriminate |
|---|---|---|
| `search-miss` | a production family reproduces every vertex within `1e-3 mm` when the `KASA_PREFILTER_TOP` / `KASA_PREFILTER_TOL_FACTOR` shortlist is lifted, gate unchanged | whether the resulting solid survives the post-fit stages (`edge-spline`, corner refit) |
| `bspline-control-cap` | a graph net with 15..20 poles reaches `1e-3 mm` while the 14-pole production net does not | the same downstream question; and it says nothing about faces that are not graphs |
| `disjoint-components` | the group has ≥ 2 edge-disconnected triangle components (no cheap `record-subsplit` exists because there is no sharp dihedral) | whether each component is itself a supported family |
| `near-miss` | the best production family is within 3x `1e-3 mm` | **not** that more LM iterations would close it (measured: they do not, §5) |
| `far-above-tolerance` | every probed family is > 3x the gate (or produced no candidate at the open gate) | which *unprobed* family (e.g. a non-graph B-spline) would be needed |
| `probe-gate-exceeded` | no family produced any candidate even at the open gate | the actual residual (the cell is a lower bound, `>=` the gate) |

The `flag_*` columns are independent of the primary class; the class is
the priority summary (`search-miss` > `bspline-control-cap` >
`disjoint-components` > `near-miss` > far/probe-gate).

## 3. Census result

The committed census covers **99 parts** (the deterministic even-spaced
sample) and **2,450 still-unfitted groups**, of which **1,516 (61.9%)**
are inside a closed solid -- i.e. the population the emitter's refusal
gate actually inspects.  Class and best-family cells (all recomputable
from [`dyn-127-unfitted-face-census.csv`](data/dyn-127-unfitted-face-census.csv)):

| primary class | groups | share of groups | share of the 99 parts carrying >= 1 |
|---|---:|---:|---:|
| `far-above-tolerance` | 1,882 | 76.8163% | 82 |
| `near-miss` | 380 | 15.5102% | 41 |
| `search-miss` | 132 | 5.3878% | 24 |
| `probe-gate-exceeded` | 52 | 2.1224% | 14 |
| `bspline-control-cap` | 4 | 0.1633% | 2 |
| `disjoint-components` | 0 | 0.0000% | 0 |

The best-family column is the probe landscape, not the fix: cylinder
836, torus 545, cone 537, fitted B-spline 355, revolution 81, sphere 44,
plane 0.  Two negative findings are visible already at this level:

* **`disjoint-components` never occurs**: no group has two or more
  edge-disconnected triangle components, so that hypothesis is dead and
  no split code was added for it.
* **`far-above-tolerance` dominates**: for 76.8% of the unfitted groups
  no production family gets within 3x the gate, and the extended 20-pole
  graph net does not close a single one of them (`ext_bspline_max_mm` is
  empty or > 1e-3 mm in every far row).  Those are freeform/non-graph
  patches, not search misses.

Per part, 98 of the 99 have at least one in-solid unfitted group; 4 are
*fit-fixable* (every in-solid unfitted group falls in `search-miss` or
`bspline-control-cap`) and 94 carry at least one `far`/`near`/`probe-gate`
in-solid group.  One sample part
(`f4a5df2adc...`) has no closed solid at all pre-fix (862 unfitted
groups, `n_solids=0`), so its `unfitted-faces` refusal cannot be
reproduced from the fit side; it is kept in the sample and counted, not
smoothed away.

## 4. Phase 2 -- two fail-closed widenings in `surface_fit.py`

1. **Deeper seed search, strict pass untouched.** `fit_cylinder_group`
   and `fit_cone_group` keep their cp-04/cp-05 shortlist
   (`KASA_PREFILTER_TOP` plus `KASA_PREFILTER_TOL_FACTOR * tol_mm`).
   When that shortlist accepts no candidate, `_seed_search_attempts`
   retries the **same LM, the same gate and the same guards** on the
   `MAX_SEEDS` best scored seeds. The cone's early "best fast residual
   is hopeless" bail now only gates the cheap pass; it no longer
   discards the widened one (the fast cone residual is a poor predictor:
   a seed whose 2D residual is millimetres away converged to a
   micrometre cone). `tests/test_surface_fit_dyn127.py` pins the
   helper, the empty-shortlist recovery for both families, that a
   previously accepted cylinder is byte-identical, and that a freeform
   patch still fits no quadric.
2. **Denser graph net.** `BSPLINE_SURFACE_MAX_CONTROLS` grows from 14 to
   20 and the ladder walks `4..20` (the existing evidence law
   `control_count^2 <= unique_vertices` still stops it), so a smooth
   patch whose error at 14 poles was 1.1e-2 mm can reach 7e-4 mm at 20.
   A patch beyond 20 poles is still refused (tested), and every
   candidate still passes the fold guard and the `1e-3 mm` gate.  This
   one is *not* a strict-pass-only fallback: a group that already fit a
   14-pole fallback (max ≤ `1e-3 mm` but above half the tolerance) keeps
   climbing and may now return the denser net.  That only ever lowers
   the fitted residual; the regression sample is what proves the change
   does not break an already-exact part.

The census's deep-seed probe also covers the torus shortlist (2 of the
132 `search-miss` groups); the production widening was **not** extended
to the torus in this ticket, because its 7-parameter LM per seed is the
most expensive of the ladder.  Those two groups live in parts that stay
refused for `far` groups, so the measured outcome does not depend on
them; they are a documented candidate for the next ticket.

No threshold, guard, ratio or tolerance was changed. Decoded surfaces
(`match_decoded_bspline_group`) are **not** wired into the production
path and could not be: the emitter calls `refine_face_groups` without
`decoded_surfaces`, and `exact_step_emitter.py` is out of scope for this
ticket. That path stays a documented negative.

## 5. Measured negatives (stop rule)

* **More LM iterations do not close the near misses.** The probe
  re-fitted all 277 in-solid `near-miss` groups that the census measured
  a best family for (39 parts), at the unchanged family and an
  instrumented gate, with `LM_MAX_ITERATIONS`/`LM_MAX_RETRIES` at 80/12,
  400/40 and 2000/80.  `dyn-127-near-miss-lm-budget.csv` records the
  per-group residuals and whether the three budgets agree: 252/277 are
  bit-identical at the recorded 12 significant digits, the two largest
  changes are 1.12523e-4 mm (a 5.1% improvement that is still 2.1x the
  gate) and every other change is <= 1.4652e-7 mm, and **0/277 cross
  `1e-3 mm`**.  Those residuals are geometric, and no third LM attempt
  was spent on them.
* **Merging adjacent fitted B-spline groups does not rescue the seam.**
  A union refit of the two dyn-127 B-spline faces (783 triangles each)
  returns no surface at any control count the dense normal-equation
  solve can afford, so the co-surface merge stays unsupported for
  B-splines and the observed `edge-spline-exceeded` is downstream of
  the fit.  Extending the ladder further would pay an O(c^6) Python
  cost without evidence of a payoff.
* **Sub-splitting freeform groups into more B-spline patches** was not
  attempted as a gain lever: the measured evidence is the opposite.
  Every fit-complete dyn-127 part that reached the renderer failed on
  B-spline/cone seam edges (`edge-spline-exceeded`) or corner refits,
  i.e. the seam a split would add is exactly what `exact_solid.py`
  already refuses. Those files belong to other tickets.
* **Underdetermined tiny groups** are refused by construction, not by a
  missed fit: 884 in-solid groups have at most 11 unique vertices
  (4-11 points, median bbox diagonal 5.388 mm), below the evidence floor
  of torus/revolution (12), the B-spline net (24) and, for the smallest
  of them, cone/sphere (8).  Claiming a 7-DOF torus from 6 vertices is
  exactly the false positive cp-05 forbids.  They stay refused
  (documented negative for the emitter's sliver-absorption ticket).

## 6. Phase 3 -- after measurement

Both samples were re-run through the unchanged tuple emitter and the
OCCT validator under the dyn-125 contract (`--split dev`, 300 s per part,
flock, 8 GiB).  [`dyn-127-run-summary.csv`](data/dyn-127-run-summary.csv)
is the authoritative table; the cells below are its rows:

| cell | value | meaning |
|---|---:|---|
| `cohort_sample_parts` | 99 | same deterministic sample as the census |
| `cohort_gained_exact` | **0** | parts that became `exact_ok` |
| `cohort_fit_complete` | **4** | parts that got past the per-face surface check |
| `cohort_still_refused` | 99 | all cohort rows are still non-exact |
| `cohort_missing` | 0 | every sample part has an after row |
| `regression_sample_parts` | 160 | even-spaced slice of the 530 dyn-125 `exact_ok` parts |
| `regression_retained` | **160** | still `exact_ok` after the change |
| `regression_lost` | **0** | target met |

The 4 fit-complete parts are exactly the 4 *fit-fixable* parts of the
census, and every one of them now refuses **downstream of the fit**:
three at `edge-spline-exceeded` (`0032f87d...`, `07150c16...`,
`90ac1c72...`) and one at `corner-refit-residual-exceeded`
(`1dd64597...`).  Of the other 95 cohort parts, 94 still carry at least one
in-solid `far`/`near`/`probe-gate` group, i.e. a group no fail-closed
production family reproduces within `1e-3 mm` (the exception,
`f4a5df2a...`, has no closed solid: 862 groups, all out-of-solid).
Count corrected 2026-12-12 per dyn-163 recount audit.

So the measured answer to the ticket's headline is a **negative**: the
two widenings eliminate the `unfitted-faces` refusal on 4/99 sampled
parts (4.04%), but **no sampled part reaches `exact_ok`**, because every
part that the fit side can now complete dies in `exact_solid.py`'s edge
or corner stage -- files this ticket may not edit.  The regression half
is clean: 160/160 exact parts kept, 0 lost.

Cost: the census ran while the after cohort ran, so the per-part times
are upper bounds rather than a clean A/B.  On the cohort rows the after
`emit_ms` median is 9,734 ms (max 289,727 ms) against 5,903 ms /
188,394 ms for the same parts in dyn-125; the worst part is a structured
refusal just under the 300 s cap.  The 160 regression parts are a cleaner
signal in one direction: every one of them declares
`n_other_surfaces = 0` (no revolution and no B-spline face), so the
denser net is never even reached for them; their median emit delta is
+2.6 ms.  That is not a sampling accident: **no** dyn-125 `exact_ok` part
declares an "other" surface either (530/530 rows have
`n_other_surfaces = 0` in `dyn-125-dev-parts.csv`), so the denser B-spline
net cannot change any currently-exact part by construction.  None of the
160 regressed.

## 7. Reproduction

The census must be measured against the **pre-fix** fitter while the
tree carries the Phase-2 edits, so run it with a pinned copy of
`src/catpart` whose `brep/surface_fit.py` comes from the branch base:

```sh
mkdir -p /tmp/dyn127-pre && cp -a src/catpart /tmp/dyn127-pre/
git show 0cf0e9e:src/catpart/brep/surface_fit.py > /tmp/dyn127-pre/catpart/brep/surface_fit.py
RUN=.runtime/dyn-127   # runtime only, never committed
PYTHONPATH=/tmp/dyn127-pre:scripts/triage .venv/bin/python \
  scripts/triage/diag_unfitted_faces_dyn127.py --sample 99 --offset 0 --limit 50 \
  --part-timeout-s 240 --out-jsonl $RUN/census-a.jsonl
PYTHONPATH=/tmp/dyn127-pre:scripts/triage .venv/bin/python \
  scripts/triage/diag_unfitted_faces_dyn127.py --sample 99 --offset 50 --limit 49 \
  --part-timeout-s 240 --out-jsonl $RUN/census-b.jsonl
# concatenate both shards by part_id (a repeated part is identical), then:
.venv/bin/python scripts/triage/diag_unfitted_faces_dyn127.py \
  --build --parts-jsonl $RUN/census-all.jsonl
.venv/bin/python scripts/triage/diag_unfitted_faces_dyn127.py --check
```

The after measurement uses the branch source and the dyn-125 corpus
contract (flock, 8 GiB cap, `--split dev`, runtime JSONL outside the
repo):

```sh
.venv/bin/python scripts/triage/build_dyn127_sample.py --write-manifests --run-dir $RUN
ulimit -Sv 8388608
flock -n /tmp/catpart-corpus-run.lock env PYTHONPATH=scripts/triage CARGO_BUILD_JOBS=2 \
  .venv/bin/python scripts/triage/exact_step_corpus_run.py --split dev \
  --manifest $RUN/cohort-manifest.csv --corpus-root /home/alan/dev/catpart-corpus \
  --batch-size 25 --part-timeout-s 300 --resume --out-jsonl $RUN/cohort-after.jsonl \
  --emitter exact_step_emitter:emit_exact_step \
  --occ-python /home/alan/.local/share/catpart-occ/bin/python
# same invocation with --manifest $RUN/regression-manifest.csv \
#   --out-jsonl $RUN/regression-after.jsonl
.venv/bin/python scripts/triage/build_dyn127_sample.py --build-csvs --run-dir $RUN
.venv/bin/python scripts/triage/build_dyn127_sample.py --check
```

The LM-budget negative is re-measured from the committed census CSV
(branch source; no corpus binary is needed beyond the census part
paths):

```sh
.venv/bin/python scripts/triage/probe_dyn127_lm_budget.py --build
.venv/bin/python scripts/triage/probe_dyn127_lm_budget.py --check
```

Operational facts of the measured run: the census ran under
`ulimit -Sv 4194304` (the plan's `MemoryMax=4G` light slot) and the two
after runs under `ulimit -Sv 8388608` with
`flock /tmp/catpart-corpus-run.lock`; `gallifrey` has no
`systemd-run --user` scope bus, so the shell `ulimit` is the memory cap
(the same documented deviation as dyn-18 and dyn-125).  OCP is
8.0.1.1 at `~/.local/share/catpart-occ/bin/python`.  Held-out v1 was not
opened and held-out v2 was never touched.

## 8. Limits

* The census is a 99-part deterministic sample of the 298-part cohort;
  the after measurement uses the same parts. It is not a new full-`dev`
  headline.
* The census class table describes the **pre-fix** source; the after
  run uses the branch source. `dyn-127-run-summary.csv` does not claim
  a full-`dev` rate.
* Held-out v1 was not opened; held-out v2 was never touched. No corpus
  binary, emitted STEP, raw OCCT file or runtime JSONL is committed.
* Fit-level completion (`fit_complete`) means the after run got past the
  per-face surface check; it is not an `exact_ok` claim.
* The wave/dyn-125 comparison is observational only; the before column
  is the committed dyn-125 row for the same `sha256`.
