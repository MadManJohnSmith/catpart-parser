# Fleet T1 reconciliation: the WIP 4-bit patch vs main (2026-11-29)

**Status**: reconciliation verdict — **no code delta lands**. Every hunk
of `unified_4bit_facets_py.patch` (committed as a file on main at
`fb4b0af` for fleet distribution) is already byte-identical in main, or
is superseded by a later, corpus-validated change. The four count pins
are already on the unified law. Branch base: `fb4b0af` == origin/main
at dispatch (`git merge-base --is-ancestor fb4b0af HEAD` true; worktree
clean at `fb4b0af` before the measurement).

## Delta measurement (`fleet/t1-4bit-reconcile` @ `fb4b0af`)

`git apply --stat unified_4bit_facets_py.patch` →
`3 files changed, 175 insertions(+), 32 deletions(-)`
(composite.py 153, facets.py 34, tests/test_composite_export.py +20).

`git apply --3way`: facets.py and the test hunk apply as **pure
no-ops** — they are absent from `git diff HEAD` afterwards, i.e. their
postimages are byte-identical to HEAD. composite.py produces 2 conflict
regions (`grep -c '^<<<<<<<'` = 2); keeping "ours" in both and
re-diffing, the patch's ENTIRE residual delta vs HEAD measures
**14 insertions** (`git diff HEAD --stat`: 1 file changed,
14 insertions(+)):

- the `_has_count_table` helper plus its use in the
  `_short_record_spans` 0x41 span — the sum-only count-table probe of
  the first cut; and
- an early `_has_count_table`-gated `parse_041_record` branch inside
  `parse_strip_records`.

Both are superseded on main:

- The probe is deliberately gone. `cadbb44 fix(geometry): route 0x41
  through the anti-half-read battery` removed it; the committed note
  (docs/evidence/2026-11-23-unified-4bit-facets.md, § "The 0x41 guard
  (the canary)") records the mechanism and the rates: small u16 refs
  (`00 03`, `01 02`) sum to `n` by coincidence and the probe stole
  13/275 `0x41` records on the knurling screw, 5/87 on Audi and 17/943
  on Motor.
- The HEAD blob has no `def _has_count_table` (grep: no match), and the
  final order is in place: `parse_041_record` (composite.py:509) is
  called from the relaxed short-record route (composite.py:825) behind
  the #66/W1 `_half_read` battery, with
  `RELAXED_SHORT_MARKERS = (0x44, 0x41)` at composite.py:872 — the
  count law votes first, a battery-tripped winner is not resurrected, a
  clean/absent winner lets the 0x41 no-count list claim the bytes, and
  the battery runs again on the no-count winner.

**Decision**: the residual 14-line delta is NOT applied — it would
re-introduce the probe-steal regression and reference a helper main
deleted. The worktree was restored to `fb4b0af` (`git reset --hard`;
status clean). Main is the authority for the Python side; the Rust port
mirrors it (`3ceea2e` 1:1 port + re-pins, `93760ce` full-corpus parity
fix, 2026-11-29).

## The 4 count pins — already on the unified law (verified on `fb4b0af`)

grep over tests/ on this tree:

| part | pin | tests/test_composite_export.py |
|---|---:|---|
| labios/main | 9,622 | :1734 `assert summary["triangle_count"] == 9622` |
| 13bb5c0c | 270,136 | :1995 (old 229,732 named at :1992) |
| 545707b9 | 4,072 | :2108 |
| cd88ae9d | 9,710 | :2132 |

These are the evidence note's new pins; the old-law values appear only
in prose/history, not in the gates.

## Test suite (worktree-local venv, provenance checked)

Per the orchestrator's adjustment, pytest runs under a `.venv` inside
this worktree (gitignored), with the import provenance verified before
the suite:

    $ .venv/bin/python -c "import catpart; print(catpart.__file__)"
    /home/alan/.t3/worktrees/catpart-parser/fleet-t1-4bit-reconcile-17b1f80b326fd83f/src/catpart/__init__.py

    $ .venv/bin/python -m pytest --collect-only -q
    1113 tests collected in 0.59s

    $ .venv/bin/python -m pytest -q -rs
    1092 passed, 21 skipped in 49.29s

The brief's baseline (1,048 passed / 7 skipped) was measured on an
earlier tree; the corpus-free suite has grown since the 4-bit-era
anchor `3ceea2e` (port + re-pins): `git diff --stat 3ceea2e..HEAD --
tests/` = 13 files changed, 1416 insertions(+), 79 deletions(-),
across the W24-W28 commits (d93393e w26, e18e832 viewer, cd09ab6
phase3, bad5793 w28, 93760ce port parity, 04de331 W3/W15, ...). The 21
skips are measured (-rs) and all environmental: 6 playwright-absent
(viewer/assembly acceptance + reproduction smoke, a local-only tool per
spec §7), 7 console-script entry points not on PATH, 5 corpus-gated
composite cases, 2 position-layer corpus, 1 no-surface corpus gate
(120/120 files absent). No legal failures.

## Gate before push

`scripts/check.sh` (the local copy of ci.yml) — **exit 0**: ruff "All
checks passed!", pytest 1092 passed / 21 skipped (40.91s), the
claims/w12/w20 CSV quoting checkers, cargo build native +
wasm32-unknown-unknown, cargo fmt --check, cargo clippy -D warnings,
cargo test (295 passed port-side), wasm-pack build --release +
wasm-pack test --node (11 passed), pkg sync. One skip, declared by the
gate itself: "assembly viewer acceptance — playwright not installed in
.venv/bin/python".
