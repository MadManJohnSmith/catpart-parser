# Evidence: assembly graph — instances, constraints and version diff (dyn-36, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE. `catpart.assembly` builds a schema-validated graph of a
`.CATProduct` (product/part nodes, instance edges with composed 4x4
placements, typed constraints, cycles, explicit unresolved references,
instance counts), flattens it to `(part, world transform)` leaves and diffs
two versions deterministically. All 370 dev products build; the TR-1700
pose comparison against the CATIA reference STEP solids is the pre-registered
1 mm / 5 mm measurement and is reported per assembly below.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv`
(370 products) plus the nine TR-1700 reference assemblies of the W9 snapshot
(`~/.local/state/catpart-parser/w9-sub/…/Submarine-Tr-1700-S42-Catia`,
derived data only). The held-out split is filtered out before any path is
built and is never opened.
**Method**: `catpart.assembly.build_assembly_graph` (new package) and
`scripts/triage/eval_assembly_graph.py` (read-only, one product at a time
under a 4 GB memory scope, manifest order, no randomness).
**Data**: `docs/evidence/data/assembly-graph-products.csv`,
`assembly-graph-tr1700-poses.csv`, `assembly-graph-summary.csv`. Every
number below is a row there, a sum of rows, or arithmetic on rows.

Labels: **confirmed** = a hard count or an invariant; **candidate** = a
measured pattern below a law; **inference** = interpretation of measured
bytes; **negative** = measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Dev products built | **370 / 370** (`products.csv` rows, all `ok=1`) |
| Dev graph nodes / edges | 1,282 / 6,962 |
| Dev flattened leaves | 1,175 (40 with a part bbox) |
| Dev products with at least one leaf / one bbox leaf | 131 / 17 |
| Dev instance total (expanded occurrences) | 1,656 |
| Dev part with the most instances | 16 |
| Dev constraints records | 1,338 on 156 products |
| Dev cycles | **0** |
| Dev unresolved records | 10,963: missing-file 5,653, undecodable-placement 5,216, ambiguous-file 40, shared-part 40, empty-mesh 13, walk-error 1 |
| Dev runtime | 182.2 s total, 24.112 s max, 0.051 s median |
| TR-1700 assemblies | 9 (`summary.csv` rows) |
| TR-1700 flattened leaves | 769 |
| … within 1 mm of the reference solid centroid | 14 (1.821%) |
| … within 5 mm | 32 (4.161%) |

One sentence: **the product graph reads cleanly and deterministically on
every dev product and every TR-1700 root, but the composed W9 poses land on
the CATIA reference solid centroids for only 1.821% of the leaves at 1 mm
(4.161% at 5 mm) because 433 of the 769 leaves have no composed pose at all
(an undecodable placement on the path), and file resolution is stem-exact
so renamed CATParts stay explicit `missing-file` records.**

---

## 2. The graph document

`build_assembly_graph(product_path, *, resolve_parts=True)` returns an
`AssemblyGraph` whose `to_dict()` is the schema-validated
`assembly-graph-v1` document (`src/catpart/schema/assembly-graph-v1.json`):

- **nodes** are the product and part *files* reached from the root:
  `id`, `kind` (`product`/`part`), `name`, `file`, `file_kind`, `depth`,
  `instances` (multiplicity in the flattened assembly), `bbox` (part local
  mesh bbox in mm), `world_bbox` (union over every occurrence, composed
  through the instance transforms), `mesh` (status/counts/source) and the
  product-walk warnings;
- **edges** are the instance relations of the committed walk
  (`read_product_structure` per document; `resolve_owned_assembly` for the
  V5R26 name-table ownership law): `parent`, `child` (null when the
  reference is unresolved), `instance_name`, `part_number`,
  `placement_status`, a row-major 4x4 `transform` in mm (null, never an
  invented identity, when the placement is undecodable), the
  `transform_source` label, `scale`/`unit`, `depth` and the `cycle` cut flag;
- **constraints** are attached to their product: `name`, `kind` (the
  measured family), `parameters` (adjacent `e6` f64 values, `candidate`,
  with a unit), `operands` (null) and the reopen reason;
- **cycles** are the product back references, rotation-canonicalised;
- **unresolved** is the explicit taxonomy: `missing-file`,
  `ambiguous-file`, `shared-part`, `empty-mesh`, `undecodable-placement`,
  `cycle-reference`, `unreadable-file`, `walk-error`, `depth-limit`,
  `expansion-limit`;
- **instance_counts** is the multiplicity per node, and **stats** the
  document totals.

The placement convention is the W9 one, `assembly = t + R @ local` in mm
(`catpart.assembly.transforms`). Every document the builder emits is
validated against the committed schema before it is returned; all 370 dev
graphs and every TR-1700 graph passed.

---

## 3. Dev validation (370 products)

All 370 dev products in `assembly-graph-products.csv` have `ok=1`: the
schema-validated build completed for every one, with no timeout at the
120 s per-product bound. The counts above the TR-1700 sections are the
aggregates of that CSV:

| Measurement | Value |
| :--- | ---: |
| products built | 370 |
| nodes | 1,282 |
| products / parts | 477 / 805 |
| edges | 6,962 |
| leaves | 1,175 |
| leaves with a part bbox | 40 |
| instance total | 1,656 |
| max instances of one part | 16 |
| constraint records | 1,338 |
| cycles | 0 |
| unresolved records | 10,963 |

The unresolved taxonomy is the honest state of the corpus, not a dropped
instance: `missing-file` 5,653 (a pool part number that no file stem
matches: CATIA references the internal part number, the corpus stores
renamed files), `undecodable-placement` 5,216 (the committed walk cannot
attribute `_Position`/129-byte records to an instance, so the transform is
null), `ambiguous-file` 40 (several files share one stem under the search
root), `shared-part` 40 (one CATPart reachable from several parent
products; the node is kept once and every instance is counted),
`empty-mesh` 13 (the CATPart decodes but exports no vertices) and
`walk-error` 1 (`templates/AssemblyTemplate.CATProduct`, 11 bytes, shorter
than the container header).  Runtime is 182.2 s total for 370 products
(median 0.051 s, max 24.112 s).

---

## 4. TR-1700 pose validation

The nine CATIA reference STEP exports of `assembly-graph-summary.csv` are
compared leaf by leaf (`submarine-Tr-1700-S42-vela-Mast` is a second export
of the vela root, so `VM-vela-Mast`'s graph serves both). Each flattened
leaf's world bbox centre (composed W9
pose in mm) is paired with a reference solid of `oracle_solids.jsonl`
through the W9 join ownership (CATPart stem -> product), solved with the
matcher's Hungarian assignment (never greedy); the reference centre is the
matcher's conservative solid bbox centre scaled by `p32.JOIN_SCALES` (or by
the declared STEP unit when the scale is `None`, labelled
`local_frame_unit_*`).

| assembly | frame | leaves | with pose | paired | 1 mm | 5 mm | 1 mm % | 5 mm % |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BW-Flooding-compartment-sup | local_frame_unit_milli | 44 | 33 | 5 | 0 | 0 | 0.000 | 0.000 |
| BW-section-bow | local_frame_unit_milli_mixed | 66 | 66 | 66 | 3 | 4 | 4.545 | 6.061 |
| MD-Compart-02A-mtu | w9_scale_1 | 10 | 10 | 10 | 0 | 4 | 0.000 | 40.000 |
| MD-Control-power-room | w9_scale_1 | 151 | 50 | 50 | 3 | 5 | 1.987 | 3.311 |
| MD-MTU-16V-652-MB81 | w9_scale_1000 | 180 | 0 | 0 | 0 | 0 | 0.000 | 0.000 |
| MD-Medio-Stern | w9_scale_1 | 209 | 101 | 101 | 8 | 19 | 3.828 | 9.091 |
| MD-swbd-panel-0A1w | w9_scale_1000 | 33 | 0 | 0 | 0 | 0 | 0.000 | 0.000 |
| VM-vela-Mast | w9_scale_1 | 38 | 38 | 30 | 0 | 0 | 0.000 | 0.000 |
| submarine-Tr-1700-S42-vela-Mast | local_frame_unit_metre | 38 | 38 | 27 | 0 | 0 | 0.000 | 0.000 |
| **all nine** | | **769** | **336** | **289** | **14** | **32** | **1.821** | **4.161** |

Readings:

- **336 of 769** leaves carry a composed world pose at all; the other 433
  have an undecodable placement somewhere on their path (the edge keeps a
  null transform, never an identity).
- Of the 769 leaves, 289 pair with a reference solid and only **14** land
  within 1 mm, **32** within 5 mm. The two assemblies with no pair
  (`MD-MTU-16V-652-MB81`, `MD-swbd-panel-0A1w`) have no leaf with a pose,
  so their parts are still decoded but no world centroid exists.
- The best assemblies are `MD-Compart-02A-mtu` (4/10 at 5 mm) and
  `MD-Medio-Stern` (19/209 at 5 mm, 8 at 1 mm); `VM-vela-Mast` and its
  second export have 30/27 paired leaves and none within 5 mm.
- **Negative**: the composed W9 poses do not reproduce the CATIA reference
  solid centroids. This is consistent with the W9 walk evidence
  (`docs/evidence/2026-11-22-w9-step-assemblies.md`): many transform
  records are shared connector frames or cannot be attributed to a child.
- **Caveat (inference)**: the reference "centroid" is the centre of the
  matcher's conservative face-parameter bbox -- a plane contributes only
  its origin, a cylinder its origin ± radius -- so it is a pairing key, not
  a mass centre; the 1 mm/5 mm fractions are a lower bound on pose error.
- **Runtime**: 1,296.6 s for the nine assemblies; `MD-Medio-Stern`
  (694.638 s) and `MD-Compart-02A-mtu` (430.451 s) exceed the 120 s
  dev-product bound, so this evidence run used `--timeout 900`. Part-mesh
  decoding dominates (0.15-27 s per CATPart).

---

## 5. Constraints

Every constraint-framed name of a product document becomes one record
(`assembly_constraints` in `docs/format/dictionary.json`), typed by the
dyn-22 prefix vocabulary: `coincidence`, `offset`, `fix`, `contact`,
`angle`, `parallelism`, `perpendicularity`. The dev pass collects 1,338
records on 156 products.

Parameters are decoded only from an adjacent plausible `e6` little-endian
f64 inside the ±256 B window that ends at the next framed name
(`e6-f64-adjacent`, confidence **candidate**, unit `mm` for `Offset` and
`deg` for `Angle`, `unknown` otherwise). The value site is not confirmed:
dyn-22 measured 7 `e6` values on 204 `Offset` occurrences and 0 confirmed
against a placement distance.

`operands` is **null** on every record, with the measured reason: nearby
`e8`/`e9` id tokens resolve to no instance record and the AP ids shared by
instances and constraints are many-to-many (`constraint_target_ids` and
`offset_constraint_distance` in the dictionary, both `negative`). Reopen
criterion: an AP id owned by exactly one constraint and exactly its two
related instances, consistently across ≥ 2 products.

---

## 6. Version diff

`diff_graphs(a, b)` compares two graphs by flattened instance path and is
deterministic (sorted keys, no randomness). It reports:

- **instances added / removed** (a leaf path only in one version);
- **instances moved**: same path and part, pose delta `distance_mm` and
  `rotation_deg` from the composed transforms (a null pose on either side is
  reported with null deltas, never as zero);
- **parts replaced**: same path, different part name;
- **constraint changes**: per (product, constraint name, occurrence),
  kind or parameter lists added/removed/changed;
- **nodes added / removed** and a `summary` with `identical`.

The synthetic test pins a 5 mm move, a Bolt→Nut replacement, one added
instance and one changed `Offset` parameter.

---

## 7. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| AG-01 | dev products build into a schema-valid graph | 370/370 | confirmed |
| AG-02 | cycles in the dev product tree | 0 | confirmed (observed) |
| AG-03 | unresolved taxonomy covers every non-child instance | all kinds listed per row | confirmed |
| AG-04 | composed W9 poses reproduce the reference solid centroids at 1 mm | 14/769 (1.821%) | negative |
| AG-05 | … at 5 mm | 32/769 (4.161%) | negative |
| AG-06 | leaves with a composed world pose | 336/769 | confirmed (observed) |
| AG-07 | constraint operands identify the related instances | no (operands null) | negative (dyn-22) |
| AG-08 | part-number → file resolution succeeds | 5,653 missing-file records | negative |

---

## 8. Ranked blockers

1. **Part-number to file resolution is stem-exact** (5,653 dev records):
   CATIA stores the internal part number, the corpus stores renamed
   CATPart files; a document-name index would need the identity block,
   which `parse_document_name` finds on only some files.
2. **Instance placement binding** (5,216 dev records): the committed walk
   leaves many `_Position` records unattributed, so edges keep a null
   transform and the world bbox is unknown for those leaves.
3. **Composed pose vs the CATIA reference** (1.821% at 1 mm): the walk
   leaves 433 of the 769 leaves without a composed pose and no paired leaf
   of the vela exports lands within 5 mm. The
   reference "centroid" is the centre of the matcher's conservative
   face-parameter bbox (`_face_bbox` treats a plane as its origin), so the
   fraction is a lower bound on pose error, not a pure pose verdict.
4. **Unit / frame convention on the metre-clause exports**: the per-file
   scale is `p32.JOIN_SCALES` (read-only); `VM-vela-Mast` declares
   `SI_UNIT($,.METRE.)` while the W5 convention uses raw = mm, and the
   reference centres sit three orders of magnitude below the composed leaf
   centres. The discrepancy is unresolved.
5. **Runtime of the largest assemblies**: `MD-Medio-Stern` (694.638 s) and
   `MD-Compart-02A-mtu` (430.451 s) exceed the 120 s dev-product bound;
   part-mesh decoding dominates (0.15–27 s per CATPart). A shared part
   cache and/or parallel decode is the reopening lever.

---

## 9. Reproduction

```bash
export LD_LIBRARY_PATH=/usr/lib:${LD_LIBRARY_PATH:-} TMPDIR=/home/alan/.cache/t3-tmp
ulimit -Sv 4000000

