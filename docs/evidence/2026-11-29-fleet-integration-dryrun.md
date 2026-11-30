# Fleet integration dry-run (2026-11-29)

Ensayo de integración de la flota: rama temporal `fleet/integration-dryrun`
creada desde `origin/main` (`fb4b0af`, verificado `git log -1 --oneline
origin/main`) y merge `--no-ff` de las 12 ramas entregadas hoy, en el orden
del brief. Worktree: `~/.t3/worktrees/catpart-parser/fleet-t1-4bit-reconcile-17b1f80b326fd83f`.
Rama resultante pusheada; head del ensayo: los merges `5c3b912` (t1) …
`f1a529e` (g3) más la nota de evidencia.

**Veredicto: NO tocar main todavía.** Los 12 merges son textualmente
limpios, pero el gate está rojo sobre el árbol integrado (ruff
determinista + pytest recurrente). La base `fb4b0af` es verde completa.

## Resultado por rama

Todos los merges `--no-ff --no-edit`; cero conflictos, cero aborts, ninguna
rama vacía (las 12 tenían diff no vacío contra `origin/main...rama`).

| Rama | Diff vs main | Resultado del merge |
|---|---|---|
| fleet/t1-4bit-reconcile | 1 archivo, +106 | limpia (solo doc de evidencia) |
| fleet/t3-fidelity-oracle | 2 archivos, +1384 | limpia |
| fleet/t4-rust-python-parity | 4 archivos, +993/-1 | limpia |
| fleet/v1-adopters-registry | 5 archivos, +515 | limpia |
| fleet/v2-when-not-to-use | 3 archivos, +164/-18 | limpia |
| fleet/v3-dup-pin-oracle | 6 archivos, +1351 | limpia |
| fleet/a1-surface-area | 2 archivos, +368 | limpia |
| fleet/a2-per-version-table | 6 archivos, +376/-1 | limpia |
| fleet/a3-bspline-check | 6 archivos, +198/-11 | limpia |
| fleet/g1-w6-laya-v2-r9 | 2 archivos, +96/-4 | limpia |
| fleet/g2-dup-pin-ablation-r3 | 2 archivos, +180 | limpia |
| fleet/g3-prer15-census-r3 | 3 archivos, +348/-29 | limpia |

## Archivos tocados por más de una rama

Punto frágil único: `README.md`, tocado por `fleet/t4-rust-python-parity` y
`fleet/v2-when-not-to-use`. Auto-merge limpio (hunks distintos), sin
conflicto. Ningún otro archivo compartido.

## Gate sobre el árbol integrado: ROJO

`bash scripts/check.sh` sobre `fleet/integration-dryrun` (head `f1a529e`,
el árbol de los 12 merges; el `1834c85` citado originalmente se reescribió
antes del push y no es alcanzable desde la punta `a2c0c5d`):
**RC=1, aborta en el primer paso.** `ruff check .` falla con 2 errores
F821 (`Undefined name 'route'`) en `scripts/triage/w6_laya_fit.py:211` y
`:222` — archivo que introduce `fleet/g1-w6-laya-v2-r9`. Al abortar el
gate ahí (set -e), pytest, cargo y los pasos wasm/pkg/node NO se
ejecutaron sobre la integración en esa corrida: quedan sin verificar.

`pytest -q` directo sobre la integración (3 corridas completas + 1
aislada):

| Corrida | Resultado |
|---|---|
| #1 | `3 failed, 1157 passed, 21 skipped in 41.54s` |
| #2 | `1 failed, 1159 passed, 21 skipped in 49.96s` |
| #3 | `3 failed, 1157 passed, 21 skipped in 52.21s` |
| aislada (los 3 tests) | `1 failed, 2 passed` |

Los fallos recurrentes:

- **test_fidelity_level_f.py::test_fixtures_mode_rows_are_named**
  (3/3 corridas directas): `ValueError: too many values to unpack
  (expected 3)` en `scripts/triage/fidelity_level_f.py:744` (rama t3),
  que desempaqueta 3 valores de `surface_mod._scan_e5_surface(...)`
  mientras que `src/catpart/geometry/surface.py:1212` (rama a3) devuelve
  4 (`patch, status, points, tail_bytes` según su docstring; la anotación
  de tipo sigue declarando 3). Incompatibilidad real cross-branch t3×a3.
- **test_fitness_speed.py::test_engine_parity_over_every_fixture_variant**
  y `test_engine_parity_exercises_crash_and_export_failures` (2/3
  corridas: #1 y #3; pasaron en #2 y en la aislada): el primero con
  `assert 3 == 0` en la comparación de sweeps python vs rust. Ninguna
  rama tocó `tests/test_fitness_speed.py` (a2 sí tocó
  `src/catpart/fitness/runner.py`). Flaky recurrente, causa no
  determinada.

## Gate sobre la base fb4b0af: verde (referencia)

Dos corridas completas de `check.sh` sobre `fb4b0af`: RC=0, todos los
pasos (ruff, pytest, claims/w12/w20 CSV, cargo build nativo + wasm32,
fmt, clippy -D warnings, cargo test, wasm-pack build + test --node, pkg
sync, node tests ✔ 10/10; único SKIP: assembly viewer acceptance,
playwright no instalado). Dentro de esas corridas: `1092 passed, 21
skipped`. Los pasos cargo/wasm/pkg/node sobre el árbol integrado (con los
cambios de a3 en `export.rs`/`export.py`) siguen sin verificar porque el
gate aborta en ruff.

Nota de procedimiento: una primera corrida de `check.sh` de este ensayo
se ejecutó por error sobre la base `fb4b0af` — una interrupción del
orquestador dejó el worktree en detached HEAD sobre `fb4b0af` tras un
`git switch --detach` que sí llegó a ejecutarse, y el commit de evidencia
`d5ef7ad` aterrizó ahí; se recuperó con `git switch fleet/integration-dryrun`
+ `git cherry-pick d5ef7ad` (→ `1834c85`). Los números RC=0/1092 de esa
corrida corresponden a la base, no a la integración; por eso este ensayo
reporta ambas mediciones separadas.

## Conclusión y recomendación

Integración textualmente limpia (12/12 merges sin conflicto, un solo
archivo compartido, auto-mergeado), pero el gate sobre el árbol integrado
está rojo y bloquea tocar main:

1. **Ruff F821 en `w6_laya_fit.py`** (rama g1): determinista, rompe el
   gate entero. Corregir en `fleet/g1-w6-laya-v2-r9` (o en un commit de
   reconciliación) y repetir el dry-run del gate.
2. **Firma `_scan_e5_surface`** (t3 × a3): reconciliar la firma
   (actualizar la anotación/retorno en `surface.py` o el unpack de 3 en
   `fidelity_level_f.py:744`) y repetir pytest.
3. **Engine parity flaky** (`test_fitness_speed.py`, 2/3 corridas):
   investigar antes de mergear a main; máquina con otros canales en
   paralelo es un factor plausible, no demostrado.

Después de corregir 1 y 2, re-ejecutar `scripts/check.sh` completo sobre
la integración para verificar también los pasos cargo/wasm/pkg/node con
los cambios de a3.

**Estado (post-ensayo):** el F821 de g1 ya está corregido en
`fleet/g1-w6-laya-v2-r9` @ `afb3899` y la incompatibilidad t3×a3 en
`fleet/integration-fix-r13` @ `329cd11` (ambos revisados con INTEGRAR).
Esta nota describe el ensayo tal como se hizo; cualquier decisión sobre
main exige repetirlo con las puntas actuales.
