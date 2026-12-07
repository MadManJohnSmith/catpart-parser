# Evidence: assembly resolution, placement attribution and TR-1700 (dyn-46, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE (measured, with documented negatives).  The stem-exact
file resolution of dyn-36 is extended by an explicit, fail-closed
normalisation ladder; the 5,653 dev `missing-file` records and the 5,216 dev
`undecodable-placement` records are classified; two candidate placement
variants are measured and **not** implemented because the TR-1700 oracle
cannot validate them.  The nine TR-1700 assemblies are re-measured: the
resolver change moves no TR-1700 leaf.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv`
(370 products) plus the nine TR-1700 reference assemblies of the W9 snapshot
(derived data only).  The held-out split is filtered out before any path is
built and is never opened.
**Method**: `catpart.assembly.resolve.Resolver` (new) called from
`catpart.assembly.graph._FileIndex`; `scripts/triage/eval_assembly_resolution.py`
(one product at a time, 4 GB memory scope, manifest order, no randomness,
chunks of <= 40 dev products).
**Data**: `docs/evidence/data/assembly-resolution-missing-file.csv`,
`assembly-resolution-placements.csv`,
`assembly-resolution-tr1700-before-after.csv`.  Every number below is a row
there, a sum of rows, or arithmetic on rows.  The dyn-36 family
(`assembly-graph-*.csv`) is the "before" side.

Labels: **confirmed** = a hard count or an invariant; **candidate** = a
measured pattern below a law; **inference** = interpretation of measured
bytes; **negative** = measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Missing-file records classified | **5,653** |
| Resolved by the normalisation ladder | **162** (2.866%) |
| … whitespace / instance-ordinal / copy-suffix / separator | 9 / 113 / 7 / 33 |
| Resolved to a CATPart / a nested CATProduct | 126 / 36 |
| Ambiguous (stops the ladder, never guessed) | **5** (0.088%) |
| Absent (no candidate under any stage) | **5,486** (97.046%) |
| … of which path-shaped references (never matched by basename) | 127 |
| Placement records classified | **5,216** |
| Placement variants implemented | **0** (two measured, both rejected by the oracle gate) |
| TR-1700 leaves within 1 mm / 5 mm | **14 / 32** of 769 -> **14 / 32** (0 delta) |

One sentence: **the ladder resolves a real but small slice of the renamed
references (162 of 5,653) without guessing, the remaining 5,486 absent names
carry no name relation to any file under the search root, and no walk-exact
placement variant exists that the TR-1700 oracle can validate -- so the
TR-1700 pose result is unchanged at 14/769 within 1 mm (32 within 5 mm).**

---

## 2. Missing-file classification

dyn-36 resolved a reference only when the CATPart/CATProduct stem matched
case-insensitively; the 5,653 mismatches were `missing-file`.  The ladder in
`catpart.assembly.resolve` is cumulative and stops at the first stage with a
candidate: `exact` -> `whitespace` -> `instance-ordinal` -> `copy-suffix` ->
`separator`; one candidate resolves, several stop as `ambiguous`, none is
`absent`.  A path-shaped reference is matched as a relative path only
(stages `exact`/`whitespace`), never by its basename.

| label | rule | count | documents | sample |
| :--- | :--- | ---: | ---: | :--- |
| normalised | instance-ordinal/CATPart | 113 | 42 | `Adaptive.1 -> Adaptive.CATPart` |
| normalised | separator/CATProduct | 20 | 7 | `Geometrical Bundle1 -> GeometricalBundle1.CATProduct` |
| normalised | instance-ordinal/CATProduct | 16 | 15 | see CSV |
| normalised | separator/CATPart | 13 | 8 | `Touch_Rows_Wires -> TouchRows_Wires.CATPart` |
| normalised | whitespace/CATPart | 9 | 8 | `SP02_ALPHA5_SEPA2_(trouver-un-nom) -> … .CATPart` |
| normalised | copy-suffix/CATPart | 7 | 7 | `SP02_BETA_PROPU v1 -> SP02_BETA_PROPU.CATPart` |
| ambiguous | copy-suffix | 3 | 3 | see CSV |
| ambiguous | whitespace | 2 | 2 | see CSV |
| absent | none | 5,359 | 208 | `Part001`, `PDMData`, `CATHgr...Connector` |
| absent | path | 127 | 6 | `Manikin1.1/.../Longueur` |

Readings:

- **Resolved (confirmed)**: 162 records, split by stage: whitespace 9,
  instance-ordinal 113, copy-suffix 7, separator 33.  The dominant cause is
  the CATIA instance ordinal (`X.1` in the pool, `X` on disk), then separator
  spelling (`Geometrical Bundle1` vs `GeometricalBundle1`).
- **Nested products (confirmed)**: 36 of the 162 land on a `.CATProduct`, not
  a part (20 separator + 16 instance-ordinal); the walk then descends into
  them.  This is why the post-change graph reaches more products.
- **Ambiguous (confirmed)**: 5 records have more than one candidate at their
  first matching stage (a duplicated stem that differs only by whitespace or
  a copy suffix).  They stay explicit `ambiguous-file`, never a coin flip.
- **Absent (confirmed)**: 5,486 records match nothing under any stage.  Two
  measured families: internal part numbers with no relation to the saved
  file name (`Part001` vs `BracketMidVer3.CATPart` in `Dictor/HaneulMyo`) and
  non-file names (`PDMData`, `CATHgr...Connector`, `Symétrie d'assemblage`).
  127 are path-shaped (anthropometry parameter paths such as
  `Manikin1.1/Anthropometry.1/.../Longueur`); the path-only rule keeps them
  absent instead of matching a same-named file elsewhere.
