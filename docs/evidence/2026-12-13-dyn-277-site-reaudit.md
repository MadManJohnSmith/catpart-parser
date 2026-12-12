# dyn-277: independent re-audit of site/README figures (2026-12-13)

Scope: every figure checked here is extracted from the current
`site/index.html`, `site/grind.html`, `site/grind-data.js`,
`site/exact-step.html`, `README.md` or `README.es.md` at
`main @ ed2d23f4dc08a2a074a3ce373d2aca3ef1fd295a` and recomputed from
committed artifacts only (last accepted fitness row and its report,
older accepted reports, and committed evidence CSVs). Read-only: nothing
under `site/`, `README.md` or `README.es.md` was edited. Held-out v2 was
**not** opened; Baseline B claims are `ND`.

Band definitions are those of dyn-175 (`bucket` in
`scripts/audit_site_remaining.py`): `V5R<n>SP` -> R19-R21 / R15-R18 /
R23-R24 / R25+, no match -> no-marker band. The six dyn-192 Hallazgos are
re-derived below; dyn-192 fixed the site only, so the README surfaces it
left out of scope are audited here for the first time as claims.

Data committed with this note:

* [`dyn-277-checks.csv`](data/dyn-277-checks.csv): one row per check
  (`check_id, area, location, claim, published_value, recomputed_value,
  source, verdict, note`), verdicts `PASS` / `FAIL` / `ND`.
* Builder: [`audit_dyn277_site_readme_20261213.py`](../../scripts/audit_dyn277_site_readme_20261213.py).
  Deterministic (two runs byte-identical); exit `1` while any check is
  `FAIL`, which is the expected exit code for this audit.

## Result

264 checks: **252 PASS**, **6 FAIL**, **6 ND**.

| Surface | Checks | PASS | FAIL | ND |
|---|---:|---:|---:|---:|
| `site/index.html` | 80 | 78 | 0 | 2 |
| `site/grind.html` + `site/grind-data.js` | 24 | 22 | 0 | 2 |
| `site/exact-step.html` | 2 | 2 | 0 | 0 |
| `README.md` | 90 | 87 | 2 | 1 |
| `README.es.md` | 68 | 63 | 4 | 1 |

The site itself carries **zero FAILs**: the six dyn-192 corrections
reproduce exactly (see below). All six failures are stale prose in the
two READMEs — the same `84` / `732` pair dyn-175 already flagged in
`README.md` and dyn-192 explicitly left out of scope, plus its Spanish
mirror and one extra Spanish `84`.

## Hallazgos (README prose vs recount)

Recomputed over the Dev L2 population (1,381 files with `l2`) of
accepted run `20261212T020324Z-9a461f`: passing parts with
`quality.declined_total > 0` = **85** (25 declined-only + 60
declined+dup-pin); passing parts with `dup_pin_loops > 0` = **740**
(680 + 60); no-marker band = 188/240 = **78.3%**.

| # | Where | Published | Recomputed | Source |
|---|---|---:|---:|---|
| 1 | `README.md:233-234` (When NOT to use this) | 84 declined, 732 dup-pin | **85 declined, 740 dup-pin** | `fitness/reports/20261212T020324Z-9a461f.json` quality blocks |
| 2 | `README.es.md:126` (external-refs paragraph) | 84 declined | **85** | same; the English twin at `README.md:122` already says 85 |
| 3 | `README.es.md:245-246` (When NOT to use this) | 84 declined, 732 dup-pin | **85 declined, 740 dup-pin** | same |
| 4 | `README.es.md:280-281` (when-not version bullet) | no-marker pass 68.3% | **78.3%** (188/240) | same, dyn-175 bands; the ES by-version table at `README.es.md:159` already prints 78.3% |

`732` is the 2026-11-29 dup-pin ablation population
(`docs/evidence/data/phase3-dup-pin-ablation-l2.csv`, baseline-pass
rows), not the current run's overlapping count the cited lines
(`README.md:97-98` / `README.es.md:100-101`) print as 680-only / 740
overlapping. `68.3%` is the 2026-11-29 run value (164/240) dyn-192
removed from the site. No other README prose occurrence of these three
figures fails: the overlapping-counts sentences (`README.md:102-103`,
`README.es.md:106-107`) and the English no-marker bullet
(`README.md:266`) all PASS.

## dyn-192 fixes, re-derived (all PASS)

| dyn-175 Hallazgo | Recomputed here | Surfaces checked |
|---|---|---|
| H1 by-version table was the 2026-12-11 run | R19-R21 932 (98.3%) / 238 / 3 / 631 / 60 / 16; no-marker 188 (78.3%) / 151 / 22 / 15 / 0 / 52; Pass sum 1,280 | `site/index.html:117-121`, `README.md:149-154`, `README.es.md:157-162` — every cell of all three tables |
| H2 no-marker list rate 68.3% | 78.3% (188/240) | `site/index.html:137`, `README.md:266` (ES prose fails, above) |
| H3 84 vs 85 declined | 85 everywhere on the site | `site/index.html:111,136` (README prose fails, above) |
| H4 "3 days" vs "four days" | heading states 2026-11-10 to 2026-12-12 (first/last accepted L2 rows); Phase 4 close 2026-11-13 is three elapsed days after the 2026-11-10 baseline at 74.80% | `site/index.html:43`, `site/grind.html:21-22` |
| H5 "93 fail-closed stores" over a 386 table | heading 386 = 269 fail-closed + 117 exported-but-failing | `site/grind.html:102`, `site/grind-data.js` rows |
| H6 stage 3b "464/650" | timeline now "big form 0/654 -> 465/661", verbatim at `docs/evidence/2026-11-10-node-streams.md:358` | `site/grind-data.js` stage-3b entry |

