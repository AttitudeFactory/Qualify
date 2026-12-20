# Bot de Lark para crear tickets de Meegle

`[ENTREGADO EN CÓDIGO 2026-12-20 · m-25369456]` · Falta crear la app en Lark y poner las
variables (pasos de §3). Mientras falte una variable, el bot está apagado.

## 1. Qué hace

1. Alguien del equipo escribe al bot por mensaje directo, o lo menciona (@) en un grupo,
   contando el problema o lo que quiere.
2. Claude (`claude-sonnet-5-5`, prompt `lark-ticket.1`) redacta un Issue con el formato de
   [formato-tickets-meegle.md](formato-tickets-meegle.md): título `<Área>: <qué>`, tipo
   (Bug / Feature / Improvement / tarea técnica), etiquetas, prioridad P0–P3 (P2 por
   defecto), secciones en orden y criterios de aceptación siempre.
3. El bot responde en el hilo con una tarjeta: el borrador y dos botones, **Crear** y
   **Descartar**.
4. Solo **Crear** crea el Issue en el espacio Qualify (plantilla Default Issue `617474`),
   con **Reporter Herwin Rey** y sin responsable, así que queda en Backlog. La tarjeta
   cambia a «Ticket creado: m-<id>» con el enlace
   `https://project.larksuite.com/5h2wsx/issue/detail/<id>`.

No se edita el borrador campo por campo: si no sirve, se descarta y se escribe otro mensaje.

## 2. Cómo está hecho

| Pieza | Dónde |
|---|---|
| Ruta única (desafío de URL, mensajes y botones) | `POST /api/lark/events` — `packages/api/src/qualify_api/http/lark_routes.py` |
| Verificación, descarte de repetidos, decisiones | `qualify_api/larkbot/bot.py` |
| Cifrado AES y firma de Lark, cliente de mensajes | `qualify_api/larkbot/lark.py` |
| Prompt, borrador, tarjetas, campos de Meegle | `qualify_api/larkbot/draft.py` |
| Crear el ítem en Meegle | `MeegleClient.create_workitem` (`POST /open_api/{project_key}/work_item/create`) |

- **Seguridad:** todo evento llega cifrado con la Encrypt Key; los eventos llevan firma
  (`X-Lark-Signature`) y el Verification Token. Lo que no cumple, 401.
- **A quién escucha:** solo a personas (nunca a un bot, ni a sí mismo) del propio tenant de
  Lark de Attitude Factory. Qué miembros pueden usarlo lo decide la disponibilidad de la app
  (paso 3.7): deja fuera el departamento de clientes.
- **Plazo de 3 s de Lark:** la ruta responde enseguida; Claude, Meegle y la respuesta en el
  chat corren después, como tarea en segundo plano del mismo proceso. Si el proceso se
  reinicia en ese momento, el mensaje se pierde: basta con escribirlo otra vez.
- **Sin repetidos:** el `event_id` de Lark y el id de la tarjeta se reservan en Redis
  (`SET NX` con caducidad). Dos clics en «Crear», o «Crear» después de «Descartar», crean
  como mucho un ticket. Si Meegle falla, la tarjeta vuelve con los botones para reintentar;
  si el proceso se reinicia mientras crea, la tarjeta conserva los botones y «Crear» vuelve a
  funcionar a los 10 minutos.
- **Costo:** una llamada a Claude por mensaje, anotada «sin negocio» con la función
  `lark-ticket-bot`.

## 3. Lo que hace el fundador en Lark (una vez)

1. **Crear la app.** [Lark Developer Console](https://open.larksuite.com/app) → *Create
   Custom App* → nombre «Tickets Qualify», descripción e icono.
2. **Activar el bot.** *Add Features* → **Bot**.
3. **Permisos.** *Permissions & Scopes* → agregar:
   - `im:message` (leer y enviar mensajes; incluye actualizar la tarjeta),
   - `im:message:send_as_bot` (enviar como la app),
   - `im:message.group_at_msg:readonly` (recibir los mensajes de grupo que mencionan al bot),
   - `im:message.p2p_msg:readonly` (recibir los mensajes directos al bot).
4. **Cifrado.** *Events & Callbacks* → *Encryption Strategy*: generar la **Encrypt Key** y
   copiar el **Verification Token**.
5. **Eventos.** *Events & Callbacks* → *Event Configuration* → «Send events to developer
   server» → Request URL `https://app.qualify.la/api/lark/events` (Lark la verifica en el
   momento: las variables ya deben estar en producción) → *Add Events* →
   **`im.message.receive_v1`** (Receive messages).
6. **Botones de la tarjeta.** *Events & Callbacks* → *Callback Configuration* → la misma URL
   `https://app.qualify.la/api/lark/events` → agregar **`card.action.trigger`** (Card action
   trigger).
7. **Publicar.** *Version Management & Release* → crear versión, disponibilidad **solo los
   miembros del equipo** (no el departamento de clientes) → aprobar en el Admin Console.
8. **Variables en producción** (`deploy/.env.prod`, con `just env-push`; nunca en el repo):

   | Variable | De dónde |
   |---|---|
   | `QUALIFY_LARK_BOT_APP_ID` | *Credentials & Basic Info* → App ID |
   | `QUALIFY_LARK_BOT_APP_SECRET` | *Credentials & Basic Info* → App Secret |
   | `QUALIFY_LARK_BOT_VERIFICATION_TOKEN` | paso 4 |
   | `QUALIFY_LARK_BOT_ENCRYPT_KEY` | paso 4 |
   | `QUALIFY_LARK_BOT_REPORTER_USER_KEY` | `7697105028321938981` (Herwin Rey en Meegle) |

   Además necesita las que ya existen: `QUALIFY_MEEGLE_*` (el motor de altas) y
   `QUALIFY_ANTHROPIC_API_KEY`.
9. **Probar.** Agregar el bot a un grupo de prueba, mencionarlo con un problema real,
   pulsar **Crear** y abrir el enlace: el Issue debe tener Reporter Herwin, la prioridad y
   las etiquetas de la tarjeta, y estar en Backlog sin responsable.

## 4. Lo no verificado contra la API real

- El formato de los campos al crear por Open API (`priority`/`tags` como
  `{"value", "label"}`, `role_owners` como lista, `description` como texto Markdown) sigue
  la forma con la que el motor de altas ya escribe selects; la creación en sí no se probó en
  vivo para no dejar un ticket de prueba. Si Meegle rechaza un campo, el registro del API
  dice `meegle create_workitem: err_code=…` y la tarjeta vuelve con los botones.
- Los nombres exactos de los permisos y de las pantallas de la consola de Lark pueden
  variar; anotar aquí lo que se vea al crear la app.