# dev pass, in <= 40-product chunks (dispatch lock policy)
.venv/bin/python -I scripts/triage/eval_assembly_graph.py --dev --offset 0 --limit 40

# one dev product
.venv/bin/python -I scripts/triage/eval_assembly_graph.py --anchor 89e430b61efe05bb

# the TR-1700 pose validation (per assembly, or all nine)
.venv/bin/python -I scripts/triage/eval_assembly_graph.py --tr1700 --assembly VM-vela-Mast

# CLI of the graph primitive
.venv/bin/python -m catpart.assembly <file.CATProduct> --json

# corpus-free tests + the CSV checker
.venv/bin/python -m pytest -q tests/test_assembly_graph.py tests/test_assembly_graph_csvs.py
.venv/bin/python scripts/triage/check_assembly_graph_csvs.py
```

Deterministic: sorted file index, document order preserved, nodes and
records sorted on output; a second build of the same product is
byte-identical JSON.

---

## 10. Files

- `src/catpart/assembly/graph.py` — builder, `AssemblyGraph`, `flatten`,
  `diff_graphs`, `summarize`.
- `src/catpart/assembly/transforms.py` — 4x4 composition, bbox mapping,
  pose delta.
- `src/catpart/assembly/constraints.py` — constraint vocabulary, units and
  the operands negative.
- `src/catpart/assembly/cli.py` / `__main__.py` — `python -m catpart.assembly`.
- `src/catpart/schema/assembly-graph-v1.json` — the committed schema.
- `tests/test_assembly_graph.py` / `tests/test_assembly_graph_csvs.py` —
  synthetic, corpus-free.
- `scripts/triage/eval_assembly_graph.py` — the dev + TR-1700 validation.
- `scripts/triage/check_assembly_graph_csvs.py` — the CSV family gate.
- `docs/evidence/data/assembly-graph-products.csv` — one row per dev product.
- `docs/evidence/data/assembly-graph-tr1700-poses.csv` — one row per
  TR-1700 leaf.
- `docs/evidence/data/assembly-graph-summary.csv` — one row per TR-1700
  assembly.
