# Unfitted-face taxonomy: which surface family is actually missing? (dyn-27, 2026-12-07)

Follow-up to the wave-4 full-`dev` exact STEP run
([2026-12-07](2026-12-07-exact-step-wave4-dev-run.md)): 409 of 1,381 `dev`
parts were exact-valid (29.6162%), and the dominant non-exact family was
`unfitted-faces` (478 parts). This note asks, for the face groups the
production fitter rejects: **which surface family do they actually need,
and how many parts would each family unlock?**

Data committed with this note:

* [`unfitted-faces-per-part.csv`](data/unfitted-faces-per-part.csv) —
  one row per part of the population (515 dev parts: the two `unfit_*`
  ceiling bands with at least one closed shell), with the rejected-face
  counts, areas, per-family tallies and B-spline-class flag.
* [`unfitted-faces-families.csv`](data/unfitted-faces-families.csv) —
  one row per surface family (`plane`, `cylinder`, `cone`, `sphere`,
  `torus`, `revolution`, `bspline`, `none`): faces, parts, area and the
  parts unlocked if that family alone were supported.
* [`unfitted-faces-greedy-curve.csv`](data/unfitted-faces-greedy-curve.csv)
  — the greedy build order over the emitter capabilities with the
  cumulative surface-unlocked count and the optimistic exact-valid upper
  bound.
* [`scripts/triage/diag_unfitted_faces.py`](../../scripts/triage/diag_unfitted_faces.py)
  (`--selftest`, `--build`) generates the runtime JSONL and the CSVs.
* [`scripts/triage/check_unfitted_faces_csvs.py`](../../scripts/triage/check_unfitted_faces_csvs.py)
  (`--selftest`, `--summary`) is the hygiene/arithmetic check;
  [`tests/test_unfitted_faces_csvs.py`](../../tests/test_unfitted_faces_csvs.py)
  runs it in CI.

Every figure below is a cell or arithmetic over cells of those CSVs;
`check_unfitted_faces_csvs.py --summary` prints the same numbers.

## Scope and split hygiene

Only the `dev` split was opened: the 515 rows of the committed wave-4
parts CSV with `ceiling_class` in {`unfit_with_bspline_bytes`,
`unfit_other`} and `closed_shells > 0` (206 + 309). Those 515 are the 478
`unfitted-faces` parts plus 2 exact parts and 35 parts refused for other
causes (corner refit, OCCT shape check, edge-spline). The pre-registered
denominators are unchanged: 992 closed-shell `dev` parts and 409
exact-valid parts. Held-out v1 was not opened; held-out v2 was never
touched. CATIA binaries and generated STEP files are not committed; the
per-face runtime JSONL stays under
`~/.local/state/catpart-parser/coding-plan/runs/dyn-27/`.

The run was:

```bash
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 6000000
  CARGO_BUILD_JOBS=2 .venv/bin/python scripts/triage/diag_unfitted_faces.py \
    --resume --batch-size 25 --part-timeout-s 120 \
    --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-27/unfitted-faces.jsonl'
```

One JSONL row per face and one per part is streamed to
`~/.local/state/catpart-parser/coding-plan/runs/dyn-27/unfitted-faces.jsonl`
(flushed per part); the committed CSVs are a deterministic rebuild from it
(`diag_unfitted_faces.py --build`). A face is `none` when no family
reaches 1e-3 mm, and `ambiguous` when a second family also reaches 1e-3 mm
with a maximum residual within 2x of the best one (the Occam order still
picks the simpler family as `best`).

## Method

