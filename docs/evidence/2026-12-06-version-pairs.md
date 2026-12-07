# Evidence: natural version pairs in the dev corpus (2026-12-06)

**Date**: 2026-12-06
**Status**: COMPLETE. The dev split's copy-stripped basename groups yield
945 candidate pairs; 386 classify as `same-design-revision` and are
byte-diffed structure by structure, producing 16,980 diff-region rows and
834 parameter candidates near framed feature names.
**Scope**: `split == "dev"` rows of `manifests/corpus-manifest.csv` only
(held-out files are never read). Binaries stay in the read-only corpus
root and are never committed.
**Method**: `scripts/triage/version_pair_census.py` (stdlib +
`catpart.*`), checked by `scripts/triage/check_version_pair_csvs.py`
and pinned by `tests/test_version_pair_census.py`.
**Data**: `docs/evidence/data/version-pairs.csv`,
`version-pair-diff-regions.csv`, `version-pair-param-candidates.csv`.

CATIA is not available for controlled A/B pairs, so the census uses the
natural pairs already in the corpus: dev files sharing `(kind,
lowercase basename with " (N)" copy suffixes stripped)` with distinct
sha256. Every number below is read from the three committed CSVs.

---

## 1. Executive summary

| Measurement | Value |
| :--- | ---: |
| Candidate pairs | **945** |
| `same-design-revision` | **386** |
| `template-clone` | **306** |
| `same-name-different-design` | **253** |
| `identical-except-header` | **0** |
| Pairs from the same repo / across repos | **787 / 158** |
| Distinct repos represented | **9** |
| Diff-region rows (386 pairs) | **16,980** |
| Parameter-candidate rows (151 pairs) | **834** |
| … labelled `confirmed` / `candidate` / `inference` | **59 / 154 / 621** |

Pair classes (the rule that fired is recorded verbatim in the `rule`
column of `version-pairs.csv`):

- **`same-design-revision`** (386): same repo, close size, shared
  container-name table and (usually) shared framed feature types, or the
  fallback same-repo size/container rule. These are the only pairs that
  are diffed.
- **`template-clone`** (306): a shared container skeleton at very
  different sizes/designs -- reused CAA templates and sample products,
  not revisions.
- **`same-name-different-design`** (253): the same basename with no
  shared-revision evidence.
- **`identical-except-header`** (0): no pair is byte-identical after the
  32-byte header.

---

## 2. Region taxonomy

Each differing region is attributed to its enclosing structure: the
outer header, the container-name table, a named container, a geometry
store, the feature-tree stream (a change within +/-128 B of a framed
feature name), the `CATIA_V5 CB0001` tail catalog, the trailer, or
unknown (a block-name-ordered alignment gap).

| Structure | Region rows |
| :--- | ---: |
| `geometry-store` | 4,769 |
| `container:CATPrtCont` | 2,671 |
| `container:CATProdCont` | 2,644 |
| `container:CATIA` (identity block) | 1,034 |
| `container-table` | 718 |
| `container:CameraStartupContainer` | 705 |
| `tail-catalog` | 607 |
| `container:CATPart` | 535 |
| `header` | 380 |
| `trailer` | 374 |
| `feature-tree-stream` | 197 |
| other named containers | 2,346 |
| **total** | **16,980** |

Change kinds across all region rows:

| Change kind | Rows |
| :--- | ---: |
| `byte-change` | 11,359 |
| `counter-id-like` | 3,842 |
| `float64-change` | 1,069 |
| `insertion` | 299 |
| `deletion` | 284 |
| `string-change` | 124 |
| `timestamp-like` | 3 |

---

## 3. Structures that most often change between revisions

Ranked by region rows, with the dominant change kind:

| Structure | Rows | Dominant kinds |
| :--- | ---: | :--- |
| `geometry-store` | 4,769 | `byte-change` 3,076, `counter-id-like` 1,361 |
| `container:CATPrtCont` | 2,671 | `byte-change` 1,814, `float64-change` 713 |
| `container:CATProdCont` | 2,644 | `byte-change` 2,044, `counter-id-like` 512 |
| `container:CATIA` | 1,034 | `byte-change` 681, `counter-id-like` 270 |
| `container-table` | 718 | `byte-change` 582 |
| `tail-catalog` | 607 | `byte-change` 459 |
| `header` | 380 | `counter-id-like` 380 |
| `trailer` | 374 | -- |

