# dyn-177: diseño fail-closed para acelerar `refine-face-groups`

## Alcance y recuento

Diagnóstico basado en `main` en `580ab4f` y el CSV de dyn-143 publicado en
`origin/fleet/dyn-143-exact-timeouts-vm`. El CSV contiene 437 filas y cinco
partes únicas, todas `timeout=true`: cuatro tienen `refine-face-groups` como
etapa más larga; la quinta, `13bb5c0c4961`, vence en `mesh-export` a 300 s.
El nuevo [CSV de recuento](data/dyn-177-refine-speed-checks.csv) conserva por
parte los tiempos de etapa y funciones relevantes. Son tiempos inclusivos de
cProfile; no deben sumarse como costos separados. Los triángulos allí son
censos históricos, no la cardinalidad observada de cada `FaceGroup`.

Dyn-148 informa 2,515.456 s agregados para 32 llamadas a la etapa
`refine-face-groups` (perfil de wave 5); 45,972 llamadas a
`fit:cylinder` consumen 936.014 s. Esos agregados corresponden a una muestra
más amplia y distinta: no son la suma de los cinco perfiles dyn-143. En dyn-143
la suma de las cuatro etapas de refine medidas es 1,096.843 s instrumentados.
Los contadores actuales no exponen cantidad ni tamaños de grupos por pieza, ni
iteraciones/semillas por grupo. El análisis de abajo describe multiplicidades
algorítmicas y complejidad con respecto a esos tamaños, y señala dónde falta
medición.

## Complejidad que revela el código

