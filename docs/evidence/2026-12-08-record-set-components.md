# Evidence: opt-in record-set components (dyn-77, 2026-12-08)

**Date**: 2026-12-08
**Status**: COMPLETE pilot. The opt-in exporter is implemented and tested;
the shipped default path is byte-for-byte unchanged.
**Question** (dyn-76 leftover): the 32 `Nut-Z04` record sets each
triangulate to a closed manifold solid and match the 32 oracle
placements, but the shipped mesh exports only one set. Can every set be
exported as its own component WITHOUT touching the default output?

**Answer**: **yes, as a strictly opt-in side path.** 
`catpart.geometry.export.export_record_set_components` decodes every
token-node record set of a no-pool store into independent components,
each in its own point/face id space with its own placement. The default
`build_export` path never calls it: the 9-step TR-1700 fidelity matcher's
read-only report is identical before and after (180 metrics, 0 changed).
`pool_group_count` is 0, so these remain solid CANDIDATES, not proven
CATPArt bodies, and no claim is made that all 32 sets become exact.

## Scope

Dev split and the nine TR-1700 oracle STEPs only. Held-out v1 is the
final Ola 6; held-out v2 was never opened. No CATIA binary and no emitted
STEP file is committed. The three dyn-76 CATParts are read read-only.

## Reproduction

```
.venv/bin/python scripts/triage/dyn77_record_set_components.py
.venv/bin/python scripts/triage/check_dyn77_csvs.py
.venv/bin/python scripts/triage/check_dyn77_csvs.py --selftest
.venv/bin/python -m pytest -q tests/test_record_set_components.py tests/test_dyn77_record_set_csvs.py
```

Inputs (local state, never committed):
`~/.local/state/catpart-parser/w9-sub/submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/Submarine-Tr-1700-S42-Catia/`
and the dyn-26 oracle dump
`~/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl`.
The fidelity table is the matcher's `--report` output on the branch's
merge-base and on this branch.

## Data

- `dyn77-record-set-components.csv` -- 92 rows, one per component:
  local point/face id counts, centroid/bbox, mesh status, matched oracle
  solid and distance.
- `dyn77-record-set-summary.csv` -- 3 rows, one per CATPart: set counts,
  lattice, oracle quantiles, OCCT status, shipped default mesh counts.
- `dyn77-cohort-preregistered.csv` -- 5 rows: the three dyn-76 products
  plus a previously-exact and a refused control, selected by the fixed
  rule recorded in the script.
- `dyn77-tr1700-fidelity-before-after.csv` -- 180 `(step_file, metric)`
  rows from the matcher's read-only report, base commit vs this branch.

## Findings

### Opt-in components

| Part | Record sets | Components | Local faces/set | Manifold+closed+oriented | Degenerate | Lattice | Oracle matched | Match min/median/p90 |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- | ---: | :--- |
| Nut-Z04 | 32 | 32 | 11 | 32/32 | 0 | 1;8;4 full | 32/32 | 0.2593 mm |
| Nut-Z04B | 32 | 32 | 11 | 32/32 | 0 | 1;8;4 full | 32/32 | 0.4201 mm |
| MD-Div-nut-Midd | 28 | 28 | 11 | 28/28 | 0 | 1;15;15 not full | 28/28 | 0.0000 mm |

Every component keeps its own point ids (`max triangle index <
vertex_count`) and its own face ids starting at 0 -- the same six or
eleven local face ids repeat across components and are never renamed into
a shared global space. Placement is preserved exactly: the Nut-Z04 set 0
centroid is `(852.4527, 134.9875, 234.1435)`, the dyn-76 CSV's value.

### Default path unchanged

`default_export_vertex_count`/`triangle_count` in the summary are the
shipped single-set mesh (42/80, 50/96, 32/60), equal to component 0's
counts -- the shipped reading still exports exactly one set. The
fidelity before/after table has **0 changed metrics** across all nine
TR-1700 STEP files.

### OCCT statuses and volumes

The cohort reports the committed OCCT statuses: `occt_unavailable` for
the three dyn-76 products' `MD-Control-power-room` oracle row, `ok` for
the previously-exact control and `not_emitted` for the refused control
(the latter two from `exact-step-wave5-dev-parts.csv`). **No OCCT volume
is committed** for any cohort row (`occt_volume_status=not_committed`):
the oracle dump's `occt_volume` cells are empty/`occt_unavailable`, and
the wave-5 CSV has no volume column. Inventing one would be worse than
leaving it empty; OCCT was also not available in this environment to
measure new volumes. The volumes are therefore an explicit open gap,
not a pass.

### What this is not

- Not a claim that the 32 sets are CATIA bodies: `pool_group_count=0`,
  so a record set is a decoded token-node territory, not a proven body.
- Not a change to the default mesh, the PLY, the STEP emitter or the
  matcher. The pilot is opt-in only; the exact-change table is empty.
- Not a resolution of the assembly/export gap: it shows the independent
  components CAN be represented without a core refactor, which was the
  dyn-77 feasibility question.

## Conclusion

`record-sets-match-oracle-placements` for all three parts, now with a
supported opt-in exporter: 92 independent components, every one a closed
oriented manifold, each preserving local ids and placement, with the
default path provably untouched. Malformed sets (a bad second node) and
ambiguous stores (`01 06` pool groups) fail closed with the set named.

## Validation

`check_dyn77_csvs.py` enforces header order, 92/3/5/180 row counts,
per-part count consistency, oracle quantile reproduction from the
component rows, the default mesh == component 0 cross-check, cohort
roles and honest empty volumes, zero fidelity changes over exactly the
nine TR-1700 STEPs, and that no CATIA binary or STEP file is tracked.
`--selftest` detects a tampered fidelity row; `tests/
test_dyn77_record_set_csvs.py` covers it.
