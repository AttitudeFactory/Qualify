# Épica — Sistema visual de la marca: identidad, consistencia y creatividad propia en cada imagen

`[ABIERTA · creada 2026-11-17 · historias recortadas el 2026-11-30]` · Feature Meegle **m-25042540** —
https://project.larksuite.com/5h2wsx/story/detail/25042540 · sigue a la épica de imagen y carrusel
**m-25017272** (`docs/epica-refactor-imagen-carrusel.md`) y reutiliza su pipeline.

## Decisiones del fundador (2026-11-17)

Tomadas por Herwin Rey (fundador) el 2026-11-17, al ver las dos primeras piezas reales con la capa
encendida. Rigen sobre todo lo demás de este documento.

| # | Tema | Decisión |
|---|---|---|
| S1 | Dirección | Cada negocio tiene un **«sistema visual de la marca»**: identidad a través de las imágenes, consistencia entre piezas y una creatividad propia de esa marca (no siete diseños iguales para todos). |
| S2 | Cuándo se propone | Cuando «Tu marca» está completa con unos datos mínimos, la IA genera **automáticamente** propuestas de sistema visual — **él dijo cuatro** — y las muestra **sobre el contenido del propio dueño** (su producto estrella con su precio, su horario, una historia) bajo la pregunta **«¿Cómo se vería tu marca?»**; el dueño elige una. **No en el Alta** (faltan datos). |
| S3 | Kit de inicio = «Plantillas» | El kit de inicio (ubicación, horarios, formas de pago, contacto, menú, íconos de destacados, un flyer por producto principal; también el mural del feed y las historias diarias como en la carpeta de Bianki) **es** el módulo «Plantillas» dentro de «Crear publicación»; el dueño vuelve a generar cada una con los datos de ese módulo. |
| S4 | Volver atrás | Volver a una versión anterior del sistema visual es **muy importante: requisito duro**. |
| S5 | Pilotos | El sistema que Bianki ya tiene se **reutiliza tal cual**; Polette es la prueba desde cero. |
| S7 | Gasto del spike | El gasto en modelos del spike m-25042530 quedó autorizado **sin tope**. |

**Reglas vigentes** (no son decisiones de este día; las recordó al decidir): composición solo en
Remotion (sin Pillow como compositor, 2026-11-12); nada de base de datos, runtime ni proveedor
nuevo sin tabla de opciones y su decisión; asistido, nunca autónomo; procedencia; aislamiento por
negocio; y la regla del precio del 2026-11-14 (`docs/catalogo-disenos-imagen-carrusel.md` §4: el
precio va como una línea de texto, nunca pastilla ni botón, en la moneda del negocio) — ver la
pregunta abierta 8.

## Por qué (evidencia)

- **Lo que hay en producción** `[V]`: desde el 2026-11-17 la capa de texto + composición en Remotion
  está encendida para todos los negocios (`QUALIFY_IMAGE_LAYER=on`): Seedream hace la foto base,
  Claude escribe la capa, Remotion compone **uno de 7 diseños genéricos**
  (`docs/catalogo-disenos-imagen-carrusel.md` §2). Dos piezas reales de Bianki (una imagen y un
  carrusel de 3, «Shawarma mixto») salieron de punta a punta sin errores
  (`docs/modelos-generativos/pruebas.md`, CAPA-004).
- **El juicio del fundador** `[F]`: el resultado es **«muy sencillo»**. CAPA-004 muestra por qué:
  la foto es todo el lienzo y el texto va en una franja; la foto se achicó con laterales borrosos
  (`band … photo reduced`, A); el precio no salió porque el pedido normal de «Imagen» nunca llena
  `price_line` (B); la palabra de acento cayó al color del texto por contraste.
- **El listón** `[V]`, hecho fuera de Qualify (`/Users/herwin/Documents/Bianki/Instagram y Google
  2026-11/`: `vista-general-flyers.jpg`, `vista-iconos-en-circulo.jpg`,
  `9-stories-diarias/vista-general.jpg`, `8-feed/feed-mural-completo.jpg`,
  `pipeline-redes-y-seedance.md` §2). Lo que lo hace funcionar:
  1. **Fondo de marca** (rojo con rayos y aros, o crema con aros), no la foto como lienzo entero.
  2. **Producto recortado sobre un disco** de rayos amarillos.
  3. **Componentes de firma**: etiqueta inclinada («¡ELIGE TU FAVORITO!»), titular en dos colores
     (blanco + amarillo), banderín de precio con la referencia en dólares, sello «300 gramos»,
     cinta inferior que corre con datos del negocio. *El banderín y la referencia en otra moneda
     chocan con la regla del precio del 2026-11-14 (línea de texto, nunca pastilla, en la moneda
     del negocio): pregunta abierta 8, no se resuelve aquí.*
  4. **Datos reales del negocio** (dirección «Av. Los Agustinos en Korner», 4:00 PM a 11:00 PM,
     métodos de pago por moneda, WhatsApp, web), nunca inventados.
  5. **Series de la misma receta**: un flyer por producto, el mural 3×3, 7 historias sin precio.

  Ese conjunto se armó con tokens de marca (rojo `#e3000f`, amarillo `#ffd200`, crema `#fff8df`,
  rojo oscuro `#7a0008`; Unbounded 800 + Archivo) y componentes HTML reutilizables — es decir, ya
  es un **sistema** expresado como datos + componentes. Si Qualify puede expresarlo igual en
  Remotion es lo que mide el spike.

