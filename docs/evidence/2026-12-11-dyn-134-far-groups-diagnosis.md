# dyn-134: mechanical classification of the dyn-127 far groups (2026-12-11)

Target: the dominant refusal class of the dyn-127 census, the 1,882
`far-above-tolerance` groups of its 99-part sample of the dyn-125
`emitter_refused,unfitted-faces` cohort (298 parts, 21.5786%).  The
dyn-127 note proved the far groups are not a seed-search miss and not a
control-pole miss of the generic graph net; this ticket asks **what they
are mechanically**, per sub-family, with executed evidence.  Phase 1
does not touch `src/`, does not run the corpus/OCCT lock and makes no
`exact_ok` claim.

**Result, in one paragraph.**  H1 is the dominant **mechanically
actionable** answer, but not because the matcher fails: `137` of the
1,882-group far population (`137` in-solid) are exact decoded
B-splines whose bytes are already in the CATPart and whose **shipped
matcher confirms every vertex** at `0.000791414 mm`; the production
emitter never sees them because `exact_step_emitter` calls
`refine_face_groups` (no `decoded_surfaces` argument) while
`surface_fit.fit_all_faces` already accepts them.  A further
`8` group is confirmed by the same matcher once its seed grid is
densified from 8x8 to 24x24 (the coarse pass stops at
`17.95 mm`); `0` groups are direct decoded-surface unions;
`796` groups are underdetermined (≤ 11 unique vertices) and
`941` are genuine freeform/no-byte groups whose 20x20 graph-net
residual is `58.7202x` the tolerance and whose optimistic
pole estimate exceeds the production evidence law.  H2 is **not** a
record-merge artefact: every far row is a single edge-connected,
single-15°-split component (`record-subsplit` `1631`,
`record` `251`, `record-merged` 0).  The phase-2 lever is
therefore a wiring change in the emitter (plus a bounded seed retry),
not a threshold change.

Data committed with this note:

* [`dyn-134-far-groups.csv`](data/dyn-134-far-groups.csv) -- one row per
  far group of the deterministic 82-part sample: census identity,
  decoded-surface scope, bbox hits, shipped-matcher residual, dense-seed
  retry, union cover, H4 flag, graph-net ratio, pole estimate and the
  primary sub-family with its evidence kind.
* [`dyn-134-far-parts.csv`](data/dyn-134-far-parts.csv) -- one row per
  sampled part (analysis status, group/sub-family counts, decoded-surface
  inventory).
* [`dyn-134-far-summary.csv`](data/dyn-134-far-summary.csv) -- every
  headline cell recomputed from the two files above and the committed
  dyn-127 census.
* [`dyn-134-far-ladder.csv`](data/dyn-134-far-ladder.csv) -- the bounded
  empirical 4..20-control graph-net ladder for a deterministic subset
  (`24` groups; median observed decay
  `2.20269567`, median empirical pole estimate
  `41.5372804`).
* Builders: [`dyn134_far_group_classifier.py`](../../scripts/triage/dyn134_far_group_classifier.py)
  (`--build`, `--check`, `--selftest`), gate
  [`check_dyn134_csvs.py`](../../scripts/triage/check_dyn134_csvs.py),
  and [`tests/test_dyn134_far_csvs.py`](../../tests/test_dyn134_far_csvs.py).

Every figure in the prose is a cell or an arithmetic over those CSVs;
`--check` recomputes the sub-family and scope cells from the per-row
files and re-anchors every group to the committed dyn-127 census row.

## 1. Pre-registered metric and acceptance (unchanged)

A face group is accepted by a family only when **every unique vertex** is
within `tol_mm = 1e-3 mm` of the fitted surface and the family's own
guard holds (`surface_fit.TOL_MM`, `_validated_surface`, cp-04 azimuth
and decoded-circle guards, cp-05 quadric RMS/apex/spread/torus-ring
guards).  This ticket changes no threshold, guard, ratio or tolerance.
The probe gates are instruments, not acceptance:

