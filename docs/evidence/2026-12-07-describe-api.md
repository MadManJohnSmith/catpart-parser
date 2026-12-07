# Evidence: describe API — a structured, honest description of one CATPart/CATProduct (dyn-35, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE. `catpart.describe.describe` returns one
schema-validated (``describe-v1``) document per file assembled only from
decoders the project already trusts; every claim carries its decoder
``source`` and a ``confidence``, and every gap is listed in
``known_unknowns`` instead of being hidden.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv` —
the seeded evaluation sample of `docs/evidence/data/describe-coverage.csv`
(`seed 35`: 300 dev parts + 30 dev products). The held-out split is
filtered out before any path is built and is never opened.
**Method**: `scripts/triage/eval_describe.py` describes one file per
child process (4 GB address-space cap, 120 s wall timeout, batches of 5,
chunked runs on the shared machine), and
`scripts/triage/check_describe_csvs.py` is the gate that re-derives the
summary from the coverage rows.
**Data**: `docs/evidence/data/describe-coverage.csv` (one row per file)
and `docs/evidence/data/describe-summary.csv` (section rates, runtime
statistics, error taxonomy).

Labels follow the house convention: **confirmed** = byte-measured law at
>= 0.98 or a hard invariant; **candidate** = measured below the bar or a
plausible decode; **inference** = an explicit interpretation of measured
bytes; **assumption** = a reading with no decoded evidence; **negative**
= measured absence; **unknown** = not measured.

---

## 1. What the API returns

`describe(path_or_bytes, *, mesh=True, exact=False) -> Description` is a
thin wrapper around a plain JSON value (`Description.to_dict()`), so it
serialises, diffs and feeds an LLM prompt without adapters. Every
document has the same fifteen top-level keys:

| Section | Content | Source decoder | Confidence |
| :--- | :--- | :--- | :--- |
| `file` | save-time document name, path, size, kind (part/product/unknown), detected V5 release, magic, container names, trailer presence | header, container table (kind law K1), identity block, version marker, trailer | confirmed |
| `units` | length unit, angle unit | dictionary `unit_system` (negative) and the dyn-21 degree decision | assumption (mm) / candidate (degrees) |
| `bbox`, `volume`, `area` | tessellation extents, signed tetrahedron volume, triangle area sum | mesh export + `mesh.bounding_box`/`mesh_area` | candidate |
| `features` | measured feature-instance names with their vocabulary type token; `kind` is null (semantics not decoded) | `scan_spec_tree` | confirmed (name) |
| `parameters` | fe-marked names with e6 float64 values; `unit_family` is at most a labelled name inference; `feature` is null (no link) | `scan_spec_tree` | candidate |
| `constraints` | assembly constraint names; `operands` empty with `operands_known: false` | spec tree + `is_constraint_name` | candidate |
| `instances` | product instances: name, referenced part number, W9 pose `[tx,ty,tz,qw,qx,qy,qz]`, placement status | `read_product_structure` | candidate |
| `geometry` | mesh invariant block, face-group count by fitted surface family with RMS/max residuals, closed shell | `export_mesh_with_faces` + `fit_all_faces` | candidate |
| `exact_step` | `valid` or the named `refusal` (only with `exact=True`) | `exact_step_emitter.emit_exact_step` | candidate |
| `known_unknowns` | the dictionary's negative/unknown layers + byte accounting (header, tail catalog, trailer, unaccounted fraction) | `docs/format/dictionary.json` + H1 byte laws | confirmed (accounting) |
| `errors`, `absent` | guarded decoder failures, and the reason for every null section | the describer | — |

The three honesty rules the schema enforces:

1. **absent = null with a reason**: `bbox`, `volume`, `area`, `geometry`
   and `exact_step` are nullable, and every null has an entry in
   `absent` naming why (mesh disabled, mesh export refused, exact not
   requested, ...).
2. **never invent semantics**: a feature type has no decoded meaning, a
   parameter has no decoded unit or owning feature, and a constraint has
   no decoded operands. These are not empty strings: they are null (or
   empty operands) with the dictionary entry that makes them a negative.
3. **poses are never guessed**: an instance whose placement record was
   not bound is relabelled `undecodable` with a null pose, never
   `placed` at the origin (the anti-masking rule measured on the product
   fixtures).

Inventory lists are capped at 1000 items per section; `total` always
reports the full count and `truncated` says items were dropped. The
`to_prompt(description, max_tokens=1024)` rendering is deterministic
(stable order, confidence markers, known unknowns last) and shrinks its
inventory caps along a fixed ladder until the documented one-token-per-
four-characters budget fits.

## 2. Evaluation on the dev sample

All numbers in this section are rows of
`docs/evidence/data/describe-summary.csv`, recomputed from
`describe-coverage.csv` by the checker.

| Measurement | Value |
| :--- | ---: |
| Files described (coverage rows, all `split == "dev"`) | 330 |
| Successful descriptions (`ok=1`) | 327 |
| Classified failures (`ok=0`) | 3 |
| Sections populated: features / parameters / constraints / instances | 0.755352 / 0.262997 / 0.021407 / 0.058104 |
| Sections populated: bbox / mesh / geometry / known unknowns | 0.831804 / 0.831804 / 0.831804 / 1.000000 |
| Exact STEP section populated | 0.000000 (the run uses `exact=False` by design; the arm is exercised by `tests/test_describe.py` on synthetic input) |
| Runtime median / p95 / max (s) | 0.578615 / 25.066200 / 120.137505 |
| Median feature / parameter / constraint / instance count | 5.000000 / 0.000000 / 0.000000 / 0.000000 |
| Median face groups | 15.000000 |
| Median known-unknown byte fraction | 0.929355 |
| Error taxonomy | `timeout` 2, `not-a-catia-container` 1 |

Reading the table honestly:

- The **known-unknown byte fraction** is high by construction: the
  decoded outer structures (header, tail catalog, trailer) are a small
  fraction of a CATIA file, and the bulk is the record-structured but
  undecoded stream territory the dictionary records as
  `unnamed_stream_bulk`. The describer reports that fraction instead of
  implying the file is understood.
- The **features/parameters rates** are population rates over successful
  rows: most CATParts carry framed names, but only a minority carry
  fe-marked parameter values (the dyn-14 evidence family records the
  value sites on a minority of dev parts), so a parameter rate well below
  the feature rate is the expected shape, not a defect.
- **Constraints** are assembly vocabulary: a part has none by decode (the
  sketch constraint layer is a documented negative), so the rate is
  driven by the 30 product rows.
- **Instances** are non-zero on products only.
- The **`exact_step` rate is 0** because the evaluation runs with
  `exact=False`; the CLI flag is `--exact`.
- The two **timeouts** are the per-file 120 s wall cap on very large parts:
  the describer is honest about not finishing rather than reporting a
  partial document. The one **`not-a-catia-container`** file is a manifest
  misfit: its magic is `# CATIA `, not the V5 `V5_CFV2` header, so it is
  refused before any decoder reads it.

