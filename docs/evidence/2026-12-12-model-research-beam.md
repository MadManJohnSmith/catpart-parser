# Beam Contributor (Beam 1.0 501B A23B) — investigación de modelo

- **Fecha de investigación y acceso a fuentes:** 2026-12-12
- **Alcance:** identidad, límites, controles de razonamiento, fortalezas/debilidades documentadas, benchmarks, coste y encaje en `catpart-parser`.
- **Método:** solo documentación oficial/primaria del laboratorio (Reflection AI), de la model card oficial y de los proveedores que lo sirven (OpenCode, Command Code). Cada afirmación cita la fuente que la posee. Cuando un dato no está documentado en fuente primaria se escribe **no documentado**; no se extrapolan especificaciones.
- **Esquema de citas:** `[S1]`…`[S16]` remiten a la tabla de fuentes del final. Todas las fuentes listadas fueron accedidas el **2026-12-12**. Las recomendaciones de tareas y niveles de pensamiento marcadas como **Inferencia** son mías, derivadas de los datos documentados, no afirmaciones del proveedor.

---

## 1. Identidad y proveedor que lo sirve

- **Nombre comercial:** «Beam 1.0 Contributor» / «Beam Contributor». Es un endpoint o tier del modelo abierto **Beam 1.0** de **Reflection AI**, no un modelo distinto documentado. En OpenCode se identifica como `opencode-go/beam-contributor` [S11]; en Command Code como `reflection/beam-contributor:free` [S13].
- **Laboratorio que lo desarrolla:** Reflection AI. Beam es «el primer modelo open-weight de Reflection», con pesos en Hugging Face bajo licencia **Apache 2.0** [S1][S3][S4].
- **Arquitectura del modelo base:** MoE disperso con **501.3B parámetros totales y 23.4B activos**, 52 capas (3 densas + 49 MoE), 256 expertos, ventana de contexto de **1M**, vocabulario de **152k** tokens, modalidad **solo texto**, plantilla de chat **Harmony modificada** y corte de conocimiento **30 de junio de 2026** [S1][S3][S7].
- **Proveedores que lo sirven:**
  - **OpenCode Go** lo lista como «Beam Contributor» entre sus modelos [S11], y Reflection lista a **OpenCode** como inference provider de Beam [S9].
  - **Command Code** lo sirve como `reflection/beam-contributor:free` («Beam 1.0 Contributor», liberado el 1 de diciembre de 2026 según su página) [S13].
  - **Reflection AI** lo sirve en su propia API (`platform.reflection.ai` / `api.reflection.ai`) bajo el ID `Beam-1.0-501B-A23B` [S1][S7].
- **Identidad del checkpoint:** la página de datos de OpenCode para `reflection/beam-contributor` resuelve a la ficha de **Beam 1.0 501B A23B** (`reflection/beam-1.0-501b-a23b`) [S12]. Reflection documenta el concepto de **«Contributor offering/plan»** como un régimen en el que el contenido puede usarse para entrenar sus modelos [S15][S16], pero **no documenta** un checkpoint separado llamado «Beam Contributor»: **no documentado** que sea un modelo distinto del Beam 1.0 501B A23B.

## 2. Ventana de contexto y límites conocidos documentados

