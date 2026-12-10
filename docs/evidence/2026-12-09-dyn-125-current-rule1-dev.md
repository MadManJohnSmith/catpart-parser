# dyn-125: provisional full Dev exact STEP under the current Rule 1 contract (2026-12-09)

Provisional first full-`dev` measurement of the pre-registered exact-SOLID metric
([plan §1](../agents/exact-step-coding-plan-2026-12-06.md)) after the
dyn-121 Rule 1 eligibility correction ([#189](https://github.com/MadManJohnSmith/catpart-parser/pull/189))
and the dyn-123 signed-volume fix ([#188](https://github.com/MadManJohnSmith/catpart-parser/pull/188)).
It resumes a prior stopped attempt at 184 flushed rows instead of
restarting the corpus.

Measured source: `main` at **ced22e25df94f37d3b01c6a044dd4bd94c140c42**
(`ced22e2`, clean at launch; the evidence commits in this branch are not
part of the measured source).

Data committed with this note:

* [`dyn-125-dev-parts.csv`](data/dyn-125-dev-parts.csv) -- one row per
  `dev` part (1,381 rows): status, primary cause, OCCT statuses, solid and
  face counts, the emitter-declared surface and provenance mix, volume /
  mesh-volume / relative error / max vertex distance, timings, RSS,
  refusal, `magic_ok`, the wave-5 status/cause cells and the payload path.
* [`dyn-125-dev-taxonomy.csv`](data/dyn-125-dev-taxonomy.csv) --
  `status,primary_cause,count,pct,sample_part_ids`, recomputed from the
  parts.
* [`dyn-125-dev-summary.csv`](data/dyn-125-dev-summary.csv) -- the
  denominator table (all dev, census closed-shell population, 477-part
  pilot slice, every cp-03 fidelity band, the unclassified decoded-ok and
  export-error split, open-shell rescue candidates, `magic_ok=no`) with
  the wave-5 comparison cells and an explicit observational-only
  comparability cell.
* [`dyn-125-vs-wave5.csv`](data/dyn-125-vs-wave5.csv) -- one row per part
  with the wave-5 and dyn-125 status/cause and the movement label.
* [`dyn-125-volume-strata.csv`](data/dyn-125-volume-strata.csv) -- the
  recorded Rule 3 relative-volume-error strata over the exact rows.
* [`dyn-125-run-config.csv`](data/dyn-125-run-config.csv) -- the run
  provenance: source SHA and dirty state, argv, emitter and validator
  mode, OCP version, manifest and JSONL hashes, batch/timeout/resume,
  memory cap, lock, start/end/wall, and the inferred-provenance note.
* [`scripts/triage/build_exact_step_dyn125_csvs.py`](../../scripts/triage/build_exact_step_dyn125_csvs.py)
  -- deterministic builder from the runtime JSONL.
* [`scripts/triage/check_exact_step_dyn125_csvs.py`](../../scripts/triage/check_exact_step_dyn125_csvs.py)
  (`--selftest`, `--summary`) --
  [`tests/test_exact_step_dyn125_csvs.py`](../../tests/test_exact_step_dyn125_csvs.py)
  is the CI-safe test; the checker is wired into `scripts/check.sh`.

Every figure below is a cell or arithmetic over those committed CSVs;
`check_exact_step_dyn125_csvs.py --summary` prints the same numbers.

## Run contract

The documented runner was used with the production tuple emitter and the
authoritative metric. The exact command is the `argv` cell of the
run-config CSV; the settings that matter:

* `--split dev --manifest manifests/corpus-manifest.csv`, all 1,381
  `dev` `kind=part` rows, including the four `magic_ok=no` rows, the 29
  census export errors and every refusal/error in the denominator.
* `--batch-size 25 --part-timeout-s 300 --resume`, one process under
  `/tmp/catpart-corpus-run.lock`, `ulimit -Sv 8388608` (8 GiB).
* `--emitter exact_step_emitter:emit_exact_step` -- a tuple emitter
  returning the export plus vertices and triangles, so Rule 3 is
  measured on every `exact_ok`.
* The validator resolved to
  `exact_step_validate.validate_exact_step` with
  `catpart.brep.exact_types` importable; the runner's weaker fallback
  metric was **not** used (`fallback_used=no` in the run-config CSV).
* OCP 8.0.1.1 at `~/.local/share/catpart-occ/bin/python`.

`exact_ok` here means Rule 1 **and** Rule 2 **and** Rule 3 **and** no
refusal. Rule 2's gate is at least one valid solid, not exactly one.
The surface and provenance counts are the emitter's declaration, not a
re-analysis of the emitted STEP.

## Resume provenance

The prior stopped attempt had 184 rows. Before resuming, the prefix was
validated as 184 unique IDs, an exact prefix of the manifest `dev` part
order, with every payload path equal to the manifest `local_path` and
every row tagged `dev`; it contained two recorded 300 s emitter
timeouts. The resumed runner skipped those 184 IDs (including the
timeouts; the denominator stays inclusive) and processed the remaining
1,197.

The first 184 rows' code provenance is **inferred**, not proven: the
pre-resume argv and log were not preserved. The task record gives source
`main` `ced22e2` for that attempt, which equals this run's HEAD, and the
IDs/paths match the manifest exactly. No separate rerun of positions
0-183 was performed. The final JSONL is 1,381 unique IDs in exact
manifest order.

## Headline result

| population | dyn-125 exact-valid | denominator | rate | wave 5 | wave-5 rate | delta |
|---|---:|---:|---:|---:|---:|---:|
| all `dev` parts | 530 | 1,381 | 38.3780% | 502 | 36.3505% | +28 |
| census closed-shell population | 525 | 992 | 52.9234% | 499 | 50.3024% | +26 |
| 477-part pilot slice | 441 | 477 | 92.4528% | 425 | 89.0985% | +16 |
| band `planar_only` | 88 | 92 | 95.6522% | 87 | 94.5652% | +1 |
| band `planar_cyl` | 353 | 385 | 91.6883% | 338 | 87.7922% | +15 |
| band `unfit_with_bspline_bytes` | 3 | 206 | 1.4563% | 3 | 1.4563% | 0 |
| band `unfit_other` | 81 | 309 | 26.2136% | 71 | 22.9773% | +10 |
| unclassified, decoded ok, no closed shell | 5 | 360 | 1.3889% | 3 | 0.8333% | +2 |
| unclassified, census export error | 0 | 29 | 0.0000% | 0 | 0.0000% | 0 |
| open-shell rescue candidates | 2 | 68 | 2.9412% | 2 | 2.9412% | 0 |
| `magic_ok=no` (kept in the denominator) | 0 | 4 | 0.0000% | 0 | 0.0000% | 0 |

The all-Dev result is **provisional 530 / 1,381 (38.3780%)**; the census
closed-shell population is **525 / 992 (52.9234%)** and the pilot slice
is **441 / 477 (92.4528%)**.

The wave-5 column is a **historical observation, not a causal delta**.
Wave 5 predates the dyn-121 Rule 1 boundary, so a part can move for
reasons this run cannot separate. The dyn-123 signed-volume fix should
not change this runner at all: the runner supplies an explicitly signed
mesh volume, so no count impact is claimed for it. The per-part movement
is recorded without attribution: 502 retained exact, 28 gained, 0 lost,
851 still failing.

## Rule 3 volume tolerance

`exact_ok` is the validator's verdict with the emitter's per-part
`chord_vol_tol_rel`, which is written into the STEP annotation and deleted
with the run's temporary directory. The JSONL does not persist it, so the
committed artifacts establish only that the effective tolerance was at
least the observed error; they cannot reconstruct each row's tolerance
independently. The recorded relative volume error is at most 1e-6 for 120
exact rows, in (1e-6, 1e-4] for 75, in (1e-4, 1e-3] for 160, in
(1e-3, 1e-2] for 125, in (1e-2, 1e-1] for 47, and above 1e-1 for 3 (max
0.110721). This is not tight volume agreement and not an independent
per-row Rule 3 reconstruction. The strata are **inferred from the
recorded error**, not from a persisted tolerance: they only prove that the
applied tolerance was at least each observed error, and they are not a
substitute for persisting `volume_tol_rel`. A fresh run with the
instrumented field is required before treating this score as auditable.

## Census/fidelity bands are not the whole manifest

The cp-03 ceiling partitions only the 992 parts with at least one closed
manifold shell (92 `planar_only`, 385 `planar_cyl`, 206
`unfit_with_bspline_bytes`, 309 `unfit_other`). It does not classify all
1,381 parts: 360 rows decode ok with no closed shell, and 29 rows are
census export errors. The summary keeps those as separate rows rather
than folding them into a single `no_closed_shell` bucket, and it does
not claim that 992 + 389 is a status partition of the corpus. This is the
census/fidelity-band source, not the format-law H1.

## Classifications

The taxonomy CSV is the full cause table. The largest non-exact classes
are `emitter_refused,no-closed-shell` (311), `emitter_refused,
unfitted-faces` (298) and `emitter_refused,edge-spline-exceeded` (133).
The taxonomy also records 12 `validation_failed,BRepCheck_CheckFail`,
12 `validation_failed,rule3`, 7 `validation_failed,rule1`, 2
`validation_failed,rule2`, and 6 `error,timeout` rows (all 300 s emitter
timeouts; 2 inherited from the resumed prefix and 4 from this run).

## Limits

* This is the whole-Dev exact-solid track. It says nothing about CATIA
  face fidelity: **TR-1700 / Issue #83 was not rerun**. The committed
  historical verdict (0/9 STEP files over 50% matched faces, strict and
  half-cylinder) remains historical, and the target is at least 5/9.
* Held-out v1 was not opened; held-out v2 was never touched.
* The resumed prefix's code provenance is inferred (above).
* No STEP is retained per part: the emitted STEP and its tolerance
  annotation live only in the runner's temporary directory. The row-level
  Rule 3 tolerance therefore cannot be replayed from committed artifacts.
* No CATIA binaries, emitted STEP files, raw OCCT files or input
  payloads are committed.
* Wave-5 and earlier CSVs are left intact; this family has its own names.

## Reproduction

```bash
ulimit -Sv 8388608
flock -n /tmp/catpart-corpus-run.lock env PYTHONPATH=scripts/triage \
  .venv/bin/python scripts/triage/exact_step_corpus_run.py \
  --split dev --manifest manifests/corpus-manifest.csv \
  --corpus-root /home/alan/dev/catpart-corpus \
  --batch-size 25 --part-timeout-s 300 --resume \
  --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-125-current-rule1-dev/dev-parts.jsonl \
  --taxonomy-csv ~/.local/state/catpart-parser/coding-plan/runs/dyn-125-current-rule1-dev/dev-taxonomy-raw.csv \
  --summary-json ~/.local/state/catpart-parser/coding-plan/runs/dyn-125-current-rule1-dev/dev-summary.json \
  --emitter exact_step_emitter:emit_exact_step \
  --occ-python ~/.local/share/catpart-occ/bin/python

.venv/bin/python scripts/triage/build_exact_step_dyn125_csvs.py \
  --jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-125-current-rule1-dev/dev-parts.jsonl
.venv/bin/python scripts/triage/check_exact_step_dyn125_csvs.py --summary
```
