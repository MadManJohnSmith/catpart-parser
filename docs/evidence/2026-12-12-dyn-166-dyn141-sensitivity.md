# dyn-166: sensibilidad del estimador proporcional de dyn-141 (2026-12-12)

**Pregunta**: dyn-141 rankea las causas de fallo TR-1700 por
`fallos × caras_oráculo/STEP / asignaciones/STEP`. Ese estimador supone un
reparto uniforme de las caras dentro del STEP. ¿Qué conclusiones del ranking
sobreviven si el reparto es arbitrario, y cuánto cambian las cifras bajo
cotas min/max por STEP y bajo las tasas medidas de dyn-126 frente a 0?

**Respuesta corta**: sobrevive el **ranking por conteo de fallos** (279
`no-closed-shell`, 130 `unfitted-faces`, 88 `edge-spline-exceeded`; 497/507 =
98,0276%), que es medición, no estimación. El **ranking por caras estimadas**
coincide en el punto dyn-141 y en las cotas marginales, pero **no está
identificado**: hay asignaciones factibles que invierten el #1
(`unfitted-faces` 228.006 frente a `no-closed-shell` 11.845) y que meten
`loop-role-undecided` (43.264) en el top-3 sacando a `edge-spline-exceeded`
(3.320). La magnitud puntual tampoco es citable: `no-closed-shell` va de
11.845 a 394.158 caras y el pool fallido total de 49.920 a 424.794 frente a
las 288.083,4795 del estimador uniforme. Con tasas medidas solo
`no-closed-shell` tiene recuperación esperada positiva (11.240,0235 con la
tasa dev 6/100, y 710,7000–23.649,4800 bajo las cotas de asignación);
`unfitted-faces` mide 0/99 y `edge-spline-exceeded` no tiene fase 2.
A tasa 0 todo es 0 y no hay ranking de recuperación. Consecuencia práctica:
el disparador de dyn-143 (1% de 420.361 = 4.203,61 caras) cruza con el
baseline (9.665,5563) pero no con el mínimo (419); **hay que medir con dyn-142
antes de activarlo**. Nada de esto edita artefactos dyn-141: solo se leen.

Datos nuevos:

* [`dyn-166-scenario-ranking.csv`](data/dyn-166-scenario-ranking.csv) — 9
  escenarios × 8 causas: valor, rango denso, empates y base de cada escenario.
* [`dyn-166-per-step-bounds.csv`](data/dyn-166-per-step-bounds.csv) — 9
  STEPs: media, mínimo/máximo por asignación y cotas del pool fallido.
* [`dyn-166-per-step-cause-bounds.csv`](data/dyn-166-per-step-cause-bounds.csv)
  — 29 filas (STEP, causa) con baseline y cotas marginales.
* [`dyn-166-allocation-witnesses.csv`](data/dyn-166-allocation-witnesses.csv)
  — baseline y dos asignaciones factibles que invierten el ranking.

Fuentes (todas comprometidas y de solo lectura):
[`dyn-141-per-step.csv`](data/dyn-141-per-step.csv),
[`dyn-141-per-step-cause.csv`](data/dyn-141-per-step-cause.csv),
[`dyn-141-cause-ranking.csv`](data/dyn-141-cause-ranking.csv),
[`issue83-wave6-per-step.csv`](data/issue83-wave6-per-step.csv),
[`catia-step-oracle-join.csv`](data/catia-step-oracle-join.csv),
[`dyn-126-summary.csv`](data/dyn-126-summary.csv),
[`dyn-127-run-summary.csv`](data/dyn-127-run-summary.csv).
Builder: [`build_dyn166_dyn141_sensitivity.py`](../../scripts/triage/build_dyn166_dyn141_sensitivity.py)
(`--check` compara bytes; `--selftest` reconstruye dos veces y revalida las
invariantes). Test: [`tests/test_dyn166_sensitivity.py`](../../tests/test_dyn166_sensitivity.py).

## Método: nueve escenarios y dos testigos

El punto dyn-141 es

```text
baseline(STEP, causa) = fallos(STEP, causa) × found_faces(STEP) / asignaciones(STEP)
```

Las caras por asignación se reconstruyen del join comprometido: 710
asignaciones expandidas y 433.380 caras found. La única fila multi-stem
(`BW-Door-Ade`, 202 caras para `-YL; -YR`) se reparte 101/101 para que el
multiconjunto sume el total del STEP y tenga una entrada por asignación; el
STEP aporta 1.673 de 433.380 caras y no mueve ninguna conclusión global.

