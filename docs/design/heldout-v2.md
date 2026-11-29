# Held-out v2: design proposal (ADR-0001 follow-up)

Status: **adopted and frozen** on 2026-11-29 (owner approval), with
baseline B measured once (§7). No code has been tuned on it. The census was
measured on `e6b80b4` (`src/` = `e18e832`).

## 1. Why the current held-out cannot do its job

| | Current held-out |
|---|---|
| Parts | 61 of 1,442 (4.2%) |
| Repositories | 1 (`Guilherme115/Motor-V6`) |
| Versions | R20/R21 only |
| Families it contains | none of those the laws since stage 10 were built on |

ADR-0001 asks for a held-out that detects overfitting. One repository at one
writer version cannot do that. Its flat 57/61 shows that the families the
sprint escalated are absent from it, not that the laws generalize.

## 2. The leakage constraint

**No part of the current corpus can move into a new held-out.** Every Dev part
was visible while the laws were designed. The census, ablation and triage
scripts ran over all of Dev, so re-splitting Dev by repository would put
already-seen files under the held-out label.

Also excluded, for good, as fidelity benchmarks or oracles (`F_ext`, never
held-out): Audi R8, Ducati Motor, Dodge Challenger, Aston Martin Vulcan,
McLaren Senna, the Submarine snapshot (757 parts, including MB81), and any
file named in `docs/evidence/` as a debugging subject.

Checked and not usable:

- Tardis `~/Downloads/candidatos` holds the five car/engine benchmarks, the
  submarine, and `cummins-qsb-3-3-engine-1.snapshot.10.zip`. The Cummins
  snapshot is SolidWorks: 106 `.sldprt`/`.SLDASM` files and **0 CATIA files**.
- Tardis `~/Downloads/knurling-screw-39.snapshot.1`: one part, V5R21. It was
  never used and is eligible, but it covers no gap.
- GitHub code search (`extension:CATPart`, 359 hits) returns only the 13
  repositories already in the corpus.

## 3. The candidate pool (never seen)

GitHub repository search (`catia`, `catpart`, `catia v5`, `catproduct`,
`catia model`, `catia design`; 283 repositories) followed by a recursive tree
listing finds **54 repositories with 792 `.CATPart` files**, none of them in
the corpus. Up to three files per repository (first, middle and last path, all
under 20 MB; 135 files, 84 MB) were downloaded into an isolated directory and
put through **L1 only**: `runner._classify_file` for the detected version, plus
a byte scan for `V5Rnn` tokens. There was no export and no geometry decode.
Result: 134 clean, 1 `missing-invariant`. Per-file rows are in
[`../evidence/data/phase4-heldout-candidates-census.csv`](../evidence/data/phase4-heldout-candidates-census.csv).

Version bands seen in the samples, by repository (a repository can appear in
more than one band):

| Band | Repositories | CATParts in those trees |
|---|---|---:|
| **R25–R35** | 0ut5ider/Catia_writer (R25), RobertoBochet/catia-project (R28), TUMFTM/MATLAB2CAD (R28), kantoku-code/CATIA_V5-igs2cat_groupbylayer (R28), DrakeH5/EGR120-Cube-Project (R30), STARIONGROUP/DEH-CATIA (R30, also R16), zlzjxkxzxz/catia-v5-automation-toolkit (R30), EGM24-nam8780/Geneva_Wheel.CATPart (R32), SheydaKarimabadi/CATIA_Design_Tutorial (R32), SheydaKarimabadi/PyCATIA_Automation_Tutorial (R32) | 83 |
| R18 | Sathmabashan/CATIA-DESIGNS, h912440258-oss/CatiaToolHub | 41 |
| pre-R15 (V5R8–R14 tokens, no marker) | 0ut5ider/Catia_writer, h912440258-oss/CatiaToolHub | 46 (shared with the rows above) |
| R22–R24 | LesterYHZ/Cart-3D-Model, robertobartola/WouldBePDM, sheetd/BatchProcess | 30 |
| R19–R21 | 41 repositories | the rest |

**R33–R35: no candidate found.** The newest writer in any sample is V5R32.
The current corpus has 5 parts at R25+, and none above R32. Until a source is
found, R33–R35 stays **untested**. Candidate sources not yet searched are
GitLab, the 3DEXPERIENCE community, GrabCAD models other than the excluded
snapshots, and owner-provided files.

The census samples three files per repository, so a repository's version mix is
known only from those samples. Before freezing, every file of a selected
repository gets the same L1 census.

## 4. Proposed split

- **Unit of assignment: the owner (author), not the file.** All repositories
  of one owner go to the same split: SheydaKarimabadi (2 repos), papucsebastian
  (3), vigneshravi-design (7), SimonLhoest (2). This stops one author's
  modelling habits from appearing on both sides.
- **Size:** 15–20% of the combined corpus (1,442 + selected), which comes to
  about 260–330 parts.
- **Version quotas, filled first:**
  - every R25–R35 repository (83 files);
  - every R18 and pre-R15-token repository (CatiaToolHub 39, Sathmabashan 2;
    0ut5ider is already counted);
  - every R22–R24 repository (30).

  That is 154 files.
- **R19–R21 fill:** the remaining ~110–180 slots come from R19–R21 owners,
  with **at most 40 parts per owner**. `temisAP/PBL_paneles` alone has 176. The
  pick within an owner is deterministic: files sorted by blob sha, first N.
- **Reserve:** R19–R21 owners left out of the held-out form a reserve. It is
  never decoded, and it replaces held-out files that get burned (§5).
