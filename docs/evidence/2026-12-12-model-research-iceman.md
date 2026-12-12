# Modelo «Iceman Contributor Free» — investigación desde fuentes primarias

- **Fecha de acceso a todas las fuentes:** 2026-12-12.
- **Alcance:** solo fuentes primarias (docs y endpoints oficiales de OpenCode,
  catálogo models.dev del propio host, PRs/issues del repo oficial del host).
  No se usan posts ni agregadores secundarios como evidencia. Donde una
  secundaria circulaba, no se replica su afirmación.
- **Regla aplicada:** si un dato no está en una fuente primaria consultada, se
  escribe **no documentado**. Prohibido inventar specs, benchmarks o límites.
- **Etiquetas:** `[P#]` = fuente primaria de la bibliografía final.
  `[Inferencia]` = recomendación derivada de hechos documentados en las
  secciones 4–7; no es un hecho del proveedor.

## Resumen ejecutivo

- Es un modelo *stealth* servido por **OpenCode Go** con ID
  `iceman-contributor-free`, alta el 2026-10-24, lab/autor no documentado
  (Unknown en las estadísticas del propio OpenCode), pesos cerrados
  (`open_weights = false`), solo texto, con tools y reasoning soportados,
  contexto de 262.144 tokens y salida máxima de 131.072 [P2][P3][P7][P9].
- Precio de token publicado: **$0** entrada / salida / lectura de caché, por
  tiempo limitado y a cambio de permiso para usar prompts y completions para
  mejorar el modelo; retención: **Not ZDR** (sin cantidad de días documentada)
  [P1][P2][P7].
- **No tiene niveles de razonamiento documentados:** el catálogo y el endpoint
  vivo publican solo `reasoning = { supported = true }`, sin
  `effort`/`toggle`/`budget`/`default`; según la guía del propio catálogo eso
  significa *always-on, no caller control* [P2][P3][P6].
- **Ningún benchmark público verificable** fue encontrado en las rutas
  primarias probadas: el registro de OpenCode Data trae `benchmarks: []` y el
  TOML del catálogo no tiene campo de benchmarks [P3][P9][P10].

---

## 1) Identidad y proveedor que lo sirve

| Campo | Valor documentado | Fuente |
| --- | --- | --- |
| Nombre visible | `Iceman Contributor Free` | [P2][P3] |
| Model ID (Go) | `iceman-contributor-free`; en OpenCode se selecciona como `opencode-go/iceman-contributor-free` | [P1][P2] |
| Proveedor que lo sirve | OpenCode Go; el endpoint vivo lo marca `owned_by: "opencode"` y `type: "chat"` | [P1][P2] |
| Descripción del catálogo | `"Stealth model, free for a limited time"` | [P3][P4] |
| Fecha de alta / release | `2026-10-24` (alta en models.dev y PR de docs mergeado ese día) | [P4][P7] |
| Lab / autor / mantenedor del modelo | **no documentado**. OpenCode Data lo registra con `labName: "Unknown"` y el PR de alta lo agrega a la lista `STEALTH_MODELS` de normalización de estadísticas | [P7][P9] |
| Familia, parámetros, cutoff de conocimiento, licencia | **no documentado** (ausentes en la ficha y en el endpoint; en OpenCode Data normaliza a `family: null`, `knowledgeCutoff: null`) | [P2][P3][P9] |
| Pesos abiertos | `open_weights = false` | [P2][P3] |
| Modalidades | entrada `["text"]`, salida `["text"]` | [P2][P3] |
| API registrada | solo `chat-completions`, base `https://opencode.ai/inference/go/openai/v1` | [P3][P2] |

Hechos de contexto del host (no del modelo):

- OpenCode Go es una suscripción para agentes de código; la doc de Go dice
  que el tráfico debe ser tráfico típico de coding agent, identificarse con
  user-agent propio y enviar un `x-opencode-session` estable por conversación
  para optimizar routing y prompt caching, y que el tráfico se monitorea por
  abuso [P1].
- El mismo endpoint vivo de Go publica para este modelo
  `go: { monthly_usage: null, training: true, zdr: false, limited_regions: false, featured: false }`
  [P2]. El significado literal de `monthly_usage: null` no está explicado en
  la doc consultada: **no documentado** más allá del valor publicado.

### Desambiguación obligatoria (tres IDs «iceman» en superficies primarias)

