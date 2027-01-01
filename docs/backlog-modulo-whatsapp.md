# Backlog — Módulo WhatsApp (Cloud API): plan de ejecución

**Fecha:** 2026-10-14 · **Estado:** `[EJECUTADO 2026-10-14 — 16 de 17 historias en main; WA-13 pendiente solo de operación]`

> **Corrección 2026-10-24 (m-24849204, m-24789629):** el fundador aclaró que **la integración con Baileys nunca existió**. La gate D1 (número nuevo / migrar / coexistencia) no aplica y no hay bot que apagar. El número +58 424-8837639 es el del negocio y está en la Cloud API desde el 2026-10-16. Lo que queda de WA-13 es operación: alta en Qualify, perfil y primera conversación real. El plan padre §4 se conserva como registro histórico.
**Plan padre:** [plan-modulo-whatsapp-cloud-api.md](plan-modulo-whatsapp-cloud-api.md) (contexto, permisos de Meta, arquitectura, decisiones). Este documento lo ordena en **entregas que Bianki usa** y le da a cada historia su contrato técnico sobre el código que existe hoy.
**Hecho antes de este backlog:** WA-00 parcial (D3 y D4 aplicados de facto), WA-01 (caso de uso WhatsApp, WABA de prueba `2338576026889338`, número de prueba `1393787420477981`, Paso 1 del panel completado), WA-03 (receptor `/api/whatsapp/webhook` grabando en el intake de QUA-147; PRs #123 y #125).
**Linear:** proyecto «Módulo WhatsApp (Cloud API)», un hito por entrega. El autoservicio para tenants ajenos es [QUA-203](https://linear.app/qualify-market/issue/QUA-203), fuera de estas entregas.

## Estado de ejecución (cierre 2026-10-14)

Todo lo de abajo está en `main`, mergeado por `just merge` con CI verde. Suite medida sobre el `main` final (`68e165a`): **4467 tests offline** y **693 contra Postgres**, lint limpio; migraciones `0057`…`0061` aplicadas en la base local.

| Historia | Linear | PR | Qué quedó |
|---|---|---|---|
| WA-03 receptor de webhook | — | #123, #125 | `/api/whatsapp/webhook` graba en el intake de QUA-147 |
| WA-04 esquema | QUA-204 | #129 | `0057`: números, estado del hilo, cola de salida, canal `whatsapp` |
| WA-05 alta administrativa | QUA-205 | #131 | `just whatsapp-connect`, capacidades de WhatsApp, tarjeta en `/connections` |
| WA-06 cliente Graph | QUA-206 | #127 | mensajes, media, perfil, atajos, QR |
| WA-07 entrada | QUA-207 | #130 | handler por `(object, field)`, hilos y mensajes por `wamid`, menú en producción |
| WA-08 salida | QUA-208 | #133 | ventana de 24 h, cola con reintentos y ritmo, `whatsapp-worker` |
| WA-10 API de chats | QUA-209 | #134 | hilos, mensajes, responder, asignar, tomar el control |
| WA-11 pestaña Chats | QUA-210 | #140, #144 | atención desde el computador, tarjeta de pedido, media entrante |
| WA-12 Conexión/Perfil/QR | QUA-211 | #136, #144 | página `/whatsapp`, foto de perfil con subida reanudable |
| WA-13 número real | m-24789629 | — | pendiente de operación (ver runbook abajo) |
| WA-14 motor de menús | QUA-213 | #128, #132 | motor determinista puro + `0058` versiones de menú |
| WA-15 pedido desde catálogo | QUA-214 | #135 | `0059`, catálogo real, pedido estructurado para la persona |
| WA-16 editor de menús | QUA-215 | #141 | formulario, vista previa con el catálogo, versiones, publicación |
| WA-17 métricas | QUA-216 | #137, #143 | conversaciones por entrada, pedidos, traspasos, primera respuesta |
| WA-18/19/20 plantillas, opt-ins, campañas | QUA-217…219 | #139, #143 | `0060`, servicios, handler de estado de plantillas, baja por STOP, pestañas |
| WA-21 analítica | QUA-220 | #137, #143 | envíos y costo por categoría desde Meta |
| Huecos de backend | — | #142 | `0061` media entrante, baja tardía, foto de perfil, QR con imagen |
| Arreglo de dependencias | — | #138 | `greenlet` en el grupo `crm` (Reflex no arrancaba tras Dependabot) |

### Pendiente fuera del código

1. **WA-13** (abajo): el número real ya está en la Cloud API y el webhook verificado (2026-10-16); falta el alta en Qualify (`just whatsapp-connect` en producción), el perfil de empresa y la primera conversación real.
2. **Tarifas reales.** `qualify_api/whatsapp/pricing.py` lleva `[RATE CARD PENDING]`; el costo estimado de campañas no es real hasta cargar el rate card vigente de Meta.
3. **Consentimiento del formulario de leads.** Importar leads como opt-ins solo es válido si el texto de consentimiento cubre recibir mensajes de WhatsApp del negocio.
4. **Método de pago en la WABA** para enviar plantillas (crearlas no lo necesita).
5. **Nada se ha probado contra Meta en vivo** salvo el webhook de estado del 2026-10-14: envío, media, plantillas, analítica y subida de foto se apoyan en la documentación. La primera semana con el número real es la verificación.
6. **Conocidos y aceptados:** el nombre real de un documento entrante no se guarda (el enlace dice «Descargar PDF»); el editor ordena los pasos por flujo porque Postgres no conserva el orden de claves; la pantalla de Chats identifica a quien responde por su email porque la sesión no guarda el id de usuario.

### Datos de prueba que dejaron los agentes en la base local `qualify`

Ninguno tiene credenciales reales; todos usan un token basura. **No correr `just whatsapp-worker` sobre ellos.** Borrarlos requiere el rol `qualify_owner` (las otras no tienen DELETE).

| Tenant | Id | Lo que contiene |
|---|---|---|
| E2E · WA-11 Chats | `f9a20d9f-74fe-4cf2-ba3f-3ed2f3df8b58` | 5 hilos, ~77 mensajes (3 con media), 3 envíos `pending` en la cola |
| E2E · WA-16 Menú | `ec5d413c-e075-4c86-8d82-f2a2490c3d27` | 4 productos, menú con 2 versiones publicado |
| E2E · WA-18 Marketing | `51c34a1b-0aac-4f4d-bfae-b2aa39e6cc66` | 3 plantillas, 5 opt-ins, 2 campañas (envíos diferidos un año) |
| E2E · WA-12 Shell | `0be037d6-…` | 2 números de prueba |
| E2E · WA-12 Preview | `35143be5-…` | tenant huérfano de un primer intento, 2 números |


---

## 0. La prioridad que ordena todo (D5)

Para un local de comida rápida lo que mueve dinero es **el pedido**; el 80 % de los chats son cuatro preguntas repetidas y la quinta es la venta. De ahí el orden:

| Entrega | Qué puede hacer Bianki al terminarla | Historias | Bianki atiende solo con Qualify |
|---|---|---|---|
| **1. Cimientos** | El número está conectado a Qualify; cada mensaje entrante queda en `threads`/`messages`; Qualify puede enviar texto, media y botones dentro de la ventana de 24 h | WA-04 · WA-05 · WA-06 · WA-07 · WA-08 | no |
| **2. Chats** | Una persona atiende desde el computador: lista de conversaciones, hilo, responder, asignar, "pedido listo"; perfil del negocio y QR por canal; el número real de Bianki en la API | WA-10 · WA-11 · WA-12 · WA-13 | **sí** (paridad mínima: atender) |
| **3. Menú que toma el pedido** | Bienvenida, atajos, menú de productos desde el catálogo, pedido estructurado que pasa a una persona; editor de menús; métricas por entrada | WA-14 · WA-15 · WA-16 · WA-17 | **sí, del todo** (menú + pedido) |
| **4. Volver a vender** | Plantillas, opt-ins, campañas con costo visible, analítica | WA-18 · WA-19 · WA-20 · WA-21 | — |
| **5. Pedido en un formulario (actual, desde 2026-12-18)** | El cliente arma su pedido en un formulario dentro de WhatsApp y llega completo al chat; desde 2026-12-21 el dueño diseña el formulario y ve precios y stock en vivo | WA-22, WA-22b | — |
| 6. Después | Flows con endpoint (parking-lot), catálogo nativo con carrito, llamadas, autoservicio multi-tenant (QUA-203) | WA-23 · WA-24 | — |

**Gates de decisión:** D1 no aplica (corrección 2026-10-24: no hubo Baileys). D2 (menús deterministas bajo ADR 21) se toma como **sí** porque el fundador pidió implementar el módulo entero; queda escrito en el plan §9.1 como aplicado salvo objeción.

---

## 1. Reglas que aplican a todas las historias

- **Tenant por `phone_number_id`, nunca por payload.** El worker resuelve `social_connections` por `(platform='whatsapp', external_account_id=phone_number_id)`; un número sin conexión es `orphan` y no se asocia a nadie.
- **Idempotencia por `wamid`.** `messages.external_message_id` ya es `UNIQUE (connection_id, external_message_id)`; el intake de QUA-147 ya deduplica entregas. Nada se reenvía dos veces por un reintento.
- **Ventana de 24 h como política, no como reloj.** `threads.last_inbound_at` manda; fuera de ventana solo plantillas. `whatsapp/window.py` es la única función que lo decide.
- **Nada de texto de usuario en logs.** Identificadores y enumeraciones (patrón `CommentsReadError` / `WAChangeSummary`).
- **Tokens:** el system user token entra una vez por `whatsapp.connect`, se cifra en `oauth_credentials` y solo `qualify_credential` lo lee; ningún módulo de WhatsApp ve el token (recibe un `AuthenticatedClient` del `CredentialResolver`).
- **RLS en toda tabla nueva** (política `NULLIF` de 0001, `test_rls_policy_shape.py` la verifica sola); grants mínimos por rol y documentados en el docstring de la migración.
- **Cada historia termina con tests offline** (contrato, fakes) **y, si toca esquema, `db`** (`just test-db`), y **`just migrate-down` limpio**.
- **UI:** `app_shell(page_header, page_body)`, tonos `ok/warn/error/info/neutral`, nunca un color Radix crudo (`docs/design-system.md` §9.1).

---

## 2. Entrega 1 — Cimientos

### WA-04 · Migración `0057_whatsapp` + espejos ORM

> **Renumeración 2026-10-14:** `0056` ya estaba tomada en `main` (`0056_support_requests`, QUA-202) cuando WA-04 se escribió. Números reales: WhatsApp **`0057`**, menús (WA-14) **`0058`**, permisos de catálogo del worker (WA-15) **`0059`**, plantillas/opt-ins/campañas (WA-18…20) **`0060`**, media entrante **`0061`**. El texto de abajo conserva los nombres lógicos.

**Qué crea**

| Tabla | Columnas clave | Grants |
|---|---|---|
| `whatsapp_phone_numbers` | `id`, `tenant_id`, `brand_id` (nullable), `connection_id` + FK compuesta `(connection_id, tenant_id) → social_connections` (R2), `waba_id`, `phone_number_id` **UNIQUE**, `display_phone_number`, `verified_name`, `name_status`, `quality_rating`, `messaging_limit_tier`, `platform_status`, `automation` jsonb (ice breakers/commands/bienvenida publicados), `last_synced_at`, `created_at` | `qualify_app`: SELECT, INSERT, UPDATE · `qualify_webhook_worker`: SELECT (`id, tenant_id, connection_id, phone_number_id`) · `qualify_admin`: SELECT |
| `whatsapp_thread_state` | `thread_id` PK + FK compuesta `(thread_id, tenant_id) → threads`, `menu_version_id` (nullable hasta 0058), `node_id`, `context` jsonb (pedido en curso), `automation_paused_at`, `paused_by_user_id`, `updated_at` | `qualify_app`: SELECT, INSERT, UPDATE · `qualify_webhook_worker`: SELECT, INSERT, UPDATE |
| `whatsapp_outbox` | `id`, `tenant_id`, `connection_id` (+ FK compuesta), `thread_id` (nullable), `kind` CHECK `('reply','automation','campaign_send')`, `payload` jsonb (cuerpo del `POST /messages` ya construido), `status` CHECK `('pending','sending','sent','failed','dead')`, `attempts`, `next_attempt_at`, `locked_by`, `locked_at`, `wamid`, `error_code`, `created_by_user_id` (nullable), `created_at`, `sent_at` | `qualify_app`: SELECT, INSERT, UPDATE · `qualify_webhook_worker`: INSERT |

**Qué cambia**

- `threads.channel` CHECK → `('comment','dm','whatsapp')`; `messages` gana `delivery_status` (`sent/delivered/read/failed`, nullable) y `delivery_error_code`; índice parcial `ix_message_outbound_pending` no hace falta (lo cubre el outbox).
- `social_connections.linked_page_id` → nullable + `CHECK ((platform = 'whatsapp') OR (linked_page_id IS NOT NULL))` (`ck_conn_linked_page_by_platform`). ADR 25 sigue intacto para Instagram: el `NOT NULL` pasa a ser condicional, no desaparece.
- `qualify_webhook_worker` gana SELECT/INSERT/UPDATE sobre `threads` y `messages` (hoy solo lee `social_connections`): es quien escribe el inbound. Documentado en el docstring igual que 0050 explica su BYPASSRLS.
- ORM: `qualify_api/whatsapp/models.py` (tres clases), `inbox/models.py` (CHECK + dos columnas), `connections/models.py` (`linked_page_id: str | None`), `connections/repository.py` (`GrantInput.linked_page_id: str | None`).

**Aceptación:** `just migrate` y `just migrate-down` limpios; `test_whatsapp_schema_db.py` pinta la tabla de permisos efectivos por rol (patrón `test_webhook_schema_db.py`); `test_rls_policy_shape.py` pasa sin tocarlo; suite offline verde.

### WA-05 · Alta administrativa de la conexión + tarjeta en `/connections`

- `python -m qualify_api.whatsapp.connect --tenant <uuid> --brand <uuid> --waba-id <id> --phone-number-id <id>` (`just whatsapp-connect`). Lee `QUALIFY_WA_SYSTEM_USER_TOKEN` del entorno **solo en este proceso**; nunca lo imprime.
- Verifica antes de escribir: `GET /debug_token` (scopes contienen `whatsapp_business_messaging` y `whatsapp_business_management`, `is_valid`) y `GET /{phone_number_id}?fields=verified_name,display_phone_number,quality_rating,messaging_limit_tier,name_status,status`. Si algo falla, no crea nada (**V-WA-1** queda cerrada con este comando en Development Mode).
- Persiste por `PostgresConnectionRepository.persist_grant(GrantInput(platform='whatsapp', account_type='waba_phone_number', external_account_id=phone_number_id, external_username=display_phone_number, linked_page_id=None, granted_scopes=<debug_token>, token_type='system_user', expires_at=None, …))` → `social_connections` + `oauth_credentials` cifrado + evento; FSM `pending → active` con `VERIFY_OK`; fila en `whatsapp_phone_numbers`. Idempotente: segunda ejecución rota la credencial (versión +1) y refresca metadatos.
- `permission_capability.py`: `ScopeKey.WA_MESSAGING` / `WA_MANAGEMENT` → capacidades `WA_SEND`, `WA_TEMPLATES`, `WA_AUTOMATION`; `check_connection_health` funciona igual (mismo `/debug_token`).
- `/connections`: `platform_badge('whatsapp')`, etiqueta = número visible + nombre verificado, "Verificar ahora" operativo. Sin botón de conectar (QUA-203).

**Aceptación:** el comando contra el número de prueba deja la tarjeta `active` en `/connections`; `test_whatsapp_connect.py` con doble de Graph (sin red) cubre éxito, token sin scopes, número ajeno, re-ejecución.

### WA-06 · Cliente Graph `whatsapp/client.py`

`WhatsAppClient` (Protocol) + `HttpWhatsAppClient(graph_client: AuthenticatedClient, graph_url)`, mismo molde que `publishing/client.py`:

| Método | Endpoint |
|---|---|
| `send_text`, `send_interactive_buttons` (≤3), `send_interactive_list`, `send_image/document/video` (por link o `media_id`), `send_template` | `POST /{PHONE_NUMBER_ID}/messages` |
| `mark_read`, `typing_indicator` | `POST /{PHONE_NUMBER_ID}/messages` (`status: read`, `typing_indicator`) |
| `upload_media`, `media_url`, `download_media` | `POST /{PHONE_NUMBER_ID}/media`, `GET /{MEDIA_ID}`, `GET <url>` |
| `get_phone_number` | `GET /{PHONE_NUMBER_ID}?fields=…` |
| `get_business_profile`, `update_business_profile` | `GET/POST /{PHONE_NUMBER_ID}/whatsapp_business_profile` |
| `set_conversational_automation`, `get_conversational_automation` | `POST /{PHONE_NUMBER_ID}/conversational_automation`, `GET …?fields=conversational_automation` |
| `create_qr_code`, `list_qr_codes`, `delete_qr_code` | `/{PHONE_NUMBER_ID}/message_qrdls` |

Errores: `WhatsAppApiError(status, code, subcode, error_data.details sin texto de usuario)`; 190/401 dispara `degrade_connection_on_auth_error`. Cada `_parse_*` es `[V]` contra fixtures grabadas del número de prueba (`packages/api/tests/fixtures/whatsapp/`).

**Aceptación:** tests con `httpx.MockTransport` por endpoint; un smoke manual `just whatsapp-smoke --tenant … --to <mi número>` envía texto + botones al destinatario de prueba y recibe el `wamid`.

### WA-07 · Handler de entrada en `webhooks.processor`

- El procesador pasa a despachar por **`(object, field)`** con retrocompatibilidad: `handlers` acepta claves `"whatsapp_business_account:messages"` y las antiguas de solo `field`. Sin esto, `messages` de WhatsApp colisionaría con el `messages` de Instagram DM.
- `qualify_api/whatsapp/handler.py` → `whatsapp_messages_handler(resolve, repo, client_factory, menu_engine)`:
  1. `wa_shapes.parse_whatsapp_notification` sobre el `value` del change (contrato → `dead(contract_violation)` si no cuadra).
  2. Resolver `phone_number_id` → `(tenant_id, connection_id)` (`whatsapp/resolve.py`, mismo molde que `mentions/resolve.py`; `orphan` si no hay conexión).
  3. `messages[]`: upsert `threads` (`channel='whatsapp'`, `external_thread_id=wa_id`, `last_inbound_at`, `last_message_at`) y `messages` (`direction='inbound'`, `external_message_id=wamid`, `text` o descriptor del tipo, `shape_version`, `raw_payload_r2_key=None` porque el crudo ya vive en `meta_webhook_deliveries`); media entrante: `media_id` + `mime` en `messages`, descarga diferida a WA-11.
  4. `statuses[]`: `UPDATE messages SET delivery_status, delivery_error_code WHERE external_message_id = wamid` (el outbound lo creó WA-08).
  5. `mark_read` del mensaje entrante; si el hilo no está pausado, invoca el motor de menús (WA-14; hasta entonces no hace nada) y encola en `whatsapp_outbox` lo que el motor devuelva.
  6. `Outcome(processed)`.
- Repositorio `whatsapp/repository.py` con la variante Postgres (sesiones `webhook_worker_session()`) y una en memoria para tests.

**Aceptación:** `test_whatsapp_handler.py` con la fixture viva (`status read`) y la sintética (texto + lista + imagen): hilos y mensajes exactos, segunda ejecución del mismo change no duplica, número desconocido → `orphan`; `test_webhook_processor.py` sigue verde con el despacho por `(object, field)`.

### WA-08 · Outbox y ventana de 24 h

- `whatsapp/window.py`: `window_state(last_inbound_at, now) -> OPEN(until)|CLOSED` (pura). `whatsapp/outbox.py`: `enqueue_reply(...)`, `OutboxSender.run_once()` que reclama `pending` (`FOR UPDATE SKIP LOCKED`, backoff `4^n` como pide Meta), construye el cliente con `CredentialResolver.client_for(connection_id, scheme='Bearer')`, envía, escribe `messages` (`direction='outbound'`, `wamid`) y marca `sent`; respeta el límite por par (1 mensaje / 6 s al mismo usuario) y rechaza texto libre fuera de ventana (`failed`, `error_code='window_closed'`) salvo `kind='campaign_send'`.
- CLI `python -m qualify_api.whatsapp.worker --tenant <uuid> [--once] [--interval 5]` (`just whatsapp-worker`), mismo molde y **misma advertencia** que `calendar-worker`: localmente siempre `--tenant`. En producción, servicio `whatsapp-worker` en `docker-compose.prod.yml` junto a `webhook-worker`.

**Aceptación:** tests del sender con cliente falso (envío, reintento, `dead`, ventana cerrada, pacing); E2E manual: un mensaje encolado llega al destinatario de prueba y su `delivered` vuelve por WA-07 al mismo `messages`.

---

## 3. Entrega 2 — Chats (atender en su mínimo)

### WA-10 · API HTTP de chats

`http/whatsapp_routes.py` gana, con `Principal` (C1): `GET /api/whatsapp/threads?connection_id=&status=` (último mensaje, no leídos, estado de ventana, asignado), `GET /api/whatsapp/threads/{id}/messages?before=`, `POST /api/whatsapp/threads/{id}/messages` (`text` | `image` | `buttons`) → `whatsapp_outbox` kind `reply` (409 si la ventana está cerrada, con `window_closed_at`), `POST …/assign`, `POST …/close`, `POST …/takeover` (pausa automatización) y `…/resume`. `GET /api/whatsapp/media/{message_id}` sirve media entrante vía R2 (descarga perezosa con el cliente, cache por `media_id`).

### WA-11 · Pantalla `/whatsapp` — pestaña Chats

`Qualify/whatsapp_page.py` + `whatsapp_state.py` + `whatsapp_vm.py` + `whatsapp_provider.py` (provider lee por `tenant_session`, mismo molde que `inbox_provider.py`). Lista de conversaciones (nombre/número, último mensaje, hora, badge de ventana `ok` abierta / `warn` cierra en < 1 h / `neutral` cerrada, asignado), hilo con burbujas y estados de entrega, compositor (texto, foto, 3 botones rápidos), acciones asignar / cerrar / "tomar el control". Refresco con el mismo temporizador de `/inbox` (45 s) más refresco al enviar. Entrada en el menú lateral: «WhatsApp», icono `message-circle`.

### WA-12 · Pestañas Conexión y Perfil + QR

Conexión: número, nombre verificado, `name_status`, calidad, nivel de mensajería, salud (`check_connection_health`), último webhook recibido, botón "Verificar ahora". Perfil: formulario del `whatsapp_business_profile` (descripción, dirección, email, web, categoría, foto vía `upload_media`). QR: lista y alta de códigos con texto prellenado por canal (mostrador, empaque, bio de Instagram), descarga del PNG que devuelve Meta y enlace `wa.me`; el texto prellenado es la clave de entrada que WA-17 mide.

### WA-13 · Número real de Bianki en Qualify y primera conversación real (m-24789629)

Todo el código que necesita ya está en `main`. Lo que falta son pasos de operación, en este orden:

1. ~~**Decidir D1**~~ **NO APLICA (2026-10-24):** nunca hubo integración con Baileys; el número del negocio se registró directo en la Cloud API.
2. ~~**Producción lista para webhooks**~~ **HECHO (verificado 2026-10-16):** callback `https://qualify.attitudefactory.co/api/whatsapp/webhook` guardado y verificado por Meta en el caso de uso WhatsApp de la app; suscritos `messages`, `account_alerts`, `account_review_update`, `account_update`, `calls`, `message_template_quality_update`, `message_template_status_update`, `phone_number_name_update`, `phone_number_quality_update`, `security`.
3. ~~**Paso 2 del panel**~~ **HECHO (verificado 2026-10-16):** WABA real «Bianki» (`2424476465026205`) bajo Qualify.co; número +58 424-8837639 (`phone_number_id` `1355617947639492`) conectado, calidad alta, nombre visible «Bianki» aprobado; pago y envío de prueba marcados como completados en la guía de Meta. Perfil de empresa por llenar en WhatsApp Manager → Números de teléfono → Perfil: dirección «Feria de Comida, Korner Club, Av. Los Agustinos, San Cristóbal, Táchira», web `https://bianki.com.ve`, horario lunes a domingo de 4 pm a 12 de la medianoche, categoría «Comida y comestibles», foto = isotipo del sello sobre rojo (fuera del repo, `Desktop/bianki_locales/whatsapp/`).
4. **Token de usuario de sistema** en Business Settings con `whatsapp_business_messaging`, `whatsapp_business_management` y `business_management`.
5. **Alta en Qualify**, en producción y con el token solo en el entorno de ese proceso:
   `QUALIFY_WA_SYSTEM_USER_TOKEN=… just whatsapp-connect --tenant <tenant de Bianki> --brand <marca Bianki> --waba-id <id> --phone-number-id <id>`
6. **Menú:** en `/whatsapp` → Menú, crear desde el ejemplo de comida rápida, ajustar y publicar.
7. **Humo:** escribir desde un teléfono propio, ver el menú, confirmar un pedido, responder desde Chats, comprobar las marcas de entrega.
8. ~~**Apagar Baileys**~~ **NO APLICA:** no existe. Sí comprobar que nadie del local siga atendiendo ese número desde la app de WhatsApp: al registrarlo en la API dejó de funcionar allí.

Criterio: el primer pedido real atendido desde `/whatsapp`. Cierra V-WA-3 (tiempo real de aprobación del nombre visible).

---

## 4. Entrega 3 — Menú que toma el pedido

### WA-14 · Modelo y motor de menús (`0058_whatsapp_menus`)

- Tablas `whatsapp_menus` (`tenant_id, phone_number_id, name, published_version_id`) y `whatsapp_menu_versions` (`menu_id, version, definition jsonb, published_at, published_by`), RLS, versiones inmutables.
- `whatsapp/menus/schema.py` (Pydantic): `MenuDefinition{entry: {on_first_message, keywords[], ice_breakers[≤4, ≤80], commands[≤30], welcome}, nodes: {id → Node}}`; `Node.kind ∈ text | buttons | list | products | order_summary | collect | handoff`; `options[{id, label, next}]`; validación de límites de Meta (3 botones, 10 filas, 24/20 caracteres).
- `whatsapp/menus/engine.py`, **puro**: `step(definition, state, inbound) -> (actions: list[OutboundMessage], next_state)`; `inbound` = texto, `button_reply.id`, `list_reply.id` o comando; `handoff` pausa el hilo; respuesta desconocida repite el nodo con ayuda; nunca llama a red ni a DB.
- `whatsapp_thread_state.menu_version_id` gana su FK.

**Aceptación:** tests tabla-dirigidos del motor (recorridos completos, entrada desconocida, handoff, reanudación), validación de límites.

### WA-15 · Pedido asistido desde el catálogo

- Nodo `products`: se construye desde `brand_products` activos (nombre, precio, categoría; 10 por sección, secciones por categoría); nodo `order_summary` acumula `context.order[]` (producto, cantidad), muestra total y botones «Confirmar / Agregar más / Cancelar»; `Confirmar` → `handoff` con el pedido estructurado guardado en `context` y un mensaje interno en el hilo (`direction='outbound'`, tipo `order_summary`, visible solo en Qualify) para que la persona vea el pedido completo arriba del chat.
- En Chats: tarjeta de pedido en la cabecera del hilo y respuesta rápida «Pedido listo» (texto dentro de ventana, gratis).

### WA-16 · Editor de menús y publicación al número

Pestaña Menú en `/whatsapp`: árbol de nodos (editar texto, opciones, destino), vista previa estilo teléfono, «Publicar versión» (crea `menu_version`, la activa y llama a `set_conversational_automation` con ice breakers, comandos y bienvenida para que lo que se ve en WhatsApp y lo que ejecuta Qualify sea el mismo dato), historial de versiones, interruptor «Pausar menú en este número».

### WA-17 · Entradas y métricas

Relación QR/enlace → `entry.keywords` (el texto prellenado) para que cada canal abra el nodo correcto; en Conexión, contadores por entrada (hilos abiertos por primer mensaje), pedidos confirmados por el menú, handoffs y tiempo medio hasta la primera respuesta humana. Sin tablas nuevas: consultas sobre `threads`/`messages`/`whatsapp_thread_state`.

---

## 5. Entrega 4 — Volver a vender

### WA-18 · Plantillas (`0060_whatsapp_templates_optins_campaigns`)
Espejo de las plantillas de la WABA (`name, language, category, status, quality, components jsonb, meta_template_id`), alta desde Qualify (`POST /{WABA_ID}/message_templates`), handler `whatsapp_business_account:message_template_status_update` en el procesador, pestaña Plantillas con `tone_badge` por estado. Requiere método de pago en la WABA para enviarlas (no para crearlas).

### WA-19 · Opt-ins (`0060`)
`whatsapp_opt_ins (tenant_id, brand_id, phone_e164, source, consent_text, proof, captured_at, revoked_at)`; fuentes: formulario de leads (ya guarda `whatsapp_phone` y `consent_text`), nodo `collect` del menú («¿Quieres recibir promos?» con botón), importación con evidencia; palabra «STOP»/«BAJA» entrante → `revoked_at`.

### WA-20 · Campañas (`0060`)
`whatsapp_campaigns` + `whatsapp_campaign_sends`; audiencia = opt-ins vigentes filtrados; envíos por `whatsapp_outbox` kind `campaign_send` con ritmo y límite de mensajería; `131049` → reintento ≥ 24 h; costo estimado por envío (`pricing.category` del status webhook lo confirma a posteriori); pestaña Campañas con resultado entregado/leído/fallido/costo.

### WA-21 · Analítica
`GET /{WABA_ID}?fields=analytics,conversation_analytics` en Conexión: mensajes por día, costo por categoría, comparado con lo que suma `whatsapp_campaign_sends`.

### WHATSAPP-2 (m-24848535) · Mensaje aprobado desde el chat vencido (`0087_whatsapp_template_reply`)
Épica UX m-24842956. Con el chat vencido (más de 24 h), la pestaña Chats muestra «Enviar un mensaje aprobado»; el dueño elige, ve la vista previa con los datos rellenados y lo envía con su toque. Nuevo kind de `whatsapp_outbox`, `template_reply` (solo plantilla, la ventana no aplica), con `request_key` único por tenant (un doble toque encola una sola vez), `template_id` (procedencia), `template_category` y `preview_text` (lo que queda como `messages.text`). Código: `qualify_api.whatsapp.template_reply`.

- **Permiso (decisión del fundador 2026-10-23, §2b-4):** quien escribió antes recibe solo plantillas de seguimiento (`utility`); las promociones (`marketing`) exigen opt-in explícito vigente. Se decide con una regla al enviar (no se guarda el origen): «escribió» = el hilo tiene un mensaje entrante; «explícito» = fila activa en `whatsapp_opt_ins`. El servidor rechaza la promoción sin permiso (`PromotionNeedsConsent`) y el sender vuelve a mirar el opt-in de una promoción al enviarla (un BAJA posterior la frena, `opted_out`).
- **«Pedirle que acepte»:** aparece solo si hay una plantilla de seguimiento aprobada cuyo nombre empieza por `pedir_permiso`. Crearla queda fuera de esta historia; registrar el «sí» como opt-in, también.
- **Plantillas que el chat no puede rellenar** (encabezado con imagen, video o documento; botón con enlace variable) no se listan.
- **Sin precio:** `pricing.py` sigue con valores de ejemplo y no tiene tarifa para Venezuela (+58) ni Uruguay (+598); el chat no muestra precio hasta tener la tabla real. Nada de esto se verificó en vivo contra Meta: el cuerpo de envío es el mismo `build_template_body` de las campañas.

### m-25460500 · Aviso cuando el negocio está cerrado (`0220_whatsapp_closed_notice`)
Si alguien escribe con el negocio cerrado, recibe primero el aviso del dueño con la próxima apertura («hoy a las 4 p. m.») y después la respuesta normal del menú. Texto fijo del dueño, sin IA. Apagado por defecto; se prende por número y necesita el horario del negocio ya guardado. Código: `qualify_api.whatsapp.closed_hours` (ajustes, vista previa y regla), `closed_texts` (textos nuestros) y `qualify_api.open_hours` (abierto o cerrado). La pantalla de Ajustes va aparte.

- **Cuándo sale:** cerrado a la hora del mensaje **y** al procesarlo; una sola vez por chat en cada cierre (`whatsapp_outbox.closed_since`, índice único), aunque el dueño cambie el horario en medio; también en chats pausados y sin menú publicado. No sale si una persona del equipo ya escribió en ese cierre, ni para un BAJA, una reacción o la prueba del formulario. Sin horario o sin zona horaria no se supone que está cerrado.
- **«No tomar pedidos» (opcional):** cerrado, el menú contesta preguntas, pero no abre, cambia ni confirma pedidos; el último cierre no cuenta en las 6 h de espera del carrito sin confirmar, así que sigue ahí al abrir; uno que ya había vencido al cerrar se borra como siempre. Un pedido que llega igual (carrito de WhatsApp o formulario) se guarda y pasa a una persona. Un pedido que ya se había confirmado antes del cierre puede terminar sus pasos dentro de las 6 h de siempre (el cierre sí cuenta): ese cliente lee «Puedes terminar el pedido que ya empezaste…» en lugar del aviso del dueño.
- **«Por responder»:** el aviso no cuenta como respuesta.
- **Textos:** cerrado, los textos propios de Qualify no prometen respuesta «en un momento»; los que escribió el dueño no se tocan.

---

## 6. Entrega 5 — Pedido en un formulario (actual)

### WA-22 · Flows sin endpoint
Épica [«WhatsApp Flows: el pedido de Bianki como formulario dentro de WhatsApp»](https://project.larksuite.com/5h2wsx/story/detail/25362551) (m-25362551). El dueño recibe el pedido completo en un solo mensaje, sin preguntar dato por dato, y su cliente lo arma sin salir de WhatsApp. El cliente llena un formulario nativo de WhatsApp (producto, cantidad, retiro o envío, notas) y la respuesta llega por el webhook `messages` como `nfm_reply`. **Primero: Flows sin endpoint** (pantallas fijas, construido: tabla de abajo). **Desde el 2026-12-21, producción completa** (formulario del dueño, precios y stock en vivo, con endpoint [m-25362560](https://project.larksuite.com/5h2wsx/issue/detail/25362560), antes en parking-lot): WA-22b. Requisitos de Meta: [plan §5.5](plan-modulo-whatsapp-cloud-api.md).

| Orden | Ticket | Qué entrega |
|---|---|---|
| 1 | [m-25362552](https://project.larksuite.com/5h2wsx/issue/detail/25362552) | Prueba a mano en la WABA de prueba y `nfm_reply` real como fixture |
| 2 | [m-25362553](https://project.larksuite.com/5h2wsx/issue/detail/25362553) | Tabla `whatsapp_flows` con RLS y su repositorio |
| 3 | [m-25362554](https://project.larksuite.com/5h2wsx/issue/detail/25362554) | Crear, publicar y enviar un Flow desde el cliente Graph, con `flow_token` firmado |
| 4 | [m-25362555](https://project.larksuite.com/5h2wsx/issue/detail/25362555) | La respuesta llega como pedido estructurado al chat (necesita el fixture de 1) |
| 5 | [m-25362556](https://project.larksuite.com/5h2wsx/issue/detail/25362556) | Paso «Formulario de pedido» en el editor de menús |
| 6 | [m-25362557](https://project.larksuite.com/5h2wsx/issue/detail/25362557) | Aviso al dueño si Meta frena o bloquea su formulario de pedido |
| 7 | [m-25362558](https://project.larksuite.com/5h2wsx/issue/detail/25362558) | Plantilla con botón de Flow, para mandarlo fuera de la ventana de 24 h |
| 8 | [m-25362559](https://project.larksuite.com/5h2wsx/issue/detail/25362559) | Este documento y el plan |

### WA-22b · Flows en producción: formulario del dueño, precios y stock en vivo

Decisión del fundador (2026-12-21): los Flows tienen que funcionar completos en producción. **D1** el dueño diseña su formulario con la paleta de campos desde el inicio (sin JSON libre; el «editor A» quedó dentro de F-6); **D2** el stock baja cuando el dueño confirma el pedido; **D3** el endpoint `data_exchange` vive en el servicio `api` actual; **D4** la fuente del stock es el catálogo de Qualify (`brand_products`), el conector a inventario externo queda para después. Diseño `[DECIDIDO]`: [diseno-whatsapp-flows-produccion.md](diseno-whatsapp-flows-produccion.md). Todas en la épica m-25362551.

| Orden | Historia | Ticket | Prioridad | Tamaño | Área | Depende de |
|---|---|---|---|---|---|---|
| 1 | F-1 · spec de formulario y compilador del Flow JSON | [m-25379644](https://project.larksuite.com/5h2wsx/issue/detail/25379644) | P1 | M | backend | — |
| 2 | F-2 · comando just wa-flow-create para publicar el formulario de un negocio | [m-25379645](https://project.larksuite.com/5h2wsx/issue/detail/25379645) | P1 | M | backend | F-1 ([m-25379644](https://project.larksuite.com/5h2wsx/issue/detail/25379644)) |
| 3 | F-3 · leer el pedido con la spec del Flow que respondió el cliente | [m-25379646](https://project.larksuite.com/5h2wsx/issue/detail/25379646) | P1 | M | backend | F-1 ([m-25379644](https://project.larksuite.com/5h2wsx/issue/detail/25379644)) |
| 4 | F-4 · depreciar el formulario reemplazado sin romper mensajes ni plantillas | [m-25379647](https://project.larksuite.com/5h2wsx/issue/detail/25379647) | P2 | S | backend | F-2 ([m-25379645](https://project.larksuite.com/5h2wsx/issue/detail/25379645)) |
| 5 | F-7 · errores de validación de Meta en español | [m-25379648](https://project.larksuite.com/5h2wsx/issue/detail/25379648) | P1 | S | backend | F-1 ([m-25379644](https://project.larksuite.com/5h2wsx/issue/detail/25379644)) |
| 6 | F-6 · el dueño arma su formulario de pedido con una paleta de campos | [m-25379649](https://project.larksuite.com/5h2wsx/issue/detail/25379649) | P1 | L | ui (+ ux; backend del borrador) | F-2 ([m-25379645](https://project.larksuite.com/5h2wsx/issue/detail/25379645)), F-3 ([m-25379646](https://project.larksuite.com/5h2wsx/issue/detail/25379646)), F-7 ([m-25379648](https://project.larksuite.com/5h2wsx/issue/detail/25379648)) |
| 7 | E-0 · prueba viva del endpoint de datos en la WABA de prueba | [m-25379650](https://project.larksuite.com/5h2wsx/issue/detail/25379650) | P2 | S | backend | — |
| 8 | E-1 · cantidad disponible por producto (stock opcional) | [m-25379651](https://project.larksuite.com/5h2wsx/issue/detail/25379651) | P2 | S | creative (catálogo) + ui | — |
| 9 | E-2 · claves de cifrado por número (generar, subir y rotar) | [m-25379652](https://project.larksuite.com/5h2wsx/issue/detail/25379652) | P2 | M | backend | E-0 ([m-25379650](https://project.larksuite.com/5h2wsx/issue/detail/25379650)) |
| 10 | E-3 · endpoint data_exchange con precios y stock en vivo | [m-25362560](https://project.larksuite.com/5h2wsx/issue/detail/25362560) | P2 | L | backend | E-1 ([m-25379651](https://project.larksuite.com/5h2wsx/issue/detail/25379651)), E-2 ([m-25379652](https://project.larksuite.com/5h2wsx/issue/detail/25379652)), F-1 ([m-25379644](https://project.larksuite.com/5h2wsx/issue/detail/25379644)) |
| 11 | E-4 · formulario en vivo con respaldo al formulario fijo | [m-25379653](https://project.larksuite.com/5h2wsx/issue/detail/25379653) | P2 | M | backend | E-3 ([m-25362560](https://project.larksuite.com/5h2wsx/issue/detail/25362560)), F-2 ([m-25379645](https://project.larksuite.com/5h2wsx/issue/detail/25379645)) |
| 12 | E-5 · pedido vinculado al catálogo y descuento de stock al confirmar | [m-25379654](https://project.larksuite.com/5h2wsx/issue/detail/25379654) | P2 | M | backend + ui | E-4 ([m-25379653](https://project.larksuite.com/5h2wsx/issue/detail/25379653)), E-1 ([m-25379651](https://project.larksuite.com/5h2wsx/issue/detail/25379651)) |
| 13 | E-6 · alertas del endpoint al operador y al dueño | [m-25379655](https://project.larksuite.com/5h2wsx/issue/detail/25379655) | P2 | S | backend | E-4 ([m-25379653](https://project.larksuite.com/5h2wsx/issue/detail/25379653)) |
| 14 | E-7 · revisión de seguridad del endpoint y las claves antes de activarlo | [m-25379656](https://project.larksuite.com/5h2wsx/issue/detail/25379656) | P2 | S | architect | E-3 ([m-25362560](https://project.larksuite.com/5h2wsx/issue/detail/25362560)), E-2 ([m-25379652](https://project.larksuite.com/5h2wsx/issue/detail/25379652)) |

Camino mínimo: F-1 → F-2 → F-3 (formulario fijo publicado para Bianki) → F-7 → F-6; en paralelo E-0 y E-1 → E-2 → E-3 → E-4 → E-5 → E-7. F-4 y E-6 al final. E-7 bloquea activar el modo en vivo a un cliente.

#### F-1 · spec de formulario y compilador del Flow JSON — [m-25379644](https://project.larksuite.com/5h2wsx/issue/detail/25379644)

**Historia.** Como dueño de un local de comida quiero que mi formulario de pedido se genere desde una lista de campos que Qualify entiende, para que el pedido siempre llegue legible.

**Criterios de aceptación**

- [ ] `compile(default_order_v1)` produce un Flow JSON equivalente al probado en vivo en m-25362552 (test contra fixture).
- [ ] Cada `kind` de la lista cerrada compila a un componente válido; un `kind` desconocido o una `key` puesta por el dueño se rechazan con error claro.
- [ ] `spec_hash` estable ante reordenar claves del JSON; cambia si cambia `pipeline_version`.
- [ ] `just ci-test` verde.

**Evidencia:** decisión del fundador 2026-12-21; diseño §1. **Fuera de alcance:** Crear o publicar en Meta (F-2 (m-25379645)), el modo en vivo con `data_exchange` (E-4 (m-25379653)), la pantalla del editor (F-6 (m-25379649)).

#### F-2 · comando just wa-flow-create para publicar el formulario de un negocio — [m-25379645](https://project.larksuite.com/5h2wsx/issue/detail/25379645)

**Historia.** Como equipo de Qualify quiero publicar el formulario de pedido de un negocio con un comando idempotente, para dar de alta a Bianki sin pasos a mano en Meta.

**Criterios de aceptación**

- [ ] Correr el comando dos veces con la misma spec no crea un segundo Flow en Meta (test con cliente Graph falso + la restricción única en la base).
- [ ] Sin número de WhatsApp sale con error y no crea nada; con varios números exige `--phone`.
- [ ] Con `validation_errors` sale con código ≠ 0, los imprime y no publica.
- [ ] `--dry-run` no llama a Meta.
- [ ] El paso «Formulario de pedido» muestra «Tu formulario está listo» cuando `find_order_flow` encuentra uno.
- [ ] Migración reversible, RLS intacto; `just ci-test` y `just test-db` verdes.
- [ ] Probado en la WABA de prueba con `--tenant` (el comando publica de verdad).

**Evidencia:** decisión del fundador 2026-12-21; diseño §1.. **Fuera de alcance:** Deprecar el Flow viejo (F-4 (m-25379647)), el editor del dueño (F-6 (m-25379649)), el modo en vivo (E-4 (m-25379653)).

#### F-3 · leer el pedido con la spec del Flow que respondió el cliente — [m-25379646](https://project.larksuite.com/5h2wsx/issue/detail/25379646)

**Historia.** Como dueño quiero que cada pedido del formulario llegue con todos los datos que pedí, con las etiquetas que yo escribí, aunque haya cambiado el formulario después.

**Criterios de aceptación**

- [ ] Regresión: la captura viva del PR #992 (`producto`, `cantidad`, `entrega`, `notas`) produce exactamente el mismo pedido que hoy.
- [ ] Una respuesta a un Flow viejo se interpreta con la spec vieja (test con dos specs).
- [ ] Un campo `extra_1` con etiqueta «Sabor de la salsa» aparece en la tarjeta como «Sabor de la salsa: …».
- [ ] Falta un obligatorio → texto crudo en el chat y paso a una persona; ningún pedido descartado.
- [ ] Aislamiento: la spec se lee con `tenant_session` del tenant del token; `just ci-test` verde.

**Evidencia:** decisión del fundador 2026-12-21; diseño §2.2.. **Fuera de alcance:** Vincular productos al catálogo y precios (E-5 (m-25379654)).

#### F-4 · depreciar el formulario reemplazado sin romper mensajes ni plantillas — [m-25379647](https://project.larksuite.com/5h2wsx/issue/detail/25379647)

**Historia.** Como dueño quiero cambiar mi formulario sin que los clientes que ya tienen el anterior en su chat vean un error.

**Criterios de aceptación**

- [ ] Un Flow reemplazado hace 6 días no se depreca; a los 7 sí (test con reloj fijo).
- [ ] Un Flow usado por una plantilla `APPROVED` no se depreca y el comando imprime el nombre de la plantilla.
- [ ] Correrlo dos veces no llama dos veces a Meta.
- [ ] `just ci-test` verde.

**Evidencia:** decisión del fundador 2026-12-21; diseño §1. **Fuera de alcance:** Recrear la plantilla automáticamente (sigue con aprobación de Meta y del dueño).

#### F-7 · errores de validación de Meta en español — [m-25379648](https://project.larksuite.com/5h2wsx/issue/detail/25379648)

**Historia.** Como dueño quiero entender qué arreglar si mi formulario no se pudo preparar, sin leer mensajes técnicos.

**Criterios de aceptación**

- [ ] Límites medidos en vivo (títulos, etiquetas, componentes por pantalla, opciones) anotados en `docs/diseno-whatsapp-flows-produccion.md` §2.3 con fecha.
- [ ] Un título de paso demasiado largo muestra exactamente: «No pudimos preparar tu formulario: el título del paso 2 es muy largo».
- [ ] Un error no conocido muestra exactamente: «Algo no cuadró al preparar tu formulario. Escríbenos y lo revisamos», con el botón «Pedir ayuda 1:1».
- [ ] Ningún código de Meta, id ni texto en inglés llega al dueño (test sobre el traductor).
- [ ] `just ci-test` verde.

**Evidencia:** decisión del fundador 2026-12-21; diseño §2.3. **Fuera de alcance:** La pantalla del editor (F-6 (m-25379649)), que consume este traductor.

#### F-6 · el dueño arma su formulario de pedido con una paleta de campos — [m-25379649](https://project.larksuite.com/5h2wsx/issue/detail/25379649)

**Historia.** Como dueña de un local de comida quiero armar mi formulario de pedido eligiendo los campos que necesito, probarlo en mi teléfono y publicarlo, para recibir los pedidos con los datos que de verdad uso.

**Criterios de aceptación**

- [ ] Arranca con el formulario estándar ya armado (producto, cantidad, retiro o envío, notas).
- [ ] Textos exactos: tras probar, «Te mandamos el formulario a tu WhatsApp para que lo pruebes.»; al publicar, «Publicamos tu formulario. Tus clientes ya lo ven en el menú.»; aviso fijo, «Tu formulario anterior sigue funcionando una semana para quien ya lo tenga en su chat.»
- [ ] Nada se publica sin que el dueño pulse «Publicar mi formulario» (asistido).
- [ ] Un error de Meta se muestra con el traductor de F-7.
- [ ] Un pedido hecho con el formulario nuevo llega a la tarjeta con las etiquetas que escribió el dueño (F-3 (m-25379646)), probado de punta a punta en la WABA de prueba.
- [ ] Aislamiento: un dueño no ve ni publica el formulario de otro negocio (test).
- [ ] Revisión UX local (`ux-designer`) antes del PR; `just ci-test` verde.

**Evidencia:** decisión del fundador 2026-12-21; diseño §2.1. **Fuera de alcance:** Flow JSON libre o el Builder de Meta para dueños (descartado, D1). · Campos con precios y stock en vivo (E-4 (m-25379653)).

#### E-0 · prueba viva del endpoint de datos en la WABA de prueba — [m-25379650](https://project.larksuite.com/5h2wsx/issue/detail/25379650)

**Tarea técnica.** El endpoint `data_exchange` está diseñado solo con la documentación de Meta. ADR 25: Meta se verifica en vivo. Quedan dudas sin verificar en `docs/diseno-whatsapp-flows-produccion.md` §3.1.

**Criterios de aceptación**

- [ ] Fixtures vivas de `ping`, `INIT` y `data_exchange` en el repo.
- [ ] Las cuatro dudas de §3.1 respondidas en el doc con la evidencia.
- [ ] `business_public_key_signature_status` = `VALID` leído en vivo.
- [ ] Nada se corre contra el número de un cliente.

**Evidencia:** decisión del fundador 2026-12-21; diseño §3.1.. **Fuera de alcance:** La ruta de producción (m-25362560) y la tabla de claves (E-2 (m-25379652)).

#### E-1 · cantidad disponible por producto (stock opcional) — [m-25379651](https://project.larksuite.com/5h2wsx/issue/detail/25379651)

**Historia.** Como dueño de un local de comida quiero anotar cuántas unidades me quedan de cada producto, para que el formulario de WhatsApp no ofrezca lo que se me acabó.

**Criterios de aceptación**

- [ ] Migración reversible per `qualify-migration`; RLS existente intacto.
- [ ] Un producto nuevo queda con `stock_qty` NULL; los existentes también.
- [ ] Guardar «Disponibles» vacío deja NULL; un número negativo muestra «Escribe un número igual o mayor que cero.» y no se guarda.
- [ ] Aislamiento: un negocio no lee ni cambia el stock de otro (test).
- [ ] `just ci-test` y `just test-db` verdes.

**Evidencia:** decisión del fundador 2026-12-21; diseño §3.5.. **Fuera de alcance:** Descontar al confirmar pedidos (E-5 (m-25379654)); conector a inventario externo (D4: más adelante, otra épica).

#### E-2 · claves de cifrado por número (generar, subir y rotar) — [m-25379652](https://project.larksuite.com/5h2wsx/issue/detail/25379652)

**Tarea técnica.** El endpoint en vivo exige una clave pública RSA 2048 por número subida a Meta y la privada en Qualify. Con N negocios no pueden ser secretos en `.env`. `docs/diseno-whatsapp-flows-produccion.md` §3.4.

**Criterios de aceptación**

- [ ] `qualify_app` no puede leer `ciphertext` (test de grants).
- [ ] Subir dos veces la misma clave no crea dos filas ni dos subidas.
- [ ] La alerta `public-key-missing` re-sube la clave una sola vez.
- [ ] La privada nunca aparece en logs (test).
- [ ] Migración reversible; `just ci-test` y `just test-db` verdes.

**Evidencia:** decisión del fundador 2026-12-21; diseño §3.4.. **Fuera de alcance:** Negocios con WABA ajena (Advanced Access, Tech Provider m-24789561).

#### E-3 · endpoint data_exchange con precios y stock en vivo — [m-25362560](https://project.larksuite.com/5h2wsx/issue/detail/25362560)

**Historia.** Como negocio quiero que el formulario muestre mis productos y precios actuales para que el cliente no pida algo agotado.

**Criterios de aceptación**

- [ ] Tests de cifrado y descifrado con las fixtures vivas de E-0.
- [ ] 432, 421 y 427 cubiertos por tests; una URL con otro tenant y un token válido → 427.
- [ ] Ningún `admin_session` en la ruta; lecturas bajo RLS.
- [ ] Health check de Meta en verde para un Flow con endpoint en la WABA de prueba.
- [ ] p90 de respuesta medido bajo 1 s.
- [ ] `just ci-test` verde.

**Evidencia:** decisión del fundador 2026-12-21; diseño §3.. **Fuera de alcance:** Compilar el Flow en vivo y el respaldo (E-4 (m-25379653)); descuento de stock (E-5 (m-25379654)); WABA ajena (Tech Provider m-24789561).

#### E-4 · formulario en vivo con respaldo al formulario fijo — [m-25379653](https://project.larksuite.com/5h2wsx/issue/detail/25379653)

**Historia.** Como cliente de Bianki quiero elegir de los productos que hay hoy, con su precio, y poder pedir igual si algo falla.

**Criterios de aceptación**

- [ ] El campo «Producto» del formulario en vivo muestra solo productos activos con stock (o sin control), con precio en la moneda del negocio, p. ej. «Arepa — $ 6.000».
- [ ] La cantidad máxima ofrecida no supera `stock_qty`.
- [ ] Con el en vivo `BLOCKED`, el menú manda el fijo (test).
- [ ] Probado de punta a punta en la WABA de prueba; `just ci-test` verde.

**Evidencia:** decisión del fundador 2026-12-21; diseño §3.3. **Fuera de alcance:** Descuento de stock y pedido vinculado (E-5 (m-25379654)).

#### E-5 · pedido vinculado al catálogo y descuento de stock al confirmar — [m-25379654](https://project.larksuite.com/5h2wsx/issue/detail/25379654)

**Historia.** Como dueño quiero que el pedido del formulario llegue con productos, precios y total, y que mi stock baje solo cuando yo lo confirmo.

**Criterios de aceptación**

- [ ] Confirmar dos veces el mismo pedido baja el stock una sola vez (test).
- [ ] Si no alcanza, la tarjeta muestra antes de confirmar: «No alcanza: quedan 2 de Arepa.» y el dueño decide.
- [ ] Con precio cambiado: «El precio de Arepa cambió desde que tu cliente abrió el formulario. Revísalo antes de confirmar.»
- [ ] Un pedido no confirmado no toca el stock.
- [ ] Aislamiento por tenant (test); `just ci-test` y `just test-db` verdes.

**Evidencia:** decisión del fundador 2026-12-21; diseño §3.5.. **Fuera de alcance:** Reservar stock al abrir o al enviar (descartado, D2); inventario externo (D4).

#### E-6 · alertas del endpoint al operador y al dueño — [m-25379655](https://project.larksuite.com/5h2wsx/issue/detail/25379655)

**Historia.** Como equipo de Qualify quiero enterarme antes de que Meta bloquee el formulario de un negocio.

**Criterios de aceptación**

- [ ] El mismo evento dos veces avisa una sola vez (test).
- [ ] Una alerta de 5 % se guarda sin avisar; una de 10 % avisa al operador y al dueño.
- [ ] `just ci-test` verde.

**Evidencia:** decisión del fundador 2026-12-21; diseño §3.6.. **Fuera de alcance:** Mover el endpoint a otro contenedor (se decide con el umbral de D3).

#### E-7 · revisión de seguridad del endpoint y las claves antes de activarlo — [m-25379656](https://project.larksuite.com/5h2wsx/issue/detail/25379656)

**Tarea técnica.** El endpoint recibe tráfico de Internet, descifra con claves privadas de cada negocio y lee el catálogo bajo RLS. No se activa a un cliente sin revisión. `docs/diseno-whatsapp-flows-produccion.md` §3.3, §3.4.

**Criterios de aceptación**

- [ ] Veredicto «sin hallazgos» o hallazgos corregidos antes de activar el modo en vivo a Bianki.
- [ ] Una URL con el tenant de otro negocio y un token válido responde 427 (test confirmado).

**Evidencia:** decisión del fundador 2026-12-21; diseño §3.3. **Fuera de alcance:** Pentest externo.


---

## 7. Entrega 6 — Después (no planificar todavía)

- **WA-23 Catálogo nativo**: sync `brand_products`/`product_media` → catálogo de Commerce Manager conectado a la WABA; mensajes multi-producto y mensaje de pedido (`order`) con carrito.
- **WA-24 Llamadas** (Calling API; exige límite ≥ 2.000).
- **QUA-203** autoservicio para tenants ajenos (Embedded Signup v4 + acceso avanzado). Ticket **m-24789620**, desde el 2026-11-13 en la épica «Meta App Review (permisos, videos y Tech Provider)» (m-24786384), junto al permiso de catálogos para negocios ajenos (**m-25026261**). Dónde vive cada activo de Meta en cada modelo y qué permisos exige: [arquitectura-meta-negocios-ajenos.md](arquitectura-meta-negocios-ajenos.md).

---

## 8. Orden de trabajo y dependencias

```
WA-04 ──► WA-05 ──► WA-06 ──► WA-07 ──► WA-08 ──► WA-10 ──► WA-11 ──► WA-13
                                  │                 └──► WA-12
                                  └──► WA-14 ──► WA-15 ──► WA-16 ──► WA-17
                                                   WA-18 ──► WA-19 ──► WA-20 ──► WA-21
```

Cada historia es un PR propio, mergeado por `just merge` con CI verde. Una historia no empieza hasta que la anterior de su fila esté en `main`. Las verificaciones empíricas del plan (§9.2) se cierran así: V-WA-1 en WA-05, V-WA-3 en WA-13; V-WA-2 (coexistencia) queda sin objeto.
