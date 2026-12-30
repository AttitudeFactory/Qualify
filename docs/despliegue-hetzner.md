# Despliegue de Qualify en Hetzner — `qualify.attitudefactory.co`

> **`[OBSOLETO]` HeyGen — decisión del fundador, 2026-10-16.** Los videos con avatar migran a la suite de ByteDance (BytePlus): **OmniHuman** (el avatar que habla), **Seedance** (el video), **Seedream** (la imagen y el primer fotograma) y **Seed Speech** (la voz clonada). Toda mención a HeyGen en este documento describe el estado anterior o una alternativa ya descartada: no la tomes como decisión vigente. **La migración aún no está hecha en el código** (medido el 2026-10-16): el detalle y lo que falta está en [Pendientes del generador §6](pendientes-generador-contenido.md).

**Estado:** `[LISTO PARA EJECUTAR 2026-10-05]` — el repo ya es desplegable; lo que falta lo hace el fundador (crear el servidor, el registro DNS, el `.env.prod` y los ajustes de Meta). Cierra la bifurcación de host de [`prioridad-despliegue-subdominio.md`](prioridad-despliegue-subdominio.md) §4: **Hetzner**.
**Para qué:** que Meta App Review tenga una URL pública estable donde iniciar sesión, y que el callback OAuth de Meta tenga un redirect URI fijo (`https://qualify.attitudefactory.co/api/connections/callback`) en vez del túnel `cloudflared` efímero.
**Piezas en el repo:** `deploy/Dockerfile`, `deploy/docker-compose.prod.yml`, `deploy/Caddyfile`, `deploy/.env.prod.example`, `deploy/deploy.sh`, `deploy/bootstrap-server.sh`, `deploy/backup-db.sh`, `deploy/bootstrap_db_roles.py`, `deploy/bootstrap-claude.sh` + `deploy/claude-server.md` (§13), y las recetas `just deploy*`.

---

## 1. Qué corre en el servidor

Un solo servidor con **dos composes independientes**: el de Qualify y el **proxy de entrada** del VPS (`/opt/edge`, ver §1.1). Desde el 2026-10-14 el proxy de entrada es lo único expuesto a internet (80/443): termina el TLS de todos los productos del servidor y le pasa a Qualify su dominio por la red Docker `qualify-edge`. El Caddy de Qualify ya no publica puertos; reparte por ruta en HTTP plano:

```
                 internet ──► :80/:443  edge   (/opt/edge — TLS de todos los dominios del VPS)
                                          │  qualify.attitudefactory.co ─► red qualify-edge
                                          │  pedidos.attitudefactory.co ─► red pedidos (otro producto, otro compose)
                                          ▼
                                 :80  caddy  (router interno de Qualify + frontend estático; sin puertos publicados)
                                          │
        /api/*, /public/media/*,          │
        /public/catalog-media/*  ─────────┼──► api      FastAPI  (uvicorn, qualify_api.http.app:create_app)
        /_event, /_upload, /ping,         │
        /_health, /avatar/*, /r2media/* ──┼──► reflex   backend de Reflex (websocket + rutas propias)
        todo lo demás  ───────────────────┘    /srv     export estático del frontend de Reflex

  red interna (sin puertos publicados):  postgres (pgvector/pgvector:pg16)  ·  redis 7
  paso explícito antes del `up`:         migrate  (`run --rm`; alembic upgrade head + contraseñas de los roles + registro de la app de Meta)
  workers siempre activos:               webhook-worker · whatsapp-worker · conversations-worker · calendar-worker (PUBLICA DE VERDAD lo aprobado y programado)
                                         · reels-worker (PAGA ScrapeCreators y Claude: corridas de «Ideas para tus reels», §7.2)
  opcionales (perfil, apagados):         render (Remotion)
```

| Ruta | Destino | Qué es |
|---|---|---|
| `/api/*` | `api:8000` | FastAPI. Incluye el callback OAuth de Meta `/api/connections/callback`. Caddy corta en 2 MB el cuerpo de las peticiones a `api:8000` (413; m-25379656): FastAPI lo lee entero antes de autenticar. Las subidas de la app van por `/_upload`, con su propio tope de 520 MB |
| `/public/media/*` | `api:8000` | Ruta sin autenticación desde la que **Meta descarga** las imágenes que se publican (QUA-68) |
| `/public/catalog-media/*` | `api:8000` | Ruta sin autenticación, firmada y estable, desde la que **Meta descarga** la foto principal de cada producto del catálogo de WhatsApp (ADR 48 §8, m-25021431). Todo prefijo que FastAPI monte fuera de `/api` va en el matcher `@fastapi` de `deploy/Caddyfile`; lo exige `packages/api/tests/test_caddy_fastapi_routes.py` |
| `/_event` | `reflex:8000` | WebSocket de Reflex (sincronización de estado) |
| `/_upload`, `/_upload/*` | `reflex:8000` | Subidas (POST) y archivos subidos (GET) |
| `/ping`, `/_health`, `/_all_routes` | `reflex:8000` | Salud e introspección de Reflex |
| `/avatar/*` | `reflex:8000` | Proxy de avatares de creadores (`Qualify/avatar_proxy.py`, montado con `api_transformer`) |
| `/r2media/*` | `reflex:8000` | Medios de R2 para borradores (`Qualify/r2_media.py`, mismo `api_transformer`) |
| todo lo demás | `/srv` en Caddy | Frontend estático (`reflex export --frontend-only`); rutas dinámicas como `/drafts/[id]` las resuelve el cliente desde `404.html` |

No hay colisiones: las rutas que monta el `api_transformer` de Reflex (`/avatar`, `/r2media`) no comparten prefijo con FastAPI (`/api`, `/public/media`, `/public/catalog-media`), y ninguna página de Reflex usa esos prefijos.

**Nombres estables del export.** `Qualify/export_plugin.py` (registrado en `rxconfig.py`) ajusta el `vite.config.js` generado para que dos exports del mismo código conserven casi todos los nombres de archivo y el navegador no vuelva a descargarlos después de cada despliegue. Siguen cambiando unos pocos: las pantallas que arman un `id` con el índice de `rx.foreach`, porque Reflex le pone un número distinto en cada proceso.

**Por qué dos imágenes y no tres.** `qualify-app` (Python) sirve a la vez `api`, `reflex`, `migrate` y `calendar-worker`, cambiando sólo el comando: el proceso de Reflex ya importa `qualify_api` en proceso (servicios de conexiones y publicación, e `inbox_provider.py` llama a `create_app()` por `httpx.ASGITransport`), así que una imagen "sólo API" tendría exactamente las mismas dependencias. `qualify-web` es Caddy con el frontend ya exportado adentro: en producción el frontend no necesita ni Node ni Python.

**Lo que la imagen NO trae:** el grupo `ml` ni `dev`, ni ningún modelo local (se retiraron el 2026-12-25, m-24854498). `qualify_models` va en `PYTHONPATH` (igual que en CI) porque el CRM importa su tabla pura `permission_capability` al arrancar. El sentimiento de comentarios y menciones lo da Claude Haiku (m-24854496), sin modelo local; las etiquetas del modelo anterior siguen valiendo.

### 1.1 Proxy de entrada (`deploy/edge/`, vive en `/opt/edge`)

**Regla del fundador (2026-10-14):** Qualify y Pedidos son dos productos que comparten VPS y no deben afectarse entre sí. Por eso la puerta del servidor no pertenece a ninguno:

