# The face-GP extra-variant records (W28) — the 143 closure refusals

**Status**: implemented 2026-11-29 on branch
`marathon/w28-facegp-extra-variant` (base `origin/main @ 49880e5`).
Python reference and Rust port decode the three additional record
forms behind the compact see-body route's closure refusals
(`docs/evidence/2026-11-24-seebody-compact-face-gp.md`): the 137
"no extra" header followers (formats A / A-51 / B) and the 6 Plaque
`b0` boundary blocks. No gate was relaxed: walk-exact, byte-exact
closure, in-bounds refs, the incremental edge guard and the merged
manifold gate still apply to every record, old and new.

## The measurement

Census C (`docs/evidence/2026-11-24` era, `census-1128/C`) refused 243
of 2,332 candidate records over the corpus's walk-exact compact nodes:
143 `closure`, 99 `read-fail`, 1 `edge-guard`. The 143 `closure` rows
walk cleanly and end on their own `00` terminator at `p_end` — the
refusal is caused by what FOLLOWS. Census C2 (`census-1128/C2`) walked
every follower block under the module's own 0x50 offsets:

| follower at `p_end+1` | rows |
|---|---:|
| `[20\|30] 04 04 ff ff <BGR> 50` header, `extra` slot `0xffff` | 135 |
| `[20\|30] 04 04 ff ff <BGR> 51` header (CAAMmrTableWood), `extra == 0` | 2 |
| fixed 8-byte `b0 04 04 ff <4B>` block (all Plaque1/Plaque2) | 6 |

Because no module event matched, each refused record's `rend` ran past
its true end to the next *matched* event (deltas 9…23,884) and the
closure gate refused it. The kind bytes sit at **+55** (the extra=0
anchor — the `ff ff` extra slot is not a skip): kind `00 00` on the
135, kind `00 03` on the 2. Under that reading the 137 header followers
walk byte-exact 137/137 (all refs in bounds), and the whole follower
run tiles `[p_end+1, rend)` with no gaps and no junk.

## The law (fact, byte-measured)

- **Format A** (flag byte `0x50`, `+57 != ff`): the W26 0x50 layout
  with the kind at +55 and the extra slot pinned to `ff ff` — u8
  counts nt/ns/nf at +57..59, 2B flag at +60..61, 3×nt refs, then the
  STRIPS' table (ns width-wide counts) + their values, then the FANS'
  table (nf counts) + their values, then `00`. 133 of the 135.
  The split is real: 74 measured rows mix `ns > 0` with `nf > 0`, and
  the accepted 0x50 corpus never does (its 5 fan records all have
  `ns = 0`) — the up-front law cannot express these blocks.
- **Format A-51** (flag byte `0x51`, no `02 00 33 32` tag at +13..16,
  `extra == 0`, kind `00 03` at +55): the 8B normal block at
  +60..67, then format A's split-table body. 2 rows.
- **Format B** (`ff` escape at +57): nt u16le at +58, 2B flag at
  +60..61, ns u16le at +62, nf u16le at +64, refs from +66, then ONE
  up-front strips' table (ns counts) + all values, then `00`. 2 rows
  (CAAPriChangePattern, nt 328/326, ns 112, nf 1). The `nf` header
  field has no body counterpart: the body holds exactly `ns` counts
  and the walk ends byte-exact on the `ns` table alone. The reading
  "the last loop is a fan" is REFUSED by the incremental edge guard on
  both rows; the all-strips reading walks byte-exact and is admitted —
  the guard discriminates, so format B consumes the table as strips
  and never reads a fan body.
- **The `b0` block**: fixed 8 bytes `b0 04 04 ff <4B>`, per-file
  constant content (Plaque2 `d9 00 ff ff`, Plaque1 `bd ff 80 00`),
  immediately before a bare `51` record (4 rows) or node-final
  (2 rows, followed by `00` + the next node's `04 04 fd ff`). It is a
  color-header-shaped boundary: the following record's `rstart` is the
  block, no color is claimed from it. This closes the preceding record
  byte-exact on exactly the 4/6 measured rows (the run-ending blocks
  close nothing — fail-closed, as measured).

Any other `extra > 256` value keeps the module's refusal (fail closed
on e.g. `0x1234`); `extra <= 256` records keep the W26 up-front law
bit-for-bit.

## Corpus A/B (Python, full export chain + fitness L2 gate)

The committed claim rows are
`docs/evidence/data/facegp-extra-variant-claims.csv`. Reproduce with
`scripts/triage/w28_facegp_ab_sweep.py` (the drive is
`_export_data` + `_score_export` exactly as
`scripts/triage/w26_seebody_census.py`) and
`scripts/triage/w28_facegp_record_ab.py` (the record-level walk):

