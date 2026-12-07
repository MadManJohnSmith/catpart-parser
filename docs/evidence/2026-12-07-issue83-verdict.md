# Issue #83 verdict: TR-1700 CATIA face fidelity of our exact STEP exports (dyn-26, 2026-12-07)

**Verdict: NOT MET.** 0 of the 9 TR-1700 reference STEPs reach more than 50%
matched CATIA faces; the acceptance criterion needs at least 5 of 9
(`docs/agents/exact-step-coding-plan-2026-12-06.md` §1, Issue #83). The
primary metric is the half-cylinder equivalence (CATIA splits a 360°
cylinder into two 180° faces); the strict 1:1 metric is reported next to
it and does not change the verdict.

Data:

* [`issue83-verdict-per-step.csv`](data/issue83-verdict-per-step.csv) - one
  row per reference STEP: oracle solids/faces, matched faces, percentages,
  Issue #83 flags, paired/complete solids, parts exported/failed with the
  failure-cause taxonomy and unmatched oracle faces per surface type.
* [`issue83-verdict-summary.csv`](data/issue83-verdict-summary.csv) - long
  format `section,key,count,fraction`: verdict counts, face totals,
  unmatched taxonomy by surface, reason and surface x reason, part-failure
  taxonomy and the optimistic support upper bounds.

Every figure below is a cell of those two CSVs or arithmetic over their
cells. Hygiene:
[`scripts/triage/check_issue83_verdict_csvs.py`](../../scripts/triage/check_issue83_verdict_csvs.py)
(`--selftest` corrupts a valid fixture on purpose and catches every
defect) with
[`tests/test_issue83_verdict.py`](../../tests/test_issue83_verdict.py);
it runs in `scripts/check.sh`.

## Method

The measured pipeline is our own:

```text
export_mesh_with_faces -> refine_face_groups -> render_exact_solid_step
    (scripts/triage/exact_step_emitter.py: emit_exact_step)
```

for every CATPart the committed W9 join
([`catia-step-oracle-join.csv`](data/catia-step-oracle-join.csv)) assigns
to the 9 reference STEPs, judged by the oracle matcher
(`scripts/triage/step_oracle_fidelity.py`).

* **Population**: 490 distinct CATPart stems in the join (all 490 resolve
  in `w9-sub/submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20`), 710
  STEP-part assignments over the 9 STEPs, 20,694 CATIA solids and 442,668
  CATIA faces.
* **Oracle**: the runtime `oracle_solids.jsonl` was regenerated with the
  post-dyn-17 `step_oracle_catalog.py` (AXIS2 field order fixed by dyn-16,
  per-instance poses and extents by dyn-17); the regenerated summary and
  join CSVs are byte-identical to the committed ones.
* **Pose**: `step_oracle_fidelity.walk_poses` + `_step_transforms` give each
  product instance its W9 pose and the inverse maps the placed CATIA solid
  back to the part frame; products without a placement keep the declared
  unit with an explicitly labelled identity pose.
* **Instances**: our pipeline's unit is the CATPart file. A CATPart
  instantiated N times is one export serving N identical instances, so each
  oracle solid is paired independently against the exported solids of its
  own CATPart (the matcher's optimal assignment, count gate, tolerance
  bands and half-cylinder equivalence decide; nothing is re-tuned).
* **Honest failures**: an emitter refusal (open shell, unfitted face,
  spline edge, ...) is recorded as an unmatched oracle face, never tuned
  away.

Runtime: one heavy process under the machine-wide
`flock /tmp/catpart-corpus-run.lock`, `ulimit -Sv 8000000`, per-part
`--part-timeout-s 300`. Emitted STEP text and the parts JSONL live under
`~/.local/state/catpart-parser/coding-plan/runs/dyn-26/`, never in git.

## Per-STEP result

| STEP | CATIA faces | matched (halfcyl) | % | solids paired | parts exported/assigned | part-failure causes | faces needed to cross 50% |
|---|---:|---:|---:|---:|---:|---|---:|
| BW-Flooding-compartment-sup | 8547 | 0 | 0.00% | 0 | 0/5 | unfitted-faces:5 | 4274 |
| BW-section-bow | 10018 | 171 | 1.71% | 7 | 6/66 | unfitted-faces:32;no-closed-shell:25;edge-spline-exceeded:3 | 4839 |
| MD-Compart-02A-mtu | 58206 | 546 | 0.94% | 196 | 4/10 | no-closed-shell:6 | 28558 |
| MD-Control-power-room | 73468 | 3266 | 4.45% | 365 | 50/151 | no-closed-shell:77;edge-spline-exceeded:13;unfitted-faces:11 | 33469 |
| MD-MTU-16V-652-MB81 | 68319 | 437 | 0.64% | 28 | 33/179 | unfitted-faces:59;no-closed-shell:56;edge-spline-exceeded:31 | 33723 |
| MD-Medio-Stern | 196231 | 8649 | 4.41% | 1320 | 74/209 | no-closed-shell:96;unfitted-faces:20;edge-spline-exceeded:18;loop-role-undecided:1 | 89467 |
| MD-swbd-panel-0A1w | 16510 | 84 | 0.51% | 27 | 6/33 | no-closed-shell:23;unfitted-faces:3;edge-spline-exceeded:1 | 8172 |
| VM-vela-Mast | 8222 | 2 | 0.02% | 2 | 5/30 | unfitted-faces:16;no-closed-shell:9 | 4110 |
| submarine-Tr-1700-S42-vela-Mast | 3147 | 4 | 0.13% | 2 | 5/27 | unfitted-faces:13;no-closed-shell:9 | 1570 |
| **TOTAL** | **442668** | **13159** | **2.97%** | **1947** | **183/710** | | |

Strict 1:1 is 13,087 faces (2.96%); the half-cylinder equivalence adds only
72 faces, so the verdict is not an artefact of the equivalence credit.

## What blocks each STEP from crossing 50% (ranked)

1. **Export coverage is the dominant blocker.** Of 429,509 unmatched
   CATIA faces, 422,299 (98.32%) are `missing_solid_export` - no exported
   solid could be paired to the instance. 527 of 710 STEP-part assignments
   failed (74.23%), by cause: `no-closed-shell` 301 (57.12% of failures),
   `unfitted-faces` 159 (30.17%), `edge-spline-exceeded` 66 (12.52%),
   `loop-role-undecided` 1.

2. **Geometry mismatch inside the solids that do pair** is the next
   family: `offset_or_radius_mismatch` 7,022 faces (1.63% of unmatched),
   `angle_mismatch` 101, `extra_or_missing_face_count` 83,
   `frame_unaligned` 4. `unsupported_surface_type` is 0: no part reached
   the writer's surface-type gate before topology/fitting refused it.

3. **Exotic surface families are not the bottleneck.** Unmatched faces by
   surface: `PLANE` 324,323 (73.27% of oracle faces), `CYLINDRICAL_SURFACE`
   94,676 (21.39%), `TOROIDAL_SURFACE` 4,031, `CONICAL_SURFACE` 3,555,
   `B_SPLINE_SURFACE_WITH_KNOTS` 1,886, `UNKNOWN` 679, `SPHERICAL_SURFACE`
   359. The unmatched pool is 94.65% planes and cylinders.

Per STEP, the largest unmatched family is `PLANE` in every row, and the
part-failure cause column of the table is the per-STEP ranking of what to
fix first (BW-section-bow and the vela-Mast STEPs are fitting-limited;
MD-Medio-Stern and MD-Control-power-room are shell-closure-limited;
MD-Compart-02A-mtu has only 10 assigned parts but 58,206 CATIA faces).

## Upper bound of B-spline / conic support (taxonomy only)

Optimistically assuming every unmatched face of a family would match once
that surface type is supported (no second-order gain from parts that would
newly export):

| scenario | extra faces | matched total | % of oracle faces | STEPs crossing 50% |
|---|---:|---:|---:|---:|
| today | 0 | 13159 | 2.97% | 0 |
| + B-spline | 1886 | 15045 | 3.40% | 0 |
| + conic (cone/sphere/torus) | 7945 | 21104 | 4.77% | 0 |
| + both | 9831 | 22990 | 5.19% | 0 |

The last column is the committed `upper_bound,steps_over_50_if_*` row. The
best per-STEP case even with both families fully matched is
submarine-Tr-1700-S42-vela-Mast at 27.80% (arithmetic over its per-step
cells). Supporting more surface types alone therefore cannot move the
Issue #83 verdict: the export failures (closed shells, face fitting, edge
splines) have to fall first.

