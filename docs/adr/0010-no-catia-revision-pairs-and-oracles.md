# ADR-0010: No CATIA available — revision pairs and mesh/bbox oracles stand in

CATIA is not installed on the project machines and cannot be used to make
controlled A/B edits or to supply ground truth
([git-revisions note](../evidence/2026-12-06-git-revisions.md),
[version-pairs note](../evidence/2026-12-06-version-pairs.md)). The project
therefore uses measured substitutes, each with its limits stated:

- **Revision pairs** from public git histories harvested into
  `manifests/revision-manifest.csv` (PR #116), and natural version pairs from
  copy-stripped basenames in the dev corpus; a structure-by-structure byte diff
  gives before/after data for free.
- **The TR-1700 CATIA STEP exports** as the native-CATIA fidelity oracle, with
  its per-export units, uncertainty values and 360-degree vs split-cylinder
  conventions recorded rather than trusted
  ([oracle ceiling note](../evidence/2026-12-06-catia-step-oracle-ceiling.md)).
- **An independent OpenCASCADE kernel** as the validity oracle for exact STEP
  (rules 2-3 of the pre-registered metric), never as the same code that emitted
  the solid.
- **Mesh and bbox cross-checks** for parameter values: a value must fit the
  part's bounding box under its derived dimensional relation, and the endianness
  reading has a big-endian control
  ([value oracle note](../evidence/2026-12-07-spec-tree-value-oracle.md), PR
  #123).

Every substitute oracle states what it does not discriminate. The matcher
hardening note, for example, records that the unit reader does not convert
coordinates, the 360-degree detector does not see two half faces as one, and
the W9 join does not decide which of several CATPart matches is intended
([dyn-17 note](../evidence/2026-12-07-oracle-matcher-hardening.md), PR #126).

## Considered Options

- Wait for a CATIA installation: rejected — it is unavailable and would stall
  every measurement.
- Trust the bytes alone without an external oracle: rejected — a self-consistent
  decode can still be wrong; OCCT and the CATIA STEP exports are independent
  checks.
- Treat the TR-1700 STEP export as perfect ground truth: rejected — its unit
  clauses are inconsistent across files and its cylinder conventions differ
  per export, so the conventions are recorded and the matching reports them.

## Consequences

- Fidelity claims are oracle-relative: Issue #83 is measured against TR-1700
  only, and a number from it does not generalise to other CATIA versions.
- The revision-pair and bbox evidence is labelled as byte-level or geometric
  consistency, not as proof of what a parameter means to CATIA.
- If a real CATIA oracle becomes available, a new ADR would supersede this one;
  until then, no claim depends on an imagined one.
