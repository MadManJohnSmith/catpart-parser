# dyn-151: L2 store probes for the store-ausente / no-e5 frame (2026-12-12)

**Status**: COMPLETE (diagnosis only, no `src/` change). Branch
`t3/dyn-151-l2-store-probes`, base `main @ 9c4704f`.

**Ticket**: `dyn-151-l2-store-probes`. Probe the 46 dyn-129 rows that the
census could only mark as *unlocated* (25 `store-ausente` + 21
`no-e5-geometry`) with the locator laws already committed in the repository,
and classify each part as **store recoverable with evidence** or **probed
without geometry**.

## Frame

`docs/evidence/data/dyn-129-census.csv`, dispositions `store-ausente` (25)
and `no-e5-geometry` (21), sha256-sorted: **46 parts**. The full frame is
probed (no subsampling), so it is a deterministic superset of the required
>=30-part sample. 5 of the 25 `store-ausente` rows carry E5 records but no
linked body (count corrected 2026-12-12 per dyn-179 recount); the census
disposition, not the record count, defines the frame.

## Method (`scripts/triage/build_dyn151_store_probes.py`)

Read-only, stdlib + the committed `catpart.geometry.store`/`pool` modules.
For every part, three committed locator laws are applied:

1. **shipped block law**: `store.locate_store` over every valid storage block
   (`CATStdCont`, `CATXDocLinkCont`, `CATSeeBodyCont` and every other block
   name, the stage-12 `other-container` family), shipped / overshoot / padded
   tail laws included.
2. **self-named-tail law**: a `CATIA_V5 CB0001` catalog whose tail ends at
   its own `CB__END` and satisfies the N6 trailer laws on its own length
   (the extended-header / dual-catalog generation measured by
   `missing_store_census_probe.py`).
3. **outer-wrapper law**: the offset-0 `V5_CFV2` header's dword8/dword12
   window as a store span (shipped or trimmed to its `CB__END`).

For each located span the body is measured for decodable-unit evidence:
`01 06` pool groups, `05 08 01` vertex records, `04 04 fd ff` node records,
12-byte-stride point runs and `CAT3DBagRep`/`CATSurfacicRep` tokens. Span
bodies overlap (a self-named body can be the shipped body), so the part row
measures the **union** of intervals; the block CSV keeps the exact
per-block measures.

Verdict rule:

- `store-recuperable-con-evidencia`: at least one located span body carries a
  pool group, a vertex record, a node record or a bag-rep token.
- `probado-sin-geometria`: otherwise.

A lone point run is reported (`point_run`, `evidence_class=point-run`) but
does not decide the verdict: float triples occur by chance in byte streams.
`bag-rep`/`topology` are evidence of a payload, not a decodable mesh.

## Results

| Verdict | Parts |
| --- | --- |
| `store-recuperable-con-evidencia` | 30 |
| `probado-sin-geometria` | 16 |

By census disposition:

| Disposition | Recoverable | Probed without geometry |
| --- | --- | --- |
| `no-e5-geometry` (21) | 18 | 3 |
| `store-ausente` (25) | 12 | 13 |

Strongest evidence per part: pool 1, vertex records 7, topology 20, bag-rep 2,
point-run only 5, none 11. Block-level probe over all 46 parts: **439 blocks,
23 located** (22 `CATStdCont`, 1 `CATBRepModeContainer` with the padded tail),
416 without a store and **0 malformed headers**.

`CATSeeBodyCont` appears among the blocks of 43 parts and `CATXDocLinkCont`
in 3, but **neither located a store in this frame**. The only non-`CATStdCont`
recovery is `sample/CAAProductStructure.edu/CNext/resources/graphic/CAAPstPrdProperties_Part.CATPart`
(`CATBRepModeContainer`, padded tail, 8 node records).

### The strong case: `model/PalmDown5motors2.CATPart`

A `no-e5-geometry` / `empty-mesh` part with a `CATStdCont` store located by
the *shipped* law: 3 pool groups, 93,530 vertex records in the block (98,648
over the union of candidate spans), 33 node records and a 9,305-point run.
The store exists and carries a pool; the L2 failure is downstream of store
location (the E5 index does not see it). This is the clearest lead in the
frame and is pinned in `tests/test_dyn151_store_probes_csvs.py`.

The `WT15x54`/`WT18x179.5` family repeats a smaller signature (vertex records
with 13 node records, no pool).

### The weak side

- 5 parts have only a point-run hint (max 93, `CAAMaiUdfForMfgHoleInstance`):
  reported, not counted as evidence.
- 11 parts have no evidence at all; all are located only by the outer-wrapper
  law (trimmed tail), i.e. no nested store validates.
- 2 parts carry only bag-rep tokens (`CAAGsiCreateJoinSurface`, `Cube`).
- The 1 `store-ausente` row with a padded `CATBRepModeContainer` store carries
  topology only, no pool or vertex records.

## Honest limits

- This is not a decode. `store-recuperable-con-evidencia` says a store is
  boundable and carries payload primitives; it does not say the exporter can
  turn it into a mesh. `probado-sin-geometria` is the result of the committed
  locators, not proof that the part has no shape.
- Point runs are a presence heuristic; node records and bag tokens are
  structural tokens but not decodable units.
- Held-out v2 was not touched. No corpus binary, STEP or runtime JSONL is
  committed; only the three CSVs below.

## Data and reproduction

Committed CSVs:

- `docs/evidence/data/dyn-151-store-probes.csv` (46 part rows)
- `docs/evidence/data/dyn-151-store-probes-blocks.csv` (439 block rows)
- `docs/evidence/data/dyn-151-store-probes-summary.csv` (aggregates)

Ran on the GCP build VM (4 foreground shards, merged):

```bash
cloud-build run --pull .runtime/vm-run/ -- '
  D=.runtime/vm-run; mkdir -p $D; N=4
  for i in 0 1 2 3; do
    python3 scripts/triage/build_dyn151_store_probes.py \
      --corpus-root "$HOME/dev/catpart-corpus" --shard $i --shards $N --out-dir $D \
      > $D/shard-$i.log 2>&1 &
  done; wait
  python3 scripts/triage/build_dyn151_store_probes.py --merge $D --out-dir $D
'
python3 scripts/triage/build_dyn151_store_probes.py --check   # CI-safe
```
