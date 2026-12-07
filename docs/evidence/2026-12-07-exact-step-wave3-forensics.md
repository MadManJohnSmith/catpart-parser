# Wave-3 exact STEP forensics: where the 211 failures actually are (cp-07d, 2026-12-07)

Data-only forensic over the 477 parts of the cp-07c wave-3 pilot
([pilot note](2026-12-06-exact-step-wave3-pilot.md)), which measured
266 exact-valid (55.77%).  Nothing in the pipeline is changed here; the
goal is to rank the next work by evidence.

Every number below is a cell of, or arithmetic over, the two committed
CSVs:

* [`exact-step-wave3-forensics-by-part.csv`](data/exact-step-wave3-forensics-by-part.csv)
  - one row per pilot part: status/cause, bbox extents, max |coordinate|
  and the float32 ULP there, triangle/face-group counts, fitted cylinder
  count and radius range, repo, detected CATIA version, refusal fields.
* [`exact-step-wave3-forensics-summary.csv`](data/exact-step-wave3-forensics-summary.csv)
  - the separability tables, Cramér's V per property and contrast, the
  refit re-measurement split, displacement/residual distributions, the
  scale-aware rescue counts and the TR-1700 overlap.

Producer and tests:
[`scripts/triage/forensics_wave3.py`](../../scripts/triage/forensics_wave3.py),
[`tests/test_forensics_wave3.py`](../../tests/test_forensics_wave3.py).

## Method and hygiene

The pilot runtime JSONL
(`~/.local/state/catpart-parser/coding-plan/runs/cp-07c/pilot.jsonl`,
not committed) is joined by `sha256` with the committed pilot parts CSV
and the committed corpus manifest, then each part is decoded once to
measure its bbox and fit its face groups (same plane-first, capped
cylinder rule as the cp-03 H1 census).  Only the 477 `dev` pilot files
are opened; held-out v1 and `heldout-v2` are never read.

The pilot JSONL stores only the refusal **code** for corner and edge
rows, so it carries no corner location, face types or displacement for
them.  Those fields are therefore blank in the `refusal_*` columns,
which is why the script has an opt-in `--rerun-refit`: it re-runs the
emitter on the non-exact parts (deterministically, under the checkout
that runs it) and captures the raised `ExactSolidError` message.  The
results live in the `rerun_*` columns and are labelled as a
**re-measurement**, not as pilot data.  On the same corpus it takes
about a minute and reproduces the pilot refusal for all but 13 parts
(below).

## Population (confirmed)

| outcome | parts |
|---|---:|
| exact-valid | 266 |
| `corner-refit-exceeded` | 185 |
| `edge-spline-exceeded` | 17 |
| `rule3` | 6 |
| `shell-non-manifold` | 2 |
| `worker` | 1 |

`planar_only` 87/92 (94.57%) and `planar_cyl` 179/385 (46.49%) are the
pilot rows of the by-part CSV.

## Finding 1 - the dominant corner failure is the absolute 1e-9 residual check, not the 2e-3 mm displacement limit (confirmed split; inference on precision)

Re-running the 185 corner parts gives 157 `residual`, 27 `displacement`
and 1 that now passes (`corner_rerun_check` rows).

* Residual failures: min 1.07e-9 mm, median 3.90e-7 mm, max 2.00e-3 mm.
  The distribution is 10 parts in 1e-9-1e-8, 39 in 1e-8-1e-7, 48 in
  1e-7-1e-6, 31 in 1e-6-1e-5, 22 in 1e-5-1e-4, 5 in 1e-4-1e-3 and 2 in
  1e-3-1e-2 (`residual_decade`).
* The residual limit is `CORNER_RESIDUAL_TOL_MM = 1e-9` **absolute**,
  while the input geometry is float32.  At the observed magnitudes a
  float32 ULP is 1e-6-1e-5 mm for ordinary parts and up to 7.8e-3 mm in
  the 10^4-10^5 mm decade.  Median residual is 0.036 ULP and 142/157
  residuals are within **one** ULP (`rescue residual:k=1`).
  [confirmed counts; the "unavoidable precision" reading is an
  inference]

This is a different limit from the 2e-3 mm `CORNER_REFIT_TOLERANCE_MM`
the pilot taxonomy talks about: a part can fail with a residual of
1e-6 mm - 2000x below the displacement limit - and never reach the
displacement check.

## Finding 2 - a scale-aware residual tolerance would rescue up to 148 of the 157 (candidate)

