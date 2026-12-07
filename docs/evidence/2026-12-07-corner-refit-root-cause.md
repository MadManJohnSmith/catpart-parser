# Corner-refit root cause and fix (dyn-18, 2026-12-07)

Follow-up to the cp-07c wave-3 pilot
([2026-12-06](2026-12-06-exact-step-wave3-pilot.md)): 185 of the 211
non-exact pilot parts refused with `corner-refit-exceeded` (183 of them
in `planar_cyl`). This note diagnoses every one of those parts, states
the fix, and measures the result on the same 477-part `dev` ceiling
slice. The pre-registered metric (plan §1 of the cp-07c coding plan) is
unchanged; no threshold was raised.

Data committed with this note:

* [`corner-refit-diag.csv`](data/corner-refit-diag.csv) — one row per
  failing corner of the 185 pilot refusals (5,164 rows), with the pilot
  gate, displacement, coordinate magnitude, float32 ULP, incident
  face/surface provenance, fit envelope, Jacobian rank/condition,
  per-face seed residual, the dyn-18 policy prediction, and the
  root-cause class.
* [`corner-refit-before-after.csv`](data/corner-refit-before-after.csv)
  — one row per pilot part (all 477), joining the committed cp-07c cells
  to the dyn-18 corpus run, so the 477-part before/after count and the
  remaining-cause table are arithmetic over committed cells.
* [`scripts/triage/diag_corner_refit.py`](../../scripts/triage/diag_corner_refit.py)
  (`--selftest`, `--summary`) generates the diagnosis CSV.
* [`scripts/triage/build_corner_refit_before_after.py`](../../scripts/triage/build_corner_refit_before_after.py)
  generates the before/after CSV from the runner JSONL.
* [`scripts/triage/check_corner_refit_csvs.py`](../../scripts/triage/check_corner_refit_csvs.py)
  (`--selftest`, `--summary`) is the hygiene/arithmetic check;
  [`tests/test_corner_refit_csvs.py`](../../tests/test_corner_refit_csvs.py)
  runs it in CI.

Every figure below is a cell or arithmetic over cells of those two
CSVs; `check_corner_refit_csvs.py --summary` prints the same numbers.

## Scope and split hygiene

Only `dev` parts were opened: the 477 rows of
`exact-step-wave3-pilot-parts.csv`. The diagnosis read no held-out
manifest and no `heldout-v2` path; the runner's structural guard was
not bypassed. CATIA binaries and generated STEP files are not committed.

The pilot note's invocation was reused with a new out-jsonl:

```bash
PYTHONPATH=scripts/triage .venv/bin/python scripts/triage/exact_step_corpus_run.py \
  --split dev --manifest ~/.local/state/catpart-parser/coding-plan/runs/cp-07c/pilot-manifest-477.csv \
  --corpus-root /home/alan/dev/catpart-corpus \
  --batch-size 25 --part-timeout-s 300 --resume \
  --out-jsonl .tmp/run/dyn-18/pilot-after.jsonl \
  --taxonomy-csv .tmp/run/dyn-18/taxonomy-after.csv \
  --summary-json .tmp/run/dyn-18/summary-after.json \
  --emitter exact_step_emitter:emit_exact_step \
  --occ-python ~/.local/share/catpart-occ/bin/python
```

One environment deviation: `systemd-run --user` has no scope bus on this
host, so the mandated `MemoryMax=8G` scope was replaced by a shell
`ulimit -Sv 8388608` on both heavy runs, one process at a time. The
runner stayed under roughly 1 GiB RSS; the host never approached the
6 GiB MemAvailable wait gate.

## Diagnosis

The 185 parts carry 5,164 failing corners. The first failure (the one
the pilot emitter actually refused on) is a 3-face corner for 165 parts
and a 4-face corner for 20. The seed Jacobian is rank 2 for 171, rank 3
for 11 and rank 1 for 3; only 10 first failures have condition above 10.
183 of the 185 seeds already lie inside their incident faces' declared
fit envelope (`max_mm`), which is the central fact: the surface fits do
contain the decoded corner; the refit is what leaves it.

The pilot used two fixed gates: a Gauss-Newton residual gate of
`1e-9 mm` and a displacement gate of `2e-3 mm`. The first failure fired
the residual gate for 163 parts and the displacement gate for 22.

