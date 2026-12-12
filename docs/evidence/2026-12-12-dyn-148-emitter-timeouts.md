# dyn-148: emitter timeout hotspots (analysis, 2026-12-12)

Phase: diagnostic only. No source changes, no corpus run, no OCCT. All numbers below are read from committed CSVs (dyn-131 residue census and the committed emitter-timeouts-* profiles). Companion to 2026-12-11-dyn-131-validation-residue-diagnosis.md.

## 1. Population

From dyn-131 (63 residue parts, dev split):

| subcluster | parts | measured profile |
|---|---:|---|
| decoder-bound-profiled (timeout) | 1 | dyn-40: mesh-export 279.399764 s of 300 s cap |
| unprofiled-over-cap (timeout) | 4 | completed wave-5 in 130.9-261.1 s; no dyn-125 stage profile |
| over-fit-budget (fit-budget-exceeded) | 3 | 484,980 / 487,214 / 658,972 triangles; refused in 10.1-16.1 s |

Total timeout-classified parts: 8 (5 in dyn-125 error,timeout + 3 in emitter_refused,fit-budget-exceeded), matching the dyn-131 census.

## 2. Profile by stage (committed dyn-40 / hotspots CSVs)

### 2.1 Decoder-bound (13bb5c0c49) -- single hotspot

emitter-timeouts-stage-times.csv (timeouts/pyspy):

| stage | ms |
|---|---:|
| mesh-export | 279,399.764 |
| shell-closure | 23,426.868 |
| refine-face-groups | 1,806.975 |
| fit:plane | 1,784.917 (17,797 calls) |

Dominant function: export_mesh_with_faces at src/catpart/geometry/export.py:212 (via _export_data :354, _export_routes :367), which decodes the nested V5_CFV2 store and assembles the mesh. The STEP writer never runs; no emitter fix can move this. Classification: honest limit (cost, not correctness).

### 2.2 Fit-budget rows (ab1c7b09f5, ae85fae7b1, ccbb7862d8) -- cap working as designed

dyn-40 wave-5 stage split (ms):

| part | refine-face-groups | shell-closure | mesh-export | fit:cylinder | fit:torus |
|---|---:|---:|---:|---:|---:|
| ab1c7b09f5 | 197,612.781 | 76,810.643 | 24,767.353 | 74,881.082 | 91,930.329 |
| ae85fae7b1 | 44,459.459 | 210,055.272 | 44,151.904 | 28,524.845 | (n/a) |
| ccbb7862d8 | 165,519.346 | 108,089.655 | 25,435.411 | 106,750.546 | 32,074.159 |

The cap refuses in 10.1-16.1 s (exact_step_emitter.py:336-347, FIT_BUDGET_TRIANGLES = 475,000 at :74-81), before closure or fit. So these never reach the slow stages in production; the wave-5 profiles are diagnostic only and confirm the cap's placement is correct (it fires before shell-closure/refine-face-groups).

### 2.3 Aggregate hotspots (committed emitter-timeouts-hotspots.csv)

Inclusive wall clock across the sampled parts:

| rank | stage/function | file:line | inclusive s | calls |
|---:|---|---|---:|---:|
| 1 | refine-face-groups (stage) | -- | 2515.456 | 32 |
| 2 | fit:torus (stage) | -- | 1251.907 | 8583 |
| 3 | fit:cylinder (stage) | -- | 936.014 | 45972 |
| 4 | emit_exact_step | scripts/triage/exact_step_emitter.py:355 | 790.609 | 16 |
| 5 | _emit_from_groups | scripts/triage/exact_step_emitter.py:258 | 702.558 | 15 |
| 6 | refine_face_groups | src/catpart/brep/surface_fit.py:3644 | 600.801 | 15 |
| 7 | shell-closure (stage) | -- | 579.610 | 32 |
| 8 | mesh-export (stage) | -- | 501.889 | 32 |
| 9 | fit_cylinder_group | src/catpart/brep/surface_fit.py:1476 | 253.734 | 14 |
| 10 | _fit_all_groups | src/catpart/brep/surface_fit.py:3294 | 235.160 | 15 |
| 11 | fit_torus_group | src/catpart/brep/surface_fit.py:2811 | 226.199 | 11 |
| 13 | _levenberg_marquardt_generic | src/catpart/brep/surface_fit.py:725 | 208.456 (self 33.338) | 11 |
| 14 | _cylinder_candidate | src/catpart/brep/surface_fit.py:1275 | 204.314 | 14 |
| 32 | _levenberg_marquardt | src/catpart/brep/surface_fit.py:1092 | 167.678 (self 31.606) | 14 |
| 35 | vote_ref_width | src/catpart/geometry/vote.py:244 | 141.450 (self) | 7 |
| 45 | export_mesh_with_faces | src/catpart/geometry/export.py:212 | 87.500 | 16 |
| 51 | _edge_uses | src/catpart/brep/shell_closure.py:116 | 76.650 (self) | 11 |
| 54 | close_shells | src/catpart/brep/shell_closure.py:921 | 70.385 | 15 |