Son listings distintos en superficies del propio OpenCode; la equivalencia de
pesos entre ellos **no está documentada** en ninguna fuente primaria
consultada, y por eso no se cruzan datos entre ellos salvo donde el propio
registro lo dice:

1. **`opencode-go/iceman-contributor-free`** (este informe): Go,
   release 2026-10-24, endpoint `inference/go/openai/v1` [P2][P3].
2. **`opencode/iceman-free`** («Iceman Free» en Console/Zen): release
   2026-11-06 en su propio endpoint, endpoint `inference/openai/v1`, mismos
   límites numéricos publicados en *su* registro (262.144 / 131.072) y misma
   descripción stealth/free-limited en *su* doc; la doc de Zen dice que los
   free-tier chat models requieren OpenCode [P11][P12]. Que sea el mismo
   modelo subyacente: **no documentado** en P11/P12.
3. **`iceman` e `iceman-contributor` en OpenCode Data:** el código de
   estadísticas del PR de alta normaliza quitando el sufijo `-free`
   (`iceman-contributor-free` → `iceman-contributor`) y lo trata como stealth
   con autor unknown [P7]. La telemetría citada en §6 es de ese ID normalizado
   de stats, no un benchmark ni una ficha de modelo [P9].

## 2) Ventana de contexto y límites conocidos documentados

| Límite | Valor | Fuente |
| --- | --- | --- |
| Contexto (`limit.context`) | **262.144 tokens** | [P2][P3][P4] |
| Salida máxima (`limit.output`) | **131.072 tokens** | [P2][P3][P4] |
| Límite de entrada separado (`limit.input`) | **no documentado** (la ficha y el endpoint solo publican context/output) | [P2][P3] |
| RPM / TPM / concurrencia | **no documentado** en docs Go, endpoint vivo ni ficha consultados | [P1][P2][P3] |
| Cuota de requests | ver §7: al alta, tablas Go/Go Plus con «Unlimited» por 5 h/semana/mes y allowance `Infinity` en el código de consola [P7] | [P7] |

- Los valores exactos publicados son binarios (262.144 / 131.072), no los
  redondeos «256K/128K» que repiten agregadores secundarios [P2][P3].
- Condiciones de cliente del host para Go (user-agent propio, sesión estable,
  tráfico de coding agent): ver §1 [P1]. No son límites numéricos del modelo.

## 3) Controles de razonamiento / pensamiento

### Lo que sí está documentado

- `capabilities.reasoning = { supported = true }` en el TOML del catálogo
  models.dev y `capabilities.reasoning: { supported: true }` en el endpoint
  vivo de Go [P2][P3].
- Formato de razonamiento en Chat Completions (Go): el commit del catálogo del
  2026-12-08 agrega `compatibility = { reasoning_field = "reasoning_details" }`
  y deja como nota de probe en vivo del 2026-12-07: en modo no-streaming el
  razonamiento cifrado vuelve solo en `choices[].message.reasoning_details`
  (sin `reasoning_content`); en streaming emite `delta.reasoning_details` más
  `delta.reasoning_content`; el replay a 2 turnos de `reasoning_details` fue
  aceptado (HTTP 200) [P3][P5].
- `capabilities` del endpoint publica además `system_updates: false` y
  `effort_updates: false` [P2]. **Caveat de lectura:** la guía del catálogo
  dice que el API v2 siempre publica esos flags y que un valor ausente se
  publica como `false` por default; por lo tanto `false` acá significa «no
  autorado», no un rechazo probado por un probe [P6].

### Lo que NO está documentado para este modelo

| Control | Estado |
| --- | --- |
| Niveles de esfuerzo (`effort = [...]`) | **no documentado**: ni la ficha ni el endpoint listan ninguno. Método de contraste: filtrando el mismo endpoint vivo el 2026-12-12, otros modelos Go sí publican listas `effort` (p. ej. entradas con `["low","high","max"]`); esta entrada publica solo `supported: true` [P2][P3] |
| Toggle on/off (`toggle = true`) | **no documentado** (ausente en [P2][P3]) |
| Budget de tokens de razonamiento (`budget`) | **no documentado** (ausente en [P2][P3]) |
| Default de razonamiento (`default`) | **no documentado** (ausente en [P2][P3]) |
| Temperatura / top_p / top_k / structured output | **no documentado** para este modelo en la ficha ni en el endpoint consultados (claves ausentes en [P2][P3]) |

### Qué significa esa ausencia, según la doc del propio catálogo

