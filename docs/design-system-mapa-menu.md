# Design system del mapa de menús de WhatsApp

`[VIGENTE 2026-12-29 · m-25438054 · épica m-25434819]` · Cómo se ven y se comportan los pasos, las
líneas y los carriles del mapa, y qué debe tomar cada historia de la épica. Pedido por Herwin.

Es una **maqueta con datos inventados**, no código de producto. Completa a
[`design-system.md`](design-system.md), que sigue mandando en todo lo que este documento no dice.

## 1. Dónde mirar

| Quieres… | Abre |
| --- | --- |
| Ver cada pieza por separado: pasos, estados, líneas, carriles, celular y tokens | [`maquetas/mapa-menu-whatsapp/preview.html`](maquetas/mapa-menu-whatsapp/preview.html) |
| Usar el mapa de verdad, con React Flow 13.1.0 y menús de 12, 25 y 60 pasos | [`maquetas/mapa-menu-whatsapp/react-flow.html`](maquetas/mapa-menu-whatsapp/react-flow.html) |
| Copiar estilos o ver cómo se hizo | `maquetas/mapa-menu-whatsapp/react-flow-src/` (empieza por su `LEEME.md`) |

Los dos HTML se abren con doble clic, sin servidor ni internet. En GitHub no se ven dibujados:
descárgalos o ábrelos desde tu copia del repositorio.

Si algo no coincide, manda en este orden: el ticket de la historia, este documento, la maqueta.

## 2. Las piezas

**Carriles, «Por quién actúa».** Cada paso va en el carril de quien actúa y la conversación avanza de
izquierda a derecha.

| Carril | Qué pasos van |
| --- | --- |
| Tu cliente | Pregunta, Formulario de pedido |
| Qualify | Texto, Botones, Lista de opciones, Productos del catálogo, Resumen del pedido |
| Tu equipo | Pasar a una persona |
| Pasos sueltos | Los pasos a los que no se llega desde ninguna entrada. Abajo, y solo si hay |
| Por acomodar | El mismo carril de los sueltos, mientras tiene un paso que ya se conectó y sigue ahí. Debajo dice «Ordena el mapa» |

**Paso.** Una sola tarjeta para los 8 tipos, de 240 px de ancho. De arriba abajo:

1. Ícono, nombre y línea del tipo.
2. Comienzo del texto, dos líneas como máximo.
3. Hasta 3 opciones, cada una con su punto de salida, y «y {n} más» si hay más.
4. Regresos («Vuelve a…»), final y un solo aviso.

El color del ícono agrupa por familia y nunca es la única pista: el tipo siempre está escrito.

| Familia | Tipos | Color |
| --- | --- | --- |
| Responde | Texto, Botones, Lista de opciones | `slate` |
| Vende | Productos del catálogo, Resumen del pedido | `violet` |
| Pide datos | Pregunta, Formulario de pedido | `blue` |
| Persona | Pasar a una persona | `pink` |

**Estados del paso.** Se distinguen por forma y texto, no solo por color. Si coinciden varios, se
muestra el primero de cada lista:

- **Línea del tipo:** «Aquí no cabe», «Moviendo», «No se puede» (en las entradas), «Suelta aquí» al
  arrastrar, «Llevar aquí» al elegir con clic o teclado, «Ya lleva aquí», «Nadie llega aquí», «Editando ahora».
  El paso por donde empieza el menú agrega «· Inicio» («Botones · Inicio»), la palabra de la lista;
  también en la tarjeta simple.
- **Aviso de abajo:** «Revisar» y después «Falta completar».
- **Elegido** es un anillo. El **foco del teclado** se dibuja por fuera del anillo y se suma siempre.

**Líneas.** Continuas y de 2 px; las del paso elegido, de 3 px y con el color de acento. Mientras se
conecta, la línea es cortada; si no se puede, roja y con el motivo escrito. Un regreso no es una
línea, es la etiqueta «Vuelve a…». La salida de un paso suelto hacia el recorrido tampoco es línea en
Qualify, es la etiqueta «Lleva a…»; la maqueta la dibuja como línea, pero **manda lo de Qualify**.
Las opciones que no se ven salen juntas de «y {n} más». Con más de 15 pasos se dibujan las entradas y las líneas del paso elegido, y «Ver todas las líneas» muestra
el resto.