- **Negative**: `exact` resolves 0 of the 5,653 -- the dyn-36 exact rule has
  no remaining case; everything it can match was already matched.
- **Inference**: an internal CATIA part number is only recoverable from the
  file's identity block, not from its name; the 5,486 absent references are
  the size of that identity gap for this corpus.
- **Post-change graph (confirmed)**: the 370 products now report
  `missing-file` 5,912, `ambiguous-file` 45, `shared-part` 56,
  `undecodable-placement` 5,469 and `walk-error` 1 (the `after-graph` rows).
  The total is larger than dyn-36 because 36 references now resolve to
  products whose own children were previously unreachable -- newly reached
  records, not new defects.  This run decodes no part mesh, so `empty-mesh`
  is not represented in the after rows (it is mesh-status, not structure).

---

## 3. Placement attribution (5,216 undecodable records)

Every `undecodable-placement` record of the dyn-36 walk is attributed to its
document-level cause by the walker's own reason string (the class is read
from `classification_detail`, never guessed):

| class | count | share | documents | meaning |
| :--- | ---: | ---: | ---: | :--- |
| position-unbound-8d81 | 2,651 | 50.824% | 210 | `_Position` 8d81 records exist but no 129-byte layer gates the ordinal binding |
| name-table-refusal-blocks-binding | 1,536 | 29.448% | 15 | a mix of shared connector frames / identity frames blocks the name-table law |
| name-table-count-mismatch | 517 | 9.912% | 16 | records != own(D) children |
| name-table-rotation-witness | 390 | 7.477% | 6 | shared bodies with a non-identity rotation witness a placement that cannot be attributed |
| legacy-129b-count-mismatch | 112 | 2.147% | 8 | 129-byte layer record count != positioned instances |
| not-in-document-set | 6 | 0.115% | 2 | stem duplicated in the search root, not part of the walk's document set |
| position-identity-slot / position-root-ref-excluded / position-unattributed / name-table-unattributed | 1 each | 0.019% each | 1 each | single-record remainders |

Sum of the counts = 5,216 (the dyn-36 `undecodable-placement` total).

### 3.1 Record shapes from the bytes

Two encodings carry poses; the census is `record-shape:*` rows (hexdump
excerpts are the first 64 bytes of a record in the CSV):

| shape | count | reading |
| :--- | ---: | :--- |
| 8d81 explicit marker / decoded | 2,014 / 2,014 | 3x3 rotation matrix + translation, run-length floats |
| 8d81 identity marker / decoded | 277 / 277 | constraint/connector placeholder frame |
| 8d81 rejected (run-length / rotation / translation) | 0 / 0 / 0 | **negative**: no malformed 8d81 matrix in dev |
| 129b `b51327` marker / decoded | 508 / 364 | 15 f64: translation, quaternion, 8 more |
| 129b `b51327` non-unit quaternion / near-unit | 142 / 2 | the 4 values are not a unit quaternion |
| 129b `b50327` marker / decoded | 69 / 47 | second marker variant |
| 129b `b50327` non-unit quaternion | 22 | same defect |
| 129b zero quaternion / bad separator | 0 / 0 | **negative** |
| 8d81 header-other | 1,510 | `8d81` not preceded by the explicit/identity header (ignored, not an instance _Position) |

Readings:

- **Matrix vs quaternion (confirmed)**: the 8d81 layer is exactly
  "matrix + translation" and the 129-byte layer exactly
  "translation + quaternion"; both are decoded, no third representation appears.
- **Float widths (confirmed)**: every decoded value is a run-length tag
  `e8`/`e7`/`e9` (0/1/-1) or `e6` + little-endian f64; the
  rejected-run-length count is 0, so no float32 or other width occurs.
- **Missing quaternion (negative)**: no zero-quaternion 129b record.
- **Non-unit quaternion (negative)**: 164 of 577 129b markers carry
  `|q|^2 != 1` (28.423%), e.g. `q = (0, 0, 1, 1)`; the fourth value is not a
  quaternion component there.  The layer is therefore not trusted for those
  records.
- **Units (negative)**: no placement record carries a unit token; the mm
  convention is the assembly-level W9 convention, and the TR-1700 frame
  column comes from the matcher's `JOIN_SCALES`, not from the bytes.