- La guía de models.dev define la tabla de controles `reasoning` y sentencia:
  *«none of the above → Always-on, no caller control»* [P6].
- La doc de OpenCode sobre variantes dice que los nombres de variante vienen
  de la metadata del catálogo del modelo seleccionado y que una variante
  desconocida produce error de resolución [P8]. `[Inferencia]` operativa: no
  hay evidencia primaria para usar `#low`, `#high` o similares con este modelo
  (§10 vuelve sobre esto).

## 4) Fortalezas DOCUMENTADAS (con cita)

1. **Costo de token $0 publicado** — entrada, salida y lectura de caché a
   precio 0 en la ficha y en el endpoint vivo (per 1M tokens); en el alta eso
   figuraba como `Free/Free/Free` en ambas tablas de plan [P2][P3][P7].
2. **Requests sin tope publicado al alta** — el código de consola del PR de
   alta fija `requests: Infinity, allowance: Infinity` para Go y
   `[Infinity, Infinity]` para Go Plus, y las tablas de estimaciones dicen
   `Unlimited` por 5 h, semana y mes en ambos planes [P7]. Estado actual de
   esas tablas en Console: ver caveat en §7.
3. **Contexto y salida grandes publicados** — 262.144 de contexto y 131.072 de
   salida máxima son de los valores altos del catálogo Go en el mismo
   endpoint [P2][P3].
4. **Tools + reasoning soportados, API estándar** — `tools.supported = true` y
   `reasoning.supported = true`; endpoint OpenAI-compatible
   `POST https://opencode.ai/inference/go/openai/v1/chat/completions` con
   paquetes `@ai-sdk/openai-compatible` / `@opencode/ai/providers/openai-compatible`
   y `recommended_api: "chat-completions"` [P2][P3][P7].
5. **Replay de razonamiento verificado en vivo (probe del catálogo,
   2026-12-07)** — `reasoning_details` aceptado en replay a 2 turnos por Go
   Chat Completions (HTTP 200), con el detalle wire de §3 [P3][P5].
6. **Sin restricción regional publicada en su registro** —
   `go.limited_regions: false` en el endpoint vivo [P2]. (Contraste en la
   misma doc de Go: otros modelos free sí listan regiones excluidas [P1].)
7. **Uso real observado con caché alta (telemetría, no calidad)** — OpenCode
   Data (ID normalizado `iceman-contributor`, actualizado
   2026-12-12T05:19:49Z): 89,8 % de tokens de entrada servidos desde caché en
   los últimos 2 meses [P9]. Caveat: es telemetría de uso del host (§6), no
   una garantía de caché para un cliente nuevo.

## 5) Debilidades / limitaciones DOCUMENTADAS (con cita)

1. **Procedencia opaca:** modelo stealth, `open_weights = false`, lab
   `Unknown` en OpenCode Data; sin model card, familia, parámetros ni cutoff
   documentados en ninguna ruta primaria consultada [P2][P3][P9]. No hay
   «laboratorio que lo posee» al que seguirle la pista: la fuente que lo posee
   es el host (OpenCode Go) y su catálogo [P2][P3][P7].
2. **Entrena con tus datos y no es ZDR:** la doc de Go publica para este
   modelo retención `Not ZDR` y la nota «Free for a limited time in exchange
   for permission to use your prompts and completions to improve the model»,
   mientras que para otros modelos la misma tabla sí cuantifica días
   (0/30/55) [P1]. La cantidad de días de retención de este modelo:
   **no documentada** [P1][P2]. El bloque `go` del endpoint lo refrenda:
   `training: true, zdr: false` [P2].
3. **Gratis solo por tiempo limitado, sin fecha de fin publicada** —
   «free for a limited time» en ficha, endpoint y doc de Go, sin end-date
   [P1][P2][P3]. `[Inferencia]` de volatilidad: su flag `featured` era `true`
   en el código del alta [P7] y es `false` en el endpoint vivo al
   2026-12-12 [P2]; el listing cambia sin versionado público del modelo.
4. **Solo texto:** entrada y salida exclusivamente `text`; sin imagen, PDF ni
   audio documentados [P2][P3].
5. **Sin control de razonamiento del llamador:** always-on sin
   effort/toggle/budget/default publicados (§3) [P2][P3][P6]. No se puede
   «bajar el thinking» para una tarea trivial ni hay nivel documentado para
   subir esfuerzo en una difícil.
