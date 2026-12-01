# Fuentes nuevas de «Mostrar a la IA»: notas para la firma final (m-25143472)

ux-designer. Primera versión 2026-11-30; esta versión trae las respuestas de Deivid del
2026-11-30 a las nueve preguntas. Mockups en esta carpeta: abrir `index.html` con doble clic.
Parten de los mockups firmados de las pistas de referencias (`docs/mockups/referencias/`,
m-25142725) y de `docs/design-system.md` §5.10 y §5.10.1, con sus mismas clases
(`../referencias/editor-unico.css` y `../referencias/referencias.css`, compartidos; `mock.js` copiado con agregados). Lo nuevo está en
`fuentes.css` y en unos agregados a `mock.js`: los íconos, la marca de un bloque de Inspiración
o Pinterest y la etiqueta de origen. `mock.js` escapa todo texto que lee de la página. No hay
código de la app ni colores nuevos.

> **No los abrí en un navegador** (la regla de este encargo). Revisé que el JS compila
> (`node --check`), que cada especificación JSON se lee y que el HTML cierra bien. Falta mirarlos.

## 1. Qué se ve

| # | Pantalla | Archivo |
|---|---|---|
| 1 | La pestaña «Referencia»: Foto (seis fuentes, dos fotos elegidas), Video (cinco, sin Pinterest), Audio (tu dispositivo y el sonido de tus publicaciones), y las tres formas comparadas (A firmada) | `01-pestana-referencia.html` |
| 2 | El selector de cada fuente, eligiendo varias: Publicaciones con un carrusel abierto, Galería, Inspiración con el crédito de Pixabay, Pinterest conectado y sin conectar, **al tope** («Llegaste a 9 fotos…») y **Audio sin videos creados** | `02-selectores.html` |
| 3 | «Pasar a referencias»: antes, después con su línea viva, y sin partes con IA | `03-pasar-a-referencias.html` |
| 4 | El aviso `reference_not_for_video` en foto y en video, y su tabla de textos | `04-aviso-solo-ia.html` |
| 5 | «Agregar → Foto o video»: la caja que lleva a «Mostrar a la IA», y «Pasar a referencias» en lo que ya estaba elegido, con el `NOT_IN_VIDEO` nuevo | `05-agregar-foto-o-video.html` |
| 6 | **Nueva:** tres fotos agregadas de una vez caen una debajo de otra, más un audio de una publicación | `06-varias-en-la-pista.html` |

Qué cambió desde la primera versión: la selección múltiple en las pantallas 1, 2 y 6, Audio
con «De tus publicaciones» (1 C y 2 G), el carrusel con varias fotos (2 A), el aviso del tope
(2 F), la pantalla 5 sin las opciones B y C y con la variante de la pregunta 7, y la pantalla 6.

## 2. Decisiones (firmadas y mías)

1. **Una lista que se abre de a una** (firmada, pregunta 1). Filas de 56 px con nombre y una
   línea de para qué sirve; solo una abierta. Es `rx.accordion` (`type="single"`), que ya usa
   Pinterest; el kit todavía no lo viste (deuda §9.3), así que hay que darle el material de
   control. Inspiración y Pinterest llevan su ícono en iris.
2. **Orden:** De tus productos · De tu dispositivo · De tus publicaciones · De tu Galería ·
   Inspiración gratis · De Pinterest.
3. **Cada tipo muestra solo sus fuentes; las otras desaparecen:**
   - **Foto:** las seis.
   - **Video:** cinco, sin Pinterest (`PINTEREST_IMAGE_TARGETS`: hoy solo imágenes). «De tus
     productos» solo si algún producto tiene video.
   - **Audio:** «De tu dispositivo» y «De tus publicaciones», que es el sonido de cada video creado
     en Qualify (firmada, pregunta 3).
   Si la fuente abierta no existe en el tipo nuevo, se abre la primera. Una fuente vacía no se
   esconde: al abrirla dice qué hacer.