## 3. Worked examples (derived text only)

### Example 1 — a part (`99ea903ca869cf9e`, `sample/CAAElecHarnessItf.edu/.../PN-15122000-1615.CATPart`)

The text is `to_prompt(describe(path), max_tokens=400)` verbatim (markers:
`[!]` confirmed, `[?]` candidate, `[~]` inference, `[=]` assumption,
`[x]` negative/unknown):

```text
CATPart /home/alan/dev/catpart-corpus/corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiBranchableSample/PN-15122000-1615.CATPart size=271529B kind=part[!] version=V5R20SP2HF0
units length=mm[=] angle=degrees[?]
bbox [0, -10, -10]..[16, 10, 12] mm
area=2455.1 mm2 volume=3471.32 mm3[?]
features 9[!]: Axis x1, Circle x1, Curve x1, EdgeFillet x1, Line x1, Pad x1, Pocket x1, Point x1, Sketch x1 | Sketch Circle Pad Axis1 Pocket EdgeFillet Point Line Curve
parameters 3: viewAngle=13.5(angle)[?], focus=1464.09(unit?)[?], zoom=0.00284498(unit?)[?]
constraints 0: none decoded (operands_known=false)
instances 0: no assembly instances
geometry: 63 face groups (CYLINDRICAL_SURFACE x27, PLANE x34, TOROIDAL_SURFACE x2) closed-shell=yes | fit CYLINDRICAL_SURFACE rms<=4.91e-07mm; PLANE rms<=0mm; TOROIDAL_SURFACE rms<=1.29e-07mm
exact step: null (exact=False: exact STEP status not requested)
known unknowns 14 (undecoded byte fraction 0.957): feature_dependency_graph[x], angle_units[?], constraint_target_ids[x], feature_type_semantics[?], catcgrcont[x], constraints[x], facet_open_families[?], offset_constraint_distance[x], osmx_header[?], spec_tree_structure[x], tail_open_fields[?], u32le_subformat[?], unit_system[x], unnamed_stream_bulk[?]
markers: [!] confirmed [?] candidate [~] inference [=] assumption [x] negative/unknown
```

Every reading carries its label: the feature names are confirmed framed
names, the parameter values are candidate decodes with at most an
inference for the unit family (`viewAngle` → angle), the face families are
fitted surfaces with their residuals, and the known unknowns close the
text instead of being omitted.

