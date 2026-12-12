# dyn-176: full dev-frame synthesis of the dyn-149 manifest audit (2026-12-12)

Ticket `dyn-176-manifest-frame-synthesis`. Closing synthesis of the full
dyn-149 frame: combine the six committed shard CSVs and prove, against
[`manifests/corpus-manifest.csv`](../../manifests/corpus-manifest.csv), that
together they are exactly the manifest's **1,751-row `dev` frame** — disjoint
ordered windows, no duplicates, no holes. **Result: all six windows cover the
frame at offsets 0/292/584/876/1168/1460, every row agrees with the manifest,
and all 1,751 rows are `ok`: 0 size, 0 SHA, 0 missing and 0 unreadable.**

Committed with this note:

* [`dyn-176-manifest-frame-summary.csv`](data/dyn-176-manifest-frame-summary.csv)
  — one summary row recomputed from the six shard rows;
* [`scripts/triage/audit_dyn149_frame_synthesis.py`](../../scripts/triage/audit_dyn149_frame_synthesis.py)
  — the synthesizer/checker (`--shard ID=PATH` overrides, `--check`,
  `--selftest`).

The shard CSVs themselves were not edited. S5 was read from its ticket branch
without waiting for merge; it is not added here.

## Sources

The frame is the manifest's `split == dev` rows (1,751 of 1,824 manifest rows;
the 73 held-out rows were neither read nor inferred), sorted by `sha256` with
`local_path` as tie-break. Each shard CSV has the compact
`sha256,size,status` header where `sha256`/`size` are the manifest's expected
cells.

* S1, S2, S3, S4 and S6 are committed under `docs/evidence/data/` on `main`
  (PRs #218, #220, #221, #224 and #225).
* S5 comes from PR #231,
  `origin/fleet/dyn-154-manifest-integrity-shard-s5:docs/evidence/data/dyn-149-full-shard-s5.csv`,
  read with `git show` into `.runtime/dyn-176/s5.csv` and passed with
  `--shard s5=...`; no S5 CSV is committed on this branch.

The audited manifest hashes to
`dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164`, the same
digest the shard notes record.

## Method

```bash
git show origin/fleet/dyn-154-manifest-integrity-shard-s5:\
docs/evidence/data/dyn-149-full-shard-s5.csv > .runtime/dyn-176/s5.csv

python3 scripts/triage/audit_dyn149_frame_synthesis.py \
  --shard s5=.runtime/dyn-176/s5.csv
python3 scripts/triage/audit_dyn149_frame_synthesis.py \
  --check --shard s5=.runtime/dyn-176/s5.csv
python3 scripts/triage/audit_dyn149_frame_synthesis.py --selftest
```

Everything ran locally: manifest + CSV arithmetic only, no corpus, no VM and
no background job. The script reuses the frame definition from
`audit_manifest_integrity.py` and enforces, before writing the summary:

1. shard ids are exactly `s1..s6`, ordered, and the first window starts at 0;
2. each shard's `sha256` sequence equals
   `frame[offset : offset + rows]`, and each `size` cell equals that row's
   `size_bytes` — this is what makes the windows disjoint, ordered and
   complete;
3. the combined rows equal the whole frame (1,751 rows, unique and sorted
   SHA-256), so no duplicate or missing row can hide in a boundary;
4. the summed `size` cells equal the manifest frame's `size_bytes` sum;
5. status values stay inside the shard vocabulary
   (`ok`, `size`, `sha`, `missing`, `unreadable`).

Once PR #231 merges, the same invocation runs with no `--shard` override.

## Result

| shard | window | rows | ok | size | sha | missing | unreadable | bytes |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| s1 | 0–292 | 292 | 292 | 0 | 0 | 0 | 0 | 755,618,118 |
| s2 | 292–584 | 292 | 292 | 0 | 0 | 0 | 0 | 624,372,742 |
| s3 | 584–876 | 292 | 292 | 0 | 0 | 0 | 0 | 550,462,503 |
| s4 | 876–1168 | 292 | 292 | 0 | 0 | 0 | 0 | 332,197,449 |
| s5 | 1168–1460 | 292 | 292 | 0 | 0 | 0 | 0 | 945,093,194 |
| s6 | 1460–1751 | 291 | 291 | 0 | 0 | 0 | 0 | 218,605,022 |
| **total** | **0–1751** | **1,751** | **1,751** | **0** | **0** | **0** | **0** | **3,426,349,028** |

The summary CSV carries the same totals (`ok=1751`, `size=0`, `sha=0`,
`missing=0`, `unreadable=0`, `total_bytes=3426349028`, `all_ok=yes`) plus the
offsets and per-shard row counts. The byte total is exactly the sum of the
frame's `size_bytes` cells, as the independent manifest recount confirms.
No mismatch row exists to list.

## Limits

This is a structural synthesis of the shard verdicts, not a new payload
sweep: the script does not re-read bytes, so the integrity claims are exactly
those of the six shard audits. It covers the `dev` frame only (`heldout` /
`heldout-v2` untouched), one payload path per manifest row (`copies` not
expanded), and integrity rather than parse/geometry validity. It does not
claim the manifest is complete relative to the corpus, only that the six
windows partition the committed 1,751-row frame.

## Gate status

The corpus-free `--check` (recomputes and compares against the committed
summary), `--selftest` (synthetic six-window frame plus duplicate, dropped,
reordered and size-drift mutations) and `ruff check` on the new script are
green locally. `scripts/check.sh` was not edited in this ticket; wiring the
synthesis `--check` into the merge gate is the follow-up after PR #231 lands,
so the default invocation sees all six CSVs without an override.
