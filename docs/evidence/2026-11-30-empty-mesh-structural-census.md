# Evidence: censo estructural de los 103 fallos L2 `empty-mesh` del split dev (2026-11-30)

**Date**: 2026-11-30
**Status**: COMPLETE como censo de metadatos (sin corpus: esta máquina no lo
tiene). Nombra el subgrupo homogéneo más grande del population y deja las
tres pruebas que lo confirmarían en la máquina con corpus. Nada aquí
sustituye al censo de contenido B-rep de W2 ni al sweep de W13: los cruza.
**Scope**: las 103 filas `l2.failed_check == 'empty-mesh'` del split dev en
el run aceptado
[`fitness/reports/20261129T192008Z-6b280b.json`](../../fitness/reports/20261129T192008Z-6b280b.json)
(+ 4 held-out, censadas pero fuera del análisis). Empalme con el censo
pre-R15 de G3 comprometido en `origin/fleet/g3-prer15-census-r3`.
**Method**: script stdlib read-only
`scripts/triage/empty_mesh_structural_census.py` — cruza el reporte con
`manifests/corpus-manifest.csv` (sha256), con el censo B-rep comprometido
[`data/w2-empty-mesh-baseline.csv`](data/w2-empty-mesh-baseline.csv) (sha16)
y con el sweep [`data/w13-empty-mesh-sweep.csv`](data/w13-empty-mesh-sweep.csv).
Datos: [`data/empty-mesh-structural-census.csv`](data/empty-mesh-structural-census.csv)
(107 filas) y [`data/empty-mesh-structural-census-claims.csv`](data/empty-mesh-structural-census-claims.csv)
(toda cifra de esta nota es una fila `EM-*` allí o aritmética sobre las filas
del censo / del manifest / del reporte). `--selftest` fija las reglas de
agrupación (familia, cuartil, duplicados, joins vacíos) con reporte/manifest
sintéticos.

Labels: **fact** = derivable de un artefacto comprometido; **inference** =
interpretación, razonamiento mostrado; **unknown** = abierto.

---

## 1. Executive summary

| Corte | dev failures | % de 103 |
| :--- | ---: | ---: |
| Familia CAA-doc `SSadayuki/B31CAADoc` (sample 42 + online 34) | **76** | 73.8% |
| + `zhoujason457-stack/CAA_PrjSrc` (árboles `.edu`) → unión CAA-doc | **88** | 85.4% |
| `detected_version == unknown` en el run — **los 52 son CAA-doc** | **52** | 50.5% |
| Clase W2 `empty-brep` (sin store, sin pool, sin facetas) — **los 40 son unknown y CAA-doc** | **40** | 38.8% |
| Clase W2 `store-no-facet` (store localizado, 0 facetas) — 48 de 57 son CAA-doc | 57 | 55.3% |
| `manifest copies>1` — 48 de los 49 son `SSadayuki` | 49 | 47.6% |

**El subgrupo homogéneo más grande: los 88 fallos de material de
documentación/educación CAA** (dos repos de árboles de samples CAA), con el
corte anidado **52 version-unknown (todos CAA-doc)** y dentro de ellos los
40 `empty-brep`. El empalme con G3 es exacto: el manifest actual tiene 236
dev parts `unknown` y 338 filas `unknown` — las mismas cifras del censo
pre-R15 de G3, cuya ley comprometida recupera 178/236 (75%) con 156
pre-R15 (R8-R14). Los 15 fallos fuera de la unión CAA-doc son piezas de
usuario real, todas con versión conocida (R19–R24), y llevan la clase
`pool` en 6 casos. **inference** central: el hueco L2 `empty-mesh` del dev
es, en ~85%, material educativo CAA de escritor viejo (pre-R15 proyectado
en los unknown; R15–R18 en 31 de los 36 known), no piezas mecánicas de
usuario.

## 2. Población y reglas del censo

- Población: 107 filas `empty-mesh` en el reporte (103 dev + 4 held-out) —
  empala con `splits.dev.l2.failed_checks['empty-mesh'] = 103` (EM-01/02).
