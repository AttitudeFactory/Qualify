# Inventario — Transacciones abiertas durante una llamada externa

**Ticket:** [m-25398461](https://project.larksuite.com/5h2wsx/issue/detail/25398461) (RL-19) ·
**Épica:** [Rendimiento y entorno local](epica-rendimiento-entorno-local.md) ·
**Código revisado:** `main` en `a582db7fa`, 2026-12-24

## Resumen

Hay **16 lugares** que esperan a otro servicio con una transacción de Postgres abierta.

- **9 se dejan como están:** 1, 2, 4, 5, 10, 11, 12, 13 y 14.
- **6 necesitan un límite de espera:** Claude (3, [m-25406499](https://project.larksuite.com/5h2wsx/issue/detail/25406499)) y R2 (6, 7, 9, 15 y 16,
  [m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)).
- **1 debe sacar la llamada de la transacción:** el aviso de costo (8, [m-25406498](https://project.larksuite.com/5h2wsx/issue/detail/25406498)).
- **`idle_in_transaction_session_timeout` no se enciende en ningún proceso con este cambio.** En
  `calendar-worker` soltaría a mitad de una publicación el candado que evita publicar dos veces.
- Ningún candado necesita rediseño, así que no hay ADR.

## Por qué importa

Mientras dura la espera, la conexión queda ocupada y Postgres la muestra como
`idle in transaction`. Eso cuesta dos cosas:

- **Conexiones.** Cada proceso usa los valores por defecto de SQLAlchemy: 5 conexiones, 10 más
  si hacen falta y 30 s de espera por una libre. Cada candado ocupa una, además de las que abra
  el trabajo que protege.
- **Filas y candados retenidos.** Quien necesite la misma fila espera, o recibe «ocupado».

## Los casos

Las rutas parten de `packages/api/src/qualify_api/`, salvo la 15. Los tiempos son los que permite
la configuración, no una medida, y se aplican a **cada operación de red**, no al total: una subida
lenta que avanza puede durar más. **«R2 sin límite propio»** significa los valores de boto3: 60 s
para conectar, 60 s por lectura y reintentos.

### Publicar en Meta

| # | Qué hace y dónde | A quién espera y cuánto | Si otro intenta lo mismo | Propuesta |
|---|---|---|---|---|
| 1 | Inicia una publicación: `planner/executor.py:301`. `calendar-worker` | R2 sin límite propio, para comprobar y leer el archivo. Redis sin tiempo máximo, para el enlace de una imagen. Meta: crear, 60 s; subir, 600 s | Recibe `BUSY` | **Dejarlo.** A propósito (`planner/locks.py:4-12`): sacar la llamada permitiría publicar dos veces |
| 2 | Avanza una publicación: `planner/executor.py:383`. `calendar-worker` | Meta: estado, 5 s; publicar, 60 s. En un carrusel, hasta 10 archivos a la vez, por video, R2 y 600 s para subir; por imagen, Redis y 60 s | Recibe `BUSY` | **Dejarlo.** A propósito, por lo mismo |

`calendar-worker` atiende las publicaciones de un negocio una tras otra, así que una subida lenta
retrasa las siguientes. Es un costo aceptado, no un fallo del candado.

Si se pone un límite a R2 también aquí, hay que tener en cuenta que una comprobación fallida del
archivo aplaza esa publicación: vuelve a «programada» y se intenta de nuevo en la siguiente pasada,
hasta 24 h después de su hora.

### Otros candados por trabajo

| # | Qué hace y dónde | A quién espera y cuánto | Si otro intenta lo mismo | Propuesta |
|---|---|---|---|---|
| 3 | Analiza comentarios: `comment_analysis/runner.py:141`. `webhook-worker` y `reflex` | Claude: hasta 4 llamadas de análisis y hasta 20 borradores de respuesta por pasada. Valores del SDK: 600 s y 2 reintentos, unos 30 min por llamada en teoría | Se salta la cuenta | **Poner un tiempo máximo propio** ([m-25406499](https://project.larksuite.com/5h2wsx/issue/detail/25406499)). A propósito: no pagar dos veces. Muy corto, se pagaría una respuesta que no se guarda |
| 4 | Lee resultados de anuncios: `ads/reads_cli.py:76`. `ads-reads-worker` | Meta Marketing, hasta 100 promociones por pasada; 30 s, más las pausas que pida Meta, sin tope | Sale con `busy: 1` | **Dejarlo.** A propósito: una sola lectura a la vez, en un proceso aparte |
| 5 | Registra un negocio: `auth/service.py:341`. `reflex` y CLI de altas | Supabase Auth, hasta 2 llamadas de 15 s | **Espera**, si es el mismo correo | **Dejarlo.** A propósito. Sacar la llamada puede dejar una cuenta sin negocio |
| 6 | Borra los archivos de una conexión: `connections/purge.py:405`. `connection-purge-worker` y CLI | R2 sin límite propio, en lotes de 1.000 | Recibe `ConnectionPurgeBusy` | **Poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)) y dejar el candado, que es a propósito. El reintento debe seguir desde lo pendiente |
| 10 | Sube a Meta la clave del pedido por WhatsApp: `whatsapp/flow_keys.py:214` y `:299`. `webhook-worker` y CLI | Meta WhatsApp, 5 s | Recibe `FlowKeyBusy` | **Dejarlo.** El código no dice si es a propósito, pero la espera es corta y evita subir dos claves distintas |
| 11 | Crea el formulario de pedido: `whatsapp/flows.py:806`, `reflex` y CLI. Retira el anterior: `:633`, solo CLI | Meta WhatsApp, varias llamadas de 5 s | Recibe `FlowBusy` | **Dejarlo.** A propósito. Desde la CLI puede ocupar 3 conexiones a la vez |
| 12 | Lee los hashtags de la semana: `hashtags/weekly.py:997` (negocio) y `:866` (hashtag). `reels-worker` y CLI | ScrapeCreators, hasta 5 lecturas de 20 s | Recibe `BUSY` | **Dejarlo.** A propósito: no pagar dos veces |
| 13 | Avisa por correo que se borrarán piezas: `creative/retention_mail.py:511` y `:544`. `calendar-worker` | Supabase Auth, una consulta por persona, y Resend, un envío por lote; 15 s cada una, sin tope total | **Espera**, si es el mismo negocio | **Dejarlo.** A propósito en parte. Separar el envío del registro arriesga un correo repetido |

Posterior a esta revisión (m-24854496): el análisis de menciones, `mentions/composition.py`
(`_locked_mention_pass`), retiene un candado por negocio como el caso 3 y por el mismo motivo. Cada
llamada de sentimiento a Claude, de comentarios o menciones, espera 45 s como máximo y no reintenta.

### Filas bloqueadas

| # | Qué hace y dónde | A quién espera y cuánto | Si otro intenta lo mismo | Propuesta |
|---|---|---|---|---|
| 7 | Borra archivos de la precarga de marca: `creative/brand_prefill_media.py:57`. `calendar-worker` y `reflex` | R2 sin límite propio | **Espera**, también quien edite esa marca | **Poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)). El código no dice si es a propósito. Lo pendiente ya se reintenta al día siguiente |
| 8 | Avisa al equipo que un negocio pasó su tope de gasto: `plans/cost_alerts.py:128`, llamada en `:164`. `calendar-worker` y CLI | Lark, 5 s | **Espera** | **Sacar la llamada de la transacción** ([m-25406498](https://project.larksuite.com/5h2wsx/issue/detail/25406498)). El código no dice si es a propósito. Hay que evitar el aviso repetido |
| 9 | Borra la portada de un reel: `referentes/reel_covers.py:208`. `reels-worker` y CLI | R2 sin límite propio | **Espera** | **Poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)). A propósito: fila y archivo cambian juntos |
| 15 | Sube un archivo de una conexión: `packages/shared/src/qualify_shared/objects/gate.py:602`. `reflex` (publicar, adjuntar, miniaturas), `api` (miniaturas) y CLI de recuperación | R2 sin límite propio, hasta 300 MB | El borrado de esa conexión **espera** | **Poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)). A propósito: que nada se suba a una cuenta que se está borrando. Un límite total cortaría subidas grandes que avanzan |
| 16 | Hace la lista de archivos por borrar de una conexión: `connections/purge.py:295`, llamada en `:325`. `connection-purge-worker` y CLI | R2 sin límite propio, varias páginas por lista | **Espera** quien necesite la fila de esa conexión, incluidas las subidas del caso 15 | **Poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)). A propósito, por lo mismo que el 15 |