- `fit_cylinder_group` reúne los triángulos de un grupo, deduplica sus vértices
  (`P` puntos), centra los puntos y, si `P > LARGE_GROUP_POINTS`, obtiene un
  subconjunto representativo `S`; en caso contrario `S=P`.
  [`surface_fit.py:1552`](../../src/catpart/brep/surface_fit.py#L1552)
  calcula la matriz Gram en un recorrido de todos los triángulos `T`; la
  proyección/Kasa y el ranking recorren `S` por cada semilla. El máximo de
  semillas está acotado por `MAX_SEEDS`, pero el número efectivo de candidatos
  que llegan al refinamiento depende de `_seed_search_attempts`, no de un único
  ajuste por grupo. Cada `_cylinder_candidate` hace Kasa, LM con hasta
  `LM_MAX_ITERATIONS`, y vuelve a verificar todos los `P` puntos aunque el LM
  use solo `S`.
  [`surface_fit.py:1609`](../../src/catpart/brep/surface_fit.py#L1609),
  [`surface_fit.py:1328`](../../src/catpart/brep/surface_fit.py#L1328),
  [`surface_fit.py:1374`](../../src/catpart/brep/surface_fit.py#L1374).
  Aproximación por grupo: `O(T + K*S + A*(I*S + P))`, con `K` semillas,
  `A` candidatos realmente ajustados e `I` iteraciones LM. Las constantes
  importan: Jacobiana cilíndrica central de 5 parámetros calcula 10 bloques
  residuales por iteración, cada bloque recorre `S`;
  [`surface_fit.py:1117`](../../src/catpart/brep/surface_fit.py#L1117),
  [`surface_fit.py:1164`](../../src/catpart/brep/surface_fit.py#L1164).
- El LM genérico con `q` parámetros recalcula una base y `2q` evaluaciones de
  residuales por Jacobiana; luego hace evaluaciones adicionales de prueba por
  reintento y, tras cada paso aceptado no convergido, calcula otra Jacobiana.
  Complejidad por iteración aceptada: `O((2q+1)*R + retries*R)` donde `R` es
  costo de evaluar los residuales (normalmente lineal en puntos de muestra).
  [`surface_fit.py:744`](../../src/catpart/brep/surface_fit.py#L744),
  [`surface_fit.py:785`](../../src/catpart/brep/surface_fit.py#L785),
  [`surface_fit.py:811`](../../src/catpart/brep/surface_fit.py#L811),
  [`surface_fit.py:842`](../../src/catpart/brep/surface_fit.py#L842).
  El LM ya conserva la Jacobiana del punto actual entre iteraciones: la calcula
  antes del bucle y al aceptar un paso calcula la siguiente Jacobiana antes de
  continuar. La oportunidad de memoización más segura es pasarle a
  `_numeric_jacobian_generic` el vector de residuos actuales, para que no vuelva
  a evaluar `residual_fn(params)` como bloque base. Eso ahorra como máximo una
  evaluación de residuales por Jacobiana, sin cambiar diferencias centrales.
  Aún debe verificarse identidad de resultados y orden FP.
- `refine_face_groups` llama `_fit_all_groups` primero para cada grupo y de
  nuevo para todos los grupos después de cualquier split; las superficies
  previas solo se reutilizan para objetos/grupos intactos. Los no planos
  reciben fit cilíndrico por pasada. Luego cada grupo sin ajuste recorre
  sucesivamente cono, esfera, toro, revolución y, si está habilitado, B-spline.
  Con `merge_cosurface`, repite la construcción de adyacencia y la selección de
  pares/refit mientras haya progreso. No es un número fijo de pasadas: depende
  de splits y merges, cada uno de los cuales puede cambiar el número y tamaño
  de los grupos.
  [`surface_fit.py:4941`](../../src/catpart/brep/surface_fit.py#L4941),
  [`surface_fit.py:5327`](../../src/catpart/brep/surface_fit.py#L5327),
  [`surface_fit.py:5371`](../../src/catpart/brep/surface_fit.py#L5371),
  [`surface_fit.py:5382`](../../src/catpart/brep/surface_fit.py#L5382),
  [`surface_fit.py:5441`](../../src/catpart/brep/surface_fit.py#L5441).
- Una pasada de `_fit_all_groups` intenta plano para cada grupo y cilindro para
  cada fallo de plano. La complejidad mínima incluye recorrido de todos los
  triángulos de grupos más coste de los fits; cada rebuild posterior puede
  repetirlo. No se puede inferir número exacto de intentos o puntos desde los
  CSV de tiempos actuales.
- `close_shells` es un costo vecino, separado de la etapa refine; no atribuirlo
  a estas propuestas de `surface_fit`. En dyn-143 solo la parte `086a4effaab7`
  consumió 58.104 s en `close_shells`. Eliminarlo no sería una aceleración
  semánticamente equivalente del fit.

## Opciones, ordenadas por riesgo

Ganancias de techo abajo usan solo `dyn-143` y son límites aritméticos
instrumentados, no pronósticos: mejoras compartidas entre funciones se solapan.
Para contexto, función inclusiva `fit_cylinder_group` suma 412.942 s en los
cinco perfiles y `_levenberg_marquardt_generic` 440.617 s; cada una puede
estar anidada dentro de la otra. `refine-face-groups` suma 1,096.843 s en los
cuatro perfiles que la alcanzaron. dyn-148 registra 936.014 s de fit de
cilindro dentro de otro agregado y perfil.

| orden | propuesta | riesgo semántico | medición VM y aceptación | techo desde dyn-143 |
|---|---|---|---|---|
| 1 | Pasar los residuos actuales a `_numeric_jacobian_generic` y reutilizarlos como bloque base, evitando reevaluar `residual_fn(params)` al formar la Jacobiana | Bajo; preservar orden de evaluación, diferencias centrales, `steps`, tolerancias, damping y comparación estricta `trial_cost < cost`. Si un ajuste o `exact_ok` diverge, revertir | En VM, cinco perfiles idénticos, cProfile antes/después y `exact_ok` de cada salida con igualdad de entidad, params/provenance y métricas/artefacto STEP según comparador exacto vigente. Contar evaluaciones residuales por ajuste | Como máximo una evaluación residual por Jacobiana genérica. El CSV muestra 440.617 s inclusivos totales de LM genérico, no separa ese costo; techo absoluto deliberadamente irreal: 440.617 s (40.2% de refine acumulado). El ahorro real sería menor y este total se solapa con otros fits |
| 2 | Early exit únicamente con criterio de convergencia que ya está comprobado en el mismo punto actual; deduplicar condición final existente sin añadir umbrales | Bajo si no cambia el orden de evaluación ni resultados; beneficio marginal porque LM genérico ya corta por residuo exacto y mejora mínima, cilindro por residuo exacto, gradiente, paso/fracaso | Perfil idéntico, contar iteraciones/salidas por criterio, comparar `exact_ok` y salidas bit a bit; ganancia requiere que el perfil pruebe que hay checks duplicados | Cero garantizado; límite útil no se puede extraer sin contar salidas/iteraciones. No introducir cutoff nuevo |
| 3 | Memoizar datos invariantes por grupo durante una llamada (`triangles`, puntos únicos, centrado, bbox, normales/cruces Gram) entre fits de cilindro y etapas posteriores; clave ligada a identidad/inmutabilidad del grupo y vértices | Medio: invalidez de caché si split/merge cambia triángulos o vértices; memoria adicional. No cachear resultado de ajuste dependiente de vecinos/círculos | Perfil VM por cinco perfiles, contadores de construcción/cache hit/miss y memoria pico; exactitud y `exact_ok` iguales, incluidas rutas split/merge | Techo inferior al tiempo atribuible a reconstruir/recorrer esos datos; dyn-143 no separa ese tiempo en CSV, por lo que no asignar cifra. Ganancia máxima observada de refine entero: 1,096.843 s, imposible de alcanzar solo con caché |
| 4 | Reducir `MAX_SEEDS`, `LM_MAX_ITERATIONS` o intentos por grupo, solo tras calibrar tope específico según clase/tamaño | Alto: puede perder un fit antes válido aunque los cinco perfiles de timeout no lo muestren | En VM ejecutar primero los cinco perfiles más `exact_ok` por parte, registrar por grupo puntos, semillas, intentos, iteraciones, criterio de parada y margen de residual; usar cap escalonado. Aceptar solo si cada salida previa `exact_ok` permanece igual; añadir corpus de regresión no-held-out. Nunca mover tolerancias | Límite aritmético global: a lo sumo todo el refine medido, 1,096.843 s (100%); solo como techo. No hay evidencia para cuantificar parte de iteración/semillas recortable |
| 5 | Podar refinamientos de candidato por cotas matemáticas de residuos que prueben que no puede satisfacer exactamente `max_mm <= tol_mm` | Alto: requiere cota válida para todos los puntos, no heurística; mantener el candidato que el algoritmo actual escogería entre empates | VM con contador de podas y verificación dual de cada grupo contra modo referencia. Mismos perfiles y `exact_ok`; revisar especialmente los grupos con semillas múltiples y planos cercanos | Hasta 412.942 s de `fit_cylinder_group` inclusivo en dyn-143, máximo teórico 37.6% del refine acumulado, con solape LM. No es un objetivo alcanzable afirmado |

## Protocolo para cualquier implementación posterior

1. Congelar commit, entorno VM, corpus y comando de los cinco perfiles de
   dyn-143; correr baseline y cambio en foreground con el mismo perfilador y
   límite. Guardar perfiles/CSV por separado, sin incluir STEP, JSONL runtime u
   otros artefactos generados en git.
2. Recoger tiempos por etapa y funciones cProfile, llamadas y contadores
   explícitos por grupo: triángulos, puntos únicos, tamaño de muestra, semillas,
   intentos, iteraciones LM, evaluaciones residuales y causa de salida. Comparar
   medianas y cada parte individual; el `cProfile` agrega sobrecarga.
3. Correr `exact_ok` sobre todos los resultados completos del set y comprobar
   que no haya ninguna pérdida. Exigir igualdad de entidad/provenance y
   parámetros/superficies ante el comparador exacto vigente; un perfil que
   agota timeout no puede demostrar equivalencia de salida y queda como
   diagnóstico de rendimiento solamente.
4. Rechazar cambio si diverge una superficie exacta o su estado `exact_ok`,
   aunque reduzca tiempo. La tolerancia geométrica y las condiciones de
   aceptación actuales permanecen intactas.

## Gates de esta nota

- Recuento independiente del CSV dyn-143: local, terminado (5 partes; 4/5
  etapa refine dominante; 437 filas).
- Lectura de código de `main` y dyn-148: local, terminado.
- No se ejecutó corpus ni cProfile nuevo; no hay resultado de antes/después ni
  afirmación de velocidad obtenida.
