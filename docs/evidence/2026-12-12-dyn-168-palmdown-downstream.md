# dyn-168: PalmDown5motors2 downstream diagnosis — where the geometry is lost (2026-12-12)

**Status**: COMPLETE (diagnosis and design only, no `src/` change).
Branch `fleet/dyn-168-palmdown-downstream`, base `main @ 5281b98`.

**Ticket**: `dyn-168-palmdown-downstream`. dyn-151 located a
`CATStdCont` store in `model/PalmDown5motors2.CATPart` (93,530 vertex
records in the block, 33 node records, a 9,305-point run) yet the part
fails L2 `empty-mesh`. This note reruns the shipped path stage by
stage on that one part and pins the stage at which the geometry is
lost. Every number below is recounted from the committed CSV
(`docs/evidence/data/dyn-168-palmdown-downstream.csv`, 42 stage rows),
not copied from dyn-151 headlines: the dyn-151 union-of-spans count
(98,648) and the 9,305-point run are locator heuristics and are not
re-measured here because neither is on the shipped export path.

## Method

Read-only probe (`scripts/triage/build_dyn168_palmdown_downstream.py`),
stdlib + the shipped modules, mmap over the corpus file
(237,851,950 B, sha256
`bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0`,
matching the manifest row). Five pipeline stages plus two shadow
stages (mixed-write absorption, per-rep waiver shadow) that replicate
the shipped gates without exporting. Ran foreground on the GCP build
VM via `cloud-build run` (25 s wall in the final configuration).
No mesh, STEP or runtime JSONL is committed; held-out v2 untouched.

## Stage evidence

| Stage | Shipped entry point | Result on this part |
| --- | --- | --- |
| locator | `store.valid_blocks` (`src/catpart/geometry/store.py:122`), `store.locate_store` (`store.py:235`) via `export._export_store_data` (`src/catpart/geometry/export.py:446`, stdcont loop at `export.py:480-500`) | **Located, shipped law.** 11 valid blocks, 1 `CATStdCont` at 213135957; span `container=stdcont tail_law=shipped`, body 24,685,851 B (`body_lo=213136251`, `body_hi=237822102`), catalog 2,804 B. dyn-151's lead reproduces exactly. |
| pool decoder | `pool.scan_pool_groups` (`pool.py:56`) via `export._export_store` (`export.py:1350`) | **Decodes.** 3 `01 06` groups (64,539 + 14,490 + 14,493 = **93,522** pool vertices walked); 9 wrappers total (`0106:3;0102:3;ff76:1;ffbc:1;ffc6:1`), so `pool.has_composite_space` (`pool.py:109`) is true and the store routes to the composite decode (`export.py:1353-1362`). 93,530 `05 08 01` records exist in the body: 8 records are not part of an established pool group. |
| facet scan | `facets.scan_facets` (clean path, `export.py:1385-1390`) | **Not run** — composite-space stores never take the clean scan; the composite decode is the facet stage. |
| composite decoder | `composite.decode_composite_store` (`composite.py:2656`) via `export._export_composite_store` (`export.py:1596`) | **Raises `undecoded-variant`.** The ladder (`composite.py:3030` raw-array, `:3053` mixed-write, composed error at `:3090-3098`) fails all three rungs, in order: (1) table walk — `decode_region` (`composite.py:385`) exceeds the declared region at element 109 (shape 0 needs 3 f32 words, 4 left of 194; raise at `composite.py:423`); (2) raw-array — start not pinned, trail-escape selects 0 of 9 candidate starts (raise at `composite.py:4020`); (3) stage-8 mixed-write per-rep composition — **3 of 3 reps law-decode** under the flat law (`_decode_node_mixedwrite`, `composite.py:4425`), then the store-level absorption precondition (`composite.py:4611-4639`) raises: **1 of 93,518 distinct pool vertices absent from every decoded rep region**. |
| graph / mesh stats | `mesh.mesh_stats` in `export._export_store` (`export.py:1444`, composite twin at `export.py:1610`) | **Never reached from the store path** — no triangles exist to stat because the composite decode raised first. |
| full export + L2 | `export.export_mesh_with_faces` (`export.py:248`) → `_export_routes` (`export.py:414`) → `_surface_fallback` (`export.py:599`) → grid (`export.py:752`) → face-gp (`export.py:870`) → display (`export.py:1094`, empty summary at `export.py:1269-1270`); L2 gate `fitness/runner.py:347-348` | **Exported empty.** Store-path raise routes to the fallbacks (`export.py:439-443`); surface census is 0 candidates / 0 e5 (`fallback,surface_scan` row), so the display fallback returns `vertex_count=0, triangle_count=0` with warning `no-surface-display`; `_score_export` (`runner.py:333`) records `empty-mesh` at `runner.py:347`. |

