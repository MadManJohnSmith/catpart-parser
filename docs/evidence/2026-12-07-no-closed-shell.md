# Why decoded meshes have no closed shell, and what closes them (dyn-28, 2026-12-07)

Follow-up to the Issue #83 verdict (dyn-26,
`docs/evidence/2026-12-07-issue83-verdict.md`) and the wave-4 full-dev
run ([2026-12-07](2026-12-07-exact-step-wave4-dev-run.md)).  Those
measurements put `no-closed-shell` at 301 of 527 non-exported TR-1700
assignments and 359 of 1,381 `dev` parts, the largest structural
failure family.  This note diagnoses the decoded meshes, separates the
weldable seams from the genuine sheets/holes, implements the closure
steps the evidence supports, and reports the measured exact-valid
before/after on a re-run subset with a 60-part regression sample.

Data committed with this note:

* [`no-closed-shell-diag.csv`](data/no-closed-shell-diag.csv) — one row
  per diagnosed part: the source population, boundary-edge count and
  length, boundary-loop count and planarity, duplicate/T-junction
  counts, component/non-manifold/orientation metrics, the per-step
  closable flags, the final class and the closure steps.
* [`no-closed-shell-classes.csv`](data/no-closed-shell-classes.csv) —
  class counts (dev/TR-1700 split) and the measured fraction of each
  class that orientation, weld, T-junction resolution, planar capping
  or the full pipeline closes.
* [`no-closed-shell-before-after.csv`](data/no-closed-shell-before-after.csv)
  — closure-off / closure-on exact STEP status for every re-run part,
  including the 60 previously-exact regression rows.
* [`diag_no_closed_shell.py`](../../scripts/triage/diag_no_closed_shell.py)
  (`--selftest`, `--build-csvs`), the deterministic diagnosis and CSV
  builder;
  [`build_shell_closure_recheck.py`](../../scripts/triage/build_shell_closure_recheck.py)
  selects the re-run subset and joins the two runs.
* [`check_no_closed_shell_csvs.py`](../../scripts/triage/check_no_closed_shell_csvs.py)
  (`--selftest`, `--summary`) is the hygiene/arithmetic check;
  [`tests/test_no_closed_shell_csvs.py`](../../tests/test_no_closed_shell_csvs.py)
  runs it in CI and pins the committed counts.

Every prose number below is a cell or arithmetic over those three CSVs;
`check_no_closed_shell_csvs.py --summary` prints the same numbers.

## Scope and split hygiene

Only `dev` rows of `manifests/corpus-manifest.csv` and the local
TR-1700 snapshot (`~/.local/state/catpart-parser/w9-sub/…snapshot.20`)
were opened.  Held-out v1 was not read; held-out v2 was never touched,
and the runner's structural guard was not bypassed.  The TR-1700
population is the runtime dyn-26 `parts.jsonl`, not a committed corpus
listing; its raw JSONL and this run's raw JSONL live under
`~/.local/state/catpart-parser/coding-plan/runs/dyn-28/`, never in git.
CATIA binaries and generated STEP files are not committed.

## Population

The diagnosis covers `575` parts: `389` `dev` rows
whose wave-4 H1 band is `no_closed_shell` (359 no-closed-shell
refusals, 29 decoder export errors and the one wave-4 300 s timeout)
and `186` distinct TR-1700 CATParts whose dyn-26 export refused with
`no-closed-shell`.

The run used the mandated runner protocol:

```bash
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000; CARGO_BUILD_JOBS=2 PYTHONPATH=scripts/triage \
  .venv/bin/python scripts/triage/diag_no_closed_shell.py \
    --source all --batch-size 25 --part-timeout-s 300 --resume \
    --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-28/diag.jsonl'
```