**Conectar** (m-25434835; solo en el computador y con `QUALIFY_MENU_MAP=edit`).

- **Cada opción tiene su punto**, también las que vuelven a un paso anterior o terminan ahí. El punto
  mide 10 px, pero se acierta en todo el alto del renglón. «Pasar a una persona» y el formulario no
  tienen. Dos opciones con el mismo identificador tampoco: se arreglan en la lista.
- **Con más de 3 opciones, el paso elegido las muestra todas** por encima de lo que tiene debajo. El
  alto con el que se acomoda el mapa no cambia: nada se corre al elegir. Mientras se conecta se
  recogen, para no tapar otros pasos.
- **Tres maneras:** arrastrar el punto; tocar el punto (o el renglón del paso elegido) y después el
  paso; o «Lleva a» en el editor. Soltar en el fondo, o Escape, no cambia nada.
- **Con teclado:** Espacio elige el paso y entra a sus opciones, ↑ y ↓ pasan de una a otra, Entrar toma
  una, las flechas van al paso y Entrar conecta; Escape la deja como estaba, y eso lo dice solo la
  descripción accesible. El foco vuelve a la opción, y el mapa se corre para
  que la opción enfocada siempre se vea. Las opciones no son otra parada del tabulador. Mientras se
  elige, el nombre accesible de cada paso dice «Llevar aquí», «Ya lleva aquí» o «No se puede».
- **Para un paso lejos:** «Ir a un paso» lo busca sin soltar la opción. Al arrastrar, el mapa se corre
  solo con la mano a menos de 24 px del borde, y a 6 px por cuadro como máximo.
- **La franja de arriba del mapa** mide siempre 54 px. Dice qué hacer, qué cambió y «Deshacer», y el
  lector de pantalla la anuncia. El mensaje dura hasta el siguiente cambio del menú, también si se
  escribe en el editor, o hasta abrir otra versión. Ahí van también «Empezar por este paso»,
  «Cancelar» y «Quitar conexión», que solo sale en «Después» de un texto.
- **El mensaje se lee completo.** Con la franja angosta, «Empezar por este paso» queda solo con su
  ícono mientras hay un mensaje; conserva su nombre accesible. Al usarlo, el foco pasa al paso.
- **El alto es para el dibujo:** a 1280 × 800 mide 300 px o más. Por eso aquí no va el párrafo de
  ayuda, la franja dice en una línea cómo se usa, y Mayús con las flechas queda en la descripción
  accesible. Los botones del mapa son de tamaño 2 (32 px) y no pasan a otra fila: «Ordenar
  automáticamente» va sin borde, y con menos de 680 px de ancho «Alejar» y «Acercar» son íconos.
- **El orden automático no se calcula de nuevo al conectar, agregar o quitar pasos**, ni si un paso
  queda sin llegada. Se calcula al cambiar las opciones o las entradas, al abrir otra vez el mapa, o
  con «Ordenar automáticamente», que por eso aparece después de esos cambios. Al ordenar, el paso
  elegido queda a la vista.
- **Un paso suelto que se conecta no cambia de lugar:** su carril pasa a llamarse «Por acomodar», y los
  que siguen sin llegada lo dicen en su tarjeta.
- **El aviso de arriba del mapa nombra lo que falta para guardar:** «Para guardar, completa «Botones» y 1
  paso más.» Si falta algo en las entradas: «Para guardar, completa lo marcado en rojo en «Entrada»,
  debajo del mapa.» Si no hay ningún paso ni entrada marcados, el aviso dice el error del menú (por
  ejemplo, dos pasos «Resumen del pedido»). La lista conserva su aviso.

**Agregar y quitar pasos** (m-25434836; solo en el computador y con `QUALIFY_MENU_MAP=edit`).

- **«Agregar paso»** ofrece los mismos 8 tipos que la lista y deja el paso suelto. **«Agregar un paso
  aquí»** sale en la franja al tocar el punto de una opción, y conecta esa opción con el paso nuevo.
