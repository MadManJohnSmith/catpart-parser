# TR-1700 Pareto blockers and paired-solid mismatch forensics (dyn-67)

Branch: `fleet/dyn-67-tr1700-pareto-blockers-and-mismatch-forensics`
Base: `213f53532c2756feabfc0942c1c8636a2c33b4d8`

This note answers two questions about the Issue #83 target (**more than 50 %
of CATIA faces matched in at least 5 of the 9 TR-1700 reference STEPs**):

1. **Pareto blockers** -- which failing CATParts actually stand between each
   target STEP and 50 %, and what repair does each one need?
2. **Mismatch forensics** -- of the 7,484 `offset_or_radius_mismatch` and
   638 `angle_mismatch` faces of the dyn-51 wave-6 run, what are they, where
   are they, how large are they, and what mechanism explains them?

The short version: on the current join, `BW-Flooding-compartment-sup` **cannot**
reach 50 % even if every failing part is fixed (80.4 % of its CATIA faces have
no CATPart stem at all), while the other four target STEPs are reachable by
fixing **2, 7, 4 and 4** distinct CATParts respectively (an explicit upper
bound: it assumes a fixed part matches every one of its CATIA faces). The
mismatch population is dominated by a small number of multi-instance CATParts
whose paired solids match only ~3 of 10 faces. 75.2 % of mismatches are in the
far band (median plane offset 200 mm, median plane angle 25.7 deg) and only
3.8 % are sub-mm/sub-degree near misses, so they are counterpart/pairing
failures, not fit near-misses.

## Method and inputs

Read-only inputs:

| input | role |
| --- | --- |
| `~/.local/state/catpart-parser/coding-plan/runs/dyn-51/parts.jsonl` | per-CATPart export status/refusal of the wave-6 run (490 stems) |
| `~/.local/state/catpart-parser/coding-plan/runs/dyn-51/exported/` | 203 emitted STEP files |
| `~/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl` | CATIA oracle catalog (20,694 solids) |
| `docs/evidence/data/catia-step-oracle-join.csv` | product -> CATPart ownership |
| `docs/evidence/data/issue83-wave6-per-step.csv`, `issue83-wave6-summary.csv`, `issue83-verdict-summary.csv` | committed dyn-51 and dyn-26 verdicts |
| `~/.local/state/catpart-parser/coding-plan/runs/dyn-28/diag.jsonl` | earlier no-closed-shell diagnosis of 186 TR-1700 parts |
| `Submarine-Tr-1700-S42-Catia` snapshot | CATPart source files |

Runtime produced by this task (never committed):

* `runs/dyn-67/mismatch-faces.jsonl` -- one row per unmatched face whose
  reason is `offset_or_radius_mismatch` or `angle_mismatch` (8,122 rows),
  with the matcher's own measured `SurfaceDiff` (angle, distance, note);
* `runs/dyn-67/pairing.jsonl` -- one row per paired oracle solid (2,109);
* `runs/dyn-67/match-steps.jsonl` -- per-STEP reproduction counters;
* `runs/dyn-67/inspect-parts.jsonl` -- fresh lightweight per-part inspection
  (mesh, face groups, boundary, independent surface-family fits).

Reproduce:

```bash
python scripts/triage/diag_tr1700_pareto_blockers.py --match
flock /tmp/catpart-corpus-run.lock bash -c \
  'ulimit -Sv 8000000; python scripts/triage/diag_tr1700_pareto_blockers.py --inspect --resume'
python scripts/triage/diag_tr1700_pareto_blockers.py --build-csvs
python scripts/triage/check_tr1700_pareto_blockers_csvs.py --summary
```

The mismatch run reproduces the committed wave-6 verdict exactly: 7,484
offset faces and 638 angle faces, and every per-STEP matched-face count
(`BW-section-bow` 187, `MD-Control-power-room` 3,358, `MD-MTU-16V-652-MB81`
653, `MD-Medio-Stern` 9,264, `MD-swbd-panel-0A1w` 84, `VM-vela-Mast` 2,
`submarine-Tr-1700-S42-vela-Mast` 4, `MD-Compart-02A-mtu` 546,
`BW-Flooding-compartment-sup` 0).

