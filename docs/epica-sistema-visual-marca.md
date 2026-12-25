# Épica — Sistema visual de la marca: identidad, consistencia y creatividad propia en cada imagen

`[ABIERTA · creada 2026-11-17 · historias recortadas el 2026-11-30 · ADR 52 FIRMADO y preguntas respondidas el 2026-12-01]` · Feature Meegle **m-25042540** —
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

## Decisiones del fundador (2026-12-01): ADR 52 firmado y preguntas respondidas

Herwin Rey firmó ADR 52 el 2026-12-01 («sí, lo firmo») y ese día respondió una por una las
preguntas abiertas. Rigen sobre todo lo demás de este documento. El detalle numerado (F0–F11) está
en `docs/adr-52-estilo-de-marca-versionado.md`, «Decisiones del fundador (2026-12-01)». La columna de
decisión lleva solo lo que él dijo; *(parte de la opción que eligió)* es texto de la opción elegida;
*(nuestro)* es lo que agregamos nosotros.

| # | Tema | Decisión |
|---|---|---|
| F0 | Firma | **ADR 52 firmado**: la arquitectura de su §2. |
| F1 | Componente de precio (preg. 8) | El estilo de una marca **puede traer su propio componente de precio** (banderín, etiqueta, sello), como el de Bianki. La regla del 2026-11-14 (línea de texto, nunca pastilla ni botón) **sigue para los 7 diseños genéricos de `layer_still`**. El precio siempre sale del catálogo, nunca lo escribe el modelo; una pieza con precio nunca sale sin él. |
| F2 | Segunda moneda (preg. 8) | La imagen puede mostrar el precio en una segunda moneda (la «REF 6,50» de Bianki) **solo si el negocio la tiene cargada**, como el dueño la escribió; nunca convertida con una tasa ni escrita por el modelo. El catálogo guarda **un solo precio** por producto [V, 2026-12-01, `catalog/models.py`]: hasta que exista un segundo precio, los flyers de Bianki salen **sin la línea «REF»**. *(nuestro)* La historia m-25195544 y su forma de guardarlo son propuesta nuestra para cumplir F2. |
| F3 | Datos mínimos (preg. 1) | **Enmendada el 2026-12-22.** El fundador respondió «Sí, pedírsela» a «Si no hay una foto limpia de un producto, ¿se la pedimos antes de proponer estilos?». *(nuestro)* Cómo lo aplicamos: las fotos de las redes se usan solo si hay ahí una limpia, propia y de 1000 px o más; una que suba el dueño solo tiene que mostrar el producto con claridad; las del catálogo pasan la misma revisión; ninguna ronda pagada corre sin una foto que la pase. Detalle en ADR 52, «Enmienda a F3». Texto del 2026-12-01, reemplazado en lo que la contradiga: «solo logo, pues el brand kit debe extraer automático los colores y datos de la marca de sus redes sociales». Lo mínimo es **el logo**; colores y datos de la marca los saca la identidad de marca de sus redes. Sin productos cargados, las propuestas se muestran con **fotos de sus redes** («puede ser instagram o tiktok»). *(nuestro)* La pieza con precio aparece cuando exista un producto con precio. **Sin probar** con fotos de las redes: medición **m-25195545** antes de construir esa parte. Ticket del mismo día **m-25195038** (logo desde la foto de perfil): de una foto de perfil que no es un logo no se proponen colores ni logo, se pide subirlo. *(nuestro)* Que corra también para negocios existentes es consecuencia nuestra de F9; Facebook fuera por ahora por nuestra lectura de «Instagram o TikTok». |
| F4 | Bloquear o provisional (preg. 2) | **Crear queda bloqueado hasta que el dueño elige su estilo**: antes de su primera imagen, carrusel, historia o plantilla elige en «¿Cómo se vería tu marca?»; **sin estilo provisional**. *(Nuestro, no objetado:)* no aplica a guiones, videos ni a subir a la Galería; tampoco a un negocio sin propuestas todavía (por ejemplo, sin logo), que sigue con los 7 diseños y se le dice qué le falta. Historia nueva **m-25195547**. |
| F5 | Cuántas y favoritas (preg. 3 y A) | **Cuatro** propuestas por ronda. Con «Ver otras opciones», las favoritas **se quedan a la vista** y llegan cuatro nuevas. *(parte de la opción que eligió)* Las no marcadas salen de la pantalla pero quedan guardadas. |
| F6 | Rondas y tope (preg. 3 y 9) | Primera ronda **automática y gratis**; **dos rondas más a pedido sin costo** (hasta 12 propuestas, sin creaciones); **después, cada ronda extra consume una creación**. |
| F7 | Modelo y guardia (B y E) | **Opus 5.5** con **guardia dura de US$0,50 por ronda**. *(nuestro)* Esfuerzo alto y el modelo como un ajuste que puede cambiar. Evidencia limitada como dice el ADR (dos negocios, una corrida cada uno, un juez; sin comparación formal de calidad). |
| F8 | Creaciones (preg. 5) | **No consumen** creaciones ni el recorte del producto ni las plantillas del kit. *(razón de la opción recomendada que eligió)* Las creaciones son para piezas que generan una imagen o un video nuevos (como «Usar mi foto»). Diferencia a propósito con las figuritas de producto, que sí consumen. |
| F9 | Negocios existentes (preg. 7) | Llegan a su estilo **igual que los nuevos**. *(parte de la opción que eligió)* Nada publicado o programado cambia. *(Nuestro, no objetado:)* Bianki no pasa por la pantalla (su estilo se carga tal cual); un negocio sin logo no queda bloqueado. |
| F10 | Encendido (C) | **Para todos los negocios a la vez** cuando esté construido (en contra de nuestra recomendación: Bianki → piloto → todos). Polette no tiene negocio en producción según la nota de operación del equipo del 2026-10-24 (alta solo por Lark; el negocio de Polette se eliminó de producción ese día), sin verificar en este cambio, así que no habría piloto de Polette en la aplicación. *(nuestro)* Consecuencia, escrita en m-25192166: sin encendido gradual, el peso lo lleva la verificación antes de encender (corridas de punta a punta con negocios reales, «¿Cómo se vería tu marca?» revisada por UX y en un teléfono, memoria del render medida). |
| F11 | «Foto reducida» (preg. 10) | **No se arregla** («No arreglarla», en contra de nuestra recomendación). *(razón de la opción que eligió, en contra de la recomendación)* Ese camino se reemplaza. m-25042572 cerrada sin construir. |
| — | Aprobadas y programadas (preg. 6) | **No la respondió el fundador.** *(nuestro)* Nuestra lectura de la arquitectura firmada (ADR 52 §2.7): cada pieza fija su versión y su recorte; por eso no cambian. m-25042558 cerrada con esa lectura. |