- **En medio de una conexión**, la primera salida del paso nuevo sigue al destino que había; las demás
  quedan por elegir. Si el paso nuevo termina la conversación, la franja lo avisa antes y pregunta
  «Agregar» o «No agregar».
- **El paso nuevo** queda elegido, a la vista, con el foco en su texto y con «Falta completar». Se
  dibuja cerca de donde se agregó, sin tapar a otros y sin mover ninguno.
- **«Quitar este paso»** está en la franja; Suprimir o Retroceso hacen lo mismo solo con el foco en el
  paso, nunca en una opción ni al escribir. El último paso no se quita.
- **Si el paso estuvo en alguna versión publicada**, primero se avisa que los botones de mensajes viejos
  dejan de funcionar. Si no se puede saber, también se avisa. El foco empieza en «No quitar».
- **El mensaje dice qué quedó sin destino,** con los nombres de «Entrada»: cuántas opciones, el paso
  inicial, las palabras clave, las preguntas iniciales y los comandos. Con más de 3 nombres dice cuántos
  hay de cada uno. El foco pasa a un paso cercano y el mapa queda a la vista.
- **Un «sí» vale una vez** y solo para la pregunta que está en la franja: si el menú cambió o se abrió
  otra versión, no hace nada. El segundo clic de un doble clic en la franja tampoco.
- **Cada acción es un solo «Deshacer»**, con sus conexiones; el paso quitado vuelve a su lugar.
- **Con menos de 680 px de ancho**, «Empezar por este paso» es siempre un ícono; con un mensaje y menos
  de 900 px, también «Quitar este paso». Conservan su nombre accesible.

**Cambios con IA** (m-25434965; **la pantalla no existe todavía**). El servidor ya convierte un pedido
del dueño en cambios del borrador, apagado con `QUALIFY_MENU_MAP_AI=off`, que no depende de
`QUALIFY_MENU_MAP`. La pantalla llama a `menu_proposals.edit_menu_today`; no guarda ni publica.

- **`MenuEdit`** trae el borrador nuevo, el resumen, los pasos cambiados, agregados y quitados, lo que
  quedó sin destino (`loose`), los pasos a los que ya nadie puede llegar (`unreached`: hay que
  decírselo al dueño) y los huecos `[…]` por completar (`gaps`). Si no hubo cambio, `why` dice
  el motivo con un código; las palabras las pone la pantalla.
- **Procedencia:** guarda `MenuEdit.source` junto al borrador, también en el historial de «Deshacer», y
  pásalo a `save_version(ai=…)`. Al deshacer vuelve el borrador anterior con el suyo, y la versión no
  queda marcada. Si hubo varios cambios con IA, se guarda el último que siga en el borrador.
- **Registro:** `log_map_ai_edit(tenant_id, actions=…, undone=…)`, al recibir el cambio y al deshacerlo.
  No lleva el pedido ni los textos.
- Método y mínimos: `docs/modelos-generativos/cambios-menu-whatsapp-con-ia.md`.

**Al alejar.** Por debajo de un acercamiento de 0.78 la tarjeta completa se cambia por una simple:
ícono, nombre legible y marca de aviso. Por debajo de 0.3 se ven grupos: un nombre y cuántos pasos
tiene, y al tocarlo el mapa se acerca. En esa vista no se dibujan las líneas. Nada cambia de lugar.
El mapa abre en 0.95, para que un solo «Alejar» no quite los textos ni «Editar»; tocar una tarjeta
simple la elige y se acerca a ella. El grupo cuenta los pasos «por revisar» o, si no hay, los que están
«por completar»; los sueltos no cuentan.

**En el celular** (m-25434831). «‹ Mapa» se queda arriba mientras el editor se desplaza. En cada opción,
el nombre del botón tiene prioridad y el destino se corta primero. La tarjeta no lleva el ícono de
información. En la vista de grupos, «Toca un grupo para acercarte y ver sus pasos.» va sobre el dibujo,
abajo a la izquierda. Las opciones de «Ir a un paso» miden 44 px, también con el celular acostado.
Volver del editor deja el mapa en el mismo lugar y acercamiento.