### Root-cause classes (distinct parts, first failure)

| class | parts | evidence |
|---|---:|---|
| `degenerate-tangent` | 182 | rank 2/1 (or condition >10): G1 tangent or redundant coplanar constraints; the fit residual moves the exact intersection by `sqrt(2 R delta)` |
| `real-geometry-mismatch` | 2 | both `planar_only`; the seed itself cannot satisfy the fixed 3x3 plane solve inside 2e-3 mm |
| `precision-floor` | 1 | full-rank candidate accepted; the pilot's 1e-9 mm residual gate is below the measured fit/arithmetic floor |
| `bad-seed` | 0 | no full-rank, well-conditioned corner with a seed inside the fit envelope lands on a distant branch |
| `wrong-face-set` | 0 | 4-face corners are legitimate overdetermined sets (rank 3); no incident face misses its own fit envelope on a first failure |
| `other` | 0 | — |

The corner-level classes over all 5,164 rows are
`degenerate-tangent` 5,088, `real-geometry-mismatch` 17,
`precision-floor` 54, `bad-seed` 5. Every first failure is therefore
one of the three mechanisms above; the corner-level rows show that a
part can contain several.

### The dominant mechanism: G1 tangent corners

At the representative `dcd7535d97…` corner 0 the incident set is a
plane, a cylinder and a perpendicular plane. The plane normal and the
cylinder radial gradient coincide at the seed (a G1 tangency); the
fitted cylinder radius is `1.51e-6 mm` off, inside its own `2.34e-6 mm`
fit envelope. The untruncated damped normal equations take the
`sqrt(2 R delta)` slide: `4.97e-3 mm` of displacement, 652 float32 ULPs
at that 83 mm vertex, and they settle at a least-squares residual of
`3.66e-6 mm` — above the fixed `1e-9 mm` gate and above the fit
envelope. Across the 163 residual-gate first failures the surviving
residual is a median 0.25× the fit envelope: the fixed 1e-9 mm gate is
the only thing rejecting the corner, because it is five orders of
magnitude below the surface fits' declared accuracy.

### The float32 hypothesis: measured, then falsified as the binding gate

The decoded tessellation is float32. At `|X| ~ 1e4 mm` one
representable step is `9.77e-4 mm`, and the pilot slides above the fixed
2e-3 mm gate on 1,245 corners of 117 parts. 58 of those corners, over 13
parts, need only 2.23–4.70 float32 ULPs (magnitudes 5,269–10,466 mm).
A scale-aware *displacement* allowance `max(2e-3, 8 × float32 ULP)`
was implemented and A/B-tested over all 185 failures: it changed
**zero part outcomes**. The reason is that those corners' seeds are
inside their fit envelopes and are already kept by the fallback
described below. That branch was reverted; the pre-registered 2e-3 mm
displacement threshold is untouched. The float32 floor that *is*
adopted applies to the residual gate (one ULP), not to displacement.

### Reconciliation with cp-07d

The parallel forensic ticket
([cp-07d](2026-12-07-exact-step-wave3-forensics.md), branch
`origin/fleet/cp-07d-wave3-forensics`) re-ran the 185 failures on a
later checkout and split them 157 residual / 27 displacement / 1 now
passing. This diagnosis, pinned to the pilot solver, splits the *first*
failure 163 residual / 22 shift. The two agree on the mechanism:

* my independent residual/ULP arithmetic over the diag CSV gives
  143/163 first failures within one float32 ULP, median 0.072 ULP;
  cp-07d reports 142/157 within one ULP, median 0.036 ULP;
* every shift failure is far above representation noise (cp-07d:
  65–37,522 ULP; my all-corner measurement: 2.23–5.95e7 ULP, with only
  58 corners in the 2.2–4.7 ULP float32 band);
* the 12 parts that still refuse with `corner-refit-shift-exceeded` are
  real displacement mismatches, not precision: they are the connector /
  HDR / bracket family, not the sub-ULP tangent family.

The split difference is a base-commit and counting difference, not a
disagreement: cp-07d's checkout already makes 12 edge and 1 corner
pilot rows exact (their Finding 5), and it counts all failing corners
while this CSV reports the first failure per part. The before/after CSV
is branch-local to the pilot commit; it does not inherit cp-07d's 13
already-fixed rows, so its before column remains the committed pilot
state.

