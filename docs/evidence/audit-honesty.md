# Auditoría de honestidad de las métricas — catpart-parser (2026-11-29)

**Auditor**: revisión técnica escéptica, sin cambios de código ni de gates.
**Base**: `origin/main` `49880e5`; fila aceptada `fitness/reports/20261125T161156Z-c85026.json`
(L1 dev 1,745/1,751; L2 dev 1,247/1,381 = 90.30 %; held-out 57/61; L3 23/23).
**Método**: lectura de las notas de evidencia y CSV citados, recomputación desde
`fitness/history.jsonl`, los reportes por corrida y `manifests/corpus-manifest.csv`.
Todo número de abajo sale de esos artefactos; los scripts de recomputación son
one-liners sobre JSON/CSV commiteados (sin corpus). Donde un número requiere el
corpus y no se re-midió, se dice.

Pregunta guía: *¿qué le diría este número a un ingeniero CAD que va a abrir su
pieza?* Un número es "inflado" si sugiere más de lo que el visor entrega.

---

## 0. Hallazgo transversal: L2 mide hoy "hay malla", no "la malla es correcta"

- El gate L2 (`src/catpart/fitness/runner.py:323-343`) tiene cuatro chequeos:
  malla no vacía, manifold, bbox finita, degenerados ≤ `MAX_DEGENERATE_TRIANGLES = 0`
  (`runner.py:279`).
- Los dos chequeos de calidad están **garantizados por construcción en el exporter**:
  `mesh.EdgeGuard.admit` (`src/catpart/geometry/mesh.py:66-97`) rechaza toda unidad
  que llevaría una arista a 3+ usos; las rutas filtran miembros degenerados antes de
  contarlos (`extended-header-members-filtered`, `surface-members-filtered`,
  T3 "declined WHOLE" — `2026-11-20-t3-relaxed-facet-families.md`, L1.1
  "adopt only DEGENERATE-FREE" — commit `eb9c983`).
- Medido en la fila aceptada: **los 134 fallos L2 de dev son 100 % "sin malla"**
  (105 `empty-mesh`, 19 `missing-geometry-store`, 10 `empty-geometry-store`);
  **0 `not-manifold`, 0 `degenerate-triangles`, 0 `nonfinite-bbox`**.
- Consecuencia: en el estado actual **L2 ≡ "el exporter emitió ≥ 1 triángulo"**. El
  exporter descarta superficie real para que "manifold" pase (ver §1.3). Ninguna de
  las dos cosas es trampa —está documentada y es fail-closed— pero el nombre
  "geometry-sanity" sobrevende: no mide completitud, ni distancia a la verdad, ni
  dimensiones.

---

## 1. El salto L2 79.51 % → 90.30 % (+149 piezas dev)

Recomputado: fila `20261119T091806Z-c1fb47` (1,098/1,381) → `20261125T161156Z-c85026`
(1,247/1,381): **149 fail→pass, 0 pass→fail**. Atribución por la corrida aceptada
en la que cada pieza voltea (commit que registró la fila) y por su firma de warnings
en el último reporte:

