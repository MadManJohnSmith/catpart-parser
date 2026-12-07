# Edge-spline and OCCT rule-2 root cause and fix (dyn-23, 2026-12-07)

Follow-up to the dyn-18 corner-refit note
([2026-12-07](2026-12-07-corner-refit-root-cause.md)): after that merge
the 477-part `dev` pilot stood at 363 exact-valid with 56
`edge-spline-exceeded` and 32 OCCT rule-2 failures. This note
diagnoses both cohorts on the merged base commit, fixes the defects the
measurements support, records the honest negatives, and reports the
fresh before/after count over the pre-registered 477 parts.

Data committed with this note:

* [`edge-rule2-diag.csv`](data/edge-rule2-diag.csv) — one row per part
  of the two committed failing cohorts (56 edge + 32 rule-2) plus the
  23 non-pilot wave-4 edge/BRepCheck parts and the dyn-18 regression
  `8eb6ba9a993a…` (112 rows). Each row
  carries the measured stage, the first failing edge's entity pair and
  geometry class, chain shape, coordinate magnitude vs the float32 ULP,
  surface-fit envelopes, the pre-fix conic-frame/sense signatures, the
  exact OCCT status and kernel facts, and the root-cause class.
* [`edge-rule2-before-after.csv`](data/edge-rule2-before-after.csv) —
  one row per part of the 172-part measured population: the 88 cohort
  parts, a deterministic 60-part sample of previously exact-valid
  parts, the 23 non-pilot wave-4 `edge-spline`/`BRepCheck` parts, and
  the dyn-18 regression `8eb6ba9a993a…` (`recovered`, `regression` are
  arithmetic over the cells).
* [`scripts/triage/diag_edge_rule2.py`](../../scripts/triage/diag_edge_rule2.py)
  (`--selftest`, `--summary`, `--build-before-after`) generates both
  CSVs. The diagnosis runs against a source snapshot of the base
  commit (`--src-root`), so the "before" side is reproducible after the
  fix.
* [`scripts/triage/check_edge_rule2_csvs.py`](../../scripts/triage/check_edge_rule2_csvs.py)
  (`--selftest`, `--summary`) is the hygiene/arithmetic check;
  [`tests/test_edge_rule2_csvs.py`](../../tests/test_edge_rule2_csvs.py)
  runs it in CI and pins the committed counts.

Every figure below is a cell or arithmetic over those two CSVs;
`check_edge_rule2_csvs.py --summary` prints the same numbers.

## Scope and split hygiene

Only `dev` parts were opened: the 477 rows of
`exact-step-wave3-pilot-parts.csv`. No held-out manifest and no
`heldout-v2` path was read; the runner's structural guard was not
bypassed. CATIA binaries and generated STEP files are not committed.

The 148-part manifest is the 56 committed `edge-spline-exceeded` rows
plus the 32 committed rule-2 rows (`BRepCheck_CheckFail` 26,
`BRepCheck_UnorientableShape` 5, `BRepCheck_FreeEdge` 1) plus every
sixth previously `exact_ok` row by sha (60 parts). Both runs used the
pilot invocation shape with a new out-jsonl:

```bash
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 6000000; CARGO_BUILD_JOBS=2 \
  PYTHONPATH=scripts/triage .venv/bin/python scripts/triage/exact_step_corpus_run.py \
    --split dev --manifest .tmp/manifest-148.csv \
    --corpus-root /home/alan/dev/catpart-corpus \
    --batch-size 25 --part-timeout-s 300 --resume \
    --out-jsonl .tmp/run/<base|fixed>/parts.jsonl \
    --taxonomy-csv .tmp/run/<base|fixed>/taxonomy.csv \
    --summary-json .tmp/run/<base|fixed>/summary.json \
    --emitter exact_step_emitter:emit_exact_step \
    --occ-python ~/.local/share/catpart-occ/bin/python'
```

The base run prepended a `git archive origin/main src/catpart` snapshot
to `PYTHONPATH`; the fixed run used the branch tree. One process at a
time under the machine-wide lock, 6 GiB virtual memory cap; the host
stayed well above the 6 GiB MemAvailable wait gate. The machine has no
`systemd-run --user` scope bus, so the shell `ulimit -Sv` replaced the
documented `MemoryMax` scope, as in dyn-18.

## Measurement re-baseline (important)

The committed dyn-18 after column is **not reproducible** on the merged
base commit for 46 of the 148 measured rows:

* 45 of the 88 committed failures (32 edge, 13 rule-2) are already
  exact-valid on the base tree;
* 1 of the 60 "previously exact" regression parts is an
  `edge-spline-exceeded` refusal on the base tree (and is recovered by
  this branch).

The committed after column therefore mixes pre-fix rows into the
after side (the shape a stale `--resume` JSONL produces). This ticket
measures both sides on the same base commit and the same 148-part
manifest:

