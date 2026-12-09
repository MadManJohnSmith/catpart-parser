# Evidence: TR-1700 multi-body placement source (dyn-76, 2026-12-08)

**Date**: 2026-12-08
**Status**: COMPLETE. Phase-0 read-only diagnostic; no production code,
evaluator path, or CATIA binary touched.
**Question** (dyn-75 leftover): do the 32 `Nut-Z04` placements — the 8x4
translation lattice seen among the 32 `MD-Control-power-room` oracle
solids — exist in the source CATPart records, or only in the CATIA STEP
oracle?
**Answer**: **they exist in the source records.** `Nut-Z04.CATPart`
decodes to 32 record sets on a full `1;8;4` centroid lattice; every set
triangulates to exactly one closed manifold solid before the manifold
guard, and all 32 oracle solids are matched 1:1 to the 32 sets at a
constant centroid→axis distance of 0.2593 mm. The oracle is not
inventing placements.

## Reproduction

```
python scripts/triage/diag_tr1700_multibody_source.py --probe
python scripts/triage/diag_tr1700_multibody_source.py --build-csvs
python scripts/triage/diag_tr1700_multibody_source.py --summary
python scripts/triage/diag_tr1700_multibody_source.py --selftest
python scripts/triage/check_tr1700_multibody_source_csvs.py
python scripts/triage/check_tr1700_multibody_source_csvs.py --selftest
python -m pytest tests/test_tr1700_multibody_source_csvs.py
```

`--probe` writes (never committed)
`~/.local/state/catpart-parser/coding-plan/runs/dyn-76/{parts,record-sets,oracle-placements}.jsonl`;
`--build-csvs` regenerates the four committed tables deterministically
from those JSONL files. Inputs:

- CATParts:
  `~/.local/state/catpart-parser/w9-sub/submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/Submarine-Tr-1700-S42-Catia/`
  (`Nut-Z04.CATPart` sha256 `a8f22873…a29b`, 504,032 B;
  `Nut-Z04B.CATPart` sha256 `960158d8…1d38`, 700,400 B;
  `MD-Div-nut-Midd.CATPart` sha256 `3f0cddf9…1f71`, 367,667 B —
  full hashes in the parts CSV).
- Oracle: `~/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl`
  (dyn-26 dump, 20,694 solids; only `MD-Control-power-room` rows of the
  three product names are read). Join scale for this STEP is 1.0
  (`p32.W9_JOIN_SCALES`).

Scope: dev split + the nine TR-1700 oracle STEPs. Held-out v1/v2 was
never opened; no CATIA binary is committed.

## Data

- `docs/evidence/data/tr1700-multibody-source-parts.csv` — 3 rows,
  one per CATPart.
- `docs/evidence/data/tr1700-multibody-source-record-sets.csv` — 92
  rows, one per `(CATPart, record set)`.
- `docs/evidence/data/tr1700-multibody-source-oracle.csv` — 92 rows,
  one per `(STEP, product, solid_eid)` oracle placement.
- `docs/evidence/data/tr1700-multibody-source-summary.csv` — 54
  `section,key,metric,value` aggregates, all recomputed by the checker.

Every number below is a cell of one of these CSVs or arithmetic on
cells. Labels: **confirmed** = hard count/invariant; **candidate** =
measured pattern; **inference** = interpretation; **negative** =
measured absence.

## Findings

### Primary: Nut-Z04

| Measurement | Value | Source |
| :--- | ---: | :--- |
| record sets decoded | **32** (32/32, law `table`, node_points 42) | sets CSV |
| record-set centroid lattice | **1;8;4 — full** (32 = 1·8·4) | parts CSV |
| distinct normal signatures across sets | **1** (`12ca9f02f49d`) | summary CSV |
| per-set triangulation | 80 tris, 0 degenerate, **1 closed component before guard, 1 manifold solid, 0 excluded** | sets CSV |
| facet records per set | 11 (8 strip + 3 extended); 352 total in body = export `facet_record_count` | sets + parts CSV |
| oracle solids (`MD-Control-power-room`) | **32**, lattice full | parts + oracle CSV |
| set↔oracle assignment | **32/32 matched ≤ 1 mm and ≤ 5 mm** | parts CSV |
| match distance (centroid → cyl-axis line) | min = median = p90 = **0.2593 mm** | parts CSV |
| shipped export mesh | 1 component, closed before guard, 1 manifold solid; 42 verts / 80 tris | parts CSV |