**Tokens.** Son las variables `--q-map-*` de `react-flow-src/src/tokens.css`. Copia esas y **no** la
lista de colores en hexadecimal del mismo archivo: Qualify ya carga esos colores (Radix). Dos cuidados:

- `--q-map-edge-dim` cambia con el tema: `slate-10` en claro y `slate-9` en oscuro. Está junto a la
  lista de colores y es fácil olvidarla.
- `mapa.css` y `ajustes.css` usan además nombres propios de la maqueta, que en Qualify no existen.
  Cámbialos por estos:

| En la maqueta | En Python | En CSS o en el `.jsx` |
| --- | --- | --- |
| `--ink`, `--ink-muted` | `T.TEXT_STRONG`, `T.TEXT_MUTED` | `--gray-12`, `--gray-11` |
| `--ground`, `--panel` | `T.GROUND`, `T.SURFACE_BG` | `--color-background`, `--color-panel-solid` |
| `--card`, `--raised` | `T.CARD_BG`, `T.SURFACE_BG_RAISED` | `--gray-2`, `--gray-3` |
| `--line` | el color de `T.BORDER` | `--gray-5` |
| `--control-line`, en la hoja «Editar» | — | `--gray-10` |
| `--accent-ink`, `--warn-ink`, `--error-ink`, `--info-ink`, `--ok-ink` | — | `teal`, `amber`, `tomato`, `blue` y `grass`: paso 12 en claro y 11 en oscuro |

## 3. Cómo pasarlo al código que ya existe

La base está en `main` desde el PR #1280, apagada con `QUALIFY_MENU_MAP=off`.

| Archivo | Qué hacer |
| --- | --- |
| `Qualify/menu_map_canvas.jsx` | Reemplazar `PlainStep` por la tarjeta: `Paso` en `react-flow-src/src/mapa.jsx`. Agregar carriles (`Carriles`, `Franja`) y líneas (`Linea`). Conservar `isConnectable` en cada punto y los estilos de la librería con `?inline` |
| `Qualify/menu_map_vm.py` | Hoy manda nombre, tipo, posición y regresos. Faltan: el texto (está en el borrador, `NodeForm`), las opciones y el final (salidas de `menu_route`), el aviso, el carril (sale del tipo), las entradas y, en cada línea, la opción de la que sale (`sourceHandle`). El navegador no calcula recorridos |
| `Qualify/menu_map_layout.py` | Hoy todos los pasos miden lo mismo y no hay carriles. Necesita **un alto por paso** y **un carril por paso**, el lugar de las entradas a la izquierda y los pasos sueltos abajo |
| `Qualify/menu_map_layout.py`, de arriba abajo | En el celular (m-25434831): **una sola columna** en el orden de la conversación, sin carriles, con las entradas arriba y los sueltos al final. Las líneas salen y entran por la derecha, en un margen propio, y nunca pasan por debajo de una tarjeta. El tipo de cada paso ya está escrito en su tarjeta |
| `Qualify/menu_map_moves.mjs` | Pone en ese orden los pasos que alguien movió (m-25434838). Corre en el navegador para que arrastrar no mande nada |
| `assets/qualify.css` | Declarar ahí los `--q-map-*`, en claro y oscuro |

**El orden lo calcula Python** (ADR 54). La maqueta lo calcula en el navegador solo porque no tiene
servidor: `react-flow-src/src/calculo.js` sirve de referencia para portarlo, no para copiarlo.
Portarlo a Python **no se ha probado**.

**Los textos que ya existen mandan sobre los de la maqueta.** Usa los de
`Qualify/whatsapp_menu_route.py` para que lista y mapa digan lo mismo:

| La maqueta dice | Usa |
| --- | --- |
| «Aquí termina» | «Termina aquí» |
| «Al enviarlo, te llega al chat» | «Te llega el pedido al chat» |
| «falta el paso», «Falta elegir el paso» | «Falta elegir a dónde lleva» |
| «Cuando responde», en las preguntas | «Después» |
| «Nadie llega aquí» | Sirve como aviso corto en la tarjeta; la explicación es la de la lista («Ningún cliente nuevo llega a este paso…») |
| «Ordenar el mapa» | «Ordenar automáticamente», el texto de m-25434838 |

