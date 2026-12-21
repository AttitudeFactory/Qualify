# m-25205615 — Tiradores de segundos de la parte con IA (D9) — notas

Mockup para la firma final. Se sirve en :8010 desde esta carpeta (rutas relativas).
CSS copiado de `origin/main` (`docs/mockups/editor-unico/editor-unico.css`,
`docs/mockups/referencias/referencias.css`) más `tiradores.css` (lo nuevo, marcado «NUEVO»).
JS propio (`tiradores.js`): datos en `SCENES`, nodos con `createElement`/`textContent`.

**Firmado por Deivid (2026-12-18):** preguntas 1 a 5 (abajo). La pregunta 5 se firmó el
2026-12-18: **A** (en el teléfono el tramo se corre solo desde el panel).

## Lo que ya estaba firmado y se respeta
- D9 (`docs/mockups/editor-unico/notas.md`): antes de crear, enteros 1–10 con imán de 1 s;
  < 4 s avisa; después de crear, recorte dentro del video hecho con imán de ½ s, gratis.
- `docs/design-system.md` §5.10 / §5.10.1: tiradores solo en el bloque elegido, por fuera, 44 px;
  `role="slider"` + `aria-valuetext`; tabla de `data-ai-state` (columna «Tiradores»); puntos
  sobre los enteros 1–10; la pista sin huecos; ←/→ sobre un bloque lo cambian de lugar.

## Pantallas
| Archivo | Caso |
|---|---|
| `index.html` | Resumen, lo firmado y vista rápida antes / después de crear |
| `01-antes-de-crear.html` | Caso 1: dos tiradores, 1 en 1 s, 1–10, globo, lo de después se corre, el texto se queda, las referencias siguen |
| `02-menos-de-4.html` | Caso 2: el aviso firmado de menos de 4 s |
| `03-topes.html` | Caso 3: 10 s por parte y video lleno (60 s) |
| `04-despues-de-crear.html` | Caso 4: recorte de ½ en ½ s, gratis; «Hasta aquí llega lo que se creó»; lo que queda fuera |
| `05-uniones.html` | Caso 5: un fundido que ya no cabe pasa a «Corte» (regla del servidor) |
| `06-teclado.html` | Caso 6: `role="slider"`, `aria-valuetext`, teclas, botones del panel, tabla de lo que se lee |
| `07-referencias.html` | Caso 7: todo plegado, y las referencias de una parte desplegadas |
| `08-correr-tramo.html` | **Nuevo (respuesta 4):** correr el tramo con el centro, mover la parte con la cápsula, el celular y el teclado |