| population | committed after | fresh base | fresh after |
|---|---:|---:|---:|
| 56 committed edge cohort | 0 | 32 | 39 |
| 32 committed rule-2 cohort | 0 | 13 | 21 |
| 60 regression sample | 60 | 59 | 60 |
| **measured 148** | — | **104** | **120** |

The pilot arithmetic is `363 → 423` on the committed basis
(`363 + 39 + 21`), and `407 → 423` on the fresh base measurement
(303 other committed-exact parts + 59 regression + 45 cohort parts).
The branch's measured gain is **+16 exact-valid** (15 cohort + 1
regression sample); 44 of the 60-point jump from 363 is the
re-baseline correction. No threshold or metric rule changed.

## Diagnosis

At base the 148 measured rows split as:

| status | edge cohort | rule-2 cohort | regression |
|---|---:|---:|---:|
| `exact_ok` | 32 | 13 | 59 |
| `edge-spline-exceeded` | 19 | 5 | 1 |
| `BRepCheck_CheckFail` | 4 | 6 | 0 |
| `BRepCheck_UnorientableShape` | 0 | 5 | 0 |
| `BRepCheck_FreeEdge` | 0 | 1 | 0 |
| rule-3 mismatch | 1 | 2 | 0 |

### Root-cause classes (first failure per part; 88 pilot rows)

| class | parts | measured mechanism |
|---|---:|---|
| `not-reproduced` | 45 | already exact on the base tree (see re-baseline) |
| `parallel-cylinder-tangent` | 12 | parallel cylinders tangent within the fitted radii; Gauss-Newton across coincident gradients stalls |
| `plane-cylinder-line-branches` | 8 | plane parallel to the axis; the decoded chain alternates between the two exact lines (0.004-1.2 mm branch gap) |
| `ellipse-placement-frame` | 5 | near-tangent plane/cylinder: the pre-fix ELLIPSE placement ignored the conic major axis (a `10^4-10^6` mm ellipse) |
| `nonparallel-cylinder-tangent` | 4 | near-tangent, slightly skewed cylinders: the quartic chord hides 0.01 mm vertex losses |
| `conic-arc-sense` | 4 | wrapped `atan2` span selected the long way round a conic (raw angle is not the ellipse parameter) |
| `unorientable-shape` | 4 | OCCT rejects the emitted shell; the base STEP carries 128 faces but OCCT repairs it into 136, 8 sliver faces coming from a plane with 9 holes |
| `checkfail-topology` | 3 | closed shell, exact-volume agreement (0.12-0.71% of the mesh), no conic/free-edge signature; OCCT reports invalid |
| `rule3-open-component` | 3 | the decoded mesh has an open component the exact writer drops; rule 3 measures the 2.71 / 63.8 mm missing geometry |

The edge rows record the edge type pair, coordinate magnitude and
float32 ULP (for example the `plane-cylinder-line-branches` samples at
|x| ~ 5,591 mm have a 4.88e-4 mm ULP, 16x the chain deviation of the
f32 noise), the fit envelopes, and the measured chain deviation.

### What the defects were

1. **ELLIPSE placement frame.** `_emit_placement` always derived the
   placement X axis from the axis alone. For an ELLIPSE the X axis is
   the major axis; with a near-tangent plane/cylinder the major axis is
   `R / |cos|` (up to `10^6` mm), so the emitted conic was a rotated
   copy tens of thousands of millimetres long. The vertices did not lie
   on it, and whole solids were inflated: e.g. `02ee15440279…` emitted
   198,976 mm³ against a 2,250 mm³ mesh at base. The fix passes the
   conic reference through `_emit_placement`; the emitted ellipse is
   the one the chain vertices satisfy.
2. **Conic parameterization and arc sense.** The conic trimming used
   raw `atan2` (the parametric angle only for a circle) and a
   wrapped-span sense test. A chain crossing the reference direction
   made `wrap(end-start)` `~2\pi`, so the emitter took the long way
   round; on the huge ellipses that alone inflated solids. The fix uses
   the eccentric anomaly `atan2(v/b, u/a)` for ellipses and unwrapped
   consecutive parameters in `(-pi, pi]`, with the endpoint span as the
   coverage test. This is what recovered the `conic-arc-sense` rows:
   `22027633f411…` differs from base only by two EDGE_CURVE senses,
   `f9fb32b75e67…` by 22, `3d9cb9548b01…` by 21.
3. **Tangent parallel cylinders.** Parallel cylinders intersect in
   zero, one (tangent) or two exact lines: the intersection of two
   circles in the perpendicular plane. The generic projection is
   singular at tangency, which is why it stalled at 1e-4-3e-3 mm.
   `_parallel_cylinder_lines` returns the exact line(s); the edge is a
   LINE when both vertices and interior samples are on it. Internal
   tangency (the larger cylinder containing the smaller) uses the far
   contact point, selected by the measured residual to the second
   surface.
