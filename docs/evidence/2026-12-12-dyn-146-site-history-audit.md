# dyn-146: independent numeric audit of the grind page (2026-12-12)

Target: the numbers the public site quotes about the fitness ladder, recomputed
from the committed artifacts instead of trusted from the page or its tests.
The ticket names five surfaces: `site/grind-data.js` (`classes.latest_row` and
`timeline`), the 45 rows of `fitness/history.jsonl`, the 45 pinned reports under
`fitness/reports/`, `tests/test_site_numbers.py` and
`tests/test_fitness_history.py`.  This audit is read-only over `site/`,
`fitness/` and `tests/`; it edits none of them.

**Result, in one paragraph.** 402 checks: **384 PASS, 5 FAIL, 13
NOT_DERIVABLE**.  The generated `latest_row`, all 22 run-bearing timeline
entries, all 45 history rows, all 45 report pins, and all 20 reproduced test
pins agree with the artifacts.  Five checks fail in two places.  Four are one
sentence in `site/grind.html:22`: it calls run `20261212T003327Z-00bbf7` the
"latest accepted run" and prints `92.69% (1,277/1,381 Dev)` with `28 Dev
gains`, but `92.69%` belongs to the actual latest row
`20261212T020324Z-9a461f` (`1,280/1,381`), `1,277/1,381` is `92.47%`, and the
latest cumulative gains since the 2026-11-29 run are `31`, not `28`.  The
sentence mixes the `00bbf7` snapshot with the current percentage.  The fifth
is timeline entry 20 (`site/grind-data.js:1`, post-v1.0, commit `d8554e0`):
it prints `1,137/1,381 (82.40%)`, but `1,137/1,381` is `82.33%`; the count is
from row `cfb51d` and the percentage from row `d2c9ff`.  The headline's run
id, count and gains, and all timeline numbers, are not pinned by a test.

Data committed with this note:

* [`dyn-146-checks.csv`](data/dyn-146-checks.csv) -- one row per check:
  `check_id, area, artifact, line, claim, observed, expected, status, evidence`.
* Builder: [`audit_site_history.py`](../../scripts/audit_site_history.py).
  It regenerates the CSV deterministically and exits `1` when a check FAILs
  (the five findings below are the expected exit code for this audit).
* No `site/`, `fitness/` or `tests/` file is modified.  The finding is
  reported, not fixed, per the ticket.

## 1. The five discrepancies

### 1.1 The headline: four checks in one sentence

All four live in the same lead sentence, `site/grind.html:22`:

> The latest accepted run, `20261212T003327Z-00bbf7`, is now at **92.69%**
> (**1,277/1,381** Dev) and 61/61 held-out, with **28 Dev gains**, 4 held-out
> gains and no losses.

| check | claim | site value (`site/grind.html:22`) | recomputed value | source |
|---|---|---|---|---|
| `SITE-GRIND-RUN` | latest accepted run id | `20261212T003327Z-00bbf7` | `20261212T020324Z-9a461f` | `fitness/history.jsonl:45` |
| `SITE-GRIND-DEV` | latest Dev pass/total | `1,277/1,381` | `1,280/1,381` | `fitness/history.jsonl:45` |
| `SITE-GRIND-INTERNAL` | count agrees with printed percentage | `1,277/1,381 = 92.47%`, printed `92.69%` | the two figures must agree | arithmetic on the same sentence |
| `SITE-GRIND-GAINS` | cumulative gains since the 2026-11-29 run | `28 Dev gains` | `31 Dev gains` | per-part join `20261129T192008Z-6b280b` (1,249) -> `20261212T020324Z-9a461f` (1,280), 0 losses |