Siguen como estaban: el recorte con Seedream 5.0 pro y el contorno de Claude (2026-11-30) y la
aprobación de cada recorte por el dueño (2026-12-01).

**Reglas vigentes** (no son decisiones de este día; las recordó al decidir): composición solo en
Remotion (sin Pillow como compositor, 2026-11-12); nada de base de datos, runtime ni proveedor
nuevo sin tabla de opciones y su decisión; asistido, nunca autónomo; procedencia; aislamiento por
negocio; y la regla del precio del 2026-11-14 (`docs/catalogo-disenos-imagen-carrusel.md` §4: el
precio va como una línea de texto, nunca pastilla ni botón, en la moneda del negocio) — desde el
2026-12-01 rige solo para los 7 diseños de `layer_still` (F1).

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
     del negocio): resuelto por el fundador el 2026-12-01 (F1, F2).*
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

**Cambia:** el catálogo cerrado de 7 diseños deja de ser el destino y queda solo como **respaldo**
para negocios que todavía no tienen propuestas (sin logo); con propuestas, crear espera a que el
dueño elija su estilo, sin estilo provisional (F4). Para un negocio con sistema, la capa elige una **receta de su marca**
(fondo, disposición, componentes de firma, tipografía, colores) y llena sus espacios. El ADR que
cambia el modelo de composición es **ADR 52** (`docs/adr-52-estilo-de-marca-versionado.md`,
`principal-architect`, 2026-11-30, **firmado por el fundador el 2026-12-01**).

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
| Arreglo de «foto reducida» (CAPA-004 A) | **Cerrada sin construir (F11, 2026-12-01): m-25042572** | No se arregla (F11); los negocios que sigan en los 7 diseños conservan el defecto. |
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
- *(nuestro: propuesta sin aprobar)* **`QUALIFY_BRAND_STYLE` apagado** no solo apaga `brand_still`
  (lo único que le asigna ADR 52 §2.6): también deja sin efecto m-25042551 (recorte pagado al subir
  cada foto), m-25042552 (lanzaría una ronda a cada negocio con logo y foto limpia de un producto), m-25042557 («¿Cómo se vería
  tu marca?») y m-25195547 (bloquea crear).

