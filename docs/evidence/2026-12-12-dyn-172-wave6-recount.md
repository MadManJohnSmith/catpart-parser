# dyn-172: recount independiente TR-1700 wave-6 / dyn-130 fase 2

## Resultado

El recount de los CSV comprometidos confirma el veredicto **0/9 STEPs** por
encima de 50% de caras half-cylinder matched. La población contiene 442.668
caras CATIA; 14.098 están matched por half-cylinder (3,18477956%). Los gates
de fase 2 vuelven a dar:

| Medición | Recuento | Resultado del gate |
|---|---:|---|
| `frame_unaligned` | 4 | gate 1 no pasa (objetivo 0) |
| `offset_or_radius_mismatch` + `angle_mismatch` | 8.122 | gate 2 no pasa (objetivo 4.061; floor dyn-26 7.123) |
| STEPs sobre 50% half-cylinder | 0 de 9 | gate 3 no pasa (objetivo 5) |

El gate de regresión de gate 1 sí pasa: ningún STEP pierde caras matched
contra wave 6. Por eso pasa 1 de las 5 filas de gates; las otras cuatro filas
no pasan.

## Recuento independiente

[`audit_dyn172_wave6_recount.py`](../../scripts/triage/audit_dyn172_wave6_recount.py)
lee los resúmenes y tablas por STEP de wave 6 y dyn-130 fase 2, vuelve a sumar
las métricas desde las nueve filas y contrasta los gates, el taxonomy, el
techo de población y los CSV de evidencia dyn-130 relacionados. El CSV de
salida contiene un registro por comprobación:
[`dyn-172-wave6-recount-checks.csv`](data/dyn-172-wave6-recount-checks.csv).

Ejecución local del recount:

```text
python3 scripts/triage/audit_dyn172_wave6_recount.py
checks=688 matches=675 mismatches=0 not_verifiable=13
```

El script fija SHA-256 para las diez entradas que audita. Así, el mismo
recount también detecta si alguno de esos artefactos cambia después de esta
revisión. No leyó ni modificó runtime exports, STEP, JSONL ni held-out v2.

La comparación confirma los valores compartidos en las diez columnas de
resultado por STEP, más el valor wave-6 almacenado en cada fila: 99
comparaciones en total, todas iguales. También compara conteo y fracción de
cada fila de resumen, verifica sus copias wave-6 y deltas, y deriva por
separado los gates desde los CSV fuente.

## Igualdad con wave 6

Los agregados comprometidos sí prueban igualdad semántica en cada campo
compartido por STEP y en cada conteo/fracción del resumen. No prueban la
afirmación literal de **byte-identical** que hace la nota dyn-130: los dos
CSV runtime originales del rerun no están comprometidos, y los CSV
dyn-130-phase2 son agregados derivados que incluyen columnas de comparación.
Por tanto, el resultado de bytes idénticos queda como **no verificable** desde
los artefactos versionados; los valores agregados sí coinciden.

## Cobertura de las cifras de la nota dyn-130

El recount verificó contra CSV los titulares, los cinco valores/estados de
fila de gate, las cifras por STEP, todos los conteos del taxonomy y las
cifras citadas del techo de población. En particular, el techo recalcula a
22.307 / 442.668 = 5,04%; el total matched estricto es 14.019 y el crédito
half-cylinder es 79.

La tabla de comprobaciones deja como `NOT_VERIFIABLE` las cifras o
afirmaciones para las que dyn-130 solo cita datos runtime no comprometidos:

- igualdad byte a byte de los CSV runtime, identidad de oracle/bandas y
  ejecución de tests;
- nombres de ocurrencia únicos y conteos de ramas de asignación (el total de
  961 instancias sí se vuelve a sumar desde `dyn-130-pose-keying.csv`);
- duración, tamaño del oracle y cantidad de exports runtime;
- percentiles de distancia/ángulo, el subconteo de 307 filas cilíndricas
  numéricas, y la clasificación de 81 caras como dentro de banda;
- ejemplos por CATPart que no aparecen completos en los agregados, el estado
  de volumen `skipped_size`, bandas de matcher y la afirmación sobre causas
  que no fallaron dos veces.

El recuento de `dyn-130-placement-evidence.csv` sí respalda los 32 sólidos
oracle y 352 caras de join citados para Nut-Z04 en MD-Control-power-room; el
CSV no informa cuántos sólidos/caras produjo su export. El detalle runtime de
Varrilla tampoco se encuentra en los CSV comprometidos. Estas diferencias
quedan registradas como límites de evidencia, sin inferir sus valores desde
los agregados.

## Artefactos fuente

- [`issue83-wave6-per-step.csv`](data/issue83-wave6-per-step.csv) y
  [`issue83-wave6-summary.csv`](data/issue83-wave6-summary.csv).
- [`dyn-130-phase2-per-step.csv`](data/dyn-130-phase2-per-step.csv),
  [`dyn-130-phase2-summary.csv`](data/dyn-130-phase2-summary.csv) y
  [`dyn-130-phase2-gates.csv`](data/dyn-130-phase2-gates.csv).
- CSVs dyn-130 de taxonomy, población pareada, ceiling, pose keying y
  placement evidence, listados individualmente en el CSV de chequeos.

No se editaron artefactos wave-6 ni dyn-130.
