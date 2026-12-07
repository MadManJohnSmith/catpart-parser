# Git revision histories for CATIA parts (2026-12-06)

Goal: the design-history track needs **real** before/after pairs of the same
CATIA file, so the model can learn which bytes change when a designer edits a
part. CATIA is unavailable, but the Phase 0 corpus came from public GitHub
repos (`repo`/`source_url` in `manifests/corpus-manifest.csv`) whose git
history holds exactly those revisions. `scripts/triage/harvest_git_revisions.py`
walks that history through `gh api` and writes
`manifests/revision-manifest.csv`; binaries stay under
`/home/alan/dev/catpart-corpus/revisions/` and are never committed.

This note is the committed record. Every corpus figure below is derivable
from `manifests/revision-manifest.csv` with the reproduction snippet at the
end; the two run-limit constants (500 revisions per repo, 5 GiB) are policy,
not measurements.

## Split hygiene

Eligible repos are those whose **every** corpus-manifest row is
`split == "dev"` and that do not appear in
`manifests/heldout-v2-manifest.csv` (ADR-0001 groups splits by repo/author).
Twelve repos qualified:

`AmedeoPelliccia/Robbbo-T_OLD`, `Apoloo13/ASE_III`, `DLR-AMR/t8data`,
`Dictor/HaneulMyo`, `HOLYNOTBAD/holydrone`, `SSadayuki/B31CAADoc`,
`dolganin/SO_SPIDAR300`,
`engine0751/Parametric-Assembly-Generator-Drawing-Automation-VBA-`,
`hssnadr/HTBX_01Ressources`, `huanhuan233/CAAclean`, `povdoigt/SP-02`,
`zhoujason457-stack/CAA_PrjSrc`.

Excluded: `Guilherme115/Motor-V6` (the only corpus-manifest repo with
held-out rows) and every repo named in the held-out-v2 manifest. All 924
committed rows carry `split = dev`.

## Result

Five of the twelve eligible repos have multi-revision history:

- **924 revisions** (distinct file contents) across **203 files**
  (`repo` + `path`).
- **152 files are pair-ready** (at least two revisions); the other 51 have a
  single committed revision.
- **721 adjacent revision pairs** (consecutive revisions of one file) and
  **4516 unordered pairs**.
- 687 `.CATPart` / 237 `.CATProduct`.
- Commit dates span 2020-06-19 to 2026-11-17.
- Detected versions: V5R20SP0HF0 500, V5R21SP0HF0 362, V5R19SP0HF0 61,
  V5R32SP1HF2 1.
- Sum of `size_bytes`: 4,174,564,973 B (3.89 GiB).

## Distribution per repo

| Repo | Revisions | Files | Pair-ready files | Adjacent pairs |
|---|---:|---:|---:|---:|
| Apoloo13/ASE_III | 500 | 75 | 74 | 425 |
| hssnadr/HTBX_01Ressources | 344 | 107 | 58 | 237 |
| povdoigt/SP-02 | 61 | 11 | 11 | 50 |
| huanhuan233/CAAclean | 18 | 9 | 9 | 9 |
| DLR-AMR/t8data | 1 | 1 | 0 | 0 |
| **Total** | **924** | **203** | **152** | **721** |

## Deepest histories

| Path | Repo | Revisions | Version |
|---|---|---:|---|
| `02_MakingRessources/_CAO/Hitbox_WorkFile_main.CATPart` | hssnadr/HTBX_01Ressources | 40 | V5R21SP0HF0 |
| `diseño_3d/cabeza_con_mecanismos/head.CATProduct` | Apoloo13/ASE_III | 38 | V5R20SP0HF0 |
| `diseño_3d/lengua/lengua_v2/lengua.CATProduct` | Apoloo13/ASE_III | 30 | V5R20SP0HF0 |
| `02_MakingRessources/_CAO/HITBOX.CATProduct` | hssnadr/HTBX_01Ressources | 20 | V5R21SP0HF0 |
| `diseño_3d/cachete/mecanismo_cachetes.CATProduct` | Apoloo13/ASE_III | 19 | V5R20SP0HF0 |
| `02_MakingRessources/_CAO/SYSTEM/SYSTEM.CATProduct` | hssnadr/HTBX_01Ressources | 18 | V5R21SP0HF0 |
| `02_MakingRessources/_CAO/TOP_PLATFORM/Hitbox_TopPlatform.CATProduct` | hssnadr/HTBX_01Ressources | 15 | V5R21SP0HF0 |
| `diseño_3d/labios/movimiento_labios.CATProduct` | Apoloo13/ASE_III | 13 | V5R20SP0HF0 |
| `diseño_3d/lengua/lengua_v2/lengua_8.CATPart` | Apoloo13/ASE_III | 13 | V5R20SP0HF0 |
| `02_MakingRessources/_CAO/SYSTEM/TouchCols_Wires.CATPart` | hssnadr/HTBX_01Ressources | 13 | V5R21SP0HF0 |

