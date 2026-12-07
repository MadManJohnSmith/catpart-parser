# Mesh-gap round 2: the remaining 17 parts (dyn-37, 2026-12-07)

Follow-up to dyn-30's mesh-gap fix
([`2026-12-07-mesh-gap-fix.md`](2026-12-07-mesh-gap-fix.md)): the 32
decoder-gap parts of dyn-29's classification
([`2026-12-07-empty-mesh-parts.md`](2026-12-07-empty-mesh-parts.md))
were 15 fixed / 17 open after that round.  This round attempts the three
experiments the dyn-30 note named: the see-body count-width census, the
signature-optional see-body variant, and the W17 container/pool pairing.
One law lands (a leading LCP keep is the origin); the other two
experiments are measured negatives.

Data committed with this note:

* [`mesh-gap2-before-after.csv`](data/mesh-gap2-before-after.csv) -- the
  17 round-2 parts (the round-1 open rows), triangles and face groups
  before/after, the closed-shell verdict and the outcome.
* [`mesh-gap2-regression-sample.csv`](data/mesh-gap2-regression-sample.csv)
  -- a NEW seeded 40-part sample of currently-exporting dev parts (seed
  37, the round-1 sample excluded): the fail-closed guard, every row
  identical.
* [`mesh-gap2-census.csv`](data/mesh-gap2-census.csv) -- the per-part
  experiment census: the see-body columns (node magics, `ff ff` tokens,
  walk-exact count widths, header signature, sag/angle adjacency,
  shipped-token nodes, leading-keep nodes) and the W17 columns (pool
  groups, container reps/points, paired reps, multiregion triangles,
  degenerate members, merged manifold).
* [`diag_mesh_gap_fix.py`](../../scripts/triage/diag_mesh_gap_fix.py)
  (`--population round2`, `--build-gap2`, `--census`, `--exclude-csv`)
  builds the runtime JSONL and the CSVs;
  [`check_mesh_gap2_csvs.py`](../../scripts/triage/check_mesh_gap2_csvs.py)
  (`--summary`, `--selftest`) re-derives every aggregate from the
  committed rows; `tests/test_mesh_gap2_csvs.py` runs it in CI and pins
  the headline counts.

Every number below is a cell of, a row count of, or arithmetic over
those CSVs; `check_mesh_gap2_csvs.py --summary` prints the same figures.

## Scope and split hygiene

Only `dev` parts of `manifests/corpus-manifest.csv` and the local
TR-1700 snapshot were opened.  Held-out v1 was not read; held-out v2 was
never touched.  CATIA binaries and the runtime JSONL are never
committed.  The regression sample is drawn from the dev manifest only
(`random.Random(37)`, file size <= 2 MB, the round-1 sample's part ids
excluded, the first 40 candidates that export at least one triangle).

## Result

From `mesh-gap2-before-after.csv` (all 17 rows were decoder-empty
before: 0 triangles, 0 face groups):

| class | rows | fixed | open |
|---|---:|---:|---:|
| `mesh-records-undecoded` | 1 | 0 | 1 |
| `see-body-records-unanchored` | 16 | 1 | 15 |

The one fixed row exports 24 triangles and 1 face group (an open
sheet).  The 40-part regression sample is identical 40/40: 116,710
triangles and 3,337 face groups before and after, none changed.

## The landed law: a leading LCP keep is the origin

`45bee87f37` is the only round-2 see-body part whose compact vertex node
walks exact at all (`mesh-gap2-census.csv`: walk-exact widths `1`,
shipped-token nodes `1`).  Its node's first 2-bit slot is a keep
(shape 0, no coordinate written), and the node's one face record has
fans that reference element 0:

    04 04 fd ff 00 00 00 01 00 17 8e b4 42 00 00 00
    00 00 00 96 42 00 00 48 42 00 00 00 00 bf 26 00
    00 ff ff 02 00 48 01 00 cd cc 4c 3e db 0f 49 3f
    a5 d4 68 53 00 0d 33 33 33 33 c3 3a 00 00 00 00

The committed keep-slot convention maps a reference to a missing element
onto the immediately preceding written element.  For an element whose
whole prefix is keep there is no preceding written element, so the
record was refused whole -- but the LCP state machine's initial state is
the origin `(0, 0, 0)` (P1i, the same initial state the composite table
walk uses), and that is exactly the vertex the keep run denotes.  The
decoder now resolves such a reference to the origin, appending the origin
point to the node's point list lazily: only a node whose records actually
reference it grows.  Every other gate is unchanged (walk-exact table,
byte-exact record closure, incremental edge guard, merged-mesh manifold).
The Rust twin (`port/src/geometry/seebody_gp.rs`, `resolve_ref`) carries
the same law.

## Experiment 1 -- count-width census (negative)

