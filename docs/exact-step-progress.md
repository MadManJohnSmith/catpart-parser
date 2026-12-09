# Exact STEP progress

**Status snapshot: 2026-12-09 · `main` at `ab7ee3d`**

This page is the current guide to the post-v1 exact STEP work. It separates
whole-corpus results from opt-in experiments and from the CATIA fidelity
scoreboard. A successful experimental solid is not automatically part of the
official corpus score or the default mesh export.

## What the project is trying to achieve

There are two related measures:

1. **Exact STEP solids on Dev:** produce a STEP B-rep that passes the
   preregistered OCCT checks for construction eligibility, valid closed solids,
   and mesh-to-solid volume and vertex-distance fidelity. The official Dev
   population is 1,381 parts. Development and tuning use Dev plus the TR-1700
   oracle; held-out v1 stays reserved for the final evaluation, and held-out v2
   is not opened.
2. **CATIA face fidelity on TR-1700 (Issue #83):** match more than 50% of the
   oracle faces on at least 5 of the 9 STEP files. A valid exact solid does not
   by itself establish that its faces are paired to CATIA's oracle.

## Scoreboard

| Track | Latest committed measurement | Current interpretation |
|---|---|---|
| Whole Dev exact STEP | Wave 5: **502/1,381 (36.35%)**, measured 2026-12-07. [Parts CSV](evidence/data/exact-step-wave5-dev-parts.csv) · [wave-5 evidence](evidence/2026-12-07-exact-step-wave5-dev-run.md) | Historical baseline. It predates the Rule 1 eligibility correction and signed-volume fallback fix. The whole-Dev result under current code is **not yet measured**. |
| Record-set exact STEP probe | The dyn-81 run recorded **92/92 candidates** and **2/2 controls** passing Rules 1–3; 94 rows and **984 emitted faces**. [Detail CSV](evidence/data/dyn81-record-set-exact.csv) · [summary CSV](evidence/data/dyn81-record-set-exact-summary.csv) · [dyn-81 note](evidence/2026-12-08-dyn-81-record-set-exact.md) | A fixed, opt-in run from before the later Rule 1 and signed-volume fixes. The rows use eligible surfaces/names and positive mesh volumes, but the probe has not been rerun. These are decoded record-set territories, not 92 proven CATIA bodies or 92 new corpus parts. |
| TR-1700 Issue #83 | Historical committed verdict: **0/9** exceeded 50% matched faces under both strict and half-cylinder metrics. [Per-STEP CSV](evidence/data/issue83-verdict-per-step.csv) · [verdict note](evidence/2026-12-07-issue83-verdict.md) | The run predates the Rule 1 correction; the current-contract verdict still needs re-evaluation. Target: at least 5/9. |

**Do not combine these rows.** The wave-5 figure counts Dev parts, dyn-81
counts selected record-set territories and controls, and Issue #83 counts
oracle STEP files.

## What changed on `main`

The following changes are merged and present in the snapshot above:

- **dyn-80 / PR #185:** retry the measured split-table interpretation for
  mixed compact see-body `0x50` records.
- **dyn-77 / PR #187:** add an opt-in export of independent record-set
  components; the default exporter remains unchanged.
- **dyn-121 / PR #189:** restore the preregistered Rule 1 metric boundary.
  Exporter support for `SURFACE_OF_REVOLUTION` remains, but it is not Rule 1
  eligible; a B-spline surface must be byte-decoded to count under the metric.
  Provenance residuals must be finite, nonnegative numeric values.
- **dyn-123 / PR #188:** preserve the sign of a computed mesh volume. An
  inward-wound mesh can no longer pass Rule 3 because its absolute volume was
  substituted for the preregistered signed value.

The exact STEP renderer is still an opt-in research path. The default
`catpart-export` command writes a binary PLY mesh and prints a JSON summary.
Faceted STEP output is a separate workflow; it is not produced by
`catpart-export`.

## Next steps

1. Run the full 1,381-part Dev exact STEP evaluation with the current Rule 1
   and signed-volume behavior, then commit its detail CSV and checker-backed
   summary. This replaces the old wave-5 number as the current corpus result.
2. Re-evaluate the TR-1700 Issue #83 verdict under the current Rule 1
   contract, keeping strict and half-cylinder metrics separate.
3. Use the record-set probe as evidence for the opt-in component path, while
   continuing to label the sets as candidates until CATIA body identity is
   established. Any default-path adoption needs its own measured before/after
   result.

## Branch and merge status at this snapshot

The decoder, record-set probe, Rule 1 correction, and signed-volume fix listed
above have all been merged to `main`. GitHub showed no open pull requests when
this page was prepared. The current official corpus score is pending a new
run; keeping that distinction visible is more useful than carrying forward a
stale percentage.

The committed evidence and its checkers are the source for the figures above:

```sh
python scripts/triage/check_exact_step_wave5_csvs.py
python scripts/triage/check_dyn81_csvs.py
python scripts/triage/check_issue83_verdict_csvs.py
```
