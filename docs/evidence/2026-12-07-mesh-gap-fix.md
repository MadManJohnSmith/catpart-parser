# Mesh-gap fix: the 32 decoder-gap parts (dyn-30, 2026-12-07)

Follow-up to dyn-29's empty-mesh classification
(`2026-12-07-empty-mesh-parts.md`, PR #133) and the Issue #83 verdict
(`2026-12-07-issue83-verdict.md`).  The 32 parts of the two gap classes
are the only ones that can move out of the no-mesh cap, so this note
investigates and, where the evidence pins a law, fixes their export.

Data committed with this note:

* [`mesh-gap-parts.csv`](data/mesh-gap-parts.csv) -- the 32-part
  population (dyn-29's `mesh-records-undecoded` + `see-body-records-
  unanchored` rows, dev + TR-1700), copied from the dyn-29 CSV.
* [`mesh-gap-before-after.csv`](data/mesh-gap-before-after.csv) -- one
  row per part: triangles and face groups before/after, the closed-shell
  verdict and the outcome.
* [`mesh-gap-regression-sample.csv`](data/mesh-gap-regression-sample.csv)
  -- the seeded 40-part sample of currently-exporting dev parts: the
  fail-closed guard, every row identical before/after.
* [`diag_mesh_gap_fix.py`](../../scripts/triage/diag_mesh_gap_fix.py)
  (`--run`, `--build-gap`, `--build-regression`, `--selftest`) builds the
  runtime JSONL and the joined CSVs; [`check_mesh_gap_csvs.py`](../../scripts/triage/check_mesh_gap_csvs.py)
  (`--summary`, `--selftest`) re-derives every aggregate from the
  committed rows; `tests/test_mesh_gap_csvs.py` runs it in CI and pins
  the headline counts.

Every number below is a cell of, a row count of, or arithmetic over
those CSVs; `check_mesh_gap_csvs.py --summary` prints the same figures.

## Scope and split hygiene

Only `dev` parts of `manifests/corpus-manifest.csv` and the local
TR-1700 snapshot were opened.  Held-out v1 was not read; held-out v2 was
never touched.  CATIA binaries and the runtime JSONL are never
committed.  The regression sample is drawn from the dev manifest only
(`random.Random(30)`, file size <= 2 MB, the first 40 candidates that
export at least one triangle).

## Result

From `mesh-gap-before-after.csv` (all 32 rows were decoder-empty before:
0 triangles, 0 face groups):

| class | rows | fixed | open |
|---|---:|---:|---:|
| `mesh-records-undecoded` | 7 | 6 | 1 |
| `see-body-records-unanchored` | 25 | 9 | 16 |

The fixed rows export 41,792 triangles and 863 face groups in total
(36,248 + 611 in the mesh-records class, 5,544 + 252 in the see-body
class).  Three of the six fixed mesh-records rows export a closed shell;
the three others and every fixed see-body row are open sheets, which is
what the source records describe (the see-body streams are face-GP
sheets; the store rows carry `open-shell` or the dup-pin weld).

The 40-part regression sample is identical 40/40: 92,064 triangles and
2,035 face groups before and after, none changed.

## Phase A -- `mesh-records-undecoded`

All 7 parts are composite stores: a `01 06` vertex pool plus `0x42`/
`0x4a`/`0x4c` strip records, and a token-bearing list node whose element
space holds the pool verbatim.  The primary table walk fails on every
one because the layout around the table is not the committed P1t
reading.  Two law gaps were measured:

* **The zero block is a lower bound, not a terminator.**  The committed
  `layout()` skips every zero dword after the counts and takes the next
  byte as the table.  When the table itself opens with zero bytes (its
  first elements are full `[x][y][z]` writes) the skip overshoots INTO
  the table.  The extent law already committed for the mixedwrite path
  (`_table_decode_extents`, stage-8 artifact 2) recovers the unique
  walk-exact extent.  On `079f6dab0e` (TR-1700) the unique extent is 1:
  the table starts inside the skipped run, the walk is exact, and the
  pool is absorbed.  The export now reports
  `identity-extent-recovery`.
* **The post-count attribute header.**  Five parts (`12dc542e`,
  `17dca565`, `1b0eef98`, `c6eaac5e`, `e42e3805`) carry
  `01 00 01 0k` right after the two counts, then `element_count * k`
  f32 values, one `00` byte, and only then the 2-bit table.  The stage-7
  multi-part container note already measured the f32 array as "PART 1"
  pairs (`2026-11-12-multipart-container.md`; `12dc542e` is one of its
  named stores).  The table after it walks exact and absorbs the pool on
  all five; the export reports `identity-attribute-table` (the component
  count is read from the header).  The adoption is fail-closed: exact walk, finite
  coordinates, pool absorbed (exact or within the committed noise
  tolerance).

Both recoveries run only after the raw-array and mixedwrite laws decline,
and both are additionally gated on a unique walk-exact extent, the
0-based element refs gate and the manifold assembly.  A store no law
covers keeps its `undecoded-variant` error with every gap named.

**Open: `bad44bdf52`** (the largest part in the population).  Its body
is the W17 container family (`00 00 00 01` at the counts end, then `c1`
raw f32 triples -- the form the multiregion path already decodes), one
container node per pool group, and the pool groups' sizes match the node
counts.  The pool-less multiregion fallback is
deliberately not entered when pool groups exist (the pool-absorption law
owns those stores), and the single-rep path has no container reading.
The multiregion reading over the three containers decodes the reps but
leaves one degenerate member, so its adoption gate (degenerate-free)
declines it.  Next concrete experiment: teach the per-rep container route
to pair each container node with its following pool group (the
`_rep_node_positions` law already pairs node/wrapper) and decide the one
degenerate member under the 2026-11-21 member-filter law instead of
declining the whole rep.

## Phase B -- `see-body-records-unanchored`

The compact see-body decoder (`seebody_gp`) needs a vertex region: a
`04 04 fd ff` node with a token, a float count, the `a5 d4 68 53` LCP
header, a 2-bit table that walks exact and a written region the face
records index.  The committed discovery accepts the token
`ff ff 02 00 <P1g>`.

The 9 fixed rows carry the token variant **`ff ff 00 ff <u32le
n_floats>`** instead.  On each of them the declared vertex count is
3-divisible, the table walk consumes exactly the declared write count and
every coordinate is plausible; the existing face-record closure gate and
edge guard then export the records (the see-body summary block carries
the accepted/total counts).  The new
form is a second discovery branch with the same walk-exact gate -- no
relaxation of any other gate.  The shipped form is tried first, so every
part that decodes today keeps its exact output.

**Open: the remaining 16 rows.**  They split between nodes with no
`ff ff` token within 64 bytes of the magic at all (e.g. `28eed7866a`,
`3bb2303ed3`, `4360727601`, `7defbc3a93`, `ca533c0439`) and nodes whose
count-first token is present but whose table walk is not exact
(`314092359a`, `5eeee020fc`, `b6c0ff54d1`, `d7e4a65dec`).  On
`28eed7866a` the bytes before `sag=0.2f`/`angle=pi/4` read `33 06 00`
(a possible 3-byte or u16 count) and the part carries the `a5 d4 68 53`
header; on `7defbc3a93` no `a5 d4 68 53` header exists at all although
`sag`/`angle` do.  Next concrete experiment: a bounded census of the
count field width (u8/u16/u24/u32 at token+4) across the 16, keeping the
same walk-exact and record-closure gates, plus an optional-signature
variant gated on `sag`/`angle` adjacency.

## Honest negatives

* No currently-exporting part changed: the regression sample is
  identical 40/40 and both recoveries only run on stores the primary laws
  already declined.
* No geometry is invented: every fixed row is a walk-exact decode whose
  written points absorb the part's own pool (Phase A) or reproduce the
  declared region (Phase B), followed by the unchanged record and
  manifold gates.
* One mesh-records row and 16 see-body rows stay open; they are named in
  the CSV with the next experiment above, not counted as fixed.
* The attribute array's semantics stay open (texture/parameter data?);
  only its LENGTH role in the layout is used, and the dictionary entry is
  `candidate`.
* The count-first token form is `candidate`: measured on the 9 parts,
  not yet on a second independent family.

## Dictionary entries

`docs/format/dictionary.json` gains
`composite_list_node.attribute_header`,
`composite_element_table.zero_block_extent` and
`seebody_compact_lcp.count_first_token` (all `candidate`, evidence
pointing here); `composite_list_node.attribute_header` records the
`01 00 01 0k` field and the k-component array.

## Reproduction

```bash
ulimit -Sv 6000000
# before the fix (origin/main tree):
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run --population gap --out /tmp/gap-before.jsonl
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run --population regression --sample-size 40 --seed 30 --out /tmp/reg-before.jsonl
# after the fix:
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run --population gap --out /tmp/gap-after.jsonl
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run --reuse-run /tmp/reg-before.jsonl --out /tmp/reg-after.jsonl
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-gap --before /tmp/gap-before.jsonl --after /tmp/gap-after.jsonl
.venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-regression --before /tmp/reg-before.jsonl --after /tmp/reg-after.jsonl
```
