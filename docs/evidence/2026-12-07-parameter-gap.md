# Evidence: parameter-coverage gap — why parts with a spec tree decode no parameter values (dyn-43, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE (diagnostic). The gap population is classified over the
whole dev corpus; the dominant class is a writer-era change in how
parameter names are stored, and **no decoder extension meets the adoption
bar** (no variant is walk-exact on >= 10 parts), so `spec_tree.py` and its
Rust twin are unchanged.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv`
(`split == "dev"`, `kind == "part"`: 1,381 parts). The held-out splits are
never opened.
**Method**: `scripts/triage/diag_parameter_gap.py` -- one corpus file at a
time, manifest order, no randomness, a 120 s wall cap per part, run under
`ulimit -Sv 4000000`; the dyn-14 framing and value-site rules are reused by
import, never forked.
**Data**: `parameter-gap-per-part.csv` (one row per dev part),
`parameter-gap-classes.csv` (every aggregate), `parameter-gap-version-matrix.csv`
(version x has-parameters). Every prose number below is a row of those files,
a sum of rows, or arithmetic on rows; `scripts/triage/check_parameter_gap_csvs.py`
recomputes the aggregates from the per-part rows.

Labels: **confirmed** = byte-measured law at >= 0.98 or a hard invariant;
**candidate** = measured below the bar or a plausible decode; **inference**
= interpretation of measured bytes; **negative** = measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Dev parts scanned | **1,381** |
| Parts with feature-instance names | **1,050** (1,381 - 331 `no-feature-records`) |
| Parts with >= 1 decoded parameter value | **344** |
| **Gap population** (feature names, no decoded value) | **706** |
| ... parameter names in serialized name runs, no inline `fe` record | **671** |
| ... `fe`-marked names but no value decoded | **34** |
| ... neither a marker nor the parameter vocabulary | **1** |
| Parameter-vocabulary names inside serialized name runs (gap) | **11,540** on **681/706** parts |
| Parts whose only decoded values are camera values | **141/344** |
| Parts with a solid-design feature history (gap) | **678/706** |
| Parts that export a mesh (gap) | **695/706** |

The one-sentence state: **of the 706 dev parts that carry feature records but
no decoded parameter value, 671 carry the parameter names in serialized
name runs of the modern writer instead of the inline `fe <name> ... e6
<f64>` record family the decoder reads, 34 have `fe`-marked names whose
records are a mix of families with no walk-exact variant, and exactly 1 has
no parameter name at all; the gap is a storage-layout gap, not an absence of
parameters or a window/encoding limit.**

---

## 2. Population and the per-part classes

One part is in the gap population when it has at least one feature-instance
name and zero decoded parameter value sites. Each part gets exactly one
class; the classes are exhaustive and disjoint (`parameter-gap-classes.csv`,
dimension `gap-class`):

| class | parts | representative | reading |
| :--- | ---: | :--- | :--- |
| `has-parameters` | 344 | `9b8fc438a6cc29b9` `CAAAerospaceSheetMetal.edu/Data.d/Joggle/CAATestCreateJoggle.CATPart` | at least one inline value record decoded |
| `no-feature-records` | 331 | `ef61cfc2c32c4be4` `01_Documentation/Hitbox_CatiaAssemblyPreview/Base.CATPart` | no feature-instance name (outside the gap question) |
| **`names-no-inline-record`** | **671** | `c874ea53cc986242` `01_Documentation/Hitbox_CatiaAssemblyPreview/Hitbox_ControlBoardCase.CATPart` | parameter-vocabulary names framed, never `fe`-marked |
| `fe-no-value-mixed` | 25 | `9834c4650301c4c2` `CAAxPDMInterfaces.edu/InputData/SendTo/Part1.CATPart` | `fe`-marked names, no value, several record families |
| `fe-no-value-blob` | 8 | `c7697f19d64350e8` `diseño_3d/cachete/cachete_palanca_superior.CATPart` | `fe`-marked name followed by opaque payload |
| `fe-no-value-no-record` | 1 | `e75e6198e0232f16` `CATIA/CATIA_vol/SP02_ALPHA/SP-02_ALPHA_Loquet-Pro54.CATPart` | `fe`-marked name, no following tag |
| `no-parameter-names` | 1 | `ae857334925ee3b7` `CATIA/CATIA_vol/Composants_Generiques/RunCam Thumb Pro V2.CATPart` | neither marker nor vocabulary |

The gap population is the last five classes: 671 + 25 + 8 + 1 + 1 = **706**.
So 705 of the 706 carry a parameter signal (a vocabulary name or an `fe`
marker); exactly one carries none.

A decoded "parameter value" is not necessarily a modelling parameter: the
camera/view triple `viewAngle`/`focus`/`zoom` decodes in almost every part
that has a camera record. The split (dimension `value-kind`) is
**camera-only 141/344** and **has a non-camera value 203/344** -- so the
344 "parameter parts" overstate modelling-parameter coverage by the
camera-only 141.

---

## 3. The six hypotheses

### (a) CATIA version differences in the record layout

**Supported as the dominant correlate, with a named confound.** The version
x has-parameters matrix (`parameter-gap-version-matrix.csv`) shows the
inline value family is essentially universal before R18 and essentially
absent after it:

| version | parts | with parameters | parameter rate | with a non-camera value |
| :--- | ---: | ---: | ---: | ---: |
| V5R10 | 39 | 39 | 1.000000 | 30 |
| V5R13 | 49 | 46 | 0.938776 | 36 |
| V5R16SP4HF0 | 37 | 37 | 1.000000 | 1 |
| V5R17SP2HF0 | 9 | 0 | 0.000000 | 0 |
| V5R18SP0HF0 | 19 | 0 | 0.000000 | 0 |
| V5R19SP0HF0 | 473 | 0 | 0.000000 | 0 |
| V5R19SP5HF0 | 68 | 19 | 0.279412 | 0 |
| V5R20SP0HF0 | 120 | 0 | 0.000000 | 0 |
| V5R21SP0HF0 | 232 | 10 | 0.043103 | 0 |
| V5R23SP0HF0 | 5 | 3 | 0.600000 | 0 |
| unknown | 62 | 37 | 0.596774 | 32 |

Reading it honestly: the R19/R20 bulk is 0, and every parameter-bearing part
in R19SP5/R20SP2/R21SP0/R23SP0 has `parts_with_non_camera_values = 0` -- the
surviving inline values there are camera values only. The version is
confounded with corpus source (the pre-R18 population is largely the CAA
sample fixtures), so this is a **candidate** correlation, not a causal proof;
but it is the only hypothesis that predicts the sharp era boundary and the
camera-only residue at once.

### (b) The parts truly have no parametric parameters

**Largely refuted.** Only **1/706** gap parts has no parameter name at all
(`no-parameter-names`). The rest carry the vocabulary. The parts are also
real models, not dumb solids: **678/706** have a solid-design feature type
(Pad/Pocket/Sketch/Hole/EdgeFillet/...; dimension `solid-design`) and
**695/706** export a mesh (dimension `mesh-export`: 695 `ok`, 10
`ExportError`, 1 `timeout`). A dumb imported solid is a possible reading for
the single `no-parameter-names` part, not for the class.

### (c) The parameters live in another container/stream family

**Supported as the mechanism of the dominant class.** **681/706** gap parts
contain parameter-vocabulary names inside serialized name runs (dimension
`name-runs`: 11,540 hits; for comparison 102/344 parameter parts have such
runs, 1,687 hits). A run is the writer's back-to-back `<len+1> <name>` chain;
in the dominant class the names appear there and never with the `fe` marker
(`vocab_fe_hits = 0` in the `names-no-inline-record` detail).

Container presence differs between the groups (dimension `container`), but
the differential is confounded with the version skew: `CATStdCont` is in
677/706 gap parts vs 170/344 parameter parts, `CameraStartupContainer` in
443/706 vs 322/344, `CATTTRSCont` in 27/706 vs 124/344 and `CATTmpFeatCont`
in 29/706 vs 116/344. No container is exclusive to one group in a way that
would name the value store, so the container table is recorded as a lead,
not as the answer.

### (d) Different value encodings (f32, integers, units, slot widths)

**Refuted as a coherent alternative.** Of the 34 `fe-no-value` parts, the
non-value sites split as (dimension `site-variant-gap`): `no-record` 26
parts / 1,230 sites, `other-tag` 24 / 116, `blob` 24 / 59,
`encoding-variant` 12 / 50, `beyond-window` 10 / 13. There is **no part whose
non-value sites are all one variant**: every `fe-no-value` part is a mix or
a blob/no-record family, so no f32/int/zero reading walks a part exactly.
The encoding kinds also appear scattered in parts that already decode
values (`site-variant-param`: `encoding-variant` 188 parts / 698 sites),
which is what incidental bytes in unrelated records look like. The `f32`
kind occurs in 7 parts over 14 sites -- far below the bar, and a f32 value
would have to coexist with the f64 family in the same record stream.

### (e) Compressed or offset data

**No evidence.** The fixed-sample file entropy (dimension `file-entropy`) is
median **5.806154** on the 706 gap parts and **5.327340** on the 344
parameter parts -- both well below the ~8 bits/byte of compressed data. The
record-window entropies (dimension `entropy`) are **3.251629** (median of
part medians for `fe` segments without a value, n = 382) and **2.947703**
(value prefixes, n = 344): the records are sparse structured bytes, not a
compressed payload. Honest limit: entropy cannot prove a region is not
compressed, and short segments cap the attainable entropy; the measurement
only fails to find the signature.

### (f) Decoder window limits (the 32-byte value window, chunking, size caps)

**Refuted as the explanation of the gap.** `scan_spec_tree` has no chunking
or size cap -- it scans the whole buffer; its only limit is
`VALUE_WINDOW = 32`. In the gap population, a plausible `e6` f64 beyond the
window but before the next name occurs in **10 parts / 13 sites** (dimension
`site-variant-gap`), and no part is walk-exact (each of those parts carries
between 35 and 78 `no-record` sites). The control is decisive: `beyond-window` also
occurs in **135/344** parameter parts (259 sites) where the decoder already
found values -- a plausible `e6` f64 just past 32 bytes is common incidental
structure, so widening the window would import false positives rather than
recover parameters.

---

## 4. The largest decoder-gap class: `names-no-inline-record` (671 parts)

The parameter names are present as framed names (11,540 vocabulary hits in
runs over 681 parts) but the byte two before each name is never `fe`, so the
committed marker law finds no parameter item. The names sit in serialized
runs, e.g. the camera names are written back to back and followed by a typed
value block.

**Grammar evidence** (from the `gap-class` row detail of
`parameter-gap-classes.csv`, representative `c874ea53cc986242`; 48 bytes,
non-identifying: binary boundary bytes only, the names are not printed):

```
before: 78 05 74 79 70 65 09 24 4f 53 4d 5f 58 74 73 0a
run:    <3 framed names>   (parameter-vocabulary names)
after:  05 4e 61 6d 65 4e 11 00 00 00 44 41 53 53 41 55
        4c 54 2d 53 59 53 54 45 4d 45 53 05 00 00 00 43