- **Contexto:** **1M tokens** (1.048.576). `context_length` es «la petición más grande que el modelo soporta, contando el prompt y la salida generada juntos» [S7].
- **Salida máxima:** **128K tokens** (131.072) por petición [S7]. La tabla oficial indica 128K; el objeto de ejemplo del endpoint de modelos devuelve `max_output_tokens: 131072` [S7]. La ficha de OpenCode Data también recoge 1M de contexto y 131K de salida [S12]; la página de Command Code muestra 1.05M de contexto [S13].
- **Presupuesto de salida por defecto:** el objeto de ejemplo de Reflection trae `max_tokens: 32768`, aunque advierte que los valores por defecto pueden variar por organización [S7].
- **Modalidades:** entrada y salida **solo texto** [S1][S7]. No hay visión, audio ni vídeo documentados.
- **Razonamiento:** es **obligatorio** (`mandatory: true`): el modelo siempre razona y ningún valor de esfuerzo lo apaga [S5][S6][S7].
- **Límites de tasa:** son por organización, en peticiones y tokens por minuto y por día, con límite de concurrencia y posibles allowance diarias de tokens de entrada sin caché y de salida [S8]. Las cifras concretas dependen del plan de cada organización y **no están publicadas**: **no documentado** [S8].
- **Disponibilidad geográfica (tier Contributor en OpenCode):** «No disponible en Angola, Bielorrusia, Camboya, China (incluidas Hong Kong y Macao), Cuba, R D Congo, Guinea Ecuatorial, Irán, Irak, Laos, Libia, Nigeria, Corea del Norte, Rusia, Siria, Turkmenistán, Uzbekistán, Venezuela, ni las regiones de Crimea, Donetsk y Luhansk de Ucrania» [S11].
- **Corte de conocimiento:** 30 de junio de 2026 [S1][S7].

## 3. Controles de razonamiento/pensamiento y qué hace cada nivel

- **Siempre razona.** La documentación de Reflection: «`Beam-1.0-501B-A23B` always reasons»; el formato Harmony añade que «Beam was trained to reason on every turn» y que no existe un nivel que apague el razonamiento (`none` no es válido) [S5][S6].
- **Valores de esfuerzo (`reasoning_effort`):** `low`, `medium`, `high`, `xhigh`, `max`. Lo que documenta Reflection de cada uno [S5]:

| Nivel | Comportamiento documentado |
|---|---|
| `low` | Menos razonamiento, para menor latencia. |
| `medium` | Equilibrio entre calidad y latencia. |
| `high` | Más razonamiento, para problemas más difíciles. |
| `xhigh` | Más razonamiento que `high`. |
| `max` | El máximo razonamiento, para los problemas más difíciles. |

- **Mapeo interno en el formato Harmony:** `minimal`=8, `low`=32, `medium`=64, `high`=128, `xhigh`=256, `max`=512. Si no se pasa esfuerzo, la plantilla usa **512**. «Beam wasn't trained below 8, so smaller values aren't respected» [S6]. El nivel `minimal` aparece en la plantilla Harmony, pero no en la lista de esfuerzos soportados por la API de Reflection (que lista `low`…`max`) [S5][S7].
- **Superficie de API** [S5]:
  - Chat Completions: `reasoning_effort`.
  - Responses: `reasoning.effort`.
  - Messages: `thinking` + `output_config.effort`; `adaptive` razona al esfuerzo indicado (o `high` si se omite), `enabled` equivale a `adaptive` y exige `budget_tokens` ≥ 1024, `disabled` aplica el menor razonamiento (`low`).
- **Lectura del razonamiento:** se devuelve por separado del texto (`reasoning_content`, ítems `reasoning` o bloques `thinking`, según API) [S5].
- **Coste del razonamiento:** los tokens de razonamiento cuentan para el límite de salida, para el conteo de tokens y para los rate limits; si el límite es bajo, el modelo puede agotarse razonando antes de escribir la respuesta [S5].
- **Multi-turno:** hay que devolver el razonamiento previo; el formato Harmony avisa de que «Beam's output degrades when earlier reasoning is missing» y recomienda `allow_missing_thinking=False` al servir [S5][S6].
- **Qué hace exactamente cada nivel en tokens:** la documentación solo da descripciones cualitativas y los enteros de la plantilla; **no documenta** presupuestos de tokens por nivel: **no documentado** [S5][S6].

## 4. Fortalezas documentadas

