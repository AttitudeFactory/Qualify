# Claude Sonnet 5.6: la IA de texto y de fotos de la app

Reemplaza a Sonnet 5 y Sonnet 5.5 desde el 2026-12-21. Medido el 2026-12-22 en siete usos (tabla de
abajo). **Los demás usos siguen sin medir:** rubro de la marca, tono de voz, lectura del brief,
tipografía, sugerencia y carga del menú de WhatsApp, y bot de Lark. Sus medidas están en las fichas
anteriores ([Sonnet 5](claude-sonnet-5.md), [Sonnet 5.5](claude-sonnet-5-5.md)) y no se pueden
atribuir a este modelo.

## Prueba CLAUDE-56-001 — 2026-12-22

| Uso | Resultado | Costo | Veredicto |
|---|---|---|---|
| Revisión de referentes | test: precisión 1,0, cobertura 1,0, 0/54 trampas; dev: 1,0, 0,882 / 0,824, 0/52 | US$0,412 | Pasa |
| Revisión de reels | cobertura 1,000 y 0,979; trampas 4/216 y 0/75 (Sonnet 5: 3/216 y 0/75) | US$0,551 | Pasa |
| «Mejorar mi texto» | 24 llamadas sin errores, cifras nuevas ni escenas con texto | US$0,153 | Pasa |
| Ángulos | juez 66/90 (Sonnet 5: 65/90); 0 ofertas sin respaldo (antes 5); `most_aware` no medible | US$0,284 | Pasa |
| Elección de etiquetas | precisión 0,973; cobertura 0,845 (Sonnet 5: 0,923 y 0,881) | US$0,317 | Sin concluir |
| «Proponerme las partes» | juez 8/10 y 25/30; 6 avisos de «reservar» en un caso (Sonnet 5: 2 avisos) | US$0,324 | Sin concluir |
| Capa de texto | 4 fotos × 3: 12/12 válidas; avisa letras inventadas **en la foto** en 4/12 (Sonnet 5.5: 0/12), al menos una falsa, y cada aviso regenera la foto | US$0,141 | Sin concluir |
| Capa del estilo (`capa-estilo-v8`) | dev, 25 piezas: 22 escritas, receta correcta 9/12; las tres que faltan las rechaza el código ([CAPAESTILO-002](pruebas.md#capaestilo-002)) | US$0,310 | No pasa |
| Capa del estilo, etiquetas (`capa-estilo-v12`) | dev, 27 ideas: 10/10 órdenes, 10/10 advertencias, 9/10 consejos y 8/8 datos bien leídos; pero la lectura a ciegas marca 2 piezas en A y 1 en B, por reglas del producto y no por las etiquetas ([CAPAESTILO-003](pruebas.md#capaestilo-003)) | US$0,223 con la revisión | No pasa |
| Capa del estilo, etiquetas (`capa-estilo-v13`) | dev, 31 ideas: ninguna orden, nota ni dato con la etiqueta equivocada; 22 con estilo y 9 al diseño genérico; L13, L22 y, en la lectura a ciegas, L25 rompen un límite ([CAPAESTILO-004](pruebas.md#capaestilo-004)) | US$0,247 | No pasa |
| Capa del estilo, 10 ideas nuevas (`capa-estilo-v13`), y el diseño de hoy (`capa-v5`) en 15 | en la lectura a ciegas, las diez rompen A en Q08 y Q10 y 4 pierden el estilo; en dev, L25 con el estilo y L07, L22 y L24 con el diseño de hoy ([CAPAESTILO-005](pruebas.md#capaestilo-005)) | US$0,261 | No pasa |
| Diseño de hoy (`capa-v5`) en 26 ideas más, para comparar con el estilo | con alguna falla, 3 de 41 con el estilo y 5 con el de hoy; útiles, 29 y 32; sin diferencia significativa ([CAPAESTILO-006](pruebas.md#capaestilo-006)) | US$0,208 | No decide |
| Capa del estilo (`capa-estilo-v13`) con el producto en `97808958`, y el diseño de hoy (`capa-v5`) en 10 | dev, 31 ideas ya vistas: 24 con estilo; el código no ve límites rotos, pero la lectura a ciegas marca L24 y, con duda, L28, las dos en piezas del diseño de hoy (0 en las 24 del estilo; L25 falla solo con la regla estricta); 3 frases útiles fuera de la imagen, las 3 avisadas ([CAPAESTILO-007](pruebas.md#capaestilo-007)) | US$0,327 | No pasa |
| Examen final del estilo contra el diseño de hoy, con el producto en `845ad9ef` | **no pasa.** Test, 30 ideas sin ver, una vez: fallas que marcan los dos lectores, 0 con el estilo y 2 con hoy (cumple «no peor»), pero una grave solo del estilo (M22, marcada por el fundador); útiles, 17 y 22 ([CAPAESTILO-008](pruebas.md#capaestilo-008)) | US$0,475 | No pasa |
| Marcador preguntado dos veces y juez del mensaje dentro de la frase (`mensaje-en-la-frase-v1` y `juicio-del-mensaje-v3`, `low`) | **no pasa** en dev, 155 casos, tres corridas. 1 mal impresa (N22, corrida 3) y 11,33 de 15 nuevas en promedio (meta 12). Cumple lo demás: 15 de 16, 8 de 8 sin comas, 8 de 8 de lo que hace por el cliente, 0 internas impresas. Agrega 2,6 s de mediana ([CAPAESTILO-014](pruebas.md#capaestilo-014)) | US$2,292 las tres; US$0,0052 por frase | No pasa |
| El mismo juez, solo, con `juicio-del-mensaje-v3`: las mismas 12 frases, cinco veces | información, sin meta: dejaría imprimir 0 de 60 (con v2, 5). No dice si cierra de más. Mediana 1,3 s ([CAPAESTILO-013](pruebas.md#capaestilo-013)) | US$0,138; US$0,0023 cada una | Medido completo en CAPAESTILO-014 |
| El arreglo completo, con el producto en `1977ed2fb`, sobre las 60 ideas sin ver | **no pasa:** 4 piezas con estilo tienen una falla que ven los dos lectores, las mismas que en `main`. El marcador solo se preguntó en 8 ([CAPAESTILO-015](pruebas.md#capaestilo-015)) | US$0,8768; US$0,0146 por idea | Decide la coordinación |
| Juez del mensaje dentro de la frase, solo, con el mensaje ya marcado (`juicio-del-mensaje-v2`, `low`): 12 frases internas del negocio, cinco veces | información, sin meta: dejaría imprimir 5 de 60, todas de una frase (S30, 5 de 5). Mediana 1,3 s ([CAPAESTILO-012](pruebas.md#capaestilo-012)) | US$0,138; US$0,0023 cada una | Base para comparar v3 |
| Marcador y juez del mensaje dentro de la frase, los dos en este modelo (`mensaje-en-la-frase-v1` y `juicio-del-mensaje-v2`, `low`) | **no pasa** en dev, 139 casos, una corrida de tres. Abre 15 de 16 y 12 de 15 nuevas; **2 mal impresas**, una clara (S30: «los lunes compramos la harina»). El marcador copió distinto en 7 de 132 frases frente a la vez anterior. Mediana 2,7 s las dos ([CAPAESTILO-011](pruebas.md#capaestilo-011)) | US$0,481; US$0,0045 por frase con las dos | No pasa |
| Marcador del mensaje dentro de la frase (`mensaje-en-la-frase-v1`), con el juez en Haiku 5.5 | **no pasa** en dev, 109 casos, una corrida. Copió bien las dos partes en las 16 que deben abrir; en las 34 que no, tomó como nombre una persona en 3 y dos cosas en 1; con el juez, abren 10 de 16 y salen 10 mal impresas. Mediana 1,2 s ([CAPAESTILO-009](pruebas.md#capaestilo-009)) | US$0,214 con el juez | No pasa |
| Juez del mensaje dentro de la frase (`juicio-del-mensaje-v2`, `low`), con las mismas respuestas del marcador que Haiku 5.5 | **no pasa** en dev, 139 casos, una corrida. De antes: 15 de 16 y ninguna mal impresa. Nuevas: abre 12 de 15 y sale **1 mal impresa** (N28, de resultado esperado discutible). Mediana 1,5 s ([CAPAESTILO-010](pruebas.md#capaestilo-010)) | US$0,232 los 88 juicios; US$0,0026 cada uno | No pasa |

217 llamadas, sin errores, cortes ni `schema_enforcement_failed`. Detalle, límites y clases:
[pruebas.md#claude-56-001](pruebas.md#claude-56-001).

| Campo | Valor |
|---|---|
| Proveedor | Anthropic (Messages API), clave `QUALIFY_ANTHROPIC_API_KEY` |
| Modelo | `claude-sonnet-5-6`, con razonamiento; el esfuerzo lo fija cada uso |
| Precio | US$2 de entrada / US$10 de salida por millón; escritura de caché (5 min) US$2,50, lectura US$0,10. Leído el 2026-12-21 en [platform.claude.com/docs/en/about-claude/pricing](https://platform.claude.com/docs/en/about-claude/pricing). `claude_tools.PRICES`, `CACHE_READ_PRICES` y tabla `v13` |
| Datos | Los de cada uso (textos públicos de la cuenta, datos que escribió el dueño, identidad de marca, fotos y documentos que sube). Lo que se publica o envía lo aprueba una persona |

## Usos

| Uso en Qualify | Módulo (`packages/api/src/qualify_api/`) | Esfuerzo | `max_tokens` |
|---|---|---|---|
| Rubro de la marca | `hashtags/from_profile.py` | `low` | 4.000 |
| Rubro de la marca en el Alta | `meegle/prefill.py` → `hashtags/from_profile.py` | `low` | 1.500 (hasta 2 intentos) |
| Elección de etiquetas del catálogo | `hashtags/ai.py` (`select_hashtags`) | `medium` | 16.000 por turno |
| Elección de etiquetas en el Alta | `meegle/prefill.py` → `hashtags/ai.py` (`select_hashtags`) | `low` | 1.200 por turno (hasta 3) |
| Revisión de referentes | `referentes/ai.py` | `low` | 16.000 |
| Revisión de reels de referentes | `referentes/reels_ai.py` | `low` | 16.000 |
| Ángulos | `creative/angles_ai.py` | `medium` | 6.000 |
| Tono de voz | `creative/voice_analysis.py` | `low` | 16.000 |
| Lectura del brief | `creative/brief_ai.py` | `medium` | 16.000 |
| Tipografía | `creative/font_ai.py` | `medium` | 2.000 |
| «Proponerme las partes» | `creative/parts_ai.py` | `medium` | 4.000 |
| «Mejorar mi texto» | `creative/context_ai.py` | `low` | 6.144 |
| Capa de texto de imagen y carrusel | `creative/image_pipeline/layer.py` | `low` | 4.000 |
| Textos con el estilo de la marca (apagado; no pasó su examen final) | `creative/image_pipeline/style_layer.py` | `low` | 4.000 |
| «Sugerir con IA» del menú de WhatsApp | `whatsapp/menus/suggest_ai.py` | `low` | 3.072 |
| Cargar el menú desde foto o página | `whatsapp/menus/import_ai.py` | `low` | 8.000 |
| Borrador de tickets del bot de Lark | `larkbot/draft.py` | `low` | 4.000 |

## Comportamiento que cambia el código

Según la documentación de Anthropic (leída el 2026-12-21):

- El razonamiento no se puede apagar. No admite `temperature`, `top_p`, `top_k` ni herramienta
  forzada.
- Puede responder HTTP 200 con `stop_reason: "schema_enforcement_failed"`: la salida no cumple el
  esquema y ninguna herramienta de esa respuesta se ejecuta. `claude_tools` la trata como error,
  igual que un rechazo o un corte.
- Recomienda dejar en `max_tokens` cerca del doble de la salida esperada con esquemas estrictos,
  porque salida que la respuesta no devuelve también puede contar. Los topes de arriba no se han
  revisado con este modelo.

## Pendiente

- Medir los usos que faltan. En la capa de texto, con más fotos y etiquetas humanas de texto inventado.
- Repetir la elección de etiquetas con más marcas y leer a mano las partes del caso `viajes`.
- Vigilar en producción respuestas cortadas (`max_tokens`) y `schema_enforcement_failed`, sobre
  todo en los topes bajos (tipografía 2.000, sugerencia del menú 3.072).
