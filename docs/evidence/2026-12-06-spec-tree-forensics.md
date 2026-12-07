# Evidence: spec-tree forensics — the parametric records behind the framed names (dyn-14, 2026-12-06)

**Date**: 2026-12-06
**Status**: COMPLETE. The name framing is re-measured corpus-wide and the
record family behind the parameter names is decoded to a candidate layout
with a confirmed value slot; the feature-tree links are measured and stay
candidate/negative (no tree is reconstructed).
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv` —
**1,381 dev parts** and **370 dev products** (`split == "dev"`; the
held-out split is filtered out before any path is built and is never
opened). Every statement below is over that population unless a smaller
scope is named.
**Method**: `scripts/triage/spec_tree_forensics.py` (read-only, stdlib,
one corpus file at a time under a 4 GB memory scope, manifest order, no
randomness; deterministic, see §8).
**Data**: the eight `docs/evidence/data/spec-tree-*.csv` files (§9). Every
number in this note is a row there, a sum of rows, or arithmetic on rows.

Labels: **confirmed** = byte-measured law at >= 0.98 or a hard invariant;
**candidate** = measured below the bar or a plausible decode; **inference**
= interpretation of measured bytes, reasoning shown; **negative** =
measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Dev parts scanned | 1,381 (`spec-tree-files.csv` rows; 0 missing on disk) |
| Dev products scanned | 370 (manifest) |
| Framed names (the pinned `L = strlen + 1` law) | **539,329** on 1,378/1,381 parts |
| … feature-instance names | 7,082 on 1,021 parts |
| … attribute names (`_…`) | 46,255 |
| … class-like names | 301,609 |
| … parameter-value sites | **2,269** on 344 parts, 151 distinct names |
| … other framed names | 182,114 |
| Value endianness | f64 **little-endian** plausible 2,269/2,269; big-endian control 14/2,269 |
| Dominant value-record prefix | `80 ?? ?? ?? 00 e8 ?? 07 01` before `e6` (1,225 of 2,269 sites have that 9-byte prefix length) |
| bbox cross-check | 32 sampled parts, 31 exported; 311 sites checked: **78 fit, 0 violate**, 233 not dimensioned |
| Revision pairs (same repo + basename) | 187 groups; 27 share parameter names; 70 shared values equal within tolerance, **27 differ** (12 groups) |
| `e8`/`e9` id tokens | 51,540 tokens, 10,240 distinct, **6,415 multi-owner ids** vs 83.20 birthday-expected |
| Instance-suffix ordering | 167 comparable files, 137 strictly increasing |
| Products | 5,613 distinct framed names; constraint vocabulary `Coincidence` 459, `Offset` 266, `Fix` 97, `Angle` 437, `Contact` 9 occurrences |

The one-sentence state: **the framing law is confirmed; the parameter
value record is a candidate with its value slot confirmed by revision
pairs, bbox, name semantics and the endianness control; the feature-tree
parent/child links are not recoverable from the id tokens under the tested
models (negative), while the ids are demonstrably structured (confirmed).**

---

## 2. The framing law (confirmed)

The w4 law re-measured over all dev parts: a name is a maximal run of
`[A-Za-z0-9_.-]` bytes whose immediately preceding byte is `len(run) + 1`
(4..40). It is the same law for feature names and for parameter names;
the parameter items carry a `0xfe` marker before the length byte
(`fe <L> <name>`, measured invariant: `spec-tree-record-headers.csv`
row `param` has `inv_prefix_hex = fe`). 539,329 names validate corpus-wide
(`spec-tree-files.csv`, sum of `framed_names`); no file-specific law or
charset extension was needed.

- **Confirmed**: the charset and the `len = strlen + 1` promise hold for
  every counted name by construction of the scanner (`framed_names`);
  the pinned anchors (`00 07 Sketch`, `05 Pad1`, `09 Sketch.1`,
  `0b EdgeFillet`, `fe 12 EdgeFillet_Radius`) are unit-tested in
  `tests/test_spec_tree_forensics.py`.
- **Negative (bound)**: names longer than 39 characters are outside the
  pinned `L <= 40` law and are not counted; string values with spaces or
  parentheses are not names (the charset is identifiers only).

---

## 3. The value record (candidate, one family)

A parameter-name item is an `fe`-marked framed identifier that is followed,
before the next framed name, by a `e6` tag whose 8-byte payload decodes as a
plausible model value (finite, `1e-9 < |v| < 1e7`). The measured prefix
between the name and the tag is a record skeleton:

```
80 <u16le> <enum> 00 e8 <u8> 07 01 e6 <f64le>     the dominant family
81 e9 <u16le> <u16le> 04 01 <tag> <payload>       the second family
```

- **Candidate**: the `80 …` family is 1,429/2,269 sites and the
  `81 e9 …` family 211/2,269 (`spec-tree-parameter-values.csv`,
  `prefix_family`); the remaining 629 sites carry other prefixes. Prefix
  lengths: 9 B on 1,225 sites, 11 B on 368, 6 B on 278, 16 B (the cap,
  longer prefixes) on 94, and < 70 sites for each other length
  (`spec-tree-record-headers.csv`, `prefix_lengths`).
- **Candidate**: the e6-aligned modal skeleton for the dominant family is
  `80 ?? ?? ?? 00 e8 ?? 07 01 e6`; it matches 1,194/2,269 sites (52.6% of
  all sites, 97.5% of the 1,225 nine-byte sites). Within the nine-byte
  family, 1,209/1,225 = 98.7% share `80 ?? ?? ?? 00 e8 ?? 07 01`; the third
  varying byte is a small enum (0 on 929 sites, 4 on 117, 1 on 60, 9 on
  45, 3, 2, 6 …), the first two are the per-file u16 id, and `e8 c0 07 01`
  closes the prefix (`spec-tree-contexts.csv`, rows `value-site`/`e6`).
- **Inference**: the u16 slot is a per-record reference-like value, not a
  length: it takes many distinct values within a file and stays below
  2^16. No committed measurement ties it to the `e8`/`e9` namespace
  (§5.1 measures that namespace separately). The small enum at index 3 is
  a record/type discriminator (0 = the default family).
- **Negative**: no framed unit token (`mm`, `deg`, `Length`, `Angle`) sits
  in the value record: the bytes between the name and the tag are binary
  under the measured skeleton. The unit is carried by the parameter *name*
  (`Chamfer_Angle`, `Hole_Diameter`), and the format's documented units
  negative (`docs/format/payload-blocks.md` 5.3) stands.

Context rows are a deterministic sample, not every occurrence: at most 8
aligned contexts per category per file (32 for value sites), first in byte
order. The feature/parameter populations are small enough that the cap
binds only on the common attribute/class names.

---

## 4. Parameter values (candidate; sites confirmed independently)

### 4.1 Endianness and plausibility (confirmed within the candidate family)

Every one of the 2,269 detected values is a finite f64 in the model
envelope when read **little-endian**; the big-endian reading of the same
eight bytes is plausible on only **14/2,269 = 0.6%**
(`spec-tree-parameter-values.csv`, `be_plausible`). This is the measured
separator between a real value and a byte coincidence.

### 4.2 The vocabulary

151 distinct names (`spec-tree-parameter-vocabulary.csv`), 116 on >= 2
files and 69 on >= 5. By measured suffix family: angle 16, offset 7,
radius 6, diameter 5, length 4, thickness 4, depth 3, ratio 1, width 1,
distance 1, other 103. The most frequent:

| name | occurrences | files | values (first 8 distinct) | family |
| :--- | ---: | ---: | :--- | :--- |
| viewAngle | 314 | 313 | 13.49999; 13.499991; … (23 distinct) | angle |
| focus | 314 | 313 | 2.612436; 40.711853; … (122 distinct) | other |
| zoom | 314 | 313 | 9.6e-05; 0.000195; … (111 distinct) | other |
| Prism_EndLimit_Length | 80 | 80 | 2; 3; 3.175; 5; 8; 10; 11; 15 | length |
| LineAngle | 50 | 50 | 45; 90 | angle |
| LineValues | 47 | 47 | -80; -40; 10; 20; 200 | other |
| CenterMath | 43 | 43 | -820.044233; -310.249628; … | other |
| GSMPointOnPlaneValues | 42 | 42 | -500; -325.222; … | other |
| Hole_Diameter | 33 | 33 | 5; 6; 8; 9; 10; 12; 13; 15 | diameter |
| Hole_Depth | 33 | 33 | 2; 3; 5; 8; 10; 11; 15; 20 | depth |
| GSMPlaneValues | 32 | 31 | 20 | other |
| GSMPlaneOffset | 32 | 31 | -300; -25; -20; 4; 10; 20; 25; 40 | offset |
| EdgeFillet_Radius | 27 | 26 | 0.25; 0.5; 1.1; 2; 2.5; 5; 6; 20 | radius |

**Inference**: names ending `_Diameter`/`_Depth`/`_Radius`/`_Length` carry
PartDesign parameters (`Hole_Diameter`: 33 occurrences, 13 distinct
values, 5-60; `EdgeFillet_Radius`: 27 occurrences, 8 distinct values,
0.25-20), `LineAngle` values are exactly {45, 90} (degrees, not radians)
and `viewAngle` is dominated by 13.5 (23 distinct values, min 13.49999,
max 32.637) — the values are semantically consistent with their names,
which is the strongest non-geometric confirmation.

### 4.3 bbox cross-check (confirmed for the checked sites)

32 dev parts with value sites and size <= 2 MB were exported through the
parser's own summary (`export_mesh_with_faces`): 31 exported, 1 raised a
classified `ExportError` (`spec-tree-files.csv`, `bbox_status`). Of the
311 sites on those parts, 78 are dimension-bearing (length/radius/…): all
**78 fit inside the part's max bbox extent** and **0 violate it**
(`spec-tree-parameter-values.csv`, `bbox_ok`); the other 233 are camera,
colour or matrix values with no dimensional reading (`bbox_ok` empty).

### 4.4 Revision pairs (confirmed for 12 groups)

187 `(repo, basename)` groups hold more than one dev revision
(`spec-tree-differential-pairs.csv`). 27 groups share at least one
parameter name; 97 shared name occurrences split into **70 equal within a
1e-5 relative tolerance and 27 different** on 12 groups. The differing
pairs are real revision deltas of the same parameter, e.g.
`BundleSegment3.CATPart`: `CenterMath 328.297 != 445.937`,
`focus 771.67 != 4500.23`, `zoom 0.00539777 != 0.000925575`; `viewAngle`
13.499994 vs 13.500005 is the same 13.5 within the writer's noise and
counts equal. This confirms the *site* (same name → same record slot with a
different value) independently of the value decode.

**Inference**: `focus`/`zoom`/`CenterMath` are camera parameters; their
pair-to-pair differences are view-state deltas between saves, not shape
changes. The shape parameters (`Prism_EndLimit_Length`, `Hole_*`) show the
same site stability where revisions share them.

---

## 5. Links: ids, ordering, adjacency

### 5.1 The id tokens are structured (confirmed)

The refined token forms `e8 <u16le> 01` and `e9 <u16le> 04 01` (raw `e8`
bytes alone are payload noise) give 51,540 tokens and 10,240 distinct ids
over the dev parts. **6,415 ids are owned by >= 2 distinct names** against
**83.20** expected colliding ids under a uniform-random birthday model
(`spec-tree-links.csv`, row `id-collision`; the per-file expectation is
summed in the script). That is a 77x lift: the ids are a real shared
namespace, not noise.

**Candidate co-reference groups** (id shared by these record names;
`spec-tree-links.csv`, rows `id-coreference`):

| group | ids |
| :--- | ---: |
| `Mass`, `Volume`, `WetArea` | 241 |
| `focus`, `viewAngle`, `zoom` | 197 |
| `Position`, `yz-plane`, `zx-plane` | 161 |
| `_Component`, `_Connectors`, `_FtrList`, `_RepresentedBy` | 134 |
| `Constraints`, `ContourList`, `Geometries`, `ImportedGeometries`, `ProfileList` | 90 |

(the count is the number of distinct ids whose owner-name set is exactly
that group, `observations` in the CSV).

**Inference**: the groups read as *class/type* ids (attributes of one
kind share an id), not instance pointers: the largest groups are semantic
families, and the same id is shared by dozens of names.

### 5.2 Instance-suffix ordering (candidate, not a law)

For types with >= 2 numbered instances in a file, the byte order is the
numeric order on **137 of 167** comparable files (`spec-tree-links.csv`,
rows `instance-ordering`): Axis 1/1, Curve 9/9, Hole 1/1 and Pad 4/4 are
fully consistent, while Line 30/48, Offset 23/24, Point 65/72, Sketch 4/5,
Plane 0/2 and Pocket 0/1 are not.
**Inference**: the writer's byte order approximates the creation order but
is not it (the counter resets/reuses suffixes across bodies), so ordering
alone cannot reconstruct the tree.

### 5.3 Feature adjacency (candidate)

Within the next three feature names, the strongest lifts over the
deterministic rotation null (`spec-tree-links.csv`, rows
`feature-adjacency`): `Line->Axis1` 343 vs 106 (3.2x), `Line->Axis` 137 vs
44 (3.1x), `Circle->Axis1` 234 vs 86 (2.7x), `Point->Axis1` 253 vs 95
(2.7x), `Point->Pad` 357 vs 145 (2.5x), `Sketch->Pad` 289 vs 127 (2.3x).
`Sketch->Pad` is the expected profile-consumer pair; the others are
weaker and are kept as candidates only.

### 5.4 u32 counter slots (mixed, sample-size-bound)

For each feature type, the u32 slot (of rels -8..+4) that is strictly
increasing across instance order in the most files
(`spec-tree-links.csv`, rows `u32-counter-slot`): **Pad 4/4 confirmed**;
Line 24/46 and Axis 5/10 candidate; Point 23/49, Offset 2/25 and Sketch
2/5 negative; Curve/Hole/Rib have < 3 files (weak sample). **Inference**:
no general monotone object counter sits in the ±8 window; the Pad slot is
the only one confirmed on a usable sample.

### 5.5 The tree (negative)

No tested id model yields a parent/child tree: the `e8`/`e9` ids group
attributes into semantic families rather than instance pointers (§5.1),
and the byte order is not creation order (§5.2). The `e8`/`e9` token
family carries no committed definition/reference distinction. **Negative**,
with the reopen criterion: an id whose `e8` definition and `e9` reference
resolve to two *distinct* feature records with a consistent before-child
order on >= 2 files. Until then a `scan_spec_tree` decoder should return
the flat ordered feature list plus the co-reference groups, never a
guessed parent.

---

## 6. Products (dev `.CATProduct`)

The same framing scan over 370 dev products yields 47,319 framed-name
occurrences, 5,613 distinct names
(`spec-tree-product-vocabulary.csv`). The measured vocabulary includes
the assembly/constraint families:

| family | occurrences | top names |
| :--- | ---: | :--- |
| `Coincidence` | 459 | `Coincidence.2` 12, `Cx_Coincidence.6` 10, `Coincidence.3` 9 |
| `Angle` | 437 | `viewAngle` 294, `Angle` 69, `AnnAngle` 16, `KweViewAngle` 8 |
| `Axis` | 351 | `AbsoluteAxis` 72, `CurrentAxis` 53, `2DAxis_HDirection` 45 |
| `Instance` | 323 | `_InstanceName` 303, `_InstanceId` 16 |
| `Offset` | 266 | `Offset` 79, `OffsetScript` 10, `SupOffset` 8 |
| `Fix` | 97 | `Fix.651` 12, `Fixe.1` 8, `Fix.1` 6 |
| `Contact` | 9 | `Cx_CATAsmSurfContactType.*`, `ElecLogicalContact` |
| `Component` | 484 | `_Component` 369, `Components` 68 |
| `Product` | 607 | `_RefProduct` 363, `Product1` 55, `Product1_geom` 29 |
| `Surface` | 15 | `SurfaceType` 12 |

(the families are case-sensitive substring groupings of the `family`
column; `ANGLE` 149 occurrences is a separate name in `other`).
`_PartNumber` 369 and `matrix` 294 are further rows of the same CSV.

**Confirmed (observed)**: constraints are stored as the same length-framed
names with instance suffixes (`Coincidence.N`, `Fix.N`, `Offset`), and the
product instance vocabulary (`_InstanceName`, `_PartNumber`,
`_Component`) is present on ~303-369 products. `matrix` appears 294 times
(the placement matrices). This is the vocabulary a product-side decoder
would consume; no constraint *semantics* are decoded here.

---

## 7. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| F-01 | name framing `L = strlen + 1`, charset `[A-Za-z0-9_.-]`, maximal run | 539,329 names | confirmed |
| F-02 | parameter items are `fe`-marked (`fe` at rel -2) | 2,269/2,269 = 1.0000 | confirmed |
| V-01 | value tag `e6` + 8-byte f64 little-endian | 2,269/2,269 plausible; be 14 | confirmed within the candidate family |
| V-02 | dominant prefix `80 <u16> 00 00 e8 <u16> 07 01` | 1,225 sites with 9-B prefix; skeleton 1,194 matches | candidate |
| V-03 | parameter vocabulary | 151 names, 344 files | candidate |
| V-04 | bbox: dimensional values fit the part | 78/78 yes, 0 no | confirmed (checked sample) |
| V-05 | revision pairs: same name, different value | 27 differing occurrences / 12 groups | confirmed |
| V-06 | unit tokens in the value record | 0 | negative |
| L-01 | id namespace is shared/structured | 6,415 vs 83.20 expected | confirmed (structure) |
| L-02 | id groups are a parent/child tree | no model passes | negative (reopen criterion §5.5) |
| L-03 | byte order == instance order | 137/167 | candidate |
| L-04 | u32 monotone counter slot | Pad 4/4; others mixed | candidate |
| P-01 | product constraint vocabulary (`Coincidence`/`Fix`/`Offset`/`Contact`) | 459/97/266/9 | confirmed (observed) |

---

## 8. Reproduction

```bash
export LD_LIBRARY_PATH=/usr/lib:${LD_LIBRARY_PATH:-} TMPDIR=/home/alan/.cache/t3-tmp