4. **Se abre sola** la última fuente usada en la sesión; la primera vez, «De tus productos» (o
   «De tu dispositivo» sin catálogo).
5. **Varias a la vez, hasta el tope** (firmada, pregunta 2; **cambia lo firmado en
   m-25142725**, que elegía una):
   - Cada elegida lleva su **número** (el disco de `choice_card_number`, §5.9) y
     `aria-pressed="true"`. Su nombre accesible termina en «…, elegida, número 2». En Audio,
     cada fila es una casilla (`role="checkbox"`) con su número.
   - **El pie** dice qué se eligió y cuánto cabe, en una línea que el lector de pantalla lee
     sola (`role="status"`, `aria-live="polite"`): «2 fotos elegidas. Caben 5 más en la parte con
     IA 1.» Debajo, el botón: «Agregar» apagado si no hay ninguna, «Agregar esta foto» si hay una,
     «Agregar N fotos» si hay varias (igual con videos y audios).
   - **El tope** es el del modelo activo (`reference_caps`; hoy Seedance: 9 fotos, 3 videos, 3
     audios) **menos lo que ya está debajo de esa parte**. Por ejemplo, las 2 fotos de Combo
     Vecino dejan lugar para 7. La pantalla nunca escribe el número fijo.
   - **Al llegar al tope**, arriba de la grilla y en ámbar: «Llegaste a 9 fotos, el máximo para
     la parte con IA 1. Para cambiar una, toca una elegida y suéltala.» Las no elegidas quedan
     apagadas (`aria-disabled`). Si la parte ya estaba llena al abrir, vale el texto firmado:
     «La parte con IA 1 ya tiene 9 fotos, lo más que usa la IA. Quita una para agregar otra.»
   - Lo elegido **se guarda al pasar de una fuente a otra**: se pueden juntar fotos de tus
     productos y de Inspiración y agregarlas de una vez. Cambiar de tipo suelta lo elegido y lo
     avisa: «Soltamos las 2 fotos que habías elegido.»
   - **En la pista**, cada una es su propio bloque, con el largo de la parte con IA del
     cabezal. Se apilan una debajo de otra en la primera fila libre (reglas de filas firmadas) y
     en el orden de sus números. La línea viva: «Agregaste 3 fotos de referencia a la parte con
     IA 1.» Con una sola, el texto firmado: «Agregaste una foto de referencia a la parte con IA
     1.» (pantalla 6).
6. **Audio «De tus publicaciones»** (firmada, pregunta 3). Cada fila tiene el cuadro del video
   con ▶ («Escuchar el sonido de …», `aria-pressed`; suena un solo sonido a la vez), el nombre,
   la duración y una casilla. Escuchar y elegir son botones separados. Un video sin sonido se ve
   apagado con «Sin sonido». Estado vacío: «Aún no tienes videos creados en Qualify.» + «Cuando
   crees uno con sonido, aparece aquí para que la IA lo siga. Mientras, puedes subir un audio
   desde tu dispositivo.» Si hay videos pero ninguno tiene sonido: «Tus videos creados no tienen
   sonido. Sube un audio desde tu dispositivo.»
7. **Carrusel** (firmada, pregunta 4): se abre debajo y se eligen sus fotos, una o varias; cada
   una cuenta para el tope por separado.
8. **Cada selector es el que ya existe en el Clip** (`_PICKER_TABS`), con sus textos de hoy
   (búsqueda de Inspiración, «no encontramos…», tableros de Pinterest y su aviso sin conectar
   palabra por palabra).
9. **Inspiración y Pinterest dicen que son solo para la IA en dos lugares:** la línea de su fila
   y una vez bajo el botón del pie («Solo para guiar a la IA: no van dentro de tu video.»). El
   crédito de Pixabay va siempre bajo los resultados.
10. **Etiquetas de origen** (firmada, pregunta 8): solo «De Inspiración» y «De Pinterest» (iris),
    además de «De tu producto». El panel de esas referencias no tiene «Usar también en el video»
    y dice por qué.
