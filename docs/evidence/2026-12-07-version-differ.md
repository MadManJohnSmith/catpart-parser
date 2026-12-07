# Evidence: version differ — the first AI-copilot primitive (dyn-34, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE. `catpart.diff.diff_versions` is implemented and
evaluated on all **721** adjacent revision pairs: every pair evaluated
(0 timeouts, 0 errors), 574 export a mesh on both sides, 480 carry a
non-empty decoded diff, and only 31 explain any changed byte at all.
**Scope**: dev split only — the 924 revisions of
`manifests/revision-manifest.csv` (5 repos, all `split = dev`), grouped
into consecutive revisions of one file. The held-out splits are never
read. Binaries stay in the read-only corpus root and are never
committed.
**Method**: `src/catpart/diff/version_diff.py` (the differ) and
`scripts/triage/eval_version_diff.py` (the pair sweep, one corpus file at
a time, batches of 5, 120 s per pair with the mesh attempt bounded at
90 s and a mesh-free fallback at 30 s). The semantics only use shipped
decoders: the spec-tree scan (`scan_spec_tree`), the product walk
(`read_product_structure`), the constraint vocabulary, and the mesh
export (`export_mesh_with_faces`). Byte alignment is a bounded chunk-hash
matcher.
**Data**: `docs/evidence/data/version-diff-pairs.csv` (one row per pair)
and `docs/evidence/data/version-diff-summary.csv` (aggregates), checked
by `scripts/triage/check_version_diff_csvs.py`. Every number below is a
row there, a sum of rows, or arithmetic on rows.

Labels: **confirmed** = a hard count or an invariant; **candidate** = a
measured pattern below a law or a plausible decode; **inference** =
interpretation of measured values; **negative** = measured absence.
Every semantic entry in the document carries the label of the
`docs/format/dictionary.json` entry it relies on.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Adjacent revision pairs | **721** (511 part, 210 product) |
| Evaluated (`status = ok`) / timeout / error | **721 / 0 / 0** |
| Mesh exported on both sides | **574** (490 part, 84 product) |
| Mesh unavailable | **128** (126 product, 2 part) |
| Mesh attempt timed out, spec tree still diffed | **19** (all part) |
| Pairs with a non-empty decoded diff | **480** |
| … of those, pairs with any explained byte | **31** |
| Changed bytes (sum) | **3,601,063,317** |
| Explained bytes (sum) | **1,805** |
| Explained fraction (explained / changed) | **0.000001** |
| Feature changes (added + removed + renamed) | **356** |
| Parameter changes (added + removed + changed) | **0** |
| Constraint changes (added + removed) | **693** |
| Product-instance changes (added + removed + moved) | **279** |
| Parameter-vs-geometry checked / agree / disagree | **0 / 0 / 0** |

One sentence: **the differ detects real changes in every decoded layer
it can reach (features, constraints, instances, mesh measures), but the
decoded byte spans cover only 1,805 of 3.6 billion changed bytes
(0.000001), and no parameter changes exist at all in the historical
revision store, so the parameter-vs-geometry agreement test has an empty
population.**

## 2. The document

`diff_versions(a, b, *, mesh=True)` returns a `VersionDiff` validated
against `src/catpart/schema/version-diff-v1.json`; `summarize` renders one
deterministic paragraph that only restates its fields. Sections:
features (added / removed / renamed by name and type token), parameters
(added / removed / changed, with a name-suffix unit family and its own
confidence), constraints (added / removed), product instances (added /
removed / moved with a translation delta and rotation angle / placement
changed), geometry (bbox, signed volume, triangle and face-group deltas,
a bounded per-face-group changed sample), and `unexplained_bytes`
(changed regions with no semantic span, at most 64 listed; totals
exact).

No section can claim more than its decoder: a part has no decoded
constraints (the dictionary entry is a negative), a product without a
geometry store reports `geometry.unavailable` with the exporter's class,
and garbage input yields empty semantic sections with every byte
unexplained.

## 3. The parameter layer is empty on the revision store

`pairs_with_parameter_change = 0` and `parameter_changes = 0` in the
summary: across all 721 pairs not one shared parameter name changed a
value. This reproduces dyn-21's recorded negative — the historical
revision store does not carry the `fe`-marked value-record family the
spec-tree decoder reads — so the parameter layer contributes nothing on
this population, and `param_geom_checked / agree / disagree` is
**0 / 0 / 0**: the strongest test (a changed `Length` matching a bbox
change) could not be run, not that it passed.

## 4. Where the explanation is lost (ranked)

The ranking is by changed bytes that a layer cannot localize, using the
pair rows:

1. **The geometry store / opaque payload** — the largest limiter.
   574 pairs export a mesh, **407** have a non-zero geometric delta, and
   **259** of those explain **0** bytes. Parts carry
   **3,558,771,785** of the **3,601,063,317** changed bytes but only
   **29** explained bytes (5 pairs); products carry **42,291,532**
   changed bytes and **1,776** explained bytes (26 pairs). The mesh
   delta is a real decoded change, but nothing maps a mesh triangle back
   to a byte span, so geometry never counts as explained.
2. **The parameter record family** — absent from the revision store
   (§3): 0 changes, 0 bytes to explain.
3. **The feature-tree stream** — 356 feature changes on 108 pairs
   (83 part, 25 product). The names are framed and confirmed, but the
   records around them are not decoded, so a removed feature explains
   only its name span, never the record. 98 pairs add a feature,
   14 remove one and only 9 infer a rename.