## Decisiones
| # | Decisión | Estado |
|---|---|---|
| T1 | Antes de crear, **el tirador de final cambia los segundos** de la parte (lo de después se corre). **El de inicio mueve el borde con el bloque de antes**, de 1 en 1 s: a la izquierda la parte gana y el de antes pierde; a la derecha al revés, hasta el tope del de antes (foto 1–5 s, video hasta lo que le queda de su material, otra parte sin crear 1–10 s). Lo de después no se mueve y el total del video no cambia. Primer bloque: el de inicio queda como hoy. Si el de antes no se puede ajustar (parte ya creada, avatar, video sin medir): el tirador de inicio queda desactivado con «La parte de antes ya está creada» o «La parte de antes no se puede recortar». | **Firmado por Deivid (2026-12-19), P1 = B** (reemplaza a la 1-A del 2026-12-18) |
| T2 | Puntos sobre los enteros (1–10 s desde el inicio de la parte) mientras se arrastra o con el foco en el tirador; el actual en acento; los que no caben por los 60 s, huecos. | Propuesta (sigue §5.10.1) |
| T3 | Globo: «{n} s · {desde} a {hasta}» (+ «· se crea de 4 s» bajo 4 s) antes; «Usas {n} s de {m} s» después; en un tope, el motivo. | Propuesta |
| T4 | Después de crear, los tiradores mueven `trim_start_s`/`trim_end_s` de ½ en ½ s, dentro de lo creado, con al menos 1 s. **Se detienen donde termina lo creado** con el globo «Hasta aquí llega lo que se creó»; para más, se rehace la parte. | **Firmado por Deivid (2026-12-18)**, respuesta 2-A |
| T5 | Lo que queda fuera: rayado con «No se usa» en la pista mientras se arrastra; siempre en la tira del panel. | Propuesta |
| T6 | **Uniones:** regla del editor (`room_problems`): el fundido de entrada, el de la siguiente y 0,3 s propios de la parte no pueden pasar de lo que dura la parte. Con dos fundidos de 0,5 s, la parte necesita 2 s. Cambio sobre lo firmado (era «si son iguales, cabe»), decidido el 2026-12-18 para que el tirador diga lo mismo que el panel de la unión. Si deja de caber, pasa a «Corte» el del lado del tirador que se movió. **Cuenta lo que hay al soltar**; mientras dura el arrastre, el fundido vuelve si vuelve a caber. **Con teclado cuenta al salir del tirador (blur), no con cada flecha.** | **Firmado por Deivid (2026-12-18)**, respuesta 3-A. La regla se corrigió con el servidor: antes el mockup decía «suman menos que la parte» |
| T7 | Teclado de los tiradores: antes de crear el valor son los segundos (→/↑ alarga en los dos); después, el segundo dentro de lo creado (→/↑ más tarde). Inicio/Fin a los topes; Escape deshace lo que hiciste con las flechas. | Propuesta |
| T8 | Panel: antes, «Cuánto dura en tu video» con «− 1 s / + 1 s»; después, «Qué parte del video usar» (tira), «Correr» con «← ½ s / ½ s →», «Empieza» y «Termina» con «− ½ s / + ½ s», y «Recortar es gratis: no usa segundos de tu mes.» | Propuesta |
| T9 | Referencias plegadas o desplegadas siguen a su parte y toman su largo (#897, #892). | Sin cambio de regla |
| T10 | **Correr el tramo** (después de crear, con la parte elegida): arrastrar el **centro** corre lo que se usa sin cambiar cuánto dura (nada se corre en la pista, gratis); la parte se mueve **agarrándola de la cápsula** del modo. Con ratón: cursor ↔ y aviso «Mueve qué tramo se usa» sobre el cuerpo; mano y «Mueve la parte» sobre la cápsula; globo «Mueve qué tramo se usa · {desde} a {hasta}» mientras se arrastra. El tramo sigue al dedo: a la derecha usa segundos más tarde. | **Firmado por Deivid (2026-12-18)**, respuesta 4-B. Cómo se ve y se hace: propuesta |
| T11 | **Correr el tramo con teclado:** la tira «Qué parte del video usar» del panel es un `role="slider"` («Tramo que se usa de la parte con IA {k}», `aria-valuetext` «Usas de 0:01 a 0:03 de lo creado»); ←/→ ½ s, Inicio/Fin a los bordes de lo creado; y los botones «← ½ s / ½ s →». Mover la parte de lugar sigue como hoy: foco en el bloque y ←/→ (§5.10). | Propuesta (Deivid pidió que se proponga) |
| T12 | **Celular:** en el teléfono el tramo se corre solo desde el panel (tira «Qué parte del video usar» o «← ½ s / ½ s →»); en la pista todo queda como hoy. | **Firmado por Deivid (2026-12-18)**, respuesta 5-A |

## Preguntas para Deivid

**Pregunta 1. Antes de crear, ¿qué hace el tirador de inicio?** — **Firmado: B (2026-12-19); reemplaza a la A del 2026-12-18.**
- ~~A) Lo mismo que el de final: cambia los segundos y la parte no se mueve de lugar.~~
- **B) Mueve el borde con el bloque de antes: la parte gana lo que el de antes pierde (o al revés), lo de después no se mueve y el total no cambia.** Respuestas firmadas con ella: (1) el primer bloque queda como hoy; (2) si el de antes no se puede ajustar, el tirador de inicio queda desactivado con su motivo; (3) al acortar la parte, el de antes se alarga hasta su tope y ahí el tirador se detiene con el motivo.
- ~~C) Antes de crear solo se ve el tirador de final.~~

