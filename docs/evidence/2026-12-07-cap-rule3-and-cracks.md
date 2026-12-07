# Why capped shells fail rule 3, and why the crack weld cannot be widened (dyn-39, 2026-12-07)

Follow-up to the dyn-28 no-closed-shell diagnosis
([2026-12-07](2026-12-07-no-closed-shell.md)) and the wave-5 full-dev run
([2026-12-07](2026-12-07-exact-step-wave5-dev-run.md)).  dyn-28 closed
`150` of `575` no-closed-shell parts topologically, but of the `99`
single-planar-loop caps only `6` became exact: `78` failed rule 3 in the
cp-00 metric.  The same note left `56` of `84` weldable-crack parts
unclosed.  This note measures both families, implements the one fix the
measurement supports, and reports the rest as honest negatives.

Data committed with this note:

* [`cap-rule3-diag.csv`](data/cap-rule3-diag.csv) -- one row per measured
  cap part: outcome, cap area/share, capped volume before/after,
  effective thickness, planarity residual, through-vertices, remaining
  open components, the safe gates and the joined OCCT/mesh volumes.
* [`cap-rule3-classes.csv`](data/cap-rule3-classes.csv) -- class counts
  and the gate-admitted fraction per class.
* [`crack-weld-diag.csv`](data/crack-weld-diag.csv) -- one row per
  non-closable weldable-crack part: weld counters, residual gap
  distribution, forced-merge damage, T-junction probe distances,
  coordinate scale/float32 ULP and the safety cap.
* [`cap-crack-before-after.csv`](data/cap-crack-before-after.csv) -- the
  fresh re-run before/after exact-STEP status for the `78` cap shells,
  the `56` cracks and the `60`-part previously-exact regression sample.
* [`diag_cap_rule3.py`](../../scripts/triage/diag_cap_rule3.py)
  (`--select`, run mode, `--build-csvs`, `--build-before-after`,
  `--selftest`) is the deterministic diagnosis and CSV builder;
  [`check_cap_crack_csvs.py`](../../scripts/triage/check_cap_crack_csvs.py)
  (`--selftest`, `--summary`) is the hygiene/arithmetic check and
  [`tests/test_cap_crack_csvs.py`](../../tests/test_cap_crack_csvs.py)
  runs it in CI.  [`tests/test_shell_closure_round2.py`](../../tests/test_shell_closure_round2.py)
  pins the implemented gate and the weld decision synthetically.

Every prose number below is a cell or arithmetic over those four CSVs;
`check_cap_crack_csvs.py --summary` prints the same numbers.

## Scope and split hygiene

Only `dev` rows of the committed dyn-28 population and the local TR-1700
snapshot were opened.  Held-out v1 and v2 were not read; the runner's
structural guard was not bypassed.  The CATIA binaries and generated STEP
files are never committed; the raw JSONL of this ticket lives under
`~/.local/state/catpart-parser/coding-plan/runs/dyn-39/`.

The measured populations are the committed ones: the `99` cap-hole rows
of the dyn-28 before/after CSV and the `56` `weldable-crack` rows with
`closable=0` of the dyn-28 diagnosis CSV.  Because the decoder improved
after dyn-28 (wave-5 merges), both arms are re-run fresh on this tree
instead of trusting the old statuses: the `before` arm is this tree
before the change, the `after` arm after it.

## Cap diagnosis: the cap is not the failing geometry -- the rest of the mesh is

`cap-rule3-classes.csv` splits the `99` measured cap parts:

| class | count | dev | TR-1700 | exact after | rule 3 failed | gate admitted |
|---|---:|---:|---:|---:|---:|---:|
| exact | 6 | 4 | 2 | 6 | 0 | 6 |
| unfitted-faces | 15 | 11 | 4 | 0 | 0 | 5 |
| cap-opens-remain | 77 | 5 | 72 | 0 | 77 | 0 |
| near-miss-volume | 1 | 0 | 1 | 0 | 1 | 1 |