6. **Sin benchmarks publicados en el sistema del host:** registro de datos
   con `benchmarks: []`, campos de ficha en `-` en la comparación y metodología
   que declara que los benchmarks vienen del catálogo models.dev (donde la
   ficha no trae benchmarks) — detalle en §6 [P3][P9][P10].
7. **Fallos de serving reportados en el repo oficial del host (reportes de
   usuarios + respuestas del mantenedor; no specs del modelo):**
   - 2026-10-29: cualquier turno posterior a un resultado de tool falla con
     422 «Endpoint is unavailable» (`iceman-contributor-free`); el mantenedor
     responde que el error viene del gateway hosted de Go (no del código del
     repo) y cierra derivando a email — cerrado ≠ arreglado [P13].
   - 2026-11-03: al hacer streaming con una tool, el modelo emite reasoning
     cifrado como objeto JSON donde el schema de OpenAI-compatible chat espera
     string y el turno entero falla en el parser del cliente; el issue seguía
     **open** al consultarlo el 2026-12-12 [P14]. Caveat de capa: el probe
     directo a Go Chat Completions del 2026-12-07 aceptó replay de
     `reasoning_details` [P5]; son superficies distintas (API directa vs
     parser de OpenCode) y ambas evidencias conviven.
   - 2026-11-11: error `invalid_request_error 'summary' is not a supported
     value for 'reasoning_display'`; un mantenedor no pudo confirmarlo (sin
     cuenta Go en el sandbox) y luego se cerró tras reportes de que había
     dejado de ocurrir [P15].
   - 2026-10-27: «Endpoint is unavailable» sostenido con suscripción Go
     activa mientras otros modelos Go pagados funcionaban [P16].

## 6) Benchmarks públicos verificables

**Conclusión: ninguno documentado en las fuentes primarias consultadas.**
Rutas primarias probadas antes de declararlo (todas accedidas el 2026-12-12):
doc de Go [P1], endpoints vivos de Go y de Console/Zen [P2][P12], ficha del
catálogo models.dev en su alta y en HEAD [P3][P4][P5], PR de alta en el repo
del host [P7], página y JSON de OpenCode Data y su página de comparación
[P9][P10]. No existe lab declarado que publique una model card propia; el
registro disponible es solo el del host/catálogo [P2][P3][P9].

| Sistema | Qué publica para este modelo | Caveat |
| --- | --- | --- |
| Catálogo models.dev (fuente que OpenCode Data usa para benchmarks) | La ficha no contiene campo de benchmarks, knowledge ni family [P3] | Ausencia en la ficha = sin puntaje autorado en ese catálogo |
| OpenCode Data — JSON del modelo normalizado | `"benchmarks": []`, y además `contextTokens/outputTokens/reasoning/toolCall/price: null`, `labName: "Unknown"` | Es el registro de stats (`iceman-contributor`), no la ficha del provider: sparse por construcción stealth [P7][P9] |
| OpenCode Data — comparación | Campos de ficha en `-` para `iceman-contributor`; metodología: «Benchmarks: Published scores from the models.dev catalog» | Sin puntaje publicado no hay nada que citar como resultado [P10] |
| Endpoint vivo de modelos Go | Sin sección ni campos de benchmarks en su entrada [P2] | Fuente del host en vivo al 2026-12-12 |

Lo que sí publica OpenCode Data es **telemetría de uso**, que no es un
benchmark de calidad: para `iceman-contributor` (actualizado
2026-12-12T05:19:49Z) rank #22 por tokens la última semana, 2,2T tokens en
2 meses (0,1 % del total), 109K usuarios únicos, 6.646.085 sesiones
completadas, retención semanal 66,8 %, costo por sesión $0,0000 y gasto total
$0 [P9]. Caveats: (a) tokens incluyen entrada, salida, razonamiento y caché
según la metodología [P10]; (b) uso ≠ acierto: volumen de un modelo gratis
ilimitado no mide corrección en CAD, código ni razonamiento [Inferencia].

## 7) Coste / rate-limits / free-tier públicos

