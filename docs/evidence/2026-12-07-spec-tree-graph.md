# Evidence: spec-tree graph — the id roles and the feature dependency (dyn-20, 2026-12-07)

**Date**: 2026-12-07
**Status**: COMPLETE. The record stream is split into a measured layout
taxonomy, the `80 <u16 object> <u16 attr>` pointers are resolved into
definition/reference roles, and the `32 <u32>` token is confirmed as a
reference into the file-wide name dictionary. The feature **dependency
graph is not recoverable** under these models: the dyn-14 negative stands,
with a sharper reopen criterion.
**Scope**: the **dev split only** of `manifests/corpus-manifest.csv` —
**1,381 dev parts** (0 missing on disk; the held-out split is filtered out
before any path is built and is never opened).
**Method**: `scripts/triage/spec_tree_graph.py` (read-only, stdlib, one
corpus file at a time under a 4 GB memory scope, manifest order, no
randomness; deterministic).
**Data**: the four `docs/evidence/data/spec-tree-graph-*.csv` files. Every
number in this note is a row there, a sum of rows, or arithmetic on rows.

Labels: **confirmed** = byte-measured law at >= 0.98 or a hard invariant;
**candidate** = measured below the bar or a plausible decode;
**inference** = interpretation of measured bytes, reasoning shown;
**negative** = measured absence.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Dev parts scanned | 1,381 (`spec-tree-graph-files.csv` rows; 0 missing) |
| Name layouts: dictionary / interleaved / mixed | **1,060 / 289 / 32** |
| Mean adjacency (next name within 2 B) | 0.815 / 0.044 / 0.361 |
| `80 <u16> <u16>` raw occurrences | 15,780,086 |
| … resolved **definitions** (first at a name end, repeated attr) | **34,501** on **21,056** distinct ids |
| … resolved **references** (later occurrence) | **19,689** on **4,737** distinct ids |
| … name-to-name edges (referrer -> defined object) | 4,087 |
| Feature instance names (`Pad.1`, `Pad1` …) | 1,293 on 736 parts |
| … parts with >= 3 instances | **113** |
| … instances that own a definition | **72** on 33 parts |
| `32 <u32>` in-range name-dictionary refs | **2,091,858** |
| … median top-target lift over the uniform-index null | **30.86** (1,375 files) |
| … refs targeting a feature name / a dotted instance | 11,360 / **2,100** |
| Feature-instance -> feature-instance edges | **0** |
| Parts with a multi-parent instance / a cycle | 0 / 0 (vacuous: no instance edges) |
| Instance-suffix order, first-seen byte order | 137 / 167 sequences (82.0%) |
| Instance-suffix order, definition-derived order | 21 / 25 sequences (84.0%) |
| **Acceptance (literal, §5) pass** | **0 / 113** |
| Acceptance (uniqueness reading) pass | **6 / 113 = 5.3%** vs the 90% bar |
| Revision pairs with a feature added/removed | 82 |
| … pairs where a pointer id appears / disappears | 3 (7 ids) / 1 (4 ids) |
| … added features that own a new definition or have a parent ref | **0 / 0** |

The one-sentence state: **the parametric stream is a dictionary-layout
object stream on 1,060 parts and an interleaved record stream on 289; the
`80` pointer roles and the `32` dictionary references are confirmed, but no
feature-to-feature dependency is expressed through either, so the
parent/child graph stays a documented negative.**

---

## 2. Two layouts of the same names (confirmed)

The framed names are not always interleaved with their records. Measured
by the fraction of names immediately followed by another framed name
(`adjacency` in `spec-tree-graph-files.csv`):

| Layout | Parts | Mean adjacency | What it is |
| :--- | ---: | ---: | :--- |
| `table` | 1,060 | 0.815 | names form a contiguous dictionary; records sit elsewhere in the stream |
| `interleaved` | 289 | 0.044 | a name is followed by its record bytes, then the next name |
| `mixed` | 32 | 0.361 | both regions in one file |