The answer to "why do the caps fail rule 3" is the `cap-opens-remain`
row, not the cap geometry:

* In `77` of the `78` failing parts the cap closed one component while
  other components stayed open (`open_components_after` median `1`, max
  `43`).  Rule 3 compares the *whole mesh* signed volume and *every*
  tessellation vertex against the emitted solid, so leftover open
  geometry makes the volume error and the `max_vertex_dist_mm` check
  meaningless no matter how correct the cap is.  In the six exact cap
  parts no component is open after capping (max `0`).
* The cap loop itself is usually planar: `9` of the `78` exceed the
  float32 planarity tolerance, the worst at `0.569031449` of the
  component diagonal.  The old `1e-5 * diagonal` tolerance admitted
  exactly those.
* One of the `78` has cap vertices passing through existing geometry
  (`1372` vertices); one has a sheet-like capped volume
  (`cap_volume_ratio` `1.79281573e-08`).  Both are already refused by the
  open-component class; the six exact parts measure through-vertices `0`
  and a `cap_volume_ratio` of at least `0.195044689`.
* The one admitted cap that still fails rule 3 is a near miss:
  `rel_volume_err` `2.37483167e-06` against the `1e-06` all-planar
  tolerance, `max_vertex_dist_mm` `3.48224603e-05` (passing the `1e-3`
  distance rule), `cap_volume_ratio` `6.27086906`, `cap_area_share`
  `0.0464625121`.  Its metrics are inside the exact-cap ranges, so no
  mesh-side predicate rejects it without also rejecting exact caps; it is
  documented, not gated.

## Crack diagnosis: the weld is blocked by topology or by real openings, not by tolerance

`crack-weld-diag.csv` measures the `56` parts:

| class | count | what it means |
|---|---:|---|
| closed-by-default | 7 | already closed by the current weld (decoder drift, not a dyn-39 gain) |
| gap-beyond-safety-cap | 25 | closest residual seam is farther than the safety cap |
| weld-noop-manifold | 8 | a bit-exact merge set exists but creates a non-manifold edge |
| weld-noop-pinch | 12 | a bit-exact merge set exists but creates a pinched vertex |
| exact-duplicates-remain | 4 | bit-exact neighbours remain with no forced-merge damage |

* No part has a residual gap inside the safety cap
  (`gap-within-safety-cap` is empty).  The tightest `gap-beyond-safety-cap`
  part measures `0.0433135056` mm, the median `2.14710296` mm and the
  maximum `94182.1299` mm against a `0.01` mm safety cap -- three orders
  of magnitude above it at best.
* For `24` parts the merge candidates are bit-exact (`residual_gap_min_mm`
  `0`): more tolerance cannot help, because the validator is protecting
  against a non-manifold edge or a pinched vertex, not against distance.
* Hanging vertices do exist -- `19` parts have one within `1e-2` mm and
  `14` within `1e-3` mm (`t_junction_within_1e2` / `t_junction_within_1e3`)
  -- but splitting them does not close a shell whose remaining gap is
  either zero-but-rejected or beyond the cap.
* Mixed scale is real: the largest `float32_ulp_mm` is `0.0166893005`,
  above the `0.01` mm safety cap.  At `140000` mm coordinates the stored
  coordinates cannot be closer than that ULP, so a tolerance below it is
  not meaningful; this is an argument *against* scaling the tolerance
  blindly, not for it.

## What was implemented

Only `src/catpart/brep/shell_closure.py` changed.  Inside the planar-cap
step (still opt-in, `allow_planar_caps=False` by default):

1. **Planarity gate** -- the loop residual must be within
   `max(tol_mm, 4 * 2**-23 * diagonal)` (four float32 ULPs) instead of
   `max(tol_mm, 1e-5 * diagonal)`.
2. **Volume-sanity gate** -- `|V| / A**1.5 >= 1e-6` on the capped
   component, so a capped sheet is refused.
3. **All-components-closed gate** -- every component must be closed and
   consistently wound after capping, otherwise no cap is applied
   (fail-closed, the weld/orient result is kept).