Self-time hotspots (pyspy) worth noting: _torus_residuals surface_fit.py:2606/:2631 (88.871 / 125.450 s), _cylinder_residuals surface_fit.py:1019/:1056 (81.232 / 95.700 s), _levenberg_marquardt_generic :755 (115.100 s), _component_reports shell_closure.py:173 (46.150 s), extract_closed_components genexpr exact_solid.py:2549 (35.200 s).

The LM-fit machinery dominates per-part wall time; refine_face_groups is the single largest stage aggregate (2515 s over 32 calls).

## 3. Safe levers (existing budgets -- do not touch this phase)

- FIT_BUDGET_TRIANGLES = 475,000 (exact_step_emitter.py:74-81): refuses > 475k fit triangles before closure/fit. Currently protects the 3 fit-budget rows (484,980 / 487,214 / 658,972 tri) in 10.1-16.1 s.
- _wall_clock_cap SIGALRM 300 s (exact_step_corpus_run.py:273-300): interrupts the pure-Python emitter at a bytecode boundary; produces error,timeout row (:647).
- emit_exact_step maps ExactSolidError to a named refusal (exact_step_emitter.py:439-440): fail-closed, no invalid solid emitted.
- rescue_no_closed_shell (dyn-126) opt-in planar-cap closure: retry only when zero closed components; accepted only if every component ends closed.

These are the safety rails; dyn-148 does not propose changing any of them.

## 4. Design of a bounded fix (if applicable)

The timeout family is cost, not correctness: 1 decoder-bound part (mesh decode), 4 unprofiled over-cap, 3 fit-budget. None have a designed topology correction. Therefore:

- No source change is justified by dyn-148 alone. The honest-limit classification stands: timeouts are cost limits, not bugs, and raising caps would manufacture counts (no-go list, dyn-131 P2-4 gate 4).
- Diagnostic-first action: profile the 4 unprofiled-over-cap parts with the same dyn-40 pyspy stage timer to name the hot stage before any optimization claim. Plausible cause is the expanded surface-fit ladder (same source difference as the fit-budget rows), but unmeasured.
- If optimization is later approved, scope it to the measured dominant stages only: refine_face_groups (2515 s aggregate) and the LM residual/jacobian inner loops (_torus_residuals, _cylinder_residuals, _levenberg_marquardt_generic), plus vote_ref_width (141.45 s self). Any change must keep the 300 s cap and 475k budget, and be gated by the dyn-131 regression set (150/150 exact_ok rows unchanged) plus byte-stable output on the timeout parts that complete.
- The decoder-bound 13bb part is out of scope for emitter work: its cost is in export_mesh_with_faces / nested-store decode; address under the geometry/decode tickets, not here.

## 5. Anchors referenced

- timeout row mapping: exact_step_corpus_run.py:647, :954; exact_step_emitter.py:439-440.
- fit budget: exact_step_emitter.py:74-81, :336-347, :346.
- SIGALRM cap: exact_step_corpus_run.py:273-300.
- surface fit: surface_fit.py:3644 (refine), :3294 (_fit_all_groups), :1476 (cylinder), :2811 (torus), :725 (LM generic), :1092 (LM), :2606/:2631 (torus residuals), :1019/:1056 (cylinder residuals), :1275 (_cylinder_candidate).
- shell closure: shell_closure.py:116 (_edge_uses), :921 (close_shells), :1004 (_close_shells_inner), :173 (_component_reports).
- mesh export: geometry/export.py:212 (export_mesh_with_faces), :354 (_export_data), :367 (_export_routes).
- vote: geometry/vote.py:244 (vote_ref_width).
- exact_solid: exact_solid.py:2549 (extract_closed_components genexpr).

No src/ files were edited by dyn-148.