- **Eficiencia de razonamiento / tokens:** la model card afirma que alcanza calidad comparable a modelos abiertos líderes «using approximately 3x fewer inference-time reasoning tokens» [S1][S3]. El informe técnico lo formula como «3–4x less inference compute than many models of its class» [S2].
- **Ingeniería de software:** resuelve issues reales de GitHub, opera en entornos CLI/DevOps y se integra con harnesses de coding agents; genera código en varios lenguajes [S1][S3].
- **Uso agéntico de herramientas:** tareas de horizonte largo, integración MCP y navegación; ejecuta flujos multi-paso desde instrucciones en lenguaje natural [S1][S3].
- **Razonamiento (matemáticas y ciencia):** resolución de problemas de nivel graduado, demostración de teoremas y matemática aplicada; la model card indica que la calidad de razonamiento «transfers to debugging, planning, and self-correction during agentic execution» [S1][S3].
- **Contexto largo:** 1M de contexto logrado con una fase de midtraining en dos etapas sobre datos verificables, según el informe técnico [S2]; la model card y los docs de Reflection confirman el límite de 1M [S1][S7].
- **Pesos abiertos y desplegables:** Apache 2.0, con checkpoints BF16, FP8 y NVFP4, soporte de Transformers, vLLM y SGLang, y drafter especulativo DFlash 2 [S2][S3][S4].
- **Escala de entrenamiento documentada:** 23.8T tokens de preentrenamiento y una campaña de RL asíncrona en 10.5K GB300 con >100M rollouts en 4 semanas [S2].

## 5. Debilidades y limitaciones documentadas

- **Idioma:** el modelo «was developed predominantly for English» [S1][S3]; la model card de Hugging Face lo marca con idioma `en` [S3].
- **Solo texto:** sin entrada/salida multimodal [S1][S7].
- **Seguridad/alineamiento:** en las Iris Safety Evaluations, la tasa de cumplimiento con peticiones **inocuas** es **81.5%** (BF16), es decir, todavía rechaza o desvía parte de las peticiones legítimas; la tasa de rechazo/desvío de peticiones dañinas es 88.9% [S1][S3].
- **Benchmarks comparativamente bajos (BF16, valores oficiales):** AA Omniscience (índice, split público) **10.8**; CriPT AA **16.3%**; SWE Atlas Codebase QnA **31.8%**; Tau3 Banking **36.1%**; SciCode **49.2%**; HLE sin herramientas **36.0%** [S3]. Son puntuaciones de la propia model card, no una comparación externa; indican dónde el modelo rinde menos en términos absolutos.
- **Caveat de leaderboard de Terminal-Bench:** la sección de resultados de evaluación de la página de Hugging Face lista `Terminalbench 4` con **3\*** y `Terminalbench 4.1` con **6.4\***, esta última descrita como «Official Terminal-Bench 4.1 leaderboard run: mini-swe-agent harness, reasoning effort none, 66 tasks x 5 trials» [S3]. Son versiones distintas del benchmark que el 80.1% auto-reportado en Terminal Bench v2.1 [S3], por lo que **no son directamente comparables**, pero documentan que el resultado depende fuertemente del harness y de la configuración de razonamiento.
- **Dependencia del historial de razonamiento:** «Beam's output degrades when earlier reasoning is missing»; muchos clientes compatibles con OpenAI descartan `reasoning_content` del historial [S6].
  - **Emparejamiento posicional de tool results:** los IDs de llamada no forman parte del formato; Beam empareja resultados por posición. Resultados en orden incorrecto «render without an error, but Beam then reads each result as the answer to a different call» [S6].
- **Límite de salida compartido con el razonamiento:** un `max_tokens` bajo puede cortar la respuesta antes de que se escriba [S5].
- **Caveats de benchmark:** las evaluaciones de la model card se hicieron con `temp=0.7, top_p=0.99` y son auto-reportadas por el laboratorio; AutomationBench y AA Omniscience son «public split only» [S3]. **No documentado** en fuentes primarias: una reproducción independiente de los números.
- **Tier Contributor (datos):** los prompts y completions pueden usarse para entrenar modelos; no soporta ZDR; retención de 30 días [S11][S15][S16]. La documentación de límites de Command Code indica 1.000 peticiones/día para el tier gratuito [S13][S14].
- **Límites de tasa:** dependen de la organización y del plan, sin cifras públicas [S8].