Per part, the production decode path is replayed: `export_mesh_with_faces`
→ `refine_face_groups` (the cp-04 plane + cylinder contract the emitter
actually calls) → `extract_closed_components`. Only rejected groups that
belong to a closed solid shell are diagnosed. Each rejected group is
fitted independently of `surface_fit`'s matchers with plain numerical
fits (PCA, Kasa, Gauss-Newton) for `plane`, `cylinder`, `cone`, `sphere`,
`torus`, `revolution` (quartic meridian profile) and a generic local
graph (`bspline`, up to quintic in the face's own tangent frame), and the
first family in Occam order reproducing every unique vertex within
1e-3 mm is recorded as its best family.

## Headline

513 of the 515 parts were analysed (2 hit the 120 s cap and stay `timeout`
rows); 21,376 rejected closed-shell face groups were classified. The
population is 206 `unfit_with_bspline_bytes` + 309 `unfit_other` parts,
all with a closed shell, i.e. the 478 `unfitted-faces` parts of the
wave-4 taxonomy plus 2 exact parts and 35 parts refused for other causes.

| family | class | faces | parts | parts unlocked alone | marginal over baseline |
|---|---|---:|---:|---:|---:|
| `plane` | baseline | 7 | 6 | 41 | 0 |
| `cylinder` | baseline | 31 | 13 | 41 | 0 |
| `cone` | analytic | 2,740 | 265 | 95 | 54 |
| `sphere` | analytic | 2,112 | 131 | 48 | 7 |
| `torus` | analytic | 2,208 | 179 | 57 | 16 |
| `revolution` | B-spline-class | 796 | 116 | 56 | 15 |
| `bspline` | B-spline-class | 5,177 | 180 | 49 | 8 |
| `none` | unclassified | 8,305 | 254 | 0 | 0 |

(From `unfitted-faces-families.csv`; "alone" is the population unlocked
with the baseline plus that one family, "marginal" subtracts the 41-part
baseline. The `plane`/`cylinder` rows are the supported baseline itself:
only 38 rejected faces fit a family the fitter already has, so
`unfitted-faces` is not dominated by fitter strictness on planes and
cylinders.)

Greedy build order over the emitter capabilities (each step adds the
capability unlocking the most parts; `bspline` covers both B-spline-class
families, which share one emitter):

| step | capability | parts unlocked | newly unlocked | upper-bound exact | % of 992 | % of 1,381 |
|---:|---|---:|---:|---:|---:|---:|
| 0 | baseline (plane + cylinder) | 41 | 0 | 409 | 41.2298 | 29.6162 |
| 1 | `cone` | 95 | 54 | 463 | 46.6734 | 33.5264 |
| 2 | `torus` | 139 | 44 | 507 | 51.1089 | 36.7125 |
| 3 | `bspline` (revolution + bspline) | 201 | 62 | 569 | 57.3589 | 41.2020 |
| 4 | `sphere` | 261 | 60 | 629 | 63.4073 | 45.5467 |

(From `unfitted-faces-greedy-curve.csv`; the upper bound is
`409 + (unlocked - 41)` and assumes every surface-unlocked part then passes
rules 2 and 3.)

The ranked plan is therefore: **cone first** (54 parts), then **torus**
(44), then the **B-spline emitter** (62, the largest single step once the
quadrics are in), then **sphere** (60). Optimistically all four take the
409 baseline to 629 exact parts (63.4073% of the 992 closed-shell
denominator, 45.5467% of 1,381).

## Honest negatives

* The upper bound is optimistic. A surface-unlocked part is only one whose
  rejected faces all have a family; it still has to pass the OCCT shape
  check (rule 2) and the vertex-distance rule (rule 3), and the emitter's
  `exact_types` contracts. The 39 baseline parts are the warning: only 2
  are exact, the other 37 are refused for non-surface causes
  (`BRepCheck_CheckFail` 12, `corner-refit-shift-exceeded` 12,
  `BRepCheck_UnorientableShape` 7, `edge-spline-exceeded` 4,
  `unfitted-faces` 2).
* 254 parts carry at least one `none` face and can never be unlocked by
  adding a surface family. The `none` class is 8,305 faces and 97.5572% of
  the rejected area: groups that are not a single smooth patch at all at
  1e-3 mm (they need splitting or a coarser criterion, not a new analytic
  family).
* 225 parts are B-spline-class (`revolution` or `bspline`); for 153 of
  them a `none` face is present too, so even the B-spline emitter alone
  does not unlock them.
* 6,683 faces are ambiguous: a second family also reaches 1e-3 mm within
  2x of the best residual. The Occam order picks the simpler family, so
  the counts for the more complex families are lower bounds.
* The fits are purely geometric over the decoded tessellation vertices;
  they do not prove the exact STEP parameterization is valid. Decoded
  B-spline surface records are not consulted (the production
  `refine_face_groups` call passes none), so a group that already has an
  exact decoded surface can still appear here as `bspline`.
* Two parts timed out at 120 s and contribute no family counts; they are
  kept in the per-part CSV as `timeout` rows.

## Reproduction

```bash
.venv/bin/python scripts/triage/diag_unfitted_faces.py --selftest
.venv/bin/python scripts/triage/check_unfitted_faces_csvs.py --selftest
.venv/bin/python scripts/triage/check_unfitted_faces_csvs.py --summary
```
