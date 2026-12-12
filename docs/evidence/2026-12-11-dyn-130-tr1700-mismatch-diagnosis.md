# TR-1700 paired-solid mismatch diagnosis (dyn-130, 2026-12-11)

**Question**: among the TR-1700 solids that *do* pair, why do
`offset_or_radius_mismatch` (7,484 faces) and `angle_mismatch` (638)
dominate the wave-6 taxonomy, and what closed phase-2 design raises the
matched-face count toward Issue #83 (>50% of CATIA faces in at least 5 of
the 9 reference STEPs)?

**Short answer**: the mismatch population is 8,209 faces, 91.17% of them
`offset_or_radius_mismatch` and 7.77% `angle_mismatch`. The dominant
sub-cause is **pose/placement keying**, a proven mechanism whose magnitude
after dyn-73 has not been re-measured: the wave-6 run predates the dyn-73
fix, and the Issue #83 harness still calls `transform_for()` without the
occurrence index, so a per-occurrence pose list always resolves to
occurrence 0. Unit/scale drift is ruled out, `frame_unaligned` is 4 faces,
and the half-cylinder equivalence is bounded at 83 faces. The
fitted-vs-decoded parameter question is **unknown** from committed data.
Even fixing every mismatch inside today's paired population caps the
aggregate at 22,307 / 442,668 = 5.04% of CATIA faces, so Issue #83 also
needs the paired/exported population to grow.

Data (every figure below is a cell of one of these committed CSVs):

* [`dyn-130-paired-population.csv`](data/dyn-130-paired-population.csv)
* [`dyn-130-mismatch-taxonomy.csv`](data/dyn-130-mismatch-taxonomy.csv)
* [`dyn-130-ceiling.csv`](data/dyn-130-ceiling.csv)
* [`dyn-130-unit-frame.csv`](data/dyn-130-unit-frame.csv)
* [`dyn-130-pose-keying.csv`](data/dyn-130-pose-keying.csv)
* [`dyn-130-placement-evidence.csv`](data/dyn-130-placement-evidence.csv)
* [`dyn-130-subcauses.csv`](data/dyn-130-subcauses.csv)

The tables are re-aggregated from committed inputs only by
[`scripts/triage/build_dyn130_tr1700_mismatch.py`](../../scripts/triage/build_dyn130_tr1700_mismatch.py);
[`tests/test_dyn130_tr1700_mismatch.py`](../../tests/test_dyn130_tr1700_mismatch.py)
rebuilds them in a temp directory and requires byte-identical output.

## Method and inputs

Read-only inputs, no corpus run and no matcher run:

| input | role |
| --- | --- |
| [`issue83-wave6-per-step.csv`](data/issue83-wave6-per-step.csv), [`issue83-wave6-summary.csv`](data/issue83-wave6-summary.csv) | wave-6 verdict, paired solids, unmatched reason x surface |
| [`dyn77-tr1700-fidelity-before-after.csv`](data/dyn77-tr1700-fidelity-before-after.csv) | per-STEP declared unit and unit scale before/after dyn-77 |
| [`catia-step-oracle-summary.csv`](data/catia-step-oracle-summary.csv) | per-STEP join scale, unit clause, half-cylinder groups |
| [`w9-step-oracle-join-claims.csv`](data/w9-step-oracle-join-claims.csv) | instance-level pose walk status |
| [`catia-step-oracle-join.csv`](data/catia-step-oracle-join.csv) | product -> CATPart ownership and faces |
| [`dyn77-record-set-summary.csv`](data/dyn77-record-set-summary.csv), [`dyn77-record-set-components.csv`](data/dyn77-record-set-components.csv) | 92 decoded record-set components and their oracle-solid matches |
| [`2026-12-07-tr1700-pareto-blockers.md`](2026-12-07-tr1700-pareto-blockers.md) | the dyn-67 mismatch forensics (prose; its per-face JSONL was runtime) |

Code read: [`scripts/triage/step_oracle_fidelity.py`](../../scripts/triage/step_oracle_fidelity.py)
(matcher bands `TIGHT` 1e-6 rad / 1e-3 mm and `STANDARD` 1e-4 rad / 1e-3 mm,
`classify_unmatched`, `_step_transforms`, `_per_solid_transforms`,
`_half_cylinder_credit`) and [`scripts/triage/issue83_verdict.py`](../../scripts/triage/issue83_verdict.py)
(the harness that produced wave-6). The dyn-73 fix is commit `adea689`
("key oracle poses per occurrence, not per product name").

## 1. Recomputed population

The paired population is `matched_halfcyl + every non-missing reason`:

| quantity | faces | source |
| --- | ---: | --- |
| matched (half-cylinder equivalence) | 14,098 | `dyn-130-ceiling.csv` `matched_faces` |
| matched strict 1:1 | 14,019 | `matched_strict_faces` |
| equivalence credit | 79 | `halfcyl_equivalence_credit` |
| mismatch among paired solids | 8,209 | `mismatch_faces` |
| **paired population** | **22,307** | `paired_faces` |
| oracle faces | 442,668 | `dyn-130-paired-population.csv` TOTAL |