## Qué se queda de la Fase 1 de m-25017272 y qué cambia

**Se queda** (no se toca): la cola de generación (ADR 41, `creative-worker`), la composición en
Remotion por diapositiva y su reintento de 10 minutos (A4/B4), Seedream solo como foto base, la
llamada de Claude que ve la foto, la regla del precio (B5: una pieza con precio nunca se publica
sin él), la regeneración única de la base, el registro de costo por pieza (m-25042157),
`piece_layers` y su procedencia, «Usar mi foto» con el candado de la Galería (ADR 49 §2.6).

**Cambia:** el catálogo cerrado de 7 diseños deja de ser el destino y pasa a ser el **respaldo**
para negocios sin sistema **hasta que el fundador responda la pregunta 2** (si se bloquea crear
hasta elegir un estilo o se usa uno provisional). Para un negocio con sistema, la capa elige una **receta de su marca**
(fondo, disposición, componentes de firma, tipografía, colores) y llena sus espacios. El ADR que
cambia el modelo de composición es **ADR 52** (`docs/adr-52-estilo-de-marca-versionado.md`,
`principal-architect`, 2026-11-30, `[PROPUESTO]`, rama `docs/m-25042540-adr-52-estilo-de-marca`);
esta épica no lo decide y su firma es la pregunta D.

### Historias abiertas de m-25017272

| Ticket | Qué pasa | Por qué |
|---|---|---|
| m-25017300 Datos del negocio | **Se queda**, sube de importancia | Lo necesitan las muestras de «¿Cómo se vería tu marca?» y las plantillas de datos. Ya existen métodos de pago (migración 0135) y ubicación (0169); faltan horarios y contacto en un solo lugar (verificar en el código al tomarla). |
| m-25017301 Spike destacados por API | **Se queda** | Decide si íconos y portadas son solo descarga. |
| m-25017303 Portada de destacado | **Absorbida** por m-25042562 | Pasa a ser una receta del sistema. |
| m-25017304 Íconos para destacados | **Absorbida** por m-25042562 | Ídem (`vista-iconos-en-circulo.jpg` es el listón). |
| m-25017307 Flyer informativo | **Absorbida** por m-25042561 | Ubicación, horarios, pagos, contacto y menú son plantillas de datos del sistema. |
| m-25017308 Tipo «Otros» | **Se queda, aparcada** (P3) | Cuando salga, usa recetas del sistema en vez de los 7 diseños. |
| m-25017309 Pantalla en cuatro pasos | **Se queda, se re-alcanza** | El paso «tipo» muestra las recetas y las plantillas; espera a la Fase 2 de esta épica para no rediseñar dos veces. |
| m-25017310 «Repetir este diseño» | **Reemplazada** por esta épica | El sistema visual *es* el estilo del negocio; los ajustes de un toque (m-25042566) cubren «me gustó así». |
| Arreglo de «foto reducida» (CAPA-004 A) | **Sigue abierto como historia propia: m-25042572** | El defecto está en producción para todo negocio sin estilo y el respaldo de 7 diseños sigue, así que se arregla pase lo que pase con el spike. Espera la elección del fundador entre «recortar para llenar» (opción 1, recomendada en CAPA-004) y «franja más baja» (opción 2); no la ha respondido. Para negocios con estilo, lo cubren las recetas. |
| m-25017286/287/288/292/293/294/295/297/298/299/311/313 | **Se quedan** | Son pipeline y carrusel; funcionan igual con recetas. |
| m-25019811…m-25019827 | **Se quedan** | Deudas del pipeline, ajenas a esta decisión. |

Los tickets absorbidos o reemplazados **no se cerraron**: los cierra el fundador o el hilo
principal (no son de esta épica).

## Reglas que aplican a todas las historias

- Aislamiento por negocio: toda tabla nueva con `tenant_id` + RLS en la misma migración
  (`qualify-migration`).
- Procedencia: cada versión del sistema guarda su origen (portado a mano, propuesta de IA con
  modelo + versión del prompt, ajuste de un toque) y cada pieza guarda la versión del sistema con
  la que se compuso.
- Idempotencia: un reintento no vuelve a pedir propuestas ni cobra dos veces.
- Asistido, nunca autónomo: la IA propone, el dueño elige; nada se publica sin aprobación.
- Solo Remotion compone; sin proveedor nuevo sin tabla de opciones. Recorte del producto: decidido
  por el fundador el 2026-11-30 y el 2026-12-01 (ver «Recorte de historias»).
- Textos para el cliente en español (`qualify-copy-es`); revisión local de `ux-designer` antes de
  cada PR que toque pantallas. Nombre para el cliente: **«estilo de tu marca»** — **nombre
  pendiente de UX** («sistema visual» es nuestro nombre interno). Todo texto de este documento que
  dice «estilo» ante el cliente lleva esa marca y cambia si UX elige otro nombre.
- Cambios de prompt o modelo medidos y documentados en `docs/modelos-generativos/`
  (`qualify-measure`).
- Meegle: Herwin como Reporter y Assignee; se reasigna al tomarla.

## Recorte de historias (2026-11-30)

Rehecho por product-owner con lo aprendido después del plan del 2026-11-17: el resultado del spike
(SISVIS-001/002, RECORTE-001/002/003, rama `spike/m-25042530-sistema-visual-marca`), el ADR 52
propuesto (`docs/adr-52-estilo-de-marca-versionado.md`, `[PROPUESTO]`, rama
`docs/m-25042540-adr-52-estilo-de-marca`), la decisión del recorte
(`docs/decision-recorte-de-producto.md`, `[FIRMADO]`, misma rama) y las decisiones del fundador del
2026-11-26, 2026-11-30 y 2026-12-01 (abajo).

