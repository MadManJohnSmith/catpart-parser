# dyn-169: classify documented non-container refusals separately

## Change

The dyn-154 fixture is the 11-byte `placeholder` file, whose SHA-256 and
corpus metadata are pinned in `docs/evidence/data/dyn-142-l1-fails.csv`.
Both short-header guards now raise `NotACatiaContainerError`, a subclass of
`ValueError`, so existing callers that catch `ValueError` continue to work.
The L1 runner catches that subtype before its generic exception boundary and
records `not-catia-container`. Other exceptions still use `crash`.

The report schema and counters include the new classification so generated
fitness reports remain schema-valid. The CLI's short-file guard uses the same
exception type as `parse_header`.

## Historical comparability

The pinned dyn-142 CSV has one `crash` row for the dyn-154 SHA-256. Under the
new code, that same file is `not-catia-container`; the old report's class
histogram and the new histogram are therefore not directly comparable. The
file remains non-clean, so the L1 clean numerator and denominator are
unchanged. Other classifications and all fitness scores retain their existing
definitions. Recount old and new CSV/report artifacts with the same code
version before comparing classification histograms across this change.

## Tests and gates

- `tests/test_dyn154_l1_crash_repro.py` pins the fixture hash, both exception
  guards, `ValueError` compatibility, and the new runner label.
- Existing short-file assertions and Python/port fidelity expectations were
  updated for the classification split. The port's classification remains
  unchanged.
- Local `tests/test_dyn154_l1_crash_repro.py`: 4 passed; local
  `tests/test_fitness_runner.py`: 46 passed; local `ruff check`: clean.
- Local `tests/test_fitness_speed.py`: attempted twice; both runs failed in
  the test's parity-histogram expectation for the intentionally changed
  label. The expectation was corrected after the second failure; stopped
  reruns per the ticket instruction. `scripts/check.sh` was not run on the
  VM because the stop condition was reached. Final gates remain unverified.
