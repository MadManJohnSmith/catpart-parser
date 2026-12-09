# Evidence: record-set exact STEP probe (dyn-81, 2026-12-08)

**Date**: 2026-12-08
**Status**: COMPLETE, opt-in research probe. Default exporters, caps,
thresholds and the TR-1700 fidelity matcher are untouched. `check.sh`
now includes the dyn-81 evidence checker.

**Question** (dyn-77 leftover): the 92 pre-registered record-set
components are closed manifold candidates, but the pilot exported only
meshes -- OCCT exact volume was explicitly missing. Do they survive the
existing exact topology/STEP renderer and the authoritative OCCT metric
(plan §1 rules 1-3), and what do the two fixed dyn-77 controls do on the
current baseline?

**Answer**: yes. **94/94 probed rows are `exact_ok`**, including
**92/92 record-set candidates**, in `dyn81-record-set-exact.csv`. Every
row is one OCCT solid, `BRepCheck_Analyzer` valid, zero free edges,
positive volume, with rule 3 inside the declared volume tolerance and
the 1e-3 mm vertex bound. These remain record-set CANDIDATES, not
proven CATIA bodies (`pool_group_count=0` in the dyn-77 summary).

## Scope

Dev split and the nine TR-1700 oracle STEPs only. Held-out v1 is the
final Ola 6; held-out v2 was never opened. The three dyn-76 CATParts and
the two controls are read read-only. No CATIA binary and no emitted
STEP file is committed: STEP text and the raw runner JSONL stay under
`~/.local/state/catpart-parser/coding-plan/runs/dyn-81/`.

## Method

Strictly opt-in adapter over existing code -- no rule is forked or
weakened:

- Components: `export_record_set_components` ->
  `exact_step_emitter._emit_from_groups` (the in-memory half of the
  corpus emitter: shell closure, `refine_face_groups`,
  `render_exact_solid_step`).
- Controls: the baseline `exact_step_emitter.emit_exact_step` path.
- Every emitted STEP: `exact_step_corpus_run._process_part` with
  `exact_step_validate.validate_exact_step` (plan §1 rules 1-3) and one
  sequential `PersistentOCCTValidator`.

The only adapter is the emitter: the corpus runner's contract is file
based, while a record-set component is already a decoded mesh in its
own local point/face id space. `_emit_from_groups` is exactly that
interface.

**Shell-set integrity (dyn-86)**: each unit is one complete record set,
and all of its closed shells go through one `extract_closed_components`
call, so `_group_solids` sees a cavity shell together with its outer.
`_reindex_face_keys` hands the renderer a `Mapping[int, FaceSurface]`
that is the identity on the component's unique local face ids; the
adapter refuses a face id split across components instead of probing a
renumbered solid. A cross-set bounding-box containment guard refuses the
run rather than probe an isolated shell; it passed for all three parts,
and the synthetic outer+reversed-inner unit test yields one solid with
one void.

**Rule-1 contract drift**: none observed on this cohort. All 984 emitted
faces were `PLANE` or `CYLINDRICAL_SURFACE`; no `SURFACE_OF_REVOLUTION`
or fitted B-spline appeared, and every `ADVANCED_FACE` name matched the
numeric `face[<id>] (decoded|fitted) rms=<x> max=<y>` form (rule 1 is
`1` on every row). The known drift areas therefore affect no candidate
here; nothing in the plan was amended.

## Results (from `dyn81-record-set-exact.csv`)

| Part | Rows | exact_ok | Solids/row | Faces/row | Surfaces | Provenance | rel vol err median | rel vol err max | tol max | max vertex dist mm |
| :--- | ---: | ---: | :--- | ---: | :--- | :--- | ---: | ---: | ---: | ---: |
| Nut-Z04 | 32 | 32 | 1 | 10 | PLANE 288, CYL 32 | decoded 285, fitted 35 | 1.4017e-02 | 1.4019e-02 | 5.1614e-02 | 1.4944e-04 |
| Nut-Z04B | 32 | 32 | 1 | 10 | PLANE 288, CYL 32 | decoded 283, fitted 37 | 1.2713e-02 | 1.2713e-02 | 4.5497e-02 | 5.6718e-05 |
| MD-Div-nut-Midd | 28 | 28 | 1 | 10 | PLANE 252, CYL 28 | decoded 252, fitted 28 | 2.4415e-02 | 2.4415e-02 | 7.2889e-02 | 1.0273e-05 |

Candidate totals: 92 rows, 92 exact, 92 solids, 920 faces (PLANE 828,
CYLINDRICAL 92; decoded 820, fitted 100). The mesh-volume shortfall
against OCCT (e.g. Nut-Z04 mesh 272.9634 vs exact 276.7895 mm3) is the
curved-face chord effect: `rel_volume_err` stays below the emitter's
declared `volume_tol_rel`, which is why rule 3 accepts it.

| Control role | Part | Status | OCCT | Solids | Faces | Volume mm3 | Mesh mm3 | Delta mm3 | rel err | tol |
| :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| previously-exact-control | TUBE (1) | exact_ok | ok | 1 | 4 | 779.115073 | 778.948337 | 0.166736 | 2.1405e-04 | 4.9636e-03 |
| refused-control | SP02_ALPHA5_SEPA2_RETENUE_ROULEMENT | exact_ok | ok | 1 | 60 | 3635.445016 | 3640.524866 | -5.079850 | 1.3954e-03 | 9.0895e-03 |

Finding: the refused control was selected by dyn-77's fixed rule from
`exact-step-wave5-dev-parts.csv`, where its status was `emitter_refused`
(`edge-spline-exceeded`). On this baseline it emits and validates
exactly; the CSV records the measured outcome, not the historical label.

## What this is not

- Not a claim that the 92 sets are CATIA bodies: `pool_group_count=0`, so
  a record set is a decoded token-node territory, not a proven body.
- Not a default-path change: only the opt-in record-set exporter and the
  existing exact pipeline are called; no exporter, cap, threshold or
  matcher was edited.
- Not a full corpus run: exactly the 92 pre-registered candidates and the
  2 controls were probed.

## Reproduction

```
.venv/bin/python scripts/triage/dyn81_record_set_exact.py --selftest
flock /tmp/catpart-corpus-run.lock bash -c 'ulimit -Sv 8000000; \
  systemd-run --user --scope -p MemoryMax=8G -p MemorySwapMax=0 \
  .venv/bin/python scripts/triage/dyn81_record_set_exact.py'
.venv/bin/python scripts/triage/check_dyn81_csvs.py
.venv/bin/python scripts/triage/check_dyn81_csvs.py --selftest
.venv/bin/python -m pytest -q tests/test_dyn81_record_set_exact.py
```

## Validation

`check_dyn81_csvs.py` reads the expected per-part counts and component
ids from `dyn77-record-set-summary.csv` and
`dyn77-record-set-components.csv` (never hard-coded), checks candidate
hashes against the dyn-77 summary and control hashes against the
pre-registered cohort, forbids held-out sources, enforces header order,
and requires `exact_ok == rule1_ok AND rule2_ok AND rule3_ok` with no
refusal on every row. It also recomputes every summary field from the
detail rows, re-checks the 180-row TR-1700 fidelity table stays
unchanged, and rejects tracked CATIA/STEP binaries. `--selftest` detects
tampered delta, `exact_ok`, rule, source-scope and summary rows.