This split explains the dyn-14 id census: its window ("64 B after a name,
before the next name") is 1 byte wide inside a dictionary, so the census
mostly counted tokens in interleaved files. The layout is a per-file
property recorded for every part, so every later rate can be read per
layout.

---

## 3. The pointer record and its roles (candidate model, confirmed split)

The repeated record form is

```
80 <u16 object> <u16 attr> [ e8 <u16 class> 01 | ... ]
```

A raw `80 <u16>` is far too common inside float payload, so an attr is kept
only when its suffix repeats at least 5 times in the file
(`MIN_ATTR_COUNT`); the raw count 15,780,086 collapses to the record
occurrences. The roles are then assigned by position:

- **definition**: the first occurrence of an object id starting exactly at
  a framed name's end (the name owns the id);
- **reference**: every later occurrence of a defined id.

Measured: **34,501 definitions** (21,056 distinct ids) and **19,689
references** (4,737 distinct ids) corpus-wide
(`spec-tree-graph-tokens.csv` rows `80-pointer`). Two readings:

- **Confirmed (role split)**: the same id recurs after its definition, so
  the stream is a real reference graph, not a flat list. On
  `Surface.CATPart` (`a60156f7d34e7cce`) the name `Sketch` defines
  `0x4ad1` at offset 16,392, `Element1` references it at 18,729, and a
  third occurrence at 32,027 sits in an ownerless directory run
  (`--anchor a60156f7d34e7cce`).
- **Candidate (identity)**: 21,056 ids carry 34,501 definitions (1.64
  names per id). The id space is therefore **not** a 1:1 object namespace
  — it is shared between several names, the same multi-owner structure
  dyn-14 measured on the `e8`/`e9` forms (`e8`/`e9` class tokens:
  306,457 occurrences, 24,327 distinct, `spec-tree-graph-tokens.csv` row
  `e8-class`). The `e0` opener is the same kind of closer token
  (`e0 <u16> 36` observed); it is left open here rather than modeled
  without committed data.

---

## 4. The name-dictionary references (confirmed)

In dictionary-layout files the record stream carries `32 <u32le>` tokens
whose value is smaller than the file's framed-name count. Mapping the value
to the name list yields the record vocabulary in order: in
`NOZZLE-150-04.00in.CATPart` the run `32 cb 00 00 00` … `32 d0 00 00 00`
resolves to the consecutive dictionary entries `Direction, SymRel,
_AlgorithmConfiguration, EndLimit, Solid, FirstLimit` (indices 203-208) —
a Pad-like attribute sequence, not a random one.

The mapping is not a coincidence: under a uniform-index null the expected
hits of a name with dictionary frequency `f` is `refs * f / N`; the
observed top target runs at a **median lift of 30.86** over 1,375 files
with references (`name_index_top_lift`). 2,091,858 in-range references are
counted.

- **Confirmed**: `32 <u32>` addresses the framed-name dictionary.
- **Negative**: no dotted feature instance is used as a *record attribute*
  in an owner context. 2,100 of the 11,360 feature-target references point
  at dotted names (`Offset.8`, `Sketch.1`), but every one is ownerless
  (nearest preceding name > 64 B away, a dense index run), so they yield
  no edge; the rest are bare `Point1`/`Point2`/`Axis1` names in the same
  ownerless runs (`name_index_dotted_hits`, `name_index_feature_hits`).
  Feature instances are never referenced the way attributes are.

---

## 5. The graph (negative)

Graph metrics are computed over feature instance nodes from the pointer
edges (`spec-tree-graph-files.csv`; `spec-tree-graph-edges.csv`):

| Measurement | Value |
| :--- | ---: |
| Feature -> feature edges (any types) | 10 (`Axis->Axis` 8, `Curve->Line` 1, `Line->Curve` 1) |
| Feature-instance -> feature-instance edges | **0** |
| Multi-parent instances / cycles | 0 / 0 (vacuous) |
| Attribute -> feature edges | `Sketch` 135, `Pad` 41, `Curve` 25, `Offset` 18, `Axis` 4, `Hole` 4, `Pocket` 3 |

The 4,087 name-to-name edges are dominated by attribute references
(`attr->attr` 3,713; `attr->Sketch` 135; `attr->Pad` 41) and by features
referencing their own attribute sets (`Curve->attr` 50, `Axis->attr` 23,
`Point->attr` 20). The expected profile-consumer pair `Sketch -> Pad` has
**0** edges, and no instance ever references another instance, so the
dyn-14 negative is reproduced on a better model, not overturned.

**Acceptance** (the dyn-20 bar: for >= 90% of parts with >= 3 instances,
acyclic, exactly one parent per instance, derived order matching the
numeric suffixes):

- **literal** (every instance has exactly one parent): **0 / 113**
  (`nodes_one_parent == feature_instances`);
- **uniqueness reading** (no instance with > 1 parent, acyclic, derived
  order comparable and matching): **6 / 113 = 5.3%**, far below 90% (rows
  with `feature_instances >= 3`, `cyclic == no`, `nodes_multi_parent == 0`,
  `derived_comparable > 0`, `derived_matching == derived_comparable`).

The suffix order itself is measured: first-seen byte order matches the
numeric suffixes on 137/167 comparable type sequences (82.0%), and the
definition-derived order on 21/25 (84.0%) — both are candidates, neither
meets the 98% bar (`suffix_comparable`, `suffix_matching`,
`derived_comparable`, `derived_matching`).

---

## 6. Revision pairs (the free experiment, negative)

Adjacent revisions of the same file from the git-history harvest
(`manifests/revision-manifest.csv`) where a framed feature name was added
or removed: **82 pairs** (`spec-tree-graph-revisions.csv`; 78 with an
addition, 9 with a removal, some pairs both). If ids were feature identities, an added
`Pad`/`Rib`/`EdgeFillet` would introduce its id and its parent's reference
to it. Measured instead:

- only **3** pairs gain any pointer id at all (7 ids total) and **1** pair
  loses ids (4) — the id sets are essentially stable across feature edits;
- **0** added features own a new definition and **0** are referenced:
  `added_feature_defs` and `added_feature_refs` are empty on every row.

**Inference**: the `80` ids do not track feature instances across saves;
they behave like stable class/slot ids, consistent with §3's shared-id
finding.

---

## 7. Claim register

| claim | statement | rate | label |
| :--- | :--- | :--- | :--- |
| G-01 | two name layouts (dictionary vs interleaved) | 1,060 / 289 / 32 parts | confirmed |
| G-02 | pointer record `80 <u16 object> <u16 attr>` | repeated-attr filter over 15.78M raw | candidate |
| G-03 | definition/reference role split | 34,501 defs / 19,689 refs | confirmed (split) |
| G-04 | ids are a 1:1 object namespace | 21,056 ids for 34,501 definitions | negative |
| G-05 | `32 <u32>` references the name dictionary | 2,091,858 refs; median lift 30.86 | confirmed |
| G-06 | feature instances are referenced as attributes | 0 owner-context edges | negative |
| G-07 | feature-instance dependency edges | 0 of 4,087 edges | negative |
| G-08 | instance order == numeric suffix | 137/167 and 21/25 | candidate |
| G-09 | accept bar: acyclic, one parent, order | 0/113 literal; 6/113 unique | negative |
| G-10 | revision diff shows the added feature's id/parent | 0/82 pairs | negative |
| G-11 | `e8`/`e9` class namespace | 306,457 tokens, 24,327 ids | candidate |

## 8. Reopen criterion (updated)

The dyn-14 criterion ("an id whose `e8` definition and `e9` reference
resolve to two distinct feature records with consistent before-child order
on >= 2 files") is **not met**. Reopen when either is measured:

1. an **object-id <-> feature-name binding** in dictionary-layout files: a
   record that pairs a `80 <id>` definition with a dictionary index whose
   name is a feature instance (`Pad.1`, `Sketch.2`), followed by a
   reference to that id owned by another feature; or
2. a `32 <u32>` reference whose target is a dotted instance name **and**
   whose owner (nearest preceding framed name within 64 B) is another
   feature instance.

On >= 2 files with a consistent before-child order, the graph model is
reopened; a `scan_spec_tree` decoder should until then return the flat
ordered feature list and the layout split, never a guessed parent.

## 9. Reproduction

```bash
export LD_LIBRARY_PATH=/usr/lib:${LD_LIBRARY_PATH:-} TMPDIR=/home/alan/.cache/t3-tmp

# full dev pass (writes the four CSVs; one file at a time under 4 GB)
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 -- \
  .venv/bin/python -I scripts/triage/spec_tree_graph.py

# one file's token evidence (any dev sha16)
.venv/bin/python -I scripts/triage/spec_tree_graph.py --anchor a60156f7d34e7cce

# the corpus-free unit tests
.venv/bin/python -m pytest -q tests/test_spec_tree_graph.py
```

Deterministic: manifest order, no randomness; a second full run reproduced
every shared column byte-for-byte.

## 10. Files

- `scripts/triage/spec_tree_graph.py` — the probe (layout split, pointer
  roles, dictionary references, graph metrics, revision pairs).
- `docs/evidence/data/spec-tree-graph-files.csv` — one row per dev part.
- `docs/evidence/data/spec-tree-graph-edges.csv` — edge type pairs with
  observations and files.
- `docs/evidence/data/spec-tree-graph-revisions.csv` — the revision-pair
  validations.
- `docs/evidence/data/spec-tree-graph-tokens.csv` — token family summary.
- `tests/test_spec_tree_graph.py` — synthetic, corpus-free; the CSV family
  is covered by the existing `check_spec_tree_csvs.py` glob.