## Pareto blockers

`oracle_faces` is the number of CATIA faces served by that CATPart in that
STEP (instances included); `flip` is the smallest number of distinct failing
CATParts whose full recovery would cross 50 %.

| STEP | CATIA faces | matched | flip | projected | reachable | max if all fixed | faces without CATPart |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| `BW-Flooding-compartment-sup` | 8547 | 0 | 5 | 21.94% | no | 21.94% | 6874 (80.4%) |
| `MD-Compart-02A-mtu` | 58206 | 546 | 2 | 51.52% | yes | 98.46% | 0 (0.0%) |
| `submarine-Tr-1700-S42-vela-Mast` | 3147 | 4 | 7 | 51.80% | yes | 93.45% | 0 (0.0%) |
| `VM-vela-Mast` | 8222 | 2 | 4 | 50.49% | yes | 79.55% | 1477 (18.0%) |
| `MD-swbd-panel-0A1w` | 16510 | 84 | 4 | 52.71% | yes | 65.28% | 0 (0.0%) |

`flip` is the greedy minimum over the failing CATParts of that STEP, ranked by
oracle face weight; `projected` assumes every face of those parts matches.

Reading the table:

* **`BW-Flooding-compartment-sup` is not a parser blocker.** Only 1,875 of its
  8,547 CATIA faces are owned by any CATPart in the join; the remaining
  6,874 (80.4 %) belong to products with `catpart_found=0`
  (`BW-Flooding-compartment-sup` itself, `BW-Cubierta-Superior-BY`,
  `BW-cubierta-principal-B`, `BW-Flange-Sup`, `BW-container-liferaft`,
  `BW-manhole-fwd`, ...). Even a perfect export of all five failing parts
  projects 1,875 / 8,547 = 21.94 %. It can only pass through assembly
  identity resolution of the missing CATParts, not through emitter fixes.
* **`VM-vela-Mast`** has the same, smaller problem: 1,477 / 8,222 faces
  (18.0 %) have no CATPart stem, capping it at 82.0 %.
* The other three reachable target STEPs have every CATIA face owned (0.0 %
  with no stem), so their blockers are genuinely exportable parts.
* `MD-Compart-02A-mtu` is the cheapest flip: two battery-bank CATParts
  (`MD-battery-Bank-PosiT-Negat-02A-03-B` and `-04-B`), 944 instances each,
  14,720 oracle faces each, carry enough faces on their own.

## Blocker census

The census holds 123 `(STEP, CATPart)` rows over 81 distinct CATParts: 85 rows
from the five target STEPs and 38 top-25 rows from the other four. The failure
mix (rows, oracle faces):

| refusal | rows | oracle faces |
| --- | ---: | ---: |
| `no-closed-shell` | 54 | 153,299 |
| `unfitted-faces` | 50 | 52,852 |
| `edge-spline-exceeded` | 18 | 40,835 |
| `loop-role-undecided` | 1 | 607 |

### `no-closed-shell` (54 rows)

Shape class (measured boundary, explicit precedence): `disconnected-shell` 50,
`open-sheet` 2, `wide-rim` 2. All 54 have `non_manifold_edges = 0`,
`duplicate_boundary_vertices = 0` and `t_junctions = 0`; the shells are open
but clean. Boundary statistics: median 42 edges (max 2,131), median 3 loops
(max 15), 172 planar and 61 non-planar loops, median 2 components (max 27).
Boundary edge length: median of per-part medians 2.98 mm, largest single edge
3,242.5 mm, largest total boundary 107,900 mm. The existing closure trials
(orientation / weld / T-junction / planar cap) close a solid for only 24 of the
54.