- **Freezing:** owner, repository, commit SHA and blob sha for every file, in a
  new `manifests/heldout-v2-manifest.csv`. Files stay local-only, as the corpus
  does (ADR-0003). Licenses are recorded per file. Owner decision
  (2026-11-29): the corpus precedent applies, and public repositories are
  admitted with or without a license file, used locally only and never
  redistributed. Of the 54 candidate repositories, 9 declare a license (MIT 4,
  Apache-2.0 2, LGPL-3.0 2, GPL-2.0 1) and 45 do not, as is the case for 9 of
  the 12 repositories already in the corpus, including the current held-out.

## 5. Discipline

- Held-out v2 files are decoded **only** by the fitness runner. A failure is
  never debugged on the held-out file itself; the investigation needs a Dev
  file of the same family.
- A held-out file opened in a probe, triage script or viewer session is
  **burned**. It moves to Dev, a reserve file replaces it, and the move is
  recorded in the manifest's history.
- New laws are accepted on Dev and then reported on held-out v2 without
  iteration. A law that only reaches the held-out bar after changes made while
  looking at held-out results is rejected.

## 6. Two baselines, never mixed

| Baseline | Population | Definition | Where it is reported |
|---|---|---|---|
| **A, legacy** | Dev 1,381 + held-out 61 (current manifest) | L2 as today; last rows `20261125T161156Z-c85026` (committed) and `20261129T151242Z-1cd630` (Phase 3 re-run, same 1,247/1,381 and 57/61) | the existing `fitness/history.jsonl` series |
| **B, held-out v2** | the frozen v2 manifest | the same L2 gate plus the `quality` block distribution (`complete` / `partial` / `inferred` share) and `F_int` | a new series with its own schema version and its own first row at the commit where v2 is frozen |

A B number is never added to, averaged with or compared as a delta against an
A number. The site and README print them as separate rows with their
populations. Until the first B row exists, the project claims nothing about
generalization beyond what A shows.

## 7. Freeze (2026-11-29)

All 792 `.CATPart` blobs of the 54 repositories were downloaded, 784 of them
unique. For every file, the git blob sha1 of the downloaded bytes equals the
tree's blob sha (0 mismatches). Each repository's `HEAD` commit is recorded.
Exclusions:

- 1 file is byte-identical (sha256) to a corpus file;
- 0 match the benchmark, submarine or knurling files (768 sha256 checked);
- 3 fail L1 (`missing-invariant`);
- 0 are git-LFS pointers.

The census L1 rate is therefore 780/783 = 99.62%. Baseline B's 319/319 L1 is
by construction, because the 3 L1 failures were excluded before the freeze.

**No redistribution.** No byte of any held-out v2, reserve or over-cap file
is committed to the repository, published on the site or used in the
gallery, whatever the source's license. The manifest and
`fitness/heldout-v2/` carry only metadata: sha256, blob sha, commit, source
URL, license and scores. Reproducing the files means fetching them from their
`source_url`.

That leaves **780 eligible parts from 44 owners**. The full L1 census
(`runner._classify_file` plus the `V5Rnn` token scan) assigns the bands.

Selection, as designed: every owner with an R25–R35, R18, pre-R15-token or
R22–R24 file (14 owners, 149 files), then R19–R21 owners in sha256(owner)
order, at most 40 files per owner (by blob sha), stopping at 18% of the
combined corpus.

| Assignment | Parts |
|---|---:|
| **heldout-v2** | **319** (26 owners; 18.1% of 1,442 + 319) |
| reserve (never opened) | 458 |
| excluded-over-cap (same owner as a held-out file) | 3 |

Held-out v2 by band:

| Band | Parts |
|---|---:|
| R25–R32 | 72 |
| R22–R24 | 29 |
| R18 | 6 |
| R15–R17 | 20 |
| pre-R15 tokens | 3 |
| R19–R21 | 182 |
| no marker | 7 |

R33–R35: 0. Files are local-only, under
`<corpus-root>/heldout-v2/<owner>/<repo>/<path>`; the manifest records the
`source_url`, commit and blob sha that reproduce them.

Baseline B is scored by `scripts/fitness_heldout_v2.py`. It refuses to run
with a dirty `src/` or with any sha256 mismatch, uses the runner's own L1 and
L2 seams, and writes `fitness/heldout-v2/`. It was run **once**. Its results
are recorded below and no code or rule was changed from them.

### Baseline B, first and only row

Run `20261129T180334Z-7897bb`, on commit
`7897bb660e104ce953658a0dac8ee4dd4e9908d4`, manifest sha256
`0d3b9ed55d9c74a37c0e0e0c735e5b1995ed83baf2e509398adce8951441f242`. Series:
`fitness/heldout-v2/history.jsonl`; per-file report:
`fitness/heldout-v2/reports/20261129T180334Z-7897bb.json`.

| | Result |
|---|---|
| L1 | 319/319 |
| **L2** | **292/319 (91.54%)** |
| L2 failures | 13 `empty-mesh`, 8 `empty-geometry-store`, 4 `missing-geometry-store`, 2 `not-manifold` |
| `quality` of the passes | 103 complete, 166 inferred, 20 partial+inferred, 3 partial |

L2 by band:

| Band | Pass |
|---|---:|
| R25–R32 | 67/72 |
| R22–R24 | 29/29 |
| R19–R21 | 168/182 |
| R18 | 6/6 |
| R15–R17 | 19/20 |
| pre-R15 tokens | 3/3 |
| no marker | 0/7 |

The 2 `not-manifold` failures are a class that baseline A never shows: all
134 of A's Dev failures are "no mesh". Per §5, they are not investigated on
these files.