4. **Fit-aware spline tolerance.** A projected spline is anchored to
   the two corner VERTEX_POINTs. dyn-18 accepts a corner seed inside
   the incident surfaces' declared fit envelope, so the anchor residual
   can exceed the fixed 5e-5 mm bound. The spline is now graded by
   `max(5e-5, measured endpoint residual)`, not by the idealization.
   This is the same measured floor dyn-18 adopted for corners.
5. **Degenerate near-tangent ellipse.** A plane/cylinder pair within
   the fit envelope of tangency can produce an ellipse whose major axis
   is `10^3-10^6` mm; two decoded branches meet in a hairpin, and a
   vertex can sit past the tip. When the pair is that degenerate and
   the emitted chord stays inside the declared fit envelope (measured
   at 17 samples), the edge is the tangent LINE. The measured surface
   distance gates the acceptance; the fixed examples pass rule 3.

The `2e-3 mm` corner budget, the `5e-5 mm` spline floor, the
`1e-3 mm` vertex-distance rule and the volume rules are unchanged.

### Fixes deliberately rejected (honest negatives)

Two tempting line approximations were implemented, measured and
**reverted to fail-closed**:

* `plane-cylinder-line-branches`: a single line through the endpoints
  would drop the interior branch vertices from the face trim. The
  measured rule-3 loss is 0.004-1.2 mm, far above the 1e-3 mm rule.
  The emitter keeps refusing `edge-spline-exceeded`.
* `nonparallel-cylinder-tangent`: the chord through the two vertices
  lies inside the fit envelope, but the decoded mesh vertices outside
  the chain are up to 0.01 mm from the trimmed face (rule 3). Reverted;
  these parts refuse.

Those two classes are the bulk of the remaining edge refusals. A real
fix would split the decoded chain/face at the branch transition and
represent both edges, which the triangle grouping does not provide.

## Result

| population | measured base exact | after exact | recovered | regressions |
|---|---:|---:|---:|---:|
| 56 committed edge cohort | 32 | **39** | 7 | 0 |
| 32 committed rule-2 cohort | 13 | **21** | 8 | 0 |
| 60 regression sample | 59 | **60** | 1 | 0 |
| **148 measured** | **104** | **120** | **16** | **0** |
| 172 measured (incl. wave-4) | **104** | **138** | **34** | **0** |

Recoveries by diagnosis class inside the pilot population:
`parallel-cylinder-tangent` 7 (6 cohort + 1 regression sample),
`ellipse-placement-frame` 5, `conic-arc-sense` 4. All 59 regression
parts that were exact at base are still exact; the one regression-sample
part that was an `edge-spline-exceeded` refusal at base
(`55ca53b026…`) is exact after.

## Wave-4 dev cross-check (outside the 477 pilot)

The wave-4 full-dev run (PR #127,
`exact-step-wave4-dev-parts.csv`) lists 32 `edge-spline-exceeded` and 35
`BRepCheck_*` parts across the 1,381 `dev` rows, including two dyn-18
regressions (`55ca53b026…` and `8eb6ba9a993a…`, both
`edge-spline-exceeded` on that branch). The 24 parts outside the 88
committed edge/rule-2 cohorts — the 23 non-pilot edge/BRepCheck rows
plus the pilot-corner regression `8eb6ba9a993a…` — were measured on the
same base and fixed trees:

| population | measured base exact | after exact | recovered | regressions |
|---|---:|---:|---:|---:|
| 23 non-pilot edge/BRepCheck | 0 | **17** | 17 | 0 |
| dyn-18 regression `8eb6…` | 0 | **1** | 1 | 0 |
| **wave-4 extras** | **0** | **18** | **18** | **0** |

Both dyn-18 regressions are recovered by this branch: `55ca53b026…` is
one of the 60 regression-sample rows (base `edge-spline-exceeded` →
exact), and `8eb6ba9a993a…` is the single `wave4-regression` row. The
wave-4 extras' diagnosis classes are
`ellipse-placement-frame` 15, `conic-arc-sense` 3,
`plane-cylinder-line-branches` 2, `unorientable-shape` 1,
`parallel-cylinder-lines` 1, `other` 1. Six remain after the fix:
four `edge-spline-exceeded` (two of them the plane/cylinder branch
negatives) and two `BRepCheck` failures (one unorientable, one shell
that OCCT reads as valid with no solid). These extra rows are outside
the 477 pilot and do not enter the `363 → 423` arithmetic.

Pilot arithmetic: **363 → 423 / 477** committed basis, **407 → 423 /
477** on the fresh base measurement (the 44-part difference is the
re-baseline above). No part in the regression sample regressed.

### Remaining failures after the fix (28 of the 148)

