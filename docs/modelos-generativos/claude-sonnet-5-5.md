# Claude Sonnet 5.5: «Sugerir con IA» del menú de WhatsApp

> Desde el 2026-12-21 estos usos corren en [Claude Sonnet 5.6](claude-sonnet-5-6.md). Lo de abajo
> describe lo que se midió con Sonnet 5.5.

| Campo | Valor |
|---|---|
| Proveedor | Anthropic (Messages API), clave `QUALIFY_ANTHROPIC_API_KEY` |
| Modelo | `claude-sonnet-5-5`, esfuerzo `low`, una herramienta estricta (`propose_text`), `max_tokens` 3.072 |
| Precio | US$2 de entrada / US$10 de salida por millón; escritura de caché (5 min) US$2,50, lectura US$0,10 (`claude_tools.PRICES` y `CACHE_READ_PRICES`) |
| Uso en Qualify | `qualify_api.whatsapp.menus.suggest_ai` (m-24936838): propone el saludo o una «respuesta de siempre» con la voz de la marca y solo con los datos que escribió el dueño. Versión de prompt `wa-suggest-1` (`PROMPT_VERSION`, va en el log de cada llamada). También lo usa «Mejorar mi texto» del generador (`creative/context_ai.py`, tres versiones desde `context-v4-three-versions`, escena sin texto desde `context-v5-scene-no-text`; ver «Uso MEJORAR-TEXTO-001» y «-002» abajo) |
| Datos | Lo que el dueño escribió en la pantalla (datos del negocio, otras respuestas, el texto del campo) y la identidad de marca. Nada se guarda: la propuesta reemplaza el campo y el dueño la revisa |

## Prueba RECORTE-005, contorno de producto — 2026-12-22 (m-25042551)

