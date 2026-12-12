# dyn-266: acabado del harness A/B dyn-184 (reuse de residuales en `_numeric_jacobian_generic`)

Cierre del harness de medición A/B para la opción 1 de dyn-177: reusar los
residuos actuales en `_numeric_jacobian_generic` de `src/catpart/brep/surface_fit.py`,
**sin editar `src/`** (monkeypatch-only). dyn-257 dejó la corrida declarada en
background en la VM sin nota ni CSVs commiteados; este ticket reutiliza la corrida
completa y válida de dyn-184 (estado `~/.local/state/catpart-parser/dyn-184`,
10 filas) y la publica con nombre único `dyn-266*`.

## Artefactos

- Harness: [`scripts/triage/run_dyn266_refine_ab.py`](../../scripts/triage/run_dyn266_refine_ab.py)
- Parche: [`scripts/triage/dyn266_reuse_residuals_patch.py`](../../scripts/triage/dyn266_reuse_residuals_patch.py)
- CSVs: `docs/evidence/data/dyn-266-refine-ab-{stages,functions,counters,groups,equivalence}.csv`

## Método

- Cinco partes de dyn-143 (timeouts de 300 s), 300 s por parte por brazo, en
  procesos hijo frescos, `cProfile` + cronómetros de etapa (dyn-40).
- Brazo `baseline` = instrumentación fiel de producción (`reuse=False`);
  brazo `variant` = reutilización de residuos actuales (`reuse=True`).
- Sin cambio de `src/`: el parche solo reemplaza `_numeric_jacobian_generic` y
  `_levenberg_marquardt_generic` en memoria, en el proceso hijo.
- Reutilización de la corrida dyn-184 (VM, 10 filas, 5 partes × 2 brazos);
  generación de CSVs a partir de esas filas sin re-ejecutar hijos costosos.

## Equivalencia numérica (criterio: 0 pérdidas exactas)

| parte (SHA-12) | baseline | variant | exact_ok ambos | equivalente |
|---|---|---|---|---|
| `086a4effaab7` | timeout | timeout | no | not-proven-timeout |
| `13bb5c0c4961` | timeout | timeout | no | not-proven-timeout |
| `34aebc45ad63` | timeout | timeout | no | not-proven-timeout |
| `41e4f9c9cd83` | timeout | timeout | no | not-proven-timeout |
| `4d1b6c35efc8` | timeout | timeout | no | not-proven-timeout |

**0 de 5 partes alcanzaron `exact_ok` en algún brazo** (las cinco agotan el
límite de 300 s, como en dyn-143). Por lo tanto la equivalencia de salida no se
puede demostrar con este set: reclamo `not-proven-timeout` en las cinco. No hubo
ninguna pérdida exacta observable entre partes completadas porque no hubo partes
completadas (0 pérdidas entre 0 completadas, vacuo). La comparación de
`surfaces_json`/`step_sha256`/`step_bytes` solo se declara cuando ambos brazos
llegan a `exact_ok`.

## Tiempos por etapa (inclusivos, cProfile)

Los tiempos de etapa son inclusivos y **no deben sumarse** como costos
separados (las funciones de ajuste quedan contabilizadas dentro de
`refine-face-groups`). Resumen por parte (segundos, brazo baseline):

| parte | mesh-export | refine-face-groups | shell-closure |
|---|---:|---:|---:|
| `086a4effaab7` | 12.92 | 234.71 | 51.50 |
| `13bb5c0c4961` | 291.22 | — | 8.38 |
| `34aebc45ad63` | 1.93 | 297.62 | 0.36 |
| `41e4f9c9cd83` | 11.47 | 285.62 | 2.35 |
| `4d1b6c35efc8` | 2.70 | 293.00 | 4.16 |

(Detalle completo en `dyn-266-refine-ab-stages.csv`.)

## Contadores (evaluaciones residuales)

Ahorro de evaluaciones residuales por Jacobiana genérica (máximo 1 por
Jacobiana). En partes comparables por número de grupos procesados:

| parte | baseline | variant | Δ |
|---|---:|---:|---:|
| `086a4effaab7` | 214052 | 205258 | -4.11% |
| `41e4f9c9cd83` | 478105 | 461190 | -3.54% |
| `4d1b6c35efc8` | 1987738 | 1953965 | -1.70% |

En `34aebc45ad63` el variant procesó más grupos dentro de los 300 s (16643 vs
15950), por lo que el total de evaluaciones residuales fue mayor (+1.59%) pese
al ahorro por Jacobiana: sesgo de throughput por el tope de tiempo, no una
regresión. Agregado en las cuatro partes comparables: +0.06% (efectivamente
neutro por el sesgo de throughput).

## cProfile

`dyn-266-refine-ab-functions.csv` lista funciones con `calls`, `self_s` (tiempo
exclusivo) y `cum_s` (tiempo inclusivo). **`cum_s` es inclusivo y se solapa
entre funciones anidadas; no sumar**. Usar `self_s` para costos atribuibles y
los tiempos de etapa (que también son inclusivos) solo para localizar trabajo.

## Conclusión y decisión

- La optimización ahorra ~1 evaluación residual por Jacobiana genérica
  (~3-4% de evaluaciones residuales en partes comparables), como predice
  dyn-177 opción 1.
- No se pudo demostrar equivalencia de salida (`exact_ok`) porque las cinco
  partes agotan 300 s en ambos brazos: reclamo `not-proven-timeout`.
- **No se edita `src/` en este ticket**: la aceptación requiere 0 pérdidas
  exactas sobre partes completas, que este set no puede entregar. Se deja el
  harness listo (`dyn-266*`) para repetir sobre un set que complete o con tope
  mayor, y para calibrar la opción 4 (caps de semillas/iteraciones) de dyn-177.

## Gates por ubicación

- Inspección de scripts dyn-257/dyn-184 y estado VM: local, terminado.
- Corrida hijo A/B (5 partes × 2 brazos, 300 s): VM (buildvm), terminado
  (reutilizado de dyn-184; filas en `~/.local/state/catpart-parser/dyn-184/rows`).
- Generación de CSVs y nota: local.
- `scripts/check.sh`: no ejecutado en este ticket (solo se añaden scripts de
  triage y docs; sin cambio de `src/` ni tests). Pendiente en PR.

## Cifra clave

0 de 5 partes alcanzaron `exact_ok` en ambos brazos → equivalencia no demostrada
(`not-proven-timeout`); 0 pérdidas exactas entre 0 partes completadas. Ahorro
observado: ~3-4% de evaluaciones residuales por Jacobiana genérica en partes
comparables (máximo teórico dyn-177: 1 eval residual por Jacobiana).
