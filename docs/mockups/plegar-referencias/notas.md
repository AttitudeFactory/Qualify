# Plegar las pistas de referencias en una fila: notas firmadas (m-25142725)

ux-designer, 2026-11-30. **Firmado por Deivid (2026-11-30)**: las 7 preguntas respondidas (§4). Mockups en esta carpeta: abrir `index.html` con doble clic. Parten de
los mockups firmados de `docs/mockups/referencias/` (las páginas leen su `editor-unico.css` y
`referencias.css` desde `../referencias/`, que son idénticos; `mock.js` está copiado aquí con lo
nuevo en los bloques «NUEVO (plegar)», y lo nuevo de CSS va en `plegar.css`) y de lo que ya está en `main`: `Qualify/ui/timeline.py` (`_ref_group`),
`Qualify/clip_refs_vm.py` y la fila del producto (`content_generator.py::_product_chip`,
`.q-avatar-stack` de `assets/qualify.css`, design-system §5.6). No hay código de la app ni
colores nuevos. No abrí el navegador (lo pediste así): revisé que cada línea de tiempo se dibuje
sin errores ejecutando `mock.js` en Node con los datos de cada pantalla, pero **no vi las
pantallas pintadas**. Conviene abrirlas una vez antes de pasarlas a `docs/` (se sirven en :8010; todas las rutas son relativas a esta carpeta).

## 1. Qué se ve

| # | Pantalla | Archivo |
|---|---|---|
| 1 | Desplegado (lo de hoy) con la cabecera que pliega, y plegado | `01-plegar.html` |
| 2 | Plegado con 12 referencias: 3 burbujas y «+9»; la regla caso por caso | `02-muchas.html` |
| 3 | Tres partes con IA: una fila para todo (A, firmada); burbujas por parte (B, descartada) | `03-varias-partes.html` |
| 4 | Avisos sin desplegar: tope pasado, «No se usa», dos avisos | `04-avisos.html` |
| 5 | Arrastrar una parte con IA con todo plegado: mientras, al soltar, y si algo se quedó | `05-arrastrar.html` |
| 6 | Accesibilidad (botón, lector, foco, 44 px) y memoria (B firmada; A, C y D descartadas) | `06-accesibilidad.html` |

En las pantallas 1, 2, 3 A, 4 y 6 el botón pliega y despliega de verdad (ratón, Tab + Enter).

## 2. Decisiones (firmadas el 2026-11-30 las que eran preguntas; el resto, mías, que salen de lo firmado)

1. **Un solo botón, dos caras** (firmada, pregunta 2). Desplegado, la línea fina «✦ Para la IA · no sale en tu video»
   (20 px) pasa a ser una **cabecera de 44 px** que es entera un `<button>`, con «Ver menos ⌃» a
   la derecha. Plegado, ese mismo botón es **la única fila** del grupo (44 px). Es el mismo
   elemento en los dos estados: el foco no se mueve.
2. **La fila plegada es la fila del producto.** Burbujas encimadas a la izquierda
   (`.q-avatar-stack`: 38 px, borde de 2 px, −13 px), «Para la IA» chico arriba y el total
   abajo («4 fotos y 1 video»), y «Ver más ⌄» a la derecha. En el celular «Ver más» queda solo con
   la flecha, como el «Cambiar» angosto de la fila del producto; la palabra sigue para el lector.
3. **Tope de burbujas: el del selector de producto.** Hasta 4; con 5 o más, 3 y «+N». Las fotos
   del producto cuentan una por una (como en el tope de la IA). Orden: lo que no se usa primero,
   después fotos, videos y audios (el orden de las pistas), y dentro de cada tipo por dónde
   empiezan.
4. **Una fila corta por parte, del largo de la parte** (Decisión de Deivid tras la prueba en vivo (2026-11-30); reemplaza la A firmada). Plegado, una pista de 44 px
   con, debajo de cada parte con IA que tiene algo, una fila que empieza y termina donde la parte
   (las variables `--b-start`/`--b-len` de los bloques), con sus propias burbujas, su total, su
   aviso y su nombre («Para la IA en la parte con IA 2: 3 fotos y 1 video. Ver más»); cada una es
   un botón que despliega todo. El bloque «De tu producto» cuenta en cada parte a la que aplica.
   Una fila de menos de 10 rem (una parte de 2 s mide 88 px en el celular) muestra una burbuja y
   «+N»; el total entero va en su nombre. Lo que no está debajo de ninguna parte va en una fila
   corta propia sobre sus segundos, punteada en ámbar (decisión de reflex-ui-engineer, no
   especificada). Al plegar, el foco va a la fila de la parte con el cabezal (o la primera); al
   desplegar, a la cabecera. La A firmada antes (una sola fila para todo el video) queda
   reemplazada; las columnas iris siguen detrás, tenues.

