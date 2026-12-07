# Empty-mesh parts: geometry-free or decoder coverage gap? (dyn-29, 2026-12-07)

Follow-up to the dyn-28 no-closed-shell diagnosis (PR #131) and to the
Issue #83 verdict (`2026-12-07-issue83-verdict.md`).  The dyn-28
diagnosis classified a large part of the failing population as
`decoder-empty-mesh`: the export path ran to completion and emitted
zero triangles, zero vertices and zero face groups.  Before accepting
those as honest negatives this note asks whether the CATParts actually
contain geometry the decoder does not read, and clusters the population
by what the bytes carry.

Data committed with this note:

* [`empty-mesh-parts.csv`](data/empty-mesh-parts.csv) -- one row per
  empty-mesh part: container inventory, storage blocks, located stores,
  record-family census, byte coverage (known layers vs unknown) and the
  structural class.
* [`empty-mesh-classes.csv`](data/empty-mesh-classes.csv) -- one row per
  structural class with counts, a deterministic representative and the
  aggregates.
* [`sheet-body-sample.csv`](data/sheet-body-sample.csv) -- the seeded
  40-part sample of the `sheet-body-not-solid` population with the
  dyn-28 boundary metrics and the sheet verdict.
* [`diag_empty_mesh_parts.py`](../../scripts/triage/diag_empty_mesh_parts.py)
  (`--run`, `--build-csvs`, `--selftest`) builds them from the runtime
  JSONL; [`check_empty_mesh_csvs.py`](../../scripts/triage/check_empty_mesh_csvs.py)
  (`--summary`, `--selftest`) re-derives every aggregate from the
  per-part rows; `tests/test_empty_mesh_csvs.py` runs it in CI and pins
  the committed counts.

Every number below is a cell of, a row count of, or arithmetic over
those three CSVs; `check_empty_mesh_csvs.py --summary` prints the same
figures.

## Scope and split hygiene

Only `dev` parts of `manifests/corpus-manifest.csv` and the local
TR-1700 snapshot
(`~/.local/state/catpart-parser/w9-sub/…snapshot.20/Submarine-Tr-1700-S42-Catia`)
were opened.  Held-out v1 was not read; held-out v2 was never touched
(`manifests/heldout-v2-manifest.csv` is checked by hash in the script's
guard).  The dyn-28 population CSV supplies the part list and the
per-part `root_cause_class`; CATIA binaries and the runtime JSONL are
never committed.

## Method

For every part the scan uses the shipped decoders only, never a new
parser:

* container inventory: `catpart.containers.parse_container_table` and
  the kind law;
* storage blocks and nested stores:
  `catpart.geometry.store.valid_blocks` / `locate_store` (the same G1
  and N10 laws the exporter uses);
* record families: vertex pool (`pool.scan_pool_groups`), facet/strip
  records (`facets.scan_facets`), `33 3X` curve records
  (`geometry.curves.parse_curve_records`, store bodies capped at 32 MiB),
  `a5 03 34`/E5 surface frames (`surface.candidate_frames` /
  `e5_surface_frames`), spec-tree feature names
  (`display.scan_feature_tree`), W9 position matrices
  (`fixtures_assembly.parse_position_matrix_records`) and compact
  see-body face records (`seebody_gp._find_cgr_nodes` plus the module's
  own W26/W28 discovery regexes);
* byte coverage: the union of the outer header, the trailer/tail region
  (header dword8 to EOF, plus the dual-region dword16 span), the
  validated container-name records, the located store bodies and
  catalogs, and a 512-byte preamble window per storage block.  The rest
  of the file is "unknown".  This is deliberately conservative: named
  container regions are *not* counted as known, because a region name
  is not a decoded layer.

The see-body record count is a count of the discovery regexes'
candidates, not validated records; the facet and curve counts are the
walkers' accepted records.  The class is assigned by priority:
mesh records > see-body records > curves > spec tree >
placement/external reference > no markers.

## Classes

From `empty-mesh-classes.csv` (counts, split, unknown mass and median
unknown share):

| class | count | dev | TR-1700 | unknown bytes | median unknown share | verdict |
|---|---:|---:|---:|---:|---:|---|
| `mesh-records-undecoded` | 7 | 6 | 1 | 215,979,809 | 0.799347 | **gap** |
| `see-body-records-unanchored` | 25 | 25 | 0 | 3,354,494 | 0.797256 | **gap** |
| `curves-only` | 25 | 25 | 0 | 1,331,654 | 0.625730 | uncertain |
| `spec-tree-only` | 19 | 19 | 0 | 1,784,222 | 0.735046 | no gap |
| `no-geometry-markers` | 25 | 25 | 0 | 628,655 | 0.515304 | no gap |
| `placement-or-external-only` | 3 | 3 | 0 | 1,067,871 | 0.570954 | no gap |

The class rows also carry the record totals: the mesh-record class holds
all 94,259 pool points and 5,528 facet records of the population; the
see-body class 464 see-body record candidates; the curves class 190
curve records; the spec-tree class 83 feature names.  There are
**zero** product/assembly-only documents (`kind` is `part` on 102 and
`unknown` on 2) and **zero** `a5 03 34` surface frames across all 104
parts.

What each class means:

* `mesh-records-undecoded` (gap): the store carries a vertex pool and/or
  facet records -- structured tessellation -- yet the exporter emitted
  nothing.  This is a decoder coverage failure, not an empty file.
* `see-body-records-unanchored` (gap): compact see-body face-record
  candidates exist (W26/W28 regex laws) but no LCP node walks exact, so
  the compact decoder has no vertex space to fold them into.
* `curves-only` (uncertain): `33 3X` curve records but no surface or
  tessellation record.  A wireframe/sketch design would look exactly like
  this; a surface whose tessellation is missing would too.  The curves
  are useful for a semantic map even without surfaces.
* `spec-tree-only` (no gap): framed feature names only -- the parametric
  model, whose B-rep is computed by CATIA and not stored as a mesh.
* `no-geometry-markers` (no gap): a store exists but the whole class
  carries 16,956 store-body bytes over 25 parts and no recognisable
  geometry record family.  `CGMGeom` is present but the class's whole
  CGMGeom region is 60,080 bytes over 25 parts, so the exact-model
  container is a dictionary, not a hidden surface payload.  This is the
  honest-negative class.
* `placement-or-external-only` (no gap): W9 position matrices and/or
  `CATXDocLinkCont` external references only, no part geometry.

## Deep dive: the largest unknown-mass class

`mesh-records-undecoded` carries 215,979,809 unknown bytes, the largest
unknown mass of any class (the next is 3,354,494).  Three representatives
were read at byte level: `bad44bdf52f5...` (dev, 237,851,950 B),
`12dc542ec3f8...` (dev, 1,029,257 B) and `079f6dab0e9e...` (TR-1700,
709,914 B).

Store-body openings (48-byte excerpts, `xxd`-style; offsets are file
offsets):

```text
bad44bdf52  store body @0x0cb4337b
  0cb4337b  00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
  0cb4338b  00 00 00 00 00 00 00 00 00 00 00 02 5f 0d 0a 00
  0cb4339b  a3 ff d7 c5 9b 00 00 00 04 04 fd ff 00 00 00 03
  0cb433ab  00 e3 15 0c 43 00 00 70 41 f7 24 f6 c1 58 0e d8
12dc542ec3  store body @0x000d71bb
  000d71bb  00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
  000d71cb  00 00 00 00 00 00 00 00 00 00 00 02 5f 0d 0a 00
  000d71db  a3 ff d4 6d 01 00 00 00 04 04 fd ff 00 00 00 03
  000d71eb  00 ba 95 55 42 00 00 00 00 66 e6 83 c1 00 00 00
079f6dab0e  store body @0x00053403
  00053403  00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
  00053413  00 00 00 00 00 00 00 00 00 00 00 02 5f 0d 0a 00
  00053423  a3 ff c4 8d 04 00 00 00 04 04 fd ff 00 00 00 01
  00053433  00 76 bc 1b 44 00 00 00 00 42 8e 8a 45 40 9f a5
```

The three stores open with a zero run, then
`02 5f 0d 0a 00`, then a `04 04 fd ff` node whose next bytes are
`00 00 00 0N` -- not the `ff ff 02 00` token the shipped W26 node law
requires within 64 bytes.  The recurring sampled 16-byte window in the
large part is a float pattern:

```text
  00 00 00 00 00 f0 bf  00 00 00 00 00 00 00 b2
```

Repeated headers are the outer pair `V5_CFV2` / `CATIA_V5 CB0001` /
`CB__END` (one outer, one nested: the per-part columns show two of
each on every representative) and the per-block `CATStorageProperty`
preambles.

The measured region split backs the hypotheses (`empty-mesh-parts.csv`):

| part | file | CATPrtCont region | CGMGeom region | CATStdCont region | CATProdCont region | unknown share | high-entropy bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| `bad44bdf52` | 237,851,950 | 170,823,666 | 42,079,242 | 24,689,075 | 208,357 | 0.896125 | 17,301,504 |
| `12dc542ec3` | 1,029,257 | 443,874 | 84,797 | 113,321 | 334,174 | 0.868858 | 0 |
| `079f6dab0e` | 709,914 | 316,816 | 13,014 | 1,623 | 354,231 | 0.480761 | 196,608 |

Hypotheses and the concrete next experiment for each:

* **H1 -- the LCP node header has a count-first variant.**  The node
  bytes `04 04 fd ff 00 00 00 0N` are consistent across all three
  stores, while the shipped discovery looks for `ff ff 02 00 <P1g>`
  within 64 bytes.  *Next experiment:* bucket the 8 bytes after every
  `04 04 fd ff` in the population, read the dominant bucket as a
  count-first `P1g` (`u32` at +4), widen the token window from 64 to
  256 bytes, and re-run the existing walk-exact gate and fold; report
  folded triangles per variant.
* **H2 -- the composite table law is incomplete for these stores.**
  Running the store exporter on the representatives raises
  `undecoded-variant`: the table walk overruns the declared element
  region on the first elements (`12dc542ec3`) or later in the stream
  (`bad44bdf52`), and the raw-array and mixed-write fallbacks do not pin
  a start.  *Next experiment:* dump the declared element counts and the
  shape sequence at the failing element, add the failing shape family to
  the table walker's accepted shapes, and re-run the store gate on the 7
  class members before/after.
* **H3 -- exact geometry lives in `CGMGeom` and is never meshed.**
  `CGMGeom` is present on 103 of 104 parts and its region is 42,079,242
  bytes on the largest representative, but the mesh route only reads the
  nested store: `decode_exact_surfaces` is a fitting input, not an
  export route, and there are zero `a5 03 34` frames in the whole
  population.  *Next experiment:* scan the `CGMGeom` region with the
  exact-surface grammar (the function currently scans `CATPrtCont`),
  count decoded NURBS, and tessellate them through the existing
  `surface.tessellate` battery.
* **H4 -- geometry sits outside the store, in the `CATPrtCont` stream.**
  The largest representative spends 170,823,666 bytes in `CATPrtCont`
  and only 24,685,851 in the store body.  *Next experiment:* run the
  facet/pool walkers over the `CATPrtCont` region (bounded, same
  fail-closed rules), compare accepted-record densities with the store
  body, and if the grammar matches, extend the store search to that
  stream.
* **H5 -- the TR-1700 part has strips without a pool.**  `079f6dab0e`
  carries 62 facet records (all marker `0x42`) but no pool group, and
  its `CATProdCont` region (354,231 B) is larger than its store.  *Next
  experiment:* search every container region of the part for the
  `10 24 04 ff ff 00 00 00` pool wrapper; if the pool lives in a sibling
  container, join pool and strips across containers in `_export_store`.

## Sheet-body sample

The seeded sample (`random.Random(29)`, 40 of the dyn-28
`sheet-body-not-solid` rows, 24 dev + 16 TR-1700) is in
`sheet-body-sample.csv`.  Aggregates:

* 0 closed components before closure on all 40 rows; 157 open
  components in total; every row has at least one nonplanar boundary
  loop (86 in total) and 21 planar loops.
* 34 rows are `open-sheet-no-caps`, 6 are
  `sheet-with-planar-cap-candidates`, 0 are `solid-with-open-faces`.
* Carriers: 26 rows with facet records, 10 with a vertex pool, 8 with
  `a5 03 34` surface frames, 16 with curve records, 22 with see-body
  record candidates, 22 with spec-tree names and all 40 with `CGMGeom`.
* The sample carries 89,584 triangles and 61,952 vertices.

Verdict: the population is sheets/surfaces by nature -- not solids with
unclosed faces.  The 6 cap-candidate rows are the only ones where a
missing planar cap could turn a sheet into a solid; they deserve a
targeted cap check, not a general decoder change.

## Honest negatives

* No product/assembly-only document was found; the kind law returns
  `part` or `unknown`.
* No `a5 03 34` or E5 surface frame exists in the 104 parts, so the
  surface fallback had nothing to tessellate.
* The `no-geometry-markers` and `spec-tree-only` classes show no
  geometry record family; they should stay honest negatives.
* `CGMGeom` presence is not surface evidence: its payload is not decoded
  by the mesh route.  The claim is only that its region is small in the
  no-marker class.
* The see-body record count is a candidate count from the discovery
  regexes; no candidate was accepted as a record.
* The sheet sample measures decoded meshes only (the dyn-28 boundary
  metrics); no surface fitting or OCCT was run.

## Recommendation

For the AI-copilot semantic-map goal, decoder work should start with
`mesh-records-undecoded` (7 parts, gap): these stores carry pool and
facet records -- real structured tessellation -- and one of them is the
largest file in the population.  `see-body-records-unanchored` (25
parts, gap) is the second target: a node-header variant would unlock
compact face streams.  `curves-only` is worth keeping for semantic hints
(centerlines, profiles) but is not a solid-mesh gap until a surface
record is found.  For Issue #83, the same two gap classes are the only
ones that can move parts out of the no-mesh cap; the no-gap classes
should be counted as honest negatives instead of decoder debt.

## Reproduction

```bash
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 6000000;
  .venv/bin/python scripts/triage/diag_empty_mesh_parts.py --run \
    --diag-csv /tmp/no-closed-shell-diag.csv'
.venv/bin/python scripts/triage/diag_empty_mesh_parts.py --build-csvs
.venv/bin/python scripts/triage/check_empty_mesh_csvs.py --summary
```

`--diag-csv` points at the dyn-28 per-part diagnosis
(`docs/evidence/data/no-closed-shell-diag.csv` once PR #131 merges).