11. **«Pasar a referencias»** (firmada, pregunta 5): mueve el bloque, no lo copia. Cae debajo de
    la parte con IA más cercana, con su mismo largo. El bloque en «Fotos y videos» lleva borde
    ámbar y la palabra de su fuente, y «Siguiente» queda apagado con un motivo corto. Sin partes
    con IA no se ofrece. **Para el desarrollo:** hoy la línea no dibuja esos bloques
    (`editor_shown` salta `_NOT_OWN`, `Qualify/clip_editor_vm.py:737`); el servidor sí los rechaza
    (`not_for_video_problems`).
12. **«Foto o video»** (firmada, pregunta 6): Inspiración y Pinterest no se ofrecen cuando hay
    fotos o videos tuyos. Con partes con IA, una caja al final lleva a «Mostrar a la IA» en
    «Foto», con «Inspiración gratis» abierta.
13. **Lo que ya estaba elegido en «¿Con qué lo armamos?»** (firmada, pregunta 7): con partes con
    IA, además de la ✕, «Pasar a referencias», y `NOT_IN_VIDEO` cambia su texto. Sin partes con
    IA queda como hoy.
14. **El aviso `reference_not_for_video`** (firmada, pregunta 9) nombra el bloque, la pista y la
    fuente. Va en una tarjeta bajo la línea y corto en el pie. El texto del servidor queda de
    respaldo.

## 3. Textos nuevos (al día)

Ninguno usa «bloque», «timeline», «track» ni «capa».

> **Cambio de Deivid tras la prueba en vivo (2026-11-30):** «De tu teléfono» pasa a ser
> **«De tu dispositivo»**, porque la app no siempre se usa desde un celular. Igual en los
> textos hermanos: «Sube una/uno desde tu dispositivo», «Los audios se suben desde tu
> dispositivo…» y «Sube el video original desde tu dispositivo.» del Clip. «Sube fotos que
> tengas a mano» queda igual. Las tablas de abajo ya lo dicen así.

**Pestaña «Referencia»**

| Dónde | Texto |
|---|---|
| Caja de arriba (varias) | Van debajo de la **parte con IA {n}**, donde está el cabezal, y duran lo mismo. La IA las mira para hacer esa parte; no salen en tu video. |
| Rótulo de la lista | ¿De dónde? |
| De tus productos | Foto: Las fotos de tu catálogo · Video: Los videos de tu catálogo |
| De tu dispositivo | Foto: Sube fotos que tengas a mano · Video: Sube videos de 2 a 15 s · Audio: Sube una música o un sonido |
| De tus publicaciones | Foto: Lo que ya creaste en Qualify · Video: Los videos que ya creaste en Qualify · Audio: El sonido de los videos que ya creaste |
| De tu Galería | Foto: Las fotos de tu negocio que guardaste · Video: Los videos de tu negocio que guardaste |
| Inspiración gratis | Foto: Fotos gratis, sin personas. Solo para guiar a la IA · Video: Videos gratis de hasta 15 s. Solo para guiar a la IA |
| De Pinterest | Foto: Las ideas de tus tableros. Solo para guiar a la IA |
| Línea del pie, nada elegido | Elige una o varias. Caben {m} {fotos \| videos \| audios} más en la parte con IA {n}. |
| Línea del pie, con elegidas | {1 foto elegida \| N fotos elegidas}. Caben {m} más en la parte con IA {n}. / Ya no caben más en esta parte. (videos y audios: «elegido/elegidos») |
| Botón del pie | Agregar (apagado) · Agregar esta foto / este video / este audio · Agregar N fotos / videos / audios |
| Bajo el botón, Inspiración o Pinterest | Solo para guiar a la IA: no van dentro de tu video. |
| Al tope (nuevo) | Llegaste a {cap} {fotos \| videos \| audios}, el máximo para la parte con IA {n}. Para cambiar una, toca una elegida y suéltala. (videos y audios: «…cambiar uno, toca uno elegido y suéltalo.») |
| Ya llena al abrir (firmado) | La parte con IA {n} ya tiene {cap} fotos, lo más que usa la IA. Quita una para agregar otra. |
| Al cambiar de tipo | Soltamos {las 2 fotos \| la foto} que habías elegido. |
| Nombre accesible de una elegida | {nombre}, elegida, número {k} |

