# Diseño: WhatsApp Flows en producción (formulario propio, precios y stock en vivo)

**Estado:** `[DECIDIDO 2026-12-21]` — el fundador eligió D1–D4 (§6); historias con ticket en §4. **Fecha:** 2026-12-21. **Autor:** arquitectura.
**Épica:** [m-25362551](https://project.larksuite.com/5h2wsx/story/detail/25362551). Absorbe el
parking-lot de Flows con endpoint ([m-25362560](https://project.larksuite.com/5h2wsx/issue/detail/25362560)).

**Disparador.** Decisión del fundador (2026-12-21): los Flows tienen que funcionar «totalmente
para producción», y eso ahora incluye (a) que el dueño diseñe su propio formulario de pedido en
Qualify y (b) precios y stock en vivo. Lo segundo es un **Flow con endpoint** (`data_exchange`),
que el plan dejaba en parking-lot (`plan-modulo-whatsapp-cloud-api.md` §5.5). Esta decisión
reabre ese parking-lot en voz alta; no contradice ningún ADR firmado.

## Decisión del fundador (2026-12-21)

Manda sobre el análisis de abajo. Meta: los Flows funcionando completos en producción.

- **D1 `[DECIDIDO]`** — El dueño diseña su formulario con la **paleta de campos (opción B) desde el
  inicio**. Se cae el corte «A primero» (antes F-5): lo necesario se integra en F-6. El Flow JSON
  libre (C) queda fuera para dueños.
- **D2 `[DECIDIDO]`** — El stock baja **cuando el dueño confirma el pedido**.
- **D3 `[DECIDIDO]`** — El endpoint `data_exchange` vive **en el servicio `api` actual**; pasa a un
  contenedor aparte (misma imagen) solo con el umbral de latencia de §3.2.
- **D4 `[DECIDIDO]`** — La fuente del stock es **el catálogo de Qualify** (`brand_products`); un
  conector a inventario externo queda para después, fuera de esta épica.
- El endpoint que estaba en parking-lot (m-25362560) entra en esta épica como E-3.

## 0. Lo que ya está en `main` (no rehacer)

Leído en `origin/main` (`36c41cab`) el 2026-12-21:

| Pieza | Dónde | Qué hace hoy |
|---|---|---|
| Tabla `whatsapp_flows` | migración 0196 (+ grants 0198/0199) | Espejo del Flow de Meta: `meta_flow_id` único global, `status` cerrado, `flow_json` + `json_version`, `validation_errors`, `pipeline_version`, `created_by_user_id`, RLS |
| `FlowService` | `whatsapp/flows.py` | `create`, `upload_json`, `publish`, `deprecate`, enviar. **Nadie lo llama**: no hay comando ni JSON por defecto |
| `find_order_flow` | `whatsapp/flows.py:405` | El Flow de pedido de un número = el **más recientemente actualizado** en `PUBLISHED`/`THROTTLED` |
| `flow_token` | `whatsapp/flow_token.py` | Token firmado (HMAC) con `tenant ‖ flow ‖ thread ‖ nonce`; sin caducidad |
| `nfm_reply` → pedido | `handler.py`, `orders.py:541-640` | Claves fijas `producto`, `cantidad`, `entrega`, `notas`; una línea **sin vincular** al catálogo, sin precio (`total "0"`) |
| Botón FLOW en plantillas + campañas | `templates.py:711`, `campaigns.py:980` | La plantilla guarda el `meta_flow_id` al aprobarse |
| Webhook de estado | `whatsapp/flow_status.py` | `FLOW_STATUS_CHANGE` mueve `status`; las alertas `ENDPOINT_*` **solo van al log** |
| Catálogo | `brand_products` (0038) | `price_amount`, `price_currency`, `is_active`. **No hay columna de stock** |

Captura viva confirmada (PR #992): `response_json = {"producto","cantidad","entrega","notas","flow_token"}`.

## 1. Comando del operador: crear y publicar el Flow de pedido

**Decisión:** `just wa-flow-create --tenant <uuid> [--phone <phone_number_row_id>] [--publish] [--dry-run]`,
un CLI en `qualify_api.whatsapp.flows_cli` que llama a `FlowService` (nada nuevo en el servicio
salvo una función `ensure_order_flow`).

Qué hace, en orden:

1. Resuelve la conexión de WhatsApp del tenant y su número (si hay más de uno, `--phone` es
   obligatorio). Sin número → sale con error, no crea nada.
2. Genera el Flow JSON desde la **especificación del formulario** (§2): por defecto la del
   formulario estándar «Hacer pedido» (producto, cantidad, entrega, dirección, notas), versionada en
   `qualify_api/whatsapp/flow_forms/default_order_v1.json` (un Flow sin especificación guardada se
   sigue leyendo con `unstored_order_v1.json`, el formulario anterior sin dirección). El JSON sale de un compilador puro
   (`flow_builder.compile(spec) -> flow_json`), con `pipeline_version` propio.
3. **Idempotencia:** calcula `spec_hash = sha256(json canónico de la spec + pipeline_version)`.
   Si ya existe un Flow del número en `DRAFT`/`PUBLISHED`/`THROTTLED` con el mismo `spec_hash`,
   no crea otro: si está en `DRAFT` y se pidió `--publish`, lo publica; si no, informa y sale 0.
   Volver a correr el comando no crea Flows duplicados en Meta. Cuando cambia el formulario
   estándar, el siguiente `wa-flow-create --publish` publica un Flow nuevo y pausa el formulario en
   vivo del número hasta que se vuelva a correr con `--live --publish`.
4. Crea el Flow en Meta (`DRAFT`), sube el JSON y guarda `validation_errors`. Con errores: sale
   con código ≠ 0 y los imprime; no publica.
5. Con `--publish`: publica. Meta exige negocio verificado y calidad del número; el error de Meta
   se imprime tal cual.
6. **Re-publicar = un Flow nuevo.** Un Flow publicado no se puede modificar ni borrar («This Flow
   cannot be deleted or updated afterwards» —
   [Flows API](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/flowsapi)).
   Cambiar el formulario crea otro Flow; `find_order_flow` toma solo el más reciente, así que el
   menú pasa al nuevo sin más pasos.
7. **El viejo se depreca después, no en el acto.** Deprecar bloquea **enviar y abrir**: un
   cliente que tiene en su chat el mensaje de ayer y lo toca hoy vería un error. El comando marca
   el anterior como «reemplazado» y un paso posterior (`--deprecate-replaced`, o el worker
   diario) lo depreca a los **7 días** si ninguna campaña programada lo usa. **Plantillas:** el
   botón FLOW de una plantilla aprobada apunta al `meta_flow_id` viejo; el comando lista las
   plantillas afectadas y avisa que hay que crear una plantilla nueva (aprobación de Meta) antes de
   deprecar. Nunca depreca un Flow que una plantilla `APPROVED` todavía usa.

Columnas nuevas en `whatsapp_flows` (una migración): `spec` jsonb, `spec_hash` text,
`spec_version` int, `replaced_by_flow_id` uuid (FK compuesta al mismo tenant), `endpoint_mode`
(`none` | `live`). Índice único parcial `(phone_number_row_id, waba_id, spec_hash) WHERE status <> 'DEPRECATED'`
para que la idempotencia la garantice la base, no el código.

**Qué ve el dueño:** nada técnico. En «Formulario de pedido» del menú aparece «Tu formulario está
listo» cuando hay uno publicable; mientras el operador lo prepara, el aviso actual («todavía no
tienes formulario»). Tras un cambio, el nuevo se usa de inmediato; el viejo sigue abriendo una
semana.

Advertencia (como todos los workers): el comando **publica de verdad**; local siempre con
`--tenant` y contra la WABA de prueba.

## 2. Formulario diseñado por el dueño

### 2.1 Opciones

| Opción | Qué es | Para el dueño | Parser y pedido | Riesgo de validación de Meta | Esfuerzo |
|---|---|---|---|---|---|
| **A. Plantilla fija con interruptores** | El formulario estándar; el dueño prende/apaga campos (entrega, dirección, notas, hora) y cambia títulos y textos | Rápido, imposible romperlo; poco flexible | Claves fijas conocidas; trivial | Casi nulo (JSON generado y probado) | S–M |
| **B. Constructor por paleta** | El dueño arma pasos eligiendo de una paleta de campos con significado (producto del catálogo, cantidad, entrega, dirección, fecha/hora, nombre, teléfono, texto libre, opción única, casilla); ordena, pone títulos, marca obligatorios | Su formulario, sin poder pedir algo que Qualify no entienda | Cada campo de la paleta tiene una **clave conocida**; los campos libres van a `collected` con su etiqueta | Bajo: el compilador solo emite componentes probados; límites de Meta validados antes de subir | M–L |
| **C. Flow JSON libre** | Pegar o editar JSON (o el Builder de Meta) | Ninguno real: un dueño de pyme no escribe JSON | El pedido no se puede interpretar sin adivinar | Alto; los errores de Meta llegarían al dueño | S de construir, L de soportar |

**Recomendación original: B en dos cortes** (A primero). **Decidido (D1): B desde el inicio**, en un
solo corte (F-6). C queda descartada para dueños; el operador puede
seguir usando el Builder de Meta fuera de Qualify si alguna vez hace falta, sin soporte del parser.

### 2.2 Cómo sigue siendo correcto el parser con campos variables

- **La spec se guarda con el Flow** (`whatsapp_flows.spec`, inmutable una vez publicado, igual
  que el Flow de Meta). Forma:
  `{"spec_version": 1, "screens": [{"id", "title", "fields": [{"key", "kind", "label", "required", "options"?}]}]}`.
  `kind` es de una lista cerrada (`product`, `quantity`, `delivery`, `address`, `datetime`,
  `name`, `phone`, `text`, `choice`, `checkbox`); `key` la asigna el compilador (`producto`,
  `cantidad`, `entrega`, `direccion`… o `extra_<n>` para los libres), nunca el dueño.
- **El `flow_token` ya trae nuestro `flow_id`.** El handler carga la spec de **ese** Flow (no del
  último publicado) y la usa para leer `response_json`: un cliente que contesta un formulario viejo
  se interpreta con la spec vieja. `flow_order_from_response` pasa a recibir la spec; la spec por
  defecto reproduce exactamente el comportamiento de hoy (prueba de regresión con la captura del
  PR #992).
- **Provenance en el pedido:** el registro ya guarda `flow_id`, `source_message_id` y
  `engine_version`; se añaden `spec_version` y `spec_hash`. Los campos libres quedan en
  `collected` como `{"key", "label", "value"}` para que la tarjeta del pedido los muestre con la
  etiqueta que el dueño escribió.
- Una respuesta que no cumple la spec (falta un obligatorio, tipo raro) no se descarta: el chat
  muestra el texto crudo y pasa a una persona, como hoy con un pedido ilegible.

### 2.3 Errores de validación de Meta

El compilador valida antes de subir lo que se sabe de Meta (límites de caracteres de títulos y
etiquetas, número de componentes por pantalla, opciones por lista) con mensajes en español del
lado de Qualify. Lo que Meta igual rechace llega en `validation_errors` (ya se guarda): la UI lo
traduce a «No pudimos preparar tu formulario: el título del paso 2 es muy largo» cuando el
`error` es conocido, y a «Algo no cuadró al preparar tu formulario. Escríbenos y lo revisamos»
(«Pedir ayuda 1:1») cuando no. **Los límites numéricos de componentes no están verificados en
vivo**: se fijan en la historia F-7 (m-25379648) contra la WABA de prueba (ADR 25: Meta se verifica en vivo).

Límites que aplica `flow_builder.py` (documentación leída el 2026-12-21; la medición en vivo
sigue pendiente):

| Límite | Valor | Fuente | Estado |
|---|---|---|---|
| Componentes por pantalla (incluye el botón) | 50 | [Components](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/components) | sin verificar en vivo |
| Etiqueta de `TextInput` / `TextArea` | 20 | [Components](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/components) | sin verificar en vivo |
| Etiqueta de `RadioButtonsGroup` | 30 | [Components](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/components) | sin verificar en vivo |
| Título de una opción | 30 | [Components](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/components) | sin verificar en vivo |
| Opciones por lista | 20 | [Components](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/components) | sin verificar en vivo |
| Etiqueta de `DatePicker` | 40 | [Components](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/components) | sin verificar en vivo |
| Texto de `OptIn` | 120 | [Components](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/components) | sin verificar en vivo |
| `OptIn` por pantalla | 5 | [Components](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/components) | sin verificar en vivo |
| Título de pantalla | 30 | Tope propio: la documentación no fija uno | sin verificar en vivo |

La traducción vive en `whatsapp/flow_errors.py`. Meta no documenta un código `error` para un
texto demasiado largo: se reconoce por el mensaje y la ruta (`pointers[].path`), supuesto que la
prueba en vivo debe confirmar.

### 2.4 Versionado

Guardar en Qualify = un borrador local (no toca Meta). «Publicar mi formulario» = compilar → crear
Flow en Meta → subir → publicar → marcar el anterior como reemplazado (§1, pasos 6-7). La vista
previa usa `mode: draft` mandado al teléfono del dueño, que Meta permite para un `DRAFT`. Aprobación
humana: nada se publica sin que el dueño pulse «Publicar» (asistido, nunca autónomo).

**Cómo quedó (F-6, m-25379649, `whatsapp/order_form.py`).** El borrador vive en
`whatsapp_flow_drafts` (uno por número, con `revision`: dos pestañas no se pisan). «Probar en mi
teléfono» sube el borrador como `DRAFT` y da un enlace `wa.me` con un código de un solo uso que
vence a los 15 minutos (`whatsapp_flow_tests`); el dueño manda ese mensaje y el webhook contesta
**solo a ese chat**. Si el código venció, ya se usó o no existe, contesta «Este código ya venció o
ya se usó. Vuelve a Qualify y pide la prueba otra vez.» y el menú no interviene. El
`flow_token` de la prueba va firmado como prueba: su respuesta nunca es un
pedido, tampoco si ese mismo Flow se publica después. Un formulario probado y nunca publicado
queda en Meta como `DRAFT` (uno por versión distinta; probar la misma no crea otro): ningún
cliente puede recibirlo y hoy nada lo borra. Que un `DRAFT` se pueda mandar a cualquier teléfono
con `mode: draft` sale de la documentación: **sin verificar en vivo**.
Al lado, «Probar con mis precios de hoy» hace la misma prueba con el formulario **en vivo** (§3): un
`DRAFT` con `data_exchange` y `flow_token` de prueba, que sube antes la clave del número. No pide
`QUALIFY_FLOWS_LIVE_TENANTS`, nunca publica ni reemplaza nada y ningún cliente lo recibe; sin
productos a la venta (o sin marca) o sin URL https no llama a Meta. «Mandarlo otra vez» repite la
misma clase que se probó; cambiar de clase da un código nuevo. Ese `DRAFT` queda marcado como
reemplazado por el fijo (si aún no hay fijo, al publicarse el primero, aunque entretanto lo hayan
publicado a mano en Meta); `--live --publish` quita la marca. Caso aceptado: que alguien publique a
mano en Meta, fuera de Qualify, los dos borradores (el fijo y el en vivo). **Sin verificar en vivo.**

**La pantalla (`Qualify/whatsapp_form_*.py`).** Un panel sobre el paso «Formulario de pedido» del
menú: armar → «Siguiente: probarlo» → «Siguiente: publicarlo» → «Publicar mi formulario». Probar no
es obligatorio. Si otra pestaña guardó primero, los cambios del dueño quedan en pantalla y él elige.
«Tus clientes ya lo ven en el menú» solo se dice si el menú publicado y activo usa el formulario.

## 3. Flows con endpoint: precios y stock en vivo

### 3.1 Lo que exige Meta (verificado en la documentación el 2026-12-21)

| Requisito | Valor | Fuente | Estado |
|---|---|---|---|
| Clave pública del negocio | RSA **2048**, `POST /{PHONE_NUMBER_ID}/whatsapp_business_encryption` con `business_public_key`; **por número**; `GET` devuelve `business_public_key_signature_status` (`VALID`/`MISMATCH`) | [Flows Encryption](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/whatsapp-business-encryption/) | `[DOC]` |
| Token para subirla | system user con `whatsapp_business_messaging`; para un negocio ajeno, **Advanced Access** de ese permiso | idem | `[DOC]`; para ajenos depende del Tech Provider (m-24789561) |
| Re-subirla | al re-registrar el número, o al recibir alertas `public-key-missing` / `public-key-signature-verification` | [Implementar endpoint](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/implementingyourflowendpoint.md) | `[DOC]` |
| Un par de claves por cuenta | «use a dedicated endpoint and an encryption key pair for each Messaging account» (recomendación) | idem | `[DOC]`; si se puede **compartir** un par entre números no está dicho → **sin verificar** |
| Cifrado de la petición | cuerpo `{encrypted_flow_data, encrypted_aes_key, initial_vector}` en base64; clave AES-128 cifrada con RSA-OAEP (SHA-256, MGF1 SHA-256); datos en AES-GCM con tag de 16 B al final | idem | `[DOC]` |
| Cifrado de la respuesta | misma clave AES, **IV invertido** (cada byte XOR 0xFF), AES-GCM, tag 16 B, base64, como texto plano | idem | `[DOC]` |
| Firma | `X-Hub-Signature-256` = HMAC-SHA256 del cuerpo con el app secret; fallo → **432** | idem + [códigos de error](https://developers.facebook.com/docs/whatsapp/flows/reference/error-codes) | `[DOC]` |
| No se puede descifrar | **421** → el cliente vuelve a bajar la clave y reintenta | idem | `[DOC]` |
| `flow_token` inválido | **427** → error genérico y el botón queda deshabilitado | códigos de error | `[DOC]` |
| Health check | `{"version":"3.0","action":"ping"}` → `{"data":{"status":"active"}}` (también cifrado) | implementar endpoint | `[DOC]` |
| Acciones | `INIT` (abre), `BACK`, `data_exchange` (envía pantalla); `version` `"3.0"`; aviso de error con `data.error`, se responde `{"data":{"acknowledged":true}}`; `error_message` en `data` muestra un aviso en la pantalla | idem | `[DOC]` |
| Cierre | responder `screen: "SUCCESS"` con `extension_message_response.params.flow_token` → llega el `nfm_reply` al webhook como hoy | idem | `[DOC]` |
| `flow_token_signature` | JWT HS256 firmado con el app secret, solo Flow JSON ≥ 7.3 y `data_api_version` ≥ 4.0 | idem | `[DOC]` |
| Tiempo | **10 s** máximo (`timeout_error`); objetivo **< 1 s** | códigos de error; [Salud y monitoreo](https://developers.facebook.com/docs/whatsapp/flows/guides/healthmonitoring) | `[DOC]` |
| Alertas | `ENDPOINT_ERROR_RATE` 5/10/50 % (30 min), `ENDPOINT_LATENCY` p90 1/5/7 s (30 min), `ENDPOINT_AVAILABILITY` < 90 % (10 min), `CLIENT_ERROR_RATE` 5/10/50 % (60 min) | [Webhooks de Flows](https://developers.facebook.com/documentation/business-messaging/whatsapp/flows/guides/flowswebhooks.md) | `[DOC]` |
| Degradación | métricas malas → `THROTTLED` (10 mensajes nuevos/h) → `BLOCKED` (ni enviar ni abrir); al recuperarse, `BLOCKED → THROTTLED → PUBLISHED` | Salud y monitoreo | `[DOC]` |
| Publicar con endpoint | número verificado, clave firmada subida, `endpoint_uri` (`POST /{FLOW_ID}` o al crear, JSON ≥ 3.0), app de Meta vinculada, endpoint que responde el ping, webhook `flows` suscrito | Salud y monitoreo; Flows API | `[DOC]` |
| HTTPS | certificado TLS válido (aparte del cifrado del cuerpo) | implementar endpoint | `[DOC]` |

**Sin verificar en vivo (ADR 25), se cierra en la historia E-0:** si el mismo par de claves sirve
para varios números; cómo se ve en el teléfono un `timeout_error`; si el ping llega cifrado con la
clave de cada número cuando varios Flows comparten URL; con qué frecuencia Meta hace el ping. La
documentación es la base, la captura viva decide.

Pasos para la prueba (las cuatro siguen pendientes):
[`guia-prueba-viva-flows-endpoint.md`](guia-prueba-viva-flows-endpoint.md).

### 3.2 Dónde vive el endpoint

**Recomendación: una ruta nueva en el servicio `api` existente** (FastAPI/uvicorn, mismo
contenedor que ya recibe el webhook de WhatsApp): `POST /api/whatsapp/flows/data/{tenant_id}/{phone_row_id}`.
Ningún runtime, cola ni almacén nuevo (ADR 31, reglas de la casa).

- El `api` está a 102 MiB en reposo con tope de 1 GiB (compose prod); la ruta hace una lectura
  indexada de Postgres y dos operaciones de cifrado (RSA-OAEP 2048 ≈ 1 ms, AES-GCM ≈ µs) con
  `cryptography`, que ya es dependencia de `packages/api`. Cabe holgado en el objetivo de < 1 s.
- **Riesgo:** el `api` comparte proceso con otras rutas; una petición lenta de otra ruta no
  bloquea si todo es `async`, pero un handler síncrono pesado sí. Mitigación sin coste: la ruta
  usa la sesión en un hilo (`run_in_threadpool`) y tiene presupuesto de 2 s propio. **Qué la
  reabre:** p90 propio > 500 ms en una semana o una alerta `ENDPOINT_LATENCY` → se mueve a un
  segundo contenedor `flows-api` con **la misma imagen** y el mismo `create_app` (un servicio más
  en el compose, no un runtime nuevo). Es una puerta de dos vías.

### 3.3 Orden de una petición (y por qué la ruta lleva el tenant)

El `flow_token` viene **dentro** del cuerpo cifrado, así que el tenant no se conoce hasta
descifrar, y para descifrar hay que elegir la clave del número. Por eso la URL de cada Flow (su
`endpoint_uri`) lleva `{tenant_id}/{phone_row_id}`:

1. Verificar `X-Hub-Signature-256` con el app secret (sin tocar la base). Falla → 432.
2. Leer la clave privada cifrada del número con `credential_session(tenant_id)` (la puerta que
   ya existe para material secreto; RLS por el tenant de la ruta). No existe → 421.
3. Descifrar. Falla → 421.
4. `ping` → responder `active` (sin token).
5. `verify_flow_token` (ya existe). Inválido, o su `tenant_id` ≠ el de la ruta → **427**. Así una
   URL manipulada no sirve: o no descifra o el token no coincide.
6. Con `tenant_session(claims.tenant_id)` leer los productos de la marca del número
   (`brand_products` activos, con stock > 0 o sin control de stock) y la spec del Flow
   `claims.flow_id`. Todo bajo RLS; nada de `admin_session`.
7. Responder la pantalla siguiente cifrada. Al final, `SUCCESS`; el pedido sigue llegando por el
   webhook `nfm_reply` (idempotente por `wamid`, como hoy). Con formas de pago activas, después se
   pregunta cómo quiere pagar (m-25389303, `docs/ux-paso-de-pago.md` §3.1).

El endpoint **no escribe pedidos ni descuenta stock**: solo lee. Cualquier escritura sigue en el
camino del webhook, ya idempotente. Eso lo deja sin estado y reintentable.

**Firma adicional:** el JSON del Flow se genera en 7.3 con `data_api_version` 4.0 para recibir
`flow_token_signature` y verificarlo también (defensa en profundidad; el nuestro ya es HMAC).

**Límite del cuerpo (E-7, m-25379656):** Caddy corta en 2 MB toda petición a la API (413), porque
FastAPI lee el cuerpo entero antes de autenticar; la ruta del endpoint además corta en 1 MiB.

**Construido en E-3 (m-25362560):** `whatsapp/flow_endpoint.py`, cuyo docstring es el contrato de
pantallas contra el que E-4 compila el Flow en vivo (desde 0.2.0 sin `CANTIDAD` y desde 0.3.0 con
los productos agregados de a uno, ver E-4). En 0.1.0 era `PRODUCTO` (lista) → `CANTIDAD` (hasta el
stock) → las pantallas del formulario del dueño. Con más de 200 productos (tope de Meta por lista)
se muestran los primeros 200 en el orden de la Galería y se avisa. Si la base no responde al leer la
clave no hay cómo cifrar un mensaje: se responde 421 y Meta reintenta. **Sin verificar en vivo**
(E-0): las fixtures reales, el nombre del dato con el token dentro de `flow_token_signature` y el
health check de Meta.

**Construido en E-4 (m-25379653):**

- **Compilador.** `flow_builder.compile_live_spec` arma el Flow en vivo con ese contrato (JSON 7.3,
  `data_api_version` 4.0, `routing_model`). La última pantalla muestra el pedido (cada producto con
  cantidad y el total) justo antes de «Enviar pedido»: ocupa 2 de los 50 componentes de Meta, y si no
  cabe el comando se niega antes de llamar a Meta. Si el formulario solo pide producto y cantidad, se
  añade la pantalla «Confirma tu pedido». Una pantalla del dueño que perdió el producto o la cantidad
  se titula «Datos de tu pedido». Una prueba maneja el JSON compilado con las
  respuestas reales del endpoint, desde que se abre hasta que el pedido se lee.
- **Varios productos, dirección y total (`wa-flow-live-0.2.0`, tras la primera prueba en un
  teléfono).** Solo el formulario en vivo; el fijo sigue como antes (un producto, dirección
  opcional que puede ir vacía y sin total).
  - La primera pantalla («Elige tus productos») admitía (hasta 0.3.0) hasta 5 productos, cada uno con su cantidad
    (1 a 199 por fila, 200 en total por producto); las filas 2 a 5 son opcionales y se pueden quitar. Ya no hay pantalla «Cantidad». El endpoint suma las
    filas repetidas, revisa existencias y devuelve el pedido con su total; la última pantalla reenvía
    las líneas y se vuelven a revisar. Sin precio en algún producto se dice «Total de los productos
    con precio», y la tarjeta de pago no muestra esa suma como total.
  - La respuesta de un producto es la de siempre; con dos o más van numeradas (`producto_1`…) y el
    pedido guarda una línea por producto (`wa-flow-order-0.3.0`). Una línea ilegible deja toda la
    respuesta para una persona.
  - Si la dirección está en la misma pantalla que la entrega, el JSON la muestra y la exige solo al
    elegir «Envío a domicilio» (desde 0.3.0, también si el dueño la marcó obligatoria; en ese caso
    la entrega queda obligatoria). En pantallas distintas no: Meta no documenta referencias
    globales dentro de expresiones, y una dirección obligatoria sigue siéndolo. Con «Paso a
    recogerlo» el endpoint no envía la dirección, y en los dos casos no deja enviar un envío sin
    ella y dice en qué pantalla escribirla. El formulario fijo no cambia.
  - Con el formulario en vivo, los textos del menú que decían «un producto» se cambian al enviar
    (solo nuestra frase, también dentro de un mensaje más largo; lo que escribió el dueño no se toca).
  - Los borradores hechos con 0.1.0 siguen funcionando como entonces (sin la revisión de dirección), salvo que
    «Paso a recogerlo» ya no envía la dirección.
  - **Sin verificar en vivo:** qué manda una lista opcional sin tocar, que las elecciones se
    conserven al mostrar un error, los saltos de línea en el resumen y la condición de obligatoria.
- **Productos de a uno (`wa-flow-live-0.3.0`, m-25420178).**
  - La primera pantalla muestra **una** lista de producto y **una** de cantidad («Quitar» y 1 a 199),
    el pedido hasta ahora con su total y el enlace «Agregar otro». Admite hasta 15 productos
    distintos. «Continuar» pasa a las demás pantallas, incluyendo la elección que esté hecha.
  - La cantidad **fija** la del producto, no se suma: repetir el toque, o continuar con la última
    elección aún marcada, no lo duplica. Para cambiarlo se elige otra vez; «Quitar» lo saca.
  - El pedido viaja en `carrito` (ids y cantidades; el nombre y el precio salen siempre de la
    Galería de ese momento). Un producto que ya no está se saca y se avisa antes de avanzar.
  - El endpoint sabe qué formulario es por la versión guardada del Flow: los publicados con 0.1.0 o
    0.2.0 siguen funcionando como antes hasta que el operador vuelva a correr el comando. El texto
    del menú que acompaña al formulario dice «hasta 15» también mientras siga enviado uno de 0.2.0.
  - Cada producto admite hasta 199 (el tope de la lista) o lo que haya en existencias. Después de
    «Agregar otro», el mensaje de arriba confirma qué se agregó o se sacó.
  - **Limitación aceptada:** lo elegido con «Continuar» viaja solo a la pantalla siguiente. Quien
    vuelve atrás y elige otro producto sin tocar «Agregar otro» pierde esa elección, o recupera uno
    que había sacado con «Quitar» y «Continuar». El resumen antes de enviar muestra el pedido real;
    evitarlo costaría un toque más en cada pedido.
  - **Sin verificar en vivo:** que una consulta al endpoint pueda responder la misma pantalla sin
    error, y si el teléfono conserva lo elegido en ese caso; qué hace un formulario anterior que
    recibe `pedido` y `carrito` sin declararlos (base caída al abrir o al volver); volver atrás y
    elegir otro producto; si las listas no obligatorias se muestran como «opcional»; 15 líneas con
    sus saltos de línea; que la dirección se oculte con la expresión en `visible` y si el teléfono
    manda el valor de un campo oculto.
- **Cómo se activa.** Solo el operador, por número:
  `just wa-flow-create --tenant <uuid> [--phone <id>] --live [--publish] [--dry-run]`. Apagado por
  defecto; nada más lo enciende (la prueba en `DRAFT` desde el editor, §2.4, no lo activa ni pide
  la lista). Usa las preguntas del formulario fijo **publicado** (sin él, se
  niega), sube antes la clave del número y toma la dirección del endpoint de `QUALIFY_PUBLIC_URL`
  (tiene que ser https). Sin `--publish` queda en `DRAFT`. Volver a correrlo no crea nada nuevo; si
  cambia la dirección, crea otro Flow, porque uno publicado no se puede modificar.
  Desde E-7 (m-25379656) el código lo exige: `--live`, con o sin `--publish`, se niega sin llamar a
  Meta si el id del negocio no está en `QUALIFY_FLOWS_LIVE_TENANTS` (UUID separados por comas; vacío
  = nadie; un valor mal escrito también se niega). Solo `--off` y `--dry-run` no lo piden
  (`--dry-run` avisa). Quitar un id de la lista no apaga lo ya encendido. Sin `--publish` nada se
  activa: un Flow que Meta ya tenga publicado sin que Qualify lo supiera queda apagado hasta
  `--publish`.
  Con `--publish` se niega, sin llamar a Meta, si el número no tiene marca o no hay ningún producto a
  la venta. Si la Galería se vacía después, el formulario dice «Por ahora no hay productos
  disponibles».
- **Si el dueño publica otras preguntas** con el modo en vivo activo, sus clientes reciben de
  inmediato el formulario fijo nuevo y el modo en vivo queda en pausa: `find_order_flow` solo manda
  el en vivo cuando su spec es idéntica a la del fijo vigente. Queda `whatsapp.flows.live_paused` en
  el log; el operador vuelve a correr el comando para reactivarlo. Si el dueño publica otra vez las
  mismas preguntas, el modo en vivo se reanuda solo. Sigue siendo solo log: el aviso de E-6 sale de
  la cola del webhook, y esto ocurre en la app, donde no hay reintentos.
- **Con el en vivo `THROTTLED`** (10 mensajes por hora; los demás fallan y el cliente no recibe nada)
  se manda el fijo si está `PUBLISHED`; el en vivo limitado solo se usa si el fijo tampoco está sano.
- **Aviso del editor del menú (E-6):** habla del formulario que reciben los clientes. Con el fijo
  `BLOCKED` y el en vivo funcionando no muestra nada (`flow_alerts.live_form_notice`).
- **Convivencia.** Cada modo reemplaza y depreca solo los suyos. El editor del dueño y las
  plantillas ven solo los fijos: el botón de una plantilla abre con `navigate`, que en un Flow en
  vivo no pediría los productos.
- **Apagado (E-7).** `just wa-flow-create --tenant <uuid> [--phone <id>] --live --off [--dry-run]`
  marca el Flow en vivo (también uno en `DRAFT`) como reemplazado por el fijo vigente, sin llamar a
  Meta: desde ahí los clientes reciben el fijo y los formularios en vivo ya abiertos siguen
  funcionando. Con el fijo `BLOCKED` apaga igual y avisa que los clientes no reciben ninguno; solo
  se niega si nunca hubo un fijo publicado. Repetirlo dice que ya está apagado. `--live --publish`
  lo vuelve a encender (el mismo Flow, mientras siga sin deprecar). El Flow apagado entra en la
  limpieza de siempre: 7 días después, `--deprecate-replaced` (manual) puede deprecarlo en Meta si
  nada lo usa; desde ahí ya no abre, y encender de nuevo crea otro Flow.
- **Sin verificar en vivo** (E-0): que Meta acepte el JSON y `data_api_version` 4.0 (la referencia de
  Flow JSON todavía dice que el valor actual es `3.0`; la guía del endpoint pide 4.0 para la firma del
  token), que crear el Flow por API deje conectada la app, las referencias globales `data` y `form`
  entre pantallas, y el recorrido completo en la WABA de prueba.

### 3.4 Claves

- **Un par RSA 2048 por número** (lo que recomienda Meta), generado por Qualify al activar el
  modo en vivo; la pública se sube con el token del negocio; la privada se guarda cifrada con el
  mismo `Encryptor` (Fernet + `key_id`) que `oauth_credentials`, en una tabla nueva
  `whatsapp_flow_keys` (`tenant_id`, `phone_number_row_id`, `public_key_pem`, `ciphertext`,
  `key_id`, `meta_signature_status`, `rotated_at`), con RLS, `ciphertext` legible **solo** por
  `qualify_credential` (como 0002). Nunca en `.env`: con N negocios serían N secretos a mano.
- Rotación: generar par nuevo → subir → guardar; la vieja queda 24 h para peticiones en vuelo
  (Meta reintenta con la nueva tras un 421). Las alertas `public-key-*` del webhook `flows` hoy
  solo se loguean: pasan a disparar la re-subida automática (idempotente) y un aviso al operador.
- **Rotar a mano (E-7):** `just wa-flow-create --tenant <uuid> [--phone <id>] --rotate-key
  [--dry-run]` genera y sube otra clave (la anterior sirve 24 h) y muestra el estado de la firma
  según Meta; nunca imprime claves.
- **Claves privadas vencidas (E-7): aceptado para el lanzamiento.** La fila queda cifrada, sin
  usarse, hasta el siguiente `ensure_key` o `rotate_key` del número.
- **Construido en E-2 (m-25379652):** `whatsapp/flow_keys.py` + migración 0204. El orden real es
  generar → **guardar** → subir → activar: si el proceso se cae entre medio, Meta nunca queda con una
  clave que Qualify no tiene, y la siguiente llamada termina la subida pendiente. Las alertas las
  procesa el worker del webhook, una subida por evento; como la alerta nombra el Flow y no el número,
  se re-sube la clave de todos los números de esa WABA que tengan una, negocio por negocio cuando
  varios la comparten. Una clave privada vencida se borra en el siguiente `ensure_key` o `rotate_key`
  de ese número, así que puede vivir más de 24 h (ya sin usarse) hasta entonces (aceptado en E-7).
  **Al re-registrar un número hay que rotar** (`rotate_key`): Meta exige subir la clave otra vez y
  `ensure_key` no vuelve a subir una que ya consta como subida. El aviso al operador es de
  E-6 (§3.6). **Sin verificar en vivo** (E-0): la forma del `GET` (el ejemplo de Meta no es JSON válido)
  y los nombres del error en el webhook, que la documentación escribe de tres maneras
  (`PUBLIC_KEY_MISSING`, `public-key-missing`, `public-key-signiture-verification`); se aceptan todas.

### 3.5 Stock y precios

- **Fuente de verdad: `brand_products` de Qualify** (la Galería). Columna nueva `stock_qty integer
  NULL` (NULL = «no llevo stock», el producto siempre se ofrece) con `CHECK (stock_qty >= 0)`.
  Sin sistema externo de inventario por ahora; si un negocio tiene uno, es un conector futuro que
  escribe en esta columna.
- El endpoint muestra solo productos activos y con stock (o sin control), con su precio
  (`price_amount`, `price_currency`), y limita la cantidad máxima al stock. El pedido llega
  **vinculado** (`product_id` real, `unit_price`, `total` calculado) — como el del carrito.
- **Cuándo se descuenta (decisión del fundador, §6 D2).** Decidido: **al confirmar el dueño**
  el pedido (asistido), con `UPDATE … SET stock_qty = stock_qty - :n WHERE id = :id AND stock_qty >= :n`
  e idempotencia por `source_message_id`. Si no alcanza, el dueño lo ve antes de confirmar. Es lo
  que hace una pyme hoy y evita reservas que caducan.
- **Precio:** el precio de la respuesta se **re-valida en el webhook** contra la Galería; si cambió
  entre que el cliente abrió y envió, el pedido queda con `price_mismatch` (ya existe para el
  carrito) y el dueño decide.
- **Cómo quedó hecho (E-5, m-25379654).**
  - *Vínculo.* El webhook busca el `product_id` de la respuesta solo entre los productos de la marca
    del número. Si lo encuentra, la línea lleva el nombre de la Galería, el precio que vio el
    cliente y el total; si ese precio o su moneda no son los de la Galería en ese momento, queda
    `price_mismatch`. Si no lo encuentra (borrado, de otro negocio, alterado), el pedido se guarda
    igual, legible y sin vincular, como el del formulario fijo.
  - *Confirmar.* Antes no existía: la tarjeta solo tenía «Pedido listo», que es un mensaje al
    cliente. Ahora tiene **«Confirmar pedido»**, para los pedidos con algún producto de la Galería
    que llegan del formulario en vivo **y del carrito** (mismo camino). Los del menú y los del
    formulario fijo no cambian. Confirmar no le envía nada al cliente. El pedido lleva la marca
    `confirmable` desde que se guarda: un carrito guardado antes de esta versión no la tiene y no se
    puede confirmar, porque quizá se entregó hace semanas.
  - *Una sola vez.* `whatsapp/order_confirm.py` baja `brand_products.stock_qty` y escribe la marca
    `_order.owner_confirmed` (cuándo, quién, cuánto se restó) en una transacción, con la fila de la
    conversación bloqueada: el mismo candado que toma el webhook. Sin tabla ni migración.
  - *Lo que vio el dueño es lo que pasa.* Al tocar viaja lo que había en pantalla; si el pedido fue
    reemplazado o el stock cambió de forma que altera el aviso, no se toca nada y se le pide
    revisar otra vez, junto al botón. Un pedido archivado sin confirmar ya no se puede confirmar: en
    «pedidos anteriores» dice que no se restó, si algún producto lleva la cuenta.
  - *Si no alcanza.* El dueño puede confirmar igual: el producto queda en **0**, nunca en negativo, y
    la tarjeta lo dice antes. Un producto sin control de stock no se toca; uno borrado se avisa y
    no se resta. Con varias líneas, se aplican todas o ninguna.
  - *El editor de la Galería no borra un descuento.* Al cambiar «Disponibles», el editor manda el
    número que mostraba y el nuevo (`update_product(stock_change=(visto, nuevo))`, la única puerta que
    escribe esa columna a mano). Solo se guarda si el visto sigue siendo el actual; si no, no se
    guarda nada, se conserva lo que escribió y se le dice cuántos hay ahora. El siguiente guardado se
    compara con ese número.
  - *Límite.* Confirmar no se deshace: si el pedido se cae, el dueño corrige «Disponibles» en el
    catálogo.
- **Caché:** no hace falta. Un negocio tiene decenas de productos; la lectura es un índice por
  `brand_id`. Si un día pesa, caché en memoria de 30 s por marca, nunca Redis para esto.

### 3.6 Si el endpoint falla

- Cada negocio con modo en vivo **mantiene publicado también su formulario sin endpoint** (el
  de §1). `find_order_flow` prefiere el `live` y cae al `none` cuando el `live` está `BLOCKED`,
  está `THROTTLED` y el fijo no, o sus preguntas ya no son las del fijo (E-4, §3.3). El cliente siempre puede
  pedir; sin stock, como hoy.
- Las alertas `ENDPOINT_*` dejan de ser solo log: se guardan y, al cruzar el 10 %, avisan al
  operador por el canal de devops de Lark (`DEVOPS_WEBHOOK_URL`, ya existe) y al dueño con el aviso
  de «formulario limitado» que ya existe.
- **Construido en E-6 (m-25379655):** `whatsapp/flow_alerts.py` + migración 0212
  (`whatsapp_flow_alerts`, una fila por evento; el negocio es el dueño del Flow que nombra la alerta).

  | Alerta | Solo se guarda | Avisa al operador | Aviso al dueño |
  |---|---|---|---|
  | `ENDPOINT_ERROR_RATE` | 5 % | ≥ 10 %, y otra vez ≥ 50 % | ≥ 10 % |
  | `ENDPOINT_AVAILABILITY` | — | < 90 % (más del 10 % falla) | sí |
  | `ENDPOINT_LATENCY` (p90) | 1 s | ≥ 5 s, y otra vez ≥ 7 s (Meta corta a los 10 s) | no: es lento, pero funciona |
  | Clave pública (`public-key-*`) | — | siempre, y dice si se pudo volver a subir | no |

  - **Operador:** `support.webhook.production_channel` (`QUALIFY_DEVOPS_WEBHOOK_URL`; si falta,
    `QUALIFY_SUPPORT_WEBHOOK_URL`; sin ninguna, solo log). Un mismo Flow y tipo de alerta no se repite
    en 6 h salvo que empeore; si entre medio bajó del nivel que avisa (10 %, 5 s, o disponibilidad
    de nuevo sobre 90 %), es un incidente nuevo y avisa otra vez. Se envía después de guardar, fuera
    de la transacción, con 10 s de tope; si Lark falla, no se intenta con otra alerta por 30 s, la
    cola del webhook reintenta (6 intentos en unas 15 h) y la alerta ya quedó guardada. Si se
    recuperó antes de poder avisar, no se avisa. El negocio va con su id: el rol del webhook no lee
    nombres.
  - **Dueño:** no es un mensaje, es la línea del paso «Formulario de pedido» del editor del menú. El
    texto de «limitado» habla de 10 clientes por hora y a esta altura no es cierto, así que lleva uno
    propio, que gana al de «limitado» (el de bloqueado gana a los dos). Se quita cuando Meta avisa
    que bajó de ese umbral o de uno menor (bajar de 50 % no quita el de 10 %), o a las 24 h si ese
    aviso no llega.
  - **La cola descartaba el segundo incidente:** un evento `flows` no trae fecha y se comparaba solo por
    su contenido, así que otra caída (o bloqueo) con los mismos números en 29 días se ignoraba. Ahora
    su huella incluye `entry[].time`. Esa fecha es la del envío, y Meta reintenta hasta 36 h: un
    bloqueo viejo puede llegar al final con la fecha más nueva. Por eso el estado del
    evento se guarda enseguida y se compara con el que Meta informa (`GET /{FLOW_ID}`): si no coincide
    o no se puede leer, la cola reintenta en cerca de 1 min y desde ahí solo se guarda lo que Meta
    informe. Un bloqueo real se ve al instante; uno viejo reenviado puede verse cerca de un minuto
    (más, si Meta no se puede leer). Si nunca se pudo leer, o ninguna conexión de la WABA tiene
    credencial, el estado queda como estaba guardado.
  - **Límite aceptado:** para las alertas no hay un estado que leer, así que una alerta que Meta
    reenvía después de la recuperación parece un incidente nuevo: un mensaje de más, y el aviso al
    dueño hasta 24 h.
  - `CLIENT_ERROR_RATE` sin error de clave sigue siendo solo log; su recuperación se guarda sin avisar,
    para cerrar un problema de clave. **Sin verificar en vivo** (E-0): los
    nombres y unidades (`error_rate` y `availability` en %, `p90_latency` y su `threshold` en ms),
    `alert_state` `DEACTIVATED` al recuperarse y `entry[].time`. Una alerta sin número legible avisa.
- Error de lectura en la base → respuesta con `error_message` («No pudimos cargar los productos,
  intenta de nuevo en un momento») en vez de un 500, para no sumar al error rate del cliente.

### 3.7 Costo y escala

- Un pedido ≈ 3-5 peticiones (`INIT`, 1-3 `data_exchange`, más pings de Meta). Con 100 pedidos
  al día por negocio → ~500 peticiones/día → ~15.000/mes por negocio; 25 negocios ≈ 375.000/mes,
  ≈ 0,15 peticiones/s promedio. `[H]` (volumen supuesto).
- Costo incremental por negocio/mes: **≈ US$0** en infraestructura (mismo VPS, mismo Postgres);
  filas nuevas: una por número en `whatsapp_flow_keys`, ninguna por petición (no se guardan las
  peticiones, solo métricas en log). `[H]` sobre el volumen, `[V]` sobre la arquitectura.
- Mensajes: el Flow se cobra como cualquier mensaje de WhatsApp (dentro de la ventana de servicio
  no hay cargo; la plantilla con botón FLOW se cobra por su categoría). Sin cambio frente a hoy.
- Ningún pago a terceros nuevo; Actions: sin minutos nuevos más allá de los PRs.

## 4. Historias en orden de dependencias (con ticket, épica m-25362551)

Detalle y criterios de aceptación: `backlog-modulo-whatsapp.md` WA-22. F-5 (editor A) se eliminó
por D1 y quedó dentro de F-6.

| # | Ticket | Historia | Agente | Tamaño | Depende de |
|---|---|---|---|---|---|
| F-1 | m-25379644 | Spec de formulario y compilador | backend-engineer | M | — |
| F-2 | m-25379645 | Comando `just wa-flow-create` (+ columnas `spec`, `spec_hash`, `replaced_by_flow_id`, `endpoint_mode`) | backend-engineer | M | F-1 |
| F-3 | m-25379646 | Parser guiado por la spec | backend-engineer | M | F-1 |
| F-4 | m-25379647 | Reemplazo y depreciación segura | backend-engineer | S | F-2 |
| F-7 | m-25379648 | Errores de Meta en español; límites verificados en vivo | backend-engineer | S | F-1 |
| F-6 | m-25379649 | Editor por paleta de campos (incluye lo que era F-5: textos, vista previa, publicar) | reflex-ui-engineer (+ ux-designer; backend del borrador) | L | F-2, F-3, F-7 |
| E-0 | m-25379650 | Prueba viva del endpoint | backend-engineer | S | — |
| E-1 | m-25379651 | Stock en el catálogo (`brand_products.stock_qty`) | creative-engineer + reflex-ui-engineer | S | — |
| E-2 | m-25379652 | Claves por número | backend-engineer | M | E-0 |
| E-3 | m-25362560 | Endpoint `data_exchange` en el `api` | backend-engineer | L | E-1, E-2, F-1 |
| E-4 | m-25379653 | Flow en vivo y respaldo | backend-engineer | M | E-3, F-2 |
| E-5 | m-25379654 | Pedido vinculado y descuento de stock al confirmar | backend-engineer + reflex-ui-engineer | M | E-4, E-1 |
| E-6 | m-25379655 | Alertas del endpoint | backend-engineer | S | E-4 |
| E-7 | m-25379656 | Revisión de seguridad; bloquea activar a clientes | principal-architect | S | E-3, E-2 |

Camino mínimo a producción: F-1 → F-2 → F-3 (formulario fijo en vivo para Bianki) → F-7 → F-6,
y en paralelo E-0/E-1 → E-2 → E-3 → E-4 → E-5 → E-7. F-4 y E-6 pueden ir al final.

Negocios fuera del portafolio de Qualify (WABA ajena): subir la clave exige Advanced Access de
`whatsapp_business_messaging`, atado al Tech Provider (m-24789561). Bianki está en la WABA propia y
no lo necesita.

## 5. Registro ADR propuesto

| # | Decisión | Alternativa descartada | Razón | La reabre | Estado |
|---|---|---|---|---|---|
| ADR (Flows en producción) | Formulario por spec con paleta cerrada (B desde el inicio, D1), spec guardada por Flow; endpoint de Flows como ruta del `api`; claves RSA por número en la puerta de credenciales; stock en `brand_products.stock_qty`, descontado al confirmar el dueño; Flow fijo como respaldo | JSON libre (C); servicio aparte desde el día 1; un par de claves global en `.env`; reserva de stock al abrir el formulario | El parser necesita claves conocidas; cero runtime nuevo; Meta recomienda clave por cuenta; asistido, sin reservas que caducan | p90 > 500 ms o alerta de latencia (→ contenedor aparte, misma imagen); sobreventa real reportada por un negocio (→ reservar al enviar); un negocio con inventario externo (→ conector) | `[DECIDIDO 2026-12-21]`; ADR formal pendiente del arquitecto |

## 6. Decisiones del fundador

| # | Pregunta | Opciones | Recomendación | Decisión (2026-12-21) | ¿Se deshace? |
|---|---|---|---|---|---|
| D1 | ¿Cuánto diseña el dueño? | A. Interruptores y textos · B. Paleta de campos con significado · C. JSON libre | **A ya, B después** (C nunca para dueños) | `[DECIDIDO]` **B desde el inicio** | Sí: B extiende A sin migrar pedidos |
| D2 | ¿Cuándo baja el stock? | 1. Al confirmar el dueño · 2. Al enviar el cliente el formulario · 3. Reserva al abrir, con caducidad | **1** (asistido; sin reservas que caducan; riesgo: dos clientes piden el último a la vez y el dueño lo ve al confirmar) | `[DECIDIDO]` **1** | Sí, es código |
| D3 | ¿Dónde vive el endpoint? | 1. Ruta en el `api` actual · 2. Contenedor `flows-api` con la misma imagen desde el día 1 | **1**, con el umbral de §3.2 para pasar a 2 | `[DECIDIDO]` **1** | Sí, en un PR de compose |
| D4 | ¿Quién es la fuente del stock? | 1. La Galería de Qualify · 2. Inventario externo del negocio (conector) | **1** ahora; 2 cuando un negocio lo pida | `[DECIDIDO]` **1** | Sí |