**Despliegue por parte (Deivid, 2026-11-30).** Tocar la fila corta de una parte despliega solo
las referencias de esa parte; las demás siguen plegadas en su fila corta. Lo desplegado se
guarda por una clave estable de la parte (su id de bloque, nunca su número; lo que no está
debajo de ninguna parte es una parte más, `sin-parte`), en la sesión, mientras edita ese video,
con las mismas reglas de reinicio. Mientras haya alguna parte plegada queda la pista de filas
cortas: plegada, su fila con burbujas; desplegada, una fila «Ver menos» del mismo largo («Ver
menos de la parte con IA 2» / «Ver menos de lo que no está debajo de ninguna parte») que la
vuelve a plegar. Las filas de abajo (`#q-tl-refs`) muestran solo las referencias de las partes
desplegadas (`hidden` si ninguna). La cabecera queda siempre arriba: con todas desplegadas dice
«Ver menos» y pliega todo; con alguna plegada dice «Ver más» y despliega todo. Agregar una
referencia, «Usar también como referencia» y «Ver las fotos de esta parte» despliegan solo la
parte donde caen. Al desplegar una parte, el foco va a su primera referencia (la de más arriba y
más a la izquierda) o a su «Ver menos»; al plegarla, se cierra el panel si la elegida era suya y
el foco vuelve a su fila corta. Decisión de reflex-ui-engineer: la cabecera no se esconde
plegado; plegado del todo el grupo mide 88 px (cabecera + pista) en vez de 44.
5. **El botón existe solo si hay al menos una referencia.** Sin ninguna, queda lo de hoy: la
   línea fina y «Sin referencias todavía · Agregar». Desplegado, la fila «Sin videos ni audios
   de referencia · Agregar» sigue como hoy; plegado, se va con las demás.
6. **Plegar es solo de dibujo.** No cambia lo que se guarda ni lo que la IA usa. La línea viva
   lo dice: «Lo que ve la IA quedó en una fila. La IA lo sigue usando igual.»
7. **Los avisos se ven sin desplegar y nunca despliegan solos** (pantalla 4). En la fila: borde
   ámbar, la burbuja de lo que no se usa primero y punteada en ámbar, y en vez del total la
   palabra corta («⚠ Sobra 1 foto», «⚠ 1 video no se usa», «⚠ 2 avisos»); en escritorio, entera.
   Lo firmado sigue igual: la cápsula y el borde ámbar de la parte con IA, su columna en ámbar
   (ahora detrás de la fila plegada), la tarjeta bajo la línea y «Siguiente» apagado con su motivo.
   «Ver las fotos de esta parte» sí despliega, porque lo pide el dueño.
8. **Arrastrar con todo plegado** (pantalla 5): la fila se atenúa y, debajo de la parte
   levantada, viaja un recuadro punteado con **sus** burbujas (no las del producto, que están en
   todo el video). El globo: «0:07 · sus referencias van con ella». Nunca se despliega sola
   mientras se arrastra (las filas que aparecen moverían el punto donde va a soltar). Al soltar,
   la línea viva de hoy («Las referencias de la parte con IA 2 se movieron con ella.») y, si
   alguna se quedó en su hora, un texto nuevo para el caso plegado que dice dónde tocar.
9. **Accesibilidad** (pantalla 6): `<button type="button">` con `aria-expanded` y
   `aria-controls="q-tl-refs"`; el contenedor de las filas con `role="group"`, el nombre de hoy
   (`REF_GROUP_LABEL`) y `hidden` cuando está plegado (ni el Tab ni el lector entran a lo que no
   se ve); `aria-label` armado en el servidor para que celular y escritorio lean lo mismo; las
   burbujas `aria-hidden`; toda la fila es el objetivo de 44 px; Enter y Espacio; sin animación.
10. **Foco:** se queda en el botón al plegar y al desplegar. Si había una referencia elegida, al
    plegar se cierra su panel. Agregar una referencia con todo plegado lo despliega y deja la
    nueva elegida (firmada, pregunta 4); al plegar se cierra el panel de la referencia elegida
    (firmada, pregunta 5). Siempre empieza desplegado, también en el celular (firmada, pregunta 7).
    Quitar la última vuelve a la línea fina y el foco va a «Agregar».
