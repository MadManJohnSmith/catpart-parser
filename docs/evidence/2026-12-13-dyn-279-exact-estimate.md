# dyn-279: estimación honesta del exacto actual sin rerun (2026-12-13)

**Esto no es un rerun del corpus.** No se ejecutó ningún corpus run, no se
abrió held-out v2 y no se leyó ningún payload/STEP/JSONL. Todas las cifras
salen de CSVs comprometidos en `main` y se re-derivan por parte desde
[`estimate_dyn279_exact_refresh.py`](../../scripts/triage/estimate_dyn279_exact_refresh.py);
el script cruza cada conteo por parte contra el summary CSV de su ticket y
falla si difieren. La tabla de reconciliación vive en
[`dyn-279-exact-estimate.csv`](data/dyn-279-exact-estimate.csv).

## Reconciliación

| ticket | causa dyn-125 | población dyn-125 | medido | exacto antes (brazo base) | exacto después | ganancia vs. brazo base | ganancia vs. dyn-125 | pérdidas medidas | regresión medida / pérdidas |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline dyn-125 | — | 1.381 | 1.381 | — | 530 | — | — | — | — |
| dyn-126 | `no-closed-shell` | 311 | 100 (muestra) | 4 | 10 | **+6** | 10 | 0 | 200 / 0 |
| dyn-128 p2 | `edge-spline-exceeded` | 134 | 134 (cohorte completa) | 11 | 34 | **+23** | 34 | 0 | 150 / 0 |
| dyn-131 p2 | `validation_failed` (targets diseñados) | 13 | 13 | 1 | 3 | **+2** | 3 | 0 | 150 / 0 |
| dyn-134 p2 | `unfitted-faces` | 298 | 99 (muestra) | 0 | 2 | **+2** | 2 | 0 | 160 / 0 |

Dos sumas, dos anclas contables distintas:

| suma | composición | resultado | % aritmético (no medido) |
|---|---|---:|---:|
| causal (ganancias vs. brazo base de cada ticket) | 530 + 6 + 23 + 2 + 2 | **563/1381** | 40,7676% |
| anclada a dyn-125 (exactos después menos exactos en dyn-125, por cohorte) | 530 + 10 + 34 + 3 + 2 | **579/1381** | 41,9261% |

La diferencia (16) no es ganancia de ninguno de los cuatro tickets: son
partes que ya eran `exact_ok` en el brazo base de la rama medidora pero no
en dyn-125 (4 en dyn-126, 11 en dyn-128p2, 1 en dyn-131p2), es decir,
efectos de merges intermedios entre dyn-125 y cada base de rama, no
atribuidos acá. El intervalo honesto de reconciliación es **[563, 579]**:
el valor causal estricto en el extremo bajo y la variante anclada a
dyn-125 en el alto. **No es un intervalo de confianza ni una cota sobre
lo que daría un rerun** (ver abajo). Ningún porcentaje de esta nota es el
resultado de un rerun no ejecutado: son cocientes aritméticos de las
sumas anteriores.

## Solapes entre cohortes (computados por sha256, no afirmados)

El script computa las intersecciones sha256 entre los conjuntos ganados
y entre las cohortes medidas de los cuatro tickets. Resultado: **todas
cero** (6 pares de conjuntos ganados y 6 pares de cohortes, fila
`gained_set_overlaps` del CSV). La razón estructural es que cada
cohorte se seleccionó por una `primary_cause` distinta del run dyn-125
(`no-closed-shell`, `edge-spline-exceeded`, `validation_failed`,
`unfitted-faces`), y la causa primaria dyn-125 es única por parte.
Ninguna ganancia causal era `exact_ok` en dyn-125 (verificado parte por
parte).

Dos matices que no rompen la disyunción pero se registran para que no
se lean de más:

- Una de las dos ganancias de dyn-134p2 lleva `census_band =
  no_closed_shell` en dyn-125, y 3 filas de su cohorte rechazan como
  `edge-spline-exceeded` en el brazo *antes* de dyn-134 (su HEAD ya
  incluía merges posteriores). La disyunción se sostiene por la causa
  primaria dyn-125 de selección (`unfitted-faces` en las 99), no por la
  banda del censo ni por la causa al HEAD de cada ticket.
- Que los conjuntos ganados sean disjuntos no implica que las cohortes
  potenciales lo sean para siempre: una parte no ganada de una cohorte
  podría ser ganado por el mecanismo de otro ticket en un rerun
  combinado. Las mediciones son de un mecanismo por vez, cada una
  contra su brazo base en su propio HEAD.

## Por qué la suma no es un rerun

1. **HEADs y brazos distintos.** Cada ganancia es antes/después dentro
   de su rama (`*_no_rescue`, `same_base`, `emit_exact_step_no_decoded`
   según el ticket), no contra el código de dyn-125 ni contra el código
   actual de `main`. Los cuatro mecanismos mergeados nunca corrieron
   juntos sobre las 1.381 partes.
2. **Muestras, no cohortes completas.** dyn-126 midió 100 de 311
   (quedan 211 sin medir) y dyn-134p2 midió 99 de 298 (quedan 199).
   dyn-131p2 midió sus 13 targets diseñados, no toda la población
   `validation_failed` de dyn-125. Solo dyn-128p2 midió su cohorte
   completa. Un rerun podría encontrar más ganancias en esos restos.
3. **Pérdidas solo medidas en muestras de regresión.** Las muestras
   (200/150/150/160 partes, con 0 pérdidas en todas) no cubren las 530
   partes exactas de dyn-125 ni interacciones entre mecanismos al
   combinarse. Un rerun podría encontrar pérdidas no observadas y caer
   por debajo de 563.
4. **Cambios intermedios no enumerados.** Los 16 del extremo anclado
   prueban que entre dyn-125 y cada base de rama hubo merges que ya
   convertían partes; entre la última medición y el `main` actual
   puede haber más efectos, en cualquier dirección, que esta nota no
   atribuye.

Por (2) y (4) el rerun verdadero puede superar 579; por (3) puede bajar
de 563. El intervalo [563, 579] acota únicamente la distancia entre las
dos contabilidades de la evidencia comprometida, que es lo único que
los CSVs permiten afirmar.

## Reproducción y gates

```bash
python3 scripts/triage/estimate_dyn279_exact_refresh.py           # regenera el CSV
python3 scripts/triage/estimate_dyn279_exact_refresh.py --check   # verifica el CSV
python3 -m pytest tests/test_dyn279_exact_estimate.py -q
ruff check scripts/triage/estimate_dyn279_exact_refresh.py tests/test_dyn279_exact_estimate.py
```

Gates corridos en local (CSV-only, liviano; sin corpus, sin VM):
script en modo `--check`, pytest del test nuevo y `ruff check` sobre
ambos archivos. El corpus completo no se ejecutó en ningún lado.