4. **Through-geometry gate** -- no non-loop component vertex may lie on
   the cap plane inside the cap polygon.  It runs only after gate 3, so
   its quadratic cost is paid at most once per part.

No weld tolerance change was made: the measurement has no part inside a
defensible cap, and `24` parts are blocked by topology rather than
distance.

## Re-run

Fresh corpus-runner runs on this tree, production emitter for the cracks
and the regression sample, the cap arm for the cap shells (a cap can only
be measured with caps enabled), `300` s per part, batch `5`, chunks of at
most `40` parts.  `cap-crack-before-after.csv` is the join:

| cohort | arm | parts | before | after |
|---|---|---:|---|---|
| planar-cap-hole | cap-arm | 78 | validation_failed 78 | emitter_refused 77, validation_failed 1 |
| weldable-crack | production | 56 | emitter_refused 53, error 3 | emitter_refused 53, error 3 |
| previously-exact | production | 60 | exact_ok 60 | exact_ok 60 |

Exact-valid: `60 -> 60` of `194`; gained `0`, regressed `0`.  The `77`
cap refusals are `no-closed-shell` (the gate rejected the cap) and the one
remaining validation failure is the near miss above.  The `3` crack
`error` rows are `timeout: emitter exceeded 300s` in both arms (the
largest meshes); they are unchanged by this ticket and are reported, not
hidden.  The `7` closed-by-default cracks still refuse on surface support
(`unfitted-faces`) in the production arm, so they add no exact part.

## Adoption decision

The gate is **adopt-by-default inside the cap arm** and the cap arm stays
**opt-in**: it keeps all `6` exact cap parts, removes `77` of the `78`
rule-3 cap failures, and adds no new exact part (so it is not a reason to
turn caps on in production).  The production default is unchanged; the
regression sample is `60/60` exact.

## Honest negatives

* Caps add surface the bytes did not carry; the gate makes them safe but
  does not make them productive: `0` gained exact parts.
* The one admitted near-miss cap still fails rule 3 by
  `2.37483167e-06` vs `1e-06`; no measured predicate separates it from
  the six exact caps.
* The crack weld was not widened.  `0` of `56` parts had a residual gap
  inside the `0.01` mm cap; `24` are topology-blocked at gap `0`.
* `3` crack parts time out at the mandated `300` s; they are not measured.
* The `6` exact cap reference rows keep their outcome from the committed
  dyn-28 CSV; their gate metrics are from the current decode and their
  OCCT columns are empty in `cap-rule3-diag.csv`.
* Held-out v1/v2 were not opened; the full metric population is not
  claimed.

## Reproduction

```bash
# selection manifests
.venv/bin/python scripts/triage/diag_cap_rule3.py --select
# diagnosis (chunks of at most 40; raw JSONL outside git)
ulimit -Sv 8000000
.venv/bin/python scripts/triage/diag_cap_rule3.py --kind caps   --offset 0 --limit 40 --resume
.venv/bin/python scripts/triage/diag_cap_rule3.py --kind cracks --offset 0 --limit 40 --resume
# CSVs
.venv/bin/python scripts/triage/diag_cap_rule3.py --build-csvs
.venv/bin/python scripts/triage/diag_cap_rule3.py --build-before-after
# hygiene
.venv/bin/python scripts/triage/check_cap_crack_csvs.py --selftest
.venv/bin/python scripts/triage/check_cap_crack_csvs.py --summary
.venv/bin/pytest tests/test_shell_closure.py tests/test_shell_closure_round2.py tests/test_cap_crack_csvs.py -q
```

## State

`Cap gate adopted inside the opt-in cap arm: 6 exact caps kept, 77 of 78 rule-3 cap failures removed, 0 regressions, 0 gains.  Weld widening rejected: 0 of 56 cracks have a residual gap inside the 0.01 mm safety cap and 24 are topology-blocked at gap 0.  The 3 crack timeouts and the 1 near-miss cap are reported as honest negatives.`
