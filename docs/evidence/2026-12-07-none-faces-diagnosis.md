# What ARE the `none` faces, and which class is worth fixing first? (dyn-31, 2026-12-07)

Follow-up to the dyn-27 taxonomy
([2026-12-07](2026-12-07-unfitted-faces-taxonomy.md)): 254 `dev` parts
carry at least one closed-shell face group whose best surface family was
`none` -- 8,305 faces, 97.56% of the rejected area, and no new analytic
family can unlock those parts. The later support work did not remove
them: the torus/sphere note
([2026-12-07](2026-12-07-torus-sphere-support.md)) still counts 131
`none` parts among its 201 remaining `unfitted-faces`, and the wave-5
full dev run keeps the family at the top. This
note asks what those faces actually are and which of the six candidate
explanations the data supports.

Data committed with this note:

* [`none-faces-per-face-sample.csv`](data/none-faces-per-face-sample.csv)
  -- a seeded stratified sample of 2,000 of the 8,305 diagnosed faces
  (25 per class first, then hash order) with every per-face measurement.
* [`none-faces-per-part.csv`](data/none-faces-per-part.csv) -- one row
  per part (254), with the encoded per-class face counts and areas.
* [`none-faces-classes.csv`](data/none-faces-classes.csv) -- one row per
  class, recomputed exactly from the per-part rows.
* [`none-faces-greedy.csv`](data/none-faces-greedy.csv) -- the greedy
  class order, also recomputed from the per-part rows.
* [`scripts/triage/diag_none_faces.py`](../../scripts/triage/diag_none_faces.py)
  (`--selftest`, `--build`) generates the runtime JSONL and the CSVs;
  [`scripts/triage/check_none_faces_csvs.py`](../../scripts/triage/check_none_faces_csvs.py)
  (`--selftest`, `--summary`) is the hygiene/arithmetic check and
  [`tests/test_none_faces_csvs.py`](../../tests/test_none_faces_csvs.py)
  runs it in CI.

Every figure below is a cell or arithmetic over cells of those CSVs;
`check_none_faces_csvs.py --summary` prints the class table and the
greedy curve.

## Scope and split hygiene

Only the `dev` split was opened. The population is exactly the 254 rows
of the committed dyn-27 per-part CSV with `none_faces > 0` (149
`unfit_with_bspline_bytes` + 105 `unfit_other`), joined to their corpus
paths by `sha256`. All 8,305 dyn-27 `none` face keys were re-located in
the current `refine_face_groups` output (0 missing, 0 raw-group
fallbacks in the sample), so the diagnosis is of the same groups the
taxonomy counted. Held-out v1 was not read; held-out v2 was never
touched (the paths are refused structurally). Raw run artifacts stay
outside git under
`~/.local/state/catpart-parser/coding-plan/runs/dyn-31/`.

The corpus run used `ulimit -Sv 6000000`, batches of 5-25 parts and the
120 s per-part guard; parts that hit the guard were retried at 900 s.
All 254 parts ended `analyzed` (per-part `status`). The committed
per-part `elapsed_s` sums to 4,865 s, median 6.656 s, max 344.792 s.

## Method

Per `none` face group (triangles from the production refinement), the
diagnostic records:

* **size/shape**: area, area share of the part, triangle count, unique
  points, bounding-box diagonal and thinness, median triangle quality;
* **mesh defects** on coordinate-welded corners: degenerate-triangle
  share, non-manifold edges, boundary-edge share, flipped-normal share,
  inconsistent-winding share, dihedral-angle statistics;
* **normal variation**: area-weighted normal covariance eigenvalues and
  mean/max deviation from the mean normal;
* **principal curvatures** from a local quadric (Monge patch) fit at up
  to 60 sampled vertices, 8 neighbours each: median |k1|/|k2|, their
  coefficients of variation, Gaussian and mean curvature variation,
  developable/doubly-curved fractions, constant-Gauss/mean flags;
* **bicubic graph fit** in the face's own tangent frame (16 coefficients,
  over-determined at >= 32 points);
