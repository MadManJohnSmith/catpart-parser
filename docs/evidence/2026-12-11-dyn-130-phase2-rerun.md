# TR-1700 Issue #83 phase-2 re-run (dyn-130, 2026-12-11)

**Question**: does per-occurrence pose keying (Fix A) and a bounded
occurrence assignment (Fix B) move the wave-6 mismatch population
(`offset_or_radius_mismatch` 7,484 + `angle_mismatch` 638) toward the
phase-2 gate, and what do the measured parameters say about the residue?

**Short answer**: no. On the same nine STEPs, the same dyn-26 oracle and
the same bands, the re-run is **byte-identical to wave 6** on both verdict
CSVs: matched faces 14,098 (unchanged), `offset + angle` 8,122 (unchanged),
`frame_unaligned` 4 (unchanged), 0 of 9 STEPs over 50%. Fix A and Fix B are
correct and tested but **inert on this corpus**: no product has more than
one resolved walk occurrence, so `_step_transforms` never produces a
per-occurrence list and never reaches the bounded-assignment branch. The
measured residual parameters are hundreds of millimetres from the 1 mm
band (median 200 mm for planar offset), i.e. separated from the band on the
far side: this is not a precision or encoding gap that a matcher parameter
can close. The pose-keying sub-cause is therefore a measured negative, and
the remaining lever is the paired/exported population, not the matcher.

## Method and inputs

Matcher-only re-run against the existing dyn-51 runtime exports (no corpus
export, the corpus lock stays with its owner):

```
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 -- \
  .venv/bin/python scripts/triage/issue83_verdict.py \
  --w9-dir ~/.local/state/catpart-parser/w9-sub/submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20 \
  --oracle-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl \
  --out-dir ~/.local/state/catpart-parser/coding-plan/runs/dyn-51 \
  --per-step-csv <runtime>/issue83-verdict-per-step.csv \
  --summary-csv <runtime>/issue83-verdict-summary.csv \
  --skip-export
```

The full nine-STEP match runs in ~16 s under `MemoryMax=4G` (oracle 83 MB,
490 exported CATParts). Runtime CSVs, STEP exports and the oracle stay
outside git; only aggregates are committed.

Code: [`issue83_verdict.py`](../../scripts/triage/issue83_verdict.py),
[`step_oracle_fidelity.py`](../../scripts/triage/step_oracle_fidelity.py),
[`build_dyn130_phase2_csvs.py`](../../scripts/triage/build_dyn130_phase2_csvs.py).

## 1. What was implemented

**Fix A (pose wiring).** `evaluate_step_instances` now resolves

```python
per_solid = sof._per_solid_transforms(transform, oracle_solids)
```

instead of `transform_for(transform, solid.product_name)` (occurrence 0),
and the harness now builds `walk_occurrences` and passes it to
`_step_transforms`. Without that second half no per-occurrence list can
exist at all, so the comprehension change alone would be dead code. Test:
[`tests/test_issue83_verdict_pose_keying.py`](../../tests/test_issue83_verdict_pose_keying.py)
(two solids of one product, two-element pose list: the second solid gets the
second pose; a third solid keeps the labelled identity).

**Fix B (bounded occurrence assignment).** In `_step_transforms`, the
former `ambiguous_occurrences_*` identity fallback (a product with more than
one resolved occurrence whose count differs from its oracle solid count) is
replaced by a centroid-distance Hungarian assignment
(`_assignment_by_placement`): a solid takes an occurrence pose only within
1 mm, unmatched solids keep a labelled `*_no_pose` identity and are
countable by that label, and a pair above 1 mm is rejected even when the
solver had no alternative. Tests in
[`tests/test_step_oracle_pose_keying.py`](../../tests/test_step_oracle_pose_keying.py)
(assignment by placement rather than index order; 2 mm pair rejected; no
centroid -> all identity).

**Why both are inert here.** `walk_occurrences` resolves 961 instances for
the nine STEPs and every `instance_name` is unique, so every product groups
to at most one occurrence: 0 products get a list transform and 0 reach the
Fix B branch. `1 occurrence` still applies that placement to every oracle
solid of the product, which is correct for a multi-body CATPart. The
Fix-A-only run and the Fix-A+Fix-B run are byte-identical.

## 2. Gates read from the re-run CSVs

[`dyn-130-phase2-gates.csv`](data/dyn-130-phase2-gates.csv) (1 of 5 rows
passes; the two extra rows are the gate-1 regression check and the gate-2
weak floor):

