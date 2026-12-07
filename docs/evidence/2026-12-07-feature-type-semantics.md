# Feature type semantics (dyn-32)

Status: **evidence + data, no parser behaviour change**. The type names of
the specification tree are mapped to the parameter families and mesh
geometry they own, over the dev split only. The feature-instance record is
still not bound to its parameter record: the kind is name-derived
semantics, not a decoded per-type record layout.

Data: [`docs/evidence/data/feature-kinds-table.csv`](data/feature-kinds-table.csv),
[`feature-kinds-per-part.csv`](data/feature-kinds-per-part.csv),
[`feature-kinds-crosschecks.csv`](data/feature-kinds-crosschecks.csv).
Script: [`scripts/triage/feature_type_semantics.py`](../../scripts/triage/feature_type_semantics.py).
Prior evidence: [`2026-12-06-spec-tree-forensics.md`](2026-12-06-spec-tree-forensics.md)
(dyn-14), [`2026-12-07-spec-tree-graph.md`](2026-12-07-spec-tree-graph.md)
(dyn-20), [`2026-12-07-spec-tree-value-oracle.md`](2026-12-07-spec-tree-value-oracle.md)
(dyn-21).

## 1. Question

What is each parametric feature kind recorded in the spec tree -- Pad,
Pocket, Hole, EdgeFillet, Chamfer, Sketch, Pattern, Shaft, Groove, Mirror,
Boolean, GSM surfaces -- and which parameter names and geometry does it
own? CATIA is not available to answer it, so the answer is inferred from
the dev corpus, the name dictionary and the shipped mesh decoder.

## 2. Method

One manifest-ordered pass over the 1,381 dev parts (held-out never
opened). For every part the script measures:

- **type tokens**: framed names that name a feature type, numbered
  (`Pad.1`) or bare (`Sketch`), plus every CamelCase instance stem
  (`SegmentExtremity.1`, `Boolean`);
- **parameter families**: every value site the shipped decoder emits
  (`Hole_Diameter`, `EdgeFillet_Radius`, `Prism_EndLimit_Length`, ...),
  attributed to the longest feature stem that prefixes the name;