```bash
python3 -I scripts/triage/w28_facegp_ab_sweep.py \
    --src /tmp/w28work/base --out /tmp/w28work/ab-base.csv
python3 -I scripts/triage/w28_facegp_ab_sweep.py \
    --src . --out /tmp/w28work/ab-branch.csv
python3 -I scripts/triage/w28_facegp_record_ab.py \
    --old-src /tmp/w28work/base
```

Population: all 1,442 `kind=part` manifest rows (dev 1,381 + held-out
61), sha256 verified (0 mismatches). Base = `origin/main @ 49880e5`
(1,304 pass / 138 fail: 109 `empty-mesh`, 19 `missing-geometry-store`,
10 `empty-geometry-store` — the accepted W26 report's own numbers).

| measure | value |
|---|---:|
| fail→pass | **2** (`Plaque1`, `Plaque2`: `empty-mesh` → `pass`, 4 triangles each) |
| pass→fail | **0** |
| passing rows whose triangles changed | 11 (all seebody-route wins, +9,582 triangles) |
| held-out movement | **none** (57 pass→pass unchanged, 4 `empty-mesh`→`empty-mesh`, 0 triangle deltas) |
| corpus triangle delta (L2-level) | +9,636 dev, +0 held-out |

At the record level (old vs new walk over the 99 files with walk-exact
nodes): 2,089 accepted records before (= census C's own accepted
count), 2,593 after (+504: 141 newly-closing closure rows including
the 4 b0-preceded Plaques, 361 format-A/A-51 split records, 2 format-B
escape records); 0 previously accepted records lost or changed; 95
scans keep their mesh, 20 gain triangles (+19,678 at the scan level —
9 of those files are shadowed at export level by a higher-priority
route, which is why the L2 table counts 11 + 2), 2 scans newly mesh.

The largest export-level wins are `CAAPriChangePattern`
(2,918 → 11,418), `Battery6Volts` (208 → 460), `Ehi_Support1`
(134 → 320) and `MountingEquipment` (212 → 368, both copies).
`Plaque1`/`Plaque2` leave the display fallback for the compact route,
so the no-surface population re-pins to 53 mesh / 57 display / 10
named (`no-surface-fallback-parts.csv` and the claims regenerated;
`MeshingSample` is the new pinned display part — its read-fail rows
are not closure rows, so the variants do not reach it).

## Python ≡ Rust

`port/src/geometry/seebody_gp.rs` mirrors the twin (the `BodyFmt`
event element, the A-51 header arm in the COL_MID scan, the `b0`
boundary arm in the TAG_51 scan, the three body laws). On all 13
export-level changed parts the Rust `fidelity-cli export` PLY is
byte-identical to the Python `build_export` PLY (13/13, 0 mismatches).
The unit fixtures pin the same synthetic bytes on both sides: format
A split tables, format A-51, format B escape (width 1 and width 2),
the `b0` boundary, the node-final `b0` refusal, the out-of-bounds-ref
refusal, the `00 03`-kind requirement, and the `0x1234` extra
refusal. The W26 anchors are unchanged (`Ehi_BundleSegment1_2` 5/5,
`Ehi_Equipment` 55/55, `PN-0812000-1707` 84/84).

## Gates

```bash
.venv/bin/ruff check .                                   # pass
.venv/bin/python -m pytest -q                            # 1080 passed, 16 skipped
cd port && cargo fmt --check                             # pass
cargo clippy --locked -- -D warnings                     # pass
cargo test --locked                                      # 294 + 6 passed
cargo build --locked --target wasm32-unknown-unknown     # pass
```

(anti-OOM: `CARGO_BUILD_JOBS=1 RUSTFLAGS="-C debuginfo=0"`, sweeps one
file in memory at a time, pytest single-process.)

## Remaining work

- The 99 remaining read-fail refusals (99 rows, median delta 57) are
  untouched by this change — a separate measurement.
- The 1 edge-guard refusal (`PN-06122000-0836` record#3, edge 0-21 at
  3 uses) is untouched.
- 23 walk-exact node failures (22 pattern-noise false positives, 1
  genuine disagreement) are untouched.
- Format B's `nf` header field semantics (1 on both rows, no body
  counterpart) remain unexplained — the law consumes the table as
  strips and reads nothing for it.
- The `b0` block's 4 payload bytes carry no color claim; the true
  color law (if any) is unmeasured from 2 files.

## Reproduction

```bash
.venv/bin/python -m pytest -q tests/test_seebody_gp.py tests/test_no_surface_fallback.py
cd port && cargo test --locked seebody_gp
# the corpus-wide sweeps (read-only):
python3 -I scripts/triage/w28_facegp_ab_sweep.py --src . --out /tmp/ab-branch.csv
python3 -I scripts/triage/w28_facegp_record_ab.py --old-src /tmp/w28work/base
```
