# The dup-pin oracle on the corpus (r11): first real-geometry slice, incomplete run

Date: 2026-11-29. Branch `fleet/v3-dup-pin-oracle-corpus-r11`, base
`770ff99` (the oracle's own commit; contains `fb4b0af`). This is the
first contact of [`the dup-pin oracle`](2026-11-29-dup-pin-oracle.md)
with real corpus geometry: the fixture run was 0-decidable by
construction, and every number below comes from actual `33 3X`
records.

**Status: INCOMPLETE RUN.** The dispatch's two segment launches were
killed by session-level failures (a 429/3008 turn death at 17:58 and an
orchestrator interruption at ~18:05), and segment 2 was cut by SIGTERM
at 18:26:41 per the turn rule. What survived is the manifest-prefix
slice of the 788-part dup-pin population: **53 parts with verdict data
(47 dev + 6 held-out) of 788**. Nothing below extrapolates to the rest
of the population. A parallel channel (r12) was running the same
population to a separate out-dir (`~/.local/state/catpart-parser/v3b-r12/`);
its complete run is the one that should anchor any corpus-wide claim.

## 1. What ran (commands)

Population selection (Python, stdlib only, read-only on the G2
artifacts): every line of
`~/.local/state/catpart-parser/g2-r3/parts-baseline.jsonl` whose
`quality.dup_pin_loops > 0` (788 parts: 732 dev + 56 held-out), joined
by `sha256` against `manifests/corpus-manifest.csv` (0 misses, 0 split
disagreements) and resolved against `/home/alan/dev/catpart-corpus`
(788/788 paths verified with `os.path.isfile`; 3 samples checked
explicitly). The list is at
`~/.local/state/catpart-parser/r11/parts.txt` (788 lines, manifest
order).

Run (both segments, identical CLI):

```
nice -n 5 .venv/bin/python -I scripts/triage/dup_pin_oracle.py \
    --out-dir <out-dir> [--loops-csv L --claims-csv C] \
    $(cat parts.txt)   # via xargs -d '\n', one invocation
```

- Segment 1 (17:55:09 - 17:58): out-dir `~/.local/state/catpart-parser/v3b/`.
  Killed with the failed turn. Surviving artifact:
  `~/.local/state/catpart-parser/r11/loops1.csv` (10,644 loop rows).
- Segment 2 (18:10:46 - 18:26:41, cut): out-dir
  `~/.local/state/catpart-parser/v3b2/`, explicit
  `--loops-csv ~/.local/state/catpart-parser/r11/loops2.csv`. The CSV
  stayed in the writer buffer (0 rows flushed), but the per-part summary
  log (`-u`, `~/.local/state/catpart-parser/r11/run2.log`) recorded
  5 complete parts (parts at manifest positions 49..53; segment 2's
  list started at position 49, exactly where segment 1 died).

The venv is `worktree/.venv` (`python3 -m venv` + `pip install -e .`;
`import catpart` resolves to `src/catpart/__init__.py`).

## 2. Validation of the surviving numbers

- Segment-1 column sums reproduce the two known first-run logs exactly:
  part 1 `SP02_ALPHA5_SEPA2_RETENUE_ROULEMENT` skips (27, 38, 5, 0) and
  part 2 `SP02_MAQUETTE_VITE` (4, 22, 387, 854), byte-identical to the
  per-part log lines printed by the (lost) 17:54 dry run. The CSV
  column semantics (`skips_verified/corner/violated/undecided`) are
  therefore confirmed, not guessed.
- Segment 1's final piece (`ALPHA_SEPA_SUPPORT_SERVO`, manifest
  position 49) was buffer-truncated in `loops1.csv` (5 of its ~60 rows
  survived). Segment 2 re-processed that exact position first and the
  log gives the complete record (19 loops, battery 19/19, skips
  (5, 22, 0, 0)); the table uses the log2 record and excludes the
  truncated rows. Every other segment-1 piece precedes it in file
  order, so no other piece can be buffer-truncated.
- `valve cover.CATPart` (position 44) wrote no rows in segment 1; its
  loop-level outcome is unknown from the surviving artifacts (most
  consistent with battery-supported 0, i.e. the shipped gate refusing
  every loop, but that is an inference, not an observation). It is not
  counted in the tables.

## 3. Verdict tables (53 parts with data)

Primary classification is per-skip, as the oracle defines it. Units:
skips, except where noted. Source:
[docs/evidence/data/dup-pin-oracle-r11-partial-verdicts.csv](../data/dup-pin-oracle-r11-partial-verdicts.csv)
(53 rows, one per part).

By split (parts 53 = 47 dev + 6 held-out; 11,264 loops; 33,477 skips):

| split | parts | loops | verified | verified-corner | violated | undecided | coincident-flagged loops | slot-conflicts |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| dev | 47 | 10,031 | 1,216 | 2,515 | 9,467 | 16,613 | 1 | 5 |
| held-out | 6 | 1,233 | 135 | 724 | 1,450 | 1,357 | 0 | 0 |
| total | 53 | 11,264 | 1,351 | 3,239 | 10,917 | 17,970 | 1 | 5 |

