# Estado: sistema visual de la marca hasta encenderlo (desde 2026-12-22)

Autorizado por el fundador (vía /loop, 2026-12-22): ramas, PRs, tickets, **fusionar sin preguntar uno
por uno** (cada fusión despliega), mediciones pagadas, cargar el estilo de Bianki en producción y
encender `QUALIFY_BRAND_STYLE` (la única variable del servidor que se puede tocar).
**Prohibido:** rollback u otro cambio en el servidor, escribir o borrar en R2 desde el Mac fuera de la
carga de Bianki, publicar o aprobar piezas, `--admin`.

Fusionar: `just merge`, CI verde, revisión de código y de UX corregidas, probado en local si lo ve el
cliente, ticket al día antes y en Done después, disco revisado, despliegue terminado bien antes de la
siguiente. Si uno falla: parar y avisar.

Cargar Bianki solo si el lado a lado no muestra diferencias visibles aparte del precio.
Encender solo con m-25192166, m-25042557, m-25195547 y m-25042560 en producción y el recorrido
completo probado en local a ancho de teléfono.

## Gasto en modelos (tope US$15 en total, con la primera ronda del encendido)
| Fecha | Qué | US$ | Acumulado |
|---|---|---|---|
| 2026-12-22 | RECORTE-004: 18 llamadas a Seedream 5.0 pro (m-25192168) | 0,81 | 0,81 |
| 2026-12-22 | SISVIS-003: 3 rondas de Claude Opus 5.5 y lecturas de ScrapeCreators (m-25195545) | 0,74 | 1,55 |
| 2026-12-22 | RECORTE-005: 12 fotos, Seedream 0,675 y contornos de Claude 0,119 (m-25042551) | 0,79 | 2,34 |

Presupuesto previsto: RECORTE-004 US$1 (gastó 0,81) · SISVIS-003 US$1,50 (gastó 0,74) · RECORTE-005 US$1,20 (gastó 0,79) · m-25042550 US$1 · m-25042555 US$2 ·
primera ronda del encendido ~US$2 (producción, 2026-12-22: 13 negocios, 5 con logo; 20 fotos de
producto, que no se recortan solas). Total previsto ~US$7,75.