**Por qué este corte (lo pidió principal-architect).** El plan del 2026-11-17 juntaba en una
historia cosas que se construyen, se prueban y se pueden romper por separado. El esquema v1 y su
validador (m-25042544) son código puro, sin migración, y los necesitan a la vez las tablas, el render
y la IA; separarlos de las tablas (m-25192165) deja empezar el render sin esperar el esquema de la
base. El puntero activo y su bitácora son una regla de datos (una sola activa, volver = activación
nueva, idempotente, concurrente), así que viven con las tablas, y m-25042545 queda como lo que ve el
dueño. Componentes de firma y recetas por tipo (m-25042547 + m-25042548) son, en la práctica, una
sola entrega: llevar la plantilla `brand_still` de la rama del spike al servicio de render con su
contrato, su 422, su `engine_revision`, sus fuentes y la regresión de Bianki; partirla obligaba a
publicar un render a medias. Que la capa elija `brand_still` y que la pieza recuerde su versión es
un cambio distinto, en otro paquete y con migración propia, y es el único punto donde producción
cambia de camino; por eso es una historia sola (m-25192166), detrás de un interruptor, y con
m-25042550 (Claude llena la receta) **antes** de encenderlo. El recorte del producto dejó de esperar
una decisión y pasa a ser construible con los requisitos firmados; su confirmación de sombras es
una medición chica y aparte.

### Decisiones del fundador desde el plan (Herwin Rey)

| Fecha | Decisión |
|---|---|
| 2026-11-26 | Al menos una propuesta de la IA para Polette se puede publicar tal cual → **la condición para seguir con la Fase 3 se cumple.** Comentario de la clienta, reenviado por él: elegiría la primera opción (la morada) pero quiere que se regeneren más opciones antes de confirmar. |
| 2026-11-30 | El recorte del producto se hace con **Seedream 5.0 pro por el camino de las figuritas** (clave de color plana + `cut_out`), con el **contorno de Claude** como respaldo. **Rechazó** montar un modelo propio en el servidor y agrandar el servidor: «¿por qué vamos a implementar un modelo en nuestro server si tenemos un montón de modelos y herramientas?». |
| 2026-12-01 | El dueño **aprueba cada recorte al lado de su foto original** antes de que se use. |

### Evidencia nueva (es evidencia, no decisión)

- `[V]` SISVIS-002: un negocio con **solo el nombre** no recibe nada publicable; uno con **logo +
  colores + un producto con precio y fotos de teléfono** recibe propuestas publicables pero simples.
  La pregunta 1 (datos mínimos) ya tiene evidencia — **logo + 1 producto con foto y precio** — pero
  sigue siendo del fundador.
- `[V]` Spike §7.4: con el producto recortado, esas mismas propuestas se acercan al listón de Bianki.
- `[V]` SISVIS-002: las propuestas restringidas (esquema v1) cuestan **US$0,13–0,56 por ronda de
  tres** y tardan **1–2 minutos**; **Opus 5.5 ≈ Fable 5.2** en calidad con **~3,5× menos** costo.
- `[V]` RECORTE-003: Seedream cambió el producto en **1 de 30** fotos reales (un solo juez). Regla de
  clave: **verde por defecto, magenta si el producto es verde saturado, nunca azul**. El recorte de
  sombras salió de mirar las mismas fotos: **falta confirmarlo con ~10 fotos nuevas (~US$0,45)**.

## Fases

P = prioridad, T = tamaño. «Bloqueado por» está cargado en Meegle. **[F]** = necesita una decisión
del fundador antes de construir o encender. **Todo lo que sale de ADR 52 espera su firma
(pregunta D)**; se indica una vez aquí y no en cada fila.

### Fase 0 — Spike (medido)

| Ticket | Historia | Dueño | P/T | Estado |
|---|---|---|---|---|
| m-25042530 | Spike: Bianki portado tal cual + Polette desde cero con propuestas de la IA | creative | P1/M | Medido (SISVIS-001/002, RECORTE-001/002/003); la rama no está en `main` |

### Fase 1 — El estilo como dato de la marca

| Ticket | Historia | Dueño | P/T | Bloqueado por |
|---|---|---|---|---|
| m-25042544 | Esquema v1, biblioteca de recetas, lista de fuentes, validador y control de render | creative | P1/M | firma de ADR 52 |
| m-25192165 | **Nueva.** Tablas: versiones inmutables, rondas, favoritas, puntero activo y bitácora (RLS) | backend | P1/M | 25042544 |
| m-25042545 | Volver a un estilo anterior con un toque (la pantalla) | reflex-ui (+backend) | P1/M | 25192165 |
| m-25042546 | Bianki usa el estilo que ya tiene (comando de carga, versión `ported`) **[F]** solo sus piezas con precio (pregunta 8) | creative | P1/S | 25192165, 25042547 |

### Fase 2 — `brand_still` en producción, la capa lo elige, y el producto recortado