### Servicio interno

| # | Qué hace y dónde | A quién espera y cuánto | Si otro intenta lo mismo | Propuesta |
|---|---|---|---|---|
| 14 | Prepara las miniaturas del correo final: `mail/final_summary.py:147`. `creative-worker` | Redis sin tiempo máximo, una escritura por miniatura | No toma candado propio | **Dejarlo.** A propósito. Redis está en el mismo servidor |

## Cobertura por puerta

Todas las puertas de `qualify_shared.db` ([reglas de arquitectura](../.claude/rules/arquitectura.md)):

| Puerta | Casos |
|---|---|
| `tenant_session` | 1, 2, 3, 7, 10, 11, 12, 13, 14 y 15 |
| `admin_session` | 4, 5 y 8 |
| `global_session` | 9 |
| `connection_purge_session` y su candado `connection_purge_lock` | 6 y 16 |
| `credential_session` | Ninguno encontrado |
| `webhook_session` | Ninguno encontrado |
| `webhook_worker_session` | Ninguno encontrado |
| `creative_worker_session` | Ninguno encontrado |
| `reels_worker_session` | Ninguno encontrado |

## ¿Se puede encender `idle_in_transaction_session_timeout`?

Al vencer, Postgres cierra la sesión y suelta sus candados, aunque el proceso siga esperando a
Meta. La prueba 3 de abajo lo demuestra. La tabla cubre los procesos que quedan encendidos; las
CLI y las tareas de una sola vez tampoco lo llevan.

