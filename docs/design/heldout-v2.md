# Held-out v2: design proposal (ADR-0001 follow-up)

Status: **proposal**, not adopted. No file in it has been decoded beyond the L1
version census described below, and no code has been tuned on it. Date:
2026-11-29. Measured on `e6b80b4` (`src/` = `e18e832`).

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
  does (ADR-0003). Licenses must be checked per repository before any file is
  used. Several candidates carry no license file; those are listed and skipped
  unless the owner permits use.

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
