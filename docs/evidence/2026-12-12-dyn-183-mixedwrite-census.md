# dyn-183: censo VM del residuo de absorción mixed-write (2026-12-12)

**Status**: COMPLETE (diagnóstico, SIN tocar `src/`). Rama
`t3/dyn-183-mixedwrite-residue-census`, base `main @ 6347bcb`.

**Ticket**: `dyn-183`. dyn-168 probó en PalmDown5motors2 que la
precondición de absorción composite (`composite.py:4611-4639`, en
`_decode_mixedwrite`) muere con 1 vértice sin absorber porque rep0
tiene 64.539 pool-distinct vs 64.538 elementos declarados
(`missing == distinct − elem` forzado por pigeonhole), y diseñó un
waiver acotado (no implementado) para ese caso. Antes de cualquier
waiver hay que saber cuántas partes comparten el patrón. Este censo
lo mide sobre el marco dyn-129.

## Veredicto (primero)

**El patrón forzado aparece en exactamente 1 de las 101 partes del
marco: la propia PalmDown5motors2, sobre la que dyn-168 diseñó el
waiver.** Ninguna otra parte del marco alcanza la absorción
mixed-write: 62 no alcanzan decode composite y 38 no tienen store
localizable. No hay ningún otro residuo mixed-write en el marco
(0 reps `otro-residuo`, 0 `forzado-sin-pts-eq`, 0 `no-decoded-rep`
entre spans composite).

Cota honesta de ganancia L2 del waiver: **0 pases medidos, ≤1 parte
concebible**. La única candidata es PalmDown, y su shadow por-rep de
dyn-168 ya midió rep0 `manifold=False, degenerate=1`: el waiver
convirtiendo `empty-mesh` en `not-manifold`/`degenerate-triangles`
es el desenlace esperado, no un pass. El waiver no es una palanca
L2 en este marco; si se shippea, es como tolerancia a un defecto
nombrado de 1 store, con el desenlace de PalmDown medido tras los
post-gates completos, no como ganancia de fitness.

## Marco

Las 101 filas L2-fail del censo dyn-129
(`docs/evidence/data/dyn-129-census.csv`, `l2_status == fail`):
72 `empty-mesh` + 19 `missing-geometry-store` + 10
`empty-geometry-store`, ordenadas por sha256. Censo completo del
marco, sin muestreo.

## Método (`scripts/triage/build_dyn183_mixedwrite_census.py`)

Read-only, sin editar `src/`: sonda externa que replica la
precondición de absorción por rep con entry points shipped
(`store.locate_store` en orden de familias shipped,
`pool.scan_pool_groups`, `composite._scan_token_nodes`,
`composite._rep_node_positions`, `composite._decode_node_mixedwrite`),
más `composite.decode_composite_store` shipped para nombrar dónde
muere la escalera. Única desviación declarada: el filtro de
tolerancia de pools chicos (`distinct ≤ 10.000`, `composite.py:4621-4627`)
se evalúa con early-exit en `NOISE_REL` en vez del scan completo de
`_tol_match` — el booleano (queda si best es `None` o `> NOISE_REL`)
es idéntico.

Por rep, con `missing` post-tolerancia como lo computa el gate:

- `absorbed`: `missing == 0`.
- `patron-forzado` (estricto, la condición del waiver dyn-168):
  `missing > 0`, `missing == distinct − elem` y `len(pts) == elem`.
- `forzado-sin-pts-eq`: igualdad sin `len(pts) == elem` (el waiver
  estricto no lo limpiaría).
- `otro-residuo`: `missing > 0` sin la igualdad forzada.
- `no-decoded-rep`: nodo de rep ausente/emparejado a otro grupo o
  ninguna ley mixed-write lo decodifica.

Por parte: `sin-store` (ningún span localizado por ninguna familia),
`no-alcanza-composite` (span localizado pero ningún span
composite-space alcanza la sonda mixed-write), `patron-forzado`
(todos los reps absorbed o forced con ≥1 forced),
`patron-forzado-parcial`, `otro-residuo`, `absorbed`,
`composite-exported`. Los spans se sondean en orden shipped y la
caminata para en el primer span composite cuyo decode shipped
exporta o muere en absorción.

Cobertura de la ruta unrouted (stage-13, `export.py:1519-1549`): un
span no-composite también puede llegar a `decode_composite_store`
por la segunda oportunidad. El censo cuenta los spans localizados
no-composite con token nodes y con pool+token (`noncomposite_*-span`
en el CSV de partes): hay 44 spans con token nodes pero **0 con
pool groups y token nodes**, así que esa esquina está vacía en el
marco por construcción medida, no por omisión — sin pool no hay
reps que contar en ninguna ruta.

## Resultados