## Reproduce

```bash
# runtime oracle (never committed)
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  .venv/bin/python scripts/triage/step_oracle_catalog.py \
    --steps-dir ~/.local/state/catpart-parser/w9-sub/<snapshot> \
    --w9-dir    ~/.local/state/catpart-parser/w9-sub/<snapshot> \
    --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl \
    --summary-csv /tmp/oracle-summary.csv --join-csv /tmp/oracle-join.csv'

# exports + matching + committed CSVs
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000
  CARGO_BUILD_JOBS=2 PYTHONPATH=scripts/triage .venv/bin/python \
    scripts/triage/issue83_verdict.py \
      --w9-dir ~/.local/state/catpart-parser/w9-sub/<snapshot> \
      --oracle-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl \
      --out-dir ~/.local/state/catpart-parser/coding-plan/runs/dyn-26 --resume \
      --part-timeout-s 300'

.venv/bin/python scripts/triage/check_issue83_verdict_csvs.py
.venv/bin/python -m pytest -q tests/test_issue83_verdict.py
```

## Scope and what this does NOT measure

* Only the TR-1700 oracle and the `dev` rules are touched; held-out v2 is
  never opened.
* This is face fidelity against CATIA, not the exact-SOLID metric: OCCT
  validity, volume error and the p95 surface-to-surface distance asked for
  by Issue #83 are not measured here.
* The per-instance pose depends on the W9 walk; instances the walk places
  with an identity pose are labelled and matched as such, so a missing
  placement shows up as a mismatch, not as a silent pass.