By detected version:

| version | parts | loops | verified | corner | violated | undecided | slot-conflicts |
|---|---:|---:|---:|---:|---:|---:|---:|
| V5R16SP0HF0 | 1 | 43 | 47 | 14 | 28 | 20 | 3 |
| V5R18SP0HF0 | 1 | 80 | 22 | 89 | 12 | 3 | 0 |
| V5R19SP0HF0 | 27 | 5,675 | 888 | 1,142 | 7,655 | 6,351 | 2 |
| V5R19SP5HF0 | 3 | 919 | 23 | 175 | 262 | 1,187 | 0 |
| V5R20SP0HF0 | 6 | 401 | 51 | 85 | 278 | 564 | 0 |
| V5R20SP2HF0 | 1 | 19 | 4 | 0 | 25 | 46 | 0 |
| V5R21SP0HF0 | 13 | 2,340 | 313 | 1,734 | 2,526 | 1,719 | 0 |
| V5R21SP2HF0 | 1 | 1,787 | 3 | 0 | 131 | 8,080 | 0 |

Loop-level verdict distribution (the `verdict` column, segment-1 rows
only, 48 pieces): verified 416, violated 4,151, undecided 4,698,
partial 1,374. Segment 2's log does not carry per-loop rows, so the
loop-level table is segment-1-scoped.

`unpinnable`: 0 loops observed with that verdict in the segment-1 rows;
not observable in segment 2's log-only record.

## 4. What this constrains about the dup-pin law (U4-D)

Between the decided skips (15,507 of 33,477; 46.3% decided): 4,590
verify (29.6%) and 10,917 violate (70.4%). A `violated` skip is the
oracle's discriminating case: its written neighbors carry curve
memberships and the pinned point lies on none of them - under the law's
claim (pin = bit-exact coordinates of the immediately preceding written
element) that cannot happen on a correctly pinned skip. On this slice,
the law's adjacency fails on the majority of decided skips, and it
fails on BOTH splits (dev 71.7% of decided, held-out 62.8%) and across
every detected version with decided skips.

Honest limits, in order of weight:

- **Piece-level skew dominates the ratio.** One part
  (`SP02_BETA_Moule-Negatif-Coupleur`, V5R19SP0HF0, 522 loops) carries
  786 of the 10,917 violated skips, and the V5R21SP2HF0 part (1,787
  loops) is 98.4% undecided (8,080 of 8,214 skips). The per-part distribution in the CSV is
  the real evidence; the aggregate ratio is a mean over unequal
  weights.
- **The oracle had never seen real geometry.** The fixture run was
  0-decidable by construction, so these 15,507 decided skips are also
  the oracle's first calibration on real `33 3X` records. Its
  constraint side is self-guarded (a curve only constrains a skip whose
  own written neighbors lie on it), but the corpus-wide behavior of the
  foreign-record caveat and of the shell-not-curve weakness (no plane
  normal on `33 37`/`33 33`) is measured here for the first time, not
  by the committed synthetic negatives.
- **Consistency is not bit-exactness** (oracle doc section 2): a
  `verified` skip proves the pin is consistent with the skip's boundary
  geometry, not identical to the writer's vertex. Symmetrically, a
  `violated` skip only falsifies the adjacency, not the exact bytes.
- **Slot-conflicts (5) are direct law contradictions** under the
  oracle's own definition (same slot verified in one loop, violated in
  another): 3 in `Battery6Volts` (V5R16SP0HF0), 2 in the Moule part.
  The coincident-neighbor flag fired on exactly 1 loop (the V5R21SP2HF0
  part).

**Reading.** This slice does not confirm U4-D; it puts the burden on
the violated majority and on the 5 slot-conflicts, which are
impossible under the law unless one loop's constraint set is wrong. The
next decisive step is the complete 788-part run (the r12 channel's
`v3b-r12` out-dir, plus any re-run of this slice) and a review of the
oracle's violated cases against raw bytes on 2-3 named parts from the
CSV - if the oracle survives that byte-level audit, the corpus is
telling us the dup-pin adjacency (the law's own candidate set) is
substantially different from what the weld law claims.

## 5. Debts and hygiene

- The verdict CSV is a new evidence-data family outside the
  `*claims*.csv` glob; per dispatch-recipes it owes its own
  width/format checker at introduction. Not written in this ticket
  (time-box); it is mechanical and unblocks the merge, not the data.
- `scripts/check.sh` cargo steps were not run (no code changes in this
  ticket; docs + one CSV). `ruff check` (src, tests, the oracle script):
  clean. `pytest -q`: 1,107 passed, 21 skipped (50.0 s) in the worktree
  venv, with `ruff`/`pytest` installed ad hoc into it.
- The claimed-not-modified G2 artifacts and the corpus were read
  read-only; no corpus bytes are committed.
