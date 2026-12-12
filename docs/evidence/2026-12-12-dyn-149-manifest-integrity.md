# dyn-149: manifest integrity against the build-VM corpus (2026-12-12)

Audit of [`manifests/corpus-manifest.csv`](../../manifests/corpus-manifest.csv)
against the payloads on the GCP build VM: for a deterministic sample of
`dev` rows, re-read each payload and compare its measured size and SHA-256
with the manifest's `size_bytes` and `sha256`. **Result: the whole 240-row
sample is intact — 240 `ok`, 0 size mismatches, 0 SHA mismatches, 0 missing,
0 unreadable payloads.** Not a partial pass: every sampled manifest digest
was reproduced byte-for-byte by the corpus.

Committed with this note:

* [`dyn-149-manifest-rows.csv`](data/dyn-149-manifest-rows.csv) — one row per
  sampled manifest row: the expected `size_bytes`/`sha256`, the payload's
  measured `payload_bytes`/`payload_sha256`, the two match flags and the
  `status`;
* [`dyn-149-manifest-shards.csv`](data/dyn-149-manifest-shards.csv) — one row
  per VM window, with counts recomputed from the row file;
* [`dyn-149-manifest-summary.csv`](data/dyn-149-manifest-summary.csv) —
  totals, the audited manifest's SHA-256 and the corpus root used;
* [`scripts/triage/audit_manifest_integrity.py`](../../scripts/triage/audit_manifest_integrity.py)
  — the sampler/verifier (`--offset/--limit` shards, `--merge`, `--check`,
  `--selftest`).

## Corpus confirmation

The VM answered on the first attempt (`cloud-build vm status` → `RUNNING`,
`HOME=/home/alan`): `DIR_OK /home/alan/catpart-corpus` and
`DIR_OK /home/alan/catpart-corpus/corpus`, with `corpus`, `heldout-v2` and
`revisions` at the root. Payloads were read as
`/home/alan/catpart-corpus/<local_path>`, where every `local_path` in the
sample starts with `corpus/`; the corpus root is recorded in the summary
CSV. Only `dev` rows were selected — no `heldout`/`heldout-v2` path was
opened.

## Sample and method

The sample frame is the manifest's `split == dev` rows (1,751 of the 1,824
manifest rows), sorted by `sha256` with `local_path` as tie-break. The audit
takes a window of that frame; the committed family is the union of four
contiguous windows `[0,60)`, `[60,120)`, `[120,180)`, `[180,240)`, i.e. the
first 240 rows = 13.71% of the dev frame, a uniform sample without
replacement because a SHA-ordered prefix gives every row the same chance of
falling below the cut. No RNG is involved, so the same manifest reproduces
the same rows.

Each payload was streamed once (1 MiB chunks) through SHA-256; the size
compared is the number of bytes actually hashed, not a `stat` taken earlier.
Statuses: `ok`, `size_mismatch`, `sha_mismatch`, `both_mismatch`, `missing`,
`unreadable`. A size-only mismatch is possible because a manifest can carry a
wrong length with the right digest; a same-length wrong digest is
`sha_mismatch`.

The 240 rows split into 181 `part` and 59 `product` rows (from the rows CSV),
and 680,914,500 payload bytes were read — equal to the sum of their
`size_bytes` cells. The four shards ran as separate foreground
`cloud-build run` invocations, one window each; nothing ran on the VM as an
agent and no background job was left behind:

```bash
cloud-build run -- 'python3 scripts/triage/audit_manifest_integrity.py \
  --manifest manifests/corpus-manifest.csv --corpus-root "$HOME/catpart-corpus" \
  --offset 0 --limit 60 --shard-id s0 --out-dir .runtime/dyn-149/s0'
# same with offset/limit 60/60, 120/60, 180/60 and shard ids s1..s3
```

The shard CSVs were pulled with `cloud-build run --pull .runtime/dyn-149/`,
merged locally, and the committed family was checked without the corpus:

```bash
python3 scripts/triage/audit_manifest_integrity.py --merge \
  .runtime/dyn-149/s0 .runtime/dyn-149/s1 \
  .runtime/dyn-149/s2 .runtime/dyn-149/s3
python3 scripts/triage/audit_manifest_integrity.py --check
python3 scripts/triage/audit_manifest_integrity.py --selftest
```

## Result

| shard | window | rows | ok | size | sha | both | missing | unreadable | bytes hashed |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| s0 | 0–60 | 60 | 60 | 0 | 0 | 0 | 0 | 0 | 34,540,107 |
| s1 | 60–120 | 60 | 60 | 0 | 0 | 0 | 0 | 0 | 21,243,690 |
| s2 | 120–180 | 60 | 60 | 0 | 0 | 0 | 0 | 0 | 603,568,293 |
| s3 | 180–240 | 60 | 60 | 0 | 0 | 0 | 0 | 0 | 21,562,410 |
| **total** | **0–240** | **240** | **240** | **0** | **0** | **0** | **0** | **0** | **680,914,500** |

There are no mismatch rows to list: the manifest SHA-256 and the payload
SHA-256 agree on all 240 rows, and `size_ok`/`sha_ok` are `yes` on all of
them. The audited manifest hashes to
`dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164`
(the `manifest_sha256` cell of the summary).

## Limits

This audit covers integrity (bytes on disk match the catalogue), not parse
or geometry validity, and not the manifest's completeness. The sample is a
240-row prefix of the SHA-ordered dev frame, not the full 1,751-row dev
frame; a full sweep remains future work, though it is the same script with a
larger window and more shards. The `copies` column counts duplicated content
across sources and was not expanded: one payload path per manifest row was
verified. Held-out data was neither read nor inferred.

## Gate status

The family has a corpus-free `--check` and a synthetic `--selftest`
(good/size-only/SHA-only/both/missing/unreadable plus a held-out row that
must stay out), both green locally. `scripts/check.sh` was **not** edited in
this ticket — the ticket restricts edits to the files above; wiring
`audit_manifest_integrity.py --check` into the merge gate is the follow-up
needed to make the family gate-covered under the evidence-data rule.