## 4. Reglas que no se rompen

1. **Conectar, agregar o quitar no mueve ningún paso.** Solo el botón de ordenar los cambia de lugar.
2. **Arrastrar y acercar no mandan nada al servidor.** Soltar, conectar, ordenar o deshacer manda un
   mensaje.
3. **Todo cambio dice qué pasó** y qué pasa con los clientes, junto al mapa y con «Deshacer».
4. **«Lleva a» solo cambia al elegir** con Enter o con un toque. Escribir busca; Escape cancela.
5. **Nada depende solo del color.** Siempre hay un ícono con texto o un cambio de forma.
6. **«Editar» en un solo paso a la vez**, sin tapar el texto ni las salidas.
7. **Sin sombras, filtros ni líneas animadas** en pasos y líneas: con 60 pasos se nota.
8. **La lista siempre funciona**, y en el celular es la vista con la que se abre.
9. **Lo que se toca mide 44 px o más** en el celular, y el texto 12 px o más al tamaño normal.
10. **La marca «React Flow» queda visible** y legible.
11. **El mapa es una sola parada del tabulador.** Adentro se pasa de un paso a otro con las flechas.
    Con **Mayús y las flechas** se mueve el paso: se guarda al soltar Mayús y Escape lo devuelve.
12. **Mover un paso no cambia el menú** (m-25434838): ni el borrador, ni las versiones, ni «Deshacer».
    Un paso solo se mueve dentro de su carril, que crece si hace falta, y sus líneas lo siguen. Se
    guarda la distancia al borde de arriba del carril, no al del mapa. Donde no cabe, vuelve a su
    lugar. Los que nadie movió se acomodan solos y hacen sitio. Las entradas no se mueven, ni un paso
    con el dedo.

## 5. Qué toma cada historia

| Historia | Qué usar | Cuidado con |
| --- | --- | --- |
| m-25434829 · Ver en el computador | Tarjeta, carriles, líneas, estados de elegido, foco y aviso, tarjeta simple y grupos al alejar (`grupos.jsx`), `--q-map-*` | Alto y carril por paso en `menu_map_layout.py`. La rueda mueve la página |
| m-25434838 · Guardar posiciones | Estados «Moviendo» y «Aquí no cabe», «Ordenar automáticamente» solo si algo se movió | Regla 12. La línea de un paso movido puede pasar por debajo de otra tarjeta |
| m-25434831 · Celular, teclado y lector | Lista en el orden de la conversación, con el carril de cada paso, hoja «Editar», foco por fuera del anillo, «Lleva a» con búsqueda (`elegir.jsx`) | La maqueta mueve el mapa con dos dedos; el ticket pide el mapa a pantalla completa con un dedo y de arriba abajo: **manda el ticket**. De arriba abajo va en una columna, sin carriles |
| m-25434832 · Formulario y pago | Aviso y final del paso | Las notas del pago dentro del paso no están diseñadas; usa el renglón de final y no agregues pasos |
| m-25434835 · Conectar | Punto de salida por opción, línea cortada, «Suelta aquí», motivo cuando no se puede, mensaje con «Deshacer» | Los textos finales son los del ticket. La acción es `qualify_api.whatsapp.menus.edit`: la pantalla solo la llama |
| m-25434836 · Agregar y quitar | Paso nuevo con «Falta completar»; pasos sueltos abajo; aviso antes de cortar una conexión o de quitar un paso publicado | Las acciones son `AddStep` y `RemoveStep` de `qualify_api.whatsapp.menus.edit` |
| m-25434833 · Encender para todos | Esta guía, para revisar claro, oscuro y 360 px | Los pendientes de la sección 7 |
| m-25434965 · Cambios con la IA | El mismo mensaje con «Deshacer» | La marca de «cambiado por la IA» no está diseñada |
| m-25434837 · Conversación de prueba | La línea del tipo, para «Vas por aquí» | Ese estado no está diseñado; no uses el anillo de elegido |

## 6. Propuesto, todavía no aprobado

