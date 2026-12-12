# dyn-140: 0xf1 shadow census (2026-12-12)

**Status**: diagnostic only. No E5 decoder law shipped; `e5_planar.py` and
`export.py` untouched. Branch `fleet/dyn-140-f1-shadow-census`.

## Scope

Shadow validation over every Dev part whose winning E5 body contains at
least one 0xf1 surface (84 parts), re-derived from the manifest/corpus
rather than from the dyn-129 failing subset.

## Result

- Files with a 0xf1 winner body: **84**.
- Seam edges on 0xf1 faces: **3272**.
- Kind-1 evaluable seams: **56**, all exact (residual worst
  `2.86e-14`, median `1.78e-15`), tolerance `1e-6` (3D point distance
  between the kind-1 0xf1 p-curve evaluated on its ref0 cylinder and the
  paired p-curve endpoint).

Conclusion: the kind-1 `(u, v)` identity is confirmed corpus-wide, not
just on the single dyn-129 seam. All 56 evaluable kind-1 seams match to
machine precision.

## Remaining blockers (counts)

- `not-evaluable` (kind 1/4 edges whose parameter maps or p-curve
  evaluation do not yield a paired candidate): 2009.
- `torus-path-kind2`: 652 (kind 2 needs a torus surface path).
- `corner-patch-kind3`: 321 (kind 3 corner patches unconfirmed).
- `tail-0x29`: 210 (edge-use tail byte outside the measured set).
- `edge-ref-shape`: 16, `missing-records`: 7, `curve-refs`: 1.

## What is still missing before shipping

- Kind 1: the `82+6e` loop-bounds form on a cylinder and the unmeasured
  `0x29` edge-use tail.
- Kind 2: torus basis/parameter map/triangulation.
- Kind 3: corner-patch law on class-0xcb records.
- Kind 4: unmeasured (appears in 9 files; corrected 2026-12-12 per dyn-182 recount); no law proposed.

0xf1 remains necessary but not sufficient: winner bodies also carry
non-fillet edge failures. No L2 gain claimed.

## Reproduction

```
PYTHONPATH=src python scripts/triage/dyn140_f1_shadow_census.py \
    --corpus-root /home/alan/dev/catpart-corpus --out-dir docs/evidence/data
PYTHONPATH=src python scripts/triage/dyn140_f1_shadow_census.py --check
```

CSVs: `docs/evidence/data/dyn-140-f1-shadow-files.csv`,
`docs/evidence/data/dyn-140-f1-shadow-seams.csv`.
PY