- Base de cuartiles: 1381 filas `kind=part, split=dev` del manifest — el
  mismo 1381 de `splits.dev.l2.parts` del reporte (EM-03; a nivel de fila el
  reporte marca 1375 con `kind='part'` + sección l2: 6 filas `kind=unknown`
  que el agregado del reporte sí cuenta como parts). El reporte no lleva
  `size_bytes`; el tamaño sale del manifest.
- Regla de familia: `repo` del manifest + primer componente del `path` del
  reporte (p. ej. `SSadayuki/B31CAADoc/sample`); ficha sin directorio →
  `repo` solo.
- Regla de cuartil: rango por tamaño dentro de los 1381, empates por
  (tamaño, sha16); posición <0.25 → Q1, <0.5 → Q2, <0.75 → Q3, si no Q4.
- Duplicados: `dup_manifest_rows` = filas del manifest con el mismo sha256
  (la columna vale 1 en las 107 filas — incluye la propia fila — así que
  ningún sha tiene más de 1 fila, EM-12 = 0);
  `manifest_copies>1` = el contenido aparece en más de una ruta del corpus;
  `dup_in_population` = mismo sha dos veces entre los fallos (0).
- Joins W2/W13 por `sha16`: 103/103 en ambos (EM-06/07).

## 3. Tablas (dev, n=103)

Familias (filas `EM-FAM` del claims CSV):