Los escenarios son:

* **`baseline_uniform`** — el punto dyn-141, reconstruido y verificado contra
  los CSVs comprometidos.
* **`step_rate_min` / `step_rate_max`** — por STEP, todas las asignaciones
  fallidas se valoran al mínimo/máximo producto de ese STEP. Es una cota de
  **tasa común**, no de reparto por causa: dentro del STEP conserva el orden
  por conteo, pero al agregar puede reordenar la cola. La cota máxima suma
  2.755.248 caras, muy por encima de las 433.380 found: no es una asignación
  factible.
* **`cause_min_marginal` / `cause_max_marginal`** — por causa y STEP, suma de
  las `fallos` caras más pequeñas/grandes. Cada cota es factible
  individualmente, pero **no son simultáneas**: las causas particionan el
  mismo pool fallido. La suma de mínimos marginales (20.299) es menor que el
  mínimo conjunto del pool (49.920), y la de máximos (900.492) supera el
  máximo conjunto (424.794).
* **`rate_measured_dyn126`** — exposición baseline × tasa medida comprometida:
  dyn-126 6/100 para `no-closed-shell`, dyn-127 0/99 para `unfitted-faces`,
  ausencia de fase 2 para `edge-spline-exceeded` y 0 para las causas sin
  ticket.
* **`rate_measured_min_bound` / `rate_measured_max_bound`** — la misma tasa
  medida aplicada a la exposición marginal mínima/máxima; el único valor
  positivo queda como intervalo 710,7000–23.649,4800.
* **`rate_zero`** — todas las tasas a 0; las 8 causas empatan en 0 y no hay
  ranking de recuperación.

Además, dos **testigos de asignación** construyen una partición completa de
los fallidos de cada STEP con los conteos comprometidos y las caras por
producto del join. No son afirmaciones sobre el mapping real: son pruebas de
que los agregados admiten esos rankings. El testigo `swap` da a
`no-closed-shell` los productos más pequeños y a `unfitted-faces` los más
grandes; el testigo `loop` da los mayores a `loop-role-undecided`, luego a
`no-closed-shell` y `unfitted-faces`, y los menores a `edge-spline-exceeded`.
Ambos dejan exactamente `n − fallos` productos exportados por STEP.

El builder asevera: baseline reconciliado con dyn-141 (≤0,001 caras); 710
asignaciones, 507 fallos, 433.380 caras found; `min ≤ baseline ≤ max` por
causa y STEP; y que los testigos son factibles contra los conteos. No abre
corpus, OCCT ni JSONL runtime.

## Ranking y cotas marginales

| rank | causa | fallos | baseline | cota min | cota max | rank min–max |
|---:|---|---:|---:|---:|---:|---:|
| 1 | no-closed-shell | 279 | 187.333,7252 | 11.845,0000 | 394.158,0000 | 1–1 |
| 2 | unfitted-faces | 130 | 47.874,2581 | 4.715,0000 | 228.006,0000 | 2–2 |
| 3 | edge-spline-exceeded | 88 | 43.209,9399 | 3.320,0000 | 223.250,0000 | 3–3 |
| 4 | loop-role-undecided | 4 | 8.072,8869 | 359,0000 | 43.264,0000 | 4–4 |
| 5 | corner-refit-degenerate | 2 | 759,5978 | 20,0000 | 5.760,0000 | 5–5 |
| 6 | corner-refit-shift-exceeded | 1 | 379,7989 | 10,0000 | 2.880,0000 | 6–7 |
| 7 | timeout | 2 | 302,1818 | 20,0000 | 2.009,0000 | 5–7 |
| 8 | unsupported-surface | 1 | 151,0909 | 10,0000 | 1.165,0000 | 7–8 |

Celdas de `dyn-166-scenario-ranking.csv`. En `cause_min_marginal` hay empates
densos: `corner-refit-degenerate`/`timeout` en 5 y
`corner-refit-shift-exceeded`/`unsupported-surface` en 7. Las cotas
individuales conservan el orden, pero no son un escenario conjunto.

