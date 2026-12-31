# Plan: mover los textos y el logo con el dedo o el mouse

> Estado: **aprobado por Deivid** (2026-12-30).
> Quinta revisión (con las decisiones de Deivid), leyendo `origin/main` en `bf9671f59` y la rama del PR 4 de m-25389196 en `ec66f312b`.
> Se midió en un navegador el CSS de los fondos. No se corrieron pruebas ni servidores, y no se comparó con un video final hecho.

Pedido de Deivid: «quiero que se pueda mover el texto o identidad de marca a donde quiera la persona con un drag and drop», «sin pasar por ia».

Decidido por Deivid el 2026-12-30: «solo el logo y sus variantes cuentan como identidad de marca». El @usuario y el nombre del negocio quedan fuera.

Alcance, decidido por Deivid el 2026-12-30: «que solo englobe el nuevo editor, no el video por partes, que ese va a quedar obsoleto en poco». Reemplaza su respuesta anterior, que sumaba los videos con IA y por partes.

## 1. Resumen

- **Textos:** hoy solo van arriba, en el medio o abajo, siempre centrados. Se propone arrastrarlos sobre la vista previa.
- **Logo:** el Clip que se arma en el editor **no lleva logo hoy**, ni en la vista previa ni en el video final. Para moverlo, primero hay que ponerlo.
- **Costo:** cero. Los textos y el logo los dibuja nuestro código, sin IA.
- **Clips guardados:** quedan iguales. Sin migración de base de datos.
- **Dónde:** en el nuevo editor, al crear un Clip y en «Editar video». Incluye los Clips del editor que llevan bloques hechos con IA.
- **Entrega:** 4 PRs. El 1 puede empezar al aprobarse el plan y el 2 va detrás; los de pantalla (3 y 4) esperan al PR 4 de m-25389196.

## 2. Qué existe hoy