**Pregunta 2. Después de crear, ¿se puede alargar más de lo que se creó?** — **Firmado: A.**
- **A) No: se detiene donde termina lo creado, con «Hasta aquí llega lo que se creó»; para más, se rehace la parte.**
- ~~B) Pasar del final la vuelve «sin crear» y se paga al crear.~~

**Pregunta 3. Un fundido que deja de caber y vuelve a caber.** — **Firmado: A.**
- **A) Vuelve mientras dura el arrastre; cuenta lo que hay al soltar. Con teclado cuenta al salir del tirador, no con cada flecha.**
- ~~B) Queda «Corte» apenas deja de caber.~~
- ~~C) La pantalla recuerda el fundido y lo devuelve siempre.~~

**Pregunta 4. ¿Se corre el tramo arrastrando el centro de la parte?** — **Firmado: B (sí).**
- ~~A) No: solo las dos barras o «Empieza / Termina».~~
- **B) Sí: el centro corre el tramo sin cambiar cuánto dura; la parte se mueve agarrándola de la cápsula.**

**Pregunta 5. En el celular, ¿cómo se corre el tramo sin chocar con la pista?** — **Firmado: A (Deivid, 2026-12-18): en el teléfono el tramo se corre solo desde el panel.**
Hoy, en la pista del celular, deslizar mueve la línea de tiempo (cancela si el dedo se mueve más
de 10 px, `MOVE_CANCEL_PX`) y la pulsación larga de 500 ms (`LONG_PRESS_MS`) levanta el bloque
para cambiarlo de lugar (`assets/timeline-drag-core.js:35-37`, `assets/timeline-drag.js:488`).
- **A) (firmada) En el celular, solo desde el panel:** arrastrando la tira «Qué parte del video usar» (44 px
  de alto, fuera de la pista, sin conflicto) o con «← ½ s / ½ s →». En la pista todo queda como
  hoy: deslizar mueve la línea de tiempo y la pulsación larga mueve la parte. (Lo del mockup.)
- B) Pulsación larga sobre el cuerpo de la parte elegida y creada corre el tramo; pulsación larga
  sobre la cápsula mueve la parte.
- C) Con la parte elegida y creada, deslizar el cuerpo sin esperar corre el tramo; para mover la
  línea de tiempo hay que deslizar fuera de la parte.
- **Recomiendo A.** En B, la cápsula de una parte de 1–3 s mide unos 20 px en el celular (menos que
  los 44 px mínimos) y la misma pulsación larga haría dos cosas según dónde caiga el dedo. En C, una
  parte de 5 s ocupa 220 px de los 375: deslizar para recorrer el video correría el tramo sin
  querer. En escritorio no hay conflicto: con ratón, el centro corre y la cápsula mueve (T10).