4. **Constraints and product instances** — the layers that do produce
   explained bytes: 693 constraint changes on 50 product pairs and 279
   instance changes on 60 product pairs. Their names are located in the
   pool and counted, but the constraint targets and the transform record
   identity stay undecoded.

A second honest reading of the same rows: **449** pairs have a decoded
diff and still explain zero bytes, and the median pair explained
fraction is **0**.

## 5. Worked examples

Derived text only: the exact `python -m catpart.diff A B` summary of
each pair (reproducible from the pair id through the committed revision
manifest). No binary is committed.

**vd-0227** — `diseño_3d/lengua/lengua_v2/lengua.CATProduct`,
399393 B vs 414368 B (the best explanation of the run: 431 bytes):

> Version diff of product 399393 B vs product 414368 B: 414400 bytes
> differ, 431 explained (0.1%) and 413969 unexplained. Features: 1
> added, 0 removed, 12 renamed (added types: Offset 1). Constraints: 24
> added, 32 removed. Product instances: 6 added, 1 removed, 0 moved, 0
> placement-changed. Geometry: unavailable (B: missing-geometry-store).
> Unexplained regions listed: 1.

**vd-0210** — `diseño_3d/lengua/lengua_v2/lengua.CATProduct`,
65335 B vs 314421 B (the most semantic entries of the run, 159):

> Version diff of product 65335 B vs product 314421 B: 314432 bytes
> differ, 98 explained (0.0%) and 314334 unexplained. Features: 30
> added, 0 removed, 9 renamed (added types: Offset 30). Constraints: 88
> added, 9 removed. Product instances: 22 added, 1 removed, 0 moved, 0
> placement-changed. Geometry: unavailable (A: missing-geometry-store;
> B: missing-geometry-store). Unexplained regions listed: 1.

**vd-0058** — `diseño_3d/cachete/cachete_soporte_mirror.CATPart`,
5465733 B vs 797538 B (a mesh-bearing part: a real geometric delta and
zero explained bytes):

> Version diff of part 5465733 B vs part 797538 B: 5465752 bytes differ,
> 0 explained (0.0%) and 5465752 unexplained. Features: 0 added, 29
> removed, 0 renamed. Geometry (inference): bbox extent delta 183.47,
> 935.558, 4021.19; triangle delta -12192; face groups changed 0 (+0 /
> -207). Unexplained regions listed: 1.

## 6. What this detector does NOT discriminate

Per section, the explicit edge:

- **features** — does not discriminate a rename from an unrelated
  remove + add: a rename is only inferred by pairing same-type
  leftovers, and no byte marks an edit. Multiplicity is compared as a
  multiset, not by instance identity.
- **parameters** — does not decode which record slot a value belongs to
  (the record layout is candidate); occurrences of one name are aligned
  equal values first, then position, so a reorder with a changed
  multiset is a candidate change, not a proven edit. No unit is stored:
  `deg`/`mm` are name-suffix readings with their own confidence.
- **constraints** — product pool names only: a constraint's existence is
  counted, what it constrains is not decoded (the target ids are a
  documented negative). Parts report the negative, not an empty success.
- **product instances** — does not discriminate a moved instance from a
  re-bound transform matrix: the placement binding is candidate. Equal
  duplicate names pair by order.
- **geometry** — the mesh is the stored tessellation, not the B-Rep;
  volume is the signed tetra sum and is not a hard measure on open
  shells; the per-face-group changed flag is a heuristic on area and
  area-weighted normal, not a decoded face identity.
- **unexplained_bytes** — chunk-granular alignment: a changed span can
  overstate the change, and a replacement counts only where both sides
  are covered. The `structure` label is territorial (header,
  geometry-store, spec-tree, trailer, payload), not a causal claim.

## 7. Negatives, recorded honestly

- **The explained fraction is ~0**: 1,805 of 3,601,063,317 bytes
  (0.000001). The max per-pair fraction is 0.001453 (vd-0132) and the
  median is 0.
- **No parameter change**: the historical revision store has no
  `fe`-marked value site, so the parameter layer and its bbox agreement
  test are empty (§3).
- **Geometry is not byte-localizable**: 259 pairs change the mesh and
  explain 0 bytes; 167 mesh-ok pairs have every measured delta zero
  (same tessellation, different bytes).
- **Mesh coverage is not total**: 19 mesh attempts timed out (all part,
  spec tree still diffed through the fallback), 128 pairs have no
  exportable mesh (126 product, 2 part).
- **Renames are inference**: 39 renamed features over 9 pairs.
- **The summary is conservative by construction**: a replacement span
  needs both sides covered, so a decoded name on one side of an uneven
  region explains nothing.

## 8. Reproduction

```bash
# one wedge of the size-ordered schedule (parallel wedges use --start/--stride)
ulimit -Sv 4000000
.venv/bin/python scripts/triage/eval_version_diff.py \
    --start 0 --stride 4 --limit 40 --batch-size 5 \
    --shard-dir /tmp/opencode/vd-shards
# merge every shard into the two committed CSVs
.venv/bin/python scripts/triage/eval_version_diff.py --merge \
    --shard-dir /tmp/opencode/vd-shards
# mechanical CSV check (also a scripts/check.sh step)
.venv/bin/python scripts/triage/check_version_diff_csvs.py
# corpus-free tests
.venv/bin/python -m pytest -q tests/test_version_diff.py
# a single pair, JSON document
.venv/bin/python -m catpart.diff A.CATPart B.CATPart --json
```