## 6. Benchmarks públicos verificables

Todos los valores de la tabla son de la **model card oficial** de Reflection (BF16), salvo donde se indique [S3]. Fecha de referencia: modelo creado el **5 de octubre de 2026** [S7], anunciado el **16 de octubre de 2026** [S4] e informe técnico enviado el **19 de noviembre de 2026** [S2]. La fecha exacta de ejecución de cada benchmark **no está documentada**: **no documentado** [S2][S3].

| Benchmark | Beam BF16 | Categoría | Fuente | Caveat |
|---|---:|---|---|---|
| DeepSWE v1.1 | 43.3% | Agentic coding / terminal | [S3] | Auto-reportado |
| SWE Bench Pro v2-Hard | 76.5% | Agentic coding / terminal | [S3] | Auto-reportado |
| SWE Bench Pro v1 | 66.1% | Agentic coding / terminal | [S3] | Auto-reportado |
| Terminal Bench v2.1 | 80.1% | Agentic coding / terminal | [S3] | Auto-reportado; ver caveat de Terminal-Bench 4/4.1 en §5 |
| SWE Atlas Codebase QnA | 31.8% | Agentic coding / terminal | [S3] | Auto-reportado |
| SWEBench Multilingual | 78.3% | Agentic coding / terminal | [S3] | Auto-reportado |
| SWEBench Verified | 81.6% | Agentic coding / terminal | [S3] | Auto-reportado |
| AIME 2026 | 97.7% | Reasoning | [S3] | Auto-reportado |
| HLE (no tools) | 36.0% | Reasoning | [S3] | Auto-reportado |
| HLE (with tools) | 51.1% | Reasoning | [S3] | Auto-reportado |
| SciCode | 49.2% | Reasoning | [S3] | Auto-reportado |
| CriPT AA | 16.3% | Reasoning | [S3] | Auto-reportado |
| GPQA Diamond | 90.6% | Reasoning | [S3] | Auto-reportado |
| LiveCodeBench | 88.3% | Reasoning | [S3] | Auto-reportado |
| AutomationBench | 39.3% | Tool calling / search | [S3] | Split público solamente |
| MCP Atlas | 80.8% | Tool calling / search | [S3] | Auto-reportado |
| Tau3 Banking | 36.1% | Tool calling / search | [S3] | Auto-reportado |
| BrowseComp (con gestión de contexto) | 76.8% | Tool calling / search | [S3] | Auto-reportado |
| DeepSearchQA (con gestión de contexto) | 80.5% | Tool calling / search | [S3] | Auto-reportado |
| AA-LCR | 78.2% | General | [S3] | Auto-reportado |
| LongBench v2 | 67.5% | General | [S3] | Auto-reportado |
| IFBench | 79.6% | General | [S3] | Auto-reportado |
| AA Omniscience (índice) | 10.8 | General | [S3] | Split público solamente |

**Caveats globales:** (a) las variantes FP8 y NVFP4 difieren ligeramente de BF16 [S3]; (b) todas las cifras son del propio laboratorio, con `temp=0.7` y `top_p=0.99` [S3]; (c) no hay reproducción independiente documentada en las fuentes primarias consultadas: **no documentado**.

## 7. Coste, rate limits y free tier (si son públicos)