| Ticket | Historia | Dueño | P/T | Bloqueado por |
|---|---|---|---|---|
| m-25042547 | **Llevar `brand_still` a producción** (contrato, `asset://`, 422, `engine_revision`, fuentes, regresión de Bianki, memoria). Absorbe m-25042548 | creative | P1/L | 25042544 |
| m-25042550 | Claude elige la receta y escribe dentro de sus huecos (medida). **Antes** de encender m-25192166 | creative (medición datasci) | P1/M | 25042544, 25042547 |
| m-25192166 | **Nueva.** La capa elige `brand_still` cuando hay estilo activo + la pieza recuerda su versión de estilo **[F]** encender primero Bianki y Polette (pregunta C) | creative (+backend) | P1/M | 25192165, 25042547, 25042550 |
| m-25042551 | El producto sale recortado sobre el disco (Seedream + clave, reintento, contorno de Claude, aprobación del dueño) | creative (+backend, +reflex-ui) | P1/L | 25042547 (para verse en la receta); cerrar: 25192168 |
| m-25192168 | **Nueva.** Medición: confirmar con 10 fotos nuevas la regla de clave y el recorte de sombras | datasci | P1/S | — |
| m-25042541 | El precio del catálogo aparece en la imagen del pedido normal (`layer_still`) | creative (+ui texto) | P1/S | — |
| m-25042572 | La foto no se achica en el diseño de franja (respaldo de 7 diseños) **[F]** (pregunta 10) | creative | P2/S | — |

### Fase 3 — Propuestas de la IA y «¿Cómo se vería tu marca?» (la condición del spike se cumplió el 2026-11-26)

| Ticket | Historia | Dueño | P/T | Bloqueado por |
|---|---|---|---|---|
| m-25042552 | Datos mínimos de «Tu marca» y disparo automático **[F]** (preguntas 1 y 5) | backend + reflex-ui | P1/S | 25192165, 25017300 |
| m-25042555 | La IA propone estilos distintos (Opus 5.5, esquema v1, ronda idempotente, favoritas sobreviven a una tanda nueva) **[F]** (preguntas 3, 9 y B) | creative (medición datasci) | P1/L | 25192165, 25042544, 25042547 |
| m-25042557 | «¿Cómo se vería tu marca?»: veo las propuestas sobre mi contenido y elijo una; la favorita sigue a la vista **[F]** (pregunta A) | reflex-ui | P1/L | 25042552, 25042555 |
| m-25042560 | Cómo llegan a su estilo los negocios que ya usan Qualify **[F]** (pregunta 7) | reflex-ui + backend | P2/M | 25042557 |
| m-25042558 | Qué pasa con publicaciones aprobadas o programadas al cambiar o volver de estilo **[F]** (pregunta 6) | creative | P2/S | 25042545 |

### Fase 4 — El kit de inicio es «Plantillas» en «Crear publicación»

| Ticket | Historia | Dueño | P/T | Bloqueado por |
|---|---|---|---|---|
| m-25042563 | «Plantillas» muestra mi kit y vuelvo a generar cada pieza con sus datos | reflex-ui + creative | P2/L | 25192166, 25042561 |
| m-25042561 | Plantillas con datos reales: ubicación, horarios, formas de pago, contacto y menú | creative | P2/L | 25192166, 25017300 |
| m-25042562 | Íconos de destacados y portadas con el estilo de mi marca | creative | P2/M | 25042547, 25017301 |

### Fase 5 — Mural, historias diarias y ajustes de un toque

| Ticket | Historia | Dueño | P/T | Bloqueado por |
|---|---|---|---|---|
| m-25042564 | Mural del perfil 3×3 con la guía de orden de publicación | creative + reflex-ui | P3/L | 25192166 |
| m-25042565 | Siete historias diarias sin precio, con espacio para los stickers | creative | P3/M | 25192166 |
| m-25042566 | Ajustes de un toque que guardan una versión nueva del estilo | creative + reflex-ui | P3/M | 25042545, 25042547 |

### Cerradas en este recorte

| Ticket | Por qué |
|---|---|
| m-25042543 Tabla de opciones del recorte | **Hecha** por decisión del fundador (2026-11-30, opción 3; 2026-12-01, aprobación del dueño). La construcción sigue en m-25042551. |
| m-25042548 Recetas por tipo de pieza | **Unida** a m-25042547 (`brand_still` en producción); la elección desde la capa va en m-25192166. |

## Orden de construcción

1. **Ya, sin esperar a nadie:** **m-25042541** (precio en la imagen; arregla un fallo de producción,
   CAPA-004 B, para todos los negocios) y, en paralelo, **m-25192168** (medición de sombras,
   ~US$0,45, datasci).
2. **Con ADR 52 firmado (pregunta D):** m-25042544 → en paralelo m-25192165 y m-25042547 → m-25042545
   y m-25042546 (horarios, pagos, historias; flyers con precio tras la pregunta 8) → m-25042550 →
   m-25192166 (encendida primero para Bianki y Polette si el fundador responde la pregunta C).
   m-25042551 empieza con la firma (trabajo de recorte y pantalla de aprobación) y se ve en la
   receta cuando m-25042547 está en `main`; se cierra cuando m-25192168 confirmó la regla.
3. **Fase 3** cuando el fundador responda las preguntas 1, 3, 5, 9, A y B; m-25042555 se puede
   construir antes que su pantalla.
4. **Fase 4** sobre m-25192166; **Fase 5** al final.

**La primera historia construible sin una pregunta del fundador delante es m-25042541** (creative,
P1/S). Del camino nuevo de `brand_still`, ninguna historia es construible hasta que el fundador firme
ADR 52; la primera, entonces, es m-25042544.

## Historias (detalle)

Los criterios completos están en cada ticket; aquí lo verificable y el texto exacto que lee el
cliente.

