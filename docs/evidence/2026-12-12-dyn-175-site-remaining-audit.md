# dyn-175: remaining site figures, second audit pass (2026-12-12)

Scope: the figures dyn-160 left as `OUTSIDE_REQUESTED_EVIDENCE` / `NOT AUDITED`
(`docs/evidence/2026-12-12-dyn-160-site-exactstep-audit.md`), plus the parts of
`site/grind-data.js`, `site/evidence-data.js`, `site/gallery-data.js` and
`site/exact-step.html` that neither dyn-146 nor dyn-160 recomputed. Read-only:
nothing under `site/` was edited. Held-out v2 was **not** opened; Baseline B on
`site/index.html:128-130` is recorded as `SKIPPED_HELD_OUT_V2`.

Every figure is either recomputed from a committed machine-readable artifact
(fitness reports and history, evidence CSVs, the manifest, the committed S42
assets) or located verbatim in a committed evidence note with its `file:line`.
No site percentage was copied from another site percentage.

Data committed with this note:

* [`dyn-175-checks.csv`](data/dyn-175-checks.csv): one row per check
  (`check_id, area, site_file_line, claim, site_value, recomputed_or_source_value, source, status, note`).
* Builder: [`audit_site_remaining.py`](../../scripts/audit_site_remaining.py).
  Deterministic (two runs are byte-identical); exits `1` while any check is
  `FAIL`, which is the expected exit code for this audit.

## Result

189 checks: **130 PASS** (independent recount), **38 PASS_DOC** (found verbatim
in a committed note), **15 FAIL**, **4 UNSUBSTANTIATED**, **1 NOT_DERIVABLE**,
**1 SKIPPED_HELD_OUT_V2**. The 15 failing checks are **six Hallazgos** (below).

| Area | Checks | PASS | PASS_DOC | FAIL | other |
|---|---:|---:|---:|---:|---|
| `site/index.html` (quality, versions, declined/dup-pin, external refs, held-out scope, assemblies, S42, viewer, Phase 7) | 94 | 64 | 15 | 13 | 1 UNSUBSTANTIATED, 1 SKIPPED_HELD_OUT_V2 |
| `site/grind.html` + `site/grind-data.js` (cards, census, non-run timeline entries, headline) | 61 | 32 | 23 | 2 | 3 UNSUBSTANTIATED, 1 NOT_DERIVABLE |
| `site/evidence-data.js` (12 tables + note figures) | 23 | 23 | 0 | 0 | |
| `site/gallery-data.js`, `site/gallery.html` | 6 | 6 | 0 | 0 | internal consistency only |
| `site/exact-step.html` (PR numbers, Wave 5 arithmetic) | 5 | 5 | 0 | 0 | |

## Hallazgos (site figure vs recount, both values, `file:line`)

**H1. The by-version table is the 2026-12-11 snapshot, not the current run**
(`site/index.html:114-120`, 10 checks `IDX-V-*`). The table names no run. Its
cells reproduce accepted run `20261211T083831Z-5ec009` exactly (0 mismatches over
35 cells) but not `20261212T020324Z-9a461f`, the run named 17 lines earlier
(`site/index.html:102`) and behind the 92.69% headline. The Pass column sums to
**1,266**; the headline numerator is **1,280**.

| cell | site | recount @ 9a461f |
|---|---:|---:|
| R19-R21 pass (`:116`) | 930 (98.1%) | 932 (98.3%) |
| R19-R21 clean | 236 | 238 |
| R19-R21 no mesh | 18 | 16 |
| no marker pass (`:118`) | 176 (73.3%) | 188 (78.3%) |
| no marker clean | 139 | 151 |
| no marker no mesh | 64 | 52 |

All other cells (parts, declined-only, dup-pin-only, declined+dup-pin, R15-R18,
R23-R24, R25+) agree. `README.md:147-154` already carries the current table.
Source: `fitness/reports/20261212T020324Z-9a461f.json`, dev L2 population (1,381),
bucketed by `detected_version`, quality from `files[].l2.quality`.

**H2. The no-marker pass rate on the "When NOT to use this" list is a third
value** (`site/index.html:136`, `IDX-NOMARKER-rate`): "pass 68.3%". 68.3% =
164/240, the 2026-11-29 run `6b280b`. The table row on the same page prints
73.3% (`:118`, run `5ec009`); the current run gives 188/240 = **78.3%**.

**H3. 84 vs 85 passing parts that declined geometry** (`site/index.html:135`
vs `:111`, `IDX-WHEN-declined`). Recount from `quality.declined_total > 0` over
the 1,280 passes: **85** (25 declined-only + 60 declined+dup-pin), which is what
`:111` prints. `:135` prints 84. `README.md:122` also says 84 and `README.md:113`
says 85. The companion "53 with measurable declined area" is verified: 53 Dev
rows of `data/phase4-f-int.csv` have a `*_mm2` column > 0 (57 rows have declined
units), and all of them are still among the 85.

**H4. "3 days of the #34 grind"** (`site/index.html:43`, `IDX-GRIND-3days`). The
chart plots every accepted row: `fitness/history.jsonl` spans 2026-11-07 to
2026-12-12 (14 distinct run dates, 35 elapsed days). "3 days" only fits the
2026-11-10 to 2026-11-13 Phase 4 window, and `site/grind.html:19-22` calls that
window "four days". `site/fitness.js` is `null`, so the chart currently renders
its placeholder; the heading is still wrong whichever way it is read.