| gate | measured | target | baseline | pass |
| --- | ---: | ---: | ---: | --- |
| 1 `frame_unaligned` | 4 | 0 | 4 | no |
| 1 STEPs losing matched faces | 0 | 0 | 0 | **yes** |
| 2 `offset + angle` | 8,122 | 4,061 | 7,123 | no |
| 2 `offset + angle` vs floor | 8,122 | 7,123 | 7,123 | no |
| 3 `steps_over_50_halfcyl` | 0 | 5 | 0 | no |

* **Gate 1**: fails only on the four `frame_unaligned` faces, which the
  phase-1 note already bounded as a subset of the pose problem (identity
  fallback beyond 1 mm). No STEP loses matched faces (all deltas >= 0).
* **Gate 2**: exactly the wave-6 8,122, so neither the "pose dominant"
  4,061 target nor the dyn-26 7,123 floor is reached.
* **Gate 3**: 0 of 9. The phase-1 ceiling is 5.04% of CATIA faces even if
  every mismatch inside today's paired solids were fixed, so gate 3 cannot
  pass without a larger paired/exported population. This is reported as
  measured, with no band change.

Per-STEP and taxonomy tables:
[`dyn-130-phase2-per-step.csv`](data/dyn-130-phase2-per-step.csv),
[`dyn-130-phase2-summary.csv`](data/dyn-130-phase2-summary.csv). Both are
produced deterministically from the runtime CSVs by the builder above
(`--selftest` covers a synthetic 9-STEP round trip; the committed family is
validated by [`tests/test_dyn130_phase2.py`](../../tests/test_dyn130_phase2.py)).

## 3. Fix C: measured mismatch parameters

A per-face dump from the re-run (runtime only, `mismatch-detail.csv`)
aggregates the best same-type `SurfaceDiff` of every unmatched face under
the standard band (1e-4 rad / 1e-3 mm):

| surface \| reason | faces | angle p10/p50/p90 (rad) | distance p10/p50/p90 (mm) |
| --- | ---: | ---: | ---: |
| `PLANE\|offset_or_radius_mismatch` | 6,128 | 0 / 0 / 0 | 4.907 / 200.4 / 735.1 |
| `PLANE\|angle_mismatch` | 635 | 0.0748 / 0.449 / 0.524 | 18.44 / 224.6 / 429 |
| `CYLINDRICAL_SURFACE\|offset_or_radius_mismatch` | 307 (numeric) | 0 / 0 / 0 | 22.61 / 84.38 / 477.9 |
| `CYLINDRICAL_SURFACE\|extra_or_missing_face_count` | 81 | 0 / 0 / 2.6e-5 | 4.5e-6 / 7.9e-6 / 1.8e-5 |

The closed Fix C rule is "act only on a parameter whose measured
distribution is separated from the band, never move the band". The
distributions are separated, but on the **wrong side**: the planar-offset
median is 200 mm, i.e. 2e5 times the 1 mm band, and the angle median is
4,500 times the 1e-4 rad band. No matcher parameter can explain that, and
none is changed. The only group inside the band is the 81 cylindrical
`extra_or_missing` faces (a cardinality/consumption effect, already bounded
by the half-cylinder equivalence in phase 1).

The same dump shows why the distances are large for the worst products:
the oracle carries many solids per product while the export carries one.
`Nut-Z04` on `MD-Control-power-room` has 32 oracle solids / 352 faces and
the exported CATPart has **1 solid / 10 faces**; `Varrilla-Cobre-PsiT-Ngt-02B`
on `MD-Medio-Stern` has 224 oracle solids / 1,792 faces against **1 solid /
8 faces**. A single small export is reused by every oracle solid, so the
ones whose placement it does not cover can only report large offsets. That
is a population/coverage limit (the phase-1 ceiling), not a pose-key or
band defect.

## 4. Decision

* The pose/placement-keying sub-cause is closed as a **measured negative**:
  after Fix A + Fix B the verdict is unchanged, and the residual parameters
  are far outside the band.
* No sub-cause failed twice, so no other negative is declared.
* Gate 2 did not pass, so the gate-2-pass/gate-3-fail handoff condition of
  the design is not formally met. The measured residue nevertheless points
  at the paired/exported population (oracle solids per product far above
  exported solids), which is the export-coverage lever, not a wider band.

## 5. Limits

* The pose/multiplicity measurement is corpus-specific: other assemblies
  with duplicate occurrence names can still produce list transforms, which
  is what Fix A and Fix B now handle correctly.
* The per-face parameter dump is runtime-only; the committed CSVs carry the
  aggregates, not every face row.
* `MD-Medio-Stern` has `occt_volume_status=skipped_size`, so no volume
  cross-check exists for that STEP.
