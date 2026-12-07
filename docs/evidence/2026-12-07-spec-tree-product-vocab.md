# Evidence: product-side spec-tree vocabulary — instances, constraints, ids and offset values (dyn-22, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE. The `.CATProduct` framed-name vocabulary is decoded into
families and every declared instance name is joined to the committed instance
walk: 190 resolve, 26 are classified unresolved (no silent drops). Constraint
id references and offset distances are measured and stay **candidate/negative**
under the tested models.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv`, rows with
`split == "dev"` and `kind == "product"` — **370 products**, 0 missing on disk.
The held-out split is filtered out before any path is built and is never
opened (0 held-out files read; `select_dev_products` is unit-tested on a
held-out row).
**Method**: `scripts/triage/spec_tree_product_vocab.py` (read-only, one corpus
file at a time under a 4 GB memory scope, manifest order, no randomness;
deterministic, §8).
**Data**: five `docs/evidence/data/spec-tree-product-*.csv` files (§9). Every
number below is a row there, a sum of rows, or arithmetic on rows.

Labels: **confirmed** = a hard count or an invariant; **candidate** = a
measured pattern below a law; **inference** = interpretation of measured bytes;
**negative** = measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Dev products scanned | 370 (`summary.csv` rows) |
| Pool forms | framed 241, r15-ref 92, unframed 36, unreadable 1 |
| Instances in the walk | **2,625** (placed 2,143, identity 367, undecodable 115) |
| Instance names DECLARED by the pool (`_InstanceName` value) | 216 (one per declaring product) |
| … resolved to a walk record | **190** |
| … unresolved, classified | **26** (not-enumerated 16, token-value 10) |
| Walk-only instances (not declared by `_InstanceName`) | 2,435 (bare pair 2,143, name table 276, description block 16) |
| Constraint occurrences | **1,038** on 153 products |
| … `Coincidence` 444, `Offset` 217, `Angle` 241, `Fix` 127, `Contact` 6, `Parallelism` 3 | |
| Transform names / `_Position` 8d81 records | 1,154 / 2,291 |
| Constraints with a candidate id token in ±256 B | 666 of 1,038 |
| Id tokens in those windows | 7,449 (AP 472 constraints, `e8` 212, `e9` 98) |
| Ids shared by an instance and a constraint record | **132** (all AP; 28 products) |
| `Offset` occurrences / carrying an `e6` f64 | 204 / **7** |
| `Offset` values confirmed against a placement distance | **0** (only 1 product has any distance) |

One sentence: **the instance vocabulary joins cleanly against the committed
walk (190/216 resolved, 26 explicitly classified), the constraint vocabulary is
enumerated per product, the candidate id tokens do not identify the two
instances a constraint relates (negative under the tested models), and the
offset distance is not an adjacent f64 that can be confirmed from placements
(weak sample).**

---

## 2. Population and pool forms

370 dev products, 0 missing. The committed walk (`read_product_structure`)
classifies the pool of each (`summary.csv`, `pool_form`):

| form | products |
| :--- | ---: |
| framed (`fe 7c 02` typed chain) | 241 |
| r15-ref (legacy attribute-reference entries) | 92 |
| unframed (no framed pool, no R15 entries) | 36 |
| unreadable | 1 |

The unreadable one is `templates/AssemblyTemplate.CATProduct`, 11 bytes, and
`read_product_structure` raises `ValueError: buffer too short for CATIA
container header`. The row is kept with `walk_error` set and zero counts; it is
never dropped.

The walk enumerates **2,625** instances: 2,143 `placed`, 367 `identity`, 115
`undecodable`. These are the `bare_pair` (2,143), `name_table` (276) and
`desc_block` (16) pairing rules plus the declared triples.

---

## 3. Name families and the constraint vocabulary

Every framed name is classified by `name_family` (`constraint:<type>`,
`instance-token`, `transform`, `attribute`, `class`, `other`). The constraint
types are the phase-6 §2.3 separation vocabulary, matched as a prefix of the
stem before the first dot, lower-cased, longest prefix first; `Cx_…Contact…`
names are additionally typed `contact`.

Per product (`summary.csv`, `constraint_counts`; all rows in
`constraint-contexts.csv`):

| type | occurrences | note |
| :--- | ---: | :--- |
| `coincidence` | 444 | `Coincidence.N`, `Cx_Coincidence.N` |
| `angle` | 241 | `Angle.N` and the bare `Angle`/`ANGLE` |
| `offset` | 217 | `Offset.N`, bare `Offset` |
| `fix` | 127 | `Fix.N`, `Fixe.N` (and `fixed`, see below) |
| `contact` | 6 | `Cx_CATAsmSurfContactType.N` |
| `parallelism` | 3 | `Parallelism.N` |

**Inference (classifier difference from dyn-14)**: dyn-14 §6 grouped by
*case-sensitive substring* (`Coincidence` 459, `Offset` 266, `Fix` 97,
`Contact` 9, `Angle` 437). This probe types by *lower-cased prefix of the
stem*, so `viewAngle`/`KweViewAngle`/`AnnAngle` are no longer `angle`, the
uppercase `ANGLE` (149) is, `OffsetScript` counts as `offset`, and `fixed`
counts as `fix` because the committed `is_constraint_name` prefix law says so.
The two tables measure the same bytes under two declared classifiers; neither
is a semantic claim.

Transform-family names: 1,154 (`matrix`, `_Position`, `pos_*`), with 2,291
decoded `_Position` 8d81 matrix records.

---

## 4. Instance-name resolution (the declared join)

The pool declares an instance with `<PartNumber> _InstanceName <InstanceName>`.
On this corpus exactly **one** `_InstanceName` marker exists per framed pool
(216 products declare one name; P2 measured 216 triples on 216 files), so the
declared population is 216 names and the join to the walk is:

| outcome | names | classification |
| :--- | ---: | :--- |
| resolved (the walk enumerates it) | 190 | `resolved` |
| unresolved | 16 | `unresolved:not-enumerated` |
| unresolved | 10 | `unresolved:token-value` |

The 16 `not-enumerated` names are the underscore/colon aliases the pairing law
does not enumerate as instances, e.g. `SP02_…_PRINCIPALE_1`, `ac2_1`,
`Billes_1`, `Board_1`, `ac1_1.1`. The description-block law enumerates the
*colon* alias (`ac2:1`) when it fires, not the underscore alias that follows
`_InstanceName`, so these stay unresolved by the committed law, not by a bug of
this probe.
The 10 `token-value` names are numeric pool values (`1`, `11`) and the
attribute value `_CtxRepos`.

**Confirmed**: no declared name is silently dropped
(`instances.csv`, one row per declared name with `in_walk` and
`classification`). **Negative**: the 26 names above are not container records
under the committed pairing law; the reopen criterion is a pairing rule that
enumerates `<PN>_<N>` / colon aliases as instances.

Walk-only instances are the other direction and are reported too: 2,435 names
the walk enumerates that `_InstanceName` does not declare (bare pair 2,143,
name table 276, description block 16), classified `walk-only:<rule>`.

**Inference**: `_InstanceName` is the schema marker, not a per-instance one in
these generations; the instance population is carried by the bare-pair and
name-table forms, which is exactly why the join has many walk-only rows.

---

## 5. Constraint contexts and id resolution

For every constraint occurrence the ±256 B window is kept
(`constraint-contexts.csv`): neighbouring framed names, 32 B of raw context per
side, and the candidate id tokens.

- **Adjacency**: 97 of 1,038 constraints have an instance record immediately
  before or after them in the framed-name order; 941 do not. Adjacency alone is
  therefore not the relation (candidate/negative).
- **Id tokens in the window**: 666 constraints carry at least one token
  (AP 472, `e8` 212, `e9` 98; 7,449 token occurrences). The three forms are
  the dyn-14 refined `e8 <u16> 01` / `e9 <u16> 04 01` and the 20-char
  `[A-P]` object id (`A`=0 … `P`=15, 80 bits). **Inference**: the `[A-P]` token
  is a nibble-encoded object id; this probe treats it as an opaque 20-char id,
  it does not decode its bits.

`id-resolution.csv` gives, per (product, token), the owners (nearest framed
name) and the constraints whose window contains it:

| id kind | rows | owned by an instance | owned by a constraint | owned by both |
| :--- | ---: | ---: | ---: | ---: |
| AP (`[A-P]`) | 2,085 | 244 | 1,171 | **132** |
| `e8` | 493 | 0 | 316 | 0 |
| `e9` | 113 | 0 | 32 | 0 |

**Negative (the key result)**: the `e8`/`e9` ids never resolve to an instance
record. **Candidate**: 132 AP ids are owned by both an instance and a
constraint (28 products; 45 of them involve a single constraint, 40 have
exactly two owners). But the same ids are heavily many-to-many: the largest is
owned by 66 names and appears near 58 constraints. That is the signature of a
class/container id shared by a family, not of a pointer from one constraint to
the two instances it relates. **Inference**: consistent with dyn-14 §5.1 (the
id namespace is shared and structured, but not a parent/child pointer); no
evidence here that a constraint's id identifies its related instances.
Reopen criterion: an AP id owned by exactly one constraint and exactly its two
related instances, consistently across ≥2 products.

---

## 6. Offset numeric payloads against placements

For every `Offset`/`décalage` occurrence (`offset-values.csv`):

- the `e6 <f64le>` value site of dyn-14 exists on **7 of 204** occurrences
  (values 30 and 45 mm; the rest carry no `e6` value within ±256 B);
- every 8-byte window in ±256 B is tested as a plausible f64 against the
  pairwise distances of the product's placed instances (the walk transforms);
- **only 1 of the 67 products with an `Offset` constraint has any distinct
  pairwise distance** at all (most placements are identity or identical), and
  on that product neither `Offset` value matches: verdicts are 202
  `no-distance-signal` and 2 `no-match`, **0 matches**.

**Negative / weak sample**: the offset distance is not an adjacent f64 that can
be confirmed from the instance placements on this corpus. **Inference**: the
constraint's numeric value lives in a separate parameter record (dyn-14 §3
found parameter values in their own `fe`-marked records), not next to the
constraint name. Reopen criterion: a product where an `Offset`'s adjacent value
equals a placed-instance distance, or an offset parameter record located and
joined to its constraint.

---

## 7. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| PR-01 | dev products scanned, 0 missing | 370 | confirmed |
| PR-02 | pool forms framed/r15-ref/unframed/unreadable | 241/92/36/1 | confirmed |
| PR-03 | declared `_InstanceName` names resolve to the walk | 190/216 | confirmed |
| PR-04 | unresolved declared names classified, none dropped | 26 (16+10) | confirmed |
| PR-05 | constraint vocabulary per product | 1,038 on 153 | confirmed (observed) |
| PR-06 | `e8`/`e9` ids shared instance↔constraint | 0 | negative |
| PR-07 | AP ids shared instance↔constraint | 132 ids, 28 products | candidate |
| PR-08 | an id identifies the instances a constraint relates | no (many-to-many) | negative (reopen §5) |
| PR-09 | `Offset` distance adjacent as f64 | 7 `e6` values, 0 confirmed | negative / weak sample |

---

## 8. Reproduction

```bash
# full dev pass (writes the five CSVs; ~25 s, one file at a time)
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 -- \
  .venv/bin/python -I scripts/triage/spec_tree_product_vocab.py