**H5. "The 93 fail-closed stores, partitioned" prints a 386-store table**
(`site/grind.html:102`, `GRD-FC-heading`). The five rows of
`classes.fail_closed_stores` (`site/grind-data.js:1`) sum to **386**: 128 + 125 +
16 = 269 fail-closed plus 84 + 33 = 117 exported-but-failing, exactly the card's
own source line. 93 is the stage-6/7 population
(`data/mixedwrite-reps-claims.csv`, scope "93 fail-closed stores"), a different
census.

**H6. Stage 3b "big form 0/654 -> 464/650"** (`site/grind-data.js:1`, timeline
2026-11-11, `GRD-TL3b-big-form`). No committed note contains 464/650.
`docs/evidence/2026-11-10-node-streams.md:358` gives **465/661** decoding
end-to-end (0/654 before) and `:490` gives **464/654** through the export seam.

## Not substantiated / not derivable

* `site/index.html:38`, Phase 6 tile "**100%**" (`IDX-ASM-100`): no committed
  numerator/denominator. The P4 bar quotes "100% agreement ... on the framed
  population (253)" (`2026-11-14-p4-assembly-bar.md:24-27`) and the acceptance
  suite is four synthetic fixtures. "P4 bar met on the 2026-11-16 set" is
  supported; the bare 100% is not a measured corpus rate.
* `site/grind-data.js:1` timeline, no committed note states: "259 nodes, 127
  files, 100% decode" (2026-11-22), "not-manifold 275 -> 40" (same date), "the
  raw-array law cracks 35" (2026-11-11). Verbatim needle search over
  `docs/evidence/*.md`; the figures may be worded differently, but none was found.
* Submarino figures (448 -> 683; 58.92% -> 92.87% on `site/grind.html:19`):
  external 757-part snapshot, corpus not committed (`GRD-HEAD-marathon-sub`).
  The site labels the card as an external snapshot. Note that
  `2026-11-25-unsynthesized-findings.md:79` records 703/757 (92.87%) and 742/757
  (98.02%) as two different snapshots with no dated reconciliation; both appear
  on the page.

## What passed (highlights)

* L2 quality table (`site/index.html:105-109`): 515 / 25 / 680 / 60 / 101 and
  their shares recount exactly from `9a461f`; the table now names the current run
  (dyn-160's `STALE_RUN_LABEL` was fixed by `c7465ae`). 740 dup-pin passes verified.
* R25-R32 = 5 parts / 6 files in Dev, 0 held-out; no R33-R35 file in any split;
  R18 14/29 = 48.3%; no-marker denominator 240; held-out is one repository
  (`Guilherme115/Motor-V6`, R20 8 + R21 53 parts).
* External references: 0.02% / 0.00% / 21.54% / 6.56% and "within 1 mm" found in
  `2026-11-29-phase3-dup-pin-ablation.md:86-89` and `audit-honesty.md:104`;
  "28.2% of the triangles" recounts as 28.22% from
  `data/phase3-dup-pin-ablation-l2.csv` (731 Dev parts passing in both runs,
  7,053,667 -> 5,062,992).
* Assemblies: identities 3 -> 0, 20 rows (all MB81), 17 siblings, 2026-11-29 in
  `2026-11-22-w9-step-assemblies.md:231-253`. S42: 756 instances, 756 distinct
  meshes, 757-file inventory with 1 excluded, the four committed `.meshpack`
  hashes match the manifest, 55,466,004 / 19,676,841 bytes. Crease angle is
  `CREASE_ANGLE_DEG = 28` (`site/viewer/viewer.js:113`). Phase 7 baseline 0/1,442
  at `2026-11-18-phase7-close.md:88`.
* `site/grind.html:19-22`: 90.44% (1,249/1,381); W28 +2 / 0 losses; "31 Dev gains,
  4 held-out gains, no losses" recounts from the per-part join of `6b280b` and
  `9a461f`. This shows the dyn-146 headline and `82.40%` -> `82.33%` findings are
  fixed on this tree.
* Marathon and W26 cards, the 2026-11-10 census card (76 / 1,024 / 313 / 29,
  66 closed + 10 open), the 80 fail->pass / 0 pass->fail join, 31,887 new
  triangles, and all 24 distinct timeline commit hashes resolve.
* `site/evidence-data.js`: all 12 tables are cell-for-cell identical to their CSVs;
  note figures (189 rows, 80 pass / 109 empty-mesh / 0 errors, 322 population rows,
  0 pinnable, 310 non-composite, +12, 128/131) recount from those CSVs.
* `site/exact-step.html:38-41`: PRs #185, #187, #188, #189 are merged on `main`
  with the cited dyn tickets.

## Notes and limits

* The `154 carry pre-R15 V5R8-R14 tokens` figure (`site/index.html:118,136`) is
  the 2026-11-29 byte scan (`2026-11-29-phase4-fidelity-and-laws.md:207`). The
  current detector labels 156 parts V5R8-R14, so the two are different methods
  and are not compared as pass/fail.
* `PASS_DOC` rows prove the figure exists in a committed note, not that the note
  is itself right; where a note could be recomputed from a CSV it was.
* Gallery meshes and the inspect sample are checked for internal consistency
  (declared counts and bounding box vs the embedded arrays; the facet-soup mesh vs
  its committed OBJ). They were not regenerated from the fixture generator.
* Corpus binaries, STEP files and runtime JSONL were not read or committed.

## Reproduce

    python3 scripts/audit_site_remaining.py        # exit 1 = the six Hallazgos stand
