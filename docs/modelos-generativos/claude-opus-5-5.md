# Claude Opus 5.5: el copy del generador (piezas, clips y videos por partes)

> Desde el 2026-12-21 el copy corre en [Claude Opus 5.6](claude-opus-5-6.md). Las propuestas de
> estilo de la marca siguen en Opus 5.5. Lo de abajo describe lo que se midió con Opus 5.5.

| Campo | Valor |
|---|---|
| Proveedor | Anthropic (Messages API), clave `QUALIFY_ANTHROPIC_API_KEY` |
| Modelo | `claude-opus-5-5`, esfuerzo `medium`, razonamiento adaptativo, salida con esquema JSON (`CopyPayload`), `max_tokens` 16.000. Lo fijan `DEFAULT_MODEL_ID` y `DEFAULT_EFFORT` en `packages/creative/src/qualify_creative/adapters/anthropic_copy.py` |
| Respaldo | Si el modelo rechaza la petición, la beta `server-side-fallback-2026-07-01` (`fallbacks: "default"`) la repite en `claude-opus-5` o `claude-opus-4-8`; se cobra el modelo que respondió (`_served_model`) |
| Precio | US$4 de entrada / US$20 de salida por millón; escritura de caché (5 min) US$5, lectura US$0,20. Tablas versionadas `v8` (la que usa `composition.PRICING_VERSION`) y `v9`, con las mismas cifras. Coincide con `claude_tools.PRICES` y con la página de precios leída el 2026-11-13. El respaldo `claude-opus-4-8` cuesta US$5 / US$25 |
| Uso en Qualify | `AnthropicCopyAdapter()` en `qualify_api.creative.composition` (proveedor `anthropic`): gancho, texto, CTA, etiquetas y, en los videos, el guion o las tomas de cada pieza. Prompt `brand.render.render_prompt`: un prefijo estable en caché (kit, voz, ventajas del negocio) y un sufijo con el encargo (nivel de consciencia incluido) |
| Datos | El kit de marca, la voz, las ventajas que escribió el dueño y el brief de la pieza. Cada pieza la aprueba el dueño antes de publicarla |

## Uso en las propuestas de estilo de la marca (m-25042555, 2026-12-22): dev 1 no pasó, 0 de 8