**Selectores**

| Dónde | Texto |
|---|---|
| Publicaciones (Foto) | Solo las que tienen fotos. Los videos están en «Video». · vacío: Aún no tienes publicaciones con fotos. Crea una y vuelve aquí. |
| Carrusel abierto | {nombre} · carrusel de {n} fotos · Toca las que quieras. Cada foto cuenta por separado. |
| Publicaciones (Video) | La IA mira videos de 2 a 15 s. Los más largos se ven apagados: córtalos primero en tu video. |
| Publicaciones (Audio) | Escucha antes de elegir. La IA sigue su música o su voz; las imágenes no se usan. · fila: {título} · {0:12} · Con sonido / Sonando… / Sin sonido · botón: Escuchar el sonido de {título} / Pausar el sonido de {título} |
| Audio vacío | Aún no tienes videos creados en Qualify. · Cuando crees uno con sonido, aparece aquí para que la IA lo siga. Mientras, puedes subir un audio desde tu dispositivo. · sin sonido: Tus videos creados no tienen sonido. Sube un audio desde tu dispositivo. |
| Ya usada | Ya está |
| Galería vacía | Tu Galería está vacía. Guarda fotos de tu negocio para usarlas aquí. · Ir a tu Galería |
| Inspiración | ¿Qué buscas? · Ej.: shawarma, mesa servida, cocina · Buscar · Si lo dejas vacío, buscamos con las palabras de tu marca. Solo fotos sin personas. · Con las palabras de tu marca: «…» · Ver más fotos · Fotos gratis de Pixabay / Videos gratis de Pixabay |
| Pinterest | Los textos de hoy (`Qualify/pinterest_ui.py`), sin cambios |

**Pistas, paneles y línea viva**

| Dónde | Texto |
|---|---|
| Etiquetas | De Inspiración · De Pinterest |
| Panel de esa referencia | Es de {Inspiración \| Pinterest}: solo sirve para guiar a la IA, por eso no puede ir en tu video. |
| Panel del bloque en el video | Esta foto es de {fuente}: solo sirve para guiar a la IA y no puede ir dentro de tu video. · Pasar a referencias · La quita de tu video y la pone en «Fotos de referencia», debajo de la parte con IA {n}. Gratis. |
| Ese panel, sin partes con IA | Esta foto es de {fuente}: solo sirve para guiar a la IA y no puede ir dentro de tu video. Quítala o cámbiala por una foto tuya. · Para que la IA la mire, primero agrega una parte con IA. |
| Línea viva, pasar | Pasamos la foto {n} a «Fotos de referencia», debajo de la parte con IA {m}. Ya no está en tu video: lo que venía después se corrió {s} s. |
| Línea viva, varias | Agregaste {N} {fotos \| videos \| audios} de referencia a la parte con IA {n}. |

**Aviso `reference_not_for_video`**

| Caso | Tarjeta bajo la línea | Pie |
|---|---|---|
| Foto, con partes con IA | La foto {n} de «Fotos y videos» es de {Inspiración \| Pinterest}: solo sirve para guiar a la IA y no puede ir dentro de tu video. Pásala a «Fotos de referencia» o cámbiala por una foto tuya. | La foto {n} es de {fuente} y no puede ir en tu video. |
| Video, con partes con IA | El video {n} de «Fotos y videos» es de Inspiración: solo sirve para guiar a la IA y no puede ir dentro de tu video. Pásalo a «Videos de referencia» o cámbialo por un video tuyo. | El video {n} es de Inspiración y no puede ir en tu video. |
| Foto, sin partes con IA | La foto {n} es de {fuente}: solo sirve para guiar a la IA y no puede ir dentro de tu video. Quítala o cámbiala por una foto tuya. | (igual) |
| Video, sin partes con IA | El video {n} es de Inspiración: solo sirve para guiar a la IA y no puede ir dentro de tu video. Quítalo o cámbialo por un video tuyo. | (igual) |
| Respaldo | Texto base del servidor, tal cual. | — |

