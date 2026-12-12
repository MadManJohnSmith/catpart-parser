# dyn-161: dictionary audit (2026-12-12)

Audit of assertions in `docs/format/DICTIONARY.md` and `docs/format/dictionary.json`
against the committed code and format documents. Read-only: no file under `docs/format/`
was modified. Structural validation was run with `PYTHONPATH=src python3 scripts/triage/check_format_dictionary.py`
(result: `ok: entries 100 | ...`).

Method: every `coverage` claim (179 total) in `dictionary.json` was checked for
numeric tokens against its cited source file (commas normalized). 156/179 carry
all of their numeric tokens verbatim in the cited source; the remaining 23 use
aggregated quantities (sums over CSV rows) or range notation and were
re-derived by summing the cited CSV columns (e.g. `spec-tree-product-summary.csv`
sums to walk_total 2,625, placed 2,143, identity 367, undecodable 115, declared
216, resolved 190, unresolved 26). All 23 resolve to the cited source under
aggregation; none was found false. Decoder symbols (Python `module:function` and
Rust path/symbol) for all 100 entries resolve under `PYTHONPATH=src`.

A 40-claim sample, one per entry where possible, is committed as
`docs/evidence/data/dyn-161-dictionary-claims.csv` (columns: claim_id, entry_id,
source, citation, claim, verdict, notes). Each row cites a `file:line` location
in the committed source. Verdicts in the sample: 40 verified, 0 false, 0
not-verifiable.

## Verdict

No false claim found in the audited 179 coverage claims. The dictionary's
numeric assertions are supported by their cited sources (verbatim or by
column aggregation). Decoder references are importable/greppable. The only
non-verifiable items are the documented `negative`/`unknown` gaps, which by
definition carry no decoded value and are correctly flagged as such.

## Counts

- entries: 100 (confirmed 51, candidate 36, negative 7, unknown 6)
- coverage claims: 179 (156 verbatim-verified, 23 aggregation-verified)
- sample CSV rows: 40 (all verified)

## Gates

- `check_format_dictionary.py`: ok (PYTHONPATH=src)
- render diff: not run (no edits to docs/format)