```

The run is the `<len+1> <name>` chain (`0a` = length of the first name + 1);
the continuation reads as a second string form: a tag byte `4e` then a u32
length (17) matching the 17 following bytes. That is the
measured shape: a name list, then a typed payload -- not a name/value record
per name.

**Next experiment (X-01), concrete and fail-closed**: on the 40 smallest
`names-no-inline-record` parts, walk each run as `<u8 L> name` items and the
continuation as `<u32 L> payload` items, requiring the walk to consume the
region exactly up to the next framed record (every tag known, no leftover
byte, no re-sync). Acceptance: >= 10 parts walk exactly; then for runs
containing `viewAngle`/`focus`/`zoom` require the following value block to
yield exactly three positive f64 values with `viewAngle < 90` (the camera
control), and for runs containing `Hole_Diameter`/`Prism_EndLimit_Length`
apply the dyn-21 bbox oracle. Emit nothing unless the walk and the count
match -- no window, envelope or marker is relaxed.

---

## 5. Decoder-extension decision

**No extension.** The adoption bar was a variant walk-exact on >= 10 parts
with controls. The measured variants are: `beyond-window` (10 gap parts but
13 sites, no part walk-exact), `encoding-variant` (12 parts / 50 sites, no
part walk-exact), `other-tag` (24 / 116), `blob` (24 / 59), `no-record`
(26 / 1,230). None qualifies, and the dominant class needs a new grammar
(name-run walk), not a widening of the existing one.

Consequences (all negative, recorded): `src/catpart/parametric/spec_tree.py`
and `port/src/parametric/spec_tree.rs` are unchanged; no Python/Rust parity
fixture was added; `docs/format/dictionary.json` is unchanged (no decoder law
changed), so `DICTIONARY.md` and `dictionary-coverage.csv` are not
regenerated; and the 80-part no-regression run is not applicable because no
previously decoded item can change.

---

## 6. Honest negatives

- No walk-exact variant exists in the gap population, for any candidate
  encoding or window rule.
- The version correlation is confounded with corpus source; no single dev
  part is a controlled version experiment.
- No container is exclusive to the gap or to the parameter group; the
  container table is a lead only.
- Entropy does not prove the absence of compression; it only finds no
  compressed-region signature.
- 10 gap parts do not export a mesh (10 `ExportError`, 1 `timeout`), so for
  them "the part has geometry" is unverified.
- 141/344 parameter parts decode camera values only: the "parameter rate" is
  an upper bound on modelling-parameter coverage, not a measure of it.
- The Rust port was not exercised: no decoder change.

---

## 7. Ranked next experiments

1. **X-01 (above)** -- walk the name-run grammar and bind typed values; it
   targets 671 parts and has a semantic control (camera) and a geometric
   oracle (bbox).
2. **X-02** -- the `fe-no-value` record families: on the 26 parts whose
   non-value sites are `no-record`, classify the record headers (the measured
   `80 <u16> 00 00 e8 <u8> 07 01` skeleton is a pointer record, not a value
   record) and test whether the same `e8` id appears at a value record
   elsewhere. Reopen criterion: >= 10 parts with one-to-one id binding.
3. **X-03** -- the container lead: compare `CATStdCont` and
   `CameraStartupContainer` presence within one version (R19SP0) so the
   version skew is removed; if a container still separates the groups, decode
   its payload with the existing container tools.

---

## 8. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| G-01 | the gap is the dominant parameter outcome | 706 of 1,050 feature parts have no value | confirmed |
| G-02 | the dominant gap class keeps parameter names without inline records | 671/706 | confirmed |
| G-03 | gap parts carry parameter names in serialized runs | 681/706 parts, 11,540 hits | confirmed |
| G-04 | the inline value family is a pre-R18 writer family | R19SP0 0/473, R20SP0 0/120 vs V5R10 39/39 | candidate |
| G-05 | modern inline values are camera-only | 141/344 parameter parts are camera-only; R19SP5/R20SP2/R21SP0/R23SP0 parameter parts have 0 non-camera values | candidate |
| G-06 | the parts are not dumb solids | 678/706 have a solid-design feature, 695/706 export a mesh | confirmed |
| G-07 | a window/encoding variant recovers the values | 0 walk-exact parts | negative |
| G-08 | compressed data hides the values | no compressed-region signature (entropy 5.806154 vs 5.327340) | negative |
| G-09 | a container family carries the values | no exclusive container | undecided (lead) |

---

## 9. Files

- `scripts/triage/diag_parameter_gap.py` -- the probe.
- `scripts/triage/check_parameter_gap_csvs.py` -- the CSV gate.
- `tests/test_parameter_gap_csvs.py` -- 6 corpus-free tests (clean trio +
  one corruption per guarded property).
- `docs/evidence/data/parameter-gap-per-part.csv` -- one row per dev part.
- `docs/evidence/data/parameter-gap-classes.csv` -- every aggregate
  (`gap-class`, `site-outcome`, `site-variant-gap`, `site-variant-param`,
  `container`, `feature-type`, `mesh-export`, `name-runs`, `value-kind`,
  `file-entropy`, `entropy`, `solid-design`).
- `docs/evidence/data/parameter-gap-version-matrix.csv` -- version x
  has-parameters.

## 10. Reproduction

```bash
ulimit -Sv 4000000
.venv/bin/python -I scripts/triage/diag_parameter_gap.py
.venv/bin/python scripts/triage/check_parameter_gap_csvs.py
.venv/bin/python -m pytest -q tests/test_parameter_gap_csvs.py
```

Deterministic: manifest order, no randomness, one file at a time. The
per-part runtimes are the only machine-dependent column.