Botones de la tarjeta: «Pasar a referencias» · «Ver la foto {n}» / «Ver el video {n}».

**«Agregar → Foto o video» y `NOT_IN_VIDEO`**

| Dónde | Texto |
|---|---|
| Caja final (con partes con IA) | ¿Buscas fotos de Inspiración o de Pinterest? Son solo para guiar a la IA: agrégalas en «Mostrar a la IA». · Ir a «Mostrar a la IA» |
| Miniatura ya elegida | Inspiración: solo para la IA · Pasar a referencias |
| `NOT_IN_VIDEO`, con partes con IA (nuevo) | Tu video se arma solo con tus fotos y videos. En «Agregar», pasa las fotos y videos de Inspiración o Pinterest a «Mostrar a la IA» o quítalas, y quita la música, para poder crearlo. |
| `NOT_IN_VIDEO`, sin partes con IA (hoy, sin cambios) | Tu video se arma solo con tus fotos y videos. En «Agregar», quita las fotos y videos de Inspiración o Pinterest y la música para poder crearlo. |

## 4. Preguntas para Deivid: todas firmadas

1. **¿Cómo se ven las seis fuentes?** — **Firmado por Deivid: A (2026-11-30).** Una lista que se
   abre de a una.
2. **¿Una por vez o varias?** — **Firmado por Deivid: B (2026-11-30).** Varias, hasta el tope del
   modelo, descontando lo que ya está en las pistas. Cambia lo firmado en m-25142725.
3. **En «Audio», ¿el sonido de un video ya creado?** — **Firmado por Deivid: B (2026-11-30).**
   Sí: «De tus publicaciones» en Audio, con miniatura, duración, «Escuchar» y estado vacío.
4. **¿Cómo entra un carrusel?** — **Firmado por Deivid: A (2026-11-30).** Se abre y se eligen
   sus fotos, una o varias; cada una cuenta para el tope.
5. **«Pasar a referencias», ¿dónde cae?** — **Firmado por Deivid: A (2026-11-30).** Debajo de la
   parte con IA más cercana, con su mismo largo.
6. **«Foto o video» con partes con IA** — **Firmado por Deivid: A (2026-11-30).** No se ofrecen;
   la caja final lleva a «Mostrar a la IA», abierto en «Inspiración gratis».
7. **Las miniaturas de «¿Con qué lo armamos?»** — **Firmado por Deivid: A (2026-11-30).**
   «Pasar a referencias» además de la ✕, y el texto nuevo de `NOT_IN_VIDEO`.
8. **Etiquetas de origen** — **Firmado por Deivid: A (2026-11-30).** Solo «De Inspiración» y «De
   Pinterest», además de «De tu producto».
9. **Texto del aviso `reference_not_for_video`** — **Firmado por Deivid: A (2026-11-30).** Uno
   para foto y otro para video, que nombran el bloque, la pista y la fuente.

No quedan preguntas abiertas de diseño. Lo que queda abierto es del servidor (§6).

## 5. Qué necesita reflex-ui-engineer

- **Pestaña «Referencia»** (`clip_editor_view.py`, el `drawer` de «Agregar»):
  - la lista de fuentes con `rx.accordion` (`type="single"`, `collapsible`) y el material de
    control, con encabezados de ≥ 56 px que son `<button>` con `aria-expanded`/`aria-controls`;
  - las fuentes por tipo según §2.3, y la última usada abierta.
- **Selección múltiple:**
  - lo elegido es una lista ordenada por tipo, que se mantiene al cambiar de fuente y se suelta
    (con aviso) al cambiar de tipo;
  - el número va con `choice_card_number`; las elegidas llevan `aria-pressed`, y en Audio cada
    fila es `role="checkbox"`;
  - el lugar libre es `reference_caps()` del modelo activo (`clip_refs_vm.py:373`) menos lo que
    ya está debajo de la parte, contando una sola vez la misma clave (como
    `plan_references`);
  - la línea del pie lleva `role="status"`, y el aviso del tope y las no elegidas quedan con
    `aria-disabled`;
  - al agregar, un bloque por elegida, con el largo de la parte, en la primera fila libre y en
    el orden de sus números.