One process at a time under the machine-wide lock, 8 GiB virtual
memory cap, batch 25, resume on, per-part 300 s cap.  The diagnosis
never fits surfaces or runs OCCT; it measures the decoded triangle
soup only.  Topology is unchanged by surface fitting (`refine_face_groups`
partitions groups and never drops or moves triangles), so the
`no-closed-shell` verdict is a property of the decoded mesh, not of the
later fit.

## Method: the closure steps

`src/catpart/brep/shell_closure.py` orchestrates four steps, in order,
all fail-closed:

1. **Orientation unification** — flip triangles inside each
   edge-connected component so manifold shared edges run in opposite
   directions, then flip any closed component with negative signed
   volume so it is outward-wound.  No coordinate changes.
2. **Boundary weld** — `weld_open_boundaries` (dyn-07): bit-exact then
   `tol_mm` vertex merges, manifold-validated, whole-cluster reverts.
3. **T-junction resolution** — when a boundary vertex lies on the
   interior of a boundary edge (distance `<= tol_mm`), split the edge at
   that existing vertex into two triangles.  No position is invented.
4. **Planar caps** — an open component with exactly one boundary loop
   that is a single planar polyline is closed by an ear-clipped cap
   using the loop vertices only.  Caps are opt-in, never on the
   production default, and are reported separately: a cap adds surface
   the decoded bytes did not carry.  The cap set is accepted only when
   the component becomes a closed, consistently oriented manifold with
   non-zero signed volume; a zero-thickness sheet caps to zero volume
   and is rejected.

The production emitter (`scripts/triage/exact_step_emitter.py`) applies
steps 1–3 by default before `refine_face_groups` /
`render_exact_solid_step`; the planar-cap step is behind the
`emit_exact_step_with_closure` entry point used only for the measured
re-run.  The OCCT metric (rules 1–3 in `exact_step_validate.py`) is
untouched.

## Root-cause classes

| class | total | dev | TR-1700 | orientation | weld | T-junction | planar cap | full pipeline |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| closed-not-oriented | 18 | 2 | 16 | 18 (100.0%) | 18 (100.0%) | 0 | 4 (22.2%) | 18 (100.0%) |
| weldable-crack | 84 | 80 | 4 | 0 | 28 (33.3%) | 0 | 0 | 28 (33.3%) |
| t-junction | 5 | 5 | 0 | 0 | 0 | 5 (100.0%) | 0 | 5 (100.0%) |
| planar-cap-hole | 99 | 20 | 79 | 0 | 0 | 0 | 99 (100.0%) | 99 (100.0%) |
| sheet-body-not-solid | 183 | 116 | 67 | 0 | 0 | 0 | 0 | 0 |
| open-nonplanar | 50 | 31 | 19 | 0 | 0 | 0 | 0 | 0 |
| decoder-empty-mesh | 104 | 103 | 1 | 0 | 0 | 0 | 0 | 0 |
| decode-failed | 32 | 32 | 0 | 0 | 0 | 0 | 0 | 0 |
| **total** | **575** | **389** | **186** | **—** | **—** | **—** | **—** | **150 (26.1%)** |

The class assignment is the first measured closure stage that produces
an emittable (outward-wound) closed component; a part that no stage
closes falls through to the structural class (`non-manifold`,
`sheet-body-not-solid`, `open-nonplanar`) or the decoder class
(`decode-failed`, `decoder-empty-mesh`, `decoder-face-group-loss`).
`closed-not-oriented`, `weldable-crack`, `t-junction` and
`planar-cap-hole` are the fixable classes; the rest are honest
negatives.

The intermediate closure columns overlap (the weld pipeline includes
orientation and the cap pipeline includes both), so only the
full-pipeline column is additive; the dash in the total row marks that.

Reading the table:

* **weldable-crack** — the largest mechanical family: duplicate
  boundary vertices (bit-exact or within `1e-4` mm) were stopping the
  shell partition.  Orientation+weld closes `28` of
  `84` such parts.
* **t-junction** — a boundary vertex sits on another boundary edge.
  The split step closes `5` of `5`.
