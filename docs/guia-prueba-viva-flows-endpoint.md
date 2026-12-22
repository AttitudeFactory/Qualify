# Prueba viva del endpoint de datos de Flows (E-0, m-25379650)

Cierra las dudas de [`diseno-whatsapp-flows-produccion.md`](diseno-whatsapp-flows-produccion.md)
§3.1. Estado: **pendiente**; nada de esto se ha corrido contra Meta.

## Antes de empezar: estas credenciales son de producción

La WABA de prueba cuelga de la app **`QualifyMkt Connector`**, la misma de producción, publicada
(modo Live; [plan](plan-modulo-whatsapp-cloud-api.md) §10). No hay una app de prueba:

- El **app secret** y el **token** son los de producción y **pueden alcanzar números de
  clientes**.
- Cada secreto se pega en **una sola ventana** de PowerShell, con el comando de abajo (no queda en
  el historial). Nunca en un chat, un archivo, una captura ni un ticket. Cierra la ventana al
  terminar.
- El token y el secreto deben ser **de esa misma app**; si no, todas las peticiones fallan (432).
- Los avisos del número de prueba llegan al **webhook de producción**. No cambies la URL del
  webhook en el panel.

Antes de pegar cualquier comando, comprueba que usa estos identificadores:

| Qué | Usar | Nunca (Bianki, cliente real) |
|---|---|---|
| Número (`PHONE_ID`) | `1393787420477981` (`+1 555 633-6018`) | `1355617947639492` |
| Cuenta de WhatsApp (`WABA_ID`) | `2338576026889338` | `2424476465026205` |
| App (`APP_ID`) | `1670943920870196` | |

## Qué necesitas y dónde está

- **Este repositorio** en tu equipo con Windows. Todos los comandos se escriben en PowerShell,
  dentro de la carpeta del repositorio.
- **App secret:** <https://developers.facebook.com> → Mis apps → `QualifyMkt Connector` →
  Configuración de la app → Básica → «Clave secreta de la app» → Mostrar.
- **Token:** en la misma app → WhatsApp → «Configuración de la API» → generar token temporal
  (caduca solo en unas 24 h). Si un paso lo rechaza, usa el del usuario de sistema
  `qualify-whatsapp` con los permisos `whatsapp_business_messaging` y
  `whatsapp_business_management`.
- **Tu teléfono** agregado como destinatario en «Configuración de la API» (máximo 5).
- **Túnel** (se instala una vez): `winget install --id Cloudflare.cloudflared`

## Preparación: tres ventanas de PowerShell

**Ventana 1, el túnel.** Déjala abierta todo el tiempo: si la cierras, la dirección cambia.

```powershell
cloudflared tunnel --url http://127.0.0.1:8787
```

Debes ver una dirección `https://<palabras>.trycloudflare.com`. Es tu `$URL`.

**Ventana 2, el servidor.** Solo aquí va el app secret.

```powershell
$s = Read-Host -AsSecureString "Pega el app secret"
$env:QUALIFY_META_APP_SECRET = [System.Net.NetworkCredential]::new("", $s).Password
uv run python -m qualify_api.whatsapp.flow_probe keygen
uv run python -m qualify_api.whatsapp.flow_probe serve
```

Debes ver `public key: .flow-probe\key\public.pem` y luego
`listening on http://127.0.0.1:8787 — captures in .flow-probe\captures`. Para detenerlo, `Ctrl+C`.

**Ventana 3, los comandos.** Solo aquí va el token.

```powershell
$s = Read-Host -AsSecureString "Pega el token"
$env:QUALIFY_WA_SYSTEM_USER_TOKEN = [System.Net.NetworkCredential]::new("", $s).Password
$G = "https://graph.facebook.com/v26.0"
$H = @{ Authorization = "Bearer $env:QUALIFY_WA_SYSTEM_USER_TOKEN" }
$PHONE_ID = "1393787420477981"; $WABA_ID = "2338576026889338"; $APP_ID = "1670943920870196"
$URL = "https://<palabras>.trycloudflare.com"   # el de la ventana 1
$TO = "57300..."                                # tu teléfono, con código de país y sin +
```

Si un comando `Invoke-RestMethod` falla, el detalle está en `$Error[0].ErrorDetails.Message`.

### 1. Subir la clave pública