- **Selectores:** reusar `_clip_pieces_tab` (con apertura del carrusel y varias fotos),
  `gallery_tab`, `_inspiration_search` (foto y video) y `pinterest_picker` con su
  `_connect_hint`, cada uno con un `target` de referencias que lleve el tipo y la parte del
  cabezal. Audio de publicaciones: una lista nueva hecha con primitivas que ya existen (el ▶ de
  `clip_player` con `small=True` para escuchar, y una casilla para elegir).
- **Origen en la pantalla:** `clip_refs_vm.py:22` hoy solo conoce `"owner"|"product"`. Hay que
  sumar `piece`, `gallery`, `stock` y `pinterest`, con su `source_id`.
- **Pistas:** la etiqueta «De Inspiración» / «De Pinterest»; el panel de esas referencias sin
  «Usar también en el video».
- **«Fotos y videos»:** marca ámbar y «Pasar a referencias» (mover; cae bajo la parte con IA más
  cercana con su largo); sin partes con IA, solo la línea. «Siguiente» apagado con el motivo.
- **Aviso:** mapear `reference_not_for_video` (`segments[j].key`) al bloque j con los textos de
  §3. También `NOT_IN_VIDEO` en `clip_editor_vm.py`, con su variante con partes con IA, y
  «Pasar a referencias» en las miniaturas de `_clip_editor_media`.
- **«Foto o video»:** la caja final con partes con IA. Su botón abre la pestaña «Referencia» en
  «Foto», con «Inspiración gratis» abierta.
- Todo detrás de `QUALIFY_CLIP_AI_PARTS`.

## 6. Qué necesita el servidor

Verificado leyendo `origin/main` el 2026-11-30 con `git show`. Cada punto dice lo que existe,
con archivo y línea, y lo que falta. Las rutas de `schemas.py` son
`packages/creative/src/qualify_creative/schemas.py`; las de `ai_parts.py`,
`packages/api/src/qualify_api/creative/video_pipeline/ai_parts.py`.

### (a) El sonido de los videos creados (pregunta 3)

**Dónde vive hoy el video de una pieza**

- Es una fila de la tabla **`image_assets`** (`packages/api/src/qualify_api/creative/models.py:626`
  `class ImageAsset`, `:630` `__tablename__`), unida a `content_drafts` por `draft_id`. Usa
  estas columnas:
  - `object_key` (`:658`), la clave en R2;
  - `media_type = 'video'` (`:672`);
  - `position` (`:673`), el lugar del archivo en la pieza;
  - `params` (`:669`), cuyo `params["thumbnail_key"]` es el cuadro de portada (lo lee
    `packages/api/src/qualify_api/creative/pieces.py:68-70`).
- Clave en R2: `t/{tenant}/generated/{draft_id}/…`. Es la raíz de las piezas
  (`packages/shared/src/qualify_shared/objects/gate.py:152-155`, `PURGEABLE_ROOTS =
  ("generated/",)`).
- Listado: `DbPieceFiles.files` (`pieces.py:85`, `:108`) excluye las piezas purgadas
  (`media_purged_at`), las partes de un video por partes y los borradores pendientes. La pantalla
  lo lee por `brand_pieces` (`Qualify/creative_provider.py:873`), que da `key`, `media_type`,
  `kind`, `label`, `view` (la portada), `piece` (el id de la pieza) y `position`.
- **Falta:** ni `PieceFile` ni `brand_pieces` dicen **si el video tiene sonido** ni **cuánto
  dura**. `image_assets` no tiene esas columnas; las tiene la Galería (`has_audio`,
  `packages/api/src/qualify_api/catalog/business_media_models.py:58`), no las piezas.