## Recorte de historias (2026-11-30)

Rehecho por product-owner con lo aprendido después del plan del 2026-11-17: el resultado del spike
(SISVIS-001/002, RECORTE-001/002/003, rama `spike/m-25042530-sistema-visual-marca`,
retirada de GitHub el 2026-12-24; el fundador guarda una copia privada), el ADR 52
(`docs/adr-52-estilo-de-marca-versionado.md`, entonces `[PROPUESTO]`, firmado el 2026-12-01), la decisión del recorte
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
  *(Respondida el 2026-12-01: solo el logo, F3; enmendada el 2026-12-22: el logo y una foto limpia de un producto.)* La pregunta 1 (datos mínimos) ya tiene evidencia — **logo + 1 producto con foto y precio**.
- `[V]` Spike §7.4: con el producto recortado, esas mismas propuestas se acercan al listón de Bianki.
- `[V]` SISVIS-002: las propuestas restringidas (esquema v1) cuestan **US$0,13–0,56 por ronda de
  tres** y tardan **1–2 minutos**; **Opus 5.5 ≈ Fable 5.2** en calidad con **~3,5× menos** costo.
- `[V]` RECORTE-003: Seedream cambió el producto en **1 de 30** fotos reales (un solo juez). Regla de
  clave: **verde por defecto, magenta si el producto es verde saturado, nunca azul**. El recorte de
  sombras salió de mirar las mismas fotos: **falta confirmarlo con ~10 fotos nuevas (~US$0,45)**.

## Fases

P = prioridad, T = tamaño. «Bloqueado por» está cargado en Meegle. ADR 52 está firmado
(2026-12-01): el camino de `brand_still` ya no espera al fundador. **[F]** = todavía necesita una
decisión del fundador. *(nuestro)* Las dependencias marcadas así salen de este documento y del
ADR 52; no se han comprobado ni cargado en Meegle.

### Fase 0 — Spike (medido)

| Ticket | Historia | Dueño | P/T | Estado |
|---|---|---|---|---|
| m-25042530 | Spike: Bianki portado tal cual + Polette desde cero con propuestas de la IA | creative | P1/M | Medido (SISVIS-001/002, RECORTE-001/002/003) |

### Fase 1 — El estilo como dato de la marca

| Ticket | Historia | Dueño | P/T | Bloqueado por |
|---|---|---|---|---|
| m-25042544 | Esquema v1, biblioteca de recetas, lista de fuentes, validador y control de render | creative | P1/M | — |
| m-25192165 | Tablas: versiones inmutables, rondas, favoritas, puntero activo y bitácora (RLS) | backend | P1/M | 25042544, 25017286 *(nuestro)* |
| m-25042545 | Volver a un estilo anterior con un toque (la pantalla) | reflex-ui (+backend) | P1/M | 25192165 |
| m-25042546 | Bianki usa el estilo que ya tiene (comando de carga, versión `ported`, banderín de precio; sin «REF» hasta 25195544) | creative | P1/S | 25192165, 25042547 |
| m-25195544 | **Nueva (F2).** Segundo precio de referencia por producto, como el dueño lo escribió | backend + reflex-ui | P2/S | — |

*(nuestro)* m-25042546 es de la Fase 1 pero se construye **después** de m-25042547 (Fase 2), de la
que depende.

### Fase 2 — `brand_still` en producción, la capa lo elige, y el producto recortado

