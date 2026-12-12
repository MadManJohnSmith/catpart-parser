# dyn-276: 0xf1 kind-2 (torus) and kind-3 (corner) law research (2026-12-13)

**Status**: research only, documented negative. Neither the torus kind-2
path law nor the corner-patch law can be tested from the committed
evidence, so neither is shipped. `src/` untouched; fail-closed unchanged.
Deliverable branch `fleet/dyn-276-0xf1-kind2-research` (pushed from the
isolated worktree branch `t3/dyn-276-0xf1-kind2-research`), base
`main @ ed2d23f`.

## Question

dyn-140 measured the 0xf1 family in shadow: kind 1 is confirmed
(56/56 evaluable seams exact, worst residual `2.86e-14`, median
`1.78e-15`), while kind 2 (torus), kind 3 (corner patch) and the `0x29`
edge-use tail stayed blocked. The route map proposes two laws for the
remaining kinds: the torus kind-2 map `theta = u/R_major, phi = v/2` on
the ref0 `0xcc` torus, and the kind-3 corner patch on the ref0 `0xcb`
record (axes scaled by the minor radius). Can the dyn-140 seam CSVs
prove or refute either law?

## Sources (committed only)

- `docs/evidence/data/dyn-140-f1-shadow-seams.csv` (3,272 rows) and
  `dyn-140-f1-shadow-files.csv` (84 rows), with
  `docs/evidence/2026-12-12-dyn-140-f1-shadow-census.md`.
- `docs/evidence/data/dyn-129-census.csv` (103 rows), with
  `docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md` (0xf1
  record structure and ref0 classes per kind).
- `docs/agents/l2-route-map.md` (the two claimed laws).

No corpus payload, no held-out v2 set and no runtime corpus were read.

## Method

`scripts/triage/dyn276_f1_kind23_evidence.py` reads the dyn-140 seam CSV,
isolates the kind-2/kind-3 rows and asks per row whether any evaluation
exists: `evaluable`, `exact`, `residual`, `n_candidates`. It joins seam
edges against kind-1 rows (any kind-1 seam, and evaluable kind-1 seams)
and checks that the two dyn-129 0xf1 rows are among the dyn-140 files.
Outputs: `dyn-276-f1-kind23-seams.csv` (973 rows),
`dyn-276-f1-kind23-summary.csv` (2 rows) and
`dyn-276-f1-law-verdicts.csv` (2 rows). `--check` recomputes the three
CSVs byte-identically from the sources; `--selftest` exercises the
evidence classifier on blocked, evaluable and residual-only fixtures.

## Result: documented negative

| kind | seams | files | faces | surfaces | edges | evaluable | exact | residual rows | max candidates | blocker |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 2 | 652 | 33 | 149 | 141 | 546 | 0 | 0 | 0 | 0 | `torus-path-kind2` |
| 3 | 321 | 23 | 67 | 67 | 271 | 0 | 0 | 0 | 0 | `corner-patch-kind3` |

Every kind-2/kind-3 seam carries exactly one blocker, none is evaluable,
none has a residual and no row ever collected a candidate p-curve
(`n_candidates=0` everywhere). Both laws are therefore
**UNPROVEN-UNREFUTED**: the evidence cannot prove them and cannot refute
them.

The zero is structural, not accidental. The dyn-140 census assigns the
blocker for kind 2/3 before reading the edge
(`dyn140_f1_shadow_census.py`, `if kind == 2: blocker = "torus-path-kind2"`
/ `elif kind == 3: blocker = "corner-patch-kind3"`), so it cannot produce
kind-2/kind-3 evidence by construction. No other committed artifact
carries such an evaluation either: only the dyn-140 CSVs and the dyn-182
recount checks contain the blocker labels, and the dyn-129 census column
`f1_kind1_seam_identity` is kind-1 only (non-empty for Support-Servo,
empty for Bague-Vissage-Propu, whose 0xf1 kinds are `2:4`).

## Exact gap per law

| law | claimed law | evidence rows | evaluable | verdict | missing input |
|---|---|---:|---:|---|---|
| `torus-kind2-path` | `theta = u/R_major, phi = v/2` on the ref0 torus (`0xcc`: centre, frame, `R_major 38` / `R_minor 2`) | 652 | 0 | UNPROVEN-UNREFUTED | `0xcc` payload parser + torus parameter map + paired p-curve endpoint truth |
| `corner-patch-kind3` | corner patch on the ref0 `0xcb` record (153 B, axes scaled by the minor radius) | 321 | 0 | UNPROVEN-UNREFUTED | `0xcb` record parser + patch parameter map + paired p-curve endpoint truth |

For the torus law the missing pieces are exactly: (a) a parser for the
`0xcc` payload (centre, orthonormal frame, major/minor radii), (b) the
torus parameter map itself, (c) at least one kind-2 seam with paired
p-curve endpoints in 3D to compare at the `1e-6` tolerance used for
kind 1. For the corner-patch law: (a) a parser for the `0xcb` record
(axes and minor-radius scale), (b) the patch parameter map, (c) paired
endpoint truth for at least one kind-3 seam.

## Cross-kind overlap does not rescue the test

Kind-2 seams share 115 edges with kind-1 seams and kind-3 seams share
166, but **zero** share an edge with an *evaluable* kind-1 seam (8 kind-2
files and 7 kind-3 files contain some evaluable kind-1 seam). The kind-1
ground truth never touches a kind-2/kind-3 edge, so no parameter values
transfer across kinds.

Inference (not a measurement): at the kind-1 yield (56 evaluable of 2,042
seams, 2.7%), 652 kind-2 seams would be expected to yield roughly 18
evaluable pairs once a torus path exists; the committed count is 0.

## What would change the verdict

- A kind-2 seam evaluated on the torus whose endpoints match the paired
  p-curve endpoints within `1e-6` would be the first positive evidence
  for the claimed map; a residual above `1e-6` would refute it.
- The same test on a kind-3 seam would decide the corner-patch law.

## Honest limits

- The negative does not refute either law: the census never evaluates
  them. It states that no committed evidence exists.
- Without corpus access the `0xcc` / `0xcb` payload descriptions are
  cited from dyn-129 and the route map, not re-measured here.
- Kind 4 is out of scope (257 seams over 9 files, also entirely
  non-evaluable).

## Reproduction

```
python3 scripts/triage/dyn276_f1_kind23_evidence.py --summary
python3 scripts/triage/dyn276_f1_kind23_evidence.py --check
python3 scripts/triage/dyn276_f1_kind23_evidence.py --selftest
```

`scripts/check.sh` runs the `--check` gate for this CSV family. This
ticket is CSV-only: no corpus, no STEP, no `src/` change.
