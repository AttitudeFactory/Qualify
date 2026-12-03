# Guía en la vista previa de las partes con IA sin crear — notas (m-25188444)

Propuesta de ux-designer, 2026-11-30. **Firmada por Deivid el 2026-11-30**: respondió las 6
preguntas (§4); P5 con un cambio suyo. Mockups en esta carpeta (`index.html` y pantallas
`01`–`05`, cada una a 375 px y en escritorio; rutas relativas; `editor-unico.css` y `mock.js` se cargan de `../editor-unico/`, idénticos). Base: los
mockups firmados de `origin/main:docs/mockups/editor-unico/` (copia fiel de `editor-unico.css` y
`mock.js`) y la vista previa real. Lo nuevo está en `guia.css` (marcado «NUEVO (firmado el 2026-11-30)») y
`guia.js` (solo dibuja el cuadro, con DOM, desde los datos de `guia-data.js` por el `data-pv` de cada elemento).

**No se revisó en el navegador**: el encargo pidió no abrirlo. Todo lo de «cómo es hoy» se leyó
en el código de `origin/main` (c95b8078; #892 todavía **no** está en `main` a esta hora), con
archivo y línea abajo.

## 1. Cómo es hoy (leído en el código)

- La vista previa es `ui.edit_preview.edit_sequence_preview` (`Qualify/clip_editor_view.py:96`,
  `_preview()`), con el script `assets/edit-preview.js` (`seqShow`, ~línea 700).
- Una parte con IA sin crear llega como un bloque `kind="ai"` **sin dirección para reproducir**:
  `Qualify/edit_sequence.py:366` (`"url": "" if item["kind"] == _AI`). El cuadro muestra su
  póster (`_clip_ai_poster`, `Qualify/creative_state.py:6970`: primero las fotos del plan
  —`clip_image_keys`—, después la primera **foto** de referencia que usa la parte, después la
  primera foto del Clip) o, sin foto, la tarjeta lisa `.q-edit-seq__card` (`accent-a4`).
- Encima, la marca `.q-ai-mark` arriba a la izquierda: «✦ Parte con IA n · se crea al tocar
  «Crear»» (`Qualify/edit_sequence.py:45-46`), que en un cuadro de menos de 9rem queda en
  «✦ Parte con IA n».
- En «Hacer uno parecido» (ED-06) las partes del reel suelen no tener fotos propias: el cuadro
  queda en la tarjeta lisa (o en la misma foto) de punta a punta.
- La vista previa tiene **un solo sonido**: el del video propio que está en el cuadro, mudo hasta
  que el dueño activa el sonido. No hay pista de música ni de voz aparte en «Arma tu video».
- No hay avance cuadro a cuadro: el cabezal es el control «Momento del video»
  (`.q-tl__scrub`, pasos de 0,5 s — `Qualify/ui/timeline_vm.py:33` `STEP_S`, `:55`
  `PLAYHEAD_LABEL`).

## 2. Decisiones

- **D1 · Qué se muestra, en orden.** En una parte con IA sin crear (también «En fila», «Creando»,
  «No salió», «Venció»… mientras no haya una vista previa propia para ver): (1) su tramo del
  reel, si viene de un reel y la copia del reel sigue en el servidor; (2) si no, lo que el dueño
  contó en «¿Qué pasa en esta parte?», sobre el fondo de D9; (3) si no contó nada, «Falta contar
  qué pasa en la parte con IA n.», sobre el mismo fondo. Una parte con vista previa propia («Para
  revisar», «Lista») muestra la suya, como hoy, sin cápsulas ni borde.
- **D2 · La guía ocupa el cuadro entero**, no un recuadro chico.
- **D3 · Atenuado — Firmado por Deivid (2026-11-30), P1-B:** `saturate(.4)` + opacidad **0,6** +
  el velo de «sin crear» (`--q-ai-fill`, con su degradado `black-a6`). Ningún color nuevo. El
  mismo atenuado para el fondo de la descripción (D9).
- **D4 · Borde punteado en el cuadro** mientras el reloj está en una parte sin crear: 2 px
  `--q-ai-edge-plan`, el mismo del bloque «sin crear» de la pista.
- **D5 · La etiqueta va en una segunda cápsula**, debajo de la marca de hoy (misma forma
  `.q-ai-mark`, negra con letra blanca, sin el anillo iris). No se toca la marca firmada.
- **D5b · Etiqueta según el modo — Firmado por Deivid (2026-11-30), P2-B:** «Igual al original» y
  «Sigue a la anterior»: «Así lo hará la IA (guía del reel)»; «Nueva, inspirada en el original»:
  «Idea del reel: la IA la hará nueva».
- **D5c · Cuadro angosto (< 9rem) — Firmado por Deivid (2026-11-30), P3-A:** la forma corta fija
  «Guía del reel» / «Idea del reel». La frase entera sigue en el nombre accesible.
- **D6 · Las cápsulas siguen al bloque donde está el reloj** (como la marca de hoy). En un
  fundido, la guía que sale queda debajo, atenuada, y lo del dueño entra encima a todo color.
- **D7 · Sin sonido, siempre.** El audio del reel no suena nunca. **Firmado por Deivid
  (2026-11-30), P4-A:** con el sonido activado, la cápsula lleva el ícono de sin sonido
  (`volume-x`) y el lector de pantalla dice «sin sonido». Si algún día llega una pista de música
  o la voz del dueño, sigue sonando sobre la guía; solo se calla el reel.
- **D8 · Largo distinto.** Si el tramo del reel es más corto que la parte, queda quieto en su
  último cuadro; si es más largo, se corta. Siempre a velocidad normal.
- **D9 · El fondo de la descripción — Firmado por Deivid (2026-11-30), P5-A con su cambio.** Va
  lo primero que exista:
  1. **la primera referencia de esa parte** — de las referencias que el contrato le asigna
     (`references_for_parts`), la primera por **inicio**, luego **fila**; en empate exacto, la
     foto antes que el video (su pista va primero). Si es un **video**, su **primer cuadro**. Los
     **audios se saltan** y se toma la siguiente foto o video;
  2. si la parte no tiene referencias de foto o video, **la foto del producto**;
  3. si tampoco hay producto, **el recuadro oscuro de hoy** (`.q-edit-seq__card`).

  Siempre **atenuado** (D3) y **quieto**: nunca se reproduce un video de referencia, y el fondo
  no cambia a mitad de la parte aunque la referencia elegida empiece más tarde.
  *Interpretación nuestra, a confirmar al implementar:* el bloque «De tu producto» de las pistas
  de referencia (`origin: "product"`, a lo largo de todo el video) cuenta como el paso 2, no como
  una referencia del paso 1 — si contara, casi siempre ganaría (empieza en 0:00) y el paso 1 no se
  vería nunca. Y un video de referencia del que la pantalla no tiene imagen se salta como un
  audio.
- **D9b · La descripción misma:** fija durante los segundos de la parte, en la mitad de abajo
  (donde hoy va la tarjeta; el ▶ queda libre), letra del sistema, blanca sobre `black-a8`, hasta 4
  renglones con «…» (3 en un cuadro angosto), con el renglón chico «Así lo hará la IA (lo que
  contaste)». Sin barra de tiempo propia (ED-10).
- **D10 · Sin descripción:** `MISSING_DESCRIPTION` («Falta contar qué pasa en la parte con IA
  {n}.», `Qualify/ai_block_vm.py:126`) más «Tócala en la pista para contarlo.», en `white-a12` y en cursiva.
  *Corrección de contraste (Deivid, 2026-12-01): white-a12 en lugar de gray-11; el mockup 05 solo había medido el tema oscuro.* El renglón chico de D9b también pasa a `white-a12` (sigue más chico y en negrita 650).
- **D11 · En pausa — Firmado por Deivid (2026-11-30), P6-A:** «No es tu video final.» se suma a
  la etiqueta de la guía solo en pausa (o moviendo «Momento del video»). Reproduciendo, no.
- **D12 · Si la copia del reel ya no está** (30 días) o el video no carga en ~15 s, la parte cae a
  D1 (2) en silencio, con el fondo de D9.
- **D13 · Los textos y efectos del dueño se dibujan encima** a todo color.
- **D14 · Reducir movimiento:** la guía se reproduce solo cuando el dueño toca ▶; las cápsulas y
  la descripción aparecen sin desvanecerse; el fondo de la descripción es siempre quieto.
- **D15 · Nada se toca ni se cobra:** el cuadro no gana botones; las cápsulas no responden al
  toque. Gratis, sin proveedores. Todo detrás de `QUALIFY_CLIP_AI_PARTS`.

## 3. Textos (según `qualify-copy-es`) — todos firmados el 2026-11-30

| Texto | Dónde | Origen |
|---|---|---|
| «Así lo hará la IA (guía del reel)» | cápsula de la guía, partes «Igual al original» y «Sigue a la anterior» | de Deivid (pedido del ticket) |
| «Idea del reel: la IA la hará nueva» | cápsula de la guía, partes «Nueva, inspirada en el original» | nuevo · P2-B firmado |
| «Guía del reel» / «Idea del reel» | forma corta fija de la cápsula en un cuadro de menos de 9rem | nuevo · P3-A firmado |
| «No es tu video final.» | segundo renglón de la cápsula, solo en pausa | nuevo · P6-A firmado |
| «sin sonido» (como «…, sin sonido» en el nombre accesible) + ícono `volume-x` | cápsula de la guía con el sonido activado | nuevo · P4-A firmado |
| «Así lo hará la IA (lo que contaste)» | renglón chico encima de la descripción | nuevo |
| ««{descripción}»» | la descripción del dueño, entre comillas latinas | lo que escribió |
| «Falta contar qué pasa en la parte con IA {n}.» | sin descripción | existe (`MISSING_DESCRIPTION`) |
| «Tócala en la pista para contarlo.» | sin descripción, después de la anterior | nuevo |
| «Parte con IA {n} · se crea al tocar «Crear»» | marca | existe, sin cambio |

El fondo de la descripción (D9) no lleva texto: es imagen, `alt=""`/`aria-hidden`, como el póster
de hoy. Ninguno promete que Qualify publique o cree algo solo. **Hipótesis:** «Así lo hará la IA»
puede leerse como promesa de un resultado igual al reel; por eso P2-B y P6-A. Se comprueba con la
pregunta 6 de `docs/perfil-cliente-pyme.md` §5: pedirle al dueño que pause en una parte guía y
preguntarle «¿así va a quedar tu video?».

## 4. Preguntas para Deivid — respondidas el 2026-11-30

| # | Pregunta | Firmado por Deivid (2026-11-30) | Descartado |
|---|---|---|---|
| P1 | ¿Qué tan atenuada se ve la guía del reel? | **B** · opacidad 0,6 y poco color | A · opacidad 0,45 y poco color; C · blanco y negro, opacidad 0,6 |
| P2 | Etiqueta en las partes «Nueva, inspirada en el original» | **B** · «Idea del reel: la IA la hará nueva» | A · la misma etiqueta que las otras; C · no mostrar el reel, mostrar la descripción |
| P3 | Forma corta en un cuadro angosto | **A** · forma corta fija: «Guía del reel» / «Idea del reel» | B · la frase entera cortada con «…»; C · sin etiqueta |
| P4 | ¿Se avisa que la guía va muda con el sonido activado? | **A** · ícono de sin sonido y «sin sonido» para el lector | B · silencio sin aviso |
| P5 | ¿Qué va detrás de la descripción? | **A con un cambio de Deivid** · primera referencia de la parte (foto, o primer cuadro de video; se saltan los audios) → foto del producto → recuadro oscuro de hoy; siempre atenuado y quieto | B · solo el fondo liso con el velo |
| P6 | ¿Cuándo se dice «No es tu video final.»? | **A** · solo en pausa | B · siempre; C · nunca |

No quedan preguntas abiertas de diseño. Al implementar, confirmar la interpretación de D9 sobre el
bloque «De tu producto» y el video sin imagen (están escritas arriba, con la opción que tomamos).

## 5. Qué necesita el servidor para la guía del reel (verificado en `origin/main` c95b8078)

**Resumen:** el dato ya existe y ya se reproduce en otra pantalla, pero no llega a «Arma tu
video». No hay `reel_window`, `source_start` ni `source_end` con esos nombres: la «ventana del
reel» de una parte es `analysis_id` + `shot_indexes` en su plan, y los segundos salen de los
cortes del análisis. No hace falta migración, ni proveedor nuevo, ni llamada paga.

### Lo que existe

| Qué | Dónde |
|---|---|
| El plan de cada parte guarda de qué reel viene y qué cortes cubre: `analysis_id`, `shot_indexes` (y `seconds`, `description`) | `packages/creative/src/qualify_creative/schemas.py:1264` (`_PartSource`), campos en `:1277` `seconds`, `:1279` `analysis_id`, `:1281` `shot_indexes`, `:1290` `description`; `VideoPartPlan` en `:1388` |
| «¿Tiene ventana del reel?» = `analysis_id` y `shot_indexes` presentes | `Qualify/ai_block_vm.py:223` `has_reel_window` |
| Inicio y fin en segundos dentro del reel (primer corte → último corte, al décimo) | `Qualify/reel_wait_provider.py:202` `part_stretch(analysis, shot_indexes)` (cortes `ShotAnalysis` con `start_s`/`end_s`: `packages/api/src/qualify_api/referentes/reel_analysis_types.py:158`) |
| La dirección firmada de la copia del reel, con lectura por rangos | `Qualify/avatar_proxy.py:757` `part_source_path(analysis)`; ruta `:744` `PART_SOURCE_ROUTE` y `:838` (GET/HEAD, 206 con `Range`); "" si `source_available` es falso (`reel_analysis_types.py:153`) |
| Ya se usan juntas en la lista de partes (UI-3): cada parte con `source`, `start_s`, `end_s` | `Qualify/reel_wait_provider.py:96-123` `reel_plan` (`:122`); la pantalla lo lee en `Qualify/creative_state.py:4580-4588` `reel_edit_preview` |
| «Hacer uno parecido» con el interruptor: el plan como bloques del editor | `Qualify/reel_wait_provider.py:127` `reel_blocks` → `Qualify/editor_idea_vm.py:393` `editor_ops` → `Qualify/creative_state.py:7148` `_clip_lay_reel_blocks` |
| Cambiar una parte por un tramo que quedó fuera | `packages/api/src/qualify_api/creative/left_out.py:296` `left_out_spans`, `:360` `span_entry` |
| El bloque de la vista previa y su marca | `Qualify/edit_sequence.py:55` `PreviewBlock` (`:82` `mark`), `:338` `from_timeline`; póster en `Qualify/creative_state.py:6970` `_clip_ai_poster`, armado en `:9146` `_clip_sequence` |
| El cuadro y el sonido en el navegador | `assets/edit-preview.js:700` `seqShow`, `:775` silencio según el botón de sonido, `:805-835` la marca |
| Los cortes `reel-windows/…` | `packages/shared/src/qualify_shared/objects/keys.py:88` — **no sirven aquí**: por borrador y solo después de crear |

### Lo que falta

1. **Que el editor sepa, por parte con IA, `source` + `start_s` + `end_s`.** `editor_ops` solo
   pasa el plan; `_clip_lay_reel_blocks` no guarda la dirección del reel; al reabrir un borrador
   el editor solo tiene `media.ai_parts`. Propuesta: `ai_part_guides(tenant_id, plans)` de solo
   lectura en `Qualify/reel_wait_provider.py` — una lectura por análisis
   (`reel_analysis.get_analysis`, `packages/api/src/qualify_api/referentes/reel_analysis.py:262`)
   y por parte `(source, start_s, end_s)` con `part_source_path` + `part_stretch` — guardado en
   un var de servidor (p. ej. `_clip_ai_guides`) y releído cuando cambian los `analysis_id` /
   `shot_indexes` de las partes.
2. **`PreviewBlock` con la guía:** `guide_url`, `guide_start`, `guide_end`, `guide_label`
   (D5b/D5c), `brief` y el fondo de la descripción (§6), vacíos por defecto; `url` sigue "".
3. **El script:** modo «guía» con los mismos dos `<video>`, siempre `muted` (no lo toca el botón
   de sonido, `:775`, `:1161`, `:1398`), quieto en el último cuadro si la parte dura más; modo
   «descripción» con su fondo quieto; caída a la descripción sin aviso si la guía falla; el
   aviso de pausa por la región `aria-live` existente, una vez por parte.
4. **La dirección del reel** pasa por el mismo cambio `SEQ_BASE → BACKEND_BASE`
   (`Qualify/clip_editor_view.py:101`).
5. **Pruebas** sin red.

**Costo:** cero en proveedores; lee de R2 por rangos, como la lista de partes de hoy.

## 6. Para `reflex-ui-engineer`

### 6.1 Qué le falta a la pantalla para saber la primera referencia de cada parte (D9)

Verificado en `origin/main` c95b8078 (**#892 no está todavía en `main`**: si entra antes, revisar
que no cambie `plan`/`uses`).

**Lo que ya existe:**

| Qué | Dónde |
|---|---|
| Cada referencia es un ítem `{"uid", "kind": photo/video/audio, "keys", "start", "end", "row", "origin": owner/product, …}` en segundos del video final | `Qualify/clip_refs_vm.py:21-29` (encabezado), `KINDS` en `:48`; estado `clip_refs` en `Qualify/creative_state.py:1977` |
| Qué referencias usa cada parte, según el contrato: `plan(...)["parts"][i]["uses"][kind]` → lista de `uid` | `Qualify/clip_refs_vm.py:864` `plan`; en el estado, `Qualify/creative_state.py:7678` `_clip_refs_plan` (con caché, `plan_cached`, `clip_refs_vm.py:988`) |
| El orden del contrato por tipo es `(start_s, row, posición)` | `packages/api/src/qualify_api/creative/video_pipeline/ai_parts.py:570` y `:660` |
| Los segundos de cada parte con IA y los suyos propios sin la unión | `clip_refs_vm.py:780` `ai_spans`; `:617` `own_spans` (lo usa `follow`, `:632`) |
| Una imagen por archivo de referencia, solo de lo que la pantalla ya tiene | `Qualify/creative_state.py:7693` `_clip_ref_thumbs` (para un video: solo si `_clip_block_thumbs`/`piece_views` ya lo tienen) |
| El póster de hoy de una parte con IA (ya mira la primera **foto** que usa) | `Qualify/creative_state.py:6970` `_clip_ai_poster` |

**Lo que falta:**

1. **Una función pura `first_reference(the_plan, items, entry, total) -> uid | ""`** en
   `Qualify/clip_refs_vm.py`, junto a `plan`. `uses[kind]` sale en el orden de los ítems de la
   pantalla, **no** por inicio y fila (`plan` filtra `typed` en el orden de `brief_references`,
   `:807`), así que hay que reordenar: tomar los `uid` de `uses["photo"]` + `uses["video"]`
   (nunca `audio`), quitar el bloque `origin == "product"` (paso 2 de D9), y ordenar por
   `(start, row, foto antes que video)` de `resolved(items, total)` (`:469`). `own_spans` **no**
   hace falta para elegir (el contrato ya decidió qué cae bajo la parte); sirve solo si se quiere
   que una referencia que apenas toca la unión no gane — hoy el contrato ya pide más de
   `REFERENCE_OVERLAP_MIN_S` encima.
2. **El primer cuadro de un video de referencia.** `_clip_ref_thumbs` no lee nada nuevo: un video
   subido solo a las pistas de referencia (que no está en «Fotos y videos») puede no tener
   imagen. Hace falta su póster: el que se guarda al subirlo (`thumbnail_key` del archivo, como
   los videos del catálogo) o el de `_clip_posters`. Mientras no exista, D9 lo salta como a un
   audio (sin error).
3. **Una función nueva del estado para la vista previa**, p. ej. `_clip_ai_backdrop(entry)`:
   `first_reference` → su imagen; si no, la foto del producto (el bloque «De tu producto» o, si
   no hay, `clip_image_keys`/`clip_images`, como hoy); si no, "" (el recuadro oscuro). **No
   cambiar `_clip_ai_poster`**: hoy pone primero las fotos del plan y lo usa también el bloque de
   la pista (`creative_state.py:8590`, firmado en §5.10.1). Usar la nueva solo en
   `_clip_sequence` (`:9155`), y solo cuando la parte no tenga guía del reel.
4. **Releer al cambiar** las referencias (mover, recortar, quitar, agregar), las partes o el
   producto: `_clip_refs_plan` ya se recalcula con esos cambios; basta con que `_clip_sequence`
   lo lea.
5. **Pruebas** (sin red) de `first_reference`: foto antes que video por inicio; empate por fila;
   empate total → foto; un audio primero se salta; solo audio → ""; el bloque de producto no
   cuenta; referencia ignorada por el modo (`ignored`) no cuenta.

### 6.2 Estilos y textos

- Clases nuevas en `assets/qualify-creative.css`, junto a `.q-edit-seq__ai`: el atenuado
  (`[data-guide]`: `saturate(.4)`, `opacity: .6`) en la capa de video o póster y en el fondo de la
  descripción; el borde punteado del cuadro (`--q-ai-edge-plan`); la segunda cápsula
  (`.q-ai-mark` sin `box-shadow`, con su forma corta bajo `@container (max-width: 9rem)`); y
  `.q-edit-seq__brief` (posición de `.q-edit-seq__card`, `black-a8`, `white-a12`, 4/3 renglones).
  Sin colores ni componentes nuevos.
- Textos de §3 en `Qualify/edit_sequence.py` (junto a `_AI_NAME`/`_AI_MARK`) o en el vm del
  editor, nunca en el script. La etiqueta se elige por el modo del plan (`edit`/`extend` →
  «Así lo hará la IA (guía del reel)» / «Guía del reel»; `reference` con reel → «Idea del reel:
  la IA la hará nueva» / «Idea del reel»).
- El ícono de sin sonido es `volume-x` de lucide (`rx.icon`), `aria-hidden`; la palabra «sin
  sonido» va en el `aria-label` de la cápsula solo con el sonido activado.
- Revisión de experiencia en la app corriendo, con un video de «Hacer uno parecido» y otro sin
  reel con referencias (foto, video, audio) y sin ellas, a 375 px y en escritorio, con el
  interruptor apagado (debe verse como hoy) y encendido.