The geometry store is the single largest changing territory, but the
parameter-shaped `float64-change` rows concentrate in the parametric
part container (`CATPrtCont` 713); the container table and tail catalog
change mostly as opaque bytes. **Every one of the 380 header region rows
is `counter-id-like`** -- the header's dwords move as counters between
saves -- while the trailer's 374 rows carry no `timestamp-like` row.

---

## 4. Parameter candidates near framed feature names

A candidate is an 8-byte float64 window (BE or LE) or a string change
inside a changed region within +/-128 bytes of a framed feature name
(length byte `L`, then `L-1` ASCII bytes). 829 of the 834 rows sit at
distance 0 (the changed span overlaps the name's window).

| Site kind | Rows |
| :--- | ---: |
| `float64-be` | 113 |
| `float64-le` | 100 |
| `string-change` | 621 |

Labels (assigned in the `label` column):

- **`confirmed`** (59): the 8-byte window decodes as a plausible
  non-zero double on BOTH sides. This confirms a numeric change at the
  location -- not that the field is a design parameter.
- **`candidate`** (154): a float64 window with a zero side, where a
  counter/flag reinterpretation cannot be excluded.
- **`inference`** (621): a nearby string change, which may be a shifted
  property-name stream rather than an edited value.

Ranked feature types (`confirmed`):

| Feature type | Confirmed rows |
| :--- | ---: |
| `Point` | 21 |
| `Circle` | 7 |
| `Sketch` | 7 |
| `Line` | 7 |
| `Axis` | 6 |
| `Boundary` | 3 |
| `Pocket` | 2 |
| `Curve` | 2 |
| `Rib` | 2 |
| `Pad` | 1 |
| `Plane` | 1 |

Ranked feature types (`candidate`): `Point` 44, `Sketch` 20, `Circle`
17, `Axis` 15, `Offset` 12, `Curve` 10, `Pad` 8, `Line` 8, `Rib` 7,
`Boundary` 6, `Plane` 3, `Chamfer` 2, `EdgeFillet` 2.

Ranked feature types (`inference`): `Point` 161, `Sketch` 91, `Line`
86, `Offset` 69, `Circle` 68, `Axis` 39, `Pad` 36, `Curve` 33; the
remaining 38 rows spread over other types.

Per-pair reach: 35 pairs carry a `confirmed` row, 53 a `candidate` row,
115 an `inference` row (151 pairs carry at least one candidate).

---

## 5. Negatives, recorded honestly

- **No header-only pair**: `identical-except-header` is 0 rows in
  `version-pairs.csv` -- no dev pair differs only in the 32-byte header.
- **Timestamps are not the story**: only 3 of 16,980 region rows are
  `timestamp-like` (one in `feature-tree-stream`, one in
  `geometry-store`, one in `tail-catalog`). Save-time differences do not
  explain the revisions.
- **Strings are weak evidence**: 621 of 834 parameter candidates are
  `inference`; the sampled text changes are shifted property-name
  streams (the same names at a different offset), not proof of an
  edited string.
- **`confirmed` is a byte-level label**: it confirms that a full 8-byte
  window changed from one plausible non-zero double to another. Without
  CATIA there is no oracle for what the parameter means.
- **Only revisions are diffed**: `template-clone` (306) and
  `same-name-different-design` (253) pairs carry zero diff-region rows
  by construction of the pipeline, not because those files are
  identical. 306 template clones share a container skeleton and are
  explicitly *not* revisions.
- **The corpus is noisy by grouping**: pairs are grouped by basename
  alone, so same-named unrelated files exist; the classification rules
  separate them before any diffing.

---

## 6. Reproduction

```bash
# full census (streams one pair at a time; ~4 GB memory cap)
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 \
  .venv/bin/python scripts/triage/version_pair_census.py
# mechanical CSV check
.venv/bin/python scripts/triage/check_version_pair_csvs.py
# synthetic-fixture tests (no corpus)
.venv/bin/python -m pytest tests/test_version_pair_census.py
```

The census is deterministic: manifest order, a fixed pair id sequence
(`vp-0001`..`vp-0945`) and byte-identical CSVs across runs.