| Ticket | Historia | Dueño | P/T | Bloqueado por |
|---|---|---|---|---|
| m-25042547 | Llevar `brand_still` a producción (contrato, `asset://`, 422, `engine_revision`, fuentes, componente de precio propio, regresión de Bianki, memoria). Absorbe m-25042548 | creative | P1/L | 25042544 |
| m-25042550 | Claude elige la receta y escribe dentro de sus huecos (medida). Antes de encender m-25192166 | creative (medición datasci) | P1/M | 25042544, 25042547 |
| m-25192166 | La capa elige `brand_still` + la pieza fija su versión y su recorte; **encendido para todos a la vez, con verificación previa** (F10) | creative (+backend) | P1/M | 25192165, 25042547, 25042550, 25042551 (su migración) *(nuestro)* |
| m-25042551 | El producto sale recortado sobre el disco (sin consumir creaciones, F8) | creative (+backend, +reflex-ui) | P1/L | 25042547 (para verse en la receta); cerrar: 25192168 |
| m-25192168 | Medición: confirmar con 10 fotos nuevas la regla de clave y el recorte de sombras | datasci | P1/S | — |
| m-25042541 | El precio del catálogo aparece en la imagen del pedido normal (`layer_still`) | creative (+ui texto) | P1/S | — |

### Fase 3 — Propuestas de la IA, «¿Cómo se vería tu marca?» y el bloqueo de crear

| Ticket | Historia | Dueño | P/T | Bloqueado por |
|---|---|---|---|---|
| m-25195038 | Logo propuesto desde la foto de perfil de la red y colores sacados de él (el dueño acepta o cambia) | creative + reflex-ui | P1/M | — |
| m-25195545 | **Nueva (F3).** Medición: propuestas con fotos de las redes en vez del catálogo. **Medida el 2026-12-22** (SISVIS-003, US$0,74): 1 de 3 negocios aprobó; F3 enmendada | datasci | P1/S | — |
| m-25042552 | Con el logo y una foto limpia de un producto se disparan solas las propuestas (primera ronda gratis); si falta la foto, se le pide al dueño (F3, 2026-12-22) | backend + reflex-ui | P1/S | 25192165, 25042544; *(nuestro)* 25042555, 25195038 y, para las muestras sin catálogo, 25195545 |
| m-25042555 | La IA propone cuatro estilos (Opus 5.5, guardia US$0,50, dos rondas extra gratis, después 1 creación) | creative (medición datasci) | P1/L | 25192165, 25042544, 25042547 |
| m-25042557 | «¿Cómo se vería tu marca?»: veo las propuestas sobre mi contenido y elijo una; las favoritas se quedan | reflex-ui | P1/L | 25042552, 25042555 |
| m-25195547 | **Nueva (F4).** Antes de la primera imagen, carrusel, historia o plantilla, el dueño elige su estilo | reflex-ui + creative | P1/M | 25042557, 25192166 |
| m-25042560 | Los negocios que ya usan Qualify llegan a su estilo igual que los nuevos (F9) | backend + reflex-ui | P2/M | 25042557 |

### Fase 4 — El kit de inicio es «Plantillas» en «Crear publicación» (no consume creaciones, F8)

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

### Cerradas

| Ticket | Por qué |
|---|---|
| m-25042543 Tabla de opciones del recorte | Hecha por decisión del fundador (2026-11-30 y 2026-12-01). Construye m-25042551. |
| m-25042548 Recetas por tipo de pieza | Unida a m-25042547; la elección desde la capa va en m-25192166. |
| m-25042572 «Foto reducida» en la franja | **No se construye** (F11, 2026-12-01; razón de la opción que eligió, en contra de la recomendación: ese camino se reemplaza). Consecuencia: los negocios que sigan en los 7 diseños (los que aún no tienen propuestas) conservan el defecto de la foto achicada con laterales borrosos. |
| m-25042558 Aprobadas y programadas al cambiar de estilo | *(nuestro)* Cerrada con nuestra lectura de la arquitectura firmada (ADR 52 §2.7): cada pieza fija su versión y su recorte; el fundador no respondió la pregunta 6 aparte. Se construye en m-25192166. |

## Orden de construcción

1. **m-25042544** (esquema v1, validador y control de render): ya no espera nada y todo el camino
   de `brand_still` depende de ella.
2. **m-25042547** (`brand_still` en producción, con el componente de precio propio) y, en paralelo,
   **m-25192165** (tablas), que *(nuestro)* espera además a m-25017286.
3. m-25042545, m-25042546 (*(nuestro)* después de m-25042547; sin «REF» hasta m-25195544),
   m-25042550 → **m-25192166** (*(nuestro)* también después de la migración de m-25042551;
   verificación previa y encendido para todos a la vez).
4. Fase 3: *(nuestro)* m-25195038 y m-25042555 → m-25042552 → m-25042557 → m-25195547 y
   m-25042560. Las muestras con fotos de las redes siguen la
   regla de F3 enmendada (m-25195545, medida el 2026-12-22).