- **Última medición:** test no visto con `estilo-marca-v7`, **pasa**: 16 de 16 válidas, 13 publicables, US$0,2533 y ~106 s por ronda. Las frases quedaron sin medir: la revisión quitó las 67 ([ESTILOMARCA-003](pruebas.md#estilomarca-003)). Antes, dev 2: 8 de 8 ([ESTILOMARCA-002](pruebas.md#estilomarca-002)).
- **Qué hace:** propone cuatro estilos por ronda en una sola llamada. Prompt `estilo-marca-v7`
  (`qualify_creative/brand_system/proposals.py`), esfuerzo `high`, sin caché ni herramientas,
  `max_tokens` hasta 20.000, límite de 240 s y sin reintentos del SDK.
- **Datos que recibe:** nombre, rubro, país, colores, logo y hasta tres fotos del catálogo con su
  nombre y descripción. No recibe precios ni teléfonos; desde `estilo-marca-v2`, sí cuántos caracteres
  tiene el precio más largo y cuántos admite cada receta, para que no elija una que no lo dibuja entero
  (con `v1`, desde 10.000.000 todo diseño con `side` se descartaba ya pagado). `v1` nunca se corrió.
- **`v3` (2026-12-22, por la revisión de UX):** ya no pide «una invitación o una sensación» en etiquetas y cinta, que
  llevaba a frases de relleno repetidas en cada pieza. Pide tratar de tú, no apurar, y nombres sencillos. `v2` nunca se
  corrió.
- **`v4` (2026-12-22, por dev 1; sin medir):** dice que una etiqueta `plain`, `outline` u `underline` se pinta con
  `fill`, y que el titular `outline_second` pide 4,5:1 en su segunda línea; reparte las recetas para que cada propuesta
  tenga otra composición; prefiere no poner etiqueta a poner una que serviría a cualquier negocio; no ofrece Anton. Una
  frase que falla se quita, y un nombre que falla se cambia por uno neutro: ninguno descarta la propuesta. Releídas gratis con el código nuevo, 5 de las 8 respuestas
  de dev 1 llegan al dibujo; las otras caen por Anton (1) y por contraste (2), lo que `v4` ahora explica.
- **`v5` (2026-12-22, por la biblioteca v3; sin medir):** la tercera pieza es la historia de un producto, con precio, que
  sale con la composición de `product_hero`; dice el espacio que tiene ahí la foto, que se ve entera; y pide que la
  etiqueta diga algo cierto solo del producto de su pieza. `v4` nunca se corrió.
- **`v6` (2026-12-22, por los cambios de la biblioteca v3; sin medir):** dice en qué composiciones no va etiqueta, para no
  pedir ni pagar la revisión de una que nadie dibuja; avisa que la receta `story` también se dibuja, y da el espacio de la
  foto en ella y en un producto sin precio ni descripción. `v5` nunca se corrió.
- **Costo de una ronda de cuatro, con el razonamiento incluido:** lo normal, US$0,25–0,26 (Opus, ~6.800 tokens de entrada y
  ~11.300 de salida, más ~US$0,0015 de cuatro revisiones con Haiku 5.5). Lo máximo que se aparta
  son US$0,50 exactos, el tope: hasta US$0,46 de Opus y US$0,01 por cada una de las cuatro revisiones. Una ronda que
  aparta justo el tope sí empieza.
- **Costo [H]:** ~US$0,24 por ronda, por lo medido en SISVIS-003 con una petición casi igual
  (US$0,225–0,260). Guardia dura US$0,50 (tabla `v12`), que incluye US$0,04 apartados para revisar los
  textos con Haiku 5.5. Costo nuestro.
- **Medido en dev (2026-12-22, dos negocios reales, `v3`):** US$0,255 por ronda con la revisión de textos y 109–113 s
  por llamada; **0 de 8 candidatas válidas**: 6 las descartó la revisión de los textos y 2 el contraste. Las ocho se dibujan
  bien si se saltan esos controles. Detalle en `packages/api/evals/estilo_propuestas/README.md`. Test no se ha abierto.

## Uso COPY-EVAL (2026-10-13 y 2026-11-04): por qué Opus 5.5 @ medium

Detalle en `packages/api/evals/copy_ai/README.md` (`just eval-copy`, 27 briefs de tres marcas ficticias).

- 2026-10-13: puertas 1,000 frente a 0,979 de Opus 5.5 @ low y 0,958 de Sonnet 5.5 @ medium. US$0,0632 por pieza.
- Con los largos asegurados por código, Sonnet 5.5 queda como candidato más barato.
- 2026-11-04 (VE-06): sin regresión, puertas 1,000. US$0,047–0,049 por pieza.

## Uso SISVIS-003: propuestas de estilo con fotos de las redes (m-25195545), 2026-12-22

- Esfuerzo `high`, prompt `estilo-marca-redes-v1`, esquema `v1`, cuatro propuestas por llamada,
  `max_tokens` 20.000, con logo y tres fotos.
- **12 de 12 válidas** a la primera y ninguna descartada en el render. **US$0,225–0,260 y 94–106 s por
  ronda.**
- Solo **2 de 12 publicables** tal cual (un juez): fallan sobre todo la foto, el logo cuadrado y
  algunas recetas de la biblioteca.
- Cuidado: usó un lema que no iba en el texto enviado y que se lee en una foto, y afirmó de qué está
  hecho un producto sin que el negocio lo dijera.
- Detalle en [SISVIS-003](pruebas.md#sisvis-003).

## Uso NIVELES-001…006: niveles de consciencia y ventajas del negocio (m-25026482, m-25026509, m-25027151), 2026-11-13/14

El copy de estas pasadas lo escribió siempre este modelo, con los ajustes de producción: 1 variante por caso, juez Haiku 5.5. Detalle en la bitácora.

- **[NIVELES-001](pruebas.md#niveles-001)** (piezas, 7 ángulos × 3 corridas, n 21 por brazo):
  - puertas 21/21 en los dos brazos;
  - el precio en unaware pasa de 6/6 a 0/6, pero unaware cumple 0/6 porque se cuelan ventajas de fricción;
  - US$0,0135 → US$0,0152 por pieza.
- **[NIVELES-002](pruebas.md#niveles-002):** unaware de comida pasa de 0/3 a 4/5; ofertas inventadas de 5/21 a 0/17. El unaware de inmobiliaria quedó sin medir (un `APITimeoutError`).
- **[NIVELES-003](pruebas.md#niveles-003)** (n 35):
  - unaware 6/6, sin horarios;
  - solution_aware 9/9, product_aware 9/9;
  - most_aware 3/8 por largo;
  - ofertas 3/35, por «separación» en inmobiliaria.
- **[NIVELES-004](pruebas.md#niveles-004)** (copy de clip con «¿A quién le habla este video?», n 48):
  - el precio en unaware queda en 0/6 aunque el brief lo traía, y 0/6 en los casos con el precio en la frase del dueño;
  - most_aware 0/12, product_aware 12/12;
  - tomas filmables 144/144, puertas 48/48;
  - US$0,024 por clip.
- **[NIVELES-005](pruebas.md#niveles-005)** (medidas de most_aware):
  - clip most_aware 3/11 con la medida cumplida 12/12;
  - pieza most_aware 5/8;
  - clip solution_aware 7/7, product_aware 13/15, unaware 6/9;
  - ninguna copia rechazada por corta.
- **[NIVELES-006](pruebas.md#niveles-006)** (texto de most_aware: producto, precio y cómo comprar, con cuándo y dónde):
  - **clips 20/21 y piezas 20/20**, cumple la barra de 0,80;
  - casos con «Debe mencionar» y la forma de pedir como ventaja: 11/12;
  - puertas 41/41, ninguna rechazada por corta.
- **Gasto en Claude de las seis pasadas:** US$8,85 (1,83 + 1,03 + 1,60 + 1,65 + 1,33 + 1,41), con copy, ángulos, partes y juez juntos; el desglose está en cada entrada.