## Textos (según `qualify-copy-es`; ★ nuevo; ✎ nuevo desde la firma del 2026-12-18)
| Dónde | Texto |
|---|---|
| Panel, menos de 4 s (D9) | «Se crea de 4 s y usa 4 s de tu mes. Cuando esté lista, eliges qué {n} s usar arrastrando sus barras.» (el servidor cobra 4 s: verificado) |
| Panel, antes de crear | «Cuánto dura en tu video» · «− 1 s» · «+ 1 s» · ★ «De 1 a 10 s. También puedes arrastrar sus barras en la línea de tiempo.» |
| Botones apagados | ★ «Una parte con IA dura hasta 10 s.» · «Tu video pasaría de 60 s.» ★ + «Acorta otra parte para darle más.» · ★ «1 s es lo mínimo.» · ★ «Ya empieza al principio de lo que se creó.» · ★ «Ya llega al final de lo que se creó.» · ★ «Tiene que quedar al menos 1 s.» |
| Globos | ★ «{n} s · {desde} a {hasta}» · ★ «… · se crea de 4 s» · ★ «10 s · lo más que dura una parte» · ★ «Tu video llegó a 60 s» · ★ «1 s · lo mínimo» · ★ «Usas {n} s de {m} s» · ★ «Hasta aquí llega lo que se creó» (firmado, respuesta 2) · ★ «Aquí empieza lo que se creó» · ✎ «Mueve qué tramo se usa · {desde} a {hasta}» · ✎ «Mueve la parte» |
| Aviso del cursor (ratón) | ✎ cuerpo: «Mueve qué tramo se usa» · ✎ cápsula: «Mueve la parte» |
| Pista | ★ «No se usa» (lo que queda fuera) |
| Panel, después de crear | ★ «Qué parte del video usar» · ✎ «Correr» · ✎ «← ½ s» · ✎ «½ s →» · ★ «Empieza» · ★ «Termina» · ★ «− ½ s» · ★ «+ ½ s» · ★ «Usas {n} s de {m} s» · ★ «Recortar es gratis: no usa segundos de tu mes.» |
| Línea de estado (una vez) | ★ «La parte con IA {k} dura {n} s. Lo que viene después se corrió.» · ★ «Usas {n} s de la parte con IA {k}. Recortar es gratis.» · ★ «La unión con el video {j} pasó a «Corte»: en {n} s no cabe el fundido.» (al soltar, o al salir del tirador con teclado) · ✎ «Usas de {desde} a {hasta} de lo creado. No cambia cuánto dura. Es gratis.» |
| Lector de pantalla | ★ «Cuánto dura la parte con IA {k} (tirador de inicio / de final)» · ★ «Dónde empieza / termina lo que usas de la parte con IA {k}» · ✎ «Tramo que se usa de la parte con IA {k}» · ✎ valor «Usas de {desde} a {hasta} de lo creado» · ★ ayuda «Usa las flechas para cambiar los segundos.» · ✎ ayuda «Usa las flechas para correr el tramo que se usa. No cambia cuánto dura.» |

En pantalla nunca se dice «tirador» ni «ventana»: «barras» (firmado en D9) y «tramo».

## Partición propuesta
**PR 1 — Antes de crear (sin servidor nuevo).** Lo que guarda ya existe: `VideoPartPlan.seconds`
y `save_parts_plan` mientras no hay partes creadas.
- Tiradores de 1 en 1 s (1–10): el de final cambia los segundos, el de inicio mueve el borde con el bloque de antes (T1, P1 = B) y globo. La hilera de puntos bajo el bloque se quitó (Deivid, 2026-12-19).
- El aviso de menos de 4 s, los topes de 10 s y 60 s.
- Uniones: «Corte» con la regla de `transition_room_problems`; cuenta al soltar / al salir del tirador.
- Teclado (`role="slider"`, `aria-valuetext`, flechas, Inicio/Fin, Escape) y «− 1 s / + 1 s».
- Referencias plegadas y desplegadas siguiendo a su parte.
- Pantallas 1, 2, 3, 5, 6 (filas de antes de crear) y 7.

**PR 2 — Después de crear (depende del servidor, lista de abajo).**
- Recorte de ½ s dentro de lo creado, con «Hasta aquí llega lo que se creó».
- Correr el tramo: centro (ratón), tira del panel, «← ½ s / ½ s →», teclado; cápsula para mover la parte; en el celular, lo que elija Deivid en la pregunta 5.
- «Qué parte del video usar» y lo que queda fuera.
- Pantallas 4, 6 (filas de creada y tramo) y 8.

