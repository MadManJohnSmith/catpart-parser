# dyn-74: caps that close every planar loop (cap-opens-remain root cause)

Branch: `fleet/dyn-74-cap-opens-root-cause`
Base: `1b4b844138814686361032e82fe3d9ef43aa60a0` (`main` after dyn-73)

This note closes the root cause behind the dyn-39 `cap-opens-remain`
class.  The planar-cap step only considered an open component with
exactly **one** boundary loop; a component with two or more planar loops
was skipped, the whole-part gate then refused the entire cap set, and
the part stayed `no-closed-shell`.  The measured fix caps every planar
loop of a component.  On a pre-registered 51-part `dev` cohort the
exact-valid count moves **3 -> 15 (gained 12, regressed 0)**; the cap
arm stays opt-in and the production emitter default is untouched.

Data committed with this note:

* [`dyn-74-cap-opens-before-after.csv`](data/dyn-74-cap-opens-before-after.csv)
  -- one row per cohort part: committed dyn-28 cause class, before/after
  runner status and refusal, rule-3 volume/vertex metrics, change flags.
* [`dyn-74-cap-opens-summary.csv`](data/dyn-74-cap-opens-summary.csv)
  -- the cohort aggregates and the per-class exact counts.
* [`build_dyn74_cap_open_csvs.py`](../../scripts/triage/build_dyn74_cap_open_csvs.py)
  (`--selftest`) -- deterministic join of the two runner JSONLs; refuses
  a run that misses a cohort part or adds one outside it.
* [`check_dyn74_cap_open_csvs.py`](../../scripts/triage/check_dyn74_cap_open_csvs.py)
  (`--selftest`, `--summary`) -- width/cohort/flag/arithmetic check,
  wired into `scripts/check.sh`;
  [`tests/test_dyn74_cap_open_csvs.py`](../../tests/test_dyn74_cap_open_csvs.py)
  runs it in CI.

Every prose figure below is a cell or arithmetic over those two CSVs;
`check_dyn74_cap_open_csvs.py --summary` prints the same aggregates.

## Scope and split hygiene

Only `split == dev` rows were opened.  Held-out v1 and v2 were not
touched; the runner's structural guard was not bypassed.  CATIA
binaries and emitted STEP files are not committed; the raw JSONL of this
ticket lives outside the repository.

The cohort is pre-registered by the committed dyn-28 diagnosis
([`no-closed-shell-diag.csv`](data/no-closed-shell-diag.csv)): every
`dev` row with at least one open component and **no** non-planar
boundary loop (`open_components > 0`, `nonplanar_loops == 0`).  That is
the population a planar-cap pass can act on; parts with non-planar
boundary loops are outside it by construction.  Both arms are fresh
runs on this tree: the `before` arm is the same tree with only the
one-line guard restored, the `after` arm is this branch.  Both arms use
the cap emitter (`exact_step_emitter:emit_exact_step_with_closure`), the
OCCT rule-1/2/3 validator and the same flags:

```bash
flock /tmp/catpart-corpus-run.lock bash -c '
  ulimit -Sv 8000000
  PYTHONPATH=<tree>/src:<tree>/scripts/triage \
  .venv/bin/python scripts/triage/exact_step_corpus_run.py \
    --manifest runs/dyn-74/cohort-manifest.csv \
    --corpus-root /home/alan/dev/catpart-corpus --split dev \
    --batch-size 5 --part-timeout-s 300 --resume \
    --out-jsonl runs/dyn-74/<arm>.jsonl \
    --emitter exact_step_emitter:emit_exact_step_with_closure \
    --occ-python ~/.local/share/catpart-occ/bin/python'
```

`systemd-run --user` is unavailable on this host/namespace, so the
documented `flock` + `ulimit -Sv` fallback was used (as in the dyn-39
cap arm).  One corpus process at a time; no overlap.

## Root cause

`shell_closure._cap_open_components` walked each open component's
boundary loops and skipped every component with `len(loops) != 1`
("two-loop tubes and annuli are surface bodies").  Two measured shapes
fall in that bucket and are not sheet bodies:

* a box missing two opposite faces has one component with two planar
  loops;
* a tube missing both end disks has one component with two planar
  loops.

The dyn-39 gate accepts a cap set only when *every* component is closed
afterwards (the cp-00 metric compares the whole mesh volume and every
mesh vertex against the emitted solid).  So skipping the multi-loop
component rejected the whole cap set, even when the other components
were capped correctly.  This is exactly the `cap-opens-remain` pattern:
the cap closes one component, another stays open.  The dyn-67 census
shows the same shape on the two `MD-Compart-02A-mtu` battery parts (42
boundary edges, 8 planar loops, 3 open components, no non-manifold
edges, no duplicate vertices, no T-junctions).

## What changed

Only `src/catpart/brep/shell_closure.py` changed:

1. The single-loop guard was removed.  Every boundary loop of an open
   component is now capped, and one `FaceGroup` / `PlanarCap` is emitted
   per loop.
