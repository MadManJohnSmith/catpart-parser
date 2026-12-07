# Evidence: spaced names — the character classes the identifier framing law cannot see (dyn-42, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE. The identifier name law is characterised against a
widened charset over the whole dev corpus; the widened law (F-03) is
implemented fail-closed in the Python decoder and its Rust twin, with every
previously decoded name bit-identical (only additions). The two precision
targets hold: the 2,269 committed value sites still decode with zero
mismatches, and the seeded 60-part precision sample admits no false
positive.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv`
(1,751 rows: 1,381 parts and 370 products). The held-out split is filtered
out before any path is built and is never opened.
**Method**: `scripts/triage/diag_spaced_names.py`, read-only, stdlib, one
corpus file at a time, in chunks of 40 files under a 4 GB address-space
limit (`ulimit -Sv 4000000`), manifest order, seeded samples and controls,
no wall-clock input. The "before" decoder is the committed one at the base
revision (`--baseline-ref fca26e0`), loaded from git, never a hand copy.
**Data**: `docs/evidence/data/spaced-names-classes.csv`,
`spaced-names-before-after.csv`, `spaced-names-regression.csv`. Every number
below is a row there, a sum of rows, or arithmetic on rows.

Labels: **confirmed** = a hard count or a measured law well above its
control at the ticket bar; **candidate** = measured lift below the bar;
**inference** = interpretation of measured bytes; **negative** = measured
absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Dev files scanned (parts / products) | 1,751 (1,381 / 370) |
| Files with at least one widened name | 1,416 |
| Framed names, identifier law -> widened law | **586,648 -> 592,786** |
| … widened names admitted | **6,138** |
| … parts / products framed | 539,329 -> 542,401 / 47,319 -> 50,385 |
| Feature items before -> after | 7,814 -> 7,814 |
| Parameter items before -> after | **2,705 -> 2,705** |
| Constraint items before -> after (describe rule) | **664 -> 1,572** |
| … products carrying a constraint | 88 -> 110 |
| Committed value sites (corpus-gated test) | 2,269 expected, 2,269 decoded, **0 mismatches** |
| Regression sample: baseline items kept unchanged | **32,108 / 32,108** |
| … removed / changed | **0 / 0** |
| … added items | 149 |
| Seeded 60-part precision sample: admitted names | 136 (61 distinct) |
| … admitted with a name-table context | 136 (next 112, prev 24, fe 0) |
| … periodic-review flags | 0 |
| Uniform-window control (7,172,096 random bytes) | identifier law **422**, widened law **0** |

One sentence: **the widened law admits names the identifier charset cannot
express (space, parentheses, UTF-8) only inside measured name-table
contexts, adds 6,138 framed names and 908 describe-visible constraints while
leaving every previously decoded item and every committed value site
unchanged, and it fires on none of the uniform random bytes where the
identifier law fires 422 times.**

---

## 2. What the identifier law accepts

F-01 (dyn-14, `docs/format/parametric-records.md` §2) is: a name is a
maximal run of `[A-Za-z0-9_.-]` whose immediately preceding byte is
`len(run) + 1`, the length being 4..40. Enumerating that class:

- **accepted**: ASCII letters, digits (also as the first character of a
  run), `_`, `.` and `-`;
- **not accepted**: space, `(`, `)`, every byte >= 0x80 (UTF-8), and every
  other punctuation byte.

The length ceiling (40 total, so 39 name bytes) and the 64-byte regex chunk
are part of the law: a longer name is matched in chunks and never frames.

## 3. Rejected candidates by character class

A candidate is a length-anchored run (`L = strlen + 1`, 4..40) carrying at
least one byte outside the identifier charset. Every candidate is put in
exactly one bucket, in this order: `overlap` (an identifier frame already
covers it), `not_name` (not printable UTF-8, or unbalanced parentheses, or a
leading/trailing space), `short_core` (fewer than four identifier bytes),
`continuation` (the identifier run continues after it), and then the
name-table context (`chain_next` / `chain_prev` / `chain_fe`) or
`no_context`. The class is the set of new byte families the run uses.

| class | items | admitted | next | prev | fe | no context | overlap | continuation | not name | short core |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| space | 44,368 | 4,779 | 4,056 | 684 | 39 | 6,434 | 89 | 1,097 | 30,212 | 1,757 |
| paren | 10,716 | 536 | 529 | 7 | 0 | 611 | 2 | 17 | 9,517 | 33 |
| non-ascii | 9,622,669 | 609 | 520 | 72 | 17 | 2,670 | 0 | 1,307 | 9,504,581 | 113,502 |
| space+paren | 598 | 98 | 98 | 0 | 0 | 70 | 0 | 6 | 424 | 0 |
| space+non-ascii | 204,809 | 88 | 60 | 28 | 0 | 39 | 0 | 22 | 204,080 | 580 |
| paren+non-ascii | 438,220 | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 438,212 | 3 |
| space+paren+non-ascii | 11,558 | 28 | 26 | 2 | 0 | 0 | 0 | 0 | 11,530 | 0 |

Reading the table:

- The **non-ascii** class has the largest candidate population and the
  smallest admission rate: 9,504,581 of 9,622,669 candidates are not names
  (mostly invalid UTF-8 or non-printable bytes). The UTF-8/printability
  guard is what makes the widened law precise, not the chain context.
- The **space** class is the opposite: 4,779 of 44,368 candidates are
  admitted, and the example is `Shape 1` (1,300 occurrences). Names with a
  space are the common case the identifier law loses.
- **paren** candidates are mostly binary patterns; after the balance rule
  the admitted ones are dominated by the generator names
  `Face_generated(Cavity1)` (19), `Face_generated(CavityCnctPt1)` (16),
  `Face_generated(ShellCnctPt1)` (10), `Point.1_generated(bcp)` (9).
- The **space+paren+non-ascii** class is small and clean
  (`TUBE (1)(Symétrie miroir)`).
- `overlap` is near zero everywhere: the widened pass almost never meets an
  identifier frame, which is the empirical face of the union law.

## 4. The widened law (F-03, candidate)

A widened name is a maximal run (regex chunk cap 64) over the identifier
charset plus `space`, `(`, `)` and the bytes >= 0x80, satisfying all of:

1. the same length-byte law: the preceding byte is `len(run) + 1` and the
   total is 4..40;
2. it contains at least one byte outside the identifier charset (otherwise
   the identifier law already covers it);
3. it is valid UTF-8, printable, with no leading or trailing space; ASCII
   characters may be graphic, non-ASCII ones must be alphanumeric;
   parentheses must balance;
4. it keeps at least four identifier bytes (a binary float payload is not a
   name);
5. it does not overlap an identifier frame, and the identifier run does not
   continue after it;
6. it has a measured name-table context: the next item starts right after
   it, or the previous item ends right before its length byte, or it is
   `fe`-marked (F-02).

The law is a **union**: the identifier pass is unchanged, and the widened
pass only appends frames. The admitted name's text is the UTF-8 decode; the
identifier items keep the historical ASCII-with-replacement decode, so
every old item is bit-identical (name, kind, tag, value, offset,
confidence).

The Rust twin (`port/src/parametric/spec_tree.rs`) implements the same
predicates and the same merge; the parity fixtures
(`port/tests/fixtures/spec_tree_parity.json`, generated by
`scripts/triage/gen_spec_tree_parity_fixtures.py`) carry synthetic
fixtures for each admitted class and each refusal (no corpus bytes).

## 5. Before/after on the dev corpus

Per file in `spaced-names-before-after.csv`; the totals:

| Counter | Before | After |
| :--- | ---: | ---: |
| framed names | 586,648 | 592,786 |
| … parts | 539,329 | 542,401 |
| … products | 47,319 | 50,385 |
| feature items | 7,814 | 7,814 |
| parameter items | 2,705 | 2,705 |
| constraint items | 664 | 1,572 |
| unknown items | 576,129 | 582,267 |

The 539,329 part names reproduce the dyn-14 corpus count exactly
(`feature_name_framing` in the dictionary), which is an independent check
that the baseline decoder is the committed one.

**Constraints**: the describe rule is `DOT_SHAPE` and
`is_constraint_name`, products only (`src/catpart/describe/describe.py`).
The widened law admits 908 more constraint items on 77 products
(664 -> 1,572; 88 -> 110 products with at least one). Examples:
`Coïncidence.N`, `Contact surfacique.N`, `Surface contact.N`,
`Décalage.N`, `Parallélisme.N`, `Perpendicularité.N`, `Révolution.N`.
The dyn-33 pool census measured 565 constraint occurrences with a space
(`constraint-targets-per-constraint.csv`); the two counts differ because
they count different populations (pool occurrences vs framed items), not
because either is wrong.

**Parameters**: the parameter item count does not move (2,705 -> 2,705).
The widened names are name-table entries and dictionary attributes, not
`fe`-marked value names, so they do not carry an `e6` value slot. The
committed value-site acceptance is unchanged: 2,269 expected sites, 2,269
decoded, 0 mismatches (`tests/test_spec_tree.py`, corpus-gated).

## 6. Regression: the identifier frames are bit-identical

`spaced-names-regression.csv`: the seeded sample is 80 dev parts
(`random.Random(20261207)` over the manifest-order part rows). For each
part, the baseline decoder's items are compared with the widened output
item by item:

- **32,108 / 32,108** baseline items identical (name, kind, tag, value,
  offset, confidence);
- **0 removed**, **0 changed**;
- 149 added items (70 of the 80 parts have additions);
- all 80 rows are `identical-additions`.

The sampled counts also match the before/after rows of the same parts
(`old_items = framed_before`, `new_items = framed_after`), which the CSV
checker enforces.

## 7. Controls

**Uniform random windows** (`lcg-window` rows): one seeded 4 KiB window per
dev file (7,172,096 bytes in total, deterministic LCG). The identifier law
frames 422 items on them, the widened law **0**. On random bytes the added
guards (UTF-8, four identifier bytes, name-table context) are stricter than
the identifier law itself.

**Seeded 60-part precision sample** (`sample` rows,
`random.Random(20261208)` over the manifest-order part rows): 136 admitted
names, 61 distinct, every one with a name-table context (112 next, 24 prev,
0 fe). The periodic review flag (a short substring repeated four or more
times, a review queue, not a verdict) fires 0 times. The 61 distinct texts
were reviewed by hand through their context: all are names or name-like
strings (`Shape 1`, `Beam_315 SuperTrace`, `Bearing 4x10x4`,
`Cuerpo base`, `Face_generated(CavityCnctPt1)`, `Nouveau matériau`,
`V5R16SP4HF0 built on 03-02-2006.20.00`, ...) -- no false positive.

## 8. What stays invisible (negatives)

- **Pure non-ASCII names without an ASCII core** (e.g. CJK-only attribute
  names) are not admitted: the `short_core` bucket of the non-ascii class
  (113,502) holds them; four identifier bytes is the measured bar that keeps
  float payload out.
- **Names longer than the 40-byte ceiling** stay invisible (the F-01 bound
  is unchanged).
- **Other punctuation** stays outside the widened charset by construction:
  only space, parentheses and UTF-8 bytes were added.
- **Unbalanced bracketed strings** are refused (`not_name`).
- The widened law is a **candidate** extension: it is measured and
  precision-controlled, but it does not claim that every admitted text is a
  semantic name. A few binary-derived texts remain in the non-ascii class
  (`5sѿfo`, `Zj8ٶj8`, ...); the 60-part sample hit none of them.

## 9. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| SN-01 | identifier law charset | `[A-Za-z0-9_.-]`, `L = strlen + 1`, 4..40 | confirmed |
| SN-02 | widened names admitted on the dev corpus | 6,138 | confirmed (hard count) |
| SN-03 | space-class names admitted | 4,779 (example `Shape 1`) | confirmed (hard count) |
| SN-04 | non-ascii names admitted | 609 (`Coïncidence.N`, `Décalage.N`, `Pièce1`, ...) | confirmed (hard count) |
| SN-05 | paren names admitted (balanced) | 536 (`Face_generated(...)`, `Axis_generated(...)`) | confirmed (hard count) |
| SN-06 | describe-visible constraints | 664 -> 1,572 | confirmed (hard count) |
| SN-07 | parameter items | 2,705 -> 2,705 | confirmed (hard count) |
| SN-08 | committed value sites | 2,269 / 2,269, 0 mismatches | confirmed |
| SN-09 | identifier frames unchanged | 32,108 / 32,108, 0 removed, 0 changed | confirmed (hard invariant) |
| SN-10 | widened frames on uniform random bytes | 0 vs 422 identifier frames on 7,172,096 bytes | confirmed |
| SN-11 | 60-part precision sample | 136 admitted, 61 distinct, 0 flagged, no reviewed false positive | candidate |
| SN-12 | pure non-ASCII / long names stay invisible | short_core 113,502; ceiling 40 | negative |

## 10. Reproduction

```bash
export CATPART_CORPUS=/home/alan/dev/catpart-corpus
# the baseline decoder (the base revision) is loaded from git, never copied
for offset in $(seq 0 40 1740); do
  ( ulimit -Sv 4000000
    .venv/bin/python -I scripts/triage/diag_spaced_names.py \
      --scratch /tmp/spaced-names --offset "$offset" --limit 40 \
      --baseline-ref fca26e0 )
done
.venv/bin/python -I scripts/triage/diag_spaced_names.py \
  --scratch /tmp/spaced-names --assemble

# the CSV invariants (CI-safe, corpus-free)
.venv/bin/python scripts/triage/check_spaced_names_csvs.py

# the corpus-gated value-site acceptance
.venv/bin/python -m pytest -q tests/test_spec_tree.py -k corpus

# the Python/Rust parity over the synthetic fixtures
cd port && cargo test --locked --test spec_tree_parity
```

Deterministic: manifest order, seeded samples and control, no wall-clock or
PID input.

## 11. Files

- `scripts/triage/diag_spaced_names.py` — the probe (chunk scan + assembly).
- `scripts/triage/check_spaced_names_csvs.py` — the CSV checker.
- `tests/test_spaced_names_csvs.py` — corpus-free checker tests.
- `docs/evidence/data/spaced-names-classes.csv` — the class x metric table,
  the uniform control and the 60-part precision sample.
- `docs/evidence/data/spaced-names-before-after.csv` — one row per dev file.
- `docs/evidence/data/spaced-names-regression.csv` — the seeded 80-part
  regression sample.
- `port/tests/fixtures/spec_tree_parity.json` — the synthetic parity
  fixtures of the widened law (Python and Rust).