cp-07d's gate-level rescue upper bound (142 at k=1, up to 148 at k=8)
is not an exact-valid gain. Applying the k=1 ULP residual floor here
turns the 11 remaining residual refusals into 3 exact, 7
`edge-spline-exceeded` and 1 rule-2 failure: **+3 exact-valid**, not
+142. Downstream edge curves and OCCT rules absorb the rest. That is
the measured reconciliation.

### Honest negatives

* The two `planar_only` remainders (`5cf386c5c4…`, `346091a9df…`) have
  seed residuals at their planes' fit envelope and 3x3 solutions 3.0e-3
  and 1.0e-1 mm away. They still refuse, now with the specific
  `corner-refit-shift-exceeded` label.
* The pilot's 6 `rule3` and 1 `worker` rows are untouched: they are not
  corner-refit defects, and all 7 still fail the same way.
* The diagnosis replica is pinned to the pilot solver
  (`exact_solid._refit_corner` at `24f609b`); the current module is not
  used for the "before" side, so the committed CSV stays reproducible
  after the fix.

## Fix (in `src/catpart/brep/exact_solid.py`)

1. **Truncated-SVD solve.** Mixed PLANE/CYLINDER corners now use the
   merged dyn-10 `quadric_intersections.solve_corner_svd` (rank cutoff
   `1e-2`) instead of the fixed-damping normal equations. A near-null
   tangent mode is discarded rather than divided by, so the candidate
   no longer takes the `sqrt(2 R delta)` slide. The all-planar 3x3 path
   is unchanged for cp-06 byte compatibility.