The two `MD-Compart-02A-mtu` flip parts
(`MD-battery-Bank-PosiT-Negat-02A-03-B`, `-04-B`) are identical in diagnosis:
42 boundary edges, 8 planar loops, 3 open components, 3.53 mm total boundary
(0.084 mm mean edge), no non-manifold edges, no duplicate vertices, no
T-junctions -- and no cap, weld or orientation trial closes a solid. The gaps
are sub-0.1 mm and planar, so this is a cap-rule rejection, not a wide rim.

### `unfitted-faces` (50 rows)

1,401 rejected face groups (1,226 of them in closed components). Independent
family fits of the rejected closed groups:

| best family | groups | parts |
| --- | ---: | ---: |
| `bspline` | 341 | 22 |
| `torus` | 180 | 11 |
| `revolution` | 40 | 13 |
| `cone` | 16 | 6 |
| `cylinder` | 5 | 5 |
| `sphere` / `plane` / `none` | 0 | 0 |

Nearest analytic family (even when outside tolerance): plane 19, torus 13,
cone 9, cylinder 5, sphere 4. So 381 groups need the B-spline-class emitter
(revolution or generic freeform) and 180 need torus support; sphere/plane are
never the answer. Three `MD-cobre-co*` parts are an honest negative: the bare
`refine_face_groups` pass fits every group, and the `unfitted-faces` refusal
only appears in the emitter's shell-closure context.

### `edge-spline-exceeded` (18 rows)

The emitter records only the class token (`parts.jsonl` refusal =
`edge-spline-exceeded`, re-running one part returns the same bare token). No
failing edge, surface pair or residual is exposed, so these are the least
diagnosable blockers; the census carries their oracle weight and elapsed time
only.

## Paired-solid mismatch forensics

8,122 CATIA faces are evaluated against a paired solid and still unmatched
for an offset/angle reason (7,484 + 638). Their breakdown by surface, band and
mechanism:

| reason | surface | far | intermediate | near-miss | axial-disjoint | seam |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| offset_or_radius | PLANE 6,128 | 5,201 | 643 | 284 | 0 | 0 |
| offset_or_radius | CYLINDRICAL 1,356 | 286 | 1 | 20 | 1,003 | 46 |
| angle | PLANE 635 | 619 | 12 | 4 | 0 | 0 |
| angle | CYLINDRICAL 2 | 0 | 0 | 0 | 2 | 0 |
| angle | B_SPLINE 1 | 1 | 0 | 0 | 0 | 0 |

Band totals: far 6,107 (75.2 %), axial-disjoint 1,005, intermediate 656,
near-miss 308, seam 46.

Mechanism (explicit precedence, see `classify_mechanism`):

| mechanism | faces | share |
| --- | ---: | ---: |
| rigid-frame pairing drift | 7,768 | 95.6 % |
| surface_fit parameter drift | 308 | 3.8 % |
| half-cylinder/seam | 46 | 0.6 % |

Magnitude, global quantiles over the 8,122 runtime face rows (mm for
offsets, degrees for angles; the committed CSV holds them per cell):

* PLANE offset: p10 4.91, p50 200, p90 735, max 4,610 mm;
* PLANE angle: p50 25.7, max 33.8 deg;
* CYLINDRICAL offset: p10 75.7 mm, p50 = p90 = inf (axial-disjoint or no
  counterpart at all);
* near-miss cells (sub-mm and sub-degree) hold only 308 faces, 3.8 % of the
  mismatch population; the 1,005 axial-disjoint faces are counted as pairing
  drift because their extents are compared in the instance frame.

Concentration by CATPart (offset / angle faces):

| CATPart | faces | reason |
| --- | ---: | --- |
| `Varrilla-Cobre-PsiT-Ngt-02A` | 992 | offset (315 axial, 23 seam) |
| `Varrilla-Cobre-PsiT-Ngt-02B` | 992 | offset (315 axial, 23 seam) |
| `Nut-Z04` | 493 | offset (84 axial) |
| `Nut-Z04B` | 493 | offset (84 axial) |
| `MD-Frames-middl-diesl-YL` | 394 | offset (198 axial) |
| `MD-battery-bank-02A-03-B` | 336 | offset |
| `MD-battery-bank-02A-04-B` | 336 | offset |
| `MD-Div-nut-Midd` | 405 | angle |
| `nuty-22` | 312 | offset |
| `MD-battery-bank-02A-03-A` | 294 | offset |
| `MD-battery-bank-02A-04-A` | 294 | offset |