* the decoded matcher is the **shipped**
  `surface_fit.match_decoded_bspline_group` at `1e-3 mm`; a group is only
  `h1-decoded-confirmed` when that function returns a surface;
* the dense-seed retry changes only `BSPLINE_COARSE_GRID` (8→24) and
  `BSPLINE_MAX_ITERATIONS` (12→48) for a probe call; it never accepts a
  group, and the same `BSPLINE_GRADIENT_STEP`/damping/gate are used;
* the graph-net residual is the dyn-127 extended ladder (up to 20x20
  controls, the production `BSPLINE_SURFACE_MAX_CONTROLS`, subject to
  `control_count^2 <= n_points`); its ratio to the gate is reported,
  never used to accept;
* the pole estimate is an **inference** (an optimistic `O(c^-2)` law),
  labelled as such in `h3_estimate_kind`.

No OCCT, no corpus runner, no held-out v2, no emitted STEP or JSONL is
committed.

## 2. Method and sample

The population is the committed `dyn-127-unfitted-face-census.csv` rows
with `cls == far-above-tolerance`: **1882 groups in
82 parts** (1099 in-solid).  The
sample is the **entire far-bearing part set** (82 parts,
a deterministic subset of the 99-part dyn-127 sample), not a 40-part
subsample: the new probes are cheap enough that a full classification is
strictly better than a sample, and the 99-part parent already fixes the
selection rule.  For each part the classifier:

1. decodes the mesh (`export_mesh_with_faces`) and both exact B-spline
   grammars (`decode_exact_surfaces`); the decoder is the shipped
   fail-closed reader, so "no bytes" means the reader returns an empty
   tuple;
2. reproduces the production refine (`_apply_shell_closure` +
   `refine_face_groups(... merge_cosurface=True)`) and joins the far
   rows by `(face_id, component_id)`; a missing key is counted as
   `unknown-stale`, never smoothed away;
3. for each far group, runs the shipped decoded matcher; if it rejects,
   measures every decoded surface whose control-point bbox contains the
   group (slack `5 * tol_mm`), retries the best two with the dense seed
   grid, and asks a deterministic greedy cover whether two or more
   surfaces cover disjoint vertex subsets of the group;
4. joins the dyn-127 graph-net residual and the part's H4 vertex count;
5. for a deterministic 24-group subset, re-runs the 4..20-control graph
   ladder and records the observed log-log error exponent and the
   empirical pole estimate.

A performance note that matters for phase 2: the shipped matcher
evaluates the full pole net and rebuilds `u_knot_vector`/`v_knot_vector`
on every evaluation.  On a 6,483-vertex group that is minutes of
projection.  The probe therefore wraps each decoded surface in a
read-only view with the knot vectors precomputed and patches
`surface_fit._evaluate_surface` with a local-support evaluator; the
evaluator is the same Cox-de Boor recurrence over the nonzero basis, and
`--selftest` pins it against the shipped `geometry.surface.evaluate`
within `1e-12` on a synthetic rational and non-rational net (real-surface
cross-checks differ by ≤ 9e-15 mm).  The matcher's coarse scan, Newton
loop, bbox gate and acceptance are untouched; only the evaluator backend
is local-support.  This is a probe optimization, not a production change.

Runtime: the 82-part classification ran in two foreground arms, one
part at a time, with the runtime JSONL outside the committed tree.
Parts 1-56 ran on the local host under `ulimit -Sv 4194304` (4 GiB) with
`--part-timeout-s 600`; parts 57-82 ran on the GCP build VM
(`cloud-build run`, no 4 GiB shell cap) with `--part-timeout-s 900` and
the corpus already approved at `$HOME/catpart-corpus`.  The 228 s-refine
no-closed-shell part (`f4a5df2a...`, 734 far groups) took 705 s on the
VM.  OCCT was not run; the corpus lock was not taken.

## 3. H1 -- decoded bytes exist but production never sees them

The H1 probe has three measured outcomes plus two negative scopes:

