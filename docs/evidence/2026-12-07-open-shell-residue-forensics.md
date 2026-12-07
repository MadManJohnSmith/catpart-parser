# Open-shell residue forensics: the three unexplored wave-5 buckets (dyn-55, 2026-12-07)

Follow-up to the wave-5 full-`dev` exact STEP run
([2026-12-07](2026-12-07-exact-step-wave5-dev-run.md)), the dyn-28 shell
closure diagnosis ([2026-12-07](2026-12-07-no-closed-shell.md)) and the
dyn-27 unfitted-face taxonomy
([2026-12-07](2026-12-07-unfitted-faces-taxonomy.md)).

On post-`cp-08c` `main` (`1e5debf`) three wave-5 `dev` failure buckets
had never been opened: the 50 `weldable-crack` parts still refusing
`no-closed-shell`, the 31 `unfitted-faces` parts missing from the dyn-27
per-part CSV, and the 29 `export-failed` parts. This note derives the
exact 110-part selection from the committed CSVs, diagnoses each bucket,
and records what is fixable and what is an honest negative.

Data committed with this note:

* [`open-shell-residue-parts.csv`](data/open-shell-residue-parts.csv) -
  one row per selected part with its wave-5 verdict and bucket-specific
  diagnosis.
* [`open-shell-residue-summary.csv`](data/open-shell-residue-summary.csv)
  - the long-format aggregate per bucket.
* [`diag_open_shell_residue.py`](../../scripts/triage/diag_open_shell_residue.py)
  (`--selftest`, `--build-csvs`), the deterministic diagnosis and CSV
  builder.
* [`check_open_shell_residue_csvs.py`](../../scripts/triage/check_open_shell_residue_csvs.py)
  (`--selftest`, `--summary`), the independent hygiene/arithmetic check.
* [`tests/test_open_shell_residue_csvs.py`](../../tests/test_open_shell_residue_csvs.py)
  runs it in CI.

## Scope and split hygiene

Only the `dev` split was opened. The selection is derived from
`exact-step-wave5-dev-parts.csv`, the `dev` rows of
`no-closed-shell-diag.csv`, `unfitted-faces-per-part.csv` and
`manifests/corpus-manifest.csv`; every selected part is a `dev` `part`
manifest row. Held-out v1 was not opened; held-out v2 was never touched.
CATIA binaries and generated STEP files are not committed; the runtime
JSONL lives under
`~/.local/state/catpart-parser/coding-plan/runs/dyn-55/`.

## Deterministic selection (50 + 31 + 29)

| bucket | rule over the committed CSVs | count |
|---|---|---:|
| `weldable-crack` | wave-5 parts with `primary_cause=no-closed-shell` whose dyn-28 row is `root_cause_class=weldable-crack` | 50 |
| `newly-exposed-unfitted` | wave-5 parts with `primary_cause=unfitted-faces` and no dyn-27 per-part row | 31 |
| `export-failed` | wave-5 parts whose refusal starts with `export-failed` | 29 |

The three sets are disjoint (`0` shared part ids), which is why the
selection is exactly 110 rows. `diag_open_shell_residue.py --selftest`
re-derives the selection and asserts each part is a `dev` manifest row;
`check_open_shell_residue_csvs.py` re-derives it independently.

## Method

The run uses the mandated runner protocol:

```bash
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000; CARGO_BUILD_JOBS=2 \
  .venv/bin/python scripts/triage/diag_open_shell_residue.py \
    --batch-size 25 --part-timeout-s 600 --resume'
```

One process at a time under the machine-wide lock, 8 GiB virtual memory
cap, per-part wall-clock cap and resume. The diagnosis never runs OCCT
and never fits the production surfaces.

* **weldable-crack**: decode, measure boundary loops/lengths and
  non-manifold edges, run one measured closure pass (orientation + weld
  + T-junction at the production `1e-4` mm), and measure the geometric
  snap potential at `1e-3` and `1e-2` mm - the nearest distance from each
  boundary vertex to a non-incident boundary edge (p50/max over the
  vertices) and the count of boundary vertex pairs within each
  tolerance.
* **newly-exposed unfitted**: replay the production decode + refine
  path, extract the closed components and classify every rejected
  closed-shell group with the dyn-27 family fitter (plane, cylinder,
  cone, sphere, torus, revolution, B-spline, none).
* **export-failed**: read-only inspection of the CATPart container table
  (kind law K1), the storage blocks and the nested-store locator
  (`CATStdCont`, then `CATXDocLinkCont`/`CATSeeBodyCont`, then any other
  container), the same probe order the exporter uses.

Every figure below is a cell or arithmetic over the two committed CSVs;
`check_open_shell_residue_csvs.py --summary` prints the same numbers.

## Results

### weldable-crack residue (50 parts)