El top-3 concentra 96,6449% de las caras baseline (97,9359% del total
marginal mínimo y 93,8836% del máximo). La cola de 5 causas sin ticket pesa
9.665,5563 en baseline (3,3551% del total), 419 en el mínimo marginal
(2,0641% de 20.299) y 55.078 en el máximo (6,1164% de 900.492). Sobre las
420.361 caras `missing_solid_export` de wave-6, esas cotas son 2,2993%,
0,0997% y 13,1025%: el disparador de dyn-143 (>1%) no es robusto.

## Ranking bajo los nueve escenarios

| escenario | total | #1 | #2 | #3 | top-3 |
|---|---:|---|---|---|---:|
| baseline_uniform | 288.083,4795 | no-closed 187.333,7252 | unfitted 47.874,2581 | edge 43.209,9399 | 96,6449% |
| step_rate_min | 6.509,0000 | no-closed 3.670,0000 | unfitted 1.416,0000 | edge 1.005,0000 | 93,5781% |
| step_rate_max | 2.755.248,0000 | no-closed 1.812.364,0000 | unfitted 461.599,0000 | edge 425.886,0000 | 97,9893% |
| cause_min_marginal | 20.299,0000 | no-closed 11.845,0000 | unfitted 4.715,0000 | edge 3.320,0000 | 97,9359% |
| cause_max_marginal | 900.492,0000 | no-closed 394.158,0000 | unfitted 228.006,0000 | edge 223.250,0000 | 93,8836% |
| rate_measured_dyn126 | 11.240,0235 | no-closed 11.240,0235 | 0 | 0 | 100% |
| rate_measured_min_bound | 710,7000 | no-closed 710,7000 | 0 | 0 | 100% |
| rate_measured_max_bound | 23.649,4800 | no-closed 23.649,4800 | 0 | 0 | 100% |
| rate_zero | 0 | 0 (8 causas empatadas) | 0 | 0 | — |

Fuente: `dyn-166-scenario-ranking.csv`. `step_rate_max` (2.755.248) y
`cause_max_marginal` (900.492) no son asignaciones conjuntas factibles porque
superan las 433.380 caras found; `step_rate_min` (6.509) queda por debajo del
mínimo conjunto (49.920) y tampoco es una asignación. Se incluyen como cotas
de sensibilidad, no como poblaciones. Las tres filas `rate_measured_*` dan el
mismo ranking de una sola causa positiva; sus 7 causas restantes empatan en 0
(`rank_tied=7`). En `rate_zero` las 8 empatan en 0 (`rank_tied=8`) y la
columna de share queda vacía porque el total es 0.

## Cotas del pool fallido por STEP

| STEP | fallos | uniforme | min pool | max pool | max/min |
|---|---:|---:|---:|---:|---:|
| BW-Flooding-compartment-sup | 5 | 1.673,0000 | 1.673,0000 | 1.673,0000 | 1,00 |
| BW-section-bow | 59 | 8.914,3636 | 4.766,0000 | 9.886,0000 | 2,07 |
| MD-Compart-02A-mtu | 6 | 34.923,6000 | 2.654,0000 | 56.766,0000 | 21,39 |
| MD-Control-power-room | 100 | 48.654,3046 | 4.847,0000 | 71.751,0000 | 14,80 |
| MD-MTU-16V-652-MB81 | 133 | 50.513,2514 | 20.194,0000 | 65.660,0000 | 3,25 |
| MD-Medio-Stern | 130 | 121.711,7225 | 7.739,0000 | 193.136,0000 | 24,96 |
| MD-swbd-panel-0A1w | 27 | 13.508,1818 | 3.802,0000 | 16.306,0000 | 4,29 |
| VM-vela-Mast | 25 | 5.620,8333 | 2.368,0000 | 6.607,0000 | 2,79 |
| submarine-Tr-1700-S42-vela-Mast | 22 | 2.564,2222 | 1.877,0000 | 3.009,0000 | 1,60 |
| **TOTAL** | **507** | **288.083,4795** | **49.920,0000** | **424.794,0000** | **8,51** |

Celdas de `dyn-166-per-step-bounds.csv`. Estas cotas son conjuntas y
factibles: en cada STEP se eligen los `fallos` productos más pequeños/grandes
como pool fallido, sin repartir por causa. El estimador uniforme cae dentro
en los 9 STEPs, pero la incertidumbre es de 8,51× entre extremos. Los dos
STEPs que más la mueven son MD-Medio-Stern (24,96×) y MD-Compart-02A-mtu
(21,39×); en MD-Compart el uniforme (34.923,6000) está a 0,076× del mínimo y
1,625× del máximo, y en MD-Medio a 0,064×/1,587×.

