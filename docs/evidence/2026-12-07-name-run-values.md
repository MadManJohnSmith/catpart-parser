# Evidence: name-run value grammar — where the modern writer puts parameter values (dyn-44, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE (diagnostic). A value-record family exists beside the
name pools and is semantically verified for the camera attributes, but the
name binding for modelling parameters is **not decodable**: the bbox oracle
cannot discriminate the candidate id bases and no variant is walk-exact.
**No decoder extension**: `src/catpart/parametric/spec_tree.py` and the Rust
twin are unchanged, no parity fixture was added and the format dictionary is
unchanged.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv`
(`split == "dev"`, `kind == "part"`: 1,381 parts). The held-out splits are
never opened.
**Method**: `scripts/triage/diag_name_run_values.py` -- one corpus file at a
time, manifest order, no randomness, a 120 s wall cap per part, run in chunks
of 40 under `ulimit -Sv 4000000`; the baseline value sites are the committed
decoder's (`scan_spec_tree`; this ticket changes nothing there, and the run is
on the rebased tree that includes dyn-42's widened framing F-03).
**Data**: `name-run-values-per-part.csv` (one wide row per dev part),
`name-run-values-candidates.csv` (every aggregate), and
`name-run-values-before-after.csv` (per-part baseline vs candidate, never
adopted). Every prose number below is a row of those files, a sum of rows, or
arithmetic on rows; `scripts/triage/check_name_run_values_csvs.py`
recomputes the aggregates from the per-part rows.

Labels: **confirmed** = byte-measured law at >= 0.98 or a hard invariant;
**candidate** = measured below the bar or a plausible decode; **inference**
= interpretation of measured bytes; **negative** = measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Dev parts scanned | **1,381** |
| Anchored string tables | **2,254** |
| Largest table (entries) | **865** |
| Parameter-vocabulary names inside name runs | **13,446** on **827** parts |
| Baseline parameter value sites (decoder unchanged) | **2,269** on **344** parts |
| ... non-camera baseline sites | **1,327** |
| `fe <id> ... e8 <u16> 37 e6 <f64>` value-record sites | **2,786** on **463** parts |
| ... name resolved at base `0x35`, dimensional names | **331** |
| ... bbox fits / violates | **280 / 51** |
| ... the same at base `0x34` (control) | fit **615** / violate **30** of 645 |
| ... the same at base `0x36` (control) | fit **86** / violate **20** of 106 |
| ... shuffled-name control | fit **115** of 155 |
| Camera control (ids `3d`/`3e`/`3f` = viewAngle/focus/zoom) | **1,149 / 1,191** sites on 397 parts |
| `32 <idx> 87 e6 <f64>` | **12,499** sites, **0** dimensional |
| `32 <idx> d4 <u8> e8 c0 07 37 e6 <f64>` | **6** sites, **2** dimensional, **2** fit |
| `32 <idx> ea <u32> 80 <u16> <u16>` links | **75,440** on **430** parts |
| Loose `32 <idx> ... e6 <f64>` window | **592** dimensional, **245** fit, **347** violate |
| Fixed-offset width sweep (7 widths x 9 offsets) | **44,667** sites, **252** dimensional, **93** fit, **159** violate |
| Adopted decoder change | **none** |

The one-sentence state: **the name runs are length-prefixed string pools (not
a per-name value list); the record stream binds values to names through a
typed token family, and the only family whose name binding can be checked
semantically is the camera one (1,149/1,191 values inside the measured camera
ranges); for modelling parameters the bbox oracle is too weak to pin the id
base (base `0x35` fits 280/331 while the `0x34` control fits 615/645), so no
grammar is adopted and the decoder output is unchanged.**

---

## 2. The name runs are string pools (confirmed shape)

A run is the writer's back-to-back framed names. Walking one as
``<u8 L> <L-1 bytes>`` (with ``0x00`` escaping to ``<u32 L>``) consumes the
region exactly and yields a table of names, formulas and user strings.
Excerpt of a table (51 bytes, binary bytes only, no corpus names printed):

```
13 45 78 74 65 72 6e 61 6c 50 61 72 74 49 6e 70 75 74 73 10 5f 55 70 64 61 74 65
52 65 67 69 73 74 65 72 10 53 68 6f 77 4e 6f 53 68 6f 77 53 74 61 6d 70
```

`0x13` is followed by 18 bytes, `0x10` by 15, `0x10` by 15: ``L`` counts the
length byte itself. The walk does not stop at names: a `0x00` escape opens a
u32-length entry (formulas, e.g. a 65-byte expression), and the pool ends at
a trailer whose strings are u32-length prefixed (45 bytes):

```
4e 11 00 00 00 44 41 53 53 41 55 4c 54 2d 53 59 53 54 45 4d 45 53 05 00 00 00
43 41 54 49 41 06 00 00 00 30 34 31 38 30 33 50 00 00 00
```

Reading: a `4e` byte, then u32 length 17 + "DASSAULT-SYSTEMES", u32 5 +
"CATIA", u32 6 + "041803", then `50 00 00 00`. So the continuation switches
from u8-length to u32-length strings -- it is a typed object stream, not a
name/value record per name.

Honest limit: the walk stops at the first non-printable entry, so a table's
binary tail is not counted; an index into the tail is rejected (undercount,
never a false name).

---

## 3. The reference stream: `32 <u32>` plus typed continuations

The `32 <u32>` token addresses a table position (dyn-20, confirmed). Its
continuation is a type token, and the continuation decides whether a value
is present:

| continuation | sites (dev) | reading |
| :--- | ---: | :--- |
| `87 e6 <f64>` | **12,499** | an inline double, but **0** of its names are dimensional |
| `d4 <u8> e8 c0 07 37 e6 <f64>` | **6** | an inline double, **2** dimensional, **2** fit |
| `ea <u32> 80 <u16> <u16>` | **75,440** | a link to another dictionary name (owner/type), not a value |
| any `e6 <f64>` within 24 B | **592** | loose window: **347** violate the bbox |

The dominant continuation for dimensional names is the **link**, e.g. a
length parameter referencing its sketch (25 bytes):

```
32 1f 01 00 00 32 1f 01 00 00 ea 81 00 00 00 80 f1 c1 5c 51 00 82 80
```

Two references to the same name index, then `ea <u32>` (another dictionary
index), then an `80 <u16> <u16>` pointer record. The value is not beside the
name: it has to live on the owner object. That is the "values on the feature
record" hypothesis, and it is the one still open (a link target is not a
value).

The loose-window row is the negative control for "just take the next
double": 347 of 592 candidate values violate the bbox relation of their
name, which is what incidental bytes look like. The fixed-offset width
sweep (u8/u16/u32/f32/f64 little- and big-endian at offsets 0..8 after the
last vocabulary name of a run) is the same story: 252 dimensional readings,
93 fit and 159 violate -- a fit rate of 36.90 %, no better than the loose
window's 41.39 %. **No width at any fixed offset carries the value.**

---

## 4. The id stream: `fe <id>` value records

The second value family is `fe <u8 id> <u8 class> e8 <u16 attr> 37 e6 <f64>`
(16 bytes). It is exact as a byte pattern and occurs **2,786** times on
**463** parts. The camera control is the one place where the id -> name
binding can be verified independently of the bbox: the camera pool lists
``type, viewAngle, focus, zoom`` back to back, the records carry the
consecutive ids `0x3d`, `0x3e`, `0x3f`, and the values must lie in the
dyn-14 measured ranges. Excerpt (16 bytes):

```
fe 3d a0 e8 c0 07 37 e6 00 00 00 c0 ff ff 2a 40
```

Measured: **1,149 of 1,191** camera-id values (96.47 %) fall inside the
ranges on **397** parts. That is a real semantic hit, not a bbox tautology --
and it is camera-only.

For modelling parameters the id is mapped into the main table as
``name = table[id - 0x35]`` (the base the camera anchor gives). The bbox
agreement is **not** evidence for it:

| name rule | dimensional | bbox fits | bbox violates | fit rate |
| :--- | ---: | ---: | ---: | ---: |
| base `0x35` (candidate) | 331 | 280 | 51 | 84.59 % |
| base `0x34` (control) | 645 | 615 | 30 | 95.35 % |
| base `0x36` (control) | 106 | 86 | 20 | 81.13 % |
| shuffled name (control) | 155 | 115 | -- | 74.19 % |

The `0x34` shift fits **more** values than the candidate base, so the oracle
does not select the base: the dictionary is dense with related dimensional
names and a one-entry shift lands on an equally plausible neighbour. The
id -> name binding for modelling parameters is therefore **undecided**, and a
"hit" in the candidate family is not a decoded parameter.

Why the base is not global (inference): the same id byte maps to unrelated
table positions in different parts (the table order is per part), so
``id - base`` can only be a per-pool rule, and no anchor but the camera pool
exists. The id space is stable across files at least for the camera ids
(the same three ids verify in 397 parts).

---

## 5. Hypotheses eliminated

| hypothesis | measurement | verdict |
| :--- | :--- | :--- |
| the value is an f64 at a fixed offset after the name run | width sweep: 93 fits / 159 violates of 252 dimensional | negative |
| the value is f32 / u32 / u16 / u8 (LE or BE) at a fixed offset | same sweep, all widths pooled | negative |
| the value is a scaled integer beside the name | same sweep (integer widths) | negative |
| the `32 <u32>` reference is followed by the value | `87 e6` 12,499 sites with 0 dimensional names; loose window 347/592 violate | negative |
| the value is in a separate table indexed by `32 <u32>` | the dominant `32` continuation for dimensional names is `ea <u32>` (75,440 links), not a value slot | negative (no value table found) |
| the value is a f32/f64 at another byte order | sweep includes f32/f64 BE | negative |
| the name run itself stores values per entry | the walk is a pure length-prefixed string pool, no numeric field between entries | negative |
| values live on the feature record | `ea <u32>` link + `80 <u16> <u16>` pointer exists (75,440 links) but the target record is not decoded | undecided (lead) |

---

## 6. Honest negatives

- No walk-exact value grammar: the token stream mixes many typed forms and
  no complete token-length table was established.
- The bbox oracle is a necessary condition only; it cannot pin the id base
  (the `0x34` control fits more values than the candidate `0x35`).
- The camera semantic control is real (1,149/1,191) but covers camera
  attributes only; it does not transfer to modelling parameters.
- 51 of 331 dimensional assignments at base `0x35` violate the bbox -- at
  least those bindings are wrong (or the value is not the named parameter's).
- The main-table walk stops at the binary tail, so references into the tail
  are undercounted.
- The Rust port was not exercised: no decoder change.
- The `fe <id>` family is exact as bytes but its record header semantics
  (`<u8 class>`, `<u16 attr>`) are not decoded; only the value slot is used.

---

## 7. Next experiments

1. **X-01 -- pair records with their pool.** Find the rule that pairs a
   `fe <id>` record with its local attribute pool (e.g. the pool emitted in
   the same stream/container). Acceptance: for every part, the id -> name
   assignment is unique and the camera ids hit their ranges; then re-test the
   modelling ids.
2. **X-02 -- decode the `ea <u32>` indirection.** Follow
   `name -> ea <u32> -> 80 <u16> <u16>` to the owner object and look for a
   value record on the owner. Reopen criterion: >= 10 parts where a
   dimensional name's value is found on its linked owner.
3. **X-03 -- revision pairs.** Where two dev revisions of one part differ in
   a decoded old-writer parameter value, search the modern revision for the
   exact f64 bytes; a found duplicate localizes the modern value store.
4. **X-04 -- the directory map.** Decode the `7c <u8> <u32>` map and the
   `34 <u8 L> <class> <u32>` directory entries to establish stream
   boundaries; then the token grammar can be closed per stream.

---

## 8. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| N-01 | name runs are length-prefixed string pools | walk exact in every probe part; 2,254 tables, largest 865 | confirmed |
| N-02 | `32 <u32>` references address the pools | dyn-20; 75,440 link sites in the dev run | confirmed |
| N-03 | a `fe <id> ... e6 <f64>` value-record family exists | 2,786 sites on 463 parts | confirmed (pattern) |
| N-04 | the camera ids `3d`/`3e`/`3f` are viewAngle/focus/zoom | 1,149/1,191 values in range on 397 parts | confirmed |
| N-05 | `name = table[id - 0x35]` for modelling parameters | 280/331 fits but 615/645 at the `0x34` control | negative (not discriminable) |
| N-06 | a fixed-offset numeric width carries the value | 93/252 fits in the sweep | negative |
| N-07 | the value sits after the `32` reference | 0/12,499 dimensional for `87 e6` | negative |
| N-08 | the value is in a table indexed by `32 <u32>` | no value slot; the continuation is a link | negative |
| N-09 | the value lives on the linked owner record | 75,440 links, target not decoded | undecided (lead) |

---

## 9. Files

- `scripts/triage/diag_name_run_values.py` -- the probe.
- `scripts/triage/check_name_run_values_csvs.py` -- the CSV gate.
- `tests/test_name_run_values_csvs.py` -- 18 corpus-free tests (a clean trio
  plus one corruption per guarded property).
- `docs/evidence/data/name-run-values-per-part.csv` -- one wide row per dev
  part.
- `docs/evidence/data/name-run-values-candidates.csv` -- every aggregate.
- `docs/evidence/data/name-run-values-before-after.csv` -- per-part baseline
  vs measured candidates (`adopted = 0` everywhere).

## 10. Reproduction

```bash
ulimit -Sv 4000000
for i in $(seq 1 40); do
  .venv/bin/python -I scripts/triage/diag_name_run_values.py --limit 40 --resume
done
.venv/bin/python scripts/triage/check_name_run_values_csvs.py
.venv/bin/python -m pytest -q tests/test_name_run_values_csvs.py
```

Deterministic: manifest order, no randomness (the control shuffle is a
splitmix64 of the site offset), one file at a time. The per-part runtimes are
the only machine-dependent column.
