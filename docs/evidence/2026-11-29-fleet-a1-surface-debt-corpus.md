# Fleet A1 — surface-debt corpus-wide run (audit debt #4, channel r10)

2026-11-29 · branch `fleet/a1-surface-area-corpus-r10` · base `8da2a60`
(`fleet/a1-surface-area`), harness `scripts/triage/fleet_a1_surface_debt.py`
unchanged, `src_dirty: false` in the run's header record.

The honesty audit's debt #4 (`audit-honesty.md`, [Deuda de ingeniería 4]) asks
for the discarded-surface routes (`primary-loop-manifold-skip`,
`extended-header-geometry-declined`, `EdgeGuard`) quantified in mm². On this
branch the phase 4 note (`2026-11-29-phase4-fidelity-and-laws.md`, commit
`98ca056`) already carries the dev + held-out table backed by
`data/phase4-f-int.csv`; channel A1's machine holds no corpus, so it landed
the harness (`8da2a60`) with the fixture-matrix run only
(`data/fleet-a1-surface-debt-fixtures.jsonl`). This note records the
corpus-wide run the harness's `--corpus-root` mode was written for — run on
the host that holds the corpus — and its cross-check against the phase 4
table.

## Run

    nice -n 5 .venv/bin/python scripts/triage/fleet_a1_surface_debt.py \
        --corpus-root /home/alan/dev/catpart-corpus --workers 6 \
        --out docs/evidence/data/fleet-a1-surface-debt-corpus.jsonl

Launched 17:37 CST 2026-11-29 at 1-min load 7.76 (the fitness channel's
12-core run had drained), 6 workers, exit 0, ~8 min. Header of the committed
JSONL: `mode: corpus`, `parts: 1442`, `commit: 8da2a60…`, `src_dirty: false`.
Records: **1,442; ok 1,413** (1,352 dev + 61 held-out); 29 not-ok
(`missing-geometry-store` 19, `empty-geometry-store` 10 — the no-mesh parts,
no declined surface on them); **unreconciled: 0**. Exported area over ok
parts: 161,087,436,054.075 mm² total, 161,079,208,726.215 mm² dev.

Selftest (`--selftest`): all three discriminating edges hold —
`primary-loop-manifold-skip` positive measures 0.050 mm², the seam-declined
negative reports no loss, `dup-pin-guard-refused` positive measures
600.000 mm².

## Declined-surface table (this run)

| Route/site | Full corpus (parts / units / mm²) | Dev (parts / units / mm²) | Held-out (derived: full − dev) |
|---|---|---|---|
| extended-header-geometry-declined | 36 / 345 / 14,072,525,041.395 | 36 / 345 / 14,072,525,041.395 | 0 / 0 / 0 |
| dup-pin-guard-refused | 26 / 1,031 / 57,781,629.561 | 20 / 521 / 57,608,223.742 | 6 / 510 / 173,405.819 |
| seebody-record-refused | 1 / 1 / 153.219 | 1 / 1 / 153.219 | 0 / 0 / 0 |
| primary-loop-manifold-skip | 14 / 16 / 0.823 | 14 / 16 / 0.823 | 0 / 0 / 0 |
| t3-relaxed-refused | 1 / 1 / 0.000 | 1 / 1 / 0.000 | 0 / 0 / 0 |

Full and dev columns are straight aggregations of the committed JSONL
records; the held-out column is the arithmetic difference of those two
measured rows. Cross-check against the committed phase 4 table
(`2026-11-29-phase4-fidelity-and-laws.md`): dev extended-header
36 / 345 / 14,072,525,041; dev dup-pin guard 20 / 521 / 57,608,224; dev
primary sliver 14 / 16 / 0.8; dev see-body 1 / 1 / 153; dev T3 1 / 1 / 0.0;
held-out dup-pin guard 6 / 510 / 173,406 — **agreement to the rounding digit
on every row**; ok-part counts agree (1,352 dev / 61 held-out;
unreconciled 0 / 0).

## The tail, with evidence

`50c37f72816f…` (dev, ok) carries alone `extended-header-geometry-declined`
2 units → **13,909,472,887.630 mm²**, 98.84 % of the route's corpus total,
declined against 10,791,701,195.307 mm² exported (1.29×). This reproduces the
phase 4 note's callout ("One part (`50c37f72`) accounts for 13.9 × 10⁹ mm²,
declined against 10.8 × 10⁹ mm² exported") from per-part JSONL evidence
committed on this branch. Reading: an **upper bound** on absent surface,
never a measurement of it — these are records the guard was right to refuse.

## No-discrimination line

As the harness states (module docstring): declined mm² is an upper bound on
missing surface — refused units are usually re-listings of already-emitted
surface or misreads; the wrapper cannot tell lost surface from
already-present surface or from a misread, so a declined unit whose caller's
`points` do not cover its indices is counted, never measured. The share is
therefore published per route with the tail named (`50c37f72` above; `ef61cfc2`
up to 52× per phase 4), never as a corpus scalar.

## Backing artifacts

- `docs/evidence/data/fleet-a1-surface-debt-corpus.jsonl` — this run
  (1,443 lines: header + 1,442 records, f_int format)
- `docs/evidence/data/phase4-f-int.csv` — phase 4's per-part rows (63 parts
  with any declined unit, per that note)
- `docs/evidence/data/fleet-a1-surface-debt-fixtures.jsonl` — A1's
  fixture-matrix run

Debt #4 status: the figures the dispatch cited as the pre-existing reference
(extended-header 36 / 345 / 14,072,525,041 mm²; primary slivers 14 / 16 /
0.8 mm²) are the phase 4 note's committed dev row, and this run's committed
JSONL reproduces them corpus-wide to the rounding digit.