## Qué necesita el servidor — lista para quailify-deivid
Verificado por `lector` en `origin/main`, 2026-12-18.

**Ya está**
- `VideoPartPlan.seconds: int = 5`, entre 1 y 10: `packages/creative/src/qualify_creative/schemas.py:118` (`PART_SECONDS`), `:1276-1278`, `:1359-1362`.
- `generation_seconds = max(seconds, PART_GENERATION_MIN_SECONDS)` con mínimo 4: `schemas.py:121`, `:1329-1332`; es lo que se pide a Seedance: `packages/api/src/qualify_api/creative/parts.py:1449`.
- `trim_start_s` / `trim_end_s` (`float | None`) en `_PartSource`: `schemas.py:1291-1292`. Validación: van los dos o ninguno, `end > start`, `end ≤ generation_seconds` y largo = `seconds` ± `PART_TRIM_TOLERANCE_S` (0,5): `schemas.py:125`, `:1371-1387`.
- Guardar los segundos antes de crear: `save_parts_plan` (`packages/api/src/qualify_api/creative/parts_plan.py:655-727`) con `check_edited_plan` (`:139-183`).

**Actualización 2026-12-19 (D9, PR 2: recortar después de crear).** El punto 1 ya no falta:
`ClipAiPartActions.trim_part(tenant_id, user_id, clip_id, part_id, start_s, end_s)`
(`packages/api/src/qualify_api/creative/clip_ai_part_actions.py`) existe. Valida pasos de ½ s,
el rango dentro de lo creado, 1 s de mínimo y el tope de 60 s; rechaza una parte que se está
creando o que falló, un Clip que no está en `made` (`clip_busy`) y el interruptor apagado. Es
idempotente, **gratis** (no usa segundos del mes) y **cuenta 1 de los 10 cambios del día**. La
pantalla (`Qualify/creative_state.py`, `save_clip_ai_trim`) la llama así. Los puntos 2 a 4 los
resuelve esa acción; los puntos 5 y 6 siguen como están. Dos decisiones nuevas que el diseño no
tenía:
- **Aviso del tope.** El panel dice «Recortar es gratis: no usa segundos de tu mes. Cuenta como 1
  de tus 10 cambios de hoy.» y, si ya se usaron: «Ya usaste los 10 cambios de hoy. Mañana podrás
  recortar de nuevo.» (la parte vuelve al tramo guardado).
- **Se guarda al dejar la parte, no en cada paso.** Al elegir otro bloque, cerrar el panel, pasar
  al siguiente paso o salir del editor se hace UNA llamada a `trim_part`, y solo si el tramo
  cambió: diez ajustes seguidos cuentan como 1 de los 10 cambios. Si se recarga o se cierra la
  pestaña antes de dejar la parte, el recorte se pierde (todavía no se le pidió nada al
  servidor); es aceptable para esta versión.

**Después (no está en esta versión).** Arrastrar la tira «Qué parte del video usar» con el dedo y
darle `role="slider"`: hoy la tira es solo un dibujo (con su nombre y la leyenda «Lo rayado no se
usa»); el recorte se hace con los tiradores del bloque, el centro del bloque en escritorio y los
botones del panel. Tampoco se rayan en vivo los tramos «No se usa» sobre la línea de tiempo mientras
se mueve un tirador.

**Falta o hay que decidir** (el punto 1 quedó resuelto arriba; se deja el texto original)
1. **Un camino para guardar `trim_start_s`/`trim_end_s` después de crear, sin rehacer ni cobrar.**
   Hoy no lo hay: `save_parts_plan` rechaza cualquier cambio cuando ya existen partes hijas
   (`PLAN_PARTS_EXIST`, `parts_plan.py:681-682`; constante `:86`; `_has_parts` `:648-653`). Nada
   escribe el recorte tras crear (solo se lee o copia: `media.py:11245`, `local.py:947`,
   `recompose.py:296`). Lugar posible: una acción de parte junto a las de `part_actions.py:170-206`
   (que ya bloquean por estado con `PartChangeRefused`), permitida en `review` y `ready`. Tiene que
   respetar que `_videos_of` devuelve 0 para una parte ya cobrada en la misma revisión
   (`packages/api/src/qualify_api/creative/service.py:5219-5240`): recortar no debe cambiar la
   revisión de forma que vuelva a cobrarse.
