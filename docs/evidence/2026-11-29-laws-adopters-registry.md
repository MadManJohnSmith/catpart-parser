# The candidate-vs-law adopters registry (audit debt item 6)

Date: 2026-11-29. Branch `fleet/v1-adopters-registry`.

## What the debt asked

[`audit-honesty.md`](audit-honesty.md) §[DEUDA DE INGENIERÍA] item 6: the
rules with 0–2 shipped adopters (the item names T3 "con fila rechazada",
#64, Fase 3, L1.1) had no "candidate vs ley" record — no per-rule
statement of where the rule lives in `src/`, how many adopters it ships,
whether it is a candidate or a law, and what would confirm or refute it.

## What landed

- Schema [`src/catpart/schema/laws-adopters-row-v0.json`](../../src/catpart/schema/laws-adopters-row-v0.json)
  (the `fitness-history-row-v0.json` pattern: one row per rule, additive
  within the version, validated through `catpart.schema.validate`, the
  stdlib-only fail-closed validator).
- Registry [`data/phase4-laws-adopters-v0.jsonl`](data/phase4-laws-adopters-v0.jsonl):
  10 rows — the 8 rules the phase4 audit (§4,
  [`data/phase4-laws-registry.csv`](data/phase4-laws-registry.csv))
  measures at 0–2 adopters, plus the two debt-named rules the same audit
  re-measured above the bar (T3 296/10 and #64 50/5, both laws).
- Validator `src/catpart/schema/laws_adopters.py` +
  `tests/test_laws_adopters_registry.py`: schema validation, the §4 bar
  recomputed per row, code sites resolved in-repo, evidence paths exist,
  pieces account the counts, and committed negatives (an invented rule, a
  state above the bar, a `not_found` row carrying a code site, pieces
  that do not account).

The registry is JSONL, not a `*claims*.csv`, so the quoting checker does
not apply; its hygiene check is the validator + tests above.

## Code resolution of the audit's names

| Rule (audit CSV name) | state | adopters | code site | resolution |
|---|---|---|---|---|
| T3 relaxed families 0x44/0x41 | law | 296 / 10 | `composite.py:872` `RELAXED_SHORT_MARKERS` | found |
| #64 P1g-escaped extended header forms | law | 50 / 5 | `composite.py:228-229` escaped regexes | found |
| Fase 3 relist skip (#70) + width tiebreak (#72) | candidate | 0 / 0 | `composite.py` relist path; `export.py:73` | found |
| L1.1 degenerate-free relist adoption | candidate | 0 / 0 | inside the #70 relist re-decode | inherited |
| surface-members-filtered (E5 member filter) | candidate | 2 / 1 | `export.py:69` `WARN_SURFACE_FILTERED` | found |
| stage-15 unordered-triangle dedup | candidate | 0 / 0 | `export.py:74` `WARN_DEDUP` | found |
| W1-B multi-region decode | candidate | 0 / 0 | `export.py:76` `WARN_MULTIREGION` | found |
| T1/T2 point-grid meshing | candidate | 0 / 0 | `grid.py`; `export.py:79-80` | found |
| W9 law R (rotation witness) | candidate | 2 / 1 | `fixtures_assembly.py` `_ROTATION_WITNESS_IDENTITY` | found |
| acc-Cont-Lft single-rep gate | candidate | 1 / 1 | the W1-B fire gate (`export.py`) | inherited |

No audit name resolved to `not_found`: every rule has either its own
symbol or the hosting mechanism the audit names. "L1.1" has no dedicated
symbol: the name appears in the relist warning message (`export.py:1347`)
and a `composite.py` comment (`:2627`), and it is registered as
`inherited` (it lives inside the #70 relist re-decode, exactly as the
audit CSV records) — not invented.

## The debt's "T3 con fila rechazada"

The committed fitness history (`fitness/history.jsonl`, 33 rows) carries
one rejected row on the audit's date for the "+0 L2 count":
`20261120T192800Z-c3cb79` (accepted=false, reason "dev did not rise",
2026-11-20; its committed report `fitness/reports/20261120T192800Z-c3cb79.json`
names the t3 families). The phase4 re-measure then promoted T3 to a law
(296 parts / 10 repositories) and held the plan's removal for the owner's
decision (§3).

## Not resolved here

- Per-part adopter ids: the warning/ablation counts (surface-members 2,
  T3 296, #64 50) come from run `20261129T151242Z-1cd630` and the
  ablation censuses; no per-part id list is committed in this checkout,
  so those rows carry `pieces_note` instead of inventing ids.
- W26 (80/1), #63 (14/1), primary seam (14/1), W4 0x50 (9/1), W28 (13/1):
  candidates above 2 adopters — outside the debt's 0–2 population;
  `phase4-laws-registry.csv` already records them.
- Promotion or removal of any row is measured, not decided, here: the
  confirm/refute fields state the criteria (the §4 bar; the row's
  method), and the audit keeps removal an owner decision.