## Testigos de asignación: el ranking no está identificado

| testigo | #1 | #2 | #3 | #4 | total |
|---|---:|---:|---:|---:|---:|
| baseline_uniform | no-closed 187.333,7252 | unfitted 47.874,2581 | edge 43.209,9399 | loop 8.072,8869 | 288.083,4795 |
| swap_no_closed_vs_unfitted | unfitted 228.006,0000 | no-closed 11.845,0000 | edge 8.924,0000 | loop 1.049,0000 | 250.536,0000 |
| loop_role_in_top3 | no-closed 352.189,0000 | loop 43.264,0000 | unfitted 20.485,0000 | edge 3.320,0000 | 419.592,0000 |

Celdas de `dyn-166-allocation-witnesses.csv` (se muestran las cuatro primeras
causas; las otras cuatro están en el CSV). `swap` invierte el #1 con
`unfitted-faces` tomando los productos más grandes y `no-closed-shell` los más
pequeños. `loop` mete a `loop-role-undecided` en el top-3 y saca a
`edge-spline-exceeded`. Ambos respetan los 507 fallos por causa y las caras
por producto; el total de `swap` (250.536) y el de `loop` (419.592) caen
dentro de [49.920, 424.794]. No son el mapping real: son la prueba de que los
agregados comprometidos no determinan el ranking.

## Qué es robusto

1. **El conteo de fallos y el top-3 por conteo.** 279/130/88 y 497/507 =
   98,0276% son celdas wave-6, no una estimación. `no-closed-shell` aparece
   en 8/9 STEPs (falta en BW-Flooding), es #1 en 4/9 (MD-Compart,
   MD-Control, MD-Medio, MD-swbd) y top-3 en los 8 donde aparece.
2. **El top-3 por caras es estable en el punto y en las cotas marginales.**
   `no-closed > unfitted > edge` se mantiene en baseline, `step_rate_min`,
   `step_rate_max`, `cause_min_marginal` y `cause_max_marginal`. Pero esto no
   es identificación: es la propiedad monótona de las cotas dentro de cada
   STEP (más fallos ⇒ suma mayor); la cola sí puede reordenarse al agregar
   STEPs con tasas distintas, y los testigos muestran que el top-3 cambia
   cuando se asignan extremos a causas distintas.
3. **Las cotas conjuntas del pool fallido.** 49.920–424.794 es aritmética
   exacta de las caras por producto; el baseline 288.083,4795 cae dentro.
   Es la única magnitud de población que no depende del reparto por causa.
4. **Las tasas medidas.** dyn-126 6/100 es positiva; dyn-127 0/99 es cero
   medido; `edge-spline-exceeded` no tiene fase 2. Por eso la recuperación
   esperada es 11.240,0235 para `no-closed-shell` y 0 para el resto
   (710,7000–23.649,4800 bajo las cotas de asignación). Es aritmética
   comprometida, aunque transportar el 6% dev a TR-1700 sigue siendo
   extrapolación etiquetada.
5. **El disparador de dyn-143 no es robusto.** Baseline 9.665,5563
   (2,2993% de 420.361) supera 4.203,61; mínimo 419 (0,0997%) no; máximo
   55.078 (13,1025%) sí. Sin dyn-142 no se puede decidir si activar dyn-143.
6. **La cola no es despreciable en todos los escenarios.** Su peso pasa de
   9.665,5563 (baseline) a 55.078 (máximo marginal), y el orden
   `shift/timeout/unsupported` cambia entre cotas. El "residual pequeño" es
   una lectura del estimador, no una propiedad medida.

## Qué depende del estimador

1. **Las magnitudes puntuales.** `no-closed-shell` 187.333,7252 puede ser
   11.845–394.158; `unfitted-faces` 47.874,2581 puede ser 4.715–228.006;
   `edge-spline-exceeded` 43.209,9399 puede ser 3.320–223.250. Citar el punto
   como caras por causa no es defendible.
2. **El #1 y la composición del top-3.** El testigo `swap` invierte el #1
   (228.006 > 11.845) y el testigo `loop` cambia el top-3
   (`loop` 43.264 entra, `edge` 3.320 sale). El orden por caras no está
   identificado por los agregados.