# full dev pass (writes the eight CSVs; ~5 min, one file at a time)
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 -- \
  .venv/bin/python -I scripts/triage/spec_tree_forensics.py --bbox-sample 32

# one file's byte evidence (any dev sha16)
.venv/bin/python -I scripts/triage/spec_tree_forensics.py --anchor 505a36f64a44262d

# the corpus-free unit tests
.venv/bin/python -m pytest -q tests/test_spec_tree_forensics.py
```

Deterministic: manifest order, no randomness. Two consecutive full runs of
the measurement code produced byte-identical CSVs (`cmp` on all eight
files); the committed data is the final run after two label/alignment
refinements, which change only the `inv_prefix` column and three verdict
strings (verified by diffing the runs).

---

## 9. Files

- `scripts/triage/spec_tree_forensics.py` — the probe (framing, value
  sites, context alignment, id census, product scan, bbox cross-check).
- `scripts/triage/check_spec_tree_csvs.py` — the CSV width/format check of
  the family, wired into `scripts/check.sh` (the dispatch rule: a new data
  family lands with its mechanical check).
- `docs/evidence/data/spec-tree-files.csv` — one row per dev part.
- `docs/evidence/data/spec-tree-contexts.csv` — aligned modal-byte table
  per category (prefix side by name start, suffix side by name end, value
  sites by `e6`).
- `docs/evidence/data/spec-tree-record-headers.csv` — invariant
  prefix/suffix, id slots, e6 skeleton and prefix-length distribution.
- `docs/evidence/data/spec-tree-parameter-vocabulary.csv` — 151 names.
- `docs/evidence/data/spec-tree-parameter-values.csv` — 2,269 sites with
  prefix, value, endianness control and bbox verdict.
- `docs/evidence/data/spec-tree-links.csv` — id collision, co-reference
  groups, ordering, counter slots, adjacency.
- `docs/evidence/data/spec-tree-product-vocabulary.csv` — 5,613 product
  names.
- `docs/evidence/data/spec-tree-differential-pairs.csv` — 187 revision
  groups.
- `tests/test_spec_tree_forensics.py` — synthetic, corpus-free.

---

## 10. Proposed dyn tickets

Four closed blueprints for the next step. Each names its files, method and
a measurable acceptance.

### dyn-15 `scan_spec_tree` — the typed parametric decoder

- **Files**: `src/catpart/parametric/__init__.py`,
  `src/catpart/parametric/spec_tree.py`, `src/catpart/schema/spec-tree-v1.json`,
  `tests/test_spec_tree.py`, `port/src/parametric/spec_tree.rs`,
  `docs/format/parametric-records.md`.
- **Method**: implement the confirmed framing plus the candidate value
  record (`80 <u16> 00 00 e8 <u16> 07 01 <tag> <payload>` and the
  `81 e9 …` family) as an ordered item list `{name, kind, tag, value,
  offset}`; unknown tags keep the name and a null value; never raise.
- **Acceptance**: on all 1,381 dev parts the decoder's `(name, value)`
  pairs equal `spec-tree-parameter-values.csv` exactly (2,269 sites, 0
  mismatches); the JSON validates against the schema; the port's output is
  parsed-document equal on every sampled part; no unit field is emitted
  (the documented negative is preserved).

### dyn-16 feature-graph reconstruction from the id families

- **Files**: `scripts/triage/spec_tree_graph.py`,
  `docs/evidence/data/spec-tree-graph-*.csv`, a dated evidence note.
- **Method**: resolve the `e8`/`e9`/`e0` token families into definition and
  reference roles per file, group names by shared id, assign every framed
  feature name to a node, and test parent uniqueness, acyclicity and
  before-child order; compare against instance suffixes.
- **Acceptance**: for >= 90% of dev parts with >= 3 feature instances the
  graph is acyclic and every instance has exactly one parent, and the
  derived order matches the numeric suffixes on >= 98% of those parts; a
  failure is a documented negative with the reopen criterion of §5.5.

### dyn-17 parameter oracle: units and full-population bbox

- **Files**: `scripts/triage/spec_tree_value_oracle.py`,
  `docs/evidence/data/spec-tree-oracle-*.csv`, a dated evidence note.
- **Method**: run the bbox cross-check on every dev part that exports a
  mesh (not only the <= 2 MB sample), add dimensional consistency
  (`radius <= min half-extent`, `length <= max extent`), and settle the
  angle unit by testing `*_Angle` values against both the degree and
  radian readings of the same records on the revision pairs.
- **Acceptance**: >= 98% of length/radius values fit the bbox on the
  checked population with every exception named; the deg/rad decision is
  unanimous (`Chamfer_Angle` = 45 vs 0.785, `LineAngle` = {45, 90} vs
  {0.785, 1.571}) and recorded in the format page.

### dyn-18 product-side spec-tree vocabulary

- **Files**: `scripts/triage/spec_tree_product_vocab.py`,
  `docs/evidence/data/spec-tree-product-*.csv`, a dated evidence note.
- **Method**: decode the dev `.CATProduct` framed names into instance
  (`_InstanceName`, `_PartNumber`), constraint (`Coincidence.N`, `Fix.N`,
  `Offset`, `Contact`) and transform (`matrix`) families; join instance
  names to the committed structure-pool pairing law and count unresolved
  ones.
- **Acceptance**: every product's instance names resolve to a container
  record or are classified unresolved (no silent drops); the constraint
  vocabulary per product is reported; 0 held-out files read.
