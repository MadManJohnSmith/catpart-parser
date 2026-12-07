# Issue #83 wave-6 re-evaluation: TR-1700 CATIA face fidelity after cp-08c (dyn-51, 2026-12-07)

**Verdict: still NOT MET.** 0 of the 9 TR-1700 reference STEPs reach more
than 50% matched CATIA faces (`verdict,steps_over_50_halfcyl,0`); the
acceptance criterion needs at least 5 of 9
(`docs/agents/exact-step-coding-plan-2026-12-06.md` §1, Issue #83). The
dyn-26 baseline had the same 0 of 9. The half-cylinder equivalence is the
primary metric; the strict 1:1 metric is reported next to it and does not
change the verdict.

Data:

* [`issue83-wave6-per-step.csv`](data/issue83-wave6-per-step.csv) - one row
  per reference STEP: the post-cp-08c verdict columns (matched faces strict
  and half-cylinder, percentages, Issue #83 flags, paired/complete solids,
  parts exported/assigned, failure-cause taxonomy, unmatched oracle faces
  per surface type) plus the dyn-26/delta/movement comparison columns.
* [`issue83-wave6-summary.csv`](data/issue83-wave6-summary.csv) - long
  format `section,key,wave6_count,wave6_fraction,dyn26_count,dyn26_fraction,delta_count`.
* [`issue83-wave6-vs-dyn26.csv`](data/issue83-wave6-vs-dyn26.csv) - long
  format `scope,key,metric,wave6,dyn26,delta`.

Every figure below is a cell of those CSVs, of the committed dyn-26 verdict
CSVs they compare against, or arithmetic labelled as such. Hygiene:
[`scripts/triage/check_issue83_wave6_csvs.py`](../../scripts/triage/check_issue83_wave6_csvs.py)
(`--selftest` corrupts a valid fixture on purpose and catches every defect;
`--summary` prints every table figure) with
[`tests/test_issue83_wave6.py`](../../tests/test_issue83_wave6.py).

## Method

Same measured pipeline and judge as the dyn-26 verdict, re-run on the
current tree:

```text
export_mesh_with_faces -> refine_face_groups -> render_exact_solid_step
    (scripts/triage/exact_step_emitter.py: emit_exact_step)
```

for every CATPart the committed W9 join
([`catia-step-oracle-join.csv`](data/catia-step-oracle-join.csv)) assigns to
the 9 reference STEPs, judged by `scripts/triage/step_oracle_fidelity.py`.
The runtime oracle `oracle_solids.jsonl` was reused unchanged from the
dyn-26 run (the W9 snapshot is the same), so the oracle population is the
same 442,668 CATIA faces over the same 9 STEPs (`faces,oracle_total,442668`).

All 490 join CATParts were re-exported with the post-cp-08c emitter into
`~/.local/state/catpart-parser/coding-plan/runs/dyn-51/`; the committed
dyn-26 verdict CSVs were only read, never overwritten. Runtime: one heavy
process under `flock /tmp/catpart-corpus-run.lock`, `ulimit -Sv 8000000`,
per-part `--part-timeout-s 300 --resume`. No runtime JSONL or CATIA binary
is committed.

## Per-STEP result

| STEP | CATIA faces | matched strict | matched halfcyl | % halfcyl | dyn-26 halfcyl | Δ halfcyl | movement | parts exported/assigned | extra matched faces to exceed 50% (arithmetic) |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| BW-Flooding-compartment-sup | 8547 | 0 | 0 | 0 | 0 | 0 | unchanged | 0/5 | 4274 |
| BW-section-bow | 10018 | 187 | 187 | 1.86664005 | 171 | 16 | improved | 7/66 | 4823 |
| MD-Compart-02A-mtu | 58206 | 546 | 546 | 0.938047624 | 546 | 0 | unchanged | 4/10 | 28558 |
| MD-Control-power-room | 73468 | 3290 | 3358 | 4.57069745 | 3266 | 92 | improved | 51/151 | 33377 |
| MD-MTU-16V-652-MB81 | 68319 | 643 | 653 | 0.955810243 | 437 | 216 | improved | 46/179 | 33507 |
| MD-Medio-Stern | 196231 | 9264 | 9264 | 4.72096662 | 8649 | 615 | improved | 79/209 | 88852 |
| MD-swbd-panel-0A1w | 16510 | 83 | 84 | 0.508782556 | 84 | 0 | unchanged | 6/33 | 8172 |
| VM-vela-Mast | 8222 | 2 | 2 | 0.0243249818 | 2 | 0 | unchanged | 5/30 | 4110 |
| submarine-Tr-1700-S42-vela-Mast | 3147 | 4 | 4 | 0.12710518 | 4 | 0 | unchanged | 5/27 | 1570 |
| **TOTAL** | **442668** | **14019** | **14098** | **3.18477956** | **13159** | **939** | | **203/710** | |

The strict 1:1 total is 14,019 faces (the half-cylinder equivalence adds
14098 − 14019 = 79), so the small gain is not an artefact of the
equivalence credit.

## What moved

* Matched half-cylinder faces: 14,098 vs 13,159, **+939**
  (`faces/matched_halfcyl`; fraction 0.0318477956 vs 0.0297265671).
  Matched strict faces: 14,019 vs 13,087, **+932**.
* Overall percentage: 3.18477956 vs 2.97265671, **+0.212122855 points**
  (`TOTAL/all_steps/pct_faces_halfcyl`).
* Solids paired: 2,109 vs 1,947, **+162**; 4 STEPs `improved`, 0
  `regressed`, 5 `unchanged`.
* Part assignments exported: 203 vs 183, **+20** (`part,parts_exported`,
  fraction 0.285915493 vs 0.257746479); failed 507 vs 527, **−20**.

The improvement is concentrated in four STEPs: MD-Medio-Stern +615,
MD-MTU-16V-652-MB81 +216, MD-Control-power-room +92, BW-section-bow +16.
The largest single STEP share is still MD-Medio-Stern at 4.72096662%.

## What still blocks Issue #83

1. **Export coverage remains dominant.** Of 428,570 unmatched CATIA faces
   (`faces,unmatched_total`), 420,361 are `missing_solid_export`
   (fraction 0.980845603 of unmatched; dyn-26 422,299 / 0.98321339). 507 of
   710 assignments failed (`part/parts_failed` 0.714084507), by cause:
   `no-closed-shell` 279 (0.550295858), `unfitted-faces` 130 (0.256410256),
   `edge-spline-exceeded` 88 (0.17357002), `loop-role-undecided` 4
   (0.00788954635), `corner-refit-degenerate` 2 (0.00394477318), `timeout` 2
   (0.00394477318), `corner-refit-shift-exceeded` 1 (0.00197238659),
   `unsupported-surface` 1 (0.00197238659).

2. **Geometry mismatch among paired solids grew with the pairing.** The
   reason taxonomy for unmatched faces is `angle_mismatch` 638
   (0.00148867163; +537), `offset_or_radius_mismatch` 7,484 (0.0174627249;
   +462), `extra_or_missing_face_count` 83 (0), `frame_unaligned` 4 (0),
   `unsupported_surface_type` 0 (0). More solids pair, so more faces reach
   the classifier instead of being written off as missing exports.

3. **Exotic surface families are not the bottleneck.** Unmatched faces by
   surface: `PLANE` 323,609 (−714), `CYLINDRICAL_SURFACE` 94,451 (−225),
   `TOROIDAL_SURFACE` 4,031 (0), `CONICAL_SURFACE` 3,555 (0),
   `B_SPLINE_SURFACE_WITH_KNOTS` 1,886 (0), `UNKNOWN` 679 (0),
   `SPHERICAL_SURFACE` 359 (0). With both B-spline and conic families
   optimistically fully matched, `upper_bound,steps_over_50_if_bspline_and_conic_supported`
   is still 0.

## Honest reading: what moved vs what still blocks

The verdict did not change: 9 STEPs evaluated, 0 over 50% in both runs
(`verdict,issue83_halfcyl` 0, needs 5). The 939 extra matched faces are a
real but small step (3.18477956% of the oracle), driven by 162 more paired
solids and 20 more exported assignments, not by any STEP approaching the
threshold.

Part refusals shifted rather than disappeared. Against dyn-26:
`no-closed-shell` −22 and `unfitted-faces` −29, but `edge-spline-exceeded`
+22 (66 → 88), `loop-role-undecided` +3 (1 → 4), and four causes absent
from the dyn-26 summary now appear: `corner-refit-degenerate` 2, `timeout`
2, `corner-refit-shift-exceeded` 1, `unsupported-surface` 1. Individual
parts also changed cause without changing their face count: BW-Flooding-
compartment-sup still matches 0 faces, but its per-STEP cell went from
`unfitted-faces:5` to `edge-spline-exceeded:3;unfitted-faces:2`.

So shell closure and face fitting are still the first-order blockers, edge
splines and the newer corner-refit/timeout causes are now a larger share,
and closing Issue #83 still needs export coverage to rise by orders of
magnitude: the closest STEP needs 88,852 more matched faces.

## Reproduce

```bash
# serialized evaluation (reuses the dyn-26 oracle; runtime stays outside git)
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  .venv/bin/python scripts/triage/build_issue83_wave6_csvs.py \
    --out-dir ~/.local/state/catpart-parser/coding-plan/runs/dyn-51 \
    --part-timeout-s 300 --resume'

# rebuild the committed CSVs from an existing runtime directory
.venv/bin/python scripts/triage/build_issue83_wave6_csvs.py --skip-evaluate

.venv/bin/python scripts/triage/check_issue83_wave6_csvs.py --selftest
.venv/bin/python scripts/triage/check_issue83_wave6_csvs.py --summary
.venv/bin/python -m pytest -q tests/test_issue83_wave6.py
```

## Scope and what this does NOT measure

* Only the TR-1700 oracle and the `dev` rules are touched; held-out v2 is
  never opened.
* This is face fidelity against CATIA, not the exact-SOLID metric: OCCT
  validity, volume error and the p95 surface-to-surface distance asked for
  by Issue #83 are not measured here.
* The oracle is reused byte-for-byte from dyn-26; only our own exports
  changed, which is exactly the post-cp-08c delta this note isolates.