5. Fase 4 sobre m-25192166; Fase 5 al final.

**En paralelo, sin depender de nada:** m-25192168 (medición de sombras, ~US$0,45),
m-25195544 (segundo
precio) y m-25195038 (logo desde la red). m-25042541 (precio en `layer_still`) sigue abierta: arregla
un fallo de producción de hoy en el camino que solo quedará para negocios sin propuestas.
m-25042551 (recorte y pantalla de aprobación; se ve en la receta con m-25042547) puede prepararse ya,
pero su migración va después de la de m-25192165 *(nuestro)*.

### Lo que comparten varias historias *(nuestro: propuesta, no decisión del fundador)*

- **Migraciones en una sola cadena:** m-25017286 → m-25192165 → m-25042551 → m-25042555 →
  m-25192166.
- **Candado de borrado de medios:** m-25017286 crea `piece_media_refs` y los disparadores de lápida
  (ADR 49 §2.6); m-25192165 los amplía a `brand_style_asset_refs` (ADR 52 §2.4). `product_media` no
  tiene hoy `deleted_at` (quitar una foto de producto borra la fila), así que ahí el disparador no
  tiene todavía dónde engancharse: m-25017286 tiene que resolverlo.
- **`piece_layers.cutout_id`** (ADR 52 §2.7): la columna y su FK las crea la migración de
  m-25042551, junto con `product_media_cutouts`; la escribe m-25192166.
- **`creative_jobs`:** `product_cutout` es de m-25042551 y `brand_style_round` de m-25042555. Cada
  migración reescribe los `CHECK` de tipo y de sujeto con la lista completa, así que la de
  m-25042555 se escribe **sobre** la de m-25042551. Si las dos parten de la misma cabeza, la
  segunda quita el tipo de la primera y la comprobación del número de migración no lo ve.
- **Tabla de precios:** m-25042551 crea la v11 (`per_product_cutout`) y m-25042555 la v12
  (`brand_style_round`, con su tope), para no editar una versión ya fusionada. Diferencia con ADR 52
  §6: allí las dos entradas van juntas en la v11.
- **Candado de una foto con recorte fijado** (ADR 52 §2.8): lo pone la migración de m-25042551, que
  crea el recorte y la columna que lo fija.
- **`QUALIFY_BRAND_STYLE`:** lo crea el primer PR que lo necesite (hoy, m-25042551), apagado.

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
  lugar (SISVIS-002 mostró la fuga). Precio (F1, F2): el componente propio del estilo o la línea,
  con el valor siempre por un hueco desde el catálogo; la segunda moneda solo por su hueco.
- `compile_to_v0` determinista. Control de render: descarta la candidata que pierde un precio o
  achica un bloque bajo el mínimo, con el motivo para `discarded`.

**m-25192165 — Tablas del estilo (nueva).** Como dueña, quiero que cada estilo quede guardado y se
sepa cuál uso y desde cuándo, para volver atrás sin perder nada.
- Cinco tablas con `tenant_id` + `brand_id` + RLS en la misma migración (ADR 52 §2.1). Versiones
  inmutables (sin `UPDATE`, disparador, `UNIQUE` por `doc_sha256`).
- *(nuestro)* También `brand_style_asset_refs` (ADR 52 §2.4), sumada al candado de m-25017286.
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
  que pasa con aprobadas y programadas: no se recomponen (nuestra lectura de ADR 52 §2.7).

**m-25042546 — Bianki tal cual.** Como dueño de Bianki, quiero que Qualify use el estilo que ya tengo,
para no perder lo que funciona. `just brand-style-load` sube sus assets, valida el `ported_v0` e
inserta la versión `ported` con una activación `admin_load` (ADR 52 §2.9; no es una migración de
datos). Verificación: horarios, formas de pago e historia en `brand_still` lado a lado con los
originales, aprobados por el fundador. **Los flyers salen con su banderín y el precio del catálogo
(F1), sin la línea «REF» hasta m-25195544 (F2):** el documento
guarda la «REF» sin borrarla, así que aparece sin migrar cuando exista m-25195544. Bianki no pasa por
«¿Cómo se vería tu marca?» (F9). Solo el negocio de Bianki.