| Dónde | Textos | Logo |
|---|---|---|
| Editor de Clip en «Crear» | Hasta 3. Botones Arriba / En el medio / Abajo (`Qualify/ui/text_panel.py:534`) | La pestaña «¿Con qué lo armamos?» deja elegir «Tu logo» y dónde va (`content_generator.py`, `_clip_editor_media`), pero el Clip armado sale sin él (`video_pipeline/local.py:952`, «sin logo») |
| «Editar video» (AttitudeFactory/Qualify#1312, apagado) | La misma vista previa, y el mismo panel desde el PR 4 de m-25389196 | No hay, y el servicio que guarda (`rearrange`) solo recibe bloques, textos y efectos |
| Video final del Clip | Imagen transparente de 1080×1920 dibujada por `packages/render` y puesta encima del video | No se dibuja |

**Un hueco de hoy:** según el código, el dueño puede elegir su logo en el editor y no lo recibe en el Clip. Los PRs 2 y 3 lo resuelven. Falta confirmarlo en pantalla.

**Las variantes del logo:** el Brand Kit guarda el logo y hasta cuatro versiones (logotipo, isotipo, imagotipo, isologo). El selector ya las muestra. La primera que se toca es la principal; las demás solo sirven de referencia para la IA. Las versiones en SVG no aparecen, porque nuestro código no sabe dibujarlas.

**Queda fuera:** «Video por partes», y el Clip hecho todo con IA sin armarlo en el editor. Los dos siguen como hoy. Tampoco se puede mover un logo que la IA dibujó dentro de la escena.

**Dos decisiones anteriores que este plan cambia:**

1. ED-01 (m-25026605) dejó fuera de alcance «arrastrar capas por el cuadro».
2. «Que siempre esté centrado» (Deivid, 2026-11-24, ADR 50). Seguiría así para todo texto que nadie mueva.

## 3. Cómo funcionaría

**Mover**

- Se toca el texto o el logo en la vista previa, aparece un borde y se arrastra. El video se pausa mientras tanto.
- Una guía marca el centro y el elemento se pega a ella al acercarse. También se ve el borde de la zona segura.
- Arriba / En el medio / Abajo se quedan: son el atajo y devuelven el texto a su lugar de siempre.
- Las líneas del texto no cambian al moverlo: se mueve el bloque completo.

**El logo**

- En un Clip nuevo sale solo si el dueño lo agrega.
- Un solo logo por video. El dueño elige cuál de sus variantes usar y puede cambiarla sin perder la posición ni el tamaño.
- En un Clip armado en el editor, la pregunta «¿Dónde lo ponemos?» se reemplaza por arrastrarlo: ahí no hay IA que lo integre.
- Si el negocio solo tiene su logo en SVG, se le dice que suba una versión en PNG.

**En el celular (375 px)**

- Solo el elemento elegido captura el dedo; en el resto del cuadro la página sigue bajando normal.
- Área para tocar de 44 px como mínimo, aunque el logo se vea más chico.
- El botón ▶ está en el centro del cuadro: se esconde mientras hay un elemento elegido, para poder tomar un texto del medio.

**Con teclado**

- Tab llega al elemento, las flechas lo mueven 1 % y Shift + flecha 5 %. Escape lo suelta.
- Se anuncia la posición al lector de pantalla.

**Zona segura**

- Se usa la que ya tiene el video final: 64 px a cada lado, 270 px arriba y 384 px abajo. El texto y el logo no salen de ahí.
- El límite es para las letras. El recuadro de color puede pasarse hasta 48 px, como hoy.
- **Un texto largo casi no se mueve a los lados:** puede ocupar todo el ancho de la zona segura. Para moverlo hay que achicar la letra o acortarlo. La pantalla lo explica.
- Instagram no publica una medida para reels normales, según las fuentes revisadas. Para anuncios se repite 14 % arriba, 35 % abajo y 6 % a los lados, sin confirmar en una página de Meta. Nuestro margen de abajo es 20 %, así que un texto muy abajo podría quedar tapado si el video se usa como anuncio.

**Fondos de borde a borde**

- **«Franja»** ocupa todo el ancho: solo sube y baja.
- **«Sombra»** hoy oscurece casi la mitad del video, de lado a lado. Al mover el texto se recorta a una mancha oscura de bordes suaves, solo detrás de las letras, y va con ellas a cualquier lado.
- Una «Sombra» que nadie mueve queda como hoy. Arriba / En el medio / Abajo devuelven la sombra completa.
- La sombra recortada mantiene detrás de cada línea al menos el 60 % de negro que ya exige el video final, para que se lea.
- **«Recuadro de tu color» y «Sin fondo»** se mueven en las dos direcciones.

**Cuando dos elementos se enciman**

- Entre textos sin mover, la regla de hoy sigue: dos en el mismo lugar y a la misma hora no se permiten.
- Un texto movido sale de esa regla, en el servidor y en las dos pantallas. Si no, el servidor rechazaría textos que ya no se tocan, y «Editar video» les recortaría el tiempo solo.
- Para los movidos, la pantalla compara el espacio real que ocupan, dice qué tapa a qué y **deja crear igual**. El servidor no puede avisar: no conoce el tamaño hasta dibujarlos.
- Sobre los subtítulos también se avisa, con un botón para subirlo.

## 4. Que la vista previa sea igual al video final

Hoy no es exacta, por dos motivos:

- **Letra:** la vista previa usa dos tamaños y el video final busca el más grande que cabe. Un texto puede partirse en líneas distintas.
- **«Sombra» arriba y abajo está corrida.** Con un texto corto, la vista previa lo muestra unos 118 px más arriba o unos 168 px más abajo que las medidas del video final (sobre 1920). La causa: `qualify-creative.css` pone ese margen como porcentaje del ancho, no del alto. Los otros fondos y «En el medio» coinciden.

Con posición libre se notaría más, así que entra en el PR 3:

1. **Una sola medida:** la posición es el centro del bloque, en porcentaje del cuadro. La usan igual la pantalla y el video final.
2. **Mismo tamaño y mismas líneas:** la vista previa mide el texto con las reglas de `video_text/layout.ts`. `assets/text-fit.js` ya mide con la misma letra.
3. **Mismo límite:** si un bloque se pasa del borde, los dos lo acercan lo mínimo con la misma cuenta. Unos píxeles de diferencia no hacen fallar el video.
4. **«Sombra» sin mover, corregida.** Cambia solo la vista previa. La recortada usa las mismas medidas en la pantalla y en el video.
5. **Prueba nueva:** una tabla de textos cortos, largos, con emojis y con cada fondo, comparada entre pantalla y video final. Diferencia máxima: 1 % del ancho. Hoy no existe una prueba así.

Las animaciones de entrada y salida no necesitan cambios: trabajan sobre el texto ya dibujado, donde esté.

## 5. Cómo se guarda

- `VideoTextLayer` gana una posición opcional. Vacía significa «como hoy», y vacía no se escribe: los Clips guardados conservan su huella y no se vuelven a dibujar.
- Al mover un texto se conserva el lugar del que salió: decide el tamaño y las líneas, así no cambian al arrastrarlo. El lugar más cercano (arriba, medio, abajo) se calcula de la posición, y con él siguen sirviendo los avisos de «puede tapar tu producto».
- El archivo del logo usa el campo que ya existe (`brand_logo_key`), que ya está cubierto por permisos, copias y limpieza de archivos. Lo nuevo es su posición y su tamaño.
- **El logo se dibuja solo si tiene posición guardada.** Hay Clips que ya guardan un logo que nunca se dibujó, y al hacer una réplica de un reel la app elige uno sola. Sin esta regla, un Clip viejo saldría con logo al editarlo o al pasar a 1080p.
- En «Editar video», lo que no se toca vuelve idéntico, como ya pasa con los demás campos.
- El servicio de render se despliega **antes** que la app. Si respondiera sin la posición pedida, el video falla con aviso en vez de salir mal.

## 6. PRs

| PR | Qué hace | Archivos principales | Cuándo |
|---|---|---|---|
| **1. Posición del texto en el video final** | Guarda la posición, la dibuja, dibuja la «Sombra» recortada y ajusta las dos reglas de encimados del servidor | `qualify_creative/schemas.py`, `effects.py`, `render/video_text.py`; `video_pipeline/recipe.py`, `compose.py`; `packages/render` (`video_text/layout.ts`, `VideoText.tsx`, `Root.tsx`, `CONTRACT.md`; `layer_still` no cambia) | Al aprobarse |
| **2. Logo en el Clip** | Lo dibuja en la misma pasada que los textos, en la vista de aprobación y en 1080p, también si no hay textos. «Editar video» ya puede guardarlo. Sin pantalla todavía | `qualify_creative/schemas.py`, `video/text_overlay.py`; `video_pipeline/local.py`, `compose.py`, `recipe.py`; `media.py` (`_local_clip`, `assemble_clip_final`); `clip_ai_part_actions.py` (`rearrange`) | Después del 1 (comparten archivos) |
| **3. Arrastrar en «Crear»** | Vista previa, panel, teclado, logo y variantes, medida exacta, «Sombra» recortada al mover y «Sombra» sin mover corregida. «Editar video» ya muestra la posición guardada, y sus botones Arriba / En el medio / Abajo la borran | `ui/edit_preview.py`, `ui/text_panel.py`, `clip_texts_vm.py`, `clip_editor_view.py`, `content_generator.py`, `creative_state.py`, `edit_sequence.py`, `editor_preview_contract.py`, `clip_made_editor_*.py`, `qualify-creative.css`, `edit-preview.js`, `text-fit.js`, un script nuevo | Espera al PR 4 de m-25389196 y a los PRs 1 y 2 |
| **4. Arrastrar en «Editar video»** | Mover textos y logo en un Clip ya hecho | `clip_made_editor_*.py`, `docs/contrato-editor-unico.md` | Espera al 3 |

**Por qué el PR 3 toca «Editar video»:** si no, un texto movido en «Crear» se vería ahí en su lugar viejo, y los botones de lugar no harían nada en el video.

**Choques revisados:**

- La rama del PR 4 de m-25389196 no toca `packages/` ni la receta: no choca con los PRs 1 y 2. Sí comparte cuatro archivos con el PR 3, por eso entra primero.
- `feat/m-25434896-descartar` (quailify) ya entró a `main` (`832bb0621`) y no tocó los archivos principales de este plan.

Hasta que exista el PR 3, los PRs 1 y 2 no cambian nada de lo que ve el cliente.

## 7. Pruebas

- Un Clip guardado antes produce la misma huella y el mismo trabajo de render.
- Un Clip guardado antes **con un logo elegido** sigue saliendo sin logo, también al editarlo y en 1080p.
- Posición en esquinas, fuera del borde, con cada fondo, tamaño y animación.
- «Sombra» movida sobre un video muy claro: cada línea conserva el 60 % de negro detrás. Sin mover, su imagen es idéntica a la de hoy.
- «Franja» no se mueve a los lados con mouse, dedo ni teclado.
- Un Clip con logo y sin textos; un logo transparente, uno circular y uno con fondo.
- Dos textos con el mismo lugar guardado, uno movido: el servidor lo acepta y «Editar video» no le recorta el tiempo.
- «Editar video»: abrir y guardar sin tocar devuelve la misma receta.
- Navegador: mouse, dedo a 375 px, teclado, y que la página siga bajando.
- Un Clip del editor con bloques hechos con IA: los textos y el logo se mueven igual, y moverlos no vuelve a llamar a la IA.
- «Video por partes» y el Clip hecho todo con IA salen igual que hoy.
- `test_editor_contract_parity.py` hoy exige que todo esté centrado: se ajusta para exigirlo solo en textos sin mover.
- Antes de cada PR: al día con `origin/main`, revisión de código por otra persona, revisión de UX en los PRs 3 y 4, y `just architecture-guard origin/main..HEAD`.

## 8. Riesgos

- **La medida exacta de la letra** es lo más difícil. Si no se logra la diferencia de 1 %, se mostraría al soltar una imagen dibujada por el mismo servicio del video final.
- **La «Sombra» cambia de aspecto al moverla:** pasa de cubrir casi medio video a una mancha detrás de las letras. El cambio se ve mientras se arrastra, y la revisión de UX debe mirarlo sobre videos claros.
- **Un logo claro y transparente** puede perderse sobre un video claro. En esta entrega el dueño lo ve en la vista previa y cambia de variante; no se le agrega fondo.
- **Vista previa compartida:** «Crear» y «Editar video» usan el mismo componente. El arrastre se enciende por pantalla, para no activarlo donde no toca.
- **Archivos muy editados:** `creative_state.py` y `qualify-creative.css` cambian seguido. El PR 3 se empieza sobre `main` recién actualizado.

## 9. Tickets propuestos

No cubre esto ningún ticket de la épica m-25026566. Los crea «creacion de tickets» después de la aprobación.

**A (m-25454613). Editor de video: mover los textos arrastrándolos en la vista previa** (PRs 1, 3 y 4)

> El dueño elige dónde va cada texto arrastrándolo sobre la vista previa, sin IA y sin costo. Cambia el alcance de ED-01 y la regla «siempre centrado» solo para los textos que se mueven.

- [ ] Un texto se arrastra con mouse y con dedo a 375 px, en «Crear» y en «Editar video».
- [ ] También se mueve con las flechas del teclado.
- [ ] El video final lo muestra en el mismo lugar y con las mismas líneas (diferencia máxima: 1 % del ancho).
- [ ] «Sombra» arriba y abajo se ve en la vista previa donde sale en el video.
- [ ] Al mover un texto con «Sombra», la sombra se recorta detrás de las letras, va con ellas a cualquier lado y el texto se sigue leyendo. Sin moverlo, queda como hoy.
- [ ] Un texto con «Franja» solo sube y baja.
- [ ] Ningún texto sale de la zona segura.
- [ ] Si tapa otro texto, el logo o los subtítulos, la pantalla dice qué tapa a qué y deja crear igual.
- [ ] Arriba / En el medio / Abajo siguen funcionando y devuelven el texto a su lugar.
- [ ] Un Clip guardado antes sale igual, y lo que no se toca en «Editar video» vuelve idéntico.
- [ ] No hay llamadas a IA ni gasto.

**B (m-25454614). Editor de video: poner y mover el logo en el Clip** (PRs 2, 3 y 4)

> El Clip armado en el editor sale sin logo. El dueño puede agregar el de su Brand Kit, elegir cuál de sus variantes usar, moverlo y cambiar su tamaño, y lo ve antes de crear.

- [ ] El logo se agrega y se quita desde el editor.
- [ ] Se elige entre las variantes del Brand Kit, y cambiarla conserva posición y tamaño.
- [ ] Se arrastra y se mueve con teclado, dentro de la zona segura.
- [ ] La vista previa y el video final, también en 1080p, lo muestran en el mismo lugar y tamaño.
- [ ] Sin logo puesto, el video sale igual que hoy; un Clip guardado antes no gana logo.
- [ ] Un negocio sin logo, o que solo lo tiene en SVG, ve cómo subirlo.
- [ ] No hay llamadas a IA ni gasto.

## 10. Decisiones de Deivid

Plan completo aprobado el 2026-12-30.

| # | Decisión | Resultado |
|---|---|---|
| 1 | Qué es «identidad de marca» en el video | **Decidido (2026-12-30):** solo el logo y sus variantes |
| 2 | En qué videos | **Decidido (2026-12-30):** solo el nuevo editor; «Video por partes» queda fuera |
| 3 | El logo en un Clip nuevo | **Decidido (2026-12-30):** sale solo si el dueño lo agrega |
| 4 | Dónde aparece al agregarlo | **Confirmado al aprobar el plan (2026-12-30):** arriba a la izquierda, dentro de la zona segura |
| 5 | «Sombra» y «Franja» | **Decidido (2026-12-30):** «Sombra» se recorta y va a cualquier lado; «Franja» solo sube y baja |
| 6 | Si dos elementos se enciman | **Decidido (2026-12-30):** avisar y dejar crear; la pantalla dice qué tapa a qué |

## Fuentes de los márgenes

- [Hopper HQ: tamaño y zona segura de Reels](https://www.hopperhq.com/blog/instagram-reel-size/)
- [Lilach Bullock: zona segura de Reels](https://www.lilachbullock.com/instagram-reels-safe-zone/)