All 50 are still `no-closed-shell`; none has a non-manifold edge. Their
boundary is 44,089 edges / 4,572.393 mm in total, and every part carries
boundary vertices that are coincident within `1e-4` mm (50/50; 43 have
bit-exact duplicates). The per-part minimum vertex-to-edge gap is `0` mm
for all 50 - a coincident opposite edge always exists - but the worst
vertex's nearest gap has p50 `0.531044` mm and max `401.604097` mm, and
only 22 parts stay at or below `1e-3` mm for every boundary vertex.

One measured closure pass at the production `1e-4` mm closes a shell on
just 3 parts (they still refuse `no-closed-shell` in wave-5, so a closed
component is not a passing part). The blocker split is 19
`small-gap-snap-1e-3`, 15 `missing-face`, 13 `open-tessellation` and the
3 `weld-closes-1e-4`. Snapping is therefore the plausible lever for at
most 19 parts; the other 28 mix a coincident seam with a wide rim or a
planar hole.

### newly-exposed unfitted faces (31 parts)

After the production closure the shell is a single closed solid for all
31 parts (24 closed by `weld`, 5 by `t-junction`, 2 by `orient`), which
is why they were absent from the raw-group dyn-27 population. 27 parts
carry at least one rejected closed-shell group; the 4 others have no
rejected group inside the extracted shell yet still refuse
`unfitted-faces`.

362 rejected groups were classified: `none` 258 (22 parts), `bspline`
68 (10 parts), `torus` 28 (6), `revolution` 7 (3), `cone` 1 (1). 4
groups are ambiguous between two families. The rejected area is
9,844,870.591393 mm2. The `none` family alone is 258 of 362 groups and
is present on 22 of 31 parts, so an added analytic family can only
unlock a minority.

### export-failed (29 parts)

25 files carry a `CATPrtCont` container table; 4 have no table at all
(kind `unknown`). 19 refuse `missing-geometry-store` and 10 refuse
`empty-geometry-store`.

The 10 empty parts all have a `CATStdCont` storage block: 9 validate a
store there and the 10th validates one in another container
(`CATBRepModeContainer`). No part validates a store in `CATXDocLinkCont`
or `CATSeeBodyCont`. Of the 19 missing parts, 15 are CATParts with
storage blocks - 13 of them name `CATSeeBodyCont` and 13 `CGMGeom`, but
none names `CATStdCont` - and 4 have no container table or storage block.

## Honest negatives and what is not measured

* **Weld residue**: non-manifold edges are `0` everywhere, so this is not
  a non-manifold split problem. The coincident boundary vertices are real,
  but only 3 parts close at `1e-4`; snapping alone is not demonstrated to
  close the other 47. Whether a larger tolerance closes them was not
  measured (the 1e-3/1e-2 columns are geometric potential, not a closure
  run), and the fail-closed weld may revert for reasons the boundary
  metrics do not see (orientation, several open components).
* **Unfitted**: the family fits are purely geometric over the decoded
  tessellation; `none` means no family reproduced the group within
  `1e-3` mm, and 258 of 362 groups are `none`. The 4 parts with no
  rejected group inside the extracted shell are not explained here: the
  emitter may reject groups that lie outside the extracted solid.
* **Export**: no product-only CATPart was found (all with a table name
  `CATPrtCont`). The 4 unknown files have no container table, so their
  content cannot be named from the table. The 13 missing parts that carry
  `CATSeeBodyCont`/`CGMGeom` blocks are *not* proven to hold usable
  geometry there - the store locator validates nothing in those regions.
  The 10 empty parts locate a store body with zero geometry pools, so
  their geometry, if any, is outside the nested stream store.
* The diagnosis never fits the production surfaces and never runs OCCT;
  it says nothing about exact STEP validity beyond the wave-5 verdicts.
* Held-out v1/v2 were not opened; the full 1,436-part metric population is
  not claimed.

## State

`The three wave-5 residue buckets are now characterised.  Weld residue is
not non-manifold and not a pure gap: only 19/50 have every boundary vertex
within 1e-3 mm, 3 close a shell at 1e-4, and the rest have wide rims or
planar holes.  The 31 newly-exposed unfitted parts are all single closed
solids after closure; their 362 rejected groups are dominated by the
unclassified none family (258), with B-spline 68, torus 28, revolution 7
and cone 1.  The 29 export failures split into 19 missing stores (15
CATParts with blocks but no CATStdCont, 4 with no table) and 10 empty
stores (9 CATStdCont, 1 other container).  No alternative container
validated a store where the exporter had failed.`

## Reproduction

```bash
# 1. diagnosis (raw JSONL outside git)
flock /tmp/catpart-corpus-run.lock bash -lc '
  ulimit -Sv 8000000; CARGO_BUILD_JOBS=2 \
  .venv/bin/python scripts/triage/diag_open_shell_residue.py \
    --batch-size 25 --part-timeout-s 600 --resume'
.venv/bin/python scripts/triage/diag_open_shell_residue.py --build-csvs

# 2. hygiene
.venv/bin/python scripts/triage/check_open_shell_residue_csvs.py --selftest
.venv/bin/python scripts/triage/check_open_shell_residue_csvs.py --summary
.venv/bin/pytest tests/test_open_shell_residue_csvs.py -q
```