* **closed-not-oriented** — the edge manifold is already closed but
  the winding is inconsistent or inward; orientation alone closes
  `18` of `18`.
* **planar-cap-hole** — a single planar boundary loop with non-zero
  capped volume.  Caps close `99` of `99` topologically; the exact
  re-run below shows that only `6` become exact, so they are listed
  separately and are not a production default.
* **non-manifold** — **zero** of the 575 parts has an edge with more
  than two triangle uses (the diag column maximum is 2 uses).  The
  class is therefore absent from the table; non-manifold splitting was
  not needed and is not claimed.  The synthetic fin test pins the
  fail-closed behaviour (a fin stays open and the input is returned).
* **sheet-body-not-solid** — free-boundary surface bodies with no
  weldable/T-junction seam and no single planar cap; they are honestly
  not solids.  `183` parts (`31.8%` of the
  population).
* **open-nonplanar** — a boundary loop that is not weldable and not a
  single planar polyline (multi-loop holes, tubes, non-planar rims).
  Inventing a cap here would fabricate geometry; they stay negatives.
* **decoder-\*** — `decode-failed` (unreadable store or a 300 s
  diagnosis timeout) has 32 rows: 29 decoder export errors plus 3
  timeouts (the wave-4 190 MB timeout and two closure-analysis
  timeouts on very large meshes).  `decoder-empty-mesh` (no triangles)
  has 104 rows.  Both are decoder coverage, not closure;
  `decoder-face-group-loss` (groups carry fewer triangles than the
  part total) was `0` parts; every part's face groups carry every
  triangle, so no decoder face-group loss was measured.

## Planar caps, reported separately

99 parts (20 dev, 79 TR-1700) were topologically closed by a single-planar-loop cap.  In the exact re-run, 6 of those 99 became exact, 15 then refused `unfitted-faces`, and 78 failed rule 3 (relative volume errors up to about 1.0).  The cap step therefore is **not** adopted in the production default; it remains the separately measured `emit_exact_step_with_closure` arm.

Caps were enabled only in the `emit_exact_step_with_closure` re-run
arm.  A cap is accepted only for a **single planar boundary loop**; a
two-loop tube/annulus is not capped because capping both ends would
fabricate a solid from a surface body.  The production default leaves
caps off; the re-run reports what the cap step would add.

## Before/after exact STEP re-run

The re-run subset is `220` parts: every diagnosed part whose
full pipeline closes (`150`), a deterministic sample of
`10` honest negatives, and `60` previously-exact `dev`
parts as the mandated regression sample.  Both arms use the real
emitter and the untouched OCCT metric, with the same runner protocol as
the diagnosis (one process at a time under the lock, batch 25,
per-part 300 s, resume).  The before arm is
`exact_step_emitter:emit_exact_step_before` (closure off); the after
arm is `exact_step_emitter:emit_exact_step_with_closure` (steps 1–4).

| status | before | after |
|---|---:|---:|
| exact_ok | `60` | `76` |
| emitter_refused | `160` | `62` |
| validation_failed | `0` | `82` |
| error | `0` | `0` |

Gained: `16`; regressed: `0`.  The 60-part
regression sample stayed exact: `60/60`.

| class | re-run | gained | exact_ok | emitter_refused | validation_failed |
|---|---:|---:|---:|---:|---:|
| previously-exact | 60 | 0 | 60 | 0 | 0 |
| closed-not-oriented | 18 | 7 | 7 | 7 | 4 |
| weldable-crack | 28 | 3 | 3 | 25 | 0 |
| t-junction | 5 | 0 | 0 | 5 | 0 |
| planar-cap-hole | 99 | 6 | 6 | 15 | 78 |
| sheet-body-not-solid | 7 | 0 | 0 | 7 | 0 |
| open-nonplanar | 3 | 0 | 0 | 3 | 0 |
| **total** | **220** | **16** | **76** | **62** | **82** |