```powershell
uv run python -m qualify_api.whatsapp.flow_probe upload-key --phone-number-id $PHONE_ID --confirm
uv run python -m qualify_api.whatsapp.flow_probe key-status --phone-number-id $PHONE_ID --confirm
```

Debes ver `number: ...` (**comprueba que es el número de prueba**), `uploaded: success=True` y
`business_public_key_signature_status=VALID`. Guarda esa última línea: es un criterio de la
historia. Antes de tocar un número, el comando pregunta a Meta los de la WABA de prueba: si no está
ahí, o la consulta falla, lo rechaza.

### 2. Comprobar que la WABA avisa a la app

```powershell
Invoke-RestMethod "$G/$WABA_ID/subscribed_apps" -Headers $H | ConvertTo-Json -Depth 5
```

Debe aparecer `QualifyMkt Connector`. Si la lista está vacía:
`Invoke-RestMethod -Method Post "$G/$WABA_ID/subscribed_apps" -Headers $H`. Además, en el panel:
la app → WhatsApp → Configuración → Webhooks → Administrar → fila **flows** → Suscribir (dejar
`messages` suscrito).

### 3. Crear el formulario de prueba

```powershell
$body = @{ name = "qualify_prueba_endpoint"; categories = @("OTHER")
  endpoint_uri = "$URL/n1"; application_id = $APP_ID } | ConvertTo-Json
$FLOW_ID = (Invoke-RestMethod -Method Post "$G/$WABA_ID/flows" -Headers $H `
  -ContentType "application/json" -Body $body).id
$FLOW_ID
curl.exe -sS -X POST "$G/$FLOW_ID/assets" -H "Authorization: $($H.Authorization)" `
  -F name=flow.json -F asset_type=FLOW_JSON `
  -F "file=@packages/api/src/qualify_api/whatsapp/flow_probe_flow.json;type=application/json"