| Corrida (commit) | +piezas | Mecanismo | Clase |
|---|---:|---|---|
| `20261120T183229Z-d503ff` (`33597e3`, T1/T2) | 15 | **Relajación de grillas**: filas de estaciones casi duplicadas colapsan a la primera, celdas de área cero se descartan (`grid._relaxed_triangles`, `src/catpart/geometry/grid.py:474`); la conectividad de grilla es **inferencia "candidate"** por la propia nota (`2026-11-19-grid-meshing.md`: "the connectivity is an inference (candidate) by construction, never a decoded surface") | **(b)** |
| `20261120T205938Z-6bbd19` (`101beb3`, #62) + `20261120T221222Z-6aa551` (`01b4efe`, #64) | 9 + 2 | Voto de ancho de referencias por registro; admisión de la forma escapada P1g de la cabecera extendida | (a) con guard; ver §4 (#64 = 2 piezas) |
| `20261121T022927Z-cfb51d` (`9d89caf`, #63) | 13 | Sub-registros `CATSurfacicRep` como `CAT3DFaceGP` (`d2 d2 51`), ley de bytes con gate estricto por sub-registro | **(a)** |
| `20261121T103944Z-d2c9ff` (`02d2778`, Fase 3) | 1 | L1 relist skip (#70) + tiebreak de absorción (#72) | (b) tiebreak; 1 pieza (§4) |
| `20261124T125633Z-38c46d` (`17ba137`) | 29 | 12 B-spline E5 (`0x00e7`, W3/W15), 13 con loops dup-pin (W17 "U4 emission law adopted — the weld splits the writer's degenerate quads instead of refusing the loop", `3cb5209`), 1 bag-rep, 3 sin firma | mixto: 12 (a) superficies exactas **sin recortar**; 13 **(b)** |
| `20261125T161156Z-c85026` (`d93393e`, W26) | 80 | Nodo compacto `CAT3DFaceGP` en `CATSeeBodyCont` con gates walk-exact + cierre byte-exacto | **(a)** — pero ver abajo |
| **Total** | **149** | | **(a) ≈ 105–114 · (b) ≈ 35–44** |

(a) = estructura binaria nueva decodificada con gates exactos; (b) = inferencia,
relajación de una regla previa o tiebreak heurístico. El rango refleja los 9 de #62 y
los 3 sin firma, que mezclan ambas.

### 1.1 Lo que (a) no garantiza

- **W26 (80 piezas)**: mediana **164 triángulos** por pieza; solo **23/80 cerradas**
  (`2026-11-24-seebody-compact-face-gp.md`, tabla "Census"). La ruta decodifica la
  teselación de visualización de CATIA, pero **no existe oráculo de completitud** para
  estas piezas: no se sabe qué fracción de la pieza representa la malla emitida.
- **B-spline E5 / `a5 03 34`**: superficies exactas teseladas **sin recorte y sin
  soldadura** ("No topology joins … a collection of sheets" — `2026-11-19-surface-tessellation.md` §5).
  Un parche sin recortar puede mostrar **más** superficie que la cara real.

### 1.2 La inferencia más pesada del pipeline: dup-pin (U4-D)

- Ley: un skip-slot referenciado por un loop se suelda al vértice escrito inmediatamente
  anterior (`_e0b_dup_pin`, `src/catpart/geometry/composite.py:1507`; condición
  "the record carries no normal, **or** … coplanar at `PLANE_TOL`" = 2e-3,
  `curves.py:74`).
- Su propia evidencia (`2026-11-12-curve-entry-analysis.md` §3): acierta 95.6 % de los
  loops verificables contra 98.9 % del control — **"good, not law-grade"** — y **90.4 %
  de los loops soldados no traen normal** (no verificables). La restricción original
  (solo verificables y solo en stores vacíos) se revirtió por decisión del owner en el
  stage 15 (`2026-11-13-stage15-two-levers.md`: "owner-authorized overturn").
- Alcance hoy: **788 de 1,304 piezas L2-pass (60 %)** llevan
  `curve-entry-loops-exported-dup-pin` (dev: 732/1,247). No hay ablación medida de
  cuántas fallarían o cambiarían de área sin la ley.

### 1.3 ¿Se descartan triángulos o se alteran dimensiones para pasar "manifold"?

- **Se descartan, sí, de forma nombrada**: `primary-loop-manifold-skip` (loops ≤ 1 % del
  área que sobre-usan una arista; 14 piezas pass), `extended-header-geometry-declined`
  (registros cuyo aporte rompería manifold; 36 piezas pass), `EdgeGuard` en cada ruta.
  Es pérdida de superficie real elegida para preservar el invariante del gate.
- **No se alteran dimensiones**: `coordinate-duplicate-dedup` quita triángulos listados
  dos veces por coordenada (área única preservada: 11,852.26 mm² en `545707b9`,
  `2026-11-18-coordinate-duplicate-dedup.md` §1); el weld no crea vértices. La bbox de
  Audi R8 coincide con la referencia a 0.0007 mm (`bench_results.json`).
- Riesgo: el gate no puede ver la superficie descartada. Una pieza con la mitad de sus
  caras rechazadas por `EdgeGuard` pasa igual.

---

## 2. Fidelidad vs. sanity gate (oráculos externos)

> **Corrección (Fase 3, 2026-11-29):** re-medido sobre el decodificador actual
> (`src/` = `e18e832`), el faltante neto es **0.02 % (Audi) y 0.00 % (Ducati)**,
> sin vértices a más de 1 mm. Las cifras de 12–17 % de esta tabla pertenecen a
> `65b7a0e` y no deben citarse como estado actual. Sin `dup-pin` el faltante
> sería del 21.54 % y el 6.56 %. Ver
> [`2026-11-29-phase3-dup-pin-ablation.md`](2026-11-29-phase3-dup-pin-ablation.md).

Medido por W12 en base `65b7a0e` (2026-11-22, **antes** de la ley 4-bit y de W26; no
re-medido en `49880e5`):

| Par | L2 | Área ours/ref | Triángulos ours / ref | Faltante (identidad de triángulo, W12) | Registros rechazados (top) |
|---|---|---:|---|---|---|
| Audi R8 | pass | **0.8775** | 174,319 / 225,973 | neto 5.64 M mm² (12.25 %); top cluster = cuarto delantero 1.80 M mm² / 34,635 tris | 137 filas: `0x41 ext law6` ×107, `0x4f` ×4, `0x47` ×3 |
| Ducati Motor | pass | **0.828** | 164,036 / — (23 degenerados en el bench; W7-B los llevó a 0) | neto 384,254 mm² (17.2 %) en 1,586 clusters | 1,034 filas: `0x41 ext law6` ×931, `0x42 short` ×22 |
| Dodge Challenger | pass | n/a | 2,496,624 / 435,988 | **0/435,988** triángulos de referencia emparejados; extensión 10.16× | 236 filas; W20: la referencia es otra teselación independiente → **el par no sirve de oráculo** |

- Las dos piezas con oráculo válido **pasan L2 con 12–17 % de área faltante**. Los
  vértices están (Hausdorff de vértices 0.0007 mm en Audi); lo que falta es
  **conectividad** (registros `0x41` declinados).
- Ensambles (W5/W9, snapshot Submarino): de 26 instancias que el STEP exporta rotadas,
  **14 se colocan con error de rotación 0.000°**, 9 quedan `undecodable` (clasificadas,
  correcto) y **3 se muestran como `identity` aunque el STEP las rota**
  (`MD-escape-mtu-B2YR`, `MD-base-motor-01` ×2 — `w9-step-oracle-join-claims.csv`,
  detail "STEP moves this instance; the walk status is identity"; reconocido en
  `2026-11-22-w9-step-assemblies.md` como "known fail-closed cost"). Bajo la cláusula 3
  de la Assembly Bar ("zero identity-fallback masking") esas 3 deberían mostrarse como
  `undecodable`, no como identidad decodificada. W5: 5 placements sobreviven de 24 tras
  el oráculo (`w5-oracle-placement-claims.csv`: 17 `placed→identity`, 34
  `undecodable→identity` confirmadas por STEP).

### 2.1 Métrica de fidelidad propuesta (separada del gate, nunca lo reemplaza)

Nivel **F** reportado junto a L2, por pieza, con tres familias:

1. **Con oráculo externo (STEP/STL emparejado)** — `F_ext`:
   área ours/ref; fracción de triángulos de referencia emparejados por identidad µm
   (método W12, `2026-11-22-w12-inverse-oracle.md` §2, con su ecuación de conservación);
   Hausdorff p95/máx en **ambas** direcciones (ref→ours mide faltantes, ours→ref mide
   inventado); ratio de diagonal de bbox; nº de componentes conexos ours vs ref; volumen
   con signo cuando ambos están cerrados. Gate de validez del par: si < 50 % de
   triángulos emparejan y la bbox no coincide, el par se marca "oráculo inválido"
   (caso Dodge) en vez de puntuar.
2. **Sin oráculo, completitud interna** — `F_int`: fracción de registros decodificados
   que se exportan (aceptados / candidatos, por ruta), área declinada estimada por
   `EdgeGuard`/seam (ya contada en warnings, falta el mm²), fracción de vértices del pool
   usados (`used_written_vertex_fraction`, Audi 0.897), aristas de borde por mm².
3. **Cruce de rutas independientes** — `F_x`: donde una pieza trae teselación y B-rep
   exacta (E5 analítico), distancia de la superficie exacta a la malla (prototipo en
   `~/.local/state/catpart-parser/census-1128/plan-punto4.md`: cilindros p95 0.0015 mm en
   `Board~U5Q5`); dos decodificaciones independientes que coinciden son la mejor
   evidencia disponible sin CATIA.

Publicar F como distribución (mediana, p10, nº piezas con oráculo), no como un escalar
que se pueda escalar.

---

## 3. Sesgo de corpus, held-out y deriva de versión

### 3.1 L1/L2 por versión (fila `c85026`)

| Versión | Split | L1 | L2 |
|---|---|---:|---:|
| R15 | dev | 29/29 | 11/15 (73.3 %) |
| R16 | dev | 86/86 | 62/68 (91.2 %) |
| R17 | dev | 62/62 | 40/46 (87.0 %) |
| R18 | dev | 54/54 | **14/29 (48.3 %)** |
| R19 | dev | 649/649 | 536/544 (98.5 %) |
| R20 | dev | 181/181 | 153/155 (98.7 %) |
| R20 | held-out | 8/8 | **4/8 (50.0 %)** |
| R21 | dev | 290/290 | 236/249 (94.8 %) |
| R21 | held-out | 65/65 | 53/53 (100 %) |
| R23 | dev | 17/17 | 13/14 |
| R24 | dev | 33/33 | 15/16 |
| R25/R26/R28/R32 | dev | 6/6 | 5/5 |
| sin marcador (pre-R15) | dev | 338/344 | **162/240 (67.5 %)** |

- El 90.30 % es sobre todo R19–R21 (925/948 = 97.6 %). Las piezas pre-R15 (V5R8–R14,
  sin `CNEXTINFOS`; el detector de versión `src/catpart/version.py` no las ve) pasan el
  67.5 % y R18 el 48.3 %.

### 3.2 El held-out no puede detectar este sesgo

- **El held-out entero es un solo repositorio** (`Guilherme115/Motor-V6`, 61 piezas),
  **solo R20/R21, 0 piezas pre-R15**. Dev: 11 repos, 17.4 % pre-R15.
- Tamaño: el held-out es **4.2 % de las piezas** (61/1,442; 73/1,824 archivos = 4.0 %),
  no el "~19 %" que fija ADR-0001 (`docs/adr/0001-fitness-protocol.md:6`).
- Por qué no se mueve: sus 4 fallos (`Correia 1`, `Correia 2`, `Base (2)`, `Part 3`,
  todos R20) son la variante composite U3 que W2-B cerró como negativo
  (`2026-11-22-w2b-element-region.md`); ninguna de las rutas que subieron dev (W26,
  E5, grillas) aplica a ese repo. El "held-out plano" no prueba ausencia de
  sobreajuste: prueba que el held-out no contiene las familias que se escalaron.
- No hay sesgo de "simplicidad" en tamaño (mediana 312 KB vs 171 KB dev), sí sesgo de
  **autor/versión**: un solo flujo de trabajo de un solo diseñador.

---

## 4. Ablación de heurísticas y paridad Rust/WASM

### 4.1 Rutas/leyes con ≤ 3 piezas de efecto medido

| Ley / ruta | Efecto medido en el corpus | Fuente |
|---|---|---|
| #64 forma escapada P1g de cabecera extendida | **+2** dev | fila `6aa551` |
| Fase 3: relist skip (#70) + tiebreak (#72) | **+1** dev | fila `d2c9ff` |
| L1.1 "degenerate-free" | "one corpus adopter" | commit `eb9c983` |
| T3 familias relajadas `0x44/0x41` | **0** (fila `20261120T192800Z-c3cb79` rechazada por no-regret, "nothing rose"; la ruta quedó shipped) | `2026-11-20-t3-relaxed-facet-families.md` |
| `surface-members-filtered` | 2 piezas pass | reporte `c85026` |
| W9 ley R (rotation witness) | 2 placements (MB81) | `2026-11-22-w9-step-assemblies.md` |
| `acc-Cont-Lft` gate | 1 pieza (Submarino) | `2026-11-25-acc-cont-lft-single-rep.md` |
| W4 `0x50` counter-table | +1 dev | marathon status |

Cada una tiene evidencia byte-level y test sintético, pero **una ley que mueve 1–2
archivos es indistinguible de un parche por archivo** hasta que otra pieza la confirme.
Ninguna se re-validó en el held-out (no aplica: el held-out no tiene esas familias).
Propuesta: marcar estas leyes como `candidate` en un registro de leyes con su conteo de
adoptantes y un umbral (p. ej. ≥ 5 piezas de ≥ 2 repos) para llamarlas "ley".

### 4.2 Paridad Rust/WASM

- Última paridad de **corpus completo**: W7-B, `head_ia` 1,413/1,413 (2026-11-22,
  `marathon/2026-11-22-round-v3-close.md:24`). Desde entonces solo hay paridad **por
  cambio** (W26: 80/80 filas + 3 anclas, `2026-11-24-seebody-compact-face-gp.md` §"Python ≡ Rust";
  4-bit: sus partes). **No hay corrida de paridad sobre las 1,442 piezas después de
  W3/W15/W17/W1-B/W10/W26.**
- El README cita "Rust/Python fidelity 3,266/3,266" — es la corrida del **2026-11-14**
  (`2026-11-14-v6-fidelity-full-corpus.md`), muy anterior al estado actual.
- **Colores nativos**: Python expone `native_color_count` en el resumen
  (`src/catpart/geometry/export.py:727`); el WASM expone `triColors`
  (`port/src/wasm_boundary.rs`). El harness de fidelidad compara resumen + PLY, **no
  `triColors`**, y no hay aserción Playwright de colores ni del crease 28°
  (`2026-11-25-unsynthesized-findings.md` §3). Paridad de colores: **no verificada**.
- El WASM publicado sí se reconstruyó con W26 (`d93393e` toca `port/pkg/port_bg.wasm` y
  `site/viewer/pkg/port_bg.wasm`).

---

## 5. Correcciones de honestidad propuestas (README.md, README.es.md, gh-pages)

Diff propuesto para `README.md` (análogo en `README.es.md`; no aplicado):

```diff
@@ ## What works today
-| **L2 — mesh export** (`catpart-export` → binary PLY) | 90.30% Dev (1,247/1,381), 57/61 held-out; Phase 4 closed 2026-11-13 at 74.80%, raised by ... |
+| **L2 — mesh export** (`catpart-export` → binary PLY) | 90.30% Dev (1,247/1,381) produce a non-empty manifold mesh; 57/61 held-out (one repository, R20/R21 only). **L2 is a sanity gate, not fidelity**: of the 1,247 passes, 467 carry no loss or inference warning, 121 report declined/unexported geometry, 732 use the dup-pin weld inference. Where an external reference exists, passing parts miss 12–17% of the surface (Audi R8 0.878, Ducati Motor 0.828 area ratio). |
-| **Part viewer** (WASM, in the browser) | Rust/Python fidelity 3,266/3,266 (0 mismatches, full dual-slice corpus run); ... |
+| **Part viewer** (WASM, in the browser) | Rust/Python fidelity 3,266/3,266 on the 2026-11-14 tree; later decoders verified per change (no full-corpus parity run since 2026-11-22); native colors not covered by the parity harness. ... |
-| **L3 — B-rep constructs** | 23/23 frozen constructs resolved (14 decoded, 9 closed with published ceilings), L3 23/23 accepted — Phase 7 closed 2026-11-18 |
+| **L3 — B-rep constructs** | Of the 23 frozen constructs: 14 decoded (quadrics are recognized from the tessellation, not read as exact records), 3 documented negative, 6 documented open (torus, revolution, extrusion, parabola, hyperbola, trimmed curve). **No exact B-rep: exact STEP solids 0/1,442.** |
@@ ## Roadmap
-| L2 | Geometry basics: meshes and curves exportable to STEP or renderable | closed at 74.80% (bar re-adjusted); now 90.30% (run 20261125T161156Z-c85026) |
+| L2 | Meshes for viewing; **faceted STEP only (triangles, not exact B-rep)** | closed at 74.80% (bar re-adjusted down from 80%); current rate 90.30% (run 20261125T161156Z-c85026) |
-| L3 | B-rep constructs: topology graph + STEP (facet subset; exact solids 0/1,442) | closed 2026-11-18 — 23/23 constructs, L3 23/23 |
+| L3 | B-rep constructs: topology graph + **faceted** STEP (exact solids 0/1,442) | closed 2026-11-18 as construct coverage (14 decoded / 3 negative / 6 open) |
+
+## Scope and terminal state (ADR-0004)
+
+The project is closed at its terminal state: a read-only viewer and faceted exporter.
+It does not recover the feature tree, parameters or exact B-rep, and no maintenance is
+promised ([ADR-0004](docs/adr/0004-terminal-state-web-viewer.md)).
+
+## When NOT to use this
+
+- To get **exact geometry** (STEP AP203/214 B-rep, dimensions for manufacturing): output
+  is triangles; exact solids are 0/1,442.
+- To **measure** or inspect tolerances: a passing part may miss 12–17% of its surface
+  without any error; check the warnings in the export summary.
+- For **CATIA V5 R18 or pre-R15 files**: L2 pass rates are 48% and 68%.
+- For **assemblies with rotated instances** that the binary cannot attribute: 3 of 26
+  oracle-rotated instances are shown at identity.
+- As a converter of record: there is no ground truth for most parts.
+
+## L2 by version and quality
+
+| Version | L2 pass | complete (no loss warning) | partial / inferred |
+|---|---:|---:|---:|
+| R19–R21 | 925/948 (97.6%) | … | … |
+| R15–R18 | 127/158 (80.4%) | … | … |
+| pre-R15 (no version marker) | 162/240 (67.5%) | … | … |
```

Para gh-pages (`site/index.html`):

- Línea 35: `bar re-adjusted 90.30%` → **`current rate · bar re-adjusted to 74.80% (2026-11-13)`**. El
  90.30 % no es una barra.
- Línea 49: `original 80% bar · re-adjusted to 90.30% at close` → **`original 80% bar · re-adjusted
  to the 74.80% ceiling at the Phase 4 close`**.
- Líneas 86/89: `meshes exportable to STEP` → `meshes (faceted STEP)`; `23/23 resolved ·
  closed` → `14 decoded · 3 negative · 6 open`.
- Línea 36: `57 / 61 unseen parts` → añadir `(one repository, R20/R21)`.
- Añadir la tabla por versión y la fila de fidelidad externa (Audi/Ducati) junto al L2.

---

## Clasificación final

### [BLOQUEOS REALES]

1. **El sitio publica una afirmación falsa**: "bar re-adjusted 90.30 %" / "re-adjusted to
   90.30 % at close" (`site/index.html:35,49`). La barra se reajustó *a la baja*; 90.30 %
   es la tasa actual.
2. **3 instancias de ensamble se muestran como identidad aunque el oráculo STEP las rota**
   (`w9-step-oracle-join-claims.csv`). Contradice la cláusula 3 de la Assembly Bar; deben
   clasificarse `undecodable`.
3. **El held-out no cumple ADR-0001**: 4.2 % de las piezas (no ~19 %), un solo repositorio,
   0 piezas pre-R15. Hoy no puede detectar sobreajuste a las familias que se escalaron.
4. **L2 se presenta como calidad geométrica y hoy solo mide "malla no vacía"**: 0 fallos
   de manifold/degenerado porque el exporter los impide por construcción; piezas con
   12–17 % de área faltante pasan.

### [DEUDA DE INGENIERÍA]

1. **dup-pin (U4-D)** sostiene loops en 788/1,304 piezas pass con 90.4 % de loops no
   verificables y precisión 95.6 % ("not law-grade"). Falta una ablación medida (L2 y mm²
   con y sin la ley) y un oráculo que la confirme o la acote.
2. **No hay paridad Rust/Python de corpus completo** desde 2026-11-22; la paridad de
   colores nativos no existe. El README cita una corrida del 2026-11-14.
3. **Oráculos de fidelidad sin re-medir** tras la ley 4-bit y W26 (W12 es de `65b7a0e`).
4. **Superficie descartada sin cuantificar en mm²**: `primary-loop-manifold-skip`,
   `extended-header-geometry-declined`, `EdgeGuard` — se nombran pero no se mide el área.
5. **B-spline sin recortar**: puede mostrar superficie de más; ningún chequeo lo detecta.
6. **Leyes con 0–2 adoptantes shipped** (T3 con fila rechazada, #64, Fase 3, L1.1): sin
   registro de "candidate vs ley".
7. **Detector de versión ciego a pre-R15** (`CNEXTINFOS`): 240 piezas dev reportadas
   como `unknown` cuando 38+ traen tokens V5R8–R14.

### [MEJORAS OPCIONALES]

1. Nivel **F** de fidelidad (§2.1) publicado como distribución junto a L2.
2. Tabla L2 por versión y por calidad (completo / parcial / inferido) en README y sitio.
3. Sección "When NOT to use this" y alcance terminal ADR-0004 explícito.
4. Rehacer el split held-out por autor con cuotas por versión (incluir pre-R15 y R18) y
   re-baselinear con las dos cifras publicadas, sin presentarlo como subida.
5. Cruce E5-exacto ↔ malla (`F_x`) como oráculo interno para las 80 piezas W26 y las
   B-spline sin recortar.