`max(1e-9, k * ULP(max |coordinate|))`, check-aware rescue of the 157
residual failures: k=1 -> 142, k=2 -> 146, k=4 -> 147, k=8 -> 148
(`rescue residual:k=*`).

The literal formula in the ticket, `max(2e-3, k*ULP)`, rescues all 157
residual failures for every k (`rescue_literal residual:k=*`) simply
because every residual is below 2e-3 mm - which is exactly the point:
the 1e-9 check, not the 2e-3 tolerance, is doing the rejecting.

For the 27 displacement failures the same formula rescues 0
(`rescue displacement:k=*`): their displacements are 65-37,522 ULP, so
they are not representation noise.  These are **upper bounds** on the
corner gate, not guarantees of exact-valid: a rescued part can still
fail a later edge curve, a rule-3 fidelity check or OCCT.

## Finding 3 - 27 corner failures are real refit displacements, mostly just above 2e-3 mm (confirmed; interpretation inference)

Displacement values: min 2.031e-3, median 3.241e-3, max 3.111e-2 mm;
23 are below 1e-2 mm and 4 are at or above it
(`displacement_below_1e-2_mm`, `displacement_at_least_1e-2_mm`).  The
median is 548 ULP, so a scale-aware tolerance is not the fix here; the
corner solve or the tolerance itself has to be justified.

## Finding 4 - cylinder count is the best single separator of exact vs corner; the large-part tail is next (confirmed table; causality inference)

Cramér's V for exact-valid vs corner-refit (n=451):

| property | V |
|---|---:|
| `cylinder_count_bucket` | **0.5886** |
| `face_count_bucket` (geometry face groups) | 0.5314 |
| `version` | 0.4967 |
| `triangle_count_bucket` | 0.4702 |
| `has_cylinder` / `ceiling_class` | 0.3909 |
| `bbox_diag_decade` | 0.3614 |
| `max_coord_decade` | 0.3558 |
| `repo` | 0.3349 |

`version` has 28 buckets and `repo` 9, so their V is inflated relative
to the 6-bucket cylinder table; cylinder count is the honest winner.
The pass rate by fitted cylinder count (`cylinder_count_bucket`):

| cylinders | exact/parts | pass rate |
|---|---:|---:|
| 0 | 87/90 | 96.67% |
| 1-3 | 55/72 | 76.39% |
| 4-7 | 67/134 | 50.00% |
| 8-15 | 43/78 | 55.13% |
| 16-31 | 12/50 | 24.00% |
| 32+ | 2/53 | 3.77% |

The median cylinder count is 2 for exact parts and 12 for corner
failures (arithmetic over the by-part CSV).  The max-coordinate tail is
a separate signal (`max_coord_decade`): 100-1000 mm 83/114 (72.81%),
1000-10000 mm 14/35 (40.00%), 10000-100000 mm 2/24 (8.33%).  In that last
decade a float32 ULP is 9.8e-4-7.8e-3 mm, i.e. the 2e-3 mm tolerance is
0.26-2.05 ULP.  Version and repo differences (`version`, `repo` tables)
are confounded with part family and should not be read as causal.

## Finding 5 - 13 pilot failures already pass on current main (confirmed re-measurement)

12 of the 17 `edge-spline-exceeded` and 1 of the 185 corner parts now
emit exact-valid under this checkout (`edge_now_ok_under_current_main`
12, `corner_now_ok_under_current_main` 1).  The pilot data is stale for
those 13; a re-pilot is a measurement ticket, not a code ticket.

## Finding 6 - no overlap with the TR-1700 oracle join (confirmed)

None of the 477 pilot CATPart stems occurs among the 490 stems of
[`catia-step-oracle-join.csv`](data/catia-step-oracle-join.csv)
(`tr1700_overlap pilot_parts_with_stem` = 0; the pilot has 373 unique
stems).  The TR-1700 oracle cannot arbitrate these failures.

## Finding 7 - rule3 stays a fidelity problem, not a tolerance problem (confirmed numbers; diagnosis inference)

The six rule3 rows carry `rel_volume_err` 0.48-0.97 and
`max_vertex_dist_mm` 0.10-109 mm (`refusal_rel_volume_err`,
`refusal_displacement_mm` in the by-part CSV).  They are genuinely wrong
solids, not corners slightly over a limit, and no tolerance change in
Findings 1-3 touches them.

## Smaller leftovers (confirmed)

* `edge-spline-exceeded`: of the 17 pilot rows, 12 now pass, 4 now fail
  the corner residual check and 1 remains an edge-spline failure
  (`edge_rerun_check`).