## What else passed (highlights)

* Headlines vs the last accepted row: L1 99.66% (1,745/1,751; held-out
  73/73), L2 Dev 92.69% (1,280/1,381), L2 held-out 61/61 — on the index
  tiles and both READMEs; corpus count 1,824 rows in
  `manifests/corpus-manifest.csv`; held-out v1 is one repository
  (`Guilherme115/Motor-V6`).
* L2 quality table (515 / 25 / 680 / 60 / 101 and shares) cell-for-cell
  on all three surfaces; fail breakdown 72 empty-mesh + 19
  missing-geometry-store + 10 empty-geometry-store.
* Baseline A (`20261129T192008Z-6b280b`: Dev 1,249/1,381 = 90.44%,
  held-out 57/61 = 93.44%) never mixed with the latest run; per-part
  joins reproduce grind's 31 Dev gains / 4 held-out gains / 0 losses,
  W28 +2 (13 changed, verbatim in the W28 note) and W26 +80, hence the
  READMEs' "82 W26/W28 parts".
* Exact STEP 530/1,381 (38.38%) and wave-5 502 (36.35%) from
  `dyn-125-dev-summary.csv` on index, both READMEs and
  `site/exact-step.html`; dyn81 92/92 + 2 controls, 984 faces / 94 rows
  from its summary CSV; TR-1700 wave-6 verdict 0/9 and half-cylinder
  14,098/442,668 (3.18%) from `issue83-wave6-summary.csv`; L3 split
  14 decoded / 3 negative / 6 open from `br6-l3-claims.csv`.
* F_int measurable count 53 from `phase4-f-int.csv` (denominator 1,352
  verbatim in the Phase 4 note); dup-pin ablation 28.2% of triangles,
  625 closed shells and the one-part L2 delta from
  `phase3-dup-pin-ablation-l2.csv`; curve-entry rates 95.6% checked /
  90.4% untestable from `curve-entries-analysis-summary.csv`; honest
  ceiling 1,333/1,381 = 96.52% (48 documented negatives verbatim in the
  dyn-129 census note); S42 756 instances in the committed assembly
  asset; parity 3,266/3,266 and 1,442/1,442 verbatim in the t4 parity
  recheck note.
* Timeline strings dyn-175 could not substantiate are now located in
  their primary marathon notes (`259 nodes…` at
  `docs/evidence/marathon/2026-11-22-round-v3-close.md:26`,
  `275 -> 40` at `docs/evidence/marathon/w1b-progress.md:77`), as
  dyn-201 found; audit notes quoting the site are never used as sources.

## ND (not derivable in this audit)

* Baseline B (held-out v2) rows and bands on index and both READMEs —
  deliberately not opened (3 ND rows).
* Phase 6 tile "100%" (`site/index.html:38`): the P4 bar is documented
  prose; no committed numerator/denominator.
* Marathon Submarino "58.92%" baseline (`site/grind.html:21`): external
  757-part snapshot, corpus not committed (the 742/757 = 98.02%
  arithmetic itself PASSes).
* Timeline "raw-array law cracks 35": verbatim only in
  `docs/agents/handoff-2026-11-11.md:1015`, not in a committed evidence
  note, so it stays ND under dyn-175's definition.

## Notes and limits

* `PASS` includes verbatim-in-committed-note rows (external-reference
  areas, the 154 byte-scan count, parity, the 48 documented negatives);
  the CSV `note` column says so per row. The 154 figure is the
  2026-11-29 byte scan, a different method from the current detector,
  and is not recomputed as pass/fail (dyn-175's treatment, kept).
* Held-out v1 scalars are quoted from the accepted history/report rows
  (as dyn-175/dyn-192 did); no held-out *v2* artifact was opened, and
  no corpus binary, STEP file or runtime JSONL was read.
* This audit edits nothing under `site/` or the READMEs; fixing the six
  README FAILs above is a separate ticket.

## Gates (where each ran)

* Local (light, this worktree): `ruff check` on the new script — clean;
  the audit script run twice — byte-identical CSV (sha256
  `5405f89e…`), exit 1 with exactly the six README FAILs above.
* Not run: `scripts/check.sh` (the GCP VM gate). This ticket forbids
  opening held-out v2, and the suite's `test_baseline_b_*` reads the
  held-out v2 history, so the full suite was deliberately not executed
  for this CSV-only audit; no `src/` code changed.

## Reproduce

    python3 scripts/audit_dyn277_site_readme_20261213.py        # exit 1 = the six README Hallazgos stand
