# Evidence: 44 L2 failures carry only unbounded reference planes — a documented negative and the honest L2 ceiling (2026-11-29)

**Date**: 2026-11-29
**Status**: COMPLETE corpus-wide (all 1,442 sha-verified `kind=part` manifest
rows measured: 138/138 L2-fail rows and all 1,304 L2-pass rows; RP-03 corpus-wide
0 / 1,304; RP-01 missing locally 0, sha mismatch 0). Documented negative: nothing
is decoded, nothing in `src/` or the exporter changes, no fitness scalar changes.
**Target**: the point-4 question "which L2 failures could a B-rep mesher
open without inventing extent?" (census `~/.local/state/catpart-parser/census-1128/`,
row-level why-census A, variant census V).
**Method**: probe `scripts/triage/probe_reference_plane_only.py` over every
sha-verified `kind=part` manifest row (corpus-wide: 1,442 rows, missing locally
0, sha mismatch 0), labelled with the
L2 status of `fitness/reports/20261125T161156Z-c85026.json`; corpus-free tests
`tests/test_reference_plane_only.py` (5); per-part data
`docs/evidence/data/reference-plane-only-parts.csv` (1,442 rows); claims
`docs/evidence/data/reference-plane-only-claims.csv` (`RP-01`..`RP-05`).
Read-only over the corpus.

**Source of the grammar.** The E5 `0D 03` record and topology layouts are taken
as hypotheses from the public cadmpeg CATIA V5 specification
(`docs/formats/catia.md` §9, CC-BY-4.0 — attribution: the cadmpeg project) and
measured here; the probe does not import that project. One measured
refinement is recorded below (§2).

---

## 1. Executive summary

| claim | measurement |
| :--- | ---: |
| RP-01 kind=part rows measured (sha-verified) | 1,442 corpus-wide (138 L2-fail, 1,304 L2-pass); missing locally 0, sha mismatch 0 |
| **RP-02 L2-fail rows whose only B-rep faces are unbounded** | **44 / 138** (all dev; 39 `empty-mesh`, 5 `empty-geometry-store`) |
| RP-03 L2-pass rows with the same verdict (control) | **0 / 1,304** |
| RP-04 L2-fail rows with ≥ 1 bounded E5 face (the point-4 target) | 39 / 138 |
| RP-05 faces the traversal could not resolve | 1,226 / 104,980 — all in L2-pass files, 0 in L2-fail files |

Every one of the 44 parts holds only faces whose loop parameters sit at the
writer's infinity sentinel: 36 hold exactly three faces (the default XY / YZ /
ZX reference planes, origin `(0,0,0)`, natural UV bounds ±1e7), 8 hold four to
seven (user planes, equally unbounded). None carries an A/B-family face
(`0x5f`) or loop (`0x62`) frame, and none carries a stride-8
`(30|b0) 04 04 ff` face-bound run. There is no bounded surface in the bytes:
**`empty-mesh` is the correct L2 outcome for these parts**, and a mesh for them
could only be invented (a 20 km square per reference plane).

## 2. The law the probe measures (fact unless labelled)

- E5 record: `e5 0d <flag> <cls> <sub> <u16le size> 00 00 <u32le id> <payload>`,
  walked by the committed `catpart.geometry.grid` admitted-run law over the
  `CATPrtCont` regions.
- **Lead law** (measured refinement of the spec's per-class leads): every
  topology record opens with `0x80 + n` followed by `n` reference tokens. The
  loop record has two writer forms: newer writers append the surface reference
  (`n = 2e + 1`, the spec's `0x81 + 2e`), older writers do not (`n = 2e`). A
  reader that assumes `0x81 + 2e` drops one edge per loop on the older form.
- Face `0x00` → loops `0x09` → edge-uses `0xff` (`85 support v0 v1 p0 p1 alloc`)
  → parameter bounds `0x0e`: `<0x80+n> refs`, then a value count that is a
  `0x80+k` byte (newer) or a `u32le k` (older), then `k × (f64le, u32le)`.
- Sentinel: `|v| ≥ 1e6`. Newer writers store ±1e7, older ones ±1e6.
- Verdict `reference-plane-only` = ≥ 1 face, every face `unbounded`, no
  `0x5f`/`0x62` A/B frame, longest FBB run < 3. A face whose references do not
  resolve is `unresolved` and never counts as unbounded (fail-closed toward
  "not a negative").

## 3. Consequence for the L2 ceiling (arithmetic, not a gate change)

The accepted L2 dev row is 1,247 / 1,381 = 90.30 %. Rows that cannot pass
without inventing geometry:

| population | dev rows | evidence |
| :--- | ---: | :--- |
| reference-plane-only (this note) | 44 | RP-02 |
| not a CATIA V5 container (`kind=not-a-catpart` per the runner: two stubs of 35 B / 40 B, an HTML page saved as `.CATPart`, one more non-V5 file) | 4 | the report's L1 rows; `CATIA/CATIA_vol/test_tolerence.CATPart` begins `<!DOCTYPE html>` |
| **total** | **48** | |

**Honest dev ceiling under the current definition: 1,333 / 1,381 = 96.52 %.**
The 100 % figure is not reachable on this corpus without inventing geometry.
This note does not change the denominator or any gate; whether the L2
population should exclude rows with no bounded surface is a separate owner
decision, and if taken it must be recorded as a re-baseline with both figures,
never as a climb.

## 4. What remains meshable (pointer)

RP-04: 39 L2-fail rows carry bounded E5 faces (planes and cylinders mostly);
they are the target of the E5 analytic-face work, which validates every law
against CATIA's own tessellation on L2-pass parts before any route is wired.

## 5. Limits and reopen criteria

- Measured corpus-wide on the full local corpus (RP-01: all 1,442 `kind=part`
  rows present and sha-matched, missing locally 0, sha mismatch 0). The two
  L2-fail rows absent from the earlier local pass are now measured and both are
  verdict `other` (A/B-family frames present, 0 E5 faces), so the negative
  count stays 44: `PalmDown5motors2` (238 MB, standard-nested spine, not E5;
  447,067 `0x5f` / 447,074 `0x62` frames) and `cachete_soporte_mirror`
  (615 `0x5f` / 692 `0x62` frames; its bytes now sha-match the manifest).
- RP-03's control is corpus-wide: all 1,304 L2-pass rows measured, 0 with the
  verdict.
- Reopen if any `reference-plane-only` part is shown to carry a bounded surface
  in a family the probe does not walk (a new face carrier), or if a passing
  part ever receives the verdict.

## 6. Reproduction

```bash
.venv/bin/python -I scripts/triage/probe_reference_plane_only.py \
    --report fitness/reports/20261125T161156Z-c85026.json
.venv/bin/python -m pytest -q tests/test_reference_plane_only.py
```