## The loss point, precisely

The geometry is lost at the **mixed-write absorption precondition**
in `composite._decode_mixedwrite` (`composite.py:4611-4639`), the
last gate of the last rung of the composite ladder. Per-rep
absorption (exact f32 against the paired rep's decoded points):

| Rep | Law | Element count | Written points | Distinct pool vertices | Missing |
| --- | --- | --- | --- | --- | --- |
| 0 | flat | 64,538 | 64,538 | 64,539 | **1** |
| 1 | flat | 14,490 | 14,490 | 14,490 | 0 |
| 2 | flat | 14,493 | 14,493 | 14,493 | 0 |

The single uncovered vertex is pool walk index 64,404 of group 0:
`(35.61405563354492, 32.37089920043945, 28.37727928161621)`. Measured
 facts about it (CSV `rep0_missing_vertex` row):

- Its `05 08 01` record occurs **exactly once in the whole
  237,851,950-byte file** — its own pool record at offset 220129521.
  There is no sub-node re-listing of this vertex anywhere in the
  file, so the generic raise text ("vertices re-listed only by the
  05 08 01 sub-node records have unpinned element indices",
  `composite.py:4636-4638`) does not describe this vertex.
- It is in no decoded rep's points and no other pool group.
- Its best tolerance match against rep 0's points is relative
  2.15e-05 (`_tol_match`, `composite.py:3243`), above
  `NOISE_REL = 1e-5` (`composite.py:3240`): it is not a noise
  re-listing. (The tolerance shortcut is in any case capped at
  10,000-vertex pools, `composite.py:4621-4627`, and this group has
  64,539; applying it would not change the verdict.)
- **Pigeonhole**: rep 0's distinct pool vertices (64,539) exceed its
  element count (64,538) by exactly the missing count. The
  precondition "every distinct pool vertex is re-listed in its
  rep's written points" is therefore unsatisfiable for rep 0 by
  construction, whatever law decodes the region: the writer stored
  one more distinct pool vertex than the rep's element space has
  slots. Reps 1 and 2 sit exactly at equality and absorb fully.

This class is already named in the shipped code:
`composite.py:203` records "bad44bdf (1 uncovered vertex)" among the
fail-closed residue, and the `_decode_mixedwrite` docstring
(`composite.py:4544-4548`) calls it "bad44bdf's class". The
diagnosis here adds the per-vertex and per-rep measurements above,
which the committed text did not carry.

### Waiver shadow (design evidence, nothing exported)

Excepting that one vertex, would rep 0 pass its own later gates?
Shadow rows replicate the per-rep post-absorption steps
(`composite.py:4688-4721`: territory records, M2b refs gate,
`_triangulate`) without exporting:

- Rep 0 territory `[213911908, 230035517)`: 373,479 gated refs,
  max ref 64,537 < elem 64,538, **distinct refs 64,538 = every
  element slot referenced**; 120,839 strip records + 146 extended.
  Triangulation shadow: **129,208 triangles, 1 degenerate,
  manifold=False, boundary_edges=0**, 121,897 loops exported,
  0 curve-entry loops.
- Rep 1 shadow: 28,992 triangles, manifold True, closed True,
  boundary 0. Rep 2 shadow: 28,997 triangles, manifold True,
  closed False, boundary 3.

So the uncovered vertex is referenced by no element slot (the
vertex list the composite path exports is the written points,
`composite.py:4732`; an unabsorbed pool vertex would simply not be
exported, as unused pool vertices are tolerated with a warning on
the clean path, `export.py:1455-1464`). But rep 0's shadow mesh is
not manifold and carries 1 degenerate triangle, so waiving
absorption alone does **not** obviously flip this part to L2 pass:
the store-level post-gates in `decode_composite_store` (stage-15
dedup family, `composite.py:2748` onwards) and the L2
manifold/degenerate checks (`runner.py:349-354`) still have to be
measured over the full assembled decode. The shadow also does not
replicate those post-gates; it is per-rep only.

## Design (not implemented)

**Bounded defect**: the absorption precondition at
`composite.py:4611-4639` assumes `distinct pool vertices <= element
slots` per rep. PalmDown rep 0 violates that assumption by exactly
one vertex, with the surplus forced by the declared counts
themselves (64,539 distinct vs 64,538 declared elements), while
every other distinct vertex is absorbed exactly and every element
slot is referenced.

Proposed law for a follow-up ticket, fail-closed:

1. In `_decode_mixedwrite`'s absorption loop, compute `missing` per
   rep as today. Waive a rep's missing set **only when it is
   exactly the forced surplus**: `len(missing) == len(distinct) -
   rep_elem` with `len(rep["pts"]) == rep_elem` (no skip slots left
   unaccounted) — i.e. every non-surplus distinct vertex absorbed
   exactly, and the uncovered vertices are precisely the pool
   vertices beyond the element space. PalmDown rep 0:
   1 == 64,539 − 64,538 ✓. Any missing vertex beyond the surplus
   keeps today's raise verbatim.
2. The uncovered vertices are **not exported** (no appended slot,
   no invented element index): exported vertices stay the written
   points, untouched. Name the count on the summary (additive
   block/counter next to the composite `info`, e.g.
   `pool_vertices_unabsorbed_surplus`), so the loss is visible the
   way `unused-pool-vertices` is on the clean path.
3. Keep the small-pool tolerance path (`composite.py:4621-4627`)
   unchanged; the waiver is exact-count arithmetic, not a
   tolerance widening. This vertex (best rel. 2.15e-05) must not
   be absorbed by tolerance either.
4. Before shipping, shadow-measure corpus-wide on the VM:
   enumerate every mixed-write store with `missing > 0`, classify
   `missing` vs forced surplus per rep, and run the **full**
   `decode_composite_store` post-gates under the waiver to see
   PalmDown's assembled outcome (rep 0 shadow already warns
   manifold=False / degenerate=1 — the waiver may convert
   `empty-mesh` into a named `not-manifold` or
   `degenerate-triangles` failure instead of a pass; that is still
   progress and must be reported as such, not rounded up).
   Also amend the `composite.py:203` / `:4547` bad44bdf class text
   with the census result in the same change.