**m-25195544 — Segundo precio de referencia (nueva; *(nuestro)* propuesta para cumplir F2, pendiente de diseño).** Como dueño de Bianki, quiero poner en cada
producto su precio de referencia en otra moneda, para que mis clientes lo vean como yo lo escribo.
Campo opcional por producto, guardado tal como lo escribe el dueño, sin tasa ni cálculo; migración
con `qualify-migration`. En el catálogo: **«Precio de referencia (opcional)»** y la ayuda **«Por
ejemplo, el precio en otra moneda. Lo mostramos tal como lo escribas.»** (pendiente de UX).
`brand_still` lo recibe por un hueco solo cuando está cargado; el modelo nunca lo escribe.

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
  exactamente como hoy (test). Interruptor `QUALIFY_BRAND_STYLE` (`off` · lista de negocios solo para pruebas · `on`), apagado por defecto.
- `piece_layers` gana `style_version_id`, `recipe_variant_id`, `recipe_library_version` y escribe
  `cutout_id` (*(nuestro)* la columna llega con m-25042551); recomponer usa la versión y el recorte
  fijados, nunca los activos (test). Cola, reintento, costo y B5 iguales en los dos
  caminos. Nada se recompone en masa.
- **Avance (2026-12-22), paso 1 de 3:** la pieza ya puede guardar su versión, su receta y su
  biblioteca (migración 0208) y la aprobación reconoce `brand_still` (ADR 52 §2.7, adenda).
- **Avance (2026-12-22), paso 2 de 3:** con el interruptor encendido, una «Imagen» o «Usar mi foto»
  nueva se dibuja con el estilo activo; si algo falla sale la de hoy y queda guardado el motivo
  (ADR 52 §2.7, paso 2). Apagado hasta que pase la evaluación pagada de m-25042550. Falta el paso 3:
  editar los textos con la versión fijada.

**m-25042541 — Precio en la imagen.** Como dueño del local de comida, quiero que la imagen de mi
producto muestre su precio, para que el cliente no tenga que preguntar. Con producto del catálogo
con precio, el pedido normal de «Imagen» lleva `price_line` (hoy solo lo llenan las Variaciones,
CAPA-004 B); **cuando hay precio, la capa solo puede elegir un diseño que lo muestre** (los que
nunca imprimen precio según el catálogo §4 — `scrim`, `photo_only`, `brand_fill`, `highlight_circle` — quedan fuera; en carrusel, el precio va en una diapositiva de desarrollo; test), así una pieza con precio nunca sale
sin él (B5); el paso 2 deja de decir «La imagen sale sin letras ni precios…» y dice **«Si tu
producto tiene precio, lo ponemos en la imagen.»**, que con esa regla es verdad.

**m-25042572 — La foto no se achica en la franja: cerrada sin construir.** El fundador decidió el
2026-12-01 no arreglarla («No arreglarla», en contra de nuestra recomendación de recortar para
llenar). Razón de la opción que eligió, en contra de la recomendación: ese camino se reemplaza (F11). Consecuencia: los negocios que sigan en los 7 diseños
(los que todavía no tienen propuestas) conservan la foto achicada con laterales borrosos de
CAPA-004 A.

**m-25042551 — Producto recortado (desbloqueada).** Como dueño del local de comida, quiero que mi
producto aparezca recortado y grande sobre el color de mi marca, sin que cambie lo que vendo.
Requisitos de la decisión firmada (`docs/decision-recorte-de-producto.md`); el respaldo por contorno
quedó retirado el 2026-12-22 (m-25388106, ADR 52 §2.8):
- **Regla de clave:** verde por defecto; magenta si más del 2 % del centro de la foto tiene verde
  dominante; nunca azul. Corrección de borde según la clave y recorte de sombras pintadas en un tono
  de la clave.
- **Rechazo automático con un reintento:** con `halo` sobre el umbral se repite una vez con la otra
  clave; si vuelve a fallar, el dueño ve el mejor recorte que haya o se usa la foto completa.
- **Si el dueño rechaza el recorte:** se ofrece la otra clave si la regla aceptó el primero y no se
  probó; si no, **la foto va
  dentro del disco**.
- **Procedencia:** modelo, prompt `recorte-foto-v2`, versión del recorte, clave, intento y foto de
  origen; la original nunca se toca. `product_media_cutouts` con RLS, un aprobado por foto, trabajo
  `product_cutout` idempotente. Costo `per_product_cutout` US$0,045, registrado como costo nuestro: **no consume creaciones** (F8).