* `shell-non-manifold` 2 and `worker` 1: the worker row now emits
  successfully; the two shell rows still raise a non-manifold edge.
* Fitted cylinder radii span 0.0057-457.2 mm over the 387 parts that
  have at least one cylinder (by-part CSV min/max columns).

## What is not measured

* The `rerun_*` split is a re-measurement under the current checkout,
  not the pilot's original binary; 13 parts differ for that reason.
* Rescue counts are gate-level upper bounds; they do not run OCCT or
  rule 3 on the rescued parts.
* The residual is measured against double-precision fitted surfaces;
  the ULP is that of the float32 input coordinates.  The comparison is a
  precision argument, not a proof that every sub-ULP residual is
  geometrically correct.
* Only the 477 `dev` ceiling parts are covered; the remaining `dev` rows
  and both held-out splits are out of scope.

## Ranked next tickets

Upper bounds are exact-valid gain over the 477, not promises.

### 1. `cp-08a` - scale-aware corner refit tolerances (upper bound +148)

**Evidence.** 157 corner (plus 4 edge) failures are the absolute 1e-9
residual check; 142/157 are within one float32 ULP and 148/157 within
eight.  **Design.** Replace the constant residual limit with
`max(1e-9, k * ULP(max |coordinate|))`, k configurable (default 1 or 2),
keep the 2e-3 displacement limit unchanged, and put the chosen limit in
the refusal message and export metadata.  **Acceptance.** Re-running the
same 477 slice rescues at least the k=1 count (142) into the corner gate
with the 266 exact parts unchanged, no new rule3 or OCCT-invalid row, and
a refusal that names the limit.

### 2. `cp-08b` - corner displacement root cause (upper bound +27)

**Evidence.** 27 corner parts fail the displacement check at
2.03e-3-3.11e-2 mm (23 below 1e-2), all at least 65 ULP.  **Design.**
Dump the per-corner surface triple, seed point and final displacement;
split plane/plane/plane from plane/cylinder corners; try an edge-based
seed or tighter LM before touching the tolerance.  **Acceptance.** Every
one of the 27 classified with a named cause; any tolerance change
justified by an OCCT volume/vertex check on the rescued parts.

### 3. `cp-08c` - re-run the pilot on current main (upper bound +13)

**Evidence.** 12 edge and 1 corner part now emit exactly.  **Design.**
No code change: rerun the same 477 slice with the same JSONL schema and
refresh the pilot CSVs/note.  **Acceptance.** Per-part delta explained,
taxonomy regenerated, and the 13 differences attributed to a named main
change or recorded as a negative.

### 4. `cp-08d` - rule3 fidelity (upper bound +6)

**Evidence.** Six parts with 0.48-0.97 relative volume error and
0.10-109 mm vertex distance.  **Design.** Compare decoded mesh volume,
emitted solid volume and OCCT volume per part; classify open shell vs
wrong surface vs wrong orientation.  **Acceptance.** Each of the six
gets a named cause and either a fix or a documented negative; no
tolerance loosening.

### 5. `cp-08e` - mop-up of the remaining edge/shell/timeout rows (upper bound +4)

**Evidence.** 1 edge-spline, 2 shell-non-manifold, 1 worker timeout.
**Design.** Per-part small investigations: the remaining edge curve
convergence, the two non-manifold canonical edges, and the worker
timeout.  **Acceptance.** Each part exact-valid or a named, documented
refusal with a reproduction.

## Reproduction

```bash
python scripts/triage/forensics_wave3.py --selftest
.venv/bin/pytest tests/test_forensics_wave3.py -q
.venv/bin/python scripts/triage/forensics_wave3.py \
  --jsonl ~/.local/state/catpart-parser/coding-plan/runs/cp-07c/pilot.jsonl \
  --part-out docs/evidence/data/exact-step-wave3-forensics-by-part.csv \
  --summary-out docs/evidence/data/exact-step-wave3-forensics-summary.csv \
  --rerun-refit
```

## State

The pilot's corner failures are two different problems hiding under one
code: 157 residual rejects (median 0.036 ULP, mostly float32 noise
against a 1e-9 absolute limit) and 27 real displacements.  A
scale-aware residual tolerance is the largest evidenced gain
(up to 148/185), followed by the 27 displacement corners, the 13 parts
already fixed on main, and the six rule3 fidelity mismatches.  The
TR-1700 oracle does not overlap this population.