| after cause | count | note |
|---|---:|---|
| `edge-spline-exceeded` | 14 | 8 plane/cylinder two-branch, 6 near-parallel/near-tangent cylinder chords (the rejected approximations) |
| `BRepCheck_CheckFail` | 5 | closed shells with exact volume agreement (0.12-0.71% of the mesh); no conic/free-edge signature |
| `BRepCheck_UnorientableShape` | 4 | the four `R0805` resistor parts; OCCT splits the 9-hole plane into sliver faces |
| rule-3 open component | 3 | the mesh carries an open component the exact writer drops (2.71 / 63.8 mm missing geometry) |
| no solid / free edges | 1 | `3d0ec07206d0…`: OCCT reads the shell as valid but cannot build a solid; 3 free edges |
| worker | 1 | `b5e5546d27e6…`: the OCCT worker restarted after its timeout; the emitter side is now exact |

Two further negatives were measured and not fixed: the four
`R0805` unorientable shells remain unorientable after the conic and
placement fixes (the remaining defect is the multi-wire plane), and
the three open-component parts cannot be closed from the decoded
triangle soup without inventing topology. The `checkfail-topology`
rows are closed shells whose volume matches the mesh to 0.12-0.71%
with no free edges, off-conic vertices or huge ellipses; the OCP
binding exposes only `BRepCheck_Analyzer.IsValid()` for them (the
`BRepCheck_Result.Status()` list is unregistered), so the note records
that limit honestly rather than naming a sub-entity status.

## Honest negatives and what is not measured

* This is **not** the full `dev` split: it measures the 88 committed
  failures plus a deterministic 60-part sample of the 363 previously
  exact parts, not the 1,381 `dev` rows.
* The committed dyn-18 after column is not reproducible for 46 rows
  (see the re-baseline); the committed CSVs here carry both the
  committed and the measured cells.
* The two line approximations that would have raised the count were
  reverted; their parts still refuse (or emit and fail rule 3, in the
  earlier prototype). The failed `plane-cylinder-line-branches`
  attempt is recorded in the diag CSV, not shipped.
* The `worker` row is the OCCT worker's timeout/restart, not a
  deterministic emitter defect; it is not retried to manufacture a
  pass.
* The wave-4 extra rows come from a different branch's run
  (PR #127) and are measured here on the base and fixed trees; the
  `committed_cause` cell is that branch's status. They are reported
  separately and excluded from the pilot arithmetic.
* Held-out v1/v2 were not opened; no PR was opened for this branch.

## Reproduction

```bash
# Snapshot the base tree and re-run the pre-fix corpus batch.
git archive dd25e8f src/catpart | tar -x -C .tmp/base-src --strip-components=1
# then the runner invocation above with PYTHONPATH=.tmp/base-src:scripts/triage

# Regenerate the CSVs from the two runner JSONLs.
PYTHONPATH=scripts/triage .venv/bin/python scripts/triage/diag_edge_rule2.py \
  --src-root .tmp/base-src --run-jsonl .tmp/run/base-all.jsonl \
  --after-jsonl .tmp/run/fixed-all.jsonl --cohort both \
  --extra-parts .tmp/extra-parts.csv \
  --out docs/evidence/data/edge-rule2-diag.csv
PYTHONPATH=scripts/triage .venv/bin/python scripts/triage/diag_edge_rule2.py \
  --build-before-after --before-jsonl .tmp/run/base-all.jsonl \
  --after-jsonl .tmp/run/fixed-all.jsonl \
  --regression-ids .tmp/regression_ids.txt \
  --extra-parts .tmp/extra-parts.csv \
  --out docs/evidence/data/edge-rule2-before-after.csv
python scripts/triage/diag_edge_rule2.py --selftest
python scripts/triage/check_edge_rule2_csvs.py --selftest
python scripts/triage/check_edge_rule2_csvs.py --summary
.venv/bin/pytest tests/test_exact_solid_edge_rule2.py tests/test_edge_rule2_csvs.py -q
```

The runtime JSONL and the 148-part manifest live under `.tmp/` and are
not committed; the committed before/after CSV names the exact 148
parts, so the population is reproducible from the CSV.

## State

The edge-spline/rule-2 bottleneck moved from the conic placement and
sense defects to two topology families the decoded triangle grouping
cannot express (plane/cylinder branch splicing and near-parallel
quartic chords) plus four OCCT-unorientable multi-wire shells and
three open mesh components. The pre-registered exact-valid count is
**423/477 (88.68%)** on the committed basis, up from 363; the measured
base re-baseline is 407, so the branch's measured pilot gain is +16
with zero regressions; outside the pilot it recovers 18 of the 24
wave-4 edge/BRepCheck rows, including both dyn-18 regressions. The thresholds and metric rules are unchanged, and the
fail-closed refusals the measurement did not support were reverted.