## Historias
| Paso | Ticket | Quién (modelo) | Estado |
|---|---|---|---|
| 1 | Probar en local #979 #981 #983 #976 | general-purpose (sonnet) | hecho: las cuatro funcionan; un defecto con ticket (el motivo de un «Aprobar» fallido no se ve en el teléfono), espera cupo de constructor |
| 2 | m-25042546 comando que carga un estilo existente | programador (sonnet) | en producción (#1000), ticket en Done |
| 2 | m-25042547 (c) comparación de Bianki y memoria | creative-engineer (opus) | en producción (#1007), ticket en Done |
| 2 | m-25042545 volver a un estilo anterior | ux-designer (opus) y programador (sonnet) | en producción apagado (#1010, `9d52da62`), ticket en Done. No encender antes de m-25192166 |
| 2 | Cargar Bianki | hilo principal | hecho 2026-12-22 01:45: simulación limpia, versión `0bac2511` portada y activa, sin imágenes nuevas; interruptor apagado |
| 3 | m-25042551 (a) recorte, tabla, precio e interruptor | creative-engineer (opus); correcciones: programador (sonnet) | en producción apagado (#1012, `70b9099b`, migración 0205) |
| 3 | m-25042551 (b) pantalla de aprobación | programador (sonnet) | `dffa01ee`: ajustes aplicados y probada a 375 y 1280 px, también apagada. Falta aplicar la tabla de textos «foto sin fondo» (`eval-out/specs/m-25042551-b-textos.md`), más «Quitar foto» y «Ver cómo va»; última pasada del revisor (opus) en curso; luego PR |
| 3 | RECORTE-005 | data-scientist-fde (opus) | hecho: la regla no se confirma (6 de 12 bien; ningún producto cambiado; el contorno de respaldo falló en las 12). Rama con main unido `e5340a68`; 7 de sus pruebas fallan con el código final del recorte (no llega a llamar a Seedream; revisar si es el interruptor apagado). En cola: arreglar las pruebas y abrir el PR. No frena el encendido |
| 3 | m-25192168 RECORTE-004 | data-scientist-fde (opus) | en main y desplegado (#1008), ticket en Done |
| 3 | m-25042550 Claude elige la receta | creative-engineer (opus) | `77f83cd6`: tercera revisión (opus) no deja medir todavía (`eval-out/specs/m-25042550-revision-3.md`): el tope vive en cada carpeta, la prueba final se puede repetir, una cita real que no apoya la afirmación pasa, los textos de Claude se usan como prueba de sí mismos, «24 horas» de otra cosa abre el local todo el día. Primera en la cola. Decidido: libro de gasto único fuera de las carpetas (`~/.qualify-evals/`), si falta no se gasta |
| 3 | m-25195545 SISVIS-003 | data-scientist-fde (opus) | en main y desplegado (#1003), ticket en Done |
| 3 | m-25042555 generador de propuestas | creative-engineer (opus) | `8af004b7` segunda revisión (opus): 16 caídas provocadas, nunca doble pago. Por corregir (`eval-out/specs/m-25042555-revision-2.md`): una ronda automática por negocio de la misma cuenta puede dejar esperando un pedido del dueño (`lanes.py:150`), la medición reutiliza una revisión vieja si se repite la carpeta, `options()` se rompe con un error de registro, doble anotación tras una caída; y quitar `_Heard` de `_DIRECT_ALLOWED` (decidido: la lista no crece). Espera la función nueva de m-25042550. Medición ~US$1,44 (tope US$2). Orden de fusión: 25042550 → 25382003 → este |
| 4 | m-25017300 datos del negocio | backend-engineer (opus) → programador (sonnet) | parte 1a `06a9abe2` aprobada y con sus ajustes; falta una línea en la migración 0207 (sobre 0205): `lock_timeout` como en 0205, porque sus llaves bloquean un momento `tenants`, `brands` y `users`; luego PR (puede ir antes que 0206). **Antes de conectar el generador:** `text_rules.py:841` lee días y no horas |
| 4 | m-25192166 la pieza usa el estilo activo | creative-engineer (opus) | diseño listo (`eval-out/specs/m-25192166-diseno.md`): tres PR; espera en main m-25042551 (a), m-25042550 y m-25382003. Riesgo a cubrir en el PR 1: el control «apruebas lo que viste» solo reconoce `layer_still` |
| 5 | m-25042557 elegir el estilo | ux-designer y reflex-ui-engineer (opus) | especificación lista (`eval-out/specs/m-25042557-ux.md`), dos PR; B1–B4 pedidos al generador; antes de encender: los dos PR, m-25042552, m-25192166 y B1–B4 |
| 5 | m-25042552, m-25195547 y m-25042560: qué ve el dueño al encender | ux-designer (opus) y programador (sonnet) | especificación lista (`eval-out/specs/m-25195547-ux.md`), un PR cada una, después de m-25042557 y m-25192166; incluye el recorrido de prueba (§6) y qué mirar en producción (§7) |
| 1 | m-25381945 el motivo de un «Aprobar» fallido no se ve en el teléfono | programador (sonnet) | en producción (#1011, `e739a0a3`), ticket en Done; lo ven los clientes |
| 3 | m-25382003 diseños sin cruces (títulos sobre logo o foto) | creative-engineer (opus) | `a85e8541` NO aprobado (opus): 3 correcciones (títulos de contorno ilegibles, logos altos sin límite, precios largos siempre rechazados) y 2 menores en `eval-out/specs/m-25382003-revision.md`; se aplican con las 5 de UX (`m-25382003-ux.md`). Primero en la cola. Piezas portadas y biblioteca v1 idénticas byte a byte. Después: m-25382366 (logo con fondo blanco) y m-25382368 (más historias) |
| 6 | Encender | hilo principal | pendiente; suma m-25382003 a las condiciones |

**Pronóstico revisado (2026-12-22):** encender no dispara rondas pagadas solo; cada ronda la inicia el toque de un dueño. La ronda real de prueba sigue contada.

## Cola de correcciones (cuando se libere un cupo)
En curso: m-25042550 (tercera revisión), m-25382003, m-25017300 (`lock_timeout`). Siguen: 1. textos de m-25042551 (b), tabla lista · 1a. m-25042555 (segunda revisión), después de m-25042550 · 1b. pruebas de RECORTE-005 y el paso de inicio de sesión de `tests/e2e/conftest.py` (desactualizado; hace falta para el recorrido final) · 2. m-25382506 (formatos que faltan)

## Preguntas para el fundador
- m-25042545: al volver a otro estilo, ¿lo ya aprobado y programado conserva el estilo con que se hizo? (ADR 52, pregunta 6). Recomendación: sí; se construye así y el aviso lo dice.
- m-25042551: ¿recortar todas las fotos nuevas de producto o solo la principal? Se construye con todas (ADR 52). UX recomienda solo la principal, con un botón para las demás.
- m-25042551: ¿recortar las fotos que ya están en Galería al encender? Se construye que no, solo a pedido. UX recomienda sí, solo las principales (~US$0,90 por 20 fotos, hasta US$1,80 con segundo intento).
- m-25042551: inmobiliarias y viajes no se recortan solos (una casa o una playa no es un producto). Se construye así.
- m-25042551: sin botón «Usar todos»: cada recorte se aprueba junto a su original, como firmaste.
- m-25017300: ¿guardar la dirección en Qualify también cambia la del perfil de WhatsApp? Se construye que no: se muestra la diferencia (el perfil es público en Meta).
- m-25017300: una sola dirección por negocio, por ahora.
- Resuelto 2026-12-22: Docker se llenó y se colgó; con tu permiso se reinició y se borró la caché de compilación (22,7 GB según Docker). Quedaron 8,8 GB libres dentro de Docker.
- m-25042546: las imágenes del estilo (patrones de fondo) quedan en la Galería del negocio y los selectores las ofrecen como fotos. Se construye así, con el título «Imagen del estilo de tu marca». ¿Las ocultamos de los selectores de fotos? Recomendación: sí, en una historia aparte.
- **Decidido 2026-12-22** (m-25195545, m-25042555, m-25042557): sin una foto limpia de un producto, se le pide al dueño antes de proponer estilos; Cambia F3; enmienda en `docs/m-25195545-sisvis-003` (`ece8b619`). Lo demás es propuesta nuestra: ≥1000 px, solo fotos propias, las del catálogo cuentan, no bloquea crear. Abierto: cómo detecta el código que una foto es «limpia» (texto encima, caras).
- m-25042557 (por defecto se construye lo recomendado): (a) ¿encender con tres rondas y conectar después el cobro de la cuarta (F6)? Recomendado sí. (b) Sin rondas y sin favorita, ¿puede volver a ver las que no marcó? Recomendado sí; mientras tanto no se muestran (F5). (c) ¿Avisar también por correo? Recomendado no al inicio. (d) ¿Encender sin fotos de redes? Recomendado sí: catálogo o pedirla.
- m-25195547: ¿los carruseles se bloquean desde el primer día? F4 los nombra, pero todavía no usan el estilo. Recomendado: esperar a que lo usen. Mientras tanto: bloqueados, como se firmó.
- m-25195547: «Publicación del mes» se crea sin el dueño presente; ¿espera a que elija? Recomendado sí (riesgo: perder la de ese mes). Mientras tanto: espera, sin cobrar.
- m-25382874 (P1, ideal antes de encender): dar ~150 s al `creative-worker` para terminar una llamada pagada antes de cada despliegue (hoy 10 s; la llamada tarda ~100 s). Cambia cómo se detiene un servicio en producción, así que no se construye ni se fusiona sin tu sí. Recomendado sí; `reels-worker` y `media-worker` ya tienen 2 y 4 min.
- m-25192166: (a) ¿encender solo con producto 4:5 e historia sin precio? Recomendado: agregar antes cuadrada, idea sin producto e historia con precio (ticket nuevo, P1); se construye así. (b) Con recorte aprobado, ¿seguimos pagando y cobrando la escena? Recomendado: dejar de generarla y no cobrarla, en ticket aparte; mientras tanto, igual que hoy. (c) Al apagar, «Pedir otra versión» pasa al diseño general con aviso: así se construye. (d) ¿Avisar a Bianki antes de encender? Recomendado sí: sus imágenes nuevas cambian desde el primer minuto.
- m-25195545: ¿cuáles de las 12 propuestas publicarías? Hojas en `eval-out/sisvis-003/` (local).
- **Decidido 2026-12-22:** se carga el estilo de Bianki con el texto pequeño un poco más delgado («Sí, cárgalo así»).
- Bianki: las piezas publicadas dicen 4 a 11 p. m.; las notas del spike dicen que su sitio pone hasta las 12 a. m. ¿Cuál es el horario correcto?
- Recorte: la regla falló dos mediciones seguidas con fotos nuevas (RECORTE-004 y 005). ¿Se enciende el sistema sin recorte automático? Recomendación: sí. Las piezas usan la foto completa dentro de su marco, el recorte solo se hace si el dueño lo pide y siempre lo aprueba, y se quita el contorno de respaldo, que el fundador había firmado (falló en las 12 fotos): quitarlo también es decisión suya. Por defecto, mientras no responda: se construye así.