**¿Ya hay algo que saque el audio?**

- **No.** Nada escribe un archivo de audio a partir de un video:
  - `packages/render` no tiene audio (ni `.wav`, ni `.mp3`, ni `-vn`);
  - en `creative` no hay extracción; `qualify_creative/seasonal/video.py:129` usa `-an`, que
    quita el sonido, no lo extrae.
- Lo que sí existe y sirve de base:
  - `packages/creative/src/qualify_creative/video/sound.py:72` `has_audio(path)`, que dice si
    un archivo tiene sonido;
  - `:95` `window_chunks`, que da el sonido de una ventana a 48 kHz estéreo;
  - `:181` `write_wav_window`, que escribe un WAV PCM de 16 bits a 48 kHz estéreo. Todo con
    PyAV y numpy, en local.
  - La Galería ya detecta el sonido con ffprobe (`qualify_creative/video/business.py:171`).
- WAV y MP3 son los tipos que aceptan las referencias de audio (`ai_parts.py:88`
  `GUIDE_AUDIO_SUFFIXES = (".mp3", ".wav")`, `:432-436` `REFERENCE_SUFFIXES`). Un WAV hecho con
  `write_wav_window` ya pasa `reference_type`.

**Qué tiene que dar el servidor a la pantalla (propuesta; nada de esto existe)**

1. **Listar los sonidos de las piezas:**
   - extender `brand_pieces` / `PieceFile` con `has_audio` y `duration_s` para los videos;
   - o una función nueva, `piece_sounds(tenant_id, brand_id)`, que devuelva por video de pieza
     `{piece, asset_key, label, view, duration_s, has_audio}`.
   - Saber `has_audio` y `duration_s` exige leer el archivo (ffprobe o PyAV). Conviene medirlo
     una vez y guardarlo, por ejemplo en `image_assets.params`, y no cada vez que se abre la
     pestaña.
2. **Crear la clave de audio propia:**
   - una acción que, dada la clave del video de una pieza del negocio (validada con
     `DbPieceFiles.file`, `pieces.py:86`, que ya comprueba que es de esta marca), saque el
     sonido con `write_wav_window` y lo guarde con una **clave determinista** derivada del
     `ImageAsset`. Así, pedirla dos veces no lo duplica (idempotencia);
   - la acción devuelve la clave del `.wav`;
   - corre fuera del hilo de la pantalla (como la Galería, `heavy_media`) o en el
     `creative-worker`.
   - **Decisión pendiente, de quailify-deivid o del arquitecto:** dónde vive esa clave.
     - Bajo `t/{tenant}/generated/{draft_id}/…` entra en la purga de la pieza, pero el bucket de
       producción tiene un bloqueo en `t/` que no deja borrar ni sobrescribir (`gate.py:585-598`,
       por eso los cortes del reel se fueron a `reel-windows/`).
     - Si va fuera de `t/`, hay que confirmar que `parse_tenant_key`/`owned_by` la aceptan:
       `reference_problems` (`ai_parts.py:809-813`) da `malformed_key`/`foreign_key` si no.
3. **La referencia queda así:** `ClipReference(kind="audio", key=<clave .wav>, origin="piece",
   source_id=<id de la pieza>)`.

**¿`origin="piece"` acepta audio hoy?**

- **No.** En `schemas.py:1521-1528`, `REFERENCE_ORIGIN_KINDS` da `"owner": {"photo","video",
  "audio"}` y `"piece": {"photo","video"}`. El validador `ClipReference._coherent`
  (`schemas.py:1578-1579`) rechaza `kind="audio"` con `origin="piece"`: «a reference of origin
  piece cannot be a audio».