2,109 of 20,694 oracle solids paired (10.19%); 203 of 710 CATParts
exported (28.59%).

Mismatch composition (`dyn-130-mismatch-taxonomy.csv`):

| reason | faces | share of mismatch | dyn-26 | delta |
| --- | ---: | ---: | ---: | ---: |
| `offset_or_radius_mismatch` | 7,484 | 91.17% | 7,022 | +462 |
| `angle_mismatch` | 638 | 7.77% | 101 | +537 |
| `extra_or_missing_face_count` | 83 | 1.01% | 83 | 0 |
| `frame_unaligned` | 4 | 0.049% | 4 | 0 |

By surface, `PLANE|offset` is 6,128 (74.65% of all mismatches),
`CYLINDRICAL_SURFACE|offset` 1,356 (16.52%), `PLANE|angle` 635 (7.74%),
`CYLINDRICAL_SURFACE|extra` 81, `B_SPLINE|extra` 2,
`CYLINDRICAL_SURFACE|angle` 2 and `B_SPLINE|angle` 1. So the mismatch is
overwhelmingly planar offset and planar angle, not exotic surfaces.

The angle jump is a reclassification, not a new surface defect: wave-6
paired more solids than dyn-26, and faces that were previously
`missing_solid_export` are now evaluated and land in the angle bucket
(the dyn-67 note documents this). The offset jump has the same shape.

**Ceiling** (`dyn-130-ceiling.csv`): if every one of the 8,209 mismatches
were fixed inside today's paired solids, matched faces would be 22,307 /
442,668 = 5.04% of the oracle. The verdict is 0 of 9 STEPs over 50% and
needs 5 of 9. Mismatch fixes alone are therefore necessary but not
sufficient for Issue #83.

## 2. Sub-causes

The ledger is [`dyn-130-subcauses.csv`](data/dyn-130-subcauses.csv);
labels are `proven`, `inference`, `ruled-out`, `bounded`, `unknown`.

### 2.1 Pose / placement keying -- DOMINANT, proven mechanism, magnitude unmeasured

Evidence:

* **`proven` (code)**: `_step_transforms` can return a *list* of
  per-occurrence transforms (`step_oracle_fidelity.py`, dyn-73), but
  `issue83_verdict.evaluate_step_instances` builds
  `per_solid = [sof.transform_for(transform, solid.product_name) ...]`
  without an occurrence index. `transform_for(..., occurrence=0)` is the
  default, so every solid of a product receives occurrence 0's pose. The
  dyn-73 commit only changed `step_oracle_fidelity.py` and its test, not
  the Issue #83 harness.
* **`proven` (committed CSV)**: the 92 record-set components of three
  CATParts each match a *distinct* oracle solid
  ([`dyn-130-placement-evidence.csv`](data/dyn-130-placement-evidence.csv)):
  `Nut-Z04` 32/32, `Nut-Z04B` 32/32, `MD-Div-nut-Midd` 28/28, all 92
  assigned to distinct solid ids, match distance min/median/p90
  `0.2593/0.2593/0.2593` mm, `0.4201/0.4201/0.4201` mm and
  `0.0000/0.0000/0.0000` mm respectively. Distinct per-solid placements
  are real; the matcher gives one product pose to all of them.
* **`inference` (note)**: the dyn-67 note measured the collapse directly
  (32 `Nut-Z04` solids evaluated with one identity pose; one instance
  matched all its faces) and classified the mismatch mechanisms as
  attributions from magnitude, not proven root causes.
* **`proven` (timing)**: wave-6 is the dyn-51 run of 2026-12-07; dyn-73
  landed 2026-12-08. The 8,209 mismatch faces were measured before the
  pose-keying fix.
* Pose walk status ([`dyn-130-pose-keying.csv`](data/dyn-130-pose-keying.csv)):
  961 instances, 791 identity, 15 placed identity, 14 placed rotated, 102
  undecodable and 39 without a walk row -- 141 unresolved (14.67%). Of the
  102 undecodable, 12 are moved by STEP. Among the 14 decoded rotations
  the max rotation error and max position error are both 0.

Magnitude is **unmeasured** after dyn-73; 8,209 is only the trivial upper
bound (every mismatch is judged under a pose).

### 2.2 Unit / scale -- RULED OUT as drift

[`dyn-130-unit-frame.csv`](data/dyn-130-unit-frame.csv): the declared
unit and unit scale are unchanged by dyn-77 on all nine STEPs
(`unit_changed` total 0). Join scales are explicit: 1.0 on four STEPs,
1000 on three, and absent (declared-unit fallback) on
`BW-Flooding-compartment-sup`, `BW-section-bow` and
`submarine-Tr-1700-S42-vela-Mast`. Caveat: `VM-vela-Mast` and
`submarine-Tr-1700-S42-vela-Mast` declare metre while their join scale is
1.0; under the documented W9 convention `JOIN_SCALES` is authoritative
for the oracle's raw units, so this is not evidence of a unit bug, but it
is a single-solid assertion phase 2 should keep.