| Ítem | Publicado | Fuente |
| --- | --- | --- |
| Precio de token (Go) | Entrada $0, salida $0, lectura de caché $0 por 1M; escritura de caché: en la tabla del alta figura «-» y en ficha/endpoint no se publica precio de escritura | [P2][P3][P7] |
| Requisito de acceso (esta variante) | Suscripción OpenCode Go: Go $10/mes, Go Plus $40/mes, Go Teams $20/miembro/mes (tabla de planes vigente en la doc) | [P1] |
| Límite mensual al alta (2026-10-24) | «Unlimited» (limited time) en Go y en Go Plus; código de consola: allowance `Infinity` en ambos | [P7] |
| Estimación de requests al alta | `Unlimited` por 5 h / semana / mes en Go y en Go Plus | [P7] |
| Endpoint vivo hoy | `go.monthly_usage: null`, `training: true`, `zdr: false`, `limited_regions: false` | [P2] |
| Fecha de fin del período gratuito | **no documentada** («limited time» sin end-date en [P1][P2][P3]) | [P1][P2][P3] |
| RPM/TPM/concurrencia HTTP | **no documentado** en las fuentes consultadas | [P1][P2][P3] |

Caveats de §7:

- La doc vigente de Go deriva la lista de modelos y precios a la página de
  consola y describe la allowance compartida para «paid models» [P1]; el
  tratamiento «fuera de allowance» de este modelo está documentado en el
  código/tablas del alta (`Infinity`/`Unlimited`) [P7], y hoy el endpoint
  sigue publicando costo 0 y `monthly_usage: null` [P2]. Que las tablas de
  Console sigan diciendo «Unlimited» al 2026-12-12 en la UI autenticada:
  no verificado en esta investigación (sin credenciales; no se inventa).
- `[Inferencia]` «no consume la allowance mensual»: se deriva de
  `allowance: Infinity` del alta [P7], no es una frase literal de la doc
  vigente consultada [P1].
- La variante Zen `iceman-free` es un free-tier distinto (Console/Zen): su
  doc dice que los chat models free-tier requieren OpenCode y que en su
  período gratuito los datos recolectados se retienen y se usan para mejorar
  el modelo [P11][P12]. No mezclar sus condiciones con las de Go.

## 8) Tareas IDEALES en este repo — `[Inferencia]` derivada de §4–§7

Repo: parser binario de CATPart/CATProduct (CATIA V5) sin CATIA, con trabajo
de formato exacto (B-rep/STEP), corpus grande y evidencia en
`docs/evidence/` [Inferencia de contexto del repo; los hechos del modelo son
§4–§7]. Toda esta sección es recomendación, no documentación del proveedor.

**Aptas como primer borrador / segunda lectura, siempre con oráculo local:**

1. **Triage masivo de texto del corpus:** clasificar y agrupar salidas ya
   generadas (logs de corridas, clases de error, JSON de resúmenes), redactar
   listas cortas de casos para mirar a mano. Fundamento: salida ilimitada
   publicada al alta + contexto 262K + costo $0 [§4.1–4.3].
2. **Lectura masiva para hipótesis falsables:** a partir de dumps de texto,
   código público del repo y notas de formato, proponer candidatos de layout/
   leyes y contraejemplos a chequear; la aceptación la dan grep/tests/`check`
   deterministas, nunca la prosa del modelo. Fundamento: context grande y
   reasoning/tools soportados, pero **sin benchmarks** que avalen acierto
   (§5.6, §6) — por eso «hipótesis», no «conclusión».
3. **Docs y evidencia:** resumir artefactos públicos ya producidos, ordenar
   secciones, pulir redacción de `docs/evidence/*.md` y specs, traducir notas.
   Fundamento: texto→texto, costo $0 [§4.1][§5.4].
4. **Tests como generador de casos:** proponer casos borde e invariantes en
   texto (fixtures pequeños derivables de material público) que luego corren
   los gates locales del repo. Fundamento: tools/reasoning soportados [§4.4];
   límite: los fallos de serving tras tool-results reportados (§5.7) obligan a
   sesiones cortas con verificación por paso, no a loops largos desatendidos.
5. **Revisión barata de diffs chicos:** segunda mirada sobre PRs de
   utilidades/scripts donde el peor caso es descartar el comentario.
   Fundamento: costo $0 y contexto grande [§4.1][§4.3]; sin benchmark de
   código (§6), el veredicto final sigue siendo humano + CI.

**Condición transversal** `[Inferencia]`: como la doc declara que prompts y
completions pueden usarse para mejorar el modelo y que no es ZDR (§5.2), solo
entran a estas tareas materiales públicos o ya anonimizados. Que este repo
sea open-source no vuelve público automáticamente un corpus de terceros ni
notas privadas de triage.