The repeated-nut pattern is diagnostic: `Nut-Z04` is one 10-face export
(1 cylinder + 9 planes) instantiated 64 times across `MD-Control-power-room`
and `MD-Medio-Stern`; 42 of those instances match exactly 2 faces, 14 match 4,
6 match 3, and exactly one instance matches all 10-11. `MD-Div-nut-Midd` is the
same shape (56 instances, 54 of them matching 3 faces, one matching 11). A
single instance matching completely proves the exported geometry is right for
that instance; the rest fail because the per-instance pose/pairing does not
line up, not because the surface fitter cannot represent the faces.

The measured cause is a **pose-keying mismatch**: `walk_poses` keys each pose by
`instance_name`, but `_step_transforms` looks the pose up by the oracle
`product_name`. In `MD-Control-power-room` the only instance literally named
`Nut-Z04` has an identity placement, and all 32 oracle `Nut-Z04` solids are
evaluated with that one identity pose (verified: 32 solids, 1 distinct
transform, translation `(0, 0, 0)`). The other 31 true placements exist in the
walk under different instance names and are never used. The same collapse is
present for `MD-Div-nut-Midd` (28 solids, 1 identity pose). One instance
coinciding with the identity pose is exactly why one instance matches.

Paired-solid efficiency: 2,109 oracle solids were paired, covering 22,307
CATIA faces of which 14,098 matched (63.2 %), but only 337 solids are complete
and 913 solids match exactly 2 faces. The 420,361 `missing_solid_export`
faces are exactly the faces of unpaired solids (442,668 - 22,307), not
paired-but-mismatched ones.

## Why `angle_mismatch` jumped by 537 from dyn-26 to dyn-51

dyn-26: 101 angle mismatches (99 PLANE, 2 CYLINDRICAL).
dyn-51: 638 (635 PLANE, 2 CYLINDRICAL, 1 B-SPLINE). Delta +537 = +536 PLANE
+ 1 B-SPLINE.

The increase is a **reclassification, not a new geometric defect**. dyn-51
paired 162 more oracle solids (+20 exported CATParts): `MD-MTU-16V-652-MB81`
+72, `MD-Medio-Stern` +61, `MD-Control-power-room` +28 -- together +161 of the
+162. Those three STEPs now hold 634 of the 638 angle mismatches (99.4 %) and
6,745 of the 7,484 offset mismatches (90.1 %). Faces that were previously
unpaired (and counted as `missing_solid_export`) are now evaluated against a
paired solid; many have no corresponding face there, so they land in
`angle_mismatch` with a large angle (PLANE p50 25.7 deg) rather than a
near-band rotation. The PLANE unmatched total actually fell by 714; the
angle slice grew inside it.

## Ranked engineering fix plan

What each target STEP actually needs (from its flip set):

| STEP | flip set | repair class |
| --- | --- | --- |
| `MD-Compart-02A-mtu` | 2 `no-closed-shell` | small planar-rim cap closure |
| `VM-vela-Mast` | 4 `unfitted-faces` | torus + B-spline-class surface support |
| `submarine-Tr-1700-S42-vela-Mast` | 6 `unfitted-faces` + 1 `no-closed-shell` | torus + B-spline support, plus closure |
| `MD-swbd-panel-0A1w` | 3 `unfitted-faces` + 1 `edge-spline-exceeded` | torus + B-spline support, plus edge-spline policy |
| `BW-Flooding-compartment-sup` | 2 `unfitted-faces` + 3 `edge-spline-exceeded` | identity resolution first; still capped at 21.94 % |

Ranked by leverage:

