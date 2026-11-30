# Factibilidad: geometría exacta (B-rep) en lugar de la teselación

Investigación X1, 2026-11-29. Pregunta: ¿qué tan factible es dejar de producir
triángulos y recuperar la geometría exacta (caras, aristas, superficies
analíticas/NURBS, topología) tal como CATIA la lee?

## 1. Cómo se obtiene hoy la geometría

La teselación **viene ya almacenada dentro del archivo**; el parser no la calcula:

- Records de facetas `01 <mk> <ty> ff` con pool de vértices en los stores
  anidados `CATStdCont` (G1/G2/G3: `src/catpart/geometry/facets.py`,
  `mesh.py`, `pool.py`). El export PLY escribe esa malla decodificada
  (`catpart-export`, `src/catpart/cli.py`; `geometry/export.py`).
- Stream compacto CAT3DFaceGP con tabla LCP de 2 bits en `CATSeeBodyCont`/
  `CATBRepModeContainer` (W26, `docs/evidence/2026-11-24-seebody-compact-face-gp.md`).
- Ley de facetas 4 bits (2026-11-23, `docs/evidence/2026-11-23-unified-4bit-facets.md`).
- Fallback sin facetas y sus clases de error: cuando no hay facetas almacenadas,
  `src/catpart/geometry/surface.py` decodifica superficies B-spline y **las
  tesela** (`no-evaluable-surface`, ruta a5; `src/catpart/geometry/errors.py:36`);
  `untriangulable-grid` es de la ruta grid paralela (`grid.py`), no de
  `surface.py` (`docs/evidence/2026-11-19-grid-meshing.md:4,25`).

## 2. Rastros de geometría exacta ya decodificados en el repo

Ya existe un programa B-rep completo (tickets BR1-BR6, `src/catpart/brep/`):

| Traza exacta | Estado | Cita |
| :--- | :--- | :--- |
| **Superficies B-spline con polos**: grados, nudos, multiplicidades, redes de polos, pesos racionales — 4 gramáticas (`a5 03 34` two-lane, patch, compact; E5 clase `0x00e7` con polos u32 y pesos v-major) | **Decodificadas y evaluadas** (hoy solo para teselar) | `src/catpart/geometry/surface.py`; `docs/evidence/2026-11-19-surface-head.md`, `2026-11-21-surface-compact-head.md`, `2026-11-22-e5-class-table.md` |
| **Curvas exactas del store**: línea `33 32` (40 B f32le), círculo `33 37` (centro+radio), círculo mid-ring `33 33`; tablas de aristas/vértices | Decodificadas parcialmente (semántica de bloques abierta) | `src/catpart/brep/curves.py` (BR3); `docs/evidence/2026-11-17-br3-curves.md` |
| **Caras planas con normal almacenada** (marcadores `0x49/0x4a/0x4c`), loops; offset `d` derivado | Decodificadas | `src/catpart/brep/planar.py` (BR2) |
| **Cuádricas** (cilindro/cono/esfera) | **Reconocidas por ajuste sobre la teselación**, no leídas de parámetros almacenados | `src/catpart/brep/quadrics.py` (BR4) |
| **Grafo de topología** body/lump/shell/face/loop/edge + exportador STEP | Ensamblador y exportador STEP existen | `src/catpart/brep/graph.py`, `step_export.py` (BR6); contrato `docs/agents/br6-graph-design.md` |
| **Diccionario de objetos CGM** (`CGMGeom` exact-model): identidad, id-runs en 1,089/1,089 archivos | Decodificado, **sin payload de coordenadas**; detectores de nudos/pesos NURBS: 0 corridas corpus-wide; ~101.5 MB de bytes CGM sin marco (BR5-06b) | `src/catpart/brep/cgm_nurbs.py`; `docs/evidence/2026-11-17-br5-cgm-nurbs.md` |
| **Caras/loops del dialecto E5** (spec pública cadmpeg CATIA V5, `docs/formats/catia.md` §9 — **ese doc no está en este worktree**) | 104,980 caras medidas corpus-wide; 1,226 sin resolver | `docs/evidence/2026-11-29-reference-plane-only.md`, `2026-11-22-e5-class-table.md` |

Negativas medidas relevantes (`docs/evidence/2026-11-29-reference-plane-only.md`):
44/138 partes L2-fail llevan solo planos de referencia sin acotar (RP-02) y
0/1,304 L2-pass comparten ese veredicto (RP-03): para ellas no hay superficie
acotada en los bytes y una malla solo podría inventarse.

## 3. Escala del trabajo

**(a) Extraer y reportar entidades exactas** — en gran parte ya hecho; queda
exponer las superficies B-spline decodificadas (polos/nudos/pesos) como
producto en vez de descartarlas tras teselar, y reportar curvas/planos del
store. Duración "semanas, no meses": **estimación sin evidencia medida**.
Riesgo: cobertura (abajo).