La maqueta muestra dos tipos que **no existen en Qualify y están fuera de la épica**. No se construyen
con estas historias; harían falta otra épica y la decisión de Herwin.

- **Consultar otro sistema:** Qualify pregunta y espera. Va en el carril Qualify, con dos salidas
  obligatorias: «Si responde» y «Si falla o tarda».
- **Recibir aviso de otro sistema:** ahí empieza un recorrido. Va en un carril «Otros sistemas» y no
  tiene punto de llegada. Si pasaron más de 24 horas desde el último mensaje del cliente, WhatsApp
  exige empezar con una plantilla aprobada.
- La tarjeta nunca muestra claves ni la dirección completa: solo el nombre del sistema y el dato.

## 7. Lo que falta

**Hallazgos menores conocidos.** Herwin decidió el 2026-12-29 dejarlos así en la maqueta. Quien
construya cada historia decide si los corrige al pasarlos al producto.

| Tema | Qué pasa | Historia |
| --- | --- | --- |
| Destinos | «va a…» junto a cada opción solo aparece con más de 15 pasos | m-25434829 |
| Regresos | Una opción que vuelve a un paso anterior parece no llevar a ningún lado; al reconectarla se dibuja como línea | m-25434829 |
| Textos | Al ver todo el menú, algún nombre termina en puntos; con 25 y 60 pasos hay textos cortados. El nombre se corta en 60 letras sin avisar | m-25434829 |
| Líneas | Con «Ver todas las líneas», varias se juntan en 25 y 60 pasos. Tras varias conexiones, dos pueden ir encimadas 8 a 21 px | m-25434835 |
| Palabras | «Nadie llega aquí», «sin llegada» y «suelto» nombran lo mismo. Hay códigos como `{total}` a la vista y «sin configurar», que no se usa con clientes | m-25434829 |
| Avisos | No hay un resumen de cuántos pasos dicen «Falta completar» o «Revisar». Un mensaje viejo puede seguir a la vista | m-25434829 |
| Deshacer | Si se deshace mientras el mapa se ordena, el orden se cancela sin decirlo. No hay «Rehacer» | m-25434838 |
| Flechas | Resuelto en m-25434831: ← y → recorren todos los pasos en el orden de la conversación; ↑ y ↓ van al paso más cercano de ese lado | — |
| Celular | El mapa va en una columna, sin franja ni instrucciones de teclado (m-25434831). Falta: la lista es larga con 60 pasos | Sin ticket |
| Lector de pantalla | El mensaje dentro de la hoja «Editar» aparece ya escrito, y algunos lectores no lo anuncian | m-25434831 |
| Lector de pantalla | El formulario se anuncia como «Aquí termina» y un paso suelto, con el carril de su tipo | m-25434831 |
| Entradas | Al alejar el mapa pierden su texto y queda el ícono | m-25434829 |
| Enlace «Saltar el mapa» | Al recibir el foco empuja el contenido 52 px | m-25434831 |
| Contraste | En claro, con el mapa muy alejado, algunas líneas quedan un poco por debajo de 3:1 (2.84) | m-25434829 |
| Grupos | En el computador, los de carriles bajos miden 28 px de alto. Con toque miden 44 | m-25434829 |
| Franja de conectar | Resuelto: con 1280 × 800 el dibujo mide 322 px, con 12 y con 26 pasos (medía 206) | m-25434835 |
| Marca | «React Flow» tapa parte de una tarjeta al abrir | m-25434829 |

**Comprobado** en Chromium, con ratón, teclado y toque simulado: conectar no mueve pasos (32
combinaciones), deshacer vuelve exactamente al punto anterior, arrastrar no manda mensajes, los textos
visibles pasan de 4.5:1 y los controles táctiles miden 44 px o más. Al ver todo el menú, la letra mide
12 px o más con 12, 25 y 60 pasos.

**Sin comprobar.** Nadie lo ha probado en:

- un celular real, Safari o Firefox;
- un lector de pantalla real;
- Qualify: la maqueta no está conectada a Reflex ni a un menú guardado;
- el orden calculado en Python;
- dueños de negocio.