- **Reflection API (first-party):** en beta pública, «access is free but subject to daily usage limits», con reset diario a las 12:00 AM hora del Pacífico; los límites pueden cambiar [S10]. Los rate limits se aplican por organización y pueden incluir allowance diarias de entrada sin caché y de salida [S8]. **No hay precio por token publicado para la API beta** en las fuentes consultadas: **no documentado** [S10].
- **Tier Contributor:** Reflection documenta el régimen `contributor` de retención: el contenido «may be kept as under standard retention, and may also be used to train Reflection's models» [S15]. ZDR «is not supported through any offering where Reflection uses your data to train our foundational models (e.g., Contributor Plan)» [S16].
- **OpenCode Go:** el plan Go cuesta **$10/mes** (Go Plus $40/mes; Go Teams $20/miembro/mes; hay términos de 3, 6 y 12 meses) [S11]. **Beam Contributor aparece como Free** y los modelos pagos comparten una allowance mensual [S11]. En OpenCode, la retención es de **30 días** y «Beam Contributor: Free in exchange for permission to use your prompts and completions to train models» [S11].
- **Command Code:** «Beam 1.0 Contributor» aparece como **Free** con precio $0.00/M de entrada, salida y caché, «while the free tier lasts» [S13]; la documentación de límites indica que `beam-contributor:free` es gratis «up to 1000 requests a day» mientras dure el free tier [S14].
- **Referencia de precio del Beam pagado (no Contributor):** OpenCode Data lista $0.30/M entrada, $1.00/M salida y $0.04/M caché para `reflection/beam-1.0-501b-a23b` [S12].

## 8. Tareas IDEALES en este repo (derivadas de §4–§7)

Contexto del repo (según el encargo): `catpart-parser` es un parser/reverse-engineering del formato binario CATIA CATPart, con foco en CAD/B-rep exacto, triage de corpus, documentación y tests. Todo lo siguiente es **Inferencia** a partir de las capacidades documentadas:

1. **Lectura masiva de especificaciones y evidencias** (varios ficheros largos a la vez): 1M de contexto [S7] y buenas puntuaciones en AA-LCR 78.2% y LongBench v2 67.5% [S3]. Ideal para resumir y cruzar notas de `docs/evidence/`.
2. **Trabajo agéntico con shell y tests** (ejecutar, leer salida, iterar): Terminal Bench v2.1 80.1% y MCP Atlas 80.8% [S3]; el formato soporta tool calling [S7].
3. **Edición de código y tests en varios ficheros**: SWE-bench Verified 81.6% y SWE Bench Pro v2-Hard 76.5% [S3].
4. **Razonamiento sobre semántica de B-rep y especificaciones**: GPQA Diamond 90.6% y AIME 2026 97.7% [S3], con la cautela de SciCode 49.2% [S3]: usar el modelo para proponer hipótesis, pero verificar con tests y corridas diferenciales del repo.
5. **Triage de corpus con la evidencia dentro del contexto**: el contexto largo ayuda [S7], pero el AA Omniscience index de 10.8 [S3] desaconseja confiar en conocimiento memorizado; hay que darle los ficheros y dejar que cite.
6. **Redacción/actualización de documentación**: buena capacidad de código y texto largo [S3], con la limitación de que fue desarrollado predominantemente para inglés [S1]: si el entregable va en español, revisar el resultado.

## 9. Tareas a EVITAR

- **Inspección de imágenes, capturas o dibujos de CAD:** el modelo es solo texto [S1][S7].
- **Tareas triviales con latencia crítica** (clasificar una línea, responder al instante): el razonamiento es obligatorio y consume tokens de salida [S5][S6].
- **Cálculo o geometría exactos sin verificación**: SciCode 49.2% [S3] y AA Omniscience 10.8 [S3] muestran que no conviene aceptar cifras o hechos sin test/diff.
- **Bucles agénticos en harnesses que descartan `reasoning_content`:** la calidad se degrada [S6].
- **Tool calls en paralelo con resultados que puedan volver desordenados:** el emparejamiento es posicional [S6].
- **Temas posteriores al corte de conocimiento (30-jun-2026)** [S1].
- **Datos confidenciales del corpus en el tier Contributor:** los prompts/completions pueden usarse para entrenamiento y no hay ZDR [S11][S15][S16].
- **Uso desde regiones donde el tier no está disponible** [S11].

## 10. Nivel de pensamiento recomendado por clase de tarea

**Inferencia** a partir de las descripciones oficiales de cada nivel [S5][S6]; Reflection no documenta presupuestos de tokens por nivel (**no documentado**).