# one product's evidence (any dev product sha16)
.venv/bin/python -I scripts/triage/spec_tree_product_vocab.py --anchor 0018ec386764dcea

# the corpus-free unit tests
.venv/bin/python -m pytest -q tests/test_spec_tree_product_vocab.py
```

Deterministic: manifest order, no randomness; a second full run is byte-identical
on all five CSVs (`cmp`).

---

## 9. Files

- `scripts/triage/spec_tree_product_vocab.py` — the probe (families, declared
  join, constraint contexts, id resolution, offset plausibility).
- `tests/test_spec_tree_product_vocab.py` — synthetic, corpus-free (8 tests).
- `docs/evidence/data/spec-tree-product-summary.csv` — one row per dev product.
- `docs/evidence/data/spec-tree-product-instances.csv` — declared and walk-only
  instances with their resolution verdict.
- `docs/evidence/data/spec-tree-product-constraint-contexts.csv` — one row per
  constraint occurrence with its ±256 B context and id tokens.
- `docs/evidence/data/spec-tree-product-id-resolution.csv` — per (product, id)
  owner sets and instance/constraint resolution.
- `docs/evidence/data/spec-tree-product-offset-values.csv` — per `Offset`
  occurrence: `e6` value, best f64, nearest placement distance, verdict.