* **sub-clustering**: dihedral region growth (20 deg) plus a
  plane-RANSAC split, each substantial sub-region fitted for
  plane/cylinder/sphere (cone for the RANSAC remainder);
* **analytic re-fit** through the read-only `surface_fit` functions for
  plane/cylinder/cone/sphere/torus with three deterministic seed
  variants (full, reversed triangle order, half-stride). A variant counts
  only when it still references >= 99% of the face's unique vertices, so
  a fit on a subset is never evidence for the whole face;
* **robust re-fit**: trimmed refit of the closest analytic family,
  bootstrapped from a 90% subset, scoring inlier share and the maximum
  residual of the outliers;
* **sliver floor**: < 8 points, < 1e-3 mm2, bbox thinness < 1e-3 or
  median triangle quality < 0.02.

Each face is assigned exactly one class, in this priority: `f` (an
existing fit succeeds and production does not already fit the group),
`a` (over-merged), `e` (mesh defect), `b` (sliver), `c` (blend
signature), `d` (free-form), else `unexplained`.

## Headline

| class | faces | parts | none area share | parts whose only class is this | parts strictly unblocked |
|---|---:|---:|---:|---:|---:|
| `b_sliver` | 2,991 | 133 | 0.2255% | 59 | 7 |
| `unexplained` | 4,291 | 165 | 0.0276% | 47 | 20 |
| `d_freeform` | 586 | 54 | 47.4997% | 3 | 0 |
| `c_fillet_blend` | 429 | 91 | 52.2472% | 12 | 3 |
| `f_fit_failure` | 6 | 5 | 0.0000% | 0 | 0 |
| `a_over_merged` | 2 | 2 | 0.0000% | 1 | 0 |
| `e_tessellation` | 0 | 0 | 0.0000% | 0 | 0 |

(From `none-faces-classes.csv`; "strictly unblocked" means every other
rejected family of the part is already-supported plane/cylinder.)

By count the population is dominated by slivers and unproven smooth
patches; by area it is almost entirely blends and free-form patches:
the sample's largest face alone is 66.9% of the sample area and its ten
largest faces are 97.2% (arithmetic over `none-faces-per-face-sample.csv`).
The none faces are 20.521% of the total part area
(10,304,001,536.028 of 50,212,039,476.524 mm2, summed over
`none-faces-per-part.csv`).

The greedy order (`none-faces-greedy.csv`), where every step is the class
that adds the most fully-covered parts and then the most faces:

| step | class | parts covered | newly covered | faces covered |
|---:|---|---:|---:|---:|
| 1 | `b_sliver` | 59 | 59 | 2,991 |
| 2 | `unexplained` | 142 | 83 | 7,282 |
| 3 | `c_fillet_blend` | 196 | 54 | 7,711 |
| 4 | `d_freeform` | 247 | 51 | 8,297 |
| 5 | `f_fit_failure` | 252 | 5 | 8,303 |
| 6 | `a_over_merged` | 254 | 2 | 8,305 |

122 parts carry exactly one none-face class, 86 two, 30 three, 14 four
and 2 five; 30 parts are strictly unblocked by a single class
(`none-faces-per-part.csv`). 49 parts have no other rejected family at
all, so their none faces are the whole remaining surface story.

## What the classes are

**`b_sliver` -- 2,991 faces, the largest count class.** 613 of the 701
sampled sliver rows have at most 6 unique points (fewer than the 8 a
quadric needs), and 514 carry only the `few-points` reason, 155
`few-points+poor-triangles` (sample reasons; `none-faces-per-face-sample.csv`).
These are fragments produced by splitting, not surfaces: no fit can be
determined from them, and their median area is 1.11 mm2, so the absolute
1e-3 mm tolerance is a large fraction of their own size. They are not
fixable as surfaces; the fix is topological (below).

