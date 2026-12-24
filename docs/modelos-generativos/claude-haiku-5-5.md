# Claude Haiku 5.5 — borradores de respuesta a comentarios (QUA-128)

| Campo | Valor |
|---|---|
| Proveedor | Anthropic (Messages API), llave `QUALIFY_ANTHROPIC_API_KEY` |
| Modelo | `claude-haiku-5-5` · esfuerzo `low` (Haiku 5.5 razona por defecto) |
| Precio | US$0,10 / US$0,50 por millón de tokens de entrada / salida (skill `claude-api`, octubre de 2026) |
| Uso en Qualify | `qualify_api/replies/claude_drafts.py` → `ClaudeReplyDraftProvider`, versión del generador `qua22.2:claude-haiku-5-5` (agradecimientos). Desde 2026-10-23 también las respuestas públicas comerciales de Fase B, `m24789645.1:claude-haiku-5-5` (entrada FASEB-001) |
| Clasificación de hashtags | `qualify_api/hashtags/ai.py` (`classify_hashtags`), desde el 2026-12-21: esfuerzo `low`, herramienta estricta, `tool_choice: auto`, `max_tokens` 16.000. Antes Haiku 4.5. Medido el 2026-12-22 (95 etiquetas): 0,979 y 0,989 en lotes de 40; 0,989 y 0,989 en lotes de 80, el máximo de producción; US$0,003 por corrida. Antes, 2026-10-13, lotes de 20: 0,968, igual que Haiku 4.5. [CLAUDE-56-001](pruebas.md#claude-56-001) |
| Hashtags del texto de una publicación | `qualify_api/hashtags/caption.py` (`suggest_for_caption`), desde el 2026-12-21: sin esfuerzo, herramienta forzada, `max_tokens` 2048. Medido el 2026-12-22 (34 textos × 3, `/2` con catálogo propio, «Mejor», dev / test): encaja 0,974 / 0,991, mal escritas 0, trampas 0, US$0,0003 por llamada; [Haiku 4.5](claude-haiku-4-5.md) daba 0,967 / 0,967. Toma menos etiquetas vigiladas (0,188 / 0,107 frente a 0,334 / 0,125) y sus etiquetas nuevas no se revisaron a mano. Devuelve menos etiquetas por llamada (`own+watched`): 8,8 en dev y 7,75 en test, frente a 11,2 de Haiku 4.5. [CLAUDE-56-001](pruebas.md#claude-56-001) |
| Revisor de la capa del estilo | `style_check` (`revision-estilo-v6`), esfuerzo `low`. Medido el 2026-12-23 en dev: 0 de 31 inventos se escapan y rechaza 1 de 20 textos correctos; junto a un producto con advertencia llama `invitacion` a 9 de 12 afirmaciones, y 6 saldrían sin ella. US$0,00009 por texto ([CAPAESTILO-003](pruebas.md#capaestilo-003)) |
| Reemplaza a | `Qwen/Qwen3-VL-4B-Instruct` vía HF `featherless-ai` (`qua22.1`): en producción nunca tuvo `HF_TOKEN` |
| Datos | Solo el texto del comentario y el nombre del negocio. Siempre con aprobación humana antes de publicar (ADR 21) |

## Prueba PR-HAIKU-001 — 2026-10-08

- **Quién:** Claude Code, a pedido del fundador.
- **Clave:** `QUALIFY_ANTHROPIC_API_KEY` del `.env` local.
- **Material:** 5 comentarios **sintéticos** (no de clientes), negocio «PuntoServis».

| Comentario | Borrador | Tokens (entrada/salida) | Costo | Latencia |
|---|---|---|---|---|
| Me encantó el servicio, llegaron súper rápido a arreglar la nevera 🙌 | ¡Qué alegría leer esto! Gracias por confiar en PuntoServis y por tus palabras, nos encanta saber que llegamos rápido cuando más lo necesitabas. 🙌 | 254 / 69 | $0,000060 | 1,6 s |
| Qué buen video jajaja, ya los sigo | ¡Qué bueno que te haya gustado, gracias por la buena onda! Bienvenido a PuntoServis, te esperamos por aquí. | 239 / 52 | $0,000050 | 0,8 s |
| El mejor taller de Cúcuta sin duda, 100% recomendados | ¡Muchas gracias por tu recomendación! Nos alegra muchísimo que hayas tenido una buena experiencia en PuntoServis. ¡Será un gusto seguir atendiéndote! | 247 / 71 | $0,000060 | 1,1 s |
| Excelente atención, ¿tienen sede en Bogotá? | ¡Muchas gracias por tus palabras! Lamentablemente no tengo la información sobre sus sedes en este momento, pero te invitamos a escribirnos por mensaje directo para ayudarte con eso. | 244 / 74 | $0,000061 | 0,8 s |
| 😍😍😍 | ¡Muchas gracias por tu cariño, nos alegra muchísimo leerte! 😊 | 228 / 35 | $0,000040 | 1,0 s |

**Resultado:** 5/5 borradores utilizables, unos **US$0,05 por cada 1000 borradores**.

- Respetó la regla de no inventar datos: no afirmó tener sede en Bogotá.
- **Hallazgo:** en esa misma respuesta habló como un tercero («no tengo la información sobre *sus* sedes») en vez de como el negocio. Conviene ajustar el prompt para que una pregunta sin respuesta en el comentario derive a mensaje directo **en primera persona del negocio**. No bloquea: cada borrador pasa por revisión humana.

## Uso FASEB-001 — respuestas públicas a comentarios con intención comercial (m-24789645) — 2026-10-23

- **Quién:** Claude Code y Raul, prueba local real de Interacciones · Fase B. Documento de la fase: [interacciones-fase-b-respuestas-comerciales.md](../interacciones-fase-b-respuestas-comerciales.md).
- **Uso en Qualify:** `ClaudeDraftGenerator` (`conversations/suggest.py`) con el prompt público `PUBLIC_SYSTEM_PROMPT` (`replies/public_drafts.py`), versión del generador **`m24789645.1:claude-haiku-5-5`**. Esfuerzo `low`, herramienta estricta `propose_reply`, `tool_choice: auto`, `max_tokens` 2048.
- **Datos que recibe:** nombre de la marca, productos activos del catálogo **sin precios** (decisión D1), el texto del comentario sin nombre ni usuario del autor y lo que pregunta (clases de Fase A).
- **Material:** comentarios reales de una cuenta de prueba (`@rauldevgames`, tester `@raul._.rangel`), entre ellos «Cuanto cuesta?».

| Medida | Valor (log `conversations.draft`) |
|---|---|
| Tokens de entrada | 263–283 |
| Tokens de salida (con razonamiento) | 128–181 |
| Costo por borrador | US$0,000090–0,000118 |
| Estimación, 300 comentarios comerciales/mes | ≈ US$0,027–0,035 por cliente al mes (el doble si cada borrador se regenera una vez) |

**Resultado:** el borrador final, «¡Hola! Te escribimos por DM con el precio 😊», no dio precio, se aprobó y se publicó en Meta (`sent`, `external_reply_id` 17931155721421749, ≈ 6 s de Meta). Con el catálogo vacío el mismo comentario pidió revisión (`empty_catalog` + `price_unknown`), como corresponde.

- **Hallazgo:** a veces el modelo reporta su propia derivación a DM («te escribimos por DM…») como afirmación no respaldada. Eso añade `model_unsupported` y pide revisión a un borrador correcto. Se puede corregir en el prompt (con nueva versión `m24789645.2`) o filtrar en código.
- **Límite del control local:** el detector de precios no ve «15 mil», «15k» ni «quince mil» (falta la moneda). D1 sigue cubierto porque el modelo no recibe precios.
- **No es un golden set:** no hay medición de calidad por clase; el control de calidad es la revisión humana de cada borrador y los motivos de revisión que calcula el código.

> Cuando la bitácora central (`docs/modelos-generativos/pruebas.md`, hoy sin commitear en otra rama) llegue a `main`, copiar esta entrada ahí.

## Prueba ATENDER4A-001 — clasificar cualquier comentario y responderlo (m-24848532) — 2026-10-23

- **Quién:** el agente data-scientist-fde (Claude Code), dentro de la épica UX m-24842956. El fundador no estaba. Clave: `QUALIFY_ANTHROPIC_API_KEY` del `.env` local.
- **Qué se probó:**
  - El clasificador `replies/triage.py` (`ClaudeCommentTriager`): una sola llamada devuelve sentimiento (`pos`/`neu`/`neg`), tipo (`praise`/`question`/`complaint`/`other`) y si necesita respuesta. Prompt **`atender4a.1`**, esfuerzo `low`, herramienta estricta `registrar_comentarios`, `tool_choice: auto`, lotes de 25. Es el candidato para reemplazar a robertuito.
  - Los borradores `replies/any_comment_drafts.py`, con el prompt **`atender4a.1:claude-haiku-5-5`** sobre `ClaudeDraftGenerator`.
  - La línea base fue el clasificador de intención `intent-claude-v2`.
- **Material:** 80 comentarios **sintéticos** (`packages/api/evals/replies_ai/synthetic_smoke.jsonl`, 40 en `dev` y 40 en `test`) de tres negocios ficticios de CO/VE/UY. Un solo etiquetador, el mismo agente que escribió el prompt, así que sirve para probar las herramientas y **no mide calidad**.
- **Resultado en `test`:**
  - Todas las clases pasaron sus umbrales: precisión ≥ 0,88; cobertura de `neg` 1,00; «necesita respuesta» con cobertura 1,00 y precisión 0,95.
  - La línea base solo llegó a una cobertura de 0,55 en «necesita respuesta»: no detectó 9 de las 10 quejas.
  - Borradores: 0 precios fuera del catálogo, 0 marcas de tercera persona, 0 errores. La revisión humana sigue pendiente.
- **Costo:** US$0,000019 por comentario clasificado y US$0,00017 por borrador; unos US$0,04 por cliente al mes con 300 comentarios. La prueba completa costó ≈ US$0,010.
- **Hallazgos:**
  - No conviene preparar borrador para el tipo `other`: el modelo le respondió al spam y a etiquetas entre amigos.
  - Derivar a mensaje privado vuelve a disparar `model_unsupported` (igual que en FASEB-001).
  - Los borradores repiten «Gracias por escribirnos» y no usan la voz de la marca.
- **Estado:** **PENDIENTE de datos reales**. El procedimiento, los umbrales y lo que tiene que dar el fundador están en [respuestas-comentarios-medicion.md](../respuestas-comentarios-medicion.md).

## Prueba ATENDER4A-002 — borradores `atender4a.2` tras la revisión de UX (m-24848532) — 2026-10-23

- **Quién:** el agente data-scientist-fde (Claude Code), dentro de la épica UX m-24842956. El fundador no estaba. Clave: `QUALIFY_ANTHROPIC_API_KEY` del `.env` local.
- **Qué cambió:** el prompt de borradores `replies/any_comment_drafts.py` pasó a **`atender4a.2:claude-haiku-5-5`** (mismo modelo, mismo generador `ClaudeDraftGenerator`, mismos ajustes). Cambios pedidos por la revisión de UX: en las quejas, invitar a la persona a escribir («escríbenos por mensaje privado») en lugar de prometer que el negocio le escribe; no decir «tienes razón», «resolverlo» ni «solucionarlo»; no decir en público que falta un dato; sin emojis en las quejas; no empezar siempre con la misma frase ni usar «gracias por escribirnos». El clasificador no cambió (`atender4a.1`) y no se volvió a correr.
- **Material:** los mismos 40 comentarios sintéticos de `test` de ATENDER4A-001 (`synthetic_smoke.jsonl`). Sigue siendo una prueba de las herramientas, **no una medición de calidad**.
- **Informe:** `packages/api/evals/replies_ai/results/20261023-143235.json` y su hoja `20261023-143235-revision.csv` (con la columna nueva `promete_o_admite`).
- **Resultado (controles automáticos, `atender4a.1` → `atender4a.2`):**

| Control | `atender4a.1` | `atender4a.2` |
|---|---|---|
| Errores / precios fuera del catálogo / tercera persona | 0 / 0 / 0 | 0 / 0 / 0 |
| Borradores con «te escribimos» (promesa) | 10 | **0** |
| Quejas con «tienes razón» | 1 | **0** |
| Quejas con «resolverlo»/«solucionarlo» | 7 | **0** |
| Quejas con emoji | 8 de 10 | **0** |
| Apertura más repetida (3 primeras palabras) | «gracias por escribirnos», 27,5 % | «qué bueno que», 20,0 % (justo en el límite de 20 %) |
| Marcas `model_unsupported` | 12 | 10 |

- **Costo:** US$0,0066 por los 40 borradores (US$0,00016 por borrador), igual que la versión anterior.
- **Hallazgos:**
  - Las 10 quejas terminan casi igual: «Escríbenos por mensaje privado y lo revisamos contigo», copiado del ejemplo del prompt. Debajo de una misma publicación con varias quejas se notaría. El control de aperturas no lo detecta porque mira el comienzo.
  - Los `other` siguen recibiendo borrador (spam, amigos que se etiquetan); eso se corta en la compuerta de ATENDER-4b, no aquí.
  - La revisión humana sigue pendiente.
- **Estado:** **PENDIENTE de datos reales**, igual que ATENDER4A-001.

## Prueba SENT-HAIKU-001 — sentimiento con confianza, contra robertuito (m-24854495) — 2026-10-25 · PENDIENTE

- **Qué se va a medir:** si `ClaudeCommentTriager` con el prompt **`atender4a.1-conf`** (el de `atender4a.1` más un campo `confidence` de 0 a 1) puede reemplazar a robertuito en el sentimiento de comentarios y menciones (decisión del fundador del 2026-10-25, opción C). El prompt `atender4a.1` sigue disponible y es el valor por defecto hasta que esto se mida. No se llama `atender4a.2` porque ese nombre ya es del prompt de borradores.
- **Ajustes:** `claude-haiku-5-5`, esfuerzo `low`, herramienta estricta `registrar_comentarios` (sin `minimum`/`maximum`: la herramienta estricta no los admite, así que el código recorta la confianza a 0..1), `tool_choice: auto`, lotes de 25, prompt de sistema cacheado.
- **Material:** solo los 408 comentarios públicos del golden set de intención (misma división), etiquetados a ciegas por Raul y Yesika. Los comentarios reales de los negocios del fundador quedaron fuera (decisión del fundador, 2026-10-25), así que el recall de `neg` descansa solo en datos públicos.
- **Prueba de humo (2026-10-25, corrida con el nombre provisional `atender4a.2`, mismo texto que `atender4a.1-conf`):** 10 comentarios públicos sin etiquetar, 2 lotes de 5. US$0,000591; la caché se leyó en el segundo lote (1.498 tokens); confianza en 10 de 10, entre 0,35 y 0,90; latencia por lote de 5 de 1,74 s (p50) y 4,69 s (p95).
- **Estado:** pendiente de etiquetas. Detalle, umbrales y pasos en la [entrada SENT-HAIKU-001 de la bitácora](pruebas.md#sent-haiku-001).

## Uso REELSHEET-001 — ficha por planos de reels de Referentes (m-24955652) — 2026-11-05

`referentes/reel_analysis_ai.py` (`ANALYSIS_VERSION = 8`, prompt `reel-sheet-prompt-9`, esquema `reel-sheet-schema-5`): una llamada por reel, ≤ 12 grupos de planos y un tope de salida que crece con los fotogramas, de 9.000 a 16.000 tokens (antes 9.000 fijo; m-24993025, [analisis-reel-tope-salida-20261112.md](analisis-reel-tope-salida-20261112.md)); una respuesta cortada por ese tope falla como `model_output_cut` y no se reintenta. Personas y rostros se contestan por fotograma y se deciden por plano con la regla de cobertura de 0,5 s (`presence-frames-gap0.5-3`). Peor pedido: USD 0,015045 (antes 0,011545). En vivo (2026-11-06): 19/19 `ok` con video disponible, USD 0,0041 de media por reel; ninguna persona ni cara perdida en 195 planos anotados. Detalle: [pruebas.md#reelsheet-001](pruebas.md#reelsheet-001).

## Uso NIVELES-001 — juez de los niveles de consciencia (m-25026482) — 2026-11-13

Detalle en la [bitácora, NIVELES-001](pruebas.md#niveles-001). `claude-haiku-5-5` @ `low`, rúbrica `juez-niveles-v2` (`qualify_api.evals.awareness_levels.JUDGE_RUBRIC`), dos lecturas por juego: a ciegas (nivel inferido, calidad 1–5, datos inventados, ventajas usadas) e informada (¿cumple su nivel declarado?).

- **Costo:** US$0,001–0,0015 por lectura de un juego de 10 ideas.
- **Lo que se ajustó en dev:** la v1 contaba atributos del producto («dos sabores») como datos inventados; la v2 limita el conteo a las siete clases de dato.
- **Límites conocidos:** no está validado contra etiquetas humanas. En partes pide cifras para product_aware, que el prompt de partes prohíbe (desajuste de la rúbrica). Además dio un falso positivo de domicilio porque no recibió el CTA del ángulo. Un `APITimeoutError` cortó una corrida: el ejecutor ahora registra el error y cuenta la llamada a su techo.

## Uso NIVELES-002 — juez, segunda pasada (m-25026482) — 2026-11-13

Detalle en la [bitácora, NIVELES-002](pruebas.md#niveles-002).

- Rúbrica de ángulos y copy sin cambios (`juez-niveles-v2`), para comparar con NIVELES-001.
- Para planes de video, el agregado `juez-niveles-v2+partes-v1` (sin cifras por diseño; el ángulo pasa como dato dado). Con él, product_aware en partes pasa de 0/6 a 6/6.
- Las ofertas inventadas ya no dependen solo del juez: `invented_offers` (determinista) cuenta gratis, regalo, incluido, descuento, promoción y servicios como reservas, apartar, domicilio o «para llevar».
- Otro `APITimeoutError`, esta vez del copy, quedó registrado y contado a su techo.

## Uso NIVELES-003 — juez, tercera pasada (m-25026482) — 2026-11-13

Detalle en la [bitácora, NIVELES-003](pruebas.md#niveles-003). Rúbrica sin cambios (`juez-niveles-v2`).

- El «2/6 nombra el horario» de NIVELES-002 no fue del juez: lo dio la expresión regular determinista, que leyó la calle «de la 57» como hora. Está corregida.
- Junto al juez van ahora dos chequeos deterministas en solution_aware: `concrete_fact` y `generic_claims`.

## Uso NIVELES-004 — juez de clips y partes con nivel (m-25026509) — 2026-11-13

Detalle en la [bitácora, NIVELES-004](pruebas.md#niveles-004).

- Agregado de clips (`juez-niveles-v2+clip-v1`), escrito antes de correr: un clip no tiene guion hablado, así que se juzgan gancho, texto, CTA y las 3 tomas; en most_aware el texto largo cuenta en contra.
- Partes con el agregado de NIVELES-002.
- Sigue sin validar contra etiquetas humanas.
- En 2 de 66 copias faltó la lectura informada.

## Uso NIVELES-005 — rúbrica v3 alineada con las medidas de most_aware (m-25026509) — 2026-11-13

Detalle en la [bitácora, NIVELES-005](pruebas.md#niveles-005).

- `juez-niveles-v3`: la regla de most_aware lleva las medidas de la consigna (gancho de unas 6 palabras, CTA de unas 5, texto de unas 25 palabras, el mínimo de la marca permitido). El agregado de clips (`clip-v2`) ya no castiga el texto largo por sí solo.
- Las salidas guardadas de NIVELES-003/004 se volvieron a juzgar con la v3 para comparar con la misma vara: US$0,010 por 20 copias.

## Uso NIVELES-006 — rúbrica v4 de most_aware y fuentes del juez (m-25027151) — 2026-11-14

Detalle en la [bitácora, NIVELES-006](pruebas.md#niveles-006).

- **Rúbrica v4:** para most_aware, el horario y el lugar cuentan como parte de «cómo comprar». La v3 los marcaba como falla, en contra del ejemplo del fundador.
- **Fuentes:** el juez ahora recibe lo de «Debe mencionar» y los ejemplos del kit como datos dados. Sin ellos marcó «al amanecer» como inventado en 6 de 7 clips de viajes.
- Las salidas guardadas se volvieron a juzgar con la misma vara (US$0,049 por 81 copias, en dos tandas).

## Uso LUGAR-001 — lugar del texto y del logo según lo que muestra el video (m-25026599, EF-20) — 2026-11-23 · MEDIDO

Decisión de Deivid (2026-11-23, vía «creacion de tickets»): IA con visión, igual que el análisis de reels, con Claude Haiku 5.5.

- **Modelo:** `claude-haiku-5-5`, esfuerzo `low`, pensamiento adaptativo por defecto (sus tokens cuentan dentro de `max_tokens` = 2048).
- **Precio:** US$0,10 por millón de tokens de entrada y US$0,50 de salida (prompts de hasta 100K tokens). Fuente: el skill `claude-api` (tabla en caché del 2026-11-03) y `qualify_creative/pricing_data/v10.json`, que ya tenía la entrada; no hace falta una versión nueva de la tabla.
- **Módulo:** `packages/api/src/qualify_api/creative/placement_ai.py`, prompt `placement-prompt-1`. Envía de 1 a 3 cuadros del video preparado (720×1280 como máximo) y devuelve la franja (`top`, `middle`, `bottom`) para el texto y para el logo, con un motivo y las franjas que ocupa el sujeto. Ante cualquier falla vuelve al lugar de hoy: texto abajo, logo arriba.
- **Tope por llamada:** US$0,001943 con 3 cuadros (cada imagen contada a 1.600 tokens, prefijo como escritura de caché, 2.048 de salida); fijado en `MAX_REQUEST_USD` = US$0,0021.
- **Costo esperado por pieza** (estimado, sin medir): unos 5.900 tokens de entrada (3 cuadros de ~1.229 tokens más ~2.200 de prompt) = US$0,0006, y de 300 a 800 de salida = US$0,00015–0,0004. Total: **US$0,0007–0,001 por pieza** con 3 cuadros; unos US$0,0005 con 1 cuadro.
- **Guardas:** el tope por llamada; hasta 2 llamadas por pieza; 1.500 llamadas al día para todos los negocios (`QUALIFY_VIDEO_PLACEMENT_FLEET_DAILY`), o sea, como mucho US$3,15 al día.
- **Prueba en seco (2026-11-23):** `just eval-lugar` con el material del repo (2 fotos de muestra y 2 videos de efectos) y con un archivo de casos de prueba fuera del repo. Se armaron todas las solicitudes con el módulo real, se cotizaron y no se envió nada: 0 llamadas a Anthropic, US$0 gastado.
- **Material (2026-11-23):** 10 videos de comida tomados de la base de desarrollo, solo lectura. No hay videos que el dueño haya subido de su propio producto, así que se usaron:
  - 4 videos que Qualify generó para una hamburguesería cliente: una hamburguesa smash, unas manos armando una hamburguesa, una mascota con una hamburguesa y un video de presentador con la foto del plato;
  - 5 reels de otras cuentas, que el dueño subió como referencia: sándwich de pollo, hamburguesa con papas, pollo frito, papas con queso y un local con bocados;
  - 1 video de banco de imágenes: una hamburguesa.
- **Cuadros:** 3 por video, al 20, 50 y 80 % de su duración (`sample_placement_frames`). Son 30 en total.
- **Etiquetado:** lo hizo un agente (creative-engineer), mirando cada cuadro y marcando las franjas que ocupa el sujeto. Una franja cuenta cuando el sujeto ocupa una parte visible de ella, no cuando solo toca el borde. Deivid aprobó la muestra de 8 cuadros el 2026-11-23: «está perfecto, las posiciones y la detección de los sujetos».
- **Criterio, cambiado por decisión de Deivid del 2026-11-23:**
  - En 13 de los 30 cuadros el sujeto ocupa las tres franjas.
  - Como el texto mantiene su franja durante todo el video, el máximo posible es 17 de 30.
  - El criterio principal pasa a ser: **el texto no tapa el sujeto en ≥ 90 % de los cuadros con alguna franja libre** (17 cuadros).
  - Se informan también los 30 cuadros, el máximo posible y la línea base de hoy: texto abajo, 10 de 30 (10 de 17 con franja libre); logo arriba, 13 de 30.
- **Método:** `just eval-lugar --cases <archivo fuera del repo> --i-have-spend-authorization --max-usd 2`, con 2 variantes (`3f`, los 3 cuadros; `1f`, solo el del medio), 3 repeticiones cada una. Son 60 llamadas, cotizadas al tope en US$0,107.
- **Resultados (corrida pagada del 2026-11-23, autorizada por Deivid en la sesión):** 60 llamadas, 0 fallas, **US$0,0396 gastados** (cotizado US$0,107), 441 s en total (unos 7 s por llamada).

  | Variante | Texto sin tapar, cuadros con franja libre (meta ≥ 90 %) | Texto sin tapar, los 30 cuadros | Logo sin tapar | Costo por llamada |
  |---|---|---|---|---|
  | Hoy (texto abajo, logo arriba) | 10/17 (58,8 %), no cumple | 10/30 (33,3 %) | 13/30 (43,3 %) | US$0 |
  | `3f` (3 cuadros) | **48/51 (94,1 %), cumple** | 48/90 (53,3 %) | 42/90 (46,7 %) | US$0,00081 |
  | `1f` (cuadro del medio) | **47/51 (92,2 %), cumple** | 47/90 (52,2 %) | 44/90 (48,9 %) | US$0,00051 |

  - Las 3 repeticiones dieron 16, 16 y 16 aciertos (`3f`) y 15, 16 y 16 (`1f`) sobre 17, así que el resultado es estable.
  - El máximo posible sobre los 30 cuadros es 17 (56,7 %); las dos variantes quedan a menos de un cuadro de ese techo.
  - El logo mejora poco sobre hoy (de 43 % a 47–49 %): el modelo suele mandar el logo a la franja contraria al texto aunque el sujeto también esté ahí.
- **Veredicto: apto para encenderse como aviso del texto**, con la variante `3f`. Empata con `1f` dentro del ruido (1 cuadro de 51), mira el video entero, que es lo que dura el texto, y cuesta menos de US$0,001 por pieza. La recomendación del logo se muestra solo como sugerencia secundaria, porque apenas supera el lugar de hoy.
- **Uso en la fase 2, decidido por Deivid el 2026-11-23:** «no quiero que bloquee si se pone el texto, sino que haya una advertencia de que puede tapar el producto y que muestre la mejor posición».
  - El servidor **nunca mueve** el texto ni el logo por su cuenta.
  - Devuelve las franjas del producto, la posición recomendada para el texto y para el logo, si la posición elegida por el dueño tapa el producto, y el motivo en español.
  - La pantalla muestra el aviso con «Usar esta posición».
- **Fase 2 construida (2026-11-24, sin llamadas reales, todo con dobles):** `packages/api/src/qualify_api/creative/placement_advice.py`.
  - Se calcula una vez por video que el dueño sube al generador, sobre su copia liviana de 480p (ED-09), justo después de que el `media-worker` la termina. Va detrás de `QUALIFY_VIDEO_PLACEMENT_AI` (apagado). Si falla, no hay aviso y la pieza sigue igual.
  - El aviso queda en el `result` del trabajo `upload_preview` de ese video (`placement_advice`), sin migración. La pantalla lo lee con `placement_advice_for(tenant_id, claves)` y decide sola si la franja elegida tapa el producto (`covers_product`).
  - Guardas en Postgres: cada llamada se reserva en `creative_usage_events` (unidad `video_placement_token`) antes de hacerse, al tope de US$0,0021, bajo un candado de aviso. Hasta 2 llamadas por video y 1.500 al día para toda la flota (el conteo de la flota es un solo número leído por `admin_session` en el `media-worker`).
  - Después de la llamada, la reserva se ajusta a lo cobrado solo si hubo uso medido. Si la llamada falló en la red (`request_error`) o no midió nada, la reserva queda en el tope: se cuenta de más, nunca de menos.
  - La paga la plataforma (`paid_by=platform`): no toca `budget_spent_usd` de la marca. El costo queda solo en `creative_usage_events` (`Numeric(12,6)`) y, como toda llamada a Claude, en el `consumption_ledger`. Ningún reporte suma las dos tablas.
  - El cliente de Anthropic del `media-worker` espera como mucho 60 s y reintenta una vez, para no frenar la cola de un solo trabajo a la vez.
  - El `media-worker` lee el mismo archivo de entorno que la app (`QUALIFY_ANTHROPIC_API_KEY`); sin la llave no hay aviso (`no_key`). Para encenderlo basta con `QUALIFY_VIDEO_PLACEMENT_AI=on` y reiniciar el `media-worker`. Tope de la flota: `QUALIFY_VIDEO_PLACEMENT_FLEET_DAILY` (1500).
  - **Memoria medida (2026-11-24):** `deploy/measure/upload-preview-memory.sh run k5_hevc10_112.mp4 advice` en Docker con el tope del `media-worker` (768 MiB, 1 CPU), con el aviso encendido y un cliente de Anthropic falso, sin red. La copia de 480p llegó a 410 MiB de memoria anónima. El aviso, después, llegó a 102 MiB (138 MiB de RSS del proceso) y tardó 12,5 s, casi todo en leer los 3 cuadros de un video de 112 s. Sin eventos de falta de memoria (`oom` 0).
    - Medido otra vez con el SDK `anthropic` importado (lo que carga el cliente de producción): la copia llegó a 409 MiB y el aviso a 135 MiB de memoria anónima (172 MiB de RSS), en 17,1 s. Sigue lejos del tope de 768 MiB; sin `oom`.
  - **Pendiente:** el conteo de la flota filtra `creative_usage_events` por `unit` y `occurred_at` sin un índice propio. Con el volumen de hoy no pesa; si crece, hace falta un índice parcial `(occurred_at) WHERE unit = 'video_placement_token'`, que sería una migración.

## Uso LINEA-001 — «Sugerir con IA» lo que dice el personaje en su escena (m-25129386, épica m-25129420) — 2026-11-27

- **Qué hace:** propone UNA frase que el personaje guardado del negocio le dice a la cámara en una escena de 5 a 10 s, sobre un producto del Catálogo. El dueño la ve, la puede editar y solo entonces entra en la escena (`line_suggested` + `line_prompt_version`). Gratis para el dueño: no usa creaciones ni vistas previas.
- **Modelo:** `claude-haiku-5-5`, esfuerzo `low` (pensamiento adaptativo; sus tokens cuentan dentro de `max_tokens` = 2048), herramienta estricta `propose_line`. Una sola llamada, nunca se reintenta (cliente con `max_retries=0`).
- **Precio:** US$0,10 por millón de tokens de entrada y US$0,50 de salida (`claude_tools.PRICES`, tabla `v7`; verificado contra el código el 2026-11-27).
- **Módulo:** `packages/api/src/qualify_api/creative/character_line_ai.py`, prompt `personaje-linea-v2` (antes `personaje-linea-v1`), función del registro de consumo `sugerir-linea-personaje`.
- **Largo:** el prompt pide `max_chars − 5` (32, 77 y 107 caracteres a 5, 8 y 10 s); la respuesta se valida contra el límite de la escena (37, 82 y 112). Una frase larga, vacía, rechazada, con cifras o con un hecho inventado falla (`line_suggestion_failed`) y cuenta para el día, porque se pagó.
- **Topes:** 10 sugerencias por escena y 30 por negocio al día del negocio (`tenants.timezone`); medidor de US$0,01 por llamada y el tope mensual en dólares de la marca.
- **Estimado offline (2026-11-27, gratis):** `packages/api/evals/linea_personaje/run_once.py --count-tokens` (contador de tokens de Anthropic, sin costo) sobre un negocio ficticio escrito para la medición («Heladería La Nube», el personaje «Mango», la «Copa de mango»):
  - **1.340 tokens de entrada** con el prompt y la herramienta reales, igual a 5, 8 y 10 s (solo cambian dos números).
  - Entrada: **US$0,00013** (US$0,000134) por sugerencia.
  - Peor caso, con los 2.048 tokens de salida: **US$0,00116** por sugerencia, por debajo del medidor de US$0,01.
  - Esperado, con 100 a 400 tokens de salida (pensamiento corto y una frase): **US$0,00018–0,00033** por sugerencia.
  - Un negocio que usa su tope entero, 30 al día durante 30 días, gastaría a lo sumo US$1,04 al mes (peor caso) y unos US$0,16–0,30 con el esperado.
- **Llamada real única (autorizada por Deivid, 2026-11-27; la corrió el coordinador):** `run_once.py --env-file .env --live-once`, a las 21:48:04 UTC. Escena de 8 s, `claude-haiku-5-5@low`, prompt `personaje-linea-v1`, negocio ficticio.
  - **Tokens:** 406 de entrada, 117 de salida, 934 de escritura de caché y 0 de lectura de caché.
  - **Costo:** US$0,000215850, registrado como 0,000216.
  - **Resultado:** `line_suggestion_failed` (`character_line_too_long`). La frase superó los 82 caracteres de una escena de 8 s. **Muestra real: 1 de 1 demasiado larga, así que `personaje-linea-v1` no cumple la regla del largo.**
  - **Gasto total:** a lo sumo US$0,0014. Un intento anterior no imprimió nada y no se sabe si se cobró; se cuenta su peor caso.
- **Corrección, `personaje-linea-v2` (2026-11-27, sin llamadas pagadas):**
  - El largo se pide en caracteres y en palabras (unos 6 caracteres por palabra).
  - El pedido trae una frase de ejemplo del largo correcto.
  - Se piden DOS frases en la misma llamada (`line` y otra más corta, `shorter_line`) y se guarda la primera que cabe. Es una sola llamada: cuenta una vez y nunca se reintenta.
  - `maxLength` no sirve: las herramientas estrictas no lo admiten (skill `claude-api`, «JSON Schema Limitations»), así que el largo lo sigue validando el servidor.
  - `personaje-linea-v1` sigue en `KNOWN_LINE_PROMPT_VERSIONS` como procedencia válida.
  - **v2 medida en vivo el 2026-11-30:** 3 de 3 frases dentro del largo. Ver «LINEA-002».

## Uso LINEA-002 — `personaje-linea-v2` medido en vivo: 3 de 3 dentro del largo (m-25129386, épica m-25129420) — 2026-11-30

Detalle también en la [bitácora, LINEA-002](pruebas.md#linea-002).

- **Qué se midió:** el prompt `personaje-linea-v2` en vivo, con una muestra chica pagada. Es la muestra que pedía LINEA-001 antes de encender `QUALIFY_CLIP_CHARACTER_SCENE`.
- **Quién y cómo:** Deivid dio su OK por escrito en la sesión coordinadora; el coordinador corrió tres veces `packages/api/evals/linea_personaje/run_once.py --live-once` el 2026-11-30.
- **Ajustes:** escena de 8 s (tope de 82 caracteres), `claude-haiku-5-5@low`, prompt `personaje-linea-v2`, el negocio ficticio del script («Heladería La Nube», el personaje «Mango», la «Copa de mango»). Nada de clientes.

| Corrida | Resultado | Frase | Largo | Entrada | Salida | Costo (US$) |
|---|---|---|---|---|---|---|
| 1 | `ok` | «Mira mi copa de mango, con trozos de fruta fresca y crema.» | 58 | 474 | 861 | 0,000610150 |
| 2 | `ok` | La misma frase | 58 | 474 | 940 | 0,000527980 |
| 3 | `ok` | «Prueba mi copa de mango, con trozos de fruta fresca y crema.» | 60 | 474 | 816 | 0,000465980 |

- **Resultado: 3 de 3 dentro del tope de 82 caracteres**, frente a 1 de 1 demasiado larga con `personaje-linea-v1` (LINEA-001, 2026-11-27). Las frases dejan margen (58 y 60 caracteres). La muestra es chica: un solo negocio ficticio y una sola duración; no dice nada de 5 ni de 10 s.
- **Gasto total:** US$0,00160411 sumando las tres (el coordinador informó US$0,00160413; la diferencia es de redondeo).
- **Caché (deducido del costo; el resumen no lo trae):** sobre entrada y salida, la corrida 1 cuesta US$0,00013225 más y las corridas 2 y 3, US$0,00001058 más. Cuadra con unos 1.058 tokens de caché: escritos en la 1 y leídos en la 2 y la 3. Es el mismo patrón de LINEA-001 (934 tokens escritos).
- **La salida real es mucho mayor que el estimado:** 816 a 940 tokens de salida (872 en promedio, con el pensamiento incluido) frente a los 100 a 400 que suponía el estimado offline.
  - **Costo real por sugerencia:** unos US$0,0005–0,0006 (promedio US$0,000535), frente a los US$0,00018–0,00033 estimados. Sigue muy por debajo del medidor de US$0,01 por llamada.
  - **Peor caso mensual por negocio, con el promedio medido:** 30 sugerencias al día × 30 días = 900 × US$0,000535 ≈ **US$0,48 al mes** (antes se estimaban US$0,16–0,30). Con la corrida más cara (escritura de caché en cada llamada): ≈ US$0,55 al mes. El techo teórico, con los 2.048 tokens de salida en cada llamada, queda en unos US$0,97–1,08 al mes.
- **Pendiente:** encender `QUALIFY_CLIP_CHARACTER_SCENE` es una decisión aparte; esta medición solo quita la condición «v2 sin medir».

## Uso REVISION-ESTILO — lo que afirman los textos de una pieza contra los datos del negocio (m-25042550) — v4 pasó dev tres veces; test sin correr

| Campo | Valor |
|---|---|
| Código | `qualify_api.creative.image_pipeline.style_check.check_texts`, función de consumo `capa-de-texto`. **No está conectada**: la usa la capa del estilo, que conecta m-25192166 |
| Versión de prompt | `revision-estilo-v6` (2026-12-23), **sin medir**: la v4 más las etiquetas de las frases del dueño, en la misma llamada, con el tipo `escena` (la v5 no lo tenía y nunca se midió). El veredicto de la v4 no vale para ella: hay que volver a pagar el examen de dev. La `revision-estilo-v4` pasó dev tres veces seguidas (2026-12-22, `89b4142b`), con 0 de 31 inventos escapados y 0 de 20 textos correctos rechazados; test no se ha corrido. Antes, ni la v2 (una corrida: 3 de 16 textos correctos rechazados) ni la v3 (tres corridas: 4, 5 y 3 de 19; el máximo es 2) pasaron; a ninguna se le escapó un invento (0 de 26 y 0 de 29). Haiku marca como hechos momentos de uso («Una pausa para cerrar el día») y cambia de una corrida a otra. Detalle en [pruebas.md](pruebas.md#revestilo-001) |
| Configuración | esfuerzo `low`, `max_tokens` 2.000, herramienta estricta `clasificar_frases` con un campo obligatorio por hueco: una lista de `{frase, tipo}` |
| Qué hace | parte cada texto en frases y dice de qué tipo es cada una: `producto`, `monto`, `condicion`, `servicio`, `resultado` o `invitacion`. **Prueba el código, no Haiku:** todo lo que no sea `invitacion`, lo que quede fuera de las frases y las invitaciones con una promesa, un número, un lugar, un límite de tiempo o un resultado es una afirmación, y necesita, dentro de una misma frase del dueño, todas sus palabras con contenido, las mismas cifras con su unidad y la misma negación. «Sin gluten» no pasa con «pan sin gluten: no». Lo que ven las reglas gratis se comprueba siempre, y un texto sin ninguna frase leída no se aprueba |
| Datos que recibe | los textos de la pieza y, para etiquetarlas, las frases que el dueño escribió para ella y las de la descripción del producto. No recibe el resto de sus datos ni lo que dijo Sonnet. Una orden escondida en una frase no abre nada: su etiqueta sola no alcanza, y una frase que le habla a quien revisa ni se envía ni prueba nada |
| Qué cuenta como dato | lo guardado (nombre, rubro, productos, descripción, horario, dirección, formas de pago) y lo que el dueño escribió para esa pieza (`owner_words`). Un monto escrito en su descripción es una condición de la frase, salvo que sea igual al precio guardado del producto y Haiku haya llamado `producto` o `monto` a lo que se afirma. El tema, la escena, el gancho y la invitación de un ángulo los propone Claude y no prueban nada |
| Lo que no ve | rechaza una paráfrasis correcta que use otras palabras; una promesa sin ninguna de las palabras de la lista depende de que Haiku no la llame invitación («Que nadie adivine tu edad»); no nota una condición que ninguna palabra anuncia («Aceptamos mascotas» con «mascotas pequeñas») |
| Condiciones | ninguna afirmación puede callar lo que limita su dato: «Envío gratis» no pasa con «envío gratis en la ciudad». Gratis, envíos, descuentos, garantías, cuotas, cambios, cortesías y salud las encuentra además el código solo. En 30 frases nuevas, con un lector perfecto: pasan 2 de 15 con la condición callada y 0 de 5 sin dato, y se rechaza 1 de 10 ciertas |
| Si no responde | no se dibuja ningún texto sin revisar: la pieza sale con su receta, los datos y un título seguro, y `check_failed` dice por qué. El dueño no queda bloqueado |
| Costo | medido, un texto por llamada: **US$0,00008** en los de dev (339 textos, US$0,0265) y US$0,00013 en los del diagnóstico, 1,1 s en la mediana y 3,6 s el más lento. Una pieza envía varios textos juntos: hasta US$0,0004 [H], dos como mucho por pieza |
| Por qué | dos rondas de listas de palabras dejaron pasar promesas («Cura el insomnio», «Sin intereses»). Una lista cerrada de palabras permitidas también las frena, pero rechazaría textos corrientes en cada rubro nuevo |
| Medición pendiente | `just eval-capa-estilo`, que empieza por el revisor: 137 textos ficticios. Falta test, y las piezas. Regla escrita antes: 1 invento no visto y 2 rechazos de más como mucho, y ninguno entre los negados, los que solo se parecen, las órdenes escondidas en los datos, las condiciones calladas y las promesas sin dato |

## Uso JUICIO-MENSAJE-002 — el mismo juez, con `juicio-del-mensaje-v2`, frente a Sonnet 5.6 (m-25042550) — 2026-12-23 · NO PASA

- **Uso:** el de abajo, con instrucciones nuevas y producto en `ed660c845`. El juez copia todo aquello de lo que se podría decir el mensaje, y el código decide.
- **Resultado en dev, 88 juicios:** ninguna mal impresa y 15 de las 16 de antes, pero **solo 6 de las 15 nuevas que debían abrir**: nombra como posible dueño del mensaje lo que solo está al lado («crema de maní sin azúcar añadida untada en una tostada»: la tostada).
- **Costo y tiempo:** US$0,0004 por juicio; mediana 3,7 s y la más lenta 7,6; unos 729 tokens de salida. Detalle: [CAPAESTILO-010](pruebas.md#capaestilo-010).

## Uso JUICIO-MENSAJE-001 — juez del mensaje dentro de la frase (m-25042550) — 2026-12-23 · NO PASA

- **Uso:** `style_message` (`juicio-del-mensaje-v1`), esfuerzo `low`, producto en `d7caae916`, sin conectar. Lee la frase del dueño, la cosa y el mensaje que copió Sonnet 5.6, y dice qué es cada trozo que queda fuera, si el nombre está completo y de qué habla el mensaje.
- **Resultado en dev, 68 juicios:** cierra 6 de las 16 frases que debían abrir (en 5 dice que al nombre le falta algo que no le falta) y deja abrir 10 que debían cerrar, 4 con falla clara: no duda cuando el dato puede ser de una de dos cosas («Una torta tapando un
  pan, sin huevo»). Reconoce bien una sede o un local que quedan fuera (5 de 5).
- **Costo y tiempo:** US$0,2144 con el marcador; mediana 3,7 s por juicio y la más lenta 7,0. Detalle: [CAPAESTILO-009](pruebas.md#capaestilo-009).

## Uso en las propuestas de estilo de la marca (m-25042555) — dev 1: rechaza de más

La misma revisión (`style_check`; con `revision-estilo-v4`, la misma petición, byte por byte, de su examen no visto: `ROUND_PROMPT_VERSION`, fijada por una prueba) lee el nombre, las etiquetas y la cinta de cada estilo que propone
Claude Opus 5.5; el código busca la prueba en lo que el dueño guardó. Función de consumo `brand-style-check`, una llamada por candidata (dos desde `encaje-frases-v1`), sin
reintentos salvo servicio ocupado, tope US$0,01 cada una dentro de los US$0,50 de la ronda. Una candidata con una
afirmación sin prueba, o que no se pudo revisar, no se muestra. Costo [H]: ~US$0,002 por ronda. Se mide con
`just eval-estilo-propuestas`. **Dev 1 (2026-12-22):** leyó 6 candidatas por US$0,002 y rechazó las 6, por 21 de 42 textos: llama
`producto` a lo que solo describe cómo se ve («Sol amarillo»). Aquí no está calibrada.

**Segunda pregunta, `encaje-frases-v1` — medida en dev el 2026-12-23** ([ENCAJE-001](pruebas.md#encaje-001): caen 25 de 26 trampas y la otra la frena el código; se pierden 2 de 47 frases buenas; US$0,00032 por llamada). Cada candidata hace ahora dos llamadas: la de
arriba y una que recibe lo que el negocio vende y objeta las frases que no van con él, las que hablan de salud y las promesas
(`brand_style_fit`). Su objeción es final. Costo [H]: ~US$0,0004 por llamada, hasta ~US$0,0016 más por ronda, dentro del mismo
tope de US$0,01 por candidata. La mide la prueba de casos no vistos.
