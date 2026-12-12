# dyn-129: L1/L2 Dev census and the honest E5 ceiling (2026-12-11)

**Status**: COMPLETE for the census and the 0xf1 re-measurement; no E5
decoder law was shipped. Branch `fleet/dyn-129-l2-l1-ceiling-to-100`, base
`main @ 26544e3`.

**Scope**: the 101 L2 Dev failures and the 6 L1 Dev failures of the pinned
accepted run `20261212T020324Z-9a461f` (baseline = last accepted row in
`fitness/history.jsonl`). The 6 L1 failures and the 101 L2 failures overlap
on 4 CATParts, so the census has 103 unique file rows.

## Baseline (pinned report)

| Metric | Value |
| --- | --- |
| L1 Dev clean | 1745 / 1751 (6 failures: 5 missing-invariant, 1 crash) |
| L2 Dev parts | 1280 / 1381 (101 failures: 72 `empty-mesh`, 19 `missing-geometry-store`, 10 `empty-geometry-store`) |
| L2 Held-out | 100% |
| L3 | 23 / 23 |

The Dev-only signature sweep over all 1381 L2 parts reproduces this
exactly (1280 pass, 72 `empty-mesh`, 29 store errors), so the pinned report
is the reference for any before/after comparison on this branch.

## Census

`docs/evidence/data/dyn-129-census.csv` (103 rows), built by
`scripts/triage/build_dyn129_census.py` from the pinned report, the
manifest, the committed reference-plane census and the E5 record index.
Every row carries `detector_does_not_discriminate`: one explicit line per
class stating what the detector cannot decide.

| Disposition | Rows | Meaning |
| --- | --- | --- |
| `reference-plane-only` | 39 | bounded-surface census says only unbounded reference planes |
| `store-ausente` | 25 | no located geometry store (5 of these are also reference-plane-only) |
| `no-e5-geometry` | 21 | no E5 `e5 0d` record at all (geometry may live in another container) |
| `e5-candidate-no-link` | 10 | E5 bodies exist but no class-1 link owns them |
| `e5-candidate-0xf1` | 2 | winner body has 0xf1 fillet surfaces |
| `stub` | 6 | L1 non-clean: not a CATIA V5 container / header invalid |

The 44 reference-plane-only parts of
`docs/evidence/data/reference-plane-only-parts.csv` split 39 + 5 in this
census (5 are `empty-geometry-store` rows), which is why the census joins
the two sources instead of trusting the store error alone.

### What the census reproduces

Of the 101 L2 failures, 48 are documented negatives: 44
reference-plane-only parts and 4 non-CATPart stubs. That leaves
**1333 / 1381 (96.5%) as the honest L2 ceiling**, independently
reproduced from the CSV. The remaining 53 are open: 2 `0xf1`, 10 no-link,
21 no-E5, 20 non-reference store parts.

## 0xf1 fillet family: re-measured, not shipped

The two failing files are the census' `e5-candidate-0xf1` rows:

- `SP02_BETA_Support-Servo-Para.CATPart`: winner body 45 faces,
  `0xc8:16;0xc9:18;0xf1:11`, kinds `1:6;2:3;3:2`.
- `SP02_ALPHA_Bague-Vissage-Propu.CATPart`: winner body 17 faces,
  `0xc8:3;0xc9:10;0xf1:4`, kinds `2:4`.

Measured structure (supporting the route-map diagnosis):

- Each 0xf1 record is 44 bytes with 5 references and a 28-byte tail whose
  first u16 is the kind. ref0 is the underlying surface: a cylinder
  (`0xc9`) for kind 1, a torus (`0xcc`) for kind 2, a corner record
  (`0xcb`) for kind 3. ref1/ref2 are the two bounding surfaces and
  ref3/ref4 the p-curves.
- The p-curves reference the **0xf1 record id**, not the underlying
  surface. Evaluating a kind-1 p-curve with the 0xf1 id as the surface
  key and the ref0 cylinder payload reproduces the paired plane p-curve's
  endpoints exactly (`pairs=1;match=1;worst=0` in the census row). This is
  positive evidence for the kind-1 `(u, v)` identity at a seam vertex,
  but it is one pair, not a corpus-wide law.

Why nothing ships (fail-closed stays):

- Kind 1 is blocked by two more unmeasured forms before any surface law
  matters: its loop tails are the `82+6e` bounded form on a **cylinder**
  (today accepted only for extrusions), and its edge-use tails use a byte
  (`0x29`) outside the measured tail set.
- Kind 2 needs a torus surface path (basis, parameter map and
  triangulation) that the decoder does not have; kind 3 references another
  0xf1 record and its law is unconfirmed.
- 0xf1 is necessary but not sufficient: both winner bodies also carry
  non-fillet faces failing at the edge level (Support-Servo
  `edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2`, Bague
  `edge-pc-0x96:2;edge-pc-0x97:2`).

No 0xf1 geometry was emitted; the decoder still rejects every 0xf1 face.

## Honest-ceiling proposal (for the owner, not imposed)

The current denominator counts parts whose bytes carry no bounded surface.
Two re-baseline options, both consistent with the L3 precedent:

1. **Recommended**: keep the raw L2 rate and add a second reported scalar
   `L2 documented-negative adjusted` that credits the 48 documented
   negatives (44 reference-plane-only + 4 non-CATPart stubs), i.e. the
   1333/1381 ceiling. The raw rate keeps climbing as open families close;
   the adjusted rate shows the honest distance to 100%.
2. Redefine the L2 denominator to exclude non-CATPart and
   reference-plane-only rows (1381 -> 1333). This reaches 100% only by
   construction for those rows and hides them from the headline; option 1
   keeps them visible.

The L1 analogue is smaller: all 6 L1 failures are stubs, so excluding
non-CATParts would make L1 1745/1745. That is a denominator decision, not a
decode.

Before any re-baseline of the remaining 53, each needs its own family
evidence: the 20 non-reference store parts and 21 no-E5 parts are not yet
proven blank, only unlocated.

## Reproduction

```
python scripts/triage/build_dyn129_census.py \
    --corpus-root /path/to/corpus \
    --out docs/evidence/data/dyn-129-census.csv
python scripts/triage/build_dyn129_census.py \
    --out docs/evidence/data/dyn-129-census.csv --check
```

Corpus binaries stay out of the repository; only the census CSV and the
builder are committed.