2. **Input-precision and fit-aware residual limit.** A candidate is
   validated against
   `max(1e-8 mm, 32 · eps · |p|, 1 · float32 ULP(|p|), max incident FaceSurface.max_mm)`
   — the declared surface-fit envelope, the float64 arithmetic floor at
   the vertex magnitude, and one float32 ULP of the decoded input. The
   1e-9 mm absolute gate is replaced by measured precision; the ULP
   term is the cp-07d-evidenced floor (143/163 first failures are
   sub-ULP in this branch's own CSV).
3. **Fit-consistent seed fallback.** If the candidate misses either the
   fixed 2e-3 mm shift budget or the residual envelope, but the decoded
   seed already sits inside the incident faces' fit envelope, the seed
   is kept (zero movement, `action=seed`). On a G1 corner that is the
   decoded position; a spurious exact-intersection slide is not.
4. **Specific, fail-closed labels.** The corner stage now refuses with
   `corner-refit-shift-exceeded`, `corner-refit-residual-exceeded`,
   `corner-refit-degenerate` or `corner-refit-non-finite` (all sharing
   the `corner-refit-` prefix, so the taxonomy stays groupable). A
   corner outside both budgets still refuses: the cp-06 planar 0.01 mm
   negative still raises `corner-refit-shift-exceeded`, and a tangent
   corner whose residual exceeds measured precision still raises
   `corner-refit-residual-exceeded`. One old negative was re-scoped:
   moving a G1 tangent vertex 0.01 mm *along the flat direction* changes
   the surface residual by only ~5e-6 mm (about one float32 ULP at
   40 mm), so no surface-only refit can call it a displacement; the
   rank-truncated solver follows the decoded mesh and the test now pins
   that (the cp-06 *normal* displacement negative is unchanged).
5. **Regression tests.**
   [`tests/test_exact_solid_corner_refit.py`](../../tests/test_exact_solid_corner_refit.py)
   pins the three root causes with CI-safe synthetic corners: a
   large-coordinate fit-consistent slide keeps the seed, a G1 tangent
   fit error does not slide, a duplicate/coplanar surface set is
   rank-stable, and displaced/out-of-envelope corners still refuse. The
   two existing negative tests were updated to the specific labels.

The 2e-3 mm displacement budget, the three metric rules and the
validator are unchanged. The only tolerance change is the corner
residual floor (1e-9 mm absolute to the measured input/fit precision),
and the taxonomy gains the specific `corner-refit-*` sub-labels without
changing any existing class.

## Result

| population | before exact-valid | after exact-valid | recovered | regressions |
|---|---:|---:|---:|---:|
| all 477 pilot parts | 266 (55.77%) | **363 (76.10%)** | 97 | 0 |
| the 185 `corner-refit-exceeded` parts | 0 | 97 | 97 | — |

All 266 previously exact parts are still exact (`recovered` is 97; the
before/after CSV shows every previous `exact_ok` row still `exact_ok`).
The 97 recoveries are exactly the pilot `corner-refit-exceeded` cohort;
no other cohort changed status. 94 of them are recovered by the
truncated solver plus the fit-consistent seed fallback; the k=1 ULP
residual floor adds the last 3 (`8062a36e50…`, `97b7bc248e…`,
`8eb6ba9a99…`). The ULP floor also moves 7 formerly residual-refused
parts to `edge-spline-exceeded` and 1 (`a2028ca990…`) to OCCT rule 2;
that is the honest cost of the tolerance, and those parts were
failures before and after.

### Remaining failures over the 477 parts (after-cause counts)

| after cause | count | note |
|---|---:|---|
| `edge-spline-exceeded` | 56 | 17 pre-existing + 39 exposed by the corner fix; the next bottleneck |
| `BRepCheck_CheckFail` | 26 | OCCT rule 2 |
| `BRepCheck_UnorientableShape` | 5 | OCCT rule 2 |
| `corner-refit-shift-exceeded` | 12 | real displacement, ≥65 ULP; includes the 2 planar-only mismatches |
| `rule3` | 10 | 6 pre-existing + 4 exposed |
| `BRepCheck_FreeEdge` | 1 | OCCT rule 2 |
| `shell-non-manifold` | 2 | pre-existing |
| `worker` | 2 | 1 pre-existing + 1 timeout |

The 32 OCCT rule-2 failures are all in the formerly corner-refused
cohort, i.e. the corner fix exposes downstream topology defects; they
do not reduce the exact-valid count because those parts were already
failures. They are not counted as recoveries. Two families are
distinct:

* 13 `SpatialLoft-*` parts (SSadayuki) emit volumes 10–37× the mesh
  volume in magnitude, some negative (e.g. `37bda11634…`: 1.19e10 vs
  4.01e8 mm³), with `BRepCheck_CheckFail`. The meshes have only 38–41
  vertices and 10–11 faces; the emitted volume error is at the analytic
  face/edge trimming level, not at the corner-vertex level. This is a
  downstream topology defect exposed by reaching emission, not a
  corner-refit threshold effect.
* Four `povdoigt` parts emit three solids with the correct volume
  (`2.5544` vs mesh `2.5541 mm³`) but OCCT reports
  `BRepCheck_UnorientableShape`: an orientation/loop defect, also
  independent of the corner positions.

The 39 cohort parts that now fail `edge-spline-exceeded` are the
clearest next ticket: the corner bottleneck has moved to the S1∩S2
B-spline edge fit, exactly as the pilot note predicted for the 17
pre-existing rows.

## Reproduction

```bash
python scripts/triage/diag_corner_refit.py --selftest
python scripts/triage/diag_corner_refit.py --summary
python scripts/triage/check_corner_refit_csvs.py --selftest
python scripts/triage/check_corner_refit_csvs.py --summary
.venv/bin/pytest tests/test_exact_solid_corner_refit.py tests/test_corner_refit_csvs.py -q
```

The before/after CSV is regenerated from a runner JSONL with
`scripts/triage/build_corner_refit_before_after.py --after-jsonl
<runtime>/pilot-after.jsonl`; the runtime JSONL is not committed.

## State

Corner refit now distinguishes three measured failure mechanisms,
keeps the decoded corner when it is already inside the declared surface
fit envelope, and refuses specific, groupable labels otherwise. The
pre-registered exact-valid count on the 477-part `dev` ceiling slice is
**363/477 (76.10%)**, up from 266/477 (55.77%), with 97 recoveries and
zero regressions. The dominant remaining causes are `edge-spline-exceeded`
(56) and OCCT rule-2 topology defects exposed by the newly reachable
emission (32), not corner refit. The 12 remaining corner refits are real
displacement mismatches (≥65 ULP), consistent with cp-07d's 27-corner
gate-level count; no scale-aware displacement tolerance was adopted.
