# Surface-fit dev probe (cp-04b) — 2026-12-07

Scope: every `kind=part` manifest row with `split == dev` (held-out v1/v2
were never opened), one export plus one
`refine_face_groups(..., merge_cosurface=True)` pass per closed part,
streamed to the uncommitted JSONL checkpoint and aggregated by
`scripts/triage/probe_surface_fit_dev.py --aggregate-only` into
`docs/evidence/data/surface-fit-dev-probe.csv`. Every number below is a
value of that CSV; it is mechanically checked by
`probe_surface_fit_dev.py --check-csv` (also wired into `scripts/check.sh`).

## Parts and faces

- `parts_total` 1381, `parts_closed` 924, `parts_open` 424,
  `parts_export_failed` 33, `parts_exported` 1348.
- Every closed part is manifold and oriented: `parts_closed_manifold` 924,
  `parts_closed_oriented` 924.
- `faces`: total 199008, fitted 189130 (`fitted_pct` 95.0364), unfitted 9878.
- Planes: `plane_total` 151749 = `plane_decoded` 60615 (39.9443 %) +
  `plane_fitted` 91134 (60.0557 %).
- Cylinders: `cylinder_total` 34317, `cylinder_decoded` 0 (0 %),
  `cylinder_fitted` 34317 (100 %).
- Other entities: 3064.

## Residuals of fitted faces (mm, 189130 samples)

- `rms_mm`: p50 2.62791e-15, p95 5.31792e-05, p99 0.000439169,
  max 0.000921861, mean 1.46631e-05.
- `max_mm`: p50 3.56775e-15, p95 6.89147e-05, p99 0.000674465,
  max 0.000999924.

The largest accepted `max_mm` sits just below the absolute 1e-3 mm
tolerance: fits are accepted right up to the tolerance edge, which is the
scale-aware-tolerance concern of cp-04b.

## Refinement splits

- `parts_record_subsplit` 308, `parts_record_merged` 702; groups went
  `groups_in` 112503 -> `groups_out` 199008.
- Triangle preservation is exact: `parts_with_triangle_loss` 0,
  `parts_with_triangle_duplication` 0, `triangles_lost` 0,
  `triangles_duplicated` 0.

## Failure classes (counts from the CSV)

- Export failure: 33 (`summary/parts_export_failed`). The checkpoint shows
  both `ExportError` exceptions and parts that hit the per-part wall-clock
  timeout; the CSV carries the total only, not the class split.
- Open / non-closed export: 424 (`summary/parts_open`).
- Unfitted face: 9878 (`faces/unfitted`).
- Other-entity face: 3064 (`faces/other`).

Worst unfitted parts (`worst_unfitted` rows, unfitted/faces):

- 1: 888/5061 povdoigt SP02_BETA5_SEPA2_PRINCIPALE
- 2: 551/4176 hssnadr ExternalFoam_Main
- 3: 460/664 Apoloo13 mandibula_original
- 4: 426/613 Apoloo13 head
- 5: 387/2368 hssnadr TouchRows_Wires
- 6: 359/2415 hssnadr Base
- 7: 323/8727 hssnadr M3x20_CHC
- 8: 257/7027 hssnadr M3x16_CHC
- 9: 192/3168 hssnadr TouchRows_Strips
- 10: 169/225 Apoloo13 mandibula

## Strict-xfail defects in real dev parts

The stress suite pins two BUG-CP04B defects as strict xfails: the f32 ULP
at large coordinates against the absolute `TOL_MM`, and the
underdetermined one-strip cylinder LM. This CSV records per-part aggregate
face counts and residual arrays only, not per-face coordinate scale nor
per-group strip geometry, so it cannot attribute an unfitted face to
either defect. How many occur in real dev parts is therefore not
measurable from this evidence, and claiming 0 would not be supportable.
What the CSV does show: no triangle loss or duplication, manifold and
oriented closed parts, and a largest accepted `max_mm` of 0.000999924 just
below the 1e-3 mm tolerance.

## Timing (from the CSV)

- `total_s` 4226.77 = `export_total_s` 587.898 + `refine_total_s` 3631.26.
- Part time p50/p95/p99/max: 0.171989 / 11.6987 / 56.9282 / 176.181 s;
  refine dominates (`refine_s_p99` 68.3826, `refine_s_max` 176.087).

## Honest negatives

- No evidence in this CSV for triangle multiset corruption: `triangles_lost`
  0 and `triangles_duplicated` 0 across all closed parts.
- No evidence for a decoded-cylinder path: `cylinder_decoded` 0.
- The probe cannot classify the 33 export failures by exception, nor the
  424 open parts by reason, nor the 9878 unfitted faces by surface family:
  the CSV has no such breakdown.
- The synthetic defects remain pinned by strict xfails; this corpus run
  does not confirm or refute either.