| Veredicto | Partes |
| --- | --- |
| `sin-store` | 38 |
| `no-alcanza-composite` | 62 |
| `patron-forzado` | 1 |
| `patron-forzado-parcial` / `otro-residuo` / `absorbed` / `composite-exported` | 0 |

Por clase dyn-129: de las 72 `empty-mesh`, 52 no alcanzan composite,
19 sin store y 1 (PalmDown) patrón forzado. Las 19
`missing-geometry-store` quedan `sin-store`; las 10
`empty-geometry-store` localizan span pero no composite-space.
Spans localizados: 63 en total (62 no-composite + PalmDown), 0
errores de `pool.scan_pool_groups`.

La única parte con reps (CSV de reps, 3 filas):

| Rep | Ley | elem | pts | distinct | missing | surplus | Clase |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | flat | 64.538 | 64.538 | 64.539 | 1 | 1 | patron-forzado |
| 1 | flat | 14.490 | 14.490 | 14.490 | 0 | 0 | absorbed |
| 2 | flat | 14.493 | 14.493 | 14.493 | 0 | 0 | absorbed |

`decode_composite_store` shipped muere exactamente en la frase de
absorción (`died-at-absorption`, compuesto en `composite.py:3093-3097`)
para esa parte — el waiver limpiaría la precondición de ese store y
de ningún otro del marco.

### Cruce con dyn-151

dyn-151 sondeó 46 partes del marco con leyes locator y encontró
evidencia de pool en exactamente 1 (`pool: 1`): PalmDown. Este
censo reproduce esa lectura desde el path shipped: es el único span
composite-space del marco. Las dos mediciones coinciden en que el
marco dyn-129 es abrumadoramente un marco de stores ausentes o no
composite, no de stores composite que mueren en absorción.

## Qué significa para el waiver

- Aplicabilidad: 1 store en 101 partes del marco (la que motivó el
  diseño). El censo no encuentra ningún segundo beneficiario, ni
  parcial (0 `patron-forzado-parcial`), ni suelto sin `pts == elem`.
- Ganancia L2 honesta: waiver convierte `empty-mesh` en, a lo sumo,
  lo que midan los post-gates de `decode_composite_store` sobre el
  ensamblado completo. El shadow por-rep de dyn-168 para rep0
  (129.208 triángulos, 1 degenerado, `manifold=False`) predice
  `not-manifold`/`degenerate-triangles`, no pass. Contar 1 pass sin
  medir el ensamblado completo sería redondear hacia arriba; este
  censo no lo cuenta.
- Fuera del marco: este censo solo cubre las 101 fallas L2 dyn-129.
  Un store mixed-write que hoy exporta por otra/ruta no se ve
  afectado por el waiver; un store con patrón forzado fuera del
  marco tendría que estar fallando L2 por otra causa para no estar
  acá (la precondición que mata es store-total). La enumeración
  corpus-wide del paso 4 del diseño dyn-168 queda como trabajo
  posible, pero la cota de ganancia sobre el marco de fallas
  conocido es 1 parte, con desenlace probablemente negativo.

## Límites honestos

- La sonda replica la precondición shipped; no implementa el waiver
  ni corre los post-gates bajo waiver. El desenlace L2 de PalmDown
  con waiver sigue sin medirse (dyn-168 midió el shadow por-rep).
- `sin-store` es el resultado de las familias locator shipped, no
  prueba de que la parte no tenga forma (misma lectura que dyn-151).
- `no-alcanza-composite` incluye el caso submedido: spans con token
  nodes sin pool (44), donde la ruta unrouted no tiene reps que
  contar por construcción.
- Held-out v2 no se tocó. Sin binarios, STEPs ni JSONL runtime en
  el commit; solo script, 3 CSVs y esta nota.

## Datos y reproducción

Commiteados:

- `docs/evidence/data/dyn-183-mixedwrite-parts.csv` (101 filas)
- `docs/evidence/data/dyn-183-mixedwrite-reps.csv` (3 filas)
- `docs/evidence/data/dyn-183-mixedwrite-summary.csv` (agregados)
- `scripts/triage/build_dyn183_mixedwrite_census.py`
- `tests/test_dyn183_mixedwrite_census_csvs.py` (recount)

Corrido en la Build VM, foreground, 8 shards + merge:

```bash
cloud-build run --pull .runtime/vm-run/ -- '
  D=.runtime/vm-run; mkdir -p $D; N=8
  for i in 0 1 2 3 4 5 6 7; do
    python3 scripts/triage/build_dyn183_mixedwrite_census.py \
      --corpus-root "$HOME/dev/catpart-corpus" --shard $i --shards $N --out-dir $D \
      > $D/shard-$i.log 2>&1 &
  done; wait
  python3 scripts/triage/build_dyn183_mixedwrite_census.py --merge $D --out-dir $D
'
python3 scripts/triage/build_dyn183_mixedwrite_census.py --check   # CI-safe
```