From `mesh-gap2-census.csv` over the 16 see-body rows: 112 node magics
and 99 `ff ff` tokens within 64 bytes of a magic.  At `token+4` the
count was read as u8/u16/u24/u32 and walked under the unchanged
walk-exact gate; the only (part, width) that walks exact is
`45bee87f37` at width 1 -- the already-shipped P1g u8 form.  Widths 2, 3
and 4 walk exact on 0 parts.  So the count field width is not what
declines the other 15.

Next experiment: the census's walk-exact failures all carry the
`a5 d4 68 53` signature followed directly by plausible f32 triples (no
2-bit table, no write count) -- e.g. `314092359a` reads
`... 35 01 00 00 09 00 [sag][angle][sig] 3d 03 87 41 39 8f 3f c2 ...`.
Try a table-less fully-written vertex region: `n_floats` raw triples after
the signature, identity element space, then the face records under the
same closure and manifold gates.  It must stay fail-closed: adopt only a
record set that closes byte-exact and assembles manifold.

## Experiment 2 -- signature-optional variant (negative, not applicable)

The variant was to be gated on sag/angle adjacency.  The census measures
15 adjacent sag/angle pairs across the 16 see-body parts, and the
signature is present in 13 of them (two parts carry two pairs).  The
three parts without the signature (`3bb2303ed3`, `7defbc3a93`,
`89fad3db71`) carry no adjacent sag/angle pair at all, so the eligible
count is 0: there is no node to test the variant on, and the signature
stays required.

Next experiment: none in this population -- the variant needs a part with
the adjacent pair and no signature, and no such part is measured yet.

## Experiment 3 -- W17 container/pool pairing (negative)

From the W17 row of `mesh-gap2-census.csv` (`bad44bdf52`, the 237.9 MB
part): the store carries 3 pool groups and 3 container reps (93,521
container points in total), and 3 of 3 reps pair exactly -- each rep's
point multiset is a subset of its following pool group's vertex
multiset.  The pairing law is therefore confirmed.  But the multiregion
reading over the 3 paired reps decodes 187,197 triangles with 1
degenerate member and a merged mesh that is NOT manifold, so the
adoption gate (non-empty, manifold, degenerate-free) declines it.

Member-filtering the one degenerate member cannot suffice: the manifold
gate fails independently (`merged_manifold` is 0 in the census).  Next
experiment: measure per-rep over-used edges against the loops the edge
guard refuses -- if every over-used edge sits in a loop the armed-seam
pass already refuses, decode the rep with the seam armed from the start
and re-test the merged gate; otherwise the tessellation is genuinely
non-manifold and the part stays outside the manifold export contract.

## Remaining open ids

All 16 open rows of `mesh-gap2-before-after.csv`:

* see-body, 15 parts -- no walk-exact vertex region under the shipped
  token or any census count width (`walk_exact_widths` empty in the
  census): `28eed7866a`, `314092359a`, `3bb2303ed3`, `4360727601`,
  `50ef4e9af9`, `5eeee020fc`, `77af3e0fd6`, `7defbc3a93`, `89fad3db71`,
  `989d0dbbdf`, `b6c0ff54d1`, `c98bce652d`, `ca533c0439`, `d5fe542dd6`,
  `d7e4a65dec`.
* mesh-records, 1 part -- `bad44bdf52`: the multiregion reading is not
  manifold (1 degenerate member), no other composite law covers the
  store.

The `curves-only` 25 parts (`33 3X` curves, CGMGeom never tessellated)
stay out of scope, as in dyn-29/dyn-30.

## Honest negatives

* No currently-exporting part changed: the regression sample is
  identical 40/40 and the new law only fires on a reference the previous
  code refused (the record was not emitted at all).
* No geometry is invented: the origin is the LCP state machine's
  initial state (P1i), the same value the composite table walk starts
  from; the record still has to close byte-exact and assemble manifold.
* Two of the three experiments are negatives, documented above with
  their next experiment; they are not counted as fixed.
* The leading-keep law is measured on one part: `candidate`.

## Dictionary entry

`docs/format/dictionary.json` gains
`seebody_compact_lcp.leading_keep_origin` (`candidate`), evidence
pointing here; `docs/format/geometry.md` gains the GE-SB2-leadingkeep
row.

## Reproduction

```bash
ulimit -Sv 6000000
# before the fix (origin/main tree) and after it:
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \
    --population round2 --out /tmp/gap2-before.jsonl
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \
    --population round2 --out /tmp/gap2-after.jsonl
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-gap2 \
    --before /tmp/gap2-before.jsonl --after /tmp/gap2-after.jsonl
# the new regression draw (seed 37, round-1 sample excluded):
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \
    --population regression --seed 37 \
    --exclude-csv docs/evidence/data/mesh-gap-regression-sample.csv \
    --out /tmp/reg2-before.jsonl
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \
    --population regression --seed 37 --reuse-run /tmp/reg2-before.jsonl \
    --out /tmp/reg2-after.jsonl
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-regression \
    --seed 37 --before /tmp/reg2-before.jsonl --after /tmp/reg2-after.jsonl \
    --reg-out docs/evidence/data/mesh-gap2-regression-sample.csv
# the experiment census:
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --census
```