The 8×4 lattice dyn-75 saw in the oracle is present in the source as
32 decoded record sets: identical shape (one normal signature, same
80-triangle triangulation), translated centroids on a full 1·8·4 grid.
Each set's centroid sits a constant 0.2593 mm off its matched oracle
cylinder axis — the expected rigid offset of an off-axis nut centroid,
identical for all 32 because the shape is identical.

### Secondary checks

| Part | record sets | lattice | oracle solids | matched ≤5 mm | min dist | export mesh outcome |
| :--- | ---: | :--- | ---: | ---: | ---: | :--- |
| Nut-Z04B | 32 (law `table`, node_points 50, 96 tris/set) | 1;8;4 full | 32 | 32/32 | 0.4201 mm | 1 closed component → 1 manifold solid |
| MD-Div-nut-Midd | 28 (60 tris/set) | 1;15;15 **not full** | 28 | 28/28 | ~0.0000 mm (≤ 8e-7 mm raw) | 1 closed component before guard, **0 manifold solids** (`excluded_not_oriented=1`) |

- **Nut-Z04B** replicates the primary result on a different tessellation
  (50 points, 96 tris): same 1;8;4 lattice, same single normal
  signature, 32/32 oracle match at a constant 0.4201 mm.
- **MD-Div-nut-Midd** has 28 record sets, each still one closed
  manifold solid, matching all 28 oracle solids essentially on-axis
  (axisymmetric part → centroid on the cylinder axis). Its 15 distinct
  normal signatures and non-full 1;15;15 lattice reflect a genuinely
  different placement pattern, not a decode failure. Its *shipped
  export mesh* is the interesting negative: one closed component that
  `extract_closed_components` refuses as not-oriented — the per-set
  triangulations are all valid, so this is an export-path assembly
  effect, not missing source geometry. (candidate)

### What a "record set" is — and is not

`pool_group_count` is **0** for all three parts: no `01 06` pool-group
wrappers were found, so these are **not** proven CATPart bodies. A
record set here is a token-bearing list node's decoded point/record
territory (`[region_end, next token node)`), the same territory law
`composite._decode_per_rep` uses. The export path
(`identity-table-walk`, store ordinal 3) resolves the body through one
node's point pool — `export_node_points` equals one node's `node_points`
(42/50/32) and `export_triangle_count` equals one set's triangulation
(80/96/60) while `export_facet_record_count` counts all records in the
body (352/352/308). So the production mesh carries **one** of the 32
copies; the other 31 exist only as decoded record sets plus oracle
placements. Whether CATIA authored them as 32 bodies, one body with
pattern instances, or scattered records is a CATPart-structure question
this probe does not settle — **negative**: no body-count claim is made
from face or record counts.

## Conclusion

`record-sets-match-oracle-placements` for all three parts
(parts CSV, `diagnostic_conclusion`). The dyn-75 ambiguity resolves to:
the 32 Nut-Z04 placements **are in the source CATPart records** — 32
decoded record sets on a full 1;8;4 lattice, each a closed manifold
solid, bijectively matched to all 32 `MD-Control-power-room` oracle
solids. The gap dyn-75 measured is therefore an **export/assembly gap**
(the shipped composite mesh emits one record set's geometry), not a
missing-geometry gap. Whether the fix belongs in composite decode
(emit all record sets) or in the evaluator's multi-body handling is a
dyn-77+ decision; this probe changes nothing.

## Validation

`check_tr1700_multibody_source_csvs.py` enforces header width, key
uniqueness, part↔set↔oracle cross-references in both directions,
lattice/quantile/conclusion recomputation, and exact summary
reproduction; `tests/test_tr1700_multibody_source_csvs.py` covers the
checker, the diag selftest, committed-CSV integrity, and tamper
detection. All pass (8 tests).