3. **La cota literal min/max por STEP.** Es una tasa común por STEP, no un
   reparto por causa: preserva el top-3 pero no puede descartar inversiones.
   `step_rate_max` suma 2.755.248 caras, más que las 433.380 found, así que
   no es una asignación. Los rangos dentro de un STEP son idénticos al orden
   por conteo porque `sum(f menores)` y `sum(f mayores)` son monótonos en
   `f`; eso es una propiedad de la cota, no evidencia de robustez.
4. **La simultaneidad de las cotas marginales.** Sumar mínimos por causa da
   20.299, por debajo del mínimo conjunto 49.920; sumar máximos da 900.492,
   por encima del máximo conjunto 424.794. Las columnas min/max del ranking
   son intervalos marginales, no un escenario conjunto.
5. **El ranking por recuperación esperada.** Con las tasas medidas solo
   `no-closed-shell` es positivo, y su magnitud va de 710,7000 a 23.649,4800
   según la cota de asignación; con tasa 0 todas empatan en 0. El ranking
   de recuperación es, por construcción, el ranking de una sola tasa dev, no
   el de las caras.
6. **MD-Compart y MD-Medio.** El uniforme de MD-Compart (34.923,6000) es
   0,076× del mínimo y 1,625× del máximo; el de MD-Medio (121.711,7225),
   0,064×/1,587×. Son los STEPs donde la media uniforme es más frágil y
   donde una sola asignación mueve miles de caras.

## Consecuencias para los tickets

* **dyn-142 (join por asignación) sigue siendo el prerrequisito.** Esta
  auditoría lo refuerza: sin el mapping parte→causa no se identifica ni el
  #1. Los testigos muestran que el rango no es un artefacto de redondeo.
* **dyn-143 (residual de 10 asignaciones) no se activa con el baseline.**
  El 1% (4.203,61) se cruza en baseline y en el máximo, pero no en el mínimo
  (419). Esperar la medición de dyn-142 es la única decisión defendible.
* **dyn-126 conserva la única recuperación esperada positiva** (11.240,0235
  al 6/100 dev; 710,7000–23.649,4800 bajo cotas). Si esa tasa no transporta a
  TR-1700, la recuperación esperada del top-3 es 0 y la prioridad se sostiene
  por exposición y existencia de ticket, no por ganancia medida.
* **dyn-127/dyn-134p2 y dyn-128p2**: la sensibilidad de caras no cambia sus
  estados medidos (0/99 exactas; sin fase 2). El alcance de diseño de
  dyn-134p2 (145/1.099 = 13,1938%) sigue siendo alcance, no recuperación.
* **El ranking de dyn-141 debe citarse por conteos y tasas**, no por las
  caras puntuales. La tabla de causas por caras es una visualización del
  estimador, no una medición por parte.

## Nota de lectura sobre dyn-141

La nota dyn-141 (líneas 138–141) atribuye 8.072,8869 caras a «1 sola
asignación `loop-role-undecided` en MD-Compart». El CSV comprometido
`dyn-141-per-step-cause.csv` muestra 5.820,6000 para esa asignación y
8.072,8869 para las 4 asignaciones de la causa (MD-Compart 5.820,6000 +
MD-Medio 1.872,4880 + MD-MTU 379,7989). Esta auditoría usa el total de 4; no
se editó ningún artefacto dyn-141.

## Reproducir

```bash
PYTHONPATH=src python3 scripts/triage/build_dyn166_dyn141_sensitivity.py
python3 scripts/triage/build_dyn166_dyn141_sensitivity.py --check
python3 scripts/triage/build_dyn166_dyn141_sensitivity.py --selftest
python3 -m pytest -q tests/test_dyn166_sensitivity.py
```

## Límites

* No hay CSV comprometido que una fallo wave-6 con su stem: los testigos son
  demostraciones de existencia, no el mapping real. Las cotas marginales no
  son simultáneas; las conjuntas del pool sí.
* El 6/100 de dyn-126 es una muestra dev; aplicarlo a TR-1700 es
  extrapolación. dyn-127 mide 0/99 exactas; `edge-spline-exceeded` no tiene
  fase 2 comprometida.
* El reparto 101/101 de la única fila multi-stem es una regla declarada; el
  STEP aporta 1.673 de 433.380 caras y no cambia el top-3.
* No se abrió corpus, OCCT, STEPs ni JSONL runtime; no se tocó `src/` ni
  ningún artefacto dyn-141. Held-out v2 nunca se abre. Solo se comprometen
  CSVs reconstruibles con el builder.