| Familia | n | unknown | w2 store-no-facet | w2 empty-brep | w2 pool |
| :--- | ---: | ---: | ---: | ---: | ---: |
| SSadayuki/B31CAADoc/sample | 42 | 29 | 24 | 18 | 0 |
| SSadayuki/B31CAADoc/online | 34 | 18 | 17 | 17 | 0 |
| zhoujason457-stack/CAA_PrjSrc/*.edu | 12 | 5 | 7 | 5 | 0 |
| povdoigt/SP-02/CATIA | 6 | 0 | 6 | 0 | 0 |
| dolganin/SO_SPIDAR300/spidar300 | 5 | 0 | 0 | 0 | 5 |
| Apoloo13/ASE_III/diseño_3d | 2 | 0 | 2 | 0 | 0 |
| huanhuan233/CAAclean | 1 | 0 | 1 | 0 | 0 |
| Dictor/HaneulMyo/model | 1 | 0 | 0 | 0 | 1 |
| **Total CAA-doc** | **88** | **52** | **48** | **40** | **0** |
| **Total no-CAA** | **15** | **0** | **9** | **0** | **6** |

Versiones (EM-VER): 52 `unknown`; las 51 known son todas R15–R24 (mínima
V5R15SP0HF0, ninguna pre-R15 conocida). Entre las 36 known de CAA-doc, 31
son R15–R18. Medianas de tamaño: fallos 81,012 B vs 175,222 B de los 1381
(EM-04/05). Cuartiles (EM-Q): **Q1 61, Q2 25, Q3 11, Q4 6** — los fallos
sesgan a fichas pequeñas (las 2 filas kind=unknown también tienen cuartil:
ambas Q2).
Duplicados: 49/103 `copies>1` (48 en SSadayuki) contra 480/1381 (34.8%) de
los dev parts del manifest; el baseline de SSadayuki es 415/534 (77.7%) —
el árbol es intrínsecamente duplicado (aritmética de manifest). W13: los
103 tienen `mesh_now_route = none`.

Held-out (fuera del subgrupo dev): 4 filas de `Guilherme115/Motor-V6`,
V5R20SP0HF0, clase W2 `pool` — otro régimen (modelo real con pool).

## 4. Por qué fallan (hipótesis con evidencia, etiquetada)

1. **fact (W2 comprometido)**: los 40 `empty-brep` no tienen span de store
   localizado, ni pool, ni registros de faceta — solo carrier (curvas/puntos).
   El warning del run en los 103 es `no-surface-display`: el decodificador
   no encontró superficie que teselarse.
2. **fact (empalme G3)**: el manifest actual contiene 236 dev parts
   `unknown` y 338 filas `unknown` — exactamente la población que escaneó el
   censo pre-R15 de G3 (`git show e71476fd --stat`,
   `origin/fleet/g3-prer15-census-r3`): su ley anclada recupera 178/236
   versiones y 156 son pre-R15 (R8-R14) (EM-08/09/10). De esos 236 unknown,
   223 están en `SSadayuki/B31CAADoc` y 235 en la unión CAA-doc (99.6%).
3. **inference**: los 52 unknown de los fallos (todos CAA-doc) son, en su
   mayoría, piezas pre-R15: proyección 52 × (156/236) ≈ **34 pre-R15
   (R8-R14)**, techo 52 × (178/236) ≈ 39 (EM-11). Coherente con las 36
   known de CAA-doc: 31 son R15–R18. El subgrupo CAA-doc falla porque es
   material de escritor viejo cuyo encoding de superficie/facetas no cubren
   las leyes actuales — no porque sea geometría imposible.
4. **inference (dos regímenes dentro del subgrupo)**:
   - los 40 `empty-brep`: o se guardaron sin teselación (piezas de
     documentación CAA sin cuerpo teselado) o la superficie vive en un
     contenedor que el localizador no lee — el censo W2 solo barre
     contenedores localizados por marcador;
   - los 48 `store-no-facet` de CAA-doc: hay store localizado pero 0
     registros de faceta con los marcadores actuales (42/4a/4c) — candidato
     directo a ley de facetas pre-R15.
5. **unknown**: si los 40 `empty-brep` llevan o no bytes de superficie en
   algún contenedor no localizado (el discriminador de las dos ramas del
   punto 4) — es exactamente la prueba 2 de §5.

Valor si el subgrupo se atacara: malla los 88 y el rate L2 dev sube de
90.44% a (1249+88)/1381 = **96.81%** (proyección, no compromiso).

## 5. Pruebas confirmatorias en la máquina con corpus

1. **Versión (barata, decide la hipótesis pre-R15)**: correr
   `scripts/triage/prer15_version_census.py` (rama G3, read-only,
   `--selftest` disponible) sobre los 103 sha16 del censo. Criterio: si los
   ~52 unknown recuperan versión a la tasa del baseline G3 (75%) y caen en
   R8-R14, el subgrupo pre-R15 queda confirmado por ficha; si recuperan
   menos, el hueco es de otra naturaleza.
2. **Contenido (decide la rama del punto 4)**: re-correr
   `w2_empty_mesh_census.py` sobre este reporte y partir el CSV por
   familia/versión; para los 40 `empty-brep`, barrido byte-exhaustivo del
   fichero completo (no solo contenedores localizados) buscando marcadores
   de store/faceta. 0 hits → piezas guardadas sin teselación (ataque =
   clasificador de "sin geometría", no decodificador); hits fuera del span
   → nueva ley de localizador.
3. **Facetas pre-R15 (el ataque de mayor rendimiento)**: para los 48
   `store-no-facet` de CAA-doc, volcar los bytes del span localizado con los
   probes `decode_brep_*` y comparar el inventario de marcadores entre
   known-R15-R18 y unknown/pre-R15; una ley de registro de faceta pre-R15
   que malle ese subconjunto vale ~48 fichas de dev.

## 6. Qué NO discrimina este detector

- La familia es metadato de procedencia, no bytes: NO discrimina por qué
  falta el contenido (sin teselación guardada vs contenedor no localizado
  vs hueco de ley de decodificado) — para eso están las pruebas de §5.
- La clase `w2_content_class` hereda el alcance de W2: barrido por marcador
  de contenedores localizados (42/4a/4c), no barrido byte-exhaustivo.
- `copies>1` cuenta copias en el corpus pero no nombra las rutas duplicadas.
- El cuartil es por rango con empate roto por sha16: fichas de tamaño
  idéntico quedan ordenadas arbitrariamente (documentado en §2).
- La proyección G3 (§4.3) aplica la tasa agregada 156/236 del censo G3 a los
  52 unknown: es aritmética sobre poblaciones que empalman (mismo manifest),
  no una medición por ficha.

## 7. Reproducción

    .venv/bin/python -I scripts/triage/empty_mesh_structural_census.py \
        --report fitness/reports/20261129T192008Z-6b280b.json
    .venv/bin/python -I scripts/triage/empty_mesh_structural_census.py --selftest
    git show e71476fd --stat   # censo pre-R15 de G3 (origin/fleet/g3-prer15-census-r3)