**m-25042544 — Esquema v1, validador y control de render.** Como dueña de la heladería, quiero que
ningún estilo que vea esté roto (letras ilegibles, precio perdido, datos inventados), para elegir sin
miedo.
- Esquema `v1` y `ported_v0` (pydantic, desde `model_v1.py` del spike), exportado para que
  `brand_still` valide lo mismo. Biblioteca `recipe_library.vN.json` y `fonts.vN.json` versionadas;
  una versión nunca se edita en su lugar.
- Validador: rangos, listas cerradas, receta de la biblioteca y del formato correcto, contraste en
  cada par que la receta usa (≥ 4,5:1 texto pequeño, ≥ 3:1 títulos), glifos del español, solo
  `asset://` de esa marca, y rechazo de etiqueta o cinta con el nombre del negocio, un producto o un
  lugar (SISVIS-002 mostró la fuga). Precio: solo línea de texto en la moneda del negocio hasta la
  pregunta 8.
- `compile_to_v0` determinista. Control de render: descarta la candidata que pierde un precio o
  achica un bloque bajo el mínimo, con el motivo para `discarded`.

**m-25192165 — Tablas del estilo (nueva).** Como dueña, quiero que cada estilo quede guardado y se
sepa cuál uso y desde cuándo, para volver atrás sin perder nada.
- Cinco tablas con `tenant_id` + `brand_id` + RLS en la misma migración (ADR 52 §2.1). Versiones
  inmutables (sin `UPDATE`, disparador, `UNIQUE` por `doc_sha256`).
- Puntero activo escrito solo con una fila de la bitácora en la misma transacción y la fila
  bloqueada; la bitácora solo crece; volver atrás = activación nueva `rollback`; `request_key`
  `UNIQUE` (idempotente). Favoritas independientes de la ronda.
- Tests: aislamiento entre marcas, doble activación = una fila, concurrencia coherente, `UPDATE`
  sobre una versión falla.

**m-25042545 — Volver atrás (requisito duro S4).** Como dueño, quiero volver a un estilo anterior con
un toque, para probar sin miedo.
- En «Tu marca», sección **«Versiones anteriores»**; cada fila: miniatura, «Usada desde el {fecha}»
  y botón **«Volver a esta»**.
- Confirmación: **«¿Volver a este estilo? Tus próximas publicaciones usarán este estilo. Las que
  ya publicaste no cambian.»** Botones **«Volver»** y **«Cancelar»**. Aviso: **«Listo, volviste a
  tu estilo anterior.»**
- Usa la activación `rollback` de m-25192165; la versión que se deja también queda en la lista. Lo
  que pasa con aprobadas y programadas lo decide m-25042558; hasta entonces no se recomponen.

**m-25042546 — Bianki tal cual.** Como dueño de Bianki, quiero que Qualify use el estilo que ya tengo,
para no perder lo que funciona. `just brand-style-load` sube sus assets, valida el `ported_v0` e
inserta la versión `ported` con una activación `admin_load` (ADR 52 §2.9; no es una migración de
datos). Verificación: horarios, formas de pago e historia en `brand_still` lado a lado con los
originales, aprobados por el fundador. **Los flyers con precio esperan la pregunta 8:** el documento
guarda el banderín y la «REF», pero se dibujan como línea de texto mientras rija la regla del
2026-11-14. Solo el negocio de Bianki.

**m-25042547 — `brand_still` en producción (absorbe m-25042548).** Como dueño, quiero que mis piezas
lleven los detalles que hacen reconocible mi marca, igual que mis flyers.
- Plantilla nueva con su `engine_revision`; `layer_still` no se toca. Contrato en
  `packages/render/CONTRACT.md`, validación con el esquema exportado y **422** con el motivo,
  informe por pieza. Solo `asset://` por `ObjectGate`. Fuentes empaquetadas, nada por red.
- Recetas mínimas: flyer de producto, foto protagonista, horario, formas de pago, historia.
- Regresión de Bianki en CI contra sus originales; memoria y tiempo medidos en el PR (reabre con
  más de 768 MB de pico o 10 s). Sin Pillow.

**m-25042550 — Claude elige la receta.** La capa recibe las recetas de la versión activa y llena sus
huecos con el esquema cerrado; los hechos solo por huecos. Medida contra la capa actual en un set de
Bianki y Polette y documentada en `pruebas.md`. Va antes de encender m-25192166.

**m-25192166 — La capa elige `brand_still` y la pieza recuerda su versión (nueva).** Como dueño de
Bianki, quiero que una «Imagen» de mi producto salga con mi estilo y que al editarla no cambie de
estilo por sorpresa.
- Un solo punto de bifurcación en `creative/image_pipeline/`; sin estilo activo, `layer_still`
  exactamente como hoy (test). Interruptor `QUALIFY_BRAND_STYLE`, apagado por defecto.
- `piece_layers` gana `style_version_id`, `recipe_variant_id`, `recipe_library_version`; recomponer
  usa la versión fijada, nunca la activa (test). Cola, reintento, costo y B5 iguales en los dos
  caminos. Nada se recompone en masa.

