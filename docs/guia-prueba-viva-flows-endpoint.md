# Prueba viva del endpoint de datos de Flows (E-0, m-25379650)

Cierra las dudas de [`diseno-whatsapp-flows-produccion.md`](diseno-whatsapp-flows-produccion.md)
§3.1. **Solo en la WABA de prueba, con su app de prueba y su número: nunca el de un cliente.**
Estado: **pendiente**; nada de esto se ha corrido contra Meta.

## Hace falta

- El *app secret* de la app de prueba y un token de usuario de sistema con
  `whatsapp_business_messaging` y `whatsapp_business_management`.
- El `WABA_ID`, el `PHONE_NUMBER_ID` de prueba, el `APP_ID` y un teléfono destinatario.
- Una URL pública con TLS hacia `127.0.0.1:8787` (un túnel: `cloudflared`, `ngrok`, el que ya
  tengas). Abajo es `$URL`.

En Git Bash. Las variables se leen sin quedar en el historial:

```bash
read -rs QUALIFY_META_APP_SECRET && export QUALIFY_META_APP_SECRET
read -rs QUALIFY_WA_SYSTEM_USER_TOKEN && export QUALIFY_WA_SYSTEM_USER_TOKEN
export WABA_ID=... PHONE_ID=... APP_ID=... TO=57300... URL=https://...
G=https://graph.facebook.com/v21.0
AUTH="Authorization: Bearer $QUALIFY_WA_SYSTEM_USER_TOKEN"
```

## Preparación

1. `just wa-flow-probe keygen` (deja el par en `.flow-probe/key/`, ignorado por git).
2. En otra terminal, con el *app secret* exportado: `just wa-flow-probe serve`.
3. `just wa-flow-probe upload-key --phone-number-id $PHONE_ID --confirm`
4. `just wa-flow-probe key-status --phone-number-id $PHONE_ID --confirm` → debe decir `VALID`.
   Anota la salida: es uno de los criterios de la historia.
5. Crear el Flow con endpoint y subir su JSON (`validation_errors` debe venir vacío):

```bash
curl -sS -X POST "$G/$WABA_ID/flows" -H "$AUTH" \
  -F name=qualify_prueba_endpoint -F 'categories=["OTHER"]' \
  -F application_id=$APP_ID -F endpoint_uri=$URL/n1
export FLOW_ID=...   # el id de la respuesta
curl -sS -X POST "$G/$FLOW_ID/assets" -H "$AUTH" -F name=flow.json -F asset_type=FLOW_JSON \
  -F "file=@packages/api/src/qualify_api/whatsapp/flow_probe_flow.json;type=application/json"
```

6. Enviar el borrador al teléfono (escríbele antes al número de prueba para abrir la ventana de
   24 h). `flow_action` debe ser `data_exchange`: con `navigate` no llega `INIT`.

```bash
curl -sS -X POST "$G/$PHONE_ID/messages" -H "$AUTH" -H 'Content-Type: application/json' -d '{
  "messaging_product":"whatsapp","to":"'"$TO"'","type":"interactive",
  "interactive":{"type":"flow","body":{"text":"Prueba del formulario"},
  "action":{"name":"flow","parameters":{"flow_message_version":"3","flow_id":"'"$FLOW_ID"'",
  "flow_token":"prueba-1","flow_cta":"Abrir","mode":"draft","flow_action":"data_exchange"}}}}'
```

7. Completa las dos pantallas. En `.flow-probe/captures/` quedan `INIT` y `data_exchange`.
8. Para el `ping` y los avisos: suscribe el campo `flows` del webhook en la app y publica
   (`curl -sS -X POST "$G/$FLOW_ID/publish" -H "$AUTH"`). Publicar exige que el ping responda.

Si algo sale distinto de lo que dice la guía (un campo, un código, un paso que Meta rechaza),
anótalo: la documentación es la base, la captura decide.

## Las cuatro dudas

**1. ¿El mismo par de claves sirve para varios números?** Necesita un segundo número en la WABA
de prueba (si no hay, la duda queda abierta). Sube la misma `public.pem` al segundo
(`upload-key` y `key-status` con su id), crea un segundo Flow con `endpoint_uri=$URL/n2` y
envíalo desde ese número. Sirve si ambos quedan `VALID` y las capturas de `/n2` dan 200.

**2. ¿Cómo se ve un `timeout_error` en el teléfono?** Reinicia con
`just wa-flow-probe serve --delay 12`, abre el Flow y pulsa «Continuar»; captura la pantalla.
Repite con `--delay 12 --delay-on INIT` (al abrir). Anota también si llega un aviso de error al
endpoint (captura con `data.error`) o algo al webhook `flows`.

**3. ¿El ping llega cifrado con la clave de cada número si comparten URL?** Con dos números:
`just wa-flow-probe keygen --out .flow-probe/key2`, sube `key2/public.pem` al segundo, da a los
dos Flows el mismo `endpoint_uri` (`curl -sS -X POST "$G/$FLOW_ID" -H "$AUTH" -F
endpoint_uri=$URL/n1`, solo en borrador) y arranca con
`just wa-flow-probe serve --key .flow-probe/key/private.pem --key .flow-probe/key2/private.pem`.
El campo `key` de cada captura de `ping` dice qué clave la abrió. Un 421 (`undecryptable`) es una
respuesta: anótalo.

**4. ¿Con qué frecuencia hace Meta el ping?** Deja `serve` arriba con el Flow publicado (mínimo
24 h) y mira `arrived_at` de los archivos `*-ping.json`.

## Al terminar

- Revisa a ojo cada captura antes de copiarla: los valores no listados como seguros salen
  `<redacted:...>`. Copia una de `ping`, `INIT` y `data_exchange` a
  `packages/api/tests/fixtures/whatsapp/`.
- Escribe las cuatro respuestas, con su evidencia, en §3.1 del diseño.
- Depreca el Flow de prueba (`curl -sS -X POST "$G/$FLOW_ID/deprecate" -H "$AUTH"`; si sigue en
  borrador, `curl -sS -X DELETE "$G/$FLOW_ID" -H "$AUTH"`), borra `.flow-probe/`, cierra el
  túnel y `unset QUALIFY_META_APP_SECRET QUALIFY_WA_SYSTEM_USER_TOKEN`.