## 9) Tareas a EVITAR

1. **B-rep/STEP exacto autónomo como ejecutor único** — producir la geometría
   «correcta», decidir leyes de formato irreversibles o cerrar invariantes sin
   oráculo (paridad Python/Rust/WASM, validación OCCT/STEP, corridas de
   corpus). Fundamento: sin benchmarks de geometría/código publicados (§6),
   solo texto (§5.4) y tool-loops con fallos reportados (§5.7) [Inferencia].
2. **Enviar material no público:** muestras CATPart de terceros no
   redistribuibles, geometría propietaria identificable, credenciales,
   rutas/datos privados de triage. Fundamento directo: entrenamiento con
   prompts/completions + Not ZDR (§5.2) [P1][P2].
3. **Lectura de imágenes/render: screenshots del visor, mallas renderizadas,
   PDFs escaneados** — input documentado exclusivamente `text` (§5.4).
4. **Depender de structured output / JSON schema estricto sin verificar** —
   `structured_output` no documentado para este modelo (§3); si se usa JSON,
   validar en el cliente y tratarlo como texto frágil [Inferencia].
5. **Reproducibilidad fijada a este modelo** (outputs «oficiales» archivados
   como verdad, suites que lo requieren por nombre): modelo stealth sin
   versión/laboratorio documentados, free-tier sin fecha de fin y listing
   cambiante (§5.1, §5.3) [Inferencia].
6. **Agente desatendido de loops largos de tools** (explorar repo, editar,
   correr, iterar solo): los reportes de 422 tras tool-result y de rechazo de
   reasoning en streaming están en el repo del host (§5.7); usar sesiones
   cortas, reintentos con fallback a otro modelo y gates locales entre pasos
   `[Inferencia]`.
7. **Citar rumores de origen como identidad:** toda atribución de laboratorio
   que no venga de [P1]–[P12] queda fuera de esta investigación por regla de
   fuentes primarias.

## 10) Nivel de pensamiento recomendado por clase de tarea

Hecho rector: **no hay niveles que elegir**. La entrada publica solo
`reasoning.supported` [P2][P3] y la guía del catálogo define esa ausencia como
always-on sin control del llamador [P6]; además, una variante no catalogada
produce error de resolución en OpenCode [P8]. Por lo tanto, en todas las filas
«nivel» significa «cómo usar el único modo disponible», y aparece como
`∅ (always-on)`. No inventar `#low/#medium/#high/#max` para este modelo.

| Clase de tarea | Nivel | Uso recomendado `[Inferencia]` |
| --- | --- | --- |
| Triage de corpus (texto ya extraído) | ∅ always-on | Lotes acotados por contexto; pedir salida corta y criterios explícitos de clase; verificar conteos con scripts locales. El costo marginal es $0 publicado [§4.1], el riesgo es de clasificación, no de cómputo |
| Lectura masiva de código/docs e hipótesis de formato | ∅ always-on | Exigir citas `archivo:línea`/artefacto y predicciones falsables; cerrar cada hipótesis con test/grep antes de escribirla como ley en docs |
| Tests y scripts utilitarios | ∅ always-on | Generar casos y borradores; el gate local (pytest/ruff/`check.sh` donde aplique) decide. Sesiones cortas por §5.7 |
| Docs / resúmenes / traducción | ∅ always-on | Uso directo con revisión humana; material público o anonimizado (§8, cond. transversal) |
| CAD/B-rep exacto y decisiones de formato | **ningún nivel Iceman como ejecutor** | Solo segunda opinión ∅-always-on contra oráculo determinista; la ejecución/verificación principal debe ir en un flujo con evidencia propia (tests de paridad, OCCT) y, si se elige otro modelo para eso, con benchmarks/controles documentados en su propia ficha — este informe no certifica a ningún otro modelo |
| Algo confidencial | **no usar a ningún nivel** | El riesgo no es el thinking: es `training: true` + Not ZDR [P1][P2]. El control correcto es no enviarlo por este canal |

Nota de latencia/costo: `[Inferencia]` como el razonamiento es always-on y no
hay toggle documentado (§3), incluso una tarea trivial paga el razonamiento
del modelo; la telemetría del host cuenta tokens de razonamiento dentro del
total [P10]. Para micro-tareas repetidas en volumen, conviene medir tiempo
real por respuesta antes de masificarlas (§8.1), porque velocidad/latencia
publicadas: **no documentadas** en [P1]–[P3].