| H1 scope | groups | in-solid | meaning |
|---|---:|---:|---|
| `confirm` (H1a) | 137 | 137 | shipped matcher reproduces every vertex at ≤ `1e-3 mm` |
| `dense-confirm` (H1b) | 8 | 8 | shipped 8x8 grid misses, 24x24/48 confirms |
| `union-confirm` (H2) | 0 | 0 | no single surface, ≥ 2 decoded surfaces cover |
| `bbox-hit-unrelated` | 833 | 99 | a decoded bbox contains the group but no surface fits |
| `no-bbox-hit` | 350 | 346 | the part has bytes, none belongs to this group |
| `no-bytes` | 554 | 509 | the part decodes zero exact B-spline surfaces |

**H1a (confirmed).**  `137` groups are exact B-spline surfaces: the
shipped matcher confirms all unique vertices with a worst residual of
`0.000791414 mm` and a median of `7.32891e-07 mm`.  None of them is
`production_fitted` on the branch source (`production_fitted = 0` in
every row), so this is not census drift.  The mechanical blocker is
plain in the code path: `exact_step_emitter._emit_from_groups` calls
`refine_face_groups`, whose signature has no `decoded_surfaces`
parameter, while `surface_fit.fit_all_faces` has the exact ladder
(`match_decoded_bspline_group` before the generic net) and is not
called.  The decoder is already production code
(`decode_exact_surfaces`), and the matcher is already production code;
only the emitter call site is missing.  This is a **wiring gap**, not a
matcher defect.  The ticket's narrow H1 hypothesis ("the matcher does
not confirm -- bbox? Newton? other group?") is therefore **refuted for
H1a**: the matcher confirms.

**H1b (dense-seed confirmation).**  `8` groups are the same
surface behind a projection-seed deficit.  The coarse 8x8 grid reaches
`17.95 mm`; the 24x24/48 retry reaches
`6.33143e-05 mm`.  This is the ticket's "Newton 2D does not
converge" sub-hypothesis, confirmed for a small but real population.
It is not a tolerance issue: the gate is the same `1e-3 mm` in both
passes.

**H1c (bbox hit, surface unrelated).**  `833` groups have a
decoded surface whose control bbox contains the group, but neither the
shipped nor the dense projection reproduces it (coarse best median
`1.54286 mm`).  `5` of them are explained by the surface confirming an
**adjacent** group on a deterministic 96-point subset (the
`h1_neighbor_claimed` flag); the rest are overlapping bboxes without a
geometric match.  The count is dominated by the 734 outside-solid groups
of the no-closed-shell part (`f4a5df2a...`); only 99 of the 833 are
in-solid.  These rows are the ticket's "surface of another
group" sub-hypothesis, and they are a **negative** for H1: the bytes
exist in the file but not for this patch.

**H1 scope verdict.**  H1 is **probed** for every far group of every
sampled part: the decoder and matcher ran, and the negative scopes are
observed, not assumed.  The dominant actionable subset is H1a, with H1b
as a small seed-search follow-up.

## 4. H2 -- groups mixing more than one real surface

**`0` groups** are direct decoded-surface unions: no single decoded
surface covers every vertex, but a deterministic greedy cover of two or
more surfaces (each covering at least 10% of the vertices) does.  The
mechanism is a record that merged more than one real surface with no
sharp dihedral; a sub-split, not a new fit, is the right lever.

The broader H2 hypothesis ("record-merged indebido") is **refuted by
provenance** in the census: the 1,882 far groups are
`record-subsplit` `1631` and `record` `251`, with
**0 `record-merged`**, `n_components = 1` and
`n_split_components_15deg = 1` in every row.  The pipeline already split
every sharp internal dihedral; a remaining H2 can only be a smooth
two-surface record, which the decoded union probe is the only direct
test for.  For the `554` groups of parts with no decoded
bytes, H2 is **not ruled out** by tessellation alone (there is no second
surface to test against); those rows are classified by H3/H4 and the
limit is stated in §10.

## 5. H3 -- genuine freeform, no decoded confirmation