1. **Oracle pose keying** (not a surface-fit problem). `walk_poses` keys by
   `instance_name` while `_step_transforms` looks up by `product_name`; 32
   `Nut-Z04` solids and 28 `MD-Div-nut-Midd` solids each share one identity
   pose. Key by a unique instance path and carry the per-oracle-solid
   instance. This addresses the 7,768 rigid-frame pairing mismatches and is
   a precondition for the measured 50 % figures to mean anything.
2. **Torus and B-spline-class surface support in `surface_fit`**: 180 torus
   groups and 381 revolution/freeform groups across the census. This covers
   three of the four `VM-vela-Mast` flip parts (`VM-Radar-42`,
   `Box-rail-guide-Snork`, `VM-base_Floor-Mast-K`) and most of the
   `sub-vela` and `MD-swbd` flip sets; the fourth VM part
   (`VM-mastil-comunication-151`) has no family within 1 mm (nearest cone at
   1.53 mm) and needs its own diagnosis. (The committed corpus-wide upper
   bound still says B-spline support alone flips no STEP, because these
   parts also carry torus groups -- the two must land together.)
3. **Closure of small planar rims**: the two `MD-Compart-02A-mtu` battery
   parts have 0.084 mm mean boundary edges and 8 planar loops that no cap
   rule accepts. Fixing the cap rejection flips that STEP on its own.
4. **Assembly identity resolution** for `BW-Flooding-compartment-sup`:
   6,874 of 8,547 CATIA faces have no CATPart in the join. No parser fix can
   pass this STEP; it is capped at 21.94 %.
5. **Edge-spline policy**: 18 census rows refuse with a bare token. It is
   the last part of the `MD-swbd-panel-0A1w` flip set and three of the
   `BW-Flooding` ones.
6. **Component-level reconstruction** for the open-sheet parts (e.g.
   `VM-Vela-only-YR`: 27 open components, 557 boundary edges, no planar
   loop) and sliver absorption for the remaining unfitted groups.

## Honest negatives and limits

* The `flip` counts are an **upper bound**. Pairing gates
  (`_counts_compatible`, bbox buckets, half-cylinder tiling) can still reject
  a perfectly exported part, and the current paired-solid match rate is only
  63.2 %.
* `edge-spline-exceeded`, `corner-refit-*` and `loop-role-undecided` refusals
  are recorded in `parts.jsonl` as bare class tokens. The emitter returns
  `refusal="edge-spline-exceeded"` with no residual or surface pair, so no
  exact error message / failing pair exists to report without new
  instrumentation.
* The no-closed-shell shape class is derived from the dyn-28 payload
  (boundary loops, planarity, components, closure trials) plus a fresh
  boundary-gap pass; it is a classification of measured boundary shape, not a
  proof of a specific decoder bug.
* Mismatch mechanisms are attributions from measured magnitude, not proven
  root causes. The band boundaries (1 mm / 1 deg near miss, 10 mm / 5 deg far)
  are stated in the script and keep large residuals from being presented as
  tolerance near-misses.
* The oracle weights per CATPart assume the join ownership is complete; where
  it is not (`BW-Flooding-compartment-sup`), the cap is reported explicitly.

## Verification

`flock /tmp/catpart-check-sh.lock env CARGO_BUILD_JOBS=2 RUSTC_WRAPPER= bash
scripts/check.sh` exits 0 on this branch: ruff, the full pytest suite, every
triage CSV checker, the cargo/port steps and the wasm-pack artifact tests.

## Artifacts

| file | content |
| --- | --- |
| `docs/evidence/data/tr1700-pareto-blockers-parts.csv` | 123 `(STEP, CATPart)` census rows |
| `docs/evidence/data/tr1700-pareto-blockers-mismatches.csv` | 263 mismatch cells, 8,122 faces |
| `docs/evidence/data/tr1700-pareto-blockers-summary.csv` | 277 reproducible aggregates |
| `scripts/triage/diag_tr1700_pareto_blockers.py` | runtime + CSV builder + selftest |
| `scripts/triage/check_tr1700_pareto_blockers_csvs.py` | width/aggregate checker + selftest |
| `tests/test_tr1700_pareto_blockers_csvs.py` | pins the checker, the aggregates and the selftests |