- **Un recorte sin aprobar nunca entra en una pieza.**
- **Pantalla de aprobación — texto propuesto, pendiente de UX:** título **«Revisa tu producto
  recortado»**; imágenes con **«Tu foto»** y **«Recortado»**; texto **«Compara las dos. Si tu
  producto cambió o quedó algo del fondo, no uses el recorte.»**; botones **«Usar este recorte»** y **«Probar de
  otra forma»**. Respaldo: **«Probemos recortando tu foto tal como es. El borde puede quedar menos
  fino.»** con **«Usar este recorte»** y **«Usar mi foto completa»**. Mientras se hace: **«Estamos
  recortando tu producto. Tarda menos de un minuto.»** Si nada sirve: **«No pudimos recortar esta
  foto. Usaremos tu foto completa dentro del círculo de tu marca.»** En el producto pendiente:
  **«Recorte por revisar»**.
- Se cierra cuando m-25192168 confirmó la regla de clave y sombras.

**m-25192168 — Confirmar la regla de clave y sombras (nueva).** ~10 fotos reales que no estén en
RECORTE-002/003, reglas escritas antes, tope US$1; por foto: clave, segundo intento, `halo`, sombra o
borde de la clave, producto cambiado. Documentada como RECORTE-004 en `pruebas.md` con veredicto.

**m-25042552 — Con el logo y una foto, las propuestas se disparan solas.** El mínimo es **el logo y
una foto limpia de un producto** (F3 enmendada el 2026-12-22; antes, solo el logo). La primera vez que
la marca tiene las dos cosas (logo subido o aceptado desde su red, m-25195038) se encola una sola
ronda automática y gratis (`request_key = hash(brand_id, 'auto_first')`). Sin logo, en «Tu marca»:
**«Para mostrarte cómo se vería tu marca, falta: tu logo.»** con **«Subir logo»** (pendiente de UX); el negocio no queda
bloqueado. Sin productos, las muestras usan la foto de Instagram o TikTok que cumpla F3; **si no hay ninguna, se
le pide una al dueño** y no se encola nada pagado *(nuestro)* (texto pendiente de UX); tampoco queda bloqueado. Corre
también para negocios existentes *(nuestro, de F9)*. Nunca en el Alta. **Evidencia** `[V]` SISVIS-002: con solo el nombre no sale nada
publicable; con logo + 1 producto con foto y precio, sí.