The other two figures in the sentence are current and pass independently:
`SITE-GRIND-PCT` (`92.69` = the last row's `0.9268645908761767 * 100`) and
`SITE-GRIND-HO` (`61/61`).  That is the signature of a partial update: commit
`c07e7e0` changed only `92.61%` to `92.69%` in this sentence and left the run
id, the pass/total pair and the gain count at the `00bbf7` snapshot.  The
`28` is exactly the `6b280b` -> `00bbf7` delta (1,277 - 1,249); the `4`
held-out gains is the `6b280b` -> latest delta (61 - 57), so the sentence was
stale even before the last percentage edit.

**Why the green gate missed it.**  `tests/test_site_numbers.py:304-311` only
matches `is now at (\d+\.\d{2})% ` and compares that capture to the last
row's rate.  The run id, pass/total and gain count are never read by the test.
The other headline pins (`TS-L1-TILE`, `TS-L2HO-TILE`, `TS-L2DEV-TILE`,
`TS-L3-PILL`, `TS-L3-SUPPORT`, `TS-LEGEND`, `TS-POPULATIONS`,
`TS-PCT-SET`, `TS-GRIND-HEADLINE`) all pass; the gap is in the pin's scope,
not in the arithmetic it does check.

A related stale snapshot is not counted among the five: `site/index.html:102`
labels the L2 quality table with `accepted run 20261212T003327Z-00bbf7`; its
five classes partition 1,381 parts and its four pass classes sum to 1,277,
which matches that row exactly (`SITE-INDEX-L2TABLE` PASS).  It is a dated,
explicitly labelled snapshot, not a false claim, but it is one row behind the
current `1,280`; a reader comparing it with the current L2 tile sees the same
kind of currency gap without an outright contradiction.

## 2. `classes.latest_row`

Seven fields, all recomputed from the last accepted history row (line 45) and
its pinned report `fitness/reports/20261212T020324Z-9a461f.json:4`:

| field | `site/grind-data.js:1` | recomputed | status |
|---|---|---|---|
| `run_id` | `20261212T020324Z-9a461f` | `20261212T020324Z-9a461f` | PASS |
| `dev.pass` | `1280` | `1280` | PASS |
| `dev.total` | `1381` | `1381` | PASS |
| `dev.pct` | `92.69` | `92.69` (`1280/1381 = 92.6865%`) | PASS |
| `held_out.pass` | `61` | `61` | PASS |
| `held_out.total` | `61` | `61` | PASS |
| `held_out.pct` | `100.0` | `100.00` | PASS |

## 3. Timeline

The timeline has 42 entries: 22 carry a `run` reference and 20 do not.  For
the 22 run-bearing entries, `T*-RUN`, `T*-DATE` and `T*-DEV` are 22/22 PASS;
the 10 entries that quote held-out are 10/10 PASS; the explicit `+N`
increments are 10/10 PASS plus the one `76 -> 109` arrow; the W26
`fail->pass` pair and the full-XYZ gains/losses pair are 2/2 PASS; and all 18
zero-loss claims are 18/18 PASS against the per-part report deltas.  The
independent arithmetic runs on every quoted Dev/held-out count/percentage
pair and is 17/18 PASS: the one failure is `TL20-DEV-ARITH` above.

| # | date | stage | run | site Dev | history Dev | site held-out | other claims | result |
|---|---|---|---|---|---|---|---|---|
| 1 | 2026-11-10 | L2 baseline | `20261110T172440Z-3ea53d` | 76/1381 (5.50%) | 76/1381 (5.50%) | 0/61 | -- | PASS |
| 3 | 2026-11-11 | stage 2c | `20261111T190621Z-0cb73c` | 109 (7.89%) | 109 (7.89%) | -- | arrow PASS | PASS |
| 6 | 2026-11-11 | stage 3d | `20261111T222739Z-5681cd` | 734 (53.15%) | 734 (53.15%) | 48/61 | -- | PASS |
| 8 | 2026-11-12 | stage 5 | `20261112T180626Z-0359d4` | 871 (63.07%) | 871 (63.07%) | 55/61 | zero-loss PASS | PASS |
| 9 | 2026-11-12 | stage 6 | `20261112T191848Z-96c80f` | 886 (64.16%) | 886 (64.16%) | 55/61 | zero-loss PASS | PASS |
| 12 | 2026-11-12 | stage 9 | `20261112T234237Z-80b284` | 948 (68.65%) | 948 (68.65%) | 55/61 | zero-loss PASS | PASS |
| 13 | 2026-11-13 | stage 10 | `20261113T155028Z-1aac63` | 952 (68.94%) | 952 (68.94%) | 55/61 | zero-loss PASS | PASS |
| 15 | 2026-11-13 | stage 12 | `20261113T183024Z-071311` | 964 (69.80%) | 964 (69.80%) | 55/61 | zero-loss PASS | PASS |
| 16 | 2026-11-13 | stage 13 | `20261113T210248Z-ec1b5d` | 1001 (72.48%) | 1001 (72.48%) | -- | zero-loss PASS | PASS |
| 18 | 2026-11-13 | stage 15 | `20261113T231506Z-c2ab64` | 1033 (74.80%) | 1033 (74.80%) | 56/61 | zero-loss PASS | PASS |
| 28 | 2026-11-25 | W26 | `20261125T161156Z-c85026` | 1247/1381 (90.30%) | 1247/1381 (90.30%) | 57/61 | 80 fail->pass, 0 pass->fail PASS | PASS |
| 32 | 2026-12-11 | full-XYZ follow-up | `20261211T083831Z-5ec009` | 1266/1381 (91.67%) | 1266/1381 (91.67%) | 61/61 (100%) | 17+4 gains, 0 losses PASS | PASS |
| 33 | 2026-12-11 | E5 planar body | `20261211T213538Z-9079f6` | 1267/1381 (91.75%) | 1267/1381 (91.75%) | -- | +1, 0 losses PASS | PASS |
| 34 | 2026-12-11 | E5 multi-body planar | `20261211T221938Z-514e45` | 1268/1381 (91.82%) | 1268/1381 (91.82%) | -- | +1, 0 losses PASS | PASS |
| 35 | 2026-12-11 | E5 cylinder holes | `20261211T225523Z-234f8b` | 1270/1381 (91.96%) | 1270/1381 (91.96%) | -- | +2, 0 losses PASS | PASS |
| 36 | 2026-12-11 | E5 pocket fillets | `20261211T232754Z-ea7c07` | 1272/1381 (92.11%) | 1272/1381 (92.11%) | -- | +2, 0 losses PASS | PASS |
| 37 | 2026-12-12 | E5 cone faces | `20261212T000004Z-0bfab4` | 1275/1381 (92.32%) | 1275/1381 (92.32%) | -- | +3, 0 losses PASS | PASS |
| 38 | 2026-12-12 | E5 compact plane | `20261212T002047Z-17fe99` | 1276/1381 (92.40%) | 1276/1381 (92.40%) | -- | +1, 0 losses PASS | PASS |
| 39 | 2026-12-12 | E5 remaining planes | `20261212T003327Z-00bbf7` | 1277/1381 (92.47%) | 1277/1381 (92.47%) | -- | +1, 0 losses PASS | PASS |
| 40 | 2026-12-12 | E5 Jack_Branch_3 | `20261212T010808Z-6cd6c4` | 1278/1381 (92.54%) | 1278/1381 (92.54%) | -- | +1, 0 losses PASS | PASS |
| 41 | 2026-12-12 | E5 spline/cosine | `20261212T014109Z-3001e0` | 1279/1381 (92.61%) | 1279/1381 (92.61%) | -- | +1, 0 losses PASS | PASS |
| 42 | 2026-12-12 | E5 ellipse/extruded | `20261212T020324Z-9a461f` | 1280/1381 (92.69%) | 1280/1381 (92.69%) | -- | +1, 0 losses PASS | PASS |
| 20 | 2026-11-21 | post-v1.0 (no run) | commit `d8554e0` | 1137/1381 (82.40%) | 82.33% at `cfb51d`, 82.40% at `d2c9ff` | 57/61 (93.44%) | -- | **FAIL** |

The `+N` checks compare the quoted increment with the per-part report delta
against `baseline_run_id`, not with the previous timeline entry by position.
The zero-loss checks use the same join.  The 11 NOT_DERIVABLE timeline claims
are listed in section 6; they name export/A-B/byte metrics the history/report
schema does not carry.

## 4. History and reports

| table | checks | PASS |
|---|---|---|
| history inventory (count, uniqueness, order, baseline chain, denominators, verdict split, scalar-row inventory) | 7 | 7 |
| L1 rate equals clean/total on both splits | 45 | 45 |
| L2 rate equals pass/total on both splits | 41 | 41 |
| L3 rate equals resolved/total and `by_outcome` sums to `resolved` | 31 | 31 |
| report pin (identity, timestamp, verdict, baseline, no-regret block, scalars) | 45 | 45 |
| report integrity (split counts/rates, per-file statuses, failure-class sums, totals, file-list length) | 45 | 45 |
| report set equals the history paths (no orphan, no gap) | 1 | 1 |

The history has 45 rows, **38 accepted and 7 rejected**.  The accepted/rejected
chain is contiguous: every row's `baseline_run_id` is the previous accepted
row.  The last accepted row is `20261212T020324Z-9a461f`, Dev `1,280/1,381`
(`92.69%`), held-out `61/61` (`100.00%`), L3 `23/23`.  The 14 pre-L3 rows are
null; the 31 later rows carry the L3 block with `decoded + documented-negative
+ documented-open = resolved = total = 23`.

Two adjacent `grind-data.js` blocks were also recomputed because they share
the same artifacts, though they are outside the ticket's declared
`latest_row`+`timeline` scope:

| adjacent check | observed | recomputed | status |
|---|---|---|---|
| baseline census families sum to the population | 1,442 | 1,442 | PASS |
| fail-closed families | 269 | 269 | PASS |
| exported-but-failing families | 117 | 117 | PASS |
| `269 + 117` = stage-13 failures over both splits | 386 | 380 Dev + 6 held-out = 386 | PASS |
| fail-closed from the stage-13 report | 269 | 265 Dev + 4 held-out = 269 | PASS |
| exported-but-failing from the stage-13 report | 117 | 115 Dev + 2 held-out = 117 | PASS |
| marathon Dev / held-out | 1167/1381 (84.5%), 57/61 (93.44%) | same, row `38c46d` | PASS |
| W26 Dev / held-out | 1247/1381 (90.3%), 57/61 (93.44%) | same, row `c85026` | PASS |
| W26 failure split | 105 + 19 + 10 = 134 | same, report `c85026` | PASS |
| W26 new triangles | 31,887 | 9,690,411 - 9,658,524 = 31,887 | PASS |
| W26 closed among 80 gains | 23 | 23 | PASS |
| W26 open rate | 1,413/1,442 = 97.99%; 1,304+109+29 = 1,442 | same | PASS |

## 5. Test pins

All 20 checks derived from the two test files reproduce.  `pytest` also runs
the files themselves locally (exit 0); this audit adds the independent
recomputation, not a second test runner.

| pin | test location | observed | status |
|---|---|---|---|
| 45 committed history rows | `tests/test_fitness_history.py:173` | 45 | PASS |
| first 14 rows carry `L3: null` | `tests/test_fitness_history.py:177` | 14/14 | PASS |
| rows 15-45 carry an L3 block | `tests/test_fitness_history.py:178` | 31/31 | PASS |
| `LAST_ACCEPTED_RUN_ID` | `tests/test_fitness_history.py:72` | `20261212T020324Z-9a461f` | PASS |
| last row accepted | `tests/test_fitness_history.py:185` | `True` | PASS |
| verdict reason | `tests/test_fitness_history.py:187` | `L2 dev rose with L1 dev flat` | PASS |
| `dev_rose` | `tests/test_fitness_history.py:188` | `True` | PASS |
| `held_out_fell` | `tests/test_fitness_history.py:189` | `False` | PASS |
| L3 `resolved/total` | `tests/test_fitness_history.py:192` | `23/23` | PASS |
| `L3_BLOCK` | `tests/test_fitness_history.py:58` | matches row | PASS |
| L1 tile | `tests/test_site_numbers.py:122` (`site/index.html:35`) | `99.66%; 1,745 / 1,751 files; held-out 73/73` | PASS |
| L2 held-out tile | `tests/test_site_numbers.py:134` (`site/index.html:37`) | `100.00%; 61 / 61 parts` | PASS |
| L2 Dev tile | `tests/test_site_numbers.py:149` (`site/index.html:36`) | `92.69%; 1,280 / 1,381 parts; bar 74.80%` | PASS |
| L3 pill | `tests/test_site_numbers.py:215` (`site/index.html:94`) | `14 decoded / 3 negative / 6 open` | PASS |
| L3 support paragraph | `tests/test_site_numbers.py:215` (`site/index.html:96`) | all five outcome counts, no `%` | PASS |
| chart legend | `tests/test_site_numbers.py:249` (`site/index.html:51`) | original 80%, re-adjusted 74.80% at 2026-11-13 | PASS |
| current rate is not a bar | `tests/test_site_numbers.py:249` | absent | PASS |
| population labels | `tests/test_site_numbers.py:267` | `L2 dev (1,381 parts)`, `L2 held-out (61 parts)` | PASS |
| static percentage set | `tests/test_site_numbers.py:279` | `{92.69, 99.66, 100.00}` | PASS |
| grind headline percentage | `tests/test_site_numbers.py:304` | `92.69` | PASS |

The last row is the scope gap: the test's regex reaches only the percentage.
The audit's `SITE-GRIND-*` checks cover the rest of the same sentence and
produce the four failures in section 1.

## 6. Claims outside the history/report schema

The 13 NOT_DERIVABLE checks are recorded, not counted as discrepancies.  They
name a metric that `fitness/history.jsonl` and the pinned reports do not
carry:

* Timeline export/A-B counts: `exports 110 -> 753` (`5681cd`), `A/B 782 ->
  926 passes` (`0359d4`), `A/B 1,011 -> 1,039 exports` (`96c80f`), `exports
  1,039 -> 1,120 (+81)` (`80b284`), `exports 1,120 -> 1,132 (+12)` (`071311`),
  `exports 1,132 -> 1,173 (+41)` and `all 1,019 baseline passes byte-identical`
  (`ec1b5d`), `dup-pin-ALL (+24)`, `unordered-triangle dedup (+8)` and
  `exactly 35 rows changed` (`c2ab64`), and `80/80 Python==Rust summaries and
  PLY bytes` (`c85026`).
* Adjacent marathon claims: `1,203 pass->pass, 21 fail->pass, 0 pass->fail`
  against `cf1e158`, and the Submarino `742/757` snapshot with its `20
  fail->pass, 0 pass->fail`.

The 20 non-run timeline entries carry no `run` reference and were checked for
internal Dev/held-out count/percentage arithmetic rather than fitted to a
single row.
Entry 20 (`post-v1.0`, `d8554e0`) is the one arithmetic failure above; the
other 19 either pass or quote no dev/held-out fraction.  Their law/census
arithmetic is a separate census question; the ticket's row reconciliation
starts from the 22 entries that name a committed accepted run.

## 7. Reproduce

```sh
python3 scripts/audit_site_history.py
# 402 checks: 384 PASS, 5 FAIL, 13 NOT_DERIVABLE; exit 1 because of the 5 findings.

/home/alan/dev/catpart-parser/.venv/bin/python -m pytest \
  tests/test_site_numbers.py tests/test_fitness_history.py -q
# 39 passed

/home/alan/dev/catpart-parser/.venv/bin/ruff check scripts/audit_site_history.py
# All checks passed!
```

All gates ran locally: the audit reads only committed JSON/CSV/HTML files, and
the two test files are single-file runs.  No VM job was needed and no corpus
run, held-out-v2 run or binary artifact was touched.

Rama `fleet/dyn-146-site-history-audit` · SHA `PENDING` · MemAvailable `PENDING` MiB · Gates local: pytest 39 passed, ruff clean, audit 384/402 PASS + 5 FAIL + 13 NOT_DERIVABLE (5 findings by design) · Key: 5 discrepancias: 4 en `site/grind.html:22` y 1 en `site/grind-data.js:1` (entrada 20); 0 en `fitness/history.jsonl` o los 45 reportes.