| Pieza | Dónde | Quién la cambia |
|---|---|---|
| Proxy de entrada (Caddy estándar, `caddy:2.11-alpine`) | `/opt/edge` (`docker-compose.yml`, `Caddyfile`, `.env`) | `just edge-install <target>`; nunca un despliegue de producto |
| Red `qualify-edge` | Docker, externa | La crea `install.sh`; el Caddy de Qualify se une con el alias `qualify-web` |
| Red `pedidos` | Docker, externa | La crea `install.sh`; el backend de Pedidos se une como `pedidos-backend:8420` |
| Certificados TLS | volumen `edge_edge_data` | Caddy del proxy (Let's Encrypt, `EDGE_ACME_EMAIL`) |

Qué garantiza: desplegar Qualify recrea su Caddy interno pero **no toca el proxy**, así que Pedidos no se corta; si Qualify o Pedidos están caídos, solo su dominio responde 502; las rutas de Pedidos ya no viven en este repo de producto sino en `deploy/edge/Caddyfile`. Lo fija `packages/api/tests/test_deploy_edge.py` (ningún servicio de Qualify publica puertos ni menciona Pedidos).

**Hosts extra de Qualify** (2026-10-16): `QUALIFY_EXTRA_HOSTS` en `/opt/edge/.env` (separados por espacio) hace que el proxy responda también en esos nombres hacia el mismo Qualify, con certificado propio; la URL canónica sigue siendo `QUALIFY_DOMAIN`. Primer uso: `app.qualify.la`, el dominio al que el plugin de Meegle manda sus eventos (`docs/plan-altas-meegle.md`). Pasos: registro `A` de `app` en la zona `qualify.la` (§5), `QUALIFY_EXTRA_HOSTS=app.qualify.la` en `/opt/edge/.env`, `just edge-install <target>` (recarga sin corte); comprobar `curl -I https://app.qualify.la/ping` → 200.

**Cambiar una ruta del proxy:** editar `deploy/edge/Caddyfile` y `just edge-install <target>` (copia y aplica; Caddy recarga sin cortar conexiones si solo cambió el Caddyfile: `cd /opt/edge && docker compose exec edge caddy reload --config /etc/caddy/Caddyfile`).

**Corte único desde el esquema anterior** (Caddy de Qualify en 80/443), en este orden:

1. Una vez, como root en el servidor: `install -d -o deploy -g deploy /opt/edge`.
2. Desde el Mac: `just edge-install <target>`. La primera vez crea `/opt/edge/.env` desde la plantilla y se detiene: poner `EDGE_ACME_EMAIL` (y revisar los dos dominios).
3. Desde el Mac: `just edge-install <target> --wait-for-ports`. Crea las redes, copia los certificados actuales al volumen del proxy (no hace falta emitir nuevos), deja el contenedor creado y **se queda esperando** a que 80/443 queden libres.
4. Con eso esperando, desplegar Qualify (workflow `deploy` o `just deploy`). Al recrearse, el Caddy de Qualify suelta 80/443 y el proxy arranca en ese mismo segundo. El healthcheck del despliegue ya pasa por el proxy.
5. Comprobar: `install.sh` imprime `/ping` de Qualify (200) y el código de Pedidos (cualquier código HTTP; 502 = backend de Pedidos apagado).

Corte esperado: unos segundos para los dos dominios, una sola vez. Vuelta atrás: `cd /opt/edge && docker compose down` y desplegar el commit anterior de Qualify (que vuelve a publicar 80/443).

### 1.2 Memoria: Postgres es lo último que se mata (m-24972741)

El VPS tiene 3805 MiB (arm64) y lo comparte con Pedidos. Los topes de Qualify (`mem_limit` = `memswap_limit` en cada servicio de Python, m-24852229) son techos, no reservas, y ya suman más que la máquina: 4864 MiB los servicios siempre activos (5120 cuando `creative-worker` pase a 768m con VE-10a). Medido el 2026-11-06: **1380 MiB disponibles en reposo y ~530 MiB en un pico de transcodificación + unión de partes**. Si un día se juntan los picos y el servidor entero se queda sin memoria, el kernel mata procesos; el que no puede caer es Postgres, porque se lleva a la vez a todos los servicios de Qualify.

Por eso `postgres` en `deploy/docker-compose.prod.yml`, sin tope de memoria (un tope haría que el kernel lo matara a él), tiene:

- **`oom_score_adj: -400`** (decisión de Deivid, 2026-11-06): el OOM killer del kernel elige antes cualquier otro contenedor (todos están en 0 y vuelven solos por `restart: unless-stopped`), pero `dockerd` (-500) y `containerd` (-999) siguen más protegidos que Postgres, porque perder el daemon cortaría todos los productos del servidor. No se usa -900 ni -1000 (-1000 prohibiría matarlo del todo): la documentación de Docker, [«Resource constraints» › «Understand the risks of running out of memory»](https://docs.docker.com/engine/containers/resource_constraints/), pide no saltarse esas protecciones: "You shouldn't try to circumvent these safeguards by manually setting `--oom-score-adj` to an extreme negative number", ni en el daemon ni en un contenedor.
- **`mem_reservation: 256m`**: un piso blando (cgroup v2 `memory.low`), no un tope: con la máquina apretada, el kernel recupera primero memoria de los demás. **Puede no tener ningún efecto:** en cgroup v2 la protección solo vale en la medida en que la porción padre (`system.slice`) también tenga `memory.low`, y el servidor no le pone ninguno. Darle un `MemoryLow` a `system.slice` (un drop-in de systemd) es un cambio del servidor que no está hecho y lo decide el fundador; hasta entonces, la defensa real es `oom_score_adj`.

**Desplegar este cambio recrea `postgres`** (cambia su configuración): unos segundos sin base de datos para toda la app. Se anuncia al fundador y se despliega en una hora tranquila. El volumen `pgdata` se conserva (solo cambia el contenedor), las apps se vuelven a conectar solas, y después `just deploy-status qualify-prod` tiene que salir sano.

Comprobar después del deploy (solo lectura, en el servidor):

```bash
docker inspect -f '{{.HostConfig.OomScoreAdj}} {{.HostConfig.MemoryReservation}}' \
  "$(docker ps -qf label=com.docker.compose.service=postgres -f label=com.docker.compose.project=qualify-prod)"
# esperado: -400 268435456
# Lo que ve el kernel (el mismo contenedor; rutas del driver de cgroups systemd):
PG=$(docker ps -qf label=com.docker.compose.service=postgres -f label=com.docker.compose.project=qualify-prod)
cat /proc/$(docker inspect -f '{{.State.Pid}}' "$PG")/oom_score_adj      # esperado: -400
cat /sys/fs/cgroup/system.slice/docker-$(docker inspect -f '{{.Id}}' "$PG").scope/memory.low   # esperado: 268435456
cat /sys/fs/cgroup/system.slice/memory.low   # 0 = la reserva de arriba no protege nada (ver mem_reservation)
docker compose version; stat -fc %T /sys/fs/cgroup        # esperado: cgroup2fs
docker info --format '{{.CgroupVersion}} {{.CgroupDriver}} {{.SecurityOptions}}'   # 2, systemd, sin «rootless»
```

## 2. Crear el servidor (consola de Hetzner)

1. <https://console.hetzner.cloud> → proyecto (crear uno "Qualify" si no existe) → **Add Server**.
2. **Location:** la más cercana a los usuarios con stock (Ashburn `ash` o Hillsboro `hil` para LatAm; Falkenstein/Nuremberg si no). La disponibilidad cambia por ubicación — si un tipo sale "unavailable", probar otra.
3. **Image:** Ubuntu **24.04**.
4. **Type:** *Shared vCPU · x86*. **El CX22 ya no se vende** (Hetzner renovó la línea y subió precios el 2026-06-15, ver [`plan-cicd-staging.md`](plan-cicd-staging.md) §5.8): su equivalente es el **CX23** (2 vCPU · 4 GB · 40 GB). Alcanza para este compose **sin** el perfil `render`. Si se va a activar Remotion, usar **CX33** (4 vCPU · 8 GB). Ojo con la arquitectura: el servidor de producción resultó ser **aarch64** (el primer deploy por CI falló con una imagen amd64, 2026-10-06), y por eso todas las imágenes, render incluido, se construyen para `linux/arm64`. Remotion soporta Chrome Headless Shell en Linux arm64; al agrandar, elegir el plan de 4 vCPU · 8 GB de la **misma** arquitectura que el servidor actual.
5. **Networking:** IPv4 pública (sí) + IPv6.
6. **SSH keys:** *Add SSH key* → pegar la pública del Mac (`cat ~/.ssh/id_ed25519.pub`; si no existe, `ssh-keygen -t ed25519`). Así no se crea contraseña de root.
7. **Firewalls (opcional, gratis):** crear uno con entrantes TCP 22, 80, 443 y UDP 443. El script también configura `ufw` en el propio servidor.
8. **Backups** (opcional, +20 % del precio): instantáneas diarias del disco completo. Complementan, no reemplazan, el `pg_dump` de §8.
9. Nombre: `qualify-prod`. **Create & Buy** y anotar la IPv4.

## 3. Preparar el servidor (una vez)

Desde el Mac, en la raíz del repo:

```bash
ssh root@<IP> 'bash -s' < deploy/bootstrap-server.sh
```

Instala Docker + Compose (repositorio oficial de Docker), crea 2 GB de swap, el usuario `deploy` (en el grupo `docker`, con la misma llave SSH que root), `/opt/qualify/{releases,backups}`, `ufw` (sólo 22/80/443), desactiva el login por contraseña y deja el cron del respaldo nocturno. Es idempotente: se puede volver a correr.

Comprobar: `ssh deploy@<IP> docker ps` (debe responder sin `sudo`).

> **Ojo con Docker y ufw:** Docker publica puertos por su propia cadena de iptables, que se salta `ufw`. Es seguro aquí sólo porque el compose de producción no publica nada salvo Caddy. **Nunca** añadir `ports:` a `postgres` ni a `redis`. Para entrar a la base no hace falta publicarla: `dc exec postgres psql -U qualify_owner qualify` en el servidor (§7).

## 4. El archivo de secretos `/opt/qualify/.env.prod`

```bash
scp deploy/.env.prod.example deploy@<IP>:/opt/qualify/.env.prod
ssh deploy@<IP>
chmod 600 /opt/qualify/.env.prod
nano /opt/qualify/.env.prod
```

Cada variable está comentada en el ejemplo. Lo esencial:

| Variable | Cómo llenarla |
|---|---|
| `QUALIFY_PUBLIC_URL` / `QUALIFY_DOMAIN` | `https://qualify.attitudefactory.co` / `qualify.attitudefactory.co` |
| `QUALIFY_ACME_EMAIL` | Correo para avisos de Let's Encrypt |
| `QUALIFY_DB_OWNER_PASSWORD`, `QUALIFY_DB_APP_PASSWORD`, `QUALIFY_DB_ADMIN_PASSWORD`, `QUALIFY_DB_CREDENTIAL_PASSWORD`, `QUALIFY_DB_WEBHOOK_PASSWORD`, `QUALIFY_DB_WEBHOOK_WORKER_PASSWORD` | `openssl rand -hex 24` cada una (hex: van dentro de una URL) |
| `QUALIFY_DEV_FERNET_KEY` | `python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"`. **Guardarla también en el gestor de contraseñas:** si se pierde, todos los tokens OAuth guardados quedan ilegibles |
| `QUALIFY_OAUTH_STATE_SECRET` | `openssl rand -hex 32` |
| `REFLEX_SECRET_KEY` | `openssl rand -hex 32`. Firma la cookie de sesión de los clientes: cambiarla los saca a todos. Para rotarla sin cerrar sesiones, `nueva,vieja` durante 8 días. Cada llave necesita 32 bytes o más: con una más corta, `migrate` detiene el deploy antes de reemplazar nada y `just env-push` se niega |
| `QUALIFY_RESEND_API_KEY`, `QUALIFY_MAIL_FROM`, `QUALIFY_INVITE_SIGNER`, `QUALIFY_MAIL_REPLY_TO`, `QUALIFY_RESEND_WEBHOOK_SECRET` | Correo transaccional (invitaciones y SMTP de Supabase), ver §9 «Resend». Sin la API key la app arranca igual: `just invite` crea la invitación y **imprime el enlace** para mandarlo a mano, y la recuperación de contraseña sigue saliendo por el remitente por defecto de Supabase (sólo llega a miembros del proyecto) |
| `QUALIFY_META_*`, `QUALIFY_SUPABASE_*`, `QUALIFY_R2_*`, `QUALIFY_ANTHROPIC_API_KEY`, … | Los mismos valores que el `.env` local (no copiar `QUALIFY_*_DSN` ni `QUALIFY_REDIS_URL`: el compose los arma) |

El compose **se niega a arrancar** si falta alguno de: contraseñas de BD, `QUALIFY_DEV_FERNET_KEY`, `QUALIFY_OAUTH_STATE_SECRET`, `REFLEX_SECRET_KEY`, `QUALIFY_META_APP_ID/SECRET`, `QUALIFY_SUPABASE_URL/PUBLISHABLE_KEY`. Es a propósito: en el código esos valores caen a un default de desarrollo **commiteado**, y sin este chequeo producción correría silenciosamente con la llave de desarrollo. `QUALIFY_AUTH_FAKE` se fuerza vacío pase lo que pase en el archivo.

`QUALIFY_PUBLIC_MEDIA_BASE_URL` lo arma el compose como **el origen pelado** (`https://qualify.attitudefactory.co`): el código ya agrega `/public/media/<token>` (`qualify_api.config.PublicMediaSettings.public_media_url`). Ponerle `/public/media` al final —como sugiere [`plan-cicd-staging.md`](plan-cicd-staging.md) §5.7 punto 4— duplicaría la ruta y Meta recibiría URLs 404 al publicar.

### Canal de ayuda y alertas internas (m-24852167)

`QUALIFY_SUPPORT_WEBHOOK_URL` recibe las solicitudes «Pedir ayuda 1:1», avisos de
planes/paquetes y alertas de la cola. El grupo puede ver correo y teléfono de quien
pide ayuda; su acceso corresponde al equipo de soporte. No configura Resend ni el
correo al cliente. Sin URL, las solicitudes quedan guardadas y los avisos no se envían.

En Lark/Feishu se exige HTTP 2xx y una confirmación JSON con `code: 0` (o el campo
legado `StatusCode: 0`). Un rechazo con HTTP 200 no cuenta como entrega: la cola lo
reintenta en la siguiente revisión. Las respuestas inválidas tampoco confirman entrega.
Slack/Cliq conservan la aceptación por HTTP 2xx.

Si el bot exige firma, configurar también `QUALIFY_SUPPORT_WEBHOOK_SECRET` con el
secreto de ese mismo bot. La firma se calcula para cada solicitud siguiendo la
[guía oficial de bots personalizados de Lark](https://open.larksuite.com/document/uAjLw4CM/ukTMukTMukTM/bot-v3/use-custom-bots-in-a-group).
Si usa palabras clave o restricciones de IP, comprobar que permitan los mensajes
reales; el bot de deploy puede exigir «Deploy», que estos avisos no incluyen.
Los secretos `DEVOPS_WEBHOOK_URL`/`DEVOPS_WEBHOOK_SECRET` de GitHub Actions no se
heredan por los procesos de la aplicación ni se pueden recuperar con la API.

Preparar las claves en el `.env` local sin mostrarlas. Antes de instalarlas, ejecutar
`just env-push qualify-prod --dry-run QUALIFY_SUPPORT_WEBHOOK_URL` (añadir
`QUALIFY_SUPPORT_WEBHOOK_SECRET` si corresponde). La instalación de claves nuevas
requiere aprobación del fundador. Una comprobación de entrega real también debe
estar autorizada: no provocar incidentes ni enviar solicitudes ficticias de clientes.

## 5. DNS (zona en Vercel)

```bash
vercel dns add attitudefactory.co qualify A <IPv4>
vercel dns add attitudefactory.co qualify AAAA <IPv6>   # opcional
vercel dns ls attitudefactory.co                         # verificar
dig +short qualify.attitudefactory.co                    # debe devolver la IP del servidor
```

Para el host extra `app.qualify.la` (la zona `qualify.la` también tiene comodín `*` hacia Vercel):

```bash
vercel dns add qualify.la app A 2.28.112.133
dig +short app.qualify.la                                # debe devolver 2.28.112.133
```

**Importante:** la zona tiene un registro comodín `*` (ALIAS) que manda **todos** los subdominios a Vercel. Sin un registro `A` explícito para `qualify`, el subdominio seguiría resolviendo a Vercel y Caddy nunca obtendría el certificado. El registro explícito gana sobre el comodín.

Hacer esto **antes** del primer deploy: Caddy pide el certificado a Let's Encrypt en cuanto arranca, y Let's Encrypt valida contra la IP que publica el DNS.

## 6. Primer despliegue

Desde el Mac, en la raíz del repo:

```bash
just deploy deploy@<IP>                 # despliega origin/main
just deploy deploy@<IP> <sha-o-rama>    # o un ref concreto (ya commiteado)
```

Qué hace `deploy/deploy.sh deploy`:

1. `git archive` del ref (sólo lo **commiteado** — nunca el árbol sucio ni el `.env`) → `/opt/qualify/releases/<sha>`. El servidor no necesita acceso a GitHub.
2. `docker compose build` (la primera vez tarda ~10–15 min en un CX23: dependencias de Python + export del frontend; luego queda en caché). La imagen `qualify-app` la construye **sólo** el servicio `api`; los demás la nombran. Si varios servicios la construyeran, cada copia saldría con otra etiqueta de servicio y el ID cambiaría en cada deploy, lo que recrearía `api`/`reflex` aunque el código fuera el mismo.
3. `docker compose run --rm migrate` (`alembic upgrade head` como `qualify_owner` + `ALTER ROLE` con las contraseñas de `.env.prod` + `python -m qualify_api.connections.platform_app`, que registra `QUALIFY_META_APP_ID` en `platform_apps` de forma idempotente; levanta `postgres` antes) y, **sólo si terminó bien**, `docker compose up -d`. `migrate` es un paso explícito con perfil propio, no una dependencia de `api`/`reflex`. Un deploy sin cambios de imagen no recrea ningún contenedor, así que no hay ventana de 502. Mientras `migrate` corre, el release anterior sigue atendiendo, igual que antes de este cambio. Por eso toda migración tiene que ser compatible con el código anterior (expandir → contraer en dos deploys, §7). Recién entonces `/opt/qualify/current` pasa a apuntar al release nuevo: si el build o la migración fallan, `current` (y con él `status`, `logs` y el cron de respaldo) se queda en el último release bueno.
4. Chequeos de salud a través de Caddy: `/ping` = 200, `/api/connections/callback?code=x&state=x` = **303** hacia `/connections?connect=invalid_state` (estado inválido: prueba que llegó a FastAPI; un 502 sería falla), `/login` = 200.

Después: abrir <https://qualify.attitudefactory.co/login>. Para crear el primer negocio usar `/registro` (antes `/signup`, que sigue sirviendo), o por consola:

```bash
ssh -t deploy@<IP> 'cd /opt/qualify/current && docker compose --env-file /opt/qualify/.env.prod \
  -f deploy/docker-compose.prod.yml run --rm --no-deps -it api \
  python -m qualify_api.auth.provision register --name "Attitude" --email <correo> \
  --country CO --timezone America/Bogota --currency USD'
```

> **El primer despliegue cierra ADR 27 R8a.** Hasta hoy las migraciones se editaban en sitio porque nada estaba desplegado. Desde que haya datos en este servidor, **toda migración nueva es aditiva** y una revisión ya aplicada no se vuelve a editar (editarla no la re-ejecuta: `alembic` la da por aplicada).

## 7. Actualizar, revertir, ver logs

```bash
just deploy deploy@<IP>                    # actualizar a origin/main
just deploy deploy@<IP> <sha-anterior>     # revertir el código a un release previo
just deploy-status deploy@<IP>             # contenedores + chequeos de salud
just deploy-logs deploy@<IP>               # logs de todo, en vivo
just deploy-logs deploy@<IP> reflex        # de un servicio: api | reflex | caddy | migrate | postgres | redis
```

En el servidor directamente:

```bash
cd /opt/qualify/current
alias dc='docker compose --env-file /opt/qualify/.env.prod $(test -f deploy/release.env && echo --env-file deploy/release.env) -f deploy/docker-compose.prod.yml'
dc ps
dc logs -f --tail=200 api
dc restart reflex
dc exec postgres psql -U qualify_owner qualify
```

**Las sesiones abiertas sobreviven a un deploy o reinicio de `reflex` (m-25142806).** El login vive sólo en el estado del backend de Reflex, guardado en `/app/.states` (volumen `reflex_states`). `reflex run` borra esa carpeta entera al arrancar, así que el servicio no arranca con `reflex run` sino con `python -m Qualify.serve_backend --env prod --backend-only --backend-port 8000`: el mismo `reflex run` sin ese borrado. Al arrancar deja en el log `serve_backend: keeping N saved tab state file(s)`. Si una actualización de Reflex mueve lo que el lanzador neutraliza, el contenedor no arranca (mensaje `refusing to start`) en vez de volver a borrar: el smoke de `images.yml` y `Qualify/test_serve_backend.py` lo detectan antes. Desde Reflex 0.12 (m-25419925) una pestaña sólo abre su estado con la cookie firmada de su navegador: `REFLEX_SECRET_KEY` tiene que ser la misma en cada arranque. Ese deploy cierra todas las sesiones una vez: cada cliente vuelve a entrar. Sigue cerrando sesión: un cambio de esa llave, un release que agrega, quita o cambia el tipo de un campo público de `AuthState` (Reflex descarta el estado guardado cuyo esquema cambió) y una pestaña con sesión sin uso por más de `QUALIFY_SESSION_IDLE_SECONDS` (7 días por defecto, en `deploy/docker-compose.prod.yml`; las pestañas sin sesión, 1 h). La memoria se sigue liberando a la hora sin uso: lo que dura 7 días son los archivos de la pestaña con sesión, que se vuelven a leer cuando la pestaña reconecta (`Qualify/state_keepalive.py`).

**El estado guardado cruza releases.** Reflex sólo compara el esquema de los campos públicos de cada estado (`reflex/state.py`, `_to_schema`): si un campo público cambia, descarta ese estado guardado; una variable de backend (con guion bajo, p. ej. `_choice_ids` de `AuthState`) no entra en esa comparación y se carga tal como quedó guardada aunque el release haya cambiado su forma. Un release que cambie la forma de una variable de backend tiene que tolerar la forma vieja.

Se conservan los últimos 5 releases en `/opt/qualify/releases`, pero las imágenes, solo del **vivo y el sano anterior** (la lista exacta está abajo). Después del health check, `server-deploy.sh` borra las etiquetas de los demás shas y las `qualify-*:latest` que deja `just deploy`. También borra las imágenes colgadas y el caché de build de más de 24 h. Nunca toca volúmenes ni imágenes que no sean `qualify-*` (Pedidos, edge). Revertir a un sha más viejo vuelve a bajar sus imágenes de GHCR (m-24852229).

**Cuánto ocupa cada versión (m-25381468).** El servidor guarda cada capa dos veces: descomprimida y como blob comprimido. Hasta 2026-12-22, `qualify-app` llevaba dependencias, modelo y código en una sola capa, así que cualquier cambio sumaba 2,7 GB; y `qualify-render` sumaba 3,5 GB cuando cambiaba, porque un `chown -R` final copiaba todo otra vez. Ahora las dependencias y el modelo van en capas propias, antes del código, y las versiones con las mismas dependencias las comparten. Un cambio de `uv.lock`, del `pyproject.toml` o `README.md` de un paquete, de `package-lock.json` o de la imagen base sí baja de nuevo las capas pesadas. También pasa si GitHub borra el caché de build (límite de 10 GB por repositorio). `.github/scripts/check-release-layers.sh` revisa el tamaño en los workflows `images` y `render`.

**El disco al desplegar (m-25379838).** El disco de 38 GB se comparte con otro producto; el 2026-12-21 se llenó durante un deploy y Postgres quedó reiniciándose. Desde entonces `server-deploy.sh`:

1. **Sabe cuáles releases sirvieron.** Después de los chequeos de salud apunta `/opt/qualify/last-good` al release que acaba de desplegar y `/opt/qualify/previous-good` al que estaba antes en `last-good`. Volver a desplegar el mismo sha no los mueve, y un release que falla los chequeos nunca ocupa su lugar. La primera vez (todavía sin enlaces) toma `current` como `last-good` y el release más nuevo que aún tenga imágenes como `previous-good`.
2. **Poda antes de bajar.** Borra los `releases/.incoming-*` que hayan quedado, las imágenes `qualify-*` de todo sha que no esté protegido, las imágenes colgadas y el caché de build. Siempre protege el sha pedido, `current` y `last-good`; `previous-good` también, salvo que falte espacio. Sin `current` (primer despliegue) no borra ninguna imagen etiquetada. Ningún borrado usa `-f`: lo que use un contenedor se queda.
3. **Revisa el espacio libre** del sistema de archivos de `/opt/qualify`. Con menos de 10 GB (2 GB en un `rollback`, para no trabarlo en un incidente) suelta primero las imágenes de `previous-good` y vuelve a medir; si aún no alcanza, sale en rojo sin bajar nada. El mensaje dice cuánto hay y cuánto pide. Qué mirar: `df -h`, `docker system df`, los respaldos, los logs y lo que ocupe el otro producto. El mínimo se cambia con `QUALIFY_DEPLOY_MIN_FREE_GB` (entero, en GB) en `/opt/qualify/.env.prod`; en un `rollback` solo cuenta si es menor que 2. Un valor que no sea entero se ignora con un aviso. No se revisa si todas las imágenes del sha pedido ya están en el disco (volver al release anterior).
4. **Un deploy que falla antes del `up`** (bajar imágenes, sacar el bundle, `migrate`) borra las imágenes que esa corrida bajó, su directorio temporal y el release que haya creado, salvo que el sha pedido sea el que está corriendo. Las imágenes que ya estaban en el disco se quedan: un `deploy` del release anterior que falle en `migrate` no pierde la copia para el `rollback`. Después del `up` no borra nada.

Un merge **no** actualiza la copia instalada en el servidor. Después de mergear un cambio a este script hay que reinstalarlo, desde un release que ya lo traiga: `install -D -m 755 deploy/server-deploy.sh /opt/qualify/bin/server-deploy.sh` (en el servidor, dentro de `/opt/qualify/current`; §7.1, paso 2).

Revertir código es re-desplegar un SHA anterior; **revertir un esquema no**: si un release trajo una migración, el anterior debe ser compatible con el esquema nuevo (expandir → contraer en dos deploys), o restaurar un respaldo (§8).

Cambiar un secreto (llaves de proveedores: Scrape Creators, Anthropic, HeyGen, BytePlus, Meta…): ponerlo en el `.env` local y empujarlo desde la Mac, sin desplegar código:

```bash
just env-push qualify-prod --dry-run SCRAPECREATORS_API_KEY   # compara huellas, no escribe
just env-push qualify-prod SCRAPECREATORS_API_KEY             # escribe y recrea
```

Copia las claves nombradas (y sólo ésas) del `.env` local a `/opt/qualify/.env.prod`, deja un respaldo `.env.prod.bak-<UTC>` (se guardan los 10 más recientes) y corre `dc up -d --no-build`: Compose incluye el `env_file` en el hash de configuración de cada servicio, así que recrea exactamente los que leen `.env.prod` (`api`, `reflex`, `calendar-worker` si está activo) y no toca `postgres`, `redis` ni `caddy`. Los valores viajan por el stdin de ssh, nunca por argumentos ni por la terminal; la salida sólo muestra una huella sha256 de 8 caracteres por clave. Desde un worktree lee el `.env` del checkout principal (o el de `QUALIFY_ENV_SOURCE`).

Se niega, a propósito, con: contraseñas de base de datos y `QUALIFY_PUBLIC_URL` (necesitan `migrate` o reconstruir: editar `.env.prod` y `just deploy`; el `migrate` es lo que aplica una contraseña cambiada a su rol, y `QUALIFY_PUBLIC_URL` está horneada en el frontend estático), `QUALIFY_DEV_FERNET_KEY` (rotarla deja indescifrables todas las credenciales OAuth guardadas) y `COMPOSE_*`, `QUALIFY_IMAGE_PREFIX` y `QUALIFY_IMAGE_TAG` (cambian la forma del stack, no un secreto). `QUALIFY_IMAGE_LAYER` y `QUALIFY_IMAGE_LAYER_TENANTS` no eligen imagen: son interruptores de la app y pasan por `env-push` como cualquier otra clave.

### 7.1 Deploy desde GitHub Actions (CD) — opcional, lo activa el fundador

Con esto montado, Actions construye para un commit de `main` tres imágenes y las publica en GHCR (`ghcr.io/attitudefactory/qualify-{app,web,deploy}:<sha>`). `qualify-deploy` lleva sólo el directorio `deploy/` de ese commit. El servidor hace `pull`, toma el compose y los scripts del release de `qualify-deploy`, y corre `migrate` → `up`. **Nunca compila en producción.** El workflow es `.github/workflows/deploy.yml` y el lado del servidor es `deploy/server-deploy.sh`. `just deploy` desde la Mac sigue funcionando igual y se puede alternar con el CD.

Montaje (una vez):

1. **Llave de deploy, sólo para esto.** En la Mac:
   ```bash
   ssh-keygen -t ed25519 -N '' -C qualify-ci-deploy -f ~/.ssh/qualify_ci_deploy
   ```
2. **Script fijo en el servidor.** Hacer primero un `just deploy` de un `main` que ya incluya `deploy/server-deploy.sh`, y después:
   ```bash
   ssh deploy@<IP> 'install -D -m 755 /opt/qualify/current/deploy/server-deploy.sh /opt/qualify/bin/server-deploy.sh'
   ```
   Vive fuera de `releases/` a propósito: un deploy no puede reemplazar el comando que la llave tiene permitido. **Si el script cambia en el repo, hay que reinstalarlo con el mismo comando** (ojo: entre el 2026-10-09 y el 2026-10-24 nadie lo reinstaló y el servidor corrió una copia sin soporte de render ni la poda nueva; m-24852229) (el CD toma el compose y los scripts de cada release del bundle, pero ejecuta siempre esta copia fija). Detalle que el script ya contempla (2026-10-09): un `just deploy` desde la Mac entra como root y deja su release en `releases/` propiedad de root; la poda de releases viejas del CD, que corre como `deploy`, la hace entonces a través de un shell root de la imagen `qualify-web`, y va después del health check para que una limpieza nunca ponga en rojo un deploy que ya sirve.
3. **Restringir la llave** en `~deploy/.ssh/authorized_keys` del servidor, en **una** línea:
   ```
   command="/opt/qualify/bin/server-deploy.sh",restrict ssh-ed25519 AAAA…(contenido de qualify_ci_deploy.pub)… qualify-ci-deploy
   ```
   Esa llave sólo puede pedir `deploy <sha>`: sin shell, sin túneles, sin pty, y sin mandar archivos. El compose y los scripts del release salen de `qualify-deploy:<sha>` en GHCR, nunca de quien tiene la llave. **Límite real:** la llave despliega cualquier commit que el CI haya publicado; publicar en GHCR exige permiso de escritura en el repositorio, que ya alcanza para cambiar lo que corre en producción. `deploy` está en el grupo `docker` (equivale a root), y por eso importa que la llave no pueda pedir nada más.
4. **Permiso de lectura de GHCR en el servidor.** Las imágenes son privadas. Crear un token *classic* con sólo `read:packages` (GitHub Packages no acepta tokens *fine-grained*), con vencimiento, y:
   ```bash
   ssh deploy@<IP> 'docker login ghcr.io -u <usuario-github> --password-stdin' <<<"<token>"
   ```
5. **Secretos del repositorio** (*Settings → Secrets and variables → Actions*):

   | Secreto | Valor |
   |---|---|
   | `QUALIFY_DEPLOY_SSH_KEY` | contenido de `~/.ssh/qualify_ci_deploy` (la mitad **privada**) |
   | `QUALIFY_DEPLOY_SSH_TARGET` | `deploy@<IP>` |
   | `QUALIFY_DEPLOY_SSH_KNOWN_HOSTS` | salida de `ssh-keyscan -t ed25519 <IP>`, después de comparar su huella con `ssh deploy@<IP> ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` |

6. **Primer deploy manual:** *Actions → deploy → Run workflow* (ref `main`). Debe terminar con los tres chequeos `ok` en el servidor y el smoke externo en verde.
7. **Aviso en el grupo `Qualify-devs` (Lark):** el job `notify` publica una tarjeta por cada deploy intentado (`.github/scripts/deploy_notify.py`): resultado (✅/❌ y en qué etapa), commit con su PR y autor, quién lo disparó (merge, manual o diario), acción (deploy/rollback), duración de `resolve` → `images` → `deploy` con el paso que falló, y botones a la corrida y a la app. Solo habla Lark (bot personalizado; ya no hay respaldo de Cliq). Para activarlo: en Lark, grupo *Qualify-devs → ⚙ Configuración → Bots → Añadir bot → Bot personalizado*, nombre «Qualify deploy»; en *Configuración de seguridad* marcar **Palabras clave personalizadas** = `Deploy` (todos los títulos la llevan) o **Verificación de firma** y copiar el secreto; copiar la URL del webhook. En GitHub, secreto `DEVOPS_WEBHOOK_URL` = `https://open.larksuite.com/open-apis/bot/v2/hook/<token>` y, si se eligió firma, `DEVOPS_WEBHOOK_SECRET`. Sin `DEVOPS_WEBHOOK_URL` el job sólo deja un aviso; un fallo o rechazo de Lark (responde 200 con `code ≠ 0`) deja un *warning* y nunca falla el deploy. El secreto `CLIQ_DEVOPS_WEBHOOK_URL` ya no se lee: borrarlo.
8. **Opcional, deploy automático:** variable de repositorio `QUALIFY_AUTO_DEPLOY`. Con `merge` (o `true`) despliega cada push a `main`, es decir, cada merge. Con `daily` despliega una vez al día (07:23 UTC), solo si `main` cambió. Con cualquier otro valor no despliega solo. Comandos y calendario en el README, sección «Operación en producción».

### Avisos al chat de cada épica (m-24822994)

El mismo job `notify` puede enviar además un mensaje por chat de épica. Lee los `m-<id>`
del commit y su PR y, si encuentra un despliegue anterior exitoso entre las últimas cinco
corridas exitosas, los commits incluidos desde ese destino. El destino anterior se toma del
paso de despliegue, no del `head_sha` de Actions (un deploy manual puede usar otro commit).
Consulta los Issues en Meegle, su campo **Feature** y el grupo de cada Feature. Dos épicas
que comparten chat reciben un solo mensaje, con sus tickets. No mueve estados en Meegle.

Un webhook de bot personalizado solo sirve para su grupo original. Para este envío se usa
una **aplicación de Lark con capacidad de bot**, permiso `im:message:send_as_bot` y membresía
en cada chat de épica. No se usa el token personal de un desarrollador. El plugin de Meegle
debe poder leer los Issues y Features del espacio Qualify, actuando como el usuario configurado.

Configurar en GitHub Actions, sin poner valores secretos en el repositorio:

| Tipo | Nombre | Contenido |
|---|---|---|
| Variable | `DEPLOY_MEEGLE_PLUGIN_ID` | ID del plugin de Meegle |
| Variable | `DEPLOY_MEEGLE_USER_KEY` | Miembro del espacio autorizado para las lecturas |
| Secreto | `DEPLOY_MEEGLE_PLUGIN_SECRET` | Secreto del plugin |
| Variable | `DEPLOY_LARK_APP_ID` | ID de la aplicación de Lark |
| Secreto | `DEPLOY_LARK_APP_SECRET` | Secreto de la aplicación |
| Variable | `DEPLOY_EPIC_NOTIFICATIONS` | `true` para habilitar; apagado por defecto |
| Variable | `DEPLOY_EPIC_DRY_RUN` | `true` resuelve los chats sin enviar mensajes |

Primero activar ambos interruptores para comprobar en el log la relación chat/épicas sin
enviar nada. Después desactivar `DEPLOY_EPIC_DRY_RUN` y desplegar un PR con un ticket ligado
a una épica cuyo chat incluya al bot; comprobar un mensaje con el resultado y el enlace a
la corrida. El envío usa una clave por corrida/intento/chat para deduplicar reintentos.
Una repetición de Actions es otro intento y puede producir otro aviso.

Si no hay destino anterior, un rollback o una divergencia, solo se enruta el commit destino.
El rango se limita a 100 commits y 100 tickets: un rango truncado cancela los avisos por
épica, con un warning, en lugar de presentar una lista parcial como completa. Los tickets
sin épica/chat quedan identificados en el log. Sin credenciales, ante un error de Meegle o
si el bot no está en un chat, el despliegue mantiene su resultado y el aviso general a
Qualify-devs sigue funcionando. Un rechazo en un chat no impide intentar los restantes.
No se añade ningún job ni trigger de Actions; las llamadas van en el presupuesto de tres
minutos del job existente. Los cambios de estado de tickets de Meegle son otra integración
(`QUALIFY_MEEGLE_NOTIFY_WEBHOOK_URL`), no se activan con estos interruptores.

Operación:

| Tarea | Cómo |
|---|---|
| Desplegar un commit | *Run workflow* con su sha o rama |
| Revertir | *Run workflow* con el sha anterior (sus imágenes siguen en GHCR). Si entre medio hubo una migración, marcar **`skip_migrate`**: la imagen vieja no conoce la revisión nueva y `alembic upgrade` fallaría con `Can't locate revision` (comprobado). Sólo es seguro porque las migraciones son expandir → contraer. Con `just deploy <sha-anterior>` desde la Mac pasa lo mismo y no hay atajo: el rollback a través de una migración se hace por el workflow |
| Si fallan los chequeos después del `up` | el release nuevo ya está corriendo y `current` apunta a él; el workflow queda en rojo. Revertir como arriba |
| Ver qué imágenes corren | `cat /opt/qualify/current/deploy/release.env` |
| Comandos a mano en el servidor | el alias `dc` de arriba, que ya agrega `--env-file deploy/release.env` cuando existe (sin él, Compose buscaría `qualify-app:latest` y compilaría en el servidor) |

Límites:
- **Perfil `render`:** desde m-24803289 el workflow publica `qualify-render:<sha>` (arm64) en cada deploy. Si `COMPOSE_PROFILES` incluye `render`, `server-deploy.sh` también la baja y, después del `up`, espera hasta ~2,5 min a que el contenedor quede `healthy` (bundle de Remotion listo); si no, el deploy sale en rojo con el release ya vivo, como cualquier chequeo. Un sha anterior a ese PR no se puede desplegar con el perfil activo (no tiene imagen de render): el script lo dice antes de tocar nada. Activarlo son dos pasos del fundador: agrandar el servidor (abajo) y agregar `COMPOSE_PROFILES=render` a `/opt/qualify/.env.prod`.
- **`calendar-worker`:** siempre activo desde 2026-10-21 (m-24828928); cada despliegue lo recrea como a los demás workers. Los perfiles (hoy sólo `render`) salen sólo de `.env.prod`.

### Recuperación tras un corte SSH

El 2026-10-28, las corridas `40736452537`, `40703787353` y `40698758681` perdieron
la conexión SSH con salida 255 entre 4,5 y 5 minutos después de anunciar `Pulling`.
Las imágenes ya se habían construido y publicado; el log no mostró migraciones ni
arranque de servicios. Los pulls silenciosos y ese intervalo son compatibles con un
corte por inactividad, pero no confirman su causa ni qué terminó ejecutándose en el servidor.

El workflow envía keepalives SSH cada 15 segundos y tolera seis respuestas ausentes,
limita la conexión inicial a 15 segundos y hace un solo intento. Mantiene la comprobación
estricta de la clave del servidor y el límite de 20 minutos del job completo. No necesita
reinstalar `server-deploy.sh`, cambiar secretos ni preparar el servidor.

Una salida 255 deja el despliegue en rojo con **resultado remoto desconocido**: el proceso
puede haber seguido trabajando tras perderse la conexión. No se repite automáticamente.
Antes de decidir un reintento:

1. Desde un equipo con el alias y la clave del servidor ya verificados, ejecutar
   `just deploy-status qualify-prod`. Si falta ese acceso, recuperar su configuración
   confiable; no desactivar la verificación de claves.
2. Verificar el SHA real con `/opt/qualify/current/deploy/release.env` y las imágenes de
   los contenedores que muestra `deploy-status`, además de su salud. El enlace `current`
   puede seguir en el release anterior mientras continúa el pull o la migración;
   un HTTP 200 por sí solo tampoco identifica el release.
3. Confirmar por el acceso operativo confiable si el despliegue sigue activo, usando
   estado y logs antes de intervenir. El comando del servidor toma `.deploy.lock`,
   pero un corte SSH no demuestra que haya liberado ese bloqueo ni detenido sus hijos.
   Con el estado reconciliado, decidir si hace falta un nuevo despliegue por la ruta documentada.

Los errores del comando remoto conservan su salida y también detienen el workflow.
Los keepalives reducen el riesgo de un corte por inactividad; no garantizan recuperar
una conexión reiniciada ni convierten un fallo de migración o salud en éxito.

### 7.2 `reels-worker`: «Ideas para tus reels» (ADR 42 R8, m-24854855)

**Qué hace.** Cada lunes desde las 06:00 en la zona horaria de cada negocio (`tenants.timezone`), y durante 24 h, deja en cola la corrida semanal de cada marca cuyo dueño abrió la pantalla en los 14 días anteriores (`brand_reel_activity`) y que ya tiene su búsqueda de cuentas hecha y alguna cuenta para leer. Además ejecuta las corridas en cola de a una. Hoy todas son semanales: también la primera de una marca, que se encola cuando el dueño abre la pantalla por primera vez. Cuando exista el botón para pedir una búsqueda (R9), esas irán antes que las semanales. **Una corrida paga** créditos de ScrapeCreators y llamadas a Claude. Lo que acota el gasto hoy:

- un intento lee como mucho ~88 créditos (12 cuentas × 4 páginas + 40 transcripciones);
- un intento repetido no vuelve a leer una cuenta leída en las últimas 24 h (página 1) o 72 h (los 30 días), ni paga dos veces una transcripción o un veredicto;
- los topes de cada negocio (R5): 150 créditos en su día y 600 en su mes, en su hora local. Cada lectura pagada se anota antes de salir al negocio de la corrida (también la corrida de 90 días del operador), y la que pasaría el tope no se hace: la corrida queda `budget_stopped` (si era una transcripción, solo se dejan de pagar transcripciones). La anotación es 1 crédito antes de cada llamada y la diferencia después si el proveedor cobró más, así que la cuenta puede pasarse, nunca quedarse corta;
- la puerta medida (R2): su interruptor, su piso de 500 créditos y su parada ante un 402.

El worker no tiene interruptor propio: la pantalla solo muestra lo que guardan las corridas, así que con el worker apagado no habría ideas nuevas.

**Antes del merge (fundador).** El worker elige qué corrida sigue con su propio rol de base de datos, `qualify_reels_worker`: de los negocios solo lee unas columnas (migración 0134) y escribe únicamente las dos tablas globales del análisis de reels (0119). Su contraseña tiene que estar en el servidor antes del deploy que trae R8:

```bash
# 1. En el .env local del checkout principal:
#    QUALIFY_DB_REELS_WORKER_PASSWORD=<openssl rand -hex 24>
# 2. Llevarla al servidor sin reiniciar nada (env-push la rechaza a propósito: la contraseña
#    de un rol la aplica `migrate` en el siguiente deploy):
just env-stage qualify-prod --dry-run QUALIFY_DB_REELS_WORKER_PASSWORD
just env-stage qualify-prod QUALIFY_DB_REELS_WORKER_PASSWORD
```

No hace falta nada más: `SCRAPECREATORS_API_KEY` y `QUALIFY_ANTHROPIC_API_KEY` ya están en `.env.prod`. Sin la contraseña el servicio arranca igual pero **no corre ninguna búsqueda**: el rol queda sin poder iniciar sesión y cada pasada deja `reels.worker.schedule_failed`, `recover_failed`, `retry_failed`, `drain_failed` y `next_failed` en el log, y `purge_failed` una vez al día (cada uno, como mucho una vez por minuto, sin reinicios en bucle).

**Después del deploy.**

```bash
dc ps reels-worker
dc logs --tail=100 reels-worker        # «reels.worker.start scope=all-tenants …», sin «_failed»
dc exec postgres psql -U qualify_owner qualify -c \
  "SELECT trigger, status, count(*) FROM brand_reel_runs GROUP BY 1, 2 ORDER BY 1, 2;"
```

Las filas de `brand_reel_runs` tienen que pasar de `queued` a `ok` en minutos (o a `check_failed` / `budget_stopped` / `error`). Si se quedan en `queued`, mirar `dc logs reels-worker`: casi siempre es la contraseña del rol. Una corrida `check_failed` (Claude caído, sin clave, sin brief) vuelve sola a la cola 15 min después, hasta 3 intentos (decisión del fundador del 2026-11-04), si es la última corrida de la marca y terminó hace menos de 24 h; el reintento solo paga la revisión de Claude, porque lo leído y lo transcrito ya está guardado. Después del tercero, o pasado ese día, espera al lunes siguiente.

**Videos de las ideas en R2.** Cuando una corrida termina `ok`, el worker pasa sus ideas al análisis compartido de los reels (ADR 44, VE-04a) para que «Replicar con mi marca» funcione toda la semana (decisión del fundador del 2026-11-04). Baja del CDN de la red el video de cada idea mientras su enlace sirve (gratis; como mucho 80 MiB, a un archivo temporal), lo deja en hasta 60 s sin audio y sin recodificar (remux con PyAV) y lo guarda en `public/reel-analyses/…` con las `QUALIFY_R2_*` de siempre: no hace falta ningún secreto nuevo. Además, cada pasada atiende la cola de ese análisis (lo mismo que `just reel-analysis-tick`): lo que pidió un negocio y lo que quedó por bajar. Nunca llama a ScrapeCreators; a Claude Haiku solo con el interruptor de VE-04c (abajo). `public/` quiere decir «sin negocio», no «abierto»: nada sirve esos videos por URL. A los 30 días se borran solos (al arrancar y una vez al día; el compose fija `QUALIFY_REEL_PURGE_EXECUTE: "1"`). La fecha de borrado queda en la fila antes de subir el archivo, así que ningún video queda en R2 sin fecha, aunque el proceso muera a mitad de camino. Para ver qué se borraría, o borrarlo ya:

```bash
dc run --rm reels-worker python -m qualify_api.referentes.reel_retention            # solo informa
dc run --rm reels-worker python -m qualify_api.referentes.reel_retention --execute  # borra
```

Comprobación después de la primera corrida `ok`:

```bash
dc exec postgres psql -U qualify_owner qualify -c \
  "SELECT status, stage, error_code, source_key IS NOT NULL AS guardado, count(*)
     FROM public_reel_analyses GROUP BY 1, 2, 3, 4;"
```

Con el interruptor de VE-04c apagado lo normal es `queued | downloading | | t` (video guardado, sin describir); prendido, `ok | done | | t` (descrito). Un `failed` dice por qué en `error_code` (`source_expired`, `source_unavailable`, `source_too_large`, `source_unreadable`, `model_failed`, `model_output_cut`). Una fila cuyo video ya se borró no la toma ningún paso (ni la descarga ni la descripción): se queda como está.

**Gasto automático nuevo: la ficha de cada idea con Claude Haiku (VE-04c, m-24921058).** Solo si `.env.prod` tiene `QUALIFY_REEL_ANALYSIS_DESCRIBE=1` (apagado por defecto, aunque esté la clave de Anthropic; cambiarlo pide reiniciar el `reels-worker`). Prendido, cada idea nueva de una corrida `ok` se describe con Haiku; las que ya tienen ficha se reusan y no cuentan. Lo que acota ese gasto, sin cambiar nada de lo que decidió ADR 44:

- 1 llamada por reel (a lo sumo 2: un reintento; una respuesta cortada por el tope, `model_output_cut`, no se reintenta), ≈ USD 0,0055 por reel normal y como mucho USD 0,0151 por llamada (32 fotogramas y 16.000 tokens de salida; el tope crece con los fotogramas desde 9.000, m-24993025);
- como mucho 10 análisis nuevos por corrida (`QUALIFY_REEL_ANALYSIS_PER_RUN`), y una corrida deja 6 a 8 ideas;
- 1.500 llamadas al día para toda la flota (`QUALIFY_REEL_ANALYSIS_FLEET_DAILY`), contadas antes de cada llamada: es el techo de todo, también de lo que pidan los negocios desde la pantalla (50 pedidos al día por negocio); como mucho ≈ USD 22,6 al día (1.500 × 0,015045). Llegado el tope, la fila espera 15 min sin llamar.

Estimación con 4 marcas activas: 4 corridas semanales × ≤ 8 ideas nuevas = ≤ 32 reels por semana: ≈ USD 0,18 por semana (≈ USD 0,75 al mes) normal, ≤ USD 0,97 por semana (≈ USD 4,20 al mes) en el peor caso (2 llamadas de USD 0,0151 por reel: una respuesta sin herramienta sí se reintenta). Menos si varias marcas comparten reels: la ficha es una sola para todos. El costo queda en la fila global (`public_reel_analyses.cost_usd`) y en Langfuse, nunca en el libro de consumo de un negocio (decisión 10 de la épica) ni en los créditos de R5; además se suma, como dato, al `cost_usd` de la corrida que lo disparó. Para ver lo gastado:

```bash
dc exec postgres psql -U qualify_owner qualify -c \
  "SELECT date_trunc('day', finished_at) AS dia, count(*), sum(model_calls), sum(cost_usd)
     FROM public_reel_analyses WHERE finished_at > now() - interval '7 days' GROUP BY 1 ORDER BY 1;"
```

**Portadas de las ideas en R2 (ADR 42 R12, m-24854859).** En la misma corrida `ok`, antes de los videos, el worker copia la portada de cada idea (nunca la de un simple candidato) a `public/reel-covers/<red>/<reel>.jpg`: la baja del CDN de la red mientras su enlace sirve (gratis; solo los dominios del CDN, https por el 443, sin redirecciones, 8 s, como mucho 3 MB), la deja en un JPEG de 720 px como mucho, calidad 80 y sin metadatos, y la sube con las mismas `QUALIFY_R2_*`. Una portada por reel para todos los negocios: si otro negocio ya la copió, solo se anota que se volvió a usar. La pantalla la pide con una firma del reel (`/avatar/reel/<red>/<reel>?s=…`; sin firma, un 404 que no toca R2) y el proceso `reflex` la lee de R2 con las `QUALIFY_R2_*` que ya recibe, con un cliente propio que se rinde pronto (2 s para conectar, 5 s para leer, sin reintentos) y en sus propios hilos; sin copia, muestra la portada en vivo del CDN mientras su enlace sirve, sin guardarla, y si no, el dibujo de reserva. Una portada se borra 30 días después de la última idea que la usó, en la misma pasada diaria y con el mismo `QUALIFY_REEL_PURGE_EXECUTE`: en una sola transacción con la fila bloqueada, primero se limpia la fila, luego se borra el objeto, se vuelve a listar y al final se confirma, así que si R2 falla, o el objeto sigue ahí, la fila queda como estaba. Si el bucket se niega a borrar (una regla de bloqueo o de permisos), la pasada de portadas se detiene en la primera, deja una sola línea ERROR con el código y no limpia nada; al día siguiente lo intenta de nuevo, igual que la de los videos (VE-12). Aceptado (revisión de R12): si la subida a R2 sale bien y falla la escritura en la base, queda un objeto que ninguna fila nombra; la próxima copia del mismo reel lo adopta sin volver a subirlo (la clave es la del reel, y el bucket de producción no deja sobrescribir un objeto) y, si no hay otra, es una imagen pública pequeña (≈100 KB, sin negocio en la clave) que ninguna purga alcanza. `reel_retention` (y `just reel-purge`) informa o borra videos y portadas juntos. Para ver cuántas hay:

```bash
dc exec postgres psql -U qualify_owner qualify -c \
  "SELECT count(*) FILTER (WHERE cover_r2_key IS NOT NULL) AS copiadas,
          count(*) FILTER (WHERE cover_url IS NOT NULL) AS con_enlace FROM public_reels;"
```

La carpeta vieja `avatars/reels/` del volumen `avatars` (copias en disco de antes de R12) ya no se escribe ni se lee. Vaciarla es opcional y necesita el sí del fundador; para medirla antes: `dc exec reflex du -sh /data/avatars/reels`.

**Límite conocido: «Replicar» apagado en algunas ideas.** Si otro negocio leyó la misma cuenta hasta 72 h antes, la corrida no la vuelve a leer (no paga dos veces) y el enlace al video que tiene ya pasó de 20 h: no se puede bajar, no queda copia y esa idea muestra «Replicar» apagado toda la semana. Arreglarlo costaría créditos (volver a leer la primera página de esas cuentas); queda como límite conocido hasta que el fundador decida si se paga (ADR 42, enmienda del 2026-11-04, punto 9).

**Parar el gasto sin desplegar:** `QUALIFY_SCRAPECREATORS_PAID=0` en el `.env` local y `just env-push qualify-prod QUALIFY_SCRAPECREATORS_PAID`. La puerta medida deja de llamar al proveedor y cada corrida termina `budget_stopped` con lo ya guardado. Para detener el servicio: `dc stop reels-worker` (las corridas esperan en cola).

**Cortes.** Un deploy le da 120 s (`stop_grace_period`) para devolver a la cola la corrida en curso. Si está revisando con Claude, la devuelve enseguida y guarda las respuestas que lleguen después. Si está bajando transcripciones, espera las que ya pidió (como mucho 2 × 45 s). Si el proceso muere de golpe, la corrida vuelve sola a la cola a los 30 min. Después de 3 intentos queda en `error` hasta la corrida del lunes siguiente: todavía no hay un botón para reintentarla.

**Memoria:** `mem_limit` 384m. Medido el 2026-11-04 en Linux (la imagen de dependencias, arm64, Python 3.12, PyAV 19, sin red) con un reel sintético de 60 s a 1080×1920 y 30 fps (34,7 MiB): el proceso con todo lo que carga el worker queda en ~150 MiB; bajar, hacer el remux y subir a R2 (boto3 de verdad contra un receptor local) suma ~19 MiB con el primer reel y se estabiliza en +31 MiB después de 9 (pico 181 MiB, ~1,3 s por reel). Lo demás es margen para la corrida (Claude y ScrapeCreators, no medidos de nuevo aquí). Confirmarlo en el servidor con `docker stats` después de las primeras corridas reales.

**En local, siempre con `--tenant`:**

```bash
just reels-tick --tenant <uuid> --dry-run    # qué corridas semanales dejaría en cola ahora; no escribe nada
just reels-tick --tenant <uuid>              # una pasada: PAGA de verdad, salvo con QUALIFY_SCRAPECREATORS_PAID=0; no guarda videos de las ideas (eso lo hace solo el servicio --all-tenants)
just reel-analysis-tick                      # una pasada de la cola del análisis: baja del CDN y guarda en R2 DE VERDAD
just reel-purge                              # qué videos de más de 30 días y portadas sin usar en 30 días se borrarían
just reel-purge --execute                    # borrarlos (no son de ningún negocio: sin --tenant)
```

### 7.3 Traer a «Tu semana» lo publicado antes desde «Publicar» (m-25019220)

**Qué hace.** Las publicaciones hechas desde «Publicar» antes de la migración 0159 no tienen pieza ni evento, así que no salen en «Tu semana». Entre ellas están las 9 imágenes del 2026-11-13. `just publish-backfill` crea, por cada una, la pieza (en «Aprobados») y su evento publicado a la hora en que salió. Además guarda la dirección de Instagram, que es lo que hace aparecer «Ver en Instagram». Nunca publica, reintenta ni cambia una publicación. De Graph solo lee, una lectura por publicación, y deja a Interacciones al menos 100 de las 200 lecturas por hora de la cuenta.

Cada pieza sale de una de dos formas:

- **Con el archivo original**, cuando se sabe sin duda cuál subió «Publicar». La pieza queda reutilizable («Lista para programar»).
- **Con la copia de Instagram**, cuando hay dudas. Nunca se adjunta un archivo que podría ser de otra publicación. La pieza queda solo para ver: en «Aprobados» dice «Ya salió» con el botón «Ver», y no aparece en «Por programar». Un reel con dudas se salta y se informa.

Los detalles de cómo se decide están en el anexo técnico al final de esta sección.

**Antes.** Tiene que estar desplegada la migración 0160: sin ella la base rechaza guardar la dirección de Instagram en una publicación ya terminada. Buscar el id del negocio:

```bash
dc exec postgres psql -U qualify_owner qualify -c \
  "SELECT id, name FROM tenants WHERE name ILIKE '%bianki%';"
```

**1. Prueba en vivo (ADR 25): una sola lectura de Graph. Solo anota esa lectura en el presupuesto de la hora.**

```bash
dc exec api python -m qualify_api.planner.publish_backfill --tenant <tenant-bianki> --probe
```

Se espera `result=readable`, `media_type=IMAGE`, `permalink=https://www.instagram.com/p/…/` y `media_url=present (… cdninstagram.com)`. Las direcciones firmadas nunca se imprimen. Con `--attempt <uuid>` se prueba una publicación concreta.

**Si sale `result=unreadable`, no sigas:** reconecta la cuenta de Instagram en «Tus redes» (vuelve a dar los permisos) y repite la prueba hasta que salga `readable`.

**2. Ensayo (por defecto): no escribe en la base ni en R2 y no llama a Graph.**

```bash
dc exec api python -m qualify_api.planner.publish_backfill --tenant <tenant-bianki> --since 2026-11-13
```

Imprime una línea por publicación. `why` empieza por la regla que decidió:

- `action=original why="window: <archivo>: only file in the window, …"`: archivo original de una publicación suelta.
- `action=original why="burst 3/9: <archivo>: file 3/9 of the burst, …"`: archivo original de una ráfaga «Una por una».
- `action=instagram_copy why="doubtful: <motivo>; burst of 9: <motivo>"`: copia de Instagram, con el motivo de cada regla.
- `carousel_children`, `attempt_key` y `skip`: carrusel, intento con su archivo ya anotado, o se salta (con el motivo).

Cada línea trae además `permalink=would_read`. Al final aparece el total por acción. Dos ensayos seguidos imprimen lo mismo.

**Detente si** las 9 imágenes del 2026-11-13 no salen todas como `action=original`, sea con `burst 1/9` … `burst 9/9` o con `window`. Por ejemplo, si alguna dice `instagram_copy` o `skip`, o si son más o menos de 9. En ese caso no ejecutes: copia la salida completa del ensayo y repórtala.

**Antes de ejecutar, ten en cuenta que las copias de Instagram quedan en R2 para siempre.** Cada publicación con `action=instagram_copy` guarda una imagen de hasta 8 MB en `t/<negocio>/media/<cuenta>/ig-<id>`, y el bucket de producción no deja borrar nada bajo `t/`. «Deshacer» quita las piezas, pero no esas copias.

**3. Ejecutar.**

```bash
dc exec api python -m qualify_api.planner.publish_backfill --tenant <tenant-bianki> --since 2026-11-13 --execute
```

Cada línea agrega `result=recorded` y `permalink=filled`, o por qué no se guardó la dirección: `ignored`, `unreadable` o `connection not readable`. Si sale `unreadable` o `connection not readable`, reconecta la cuenta en «Tus redes» y vuelve a correr el mismo comando. Si se agota la parte de la hora que le toca (100 lecturas), termina con `stopped: … N publication(s) left`: repite el mismo comando una hora después y sigue donde quedó. Repetirlo no duplica nada. Opciones: `--connection <uuid>` para una sola cuenta y `--limit 50` (máximo 500).

**De aquí en adelante.** Lo que se publique desde «Publicar» entra solo a «Tu semana», como ya hacía. La dirección de Instagram la completa el `calendar-worker` en su pasada de cada minuto. Usa como mucho 50 de las 200 lecturas por hora de la cuenta, para no dejar sin lecturas a Interacciones. Si Instagram no responde, reintenta solo en los primeros 10 minutos y en tres ventanas de 3 minutos (a la 1 h, a las 6 h y a las 24 h), y después no insiste más. Para esto, el `calendar-worker` tiene que estar encendido.

**Deshacer.** Lo que escribió `--execute`:

1. Las piezas y sus eventos. Se borran con esto (solo las de `publish-backfill-v1` de ese negocio; todo o nada):

```bash
dc exec -T postgres psql -U qualify_owner qualify -v ON_ERROR_STOP=1 -v t="'<tenant-bianki>'" <<'SQL'
BEGIN;
SET LOCAL row_security = off;
CREATE TEMP TABLE bf ON COMMIT DROP AS
  SELECT id, brief_id FROM content_drafts
   WHERE tenant_id = :t AND pipeline_version = 'publish-backfill-v1';
DELETE FROM calendar_event_tags WHERE event_id IN
  (SELECT id FROM calendar_events WHERE post_id IN (SELECT id FROM bf));
DELETE FROM calendar_events WHERE post_id IN (SELECT id FROM bf);
UPDATE content_drafts SET active_version_id = NULL, selected_variant_id = NULL
 WHERE id IN (SELECT id FROM bf);
DELETE FROM copy_variants   WHERE draft_id IN (SELECT id FROM bf);
DELETE FROM image_assets    WHERE draft_id IN (SELECT id FROM bf);
DELETE FROM piece_versions  WHERE draft_id IN (SELECT id FROM bf);
DELETE FROM content_drafts  WHERE id IN (SELECT id FROM bf);
DELETE FROM content_briefs  WHERE id IN (SELECT brief_id FROM bf);
COMMIT;
SQL
```

   Si otra función ya usó una de esas piezas (un envío por WhatsApp, por ejemplo), el borrado falla por la clave foránea y no se borra nada. En ese caso decide el fundador.

2. Las direcciones de Instagram (`publish_attempts.permalink`) **se quedan**: la base solo deja pasar una vez de vacío a una dirección (0160) y nunca al revés. Son un dato verdadero de la publicación.

3. Las copias de Instagram en R2 (`t/<negocio>/media/<cuenta>/ig-<id>`) **se quedan** (ver el aviso antes del paso 3): el bucket de producción no deja borrar ni sobrescribir nada bajo `t/`. Pesan como mucho **8 MB cada una** (el tope de la descarga), una por publicación dudosa. Si se vuelve a ejecutar, se reusan sin subirlas otra vez. Los archivos originales de «Publicar» no se tocan nunca.

**Anexo técnico: cómo se elige el archivo.** El archivo que subió «Publicar» sigue en R2 (`t/<negocio>/media/<cuenta>/<32 hex>`), pero la fila vieja no dice cuál es. Solo se usa si alguna de estas dos reglas lo da por inequívoco:

- **Ventana** (publicaciones sueltas). Tiene que cumplir todo esto:
  - es el único archivo de «Publicar» sin usar subido entre 5 s después del intento anterior de esa cuenta y 5 s después del propio, como mucho 120 s antes;
  - también es el único sin usar en los 30 min anteriores (sin pasar del intento anterior), así que un archivo suelto que nunca se publicó no le gana al verdadero de una subida lenta;
  - ningún intento vecino empezó a menos de 30 s;
  - sus bytes son un JPEG de hasta 8 MB, o un video si es un reel.
- **Ráfaga** («Una por una»: intentos de la misma cuenta separados por menos de 30 s, también los fallidos). Se cuentan, por un lado, los intentos sueltos de la ráfaga que todavía no tienen archivo y, por otro, los archivos sin usar subidos entre el comienzo de la ráfaga y 5 s después de su último intento. Solo se emparejan por orden (el 1.º archivo con el 1.º intento, y así) si se cumple todo esto:
  - hay la misma cantidad de archivos que de intentos;
  - no hay dos archivos del mismo segundo;
  - cada archivo es del tipo de su intento;
  - cada archivo se subió después de que empezara el intento anterior, sin tolerancia, porque «Una por una» no sube el siguiente antes de eso, y como mucho 5 s después de que empezara el suyo.

  Si algo falla, **toda la ráfaga** pasa a dudosa: nunca se empareja a medias. Eso incluye dos pestañas publicando a la vez en la misma cuenta. Un carrusel dentro de la ráfaga no entra en la cuenta, porque sus archivos ya están anotados. Un intento fallido se queda con su archivo aunque no se traiga.

Diferencia de reloj aceptada entre R2 y la base: R2 puede ir adelantado hasta 5 s menos lo que tarda en subirse el archivo. Puede ir atrasado menos de lo que tardó en salir cada publicación anterior de la ráfaga.

En `image_assets.params` queda cómo se encontró cada archivo:

- `match`: `original`, `attempt_key`, `carousel_children` o `instagram_copy`;
- `match_rule`: `window`, `burst k/N` o `instagram_copy`;
- `match_reason`: el motivo.

Todas estas piezas llevan la versión de pipeline `publish-backfill-v1`.

### 7.4 `creative-worker`: qué pasa en un deploy (m-25382874)

Un deploy le da **300 s** (`stop_grace_period`). Al recibir SIGTERM no toma trabajos nuevos ni empieza otra llamada pagada, espera las que ya salieron y guarda su respuesta. La más larga es una ronda de estilo de marca (hasta 240 s). La excepción es la capa de texto de una pieza que ya se está escribiendo: termina, con su corrección si la necesita, para no entregar la pieza sin texto. Toda la capa (llamada, reintentos y corrección) tiene un tope de 240 s; si se agota sin una capa válida, la pieza sigue igual que cuando la capa falla. Una pieza a medias (por ejemplo, un carrusel con varias imágenes) vuelve a la cola, y el worker nuevo usa lo ya guardado sin pagarlo otra vez ni cobrar otra creación. La única excepción es un trabajo de la cola que en ese instante ya estaba a punto de enviarse: sale y se espera igual. Las tareas que BytePlus ya tiene vuelven a la cola y el worker nuevo las consulta por su id. Sin trabajo, sale enseguida.

Si a los 300 s una llamada sigue en curso, el proceso muere y **no se vuelve a pagar sola**:

- Tarea de la cola con id de BytePlus: se consulta por ese id cuando vence el reclamo (5 min).
- Vista previa o final de video sin id: queda apartada 48 h y después falla como envío incierto; se concilia con `just vendor-reconcile`.
- Sticker, personaje o recorte: si la imagen alcanzó a guardarse se usa; si no, se anota el costo y el intento falla.
- Llamada hecha durante la preparación de una pieza (texto, imagen, voz): el paso queda como incierto y no se repite. Si era la capa de texto, la pieza sale sin ella.

El plazo con el que Docker para un contenedor es el que tenía **al crearse**: un cambio del plazo vale desde el deploy siguiente. Mientras espera, el worker sigue dando su latido, así que no avisa «sin latido».

### 7.5 En qué orden se detienen los servicios en un deploy (m-25382874)

`docker compose up -d` primero recrea todo (detiene el contenedor viejo y crea el nuevo, sin arrancarlo) y solo después arranca. Por eso los workers con más de 30 s de plazo van **antes** que la app: `creative-worker` (300 s), `reels-worker` (120 s), `media-worker` (4 min) y `connection-purge-worker` (5 min). `api`, `reflex`, `render`, `webhook-worker`, `whatsapp-worker`, `conversations-worker` y `calendar-worker` dependen de ellos en el compose (`x-after-slow-workers`), y `caddy` depende de la app. Mientras esos workers terminan, la app y los cuatro workers anteriores siguen atendiendo.

| | Workers lentos sin trabajo | Con un trabajo en curso |
|---|---|---|
| El `up` completo | ~15-20 s | hasta ~5 min (se detienen a la vez: manda el más lento) |
| La app y los cuatro workers detenidos | ~1 min | ~1 min |

Ese minuto son unos 15 s de contenedores detenidos y unos 45 s de arranque de `reflex` (seis deploys del 2026-12-22: `/ping` volvió a dar 200 unos 60 s después de «Starting»).

Mientras dura la espera:

- La app **anterior** trabaja con el esquema ya migrado: segundos casi siempre, hasta ~5 min en el peor caso. Es la regla de siempre (expandir → contraer, §7).
- Si el deploy **cambia una contraseña de base de datos**, `migrate` la aplica primero: la app anterior falla en cada conexión nueva durante ese mismo rato (hasta ~5 min; antes eran segundos). Conviene rotarla cuando los workers lentos estén sin trabajo.
- Lo que un cliente pida para generar queda en la cola y sale cuando arranca el worker nuevo.
- Los workers que atienden o publican (`webhook-worker`, `whatsapp-worker`, `conversations-worker`, `calendar-worker`) siguen trabajando en su versión anterior, también con el esquema ya migrado, y se cambian al final con la app.
- El `calendar-worker` anterior vigila el latido del `creative-worker`: si este termina enseguida y otro worker lento tarda los 5 min enteros, puede salir un aviso «sin latido» que no es real.
- Nunca corren a la vez la copia vieja y la nueva de un servicio: no hace falta más memoria.

Un worker lento que arranca y se cae no detiene a nadie: la dependencia es `service_started`, que solo ordena. Si Docker no logra **crearlo o detener** el anterior, el `up` falla con la app y los cuatro workers anteriores todavía arriba, en la versión anterior. Si no logra **arrancarlo**, el `up` falla y la app y esos cuatro quedan detenidos. En los dos casos el deploy sale en rojo y avisa en Qualify-devs: no reintentar sin mirar `dc ps`. Para devolver el servicio mientras se arregla el worker lento: `dc up -d --no-build --no-deps reflex api webhook-worker whatsapp-worker conversations-worker calendar-worker`, o volver al release anterior.

Aplica igual al workflow, a `just deploy`, a `just env-push` y al `rollback`: el orden sale del compose del release que se levanta, así que volver a un release anterior a este cambio usa el orden viejo. No hay que reinstalar nada en el servidor.

**Límites de tiempo.** Los workers lentos se detienen a la vez, así que la espera no se suma: como mucho 300 s, igual que antes (`connection-purge-worker`). Ni `server-deploy.sh` ni Compose ponen un máximo al `up`; el ssh del workflow y el de `deploy/deploy.sh` envían señales de vida cada 15 s; y el trabajo `deploy` de GitHub Actions tiene 20 min para todo.

**Cómo comprobarlo en el log de un deploy:** después de `==> Starting`, `reflex-1 Recreate` y `api-1 Recreate` salen **después** de los cuatro `… Recreated` de los workers lentos. El job `docker-deploy` lo prueba con Compose de verdad en cada PR que toca `deploy/` (`.github/scripts/deploy_stop_order.py`).

**Al correr un comando suelto con `dc run …` sobre la app o esos cuatro workers, usar `--no-deps`.** Sin eso, Compose también revisa los workers lentos de los que dependen, y puede arrancarlos o recrearlos.

### 7.6 Cómo está el menú de WhatsApp de cada negocio (m-25389304)

Antes de pasar los menús al formulario de pedido. Solo lee: no escribe nada ni llama a Meta.

```bash
dc exec api python -m qualify_api.whatsapp.menus.report                  # todos los negocios
dc exec api python -m qualify_api.whatsapp.menus.report --tenant <uuid>  # repetible
# en local: just wa-menu-report [--tenant <uuid>]
```

Un bloque por número:

- **Número conectado:** «no» si WhatsApp no puede enviar (hay que volver a conectarlo).
- **Menú publicado:** nombre, versión y si está en pausa.
- **Cómo pide un cliente:** «pedido por menú» (llega a la lista de productos y al resumen del pedido, y hay productos a la venta), «formulario» (llega al paso del formulario y hay uno que se puede enviar), los dos o «no puede pedir», con el motivo («no hay productos a la venta», «formulario (no disponible)»). Se calcula desde todas las entradas del menú (inicio, preguntas sugeridas, comandos y palabras clave).
- **Respuestas que terminan la conversación:** es solo información; el siguiente mensaje del cliente vuelve a abrir el menú. **Pasos a los que nadie llega:** pasos que ningún camino alcanza (el paso `persona` no cuenta: se llega escribiendo que quieres hablar con alguien).
- **Formulario de pedido publicado:** si el número tiene uno que se pueda enviar, fijo o en vivo. El formulario en vivo no cuenta si no hay productos disponibles (activos y con existencias).
- **Formas de pago activas** y cuántas tienen QR. **Paso de pago después del pedido:** «sí» con el número conectado, formas de pago activas, el menú sin pausa y un pedido posible por menú o por un formulario que se pueda enviar. Con el formulario fijo el cliente elige cómo pagar, pero los datos los manda una persona.
- La última línea dice qué falta.

No imprime textos de los mensajes, datos de pago ni teléfonos. Termina con 0 si leyó todo, 1 si algún negocio o menú no se pudo leer (los demás salen igual), 2 si `--tenant` no es un UUID y 4 si un negocio pedido no tiene número de WhatsApp (o, sin `--tenant`, ninguno lo tiene).

### 7.7 Hilos, event loop, conexiones a Postgres y eventos de la pantalla (m-25398455, m-25398458, m-25398459)

Para saber si faltan hilos, y si Postgres aguanta más conexiones, antes de cambiar nada. Solo mide: no cambia el tamaño de ningún pool ni el comportamiento.

- **Espera de un hilo** (`api` y `reflex`): cuánto tarda en empezar un trabajo enviado al pool por defecto del event loop (`asyncio.to_thread`; con 2 CPU son 6 hilos).
- **Retraso del loop** (`api` y `reflex`): cuánto más tarde de lo previsto despierta una tarea que se ejecuta cada 100 ms.
- **Conexiones a Postgres** (`api`, `reflex` y cada worker):
  - **Máximo abiertas:** las que el proceso tuvo a la vez, en uso o libres en su pool. Son las que cuentan para el límite de Postgres (100 por defecto).
  - **Máximo en uso:** cuántas de ellas trabajaban a la vez.
  - **Espera:** cuánto esperó cada pedido de conexión porque el pool estaba lleno (5 fijas y hasta 10 más por rol de base de datos). Cuenta 0 si había sitio, y también la espera que acaba en error. No incluye el tiempo de abrir la conexión.

```bash
dc exec api python -m qualify_api.runtime_metrics.cli                       # últimas 24 h
dc exec api python -m qualify_api.runtime_metrics.cli --from 2026-12-24 --to 2026-12-26 --service calendar-worker
dc exec api python -m qualify_api.runtime_metrics.cli --json
# en local: just runtime-metrics [...]
```

Las horas son UTC (sin zona horaria en `--from`/`--to`, se toman como UTC). Sin `--from` ni `--to` muestra las últimas 24 horas. `--to` con solo fecha incluye ese día completo; con hora, excluye ese minuto. `--help` describe cada opción.

Debajo de la tabla de conexiones sale el minuto que más sumó: «Máximo entre todos los procesos: N abiertas (<minuto>).» «En ese minuto: <proceso> N, <proceso> N.» (de mayor a menor) «Es aproximado: suma el máximo de cada proceso en ese minuto (juntos pudieron ser menos) y no cuenta migrate, respaldos ni psql.» **Señal de alarma: 70 o más.** Entonces añade «Atención: llegó a 70 o más y Postgres admite 100 por defecto. No des más hilos a ningún proceso. Si a esa hora hubo un deploy, puede ser pasajero: cuentan el contenedor viejo y el nuevo. Si no, mira quién las tiene: docs/despliegue-hetzner.md §7.7.» Muchas abiertas y pocas en uso: conexiones libres en el pool. Casi todas en uso y con espera: a ese proceso le faltan conexiones. En `--json` es `connections.peak_total` (el reparto va en `by_service`). Con `--service` no sale, porque es de un solo proceso.

Para ver quién tiene cada conexión ahora mismo (`application_name` es el nombre del servicio):

```bash
dc exec postgres psql -U qualify_owner qualify -c \
  "SELECT application_name, state, count(*) FROM pg_stat_activity WHERE datname = 'qualify' GROUP BY 1, 2 ORDER BY 3 DESC;"
```

El nombre sale de `QUALIFY_PROCESS_NAME`, que cada servicio fija en `deploy/docker-compose.prod.yml`; en local es `qualify-local`, que el informe no lee: para ver un worker, lánzalo con `QUALIFY_PROCESS_NAME=<servicio>` y `QUALIFY_RUNTIME_METRICS=1`. Un comando lanzado con `dc exec api …` también se ve como `api`.

Solo lee. Mensajes y códigos de salida:

- **0:** hay informe. Puede añadir:
  - «Solo se guardan 14 días: se muestra desde <fecha>.» si el inicio pedido era anterior.
  - «Sin datos de conexiones: <procesos>. No abrieron ninguna, están detenidos o no miden.» si otros procesos sí tienen datos.
  - «Sin datos en ese rango. Se guardan 14 días y solo si QUALIFY_RUNTIME_METRICS está encendida en el servicio.»
  - Con `--events`, sin datos: «Sin datos de eventos en ese rango. Puede que nadie usara la app, que QUALIFY_RUNTIME_METRICS esté apagada en reflex o que una actualización de Reflex impida medir: busca «event metrics» en `dc logs reflex`. Se guardan 14 días.»
  - Con `--events`, sobre la tabla: «Los N eventos con mayor p95 de duración, de M. Para ver más: --limit M.» si no caben todos (o «bytes enviados» con `--sort bytes`), o «M eventos, de mayor a menor p95 de duración.» si salen todos.
  - «Se omitieron N datos dañados.» (campos ilegibles en Redis; el resto del informe sale igual). En `--json` son `damaged` y `retention_clamped`, y `from` es el inicio efectivo.
- **1:** «No se pudieron leer las medidas (<tipo de error>). Revisa que Redis esté arriba y que QUALIFY_REDIS_URL sea correcta.»
- **2:** fecha no válida («Fecha no válida: "ayer". Usa 2026-12-24 o 2026-12-24T15:00 (UTC si no indicas zona).»), `--from` que no es anterior a `--to`, o una opción mal escrita. Sobre los eventos: «--sort y --limit solo valen con --events. Añade --events o quítalos.», «Los eventos solo se miden en reflex. Quita --service o usa --service reflex.», «--sort debe ser duration (duración) o bytes.» y «--limit debe ser un número entero, 1 o más.»

Cada proceso escribe además una línea `runtime.metrics` por minuto en su log (`dc logs api`, `dc logs calendar-worker`…).

- **Retención:** 14 días en Redis (`qualify:runtime:<servicio>:<hora>`), solo números. Si Redis falla, los minutos de esa caída se pierden: queda un aviso cuando empieza y una línea cuando se recupera, no uno por minuto.
- **Apagarlo:** quitar `QUALIFY_RUNTIME_METRICS` (o ponerla en `"0"`) en `x-app-env`, en `deploy/docker-compose.prod.yml`: vale para todos los servicios. El nombre en `pg_stat_activity` se mantiene. Necesita un **deploy**: esa línea tiene prioridad sobre `.env.prod`, así que cambiar `.env.prod` y reiniciar no basta.

Límites:

- Los percentiles son el límite superior del tramo donde cae la muestra, no el valor exacto (tramos de 0,5 ms a 60 s).
- Una pausa del loop más corta que el intervalo (100 ms) puede verse solo en parte o no verse.
- Un trabajo cancelado antes de empezar no cuenta en la espera de un hilo.
- No cubre los endpoints síncronos de FastAPI: usan el pool propio de anyio (40 hilos). De los workers solo se miden las conexiones.
- El total de conexiones no incluye lo que no pasa por estos procesos: `migrate`, respaldos, `psql` y comandos puntuales.
- En un deploy, el contenedor viejo y el nuevo suman en el mismo minuto.
- `webhook-worker`, `whatsapp-worker`, `conversations-worker`, `calendar-worker` y `ads-reads-worker` pierden el minuto en curso al detenerse: no atienden SIGTERM.
- Un minuto sin ninguna conexión abierta no se guarda.
- Si Postgres se reinicia o corta conexiones, las libres que ya murieron siguen contando como abiertas hasta que el proceso las reutiliza: «máximo abiertas» puede salir alto, nunca bajo.

#### Duración y bytes por evento de la pantalla (m-25398459)

Con el mismo interruptor, `reflex` mide cada evento (un toque, una carga de página) y se lee así:

```bash
dc exec api python -m qualify_api.runtime_metrics.cli --events                          # 20 con mayor p95 de duración
dc exec api python -m qualify_api.runtime_metrics.cli --events --sort bytes --limit 50  # los que más envían
# en local: just runtime-metrics --events [...]
```

Admite `--from`, `--to` y `--json`. Cada fila trae el evento (`Clase.función`), las veces, p50 y p95 de duración y p50 y p95 de bytes enviados al navegador; «(en segundo plano)» marca los que duran mucho a propósito. Solo se guardan nombres y números, nunca valores. Debajo de la tabla salen las principales advertencias y «Cómo leerlo: docs/despliegue-hetzner.md §7.7.»

**Cómo leerlo:**

- Empieza por los eventos con muchas `veces`: con pocas, un solo caso lento decide el p95.
- Duración alta y pocos bytes: el tiempo se va en el servidor (consultas, servicios externos) o esperando el estado de la pestaña. Busca `Clase.función` en `Qualify/`.
- Muchos bytes: se envía demasiado estado. Mira qué variables cambia ese evento.
- p50 bajo y p95 alto: solo va mal a veces. Acota con `--from`/`--to` y compara con el informe de hilos y conexiones (sin `--events`).

Qué mide cada cifra:

- **Duración:** la del servidor, sin la red ni lo que tarda el navegador en dibujar. Cuenta desde que le llega el turno al evento. **Incluye** la espera por el estado de la pestaña (por ejemplo, mientras lo tiene un evento en segundo plano). **No incluye** el tiempo en cola detrás de otro evento normal de la misma pestaña ni el guardado en disco, que va después. Por eso un evento lento puede hacer esperar a los siguientes sin que se note en las cifras de ellos.
- **Bytes:** el texto que sale por el websocket, en UTF-8 y **antes de comprimir**: lo que viaja por la red suele ser bastante menos. 1 KB = 1024 B.
- **Subidas de archivos:** lo que responde un evento de subida (y los eventos que encadena) va por esa petición HTTP, no por el websocket: sale como 0 B. Afecta a los que reciben `list[rx.UploadFile]` (catálogo, marca, crear pieza, publicar, chats); las subidas por partes de la galería van en segundo plano y sus cambios sí van por el websocket.
- Los percentiles son el límite superior del tramo donde cae la muestra, no el valor exacto (bytes: hasta un 10 % por encima; duración: los mismos tramos de 0,5 ms a 60 s de «Límites», más arriba). Lo que pasa del último tramo sale como «>60 s» o «>20.8 MB».
- Los eventos en segundo plano pueden durar mucho a propósito.
- No se cuentan los bytes que envía una tarea que un evento deja corriendo al terminar, ni los del manejador de errores tras un fallo.
- Se apoya en dos piezas internas de Reflex (`Qualify/event_metrics.py`). Si una actualización las cambia, `reflex` arranca sin medir eventos, avisa en el log («event metrics: not installed») y `Qualify/test_event_metrics.py` falla.

**Memoria en Redis** (`qualify:runtime-events:reflex:<hora>`, 14 días): cada campo (evento y minuto) ocupa unos 190–260 B, medido en local con 1 a 5 muestras. Es `eventos distintos por minuto × minutos con uso × 14 días × 250 B`: con 20 eventos distintos por minuto durante 12 h al día, unos 50 MB; con 60 por minuto las 24 h, unos 300 MB. El uso real no está medido. El `redis` de `deploy/docker-compose.prod.yml` no tiene `maxmemory` ni `mem_limit`: no borra nada antes de tiempo, pero compite por la memoria del servidor. Para verlo: `dc exec redis redis-cli info memory`.

### 7.8 Consultas lentas de Postgres (m-25398457)

Para saber qué consultas se llevan el tiempo antes de tocar índices o código. Solo mide. Funciona desde que se hace la «Ventana para activar», más abajo.

**Qué mide.** Dos cosas, ambas en el propio Postgres (`command` del servicio `postgres` en `deploy/docker-compose.prod.yml`):

- **Estadísticas por tipo de consulta** (`pg_stat_statements`): cuántas veces corrió y cuánto tardó, sumando todas las que solo cambian en sus valores.
- **Registro de consultas lentas:** cada sentencia de más de 250 ms sale en `dc logs postgres` con su duración (`duration: 812.3 ms … SELECT … WHERE id = $1`).

```bash
just deploy-slow-queries qualify-prod     # las 20 que más tiempo sumaron; solo lee
just deploy-logs qualify-prod postgres    # las lentas, una por una, en vivo
```

**Cómo leerlo.** `desde_utc` dice desde cuándo se acumula. Cada fila trae `llamadas`, `total_ms`, `media_ms`, `max_ms`, `filas`, `pct_del_total` (parte del tiempo de todas las consultas de la base `qualify`) y `consulta` (con `$1`, `$2`… donde iban los valores, cortada a 200 caracteres).

- `pct_del_total` alto con `media_ms` baja y muchas `llamadas`: se llama demasiado. Busca quién la repite.
- `media_ms` alta con pocas `llamadas`: la consulta es lenta. Míralas con `EXPLAIN`.
- `max_ms` muy por encima de `media_ms`: solo va mal a veces (bloqueos o caché fría).

**Qué no se guarda.**

- Los valores que la aplicación manda aparte del texto SQL (textos de clientes, teléfonos, identificadores): `log_parameter_max_length=0` y `log_parameter_max_length_on_error=0` los dejan fuera del registro, y las estadísticas los cambian por `$n`. Lo prueba `packages/api/tests/test_slow_query_log_db.py` con la misma lista de `command`.
- Las contraseñas de `ALTER ROLE`: `pg_stat_statements.track_utility=off` las deja fuera de las estadísticas, y `deploy/bootstrap_db_roles.py` apaga el registro de su propia sesión antes de mandarlas.
- Solo el dueño (`qualify_owner`) puede leer las estadísticas (migración 0215): los roles de la aplicación reciben «permission denied».

**Límites.**

- **Algunos errores aún pueden repetir un valor.** Postgres registra cada sentencia que falla. `log_error_verbosity=terse` quita la línea `DETAIL` (`Key (campo)=(valor) already exists`), que antes sí salía, y también `HINT` y `CONTEXT`. El mensaje principal queda, y unos pocos incluyen el valor (por ejemplo `invalid input syntax for type uuid: "…"`). La aplicación sigue recibiendo el `DETAIL` completo en su excepción.
- Un valor escrito **dentro** del texto SQL (no mandado aparte) sí saldría en el registro. El código de la aplicación manda los valores aparte; quien escriba SQL a mano en `psql` no, así que ahí no uses datos de clientes.
- Por lo mismo, cambia a mano la contraseña de un rol con `\password <rol>` dentro de `psql`, que solo manda el hash. Un `ALTER ROLE ... PASSWORD '...'` escrito a mano que falle, o que tarde más de 250 ms, la deja en el registro.
- `pg_stat_statements` normaliza las constantes de las consultas, pero no garantiza ocultar todo texto: los comandos de utilidad (`SET`, `ALTER`, `COPY`…) no se cuentan, los comentarios del SQL se conservan, y hay casos raros en que una constante queda sin cambiar.
- El informe filtra la base `qualify`; el registro de lentas incluye todo el servidor (migraciones, respaldos).
- Guarda hasta 5000 tipos de consulta (el valor por defecto) y descarta los menos usados. Las cifras sobreviven a un reinicio ordenado.

**Disco y memoria.** El registro de `postgres` tiene el mismo tope que los demás servicios: 5 archivos de 20 MB (100 MB); lo viejo se borra solo, así que con muchas consultas lentas abarca menos tiempo. Las estadísticas ocupan unos pocos MB de memoria compartida (estimación, sin medir en el servidor).

**Respaldos.** `pg_dump` y `pg_restore` funcionan con la extensión instalada, con o sin la biblioteca cargada, y conservan los permisos (probado en local el 2026-12-24).

#### Ventana para activar

**En corto:** la base se corta unos segundos (de 5 a 20 s, **estimado, sin medir en el servidor**; en local, recrearla tomó 6 s) y después la app se reinicia, como en cualquier deploy (cerca de 1 minuto, §7.5). El corte no llega al lanzar el deploy, sino en su paso `migrate`. El deploy completo tarda entre 6 y 8 minutos (los últimos cinco, 2026-12-24).

Se hace una vez, en una ventana que dé el fundador: el PR no se mergea antes. Elige una hora sin publicaciones programadas cerca y sin nadie generando piezas.

**Qué se corta.** Cambiar el `command` **recrea Postgres**: `dc run migrate` recrea una dependencia cuya configuración cambió, con los servicios anteriores todavía arriba. **Todos pierden la conexión.** Las peticiones de ese rato fallan y las conexiones se reabren solas (`pool_pre_ping`). Una generación pagada que justo quiera guardar su resultado puede quedar como envío incierto (§7.4): por eso la hora sin generaciones.

**(a) Respaldo.**

```bash
ssh qualify-prod 'ls -lh /opt/qualify/backups | tail -n 5; tail -n 3 /opt/qualify/backups/backup.log'
just deploy-backup qualify-prod     # termina con «backup-db: <tamaño> -> <archivo>»
```

El último nocturno debe ser de las últimas 24 h y de un tamaño parecido a los anteriores. No sigas si el respaldo manual falla.

**(b) Merge y deploy**, un paso a la vez:

1. Anota la versión que corre: `ssh qualify-prod 'cat /opt/qualify/current/deploy/release.env'`. Son los 40 caracteres de `QUALIFY_IMAGE_TAG`, los que usa el rollback. Sin ese dato no sigas.
2. Anota el modo de deploy: `gh variable get QUALIFY_AUTO_DEPLOY`.
3. Apágalo: `gh variable set QUALIFY_AUTO_DEPLOY --body off`, y repite el paso 2: debe decir `off`.
4. `just merge <pr>`. Producción todavía no cambia.
5. `gh workflow run deploy -f ref=main`. **Aquí empieza la ventana.** Lleva además todo lo que haya en `main` sin desplegar.
6. Espera unos 10 segundos y busca la corrida: `gh run list --workflow deploy --event workflow_dispatch --limit 1`. La hora debe ser la de ahora (el merge crea otra, omitida, que no es esta).
7. Síguela: `gh run watch <id> --exit-status`. Debe terminar en verde.
8. Haz (c). Solo si todo sale bien, devuelve el modo: `gh variable set QUALIFY_AUTO_DEPLOY --body <valor del paso 2>`.

**(c) Verificar.**

```bash
just deploy-status qualify-prod         # postgres «healthy», los demás arriba y los tres chequeos ok
just deploy-slow-queries qualify-prod   # responde una tabla, no «todavía no están activas»
```

Y los tres ajustes, que deben decir `pg_stat_statements`, `250ms` y `0`:

```bash
ssh qualify-prod 'cd /opt/qualify/current && docker compose --env-file /opt/qualify/.env.prod --env-file deploy/release.env -f deploy/docker-compose.prod.yml exec -T postgres psql -U qualify_owner -d qualify -c "SHOW shared_preload_libraries" -c "SHOW log_min_duration_statement" -c "SHOW log_parameter_max_length"' </dev/null
```

**Si algo sale mal**, mira primero cómo terminó la corrida y corre `just deploy-status qualify-prod`. Usa el primer caso que coincida:

1. **Falló por SSH (código 255):** no se sabe si terminó y puede seguir corriendo. No relances ni hagas rollback; sigue «Recuperación tras un corte SSH».
2. **Falló antes de `migrate`** (imágenes, disco): producción sigue igual. No hagas rollback; revisa el error.
3. **La corrida terminó y Postgres no está `healthy`, o falla un chequeo:** la app puede estar sin base. Haz el rollback (d) enseguida.
4. **Falló en `migrate`, pero todo está sano:** la app anterior sigue atendiendo. No hagas rollback; deja `QUALIFY_AUTO_DEPLOY` en `off`, lee el error, corrígelo y repite desde el paso 5.
5. **Todo sano, pero el informe dice «todavía no están activas»:** no es urgente. No hagas rollback; avisa al equipo.

**(d) Rollback.** Lo decide el fundador: pídele el sí por adelantado, junto con la ventana. Tarda varios minutos (es un deploy completo), y si Postgres no arrancó la app sigue sin base ese rato.

```bash
gh workflow run deploy -f ref=<sha del paso 1> -f skip_migrate=true
```

El `up` usa el compose anterior, así que recrea Postgres **sin** el `command` (otro corte como el de arriba). La migración 0215 solo agrega, por eso no se revierte: la extensión queda instalada sin su biblioteca y solo falla si alguien la consulta. **`skip_migrate=true` es obligatorio**, y no uses `just deploy <sha anterior>`: ese corre `migrate`, que con el código anterior falla con «Can't locate revision» después de haber recreado ya Postgres.

Al terminar, `just deploy-status qualify-prod` debe dar postgres `healthy` y los tres chequeos ok. **Deja `QUALIFY_AUTO_DEPLOY` en `off` y avisa al equipo:** `main` todavía trae el cambio y cualquier merge lo volvería a desplegar. Devuélvelo a su valor cuando esté mergeado el PR que lo corrige o que quita el `command`; ese PR conserva la migración 0215, que producción ya tiene.

## 8. Respaldos de Postgres

`bootstrap-server.sh` deja un cron diario (03:15 UTC) que corre `deploy/backup-db.sh` como `deploy`:

- `/opt/qualify/backups/qualify-<UTC>.dump` — `pg_dump -Fc` de la base `qualify`.
- `/opt/qualify/backups/globals-<UTC>.sql` — `pg_dumpall --roles-only` (los cuatro roles con sus hashes de contraseña; `pg_dump` no los incluye).
- Retención: 14 días (`QUALIFY_BACKUP_KEEP_DAYS`). Log en `/opt/qualify/backups/backup.log`.

Respaldo manual (p. ej. antes de un deploy con migración): `just deploy-backup deploy@<IP>`.

**Esos archivos viven en el mismo disco que la base.** Copiarlos fuera, por ejemplo desde el Mac:

```bash
rsync -av deploy@<IP>:/opt/qualify/backups/ ~/Backups/qualify/
```

(Subirlos a un bucket R2 cifrados con `age`, como propone [`plan-cicd-staging.md`](plan-cicd-staging.md) §5.6, queda pendiente — §11.)

### Restaurar un respaldo

En el servidor, con el stack arriba:

```bash
cd /opt/qualify/current
alias dc='docker compose --env-file /opt/qualify/.env.prod $(test -f deploy/release.env && echo --env-file deploy/release.env) -f deploy/docker-compose.prod.yml'
dc stop api reflex calendar-worker
dc exec -T postgres psql -U qualify_owner -d postgres -c 'DROP DATABASE qualify WITH (FORCE);'
dc exec -T postgres psql -U qualify_owner -d postgres -c 'CREATE DATABASE qualify OWNER qualify_owner;'
dc exec -T postgres pg_restore -U qualify_owner -d qualify --exit-on-error < /opt/qualify/backups/qualify-<UTC>.dump
# Antes de levantar: pon QUALIFY_COPY_ORPHANS_EXECUTE=0 en /opt/qualify/.env.prod (ver abajo)
dc run --rm migrate               # re-aplica las contraseñas de .env.prod y queda en head
dc run --rm calendar-worker python -m qualify_api.creative.copy_orphans --all-tenants   # solo lista
dc up -d
```

**Copias sin guardar (m-25389671).** Deja `QUALIFY_COPY_ORPHANS_EXECUTE=0` antes de `dc up -d` (también en el `.env.prod` que sube `just env-push`) y revisa la pasada en modo lista antes de volver a encenderlo. Con una base de más de 7 días, las copias hechas después del respaldo parecen huérfanas, y el `calendar-worker` corre esa limpieza al arrancar, antes de su primer tick.

Los roles son globales del clúster y sobreviven al `DROP DATABASE`, así que no hace falta `globals-*.sql` salvo que se haya perdido el volumen entero; en ese caso, con un volumen nuevo, primero `dc up -d postgres`, luego `dc exec -T postgres psql -U qualify_owner -d postgres < globals-<UTC>.sql` (ignorar el error de que `qualify_owner` ya existe), y después los pasos de arriba.

## 9. Ajustes en Meta y demás proveedores (después del primer deploy)

**Meta** — app `1670943920870196` en <https://developers.facebook.com/apps/1670943920870196/>:

1. *Facebook Login for Business → Settings → Valid OAuth Redirect URIs*: `https://qualify.attitudefactory.co/api/connections/callback` (exacto, debe coincidir con `QUALIFY_META_REDIRECT_URI`). Quitar las URLs de túneles `cloudflared`.
2. *App settings → Basic → App Domains*: `qualify.attitudefactory.co` (y `attitudefactory.co`).
3. *App settings → Basic → Add platform → Website → Site URL*: `https://qualify.attitudefactory.co/`.
4. En la misma página: Privacy Policy URL y User Data Deletion (URL de instrucciones) — App Review los exige; deben ser páginas públicas (pueden vivir en `attitudefactory.co`).
5. Para los revisores de App Review: crear un usuario de prueba con `/registro` y darles esas credenciales en las instrucciones de la revisión.
6. **Segundo host `app.qualify.la`** (m-24947215). La app se sirve en `qualify.attitudefactory.co` y en `app.qualify.la` (`QUALIFY_PUBLIC_HOSTS`, por defecto `app.qualify.la` en el compose); la sesión vive por host, así que la conexión debe empezar y volver en el mismo. TikTok ya tiene los dos callbacks registrados. Para que Meta tampoco cambie de host: añadir `https://app.qualify.la/api/connections/callback` en *Valid OAuth Redirect URIs* (sin quitar el actual), `app.qualify.la` y `qualify.la` en *App Domains*, y después `QUALIFY_META_REDIRECT_HOSTS=app.qualify.la` en `.env.prod` (`just env-push` + recrear `api` y `reflex`). Hasta entonces, «Conectar cuenta» de Meta desde `app.qualify.la` sigue mandando a `qualify.attitudefactory.co` (lo único que Meta acepta).

**Supabase** (auth de la app): *Authentication → URL Configuration*: Site URL `https://qualify.attitudefactory.co` y añadirla a *Redirect URLs*.

**Resend** — correo transaccional de Qualify: las invitaciones de `just invite` (`qualify_api.mail`, PR #106) y el **SMTP propio de Supabase Auth** para los correos de recuperación de contraseña (`/forgot` → `/reset`). Sin SMTP propio, Supabase sólo manda correo a los miembros del proyecto y con tope de 2 por hora: ningún cliente recibiría el enlace. **Remitente decidido (2026-10-16): `no-reply@send.qualify.la`** — el dominio del producto; Lark Mail ocupa la raíz de `qualify.la` (MX, SPF, DKIM) y por eso el envío va en un subdominio. Plan Free de Resend: 3.000 correos/mes, 100/día, **un solo dominio verificado**, así que `send.attitudefactory.co` (DNS puestos el 2026-10-09) se retira una vez verificado el nuevo.

1. <https://resend.com/domains> → *Add Domain*: `send.qualify.la`, región `sa-east-1`. Resend muestra tres registros (DKIM `resend._domainkey.send` TXT, y el par de envío: MX `send` + TXT SPF `send`, o sus equivalentes CNAME). Ponerlos en la zona de Vercel **sin tocar la raíz** (los MX/SPF/DKIM de Lark viven en `@`):

   ```bash
   vercel dns add qualify.la resend._domainkey.send TXT "<valor que da Resend>"
   vercel dns add qualify.la send MX "<host feedback-smtp que da Resend>" 10
   vercel dns add qualify.la send TXT "v=spf1 include:amazonses.com ~all"   # el SPF exacto lo da Resend
   ```

   Pulsar *Verify DNS records*; la propagación tarda minutos. Después, en Resend, borrar `send.attitudefactory.co` (plan Free: un dominio) y, cuando nada lo use, sus registros en la zona de `attitudefactory.co`.
2. <https://resend.com/api-keys> → *Create API Key*: nombre `qualify-prod`, permiso **Sending access**, dominio limitado a `send.qualify.la`. La clave (`re_…`) se muestra una sola vez: guardarla en el gestor de contraseñas.
3. En `/opt/qualify/.env.prod` (o desde el Mac con `just env-push qualify-prod QUALIFY_RESEND_API_KEY QUALIFY_MAIL_FROM QUALIFY_INVITE_SIGNER QUALIFY_MAIL_REPLY_TO`, que copia esas claves del `.env` local sin mostrarlas):

   ```bash
   QUALIFY_RESEND_API_KEY=re_…
   QUALIFY_MAIL_FROM=Herwin de Qualify <no-reply@send.qualify.la>
   QUALIFY_INVITE_SIGNER=Herwin Rey
   # Opcional: con valor, la invitación dice «Responde este correo». Un buzón que alguien lea.
   QUALIFY_MAIL_REPLY_TO=herwin.rey@qualify.la
   ```

   Un cambio en `.env.prod` no recrea nada por sí solo: `dc up -d` (o el siguiente deploy) para que `api` y `reflex` lo lean.
4. Supabase → *Authentication → Emails → SMTP Settings* → **Enable Custom SMTP**: sender email `no-reply@send.qualify.la`, sender name `Qualify`, host `smtp.resend.com`, puerto `465`, usuario `resend`, contraseña = la misma API key. Al activarlo, Supabase sube el tope de correos de auth a 30/hora; se ajusta en *Authentication → Rate Limits*.
5. Supabase → *Authentication → URL Configuration → Redirect URLs*: añadir `https://qualify.attitudefactory.co/reset`, `https://app.qualify.la/reset` y `http://localhost:3100/reset` (el enlace de recuperación vuelve ahí con el token; una URL que no esté en la lista cae al Site URL y el token se pierde).
6. Comprobar: `/forgot` con un correo propio → llega desde `no-reply@send.qualify.la`; y una invitación real desde el servidor, que debe llegar al buzón (si Resend falla, el CLI imprime el enlace y el motivo —dominio sin verificar, clave inválida, cuota— queda en el log):

   ```bash
   dc run --rm --no-deps -T api python -m qualify_api.auth.provision invite --email <tu correo> --name Prueba
   ```

   Cada envío aparece en <https://resend.com/emails> con su estado (delivered / bounced).
7. **Webhook de entrega** (plan `plan-altas-meegle.md`, M2): <https://resend.com/webhooks> → *Add Webhook* → *Endpoint URL* `https://app.qualify.la/api/mail/resend` (el mismo host extra del callback de Meegle, decisión D2 del plan; el proxy lo manda al mismo `api`, así que `https://qualify.attitudefactory.co/api/mail/resend` también respondería, pero se registra el de `qualify.la` para no cambiarlo tras la migración) → *Events*: marcar `email.delivered`, `email.opened` y `email.bounced` (los demás se aceptan y quedan `unsupported` en la bandeja; mejor no suscribirlos). Al crearlo, Resend muestra el **Signing Secret** (`whsec_…`): va en `/opt/qualify/.env.prod` como

   ```bash
   QUALIFY_RESEND_WEBHOOK_SECRET=whsec_…
   ```

   y luego `dc up -d` para que `api` lo lea. Sin la variable el endpoint responde **503** a cada evento (Resend reintenta y el log del `api` lo dice en ERROR); con ella, un evento mal firmado o viejo (> 5 min) es 401. Qué hace cada evento: entregado → `signup_invites.delivered_at` y, si la invitación salió de un ítem de Meegle, estado `entregada` + nodo **Invitada**; abierto → `opened_at` y estado `abierta`; rebote → `bounced_at`, estado `rebotó` y un comentario en el ítem con el motivo. Comprobar: mandar una invitación a un buzón propio y ver en <https://resend.com/webhooks> → el endpoint → *Attempts* un 200; en Meegle el ítem pasa a `entregada`. Un correo a un dominio inexistente debe dejar el ítem en `rebotó`. Nota: las recuperaciones de contraseña de Supabase salen por la misma cuenta y también disparan el webhook; no casan con ninguna invitación y se asientan `ignored:unknown_email`.

**Canva**: registrar `https://qualify.attitudefactory.co/canva/callback` y `https://qualify.attitudefactory.co/canva/return` en el portal de desarrolladores, y `QUALIFY_CANVA_REDIRECT_URI` igual a la primera.

Luego actualizar [`prioridad-despliegue-subdominio.md`](prioridad-despliegue-subdominio.md) §7 pasos 7–9 y arrancar Business Verification.

## 10. Servicios opcionales

Se activan con `COMPOSE_PROFILES` en `/opt/qualify/.env.prod` y un deploy. Para `render`, mejor el workflow (*Run workflow* con `main`) que `just deploy`: el workflow baja la imagen ya construida en CI, mientras que `just deploy` la compila en el servidor (descarga de Chrome Headless Shell incluida).

> **`calendar-worker` ya no es opcional (2026-10-21, m-24828928).** Era un perfil que nunca se activó en el servidor, y como el worker embebido de `reflex` está **forzado a `off`**, ninguna publicación programada salía en producción. Ahora es un servicio siempre activo, como `whatsapp-worker`: el ejecutor del Planificador (QUA-111) **publica de verdad**, pero sólo lo que una persona aprobó y programó. Al arrancar, su primer tick publica lo aprobado y vencido que siga dentro de la ventana de 24 h (`EXECUTION_WINDOW`); lo más viejo expira. Alcance por defecto `--all-tenants`; para limitarlo: `QUALIFY_CALENDAR_WORKER_SCOPE=--tenant=<uuid>`. Cada tick deja un latido en Redis que el Planificador lee (QUA-118), así que la pantalla muestra el servicio como disponible.

- **`render`** — servicio Remotion (Node + Chromium headless) para el generador por plantillas. Pide ~1 GB de RAM al renderizar (tope `mem_limit` de 1,5 GB, para que un render no tumbe Postgres): en un CX23 hay riesgo de quedarse sin memoria; usar CX33. Sin él, el generador por plantillas falla con error claro; el resto de la app no se entera.

### 10.1 Salud de `render` y su aviso (m-25017289)

Con la épica m-25017272 toda la composición de imágenes y carruseles pasa a Remotion sin respaldo en Pillow: si `render` cae, esa generación falla. Dos piezas lo vigilan, sin servicios nuevos:

- **Chequeo de salud del contenedor** (`healthcheck` en `deploy/docker-compose.prod.yml`): cada 10 s pregunta `GET /health` dentro del contenedor y lo da por sano solo si responde `ok` y `bundleReady` (el mismo criterio del camino de stickers y de la imagen). Tres fallas seguidas (≈ 30 s) lo marcan `unhealthy`; el primer minuto tras arrancar no cuenta. El deploy sigue esperando `healthy` antes de darse por bueno.
- **Aviso al equipo**: el `calendar-worker` ya revisa cada minuto el latido del `creative-worker`; en esa misma pasada consulta `http://render:3200/health` con 3 s de tiempo máximo. Si `render` sigue sin responder sano **3 minutos seguidos**, manda **un** mensaje:

> Servicio de render · caído
> El servicio de render no responde bien desde hace {min} min ({motivo}). Mientras tanto fallan las imágenes y carruseles que se arman con Remotion. Revisar: `just deploy-status qualify-prod` y `just deploy-logs qualify-prod render`.

El motivo es corto (`ConnectError`, `HTTP 503`, `bundleReady=false`…). No repite mientras siga caído; cuando vuelve a responder bien el incidente se cierra en silencio (no hay mensaje de recuperación), y una nueva caída avisa otra vez. El estado vive en Redis (`qualify:creative-queue:render:*`), compartido si el worker se reinicia; caduca a las 4 h si ninguna revisión fallida lo renueva, y se borra al arrancar sin el perfil `render`, para que un estado viejo nunca se salte los 3 minutos ni silencie una caída nueva.

**Leer la salud** (solo lectura, sin pedir permiso):

```bash
just deploy-status qualify-prod        # la fila de render dice (healthy) / (unhealthy) / (health: starting)
just deploy-logs qualify-prod render   # «listening» y «using prebuilt bundle» al arrancar; errores de Remotion
just deploy-logs qualify-prod calendar-worker   # render.watch.unhealthy reason=… for_minutes=…
```

**Qué significa el aviso:** la generación que compone con Remotion está fallando ahora mismo. Docker **no reinicia** un contenedor `unhealthy` (`restart: unless-stopped` solo actúa si el proceso termina, por ejemplo cuando el tope de memoria lo mata), así que el aviso pide una persona: mirar estado y logs, revisar el último deploy (`gh run list --workflow deploy --limit 5`) y **proponer** al fundador el reinicio o el rollback — reiniciar fuera de un deploy sigue pidiendo su permiso (`qualify-prod-ops`).

**Destino del mensaje:** el bot de Qualify-devs si el servidor tiene `QUALIFY_DEVOPS_WEBHOOK_URL` (copia en `.env.prod` del secreto `DEVOPS_WEBHOOK_URL` de GitHub, que la app no hereda); si no, `QUALIFY_SUPPORT_WEBHOOK_URL`; sin ninguna, solo queda en el log (`render.watch.alert_not_sent`) y se reintenta cada minuto. Si el bot exige palabras clave («Deploy»), añadir «render» o Lark rechaza el mensaje. Solo se vigila cuando `render` está en `COMPOSE_PROFILES`: con el perfil apagado no hay servicio y no es una caída.

### 10.2 Monitoreo de la infraestructura (m-25377742)

El 2026-12-21 se llenó el disco del servidor, Postgres estuvo horas reiniciándose en bucle, Redis rechazó las escrituras y nadie se enteró. Desde entonces el `calendar-worker` vigila, en un hilo propio (un tick o una tarea colgada no lo frena) y cada minuto (`qualify_api/support/infra_watch.py`):

| Qué | Cuándo avisa |
|---|---|
| Postgres (`SELECT 1`, 5 s como máximo para conectar y para consultar) | Fallan 3 de las últimas 5 revisiones (un bucle de reinicios contesta a ratos) |
| Redis no responde | La misma regla de 3 de 5 |
| Redis no puede guardar (`INFO persistence`) | El último guardado en disco falló |
| Disco bajo | Menos de `QUALIFY_DISK_ALERT_FREE_GB` libres (8 por defecto: un deploy necesita unos 7,5; si el valor no es un número positivo, se usa 8) |
| Disco crítico | Menos de 2 GB libres |
| No se puede medir el disco | La regla de 3 de 5 |

Manda un mensaje cuando empieza el problema, lo repite cada 4 h mientras dure y manda un «Resuelto» cuando pasa. Para no avisar en bucle, algo se da por resuelto solo tras 5 revisiones correctas seguidas, y el disco además con 1 GB por encima del umbral. Disco bajo y crítico son un mismo incidente: pasar de uno a otro no repite antes de 4 h y se cierra con un solo «Resuelto». Cada mensaje lleva «Deploy» e «Infraestructura», así que pasa el filtro por palabra clave del bot de deploy. Si el envío falla, reintenta al minuto. Solo corre con `--all-tenants` (producción).

**Límites de la detección:**

- El estado vive en la memoria del proceso (no depende de Postgres ni de Redis). Un reinicio del `calendar-worker` puede repetir un aviso y, si se reinicia más seguido que cada ~3 minutos, retrasar (mientras dure) los de Postgres y Redis, que necesitan 3 fallos.
- Un `SELECT 1` cada 60 s puede no ver bucles de reinicio muy breves ni una base que solo admite lectura. En el incidente del 2026-12-21 lo cubre el aviso de disco.

**Hay que configurar el destino:** `QUALIFY_DEVOPS_WEBHOOK_URL` (y `_SECRET`) en `.env.prod`; si falta, usa `QUALIFY_SUPPORT_WEBHOOK_URL`; sin ninguna, solo queda en el log (`infra.watch.no_channel` al arrancar, `infra.watch.active` mientras dure el problema).

**Qué NO cubre:** el servidor entero caído, el `calendar-worker` muerto (o que no llegó a arrancar: un deploy con Postgres caído no lo levanta) y la falta de red de salida. No hay un monitor externo que vigile desde fuera (§11, punto 6).

## 11. Pendientes conocidos (no bloquean el despliegue)

1. ~~**El callback OAuth termina en JSON.**~~ **Resuelto (QUA-123, 2026-10-06).** `/api/connections/callback` responde siempre `303` a `/connections?connect=<código>` (`active`, `degraded`, `link_required`, `page_access_required`, `invalid_state`, `denied`) y la pantalla muestra el aviso correspondiente. En la URL sólo viaja ese código: ni ids, ni usuario, ni conteos (los conteos de páginas siguen en el log del servicio `api`). El destino sale de `QUALIFY_APP_URL` o, si no está, de `REFLEX_DEPLOY_URL`, que el compose ya fija a `QUALIFY_PUBLIC_URL`.
2. **El sentimiento de comentarios y menciones lo da Claude Haiku** (m-24854496) y está encendido desde el compose en `reflex` y `webhook-worker`:
   - `QUALIFY_SENTIMENT_PROVIDER` vale `haiku`. **Para apagarlo:** `QUALIFY_SENTIMENT_PROVIDER=off` en `.env.prod` y recrear esos dos servicios. Vacío no lo apaga: toma el valor del compose. Un nombre desconocido lo deja apagado y lo dice una vez en el log. Apagado no oculta lo ya analizado.
   - `QUALIFY_SENTIMENT_MAX_USD_PER_DAY` vale `0.10`: dólares por negocio y por día local, comentarios y menciones juntos. El techo total es ese tope por el número de negocios. Un tope ausente en el código, inválido o en cero deja el análisis apagado. **No conviene bajarlo de unos `0.02`:** cada llamada aparta cerca de US$0,003 (hasta unos 0,01 con 25 textos muy largos), aunque cueste mucho menos. Con un tope más bajo puede no caber una llamada, y los textos quedan sin analizar; solo lo dice el log.
   - Antes de cada llamada se aparta en `consumption_ledger` su costo máximo, con un candado por negocio, así que dos procesos no pueden pasar el tope. Lo que no cabe queda pendiente («Sin analizar») y sigue al día siguiente.
   - Cada pasada toma como mucho 100 comentarios por cuenta y 50 menciones por negocio, cada 10 minutos. Los que tenían etiqueta del modelo anterior no se vuelven a analizar. Las pasadas corren aparte de los mensajes: un mensaje de Instagram o WhatsApp espera el ciclo de 5 s, nunca una pasada ni una llamada a Claude.
   - **Si Claude no responde.** Una caída, la clave rechazada, el límite de uso o la cuenta sin crédito detienen el análisis de todos los negocios 5 minutos y no gastan intentos. Si una llamada es rechazada (400, 413, 422) o se demora más de 45 s, se le pregunta enseguida a Claude por un texto fijo e inofensivo, dentro del mismo tope diario. Si tampoco contesta, es una caída: esperan todos y nadie pierde intentos. Si contesta, el problema son los textos: solo espera ese negocio y ellos pierden medio intento. Si el tope no alcanza para preguntar, espera ese negocio y nadie pierde intentos. Cada vez van menos textos juntos (25, 5, 1) y el que falla va de último. Tras seis llamadas así, como mucho, ese texto no se vuelve a enviar. Una llamada que se demoró pudo cobrarse, así que su reserva no se devuelve: si Claude pasa horas sin contestar a tiempo, un negocio puede gastar su tope y esperar hasta el día local siguiente. No pierde textos. En el log: `comment sentiment: all paused` o `comment sentiment: tenant=… paused`.
   - **`negativo` no es fiable** ([SENT-HAIKU-001](modelos-generativos/pruebas.md#sent-haiku-001)): encontró 8 de 12 quejas. Nada puede concluir «no hay quejas» ni decidir solo con ese dato. Un positivo o neutro con confianza menor a 0,7 se guarda como dudoso (`uncertain`, `sentiment_uncertain`). En pantalla: «Negativa · no fiable», «sin certeza», «No fiable: puede haber más» bajo el total de negativas y un aviso: aunque diga 0 puede haber quejas, y los totales incluyen las que dicen «sin certeza».
3. **La API HTTP no tiene login real.** Las rutas `/api/*` que exigen `Principal` usan `QUALIFY_DEV_PRINCIPALS`; vacío = 401 (seguro). La UI no las necesita (llama a los servicios en proceso). El callback OAuth y `/public/media/*` no la usan.
4. **Nombres `DEV` en la llave maestra** (`QUALIFY_DEV_FERNET_KEY`, `QUALIFY_DEV_KEY_ID`) y default commiteado en `crypto.py`: el compose lo vuelve obligatorio, pero el código sigue cayendo a la llave de desarrollo si se ejecuta fuera de este compose. Renombrar + fail-closed en código es trabajo aparte (también lo pide `plan-cicd-staging.md` §5.4).
5. **Divergencias con [`plan-cicd-staging.md`](plan-cicd-staging.md)** (plan del mismo día, aún sin firmar): ese plan propone construir las imágenes en GitHub Actions, publicarlas en GHCR y desplegar por SSH con llave forzada desde Actions; este PR construye **en el servidor** a partir de un `git archive` lanzado desde el Mac (lo que se pidió: el fundador despliega desde su Mac, sin depender de CI ni de secretos en GitHub). El compose ya está parametrizado por `QUALIFY_IMAGE_TAG`, así que migrar a imágenes de GHCR después es cambiar `build:` por `image: ghcr.io/...` y `build` por `pull` en `deploy.sh`. Tampoco hay aún `GET /api/health` (el healthcheck usa `/openapi.json`) ni respaldo a R2.
6. **Monitoreo externo** (un ping HTTP cada 5 min desde un servicio gratuito) — no configurado. El aviso interno de §10.2 no lo reemplaza: si el servidor entero cae, nadie avisa.

## 12. Cómo se verificó (2026-10-05, en el Mac, sin servidor)

*(Desde 2026-10-14 el compose de producción no publica puertos: para repetir este smoke añadir `-f deploy/docker-compose.standalone.yml`, que publica el Caddy de Qualify en `QUALIFY_HTTP_PORT`, y crear una vez `docker network create qualify-edge`.)*

El mismo `deploy/docker-compose.prod.yml`, con un proyecto Compose aparte (`-p qualify-smoke`, sin chocar con el stack de desarrollo), un `.env` desechable y Caddy en `http://localhost:18480` sin TLS (`QUALIFY_DOMAIN=http://localhost`, `QUALIFY_PUBLIC_URL=http://localhost:18480`, `QUALIFY_HTTP_PORT=18480`, `QUALIFY_HTTPS_PORT=18443` y, desde m-24946266, `QUALIFY_FRONTEND_API_URL=http://0.0.0.0:18480`: el frontend ya no lleva el dominio horneado, abre el websocket contra el host que sirvió la página, y en http sin puerto por defecto hay que decirle el puerto):

```bash
QUALIFY_ENV_FILE=/ruta/.env.smoke docker compose -p qualify-smoke \
  --env-file /ruta/.env.smoke -f deploy/docker-compose.prod.yml up -d --build
```

| Comprobación | Resultado |
|---|---|
| `docker build --target app` / `--target web` | OK (imagen app 380 MB, sin torch; `reflex export` en ~25 s) |
| `migrate` sobre volumen vacío | `0001 → 0040` aplicadas; `bootstrap_db_roles` fija las 3 contraseñas; re-ejecutarlo es inocuo |
| Roles | Los tres DSN de la app conectan; las contraseñas de desarrollo (`app_dev`, …) son **rechazadas** |
| `/`, `/login`, `/signup`, `/brand`, `/design` | 200 (estático desde Caddy) |
| `/drafts/abc123` (ruta dinámica) | 200 (fallback SPA) |
| `/ping`, `/_health` | 200 (backend de Reflex) |
| `/api/connections/callback?code=x&state=x` | **403** `invalid or expired state` → llegó a FastAPI (no 502). *Desde QUA-123 la respuesta esperada es **303** a `/connections?connect=invalid_state`.* |
| `/public/media/<token inexistente>` | 404 desde FastAPI |
| `/public/catalog-media/<uuid>/<uuid>/<firma de 43 caracteres>.jpg` (firma mala) | 404 desde FastAPI (`application/json`), no el HTML del frontend (m-25021431) |
| `/avatar/tiktok/nobody`, `/r2media/<token malo>` | 200 / 404 desde el backend de Reflex (`api_transformer`) |
| WebSocket `/_event` | `101 Switching Protocols` + paquete de apertura de Engine.IO; en un navegador real, `/connections` sin sesión ejecuta su `on_load` por el websocket y redirige a `/brand/start` |
| Puertos publicados | Sólo Caddy; `postgres`/`redis`/`api`/`reflex` sin puertos en el host |
| Falta `QUALIFY_DEV_FERNET_KEY` | `docker compose` se niega a arrancar (error de interpolación) |
| Worker embebido en `reflex` | Log `calendar.embedded.off` |
| `calendar-worker` | Arranca `--all-tenants`, primer tick `tenants=0` |
| `backup-db.sh` + restauración de §8 | Dump + globals escritos; `DROP/CREATE DATABASE` + `pg_restore` recupera una fila testigo, `alembic_version = 0040` y las 48 políticas RLS |
| `caddy validate` con el dominio real | `Valid configuration` |
| Contraseñas crudas de BD dentro de `api`/`reflex` | Vacías (sólo llegan los DSN por rol; la del dueño superusuario no la tiene ningún proceso que sirve tráfico) |
| `QUALIFY_CALENDAR_WORKER_INTERVAL=45` con el perfil activo | El worker arranca con `interval=45s` |
| `deploy.sh deploy HEAD` en un "servidor" vacío (con un `ssh` de prueba que ejecuta en local) | `git archive` → release → build → migrate → `up` → `current` → los tres chequeos `ok`, salida 0 |
| `deploy.sh deploy` con `.env.prod` roto (sin llave Fernet) | Falla con salida 1 y `current` **sigue** en el release anterior, que sigue sirviendo |
| `deploy.sh status` / `deploy.sh backup` (mismo `ssh` de prueba) | `ok` en los tres chequeos y salida 0; si un chequeo no da el código esperado, `FAIL` y salida ≠ 0 (camino ejercitado en la primera corrida, que además destapó un fallo con arreglos vacíos en bash 3.2, ya corregido) |

No verificado localmente: la emisión real del certificado (requiere DNS apuntando al servidor), el build en x86 del servidor (aquí fue arm64), el perfil `render` (su imagen no se construyó en esta sesión) y `deploy.sh` a través de un ssh real (se probó con un `ssh` de prueba que ejecuta los mismos comandos en local).

## 13. Claude Code en el servidor (Remote Control)

**Decisión del fundador, 2026-10-12:** una sesión de Claude Code corre **en el servidor**, como el usuario `deploy`, y se maneja desde claude.ai/code o la app móvil de Claude con *Remote Control*, para operar producción (estado, logs, diagnóstico, reinicios, rollbacks, respaldos) sin abrir el Mac. Se evaluaron tres modelos — usuario restringido a un script fijo, sin Claude en el VPS, y Claude como `deploy` — y se eligió el último a sabiendas de lo que implica:

- `deploy` está en el grupo `docker`, que **equivale a root**: Claude puede leer `.env.prod`, la base de datos con datos de clientes y cualquier volumen. Lo que lee viaja a Anthropic como parte de la conversación.
- La sesión entra con la cuenta **Pro/Max personal** del fundador: quien acceda a esa cuenta de claude.ai maneja producción. Conviene tener 2FA activo en ella.
- Las reglas de `/etc/claude-code/managed-settings.json` (instaladas por el script) son **cinturón contra accidentes, no frontera de seguridad**: la documentación de Claude Code aclara que las reglas de Bash comparan texto, no el programa que corre. Bloquean lo obvio — `down -v`, `docker volume rm/prune`, `system prune`, `DROP DATABASE`, leer o editar `.env.prod` — y desactivan el modo `bypassPermissions`, así que cada comando que cambia algo pide aprobación (desde el móvil, un toque).
- Si un día hace falta que el modelo sea frontera de verdad, el camino es el modelo descartado: usuario `claude` sin `docker`, con `sudo -u deploy` sólo sobre un script fijo, igual que la llave del CI (§7.1).

**Qué se instala** (`deploy/bootstrap-claude.sh`, idempotente): `tmux`; Claude Code para `deploy` con el instalador nativo oficial (`~deploy/.local/bin/claude`, se actualiza solo); `qdc`, el alias `dc` de §7 convertido en comando (los alias no existen en el shell no interactivo de Claude); `qualify-claude`, que arranca o re-engancha la sesión en `tmux`; los *managed settings*; y `/opt/qualify/CLAUDE.md` (fuente: `deploy/claude-server.md`), con las reglas de operación que Claude lee al arrancar.

**Montaje (una vez):**

1. Desde el Mac, con el alias que entra como **root**:
   ```bash
   just claude-bootstrap qualify-prod
   ```
2. Iniciar sesión — es interactivo y no se puede automatizar (Remote Control no acepta API key ni el token de `claude setup-token`):
   ```bash
   ssh deploy@<IP>
   claude          # dentro: /login → tecla c copia la URL → abrirla en el navegador del Mac → pegar el código
   ```
   Salir con `/exit`.
3. Arrancar la sesión remota, en el mismo ssh:
   ```bash
   qualify-claude
   ```
   La primera vez pregunta si habilitar Remote Control (`y`) y si confiar en `/opt/qualify` (`y`). Muestra una URL y un QR. Desengancharse con **Ctrl-b d**: la sesión sigue viva en `tmux` al cerrar el ssh.
4. En claude.ai/code o en la app móvil aparece la sesión **`qualify-prod`**.

**Operación:**

| Situación | Qué hacer |
|---|---|
| Volver a la terminal de la sesión | `ssh deploy@<IP>` → `qualify-claude` (re-engancha) |
| La red se cayó más de ~10 min y la sesión desapareció | `qualify-claude --continue` (retoma la conversación; funciona durante ~4 h) |
| Reinicio del servidor | La sesión **no** vuelve sola: `qualify-claude` de nuevo |
| Aviso de que el login vence (llega con 3 días) | En la sesión, `/login` otra vez; si vence, Remote Control se detiene hasta re-loguear |
| Cambiar las reglas de Claude | Editar `deploy/bootstrap-claude.sh` / `deploy/claude-server.md` en el repo y repetir `just claude-bootstrap qualify-prod` |
| Quitarlo | `ssh deploy@<IP> 'tmux kill-session -t claude; ~/.local/bin/claude logout'` |

**Límites:**
- Desde el servidor Claude sólo puede desplegar shas cuyas imágenes **ya están en GHCR** (`/opt/qualify/bin/server-deploy.sh deploy|rollback <sha>`): un commit nuevo de `main` lo despliega el workflow `deploy` (§7.1). No hay checkout del repo ni credenciales de GitHub en el servidor, a propósito.
- Requisitos que la documentación de Remote Control impone y conviene no romper: no exportar `ANTHROPIC_API_KEY` en el entorno de `deploy` (bloquea Remote Control), ni `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`. Sólo usa HTTPS saliente: no hay que abrir puertos ni tocar `ufw`.
- Memoria: el proceso de Claude Code ocupa unos cientos de MB; en un CX23 con el stack completo hay margen, con el perfil `render` activo, vigilar `free -h`.
- **Sin verificar todavía contra un servidor real** (se escribió el 2026-10-12 desde el Mac): que `remote-control` aplique los *managed settings* a sus sesiones (es lo esperado, son procesos locales) y que la app de escritorio de Claude pueda engancharse a la sesión (la documentación sólo nombra claude.ai/code y la app móvil).

### Medir la cola antes de activarla (m-24861079)

`just mem-creative-worker` ejecuta la preparación real del worker y su
`PipelineExecutor.finish` con las dependencias de la imagen de producción y las
fuentes actuales montadas de solo lectura. Crea Postgres/Redis propios, migra y
configura sus roles con contraseñas sintéticas. La red Docker es `--internal`, sin
puertos publicados ni ruta hacia proveedores. No carga `.env`, credenciales del
host ni datos de clientes. El S3 simulado corre en otro contenedor: su memoria y
caché de disco no se atribuyen al worker medido.

```bash
# Construir dependencias si la imagen local todavía no existe.
docker build -f deploy/Dockerfile --target deps -t qualify-memtest:deps .
just mem-creative-worker
# Comparación con videos habituales, sin sustituir la prueba del límite.
just mem-creative-worker qualify-memtest:deps -- --download-mib 40
```

El escenario incluye servicio de producción en reposo, preparación de un carrusel
de diez imágenes PNG de 2048 px y dos finalizaciones simultáneas de videos de
**200 MiB cada uno**, con subida R2 y checkpoints Postgres reales. Solo se simulan
las respuestas de proveedores. Los archivos temporales conservan el límite de
200 MiB; HTTPS y cada redirección se validan. Una copia durable por revisión y
trabajo permite recuperar un fallo posterior de Postgres sin volver a descargar
el video ni enviar una generación pagada.

Las líneas `MEASURE` muestran RSS, máximo RSS, memoria actual y pico del cgroup.
`MEASURE-DONE` incluye porcentaje del límite y eventos OOM; `MEASURE-CONTAINER`
confirma el límite y la salida de Docker. La ejecución falla con código 1 si el
pico alcanza el 95 % de 512 MiB, o 137 si el kernel mata el proceso. El arnés
elimina sus contenedores y red al terminar, también ante fallos. No habilitar la
cola con una medición roja. El resultado no estima latencia ni calidad de los
proveedores y no reemplaza el seguimiento de memoria después de activar.

Medición local del 2026-10-27: antes del cambio, dos finalizaciones de 200 MiB
provocaban OOM (salida 137). Con descarga y subida por archivo, liberando el caché
del prefijo ya consumido, el mismo escenario alcanzó 201,6 MiB (39,38 % del
límite), sin eventos `max`, `oom` ni `oom_kill`. El carrusel alcanzó 170,1 MiB.
Evidencia reproducible: `testing/evidence/m-24861079/creative-worker-memory.json`.
El consejo de caché se aplica al prefijo completo porque un rango pequeño de
lectura no permite expulsar los folios grandes de Linux. No cambia el contenido
del archivo ni la concurrencia de dos finalizaciones.
