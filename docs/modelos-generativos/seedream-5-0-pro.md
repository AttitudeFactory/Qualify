# Seedream 5.0 pro — transferir colores y aplicar textura (m-24849234) · BORRADOR

## Prueba DISENOLIBRE-001 — 2026-12-26

Seedream 5.0 pro, dentro del módulo de imagen de hoy, contra un diseño en HTML de Claude; el HTML ganó el voto a ciegas, 10 de 10:
[pruebas.md](pruebas.md#disenolibre-001).

## Prueba RECORTE-005 — 2026-12-22 (m-25042551)

Regla de recorte `recorte-key-3`, con el código del producto, en 12 fotos nuevas de 3 negocios
(`dola-seedream-5-0-pro-260628`, 1K, `recorte-foto-v2`): **no confirmada**. Producto cambiado 0 de 12
(límite 1); fondo o borde mal a tamaño de teléfono 5 de 12 (límite 1); comido 1 de 12 (límite 0). Los 6
malos salieron sin aviso. Falla típica: el verde se ve, pálido, a través de los vasos transparentes.
15 llamadas, US$0,675 (US$0,056 por foto), 28 a 47 s cada una. Detalle:
[RECORTE-005](pruebas.md#recorte-005).

## Prueba RECORTE-004 — 2026-12-22 (m-25192168)

Recorte del producto con 10 fotos no usadas antes: Seedream lo redibuja sobre un color plano y el
recorte por color lo saca. 1K, una foto de referencia, prompt `recorte-foto-v2`, recorte
`recorte-key-1+sombra`. Detalle en [pruebas.md](pruebas.md#recorte-004).

| Medida | Valor |
|---|---|
| Producto cambiado por Seedream | **0 de 10** |
| Falla de fondo o borde (resultado final) | **8 de 10** (5 notorias, 3 leves); la vara era ≤ 1 |
| Producto comido por el recorte | 2 de 10, en el segundo intento |
| Llamadas y gasto | 18 llamadas, **US$0,81** de un tope de US$1, ninguna fallida, 20–33 s |

- **Veredicto:** la regla **no** queda confirmada tal como está. La clave (verde, magenta si el
  producto es verde, nunca azul) sigue porque no hay datos para cambiarla: el magenta por regla se vio
  en solo 3 fotos (pasaron 2) y en la tercera el verde salió mejor. Hay que cambiar el borde del recorte de sombras, el
  aviso y el segundo intento.
- **Lo que aprendimos del modelo:**
  - Conserva bien envases, etiquetas y teléfonos impresos.
  - Aunque el prompt pide «sin sombra», a veces la pinta igual, en un tono de la clave.
  - En la única foto de vidrio transparente (n = 1) pintó la clave **a través** del vidrio, con verde
    y con magenta. No se probó otro color ni otro vidrio.
  - No siempre pinta el fondo completo: en 1 de 18 dejó el producto pegado a los bordes de la foto.
  - En la única escena (n = 1) conservó los objetos de atrás, con las dos claves.

## Prueba AVFOTO-001 — personaje desde la foto de una persona real — 2026-11-26 (m-25129385)

Seedream 5.0 pro aceptó las 3 fotos de personas reales (con permiso escrito) y dibujó los 6
personajes pedidos (imagen a imagen, la foto como única referencia, 1080×1920, prompt
`personaje-desde-foto-v1`): US$0,045 cada uno, 26 a 38 s, ningún rechazo del filtro. Pero
Seedance 2.5 rechazó esos dibujos como persona real, así que el camino no sirve para el Clip.
Detalle y conclusión en [`seedance-2-5.md`](seedance-2-5.md) («Prueba AVFOTO-001») y
[`pruebas.md`](pruebas.md#avfoto-001).

## Verificación acotada — 2026-11-10

Una generación directa de imagen sintética a 1K con la llave local
`QUALIFY_BYTEPLUS_ARK_API_KEY` terminó correctamente. La API devolvió el identificador
`dola-seedream-5-0-pro-260628`. Esto demuestra acceso local a la generación con Pro;
no verifica el acceso en producción ni la calidad para casos de clientes. No se hizo una
comparación de calidad con Lite ni se desplegó el cambio.
El prompt exacto fue `A plain blue ceramic mug on a white background, no text, no logo`.
No se capturaron la duración ni el cargo real de esa llamada; la tarifa publicada para
una salida 1K sin referencias adicionales es US$0,045.

Para m-24993446 se preparó la tabla inmutable `v8` y Pro pasa a ser el modelo
predeterminado cuando `QUALIFY_SEEDREAM_MODEL` está vacío. La variable permite
sobrescribirlo. La evaluación PLANTILLAS-002 y sus métricas siguen pendientes.

El precio oficial consultado el 2026-11-10 mantiene US$0,045 y US$0,09 por imagen y
US$0,003 desde la segunda referencia. Las páginas oficiales consultadas discrepan
en el corte entre tramos: una indica 2,36 MP y otra 2,61 MP. La cotización de `v8`
usa 2,36 MP para evitar una reserva insuficiente.
Fuentes: [página inglesa indexada](https://docs.byteplus.com/docs/ModelArk/1099320)
y [página japonesa actualizada](https://docs.byteplus.com/ja/docs/modelark/model-pricing).

| Campo | Valor |
|---|---|
| Proveedor | BytePlus ModelArk (`SeedreamImageAdapter`), llave `QUALIFY_BYTEPLUS_ARK_API_KEY`, endpoint `https://ark.ap-southeast.bytepluses.com/api/v3/images/generations` |
| Modelo | `dola-seedream-5-0-pro-260628` · devuelto por la API en generación sintética local del 2026-11-10 |
| Precio (tabla `v6`, docs.byteplus.com/en/docs/modelark/model-pricing, «Last updated: October 23, 2026», verificado el 2026-10-23) | Imagen hasta 2.61 MP (1K y 1.5K): US$0,045 (`per_image_1k`) · más de 2.61 MP (2K): US$0,09 (`per_image_2k`) · imágenes de entrada: la primera gratis, desde la segunda US$0,003 cada una (`per_extra_reference_image`) · descomposición en capas: US$0,0225 / US$0,045 por capa según su tramo (`per_layer_1k` / `per_layer_2k`). Solo se cobran las imágenes generadas con éxito |
| Uso en Qualify | Experimento `packages/api/evals/plantillas_ai/` pendiente. Producción aún no verificada; el código preparado para m-24993446 usa `v8` y Pro por defecto cuando `QUALIFY_SEEDREAM_MODEL` está vacío. |
| Datos | **No cede los datos a BytePlus** (corregido el 2026-11-12, m-25017372): el fundador revisó la consola de ModelArk › Data Collaboration el 2026-11-12 y confirmó que ni Seedream 5.0 pro ni 5.0 lite están autorizados para compartir datos. Esta ficha decía antes «Modelo preautorizado: cede los datos a BytePlus»; esa fila venía copiada de la de 5.0 lite y no la respaldaba ninguna revisión de la consola. Con esa confirmación, las fotos del catálogo de un cliente pueden ir a Pro por el identificador del modelo (`dola-seedream-5-0-pro-260628`). Si alguien autoriza Pro en la campaña de datos, esta fila y el envío de fotos de clientes cambian ese mismo día. Cláusula de BytePlus (docs.byteplus.com/en/docs/ModelArk/BytePlus_ModelArk_Data_Processing, actualizada el 2026-09-10): sin autorización previa del cliente no usa sus datos para entrenar sus modelos; procesa en Malasia, Indonesia y/o UE/EEE, y guarda 180 días en Malasia lo que dispara el filtro de contenido |

## Prueba FOTO-BASE-002 — 2026-11-13 (m-25017279)

Esta es la que mide lo que se publica: el compilador 5 de `main` (redacción general del PR #662)
frente al **6** (el 5 sin «Datos clave» ni el nombre de la letra). **FOTO-BASE-001, más abajo,
midió la redacción vieja.** Son 10 pares (F1, F3, F4, F7, G2 ×2 y G3) con fotos de Bianki.
Detalle completo en [pruebas.md](pruebas.md#foto-base-002).

| Medida | Compilador 5 | Compilador 6 |
|---|---|---|
| Texto inventado | 2/10 (titular «SALKHPAAD», letrero de McDonald's) | 1/10 (letras desenfocadas en un toldo) |
| Botón, insignia o elemento gráfico | 1/10 (logo inventado) | 0/10 |
| Arriba y abajo tranquilos | 9/10 | 10/10 |
| Calidad media | 3,80 | 3,90 |
| Logo alterado | 1/10 | 2/10 |

- **Gasto:** US$0,912 de un tope de US$1.
- **Veredicto:** publicar el 6.
- **Abierto:** el isotipo sale a veces recoloreado o deformado, con los dos compiladores.

## Prueba FOTO-BASE-001 — 2026-11-13 (m-25017279) · redacción vieja

Foto base (compilador de prompts 5: sin «Datos clave» ni nombres de letras) frente al
compilador 4. Son 28 pares con fotos del catálogo de Bianki, a 1080×1920 y 1280×1600, por el
identificador del modelo. Detalle completo en [pruebas.md](pruebas.md#foto-base-001).

| Medida | Compilador 4 | Compilador 5 |
|---|---|---|
| Texto inventado | 5/28 (imagen 1/16, galería 4/12) | 1/28 (imagen 0/16, galería 1/12) |
| Nombre de la letra dibujado | 1 claro («UNBOUND») + 1 fragmento | 0 |
| Botón, píldora o cinta | 0/28 | 0/28 |
| Letras reales de las botellas | 4/4 | 4/4 |
| Arriba y abajo tranquilos | 25/28 | 23/28 |
| Calidad media (1–5) | 3,89 | 3,86 |

- **En pares:** 5 a favor del 5 y 1 en contra (p ≈ 0,22, no significativo).
- **La regresión:** un letrero de McDonald's en la escena «entrada del local». Ya había salido
  con el compilador 4 en ESCENA-SIN-LETRAS-001.
- **El 2x1:** no se ve con ninguno de los dos compiladores (un solo shawarma en F7, 4 de 4).
- **Gasto:** US$2,637 de un tope de US$3. Son 56 imágenes y 1 corte de conexión anotado al peor
  caso. Mediana de 35 s por imagen.
- **Veredicto:** publicar el compilador 5. Abierto: prohibir en la regla de texto los logos y
  letreros de otras marcas.

## Prueba ESCENA-SIN-LETRAS-001 — 2026-11-13 (m-25017275)

Escena cruda de la imagen publicitaria y de la diapositiva de galería con el compilador de
prompts 3 frente al 4 (`PROMPT_COMPILER_VERSION`, sin texto nuevo ni botones). Son 24 pares con
fotos del catálogo de Bianki y su isotipo, a 1080×1920 y 1280×1600, por el identificador del
modelo. Detalle completo en [pruebas.md](pruebas.md#escena-sin-letras-001).

| Medida | Compilador 3 | Compilador 4 |
|---|---|---|
| Texto inventado | 15/24 | 4/24 (imagen publicitaria 1/16; galería 3/8) |
| Botón, píldora o cinta dibujados | 7/24 | 0/24 |
| Letras reales de las botellas conservadas | 4/4 | 4/4 |
| Zonas de arriba y abajo tranquilas | 12/24 | 21/24 |
| Calidad media (1–5) | 3,79 | 3,88 |

- **Gasto:** US$2,322 de un tope de US$3. Son 48 imágenes y 2 cortes de conexión anotados al
  peor caso. Mediana de 40 s por imagen. Revisión devuelta: `dola-seedream-5-0-pro-260628`.
- **Lo que aprendimos del modelo:** Seedream dibuja lo que el prompt nombra.
  - «A headline and a button are laid over» produce titulares y píldoras con letras sin sentido.
  - El nombre de una letra («Unbounded») se dibuja como titular cuando la parte de arriba queda
    vacía.
  - «Brand colours as props» produce recortes de colores tirados en la mesa.
  - Las letras reales de un envase de referencia (7UP, Colombiana, Pepsi) se conservan bien.
  - Un letrero de fondo puede salir con la marca de un tercero (McDonald's, 1 de 24).
- **Veredicto:** publicar el compilador 4. Seguimiento: quitar el nombre de la letra de los
  prompts de Seedream.

## Prueba STICKERS-KAWAII-001 — 2026-11-12 (m-25017372)

Personaje tierno de un producto del catálogo para un sticker de WhatsApp. Imagen a imagen con
una sola foto de Bianki como referencia, a 1K, por el identificador del modelo. Detalle completo en
[pruebas.md](pruebas.md#stickers-kawaii-001).

| Medida | Valor |
|---|---|
| Llamadas pagadas | 7 (6 generaciones + 1 `layer_decomposition`), ningún reintento, cada POST bajo `LedgerTransport` con la tabla `v8` |
| Gasto real | US$0,315 (6 × US$0,045 + capas: 2 imágenes facturadas × US$0,0225). Tope autorizado: US$0,50 |
| Latencia por imagen | 26,7–42,4 s (mediana 28,7 s); capas 28,9 s |
| Revisión del modelo | `dola-seedream-5-0-pro-260628` |
| Fondo plano pedido `#FF00FF` | Sale magenta rosado uniforme, RGB (239–248, 24–37, 157–195), nunca el valor exacto: el recorte debe medir el color del borde, no suponerlo |
| Producto reconocible | 6 de 6 (shawarma de carne, de pollo, papas, salchipapa) |
| Texto en la imagen | 0 de 6 (el prompt lo prohíbe; el mensaje lo pone Remotion) |
| `layer_decomposition` | Devuelve un PNG con transparencia del personaje (690×729) más la base. La capa **se vuelve a dibujar**: no coincide píxel a píxel con la entrada (su caja es 622×660) y cambia detalles menores. Facturó 2 imágenes (US$0,045) con un prompt que pide una sola capa; sin prompt pueden ser hasta 17 (US$0,3825 en el peor caso) |

## Capacidades verificadas (API, docs.byteplus.com/en/docs/modelark/image-generation-api, «Last updated: October 17, 2026»)

- **Tamaños:** `1K`, `1.5K` o `2K` (por defecto `2K`), o `AnchoxAlto` entre 921 600 y 4 624 220
  píxeles, proporción entre 1/16 y 16. 1.5K cuesta lo mismo que 1K.
- **Imágenes de referencia:** hasta 10. Formatos jpeg, png, webp, bmp, tiff, gif, heic o heif,
  hasta 30 MB cada una, como `data:image/<formato>;base64,…` o URL.
- **Transparencia:** acepta PNG con canal alfa. `background: "transparent"` (salida PNG) solo en
  imagen a imagen con exactamente una entrada con alfa; con `output_format: jpeg` o una entrada
  sin alfa la solicitud da error. **El adaptador de Qualify todavía no envía `background`.**
- **Control por región:** sin parámetro de máscara; etiquetas normalizadas `<point>x y</point>` y
  `<bbox>x1 y1 x2 y2</bbox>` (0–999) dentro del prompt, para marcar qué cambiar y qué conservar.
- **`layer_decomposition`:** con exactamente una imagen de entrada devuelve una imagen base y
  hasta 16 capas PNG con alfa; si falla una capa, falla la solicitud entera. **El adaptador
  todavía no la envía**; el cotizador sí la cubre.
- **Texto:** genera texto en español, entre otros idiomas; la guía del proveedor pide el texto
  entre comillas dobles.

## Intento PLANTILLAS-000 — 2026-10-23

- Sonda de 1 ítem de textura a 1K con tope de US$0,05: **`HTTP 404 ModelNotOpen`**, la cuenta no
  tiene activado el modelo (id de solicitud `021792797677254718115c1869987166c12ff7f50db9b4e196ec6`,
  en `packages/api/evals/plantillas_ai/results/20261023-192110-896122.json`). Gasto US$0; la
  reserva de US$0,048 se liberó. Por eso la prueba exploratoria se hizo con 5.0 lite (ver
  [seedream-5-0-lite.md](seedream-5-0-lite.md)).

## Prueba planificada PLANTILLAS-002

- **Prompts:** `plantillas-ai-v1` (los mismos de la prueba con 5.0 lite, para comparar) y
  `plantillas-ai-v2` (color que nombra los colores en `#RRGGBB` y prohíbe copiar la composición
  de la referencia; textura `plano` o `volumen`). Texto exacto de los dos en el README del
  experimento, sección «Prompts versionados».
- **Matriz:** `cases.json`, 110 ítems (68 pagados, US$3,264 a 1K): color 2 objetos sintéticos con
  su paleta + 8 fotos propias × 3 paletas; textura 2 marcas piloto con su textura + 8 marcas
  ficticias × 5 texturas; los mismos pares en acabado plano (gratis). Muestra intermedia:
  `cases-muestra.json`, 19 llamadas pagadas (US$0,912 a 1K).
- **Pasos y costos:** sonda US$0,048 → piloto US$0,192 → muestra US$0,912 → matriz completa
  US$3,264 (todo a 1K; a 2K: US$0,093 / 0,372 / 1,767 / 6,324). Procedimiento y autorizaciones
  en el README, sección «Procedimiento de comparación Lite vs Pro».
- **Lector de legibilidad:** `claude-sonnet-5` con su propio tope (máximo 50 lecturas y US$0,50).

### Resultados

| Medida | Valor |
|---|---|
| Revisión del modelo | PENDIENTE: requiere activación de Pro y autorización de gasto |
| PNG con transparencia aceptado | PENDIENTE: requiere activación de Pro y autorización de gasto |
| Gasto real y llamadas | PENDIENTE: requiere activación de Pro y autorización de gasto |
| Latencia por llamada (`latencia_s`) | PENDIENTE: requiere activación de Pro y autorización de gasto |
| Color: ΔE de paleta y PSNR del fondo | PENDIENTE: requiere activación de Pro y autorización de gasto |
| Color: ¿copia la composición de la referencia? | PENDIENTE: requiere activación de Pro y autorización de gasto |
| Textura: legibilidad (Claude) y forma de las letras | PENDIENTE: requiere activación de Pro y autorización de gasto |
| Textura con volumen | PENDIENTE: requiere activación de Pro y autorización de gasto |
| Comparación con 5.0 lite (`compare_runs.py`) | PENDIENTE: requiere activación de Pro y autorización de gasto |

### Requisitos antes de correrla

- Confirmar acceso y configuración del modelo en el entorno donde se ejecute la prueba. La generación local sintética del 2026-11-10 funcionó.
- Autorización de gasto del fundador para cada paso.
- Las 8 fotos de productos propios (3 bastan para la muestra).
- `--check-readiness` sin pendientes para la matriz elegida.