5. Out of scope for that ticket: the table-walk failure at element
   109 and the unpinned raw-array start. Those rungs only matter
   because they route here; the mixed-write flat law already
   decodes all three reps, so no new layout law is needed for this
   part. The "sub-node element-index law" named in the current
   raise text remains the right frame for stores whose uncovered
   vertices *do* have sub-node records; PalmDown's vertex has none
   in the file, which is why the surplus formulation fits it.

## Honest limits

- This is a one-part diagnosis. The surplus arithmetic is proven
  for PalmDown rep 0; how many mixed-write stores share it (vs
  genuine sub-node-only vertices) is the follow-up census in
  design step 4, not measured here.
- The waiver shadow replicates per-rep triangulation
  (`composite.py:4688-4721`) only; it does not run
  `decode_composite_store`'s store-level post-processing, so it
  neither proves nor excludes an eventual L2 pass for this part.
- dyn-151's 33 node records and 9,305-point run are not
  re-measured: they are locator-side heuristics, absent from the
  shipped path stages probed here. The shipped-path pool decode
  (93,522) and body vertex-record census (93,530) are.
- Held-out v2 was not touched. No corpus binary, STEP or runtime
  JSONL is committed.

## Data and reproduction

Committed:

- `docs/evidence/data/dyn-168-palmdown-downstream.csv` (42 rows:
  file, locator, pool-decoder, facet-scan, store-export,
  composite-decode, mixedwrite-absorption, shadow-waiver,
  fallback, full-export, mesh)
- `scripts/triage/build_dyn168_palmdown_downstream.py` (the probe)
- `tests/test_dyn168_palmdown_downstream_csvs.py` (recounts the CSV)

Ran on the GCP build VM, foreground:

```bash
cloud-build run --pull .runtime/vm-run/ -- '
  PYTHONPATH=src python3 scripts/triage/build_dyn168_palmdown_downstream.py \
      --out .runtime/vm-run/dyn-168-palmdown-downstream.csv'
```