### 2.3 Frames unaligned -- MEASURED, minor

Exactly 4 faces, all `PLANE`, from `dyn-130-mismatch-taxonomy.csv`. The
code labels `frame_unaligned` only for an identity-pose fallback whose
best-face distance exceeds 1 mm, so these are a subset of the pose
problem, not a separate cause.

### 2.4 Half-cylinder equivalence -- BOUNDED, minor

The equivalence credited 79 faces (`dyn-130-ceiling.csv`). A complement
that the equivalence refuses can only surface as
`extra_or_missing_face_count` (83 faces), because a geometrically
compatible but already-consumed half would classify as extra/missing,
not as offset. Its upper bound is therefore 83, 1.01% of the mismatch.

### 2.5 Fitted vs decoded parameters -- UNKNOWN

The surface fitter fits from the mesh, while the B-rep decoder exposes
exact `33 32` line, `33 37` circle and `33 38` conic parameters
(`src/catpart/brep/curves.py`, `src/catpart/brep/curve_index.py`). But no
committed CSV joins a decoded record to an oracle face, and the dyn-67
per-face JSONL (`mismatch-faces.jsonl`) was runtime and was never
committed. The angle/offset/radius distributions of the mismatched faces
are therefore **not derivable from committed data**. This is the honest
gap of phase 1; phase 2 regenerates that table before attributing any
residual to fitting.

## 3. Face-level evidence: what is committed

The finest committed identifiers are STEP file, product name, CATPart
stem, solid count and -- through dyn-77 -- component id with its
`assigned_oracle_solid_eid`. The dyn-67 note's per-face rows are not
committed, so it cannot be re-derived here. The 92 component rows are the
only committed per-solid placement evidence, and they are enough to prove
that placements are distinct, not enough to size the pose sub-cause.

## 4. Phase 2 design (closed)

Preconditions: same nine STEPs, same dyn-26 oracle, same dyn-51 exports,
same bands (`TIGHT` 1e-6 rad / 1e-3 mm, `STANDARD` 1e-4 rad / 1e-3 mm).
No band is widened. The run is matcher-only -- `issue83_verdict.py
--skip-export` against the existing runtime directory -- so no corpus
export is needed.

**Fix A (matcher wiring, mandatory).** In
`scripts/triage/issue83_verdict.py`, replace the per-solid comprehension
with `sof._per_solid_transforms(transform, oracle_solids)`, so a
per-occurrence list is consumed in occurrence order. New test:
`tests/test_issue83_verdict_pose_keying.py` builds two solids of one
product with a two-element transform list and asserts the second solid
gets the second pose.

**Fix B (unresolved multiplicities, mandatory if Fix A leaves residue).**
When a product's walk occurrence count differs from its oracle solid
count, `_step_transforms` currently falls back to one labelled identity
pose. Replace that fallback with a bounded assignment between oracle
solids and walk occurrences by placement (Hungarian on centroid
distance, rejecting any pair above 1 mm); unmatched solids stay labelled
identity and are counted, never given another solid's pose. Files:
`scripts/triage/step_oracle_fidelity.py` (`_step_transforms`,
`walk_occurrences`), `tests/test_step_oracle_pose_keying.py`.

**Fix C (only if the residual is not pose).** Dump a per-face mismatch
CSV (step, product, solid id, face index, entity, reason, angle,
distance, radius delta) with the dyn-67 script, then target the largest
`(surface, reason)` by its measured parameter. The rule is closed: act
only on a parameter whose measured distribution is separated from the
band, never by moving the band.

**Acceptance, read from the re-run CSVs:**

1. `frame_unaligned` = 0 and no STEP loses matched faces.
2. `offset + angle` mismatch <= 4,061, i.e. at least half of the 8,122
   wave-6 faces, which earns the "pose dominant" label; the weaker floor
   is <= 7,123, the dyn-26 baseline.
3. Issue #83: `steps_over_50_halfcyl` >= 5 of 9 in the re-run summary.
   Because fixing all mismatches caps the aggregate at 5.04%, gate 3 also
   requires the paired/exported population to grow; the ceiling CSV makes
   that dependency explicit. If gate 2 passes and gate 3 does not, phase 2
   hands off to export coverage with the measured residue, not with a
   widened band.

**Stop rule**: two failed attempts on one sub-cause close it as a
documented negative.

## 5. Limits

* No corpus and no matcher run: all figures are re-aggregations of
  committed CSVs.
* Per-face angle/offset/radius distributions are not in committed data;
  the dyn-67 note's magnitudes are cited as note evidence, not
  re-derived.
* The pose sub-cause is a proven mechanism with an unmeasured magnitude;
  the phase-2 gate is what turns it into a measured number.
* `catia-step-oracle-summary.csv` marks `MD-Medio-Stern` as
  `occt_volume_status=skipped_size`, so no volume cross-check exists for
  that STEP.