- **Regla que cambia:** `"piece": frozenset({"photo", "video", "audio"})`, y se actualiza el
  comentario de `schemas.py:1520` («audio is only the owner's»).
- `piece` ya exige `source_id` (`_SOURCE_REQUIRED`, `schemas.py:1518`), así que el id de la
  pieza queda como procedencia sin cambiar nada más.
- No hay migración: `clip_references` vive en el brief.

**¿Cuesta algo?**

- No hay llamadas pagadas. La extracción es local: PyAV/ffmpeg en el servidor o en el
  `creative-worker`. Gratis en dinero; cuesta CPU y espacio.
- Un WAV de 15 s a 48 kHz estéreo de 16 bits pesa unos 2,9 MB.
- Si importa el espacio en R2, un MP3 pesa menos. Eso pide un codificador MP3, que hoy no está
  en el código (hoy solo hay AAC en `sound.AacWriter` y WAV), así que hay que confirmar que el
  ffmpeg de la imagen lo trae.
- **Sin verificar:** el código no dice cuánto puede durar un audio de referencia para Seedance.
  No lo invento; si hay un límite, la pantalla debe avisar en los sonidos más largos.

### (b) El carrusel (pregunta 4)

- **Cada foto ya tiene su clave propia.** Cada diapositiva es su propia fila de `image_assets`,
  con su `object_key` y su `position` (`models.py:658`, `:673`). `brand_pieces` da una fila por
  archivo con `key`, `piece` y `position` (`creative_provider.py:873` y siguientes; `piece_kind`
  `:865` marca `gallery` cuando la pieza tiene dos o más archivos).
- **`origin="piece"` + `source_id=<id de la pieza>` + `key=<clave de esa foto>` alcanza.** La
  clave identifica la diapositiva, y su lugar se recupera con `DbPieceFiles.file(object_key=…)`
  (`pieces.py:86`, devuelve `position`).
- No hace falta un índice nuevo en `ClipReference`. Si se quiere la procedencia exacta sin
  releer, se puede escribir `source_id` como `"{piece}#{position}"`: `source_id` es texto libre
  de hasta 500 caracteres (`schemas.py:1564`). No lo recomiendo, porque la posición cambia si la
  pieza se rehace; la clave no.
- El servidor no comprueba que `source_id` y `key` sean de la misma pieza (`piece` solo se usa
  como procedencia). La propiedad de la clave sí se comprueba (`foreign_key`).
- **Falta:** nada en el servidor. Es trabajo de la pantalla (abrir el carrusel y elegir).

### (c) La selección múltiple (pregunta 2)

- **El servidor ya valida el tope por modelo**, al crear o rehacer:
  - `validate_brief_recipe` → `recipe.py:345-353` → `reference_problems` (`ai_parts.py:759`) →
    `plan_references` (`ai_parts.py:638`);
  - si una parte pasa `reference_caps` del modelo (`ai_parts.py:511`, tabla en
    `packages/creative/src/qualify_creative/reference_caps.py`, Seedance 9/3/3), da
    `too_many_references` (`ai_parts.py:686-693`), uno por tipo, sin recortar;
  - la misma clave del mismo tipo bajo una parte cuenta una sola vez;
  - se llama desde `clip_ai_parts.py:967` y `clip_ai_part_actions.py:938`.
- Hay además un tope total de **40 referencias** por Clip (`schemas.py:1506`
  `CLIP_REFERENCES_MAX`, `clip_references` `:2152`), que valida el esquema.
- **No valida al guardar el borrador:** se comprueba solo al crear o rehacer. Por eso el tope
  **mientras se elige** es de la pantalla: `clip_refs_vm.py:161` y `:373-376`, que ya leen
  `reference_caps` del modelo activo.
- **Falta:** nada en el servidor. Con varias a la vez solo cambia la pantalla.

**En una línea, para quailify-deivid:** el carrusel y la selección múltiple no piden nada del
servidor. El audio de las piezas pide cinco cosas:
1. sumar `"audio"` a `REFERENCE_ORIGIN_KINDS["piece"]`;
2. una lectura de `has_audio` y `duration_s` de los videos de las piezas;
3. una acción idempotente que saque el sonido a un `.wav` con `sound.write_wav_window`;
4. decidir dónde vive esa clave, por el bloqueo de `t/` en producción;
5. confirmar si hay un límite de duración para el audio de Seedance.