```

Debes ver un número (el id) y luego `"success":true` con `"validation_errors":[]`.

**Sin confirmar en la documentación:** que `application_id` se acepte al crear (si Meta lo
rechaza, quítalo y vincula la app en el panel). `categories` se envía en JSON, que es la forma
documentada; no uses la forma de formulario (`-F`).

### 4. Abrirlo en el teléfono

Escribe primero cualquier mensaje al número de prueba (abre la ventana de 24 h).

```powershell
function Enviar($phone, $flow) {
  $msg = @{ messaging_product = "whatsapp"; to = $TO; type = "interactive"
    interactive = @{ type = "flow"; body = @{ text = "Prueba del formulario" }
      action = @{ name = "flow"; parameters = @{ flow_message_version = "3"; flow_id = $flow
        flow_token = "prueba-1"; flow_cta = "Abrir"; mode = "draft"
        flow_action = "data_exchange" } } } } | ConvertTo-Json -Depth 6
  Invoke-RestMethod -Method Post "$G/$phone/messages" -Headers $H `
    -ContentType "application/json" -Body $msg
}
Enviar $PHONE_ID $FLOW_ID
```

Debe llegarte un mensaje con el botón «Abrir». Elige un producto, pulsa «Continuar» y luego
«Enviar pedido». En la ventana 2 aparecen líneas `... INIT status=200 path=/n1` y
`... data_exchange status=200 path=/n1`. `flow_action` debe ser `data_exchange`: con `navigate`
no llega `INIT`. Si aparece `bad_signature status=432`, el secreto y el token no son de la misma
app.

### 5. Publicar (necesario para el ping)

Meta solo documenta el ping para formularios **publicados**. Antes de publicar:

- negocio verificado y calidad del número alta (WhatsApp Manager);
- la WABA suscrita a la app y el campo `flows` suscrito (paso 2);
- clave pública `VALID` (paso 1);
- `endpoint_uri` puesto (paso 3), con el túnel y el servidor encendidos.

Publicar no se deshace: después solo se puede depreciar. Si vas a hacer la duda 3, prepara antes
el segundo formulario.

```powershell
Invoke-RestMethod -Method Post "$G/$FLOW_ID/publish" -Headers $H
```

Debes ver `success : True` y, en la ventana 2, líneas `ping status=200`.

Si algo sale distinto de lo que dice la guía, anótalo: la captura decide.

## Las cuatro dudas

**1. ¿El mismo par de claves sirve para varios números?** Necesita un **segundo número de prueba**
en la WABA de prueba (si no hay, las dudas 1 y 3 quedan abiertas). En la ventana 3:

```powershell
$PHONE2 = "..."   # id del segundo número de PRUEBA: revísalo dos veces
uv run python -m qualify_api.whatsapp.flow_probe upload-key --phone-number-id $PHONE2 `
  --second-test-phone-number-id $PHONE2 --confirm
uv run python -m qualify_api.whatsapp.flow_probe key-status --phone-number-id $PHONE2 `
  --second-test-phone-number-id $PHONE2 --confirm
```

Repite el paso 3 con `name = "qualify_prueba_endpoint_2"` y `endpoint_uri = "$URL/n2"`, guardando
el id en `$FLOW2`. **Solo si `upload-key` y `key-status` aceptaron `$PHONE2`** (así queda
comprobado que es de la WABA de prueba), ejecuta `Enviar $PHONE2 $FLOW2`. Sirve si ambos dicen `VALID` y las líneas de
`/n2` dan `status=200`.

**2. ¿Cómo se ve un `timeout_error` en el teléfono?** En la ventana 2, `Ctrl+C` y
`uv run python -m qualify_api.whatsapp.flow_probe serve --delay 12`. Abre el formulario, pulsa
«Continuar» y toma una captura de pantalla. Repite con `--delay 12 --delay-on INIT` (al abrir).
Anota si llega al servidor un aviso de error.

**3. ¿El ping llega cifrado con la clave de cada número si comparten dirección?** Con los dos
formularios **todavía en borrador**:

1. `uv run python -m qualify_api.whatsapp.flow_probe keygen --out .flow-probe/key2`
2. Sube `.flow-probe/key2/public.pem` al segundo número (comandos de la duda 1, añadiendo
   `--public-key .flow-probe/key2/public.pem` a `upload-key`).
3. Dale al segundo formulario la misma dirección:
   `Invoke-RestMethod -Method Post "$G/$FLOW2" -Headers $H -ContentType "application/json" -Body (@{ endpoint_uri = "$URL/n1" } | ConvertTo-Json)`
4. En la ventana 2:
   `uv run python -m qualify_api.whatsapp.flow_probe serve --key .flow-probe/key/private.pem --key .flow-probe/key2/private.pem`
5. **Publica los dos** (paso 5, con `$FLOW_ID` y con `$FLOW2`).

El campo `key` de cada archivo `*-ping.json` dice qué clave lo abrió. Un
`undecryptable status=421` también es una respuesta: el archivo dice en qué paso falló.
Cambiar `endpoint_uri` **después** de publicar no está confirmado en la documentación: ponlo
antes.

**4. ¿Cada cuánto hace Meta el ping?** Necesita la misma dirección todo el período: no cierres las
ventanas 1 y 2 y evita que el equipo se duerma (Configuración → Sistema → Inicio/apagado →
Suspender: **Nunca**). El túnel gratuito no garantiza la dirección; si cambia, el período se
corta. Observa **2 horas** con un formulario publicado; si en ese tiempo llegan menos de 3 pings,
déjalo 24 horas. El intervalo sale de `arrived_at` en los archivos `*-ping.json`.

## Al terminar

1. Depreca cada formulario publicado:
   `Invoke-RestMethod -Method Post "$G/$FLOW_ID/deprecate" -Headers $H` (y `$FLOW2`). Uno que
   siga en borrador se borra: `Invoke-RestMethod -Method Delete "$G/$FLOW_ID" -Headers $H`.
2. `Ctrl+C` en las ventanas 1 (túnel) y 2 (servidor), y cierra las tres ventanas (con eso se
   borran el secreto y el token de la sesión).
3. Vuelve a activar la suspensión del equipo.
4. Escribe las cuatro respuestas, con su evidencia, en §3.1 del diseño.
5. Material para E-3, en `.flow-probe/captures/`: la parte `request` está tachada; `envelope` es
   la petición original cifrada y **con la clave privada de `.flow-probe/` se lee completa**
   (incluye el `flow_token` y la firma que Meta le pone con el app secret). No la subas tal cual
   al repositorio: E-3 genera a partir de ella sus datos de prueba. A
   `packages/api/tests/fixtures/whatsapp/` van solo copias revisadas y **sin** `envelope` de un
   `ping`, un `INIT` y un `data_exchange`.
6. Cuando E-3 tenga sus datos de prueba, borra las claves y capturas:
   `Remove-Item -Recurse -Force .flow-probe`
