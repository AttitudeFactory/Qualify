# Épica — Avisos escalonados cuando un cliente escribe

**Meegle:** épica m-25192035 · **Decisión del fundador:** 2026-11-30 · **Estado:** nivel 1
en construcción (solo el sonido), niveles 2 y 3 sin construir.

## Por qué

Un cliente que escribe por WhatsApp o Instagram y no recibe respuesta en pocos minutos
se va a otro negocio. Hoy el dueño solo se entera si mira «Por responder» o el «(N)» de la
pestaña. La decisión es avisar en tres niveles, cada uno más insistente que el anterior,
y parar en cuanto alguien del equipo responde.

## Los tres niveles

| Nivel | Cuándo | Por dónde | Ticket | Estado |
|---|---|---|---|---|
| 1 | Al llegar el mensaje | Dentro de Qualify, en el navegador: un sonido corto | m-25192045 | En construcción (solo el sonido) |
| 2 | Pasa 1 minuto sin respuesta del equipo | Correo | m-25192046 | Sin construir |
| 3 | Pasan 5 minutos sin respuesta del equipo | WhatsApp a la persona encargada, con su número guardado en «Tu marca» | m-25192048 | Sin construir |

**Una respuesta del equipo detiene la escalada.** Si alguien responde el chat (desde
Qualify o desde la aplicación del canal), los niveles que faltan no se envían. Las
respuestas automáticas del menú no cuentan como respuesta del equipo: siguen la misma
regla de «Por responder» (`qualify_api.inbox.awaiting`), que solo cuenta un chat como
atendido cuando respondió una persona.

## Nivel 1 — sonido en el navegador (m-25192045)

Qué hace:

- Con Qualify abierto y la sesión iniciada, cuando un cliente escribe en un chat de
  WhatsApp o de Instagram Direct suena un aviso corto, una sola vez, en cualquier pantalla.
  Si llegan varios mensajes juntos suena una vez.
- No suena por los mensajes que envía el dueño, el equipo o el menú automático, ni por
  los mensajes que ya existían al abrir la página, ni al recargar, ni al cambiar de negocio.
  Solo cuenta el negocio activo de esa pestaña.
- Con la pestaña en segundo plano suena si el navegador lo permite. Con la pantalla
  bloqueada o el navegador cerrado no suena: eso es lo que cubren los niveles 2 y 3.
- El dueño puede silenciarlo y volver a activarlo en «Ajustes de chats» › «Sonido de
  mensajes nuevos», donde también puede probarlo. La preferencia queda en ese navegador.
- Los navegadores no dejan sonar nada hasta que la persona toca la página (en iPhone es
  más estricto). Mientras tanto aparece «Para oír cuando un cliente te escribe, activa el
  sonido.» con «Activar sonido» y «Ahora no» (solo oculta el aviso en esa pestaña; para
  silenciar está «Ajustes de chats»). En la computadora va abajo a la derecha; en el
  celular arriba, para no tapar el cuadro de respuesta del chat. Cualquier toque en la
  página activa el sonido.
- Puede tardar hasta medio minuto en sonar (el latido es de 30 s).

Cómo funciona y cuánto carga el servidor:

- No agrega un ciclo nuevo: usa el latido que ya cuenta lo pendiente del menú
  (`PendingState`, cada 30 s en cada pantalla, como máximo una lectura cada 20 s por
  pestaña). En ese mismo latido se agrega **una consulta**
  (`qualify_api.attention.latest_inbound`) que busca el último mensaje de cliente que
  Qualify **guardó** en un chat de WhatsApp o Instagram: se ordena por cuándo se guardó
  (`messages.ingested_at`, y el id para desempatar), no por cuándo se envió. Así suena
  también un mensaje que llega tarde (la revisión de respaldo de Instagram cada 5 minutos,
  una cola atrasada, un reintento de Meta después de un despliegue). Solo cuentan los
  guardados en los últimos 3 minutos y enviados en la última hora: una carga de historial
  o una cuenta recién conectada no suena. RLS por negocio (`tenant_session`).
- Plan medido el 2026-12-01 en la base de pruebas local, como `qualify_app`, con un
  negocio de 3.000 chats y 180.000 mensajes (datos de prueba, borrados después): usa
  `ix_thread_inbox_order (tenant_id, last_message_at)` para los chats con actividad en la
  última hora y `ix_message_thread (thread_id, posted_at)` para sus mensajes; 0,04 ms de
  ejecución, 13 bloques de memoria. No necesita índice nuevo.
- Carga añadida en producción: una consulta indexada de menos de un milisegundo por cada
  pestaña abierta con sesión cada 30 s (con 20 pestañas abiertas, unas 40 por minuto).
  Sin tablas, índices, rutas, servicios ni dependencias nuevas. El aviso al navegador es
  un mensaje pequeño por el canal que ya está abierto, solo cuando llega un mensaje.
- El sonido se genera en el navegador (WebAudio, dos notas cortas): no hay archivo de audio.
- Un mensaje guardado hace más de 3 minutos ya no suena, para que una pestaña que vuelve
  tras una desconexión larga no repita mensajes viejos. Dos pestañas del mismo navegador suenan
  una sola vez por mensaje.

Lo que falta verificar: el comportamiento en un iPhone real (Safari) y en Android con la
pantalla apagada.

## Nivel 2 — correo después de 1 minuto (m-25192046, sin construir)

Si pasa 1 minuto desde el mensaje del cliente y nadie del equipo respondió, se envía un
correo a la persona encargada. Necesita un proceso en segundo plano (no depende de que
Qualify esté abierto) y no enviar dos veces el mismo aviso.

## Nivel 3 — WhatsApp después de 5 minutos (m-25192048, sin construir)

Si pasan 5 minutos sin respuesta del equipo, se envía un WhatsApp a la persona encargada,
al número que el negocio configure en «Tu marca».

Puntos abiertos:

- **Plantilla aprobada por Meta.** Fuera de la ventana de 24 horas, WhatsApp solo deja
  enviar plantillas aprobadas; hay que redactarla y pedir su aprobación.
- **Costo por mensaje.** Cada aviso es una conversación de WhatsApp con costo; falta
  decidir quién lo paga y si hay un tope por mes.
- **Qué número envía.** El número del propio negocio, un número de Qualify u otro; cada
  opción cambia permisos, costo y cómo lo ve la persona encargada.

## Fuera de alcance por ahora

Notificaciones del sistema del celular (push), avisos por comentarios públicos y avisos a
más de una persona por negocio.