## Commit-message hints (free labels)

The manifest keeps the first line of each introducing commit, sanitized
(control characters removed, e-mail addresses replaced, 200-char cap). 89
distinct messages occur; the frequent ones mix real design-iteration labels
with noise:

| Message | Revisions |
|---|---:|
| `update` | 142 |
| `nose` | 94 |
| `sexo69` | 50 |
| `chamba` | 35 |
| `soporte mecanismo cachete` | 32 |
| `catia cut 1` | 24 |
| `pa chambear en casa` | 23 |
| `update_wires` | 21 |
| `update_screws1` | 21 |
| `update_catia` | 19 |
| `finalizacion prototipo lengua v2` | 18 |
| `todo` | 16 |
| `update_namaste` | 16 |
| `cachete fin` | 15 |
| `labio superior` | 14 |

Case-insensitive substring counts over all 924 messages (one message can
match several keywords): `update` 276, `lengua` 58, `cachete` 56, `mecanismo`
32, `soporte` 32, `wire` 32, `cut` 24, `screw` 21, `clean` 17, `hole` 0,
`diameter` 0. The useful signal is assembly/feature vocabulary (`wires`,
`screws`, `cut`, mechanism and body-part names); `nose`, `sexo69`, `chamba`
and `todo` are noise, and geometric terms such as "hole diameter" do not
occur in this sample.

## Limits and integrity

- **Per-repo cap (500 revisions) reached for `Apoloo13/ASE_III`** (exactly
  500 rows in the CSV); the run stopped collecting that repo there.
- **Disk budget (5 GiB) not reached**: the manifest's summed `size_bytes` is
  3.89 GiB. Content is stored once in a sha256 object store and hardlinked,
  so on-disk use does not exceed that.
- Every committed revision passed the CATIA container magic check
  (`V5_CFV2\0`), its sha256 is recorded, and downloads were verified against
  GitHub's git-blob sha (or the LFS pointer's sha256 oid).
- Identical content reached through different git blobs (LFS pointer vs
  plain storage) is collapsed by sha256: a file whose history only changed
  storage representation is not a revision pair. This explains the 51
  `pair_ready=no` files (49 in hssnadr, 1 in DLR, 1 in Apoloo13 cut by the
  cap).
- No CATIA binary is committed: only this note and the manifest CSV.

## Reproduction

```sh
python3 - <<'PY'
import collections, csv
rows = list(csv.DictReader(open("manifests/revision-manifest.csv")))
by = collections.defaultdict(list)
for r in rows:
    by[(r["repo"], r["path"])].append(r)
print(len(rows), len(by), sum(len(v) >= 2 for v in by.values()))
print(sum(len(v) - 1 for v in by.values()))
print(sum(len(v) * (len(v) - 1) // 2 for v in by.values()))
for repo in sorted({r["repo"] for r in rows}):
    items = [v for (rp, _), v in by.items() if rp == repo]
    print(repo, sum(map(len, items)), len(items),
          sum(len(v) >= 2 for v in items), sum(len(v) - 1 for v in items))
print(collections.Counter(r["commit_message"] for r in rows).most_common(15))
PY
```

The harvest itself is reproducible with
`.venv/bin/python scripts/triage/harvest_git_revisions.py` (API responses
are cached under `/home/alan/dev/catpart-corpus/revisions/_cache/`); the
manifest is checked by
`.venv/bin/python scripts/triage/check_revision_manifest.py`.
