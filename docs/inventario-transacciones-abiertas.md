# Inventario — Transacciones abiertas durante una llamada externa

**Ticket:** [m-25398461](https://project.larksuite.com/5h2wsx/issue/detail/25398461) (RL-19) ·
**Épica:** [Rendimiento y entorno local](epica-rendimiento-entorno-local.md) ·
**Código revisado:** `main` en `a582db7fa`, 2026-12-24

## Resumen

- Hay **15 lugares** que esperan a otro servicio con una transacción de Postgres abierta.
- Los dos que publican en Meta lo hacen a propósito: la transacción sostiene el candado que
  evita publicar dos veces.
- **`idle_in_transaction_session_timeout` no se enciende en ningún proceso con este cambio.** En
  `calendar-worker` soltaría ese candado a mitad de una publicación.
- Ningún candado necesita rediseño, así que no hay ADR. Lo que falta en varios casos es un
  límite de espera, y en uno sacar la llamada de la transacción.

## Por qué importa

Mientras dura la espera, la conexión queda ocupada y Postgres la muestra como
`idle in transaction`. Eso cuesta dos cosas:

- **Conexiones.** Cada proceso usa los valores por defecto de SQLAlchemy: 5 conexiones, 10 más
  si hacen falta y 30 s de espera por una libre. Cada candado ocupa una, además de las que abra
  el trabajo que protege.
- **Filas y candados retenidos.** Quien necesite la misma fila espera, o recibe «ocupado».

## Los casos

Las rutas parten de `packages/api/src/qualify_api/`, salvo la 15. «Espera máxima» es la que
permite la configuración, no una medida. En `httpx` y boto3 el límite se aplica a cada operación
de red, no al total: una descarga lenta que avanza puede durar más.

### Publicar en Meta

| # | Dónde | Proceso | Espera máxima | Si llega un segundo | ¿A propósito? | Propuesta y riesgo |
|---|---|---|---|---|---|---|
| 1 | `planner/executor.py:301`, inicio de la publicación | `calendar-worker` | Crear: 60 s por operación. Subir el archivo: 600 s por operación | Recibe `BUSY` | Sí (`planner/locks.py:4-12`) | **Dejarlo.** Sacar la llamada permitiría publicar dos veces |
| 2 | `planner/executor.py:383`, avance de la publicación | `calendar-worker` | Estado: 5 s. Publicar: 60 s. Un carrusel sube hasta 10 archivos a la vez: 600 s por operación | Recibe `BUSY` | Sí (mismo archivo) | **Dejarlo.** Mismo riesgo |

`calendar-worker` atiende las publicaciones de un negocio una tras otra, así que una subida lenta
retrasa las siguientes. Es un costo aceptado, no un fallo del candado.

### Otros candados por trabajo

| # | Dónde | Proceso | A quién espera y cuánto | Si llega un segundo | ¿A propósito? | Propuesta y riesgo |
|---|---|---|---|---|---|---|
| 3 | `comment_analysis/runner.py:141` | `webhook-worker`, `reflex` | Claude, hasta 4 llamadas por pasada. Valores del SDK: 600 s y 2 reintentos, unos 30 min por llamada en teoría | Se salta la cuenta | Sí: no pagar dos veces | **Poner un tiempo máximo propio** ([m-25406499](https://project.larksuite.com/5h2wsx/issue/detail/25406499)). Muy corto, se pagaría una respuesta que no se guarda |
| 4 | `ads/reads_cli.py:76` | `ads-reads-worker` | Meta Marketing, hasta 100 promociones por pasada. 30 s por operación, más las pausas que pida Meta, sin tope | Sale con `busy: 1` | Sí: una sola lectura a la vez | **Dejarlo.** Es un proceso aparte y nadie espera por él |
| 5 | `auth/service.py:341` | `reflex`, CLI de altas | Supabase Auth, hasta 2 llamadas de 15 s por operación | **Espera** (mismo correo) | Sí | **Dejarlo.** Sacar la llamada puede dejar una cuenta sin negocio |
| 6 | `connections/purge.py:405` | `connection-purge-worker`, CLI | R2, borrados en lotes de 1.000. 60 s para conectar y 60 s por lectura, con reintentos | Recibe `ConnectionPurgeBusy` | Sí | **Dejar el candado y poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)). El reintento debe seguir desde lo pendiente |
| 10 | `whatsapp/flow_keys.py:214` y `:299` | `webhook-worker`, CLI; `reflex` a través del caso 11 | Meta WhatsApp, 5 s por operación | Recibe `FlowKeyBusy` | No lo dice | **Dejarlo.** La espera es corta y evita subir dos claves distintas |
| 11 | `whatsapp/flows.py:806` y `:633` | `reflex`, CLI | Meta WhatsApp, varias llamadas de 5 s por operación | Recibe `FlowBusy` | Sí | **Dejarlo.** Puede ocupar 3 conexiones a la vez |
| 12 | `hashtags/weekly.py:997` (negocio) y `:866` (hashtag) | `reels-worker`, CLI | ScrapeCreators, hasta 5 lecturas de 20 s por operación | Recibe `BUSY` | Sí: no pagar dos veces | **Dejarlo** |
| 13 | `creative/retention_mail.py:511` y `:544` | `calendar-worker` | Supabase Auth, una consulta por persona, y Resend, un envío por lote; 15 s por operación, sin tope total | **Espera** (mismo negocio) | En parte | **Dejarlo.** Separar el envío del registro arriesga un correo repetido |

### Filas bloqueadas

| # | Dónde | Proceso | A quién espera y cuánto | Si llega un segundo | ¿A propósito? | Propuesta y riesgo |
|---|---|---|---|---|---|---|
| 7 | `creative/brand_prefill_media.py:57` | `calendar-worker`, `reflex` | R2, 60 s para conectar y 60 s por lectura, con reintentos | **Espera**, también quien edite esa marca | No lo dice | **Poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)). Lo pendiente ya se reintenta al día siguiente |
| 8 | `plans/cost_alerts.py:128` (llamada en `:164`) | `calendar-worker` | Lark, 5 s por operación | **Espera** | No lo dice | **Sacar la llamada de la transacción** ([m-25406498](https://project.larksuite.com/5h2wsx/issue/detail/25406498)). Hay que evitar el aviso repetido |
| 9 | `referentes/reel_covers.py:208` | `reels-worker` | R2, como el 7 | **Espera** | Sí: fila y archivo cambian juntos | **Poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)) |
| 15 | `packages/shared/src/qualify_shared/objects/gate.py:602` | `reflex` (publicar, adjuntar y miniaturas), `api` (miniaturas al sincronizar), CLI de recuperación | R2, subidas de hasta 300 MB, como el 7 | El borrado de esa conexión **espera** | Sí: que nada se suba a una cuenta que se está borrando | **Poner límite a R2** ([m-25406500](https://project.larksuite.com/5h2wsx/issue/detail/25406500)). Un límite total cortaría subidas grandes que avanzan |

### Servicio interno

| # | Dónde | Proceso | A quién espera y cuánto | Si llega un segundo | ¿A propósito? | Propuesta y riesgo |
|---|---|---|---|---|---|---|
| 14 | `mail/final_summary.py:147` | `creative-worker` | Redis, una escritura por miniatura; el cliente no fija un tiempo máximo | No toma candado propio | Sí | **Dejarlo.** Redis está en el mismo servidor |

## ¿Se puede encender `idle_in_transaction_session_timeout`?

Al vencer, Postgres cierra la sesión y suelta sus candados, aunque el proceso siga esperando a
Meta. La prueba 3 de abajo lo demuestra.

| Proceso | Decisión | Motivo |
|---|---|---|
| `calendar-worker` | **No** | Casos 1, 2, 7, 8 y 13. Riesgo de publicar dos veces |
| `webhook-worker` | **No** | Casos 3 y 10 |
| `reflex` | **No** | Casos 3, 5, 7, 11 y 15 |
| `api` | **No** | Caso 15 |
| `ads-reads-worker` | **No** | Caso 4 |
| `connection-purge-worker` | **No** | Caso 6 |
| `reels-worker` | **No** | Casos 9 y 12 |
| `creative-worker` | **No por ahora** | Caso 14 |
| `conversations-worker`, `whatsapp-worker`, `media-worker` | **Candidatos** | Sin casos encontrados. Se decide con los datos de RL-15 ([m-25406501](https://project.larksuite.com/5h2wsx/issue/detail/25406501)) |

Si se enciende, va por proceso: nunca para toda la base ni para un rol que use también un
proceso que publica.

## Señal de alerta

Una sesión `idle in transaction` por más de **30 s** que no corresponda a un caso de esta lista es
un caso nuevo o un error. Hoy nada la vigila. Consulta de solo lectura:

```sql
SELECT pid, usename, application_name, now() - state_change AS quieta, left(query, 80)
FROM pg_stat_activity
WHERE state LIKE 'idle in transaction%' AND now() - state_change > interval '30 seconds'
ORDER BY quieta DESC;
```

## Pruebas del candado

En `packages/api/tests/test_planner_db.py`, contra un Postgres real y con un Meta simulado que no
contesta:

1. `test_a_second_start_is_busy_while_meta_has_not_answered_the_first`: el segundo inicio recibe
   «ocupado» y no llama a Meta.
2. `test_a_second_advance_is_busy_while_meta_has_not_answered_the_publish`: lo mismo al publicar.
3. `test_an_idle_in_transaction_timeout_drops_the_lock_under_its_holder`: con el tiempo máximo
   encendido, otro toma el candado mientras el primero cree que aún lo tiene.

## Cómo se hizo y qué no cubre

- Se buscaron los usos de todas las puertas de `qualify_shared.db` en `api`, `shared`, `creative`,
  `scraper` y `Qualify/`: 1.265 bloques. Se leyó el código de los que podían llegar a una llamada
  externa. Las puertas sin casos solo ejecutan SQL en los bloques revisados.
- Es una lectura del código, no una medida de producción. Una llamada escondida detrás de varias
  funciones pudo quedar fuera; la señal de alerta la mostraría.
- Los tiempos salen de la configuración. Cuánto dura cada espera de verdad se verá en RL-15.
- Las líneas citadas cambian con el código: si no coinciden, busca la función.

**Al agregar código:** no llames a un proveedor dentro de una transacción. Si hace falta para
sostener un candado, escribe el motivo junto al código, pon un tiempo máximo y agrega el caso aquí.