11. **Memoria** (firmada, pregunta 3): se recuerda **mientras edita ese video** (estado de la
    sesión, por video). Un video nuevo, o uno retomado con «Seguir después», empieza desplegado.
12. **El botón dice «Ver más» / «Ver menos»** (firmada, pregunta 6), el par de `expandable_text`.

## 3. Textos finales

Reusados tal cual: «✦ Para la IA · no sale en tu video» (`REF_SEPARATOR`), «Referencias para la
IA (no salen en tu video)» (`REF_GROUP_LABEL`), «Ver más» / «Ver menos» (los de
`expandable_text`), «Sobra 1 foto de referencia en la parte con IA 1.» (pie del tope), «Las
referencias de la parte con IA {n} se movieron con ella.» (`FOLLOW_ONE_LINE`), los de `reference_unused`
y `reference_mode_ignored` del contrato.

Nuevos (finales, con las decisiones firmadas):

- Fila plegada, arriba: «Para la IA».
- Fila plegada, el total: «{n} foto(s)», «{n} video(s)», «{n} audio(s)», unidos con «, » y « y »
  («9 fotos, 2 videos y 1 audio»).
- Avisos cortos (celular): «Sobra {n} foto(s)» · «Sobra {n} video(s)» · «Sobra {n} audio(s)» ·
  «{n} foto no se usa» / «{n} fotos no se usan» (igual con video y audio) · «{n} avisos».
- Avisos enteros (escritorio y nombre del botón): «Sobra 1 foto en la parte con IA 1» · «El video
  de referencia 1 no se usa: la parte con IA 2 es «Igual al original»» · «La foto de referencia 3
  no está debajo de ninguna parte con IA» · «2 avisos: sobra 1 foto en la parte con IA 1 y 1 video
  no se usa».
- Nombre del botón (`aria-label`): «Para la IA, no sale en tu video. Ver menos» (desplegado) ·
  «Para la IA: 4 fotos y 1 video. Ver más» · «Para la IA: 10 fotos. Aviso: sobra 1 foto en la
  parte con IA 1. Ver más».
- Línea viva al plegar: «Lo que ve la IA quedó en una fila. La IA lo sigue usando igual.» (al
  desplegar, nada).
- Globo al arrastrar una parte con IA plegada: «{hora} · sus referencias van con ella».
- Línea viva al soltar, plegado, si algo se quedó: «Una referencia no se movió porque estaba
  debajo de varias partes con IA. Toca «Para la IA» para revisarla.» / «{n} referencias no se
  movieron porque estaban debajo de varias partes con IA. Toca «Para la IA» para revisarlas.»
- Línea viva al cambiar el modo de una parte que tiene un video o audio de referencia: «Ahora el
  video de referencia 1 no se usa: la parte con IA 2 es «Igual al original».» (vale también
  desplegado; hoy no hay texto para ese momento).

Sin «colapsar», «expandir», «pista», «track» ni «timeline» a la vista. «Plegar» no aparece en la
pantalla: el botón dice «Ver más» / «Ver menos».

## 4. Firmado por Deivid (2026-11-30)

Las 7 preguntas, respondidas. Lo descartado queda en las pantallas marcado como tal.

| # | Pregunta | Elegida | Descartadas |
|---|---|---|---|
| 1 | Varias partes con IA: ¿una fila o por parte? | **Una fila corta por parte, del largo de la parte** (Decisión de Deivid tras la prueba en vivo (2026-11-30); reemplaza la A firmada) | A (una sola fila para todo el video, 44 px: la firmada antes); B (burbujas en la columna de cada parte, 88 px); C (una fila por parte, apiladas) |
| 2 | ¿Dónde va el botón desplegado? | **A** · la línea fina pasa a cabecera de 44 px y es el botón, con «Ver menos» | B (botón chico sobre la línea de 20 px); C (junto al reloj) |
| 3 | ¿Se recuerda plegado? | **B** · mientras edita ese video (sesión, por video); un video nuevo o retomado empieza desplegado | A (no se recuerda); C (con el borrador); D (para todos sus videos) |
| 4 | ¿Agregar con todo plegado despliega? | **A** · sí, y la nueva queda elegida con su panel | B (no despliega; burbuja nueva primero) |
| 5 | Referencia elegida y el dueño pliega | **A** · se cierra el panel, nada queda elegido, el foco se queda en el botón | B (no deja plegar) |
| 6 | ¿Qué dice el botón? | **A** · «Ver más» / «Ver menos» | B («Mostrar» / «Ocultar»); C (solo la flecha) |
| 7 | ¿Empieza plegado en el celular? | **A** · siempre empieza desplegado, también en el celular | B (plegado con más de 3 filas) |