2. **Validar contra el largo real de lo creado, no contra `max(seconds, 4)`.** Ejemplo: parte creada
   de 5 s (`generation_seconds` = 5) recortada a 3 s → la tolerancia obliga a guardar `seconds` = 3
   → `generation_seconds` pasa a `max(3, 4)` = 4 → un `trim_end_s` de 5 ya no vale
   (`schemas.py:1379`). No hay un campo con el largo del video hecho para las partes de Seedance (no
   se encontró); las partes `local` lo guardan en el meta (`video_pipeline/local.py:938-944`, leído en
   `part_join.py:598,620`). Hace falta guardarlo al llegar el video (o congelar `generation_seconds`
   al crear) y validar el recorte contra eso.
3. **Validar el paso de ½ s:** hoy no se valida. `trim_start_s` y `trim_end_s` tienen que ser
   múltiplos de 0,5.
4. **Correr el tramo = cambiar los dos juntos con el mismo largo.** El validador lo permite (solo mira
   el largo contra `seconds`), así que **alcanza el mismo camino del punto 1**; no cambia `seconds` ni
   la revisión. Ojo: `merge_short_part` rechaza juntar partes recortadas (`parts_plan.py:218-222`).
5. **Cuota: se cobra `generation_seconds`, no `seconds`.** `parts.py:1449` →
   `packages/creative/src/qualify_creative/creations.py:226-230`, `:477-500` →
   `service.py:5219-5259` (`_videos_of`), `:5076` (`charge_videos_many`), `:5890-5915`
   (`parts_approval_videos`). **El aviso «usa 4 s de tu mes» es cierto.** El cobro no mira el largo
   real del archivo.
6. **Uniones, regla del editor** (`room_problems`: el fundido de entrada, el de la siguiente y 0,3 s propios de la parte no pueden pasar de lo que dura la parte; con dos fundidos de 0,5 s, la parte necesita 2 s. Cambio sobre lo firmado —era «si son iguales, cabe»—, decidido el 2026-12-18 para que el tirador diga lo mismo que el panel de la unión). El servidor (`packages/api/src/qualify_api/creative/video_pipeline/recipe.py:612-632`):
   `before` = fundido de entrada de la parte, `after` = fundido de entrada de la siguiente; error
   `transitions_longer_than_part` si `before + after > round(part_length * JOIN_FPS)` (igual se
   permite; el editor, además, pide los 0,3 s propios). Fundido de 0,3 a 0,8 s (`packages/creative/src/qualify_creative/video/join.py:102-103`);
   al juntar, `_fitting` lo cambia por un corte (`part_join.py` ~380). El tirador usa la regla del editor.
   **Pendiente:** `part_length` es `part.seconds` (`recipe.py:246-249`), no el largo del recorte. Con
   una parte recortada a 1,5 s y `seconds` = 2, el servidor mediría 2 s. Conviene que mida el recorte
   cuando lo hay.

## Lo que no se hizo
- Sin navegador (regla del pedido): no se abrió el mockup. El script se probó en Node con un DOM de
  juguete: teclado, topes, recorte, uniones (incluido que cuente al salir del tirador) y el tramo con
  teclado. Falta verlo en :8010 a 375 px y en escritorio, y probar con ratón y dedo los arrastres
  (tiradores, centro, cápsula y tira del panel).
- La cápsula, en el mockup, solo muestra la parte levantada y «Mueve la parte»: no la cambia de
  lugar (eso ya existe hoy y no cambia).
- La vista previa con la guía (#915) no se dibuja.