`941` groups remain after H1/H2/H4: no decoded surface confirms
them, and they are above the 11-vertex floor.  They split by the
dyn-127 graph-net residual joined from the census:

| H3 sub-family | groups | in-solid | evidence |
|---|---:|---:|---|
| `h3-freeform-net-close` (≤ 3x tol) | 35 | 32 | census residual |
| `h3-freeform-net-far` (> 3x tol) | 435 | 145 | census residual |
| `h3-freeform-net-unavailable` (net refused / not a graph) | 100 | 100 | census residual |
| `h3-freeform-below-net` (12..23 vertices) | 371 | 103 | measured vertices |

For the far band the median 20x20 residual is `58.7202x` the
gate (`298.266x` at p90).  The optimistic `O(c^-2)` pole
estimate is `49.6313` poles at the median, above the
production admissibility ceiling `floor(sqrt(n_points))` for
`469` of `941` H3 groups; the `35` close
groups are the only ones where a denser admissible net could plausibly
cross the gate, and none of them has a decoded surface.

The bounded ladder (`24` groups) measures the actual
decay instead of assuming it: the median observed exponent is
`2.20269567` (2.0 is the smooth `O(c^-2)` law) and the median
empirical pole estimate is `41.5372804`, consistent with the
inference.  This is the ticket's "how many vertices/poles would be
needed" answer: with the production evidence law, the estimated poles
are not admissible for the far band, so the graph net is not a lever
there.  It says nothing about a different approximation family
(T-spline, hierarchical B-spline, trimmed exact patch); that is out of
scope and unmeasured.

For the `no-bytes` rows the absence of a decoded surface is a measured
decoder result (empty tuple), not an assumption.  For the
`no-bbox-hit` rows the part has bytes but none covers the group; the
probe is also a real negative.

## 6. H4 -- underdetermined groups

`796` groups are in the H4 sub-family (median `7` points, `574`
in-solid).  The `h4_underdetermined` flag is **independent** of the
primary class: `820` far groups (`598` in-solid) have at most 11 unique
vertices, of which `796` are the H4 sub-family and `24` are H1a/H1b
exact decodes (so a decoded surface outranks the evidence floor).  The
`796` H4 groups are refused by construction: they are below the
evidence floor of torus/revolution (12), the graph net (24) and, for the
smallest, cone/sphere (8).  Relaxing the floor is exactly the false
positive cp-05 forbids; the correct lever for these is the emitter's
sliver absorption (dyn-45), not a new fit.

## 7. Sub-family table and what each label does not discriminate

| sub-family | groups | in-solid | evidence | does **not** discriminate |
|---|---:|---:|---|---|
| `h1-decoded-confirmed` | 137 | 137 | probed (shipped matcher) | whether `exact_solid` survives the merge/edge stages |
| `h1-decoded-dense-confirmed` | 8 | 8 | probed (dense retry) | whether the production path (which matches before the sharp split) needs the dense retry at all |
| `h2-mixed-decoded` | 0 | 0 | probed (union cover) | smooth two-surface merges in no-byte parts |
| `h4-underdetermined` | 796 | 574 | measured vertices | whether the group is a real surface |
| `h3-freeform-net-close` | 35 | 32 | census residual | whether a non-graph approximation would fit |
| `h3-freeform-net-far` | 435 | 145 | census residual | same |
| `h3-freeform-net-unavailable` | 100 | 100 | census residual | same |
| `h3-freeform-below-net` | 371 | 103 | measured vertices | same |
| `unknown-stale` | 0 | -- | unknown | a branch refine drift would show here |

## 8. Phase 2 design by sub-family

### 8.1 H1a + H1b -- wiring the existing decoded path (the only lever with measured reach)

**Files.** `scripts/triage/exact_step_emitter.py` (call site),
`src/catpart/brep/surface_fit.py` (optional seed retry and the
knot-vector/evaluator cost), `src/catpart/geometry/surface.py` (optional
per-surface knot-vector cache).  The decoder and the matcher already
exist; no new surface family and no threshold change.