| Clase de tarea | Nivel recomendado | Por qué |
|---|---|---|
| Búsquedas, formateo, ediciones de una línea, navegar ficheros | `low` | Menor latencia para tareas simples [S5]. |
| Edición rutinaria de código, tests, borradores de docs, triage con evidencia en contexto | `medium` | Equilibrio calidad/latencia [S5]. |
| Refactor multi-fichero, debugging, bucles agénticos de test-fix, razonamiento de B-rep | `high` | Problemas más difíciles [S5]. |
| Síntesis de muchas evidencias largas, diagnóstico diferencial complejo | `xhigh` | Más razonamiento que `high` [S5]. |
| Geometría/matemática más dura, decisiones de arquitectura de alto riesgo | `max` | El máximo esfuerzo, a costa de latencia y tokens [S5]. |

---

## Fuentes

Todas accedidas el **2026-12-12**.

| ID | Fuente | URL |
|---|---|---|
| S1 | Reflection AI — Beam Model Card | https://reflection.ai/beam-model-card |
| S2 | Reflection Team — Beam Model Technical Report (arXiv:2611.26358, 19-nov-2026) | https://arxiv.org/abs/2611.26358 |
| S3 | Reflection — Model card oficial Beam-1.0-501B-A23B (Hugging Face) | https://huggingface.co/reflection/Beam-1.0-501B-A23B |
| S4 | Reflection AI — «Beam is now available» (16-oct-2026) | https://reflection.ai/blog/beam-is-available |
| S5 | Reflection Developer Docs — Reasoning | https://developers.reflection.ai/reasoning |
| S6 | Reflection Developer Docs — Beam Harmony format | https://developers.reflection.ai/harmony-format |
| S7 | Reflection Developer Docs — Models | https://developers.reflection.ai/models |
| S8 | Reflection Developer Docs — Rate limits | https://developers.reflection.ai/rate-limits |
| S9 | Reflection Developer Docs — Third-party providers | https://developers.reflection.ai/third-party-providers |
| S10 | Reflection AI — Reflection API Beta Pricing Information | https://reflection.ai/legal/beta-pricing-information |
| S11 | OpenCode — Go (planes, modelos, privacidad y regiones) | https://opencode.ai/docs/console/go/ |
| S12 | OpenCode Data — Beam 1.0 501B A23B (la URL de `beam-contributor` resuelve aquí) | https://opencode.ai/data/reflection/beam-contributor |
| S13 | Command Code — Beam 1.0 Contributor | https://commandcode.ai/models/beam-contributor-free |
| S14 | Command Code — Pricing & Limits | https://commandcode.ai/docs/resources/pricing-limits |
| S15 | Reflection AI — How We Keep our API Safe | https://reflection.ai/legal/how-we-keep-our-api-safe |
| S16 | Reflection AI — Reflection's Support of ZDR | https://reflection.ai/legal/reflection-support-of-zdr |

---

Rama: `fleet/dyn-135-research-beam` · SHA base: `bd6648b` (el SHA del commit de entrega se reporta al entregar; un commit no puede citar su propio SHA) · Fuentes primarias consultadas: 16

Top-3 fortalezas: 1) eficiencia de razonamiento (≈3× menos tokens de razonamiento; 3–4× menos cómputo de inferencia) [S1][S2]; 2) coding y uso de herramientas fuerte (SWE-bench Verified 81.6%, Terminal Bench v2.1 80.1%, MCP Atlas 80.8%) [S3]; 3) contexto de 1M con pesos abiertos Apache 2.0 y despliegue propio [S2][S3][S4].

Top-3 debilidades: 1) predominantemente inglés y solo texto [S1][S3][S7]; 2) benchmarks bajos en conocimiento/recuperación (AA Omniscience 10.8, SWE Atlas Codebase QnA 31.8%, Tau3 Banking 36.1%) y resultados sensibles al harness [S3]; 3) depende del historial de razonamiento, empareja tool results por posición y el tier Contributor entrena con los datos del usuario [S6][S11][S15][S16].