2. The existing per-component checks still decide the component as a
   whole: every loop must fit a plane within the float32-ULP tolerance,
   every loop must triangulate, the capped component must have exactly
   two opposite edge uses, and the capped volume must not be a sheet.
3. The existing whole-part gates are unchanged: every component must be
   closed and consistently wound after capping, and no cap may pass
   through a non-loop vertex of its component.  The volume gate refuses
   a flat annulus (its two caps enclose zero volume); the
   through-geometry gate refuses a hollow pipe because an inner loop
   lies inside the outer cap polygon.  A component with one non-planar
   loop is refused entirely (capping only the planar end would leave it
   open).

The production default is unchanged: `close_shells(allow_planar_caps=False)`
never enters the cap step, so the production emitter, the TR-1700
fidelity matcher and its inputs are byte-identical.  The cap arm remains
opt-in, as adopted in dyn-39.

## Measurement

The cohort has 51 parts.  Before the fix: 3 `exact_ok` and 48
`emitter_refused`.  After: **15 `exact_ok`**, 35 `emitter_refused` and 1
`validation_failed`.  The exact identity closes:
`15 = 3 + 12 - 0`.

| status | before | after |
|---|---:|---:|
| `exact_ok` | 3 | 15 |
| `emitter_refused` | 48 | 35 |
| `validation_failed` | 0 | 1 |
| `error` | 0 | 0 |

By committed dyn-28 cause class (`exact_before -> exact_after`):

| class | cohort | exact before | exact after |
|---|---:|---:|---:|
| `open-nonplanar` | 31 | 0 | 9 |
| `planar-cap-hole` | 15 | 3 | 6 |
| `weldable-crack` | 3 | 0 | 0 |
| `closed-not-oriented` | 1 | 0 | 0 |
| `t-junction` | 1 | 0 | 0 |

The 12 gained parts and their rule-3 metrics are the `gained=1` rows of
the per-part CSV.  The 9 `open-nonplanar` gains are multi-loop
components on the `dev` corpus (holder, PCB and aileron parts), not the
TR-1700 battery parts; the fix is shape-based, not product-based.

## Honest negatives

* **The official all-dev production count does not move.**  The cap arm
  is opt-in; `emit_exact_step` keeps `planar_caps=False`, so the wave-5
  production metric is unchanged by construction.  The measured
  `3 -> 15` is the cap-emitter cohort, not a new all-dev headline.
  Turning caps on globally would change TR-1700 exports and was
  explicitly out of scope for this ticket.
* **One part moved from `emitter_refused` to `validation_failed`**:
  `corpus/SSadayuki/B31CAADoc/online/CAAScdAniUseCases/samples/FlangeForVirtualUsage.CATPart`
  (`gained=0`, `changed=1`).  Its caps close the mesh (the runner reaches
  rule 3 instead of `no-closed-shell`), but the emitted solid misses the
  capped mesh by `max_vertex_dist_mm = 7.376825340487969` (rule-3
  distance tolerance `0.001` mm); the relative volume error
  `0.004493660857163409` is inside the declared `0.014956325512847299`
  chord tolerance.  It is a net-neutral class change, not a lost exact
  part, and it is reported rather than gated.
* **The dyn-39 `diag_cap_rule3.py` gate columns are historical.**  Its
  `analyse_cap` candidate walk still assumes one loop per component, so
  its `gate_planar`/`gate_through`/`gate_admitted` columns are not
  authoritative for multi-loop parts.  This ticket's evidence is the
  corpus runner's OCCT status, not those columns; the dyn-39 CSVs were
  not rebuilt.
* The battery-band parts from dyn-67 are TR-1700 products and are
  outside this `dev` cohort; this note does not claim a TR-1700
  fidelity change.

## Verification

`tests/test_shell_closure_round2.py` pins the new behaviour
synthetically (no corpus, no OCCT): a two-loop tube is capped on both
loops and admitted; a flat annulus is rejected; a component with one
non-planar loop gets no partial cap; a two-loop tube still requires
every other component to be closed.  `tests/test_dyn74_cap_open_csvs.py`
pins the committed numbers and the checker.  `scripts/check.sh` runs
the checker with the other evidence families, ruff, the full pytest
suite and the cargo/wasm steps.

## Artifacts

| file | content |
| --- | --- |
| `docs/evidence/data/dyn-74-cap-opens-before-after.csv` | 51 cohort rows, before/after status, refusals, rule-3 metrics |
| `docs/evidence/data/dyn-74-cap-opens-summary.csv` | cohort, status and per-class aggregates |
| `scripts/triage/build_dyn74_cap_open_csvs.py` | deterministic JSONL -> CSV builder + selftest |
| `scripts/triage/check_dyn74_cap_open_csvs.py` | cohort/width/flag/arithmetic checker + selftest |
| `tests/test_dyn74_cap_open_csvs.py` | CI pin of the committed numbers |
| `tests/test_shell_closure_round2.py` | synthetic multi-loop cap tests |
| `src/catpart/brep/shell_closure.py` | the bounded cap-loop correction |
