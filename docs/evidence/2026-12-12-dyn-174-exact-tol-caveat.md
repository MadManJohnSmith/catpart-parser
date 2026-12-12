# dyn-174: exact-metric tolerance caveat recount (2026-12-12)

Independent recount of the dyn-125 exact-metric tolerance caveat, recomputed
from `docs/evidence/data/dyn-125-dev-parts.csv` (1,381 rows) and
`docs/evidence/data/dyn-125-dev-summary.csv`, read-only and without reusing
the committed aggregates as input. It checks the declared claim that 39 of
the 530 exact rows carry an applied volume tolerance above 0.1 (maximum
8.617412), plus the per-band distribution and the affected-part list.

Tool: `scripts/triage/audit_dyn174_exact_tol.py` (stdlib only, deterministic).
Data committed with this note:

* [`dyn-174-exact-tol-checks.csv`](data/dyn-174-exact-tol-checks.csv) -- 27
  checks: population, summary, tolerance registration, caveat, chord rule,
  consistency, caveat by band, band-table sums.
* [`dyn-174-exact-tol-bands.csv`](data/dyn-174-exact-tol-bands.csv) --
  applied-tolerance quantiles per band (min, p25, median, p75, p90, p95,
  p99, max, rows above 0.1) for `ALL`, the planar/curved classes and the
  census bands.
* [`dyn-174-exact-tol-parts.csv`](data/dyn-174-exact-tol-parts.csv) -- the 39
  exact rows with applied tolerance above 0.1, sorted descending, with
  sha256, census band, applied tolerance, relative volume error, max vertex
  distance and payload path.

Quantiles use linear interpolation at `(n - 1) * p` (the common
numpy/R type-7 definition).

## Verdict

**Total match. No discrepancy.** All 27 checks return MATCH.

## Population

* 1,381 dev part rows, 1,381 unique sha256; 530 `exact_ok`.
* `dyn-125-dev-summary.csv` `all_dev_parts`: denominator 1,381, exact 530 --
  consistent with the parts CSV.

## Registered tolerance

Every exact row carries a registered applied tolerance: 0 rows with a blank
cell, 0 rows with a non-finite or non-positive value, 530 of 530 parsed. No
exact row is left without a tolerance.

## Pre-registered chord rule

The Rule 3 threshold persisted per row as `volume_tol_rel` is the
pre-registered chord rule: `1e-6` for all-PLANE solids, otherwise the
emitter's declared chord-height volume bound with a `1e-4` floor on curved
solids.

* 88 all-planar exact rows, all with exactly `1e-6`.
* 442 curved exact rows, smallest applied tolerance `1e-4` (the floor), none
  below it, maximum 8.617412.
* All 530 exact rows satisfy `rel_volume_err <= volume_tol_rel` and
  `max_vertex_dist_mm <= 1e-3`.

## Caveat recount

* Exact rows with applied tolerance **> 0.1: 39 / 530** (declared 39).
* Maximum applied tolerance on an exact row: **8.617412** (declared
  8.617412).
* Exact rows with applied tolerance > 1.0: 3 (2.946980, 4.156388,
  8.617412).
* By band: `planar_cyl` 26, `unfit_other` 12, `unfit_with_bspline_bytes` 1;
  `planar_only` 0, `no_closed_shell` 0. Sum 39.
* The largest-tolerance part is `SP02_BETA_Placement_Ailerons.CATPart`
  (sha256 `2abfc023...`, band `planar_cyl`, tolerance 8.617412, relative
  volume error 0.013725).

## Distribution per band

| band | exact rows | min | median | p90 | p95 | max | > 0.1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `ALL` | 530 | 1e-06 | 0.00298709 | 0.0764309 | 0.141505 | 8.61741 | 39 |
| `class_planar` | 88 | 1e-06 | 1e-06 | 1e-06 | 1e-06 | 1e-06 | 0 |
| `class_curved` | 442 | 0.0001 | 0.00493673 | 0.0955736 | 0.153818 | 8.61741 | 39 |
| `planar_only` | 88 | 1e-06 | 1e-06 | 1e-06 | 1e-06 | 1e-06 | 0 |
| `planar_cyl` | 353 | 0.0001 | 0.00330408 | 0.0827918 | 0.143603 | 8.61741 | 26 |
| `unfit_with_bspline_bytes` | 3 | 0.0154371 | 0.0154371 | 0.103642 | 0.114668 | 0.125693 | 1 |
| `unfit_other` | 81 | 0.000121948 | 0.0146854 | 0.126855 | 0.182191 | 0.39909 | 12 |
| `no_closed_shell` | 5 | 0.000975071 | 0.00677909 | 0.0582127 | 0.0737258 | 0.089239 | 0 |

Full-precision quantiles are in the bands CSV. Overall, the median applied
tolerance is `2.98709e-3`, p95 is `0.141505` and p99 is `0.377327`: the
caveat is concentrated in the curved upper tail, not the typical exact row.

## Interpretation

A pass means the row is within its own per-part chord tolerance, and that
tolerance can be loose for coarsely tessellated curved parts. The 39 rows
above 0.1 (26 of them in `planar_cyl`) are where the exact-metric pass says
the least about tight volume agreement; none of them is all-planar.

## Limits

* Read-only audit of the committed CSVs. No dyn-125 artifact was modified.
* The emitted STEP is not retained, so the declared chord bound cannot be
  recomputed from committed artifacts; this audit checks the branch rule
  (plane `1e-6`, curved floor `1e-4`) against the persisted applied
  tolerance, not the geometry that produced it.
* No corpus payload was opened and no CATIA binary, STEP or runtime JSONL is
  committed here.

## Reproduction

```sh
python3 scripts/triage/audit_dyn174_exact_tol.py
```

Exit status 0 and `checks: 27, mismatches: 0` means every check matches.