**(b) Reconstruir un B-rep válido** — el bloqueo duro es el **espacio índice
compuesto**: 1,036/1,317 stores localizados (78.7%) numeran referencias en un
espacio de elementos no decodificado (BR6S-08; 116,057 caras candidatas
inalcanzables, BR6S-23). El grafo solo materializa vértices/caras en stores
pool-only (281/1,317): anclas corpus-wide 66 partes con shell cerrado
(BR6S-04/BR6S-10) y modo exacto STEP 0/76 por construcción
(`br6-graph-design.md` §4, §7). Sin identidad de arista/vértice (BR3 §4) y sin
superficies cuádricas exactas (`CYLINDRICAL_SURFACE` inalcanzable en
`step_export.py`), el B-rep exacto completo está fuera del alcance actual.

**(c) Exportar a STEP AP214/AP242** — `step_export.py` emite un subconjunto
fijado (`MANIFOLD_SOLID_BREP`, `ADVANCED_FACE`, `PLANE`) y **declara
explícitamente que no es una parte AP214 válida de esquema ni tiene
estructura de producto**. Ampliarlo a AP214 es trabajo de semanas
(**estimación sin evidencia**; estructura de producto, unidades ya existen)
pero solo para la fracción pool-only.

**Riesgo principal**: formato propietario sin especificación (BR5/BR6 documentan
negativas constantes); el payload exacto de CATIA aún no se ha enmarcado — el
techo CGM sin enmarcar (~101.5 MB corpus;
`docs/evidence/2026-11-17-br5-cgm-nurbs.md:25,73`) es **donde residiría**:
inferencia del techo medido, no una localización decodificada. **Cobertura**: la fracción exacta alcanzable hoy es minoritaria
(~21% de stores; ~66 partes con shell cerrado de ~1,442 `kind=part`).

**Validación contra referencia**: no existe una referencia exacta corpus-wide.
Hay tres oráculos: (i) los STEP exportados por CATIA del snapshot TR-1700 S42
(9 archivos, W5/W9, con transforms por instancia:
`docs/evidence/2026-11-22-w9-step-assemblies.md`); (ii) re-teselaciones
independientes válidas de Audi R8 y Ducati (match triángulo a triángulo) y una
inválida de Dodge (`docs/evidence/2026-11-29-phase4-fidelity-and-laws.md`,
F_int con distancia superficie-superficie bidireccional); (iii) el protocolo
fitness L2 (dev 1,249/1,381 = 90.44%, W28). Los STEP de CATIA son la única
referencia con geometría exacta y cubren ~1 snapshot, no el corpus.

## 4. Veredicto

**Parcialmente factible a corto plazo**; "leer el archivo como CATIA" completo
es **no factible** hoy: el payload exact-model aún sin enmarcar y el espacio
índice compuesto (78.7% de stores) son los dos bloqueos reales. Del primero, el
techo CGM sin enmarcar (~101.5 MB corpus) es donde residiría (**inferencia**;
`docs/evidence/2026-11-17-br5-cgm-nurbs.md:25,73`). Lo que sí es alcanzable
ya: la geometría exacta **ya decodificada** (superficies B-spline con polos,
caras planas, y curvas solo decodificadas a nivel de layout con semántica
abierta — `src/catpart/brep/curves.py:64-71` no discrimina identidad de
vértice, orientación de segmento ni trim) existe en el árbol y hoy se descarta
al teselar; exponerla y validarla contra los 9 STEP CATIA es el camino con
mejor costo/beneficio.

**Primer experimento (1-2 días)**: para la población submarine/TR-1700 (donde
existen los 9 STEP CATIA), emitir las superficies B-spline decodificadas
(`surface.py`: polos, nudos, pesos) + caras planas BR2 como *inventario exacto*
por parte, y medir contra las superficies `B_SPLINE_SURFACE_WITH_KNOTS` de los
STEP. **Prerrequisitos que faltan para poder medirlo** (revisión independiente,
verificados en el repo): (1) los 9 `.stp` no están en el repo (0 archivos
`.stp` trackeados; solo se citan en
`docs/evidence/2026-11-22-w9-step-assemblies.md`) — hay que traerlos a
fixtures; (2) no hay lector STEP de `B_SPLINE_SURFACE_WITH_KNOTS` —
`step_export.py` solo exporta, el lector hay que escribirlo; (3) `surface.py`
hoy solo corre como fallback sin facetas (`src/catpart/geometry/export.py:215`,
prioridad facets > a5 surface > grid), no como emisor directo del inventario;
(4) falta el emparejamiento cara-cara entre caras STEP y caras del inventario —
primera pieza a implementar. Después: (i) % de caras STEP emparejadas a una
superficie exacta decodificada
(muestreo de puntos de la STEP sobre la superficie .CATPart decodificada,
umbril ~1e-3 mm con la maquinaria de distancia exacta de
`scripts/triage/p4_weld_diagnosis.py` / `scripts/f_int.py`); (ii) p95 de
distancia superficie-superficie. Criterio de éxito medible: >50% de caras
exactas emparejadas en >=5 de 9 partes. Si pasa, la ruta (a)+(c) acotada a esa
población queda demostrada; si no, la fracción exacta del corpus queda
caracterizada como insuficiente y el esfuerzo debe ir al marco del payload
CGMGeom (riesgo alto, indefinido).