**Algorithm (H1a).**  In `emit_exact_step`'s mmap block, decode once per
part (`decode_exact_surfaces(data)`, while the bytes are still mapped) and
thread the tuple through a new `decoded_surfaces` parameter of
`_emit_from_groups`; when it is non-empty, call
`surface_fit.fit_all_faces(points, closed_groups,
decoded_surfaces=decoded, tol_mm=1e-3, merge_cosurface=True)` instead of
`refine_face_groups`.  The emitter's `refine_face_groups` import becomes
`fit_all_faces` (or both, for the empty-decoded branch).  `fit_all_faces` already walks the same Occam
ladder (plane → cylinder → cone → sphere → torus → revolution →
decoded B-spline → generic graph net), runs the decoded matcher before
the sharp split, and keeps the same `_validated_surface` gate.  The
emitter's re-index and `exact_solid` path are unchanged.

**Algorithm (H1b).**  Only if the H1a path leaves a group whose decoded
bbox hit is rejected by the 8x8 matcher: retry the best two bbox-hit
surfaces with a 24x24 seed grid and the same 12-step Gauss-Newton loop
(or 48 steps if the 24x24 pass is still outside).  This is a
deterministic multi-start, not a tolerance change; it must run only
after the 8x8 pass rejects and only on bbox hits, with a per-part cap
(the probe's two-surface cap is the template).

**Guards.**  Fail-closed decoder (empty tuple on any malformed record);
same `tol_mm`, same `_validated_surface`, same cp-04/cp-05 guards; no
decoded acceptance before the simpler families (the ladder order); no
change to `same_sense`/winding; no change to merge compatibility; a
full-points verification before accepting a dense-retry match; a
per-part runtime cap (the dyn-127 300 s contract).

**Acceptance.**  Pre-registered and measured on the **same 82-part
cohort sample** plus the dyn-127 **160-part regression sample**:
`cohort_gained_exact >= 1` (target: the H1a/H1b parts that survive
`exact_solid`), `regression_lost == 0`; the full 530-part dyn-125
`exact_ok` set is the backup regression if the 160-part sample is
ambiguous.  Intermediate `fit_complete` is recorded but is **not** the
headline.  If every fit-complete part dies at `exact_solid`'s
`edge-spline-exceeded`/corner stage (the dyn-127 precedent), the ticket
stops after 2 attempts and documents the downstream blocker instead of
claiming a gain.  Runtime must stay within 300 s/part; the
`_DecodedView`/local-support evaluator work is the measured hint that
the current matcher is too slow on 6,000-vertex groups without it.

### 8.2 H2 -- sub-split by decoded coverage (conditional on a future H2 > 0)

**Files.** `src/catpart/brep/surface_fit.py` (a new split pass before
the decoded match), tests.  No emitter change if the split is inside
`fit_all_faces`.

**Algorithm.**  When a group's bbox-hit decoded surfaces do not
individually confirm but a greedy cover of ≥ 2 does, assign each triangle
to the surface that covers its vertices (tie-break by maximum cover,
then by decoded order), create `record-subsplit` components, and match
each component against its surface at the same `1e-3 mm` gate.  The
shared boundary is a coverage boundary, not a dihedral.

**Guards.**  Every triangle assigned exactly once; every component has
≥ 4 unique vertices; both surfaces confirm their component at the
unchanged gate; no co-surface merge of the new components; the split is
deterministic.  If the seam triggers `edge-spline-exceeded` in
`exact_solid`, the lever is negative (the dyn-127 note already measured
that a split seam is exactly what the downstream stage refuses).

**Acceptance.**  `cohort_gained_exact >= 1` on H2-bearing parts,
`regression_lost == 0`; otherwise stop after 2 attempts.  With
`0 = 0` in the current census this is not scheduled; it becomes
actionable only if a future census finds a decoded union.

### 8.3 H4 -- no fit lever

`796` groups are below the evidence floor.  The phase-2 route is the
emitter's sliver absorption (dyn-45) or leaving them refused; no fit
family is added, no floor is relaxed.  Acceptance: 0 exact losses and no
new false positives; no `exact_ok` gain is claimed from H4.

### 8.4 H3 -- stop after two bounded attempts

For `h3-freeform-net-close` (`35` groups), the only admissible
lever is a denser graph net **within** `control_count^2 <= n_points`;
the optimistic estimate says the far band is out of reach, but the close
band is the cheap test.  Attempt 1: walk the existing ladder to
`floor(sqrt(n_points))` on the close groups (no new family); if no group
crosses, stop.  Attempt 2 (only if attempt 1 crosses at least one): add
the tighter target ratio (`BSPLINE_SURFACE_TARGET_RATIO`) to the same
fit, still at `1e-3 mm`; if it does not cross, stop.  For
`h3-freeform-net-far`/`unavailable`/`below-net`, no attempt is
scheduled: the residual is geometric and the pole count is not
admissible.  Acceptance for any attempt: OCCT `exact_ok` gain + 0
regression; a fit-level gain alone is a documented negative, not a
ticket win.

## 9. Reproduction

The classification is built from the committed dyn-127 census; no corpus
binary, STEP or OCCT file is committed.  The two-arm measured run is
foreground, one part at a time, with the runtime JSONL outside the tree;
the VM arm is the heavy one and the local arm ran under 4 GiB:

```sh
# runtime only, never committed
RUN=.runtime/dyn-134
PYTHONPATH=src:scripts/triage .venv/bin/python \
  scripts/triage/dyn134_far_group_classifier.py \
  --sample 82 --ladder-limit 24 --part-timeout-s 600 --resume \
  --out-jsonl "$RUN/far-groups.jsonl"
# VM arm: same JSONL resumed, corpus at $HOME/catpart-corpus
cloud-build run -- 'PYTHONPATH=src:scripts/triage .venv/bin/python \
  scripts/triage/dyn134_far_group_classifier.py --sample 82 \
  --ladder-limit 24 --part-timeout-s 900 --resume \
  --corpus-root "$HOME/catpart-corpus" \
  --out-jsonl .runtime/dyn-134/far-groups.jsonl'
PYTHONPATH=src:scripts/triage .venv/bin/python \
  scripts/triage/dyn134_far_group_classifier.py \
  --build --parts-jsonl "$RUN/far-groups.jsonl"
PYTHONPATH=src:scripts/triage .venv/bin/python \
  scripts/triage/dyn134_far_group_classifier.py --check
PYTHONPATH=src:scripts/triage .venv/bin/python \
  scripts/triage/dyn134_far_group_classifier.py --selftest
```

The local arm did not need chunking at 4 GiB; the VM arm resumed the
same JSONL, so a spot reclaim never re-did a completed part.  If a part
times out, `--resume` retries it (only `analysis == ok` rows are skipped)
and the part row records the timeout.  OCCT was not run; the corpus lock was not
taken; held-out v1 was not opened and held-out v2 was never touched.

## 10. Limits

* The sample is all 82 far-bearing parts of the dyn-127 99-part sample;
  the dyn-127 sample is itself even-spaced over the 298-part cohort.  The
  counts are a census of this population, not a new full-`dev` headline.
* H3 residuals are joined from the dyn-127 census, measured on the
  pre-fix source.  The extended ladder is independent of the production
  cap (it walks `_fit_bspline_net` directly to 20), so the join is
  valid; the 24-group ladder re-measure is the empirical check.
* Dense-seed retries above 256 points are subset-first: a rejected
  subset is a lower bound on the full max (`h1_dense_points` records the
  projected count).  H1b confirmations re-project the full group.
* The local-support evaluator is a probe optimization; it is not
  proposed as a production change in this ticket, only as a measured
  runtime hint for phase 2.
* H2 is directly tested only where decoded bytes exist; a smooth
  two-surface merge in a no-byte part is unmeasured (recorded as an H3/H4
  limit, not as evidence against H2).
* No `exact_ok` gain is claimed: the corpus/OCCT run is phase 2, and the
  dyn-127 after-run is the reason the acceptance is `exact_ok`, not
  `fit_complete`.
