# Investigación de modelo: Muse Ember 1.1 Free (Meta)

Fecha de acceso de todas las fuentes: 2026-12-12. Repo: catpart-parser. Rama: `fleet/dyn-138-research-beam`. Solo investigación documental; sin cambios de código.

## 1. Identidad y proveedor que lo sirve

- **Nombre canónico:** Muse Ember 1.1, modelo de razonamiento de Meta, sucesor de Muse Ember 1.0. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12; https://research.meta.ai/blog/muse-ember-1-1, acceso 2026-12-12.)
- **Identificadores de modelo:** `muse-ember-1.1` (recomendado) y `muse-ember-1.0` en Meta Model API; `muse-ember-1.1-free` en OpenCode (Zen/Go); `meta/muse-ember-1.1:free` en OpenRouter. ID canónico `meta/muse-ember-1.1`. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12; https://opencode.ai/docs/console/models/, acceso 2026-12-12; https://models.opencode.ai/models/meta/muse-ember-1.1/, acceso 2026-12-12.)
- **Proveedor/laboratorio:** Meta (Meta Model API). Disponibilidad también vía socios: Google Cloud, Cloudflare, Oracle, OpenCode, OpenRouter, Vercel y Box. (Fuente: https://research.meta.ai/blog/muse-ember-1-1, acceso 2026-12-12.)
- **Familia:** Muse (Muse Wonder, Muse Spark, Muse Ember). Muse Ember es el modelo más pequeño y eficiente, para ejecución de alto volumen. (Fuente: https://dev.meta.ai/docs/choose-a-model, acceso 2026-12-12.)
- **Fecha de lanzamiento:** 2026-12-08. (Fuente: https://research.meta.ai/blog/muse-ember-1-1, acceso 2026-12-12; https://dev.meta.ai/resources/blog/build-with-muse-ember-1-1, acceso 2026-12-12.)
- **Disponibilidad/free-tier:** gratis en Meta Model API desde el 8 hasta el 15 de diciembre de 2026 (11:59 pm PT); en OpenCode "gratis por tiempo limitado" sin fecha de fin publicada; en OpenRouter listado como gratis y rate-limited. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12; https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
- **Pesos:** cerrados, solo API (no se documentan pesos abiertos). (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12; https://research.meta.ai/blog/muse-ember-1-1, acceso 2026-12-12.)
- **Modo de servicio:** Standard mode únicamente; no tiene variante Contributor mode. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12; https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)

## 2. Ventana de contexto y límites conocidos documentados

- **Ventana de contexto:** 1,048,576 tokens. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
- **Máximo de tokens de salida:** 524,288 tokens (documentado por Meta). El catálogo de proveedor para la variante OpenCode Go (`opencode-go/muse-ember-1.1-free`) lista 270,000 tokens de salida; la diferencia no está explicada en las fuentes consultadas. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12; https://models.opencode.ai/providers/opencode-go/, acceso 2026-12-12.)
- **Límite de entrada (input cap):** no documentado (null en el catálogo consultado). (Fuente: https://models.opencode.ai/providers/opencode-go/, acceso 2026-12-12.)
- **Modalidades de entrada:** texto, imagen, video, audio y PDF; salida: texto. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
- **Endpoints:** Responses, Chat Completions, Messages. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
- **Rate limits (Meta Model API):** `muse-ember-1.1`: 150 RPM y 3,000,000 TPM; respuestas en segundo plano: 600 envíos/min por equipo. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
- **Rate limits (OpenCode Go):** no se publica RPM/TPM por modelo en las fuentes consultadas. Los modelos pagados comparten un allowance (5 h = 20% del mensual, semanal = 50%, reset mensual); los modelos gratis no consumen cuota del plan pero requieren suscripción Go. (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
- **OpenCode (consola/free):** límite diario de requests propio, no cuantificado en las fuentes consultadas. (Fuente: https://opencode.ai/docs/console/models/, acceso 2026-12-12.)
- **Regiones:** disponibilidad limitada a regiones permitidas por la Política de Uso Geográfico de Meta (OpenCode). (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
- **Retención de datos:** OpenCode Go/Console retiene prompts/completions 30 días, sin entrenamiento sobre ellos; Meta Standard mode no usa el contenido para entrenar. (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12; https://opencode.ai/docs/console/models/, acceso 2026-12-12; https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
- **Medios (límites detallados):** los límites publicados (máx. 50 imágenes por request, primeras 50 páginas de PDF por PDF, formatos soportados) se documentan para Muse Spark en la guía de media understanding; Meta indica que Muse Ember acepta las mismas modalidades, pero límites por modelo para Ember no se documentan explícitamente en las fuentes consultadas. (Fuente: https://dev.meta.ai/docs/media-understanding, acceso 2026-12-12; https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
- **Tokens inyectados:** Meta inyecta un pequeño contexto de dirección (system prompt y scaffolding) que no se factura ni cuenta en `usage`. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
- **Web search grounding:** $2.50 por 1,000 consultas, además del costo de tokens. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
- **Caché:** tokens de entrada cacheados a tarifa reducida; no hay premium de contexto largo para 1.1. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)

## 3. Controles de razonamiento/pensamiento disponibles

- **`reasoning_effort`** acepta: `"minimal"`, `"low"`, `"medium"`, `"high"`, `"xhigh"`, `"max"`. `"none"` no está soportado (devuelve HTTP 400). (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Default para Muse Ember:** `"max"`. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12; https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
- **`"max"`** va más allá de `"xhigh"`: más tiempo de razonamiento y más reasoning tokens, mismo precio por token. Disponible en `muse-ember-1.1` y `muse-ember-1.0`. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Dónde configurarlo:** top-level `reasoning_effort` en Chat Completions; `reasoning.effort` en Responses API. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Reasoning tokens:** privados, no se exponen como texto; cuentan contra el límite de salida y se facturan como output. Se reportan como `reasoning_tokens`. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Multi-turn:** Responses API permite encadenar con `previous_response_id` o replay de `encrypted_content`; Chat Completions no puede transportar razonamiento entre turnos para claves externas (se redacta). (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Resúmenes de razonamiento:** `reasoning.summary` = `"auto"` / `"concise"` / `"detailed"` en Responses API; opcional, no garantizado. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Streaming:** latencia inicial antes del primer chunk visible. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **No soportado:** logprobs (`HTTP 400`); reasoning raw como texto. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Uso recomendado por la doc:** esfuerzo alto para problemas multi-paso; `"low"` para respuestas directas (lookups, formato, traducción). (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)

## 4. Fortalezas DOCUMENTADAS (con cita)

1. Diseñado para trabajo agente de alto volumen: sub-tareas de código, tool calls, routing, extracción y procesamiento de colecciones grandes de imágenes/archivos/registros. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
2. Multimodal nativo: texto, imagen, video, audio y PDF en entrada. (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
3. Contexto de 1M tokens con atención dispersa para procesar entradas largas más rápido en configuraciones probadas; sin premium de contexto largo en 1.1. (Fuente: https://dev.meta.ai/resources/blog/build-with-muse-ember-1-1, acceso 2026-12-12; https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
4. Soporta tool calling, structured output, computer use, search grounding y media understanding (según docs de capacidades). (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
5. Mejora sobre 1.0 en completion de tareas agénticas, sub-tareas de código y comprensión de documentos/imágenes; ~30% más barato por token y ~50% más barato en cached input. (Fuente: https://dev.meta.ai/resources/blog/build-with-muse-ember-1-1, acceso 2026-12-12; https://research.meta.ai/blog/muse-ember-1-1, acceso 2026-12-12.)
6. Benchmarks documentados a esfuerzo `max`: lidera en AutomationBench-AA (42.2), Agents' Last Exam (66.4), Terminal-Bench 4.1-AA (54.0), OSWorld 2.1 partial (75.7), GDP.pdf-AA (27.4), Artificial Analysis Index (41), Vals Index (61.7) frente a Muse Ember 1.0, Claude Haiku 5.5 y GPT-6 Luna (ver sección 6). (Fuente: https://research.meta.ai/blog/muse-ember-1-1, acceso 2026-12-12.)
7. Costo por tarea reportado: $0.077 en Artificial Analysis Intelligence Index v5.0.2 a precios de lista (vs $0.116/$0.136 de 1.0). (Fuente: https://research.meta.ai/blog/muse-ember-1-1, acceso 2026-12-12.)
8. Seguridad: evaluado bajo Meta Superintelligence Scaling Framework; por debajo de umbrales de alto riesgo en químico/biológico, ciberseguridad y pérdida de control tras mitigación; mismo entrenamiento de seguridad y guardrails que modelos mayores. (Fuente: https://research.meta.ai/blog/muse-ember-1-1, acceso 2026-12-12; https://research.meta.ai/blog/muse-ember, acceso 2026-12-12.)

## 5. Debilidades/limitaciones DOCUMENTADAS (con cita)

1. **No recomendado para problemas de código single-shot difíciles, preguntas knowledge-heavy ni visual coding:** usar Muse Spark o Muse Wonder. (Fuente: https://dev.meta.ai/docs/choose-a-model, acceso 2026-12-12.)
2. **Razonamiento obligatorio:** no soporta `"none"`; incluso tareas directas incurren en reasoning tokens, latencia y costo. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
3. **Modo Contributor no disponible** (solo Standard mode) en Model API y sin variante contributor. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12; https://dev.meta.ai/docs/choose-a-model, acceso 2026-12-12.)
4. **Rate limit bajo en RPM para 1.1:** 150 RPM vs 3,000 RPM de 1.0 (Meta Model API). (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
5. **Multi-turn en Chat Completions no transporta razonamiento** para claves externas; requiere Responses API. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
6. **Sin logprobs; razonamiento raw privado;** solo summary opcional y encrypted_content para replay. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
7. **Latencia inicial en streaming** por razonar antes de emitir salida visible. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
8. **Pesos cerrados / solo API** (no despliegue local). (Fuente: https://dev.meta.ai/docs/muse-ember, acceso 2026-12-12.)
9. **Regiones y retención:** disponibilidad geográfica limitada (OpenCode) y retención de 30 días en OpenCode. (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
10. **Gratuidad temporal:** gratis en Meta Model API solo hasta 2026-12-15; en OpenCode "por tiempo limitado" sin fecha. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12; https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
11. **Audio:** la documentación de media understanding indica degradación de calidad de audio en Muse Spark 1.3 y recomienda 1.2; no se documenta calidad de audio específica para Ember. (Fuente: https://dev.meta.ai/docs/media-understanding, acceso 2026-12-12.)

## 6. Benchmarks públicos verificables

Todos los resultados de la tabla son de Meta (research blog) a esfuerzo `max`, comparando Muse Ember 1.1 (max), Muse Ember 1.0 (max), Claude Haiku 5.5 (max) y GPT-6 Luna (max), salvo indicación. Fuente primaria: https://research.meta.ai/blog/muse-ember-1-1 (acceso 2026-12-12). Metodología detallada: https://research.meta.ai/static/muse-ember-1-1-evaluation-methodology (acceso 2026-12-12).

| Benchmark | Muse Ember 1.1 (max) | Muse Ember 1.0 (max) | Claude Haiku 5.5 (max) | GPT-6 Luna (max) | Caveats documentados |
|---|---:|---:|---:|---:|---|
| AutomationBench-AA | 42.2 | 37.8 | 13.9 | 20.2 | Run de Artificial Analysis sobre 657 tareas de workflows empresariales; pass@1. (Metodología Meta) |
| Agents' Last Exam | 66.4 | 61.6 | 57.0 | 57.1 | ALE v1.0, split Linux; 5 tareas excluidas; grader nativo; partial credit. |
| Personal Superintelligence Index | 50.6 | 46.7 | 36.1 | 37.8 | Índice compuesto interno de 8 evals (Meta). |
| Agent Arena Index | 1,125 | 1,098 | 1,103 (high) | 1,100 | Fuente: Arena Agent Arena leaderboard, publicado 2026-12-08. |
| Terminal-Bench 4.1-AA | 54.0 | 41.9 | 33.3 | 12.6 | Harness mini-swe-agent; accuracy. |
| Coding Agent Index-AA | 46 | 40 | 30 | 26 | Combina TB 4.1, SWE-Atlas-QnA, FrontierCode 2.0.1 en agentes (Muse Code/Claude Code/Codex). |
| FrontierCode 2.0.1-AA | 29.7 | 27.0 | 34.9 | 25.2 | Claude Haiku 5.5 lidera; tareas reales de ingeniería, mergeability. |
| Arena-3D (Elo) | 1,690 | 1,577 | 1,630 (high) | 1,586 | Votos humanos ciegos; leaderboard publicado 2026-12-08. |
| GDP.pdf-AA | 27.4 | 22.8 | 20.8 | 22.8 | Texto extraído + imágenes de página; sin tools; all-pass. |
| OSWorld 2.1 | 75.7 (partial) / 39.1 (binary) | 69.5 / 33.8 | 68.9 / 27.8 | 50.5 / 17.0 | Framework interno, no runner oficial; partial credit. |
| Artificial Analysis Index | 41 | 36 | 37 | 28 | AA Intelligence Index v5.0.2. |
| Vals Index | 61.7 | 58.1 | 57.0 | 50.3 | Vals Index v2.2. |

Adicionales documentados:
- **PSIVal (research blog Meta, 2026-12-11):** Muse Ember 1.1 (max) 10.9% pass rate, Pass@5 32.4%, Pass^5 0.0%, $0.25/rollout, 13 compactions max. Fuente: https://research.meta.ai/blog/psival (acceso 2026-12-12). Caveat: benchmark propio (PSIVal), costos a precios de API.
- **Costo por tarea:** $0.077 para Muse Ember 1.1 (Intelligence Index v5.0.2, precios de lista). Fuente: https://research.meta.ai/blog/muse-ember-1-1 (acceso 2026-12-12).

Caveats generales de benchmarks (documentados por Meta): resultados a esfuerzo `max`; harnesses internos o de proveedor; runs de competidores best-effort; algunas tareas excluidas; refusals calificados como respuesta normal; resultados de Artificial Analysis del 2026-12-08; comparación solo con Claude Haiku 5.5 y GPT-6 Luna. No se encontró evaluación independiente primaria en las fuentes consultadas. (Fuente: https://research.meta.ai/static/muse-ember-1-1-evaluation-methodology, acceso 2026-12-12.)

## 7. Coste / rate-limits / free-tier (si son públicos)

### Meta Model API (precios por 1M tokens, Standard mode)
- Muse Ember 1.1: cached input $0.002, input $0.07, output $0.35. Sin premium de contexto largo. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
- Gratis del 8 al 15 de dic 2026 (hasta 23:59 PT); durante el período gratis, rate limit 150 RPM y 3,000,000 TPM. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
- Muse Ember 1.0 (referencia): hasta 200K input $0.10/$0.50; sobre 200K $0.30/$1.50; cached $0.004/$0.012. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)
- Web search grounding: $2.50 / 1,000 consultas. (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12.)

### OpenCode Go
- Precio por token: $0.00 (gratis por tiempo limitado); no consume cuota del plan; requiere suscripción Go ($10/mo). (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
- Retención 30 días, sin entrenamiento. (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
- Disponibilidad limitada por región (política geográfica de Meta). (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
- RPM/TPM por modelo: no documentado. (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)

### OpenCode Console (Zen)
- Listado como gratis por tiempo limitado; límite diario de requests propio, no cuantificado; retención 30 días sin entrenamiento. (Fuente: https://opencode.ai/docs/console/models/, acceso 2026-12-12.)

### OpenRouter
- Listado gratis; endpoints free rate-limited; límite por modelo no publicado en fuentes consultadas. (Fuente primaria consultada: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12; el listado de OpenRouter se trató como secundario y no se cita como primario.)

## 8. Tareas IDEALES en este repo (inferencia etiquetada)

El mapeo a tareas del repo es **inferencia** (no documentado por Meta); se deriva de las fortalezas documentadas en secciones 4 y 7.

- **Triage/clasificación de corpus (inferencia):** clasificar partes/logs/tickets en categorías; Ember está documentado para classification/routing y high-volume requests. Usar `minimal`/`low`.
- **Sub-agente de coding acotado (inferencia):** cambios pequeños, comandos de terminal, lookups que un agente principal delega; documentado como sub-agent tasks. Usar `medium`/`high`.
- **Extracción estructurada de campos (inferencia):** invoice/total, metadatos de CATPart, resúmenes cortos para enrutar; documentado para document processing/extraction + structured output. Usar `low`/`medium`.
- **Lectura masiva de docs/evidence (inferencia):** resumir o clasificar archivos en `docs/evidence/` y `docs/format/` aprovechando contexto de 1M y ausencia de premium de contexto largo. Usar `low`/`medium`.
- **Tool loops ajustados (inferencia):** orquestación de herramientas con latencia sensible; documentado para tight tool loops. Usar `low`.
- **Multimodal (inferencia):** inspección de screenshots del viewer, diagramas, PDFs de especificaciones usando entrada imagen/PDF; documentado como multimodal. Usar `medium`/`high`.
- **Generación de andamiaje de tests (inferencia):** boilerplate de tests repetitivos, no lógica crítica; documentado para tareas repetitivas. Validar siempre con `pytest`. Usar `medium`.
- **Procesamiento paralelo de muchos archivos pequeños (inferencia):** captioning/clasificación por lote; documentado para colecciones grandes. Usar `low`.

## 9. Tareas a EVITAR

- **Problemas de código single-shot difíciles, knowledge-heavy, visual coding:** la doc de Meta dice usar Muse Spark o Muse Wonder, no Ember. (Fuente: https://dev.meta.ai/docs/choose-a-model, acceso 2026-12-12.)
- **Razonamiento profundo de geometría exacta / STEP (inferencia):** la validación exacta de B-rep requiere precisión; Ember es modelo de ejecución, no de razonamiento profundo. Usar Muse Wonder/Spark o validación determinista. (Inferencia + fuente: https://dev.meta.ai/docs/choose-a-model, acceso 2026-12-12.)
- **Audio de alta fidelidad (inferencia):** la doc indica degradación de audio en Spark 1.3 y recomienda 1.2; para transcripción usar Muse Voice Transcribe. (Fuente: https://dev.meta.ai/docs/media-understanding, acceso 2026-12-12.)
- **Necesidades de logprobs o reasoning raw:** no soportado. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Multi-turn con razonamiento preservado vía Chat Completions:** no funciona para claves externas. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)
- **Código sensible/privado en OpenCode Go (inferencia):** retención 30 días; si se requiere no retención, usar Meta Standard mode o canal con ZDR. (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
- **Regiones no permitidas:** puede no estar disponible. (Fuente: https://opencode.ai/docs/console/go/, acceso 2026-12-12.)
- **Dependencia de disponibilidad gratuita a largo plazo:** la gratuidad es temporal (Meta hasta 2026-12-15; OpenCode por tiempo limitado). (Fuente: https://dev.meta.ai/docs/pricing-rate-limits, acceso 2026-12-12; https://opencode.ai/docs/console/go/, acceso 2026-12-12.)

## 10. Nivel de pensamiento recomendado por clase de tarea

| Clase de tarea | `reasoning_effort` recomendado | Justificación (doc/inferencia) |
|---|---|---|
| Clasificación/routing/triage | `minimal` o `low` | Doc: tareas directas → `low`. (Fuente reasoning doc) |
| Extracción estructurada simple | `low` | Doc: respuestas directas más rápidas/más baratas. |
| Lectura masiva/resumen de docs | `low` o `medium` | Inferencia: balance costo/calidad. |
| Sub-agente coding acotado | `medium` o `high` | Doc: código complejo → mayor esfuerzo. |
| Análisis multi-paso de logs/corpus | `high` | Doc: multi-step problem solving. |
| Tool loops latency-sensitive | `low` | Doc: tight tool loops / latencia. |
| Geometría exacta/STEP (si se usa) | No usar Ember; si forzado, `max` | Doc: Ember no para hard single-shot; `max` solo mejora razonamiento. |
| Default si se omite | `max` (costoso) | Doc: default de Ember es `max`. |

Nota: el default de Ember es `max`, por lo que conviene fijar `reasoning_effort` explícitamente para controlar costo/latencia. (Fuente: https://dev.meta.ai/docs/reasoning, acceso 2026-12-12.)

## Fuentes primarias consultadas (numeradas)

1. https://dev.meta.ai/docs/muse-ember — acceso 2026-12-12
2. https://dev.meta.ai/docs/pricing-rate-limits — acceso 2026-12-12
3. https://dev.meta.ai/docs/reasoning — acceso 2026-12-12
4. https://dev.meta.ai/docs/choose-a-model — acceso 2026-12-12
5. https://dev.meta.ai/docs/media-understanding — acceso 2026-12-12
6. https://dev.meta.ai/resources/blog/build-with-muse-ember-1-1 — acceso 2026-12-12
7. https://research.meta.ai/blog/muse-ember-1-1 — acceso 2026-12-12
8. https://research.meta.ai/blog/muse-ember — acceso 2026-12-12
9. https://research.meta.ai/static/muse-ember-1-1-evaluation-methodology — acceso 2026-12-12
10. https://research.meta.ai/static/muse-ember-evaluation-report — acceso 2026-12-12
11. https://research.meta.ai/blog/psival — acceso 2026-12-12
12. https://opencode.ai/docs/console/go/ — acceso 2026-12-12
13. https://opencode.ai/docs/console/models/ — acceso 2026-12-12
14. https://models.opencode.ai/models/meta/muse-ember-1.1/ — acceso 2026-12-12
15. https://models.opencode.ai/providers/opencode-go/ — acceso 2026-12-12

Total fuentes primarias consultadas: 15.

## Entrega

- Rama: fleet/dyn-138-research-beam
- SHA: 17898af9c53d0131bdd54b58d5b67dad1c396cd5
- Fuentes primarias consultadas: 15
- Top-3 fortalezas: (1) alto volumen agente/coding subtasks y tool loops; (2) multimodal + contexto 1M sin premium de contexto largo; (3) benchmarks documentados fuertes en agentes/coding a costo por tarea bajo.
- Top-3 debilidades: (1) no recomendado para hard single-shot coding/knowledge/visual coding; (2) razonamiento obligatorio + rate limit 150 RPM + retención 30 días en OpenCode; (3) gratuidad temporal y disponibilidad regional limitada.

Entrega final: rama=fleet/dyn-138-research-beam; SHA=17898af9c53d0131bdd54b58d5b67dad1c396cd5; fuentes_primarias=15; top3_fortalezas=alto-volumen-agente, multimodal-1M-sin-premium, benchmarks-agentes-coding; top3_debilidades=hard-single-shot-no-recomendado, reasoning-obligatorio+150RPM+retencion30d, gratuidad-temporal+regiones.