### Example 2 — a product (`5bb2bd97e204f7f9`, `CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_10-05-26.CATProduct`)

```text
CATProduct SP02_ALPHA_10-05-26.CATProduct size=678014B kind=product[!] version=V5R19SP0HF0
units length=mm[=] angle=degrees[?]
bbox: null (mesh export refused (see errors))
features 2[!]: Offset x2 | Offset Offset
parameters 0: none decoded
constraints 3: Fix.651(Fix, operands unknown), Fixe.1(Fixe, operands unknown), Angle.16(Angle, operands unknown)
instances 13: SEPA_ALPHA.1->SEPA_ALPHA pose=undecodable (undecodable); 2CBH33020-0001.9->2CBH33020-0001 pose=undecodable (undecodable); M87C55334002.1->M87C55334002 pose=undecodable (undecodable); SP02_ALPHA_TUBE.1->SP02_ALPHA_TUBE pose=undecodable (undecodable); SP02_ALPHA_BLOC_ELEC.1->SP02_ALPHA_BLOC_ELEC pose=undecodable (undecodable); SP02_ALPHA_BLOC_PARACHUTE.1->SP02_ALPHA_BLOC_PARACHUTE pose=undecodable (undecodable); SP02_ALPHA_AF_BLOC.1->SP02_ALPHA_AF_BLOC pose=undecodable (undecodable); SP02_ALPHA_BLOC_PROPU.1->SP02_ALPHA_BLOC_PROPU pose=undecodable (undecodable); ...
geometry: null (mesh export refused (see errors))
exact step: null (exact=False: exact STEP status not requested)
known unknowns 14 (undecoded byte fraction 0.986): feature_dependency_graph[x], angle_units[?], constraint_target_ids[x], feature_type_semantics[?], catcgrcont[x], constraints[x], facet_open_families[?], offset_constraint_distance[x], osmx_header[?], spec_tree_structure[x], tail_open_fields[?], u32le_subformat[?], unit_system[x], unnamed_stream_bulk[?]
markers: [!] confirmed [?] candidate [~] inference [=] assumption [x] negative/unknown
```

The product shows the intended honesty: instances and constraint names
are listed, but no pose is claimed when the placement record did not bind
(`pose=undecodable`, never an origin pose), and the constraint operands
stay unknown.  The full JSON additionally records, per instance, the
`pose_reason` and, in `warnings`, that the product walker's own
placed/identity/undecodable labels were not trusted where they
contradicted the poses.

## 4. Honest negatives

What the description deliberately does **not** claim, with the dictionary
entry that makes it a negative:

1. **Feature dependency graph** (`feature_dependency_graph`, negative):
   no feature-instance→feature-instance edge was recovered, so an AI
   sees the feature names but not the order that built them.
2. **Feature type semantics** (`feature_type_semantics`, unknown): the
   type vocabulary is measured; which parameters or geometry each type
   owns is not.
3. **Constraint target ids** (`constraint_target_ids`, negative): the
   instances a constraint relates are not identified by an id token, so
   constraints carry names only.
4. **Unit system** (`unit_system`, negative): millimetres are an
   assumption; angles are degrees by the dyn-21 decision (candidate, with
   an ambiguous name left open).
5. **Parameter owner** (`feature_dependency_graph`): no parameter is
   linked to its feature.
6. **Product geometry**: a `.CATProduct` is a structure pool, not a
   geometry store; its mesh sections stay null with the export refusal as
   the reason, and the instances carry the poses (or say they could not).

**Which missing layers hurt most for AI use** (in order):

1. the feature dependency graph and per-type semantics — without them an
   AI can list a history but cannot reason about what depends on what,
   which is exactly what "modify this design" needs;
2. constraint operands and the parameter→feature join — editing intent
   (change this hole's diameter) needs the link from a value to the
   feature that owns it;
3. the unit system — a modify/create loop must not silently treat a
   number as millimetres when the file never said so;
4. the undecoded stream bulk — the largest byte share (see the median
   known-unknown byte fraction above), but the least blocking for
   high-level comparison, since the decoded sections already name the
   features, parameters and instances.

## 5. Reproducing

```bash
# one chunk of the seeded sample (repeat with --resume for the rest)
ulimit -Sv 4000000
.venv/bin/python scripts/triage/eval_describe.py \
    --corpus-root /path/to/corpus --resume --max-new 40 --batch 5
# the gate over the committed CSVs
.venv/bin/python scripts/triage/check_describe_csvs.py
```

The sample is deterministic (`random.Random(f"{seed}:{kind}")` over
manifest rows sorted by path), so a rerun describes the same files; the
runtime columns are the only machine-dependent measurements.
