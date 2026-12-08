# Evidence: assembly identity resolution (dyn-56, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE (measured, with documented negatives).  An opt-in
`identity` tier is added after the dyn-46 normalisation ladder.  On the dev
corpus it resolves **182** of the 5,486 absent missing-file references,
leaves **18** ambiguous and **5,155** still absent.  The default
(`normalised`) and `exact` modes are unchanged.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv` (370
products).  The held-out split is filtered out before any path is built and
is never opened.
**Method**: `catpart.assembly.resolve.Resolver` with an opt-in lazy identity
index, wired through `catpart.assembly.graph._FileIndex`
(`resolution="identity"`); `scripts/triage/eval_assembly_identity_resolution.py`
(one product at a time, manifest order, no randomness, 8 GB memory scope).
**Data**: `docs/evidence/data/assembly-identity-resolution-summary.csv`,
`assembly-identity-resolution-samples.csv`.  Every number below is a row
there, a sum of rows, or arithmetic on rows.

Labels: **confirmed** = a hard count or an invariant; **candidate** = a
measured pattern below a law; **inference** = interpretation of measured
bytes; **negative** = measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Missing-file records reproduced (`resolution="exact"`) | **5,653** |
| … resolved by the dyn-46 ladder | **162** |
| … ambiguous at the ladder | **5** |
| … absent after the ladder | **5,486** |
| … of which path-shaped (never identity-matched) | **131** |
| … of which basename references offered to identity | **5,355** |
| Identity-resolved (unique candidate) | **182** (3.399% of 5,355) |
| Identity-ambiguous (several candidates) | **18** (0.336%) |
| Still absent after identity | **5,155** (96.265%) |
| Identity-resolved by root product name / root PartNumber | **180 / 2** |
| Identity-resolved by the identity-block document name | **0** |
| Sibling documents probed once (bounded prefix read) | **1,716** |

One sentence: **the identity tier recovers 182 of the 5,355 absent basename
references (3.4%) from a unique root product name or root PartNumber, stops
18 as ambiguous, leaves 5,155 absent, and the identity-block document name
recovers none of them.**

---

## 2. What the tier matches

`identity_sources` reads a bounded prefix (`IDENTITY_SCAN_BYTES` = 262,144
bytes) of each sibling `.CATPart`/`.CATProduct` and attests three names:

- **identity-block** -- the save-time document name carried by the CATIA
  identity property block (`catpart.identity.parse_document_name`);
- **root-product** -- the framed name right after the single `ASMPRODUCT`
  record of the specification tree;
- **root-part-number** -- the value right after the single `_PartNumber`
  record (through `_Definition` when the writer emits it between name and
  value).

A source contributes only when it is uniquely present: two `ASMPRODUCT` or
two `_PartNumber` records mean the root is not identified and the source
claims nothing.  Matching is exact (case-folded, extension-less) and only the
first stage with a candidate decides:

- one document claims the name -> resolved (`rule=identity`);
- several documents claim it -> `ambiguous` (never a coin flip);
- no document claims it -> absent, with the dyn-46 detail.

The index is lazy: it is built at most once, only when a non-path reference
has exhausted the ladder.  A reference containing a path separator is matched
as a relative path only and is **never** offered to identity.

Readings:

- **Resolved (confirmed)**: 182 references find exactly one document.  180
  come from a root product name and 2 from a root PartNumber; the samples
  CSV names every pair (e.g. `Part001 -> HandUp.Final.CATPart`,
  `RSP-320 -> RSP320/PowerSupply_RSP320.CATProduct`).
- **Ambiguous (confirmed)**: 18 references have several documents with the
  same root name (generic names such as `Part1`, `RunCam`, `ElectricalData`).
  They stay explicitly ambiguous.
- **Identity block (negative)**: 0 of the 182 come from the identity-block
  document name.  The block is present only on pre-R20 files and its name is
  normally the current file name, which the stem ladder already matches; no
  absent reference is uniquely claimed by it.
- **Remaining absent (confirmed)**: 5,155 basename references are claimed by
  no probed document.  They are internal part numbers with no matching root
  record, non-file names, or names of files outside the search root.
- **Path difference (inference)**: dyn-46's missing-file CSV has 5,359
  absent `none` and 127 absent `path`.  This run reports 5,355 and 131: the
  four-reference difference is the references containing a backslash, which
  the resolver normalises to a path separator and therefore excludes from
  identity.  dyn-46 counted only a literal `/`.
- **No oracle (inference)**: a unique identity claim is an attestation from
  the document's own root records, not a geometric verification.  The tier is
  opt-in and the evidence does not claim the 182 matches are semantically
  correct, only that they are unique and attested.

---

## 3. Verification

- `tests/test_assembly_identity_resolve.py` -- 23 corpus-free tests: source
  extraction and uniqueness, laziness, uniqueness/ambiguity, path exclusion,
  ladder precedence, and the graph wiring.
- `tests/test_assembly_identity_resolution_csvs.py` -- 11 tests of the CSV
  checker (consistent family accepted; missing metric, broken ladder/identity
  arithmetic, source total, unknown metric/source, missing candidate, sample
  count and held-out path rejected).
- `scripts/triage/check_assembly_identity_resolution_csvs.py --summary` --
  both CSVs parse at header width with consistent arithmetic.
- The dyn-46 resolver and graph suites still pass unchanged.
