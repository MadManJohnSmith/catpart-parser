# G2/r3 (honesty audit debt #1): the dup-pin weld ablated through an in-src toggle

Date: 2026-11-29. Branch `fleet/g2-dup-pin-ablation-r3` (worktree off `fb4b0af`).
This note measures the audit's engineering debt #1
([audit-honesty.md §DEUDA #1](audit-honesty.md): "dup-pin (U4-D) sostiene loops
en 788/1,304 piezas pass con 90.4 % de loops no verificables y precisión
95.6 % ... Falta una ablación medida (L2 y mm² con y sin la ley)") on the
current fleet HEAD, through a clean in-source toggle instead of the
monkey-patch. Phase 3 measured the same ablation on `cd09ab6` through
`scripts/ablate_dup_pin.py`
([2026-11-29-phase3-dup-pin-ablation.md](2026-11-29-phase3-dup-pin-ablation.md));
its L2 delta and closed-shell losses reproduce here.

## 1. The toggle

`src/catpart/geometry/composite.py` gains `DUP_PIN_DISABLED`, read once at
import from `CATPART_DISABLE_DUP_PIN` (1/true/yes/on), and `_e0b_dup_pin`
short-circuits on it to the conservative rule the weld relaxes: every dropped
curve-entry loop stays dropped (`loops = 0`, `refused = len(dropped)`, no
triangles). The law and its battery are untouched, and no other code path
reads the flag. The return dict is exactly the `_no_weld` replacement the two
committed ablation wrappers install
(`scripts/ablate_dup_pin.py`, `scripts/measure_parts.py --mode dup-pin-off`),
so a toggle-ablated run and a monkey-patch-ablated run produce the same
output — verified on the smoke part `08f2eccbef48714a` (`2_Cellules_Li-ion.CATPart`):
baseline 1,736 triangles, ablated 0 triangles, identical under both methods.

## 2. Runs and exact provenance

Every run below executed on Gallifrey against the full manifest
(1,824 rows, `corpus_digest` `dc75f8fe9156dd69...`, corpus root
`/home/alan/dev/catpart-corpus`), from this worktree at `fb4b0af` with the
toggle applied (uncommitted at run time; `src_dirty: true` in the
measurement headers). The toggle is present but inactive in every baseline
run (env unset), so each baseline measures `fb4b0af` behavior.

```
.venv/bin/catpart-fitness --manifest manifests/corpus-manifest.csv \
    --corpus-root /home/alan/dev/catpart-corpus \
    --fitness-dir ~/.local/state/catpart-parser/g2-r3/fit-baseline
CATPART_DISABLE_DUP_PIN=1 .venv/bin/catpart-fitness ... \
    --fitness-dir ~/.local/state/catpart-parser/g2-r3/fit-ablated
.venv/bin/python scripts/measure_parts.py --mode baseline \
    --corpus-root /home/alan/dev/catpart-corpus \
    --out ~/.local/state/catpart-parser/g2-r3/parts-baseline.jsonl --workers 5
.venv/bin/python scripts/measure_parts.py --mode dup-pin-off ... \
    --out ~/.local/state/catpart-parser/g2-r3/parts-duppinoff.jsonl --workers 5
```

Output directories deliberately live OUTSIDE the repository: `run_fitness`
appends its row to the committed `fitness/history.jsonl`, and ablation rows
must not enter the acceptance ledger (the same rule
`scripts/ablate_dup_pin.py`'s docstring states: "never the repository's own
`fitness/`"). Nothing under `fitness/` was written by these runs. Run
artifacts (history rows, reports, per-part JSONLs, this measurement's logs)
are at `~/.local/state/catpart-parser/g2-r3/` and are not committed; the
figures below cite them. Per-part rows are available for a committed
`docs/evidence/data/` CSV if the owner wants one.

| Run | Tool | Run id |
|---|---|---|
| L2 fitness, baseline | `catpart-fitness` (python engine, in-process) | `20261129T231821Z-fb49ab` |
| L2 fitness, dup-pin disabled | `catpart-fitness` + `CATPART_DISABLE_DUP_PIN=1` | `20261129T231706Z-e7585e` |
| Per-part geometry, baseline | `scripts/measure_parts.py --mode baseline` | header `{"mode": "baseline", "commit": "fb4b0af..."}` |
| Per-part geometry, dup-pin off | `scripts/measure_parts.py --mode dup-pin-off` | header `{"mode": "dup-pin-off", ...}` |

## 3. L2 (fitness, full corpus)

The baseline reproduces the committed accepted row `20261129T192008Z-6b280b`
(W28) exactly: L2 dev 1,249/1,381, held-out 57/61 — the setup
(worktree, corpus root, venv) is verified before the delta is read.

| | Baseline | Dup-pin disabled | Delta |
|---|---:|---:|---:|
| L2 dev pass | 1,249 / 1,381 (90.4417 %) | 1,248 / 1,381 (90.3693 %) | −1 part (−0.0724 pp) |
| L2 held-out pass | 57 / 61 (93.4426 %) | 57 / 61 (93.4426 %) | 0 |
| L1 dev clean | 1,745 / 1,751 | 1,745 / 1,751 | 0 |
| L1 held-out clean | 73 / 73 | 73 / 73 | 0 |

- **pass → fail:** exactly one part, `08f2eccbef48714a` (dev,
  `2_Cellules_Li-ion.CATPart`): its 1,736 welded triangles are the whole
  mesh; ablated it exports ok with an empty mesh (the export succeeds; the
  L2 non-empty gate fails it). Phase 3 measured the same single flip on
  `cd09ab6`.
- **fail → pass:** 0.

The L2 scalar barely depends on the weld — one dev part out of 1,381 — while
the geometry does (§4). This is the phase-3 reading, re-confirmed on the
current fleet HEAD after the 4-bit law and W28.

## 4. What the weld holds up: triangles, area, closed shells

Affected parts = every part whose baseline export carries
`quality.dup_pin_loops > 0` (the `curve-entry-loops-exported-dup-pin`
warning): **788 parts, 732 dev + 56 held-out** — the same 788/732/56 phase 3
counted on `cd09ab6`. Welded-in figures are per-part deltas
(baseline − dup-pin-off) from the two `measure_parts.py` JSONLs:

| Split | Parts | Welded-in triangles | Closed → open |
|---|---:|---:|---:|
| dev | 732 | 1,992,411 | 625 |
| held-out | 56 | 62,923 | 48 |
| total | 788 | 2,055,334 | 673 |

(closed → open counted over affected parts whose exports are ok in both
runs: 674 closed at baseline → 1 with the weld off. `baseline-ok →
ablated-error` flips: 0.)

Welded-in area (baseline area − ablated area), as a distribution — not a
corpus scalar, because the tail dominates:

| Statistic | mm² |
|---|---:|
| median per part | 1,525.4 |
| p10 / p90 | 28.3 / 109,413.6 |
| total over parts ≤ 10⁷ mm² (772 parts) | 63,575,690 (dev 59,785,164 + held-out 3,790,526) |
| tail: 16 parts with welded-in area > 10⁷ mm² | 2.99 × 10¹⁰ combined |

The 16 tail parts are the same absurd-scale class phase 4's F_int §2
documents: their baseline mesh areas are themselves 1.3 × 10⁹ – 1.2 × 10¹⁰ mm²
(misparsed coordinates the guard and the battery mostly refuse; the largest,
`3a04c0a7840b3dda`, carries a 1.2 × 10¹⁰ mm² baseline mesh on 3,796
triangles). Their welded-in deltas inherit the absurd scale, so the total is
published with the tail named and never as one corpus figure. On the two
oracle-validated pairs the weld's area is real, exact surface (Audi
9,990,435 mm², Ducati 125,832 mm², phase 4 §1.3).

## 5. What this closes of debt #1

- **Measured ablation (L2 and mm², with and without the law): done**, on
  current HEAD, through a reusable in-src toggle (no monkey-patch needed for
  future fitness runs).
- The remaining half of the debt — "un oráculo que la confirme o la acote" —
  is covered by phase 4 §1–2 (Audi/Ducati: every welded triangle an exact
  reference triangle; net missing 11,446 mm² and 1 mm² with the weld on,
  21.54 % / 6.56 % without). Nothing new is claimed here on that axis.
- Not addressed, out of this ticket's scope: the "90.4 % de loops no
  verificables / precisión 95.6 %" wording of the debt line is a property of
  the audit's phase-3-era loop census, not re-derived by this note; the
  registry row for dup-pin (788 parts / 10 repos) is unchanged by the
  ablation, which measured the law's worth, not its adopter count.

## 6. Facts, inference, unknowns

- **Facts** (traceable to the run artifacts): every number in §3 and §4; the
  run ids; the baseline's exact reproduction of the committed W28 row.
- **Inference**: "the toggle and the monkey-patch produce the same output"
  rests on the identical return dict plus the one-part smoke check; a
  corpus-wide identity check between the two methods was not run (phase 3's
  corpus numbers were produced by the monkey-patch and agree with this
  toggle run's deltas to the parts and closed-shell counts cited).
- **Unknown**: whether the one L2 flip generalizes beyond `08f2eccbef48714a`
  under future laws (it is a one-part cliff, not a rate); the real missing
  area on the 16 tail parts (their geometry is misparsed-scale and no oracle
  covers them).
