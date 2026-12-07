# Evidence: spec-tree value oracle — full-population bbox, dimensional relations, angle unit and revision-pair drivers (dyn-21, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE. The dyn-14 value sites are re-scanned unchanged (2,269
sites, byte-identical multiset), the bbox cross-check now covers **every dev
part that exports a mesh** (1,351 of 1,381), every dimensional name has an
explicit derived relation, the angle unit is settled as **degrees** (with one
named ambiguous record), and the revision-pair join is measured: no material
parameter changes between any two dev revisions of one file.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv` (`split
== "dev"`, 1,381 parts) plus the dev revision store
(`manifests/revision-manifest.csv`, 924 revisions). The held-out splits are
never opened.
**Method**: `scripts/triage/spec_tree_value_oracle.py` (read-only, stdlib +
`catpart.geometry.export`, one corpus file at a time under a 4 GB memory
scope, 120 s wall-clock cap per part, manifest order, no randomness).
**Data**: the six `docs/evidence/data/spec-tree-oracle-*.csv` files (§9).

Labels: **confirmed** = byte-measured law at >= 0.98 or a hard invariant;
**candidate** = measured below the bar or a plausible decode; **inference**
= interpretation of measured values, reasoning shown; **negative** =
measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Dev parts processed / exported a mesh | **1,381 / 1,351** |
| Parts that failed export | **30** (29 `ExportError`, 1 `timeout`) |
| Parameter value sites (same multiset as dyn-14) | **2,269** on **344** parts, **151** names |
| Material dimensional values (radius/diameter/length/depth/thickness/width/height) | **263** |
| … checked against the part bbox | **262** |
| … fit / violate | **262 / 0** = **100%** |
| … unchecked (named in §4) | **1** |
| Naive suffix-rule control (radius <= half-min, length <= max, diameter/2 <= half-min) | 298 checked, **25 violate** |
| Angle-named parameters | **16** names |
| … degree-feasible / radian-feasible | **16 / 1** |
| … classified `deg` / `rad` / `ambiguous` | **15 / 0 / 1** |
| Revision-pair candidates (natural + manifest groups + git) | **1,097** (386 + 200 + **511**) |
| Revision pairs with a changed shared parameter | **43** pairs, **102** value rows |
| … material drivers / advisory drivers / controls inert / controls changed | **0 / 8 / 14 / 80** |

The one-sentence state: **the value sites are exactly dyn-14's; on the full
exporting population every material dimension fits its derived bbox
relation (262/262); all 16 angle names admit the degree reading and none
requires radians; and no material parameter changes between revisions, so
the revision-pair mesh join confirms drivers only for wire-path geometry
(advisory) and confirms the camera values as non-shape controls (14 inert,
80 confounded).**

---

## 2. Population and method

`bbox_pass` reads each dev part once, scans the dyn-14 value sites (the
sibling `spec_tree_forensics.py` framing and `find_value`, so the site rule
is not forked), then exports the same bytes through
`catpart.geometry.export.export_mesh_with_faces` under
`signal.setitimer` (120 s). The mesh box, surface area and signed volume are
measured from the returned vertices/triangles (`mesh_volume` is the
tetrahedron sum; an open shell's volume is reported but never trusted as a
hard measurement). The file is then dropped; only the small measures are
retained, keyed by sha16.

The value multiset equals dyn-14's committed
`spec-tree-parameter-values.csv` exactly (2,269 rows; compared as a
`(sha16, name, value)` multiset, equal). The scan therefore reproduces the
prior work rather than reinterpreting it.

---

## 3. Full-population bbox export

`spec-tree-oracle-files.csv` has one row per dev part:
**1,351 `ok`, 29 `error:ExportError`, 1 `timeout`** (no `missing`,
`no-bbox` or import error). The timeout is
`02_MakingRessources/_CAO/SYSTEM/LedStrips_Smooth.CATPart` (190,164,863 B)
at the 120 s cap. All 30 exceptions are listed in §8; 12 of them carry
parameter values, and only one carries a *material* value.

**Inference**: the parser's summary exports 97.8% of the dev part
population, so the bbox check is no longer sample-bound. The failures are
the parser's classified failures (dyn-14's one sampled failure was the same
class), not an oracle-specific limit.

---

## 4. Dimensional relations and bbox consistency

The relation is derived from the name, most specific suffix first, with an
explicit reason per rule (`dimensional_relation`):

| relation | names | expected bound |
| :--- | :--- | :--- |
| `radius` | `EdgeFillet_Radius` | value <= min half-extent |
| `diameter` | `Hole_Diameter`, `Hole_CBDiameter`, `Hole_DiameterThread`, `BIWHoleDiameter`, `Elec_Inner_Diameter` | value <= max extent |
| `extent` | `Prism_EndLimit_Length`, `Hole_Depth`, `Hole_THDepth`, `Hole_CBDepth`, `Thickness`, `Elec_Tape_Thickness`, `Elec_Total_Thickness`, `Elec_Thickness`, `CharWidth` | value <= max extent |
| `angle` | 16 angle names | unit check only (§5) |
| `none` | camera, colour, matrix, datum offsets, construction curves | no bbox reading |

Why a diameter uses the **max extent** and not the min half-extent: a hole
lies in a face, so its diameter is measured in the plane of that face and is
not bounded by the part's thickness. The min half-extent is kept as the
advisory `secondary_ok` column.

**Result**: 263 material values, 262 checked, **262 fit, 0 violate**. The
one unchecked value is `EdgeFillet_Radius = 5` on
`sample/CAAMechanicalModeler.edu/CAAMechanicalModelerEduRscCNext.m/src/CNext/resources/graphic/PadFillet.CATPart`,
whose export raises `ExportError` (§8).

**Positive tight fits**: `Prism_EndLimit_Length` equals the part's max extent
exactly on 4 rows (100 = 100 twice, 60 = 60 twice) and `Hole_Depth =
100.000000001` against a 100 extent is a fit within the 1e-6 tolerance. A
Pad limit that equals the box extent is the expected behaviour of a real
driver, not a coincidence of a loose bound.

**The naive control, recorded honestly**: the task's first sketch
(`radius <= min half-extent`, `length <= max extent`, `diameter/2 <= min
half-extent`) is computed for every suffix name in the `strict_ok` column:
**298 checked, 25 violate**. The 25 split into
**17 construction values** (`GSMCircle2PointsRadRadius` 7,
`GSMCircleCtrRadRadius` 3, `Elec_Bend_Radius` 3, `GSMSweepCircleRadius` 2,
`PipeLength` 2) and **8 hole diameters** (`Hole_Diameter` 3,
`Hole_DiameterThread` 3, `BIWHoleDiameter` 2). Neither group is a material
violation:

- a construction circle or a wire path is not material: a sweep circle can
  be larger than the solid it builds and a wire path is longer than any
  straight extent (`CONSTRUCTION_NAMES`, `relation = none`);
- a hole diameter is not bounded by the thickness (above).

The 8 diameters pass the max-extent bound; the 17 construction values are
excluded from the denominator with the reason in `spec-tree-oracle-names.csv`.

---

## 5. Angle unit

`spec-tree-oracle-angles.csv`, one row per angle-named parameter:
**16 names**. Every one is degree-feasible (all `|v| <= 360`); only
`GSMSweepAngle` is also radian-feasible (`|v| <= 2*pi`). The classification:

| reading | names | evidence |
| :--- | ---: | :--- |
| `deg` | 15 | a value above 2*pi excludes radians: `EndAngle` 360, `GSMCircleAngle` 180, `GSMRevolAngle` 180/360, `Chamfer_Angle` 45, `LineAngle` 45/90, `viewAngle` 13.5..32.6, `Angle` 30..135, ... |
| `rad` | 0 | no name has a radian-only value |
| `ambiguous` | 1 | `GSMSweepAngle` = {0.5, 2}: both readings feasible, neither an integer degree nor a k*pi/12 value |

**Decision: degrees.** It is unanimous in the precise sense that all 16
names admit the degree reading and **none requires radians**. The one
ambiguous record is named, not hidden: `GSMSweepAngle` {0.5, 2} could be
degrees (a very small sweep) or radians (28.6 deg / 114.6 deg); the corpus
does not decide it. The revision pairs add no angle change (no angle-named
value differs between revisions, §6).

---

## 6. Revision pairs and mesh consistency

Pair candidates: **386** natural `same-design-revision` part pairs
(`version-pairs.csv`), **200** consecutive same-`(repo, basename)` manifest
groups (the dyn-14 differential groups), and **511** adjacent git revision
pairs. The git pairs come from 687 CATPart revisions on 176 source files
(125 pair-ready), but **none of the 636 distinct revision contents carries a
single `fe`-marked parameter value site**: the historical revision store
does not contain the value-record family this oracle reads, so the 511 git
pairs contribute no joinable parameter. That is a negative, not a zero
result: the git history remains the right source for a different decoder.

Of the 1,097 candidates, **43 pairs** share at least one parameter name with
a different value (102 value rows, 64 from natural pairs and 38 from
manifest groups), and both meshes were exported for each:

| verdict | rows | meaning |
| :--- | ---: | :--- |
| `driver` (material) | **0** | no radius/diameter/length/depth/thickness/width/height differs |
| `advisory-driver` | **8** | a construction value differs and the mesh changed |
| `inert` (material) | 0 | -- |
| `advisory-inert` | 0 | -- |
| `control-inert` | **14** | a camera value differs, the mesh is bit-identical |
| `control-changed` | **80** | a camera value differs and the mesh changed too (confounded) |
| `mesh-unavailable` | 0 | -- |

- **No material driver (negative).** Every changed shared name is camera
  (`focus`, `zoom`, `CenterMath`), construction (`Elec_Bend_Radius`,
  `Elec_LengthOUT`), or another non-shape value (`SecondDirection`,
  `Valby`). This matches the dyn-14 differential pairs, whose 27 differing
  occurrences were all `focus`/`zoom`/`CenterMath`. There is no Pad-length
  revision in the corpus, so the strongest test could not be run.
- **Construction driver (candidate).** `Multi-branchable1.CATPart`
  (`SSadayuki/B31CAADoc`) has three revisions with
  `Elec_Bend_Radius`/`Elec_LengthOUT` 12 -> 14 -> 20; the exported max extent
  is 203.85 / 603.08 / 346.72 and the signed volume 15,762 / 850,625 / 5,175.
  The mesh changes every time, so the wire-path values are real shape inputs
  (advisory: the path length is not a bbox bound).
- **Camera control.** For `Connector_F`, `connector_F`, `Connector_M` and
  `Third_Single_Connector` the focus/zoom changed while the mesh did not
  (14 rows): the same name -> same record slot, a different value, and no
  shape change. Where the mesh did change (80 rows) the revision also edited
  geometry, so the camera value cannot be credited or blamed; the row keeps
  both facts.

---

## 7. Negatives, recorded honestly

- **No git CATPart join**: 687 CATPart revisions on 176 files (511 adjacent
  pairs) carry **0** parameter value sites across 636 distinct contents;
  the historical revision store does not use the value-record family.
- **No material revision driver**: no paired dev revision changes a material
  parameter, so `k = 0` drivers. The reopen criterion is a corpus pair that
  changes a Pad/Hole/fillet value.
- **`GSMSweepAngle` is ambiguous**: {0.5, 2} is the only angle record that
  does not decide between degrees and radians.
- **30 parts do not export** (29 `ExportError`, 1 timeout), so one material
  value (`EdgeFillet_Radius = 5`) is unchecked.
- **A hole diameter is not bounded by thickness**: the naive
  `diameter/2 <= min half-extent` rule fails on 8 values and is not a valid
  material bound.
- **A construction radius/path is not bounded by the material box**: 17
  values fail the naive rule by geometry, not by decoding error.
- **Volume is only meaningful on closed meshes**: the per-file census does
  not assert closure, so the revision volume comparisons are supporting
  evidence, not a hard measure.

---

## 8. The 30 export exceptions

Every `export_status != ok` row of `spec-tree-oracle-files.csv` (value
sites on that part in the last column):

| status | path | values |
| :--- | :--- | ---: |
| timeout | 02_MakingRessources/_CAO/SYSTEM/LedStrips_Smooth.CATPart | 0 |
| ExportError | 3DjiexiCAA/tests/caa_completion/fixtures_manual/gsd_analytic_elements.CATPart | 0 |
| ExportError | 3DjiexiCAA/tests/caa_completion/fixtures_manual/negative_empty_surface_imported.CATPart | 0 |
| ExportError | C-AMEDEO-FRAMEWORK/CA-DEOPTIMISE/CAD-DESIGN/H2-BWB-Q100-CONF0000/AAA-ARCHITECTURES_AIRFRAMES_AERODYNAMICS/CE-CAD-Q100-AAA-ATA-53-FUSELAGE/CC/CE-CC-CAD-Q100-AAA-ATA-53-10-STRUCTURE-1/CI/CE-CC-CI-CAD-Q100-AAA-ATA-53-10-01-COMPONENT-1/3DModels/fpb_assy_v3.CATPart | 0 |
| ExportError | CAAxPDMInterfaces.edu/InputData/DocCheck/MyTextDocCheck.CATPart | 0 |
| ExportError | CAAxPDMInterfaces.edu/InputData/DocCheck/Part3.CATPart | 3 |
| ExportError | CATIA/CATIA_vol/test_tolerence.CATPart | 0 |
| ExportError | caa_new/tests/dummy.CATPart | 0 |
| ExportError | online/CAAScdBKTUseCases/samples/TypedPartforBKTAutomation.CATPart | 3 |
| ExportError | online/CAAScdInfUseCases/samples/CAAInfReadDocument.CATPart | 3 |
| ExportError | online/CAAScdKniUseCases/samples/p3.CATPart | 0 |
| ExportError | online/CAAScdKniUseCases/samples/p4.CATPart | 0 |
| ExportError | online/CAAScdKniUseCases/samples/p5.CATPart | 1 |
| ExportError | online/CAAScdPriUseCases/samples/CAAPriPad.CATPart | 0 |
| ExportError | online/CAAScdStrUseCases/samples/HEA120.CATPart | 0 |
| ExportError | online/CAAScdStrUseCases/samples/grille/grid.CATPart | 0 |
| ExportError | sample/CAAAnalysisInterfaces.edu/CNext/reffiles/CAA-Rod-Part.CATPart | 0 |
| ExportError | sample/CAAAssemblyUI.edu/CNext/resources/graphic/fou.CATPart | 0 |
| ExportError | sample/CAACommonLayoutItf.edu/CNext/resources/graphic/CAACloPspEduIn/BENDABLE-PIPE-BW-4in.CATPart | 3 |
| ExportError | sample/CAACommonLayoutItf.edu/CNext/resources/graphic/CAACloPspEduIn/WELD-W1.CATPart | 3 |
| ExportError | sample/CAADMAPSInterfaces.edu/CNext/resources/graphic/screw.CATPart | 0 |
| ExportError | sample/CAADMAPSInterfaces.edu/CNext/resources/graphic/sheet.CATPart | 0 |
| ExportError | sample/CAADMAPSInterfaces.edu/CNext/resources/graphic/table.CATPart | 0 |
| ExportError | sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiToolPathCustomization.CATPart | 1 |
| ExportError | sample/CAAMechanicalModeler.edu/CAAMechanicalModelerEduRscCNext.m/src/CNext/resources/graphic/PadFillet.CATPart | 1 |
| ExportError | sample/CAAMechanicalModeler.edu/InputData/CAAMmrPartCopy_Comp1.CATPart | 3 |
| ExportError | sample/CAAProductStructure.edu/CNext/resources/graphic/CAAPstBrowsePstPart.CATPart | 3 |
| ExportError | sample/CAAProductStructure.edu/CNext/resources/graphic/CAAPstImport.CATPart | 1 |
| ExportError | sample/CAAProductStructure.edu/CNext/resources/graphic/CAAPstPrdProperties_Part.CATPart | 3 |
| ExportError | 连接关系示例数据/连接关系示例数据/550.000_NOTE A.CATPart | 0 |

---

## 9. Files

- `scripts/triage/spec_tree_value_oracle.py` -- the probe (full-population
  export, derived relations, angle tally, revision-pair mesh join).
- `tests/test_spec_tree_value_oracle.py` -- 22 synthetic, corpus-free tests.
- `docs/evidence/data/spec-tree-oracle-files.csv` -- one row per dev part
  (export status, box, volume, area).
- `docs/evidence/data/spec-tree-oracle-values.csv` -- one row per value site
  (relation, bound, margin, verdict, naive control, export status).
- `docs/evidence/data/spec-tree-oracle-names.csv` -- per-name summary
  (occurrences, checked/fit/violate, strict control, angle reading).
- `docs/evidence/data/spec-tree-oracle-angles.csv` -- the angle-unit tally.
- `docs/evidence/data/spec-tree-oracle-revisions.csv` -- one row per changed
  shared parameter of a revision pair, with both meshes and the verdict.
- `docs/evidence/data/spec-tree-oracle-summary.csv` -- the headline
  aggregates of §1.
- `docs/evidence/2026-12-06-spec-tree-forensics.md` -- the dyn-14 parent
  note (the value-site rule reused here).

---

## 10. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| O-01 | the value sites are dyn-14's | 2,269/2,269 multiset-equal | confirmed |
| O-02 | the parser exports the dev part population | 1,351/1,381 = 0.978 | confirmed |
| O-03 | a material dimension fits its derived bbox relation | 262/262 = 1.000 | confirmed |
| O-04 | a radius fits the min half-extent | EdgeFillet 26/26 checked (27 occurrences, 1 unchecked) | confirmed (checked) |
| O-05 | a hole diameter is bounded by thickness/2 | 8 violations | negative |
| O-06 | a construction radius/path is bounded by the material box | 17 violations | negative |
| O-07 | the angle unit is degrees | 16/16 degree-feasible, 0 radian-only, 1 ambiguous | confirmed (1 caveat) |
| O-08 | a material parameter drives a revision mesh | 0 pairs found | negative |
| O-09 | camera values do not drive the mesh | 14 inert vs 80 confounded | candidate |
| O-10 | wire-path values drive the mesh | 8 rows, `Multi-branchable1` | candidate (advisory) |

---

## 11. Reproduction

```bash
export LD_LIBRARY_PATH=/usr/lib:${LD_LIBRARY_PATH:-} TMPDIR=/tmp/opencode
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 -- \
  .venv/bin/python -I scripts/triage/spec_tree_value_oracle.py
.venv/bin/python -m pytest -q tests/test_spec_tree_value_oracle.py
.venv/bin/python scripts/triage/check_spec_tree_csvs.py
```

Deterministic: manifest order, no randomness, one file at a time.