- **Nested instance poses (confirmed)**: composition is exact
  (`assembly = t + R @ local`); a leaf has no pose exactly when one edge on
  its path has none -- 433 of the 769 TR-1700 leaves.

### 3.2 Candidate variants (measured, not implemented)

| variant | dev instances | TR-1700 edges | decision |
| :--- | ---: | ---: | :--- |
| ungated-8d81 ordinal binding (bind the 8d81 layer when no 129-byte layer exists) | 722 | 0 | **rejected**: walk-exact in principle, but the oracle gate needs >= 30 leaves across >= 3 assemblies and this variant touches no TR-1700 edge |
| name-table placed law on the usable (non-connector) frames | 0 | 0 | **rejected**: no opportunity on either side |

Both are in `assembly-resolution-placements.csv` as `experiment:*` rows.  No
placement code changed.  Next experiment: an oracle with per-instance poses
for a product family where the 8d81 layer is the only transform layer (the
`diseño_3d` products of the legacy-129b class are the dev evidence), or a
connector-frame attestation that makes the name-table usable set walk-exact.

---

## 4. TR-1700 before/after

The committed dyn-36 summary is the before side; the after side is a fresh
build and matcher pairing (same nine roots, same Hungarian ownership join,
same `JOIN_SCALES`).  `MD-Medio-Stern` needed the 900 s assembly budget.

| assembly | leaves | with pose | paired | 1 mm | 5 mm | 1 mm after | 5 mm after |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BW-Flooding-compartment-sup | 44 | 33 | 5 | 0 | 0 | 0 | 0 |
| BW-section-bow | 66 | 66 | 66 | 3 | 4 | 3 | 4 |
| MD-Compart-02A-mtu | 10 | 10 | 10 | 0 | 4 | 0 | 4 |
| MD-Control-power-room | 151 | 50 | 50 | 3 | 5 | 3 | 5 |
| MD-MTU-16V-652-MB81 | 180 | 0 | 0 | 0 | 0 | 0 | 0 |
| MD-Medio-Stern | 209 | 101 | 101 | 8 | 19 | 8 | 19 |
| MD-swbd-panel-0A1w | 33 | 0 | 0 | 0 | 0 | 0 | 0 |
| VM-vela-Mast | 38 | 38 | 30 | 0 | 0 | 0 | 0 |
| submarine-Tr-1700-S42-vela-Mast | 38 | 38 | 27 | 0 | 0 | 0 | 0 |
| **all nine** | **769** | **336** | **289** | **14** | **32** | **14** | **32** |

Readings:

- **Negative**: every delta is 0 -- the normalisation resolves no TR-1700
  reference and no placement law changed.  The 1 mm fraction stays
  14/769 (1.821%), 5 mm 32/769 (4.161%).
- **Cause split of the remaining misses** (after columns): paired 289,
  no-oracle-solid 47, unpaired 0, no-pose 433.  The no-pose 433 dominate:
  one undecodable edge on the path is enough, and the search root's
  name-table documents carry most of them.
- The two assemblies with zero posed leaves (`MD-MTU-16V-652-MB81`,
  `MD-swbd-panel-0A1w`) stay at zero.

---

## 5. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| AR-01 | exact mode reproduces the dyn-36 totals (checker cross-check) | missing-file 5,653, undecodable-placement 5,216 | confirmed |
| AR-02 | the ladder resolves a missing-file reference | 162/5,653 (2.866%) | confirmed (measured) |
| AR-03 | the ladder leaves a reference ambiguous | 5/5,653 (0.088%) | confirmed |
| AR-4 | the ladder leaves a reference absent | 5,486/5,653 (97.046%) | confirmed |
| AR-05 | the 5,216 placement records are classified | 5,216/5,216 | confirmed |
| AR-06 | a walk-exact placement variant passes the TR-1700 oracle gate | no | negative |
| AR-07 | TR-1700 leaves within 1 mm | 14/769 (1.821%) | negative (unchanged) |
| AR-08 | TR-1700 leaves within 5 mm | 32/769 (4.161%) | negative (unchanged) |
| AR-09 | 8d81 records that fail to decode | 0 of 2,291 | negative |
| AR-10 | 129-byte records with a unit quaternion | 411/577 (71.231%) | confirmed (observed) |

---

## 6. Ranked next steps

1. **Identity-block resolution** for the 5,486 absent references: read the
   CATIA document identity (part number inside the file) and match it to the
   pool name.  This is the only route for `Part001` vs `BracketMidVer3.CATPart`.
2. **A placement order/ownership source** for the name-table bag
   (`name-table-*` classes, 2,444 records): the table is a bag, so a count
   match alone can never bind distinct bodies.
3. **An oracle for the ungated-8d81 ordinal variant** (722 dev instances,
   0 TR-1700 edges): it cannot pass the current gate by construction.
4. **Unit/frame convention** on the metre-clause TR-1700 exports: the
   reference centres sit three orders of magnitude below the composed leaf
   centres.
5. **129-byte quaternion layout**: 164 of 577 records are non-unit; the
   fourth double is probably not `qw` there.
