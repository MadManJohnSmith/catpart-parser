# Accepted L2 run after full-XYZ see-body support

**Run:** `20261211T083831Z-5ec009` · **measured:** 2026-12-11 08:38:31 UTC · **accepted:** yes

## Result

| Population | L2 passes | Rate | Change vs. accepted 2026-11-29 run |
|---|---:|---:|---:|
| Dev, 1,381 parts | **1,266/1,381** | **91.67%** | 17 gained, 0 lost |
| Held-out v1, 61 parts | **61/61** | **100.00%** | 4 gained, 0 lost |

The official no-regression evaluator accepted the row with reason
`L2 dev rose with L1 dev flat`. L1 stayed at 1,745/1,751 Dev and 73/73
held-out; L3 stayed at 23/23. A per-part SHA-256 join of the new report to
the previous accepted report (`20261129T192008Z-6b280b`) found 1,306
pass-to-pass parts, 21 fail-to-pass parts (17 Dev and 4 held-out), and no
pass-to-fail parts.

The L2 quality categories are also recomputed from this run's report:

| Dev class | Parts |
|---|---:|
| Pass, quality complete | 501 |
| Pass, declined geometry only | 25 |
| Pass, `dup-pin` inference only | 680 |
| Pass, both declined geometry and `dup-pin` | 60 |
| Fail, no mesh | 115 |
| **Total** | **1,381** |

The 115 failures consist of 86 `empty-mesh`, 19 `missing-geometry-store`,
and 10 `empty-geometry-store`. All 1,266 passes satisfy the existing L2
sanity gate; this is still a non-empty manifold-mesh measure, not a
geometric-completeness score.

## Follow-up on the remaining Dev failures

I grouped the 115 non-passing Dev rows from this report before considering
another score change:

- **86 `empty-mesh`:** all 86 carry the `no-surface-display` warning. Their
  decoded output is limited to points and/or law-pinned curve segments; the
  report has zero triangles for each. The existing display contract says
  these carriers are not a reconstructed surface, so they cannot pass L2
  without a newly supported, evidence-backed surface or connectivity law.
- **19 `missing-geometry-store`:** no CATStdCont store or validated nested
  stream store was found by the current probes.
- **10 `empty-geometry-store`:** the located store has no payload of a
  currently pinned geometry kind.

This follow-up did not change the score. It rules out treating the remaining
point/curve displays or empty stores as meshes merely to raise L2; further
gains need a new decoder law and its evidence, then another accepted full
fitness run.

As a targeted check of the curve-only possibility, I rescanned the 86
empty-mesh inputs with the committed display-carrier decoder. Only one part
has any law-pinned line segments (7,818 in `model/PalmDown5motors2.CATPart`).
Joining segment endpoints by their exact decoded f32 coordinates yields no
closed 2-regular component, so this evidence does not support filling those
curves into a surface. No score or decoder output changed in this diagnostic.

## Method and artifacts

The repository's `run_fitness` evaluator ran against the full manifest and
`/home/alan/dev/catpart-corpus`, using the Python engine and
`include_exact_step=False`. Exact STEP was not measured in this run. The
report uses corpus digest
`dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164`.
The accepted history row is in `fitness/history.jsonl`; its full report is
[`fitness/reports/20261211T083831Z-5ec009.json`](../../fitness/reports/20261211T083831Z-5ec009.json).

The report initially failed schema validation because pre-R15 detection
returns anchored tokens such as `V5R11` while the inspect and fitness
schemas only allowed CNEXTINFOS `V5RnnSPnHFn` tokens. The schema patterns
now accept both output forms, and continue to reject malformed tokens.

The measured Python see-body decoder files were:

| File | SHA-256 |
|---|---|
| `src/catpart/geometry/export.py` | `24c8e7fd4d421355cfe997938440d9927ba2f6384508ce50bf1d6bb30b3016b1` |
| `src/catpart/geometry/seebody_gp.py` | `4e613ad1af9b571d067bffe631e2516b448de4848cca590e5c784ca61e487ed3` |

The movement figures are a direct comparison between these two committed
fitness reports; they describe score movement and do not establish a
separate causal attribution for each newly passing part. Held-out v2 was
not evaluated.