- **name-dictionary refs**: the `32 <u32le index>` references of the
  record stream, grouped into runs led by a feature name (dyn-20's model),
  so each record's attribute vocabulary is measured;
- **type tokens/ids near each feature record**: the repeated
  `80 <u16 object> <u16 attr>` pointer ids and `e8/e9 <u16 class>` class
  ids inside the run, and the same tokens in the bytes directly after an
  interleaved feature name;
- **order in the tree**: name-dictionary index and record-stream
  (reference) order of every instance.

The kind labels are CATIA's modeling vocabulary (a semantic reading); the
confidence is measured. A stem is **confirmed** when at least 5 dev parts
carry both its tree token and its parameter family, at least 90% of the
parts with that parameter family also carry the token
(`param_token_purity`), and a mesh cross-check passes. It is a
**candidate** when some evidence exists but a condition fails, and
**negative** when a cross-check contradicts it.

The mesh cross-checks independently decode each part with
`catpart.geometry.export.export_mesh_with_faces` and fit its face groups
with `catpart.brep.surface_fit.fit_all_faces` (the cp-04/cp-05/cp-08
ladder: plane, cylinder, cone, sphere, torus). A parameter passes when a
fitted primitive reproduces it within `max(0.05 mm, 2%)`:

| check | relation |
| :--- | :--- |
| `hole-diameter-vs-cylinder` | `2 * r_cylinder == Hole_Diameter` |
| `edgefillet-radius-vs-fitted-radius` | `r_cylinder` or `r_torus_minor == EdgeFillet_Radius` |
| `pad-length-vs-bbox` | `Prism_EndLimit_Length <= max bbox extent` |
| `hole-depth-vs-bbox` | `Hole_Depth <= bbox diagonal` |
| `chamfer-angle-vs-cone` | `cone semi-angle == Chamfer_Angle` or `90 - Chamfer_Angle` |

A check with no matching primitive is `unavailable`, never a silent pass
and never a violation: the feature may not be tessellated. A value that
exceeds the mesh bounding box is a real `violate`.

## 3. Results

### 3.1 The type table

[`feature-kinds-table.csv`](data/feature-kinds-table.csv) has 1,158 rows,
one per measured type stem. 56 stems carry a measured kind (3
**confirmed**, 53 **candidate**, 0 **negative**); 1,102 stay `unknown`
because no parameter family or recorded vocabulary names their meaning.
1,062 stems occur as a tree instance token and 96 only as a parameter
prefix.

The three confirmed kinds:

| token | kind | parts with token | parts with parameter | parts both | param purity | cross-check pass |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| `Hole` | hole | 131 | 33 | 32 | 0.9697 | 52 |
| `EdgeFillet` | edge-fillet | 241 | 26 | 25 | 0.9615 | 22 |
| `Chamfer` | chamfer | 118 | 9 | 9 | 1.0000 | 2 |

The parameter names behind them are the dimensional family the kind
predicts: `Hole_Diameter`, `Hole_Depth`, `Hole_THDepth`, `Hole_CBDiameter`,
`Hole_CBDepth`, `Hole_DiameterThread`; `EdgeFillet_Radius`;
`Chamfer_Angle`, `Chamfer_Length1`.

Two stems are informative *without* being confirmed:

- `Pad` is a tree token in 587 parts and has no `Pad_*` parameter name;
  its dimensions are stored under CATIA's internal stem `Prism`
  (`Prism_EndLimit_Length`, `Prism_ThickThin2`, `Prism_ThickThin1`). 75 of
  the 80 parts with a `Prism` parameter also carry a `Pad` token (join of
  [`feature-kinds-per-part.csv`](data/feature-kinds-per-part.csv) by
  `sha16`). `Prism` has no tree token of its own, so it stays a
  candidate: the alias is strong but the token purity rule cannot be
  evaluated on the parameter side alone.
- every one of the 587 `Pad` parts also carries `Sketch`, the expected
  parent vocabulary of a pad (same per-part join).

### 3.2 Parameter families per kind

The stems with a parameter family (from the table): 24 GSM operations,
12 solid features, 6 wireframe, 4 pattern, 3 surface, 3 electrical, 2
datum, 1 boolean and 1 sketch. Family names are read from the parameter
suffix (`_Diameter`, `_Radius`, `_Angle`, `_Depth`, `_Offset`, `_Length`,
`_Step`, ...). A stem with a `_Diameter` parameter is a diameter-bearing
feature, not automatically a hole: `Elec_Inner_Diameter` is an electrical
harness dimension (kind `electrical`).

### 3.3 Per-part inventory

[`feature-kinds-per-part.csv`](data/feature-kinds-per-part.csv) has 21,016
rows on 1,377 of the 1,381 dev parts. Each row carries the instance names,
their name-dictionary order and first reference order, the parameter names
and values, the attribute names referenced in the feature's record run and
the pointer/class ids near it. Layout split of the parts:
1,060 dictionary (`table`), 285 interleaved, 32 mixed (dyn-20's classifier,
reproduced here). 612 parts have at least one feature-led `32`-reference
run.

## 4. Mesh cross-checks

[`feature-kinds-crosschecks.csv`](data/feature-kinds-crosschecks.csv):
182 rows on 96 parts -- **145 pass, 0 violate, 37 unavailable**.

| check | pass | violate | unavailable |
| :--- | ---: | ---: | ---: |
| `pad-length-vs-bbox` | 69 | 0 | 11 |
| `hole-depth-vs-bbox` | 29 | 0 | 4 |
| `hole-diameter-vs-cylinder` | 23 | 0 | 10 |
| `edgefillet-radius-vs-fitted-radius` | 22 | 0 | 5 |
| `chamfer-angle-vs-cone` | 2 | 0 | 7 |

The three required independent families all pass: a Hole diameter matches
a fitted cylinder diameter, an EdgeFillet radius matches a fitted
cylinder or torus minor radius, and a Pad length stays inside the mesh
bbox. Example: `CAAMmrTableWood.CATPart` has `Hole_Diameter = 10` and a
fitted cylinder radius of 5, and `EdgeFillet_Radius = 2` with fitted
cylinders at radius 2.

The 37 unavailable rows are the honest limit of the method: the mesh does
not tessellate the feature (or the part has no exportable store). They are
not violations and are not counted as passes.

## 5. Negatives

- **No feature -> parameter parent edge is established.** Of the 2,269
  value sites, 45 have a name that is a `32`-ref target somewhere in the
  file and 66 share a pointer id with a feature-run window. The matches
  are dominated by non-dimensional parameters (`zoom` 6, `Degree` 5,
  `MngFlgs` 5, `focus` 5, `viewAngle` 4 name targets; `Pitch` 24,
  `Degree` 6, `Valby` 6 id links), and the dimensional stems contribute
  only 7 name targets (`Hole` 3, `EdgeFillet` 2, `Prism` 1, `GSMPlane` 1).
  A real binding would cover most sites, not 2-3%. This extends dyn-20's
  L-02 and the dictionary's `feature_dependency_graph` negative.
- **`0` negative kind rows.** No cross-check contradicted a parameter, so
  no stem is labelled negative; that is an absence of contradiction, not a
  confirmation of every candidate.
- **37 of 182 cross-checks are unavailable**, concentrated in parts whose
  feature is not in the tessellation. The `Chamfer_Angle` check is the
  weakest: 2 pass, 7 unavailable.
- **The 17-type dyn-14 vocabulary is a floor.** The dev census measures
  1,062 stems with at least one tree instance; most are structural or
  attribute objects (e.g. `Part`, `Activity`, `IntersectionBRepShape`),
  and only 56 stems get a kind.

## 6. Reproducibility and acceptance

```bash
# corpus-free: the CSV checker and its synthetic tests
.venv/bin/python scripts/triage/check_feature_kinds_csvs.py
.venv/bin/python -m pytest -q tests/test_feature_kinds_csvs.py

# corpus pass (dev split only; <= 40-part shards under the fleet policy)
ulimit -Sv 4000000
.venv/bin/python -I scripts/triage/feature_type_semantics.py \
    --offset 0 --limit 40 --out-dir /tmp/fk-shard-0
.venv/bin/python -I scripts/triage/feature_type_semantics.py \
    --merge /tmp/fk-shard-0,/tmp/fk-shard-1 --out-dir docs/evidence/data
```

The checker in `scripts/check.sh` verifies that every per-part token and
cross-check token exists in the table, that the kind columns agree, that
the purity values reproduce from the counts, that every cross-check
`(name, value)` pair appears in its per-part row and that the table's
pass/violate/unavailable counters equal the cross-check CSV grouped by
token.