| Proceso | Decisión |
|---|---|
| `calendar-worker` | **No:** podría publicar dos veces (1 y 2). También 7, 8 y 13 |
| `webhook-worker` | **No:** podría pagar dos veces a Claude (3) o subir dos claves (10) |
| `reflex` | **No:** cortaría registros y subidas en curso (5 y 15). También 3, 7 y 11 |
| `api` | **No:** cortaría subidas en curso (15) |
| `ads-reads-worker` | **No:** permitiría dos lecturas a la vez (4) |
| `connection-purge-worker` | **No:** soltaría el candado a mitad de un borrado (6 y 16) |
| `reels-worker` | **No:** podría pagar dos veces la misma lectura (12). También 9 |
| `creative-worker` | **Todavía no:** espera a Redis (14) |
| `conversations-worker`, `whatsapp-worker`, `media-worker` | **Candidatos:** no se les encontró ningún caso, lo que no prueba que no exista. Se decide con los datos de RL-15 ([m-25406501](https://project.larksuite.com/5h2wsx/issue/detail/25406501)) |

Si se enciende, va por proceso: nunca para toda la base ni para un rol que use también un
proceso que publica.

## Señal de alerta

Una sesión `idle in transaction` por más de **30 s** que no corresponda a un caso de esta lista es
un caso nuevo o un error. Hoy nada la vigila. Consulta de solo lectura:

```sql
SELECT pid, application_name, now() - state_change AS quieta, left(query, 80)
FROM pg_stat_activity
WHERE state LIKE 'idle in transaction%' AND now() - state_change > interval '30 seconds'
ORDER BY quieta DESC;
```

`application_name` es el nombre del proceso: búscalo en las tablas de arriba. Si no corresponde a
ningún caso, abre un ticket y agrégalo aquí. No cierres una sesión de `calendar-worker`: soltaría
el candado de una publicación en curso.

## Pruebas del candado

En `packages/api/tests/test_planner_db.py`, contra un Postgres real y con un Meta simulado que no
contesta:

1. `test_a_second_start_is_busy_while_meta_has_not_answered_the_first`: el segundo inicio recibe
   «ocupado» y no llama a Meta.
2. `test_a_second_advance_is_busy_while_meta_has_not_answered_the_publish`: lo mismo al publicar.
3. `test_an_idle_in_transaction_timeout_drops_the_lock_under_its_holder`: con el tiempo máximo
   encendido, otro toma el candado mientras el primero cree que aún lo tiene.

## Cómo se hizo y qué no cubre

- Se buscaron los usos de todas las puertas en `api`, `shared`, `creative`, `scraper` y
  `Qualify/`: unos 1.270 bloques. Se leyó el código de los que podían llegar a una llamada externa,
  y una segunda revisión independiente repitió la búsqueda.
- Es una lectura del código, no una medida de producción. Una llamada escondida detrás de varias
  funciones pudo quedar fuera; la señal de alerta la mostraría.
- Cuánto dura cada espera de verdad se verá en RL-15.
- Las líneas citadas cambian con el código: si no coinciden, busca la función.

**Al agregar código:** no llames a un proveedor dentro de una transacción. Si hace falta para
sostener un candado, escribe el motivo junto al código, pon un tiempo máximo y agrega el caso aquí.
