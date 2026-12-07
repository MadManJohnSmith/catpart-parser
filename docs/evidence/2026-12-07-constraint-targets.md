# Evidence: constraint targets — operands are geometry references, not instance ids (dyn-33, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE. The constraint population is re-censused through the
structure pool (space-containing names included), the operand candidates are
enumerated and decoded, and every hypothesis is tested against a control. The
operand encoding is a pair of CATIA `MZ` geometry references; the instance
resolution stays a **negative** under the tested models, and the assembly
geometry oracle is unavailable on this corpus.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv` (370
product rows; `split == "dev"` and `kind == "product"`). The held-out split is
filtered out before any path is built and is never opened.
**Method**: `scripts/triage/constraint_targets.py` (read-only, stdlib, one
corpus file at a time under a 4 GB memory scope, manifest order, seeded
per-product controls, no wall-clock input).
**Data**: `docs/evidence/data/constraint-targets-per-constraint.csv`,
`constraint-targets-hypotheses.csv`, `constraint-targets-offset-diagnosis.csv`.
Every number below is a row there, a sum of rows, or arithmetic on rows.

Labels: **confirmed** = a hard count/invariant or a measured law well above
its control at the ticket bar (>= 30 constraints, >= 5 products);
**candidate** = measured lift below the bar; **inference** = interpretation of
measured bytes; **negative** = measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Constraint occurrences in a structure pool | **1,849** on **91** dev products |
| … coincidence / contact / offset / fix / angle / parallelism / perpendicularity | 900 / 570 / 282 / 62 / 28 / 4 / 3 |
| … names containing a space (`Surface contact.N`, `Contact linéique.N`) | **565** |
| Consecutive operand paths immediately before the constraint (0 / 1 / 2+) | 900 / 496 / **453** |
| … exactly two (the hypothesis hit) | **359** (control 131) |
| Decoded operand `MZ` references | **599** on 25 products |
| … two operands on the same constraint | **153** |
| … the two operands share a document id | 138 (control 113 of 130 adjacent pairs) |
| Constraint records with a `32 <u32>` reference to their name | **338** |
| … owning a `Mating Face`/`Axis` reference | 6 (control 9) |
| Geometry-element references within 400 B of a constraint reference | **564 / 564** (control 110 / 564) |
| `e8`/`e9` u16 tokens | **91** |
| … valid pool indexes | 21 (control 0) |
| … resolving to an instance name | **0** (control 2 of 21) |
| Geometry paths | **2,542** |
| … naming an instance | **0** (control 223) |
| 20-nibble `[A-P]` windows in pool text | **256,469** |
| … lying inside an `MZ` id | **256,469** (control 122,599) |
| Constrained products with two distinct poses | **2 / 91** |
| … constraints in those products resolving to an instance pair | **0** |
| `Offset` occurrences / with an adjacent `e6` value / with a placement distance | 282 / **0** / 1 |
| `Offset` verdicts (no-distance-signal / no-numeric-payload) | 281 / 1 |

One sentence: **the operand encoding is now readable (MZ geometry references
of `Shape 1`, carried by the structure pool), but no tested encoding resolves
a constraint to its two instances; the assembly geometry oracle cannot be
joined because 89 of 91 constrained products have a single pose and the two
that do not have no instance-pair resolution.**

---

## 2. Population: the pool carries names the framing law cannot see

Constraint occurrences are counted on the structure-pool chain (the
`fe 7c 02` typed item chain decoded by `walk_chain`), not on the spec-tree
name framing law. The reason is measured: the name law is a maximal run of
`[A-Za-z0-9_.-]`, so a name containing a space is invisible to it. Of the
1,849 pool occurrences, **565** contain a space
(`Surface contact` 276, `Contact surfacique` 197, `Contact linéique` 48,
`Cx_Surface contact` 37, `Point contact` 6, `Fixité relative` 1). The pool
chain frames items by length, so it carries them.

The two censuses are therefore not nested: dyn-22 counted 1,038 occurrences
on 153 products from framed names, this probe counts 1,849 on 91 products
where the pool decodes. Neither count is wrong; they measure different
name spaces. A constraint census must read the pool.

---

## 3. Operand encoding: `MZ` geometry references (candidate)

The operand candidates are pool items of the form

```
CtorToProd:Product!ProdToRep:Shape 1!RepToShape:Shape!Geometry:<id>!
```

The `<id>` is a maximal `[A-P]` run (A=0 … P=15) that decodes as packed
nibbles to a 4-byte little-endian lead followed by an ASCII CATIA reference:

```
MZ<doc>.S.<shape>.<version>(<expression>)
```

e.g. `MZ10G44074A11.S.25.2(E,EB(E,119,0(E,133,3)))0.`. The path names
`CtorToProd:Product`, `ProdToRep:Shape 1`, `RepToShape:Shape` and then a
geometry element; it never names an instance (0 of 2,542 paths, control 223
under the uniform dictionary null). 599 operand references decode on 25
products; their document ids are six values in three A/B pairs
(`10G44074A11/B11`, `10G43563A11/B11`, `10G45279A11/B11`), the shapes span
9–175 (52 distinct) and 192 distinct lead u32 values occur.

**Pairing (candidate)**: 453 constraint occurrences have at least two
consecutive operand paths immediately before them in the pool, 359 exactly
two, against 131 of 1,849 random pool positions with exactly two (19.4% vs
7.1%, lift 2.7×) — a measured lift, below the ticket bar for a confirmed
rule because the pairing is not unique (496 occurrences have one path).
When two operands decode, they share a document id on 138 of 153
constraints, but random adjacent path pairs share one on 113 of 130: the
sharing is a property of adjacent path items, not of operands. **Negative**
for the document as an operand discriminator.

---

## 4. What the operands are not: instance names

Three encodings were tested as instance references, each against a control:

| Encoding | Tested | Hits | Control | Label |
| :--- | ---: | ---: | ---: | :--- |
| `e8`/`e9` u16 as a pool index | 91 | 21 valid indexes | 0 | candidate |
| … resolving to an instance name | 21 | **0** | 2 | negative |
| Geometry path `ProdToRep` names an instance | 2,542 | **0** | 223 | negative |
| `32 <u32>` near a constraint names two instances | 338 | 15 | 4 | candidate |

The `e8`/`e9` u16 is biased toward small values (21 of 91 are valid pool
indexes against 0 expected from a uniform u16) but none of the 21 targets an
instance. The 20-nibble AP token that dyn-22 treated as an opaque object id
is explained: **all 256,469 AP windows in pool text lie inside a longer MZ
id** (control: 122,599 under the uniform `[A-P]`-byte null). The AP token is
a 20-nibble window of a geometry reference, not an id shared by an instance
and a constraint; the dyn-22 many-to-many ownership follows from that (the
MZ id is long, and the nearest framed name is not its owner).

**Inference**: an operand identifies a geometry element of a part
representation. The instance is referenced elsewhere (the proxy/connector
object graph), not by the operand's numeric ids.

---

## 5. Geometry-element names (confirmed association, negative per constraint)

`Mating Face` and `Axis` are the only geometry-element publications
referenced by `32 <u32>` near constraint records (they appear on 6 and 4
constraint rows respectively). At the
reference level the association is a hard measurement: **564 of 564**
geometry-element references sit within 400 B of a constraint record
reference, against 110 of 564 random offsets (19.5%). At the constraint
level the association is **negative**: only 6 of 338 constraint records own
one (control 9) — the references cluster on a few records rather than
distributing over constraints.

---

## 6. The assembly geometry oracle: unavailable

The oracle needs two instances whose relative pose is known and whose meshes
can be compared. Measured on the dev corpus:

- **2 of 91** constrained products have two distinct instance poses
  (`81b1fe655b83f7ee`: 6 distinct translations, 4 rotations;
  `91fe0d674f7c30db`: 2 and 2). On the other 89 every instance shares one
  pose, so every pair touches trivially and the oracle cannot discriminate.
- On the two pose-bearing products, **0** constraints resolve to an instance
  pair, so no constrained pair can be formed; the mesh comparison is not run
  because it would compare arbitrary instance pairs, not constrained ones.

**Negative**: the W9-pose + mesh oracle cannot be joined to the operands on
this corpus. The reopen criterion is an operand rule that names the two
instances of a constraint on a product with >= 2 distinct poses.

---

## 7. Offset diagnosis: why 0 confirmed

282 `Offset` occurrences in the pool population:

| Verdict | Rows | Diagnosis |
| :--- | ---: | :--- |
| `no-distance-signal` | 281 | `identity-placements` |
| `no-numeric-payload` | 1 | `no-numeric-payload` |
| `e6-matches-distance` | 0 | — |

Only **1** Offset occurrence sits in a product with any distinct placement
distance, and **0** carry an `e6` float64 value after the pool name (the
value record is not adjacent to the dictionary entry; dyn-22's 7 `e6`
values were framed-name occurrences outside the pool). With no numeric
payload and no measured gap, the stored offset cannot be tested at all.
Answer to "first find out why": the operand pair does not resolve to the
two surfaces, so there is no measured gap; and the placements are identity,
so there is no distance to compare even if the operand pair were known.

---

## 8. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| CT-01 | pool-carried constraint occurrences | 1,849 on 91 dev products | confirmed (observed) |
| CT-02 | constraint names with a space | 565 of 1,849 | confirmed (hard count) |
| CT-03 | two operand paths precede the constraint | 359 / 1,849 vs 131 / 1,849 | candidate |
| CT-04 | operand is an MZ geometry reference | 599 decoded on 25 products | candidate |
| CT-05 | `e8`/`e9` is a pool index | 21 / 91 vs 0 / 91 | candidate |
| CT-06 | `e8`/`e9` resolves to an instance | 0 / 21 vs 2 / 21 | negative |
| CT-07 | geometry path names an instance | 0 / 2,542 vs 223 / 2,542 | negative |
| CT-08 | AP token is a window of an MZ id | 256,469 / 256,469 vs 122,599 | confirmed |
| CT-09 | geometry-element refs sit near constraint refs | 564 / 564 vs 110 / 564 | confirmed |
| CT-10 | a constraint record owns a geometry element | 6 / 338 vs 9 / 338 | negative |
| CT-11 | a constraint record names two instances | 15 / 338 vs 4 / 338 | candidate |
| CT-12 | two operands share a document | 138 / 153 vs 113 / 130 | negative |
| CT-13 | pose oracle available on constrained products | 2 / 91 | negative |
| CT-14 | Offset value confirmed against a gap | 0 / 282 | negative |

## 9. Reopen criteria

1. An operand encoding (path, id or dictionary index) that names exactly the
   two instances a constraint relates, consistently on >= 2 products, and
   preferably on a product with >= 2 distinct poses so the mesh oracle can
   confirm the pair.
2. An `Offset` parameter record located and joined to its constraint (the
   value is not adjacent to the pool name).

## 10. Reproduction

```bash
export LD_LIBRARY_PATH=/usr/lib:${LD_LIBRARY_PATH:-} TMPDIR=/home/alan/.cache/t3-tmp

# full dev pass (writes the three CSVs; one file at a time under 4 GB)
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 -- \
  .venv/bin/python -I scripts/triage/constraint_targets.py

# one product's evidence (any dev sha16)
.venv/bin/python -I scripts/triage/constraint_targets.py --anchor dda3227b8c536dab

# the CSV invariants (CI-safe, corpus-free)
.venv/bin/python scripts/triage/check_constraint_targets_csvs.py

# the corpus-free unit tests
.venv/bin/python -m pytest -q tests/test_constraint_targets.py
```

Deterministic: manifest order, seeded per-product controls, no randomness
from the environment.

## 11. Files

- `scripts/triage/constraint_targets.py` — the probe.
- `scripts/triage/check_constraint_targets_csvs.py` — the CSV checker.
- `tests/test_constraint_targets.py` — corpus-free tests.
- `docs/evidence/data/constraint-targets-per-constraint.csv` — one row per
  constraint occurrence.
- `docs/evidence/data/constraint-targets-hypotheses.csv` — hypothesis tests
  with their controls.
- `docs/evidence/data/constraint-targets-offset-diagnosis.csv` — one row per
  Offset constraint.