**m-25042541 — Precio en la imagen.** Como dueño del local de comida, quiero que la imagen de mi
producto muestre su precio, para que el cliente no tenga que preguntar. Con producto del catálogo
con precio, el pedido normal de «Imagen» lleva `price_line` (hoy solo lo llenan las Variaciones,
CAPA-004 B); **cuando hay precio, la capa solo puede elegir un diseño que lo muestre** (los que
nunca imprimen precio según el catálogo §4 — `scrim`, `photo_only`, `brand_fill`, `highlight_circle` — quedan fuera; en carrusel, el precio va en una diapositiva de desarrollo; test), así una pieza con precio nunca sale
sin él (B5); el paso 2 deja de decir «La imagen sale sin letras ni precios…» y dice **«Si tu
producto tiene precio, lo ponemos en la imagen.»**, que con esa regla es verdad.

**m-25042572 — La foto no se achica en la franja.** Como dueño de un negocio sin estilo todavía,
quiero que la foto de mi producto llene la imagen, sin laterales borrosos. Hoy `band` en 4:5 pasa a
«contener» la foto cuando el sujeto no cabe (CAPA-004 A, 3 de 16 en CAPA-003). El fundador elige:
**recortar para llenar** (cortar hasta ~15 % del sujeto por el lado opuesto a la franja; recomendada)
o **franja más baja** (mínimo de `band` en 4:5 al ~26 % con títulos más cortos). Criterio: en el set
de CAPA-003 ninguna imagen cae en `photo reduced`; medido y anotado en `pruebas.md`.

**m-25042551 — Producto recortado (desbloqueada).** Como dueño del local de comida, quiero que mi
producto aparezca recortado y grande sobre el color de mi marca, sin que cambie lo que vendo.
Requisitos de la decisión firmada (`docs/decision-recorte-de-producto.md`):
- **Regla de clave:** verde por defecto; magenta si más del 2 % del centro de la foto tiene verde
  dominante; nunca azul. Corrección de borde según la clave y recorte de sombras pintadas en un tono
  de la clave.
- **Rechazo automático con un reintento:** con `halo` sobre el umbral se repite una vez con la otra
  clave; si vuelve a fallar, respaldo.
- **Respaldo:** contorno de Claude (Sonnet 5.5, esfuerzo bajo; `product.outline`) cuando el dueño
  rechaza el recorte o la foto es una escena; si también lo rechaza, **la foto va dentro del disco**.
- **Procedencia:** modelo, prompt `recorte-foto-v2`, versión del recorte, clave, intento y foto de
  origen; la original nunca se toca. `product_media_cutouts` con RLS, un aprobado por foto, trabajo
  `product_cutout` idempotente. Costo `per_product_cutout` US$0,045, en creaciones, como una figurita.
- **Un recorte sin aprobar nunca entra en una pieza.**
- **Pantalla de aprobación — texto propuesto, pendiente de UX:** título **«Revisa tu producto
  recortado»**; imágenes con **«Tu foto»** y **«Recortado»**; texto **«Compara las dos. Si tu
  producto cambió en algo, no uses el recorte.»**; botones **«Usar este recorte»** y **«Probar de
  otra forma»**. Respaldo: **«Probemos recortando tu foto tal como es. El borde puede quedar menos
  fino.»** con **«Usar este recorte»** y **«Usar mi foto completa»**. Mientras se hace: **«Estamos
  recortando tu producto. Tarda menos de un minuto.»** Si nada sirve: **«No pudimos recortar esta
  foto. Usaremos tu foto completa dentro del círculo de tu marca.»** En el producto pendiente:
  **«Recorte por revisar»**.
- Se cierra cuando m-25192168 confirmó la regla de clave y sombras.

**m-25192168 — Confirmar la regla de clave y sombras (nueva).** ~10 fotos reales que no estén en
RECORTE-002/003, reglas escritas antes, tope US$1; por foto: clave, segundo intento, `halo`, sombra o
borde de la clave, producto cambiado. Documentada como RECORTE-004 en `pruebas.md` con veredicto.

**m-25042552 — Mínimos y disparo.** Cuando «Tu marca» cumple el mínimo que decida el fundador, se
encola una sola vez la ronda de propuestas (`request_key` con la huella de los datos; idempotente).
Aviso en «Tu marca» mientras falta algo: **«Para mostrarte cómo se vería tu marca, falta:
{lista}.»** Nunca en el Alta. **Evidencia** `[V]` SISVIS-002: con solo el nombre no sale nada
publicable; con logo + 1 producto con foto y precio, sí.

**m-25042555 — Propuestas de la IA.** Claude Opus 5.5 (esfuerzo `high`, esquema v1) propone N
versiones `ai_proposal` a partir del logo, sus colores, el rubro y los productos; cada candidata
pasa el validador y el control de render antes de guardarse; ronda idempotente en `creative_jobs`
con guardia de precio por ronda (pregunta B). **Las favoritas sobreviven a una tanda nueva:** pedir
otra ronda nunca borra ni oculta una propuesta marcada (test). Costo y tiempo por ronda medidos y
registrados. **Evidencia** `[V]`: SISVIS-002, US$0,13–0,56 por ronda de tres, 1–2 minutos; Opus 5.5 ≈
Fable 5.2 con ~3,5× menos costo. **Evidencia de la clienta** `[V]` (dueña de Polette, reenviado por el
fundador el 2026-11-26): «Elegiría la primera opción, la morada, pero pediría que me regenere más
opciones antes de continuar, y así asegurarme de elegir la primera.»

