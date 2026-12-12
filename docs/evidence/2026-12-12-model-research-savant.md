# Model research: SubQ Savant 1.4 Free

- Fecha de acceso: 2026-12-12
- Alcance: investigación web desde fuentes primarias (docs oficiales SubQ/subquadratic, docs oficiales OpenCode, repo oficial OpenCode, página de proveedor Vercel). No se ejecutaron benchmarks propios.
- Regla: si un dato no está documentado en fuente primaria, se marca **no documentado**. Las recomendaciones de uso en este repo están marcadas explícitamente como **inferencia**.

## 1) Identidad y proveedor

- Nombre: **SubQ Savant 1.4** (distribución gratuita en OpenCode: **SubQ Savant 1.4 Free**). (SubQ models: https://docs.subq.ai/using-the-api/models/ ; OpenCode Zen: https://opencode.ai/docs/zen/ ; acceso 2026-12-12)
- Proveedor/lab: **Subquadratic** (SubQ). (SubQ home/producto: https://subq.ai/subq-savant ; lanzamiento: https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- ID de modelo (API SubQ): `subq-savant-1.4`; alias: `subq-savant-latest`. (https://docs.subq.ai/using-the-api/models/ ; acceso 2026-12-12)
- ID en OpenCode Zen (free tier): `subq-savant-1.4-free`, endpoint `https://opencode.ai/inference/openai/v1/chat/completions`, paquete AI SDK `@ai-sdk/openai-compatible`. (https://opencode.ai/docs/zen/ y fuente repo: https://raw.githubusercontent.com/anomalyco/opencode/dev/services/site/src/docs/content/console/models.mdx ; acceso 2026-12-12)
- ID en Vercel AI Gateway: `subquadratic/subq-savant-1.4`. (https://docs.subq.ai/using-the-api/models/ ; https://vercel.com/ai-gateway/models/subquadratic/subq-savant-1.4 ; acceso 2026-12-12)
- Tipo/estado: modelo de generación de texto de contexto largo, en **preview** público (SubQ). (https://docs.subq.ai/using-the-api/models/ ; release notes: https://docs.subq.ai/using-the-api/release-notes/ "SubQ Savant 1.4 is now in public preview. Any organization can call it with an API key, with no access request." 2026-12-02 ; acceso 2026-12-12)
- Fecha de lanzamiento/publicación anunciada: lanzamiento del producto 2026-12-02 (post "Introducing SubQ Savant..." fechado December 2, 2026). (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- Arquitectura (según lab): construido sobre "Subquadratic Sparse Attention (SSA)", atención sparse content-dependent; selección y atención escalan linealmente con la longitud de secuencia; nativamente entrenable. (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)

## 2) Contexto y límites documentados

- Ventana de contexto: **4M tokens** (4,194,304 tokens en listados de proveedor/distribución), compartida entre input y output. (SubQ docs: "Context window: 4M tokens" / "Input and output share the 4M-token context window"; https://docs.subq.ai/using-the-api/models/ , https://docs.subq.ai/endpoints/chat-completions-api/ , https://docs.subq.ai/using-the-api/faq/ ; acceso 2026-12-12)
- Máximo output: listado como 4,194,304 en catálogos de distribución (OpenCode/pi.dev/models.dev vía https://models.dev/models/subquadratic/subq-savant-1.4/ y https://pi.dev/models/opencode/subq-savant-1-4-free ; acceso 2026-12-12). El límite práctico está acotado por la ventana compartida de 4M (input + `max_tokens` deben caber; si no, `400 context_length_exceeded`). (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Modalidades: texto entrada/salida; imagen **solo entrada**. (https://docs.subq.ai/using-the-api/models/ ; acceso 2026-12-12)
- Endpoints API SubQ: Chat Completions y Responses. (https://docs.subq.ai/using-the-api/models/ ; acceso 2026-12-12)
- Features documentadas (SubQ): Reasoning, Files, Images, Function calling, Structured outputs. (https://docs.subq.ai/using-the-api/models/ ; acceso 2026-12-12)
- Parámetros/restricciones documentadas:
  - `temperature` fijo en `1`; omitir o enviar `1`. Cualquier otro valor => `400 unsupported_value`. (https://docs.subq.ai/using-the-api/models/ ; https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
  - `reasoning_effort` no puede apagarse (`none` rechazado con `400 unsupported_value`). (mismas fuentes)
  - `max_tokens` mínimo 1; si se omite, la respuesta puede usar todo el contexto restante; debe caber junto con input. Recomendación SubQ: "setting `max_tokens` above 16,000 or omitting it". (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
  - `n` de 1 a 8; `stop` hasta 4 secuencias; `top_p` 0..1; penalizaciones -2..2; `seed` soportado (best-effort). (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
  - No soportado/rechazado en Chat Completions: `logprobs` true, `top_logprobs` 1-20, `logit_bias` no vacío, `audio`/modalities audio, `web_search_options`, `functions`/`function_call` (deprecated; usar `tools`/`tool_choice`). (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Rate limits SubQ (default, por organización): 250 requests/min; 5,500,000 tokens/min totales; 5,000,000 input tokens/min; 500,000 output tokens/min; 10 concurrent requests; 5,000,000 concurrent input tokens; limit pool separado. (https://docs.subq.ai/using-the-api/rate-limits/ ; acceso 2026-12-12)
- Contexto 12M: "4M tokens, shared between input and output. The 12M-token figure is a research result that's still in development..." (FAQ SubQ). (https://docs.subq.ai/using-the-api/faq/ ; acceso 2026-12-12)

## 3) Controles de pensamiento y qué hace cada nivel según la doc

- Control: `reasoning_effort` (top-level en Chat Completions). (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Default: `high` (también "Reasoning: On, at `high` effort"). (https://docs.subq.ai/using-the-api/models/ ; https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Valores aceptados: `low`, `high`, `max`. No se puede apagar: `none` => `400 unsupported_value`. (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Compatibilidad OpenAI: `minimal`, `medium`, `xhigh` se aceptan y se ejecutan como `low`, `high`, `max` respectivamente. (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Qué hace cada nivel (doc SubQ):
  - `low`: "Short answers, extraction, and latency-sensitive requests." / "for the fastest responses and the fewest reasoning tokens". (https://docs.subq.ai/endpoints/chat-completions-api/ ; https://docs.subq.ai/using-the-api/faq/ ; acceso 2026-12-12)
  - `high` (default): "Most analysis, drafting, and agent loops." (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
  - `max`: "Hard questions over long inputs, where accuracy matters more than latency and cost." (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Comportamiento de razonamiento (doc): "Savant always reasons before it answers" / "Reasoning cannot be turned off". Los tokens de razonamiento se facturan como output (`completion_tokens`) y cuentan dentro de `max_tokens`; una respuesta puede devolver `content: null` con `finish_reason: "length"` si el presupuesto se consumió en razonamiento. (https://docs.subq.ai/using-the-api/models/ ; https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Nota de variabilidad: "Higher effort doesn't always use more tokens. Token use varies by prompt..." (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)

## 4) Fortalezas documentadas (citas)

- Contexto largo + retrieval: "the first model to combine a **4 million-token context window** with exceptional retrieval accuracy..." ; "At 4M tokens, Savant scores 92.6% on RULER." (SubQ launch, https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- Razonamiento multi-documento/multi-hop: "scores 84.5% on AA-LCR and 68% on LongBench V2." (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- Coding/agentes (según benchmark reportado por lab): "66.4% on DeepSWE" ; "strong reasoning capabilities..." (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- Eficiencia/latencia reportada por lab: "At 4M tokens, Savant returns its first token in 45.00 seconds. At 1M tokens, Savant returns its first token in 10.28 seconds." ; "386 [output tokens per second]" en figura comparativa del post. (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- Costo reportado por lab: "$0.10 Input tokens, per 1M $0.50 Output tokens, per 1M $0.01 Cached input tokens, per 1M" y claim "20x lower cost than Sonnet". (https://subq.ai/subq-savant ; acceso 2026-12-12)
- Capacidades de API: tool calling, JSON schema structured outputs, image/PDF input, reasoning, files. (https://subq.ai/introducing-subq-savant ; https://docs.subq.ai/using-the-api/models/ ; https://vercel.com/ai-gateway/models/subquadratic/subq-savant-1.4 ; acceso 2026-12-12)

## 5) Debilidades / limitaciones documentadas (citas)

- No es SOTA en todos los benchmarks reportados por el propio lab: en la tabla de SubQ, Sonnet 5.5 supera a Savant en Fin-RATE (64.8 vs 52.2), DeepSWE (71.0 vs 66.4) y GPQA Diamond (95.6 vs 92.4); Gemini Hydrogen también supera en GPQA/Fin-RATE. (https://subq.ai/introducing-subq-savant ; https://subq.ai/subq-savant ; acceso 2026-12-12)
- Razonamiento siempre activo y temperatura fija: "Savant always reasons before it answers..." ; `temperature` solo `1`; `reasoning_effort` no se puede apagar. (https://docs.subq.ai/using-the-api/models/ ; https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Costo de razonamiento: "Reasoning tokens are billed as output tokens" y pueden agotar `max_tokens` dejando `content` nulo. (https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- Límites de output/rate en SubQ API: 500,000 output tokens/min y 10 concurrent requests (default). (https://docs.subq.ai/using-the-api/rate-limits/ ; acceso 2026-12-12)
- Estado preview: "Savant is available in preview". (https://docs.subq.ai/using-the-api/models/ ; acceso 2026-12-12)
- Riesgo de loops/hallucinations reconocido por el lab en post-training: "Long-running reasoning models can become trapped in repetitive loops..." ; "Reducing loops introduced a trade-off: an increase in hallucinations..." (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- Modalidad imagen solo entrada; no audio/video; `web_search_options` no soportado en Chat Completions. (https://docs.subq.ai/using-the-api/models/ ; https://docs.subq.ai/endpoints/chat-completions-api/ ; acceso 2026-12-12)
- OpenCode free tier: "Free-tier chat models require OpenCode; use paid models or Go from other clients." ; límite diario propio no numérico público ("with its own daily request limit"). (https://opencode.ai/docs/zen/ ; acceso 2026-12-12)
- Privacidad OpenCode free tier: "Not used for model training, but requests are retained and may be reviewed by the provider to detect misuse." (https://opencode.ai/docs/zen/ ; https://raw.githubusercontent.com/anomalyco/opencode/dev/services/site/src/docs/content/console/models.mdx ; acceso 2026-12-12)
- Retención SubQ (API): "Chat Completions and Decisions inputs and outputs are deleted within 60 days of processing..." (salvo excepciones/ZDR). (https://docs.subq.ai/using-the-api/faq/ ; acceso 2026-12-12)

## 6) Benchmarks verificables (fuente primaria, fecha, caveats)

Fuente primaria de benchmarks: SubQ launch post "Introducing SubQ Savant, an Ultra-Long Context Reasoning Model" (2026-12-02, https://subq.ai/introducing-subq-savant ; acceso 2026-12-12) y tabla equivalente en https://subq.ai/subq-savant (acceso 2026-12-12). Son benchmarks **reportados por el propio lab** (no auditoría independiente en esas páginas).

| Benchmark | Capacidad (según SubQ) | SubQ Savant | Sonnet 5.5 | Haiku 5.5 | Gemini Hydrogen | GPT-6 Luna | Caveat |
|---|---|---:|---:|---:|---:|---:|---|
| RULER at 4M (13 tasks) | Retrieval/agregación ultra-long-context | 92.6 | - | - | - | - | Solo Savant reportado; sin comparación directa en tabla. |
| AA-LCR (avg@3) | Razonamiento multi-documento | 84.5 | 82.2 | 81.8 | 72.3 | 84.2 | Comparativo reportado por SubQ. |
| LongBench V2 (8k-2M context range) | Comprensión/razonamiento long-context | 68 | - | - | - | - | Solo Savant reportado. |
| Fin-RATE (random subset of 600 samples, 200 from each task) | Workflows agenticos financieros | 52.2 | 64.8 | 52.5 | 59.6 | 46.4 | Subconjunto aleatorio definido por SubQ. |
| DeepSWE (avg@4) | Agentic software engineering | 66.4 | 71.0 | 59.9 | - | 66.6 | avg@4; Gemini no reportado. |
| GPQA Diamond | Razonamiento científico | 92.4 | 95.6 | 89.6 | 96.8 | 90.5 | Savant no lidera. |

Caveats adicionales documentados por SubQ:
- Metodología/detalle de evaluación externa completa: **no documentado** en estas páginas (solo descripciones breves y notas de subset/avg@k en tabla).
- Latencia/throughput reportados por lab (no benchmark de terceros): TTFT p50 figura "from 4K to 4M tokens"; "At 4M tokens, Savant returns its first token in 45.00 seconds. At 1M tokens, Savant returns its first token in 10.28 seconds"; output "386" tok/s en figura comparativa. (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- RULER por longitud: "98.0% at 128K tokens and 92.6% at 4M..." (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)

## 7) Coste / rate-limits / free-tier públicos

### SubQ API (directo, proveedor)
- Precio listado en product/launch: $0.10 / 1M input, $0.50 / 1M output, $0.01 / 1M cached input. (https://subq.ai/subq-savant ; https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- La página de producto muestra "Free until December 13 · ends December 13" (banner/precio). (https://subq.ai/subq-savant ; acceso 2026-12-12)
- La doc de modelos SubQ muestra actualmente "Pricing: Input Free / Text input Free / Image input Free / Cached input Free / Output Free" y nota de ejemplo de costo; FAQ indica "Savant is pay-as-you-go..." y "Promotional and free credits can expire...". (https://docs.subq.ai/using-the-api/models/ ; https://docs.subq.ai/using-the-api/faq/ ; acceso 2026-12-12)
- **Conflicto de fuentes primarias (mismo proveedor, distintas páginas):** pricing "Free" en docs de modelos vs $0.10/$0.50/$0.01 + "pay-as-you-go"/"free until December 13" en producto/launch/FAQ. Estado real más allá de lo publicado: **no documentado** de forma unívoca; tratar como condición promocional/preview según evidencia disponible.
- Rate limits default SubQ: ver sección 2. (https://docs.subq.ai/using-the-api/rate-limits/ ; acceso 2026-12-12)
- Retención/privacidad SubQ: no usa contenido de clientes para entrenar; Chat Completions/Decisions inputs/outputs eliminados dentro de 60 días (excepciones); ZDR opcional. (https://docs.subq.ai/using-the-api/faq/ ; https://docs.subq.ai/using-the-api/data-retention/ enlazado desde FAQ ; acceso 2026-12-12)

### OpenCode Zen (distribución "SubQ Savant 1.4 Free")
- ID: `subq-savant-1.4-free`; precio listado Free/Free/Free (input/output/cached read). (https://opencode.ai/docs/zen/ ; acceso 2026-12-12)
- Disponibilidad: "free on OpenCode for a limited time, with its own daily request limit." (https://opencode.ai/docs/zen/ ; acceso 2026-12-12)
- Límite diario numérico exacto: **no documentado** públicamente en la página Zen. (https://opencode.ai/docs/zen/ ; acceso 2026-12-12)
- Restricción de uso: "Free-tier chat models require OpenCode; use paid models or Go from other clients." (https://opencode.ai/docs/zen/ ; acceso 2026-12-12)
- Privacidad: "Not used for model training, but requests are retained and may be reviewed by the provider to detect misuse." (https://opencode.ai/docs/zen/ ; https://raw.githubusercontent.com/anomalyco/opencode/dev/services/site/src/docs/content/console/models.mdx ; acceso 2026-12-12)

### Vercel AI Gateway
- Disponible como `subquadratic/subq-savant-1.4`; la página indica "Your use is subject to Subquadratic's Terms & Privacy Policies." (https://vercel.com/ai-gateway/models/subquadratic/subq-savant-1.4 ; acceso 2026-12-12)
- Pricing específico en Vercel: **no documentado** en la página capturada (solo descripción). (https://vercel.com/ai-gateway/models/subquadratic/subq-savant-1.4 ; acceso 2026-12-12)

## 8) Tareas ideales en este repo (CAD/B-rep exacto, triage corpus, lectura masiva, tests, docs) — inferencia etiquetada

> **Inferencia (basada en docs primarias arriba):** las siguientes recomendaciones aplican las capacidades documentadas (4M contexto, razonamiento siempre activo, tool calling/structured outputs, buen RULER/AA-LCR reportado por lab, debilidad relativa en DeepSWE/Fin-RATE frente a Sonnet 5.5) al contexto de este repo. No son claims del proveedor sobre este repo.

- **Lectura masiva / auditoría de código y specs (IDEAL, inferencia):** cargar muchos archivos (parser, stepcode, schemas, docs) en una sola petición para localizar invariantes/regresiones o responder preguntas cross-file. Encaja con 4M contexto y retrieval reportado (RULER 92.6 @4M). Usar `reasoning_effort=high` por defecto; `max` para preguntas difíciles.
- **Triage de corpus / clasificación de fallos con evidencia (IDEAL con cautela, inferencia):** útil para sintetizar logs grandes, agrupar firmas de error y proponer hipótesis. Pero la ejecución/triage real del corpus debe seguir reglas del repo (cloud-build para corpus/gates pesados); el modelo puede asistir en análisis de resultados, no reemplazar el gate.
- **Documentación técnica / RFCs / resúmenes de evidencia (IDEAL, inferencia):** buen encaje para redactar docs a partir de muchas fuentes internas; structured outputs ayudan a extraer campos.
- **Tests (BUENO para diseño/revisión, inferencia):** puede proponer casos, revisar cobertura y razonar sobre invariantes; para ejecutar tests pesados usar cloud-build según AGENTS. DeepSWE reportado 66.4 (debajo de Sonnet 5.5 71.0) sugiere verificar cambios de código con tests reales.
- **CAD/B-rep exacto / geometría numérica (MIXTO, inferencia):** puede ayudar a leer specs, trazar código y razonar sobre invariantes; **no** confiar para cálculos geométricos exactos o conclusiones sin verificación por tests/oráculos. El proveedor no documenta capacidad específica CAD/B-rep.

## 9) Tareas a evitar

- **Cambios geométricos/B-rep finales sin verificación (inferencia):** no usar como oráculo de correctitud geométrica; validar con tests/oráculos del repo.
- **Ejecución de corpus/checks pesados en local (regla repo + inferencia operativa):** no correr corpus/check.sh localmente; usar cloud-build para gates pesados.
- **Dependencia del free tier para datos sensibles (documentado):** OpenCode free tier retiene requests y pueden ser revisadas por misuse; SubQ API retiene 60 días salvo ZDR. No enviar secretos/código sensible al free tier. (https://opencode.ai/docs/zen/ ; https://docs.subq.ai/using-the-api/faq/ ; acceso 2026-12-12)
- **Bajo-latencia interactiva estricta en prompts enormes (documentado/inferencia):** TTFT crece con contexto (45s @4M reportado por lab; mediciones independientes varían). Evitar para loops rápidos con contexto máximo. (https://subq.ai/introducing-subq-savant ; acceso 2026-12-12)
- **Tareas que requieran apagar razonamiento o temperature != 1 (documentado):** no soportado. (https://docs.subq.ai/using-the-api/models/ ; acceso 2026-12-12)
- **Asumir pricing/rate-limit estable sin confirmar (documentado):** hay señales contradictorias de precio/promoción; límite diario OpenCode free no numérico. (https://subq.ai/subq-savant ; https://docs.subq.ai/using-the-api/models/ ; https://opencode.ai/docs/zen/ ; acceso 2026-12-12)

## 10) Nivel de pensamiento recomendado por clase de tarea

> **Inferencia** (mapea la guía oficial de `reasoning_effort` a tareas del repo; la doc oficial define los niveles en https://docs.subq.ai/endpoints/chat-completions-api/).

| Clase de tarea (este repo) | Nivel recomendado | Rationale |
|---|---|---|
| Extracción/ruteo/triage rápido de logs o snippets cortos | `low` | Doc: "Short answers, extraction, and latency-sensitive requests". Menor latencia/costo de razonamiento. |
| Lectura de código, revisión de PR, diseño de tests, resumen de docs | `high` (default) | Doc: "Most analysis, drafting, and agent loops". Balance por defecto. |
| Análisis cross-file sobre contexto muy grande, debugging difícil de CAD/B-rep, síntesis de muchos artefactos de corpus | `max` | Doc: "Hard questions over long inputs, where accuracy matters more than latency and cost". Presupuestar `max_tokens` > 16000 u omitirlo. |
| Cualquier caso donde se intente desactivar razonamiento | no soportado | `none` retorna 400; usar `low` como mínimo. |

## Fuentes primarias (URLs, acceso 2026-12-12)

1. Subquadratic — "Introducing SubQ Savant, an Ultra-Long Context Reasoning Model" (2026-12-02): https://subq.ai/introducing-subq-savant
2. Subquadratic — SubQ Savant product page: https://subq.ai/subq-savant
3. SubQ Docs — Models & pricing: https://docs.subq.ai/using-the-api/models/
4. SubQ Docs — Chat Completions API: https://docs.subq.ai/endpoints/chat-completions-api/
5. SubQ Docs — Rate limits: https://docs.subq.ai/using-the-api/rate-limits/
6. SubQ Docs — Release notes: https://docs.subq.ai/using-the-api/release-notes/
7. SubQ Docs — FAQ: https://docs.subq.ai/using-the-api/faq/
8. OpenCode Docs — Zen / Console models: https://opencode.ai/docs/zen/
9. OpenCode repo (fuente oficial de docs Zen): https://raw.githubusercontent.com/anomalyco/opencode/dev/services/site/src/docs/content/console/models.mdx
10. Vercel AI Gateway — SubQ Savant 1.4 model page: https://vercel.com/ai-gateway/models/subquadratic/subq-savant-1.4

Corroboración secundaria (no usada como fuente primaria de specs): https://models.dev/models/subquadratic/subq-savant-1.4/ , https://pi.dev/models/opencode/subq-savant-1-4-free , https://providers.dev/entries/opencode/subq-savant-1.4-free (acceso 2026-12-12).
