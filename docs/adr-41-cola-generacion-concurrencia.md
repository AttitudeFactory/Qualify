# ADR 41 — Cola de generación en Postgres y servicio `creative-worker`

**Estado:** `[APROBADO — firmado por Herwin Rey (fundador), 2026-10-24]` · propuesto por principal-architect el mismo día.
**Ticket:** m-24852157 · **Épica:** m-24852152 (`docs/epica-escalar-generacion.md`).
**Evidencia:** `docs/escalar-generacion-concurrencia.md` (data-scientist-fde, 2026-10-24: límites de BytePlus citados de la fuente, duración medida de las tareas, simulación de demanda).
**Revisión de seguridad:** `docs/seguridad-creative-worker.md` (forma parte de esta decisión).
**Numeración:** la épica habla de «ADR 40», pero el 40 se firmó el mismo día para SonarQube y Langfuse (`docs/adr-40-sonar-langfuse-gestionados.md`, PR #314). Esta decisión es la **41**.

## 1. Contexto

### 1.1 Lo que limita BytePlus (verificado en la fuente el 2026-10-24)

| Hecho | Valor | Consecuencia para el diseño |
|---|---|---|
| Tareas a la vez, Seedance 2.5 | **10 por modelo y por cuenta principal**, sumando versiones y subcuentas | Una llave aparte para desarrollo o evaluaciones **no** da más cupo: comparte las 10 |
| Borradores y finales | **Comparten las mismas 10** (el borrador es `draft: true` del mismo modelo) | Un final nocturno compite con las vistas previas del día si no se separan por horario |
| Pasarse de 10 | **No da error:** la tarea espera en una cola de BytePlus hasta 48 h (`execution_expires_after`) | El exceso es invisible para nosotros y para el dueño; nuestro adaptador abandona a los 8 min y el video se cobra igual |
| Pasarse de 600 por minuto | HTTP 429 (`ModelAccountRpmRateLimitExceeded`) | Hace falta espera adaptativa ante 429 (m-24852159) |
| OmniHuman 1.5 | **1 tarea a la vez** | Un carril propio de capacidad 1; dos presentadores a la vez ya hacen fila de ~12 min |
| `priority` 0–9 | Gratis, solo ordena la cola de BytePlus | No sirve como cobro: mientras nosotros no pasemos de 10, la cola de BytePlus está vacía |
| Modo flex o lotes con descuento | **No existe para Seedance 2.5** | «Agendar» no ahorra nada de proveedor |

### 1.2 Lo que hace hoy nuestro código

`InlineDispatcher` (`creative/dispatch.py`) lanza un `threading.Thread` por cada generación o final, sin tope, sin reparto por negocio y sin persistencia: el hilo muere con el proceso en cada despliegue. El adaptador espera 8 min **desde que crea la tarea, cola incluida**, y nadie llama a `get_task` después. El reaper da por muerto un carrusel animado largo que sigue vivo. Dos de esas fallas (m-24852154, m-24852156) cuestan dinero hoy y se arreglan sin este ADR; el resto necesita una cola que sobreviva al proceso.

### 1.3 Cuándo duele (simulación, uso típico al 50 % del cupo)

10 tareas a la vez sobran para 10 y 50 negocios en todos los escenarios. Con uso típico alcanzan hasta **~500 negocios**; en el peor caso (todos agotan el cupo y BytePlus va el doble de lento), hasta **~200**. OmniHuman se satura en el pico del fin de semana hacia **~420**.

### 1.4 Decisiones del fundador que dan forma a este ADR (2026-10-24)

1. Servicio nuevo `creative-worker`, ADR primero.
2. **Los finales de las publicaciones programadas se hacen de noche, con una segunda mirada:** el dueño confirma el final en «Tu semana» antes de que se publique. ux-designer diseña los indicadores.
3. El ticket a BytePlus para subir el cupo se manda hacia los **100 negocios** (m-24852172).
4. «Generar ya» solo se cobra en la **Fase 2** (m-24852171).
5. Respuesta a la primera versión de este ADR (mismo día): **todo final**, también el pedido a mano, pasa por `final_ready` y se confirma; el final se hace **la primera noche después de aprobar**; las del mismo día y «Publicar ahora», en el momento con prioridad; sin confirmar no se publica («Falta tu confirmación» 24 h, luego «Vencido»); «Pedir otra versión» de un final cuesta 1 vista previa y 1 video; aviso por correo a la mañana, sin WhatsApp (§3).

## 2. Decisión

1. **La cola vive en el único Postgres** (ADR 31). Una tabla `creative_jobs` (con `tenant_id`, RLS y la política `NULLIF` de siempre) guarda cada trabajo de generación que llama a un proveedor de pago: vista previa, final, presentador, escena animada de carrusel. El pedido del dueño solo **inserta** la fila, en la misma transacción que cambia el estado de la pieza (patrón outbox). Nada caro corre en la petición (regla 7).
2. **Un semáforo global por proveedor y modelo**, `vendor_slots`: una fila por cupo (`byteplus:seedance-2-5` × 10, `byteplus:omnihuman-1-5` × 1, …). Un trabajo solo se envía a BytePlus si tiene un cupo tomado, y lo suelta cuando la tarea de BytePlus termina (no cuando nuestro proceso muere). Así **nunca pasamos de 10 en BytePlus**: la fila que se forma es la nuestra, visible y ordenable, y no la de BytePlus, que es ciega. La tabla no tiene `tenant_id` ni RLS, a propósito (justificación en `docs/seguridad-creative-worker.md` §4).
3. **Un servicio nuevo, `creative-worker`**: un worker CLI en bucle, igual que `calendar-worker` o `whatsapp-worker`, con la **misma imagen `app`**. No es un runtime nuevo: es otro contenedor de Python del mismo código. Cada vuelta:
   1. recupera cupos con la concesión vencida (sin soltar los que tienen una tarea de BytePlus todavía viva: la vuelve a consultar por su id);
   2. por cada modelo con cupo libre, elige el siguiente trabajo con **reparto justo**: como máximo **2 a la vez por negocio y modelo**, por turnos entre negocios (el que menos tiene en curso y lleva más tiempo esperando va primero), respetando el carril y el plazo;
   3. **reclama** el trabajo y el cupo por la puerta propia del worker (`creative_worker_session`, §2.6) con `FOR UPDATE SKIP LOCKED`;
   4. **todo lo demás lo hace dentro de `tenant_session(job.tenant_id)`**: leer la pieza, volver a pasar el guardián de precio y de cupo del plan antes de la llamada de pago, enviar, guardar el `vendor_task_id` **antes** de esperar, consultar, asentar el resultado;
   5. suelta el cupo cuando BytePlus da la tarea por terminada (éxito, falla o `expired`).
4. **Dos carriles por modelo, sin cobro:**
   - **Inmediato** (vista previa, regenerar, final pedido a mano): lo que el dueño espera en pantalla. Siempre tiene **2 cupos reservados** de Seedance que el carril nocturno no puede tomar de día.
   - **Nocturno** (final de toda vista previa aprobada, con o sin fecha, salvo las del mismo día): se envía **la primera noche después de aprobar**, entre las **00:00 y las 06:00** hora del negocio, con plazo. 10 a la vez × 6 h ÷ 60 s por final ≈ **3 600 finales por noche**. 1 000 negocios con el cupo agotado hacen ~6 400 finales al mes (4 / 8 / 16 por plan, mezcla 60/30/10): ~210 por noche, el 6 % de esa capacidad.
   - «Generar ya» con prioridad y costo extra **no se construye ahora**: es la Fase 2 (m-24852171), cuando la espera p95 en el pico pase de ~3–5 min.
5. **El final se pide la primera noche después de aprobar** y su plazo es el más temprano de: (a) la creación del borrador + 7 días − 15 min (el id del borrador de BytePlus caduca a los 7 días, m-24852168); (b) la hora de publicación menos 12 h, si tiene fecha. Las publicaciones del mismo día y «Publicar ahora» van al carril inmediato con prioridad. **Todo final, de cualquier carril, espera la confirmación del dueño.** Detalle, estados, cobro y aviso en el §3.
6. **La puerta del worker** es un rol nuevo, `qualify_creative_worker`, con su módulo `qualify_shared/db/creative_worker.py`, hermano de `webhook_worker_session` (migración 0050). **Sin BYPASSRLS**: una política RLS de solo ese rol en `creative_jobs` y GRANT por columna (las de la cola, nunca el contenido), y GRANT en `vendor_slots`. Ningún otro privilegio. Detalle, amenazas y mitigaciones en `docs/seguridad-creative-worker.md`.
7. **`dispatch.py` cambia de implementación, no de contrato.** `TaskDispatcher` ya prevé el cambio: un `QueueDispatcher` inserta en `creative_jobs` en lugar de lanzar un hilo, con la misma firma de dos UUID. `InlineDispatcher` queda solo para pruebas y desarrollo local sin el worker. El reaper pasa a contar desde que BytePlus empieza a hacer la tarea (`running`) y desde la concesión del cupo, no desde la creación de la fila (m-24852166).
8. **Idempotencia y procedencia** (regla 5): clave natural `UNIQUE (tenant_id, draft_id, kind, revision, position)`, de modo que pedir dos veces el mismo final no paga dos; `vendor_task_id` se escribe una sola vez y un trabajo con `vendor_task_id` nunca se vuelve a enviar, solo se consulta; cada fila guarda el modelo, la versión de la tabla de precios y `queued_at` / `submitted_at` / `running_at` / `finished_at` para medir (m-24852158).
9. **Visibilidad sin fuga entre negocios:** la app no puede contar los trabajos de otros negocios (RLS). El worker publica en Redis, por modelo, solo agregados (cupos ocupados, largo de la fila, espera estimada), sin ids ni negocios, como ya hace el latido de `calendar-worker`. El aviso «Tu video está en fila…» (m-24852170) lee eso.

## 3. Finales con confirmación del dueño

Reglas del fundador del 2026-10-24 (respuesta a la primera versión de este ADR): **todo final pasa por la confirmación del dueño, sin excepción**, y el final nocturno se hace **la primera noche después de aprobar**, no la noche antes de publicar.

### 3.1 Cuándo se hace el final

| Caso | Carril | Cuándo |
|---|---|---|
| Vista previa aprobada, pieza programada para **otro día** | Nocturno | **La primera noche después de aprobar** (00–06 h, hora del negocio). Así «listo mañana temprano» es verdad y el final se pide lejos de la caducidad del borrador |
| Vista previa aprobada, pieza **sin fecha** | Nocturno | También la primera noche después de aprobar |
| Pieza programada para **el mismo día**, o «Publicar ahora» | Inmediato, con prioridad | En el momento |
| Final pedido a mano desde la pieza | Inmediato | En el momento |
| «Pedir otra versión» sobre un final | Igual que el final que reemplaza | Ver §3.5 por el cobro |

**Plazo del trabajo** (`deadline` en `creative_jobs`), el más temprano de:

1. **la creación del borrador + 7 días − 15 min**: el id del borrador de BytePlus caduca a los 7 días y después ya no hay final (m-24852168). Es el límite duro;
2. **la hora de publicación − 12 h**, si la pieza tiene fecha: otro tope, para que el dueño tenga una mañana para confirmar.

El carril nocturno pide el final en su primera noche. Si esa noche no llega antes del plazo (por ejemplo, se aprueba a las 23:50 para publicar a las 10:00), el trabajo pasa al carril inmediato con prioridad. Si un final nocturno falla, se reintenta esa misma noche y, si no alcanza, en el carril inmediato a primera hora, siempre dentro del plazo.

### 3.2 Estados del final

El bloque `params["draft"]` de `image_assets` (`creative/draft_mode.py`) gana estados. El nombre en código va en inglés; lo que ve el dueño lo decide ux-designer con `qualify-copy-es`.

| Estado (`status`) | Qué significa | ¿Se publica? |
|---|---|---|
| `draft` | La vista previa a 480p, aprobada o por aprobar | No |
| `final_scheduled` | **Nuevo.** Vista previa aprobada; el final espera su noche en `creative_jobs` (carril nocturno, con plazo) | No |
| `rendering` | El final se está haciendo | No |
| `final_ready` | **Nuevo.** El final a 1080p está en R2, **esperando que el dueño lo confirme** | **No** |
| `final` | El dueño confirmó el final (`confirmed_by`, `confirmed_at`, `confirmed_sha256` del objeto confirmado) | Sí |
| `failed` | El final falló; se reintenta mientras viva el id del borrador | No |

**Todo final pasa por `final_ready`**, sea nocturno, inmediato, del mismo día o de «Publicar ahora». Hoy `draft_pending(params)` = `status != "final"`, y el Planificador ya rechaza publicar un video pendiente (`R.MEDIA_DRAFT_PENDING` en `planner/publishable.py`). **Por eso la regla «nada se publica sin confirmación» queda en el dato, no en la pantalla:** `final_ready` es «pendiente» para el mismo guardián que ya existe. Se agrega un motivo propio, `R.MEDIA_FINAL_UNCONFIRMED`, para que el Planificador diga por qué no salió.

### 3.3 La confirmación

- Se confirma desde «Tu semana» (indicadores de ux-designer) o desde la ficha de la pieza: **una sola decisión**, «usar este video» o «pedir otra versión».
- En «Publicar ahora» y en las piezas del mismo día, el dueño confirma en cuanto el final aparece; la publicación sale en la primera vuelta de `calendar-worker` después de confirmar.
- La confirmación queda atada **al objeto** que el dueño vio (`confirmed_sha256` y la clave de R2). Si el final se rehace, la confirmación anterior no vale y el estado vuelve a `final_ready`. El guardián de publicación compara el hash del objeto que va a publicar con el confirmado.
- La confirmación es por pieza y revisión, no por evento: una pieza recurrente se confirma una vez.
- Es la **segunda aprobación humana** de la regla 4 aplicada al archivo que de verdad se publica: la primera es el ángulo y la vista previa; la segunda, el final.

### 3.4 Qué pasa a la hora de publicar si no está confirmado

**No se publica.** El ejecutor del calendario ya trata un `NotPublishable` antes de reclamar como `NOT_READY` (`planner/executor.py`, `try_execute`): el evento **sigue `scheduled`**, no se crea intento de publicación y no se llama a Meta.

| Momento | Estado del evento | Lo que ve el dueño (texto final de ux-designer) |
|---|---|---|
| Desde la hora de publicación y durante **24 h** (`EXECUTION_WINDOW`, `planner/rules.py`) | `scheduled`, `NOT_READY` por `MEDIA_FINAL_UNCONFIRMED` | **«Falta tu confirmación»**, con **«Confirmar y publicar ahora»** (confirma el final; sale en la siguiente vuelta, ≤ 60 s) y **«Elegir otra hora»** (reprograma: nueva hora, sube `revision`) |
| Pasadas las 24 h | `BLOCKED_EXPIRED` (QUA-115) | **«Vencido»**: hay que reprogramar. Nunca se publica tarde por su cuenta |

Si el final falló y no se pudo rehacer antes de la hora, el evento sigue el mismo camino: no hay archivo confirmado, no se publica.

### 3.5 Regla de cobro: «Pedir otra versión» sobre un final

**Pedir otra versión de un final descuenta del cupo del plan 1 vista previa y 1 video**: rehacerlo exige un borrador nuevo (el final sale del id de un borrador) y su final. Queda como regla del libro de consumo (épica de costos y cobro m-24848869, `docs/modelo-cobro-generacion.md`); el trabajo en `creative_jobs` lleva la referencia al consumo que lo pagó, para que un reintento por falla nuestra no vuelva a descontar.

**Otra versión de un final programado conserva la fecha de publicación** (decisión del fundador, 2026-10-24): el evento del calendario no se mueve ni se cancela; la versión nueva vuelve a `final_ready` y necesita su propia confirmación antes de esa hora. Si no se confirma a tiempo, sigue la regla del §3.4.

**Editar el texto o descartar con un final pedido** (m-25406928, m-25418467). El final no lleva nada del texto editado: sale de la vista previa, la receta guardada y el logo. Por eso:

| Al momento del cambio | Editar el texto | Descartar |
|---|---|---|
| En fila, sin pedir al proveedor | Se retira y vuelven sus segundos; aprobar de nuevo lo cobra y lo pide | Se retira y vuelven sus segundos |
| Tomado o enviado | Se conserva con su cobro; aprobar de nuevo no cobra ni pide otro | El descarte sigue; no vuelven |

**Finales de partes que el video ya no usa** (m-25460119). Descartar un video hecho de partes (Clip con partes de IA o video por partes) y quitar una parte en «Editar video» retiran, en la misma transacción, los finales **en fila y sin pedir** de sus partes, escenas y avatar: el trabajo queda cancelado y sus segundos vuelven una sola vez (`parts.withdraw_children_finals`). El video queda en borrador, listo para aprobarse: si la parte vuelve (versión anterior, «Cancelar»), aprobar la cobra y la pide una vez. Uno en camino, en duda o hecho no se cancela ni se devuelve. Como red, antes de pedirlo el `creative-worker` rechaza el final de una parte cuyo video está descartado, o por aprobar o aprobado sin usarla (un Clip armándose no cuenta): lo retira igual, sin gastar intento.

El `creative-worker` acepta un final pedido en una revisión anterior solo si el video visible es el que se pidió, el intento es el mismo y el cobro que lo pagó sigue vigente (`final_orders.order_stands`). Con otra versión a la vista lo rechaza.

Los finales que quedaron sin nadie que los haga se liberan con «Aprobar» o «Reintentar» (`final_orders.release_stranded`): el pagado y guardado se termina con su archivo; el que nunca llegó al proveedor se pide otra vez con el mismo cobro; el que falló, o cuya vista previa venció, devuelve sus segundos; el dudoso queda en revisión. Un trabajo cancelado, uno terminado sin resultado o un final sin trabajo no tienen regla todavía y se dejan como están. Las partes de «Video por partes» siguen su propio camino.

**Final 1080p en duda, en videos normales** (decisión de Deivid, 2026-12-26). «En duda» es que no se sabe si el proveedor recibió el pedido. Mientras sigue en duda no se pide otra vez y «Reintentar» no se ofrece. Cuando se da por fallido, los segundos vuelven al dueño; si luego cambia la pieza y la aprueba de nuevo, el final se pide otra vez. Al dueño se le cobra una sola vez.

- **Riesgo aceptado:** Qualify podría pagar dos veces ese final al proveedor. Es raro y evita dejar la pieza sin video final.
- **No vale para Clips con partes de IA:** ahí un final en duda nunca se reintenta (m-25406905).
- **Prueba que lo fija:** `test_a_final_in_doubt_that_failed_is_ordered_again_when_charged_again`.

**Final 1080p pagado que no se pudo cerrar** (decisión de Deivid, 2026-12-27, m-25419928). El worker prueba seis veces a traer el archivo de una tarea terminada; si no puede, el trabajo queda en `failed` con `finish_failed`. Eso no dice si hay video: puede faltar solo la descarga. Una pasada del `creative-worker`, cada minuto (`qualify_api.creative.final_recovery`), se ocupa de esos trabajos:

- **Retoma el mismo trabajo.** Pregunta por el id que ya existe y descarga. Nunca envía otro pedido pagado. Espera 2, 5, 15, 30 y 60 minutos, y luego cada hora.
- **El video sigue `rendering` mientras tanto.** No pasa por `failed`: eso devolvería los segundos y después entregaría el final gratis. «Intentar de nuevo» no se ofrece ni mueve nada.
- **Plazo: 24 horas** desde la primera vez que el worker se rindió, lo que vive el enlace del proveedor. Vencido, hace un último intento. También cierra a las 72 horas de haberse enviado la tarea.
- **Un solo «no conozco la tarea» (404) no basta.** Se da por perdido con tres seguidos, cada uno en un intento distinto y con su espera, o al vencer el plazo.
- **Si el archivo no llega,** una sola transacción escribe el gasto, deja el video en `failed` con `final_lost` y devuelve los segundos una vez, en el cobro que los pagó. Desde ahí se puede descartar la publicación.
- **Si la pieza ya muestra otra versión,** no se entrega nada: se cierra igual, con su gasto y su devolución.
- **Aprobar otra vez no lo pide de nuevo.** Con un texto nuevo, el final que el proveedor ya hizo o tiene sigue siendo el de la primera aprobación, con su cobro. Solo se piden y se cobran los videos que fallaron.
- **Solo el último pedido de un video lo toca.** Si hubo otro después, el viejo registra su gasto y nada más: ni cambia el estado ni devuelve segundos.
- **Lo devuelto no se entrega.** Mientras el proveedor tenga la tarea, ningún toque devuelve los segundos, aunque la vista previa haya vencido. Si aun así el video quedó `failed`, el worker no lo revive ni guarda el final encima: solo registra el gasto. Un final así, devuelto mientras viajaba y sin `final_lost` en su bloque, responde `blocked` a «Intentar de nuevo»: se vuelve a pedir aprobando de nuevo, con su cobro. Hoy ningún camino normal llega ahí. El reintento gratis (D9) es el del final que el proveedor falló.

| Lo que responde el proveedor | Gasto que se registra |
|---|---|
| Terminó bien, pero el archivo ya no se puede bajar | Los tokens reales |
| Falló, se canceló o venció | Ninguno: no lo cobra |
| No conoce la tarea (tres veces seguidas), o no responde y venció el plazo | El estimado del guardián de precio, con 0 tokens |

El gasto se escribe una sola vez por id de tarea.

**Envío sin respuesta (`submitting`, sin id).** A los 20 minutos se da por dudoso, los segundos vuelven al dueño y no se pide otra vez. Si el id aparece después:

- **Antes de los 20 minutos,** el final sigue como cualquier otro, con su cobro.
- **Después,** solo se registra lo que cobró el proveedor. No se entrega, no se cobra y no se devuelve otra vez.

El estado vive en el bloque `draft` del video (`final_recovery`), sin columnas nuevas. **Límites aceptados:** un envío en duda guarda su lugar en el proveedor hasta 48 horas; si su id nunca aparece, el gasto solo se ve con `just vendor-reconcile`. Tras 10 errores de consulta, un trabajo vuelve a la cola sin las esperas de arriba y conserva su cupo, hasta 24 horas (72 desde el envío si no se está recuperando): varios finales con una clave rota pueden ocupar cupos; ya pasaba con cualquier trabajo. Hay un interbloqueo teórico entre `_give_up_doubt` (ejecución y luego paso) y `_uncertain` (al revés): los dos capturan el error y dejan el mismo resultado. **Pruebas:** `test_final_recovery_db.py`.

**Lo que ve el dueño (m-25419928).** Mientras se recupera, la página de la publicación, «Aprobados», Tu semana, la revisión del final y la tarjeta de TikTok dicen «Tu video final sigue en camino. No tienes que hacer nada.», sin botón, también en el video por partes. Lo mismo un final en cola que aún espera su preparación. La página abierta se consulta sola (cada 5 s y, pasados 22 minutos, cada 30 s, hasta 24 horas, y solo mientras la pestaña siga abierta en ella) y muestra el final sin recargar. Un final perdido sigue diciendo que se perdió también cuando su vista previa pasa de 7 días. «Intentar de nuevo» solo aparece cuando el servidor puede pedir, retomar o devolver algo, y cada toque responde con un aviso: si por ahora no puede, «Ahora no podemos preparar tu video final. Inténtalo más tarde.». Un final perdido dentro de un Clip o de un video por partes deja la publicación sin botón de reintento y con «Crear otra publicación». En el video por partes, una parte que ya no puede tener su final (perdida, vencida, en duda, cancelada o sin intentos) quita el botón; mientras alguna vencida conserve sus segundos, el botón sigue solo para devolverlos. Con la hora ya pasada, Tu semana, el diálogo del evento y la revisión dicen si el video sigue en camino, se perdió o falta confirmarlo.

**Vista previa de video pagada que no se pudo traer** (decisión de Deivid, 2026-12-28, m-25419940). La misma regla para lo que no es un final: videos directos, escenas de personaje, partes con IA, videos por partes, escenas de carrusel y avatares (`qualify_api.creative.preview_recovery`, una pasada por minuto en el `creative-worker`).

- **Retoma el mismo trabajo** por su id, con las mismas esperas (2, 5, 15, 30, 60 minutos y luego cada hora). Nunca otro envío.
- **La publicación sigue `drafting`, con su cobro.** La limpieza de publicaciones atascadas (`reap_stale_drafts`) la respeta mientras un trabajo con id del proveedor pueda traer su video: sigue en curso (hasta 72 horas desde el envío), se abandonó y está en plazo, o su resultado ya está guardado y falta armarlo (hasta 2 horas). Un trabajo sin id se trata como antes.
- **Plazo: 24 horas** (Seedance) o **1 hora** (avatar, OmniHuman) desde que el worker se rindió o, si ya se vio terminada, desde que se vio terminada. Una respuesta «en cola» o «haciéndose» borra ese plazo, sus intentos y los 404; una de terminado no lo alarga. El tope desde el envío no se reinicia nunca y es de 72 horas, o 2 h 40 min para un avatar (cola, render y vida del archivo). Tres «no conozco la tarea» seguidos también lo cierran. La limpieza da 30 minutos más para el último intento.
- **Límite aceptado:** si el cupo único del avatar está ocupado por otro render, la limpieza puede devolver antes de que el intento de cierre corra. El dinero queda bien (una devolución; el gasto se registra cuando el intento corre y no se entrega nada), pero el paso no llega a `preview_lost` antes de la devolución.
- **Qué es un rechazo de OmniHuman:** solo una respuesta HTTP 200 con un código fuera de los de acceso. Un 429, un 5xx, un error de red o un estado HTTP desconocido es «sin respuesta»: el render puede seguir vivo y pagado.
- **Un avatar no ocupa su cupo mientras espera:** si OmniHuman no contesta, no conoce la tarea o el archivo no baja, el intento termina en el acto. Un render que rechaza con un código falla y devuelve, sin gasto; un «no conozco la tarea» sin haberlo visto terminado tampoco registra gasto.
- **Vencido,** una sola transacción escribe el gasto y `preview_lost` en el paso; el camino normal de fallo deja la publicación en `failed` y devuelve la creación una vez.
- **Si la publicación ya no espera el video** (falló, por ejemplo un Clip que detiene sus partes, o ya es otra versión), solo se registra lo que cobró el proveedor, una vez por id de tarea, y solo de los envíos de los últimos 7 días.
- **Lo que ve el dueño.** Mientras se recupera (`preview_recovery.preview_states`, una consulta por lista): al crear, «Tu video sigue en camino. No tienes que hacer nada: cuando esté listo, aparecerá en Por aprobar.»; en la publicación y en las tarjetas de partes y avatares, «Este video sigue en camino. No tienes que hacer nada.». Perdida y con la devolución en `creation_charges`: «No pudimos recuperar tu video y te devolvimos la creación. Créalo otra vez cuando quieras.»; sin la devolución, el texto de fallo de siempre. El menú «Crear publicación» sigue encendido y, si solo queda eso, consulta cada 60 s en vez de cada 8. La publicación, Crear, las partes y las tarjetas de avatar leen cada 60 s solo mientras la pantalla sigue abierta, hasta el mismo tope que un final (`PREVIEW_POLL_MAX_SECONDS`); al llegar dejan de leer, quitan el aviso de que sigue en camino y vuelve el de siempre. En las partes tampoco se dice mientras algo espera al dueño.

Sin migración: el estado vive en `creative_pipeline_steps.request['recovery']`. **Pruebas:** `test_preview_recovery_db.py`.

**Video que ya no se puede completar** (decidido el 2026-12-28, m-25434896). Vale para un Clip con partes de IA y para un video por partes ya aprobados.

- **Cuándo:** una parte ya no puede tener su final (perdida, sin intentos, bloqueada, vencida, cancelada o en duda) o, solo en un video por partes, el archivo en alta calidad de una parte hecha se perdió (`join_parts_gone`; un Clip no se cierra por esta señal). La pérdida exige que el almacenamiento mismo responda dos veces, con al menos 5 minutos entre ambas, que el archivo no está; si no puede responder, se reintenta. Es la misma regla de la pantalla (`clip_final_view`, `_dead_parts_final`), leída otra vez con el video bloqueado.
- **Qué pasa:** la pasada de cada minuto del `creative-worker` (`creative/unfinishable.py`) devuelve, sin que el dueño toque nada, los segundos de todas las partes, escenas y avatares del video, también los ya devueltos por otro motivo, con `final_refund_reason = video_incomplete`. Si arregla el video y lo aprueba otra vez, se cobran todos una vez y los finales ya hechos se reutilizan.
- **Mientras se pueda reintentar o recuperar,** solo vuelve lo de la parte que falló. Un video con todas sus partes hechas no se cierra.
- **Una parte en camino con el proveedor** devuelve la suya al terminar, bien o mal. Una parte que el dueño quitó del video no cuenta, y lo cobrado por una parte o un avatar quitado en una versión anterior no se devuelve (`docs/contrato-editor-unico.md`).
- **Finales en cola que no se han enviado.** En la misma transacción del cierre se cancelan (`creative_jobs.status = 'cancelled'` con `last_error = 'video_incomplete'`): al proveedor no se le pide nada de un video que no se puede completar. «No enviado» es el criterio de `withdraw_queued_finals` (en cola, sin tarea del proveedor y sin paso de envío empezado), leído con el candado del trabajo; lo enviado o en duda no se toca. El worker vuelve a comprobar el trabajo justo antes de enviar. Esta cancelación no es la del dueño: no deja el video sin remedio, no gasta un intento y, si el video se arregla (cambiar la parte, o descartar y restaurar) y se aprueba otra vez, esos finales se piden de nuevo y se cobran una sola vez. La repetición de la noche tampoco pide partes de un video por partes que ya no se puede completar, igual que en Clip. Lo cancelado así queda marcado en el video (`final_unsent_incomplete`, se limpia al pedirlo de nuevo): mientras otra parte explique el cierre, su vista previa vencida no cambia la causa que lee el dueño, y la repetición automática de la confirmación de la noche no lo lee. Descartar no necesita cancelar nada: solo se ofrece sin finales en cola ni en camino.
- **El gasto real** (`creative_usage_events`) no se toca: lo asume Qualify.
- **Descartar un video cuyo final falló** devuelve lo mismo, aunque todavía se pudiera reintentar, en Clip y en video por partes, una sola vez y en la misma transacción del descarte; el orden entre el descarte y el cierre no cambia el saldo. No se puede descartar mientras haya un final en camino, así que no queda nada por devolver después. Un video cuyo final no falló se descarta como siempre. Si el descartado se restaura y se aprueba, se cobra entero otra vez, una sola vez.
  Se avisa lo que devolvió ese descarte; si ya todo había vuelto, se dice que ya había vuelto (guardado en el video descartado para repetirlo al reabrirlo). Un video por partes descartado es solo para ver: el servidor rechaza cambiar o juntar sus partes hasta que se restaure.
- **Sin esperas:** primero se evalúa sin candados y solo el que ya no puede completarse se bloquea; uno que otra transacción está escribiendo se salta y se retoma en la siguiente vuelta (la excepción es saldar una vista previa vencida, que sí espera). Cada vuelta mira hasta 20 videos por negocio, por turnos, y uno sin nada pendiente no se vuelve a mirar mientras no cambie.

### 3.6 Aviso por correo a la mañana

Cada mañana, a cada negocio con finales en `final_ready`, **un correo con plantilla y enlaces a los videos listos** para confirmarlos. **Sin WhatsApp.** Decisiones del fundador (2026-10-24):

- **Remitente:** «Qualify».
- **Hora:** las **7:00 a. m. en la zona horaria del negocio** (después de cerrar el carril nocturno, que termina a las 06:00).
- **Destinatarios:** **todos los miembros del negocio que pueden aprobar**, con **baja por miembro** (un miembro que se da de baja deja de recibirlo; los demás siguen). La baja se guarda por usuario y negocio, con RLS.

Lo manda un paso del `creative-worker`, una vez por miembro, negocio y día (clave de idempotencia `(tenant_id, user_id, fecha)`), con el texto según `qualify-copy-es`.

**Dependencia: el módulo de correo** (`qualify_api.mail`, Resend). Hoy solo manda invitaciones; necesita una plantilla nueva y enlaces que abran la pieza tras iniciar sesión (nunca un enlace que confirme sin sesión). Costo: el plan gratis de Resend es de 100 correos al día y 3 000 al mes; un correo diario por miembro que aprueba lo agota antes de los **~100 negocios** (≈ 22 días con finales × 100 negocios × miembros que aprueban; con 1,5 miembros de media, ~3 300 al mes, más invitaciones y recuperaciones). Desde ahí, el plan de pago de Resend (USD 20 al mes por 50 000, precio a verificar al contratarlo) ≈ **USD 0,20 por negocio al mes a 100 negocios**.

## 4. Opciones consideradas

| Opción | Qué es | Costo | A favor | En contra | Veredicto |
|---|---|---|---|---|---|
| **A. Servicio nuevo `creative-worker`** + cola en Postgres | Un contenedor más de la imagen `app`, worker CLI en bucle | USD 0 de proveedor; ~150–250 MB de RAM en el VPS (hipótesis: un proceso de Python como `whatsapp-worker`, a medir); 0 minutos de Actions nuevos (misma imagen, ningún workflow nuevo) | Sobrevive a despliegues; un fallo de generación no toca la publicación; patrón ya probado en el repo (outbox + worker idempotente + puerta propia); despliegue y reinicio independientes | Un servicio más que vigilar (latido y avisos a Lark, m-24852167) | **Elegida** |
| B. Bucle dentro de `calendar-worker` | Otra tarea en el worker que publica | USD 0 y ningún contenedor nuevo | Lo más barato de operar | Mezcla esperas de hasta 40 min (OmniHuman) con el proceso que **publica de verdad**; un cuelgue o una fuga de memoria en la generación detiene las publicaciones; ese worker ya corre la purga de piezas (ADR 39); su vuelta es de 60 s | Descartada: el radio de daño cae sobre lo más delicado |
| C. Hilos + semáforo en el proceso de la app | Un `threading.Semaphore(10)` alrededor de `InlineDispatcher` | USD 0, esfuerzo XS | Arregla el tope dentro de un proceso | No coordina entre procesos (API, Reflex, evaluaciones); muere en cada despliegue con lo que tenía en curso; no guarda la fila ni el reparto justo; no permite carril nocturno ni medir la espera | Descartada: no arregla la durabilidad, que es la mitad del problema |
| D. Celery con Redis de cola | Lo que `dispatch.py` llamaba `CeleryDispatcher` | Un runtime nuevo y Redis como cola (Redis hoy es caché y latido) | Ecosistema conocido, reintentos de serie | ADR 31 y la regla de la casa: sin Celery ni cola nueva sin tabla de opciones; los límites de Celery son por worker, no globales, así que el semáforo de 10 y el reparto justo se escriben igual; dos fuentes de verdad (cola en Redis, estado en Postgres) | Descartada |

## 5. Encaje con ADR 31

- **Ningún almacén nuevo.** La cola y el semáforo son dos tablas del Postgres que ya corre, creadas por Alembic (`qualify-migration`, m-24852160). Redis solo para los agregados de visibilidad y el latido, como ya hace `calendar-worker`; si Redis cae, la cola sigue funcionando y solo se pierde el aviso de espera.
- **Volumen** (de la simulación, 38,4 tareas por negocio al mes con el cupo entero): con uso típico, ~19 filas por negocio al mes → **~23 000 filas al año a 100 negocios** y **~230 000 a 1 000**. Las vueltas del worker son una consulta indexada cada 2 s. Ninguna se acerca a los umbrales de ADR 31.
- **Borrado:** las filas terminadas se pueden purgar a los 90 días (como las piezas, ADR 39); la procedencia del video queda en `image_assets`.

## 6. Consecuencias

- **Positivas.** Ningún video pagado se pierde por esperar (la tarea se consulta por su id hasta 48 h). La fila es nuestra: reparto justo, espera visible y carril nocturno. Los finales salen del pico del día: son el **83 % del costo** y nadie los espera en pantalla. El final que se publica siempre lo vio el dueño.
- **Negativas.** Un servicio más en producción. Un correo diario por negocio con finales listos: el plan gratis de Resend no alcanza desde ~100 negocios (§3.6). Una pieza programada pasa a depender de que el dueño confirme a tiempo: si no confirma, no se publica, y eso se verá como «no salió» si los avisos de ux-designer no llegan bien. Un estado más en el bloque del borrador y un motivo más en el guardián de publicación.
- **No crea capacidad.** A 1 000 negocios el viernes sigue habiendo 38–57 min (`just sim-concurrencia`) de espera; solo deja de fallar y de cobrarse, y se ve. La capacidad viene del ticket a BytePlus (hacia los 100 negocios) y, como último recurso, de varias cuentas (m-24852174, solo con el visto bueno escrito de BytePlus).
- **Desarrollo y evaluaciones comparten las 10** con producción. Las evaluaciones con video corren fuera del horario de los comercios; el worker deja un margen configurable (por defecto 0) para restar cupos cuando haya una evaluación grande.
- **Cambia el contrato de seguridad:** un rol nuevo con lectura entre negocios, acotada. Ver `docs/seguridad-creative-worker.md`.

## 7. Qué lo reabriría

- La consulta de reclamo pasa de **1 s en p95** o la tabla genera bloqueos visibles en Postgres (más de ~50 reclamos por segundo): mirar `LISTEN/NOTIFY` primero y, solo si no alcanza, una cola dedicada con su tabla de opciones.
- Hace falta más de una máquina para los workers (el semáforo en Postgres funciona igual, pero el costo de red y la latencia del reclamo cambian).
- BytePlus ofrece un modo diferido con descuento para Seedance 2.5: el carril nocturno pasaría a ese modo y «agendar» sí tendría ahorro que trasladar.
- BytePlus sube el cupo a un número que hace innecesario el reparto justo para nuestra escala (p. ej. 100 a la vez).
- La confirmación del final resulta un freno medido (publicaciones que vencen sin confirmar por encima del ~5 % durante un mes): replantear el estado `final_ready` con el fundador.