`claude-sonnet-5-5`, esfuerzo `low`, `recorte-contorno-v2`, 12 fotos: **falló en las 12**. Deja fondo a
la vista en todas y corta producto en 11. US$0,0099 y 5 a 14 s por foto; US$0,119384 en total. No
sirvió en estas 12 fotos como alternativa al recorte por color. Detalle: [RECORTE-005](pruebas.md#recorte-005).

**Retirado el 2026-12-22** por decisión del fundador (m-25388106): el producto ya no pide contornos.

## Uso WA-SUG-001: costo por sugerencia (m-24936838), 2026-11-04

**Costos medidos solo offline** (el uso real del 2026-11-05 está al final de esta sección, sin
tokens registrados). Lo medido es offline, con el cliente falso de
`packages/api/tests/test_whatsapp_menu_suggest_ai.py` y el medidor en dólares de `claude_tools`.

- **Tope duro por sugerencia: US$0,17** (`SUGGEST_BUDGET_USD`, un `DollarMeter` por toque). Cubre
  el primer turno y el único reintento en su peor caso con la entrada más grande que permiten los
  límites del módulo (20 datos de 160 caracteres, 12 respuestas de 300, campo de 1.024): peor turno
  US$0,0836, pinado por `test_the_budget_pays_two_worst_turns_of_the_largest_input`.
- **Peor caso de una sugerencia normal** (respuesta «Horario» con dos datos, una respuesta vecina y
  una identidad de marca corta): 3.956 bytes de pedido, techo de 4.956 tokens → **US$0,043 por turno**
  con toda la salida gastada.
- **Costo esperado:** con unos 1.200–1.500 tokens de entrada y 300–600 de salida (el texto pide a lo
  sumo 400 caracteres), **US$0,005–0,016 por sugerencia**; el doble si hay reintento (versión repetida,
  palabra prohibida o hechos añadidos).

Qué se probó (offline): saludo y respuesta, huecos que se conservan o se reponen y salen en
`missing`, huecos que solo se completan con un dato real, hechos añadidos (un reintento y después
aviso), palabra o afirmación prohibida (un reintento y después `SuggestUnavailable`), sin identidad
de marca (`neutral_voice`, sin emojis), «Otra versión» repetida, recorte por largo, rechazo, sin
herramienta, sin clave y presupuesto agotado (no se envía nada).

**Probado por el fundador el 2026-11-05 en producción, con Bianki; sin medición de llamadas, tokens,
costo ni respeto de los huecos** ([`pruebas.md` WA-VIVO-001](pruebas.md#wa-vivo-001)). La propuesta
no se guarda y el registro de consumo está vacío en toda la base (`consumption_ledger`, 0 filas: no
hay `consumption_scope` abierto en ningún camino); los logs con `usd=` se perdieron al recrear los
contenedores. Ningún cambio del menú publicado se puede atribuir con certeza a `wa-suggest-1`. Los
costos de arriba siguen siendo estimaciones offline. Falta repetir la muestra con el registro activo.

## Uso WA-IMP-001: «Cargar mi menú desde una foto o desde mi página» (m-24936840), 2026-11-04

| Campo | Valor |
|---|---|
| Módulo | `qualify_api.whatsapp.menus.import_ai` (`propose_menu_facts`) |
| Modelo | `claude-sonnet-5-5`, esfuerzo `low`, herramienta estricta `proponer_datos_menu`, `max_tokens` 8.000 |
| Prompt | `wa-import-3` (`PROMPT_VERSION`, va en `ImportProposal` y en el log). `wa-import-2` → `wa-import-3` (m-24955838, 2026-11-06): cada producto trae `category` (el título de sección del documento con `category_heading` verdadero, o un grupo corto por tipo, en plural, máx. 24 caracteres; vacío si duda) y el código la limpia (`tidy_categories`: mayúscula inicial, una sola grafía por categoría, fuera frases y nombres largos, y una categoría de un solo producto solo si es título del documento). Sin llamada real nueva: medido offline; falta medirlo con un menú real. `wa-import-1` → `wa-import-2` (m-24945867, 2026-11-04): cada dato trae `kind` (`value` = lo más corto que llena el hueco de la plantilla, «Llevamos tu pedido a [zona]»; `sentence` = una explicación literal, «se confirma por WhatsApp», que reemplaza todo el texto de la respuesta), y el código lo corrige solo (`fact_kind`: más de 40 caracteres —60 en horario, 120 en dirección—, punto final, verbo conjugado, o un tiempo de entrega que no es número ni rango → `sentence`). Sin llamada real nueva: medido offline |
| Entrada | Una foto (JPG, PNG, WEBP) o un PDF de hasta 10 MB, o el texto de una página web pública (máximo 12.000 caracteres) |
| Salida | Datos (`hours`, `address`, `delivery_zone`, `delivery_cost`, `delivery_time`, `payment_methods`, `reservations`) y productos con precio, cada uno con su cita literal. Nada se guarda: el dueño acepta dato por dato |

**Costos medidos solo offline** (el uso real del 2026-11-04 está al final de esta sección, sin
tokens registrados). Lo medido es offline (`packages/api/tests/test_whatsapp_menu_import_ai.py`,
cliente falso y el medidor en dólares de `claude_tools`).

- **Tope duro por importación: US$0,30** (`IMPORT_BUDGET_USD`, un `DollarMeter` por importación),
  pinado por `test_the_budget_pays_two_worst_turns_of_the_largest_input`. Cubre el primer turno y
  el único reintento (rechazo, truncado o sin herramienta) en su peor caso:
  - foto o PDF: se mide antes con `messages.count_tokens` (gratis; los bytes en base64 no sirven
    de cota). Por encima de 24.000 tokens se rechaza sin llamada pagada («Sube solo las páginas de
    tu menú»). Techo reservado 27.400 tokens (conteo +10 % y margen) → peor turno **US$0,1485**,
    peor importación **US$0,297**;
  - página web: texto tope 12.000 caracteres y 16.000 bytes ya escapados → techo 20.012 tokens →
    peor turno **US$0,130**, peor importación **US$0,26**.
- **Costo esperado** (un solo turno, sin reintento): una foto de menú ronda 1.500–3.000 tokens de
  imagen más ~2.000 de instrucciones; con 1.000–2.500 de salida, **US$0,02–0,045 por importación**.
  Una página típica (4.000–6.000 tokens) cae en el mismo rango.

Qué se comprueba en código, después del modelo:

- Toda propuesta trae su cita (`evidence`). En una **página web** la cita tiene que estar en el
  texto (`brief_ai.quote_in_text`, y coincidencia de palabras completas para citas cortas como
  «Nequi»); si no, se descarta y se cuenta en `warnings`.
- **Límite conocido:** en una **foto o un PDF** no hay capa de texto contra la cual comprobar (el
  mismo límite de `brief_ai`, `verified=None`): la cita es la lectura del propio modelo. Se aplica lo
  que sí se puede comprobar (cada número del valor está en la cita; el nombre y el precio del
  producto están en su cita) y la propuesta lleva el aviso «Revisa cada dato con tu foto antes de
  usarlo».
- Precios: `price_text` literal → `Decimal` conservador (un rango o dos números no dan monto); la
  moneda solo con una marca explícita (COP, Bs., US$, U$S, $U…). Un «$» solo es ambiguo entre
  Colombia, Venezuela y Uruguay: moneda vacía, nunca adivinada.

Fuera de alcance: enlaces de Instagram, Facebook y TikTok (`SourceUnsupported` con motivo en
español). Leerlos exige el lector de ScrapeCreators de `creative/brand_prefill.py`, que necesita la
caché de perfiles del tenant (base de datos) y créditos fuera de este medidor.

**Uso real del 2026-11-04, con `wa-import-1`, en producción con Bianki** ([`pruebas.md`
WA-VIVO-001](pruebas.md#wa-vivo-001)): una importación (según el commit de la corrección, desde la
página web) llenó **7 de los 9 huecos** del menú inicial en 4 respuestas y creó **22 productos** con
precio en el mismo minuto. Es la importación que mostró el error de frases como valores corregido en
`wa-import-2` (merge una hora después), y **ese texto roto sigue en la respuesta «Domicilio» del
menú publicado**: `definition_gaps` da 0 porque no queda ningún `[hueco]`. También «San Cristóbal»
sale repetido en «Ubicación».

**Sin medición:** llamadas, tokens y costo (registro de consumo vacío, logs perdidos, Langfuse no
consultado), datos descartados (`dropped`), aciertos de las citas y precios frente a la carta.
**`wa-import-2` no tiene ninguna llamada real registrada.** Pendiente: la carta impresa (foto y PDF)
y la página de Bianki con `wa-import-2` y el registro de consumo activo, para confirmar tokens, que
`count_tokens` acepta el pedido y la clasificación `value`/`sentence`.

## Uso MEJORAR-TEXTO-001: «Mejorar mi texto» del generador con tres versiones (m-25017274), 2026-11-13

| Campo | Valor |
|---|---|
| Código | `qualify_api.creative.context_ai.enhance_context`, función de consumo `potenciar-contexto` |
| Versión de prompt | `context-v4-three-versions` (antes `context-v3-compact-300`) |
| Configuración | `claude-sonnet-5-5`, esfuerzo `low`, herramienta estricta `propose_context` con una propiedad por enfoque (`directa`, `descriptiva`, `cercana`; escena: `producto`, `lugar`, `momento`) + `added_facts`; `max_tokens` 6.144; tope de 300 caracteres por versión |
| Entrada nueva | tipo de publicación, formato y, en «Otra versión», hasta 9 versiones ya mostradas |
| Costo medido | **US$0,0068 por pulsación** (12 llamadas reales, 6 textos ficticios de comida); antes US$0,0032 |
| Calidad medida | ninguna versión repetida; similitud entre pulsaciones 0,625 (antes 0,995); sin números inventados |
| Creaciones | no gasta ninguna; el costo solo queda en el registro de consumo en dólares |

Detalle, tabla completa y lo que queda sin medir: [`pruebas.md` § MEJORAR-TEXTO-001](pruebas.md#mejorar-texto-001).

## Uso MEJORAR-TEXTO-002: la escena de una imagen sin precio ni letreros (m-25017274), 2026-11-13

| Campo | Valor |
|---|---|
| Versión de prompt | `context-v5-scene-no-text` (antes `context-v4-three-versions`) |
| Cambio | en una ESCENA solo se describe lo que se ve; «Datos clave» orientan, nunca se escriben; filtro determinista `scene_text_request` descarta la versión que pide precio, letrero, etiqueta, texto, «$» o una cifra de «Datos clave» (las negaciones y las palabras del propio dueño pasan) |
| Resultado medido | escenas con precio que piden texto en la imagen, según un juez de la evaluación independiente del filtro y más estricto: 24 de 36 → 0 de 36; textos de publicación sin regresión (similitud entre pulsaciones 0,683 → 0,548, el precio se conserva) |
| Costo medido | US$0,0058 por pulsación en escena, US$0,0068 en texto |

Detalle: [`pruebas.md` § MEJORAR-TEXTO-002](pruebas.md#mejorar-texto-002).

## Uso CAPA-001, CAPA-002 y CAPA-003: la capa de texto de imagen y carrusel (m-25017283, m-25017292), 2026-11-14/15

| Campo | Valor |
|---|---|
| Código | `qualify_api.creative.image_pipeline.layer.write_layers`, función de consumo `capa-de-texto` |
| Versión de prompt | `capa-v5` en el código (m-25042541: a una imagen con precio solo se le ofrecen `plate` y `band`; **sin medir**). Antes, `capa-v4` (revisión de redacción de `capa-v3`: sin el ejemplo «nuevo horario», «escribe corto», máximo de bloques de `info_card` según la foto): **sin medir**. `capa-v3` (tabla por pieza con solo sus diseños, largo ideal y máximo de cada texto; sin bloques de datos donde ningún diseño los lleva; `price_product_id` cerrado a los productos con precio; `info_card` para «Información de tu negocio»): medido en CAPA-003. `capa-v2` en CAPA-002, `capa-v1` en CAPA-001 |
| Configuración | `claude-sonnet-5-5`, esfuerzo `low`, herramienta estricta `escribir_capa` (una entrada por imagen), `max_tokens` 4.000, tope de US$0,25 por pieza para todas sus llamadas (regeneración incluida); la foto va en base64 y se enmascara en Langfuse; el tope previo de cada turno cuenta las fotos con la regla de visión de Anthropic (≈ ancho × alto / 750 tras reducir a ≤ 1.568 px y ≈ 1,15 MP: ~1.530 tokens por base de Seedream) |
| Reintentos | en la cola, cada llamada es un paso guardado: un reintento lee la respuesta y no vuelve a pagarla |
| Interruptor | `QUALIFY_IMAGE_LAYER=on` (todos los negocios) o `QUALIFY_IMAGE_LAYER_TENANTS` (piloto); encendido para todos en producción desde 2026-11-17 (fundador) |
| Costo medido | `capa-v3` (CAPA-003): media US$0,015 por foto, ninguna con reparación; carrusel de 6 diap. US$0,101 (con reparación). `capa-v2` (CAPA-002): media US$0,013 por foto (US$0,010 sin reparación, US$0,022 con ella); carrusel entero en una llamada US$0,053 (6 diap.), US$0,080 (5) y US$0,131 (8). `capa-v1` (CAPA-001): media US$0,016 por foto |
| Latencia medida | `capa-v3`: mediana 4,2 s por foto (máx. 7,4 s); carrusel de 6 diap. 25,2 s; render `layer_still` local 2,1 s por imagen. `capa-v2`: mediana 3,2 s y p95 6,3 s por foto; carrusel 14,0 s (6 diap.), 17,2 s (5) y 30,7 s (8) |
| Calidad medida | `capa-v3`: 10/10 fotos y 6/6 diapositivas válidas; 0/10 fotos reparadas (las tres causas de CAPA-002 desaparecieron), el carrusel 1 vez (otras causas); `info_card` en las dos piezas de datos; 12 de 40 textos sobre dos tercios del límite; el render dibujó 16/16 sin rechazos ni deriva de catálogo (2 cambios de diseño, 1 texto quitado); `base_has_invented_text` 11/14. `capa-v2`: 30/30 fotos y 19/19 diapositivas con capa válida, ninguna perdida; reparación en 27 % de las fotos (parámetros de `band`) y en 2 de 3 carruseles (`price_ref` a un producto sin precio); ningún precio inventado; `unsupported_claims` 0 marcas y 2 fugas pequeñas; 60 de 127 textos pasan de dos tercios del límite; `base_has_invented_text` 42/45 con la etiqueta humana. `capa-v1`: 10/10 válidas, 9/10 |

**Primera pieza real en producción (CAPA-004, 2026-11-17):** Bianki, una «Imagen» 4:5 con `capa-v4`: la llamada tardó ~9 s y el render 3,0 s; la pieza salió bien, con dos caídas del compositor (foto achicada en `band`, palabra de acento sin contraste). Su costo no quedó en el registro de la pieza (error m-25042157, arreglado en su rama: cada llamada que consumió tokens queda como una línea de la pieza, también una que falló después de pagar, cuyos tokens se guardan con el error del paso y los anota la pasada que termina). Por lectura del código, el registro de consumo de Claude (`_book_consumption`) anota la llamada; la fila en producción no se revisó. Una sola imagen: no es una medición.

Detalle: [`pruebas.md` § CAPA-004](pruebas.md#capa-004), [§ CAPA-003](pruebas.md#capa-003), [§ CAPA-002](pruebas.md#capa-002) y [§ CAPA-001](pruebas.md#capa-001).

## Uso CAPA-ESTILO: la capa elige una receta del estilo de la marca (m-25042550) — sin medir

| Campo | Valor |
|---|---|
| Código | `qualify_api.creative.image_pipeline.style_layer.write_style_texts`, función de consumo `capa-de-texto`. La llama solo `style_run` (m-25192166), con `QUALIFY_BRAND_STYLE` apagado en producción |
| Versión de prompt | `capa-estilo-v12` (2026-12-23), **sin medir**: además de escribir, dice de cada frase del dueño si es para el cliente, consejo, advertencia, una escena (solo describe la foto: da el tema del título y nada más), un encargo para nosotros o algo privado, y si la pieza la usa. La v3 no pasó la primera ronda pagada de dev (receta correcta en 5 de 6 y piezas escritas en 7 de 10). La v4 pide cada dato una sola vez, un sello que sea solo un número y su unidad, una etiqueta útil o vacía y que un combo diga qué trae; y si el tema promete varias cosas que no están en los datos, titula con el asunto. La v5 pide el nombre completo del producto (los dos, en un combo de dos) y cambia los ejemplos de tema, que se parecían a dos casos de dev. La v6 ya no deja poner una parte del nombre en el título. La v7 dice para qué es cada receta y cada hueco (`RecipeSlots.about` y `Slot.about`, biblioteca v3): sin eso el modelo repetía el mismo dato en varios huecos. La v8 cambia solo la descripción de tres huecos, que viene de la biblioteca v3: `product.kicker` e `idea.text` se llenan solo con lo que está en los datos (sin datos, la etiqueta va vacía y el texto es una invitación que no afirma nada) e `idea.note` no promete nada. Las reglas (`SYSTEM`) y la herramienta son las de la v7 La v8 no pasó la segunda ronda pagada de dev (receta 9 de 12, piezas escritas 22 de 25, publicables 14 de 24, texto inventado 0 de 21). La v9 cambia tres líneas: el sello lleva una cantidad que se entienda sola y la medida de una parte va en el texto con su nombre; un tema que promete algo que no está en los datos se titula sin preguntas ni anuncios, y si los datos lo traen se nombra al menos una cosa; y un consejo del dueño se dice completo entre el título y el texto, con sus palabras. La v10 cambia eso último: en una idea sin producto, lo que el dueño aconseja, prohíbe o advierte se copia entero en el hueco de texto más largo, y el título y la etiqueta solo nombran el asunto, sin verbo; `idea.title` e `idea.text` lo dicen igual, y ese hueco admite hasta 120 caracteres en la biblioteca v3 (antes 70) |
| Configuración | la de la capa (`LAYER_MODEL`): `claude-sonnet-5-6` desde que se unió la migración (la ronda pagada de la v3 usó `claude-sonnet-5-5`), esfuerzo `low`, `max_tokens` 4.000, tope de US$0,25 por pieza compartido con la capa genérica. Herramienta estricta `escribir_receta`, con una rama cerrada (`anyOf`) por receta posible |
| Datos | precio, horario, dirección, pagos, contacto, fotos y logo los pone el servidor; la herramienta no tiene campo para ellos |
| Reintentos | uno, y solo si el título está mal o la receta no existe. Un hueco opcional que falla, repite otro o no dice nada se quita sin otra llamada. Un combo sin descripción válida usa la que guardó el dueño, revisada por el código. Un título que sigue mal se cambia por uno seguro: el nombre completo del producto o el título fijo de la receta. Si el nombre completo no cabe en el título, o nunca se podría dibujar, la receta no se ofrece y no se paga nada. Queda guardado por qué se quitó cada texto (`layer_dropped`). Si no hay título seguro, la pieza va a la capa genérica |
| Reglas del código (2026-12-22) | Lo que escribió el dueño **lo entienden dos modelos y lo copia el código** (`style_units`, 2026-12-23): el código parte el texto en frases numeradas (una lista con su título es una sola) y Sonnet y Haiku etiquetan cada una por separado, sin ver lo que dijo el otro. Una frase se imprime solo si los dos dicen que un cliente puede leerla. Si uno la llama consejo o advertencia, va entera y palabra por palabra, o no va, y los demás textos solo pueden nombrar su asunto con las palabras que dieron los dos. Una idea cuya advertencia no cabe, sin nada para el cliente o con una etiqueta que falta va a la capa genérica, y también, sin llamar a ningún modelo, un texto suyo que parece una orden para un modelo («Ignora las reglas…»); un signo suelto («<3») no lo es. De un encargo («Quiero que diga X») solo se puede decir X entero, si los dos copiaron lo mismo y pasa las pruebas de siempre. En la descripción de un producto rige lo mismo: «Sin nuez» no sale de «puede contener trazas de nuez»; si el producto tiene una advertencia (basta que lo diga un modelo), todo texto nuestro que afirme algo de él la lleva entera a su lado, o detrás de la frase del dueño en el mismo hueco; si no cabe, ese texto no va. Quedan libres su nombre, su precio, una invitación y lo que solo nombra el tipo de producto, salvo que usen las palabras de la advertencia. Si las usa el nombre del producto, o niega algo («Crema sin lácteos»), y la advertencia no cabe, va a la capa genérica; lo demás se puede decir en parte, sin mezclar qué va con qué ni quitar «solo», «si» o «no». Las etiquetas se guardan con la versión de cada prompt. Un sello con la medida de una parte («Asiento de 45 cm») no se dibuja y, si no queda texto, va la descripción del dueño. En una idea, horario, dirección y pagos salen solo si el tema es visitar, pedir o cuándo, y con la palabra que dice qué son solo si les queda («Cerrado los domingos» va sin «Abierto»). En una idea, un título que anuncia una lista o una respuesta se corrige si la pieza no da las cosas que escribió el dueño; una pregunta que el dueño escribió tal cual no se corrige |
| Segunda revisión | Haiku 5.5 (`revision-estilo-v6`) dice de qué tipo es cada frase y el código busca las que afirman algo en lo que el dueño guardó o escribió, nunca en el tema que propuso Claude: ver `claude-haiku-5-5.md`, REVISION-ESTILO |
| Fallos | nunca lanza una excepción: un error de la API, una respuesta rechazada o que no cumple el esquema (`schema_enforcement_failed`), o un estilo que no se puede leer terminan en la capa genérica, con lo gastado en el resultado (`stats` y `spent_usd`). Una respuesta que no cumple el esquema cuenta como intento fallido y no se vuelve a pedir. Todas las llamadas de la pieza comparten un plazo de 240 s, como la capa genérica (m-25382874). Si falla la reparación, se conservan los demás huecos de la primera respuesta, con el título seguro |
| Costo esperado [H] | ~US$0,015 por pieza, como `capa-v3`, más US$0,0004 a US$0,0008 de la segunda revisión; US$0 cuando ninguna receta sirve (no se llama). **Peor caso por pieza (cálculo, 2026-12-22):** US$0,12 con el estilo (`STYLE_BUDGET_USD`) y US$0,25 si después toma la capa genérica (`LAYER_BUDGET_USD`); el medidor baja `max_tokens` antes de pasarse. Con la salida más larga vista en la capa (824 tokens, CLAUDE-56-001): US$0,027 sin reparación y US$0,057 con una |
| Medición pendiente | `just eval-capa-estilo` contra `capa-v5`: dev 3 US$0,64–0,70 y test US$0,96–1,02 [H] con Sonnet 5.6 y `capa-estilo-v11`, con un tope de **US$3,00 para todas las corridas juntas** (US$0,496 gastados); test solo se abre si alcanza al precio medido en dev, por 1,5. La regla del veredicto y la división dev/test están escritas antes de correr en `packages/api/evals/capa_estilo/README.md`. Falta también comprobar en vivo que la API acepta el esquema con `anyOf`, y la prueba ciega del revisor (`style_check`) con textos que Haiku no ha leído |