Lo que no estaba entre las preguntas y sale de lo firmado: los avisos se ven en la fila sin
desplegar y nunca despliegan solos (pantalla 4), y el arrastre con todo plegado (pantalla 5).
Si Deivid quiere verlos aparte, son los dos puntos a mirar en la revisión de experiencia del PR.

## 5. Qué necesita reflex-ui-engineer

- **`Qualify/ui/timeline.py::_ref_group`:** el separador de 20 px pasa a ser un
  `rx.el.button(type="button")` de 44 px, fijo (mismo `id`, p. ej. `q-tl-refs-toggle`), con
  `aria-expanded` y `aria-controls="q-tl-refs"`; dentro, con `rx.cond`, la cara desplegada
  (separador + «Ver menos») o la plegada (burbujas + «Para la IA» + total o aviso + «Ver más»).
  Lo que cambia es el contenido, nunca el botón (si el `rx.cond` envuelve el botón, Reflex lo
  remonta y el foco cae al `body`); después del cambio, foco por `id`. Las filas van en un
  contenedor `id="q-tl-refs"`, `role="group"`, `aria-label=REF_GROUP_LABEL`, con `hidden` si
  está plegado. La columna de nombres (escritorio) dice «Para la IA» a la altura del botón.
- **Burbujas:** reusar `.q-avatar-stack` sobre `rx.avatar` como `_product_bubbles` (fotos con su
  miniatura, videos con su cuadro o «▶», audios con «♪», «+N» con `.q-avatar-more`), hasta 4 o 3
  y «+N»; las del producto cuentan una por una; lo que no se usa primero, con borde punteado
  ámbar (`--amber-9`, ya en el sistema).
- **VM (`clip_refs_vm.py` / estado):** `clip_refs_collapsed` (firmado: en el estado de la sesión,
  por video —una clave del video, nunca su posición—; `False` al abrir un video nuevo o retomarlo
  con «Seguir después»; nunca en el borrador, en el navegador ni en la cuenta; siempre `False` al
  entrar, también en el celular), la lista de burbujas (`key`, `kind`, `off`), `more`, el total en palabras, el aviso
  corto y el entero, y el `aria-label`; el evento que pliega y despliega y escribe la línea viva;
  desplegar solo al agregar una referencia (firmado: la nueva queda elegida con su panel) y al
  tocar «Ver las fotos de esta parte»; al plegar, cerrar el panel y no dejar nada elegido, con el
  foco en el botón (firmado). Ningún otro caso despliega solo (avisos, arrastre).
- **CSS (`assets/qualify-creative.css`):** la cabecera y la fila plegada (alto 44 px, borde
  `--q-ai-edge`, ámbar con aviso), el `span` pegado a la izquierda en el celular (como
  `.q-tl__ref-fold-in`), la palabra «Ver más» visualmente oculta en el celular, las columnas
  `.q-tl__ref-col` también detrás de la fila plegada. Ningún token nuevo.
- **Arrastre (`assets/timeline-drag.js`):** con el grupo plegado, un recuadro con las burbujas de
  la parte que se arrastra viaja bajo ella (lo puede dibujar el servidor como un elemento oculto
  por parte que el arrastre mueve); el globo con «sus referencias van con ella»; al soltar, la
  línea viva nueva si algo se quedó.
- **Textos:** los de §3 como constantes en `clip_refs_vm.py` / `timeline_vm.py` («Ver más» /
  «Ver menos» reusan los de `expandable_text`). Pruebas: el `aria-expanded`, el `hidden` de las
  filas, el `aria-label` en los dos estados y con aviso, el total en palabras, «+N» con 5 o más
  burbujas, que se recuerda al ir al paso 2 y volver, y que un video nuevo empieza desplegado.
- **Design system:** §5.10.1 cambia la línea fina de 20 px por la cabecera de 44 px y suma la
  fila plegada; §5.6 suma este segundo uso de `.q-avatar-stack`. Todo detrás de
  `QUALIFY_CLIP_AI_PARTS`.