**`unexplained` -- 4,291 faces, the largest honest remainder.** In the
sample these are smooth single-region patches (all 2,000 sampled faces
have `n_subregions = 1`), median closest analytic residual 5.609 um,
with `bspline` the closest family for 603 of 1,051 sampled unexplained
rows, `revolution` 213, `torus` 159. Mixed curvature dominates (555),
then doubly curved (242) and ruled (219). They are too smooth to be mesh
noise and too curved for the single-chart graph test to prove free-form;
a parameter-space B-spline is the missing test, not another analytic
family.

**`d_freeform` -- 586 faces.** Every sampled `d` row is the "smooth
patch" tier: a single smooth region whose best generic graph fit is
within 1e-4 of the face diagonal. The stronger bicubic evidence succeeds
on 0 of the 2,000 sampled faces (`bicubic_ok`), so no face is claimed as
a low-degree patch -- the class is a free-form candidate, not a proof.

**`c_fillet_blend` -- 429 faces, but 52.25% of the none area.** They are
developable (83 ruled + 13 developable in the sample) with one curvature
near zero and the other non-zero and non-constant: the signature of a
variable-radius blend/rolling-ball surface, which no constant-radius
cylinder/cone can fit.

**`f_fit_failure` -- 6 faces only.** After gating on "production does not
already fit the group" and on seed-variant vertex coverage, the
seed-diversification story collapses: the sampled `f` rows are 4
cylinder fits and 2 robust fits. The earlier apparent backlog was
partial-coverage subsets and groups the current cone/torus support
already fits.

**`a_over_merged` -- 2 faces** and **`e_tessellation` -- 0 faces. No
group splits at 20 deg region growth (all 2,000 sample rows have one
region), and the plane-RANSAC split found two cases; the welded mesh has
no degenerate/flipped/non-manifold evidence left.

## Ranked recommendation

1. **`b_sliver` first (+59 parts, the largest part-count gain).** It is
   not a surface family: the concrete fix is to stop `refine_face_groups`
   from keeping a split child below the size floor (< 8 unique vertices
   or < 1e-3 mm2) and re-attach it to the parent/neighbour that has a
   fitted surface. That preserves the absolute 1e-3 vertex rule; a
   size-scaled tolerance would not.
2. **The B-spline emitter (`d_freeform` + most of `unexplained`).** The
   greedy's step 4 adds 51 parts from `d` alone, but the real target is
   the 4,877 faces in `d` + `unexplained`, all smooth non-analytic
   patches. Concrete method: a multi-span bicubic B-spline fit in a
   parameter chart (unwrapped normal/UV), seeded by the existing local
   graph fits, with span count chosen by residual -- not a single-chart
   graph polynomial.
3. **`c_fillet_blend` (+54 parts at step 3).** Extend the existing torus
   fitter to a canal surface (minor radius varying along the spine), or
   route it through the B-spline emitter.
4. **`f` and `a` are negligible** (5 and 2 parts at the tail).

## Honest negatives

* No face needed `e_tessellation`; the coordinate-welded topology is
  clean. The tessellation is largely non-indexed, so the raw
  duplicate-vertex ratio is not a defect and is not used.
* Over-merging is barely evidenced: region growth at 20 deg never splits
  a group, and only 2 faces passed the RANSAC test. Tangential merges
  (smooth seams) cannot be excluded by this test.
* `d_freeform` is a lower bound: the bicubic proof fails on every
  sampled face, so `d` only carries the scale-relative smooth-patch
  evidence.
* The `f` re-fits are budgeted: torus is skipped when the dyn-27 torus
  residual exceeds 1 mm (recorded per face as `refit_skipped`), so `f`
  is a lower bound on torus seed failures.
* The `unexplained` bucket is 4,291 faces (51.67% of faces but 0.0276%
  of the area). It is a statement about the test's power, not about the
  surfaces.
* A part whose only none class is `b_sliver` is not truly unblocked
  unless the fragment is absorbed; the 59-part figure assumes that
  topological fix.

## Reproduction

```bash
.venv/bin/python scripts/triage/diag_none_faces.py --selftest
.venv/bin/python scripts/triage/check_none_faces_csvs.py --selftest
.venv/bin/python scripts/triage/check_none_faces_csvs.py --summary
```