The key honest result is the **next gate**, not the closure count:
most closed parts reach `unfitted-faces` (the emitter supports
`PLANE` and `CYLINDRICAL_SURFACE` only) before they can reach
`render_exact_solid_step`.  Closing the shell is necessary but not
sufficient for an exact solid.  The cap-only gains are reported
separately so they are not folded into the production default.

## Full-dev estimate

The re-run covers every one of the 55 closable dev parts (and all 60 regression rows), so the dev gain is measured, not extrapolated: **+7 dev exact** with the planar-cap arm and **+3 dev exact** with the production-safe steps (orientation + weld + T-junction, caps off).  From the committed wave-4 all-dev **409/1,381** that is **416/1,381 (30.12%)** with caps and **412/1,381 (29.83%)** with the production default.  The extra 4 dev cap gains are not adopted because 78 of the 99 cap parts fail rule 3.  The topology upper bound for the `no_closed_shell` dev band is the 55 closable parts; the other 334 band parts are 103 empty meshes, 116 sheets, 31 non-planar open shells, 32 decoder failures and 52 cracks the weld cannot close, and have no shell to close.  For TR-1700 the re-run measured **+9 exact on 100 rows** (7 orientation, 2 caps); this is an exact-STEP subset result, not an Issue #83 face-fidelity re-run.

## Honest negatives and what is not measured

* No part in the measured population had a non-manifold edge (max
  triangle uses = 2 for every edge); the non-manifold class is empty.
  The synthetic fin negative pins the fail-closed behaviour.
* Thin single-layer sheets, tubes and non-planar rims stay
  `sheet-body-not-solid` / `open-nonplanar`; no triangles are invented
  to cap them.
* Planar caps are the only step that adds surface; every cap is
  opt-in and listed in the separate section above.
* The emitter still supports `PLANE` and `CYLINDRICAL_SURFACE` only;
  this ticket does not add quadric/B-spline surfaces, so a closed shell
  with an unfitted face remains non-exact.
* Held-out v1/v2 were not opened; the full 1,436-part metric
  population is not claimed.
* The TR-1700 population is a local snapshot outside the committed
  corpus; the re-run rows are identified by file sha256 and the stem is
  preserved in the path column.

## Reproduction

```bash
# 1. diagnosis (raw JSONL outside git)
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000; CARGO_BUILD_JOBS=2 \
  .venv/bin/python scripts/triage/diag_no_closed_shell.py \
    --source all --batch-size 25 --part-timeout-s 300 --resume \
    --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-28/diag.jsonl'
.venv/bin/python scripts/triage/diag_no_closed_shell.py --build-csvs \
  --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-28/diag.jsonl

# 2. re-run selection and the two exact arms
.venv/bin/python scripts/triage/build_shell_closure_recheck.py --select
# (before and after commands recorded in the runtime log)
.venv/bin/python scripts/triage/build_shell_closure_recheck.py --build \
  --before-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-28/before.jsonl \
  --after-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-28/after.jsonl

# 3. hygiene
.venv/bin/python scripts/triage/check_no_closed_shell_csvs.py --selftest
.venv/bin/python scripts/triage/check_no_closed_shell_csvs.py --summary
.venv/bin/pytest tests/test_shell_closure.py tests/test_no_closed_shell_csvs.py -q
```

## State

`Closure is measurable and safe (0 regressions) but is not the dominant exact-STEP lever.  150 of 575 `no-closed-shell` parts close topologically; only 16 of the 220 re-run parts become exact.  The majority of the population is empty meshes (104) or genuine sheet / non-planar open surfaces (233); the fixable classes are 206 parts.  The production-safe steps add 3 dev exact parts; planar caps add 4 more but fail rule 3 on 78 of 99 cap parts, so they stay off by default.  The next gate is surface support (`unfitted-faces` 50 after closure), not shell closure.`