**m-25042557 — «¿Cómo se vería tu marca?».** Pantalla con título **«¿Cómo se vería tu marca?»**,
subtítulo **«Preparamos estas opciones con tu logo, tus colores y tus productos. Elige la que más
se parezca a tu negocio.»** Cada propuesta se ve sobre el contenido real del dueño: su producto
estrella con su precio, su horario y una historia (si falta un dato, se omite esa muestra, no se
inventa). Botones **«Elegir esta»**, **«Me gusta esta»** (marca favorita) y **«Ver otras
opciones»**. **Las favoritas sobreviven a una tanda nueva:** al pedir más, la marcada sigue a la
vista junto a las nuevas, con el aviso **«Guardamos tu favorita. La vas a ver junto a las nuevas
opciones.»** (pendiente de UX y de la pregunta A). Mientras se generan: **«Estamos preparando tus
opciones. Te avisamos cuando estén listas.»** Al elegir: **«Listo. Tus próximas publicaciones usarán
este estilo.»** («estilo»: nombre pendiente de UX, igual en m-25042545 y m-25042566). Pensada para el
teléfono; revisión de `ux-designer` antes del PR.

**m-25042563 / m-25042561 / m-25042562 — Plantillas.** En «Crear publicación», **«Plantillas»** lista el kit con
tarjetas **«Ubicación»**, **«Horarios»**, **«Formas de pago»**, **«Contacto»**, **«Menú»**,
**«Íconos para destacados»** y una por producto principal; cada una con **«Crear de nuevo»**. Si
falta el dato: **«Agrega tu dirección en Tu marca para crear esta plantilla.»** con el botón
**«Agregar dirección»** (análogos para horarios, formas de pago y contacto). Ninguna pieza muestra
un dato que el negocio no cargó.

**m-25042564 / m-25042565 — Mural e historias.** Mural de 3×3 en un lienzo de 3240×4320 cortado en 9 piezas
de 1080×1440, con la guía **«Publica primero la pieza 1»** (orden de abajo a la derecha hacia
arriba a la izquierda). Siete historias de 1080×1920 sin precios, con 250 px libres arriba y 300
abajo y el espacio marcado para el sticker de enlace.

**m-25042566 — Ajustes de un toque.** Botones **«Más color»**, **«Otra letra»** y **«Otro fondo»**;
cada uno crea una versión nueva y avisa **«Guardamos esto como una versión nueva. Puedes volver a
la anterior cuando quieras.»**


## Criterio para seguir o parar después del spike (m-25042530)

El fundador lo juzga mirando lado a lado; el spike entrega los renders y los números.

**Resultado del spike (m-25042530, `docs/spike-sistema-visual-marca.md` en la rama
`spike/m-25042530-sistema-visual-marca`)** `[V]`:
- **Bianki:** su sistema transcrito a datos y dibujado en Remotion sale casi idéntico a los
  originales: horario y formas de pago idénticos píxel a píxel; los 4 shawarmas y el combo con
  menos del 0,5 % de píxeles distintos; la historia con 0,7 % (bordes, el original es JPG).
  Condiciones 1 y 2 de abajo cumplidas en lo medible. **La calificación «publicable» del fundador
  pieza por pieza no está registrada por separado**, y el tiempo y la memoria pico por pieza
  contra el `mem_limit` (condición 3) no figuran en este resumen: quedan por anotar.
- **Polette:** una sola llamada a `claude-fable-5-2`, US$1,76, dio 3 propuestas válidas,
  dibujadas sin editar. **Veredicto del fundador (2026-11-26):** al menos una se puede publicar tal
  cual → **la condición para seguir con la Fase 3 se cumple.**
- **Propuestas restringidas y memoria (SISVIS-002):** US$0,13–0,56 por ronda de tres, 1–2 minutos;
  Opus 5.5 ≈ Fable 5.2 con ~3,5× menos costo; `brand_still` con pico de 327 MB bajo el límite de
  1536m y 0,8–2,1 s por imagen, medido en local con la imagen de producción (condición 3 en lo
  medible; falta medirlo en producción, criterio de m-25042547).

**Sigue el camino de Bianki (Fases 1, 2 y 4)** si se cumplen las tres:
1. Remotion reproduce desde datos 4 piezas de referencia (flyer de un producto, horarios,
   ubicación y formas de pago; el mural es Fase 5 y no cuenta aquí) y el fundador dice
   «publicable» en al menos 3.
2. Ningún retoque a mano en píxeles: todo sale de tokens + componentes + datos.
3. Cada imagen fija se compone en el perfil de render actual sin pasar el `mem_limit: 1536m` del
   contenedor `render` (`deploy/docker-compose.prod.yml`, `RENDER_CONCURRENCY` 1) ni la espera de
   10 minutos (tiempo y memoria pico medidos por pieza, anotados en `pruebas.md`).

**Sigue la Fase 3 (propuestas de la IA)** si además: entre las propuestas para Polette hay al menos
una que el fundador publicaría sin cambios, y el fundador distingue las N propuestas entre sí.
Costo y tiempo del juego de propuestas quedan medidos (no hay tope firmado todavía).

**Se para:**
- Si falla la Fase 3 pero no Bianki: la Fase 3 se aparca; los estilos se cargan a mano por el
  equipo para cada negocio (como Bianki) y se reabre cuando una nueva prueba pase el criterio.
- Si falla Bianki (no se reproduce en Remotion): se para la épica, se vuelve a la Fase 3 de
  m-25017272 con los 7 diseños (el arreglo de «foto reducida», m-25042572, sigue abierto en cualquier
  caso).

## Preguntas abiertas para el fundador (no decididas)

Estado al 2026-11-30. Las preguntas 1 a 10 son las del plan; A a D las agregó ADR 52. **Respondida:**
la 4.