---

## Limitaciones de esta investigación

- Sin credenciales Go/Console: no se probó el endpoint de inferencia ni la UI
  autenticada de límites; `monthly_usage: null` y las tablas vigentes de
  Console quedan como caveat en §7 [P2].
- Las issues de serving (§5.7) son reportes fechados con respuestas del
  mantenedor, no una declaración de estado actual del proveedor; el estado
  «open» citado de #61512 corresponde a la consulta del 2026-12-12 [P14].
- «No documentado» significa: ausente en las rutas primarias listadas en §6
  accedidas el 2026-12-12. No es una afirmación sobre fuentes no consultadas ni
  sobre el futuro de un listing que el propio host marca como limitado en el
  tiempo [P1][P2][P3].

## Bibliografía — fuentes primarias (acceso: 2026-12-12)

- [P1] OpenCode — Go (docs del host): planes, uso, endpoints, privacidad/retención, condiciones de cliente. https://opencode.ai/docs/go/
- [P2] OpenCode Go — models endpoint (vivo, sin auth): entrada completa de `iceman-contributor-free`. https://opencode.ai/inference/go/v1/models
- [P3] models.dev — ficha del provider `opencode-go/iceman-contributor-free.toml` (HEAD al 2026-12-12, vía API/commit). https://github.com/anomalyco/models.dev/blob/dev/providers/opencode-go/models/iceman-contributor-free.toml
- [P4] models.dev — commit de alta `bbe1123` (2026-10-24): ficha original completa. https://github.com/anomalyco/models.dev/commit/bbe1123f5298480f56be29d1e0f664053c98c6c8
- [P5] models.dev — commit `bdfbc4797d` (2026-12-08, PR #15804): `reasoning_field = reasoning_details` + nota de probe en vivo del 2026-12-07. https://github.com/anomalyco/models.dev/commit/bdfbc4797d9c6ecd5b5ba4b232c9c07a7965872d
- [P6] models.dev — `AGENTS.md`: semántica de controles de razonamiento («none of the above → Always-on, no caller control»), defaults de `system_updates`/`effort_updates`, evidencia por host. https://github.com/anomalyco/models.dev/blob/dev/AGENTS.md
- [P7] anomalyco/opencode — PR #58792 (mergeado 2026-10-24) y su `.diff`: alta en docs Go, tablas Unlimited/Free, código de consola `Infinity`, lista stealth y normalización de stats. https://github.com/anomalyco/opencode/pull/58792 · https://github.com/anomalyco/opencode/pull/58792.diff
- [P8] OpenCode — Models (docs): variantes salen de la metadata del catálogo; variante desconocida = error de resolución. https://opencode.ai/docs/models/
- [P9] OpenCode Data — JSON de `iceman-contributor` (lab Unknown, `benchmarks: []`, telemetría de uso; updatedAt 2026-12-12T05:19:49Z). https://opencode.ai/data/unknown/iceman-contributor.json
- [P10] OpenCode Data — comparación `iceman-contributor` vs GLM-5.3 (campos en `-`; metodología de benchmarks y conteo de tokens). https://opencode.ai/data/compare/unknown/iceman-contributor/zhipuai/glm-5-3
- [P11] OpenCode Console/Zen (docs): tabla de endpoints e `Iceman Free` (`iceman-free`), free-tier requiere OpenCode, nota de privacidad de free models. https://opencode.ai/docs/zen/
- [P12] OpenCode Console — models endpoint (vivo): entrada de `iceman-free` (solo desambiguación). https://opencode.ai/inference/v1/models
- [P13] anomalyco/opencode — issue #60076 (2026-10-29): 422 tras tool-results; respuesta y cierre del mantenedor visando email. https://github.com/anomalyco/opencode/issues/60076
- [P14] anomalyco/opencode — issue #61512 (2026-11-03, open al 2026-12-12): reasoning cifrado como objeto rechazado por el parser openai-compatible-chat en streaming. https://github.com/anomalyco/opencode/issues/61512
- [P15] anomalyco/opencode — issue #63385 (2026-11-11): `reasoning_display` no soportado; comentarios de mantenedor y cierre. https://github.com/anomalyco/opencode/issues/63385
- [P16] anomalyco/opencode — issue #59547 (2026-10-27): endpoint unavailable sostenido con suscripción Go activa. https://github.com/anomalyco/opencode/issues/59547