**m-25042555 — Propuestas de la IA.** Claude Opus 5.5 (F7; *(nuestro)* esfuerzo `high`; esquema v1) propone N
versiones `ai_proposal` a partir del logo, sus colores, el rubro y los productos o, sin catálogo, las fotos de sus redes que
cumplan la regla de F3 ([ADR 52, «Enmienda a F3»](adr-52-estilo-de-marca-versionado.md#enmienda-a-f3-2026-12-22)); cada candidata
pasa el validador y el control de render antes de guardarse; ronda idempotente en `creative_jobs`
con guardia dura de US$0,50 por ronda (F7); cuatro propuestas; primera ronda y dos más gratis, después 1 creación por ronda (F5, F6). **Las favoritas sobreviven a una tanda nueva:** pedir
otra ronda nunca borra ni oculta una propuesta marcada (test). Costo y tiempo por ronda medidos y
registrados. **Evidencia** `[V]`: SISVIS-002, US$0,13–0,56 por ronda de tres, 1–2 minutos; Opus 5.5 ≈
Fable 5.2 con ~3,5× menos costo. **Evidencia de la clienta** `[V]` (dueña de Polette, reenviado por el
fundador el 2026-11-26): «Elegiría la primera opción, la morada, pero pediría que me regenere más
opciones antes de continuar, y así asegurarme de elegir la primera.»

**m-25195545 — Medición con fotos de las redes (nueva, F3).** 3–4 negocios reales con logo y redes
públicas, sin catálogo; Opus 5.5, cuatro propuestas, guardia de US$0,50; reglas escritas antes;
documentada como SISVIS-003. **Hecha el 2026-12-22** con tres negocios: 1 de 3 aprobó, US$0,74. El
fundador decidió la regla de F3; **todavía no ha juzgado cuáles de las 12 propuestas publicaría**.

**m-25195547 — Elegir el estilo antes de crear (nueva, F4).** Como dueña de la heladería, quiero elegir
cómo se ve mi marca antes de crear, para que todo salga de la misma familia desde la primera
publicación. Con propuestas listas y sin estilo activo, «Imagen», «Carrusel», «Historia» o una
plantilla llevan a «¿Cómo se vería tu marca?» con **«Antes de crear, elige cómo se verá tu marca.»**
y **«Elegir mi estilo»** (pendiente de UX); al elegir vuelve a lo que iba a crear. Guiones, videos y
subir a la Galería nunca se bloquean; sin propuestas (sin logo o sin una foto limpia) crea con los 7 diseños y ve qué le
falta *(límites nuestros, no objetados)*. El bloqueo se aplica también en el servidor.

**m-25042557 — «¿Cómo se vería tu marca?».** Pantalla con título **«¿Cómo se vería tu marca?»**,
subtítulo **«Preparamos estas opciones con tu logo, tus colores y tus fotos. Elige la que más
se parezca a tu negocio.»** Cada propuesta se ve sobre el contenido real del dueño: su producto
estrella con su precio, su horario y una historia (si falta un dato, se omite esa muestra, no se
inventa). Botones **«Elegir esta»**, **«Me gusta esta»** (marca favorita) y **«Ver otras
opciones»**. **Las favoritas sobreviven a una tanda nueva:** al pedir más, las marcadas siguen a
la vista, llegan cuatro nuevas y las no marcadas salen de la pantalla pero quedan guardadas (parte de la opción que eligió, F5), con el aviso **«Guardamos tu favorita. La vas a ver junto a las nuevas
opciones.»** (pendiente de UX; favoritas a la vista confirmadas por el fundador, F5). Mientras se generan: **«Estamos preparando tus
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
`spike/m-25042530-sistema-visual-marca`,
retirada de GitHub el 2026-12-24; el fundador guarda una copia privada)** `[V]`:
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
Costo y tiempo del juego de propuestas quedan medidos (tope firmado el 2026-12-01: US$0,50 por ronda, F7).

**Se para:**
- Si falla la Fase 3 pero no Bianki: la Fase 3 se aparca; los estilos se cargan a mano por el
  equipo para cada negocio (como Bianki) y se reabre cuando una nueva prueba pase el criterio.
- Si falla Bianki (no se reproduce en Remotion): se para la épica, se vuelve a la Fase 3 de
  m-25017272 con los 7 diseños (el arreglo de «foto reducida», m-25042572, quedó cerrado sin construir por F11 en cualquier
  caso).

## Preguntas abiertas para el fundador

Estado al 2026-12-01. **Respondidas por el fundador:** 1, 2, 3, 4, 5, 7, 8, 9, 10 de la épica y A, B,
C, D, E de ADR 52 (tabla «Decisiones del fundador (2026-12-01)» arriba; la 4 el 2026-11-30 y
2026-12-01). **La 6** no la respondió él: *(nuestro)* se cierra con nuestra lectura de ADR 52 §2.7.
Quedan abiertas:

1. ~~**Tope de gasto para medir propuestas con fotos de las redes** (m-25195545).~~ **Resuelta el
   2026-12-22:** medida (SISVIS-003) y F3 enmendada. Queda que el fundador diga cuáles de las 12
   propuestas publicaría.
2. **Facebook como red de origen** para el logo y las fotos (m-25195038, m-25195545): hoy queda fuera
   por nuestra lectura de «Instagram o TikTok», no por una respuesta directa.
3. **Nombre para el cliente** del «estilo de tu marca»: lo decide UX (no es del fundador, pero sigue
   pendiente en todas las pantallas).

## Fuera de alcance

- Editor libre para mover elementos a mano.
- Video: las capas de video y los efectos (m-25026581) siguen su épica; usarán los tokens del
  sistema más adelante.
- Publicar destacados por API (lo decide m-25017301).
- Generar el estilo en el Alta (decisión S2).
- Arreglar la «foto reducida» de los 7 diseños (F11).
- Un modelo propio en el servidor, un servidor más grande o un proveedor nuevo para el recorte
  (rechazados por el fundador el 2026-11-30).
- Compartir un estilo entre marcas o negocios (ADR 43: cada marca tiene el suyo).
- Cambiar precios o planes.