1. **Datos mínimos de «Tu marca» para disparar las propuestas** (m-25042552). Propuesta que se le hizo:
   obligatorios nombre + rubro, logo, un producto con foto y precio; colores sacados del logo;
   horarios, dirección y pagos opcionales — si falta uno, se omite esa muestra y esa plantilla.
   **Evidencia nueva** `[V]` (SISVIS-002): con solo el nombre no sale nada publicable; con logo +
   colores + un producto con precio y fotos de teléfono salen propuestas publicables pero simples;
   con el producto recortado se acercan al listón de Bianki. Apunta a **logo + 1 producto con foto
   y precio**; decide el fundador.
2. **¿Se bloquea crear imágenes, carruseles, historias y plantillas hasta elegir un estilo, o se
   usa uno provisional?** (preguntado, sin respuesta). **Evidencia nueva:** ADR 52 §2.6 deja a los
   negocios sin estilo en `layer_still` sin cambios mientras no se responda; m-25192166 lo cumple
   con un interruptor, así que la respuesta no bloquea la Fase 2.
3. **Cuántas propuestas.** Él dijo **cuatro** (S2). Sugerencia del equipo, sin respuesta: tres +
   «Ver otras opciones». **Evidencia** `[V]` (dueña de Polette, reenviado por el fundador el
   2026-11-26): «Elegiría la primera opción, la morada, pero pediría que me regenere más opciones
   antes de continuar, y así asegurarme de elegir la primera.» **Evidencia nueva** `[V]`
   (SISVIS-002): una ronda de tres cuesta US$0,13–0,56 y tarda 1–2 minutos; ≈ US$0,17–0,23 por
   cuatro con Opus 5.5 si escala lineal `[H]`. `requested_n` es un parámetro de la ronda: la
   respuesta no pide migrar. Quedan para el fundador: tres o cuatro, cuántas rondas y si las rondas
   extra cuestan.
4. ~~**Recorte del producto**: qué proveedor o modelo~~ — **respondida.** 2026-11-30: Seedream 5.0
   pro por el camino de las figuritas, contorno de Claude como respaldo; rechazados el modelo propio
   en el servidor y agrandar el servidor. 2026-12-01: el dueño aprueba cada recorte al lado de su
   foto original. m-25042543 cerrada; construye m-25042551.
5. **¿Generar propuestas y el kit de inicio consume creaciones?**, y el costo de plataforma por
   marca. **Evidencia nueva:** el recorte ya se decidió cobrar en creaciones como una figurita
   (US$0,045); las propuestas cuestan ≈ US$0,5–0,7 por negocio el primer mes con una ronda
   automática y dos a pedido `[H]` (ADR 52 §2.10). `creation_charge_id` queda nulo hasta la respuesta.
6. **Qué pasa con las publicaciones ya aprobadas o programadas** cuando el dueño cambia de estilo o
   vuelve a uno anterior (m-25042558). **Evidencia nueva:** con m-25192166 cada pieza fija su versión
   y recomponerla usa la fijada, así que «no cambian» es el comportamiento por defecto mientras no
   se responda.
7. **Negocios que ya usan Qualify**: cómo llegan a su estilo (m-25042560; opciones: paso único al
   entrar, aviso en «Tu marca», carga por el equipo). **Evidencia nueva:** el comando de carga de
   Bianki (ADR 52 §2.9) sirve también para «carga por el equipo».
8. **«Bianki tal cual» frente a la regla del precio del 2026-11-14** (línea de texto, nunca
   pastilla ni botón, en la moneda del negocio): ¿el componente de precio propio de una marca (el
   banderín de Bianki) y una referencia en otra moneda (sus «REF 6,50») la reemplazan? **Ahora
   bloquea solo las piezas con precio de m-25042546** (sus flyers): m-25042547 se construye con la
   línea de texto, y el documento de Bianki guarda el banderín y la «REF» sin borrarlos, así que la
   respuesta no pide migrar (ADR 52 §2.11).
9. **Tope de propuestas por negocio** (m-25042555): cuántos juegos de propuestas puede pedir un
   negocio y si hay tope en dinero. **Evidencia nueva:** el costo ya está medido (pregunta 3).
10. **Arreglo de «foto reducida»** (m-25042572): recortar para llenar o franja más baja. Sin
    evidencia nueva.

Nuevas de ADR 52:

- **A.** ¿Se confirma que **«Ver otras opciones» deja la favorita a la vista**? Es nuestra lectura del
  comentario de la dueña de Polette; las tablas (m-25192165) lo soportan con sí o con no.
- **B.** **Tope por ronda** para la guardia de precio: propuesta US$0,50 (más del doble del máximo
  esperado para cuatro).
- **C.** **Orden de encendido:** `brand_still` primero solo para Bianki y Polette con
  `QUALIFY_BRAND_STYLE` (m-25192166).
- **D.** **La firma de ADR 52.** Todo el camino de `brand_still` (m-25042544 en adelante) la espera.

## Fuera de alcance

- Editor libre para mover elementos a mano.
- Video: las capas de video y los efectos (m-25026581) siguen su épica; usarán los tokens del
  sistema más adelante.
- Publicar destacados por API (lo decide m-25017301).
- Generar el estilo en el Alta (decisión S2).
- Un modelo propio en el servidor, un servidor más grande o un proveedor nuevo para el recorte
  (rechazados por el fundador el 2026-11-30).
- Compartir un estilo entre marcas o negocios (ADR 43: cada marca tiene el suyo).
- Cambiar precios o planes.
